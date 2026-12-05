"""Pruebas del enganche feed -> CC en feed_server.py.

El consejo que sale en la respuesta del POST del feed debe
llegar además como SCAction al APK de la pantalla que lo
provocó (letra -> usuario del panel -> deviceId CC). Se usan
dobles falsos del panel y del puente; sin red ni APK.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402


class FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True


class FakePanel:
    def __init__(self, mapping):
        # mapping: {(table_id, letra): usuario}
        self.mapping = mapping

    def assignment_for_letter(self, table_id, letra):
        usuario = self.mapping.get((int(table_id), str(letra)))
        if usuario is None:
            return None
        return {"usuario": usuario, "letra": letra}


class TestCCSendAdvice(unittest.TestCase):
    def setUp(self):
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1",
                                        (2, "B"): "jugador2"})

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel

    def test_consejo_disponible_se_manda_al_usuario_de_la_letra(self):
        advice = {"available": True, "seat": 1,
                  "decision": {"action": "CALL", "amount": 20.0}}
        feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(
            self.bridge.sent,
            [("jugador1", {"action": "CALL", "amount": 20.0})])

    def test_sin_consejo_no_se_manda_nada(self):
        feed_server._cc_send_advice(
            2, "A", {"available": False, "note": "No es tu turno."})
        feed_server._cc_send_advice(2, "A", None)
        self.assertEqual(self.bridge.sent, [])

    def test_sin_letra_no_se_manda_nada(self):
        advice = {"available": True, "seat": 1,
                  "decision": {"action": "FOLD", "amount": 0.0}}
        feed_server._cc_send_advice(2, "C", advice)  # sin asignar
        feed_server._cc_send_advice(2, None, advice)
        self.assertEqual(self.bridge.sent, [])

    def test_consejo_con_display_factor_llega_al_puente(self):
        advice = {"available": True, "seat": 1,
                  "decision": {"action": "CALL", "amount": 8.0,
                               "display_factor": 0.035}}
        feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(
            self.bridge.sent,
            [("jugador1", {"action": "CALL", "amount": 8.0,
                           "display_factor": 0.035})])

    def test_sin_factor_en_la_mesa_no_se_inventa_ninguno(self):
        # La mesa 2 no tiene factor guardado en este feed: la
        # decisión viaja tal cual y el puente cae a las fichas.
        advice = {"available": True, "seat": 1,
                  "decision": {"action": "CALL", "amount": 8.0}}
        feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(
            self.bridge.sent,
            [("jugador1", {"action": "CALL", "amount": 8.0})])

    def test_sin_puente_no_rompe_el_feed(self):
        feed_server._CC = None
        advice = {"available": True, "seat": 1,
                  "decision": {"action": "RAISE", "amount": 60.0}}
        # No debe lanzar: el feed sigue aunque el CC esté caído.
        feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(self.bridge.sent, [])


if __name__ == "__main__":
    unittest.main()
