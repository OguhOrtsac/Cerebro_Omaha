"""Pruebas de regresión de las correcciones del servidor
(diagnóstico CC fases 1 y 2, 2026-12-04), todas en
``feed_server.py``:

- Falla 5: anti-duplicado por turno — dos consejos con la
  misma firma de estado producen UN solo envío; y el consejo
  rancio (el héroe ya se retiró, o la mano ya avanzó) no se
  envía nunca.
- Falla 7: el vigilante juzga POR PANTALLA (el consejo a A no
  tapa el silencio de B) y corre en su propio hilo
  temporizador, sin depender de que llegue tráfico.
- Hallazgo C: una acción rechazada deja la mesa marcada para
  resync, con la mesa y la causa en el registro; el vigilante
  procesa la marca.
- Falla 4 (parte segura): el anti-duplicado es también lo que
  evita el reenvío tras el recálculo por evento; la
  sincronización de panel una sola vez por evento la cubre la
  suite del panel (el modelo nuevo sigue entrando con el
  primer evento de la mano: test_panel_cambios).

Se usan dobles falsos del panel y del puente, como en
test_cc_wiring.py; sin red ni APK.
"""

import io
import sys
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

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

    def is_connected(self, device_id):
        return True


class FakePanel:
    """Asignaciones letra <-> usuario y dispositivo -> letra."""

    def __init__(self, mapping, por_dispositivo=None):
        # mapping: {(table_id, letra): usuario}
        self.mapping = mapping
        # por_dispositivo: {(table_id, dispositivo): letra}
        self.por_dispositivo = por_dispositivo or {}

    def assignment_for_letter(self, table_id, letra):
        usuario = self.mapping.get((int(table_id), str(letra)))
        if usuario is None:
            return None
        return {"usuario": usuario, "letra": letra}

    def assignment_for_device_on(self, device, table_id):
        letra = self.por_dispositivo.get(
            (int(table_id), str(device)))
        if letra is None:
            return None
        return {"letra": letra}


def _photo(hand_number=7, to_call=5.0, folded_seat=None,
           acciones=1):
    seats = []
    for s in (1, 2, 3):
        seats.append({
            "seat": s,
            "folded": folded_seat == s,
            "to_call": to_call if s == 1 else 0.0,
            "street_bet": 0.0,
            "stack": 100.0,
        })
    return {"hand": {
        "hand_number": hand_number,
        "hand_active": True,
        "street": "preflop",
        "pot_total": 15.0,
        "current_bet": to_call,
        "boards": [],
        "action_log": [{"seat": 2}] * acciones,
        "seats": seats,
    }}


ADVICE = {"available": True, "seat": 1, "street": "preflop",
          "decision": {"action": "CALL", "amount": 5.0}}


class _BaseRegistros(unittest.TestCase):
    """Aísla los registros en memoria del envío entre pruebas."""

    def setUp(self):
        self._guardados = {}
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE", "_ULTIMO_CONSEJO",
                       "_TURNOS_ENVIADOS"):
            d = getattr(feed_server, nombre)
            self._guardados[nombre] = dict(d)
            d.clear()

    def tearDown(self):
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre)
            d.clear()
            d.update(valor)


class TestAntiDuplicado(_BaseRegistros):
    def setUp(self):
        super().setUp()
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1"})

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel
        super().tearDown()

    def test_dos_eventos_mismo_estado_un_solo_envio(self):
        photo = _photo()
        firma = feed_server._firma_consejo(ADVICE, photo)
        self.assertIsNotNone(firma)
        feed_server._anotar_foto_envio(2, photo)
        feed_server._cc_send_advice(2, "A", ADVICE, firma=firma)
        # El recálculo por un segundo evento con el MISMO
        # estado (la copia tardía de otra pantalla) no reenvía.
        feed_server._cc_send_advice(2, "A", ADVICE, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)

    def test_estado_nuevo_si_se_envia(self):
        photo = _photo()
        firma = feed_server._firma_consejo(ADVICE, photo)
        feed_server._anotar_foto_envio(2, photo)
        feed_server._cc_send_advice(2, "A", ADVICE, firma=firma)
        # El rival sube: el to_call del héroe cambia, la firma
        # cambia y el consejo nuevo SÍ sale (el re-disparo tras
        # el check no se toca).
        photo2 = _photo(to_call=10.0, acciones=2)
        advice2 = {"available": True, "seat": 1,
                   "street": "preflop",
                   "decision": {"action": "CALL", "amount": 10.0}}
        firma2 = feed_server._firma_consejo(advice2, photo2)
        self.assertNotEqual(firma, firma2)
        feed_server._anotar_foto_envio(2, photo2)
        feed_server._cc_send_advice(2, "A", advice2, firma=firma2)
        self.assertEqual(len(self.bridge.sent), 2,
                         self.bridge.sent)

    def test_sin_firma_comportamiento_de_siempre(self):
        # Las llamadas directas sin firma (el camino antiguo)
        # no se deduplican: compatibilidad con lo ya probado.
        feed_server._cc_send_advice(2, "A", ADVICE)
        feed_server._cc_send_advice(2, "A", ADVICE)
        self.assertEqual(len(self.bridge.sent), 2,
                         self.bridge.sent)


class TestConsejoRancio(_BaseRegistros):
    def setUp(self):
        super().setUp()
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1"})

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel
        super().tearDown()

    def test_heroe_foldeado_no_recibe_el_consejo(self):
        # El consejo se calculó con la foto SIN el fold; para
        # cuando va a salir, la foto vigente ya trae al héroe
        # retirado en esta mano: no se envía (era el CHECK que
        # en la fase 2 llegó DESPUÉS del fold del héroe).
        firma = feed_server._firma_consejo(ADVICE, _photo())
        feed_server._anotar_foto_envio(2, _photo(folded_seat=1))
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", ADVICE,
                                        firma=firma)
        self.assertEqual(self.bridge.sent, [])
        self.assertIn("ya se retiró", buf.getvalue())

    def test_mano_nueva_no_recibe_el_consejo_viejo(self):
        firma = feed_server._firma_consejo(
            ADVICE, _photo(hand_number=7))
        feed_server._anotar_foto_envio(2, _photo(hand_number=8))
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", ADVICE,
                                        firma=firma)
        self.assertEqual(self.bridge.sent, [])
        self.assertIn("ya avanzó", buf.getvalue())


class TestVigilantePorPantalla(_BaseRegistros):
    def setUp(self):
        super().setUp()
        self._old = {nombre: getattr(feed_server, nombre)
                     for nombre in ("_FEED", "_PANEL",
                                    "_CC_TRANSLATORS")}

    def tearDown(self):
        for nombre, valor in self._old.items():
            setattr(feed_server, nombre, valor)
        # Retirar el hilo del vigilante si esta clase lo arrancó.
        feed_server._VIGILANTE_HILO = None
        super().tearDown()

    def _traductor(self, table=33):
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = table
        tr._resync_snapshot.return_value = False
        tr._ensure_snapshot.return_value = False
        return tr

    def test_el_consejo_a_una_pantalla_no_tapa_el_silencio_de_otra(self):
        # Falla 7 en su forma exacta: la mesa recibió consejo
        # hace nada (sello de mesa fresco) y la pantalla A
        # también — pero la pantalla B lleva sin el suyo. El
        # vigilante viejo callaba; el nuevo señala a B.
        feed = mock.Mock()
        feed.advice.return_value = {
            "available": True, "note": "turno del héroe",
            "decision": {"action": "CALL", "amount": 5.0}}
        feed.status.return_value = {"union": {"streams": []}}
        panel = FakePanel(
            {(33, "A"): "jugador1", (33, "B"): "jugador2"},
            por_dispositivo={(33, "devA"): "A",
                             (33, "devB"): "B"})
        with mock.patch.object(feed_server, "_FEED", feed), \
                mock.patch.object(feed_server, "_PANEL", panel), \
                mock.patch.object(
                    feed_server, "_CC_TRANSLATORS",
                    {"devA": self._traductor(),
                     "devB": self._traductor()}):
            ahora = time.monotonic()
            feed_server._ULTIMO_CONSEJO[33] = ahora
            feed_server._ULTIMO_CONSEJO_PANTALLA[(33, "A")] = \
                (feed, ahora)
            buf = io.StringIO()
            with redirect_stdout(buf):
                atoradas = feed_server._vigilante(force=True)
        self.assertEqual(len(atoradas), 1, atoradas)
        self.assertEqual(atoradas[0]["table_id"], 33)
        self.assertEqual(atoradas[0]["screen"], "B")
        self.assertEqual(atoradas[0]["device"], "devB")
        self.assertIn("pantalla B", buf.getvalue())

    def test_hilo_propio_del_vigilante(self):
        hilo = feed_server._vigilante_asegurar_hilo()
        try:
            self.assertTrue(hilo.is_alive())
            self.assertIs(hilo,
                          feed_server._vigilante_asegurar_hilo())
        finally:
            feed_server._VIGILANTE_HILO = None


class TestResyncHallazgoC(_BaseRegistros):
    def tearDown(self):
        feed_server._VIGILANTE_HILO = None
        super().tearDown()

    def test_accion_rechazada_marca_la_mesa(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._notar_resultado_evento(
                44, {"type": "action", "hand_id": "h1"}, 422,
                {"ok": False,
                 "error": {"code": "SUBIDA_ILEGAL"},
                 "state": _photo()})
        entrada = feed_server._RESYNC_PENDIENTE.get(44)
        self.assertIsNotNone(entrada)
        _hub, marca = entrada
        self.assertEqual(marca["causa"], "SUBIDA_ILEGAL")
        self.assertIn("RESYNC mesa 44", buf.getvalue())
        self.assertIn("SUBIDA_ILEGAL", buf.getvalue())

    def test_accion_aplicada_no_marca(self):
        feed_server._notar_resultado_evento(
            44, {"type": "action", "hand_id": "h1"}, 200,
            {"ok": True, "applied": True, "state": _photo()})
        self.assertNotIn(44, feed_server._RESYNC_PENDIENTE)

    def test_snapshot_aplicado_limpia_la_marca(self):
        feed_server._notar_resultado_evento(
            44, {"type": "action", "hand_id": "h1"}, 422,
            {"ok": False, "error": {"code": "SUBIDA_ILEGAL"},
             "state": _photo()})
        self.assertIn(44, feed_server._RESYNC_PENDIENTE)
        feed_server._notar_resultado_evento(
            44, {"type": "snapshot", "hand_id": "h2"}, 200,
            {"ok": True, "applied": True, "state": _photo()})
        self.assertNotIn(44, feed_server._RESYNC_PENDIENTE)

    def test_el_vigilante_procesa_la_marca(self):
        # Sin mocks del hub: la marca nace del _FEED real y el
        # vigilante corre con ese mismo hub (la mesa 44 no
        # existe, así que el consejo sale «no disponible» y la
        # pasada solo procesa la marca).
        feed_server._notar_resultado_evento(
            44, {"type": "action", "hand_id": "h1"}, 422,
            {"ok": False, "error": {"code": "SUBIDA_ILEGAL"},
             "state": _photo()})
        # La marca envejece más allá del umbral: la mano no se
        # curó sola y el vigilante ya debe intentar el resync.
        hub, marca = feed_server._RESYNC_PENDIENTE[44]
        feed_server._RESYNC_PENDIENTE[44] = (
            hub, {**marca, "cuando": time.monotonic() - 100.0})
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = 44
        tr._resync_snapshot.return_value = True
        tr._ensure_snapshot.return_value = True
        with mock.patch.object(feed_server, "_CC_TRANSLATORS",
                               {"devX": tr}):
            buf = io.StringIO()
            with redirect_stdout(buf):
                feed_server._vigilante(force=True)
        self.assertNotIn(44, feed_server._RESYNC_PENDIENTE)
        self.assertIn("RESYNC mesa 44: intento", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
