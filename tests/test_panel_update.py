"""Pruebas del anuncio de actualización de la app.

El superadministrador pone en el panel la versión más reciente
y su enlace de descarga; el login del jugador los anuncia y la
app muestra el botón de actualizar cuando la anunciada es mayor
que la instalada. Sin anuncio, el login no trae esos campos.

Se prueba el almacén (PanelStore) y, con el servidor HTTP real
en 127.0.0.1, las rutas del panel y el login del jugador.
Solo stdlib; sin red externa.
"""

import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from panel_core import PanelError, PanelStore, hash_password  # noqa: E402


def _nueva_tienda(tmpdir):
    tienda = PanelStore(str(Path(tmpdir) / "panel.sqlite"))
    tienda.seed_admin_account(
        "admin", hash_password("secreto-admin"))
    tienda.create_user("jugador1", "clave1")
    return tienda


class TestAnuncioAlmacen(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tienda = _nueva_tienda(self._tmp.name)

    def tearDown(self):
        self.tienda.close()
        self._tmp.cleanup()

    def test_sin_anuncio_devuelve_vacio(self):
        self.assertEqual(self.tienda.get_update_info(), {
            "update_version": "", "update_url": ""})

    def test_guardar_y_leer(self):
        guardado = self.tienda.set_update_info(
            "2.0.3",
            "https://github.com/OguhOrtsac/Sensor_poker/releases"
            "/download/v2.0.3/PokerX_v1.0.0033_mod.apk")
        self.assertEqual(guardado["update_version"], "2.0.3")
        self.assertEqual(self.tienda.get_update_info(), guardado)

    def test_enlace_sin_https_se_rechaza(self):
        with self.assertRaises(PanelError):
            self.tienda.set_update_info(
                "2.0.3",
                "http://ejemplo.com/app.apk")
        with self.assertRaises(PanelError):
            self.tienda.set_update_info("2.0.3", "")

    def test_version_vacia_con_enlace_se_rechaza(self):
        with self.assertRaises(PanelError):
            self.tienda.set_update_info(
                "", "https://github.com/x.apk")

    def test_vaciar_los_dos_quita_el_anuncio(self):
        self.tienda.set_update_info(
            "2.0.3", "https://github.com/x.apk")
        self.assertEqual(self.tienda.set_update_info("", ""), {
            "update_version": "", "update_url": ""})
        self.assertEqual(self.tienda.get_update_info(), {
            "update_version": "", "update_url": ""})

    def test_login_sin_anuncio_no_trae_los_campos(self):
        resultado = self.tienda.player_login("jugador1", "clave1")
        self.assertNotIn("update_version", resultado)
        self.assertNotIn("update_url", resultado)

    def test_login_con_anuncio_si_los_trae(self):
        self.tienda.set_update_info(
            "2.0.3", "https://github.com/x.apk")
        resultado = self.tienda.player_login("jugador1", "clave1")
        self.assertEqual(resultado["update_version"], "2.0.3")
        self.assertEqual(resultado["update_url"],
                         "https://github.com/x.apk")


class _ServidorSilencioso(feed_server.Handler):
    def log_message(self, *args):  # noqa: D102 - sin ruido
        pass


class TestAnuncioRutas(unittest.TestCase):
    """El servidor HTTP real: login del jugador y rutas admin."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tienda = _nueva_tienda(cls._tmp.name)
        cls._old_panel = feed_server._PANEL
        cls._old_cfg = feed_server._PANEL_CFG
        feed_server._PANEL = cls.tienda
        feed_server._PANEL_CFG = {
            "admin_usuario": "admin",
            "admin_password_hash": hash_password("secreto-admin"),
        }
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
        feed_server._PANEL = cls._old_panel
        feed_server._PANEL_CFG = cls._old_cfg
        cls.tienda.close()
        cls._tmp.cleanup()

    def _peticion(self, metodo, ruta, cuerpo=None, cookie=None):
        conexion = http.client.HTTPConnection(
            "127.0.0.1", self.puerto, timeout=10)
        cabeceras = {"Content-Type": "application/json"}
        if cookie:
            cabeceras["Cookie"] = cookie
        conexion.request(
            metodo, ruta,
            body=json.dumps(cuerpo) if cuerpo is not None else None,
            headers=cabeceras)
        respuesta = conexion.getresponse()
        datos = respuesta.read()
        conexion.close()
        return respuesta.status, respuesta.getheader("Set-Cookie"), \
            json.loads(datos or b"{}")

    def _cookie_admin(self):
        estado, cookie, _ = self._peticion("POST",
                                           "/panel/api/admin/login",
                                           {"usuario": "admin",
                                            "password": "secreto-admin"})
        self.assertEqual(estado, 200)
        self.assertIsNotNone(cookie)
        return cookie.split(";")[0]

    def test_login_del_jugador_anuncia_la_version(self):
        self.tienda.set_update_info(
            "2.0.3", "https://github.com/x.apk")
        estado, _, cuerpo = self._peticion(
            "POST", "/panel/api/login",
            {"usuario": "jugador1", "password": "clave1"})
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo["update_version"], "2.0.3")
        self.assertEqual(cuerpo["update_url"],
                         "https://github.com/x.apk")

    def test_ruta_admin_sin_sesion_es_401(self):
        estado, _, _ = self._peticion(
            "GET", "/panel/api/admin/actualizacion")
        self.assertEqual(estado, 401)

    def test_admin_lee_y_guarda_el_anuncio(self):
        cookie = self._cookie_admin()
        estado, _, cuerpo = self._peticion(
            "POST", "/panel/api/admin/actualizacion",
            {"update_version": "2.0.3",
             "update_url": "https://github.com/x.apk"},
            cookie=cookie)
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo["update_version"], "2.0.3")
        estado, _, cuerpo = self._peticion(
            "GET", "/panel/api/admin/actualizacion", cookie=cookie)
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo["update_version"], "2.0.3")
        self.assertEqual(cuerpo["update_url"],
                         "https://github.com/x.apk")
        estado, _, cuerpo = self._peticion(
            "POST", "/panel/api/admin/actualizacion",
            {"update_version": "2.0.4",
             "update_url": "https://github.com/y.apk"},
            cookie=cookie)
        self.assertEqual(estado, 200)
        self.assertEqual(cuerpo["update_version"], "2.0.4")
        estado, _, cuerpo = self._peticion(
            "GET", "/panel/api/admin/actualizacion", cookie=cookie)
        self.assertEqual(cuerpo["update_version"], "2.0.4")
        self.assertEqual(cuerpo["update_url"],
                         "https://github.com/y.apk")

    def test_admin_no_puede_guardar_enlace_sin_https(self):
        cookie = self._cookie_admin()
        estado, _, cuerpo = self._peticion(
            "POST", "/panel/api/admin/actualizacion",
            {"update_version": "2.0.4",
             "update_url": "http://github.com/y.apk"},
            cookie=cookie)
        self.assertEqual(estado, 400)
        self.assertIn("error", cuerpo)


if __name__ == "__main__":
    unittest.main()
