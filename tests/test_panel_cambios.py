# -*- coding: utf-8 -*-
"""Los cambios del Super Panel del 2026-12-03 (lista del
Ingeniero, puntos 0–11), probados de punta a punta con el
mismo arnés que ``test_panel_cartas_en_vivo`` (el manejador
real, sin red):

- Punto 0/2: Conectados ya NO muere cuando una mesa tiene una
  sola asignación (la vista pedía los asientos de una mesa de
  ``list_tables``, que no los trae) ni cuando una asignación
  quedó huérfana de usuario (bases migradas).
- Punto 6: las letras van de la A a la Z — cuatro pantallas
  del equipo en la misma mesa reciben A, B, C y D.
- Punto 9: el modelo automático es el default POR
  COMPOSICIÓN: solo SUELTO, pareja SUELTO, trío SUELTO.
- Punto 8: el cambio de modelo desde la vista en vivo queda
  pendiente y entra EN LA SIGUIENTE MANO (la mano en curso
  sigue con el modelo viejo); el rival recibe nombre
  persistente ligado a su identidad (player_id de la sala).
  La APLICACIÓN del pendiente al cambiar la mano vive en el
  camino de eventos del feed (territorio de Nena): aquí se
  ejercita llamando al ayudante del panel
  ``_panel_apply_pending_models`` con el evento entrante,
  que es exactamente la línea que el feed invocará.
- Punto 3: el reinicio de estadísticas BORRA la atribución
  (``mano_usuarios``) y guarda el MARCADOR; el atribuidor no
  vuelve a atribuir las manos anteriores al marcador (los
  números no «vuelven solos») y el banco queda intacto.
- Punto 10: las combinaciones medidas salen con sus números
  firmados (+46.40 ± 13.70 en pareja SUELTO) y Hold'em se
  declara «sin medir».
"""

import io
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from feed_keys import generate_keys, load_feed_keys  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore, hash_password  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402


def _elenco(seat, kind, name, stack, player_id=None):
    row = {"seat": seat, "kind": kind, "name": name,
           "stack": stack}
    if player_id is not None:
        row["player_id"] = player_id
    return row


def _estado(seat, stack, street_bet, folded):
    return {"seat": seat, "stack": stack,
            "street_bet": street_bet, "folded": folded}


def snapshot_pareja(*, session, seq, screen, hero_seat, hand_id,
                    street="flop", board=("Kh", "9d", "4c")):
    """La foto de una pantalla del equipo (2 del equipo + 1
    rival con player_id de sala «room-77»)."""
    conocidas = {1: ["As", "Ah", "Kd", "Qc", "Js"],
                 2: ["Ts", "9h", "8d", "7c", "6s"]}
    return {
        "type": "snapshot", "table": None, "session": session,
        "seq": seq, "source_screen": screen, "table_key": 202,
        "variant": "PLO5", "boards": 1, "format": "cash",
        "sb": 10.0, "bb": 20.0, "num_seats": 6,
        "seats": [
            _elenco(1, "yo" if hero_seat == 1 else "compañero",
                    "Hugo", 1980.0),
            _elenco(2, "yo" if hero_seat == 2 else "compañero",
                    "Compa", 1980.0),
            _elenco(3, "rival", "RivalX", 2000.0,
                    player_id="room-77"),
        ],
        "hand": {
            "hand_id": hand_id, "button": 1,
            "street": street, "board": list(board),
            "known_cards": {str(hero_seat):
                            conocidas[hero_seat]},
            "seats_state": [
                _estado(1, 1980.0, 20.0, False),
                _estado(2, 1980.0, 20.0, False),
                _estado(3, 2000.0, 0.0, True),
            ],
            "pot_carried": 60.0, "current_bet": 0.0,
            "turn_seat": None,
        },
    }


def snapshot_equipo4(*, session, seq, screen, hero_seat):
    """La foto de una de CUATRO pantallas del equipo (asientos
    1–4) con dos rivales (5 y 6)."""
    cartas = {1: ["As", "Ah", "Kd", "Qc", "Js"],
              2: ["Ts", "9h", "8d", "7c", "6s"],
              3: ["Ac", "Kc", "Qd", "Jh", "Td"],
              4: ["2s", "3h", "4d", "5c", "6h"]}
    seats = []
    for s in (1, 2, 3, 4):
        seats.append(_elenco(
            s, "yo" if s == hero_seat else "compañero",
            f"Eq{s}", 1980.0))
    seats.append(_elenco(5, "rival", "RivalA", 2000.0,
                         player_id="room-51"))
    seats.append(_elenco(6, "rival", "RivalB", 2000.0,
                         player_id="room-52"))
    return {
        "type": "snapshot", "table": None, "session": session,
        "seq": seq, "source_screen": screen, "table_key": 303,
        "variant": "PLO5", "boards": 1, "format": "cash",
        "sb": 10.0, "bb": 20.0, "num_seats": 6,
        "seats": seats,
        "hand": {
            "hand_id": "mano-equipo4-1", "button": 1,
            "street": "flop", "board": ["Kh", "9d", "4c"],
            "known_cards": {str(hero_seat): cartas[hero_seat]},
            "seats_state": [
                _estado(s, 1980.0, 20.0, False)
                for s in (1, 2, 3, 4)
            ] + [_estado(5, 2000.0, 0.0, True),
                 _estado(6, 2000.0, 0.0, False)],
            "pot_carried": 80.0, "current_bet": 0.0,
            "turn_seat": None,
        },
    }


class PanelCambiosTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self.hands_path = tmp / "manos.sqlite"
        conn = sqlite3.connect(self.hands_path)
        conn.executescript(
            "CREATE TABLE manos (id INTEGER PRIMARY KEY, "
            "table_id INTEGER, sesion_feed TEXT, bb REAL, "
            "cerrada TEXT, neto_equipo REAL, "
            "neto_equipo_bb REAL);"
            "CREATE TABLE mano_asientos (mano_id INTEGER, "
            "seat INTEGER, name TEXT, kind TEXT, neto REAL);")
        conn.commit()
        conn.close()
        self._sessions: dict[int, TableSession] = {}
        self._panel = PanelStore(
            db_path=tmp / "panel.sqlite",
            hands_db_path=self.hands_path)
        self.user_ids = {}
        for i in (1, 2, 3, 4, 5):
            u = self._panel.create_user(f"jugador{i}", "password")
            self.user_ids[f"jugador{i}"] = u["id"]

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
            return build_table_state(
                table, get_session(table).snapshot())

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

        # El GearStore de las pruebas carga los defaults
        # FIRMADOS del repo (como el arranque real, que le
        # pasa la ruta): sin ruta cae al respaldo interno, que
        # no trae mediciones.
        gears = GearStore(
            config_path=None,
            defaults_path=ROOT / "data" / "gear_defaults.json")
        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=gears)

        self._viejos = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": gears,
                "_KEYS": {},
                "_CC": None,
                "_PANEL_CFG": {
                    "admin_usuario": "admin",
                    "admin_password_hash": hash_password(
                        "secreto-admin"),
                },
        }.items():
            self._viejos[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._viejo_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(
            self.tables_path)
        feed_server._SESSIONS.clear()

        self._cookie_admin = self._panel.admin_login(
            feed_server._PANEL_CFG, "admin", "secreto-admin")
        self.tokens = {}
        for i in (1, 2, 3, 4, 5):
            usuario = f"jugador{i}"
            status, payload = self._call(
                "_panel_post", "/panel/api/login",
                {"usuario": usuario, "password": "password"})
            self.assertEqual(status, 200, payload)
            self.tokens[usuario] = payload["token"]

    def tearDown(self):
        for name, value in self._viejos.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._viejo_open_store
        feed_server._SESSIONS.clear()
        self._panel.close()
        self._tmp.cleanup()

    # -- el manejador, sin red ------------------------------------

    def _call(self, method, path, body=None, token=None,
              admin=False):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        raw = json.dumps(body or {}).encode("utf-8")
        handler.rfile = io.BytesIO(raw)
        headers = {"Content-Length": str(len(raw))}
        if token:
            headers["X-Panel-Token"] = token
        if admin:
            headers["Cookie"] = f"panel_admin={self._cookie_admin}"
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

    def _get_admin(self, ruta):
        ruta_base = ruta.split("?", 1)[0]
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {
            "Cookie": f"panel_admin={self._cookie_admin}"}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_get(ruta_base)
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _post(self, event, usuario):
        event = dict(event)
        event["source_screen"] = usuario
        return self._call("do_POST", "/api/feed/event", event,
                          token=self.tokens[usuario])

    def _crear_mesa(self, nombre, variant="PLO5"):
        store = TableStore(self.tables_path)
        try:
            return store.create_table(nombre, variant=variant)["id"]
        finally:
            store.close()

    def _alimentar_pareja(self):
        sesion = "sesion-cambios-1"
        status, payload = self._post(snapshot_pareja(
            session=sesion, seq=1, screen="jugador1", hero_seat=1,
            hand_id="mano-cambios-1"), "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("letra"), "A", payload)
        mesa_id = payload["table"]
        status, payload = self._post(snapshot_pareja(
            session=sesion, seq=1, screen="jugador2", hero_seat=2,
            hand_id="mano-cambios-1"), "jugador2")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("letra"), "B", payload)
        return mesa_id

    # -- punto 0/2: Conectados ya no muere -------------------------

    def test_conectados_con_una_asignacion_no_muere(self):
        mesa_id = self._crear_mesa("Mesa del equipo")
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/asignar",
            {"table": mesa_id,
             "user_id": self.user_ids["jugador1"],
             "letra": "A", "modelo": "BASE"}, admin=True)
        self.assertEqual(status, 200, payload)
        # Antes de la corrección esta lectura moría con
        # KeyError «seats» (la mesa de list_tables no trae
        # asientos) y la conexión caía sin JSON: el panel se
        # quedaba en «Cargando…».
        status, cuerpo = self._get_admin(
            "/panel/api/admin/conectados")
        self.assertEqual(status, 200, cuerpo)
        self.assertEqual(len(cuerpo["mesas"]), 1)
        asign = cuerpo["mesas"][0]["asignaciones"]
        self.assertEqual(len(asign), 1)
        self.assertEqual(asign[0]["letra"], "A")
        self.assertEqual(asign[0]["usuario"], "jugador1")

    def test_asignacion_huerfana_no_tumba_el_panel(self):
        mesa_id = self._crear_mesa("Mesa del equipo")
        uid = self.user_ids["jugador1"]
        self._panel.assign(mesa_id, uid, "A", "BASE",
                           variant="PLO5")
        # El usuario desaparece de la base (bases migradas):
        # la asignación huérfana no debe tumbar las lecturas.
        with self._panel._lock:
            self._panel._conn.execute(
                "DELETE FROM usuarios WHERE id = ?", (uid,))
            self._panel._conn.commit()
        status, cuerpo = self._get_admin(
            "/panel/api/admin/conectados")
        self.assertEqual(status, 200, cuerpo)
        asign = cuerpo["mesas"][0]["asignaciones"]
        self.assertEqual(asign[0]["usuario"], f"u{uid}")
        status, cuerpo = self._get_admin(
            f"/panel/api/admin/mesa?table={mesa_id}")
        self.assertEqual(status, 200, cuerpo)

    # -- punto 6: letras A–Z ----------------------------------------

    def test_cuatro_pantallas_letras_hasta_la_d(self):
        mesa_id = None
        for i, usuario in enumerate(
                ("jugador1", "jugador2", "jugador3", "jugador4"),
                start=1):
            status, payload = self._post(snapshot_equipo4(
                session="sesion-equipo4", seq=1, screen=usuario,
                hero_seat=i), usuario)
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
            mesa_id = payload["table"]
            self.assertEqual(payload.get("letra"),
                             "ABCD"[i - 1], payload)
        asign = self._panel.assignments(mesa_id)
        self.assertEqual([a["letra"] for a in asign],
                         ["A", "B", "C", "D"])

    def test_llaves_generables_para_cualquier_letra(self):
        claves = generate_keys(["A", "B", "C", "D", "E", "Z"])
        self.assertEqual(sorted(claves),
                         ["A", "B", "C", "D", "E", "Z"])
        cargadas, error = load_feed_keys_data(claves)
        self.assertIsNone(error)
        # El mapa cargado va llave → pantalla.
        self.assertEqual(sorted(cargadas.values()),
                         ["A", "B", "C", "D", "E", "Z"])
        self.assertEqual(cargadas[claves["E"]], "E")

    # -- punto 9: default por composición ---------------------------

    def test_modelo_automatico_por_composicion(self):
        mesa_id = self._crear_mesa("Mesa compo")
        a = self._panel.auto_assign(
            self.user_ids["jugador1"], mesa_id, variant="PLO5")
        self.assertEqual(a["modelo"], "SUELTO")  # solo
        b = self._panel.auto_assign(
            self.user_ids["jugador2"], mesa_id, variant="PLO5")
        self.assertEqual(b["modelo"], "SUELTO")  # pareja
        # Al sentarse el segundo NO hay nada que re-estampar:
        # desde el 2026-12-23 el default de solo y el de pareja
        # son el mismo (SUELTO, su orden), así que el primero
        # ya traía el modelo de pareja y no nace pendiente.
        a2 = self._panel.assignment_for_user_on(
            self.user_ids["jugador1"], mesa_id)
        self.assertEqual(a2["modelo"], "SUELTO")
        self.assertIsNone(a2["modelo_pendiente"])
        self._panel.apply_pending_models(mesa_id, "mano-otra")
        a2 = self._panel.assignment_for_user_on(
            self.user_ids["jugador1"], mesa_id)
        self.assertEqual(a2["modelo"], "SUELTO")
        self.assertIsNone(a2["modelo_pendiente"])
        c = self._panel.auto_assign(
            self.user_ids["jugador3"], mesa_id, variant="PLO5")
        self.assertEqual(c["modelo"], "SUELTO")  # trío
        # Nadie queda pendiente: los tres tamaños comparten
        # default (SUELTO) y cada quien nació ya con él.
        por_letra = {a["letra"]: a
                     for a in self._panel.assignments(mesa_id)}
        self.assertIsNone(por_letra["A"]["modelo_pendiente"])
        self.assertIsNone(por_letra["B"]["modelo_pendiente"])
        self.assertIsNone(por_letra["C"]["modelo_pendiente"])
        self._panel.apply_pending_models(mesa_id, "mano-otra")
        for a in self._panel.assignments(mesa_id):
            self.assertEqual(a["modelo"], "SUELTO")
            self.assertIsNone(a["modelo_pendiente"])
        # Hold'em no tiene composición medida: su neutro.
        # Neutro Hold'em = AGRESIVO (2026-12-23): decisión
        # expresa del Ingeniero de las 16:07 — para mesas
        # Hold'em sin asignación manda AGRESIVO; el default
        # del panel se alineó a la traducción por marcha
        # (SUELTO -> AGRESIVO). Antes el neutro era
        # EQUILIBRADO.
        mesa_h = self._crear_mesa("Mesa holdem", variant="HOLDEM")
        h1 = self._panel.auto_assign(
            self.user_ids["jugador1"], mesa_h, variant="HOLDEM")
        h2 = self._panel.auto_assign(
            self.user_ids["jugador2"], mesa_h, variant="HOLDEM")
        self.assertEqual(h1["modelo"], "AGRESIVO")
        self.assertEqual(h2["modelo"], "AGRESIVO")
        # Lo manual NO lo mueve la composición.
        self._panel.assign(mesa_id, self.user_ids["jugador1"],
                           "A", "MUY_SUELTO", variant="PLO5")
        self._panel.auto_assign(
            self.user_ids["jugador4"], mesa_id, variant="PLO5")
        a3 = self._panel.assignment_for_user_on(
            self.user_ids["jugador1"], mesa_id)
        self.assertEqual(a3["modelo"], "MUY_SUELTO")
        self.assertEqual(a3["origen"], "manual")

    def test_composicion_no_entra_a_mitad_de_mano(self):
        mesa_id = self._crear_mesa("Mesa compo mano")
        a = self._panel.auto_assign(
            self.user_ids["jugador1"], mesa_id, variant="PLO5",
            mano_actual="mano-1")
        self.assertEqual(a["modelo"], "SUELTO")  # solo
        b = self._panel.auto_assign(
            self.user_ids["jugador2"], mesa_id, variant="PLO5",
            mano_actual="mano-1")
        self.assertEqual(b["modelo"], "SUELTO")  # pareja
        # Con los tres defaults en SUELTO (2026-12-23) la
        # composición ya no genera pendiente: el primero nació
        # con el modelo que también es el de pareja, en la
        # mano 1 y en la 2 su asignación queda intacta.
        a2 = self._panel.assignment_for_user_on(
            self.user_ids["jugador1"], mesa_id)
        self.assertEqual(a2["modelo"], "SUELTO")
        self.assertIsNone(a2["modelo_pendiente"])
        self.assertIsNone(a2["modelo_pendiente_mano"])
        self.assertEqual(
            self._panel.apply_pending_models(mesa_id, "mano-1"),
            [])
        self.assertEqual(
            self._panel.apply_pending_models(mesa_id, "mano-2"),
            [])
        a2 = self._panel.assignment_for_user_on(
            self.user_ids["jugador1"], mesa_id)
        self.assertEqual(a2["modelo"], "SUELTO")
        self.assertIsNone(a2["modelo_pendiente"])
        # Un pendiente del admin NO lo pisa la composición:
        # el segundo pidió MUY_SUELTO para la siguiente mano
        # y al sentarse el tercero sigue siendo MUY_SUELTO.
        self._panel.set_modelo_pendiente(
            mesa_id, "B", "MUY_SUELTO", variant="PLO5",
            mano_actual="mano-2")
        self._panel.auto_assign(
            self.user_ids["jugador3"], mesa_id, variant="PLO5",
            mano_actual="mano-2")
        b2 = self._panel.assignment_for_user_on(
            self.user_ids["jugador2"], mesa_id)
        self.assertEqual(b2["modelo_pendiente"], "MUY_SUELTO")

    # -- punto 8: modelo en vivo, siguiente mano ---------------------

    def test_modelo_en_vivo_entra_en_la_siguiente_mano(self):
        mesa_id = self._alimentar_pareja()
        # La pareja se formó A MITAD de la mano 1: el modelo
        # vigente ya es SUELTO (desde el 2026-12-23 el default
        # de solo y el de pareja son el mismo) y NO hay
        # pendiente de composición que aplicar.
        status, vivo = self._get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={mesa_id}")
        self.assertEqual(status, 200, vivo)
        por_asiento = {j["seat"]: j for j in vivo["jugadores"]}
        self.assertEqual(por_asiento[1]["modelo"], "SUELTO")
        self.assertEqual(por_asiento[1]["letra"], "A")
        self.assertIsNone(por_asiento[1]["modelo_pendiente"])
        # El admin pide el cambio A MITAD de la mano 1: su
        # palabra deja MUY_SUELTO pendiente para la mano 2.
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/modelo-en-vivo",
            {"table": mesa_id, "letra": "A",
             "modelo": "MUY_SUELTO"}, admin=True)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["asignacion"]["modelo"],
                         "SUELTO")
        self.assertEqual(
            payload["asignacion"]["modelo_pendiente"],
            "MUY_SUELTO")
        # Otro evento de la MISMA mano: aunque el camino del
        # feed invoque al ayudante de pendientes con este
        # evento, el cambio NO entra a mitad de mano, y el
        # consejo sigue saliendo con el modelo viejo.
        ev1 = snapshot_pareja(
            session="sesion-cambios-1", seq=2, screen="jugador2",
            hero_seat=2, hand_id="mano-cambios-1")
        feed_server._panel_apply_pending_models(mesa_id, ev1)
        status, payload = self._post(ev1, "jugador2")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        a = self._panel.assignment_for_letter(mesa_id, "A")
        self.assertEqual(a["modelo"], "SUELTO")
        self.assertEqual(a["modelo_pendiente"], "MUY_SUELTO")
        # La mano 1 se cierra (hand_end de la pantalla A):
        # el ayudante, invocado con ese evento, tampoco
        # aplica nada (el evento es DE la mano 1).
        ev_fin = {"type": "hand_end", "table": mesa_id,
                  "session": "sesion-cambios-1", "seq": 2,
                  "source_screen": "jugador1",
                  "hand_id": "mano-cambios-1", "winners": [1]}
        feed_server._panel_apply_pending_models(mesa_id, ev_fin)
        status, payload = self._post(ev_fin, "jugador1")
        self.assertEqual(status, 200, payload)
        a = self._panel.assignment_for_letter(mesa_id, "A")
        self.assertEqual(a["modelo"], "SUELTO")
        self.assertEqual(a["modelo_pendiente"], "MUY_SUELTO")
        # La mano 2 abre con su hand_start: el ayudante (la
        # línea que el feed invocará al llegar el evento)
        # aplica el pendiente ANTES de procesarlo, y la
        # sincronización de marchas ya escribe el modelo
        # nuevo en el asiento.
        ev2 = {"type": "hand_start", "table": mesa_id,
               "session": "sesion-cambios-1", "seq": 3,
               "source_screen": "jugador1",
               "hand_id": "mano-cambios-2", "button": 1,
               "hand_kind": "normal"}
        feed_server._panel_apply_pending_models(mesa_id, ev2)
        status, payload = self._post(ev2, "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        a = self._panel.assignment_for_letter(mesa_id, "A")
        self.assertEqual(a["modelo"], "MUY_SUELTO")
        self.assertIsNone(a["modelo_pendiente"])
        status, mesa = self._get_admin(
            f"/panel/api/admin/mesa?table={mesa_id}")
        self.assertEqual(status, 200, mesa)
        vista_a = [x for x in mesa["asignaciones"]
                   if x["letra"] == "A"][0]
        self.assertEqual(vista_a["gear"], "MUY_SUELTO")
        self.assertTrue(vista_a["aplicada"], vista_a)
        # Y la sesión no se rompió: la vista en vivo responde.
        status, vivo = self._get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={mesa_id}")
        self.assertEqual(status, 200, vivo)
        por_asiento = {j["seat"]: j for j in vivo["jugadores"]}
        self.assertEqual(por_asiento[1]["modelo"], "MUY_SUELTO")

    def test_modelo_en_vivo_holdem_y_validacion(self):
        mesa_h = self._crear_mesa("Mesa holdem", variant="HOLDEM")
        uid = self.user_ids["jugador1"]
        self._panel.assign(mesa_h, uid, "A", "EQUILIBRADO",
                           variant="HOLDEM")
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/modelo-en-vivo",
            {"table": mesa_h, "letra": "A",
             "modelo": "AGRESIVO"}, admin=True)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["asignacion"]["modelo_pendiente"],
            "AGRESIVO")
        aplicadas = self._panel.apply_pending_models(
            mesa_h, "mano-nueva")
        self.assertEqual(len(aplicadas), 1)
        self.assertEqual(aplicadas[0]["modelo"], "AGRESIVO")
        # Un modelo de otro juego es error, nunca se guarda.
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/modelo-en-vivo",
            {"table": mesa_h, "letra": "A", "modelo": "SUELTO"},
            admin=True)
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["code"], "MODELO_NO_APLICA")

    # -- punto 8: nombre de rival persistente ------------------------

    def test_rival_con_nombre_persistente(self):
        mesa_id = self._alimentar_pareja()
        status, vivo = self._get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={mesa_id}")
        self.assertEqual(status, 200, vivo)
        rival = [j for j in vivo["jugadores"]
                 if j["kind"] == "rival"][0]
        self.assertEqual(rival["rival_ref"], "room-77")
        self.assertEqual(rival["etiqueta"], "Rival 1")
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/rival-nombre",
            {"table": mesa_id, "rival_ref": "room-77",
             "nombre": "El Roca"}, admin=True)
        self.assertEqual(status, 200, payload)
        status, vivo = self._get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={mesa_id}")
        rival = [j for j in vivo["jugadores"]
                 if j["kind"] == "rival"][0]
        self.assertEqual(rival["etiqueta"], "El Roca")
        # Nombre vacío = vuelve a su «Rival N».
        status, payload = self._call(
            "_panel_post", "/panel/api/admin/rival-nombre",
            {"table": mesa_id, "rival_ref": "room-77",
             "nombre": ""}, admin=True)
        self.assertEqual(status, 200, payload)
        status, vivo = self._get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={mesa_id}")
        rival = [j for j in vivo["jugadores"]
                 if j["kind"] == "rival"][0]
        self.assertEqual(rival["etiqueta"], "Rival 1")

    # -- punto 3: reinicio con marcador, banco intacto ---------------

    def test_reinicio_estadisticas_conserva_historial(self):
        uid = self.user_ids["jugador1"]
        conn = sqlite3.connect(self.hands_path)
        conn.execute(
            "INSERT INTO manos (id, table_id, sesion_feed, bb, "
            "cerrada, neto_equipo, neto_equipo_bb) VALUES "
            "(1, 1, 's1', 20.0, 'hand_end', 30.0, 1.5)")
        conn.execute(
            "INSERT INTO mano_asientos (mano_id, seat, name, "
            "kind, neto) VALUES (1, 1, 'Hugo', 'yo', 30.0)")
        conn.commit()
        conn.close()
        with self._panel._lock:
            self._panel._conn.execute(
                "INSERT INTO mano_usuarios (mano_id, table_id, "
                "sesion, seat, user_id, letra, modelo, neto, bb, "
                "registrada_en) VALUES (1, 1, 's1', 1, ?, 'A', "
                "'BASE', 30.0, 20.0, ?)", (uid, time.time()))
            self._panel._conn.commit()
        stats = self._panel.user_stats(uid)
        self.assertEqual(stats["total"]["manos"], 1)
        self.assertEqual(self._panel.team_stats()["total"]
                         ["manos"], 1)
        status, payload = self._call(
            "_panel_post",
            "/panel/api/admin/reiniciar-estadisticas", {},
            admin=True)
        self.assertEqual(status, 200, payload)
        self.assertIsNotNone(payload["desde"])
        # Contadores a cero y atribución BORRADA…
        stats = self._panel.user_stats(uid)
        self.assertEqual(stats["total"]["manos"], 0)
        self.assertEqual(stats["desde"], payload["desde"])
        self.assertEqual(self._panel.team_stats()["total"]
                         ["manos"], 0)
        with self._panel._lock:
            n = self._panel._conn.execute(
                "SELECT COUNT(*) FROM mano_usuarios").fetchone()[0]
        self.assertEqual(n, 0)
        # …pero el BANCO sigue intacto (sus manos son el
        # material de estudio y la fuente de los puntos 9/10).
        conn = sqlite3.connect(self.hands_path)
        n = conn.execute("SELECT COUNT(*) FROM manos").fetchone()[0]
        conn.close()
        self.assertEqual(n, 1)
        # LA TRAMPA, cerrada: el atribuidor corre de nuevo y
        # NO vuelve a atribuir la mano vieja (quedó bajo el
        # marcador): los números no vuelven solos.
        escritas = self._panel.attribute_pending_hands(
            1, {1: (uid, "A", "BASE")})
        self.assertEqual(escritas, 0)
        self.assertEqual(self._panel.user_stats(uid)["total"]
                         ["manos"], 0)
        # Lo jugado DESPUÉS del reinicio sí se atribuye y
        # sí cuenta.
        conn = sqlite3.connect(self.hands_path)
        conn.execute(
            "INSERT INTO manos (id, table_id, sesion_feed, bb, "
            "cerrada, neto_equipo, neto_equipo_bb) VALUES "
            "(2, 1, 's2', 20.0, 'hand_end', 10.0, 0.5)")
        conn.execute(
            "INSERT INTO mano_asientos (mano_id, seat, name, "
            "kind, neto) VALUES (2, 1, 'Hugo', 'yo', 10.0)")
        conn.commit()
        conn.close()
        escritas = self._panel.attribute_pending_hands(
            1, {1: (uid, "A", "BASE")})
        self.assertEqual(escritas, 1)
        stats = self._panel.user_stats(uid)
        self.assertEqual(stats["total"]["manos"], 1)
        self.assertEqual(self._panel.team_stats()["total"]
                         ["manos"], 1)

    # -- punto 10: combinaciones medidas ------------------------------

    def test_composiciones_medidas_y_sin_medir(self):
        mesa_id = self._crear_mesa("Mesa compo")
        status, cuerpo = self._get_admin(
            f"/panel/api/admin/composiciones?table={mesa_id}")
        self.assertEqual(status, 200, cuerpo)
        self.assertIsNone(cuerpo["sin_medir"])
        por_config = {c["config"]: c
                      for c in cuerpo["composiciones"]}
        self.assertEqual(por_config["solo"]["default_modelo"],
                         "SUELTO")
        self.assertEqual(por_config["pareja"]["default_modelo"],
                         "SUELTO")
        self.assertEqual(por_config["trio"]["default_modelo"],
                         "SUELTO")
        suelto = [m for m in por_config["pareja"]["medidas"]
                  if m["modelo"] == "SUELTO"][0]
        self.assertEqual(suelto["delta_bb100"], 46.4)
        self.assertEqual(suelto["se"], 13.7)
        self.assertEqual(suelto["z"], 3.39)
        self.assertEqual(suelto["nivel"], "firmado")
        # Hold'em: sin medir, jamás un número inventado.
        mesa_h = self._crear_mesa("Mesa holdem", variant="HOLDEM")
        status, cuerpo = self._get_admin(
            f"/panel/api/admin/composiciones?table={mesa_h}")
        self.assertEqual(status, 200, cuerpo)
        self.assertIsNotNone(cuerpo["sin_medir"])
        self.assertEqual(cuerpo["composiciones"], [])


def load_feed_keys_data(claves):
    """Valida un mapa de llaves como lo haría el arranque del
    servidor (mínimo 16 caracteres, sin duplicados)."""
    import tempfile as _tf
    path = Path(_tf.mkdtemp()) / "feed_keys.json"
    path.write_text(json.dumps({"pantallas": claves}),
                    encoding="utf-8")
    return load_feed_keys(path)


if __name__ == "__main__":
    unittest.main()
