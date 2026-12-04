# -*- coding: utf-8 -*-
"""Interruptor de vista de compañeros (prueba de Hugo, 2026-12-03).

Con el interruptor APAGADO, el cerebro NO conoce las cartas de
los compañeros y NO sabe que son compañeros: los trata como
rivales desconocidos. Con el interruptor PRENDIDO (default) el
juego en equipo es el de siempre. Es temporal, para las pruebas
de Hugo en mesas solo con los suyos (torneo o cash); después se
vuelve a prender.

El interruptor vive en ``feed_config.json`` (clave
``vista_companeros``, default true) y se lee en ``FeedHub``; se
cambia sin tocar código con ``FeedHub.set_vista_companeros`` o
con POST /panel/api/admin/vista-companeros (superadmin). Entra
en el siguiente consejo y en la siguiente vista en vivo, sin
reiniciar ni re-sentar a nadie.

Prueba sintética: mesa PLO5 con dos héroes del equipo (asientos
1 y 2, cartas conocidas por sus pantallas) y un rival. El héroe
tiene trío mayor en el flop (Qd Qh 3c Jc 5h en 7s 4c Qc) y el
compañero, ases (As Ah Kd Js Ts): con la vista prendida los ases
están muertos en el mazo y la equity del héroe sube; con la vista
apagada vuelven al mazo y el consejo es el mismo que si el
compañero fuera un rival desconocido (control: la misma mesa con
el asiento 2 como rival, una sola pantalla).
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
from feed_core import FeedError, FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore, hash_password  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402

HERO = ["Qd", "Qh", "3c", "Jc", "5h"]
COMPA = ["As", "Ah", "Kd", "Js", "Ts"]
FLOP = ["7s", "4c", "Qc"]


class TestInterruptorCompaneros(unittest.TestCase):
    """Mesa PLO5, dos héroes del equipo: la vista ON/OFF."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seqs = {}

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

        def set_variant(tid, variant):
            s = TableStore(self.tables_path)
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant,
            advice_sims=300, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        self.table_id = self._crear_mesa("99999999")
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _crear_mesa(self, huella):
        store = TableStore(self.tables_path)
        try:
            return store.create_table(
                "Mesa prueba equipo PLO5", "PLO5", big_blind=4.0,
                num_seats=6, huella=huella)["id"]
        finally:
            store.close()

    def _ev(self, tid, session, screen, **extra):
        clave = (tid, session)
        self._seqs[clave] = self._seqs.get(clave, 0) + 1
        event = {"session": session, "seq": self._seqs[clave],
                 "source_screen": screen, "table": tid}
        event.update(extra)
        return event

    def _aplicar(self, tid, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _snapshot(self, tid, session, screen, hero_seat, conocidas,
                  kind2="compañero"):
        """Snapshot de una pantalla: su propio asiento es «yo» y
        el otro del equipo, «compañero» (o «rival» en el control).
        Solo declara las cartas de SU héroe; la unión las fusiona."""
        asientos = [
            {"seat": 1,
             "kind": "yo" if hero_seat == 1 else "compañero",
             "name": "Heroe", "stack": 1211.0},
            {"seat": 2,
             "kind": "yo" if hero_seat == 2 else kind2,
             "name": "Compa", "stack": 1000.0},
            {"seat": 3, "kind": "rival", "name": "Rival",
             "stack": 800.0},
        ]
        self._aplicar(tid, self._ev(
            tid, session, screen, type="snapshot", variant="PLO5",
            boards=1, format="cash", sb=2.0, bb=4.0,
            display_factor=0.035, seats=asientos,
            hand={
                "hand_id": "mano-equipo-1", "button": 3,
                "street": "flop", "board": list(FLOP),
                "known_cards": {str(hero_seat): list(conocidas)},
                "seats_state": [
                    {"seat": 1, "stack": 1211.0, "street_bet": 0.0,
                     "folded": False},
                    {"seat": 2, "stack": 1000.0, "street_bet": 0.0,
                     "folded": False},
                    {"seat": 3, "stack": 800.0, "street_bet": 0.0,
                     "folded": False},
                ],
                "pot_carried": 100.0, "current_bet": 0.0,
                "turn_seat": 1,
            }))

    def _alimentar_equipo(self, tid):
        """Dos pantallas del equipo alimentan la misma mano: la
        unión fusiona las cartas de ambos héroes."""
        self._snapshot(tid, "ses-1", "jugador1", 1, HERO)
        self._snapshot(tid, "ses-2", "jugador2", 2, COMPA)

    def _alimentar_rival(self, tid):
        """Control: una sola pantalla; el asiento 2 es un rival
        desconocido (sin cartas conocidas)."""
        self._snapshot(tid, "ses-1", "jugador1", 1, HERO,
                       kind2="rival")

    def _consejo(self, tid):
        consejo = self._feed.advice(tid)
        self.assertTrue(consejo.get("available"), consejo)
        decision = consejo.get("decision") or {}
        return (decision.get("action"), decision.get("amount"),
                consejo)

    # -- las pruebas ----------------------------------------------

    def test_vista_on_equipo_activo(self):
        """Default (PRENDIDO): el consejo conoce al compañero.

        La equity del héroe lleva los ases del compañero muertos
        en el mazo y la explicación trae la capa de equipo
        (partner_equity, team_combined_equity, team_play).
        """
        self.assertTrue(self._feed.vista_companeros())
        self._alimentar_equipo(self.table_id)
        accion, monto, consejo = self._consejo(self.table_id)
        ex = consejo["decision"]["explanation"]
        self.assertIsNotNone(ex.get("partner_equity"), ex)
        self.assertTrue(ex.get("partner_active"), ex)
        self.assertEqual(ex.get("partner_equities"),
                         [ex.get("partner_equity")])
        self.assertIsNotNone(ex.get("team_combined_equity"), ex)
        self.assertIsNotNone(ex.get("team_play"), ex)
        print("\nDIAG vista ON: consejo=%s %s equity=%s partner=%s "
              "equipo=%s" % (accion, monto, consejo.get("equity"),
                             ex.get("partner_equity"),
                             ex.get("team_combined_equity")))

    def test_vista_off_igual_que_rival_desconocido(self):
        """APAGADO: el consejo es el mismo que si el compañero
        fuera un rival desconocido.

        Misma acción, mismo monto y misma equity que el control
        (asiento 2 como rival, una sola pantalla), y sin rastro
        de la capa de equipo. La equity BAJA respecto a la vista
        prendida: los ases del compañero vuelven al mazo (los
        rivales ya pueden tenerlos).
        """
        self._alimentar_equipo(self.table_id)
        accion_on, monto_on, consejo_on = self._consejo(self.table_id)
        self._feed.set_vista_companeros(False)
        self.assertFalse(self._feed.vista_companeros())
        accion_off, monto_off, consejo_off = self._consejo(self.table_id)
        ex_off = consejo_off["decision"]["explanation"]
        self.assertIsNone(ex_off.get("partner_equity"), ex_off)
        self.assertIsNone(ex_off.get("partner_equities"), ex_off)
        self.assertIsNone(ex_off.get("team_combined_equity"), ex_off)
        self.assertIsNone(ex_off.get("team_play"), ex_off)
        self.assertLess(consejo_off.get("equity"),
                        consejo_on.get("equity"),
                        "con la vista apagada los ases del compañero "
                        "vuelven al mazo y la equity del héroe baja")
        # Control: la misma mano en otra mesa, con el asiento 2
        # como rival desconocido (una sola pantalla).
        control_id = self._crear_mesa("99999998")
        self._feed.set_mode(control_id, "externa")
        self._alimentar_rival(control_id)
        accion_r, monto_r, consejo_r = self._consejo(control_id)
        self.assertEqual((accion_off, monto_off),
                         (accion_r, monto_r),
                         "con la vista apagada el consejo es el mismo "
                         "que con el compañero como rival")
        self.assertEqual(consejo_off.get("equity"),
                         consejo_r.get("equity"),
                         "misma equity que con el compañero como rival")
        self.assertEqual(consejo_off.get("adjusted_equity"),
                         consejo_r.get("adjusted_equity"))
        print("\nDIAG vista OFF: consejo=%s %s equity=%s | control "
              "rival: %s %s equity=%s | vista ON: %s %s equity=%s"
              % (accion_off, monto_off, consejo_off.get("equity"),
                 accion_r, monto_r, consejo_r.get("equity"),
                 accion_on, monto_on, consejo_on.get("equity")))

    def test_vista_off_panel_si_muestra_cartas_equipo(self):
        """APAGADO: la vista en vivo SIGUE mostrando las cartas del
        equipo (ni «yo» ni «compañero» se ocultan); el board
        (público) y el rival no cambian. El interruptor solo apaga
        el USO de las cartas del compañero en el consejo del
        cerebro (cubierto por los otros tests); el panel es solo
        para el superadmin y Hugo necesita ver las cartas para
        verificar que se leyeron bien (2026-12-04, bug 9)."""
        self._alimentar_equipo(self.table_id)
        vista = self._feed.cards_view(self.table_id)
        por_asiento = {j["seat"]: j for j in vista["jugadores"]}
        self.assertEqual(por_asiento[1]["cartas"], HERO)
        self.assertEqual(por_asiento[2]["cartas"], COMPA)
        self.assertEqual(vista["boards"], [FLOP])
        self._feed.set_vista_companeros(False)
        vista = self._feed.cards_view(self.table_id)
        por_asiento = {j["seat"]: j for j in vista["jugadores"]}
        self.assertEqual(por_asiento[1]["cartas"], HERO,
                         "con la vista apagada el panel SIGUE "
                         "mostrando las cartas del héroe")
        self.assertEqual(por_asiento[2]["cartas"], COMPA,
                         "con la vista apagada el panel SIGUE "
                         "mostrando las cartas del compañero")
        self.assertIsNone(por_asiento[3]["cartas"])
        self.assertEqual(vista["boards"], [FLOP],
                         "el board público se sigue mostrando")
        # Volver a prender: las cartas siguen (reversible).
        self._feed.set_vista_companeros(True)
        vista = self._feed.cards_view(self.table_id)
        por_asiento = {j["seat"]: j for j in vista["jugadores"]}
        self.assertEqual(por_asiento[1]["cartas"], HERO)
        self.assertEqual(por_asiento[2]["cartas"], COMPA)

    def test_config_default_y_persistencia(self):
        """Default PRENDIDO sin archivo; se lee del archivo al
        arrancar; set_vista_companeros persiste (y no se pierde
        al cambiar el modo de fuente)."""
        self.assertTrue(self._feed.vista_companeros())
        tmp = Path(self._tmp.name)
        cfg = tmp / "feed_config.json"
        cfg.write_text(json.dumps({"vista_companeros": False}),
                       encoding="utf-8")

        def feed_cfg():
            return FeedHub(
                get_table=lambda t: None, get_session=lambda t: None,
                reset_session=lambda t: None,
                get_photo=lambda t: None,
                config_path=cfg, log_path=None, hand_recorder=None,
                gear_store=GearStore(config_path=None))

        feed2 = feed_cfg()
        self.assertFalse(feed2.vista_companeros(),
                         "con vista_companeros false en el archivo, "
                         "arranca apagado")
        estado = feed2.set_vista_companeros(True)
        self.assertEqual(estado, {"vista_companeros": True})
        self.assertEqual(
            json.loads(cfg.read_text(encoding="utf-8")),
            {"vista_companeros": True, "tables": {}})
        feed2.set_mode(7, "externa")
        guardado = json.loads(cfg.read_text(encoding="utf-8"))
        self.assertEqual(guardado.get("vista_companeros"), True,
                         "cambiar el modo no debe borrar el "
                         "interruptor")
        self.assertEqual(guardado.get("tables"), {"7": "externa"})
        with self.assertRaises(FeedError):
            feed2.set_vista_companeros("no")
        # Archivo con la clave ausente o inválida: PRENDIDO.
        cfg.write_text(json.dumps({"tables": {}}), encoding="utf-8")
        self.assertTrue(feed_cfg().vista_companeros())
        cfg.write_text(json.dumps({"vista_companeros": "si"}),
                       encoding="utf-8")
        self.assertTrue(feed_cfg().vista_companeros(),
                        "valor no booleano: PRENDIDO (el seguro)")


class TestEndpointVistaCompaneros(unittest.TestCase):
    """POST/GET /panel/api/admin/vista-companeros (superadmin)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        self._feed = FeedHub(
            get_table=lambda t: None, get_session=lambda t: None,
            reset_session=lambda t: None, get_photo=lambda t: None,
            config_path=None, log_path=None, hand_recorder=None,
            gear_store=GearStore(config_path=None))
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
        self._cookie_admin = self._panel.admin_login(
            feed_server._PANEL_CFG, "admin", "secreto-admin")

    def tearDown(self):
        for name, value in self._viejos.items():
            setattr(feed_server, name, value)
        self._panel.close()
        self._tmp.cleanup()

    def _post_admin(self, ruta, body):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        raw = json.dumps(body).encode("utf-8")
        handler.rfile = io.BytesIO(raw)
        handler.headers = {
            "Content-Length": str(len(raw)),
            "Cookie": f"panel_admin={self._cookie_admin}",
        }
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_post(ruta)
        self.assertEqual(len(sent), 1, sent)
        return sent[0]

    def _post_sin_sesion(self, ruta, body):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        raw = json.dumps(body).encode("utf-8")
        handler.rfile = io.BytesIO(raw)
        handler.headers = {"Content-Length": str(len(raw))}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_post(ruta)
        self.assertEqual(len(sent), 1, sent)
        return sent[0]

    def _get_admin(self, ruta):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {"Cookie":
                           f"panel_admin={self._cookie_admin}"}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_get(ruta.split("?", 1)[0])
        self.assertEqual(len(sent), 1, sent)
        return sent[0]

    def test_post_apaga_y_prende(self):
        self.assertTrue(self._feed.vista_companeros())
        status, cuerpo = self._post_admin(
            "/panel/api/admin/vista-companeros",
            {"vista_companeros": False})
        self.assertEqual(status, 200, cuerpo)
        self.assertTrue(cuerpo.get("ok"), cuerpo)
        self.assertEqual(cuerpo.get("vista_companeros"), False)
        self.assertFalse(self._feed.vista_companeros())
        status, cuerpo = self._get_admin(
            "/panel/api/admin/vista-companeros")
        self.assertEqual(status, 200, cuerpo)
        self.assertEqual(cuerpo.get("vista_companeros"), False)
        status, cuerpo = self._post_admin(
            "/panel/api/admin/vista-companeros",
            {"vista_companeros": True})
        self.assertEqual(status, 200, cuerpo)
        self.assertTrue(self._feed.vista_companeros())

    def test_post_sin_sesion_401_y_cuerpo_invalido_400(self):
        status, cuerpo = self._post_sin_sesion(
            "/panel/api/admin/vista-companeros",
            {"vista_companeros": False})
        self.assertEqual(status, 401, cuerpo)
        self.assertTrue(self._feed.vista_companeros(),
                        "sin sesión no se cambia nada")
        status, cuerpo = self._post_admin(
            "/panel/api/admin/vista-companeros",
            {"vista_companeros": "no"})
        self.assertEqual(status, 400, cuerpo)
        self.assertTrue(self._feed.vista_companeros())


if __name__ == "__main__":
    unittest.main()
