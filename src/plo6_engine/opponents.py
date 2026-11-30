"""Base de datos de rivales: registro persistente y clasificación por tipo.

Almacén SQLite local (``data/opponents.sqlite`` dentro del proyecto, ruta
configurable) donde viven las estadísticas que el usuario captura a mano
o importa por CSV desde lo que el HUD de su sala le muestra: cada cuántas
manos juega un rival, cuánto sube, cuánto paga, cuánto foldea ante
apuesta y cuántos bluffs ha mostrado. Sin conexión a ninguna sala: los
datos entran tecleados o importados por el usuario.

Modelo de datos: cada jugador acumula OBSERVACIONES (un bloque por
sesión o por lectura del HUD). Los totales del jugador son la SUMA de
sus observaciones, así agregar una sesión nueva nunca pisa las
anteriores. La clasificación se calcula siempre desde los totales.

Taxonomía (el VPIP manda; umbrales fijados con los ejemplos del usuario:
"juega 30 de 100" = se respeta, "juega 80 de 100" = se le paga más):

- ``ROCA``        VPIP <= 0.30 — juega pocas manos; cuando apuesta,
                  trae mano. Sus apuestas se respetan.
- ``SELECTIVO``   0.31 <= VPIP <= 0.45
- ``SUELTO``      0.46 <= VPIP <= 0.65
- ``MUY_SUELTO``  VPIP >= 0.66 — el 80 de 100 cae aquí.

Modificadores (se añade A LO SUMO UNO al tipo base, con esta precedencia
documentada: PAGADOR > AGRESIVO > PASIVO):

- ``_PAGADOR``   fold_to_bet <= 0.35 y VPIP >= 0.46: paga casi todo.
                 Es el modificador más accionable (decide si se puede
                 bluffear o hay que apostar por valor), por eso precede.
- ``_AGRESIVO``  factor de agresión >= 1.5: apuesta/sube mucho más de
                 lo que iguala.
- ``_PASIVO``    factor de agresión < 0.7: iguala mucho y apuesta poco.

Sin manos vistas (jugador desconocido o sin observaciones) el tipo es
``SIN_DATOS`` y las razones quedan en ``None``: un tipo sin muestra no
es un perfil, es ausencia de información.

Confianza de muestra (por manos vistas totales; el usuario usa 100
manos como referencia de "ya lo conozco"): ``baja`` < 30, ``media``
30-99, ``alta`` >= 100. Con confianza baja el tipo es una sospecha.

Estadísticas de 3-bet (2026-11-05, auditoría de faltantes
``docs/faltantes_shanky.md`` pieza 5): el HUD de la sala del usuario
muestra 3-Bet y Retiro al 3-Bet, y el registro guarda ahora los
conteos crudos para derivarlas (``tres_bets`` /
``oportunidades_3bet`` → ``three_bet_pct``;
``folds_ante_3bet`` / ``tres_bets_enfrentados`` →
``fold_to_three_bet_pct``). Hoy esos porcentajes se DECLARAN en la
explicación del cerebro sensible al rival, sin ajuste numérico: el
ajuste exige datos reales y medición, y llega con ellos. Las bases
creadas antes de estos campos se migran solas al abrirlas (columnas
nuevas en 0; los datos viejos quedan intactos).
"""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Union

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "opponents.sqlite"

#: Columnas de conteo de una observación, en orden canónico. Son conteos
#: CRUDOS (número de veces), no porcentajes: el HUD muestra porcentajes
#: y el usuario los convierte con las manos vistas (ver docs/rivales.md).
COUNT_FIELDS: tuple[str, ...] = (
    "manos_vistas",        # manos en las que estuvo sentado (denominador)
    "manos_jugadas",       # manos en las que entró voluntariamente (VPIP)
    "subidas_preflop",     # veces que subió preflop (PFR)
    "apuestas",            # apuestas postflop (bet, no subida)
    "subidas_postflop",    # subidas postflop (raise)
    "igualadas",           # veces que igualó (call)
    "folds_ante_apuesta",  # veces que foldeó enfrentando una apuesta
    "apuestas_enfrentadas",  # veces que enfrentó una apuesta (denominador)
    "bluffs_mostrados",    # bluffs vistos al showdown
    "manos_mostradas",     # manos que llegaron a mostrarse (denominador)
    # Estadísticas de 3-bet (HUD de la sala: 3-Bet / Retiro al 3-Bet).
    "tres_bets",             # veces que hizo 3-bet
    "oportunidades_3bet",    # veces que pudo hacer 3-bet (denominador)
    "folds_ante_3bet",       # veces que foldeó enfrentando un 3-bet
    "tres_bets_enfrentados",  # veces que enfrentó un 3-bet (denominador)
)

# Umbrales de la taxonomía (ver docstring del módulo).
VPIP_ROCA_MAX = 0.30
VPIP_SELECTIVO_MAX = 0.45
VPIP_SUELTO_MAX = 0.65
PAGADOR_FOLD_TO_BET_MAX = 0.35
PAGADOR_VPIP_MIN = 0.46
AGRESIVO_FACTOR_MIN = 1.5
PASIVO_FACTOR_MAX = 0.7
CONFIANZA_MEDIA_MIN = 30
CONFIANZA_ALTA_MIN = 100

# Encabezados aceptados en el CSV (español e inglés) -> campo canónico.
_HEADER_ALIASES: dict[str, str] = {
    "nombre": "name", "jugador": "name", "name": "name", "player": "name",
    "fecha": "observed_on", "date": "observed_on",
    "observed_on": "observed_on", "sesion": "observed_on",
    "notas": "notes", "notes": "notes", "nota": "notes",
    "manos_vistas": "manos_vistas", "hands_seen": "manos_vistas",
    "manos": "manos_vistas",
    "manos_jugadas": "manos_jugadas", "hands_played": "manos_jugadas",
    "jugadas": "manos_jugadas",
    "subidas_preflop": "subidas_preflop",
    "preflop_raises": "subidas_preflop", "pfr_conteo": "subidas_preflop",
    "apuestas": "apuestas", "bets": "apuestas",
    "subidas_postflop": "subidas_postflop",
    "postflop_raises": "subidas_postflop",
    "igualadas": "igualadas", "calls": "igualadas",
    "folds_ante_apuesta": "folds_ante_apuesta",
    "folds_to_bet": "folds_ante_apuesta", "folds": "folds_ante_apuesta",
    "apuestas_enfrentadas": "apuestas_enfrentadas",
    "bets_faced": "apuestas_enfrentadas", "enfrentadas": "apuestas_enfrentadas",
    "bluffs_mostrados": "bluffs_mostrados", "bluffs_shown": "bluffs_mostrados",
    "bluffs": "bluffs_mostrados",
    "manos_mostradas": "manos_mostradas", "hands_shown": "manos_mostradas",
    "mostradas": "manos_mostradas", "showdowns": "manos_mostradas",
    "tres_bets": "tres_bets", "3bet": "tres_bets", "3-bet": "tres_bets",
    "three_bets": "tres_bets", "tresbets": "tres_bets",
    "oportunidades_3bet": "oportunidades_3bet",
    "3bet_opportunities": "oportunidades_3bet",
    "oportunidades_de_3bet": "oportunidades_3bet",
    "folds_ante_3bet": "folds_ante_3bet", "fold_to_3bet": "folds_ante_3bet",
    "folds_ante_tres_bet": "folds_ante_3bet",
    "tres_bets_enfrentados": "tres_bets_enfrentados",
    "3bets_faced": "tres_bets_enfrentados",
    "tres_bet_enfrentados": "tres_bets_enfrentados",
}


class OpponentDataError(ValueError):
    """Datos de rival inválidos (conteos negativos, campos desconocidos...)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_name(name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        raise OpponentDataError(f"Nombre de jugador inválido: {name!r}")
    return name.strip()


def _validate_counts(counts: Mapping[str, object], *, context: str) -> dict[str, int]:
    """Valida conteos crudos: campos conocidos, enteros >= 0. Nada en silencio."""
    clean: dict[str, int] = {}
    for field, value in counts.items():
        if field not in COUNT_FIELDS:
            raise OpponentDataError(
                f"Campo desconocido en {context}: {field!r} "
                f"(válidos: {', '.join(COUNT_FIELDS)})"
            )
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise OpponentDataError(
                f"Conteo inválido en {context}: {field}={value!r} (se esperaba un entero >= 0)"
            )
        if isinstance(value, float):
            if not value.is_integer():
                raise OpponentDataError(
                    f"Conteo no entero en {context}: {field}={value!r}"
                )
            value = int(value)
        if value < 0:
            raise OpponentDataError(
                f"Conteo negativo en {context}: {field}={value}"
            )
        clean[field] = int(value)
    return clean


def _ratio(numerator: int, denominator: int) -> Optional[float]:
    """Razón o None si no hay denominador (sin datos, no cero disfrazado)."""
    if denominator <= 0:
        return None
    return numerator / denominator


def sample_confidence(hands_seen: int) -> str:
    """'baja' < 30 manos vistas, 'media' 30-99, 'alta' >= 100."""
    if hands_seen < CONFIANZA_MEDIA_MIN:
        return "baja"
    if hands_seen < CONFIANZA_ALTA_MIN:
        return "media"
    return "alta"


def classify_type(
    vpip: Optional[float],
    aggression_factor: Optional[float],
    fold_to_bet: Optional[float],
) -> str:
    """Tipo base por VPIP + a lo sumo un modificador (ver docstring).

    Precedencia de modificadores: PAGADOR > AGRESIVO > PASIVO.
    """
    if vpip is None:
        return "SIN_DATOS"
    if vpip <= VPIP_ROCA_MAX:
        base = "ROCA"
    elif vpip <= VPIP_SELECTIVO_MAX:
        base = "SELECTIVO"
    elif vpip <= VPIP_SUELTO_MAX:
        base = "SUELTO"
    else:
        base = "MUY_SUELTO"

    if (
        fold_to_bet is not None
        and fold_to_bet <= PAGADOR_FOLD_TO_BET_MAX
        and vpip >= PAGADOR_VPIP_MIN
    ):
        return f"{base}_PAGADOR"
    if aggression_factor is not None and aggression_factor >= AGRESIVO_FACTOR_MIN:
        return f"{base}_AGRESIVO"
    if aggression_factor is not None and aggression_factor < PASIVO_FACTOR_MAX:
        return f"{base}_PASIVO"
    return base


def profile_from_totals(name: str, totals: Mapping[str, object]) -> dict:
    """Perfil completo desde un dict de totales. Función PURA (sin base).

    ``totals`` puede traer cualquier subconjunto de ``COUNT_FIELDS``; los
    que falten cuentan como 0. Devuelve el contrato que consume el
    cerebro, con estas claves exactas: ``name``, ``vpip``, ``pfr``,
    ``aggression_factor``, ``fold_to_bet``, ``bluff_rate``,
    ``three_bet_pct``, ``fold_to_three_bet_pct``, ``hands_seen``,
    ``sample_confidence``, ``type``.

    Razones sin denominador quedan en ``None``. El factor de agresión es
    (apuestas + subidas_postflop) / igualadas; si nunca igualó pero sí
    apostó/subió, el factor es ``inf`` (dato real: jamás paga, siempre
    ataca); si tampoco apostó, es ``None`` (sin datos postflop).
    """
    clean_name = _clean_name(name)
    clean = _validate_counts(
        {k: v for k, v in totals.items() if k in COUNT_FIELDS},
        context=f"totales de {clean_name!r}",
    )
    t = {field: clean.get(field, 0) for field in COUNT_FIELDS}

    hands_seen = t["manos_vistas"]
    vpip = _ratio(t["manos_jugadas"], hands_seen)
    pfr = _ratio(t["subidas_preflop"], hands_seen)

    aggressive_actions = t["apuestas"] + t["subidas_postflop"]
    calls = t["igualadas"]
    if calls > 0:
        aggression_factor: Optional[float] = aggressive_actions / calls
    elif aggressive_actions > 0:
        aggression_factor = float("inf")
    else:
        aggression_factor = None

    fold_to_bet = _ratio(t["folds_ante_apuesta"], t["apuestas_enfrentadas"])
    bluff_rate = _ratio(t["bluffs_mostrados"], t["manos_mostradas"])
    # 3-bet (HUD: 3-Bet / Retiro al 3-Bet). Se derivan y se declaran;
    # sin ajuste numérico en el cerebro hasta medir con datos reales.
    three_bet_pct = _ratio(t["tres_bets"], t["oportunidades_3bet"])
    fold_to_three_bet_pct = _ratio(
        t["folds_ante_3bet"], t["tres_bets_enfrentados"]
    )

    return {
        "name": clean_name,
        "vpip": vpip,
        "pfr": pfr,
        "aggression_factor": aggression_factor,
        "fold_to_bet": fold_to_bet,
        "bluff_rate": bluff_rate,
        "three_bet_pct": three_bet_pct,
        "fold_to_three_bet_pct": fold_to_three_bet_pct,
        "hands_seen": hands_seen,
        "sample_confidence": sample_confidence(hands_seen),
        "type": classify_type(vpip, aggression_factor, fold_to_bet),
    }


_SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY,
    player_id INTEGER NOT NULL REFERENCES players (id),
    observed_on TEXT,
    {count_columns},
    created_at TEXT NOT NULL
);
""".format(
    count_columns=",\n    ".join(
        f"{field} INTEGER NOT NULL DEFAULT 0" for field in COUNT_FIELDS
    )
)


class OpponentStore:
    """Almacén SQLite de rivales y sus observaciones acumuladas."""

    def __init__(self, db_path: Union[str, Path, None] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._migrate_columns()
        self._conn.commit()

    def _migrate_columns(self) -> None:
        """Añade a ``observations`` las columnas de conteo que falten.

        El esquema se crea con ``CREATE TABLE IF NOT EXISTS``: una
        base creada por una versión anterior NO gana sola las
        columnas nuevas (p. ej. las de 3-bet de 2026-11-05). Esta
        migración es idempotente y no toca los datos existentes:
        cada columna nueva nace en 0.
        """
        existing = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(observations)")
        }
        for field in COUNT_FIELDS:
            if field not in existing:
                self._conn.execute(
                    f"ALTER TABLE observations ADD COLUMN {field} "
                    "INTEGER NOT NULL DEFAULT 0"
                )

    # -- ciclo de vida -------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "OpponentStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- escritura ------------------------------------------------------
    def _player_id(self, name: str, notes: Optional[str] = None) -> int:
        now = _now()
        self._conn.execute(
            "INSERT INTO players (name, notes, created_at, updated_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET updated_at = excluded.updated_at",
            (name, notes or "", now, now),
        )
        if notes:
            self._conn.execute(
                "UPDATE players SET notes = ? WHERE name = ?", (notes, name)
            )
        row = self._conn.execute(
            "SELECT id FROM players WHERE name = ?", (name,)
        ).fetchone()
        return int(row["id"])

    def upsert_observation(
        self,
        name: str,
        observed_on: Optional[str] = None,
        notes: Optional[str] = None,
        **counts: int,
    ) -> int:
        """Agrega un bloque de observación a un jugador (creándolo si no
        existe) y devuelve el id de la observación. Los totales del
        jugador SUMAN todos sus bloques; nada se sobrescribe."""
        clean_name = _clean_name(name)
        clean = _validate_counts(counts, context=f"observación de {clean_name!r}")
        player_id = self._player_id(clean_name, notes)
        columns = ", ".join(COUNT_FIELDS)
        placeholders = ", ".join("?" for _ in COUNT_FIELDS)
        cursor = self._conn.execute(
            f"INSERT INTO observations (player_id, observed_on, {columns}, created_at) "
            f"VALUES (?, ?, {placeholders}, ?)",
            (
                player_id,
                observed_on,
                *(clean.get(field, 0) for field in COUNT_FIELDS),
                _now(),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid)

    def set_notes(self, name: str, notes: str) -> None:
        """Crea el jugador si hace falta y fija/actualiza sus notas."""
        clean_name = _clean_name(name)
        self._player_id(clean_name, notes)
        self._conn.commit()

    # -- lectura --------------------------------------------------------
    def get_totals(self, name: str) -> dict:
        """Suma de todas las observaciones del jugador, con su nombre.

        Jugador inexistente: totales en cero (no es error; clasificarlo
        da ``SIN_DATOS``)."""
        clean_name = _clean_name(name)
        sums = ", ".join(
            f"COALESCE(SUM(o.{field}), 0) AS {field}" for field in COUNT_FIELDS
        )
        row = self._conn.execute(
            f"SELECT {sums} FROM players p "
            "LEFT JOIN observations o ON o.player_id = p.id WHERE p.name = ?",
            (clean_name,),
        ).fetchone()
        totals: dict = {"name": clean_name}
        for field in COUNT_FIELDS:
            totals[field] = int(row[field]) if row is not None else 0
        return totals

    def list_players(self) -> list[dict]:
        """Jugadores registrados: nombre, manos vistas y nº de bloques."""
        rows = self._conn.execute(
            "SELECT p.name AS name, "
            "COALESCE(SUM(o.manos_vistas), 0) AS hands_seen, "
            "COUNT(o.id) AS observations "
            "FROM players p LEFT JOIN observations o ON o.player_id = p.id "
            "GROUP BY p.id ORDER BY p.name"
        ).fetchall()
        return [
            {
                "name": row["name"],
                "hands_seen": int(row["hands_seen"]),
                "observations": int(row["observations"]),
            }
            for row in rows
        ]

    def classify(self, name: str) -> dict:
        """Perfil del jugador (contrato del cerebro) desde sus totales."""
        totals = self.get_totals(name)
        return profile_from_totals(totals["name"], totals)

    # -- importación ------------------------------------------------------
    def import_csv(self, path: Union[str, Path]) -> dict:
        """Importa observaciones desde un CSV (una fila = un bloque).

        Encabezados en español o inglés (ver ``_HEADER_ALIASES``);
        separador coma, punto y coma o tabulador (detectado). Las
        celdas vacías cuentan como campo ausente. Las filas sin nombre
        o con un número inválido se saltan y se reportan en el conteo
        ``skipped`` del resultado: nada se importa a medias en silencio.
        """
        csv_path = Path(path)
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(handle, dialect=dialect)
            if reader.fieldnames is None:
                raise OpponentDataError(f"CSV sin encabezados: {csv_path}")
            header_map: dict[str, str] = {}
            for raw in reader.fieldnames:
                if raw is None:
                    continue
                key = raw.strip().lower().replace(" ", "_")
                if key in _HEADER_ALIASES:
                    header_map[raw] = _HEADER_ALIASES[key]

            imported = 0
            skipped = 0
            players: set[str] = set()
            for row in reader:
                record: dict[str, object] = {}
                for raw_key, value in row.items():
                    if raw_key in header_map and value is not None:
                        record[header_map[raw_key]] = value.strip()
                name = record.get("name")
                if not isinstance(name, str) or not name:
                    skipped += 1
                    continue
                counts: dict[str, int] = {}
                valid = True
                for field in COUNT_FIELDS:
                    raw_value = record.get(field)
                    if raw_value in (None, ""):
                        continue
                    try:
                        counts[field] = int(float(str(raw_value)))
                    except (TypeError, ValueError):
                        valid = False
                        break
                    if counts[field] < 0:
                        valid = False
                        break
                if not valid:
                    skipped += 1
                    continue
                observed_on = record.get("observed_on") or None
                notes = record.get("notes") or None
                self.upsert_observation(
                    name,
                    observed_on=str(observed_on) if observed_on else None,
                    notes=str(notes) if notes else None,
                    **counts,
                )
                imported += 1
                players.add(name.strip())
        return {
            "imported": imported,
            "skipped": skipped,
            "players": sorted(players),
        }
