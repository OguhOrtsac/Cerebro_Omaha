"""LA RÁFAGA RESIDUAL DEL CANDADO (corrección del 2026-12-24,
sesión en vivo del 2026-12-24, mesa 32: manos 1470, 1471,
1476 y 1514).

Lo que pasó en vivo, YA con el paquete nº 2 desplegado
(candado con confirmación + destrabe del vigilante): el spot
recibía su decisión confirmada y el héroe se quedaba
pensando — y mientras el turno seguía abierto, el EMPuje
(cada 2 s) y el camino de eventos volvían a intentar el
envío del MISMO spot cada vez que la firma parpadeaba (el
largo del log y el bote se re-fusionan en la unión sin que
el spot cambie). Cada intento moría en la puerta de turno
imprimiendo «un turno, una decisión»: ráfagas de 8–10
líneas por spot (1470: 8× en 12 s; 1471: 9× y 10× en la
misma mano; 1476: 10×; 1514: 4× en ~5 s en plena tormenta
de eventos del resync).

La causa: la maquinaria de reintento juzga «ya entregado»
por la FIRMA (huella fina del estado: incluye el largo del
log, el bote y el stack), pero el candado juzga por el SPOT
(clave de turno: lo que el héroe enfrenta). Cuando la firma
parpadea y el spot no, empuje y drenaje reintentan contra
un spot ya decidido — la puerta los frena, pero cada freno
es una línea de ráfaga y un recálculo pagado. Y en la 1471
el vigilante, que también juzga por firma, contó la
deliberación del jugador como atorón y quemó el destrabe
del spot dos veces en la misma mano (una por spot).

La corrección: UNA consulta compartida, ``_spot_ya_decidido``,
que calcula la clave de turno con las mismas fuentes que la
puerta de envío y consulta el mismo registro — y los dos
caminos de reintento (el empuje, en su rama de firma y en
la de respaldo, y el drenaje de consejos pendientes del
camino de eventos) la consultan ANTES de intentar: si el
spot ya tiene su decisión, no hay intento, no hay línea y
no hay recálculo de más. La puerta de ``_cc_send_advice``
no se toca (sigue siendo la guarda de último recurso) y el
destrabe del vigilante tampoco (es la red diseñada para la
…636: spot registrado que nunca cuajó en la pantalla).

Sin red ni APK: puente, panel y hub son dobles, como en
test_candado_turno_destrabe.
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

GAMEID = "261224143541-15151234-0001471-1"
MESA = 32
DEVICE = "jugador1-2443083913340892"
LINEA_CANDADO = "un turno, una decisión"


class FakeBridge:
    """send_decision True y conexión viva: todo envío queda
    CONFIRMADO (el spot se registra), como en los envíos
    buenos de la sesión del 2026-12-24."""

    def __init__(self):
        self.sent = []
        self.conectado = True
        self.escritura_ok = True

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        if not self.escritura_ok:
            return False
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return self.conectado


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
    """El hub: advice() devuelve el consejo del guion,
    status() la identidad de la mano y la unión (para que
    _screen_seats resuelva el asiento de la letra A)."""

    def __init__(self):
        self.vigente = None

    def advice(self, table_id, hero_seat=None):
        return self.vigente

    def status(self, table_id):
        return {"hand_id": GAMEID,
                "union": {"streams": [
                    {"source_screen": "A", "hero_seat": 2}]}}


def _photo1471(acciones=5, pot=50.0, turn_seat=2, to_call=0.0,
               current_bet=0.0):
    """La foto del spot de la 1471 (mesa 32, flop 2h Ac 9d):
    héroe asiento 2 por actuar. Entre fotos solo cambian el
    largo del log y el bote — el parpadeo de la unión; el
    SPOT (lo que el héroe enfrenta) es el mismo."""
    seats = [
        {"seat": 1, "folded": False, "to_call": 0.0,
         "street_bet": current_bet, "stack": 900.0},
        {"seat": 2, "folded": False, "to_call": to_call,
         "street_bet": 0.0, "stack": 980.0},
        {"seat": 3, "folded": False, "to_call": 0.0,
         "street_bet": current_bet, "stack": 950.0},
    ]
    return {"hand": {
        "hand_number": 1471, "hand_active": True,
        "street": "flop", "pot_total": pot,
        "current_bet": current_bet,
        "boards": [["2h", "Ac", "9d"]],
        "turn_seat": turn_seat,
        "action_log": [{"seat": 1}] * acciones,
        "seats": seats,
    }}


CONSEJO_CHECK = {"available": True, "seat": 2, "street": "flop",
                 "decision": {"action": "CHECK", "amount": 0.0}}


class _BaseRafaga(unittest.TestCase):
    NOMBRES = ("_CONSEJOS_ENVIADOS", "_ULTIMO_CONSEJO_PANTALLA",
               "_FOTO_ENVIO", "_RESYNC_PENDIENTE",
               "_ULTIMO_CONSEJO", "_TURNOS_ENVIADOS",
               "_REEMISIONES_TURNO")

    def setUp(self):
        self._guardados = {}
        for nombre in self.NOMBRES:
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                self._guardados[nombre] = dict(d)
                d.clear()
        feed_server._drain_pending_advice()
        feed_server._pending_advice().clear()
        self._old = (feed_server._CC, feed_server._PANEL,
                     feed_server._FEED, feed_server._photo)
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel(
            {(MESA, "A"): "jugador1"},
            por_dispositivo={(MESA, DEVICE): "A"})
        self.feed = _FeedGuion()
        feed_server._FEED = self.feed
        self.foto = None
        feed_server._photo = lambda tid: self.foto
        self.feed.vigente = dict(CONSEJO_CHECK)

    def tearDown(self):
        (feed_server._CC, feed_server._PANEL,
         feed_server._FEED, feed_server._photo) = self._old
        feed_server._pending_advice().clear()
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                d.clear()
                d.update(valor)

    # -- utilidades -------------------------------------------------

    def _envia(self, foto):
        """El primer envío del spot, por la puerta normal:
        confirmado, el spot queda registrado."""
        self.foto = foto
        firma = feed_server._firma_consejo(self.feed.vigente,
                                           foto)
        self.assertIsNotNone(firma)
        feed_server._anotar_foto_envio(MESA, foto)
        with redirect_stdout(io.StringIO()):
            feed_server._cc_send_advice(
                MESA, "A", self.feed.vigente, firma=firma)
        return firma

    def _empuje(self, foto):
        """Un ciclo del empuje con la foto dada. Los sellos se
        envejecen 10 s: el freno de ciclo del empuje (2 s) no
        debe tapar el intento — en vivo la ráfaga corría con
        el sello ya viejo, con el héroe pensando."""
        self.foto = foto
        ahora = time.monotonic()
        sellos = feed_server._ULTIMO_CONSEJO_PANTALLA
        for clave_sello in list(sellos):
            hub, _t = sellos[clave_sello]
            sellos[clave_sello] = (hub, ahora - 10.0)
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = MESA
        buf = io.StringIO()
        with mock.patch.object(feed_server, "_CC_TRANSLATORS",
                               {DEVICE: tr}), \
                redirect_stdout(buf):
            feed_server._empuje_consejos_pendientes()
        return buf.getvalue()


# =====================================================================
# La ráfaga del empuje (1470, 1471, 1476)
# =====================================================================

class TestEmpujeNoReintentaSpotDecidido(_BaseRafaga):
    def test_parpadeo_del_mismo_spot_no_es_rafaga(self):
        """El spot recibió su CHECK confirmado y el héroe
        sigue pensando; la unión parpadea (firma nueva, MISMO
        spot) y el empuje despierta tres veces. Antes: tres
        intentos contra la puerta, tres líneas «un turno, una
        decisión». Ahora: ningún intento — el spot ya tiene
        su decisión y el empuje lo sabe antes de intentar."""
        self._envia(_photo1471(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1)
        salida = ""
        for acciones, pot in ((6, 55.0), (7, 60.0), (8, 65.0)):
            salida += self._empuje(
                _photo1471(acciones=acciones, pot=pot))
        self.assertNotIn(LINEA_CANDADO, salida)
        self.assertEqual(
            len(self.bridge.sent), 1,
            "el empuje no debe reintentar un spot ya decidido")

    def test_spot_nuevo_si_sale_por_el_empuje(self):
        """La guarda no tapa consejos de verdad: el rival
        apuesta 29, el spot CAMBIA (por igualar 29) y el
        consejo nuevo (FOLD) sí sale por el empuje."""
        self._envia(_photo1471(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1)
        self.feed.vigente = {
            "available": True, "seat": 2, "street": "flop",
            "decision": {"action": "FOLD", "amount": 0.0}}
        salida = self._empuje(_photo1471(
            acciones=6, pot=79.0, to_call=29.0,
            current_bet=29.0))
        self.assertEqual(len(self.bridge.sent), 2, salida)
        _dev, decision = self.bridge.sent[1]
        self.assertEqual(decision["action"], "FOLD")


# =====================================================================
# La ráfaga del drenaje (camino de eventos; la 1514)
# =====================================================================

class TestDrenajeNoReintentaSpotDecidido(_BaseRafaga):
    def test_eventos_repetidos_del_mismo_spot_no_son_rafaga(self):
        """Tras el envío confirmado, tres eventos del mismo
        spot (la tormenta de reaplicaciones de la 1514)
        dejan su consejo pendiente con la firma del estado
        vigente y el drenaje corre. Antes: tres intentos,
        tres líneas de candado. Ahora: el drenaje descarta
        los tres en silencio — el spot ya está decidido."""
        self._envia(_photo1471(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1)
        foto = _photo1471(acciones=6, pot=55.0)
        self.foto = foto
        firma = feed_server._firma_consejo(self.feed.vigente,
                                           foto)
        for _ in range(3):
            feed_server._pending_advice().append(
                (MESA, "A", dict(CONSEJO_CHECK), firma))
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._drain_pending_advice()
        self.assertNotIn(LINEA_CANDADO, buf.getvalue())
        self.assertEqual(len(self.bridge.sent), 1)


# =====================================================================
# La rama de respaldo del empuje tampoco ráfaga
# =====================================================================

class TestRespaldoNoReintentaSpotDecidido(_BaseRafaga):
    def test_respaldo_no_insiste_en_spot_decidido(self):
        """El spot ya tiene su CHECK confirmado; el cerebro
        deja de dar consejo (available False) y el empuje
        caería al respaldo. Antes: construía el respaldo en
        cada ciclo (con su línea RESPALDO) y la puerta lo
        frenaba con su línea de candado. Ahora: el empuje
        ve el spot decidido antes de construir nada."""
        self._envia(_photo1471(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1)
        self.feed.vigente = {"available": False,
                             "note": "sin consejo"}
        salida = ""
        for acciones, pot in ((6, 55.0), (7, 60.0)):
            salida += self._empuje(
                _photo1471(acciones=acciones, pot=pot))
        self.assertNotIn(LINEA_CANDADO, salida)
        self.assertNotIn("RESPALDO", salida)
        self.assertEqual(len(self.bridge.sent), 1)


if __name__ == "__main__":
    unittest.main()
