"""Puente CC: el cerebro habla el protocolo CC de PokerX.

El APK (módulo) ya trae de fábrica un cliente CC: al arrancar,
``MyService`` lee la preferencia ``config`` (``host:port:deviceId:
password``) y conecta por TCP con ``CCServerController``. Por ese
canal el APK recibe las órdenes de jugada ya decididas
(``SCAction``) y las ejecuta con su maquinaria interna (overlay,
retardo, receptor por plataforma). El cerebro no hablaba CC: este
módulo es el servidor que faltaba, para que el consejo del
cerebro llegue a la mesa como ``SCAction`` sin tocar la APK.

Protocolo (verificado en estático contra el DEX decompilado;
``output/analysis/chessai/cc/`` del laboratorio):

- TCP en claro, un paquete = cabecera de 22 bytes big-endian
  (``int64 size``, ``int8 type``, ``int32 timestamp`` en segundos,
  ``int64 nsequence``, ``int8 zlib``) + ``size`` bytes de datos.
  Con ``zlib = 0`` (codec directo, ``cc_transfer_method="0"`` en
  la APK) los datos son el protobuf en claro, sin compresión ni
  cifrado. Los demás codecs (1 AES, 2 gzip, 3 gzip+AES) no se
  usan: el servidor solo acepta y emite ``zlib = 0``.
- Tipos (``TypeEnum``): 0 ``CSLogin``, 1 ``SCLogin``,
  4 ``SCAction``, 5 ``SCFuelBalance``, 6 ``CSPacket``,
  7 ``CSPing``, 11 ``SCSettings``, 14 ``CSSettings``.
- Conversación: el APK conecta y manda ``CSLogin`` (tipo 0) con
  ``deviceId``/``password`` de su ``config``; el servidor responde
  ``SCLogin`` (tipo 1) con ``loginSuccess=true`` y
  ``workMode=2`` (SEMIAUTOMATIC). Si ``loginSuccess`` es falso,
  el APK desconecta y reintenta en bucle. Después el APK manda
  ``CSPing`` (tipo 7, vacío) cada 3 s; el servidor responde con
  ``SCFuelBalance`` (tipo 5, ``coinsQty`` alto), que es lo que el
  APK usa para medir el ping y para el saldo del overlay (con
  ``coinsQty`` alto no aparece la etiqueta «LB»). Tras cada
  ``CSLogin`` el servidor manda además ``SCSettings`` (tipo 11):
  el overlay solo muestra los botones de juego y de modo
  (PLO5/PLO6, Manual/Semiautomático/Automático) cuando recibe ese
  mensaje con ``code == "SETTINGS"``; sin él, ``syncModes()``
  los deja en GONE (ese fue el bug del 2026-12-02: los modos no
  aparecían porque el puente no mandaba este mensaje). El
  payload es JSON en el campo ``data`` (protobuf campo 1) de
  ``SCSettings``. Cuando el usuario toca un modo en el overlay,
  el APK manda ``CSSettings`` (tipo 14) con el modo elegido; el
  puente lo guarda por dispositivo y le devuelve un
  ``SCSettings`` con esa selección, para que el marcado no se
  pierda en la siguiente sincronización periódica del overlay.
  El tráfico de mesa llega como ``CSPacket`` (tipo 6, JSON): se
  entrega al callback de ingesta registrado en
  ``CCBridge.on_cspacket`` (``app_local/cc_ingest.py``), que lo
  traduce y lo mete al feed por el mismo camino interno que el
  POST /api/feed/event; sin callback registrado, solo se cuenta
  (el comportamiento anterior). La orden es ``SCAction`` (tipo 4): ``type`` (enum ACTION),
  ``subtype``, ``delay`` (ms), ``amount`` (float32, fichas a
  AÑADIR), ``message`` (texto que el overlay muestra antes de
  ejecutar) y ``arguments`` (JSON, vacío en jugadas normales).
  No hay ACK: el APK ejecuta y confirma solo en su overlay
  («Applied action: ...»).

Vida de la conexión: como no hay ACK, un «enviado» no
prueba llegada, y una pantalla que muere en silencio (sin
FIN) dejaba su entrada en el registro para siempre — se la
contaba como conectada y su consejo ni se generaba (falla 1
del diagnóstico CC, Fase 2). El puente lo vigila con
keepalive TCP en cada socket aceptado, SO_RCVTIMEO en la
lectura y un barredor propio que expulsa y registra las
conexiones sin señal de vida por más de
``PING_SILENCE_LIMIT_S`` (el CSPing llega cada 3 s): lo
«conectado» del puente es vida reciente comprobada, no
pertenencia histórica a un diccionario.

Identidad: el ``deviceId`` del ``CSLogin`` es el usuario del
panel (la APK modificada escribe
``config = "45.32.207.189:19001:<usuario>:cc"`` tras su login).
La contraseña del ``CSLogin`` se acepta siempre y solo se
registra: por eso la APK escribe la cadena fija ``"cc"`` y NO
la clave del panel, que no debe viajar en claro por este canal.

Multi-sesión: un mismo usuario puede conectar desde VARIOS
emuladores a la vez (cada uno con su cuenta de juego). La
clave de DISPOSITIVO es ``usuario + "-" + AndroidID``, con el
AndroidID en el campo 7 (``serial``) del ``CSLogin`` — la APK
ya lo manda (verificado en vivo en la captura: jugador1
``43827d55533492b0``, jugador2 ``258634aeb3e3871d``; sin
serial, la clave es solo el usuario). Las conexiones, los
contadores y el enrutado de SCAction van por clave de
dispositivo, no por usuario: dos emuladores del mismo usuario
coexisten (cada uno con su conexión y su traductor), y una
reconexión del MISMO dispositivo reemplaza solo su propia
conexión. El campo ``deviceId`` que viaja DENTRO de los
mensajes SCAction/SCSettings/SCFuelBalance sigue siendo el
usuario del panel (es el deviceId que la APK tiene en su
config); la clave de dispositivo solo vive en el cerebro.

Solo stdlib (el cerebro no suma dependencias: ``treys`` sigue
siendo la única). El servidor corre en el mismo proceso que el
feed HTTP, en su propio puerto TCP (19001 por defecto).
"""

from __future__ import annotations

from collections import deque
import copy
import json
import random
import socket
import socketserver
import struct
import threading
import time
from datetime import datetime, timezone

# Tipos CC (TypeEnum del DEX).
CS_LOGIN = 0
SC_LOGIN = 1
SC_ACTION = 4
SC_FUEL_BALANCE = 5
CS_PACKET = 6
CS_PING = 7
SC_SETTINGS = 11
CS_SETTINGS = 14

# Enum ACTION de Messages.SCAction.
ACTION = {
    "NONE": 0, "BET": 1, "CHECK": 2, "FOLD": 3, "RAISE": 4,
    "CALL": 5, "OFCPUT": 6, "INFO": 7, "INSURANCE": 8,
    "BUYIN": 9, "SITIN": 10, "SITOUT": 11, "EXIT": 12,
    "HALT": 13, "ALERT": 14, "STANDUP": 15, "EXITNEXT": 16,
    "AUTHORIZATION": 17, "ENTERCLUB": 18, "SCANTABLES": 19,
    "OPENTABLE": 20, "ROWS_DENIED": 21, "TAP_PLAYER": 22,
    "GET_BALANCE": 23, "RESTART": 24, "RETURN_BALANCE": 25,
    "USER_DATA": 26, "CHAT_DATA": 27, "CALLTIME": 28,
    "PREFOLD": 29, "CAPTCHA": 30, "RUN_TWICE": 31,
}

# workMode de SCLogin: NONEE=0, MANUAL=1, SEMIAUTOMATIC=2,
# AUTOMATIC=3. SEMIAUTOMATIC es el modo del prototipo.
WORKMODE_SEMIAUTOMATIC = 2

_HEADER = struct.Struct(">qbiqb")  # 22 bytes: size, type, ts, seq, zlib
_HEADER_SIZE = _HEADER.size

DEFAULT_PORT = 19001
DEFAULT_FUEL_COINS = 1_000_000  # Alto a propósito: sin etiqueta «LB».

# Vida de la conexión (falla 1 del diagnóstico CC, Fase 2:
# el socket medio muerto). El protocolo no trae ACK y un
# ``sendall`` exitoso solo dice que los bytes entraron al
# buffer del kernel: una pantalla que muere en silencio (APK
# colgada, red caída sin FIN) quedaba en el registro para
# siempre, contada como conectada, y su consejo ni se
# generaba. Tres capas lo vigilan ahora, todas en el puente:
# keepalive TCP en cada socket aceptado, un barredor que
# expulsa las conexiones sin señal de vida, y SO_RCVTIMEO de
# respaldo en la lectura. La señal de vida es la actividad
# entrante del dispositivo; su piso garantizado es el CSPing,
# que la APK manda cada 3 s aunque no haya juego.
#
# Límite de silencio: 20 s ≈ 6-7 pings seguidos perdidos. Muy
# por encima de cualquier jitter o hipo de red de una APK sana
# (que nunca calla más de ~3 s) y muy por debajo de los
# 13-30 min que tardan las retransmisiones del kernel en
# declarar muerta una conexión sin keepalive: la pantalla
# muerta se detecta en ≤ ~22 s (límite + una pasada).
PING_SILENCE_LIMIT_S = 20.0
# Cadencia del barredor de conexiones muertas.
SWEEP_INTERVAL_S = 2.0
# Keepalive TCP (Linux): primera sonda a los 15 s sin datos
# (una conexión sana recibe el ping cada 3 s, así que en
# salud las sondas casi nunca salen), luego cada 5 s, y a la
# 3ª sonda sin respuesta el kernel declara muerta la conexión
# (~30 s de silencio total) y la lectura del hilo despierta
# con error. Es el respaldo del barredor, no el mecanismo
# principal: el que expulsa y REGISTRA es el barredor.
KEEPALIVE_IDLE_S = 15
KEEPALIVE_INTERVAL_S = 5
KEEPALIVE_COUNT = 3

# Pausa de meditación antes de ejecutar el SCAction (ms):
# aleatoria POR DECISIÓN, para que el overlay se vea antes
# de ejecutar y la jugada no salga instantánea. Un solo
# rango, 2000-5000 ms, para TODAS las decisiones (sin
# distinción por acción): el retraso VARIABLE enmascara el
# motivo ante los rivales (no saben si se tarda por duda o
# por buena mano); la decisión en sí no cambia, solo el
# momento de la acción. El SCAction se manda DE INMEDIATO
# cuando la decisión está tomada — el texto llega rápido —
# y el campo delay retrasa solo el CLIC en semi/automático;
# en MANUAL el consejo llega sin retraso y Hugo decide si
# lo sigue. RETARDO 2-5 s (cambio de Hugo 2026-12-07): el
# consejo llega rápido en cuanto está listo, pero la acción
# espera 2-5 s desde que empezó el turno, para que la
# apuesta se registre y el jugador tenga tiempo de verla.
# El viejo ``DEFAULT_ACTION_DELAY_MS = 800`` fijo se
# eliminó: ya no hay un retardo único por defecto.
ACTION_DELAY_MIN_MS = 2000
ACTION_DELAY_MAX_MS = 5000


def screen_amount(amount: float, decision: dict) -> float | None:
    """Cantidad en UNIDAD DE PANTALLA para el ``message`` del
    SCAction, o None si no hay con qué convertirla.

    El consejo trae el ``amount`` en fichas del tráfico y, si la
    mesa lo declaró, ``display_factor`` (unidad de pantalla por
    ficha: PLO5 0.035, doble 0.03) o la cantidad ya convertida
    en ``display_amount``. La mostrada se redondea a 2
    decimales (sin redondeo, el float deja «0.28000000000000002»).
    SOLO presentación: el ``amount`` de ejecución no se toca.
    Sin factor ni cantidad de pantalla, o con amount 0, None:
    el mensaje cae a las fichas del tráfico (o a la acción sola).

    El redondeo es DECIMAL exacto (no float): 15 fichas x 0.035
    son 0.525 y la pantalla muestra 0.52 (redondeo mitad-par
    sobre el decimal exacto); con float, 15*0.035 da
    0.52500000000000002 y redondea a 0.53, que NO es lo que
    muestra la pantalla (vivo 2026-12-04, mesa 14: CALL 15 ->
    «CALL 0.52», CALL 22 -> «CALL 0.77»)."""
    if not isinstance(decision, dict):
        return None
    shown = decision.get("display_amount")
    if shown is not None:
        try:
            shown = float(shown)
        except (TypeError, ValueError):
            return None
        if shown <= 0:
            return None
        return round(shown, 2)
    factor = decision.get("display_factor")
    try:
        factor = float(factor)
    except (TypeError, ValueError):
        return None
    if factor <= 0 or not amount:
        return None
    try:
        from decimal import Decimal, ROUND_HALF_EVEN
        shown = (Decimal(str(amount)) * Decimal(str(factor))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        return float(shown)
    except Exception:
        return round(float(amount) * factor, 2)


def decision_delay_ms(action: str,
                      rng: random.Random | None = None) -> int:
    """Pausa aleatoria (ms) antes de ejecutar una decisión.

    RETARDO 2-5 s (cambio de Hugo 2026-12-07): la acción
    espera 2-5 s para que la apuesta se registre y el jugador
    tenga tiempo de ver el consejo. ``rng`` solo existe para
    semillar la prueba; sin él se usa el generador global de
    ``random``. Un retardo explícito del llamador (parámetro
    ``delay_ms`` de ``send_decision``/``send_action``) no pasa
    por aquí: se usa tal cual, sin aleatoriedad ni tope.
    """
    rand = rng if rng is not None else random
    return rand.randint(ACTION_DELAY_MIN_MS, ACTION_DELAY_MAX_MS)


def delay_desde_turno(turn_started_at, now=None, rng=None):
    """Retardo (ms) para que la acción caiga 2-5 s después de
    que empezó el turno, no después de que llega el consejo.

    ``turn_started_at`` es el sello monotónico (segundos) de
    cuando le tocó el turno al héroe; ``now`` es el momento
    actual (por defecto, ahora). Se sortea un objetivo total
    de 2-5 s desde el inicio del turno y se descuenta lo ya
    transcurrido; si ya pasaron más de 5 s, el clic es
    inmediato (0 ms). Sin sello de turno (None), se devuelve
    el aleatorio normal (``decision_delay_ms``).

    El consejo llega rápido en cuanto está listo (Hugo
    2026-12-07); solo el CLIC espera 2-5 s.
    """
    if turn_started_at is None:
        return decision_delay_ms("CALL", rng)
    if now is None:
        now = time.monotonic()
    transcurrido = (now - turn_started_at) * 1000.0
    objetivo = (rng if rng is not None else random).randint(
        ACTION_DELAY_MIN_MS, ACTION_DELAY_MAX_MS)
    return max(0, int(objetivo - transcurrido))


def device_key(usuario: str, serial: str = "") -> str:
    """La clave de DISPOSITIVO de una pantalla: el usuario del
    panel más su AndroidID, con "-" (nunca ":", que rompería
    el parseo de la config de 4 partes
    «IP:puerto:usuario:cc»).

    El AndroidID es el campo 7 (``serial``) del CSLogin, que
    la APK ya manda; sin serial (cliente de pruebas, APK
    vieja), la clave es solo el usuario — el caso de un solo
    dispositivo por usuario se comporta como antes."""
    usuario = str(usuario or "").strip() or "sin_device"
    serial = str(serial or "").strip()
    return f"{usuario}-{serial}" if serial else usuario


# ---------------------------------------------------------------------
# Protobuf mínimo (wire format, sin dependencias)
# ---------------------------------------------------------------------

def _varint(n: int) -> bytes:
    if n < 0:
        n += 1 << 64
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _tag(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _var_field(field: int, value: int) -> bytes:
    return _tag(field, 0) + _varint(int(value))


def _str_field(field: int, value: str) -> bytes:
    raw = str(value).encode("utf-8")
    return _tag(field, 2) + _varint(len(raw)) + raw


def _float_field(field: int, value: float) -> bytes:
    return _tag(field, 5) + struct.pack("<f", float(value))


def _parse_protobuf(data: bytes) -> list[tuple[int, int, object]]:
    """Parseo genérico: [(campo, wire_type, valor)].

    wire 0 -> int, wire 2 -> bytes, wire 5 -> float32.
    Otros wires se devuelven como bytes crudos.
    """
    fields: list[tuple[int, int, object]] = []
    i = 0
    n = len(data)
    while i < n:
        key, i = _read_varint(data, i)
        field = key >> 3
        wire = key & 7
        if wire == 0:
            value, i = _read_varint(data, i)
            fields.append((field, wire, value))
        elif wire == 2:
            size, i = _read_varint(data, i)
            fields.append((field, wire, data[i:i + size]))
            i += size
        elif wire == 5:
            fields.append((field, wire,
                           struct.unpack("<f", data[i:i + 4])[0]))
            i += 4
        elif wire == 1:
            fields.append((field, wire, data[i:i + 8]))
            i += 8
        else:
            raise ValueError(f"wire type no soportado: {wire}")
    return fields


def _read_varint(data: bytes, i: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = data[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _field_str(fields, number: int) -> str:
    for field, wire, value in fields:
        if field == number and wire == 2:
            return bytes(value).decode("utf-8", "replace")
    return ""


# ---------------------------------------------------------------------
# Mensajes CC (codificación)
# ---------------------------------------------------------------------

def encode_sclogin(*, login_success: bool = True,
                   work_mode: int = WORKMODE_SEMIAUTOMATIC,
                   wle: bool = False, args: str = "") -> bytes:
    """SCLogin (tipo 1). Solo se leen loginSuccess, workMode,
    wle y args; mode y sessionInfo pueden ir vacíos."""
    out = _var_field(1, 1 if login_success else 0)
    out += _var_field(5, work_mode)
    out += _var_field(6, 1 if wle else 0)
    if args:
        out += _str_field(4, args)
    return out


def encode_scaction(*, action: str, amount: float, delay_ms: int = 0,
                    subtype: int = 0, message: str = "",
                    arguments: str = "", device_id: str = "") -> bytes:
    """SCAction (tipo 4). ``action`` es el nombre en mayúsculas
    del enum ACTION (BET/CHECK/FOLD/RAISE/CALL...); ``amount``
    son las fichas a AÑADIR, tal cual las da el cerebro."""
    if action not in ACTION:
        raise ValueError(f"Acción CC desconocida: {action!r}")
    out = _var_field(1, ACTION[action])
    out += _var_field(2, subtype)
    out += _var_field(3, int(delay_ms))
    out += _float_field(5, float(amount))
    if message:
        out += _str_field(6, message)
    if arguments:
        out += _str_field(7, arguments)
    if device_id:
        out += _str_field(8, device_id)
    return out


def encode_fuel_balance(coins_qty: int, device_id: str = "") -> bytes:
    """SCFuelBalance (tipo 5): saldo visible + medida de ping."""
    out = _var_field(1, int(coins_qty))
    if device_id:
        out += _str_field(2, device_id)
    return out


# Ajustes que el puente manda tras cada CSLogin (SCSettings,
# tipo 11). El overlay solo enciende los botones cuando recibe
# este JSON con code == "SETTINGS" (Overlay.syncModes() apaga
# todo en cada pasada si no lo hay). Los nombres del arreglo
# ALL van en minúscula porque Overlay.getResIdByString los pasa
# por toLowerCase antes de resolver el ID del layout; el modo
# seleccionado debe coincidir en caso con su entrada del
# arreglo (la comparación es equals sensible a mayúsculas).
# Si con minúsculas los botones aparecen pero ninguno queda
# marcado como activo, probar selectedMode en mayúsculas.
DEFAULT_SETTINGS = {
    "code": "SETTINGS",
    "gameTypes": {
        "options": {
            # Solo los tres MODOS (corrección de Hugo 2026-12-04):
            # el overlay muestra únicamente manual / semiautomático
            # / automático. Los tipos de juego (plo5, plo6, nlh)
            # NO van en ALL: el usuario no elige el tipo de juego
            # en el overlay — la variante la trae el tráfico de la
            # mesa. Esto además elimina la causa del NPE de
            # enableModes: «holdem» no tenía caso en
            # Overlay.getResIdByString (devolvía -1, findViewById
            # null) y parseModes abortaba antes de encender los
            # modos. «selectedGameType» se sigue mandando aparte
            # (la APK lo lee para saber la variante), pero ningún
            # botón de tipo de juego se habilita ni aparece.
            "ALL": ["manual", "semiautomatic", "automatic"],
            "selectedGameType": "plo5",
            "selectedMode": "semiautomatic",
        },
    },
}


def encode_scsettings(data: str, device_id: str = "") -> bytes:
    """SCSettings (tipo 11). ``data`` es el JSON de ajustes
    (protobuf campo 1); el campo 2 lleva el deviceId."""
    out = _str_field(1, str(data))
    if device_id:
        out += _str_field(2, device_id)
    return out


def parse_settings_json(data: bytes) -> dict:
    """El JSON del campo data (protobuf campo 1) de un
    SCSettings/CSSettings. {} si no es JSON válido."""
    fields = _parse_protobuf(data)
    raw = _field_str(fields, 1)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def encode_cslogin(*, device_id: str, password: str = "cc",
                   version: str = "", lang: str = "",
                   bundle_identifier: str = "pppoker",
                   device: str = "", serial: str = "",
                   tweak_version: str = "", os: str = "Android") -> bytes:
    """CSLogin (tipo 0), como lo manda el APK. Solo se usa en
    pruebas (el cliente real es la APK); el servidor lo parsea."""
    out = _str_field(1, device_id)
    out += _str_field(2, password)
    out += _str_field(3, version)
    out += _str_field(4, lang)
    out += _str_field(5, bundle_identifier)
    out += _str_field(6, device)
    out += _str_field(7, serial)
    out += _str_field(8, tweak_version)
    out += _str_field(9, os)
    return out


def frame_package(pkg_type: int, data: bytes, nsequence: int,
                  *, zlib: int = 0) -> bytes:
    """Un paquete CC completo: cabecera de 22 bytes + datos."""
    header = _HEADER.pack(len(data), pkg_type,
                          int(time.time()), int(nsequence), zlib)
    return header + data


def _read_exact(conn, size: int) -> bytes:
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = conn.recv(remaining)
        if not chunk:
            raise ConnectionError("Conexión CC cerrada")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_package(conn) -> tuple[int, bytes]:
    """Lee un paquete CC del socket: (type, datos ya en claro).

    Solo acepta ``zlib = 0`` (directo); cualquier otro codec se
    rechaza porque este servidor no lo implementa.
    """
    header = _read_exact(conn, _HEADER_SIZE)
    size, pkg_type, _timestamp, _seq, zlib = _HEADER.unpack(header)
    if zlib != 0:
        raise ValueError(f"Codec CC no soportado: zlib={zlib} "
                         "(este servidor solo habla directo, 0)")
    if size < 0 or size > 16 * 1024 * 1024:
        raise ValueError(f"Tamaño de paquete CC absurdo: {size}")
    data = _read_exact(conn, size) if size > 0 else b""
    return pkg_type, data


def parse_cslogin(data: bytes) -> dict:
    """Los campos del CSLogin que el servidor registra."""
    fields = _parse_protobuf(data)
    return {
        "device_id": _field_str(fields, 1),
        "password": _field_str(fields, 2),
        "version": _field_str(fields, 3),
        "lang": _field_str(fields, 4),
        "bundle_identifier": _field_str(fields, 5),
        "device": _field_str(fields, 6),
        "serial": _field_str(fields, 7),
        "tweak_version": _field_str(fields, 8),
        "os": _field_str(fields, 9),
    }


def parse_scaction(data: bytes) -> dict:
    """Los campos del SCAction, para pruebas y registro."""
    out: dict = {}
    for field, wire, value in _parse_protobuf(data):
        if field == 1 and wire == 0:
            out["type"] = int(value)
        elif field == 2 and wire == 0:
            out["subtype"] = int(value)
        elif field == 3 and wire == 0:
            out["delay"] = int(value)
        elif field == 4 and wire == 0:
            out["lifetime"] = int(value)
        elif field == 5 and wire == 5:
            out["amount"] = float(value)
        elif field == 6 and wire == 2:
            out["message"] = bytes(value).decode("utf-8", "replace")
        elif field == 7 and wire == 2:
            out["arguments"] = bytes(value).decode("utf-8", "replace")
        elif field == 8 and wire == 2:
            out["device_id"] = bytes(value).decode("utf-8", "replace")
    return out


# Campos de Messages$CSPacket (messages.proto del DEX, verificado
# contra CCServerController.sendMessage y Messages.java):
# direction=1 (enum DIRECTION: NONE=0, IN=1, OUT=2), format=2
# (int32), type=3 (string), data=4 (bytes), deviceId=5 (string).
# Lo que la APK pone en cada uno (sendMessage(String), ~línea 1149
# del smali): type = el «PacketId» del JSON de tráfico; direction =
# OUT(2) si «PacketDirection» es «ClientToServer» y si no IN(1);
# format = 1; data = el JSON ENTERO de toLogString en UTF-8 (salvo
# PacketId con «PokerBros», que manda solo «PacketData»); deviceId
# NO se fija en este camino (queda vacío: el puente usa el deviceId
# del CSLogin de la conexión, que es el usuario del panel).
def parse_cspacket(data: bytes) -> dict:
    """Los campos de un CSPacket (tipo 6)."""
    out: dict = {"direction": 0, "format": 0, "type": "",
                 "data": b"", "device_id": ""}
    for field, wire, value in _parse_protobuf(data):
        if field == 1 and wire == 0:
            out["direction"] = int(value)
        elif field == 2 and wire == 0:
            out["format"] = int(value)
        elif field == 3 and wire == 2:
            out["type"] = bytes(value).decode("utf-8", "replace")
        elif field == 4 and wire == 2:
            out["data"] = bytes(value)
        elif field == 5 and wire == 2:
            out["device_id"] = bytes(value).decode("utf-8", "replace")
    return out


def encode_cspacket(*, packet_type: str, direction: int = 1,
                    format: int = 1, data: bytes = b"",
                    device_id: str = "") -> bytes:
    """CSPacket (tipo 6), como lo arma la APK en
    ``CCServerController.sendMessage(String)``. Solo se usa en
    pruebas (el emisor real es la APK); el decodificador es
    ``parse_cspacket``."""
    out = _var_field(1, int(direction))
    out += _var_field(2, int(format))
    out += _str_field(3, str(packet_type))
    out += _tag(4, 2) + _varint(len(bytes(data))) + bytes(data)
    if device_id:
        out += _str_field(5, device_id)
    return out


# ---------------------------------------------------------------------
# Servidor
# ---------------------------------------------------------------------

def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _ReuseAddressTCPServer(socketserver.ThreadingTCPServer):
    """ThreadingTCPServer con SO_REUSEADDR.

    ``allow_reuse_address`` tiene que ser atributo de CLASE:
    el constructor enlaza el puerto antes de que una
    asignación posterior al objeto surta efecto. Sin él, un
    reinicio inmediato tras una conexión CC reciente fallaba
    con «[Errno 98] Address already in use» (el socket
    quedaba en TIME_WAIT)."""
    allow_reuse_address = True


class CCBridge:
    """Servidor CC: acepta APKs y les entrega SCAction.

    Uso: ``bridge = CCBridge(host, port); bridge.start()``.
    ``send_decision(device_key, decision)`` manda el consejo del
    cerebro (``{"action": "CALL", "amount": 20.0}``) al APK
    conectado con esa CLAVE DE DISPOSITIVO (``usuario`` o
    ``usuario-AndroidID``). Devuelve True si había una conexión
    viva y se envió. Dos emuladores del mismo usuario tienen
    claves distintas y coexisten; una reconexión del mismo
    dispositivo reemplaza solo su propia conexión.
    """

    def __init__(self, host: str = "0.0.0.0",
                 port: int = DEFAULT_PORT, *,
                 fuel_coins: int = DEFAULT_FUEL_COINS,
                 action_delay_ms: int | None = None,
                 settings: dict | None = None,
                 ping_timeout_s: float | None =
                     PING_SILENCE_LIMIT_S,
                 sweep_interval_s: float = SWEEP_INTERVAL_S):
        self.host = host
        self.port = int(port)
        self.fuel_coins = int(fuel_coins)
        # None = pausa aleatoria por decisión
        # (decision_delay_ms); un entero fija ese retardo
        # para todas (override explícito, p. ej. la variable
        # CC_ACTION_DELAY_MS o las pruebas).
        self.action_delay_ms = (None if action_delay_ms is None
                                else int(action_delay_ms))
        # Ajustes SCSettings que se mandan tras cada CSLogin.
        # Copia profunda: cada puente tiene la suya.
        self.settings = (copy.deepcopy(settings)
                         if settings is not None
                         else copy.deepcopy(DEFAULT_SETTINGS))
        self._server: socketserver.ThreadingTCPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        # Barredor de conexiones muertas (falla 1): cada
        # ``sweep_interval_s`` expulsa y registra las
        # conexiones cuya última señal de vida supere
        # ``ping_timeout_s``. None en ``ping_timeout_s``
        # desactiva el barredor Y el SO_RCVTIMEO de respaldo
        # (el keepalive TCP queda siempre).
        self.ping_timeout_s = (None if ping_timeout_s is None
                               else float(ping_timeout_s))
        self.sweep_interval_s = float(sweep_interval_s)
        self._sweeper_thread: threading.Thread | None = None
        self._sweeper_stop = threading.Event()
        # Contadores persistentes por dispositivo (para el estado
        # instantáneo: cc-estado y /salud). A diferencia del dict
        # de conexión (_clients), estos NO se reinician al
        # reconectar: son acumulados desde que arrancó el proceso.
        self._started_at = _iso_now()
        self._stats: dict[str, dict] = {}
        # Épocas (time.time) de los CSPacket recibidos, acotadas:
        # para contar cuántos llegaron en el último minuto.
        self._packet_times: deque = deque(maxlen=1000)
        # Callback de ingesta de tráfico de mesa:
        # ``on_cspacket(device_key, packet)`` con el CSPacket ya
        # decodificado (``parse_cspacket``). Lo registra quien
        # arranca el puente (feed_server.py, con la ingesta de
        # app_local/cc_ingest.py). Sin callback, los CSPacket
        # solo se cuentan. Un fallo del callback o un paquete
        # malformado NUNCA rompe la conexión CC.
        self.on_cspacket = None
        # Callback opcional al caer una conexión:
        # ``on_device_disconnect(device_key)``. Lo registra
        # quien arranca el puente (feed_server.py, para liberar
        # la letra automática de ese dispositivo). Nunca rompe
        # el puente: se traga cualquier excepción.
        self.on_device_disconnect = None
        # device_key -> {"conn", "lock", "connected_at",
        #               "last_ping", "logins", "packets",
        #               "working_mode", "game_type",
        #               "usuario", "serial"}
        self._clients: dict[str, dict] = {}
        self._seq = 0

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> None:
        if self._server is not None:
            return
        bridge = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                bridge._handle(self.request)

        server = _ReuseAddressTCPServer(
            (self.host, self.port), Handler)
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, daemon=True,
            name="puente-cc")
        self._thread.start()
        if self.ping_timeout_s is not None:
            self._sweeper_stop.clear()
            self._sweeper_thread = threading.Thread(
                target=self._sweeper_loop, daemon=True,
                name="puente-cc-barredor")
            self._sweeper_thread.start()

    def stop(self) -> None:
        self._sweeper_stop.set()
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    def connected_devices(self) -> dict[str, dict]:
        """{device_key: {usuario, serial, connected_at, last_ping,
        last_login, last_packet, last_scaction, logins, packets,
        pings, scactions, ...}} — para el panel y el diagnóstico.

        La clave es la CLAVE DE DISPOSITIVO (``usuario`` o
        ``usuario-AndroidID``); ``usuario`` y ``serial`` van
        aparte para distinguir dos emuladores del mismo usuario.
        Es el estado de la CONEXIÓN actual: los contadores se
        arrastran entre reconexiones del mismo dispositivo, pero
        el dispositivo desaparece al desconectar. Para contadores
        acumulados que sobreviven a la desconexión, ver
        ``stats()``."""
        with self._lock:
            return {
                device: {k: v for k, v in info.items()
                         if k != "conn" and k != "lock"}
                for device, info in self._clients.items()
            }

    @staticmethod
    def _new_stat() -> dict:
        """Registro persistente de contadores de un dispositivo."""
        return {"logins": 0, "packets": 0, "pings": 0, "scactions": 0,
                "last_login": None, "last_packet": None,
                "last_ping": None, "last_scaction": None,
                "connected_at": None, "connected": False,
                "usuario": None, "serial": None}

    def usuario_de_dispositivo(self, device_key: str) -> str:
        """El usuario del panel dueño de una clave de dispositivo.

        Sale del registro persistente (sobrevive a la
        desconexión); si la clave no se conoce, se devuelve tal
        cual (caso de un solo dispositivo: la clave ES el
        usuario). Nunca lanza."""
        try:
            with self._lock:
                stat = self._stats.get(str(device_key)) or {}
                info = self._clients.get(str(device_key)) or {}
            usuario = stat.get("usuario") or info.get("usuario")
            if isinstance(usuario, str) and usuario:
                return usuario
        except Exception:
            pass
        return str(device_key)

    def _stat_locked(self, device_id: str) -> dict:
        """El registro persistente de un dispositivo. Solo se llama
        con ``_lock`` tomado."""
        stat = self._stats.get(device_id)
        if stat is None:
            stat = self._new_stat()
            self._stats[device_id] = stat
        return stat

    def stats(self) -> dict:
        """Snapshot de contadores del puente (para cc-estado y
        /salud). Solo contadores y tiempos; sin datos de juego.

        Los contadores son acumulados por dispositivo desde que
        arrancó el proceso y sobreviven a las reconexiones y a
        las desconexiones (el dispositivo sigue listado con
        ``connected: False``)."""
        with self._lock:
            devices = {d: dict(s) for d, s in self._stats.items()}
            packet_times = list(self._packet_times)
        now = time.time()
        totals = {}
        for key in ("logins", "packets", "pings", "scactions"):
            totals[key] = sum(d.get(key, 0) or 0
                              for d in devices.values())
        last_packet = None
        for info in devices.values():
            stamp = info.get("last_packet")
            if stamp and (last_packet is None or stamp > last_packet):
                last_packet = stamp
        return {
            "desde": self._started_at,
            "activo": self._server is not None,
            "puerto": (self._server.server_address[1]
                       if self._server is not None else self.port),
            "dispositivos_conectados": sum(
                1 for d in devices.values() if d.get("connected")),
            "dispositivos": devices,
            "totales": totals,
            "packets_ultimo_minuto": sum(
                1 for t in packet_times if now - t <= 60),
            "ultimo_paquete": last_packet,
        }

    def send_settings(self, device_key: str, *,
                      settings: dict | None = None) -> bool:
        """SCSettings a un APK conectado. False si ese
        dispositivo no tiene conexión CC viva. Sin
        ``settings`` manda los ajustes por defecto del puente
        (los modos del overlay aparecen). ``device_key`` es la
        clave de dispositivo; el campo deviceId del mensaje
        sigue siendo el usuario del panel."""
        with self._lock:
            info = self._clients.get(str(device_key))
            if info is None:
                return False
            conn = info["conn"]
            clock = info["lock"]
            usuario = info.get("usuario") or str(device_key)
        payload = settings if settings is not None else self.settings
        data = encode_scsettings(
            json.dumps(payload, separators=(",", ":")),
            str(usuario))
        try:
            self._send(conn, clock, SC_SETTINGS, data)
            return True
        except (OSError, ConnectionError):
            self._drop(str(device_key), conn)
            return False

    def _settings_for_device(self, device_key: str) -> dict:
        """Los ajustes de un dispositivo, con su modo y juego
        seleccionados (si los eligió tocando el overlay)."""
        settings = copy.deepcopy(self.settings)
        with self._lock:
            info = self._clients.get(str(device_key))
            mode = (info or {}).get("working_mode")
            game = (info or {}).get("game_type")
        options = settings["gameTypes"]["options"]
        allowed = [str(x).lower() for x in options.get("ALL", [])]
        if isinstance(mode, str) and mode.lower() in allowed:
            options["selectedMode"] = mode.lower()
        if isinstance(game, str) and game.lower() in allowed:
            options["selectedGameType"] = game.lower()
        return settings

    def send_decision(self, device_key: str, decision: dict, *,
                      delay_ms: int | None = None,
                      subtype: int = 0) -> bool:
        """El consejo del cerebro a SCAction, al APK de
        ``device_key``. ``decision`` es el dict del consejo
        (``action`` en mayúsculas, ``amount`` fichas a añadir).
        Una sola orden por llamada: el APK descarta la anterior
        si llega otra antes de ejecutar.

        Números en pantalla: el ``amount`` del SCAction sigue en
        fichas del tráfico (la ejecución no cambia), pero el
        ``message`` lleva la cantidad en la unidad de la pantalla
        cuando la decisión trae ``display_factor`` (o la cantidad
        ya convertida en ``display_amount``): «CALL 0.28» para un
        CALL de 8 fichas con factor 0.035. Sin factor, el mensaje
        cae a las fichas del tráfico («CALL 8»), nunca se rompe
        el envío."""
        if not isinstance(decision, dict):
            return False
        action = str(decision.get("action") or "").upper()
        if action not in ACTION or action in ("NONE",):
            raise ValueError(
                f"El consejo no trae una acción jugable: {action!r}")
        amount = float(decision.get("amount") or 0.0)
        shown = screen_amount(amount, decision)
        if shown is not None:
            message = f"{action} {shown:g}"
        elif amount:
            message = f"{action} {amount:g}"
        else:
            message = action
        if delay_ms is None:
            # Sin override explícito: pausa aleatoria por
            # decisión, salvo retardo fijo del constructor.
            delay_ms = (self.action_delay_ms
                        if self.action_delay_ms is not None
                        else decision_delay_ms(action))
        return self.send_action(
            device_key, action, amount,
            delay_ms=delay_ms, subtype=subtype, message=message,
            display_factor=decision.get("display_factor"),
            display_amount=decision.get("display_amount"))

    def send_action(self, device_key: str, action: str,
                    amount: float, *, delay_ms: int = 0,
                    subtype: int = 0, message: str = "",
                    arguments: str = "",
                    display_factor: float | None = None,
                    display_amount: float | None = None) -> bool:
        """SCAction crudo a un APK conectado. False si ese
        dispositivo no tiene conexión CC viva. El campo
        deviceId del mensaje sigue siendo el usuario del panel
        (es el deviceId de la config de la APK). El ``message``
        que se ve en pantalla: si no viene, se construye en
        unidad de pantalla cuando hay factor (o cantidad ya
        convertida); sin factor, en fichas del tráfico (el
        ``amount`` de ejecución no cambia nunca)."""
        with self._lock:
            info = self._clients.get(str(device_key))
            if info is None:
                return False
            conn = info["conn"]
            clock = info["lock"]
            usuario = info.get("usuario") or str(device_key)
        if not message:
            shown = screen_amount(
                amount, {"display_factor": display_factor,
                         "display_amount": display_amount})
            if shown is not None:
                message = f"{action} {shown:g}"
            elif amount:
                message = f"{action} {amount:g}"
            else:
                message = action
        data = encode_scaction(
            action=action, amount=amount, delay_ms=delay_ms,
            subtype=subtype, message=message,
            arguments=arguments, device_id=str(usuario))
        try:
            with clock:
                self._seq += 1
                conn.sendall(frame_package(SC_ACTION, data, self._seq))
            now = _iso_now()
            with self._lock:
                info = self._clients.get(str(device_key))
                if info is not None:
                    info["scactions"] = info.get("scactions", 0) + 1
                    info["last_scaction"] = now
                stat = self._stat_locked(str(device_key))
                stat["scactions"] += 1
                stat["last_scaction"] = now
            return True
        except (OSError, ConnectionError) as exc:
            # El envío falló (socket roto o cliente que dejó de
            # leer: SO_SNDTIMEO 5 s): se da de baja la conexión
            # (se cierra y se libera la letra) y se devuelve
            # False. Que se VEA en el log como error (2026-12-04,
            # mesa 18: el log decía «enviado» y nada llegaba a
            # pantalla): un fallo de escritura no es «SIN
            # CONEXIÓN», es un socket muerto que se cierra.
            print(f"ERROR envío SCAction a {device_key} "
                  f"({action} {amount:g}): {type(exc).__name__}: "
                  f"{exc} — conexión cerrada, la pantalla debe "
                  f"reconectarse", flush=True)
            self._drop(str(device_key), conn)
            return False

    def is_connected(self, device_key: str) -> bool:
        """True si el dispositivo tiene una conexión CC viva
        (socket abierto en _clients). Sirve para distinguir, al
        mandar un consejo, «sin conexión» (nunca estuvo o ya se
        cayó) de «escritura fallida» (estaba conectado y el
        socket se rompió al escribir). La pertenencia al dict
        ya no es histórica: el barredor expulsa las conexiones
        sin señal de vida (ver ``_sweep_once``), así que True
        significa socket con vida reciente comprobada."""
        with self._lock:
            return str(device_key) in self._clients

    @staticmethod
    def _last_life_epoch(info: dict) -> float | None:
        """La época (time.time) de la última señal de vida de
        una conexión: la más reciente entre su último ping, su
        último paquete de mesa, su último login y su conexión.
        Se toma la MÁS RECENTE a propósito: cualquier tráfico
        entrante prueba vida, y el login de ESTA conexión
        cuenta — el ``last_ping`` heredado del registro
        persistente al reconectar puede ser viejísimo y no
        debe condenar a la conexión nueva. Sin ninguna marca
        parseable, None (nunca se expulsa por dato dudoso)."""
        best = None
        for key in ("last_ping", "last_packet", "last_login",
                    "connected_at"):
            stamp = info.get(key)
            if not stamp:
                continue
            try:
                epoch = datetime.fromisoformat(stamp).timestamp()
            except (TypeError, ValueError):
                continue
            if best is None or epoch > best:
                best = epoch
        return best

    def _sweep_once(self, now: float | None = None) -> list[str]:
        """Una pasada del barredor: expulsa y registra cada
        conexión cuya última señal de vida supere
        ``ping_timeout_s``. Devuelve las claves expulsadas.

        La expulsión pasa por ``_drop``: sale del dict (deja
        de contar como conectada en ``stats()`` y en
        ``is_connected``), su socket se cierra y el aviso de
        caída libera la letra del dispositivo en feed_server,
        igual que una desconexión limpia."""
        if self.ping_timeout_s is None:
            return []
        if now is None:
            now = time.time()
        stale = []
        with self._lock:
            for clave, info in self._clients.items():
                last = self._last_life_epoch(info)
                if last is None:
                    continue
                age = now - last
                if age > self.ping_timeout_s:
                    stale.append((clave, info["conn"],
                                  info.get("usuario") or clave,
                                  age))
        evicted = []
        for clave, conn, usuario, age in stale:
            print(f"Puente CC: conexión muerta expulsada: "
                  f"{clave} (usuario {usuario}) — {age:.0f} s "
                  f"sin señal de vida (límite "
                  f"{self.ping_timeout_s:.0f} s; el CSPing "
                  f"llega cada 3 s); socket cerrado, la "
                  f"pantalla debe reconectarse", flush=True)
            # _drop verifica que ESTA conexión siga siendo la
            # viva del dispositivo: si reconectó entretanto,
            # la nueva no se toca.
            self._drop(clave, conn)
            evicted.append(clave)
        return evicted

    def _sweeper_loop(self) -> None:
        """El hilo del barredor. Nunca muere por una pasada
        mala: un barredor muerto en silencio recrearía la
        falla 1 (nadie vigila), así que el fallo se imprime
        y la siguiente pasada sigue."""
        while not self._sweeper_stop.wait(self.sweep_interval_s):
            try:
                self._sweep_once()
            except Exception as exc:
                print(f"Puente CC: el barredor falló una "
                      f"pasada: {type(exc).__name__}: {exc}",
                      flush=True)

    def _drop(self, device_key: str, conn) -> None:
        removed = False
        with self._lock:
            info = self._clients.get(device_key)
            if info is not None and info["conn"] is conn:
                del self._clients[device_key]
                removed = True
                stat = self._stats.get(device_key)
                if stat is not None:
                    stat["connected"] = False
                    stat["connected_at"] = None
        # shutdown antes de close: un close() ajeno no siempre
        # despierta al hilo propio bloqueado en recv; el
        # shutdown sí (su lectura vuelve con error y el hilo
        # sale por su propio finally). Sin esto, la expulsión
        # del barredor dejaba el hilo lector zombi.
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        try:
            conn.close()
        except OSError:
            pass
        # Aviso de caída (fuera del candado: el callback no
        # debe bloquear el puente). Solo si ESTA conexión era
        # la viva del dispositivo (una conexión vieja ya
        # reemplazada no libera la letra). Quien arranca el
        # puente lo usa para liberar la letra automática de
        # ese dispositivo; un fallo suyo nunca rompe nada.
        if not removed:
            return
        handler = self.on_device_disconnect
        if handler is not None:
            try:
                handler(str(device_key))
            except Exception:
                pass

    def _send(self, conn, lock, pkg_type: int, data: bytes) -> None:
        with lock:
            self._seq += 1
            conn.sendall(frame_package(pkg_type, data, self._seq))

    def _configure_client_socket(self, conn) -> None:
        """Los timeouts y la vigilancia de vida del socket de
        un APK, al aceptarlo. Cada opción va en su propio try:
        que una no exista en la plataforma no tumba las demás
        ni la conexión.

        - SO_SNDTIMEO 5 s (2026-12-04, cuelgue al ver mesa en
          el panel): el socket CC es bloqueante; un cliente
          que deja de leer atascaba ``sendall`` para siempre y
          ese hilo dejaba colgado _LOCK (y con él, la ingesta,
          el consejo y /salud). Con el timeout el envío a un
          cliente parado falla en segundos y se le da de baja
          (send_action lo recoge como OSError).
        - SO_KEEPALIVE con sondas 15/5/3 (falla 1): si el
          camino muere en silencio, el kernel lo declara
          muerto en ~30 s y la lectura bloqueante despierta
          con error. Respaldo del barredor.
        - SO_RCVTIMEO = el DOBLE del límite de silencio
          (falla 1): si no llega NI UN byte en todo ese
          tiempo, la lectura despierta con timeout y el hilo
          da de baja la conexión por su finally. Va al doble
          a propósito: la expulsión normal la hace el
          barredor al llegar al límite, y es la que queda
          REGISTRADA; el RCVTIMEO es solo el respaldo para
          el caso de que el hilo barredor no exista o muera.
          El barredor además expulsa aunque el hilo lector
          esté ocupado en el callback de ingesta (donde no
          hay lectura que pueda despertar). En salud nunca
          salta: la APK pinguea cada 3 s, muy por debajo."""
        try:
            conn.setsockopt(
                socket.SOL_SOCKET, socket.SO_SNDTIMEO,
                struct.pack("ll", 5, 0))
        except OSError:
            pass
        try:
            conn.setsockopt(socket.SOL_SOCKET,
                            socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                conn.setsockopt(socket.IPPROTO_TCP,
                                socket.TCP_KEEPIDLE,
                                KEEPALIVE_IDLE_S)
            if hasattr(socket, "TCP_KEEPINTVL"):
                conn.setsockopt(socket.IPPROTO_TCP,
                                socket.TCP_KEEPINTVL,
                                KEEPALIVE_INTERVAL_S)
            if hasattr(socket, "TCP_KEEPCNT"):
                conn.setsockopt(socket.IPPROTO_TCP,
                                socket.TCP_KEEPCNT,
                                KEEPALIVE_COUNT)
        except OSError:
            pass
        if self.ping_timeout_s is not None:
            rcvtimeo_s = self.ping_timeout_s * 2
            secs = int(rcvtimeo_s)
            usecs = int(round((rcvtimeo_s - secs) * 1_000_000))
            try:
                conn.setsockopt(
                    socket.SOL_SOCKET, socket.SO_RCVTIMEO,
                    struct.pack("ll", secs, usecs))
            except OSError:
                pass

    def _handle(self, conn) -> None:
        clave = ""
        usuario = ""
        lock = threading.Lock()
        self._configure_client_socket(conn)
        try:
            while True:
                pkg_type, data = read_package(conn)
                if pkg_type == CS_LOGIN:
                    login = parse_cslogin(data)
                    usuario = login["device_id"] or "sin_device"
                    serial = login["serial"] or ""
                    # Clave de dispositivo: usuario + "-" +
                    # AndroidID (campo 7 del CSLogin). Dos
                    # emuladores del mismo usuario tienen claves
                    # distintas y coexisten; sin serial, la clave
                    # es solo el usuario (un solo dispositivo).
                    clave = device_key(usuario, serial)
                    now = _iso_now()
                    with self._lock:
                        old = self._clients.get(clave)
                        # Los contadores se arrastran entre
                        # reconexiones del mismo dispositivo: del
                        # registro persistente si la conexión
                        # anterior ya se cerró (antes se reiniciaban
                        # a 0 en cada CSLogin).
                        prev = old if old is not None \
                            else self._stats.get(clave) or {}
                        self._clients[clave] = {
                            "conn": conn, "lock": lock,
                            "connected_at": now,
                            "last_ping": prev.get("last_ping"),
                            "last_login": now,
                            "last_packet": prev.get("last_packet"),
                            "last_scaction": prev.get("last_scaction"),
                            "logins": prev.get("logins", 0) + 1,
                            "packets": prev.get("packets", 0),
                            "pings": prev.get("pings", 0),
                            "scactions": prev.get("scactions", 0),
                            # El modo elegido sobrevive a la
                            # reconexión del mismo dispositivo.
                            "working_mode": (old or {}).get(
                                "working_mode"),
                            "game_type": (old or {}).get("game_type"),
                            "usuario": usuario,
                            "serial": serial,
                        }
                        stat = self._stat_locked(clave)
                        stat["logins"] += 1
                        stat["last_login"] = now
                        stat["connected"] = True
                        stat["connected_at"] = now
                        stat["usuario"] = usuario
                        stat["serial"] = serial
                    if old is not None and old["conn"] is not conn:
                        try:
                            old["conn"].close()
                        except OSError:
                            pass
                    self._send(conn, lock, SC_LOGIN, encode_sclogin())
                    # Sin este mensaje el overlay deja los modos
                    # en GONE: Overlay.syncModes solo enciende
                    # con code == "SETTINGS".
                    self.send_settings(
                        clave,
                        settings=self._settings_for_device(clave))
                elif pkg_type == CS_PING:
                    self._send(conn, lock, SC_FUEL_BALANCE,
                               encode_fuel_balance(self.fuel_coins,
                                                   usuario))
                    now = _iso_now()
                    with self._lock:
                        info = self._clients.get(clave)
                        if info is not None:
                            info["last_ping"] = now
                            info["pings"] = info.get("pings", 0) + 1
                        if clave:
                            stat = self._stat_locked(clave)
                            stat["pings"] += 1
                            stat["last_ping"] = now
                elif pkg_type == CS_PACKET:
                    now = _iso_now()
                    with self._lock:
                        info = self._clients.get(clave)
                        if info is not None:
                            info["packets"] += 1
                            info["last_packet"] = now
                        if clave:
                            stat = self._stat_locked(clave)
                            stat["packets"] += 1
                            stat["last_packet"] = now
                            self._packet_times.append(time.time())
                    # Tráfico de mesa hacia el cerebro (el camino
                    # de datos por CC): se entrega al callback de
                    # ingesta si hay uno registrado. El callback
                    # corre en el hilo de ESTA conexión; un paquete
                    # malformado o un fallo suyo no rompe nada: se
                    # traga y la conexión sigue viva.
                    handler = self.on_cspacket
                    if handler is not None:
                        try:
                            handler(clave, parse_cspacket(data))
                        except Exception:
                            pass
                elif pkg_type in (CS_SETTINGS, SC_SETTINGS):
                    # El APK avisa qué modo eligió el usuario en
                    # el overlay: {code: "SETTINGS",
                    # settings: {game_type, working_mode}}.
                    # Se guarda por dispositivo y se le devuelve
                    # un SCSettings con esa selección, para que
                    # el marcado no se pierda en la siguiente
                    # sincronización periódica del overlay.
                    settings = parse_settings_json(data)
                    chosen = settings.get("settings") or {}
                    if isinstance(chosen, dict) and device_key:
                        mode = chosen.get("working_mode")
                        game = chosen.get("game_type")
                        with self._lock:
                            info = self._clients.get(clave)
                            if info is not None:
                                if isinstance(mode, str) and mode:
                                    info["working_mode"] = mode
                                if isinstance(game, str) and game:
                                    info["game_type"] = game
                        self.send_settings(
                            clave,
                            settings=self._settings_for_device(
                                clave))
                else:
                    # Tipos sin handler (screenshots, TES...):
                    # se ignoran, la conexión sigue viva.
                    pass
        except (ConnectionError, OSError, ValueError):
            pass
        finally:
            if clave:
                self._drop(clave, conn)
            else:
                try:
                    conn.close()
                except OSError:
                    pass
