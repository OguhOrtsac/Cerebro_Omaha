"""GRABADOR DE MANOS REALES — observador puro del enchufe de datos.

Diseño declarado en ``docs/manos_reales.md`` (ese documento manda;
esto es su implementación). El grabador escucha los eventos que el
receptor del enchufe (``feed_core.FeedHub``) YA validó y aplicó, y
persiste cada mano en SQLite tal cual ocurrió: descriptor de mesa,
elenco con roles (yo/compañero/rival), cartas conocidas, boards
por calle, la SECUENCIA COMPLETA de acciones (asiento, calle,
tipo, fichas añadidas, total de calle, bote antes, por igualar),
ganadores y premios, neto por asiento y neto del equipo, con el
tamaño de equipo detectado por mano (1, 2 o 3).

REGLA DE ORO: el grabador NUNCA rompe una mano. Es un observador:
no escribe en la sesión ni decide nada; si algo falla dentro de
él, anota el error y sigue (el hub además lo envuelve en su propio
try/except). Si la base no se puede abrir, nace «roto» y observar
es un no-op que solo cuenta el fallo.

CAPTURA DEL HISTORIAL (etapa 1.5, 2026-12-06): el grabador además
persiste lo que la etapa 1 del historial declaró hueco —
(a) cada consejo ENVIADO, en la tabla ``decisiones`` (método
``record_decision``, llamado desde el camino de envío: consejo,
equity, sims, modelo/marcha vigente y, cuando el jugador actúa en
esa calle, si lo siguió); (b) los stats de sala por rival y por
mano en ``rival_stats_mano``, con el ``player_id`` de sala como
identidad estable; (c) las cartas MOSTRADAS de los rivales en
showdown, que llegan en el evento ``hand_end`` (``shown_cards``)
y se guardan en su asiento. Todo es captura: nada de esto altera
una decisión del cerebro.

Sin dependencias nuevas: solo la librería estándar, como el resto
de ``app_local``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

#: Nombres de posición entre los asientos OCUPADOS desde el botón.
#: ESPEJO de ``feed_core.position_name`` (la convención declarada
#: del enchufe); un test de este módulo exige que ambas coincidan
#: para todo conteo de 2 a 6 — si la convención cambia allá, el
#: test lo canta aquí.
_POSITION_TABLE = {
    2: ("BTN", "BB"),
    3: ("BTN", "SB", "BB"),
    4: ("BTN", "SB", "BB", "UTG"),
    5: ("BTN", "SB", "BB", "UTG", "CO"),
    6: ("BTN", "SB", "BB", "UTG", "MP", "CO"),
}

TEAM_KINDS = ("yo", "compañero")


def position_name(occupied: list[int], button, seat: int):
    """Nombre de posición del asiento entre los OCUPADOS de la mesa."""
    if button is None or seat not in occupied:
        return None
    order = sorted(occupied)
    start = order.index(button) if button in order else 0
    rotated = order[start:] + order[:start]
    if seat not in rotated:
        return None
    names = _POSITION_TABLE.get(len(rotated))
    if names is None:
        return None
    return names[rotated.index(seat)]


def _money(value) -> float:
    return round(float(value), 2)


def _opt_money(value):
    """Como ``_money`` pero tolerante: lo ausente queda NULL."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _opt_float(value):
    """Un float o None: para campos de captura que pueden faltar."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _player_id_text(value):
    """El ``player_id`` de sala como texto (la identidad estable
    del rival): la sala lo manda como entero o como cadena; en la
    base manda una sola forma para que el historial acumule al
    mismo rival entre sesiones."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(int(value)) if float(value).is_integer() \
            else str(value)
    text = str(value).strip()
    return text or None


#: Claves con las que un dict de stats de sala puede traer el
#: número de manos que lo respalda (el contrato pide los stats
#: «tal cual los muestra la sala», con su etiqueta y ese número;
#: la forma exacta la pone la sala, así que se busca con
#: tolerancia y lo que no se reconozca queda solo en el JSON).
_STATS_N_KEYS = ("hands", "manos", "n_hands", "num_hands",
                 "manos_respaldo", "hands_played", "total_hands",
                 "n", "hand_count")


def _stats_n_manos(stats):
    """El nº de manos que respalda los stats, si viene dentro."""
    if not isinstance(stats, dict):
        return None
    for key, value in stats.items():
        if str(key).strip().lower() in _STATS_N_KEYS \
                and isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            return int(value)
    return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS manos (
    id INTEGER PRIMARY KEY,
    registrada_en TEXT NOT NULL,
    cerrada_en TEXT,
    table_id INTEGER NOT NULL,
    sesion_feed TEXT,
    hand_id TEXT,
    variant TEXT,
    boards INTEGER,
    formato TEXT,
    sb REAL,
    bb REAL NOT NULL DEFAULT 1.0,
    button INTEGER,
    equipo INTEGER NOT NULL DEFAULT 1,
    parcial INTEGER NOT NULL DEFAULT 0,
    cerrada TEXT NOT NULL DEFAULT 'abierta',
    verificacion TEXT,
    bote_total REAL,
    neto_equipo REAL,
    neto_equipo_bb REAL,
    boards_json TEXT,
    ganadores_json TEXT,
    premios_json TEXT,
    cartas_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_manos_sesion ON manos (sesion_feed);
CREATE INDEX IF NOT EXISTS idx_manos_cerrada ON manos (cerrada);
CREATE TABLE IF NOT EXISTS mano_asientos (
    mano_id INTEGER NOT NULL REFERENCES manos (id),
    seat INTEGER NOT NULL,
    kind TEXT,
    name TEXT,
    posicion TEXT,
    stack_inicio REAL,
    stack_fin REAL,
    aportado REAL NOT NULL DEFAULT 0,
    premio REAL,
    neto REAL,
    cartas_json TEXT,
    mostrado INTEGER NOT NULL DEFAULT 0,
    foldeado INTEGER NOT NULL DEFAULT 0,
    player_id TEXT,
    PRIMARY KEY (mano_id, seat)
);
CREATE TABLE IF NOT EXISTS mano_acciones (
    mano_id INTEGER NOT NULL REFERENCES manos (id),
    seq INTEGER NOT NULL,
    seat INTEGER,
    calle TEXT NOT NULL,
    tipo TEXT NOT NULL,
    monto REAL NOT NULL DEFAULT 0,
    total_calle REAL,
    bote_antes REAL,
    por_igualar REAL,
    PRIMARY KEY (mano_id, seq)
);
CREATE TABLE IF NOT EXISTS decisiones (
    id INTEGER PRIMARY KEY,
    mano_id INTEGER NOT NULL REFERENCES manos (id),
    seat INTEGER NOT NULL,
    calle TEXT NOT NULL,
    tipo TEXT NOT NULL,
    por_igualar REAL,
    bote_antes REAL,
    pot_odds REAL,
    equity REAL,
    equity_ajustada REAL,
    veredicto TEXT,
    firma TEXT,
    costo_bb REAL,
    equity_exacta REAL,
    veredicto_exacto TEXT,
    sims INTEGER,
    detalle_json TEXT,
    modelo TEXT,
    seguida INTEGER,
    accion_real TEXT
);
CREATE INDEX IF NOT EXISTS idx_decisiones_mano ON decisiones (mano_id);
CREATE TABLE IF NOT EXISTS rival_stats_mano (
    mano_id INTEGER NOT NULL REFERENCES manos (id),
    seat INTEGER NOT NULL,
    player_id TEXT,
    name TEXT,
    stats_json TEXT,
    n_manos INTEGER,
    PRIMARY KEY (mano_id, seat)
);
CREATE INDEX IF NOT EXISTS idx_rival_stats_player
    ON rival_stats_mano (player_id);
CREATE TABLE IF NOT EXISTS registro_errores (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    table_id INTEGER,
    detalle TEXT
);
"""


def _familia_accion(tipo) -> str:
    """Familia de una acción para el apareo consejo↔acción real.

    El consejo del cerebro nombra RAISE a toda subida, pero en
    la mesa la misma jugada sin apuesta previa se registra como
    BET (y viceversa según la ruta): son la misma familia y
    cuentan como consejo seguido. Todo lo demás se compara por
    su nombre. Sin este mapeo, la columna ``seguida`` marcaba
    como no seguidos los consejos de subida que el jugador sí
    ejecutó como apuesta (verificación 2026-12-08: 112
    decisiones mal marcadas en la base viva).
    """
    t = str(tipo or "").strip().lower()
    return "raise" if t in ("bet", "raise") else t


class _HandTrack:
    """Reconstrucción en memoria de la mano en curso de una mesa."""

    def __init__(self) -> None:
        self.mano_id: int | None = None
        self.hand_id = None
        self.session_id = None
        self.equipo = 1
        self.button = None
        self.parcial = False
        self.street = "preflop"
        self.seats: dict[int, dict] = {}
        self.known_cards: dict[int, list[str]] = {}
        self.boards: list[list[str]] = [[]]
        self.street_bet: dict[int, float] = {}
        self.current_bet = 0.0
        self.folded: set[int] = set()
        self.seq = 0


class _TableTrack:
    def __init__(self) -> None:
        self.descriptor: dict = {}
        self.cast: dict[int, dict] = {}
        self.hand: _HandTrack | None = None


class HandRecorder:
    """El grabador: persiste manos del enchufe en SQLite.

    ``observe(table_id, event, payload)`` es la única entrada del
    hub; el resto son lecturas para estado y pruebas. Nada de lo
    que hace este objeto puede propagar una excepción al hub.
    """

    def __init__(self, db_path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._tracks: dict[int, _TableTrack] = {}
        self.errors = 0
        self.hands_closed = 0
        self.broken = False
        self.broken_reason: str | None = None
        self._conn: sqlite3.Connection | None = None
        try:
            path = Path(self.db_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                self.db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            with self._lock:
                self._conn.executescript(SCHEMA)
                self._migrar()
                self._conn.commit()
        except Exception as exc:  # la base no manda: nace roto y calla
            self.broken = True
            self.broken_reason = f"{type(exc).__name__}: {exc}"
            self._conn = None

    def _migrar(self) -> None:
        """Migración de la captura (etapa 1.5): las bases creadas
        con el esquema anterior (la del servidor en vivo incluida)
        ganan las columnas nuevas sin perder una fila — el CREATE
        de arriba solo cubre bases nuevas, así que aquí se añade
        lo que falte, columna a columna, solo si falta."""
        def columnas(tabla: str) -> set:
            return {r[1] for r in self._conn.execute(
                f"PRAGMA table_info({tabla})")}

        faltan = (
            ("mano_asientos", "player_id", "TEXT"),
            ("decisiones", "modelo", "TEXT"),
            ("decisiones", "seguida", "INTEGER"),
            ("decisiones", "accion_real", "TEXT"),
        )
        for tabla, columna, tipo in faltan:
            if columna not in columnas(tabla):
                self._conn.execute(
                    f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")

    # ------------------------------------------------------------------
    # estado / cierre
    # ------------------------------------------------------------------
    def status(self) -> dict:
        with self._lock:
            manos = abiertas = 0
            if self._conn is not None:
                try:
                    manos = self._conn.execute(
                        "SELECT COUNT(*) FROM manos").fetchone()[0]
                    abiertas = self._conn.execute(
                        "SELECT COUNT(*) FROM manos WHERE cerrada = "
                        "'abierta'").fetchone()[0]
                except Exception:
                    pass
            return {
                "db_path": self.db_path,
                "broken": self.broken,
                "broken_reason": self.broken_reason,
                "errors": self.errors,
                "hands_recorded": manos,
                "hands_open": abiertas,
                "hands_closed": self.hands_closed,
            }

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    # ------------------------------------------------------------------
    # captura del historial (etapa 1.5): el consejo enviado
    # ------------------------------------------------------------------
    def record_decision(self, table_id: int, datos: dict) -> bool:
        """Registra un consejo que SÍ se envió, en ``decisiones``.

        Lo llama el camino de envío (feed_server) tras un envío
        bueno — nunca el cálculo: un consejo calculado y frenado
        (duplicado, rancio, ilegal) no es un consejo dado y no se
        graba. ``datos``: seat, street, action, amount, equity,
        adjusted_equity, sims, modelo, por_igualar, bote_antes,
        pot_odds, firma, letra, perfil, razon. La fila nace sin
        marca; cuando el jugador actúa en esa calle, ``_on_action``
        la aparea (ver ``_marcar_decision``). Como todo el
        grabador: NUNCA lanza — devuelve False si no se pudo.
        """
        try:
            if self.broken or self._conn is None:
                return False
            seat = datos.get("seat")
            action = str(datos.get("action") or "").strip()
            if seat is None or not action:
                return False
            with self._lock:
                track = self._tracks.get(int(table_id))
                hand = track.hand if track is not None else None
                if hand is None or hand.mano_id is None:
                    return False
                detalle = {
                    "origen": "consejo_vivo",
                    "accion": action.upper(),
                    "monto": datos.get("amount"),
                    "letra": datos.get("letra"),
                    "perfil": datos.get("perfil"),
                    "razon": datos.get("razon"),
                }
                firma = datos.get("firma")
                self._conn.execute(
                    "INSERT INTO decisiones (mano_id, seat, calle, "
                    "tipo, por_igualar, bote_antes, pot_odds, "
                    "equity, equity_ajustada, firma, sims, "
                    "detalle_json, modelo) VALUES (?, ?, ?, ?, ?, "
                    "?, ?, ?, ?, ?, ?, ?, ?)",
                    (hand.mano_id, int(seat),
                     str(datos.get("street") or hand.street),
                     action.lower(),
                     _opt_money(datos.get("por_igualar")),
                     _opt_money(datos.get("bote_antes")),
                     _opt_float(datos.get("pot_odds")),
                     _opt_float(datos.get("equity")),
                     _opt_float(datos.get("adjusted_equity")),
                     json.dumps(firma, default=str)
                     if firma is not None else None,
                     datos.get("sims"),
                     json.dumps(detalle, ensure_ascii=False),
                     datos.get("modelo")))
                self._conn.commit()
                return True
        except Exception as exc:
            self.errors += 1
            self._log_error(table_id, exc)
            return False

    def _marcar_decision(self, hand: _HandTrack, seat: int,
                         tipo_real: str) -> None:
        """Aparea la acción real con el ÚLTIMO consejo sin marca
        de este asiento en esta calle: ``seguida`` = 1 si el
        jugador hizo lo aconsejado (misma familia de acción),
        0 si hizo otra cosa, y ``accion_real`` guarda lo que hizo.
        Sin consejo previo (actuó antes de que llegara, o nadie le
        aconsejó), no hay nada que marcar."""
        if hand.mano_id is None:
            return
        row = self._conn.execute(
            "SELECT id, tipo FROM decisiones WHERE mano_id = ? "
            "AND seat = ? AND calle = ? AND seguida IS NULL "
            "ORDER BY id DESC LIMIT 1",
            (hand.mano_id, seat, hand.street)).fetchone()
        if row is None:
            return
        self._conn.execute(
            "UPDATE decisiones SET seguida = ?, accion_real = ? "
            "WHERE id = ?",
            (1 if _familia_accion(row["tipo"])
             == _familia_accion(tipo_real) else 0, tipo_real,
             row["id"]))
        self._conn.commit()

    # ------------------------------------------------------------------
    # entrada del hub (NUNCA lanza)
    # ------------------------------------------------------------------
    @staticmethod
    def _unwrap_union_detail(payload: dict) -> dict:
        """Desenvuelve el detalle de la UNIÓN: cuando varias
        pantallas alimentan la mesa, el ack trae el detalle
        verdadero dentro de ``detail.canonical_detail`` (el
        de fuera solo dice «union: applied»). Sin desenvolver,
        los premios del hand_end y los montos de las acciones
        se leían como vacíos y la mano quedaba grabada con
        premio 0 para todos (neto = −aportado)."""
        detail = payload.get("detail")
        if isinstance(detail, dict):
            canonical = detail.get("canonical_detail")
            if isinstance(canonical, dict):
                merged = dict(detail)
                merged.update(canonical)
                payload = dict(payload)
                payload["detail"] = merged
        return payload

    def observe(self, table_id: int, event: dict, payload: dict) -> None:
        try:
            if self.broken or self._conn is None:
                self.errors += 1
                return
            if not isinstance(payload, dict) or not payload.get("ok") \
                    or not payload.get("applied"):
                return  # rechazado o duplicado: no ocurrió (otra vez)
            payload = self._unwrap_union_detail(payload)
            etype = event.get("type")
            handler = {
                "snapshot": self._on_snapshot,
                "hand_start": self._on_hand_start,
                "hero_cards": self._on_hero_cards,
                "board": self._on_board,
                "action": self._on_action,
                "hand_end": self._on_hand_end,
            }.get(etype)
            if handler is None:
                return
            with self._lock:
                handler(int(table_id), event, payload)
        except Exception as exc:
            self.errors += 1
            self._log_error(table_id, exc)

    def _log_error(self, table_id, exc: BaseException) -> None:
        try:
            if self._conn is not None:
                with self._lock:
                    self._conn.execute(
                        "INSERT INTO registro_errores (at, table_id, "
                        "detalle) VALUES (?, ?, ?)",
                        (_now(), table_id,
                         f"{type(exc).__name__}: {exc}"))
                    self._conn.commit()
        except Exception:
            pass  # ni el registro de errores puede romper nada

    # ------------------------------------------------------------------
    # utilidades de reconstrucción
    # ------------------------------------------------------------------
    def _track(self, table_id: int) -> _TableTrack:
        track = self._tracks.get(table_id)
        if track is None:
            track = _TableTrack()
            self._tracks[table_id] = track
        return track

    @staticmethod
    def _photo_hand_seats(payload: dict) -> dict[int, dict]:
        """Asientos vivos de la foto del ack: {seat: fila de sesión}."""
        state = payload.get("state") or {}
        hand = state.get("hand") or {}
        out: dict[int, dict] = {}
        for row in hand.get("seats") or []:
            if row.get("kind") != "empty" and row.get("seat") is not None:
                out[int(row["seat"])] = row
        return out

    def _descriptor_of(self, track: _TableTrack, payload: dict) -> dict:
        detail = payload.get("detail") or {}
        desc = detail.get("descriptor")
        if isinstance(desc, dict):
            track.descriptor.update(
                {k: desc.get(k) for k in
                 ("variant", "boards", "format", "sb", "bb")
                 if desc.get(k) is not None})
        return track.descriptor

    # ------------------------------------------------------------------
    # persistencia
    # ------------------------------------------------------------------
    def _insert_hand(self, table_id: int, track: _TableTrack,
                     hand: _HandTrack, *, parcial: bool) -> None:
        desc = track.descriptor
        bb = _money(desc.get("bb") or 1.0) or 1.0
        cur = self._conn.execute(
            "INSERT INTO manos (registrada_en, table_id, sesion_feed, "
            "hand_id, variant, boards, formato, sb, bb, button, "
            "equipo, parcial, cerrada, boards_json, cartas_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'abierta', "
            "?, ?)",
            (_now(), table_id, hand.session_id, hand.hand_id,
             desc.get("variant"), desc.get("boards"),
             desc.get("format"), desc.get("sb"), bb, hand.button,
             hand.equipo, 1 if parcial else 0,
             json.dumps(hand.boards), json.dumps(
                 {str(s): c for s, c in hand.known_cards.items()})))
        hand.mano_id = cur.lastrowid
        for seat in sorted(hand.seats):
            row = hand.seats[seat]
            self._conn.execute(
                "INSERT INTO mano_asientos (mano_id, seat, kind, name, "
                "posicion, stack_inicio, aportado, cartas_json, "
                "player_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (hand.mano_id, seat, row["kind"], row["name"],
                 position_name(sorted(hand.seats), hand.button, seat),
                 row["stack_start"], row["aportado"],
                 json.dumps(hand.known_cards.get(seat)) if
                 hand.known_cards.get(seat) else None,
                 _player_id_text(row.get("player_id"))))
        self._conn.commit()
        self._persist_rival_stats(hand)

    # ------------------------------------------------------------------
    # captura del historial (etapa 1.5): stats de sala por rival
    # ------------------------------------------------------------------
    def _persist_rival_stats(self, hand: _HandTrack) -> None:
        """Una fila por rival y mano con sus stats de sala.

        Solo se escribe cuando hay algo que guardar (stats o, al
        menos, la identidad de sala): sin dato no se inventa fila.
        Un snapshot posterior dentro de la misma mano refresca la
        fila (INSERT OR REPLACE): manda el dato más fresco."""
        if hand.mano_id is None:
            return
        for seat in sorted(hand.seats):
            row = hand.seats[seat]
            if row.get("kind") != "rival":
                continue
            stats = row.get("stats")
            player_id = _player_id_text(row.get("player_id"))
            if stats is None and player_id is None:
                continue
            self._conn.execute(
                "INSERT OR REPLACE INTO rival_stats_mano (mano_id, "
                "seat, player_id, name, stats_json, n_manos) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (hand.mano_id, seat, player_id, row.get("name"),
                 json.dumps(stats) if stats is not None else None,
                 _stats_n_manos(stats)))
        self._conn.commit()

    def _insert_action(self, hand: _HandTrack, *, seat, calle, tipo,
                       monto, total_calle, bote_antes,
                       por_igualar) -> None:
        hand.seq += 1
        self._conn.execute(
            "INSERT INTO mano_acciones (mano_id, seq, seat, calle, "
            "tipo, monto, total_calle, bote_antes, por_igualar) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (hand.mano_id, hand.seq, seat, calle, tipo, _money(monto),
             _money(total_calle) if total_calle is not None else None,
             _money(bote_antes) if bote_antes is not None else None,
             _money(por_igualar) if por_igualar is not None else None))
        self._conn.commit()

    def _touch_boards_cards(self, hand: _HandTrack) -> None:
        self._conn.execute(
            "UPDATE manos SET boards_json = ?, cartas_json = ? "
            "WHERE id = ?",
            (json.dumps(hand.boards),
             json.dumps({str(s): c
                         for s, c in hand.known_cards.items()}),
             hand.mano_id))
        for seat, cards in hand.known_cards.items():
            self._conn.execute(
                "UPDATE mano_asientos SET cartas_json = ? WHERE "
                "mano_id = ? AND seat = ?",
                (json.dumps(cards), hand.mano_id, seat))
        self._conn.commit()

    # ------------------------------------------------------------------
    # eventos
    # ------------------------------------------------------------------
    def _on_snapshot(self, table_id: int, event: dict,
                     payload: dict) -> None:
        track = self._track(table_id)
        self._descriptor_of(track, payload)
        seats_raw = event.get("seats") or []
        cast: dict[int, dict] = {}
        for entry in seats_raw:
            if isinstance(entry, dict) and entry.get("seat") is not None:
                # Datos lentos del jugador (v2.5 del contrato):
                # identidad de sala y stats CRUDAS tal como la
                # sala las muestra — el grabador los conserva en
                # el elenco para persistirlos por mano (etapa 1.5).
                cast[int(entry["seat"])] = {
                    "kind": entry.get("kind"),
                    "name": entry.get("name"),
                    "stack": _money(entry.get("stack") or 0),
                    "player_id": entry.get("player_id"),
                    "stats": entry.get("stats"),
                }
        if cast:
            track.cast = cast
        hand_event = event.get("hand")
        if hand_event is None:
            if track.hand is not None:
                self._close_hand(table_id, track, cerrada="abandonada")
            return
        # Foto CON mano: si es otra mano, la abierta se abandona y
        # se abre la de la foto como PARCIAL; si es la misma, la
        # foto es de control y solo refresca cartas/boards.
        hand_id = hand_event.get("hand_id")
        if track.hand is not None and track.hand.hand_id == hand_id:
            hand = track.hand
            hand.parcial = True
            self._absorb_snapshot_hand(track, hand, hand_event, payload,
                                       merge=True)
            return
        if track.hand is not None:
            self._close_hand(table_id, track, cerrada="abandonada")
        hand = _HandTrack()
        hand.hand_id = hand_id
        hand.session_id = event.get("session")
        self._absorb_snapshot_hand(track, hand, hand_event, payload,
                                   merge=False)
        track.hand = hand
        self._insert_hand(table_id, track, hand, parcial=True)

    def _absorb_snapshot_hand(self, track: _TableTrack, hand: _HandTrack,
                              hand_event: dict, payload: dict, *,
                              merge: bool) -> None:
        """Carga en el track lo que la foto de la mano declara."""
        detail = payload.get("detail") or {}
        hand.button = hand_event.get("button")
        hand.street = hand_event.get("street") or hand.street
        boards = detail.get("boards")
        if boards is None:
            state_hand = (payload.get("state") or {}).get("hand") or {}
            boards = state_hand.get("boards")
        if boards:
            hand.boards = [list(b) for b in boards]
        known_raw = hand_event.get("known_cards") or {}
        for key, cards in known_raw.items():
            try:
                seat = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(cards, list):
                hand.known_cards[seat] = list(cards)
        photo_seats = self._photo_hand_seats(payload)
        seats_state = {int(e["seat"]): e
                       for e in hand_event.get("seats_state") or []
                       if isinstance(e, dict) and e.get("seat") is not None}
        seats: dict[int, dict] = {}
        for seat, cast_row in track.cast.items():
            live = photo_seats.get(seat) or {}
            foto = seats_state.get(seat) or {}
            previo = hand.seats.get(seat) if merge else None
            aportado = foto.get("hand_bet")
            if aportado is None:
                aportado = previo["aportado"] if previo else 0.0
            seats[seat] = {
                "kind": cast_row["kind"],
                "name": cast_row["name"],
                "stack_start": (previo["stack_start"] if previo else
                                _money(live.get(
                                    "stack", cast_row["stack"]) or 0)
                                + _money(aportado or 0)),
                "aportado": _money(aportado or 0),
                "player_id": cast_row.get("player_id"),
                "stats": cast_row.get("stats"),
            }
            if foto.get("folded") or live.get("folded"):
                hand.folded.add(seat)
        if seats:
            hand.seats = seats
        hand.equipo = sum(1 for r in hand.seats.values()
                          if r["kind"] in TEAM_KINDS) or 1
        hand.street_bet = {s: _money(
            (seats_state.get(s) or {}).get("street_bet") or 0)
            for s in hand.seats}
        hand.current_bet = _money(hand_event.get("current_bet") or 0)
        if merge and hand.mano_id is not None:
            self._touch_boards_cards(hand)
            # El snapshot también puede traer stats de sala más
            # frescos para la mano en curso: se refresca la fila.
            self._persist_rival_stats(hand)

    def _on_hand_start(self, table_id: int, event: dict,
                       payload: dict) -> None:
        track = self._track(table_id)
        if track.hand is not None:
            self._close_hand(table_id, track, cerrada="abandonada")
        self._descriptor_of(track, payload)
        hand = _HandTrack()
        hand.hand_id = event.get("hand_id")
        hand.session_id = event.get("session")
        hand.button = event.get("button")
        desc = track.descriptor
        num_boards = int(desc.get("boards") or 1)
        hand.boards = [[] for _ in range(num_boards)]
        photo_seats = self._photo_hand_seats(payload)
        seats: dict[int, dict] = {}
        for seat, cast_row in track.cast.items():
            live = photo_seats.get(seat) or {}
            stack = live.get("stack")
            if stack is None:
                stack = cast_row["stack"]
            seats[seat] = {"kind": cast_row["kind"],
                           "name": cast_row["name"],
                           "stack_start": _money(stack or 0),
                           "aportado": 0.0,
                           "player_id": cast_row.get("player_id"),
                           "stats": cast_row.get("stats")}
        hand.seats = seats
        hand.equipo = sum(1 for r in seats.values()
                          if r["kind"] in TEAM_KINDS) or 1
        hand.street_bet = {s: 0.0 for s in seats}
        track.hand = hand
        self._insert_hand(table_id, track, hand, parcial=False)

    def _on_hero_cards(self, table_id: int, event: dict,
                       payload: dict) -> None:
        track = self._track(table_id)
        hand = track.hand
        if hand is None:
            return
        hero = next((s for s, r in hand.seats.items()
                     if r["kind"] == "yo"), None)
        cards = event.get("cards")
        if hero is not None and isinstance(cards, list):
            hand.known_cards[hero] = list(cards)
            self._touch_boards_cards(hand)

    def _on_board(self, table_id: int, event: dict,
                  payload: dict) -> None:
        track = self._track(table_id)
        hand = track.hand
        if hand is None:
            return
        detail = payload.get("detail") or {}
        if detail.get("boards"):
            hand.boards = [list(b) for b in detail["boards"]]
        street = event.get("street") or hand.street
        hand.street = street
        hand.street_bet = {s: 0.0 for s in hand.seats}
        hand.current_bet = 0.0
        self._insert_action(hand, seat=None, calle=street, tipo="board",
                            monto=0.0, total_calle=None,
                            bote_antes=sum(r["aportado"]
                                           for r in hand.seats.values()),
                            por_igualar=None)
        self._touch_boards_cards(hand)

    def _on_action(self, table_id: int, event: dict,
                   payload: dict) -> None:
        track = self._track(table_id)
        hand = track.hand
        if hand is None:
            return
        seat = event.get("seat")
        if seat is None or seat not in hand.seats:
            return
        seat = int(seat)
        detail = payload.get("detail") or {}
        added = _money(detail.get("amount") or 0)
        tipo = event.get("action")
        street_bet_before = hand.street_bet.get(seat, 0.0)
        por_igualar = _money(max(0.0, hand.current_bet
                                 - street_bet_before))
        bote_antes = _money(sum(r["aportado"]
                                for r in hand.seats.values()))
        if tipo in ("bet", "raise"):
            total_calle = _money(event.get("amount") or 0)
            added = _money(total_calle - street_bet_before)
        else:
            total_calle = _money(street_bet_before + added)
        self._insert_action(hand, seat=seat, calle=hand.street,
                            tipo=tipo, monto=added,
                            total_calle=total_calle,
                            bote_antes=bote_antes,
                            por_igualar=por_igualar)
        hand.seats[seat]["aportado"] = _money(
            hand.seats[seat]["aportado"] + added)
        hand.street_bet[seat] = total_calle
        if total_calle > hand.current_bet:
            hand.current_bet = total_calle
        if tipo == "fold":
            hand.folded.add(seat)
        if tipo in ("fold", "check", "call", "bet", "raise"):
            # La acción real del jugador apareada con el consejo
            # que se le envió en esta calle (etapa 1.5).
            self._marcar_decision(hand, seat, tipo)

    def _on_hand_end(self, table_id: int, event: dict,
                     payload: dict) -> None:
        track = self._track(table_id)
        hand = track.hand
        if hand is None:
            return
        # Cartas MOSTRADAS de rivales en el showdown (etapa 1.5):
        # el evento las trae en ``shown_cards`` (el traductor CC
        # las recoge de ShowHandRSP; un emisor del enchufe puede
        # mandarlas igual). Se funden en las cartas conocidas
        # ANTES del cierre para que el asiento quede con sus
        # cartas y ``mostrado`` = 1. Solo rivales vivos que no
        # foldearon y cuyas cartas aún no se conocen: lo que ya
        # se sabe no se pisa.
        shown_raw = event.get("shown_cards") or {}
        if isinstance(shown_raw, dict) and shown_raw:
            cambio = False
            for key, cards in shown_raw.items():
                try:
                    seat = int(key)
                except (TypeError, ValueError):
                    continue
                row = hand.seats.get(seat)
                if row is None or row.get("kind") != "rival" \
                        or seat in hand.folded \
                        or seat in hand.known_cards \
                        or not isinstance(cards, list) or not cards:
                    continue
                hand.known_cards[seat] = list(cards)
                cambio = True
            if cambio:
                self._touch_boards_cards(hand)
        detail = payload.get("detail") or {}
        awards_raw = detail.get("hand_end") or {}
        # Guarda de tipo (2026-12-23): el ``hand_end`` del detalle a
        # veces llega como string (JSON sin decodificar) y el
        # ``.items()`` de abajo reventaba con AttributeError, cayendo
        # el cierre ANTES de escribir cartas y neto del héroe: la
        # mano quedaba «abandonada» (cáscara). Espejo de la guarda de
        # ``shown_cards`` de arriba: string JSON válido se decodifica
        # y se usa solo si resulta dict; cualquier otra cosa se trata
        # como {} y la mano se cierra con premios vacíos antes que
        # caerse.
        if isinstance(awards_raw, str):
            try:
                decodificado = json.loads(awards_raw)
            except ValueError:
                decodificado = None
            awards_raw = decodificado if isinstance(
                decodificado, dict) else {}
        elif not isinstance(awards_raw, dict):
            awards_raw = {}
        awards = {int(s): _money(a) for s, a in awards_raw.items()}
        total = _money(detail.get("total") or sum(awards.values()))
        winners = [int(w) for w in event.get("winners") or []]
        self._close_hand(table_id, track, cerrada="hand_end",
                         awards=awards, total=total, winners=winners,
                         payload=payload)

    # ------------------------------------------------------------------
    # cierre de mano
    # ------------------------------------------------------------------
    def _close_hand(self, table_id: int, track: _TableTrack, *,
                    cerrada: str, awards: dict | None = None,
                    total: float | None = None,
                    winners: list | None = None,
                    payload: dict | None = None) -> None:
        hand = track.hand
        track.hand = None
        if hand is None or hand.mano_id is None:
            return
        if cerrada == "hand_end":
            awards = awards or {}
            photo_seats = self._photo_hand_seats(payload or {})
            desc_bb = _money((track.descriptor.get("bb") or 1.0)) or 1.0
            neto_equipo = 0.0
            cuadra = True
            hubo_foto = bool(photo_seats)
            for seat, row in hand.seats.items():
                premio = _money(awards.get(seat, 0.0))
                neto = _money(premio - row["aportado"])
                live = photo_seats.get(seat) or {}
                stack_fin = live.get("stack")
                stack_fin = _money(stack_fin) if stack_fin is not None \
                    else None
                if stack_fin is None or abs(
                        _money(stack_fin - row["stack_start"])
                        - neto) > 0.011:
                    cuadra = False
                self._conn.execute(
                    "UPDATE mano_asientos SET stack_fin = ?, aportado = "
                    "?, premio = ?, neto = ?, mostrado = ?, foldeado = ? "
                    "WHERE mano_id = ? AND seat = ?",
                    (stack_fin, row["aportado"], premio, neto,
                     1 if seat in hand.known_cards else 0,
                     1 if seat in hand.folded else 0,
                     hand.mano_id, seat))
                if row["kind"] in TEAM_KINDS:
                    neto_equipo = _money(neto_equipo + neto)
            verificacion = ("ok" if cuadra else
                            "no_cuadra" if hubo_foto else "sin_foto")
            self._conn.execute(
                "UPDATE manos SET cerrada = ?, cerrada_en = ?, "
                "bote_total = ?, neto_equipo = ?, neto_equipo_bb = ?, "
                "ganadores_json = ?, premios_json = ?, cartas_json = "
                "?, boards_json = ?, verificacion = ? WHERE id = ?",
                (cerrada, _now(), total, neto_equipo,
                 round(neto_equipo / desc_bb, 4),
                 json.dumps(winners or []),
                 json.dumps({str(s): a for s, a in awards.items()}),
                 json.dumps({str(s): c
                             for s, c in hand.known_cards.items()}),
                 json.dumps(hand.boards), verificacion, hand.mano_id))
            self.hands_closed += 1
        else:
            self._conn.execute(
                "UPDATE manos SET cerrada = ?, cerrada_en = ? "
                "WHERE id = ?",
                (cerrada, _now(), hand.mano_id))
        self._conn.commit()
