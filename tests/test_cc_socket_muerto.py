"""Pruebas de la falla 1 del diagnóstico CC: el socket medio
muerto (docs/sistema_cc_diagnostico_fase2.md).

Antes de la corrección, una conexión que dejaba de hablar sin
cerrar el socket (APK colgada, red caída sin FIN) quedaba en
``_clients`` para siempre: ``is_connected`` decía True,
``/salud`` la contaba como conectada y nadie la expulsaba ni
lo registraba (probado en Fase 2: 120 s de silencio sin
expulsión ni registro; pantalla congelada 27 s contada como
conectada). La corrección: keepalive TCP en el socket, un
barredor que expulsa y registra las conexiones cuya última
señal de vida (el CSPing llega cada 3 s) supera el límite, y
``SO_RCVTIMEO`` de respaldo en la lectura.

Estas pruebas usan umbrales cortos (1.5 s) vía los parámetros
del puente; contra el puente SIN la corrección, el constructor
no acepta esos parámetros y las pruebas de expulsión fallan
porque la conexión muda nunca se expulsa.
"""

import contextlib
import io
import socket
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent
                       / "app_local"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cc_server  # noqa: E402
from cc_server import CCBridge  # noqa: E402
from test_cc_server import MockApk  # noqa: E402


def _puente(**kwargs):
    """CCBridge con los parámetros de la corrección; si el
    puente es el anterior (sin ellos), se construye sin más y
    las aserciones de expulsión son las que fallan."""
    try:
        return CCBridge("127.0.0.1", 0, action_delay_ms=0,
                        **kwargs)
    except TypeError:
        return CCBridge("127.0.0.1", 0, action_delay_ms=0)


def _espera_condicion(cond, timeout=8.0, paso=0.1):
    limite = time.time() + timeout
    while time.time() < limite:
        if cond():
            return True
        time.sleep(paso)
    return cond()


class TestSocketMuerto(unittest.TestCase):
    """Umbral de silencio 1.5 s, barredor cada 0.2 s: la
    expulsión debe llegar en ~2 s, muy por debajo del poll."""

    def setUp(self):
        self.bridge = _puente(ping_timeout_s=1.5,
                              sweep_interval_s=0.2)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def test_conexion_muda_es_expulsada_y_registrada(self):
        caidas = []
        self.bridge.on_device_disconnect = caidas.append
        apk = MockApk(self.port)
        try:
            apk.login("mudo1")
            apk.ping()
            self.assertTrue(self.bridge.is_connected("mudo1"))
            # Gracia tras el login/ping: con 0.7 s de silencio
            # (< límite 1.5 s) la conexión sigue viva.
            time.sleep(0.7)
            self.assertTrue(self.bridge.is_connected("mudo1"))
            # Silencio total (socket abierto, ni un ping):
            # el barredor la expulsa y lo deja en el log.
            salida = io.StringIO()
            with contextlib.redirect_stdout(salida):
                expulsada = _espera_condicion(
                    lambda: not self.bridge.is_connected("mudo1"),
                    timeout=8.0)
            self.assertTrue(
                expulsada,
                "la conexión muda nunca fue expulsada")
            self.assertNotIn("mudo1",
                             self.bridge.connected_devices())
            stats = self.bridge.stats()
            self.assertEqual(stats["dispositivos_conectados"], 0)
            self.assertFalse(
                stats["dispositivos"]["mudo1"]["connected"])
            # Sin conexión viva, el consejo no se «envía».
            self.assertFalse(
                self.bridge.send_action("mudo1", "CHECK", 0.0))
            # La caída avisó (libera la letra en feed_server)
            # y quedó registrada con el dispositivo.
            self.assertIn("mudo1", caidas)
            self.assertIn("mudo1", salida.getvalue())
        finally:
            apk.close()

    def test_reconexion_tras_expulsion_no_hereda_el_silencio(self):
        """El last_ping persistente del registro NO debe
        expulsar la conexión nueva del mismo dispositivo:
        la edad se mide desde la señal más reciente, y el
        login de la conexión nueva es una señal."""
        apk = MockApk(self.port)
        try:
            apk.login("vuelve1")
            apk.ping()
            self.assertTrue(_espera_condicion(
                lambda: not self.bridge.is_connected("vuelve1"),
                timeout=8.0))
        finally:
            apk.close()
        apk2 = MockApk(self.port)
        try:
            apk2.login("vuelve1")
            # Varias pasadas del barredor con el last_ping
            # heredado ya viejo: la conexión nueva sigue viva.
            time.sleep(1.0)
            self.assertTrue(self.bridge.is_connected("vuelve1"))
            apk2.ping()
            self.assertTrue(self.bridge.is_connected("vuelve1"))
        finally:
            apk2.close()

    def test_conexion_sana_con_pings_jamas_expulsada(self):
        apk = MockApk(self.port)
        try:
            apk.login("sano1")
            # Cadencia de la APK (3 s en producción; aquí
            # 0.3 s contra un límite de 1.5 s) durante más
            # de 3 límites completos: nunca se expulsa.
            fin = time.time() + 4.5
            while time.time() < fin:
                apk.ping()
                self.assertTrue(
                    self.bridge.is_connected("sano1"))
                time.sleep(0.3)
            stats = self.bridge.stats()
            self.assertEqual(stats["dispositivos_conectados"], 1)
            self.assertTrue(
                stats["dispositivos"]["sano1"]["connected"])
        finally:
            apk.close()

    def test_socket_del_puente_con_keepalive_y_rcvtimeo(self):
        """El socket aceptado trae SO_KEEPALIVE activo (con
        su idle declarado) y SO_RCVTIMEO de respaldo: sin la
        corrección, keepalive es 0 y RCVTIMEO es 0."""
        apk = MockApk(self.port)
        try:
            apk.login("ka1")
            conn = self.bridge._clients["ka1"]["conn"]
            keepalive = conn.getsockopt(socket.SOL_SOCKET,
                                        socket.SO_KEEPALIVE)
            self.assertEqual(keepalive, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                idle = conn.getsockopt(socket.IPPROTO_TCP,
                                       socket.TCP_KEEPIDLE)
                self.assertEqual(
                    idle, getattr(cc_server,
                                  "KEEPALIVE_IDLE_S", 15))
            rcvtimeo = conn.getsockopt(socket.SOL_SOCKET,
                                       socket.SO_RCVTIMEO, 8)
            secs = int.from_bytes(rcvtimeo[:4], "little",
                                  signed=True)
            self.assertGreater(secs, 0)
        finally:
            apk.close()


if __name__ == "__main__":
    unittest.main()
