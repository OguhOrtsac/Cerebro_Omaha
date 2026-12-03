"""Tests del decodificador protobuf (app_local/ppp_protobuf.py).

Los bytes protobuf se construyen A MANO con los helpers de abajo;
nada viene del lab ni del APK. Cubre: round-trip de 3 mensajes con
tabla (RoomInfo, TableStatus con anidado sin tabla, HandCardRSP),
anidado con tabla (BombPotStartBRC), repetidos packed y desempaquetados,
long negativo, campo desconocido saltado, PacketId sin tabla, base64
malo y bytes truncados (sin excepcion).
"""

import base64
import unittest

from app_local.ppp_protobuf import decode_packet_data, TABLED_PACKET_IDS


def _varint(n):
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


def _tag(number, wire_type):
    return _varint((number << 3) | wire_type)


def _f_varint(number, value):
    return _tag(number, 0) + _varint(value)


def _f_long(number, value):
    return _f_varint(number, value & ((1 << 64) - 1))


def _f_bool(number, value):
    return _f_varint(number, 1 if value else 0)


def _f_string(number, text):
    raw = text.encode("utf-8")
    return _tag(number, 2) + _varint(len(raw)) + raw


def _f_bytes(number, raw):
    return _tag(number, 2) + _varint(len(raw)) + raw


def _f_packed_varint(number, values):
    payload = b"".join(_varint(v) for v in values)
    return _tag(number, 2) + _varint(len(payload)) + payload


def _f_packed_long(number, values):
    payload = b"".join(_varint(v & ((1 << 64) - 1)) for v in values)
    return _tag(number, 2) + _varint(len(payload)) + payload


def _f_msg(number, payload):
    return _tag(number, 2) + _varint(len(payload)) + payload


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


class TestRoomInfoDecode(unittest.TestCase):
    def test_roominfo_redondo_con_campo_desconocido(self):
        raw = b"".join([
            _f_varint(1, 9),              # roomid
            _f_string(2, "Mesa"),         # roomName
            _f_varint(9, 6),              # seatNum
            _f_varint(38, 10),            # gameMode PLO5
            _f_long(4, 20),               # blind
            _f_bool(77, True),            # isInBombpot
            _f_varint(99, 123),           # campo desconocido: se salta
            _f_string(26, "Club"),        # clubName
        ])
        out = decode_packet_data("RoomInfo", _b64(raw))
        self.assertEqual(out, {
            "roomid": 9, "roomName": "Mesa", "seatNum": 6,
            "gameMode": 10, "blind": 20, "isInBombpot": True,
            "clubName": "Club",
        })


class TestEnterRoomRspDecode(unittest.TestCase):
    def test_enterroomrsp_campo6_roominfo_doble_board(self):
        # Vivo 2026-12-03, mesa 15101584 (entrada 00:40:50,
        # jugador2): el RoomInfo completo llega en el campo 6 del
        # EnterRoomRSP. Valores exactos del informe
        # report_plo6_doble_datos.md §12 (decodificados de los
        # bytes reales y verificados en 8 entradas).
        room = b"".join([
            _f_varint(1, 15101584),        # roomid
            _f_string(2, "🔥💣PL6 50BB💣"),  # roomName
            _f_long(4, 1),                 # blind: SB=1 ficha, BB=2
            _f_varint(9, 5),               # seatNum
            _f_long(19, 100),              # defaultBuyin: 50 BB
            _f_varint(38, 18),             # gameMode PLO6
            _f_varint(72, 1),              # bombpotType: cada mano
            _f_varint(73, 1),              # cycleBombpotHands
            _f_varint(75, 1),              # handsToBombpot
            _f_bool(77, True),             # isInBombpot
            _f_varint(78, 3),              # minBombTimes
            _f_varint(79, 5),              # maxBombTimes
            _f_varint(80, 0),              # bombpotAdditionalBoard
            _f_varint(81, 1),              # additionalBoard: DOBLE
        ])
        raw = b"".join([
            _f_msg(6, room),               # campo 6 = RoomInfo
            _f_varint(99, 7),              # campo desconocido: salta
        ])
        out = decode_packet_data("EnterRoomRSP", _b64(raw))
        self.assertEqual(out["roomInfo"], {
            "roomid": 15101584, "roomName": "🔥💣PL6 50BB💣",
            "blind": 1, "seatNum": 5, "defaultBuyin": 100,
            "gameMode": 18, "bombpotType": 1,
            "cycleBombpotHands": 1, "handsToBombpot": 1,
            "isInBombpot": True, "minBombTimes": 3,
            "maxBombTimes": 5, "bombpotAdditionalBoard": 0,
            "additionalBoard": 1,
        })

    def test_enterroomrsp_sin_campo6(self):
        self.assertEqual(
            decode_packet_data("EnterRoomRSP", _b64(b"")),
            {})


class TestTableStatusDecode(unittest.TestCase):
    def test_tablestatus_board_packed_y_pool_mixto(self):
        seat_raw = _f_varint(1, 2) + _f_string(3, "x")  # SeatStatus sin tabla
        raw = b"".join([
            _f_bool(1, True),             # isPlaying
            _f_varint(2, 3),              # actionIdx
            _f_varint(3, 1),              # dIdx
            _f_varint(8, 2),              # stage flop
            _f_packed_varint(9, [5, 18, 33]),   # board packed
            _f_varint(10, 42),            # tid
            _f_string(16, "g1"),          # gameid
            _f_long(7, 100),              # pool desempaquetado (1er)
            _f_packed_long(7, [50, 25]),  # pool packed (resto)
            _f_msg(6, seat_raw),          # seat: sin tabla -> bytes
        ])
        out = decode_packet_data("TableStatus", _b64(raw))
        self.assertEqual(out["isPlaying"], True)
        self.assertEqual(out["actionIdx"], 3)
        self.assertEqual(out["board"], [5, 18, 33])
        self.assertEqual(out["pool"], [100, 50, 25])
        self.assertEqual(out["tid"], 42)
        self.assertEqual(out["seat"], [seat_raw])

    def test_tablestatus_board_desempaquetado(self):
        raw = b"".join([
            _f_varint(9, 5), _f_varint(9, 18), _f_varint(9, 33),
        ])
        out = decode_packet_data("TableStatus", raw)  # bytes directos
        self.assertEqual(out, {"board": [5, 18, 33]})


class TestHandCardDecode(unittest.TestCase):
    def test_handcard_seis_cartas_como_int(self):
        raw = b"".join([
            _f_varint(1, 12), _f_varint(2, 27), _f_varint(3, 5),
            _f_varint(4, 18), _f_varint(5, 33), _f_varint(7, 41),
            _f_varint(6, 7),               # defaultCard
            _f_bool(8, True),              # canViewHand
        ])
        out = decode_packet_data("HandCardRSP", _b64(raw))
        self.assertEqual(out["card1"], 12)
        self.assertEqual(out["card6"], 41)
        self.assertEqual(out["defaultCard"], 7)
        self.assertTrue(out["canViewHand"])
        # Los códigos quedan como INT: nunca letras inventadas.
        self.assertTrue(all(isinstance(v, int)
                            for k, v in out.items()
                            if k.startswith("card")))


class TestAnidadoConTabla(unittest.TestCase):
    def test_bombpot_con_startbrc_anidado(self):
        start = b"".join([
            _f_varint(1, 2),              # stage flop
            _f_packed_varint(2, [5, 18, 33]),   # board
        ])
        act = _f_varint(1, 0) + _f_varint(2, 7) + _f_long(3, 40)
        raw = b"".join([
            _f_varint(1, 9),              # roomid
            _f_msg(2, start),             # startBrc anidado
            _f_msg(4, act),               # actions (1 ActionBRC)
            _f_varint(6, 5),              # bombpotTimes
        ])
        out = decode_packet_data("BombPotStartBRC", _b64(raw))
        self.assertEqual(out["roomid"], 9)
        self.assertEqual(out["startBrc"], {"stage": 2, "board": [5, 18, 33]})
        self.assertEqual(out["actions"], [{"seatid": 0, "actionType": 7, "chips": 40}])
        self.assertEqual(out["bombpotTimes"], 5)

    def test_handsinfo_con_playerhands_y_profit_negativo(self):
        hand = b"".join([
            _f_long(1, 14070159),          # uid
            _f_string(2, "Hugo"),         # name
            _f_packed_varint(3, [12, 27, 5, 18, 33]),  # cards
            _f_long(4, -50),              # profit negativo
        ])
        raw = b"".join([
            _f_string(1, "h-1"),          # id
            _f_msg(2, hand),              # hands (1 PlayerHands)
            _f_packed_varint(3, [5, 18, 33]),   # board
        ])
        out = decode_packet_data("HandsInfo", _b64(raw))
        self.assertEqual(out["id"], "h-1")
        self.assertEqual(out["hands"][0]["profit"], -50)
        self.assertEqual(out["hands"][0]["cards"], [12, 27, 5, 18, 33])


class TestRechazos(unittest.TestCase):
    def test_packetid_sin_tabla(self):
        self.assertIsNone(decode_packet_data("DealerInfoRSP", _b64(b"\x08\x01")))
        self.assertIsNone(decode_packet_data("ShowMyCardBRC", _b64(b"\x08\x01")))
        self.assertIsNone(decode_packet_data("NoExiste", _b64(b"\x08\x01")))

    def test_base64_malo_y_tipos_malos(self):
        self.assertIsNone(decode_packet_data("RoomInfo", "!!!no-base64!!!"))
        self.assertIsNone(decode_packet_data("RoomInfo", None))
        self.assertIsNone(decode_packet_data("RoomInfo", 123))

    def test_bytes_truncados_sin_excepcion(self):
        bueno = _f_varint(1, 9) + _f_string(2, "Mesa")
        for cortado in (bueno[:1], bueno[:3], bueno[:-1]):
            self.assertIsNone(decode_packet_data("RoomInfo", cortado))

    def test_mensaje_vacio_es_dict_vacio(self):
        self.assertEqual(decode_packet_data("RoomInfo", b""), {})
        self.assertEqual(decode_packet_data("RoomInfo", ""), {})


class TestTablas(unittest.TestCase):
    def test_lista_de_tablas(self):
        for pid in ("RoomInfo", "TableStatus", "HandsInfo", "ActionBRC",
                    "RoundStartBRC", "RoundOverBRC", "HandCardRSP",
                    "BombPotStartBRC", "WinnerRSP", "ActionREQ"):
            self.assertIn(pid, TABLED_PACKET_IDS)
        self.assertNotIn("DealerInfoRSP", TABLED_PACKET_IDS)
        self.assertNotIn("SeatStatus", TABLED_PACKET_IDS)


if __name__ == "__main__":
    unittest.main()
