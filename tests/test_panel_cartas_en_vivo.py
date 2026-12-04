# -*- coding: utf-8 -*-
"""Vista «Mesas activas — cartas en vivo» del Super Panel.

Con un feed sintético por la vía pública de eventos (el do_POST
real del servidor, con token del panel): dos pantallas del equipo
alimentan la misma mano (flop) — cada una declara SOLO las cartas
de SU héroe; la unión multialimentador las fusiona. El rival no
tiene cartas conocidas y ya se retiró.

Verifica que el endpoint devuelve las cartas correctas por
asiento, que el rival lleva cartas null y etiqueta «Rival 1»,
que la mesa queda marcada activa (fase hand) y que NINGUNA clave
de apuesta aparece en TODO el JSON. Sin sesión → 401; mesa
inexistente → 404. Y la unitaria de ``FeedHub.cards_view``
(mesa inexistente y mesa sin mano).
"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from feed_core import FeedError, FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore, hash_password  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402

CLAVES_APUESTA = ("stack", "bet", "pot", "bote", "amount")


def sin_claves_apuesta(valor, camino="$"):
    """Falla si aparece una clave de apuesta en cualquier nivel
    del JSON (ni stack, ni bet, ni pot/bote, ni amount)."""
    if isinstance(valor, dict):
        for clave, sub in valor.items():
            if str(clave).lower() in CLAVES_APUESTA:
                raise AssertionError(
                    f"clave de apuesta {clave!r} en {camino}")
            sin_claves_apuesta(sub, f"{camino}.{clave}")
    elif isinstance(valor, list):
        for i, sub in enumerate(valor):
            sin_claves_apuesta(sub, f"{camino}[{i}]")


def snapshot_mano(*, session, seq, screen, hero_seat, conocidas):
    """Snapshot de una mano en curso (flop, PLO5), con el elenco
    completo: héroe (kind «yo»), compañero y rival retirado. La
    foto es la de la pantalla ``screen``: su propio asiento es
    «yo» y el otro del equipo, «compañero». ``conocidas`` son SOLO
    las cartas que ESTA pantalla conoce de su héroe (la unión las
    fusiona con las de la otra pantalla)."""
    def elenco(seat, kind, name, stack):
        return {"seat": seat, "kind": kind, "name": name,
                "stack": stack}
    def estado(seat, stack, street_bet, folded):
        return {"seat": seat, "stack": stack,
                "street_bet": street_bet, "folded": folded}
    return {
        "type": "snapshot", "table": None, "session": session,
        "seq": seq, "source_screen": screen, "table_key": 101,
        "variant": "PLO5", "boards": 1, "format": "cash",
        "sb": 10.0, "bb": 20.0, "num_seats": 6,
        "seats": [
            elenco(1, "yo" if hero_seat == 1 else "compañero",
                   "Hugo", 1980.0),
            elenco(2, "yo" if hero_seat == 2 else "compañero",
                   "Compa", 1980.0),
            elenco(3, "rival", "RivalX", 2000.0),
        ],
        "hand": {
            "hand_id": "mano-vivo-1", "button": 1,
            "street": "flop", "board": ["Kh", "9d", "4c"],
            "known_cards": {str(s): list(c) for s, c in
                            conocidas.items()},
            "seats_state": [
                estado(1, 1980.0, 20.0, False),
                estado(2, 1980.0, 20.0, False),
                estado(3, 2000.0, 0.0, True),
            ],
            "pot_carried": 60.0, "current_bet": 0.0,
            "turn_seat": None,
        },
    }


class CartasEnVivoTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions: dict[int, TableSession] = {}
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        for i in (1, 2):
            self._panel.create_user(f"jugador{i}", "password")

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

        self._viejos = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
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
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()

        # Sesión de administrador (cookie panel_admin).
        self._cookie_admin = self._panel.admin_login(
            feed_server._PANEL_CFG, "admin", "secreto-admin")
        # Tokens de los dos jugadores del equipo.
        self.tokens = {}
        for i in (1, 2):
            usuario = f"jugador{i}"
            status, payload = self._call(
                "_panel_post", "/panel/api/login",
                {"usuario": usuario, "password": "password"})
            self.assertEqual(status, 200, payload)
            self.tokens[usuario] = payload["token"]
        self.mesa_id = None

    def tearDown(self):
        for name, value in self._viejos.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._viejo_open_store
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

    def _call_get_admin(self, ruta):
        """GET de admin con la cookie de sesión (como lo hace el
        navegador: do_GET parte la ruta y _panel_get lee la
        consulta de self.path)."""
        ruta_base = ruta.split("?", 1)[0]
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {"Cookie":
                           f"panel_admin={self._cookie_admin}"}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_get(ruta_base)
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _call_get_sin_sesion(self, ruta):
        ruta_base = ruta.split("?", 1)[0]
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {}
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
        # El alimentador firma con su usuario (es lo único estable
        # que tiene antes de tener letra); el servidor lo traduce
        # a su letra en el primer avistamiento.
        event = dict(event)
        event["source_screen"] = usuario
        return self._call("do_POST", "/api/feed/event", event,
                          token=self.tokens[usuario])

    def _alimentar_mano(self):
        """Dos pantallas del equipo alimentan la misma mano (flop,
        huella 101): el primer snapshot CREA la mesa y da la letra
        A; el segundo, la B. Cada pantalla declara solo las cartas
        de su héroe."""
        sesion = "sesion-vivo-1"
        status, payload = self._post(snapshot_mano(
            session=sesion, seq=1, screen="jugador1", hero_seat=1,
            conocidas={1: ["As", "Ah", "Kd", "Qc", "Js"]}),
            "jugador1")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        self.assertTrue(payload.get("mesa_creada"), payload)
        self.assertEqual(payload.get("letra"), "A", payload)
        self.mesa_id = payload["table"]
        status, payload = self._post(snapshot_mano(
            session=sesion, seq=1, screen="jugador2", hero_seat=2,
            conocidas={2: ["Ts", "9h", "8d", "7c", "6s"]}),
            "jugador2")
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload.get("letra"), "B", payload)

    def _tabla(self):
        store = TableStore(self.tables_path)
        try:
            return store.get_table(int(self.mesa_id))
        finally:
            store.close()

    # -- las pruebas ----------------------------------------------

    def test_mesa_en_vivo_cartas_por_asiento(self):
        self._alimentar_mano()
        status, cuerpo = self._call_get_admin(
            f"/panel/api/admin/mesa-en-vivo?table={self.mesa_id}")
        self.assertEqual(status, 200, cuerpo)
        sin_claves_apuesta(cuerpo)
        self.assertEqual(cuerpo["mesa"]["id"], self.mesa_id)
        self.assertEqual(cuerpo["mesa"]["name"], "Mesa 101")
        self.assertEqual(cuerpo["mesa"]["variant"], "PLO5")
        self.assertEqual(cuerpo["fase"], "hand")
        self.assertEqual(cuerpo["calle"], "flop")
        self.assertEqual(cuerpo["hand_id"], "mano-vivo-1")
        self.assertEqual(cuerpo["boards"], [["Kh", "9d", "4c"]])
        self.assertEqual(cuerpo["rivales"], 1)
        por_asiento = {j["seat"]: j for j in cuerpo["jugadores"]}
        self.assertEqual(len(por_asiento), 3)
        self.assertEqual(por_asiento[1]["cartas"],
                         ["As", "Ah", "Kd", "Qc", "Js"])
        self.assertEqual(por_asiento[1]["kind"], "yo")
        self.assertEqual(por_asiento[1]["usuario"], "jugador1")
        self.assertEqual(por_asiento[1]["folded"], False)
        self.assertEqual(por_asiento[2]["cartas"],
                         ["Ts", "9h", "8d", "7c", "6s"])
        self.assertEqual(por_asiento[2]["kind"], "compañero")
        self.assertEqual(por_asiento[2]["usuario"], "jugador2")
        self.assertEqual(por_asiento[2]["folded"], False)
        self.assertIsNone(por_asiento[3]["cartas"])
        self.assertEqual(por_asiento[3]["kind"], "rival")
        self.assertEqual(por_asiento[3]["etiqueta"], "Rival 1")
        self.assertIsNone(por_asiento[3]["usuario"])
        self.assertEqual(por_asiento[3]["folded"], True)

    def test_mesas_activas_marca_la_mesa(self):
        # Filtro estricto (2026-12-04, bug 8): la mesa solo aparece
        # en «Mesas activas» si hay un jugador nuestro sentado y
        # con su dispositivo conectado por CC AHORA. Sin puente CC
        # (o sin conexión viva) la mesa NO aparece aunque tenga
        # mano en curso.
        self._alimentar_mano()
        cc = mock.Mock()
        cc.is_connected = lambda dispositivo: dispositivo in (
            "jugador1", "jugador2")
        feed_server._CC = cc
        status, cuerpo = self._call_get_admin(
            "/panel/api/admin/mesas-activas")
        self.assertEqual(status, 200, cuerpo)
        sin_claves_apuesta(cuerpo)
        self.assertEqual(len(cuerpo["mesas"]), 1)
        mesa = cuerpo["mesas"][0]
        self.assertEqual(mesa["id"], self.mesa_id)
        self.assertTrue(mesa["activa"])
        self.assertEqual(mesa["fase"], "hand")
        self.assertEqual(mesa["hand_id"], "mano-vivo-1")
        self.assertEqual(mesa["jugadores"], 3)
        self.assertEqual(mesa["rivales"], 1)
        self.assertEqual(mesa["con_cartas"], 2)
        # Sin conexión viva, la mesa no aparece (aunque la mano
        # siga en curso y haya tenido actividad hoy).
        cc.is_connected = lambda dispositivo: False
        status, cuerpo = self._call_get_admin(
            "/panel/api/admin/mesas-activas")
        self.assertEqual(status, 200, cuerpo)
        self.assertEqual(len(cuerpo["mesas"]), 0)

    def test_sin_sesion_401(self):
        self._alimentar_mano()
        status, cuerpo = self._call_get_sin_sesion(
            f"/panel/api/admin/mesa-en-vivo?table={self.mesa_id}")
        self.assertEqual(status, 401, cuerpo)
        status, cuerpo = self._call_get_sin_sesion(
            "/panel/api/admin/mesas-activas")
        self.assertEqual(status, 401, cuerpo)

    def test_mesa_inexistente_404(self):
        status, cuerpo = self._call_get_admin(
            "/panel/api/admin/mesa-en-vivo?table=99")
        self.assertEqual(status, 404, cuerpo)

    def test_cards_view_mesa_inexistente(self):
        with self.assertRaises(FeedError) as ctx:
            self._feed.cards_view(99)
        self.assertEqual(ctx.exception.code, "MESA_NO_EXISTE")
        self.assertEqual(ctx.exception.status, 404)

    def test_cards_view_mesa_sin_mano(self):
        self._alimentar_mano()
        # La mesa existe pero sin mano en curso: hand_end la cierra.
        status, payload = self._post({
            "type": "hand_end", "table": self.mesa_id,
            "session": "sesion-vivo-1", "seq": 2,
            "source_screen": "jugador1",
            "hand_id": "mano-vivo-1", "winners": [1]},
            "jugador1")
        self.assertEqual(status, 200, payload)
        vista = self._feed.cards_view(self.mesa_id)
        sin_claves_apuesta(vista)
        self.assertEqual(vista["mesa"]["id"], self.mesa_id)
        self.assertEqual(vista["fase"], "idle")
        self.assertIsNone(vista["hand_id"])
        self.assertIsNone(vista["calle"])
        self.assertEqual(vista["boards"], [])
        self.assertEqual(
            {j["seat"]: j["cartas"] for j in vista["jugadores"]},
            {1: None, 2: None, 3: None})


if __name__ == "__main__":
    unittest.main()
