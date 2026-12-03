"""Decodificador protobuf minimo (solo stdlib) para los registros PPPoker
con PacketData solo.

Contexto: algunos registros PPPoker llegan por el puente CC con `data`
= solo el PacketData (base64 del cuerpo protobuf, sin envoltura
toLogString con Json). El mecanismo de decodificacion existe solo en
el APK (clase `shell.ppp.<PacketId>` + `parseFrom`). Este modulo lo
reimplementa con el formato de cable protobuf y las tablas de campos
del informe PPP-focus §2 (decompilados JADX de `shell.ppp`).

Sin runtime protobuf ni clases generadas. Solo stdlib.

Reglas:
- Solo los PacketIds con tabla en FIELD_TABLES se decodifican; los
  demas devuelven None (la captura dira cuales llegan asi).
- Los codigos de carta quedan como INT: el codec int->carta es un
  mapa aparte (CC_CARD_MAP), no trabajo de este modulo. Nunca se
  inventan letras de carta.
- Los numeros de campo que no estan en la tabla se SALTAN por tipo
  de cable: no rompen la decodificacion y no aparecen en el resultado.
- Un mensaje anidado sin tabla (p. ej. SeatStatus, sin numeros de
  campo en el material) se devuelve como bytes crudos, para no perder
  el dato; en cuanto su tabla exista se decodifica.
- Cualquier byte truncado o mal formado devuelve None, nunca una
  excepcion.
"""

import base64
import struct

__all__ = ["decode_packet_data", "FIELD_TABLES", "TABLED_PACKET_IDS"]


class _Truncated(Exception):
    """Los bytes se acaban a mitad de un campo."""


class _BadWireType(Exception):
    """Tipo de cable invalido o varint demasiado largo."""


# ---------------------------------------------------------------------------
# Tablas de campos (PPP-focus §2). Cada entrada: (nº campo, nombre, kind,
# repetido). Kinds: "varint" (int/enum), "sint" (zigzag), "bool", "long"
# (int64 con signo), "string", "bytes", "fixed32", "fixed64", "float",
# "double", "msg:<Tipo>" (mensaje anidado). Solo se listan los campos
# con numero confirmado en §2; el resto se salta por tipo de cable.
# ---------------------------------------------------------------------------

_PLAYER_HANDS = [
    (1, "uid", "long", False),
    (2, "name", "string", False),
    (3, "cards", "varint", True),
    (4, "profit", "long", False),
    (5, "position", "varint", False),
    (6, "jackpotReward", "long", False),
    (7, "bIsShow", "bool", False),
    (8, "iBeginChip", "long", False),
    (9, "bCardShow", "bool", False),
    (10, "playStatus", "varint", False),
    (11, "ploloProfit", "long", False),
    (12, "plohiProfit", "long", False),
    (13, "userDiscardCard", "varint", False),
    (14, "sevenDeuceWin", "bool", False),
    (15, "sevenDeuceReward", "long", False),
    (16, "jackpotFee", "long", False),
    (17, "firstBoardProfit", "long", False),
    (18, "secondBoardProfit", "long", False),
    (19, "jackpotFeeType", "varint", False),
]

FIELD_TABLES = {
    "RoomInfo": [
        (1, "roomid", "varint", False),
        (2, "roomName", "string", False),
        (3, "ownerName", "string", False),
        (4, "blind", "long", False),
        (5, "ante", "long", False),
        (6, "minBuyin", "long", False),
        (9, "seatNum", "varint", False),
        (10, "ownerid", "varint", False),
        (11, "roomType", "varint", False),
        (17, "clubid", "varint", False),
        (19, "defaultBuyin", "long", False),
        (22, "maxBuyin", "long", False),
        (23, "isRunMultiTimes", "bool", False),
        (24, "isInsurance", "bool", False),
        (26, "clubName", "string", False),
        (35, "roomMode", "varint", False),
        (38, "gameMode", "varint", False),
        (41, "calltimeMinutes", "varint", False),
        (52, "isEvchop", "bool", False),
        (61, "isCaptcha", "bool", False),
        (70, "isJackpot", "bool", False),
        (72, "bombpotType", "varint", False),
        (73, "cycleBombpotHands", "varint", False),
        (74, "cycleBombpotSeconds", "varint", False),
        (75, "handsToBombpot", "varint", False),
        (76, "secondsToBombpot", "varint", False),
        (77, "isInBombpot", "bool", False),
        (78, "minBombTimes", "varint", False),
        (79, "maxBombTimes", "varint", False),
        (80, "bombpotAdditionalBoard", "varint", False),
        (81, "additionalBoard", "varint", False),
        (83, "isBombpotWithoutEvchop", "bool", False),
        (86, "calltimeType", "varint", False),
    ],
    "TableStatus": [
        (1, "isPlaying", "bool", False),
        (2, "actionIdx", "varint", False),
        (3, "dIdx", "varint", False),
        (4, "sbIdx", "varint", False),
        (5, "bbIdx", "varint", False),
        (6, "seat", "msg:SeatStatus", True),
        (7, "pool", "long", True),
        (8, "stage", "varint", False),
        (9, "board", "varint", True),
        (10, "tid", "varint", False),
        (11, "isFinalTable", "bool", False),
        (12, "multiBoards", "msg:MultiBoard", True),
        (14, "isWaitSync", "bool", False),
        (16, "gameid", "string", False),
        (17, "isShowCardEnable", "bool", False),
        (19, "gameType", "varint", False),
        (20, "curBlind", "long", False),
        (26, "isCompleteDiscard", "bool", False),
        (28, "isDuringDiscard", "bool", False),
        (29, "secondBoard", "varint", True),
        (30, "isInSquidRound", "bool", False),
    ],
    "HandsInfo": [
        (1, "id", "string", False),
        (2, "hands", "msg:PlayerHands", True),
        (3, "board", "varint", True),
        (4, "multiBoards", "msg:MultiBoard", True),
        (5, "isInsurance", "bool", False),
        (6, "insuranceChips", "long", False),
        (7, "iBlind", "long", False),
        (8, "iStartTime", "long", False),
        (9, "kRound", "msg:CRoundRD", True),
        (10, "iAnte", "long", False),
        (11, "hunters", "msg:HunterInfo", True),
        (12, "gametype", "varint", False),
        (13, "isEvchop", "bool", False),
        (14, "evchopProfit", "long", False),
        (15, "sevenDeuceWinner", "msg:SevenDeuceUser", True),
        (16, "bombpotChips", "long", False),
        (17, "isInDoubleBoard", "bool", False),
        (18, "secondBoard", "varint", True),
        (19, "getSquidMarkUid", "varint", False),
        (20, "squidLoser", "msg:SquidUserInfo", True),
        (21, "squidWinner", "msg:SquidUserInfo", True),
    ],
    "ActionBRC": [
        (1, "seatid", "varint", False),
        (2, "actionType", "varint", False),
        (3, "chips", "long", False),
        (4, "handChips", "long", False),
    ],
    "ActionREQ": [
        (1, "actionType", "varint", False),
        (2, "chips", "long", False),
    ],
    "RoundStartBRC": [
        (1, "stage", "varint", False),
        (2, "board", "varint", True),
        (3, "curBlind", "long", False),
        (4, "riverSqueeze", "msg:RiverSqueeze", False),
        (5, "secondBoard", "varint", True),
    ],
    "RoundOverBRC": [
        (1, "pool", "long", True),
    ],
    "HandCardRSP": [
        (1, "card1", "varint", False),
        (2, "card2", "varint", False),
        (3, "card3", "varint", False),
        (4, "card4", "varint", False),
        (5, "card5", "varint", False),
        (6, "defaultCard", "varint", False),
        (7, "card6", "varint", False),
        (8, "canViewHand", "bool", False),
        (9, "isAllin", "bool", False),
    ],
    "BombPotStartBRC": [
        (1, "roomid", "varint", False),
        (2, "startBrc", "msg:RoundStartBRC", False),
        (3, "handCard", "msg:HandCardRSP", False),
        (4, "actions", "msg:ActionBRC", True),
        (5, "roundOver", "msg:RoundOverBRC", False),
        (6, "bombpotTimes", "varint", False),
        (7, "backs", "msg:ChipsBackBRC", True),
    ],
    "WinnerRSP": [
        (1, "winner", "msg:WinningInfo", True),
    ],
    "EnterRoomRSP": [
        # Solo el campo 6 está tabulado: el RoomInfo completo de
        # la mesa a la que se entra (verificado en vivo 2026-12-03,
        # mesa 15101584: campo 6 = RoomInfo con roomid/blind/
        # additionalBoard). El resto del mensaje (perfiles de
        # jugador, avatares, table_status del Json...) se salta
        # por tipo de cable: no se pierde nada, no se inventa nada.
        (6, "roomInfo", "msg:RoomInfo", False),
    ],
}

# Tablas de tipos anidados (las de FIELD_TABLES se reutilizan como
# anidadas; PlayerHands solo existe como anidado).
NESTED_TABLES = {
    "PlayerHands": _PLAYER_HANDS,
    "RoomInfo": FIELD_TABLES["RoomInfo"],
    "RoundStartBRC": FIELD_TABLES["RoundStartBRC"],
    "HandCardRSP": FIELD_TABLES["HandCardRSP"],
    "ActionBRC": FIELD_TABLES["ActionBRC"],
    "RoundOverBRC": FIELD_TABLES["RoundOverBRC"],
}

TABLED_PACKET_IDS = sorted(FIELD_TABLES)

_WIRE_TYPE = {
    "varint": 0, "sint": 0, "bool": 0, "long": 0,
    "string": 2, "bytes": 2,
    "fixed64": 1, "double": 1,
    "fixed32": 5, "float": 5,
}

_PACKABLE = ("varint", "sint", "bool", "long",
             "fixed32", "fixed64", "float", "double")


def _read_varint(buf, pos):
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise _Truncated()
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift >= 70:
            raise _BadWireType()


def _signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def _skip(buf, pos, wire_type):
    if wire_type == 0:
        _, pos = _read_varint(buf, pos)
    elif wire_type == 1:
        pos += 8
    elif wire_type == 2:
        length, pos = _read_varint(buf, pos)
        pos += length
    elif wire_type == 5:
        pos += 4
    else:
        raise _BadWireType()
    if pos > len(buf):
        raise _Truncated()
    return pos


def _decode_scalar(buf, pos, wire_type, kind):
    """Decodifica un valor escalar; devuelve (valor, nueva_pos)."""
    if kind == "varint":
        if wire_type != 0:
            raise _BadWireType()
        value, pos = _read_varint(buf, pos)
        return _signed(value, 32), pos
    if kind == "sint":
        if wire_type != 0:
            raise _BadWireType()
        value, pos = _read_varint(buf, pos)
        return (value >> 1) ^ -(value & 1), pos
    if kind == "bool":
        if wire_type != 0:
            raise _BadWireType()
        value, pos = _read_varint(buf, pos)
        return bool(value), pos
    if kind == "long":
        if wire_type != 0:
            raise _BadWireType()
        value, pos = _read_varint(buf, pos)
        return _signed(value, 64), pos
    if kind == "string":
        if wire_type != 2:
            raise _BadWireType()
        length, pos = _read_varint(buf, pos)
        end = pos + length
        if end > len(buf):
            raise _Truncated()
        return buf[pos:end].decode("utf-8", errors="replace"), end
    if kind == "bytes":
        if wire_type != 2:
            raise _BadWireType()
        length, pos = _read_varint(buf, pos)
        end = pos + length
        if end > len(buf):
            raise _Truncated()
        return bytes(buf[pos:end]), end
    if kind in ("fixed64", "double"):
        if wire_type != 1:
            raise _BadWireType()
        if pos + 8 > len(buf):
            raise _Truncated()
        fmt = "<Q" if kind == "fixed64" else "<d"
        return struct.unpack_from(fmt, buf, pos)[0], pos + 8
    if kind in ("fixed32", "float"):
        if wire_type != 5:
            raise _BadWireType()
        if pos + 4 > len(buf):
            raise _Truncated()
        fmt = "<I" if kind == "fixed32" else "<f"
        return struct.unpack_from(fmt, buf, pos)[0], pos + 4
    raise _BadWireType()


def _decode_packed(buf, pos, wire_type, kind):
    """Decodifica un run packed (wire type 2) de escalares."""
    if wire_type != 2:
        raise _BadWireType()
    length, pos = _read_varint(buf, pos)
    end = pos + length
    if end > len(buf):
        raise _Truncated()
    values = []
    elem_wire = _WIRE_TYPE[kind]
    while pos < end:
        value, pos = _decode_scalar(buf, pos, elem_wire, kind)
        values.append(value)
    if pos != end:
        raise _BadWireType()
    return values, end


def _decode_message(buf, table):
    by_number = {}
    for number, name, kind, repeated in table:
        by_number[number] = (name, kind, repeated)
    out = {}
    pos = 0
    while pos < len(buf):
        tag, pos = _read_varint(buf, pos)
        number = tag >> 3
        wire_type = tag & 0x07
        if number == 0:
            raise _BadWireType()
        entry = by_number.get(number)
        if entry is None:
            pos = _skip(buf, pos, wire_type)
            continue
        name, kind, repeated = entry
        if kind.startswith("msg:"):
            if wire_type != 2:
                pos = _skip(buf, pos, wire_type)
                continue
            length, pos = _read_varint(buf, pos)
            end = pos + length
            if end > len(buf):
                raise _Truncated()
            nested = buf[pos:end]
            pos = end
            subtable = NESTED_TABLES.get(kind[4:])
            value = (_decode_message(nested, subtable)
                     if subtable is not None else bytes(nested))
        elif repeated and kind in _PACKABLE and wire_type == 2:
            values, pos = _decode_packed(buf, pos, wire_type, kind)
            out.setdefault(name, []).extend(values)
            continue
        else:
            try:
                value, pos = _decode_scalar(buf, pos, wire_type, kind)
            except _BadWireType:
                # Tipo de cable inesperado para este campo: saltarlo.
                pos = _skip(buf, pos, wire_type)
                continue
        if repeated:
            out.setdefault(name, []).append(value)
        else:
            out[name] = value
    return out


def decode_packet_data(packet_id, data):
    """Decodifica el PacketData (base64 del cuerpo protobuf) de un
    PacketId PPPoker.

    `data` es un string base64 (con o sin padding) o bytes. Devuelve
    un dict campo->valor (anidados como dicts, repetidos como listas,
    códigos de carta como INT), o None cuando el PacketId no tiene
    tabla, el base64 es inválido o los bytes no parsean.
    """
    table = FIELD_TABLES.get(packet_id)
    if table is None:
        return None
    if isinstance(data, str):
        padded = data + "=" * (-len(data) % 4)
        try:
            raw = base64.b64decode(padded, validate=True)
        except Exception:
            return None
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
    else:
        return None
    try:
        return _decode_message(raw, table)
    except (_Truncated, _BadWireType, ValueError, struct.error):
        return None
