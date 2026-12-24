"""EL VETO DE FIRMA Y SU REINTENTO (defecto hermano nº 2,
2026-12-23, mano 1192 de mesa 30) Y EL MONTO QUE CAMBIA
(caso obligatorio nº 3, mano 1198 de mesa 29).

Mano 1192 (torneo Hold'em, mesa 30): el estado del
dispositivo llegó inestable toda la mano — ráfagas de
estados inválidos y vetos repetidos de «NO enviado: el
estado cambió desde el cálculo (firma distinta…)». El
héroe tenía full house y en el turn no sobrevivió NINGÚN
consejo: la guarda de firma vetaba y el flujo callaba, sin
reintentar jamás con un recálculo sobre el estado fresco.

Mano 1198 (mesa 29, jugador 3): en el river se emitió CALL
135 y DESPUÉS cambió el monto por igualar; la decisión
recalculada (CALL 343, equity 0.398) quedó registrada pero
su consejo nunca se emitió — el jugador pagó los 343 sin
consejo fresco y la mano costó −190 bb. Con el estado
moviéndose entre el cálculo y el envío, la guarda que se
lo comía es la misma del veto de firma.

El arreglo: ante un veto por firma, UN recálculo inmediato
sobre el estado vigente y UN intento de envío con la firma
nueva, por la puerta normal (que reaplica todas sus
guardas). Tope duro: un reintento por turno
(_REINTENTOS_FIRMA). Si el segundo intento también veta, o
no hay consejo fresco válido, el veto se asienta con su
motivo y no se insiste — sin estado válido no sale basura.
"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402

GAMEID_1192 = "261223000000-15084276-0001192-1"
GAMEID_1198 = "261223000000-15846506-0001198-1"


# =====================================================================
# Arnés (espejo de test_candado_turno_destrabe)
# =====================================================================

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
    def __init__(self, mapping, por_dispositivo=None):
        self.mapping = mapping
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


class _FeedGuion:
    """advice() devuelve el consejo del guion y CUENTA las
    llamadas: el recálculo del reintento se mide ahí."""

    def __init__(self, hand_id):
        self.vigente = None
        self.hand_id = hand_id
        self.advice_calls = 0

    def advice(self, table_id, hero_seat=None):
        self.advice_calls += 1
        return self.vigente

    def status(self, table_id):
        return {"hand_id": self.hand_id}


class FotoFuente:
    """La foto «viva» de la mesa: consume la cola si hay
    (el estado se mueve DURANTE el envío) y si no, devuelve
    la foto actual."""

    def __init__(self):
        self.actual = None
        self.cola = []

    def __call__(self, tid):
        if self.cola:
            return self.cola.pop(0)
        return self.actual


def _foto(turn_seat=2, **kw):
    seats = [
        {"seat": 1, "folded": False,
         "to_call": 0.0, "street_bet": kw["current_bet"],
         "stack": 5000.0},
        {"seat": 2, "folded": False,
         "to_call": kw["to_call"], "street_bet": 0.0,
         "stack": 5000.0},
        {"seat": 3, "folded": True,
         "to_call": 0.0, "street_bet": 0.0, "stack": 0.0},
    ]
    return {"hand": {
        "hand_number": kw["hand_number"], "hand_active": True,
        "street": kw["street"], "pot_total": kw["pot"],
        "current_bet": kw["current_bet"],
        "boards": kw["boards"], "turn_seat": turn_seat,
        "action_log": [{"seat": 1}] * kw["acciones"],
        "seats": seats,
    }}


def foto1192(acciones, pot):
    """El turn de la 1192: héroe con 100 por igualar; entre
    una foto y la siguiente solo parpadea el log y el bote."""
    return _foto(hand_number=1192, street="turn", to_call=100.0,
                 current_bet=100.0, pot=pot, acciones=acciones,
                 boards=[["Td", "7s", "7c", "7d"]])


def foto1198(to_call, acciones, pot):
    """El river de la 1198: el spot cambia de verdad cuando
    el por igualar pasa de 135 a 343; el parpadeo posterior
    (R3) mueve solo log y bote."""
    return _foto(hand_number=1198, street="river",
                 to_call=to_call, current_bet=to_call, pot=pot,
                 acciones=acciones,
                 boards=[["Td", "7s", "7c", "7d", "3h"]])


CONSEJO_1192 = {"available": True, "seat": 2, "street": "turn",
                "decision": {"action": "CALL", "amount": 100.0}}
CONSEJO_135 = {"available": True, "seat": 2, "street": "river",
               "equity": 0.512,
               "decision": {"action": "CALL", "amount": 135.0}}
CONSEJO_343 = {"available": True, "seat": 2, "street": "river",
               "equity": 0.398,
               "decision": {"action": "CALL", "amount": 343.0}}


class _BaseVeto(unittest.TestCase):
    NOMBRES = ("_CONSEJOS_ENVIADOS", "_ULTIMO_CONSEJO_PANTALLA",
               "_FOTO_ENVIO", "_RESYNC_PENDIENTE",
               "_ULTIMO_CONSEJO", "_TURNOS_ENVIADOS",
               "_REEMISIONES_TURNO", "_REINTENTOS_FIRMA")
    HAND_ID = GAMEID_1192
    MESA = 30

    def setUp(self):
        self._guardados = {}
        for nombre in self.NOMBRES:
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                self._guardados[nombre] = dict(d)
                d.clear()
        self._old = (feed_server._CC, feed_server._PANEL,
                     feed_server._FEED, feed_server._photo)
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel(
            {(30, "A"): "jugador1", (29, "A"): "jugador3"})
        self.feed = _FeedGuion(self.HAND_ID)
        feed_server._FEED = self.feed
        self.fuente = FotoFuente()
        feed_server._photo = self.fuente

    def tearDown(self):
        (feed_server._CC, feed_server._PANEL,
         feed_server._FEED, feed_server._photo) = self._old
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                d.clear()
                d.update(valor)

    def _envia(self, mesa, advice, foto_calculo):
        firma = feed_server._firma_consejo(advice, foto_calculo)
        self.assertIsNotNone(firma)
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(mesa, "A", advice,
                                        firma=firma)
        return buf.getvalue()


# =====================================================================
# Mano 1192: el veto de firma con reintento
# =====================================================================

class Test1192VetoConReintento(_BaseVeto):
    def test_veto_recalcula_y_el_consejo_sale(self):
        """El consejo se calculó con la foto A; al enviar, el
        estado ya parpadeó (foto B: mismo spot, firma
        distinta) y la guarda lo veta. Con el arreglo, el
        veto dispara UN recálculo sobre el estado vigente y
        el consejo fresco SÍ sale — el turn de la 1192 ya no
        muere mudo."""
        foto_a = foto1192(acciones=5, pot=300.0)
        foto_b = foto1192(acciones=6, pot=320.0)
        self.fuente.cola = [foto_b, foto_b]
        self.fuente.actual = foto_b
        self.feed.vigente = dict(CONSEJO_1192)
        salida = self._envia(30, dict(CONSEJO_1192), foto_a)
        self.assertEqual(self.feed.advice_calls, 1,
                         "exactamente un recálculo")
        self.assertEqual(len(self.bridge.sent), 1, salida)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "CALL")
        self.assertEqual(decision["amount"], 100.0)
        self.assertIn("reintento único", salida)

    def test_veto_sin_consejo_fresco_no_sale_basura(self):
        """El recálculo no encuentra consejo válido (el
        cerebro no puede decidir sobre el estado fresco):
        el veto se asienta con su motivo y NO sale nada."""
        foto_a = foto1192(acciones=5, pot=300.0)
        foto_b = foto1192(acciones=6, pot=320.0)
        self.fuente.cola = [foto_b, foto_b]
        self.fuente.actual = foto_b
        self.feed.vigente = {"available": False,
                             "note": "sin cartas del héroe"}
        salida = self._envia(30, dict(CONSEJO_1192), foto_a)
        self.assertEqual(self.feed.advice_calls, 1)
        self.assertEqual(len(self.bridge.sent), 0, salida)
        self.assertIn("NO enviado: el estado cambió", salida)

    def test_segundo_veto_se_asienta_sin_insistir(self):
        """El estado se mueve OTRA vez durante el reintento
        (foto C): la guarda veta el consejo recalculado y ahí
        se acaba — un solo recálculo, ninguna insistencia, y
        el veto queda asentado en el log."""
        foto_a = foto1192(acciones=5, pot=300.0)
        foto_b = foto1192(acciones=6, pot=320.0)
        foto_c = foto1192(acciones=7, pot=340.0)
        self.fuente.cola = [foto_b, foto_b, foto_c]
        self.fuente.actual = foto_c
        self.feed.vigente = dict(CONSEJO_1192)
        salida = self._envia(30, dict(CONSEJO_1192), foto_a)
        self.assertEqual(self.feed.advice_calls, 1,
                         "un solo recálculo por turno")
        self.assertEqual(len(self.bridge.sent), 0, salida)
        self.assertIn("NO enviado: el estado cambió", salida)


# =====================================================================
# Mano 1198: el monto cambia tras la emisión (caso nº 3)
# =====================================================================

class Test1198MontoCambia(_BaseVeto):
    HAND_ID = GAMEID_1198
    MESA = 29

    def test_consejo_nuevo_tras_cambio_de_monto_sale(self):
        """Emisión confirmada de CALL 135 en el river; el
        rival mueve el monto y el por igualar pasa a 343; la
        decisión recalculada (CALL 343) se envía y SALE: es
        otro spot y ninguna guarda puede comérselo."""
        r1 = foto1198(to_call=135.0, acciones=8, pot=400.0)
        r2 = foto1198(to_call=343.0, acciones=10, pot=900.0)
        self.fuente.actual = r1
        self._envia(29, dict(CONSEJO_135), r1)
        self.assertEqual(len(self.bridge.sent), 1)
        self.fuente.actual = r2
        self._envia(29, dict(CONSEJO_343), r2)
        self.assertEqual(len(self.bridge.sent), 2,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[1]
        self.assertEqual(decision["action"], "CALL")
        self.assertEqual(decision["amount"], 343.0)

    def test_consejo_343_vetado_por_parpadeo_sale_por_reintento(self):
        """La caza del mecanismo de la 1198: la decisión de
        343 se calculó con la foto R2, pero entre el cálculo
        y el envío el estado parpadeó (R3: mismo spot, firma
        distinta) y la guarda de firma la vetaba en silencio
        — sin el arreglo, el consejo de 343 nunca se emite.
        Con el reintento único, el recálculo sale con la
        firma del estado vigente y el consejo llega."""
        r1 = foto1198(to_call=135.0, acciones=8, pot=400.0)
        r2 = foto1198(to_call=343.0, acciones=10, pot=900.0)
        r3 = foto1198(to_call=343.0, acciones=11, pot=940.0)
        self.fuente.actual = r1
        self._envia(29, dict(CONSEJO_135), r1)
        self.assertEqual(len(self.bridge.sent), 1)
        self.fuente.actual = r3
        self.feed.vigente = dict(CONSEJO_343)
        salida = self._envia(29, dict(CONSEJO_343), r2)
        self.assertEqual(self.feed.advice_calls, 1, salida)
        self.assertEqual(len(self.bridge.sent), 2, salida)
        _dev, decision = self.bridge.sent[1]
        self.assertEqual(decision["action"], "CALL")
        self.assertEqual(decision["amount"], 343.0)


if __name__ == "__main__":
    unittest.main()
