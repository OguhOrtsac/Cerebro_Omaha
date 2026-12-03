# -*- coding: utf-8 -*-
"""Estado instantáneo del puente CC y la ingesta.

El problema que resuelve: hoy, saber si llegan los datos al cerebro
exige entrar a la consola Vultr (30-60 min). Estos contadores viven
en memoria y se exponen en dos sitios:

- ``GET /panel/api/admin/cc-estado`` (sesión de admin): por
  dispositivo/usuario, contadores de CSLogin/CSPacket/CSPing/
  SCAction, últimos vistos, y la ingesta (aplicados, descartados
  por motivo, cartas pendientes por falta del mapa).
- ``GET /salud``: los mismos totales SIN identificadores (ni
  usuarios, ni letras, ni mesas, ni cartas), para consultarlos por
  HTTPS desde fuera, sin sesión, cada pocos segundos.

Las pruebas usan el puente real (127.0.0.1, sin red externa) y el
servidor real sobre bases temporales, con un cliente CC simulado
que hace el papel de la APK. Sin cartas en ninguna respuesta de
estado: solo contadores y tiempos.
"""

import io
import json
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from cc_ingest import (  # noqa: E402
    CcTranslator,
    PppCardCodec,
    load_card_map_text,
)
from cc_server import (  # noqa: E402
    CCBridge,
    CS_LOGIN,
    CS_PACKET,
    CS_PING,
    SC_ACTION,
    SC_FUEL_BALANCE,
    SC_LOGIN,
    SC_SETTINGS,
    _parse_protobuf,
    encode_cslogin,
    encode_cspacket,
    frame_package,
    parse_cspacket,
    parse_scaction,
    read_package,
)
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore, hash_password  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import (  # noqa: E402
    TableStore,
    build_table_state,
)

# Mapa de cartas SOLO PARA LAS PRUEBAS (no es el codec real de PPP).
MAPA_PRUEBA = {"12": "As", "27": "Kd", "5": "Th", "18": "Qd",
               "33": "Jc", "41": "9s", "7": "8h", "9": "6c",
               "11": "5d", "13": "4s"}

# Valores de carta que NO deben aparecer jamás en una respuesta de
# estado (solo contadores y tiempos, nunca cartas ni datos de juego).
VALORES_CARTA = ("\"As\"", "\"Kd\"", "\"Th\"", "\"Qd\"", "\"Jc\"",
                 "\"9s\"", "\"8h\"", "\"6c\"", "\"5d\"", "\"4s\"")


def sin_cartas(cuerpo):
    """Falla si aparece un valor de carta en el JSON de estado."""
    texto = json.dumps(cuerpo, ensure_ascii=False)
    for valor in VALORES_CARTA:
        if valor in texto:
            raise AssertionError(
                f"valor de carta {valor} en la respuesta de estado")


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
        pkg_type, data = self.recv()
        assert pkg_type == SC_SETTINGS, pkg_type
        return fields

    def ping(self):
        self.send(CS_PING)
        pkg_type, data = self.recv()
        assert pkg_type == SC_FUEL_BALANCE, pkg_type
        fields = dict((f, v) for f, _w, v in _parse_protobuf(data))
        return fields

    def drenar_hasta_fuel(self):
        """Manda un ping y lee hasta su Fuel: los SCAction que el
        puente mandó antes llegan primero (el TCP es ordenado), así
        que al llegar el Fuel todo lo anterior ya se procesó."""
        scactions = []
        self.send(CS_PING)
        while True:
            pkg_type, data = self.recv()
            if pkg_type == SC_FUEL_BALANCE:
                return scactions
            if pkg_type == SC_ACTION:
                scactions.append(parse_scaction(data))

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def paquete_cspacket(registro):
    """Un registro de tráfico (dict) como CSPacket ya decodificado,
    igual que lo entregaría el puente: encode -> parse."""
    texto = json.dumps(registro, ensure_ascii=False)
    data = encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))
    return parse_cspacket(data)


def bytes_cspacket(registro):
    """Lo mismo, pero como bytes para mandar por el socket."""
    texto = json.dumps(registro, ensure_ascii=False)
    return encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))


def rec(pid, packet_id, js, *, direction="ServerToClient"):
    """Un registro de tráfico PPP con la forma de toLogString."""
    return {"Date": "2026-12-02T14:00:00", "Pid": pid, "Uuid": 1001,
            "PacketId": packet_id, "PacketDirection": direction,
            "PacketData": "cHBw", "location": "Table", "Json": js}


def mano_plo5_legal():
    """Una mano PLO5 completa con orden de turno legal para el
    cerebro: botón 3, ciega chica 1, ciega grande 2; la ciega chica
    abre cada calle postflop. Héroe en el asiento 1 (uid 1001)."""
    room = {"roomid": 101, "roomName": "Mesa CC 101", "blind": 20,
            "ante": 0, "seatNum": 6, "roomType": 1, "gameMode": 10,
            "roomMode": 3, "bombpotType": 0, "cycleBombpotHands": 10,
            "cycleBombpotSeconds": 0, "handsToBombpot": 7,
            "isInBombpot": False, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "minBombTimes": 2,
            "maxBombTimes": 5, "clubid": 7, "clubName": "Club Lab"}
    asientos = [{"seatid": 1,
                 "player": {"uid": 1001, "name": "Hero"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 2,
                 "player": {"uid": 1002, "name": "Villain1"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 3,
                 "player": {"uid": 1003, "name": "Villain2"},
                 "handChips": 6200, "destopChips": 6200,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True}]
    mesa = {"isPlaying": False, "actionIdx": 0, "dIdx": 3, "sbIdx": 1,
            "bbIdx": 2, "seat": asientos, "pool": [0], "stage": 1,
            "board": [], "tid": 101, "gameid": "game-cc-plo5-001"}
    dealer = {"dealer": 3, "smallBlind": 10, "bigBlind": 20,
              "gameid": "game-cc-plo5-001", "handsToBombpot": 7,
              "isInSquidRound": False,
              "startInfo": [{"seatid": 1, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 2, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 3, "chips": 6200,
                             "isInGame": True}]}
    handcard = {"card1": 12, "card2": 27, "card3": 5, "card4": 18,
                "card5": 33, "canViewHand": True, "isAllin": False}

    def accion(seat, action_type, chips, hand_chips=None):
        js = {"seatid": seat, "actionType": action_type, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return js

    def ronda(stage, board):
        return {"stage": stage, "board": board, "curBlind": 20,
                "secondBoard": []}

    return [
        rec("cc-001", "RoomInfo", room),
        rec("cc-002", "TableStatus", mesa),
        rec("cc-003", "DealerInfoRSP", dealer),
        rec("cc-004", "HandCardRSP", handcard),
        rec("cc-005", "RoundStartBRC", ronda(1, [])),
        rec("cc-006", "ActionBRC", accion(1, 8, 10, 4990)),
        rec("cc-007", "ActionBRC", accion(2, 9, 20, 4980)),
        rec("cc-008", "ActionBRC", accion(3, 3, 20, 6180)),
        rec("cc-009", "ActionBRC", accion(1, 3, 10, 4980)),
        rec("cc-010", "ActionBRC", accion(2, 2, 0)),
        rec("cc-011", "RoundStartBRC", ronda(2, [41, 7, 9])),
        rec("cc-012", "ActionBRC", accion(1, 2, 0)),
        rec("cc-013", "ActionBRC", accion(2, 2, 0)),
        rec("cc-014", "ActionBRC", accion(3, 7, 40, 6140)),
        rec("cc-015", "ActionBRC", accion(1, 3, 40, 4940)),
        rec("cc-016", "ActionBRC", accion(2, 1, 0)),
        rec("cc-017", "RoundStartBRC", ronda(3, [41, 7, 9, 11])),
        rec("cc-018", "ActionBRC", accion(1, 2, 0)),
        rec("cc-019", "ActionBRC", accion(3, 2, 0)),
        rec("cc-020", "RoundStartBRC", ronda(4, [41, 7, 9, 11, 13])),
        rec("cc-021", "ActionBRC", accion(1, 2, 0)),
        rec("cc-022", "ActionBRC", accion(3, 2, 0)),
        rec("cc-023", "WinnerRSP",
            {"winner": [{"seatid": 1, "uid": 1001, "chips": 140,
                         "type": 0, "poolid": 0}]}),
    ]


def _esperar_hasta(condicion, timeout_s=5.0):
    """Espera a que una condición se cumpla (hilos del puente)."""
    fin = time.time() + timeout_s
    while time.time() < fin:
        if condicion():
            return True
        time.sleep(0.05)
    return condicion()


class TestContadoresPuente(unittest.TestCase):
    """El puente cuenta por dispositivo: login, ping, paquete y
    consejo enviado, con sus últimos vistos."""

    def setUp(self):
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.port = self.bridge._server.server_address[1]

    def tearDown(self):
        self.bridge.stop()

    def test_login_ping_paquete_y_consejo_cuentan(self):
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            apk.ping()
            apk.ping()
            apk.send(CS_PACKET, bytes_cspacket(
                rec("t-1", "RoomInfo", {"roomid": 101})))
            self.assertTrue(self.bridge.send_decision(
                "jugador1", {"action": "CHECK", "amount": 0.0}))
            pkg_type, data = apk.recv()
            self.assertEqual(pkg_type, SC_ACTION)
            self.assertEqual(parse_scaction(data)["type"], 2)  # CHECK
            # El paquete se procesa en el hilo del puente: se espera
            # a verlo contado antes de afirmar (como en la prueba
            # de reconexión). Sin esto la lectura es una carrera:
            # en la caja de 1 vCPU el contador salía 0.
            self.assertTrue(_esperar_hasta(
                lambda: self.bridge.stats()["totales"]["packets"]
                == 1))
            stats = self.bridge.stats()
            self.assertTrue(stats["activo"])
            self.assertIsNotNone(stats["desde"])
            self.assertEqual(stats["dispositivos_conectados"], 1)
            self.assertEqual(stats["totales"],
                             {"logins": 1, "packets": 1, "pings": 2,
                              "scactions": 1})
            self.assertEqual(stats["packets_ultimo_minuto"], 1)
            self.assertIsNotNone(stats["ultimo_paquete"])
            dev = stats["dispositivos"]["jugador1"]
            self.assertTrue(dev["connected"])
            self.assertEqual(dev["logins"], 1)
            self.assertEqual(dev["packets"], 1)
            self.assertEqual(dev["pings"], 2)
            self.assertEqual(dev["scactions"], 1)
            self.assertIsNotNone(dev["last_login"])
            self.assertIsNotNone(dev["last_packet"])
            self.assertIsNotNone(dev["last_ping"])
            self.assertIsNotNone(dev["last_scaction"])
            self.assertIsNotNone(dev["connected_at"])
        finally:
            apk.close()

    def test_contadores_sobreviven_a_reconexion_y_desconexion(self):
        apk = MockApk(self.port)
        apk.login("jugador1")
        apk.ping()
        apk.send(CS_PACKET, bytes_cspacket(
            rec("t-1", "RoomInfo", {"roomid": 101})))
        apk.close()
        self.assertTrue(_esperar_hasta(
            lambda: self.bridge.stats()["dispositivos_conectados"]
            == 0))
        stats = self.bridge.stats()
        self.assertEqual(stats["dispositivos_conectados"], 0)
        # Desconectado, pero los contadores siguen ahí.
        dev = stats["dispositivos"]["jugador1"]
        self.assertFalse(dev["connected"])
        self.assertIsNone(dev["connected_at"])
        self.assertEqual(dev["logins"], 1)
        self.assertEqual(dev["packets"], 1)
        self.assertEqual(dev["pings"], 1)
        # Reconexión: el login sube, los contadores se arrastran.
        apk2 = MockApk(self.port)
        try:
            apk2.login("jugador1")
            apk2.send(CS_PACKET, bytes_cspacket(
                rec("t-2", "RoomInfo", {"roomid": 101})))
            # El paquete se procesa en el hilo del puente: se espera
            # a verlo contado antes de afirmar.
            self.assertTrue(_esperar_hasta(
                lambda: self.bridge.stats()["dispositivos"]
                ["jugador1"]["packets"] == 2))
            stats = self.bridge.stats()
            dev = stats["dispositivos"]["jugador1"]
            self.assertTrue(dev["connected"])
            self.assertEqual(dev["logins"], 2)
            self.assertEqual(dev["packets"], 2)
            self.assertEqual(dev["pings"], 1)
            # connected_devices() también los arrastra.
            vivos = self.bridge.connected_devices()
            self.assertEqual(vivos["jugador1"]["logins"], 2)
            self.assertEqual(vivos["jugador1"]["packets"], 2)
        finally:
            apk2.close()


class TestContadoresIngesta(unittest.TestCase):
    """El traductor cuenta paquetes, registros, aplicados y
    descartados por motivo, y las cartas pendientes por codec."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        for i in (1, 2, 3):
            self._panel.create_user(f"jugador{i}", f"secreto{i}")

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        self._old = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
                "_KEYS": {},
                "_CC": None,
                # Persistencia de mesas: el estado se guarda en
                # data/estado_mesas.json; en pruebas va al tmp de
                # cada test (si no, un test contaminaría al
                # siguiente con la mesa guardada).
                "DATA_DIR": tmp / "data",
        }.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._old_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        self._old_ingest = dict(feed_server._CC_INGEST_STATS)
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(
            {"paquetes": 0, "excepciones": 0})
        self._old_codec = feed_server._CC_CARD_CODEC
        self._old_codec_loaded = feed_server._CC_CARD_CODEC_LOADED
        feed_server._CC_CARD_CODEC = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        feed_server._CC_CARD_CODEC_LOADED = True

    def tearDown(self):
        for name, value in self._old.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._old_open_store
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(self._old_ingest)
        feed_server._CC_CARD_CODEC = self._old_codec
        feed_server._CC_CARD_CODEC_LOADED = self._old_codec_loaded
        self._panel.close()
        self._tmp.cleanup()

    def test_mano_completa_mas_descartes_cuentan_con_motivo(self):
        # Un paquete sin JSON PPP y un registro de otra sala.
        feed_server._cc_ingest_packet("jugador1", {"data": b"\x00\x01"})
        for registro in mano_plo5_legal():
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        feed_server._cc_ingest_packet(
            "jugador1", paquete_cspacket(
                rec("x-1", "PokerBrosRoomInfo", {"roomid": 9})))
        stats = feed_server._CC_TRANSLATORS["jugador1"].stats()
        self.assertEqual(stats["paquetes"], 25, stats)
        self.assertEqual(stats["registros"], 24, stats)
        self.assertEqual(stats["eventos_aplicados"], 21, stats)
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["descartados"], 2, stats)
        self.assertEqual(stats["descartados_por_motivo"],
                         {"json_invalido": 1,
                          "packetid_sin_mapeo": 1}, stats)
        self.assertIsNotNone(stats["last_applied_at"])
        self.assertIsNotNone(stats["last_rejected_at"])
        self.assertEqual(stats["cartas_pendientes_codec"], 0, stats)
        self.assertFalse(
            stats["cartas_pendientes_ahora"]["hero_cards"])
        self.assertTrue(stats["codec_configurado"])
        self.assertEqual(stats["codec_faltantes"], 0)
        self.assertEqual(feed_server._CC_INGEST_STATS,
                         {"paquetes": 25, "excepciones": 0})

    def test_sin_mapa_las_cartas_pendientes_se_cuentan(self):
        # Traductor puro (apply falso que siempre aplica): con el
        # mapa vacío, hero_cards y los 3 boards quedan pendientes
        # por codec (1 + 3) y las 6 acciones del héroe se retienen
        # y se descartan al cerrar la mano.
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply,
                                  card_codec=PppCardCodec())
        registros = mano_plo5_legal()
        for registro in registros[:4]:
            translator.feed_packet(paquete_cspacket(registro))
        # Tras el HandCardRSP, las cartas quedan pendientes AHORA.
        stats = translator.stats()
        self.assertTrue(
            stats["cartas_pendientes_ahora"]["hero_cards"], stats)
        self.assertEqual(stats["cartas_pendientes_codec"], 1, stats)
        for registro in registros[4:]:
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["paquetes"], 23, stats)
        self.assertEqual(stats["registros"], 23, stats)
        self.assertEqual(stats["eventos_aplicados"], 11, stats)
        self.assertEqual(stats["cartas_pendientes_codec"], 4, stats)
        self.assertEqual(stats["descartados"], 6, stats)
        self.assertEqual(stats["descartados_por_motivo"],
                         {"accion_heroe_retenida": 6}, stats)
        # Al cerrar la mano ya no hay nada pendiente AHORA: quedó
        # registrado en `pending` (y contado en el acumulado).
        self.assertFalse(
            stats["cartas_pendientes_ahora"]["hero_cards"])
        self.assertEqual(
            stats["cartas_pendientes_ahora"]
            ["acciones_heroe_retenidas"], 0)
        self.assertTrue(any(p["what"] == "hero_cards retenidas"
                            for p in stats["pending"]))
        self.assertFalse(stats["codec_configurado"])
        self.assertTrue(stats["codec_faltantes"] > 0)

    def test_sin_mapeo_por_packetid_agrega_distintos(self):
        """La lista de PacketIds sin mapeo: distintos con su
        conteo (en los últimos 50 descartes). Solo nombres de
        PacketId y conteos, nunca valores de carta."""
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply,
                                  card_codec=PppCardCodec())
        for i, pid in enumerate(("HeartBeatRSP", "HeartBeatRSP",
                                 "ShowMyCardBRC", "UserLoginREQ",
                                 "RoomInfoV2")):
            translator.feed_packet(paquete_cspacket(
                rec("u-%d" % i, pid, {})))
        stats = translator.stats()
        # HeartBeatRSP ya no es "sin mapeo": es latido explícito
        # (plegado de la captura 120 s), así que no entra en la lista.
        # ShowMyCardBRC tampoco: tiene motivo explícito (vivo
        # 2026-12-02/03, carta mostrada de otro asiento).
        self.assertEqual(stats["sin_mapeo_por_packetid"],
                         {"RoomInfoV2": 1, "UserLoginREQ": 1},
                         stats)
        self.assertEqual(stats["descartados_por_motivo"],
                         {"packetid_sin_mapeo": 2, "latido": 2,
                          "otro": 1}, stats)
        self.assertEqual(aplicados, [])

    def test_sin_mapeo_vacio_cuando_todo_esta_mapeado(self):
        """Sin descartes sin mapeo, la lista viene vacía (no un
        null): la tarjeta no muestra la sección."""
        for registro in mano_plo5_legal():
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        stats = feed_server._CC_TRANSLATORS["jugador1"].stats()
        self.assertEqual(stats["descartados"], 0, stats)
        self.assertEqual(stats["sin_mapeo_por_packetid"], {}, stats)

    def test_descarte_imprime_una_linea_por_motivo_en_journal(self):
        """Cada motivo de descarte imprime una sola línea en el
        journal (una vez por motivo y dispositivo): el segundo
        descarte del mismo motivo no vuelve a imprimir."""
        import contextlib
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply,
                                  card_codec=PppCardCodec())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            translator.feed_packet(paquete_cspacket(
                rec("j-1", "HeartBeatRSP", {})))
            translator.feed_packet(paquete_cspacket(
                rec("j-2", "HeartBeatRSP", {})))
            translator.feed_packet(paquete_cspacket(
                rec("j-3", "ShowMyCardBRC", {})))
            translator.feed_packet(paquete_cspacket(
                rec("j-4", "ActionNotifyBRC", {"seatid": 1},
                    direction="ClientToServer")))
        salida = buf.getvalue()
        # Latido, otro (ShowMyCardBRC, motivo explícito) y eco son
        # motivos distintos: cada uno imprime una sola línea aunque
        # se repita el descarte. (La línea de latido trae la palabra
        # dos veces — motivo y motivo en el texto — así que se cuenta
        # "descarte latido".)
        self.assertEqual(salida.count("descarte latido"), 1, salida)
        self.assertEqual(salida.count("descarte otro"), 1, salida)
        self.assertEqual(salida.count("packetid_sin_mapeo"), 0, salida)
        self.assertEqual(salida.count("eco_cliente_servidor"), 1, salida)
        self.assertIn("HeartBeatRSP", salida)


class TestEndpointCcEstado(unittest.TestCase):
    """GET /panel/api/admin/cc-estado y GET /salud, por el camino
    real: la APK simulada manda la mano por el socket CC."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        for i in (1, 2, 3):
            self._panel.create_user(f"jugador{i}", f"secreto{i}")

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        # Puente REAL: la APK simulada conecta de verdad y sus
        # CSPackets entran por el callback de ingesta.
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.bridge.on_cspacket = feed_server._cc_ingest_packet
        self.port = self.bridge._server.server_address[1]
        self._old = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
                "_KEYS": {},
                "_CC": self.bridge,
                "_PANEL_CFG": {
                    "admin_usuario": "admin",
                    "admin_password_hash": hash_password(
                        "secreto-admin"),
                },
                # Persistencia de mesas: el estado se guarda en
                # data/estado_mesas.json; en pruebas va al tmp de
                # cada test (si no, un test contaminaría al
                # siguiente con la mesa guardada).
                "DATA_DIR": tmp / "data",
        }.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._old_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        self._old_ingest = dict(feed_server._CC_INGEST_STATS)
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(
            {"paquetes": 0, "excepciones": 0})
        self._old_codec = feed_server._CC_CARD_CODEC
        self._old_codec_loaded = feed_server._CC_CARD_CODEC_LOADED
        feed_server._CC_CARD_CODEC = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        feed_server._CC_CARD_CODEC_LOADED = True
        self._cookie_admin = self._panel.admin_login(
            feed_server._PANEL_CFG, "admin", "secreto-admin")

    def tearDown(self):
        self.bridge.stop()
        for name, value in self._old.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._old_open_store
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(self._old_ingest)
        feed_server._CC_CARD_CODEC = self._old_codec
        feed_server._CC_CARD_CODEC_LOADED = self._old_codec_loaded
        self._panel.close()
        self._tmp.cleanup()

    # -- el manejador, sin red ------------------------------------

    def _call_get_admin(self, ruta):
        ruta_base = ruta.split("?", 1)[0]
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {"Cookie":
                           f"panel_admin={self._cookie_admin}"}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_get(ruta_base)
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _call_get_sin_sesion(self, ruta):
        ruta_base = ruta.split("?", 1)[0]
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {}
        handler.path = ruta
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler._panel_get(ruta_base)
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _call_salud(self):
        handler = feed_server.Handler.__new__(feed_server.Handler)
        handler.headers = {}
        handler.path = "/salud"
        sent = []
        handler._send_json = lambda status, payload: sent.append(
            (status, payload))
        handler.do_GET()
        self.assertEqual(len(sent), 1,
                         f"el manejador debe responder una vez: "
                         f"{sent!r}")
        return sent[0]

    def _jugar_mano_por_cc(self):
        """La APK simulada manda la mano PLO5 completa por el
        socket CC (23 CSPackets) más un registro de otra sala.
        Devuelve los SCAction que el puente le mandó."""
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            for registro in mano_plo5_legal():
                apk.send(CS_PACKET, bytes_cspacket(registro))
            apk.send(CS_PACKET, bytes_cspacket(
                rec("x-1", "PokerBrosRoomInfo", {"roomid": 9})))
            scactions = apk.drenar_hasta_fuel()
            return scactions
        finally:
            apk.close()
            # La desconexión la registra el hilo del puente: se
            # espera a verla antes de leer el estado, o el test
            # vería el dispositivo aún conectado.
            _esperar_hasta(
                lambda: self.bridge.stats()[
                    "dispositivos_conectados"] == 0)

    # -- las pruebas ----------------------------------------------

    def test_cc_estado_trae_contadores_por_dispositivo(self):
        scactions = self._jugar_mano_por_cc()
        status, cuerpo = self._call_get_admin(
            "/panel/api/admin/cc-estado")
        self.assertEqual(status, 200, cuerpo)
        sin_cartas(cuerpo)
        self.assertTrue(cuerpo["puente"]["activo"], cuerpo)
        self.assertEqual(cuerpo["puente"]["puerto"], self.port)
        self.assertIsNotNone(cuerpo["desde"])
        self.assertTrue(cuerpo["mapa_cartas"]["cargado"], cuerpo)
        self.assertEqual(cuerpo["mapa_cartas"]["codigos"],
                         len(MAPA_PRUEBA))
        self.assertEqual(cuerpo["ingesta"],
                         {"paquetes": 24, "excepciones": 0}, cuerpo)
        self.assertEqual(len(cuerpo["dispositivos"]), 1, cuerpo)
        dev = cuerpo["dispositivos"][0]
        self.assertEqual(dev["device_id"], "jugador1")
        self.assertFalse(dev["conectado"])  # la APK cerró al final
        self.assertEqual(dev["logins"], 1)
        self.assertEqual(dev["packets"], 24)
        self.assertEqual(dev["pings"], 1)
        self.assertEqual(dev["scactions"], len(scactions), cuerpo)
        self.assertTrue(dev["scactions"] > 0, cuerpo)
        self.assertIsInstance(dev["last_packet_hace_s"], int)
        self.assertGreaterEqual(dev["last_packet_hace_s"], 0)
        ing = dev["ingesta"]
        self.assertIsNotNone(ing)
        self.assertEqual(ing["paquetes"], 24, ing)
        self.assertEqual(ing["registros"], 24, ing)
        self.assertEqual(ing["eventos_aplicados"], 21, ing)
        self.assertEqual(ing["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1,
                          "hero_cards": 1, "action": 14, "board": 3,
                          "hand_end": 1}, ing)
        self.assertEqual(ing["descartados"], 1, ing)
        self.assertEqual(ing["descartados_por_motivo"],
                         {"packetid_sin_mapeo": 1}, ing)
        self.assertEqual(len(ing["ultimos_descartes"]), 1, ing)
        self.assertEqual(
            ing["ultimos_descartes"][0]["packet_id"],
            "PokerBrosRoomInfo", ing)
        self.assertEqual(ing["sin_mapeo_por_packetid"],
                         {"PokerBrosRoomInfo": 1}, ing)
        self.assertEqual(ing["cartas_pendientes_codec"], 0, ing)
        self.assertFalse(ing["cartas_pendientes_ahora"]["hero_cards"])
        self.assertIsNotNone(ing["last_applied_at"])
        self.assertIsNotNone(ing["last_rejected_at"])
        self.assertEqual(ing["letra"], "A")
        self.assertEqual(ing["table_key"], "101")
        self.assertTrue(ing["mesa_creada"])

    def test_cc_estado_forma_que_usa_la_tarjeta_del_panel(self):
        """La tarjeta «Puente CC — datos en vivo» lee estos campos
        tal cual: si cambia la forma, la tarjeta se rompe en
        silencio. Sin valores de carta en ningún campo."""
        self._jugar_mano_por_cc()
        status, cuerpo = self._call_get_admin(
            "/panel/api/admin/cc-estado")
        self.assertEqual(status, 200, cuerpo)
        sin_cartas(cuerpo)
        self.assertIsInstance(cuerpo["puente"]["activo"], bool)
        self.assertEqual(cuerpo["puente"]["puerto"], self.port)
        self.assertIsInstance(cuerpo["mapa_cartas"]["cargado"], bool)
        self.assertIsInstance(cuerpo["mapa_cartas"]["codigos"], int)
        self.assertIsInstance(cuerpo["ingesta"]["paquetes"], int)
        self.assertIsInstance(cuerpo["ingesta"]["excepciones"], int)
        self.assertIsNotNone(cuerpo["desde"])
        self.assertEqual(len(cuerpo["dispositivos"]), 1, cuerpo)
        dev = cuerpo["dispositivos"][0]
        for clave in ("device_id", "conectado", "last_ping_hace_s",
                      "last_packet_hace_s", "last_login_hace_s",
                      "last_scaction_hace_s", "logins", "packets",
                      "pings", "scactions", "working_mode",
                      "game_type", "ingesta"):
            self.assertIn(clave, dev, dev)
        self.assertIsInstance(dev["device_id"], str)
        self.assertIsInstance(dev["conectado"], bool)
        self.assertIsInstance(dev["packets"], int)
        self.assertIsInstance(dev["pings"], int)
        self.assertIsInstance(dev["scactions"], int)
        self.assertIn(dev["working_mode"],
                      (None, "manual", "semiautomatic", "automatic"))
        ing = dev["ingesta"]
        self.assertIsNotNone(ing)
        for clave in ("paquetes", "registros", "eventos_aplicados",
                      "sent_by_type", "descartados",
                      "descartados_por_motivo", "ultimos_descartes",
                      "sin_mapeo_por_packetid",
                      "cartas_pendientes_codec",
                      "cartas_pendientes_ahora", "last_applied_at",
                      "last_rejected_at", "snapshot_sent",
                      "warnings", "letra", "table", "table_key",
                      "mesa_creada"):
            self.assertIn(clave, ing, ing)
        self.assertIsInstance(ing["eventos_aplicados"], int)
        self.assertIsInstance(ing["descartados"], int)
        self.assertIsInstance(ing["sent_by_type"], dict)
        self.assertIsInstance(ing["descartados_por_motivo"], dict)
        self.assertIsInstance(ing["ultimos_descartes"], list)
        self.assertIsInstance(ing["sin_mapeo_por_packetid"], dict)
        for pid, n in ing["sin_mapeo_por_packetid"].items():
            self.assertIsInstance(pid, str)
            self.assertIsInstance(n, int)
        for d in ing["ultimos_descartes"]:
            self.assertIsInstance(d["packet_id"], str)
            self.assertIsInstance(d["reason"], str)
        self.assertIsInstance(ing["cartas_pendientes_codec"], int)
        self.assertIsInstance(ing["cartas_pendientes_ahora"], dict)
        self.assertIsInstance(ing["snapshot_sent"], bool)
        self.assertTrue(ing["snapshot_sent"], ing)
        self.assertIsInstance(ing["warnings"], list)
        self.assertIsInstance(ing["table"], int)
        self.assertIsInstance(ing["table_key"], str)
        self.assertIsInstance(ing["mesa_creada"], bool)

    def test_cc_estado_solo_login_sin_paquetes_ingesta_nula(self):
        """Solo login + ping, sin CSPacket: la tarjeta muestra el
        dispositivo conectado pero «sin datos de juego todavía»
        (ingesta None, último paquete None)."""
        apk = MockApk(self.port)
        try:
            apk.login("jugador1")
            apk.ping()
            # El ping se procesa en el hilo del puente y el Fuel se
            # manda ANTES de contar: se espera a verlo contado antes
            # de leer el estado, o la lectura es una carrera (en la
            # caja de 1 vCPU salía pings 0).
            self.assertTrue(_esperar_hasta(
                lambda: self.bridge.stats()["totales"]["pings"] == 1))
            status, cuerpo = self._call_get_admin(
                "/panel/api/admin/cc-estado")
            self.assertEqual(status, 200, cuerpo)
            self.assertEqual(len(cuerpo["dispositivos"]), 1, cuerpo)
            dev = cuerpo["dispositivos"][0]
            self.assertEqual(dev["device_id"], "jugador1")
            self.assertTrue(dev["conectado"], dev)
            self.assertEqual(dev["packets"], 0, dev)
            self.assertEqual(dev["pings"], 1, dev)
            self.assertIsNone(dev["last_packet_hace_s"], dev)
            self.assertIsNone(dev["ingesta"], dev)
        finally:
            apk.close()

    def test_cc_estado_sin_sesion_401(self):
        status, cuerpo = self._call_get_sin_sesion(
            "/panel/api/admin/cc-estado")
        self.assertEqual(status, 401, cuerpo)

    def test_salud_agregados_sin_identificadores(self):
        scactions = self._jugar_mano_por_cc()
        self.assertTrue(scactions)
        status, cuerpo = self._call_salud()
        self.assertEqual(status, 200, cuerpo)
        self.assertTrue(cuerpo["ok"])
        self.assertEqual(cuerpo["servidor"], "feed")
        sin_cartas(cuerpo)
        cc = cuerpo["cc"]
        self.assertEqual(cc["dispositivos_conectados"], 0, cc)
        self.assertEqual(cc["packets_recibidos"], 24, cc)
        self.assertEqual(cc["packets_ultimo_minuto"], 24, cc)
        self.assertEqual(cc["eventos_aplicados"], 21, cc)
        self.assertEqual(cc["descartados"], 1, cc)
        self.assertIsNotNone(cc["ultimo_paquete"], cc)
        self.assertIsNotNone(cc["ultima_aplicacion"], cc)
        self.assertIsNotNone(cc["ultimo_rechazo"], cc)
        self.assertFalse(cc["cartas_pendientes"], cc)
        self.assertTrue(cc["mapa_cartas"], cc)
        self.assertIsNotNone(cc["desde"], cc)
        texto = json.dumps(cuerpo, ensure_ascii=False)
        self.assertNotIn("jugador1", texto)
        self.assertNotIn("device_id", texto)
        self.assertNotIn("letra", texto)

    def test_salud_sin_puente_no_falla(self):
        self.bridge.stop()
        feed_server._CC = None
        feed_server._CC_TRANSLATORS.clear()
        status, cuerpo = self._call_salud()
        self.assertEqual(status, 200, cuerpo)
        cc = cuerpo["cc"]
        self.assertEqual(cc["dispositivos_conectados"], 0, cc)
        self.assertEqual(cc["packets_recibidos"], 0, cc)
        self.assertEqual(cc["eventos_aplicados"], 0, cc)
        self.assertEqual(cc["descartados"], 0, cc)
        self.assertIsNone(cc["ultimo_paquete"], cc)
        self.assertIsNone(cc["ultima_aplicacion"], cc)
        self.assertIsNone(cc["ultimo_rechazo"], cc)
        self.assertFalse(cc["cartas_pendientes"], cc)
        self.assertIsNone(cc["desde"], cc)


class TestMultisesionCc(unittest.TestCase):
    """Multi-sesión por el camino real: dos emuladores del mismo
    usuario del panel (AndroidID distinto) en la misma mesa
    reciben letras distintas y el consejo de cada una llega solo
    a su dispositivo. El mismo usuario en mesas distintas sigue
    con su A en cada una. Sin serial, un solo dispositivo sigue
    igual que antes (cubierto por las clases de arriba)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        for i in (1, 2, 3):
            self._panel.create_user(f"jugador{i}", f"secreto{i}")

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        # Puente REAL: la APK simulada conecta de verdad y sus
        # CSPackets entran por el callback de ingesta; al caer
        # una conexión se liberan sus letras automáticas.
        self.bridge = CCBridge("127.0.0.1", 0,
                               fuel_coins=1_000_000,
                               action_delay_ms=800)
        self.bridge.start()
        self.bridge.on_cspacket = feed_server._cc_ingest_packet
        self.bridge.on_device_disconnect = \
            feed_server._cc_device_disconnect
        self.port = self.bridge._server.server_address[1]
        self._old = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
                "_KEYS": {},
                "_CC": self.bridge,
                "_PANEL_CFG": {
                    "admin_usuario": "admin",
                    "admin_password_hash": hash_password(
                        "secreto-admin"),
                },
                "DATA_DIR": tmp / "data",
        }.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._old_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        self._old_ingest = dict(feed_server._CC_INGEST_STATS)
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(
            {"paquetes": 0, "excepciones": 0})
        self._old_codec = feed_server._CC_CARD_CODEC
        self._old_codec_loaded = feed_server._CC_CARD_CODEC_LOADED
        feed_server._CC_CARD_CODEC = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        feed_server._CC_CARD_CODEC_LOADED = True
        self._apks = []

    def tearDown(self):
        for apk in self._apks:
            apk.close()
        self.bridge.stop()
        for name, value in self._old.items():
            setattr(feed_server, name, value)
        feed_server._open_store = self._old_open_store
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
        feed_server._CC_INGEST_STATS.clear()
        feed_server._CC_INGEST_STATS.update(self._old_ingest)
        feed_server._CC_CARD_CODEC = self._old_codec
        feed_server._CC_CARD_CODEC_LOADED = self._old_codec_loaded
        self._panel.close()
        self._tmp.cleanup()

    # -- ayudas ----------------------------------------------------

    def _conectar(self, serial):
        apk = MockApk(self.port)
        self._apks.append(apk)
        apk.login("jugador1", serial=serial)
        return apk

    def _alimentar(self, apk, registros):
        for registro in registros:
            apk.send(CS_PACKET, bytes_cspacket(registro))

    def _tabla_de(self, device_key):
        tr = feed_server._CC_TRANSLATORS.get(device_key)
        return tr.stats().get("table") if tr else None

    def _esperar_letras(self, table_id, n, timeout_s=5.0):
        return _esperar_hasta(
            lambda: len(self._panel.assignments(table_id)) >= n,
            timeout_s)

    def _snapshot_segunda_pantalla(self, roomid=101):
        """La misma mano y mesa que mano_plo5_legal(), vista desde
        la SEGUNDA cuenta de juego del mismo usuario: otro Uuid y
        otro héroe (asiento 2), misma mesa y misma mano (dos
        emuladores en la misma mesa, misma mano, asientos
        distintos)."""
        registros = json.loads(json.dumps(mano_plo5_legal()))
        # Misma mano que la primera pantalla (mismo gameid) cuando
        # es la misma mesa; otra mano si es otra mesa.
        gameid = ("game-cc-plo5-001" if roomid == 101
                  else "game-cc-plo5-%03d" % roomid)
        for registro in registros:
            registro["Uuid"] = 2001
            js = registro["Json"]
            if isinstance(js, str):
                js = json.loads(js)
            if registro["PacketId"] == "RoomInfo":
                js["roomid"] = roomid
            elif registro["PacketId"] == "TableStatus":
                js["tid"] = roomid
                js["gameid"] = gameid
                for asiento in js["seat"]:
                    if asiento["seatid"] == 2:
                        asiento["player"] = {"uid": 2001,
                                             "name": "HeroB"}
            elif registro["PacketId"] == "DealerInfoRSP":
                js["gameid"] = gameid
            elif registro["PacketId"] == "HandCardRSP":
                # La segunda cuenta tiene SUS cartas (distintas de
                # las de la primera: si no, la unión las rechaza
                # como duplicadas del mismo mazo).
                for i, carta in enumerate(
                        (41, 7, 9, 11, 13), start=1):
                    js["card%d" % i] = carta
            registro["Json"] = js
        return registros

    def _dos_pantallas_en_mesa_101(self):
        a = self._conectar("aaa111")
        b = self._conectar("bbb222")
        # En serie (no a la vez): la primera en sentarse es A y
        # la segunda es B, sin depender del orden de los hilos.
        self._alimentar(a, mano_plo5_legal()[:5])
        self.assertTrue(_esperar_hasta(
            lambda: self._tabla_de("jugador1-aaa111") is not None))
        table_id = self._tabla_de("jugador1-aaa111")
        self.assertTrue(self._esperar_letras(table_id, 1))
        self._alimentar(b, self._snapshot_segunda_pantalla()[:5])
        self.assertTrue(self._esperar_letras(table_id, 2))
        # La letra se escribe en el panel antes de que la respuesta
        # llegue al traductor; esperar a que cada traductor la adopte
        # (en una caja lenta la respuesta tarda más que la fila).
        self.assertTrue(_esperar_hasta(
            lambda: feed_server._CC_TRANSLATORS[
                "jugador1-aaa111"].stats()["letra"] == "A",
            10.0))
        self.assertTrue(_esperar_hasta(
            lambda: feed_server._CC_TRANSLATORS[
                "jugador1-bbb222"].stats()["letra"] == "B",
            10.0))
        return a, b, table_id

    # -- pruebas ---------------------------------------------------

    def test_dos_pantallas_mismo_usuario_misma_mesa(self):
        a, b, table_id = self._dos_pantallas_en_mesa_101()
        asign = {r["letra"]: r
                 for r in self._panel.assignments(table_id)}
        self.assertEqual(sorted(asign), ["A", "B"])
        self.assertEqual(asign["A"]["usuario"], "jugador1")
        self.assertEqual(asign["B"]["usuario"], "jugador1")
        self.assertEqual(asign["A"]["dispositivo"],
                         "jugador1-aaa111")
        self.assertEqual(asign["B"]["dispositivo"],
                         "jugador1-bbb222")
        # Cada traductor adoptó su letra.
        self.assertEqual(
            feed_server._CC_TRANSLATORS[
                "jugador1-aaa111"].stats()["letra"], "A")
        self.assertEqual(
            feed_server._CC_TRANSLATORS[
                "jugador1-bbb222"].stats()["letra"], "B")
        # cc-estado distingue los dos emuladores.
        estado = feed_server._cc_estado()
        por_clave = {d["device_id"]: d
                     for d in estado["dispositivos"]}
        self.assertIn("jugador1-aaa111", por_clave)
        self.assertIn("jugador1-bbb222", por_clave)
        self.assertEqual(por_clave["jugador1-aaa111"]["usuario"],
                         "jugador1")
        self.assertEqual(por_clave["jugador1-aaa111"]["android_id"],
                         "aaa111")
        self.assertEqual(por_clave["jugador1-bbb222"]["android_id"],
                         "bbb222")

    def test_mismo_usuario_mesas_distintas_letra_A_en_cada_una(self):
        a = self._conectar("aaa111")
        b = self._conectar("bbb222")
        self._alimentar(a, mano_plo5_legal()[:5])
        self._alimentar(b, self._snapshot_segunda_pantalla(
            roomid=202)[:5])
        self.assertTrue(_esperar_hasta(
            lambda: self._tabla_de("jugador1-aaa111") is not None))
        self.assertTrue(_esperar_hasta(
            lambda: self._tabla_de("jugador1-bbb222") is not None))
        t1 = self._tabla_de("jugador1-aaa111")
        t2 = self._tabla_de("jugador1-bbb222")
        self.assertNotEqual(t1, t2)
        self.assertEqual(
            [r["letra"] for r in self._panel.assignments(t1)], ["A"])
        self.assertEqual(
            [r["letra"] for r in self._panel.assignments(t2)], ["A"])
        self.assertEqual(
            self._panel.assignments(t1)[0]["dispositivo"],
            "jugador1-aaa111")
        self.assertEqual(
            self._panel.assignments(t2)[0]["dispositivo"],
            "jugador1-bbb222")

    def test_consejo_de_cada_letra_llega_a_su_dispositivo(self):
        a, b, table_id = self._dos_pantallas_en_mesa_101()
        # Drenar lo que el feed haya mandado solo durante el
        # setup (el snapshot puede traer consejo): a partir de
        # aquí, cada SCAction que llegue es del envío de abajo.
        a.drenar_hasta_fuel()
        b.drenar_hasta_fuel()
        consejo = {"available": True,
                   "decision": {"action": "CALL", "amount": 20.0}}
        feed_server._cc_send_advice(table_id, "A", consejo)
        recibidos_a = a.drenar_hasta_fuel()
        self.assertEqual(len(recibidos_a), 1, recibidos_a)
        self.assertEqual(recibidos_a[0]["type"], 5)  # CALL
        self.assertEqual(recibidos_a[0]["device_id"], "jugador1")
        # A B no le llegó nada.
        self.assertEqual(b.drenar_hasta_fuel(), [])
        # Y al revés.
        feed_server._cc_send_advice(table_id, "B", consejo)
        recibidos_b = b.drenar_hasta_fuel()
        self.assertEqual(len(recibidos_b), 1, recibidos_b)
        self.assertEqual(recibidos_b[0]["type"], 5)
        self.assertEqual(a.drenar_hasta_fuel(), [])

    def test_desconexion_libera_solo_su_letra_y_se_recicla(self):
        a, b, table_id = self._dos_pantallas_en_mesa_101()
        letra_a = {r["dispositivo"]: r["letra"]
                   for r in self._panel.assignments(table_id)}[
                       "jugador1-aaa111"]
        letra_b = {r["dispositivo"]: r["letra"]
                   for r in self._panel.assignments(table_id)}[
                       "jugador1-bbb222"]
        a.close()
        self._apks.remove(a)
        self.assertTrue(_esperar_hasta(
            lambda: len(self._panel.assignments(table_id)) == 1))
        queda = self._panel.assignments(table_id)
        self.assertEqual(queda[0]["letra"], letra_b)
        self.assertEqual(queda[0]["dispositivo"], "jugador1-bbb222")
        # Un tercer emulador del mismo usuario toma la letra libre.
        c = self._conectar("ccc333")
        self._alimentar(c, self._snapshot_segunda_pantalla()[:5])
        self.assertTrue(self._esperar_letras(table_id, 2))
        asign = {r["letra"]: r
                 for r in self._panel.assignments(table_id)}
        self.assertEqual(sorted(asign), sorted([letra_a, letra_b]))
        self.assertEqual(asign[letra_a]["dispositivo"],
                         "jugador1-ccc333")
        self.assertEqual(asign[letra_b]["dispositivo"],
                         "jugador1-bbb222")


class TestMensajePantallaPuntaAPunta(TestMultisesionCc):
    """El mensaje del SCAction en números de PANTALLA, de punta a
    punta: mano real por el feed, RoundHint TARDÍO (después del
    snapshot, como llega en vivo) y el mensaje REAL que saldría al
    overlay, leído del socket CC.

    La PR #19 solo probaba la conversión aislada (screen_amount
    con el factor ya puesto): la suite estaba en verde y el overlay
    seguía diciendo «CALL 2» porque el factor nunca llegaba a la
    mesa — el snapshot se construye antes del primer RoundHint y
    el descriptor nace sin display_factor (mesa 6, 2026-12-03:
    snapshot 17:31:49, primer RoundHint 17:33:10). Estas pruebas
    alimentan la mano en ese orden y afirman el TEXTO del mensaje.
    """

    def _round_hint(self, roomid, blind):
        return rec("rh-1", "RoundHintMultipleTableRSP",
                   {"roomid": roomid, "blind": blind,
                    "game_mode": "GAME_MODE_PLO_5_CARDS",
                    "seatNum": 6})

    def _mesa_con_factor_tardio(self, apk, registros, roomid, blind,
                                device_key):
        """Alimenta una mano hasta el snapshot (sin RoundHint) y
        luego el RoundHint tardío + una acción: el factor debe
        viajar en el evento y quedar declarado en la mesa.
        Devuelve el nº de mesa del programa."""
        self._alimentar(apk, registros[:5])
        self.assertTrue(_esperar_hasta(
            lambda: self._tabla_de(device_key) is not None, 10.0))
        table_id = self._tabla_de(device_key)
        self.assertTrue(self._esperar_letras(table_id, 1))
        self._alimentar(apk, [self._round_hint(roomid, blind)])
        self._alimentar(apk, registros[5:6])
        # Se espera un poco al factor (en el código actual NO llega:
        # es el bug) pero no se exige aquí: cada prueba afirma el
        # factor y el mensaje por separado.
        _esperar_hasta(
            lambda: feed_server._FEED.display_factor(table_id)
            is not None, 2.0)
        return table_id

    def _mensaje_de(self, apk, table_id, letra, decision):
        """Manda un consejo por el camino real (feed -> puente CC
        -> socket) y devuelve el mensaje del SCAction que llegaría
        al overlay."""
        apk.drenar_hasta_fuel()
        feed_server._cc_send_advice(
            table_id, letra,
            {"available": True, "decision": dict(decision)})
        recibidos = apk.drenar_hasta_fuel()
        self.assertEqual(len(recibidos), 1, recibidos)
        return recibidos[0].get("message"), recibidos[0].get("amount")

    def test_call2_en_mesa6_dice_call_007(self):
        a = self._conectar("aaa111")
        table_id = self._mesa_con_factor_tardio(
            a, mano_plo5_legal(), 101, 35, "jugador1-aaa111")
        mensaje, amount = self._mensaje_de(
            a, table_id, "A", {"action": "CALL", "amount": 2.0})
        self.assertEqual(mensaje, "CALL 0.07")
        self.assertEqual(amount, 2.0)
        self.assertAlmostEqual(
            feed_server._FEED.display_factor(table_id), 0.035)

    def test_call8_en_plo5_dice_call_028(self):
        a = self._conectar("aaa111")
        table_id = self._mesa_con_factor_tardio(
            a, mano_plo5_legal(), 101, 35, "jugador1-aaa111")
        mensaje, amount = self._mensaje_de(
            a, table_id, "A", {"action": "CALL", "amount": 8.0})
        self.assertEqual(mensaje, "CALL 0.28")
        self.assertEqual(amount, 8.0)
        self.assertAlmostEqual(
            feed_server._FEED.display_factor(table_id), 0.035)

    def test_raise7_en_doble_dice_raise_021(self):
        b = self._conectar("bbb222")
        # Segunda mesa (roomid 202) con el factor de la doble
        # (0.03): ciega chica 10 en fichas, RoundHint blind 30.
        table_id = self._mesa_con_factor_tardio(
            b, self._snapshot_segunda_pantalla(roomid=202), 202, 30,
            "jugador1-bbb222")
        mensaje, amount = self._mensaje_de(
            b, table_id, "A", {"action": "RAISE", "amount": 7.0})
        self.assertEqual(mensaje, "RAISE 0.21")
        self.assertEqual(amount, 7.0)
        self.assertAlmostEqual(
            feed_server._FEED.display_factor(table_id), 0.03)

    def test_pozo_60_en_pantalla_es_21(self):
        a = self._conectar("aaa111")
        table_id = self._mesa_con_factor_tardio(
            a, mano_plo5_legal(), 101, 35, "jugador1-aaa111")
        # Preflop completo (bote 60 en fichas) + flop: el héroe
        # tiene turno con el bote en 60. Se espera a que el flop
        # esté aplicado (el puente procesa en otro hilo).
        # OJO: esperar solo a `available` no basta — el consejo ya
        # está disponible en el turno preflop del héroe (bote 50,
        # display_pot 1.75) antes de que se aplique su call de 10
        # y llegue el flop (carrera: en la caja fallaba 6/6 solo,
        # en local 2/8). La espera es al flop (calle + turno del
        # héroe), no a la primera disponibilidad.
        self._alimentar(a, mano_plo5_legal()[6:11])
        self.assertTrue(_esperar_hasta(
            lambda: feed_server._FEED.cards_view(table_id).get(
                "calle") == "flop" and feed_server._FEED.advice(
                    table_id).get("available"), 10.0))
        consejo = feed_server._FEED.advice(table_id)
        self.assertTrue(consejo.get("available"), consejo)
        self.assertAlmostEqual(consejo.get("display_pot"), 2.1)
        decision = consejo.get("decision") or {}
        self.assertIsNotNone(decision.get("display_factor"))
        if decision.get("amount"):
            self.assertAlmostEqual(
                decision.get("display_amount"),
                round(decision["amount"] * 0.035, 2))


if __name__ == "__main__":
    unittest.main()
