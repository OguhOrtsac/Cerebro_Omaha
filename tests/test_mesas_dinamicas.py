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
            num_seats_for_snapshot({"asientos": 5}), 5)
        # Sin declarar: el asiento ocupado más alto, con suelo 5.
        self.assertEqual(
            num_seats_for_snapshot({"seats": asientos(2)}), 5)
        self.assertEqual(
            num_seats_for_snapshot({"seats": asientos(7)}), 7)
        for malo in (4, 8, "7", True):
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
        table_id, _, _ = resolve_event_table(
            self.store, snapshot(table_key=101))
        with self.assertRaises(TableResolutionError) as ctx:
            resolve_event_table(
                self.store, snapshot(table_key=101,
                                     table=table_id + 5))
        self.assertEqual(ctx.exception.code, "HUELLA_NO_COINCIDE")
        self.assertEqual(ctx.exception.status, 409)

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


class TestMesasDinamicasServidor(unittest.TestCase):
    """El flujo completo por HTTP: login, primer avistamiento,
    letras A/B/C, creación de mesa y asientos 5/6/7."""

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

    def test_cuarto_jugador_sin_letra(self):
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
        self.assertEqual(status, 401, payload)
        self.assertEqual(payload.get("code"), "LLAVE_INVALIDA",
                         payload)
        letras = {a["usuario"]: a["letra"]
                  for a in self._panel.assignments(p1["table"])}
        self.assertEqual(letras, {"jugador1": "A", "jugador2": "B",
                                  "jugador3": "C"})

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

    # -- asientos 5/6/7 -------------------------------------------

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

    def test_un_snapshot_distinto_despues_no_lo_aplica_la_union(self):
        # PUNTO ABIERTO (regla preexistente de la unión, no de
        # este cambio): un snapshot posterior cuya parte pública
        # difiere de la ya aplicada es ALARMA
        # (snapshot_publico_discrepa) y NO se aplica — la parte
        # pública ya aplicada manda. Por eso una mesa que nace
        # de 5 NO crece a 7 por un snapshot posterior en el flujo
        # vivo: el crecimiento solo ocurre si la mesa NACE con
        # los 7 asientos (primer snapshot) o si el snapshot llega
        # al receptor por otra vía. Cerrar esto exige una regla
        # nueva en la unión (p. ej. «un snapshot que solo AÑADE
        # asientos es un cambio de elenco, no una mala lectura»),
        # decisión del Ingeniero, no de este cambio.
        status, p1 = self._post(
            snapshot(table_key=555, num_seats=5, seats=asientos(5),
                     session="ses-5", seq=1), "jugador1")
        self.assertEqual(status, 200, p1)
        table_id = p1["table"]
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)
        status, p2 = self._post(
            snapshot(table_key=555, seats=asientos(7),
                     session="ses-5", seq=2), "jugador1")
        self.assertEqual(status, 200, p2)
        self.assertFalse(p2.get("applied"), p2)
        self.assertTrue(p2.get("union_discrepancy"), p2)
        self.assertEqual(self._tabla(table_id)["num_seats"], 5)

    def test_asiento_8_se_rechaza(self):
        seats = asientos(7) + [{"seat": 8, "kind": "rival",
                                "name": "J8", "stack": 2000.0}]
        status, payload = self._post(
            snapshot(table=self.mesa_prueba, seats=seats,
                     session="ses-8"), "jugador1")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload.get("error", {}).get("code"),
                         "SNAPSHOT_INVALIDO", payload)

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

    def test_huella_mas_table_distinto_409(self):
        _, p1 = self._post(
            snapshot(table_key=101, num_seats=6, seats=asientos(3),
                     session="ses-j1"), "jugador1")
        status, payload = self._post(
            snapshot(table_key=101, table=p1["table"] + 9,
                     num_seats=6, seats=asientos(3),
                     session="ses-j2"), "jugador2")
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload.get("error", {}).get("code"),
                         "HUELLA_NO_COINCIDE", payload)


if __name__ == "__main__":
    unittest.main()
