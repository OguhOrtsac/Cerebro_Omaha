"""Ver una mesa en el Super Panel no debe colgar el servicio.

Bug en vivo 2026-12-04 ~12:55 CST (y otra vez antes): Hugo ve una
mesa en el panel («ver mesas» -> mesa de jugador2) y el programa
«truena»: el panel ya no muestra las mesas y ninguna pantalla recibe
consejos. El proceso NO muere (pid vivo, puertos en LISTEN, 3 CC
conectadas), /salud se queda colgado y no se envía ningún consejo
entre 18:54:05 y 18:58:38 UTC. Un reinicio lo arregla.

Causa raíz: la ingesta CC (y el POST /api/feed/event) corre BAJO el
candado global ``feed_server._LOCK`` de principio a fin, INCLUIDO el
envío del consejo por el socket CC (``conn.sendall`` sin timeout).
Si ese envío (o cualquier paso de la aplicación del evento) se
atasca, el hilo queda con _LOCK tomado para siempre: la ingesta de
las demás pantallas se congela (nada de consejos), /salud se cuelga
(lo necesita para leer las estadísticas) y el panel se cuelga (sus
vistas de mesa necesitan el candado del feed). El panel es la
VÍCTIMA, no la causa: ver la mesa solo coincide con el cuelgue
porque su petición se queda esperando el mismo candado.

El arreglo (feed, no panel):
1. El consejo se envía FUERA de _LOCK (se calcula dentro, se manda
   fuera).
2. El socket CC tiene timeout de envío (SO_SNDTIMEO): un cliente
   parado no bloquea el envío para siempre (y se lo da de baja).
3. /salud (y cc-estado) leen las estadísticas SIN _LOCK (foto
   best-effort): el diagnóstico siempre responde.
"""

import socket
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from cc_server import (  # noqa: E402
    CCBridge,
    CS_LOGIN,
    SC_LOGIN,
    SC_SETTINGS,
    encode_cslogin,
    frame_package,
    read_package,
)
from test_cc_ingest import (  # noqa: E402
    TestIngestaServidor,
    mano_plo5_legal,
    paquete_cspacket,
)


class TestEnvioCCConTimeout(unittest.TestCase):
    """El envío a un cliente CC parado no puede bloquear para
    siempre: sin timeout de envío, un ``sendall`` atascado deja
    colgado al hilo que lo llamó (y con él, a todo el feed)."""

    def test_envio_a_cliente_parado_falla_rapido(self):
        bridge = CCBridge("127.0.0.1", 0)
        bridge.start()
        try:
            port = bridge._server.server_address[1]
            sock = socket.create_connection(("127.0.0.1", port))
            sock.settimeout(5)
            # El cliente deja de leer: ventana chica para que el
            # buffer de envío se llene con pocos mensajes.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF,
                            2048)
            seq = [0]

            def send(pkg_type, data=b""):
                seq[0] += 1
                sock.sendall(frame_package(pkg_type, data, seq[0]))

            send(CS_LOGIN, encode_cslogin(device_id="jugador1"))
            pkg_type, _ = read_package(sock)
            self.assertEqual(pkg_type, SC_LOGIN)
            pkg_type, _ = read_package(sock)
            self.assertEqual(pkg_type, SC_SETTINGS)
            # (a partir de aquí NUNCA se lee del sock)
            conn = bridge._clients["jugador1"]["conn"]
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF,
                            2048)
            done = []

            def bombardear():
                for _ in range(2000):
                    ok = bridge.send_decision(
                        "jugador1", {"action": "CHECK", "amount": 0.0})
                    if not ok:
                        break
                done.append(True)

            hilo = threading.Thread(target=bombardear, daemon=True)
            hilo.start()
            hilo.join(timeout=15)
            self.assertFalse(
                hilo.is_alive(),
                "el envío a un cliente parado se quedó bloqueado "
                "para siempre (sin timeout de envío): ese hilo es "
                "el que en vivo deja colgado _LOCK, /salud y el "
                "consejo de todas las mesas")
            self.assertTrue(done)
            sock.close()
        finally:
            bridge.stop()


class TestSaludSinBloqueo(unittest.TestCase):
    """/salud tiene que responder aunque la ingesta esté colgada:
    hoy toma _LOCK para leer las estadísticas, así que si un hilo
    se queda con _LOCK tomado, el diagnóstico también se cuelga."""

    def test_salud_responde_con_lock_tomado(self):
        guardado = {}
        for name in ("_CC_TRANSLATORS", "_CC", "_CC_INGEST_STATS",
                     "_CC_CARD_CODEC", "_CC_CARD_CODEC_LOADED"):
            guardado[name] = getattr(feed_server, name)
        feed_server._CC_TRANSLATORS = {}
        feed_server._CC = None
        feed_server._CC_INGEST_STATS = {"paquetes": 0,
                                        "excepciones": 0}
        feed_server._CC_CARD_CODEC = None
        feed_server._CC_CARD_CODEC_LOADED = True
        try:
            # Un hilo «atascado» toma _LOCK y NO lo suelta.
            feed_server._LOCK.acquire()
            try:
                done = []

                def llamar():
                    try:
                        done.append(feed_server._cc_salud())
                    except Exception as exc:  # noqa: BLE001
                        done.append(exc)

                hilo = threading.Thread(target=llamar, daemon=True)
                hilo.start()
                hilo.join(timeout=3)
                self.assertFalse(
                    hilo.is_alive(),
                    "/salud se quedó esperando _LOCK: con la "
                    "ingesta colgada, el diagnóstico también se "
                    "cuelga y no hay forma de ver que el servicio "
                    "sigue vivo")
                self.assertTrue(done)
                self.assertIsInstance(done[0], dict)
                self.assertIn("dispositivos_conectados", done[0])
            finally:
                feed_server._LOCK.release()
        finally:
            for name, value in guardado.items():
                setattr(feed_server, name, value)


class TestConsejoFueraDelLock(TestIngestaServidor):
    """El consejo se envía FUERA del candado global del feed.

    Hoy ``_cc_send_advice`` corre dentro del ``with _LOCK`` de
    ``_cc_apply_event`` (y del POST /api/feed/event): un envío
    atascado deja _LOCK tomado y congela la ingesta de todas las
    pantallas, /salud y el panel. Después del arreglo, el consejo
    se calcula dentro del candado y se manda fuera de él."""

    def test_consejo_se_envia_fuera_del_lock_global(self):
        observado = []
        orig = self.bridge.send_decision

        def espiar(device_id, decision, *, delay_ms=None,
                   subtype=0):
            # ¿El hilo que manda el consejo tiene _LOCK tomado?
            observado.append(feed_server._LOCK._is_owned())
            return orig(device_id, decision, delay_ms=delay_ms,
                        subtype=subtype)

        self.bridge.send_decision = espiar
        try:
            for registro in mano_plo5_legal():
                feed_server._cc_ingest_packet(
                    "jugador1", paquete_cspacket(registro))
        finally:
            self.bridge.send_decision = orig
        self.assertTrue(self.bridge.sent,
                        "la mano debió producir al menos un consejo")
        self.assertTrue(
            observado,
            "no se observó ningún envío de consejo")
        self.assertFalse(
            any(observado),
            "el consejo se envió con _LOCK tomado: un envío "
            "atascado congelaría la ingesta, /salud y el panel")
