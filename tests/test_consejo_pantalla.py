"""El texto del consejo en pantalla va en unidades de pantalla,
nunca en fichas de tráfico (2026-12-04).

Vivo 2026-12-04 ~12:59 CST, mesa 14 (PLO6_DB, jugador2), mano 19:
en el flop el rival apuesta 15 fichas de tráfico (0.52 en pantalla)
y el cerebro mandó CALL 15.0; el overlay mostró «CALL 15» en vez
de «CALL 0.52». En el turn el rival apuesta 22 (0.77 en pantalla)
y el cerebro mandó CALL 22.0. La cantidad a igualar era correcta
en fichas; lo que estaba mal era el TEXTO que se muestra.

Regla permanente: todo número mostrado a Hugo es de pantalla,
nunca de tráfico. El ``amount`` del SCAction (lo que ejecuta la
APK) sigue en fichas de tráfico; solo el ``message`` (lo que ve
el jugador) va en unidades de pantalla (tráfico x display_factor:
cash 0.035, torneo 0.01).

Dos piezas: (a) el factor llegaba en None a mesa 14 (el snapshot
por indicios nació antes del primer RoundHint), así que el
``FeedHub`` ahora respalda con el factor de su formato cuando la
mesa no lo declaró; (b) el redondeo es decimal exacto: 15 x 0.035
son 0.525 y la pantalla muestra 0.52 (con float daba 0.53).
"""

import socket
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from cc_server import (  # noqa: E402
    ACTION,
    CCBridge,
    CS_LOGIN,
    SC_ACTION,
    SC_LOGIN,
    SC_SETTINGS,
    _parse_protobuf,
    encode_cslogin,
    frame_package,
    parse_scaction,
    read_package,
    screen_amount,
)
from feed_core import FeedHub  # noqa: E402


class MockApk:
    """El papel de la APK: habla CC como CCServerController."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.sock.settimeout(5)
        self.seq = 0

    def send(self, pkg_type, data=b""):
        self.seq += 1
        self.sock.sendall(frame_package(pkg_type, data, self.seq))

    def recv(self):
        return read_package(self.sock)

    def login(self, device_id="jugador2", password="cc", serial=""):
        self.send(CS_LOGIN, encode_cslogin(device_id=device_id,
                                           password=password,
                                           serial=serial))
        pkg_type, data = self.recv()
        assert pkg_type == SC_LOGIN, pkg_type
        pkg_type, data = self.recv()
        assert pkg_type == SC_SETTINGS, pkg_type

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class _FeedFalso:
    """Un feed con solo su ``declared`` (para el factor)."""

    def __init__(self, declared):
        self.declared = dict(declared)


class TestConsejoPantalla(unittest.TestCase):
    """CALL 15 en mesa cash -> «CALL 0.52», no «CALL 15»."""

    def setUp(self):
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def _accion_enviada(self, decision):
        apk = MockApk(self.port)
        try:
            apk.login("jugador2")
            sent = self.bridge.send_decision("jugador2", decision)
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            return parse_scaction(data)
        finally:
            apk.close()

    def test_screen_amount_call15_cash_es_052(self):
        self.assertEqual(
            screen_amount(15.0, {"display_factor": 0.035}), 0.52)

    def test_screen_amount_call22_cash_es_077(self):
        self.assertEqual(
            screen_amount(22.0, {"display_factor": 0.035}), 0.77)

    def test_screen_amount_check_sin_monto_es_none(self):
        self.assertIsNone(
            screen_amount(0.0, {"display_factor": 0.035}))

    def test_screen_amount_torneo_factor_001(self):
        self.assertEqual(
            screen_amount(1500.0, {"display_factor": 0.01}), 15.0)

    def test_screen_amount_sin_factor_es_none(self):
        self.assertIsNone(screen_amount(15.0, {}))

    def test_send_decision_call15_muestra_052_y_ejecuta_15(self):
        """El mensaje es pantalla (0.52) y el amount sigue en
        tráfico (15): la ejecución no cambia, solo el texto."""
        accion = self._accion_enviada(
            {"action": "CALL", "amount": 15.0,
             "display_factor": 0.035, "display_amount": 0.52})
        self.assertEqual(accion["type"], ACTION["CALL"])
        self.assertAlmostEqual(accion["amount"], 15.0, places=5)
        self.assertEqual(accion["message"], "CALL 0.52")

    def test_send_decision_call22_muestra_077(self):
        accion = self._accion_enviada(
            {"action": "CALL", "amount": 22.0,
             "display_factor": 0.035})
        self.assertEqual(accion["message"], "CALL 0.77")
        self.assertAlmostEqual(accion["amount"], 22.0, places=5)

    def test_send_decision_check_sigue_solo_check(self):
        accion = self._accion_enviada(
            {"action": "CHECK", "amount": 0.0,
             "display_factor": 0.035})
        self.assertEqual(accion["message"], "CHECK")
        self.assertAlmostEqual(accion["amount"], 0.0, places=5)

    def test_send_decision_torneo_muestra_15(self):
        accion = self._accion_enviada(
            {"action": "CALL", "amount": 1500.0,
             "display_factor": 0.01})
        self.assertEqual(accion["message"], "CALL 15")
        self.assertAlmostEqual(accion["amount"], 1500.0, places=5)

    def test_send_decision_sin_factor_sigue_en_trafico(self):
        """Sin factor no se rompe el envío: el mensaje cae a las
        fichas (comportamiento previo, cubierto por el test viejo
        de «CALL 20»)."""
        accion = self._accion_enviada(
            {"action": "CALL", "amount": 20.0})
        self.assertEqual(accion["message"], "CALL 20")

    def test_send_action_fallback_con_factor_muestra_pantalla(self):
        """El fallback de send_action (sin message) también va en
        pantalla cuando hay factor."""
        apk = MockApk(self.port)
        try:
            apk.login("jugador2")
            sent = self.bridge.send_action(
                "jugador2", "CALL", 15.0, delay_ms=800,
                display_factor=0.035)
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            accion = parse_scaction(data)
            self.assertEqual(accion["message"], "CALL 0.52")
            self.assertAlmostEqual(accion["amount"], 15.0, places=5)
        finally:
            apk.close()

    def test_factor_respaldo_cash_sin_declarar(self):
        """Mesa cash sin factor declarado (mesa 14): el respaldo
        es 0.035 y la decisión sale con display_amount 0.52."""
        feed = _FeedFalso({"format": "cash"})
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.035)
        decision = FeedHub._decision_display(
            feed, {"action": "CALL", "amount": 15.0})
        self.assertEqual(decision["display_factor"], 0.035)
        self.assertEqual(decision["display_amount"], 0.52)

    def test_factor_respaldo_doble_board_es_003_y_96_es_288(self):
        """Mesa cash doble board (PLO6_DB) sin factor declarado:
        el respaldo es 0.03 (blind 3, sb 1 -> (3/100)/1), no
        0.035. Hugo lo confirmó en vivo 2026-12-04: el consejo
        de 96 tiene que decir 2.88. CALL 22 -> 0.66."""
        feed = _FeedFalso({"format": "cash", "variant": "PLO6_DB"})
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.03)
        decision = FeedHub._decision_display(
            feed, {"action": "RAISE", "amount": 96.0})
        self.assertEqual(decision["display_factor"], 0.03)
        self.assertEqual(decision["display_amount"], 2.88)
        decision22 = FeedHub._decision_display(
            feed, {"action": "CALL", "amount": 22.0})
        self.assertEqual(decision22["display_amount"], 0.66)

    def test_factor_respaldo_torneo_sin_declarar(self):
        feed = _FeedFalso({"format": "torneo"})
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.01)
        decision = FeedHub._decision_display(
            feed, {"action": "CALL", "amount": 1500.0})
        self.assertEqual(decision["display_factor"], 0.01)
        self.assertEqual(decision["display_amount"], 15.0)

    def test_factor_declarado_manda_sobre_el_respaldo(self):
        feed = _FeedFalso({"format": "cash", "display_factor": 0.01})
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.01)


if __name__ == "__main__":
    unittest.main()
