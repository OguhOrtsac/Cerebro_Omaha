"""EL CANDADO DE TURNO Y SU DESTRABE (arreglo del 2026-12-23,
mano …636 de mesa 27, vivo 13:29 CST).

Lo que pasó en vivo: el cerebro calculó CALL 20 para el
héroe, el consejo salió por el socket (sendall sin error) y
el spot quedó registrado en _TURNOS_ENVIADOS — pero el
consejo nunca cuajó en la pantalla del jugador. A partir de
ahí, CADA recomputo del mismo spot se suprimió como
duplicado («un turno, una decisión») durante 48 s, hasta
que el turno murió por tiempo. El vigilante veía el atorón
pero su único remedio, la re-sincronización, devuelve falso
a propósito con la mano activa: no había destrabe.

El arreglo, en dos piezas:

1. PREVENCIÓN — el registro de enviados (sellos, firma y el
   spot del candado) se anota SOLO con el envío CONFIRMADO:
   escrito al socket Y conexión viva al salir de la
   escritura. Un envío sin confirmar NO quema el turno: el
   spot no queda registrado y el consejo puede reintentar.

2. RED DEL VIGILANTE — ante una mesa ATORADA cuyo atorón es
   el candado (spot registrado que nunca cuajó en esa
   pantalla), si la foto viva confirma que el héroe SIGUE
   por actuar en el MISMO spot, el vigilante quita SOLO esa
   llave del registro y re-emite UNA vez por la puerta
   normal de envío. Tope duro: una re-emisión por llave por
   mano (_REEMISIONES_TURNO); sin snapshot ni resync.

Y lo que NO cambia: los duplicados reales del mismo turno
se siguen suprimiendo (la lección de la mano 921), y si el
héroe ya actuó o el spot cambió, el vigilante no toca nada.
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

GAMEID = "261223180726-15825662-0000636-1"
MESA = 27
DEVICE = "jugador1-dev"


# =====================================================================
# Arnés del envío (espejo de test_turno_nunca_mudo)
# =====================================================================

class FakeBridge:
    """El puente CC: send_decision True = los bytes entraron
    al socket. ``conectado`` es lo que is_connected ve DESPUÉS
    de la escritura: con False, el envío queda SIN CONFIRMAR
    (la conexión cayó al escribir o justo después)."""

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
    """El «hub» del envío: advice() devuelve el consejo del
    guion y status() la identidad de la mano …636."""

    def __init__(self):
        self.vigente = None

    def advice(self, table_id, hero_seat=None):
        return self.vigente

    def status(self, table_id):
        return {"hand_id": GAMEID}


def _photo636(acciones=5, pot=50.0, turn_seat=2):
    """La foto del spot de la …636 (mesa 27, preflop): héroe
    asiento 2 con 20 por igualar ante la subida a 20. Lo único
    que cambia entre fotos es el largo del log y el bote — el
    parpadeo de la unión; el SPOT es el mismo."""
    seats = [
        {"seat": 1, "folded": False, "to_call": 0.0,
         "street_bet": 20.0, "stack": 900.0},
        {"seat": 2, "folded": False, "to_call": 20.0,
         "street_bet": 0.0, "stack": 980.0},
        {"seat": 3, "folded": False, "to_call": 0.0,
         "street_bet": 20.0, "stack": 950.0},
    ]
    return {"hand": {
        "hand_number": 636, "hand_active": True,
        "street": "preflop", "pot_total": pot,
        "current_bet": 20.0, "boards": [],
        "turn_seat": turn_seat,
        "action_log": [{"seat": 1}] * acciones,
        "seats": seats,
    }}


CONSEJO = {"available": True, "seat": 2, "street": "preflop",
           "decision": {"action": "CALL", "amount": 20.0}}


class _BaseCandado(unittest.TestCase):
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
        self.feed.vigente = dict(CONSEJO)

    def tearDown(self):
        (feed_server._CC, feed_server._PANEL,
         feed_server._FEED, feed_server._photo) = self._old
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                d.clear()
                d.update(valor)

    # -- utilidades -------------------------------------------------

    def _envia(self, foto):
        self.foto = foto
        firma = feed_server._firma_consejo(self.feed.vigente,
                                           foto)
        self.assertIsNotNone(firma)
        feed_server._anotar_foto_envio(MESA, foto)
        with redirect_stdout(io.StringIO()):
            feed_server._cc_send_advice(
                MESA, "A", self.feed.vigente, firma=firma)
        return firma

    def _clave(self, foto):
        return feed_server._clave_turno(
            self.feed.vigente, foto, hand_ref=GAMEID)

    def _vigilante(self, foto):
        """Corre el vigilante con la foto dada y un traductor
        con mano activa en la mesa; el resync no puede (mano
        activa), como en vivo."""
        self.foto = foto
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = MESA
        tr._resync_snapshot.return_value = False
        tr._ensure_snapshot.return_value = False
        feed_server._ULTIMA_VIGILANCIA = 0.0
        buf = io.StringIO()
        with mock.patch.object(feed_server, "_CC_TRANSLATORS",
                               {DEVICE: tr}), \
                redirect_stdout(buf):
            atoradas = feed_server._vigilante()
        return atoradas, buf.getvalue()

    def _sello_viejo(self):
        """El sello por pantalla queda 60 s atrás: la pantalla
        lleva un minuto sin consejo, como en la …636."""
        feed_server._ULTIMO_CONSEJO_PANTALLA[(MESA, "A")] = (
            self.feed, time.monotonic() - 60.0)


# =====================================================================
# Pieza 1: sin confirmación no hay registro
# =====================================================================

class TestEnvioSinConfirmarNoRegistra(_BaseCandado):
    def test_escrito_pero_conexion_caida_no_quema_el_turno(self):
        """El escenario …636 en su raíz: send_decision dice
        True (los bytes entraron al socket) pero la conexión
        ya no está viva al salir de la escritura — el consejo
        no cuajó en la pantalla. Antes: el spot quedaba
        registrado y todo recomputo se suprimía. Ahora: el
        spot NO queda registrado, la firma tampoco, y el
        reintento posterior SÍ sale."""
        foto = _photo636()
        clave = self._clave(foto)
        self.bridge.conectado = False
        self._envia(foto)
        self.assertEqual(len(self.bridge.sent), 1,
                         "los bytes sí salieron al socket")
        self.assertFalse(
            feed_server._turno_ya_enviado(MESA, "A", clave),
            "un envío sin confirmar no debe registrar el spot")
        self.assertNotIn((MESA, "A"),
                         feed_server._CONSEJOS_ENVIADOS,
                         "la firma tampoco debe quedar sellada")
        # La pantalla se reconecta y el consejo se reintenta:
        # sale, y ahora sí queda registrado.
        self.bridge.conectado = True
        self._envia(foto)
        self.assertEqual(len(self.bridge.sent), 2)
        self.assertTrue(
            feed_server._turno_ya_enviado(MESA, "A", clave))

    def test_escritura_fallida_no_registra(self):
        """send_decision False (socket roto al escribir): el
        comportamiento de siempre — nada se registra."""
        foto = _photo636()
        clave = self._clave(foto)
        self.bridge.escritura_ok = False
        self._envia(foto)
        self.assertEqual(len(self.bridge.sent), 0)
        self.assertFalse(
            feed_server._turno_ya_enviado(MESA, "A", clave))


# =====================================================================
# Lo que no cambia: el duplicado real se sigue suprimiendo
# =====================================================================

class TestDuplicadoRealSeSigueSuprimiendo(_BaseCandado):
    def test_mismo_spot_una_sola_salida_aunque_parpadee(self):
        """Tras un envío CONFIRMADO, el mismo spot no vuelve a
        salir: ni con la misma firma ni con la firma
        parpadeada de la unión (la lección de la 921)."""
        self._envia(_photo636(acciones=5, pot=50.0))
        self._envia(_photo636(acciones=6, pot=55.0))
        self._envia(_photo636(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)


# =====================================================================
# Pieza 2: la red del vigilante
# =====================================================================

class TestVigilanteDestrabaUnaVez(_BaseCandado):
    def test_spot_registrado_que_no_cuajo_se_reemite_una_vez(self):
        """La …636 completa: envío confirmado y spot
        registrado, pero el consejo no cuajó en la pantalla;
        el estado parpadea (firma nueva, MISMO spot) y la
        pantalla lleva un minuto sin consejo. El vigilante
        detecta la atorada, quita SOLO esa llave y re-emite
        una vez por la puerta normal. La re-emisión queda
        registrada como la decisión del turno."""
        self._envia(_photo636(acciones=5, pot=50.0))
        self.assertEqual(len(self.bridge.sent), 1)
        self._sello_viejo()
        atoradas, salida = self._vigilante(
            _photo636(acciones=6, pot=55.0))
        self.assertEqual(len(atoradas), 1, salida)
        self.assertIn("ATORADA", salida)
        self.assertTrue(atoradas[0]["destrabe"], salida)
        self.assertTrue(atoradas[0]["reemitido"], salida)
        self.assertEqual(len(self.bridge.sent), 2,
                         "la re-emisión única debió salir")
        _dev, decision = self.bridge.sent[1]
        self.assertEqual(decision["action"], "CALL")
        self.assertEqual(decision["amount"], 20.0)
        clave = self._clave(_photo636())
        self.assertTrue(
            feed_server._turno_ya_enviado(MESA, "A", clave),
            "la re-emisión vuelve a registrar el spot")

    def test_segundo_atoron_del_mismo_spot_ya_no_destraba(self):
        """Tope duro: si el MISMO spot se atasca otra vez en
        la misma mano, no hay segunda re-emisión — el
        vigilante lo registra como atorada y nada más."""
        self._envia(_photo636(acciones=5, pot=50.0))
        self._sello_viejo()
        self._vigilante(_photo636(acciones=6, pot=55.0))
        self.assertEqual(len(self.bridge.sent), 2)
        # Otro parpadeo (firma nueva, mismo spot) y otro
        # minuto de silencio: la llave ya gastó su re-emisión.
        self._sello_viejo()
        atoradas, salida = self._vigilante(
            _photo636(acciones=7, pot=60.0))
        self.assertEqual(len(atoradas), 1, salida)
        self.assertFalse(atoradas[0]["destrabe"], salida)
        self.assertEqual(len(self.bridge.sent), 2,
                         "no debe haber segunda re-emisión")
        clave = self._clave(_photo636())
        self.assertTrue(
            feed_server._turno_ya_enviado(MESA, "A", clave),
            "el spot sigue registrado: el candado no se abrió")

    def test_heroe_ya_no_por_actuar_no_se_destraba(self):
        """Si la foto viva dice que ya no es el turno del
        héroe (actuó o el turno pasó), el vigilante no toca
        el registro: destrabar ahí sería re-emitir un consejo
        de un turno muerto."""
        self._envia(_photo636(acciones=5, pot=50.0))
        self._sello_viejo()
        atoradas, salida = self._vigilante(
            _photo636(acciones=6, pot=55.0, turn_seat=3))
        self.assertEqual(len(atoradas), 1, salida)
        self.assertFalse(atoradas[0]["destrabe"], salida)
        self.assertEqual(len(self.bridge.sent), 1)
        clave = self._clave(_photo636())
        self.assertTrue(
            feed_server._turno_ya_enviado(MESA, "A", clave))

    def test_spot_no_registrado_no_es_del_candado(self):
        """Un atorón sin spot registrado no es del candado:
        el destrabe devuelve None y no anota re-emisión."""
        foto = _photo636()
        clave = feed_server._destrabe_turno_atorado(
            MESA, "A", dict(CONSEJO), seat=2)
        self.assertIsNone(clave)
        self.assertNotIn((MESA, "A"),
                         feed_server._REEMISIONES_TURNO)


if __name__ == "__main__":
    unittest.main()
