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

import base64
import contextlib
import io
import json
import re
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
    CC_CARD_MAP,
    CcTranslator,
    PppCardCodec,
    _as_int,
    _game_mode_variant,
    carta_ppp_desde_codigo,
    descomponer_codigo_carta,
    display_factor,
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
from feed_core import (  # noqa: E402
    FeedHub, clip_raise_to_legal, position_name)
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore  # noqa: E402
from plo6_engine.table_session import TableSession, TableSessionError  # noqa: E402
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

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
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
    abre cada calle postflop. Héroe en el asiento 1 (uid 1001).
    Los seatid del tráfico son 0-based (fieles al vivo: el asiento
    1 del contrato es seatid 0); el contrato numera 1..7. La ciega
    chica de PRE_FLOP (curBlind) es su monto en fichas (10)."""
    room = {"roomid": 101, "roomName": "Mesa CC 101", "blind": 10,
            # RoomInfo.blind es la CIEGA CHICA en fichas (vivo
            # 2026-12-03, 8 entradas): SB=10, BB=20 (posteos 10/20
            # y curBlind=10 lo confirman).
            "ante": 0, "seatNum": 6, "roomType": 1, "gameMode": 10,
            "roomMode": 3, "bombpotType": 0, "cycleBombpotHands": 10,
            "cycleBombpotSeconds": 0, "handsToBombpot": 7,
            "isInBombpot": False, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "minBombTimes": 2,
            "maxBombTimes": 5, "clubid": 7, "clubName": "Club Lab"}
    asientos = [{"seatid": 0,
                 "player": {"uid": 1001, "name": "Hero"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 1,
                 "player": {"uid": 1002, "name": "Villain1"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 2,
                 "player": {"uid": 1003, "name": "Villain2"},
                 "handChips": 6200, "destopChips": 6200,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True}]
    mesa = {"isPlaying": False, "actionIdx": 0, "dIdx": 2, "sbIdx": 0,
            "bbIdx": 1, "seat": asientos, "pool": [0], "stage": 1,
            "board": [], "tid": 101, "gameid": "game-cc-plo5-001"}
    dealer = {"dealer": 2, "smallBlind": 0, "bigBlind": 1,
              "gameid": "game-cc-plo5-001", "handsToBombpot": 7,
              "isInSquidRound": False,
              "startInfo": [{"seatid": 0, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 1, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 2, "chips": 6200,
                             "isInGame": True}]}
    handcard = {"card1": 12, "card2": 27, "card3": 5, "card4": 18,
                "card5": 33, "canViewHand": True, "isAllin": False}

    def accion(seat, action_type, chips, hand_chips=None):
        js = {"seatid": seat, "actionType": action_type, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return js

    def ronda(stage, board):
        return {"stage": stage, "board": board,
                "curBlind": 10 if stage == 1 else 20,
                "secondBoard": []}

    return [
        rec("cc-001", "RoomInfo", room),
        rec("cc-002", "TableStatus", mesa),
        rec("cc-003", "DealerInfoRSP", dealer),
        rec("cc-004", "HandCardRSP", handcard),
        rec("cc-005", "RoundStartBRC", ronda(1, [])),
        rec("cc-006", "ActionBRC", accion(0, 8, 10, 4990)),
        rec("cc-007", "ActionBRC", accion(1, 9, 20, 4980)),
        rec("cc-008", "ActionBRC", accion(2, 3, 20, 6180)),
        rec("cc-009", "ActionBRC", accion(0, 3, 10, 4980)),
        rec("cc-010", "ActionBRC", accion(1, 2, 0)),
        rec("cc-011", "RoundStartBRC", ronda(2, [41, 7, 9])),
        rec("cc-012", "ActionBRC", accion(0, 2, 0)),
        rec("cc-013", "ActionBRC", accion(1, 2, 0)),
        rec("cc-014", "ActionBRC", accion(2, 7, 40, 6140)),
        rec("cc-015", "ActionBRC", accion(0, 3, 40, 4940)),
        rec("cc-016", "ActionBRC", accion(1, 1, 0)),
        rec("cc-017", "RoundStartBRC", ronda(3, [41, 7, 9, 11])),
        rec("cc-018", "ActionBRC", accion(0, 2, 0)),
        rec("cc-019", "ActionBRC", accion(2, 2, 0)),
        rec("cc-020", "RoundStartBRC", ronda(4, [41, 7, 9, 11, 13])),
        rec("cc-021", "ActionBRC", accion(0, 2, 0)),
        rec("cc-022", "ActionBRC", accion(2, 2, 0)),
        rec("cc-023", "WinnerRSP",
            {"winner": [{"seatid": 0, "uid": 1001, "chips": 140,
                         "type": 0, "poolid": 0}]}),
    ]


def mano_holdem_legal():
    """Una mano Hold'em completa con orden de turno legal para el
    cerebro: la misma estructura que mano_plo5_legal pero con
    gameMode 0 (HOLDEM) y 2 cartas propias (As Kd). Botón 3, ciega
    chica 1, ciega grande 2; la ciega chica abre cada calle
    postflop. Héroe en el asiento 1 (uid 1001)."""
    room = {"roomid": 102, "roomName": "Mesa CC 102", "blind": 10,
            "ante": 0, "seatNum": 6, "roomType": 1, "gameMode": 0,
            "roomMode": 3, "bombpotType": 0, "cycleBombpotHands": 10,
            "cycleBombpotSeconds": 0, "handsToBombpot": 7,
            "isInBombpot": False, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "minBombTimes": 2,
            "maxBombTimes": 5, "clubid": 7, "clubName": "Club Lab"}
    asientos = [{"seatid": 0,
                 "player": {"uid": 1001, "name": "Hero"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 1,
                 "player": {"uid": 1002, "name": "Villain1"},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True},
                {"seatid": 2,
                 "player": {"uid": 1003, "name": "Villain2"},
                 "handChips": 6200, "destopChips": 6200,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True}]
    mesa = {"isPlaying": False, "actionIdx": 0, "dIdx": 2, "sbIdx": 0,
            "bbIdx": 1, "seat": asientos, "pool": [0], "stage": 1,
            "board": [], "tid": 102, "gameid": "game-cc-holdem-001"}
    dealer = {"dealer": 2, "smallBlind": 10, "bigBlind": 20,
              "gameid": "game-cc-holdem-001", "handsToBombpot": 7,
              "isInSquidRound": False,
              "startInfo": [{"seatid": 0, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 1, "chips": 5000,
                             "isInGame": True},
                            {"seatid": 2, "chips": 6200,
                             "isInGame": True}]}
    handcard = {"card1": 12, "card2": 27, "canViewHand": True,
                "isAllin": False}

    def accion(seat, action_type, chips, hand_chips=None):
        js = {"seatid": seat, "actionType": action_type, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return js

    def ronda(stage, board):
        return {"stage": stage, "board": board, "curBlind": 20,
                "secondBoard": []}

    return [
        rec("cc-h01", "RoomInfo", room),
        rec("cc-h02", "TableStatus", mesa),
        rec("cc-h03", "DealerInfoRSP", dealer),
        rec("cc-h04", "HandCardRSP", handcard),
        rec("cc-h05", "RoundStartBRC", ronda(1, [])),
        rec("cc-h06", "ActionBRC", accion(0, 8, 10, 4990)),
        rec("cc-h07", "ActionBRC", accion(1, 9, 20, 4980)),
        rec("cc-h08", "ActionBRC", accion(2, 3, 20, 6180)),
        rec("cc-h09", "ActionBRC", accion(0, 3, 10, 4980)),
        rec("cc-h10", "ActionBRC", accion(1, 2, 0)),
        rec("cc-h11", "RoundStartBRC", ronda(2, [41, 7, 9])),
        rec("cc-h12", "ActionBRC", accion(0, 2, 0)),
        rec("cc-h13", "ActionBRC", accion(1, 2, 0)),
        rec("cc-h14", "ActionBRC", accion(2, 7, 40, 6140)),
        rec("cc-h15", "ActionBRC", accion(0, 3, 40, 4940)),
        rec("cc-h16", "ActionBRC", accion(1, 1, 0)),
        rec("cc-h17", "RoundStartBRC", ronda(3, [41, 7, 9, 11])),
        rec("cc-h18", "ActionBRC", accion(0, 2, 0)),
        rec("cc-h19", "ActionBRC", accion(2, 2, 0)),
        rec("cc-h20", "RoundStartBRC", ronda(4, [41, 7, 9, 11, 13])),
        rec("cc-h21", "ActionBRC", accion(0, 2, 0)),
        rec("cc-h22", "ActionBRC", accion(2, 2, 0)),
        rec("cc-h23", "WinnerRSP",
            {"winner": [{"seatid": 0, "uid": 1001, "chips": 140,
                         "type": 0, "poolid": 0}]}),
    ]


def mano_holdem_9_asientos():
    """Una mano Hold'em en mesa de 9 asientos hasta la decisión
    del héroe: héroe (uid 1001) en el asiento 6, que es la ciega
    chica (botón 5). Tras las ciegas, todos foldean hasta el héroe
    y él iguala: la respuesta del último fold trae el consejo del
    motor Hold'em. Prueba que el modelo de 9 asientos funciona de
    punta a punta y que el consejo llega."""
    room = {"roomid": 103, "roomName": "Mesa CC 103", "blind": 10,
            "ante": 0, "seatNum": 9, "roomType": 1, "gameMode": 0,
            "roomMode": 3, "bombpotType": 0, "cycleBombpotHands": 10,
            "cycleBombpotSeconds": 0, "handsToBombpot": 7,
            "isInBombpot": False, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "minBombTimes": 2,
            "maxBombTimes": 5, "clubid": 7, "clubName": "Club Lab"}
    asientos = [{"seatid": s,
                 "player": {"uid": 1001 if s == 5 else 2000 + s,
                            "name": "Hero" if s == 6 else "J%d" % s},
                 "handChips": 5000, "destopChips": 5000,
                 "hasCard": False, "status": 0, "isEmpty": False,
                 "isInGame": True}
                for s in range(0, 9)]
    mesa = {"isPlaying": False, "actionIdx": 0, "dIdx": 4, "sbIdx": 5,
            "bbIdx": 6, "seat": asientos, "pool": [0], "stage": 1,
            "board": [], "tid": 103, "gameid": "game-cc-holdem9-001"}
    dealer = {"dealer": 4, "smallBlind": 10, "bigBlind": 20,
              "gameid": "game-cc-holdem9-001", "handsToBombpot": 7,
              "isInSquidRound": False,
              "startInfo": [{"seatid": s, "chips": 5000,
                             "isInGame": True} for s in range(0, 9)]}
    handcard = {"card1": 12, "card2": 27, "canViewHand": True,
                "isAllin": False}

    def accion(seat, action_type, chips, hand_chips=None):
        js = {"seatid": seat, "actionType": action_type, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return js

    return [
        rec("cc-901", "RoomInfo", room),
        rec("cc-902", "TableStatus", mesa),
        rec("cc-903", "DealerInfoRSP", dealer),
        rec("cc-904", "HandCardRSP", handcard),
        rec("cc-905", "RoundStartBRC",
            {"stage": 1, "board": [], "curBlind": 20, "secondBoard": []}),
        rec("cc-906", "ActionBRC", accion(5, 8, 10, 4990)),
        rec("cc-907", "ActionBRC", accion(6, 9, 20, 4980)),
        rec("cc-908", "ActionBRC", accion(7, 1, 0)),
        rec("cc-909", "ActionBRC", accion(8, 1, 0)),
        rec("cc-910", "ActionBRC", accion(0, 1, 0)),
        rec("cc-911", "ActionBRC", accion(1, 1, 0)),
        rec("cc-912", "ActionBRC", accion(2, 1, 0)),
        rec("cc-913", "ActionBRC", accion(3, 1, 0)),
        rec("cc-914", "ActionBRC", accion(4, 1, 0)),
        rec("cc-915", "ActionBRC", accion(5, 3, 10, 4980)),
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


class TestAsInt(unittest.TestCase):
    """_as_int acepta números como strings: el JSON de protobuf
    renderiza los int64 como strings ("20"), y el traductor los
    lee por todas partes (seatid, chips, roomid, bb...)."""

    def test_numeros_como_strings(self):
        self.assertEqual(_as_int("20"), 20)
        self.assertEqual(_as_int(" 101 "), 101)
        self.assertEqual(_as_int("20.0"), 20)
        self.assertEqual(_as_int("-3"), -3)

    def test_no_numericos_siguen_siendo_none(self):
        self.assertIsNone(_as_int("abc"))
        self.assertIsNone(_as_int(""))
        self.assertIsNone(_as_int("  "))
        self.assertIsNone(_as_int("20.5"))
        self.assertIsNone(_as_int(None))
        self.assertIsNone(_as_int(True))
        self.assertIsNone(_as_int(20.5))

    def test_int_y_float_entero_como_antes(self):
        self.assertEqual(_as_int(20), 20)
        self.assertEqual(_as_int(20.0), 20)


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

        # Codec explícitamente vacío: el traductor ya trae el mapa
        # confirmado por defecto, así que "sin mapa" hay que pedirlo.
        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply,
                                  card_codec=PppCardCodec())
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

    def test_bloque_torneo_sin_num_seats_no_rompe(self):
        # Regresión 2026-12-03, jugador3, torneo 15122163: el
        # bloque «tournament» se pedía sin num_seats (vía
        # _on_mtt_rank y vía _resync_snapshot con
        # snapshot_num_seats=None) y el descriptor no trae
        # 'num_seats': len(self.roster) rompía con AttributeError
        # ('CcTranslator' object has no attribute 'roster') porque
        # el atributo se llama self._roster. El paquete entero se
        # descartaba (18 veces en 5 min en vivo) y el resync no
        # reemitía el snapshot tras el cambio de mesa.
        def falso_apply(device_id, event):
            return {"ok": True, "applied": True, "table": 10,
                    "letra": "A", "table_key": 15122163}

        translator = CcTranslator(device_id="jugador3",
                                  apply=falso_apply)
        descriptor = {"format": "torneo", "variant": "PLO5",
                      "boards": 1, "sb": 40000, "bb": 80000,
                      "display_factor": 0.01}
        # Sin num_seats y roster vacío: respaldo (mesa = 6).
        bloque = translator._bloque_torneo(descriptor)
        self.assertEqual(bloque["players_remaining"], 6, bloque)
        self.assertEqual(bloque["places_paid"], 1, bloque)
        self.assertEqual(bloque["prizes_buyins"], [1.0], bloque)
        self.assertEqual(bloque["small_blind"], 40000, bloque)
        self.assertEqual(bloque["big_blind"], 80000, bloque)
        # Con roster parcial: el tamaño del roster es el respaldo.
        translator._roster = {0: {"uid": 111}, 1: {"uid": 222},
                              2: {"uid": 333}}
        bloque = translator._bloque_torneo(descriptor, None)
        self.assertEqual(bloque["players_remaining"], 3, bloque)
        # Con num_seats explícito: manda él, no el roster.
        bloque = translator._bloque_torneo(descriptor, 6)
        self.assertEqual(bloque["players_remaining"], 6, bloque)
        # Con campo real: manda el campo, no el respaldo.
        translator._campo_torneo = {"alive": 13, "paid": 5,
                                    "rank": 11}
        bloque = translator._bloque_torneo(descriptor)
        self.assertEqual(bloque["players_remaining"], 13, bloque)
        self.assertEqual(bloque["places_paid"], 5, bloque)

    def test_resync_hereda_nombres_reales_en_lugar_de_placeholder(self):
        # Regresión 2026-12-03, mesa 6, roomid 15099991: el snapshot
        # anterior trae los nombres REALES (TableStatus) y el roster
        # trae None en varios asientos (solo WinnerRSP los sembró).
        # El resync construía los asientos con el placeholder
        # «seatN» y la unión no lo reconocía como crecimiento (los
        # nombres no coinciden) → discrepancia → el roster quedaba
        # rancio y las acciones del asiento nuevo se rechazaban
        # (ASIENTO_INVALIDO). El placeholder hereda el nombre real
        # anterior del mismo asiento.
        emitidos = []

        def falso_apply(device_id, event):
            emitidos.append(event)
            return {"ok": True, "applied": True, "table": 6,
                    "letra": "A", "table_key": 15099991}

        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply)
        translator.hero_uid = 14070159
        translator.snapshot_sent = True
        translator.hand_active = False
        translator.room_info = {"roomid": 15099991}
        translator.snapshot_roomid = 15099991
        translator.snapshot_num_seats = 6
        translator.snapshot_descriptor = {
            "variant": "PLO5", "boards": 1, "format": "cash",
            "sb": 2, "bb": 4}
        # Snapshot anterior: 5 asientos con nombres REALES.
        translator.snapshot_seats = [
            {"seat": 1, "kind": "yo", "name": "pp14070159",
             "stack": 431},
            {"seat": 2, "kind": "rival", "name": "jugadorX",
             "stack": 242},
            {"seat": 3, "kind": "rival", "name": "talewa",
             "stack": 200},
            {"seat": 4, "kind": "rival", "name": "grichico",
             "stack": 239},
            {"seat": 5, "kind": "rival", "name": "jugadorY",
             "stack": 1046},
        ]
        # Roster: el nuevo («C@du») trae nombre real; tres asientos
        # solo los sembró WinnerRSP (nombre None -> placeholder).
        translator._roster = {
            0: {"uid": 14070159, "name": None, "chips": 431},
            1: {"uid": 5756663, "name": None, "chips": 242},
            2: {"uid": 3742435, "name": "talewa", "chips": 200},
            3: {"uid": 11921414, "name": "grichico", "chips": 239},
            4: {"uid": 9433999, "name": None, "chips": 1046},
            5: {"uid": 1835030, "name": "C@du", "chips": 370},
        }
        translator._asientos_levantados = set()
        translator.dealer_info = {"startInfo": [
            {"seatid": i, "chips": c, "isInGame": True}
            for i, c in enumerate([431, 242, 200, 239, 1046, 370])]}
        self.assertTrue(translator._resync_snapshot())
        self.assertEqual(len(emitidos), 1, emitidos)
        asientos = {s["seat"]: s["name"]
                    for s in emitidos[0]["seats"]}
        self.assertEqual(asientos, {
            1: "pp14070159", 2: "jugadorX", 3: "talewa",
            4: "grichico", 5: "jugadorY", 6: "C@du"}, asientos)


class TestFactorPantalla(unittest.TestCase):
    """El factor de presentación por mesa (números en pantalla).

    Factor = (RoundHint.blind / 100) / ciega chica en fichas:
    PLO5 -> 0.035 (SB 2 fichas, RoundHint 7), doble -> 0.03
    (SB 1, RoundHint 3). La ciega chica en fichas es la resuelta
    de _ciegas — RoomInfo.blind cuando es la fuente, posteos o
    cur_blind cuando el RoomInfo no llegó (vía por indicios); en
    vivo coinciden. Sin RoundHint no hay factor: el mensaje del
    consejo cae a las fichas del tráfico."""

    def test_factor_plo5_0035(self):
        self.assertAlmostEqual(display_factor(2, {"blind": 7}), 0.035)

    def test_factor_doble_003(self):
        self.assertAlmostEqual(display_factor(1, {"blind": 3}), 0.03)

    def test_sin_hint_no_hay_factor(self):
        self.assertIsNone(display_factor(2, None))
        self.assertIsNone(display_factor(2, {}))
        self.assertIsNone(display_factor(2, {"blind": None}))

    def test_sin_ciega_en_fichas_no_hay_factor(self):
        self.assertIsNone(display_factor(None, {"blind": 7}))
        self.assertIsNone(display_factor(0, {"blind": 7}))
        self.assertIsNone(display_factor(-2, {"blind": 7}))

    def test_hint_sin_blind_o_cero_no_hay_factor(self):
        self.assertIsNone(display_factor(2, {"blind": 0}))
        self.assertIsNone(display_factor(2, {"blind": "siete"}))

    def test_build_descriptor_lleva_el_factor(self):
        translator = CcTranslator(
            device_id="jugador1",
            apply=lambda *a: {"ok": True})
        translator.room_info = {
            "roomid": 101, "gameMode": 10, "blind": 2,
            "roomType": 1, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "bombpotType": 0}
        translator._round_hint = {
            "roomid": 101, "blind": 7,
            "gameMode": "GAME_MODE_PLO_5_CARDS"}
        desc = translator._build_descriptor()
        self.assertEqual(desc["sb"], 2)
        self.assertEqual(desc["bb"], 4)
        self.assertAlmostEqual(desc["display_factor"], 0.035)

    def test_build_descriptor_sin_hint_no_lleva_factor(self):
        translator = CcTranslator(
            device_id="jugador1",
            apply=lambda *a: {"ok": True})
        translator.room_info = {
            "roomid": 101, "gameMode": 10, "blind": 2,
            "roomType": 1, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "bombpotType": 0}
        desc = translator._build_descriptor()
        self.assertEqual(desc["sb"], 2)
        self.assertNotIn("display_factor", desc)


class TestMapeoPorContenido(unittest.TestCase):
    """Mapeo de PacketIds de mesa por nombre y por contenido.

    La lista completa de PacketIds sin mapeo de la tarjeta
    (packetid_sin_mapeo dominante) se decide aquí: un PacketId
    de mesa con otro nombre (alias de versión, sufijo RSP, o un
    RSP sin mapear como HandsInfoRSP) se encamina por su
    contenido, no por su nombre. El ruido (latidos, ecos,
    cartas mostradas de otro asiento) sigue descartado."""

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

    def _mano_con_alias(self, indice, packet_id, js=None):
        """La mano PLO5 legal con el registro `indice` renombrado
        (y su Json reemplazado si se pasa `js`)."""
        registros = mano_plo5_legal()
        nuevo = dict(registros[indice], PacketId=packet_id)
        if js is not None:
            nuevo["Json"] = js
        registros[indice] = nuevo
        return registros

    def _alimenta(self, translator, registros):
        for registro in registros:
            translator.feed_packet(paquete_cspacket(registro))

    def test_hands_info_rsp_emite_board_de_la_mano_viva(self):
        translator, aplicados = self._traductor()
        self._alimenta(translator, mano_plo5_legal()[:3])
        rsp = rec("rsp-1", "HandsInfoRSP", {"info": [
            {"id": "otra-mano-anterior",
             "kRound": [{"stage": 2, "card": [41, 7, 9]}]},
            {"id": "game-cc-plo5-001",
             "kRound": [{"stage": 2, "card": [41, 7, 9]},
                        {"stage": 3, "card": [11]}]},
        ]})
        translator.feed_packet(paquete_cspacket(rsp))
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("board"), 2, stats)
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual([(b["street"], b["cards"]) for b in boards],
                         [("flop", ["9s", "8h", "6c"]),
                          ("turn", ["5d"])])
        self.assertEqual(
            translator.hand_id_candidates.get("hands_info"),
            "game-cc-plo5-001")

    def test_hands_info_rsp_historial_solo_registra_candidato(self):
        translator, _ = self._traductor()
        self._alimenta(translator, mano_plo5_legal()[:3])
        rsp = rec("rsp-2", "HandsInfoRSP", {"info": [
            {"id": "otra-mano",
             "kRound": [{"stage": 2, "card": [41, 7, 9]}]},
        ]})
        translator.feed_packet(paquete_cspacket(rsp))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 2, stats)
        self.assertEqual(len(translator.untranslated), 1, stats)
        self.assertIn("historial",
                      translator.untranslated[0]["reason"])
        self.assertEqual(
            translator.hand_id_candidates.get("hands_info"),
            "otra-mano")

    def test_hands_info_rsp_sin_info_se_descarta(self):
        translator, _ = self._traductor()
        translator.feed_packet(paquete_cspacket(
            rec("rsp-3", "HandsInfoRSP", {"info": []})))
        self.assertEqual(translator.sent, 0)
        self.assertEqual(len(translator.untranslated), 1)

    def test_alias_room_info_v2_fluye_la_mano(self):
        translator, aplicados = self._traductor()
        self._alimenta(translator,
                       self._mano_con_alias(0, "RoomInfoV2"))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(aplicados[0]["variant"], "PLO5")

    def test_alias_table_status_rsp_fluye_la_mano(self):
        translator, _ = self._traductor()
        self._alimenta(translator,
                       self._mano_con_alias(1, "TableStatusRSP"))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])

    def test_alias_table_status_envuelto_en_info_fluye_la_mano(self):
        translator, _ = self._traductor()
        registros = mano_plo5_legal()
        mesa = registros[1]["Json"]
        registros[1] = dict(registros[1], PacketId="TableStatusV2",
                            Json={"info": mesa})
        self._alimenta(translator, registros)
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])

    def test_alias_dealer_info_sin_rsp_fluye_la_mano(self):
        translator, _ = self._traductor()
        self._alimenta(translator,
                       self._mano_con_alias(2, "DealerInfo"))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])

    def test_alias_hand_card_fluye_la_mano(self):
        translator, _ = self._traductor()
        self._alimenta(translator,
                       self._mano_con_alias(3, "HandCard"))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])

    def test_alias_action_rd_con_type_fluye_la_mano(self):
        translator, aplicados = self._traductor()
        registros = mano_plo5_legal()
        for i, registro in enumerate(registros):
            if registro["PacketId"] == "ActionBRC":
                js = dict(registro["Json"])
                js["type"] = js.pop("actionType")
                registros[i] = dict(registro, PacketId="ActionRD",
                                    Json=js)
        self._alimenta(translator, registros)
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(
            [(e["seat"], e["action"], e.get("amount"))
             for e in aplicados if e["type"] == "action"],
            [(1, "post", 10), (2, "post", 20), (3, "call", 20),
             (1, "call", 10), (2, "check", None), (1, "check", None),
             (2, "check", None), (3, "bet", 40), (1, "call", 40),
             (2, "fold", None), (1, "check", None),
             (3, "check", None), (1, "check", None),
             (3, "check", None)])

    def test_alias_croundrd_con_card_fluye_la_mano(self):
        translator, _ = self._traductor()
        registros = mano_plo5_legal()
        for i, registro in enumerate(registros):
            if registro["PacketId"] == "RoundStartBRC":
                js = dict(registro["Json"])
                js["card"] = js.pop("board")
                js["secondBoardCard"] = js.pop("secondBoard")
                registros[i] = dict(registro, PacketId="CRoundRD",
                                    Json=js)
        self._alimenta(translator, registros)
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(stats["sent_by_type"].get("board"), 3, stats)

    def test_alias_winner_con_winners_fluye_la_mano(self):
        translator, aplicados = self._traductor()
        registros = mano_plo5_legal()
        ultimo = registros[-1]
        registros[-1] = dict(
            ultimo, PacketId="Winner",
            Json={"winners": ultimo["Json"]["winner"]})
        self._alimenta(translator, registros)
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(aplicados[-1]["winners"], [1])

    def test_alias_hands_info_v2_emite_board(self):
        translator, aplicados = self._traductor()
        self._alimenta(translator, mano_plo5_legal()[:3])
        translator.feed_packet(paquete_cspacket(rec(
            "hi-1", "HandsInfoV2",
            {"id": "game-cc-plo5-001",
             "kRound": [{"stage": 2, "card": [41, 7, 9]}]})))
        stats = translator.stats()
        self.assertEqual(stats["sent"], 3, stats)
        self.assertEqual(aplicados[-1]["type"], "board")
        self.assertEqual(aplicados[-1]["cards"], ["9s", "8h", "6c"])

    def test_alias_ante_emite_posteos(self):
        translator, aplicados = self._traductor()
        self._alimenta(translator, mano_plo5_legal()[:3])
        translator.feed_packet(paquete_cspacket(rec(
            "ante-1", "Ante",
            {"info": [{"seatid": 0, "ante": 5},
                      {"seatid": 1, "ante": 5}]})))
        stats = translator.stats()
        # snapshot + hand_start + post del asiento 2 (contrato); el
        # post del héroe (seatid 0 -> asiento 1) queda retenido sin
        # hero_cards.
        self.assertEqual(stats["sent"], 3, stats)
        self.assertEqual(
            [(e["seat"], e["action"], e.get("amount"))
             for e in aplicados if e["type"] == "action"],
            [(2, "post", 5)])
        self.assertEqual(len(translator.pending_hero_actions), 1)

    def test_alias_bomb_pot_marca_la_mano(self):
        translator, _ = self._traductor()
        translator.feed_packet(paquete_cspacket(rec(
            "bomb-1", "BombPotStart",
            {"bombpotTimes": 2,
             "handCard": {"card1": 12, "card2": 27,
                          "canViewHand": True},
             "actions": []})))
        self.assertEqual(translator.pending_hand_kind, "bomba")
        self.assertIsNotNone(translator.pending_bomb)
        self.assertEqual(translator.sent, 0)
        self.assertEqual(translator.untranslated, [])

    def test_ruido_y_eco_no_los_toca_el_fallback(self):
        translator, _ = self._traductor()
        # Latido sin campos de mesa: descarte explícito 'latido'
        # (plegado de la captura 120 s: Json {} vacío), no sin mapeo.
        translator.feed_packet(paquete_cspacket(
            rec("hb-1", "HeartBeatRSP", {"ts": 123456})))
        # Eco ClientToServer con forma de acción completa: sigue
        # siendo eco, el fallback ni se intenta.
        translator.feed_packet(paquete_cspacket(rec(
            "eco-1", "ActionRD",
            {"seatid": 2, "type": 7, "chips": 40},
            direction="ClientToServer")))
        # Solo roomid, sin seatNum ni gameMode: sigue sin mapeo
        # (igual que el PokerBrosRoomInfo del test existente).
        translator.feed_packet(paquete_cspacket(
            rec("x-3", "RoomInfoV2", {"roomid": 9})))
        # Carta mostrada de otro asiento (ShowMyCardBRC con seatid):
        # no es hero_cards; tiene motivo explícito (vivo 2026-12-02/03).
        translator.feed_packet(paquete_cspacket(rec(
            "show-1", "ShowMyCardBRC",
            {"seatid": 2, "card1": 12, "card2": 27})))
        self.assertEqual(translator.sent, 0)
        self.assertEqual(len(translator.untranslated), 4)
        motivos = translator.stats()["descartados_por_motivo"]
        self.assertEqual(motivos.get("packetid_sin_mapeo"), 1, motivos)
        self.assertEqual(motivos.get("otro"), 1, motivos)
        self.assertEqual(motivos.get("latido"), 1, motivos)
        self.assertEqual(motivos.get("eco_cliente_servidor"), 1, motivos)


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
        # Cada motivo de retención se imprime una sola vez (una
        # clave _log_once por pieza que falta y por héroe), aunque
        # lleguen más registros retenidos.
        self.assertEqual(texto.count("falta TableStatus"), 1, texto)
        self.assertEqual(texto.count("falta DealerInfoRSP"), 1, texto)
        self.assertEqual(texto.count("hero_uid no resuelto"), 1, texto)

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

        def set_variant(tid, variant):
            s = TableStore(self.tables_path)
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant,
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

    def test_factor_pantalla_viaja_del_snapshot_al_consejo(self):
        # Mano PLO5 completa con RoundHint antes del DealerInfo:
        # RoomInfo.blind=10 fichas y RoundHint.blind=35 -> factor
        # (35/100)/10 = 0.035. El snapshot lo declara, el feed lo
        # guarda en la mesa y cada consejo enviado por el CC lo
        # lleva en su decisión (el puente lo usa solo para el
        # message; el amount sigue en fichas del tráfico).
        registros = mano_plo5_legal()
        registros.insert(2, rec(
            "cc-002b", "RoundHintMultipleTableRSP",
            {"roomid": 101, "room_name": "Mesa CC 101", "blind": 35,
             "seat_num": 6, "room_type": "OMAHA_ROOM",
             "game_mode": "GAME_MODE_PLO_5_CARDS_CALLTIME"}))
        for registro in registros:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        mesa = self._tabla_por_huella("101")
        self.assertIsNotNone(mesa)
        tid = int(mesa["id"])
        self.assertAlmostEqual(self._feed.display_factor(tid), 0.035)
        self.assertAlmostEqual(
            self._feed.status(tid)["descriptor"]["display_factor"],
            0.035)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertAlmostEqual(decision["display_factor"], 0.035)

    def test_snapshot_por_indicios_vivo_aceptado_por_receptor(self):
        # Vivo 2026-12-02/03, mesa 15084276, SIN RoomInfo ni
        # TableStatus (re-entrada: el camino limpio no existe):
        # la mano 2 se abre por indicios y el receptor real la
        # acepta — el asiento 0 ya no aparece (contrato 1-based) y
        # el button sale del DealerInfoRSP completo (dealer=3).
        # Con el codec confirmado, las hero_cards de la mano 2
        # (Jc6h6d4c3c) fluyen y, tras los posteos, el cerebro
        # aconseja al héroe (UTG, asiento 1).
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid = "261202202334-15084276-0000471-1"
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(
                          [560, 134, 5244, 3690, 536, 5154])]
        secuencia = [
            rec("e0-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("e0-win", "WinnerRSP",
                {"winner": [],
                 "current_profit": [
                     {"seatid": 0, "uid": 1001,
                      "current_profit": -7040},
                     {"seatid": 1, "uid": 1002,
                      "current_profit": -366},
                     {"seatid": 2, "uid": 1003,
                      "current_profit": 3144},
                     {"seatid": 3, "uid": 1004,
                      "current_profit": 2690},
                     {"seatid": 4, "uid": 1005,
                      "current_profit": -464},
                     {"seatid": 5, "uid": 1006,
                      "current_profit": 4154}]}),
            rec("e1-dealer-parcial", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False}),
            rec("e1-dealer", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("e1-hint", "RoundHintMultipleTableRSP",
                {"roomtype": 24, "blind": 7, "ante": 0,
                 "roomid": 15084276, "room_name": "PLO5 100BB",
                 "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                 "room_type": "OMAHA_ROOM",
                 "game_mode": "GAME_MODE_PLO_5_CARDS"}),
            rec("e1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("e1-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            rec("e1-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 534}),
            rec("e1-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 5150}),
            rec("e1-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
        ]
        for registro in secuencia:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        self.assertEqual(stats["letra"], "A")
        self.assertTrue(stats["mesa_creada"])
        mesa = self._tabla_por_huella("15084276")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO5")
        self.assertEqual(mesa["big_blind"], 4.0)
        self.assertEqual(mesa["num_seats"], 6)
        # El consejo volvió por el CC como SCAction al jugador1.
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_torneo_plo5_fotos_jugador3_crea_mesa_y_aconseja(self):
        # Vivo 2026-12-03, torneo MTT PLO5 PKO, mesa 15104247,
        # jugador3 (héroe uid 1001 en la prueba, seatid 5 =
        # asiento 6 del contrato). RoomInfo (EnterRoomRSP campo 6)
        # NO existe en torneos: la mesa se arma SOLO por indicios
        # (RoundHint + DealerInfoRSP + HandCardRSP + posteos).
        # ANTES del arreglo no había mesa ni consejo: la variante
        # «GAME_MODE_SNOWBALL_HUNTER_5_CARDS» no se conocía y el
        # snapshot quedaba retenido («variante no conocida»).
        # Foto1 (nivel 12, ciegas 100000/200000, héroe BB):
        # to_call 0 -> CHECK. Foto2 (nivel 13, ciegas
        # 120000/240000, héroe SB, bote 360000 = 3.600 en
        # pantalla, to_call 120000 = 1.200): el consejo es pagar
        # 1.200. Factor de pantalla del torneo 0.01 (distinto
        # del cash 0.035).
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        # Sims de producción (300): la mano de la foto2 es
        # limítrofe (equity real ~0.55, umbral de subida 0.575) y
        # con los 50 sims del resto de la clase el ruido Monte
        # Carlo la voltea a RAISE (equity estimada 0.61); con 300
        # la equity converge a ~0.53 y el consejo es CALL, como en
        # producción.
        self._feed._advice_sims = 300
        stacks = [3100000, 2500000, 1800000, 4200000, 2200000,
                  2930000]
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(stacks)]
        profit = [{"seatid": i,
                   "uid": 1001 if i == 5 else 1002 + i,
                   "current_profit": 0} for i in range(6)]

        def hint(blind):
            return {"roomtype": 27, "blind": blind, "ante": 0,
                    "roomid": 15104247,
                    "room_name": "MTT PLO5 PKO",
                    "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                    "room_type": "OMAHA_MTT_ROOM",
                    "game_mode": "GAME_MODE_SNOWBALL_HUNTER_5_CARDS"}

        def dealer(gameid, d, sb, bb, info):
            return {"start_info": [dict(s) for s in info],
                    "gameid": gameid, "is_in_squid_round": False,
                    "dealer": d, "small_blind": sb, "big_blind": bb}

        def post(seat, tipo, chips):
            return {"seatid": seat, "actionType": tipo,
                    "chips": chips}

        def fold(seat):
            return {"seatid": seat, "actionType": 1, "chips": 0}

        def call(seat, chips):
            return {"seatid": seat, "actionType": 3, "chips": chips}

        def notify(seat, to_call):
            return {"seatid": seat, "call_need_chips": to_call,
                    "min_chipin": 240000 if to_call else 0,
                    "max_chipin": 2930000}

        # Entrada al torneo: descriptor (MttInfoRSP), campo
        # (MttMyRankInfoBRC) y nivel (BlindStatusBRC) antes de la
        # primera mano.
        entrada = [
            rec("t0-info", "MttInfoRSP",
                {"sng_info": {
                    "game_mode": "GAME_MODE_SNOWBALL_HUNTER_5_CARDS",
                    "room_type": "OMAHA_MTT_ROOM", "blind": 100000,
                    "seat_num": 6,
                    "reward_mode": "MTT_TOP_HEAVY"}}),
            rec("t0-rank", "MttMyRankInfoBRC",
                {"alive_player_num": 48, "itm_player_num": 20,
                 "rank": 44}),
            rec("t0-blind", "BlindStatusBRC",
                {"current_blind_level": 12, "next_blind": 120000,
                 "time": 600, "cur_blind": 100000}),
            rec("t0-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
        ]
        # Foto1: héroe BB (seatid 5). Todos foldean salvo la SB,
        # que completa a la BB; el héroe tiene to_call 0.
        foto1 = [
            rec("t1-dealer", "DealerInfoRSP",
                dealer("torneo-15104247-mano1", 3, 4, 5, start_info)),
            rec("t1-hint", "RoundHintMultipleTableRSP", hint(100000)),
            rec("t1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 100000}),
            rec("t1-hc", "HandCardRSP",
                {"card1": 269, "card2": 780, "card3": 779,
                 "card4": 778, "card5": 770, "canViewHand": True}),
            rec("t1-sb", "ActionBRC", post(4, 8, 100000)),
            rec("t1-bb", "ActionBRC", post(5, 9, 200000)),
            rec("t1-f0", "ActionBRC", fold(0)),
            rec("t1-f1", "ActionBRC", fold(1)),
            rec("t1-f2", "ActionBRC", fold(2)),
            rec("t1-f3", "ActionBRC", fold(3)),
            rec("t1-c4", "ActionBRC", call(4, 100000)),
            rec("t1-notify", "ActionNotifyBRC", notify(5, 0)),
            # Cierra la mano 1 (la BB se lleva el bote de 400000):
            # la fase vuelve a idle y la subida de nivel llega
            # entre manos, como en el juego real.
            rec("t1-cierre", "WinnerRSP",
                {"winner": [{"seatid": 5, "uid": 1001,
                            "chips": 400000}],
                 "current_profit": profit}),
        ]
        for registro in entrada + foto1:
            feed_server._cc_ingest_packet(
                "jugador3", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador3"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        self.assertEqual(stats["letra"], "A")
        self.assertTrue(stats["mesa_creada"])
        mesa = self._tabla_por_huella("15104247")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO5")
        self.assertEqual(mesa["big_blind"], 200000.0)
        self.assertEqual(mesa["num_seats"], 6)
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["descriptor"]["format"], "torneo")
        self.assertAlmostEqual(
            estado["descriptor"]["display_factor"], 0.01)
        bloque = estado["tournament"]
        self.assertIsNotNone(bloque, estado)
        self.assertEqual(bloque["players_remaining"], 48)
        self.assertEqual(bloque["places_paid"], 20)
        self.assertEqual(bloque["prizes_buyins"], [1.0])
        self.assertEqual(bloque["level"], 12)
        # El consejo de la foto1 llegó por el CC como SCAction:
        # pasar es gratis (to_call 0) -> CHECK. Y es el ÚNICO
        # consejo de la mano: el transitorio del posteo de la SB
        # (turno de la BB antes de postear) NO aconseja — el
        # posteo es forzado y el cerebro foldeaba ahí la ciega.
        self.assertEqual(len(self.bridge.sent), 1, self.bridge.sent)
        foto1_consejos = [d for _, d in self.bridge.sent]
        self.assertEqual(foto1_consejos[-1]["action"], "CHECK",
                         foto1_consejos)
        self.assertEqual(foto1_consejos[-1]["amount"], 0.0)

        # Foto2: sube el nivel a 13 (ciegas 120000/240000) y
        # llega la mano 2 con el héroe de SB (seatid 5). Todos
        # foldean; el bote es solo SB+BB = 360000 (3.600 en
        # pantalla) y el héroe tiene que pagar 120000 (1.200).
        stacks2 = [3100000, 2500000, 1800000, 4200000, 2000000,
                   3130000]
        start_info2 = [{"seatid": i, "chips": chips,
                        "isInGame": True}
                       for i, chips in enumerate(stacks2)]
        foto2 = [
            rec("t2-blind", "BlindStatusBRC",
                {"current_blind_level": 13, "next_blind": 150000,
                 "time": 600, "cur_blind": 120000}),
            rec("t2-dealer", "DealerInfoRSP",
                dealer("torneo-15104247-mano2", 4, 5, 0,
                       start_info2)),
            rec("t2-hint", "RoundHintMultipleTableRSP", hint(120000)),
            rec("t2-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 120000}),
            rec("t2-hc", "HandCardRSP",
                {"card1": 526, "card2": 268, "card3": 778,
                 "card4": 265, "card5": 772, "canViewHand": True}),
            rec("t2-sb", "ActionBRC", post(5, 8, 120000)),
            rec("t2-bb", "ActionBRC", post(0, 9, 240000)),
            rec("t2-f1", "ActionBRC", fold(1)),
            rec("t2-f2", "ActionBRC", fold(2)),
            rec("t2-f3", "ActionBRC", fold(3)),
            rec("t2-f4", "ActionBRC", fold(4)),
            rec("t2-notify", "ActionNotifyBRC", notify(5, 120000)),
        ]
        for registro in foto2:
            feed_server._cc_ingest_packet(
                "jugador3", paquete_cspacket(registro))
        stats = translator.stats()
        # El cambio de nivel reemitió el snapshot (2 en total) con
        # las ciegas nuevas; la mesa quedó en 240000.
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        mesa = self._tabla_por_huella("15104247")
        self.assertEqual(mesa["big_blind"], 240000.0)
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["tournament"]["level"], 13)
        self.assertEqual(estado["tournament"]["big_blind"], 240000)
        # El consejo de la foto2: pagar 120000 (1.200 en pantalla).
        self.assertEqual(len(self.bridge.sent), 2,
                         self.bridge.sent)
        consejo2 = self.bridge.sent[-1][1]
        self.assertEqual(consejo2["action"], "CALL", consejo2)
        self.assertEqual(consejo2["amount"], 120000.0, consejo2)
        self.assertAlmostEqual(consejo2["display_factor"], 0.01)
        self.assertAlmostEqual(
            consejo2["amount"] * consejo2["display_factor"], 1200.0)

    def test_torneo_holdem_crea_mesa_y_aconseja(self):
        # Torneo MTT Hold'em (Texas Hold'em), mesa de 9 asientos.
        # RoomInfo (EnterRoomRSP campo 6) NO existe en torneos: la
        # mesa se arma SOLO por indicios (MttInfoRSP + RoundHint +
        # DealerInfoRSP + HandCardRSP + posteos), como el MTT PLO5
        # de jugador3. La variante llega como game_mode con NLH
        # («GAME_MODE_NLH_MTT» -> HOLDEM) y el formato como
        # room_type «MTT_ROOM» (roomtype 2) -> «torneo». La mano:
        # nivel 9, ciegas 50000/100000 (500/1000 en pantalla, factor
        # 0.01), héroe (uid 1001) en seatid 5 = asiento 6, SB con
        # AA (Ac 526 + As 1038), stack 14 BB. Todos foldean hasta
        # el héroe, que tiene que pagar 50000 para igualar la BB.
        # El consejo debe fluir por el motor Hold'em CON la capa
        # ICM (puerta_icm_holdem): la explicación trae el bloque
        # «tournament» y el SCAction llega al puente.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._feed._advice_sims = 300
        stacks = [1500000, 1200000, 900000, 2000000, 1100000,
                  1400000, 800000, 1700000, 1000000]
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(stacks)]
        profit = [{"seatid": i,
                   "uid": 1001 if i == 5 else 1002 + i,
                   "current_profit": 0} for i in range(9)]

        def hint(blind):
            return {"roomtype": 2, "blind": blind, "ante": 0,
                    "roomid": 15109999,
                    "room_name": "MTT Holdem",
                    "seat_num": 9, "room_mode": "ROOM_MODE_CLUB",
                    "room_type": "MTT_ROOM",
                    "game_mode": "GAME_MODE_NLH_MTT"}

        def dealer(gameid, d, sb, bb, info):
            return {"start_info": [dict(x) for x in info],
                    "gameid": gameid, "is_in_squid_round": False,
                    "dealer": d, "small_blind": sb, "big_blind": bb}

        def post(seat, tipo, chips):
            return {"seatid": seat, "actionType": tipo,
                    "chips": chips}

        def fold(seat):
            return {"seatid": seat, "actionType": 1, "chips": 0}

        def notify(seat, to_call):
            return {"seatid": seat, "call_need_chips": to_call,
                    "min_chipin": 100000 if to_call else 0,
                    "max_chipin": 1400000}

        entrada = [
            rec("h0-info", "MttInfoRSP",
                {"sng_info": {
                    "game_mode": "GAME_MODE_NLH_MTT",
                    "room_type": "MTT_ROOM", "blind": 50000,
                    "seat_num": 9,
                    "reward_mode": "MTT_TOP_HEAVY"}}),
            rec("h0-rank", "MttMyRankInfoBRC",
                {"alive_player_num": 48, "itm_player_num": 20,
                 "rank": 44}),
            rec("h0-blind", "BlindStatusBRC",
                {"current_blind_level": 9, "next_blind": 60000,
                 "time": 600, "cur_blind": 50000}),
            rec("h0-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
        ]
        mano = [
            rec("h1-dealer", "DealerInfoRSP",
                dealer("torneo-15109999-mano1", 4, 5, 6,
                       start_info)),
            rec("h1-hint", "RoundHintMultipleTableRSP", hint(50000)),
            rec("h1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 50000}),
            rec("h1-hc", "HandCardRSP",
                {"card1": 526, "card2": 1038, "canViewHand": True}),
            rec("h1-sb", "ActionBRC", post(5, 8, 50000)),
            rec("h1-bb", "ActionBRC", post(6, 9, 100000)),
            rec("h1-f7", "ActionBRC", fold(7)),
            rec("h1-f8", "ActionBRC", fold(8)),
            rec("h1-f0", "ActionBRC", fold(0)),
            rec("h1-f1", "ActionBRC", fold(1)),
            rec("h1-f2", "ActionBRC", fold(2)),
            rec("h1-f3", "ActionBRC", fold(3)),
            rec("h1-f4", "ActionBRC", fold(4)),
            rec("h1-notify", "ActionNotifyBRC", notify(5, 50000)),
        ]
        for registro in entrada + mano:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        self.assertEqual(stats["letra"], "A")
        self.assertTrue(stats["mesa_creada"])
        mesa = self._tabla_por_huella("15109999")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "HOLDEM")
        self.assertEqual(mesa["big_blind"], 100000.0)
        self.assertEqual(mesa["num_seats"], 9)
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["descriptor"]["format"], "torneo")
        self.assertAlmostEqual(
            estado["descriptor"]["display_factor"], 0.01)
        bloque = estado["tournament"]
        self.assertIsNotNone(bloque, estado)
        self.assertEqual(bloque["players_remaining"], 48)
        self.assertEqual(bloque["places_paid"], 20)
        self.assertEqual(bloque["prizes_buyins"], [1.0])
        self.assertEqual(bloque["level"], 9)
        # El consejo llegó por el CC como SCAction, con la capa
        # ICM (la explicación trae «tournament» con su tier) y
        # con AA preflop el héroe NO foldea pagando media ciega.
        self.assertTrue(self.bridge.sent, self.bridge.sent)
        consejo = self.bridge.sent[-1][1]
        self.assertEqual(consejo["action"] in ("RAISE", "CALL"), True,
                         consejo)
        self.assertGreaterEqual(consejo["amount"], 50000.0, consejo)
        self.assertAlmostEqual(consejo["display_factor"], 0.01)
        # La explicación del consejo trae la capa de torneo: la
        # puerta ICM corrió (tier + stack del héroe en BB).
        info_torneo = consejo.get("explanation", {}).get("tournament")
        self.assertIsNotNone(info_torneo, consejo)
        self.assertIn(info_torneo.get("tier"),
                      ("normal", "empuje", "desesperación"),
                      info_torneo)
        self.assertEqual(info_torneo.get("contexto"), "declarado",
                         info_torneo)

    def test_torneo_holdem_mtt_entity_se_detecta_por_room_type(self):
        # El game_mode genérico de torneo de PPP es
        # «GAME_MODE_MTT_ENTITY» (numérico 17): NO trae NLH ni
        # HOLD, así que por game_mode solo no se sabe si es
        # Hold'em u Omaha. Lo que lo distingue es el room_type:
        # «MTT_ROOM» (sin OMAHA) es un torneo de Hold'em, mientras
        # que «OMAHA_MTT_ROOM» es de Omaha. El traductor debe
        # inferir HOLDEM del room_type cuando el game_mode es el
        # genérico de torneo. Misma mano que el test anterior
        # (héroe SB con AA), solo cambia el game_mode.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._feed._advice_sims = 300
        stacks = [1500000, 1200000, 900000, 2000000, 1100000,
                  1400000, 800000, 1700000, 1000000]
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(stacks)]
        profit = [{"seatid": i,
                   "uid": 1001 if i == 5 else 1002 + i,
                   "current_profit": 0} for i in range(9)]

        def hint(blind):
            return {"roomtype": 2, "blind": blind, "ante": 0,
                    "roomid": 15109998,
                    "room_name": "MTT Holdem",
                    "seat_num": 9, "room_mode": "ROOM_MODE_CLUB",
                    "room_type": "MTT_ROOM",
                    "game_mode": "GAME_MODE_MTT_ENTITY"}

        def dealer(gameid, d, sb, bb, info):
            return {"start_info": [dict(x) for x in info],
                    "gameid": gameid, "is_in_squid_round": False,
                    "dealer": d, "small_blind": sb, "big_blind": bb}

        def post(seat, tipo, chips):
            return {"seatid": seat, "actionType": tipo,
                    "chips": chips}

        def fold(seat):
            return {"seatid": seat, "actionType": 1, "chips": 0}

        def notify(seat, to_call):
            return {"seatid": seat, "call_need_chips": to_call,
                    "min_chipin": 100000 if to_call else 0,
                    "max_chipin": 1400000}

        entrada = [
            rec("e0-info", "MttInfoRSP",
                {"sng_info": {
                    "game_mode": "GAME_MODE_MTT_ENTITY",
                    "room_type": "MTT_ROOM", "blind": 50000,
                    "seat_num": 9,
                    "reward_mode": "MTT_TOP_HEAVY"}}),
            rec("e0-rank", "MttMyRankInfoBRC",
                {"alive_player_num": 48, "itm_player_num": 20,
                 "rank": 44}),
            rec("e0-blind", "BlindStatusBRC",
                {"current_blind_level": 9, "next_blind": 60000,
                 "time": 600, "cur_blind": 50000}),
            rec("e0-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
        ]
        mano = [
            rec("e1-dealer", "DealerInfoRSP",
                dealer("torneo-15109998-mano1", 4, 5, 6,
                       start_info)),
            rec("e1-hint", "RoundHintMultipleTableRSP", hint(50000)),
            rec("e1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 50000}),
            rec("e1-hc", "HandCardRSP",
                {"card1": 526, "card2": 1038, "canViewHand": True}),
            rec("e1-sb", "ActionBRC", post(5, 8, 50000)),
            rec("e1-bb", "ActionBRC", post(6, 9, 100000)),
            rec("e1-f7", "ActionBRC", fold(7)),
            rec("e1-f8", "ActionBRC", fold(8)),
            rec("e1-f0", "ActionBRC", fold(0)),
            rec("e1-f1", "ActionBRC", fold(1)),
            rec("e1-f2", "ActionBRC", fold(2)),
            rec("e1-f3", "ActionBRC", fold(3)),
            rec("e1-f4", "ActionBRC", fold(4)),
            rec("e1-notify", "ActionNotifyBRC", notify(5, 50000)),
        ]
        for registro in entrada + mano:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["letra"], "A")
        mesa = self._tabla_por_huella("15109998")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "HOLDEM")
        self.assertEqual(mesa["num_seats"], 9)
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["descriptor"]["format"], "torneo")
        self.assertTrue(self.bridge.sent, self.bridge.sent)
        consejo = self.bridge.sent[-1][1]
        self.assertEqual(consejo["action"] in ("RAISE", "CALL"), True,
                         consejo)
        self.assertIsNotNone(
            consejo.get("explanation", {}).get("tournament"), consejo)

    def test_torneo_omaha_mtt_entity_no_se_confunde_con_holdem(self):
        # Contrapeso del fallback: con room_type «OMAHA_MTT_ROOM»
        # y game_mode genérico «GAME_MODE_MTT_ENTITY» NO se infiere
        # HOLDEM (es Omaha, pero no se sabe si PLO5 o PLO6). El
        # snapshot queda retenido («variante no conocida») y no se
        # crea mesa ni se aconseja: mejor no aconsejar que aconsejar
        # con la variante equivocada.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        stacks = [1500000, 1200000, 900000, 2000000, 1100000,
                  1400000]
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(stacks)]
        profit = [{"seatid": i,
                   "uid": 1001 if i == 5 else 1002 + i,
                   "current_profit": 0} for i in range(6)]

        def hint(blind):
            return {"roomtype": 27, "blind": blind, "ante": 0,
                    "roomid": 15109997,
                    "room_name": "MTT Omaha",
                    "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                    "room_type": "OMAHA_MTT_ROOM",
                    "game_mode": "GAME_MODE_MTT_ENTITY"}

        entrada = [
            rec("o0-info", "MttInfoRSP",
                {"sng_info": {
                    "game_mode": "GAME_MODE_MTT_ENTITY",
                    "room_type": "OMAHA_MTT_ROOM", "blind": 50000,
                    "seat_num": 6,
                    "reward_mode": "MTT_TOP_HEAVY"}}),
            rec("o0-rank", "MttMyRankInfoBRC",
                {"alive_player_num": 48, "itm_player_num": 20,
                 "rank": 44}),
            rec("o0-blind", "BlindStatusBRC",
                {"current_blind_level": 9, "next_blind": 60000,
                 "time": 600, "cur_blind": 50000}),
            rec("o0-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
        ]
        mano = [
            rec("o1-dealer", "DealerInfoRSP",
                {"start_info": [dict(x) for x in start_info],
                 "gameid": "torneo-15109997-mano1",
                 "is_in_squid_round": False,
                 "dealer": 4, "small_blind": 50000,
                 "big_blind": 100000}),
            rec("o1-hint", "RoundHintMultipleTableRSP", hint(50000)),
            rec("o1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 50000}),
        ]
        for registro in entrada + mano:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), None,
                         stats)
        self.assertFalse(stats["mesa_creada"])
        self.assertIsNone(self._tabla_por_huella("15109997"))
        self.assertEqual(self.bridge.sent, [])

    def test_torneo_rebuy_cambio_mesa_sigue_aconsejando(self):
        # Vivo 2026-12-03, jugador3, torneo MTT PLO5 PKO roomid
        # 15122163, mesa 10, letra A, buy-in 35. Mano #170 (foto):
        # 4 asientos, héroe seatid 0 (K♦ 8♣ 6♠ 5♦ 4♣), bote 4,000,
        # Call 2,000 en pantalla; el cerebro aconseja y el héroe
        # pierde todo y recompra. El torneo lo mueve de mesa: héroe
        # a seatid 4, 6 asientos, mano #176, MISMO roomid.
        # ANTES del arreglo, _bloque_torneo se llamaba sin num_seats
        # (vía _on_mtt_rank y vía _resync_snapshot con
        # snapshot_num_seats=None) y el descriptor no trae
        # 'num_seats': len(self.roster) rompía con AttributeError y
        # el paquete entero se descartaba. Sin resync, el receptor
        # seguía con los 4 asientos viejos: la acción del asiento 5
        # se rechazaba ASIENTO_INVALIDO, las cartas del héroe no
        # llegaban (CARTAS_HEROE_AUSENTES) y el turno se
        # desincronizaba (FUERA_DE_TURNO). Cero consejos desde el
        # all-in de la mano #170 (18 AttributeError en 5 min).
        # DESPUÉS: el resync reemite el snapshot con el roster
        # nuevo, las hero_cards llegan y el héroe recibe consejo
        # en la mano #176.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._feed._advice_sims = 300
        hero = 1001

        def hint(blind):
            return {"roomtype": 27, "blind": blind, "ante": 0,
                    "roomid": 15122163,
                    "room_name": "MTT PLO5 PKO",
                    "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                    "room_type": "OMAHA_MTT_ROOM",
                    "game_mode": "GAME_MODE_SNOWBALL_HUNTER_5_CARDS"}

        def dealer(gameid, d, sb, bb, info):
            return {"start_info": [dict(s) for s in info],
                    "gameid": gameid, "is_in_squid_round": False,
                    "dealer": d, "small_blind": sb, "big_blind": bb}

        def post(seat, tipo, chips):
            return {"seatid": seat, "actionType": tipo,
                    "chips": chips}

        def fold(seat):
            return {"seatid": seat, "actionType": 1, "chips": 0}

        def bet(seat, chips):
            return {"seatid": seat, "actionType": 7, "chips": chips}

        def notify(seat, to_call):
            return {"seatid": seat, "call_need_chips": to_call,
                    "min_chipin": 160000 if to_call else 0,
                    "max_chipin": 4800000}

        def sitdown(seat, uid, name):
            return {"seatid": seat,
                    "brief": {"uid": uid, "name": name}}

        # Entrada al torneo + roster de la mano #170 (4 asientos,
        # con nombres reales: sin ellos el cambio de elenco pasa
        # por crecimiento y la prueba no reproduce el vivo).
        entrada = [
            rec("u0-info", "MttInfoRSP",
                {"sng_info": {
                    "game_mode": "GAME_MODE_SNOWBALL_HUNTER_5_CARDS",
                    "room_type": "OMAHA_MTT_ROOM", "blind": 40000,
                    "seat_num": 6,
                    "reward_mode": "MTT_TOP_HEAVY"}}),
            rec("u0-rank", "MttMyRankInfoBRC",
                {"alive_player_num": 13, "itm_player_num": 5,
                 "rank": 11}),
            rec("u0-blind", "BlindStatusBRC",
                {"current_blind_level": 8, "next_blind": 50000,
                 "time": 349, "cur_blind": 40000}),
            rec("u0-s0", "SitDownBRC",
                sitdown(0, hero, "pp14070302")),
            rec("u0-s1", "SitDownBRC",
                sitdown(1, 1002, "el gato BV")),
            rec("u0-s2", "SitDownBRC",
                sitdown(2, 1003, "RNAAAA")),
            rec("u0-s3", "SitDownBRC",
                sitdown(3, 1004, "PARABELLUM")),
            rec("u0-win", "WinnerRSP",
                {"winner": [],
                 "current_profit": [
                     {"seatid": i,
                      "uid": hero if i == 0 else 1002 + i - 1,
                      "current_profit": 0} for i in range(4)]}),
        ]
        # Mano #170 (foto): héroe BB (seatid 0, K♦ 8♣ 6♠ 5♦ 4♣),
        # el gato apuesta 280000 (2,800); el héroe enfrenta 200000
        # (2,000 en pantalla).
        info170 = [{"seatid": i, "chips": chips, "isInGame": True}
                   for i, chips in enumerate(
                       [2000000, 3706000, 15129500, 20730000])]
        mano170 = [
            rec("u1-dealer", "DealerInfoRSP",
                dealer("261203200925-15122163-0000170-1", 2, 3, 0,
                       info170)),
            rec("u1-hint", "RoundHintMultipleTableRSP", hint(40000)),
            rec("u1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 40000}),
            rec("u1-hc", "HandCardRSP",
                {"card1": 269, "card2": 520, "card3": 1030,
                 "card4": 261, "card5": 516, "canViewHand": True}),
            rec("u1-sb", "ActionBRC", post(3, 8, 40000)),
            rec("u1-bb", "ActionBRC", post(0, 9, 80000)),
            rec("u1-bet", "ActionBRC", bet(1, 280000)),
            rec("u1-f2", "ActionBRC", fold(2)),
            rec("u1-f3", "ActionBRC", fold(3)),
            rec("u1-notify", "ActionNotifyBRC", notify(0, 200000)),
            rec("u1-cierre", "WinnerRSP",
                {"winner": [{"seatid": 1, "uid": 1002,
                            "chips": 400000}],
                 "current_profit": [
                     {"seatid": i,
                      "uid": hero if i == 0 else 1002 + i - 1,
                      "current_profit": 0} for i in range(4)]}),
        ]
        for registro in entrada + mano170:
            feed_server._cc_ingest_packet(
                "jugador3", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador3"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        self.assertEqual(stats["letra"], "A")
        self.assertTrue(stats["mesa_creada"])
        mesa = self._tabla_por_huella("15122163")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO5")
        self.assertEqual(mesa["big_blind"], 80000.0)
        consejos170 = len(self.bridge.sent)
        self.assertGreaterEqual(consejos170, 1, self.bridge.sent)
        # El campo llega también DESPUÉS del snapshot (vivo: varias
        # veces por mano): antes del arreglo, _on_mtt_rank rompía
        # con AttributeError ('roster') y el paquete se descartaba.
        feed_server._cc_ingest_packet(
            "jugador3", paquete_cspacket(
                rec("u1-rank", "MttMyRankInfoBRC",
                    {"alive_player_num": 13, "itm_player_num": 5,
                     "rank": 11})))
        # Recompra + cambio de mesa: héroe a seatid 4, 6 asientos,
        # nombres nuevos (el elenco cambió entero, mismo roomid).
        feed_server._cc_ingest_packet(
            "jugador3", paquete_cspacket(
                rec("u2-rebuy", "RebuyNotifyRSP",
                    {"left_time": 60, "seatid": 4})))
        for seat, uid, name in (
                (0, 2001, "jugadorA"), (1, 2002, "jugadorB"),
                (2, 2003, "jugadorC"), (3, 2004, "jugadorD"),
                (4, hero, "pp14070302"), (5, 2005, "RNAAAA")):
            feed_server._cc_ingest_packet(
                "jugador3", paquete_cspacket(
                    rec("u2-s%d" % seat, "SitDownBRC",
                        sitdown(seat, uid, name))))
        feed_server._cc_ingest_packet(
            "jugador3", paquete_cspacket(
                rec("u2-win", "WinnerRSP",
                    {"winner": [],
                     "current_profit": [
                         {"seatid": i,
                          "uid": (hero if i == 4 else 2001 + i
                                  if i < 4 else 2005),
                          "current_profit": 0}
                         for i in range(6)]})))
        # Mano #176: héroe seatid 4 (asiento 5 del contrato),
        # A♣ A♦ K♠ Q♣ 5♥; ciega chica 2, grande 3, el héroe es UTG
        # y enfrenta la BB (80000 = 800 en pantalla).
        info176 = [{"seatid": i, "chips": chips, "isInGame": True}
                   for i, chips in enumerate(
                       [17197000, 5190000, 2372500, 14293200,
                        4800000, 21155500])]
        mano176 = [
            rec("u3-dealer", "DealerInfoRSP",
                dealer("261203200925-15122163-0000176-3", 1, 2, 3,
                       info176)),
            rec("u3-hint", "RoundHintMultipleTableRSP", hint(40000)),
            rec("u3-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 40000}),
            rec("u3-hc", "HandCardRSP",
                {"card1": 526, "card2": 270, "card3": 1037,
                 "card4": 524, "card5": 773, "canViewHand": True}),
            rec("u3-sb", "ActionBRC", post(2, 8, 40000)),
            rec("u3-bb", "ActionBRC", post(3, 9, 80000)),
            rec("u3-notify", "ActionNotifyBRC", notify(4, 80000)),
        ]
        for registro in mano176:
            feed_server._cc_ingest_packet(
                "jugador3", paquete_cspacket(registro))
        stats = translator.stats()
        # El resync reemitió el snapshot con el roster nuevo (2),
        # la mano #176 se abrió y las hero_cards llegaron (2).
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 2,
                         stats)
        # El héroe recibe consejo en la mano #176 (antes: cero
        # consejos desde el all-in de la #170, con ASIENTO_INVALIDO
        # + CARTAS_HEROE_AUSENTES + FUERA_DE_TURNO en la bitácora).
        self.assertGreater(len(self.bridge.sent), consejos170,
                           self.bridge.sent)
        consejo176 = self.bridge.sent[-1][1]
        # El cerebro FOLDEA AAKQ5 UTG 6-way (equity 0.208 < umbral
        # 0.305, pot odds 0.4): es decisión del cerebro, no del
        # pipeline — lo que esta prueba exige es que el consejo
        # LLEGUE (antes: cero consejos desde el all-in de la #170).
        self.assertEqual(consejo176["action"], "FOLD", consejo176)
        self.assertAlmostEqual(consejo176["display_factor"], 0.01)
        mesa = self._tabla_por_huella("15122163")
        self.assertEqual(mesa["num_seats"], 6)
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["descriptor"]["format"], "torneo")

    def test_mano_con_asiento_en_cero_se_abre_y_aconseja(self):
        # Vivo 2026-12-03 (mesa 15084276): un asiento ocupado en 0
        # NO bloquea la mano — se abre, el asiento en 0 no recibe
        # cartas ni turno, y el cerebro aconseja igual. El asiento
        # en 0 es seatid 2 (contrato 3): el turno pasa del asiento
        # 2 al 4 sin esperarlo (los tres CALLs se aplican sin
        # rechazo FUERA_DE_TURNO).
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid = "261202202334-15084276-0000471-1"
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(
                          [560, 134, 0, 3690, 536, 5154])]
        secuencia = [
            rec("e0-win", "WinnerRSP",
                {"winner": [],
                 "current_profit": [
                     {"seatid": 0, "uid": 1001,
                      "current_profit": -7040},
                     {"seatid": 1, "uid": 1002,
                      "current_profit": -366},
                     {"seatid": 2, "uid": 1003,
                      "current_profit": 3144},
                     {"seatid": 3, "uid": 1004,
                      "current_profit": 2690},
                     {"seatid": 4, "uid": 1005,
                      "current_profit": -464},
                     {"seatid": 5, "uid": 1006,
                      "current_profit": 4154}]}),
            rec("e1-dealer-parcial", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False}),
            rec("e1-dealer", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("e1-hint", "RoundHintMultipleTableRSP",
                {"roomtype": 24, "blind": 7, "ante": 0,
                 "roomid": 15084276, "room_name": "PLO5 100BB",
                 "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                 "room_type": "OMAHA_ROOM",
                 "game_mode": "GAME_MODE_PLO_5_CARDS"}),
            rec("e1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("e1-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            rec("e1-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 534}),
            rec("e1-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 5150}),
            rec("e1-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
            # El héroe iguala, luego el asiento 2, y el turno
            # salta el asiento 3 (0 fichas) hasta el asiento 4.
            rec("e1-c0", "ActionBRC",
                {"seatid": 0, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 556}),
            rec("e1-c1", "ActionBRC",
                {"seatid": 1, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 130}),
            rec("e1-c3", "ActionBRC",
                {"seatid": 3, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 3686}),
        ]
        for registro in secuencia:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("action"), 5,
                         stats)
        # Los únicos descartes son los esperados de la vía por
        # indicios (el WinnerRSP inicial sin mano activa, los dos
        # DealerInfoRSP antes de que llegue el RoundHint, el
        # RoundHint como pista y la notificación de turno); nada
        # rechazado por el receptor (ni ASIENTO_SIN_FICHAS ni
        # FUERA_DE_TURNO).
        motivos = stats["descartados_por_motivo"]
        self.assertEqual(motivos, {
            "sin_mano_activa": 1, "sin_snapshot": 2,
            "pista_mesa": 1, "notificacion_turno": 1}, stats)
        self.assertFalse(any(
            "ASIENTO_SIN_FICHAS" in u["reason"]
            or "FUERA_DE_TURNO" in u["reason"]
            for u in stats["untranslated"]), stats)
        self.assertEqual(stats["letra"], "A")
        # El snapshot incluye al asiento en 0 (contrato 3).
        asientos = {s["seat"]: s for s in translator.snapshot_seats}
        self.assertEqual(asientos[3]["stack"], 0, stats)
        self.assertEqual(asientos[3]["kind"], "rival", stats)
        # El consejo llegó como SCAction al jugador1.
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_resync_stacks_entre_manos(self):
        # Vivo 2026-12-03 (mesa 15084276, mano #496): la cuenta
        # viva del cerebro se desfazó (un asiento marcaba 0
        # mientras la mesa decía 37) y el hand_start se rechazó.
        # Ahora, antes de cada mano, el traductor resincroniza los
        # stacks desde DealerInfoRSP.start_info: la mano 2 trae el
        # asiento 6 con 37 fichas (antes 5154) y el asiento 3 YA NO
        # APARECE en start_info (en vivo, un asiento en 0 no sale
        # en start_info) — el resync lo pone en 0 y reemite el
        # snapshot; la mano 2 se abre y aconseja.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        start_info_1 = [{"seatid": i, "chips": chips,
                         "isInGame": True}
                        for i, chips in enumerate(
                            [560, 134, 5244, 3690, 536, 5154])]
        # Mano 2: seatid 5 con 37 fichas; seatid 2 ausente (en 0).
        start_info_2 = [{"seatid": i, "chips": chips,
                         "isInGame": True}
                        for i, chips in
                        [(0, 560), (1, 134), (3, 3690), (4, 536),
                         (5, 37)]]
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(6)]
        hint = {"roomtype": 24, "blind": 7, "ante": 0,
                "roomid": 15084276, "room_name": "PLO5 100BB",
                "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_5_CARDS"}
        mano_1 = [
            rec("m1-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
            rec("m1-dealer-parcial", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_1],
                 "gameid": gameid_1, "is_in_squid_round": False}),
            rec("m1-dealer", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_1],
                 "gameid": gameid_1, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("m1-hint", "RoundHintMultipleTableRSP", dict(hint)),
            rec("m1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("m1-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            rec("m1-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 534}),
            rec("m1-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 5150}),
            rec("m1-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
            # Cierra la mano 1: la ciega grande se lleva el bote.
            rec("m1-cierre", "WinnerRSP",
                {"winner": [{"seatid": 5, "uid": 1006, "chips": 6}],
                 "current_profit": profit}),
        ]
        mano_2 = [
            rec("m2-dealer-parcial", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_2],
                 "gameid": gameid_2, "is_in_squid_round": False}),
            rec("m2-dealer", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_2],
                 "gameid": gameid_2, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("m2-hint", "RoundHintMultipleTableRSP", dict(hint)),
            rec("m2-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("m2-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            rec("m2-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 534}),
            rec("m2-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 33}),
            rec("m2-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
        ]
        for registro in mano_1 + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        # El resync reemitió el snapshot entre manos (2 en total).
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1,
                         stats)
        motivos = stats["descartados_por_motivo"]
        self.assertEqual(motivos, {
            "sin_mano_activa": 1, "sin_snapshot": 2,
            "pista_mesa": 1, "notificacion_turno": 2,
            "sin_button": 1}, stats)
        self.assertFalse(any(
            "ASIENTO_SIN_FICHAS" in u["reason"]
            or "FUERA_DE_TURNO" in u["reason"]
            for u in stats["untranslated"]), stats)
        self.assertEqual(stats["letra"], "A")
        # Los stacks del snapshot resincronizado son los de la
        # mesa: el asiento 6 con 37 y el ausente en 0.
        asientos = {s["seat"]: s for s in translator.snapshot_seats}
        self.assertEqual(asientos[6]["stack"], 37, stats)
        self.assertEqual(asientos[3]["stack"], 0, stats)
        # El consejo fluyó en las dos manos.
        self.assertGreaterEqual(len(self.bridge.sent), 2, stats)
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    # --- La mano atorada (vivo 2026-12-03, mesa 15084276) ---
    def _apertura_pista(self, gameid, chips, *, dealer=3, sb=4, bb=5,
                        prefijo="m", con_cierre_previo=True,
                        hero_cards=True, seat_num=6, retener_sb=False,
                        con_notify=True, notify_seat=0):
        """Apertura de mano por indicios (vivo 15084276): WinnerRSP
        de cierre previo (siembra roster) + DealerInfoRSP parcial
        y completo + RoundHint PLO5 + RoundStartBRC + HandCardRSP
        + posteos SB/BB + notificación de turno. Con retener_sb,
        el posteo de la SB llega ANTES del RoundHint (sin mano
        activa todavía): es el caso de la mano #523."""
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(len(chips))]
        hint = {"roomtype": 24, "blind": 7, "ante": 0,
                "roomid": 15084276, "room_name": "PLO5 100BB",
                "seat_num": seat_num, "room_mode": "ROOM_MODE_CLUB",
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_5_CARDS"}
        start_info = [{"seatid": i, "chips": c, "isInGame": True}
                      for i, c in enumerate(chips)]
        post_sb = rec(prefijo + "-sb", "ActionBRC",
                      {"seatid": sb, "actionType": "ACTION_SB",
                       "chips": 2, "handChips": chips[sb] - 2})
        secuencia = []
        if con_cierre_previo:
            secuencia.append(rec(prefijo + "-win", "WinnerRSP",
                                 {"winner": [],
                                  "current_profit": profit}))
        secuencia += [
            rec(prefijo + "-dp", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False}),
            rec(prefijo + "-d", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False,
                 "dealer": dealer, "small_blind": sb,
                 "big_blind": bb}),
        ]
        if retener_sb:
            secuencia.append(post_sb)
        secuencia += [
            rec(prefijo + "-hint", "RoundHintMultipleTableRSP",
                dict(hint)),
            rec(prefijo + "-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
        ]
        if hero_cards:
            secuencia.append(rec(prefijo + "-hc", "HandCardRSP",
                                 {"card1": 262, "card2": 774, "card3": 515,
                                  "card4": 516, "card5": 523,
                                  "canViewHand": True}))
        if not retener_sb:
            secuencia.append(post_sb)
        secuencia.append(rec(prefijo + "-bb", "ActionBRC",
                             {"seatid": bb, "actionType": "ACTION_BB",
                              "chips": 4, "handChips": chips[bb] - 4}))
        if con_notify:
            secuencia.append(rec(prefijo + "-n", "ActionNotifyBRC",
                                 {"seatid": notify_seat,
                                  "call_need_chips": 4,
                                  "min_chipin": 4, "max_chipin": 500}))
        return secuencia

    def _sin_rechazos_de_atoron(self, stats):
        """Ningún rechazo de los del ciclo del atorón."""
        self.assertFalse(any(
            "MANO_ACTIVA" in u["reason"]
            or "FUERA_DE_TURNO" in u["reason"]
            or "GANADORES_INVALIDOS" in u["reason"]
            or "ASIENTO_SIN_FICHAS" in u["reason"]
            for u in stats["untranslated"]), stats)

    def test_mano_atorada_a_posteo_retenido_antes_del_roundhint(self):
        # Vivo 2026-12-03, mano #523: el DealerInfoRSP llega ANTES
        # que el RoundHint (snapshot retenido «variante no
        # conocida») y el posteo de la SB llega sin mano activa.
        # Antes se perdía y el orden de turnos quedaba desfasado
        # toda la mano (FUERA_DE_TURNO en cada acción). Ahora el
        # posteo se retiene y se reemite al abrirse la mano: el
        # posteo de la BB se acepta y el consejo fluye.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid = "261202202334-15084276-0000471-1"
        secuencia = self._apertura_pista(
            gameid, [560, 134, 5244, 3690, 536, 5154],
            prefijo="a", retener_sb=True)
        for registro in secuencia:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hero_cards"), 1,
                         stats)
        # Posteo de la SB reemitido + posteo de la BB: 2 acciones.
        self.assertEqual(stats["sent_by_type"].get("action"), 2,
                         stats)
        self.assertEqual(stats["descartados_por_motivo"], {
            # Sin pista_mesa: el posteo retenido ya dejó _sb_hint=2,
            # así que el snapshot se completa CON el RoundHint y la
            # mano se abre ahí mismo (el hint no se descarta como
            # pista, se consume abriendo la mano).
            "sin_mano_activa": 1, "sin_snapshot": 2,
            "notificacion_turno": 1}, stats)
        self._sin_rechazos_de_atoron(stats)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_mano_atorada_b_cierre_forzado_bote_cero(self):
        # Vivo 2026-12-03 07:20:13 UTC: la mano se abrió sin los
        # posteos (bote 0) y su hand_end se rechazó
        # GANADORES_INVALIDOS («No hay bote que otorgar»), dejando
        # la mano abierta para siempre. Ahora el hand_end con bote
        # 0 cierra igual (cierre forzado, anomalía registrada) y
        # la mano siguiente se abre y aconseja.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(6)]
        mano_1 = self._apertura_pista(
            gameid_1, [560, 134, 5244, 3690, 536, 5154],
            prefijo="b1", con_notify=False)
        # Mano 1 sin posteos: se quitan SB/BB y se deja el bote en 0.
        mano_1 = [r for r in mano_1
                  if r["PacketId"] != "ActionBRC"]
        mano_1.append(rec("b1-cierre", "WinnerRSP",
                          {"winner": [{"seatid": 5, "uid": 1006,
                                       "chips": 6}],
                           "current_profit": profit}))
        mano_2 = self._apertura_pista(
            gameid_2, [556, 130, 5240, 3686, 532, 5150],
            prefijo="b2")
        for registro in mano_1 + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1,
                         stats)
        self._sin_rechazos_de_atoron(stats)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió fluir en la mano 2")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_mano_atorada_c_sin_winner_nueva_mano_abre(self):
        # La mano 1 se juega y NUNCA llega su WinnerRSP (todos
        # foldean sin showdown, o el registro se pierde). Antes,
        # cada hand_start nuevo se rechazaba MANO_ACTIVA para
        # siempre. Ahora el DealerInfoRSP de la mano 2 cierra la
        # anterior a la fuerza (en el ingest y en el receptor) y
        # la mano 2 se abre y aconseja, sin emitir hand_end.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        mano_1 = self._apertura_pista(
            gameid_1, [560, 134, 5244, 3690, 536, 5154],
            prefijo="c1")
        mano_2 = self._apertura_pista(
            gameid_2, [556, 130, 5240, 3686, 532, 5150],
            prefijo="c2")
        for registro in mano_1 + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self.assertIsNone(stats["sent_by_type"].get("hand_end"),
                          stats)
        self._sin_rechazos_de_atoron(stats)
        self.assertGreaterEqual(len(self.bridge.sent), 2,
                                "consejo en las dos manos")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_mano_atorada_d_resync_con_stacks_iguales(self):
        # Vivo 2026-12-03: el resync de PR #17 solo reemitía «si
        # algo cambió» y, con todo rechazado, los stacks del
        # cerebro no cambiaban — nunca reemitía y el ciclo no se
        # rompía. Ahora, con una mano atorada, el resync reemite
        # el snapshot aunque los stacks sean IDÉNTICOS: la mano 2
        # trae exactamente las mismas fichas que la 1 y aun así
        # el snapshot se reemite (2 en total).
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        chips = [560, 134, 5244, 3690, 536, 5154]
        mano_1 = self._apertura_pista(gameid_1, list(chips),
                                      prefijo="d1")
        mano_2 = self._apertura_pista(gameid_2, list(chips),
                                      prefijo="d2")
        for registro in mano_1 + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self._sin_rechazos_de_atoron(stats)
        self.assertGreaterEqual(len(self.bridge.sent), 2, stats)

    def test_mano_atorada_e_ganador_retirado(self):
        # WinnerRSP con un ganador «raro»: el asiento 2 (contrato)
        # se retiró y aun así viene como ganador. Antes, el
        # hand_end se rechazaba y la mano quedaba abierta. Ahora
        # se cierra a la fuerza y la mano siguiente se abre.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(6)]
        mano_1 = self._apertura_pista(
            gameid_1, [560, 134, 5244, 3690, 536, 5154],
            prefijo="e1", con_notify=False)
        mano_1 += [
            rec("e1-c0", "ActionBRC",
                {"seatid": 0, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 556}),
            rec("e1-f1", "ActionBRC",
                {"seatid": 1, "actionType": "ACTION_FOLD", "chips": 0}),
            rec("e1-cierre", "WinnerRSP",
                {"winner": [{"seatid": 1, "uid": 1002, "chips": 6}],
                 "current_profit": profit}),
        ]
        mano_2 = self._apertura_pista(
            gameid_2, [556, 130, 5240, 3686, 532, 5150],
            prefijo="e2")
        for registro in mano_1 + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1,
                         stats)
        self._sin_rechazos_de_atoron(stats)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió fluir en la mano 2")

    def test_mano_atorada_f_sentado_sin_confirmar_no_cuenta(self):
        # Vivo 2026-12-03 ~01:28 CST (Hugo): un jugador se sienta
        # pero no confirma y queda con 0 fichas, sin cartas. El
        # asiento con 0 fichas ya se saltaba (PR #17), pero el
        # conteo de rivales lo contaba como oponente. Ahora:
        # el sentado sin confirmar (roster, fuera de start_info)
        # ni entra en el snapshot, y el asiento con 0 fichas en
        # start_info no cuenta como rival (num_opponents 4, no 5)
        # ni recibe turno.
        import plo6_engine.brain as brain_mod
        from unittest import mock
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid = "261202202334-15084276-0000471-1"
        # Asiento 3 del contrato (seatid 2) con 0 fichas en
        # start_info; asiento 7 (seatid 6) sentado sin confirmar.
        secuencia = [
            rec("f-sit", "SitDownBRC",
                {"seatid": 6, "chips": 0,
                 "brief": {"uid": 1007, "name": "Espera"},
                 "status": {"seatid": 6,
                            "player": {"uid": 1007, "name": "Espera"},
                            "status": 1, "calltime_info": {}}}),
        ]
        secuencia += self._apertura_pista(
            gameid, [560, 134, 0, 3690, 536, 5154],
            prefijo="f", seat_num=7)
        vistos = []
        orig_decide = brain_mod.decide

        def _espia(state, *args, **kwargs):
            vistos.append(state.num_opponents)
            return orig_decide(state, *args, **kwargs)

        with mock.patch.object(brain_mod, "decide", _espia):
            for registro in secuencia:
                feed_server._cc_ingest_packet(
                    "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self._sin_rechazos_de_atoron(stats)
        # El snapshot tiene 6 asientos (los de start_info): el
        # sentado sin confirmar (contrato 7) no entra.
        asientos = {s["seat"]: s for s in translator.snapshot_seats}
        self.assertEqual(sorted(asientos), [1, 2, 3, 4, 5, 6], stats)
        self.assertEqual(asientos[3]["stack"], 0, stats)
        # Rivales con fichas: contratos 2, 4, 5, 6 (el 3, en 0,
        # no cuenta).
        self.assertTrue(vistos, "el consejo debió pedirse al menos "
                        "una vez")
        self.assertTrue(all(v == 4 for v in vistos), vistos)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")

    def test_mano_atorada_g_espera_boton_no_cuenta(self):
        # Vivo 2026-12-03 ~01:31 CST (Hugo, mano #361, mesa
        # doble): un jugador nuevo se sienta DESPUÉS del botón,
        # en la zona de las ciegas, y el juego lo hace ESPERAR
        # hasta que pase el botón (sin fichas ni cartas). El
        # botón/SB/BB se toman SIEMPRE de DealerInfoRSP (dealer,
        # small_blind, big_blind explícitos), nunca se calculan
        # contando asientos: aquí el botón es seatid 5 y la SB
        # seatid 0, con el jugador en espera (seatid 6) entre
        # ambos en el orden de asientos. El jugador en espera no
        # entra en el snapshot, no cuenta y nunca recibe turno.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid_1 = "261202202334-15084276-0000471-1"
        gameid_2 = "261202202334-15084276-0000472-1"
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(6)]
        mano_1 = self._apertura_pista(
            gameid_1, [560, 134, 5244, 3690, 536, 5154],
            prefijo="g1")
        mano_1.append(rec("g1-cierre", "WinnerRSP",
                          {"winner": [{"seatid": 5, "uid": 1006,
                                       "chips": 6}],
                           "current_profit": profit}))
        # El nuevo se sienta entre manos (compró 500, pero debe
        # esperar a que pase el botón).
        espera = [rec("g-sit", "SitDownBRC",
                      {"seatid": 6, "chips": 500,
                       "brief": {"uid": 1007, "name": "Nuevo"},
                       "status": {"seatid": 6,
                                  "player": {"uid": 1007,
                                             "name": "Nuevo"},
                                  "status": 1, "calltime_info": {}}})]
        # Mano 2: el botón (seatid 5) y las ciegas (SB seatid 0,
        # BB seatid 1) vienen de DealerInfoRSP; el asiento 6 no
        # está en start_info. El héroe es la SB.
        mano_2 = self._apertura_pista(
            gameid_2, [556, 130, 5240, 3686, 532, 5150],
            dealer=5, sb=0, bb=1, prefijo="g2", seat_num=7,
            con_notify=False)
        mano_2 += [
            rec("g2-c2", "ActionBRC",
                {"seatid": 2, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 5236}),
            rec("g2-c3", "ActionBRC",
                {"seatid": 3, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 3682}),
            rec("g2-c4", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 528}),
            rec("g2-c5", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_CALL", "chips": 4,
                 "handChips": 5146}),
            rec("g2-n0", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
        ]
        for registro in mano_1 + espera + mano_2:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        self._sin_rechazos_de_atoron(stats)
        asientos = {s["seat"]: s for s in translator.snapshot_seats}
        self.assertEqual(sorted(asientos), [1, 2, 3, 4, 5, 6], stats)
        # El botón es el de DealerInfoRSP (seatid 5 = contrato 6),
        # no el siguiente asiento contando desde el anterior.
        sesion = self._sessions[translator.table]
        self.assertEqual(sesion.button, 6, stats)
        self.assertGreaterEqual(len(self.bridge.sent), 2,
                                "consejo en las dos manos")
    def _alimentar(self, registros, usuario="jugador1"):
        """Alimenta registros por la ingesta CC y devuelve los
        payloads que devolvió _cc_apply_event al aplicarlos (con
        su «advice» cuando hubo consejo)."""
        vistos = []
        original = feed_server._cc_apply_event

        def envoltorio(device_id, event):
            payload = original(device_id, event)
            vistos.append(payload)
            return payload

        feed_server._cc_apply_event = envoltorio
        try:
            for registro in registros:
                feed_server._cc_ingest_packet(
                    usuario, paquete_cspacket(registro))
        finally:
            feed_server._cc_apply_event = original
        return vistos

    def test_mano_holdem_completa_crea_mesa_asigna_letra_y_aconseja(self):
        vistos = self._alimentar(mano_holdem_legal())
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent"], 21, stats)
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1, "hero_cards": 1,
                          "action": 14, "board": 3, "hand_end": 1})
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(stats["letra"], "A")
        mesa = self._tabla_por_huella("102")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "HOLDEM")
        self.assertEqual(mesa["big_blind"], 20.0)
        self.assertEqual(mesa["num_seats"], 6)
        self.assertEqual(translator.table, int(mesa["id"]))
        estado = self._feed.status(int(mesa["id"]))
        self.assertEqual(estado["last_seq"], 21)
        self.assertEqual(estado["phase"], "idle")
        # El consejo llegó con el motor Hold'em (variant HOLDEM).
        consejos = [p.get("advice") for p in vistos
                    if isinstance(p, dict) and p.get("advice")]
        self.assertTrue(consejos, "el consejo debió llegar en "
                        "algún evento de la mano")
        for consejo in consejos:
            self.assertEqual(consejo.get("variant"), "HOLDEM", consejo)
            self.assertTrue(consejo.get("available"), consejo)
        # Y volvió por el CC como SCAction al jugador1.
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador1")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))

    def test_consejo_recorta_subida_al_tope_efectivo(self):
        # Regla de Hugo (2026-12-03): el cerebro nunca manda una
        # subida por encima del máximo legal. El héroe tiene top
        # set en el flop (A♠A♥K♠K♥ + A♦K♣2♥) y el cerebro quiere
        # apostar 28 (la mitad del bote, 56), pero los rivales que
        # quedan solo tienen 16 fichas cada uno tras igualar el
        # preflop (stack inicial 30, dos foldearon preflop): el
        # tope efectivo es 16 en total, así que el consejo sale
        # como RAISE 16 (28 recortado a 16), con la nota
        # raise_capado. Los números son el resultado determinista
        # de esta secuencia fija (semilla del consejo fijada por
        # mano y nº de acciones); lo que se afirma es el recorte,
        # no la elección del cerebro.
        #
        # (2026-12-04, mano 20 mesa 14): antes el recorte se
        # ejercía con un SEGUNDO consejo preflop — tras igualar
        # todos la subida del héroe, el turno volvía a él y el
        # cerebro re-subía. Ese segundo consejo es el consejo
        # rancio: el héroe ya actuó en la calle y no hay nada
        # nuevo que enfrentar, así que `_next_actor` ya no
        # devuelve el turno (fin de ronda) y ese segundo consejo
        # no sale. El recorte se ejerce ahora con la apuesta del
        # flop, que es el primer consejo de la calle.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        gameid = "261202202334-15084276-0000471-1"
        start_info = [{"seatid": i, "chips": chips,
                       "isInGame": True}
                      for i, chips in enumerate(
                          [5000, 30, 30, 30, 30, 30])]
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in range(6)]
        hint = {"roomtype": 24, "blind": 7, "ante": 0,
                "roomid": 15084276, "room_name": "PLO5 100BB",
                "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_5_CARDS"}
        secuencia = [
            rec("s-win", "WinnerRSP",
                {"winner": [], "current_profit": profit}),
            rec("s-dp", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False}),
            rec("s-d", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info],
                 "gameid": gameid, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("s-hint", "RoundHintMultipleTableRSP", dict(hint)),
            rec("s-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("s-hc", "HandCardRSP",
                {"card1": 1038, "card2": 782, "card3": 1037,
                 "card4": 781, "card5": 268, "canViewHand": True}),
            rec("s-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 28}),
            rec("s-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 26}),
            rec("s-n0", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
            # El héroe sube al máximo pot-limit preflop (14 total)
            # y todos igualan: bote 84, rivales con 36 cada uno.
            rec("s-r0", "ActionBRC",
                {"seatid": 0, "actionType": "ACTION_RAISE",
                 "chips": 14, "handChips": 4986}),
            rec("s-c1", "ActionBRC",
                {"seatid": 1, "actionType": "ACTION_CALL",
                 "chips": 14, "handChips": 16}),
            rec("s-c2", "ActionBRC",
                {"seatid": 2, "actionType": "ACTION_FOLD",
                 "chips": 0, "handChips": 30}),
            rec("s-c3", "ActionBRC",
                {"seatid": 3, "actionType": "ACTION_FOLD",
                 "chips": 0, "handChips": 30}),
            rec("s-c4", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_CALL",
                 "chips": 12, "handChips": 16}),
            rec("s-c5", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_CALL",
                 "chips": 10, "handChips": 16}),
            rec("s-flop", "RoundStartBRC",
                {"stage": "ROUND_FLOP", "board": [270, 525, 770],
                 "cur_blind": 2}),
            rec("s-k4", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_CHECK",
                 "chips": 0}),
            rec("s-k5", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_CHECK",
                 "chips": 0}),
            rec("s-n1", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 0,
                 "min_chipin": 0, "max_chipin": 500}),
        ]
        # Marcha del héroe fijada a mano (2026-12-23): esta
        # batería nació con el default solo = BASE_C1 y el
        # pedido determinista de 28.0 es el del cerebro C1. El
        # default cambió por orden del Ingeniero el 2026-12-23
        # (solo = SUELTO, cuyo pedido en este spot es 43.68) y
        # eso no debe mover lo que aquí se mide: el RECORTE al
        # tope efectivo, no la elección del cerebro. Se
        # alimenta el preflop, se amarra la asignación del
        # panel a BASE_C1 (la sincronización de marchas la
        # empuja al selector en los eventos siguientes) y se
        # alimenta el resto de la secuencia.
        corte = next(i for i, r in enumerate(secuencia)
                     if r["Pid"] == "s-flop")
        for registro in secuencia[:corte]:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        mesa_id = int(feed_server._CC_TRANSLATORS[
            "jugador1"].table)
        fila = next(a for a in self._panel.assignments(mesa_id)
                    if a["letra"] == "A")
        self._panel.assign(mesa_id, fila["user_id"], "A",
                           "BASE_C1", variant="PLO5",
                           dispositivo=fila["dispositivo"])
        # En este arnés el consejo CC se resuelve por el
        # GearStore propio del FeedHub instalado como _FEED
        # (en producción es el mismo almacén que alimenta la
        # sincronización del panel): se amarra también ahí
        # el asiento del héroe (1).
        self._feed._gear_store.set_selection(mesa_id, 1,
                                             "BASE_C1")
        for registro in secuencia[corte:]:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("action"), 10,
                         stats)
        self.assertEqual(stats["descartados_por_motivo"], {
            "sin_mano_activa": 1, "sin_snapshot": 2,
            "pista_mesa": 1, "notificacion_turno": 2}, stats)
        # La subida del consejo está recortada al tope efectivo:
        # el cerebro pidió 28 (mitad del bote 56) y salió 16 (lo
        # que un rival vivo puede igualar).
        subidas = [d for _dev, d in self.bridge.sent
                   if d["action"] in ("RAISE", "BET")]
        self.assertEqual(len(subidas), 1, self.bridge.sent)
        self.assertEqual(subidas[0]["amount"], 16.0, subidas)
        self.assertEqual(
            subidas[0]["explanation"]["raise_capado"],
            {"pedido": 28.0, "tope": 16.0, "accion": "RAISE",
             "motivo": "subida recortada al máximo legal"},
            subidas)
        for _dev, decision in self.bridge.sent:
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))
    def test_mesa_holdem_de_9_asientos_acepta_y_aconseja(self):
        vistos = self._alimentar(mano_holdem_9_asientos())
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        self.assertEqual(stats["sent"], 13, stats)
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1, "hero_cards": 1,
                          "action": 10})
        self.assertEqual(stats["untranslated"], [])
        self.assertEqual(stats["letra"], "A")
        mesa = self._tabla_por_huella("103")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "HOLDEM")
        self.assertEqual(mesa["num_seats"], 9)
        self.assertEqual(translator.table, int(mesa["id"]))
        consejos = [p.get("advice") for p in vistos
                    if isinstance(p, dict) and p.get("advice")]
        self.assertTrue(consejos, "el consejo debió llegar cuando "
                        "el turno volvió al héroe (tras el fold del "
                        "botón)")
        for consejo in consejos:
            self.assertEqual(consejo.get("variant"), "HOLDEM", consejo)
            self.assertTrue(consejo.get("available"), consejo)
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")

    def test_holdem_sin_bote_no_pide_decision_al_motor(self):
        # Al inicio de la mano (bote 0, nada por igualar) el héroe
        # es la ciega chica: el posteo es forzado y el motor
        # Hold'em lo rechaza (pot + to_call <= 0). El consejo debe
        # devolver no disponible, no tumbar el flujo.
        registros = mano_holdem_9_asientos()[:4]
        self._alimentar(registros)
        mesa = self._tabla_por_huella("103")
        self.assertIsNotNone(mesa)
        consejo = self._feed.advice(int(mesa["id"]), sims=50)
        self.assertFalse(consejo.get("available"), consejo)
        self.assertIn("posteo forzado", consejo.get("note") or "")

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


class TestClipRaise(unittest.TestCase):
    """El consejo nunca manda una subida imposible (Hugo,
    2026-12-03): la subida se recorta al máximo legal — el menor
    entre el máximo pot-limit y lo que algún rival vivo puede
    igualar (tope efectivo) — y si recortar deja de ser subida,
    cae a igualar o pasar."""

    def _limits(self, **kw):
        limits = {
            "to_call": 10.0,
            "call_amount": 10.0,
            "min_raise_to": 20.0,
            "max_raise_to": 50.0,
            "effective_max_raise_to": 30.0,
            "can_raise": True,
            "max_matchable_to": 100.0,
        }
        limits.update(kw)
        return limits

    def test_raise_por_encima_del_tope_efectivo_se_recorta(self):
        # Rival corto: nadie puede igualar más de 30 en total.
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 45.0, limits=self._limits(), street_bet=0.0)
        self.assertEqual(action, "RAISE")
        self.assertEqual(amount, 30.0)
        self.assertEqual(nota["pedido"], 45.0)
        self.assertEqual(nota["tope"], 30.0)

    def test_raise_por_encima_del_maximo_pot_limit_se_recorta(self):
        # Sin rival corto: el tope efectivo ES el pot-limit (50).
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 80.0,
            limits=self._limits(effective_max_raise_to=50.0),
            street_bet=0.0)
        self.assertEqual((action, amount), ("RAISE", 50.0))
        self.assertEqual(nota["tope"], 50.0)

    def test_raise_dentro_del_tope_no_cambia(self):
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 25.0, limits=self._limits(), street_bet=0.0)
        self.assertEqual((action, amount), ("RAISE", 25.0))
        self.assertIsNone(nota)

    def test_ejemplo_de_hugo_sin_subida_posible_cae_a_igualar(self):
        # Alguien sube a 2 (su all-in) y el siguiente tiene solo
        # 1.5: el tope efectivo es 2, la apuesta vigente — subir
        # no gana nada, así que el consejo iguala.
        limits = {
            "to_call": 2.0,
            "call_amount": 2.0,
            "min_raise_to": 6.0,
            "max_raise_to": 94.0,
            "effective_max_raise_to": 2.0,
            "can_raise": True,
        }
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 100.0, limits=limits, street_bet=0.0)
        self.assertEqual((action, amount), ("CALL", 2.0))
        self.assertEqual(nota["accion"], "CALL")

    def test_tope_por_debajo_de_la_subida_minima_cae_a_igualar(self):
        # Tope 15 < subida mínima 20 y no es el all-in del héroe:
        # no hay subida legal.
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 40.0,
            limits=self._limits(effective_max_raise_to=15.0),
            street_bet=0.0)
        self.assertEqual((action, amount), ("CALL", 10.0))

    def test_sin_tope_efectivo_cae_a_igualar(self):
        # Nadie puede igualar nada (todos all-in o foldeados).
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 40.0,
            limits=self._limits(effective_max_raise_to=None,
                                max_raise_to=None,
                                can_raise=False,
                                max_matchable_to=None),
            street_bet=0.0)
        self.assertEqual((action, amount), ("CALL", 10.0))

    def test_sin_tope_efectivo_y_sin_nada_que_igualar_es_call(self):
        # Spot all-in (Hugo 2026-12-03, mano #297, corrección
        # 22:53 CST): nadie puede igualar y no hay nada que
        # igualar — la acción NO es CHECK, es CALL con monto 0,
        # porque ese es el botón que aparece (la app solo muestra
        # el botón call, sin botón de raise ni de check).
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 40.0,
            limits=self._limits(to_call=0.0, call_amount=0.0,
                                effective_max_raise_to=None,
                                max_raise_to=None,
                                can_raise=False,
                                max_matchable_to=None),
            street_bet=0.0)
        self.assertEqual((action, amount), ("CALL", 0.0))
        self.assertEqual(nota["accion"], "CALL")

    def test_sin_subida_por_stack_del_heroe_y_sin_nada_que_igualar_es_check(self):
        # No se puede subir por el stack del héroe (no por
        # all-in de los rivales: alguien sí puede igualar) y no
        # hay nada que igualar: el botón es check y el consejo
        # sigue siendo CHECK. La regla CALL es solo para el spot
        # all-in (max_matchable_to is None).
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 40.0,
            limits=self._limits(to_call=0.0, call_amount=0.0,
                                effective_max_raise_to=None,
                                max_raise_to=None,
                                can_raise=False,
                                max_matchable_to=100.0),
            street_bet=0.0)
        self.assertEqual((action, amount), ("CHECK", 0.0))

    def test_bet_sin_apuesta_vigente_se_recorta(self):
        action, amount, nota = clip_raise_to_legal(
            "BET", 50.0,
            limits=self._limits(to_call=0.0, call_amount=0.0,
                                min_raise_to=4.0),
            street_bet=0.0)
        self.assertEqual((action, amount), ("BET", 30.0))

    def test_bet_con_tope_en_cero_cae_a_pasar(self):
        action, amount, nota = clip_raise_to_legal(
            "BET", 50.0,
            limits=self._limits(to_call=0.0, call_amount=0.0,
                                min_raise_to=4.0,
                                effective_max_raise_to=0.0),
            street_bet=0.0)
        self.assertEqual((action, amount), ("CHECK", 0.0))

    def test_acciones_que_no_suben_no_cambian(self):
        for action in ("CALL", "CHECK", "FOLD"):
            got = clip_raise_to_legal(
                action, 10.0, limits=self._limits(), street_bet=0.0)
            self.assertEqual(got, (action, 10.0, None))


class TestPosiciones(unittest.TestCase):
    """position_name con 8 y 9 ocupados (mesas Hold'em grandes)."""

    def test_8_y_9_ocupados_tienen_nombre(self):
        ocupados9 = list(range(1, 10))
        self.assertEqual(
            [position_name(ocupados9, 5, s) for s in ocupados9],
            ["MP", "MP+1", "HJ", "CO", "BTN", "SB", "BB", "UTG",
             "UTG+1"])
        ocupados8 = list(range(1, 9))
        self.assertEqual(
            [position_name(ocupados8, 5, s) for s in ocupados8],
            ["UTG+1", "MP", "HJ", "CO", "BTN", "SB", "BB", "UTG"])
        # Con 7 o menos, lo de siempre.
        self.assertEqual(position_name(list(range(1, 8)), 3, 3), "BTN")
        self.assertEqual(position_name(list(range(1, 8)), 3, 6), "UTG")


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


class TestIngestaRobusta(unittest.TestCase):
    """Robustez de la ingesta: qué pieza falta del snapshot, forma
    de PacketData, códigos/tid/gameid como strings, y dirección por
    contenido de mesa."""

    def _traductor(self, aplicados=None):
        def falso_apply(device_id, event):
            if aplicados is not None:
                aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        return CcTranslator(device_id="jugador1",
                            apply=falso_apply, card_codec=codec)

    def test_pieza_que_falta_del_snapshot(self):
        registros = mano_plo5_legal()
        room, mesa = registros[0], registros[1]
        # Solo RoomInfo, dos veces: una sola línea en el journal.
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()) as salida:
            tr.feed_packet(paquete_cspacket(room))
            tr.feed_packet(paquete_cspacket(room))
        self.assertEqual(salida.getvalue().count("falta TableStatus"), 1)
        self.assertTrue(any("falta TableStatus" in w
                            for w in tr.stats()["warnings"]))
        # Solo TableStatus.
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()) as salida:
            tr.feed_packet(paquete_cspacket(mesa))
        self.assertIn("falta RoomInfo", salida.getvalue())
        self.assertTrue(any("falta RoomInfo" in w
                            for w in tr.stats()["warnings"]))
        # RoomInfo + TableStatus.
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()) as salida:
            tr.feed_packet(paquete_cspacket(room))
            tr.feed_packet(paquete_cspacket(mesa))
        self.assertIn("falta DealerInfoRSP", salida.getvalue())
        self.assertTrue(any("falta DealerInfoRSP" in w
                            for w in tr.stats()["warnings"]))

    def test_registro_sin_json_registra_forma_packetdata(self):
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()) as salida:
            tr.feed_record({"PacketId": "TableStatus",
                            "PacketDirection": "ServerToClient",
                            "PacketData": "eyJzZWF0Ijpb...]",
                            "Json": None})
        self.assertEqual(
            tr.stats()["descartados_por_motivo"].get("sin_json"), 1)
        self.assertIn("PacketData", salida.getvalue())
        self.assertIn("len=", salida.getvalue())
        # Sin clave PacketData: misma razón, sin excepción.
        tr2 = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()) as salida2:
            tr2.feed_record({"PacketId": "TableStatus",
                             "PacketDirection": "ServerToClient",
                             "Json": None})
        self.assertEqual(
            tr2.stats()["descartados_por_motivo"].get("sin_json"), 1)
        self.assertIn("sin PacketData", salida2.getvalue())

    def test_codigos_de_cartas_como_strings(self):
        # Variante de mano_plo5_legal() con los códigos de
        # HandCardRSP y los boards de RoundStartBRC como strings.
        # Mismo resultado que la mano con ints (control).
        def _variante(como_strings):
            registros = mano_plo5_legal()
            if como_strings:
                handcard = dict(registros[3]["Json"])
                for k in ("card1", "card2", "card3", "card4", "card5"):
                    handcard[k] = str(handcard[k])
                registros[3] = dict(registros[3], Json=handcard)
                for i in (10, 16, 19):
                    ronda = dict(registros[i]["Json"])
                    ronda["board"] = [str(c) for c in ronda["board"]]
                    registros[i] = dict(registros[i], Json=ronda)
            return registros

        aplicados_ints, aplicados_str = [], []
        for registros, aplicados in ((_variante(False), aplicados_ints),
                                     (_variante(True), aplicados_str)):
            tr = self._traductor(aplicados)
            for registro in registros:
                tr.feed_packet(paquete_cspacket(registro))
        hero_str = [e for e in aplicados_str if e["type"] == "hero_cards"]
        self.assertEqual(len(hero_str), 1)
        self.assertEqual(hero_str[0]["cards"],
                         ["As", "Kd", "Th", "Qd", "Jc"])
        flop_str = [e for e in aplicados_str if e["type"] == "board"
                    and e["street"] == "flop"]
        self.assertEqual(len(flop_str), 1)
        self.assertEqual(flop_str[0]["cards"], ["9s", "8h", "6c"])
        # Mismo resultado que la mano con ints, evento a evento.
        self.assertEqual(
            [(e["type"], e.get("street"), e.get("cards"))
             for e in aplicados_str if e["type"] in ("hero_cards", "board")],
            [(e["type"], e.get("street"), e.get("cards"))
             for e in aplicados_ints if e["type"] in ("hero_cards", "board")])

    def test_tid_string_y_gameid_int(self):
        aplicados = []
        tr = self._traductor(aplicados)
        registros = mano_plo5_legal()
        mesa = dict(registros[1]["Json"])
        mesa["tid"] = "101"
        registros[1] = dict(registros[1], Json=mesa)
        dealer = dict(registros[2]["Json"])
        dealer["gameid"] = 12345
        registros[2] = dict(registros[2], Json=dealer)
        for registro in registros:
            tr.feed_packet(paquete_cspacket(registro))
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot[0]["tid"], 101)
        hand_start = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(len(hand_start), 1)
        self.assertEqual(hand_start[0]["hand_id"], "12345")

    def test_direccion_por_contenido_de_mesa(self):
        # Control ServerToClient.
        aplicados_control = []
        tr = self._traductor(aplicados_control)
        for registro in mano_plo5_legal():
            tr.feed_packet(paquete_cspacket(registro))
        # La misma mano, todo como ClientToServer.
        aplicados = []
        tr2 = self._traductor(aplicados)
        for registro in mano_plo5_legal():
            registro = dict(registro, PacketDirection="ClientToServer")
            tr2.feed_packet(paquete_cspacket(registro))
        self.assertEqual(tr2.stats()["sent_by_type"],
                         tr.stats()["sent_by_type"])
        self.assertIsNone(tr2.stats()["descartados_por_motivo"].get(
            "eco_cliente_servidor"))
        # Ruido y notificaciones como ClientToServer siguen siendo eco.
        tr2.feed_packet(paquete_cspacket(rec(
            "eco-1", "HeartBeatREQ", {}, direction="ClientToServer")))
        tr2.feed_packet(paquete_cspacket(rec(
            "eco-2", "ActionNotifyBRC", {"seatid": 1},
            direction="ClientToServer")))
        self.assertEqual(tr2.stats()["descartados_por_motivo"].get(
            "eco_cliente_servidor"), 2)


class TestPlegadoCaptura(unittest.TestCase):
    """Plegado de la captura de 120 s (2026-12-02, juego real).

    Hallazgos que se fijan aquí: el Json vivo viene en snake_case
    (nombres del proto) y el traductor leía camelCase (nombres Java
    del informe §2) — un ActionBRC vivo se descartaba con
    'actionType sin valor numérico'; RoomInfo/TableStatus llegan
    0 veces en 120 s de juego (el snapshot no se construye de los
    descriptores de mano); los PacketIds nuevos de la captura se
    descartan con motivo explícito en vez de tapar
    packetid_sin_mapeo; ClubRoomRSP ya no se encamina a _on_ante.
    """

    # Muestras transcritas verbatim de /tmp/captura_analisis.txt.
    ACTION_BRC_VIVO = {"seatid": 1, "action_type": "ACTION_CHECK",
                       "chips": 0, "hand_chips": 134,
                       "ip": "45.177.179.232"}
    CHIPS_BACK_VIVO = {"seatid": 2, "chips": 150}
    CLUB_ROOM_RSP_VIVO = {
        # Corrección (muestras líneas 76-143): el roomid del lobby
        # es 15088005, no 1508005 como se transcribió en el primer
        # plegado. Es otra mesa (la sentada es 15070724).
        "info": [{"roomid": 15088005, "room_name": "PLO5 EV 50BB",
                  "blind": 80, "ante": 0, "game_time": 300,
                  "left_time": 1776, "seat_num": 6, "players": 4,
                  "is_started": True, "room_type": "OMAHA_ROOM",
                  "total_player_num": 30, "current_player_num": 4,
                  "now": 1796264423, "gps_limit": True,
                  "ip_limit": True, "owner_vip_level": 1,
                  "create_timestamp": 1796220409, "game_mode": 210,
                  "is_insurance": False,
                  "gameset_status": "GAME_SET_PLAY_STATUS_PLAYING",
                  "vpip_limit": 0, "super_leagueid": 0,
                  "is_evchop": True, "is_suspended": False,
                  "suspend_timestamp": 0}],
        "leagueid": 1938}

    def _traductor(self, aplicados=None):
        def falso_apply(device_id, event):
            if aplicados is not None:
                aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        return CcTranslator(device_id="jugador1",
                            apply=falso_apply, card_codec=codec)

    def _a_snake(self, obj):
        """Un Json camelCase (fixture) a snake_case (tráfico vivo)."""
        if isinstance(obj, dict):
            return {re.sub(r"(?<!^)(?=[A-Z])", "_", k).lower():
                    self._a_snake(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._a_snake(x) for x in obj]
        return obj

    def test_actionbrc_vivo_snake_case_fluye(self):
        # La muestra viva, verbatim de la captura: antes del plegado
        # se descartaba con 'actionType sin valor numérico'.
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        self.assertTrue(tr.snapshot_sent)
        self.assertTrue(tr.hand_active)
        # HandCardRSP vivo (snake_case): card1..card6 son de una
        # palabra; can_view_hand se normaliza a canViewHand.
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-hc", "HandCardRSP",
            {"card1": 12, "card2": 27, "card3": 5, "card4": 18,
             "card5": 33, "can_view_hand": True})))
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-act", "ActionBRC", dict(self.ACTION_BRC_VIVO))))
        stats = tr.stats()
        self.assertIsNone(stats["descartados_por_motivo"].get(
            "actiontype_sin_mapeo"), stats)
        acciones = [e for e in aplicados if e["type"] == "action"]
        # El seatid vivo 1 es 0-based: el asiento del contrato es 2.
        self.assertEqual([(e["seat"], e["action"]) for e in acciones],
                         [(2, "check")])
        hero = [e for e in aplicados if e["type"] == "hero_cards"]
        self.assertEqual(len(hero), 1)
        self.assertEqual(hero[0]["cards"],
                         ["As", "Kd", "Th", "Qd", "Jc"])

    def test_descriptores_snake_case_construyen_snapshot(self):
        # Los 3 descriptores de mano_plo5_legal() en snake_case,
        # como llegan en vivo: el snapshot se construye igual.
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            vivo = dict(registro, Json=self._a_snake(registro["Json"]))
            tr.feed_packet(paquete_cspacket(vivo))
        self.assertTrue(tr.snapshot_sent)
        self.assertTrue(tr.hand_active)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot[0]["variant"], "PLO5")
        self.assertEqual(snapshot[0]["bb"], 20)
        self.assertEqual(snapshot[0]["table_key"], 101)

    def test_sin_roominfo_ni_tablestatus_no_hay_snapshot(self):
        # Hallazgo (b): con solo DealerInfoRSP (4x en la captura)
        # y sin RoomInfo ni TableStatus, no hay snapshot: no se
        # inventa uno con los descriptores de mano.
        aplicados = []
        tr = self._traductor(aplicados)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(mano_plo5_legal()[2]))
        stats = tr.stats()
        self.assertFalse(tr.snapshot_sent)
        self.assertEqual(stats["sent"], 0, stats)
        self.assertTrue(any("sin snapshot previo" in u["reason"]
                            for u in stats["untranslated"]), stats)

    def test_clubroom_rsp_no_se_encamina_a_ante(self):
        # La muestra viva: info[] de salas con "ante" de sala.
        # Antes del plegado el fallback la encaminaba a _on_ante
        # ("AnteBRC sin mano activa"); ahora es club/lobby.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-club", "ClubRoomRSP", dict(self.CLUB_ROOM_RSP_VIVO))))
        stats = tr.stats()
        self.assertEqual(stats["sent"], 0, stats)
        self.assertEqual(stats["descartados_por_motivo"].get(
            "club_lobby"), 1, stats)
        self.assertNotIn("ClubRoomRSP",
                         stats["sin_mapeo_por_packetid"], stats)
        self.assertTrue(any("club/lobby" in u["reason"]
                            for u in stats["untranslated"]), stats)
        self.assertFalse(any("AnteBRC" in u["reason"]
                             for u in stats["untranslated"]), stats)

    def test_fallback_no_encamina_lista_de_salas_a_ante(self):
        # Una lista info[] con "ante" de sala pero sin seatid no es
        # un AnteBRC: el fallback ya no la encamina a _on_ante.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "lista-1", "RoomListX",
            {"info": [{"roomid": 1, "ante": 0,
                       "room_name": "Sala X"}]})))
        stats = tr.stats()
        self.assertEqual(stats["sent"], 0, stats)
        self.assertFalse(any("AnteBRC" in u["reason"]
                             for u in stats["untranslated"]), stats)

    def test_heartbeat_es_latido(self):
        # Captura d5: Json {} vacío, PacketData "". 80+80 en 120 s.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec("hb-1", "HeartBeatREQ", {})))
        tr.feed_packet(paquete_cspacket(rec("hb-2", "HeartBeatRSP", {})))
        stats = tr.stats()
        self.assertEqual(stats["descartados_por_motivo"].get(
            "latido"), 2, stats)
        self.assertNotIn("HeartBeatRSP",
                         stats["sin_mapeo_por_packetid"], stats)
        self.assertNotIn("HeartBeatREQ",
                         stats["sin_mapeo_por_packetid"], stats)

    def test_pending_sample_resuelto(self):
        # Muestras líneas 76-143: los 11 PENDING-SAMPLE ya tienen
        # Json visto y decisión (handler o descarte explícito con
        # motivo propio). Ninguno queda en pendiente_muestra.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "pm-zf", "ZoomFoldBRC", {})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-mm", "MultipleTableHoleCardRSP", {})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-sq", "SquidMarkInfoBRC",
            {"total_mark_num": 0, "not_get_mark_num": 0})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-ss", "ShowStraddleRSP", {"ok": True})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-rn", "RiskNotifyBRC",
            {"from_uid": 3847335, "from_name": "juniorr3273",
             "type": "RISK_TYPE_RUN_IT_MULTI_TIMES", "5": [0]})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-ra", "RunItMultiTimesAcceptRSP",
            {"code": 0, "is_accept": False, "to_uid": 3847335,
             "4": [0], "5": [0], "6": [1]})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-re", "RiskEndBRC",
            {"from_uid": 3847335, "type": "RISK_TYPE_RUN_IT_MULTI_TIMES",
             "is_user_quit": True, "5": [0]})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-rb", "RebuyNotifyRSP",
            {"left_time": 60, "seatid": 1, "3": [0]})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-gps", "ReportGPS",
            {"code": 0, "gps_lon": -76315200, "gps_lat": -12200400,
             "ip": "45.177.179.235", "pc": False, "source": "unity"})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-rh", "RoundHintMultipleTableRSP",
            dict(TestPlegadoMuestras.ROUND_HINT_VIVO))))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-wl", "WaitListInfoBRC",
            {"users": [{"userid": 9397231, "user_name": "pp9397231",
                        "club_name": "Players Online",
                        "user_icon": "http://x/head_man_1.png",
                        "clubid": 3925780, "leagueid": 3357,
                        "user_vip_level": 0,
                        "frame_id": "head_frame_def"}],
             "roomid": 15070724})))
        tr.feed_packet(paquete_cspacket(rec(
            "pm-sh", "ShowHandRSP",
            dict(TestPlegadoMuestras.SHOW_HAND_VIVO))))
        stats = tr.stats()
        self.assertIsNone(stats["descartados_por_motivo"].get(
            "pendiente_muestra"), stats)
        motivos = stats["descartados_por_motivo"]
        self.assertEqual(motivos.get("zoom_fold_vacio"), 1, stats)
        self.assertEqual(motivos.get("multimesa_protobuf"), 1, stats)
        self.assertEqual(motivos.get("squid_marca"), 1, stats)
        self.assertEqual(motivos.get("straddle_ok"), 1, stats)
        self.assertEqual(motivos.get("run_it_multi"), 3, stats)
        self.assertEqual(motivos.get("rebuy_aviso"), 1, stats)
        self.assertEqual(motivos.get("gps_reporte"), 1, stats)
        self.assertEqual(motivos.get("pista_mesa"), 1, stats)
        self.assertEqual(motivos.get("lista_espera"), 1, stats)
        # ShowHandRSP sin snapshot: sin_snapshot, no pendiente.
        self.assertEqual(motivos.get("sin_snapshot"), 1, stats)
        self.assertEqual(stats["sin_mapeo_por_packetid"], {}, stats)

    def test_chipsback_con_muestra_viva(self):
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-cb", "ChipsBackBRC", dict(self.CHIPS_BACK_VIVO))))
        stats = tr.stats()
        self.assertEqual(stats["sent"], 0, stats)
        self.assertEqual(stats["descartados_por_motivo"].get(
            "chips_devueltas"), 1, stats)
        self.assertNotIn("ChipsBackBRC",
                         stats["sin_mapeo_por_packetid"], stats)

    def test_roster_sin_snapshot(self):
        # Sin snapshot no hay asientos que actualizar (Json {}: la
        # forma de estos BRC no está en el material ni en la captura).
        tr = self._traductor()
        for i, pid in enumerate(("SitDownBRC", "StandUpBRC",
                                 "OtherLeaveRoomBRC")):
            tr.feed_packet(paquete_cspacket(rec(
                "roster-%d" % i, pid, {})))
        stats = tr.stats()
        self.assertEqual(stats["descartados_por_motivo"].get(
            "roster_sin_snapshot"), 3, stats)

    def test_roster_con_snapshot_se_registra_sin_aplicar(self):
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        self.assertTrue(tr.snapshot_sent)
        asientos_antes = list(tr.snapshot_seats)
        tr.feed_packet(paquete_cspacket(rec(
            "roster-1", "SitDownBRC", {})))
        stats = tr.stats()
        self.assertEqual(stats["descartados_por_motivo"].get(
            "roster_sin_evento"), 1, stats)
        self.assertEqual(tr.snapshot_seats, asientos_antes)
        self.assertEqual(stats["sent"], 2, stats)  # snapshot + hand_start

    def test_showmycard_motivo_explicito(self):
        # Vivo 2026-12-02/03 (2x en la captura): carta mostrada de
        # otro asiento — descarte con motivo explícito, sin handler
        # nuevo y sin entrar en packetid_sin_mapeo.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "smc-1", "ShowMyCardBRC", {})))
        stats = tr.stats()
        self.assertEqual(
            stats["descartados_por_motivo"].get("otro"), 1, stats)
        self.assertIsNone(
            stats["sin_mapeo_por_packetid"].get("ShowMyCardBRC"),
            stats)

    def test_club_req_como_eco(self):
        # Los REQ de club llegan como ClientToServer: son eco, no
        # club/lobby (el descarte explícito es para los RSP).
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "club-req", "ClubRoomREQ",
            {"clubid": 4951623, "leagueid": 1938},
            direction="ClientToServer")))
        stats = tr.stats()
        self.assertEqual(stats["descartados_por_motivo"].get(
            "eco_cliente_servidor"), 1, stats)


class TestPlegadoMuestras(unittest.TestCase):
    """Segundo plegado: muestras líneas 76-143 de la captura de
    120 s (2026-12-02, juego real; transcritas por la consola
    56a0e748 a ~/workspace/apk_lab/output/capturas/).

    Lo que decide: el snapshot por indicios (sin RoomInfo ni
    TableStatus), el roster con uid/nombre, el pozo como campo, la
    hipótesis del código de carta y los 11 PENDING-SAMPLE.
    """

    # Muestras verbatim de captura_analisis.txt (snake_case, como
    # llegan en vivo). Héroe: Uuid 14070811 (jugador2 del otro
    # emulador; la mesa sentada es roomid 15070724, "Clubinho 30").
    DEALER_VIVO = {
        "start_info": [
            {"seatid": 0, "chips": 560, "squid_mark": 0,
             "squid_chips": 0},
            {"seatid": 1, "chips": 134, "squid_mark": 0,
             "squid_chips": 0},
            {"seatid": 2, "chips": 5244, "squid_mark": 0,
             "squid_chips": 0},
            # Asientos 3-5: el Json del archivo se trunca ("...6");
            # las fichas salen del PacketData decodificado.
            {"seatid": 3, "chips": 3690, "squid_mark": 0,
             "squid_chips": 0},
            {"seatid": 4, "chips": 536, "squid_mark": 0,
             "squid_chips": 0},
            {"seatid": 5, "chips": 5154, "squid_mark": 0,
             "squid_chips": 0}],
        "gameid": "261202103924-15070724-0000152-1",
        "is_in_squid_round": False}
    HANDCARD_VIVO = {"card1": 770, "card2": 1029, "card3": 1034,
                     "card4": 1026, "card5": 515,
                     "can_view_hand": True, "is_allin": False}
    ROUND_HINT_VIVO = {
        "roomtype": 24, "blind": 10, "ante": 0, "roomid": 15070724,
        "clubid": 4951623, "last_time": 18,
        "room_name": "Clubinho 30", "club_name": "Liga Fantasma",
        "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
        "room_type": "OMAHA_ROOM",
        "game_mode": "GAME_MODE_PLO_5_CARDS_CALLTIME", "ppsrid": 242,
        "15": [0]}
    SHOW_HAND_VIVO = {
        "info": [{"seatid": 1, "card1": 780, "card2": 265, "card3": 775,
                  "card4": 777, "card5": 774},
                 {"seatid": 4, "card1": 776, "card2": 778, "card3": 523,
                  "card4": 781, "card5": 1030}],
        "win_rate_enable": True, "4": [0]}
    SITDOWN_VIVO = {
        "seatid": 1, "chips": 0,
        "brief": {"uid": 13409385, "name": "Str4ng3rbjj",
                  "icon_url": "https://alicdn.pppoker.club/poker/"
                              "resource/head_astronaut.png",
                  "certification": 0},
        "status": {"seatid": 1,
                   "player": {"uid": 13409385, "name": "Str4ng3rbjj",
                              "icon_url": "https://alicdn.pppoker.club/"
                                          "poker/resource/"
                                          "head_astronaut.png",
                              "certification": 0},
                   "country": "BR", "vip_level": 0,
                   "clubid": 5000093, "club_name": "JOKER VIP ",
                   "status": 1, "calltime_info": {}}}
    WINNER_VIVO = {
        # winner[] visible en el Json del archivo; current_profit
        # completo sale del PacketData decodificado (el Json del
        # archivo está truncado por el analizador, no por el
        # tráfico: profit/current_profit traen los 6 asientos).
        "winner": [{"seatid": 2, "poolid": 0, "chips": 138,
                    "type": "TYPE_TWO_PAIRS", "insurance_chips": 0,
                    "uid": 9672962, "evchop_chips": 0,
                    "evchop_profit": 0, "user_evchop_profit": 0,
                    "evchop_fee": 0, "plolo_win_type": "",
                    "board_index": 0, "16": [78], "18": [0]}],
        "profit": [{"seatid": 4, "chips": -10, "insurance_chips": 0,
                    "seven_deuce_win": False, "seven_deuce_reward": 0,
                    "jackpot_fee": 0},
                   {"seatid": 2, "chips": 78, "insurance_chips": 0,
                    "seven_deuce_win": False, "seven_deuce_reward": 0,
                    "jackpot_fee": 0}],
        "current_profit": [
            {"seatid": 4, "uid": 3847335, "current_profit": -464},
            {"seatid": 2, "uid": 9672962, "current_profit": 3144},
            {"seatid": 3, "uid": 13657947, "current_profit": 2690},
            {"seatid": 1, "uid": 13845589, "current_profit": -366},
            {"seatid": 5, "uid": 14030516, "current_profit": 4154},
            {"seatid": 0, "uid": 14070811, "current_profit": -7040}]}
    ROUND_OVER_VIVO = {"pool": [150]}
    ROUND_START_VIVO = {"stage": "ROUND_PRE_FLOP", "cur_blind": 5}

    def _traductor(self, aplicados=None):
        def falso_apply(device_id, event):
            if aplicados is not None:
                aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        return CcTranslator(device_id="jugador1",
                            apply=falso_apply, card_codec=codec)

    def _rec_vivo(self, pid, uuid, packet_id, js,
                  direction="ServerToClient"):
        """Un registro vivo (Uuid real de la captura, no 1001)."""
        return {"Date": "2026-12-02T20:20:47", "Pid": pid, "Uuid": uuid,
                "PacketId": packet_id, "PacketDirection": direction,
                "PacketData": "cHBw", "location": "Table", "Json": js}

    def test_codec_confirmado_15_enteros(self):
        # El codec CONFIRMADO en vivo (sesión 2026-12-02 ~23:42-23:47
        # CST, mesa 15084276, PLO5): entero = palo*256+rango; palo
        # 1=diamantes, 2=tréboles, 3=corazones, 4=picas; rango =
        # valor (J=11, Q=12, K=13, A=14). Los 15 enteros de la
        # muestra (héroe + showdown) decodifican así, 20/20 en 4
        # manos + flop/turn/river de la mano 6.
        esperados = {770: "2h", 1029: "5s", 1034: "Ts", 1026: "2s",
                     515: "3c", 780: "Qh", 265: "9d", 775: "7h",
                     777: "9h", 774: "6h", 776: "8h", 778: "Th",
                     523: "Jc", 781: "Kh", 1030: "6s"}
        for code, carta in esperados.items():
            self.assertEqual(carta_ppp_desde_codigo(code), carta, code)
            self.assertEqual(CC_CARD_MAP[code], carta, code)
        self.assertEqual(len(CC_CARD_MAP), 52)
        # La aritmética: (palo, rango) de cada entero.
        self.assertEqual(descomponer_codigo_carta(770), (3, 2))
        self.assertEqual(descomponer_codigo_carta(1030), (4, 6))
        self.assertEqual(descomponer_codigo_carta(782), (3, 14))
        self.assertEqual(carta_ppp_desde_codigo(782), "Ah")
        # Fuera del codec: carta nula, rango 0/1, palo 0/5.
        for malo in (0, 2, 256, 1024, 1280, -5, "770"):
            self.assertIsNone(carta_ppp_desde_codigo(malo), malo)
            self.assertIsNone(descomponer_codigo_carta(malo), malo)
        # Sin mapa explícito, 770 no se traduce (PppCardCodec()
        # vacío = sin codec); con el mapa confirmado, sí.
        self.assertIsNone(PppCardCodec().translate(770))
        self.assertEqual(PppCardCodec(CC_CARD_MAP).translate(770),
                         "2h")

    def test_roomid_de_gameid(self):
        tr = self._traductor()
        self.assertEqual(tr._roomid_de_gameid(
            "261202103924-15070724-0000152-1"), 15070724)
        for malo in (None, "", "sin-guiones", "a-b-c", "x-abc-1",
                     "1-2"):
            self.assertIsNone(tr._roomid_de_gameid(malo), malo)

    def test_round_hint_corbora_roomid_y_variante(self):
        # DealerInfoRSP + RoundHint: roomid confirmado (gameid y
        # RoundHint coinciden) y variante PLO5 del string. El
        # snapshot NO se emite todavía: falta el roster del héroe.
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-dealer", 14070811, "DealerInfoRSP",
                dict(self.DEALER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-hint", 14070811, "RoundHintMultipleTableRSP",
                dict(self.ROUND_HINT_VIVO))))
        self.assertEqual(tr._roomid_confirmado(), 15070724)
        self.assertEqual(tr.stats()["pistas"]["variante_pista"], "PLO5")
        self.assertEqual(tr.stats()["descartados_por_motivo"].get(
            "pista_mesa"), 1)
        self.assertFalse(tr.snapshot_sent)

    def test_round_hint_sin_corroboracion_no_confirma(self):
        # gameid 15070724 contra RoundHint de otra mesa: sin
        # coincidencia no hay roomid (no se inventa huella).
        tr = self._traductor()
        hint_otro = dict(self.ROUND_HINT_VIVO, roomid=99999999)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-dealer", 14070811, "DealerInfoRSP",
                dict(self.DEALER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-hint", 14070811, "RoundHintMultipleTableRSP",
                hint_otro)))
        self.assertIsNone(tr._roomid_confirmado())
        self.assertFalse(tr.snapshot_sent)

    def test_round_hint_variante_desconocida_no_inventa(self):
        # Roster ya sembrado (WinnerRSP) para aislar la variante:
        # un game_mode string que no es de las 5 variantes del
        # cerebro no construye snapshot (no se disfraza).
        tr = self._traductor()
        hint_raro = dict(self.ROUND_HINT_VIVO,
                         game_mode="GAME_MODE_ALGO_RARO")
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-win", 14070811, "WinnerRSP",
                dict(self.WINNER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-dealer", 14070811, "DealerInfoRSP",
                dict(self.DEALER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-hint", 14070811, "RoundHintMultipleTableRSP",
                hint_raro)))
        self.assertFalse(tr.snapshot_sent)

    def test_sitdown_guarda_uid_y_nombre(self):
        # La muestra SÍ trae uid+name: el roster los guarda aunque
        # no haya snapshot (el dato queda retenido, ya no se pierde).
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-sit", 14070811, "SitDownBRC",
                dict(self.SITDOWN_VIVO))))
        self.assertEqual(tr._roster[1], {"uid": 13409385,
                                         "name": "Str4ng3rbjj",
                                         "chips": 0})
        self.assertEqual(tr._roster_by_uid[13409385], 1)
        self.assertEqual(tr.stats()["descartados_por_motivo"].get(
            "roster_sin_snapshot"), 1)

    def test_standup_y_leave_quitan_del_roster(self):
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "v-sit", 14070811, "SitDownBRC", dict(self.SITDOWN_VIVO))))
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "v-up", 14070811, "StandUpBRC", {"seatid": 1})))
        self.assertEqual(tr._roster, {})
        self.assertEqual(tr._roster_by_uid, {})
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "v-sit2", 14070811, "SitDownBRC", dict(self.SITDOWN_VIVO))))
        # La muestra viva trae uid 13845589 (otro jugador que sale);
        # aquí sale el sentado, para probar la vía por uid.
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "v-leave", 14070811, "OtherLeaveRoomBRC",
            {"uid": 13409385})))
        self.assertEqual(tr._roster, {})
        self.assertEqual(tr._roster_by_uid, {})

    def test_winner_siembra_roster_sin_mano_activa(self):
        # WinnerRSP sin mano activa: la mano no se cierra (no hay
        # hand_start), pero el current_profit SIEMBRA el roster:
        # los 6 asientos con su uid, héroe 14070811 en el asiento 0
        # (decodificado del PacketData de la muestra).
        tr = self._traductor()
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "v-win", 14070811, "WinnerRSP",
                dict(self.WINNER_VIVO))))
        self.assertEqual(len(tr._roster), 6)
        self.assertEqual(tr._roster[0]["uid"], 14070811)
        self.assertEqual(tr._roster_by_uid[14070811], 0)
        self.assertEqual(tr._roster[2]["uid"], 9672962)
        self.assertEqual(tr.stats()["descartados_por_motivo"].get(
            "sin_mano_activa"), 1)

    def test_roster_con_snapshot_actualiza_sin_reemitir(self):
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        self.assertTrue(tr.snapshot_sent)
        tr.feed_packet(paquete_cspacket(rec(
            "roster-2", "SitDownBRC",
            {"seatid": 4, "chips": 3000,
             "brief": {"uid": 1004, "name": "Nuevo"},
             "status": {"seatid": 4,
                        "player": {"uid": 1004, "name": "Nuevo"}}})))
        stats = tr.stats()
        self.assertEqual(stats["descartados_por_motivo"].get(
            "roster_sin_evento"), 1, stats)
        self.assertEqual(tr._roster[4]["uid"], 1004)
        self.assertEqual(stats["sent"], 2, stats)  # snapshot + hand_start

    def test_pool_anotado(self):
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "po-1", "RoundOverBRC", {"pool": [150]})))
        self.assertEqual(tr._last_pool, [150])
        self.assertEqual(tr.stats()["descartados_por_motivo"].get(
            "no_evento_mano"), 1)

    def test_snapshot_por_pista_en_la_segunda_mano(self):
        # Re-juego de la mano completa de la captura (f1): mano 1
        # en arranque en frío (sin RoomInfo/TableStatus, roster
        # vacío) y mano 2 con el roster ya sembrado por el
        # WinnerRSP de la mano 1. El lobby (ClubRoomRSP, roomid
        # 15088005) va primero: no es la mesa sentada.
        aplicados = []
        tr = self._traductor(aplicados)
        hero = 14070811

        def vivo(pid, packet_id, js):
            return self._rec_vivo(pid, hero, packet_id, js)

        with contextlib.redirect_stdout(io.StringIO()):
            # El lobby va primero (mismo Uuid que el resto: un
            # traductor solo ve los paquetes de SU pantalla).
            tr.feed_packet(paquete_cspacket(vivo(
                "m0-lob", "ClubRoomRSP",
                dict(TestPlegadoCaptura.CLUB_ROOM_RSP_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-dealer", "DealerInfoRSP", dict(self.DEALER_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-hc", "HandCardRSP", dict(self.HANDCARD_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-hint", "RoundHintMultipleTableRSP",
                dict(self.ROUND_HINT_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-rs", "RoundStartBRC", dict(self.ROUND_START_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-act", "ActionBRC",
                {"seatid": 1, "action_type": "ACTION_CHECK",
                 "chips": 0, "hand_chips": 134})))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-an", "ActionNotifyBRC",
                {"seatid": 2, "call_need_chips": 0, "min_chipin": 10,
                 "max_chipin": 150, "5": [2]})))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-ro", "RoundOverBRC", dict(self.ROUND_OVER_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-win", "WinnerRSP", dict(self.WINNER_VIVO))))
            tr.feed_packet(paquete_cspacket(vivo(
                "m1-sh", "ShowHandRSP", dict(self.SHOW_HAND_VIVO))))
        # Mano 1: nada aplicado; el roster quedó sembrado y el pozo
        # anotado, con el roomid confirmado por tres fuentes.
        self.assertFalse(tr.snapshot_sent)
        self.assertEqual(tr.stats()["sent"], 0)
        self.assertEqual(len(tr._roster), 6)
        self.assertEqual(tr._roster[0]["uid"], 14070811)
        self.assertEqual(tr._last_pool, [150])
        self.assertEqual(tr._roomid_confirmado(), 15070724)
        # Mano 2: mismo roomid, gameid nuevo (construido para la
        # prueba con el formato observado: <ts>-<roomid>-<seq>-<n>).
        dealer2 = dict(self.DEALER_VIVO,
                       gameid="261202103925-15070724-0000153-1")
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(vivo(
                "m2-dealer", "DealerInfoRSP", dealer2)))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshot), 1)
        # La huella es el roomid del gameid (15070724), NO el del
        # lobby (15088005).
        self.assertEqual(snapshot[0]["table_key"], 15070724)
        self.assertEqual(snapshot[0]["variant"], "PLO5")
        self.assertEqual(snapshot[0]["bb"], 10)
        self.assertEqual(snapshot[0]["sb"], 5)
        self.assertEqual(snapshot[0]["num_seats"], 6)
        asientos = snapshot[0]["seats"]
        self.assertEqual(len(asientos), 6)
        yo = [s for s in asientos if s["kind"] == "yo"]
        # El héroe es seatid 0 en el tráfico: asiento 1 del contrato.
        self.assertEqual([(s["seat"], s["stack"]) for s in yo],
                         [(1, 560)])
        # El snapshot está, pero la mano NO se abre: ESTE fixture
        # (DealerInfoRSP transcrito de la muestra) no trae el campo
        # dealer, así que el button no tiene fuente aquí. El
        # tráfico vivo SÍ lo trae (DealerInfoRSP.dealer, 0-based;
        # ver test_button_de_dealer_info_rsp): el retenido por
        # "sin button" solo se da cuando el campo falta. El
        # candidato a hand_id se conserva para el reintento (no
        # "sin hand_id").
        self.assertFalse(tr.hand_active)
        motivos = [u["reason"] for u in tr.stats()["untranslated"]]
        self.assertTrue(any("sin button" in m for m in motivos),
                        motivos)
        self.assertFalse(any("sin hand_id" in m for m in motivos),
                         motivos)
        # ShowHandRSP de la mano 2: con snapshot, pero el codec de
        # la prueba es MAPA_PRUEBA (no el confirmado) y sus códigos
        # no están en él: las cartas no se guardan a medias, quedan
        # pendientes de codec y el registro se descarta con motivo.
        tr.feed_packet(paquete_cspacket(vivo(
            "m2-sh", "ShowHandRSP", dict(self.SHOW_HAND_VIVO))))
        self.assertEqual(tr._shown_cards, {})
        self.assertGreaterEqual(
            tr.stats()["cartas_pendientes_codec"], 1)


class TestMapaConfirmadoEnVivo(unittest.TestCase):
    """El mapa confirmado + el button + la vía por indicios, con
    datos VIVOS de la sesión 2026-12-02/03 (mesa 15084276, PLO5,
    blinds 0.07/0.14; captura /tmp/cc-live.pcap en la caja).

    Verificado en el pcap (20.524 paquetes): RoomInfo 0 y
    TableStatus 0 en toda la captura (incluida la re-entrada
    completa de jugador2) — el camino limpio no existe. Cada mano
    trae DOS DealerInfoRSP: el primero parcial (sin dealer) y el
    segundo completo con dealer/small_blind/big_blind (37/37
    manos). El button rota +1 por mano (foto de Hugo: mano #476
    dealer=3, siguiente dealer=4, SB=5, BB=0 héroe).
    """

    HERO = 14070159  # jugador1, Uuid del juego
    ROOMID = 15084276
    GAMEID_471 = "261202202334-15084276-0000471-1"

    START_INFO_VIVO = [
        {"seatid": 0, "chips": 560, "isInGame": True},
        {"seatid": 1, "chips": 134, "isInGame": True},
        {"seatid": 2, "chips": 5244, "isInGame": True},
        {"seatid": 3, "chips": 3690, "isInGame": True},
        {"seatid": 4, "chips": 536, "isInGame": True},
        {"seatid": 5, "chips": 5154, "isInGame": True}]

    ROUND_HINT_VIVO = {
        "roomtype": 24, "blind": 7, "ante": 0, "roomid": 15084276,
        "room_name": "PLO5 100BB", "seat_num": 6,
        "room_mode": "ROOM_MODE_CLUB", "room_type": "OMAHA_ROOM",
        # En vivo NO lleva el sufijo _CALLTIME de la muestra
        # transcrita: "GAME_MODE_PLO_5_CARDS" a secas (51x).
        "game_mode": "GAME_MODE_PLO_5_CARDS"}

    WINNER_VIVO = {
        "winner": [{"seatid": 2, "poolid": 0, "chips": 138,
                    "type": "TYPE_TWO_PAIRS", "uid": 9672962}],
        "current_profit": [
            {"seatid": 0, "uid": 14070159, "current_profit": -7040},
            {"seatid": 1, "uid": 13845589, "current_profit": -366},
            {"seatid": 2, "uid": 9672962, "current_profit": 3144},
            {"seatid": 3, "uid": 13657947, "current_profit": 2690},
            {"seatid": 4, "uid": 3847335, "current_profit": -464},
            {"seatid": 5, "uid": 14030516, "current_profit": 4154}]}

    def _dealer(self, gameid, completo=True, dealer=3):
        js = {"start_info": [dict(s) for s in self.START_INFO_VIVO],
              "gameid": gameid, "is_in_squid_round": False}
        if completo:
            js["dealer"] = dealer
            js["small_blind"] = (dealer + 1) % 6
            js["big_blind"] = (dealer + 2) % 6
        return js

    def _traductor(self, aplicados=None):
        def falso_apply(device_id, event):
            if aplicados is not None:
                aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        # Sin codec explícito: el mapa confirmado en vivo es el
        # valor por defecto del traductor.
        return CcTranslator(device_id="jugador1", apply=falso_apply)

    def _rec_vivo(self, pid, packet_id, js, uuid=None):
        return {"Date": "2026-12-02T23:42:47", "Pid": pid,
                "Uuid": self.HERO if uuid is None else uuid,
                "PacketId": packet_id,
                "PacketDirection": "ServerToClient",
                "PacketData": "cHBw", "location": "Table", "Json": js}

    def _abre_mano_por_indicios(self, tr, gameid, dealer=3,
                                hint=None):
        """Preámbulo vivo de una mano por indicios: la mano anterior
        deja _sb_hint=2 (PRE_FLOP) y el roster sembrado (WinnerRSP);
        la mano viva trae DealerInfoRSP parcial + completo y el
        RoundHint. Al final: snapshot + hand_start con button."""
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2})))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-win", "WinnerRSP", dict(self.WINNER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-dealer-parcial", "DealerInfoRSP",
                self._dealer(gameid, completo=False))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-dealer", "DealerInfoRSP",
                self._dealer(gameid, completo=True, dealer=dealer))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-hint", "RoundHintMultipleTableRSP",
                dict(hint if hint is not None
                     else self.ROUND_HINT_VIVO))))

    def test_manos_vivas_2_a_5_decodifican(self):
        # 20/20 cartas de las manos 2-5, foto de Hugo contra los
        # ints del tráfico en el momento.
        manos = [
            ([523, 774, 262, 516, 515],
             ["Jc", "6h", "6d", "4c", "3c"]),
            ([269, 780, 778, 773, 771],
             ["Kd", "Qh", "Th", "5h", "3h"]),
            ([526, 270, 1037, 524, 773],
             ["Ac", "Ad", "Ks", "Qc", "5h"]),
            ([526, 265, 1030, 261, 259],
             ["Ac", "9d", "6s", "5d", "3d"])]
        for i, (codes, esperadas) in enumerate(manos):
            aplicados = []
            tr = self._traductor(aplicados)
            for registro in mano_plo5_legal()[:3]:
                tr.feed_packet(paquete_cspacket(registro))
            tr.feed_packet(paquete_cspacket(rec(
                "vivo-hc-%d" % i, "HandCardRSP",
                {"card1": codes[0], "card2": codes[1],
                 "card3": codes[2], "card4": codes[3],
                 "card5": codes[4], "canViewHand": True})))
            hero = [e for e in aplicados if e["type"] == "hero_cards"]
            self.assertEqual(len(hero), 1, (i, tr.stats()))
            self.assertEqual(hero[0]["cards"], esperadas, i)
            self.assertEqual(tr.stats()["codec_missing"], [])

    def test_mano_6_y_su_board(self):
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-hc-6", "HandCardRSP",
            {"card1": 779, "card2": 522, "card3": 1033,
             "card4": 264, "card5": 770, "canViewHand": True})))
        hero = [e for e in aplicados if e["type"] == "hero_cards"]
        self.assertEqual(hero[0]["cards"],
                         ["Jh", "Tc", "9s", "8d", "2h"])
        # El board llega por el mismo codec en RoundStartBRC con
        # stages string; turn/river traen SOLO la carta nueva.
        for stage, board, _ in (
                ("ROUND_FLOP", [258, 267, 262], None),
                ("ROUND_TURN", [775], None),
                ("ROUND_RIVER", [263], None)):
            tr.feed_packet(paquete_cspacket(rec(
                "vivo-rs-" + stage, "RoundStartBRC",
                {"stage": stage, "board": board, "cur_blind": 2})))
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual([(b["street"], b["cards"]) for b in boards],
                         [("flop", ["2d", "Jd", "6d"]),
                          ("turn", ["7h"]), ("river", ["7d"])])

    def test_flop_vivo_mano_453(self):
        # El flop de la mano 453 (gameid ...-15084276-0000453-1):
        # [1038, 521, 266] = As 9c Td.
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-rs-flop", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [1038, 521, 266],
             "cur_blind": 2})))
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual([(b["street"], b["cards"]) for b in boards],
                         [("flop", ["As", "9c", "Td"])])

    def test_showdown_vivo_decodifica(self):
        aplicados = []
        tr = self._traductor(aplicados)
        self._abre_mano_por_indicios(tr, self.GAMEID_471)
        self.assertTrue(tr.snapshot_sent)
        self.assertTrue(tr.hand_active)
        # ShowHandRSP vivo (muestra transcrita, asientos 1 y 4):
        # con el mapa confirmado ya no quedan pendientes.
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "h1-sh", "ShowHandRSP",
            {"info": [{"seatid": 1, "card1": 780, "card2": 265,
                      "card3": 775, "card4": 777, "card5": 774},
                     {"seatid": 4, "card1": 776, "card2": 778,
                      "card3": 523, "card4": 781, "card5": 1030}],
             "win_rate_enable": True})))
        self.assertEqual(tr._shown_cards,
                         {2: ["Qh", "9d", "7h", "9h", "6h"],
                          5: ["8h", "Th", "Jc", "Kh", "6s"]})
        self.assertEqual(tr.stats()["cartas_pendientes_codec"], 0)

    def test_button_dos_dealer_info_rsp(self):
        # Vía por indicios (sin TableStatus: su dIdx abriría la
        # mano). El parcial (sin dealer) construye el snapshot pero
        # retiene el hand_start con "sin button todavía"; el
        # completo (dealer=3) lo abre con button=4 (contrato
        # 1-based).
        aplicados = []
        tr = self._traductor(aplicados)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2})))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-win", "WinnerRSP", dict(self.WINNER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-hint", "RoundHintMultipleTableRSP",
                dict(self.ROUND_HINT_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-dealer-parcial", "DealerInfoRSP",
                self._dealer(self.GAMEID_471, completo=False))))
        self.assertTrue(tr.snapshot_sent)
        self.assertFalse(tr.hand_active)
        motivos = [u["reason"] for u in tr.stats()["untranslated"]]
        self.assertTrue(any("sin button todavía" in m for m in motivos),
                        motivos)
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "h1-dealer", "DealerInfoRSP",
            self._dealer(self.GAMEID_471, completo=True, dealer=3))))
        self.assertTrue(tr.hand_active)
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0]["button"], 4)

    def test_ciegas_por_posteos_y_cur_blind(self):
        # PRE_FLOP cur_blind=2 deja _sb_hint=2; los posteos
        # ACTION_SB/ACTION_BB dejan _sb_post/_bb_post.
        tr = self._traductor()
        tr.feed_packet(paquete_cspacket(rec(
            "vivo-rs-pre", "RoundStartBRC",
            {"stage": "ROUND_PRE_FLOP", "cur_blind": 2})))
        self.assertEqual(tr._sb_hint, 2)
        for registro in mano_plo5_legal():
            tr.feed_packet(paquete_cspacket(registro))
        self.assertEqual(tr._sb_post, 10)
        self.assertEqual(tr._bb_post, 20)

    def test_finish_round_hint_corbora_roomid(self):
        # Sin RoundHint de ESTA mesa: la variante llega por el
        # RoomInfo (gameMode 10, sin roomid: no corrobora por sí
        # solo) y el roomid lo confirma el FinishRoundHintRSP
        # (solo {"roomid": N}). Un RoundHint de OTRA mesa (roomid
        # distinto) ya no se guarda ni aporta variante (vivo
        # 2026-12-03: la variante sale solo del RoundHint con
        # roomid igual al del gameid).
        aplicados = []
        tr = self._traductor(aplicados)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-room", "RoomInfo",
                {"gameMode": 10, "seatNum": 6, "blind": 2})))
        hint_otra = dict(self.ROUND_HINT_VIVO, roomid=99999999)
        self._abre_mano_por_indicios(tr, self.GAMEID_471,
                                     hint=hint_otra)
        self.assertFalse(tr.snapshot_sent)
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "h1-frh", "FinishRoundHintRSP",
            {"roomid": self.ROOMID})))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot[0]["table_key"], self.ROOMID)
        self.assertEqual(snapshot[0]["variant"], "PLO5")
        self.assertTrue(tr.hand_active)
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(starts[0]["button"], 4)

    def test_historial_corbora_roomid(self):
        # HandsListV2RSP: game_ids con el roomid en el 2º segmento.
        # La variante llega por el RoomInfo (gameMode 10, sin
        # roomid: no corrobora por sí solo); el roomid lo confirma
        # el historial (un RoundHint de otra mesa ya no aporta
        # variante, ver test_finish_round_hint_corbora_roomid).
        aplicados = []
        tr = self._traductor(aplicados)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-room", "RoomInfo",
                {"gameMode": 10, "seatNum": 6, "blind": 2})))
        hint_otra = dict(self.ROUND_HINT_VIVO, roomid=99999999)
        self._abre_mano_por_indicios(tr, self.GAMEID_471,
                                     hint=hint_otra)
        self.assertFalse(tr.snapshot_sent)
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "h1-hist", "HandsListV2RSP",
            {"begin": "0",
             "game_ids": ["261202202334-15084276-0000470-1",
                          "261202202334-15084276-0000469-1",
                          "261202202334-15084276-0000468-1"]})))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(snapshot[0]["table_key"], self.ROOMID)
        # El historial también corrobora vía HandsInfoRSP (id).
        self.assertEqual(tr.stats()["pistas"]["roomid_historial"],
                         self.ROOMID)

    def test_historial_gameids_mezclados_no_corroboran(self):
        tr = self._traductor()
        self.assertIsNone(tr._roomid_de_gameids([]))
        self.assertIsNone(tr._roomid_de_gameids(
            ["261202202334-15084276-0000470-1",
             "261202202334-15081102-0000281-1"]))
        self.assertEqual(tr._roomid_de_gameids(
            ["261202202334-15084276-0000470-1",
             "261202202334-15084276-0000469-1"]), 15084276)

    def test_bomba_marca_la_mano_siguiente(self):
        # Camino común (desfase documentado): la mano bomba se abre
        # con kind normal (el BombPotStartBRC llega ~11 ms DESPUÉS
        # del DealerInfoRSP) y la SIGUIENTE sale marcada bomba.
        aplicados = []
        tr = self._traductor(aplicados)
        for registro in mano_plo5_legal()[:3]:
            tr.feed_packet(paquete_cspacket(registro))
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        # Sin kind explícito el evento va SIN hand_kind (el receptor
        # lo resuelve): la mano normal no lleva la clave.
        self.assertIsNone(starts[0].get("hand_kind"))
        tr.feed_packet(paquete_cspacket(rec(
            "bomb-1", "BombPotStartBRC",
            {"bombpotTimes": 2, "handCard": {}, "actions": []})))
        self.assertEqual(tr.pending_hand_kind, "bomba")
        for registro in mano_plo5_legal()[3:]:
            tr.feed_packet(paquete_cspacket(registro))
        self.assertFalse(tr.hand_active)
        dealer2 = dict(mano_plo5_legal()[2]["Json"])
        dealer2["gameid"] = "game-cc-plo5-002"
        dealer2["dealer"] = 3
        tr.feed_packet(paquete_cspacket(
            rec("cc-101", "DealerInfoRSP", dealer2)))
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[1]["hand_kind"], "bomba")
        self.assertEqual(starts[1]["button"], 4)

    def test_bomba_tardia_abre_con_kind_bomba(self):
        # Si el snapshot se completa DESPUÉS del BombPotStartBRC
        # (aquí: el RoundHint llega tarde), la mano se abre ya
        # marcada bomba: el kind cae en la mano correcta.
        aplicados = []
        tr = self._traductor(aplicados)
        with contextlib.redirect_stdout(io.StringIO()):
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2})))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h0-win", "WinnerRSP", dict(self.WINNER_VIVO))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-dealer-parcial", "DealerInfoRSP",
                self._dealer(self.GAMEID_471, completo=False))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-dealer", "DealerInfoRSP",
                self._dealer(self.GAMEID_471, completo=True,
                             dealer=3))))
            tr.feed_packet(paquete_cspacket(self._rec_vivo(
                "h1-bomb", "BombPotStartBRC",
                {"roomid": self.ROOMID, "bombpotTimes": 2,
                 "handCard": {}, "actions": []})))
        self.assertFalse(tr.snapshot_sent)
        self.assertFalse(tr.hand_active)
        self.assertEqual(tr.pending_hand_kind, "bomba")
        tr.feed_packet(paquete_cspacket(self._rec_vivo(
            "h1-hint", "RoundHintMultipleTableRSP",
            dict(self.ROUND_HINT_VIVO))))
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0]["hand_kind"], "bomba")
        self.assertEqual(starts[0]["button"], 4)

    def test_variante_strings_vivas(self):
        # En vivo las dos mesas reportan GAME_MODE_PLO_5_CARDS
        # (sin _CALLTIME): la bomba no cambia el string.
        self.assertEqual(_game_mode_variant(
            "GAME_MODE_PLO_5_CARDS_CALLTIME"), "PLO5")
        self.assertEqual(_game_mode_variant(
            "GAME_MODE_PLO_5_CARDS"), "PLO5")
        self.assertEqual(_game_mode_variant(
            "GAME_MODE_PLO_6_CARDS_CALLTIME"), "PLO6")
        self.assertEqual(_game_mode_variant(
            "GAME_MODE_ALGO_RARO"), "GAME_MODE_ALGO_RARO")


class TestDobleBoard(unittest.TestCase):
    """PLO6 doble board (mesa 15101584, jugador2, vivo 2026-12-03).

    Datos reales del informe report_plo6_doble_datos.md (§2, §12):
    la entrada trae el RoomInfo completo en EnterRoomRSP campo 6
    (blind=1 -> SB=1, BB=2; additionalBoard=1 -> doble board); el
    segundo board llega en RoundStartBRC.second_board; las cartas
    del héroe, en BombPotStartBRC.hand_card (HandCardRSP = 0 en
    esta mesa: todas sus manos son bomba)."""

    ROOMID = 15101584
    HERO = 14070811
    GAMEID_321 = "261203063141-15101584-0000321-1"

    ROOM_DOBLE = {
        "roomid": 15101584, "roomName": "🔥💣PL6 50BB💣",
        "blind": 1, "ante": 0, "minBuyin": 100, "seatNum": 5,
        "roomType": 1, "gameMode": 18, "roomMode": 3,
        "bombpotType": 1, "cycleBombpotHands": 1,
        "cycleBombpotSeconds": 0, "handsToBombpot": 1,
        "isInBombpot": True, "additionalBoard": 1,
        "bombpotAdditionalBoard": 0, "minBombTimes": 3,
        "maxBombTimes": 5, "clubid": 1612287,
        "clubName": "ADMIN PPSR", "defaultBuyin": 100,
        "maxBuyin": 400}

    START_INFO_321 = [
        {"seatid": 1, "chips": 293, "isInGame": True},
        {"seatid": 2, "chips": 290, "isInGame": True},
        {"seatid": 3, "chips": 154, "isInGame": True},
        {"seatid": 4, "chips": 700, "isInGame": True},
        {"seatid": 0, "chips": 993, "isInGame": True}]

    # --- mini codificador protobuf (solo para el EnterRoomRSP) ---
    _ROOM_FIELDS = [
        ("roomid", 1, "varint"), ("roomName", 2, "string"),
        ("blind", 4, "long"), ("ante", 5, "long"),
        ("minBuyin", 6, "long"), ("seatNum", 9, "varint"),
        ("roomType", 11, "varint"), ("clubid", 17, "varint"),
        ("defaultBuyin", 19, "long"), ("maxBuyin", 22, "long"),
        ("clubName", 26, "string"), ("roomMode", 35, "varint"),
        ("gameMode", 38, "varint"), ("bombpotType", 72, "varint"),
        ("cycleBombpotHands", 73, "varint"),
        ("cycleBombpotSeconds", 74, "varint"),
        ("handsToBombpot", 75, "varint"),
        ("isInBombpot", 77, "bool"), ("minBombTimes", 78, "varint"),
        ("maxBombTimes", 79, "varint"),
        ("bombpotAdditionalBoard", 80, "varint"),
        ("additionalBoard", 81, "varint"),
    ]

    @staticmethod
    def _pb_varint(n):
        n &= (1 << 64) - 1
        out = bytearray()
        while True:
            b = n & 0x7F
            n >>= 7
            if n:
                out.append(b | 0x80)
            else:
                out.append(b)
                return bytes(out)

    @classmethod
    def _pb_field(cls, number, kind, value):
        tag = cls._pb_varint((number << 3) | (2 if kind in
                                              ("string", "msg")
                                              else 0))
        if kind in ("varint", "bool"):
            return tag + cls._pb_varint(1 if value is True else
                                        0 if value is False else value)
        if kind == "long":
            return tag + cls._pb_varint(value & ((1 << 64) - 1))
        if kind == "string":
            raw = str(value).encode("utf-8")
            return tag + cls._pb_varint(len(raw)) + raw
        return tag + cls._pb_varint(len(value)) + value  # msg

    @classmethod
    def _enter_room(cls, pid, room):
        """EnterRoomRSP real: Json {"code": 0} + PacketData con el
        RoomInfo en el campo 6 (protobuf)."""
        raw = b"".join(cls._pb_field(number, kind, room[key])
                       for key, number, kind in cls._ROOM_FIELDS
                       if key in room)
        payload = cls._pb_field(6, "msg", raw)
        return {"Date": "2026-12-03T00:40:50", "Pid": pid,
                "Uuid": cls.HERO, "PacketId": "pb.EnterRoomRSP",
                "PacketDirection": "ServerToClient",
                "PacketData": base64.b64encode(payload).decode("ascii"),
                "location": "Table", "Json": {"code": 0}}

    @classmethod
    def _rec_doble(cls, pid, packet_id, js):
        return {"Date": "2026-12-03T00:41:00", "Pid": pid,
                "Uuid": cls.HERO, "PacketId": packet_id,
                "PacketDirection": "ServerToClient",
                "PacketData": "cHBw", "location": "Table", "Json": js}

    @classmethod
    def _dealer_321(cls, completo=True):
        js = {"start_info": [dict(s) for s in cls.START_INFO_321],
              "gameid": cls.GAMEID_321, "is_in_squid_round": False}
        if completo:
            js["dealer"] = 0
            js["small_blind"] = 1
            js["big_blind"] = 2
        return js

    @classmethod
    def _round_hint_doble(cls):
        # Vivo §5: game_mode PLO6 sin marca de doble board.
        return {"roomid": cls.ROOMID, "room_name": "🔥💣PL6 50BB💣",
                "blind": 3, "ante": 0, "seat_num": 5,
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_6_CARDS",
                "clubid": 1612287, "club_name": "ADMIN PPSR",
                "room_mode": "ROOM_MODE_CLUB"}

    @classmethod
    def _bomb_321(cls):
        # Vivo §4/§6: hand_card 6 cartas (K♥ 9♦ Q♦ 5♥ 7♠ 3♠),
        # bombpot_times=5 -> ante 10 fichas; cur_blind=1 (SB).
        return {"roomid": cls.ROOMID, "bombpot_times": 5,
                "hand_card": {"card1": 781, "card2": 265,
                              "card3": 268, "card4": 773,
                              "card5": 1031, "card6": 1027},
                "actions": [],
                "start_brc": {"cur_blind": 1}}

    @classmethod
    def _sit_down_heroe(cls):
        # Vivo 2026-12-03 00:40:55: el héroe se sienta (seatid 2,
        # uid 14070811, buy-in 100 = 50 BB): siembra el roster.
        return {"seatid": 2, "chips": 100,
                "brief": {"uid": cls.HERO, "name": "pp14070811"},
                "status": {"seatid": 2,
                           "player": {"uid": cls.HERO,
                                      "name": "pp14070811"}}}

    @classmethod
    def _flujo_321(cls, feed, hasta="flop"):
        """La mano #321 real, alimentada por `feed` (un paquete
        CSPacket ya codificado)."""
        feed(paquete_cspacket(
            cls._enter_room("doble-entra", dict(cls.ROOM_DOBLE))))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-sit", "SitDownBRC", cls._sit_down_heroe())))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-dealer-parcial", "DealerInfoRSP",
            cls._dealer_321(completo=False))))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            cls._dealer_321(completo=True))))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-hint", "RoundHintMultipleTableRSP",
            cls._round_hint_doble())))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-bomba", "BombPotStartBRC", cls._bomb_321())))
        feed(paquete_cspacket(cls._rec_doble(
            "doble-flop", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [515, 263, 514],
             "second_board": [1036, 772, 266]})))
        if hasta == "turn":
            feed(paquete_cspacket(cls._rec_doble(
                "doble-turn", "RoundStartBRC",
                {"stage": "ROUND_TURN", "board": [519],
                 "second_board": [774]})))

    def _traductor(self, aplicados):
        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 15101584}

        # Sin codec explícito: el mapa confirmado en vivo (52).
        return CcTranslator(device_id="jugador2", apply=falso_apply)

    def test_entrada_doble_snapshot_plo6_db(self):
        aplicados = []
        tr = self._traductor(aplicados)
        tr.feed_packet(paquete_cspacket(
            self._enter_room("doble-entra", dict(self.ROOM_DOBLE))))
        self.assertEqual(tr._roomid_entrada, self.ROOMID)
        self.assertEqual(tr.room_info["roomid"], self.ROOMID)
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-sit", "SitDownBRC", self._sit_down_heroe())))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer-parcial", "DealerInfoRSP",
            self._dealer_321(completo=False))))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            self._dealer_321(completo=True))))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot[0]["variant"], "PLO6_DB")
        self.assertEqual(snapshot[0]["boards"], 2)
        self.assertEqual(snapshot[0]["sb"], 1)
        self.assertEqual(snapshot[0]["bb"], 2)
        self.assertEqual(snapshot[0]["table_key"], self.ROOMID)
        self.assertEqual(snapshot[0]["num_seats"], 5)
        self.assertEqual(snapshot[0]["format"], "cash")
        self.assertEqual(snapshot[0].get("special_hands"),
                         {"bomba": {"every": "todas"}})
        starts = [e for e in aplicados if e["type"] == "hand_start"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0]["button"], 1)
        self.assertEqual(starts[0]["hand_id"], self.GAMEID_321)
        # Bomba en todas las manos (special_hands every=todas):
        # el kind sale del descriptor, así que la mano es bomba
        # desde la primera (el desfase de ~11 ms del anuncio solo
        # afecta a la bomba periódica).
        self.assertEqual(starts[0]["hand_kind"], "bomba")

    def test_mano_321_flujo_completo_dos_boards(self):
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_321(tr.feed_packet, hasta="turn")
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["boards"]) for e in boards],
            [("flop", [["3c", "7d", "2c"], ["Qs", "4h", "Td"]]),
             ("turn", [["7c"], ["6h"]])])
        hero = [e for e in aplicados if e["type"] == "hero_cards"]
        self.assertEqual(len(hero), 1)
        self.assertEqual(hero[0]["cards"],
                         ["Kh", "9d", "Qd", "5h", "7s", "3s"])
        snapshot = [e for e in aplicados if e["type"] == "snapshot"][0]
        self.assertEqual(snapshot["variant"], "PLO6_DB")
        self.assertEqual(snapshot["boards"], 2)

    def test_callgamebrc_no_envenena(self):
        aplicados = []
        tr = self._traductor(aplicados)
        tr.feed_packet(paquete_cspacket(
            self._enter_room("doble-entra", dict(self.ROOM_DOBLE))))
        self.assertEqual(tr.room_info["roomid"], self.ROOMID)
        # La invitación PLO4 a otra mesa (vivo 2026-12-03 00:41:16):
        # roomid + seatNum + gameMode con forma de RoomInfo.
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-invita", "CallGameBRC",
            {"roomid": 15088227, "seat_num": 6,
             "game_mode": "GAME_MODE_REGULAR"})))
        self.assertEqual(tr.room_info["roomid"], self.ROOMID)
        self.assertEqual(tr.stats()["descartados_por_motivo"].get(
            "otro"), 1)
        self.assertTrue(any("invitación a otra mesa" in u["reason"]
                            for u in tr.stats()["untranslated"]))
        # Y la mesa doble sigue armándose después.
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-sit", "SitDownBRC", self._sit_down_heroe())))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            self._dealer_321(completo=True))))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"][0]
        self.assertEqual(snapshot["variant"], "PLO6_DB")

    def test_roundhint_otra_mesa_no_cambia_variante(self):
        aplicados = []
        tr = self._traductor(aplicados)
        tr.feed_packet(paquete_cspacket(
            self._enter_room("doble-entra", dict(self.ROOM_DOBLE))))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-sit", "SitDownBRC", self._sit_down_heroe())))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            self._dealer_321(completo=True))))
        self.assertTrue(tr.snapshot_sent)
        # RoundHint de OTRA mesa (15081102, PLO5): ni se guarda.
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-hint-otra", "RoundHintMultipleTableRSP",
            {"roomid": 15081102, "room_name": "PL5 50BB",
             "blind": 7, "seat_num": 6,
             "game_mode": "GAME_MODE_PLO_5_CARDS"})))
        self.assertIsNone(tr._round_hint)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"][0]
        self.assertEqual(snapshot["variant"], "PLO6_DB")

    def test_entrada_perdida_second_board_reenruta_a_doble(self):
        # Sin EnterRoomRSP: la mesa se arma por indicios como PLO6
        # de un board (variante PLO6, ciega del cur_blind de la
        # bomba) — sin señal de doble board no se supone _DB. Pero
        # al llegar el segundo board en el flop, la mesa se DETECTA
        # doble en juego: el snapshot se RE-EMITE como PLO6_DB (con
        # el bloque hand que conserva la mano: preflop, boards
        # vacíos, cartas del héroe) y el board de 2 se emite (no se
        # descarta como antes).
        aplicados = []
        tr = self._traductor(aplicados)
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-sit", "SitDownBRC", self._sit_down_heroe())))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer-parcial", "DealerInfoRSP",
            self._dealer_321(completo=False))))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            self._dealer_321(completo=True))))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-hint", "RoundHintMultipleTableRSP",
            self._round_hint_doble())))
        # Sin entrada y sin bomba todavía: sin ciega, sin snapshot.
        self.assertFalse(tr.snapshot_sent)
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-bomba", "BombPotStartBRC", self._bomb_321())))
        self.assertTrue(tr.snapshot_sent)
        snapshots = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["variant"], "PLO6")
        self.assertEqual(snapshots[0]["boards"], 1)
        self.assertEqual(snapshots[0]["sb"], 1)
        self.assertEqual(snapshots[0]["bb"], 2)
        self.assertTrue(tr.hand_active)
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "doble-flop", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [515, 263, 514],
             "second_board": [1036, 772, 266]})))
        snapshots = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshots), 2, aplicados)
        self.assertEqual(snapshots[1]["variant"], "PLO6_DB")
        self.assertEqual(snapshots[1]["boards"], 2)
        # La mano se conserva en el snapshot re-emitido.
        mano = snapshots[1]["hand"]
        self.assertEqual(mano["hand_id"], self.GAMEID_321)
        self.assertEqual(mano["street"], "preflop")
        self.assertEqual(mano["boards"], [[], []])
        self.assertEqual(mano["known_cards"], {"3": [
            "Kh", "9d", "Qd", "5h", "7s", "3s"]})
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["boards"]) for e in boards],
            [("flop", [["3c", "7d", "2c"], ["Qs", "4h", "Td"]])])
        self.assertFalse(any(
            "segundo board" in u["reason"]
            for u in tr.stats()["untranslated"]))
        # Los snapshots siguientes ya declaran _DB (marca en juego).
        self.assertTrue(tr._doble_board_confirmado())

    def test_plo6_sencilla_sigue_plo6(self):
        # Regresión: sin additionalBoard, la mesa es PLO6 de un
        # solo board y el board sencillo se emite normal.
        room = dict(self.ROOM_DOBLE, roomid=15089999,
                    roomName="PL6 100BB", blind=2,
                    additionalBoard=0, bombpotType=0,
                    cycleBombpotHands=10, handsToBombpot=10,
                    isInBombpot=False, minBombTimes=2,
                    maxBombTimes=5)
        aplicados = []
        tr = self._traductor(aplicados)
        tr.feed_packet(paquete_cspacket(
            self._enter_room("sencilla-entra", room)))
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "sencilla-sit", "SitDownBRC", self._sit_down_heroe())))
        dealer = {"start_info": [dict(s) for s in self.START_INFO_321],
                  "gameid": "261203063141-15089999-0000001-1",
                  "is_in_squid_round": False,
                  "dealer": 0, "small_blind": 1, "big_blind": 2}
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "sencilla-dealer", "DealerInfoRSP", dealer)))
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"][0]
        self.assertEqual(snapshot["variant"], "PLO6")
        self.assertEqual(snapshot["boards"], 1)
        self.assertEqual(snapshot["sb"], 2)
        self.assertEqual(snapshot["bb"], 4)
        self.assertEqual(snapshot["table_key"], 15089999)
        tr.feed_packet(paquete_cspacket(self._rec_doble(
            "sencilla-flop", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [515, 263, 514],
             "second_board": []})))
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(len(boards), 1)
        self.assertEqual(boards[0]["cards"], ["3c", "7d", "2c"])
        self.assertNotIn("boards", boards[0])


class TestDobleBoardServidor(TestIngestaServidor):
    """La mano #321 por el receptor real: el snapshot PLO6_DB y
    el evento de 2 boards se aplican (feed_core los acepta)."""

    def test_mano_321_aceptada_por_receptor(self):
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        feed = lambda p: feed_server._cc_ingest_packet("jugador2", p)
        TestDobleBoard._flujo_321(feed, hasta="flop")
        translator = feed_server._CC_TRANSLATORS["jugador2"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"],
                         {"snapshot": 1, "hand_start": 1,
                          "hero_cards": 1, "board": 1}, stats)
        # Dos descartes benignos del flujo vivo: el SitDownBRC
        # llega antes del snapshot (el roster queda retenido) y el
        # DealerInfoRSP parcial aún no trae button (llega el
        # completo después). Nada más se descarta.
        self.assertEqual(
            [(u["packet_id"], u["reason"]) for u in
             stats["untranslated"]],
            [("SitDownBRC", "roster sin snapshot (SitDownBRC): cambio "
             "de asientos sin snapshot previo; el dato queda retenido "
             "para el próximo snapshot"),
             ("DealerInfoRSP", "hand_start sin button todavía: "
             "DealerInfoRSP parcial sin campo dealer (el completo "
             "llega después)")], stats)
        mesa = self._tabla_por_huella("15101584")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO6_DB")
        self.assertEqual(mesa["big_blind"], 2.0)
        self.assertEqual(mesa["num_seats"], 5)
        self.assertEqual(translator.table, int(mesa["id"]))

    def test_entrada_perdida_reenruta_a_doble_y_aconseja(self):
        # Sin EnterRoomRSP (tras un reinicio): la mesa se arma PLO6
        # sencilla por indicios; el flop trae el segundo board ->
        # el snapshot se re-emite como PLO6_DB (la mano se conserva
        # con su bloque hand) y el board de 2 se aplica; con el
        # héroe primero en el turn, el consejo fluye con 2 boards
        # como SCAction al jugador2.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        feed = lambda p: feed_server._cc_ingest_packet("jugador2", p)
        rec = TestDobleBoard._rec_doble
        feed(paquete_cspacket(rec(
            "doble-sit", "SitDownBRC",
            TestDobleBoard._sit_down_heroe())))
        feed(paquete_cspacket(rec(
            "doble-dealer-parcial", "DealerInfoRSP",
            TestDobleBoard._dealer_321(completo=False))))
        dealer = dict(TestDobleBoard._dealer_321(completo=True))
        dealer["dealer"] = 1  # botón 2: el héroe (asiento 3) actúa
        # primero postflop.
        feed(paquete_cspacket(rec(
            "doble-dealer", "DealerInfoRSP", dealer)))
        feed(paquete_cspacket(rec(
            "doble-hint", "RoundHintMultipleTableRSP",
            TestDobleBoard._round_hint_doble())))
        feed(paquete_cspacket(rec(
            "doble-bomba", "BombPotStartBRC",
            TestDobleBoard._bomb_321())))
        mesa = self._tabla_por_huella("15101584")
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO6")
        # Ante de la bomba (10 por asiento, en orden de turno desde
        # el héroe): sin bote el cerebro no decide.
        stacks = {0: 993, 1: 293, 2: 290, 3: 154, 4: 700}
        for seatid in (2, 3, 4, 0, 1):
            feed(paquete_cspacket(rec(
                "doble-ante-%s" % seatid, "ActionBRC",
                {"seatid": seatid, "actionType": 8, "chips": 10,
                 "handChips": stacks[seatid] - 10})))
        feed(paquete_cspacket(rec(
            "doble-flop", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [515, 263, 514],
             "second_board": [1036, 772, 266]})))
        mesa = self._tabla_por_huella("15101584")
        self.assertEqual(mesa["variant"], "PLO6_DB")
        translator = feed_server._CC_TRANSLATORS["jugador2"]
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"]["snapshot"], 2, stats)
        self.assertEqual(stats["sent_by_type"]["board"], 1, stats)
        self.assertEqual(
            [u["reason"] for u in stats["untranslated"]
             if "segundo board" in u["reason"]], [])
        # El consejo fluye con 2 boards: SCAction al jugador2.
        self.assertTrue(self.bridge.sent,
                        "el consejo debió llegar como SCAction")
        for device_id, decision in self.bridge.sent:
            self.assertEqual(device_id, "jugador2")
            self.assertIn(decision["action"],
                          ("CHECK", "CALL", "BET", "RAISE", "FOLD"))
        feed(paquete_cspacket(rec(
            "doble-turn", "RoundStartBRC",
            {"stage": "ROUND_TURN", "board": [519],
             "second_board": [774]})))
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"]["board"], 2, stats)


class TestDobleFlopTurn(unittest.TestCase):
    """Detección/enrutado a doble board + aceptación robusta del
    board y avance de calle (arreglos (d) y (e)).

    (d) Detección: additionalBoard=1 -> PLO6_DB desde el primer
    snapshot; sin señal, PLO6 queda sencilla; si llega un
    second_board en juego, el snapshot se re-emite como _DB y el
    board de 2 se acepta. (e) El flop no se rechaza aunque la línea
    base ya lo trajera, el flop partido se completa y el turn tras
    un flop perdido reconstruye el flop desde el acumulado."""

    ROOM_PLO5 = {
        "roomid": 15090001, "roomName": "PL5 100BB",
        "blind": 2, "ante": 0, "minBuyin": 200, "seatNum": 5,
        "roomType": 1, "gameMode": 10, "roomMode": 3,
        "bombpotType": 0, "cycleBombpotHands": 10,
        "cycleBombpotSeconds": 0, "handsToBombpot": 10,
        "isInBombpot": False, "additionalBoard": 0,
        "bombpotAdditionalBoard": 0, "minBombTimes": 2,
        "maxBombTimes": 5, "clubid": 1612287,
        "clubName": "ADMIN PPSR", "defaultBuyin": 200,
        "maxBuyin": 800}

    GAMEID_PLO5 = "261203063141-15090001-0000001-1"
    GAMEID_PLO5_2 = "261203063141-15090001-0000002-1"

    @classmethod
    def _dealer_plo5(cls, gameid=None):
        return {"start_info": [dict(s) for s in
                               TestDobleBoard.START_INFO_321],
                "gameid": gameid or cls.GAMEID_PLO5,
                "is_in_squid_round": False,
                "dealer": 0, "small_blind": 1, "big_blind": 2}

    @classmethod
    def _hint_plo5(cls):
        return {"roomid": 15090001, "room_name": "PL5 100BB",
                "blind": 2, "ante": 0, "seat_num": 5,
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_5_CARDS",
                "clubid": 1612287, "club_name": "ADMIN PPSR",
                "room_mode": "ROOM_MODE_CLUB"}

    @classmethod
    def _cartas_heroe_plo5(cls):
        # Kh 9d Qd 5h 7s (códigos del mapa en vivo).
        return {"card1": 781, "card2": 265, "card3": 268,
                "card4": 773, "card5": 1031, "canViewHand": True}

    @classmethod
    def _flujo_plo5(cls, feed, *, room=None, dealer=None):
        """Mesa PLO5 sencilla hasta mano abierta y cartas del héroe
        (sin acciones: el board se puede emitir sin ellas)."""
        feed(paquete_cspacket(TestDobleBoard._enter_room(
            "plo5-entra", dict(room or cls.ROOM_PLO5))))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "plo5-sit", "SitDownBRC",
            TestDobleBoard._sit_down_heroe())))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "plo5-dealer", "DealerInfoRSP",
            dealer or cls._dealer_plo5())))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "plo5-hint", "RoundHintMultipleTableRSP",
            cls._hint_plo5())))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "plo5-cartas", "HandCardRSP", cls._cartas_heroe_plo5())))

    def _traductor(self, aplicados):
        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 15090001}

        return CcTranslator(device_id="jugador2", apply=falso_apply)

    def _ronda(self, tr, pid, stage, board, second=None):
        js = {"stage": stage, "board": list(board)}
        if second is not None:
            js["second_board"] = list(second)
        tr.feed_packet(paquete_cspacket(TestDobleBoard._rec_doble(
            pid, "RoundStartBRC", js)))

    def test_plo5_second_board_promociona_en_juego(self):
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self.assertTrue(tr.snapshot_sent)
        snapshot = [e for e in aplicados if e["type"] == "snapshot"][0]
        self.assertEqual(snapshot["variant"], "PLO5")
        self.assertEqual(snapshot["boards"], 1)
        self._ronda(tr, "plo5-flop", "ROUND_FLOP",
                    [515, 263, 514], second=[1036, 772, 266])
        snapshots = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snapshots), 2, aplicados)
        self.assertEqual(snapshots[1]["variant"], "PLO5_DB")
        self.assertEqual(snapshots[1]["boards"], 2)
        mano = snapshots[1]["hand"]
        self.assertEqual(mano["hand_id"], self.GAMEID_PLO5)
        self.assertEqual(mano["street"], "preflop")
        self.assertEqual(mano["boards"], [[], []])
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["boards"]) for e in boards],
            [("flop", [["3c", "7d", "2c"], ["Qs", "4h", "Td"]])])

    def test_flop_envenenado_por_preflop_se_acepta(self):
        # Vivo 2026-12-03: un RoundStartBRC de preflop que ya trae
        # el flop sembraba la línea base con sus 3 cartas y el flop
        # se rechazaba como inconsistente (0 cartas nuevas). Ahora
        # el flop se acepta por posición (la lista acumulada trae
        # las 3 de la calle).
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self._ronda(tr, "plo5-pre", "ROUND_PRE_FLOP", [515, 263, 514])
        self._ronda(tr, "plo5-flop", "ROUND_FLOP", [515, 263, 514])
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["cards"]) for e in boards],
            [("flop", ["3c", "7d", "2c"])])

    def test_flop_partido_en_dos_mensajes(self):
        # El flop llega partido: [F1, F2] y luego solo [F3]. El
        # parcial se guarda y el segundo mensaje completa la calle:
        # UN solo evento de flop con las 3 cartas.
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self._ronda(tr, "plo5-flop-a", "ROUND_FLOP", [515, 263])
        self.assertEqual(
            [e for e in aplicados if e["type"] == "board"], [])
        self._ronda(tr, "plo5-flop-b", "ROUND_FLOP", [514])
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["cards"]) for e in boards],
            [("flop", ["3c", "7d", "2c"])])
        # Y con el segundo mensaje acumulado entero, igual: uno solo.
        aplicados2 = []
        tr2 = self._traductor(aplicados2)
        self._flujo_plo5(tr2.feed_packet)
        self._ronda(tr2, "plo5-flop-a", "ROUND_FLOP", [515, 263])
        self._ronda(tr2, "plo5-flop-b", "ROUND_FLOP", [515, 263, 514])
        boards2 = [e for e in aplicados2 if e["type"] == "board"]
        self.assertEqual(len(boards2), 1)
        self.assertEqual(boards2[0]["cards"], ["3c", "7d", "2c"])

    def test_turn_tras_flop_perdido_acumulado(self):
        # El flop no llega, pero el turn trae el board ACUMULADO
        # (las 3 del flop + la del turn): el flop se reconstruye
        # del prefijo y luego se emite el turn. La calle avanza.
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self._ronda(tr, "plo5-turn", "ROUND_TURN", [515, 263, 514, 519])
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["cards"]) for e in boards],
            [("flop", ["3c", "7d", "2c"]), ("turn", ["7c"])])

    def test_turn_tras_flop_perdido_solo_nuevo_se_salta(self):
        # El turn trae SOLO su carta nueva: no hay de dónde sacar
        # el flop (no se inventa) y el mensaje se salta con
        # diagnóstico, sin tumbar la mano.
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self._ronda(tr, "plo5-turn", "ROUND_TURN", [519])
        self.assertEqual(
            [e for e in aplicados if e["type"] == "board"], [])
        self.assertTrue(any(
            "perdida" in u["reason"]
            for u in tr.stats()["untranslated"]))

    def test_flop_comparte_carta_con_mano_anterior(self):
        # La línea base del board se limpia al cerrar la mano: un
        # flop que comparte una carta con el river de la mano
        # anterior se emite (antes, el diff daba 2 cartas nuevas
        # y se rechazaba como inconsistente).
        aplicados = []
        tr = self._traductor(aplicados)
        self._flujo_plo5(tr.feed_packet)
        self._ronda(tr, "h1-flop", "ROUND_FLOP", [515, 263, 514])
        self._ronda(tr, "h1-turn", "ROUND_TURN",
                    [515, 263, 514, 519])
        self._ronda(tr, "h1-river", "ROUND_RIVER",
                    [515, 263, 514, 519, 520])
        tr.feed_packet(paquete_cspacket(TestDobleBoard._rec_doble(
            "h1-winner", "WinnerRSP",
            {"winner": [{"seatid": 2, "uid": 14070811}]})))
        self.assertFalse(tr.hand_active)
        tr.feed_packet(paquete_cspacket(TestDobleBoard._rec_doble(
            "h2-dealer", "DealerInfoRSP",
            self._dealer_plo5(gameid=self.GAMEID_PLO5_2))))
        self.assertTrue(tr.hand_active)
        # Flop de la mano 2 con el 8c (520), carta del river anterior.
        self._ronda(tr, "h2-flop", "ROUND_FLOP", [520, 521, 522])
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(boards[-1]["street"], "flop")
        self.assertEqual(boards[-1]["cards"], ["8c", "9c", "Tc"])

    def test_bomba_flop_partido_y_turn_sigue(self):
        # Mano bomba (PLO6_DB): el flop llega partido en los dos
        # boards ([F1, F2]/[G1, G2] y luego [F3]/[G3]) y el turn
        # sigue. El flop de la bomba se acepta (un solo evento con
        # las 3 + 3) y la calle avanza al turn.
        aplicados = []
        tr = TestDobleBoard()._traductor(aplicados)
        feed = tr.feed_packet
        feed(paquete_cspacket(TestDobleBoard._enter_room(
            "doble-entra", dict(TestDobleBoard.ROOM_DOBLE))))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-sit", "SitDownBRC",
            TestDobleBoard._sit_down_heroe())))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-dealer-parcial", "DealerInfoRSP",
            TestDobleBoard._dealer_321(completo=False))))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-dealer", "DealerInfoRSP",
            TestDobleBoard._dealer_321(completo=True))))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-hint", "RoundHintMultipleTableRSP",
            TestDobleBoard._round_hint_doble())))
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-bomba", "BombPotStartBRC",
            TestDobleBoard._bomb_321())))
        self.assertTrue(tr.hand_active)
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-flop-a", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [515, 263],
             "second_board": [1036, 772]})))
        self.assertEqual(
            [e for e in aplicados if e["type"] == "board"], [])
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-flop-b", "RoundStartBRC",
            {"stage": "ROUND_FLOP", "board": [514],
             "second_board": [266]})))
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["boards"]) for e in boards],
            [("flop", [["3c", "7d", "2c"], ["Qs", "4h", "Td"]])])
        feed(paquete_cspacket(TestDobleBoard._rec_doble(
            "doble-turn", "RoundStartBRC",
            {"stage": "ROUND_TURN", "board": [519],
             "second_board": [774]})))
        boards = [e for e in aplicados if e["type"] == "board"]
        self.assertEqual(
            [(e["street"], e["boards"]) for e in boards],
            [("flop", [["3c", "7d", "2c"], ["Qs", "4h", "Td"]]),
             ("turn", [["7c"], ["6h"]])])

    def test_diff_board_posicional(self):
        # Unidad: la lista acumulada reconoce la calle por posición
        # aunque sus cartas ya estuvieran vistas en la línea base.
        tr = self._traductor([])
        self.assertEqual(
            tr._diff_board([515, 263, 514], [515, 263, 514], "flop"),
            [515, 263, 514])
        self.assertEqual(
            tr._diff_board([515, 263, 514, 519], [515, 263, 514],
                           "turn"),
            [519])
        self.assertEqual(
            tr._diff_board([519], [515, 263, 514], "turn"), [519])
        self.assertIsNone(
            tr._diff_board([515, 263], [515, 263, 514], "flop"))


class TestStandUpSesion(unittest.TestCase):
    """TableSession.stand_up: un asiento se levanta en media mano
    (vivo 2026-12-03, mano #554). Sale de la rotación DE INMEDIATO
    sin tocar bote, calle ni apuestas; el turno solo avanza si era
    él quien estaba en turno."""

    def _mesa(self):
        """Mesa PLO5 de 6 asientos, mano abierta con botón en 4 y
        ciegas posteadas (SB 5, BB 6): turno en el héroe (1)."""
        table = {"id": 1, "variant": "PLO5", "big_blind": 1.0,
                 "num_seats": 6,
                 "seats": [{"seat": i,
                            "kind": "yo" if i == 1 else "rival",
                            "name": "Hero" if i == 1 else "Rival%d" % i,
                            "stack_bb": 100.0} for i in range(1, 7)]}
        session = TableSession(table)
        session.begin_hand(button=4)
        session.post(5, 0.5)
        session.post(6, 1.0)
        return session

    def test_stand_up_del_asiento_en_turno_avanza_el_turno(self):
        session = self._mesa()
        self.assertEqual(session.turn_seat, 1)
        resultado = session.stand_up(1)
        self.assertEqual(resultado["turn_seat"], 2)
        self.assertEqual(session.turn_seat, 2)
        self.assertTrue(session.snapshot()["seats"][0]["folded"])
        # Bote, apuesta y calle intactos: las ciegas siguen en el bote.
        self.assertEqual(session.pot_total, 1.5)
        self.assertEqual(session.current_bet, 1.0)
        self.assertEqual(session.street_index, 0)
        # La mano sigue: el siguiente actúa normal.
        session.call(2)
        self.assertEqual(session.turn_seat, 3)

    def test_stand_up_fuera_de_turno_no_mueve_el_turno(self):
        session = self._mesa()
        # El botón (4) se levanta cuando el turno es del héroe (1):
        # un fold crudo movería el turno al 5; aquí se queda en 1.
        resultado = session.stand_up(4)
        self.assertEqual(resultado["turn_seat"], 1)
        self.assertEqual(session.turn_seat, 1)
        self.assertTrue(session.snapshot()["seats"][3]["folded"])
        session.call(1)
        self.assertEqual(session.turn_seat, 2)
        session.call(2)
        self.assertEqual(session.turn_seat, 3)
        session.call(3)
        # El turno salta el 4 foldeado y cae en la SB (5).
        self.assertEqual(session.turn_seat, 5)

    def test_stand_up_no_toca_calle_ni_bote_en_calle_postflop(self):
        session = self._mesa()
        session.call(1)
        session.call(2)
        session.call(3)
        session.call(4)
        session.call(5)
        session.call(6)
        session.next_street()
        self.assertEqual(session.street_index, 1)
        self.assertEqual(session.pot_total, 6.0)
        self.assertEqual(session.turn_seat, 5)
        session.stand_up(5)
        self.assertEqual(session.turn_seat, 6)
        self.assertEqual(session.street_index, 1)
        self.assertEqual(session.pot_total, 6.0)
        self.assertEqual(session.current_bet, 0.0)

    def test_stand_up_doble_y_en_asiento_vacio_falla(self):
        session = self._mesa()
        session.stand_up(4)
        with self.assertRaises(TableSessionError):
            session.stand_up(4)
        with self.assertRaises(TableSessionError):
            session.stand_up(9)


class TestStandUpMediaMano(TestIngestaServidor):
    """Jugador que se levanta en media mano (vivo 2026-12-03, mano
    #554: Breveraise se levantó y el cerebro dejó de aconsejar
    porque siguió esperando su turno).

    StandUpBRC / OtherLeaveRoomBRC sacan el asiento de la rotación
    DE INMEDIATO (evento ``seat_left`` del contrato), sin esperar
    su turno y sin tocar bote, calle ni apuestas; la mano siguiente
    se arma sin él (el resync entre manos ya no lo repone en 0).
    La apertura es la de la vía por indicios (mesa 15084276):
    botón 4, SB 5, BB 6, héroe en el 1; el asiento que se levanta
    es el 3 (seatid 2, uid 1003)."""

    CHIPS = [560, 134, 5244, 3690, 536, 5154]
    GAMEID_1 = "261202202334-15084276-0000471-1"
    GAMEID_2 = "261202202334-15084276-0000472-1"

    def _accion(self, prefijo, seatid, tipo, chips, hand_chips=None):
        js = {"seatid": seatid, "actionType": tipo, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return rec(prefijo, "ActionBRC", js)

    def _alimentar(self, registros):
        # Devuelve los payloads como la base: los tests heredados
        # (Hold'em) los usan para leer el consejo.
        return super()._alimentar(registros)

    def _traductor_y_mesa(self):
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        return translator, translator.table

    def _turno(self):
        _translator, table_id = self._traductor_y_mesa()
        return self._sessions[int(table_id)].turn_seat

    def _sin_rechazos_de_turno(self, stats):
        self.assertFalse(any(
            "FUERA_DE_TURNO" in u["reason"]
            or "ASIENTO_FOLDEADO" in u["reason"]
            for u in stats["untranslated"]), stats)

    def _cierre_mano_1(self, prefijo):
        # Bote preflop 20 (SB 2 + BB 4 + 4 calls de 4 + SB 2): se lo
        # lleva la BB (seatid 5). El current_profit vuelve a sembrar
        # el roster con TODOS los asientos, incluido el que se fue:
        # el resync de la mano siguiente no puede fiarse del roster.
        profit = [{"seatid": i, "uid": 1001 + i, "current_profit": 0}
                  for i in range(6)]
        return [rec(prefijo, "WinnerRSP",
                    {"winner": [{"seatid": 5, "uid": 1006,
                                 "chips": 20}],
                     "current_profit": profit})]

    def test_standup_le_salta_el_turno_y_el_heroe_sigue_aconsejado(self):
        # El asiento 3 se levanta preflop cuando ES su turno: el
        # turno salta al botón (4) y la mano sigue hasta el flop;
        # el héroe vuelve a recibir consejo después del levantón.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._alimentar(self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="a"))
        self.assertEqual(self._turno(), 1)
        self._alimentar([
            self._accion("a-c0", 0, "ACTION_CALL", 4, 556),
            self._accion("a-c1", 1, "ACTION_CALL", 4, 130),
        ])
        self.assertEqual(self._turno(), 3)
        consejos_antes = len(self.bridge.sent)
        self._alimentar([rec("a-up", "StandUpBRC", {"seatid": 2})])
        translator, _table_id = self._traductor_y_mesa()
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("seat_left"), 1,
                         stats)
        self.assertEqual(self._turno(), 4, stats)
        self._alimentar([
            self._accion("a-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("a-c4", 4, "ACTION_CALL", 2, 532),
            self._accion("a-c5", 5, "ACTION_CHECK", 0),
            rec("a-flop", "RoundStartBRC",
                {"stage": 2, "board": [770, 1029, 1034],
                 "cur_blind": 4, "secondBoard": []}),
            self._accion("a-f4", 4, "ACTION_CHECK", 0),
            self._accion("a-f5", 5, "ACTION_CHECK", 0),
            self._accion("a-f0", 0, "ACTION_CHECK", 0),
        ] + self._cierre_mano_1("a-win"))
        stats = translator.stats()
        self._sin_rechazos_de_turno(stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1, stats)
        self.assertEqual(
            self._feed.status(translator.table)["phase"], "idle")
        self.assertGreater(len(self.bridge.sent), consejos_antes, stats)

    def test_leave_por_uid_no_mueve_el_turno_de_otro(self):
        # El mismo levantamiento por OtherLeaveRoomBRC (por uid),
        # pero cuando NO es su turno: el turno se queda en la BB
        # (6) y la mano sigue. Un fold crudo aquí movería el turno
        # al asiento tras el que se fue.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        apertura = self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="b")
        # La apertura trae [win, dealer parcial, dealer, hint, rs,
        # hc, post SB, post BB, notify]: se alimenta hasta el posteo
        # de la SB (turno en la BB) y ahí se va el asiento 3.
        self._alimentar(apertura[:7])
        self.assertEqual(self._turno(), 6)
        self._alimentar([rec("b-leave", "OtherLeaveRoomBRC",
                             {"uid": 1003})])
        translator, _table_id = self._traductor_y_mesa()
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("seat_left"), 1,
                         stats)
        self.assertEqual(self._turno(), 6, stats)
        consejos_antes = len(self.bridge.sent)
        self._alimentar(apertura[7:] + [
            self._accion("b-c0", 0, "ACTION_CALL", 4, 556),
            self._accion("b-c1", 1, "ACTION_CALL", 4, 130),
            self._accion("b-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("b-c4", 4, "ACTION_CALL", 2, 532),
            self._accion("b-c5", 5, "ACTION_CHECK", 0),
        ] + self._cierre_mano_1("b-win"))
        stats = translator.stats()
        self._sin_rechazos_de_turno(stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1, stats)
        self.assertGreater(len(self.bridge.sent), consejos_antes, stats)

    def test_standup_tras_fold_no_repite_la_salida(self):
        # El asiento 3 foldea y LUEGO se levanta: el seat_left llega
        # igual, pero el receptor lo aplica como no-op (ya estaba
        # retirado) y el turno no se mueve del botón (4).
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._alimentar(self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="f"))
        self._alimentar([
            self._accion("f-c0", 0, "ACTION_CALL", 4, 556),
            self._accion("f-c1", 1, "ACTION_CALL", 4, 130),
            self._accion("f-f2", 2, "ACTION_FOLD", 0),
        ])
        self.assertEqual(self._turno(), 4)
        self._alimentar([rec("f-up", "StandUpBRC", {"seatid": 2})])
        translator, _table_id = self._traductor_y_mesa()
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("seat_left"), 1,
                         stats)
        self.assertEqual(self._turno(), 4, stats)
        self._alimentar([
            self._accion("f-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("f-c4", 4, "ACTION_CALL", 2, 532),
            self._accion("f-c5", 5, "ACTION_CHECK", 0),
        ] + self._cierre_mano_1("f-win"))
        stats = translator.stats()
        self._sin_rechazos_de_turno(stats)
        self.assertEqual(stats["sent_by_type"].get("hand_end"), 1, stats)

    def test_la_mano_siguiente_no_trae_al_que_se_fue(self):
        # La mano 1 se juega con el levantón del asiento 3 y se
        # cierra; la mano 2 trae start_info SIN el seatid 2. El
        # resync entre manos reemite el snapshot con 5 asientos
        # (sin el 3) y la mano 2 se abre y el héroe vuelve a actuar.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._alimentar(self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="c"))
        self._alimentar([
            self._accion("c-c0", 0, "ACTION_CALL", 4, 556),
            self._accion("c-c1", 1, "ACTION_CALL", 4, 130),
            rec("c-up", "StandUpBRC", {"seatid": 2}),
            self._accion("c-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("c-c4", 4, "ACTION_CALL", 2, 532),
            self._accion("c-c5", 5, "ACTION_CHECK", 0),
        ] + self._cierre_mano_1("c-win"))
        translator, table_id = self._traductor_y_mesa()
        stats = translator.stats()
        self._sin_rechazos_de_turno(stats)
        start_info_2 = [{"seatid": i, "chips": c, "isInGame": True}
                        for i, c in [(0, 556), (1, 130), (3, 3686),
                                     (4, 532), (5, 5166)]]
        hint = {"roomtype": 24, "blind": 7, "ante": 0,
                "roomid": 15084276, "room_name": "PLO5 100BB",
                "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                "room_type": "OMAHA_ROOM",
                "game_mode": "GAME_MODE_PLO_5_CARDS"}
        self._alimentar([
            rec("m2-dp", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_2],
                 "gameid": self.GAMEID_2, "is_in_squid_round": False}),
            rec("m2-d", "DealerInfoRSP",
                {"start_info": [dict(s) for s in start_info_2],
                 "gameid": self.GAMEID_2, "is_in_squid_round": False,
                 "dealer": 3, "small_blind": 4, "big_blind": 5}),
            rec("m2-hint", "RoundHintMultipleTableRSP", dict(hint)),
            rec("m2-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("m2-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            self._accion("m2-sb", 4, "ACTION_SB", 2, 530),
            self._accion("m2-bb", 5, "ACTION_BB", 4, 5162),
            rec("m2-n", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
            self._accion("m2-c0", 0, "ACTION_CALL", 4, 552),
        ])
        stats = translator.stats()
        self._sin_rechazos_de_turno(stats)
        # El resync reemitió el snapshot entre manos (2 en total).
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2,
                         stats)
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 2,
                         stats)
        asientos = {s["seat"] for s in translator.snapshot_seats}
        self.assertEqual(asientos, {1, 2, 4, 5, 6}, stats)
        # El elenco de la mesa en el programa tampoco lo trae.
        mesa = self._tabla_por_huella("15084276")
        ocupados = {s["seat"] for s in mesa["seats"]
                    if s["kind"] != "empty"}
        self.assertEqual(ocupados, {1, 2, 4, 5, 6}, stats)
        # Tras el call del héroe en la mano 2, el turno es el 2.
        self.assertEqual(self._turno(), 2, stats)

    def test_seat_left_sin_mano_es_noop_en_vez_de_rechazo(self):
        # El seat_left llega tarde (la mano ya cerró): se aplica
        # como no-op, no se rechaza SIN_MANO. Y un asiento que no
        # está ocupado sí se rechaza ASIENTO_INVALIDO.
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self._alimentar(self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="d"))
        self._alimentar(self._cierre_mano_1("d-win"))
        translator, table_id = self._traductor_y_mesa()
        feed = self._feed._feed(int(table_id))
        status, payload = self._feed.apply_event({
            "table": int(table_id), "session": feed.session_id,
            "seq": feed.last_seq + 1, "type": "seat_left",
            "hand_id": self.GAMEID_1, "seat": 3})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.assertTrue(payload["detail"].get("ya_cerrada"), payload)
        status, payload = self._feed.apply_event({
            "table": int(table_id), "session": feed.session_id,
            "seq": feed.last_seq + 1, "type": "seat_left",
            "hand_id": self.GAMEID_1, "seat": 9})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "ASIENTO_INVALIDO",
                         payload)


class TestBotonMuertoYRelevo(TestIngestaServidor):
    """Botón muerto + relevo de asiento (vivo 2026-12-03, mesa 6,
    PLO5, roomid 15099991, jugador1): el jugador del botón se sale
    y la mano siguiente trae el botón en ese asiento vacío; después
    llega un jugador nuevo a ese asiento y actúa.

    Regla de Hugo (2026-12-03 ~16:01 CST): el botón, si ya tocaba
    ahí, tiene que SEGUIR ahí (botón muerto) — NO se mueve al
    siguiente ocupado. Las ciegas las postean los siguientes
    ocupados (obligadas). El roster debe actualizarse en CADA cambio
    de asiento (salida Y llegada) para que las acciones del nuevo
    se acepten.

    Antes: el hand_start con botón en asiento vacío se rechazaba
    (ASIENTO_INVALIDO, «mano que no juega») y las acciones del
    asiento del nuevo se rechazaban (ASIENTO_INVALIDO, roster
    rancio). Después: la mano abre con el botón muerto en el 6 y
    aconseja, y el relevo entra en el roster y sus acciones se
    aceptan.
    """

    CHIPS = [560, 134, 5244, 3690, 536, 5154]
    GAMEID_1 = "261202202334-15084276-0000471-1"
    GAMEID_2 = "261202202334-15084276-0000472-1"
    GAMEID_3 = "261202202334-15084276-0000473-1"

    def _alimentar(self, registros):
        # Devuelve los payloads como la base: los tests heredados
        # (Hold'em) los usan para leer el consejo.
        return super()._alimentar(registros)

    def _accion(self, prefijo, seatid, tipo, chips, hand_chips=None):
        js = {"seatid": seatid, "actionType": tipo, "chips": chips}
        if hand_chips is not None:
            js["handChips"] = hand_chips
        return rec(prefijo, "ActionBRC", js)

    def _cierre(self, prefijo, seatids, winner_seatid, chips):
        profit = [{"seatid": i, "uid": 1001 + i,
                   "current_profit": 0} for i in seatids]
        return [rec(prefijo, "WinnerRSP",
                    {"winner": [{"seatid": winner_seatid,
                                 "uid": 1001 + winner_seatid,
                                 "chips": chips}],
                     "current_profit": profit})]

    def test_boton_muerto_abre_mano_y_relevo_actua(self):
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        # Mano 1: 6 asientos, botón 4, SB 5, BB 6; el héroe (asiento
        # 1) recibe consejo al abrir (es UTG tras la BB).
        self._alimentar(self._apertura_pista(
            self.GAMEID_1, list(self.CHIPS), prefijo="a"))
        consejos1 = len(self.bridge.sent)
        self.assertGreaterEqual(consejos1, 1, self.bridge.sent)
        mesa = self._tabla_por_huella("15084276")
        self.assertEqual(mesa["num_seats"], 6)
        # Cierre mano 1 (bote 6: SB 2 + BB 4, se lo lleva la BB).
        self._alimentar(self._cierre("a-win", range(6), 5, 6))
        # El jugador del botón de la mano siguiente (asiento 6,
        # seatid 5, uid 1006) se sale entre manos.
        self._alimentar([rec("a-up", "StandUpBRC", {"seatid": 5})])
        # Mano 2: el botón QUEDA en el 6 (muerto, vacío); la ciega
        # chica la postea el héroe (asiento 1, siguiente ocupado
        # tras el 6) y la grande el asiento 2.
        self._alimentar(self._apertura_pista(
            self.GAMEID_2, list(self.CHIPS[:5]), dealer=5, sb=0, bb=1,
            prefijo="b", con_cierre_previo=False))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        estado = self._feed.status(translator.table)
        self.assertEqual(estado["phase"], "hand", estado)
        self.assertEqual(estado["hand_id"], self.GAMEID_2, estado)
        # El botón muerto sigue en el 6 (no se movió al 1).
        sesion = self._sessions[int(translator.table)]
        self.assertEqual(sesion.button, 6, sesion.snapshot())
        # UTG (3), 4 y 5 igualan; el héroe (SB) recibe consejo.
        self._alimentar([
            self._accion("b-c2", 2, "ACTION_CALL", 4, 5240),
            self._accion("b-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("b-c4", 4, "ACTION_CALL", 4, 532),
        ])
        self.assertGreater(len(self.bridge.sent), consejos1,
                           self.bridge.sent)
        # Cierre mano 2 (bote 18: SB 2 + BB 4 + 3 calls de 4).
        self._alimentar(self._cierre("b-win", range(5), 1, 18))
        # Relevo: un jugador nuevo se sienta en el 6 (seatid 5).
        self._alimentar([rec("b-sd", "SitDownBRC",
                            {"seatid": 5,
                             "brief": {"uid": 2006, "name": "C@du"}})])
        # Mano 3: el nuevo está repartido (start_info lo trae); el
        # resync lo mete en el roster (crecimiento) y sus acciones
        # se aceptan.
        self._alimentar(self._apertura_pista(
            self.GAMEID_3, [560, 134, 5244, 3690, 536, 370],
            dealer=0, sb=1, bb=2, prefijo="c",
            con_cierre_previo=False))
        mesa = self._tabla_por_huella("15084276")
        self.assertEqual(mesa["num_seats"], 6)
        asientos = {r["seat"]: r for r in mesa["seats"]}
        self.assertEqual(asientos[6]["kind"], "rival", mesa)
        self.assertEqual(asientos[6]["name"], "C@du", mesa)
        consejos2 = len(self.bridge.sent)
        self._alimentar([
            self._accion("c-c3", 3, "ACTION_CALL", 4, 3686),
            self._accion("c-c4", 4, "ACTION_CALL", 4, 532),
            self._accion("c-c5", 5, "ACTION_CALL", 4, 366),
        ])
        self.assertGreater(len(self.bridge.sent), consejos2,
                           self.bridge.sent)


class TestCambioMesa(unittest.TestCase):
    """Cambio de mesa sin reconectar el CC (2026-12-03, mesa 7):
    jugador2 pasó de 15123201 a 15106763 y el cerebro nunca creó
    mesa para la nueva (el snapshot se emite una sola vez por
    sesión; al entrar a otro roomid se avisaba pero se seguía la
    mesa anterior). Al entrar a un roomid distinto sin mano
    activa, el traductor resetea el estado de mesa y emite un
    snapshot nuevo para la mesa nueva."""

    def test_enter_room_otro_roomid_reemite_snapshot(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            # La mesa la dice el evento (table) o, en el snapshot,
            # su huella (table_key): 101 -> mesa 5, 202 -> mesa 8.
            table = event.get("table")
            if table is None:
                key = event.get("table_key")
                table = 5 if key == 101 else 8
            return {"ok": True, "applied": True, "table": table,
                    "letra": "A",
                    "table_key": event.get("table_key")}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply, card_codec=codec)
        # Mano completa en la mesa 101 (snapshot + mano + cierre).
        for registro in mano_plo5_legal():
            translator.feed_packet(paquete_cspacket(registro))
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 1)
        self.assertEqual(translator.table, 5)
        self.assertEqual(translator.snapshot_roomid, 101)
        self.assertFalse(translator.hand_active)
        # Entrada a otra mesa (roomid 202) sin mano activa.
        room202 = {"roomid": 202, "roomName": "Mesa CC 202",
                   "blind": 10, "ante": 0, "seatNum": 6,
                   "roomType": 1, "gameMode": 10, "roomMode": 3}
        translator.feed_packet(paquete_cspacket(
            TestDobleBoard._enter_room("e-202", room202)))
        self.assertFalse(translator.snapshot_sent)
        self.assertIsNone(translator.snapshot_roomid)
        self.assertIsNone(translator.table)
        # La mesa nueva trae su RoomInfo/TableStatus/DealerInfoRSP.
        base = mano_plo5_legal()
        room_info = json.loads(json.dumps(base[0]["Json"]))
        room_info["roomid"] = 202
        table_status = json.loads(json.dumps(base[1]["Json"]))
        table_status["tid"] = 202
        dealer = json.loads(json.dumps(base[2]["Json"]))
        dealer["gameid"] = "game-cc-plo5-202"
        for pid, packet_id, js in (
                ("r-202", "RoomInfo", room_info),
                ("t-202", "TableStatus", table_status),
                ("d-202", "DealerInfoRSP", dealer)):
            translator.feed_packet(paquete_cspacket(
                rec(pid, packet_id, js)))
        stats = translator.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"), 2)
        self.assertEqual(translator.table, 8)
        self.assertEqual(translator.snapshot_roomid, 202)
        snapshots = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual([s["table_key"] for s in snapshots],
                         [101, 202])
        # La mesa nueva la adopta la respuesta (table=8), no el
        # evento (el snapshot se construye con table=None).
        self.assertEqual(translator.table, 8)

    def test_enter_room_otro_roomid_con_mano_activa_no_resetea(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        translator = CcTranslator(device_id="jugador1",
                                  apply=falso_apply, card_codec=codec)
        # Solo hasta el hand_start (mano ACTIVA, sin cerrar).
        for registro in mano_plo5_legal()[:5]:
            translator.feed_packet(paquete_cspacket(registro))
        self.assertTrue(translator.snapshot_sent)
        self.assertTrue(translator.hand_active)
        room202 = {"roomid": 202, "roomName": "Mesa CC 202",
                   "blind": 10, "ante": 0, "seatNum": 6,
                   "roomType": 1, "gameMode": 10, "roomMode": 3}
        translator.feed_packet(paquete_cspacket(
            TestDobleBoard._enter_room("e-202", room202)))
        # Con mano activa se sigue la mesa anterior (sin reset).
        self.assertTrue(translator.snapshot_sent)
        self.assertEqual(translator.snapshot_roomid, 101)
        self.assertEqual(translator.table, 5)


class TestCartasObsoletasMano260(TestIngestaServidor):
    """Mano 260, mesa 6 (vivo 2026-12-03): el cerebro jugó la mano
    con las cartas obsoletas de la 259 y foldeó un trío mayor en el
    turn.

    Secuencia viva (roomid 15099991, PLO5, 5 asientos ocupados
    [1,2,3,4,5], héroe Triniux en el asiento 1):
    - 21:58:27 mano 259: hand_start RECHAZADO (botón 6 inválido,
      el del botón se salió) + HandCardRSP [Td,5d,9s,7h,6h].
    - 21:59:19 WinnerRSP mano 259 (la mano termina).
    - 21:59:24 mano 260: DealerInfoRSP (botón 1) + HandCardRSP
      [Ac,4h,7h,Ad,2h] DESCARTADO como duplicado («hero_cards ya
      emitidas en esta mano»).
    - El cerebro jugó la 260 con [Td,5d,9s,7h,6h] (pareja de 5s)
      y foldeó ante la apuesta de 120 en el turn (board
      5s 6s Kh Ah), cuando con sus cartas reales (trío mayor,
      81% de equity) jamás foldea ante un solo apostador.
    La base lo confirma: la 260 (id 325) tiene boards_json
    [["5s","6s","Kh","Ah"]] (correcto) pero cartas_json
    {"1": ["Td","5d","9s","7h","6h"]} (las de la 259).

    Causa raíz: `hero_cards_sent` solo se reseteaba en
    `_reset_mesa`, `_force_close_local_hand` y el cierre de mano;
    `_start_hand` NO lo reseteaba, y las cartas retenidas de una
    mano que nunca se abrió se filtraban a la siguiente. El
    arreglo resetea la bandera al abrir mano nueva y descarta las
    cartas retenidas obsoletas cuando la mano termina sin abrirse.
    """

    def test_mano260_juega_con_sus_cartas_reales_y_no_foldea_trio(self):
        # Codec con los códigos PPP reales de las dos manos y del
        # board (palo*256+rango; verificado con
        # carta_ppp_desde_codigo).
        codigos = [266, 261, 1033, 775, 774,  # 259: Td 5d 9s 7h 6h
                   526, 772, 270, 770,        # 260: Ac 4h 7h Ad 2h
                   1029, 1030, 781, 782]      # board: 5s 6s Kh Ah
        mapa = {c: carta_ppp_desde_codigo(c) for c in codigos}
        feed_server._CC_CARD_CODEC = PppCardCodec(mapa)
        feed_server._CC_CARD_CODEC_LOADED = True
        stacks = [457, 248, 286, 300, 725]
        nombres = ["Hero", "Villain1", "Villain2", "Villain3",
                   "Villain4"]
        room = {"roomid": 15099991, "roomName": "Mesa 6", "blind": 2,
                "ante": 0, "seatNum": 5, "roomType": 1, "gameMode": 10,
                "roomMode": 3, "bombpotType": 0,
                "cycleBombpotHands": 10, "cycleBombpotSeconds": 0,
                "handsToBombpot": 7, "isInBombpot": False,
                "additionalBoard": 0, "bombpotAdditionalBoard": 0,
                "minBombTimes": 2, "maxBombTimes": 5, "clubid": 7,
                "clubName": "Club Lab"}
        asientos = [{"seatid": i,
                     "player": {"uid": 1001 + i, "name": nombres[i]},
                     "handChips": stacks[i], "destopChips": stacks[i],
                     "hasCard": False, "status": 0, "isEmpty": False,
                     "isInGame": True} for i in range(5)]
        mesa = {"isPlaying": False, "actionIdx": 0, "dIdx": 0,
                "sbIdx": 1, "bbIdx": 2, "seat": asientos, "pool": [0],
                "stage": 1, "board": [], "tid": 15099991,
                "gameid": "261203052616-15099991-0000259-1"}

        def start_info(chips):
            return [{"seatid": i, "chips": c, "isInGame": True}
                    for i, c in enumerate(chips)]

        def dealer(gameid, dealer_seatid):
            return {"dealer": dealer_seatid, "smallBlind": 1,
                    "bigBlind": 2, "gameid": gameid,
                    "handsToBombpot": 7, "isInSquidRound": False,
                    "startInfo": start_info(stacks)}

        def handcard(c1, c2, c3, c4, c5):
            return {"card1": c1, "card2": c2, "card3": c3, "card4": c4,
                    "card5": c5, "canViewHand": True}

        def accion(seatid, tipo, chips, hand_chips=None):
            js = {"seatid": seatid, "actionType": tipo, "chips": chips}
            if hand_chips is not None:
                js["handChips"] = hand_chips
            return js

        def ronda(stage, board, cur_blind):
            return {"stage": stage, "board": board,
                    "curBlind": cur_blind, "secondBoard": []}

        profit = [{"seatid": i, "uid": 1001 + i, "current_profit": 0}
                  for i in range(5)]
        secuencia = [
            # Snapshot de la mesa (RoomInfo + TableStatus).
            rec("m6-room", "RoomInfo", dict(room)),
            rec("m6-mesa", "TableStatus", dict(mesa)),
            # Mano 259: hand_start RECHAZADO (botón 6, asientos
            # ocupados [1,2,3,4,5]) + HandCardRSP retenidas.
            rec("m259-dealer", "DealerInfoRSP",
                dealer("261203052616-15099991-0000259-1", 5)),
            rec("m259-hc", "HandCardRSP",
                handcard(266, 261, 1033, 775, 774)),
            rec("m259-win", "WinnerRSP",
                {"winner": [{"seatid": 4, "uid": 1005, "chips": 100}],
                 "current_profit": profit}),
            # Mano 260: botón 1 (héroe) + sus cartas reales.
            rec("m260-dealer", "DealerInfoRSP",
                dealer("261203052616-15099991-0000260-1", 0)),
            rec("m260-hc", "HandCardRSP",
                handcard(526, 772, 775, 270, 770)),
            # Preflop (montos de la base, bote 120): SB 2, BB 4,
            # asiento 4 post 8, asiento 5 call 8, héroe bet 38,
            # SB/BB fold, asientos 4 y 5 call 30.
            rec("m260-rs1", "RoundStartBRC", ronda(1, [], 2)),
            rec("m260-sb", "ActionBRC", accion(1, 8, 2, 246)),
            rec("m260-bb", "ActionBRC", accion(2, 9, 4, 282)),
            rec("m260-p8", "ActionBRC", accion(3, 8, 8, 292)),
            rec("m260-c8", "ActionBRC", accion(4, 3, 8, 717)),
            rec("m260-b38", "ActionBRC", accion(0, 7, 38, 419)),
            rec("m260-f2", "ActionBRC", accion(1, 1, 0)),
            rec("m260-f3", "ActionBRC", accion(2, 1, 0)),
            rec("m260-c30a", "ActionBRC", accion(3, 3, 30, 262)),
            rec("m260-c30b", "ActionBRC", accion(4, 3, 30, 687)),
            # Flop 5s 6s Kh: checks.
            rec("m260-rs2", "RoundStartBRC",
                ronda(2, [1029, 1030, 781], 4)),
            rec("m260-fc4", "ActionBRC", accion(3, 2, 0)),
            rec("m260-fc5", "ActionBRC", accion(4, 2, 0)),
            rec("m260-fc1", "ActionBRC", accion(0, 2, 0)),
            # Turn Ah (board 5s 6s Kh Ah): asiento 4 check,
            # asiento 5 bet 120, turno del héroe.
            rec("m260-rs3", "RoundStartBRC",
                ronda(3, [1029, 1030, 781, 782], 4)),
            rec("m260-tc4", "ActionBRC", accion(3, 2, 0)),
            rec("m260-tb5", "ActionBRC", accion(4, 7, 120, 567)),
            rec("m260-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 120,
                 "min_chipin": 120, "max_chipin": 500}),
        ]
        for registro in secuencia:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))
        translator = feed_server._CC_TRANSLATORS["jugador1"]
        stats = translator.stats()
        # El hand_start de la 259 fue rechazado (botón 6); solo
        # el de la 260 se emitió.
        self.assertEqual(stats["sent_by_type"].get("hand_start"), 1,
                         stats)
        self.assertTrue(any(
            "ASIENTO_INVALIDO" in (u.get("reason") or "")
            for u in stats["untranslated"]), stats)
        # Las cartas del héroe en la 260 son las REALES, no las
        # obsoletas de la 259.
        self.assertEqual(translator._hero_cards,
                         ["Ac", "4h", "7h", "Ad", "2h"], stats)
        # El consejo en el turn (trío mayor, 81% de equity, ante
        # un solo apostador con apuesta de 120 al bote de 120)
        # NO es fold: paga o sube.
        self.assertTrue(self.bridge.sent, stats)
        ultimo = self.bridge.sent[-1][1]
        self.assertIn(ultimo["action"], ("CALL", "RAISE", "BET"),
                      (ultimo, stats))


if __name__ == "__main__":
    unittest.main()
