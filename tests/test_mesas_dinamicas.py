"""Mesas dinámicas (v2.13): la mesa y la letra nacen del primer
avistamiento.

El login solo autentica; la letra se asigna cuando el alimentador
reporta por primera vez la mesa en la que está sentado (en orden
de llegada por huella); el cerebro crea la mesa con la variante,
la ciega y los asientos del primer snapshot. La huella es SOLO el
roomid (el clubid NO forma parte de ella: dos jugadores pueden
entrar a la misma mesa desde clubes distintos). Sin red ni APK:
el servidor real, con panel y enchufe de verdad, sobre bases
temporales.
"""

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from feed_union import (  # noqa: E402
    public_fingerprint,
    snapshot_is_roster_growth,
    snapshot_is_roster_shrink,
    snapshot_is_variant_promotion,
)
from gear_core import GearStore  # noqa: E402
from mesas_dinamicas import (  # noqa: E402
    TableResolutionError,
    num_seats_for_snapshot,
    parse_table_key,
    resolve_event_table,
    table_key_of,
)
from panel_core import PanelStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import (  # noqa: E402
    TableStore,
    build_table_state,
)

LLAVES = {"llave-para-la-A-123456": "A",
          "llave-para-la-B-123456": "B",
          "llave-para-la-C-123456": "C"}


def asientos(n, heroe=1):
    """El elenco de una mesa de ``n`` asientos, héroe en ``heroe``."""
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": 2000.0}
            for s in range(1, n + 1)]


def snapshot(*, table_key=None, table=None, variant="PLO5", bb=20.0,
             seats=None, session="sesion-1", seq=1, screen="jugador1",
             num_seats=None, tid=None, hand_id=None):
    """Un snapshot del contrato, con huella opcional."""
    event = {"type": "snapshot", "table": table, "session": session,
             "seq": seq, "source_screen": screen, "variant": variant,
             "boards": 1, "format": "cash",
             "sb": bb / 2.0 if bb is not None else None, "bb": bb,
             "seats": seats if seats is not None else asientos(2),
             "hand": None}
    if table_key is not None:
        event["table_key"] = table_key
    if num_seats is not None:
        event["num_seats"] = num_seats
    if tid is not None:
        event["tid"] = tid
    if hand_id is not None:
        event["hand_id"] = hand_id
    return event


class TestHuella(unittest.TestCase):
    """La huella es SOLO el roomid (corrección del Ingeniero)."""

    def test_roomid_entero_y_texto(self):
        self.assertEqual(parse_table_key(101), "101")
        self.assertEqual(parse_table_key("101"), "101")
        self.assertEqual(parse_table_key(" 101 "), "101")

    def test_objeto_con_roomid_y_clubid_ignora_el_club(self):
        self.assertEqual(
            parse_table_key({"roomid": 101, "clubid": 7}), "101")
        self.assertEqual(parse_table_key({"roomid": 101}), "101")

    def test_sin_huella(self):
        self.assertIsNone(parse_table_key(None))
        self.assertIsNone(parse_table_key(""))
        self.assertIsNone(parse_table_key({"clubid": 7}))

    def test_forma_antigua_con_clubid_se_rechaza(self):
        with self.assertRaises(TableResolutionError) as ctx:
            parse_table_key("7:101")
        self.assertEqual(ctx.exception.code, "HUELLA_INVALIDA")

    def test_roomid_invalido(self):
        for malo in (0, -3, True, 1.5, "abc", ["101"], {"roomid": 0}):
            with self.assertRaises(TableResolutionError) as ctx:
                parse_table_key(malo)
            self.assertEqual(ctx.exception.code, "HUELLA_INVALIDA")

    def test_table_key_of_prioriza_y_compara(self):
        self.assertEqual(table_key_of({"table_key": 101}), "101")
        self.assertEqual(table_key_of({"huella": "101"}), "101")
        self.assertEqual(table_key_of({"roomid": 101}), "101")
        self.assertEqual(
            table_key_of({"table_key": 101, "huella": "101",
                          "roomid": 101}), "101")
        self.assertIsNone(table_key_of({"clubid": 7}))
        self.assertIsNone(table_key_of({}))
        with self.assertRaises(TableResolutionError) as ctx:
            table_key_of({"table_key": 101, "roomid": 202})
        self.assertEqual(ctx.exception.code, "HUELLA_INVALIDA")

    def test_num_seats_para_el_snapshot(self):
        self.assertEqual(
            num_seats_for_snapshot({"num_seats": 7}), 7)
        self.assertEqual(
            num_seats_for_snapshot({"num_seats": 9}), 9)
        self.assertEqual(
            num_seats_for_snapshot({"num_seats": 8}), 8)
        self.assertEqual(
            num_seats_for_snapshot({"asientos": 5}), 5)
        # Sin declarar: el asiento ocupado más alto, con suelo 5.
        self.assertEqual(
            num_seats_for_snapshot({"seats": asientos(2)}), 5)
        self.assertEqual(
            num_seats_for_snapshot({"seats": asientos(7)}), 7)
        self.assertEqual(
            num_seats_for_snapshot({"seats": asientos(9)}), 9)
        for malo in (4, 10, "9", True):
            with self.assertRaises(TableResolutionError) as ctx:
                num_seats_for_snapshot({"num_seats": malo})
            self.assertEqual(ctx.exception.code,
                             "DESCRIPTOR_INVALIDO")


class TestResolucion(unittest.TestCase):
    """Crear la mesa al primer avistamiento, con un almacén real."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = TableStore(Path(self._tmp.name) / "mesas.sqlite")

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_primer_avistamiento_crea_la_mesa(self):
        event = snapshot(table_key=101, variant="PLO5", bb=20.0,
                         seats=asientos(6), num_seats=6)
        table_id, creada, avisos = resolve_event_table(self.store,
                                                       event)
        self.assertTrue(creada)
        self.assertEqual(avisos, [])
        table = self.store.get_table(table_id)
        self.assertEqual(table["huella"], "101")
        self.assertEqual(table["variant"], "PLO5")
        self.assertEqual(table["big_blind"], 20.0)
        self.assertEqual(table["num_seats"], 6)
        self.assertEqual(table["name"], "Mesa 101")

    def test_segundo_avistamiento_no_crea(self):
        event = snapshot(table_key=101, variant="PLO5", bb=20.0,
                         seats=asientos(6), num_seats=6)
        primero, creada, _ = resolve_event_table(self.store, event)
        self.assertTrue(creada)
        segundo, creada2, _ = resolve_event_table(self.store, event)
        self.assertFalse(creada2)
        self.assertEqual(primero, segundo)

    def test_migracion_sobre_bd_anterior_a_v213(self):
        """Regresión (despliegue a Vultr, 2026-12-01): abrir el almacén
        sobre una BD anterior a v2.13 (sin huella ni num_seats) NO
        debe fallar con «no such column: huella». El índice sobre
        huella se crea DESPUÉS de la migración que añade la columna.
        """
        db_path = Path(self._tmp.name) / "vieja.sqlite"
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "CREATE TABLE tables (id INTEGER PRIMARY KEY, "
            "name TEXT NOT NULL, variant TEXT NOT NULL, "
            "big_blind REAL NOT NULL DEFAULT 1.0, "
            "version INTEGER NOT NULL DEFAULT 0, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO tables (id, name, variant, big_blind, version, "
            "created_at, updated_at) VALUES "
            "(2, 'Mesa de prueba PLO5', 'PLO5', 20.0, 0, 'x', 'x')")
        conn.commit()
        conn.close()
        vieja = TableStore(db_path)
        try:
            cols = {r[1] for r in vieja._conn.execute(
                "PRAGMA table_info(tables)")}
            self.assertIn("huella", cols)
            self.assertIn("num_seats", cols)
            indices = {r[1] for r in vieja._conn.execute(
                "PRAGMA index_list(tables)")}
            self.assertIn("idx_tables_huella", indices)
            # La mesa vieja sigue ahí y se puede crear una con huella.
            self.assertEqual(vieja.get_table(2)["name"],
                             "Mesa de prueba PLO5")
            nueva = vieja.create_table(name="Mesa 101", variant="PLO5",
                                       big_blind=20.0, num_seats=7,
                                       huella="101")
            self.assertEqual(nueva["huella"], "101")
            self.assertEqual(nueva["num_seats"], 7)
            self.assertEqual(vieja.find_by_huella("101")["id"],
                             nueva["id"])
        finally:
            vieja.close()

    def test_huella_distinta_mesa_distinta(self):
        id1, _, _ = resolve_event_table(
            self.store, snapshot(table_key=101))
        id2, creada2, _ = resolve_event_table(
            self.store, snapshot(table_key=202))
        self.assertTrue(creada2)
        self.assertNotEqual(id1, id2)

    def test_sin_huella_devuelve_el_numero(self):
        table_id, creada, _ = resolve_event_table(
            self.store, snapshot(table=2))
        self.assertEqual(table_id, 2)
        self.assertFalse(creada)

    def test_huella_y_numero_que_no_coinciden(self):
        # 2026-12-04 (mesas 17/18): la huella (roomid) manda
        # sobre el nº de mesa (resto de la mesa anterior del
        # alimentador). Ya no se tumba el evento con 409: se
        # resuelve a la mesa de la huella y el conflicto queda
        # como aviso.
        table_id, _, _ = resolve_event_table(
            self.store, snapshot(table_key=101))
        resuelto, creada, avisos = resolve_event_table(
            self.store, snapshot(table_key=101,
                                 table=table_id + 5))
        self.assertEqual(resuelto, table_id)
        self.assertFalse(creada)
        self.assertTrue(any(a.get("code") == "HUELLA_NO_COINCIDE"
                            for a in avisos), avisos)

    def test_evento_sin_snapshot_con_huella_desconocida(self):
        with self.assertRaises(TableResolutionError) as ctx:
            resolve_event_table(
                self.store,
                {"type": "hand_start", "table_key": 404,
                 "session": "s", "seq": 1, "hand_id": "h1",
                 "button": 1, "hand_kind": "normal"})
        self.assertEqual(ctx.exception.code, "MESA_NO_EXISTE")
        self.assertEqual(ctx.exception.status, 404)

    def test_primer_snapshot_sin_variante_o_sin_ciega(self):
        for event in (snapshot(table_key=101, variant=None),
                      snapshot(table_key=101, bb=None)):
            with self.assertRaises(TableResolutionError) as ctx:
                resolve_event_table(self.store, event)
            self.assertEqual(ctx.exception.code,
                             "DESCRIPTOR_INVALIDO")

    def test_tid_distinto_avisa_sin_tumbar(self):
        table_id, creada, avisos = resolve_event_table(
            self.store, snapshot(table_key=303, tid=999))
        self.assertTrue(creada)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0]["code"], "TID_NO_COINCIDE")
        self.assertIn("303", avisos[0]["message"])
        self.assertIn("999", avisos[0]["message"])
        # La huella sigue siendo el roomid.
        self.assertEqual(self.store.get_table(table_id)["huella"],
                         "303")

    def test_tid_igual_no_avisa(self):
        _, _, avisos = resolve_event_table(
            self.store, snapshot(table_key=303, tid=303))
        self.assertEqual(avisos, [])


class TestCrecimientoElenco(unittest.TestCase):
    """La regla de crecimiento de la unión, pura: un snapshot
    que SOLO AÑADE asientos es un cambio de elenco, no una mala
    lectura (v2.13)."""

    def test_solo_anadir_asientos_es_crecimiento(self):
        old = public_fingerprint(
            snapshot(seats=asientos(5)))
        self.assertTrue(snapshot_is_roster_growth(
            old, snapshot(seats=asientos(7))))

    def test_anadir_con_stacks_movidos_sigue_siendo_crecimiento(self):
        # Los stacks cambian durante el juego y NO se comparan.
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(7)
        seats[0]["stack"] = 1800.0
        seats[4]["stack"] = 2600.0
        self.assertTrue(snapshot_is_roster_growth(
            old, snapshot(seats=seats)))

    def test_quitar_un_asiento_no_es_crecimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        self.assertFalse(snapshot_is_roster_growth(
            old, snapshot(seats=asientos(4))))

    def test_cambiar_un_nombre_no_es_crecimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(5)
        seats[2]["name"] = "Otro"
        self.assertFalse(snapshot_is_roster_growth(
            old, snapshot(seats=seats)))

    def test_cambiar_el_descriptor_no_es_crecimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        self.assertFalse(snapshot_is_roster_growth(
            old, snapshot(seats=asientos(7), bb=40.0)))

    def test_mismo_elenco_solo_stacks_no_es_crecimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(5)
        seats[0]["stack"] = 1500.0
        self.assertFalse(snapshot_is_roster_growth(
            old, snapshot(seats=seats)))

    def test_huella_rota_no_es_crecimiento(self):
        self.assertFalse(snapshot_is_roster_growth(
            "no-json", snapshot(seats=asientos(7))))
        self.assertFalse(snapshot_is_roster_growth(
            "", snapshot(seats=asientos(7))))


class TestEncogimientoElenco(unittest.TestCase):
    """La regla de encogimiento de la unión, pura: un snapshot
    que SOLO QUITA asientos es un cambio de elenco, no una mala
    lectura (simétrica al crecimiento, 2026-12-03, rama
    standup-media-mano: el que se levantó en media mano ya no sale
    en la mano siguiente)."""

    def test_solo_quitar_asientos_es_encogimiento(self):
        old = public_fingerprint(
            snapshot(seats=asientos(5)))
        self.assertTrue(snapshot_is_roster_shrink(
            old, snapshot(seats=asientos(4))))

    def test_quitar_con_stacks_movidos_sigue_siendo_encogimiento(self):
        # Los stacks cambian durante el juego y NO se comparan.
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(4)
        seats[0]["stack"] = 1800.0
        seats[3]["stack"] = 2600.0
        self.assertTrue(snapshot_is_roster_shrink(
            old, snapshot(seats=seats)))

    def test_anadir_un_asiento_no_es_encogimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        self.assertFalse(snapshot_is_roster_shrink(
            old, snapshot(seats=asientos(7))))

    def test_cambiar_un_nombre_no_es_encogimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(4)
        seats[2]["name"] = "Otro"
        self.assertFalse(snapshot_is_roster_shrink(
            old, snapshot(seats=seats)))

    def test_cambiar_el_descriptor_no_es_encogimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        self.assertFalse(snapshot_is_roster_shrink(
            old, snapshot(seats=asientos(4), bb=40.0)))

    def test_mismo_elenco_solo_stacks_no_es_encogimiento(self):
        old = public_fingerprint(snapshot(seats=asientos(5)))
        seats = asientos(5)
        seats[0]["stack"] = 1500.0
        self.assertFalse(snapshot_is_roster_shrink(
            old, snapshot(seats=seats)))

    def test_huella_rota_no_es_encogimiento(self):
        self.assertFalse(snapshot_is_roster_shrink(
            "no-json", snapshot(seats=asientos(4))))
        self.assertFalse(snapshot_is_roster_shrink(
            "", snapshot(seats=asientos(4))))


class TestPromocionDobleBoard(unittest.TestCase):
    """La promoción a doble board en la unión, pura: un snapshot
    que declara la misma mesa en _DB (detección por second_board
    en juego) se aplica, no es discrepancia pública."""

    def _promo(self, **kw):
        kw.setdefault("seats", asientos(5))
        ev = snapshot(variant="PLO6", **kw)
        ev["variant"] = "PLO6_DB"
        ev["boards"] = 2
        return ev

    def test_plo6_a_db_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        self.assertTrue(snapshot_is_variant_promotion(
            old, self._promo()))

    def test_plo5_a_db_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO5", seats=asientos(5)))
        ev = snapshot(variant="PLO5", seats=asientos(5))
        ev["variant"] = "PLO5_DB"
        ev["boards"] = 2
        self.assertTrue(snapshot_is_variant_promotion(old, ev))

    def test_stacks_movidos_y_mano_distinta_siguen_siendo_promocion(self):
        # Los stacks cambian durante el juego y la mano la trae el
        # bloque hand de la promoción: no se comparan.
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        ev = self._promo()
        ev["seats"][0]["stack"] = 1800.0
        ev["hand"] = {"hand_id": "x", "street": "preflop",
                      "boards": [[], []]}
        self.assertTrue(snapshot_is_variant_promotion(old, ev))

    def test_bajada_db_a_sencilla_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6_DB", seats=asientos(5)))
        ev = snapshot(variant="PLO6_DB", seats=asientos(5))
        ev["variant"] = "PLO6"
        ev["boards"] = 1
        self.assertFalse(snapshot_is_variant_promotion(old, ev))

    def test_cambio_de_variante_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO5", seats=asientos(5)))
        self.assertFalse(snapshot_is_variant_promotion(
            old, self._promo()))

    def test_mismo_boards_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        ev = self._promo()
        ev["boards"] = 1
        self.assertFalse(snapshot_is_variant_promotion(old, ev))

    def test_cambiar_un_nombre_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        ev = self._promo()
        ev["seats"][2]["name"] = "Otro"
        self.assertFalse(snapshot_is_variant_promotion(old, ev))

    def test_anadir_un_asiento_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        self.assertFalse(snapshot_is_variant_promotion(
            old, self._promo(seats=asientos(6))))

    def test_cambiar_la_ciega_no_es_promocion(self):
        old = public_fingerprint(
            snapshot(variant="PLO6", seats=asientos(5)))
        self.assertFalse(snapshot_is_variant_promotion(
            old, self._promo(bb=40.0)))

    def test_huella_rota_no_es_promocion(self):
        self.assertFalse(snapshot_is_variant_promotion(
            "no-json", self._promo()))
        self.assertFalse(snapshot_is_variant_promotion(
            "", self._promo()))


class TestMesasDinamicasServidor(unittest.TestCase):
    """El flujo completo por HTTP: login, primer avistamiento,
    letras A/B/C, creación de mesa y asientos 5..9."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions: dict[int, TableSession] = {}
        store = TableStore(self.tables_path)
        self.mesa_prueba = store.create_table(
            "Mesa de prueba PLO5", "PLO5", big_blind=20.0)["id"]
        store.close()
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        for i in (1, 2, 3, 4):
            self._panel.create_user(f"jugador{i}", f"secreto{i}")

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        # La mesa de pruebas, como en producción, nace con la
        # fuente externa ACTIVA.
        self._feed.set_mode(self.mesa_prueba, "externa")

        self._old = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
                "_KEYS": dict(LLAVES),
                "_CC": None,
        }.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._old_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()

        self.tokens = {}
        for i in (1, 2, 3, 4):
            usuario = f"jugador{i}"
            status, payload = self._call(
                "_panel_post", "/panel/api/login",
                {"usuario": usuario, "password": f"secreto{i}"})
            self.assertEqual(status, 200, payload)
            self.tokens[usuario] = payload["token"]

    def tearDown(self):
        for name, value in self._old.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._old_open_store
        feed_server._SESSIONS.clear()
        self._panel.close()
        self._tmp.cleanup()

    # -- el manejador, sin red ------------------------------------

    def _call(self, method, path, body, token=None):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        raw = json.dumps(body).encode("utf-8")
        handler.rfile = io.BytesIO(raw)
        headers = {"Content-Length": str(len(raw))}
        if token:
            headers["X-Panel-Token"] = token
        handler.headers = headers
        handler.path = path
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        if method == "_panel_post":
            getattr(handler, method)(path)
        else:
            getattr(handler, method)()
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _post(self, event, usuario):
        # El alimentador firma con su usuario (es lo único estable
        # que tiene antes de tener letra); el servidor lo traduce
        # a su letra en el primer avistamiento.
        event = dict(event)
        event["source_screen"] = usuario
        return self._call("do_POST", "/api/feed/event", event,
                          token=self.tokens[usuario])

    def _tabla(self, table_id):
        store = TableStore(self.tables_path)
        try:
            return store.get_table(int(table_id))
        finally:
            store.close()

    # -- login y latido ya no asignan -----------------------------

    def test_login_y_latido_no_asignan_letra(self):
        status, payload = self._call(
            "_panel_post", "/panel/api/login",
            {"usuario": "jugador1", "password": "secreto1",
             "table": self.mesa_prueba})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["asignaciones"], [])
        status, payload = self._call(
            "_panel_post", "/panel/api/heartbeat",
            {"token": self.tokens["jugador1"],
             "table": self.mesa_prueba})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["asignaciones"], [])
        self.assertEqual(self._panel.assignments(self.mesa_prueba),
                         [])

    # -- primer avistamiento --------------------------------------

    def test_primer_avistamiento_crea_mesa_y_da_A(self):
        status, payload = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3)),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertTrue(payload.get("mesa_creada"), payload)
        self.assertEqual(payload.get("letra"), "A", payload)
        self.assertEqual(payload.get("table_key"), "101", payload)
        table = self._tabla(payload["table"])
        self.assertEqual(table["huella"], "101")
        self.assertEqual(table["variant"], "PLO5")
        self.assertEqual(table["big_blind"], 20.0)
        self.assertEqual(table["num_seats"], 6)
        asign = self._panel.assignments(table["id"])
        self.assertEqual(len(asign), 1)
        self.assertEqual(asign[0]["letra"], "A")
        self.assertEqual(asign[0]["usuario"], "jugador1")

    def test_segundo_y_tercero_reciben_B_y_C(self):
        _, p1 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        _, p2 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j2"), "jugador2")
        self.assertEqual(p2.get("letra"), "B", p2)
        self.assertEqual(p2["table"], p1["table"])
        self.assertNotIn("mesa_creada", p2)
        self.assertTrue(p2.get("applied"), p2)
        _, p3 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j3"), "jugador3")
        self.assertEqual(p3.get("letra"), "C", p3)
        self.assertEqual(p3["table"], p1["table"])
        self.assertTrue(p3.get("applied"), p3)
        letras = {a["usuario"]: a["letra"]
                  for a in self._panel.assignments(p1["table"])}
        self.assertEqual(letras, {"jugador1": "A", "jugador2": "B",
                                  "jugador3": "C"})

    def test_misma_mesa_desde_clubes_distintos_es_la_misma(self):
        # La corrección del Ingeniero: el clubid NO parte la mesa.
        _, p1 = self._post(
            snapshot(table_key={"roomid": 101, "clubid": 7},
                     num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        self.assertEqual(p1.get("letra"), "A", p1)
        _, p2 = self._post(
            snapshot(table_key={"roomid": 101, "clubid": 99},
                     num_seats=6, seats=asientos(3),
                     session="ses-j2"), "jugador2")
        self.assertEqual(p2.get("letra"), "B", p2)
        self.assertEqual(p2["table"], p1["table"])
        self.assertEqual(p2.get("table_key"), "101", p2)
        store = TableStore(self.tables_path)
        try:
            found = store.find_by_huella("101")
            self.assertIsNotNone(found)
            self.assertEqual(int(found["id"]), p1["table"])
        finally:
            store.close()

    def test_huella_distinta_crea_otra_mesa_con_su_A(self):
        _, p1 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        _, p2 = self._post(
            snapshot(table_key=202, num_seats=6, seats=asientos(3),
                     session="ses-j1b"), "jugador1")
        self.assertNotEqual(p2["table"], p1["table"])
        self.assertEqual(p2.get("letra"), "A", p2)
        self.assertTrue(p2.get("mesa_creada"), p2)
        self.assertEqual(self._tabla(p2["table"])["huella"], "202")

    def test_cuarto_jugador_recibe_la_letra_d(self):
        # Antes (tope A/B/C): el cuarto jugador se quedaba
        # sin letra y su evento rebotaba con LLAVE_INVALIDA.
        # Punto 6 de la lista del Ingeniero (2026-12-03):
        # letras de la A a la Z — el cuarto recibe la D y su
        # snapshot se aplica.
        _, p1 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        self._post(snapshot(table_key=101, num_seats=6,
                            seats=asientos(3), session="ses-j2"),
                   "jugador2")
        self._post(snapshot(table_key=101, num_seats=6,
                            seats=asientos(3), session="ses-j3"),
                   "jugador3")
        status, payload = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j4"), "jugador4")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("letra"), "D", payload)
        letras = {a["usuario"]: a["letra"]
                  for a in self._panel.assignments(p1["table"])}
        self.assertEqual(letras, {"jugador1": "A", "jugador2": "B",
                                  "jugador3": "C", "jugador4": "D"})

    # -- compatibilidad con mesas precreadas ----------------------

    def test_snapshot_sin_huella_en_mesa_precreada(self):
        status, payload = self._post(
            snapshot(table=self.mesa_prueba, num_seats=6,
                     seats=asientos(3), session="ses-legacy"),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(payload.get("letra"), "A", payload)
        self.assertEqual(payload["table"], self.mesa_prueba)
        self.assertNotIn("table_key", payload)
        self.assertNotIn("mesa_creada", payload)

    # -- asientos 5..9 -------------------------------------------

    def test_mano_completa_en_mesa_de_7_asientos_con_consejo(self):
        status, snap = self._post(
            snapshot(table_key=777, num_seats=7,
                     seats=asientos(7, heroe=4), session="ses-7",
                     seq=1), "jugador1")
        self.assertEqual(status, 200, snap)
        self.assertTrue(snap.get("applied"), snap)
        self.assertEqual(self._tabla(snap["table"])["num_seats"], 7)
        table_id = snap["table"]

        def ev(seq, **extra):
            event = {"session": "ses-7", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        for event in (
                ev(2, type="hand_start", hand_id="h-7", button=1,
                   hand_kind="normal"),
                ev(3, type="action", seat=2, action="post",
                   amount=10.0),
                ev(4, type="action", seat=3, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        status, hero = self._post(
            ev(5, type="hero_cards", seat=4,
               cards=["As", "Ah", "Kd", "Qc", "Js"]), "jugador1")
        self.assertEqual(status, 200, hero)
        self.assertTrue(hero.get("applied"), hero)
        advice = hero.get("advice") or {}
        self.assertTrue(advice.get("available"), hero)
        self.assertIn(advice["decision"]["action"],
                      ("CALL", "RAISE", "FOLD", "CHECK", "BET"))
        status, payload = self._post(
            ev(6, type="action", seat=4, action="call",
               amount=20.0), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)

    def test_el_receptor_hace_crecer_la_mesa_de_5_a_7(self):
        # El crecimiento vive en _ev_snapshot y funciona cuando el
        # snapshot LLEGA al receptor: una mesa de 5 que ve un
        # asiento 7 crece a 7 (vía interna, sin unión).
        store = TableStore(self.tables_path)
        table = store.create_table("Mesa 555", "PLO5",
                                   big_blind=20.0, num_seats=5,
                                   huella="555")
        store.close()
        table_id = table["id"]
        # La vía interna (alimentador sintético) corre con la
        # fuente en modo «prueba», no «externa».
        self._feed.set_mode(table_id, "prueba")
        status, p1 = self._feed.apply_event(
            snapshot(table=table_id, num_seats=5, seats=asientos(5),
                     session="ses-int", seq=1), internal=True)
        self.assertEqual(status, 200, p1)
        self.assertTrue(p1.get("applied"), p1)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        status, p2 = self._feed.apply_event(
            snapshot(table=table_id, seats=asientos(7),
                     session="ses-int", seq=2), internal=True)
        self.assertEqual(status, 200, p2)
        self.assertTrue(p2.get("applied"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 7)

    def test_un_snapshot_que_solo_anade_asientos_si_se_aplica_y_crece(
            self):
        # Regla v2.13 (decisión del Ingeniero 2026-12-01): un
        # snapshot posterior que SOLO AÑADE asientos es un cambio
        # de elenco, no una mala lectura: SE APLICA y la mesa
        # CRECE (antes era alarma snapshot_publico_discrepa y la
        # mesa se quedaba en 5). Los stacks cambian durante el
        # juego y no se comparan: el segundo snapshot trae los
        # stacks movidos y aun así crece.
        status, p1 = self._post(
            snapshot(table_key=555, num_seats=5, seats=asientos(5),
                     session="ses-5", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        seats7 = asientos(7)
        seats7[0]["stack"] = 1800.0
        seats7[1]["stack"] = 2200.0
        status, p2 = self._post(
            snapshot(table_key=555, num_seats=7, seats=seats7,
                     session="ses-5", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertTrue(p2.get("applied"), p2)
        self.assertFalse(p2.get("union_discrepancy"), p2)
        self.assertTrue(
            (p2.get("detail") or {}).get("roster_growth"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 7)
        ocupados = [s for s in self._tabla(table_id)["seats"]
                    if s["kind"] != "empty"]
        self.assertEqual(len(ocupados), 7)

    def test_mesa_nace_con_7_por_num_seats_con_solo_2_ocupados(self):
        # El caso del Ingeniero: llegar el primero a la mesa y
        # esperar a que lleguen más. La mesa se define por su nº
        # de ASIENTOS físicos, no por cuántos jugadores hay
        # sentados: el primer snapshot trae num_seats=7 (seatNum
        # de la sala) con solo 2 ocupados y la mesa NACE con 7.
        status, payload = self._post(
            snapshot(table_key=559, num_seats=7, seats=asientos(2),
                     session="ses-a", seq=1), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertTrue(payload.get("mesa_creada"), payload)
        self.assertEqual(payload.get("letra"), "A", payload)
        tabla = self._tabla(payload["table"])
        self.assertEqual(tabla["num_seats"], 7)
        self.assertEqual(len(tabla["seats"]), 7)
        ocupados = [s for s in tabla["seats"] if s["kind"] != "empty"]
        self.assertEqual(len(ocupados), 2)
        vacios = [s for s in tabla["seats"] if s["kind"] == "empty"]
        self.assertEqual(len(vacios), 5)

    def test_crecimiento_5_a_7_en_flujo_vivo_con_mano_y_consejo(self):
        # La mesa nace de 5, crece a 7 por un segundo snapshot en
        # el flujo vivo (con la unión), y después se juega una
        # mano completa en la mesa crecida, con consejo.
        status, p1 = self._post(
            snapshot(table_key=561, num_seats=5, seats=asientos(5),
                     session="ses-5-7", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        status, p2 = self._post(
            snapshot(table_key=561, num_seats=7, seats=asientos(7),
                     session="ses-5-7", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertTrue(p2.get("applied"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 7)

        def ev(seq, **extra):
            event = {"session": "ses-5-7", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        for event in (
                ev(3, type="hand_start", hand_id="h-g", button=5,
                   hand_kind="normal"),
                ev(4, type="action", seat=6, action="post",
                   amount=10.0),
                ev(5, type="action", seat=7, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        status, hero = self._post(
            ev(6, type="hero_cards", seat=1,
               cards=["As", "Ah", "Kd", "Qc", "Js"]), "jugador1")
        self.assertEqual(status, 200, hero)
        self.assertTrue(hero.get("applied"), hero)
        advice = hero.get("advice") or {}
        self.assertTrue(advice.get("available"), hero)
        self.assertIn(advice["decision"]["action"],
                      ("CALL", "RAISE", "FOLD", "CHECK", "BET"))
        status, payload = self._post(
            ev(7, type="action", seat=1, action="call",
               amount=20.0), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(self._tabla(table_id)["num_seats"], 7)

    def test_force_bb_fuera_de_turno_se_acepta_sin_mover_el_turno(self):
        # FORCE_BB (2026-12-03, mesa 7 mano #30): el jugador que se
        # acaba de sentar postea la ciega para que lo repartan, y
        # ese posteo llega FUERA DE TURNO por diseño. Antes se
        # rechazaba FUERA_DE_TURNO, sus fichas no entraban al pozo
        # (3 en vez de 5), la subida a 9 se rechazaba SUBIDA_ILEGAL
        # (máx 7) y el turno se congelaba. Ahora se acepta y suma
        # al pozo SIN mover el turno.
        status, snap = self._post(
            snapshot(table_key=778, num_seats=6,
                     seats=asientos(4, heroe=1), session="ses-fbb",
                     seq=1), "jugador1")
        self.assertEqual(status, 200, snap)
        self.assertTrue(snap.get("applied"), snap)
        table_id = snap["table"]

        def ev(seq, **extra):
            event = {"session": "ses-fbb", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        def foto():
            return self._sessions[table_id].snapshot()

        for event in (
                ev(2, type="hand_start", hand_id="h-fbb", button=1,
                   hand_kind="normal"),
                ev(3, type="action", seat=2, action="post",
                   amount=10.0),
                ev(4, type="action", seat=3, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        # Ciegas puestas: bote 30, turno del asiento 4.
        self.assertEqual(foto()["pot_total"], 30.0)
        self.assertEqual(foto()["turn_seat"], 4)
        # FORCE_BB del héroe (asiento 1) fuera de turno: se acepta,
        # el bote sube a 50 y el turno SIGUE en el asiento 4.
        status, payload = self._post(
            ev(5, type="action", seat=1, action="post", amount=20.0),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(foto()["pot_total"], 50.0)
        self.assertEqual(foto()["turn_seat"], 4)
        # El héroe ya puso 20 (= la ciega grande): no tiene nada
        # que igualar cuando le llega el turno.
        status, hero = self._post(
            ev(6, type="hero_cards", seat=1,
               cards=["As", "Ah", "Kd", "Qc", "Js"]), "jugador1")
        self.assertEqual(status, 200, hero)
        self.assertTrue(hero.get("applied"), hero)
        status, payload = self._post(
            ev(7, type="action", seat=4, action="call", amount=20.0),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(foto()["turn_seat"], 1)
        status, payload = self._post(
            ev(8, type="action", seat=1, action="check"), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)

    def test_asiento_no_repartido_no_recibe_turno(self):
        # Mesa 6, mano 22 (2026-12-03): un jugador se sienta en
        # medio de la mano (seatid 5, mourão09) y todavía no juega
        # (sentado después del botón, esperando a que pase): tiene
        # fichas > 0 y está sentado, pero NO está repartido (no en
        # start_info). Antes el cerebro lo contaba como en la mano
        # y esperaba su turno, rechazando a los demás con
        # FUERA_DE_TURNO («Actúa el asiento 6 y el evento trae al
        # 1/2/3/4/5») y el bote quedaba en 0. Con «dealt» en el
        # hand_start, el turno lo salta y la mano fluye.
        status, snap = self._post(
            snapshot(table_key=779, num_seats=6,
                     seats=asientos(6, heroe=1), session="ses-nd",
                     seq=1), "jugador1")
        self.assertEqual(status, 200, snap)
        self.assertTrue(snap.get("applied"), snap)
        table_id = snap["table"]

        def ev(seq, **extra):
            event = {"session": "ses-nd", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        def foto():
            return self._sessions[table_id].snapshot()

        # Mano con 6 sentados pero solo 5 repartidos (el 6 no).
        status, payload = self._post(
            ev(2, type="hand_start", hand_id="h-nd", button=3,
               hand_kind="normal", dealt=[1, 2, 3, 4, 5]),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        # El turno inicial es la SB (asiento 4), no el 6.
        self.assertEqual(foto()["turn_seat"], 4)
        for event in (
                ev(3, type="action", seat=4, action="post",
                   amount=10.0),
                ev(4, type="action", seat=5, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        # Tras la BB, el turno SALTA al 6 (no repartido) y cae en
        # el héroe (asiento 1); el bote trae las ciegas (30).
        self.assertEqual(foto()["turn_seat"], 1)
        self.assertEqual(foto()["pot_total"], 30.0)
        status, hero = self._post(
            ev(5, type="hero_cards", seat=1,
               cards=["As", "Ah", "Kd", "Qc", "Js"]), "jugador1")
        self.assertEqual(status, 200, hero)
        self.assertTrue(hero.get("applied"), hero)
        advice = hero.get("advice") or {}
        self.assertTrue(advice.get("available"), hero)
        # La mano sigue: el héroe iguala y el turno va al 2, nunca
        # al 6.
        status, payload = self._post(
            ev(6, type="action", seat=1, action="call", amount=20.0),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(foto()["turn_seat"], 2)
        status, payload = self._post(
            ev(7, type="action", seat=2, action="call", amount=20.0),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(foto()["turn_seat"], 3)

    def test_quitar_un_asiento_entre_manos_si_se_aplica_y_encoge(self):
        # Regla simétrica al crecimiento (2026-12-03, rama
        # standup-media-mano, vivo mano #554): un snapshot
        # posterior que SOLO QUITA asientos es un cambio de elenco,
        # no una mala lectura: SE APLICA y la mesa ENCOGE (antes
        # era alarma snapshot_publico_discrepa y la mesa se quedaba
        # con el que se fue). Los stacks cambian durante el juego y
        # no se comparan. El nº de asientos FÍSICOS no encoge: la
        # mesa sigue en 5, solo quedan 4 ocupados.
        status, p1 = self._post(
            snapshot(table_key=556, num_seats=5, seats=asientos(5),
                     session="ses-c", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        status, p2 = self._post(
            snapshot(table_key=556, seats=asientos(4),
                     session="ses-c", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertTrue(p2.get("applied"), p2)
        self.assertFalse(p2.get("union_discrepancy"), p2)
        self.assertTrue(
            (p2.get("detail") or {}).get("roster_shrink"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        ocupados = [s for s in self._tabla(table_id)["seats"]
                    if s["kind"] != "empty"]
        self.assertEqual(len(ocupados), 4)

    def test_cambiar_un_jugador_presente_sigue_siendo_alarma(self):
        # Cambiar el nombre de un asiento presente NO es
        # crecimiento: el elenco ya aplicado manda.
        status, p1 = self._post(
            snapshot(table_key=557, num_seats=5, seats=asientos(5),
                     session="ses-d", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        seats = asientos(5)
        seats[2]["name"] = "Otro"
        status, p2 = self._post(
            snapshot(table_key=557, seats=seats,
                     session="ses-d", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertFalse(p2.get("applied"), p2)
        self.assertTrue(p2.get("union_discrepancy"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)

    def test_cambiar_el_descriptor_sigue_siendo_alarma(self):
        # Cambiar la ciega con el mismo elenco NO es crecimiento.
        status, p1 = self._post(
            snapshot(table_key=558, num_seats=5, seats=asientos(5),
                     session="ses-bb", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        status, p2 = self._post(
            snapshot(table_key=558, bb=40.0, seats=asientos(5),
                     session="ses-bb", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertFalse(p2.get("applied"), p2)
        self.assertTrue(p2.get("union_discrepancy"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)

    def test_solo_cambio_de_stacks_es_resync_y_se_aplica(self):
        # Mismo elenco y mismo descriptor, solo stacks movidos.
        # CONTRATO SUPERSEDIDO en la ronda 7 (2026-12-05): esta
        # prueba nació con mesas dinámicas y fijaba que el cambio
        # de solo-stacks «sigue siendo alarma» (la parte pública
        # aplicada manda). Esa regla ES el hueco de la pantalla
        # muda: el snapshot de resync del traductor (recompra
        # tras quebrar, fichas devueltas) no encajaba en ninguna
        # categoría — la huella incluye los stacks y las de
        # elenco no los comparan — y no se aplicaba nunca, ni
        # entre manos; el recomprado quedaba en 0 en la sesión
        # canónica, sin turno ni consejo, con la mesa viva. El
        # contrato nuevo: entre manos, el solo-stacks es
        # RESINCRONIZACIÓN y se aplica (rama stack_resync de
        # _union_snapshot, con el guarda de no rebobinar de
        # crecer/encoger); a media mano espera, como las demás.
        status, p1 = self._post(
            snapshot(table_key=562, num_seats=5, seats=asientos(5),
                     session="ses-st", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        seats = asientos(5)
        seats[0]["stack"] = 1500.0
        seats[4]["stack"] = 2600.0
        status, p2 = self._post(
            snapshot(table_key=562, seats=seats,
                     session="ses-st", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertTrue(p2.get("applied"), p2)
        self.assertFalse(p2.get("union_discrepancy"), p2)
        detail = p2.get("detail") or {}
        self.assertTrue(detail.get("stack_resync"), detail)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        stacks = {row["seat"]: row["stack_bb"]
                  for row in self._tabla(table_id)["seats"]
                  if row["kind"] != "empty"}
        self.assertEqual(stacks[1], 1500.0)
        self.assertEqual(stacks[5], 2600.0)

    def test_crecimiento_en_medio_de_mano_espera(self):
        # El crecimiento no rebobina la mano: si llega en medio
        # de una mano, NO se aplica (alarma con
        # roster_growth_pending) y se aplica con el próximo
        # snapshot entre manos.
        status, p1 = self._post(
            snapshot(table_key=560, num_seats=5, seats=asientos(5),
                     session="ses-e", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]

        def ev(seq, **extra):
            event = {"session": "ses-e", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        for event in (
                ev(2, type="hand_start", hand_id="h-e", button=1,
                   hand_kind="normal"),
                ev(3, type="action", seat=2, action="post",
                   amount=10.0),
                ev(4, type="action", seat=3, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        status, p2 = self._post(
            snapshot(table_key=560, num_seats=7, seats=asientos(7),
                     session="ses-e", seq=5), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertFalse(p2.get("applied"), p2)
        self.assertTrue(p2.get("union_discrepancy"), p2)
        self.assertTrue(p2.get("roster_growth_pending"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        status, payload = self._post(
            ev(6, type="hand_end", hand_id="h-e", winners=[1]),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        status, p3 = self._post(
            snapshot(table_key=560, num_seats=7, seats=asientos(7),
                     session="ses-e", seq=7), "jugador1")
        self.assertEqual(status, 200, p3)
        self.assertTrue(p3.get("applied"), p3)
        self.assertTrue(
            (p3.get("detail") or {}).get("roster_growth"), p3)
        self.assertEqual(self._tabla(table_id)["num_seats"], 7)

    def test_encogimiento_en_medio_de_mano_espera(self):
        # El encogimiento tampoco rebobina la mano: si llega en
        # medio de una mano, NO se aplica (alarma con
        # roster_shrink_pending) y se aplica con el próximo
        # snapshot entre manos.
        status, p1 = self._post(
            snapshot(table_key=561, num_seats=5, seats=asientos(5),
                     session="ses-f", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]

        def ev(seq, **extra):
            event = {"session": "ses-f", "seq": seq,
                     "source_screen": "jugador1", "table": table_id}
            event.update(extra)
            return event

        for event in (
                ev(2, type="hand_start", hand_id="h-f", button=1,
                   hand_kind="normal"),
                ev(3, type="action", seat=2, action="post",
                   amount=10.0),
                ev(4, type="action", seat=3, action="post",
                   amount=20.0)):
            status, payload = self._post(event, "jugador1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        status, p2 = self._post(
            snapshot(table_key=561, seats=asientos(4),
                     session="ses-f", seq=5), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertFalse(p2.get("applied"), p2)
        self.assertTrue(p2.get("union_discrepancy"), p2)
        self.assertTrue(p2.get("roster_shrink_pending"), p2)
        ocupados = [s for s in self._tabla(table_id)["seats"]
                    if s["kind"] != "empty"]
        self.assertEqual(len(ocupados), 5)
        status, payload = self._post(
            ev(6, type="hand_end", hand_id="h-f", winners=[1]),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        status, p3 = self._post(
            snapshot(table_key=561, seats=asientos(4),
                     session="ses-f", seq=7), "jugador1")
        self.assertEqual(status, 200, p3)
        self.assertTrue(p3.get("applied"), p3)
        self.assertTrue(
            (p3.get("detail") or {}).get("roster_shrink"), p3)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        ocupados = [s for s in self._tabla(table_id)["seats"]
                    if s["kind"] != "empty"]
        self.assertEqual(len(ocupados), 4)

    def test_asiento_10_se_rechaza(self):
        seats = asientos(9) + [{"seat": 10, "kind": "rival",
                                "name": "J10", "stack": 2000.0}]
        status, payload = self._post(
            snapshot(table=self.mesa_prueba, seats=seats,
                     session="ses-10"), "jugador1")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload.get("error", {}).get("code"),
                         "SNAPSHOT_INVALIDO", payload)

    def test_asiento_9_se_acepta_y_la_mesa_crece_a_9(self):
        status, payload = self._post(
            snapshot(table_key=559, num_seats=9, seats=asientos(9),
                     session="ses-9"), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertEqual(self._tabla(payload["table"])["num_seats"], 9)

    # -- avisos y errores de resolución ---------------------------

    def test_tid_distinto_avisa_en_la_respuesta(self):
        status, payload = self._post(
            snapshot(table_key=303, tid=999, num_seats=6,
                     seats=asientos(3)), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("mesa_creada"), payload)
        avisos = payload.get("avisos") or []
        self.assertEqual([a["code"] for a in avisos],
                         ["TID_NO_COINCIDE"])

    def test_evento_sin_snapshot_previo_404(self):
        status, payload = self._post(
            {"type": "hand_start", "table_key": 404,
             "session": "ses-404", "seq": 1,
             "source_screen": "jugador1", "hand_id": "h1",
             "button": 1, "hand_kind": "normal"}, "jugador1")
        self.assertEqual(status, 404, payload)
        self.assertEqual(payload.get("error", {}).get("code"),
                         "MESA_NO_EXISTE", payload)

    def test_huella_mas_table_distinto_resuelve_huella(self):
        # 2026-12-04 (mesas 17/18): el nº distinto ya no es 409;
        # la huella manda y el evento se aplica a la mesa de la
        # huella, con el conflicto como aviso.
        _, p1 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        status, payload = self._post(
            snapshot(table_key=101, table=p1["table"] + 9,
                     num_seats=6, seats=asientos(3),
                     session="ses-j2"), "jugador2")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("table"), p1["table"], payload)
        avisos = payload.get("avisos") or []
        self.assertTrue(any(a.get("code") == "HUELLA_NO_COINCIDE"
                            for a in avisos), payload)


if __name__ == "__main__":
    unittest.main()
