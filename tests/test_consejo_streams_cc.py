"""Regresión de la INTEGRACIÓN de las correcciones CC
(2026-12-05): el refresco de la unión (rama fix-camino-consejo)
calcula los consejos de las OTRAS pantallas cuyo turno abrió la
aplicación canónica y los deja en ``payload["advice_streams"]``,
pero ``_cc_apply_event`` (rama fix-servidor-consejo) solo
encolaba ``payload["advice"]`` — el de la pantalla firmante — y
esos consejos nunca salían por el socket CC: el vigilante por
pantalla los veía «disponibles pero sin enviar desde hace
nunca» y la pantalla dueña del turno se quedaba muda (batería
de 3 pantallas de la Fase 2 contra el cerebro integrado: 0/2
consejos en los turnos medidos del héroe en los 6 escenarios).

La corrección de integración encola en ``_cc_apply_event`` un
envío por cada pantalla de ``advice_streams``, con su firma —
el anti-duplicado y la muerte del consejo rancio de
``_cc_send_advice`` se aplican igual, por pantalla.

Sin red ni APK: se sustituyen el hub, el panel y el resolutor
por dobles y se captura lo que ``_drain_pending_advice``
entregaría a ``_cc_send_advice``.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402


def _photo():
    seats = []
    for s in (1, 2, 4):
        seats.append({
            "seat": s, "folded": False,
            "to_call": 5.0 if s == 4 else 0.0,
            "street_bet": 0.0, "stack": 100.0,
        })
    return {"hand": {
        "hand_number": 7, "hand_active": True,
        "street": "preflop", "pot_total": 15.0,
        "current_bet": 5.0, "boards": [],
        "action_log": [{"seat": 2}], "seats": seats,
    }}


ADVICE_A = {"available": True, "seat": 4, "street": "preflop",
            "decision": {"action": "CALL", "amount": 5.0}}


class _FakePanel:
    def assignment_for_letter(self, table_id, letra):
        return {"usuario": f"u-{letra}", "letra": str(letra),
                "dispositivo": f"dev-{letra}"}

    def assignment_for_device_on(self, device, table_id):
        return None


class _FakeFeed:
    def __init__(self, payload):
        self._payload = payload

    def apply_event(self, event):
        return 200, self._payload


class TestReenvioAdviceStreams(unittest.TestCase):
    def setUp(self):
        feed_server._drain_pending_advice()
        feed_server._pending_advice().clear()
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE"):
            getattr(feed_server, nombre).clear()

    def _correr_evento(self, payload):
        """Aplica un evento CC falso y devuelve la lista de
        (table_id, screen, advice, firma) que el drenado
        entregó a _cc_send_advice."""
        enviados = []

        def _captura(table_id, screen, advice, firma=None):
            enviados.append((table_id, screen, advice, firma))

        evento = {"type": "action", "table": 5}
        with mock.patch.object(feed_server, "_CC", None), \
                mock.patch.object(feed_server, "_PANEL", _FakePanel()), \
                mock.patch.object(feed_server, "_FEED",
                                  _FakeFeed(payload)), \
                mock.patch.object(
                    feed_server, "_resolver_evento",
                    lambda event, params, usuario=None,
                    dispositivo=None: None), \
                mock.patch.object(feed_server,
                                  "_panel_apply_pending_models",
                                  lambda *a, **k: None), \
                mock.patch.object(feed_server, "_panel_sync_gears",
                                  lambda *a, **k: None), \
                mock.patch.object(feed_server, "_panel_screen_of",
                                  lambda params, event, tid: "B"), \
                mock.patch.object(feed_server, "_cc_send_advice",
                                  _captura):
            feed_server._cc_apply_event("dev-B", evento)
            feed_server._drain_pending_advice()
        return enviados

    def test_el_consejo_de_otra_pantalla_sale_por_cc(self):
        """El evento lo firma B, pero el turno que abrió es el
        del héroe de A: su consejo (en advice_streams) debe
        encolarse para envío a A, con firma."""
        payload = {"ok": True, "applied": True, "table": 5,
                   "state": _photo(), "advice": None,
                   "advice_streams": {"A": ADVICE_A}}
        enviados = self._correr_evento(payload)
        por_pantalla = {screen: adv for (_t, screen, adv, _f)
                        in enviados}
        self.assertIn("A", por_pantalla)
        self.assertIs(por_pantalla["A"], ADVICE_A)
        firma_a = [f for (_t, screen, _a, f) in enviados
                   if screen == "A"][0]
        self.assertIsNotNone(firma_a)

    def test_stream_no_disponible_no_se_encola(self):
        """Un consejo de advice_streams no disponible no se
        encola (el envío CC lo descartaría de todos modos)."""
        payload = {"ok": True, "applied": True, "table": 5,
                   "state": _photo(), "advice": None,
                   "advice_streams": {
                       "A": {"available": False, "seat": 4}}}
        enviados = self._correr_evento(payload)
        pantallas = [screen for (_t, screen, adv, _f) in enviados
                     if adv is not None]
        self.assertNotIn("A", pantallas)

    def test_sin_streams_solo_el_consejo_firmante(self):
        """Sin advice_streams el comportamiento es el de
        siempre: solo se encola el consejo de la pantalla que
        firmó el evento."""
        advice_b = {"available": True, "seat": 1,
                    "street": "preflop",
                    "decision": {"action": "CHECK", "amount": 0.0}}
        payload = {"ok": True, "applied": True, "table": 5,
                   "state": _photo(), "advice": advice_b}
        enviados = self._correr_evento(payload)
        self.assertEqual(len(enviados), 1)
        self.assertEqual(enviados[0][1], "B")
        self.assertIs(enviados[0][2], advice_b)


class _FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class _FakePanelEmpuje(_FakePanel):
    def assignment_for_device_on(self, device, table_id):
        if str(device) == "dev-A":
            return {"letra": "A"}
        return None


class _FakeFeedEmpuje:
    """Hub falso: el consejo del asiento 4 está disponible y la
    unión declara a la pantalla A como su dueña."""

    def advice(self, table_id, hero_seat=None):
        return {"available": True, "seat": 4, "street": "preflop",
                "decision": {"action": "CALL", "amount": 5.0,
                             "display_factor": 0.01}}

    def status(self, table_id):
        return {"union": {"streams": [
            {"source_screen": "A", "hero_seat": 4}]}}


class _TraductorStub:
    hand_active = True
    table = 5


class TestEmpujeConsejosSinEvento(unittest.TestCase):
    """El empuje entrega el consejo que ningún evento
    transportó (slot resuelto por vencimiento) y no lo repite:
    la firma enviada queda registrada y la segunda pasada no
    reenvía."""

    def setUp(self):
        feed_server._pending_advice().clear()
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE"):
            getattr(feed_server, nombre).clear()

    def test_empuje_envia_una_sola_vez(self):
        bridge = _FakeBridge()
        with mock.patch.object(feed_server, "_CC", bridge), \
                mock.patch.object(feed_server, "_PANEL",
                                  _FakePanelEmpuje()), \
                mock.patch.object(feed_server, "_FEED",
                                  _FakeFeedEmpuje()), \
                mock.patch.object(feed_server, "_CC_TRANSLATORS",
                                  {"dev-A": _TraductorStub()}), \
                mock.patch.object(feed_server, "_photo",
                                  lambda table_id: _photo()):
            feed_server._empuje_consejos_pendientes()
            self.assertEqual(len(bridge.sent), 1)
            self.assertEqual(bridge.sent[0][0], "dev-A")
            self.assertEqual(
                bridge.sent[0][1].get("action"), "CALL")
            # Segunda pasada: la firma ya está registrada como
            # enviada a esta pantalla — no se repite.
            feed_server._empuje_consejos_pendientes()
            self.assertEqual(len(bridge.sent), 1)

    def test_empuje_tiene_hilo_propio(self):
        hilo = feed_server._empuje_asegurar_hilo()
        try:
            self.assertTrue(hilo.is_alive())
            self.assertIs(hilo, feed_server._empuje_asegurar_hilo())
        finally:
            feed_server._EMPUJE_HILO = None


if __name__ == "__main__":
    unittest.main()
