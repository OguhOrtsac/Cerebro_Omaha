"""Pruebas del endpoint de logout de la APK (2.0.4).

POST /main/account/logout acepta el {"serial": <AndroidID>} que
manda la app al pulsar "Log Out" en Ajustes y responde 200, sin
sesión del panel ni llave del feed: la APK no manda token aquí.
El serial no se guarda ni se registra; el endpoint solo existe
para que el cierre de sesión funcione apuntando a nuestro
servidor, en vez de al servidor viejo de depuración
(http://5.135.36.6:8081) en HTTP plano, como hacía la 2.0.3.

Solo stdlib; servidor HTTP real en 127.0.0.1, sin red externa.
"""

import http.client
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402


class _ServidorSilencioso(feed_server.Handler):
    def log_message(self, *args):  # noqa: D102 - sin ruido
        pass


class TestMainAccountLogout(unittest.TestCase):
    """El servidor HTTP real: POST /main/account/logout."""

    @classmethod
    def setUpClass(cls):
        cls.servidor = ThreadingHTTPServer(
            ("127.0.0.1", 0), _ServidorSilencioso)
        cls.puerto = cls.servidor.server_address[1]
        cls.hilo = threading.Thread(
            target=cls.servidor.serve_forever, daemon=True)
        cls.hilo.start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()

    def _peticion(self, metodo, ruta, cuerpo=None, crudo=None):
        conexion = http.client.HTTPConnection(
            "127.0.0.1", self.puerto, timeout=10)
        cabeceras = {"Content-Type": "application/json"}
        cuerpo_envio = crudo if crudo is not None else (
            json.dumps(cuerpo) if cuerpo is not None else None)
        conexion.request(metodo, ruta, body=cuerpo_envio,
                         headers=cabeceras)
        respuesta = conexion.getresponse()
        return respuesta.status, json.loads(
            respuesta.read() or b"{}")

    def test_logout_con_serial_responde_200(self):
        estado, cuerpo = self._peticion(
            "POST", "/main/account/logout",
            {"serial": "android-id-de-prueba"})
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo, {"ok": True})

    def test_logout_sin_sesion_ni_llave_responde_200(self):
        # La APK no manda token ni llave del feed al cerrar sesión.
        estado, cuerpo = self._peticion(
            "POST", "/main/account/logout", {"serial": "abc123"})
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo, {"ok": True})

    def test_logout_con_cuerpo_vacio_responde_200(self):
        estado, cuerpo = self._peticion(
            "POST", "/main/account/logout")
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo, {"ok": True})

    def test_logout_con_json_invalido_responde_200(self):
        # El cierre de sesión nunca debe fallar por el cuerpo.
        estado, cuerpo = self._peticion(
            "POST", "/main/account/logout", crudo="{no-json")
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo, {"ok": True})

    def test_get_logout_sigue_siendo_404(self):
        estado, _ = self._peticion("GET", "/main/account/logout")
        self.assertEqual(estado, 404)


if __name__ == "__main__":
    unittest.main()
