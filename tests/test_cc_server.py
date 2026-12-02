"""Pruebas del puente CC (app_local/cc_server.py).

Un cliente simulado hace el papel de la APK: conecta, manda
CSLogin, pings y recibe SCAction. Solo stdlib; sin APK, sin
servidor en vivo, sin red externa (todo en 127.0.0.1).
"""

import json
import socket
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent
                       / "app_local"))

from cc_server import (  # noqa: E402
    ACTION,
    CCBridge,
    CS_LOGIN,
    CS_PACKET,
    CS_PING,
    CS_SETTINGS,
    SC_ACTION,
    SC_FUEL_BALANCE,
    SC_LOGIN,
    SC_SETTINGS,
    _parse_protobuf,
    encode_cslogin,
    encode_scsettings,
    frame_package,
    parse_scaction,
    parse_settings_json,
    read_package,
)


class MockApk:
    """El papel de la APK: habla CC como CCServerController."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.sock.settimeout(5)
        self.seq = 0
        self.last_settings = {}

    def send(self, pkg_type, data=b""):
        self.seq += 1
        self.sock.sendall(frame_package(pkg_type, data, self.seq))

    def recv(self):
        return read_package(self.sock)

    def login(self, device_id="jugador1", password="cc"):
        self.send(CS_LOGIN, encode_cslogin(device_id=device_id,
                                           password=password))
        pkg_type, data = self.recv()
        assert pkg_type == SC_LOGIN, pkg_type
        fields = dict((f, v) for f, _w, v in _parse_protobuf(data))
        # Tras el SCLogin el puente manda los ajustes
        # (SCSettings): sin ellos el overlay deja los modos en GONE.
        pkg_type, data = self.recv()
        assert pkg_type == SC_SETTINGS, pkg_type
        self.last_settings = parse_settings_json(data)
        return fields

    def ping(self):
        self.send(CS_PING)
        pkg_type, data = self.recv()
        assert pkg_type == SC_FUEL_BALANCE, pkg_type
        fields = dict((f, v) for f, _w, v in _parse_protobuf(data))
        return fields

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def _puerto_libre():
    """Un puerto TCP libre en 127.0.0.1 (para probar el
    reinicio en el MISMO puerto)."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


class TestCCBridge(unittest.TestCase):
    def setUp(self):
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def test_handshake_sclogin(self):
        apk = MockApk(self.port)
        try:
            login = apk.login("jugador1")
            self.assertEqual(login.get(1), 1)   # loginSuccess
            self.assertEqual(login.get(5), 2)   # SEMIAUTOMATIC
            self.assertEqual(login.get(6), 0)   # wle
            devices = self.bridge.connected_devices()
            self.assertIn("jugador1", devices)
            self.assertEqual(devices["jugador1"]["logins"], 1)
        finally:
            apk.close()

    def test_ping_responde_fuel_balance(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador2")
            fuel = apk.ping()
            self.assertEqual(fuel.get(1), 1_000_000)  # coinsQty
        finally:
            apk.close()

    def test_login_envia_scsettings_con_los_modos(self):
        # Sin SCSettings el overlay deja los modos en GONE.
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            settings = apk.last_settings
            self.assertEqual(settings.get("code"), "SETTINGS")
            options = settings["gameTypes"]["options"]
            for name in ("plo5", "plo6", "manual", "semiautomatic",
                         "automatic"):
                self.assertIn(name, options["ALL"])
            self.assertEqual(options["selectedMode"],
                             "semiautomatic")
        finally:
            apk.close()

    def test_send_settings_sin_conexion_devuelve_false(self):
        self.assertFalse(self.bridge.send_settings("nadie"))

    def test_cs_settings_guarda_el_modo_y_devuelve_eco(self):
        # El usuario toca un modo en el overlay: el APK manda
        # CSSettings; el puente lo guarda y le devuelve un
        # SCSettings con esa selección.
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            apk.send(CS_SETTINGS, encode_scsettings(json.dumps({
                "code": "SETTINGS",
                "settings": {"game_type": "plo6",
                             "working_mode": "manual"}})))
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_SETTINGS)
            echo = parse_settings_json(data)
            options = echo["gameTypes"]["options"]
            self.assertEqual(options["selectedMode"], "manual")
            self.assertEqual(options["selectedGameType"], "plo6")
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador1"]["working_mode"],
                             "manual")
            self.assertEqual(devices["jugador1"]["game_type"],
                             "plo6")
        finally:
            apk.close()

    def test_reconexion_reenvia_scsettings(self):
        apk1 = MockApk(self.port)
        apk1.login("jugador1")
        apk2 = MockApk(self.port)
        try:
            apk2.login("jugador1")
            self.assertEqual(apk2.last_settings.get("code"),
                             "SETTINGS")
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador1"]["logins"], 2)
        finally:
            apk1.close()
            apk2.close()

    def test_reinicio_inmediato_reusa_el_puerto(self):
        # Regresión (2026-12-02, 4 de 6 reinicios en el
        # servidor): al reiniciar el servicio con un APK
        # conectado, el puente no levantaba el puerto 19001
        # («[Errno 98] Address already in use»). Causa: el
        # socket se enlazaba sin SO_REUSEADDR, porque
        # ``allow_reuse_address`` se asignaba DESPUÉS de
        # construir el servidor. El servidor cierra primero
        # la conexión (como al reiniciar el servicio) y el
        # socket queda en TIME_WAIT; el reinicio inmediato
        # en el mismo puerto debe levantar y seguir sirviendo.
        port = _puerto_libre()
        bridge = CCBridge("127.0.0.1", port,
                          fuel_coins=1_000_000,
                          action_delay_ms=800)
        try:
            bridge.start()
            apk = MockApk(port)
            try:
                login = apk.login("jugador1")
                self.assertEqual(login.get(1), 1)  # loginSuccess
                # SO_REUSEADDR activo en el socket que escucha:
                # sin él, el reinicio de abajo fallaba.
                self.assertTrue(
                    bridge._server.allow_reuse_address)
                self.assertEqual(
                    bridge._server.socket.getsockopt(
                        socket.SOL_SOCKET, socket.SO_REUSEADDR),
                    1)
                # El servidor cierra la conexión primero.
                conn = bridge._clients["jugador1"]["conn"]
                conn.shutdown(socket.SHUT_RDWR)
                conn.close()
                time.sleep(0.3)
            finally:
                apk.close()
            bridge.stop()
            # Reinicio inmediato, mismo puerto: antes fallaba
            # con [Errno 98] Address already in use.
            bridge.start()
            apk2 = MockApk(port)
            try:
                login2 = apk2.login("jugador1")
                self.assertEqual(login2.get(1), 1)  # loginSuccess
                self.assertEqual(login2.get(5), 2)  # SEMIAUTOMATIC
            finally:
                apk2.close()
        finally:
            bridge.stop()

    def test_send_decision_llega_como_scaction(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            sent = self.bridge.send_decision(
                "jugador1", {"action": "CALL", "amount": 20.0})
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            action = parse_scaction(data)
            self.assertEqual(action["type"], ACTION["CALL"])
            self.assertAlmostEqual(action["amount"], 20.0, places=5)
            self.assertEqual(action["delay"], 800)
            self.assertEqual(action["message"], "CALL 20")
            self.assertEqual(action["subtype"], 0)
        finally:
            apk.close()

    def test_send_decision_sin_conexion_devuelve_false(self):
        sent = self.bridge.send_decision(
            "jugador9", {"action": "FOLD", "amount": 0.0})
        self.assertFalse(sent)

    def test_send_decision_accion_invalida(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            with self.assertRaises(ValueError):
                self.bridge.send_decision(
                    "jugador1", {"action": "INVENTADA", "amount": 0})
        finally:
            apk.close()

    def test_reconexion_reemplaza_la_anterior(self):
        apk1 = MockApk(self.port)
        apk1.login("jugador1")
        apk2 = MockApk(self.port)
        try:
            apk2.login("jugador1")
            sent = self.bridge.send_decision(
                "jugador1", {"action": "CHECK", "amount": 0.0})
            self.assertTrue(sent)
            pkg_type, data = apk2.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            self.assertEqual(parse_scaction(data)["type"],
                             ACTION["CHECK"])
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador1"]["logins"], 2)
        finally:
            apk1.close()
            apk2.close()

    def test_cspacket_se_cuenta_y_no_rompe(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador3")
            apk.send(CS_PACKET, b'{"PacketId": 1}')
            time.sleep(0.2)
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador3"]["packets"], 1)
            fuel = apk.ping()  # la conexión sigue viva
            self.assertEqual(fuel.get(1), 1_000_000)
        finally:
            apk.close()

    def test_codec_distinto_de_cero_se_rechaza(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            apk.seq += 1
            apk.sock.sendall(frame_package(
                CS_PING, b"", apk.seq, zlib=1))
            with self.assertRaises((ConnectionError, OSError,
                                    ValueError)):
                apk.recv()
        finally:
            apk.close()

    def test_framing_22_bytes(self):
        raw = frame_package(SC_ACTION, b"ABC", 7)
        self.assertEqual(len(raw), 22 + 3)
        import struct
        size, pkg_type, _ts, seq, zlib = struct.unpack(
            ">qbiqb", raw[:22])
        self.assertEqual(size, 3)
        self.assertEqual(pkg_type, SC_ACTION)
        self.assertEqual(seq, 7)
        self.assertEqual(zlib, 0)
        self.assertEqual(raw[22:], b"ABC")


if __name__ == "__main__":
    unittest.main()
