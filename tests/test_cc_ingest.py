"""Ingesta de tráfico de mesa por el canal CC (CSPacket, tipo 6).

El tráfico del juego no sale por el 17770 (el servidor 17770 del
APK solo reemite «broadcast»/«cc» a sus clientes TCP): su única
salida es el canal CC como CSPacket. Estas pruebas usan el servidor
real (panel y enchufe de verdad, sobre bases temporales) y un
cliente CC simulado: frames CSPacket sintéticos construidos con el
propio encoder del puente -> decodificados -> traducidos ->
aplicados a una mesa de prueba. Sin red externa ni APK.

El mapa de cartas de estas pruebas es ARBITRARIO (solo para probar
el camino): el codec real de PPP sigue sin confirmarse. La mano
PLO5 de la prueba de extremo a extremo tiene orden de turno legal
para el cerebro (la ciega chica abre cada calle postflop); el mock
del laboratorio (tests/fixtures/ppp_normal.jsonl) NO lo tiene — su
flop lo abre el botón — así que el mock solo se usa en la prueba
pura del traductor, con un apply falso que no valida turnos.
"""

import contextlib
import io
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from cc_ingest import (  # noqa: E402
    CcTranslator,
    load_card_map_text,
    parse_traffic_json,
)
from cc_server import (  # noqa: E402
    CCBridge,
    CS_LOGIN,
    CS_PACKET,
    CS_PING,
    SC_FUEL_BALANCE,
    SC_LOGIN,
    SC_SETTINGS,
    encode_cspacket,
    encode_cslogin,
    frame_package,
    parse_cspacket,
    read_package,
)
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import (  # noqa: E402
    TableStore,
    build_table_state,
)

# Mapa de cartas SOLO PARA LAS PRUEBAS (no es el codec real de PPP).
MAPA_PRUEBA = {"12": "As", "27": "Kd", "5": "Th", "18": "Qd",
               "33": "Jc", "41": "9s", "7": "8h", "9": "6c",
               "11": "5d", "13": "4s"}


class FakeBridge:
    """El puente CC, falso: solo registra los SCAction enviados."""

    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision):
        self.sent.append((device_id, decision))
        return True


def paquete_cspacket(registro):
    """Un registro de tráfico (dict) como CSPacket ya decodificado,
    igual que lo entregaría el puente: encode -> parse."""
    texto = json.dumps(registro, ensure_ascii=False)
    data = encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))
    return parse_cspacket(data)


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


class TestCspacket(unittest.TestCase):
    """El layout de campos del CSPacket, verificado en el smali."""

    def test_roundtrip_con_el_encoder_del_puente(self):
        data = encode_cspacket(packet_type="RoomInfo", direction=1,
                               format=1,
                               data=b'{"PacketId":"RoomInfo"}')
        parsed = parse_cspacket(data)
        self.assertEqual(parsed["type"], "RoomInfo")
        self.assertEqual(parsed["direction"], 1)
        self.assertEqual(parsed["format"], 1)
        self.assertEqual(parsed["data"], b'{"PacketId":"RoomInfo"}')
        self.assertEqual(parsed["device_id"], "")

    def test_data_es_el_json_entero_del_trafico(self):
        registro = {"PacketId": "TableStatus",
                    "PacketDirection": "ServerToClient",
                    "Json": {"tid": 101}}
        packet = paquete_cspacket(registro)
        self.assertEqual(parse_traffic_json(packet["data"]), registro)

    def test_data_sin_json_se_descarta(self):
        self.assertIsNone(parse_traffic_json(b"\x00\x01\x02"))
        self.assertIsNone(parse_traffic_json(b'{"sin": "PacketId"}'))
        self.assertIsNone(parse_traffic_json(b"no json"))

    def test_cspacket_truncado_no_lanza_y_da_defaults(self):
        # El parseo genérico de protobuf es tolerante (un campo
        # truncado se lee corto, sin salirse del buffer): un
        # CSPacket truncado decodifica a defaults sin lanzar. Lo
        # que de verdad importa — que no rompa la conexión — lo
        # prueba TestPuenteRobusto con el puente real.
        parsed = parse_cspacket(b"\x0a\x05\x41")
        self.assertEqual(parsed, {"direction": 0, "format": 0,
                                  "type": "", "data": b"",
                                  "device_id": ""})


class TestTraductorPuro(unittest.TestCase):
    """El traductor solo, con un apply falso: el mock del laboratorio
    da los 11 eventos del contrato, con seq 1..11 y montos del
    contrato (call = lo añadido, bet = total de calle)."""

    def test_mock_del_laboratorio_a_eventos(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply, card_codec=codec)
        fixture = Path(__file__).resolve().parent / "fixtures" \
            / "ppp_normal.jsonl"
        with open(fixture, "r", encoding="utf-8") as f:
            registros = [json.loads(line) for line in f if line.strip()]
        for registro in registros:
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 11, stats)
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1, "hero_cards": 1,
                          "action": 4, "board": 3, "hand_end": 1})
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(stats["letra"], "A")
        self.assertEqual(stats["table"], 5)
        self.assertEqual([e["seq"] for e in aplicados],
                         list(range(1, 12)))
        snapshot = aplicados[0]
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertEqual(snapshot["table_key"], 101)
        self.assertEqual(snapshot["tid"], 101)
        self.assertEqual(snapshot["num_seats"], 6)
        # El descriptor va PLANO (no anidado bajo «descriptor»).
        self.assertEqual(snapshot["variant"], "HOLDEM")
        self.assertEqual(snapshot["boards"], 1)
        self.assertEqual(snapshot["format"], "cash")
        self.assertEqual(snapshot["sb"], 10)
        self.assertEqual(snapshot["bb"], 20)
        self.assertNotIn("descriptor", snapshot)
        self.assertEqual(aplicados[1]["type"], "hand_start")
        self.assertEqual(aplicados[1]["hand_id"], "game-ppp-normal-001")
        self.assertEqual(aplicados[1]["button"], 3)
        self.assertEqual(aplicados[2]["cards"], ["As", "Kd"])
        self.assertEqual(
            [(e["seat"], e["action"], e.get("amount"))
             for e in aplicados if e["type"] == "action"],
            [(1, "post", 10), (2, "post", 20),
             (3, "bet", 40), (1, "call", 40)])
        self.assertEqual(
            [(e["street"], e["cards"]) for e in aplicados
             if e["type"] == "board"],
            [("flop", ["Th", "Qd", "Jc"]), ("turn", ["9s"]),
             ("river", ["8h"])])
        self.assertEqual(aplicados[-1]["winners"], [1])

    def test_sin_mapa_las_cartas_quedan_pendientes(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply)
        for registro in mano_plo5_legal():
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        # Snapshot y hand_start sí; hero_cards y board no (sin codec);
        # las acciones del héroe quedan retenidas, no inventadas.
        self.assertNotIn("hero_cards", stats["sent_by_type"])
        self.assertNotIn("board", stats["sent_by_type"])
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1)
        self.assertTrue(stats["codec_missing"])
        self.assertTrue(any(p["what"] == "hero_cards retenidas"
                            for p in stats["pending"]))

    def test_registro_de_otra_sala_se_descarta_con_registro(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply)
        translator.feed_packet(paquete_cspacket(
            rec("x-1", "PokerBrosRoomInfo", {"roomid": 9})))
        translator.feed_packet(paquete_cspacket(
            rec("x-2", "AlgoDesconocido", {"a": 1})))
        self.assertEqual(aplicados, [])
        self.assertEqual(translator.sent, 0)
        self.assertEqual(len(translator.untranslated), 2)


class TestHeroUidCero(unittest.TestCase):
    """El veneno del primer Uuid 0 (cuadrilla H): Uuid es
    gameData.uuid, que vale 0 hasta que el juego procesa su
    UserLoginREQ, y el registro de ese mismo UserLoginREQ se manda
    ANTES de extraer el uid. El traductor fijaba hero_uid con el
    primer registro y nunca lo volvía a resolver: con Uuid 0 el
    snapshot quedaba retenido para siempre con el tráfico
    fluyendo (la app mandaba ~2,5 MB por el CC y cero mesas)."""

    def _traductor(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply, card_codec=codec)
        return translator, aplicados

    def _mano_con_uuid_cero_al_principio(self):
        """La secuencia real: el registro del propio UserLoginREQ
        (saliente, ClientToServer) llega con Uuid 0, y los dos
        registros siguientes también, antes de que el uid real
        aparezca en el DealerInfoRSP."""
        registros = mano_plo5_legal()
        login = rec("login-0", "UserLoginREQ", {"uid": 1001},
                    direction="ClientToServer")
        login["Uuid"] = 0
        secuencia = [login]
        for i, registro in enumerate(registros):
            copia = dict(registro)
            if i < 2:
                copia["Uuid"] = 0
            secuencia.append(copia)
        return secuencia

    def test_primer_uuid_cero_no_envenena_el_snapshot(self):
        translator, aplicados = self._traductor()
        secuencia = self._mano_con_uuid_cero_al_principio()
        translator.feed_packet(paquete_cspacket(secuencia[0]))
        # El Uuid 0 no fija nada: hero_uid sigue sin resolver.
        self.assertIsNone(translator.hero_uid)
        translator.feed_packet(paquete_cspacket(secuencia[1]))
        self.assertIsNone(translator.hero_uid)
        translator.feed_packet(paquete_cspacket(secuencia[2]))
        self.assertIsNone(translator.hero_uid)
        self.assertFalse(translator.snapshot_sent)
        # Con el Uuid real en el DealerInfoRSP, el héroe se fija y
        # el snapshot sale: la mano completa fluye (21 eventos).
        for registro in secuencia[3:]:
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["hero_uid"], 1001, stats)
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1, "hero_cards": 1,
                          "action": 14, "board": 3, "hand_end": 1})
        self.assertEqual(stats["letra"], "A")
        self.assertEqual(translator.hero_seat, 1)
        self.assertEqual(aplicados[0]["type"], "snapshot")

    def test_snapshot_retenido_se_resuelve_por_isSeeCard(self):
        translator, _ = self._traductor()
        registros = mano_plo5_legal()
        for registro in registros:
            registro["Uuid"] = 0
        # El héroe sentado ve sus cartas; los rivales no.
        registros[1]["Json"]["seat"][0]["isSeeCard"] = True
        for registro in registros:
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["hero_uid"], 1001, stats)
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1)
        self.assertTrue(any("isSeeCard" in w
                            for w in stats["warnings"]), stats)

    def test_primer_uuid_erroneo_se_corrige_con_el_uuid_real(self):
        # Un primer Uuid distinto de 0 pero que no es el uid de
        # ningún asiento (p. ej. un id de sesión) tampoco debe
        # envenenar: el siguiente Uuid real que coincida con un
        # asiento sentado re-resuelve el héroe.
        translator, _ = self._traductor()
        registros = mano_plo5_legal()
        registros[0]["Uuid"] = 99999
        registros[1]["Uuid"] = 99999
        for registro in registros:
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["hero_uid"], 1001, stats)
        self.assertEqual(stats["sent"], 21, stats)
        self.assertTrue(any("re-resuelto por Uuid" in w
                            for w in stats["warnings"]), stats)

    def test_retencion_sin_heroe_deja_el_motivo_en_el_log(self):
        translator, _ = self._traductor()
        registros = mano_plo5_legal()
        for registro in registros[:3]:
            registro["Uuid"] = 0
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            for registro in registros[:3]:
                translator.feed_packet(paquete_cspacket(registro))
            # Más TableStatus retenidos: el motivo se imprime una
            # sola vez, no por paquete.
            for _ in range(2):
                translator.feed_packet(
                    paquete_cspacket(registros[1]))
        texto = salida.getvalue()
        self.assertIsNone(translator.hero_uid)
        self.assertFalse(translator.snapshot_sent)
        self.assertIn("snapshot retenido", texto)
        self.assertIn("hero_uid no resuelto", texto)
        self.assertEqual(texto.count("snapshot retenido"), 1, texto)

    def test_rechazo_del_receptor_deja_su_codigo_en_el_log(self):
        def rechaza_todo(device_id, event):
            return {"ok": False, "error": {
                "code": "DESCRIPTOR_INVALIDO",
                "message": "variante no soportada"}}

        translator = CcTranslator(device_id="jugador1",
                                  apply=rechaza_todo)
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            for registro in mano_plo5_legal()[:3]:
                translator.feed_packet(paquete_cspacket(registro))
        texto = salida.getvalue()
        self.assertEqual(translator.sent, 0)
        self.assertIn("receptor rechazó", texto)
        self.assertIn("DESCRIPTOR_INVALIDO", texto)
        self.assertTrue(translator.untranslated)


class TestIngestaServidor(unittest.TestCase):
    """El flujo completo por el camino interno del feed: CSPacket ->
    traductor -> resolutor de mesas dinámicas -> unión -> consejo ->
    SCAction al APK de la pantalla."""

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
        self.bridge = FakeBridge()
        self._old = {}
        for name, value in {
                "_PANEL": self._panel,
                "_FEED": self._feed,
                "_GEARS": GearStore(config_path=None),
                "_KEYS": {},
                "_CC": self.bridge,
        }.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)
        self._old_open_store = feed_server._open_store
        feed_server._open_store = lambda: TableStore(self.tables_path)
        feed_server._SESSIONS.clear()
        feed_server._CC_TRANSLATORS.clear()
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
        feed_server._CC_CARD_CODEC = self._old_codec
        feed_server._CC_CARD_CODEC_LOADED = self._old_codec_loaded
        self._panel.close()
        self._tmp.cleanup()

    def _tabla_por_huella(self, huella):
        store = TableStore(self.tables_path)
        try:
            return store.find_by_huella(huella)
        finally:
            store.close()

    def test_mano_plo5_completa_crea_mesa_asigna_letra_y_aconseja(self):
        for registro in mano_plo5_legal():
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1, "hero_cards": 1,
                          "action": 14, "board": 3, "hand_end": 1})
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(stats["letra"], "A")
        mesa = self._tabla_por_huella("101")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO5")
        self.assertEqual(mesa["big_blind"], 20.0)
        self.assertEqual(mesa["num_seats"], 6)
        self.assertEqual(translator.table, int(mesa["id"]))
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["last_seq"], 21)
        self.assertEqual(estado["phase"], "idle")
        # El consejo volvió por el CC como SCAction al jugador1.
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_usuario_sin_panel_no_asigna_letra_pero_no_tumba(self):
        for registro in mano_plo5_legal():
            feed_server._cc_ingest_packet(
                "nadie", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["nadie"]
        # La mesa se crea por la huella, pero sin usuario del panel
        # no hay letra ni consejo: el flujo no se rompe.
        self.assertEqual(translator.stats()["letra"], None)
        self.assertIsNotNone(self._tabla_por_huella("101"))
        self.assertEqual(self.bridge.sent, [])

    def test_cspacket_malformado_y_json_desconocido_no_tumban(self):
        feed_server._cc_ingest_packet("jugador1", {"data": b"\x00\x01"})
        feed_server._cc_ingest_packet("jugador1", {"type": "RoomInfo"})
        feed_server._cc_ingest_packet(
            "jugador1", paquete_cspacket(
                rec("x-1", "PokerBrosRoomInfo", {"roomid": 9})))
        # Después de los malos, un paquete bueno sigue funcionando.
        for registro in mano_plo5_legal():
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        stats = feed_server._CC_TRANSLATORS["jugador1"].stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertTrue(len(stats["untranslated"]) >= 3)

    def test_primer_uuid_cero_no_tumba_la_mesa(self):
        # Misma secuencia del envenenamiento del primer Uuid 0,
        # pero de extremo a extremo: la mesa se crea (huella
        # "101"), la letra es A y la mano completa fluye (21
        # eventos, con consejo enviado al puente).
        registros = mano_plo5_legal()
        login = rec("login-0", "UserLoginREQ", {"uid": 1001},
                    direction="ClientToServer")
        login["Uuid"] = 0
        secuencia = [login]
        for i, registro in enumerate(registros):
            copia = dict(registro)
            if i < 2:
                copia["Uuid"] = 0
            secuencia.append(copia)
        for registro in secuencia:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["hero_uid"], 1001, stats)
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["letra"], "A")
        self.assertIsNotNone(self._tabla_por_huella("101"))
        self.assertTrue(self.bridge.sent)


class TestPuenteRobusto(unittest.TestCase):
    """Un CSPacket malformado no rompe la conexión CC: el puente
    sigue respondiendo a los pings después de recibirlo."""

    def test_paquete_malo_no_cierra_la_conexion(self):
        bridge = CCBridge("127.0.0.1", 0)
        bridge.start()
        try:
            port = bridge._server.server_address[1]
            sock = socket.create_connection(("127.0.0.1", port))
            sock.settimeout(5)
            seq = [0]

            def send(pkg_type, data=b""):
                seq[0] += 1
                sock.sendall(frame_package(pkg_type, data, seq[0]))

            send(CS_LOGIN, encode_cslogin(device_id="jugador1"))
            pkg_type, _ = read_package(sock)
            self.assertEqual(pkg_type, SC_LOGIN)
            pkg_type, _ = read_package(sock)
            self.assertEqual(pkg_type, SC_SETTINGS)
            # CSPacket malformado: protobuf truncado.
            send(CS_PACKET, b"\x0a\x05\x41")
            # Y otro con data que no es JSON.
            send(CS_PACKET, encode_cspacket(
                packet_type="RoomInfo", data=b"\x00\x01\x02"))
            # La conexión sigue viva: el ping responde con Fuel.
            send(CS_PING)
            pkg_type, data = read_package(sock)
            self.assertEqual(pkg_type, SC_FUEL_BALANCE)
            sock.close()
        finally:
            bridge.stop()


if __name__ == "__main__":
    unittest.main()
