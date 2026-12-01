"""Gestor de mesas: mesas persistentes de 6 asientos con ocupantes
manuales (diseño del usuario, 2026-11-04).

El programa abre eligiendo tipo de juego y mesa, con dos caminos:
crear una mesa nueva (con nombre libre) o seleccionar una ya creada.
Cada mesa tiene SEIS asientos fijos que se ocupan A MANO: ``yo``,
``compañero`` (del equipo) o ``rival`` (a los rivales «los sentamos
nosotros mismos», tecleando quién es; si el rival está en la base de
rivales se puede guardar su nombre como ``rival_ref``). El programa
sabe en todo momento cuántos hay sentados y quién es quién
(:meth:`TableStore.counts`).

Persistencia: un archivo SQLite local (``data/tables.sqlite``,
mismo patrón que :mod:`plo6_engine.opponents`), creado al primer
uso. Las mesas sobreviven entre sesiones; el ESTADO DE MANO (bote,
calle, acciones) vive en :mod:`plo6_engine.table_session` y NO se
persiste aquí: esta base guarda la mesa y sus asientos (con el stack
registrado de cada asiento).

Sincronía futura (el equipo juega distribuido, cada quien en su PC):
toda mutación de una mesa incrementa su contador ``version`` (entero,
monótono), y :func:`build_table_state` produce la FOTO JSON completa
de una mesa (mesa + asientos + conteos + estado de mano si se le pasa
la foto de la sesión) con una sola función, sin depender de objetos
internos. Las mutaciones pasan SOLO por los métodos de esta clase y
de ``TableSession``: no hay atajos.

Las variantes son las del motor de mesa: ``PLO5``, ``PLO6`` y sus
doble board (``PLO5_DB`` / ``PLO6_DB``), y ``HOLDEM`` (Texas
Hold'em, 2 cartas, un board, no-limit por defecto) desde la
integración del enchufe v2.9 (2026-11-30).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TABLES_DB_PATH = _PROJECT_ROOT / "data" / "tables.sqlite"

#: Variantes válidas de una mesa (las del banco ``table.py``).
VARIANTS: tuple[str, ...] = ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB",
                             "HOLDEM")

#: Cartas en mano por variante.
HAND_SIZE_BY_VARIANT: dict[str, int] = {
    "PLO5": 5,
    "PLO5_DB": 5,
    "PLO6": 6,
    "PLO6_DB": 6,
    "HOLDEM": 2,
}

SEATS_PER_TABLE = 6

KIND_EMPTY = "empty"
KIND_YO = "yo"
KIND_COMPANERO = "compañero"
KIND_RIVAL = "rival"
#: Tipos de ocupante que se pueden sentar (el vacío no se «sienta»).
OCCUPANT_KINDS: tuple[str, ...] = (KIND_YO, KIND_COMPANERO, KIND_RIVAL)

DEFAULT_STACK_BB = 100.0


class TableDataError(ValueError):
    """Datos de mesa inválidos (asiento ocupado, nombre vacío...)."""


class TableNotFoundError(TableDataError):
    """La mesa pedida no existe."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_table_name(name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        raise TableDataError(f"Nombre de mesa inválido: {name!r}")
    return name.strip()


def _clean_variant(variant: object) -> str:
    if not isinstance(variant, str):
        raise TableDataError(f"Variante inválida: {variant!r}")
    v = variant.strip().upper()
    if v not in VARIANTS:
        raise TableDataError(
            f"Variante desconocida: {variant!r} (válidas: {', '.join(VARIANTS)})"
        )
    return v


def _clean_seat(seat: object) -> int:
    if isinstance(seat, bool) or not isinstance(seat, int):
        raise TableDataError(f"Asiento inválido: {seat!r} (entero 1..{SEATS_PER_TABLE})")
    if not 1 <= seat <= SEATS_PER_TABLE:
        raise TableDataError(
            f"Asiento fuera de rango: {seat} (la mesa tiene {SEATS_PER_TABLE} asientos, 1..{SEATS_PER_TABLE})"
        )
    return seat


def _clean_person_name(name: object, *, context: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise TableDataError(f"Nombre requerido para sentar ({context}): {name!r}")
    return name.strip()


def _clean_big_blind(value: object) -> float:
    """La ciega grande de la mesa, en fichas: puede llevar decimales
    (0.2, 0.8, 1, 2...) porque así son las mesas reales de la sala."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TableDataError(f"Ciega grande inválida: {value!r}")
    bb = round(float(value), 2)
    if bb <= 0:
        raise TableDataError(f"La ciega grande debe ser positiva: {value!r}")
    return bb


def _clean_stack(stack: object, *, context: str) -> float:
    if isinstance(stack, bool) or not isinstance(stack, (int, float)):
        raise TableDataError(f"Stack inválido en {context}: {stack!r}")
    value = round(float(stack), 2)
    if value < 0:
        raise TableDataError(f"Stack negativo en {context}: {stack!r}")
    return value


def counts_from_seats(seats: list[dict]) -> dict:
    """Conteos de una lista de asientos: cuántos hay y quién es quién."""
    sentados = sum(1 for s in seats if s["kind"] != KIND_EMPTY)
    companeros = sum(1 for s in seats if s["kind"] == KIND_COMPANERO)
    rivales = sum(1 for s in seats if s["kind"] == KIND_RIVAL)
    yo = sum(1 for s in seats if s["kind"] == KIND_YO)
    return {
        "sentados": sentados,
        "equipo": yo + companeros,
        "yo": yo,
        "compañeros": companeros,
        "rivales": rivales,
        "vacios": SEATS_PER_TABLE - sentados,
    }


def build_table_state(table: dict, hand_snapshot: Optional[dict] = None) -> dict:
    """FOTO JSON completa y serializable de una mesa.

    ``table`` es el dict de :meth:`TableStore.get_table` (mesa +
    asientos + versión); ``hand_snapshot`` es la foto de la sesión de
    mano (:meth:`TableSession.snapshot`) o ``None`` si aún no hay
    mano en curso en esta copia. Es LA función que una futura capa de
    sincronía necesita: todo el estado de la mesa viaja en este dict.

    Doble board (integración 2026-11-09, ``docs/plo6_doble.md``
    §12): el bloque ``table`` declara ``boards`` (nº de boards de la
    variante) y ``double_board``; y cuando la foto de mano trae sus
    boards, la copia que viaja garantiza las tres vistas — ``boards``
    (las listas por separado, en orden), ``board`` (el primero) y
    ``board2`` (el segundo, o ``None``) — para que el segundo board
    llegue a cualquier lector de la foto, incluida la sincronía. Una
    foto de mano SIN boards (lectores antiguos, fotos sintéticas de
    pruebas) se pasa tal cual, sin inventar claves.
    """
    variant = table["variant"]
    num_boards = 2 if str(variant).endswith("_DB") else 1
    hand = hand_snapshot
    if isinstance(hand_snapshot, dict) and (
            "boards" in hand_snapshot or "board" in hand_snapshot):
        hand = dict(hand_snapshot)
        boards = hand.get("boards")
        if not isinstance(boards, list) or not boards:
            first = hand.get("board") or []
            boards = [list(first)]
            if num_boards == 2:
                second = hand.get("board2") or []
                boards.append(list(second))
        hand["boards"] = [list(b) for b in boards]
        hand["board"] = list(boards[0])
        hand["board2"] = list(boards[1]) if len(boards) > 1 else None
        hand.setdefault("num_boards", len(boards))
        hand.setdefault("double_board", len(boards) == 2)
    return {
        "table": {
            "id": table["id"],
            "name": table["name"],
            "variant": variant,
            "big_blind": table.get("big_blind", 1.0),
            "hand_size": HAND_SIZE_BY_VARIANT[variant],
            "boards": num_boards,
            "double_board": num_boards == 2,
            "created_at": table["created_at"],
        },
        "version": table["version"],
        "counts": counts_from_seats(table["seats"]),
        "seats": [dict(s) for s in table["seats"]],
        "hand": hand,
    }


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tables (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    variant TEXT NOT NULL,
    big_blind REAL NOT NULL DEFAULT 1.0,
    version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seats (
    table_id INTEGER NOT NULL REFERENCES tables (id) ON DELETE CASCADE,
    seat INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'empty',
    name TEXT NOT NULL DEFAULT '',
    rival_ref TEXT,
    stack_bb REAL NOT NULL DEFAULT 100.0,
    PRIMARY KEY (table_id, seat)
);
"""


class TableStore:
    """Almacén SQLite de mesas y sus 6 asientos.

    Cada mutación (crear, sentar, levantar, renombrar, fijar stack,
    borrar) incrementa ``version`` de la mesa: es el contador que una
    futura sincronía compara para saber que algo cambió.
    """

    def __init__(self, db_path: Union[str, Path, None] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_TABLES_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        # Migración: bases creadas antes de la ciega configurable.
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(tables)")}
        if "big_blind" not in cols:
            self._conn.execute(
                "ALTER TABLE tables ADD COLUMN big_blind REAL NOT NULL DEFAULT 1.0"
            )
        self._conn.commit()

    # -- ciclo de vida -------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "TableStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internos --------------------------------------------------------
    def _table_row(self, table_id: int) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM tables WHERE id = ?", (table_id,)
        ).fetchone()
        if row is None:
            raise TableNotFoundError(f"Mesa no encontrada: id {table_id}")
        return row

    def _touch(self, table_id: int) -> None:
        """Incrementa la versión de la mesa (toda mutación pasa por aquí)."""
        self._conn.execute(
            "UPDATE tables SET version = version + 1, updated_at = ? WHERE id = ?",
            (_now(), table_id),
        )

    def bump_version(self, table_id: int) -> int:
        """Incrementa la versión sin tocar asientos (mutaciones de la
        sesión de mano: la sesión es la vía de cambio, pero el contador
        vive en la mesa para que la foto tenga UNA sola versión)."""
        self._table_row(table_id)
        self._touch(table_id)
        self._conn.commit()
        return int(self._table_row(table_id)["version"])

    # -- mesas -----------------------------------------------------------
    def create_table(self, name: str, variant: str = "PLO5", *,
                     big_blind: float = 1.0) -> dict:
        """Crea una mesa con sus 6 asientos vacíos y la devuelve.

        ``big_blind`` es la ciega grande de ESTA mesa, en fichas y con
        decimales si la sala los usa (0.2, 0.8...): el mínimo para
        abrir y la referencia de subida se miden en ella.
        """
        clean_name = _clean_table_name(name)
        clean_variant = _clean_variant(variant)
        clean_bb = _clean_big_blind(big_blind)
        now = _now()
        cursor = self._conn.execute(
            "INSERT INTO tables (name, variant, big_blind, "
            "version, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
            (clean_name, clean_variant, clean_bb, now, now),
        )
        table_id = int(cursor.lastrowid)
        self._conn.executemany(
            "INSERT INTO seats (table_id, seat, kind, name, rival_ref, stack_bb) "
            "VALUES (?, ?, 'empty', '', NULL, ?)",
            [(table_id, seat, DEFAULT_STACK_BB) for seat in range(1, SEATS_PER_TABLE + 1)],
        )
        self._conn.commit()
        return self.get_table(table_id)

    def get_table(self, table_id: int) -> dict:
        """Mesa completa: metadatos + sus 6 asientos en orden."""
        row = self._table_row(table_id)
        seat_rows = self._conn.execute(
            "SELECT seat, kind, name, rival_ref, stack_bb FROM seats "
            "WHERE table_id = ? ORDER BY seat",
            (table_id,),
        ).fetchall()
        seats = [
            {
                "seat": int(r["seat"]),
                "kind": r["kind"],
                "name": r["name"],
                "rival_ref": r["rival_ref"],
                "stack_bb": float(r["stack_bb"]),
            }
            for r in seat_rows
        ]
        return {
            "id": int(row["id"]),
            "name": row["name"],
            "variant": row["variant"],
            "big_blind": float(row["big_blind"]),
            "version": int(row["version"]),
            "created_at": row["created_at"],
            "seats": seats,
        }

    def list_tables(self) -> list[dict]:
        """Todas las mesas creadas, con sus conteos (para seleccionar)."""
        rows = self._conn.execute(
            "SELECT id FROM tables ORDER BY id"
        ).fetchall()
        out = []
        for r in rows:
            table = self.get_table(int(r["id"]))
            out.append(
                {
                    "id": table["id"],
                    "name": table["name"],
                    "variant": table["variant"],
                    "big_blind": table["big_blind"],
                    "version": table["version"],
                    "created_at": table["created_at"],
                    "counts": counts_from_seats(table["seats"]),
                }
            )
        return out

    def rename_table(self, table_id: int, name: str) -> dict:
        self._table_row(table_id)
        clean = _clean_table_name(name)
        self._conn.execute(
            "UPDATE tables SET name = ? WHERE id = ?", (clean, table_id)
        )
        self._touch(table_id)
        self._conn.commit()
        return self.get_table(table_id)

    def delete_table(self, table_id: int) -> None:
        self._table_row(table_id)
        self._conn.execute("DELETE FROM seats WHERE table_id = ?", (table_id,))
        self._conn.execute("DELETE FROM tables WHERE id = ?", (table_id,))
        self._conn.commit()

    # -- asientos ---------------------------------------------------------
    def seat_player(
        self,
        table_id: int,
        seat: int,
        kind: str,
        name: str,
        *,
        rival_ref: Optional[str] = None,
        stack_bb: float = DEFAULT_STACK_BB,
    ) -> dict:
        """Sienta a alguien en un asiento libre y devuelve la mesa.

        Validaciones: asiento 1..6 y libre; tipo yo/compañero/rival;
        nombre obligatorio (a los rivales los sentamos nosotros y hay
        que saber quién es quién); a lo sumo UN asiento «yo» por mesa;
        stack >= 0.
        """
        table = self.get_table(table_id)
        seat_no = _clean_seat(seat)
        if kind not in OCCUPANT_KINDS:
            raise TableDataError(
                f"Tipo de ocupante inválido: {kind!r} (válidos: {', '.join(OCCUPANT_KINDS)})"
            )
        clean_name = _clean_person_name(name, context=f"asiento {seat_no}")
        clean_stack = _clean_stack(stack_bb, context=f"asiento {seat_no}")
        current = table["seats"][seat_no - 1]
        if current["kind"] != KIND_EMPTY:
            raise TableDataError(
                f"El asiento {seat_no} ya está ocupado por {current['name']} "
                f"({current['kind']}): levántalo antes de sentar a otro."
            )
        if kind == KIND_YO and any(s["kind"] == KIND_YO for s in table["seats"]):
            raise TableDataError(
                "Ya hay un asiento «yo» en esta mesa: solo puedes ser tú en un asiento."
            )
        ref = None
        if rival_ref is not None:
            if not isinstance(rival_ref, str) or not rival_ref.strip():
                raise TableDataError(f"rival_ref inválido: {rival_ref!r}")
            ref = rival_ref.strip()
        self._conn.execute(
            "UPDATE seats SET kind = ?, name = ?, rival_ref = ?, stack_bb = ? "
            "WHERE table_id = ? AND seat = ?",
            (kind, clean_name, ref, clean_stack, table_id, seat_no),
        )
        self._touch(table_id)
        self._conn.commit()
        return self.get_table(table_id)

    def unseat(self, table_id: int, seat: int) -> dict:
        """Levanta a quien esté en el asiento (queda vacío)."""
        table = self.get_table(table_id)
        seat_no = _clean_seat(seat)
        current = table["seats"][seat_no - 1]
        if current["kind"] == KIND_EMPTY:
            raise TableDataError(f"El asiento {seat_no} ya está vacío.")
        self._conn.execute(
            "UPDATE seats SET kind = 'empty', name = '', rival_ref = NULL, "
            "stack_bb = ? WHERE table_id = ? AND seat = ?",
            (DEFAULT_STACK_BB, table_id, seat_no),
        )
        self._touch(table_id)
        self._conn.commit()
        return self.get_table(table_id)

    def set_stack(self, table_id: int, seat: int, stack_bb: float) -> dict:
        """Fija el stack registrado de un asiento OCUPADO (re-carga)."""
        table = self.get_table(table_id)
        seat_no = _clean_seat(seat)
        current = table["seats"][seat_no - 1]
        if current["kind"] == KIND_EMPTY:
            raise TableDataError(
                f"El asiento {seat_no} está vacío: siéntalo antes de darle stack."
            )
        clean_stack = _clean_stack(stack_bb, context=f"asiento {seat_no}")
        self._conn.execute(
            "UPDATE seats SET stack_bb = ? WHERE table_id = ? AND seat = ?",
            (clean_stack, table_id, seat_no),
        )
        self._touch(table_id)
        self._conn.commit()
        return self.get_table(table_id)

    def set_big_blind(self, table_id: int, big_blind: float) -> dict:
        """Fija la ciega grande de la mesa (subida de nivel de un
        torneo, v2.9): la mesa nace con la ciega del nivel inicial
        y el nivel vigente es un dato suyo que puede cambiar
        entre manos; la sesión lo lee al construirse."""
        self.get_table(table_id)
        clean_bb = _clean_big_blind(big_blind)
        self._conn.execute(
            "UPDATE tables SET big_blind = ? WHERE id = ?",
            (clean_bb, table_id),
        )
        self._touch(table_id)
        self._conn.commit()
        return self.get_table(table_id)

    # -- lectura combinada --------------------------------------------------
    def counts(self, table_id: int) -> dict:
        """Conteos de la mesa: cuántos hay y quién es quién."""
        return counts_from_seats(self.get_table(table_id)["seats"])
