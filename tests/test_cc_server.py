"""Pruebas del puente CC (app_local/cc_server.py).

Un cliente simulado hace el papel de la APK: conecta, manda
CSLogin, pings y recibe SCAction. Solo stdlib; sin APK, sin
servidor en vivo, sin red externa (todo en 127.0.0.1).
"""

import json
import random
import socket
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent
                       / "app_local"))

from cc_server import (  # noqa: E402
    ACTION,
    ACTION_DELAY_MAX_MS,
    ACTION_DELAY_MIN_MS,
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
    decision_delay_ms,
    device_key,
    encode_cslogin,
    encode_scsettings,
    frame_package,
    parse_scaction,
    parse_settings_json,
    read_package,
    screen_amount,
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

    def login(self, device_id="jugador1", password="cc", serial=""):
        self.send(CS_LOGIN, encode_cslogin(device_id=device_id,
                                           password=password,
                                           serial=serial))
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
            # Corrección de Hugo 2026-12-04: ALL trae SOLO los
            # tres modos (manual/semiautomático/automático). Los
            # tipos de juego NO se muestran en el overlay: la
            # variante la trae el tráfico de la mesa, no la elige
            # el usuario. selectedGameType se sigue mandando aparte
            # para que la APK sepa la variante.
            self.assertEqual(options["ALL"],
                             ["manual", "semiautomatic", "automatic"])
            for name in ("plo5", "plo6", "nlh", "holdem"):
                self.assertNotIn(name, options["ALL"])
            self.assertEqual(options["selectedGameType"], "plo5")
            # Regresión 2026-12-04 (foto jugador3: solo PLO5/PLO6):
            # cada nombre de ALL debe resolver en la APK
            # (Overlay.getResIdByString, Overlay.java: «holdem» no
            # tiene caso -> -1 -> NPE en enableModes y los modos
            # manual/semi/auto nunca aparecen). Si se agrega un
            # nombre nuevo, primero debe existir en ese switch.
            resolubles_apk = {
                "manual", "all", "mix", "mtt", "nlh", "nlp", "nlr",
                "ofc", "plo", "spn", "nlhs", "plo5", "plo6", "pusoy",
                "semiautomatic", "automatic"}
            for name in options["ALL"]:
                self.assertIn(str(name).lower(), resolubles_apk,
                              "ALL trae %r, sin caso en "
                              "Overlay.getResIdByString" % (name,))
            self.assertEqual(options["selectedMode"],
                             "semiautomatic")
        finally:
            apk.close()

    def test_send_settings_sin_conexion_devuelve_false(self):
        self.assertFalse(self.bridge.send_settings("nadie"))

    def test_cs_settings_guarda_el_modo_y_devuelve_eco(self):
        # El usuario toca un modo en el overlay: el APK manda
        # CSSettings; el puente lo guarda y le devuelve un
        # SCSettings con esa selección. El MODO sí se ecoa; el
        # tipo de juego NO (corrección de Hugo 2026-12-04: la
        # variante la trae el tráfico de la mesa, no se elige en
        # el overlay): selectedGameType se queda en «plo5».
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
            self.assertEqual(options["selectedGameType"], "plo5")
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador1"]["working_mode"],
                             "manual")
            self.assertEqual(devices["jugador1"]["game_type"],
                             "plo6")
        finally:
            apk.close()

    def test_cs_settings_con_nlh_no_cambia_el_tipo_de_juego(self):
        # Corrección de Hugo 2026-12-04: el tipo de juego NO se
        # elige en el overlay (la variante la trae el tráfico de
        # la mesa), así que un game_type que mande el APK ya no se
        # refleja como selectedGameType en el eco: se queda en el
        # valor por defecto («plo5»). El MODO sí se refleja. El
        # game_type que mandó el APK se sigue guardando por
        # dispositivo (referencia), pero no se ecoa como selección.
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            apk.send(CS_SETTINGS, encode_scsettings(json.dumps({
                "code": "SETTINGS",
                "settings": {"game_type": "nlh",
                             "working_mode": "manual"}})))
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_SETTINGS)
            echo = parse_settings_json(data)
            options = echo["gameTypes"]["options"]
            self.assertEqual(options["selectedGameType"], "plo5")
            self.assertEqual(options["selectedMode"], "manual")
            devices = self.bridge.connected_devices()
            self.assertEqual(devices["jugador1"]["working_mode"],
                             "manual")
            self.assertEqual(devices["jugador1"]["game_type"],
                             "nlh")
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


class TestDemoraPorDecision(unittest.TestCase):
    """La pausa antes de ejecutar es aleatoria POR DECISIÓN
    (ya no 800 ms fijos): un solo rango, 2000-6000 ms, para
    TODAS las decisiones (sin distinción por acción). El
    override explícito se respeta exacto."""

    def setUp(self):
        # Sin action_delay_ms: el puente usa la pausa
        # aleatoria por decisión.
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def _delay_enviado(self, action, amount=0.0, **kwargs):
        """Manda una decisión a la APK simulada y devuelve
        el ``delay`` del SCAction recibido."""
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            sent = self.bridge.send_decision(
                "jugador1", {"action": action, "amount": amount},
                **kwargs)
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            return parse_scaction(data)["delay"]
        finally:
            apk.close()

    def test_delay_dos_a_cinco_segundos_y_no_800(self):
        for action in ("CALL", "CHECK", "RAISE", "BET", "FOLD"):
            for _ in range(5):
                delay = self._delay_enviado(action, 20.0)
                self.assertGreaterEqual(
                    delay, ACTION_DELAY_MIN_MS)
                self.assertLessEqual(
                    delay, ACTION_DELAY_MAX_MS)
                self.assertNotEqual(delay, 800)

    def test_fold_en_el_mismo_rango_que_las_demas(self):
        # Sin distinción por acción: FOLD cae en el mismo
        # retardo 2-5 s que CALL, CHECK, RAISE y BET.
        for _ in range(10):
            delay = self._delay_enviado("FOLD", 0.0)
            self.assertGreaterEqual(
                delay, ACTION_DELAY_MIN_MS)
            self.assertLessEqual(
                delay, ACTION_DELAY_MAX_MS)

    def test_tope_nunca_por_encima(self):
        rng = random.Random(20261203)
        for action in ("CALL", "FOLD", "CHECK", "RAISE"):
            for _ in range(500):
                self.assertLessEqual(
                    decision_delay_ms(action, rng),
                    ACTION_DELAY_MAX_MS)
        # Y por el puente de verdad, varias decisiones:
        for _ in range(20):
            delay = self._delay_enviado("FOLD", 0.0)
            self.assertLessEqual(delay, ACTION_DELAY_MAX_MS)

    def test_delay_por_defecto_dos_a_cinco_segundos(self):
        # RETARDO 2-5 s (Hugo 2026-12-07): la acción espera
        # 2-5 s; el consejo llega rápido, solo el clic tarda.
        delays = [self._delay_enviado("CALL", 20.0)
                  for _ in range(10)]
        self.assertTrue(all(
            ACTION_DELAY_MIN_MS <= d <= ACTION_DELAY_MAX_MS
            for d in delays))
        self.assertEqual(ACTION_DELAY_MIN_MS, 2000)
        self.assertEqual(ACTION_DELAY_MAX_MS, 5000)

    def test_delay_desde_turno_dos_a_cinco_segundos(self):
        # RETARDO 2-5 s desde que empezó el turno (Hugo
        # 2026-12-07): el objetivo es 2-5 s desde el inicio
        # del turno, menos lo ya transcurrido; si ya pasaron
        # más de 5 s, el clic es inmediato (0 ms).
        import time as _time
        from cc_server import delay_desde_turno
        rng = random.Random(20261207)
        inicio = _time.monotonic() - 0.5
        for _ in range(20):
            d = delay_desde_turno(inicio, rng=rng)
            self.assertGreaterEqual(d, 0)
            self.assertLessEqual(d, ACTION_DELAY_MAX_MS)
        inicio_viejo = _time.monotonic() - 10.0
        self.assertEqual(
            delay_desde_turno(inicio_viejo, rng=rng), 0)
        d_sin_sello = delay_desde_turno(None, rng=rng)
        self.assertGreaterEqual(
            d_sin_sello, ACTION_DELAY_MIN_MS)
        self.assertLessEqual(
            d_sin_sello, ACTION_DELAY_MAX_MS)

    def test_override_explicito_se_respeta_exacto(self):
        self.assertEqual(
            self._delay_enviado("CALL", 20.0, delay_ms=123), 123)
        self.assertEqual(
            self._delay_enviado("FOLD", 0.0, delay_ms=0), 0)
        self.assertEqual(
            self._delay_enviado("RAISE", 40.0, delay_ms=8000),
            8000)
        # send_action también: su delay explícito no se toca.
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            sent = self.bridge.send_action(
                "jugador1", "CALL", 20.0, delay_ms=456)
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            self.assertEqual(parse_scaction(data)["delay"], 456)
        finally:
            apk.close()

    def test_retardo_fijo_del_constructor_sigue(self):
        bridge = CCBridge("127.0.0.1", 0, fuel_coins=1_000_000,
                          action_delay_ms=800)
        bridge.start()
        try:
            port = bridge._server.server_address[1]
            apk = MockApk(port)
            try:
                apk.login("jugador1")
                sent = bridge.send_decision(
                    "jugador1", {"action": "CALL", "amount": 20.0})
                self.assertTrue(sent)
                pkg_type, data = apk.recv()
                self.assertEqual(pkg_type, SC_ACTION)
                self.assertEqual(parse_scaction(data)["delay"], 800)
            finally:
                apk.close()
        finally:
            bridge.stop()

    def test_decision_delay_ms_sembrado_en_rangos(self):
        rng = random.Random(7)
        for _ in range(200):
            delay = decision_delay_ms("CALL", rng)
            self.assertGreaterEqual(
                delay, ACTION_DELAY_MIN_MS)
            self.assertLessEqual(
                delay, ACTION_DELAY_MAX_MS)
        for _ in range(200):
            delay = decision_delay_ms("FOLD", rng)
            self.assertGreaterEqual(
                delay, ACTION_DELAY_MIN_MS)
            self.assertLessEqual(
                delay, ACTION_DELAY_MAX_MS)
        # Minúsculas y acción desconocida caen en el mismo rango.
        self.assertGreaterEqual(
            decision_delay_ms("call", random.Random(1)),
            ACTION_DELAY_MIN_MS)


class TestNumerosEnPantalla(unittest.TestCase):
    """El ``message`` del SCAction va en la unidad de la pantalla
    y el ``amount`` sigue en fichas del tráfico.

    Hugo ve en la pantalla otra escala que las fichas del tráfico
    (CALL 8 fichas -> 0.28 en pantalla, factor 0.035): el overlay
    debe mostrar los números de la pantalla, pero la APK sigue
    poniendo la cantidad correcta en fichas. Sin factor, el
    mensaje cae a las fichas del tráfico y el envío no se rompe.
    La demora no se toca: el override explícito sigue exacto."""

    def setUp(self):
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def _accion_enviada(self, decision, **kwargs):
        """Manda una decisión a la APK simulada y devuelve el
        SCAction recibido, ya decodificado."""
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            sent = self.bridge.send_decision(
                "jugador1", decision, **kwargs)
            self.assertTrue(sent)
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            return parse_scaction(data)
        finally:
            apk.close()

    def test_call_8_con_factor_0035_muestra_028_y_ejecuta_8(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 8.0, "display_factor": 0.035})
        self.assertEqual(action["message"], "CALL 0.28")
        self.assertAlmostEqual(action["amount"], 8.0, places=5)

    def test_call_6_con_factor_0035_muestra_021(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 6.0, "display_factor": 0.035})
        self.assertEqual(action["message"], "CALL 0.21")
        self.assertAlmostEqual(action["amount"], 6.0, places=5)

    def test_factor_doble_003(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 10.0, "display_factor": 0.03})
        self.assertEqual(action["message"], "CALL 0.3")
        self.assertAlmostEqual(action["amount"], 10.0, places=5)

    def test_sin_factor_el_mensaje_cae_a_las_fichas(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 8.0})
        self.assertEqual(action["message"], "CALL 8")
        self.assertAlmostEqual(action["amount"], 8.0, places=5)

    def test_factor_invalido_cae_a_las_fichas(self):
        for factor in (0, -0.035, "texto", None):
            decision = {"action": "CALL", "amount": 8.0}
            if factor is not None:
                decision["display_factor"] = factor
            action = self._accion_enviada(decision)
            self.assertEqual(action["message"], "CALL 8")
            self.assertAlmostEqual(action["amount"], 8.0, places=5)

    def test_redondeo_a_2_decimales(self):
        # 8 * 0.035 es 0.28000000000000002 en float: el mensaje
        # no debe llevar esa cola.
        self.assertEqual(
            screen_amount(8.0, {"display_factor": 0.035}), 0.28)
        # 3 * 0.035 es 0.105 exacto en decimal: con redondeo
        # HALF_EVEN (el que acierta la pantalla en vivo:
        # 15 * 0.035 = 0.525 -> 0.52, no 0.53) es 0.10, no 0.11.
        # El 0.11 viejo era un artefacto del float (3 * 0.035 es
        # 0.10500000000000001 en binario, por encima del medio).
        self.assertEqual(
            screen_amount(3.0, {"display_factor": 0.035}), 0.10)
        action = self._accion_enviada(
            {"action": "CALL", "amount": 3.0, "display_factor": 0.035})
        self.assertEqual(action["message"], "CALL 0.1")

    def test_display_amount_explicito(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 8.0, "display_amount": 0.5})
        self.assertEqual(action["message"], "CALL 0.5")
        self.assertAlmostEqual(action["amount"], 8.0, places=5)

    def test_sin_monto_solo_la_accion(self):
        action = self._accion_enviada(
            {"action": "CHECK", "amount": 0.0, "display_factor": 0.035})
        self.assertEqual(action["message"], "CHECK")
        self.assertAlmostEqual(action["amount"], 0.0, places=5)

    def test_override_de_demora_sigue_con_factor(self):
        action = self._accion_enviada(
            {"action": "CALL", "amount": 8.0, "display_factor": 0.035},
            delay_ms=123)
        self.assertEqual(action["delay"], 123)
        self.assertEqual(action["message"], "CALL 0.28")
        self.assertAlmostEqual(action["amount"], 8.0, places=5)


class TestCCBridgeMultisesion(unittest.TestCase):
    """Multi-sesión: dos emuladores del mismo usuario del panel
    (AndroidID distinto) coexisten; cada SCAction va solo a su
    dispositivo. La clave es ``usuario-AndroidID`` (campo 7 del
    CSLogin, que la APK ya manda); sin serial, la clave es el
    usuario (un solo dispositivo, como antes)."""

    def setUp(self):
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def _dos_emuladores(self):
        a = MockApk(self.port)
        b = MockApk(self.port)
        a.login("jugador1", serial="43827d55533492b0")
        b.login("jugador1", serial="258634aeb3e3871d")
        return a, b

    def test_clave_de_dispositivo(self):
        self.assertEqual(device_key("jugador1", "43827d55533492b0"),
                         "jugador1-43827d55533492b0")
        self.assertEqual(device_key("jugador1", ""), "jugador1")
        self.assertEqual(device_key("jugador1"), "jugador1")
        self.assertNotIn(":", device_key("jugador1", "abc"))

    def test_dos_emuladores_mismo_usuario_coexisten(self):
        a, b = self._dos_emuladores()
        try:
            devices = self.bridge.connected_devices()
            self.assertIn("jugador1-43827d55533492b0", devices)
            self.assertIn("jugador1-258634aeb3e3871d", devices)
            self.assertEqual(
                devices["jugador1-43827d55533492b0"]["usuario"],
                "jugador1")
            self.assertEqual(
                devices["jugador1-258634aeb3e3871d"]["serial"],
                "258634aeb3e3871d")
            self.assertEqual(
                self.bridge.stats()["dispositivos_conectados"], 2)
            # La segunda conexión NO reemplaza a la primera: el
            # usuario dueño se resuelve igual para las dos.
            self.assertEqual(
                self.bridge.usuario_de_dispositivo(
                    "jugador1-43827d55533492b0"), "jugador1")
            self.assertEqual(
                self.bridge.usuario_de_dispositivo(
                    "jugador1-258634aeb3e3871d"), "jugador1")
        finally:
            a.close()
            b.close()

    def test_consejo_llega_solo_a_su_dispositivo(self):
        a, b = self._dos_emuladores()
        try:
            sent = self.bridge.send_decision(
                "jugador1-43827d55533492b0",
                {"action": "CALL", "amount": 20.0})
            self.assertTrue(sent)
            pkg_type, data = a.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            action = parse_scaction(data)
            self.assertEqual(action["type"], ACTION["CALL"])
            # El campo deviceId del SCAction sigue siendo el
            # usuario del panel, no la clave de dispositivo.
            self.assertEqual(action["device_id"], "jugador1")
            # El otro emulador no recibe nada.
            b.sock.settimeout(0.3)
            with self.assertRaises(socket.timeout):
                b.recv()
            # Y al revés: el consejo para B no llega a A.
            sent = self.bridge.send_decision(
                "jugador1-258634aeb3e3871d",
                {"action": "FOLD", "amount": 0.0})
            self.assertTrue(sent)
            pkg_type, data = b.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            self.assertEqual(parse_scaction(data)["type"],
                             ACTION["FOLD"])
            a.sock.settimeout(0.3)
            with self.assertRaises(socket.timeout):
                a.recv()
        finally:
            a.close()
            b.close()

    def test_reconexion_reemplaza_solo_su_dispositivo(self):
        a, b = self._dos_emuladores()
        try:
            a2 = MockApk(self.port)
            try:
                # El emulador A se reconecta (mismo serial): su
                # conexión vieja se cierra, la de B sigue viva.
                a2.login("jugador1", serial="43827d55533492b0")
                devices = self.bridge.connected_devices()
                self.assertEqual(
                    sorted(devices),
                    ["jugador1-258634aeb3e3871d",
                     "jugador1-43827d55533492b0"])
                self.assertEqual(
                    devices["jugador1-43827d55533492b0"]["logins"], 2)
                self.assertTrue(self.bridge.send_decision(
                    "jugador1-258634aeb3e3871d",
                    {"action": "CHECK", "amount": 0.0}))
                pkg_type, _data = b.recv()
                self.assertEqual(pkg_type, SC_ACTION)
            finally:
                a2.close()
        finally:
            a.close()
            b.close()

    def test_sin_serial_la_clave_es_el_usuario(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            devices = self.bridge.connected_devices()
            self.assertIn("jugador1", devices)
            self.assertEqual(devices["jugador1"]["serial"], "")
            self.assertTrue(self.bridge.send_decision(
                "jugador1", {"action": "CHECK", "amount": 0.0}))
            pkg_type, _data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
        finally:
            apk.close()

    def test_desconexion_avisa_con_la_clave(self):
        avisos = []
        self.bridge.on_device_disconnect = avisos.append
        apk = MockApk(self.port)
        apk.login("jugador1", serial="43827d55533492b0")
        apk.close()
        deadline = time.time() + 5
        while time.time() < deadline:
            if avisos:
                break
            time.sleep(0.05)
        self.assertEqual(avisos, ["jugador1-43827d55533492b0"])
        self.assertNotIn("jugador1-43827d55533492b0",
                         self.bridge.connected_devices())


if __name__ == "__main__":
    unittest.main()
