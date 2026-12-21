"""Ingesta de tráfico de mesa por el canal CC (CSPacket, tipo 6).

POR QUÉ ESTE CAMINO: el servidor 17770 del APK (NetServerLocal)
NO reenvía el tráfico del juego a los clientes TCP que se conecten
a él. Verificado en el smali de la 2.0.5 (MyService.smali:2462,
onServerMessageReceivedFromClient: el tag «traffic» va solo a
onTrafficReceived, que lo manda al servidor CC o lo encola; los
únicos 2 llamadores de NetServerLocal.sendMessage son
Session.sendBroadcastFromMain y Session.sendCCMessage) y en vivo
(un lector en el 17770 recibió 3 frames PkgLocal de tag «cc», 0 de
tráfico). El alimentador por 17770 no puede funcionar por diseño:
el dato del juego sale de la app SOLO por el canal CC, como
CSPacket, y llega al puente de este cerebro. Este módulo lo lee,
lo traduce y lo mete al feed por el mismo camino interno que el
POST /api/feed/event.

FORMATO DEL CSPACKET (verificado en CCServerController.sendMessage,
~línea 1149 del smali, y en Messages.java — messages.proto):
direction=1 (enum: NONE=0, IN=1, OUT=2), format=2 (int32), type=3
(string), data=4 (bytes), deviceId=5 (string). La APK pone:
type = el «PacketId» del JSON de tráfico; direction = OUT(2) si
«PacketDirection» es «ClientToServer» y si no IN(1); format = 1;
data = el JSON ENTERO de toLogString en UTF-8 (salvo PacketId con
«PokerBros», que manda solo «PacketData»); deviceId NO se fija en
este camino — el puente usa el deviceId del CSLogin de la conexión,
que es el usuario del panel. Un CSPacket sin «PacketId» lo descarta
la propia APK antes de mandarlo (avisa y no lo envía).

TRADUCCIÓN: portada de la del alimentador del laboratorio
(``feeder/ppp_translator.py``), con las mismas reglas duras:

  1. El codec int -> 2 caracteres de PPP está CONFIRMADO en vivo
     (sesión 2026-12-02 ~23:42-23:47 CST, mesa 15084276, PLO5):
     entero = palo*256 + rango; palo 1=diamantes, 2=tréboles,
     3=corazones, 4=picas; rango = valor (J=11, Q=12, K=13, A=14).
     20/20 cartas en 4 manos + flop/turn/river de la mano 6. Sin
     mapa (o con un código sin entrada), hero_cards/board NO se
     emiten: quedan pendientes con motivo y las acciones del héroe
     se retienen hasta que lleguen las cartas. Nunca se emite una
     carta inventada.
  2. hand_id candidato, no confirmado: DealerInfoRSP.gameid >
     TableStatus.gameid > HandsInfo.id. Sin ninguno, el hand_start
     NO se emite y los eventos de esa mano quedan pendientes.
  3. ActionBRC.chips es lo que AÑADE la acción (no el total de
     calle): call = chips; bet/raise = total de calle previo +
     chips; post = chips; fold/check sin amount.
  4. SeatStatus.status se conserva tal cual, sin inventar estados.
  5. El snapshot se emite una sola vez por sesión (seq=1); un
     TableStatus posterior solo actualiza la caché de asientos.
  6. hero_cards va ANTES de la primera acción del héroe: las
     acciones del héroe que lleguen antes se RETIENEN.
  7. Dirección: el contenido de mesa gana sobre ClientToServer —
     un registro de mesa con Json se procesa aunque venga como
     ClientToServer; el eco y las notificaciones/estadísticas como
     ClientToServer se descartan (ver TABLE_STATE_PACKET_IDS).
  8. Registros de salas que no sean PPP (PacketId sin mapeo en la
     tabla) se descartan con registro, sin romper el flujo.

DIFERENCIAS con el alimentador del laboratorio (deliberadas):

  * El snapshot lleva el descriptor PLANO en el nivel superior
    (variant/boards/format/sb/bb/special_hands), que es lo que
    leen el resolutor de mesas dinámicas, el validador y la
    huella pública del cerebro. El alimentador lo anidaba bajo
    «descriptor»: con mesas precreadas pasaba (la variante y la
    ciega se ignoraban en silencio), pero el resolutor de mesas
    dinámicas lo habría rechazado (DESCRIPTOR_INVALIDO).
  * La variante sale en MAYÚSCULAS del contrato del cerebro
    (PLO5/PLO6/PLO5_DB/PLO6_DB/HOLDEM); el formato solo puede ser
    «cash» o «torneo» (roomType mtt/sng/omaha_sng/omaha_mtt ->
    torneo; el resto, cash). Una variante no soportada por el
    cerebro se rechaza en el resolutor con DESCRIPTOR_INVALIDO,
    no se disfraza de otra.
  * El traductor no hace HTTP: los eventos se aplican con el
    callback inyectado ``apply(device_id, event)`` (el cableado
    de feed_server.py), que los pasa por el resolutor de mesas
    dinámicas, la unión y el consejo, y devuelve el payload con
    letra/table/table_key/mesa_creada/avisos. Un evento rechazado
    hace rollback de su seq (el receptor no lo vio) y se registra,
    sin detener el flujo: en el CC no hay un operador que
    resincronice a mano, así que un registro malo no puede tumbar
    la sesión entera.
  * La sesión del feed es ``cc:<usuario>`` (una por pantalla CC);
    la letra se adopta del payload del primer snapshot y desde
    ahí se firma con ella.

LÍMITES CONOCIDOS (no verificados en vivo todavía):

  * El hand_id y la semántica de ActionBRC.chips siguen siendo
    supuestos documentados del informe PPP-focus: solo se cierran
    con tráfico real. El codec de cartas SÍ está confirmado en
    vivo (ver CC_CARD_MAP).
  * El canal CC confía en el deviceId del CSLogin como identidad
    del usuario (el mismo modelo de confianza que ya usa el
    puente para mandar el SCAction): quien se conecte al 19001
    con un deviceId podría inyectar tráfico como ese usuario.
    No se añade autenticación aquí; es el modelo actual del
    puente.
  * La ingesta CC no hace latido del panel (no tiene el token de
    sesión): la presencia («último latido») de la pantalla se
    queda en la hora del login hasta que el jugador use el
    alimentador HTTP o vuelva a entrar.

Solo librería estándar.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from cc_server import parse_cspacket  # noqa: F401  (re-exportado)
from estado_mesas import (  # noqa: E402  (persistencia de mesas)
    ESTADO_ESCRITURA_MIN_S,
    ESTADO_TTL_S,
    cargar_estado_dispositivo,
    guardar_estado_dispositivo,
    resumen_estado,
    validar_estado,
)

try:
    # Decodificador protobuf (ppp_protobuf.py): solo se usa para
    # el RoomInfo de entrada (EnterRoomRSP campo 6). Si no está
    # disponible, la entrada se descarta con motivo explícito.
    from ppp_protobuf import decode_packet_data
except ImportError:  # pragma: no cover - el decodificador es opcional
    decode_packet_data = None

# Historial de bugs y parones (docs/historial_bugs.md): un
# snapshot retenido es una mano que no arranca y va al historial,
# una línea por incidente. El registro es secundario y nunca puede
# romper la ingesta.
from historial_bugs import parsear_gameid, registrar_incidente

CARD_RE = re.compile(r"^[2-9TJQKA][shdc]$")
TYPES = ("snapshot", "hand_start", "hero_cards", "board", "action",
         "hand_end", "seat_left")
ACTIONS = ("fold", "check", "call", "bet", "raise", "post")
STREETS = ("flop", "turn", "river")
STREET_NEW_CARDS = {"flop": 3, "turn": 1, "river": 1}
KNOWN_HAND_KINDS = ("normal", "bomba", "pozo_fold")


class IngestError(ValueError):
    """Un evento no cumple el contrato (forma, cartas o montos)."""


class PppCardError(ValueError):
    """El mapa de cartas PPP no se puede cargar o un código no se
    resuelve."""


def validate_card(card):
    """True si la carta es un string de 2 caracteres válido ('As')."""
    return isinstance(card, str) and CARD_RE.match(card) is not None


def validate_cards(cards, what="cards"):
    """Lanza IngestError si la lista de cartas no es válida."""
    if not isinstance(cards, list):
        raise IngestError(f"{what} debe ser una lista")
    for c in cards:
        if not validate_card(c):
            raise IngestError(
                f"carta inválida en {what}: {c!r} "
                "(formato 2 caracteres, ej. 'As')")
    return cards


def check_amount(action, amount):
    """Valida la convención de amount para una acción; devuelve amount.

    fold/check: amount debe ser None (se omite). call/bet/raise/post:
    amount numérico >= 0 obligatorio.
    """
    if action in ("fold", "check"):
        if amount is not None:
            raise IngestError(
                f"{action} debe omitir amount (llegó {amount!r})")
        return None
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) \
            or amount < 0:
        raise IngestError(
            f"{action} requiere amount numérico >= 0 en fichas de la mesa")
    return amount


def common_fields(table, session, seq, etype, hand_id, source_screen):
    """Campos comunes de TODO evento del contrato."""
    return {"table": table, "session": session, "seq": seq, "type": etype,
            "hand_id": hand_id, "source_screen": source_screen}


def _validate_table_key(table_key):
    """Valida la huella de mesa (roomid): int positivo o texto de
    dígitos. Devuelve el roomid como int, o None si no se dio huella.
    La huella es SOLO el roomid: el clubid NO forma parte de ella."""
    if table_key is None:
        return None
    if isinstance(table_key, bool):
        raise IngestError("table_key debe ser el roomid (int positivo)")
    if isinstance(table_key, int):
        roomid = table_key
    elif isinstance(table_key, str) and table_key.strip().isdigit():
        roomid = int(table_key.strip())
    elif isinstance(table_key, dict):
        roomid = _validate_table_key(table_key.get("roomid"))
        if roomid is None:
            raise IngestError("table_key objeto debe traer 'roomid'")
        return roomid
    else:
        raise IngestError(f"table_key inválido: {table_key!r}")
    if roomid <= 0:
        raise IngestError(
            f"table_key debe ser un roomid positivo: {roomid!r}")
    return roomid


def build_snapshot_event(*, table, session, seq, source_screen, seats,
                         descriptor, hand=None, table_key=None, tid=None,
                         num_seats=None):
    """Evento snapshot: abre la sesión (seq=1) o resincroniza todo.

    ``descriptor`` va PLANO en el nivel superior (variant, boards,
    format, sb, bb, display_factor y, si existen, special_hands):
    es lo que leen el resolutor de mesas dinámicas, el validador y
    la huella pública. ``display_factor`` es el factor de
    presentación (unidad de pantalla por ficha del tráfico); si el
    descriptor no lo trae, el evento tampoco.
    ``seats``: lista {seat, kind, name, stack} con exactamente un
    kind="yo". Un asiento ocupado PUEDE llevar stack en 0 exacto
    (Hugo, vivo 2026-12-03): está sentado sin fichas, no recibe
    cartas esa mano y se reevalúa cada mano; el receptor lo salta
    y no bloquea la mesa. Lo que no se admite es un stack
    negativo o no numérico. ``table_key``: la huella de la mesa,
    SOLO el roomid; con ella el cerebro crea la mesa al primer
    avistamiento y asigna la letra al sentarse. ``tid``: el tid de
    TableStatus, comprobación en vivo contra el roomid.
    ``num_seats``: asientos físicos (5..9).
    """
    if not isinstance(seats, list) or not seats:
        raise IngestError("snapshot requiere seats (lista no vacía)")
    heroes = [s for s in seats if isinstance(s, dict)
              and s.get("kind") == "yo"]
    if len(heroes) != 1:
        raise IngestError(
            "snapshot requiere exactamente un asiento con kind='yo'")
    for s in seats:
        if not isinstance(s, dict):
            raise IngestError(
                "cada asiento debe ser {seat, kind, name, stack}")
        for k in ("seat", "kind", "name", "stack"):
            if k not in s:
                raise IngestError(f"asiento sin campo obligatorio: {k}")
        # El contrato numera los asientos 1..9: el receptor rechaza
        # el 0 con SNAPSHOT_INVALIDO (sesión en vivo 2026-12-02).
        # El seatid PPP 0-based se convierte con _asiento_contrato
        # antes de emitir; si un 0 llega aquí, es un bug del
        # traductor y se frena en la construcción, no en el receptor.
        seat = s["seat"]
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or not 1 <= seat <= 9:
            raise IngestError(
                f"asiento inválido en el snapshot: {seat!r} (el "
                "contrato numera 1..9)")
        # Un stack en 0 exacto es válido: asiento ocupado sin
        # fichas (no juega esa mano, se reevalúa en la siguiente).
        # Lo que no se admite es un stack negativo o no numérico.
        stack = s["stack"]
        if isinstance(stack, bool) or not isinstance(stack, (int, float)) \
                or float(stack) < 0:
            raise IngestError(
                f"stack inválido en el snapshot: asiento {s['seat']} "
                f"con stack {stack!r} (debe ser >= 0)")
    if not isinstance(descriptor, dict):
        raise IngestError("snapshot requiere descriptor (dict)")
    variant = descriptor.get("variant")
    if not isinstance(variant, str) or not variant:
        raise IngestError(
            "snapshot requiere variant en el descriptor "
            "(PLO5, PLO6, PLO5_DB, PLO6_DB o HOLDEM)")
    bb = descriptor.get("bb")
    if isinstance(bb, bool) or not isinstance(bb, (int, float)) \
            or float(bb) <= 0:
        raise IngestError(
            "snapshot requiere bb positiva en el descriptor")
    ev = common_fields(table, session, seq, "snapshot", None,
                       source_screen)
    ev["seats"] = seats
    for key in ("variant", "boards", "format", "sb", "bb",
                "display_factor", "special_hands", "tournament"):
        if descriptor.get(key) is not None:
            ev[key] = descriptor[key]
    ev["hand"] = hand
    roomid = _validate_table_key(table_key)
    if roomid is not None:
        ev["table_key"] = roomid
    if tid is not None:
        tid = _code_int(tid)
        if tid is None or tid <= 0:
            raise IngestError(f"tid debe ser un entero positivo: {tid!r}")
        ev["tid"] = tid
    if num_seats is not None:
        num_seats = _code_int(num_seats)
        if num_seats not in (5, 6, 7, 8, 9):
            raise IngestError(
                f"num_seats debe ser 5..9: {num_seats!r}")
        ev["num_seats"] = num_seats
    return ev


def build_hand_start_event(*, table, session, seq, hand_id,
                           source_screen, button, hand_kind=None,
                           dealt=None):
    """Evento hand_start: abre la mano, etiquetada con hand_kind.

    ``hand_kind`` puede ser "normal", "bomba", "pozo_fold" u otro
    nombre tal cual lo anuncia la sala. Si es None, el evento va SIN
    hand_kind: el receptor lo resuelve desde special_hands (bomba
    permanente) o lo registra como ausente. NUNCA se adivina por
    cartas ni por desarrollo, y NO se asume "normal".

    ``dealt`` (2026-12-03, mesa 6 mano 22): los asientos del
    contrato repartidos en ESTA mano (DealerInfoRSP.start_info,
    is_in_game=true). Sin la lista, el receptor cuenta a todos los
    ocupados — incluido el que se sentó en medio de la mano y
    todavía no juega — y espera su turno.
    """
    ev = common_fields(table, session, seq, "hand_start", hand_id,
                       source_screen)
    ev["button"] = button
    if dealt is not None:
        ev["dealt"] = list(dealt)
    if hand_kind is not None:
        ev["hand_kind"] = hand_kind
    return ev


def build_hero_cards_event(*, table, session, seq, hand_id,
                           source_screen, cards):
    """Evento hero_cards: cartas del héroe ANTES de su primera acción."""
    validate_cards(cards)
    if not 2 <= len(cards) <= 6:
        raise IngestError("hero_cards: entre 2 y 6 cartas")
    ev = common_fields(table, session, seq, "hero_cards", hand_id,
                       source_screen)
    ev["cards"] = list(cards)
    return ev


def build_board_event(*, table, session, seq, hand_id, source_screen,
                      street, cards=None, boards=None):
    """Evento board: SOLO las cartas nuevas de la calle (flop 3,
    turn 1, river 1). En doble board se usa ``boards``: dos listas
    de cartas nuevas [[...], [...]]; en ese caso ``cards`` debe ser
    None."""
    if street not in STREETS:
        raise IngestError("board requiere street flop/turn/river")
    n = STREET_NEW_CARDS[street]
    ev = common_fields(table, session, seq, "board", hand_id,
                       source_screen)
    ev["street"] = street
    if boards is not None:
        if cards is not None:
            raise IngestError("board: usar 'cards' o 'boards', no ambos")
        if not isinstance(boards, list) or len(boards) != 2:
            raise IngestError(
                "boards debe ser [[...], [...]] (dos boards)")
        for b in boards:
            validate_cards(b, "boards[i]")
            if len(b) != n:
                raise IngestError(
                    f"boards[i] en {street} debe tener {n} cartas nuevas")
        ev["boards"] = [list(b) for b in boards]
    else:
        validate_cards(cards)
        if len(cards) != n:
            raise IngestError(
                f"board en {street} debe traer SOLO las {n} cartas nuevas")
        ev["cards"] = list(cards)
    return ev


def build_action_event(*, table, session, seq, hand_id, source_screen,
                       seat, action, amount=None):
    """Evento action con la convención de montos del contrato."""
    if action not in ACTIONS:
        raise IngestError(f"action debe ser uno de {list(ACTIONS)}")
    amount = check_amount(action, amount)
    ev = common_fields(table, session, seq, "action", hand_id,
                       source_screen)
    ev["seat"] = seat
    ev["action"] = action
    if amount is not None:
        ev["amount"] = amount
    return ev


def build_hand_end_event(*, table, session, seq, hand_id,
                         source_screen, winners, shown_cards=None):
    """Evento hand_end: ganadores (lista de asientos que se llevan
    el bote).

    ``shown_cards`` (captura del historial, etapa 1.5): las cartas
    que los rivales MOSTRARON en el showdown, {asiento: [cartas]}
    con la clave como texto (forma JSON). Es dato de captura para
    el grabador — el receptor no lo usa para decidir nada — y solo
    viaja cuando hay algo mostrado."""
    if not isinstance(winners, list) or not winners:
        raise IngestError(
            "hand_end requiere winners (lista no vacía de asientos)")
    ev = common_fields(table, session, seq, "hand_end", hand_id,
                       source_screen)
    ev["winners"] = list(winners)
    if shown_cards:
        ev["shown_cards"] = {
            str(seat): list(cards)
            for seat, cards in shown_cards.items() if cards}
    return ev


def build_seat_left_event(*, table, session, seq, hand_id,
                          source_screen, seat):
    """Evento seat_left: un asiento se levanta en media mano
    (StandUpBRC / OtherLeaveRoomBRC).

    El receptor lo saca de la rotación de turnos DE INMEDIATO,
    sin esperar su turno y sin tocar bote, calle ni apuestas
    (ver ``_on_roster`` y ``FeedHub._ev_seat_left``). No es una
    acción ``fold``: un fold exige ser el asiento en turno y se
    rechazaría FUERA_DE_TURNO justo cuando el que se fue NO era
    el siguiente en actuar, que es el atorón que esto arregla
    (vivo 2026-12-03, mano #554). ``seat`` es el asiento del
    contrato (1..9)."""
    if isinstance(seat, bool) or not isinstance(seat, int) \
            or not 1 <= seat <= 9:
        raise IngestError(
            f"seat_left requiere asiento del contrato 1..9: {seat!r}")
    ev = common_fields(table, session, seq, "seat_left", hand_id,
                       source_screen)
    ev["seat"] = seat
    return ev


# ---------------------------------------------------------------------
# Codec de cartas PPP
# ---------------------------------------------------------------------

class PppCardCodec:
    """Traduce códigos int de carta PPP a 2 caracteres, con un mapa dado.

    Sin mapa (``configured == False``), :meth:`translate` devuelve
    None para cualquier int y registra el código en
    :attr:`missing`: el traductor lo verá como "pendiente de codec" y
    NO emitirá el evento con cartas inventadas.
    """

    def __init__(self, mapping=None):
        self.mapping = dict(mapping or {})
        self.missing = set()

    @property
    def configured(self):
        """True si hay al menos un código mapeado."""
        return bool(self.mapping)

    def translate(self, code):
        """Un código int (o carta ya en 2 caracteres) -> 'As' o None.

        Devuelve None si no hay mapa para ese código (y lo registra
        en ``missing``). Las cartas que ya vienen en 2 caracteres se
        validan y se devuelven tal cual. El código 0 es carta nula:
        devuelve None sin registrarlo como faltante.
        """
        if isinstance(code, str):
            if validate_card(code):
                return code
            raise PppCardError(
                f"carta PPP inválida (debe ser 2 caracteres): {code!r}")
        if not isinstance(code, int) or isinstance(code, bool):
            raise PppCardError(f"código de carta PPP inválido: {code!r}")
        if code == 0:
            return None
        card = self.mapping.get(code)
        if card is None:
            self.missing.add(code)
            return None
        return card

    def translate_list(self, codes):
        """Una lista de códigos int -> lista de cartas de 2 caracteres.

        Devuelve None si ALGUNA carta no se puede resolver (sin mapa
        o sin entrada en el mapa): el evento completo queda pendiente
        de codec, no se emite a medias con cartas inventadas.
        """
        if codes is None:
            return None
        out = []
        missing = False
        for code in codes:
            # Se traduce TODA la lista (sin cortar en el primer fallo)
            # para registrar en ``missing`` cada código sin mapa.
            card = self.translate(code)
            if card is None:
                missing = True
            else:
                out.append(card)
        return None if missing else out


def _codec_from_data(data):
    if not isinstance(data, dict):
        raise PppCardError("el mapa de cartas debe ser un objeto JSON")
    raw = data.get("int_to_card", data)
    if not isinstance(raw, dict):
        raise PppCardError("el mapa de cartas debe traer 'int_to_card' "
                           "como objeto {código: carta}")
    mapping = {}
    for key, value in raw.items():
        try:
            code = int(key)
        except (TypeError, ValueError):
            raise PppCardError(
                f"clave de mapa de cartas no numérica: {key!r}") from None
        if not validate_card(value):
            raise PppCardError(
                f"valor de mapa de cartas inválido para {code}: {value!r} "
                "(debe ser 2 caracteres, ej. 'As')")
        mapping[code] = value
    return PppCardCodec(mapping)


def load_card_map(path):
    """Carga un mapa int -> carta desde un archivo JSON.

    Acepta ``{"int_to_card": {"12": "As", ...}}`` o un dict plano
    ``{"12": "As", ...}``. El archivo es SOLO un mapa de prueba salvo
    que se documente lo contrario: el codec real de PPP solo se
    cierra en el emulador, correlacionando los int del tráfico con
    cartas conocidas.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise PppCardError(
            f"no se pudo leer el mapa de cartas {path!r}: {e}") from e
    except json.JSONDecodeError as e:
        raise PppCardError(
            f"mapa de cartas {path!r} no es JSON válido: {e}") from e
    return _codec_from_data(data)


def load_card_map_text(text):
    """Carga un mapa int -> carta desde texto JSON (para pruebas)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise PppCardError(
            f"mapa de cartas no es JSON válido: {e}") from e
    return _codec_from_data(data)


# Codec de cartas PPP CONFIRMADO en vivo (sesión 2026-12-02
# ~23:42-23:47 CST, mesa roomid 15084276, PLO5, blinds 0.07/0.14;
# Hugo sentado, fotos de sus cartas contra los ints del tráfico
# en el momento, captura /tmp/cc-live.pcap en la caja).
# Cada entero es palo*256+rango: palo 1=diamantes, 2=tréboles,
# 3=corazones, 4=picas; rango = valor (J=11, Q=12, K=13, A=14).
# 20/20 cartas en 4 manos: mano 2 Jc6h6d4c3c = {523,774,262,516,
# 515}; mano 3 KdQhTh5h3h = {269,780,778,773,771}; mano 4 AcAdKsQc5h
# = {526,270,1037,524,773}; mano 5 Ac9d6s5d3d = {526,265,1030,261,
# 259}. El As=14 se confirmó también en un ShowHandRSP (782=Ah).
# La mano 2 no desambiguaba los palos 1 y 3 (tenía 6h y 6d); la
# mano 3 lo resolvió (1=diamantes, 3=corazones). El board llega
# por el mismo codec en RoundStartBRC (mano 6: flop [258,267,262]
# = 2dJd6d; turn [775] = 7h; river [263] = 7d).
# Antes era CODIGO_CARTA_HIPOTESIS (no cableado); ahora es el mapa
# por defecto del traductor (CC_CARD_MAP) y de feed_server.py.
_PALO_A_LETRA = {1: "d", 2: "c", 3: "h", 4: "s"}
_RANGO_A_LETRA = {10: "T", 11: "J", 12: "Q", 13: "K", 14: "A"}


def descomponer_codigo_carta(code):
    """(palo, rango) de un entero de carta PPP, o None si no encaja
    (palo fuera de 1-4, rango fuera de 2-14, o código 0 = carta
    nula). Es solo la aritmética; qué carta es cada (palo, rango)
    lo da ``carta_ppp_desde_codigo``."""
    if not isinstance(code, int) or isinstance(code, bool):
        return None
    palo, rango = divmod(code, 256)
    if palo < 1 or palo > 4 or rango < 2 or rango > 14:
        return None
    return (palo, rango)


def carta_ppp_desde_codigo(code):
    """Código int PPP -> carta de 2 caracteres ('Kd'), o None si no
    encaja (ver ``descomponer_codigo_carta``)."""
    par = descomponer_codigo_carta(code)
    if par is None:
        return None
    palo, rango = par
    letra_rango = _RANGO_A_LETRA.get(rango, str(rango))
    return letra_rango + _PALO_A_LETRA[palo]


# Mapa int -> carta completo (52 códigos): el codec por defecto.
CC_CARD_MAP = {}
for _palo in (1, 2, 3, 4):
    for _rango in range(2, 15):
        CC_CARD_MAP[_palo * 256 + _rango] = (
            _RANGO_A_LETRA.get(_rango, str(_rango))
            + _PALO_A_LETRA[_palo])


# ---------------------------------------------------------------------
# Tablas PPP (portadas del alimentador del laboratorio)
# ---------------------------------------------------------------------

# GameMode (shell/ppp, valores numéricos verificados en el informe
# PPP-focus, §1.3) -> variante del contrato del cerebro. Solo las 5
# variantes del cerebro van en MAYÚSCULAS; los demás modos (zoom,
# mystery bounty, hilo, mixed...) NO los sigue el cerebro: se emiten
# con su nombre del laboratorio y el resolutor los rechaza con
# DESCRIPTOR_INVALIDO (mejor que disfrazarlos de otra variante).
# Un gameMode numérico no listado se emite como "game_mode_<n>".
GAME_MODE_VARIANT = {
    0: "HOLDEM", 12: "nlh_6plus", 13: "allin_fold", 14: "hunter",
    21: "mystery_bounty", 11: "zoom", 17: "mtt",
    10: "PLO5", 18: "PLO6", 500: "hilo_plo4", 501: "hilo_plo5",
    506: "hilo_plo6", 300: "mixed_plo4", 301: "mixed_plo5",
    200: "HOLDEM", 210: "PLO5", 211: "PLO6",
    508: "allin_fold",
}

# RoomType (shell/ppp) de torneo: mtt, sng, omaha_sng, omaha_mtt.
# El cerebro solo conoce dos formatos («cash» y «torneo»): el
# roomMode (lobby/ladder/club/hall/official) NO decide cash contra
# torneo, es solo el agrupamiento de la sala. El 27 es OMAHA_MTT_ROOM
# (vivo 2026-12-03, torneo MTT PLO5 PKO, mesa 15104247).
_TOURNAMENT_ROOM_TYPES = (2, 3, 10, 11, 27)

# RoundStage (shell/ppp) -> calle del contrato (None = sin board).
STAGE_STREET = {1: None, 2: "flop", 3: "turn", 4: "river", 5: None}
STAGE_NAME = {0: "ROUND_NONE", 1: "ROUND_PRE_FLOP", 2: "ROUND_FLOP",
              3: "ROUND_TURN", 4: "ROUND_RIVER", 5: "ROUND_COMPLETE"}
STREET_NEW = {"flop": 3, "turn": 1, "river": 1}

# Longitud ACUMULADA del board por calle (flop 3, turn 4, river 5):
# los mensajes traen a veces solo las cartas nuevas y a veces el
# board acumulado; el diff posicional (ver _diff_board) usa estas
# longitudes para reconocer la calle por su tamaño.
STREET_CUMULATIVE = {"flop": 3, "turn": 4, "river": 5}

# ActionType (shell/ppp, valores numéricos verificados, informe
# PPP-focus §1.3) -> acción del contrato. None = no es una acción de
# poker del feed (se registra como no traducido, con su motivo).
# 12/13 son acciones de sistema (fold/check forzados por el servidor);
# 16 es fast-fold; 5 (WAIT) y 6 (SITED) no son acciones de mesa.
ACTION_MAP = {
    0: (None, "ACTION_NONE: no es una acción"),
    1: ("fold", None), 2: ("check", None), 3: ("call", None),
    4: ("raise", None), 5: (None, "ACTION_WAIT: espera, no es acción"),
    6: (None, "ACTION_SITED: sentarse, no es acción de mesa"),
    7: ("bet", None), 8: ("post", None), 9: ("post", None),
    10: ("post", None), 11: ("post", None),
    12: ("fold", None), 13: ("check", None), 14: ("post", None),
    15: ("bet", None), 16: ("fold", None), 17: ("post", None),
}
ACTION_MAP_NAME = {
    "ACTION_NONE": (None, "ACTION_NONE: no es una acción"),
    "ACTION_FOLD": ("fold", None), "ACTION_CHECK": ("check", None),
    "ACTION_CALL": ("call", None), "ACTION_RAISE": ("raise", None),
    "ACTION_WAIT": (None, "ACTION_WAIT: espera, no es acción"),
    "ACTION_SITED": (None, "ACTION_SITED: sentarse, no es acción"),
    "ACTION_BET": ("bet", None), "ACTION_SB": ("post", None),
    "ACTION_BB": ("post", None), "ACTION_ANTE": ("post", None),
    "ACTION_FORCE_BB": ("post", None),
    "ACTION_SYSTEM_FOLD": ("fold", None),
    "ACTION_SYSTEM_CHECK": ("check", None),
    "ACTION_STRADDLE": ("post", None), "ACTION_POT": ("bet", None),
    "ACTION_FAST_FOLD": ("fold", None),
    "ACTION_BOMBPOT_BB": ("post", None),
}

# Claves de carta en los mensajes PPP (para marcar pendientes de codec).
CARD_INT_KEYS = ("card1", "card2", "card3", "card4", "card5", "card6",
                 "defaultCard")

# PacketIds con contenido de mesa (actualizan estado o emiten eventos
# del contrato): su contenido gana sobre la dirección — un registro
# de mesa con Json se procesa aunque venga como ClientToServer. Los
# de notificación/estadística y los sin mapeo siguen siendo eco
# cuando vienen como ClientToServer.
TABLE_STATE_PACKET_IDS = frozenset({
    "RoomInfo", "ClubRoomInfo", "TableStatus", "TableStatusBroadcast",
    "DealerInfoRSP", "HandCardRSP", "RoundStartBRC", "ActionBRC",
    "WinnerRSP", "BombPotStartBRC", "HandsInfo", "AnteBRC",
    "EnterRoomRSP"})

# PacketIds sin evento del contrato: motivo explícito de descarte.
# (Captura 120 s 2026-12-02: 0/293 sin Json; RoomInfo/TableStatus 0;
# HeartBeat Json {} vacío; ClubRoomRSP es la lista de salas del club.)
# Sin este mapa, todos caían en packetid_sin_mapeo y tapaban la lista
# que decide el arreglo del traductor. Los REQ de este grupo que
# lleguen como ClientToServer se descartan antes, como eco.
EXPLICIT_DISCARD = {
    # Club/lobby: listas y consultas de club, no estado de mesa.
    "ClubRoomREQ": "club/lobby, no es estado de mesa",
    "ClubRoomRSP": "club/lobby, no es estado de mesa",
    "ClubActivityInfoREQ": "club/lobby, no es estado de mesa",
    "ClubActivityInfoRSP": "club/lobby, no es estado de mesa",
    "ClubStormInfoREQ": "club/lobby, no es estado de mesa",
    "ClubStormInfoRSP": "club/lobby, no es estado de mesa",
    "CheckUserRoomREQ": "club/lobby, no es estado de mesa",
    "CheckUserRoomRSP": "club/lobby, no es estado de mesa",
    "ReportGPS": "club/lobby, no es estado de mesa",
    # CallGameBRC: invitación a OTRA mesa (roomid + seatNum +
    # gameMode de LA OTRA mesa): NO es un RoomInfo. Vivo
    # 2026-12-03, mesa doble 15101584: la invitación PLO4
    # (GAME_MODE_REGULAR) se encaminaba por el fallback a
    # _on_room_info y envenenaba room_info (variante desconocida,
    # snapshot retenido). Nunca se encamina a RoomInfo.
    "CallGameBRC": "invitación a otra mesa, sin evento del contrato",
    # Latido: Json {} vacío, sin estado de juego (captura d5).
    "HeartBeatREQ": "latido, sin estado de juego",
    "HeartBeatRSP": "latido, sin estado de juego",
    # Fichas devueltas al asiento: ya NO van en este mapa — las
    # atiende _on_chips_back (acredita las fichas en la cuenta
    # propia y sigue sin evento del contrato, con el mismo motivo
    # de descarte "chips_devueltas").
    # Muestras líneas 76-143 (captura 120 s): Json ya visto, decidido.
    # ZoomFoldBRC: Json {} y PacketData "" — fold rápido sin datos.
    "ZoomFoldBRC": "zoom fold sin datos (Json {} y PacketData vacíos)",
    # MultipleTableHoleCardRSP: Json {} con PacketData presente — las
    # cartas de multimesa viven en protobuf, sin tabla en el
    # decodificador (ppp_protobuf.py no tiene tabla para este id).
    "MultipleTableHoleCardRSP":
        "cartas multimesa en PacketData (Json {}), sin tabla protobuf",
    # SquidMarkInfoBRC: {"total_mark_num", "not_get_mark_num"} —
    # marcas del juego squid, no estado de mano.
    "SquidMarkInfoBRC": "marcas squid, sin evento del contrato",
    # ShowStraddleRSP: {"ok": true} — acuse de straddle.
    "ShowStraddleRSP": "acuse de straddle (ok), sin evento del contrato",
    # Run-it-multiple-times / EV chop: negociación entre jugadores
    # (RiskNotifyBRC from_uid/from_name/type, RunItMultiTimesAcceptRSP
    # is_accept/to_uid, RiskEndBRC is_user_quit) — no evento de mano.
    "RiskNotifyBRC": "negociación run-it-multiple-times, sin evento",
    "RunItMultiTimesAcceptRSP":
        "respuesta run-it-multiple-times, sin evento",
    "RiskEndBRC": "fin de negociación run-it-multiple-times, sin evento",
    # RebuyNotifyRSP: {"left_time": 60, "seatid": 1} — aviso de
    # recompra; para torneos importará, en cash se descarta.
    "RebuyNotifyRSP": "aviso de recompra, sin evento del contrato",
    # ShowMyCardBRC: carta(s) mostrada(s) de otro asiento (seatID +
    # card1/card2) — no es hero_cards y no es evento del contrato.
    # Vivo 2026-12-02/03: 2x (una con card1+card2, otra solo card2).
    "ShowMyCardBRC": "carta mostrada de otro asiento, sin evento "
                      "del contrato",
    # ReportGPS: {"code", "gps_lon", "gps_lat", "ip", "pc",
    # "source": "unity"} — reporte de GPS del dispositivo (del
    # emulador), NO es tráfico de club/lobby: motivo propio.
    "ReportGPS": "reporte GPS del dispositivo, sin estado de mesa",
    # RoundHintMultipleTableRSP, ShowHandRSP y WaitListInfoBRC ya
    # no van aquí: tienen handler (pista de mesa / showdown /
    # lista de espera) en el mapa de translate_record.
}


def _as_int(value):
    """Un valor a int, o None si no es numérico. El JSON de
    protobuf renderiza los int64 como strings ("20"), así que
    las strings numéricas también valen (con o sin decimales
    enteros, como "20.0")."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        texto = value.strip()
        if not texto:
            return None
        try:
            return int(texto)
        except ValueError:
            pass
        try:
            num = float(texto)
        except ValueError:
            return None
        if num.is_integer():
            return int(num)
    return None


def display_factor(sb_fichas, round_hint):
    """Factor de presentación de la mesa: cuánto vale UNA ficha
    del tráfico en la unidad que muestra la pantalla.

    ``sb_fichas`` es la ciega chica en fichas del tráfico — la
    misma que ``RoomInfo.blind`` cuando es la fuente (PLO5: 2;
    doble: 1); cuando el RoomInfo no llegó (vía por indicios),
    es la ciega chica resuelta de posteos/cur_blind, que en vivo
    coincide con ella — y ``round_hint`` es el último
    RoundHintMultipleTableRSP, cuya ``blind`` es la ciega chica
    en la escala de la pantalla multiplicada por 100 (PLO5: 7
    -> 0.07; doble: 3 -> 0.03). Factor = (blind/100)/sb:
    PLO5 -> 0.035, doble -> 0.03. None si falta alguna de las
    dos o no es positiva: sin factor no hay conversión, el
    mensaje del consejo cae a las fichas del tráfico.

    SOLO presentación: nada se multiplica en el sistema; el
    ``amount`` de ejecución sigue en fichas del tráfico."""
    if isinstance(sb_fichas, bool):
        return None
    if not isinstance(sb_fichas, (int, float)):
        return None
    if float(sb_fichas) <= 0:
        return None
    hint_blind = _as_int((round_hint or {}).get("blind"))
    if hint_blind is None or hint_blind <= 0:
        return None
    return (hint_blind / 100.0) / float(sb_fichas)


def _as_str(value):
    return value if isinstance(value, str) and value else None


def _code_int(value):
    """Un código de carta/board (o tid/num_seats/roomid) a int, o
    None si no es numérico. Misma semántica que _as_int (que la PR
    #14 dejó aceptando strings numéricas), como helper aparte para
    no tocar _as_int: tras la fusión se puede unificar."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        texto = value.strip()
        if not texto:
            return None
        try:
            return int(texto)
        except ValueError:
            pass
        try:
            num = float(texto)
        except ValueError:
            return None
        if num.is_integer():
            return int(num)
    return None


def _es_letra_pantalla(letra) -> bool:
    """¿Es una letra de pantalla del panel? Una sola mayúscula
    A–Z. Hasta el cierre DB del 2026-12-06 la adopción solo
    aceptaba («A», «B», «C») — la foto de cuando la unión tenía
    tres pantallas — y una pantalla cuya letra del panel era
    D/E/F NUNCA la adoptaba: si en la carrera de auto-asignación
    por primer avistamiento había adoptado otra letra (una de
    A/B/C), quedaba soldada a ese flujo toda la sesión y muda,
    porque el resolutor no reescribe un ``source_screen`` que ya
    es letra y la renovación por cambio de letra tampoco se
    disparaba (sesiones DB 786603 y 786701: la pantalla de la
    letra D recibió 1 consejo en 13 turnos con el consejo
    «disponible» según el vigilante). Las mesas de 5–9 asientos
    (PR #32) asignan letras más allá de C; la adopción manda
    sobre lo que el panel asignó, sea la letra que sea."""
    return isinstance(letra, str) and len(letra) == 1 \
        and "A" <= letra <= "Z"


def _asiento_contrato(seatid):
    """seatid PPP (0-based) -> asiento del contrato (1-based).

    PPP numera los asientos 0-based: verificado en vivo en
    DealerInfoRSP.start_info, ActionBRC, SitDownBRC, ShowHandRSP y
    BombPotStartBRC (sesión 2026-12-02, mesas 15084276 y 15100193;
    las mesas PLO observadas usan 0..5, las de Hold'em de 9
    asientos 0..8). El contrato del cerebro numera 1..9 y el
    receptor rechaza el asiento 0 con SNAPSHOT_INVALIDO
    («Asiento inválido en el snapshot: 0», sesión en vivo
    2026-12-02 ~23:41 CST: el snapshot por indicios se emitió con
    el asiento del héroe en 0 y el receptor lo tumbó). None ->
    None; fuera de 0..8 -> None (no se inventa un asiento). Las
    claves INTERNAS del traductor (roster, _shown_cards antes de
    decodificar) siguen en seatid; solo lo que se EMITE al contrato
    pasa por aquí (snapshot, hand_start, acciones, ganadores,
    cartas mostradas)."""
    seatid = _as_int(seatid)
    if seatid is None or seatid < 0 or seatid > 8:
        return None
    return seatid + 1


def _as_id(value):
    """Un id (gameid/hand_id) a string, o None. Acepta string no
    vacía o int positivo (que se pasa a string)."""
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and not isinstance(value, bool) \
            and value > 0:
        return str(value)
    return None


def _stage_to_street(stage):
    """RoundStage (int o nombre) -> 'flop'/'turn'/'river' o None."""
    if isinstance(stage, str):
        name = stage.upper()
        for num, sname in STAGE_NAME.items():
            if name == sname or name.endswith(sname):
                return STAGE_STREET.get(num)
        return None
    num = _as_int(stage)
    if num is None:
        return None
    return STAGE_STREET.get(num)


def _action_from_type(action_type):
    """ActionType (int o nombre 'ACTION_*') -> (acción, motivo_skip).

    Devuelve (None, motivo) si el tipo no es una acción del feed.
    """
    if isinstance(action_type, str):
        name = action_type.strip().upper()
        if name.startswith("ACTION_"):
            return ACTION_MAP_NAME.get(
                name, (None, "ActionType " + repr(name) +
                       " sin mapeo en la tabla"))
        return None, "actionType string desconocido: " + repr(action_type)
    num = _as_int(action_type)
    if num is None:
        return None, "actionType sin valor numérico: " + repr(action_type)
    if num in ACTION_MAP:
        return ACTION_MAP[num]
    return None, "ActionType %s sin mapeo en la tabla" % num


def _tiene_segundo_board(table_status):
    """True si el TableStatus muestra segundo board (multiBoards o
    una lista secondBoard no vacía)."""
    ts = table_status or {}
    if not isinstance(ts, dict):
        return False
    if ts.get("multiBoards"):
        return True
    second = ts.get("secondBoard")
    return isinstance(second, list) and len(second) > 0


def _variante_doble_board(base, room, table_status=None):
    """PLO5/PLO6 -> PLO5_DB/PLO6_DB si hay SEÑAL de doble board.

    DETECCIÓN, no suposición: la mesa es doble board si
    RoomInfo.additionalBoard=1 (o bombpotAdditionalBoard) o si el
    TableStatus ya muestra el segundo board (multiBoards /
    secondBoard). Sin señal, la mesa queda sencilla y se enruta al
    cerebro de un board. La segunda señal es el tráfico en juego:
    si llega un second_board en una mesa declarada sencilla, el
    traductor lo detecta ahí y re-emite el snapshot como _DB (ver
    _promover_doble_board): el receptor acepta el cambio de
    variante sencilla -> _DB en el snapshot. Sin EnterRoomRSP
    fresco tras un reinicio no hay additionalBoard: la detección
    por second_board es la que enruta la mesa doble a PLO6_DB."""
    if base in ("PLO5", "PLO6") and (
            _as_int((room or {}).get("additionalBoard"))
            or _as_int((room or {}).get("bombpotAdditionalBoard"))
            or _tiene_segundo_board(table_status)):
        return base + "_DB"
    return base


def _game_mode_variant(game_mode):
    """gameMode (int o nombre) -> variante del contrato del cerebro."""
    if isinstance(game_mode, str):
        name = game_mode.upper()
        for key in ("PLO_6", "PLO_5", "PLO_4", "OMAHA", "NLH", "HOLD"):
            if key in name:
                return {"PLO_6": "PLO6", "PLO_5": "PLO5",
                        "PLO_4": "plo4", "OMAHA": "omaha",
                        "NLH": "HOLDEM", "HOLD": "HOLDEM"}[key]
        if "ALLIN_FOLD" in name or "AOF" in name:
            return "allin_fold"
        # Torneo Mystery Bounty (vivo 2026-12-04, mesa 15164050,
        # roomid 15164050): «GAME_MODE_MYSTERY_BOUNTY» es un torneo
        # de Hold'em, pero el nombre no trae NLH ni HOLD. Sin marca
        # de Omaha no es Omaha (en PPP solo hay Hold'em y Omaha), así
        # que es Hold'em. Sin este mapeo, tras un reinicio el
        # snapshot por indicios falla con «variante no conocida»
        # cuando el RoundHint/MttInfoRSP con roomType aún no llegó
        # y el respaldo por room_type no dispara.
        if "MYSTERY_BOUNTY" in name and "OMAHA" not in name \
                and "PLO" not in name:
            return "HOLDEM"
        # Variantes de torneo/caza con N cartas sin «PLO_N» en el
        # nombre (vivo 2026-12-03, torneo MTT PLO5 PKO, mesa
        # 15104247): «GAME_MODE_SNOWBALL_HUNTER_5_CARDS» -> PLO5.
        # «HILO»/«MIXED» con N cartas NO son PLO: se devuelven tal
        # cual para que el resolutor las rechace (no son variantes
        # del cerebro), igual que los demás modos no seguidos.
        if "HILO" not in name and "MIXED" not in name:
            if "6_CARDS" in name:
                return "PLO6"
            if "5_CARDS" in name:
                return "PLO5"
        return game_mode
    num = _as_int(game_mode)
    if num is None:
        return "HOLDEM"
    return GAME_MODE_VARIANT.get(num, "game_mode_%s" % num)


def _format_for_room(room):
    """«cash» o «torneo» desde RoomInfo.roomType (int o string).

    Solo los roomType de torneo (mtt/sng/omaha_sng/omaha_mtt:
    numéricos 2/3/10/11/27, o el nombre «OMAHA_MTT_ROOM» /
    «MTT_ROOM» / «..._SNG...») son torneo; el resto (custom,
    club, ladder...) es cash. El roomMode no interviene: «club»
    es un agrupamiento de sala, no un formato. El nombre llega
    como string en el RoundHint (room_type) y en el sng_info del
    MttInfoRSP; el número, en RoomInfo.roomType y en el
    RoundHint (roomtype).
    """
    value = (room or {}).get("roomType")
    if isinstance(value, str):
        nombre = value.upper()
        if "MTT" in nombre or "SNG" in nombre:
            return "torneo"
        return "cash"
    rtype = _as_int(value)
    if rtype in _TOURNAMENT_ROOM_TYPES:
        return "torneo"
    return "cash"


def resolve_hand_kind(explicit, special_hands):
    """Resuelve hand_kind: (kind, origen).

    ``explicit`` es el hand_kind que trae hand_start (o None).
    ``special_hands`` es descriptor.special_hands (o {}).
    Origen: "explicit", "special_hands: bomba permanente" o "ausente".
    """
    if isinstance(explicit, str) and explicit:
        return explicit, "explicit"
    sh = special_hands or {}
    bomba = sh.get("bomba") if isinstance(sh, dict) else None
    if isinstance(bomba, dict) and bomba.get("every") in (
            1, "1", "todas", "all", "TODAS"):
        return "bomba", "special_hands: bomba permanente (every=1)"
    if isinstance(sh, dict) and len(sh) == 1:
        kind, rule = next(iter(sh.items()))
        if isinstance(rule, dict) and rule.get("every") in (
                1, "1", "todas", "all", "TODAS"):
            return kind, f"special_hands: {kind} permanente (every=1)"
    return None, "ausente (no se asume 'normal')"


def parse_traffic_json(data):
    """El JSON de tráfico del campo data de un CSPacket, o None.

    Para PPP, data ES el JSON entero de toLogString (verificado en
    CCServerController.sendMessage: salvo PacketId con «PokerBros»,
    data = el string JSON completo en UTF-8). Debe ser un objeto con
    «PacketId» (string); si no, no es tráfico PPP y se descarta.
    """
    try:
        obj = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("PacketId"),
                                                    str):
        return None
    return obj


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _motivo_descarte(reason):
    """Motivo corto de un descarte, desde el texto del registro.

    Los motivos son los que ya existen en el traductor (skips,
    errores de emisión, JSON inválido); aquí solo se normalizan
    a una clave contable para el estado instantáneo (cc-estado
    y /salud)."""
    r = reason or ""
    if "receptor rechazó" in r:
        return "receptor_rechazo"
    if "error al aplicar el evento" in r:
        return "error_aplicar"
    # Plegado de la captura 120 s (2026-12-02): van ANTES que los
    # motivos viejos con los que chocarían ("roster sin snapshot"
    # contiene "sin snapshot previo", que es "sin_snapshot").
    if "club/lobby" in r:
        return "club_lobby"
    if "latido, sin estado de juego" in r:
        return "latido"
    if "PENDING-SAMPLE" in r:
        return "pendiente_muestra"
    # Muestras líneas 76-143 (captura 120 s): motivos decididos.
    if "pista de mesa" in r:
        return "pista_mesa"
    if "lista de espera" in r:
        return "lista_espera"
    if "zoom fold sin datos" in r:
        return "zoom_fold_vacio"
    if "cartas multimesa" in r:
        return "multimesa_protobuf"
    if "marcas squid" in r:
        return "squid_marca"
    if "acuse de straddle" in r:
        return "straddle_ok"
    if "run-it-multiple-times" in r:
        return "run_it_multi"
    if "aviso de recompra" in r:
        return "rebuy_aviso"
    if "reporte GPS" in r:
        return "gps_reporte"
    if "fichas devueltas" in r:
        return "chips_devueltas"
    if "roster sin snapshot" in r:
        return "roster_sin_snapshot"
    if "roster sin evento" in r:
        return "roster_sin_evento"
    if r.startswith("ActionType") or "actionType" in r:
        return "actiontype_sin_mapeo"
    if "no es JSON de tráfico" in r:
        return "json_invalido"
    if "sin data (bytes)" in r:
        return "sin_data"
    if "no es un dict" in r:
        return "paquete_invalido"
    if "registro no es un objeto JSON" in r:
        return "registro_invalido"
    if "ClientToServer" in r:
        return "eco_cliente_servidor"
    if "sin Json parseado" in r:
        return "sin_json"
    if "sin mapeo en la tabla" in r:
        return "packetid_sin_mapeo"
    if "sin mano activa" in r:
        return "sin_mano_activa"
    if "sin hand_id" in r:
        return "sin_hand_id"
    if "sin button" in r:
        return "sin_button"
    if "sin snapshot previo" in r:
        return "sin_snapshot"
    if "sin hand_end previo" in r:
        return "mano_solapada"
    if "sin seatid" in r:
        return "sin_seatid"
    if "sin chips" in r:
        return "sin_chips"
    if "inconsistente" in r:
        return "board_inconsistente"
    if "duplicado" in r:
        return "duplicado"
    if "canViewHand=false" in r:
        return "cartas_no_visibles"
    if "sin cartas" in r:
        return "sin_cartas"
    if "sin ganadores" in r:
        return "sin_ganadores"
    if "notificación de turno" in r:
        return "notificacion_turno"
    if "estadísticas de sala" in r or "recarga de fichas" in r \
            or "estado de ciegas" in r or "solo trae botes" in r:
        return "no_evento_mano"
    if "es historial" in r:
        return "historial"
    if "retenida sin hero_cards" in r:
        return "accion_heroe_retenida"
    return "otro"


def _to_camel(key):
    """Una clave snake_case ('action_type') -> camelCase ('actionType').

    El Json de toLogString trae los nombres de campo del proto
    (snake_case); el traductor se escribió con los nombres Java
    (camelCase) del informe PPP-focus §2. Sin normalizar, las
    claves de varias palabras no se leen: la captura de 120 s
    (2026-12-02) lo probó — un ActionBRC vivo con 'action_type'
    se descartaba con 'actionType sin valor numérico', y un
    RoomInfo/TableStatus vivos no construirían snapshot (seatNum,
    gameMode, handChips, isSeeCard... todos snake_case en vivo).
    Las claves sin '_' quedan tal cual; si ya existe la forma
    camelCase, esa manda (no se pisa).
    """
    if "_" not in key:
        return key
    partes = key.split("_")
    return partes[0] + "".join(p.capitalize() for p in partes[1:])


def _normalize_keys(obj):
    """Normaliza las claves de un Json (recursivo): dicts y listas
    de dicts. Los valores no se tocan (los códigos de carta y los
    montos siguen siendo ints)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            nuevo = _to_camel(k) if isinstance(k, str) else k
            if nuevo not in out:
                out[nuevo] = _normalize_keys(v)
        return out
    if isinstance(obj, list):
        return [_normalize_keys(x) for x in obj]
    return obj


class _Record:
    """Un registro de tráfico PPP, con la forma que el traductor
    espera (la misma que PppRecord del laboratorio, sin el log)."""

    def __init__(self, raw: dict, line_no: int):
        self.raw = raw
        pid = raw.get("PacketId")
        self.packet_id = pid if isinstance(pid, str) else ""
        # packet_id_short: PacketId sin el prefijo «pb.» si lo trae.
        self.packet_id_short = (
            self.packet_id[3:]
            if self.packet_id.startswith("pb.") else self.packet_id)
        direction = raw.get("PacketDirection")
        self.direction = direction if isinstance(direction, str) else None
        js = raw.get("Json")
        # El Json vivo viene en snake_case (nombres del proto); se
        # normaliza a camelCase (nombres Java del informe §2), que
        # es lo que leen los handlers y el fallback. Sin esto, un
        # ActionBRC vivo ('action_type') no se lee (captura 120 s,
        # 2026-12-02). Las claves de una palabra no cambian.
        self.json = _normalize_keys(js) if isinstance(js, dict) else None
        self.has_json = isinstance(self.json, dict)
        self.line_no = line_no


# ---------------------------------------------------------------------
# Traductor PPP -> 6 eventos del contrato (por CSPacket)
# ---------------------------------------------------------------------

class CcTranslator:
    """Traduce registros de tráfico PPP (JSON de toLogString, llegados
    como CSPacket) a los 6 eventos del cerebro y los aplica con el
    callback inyectado.

    Uso (el cableado vive en feed_server.py)::

        translator = CcTranslator(
            device_id="jugador1-43827d55533492b0",
            apply=_cc_apply_event, card_codec=codec)
        translator.feed_packet(parse_cspacket(datos_del_puente))

    ``device_id`` es la CLAVE DE DISPOSITIVO (``usuario`` o
    ``usuario-AndroidID``): un traductor por pantalla CC, no por
    usuario — dos emuladores del mismo usuario tienen cada uno el
    suyo. Sin serial, la clave es solo el usuario.

    ``apply(device_id, event)`` devuelve el payload de aplicar el
    evento por el camino interno del feed (resolutor + unión +
    consejo), con ``letra``/``table``/``table_key``/``mesa_creada``/
    ``avisos`` cuando el resolutor intervino; el traductor adopta la
    letra y la mesa de ahí. Un evento rechazado hace rollback de su
    seq y se registra, sin detener el flujo (en el CC no hay un
    operador que resincronice a mano).
    """

    def __init__(self, *, device_id, apply, card_codec=None,
                 session=None, estado_path=None, historial_path=None):
        if not callable(apply):
            raise ValueError("CcTranslator requiere apply(device_id, "
                             "event)")
        self.device_id = str(device_id)
        # Historial de bugs (docs/historial_bugs.md): sin ruta no
        # se registra nada.
        self._historial_path = (Path(historial_path)
                                if historial_path else None)
        # Una sesión de feed por pantalla CC; el seq empieza en 1 y
        # sube de 1 en 1 sin saltos, como exige el contrato.
        self.session_id = session or f"cc:{self.device_id}"
        self._apply = apply
        # Persistencia de mesas (app_local/estado_mesas.py): si se
        # pasa estado_path (feed_server.py: data/estado_mesas.json),
        # el estado de la mesa se guarda en disco y se restaura al
        # arrancar, para que un reinicio no borre las mesas
        # aprendidas. Sin estado_path no hay persistencia (las
        # pruebas y el alimentador del laboratorio no la usan).
        self._estado_path = Path(estado_path) \
            if estado_path is not None else None
        self._estado_sucio = False
        self._estado_ultima_escritura = 0.0
        # Estado restaurado de disco, PENDIENTE de corroboración
        # en vivo (ver _aplicar_restaurado): no se usa hasta que
        # el gameid de una mano confirme el roomid guardado.
        self._restaurado = None
        self._roomid_restaurado = None
        self._estado_restaurado_info = None
        # Codec por defecto: el mapa PPP confirmado en vivo
        # (CC_CARD_MAP, 52 códigos). Un codec explícito (p. ej. el
        # de pruebas o el de CC_CARD_MAP en feed_server.py) manda;
        # un PppCardCodec() vacío explícito sigue significando «sin
        # mapa» (las cartas quedan pendientes, sin inventarlas).
        self.codec = card_codec or PppCardCodec(CC_CARD_MAP)
        # La pantalla firma con su clave de dispositivo hasta que
        # el primer snapshot le da letra; desde ahí firma con la
        # letra.
        self.source_screen = self.device_id
        self.table = None
        self.letra = None
        self.table_key = None
        self.mesa_creada = False
        self.avisos = []
        self.seq = 0
        # Visitas a mesas: cada cambio de mesa abre una sesión de
        # feed nueva por visita (ver _reset_mesa), para que el
        # snapshot nuevo salga con seq=1 y la unión lo acepte como
        # flujo nuevo. La sesión inicial es «cc:<device>» (sin
        # sufijo); la 1ª visita es «cc:<device>:1», la 2ª «:2», etc.
        self._sesiones_mesa = 0
        # --- estado de mesa/mano (fuente PPP, no del contrato) ---
        self.hero_uid = None
        # Último Uuid distinto de 0 visto (para re-resolver el héroe
        # si el primer Uuid era 0 o no era el uid de ningún asiento).
        self._last_uuid = None
        # Claves de diagnóstico ya impresas en el journal (una vez
        # por clave: el journal debe decir cuál es la causa sin
        # ensuciarse por paquete; el detalle completo queda en
        # self.untranslated / self.warnings, visibles en stats()).
        self._logged_once = set()
        self.hero_seat = None
        self.hero_cards_sent = False
        self.room_info = None
        # roomid de la última mesa a la que se entró (EnterRoomRSP):
        # la mesa sentada. Un RoomInfo/RoundHint de otra mesa no
        # la pisa (vivo 2026-12-03: la invitación CallGameBRC a
        # otra mesa envenenaba room_info y retenía el snapshot).
        self._roomid_entrada = None
        # Cambio de mesa DIFERIDO (2026-12-04, mesas 17/18): si el
        # jugador entra a otra mesa con una mano en curso, el
        # cambio no se puede ejecutar todavía (se seguiría la mano
        # vieja); el roomid nuevo queda aquí pendiente y se
        # ejecuta al cerrarse la mano (ver
        # _ejecutar_cambio_mesa_pendiente). Sin este pendiente el
        # reseteo diferido nunca se ejecutaba y el traductor
        # seguía con la variante de la mesa vieja para la nueva.
        self._cambio_mesa_pendiente = None
        self.table_status = None
        self.dealer_info = None
        self.snapshot_sent = False
        self.snapshot_descriptor = {}
        self.snapshot_seats = []
        # Mesa del snapshot emitido (roomid confirmado y nº de
        # asientos): la resincronización por mano solo reemite
        # para ESTA mesa; si el roomid cambia, no se resincroniza.
        self.snapshot_roomid = None
        self.snapshot_num_seats = None
        # --- roster y pistas de mesa (muestras líneas 76-143) ---
        # Roster acumulado: seatid -> {"uid","name","chips"} (de
        # SitDownBRC y del current_profit de WinnerRSP) y su índice
        # inverso uid -> seatid. Sobrevive sin snapshot: es lo que
        # permite el snapshot por indicios desde la segunda mano.
        self._roster = {}
        self._roster_by_uid = {}
        # Asientos que SE LEVANTARON de la mesa (contrato 1..9):
        # StandUpBRC / OtherLeaveRoomBRC los sacan del roster, pero
        # el roster se vuelve a sembrar con TODOS los asientos en
        # cada WinnerRSP (current_profit) — así que el roster solo
        # NO basta para saber quién se fue. Este conjunto es el
        # dato: lo consume la resincronización entre manos
        # (_resync_snapshot), que ya no repone en 0 al asiento que
        # se fue, para que la mano siguiente se arme sin él. No se
        # persiste en disco: tras un reinicio, el roster guardado
        # (sin el que se fue, si el guardado llegó después de que
        # se levantara) hace el mismo papel. El héroe NUNCA entra
        # aquí: si el héroe se levanta, la mano siguiente lo sigue
        # trayendo en 0 (se reevalúa en la siguiente, como un
        # asiento sentado sin fichas) en vez de romper el snapshot
        # sin héroe.
        self._asientos_levantados = set()
        # Pista de mesa: último RoundHintMultipleTableRSP (roomid,
        # variante en string, ciega, nº de asientos) y roomids
        # candidatos de cada fuente (gameid / RoundHint / WaitList).
        # El roomid solo se confirma si dos fuentes coinciden.
        self._round_hint = None
        self._roomid_gameid = None
        self._roomid_hint = None
        self._roomid_waitlist = None
        # Más fuentes de corroboración del roomid (vivo 2026-12-02/03):
        # FinishRoundHintRSP (solo roomid), BombPotStartBRC.roomid y
        # el historial (HandsListV2RSP/HandsInfoRSP: gameids).
        self._roomid_finish_hint = None
        self._roomid_bomba = None
        self._roomid_historial = None
        # Ciega chica vista en RoundStartBRC PRE_FLOP (cur_blind):
        # ES el monto de la ciega chica en fichas de la mesa
        # (verificado en vivo: jugador1 cur_blind=2 = post SB 2;
        # jugador2 cur_blind=3 = post SB 3; sesión 2026-12-02).
        self._sb_hint = None
        # Posteos de ciega vistos en ActionBRC (ACTION_SB/ACTION_BB
        # chips): el monto de cada ciega en fichas de la mesa, la
        # fuente de verdad para el descriptor del snapshot. Se
        # anotan aunque no haya mano activa (el posteo de la mano
        # 1 es lo que permite el snapshot de la mano 2).
        self._sb_post = None
        self._bb_post = None
        # --- estado de torneo (MTT) ---
        # Nivel vigente del torneo (BlindStatusBRC: ciega chica
        # vigente, siguiente nivel, tiempo restante, nº de nivel):
        # es la señal del cambio de nivel — las ciegas SUBEN y el
        # cerebro debe seguirlas (vivo 2026-12-03, mesa 15104247:
        # nivel 12 con 100000/200000 -> nivel 13 con 120000/240000).
        # No se persiste: BlindStatusBRC llega al entrar y en cada
        # cambio de nivel, así que el estado se reconstruye solo.
        self._nivel_torneo = None
        # Campo del torneo (MttMyRankInfoBRC: vivos, pagados,
        # posición del héroe): alimenta el bloque «tournament» del
        # snapshot (la capa ICM necesita el campo real, no solo la
        # mesa). Tampoco se persiste: llega varias veces por mano.
        self._campo_torneo = None
        # Descriptor del torneo (MttInfoRSP sng_info: game_mode,
        # room_type, blind, seat_num): respaldo para variante y
        # formato cuando el RoundHint aún no llegó.
        self._mtt_info = None
        # Cambio de nivel pendiente de reemitir: BlindStatusBRC
        # avisó de un nivel nuevo (ciegas más altas) y el snapshot
        # debe reemitirse con ellas; lo consume _resync_snapshot
        # (solo entre manos). Sin esto, la mesa se quedaba con las
        # ciegas del nivel viejo aunque el torneo ya hubiera subido.
        self._nivel_cambiado = False
        # Último pozo visto (RoundOverBRC pool[]) y cartas mostradas
        # en showdown por asiento (ShowHandRSP, pendientes de codec).
        self._last_pool = None
        self._shown_cards = {}
        self.hand_active = False
        self.hand_id = None
        self.hand_id_candidates = {}
        # Guarda de época en origen (caza de la desincronización
        # de jugador3, 2026-12-08): mayor nº de mano (3er segmento
        # del gameid) ya ABIERTO en esta sala por este traductor.
        # Un hand_start por debajo de él es una mano pasada que un
        # candidato rancio intenta reabrir (en vivo el receptor lo
        # rechazó MANO_RETROCEDIDA con la 712-9, ~300 manos vieja,
        # tras un cambio de mesa de torneo): aquí no se emite.
        # Se reinicia al cambiar de sala (_reset_mesa).
        self._seq_max_mano_sala = None
        self.pending_hand_kind = None
        self.pending_hero_cards = None      # lista de int (sin traducir)
        # Foto de la mano para el snapshot de promoción a doble
        # board (ver _mano_para_snapshot): el botón, los asientos
        # foldeados y las cartas del héroe ya emitidas. Se fijan al
        # abrirse la mano y se limpian al cerrarse.
        self._button = None
        self._folded = set()
        self._hero_cards = None             # lista de texto, ya emitidas
        self.pending_hero_actions = []      # (seat, action, amount, added)
        self.pending_bomb = None            # {handcard, actions, bombpotTimes}
        # Mano atorada (vivo 2026-12-03, mesa 4): el receptor no
        # cerró la mano anterior (hand_end rechazado o sin
        # WinnerRSP) y rechaza cada hand_start nuevo con
        # MANO_ACTIVA. Mientras esté en True, el resync reemite el
        # snapshot aunque los stacks no hayan cambiado: el snapshot
        # sin mano resetea la sesión del receptor y destraba la mesa.
        self._mano_atorada = False
        # Acciones que llegan ANTES de que se abra la mano (la
        # primera mano tras un reinicio: el DealerInfoRSP llega
        # antes que el RoundHint, el snapshot se retiene y los
        # posteos de ciegas se perderían → orden de turnos
        # desfasado toda la mano). Se retienen y se reemiten al
        # abrirse la mano; _prehand_gameid dice de qué mano son.
        self.pending_prehand_actions = []   # (seat, action, amount, added)
        self._prehand_gameid = None
        self.seen_board = []                # ints acumulados (board 1)
        self.seen_second_board = []         # ints acumulados (board 2)
        # Board parcial (flop partido): cartas nuevas de una calle
        # que llegaron en un mensaje incompleto y aún no se han
        # emitido; se completan con el siguiente mensaje de esa
        # calle (ver _on_round_start). Se vacía al emitir la calle
        # y al cerrar la mano.
        self._board_parcial = {}            # street -> {"board": [], "second": []}
        # Doble board confirmado EN JUEGO: un second_board
        # aceptado por el receptor (o un descriptor _DB restaurado
        # de disco) marca la mesa como _DB y los snapshots
        # siguientes deben declararla así (el receptor no acepta
        # cambiar la variante después, salvo la promoción
        # sencilla -> _DB del snapshot re-emitido). Con roomid:
        # si la pantalla cambia de mesa, la marca no vale para la
        # nueva.
        self._doble_board_visto = False
        self._doble_board_roomid = None
        self.streets_emitted = set()
        self.street_totals = {}             # seat -> total en la calle
        self.stacks = {}                    # seat -> stack seguido
        self.call_need = {}                 # seat -> callNeedChips
        self._record_no = 0
        # --- contabilidad ---
        self.sent = 0
        self.sent_by_type = {}
        self.untranslated = []
        self.pending = []
        self.warnings = []
        # --- contadores de estado instantáneo (cc-estado y /salud) ---
        # paquetes: CSPackets recibidos; registros: registros PPP
        # procesados; descartados: por motivo (ver _motivo_descarte);
        # cartas_pendientes_codec: hero_cards/board retenidos por
        # falta del mapa de cartas (una vez por qué+mano).
        self.counts = {"paquetes": 0, "registros": 0, "descartados": 0,
                       "descartados_por_motivo": {},
                       "cartas_pendientes_codec": 0}
        self.last_applied_at = None
        self.last_rejected_at = None
        self._codec_pending_seen = set()
        # Persistencia: si hay estado guardado para esta pantalla,
        # se carga PENDIENTE (no se aplica todavía: lo vivo manda,
        # ver _aplicar_restaurado). Un archivo corrupto/viejo se
        # ignora en cargar_estado_dispositivo y se sigue como
        # siempre; un fallo aquí nunca tumba el traductor.
        if self._estado_path is not None:
            try:
                guardado = cargar_estado_dispositivo(
                    self._estado_path, self.device_id)
            except Exception as exc:  # el disco nunca tumba el CC
                print("CC ingest: no se pudo leer el estado de mesa "
                      "de %s: %s — se sigue sin restaurar"
                      % (self.device_id, exc), flush=True)
                guardado = None
            if guardado is not None:
                self._restaurado = guardado
                self._roomid_restaurado = guardado["roomid"]
                self._estado_restaurado_info = resumen_estado(guardado)
                self._log_once(
                    "estado_restaurado",
                    "CC ingest: estado de mesa restaurado de disco "
                    "para %s: roomid %s (%s), guardado %s — "
                    "pendiente de corroboración en vivo (el gameid "
                    "de la próxima mano debe coincidir)"
                    % (self.device_id, guardado["roomid"],
                       guardado["variante"],
                       guardado["guardado_en"]))

    # ---------------------------------------------------------- seq
    def next_seq(self):
        """El siguiente seq de esta sesión (desde 1, sin saltos)."""
        self.seq += 1
        return self.seq

    def rollback_seq(self):
        """El receptor no avanzó seq (evento rechazado): se puede
        corregir y reenviar el mismo seq con el siguiente evento."""
        if self.seq > 0:
            self.seq -= 1

    # ---------------------------------------------------------- entrada
    def feed_packet(self, packet):
        """Un CSPacket ya decodificado (parse_cspacket): extrae el
        JSON de tráfico de su campo data y lo traduce. Devuelve el
        nº de eventos aplicados. Un paquete sin JSON válido se
        registra y se descarta, sin romper nada."""
        self.counts["paquetes"] += 1
        if not isinstance(packet, dict):
            self._log_once(
                "cspacket_no_dict",
                "CC ingest: CSPacket de %s sin JSON de tráfico "
                "(no es un dict)" % self.device_id)
            self._register_untranslated({
                "packet_id": None,
                "reason": "CSPacket no es un dict"})
            return 0
        data = packet.get("data")
        if not isinstance(data, (bytes, bytearray)):
            self._log_once(
                "cspacket_sin_data",
                "CC ingest: CSPacket de %s sin data (bytes) (tipo %s)"
                % (self.device_id, packet.get("type")))
            self._register_untranslated({
                "packet_id": packet.get("type"),
                "reason": "CSPacket sin data (bytes)"})
            return 0
        raw = parse_traffic_json(bytes(data))
        if raw is None:
            self._log_once(
                "cspacket_sin_json_%s" % packet.get("type"),
                "CC ingest: CSPacket de %s con data que no es JSON "
                "de tráfico PPP (tipo %s)" % (self.device_id,
                                              packet.get("type")))
            self._register_untranslated({
                "packet_id": packet.get("type"),
                "reason": "data del CSPacket no es JSON de tráfico "
                          "PPP (sin PacketId)"})
            return 0
        return self.feed_record(raw)

    def feed_record(self, raw):
        """Traduce UN registro de tráfico (dict JSON de toLogString).
        Devuelve el nº de eventos aplicados."""
        self._record_no += 1
        if not isinstance(raw, dict):
            self._register_untranslated({
                "packet_id": None, "line_no": self._record_no,
                "reason": "registro no es un objeto JSON"})
            return 0
        self.counts["registros"] += 1
        # Uuid es gameData.uuid: vale 0 hasta que el juego procesa
        # su UserLoginREQ, y el registro de ese mismo UserLoginREQ
        # se manda ANTES de extraer el uid. Un Uuid 0 nunca es un
        # héroe válido: se ignora como «aún no resuelto» (igual que
        # ausente) para no envenenar el snapshot (ningún asiento
        # tiene uid 0; con el 0 fijado, el snapshot quedaba retenido
        # para siempre con el tráfico fluyendo).
        uid = raw.get("Uuid", raw.get("uuid"))
        if isinstance(uid, int) and not isinstance(uid, bool) \
                and uid != 0:
            self._last_uuid = uid
            if self.hero_uid is None or self.hero_uid == 0:
                self.hero_uid = uid
        record = _Record(raw, self._record_no)
        before = self.sent
        try:
            self.translate_record(record)
        except IngestError as exc:
            self._register_untranslated({
                "packet_id": record.packet_id_short,
                "line_no": record.line_no,
                "reason": str(exc)})
        # Persistencia: un estado restaurado sin corroboración
        # envejece y se descarta; los cambios de esta pasada se
        # guardan (como mucho cada ESTADO_ESCRITURA_MIN_S).
        self._descartar_restaurado_vencido()
        self._guardar_estado()
        return self.sent - before

    def _sin_mapeo_por_packetid(self):
        """PacketIds sin mapeo, con su conteo, en los últimos 50
        descartes (self.untranslated está capada a 50): la lista
        que decide el arreglo del traductor — si RoomInfo/
        TableStatus/DealerInfoRSP llegan con otro nombre, aparecen
        aquí. Solo nombres de PacketId y conteos, nunca valores de
        carta ni datos de juego."""
        conteo = {}
        for entry in self.untranslated:
            if _motivo_descarte(entry.get("reason") or "") \
                    != "packetid_sin_mapeo":
                continue
            pid = entry.get("packet_id")
            if not isinstance(pid, str) or not pid:
                continue
            conteo[pid] = conteo.get(pid, 0) + 1
        return dict(sorted(conteo.items(),
                           key=lambda kv: (-kv[1], kv[0])))

    def stats(self):
        """Resumen de la traducción (como el del alimentador).

        Además de lo de antes, trae los contadores de estado
        instantáneo: paquetes/registros recibidos, descartados
        por motivo, cartas pendientes por falta del mapa de
        cartas y las marcas de tiempo de última aplicación y
        último rechazo."""
        return {"sent": self.sent,
                "sent_by_type": dict(self.sent_by_type),
                "untranslated": list(self.untranslated),
                "pending": list(self.pending),
                "warnings": list(self.warnings),
                "codec_missing": sorted(self.codec.missing),
                "hero_uid": self.hero_uid,
                "last_uuid": self._last_uuid,
                "hand_id": self.hand_id,
                "snapshot_sent": self.snapshot_sent,
                # Primer avistamiento (cerebro v2.13): lo que el
                # cerebro respondió al snapshot.
                "letra": self.letra,
                "table": self.table,
                "table_key": self.table_key,
                "mesa_creada": self.mesa_creada,
                "avisos": list(self.avisos),
                # Persistencia de mesas (data/estado_mesas.json):
                # si el estado se restauró de disco al arrancar
                # y si se aplicó (o sigue pendiente de que el
                # tráfico en vivo corrobore la mesa).
                "estado_disco": {
                    "archivo": str(self._estado_path)
                    if self._estado_path is not None else None,
                    "restaurado": self._estado_restaurado_info
                    is not None,
                    "aplicado": bool(
                        (self._estado_restaurado_info or {}).get(
                            "aplicado")),
                    "roomid": (self._estado_restaurado_info or {}).get(
                        "roomid"),
                    "variante": (self._estado_restaurado_info or {}).get(
                        "variante"),
                    "guardado_en": (
                        self._estado_restaurado_info or {}).get(
                            "guardado_en"),
                    "pendiente": self._restaurado is not None,
                    "sucio": self._estado_sucio},
                "paquetes": self.counts["paquetes"],
                "registros": self.counts["registros"],
                "eventos_aplicados": self.sent,
                "descartados": self.counts["descartados"],
                "descartados_por_motivo": dict(
                    self.counts["descartados_por_motivo"]),
                "sin_mapeo_por_packetid":
                    self._sin_mapeo_por_packetid(),
                "cartas_pendientes_codec":
                    self.counts["cartas_pendientes_codec"],
                "cartas_pendientes_ahora": {
                    "hero_cards":
                        self.pending_hero_cards is not None,
                    "acciones_heroe_retenidas":
                        len(self.pending_hero_actions),
                    "showdown": bool(self._shown_cards)},
                # Pistas de mesa (muestras líneas 76-143): lo que se
                # sabe de la mesa sin RoomInfo/TableStatus — para
                # decidir en vivo si el snapshot por indicios está
                # listo (roomid confirmado + variante + asiento del
                # héroe en el roster).
                "pistas": {
                    "roomid_confirmado": self._roomid_confirmado(),
                    "roomid_gameid": self._roomid_gameid,
                    "roomid_pista": self._roomid_hint,
                    "roomid_finish": self._roomid_finish_hint,
                    "roomid_bomba": self._roomid_bomba,
                    "roomid_historial": self._roomid_historial,
                    "variante_pista": (
                        _game_mode_variant(
                            self._round_hint.get("gameMode"))
                        if self._round_hint is not None
                        and self._round_hint.get("gameMode") is not None
                        else None),
                    "roster_asientos": len(self._roster),
                    "asiento_heroe": (
                        self._roster_by_uid.get(self.hero_uid)
                        if self.hero_uid else None),
                    "ultimo_pozo": self._last_pool},
                "last_applied_at": self.last_applied_at,
                "last_rejected_at": self.last_rejected_at,
                "codec_configurado": self.codec.configured,
                "codec_faltantes": len(self.codec.missing)}

    def adopt(self, payload):
        """Adopta lo que el cerebro respondió al evento: su letra en
        esta mesa, el nº de mesa del programa, la huella y si la mesa
        se acaba de crear. Desde que hay letra, se firma con ella."""
        if not isinstance(payload, dict):
            return
        letra = payload.get("letra")
        letra_anterior = self.letra
        if _es_letra_pantalla(letra):
            self.letra = letra
            self.source_screen = letra
        if payload.get("table") is not None:
            try:
                self.table = int(payload["table"])
            except (TypeError, ValueError):
                pass
        if payload.get("table_key") is not None:
            self.table_key = payload["table_key"]
        if payload.get("mesa_creada") is True:
            self.mesa_creada = True
        avisos = payload.get("avisos")
        if isinstance(avisos, list):
            self.avisos = list(avisos)
        # Cambio de letra EN LA MISMA MESA (ronda 3, 2026-12-05):
        # la letra se libera al desconectarse el dispositivo y se
        # reasigna por primer avistamiento al volver; si el orden
        # de avistamiento cambia, ESTA pantalla recibe OTRA letra
        # (en vivo: las pantallas que se quedaban mudas una sesión
        # entera). La identidad del flujo en la unión es
        # (sesión, letra): con la letra nueva, los eventos caen en
        # un flujo virgen (last_seq=0) que solo se abre con un
        # snapshot con seq=1 — y el snapshot de esta mesa ya se
        # emitió (una sola vez por visita) con el seq ya avanzado,
        # así que TODO lo demás se rechazaba con SESION_DISTINTA y
        # la pantalla quedaba muda hasta reiniciar el proceso. Es
        # la misma forma del cambio de mesa (ver _reset_mesa): la
        # visita nueva es una sesión nueva. Se renueva la sesión
        # aquí, al adoptarla, y el snapshot se reemite de inmediato
        # para que ningún evento posterior salga sin snapshot
        # previo en su sesión. La primera adopción (sin letra
        # anterior) no renueva nada: la sesión aún no tiene flujo.
        if letra_anterior is not None \
                and _es_letra_pantalla(letra) \
                and letra != letra_anterior \
                and self.snapshot_sent:
            self._renovar_sesion_por_letra(letra_anterior, letra)

    def _renovar_sesion_por_letra(self, anterior, nueva):
        """Renueva la sesión de feed al cambiar la letra en la
        misma mesa: seq a 0, sesión nueva por visita
        (cc:<device>:<n>) y snapshot por reemitir.

        NO se toca el estado de mesa ni el de la mano en curso
        (a diferencia de _reset_mesa): la mesa es la misma y la
        mano sigue; lo único que cambió es la identidad del flujo
        de esta pantalla en la unión. El snapshot se reemite de
        inmediato (con force, como en los eventos de mano) para
        que el flujo nuevo (sesión nueva, letra nueva) se abra
        con su seq=1 ANTES de que salga cualquier otro evento de
        esta pantalla — hero_cards y acciones no comprueban el
        snapshot por su cuenta y saldrían huérfanos. Si la
        reemisión queda retenida (faltan datos), snapshot_sent
        queda en False y los caminos de siempre la reintentan en
        el siguiente RoomInfo/TableStatus/DealerInfoRSP.
        """
        self.seq = 0
        self._sesiones_mesa += 1
        self.session_id = "cc:%s:%d" % (self.device_id,
                                        self._sesiones_mesa)
        self.snapshot_sent = False
        self._estado_sucio = True
        self._log_once(
            "cambio_letra_%s_%s" % (anterior, nueva),
            "CC ingest: la letra de %s cambió en la misma mesa "
            "(%s -> %s): sesión de feed renovada (%s) y snapshot "
            "por reemitir con seq=1; sin renovarla, la unión "
            "rechazaba todo con SESION_DISTINTA y la pantalla "
            "quedaba muda"
            % (self.device_id, anterior, nueva, self.session_id))
        self._ensure_snapshot(force=True)

    # ---------------------------------------------------------- emisión
    def _emit(self, build, *args, **kwargs):
        """Construye el evento (con su seq) y lo aplica con el
        callback. Devuelve True si se aplicó (o era un duplicado
        idempotente del mismo seq). Un rechazo hace rollback del seq
        y se registra, sin detener el flujo."""
        try:
            ev = build(table=self.table, session=self.session_id,
                       seq=self.next_seq(),
                       source_screen=self.source_screen, *args, **kwargs)
        except IngestError:
            self.rollback_seq()
            raise
        # Factor de pantalla en el evento (2026-12-03, mesa 6): el
        # descriptor del snapshot nace sin display_factor cuando el
        # primer RoundHint llega DESPUÉS del snapshot, y el factor
        # nunca llegaba a la mesa — el consejo salía en fichas del
        # tráfico («CALL 2» en vez de «CALL 0.07»). Se anota en
        # CADA evento en cuanto se puede calcular (ciega chica de
        # los posteos/RoomInfo + RoundHint), para que el feed lo
        # declare aunque el snapshot ya se haya emitido. Nunca
        # rompe la aplicación: si no se puede calcular, no se anota.
        if "display_factor" not in ev:
            try:
                factor = display_factor(
                    self._ciegas(self.room_info)[0], self._round_hint)
            except Exception:
                factor = None
            if factor:
                ev["display_factor"] = factor
        try:
            payload = self._apply(self.device_id, ev)
        except Exception as exc:  # el cableado nunca debe tumbar el CC
            self.rollback_seq()
            self._register_untranslated({
                "packet_id": ev.get("type"),
                "line_no": self._record_no,
                "reason": "error al aplicar el evento: "
                          f"{type(exc).__name__}: {exc}"})
            return False
        if isinstance(payload, dict) and payload.get("ok"):
            self.adopt(payload)
            self.sent += 1
            self.sent_by_type[ev["type"]] = \
                self.sent_by_type.get(ev["type"], 0) + 1
            self.last_applied_at = _iso_now()
            # Persistencia: el estado de la mesa cambió. Solo se
            # marca sucio aquí: el guardado forzado lo hace el
            # llamador DESPUÉS de fijar el estado (snapshot/
            # hand_start/hand_end), porque dentro de _emit los
            # campos aún no están puestos; el resto se guarda como
            # mucho cada ESTADO_ESCRITURA_MIN_S, al final de
            # feed_record.
            self._estado_sucio = True
            return True
        # Rechazo del receptor: el seq no se consumió.
        self.rollback_seq()
        err = (payload or {}).get("error") or {}
        if ev.get("type") == "hand_start" \
                and err.get("code") == "MANO_ACTIVA":
            # El receptor tiene una mano atorada (la anterior nunca
            # cerró): el próximo resync reemite el snapshot aunque
            # los stacks no hayan cambiado — el snapshot sin mano
            # resetea la sesión del receptor y destraba la mesa.
            self._mano_atorada = True
        if ev.get("type") == "snapshot" \
                and err.get("code") == "SNAPSHOT_INVALIDO":
            # El receptor conoce la variante real de la mesa (la
            # declaró el RoomInfo cuando la creó) y el snapshot por
            # indicios declaró otra: el mensaje la trae («la mesa
            # es PLO6_DB»). Sin RoomInfo tras un reinicio, el
            # traductor no puede saber que la mesa es doble board
            # por el RoundHint (su gameMode no distingue): aprende
            # la variante del rechazo y el próximo snapshot la
            # declara así (vivo 2026-12-03 19:01:37 UTC: el
            # snapshot por indicios declaró PLO6 para la mesa
            # 15131721, que ya era PLO6_DB en el feed). Solo se
            # aprende _DB: la sencilla no necesita marca (sin
            # señal, la mesa queda sencilla).
            m = re.search(r"la mesa es (PLO5_DB|PLO6_DB)",
                          str(err.get("message") or ""))
            if m is not None:
                roomid_ev = _code_int(ev.get("table_key"))
                if roomid_ev is None:
                    roomid_ev = self._roomid_confirmado()
                if roomid_ev is not None:
                    self._doble_board_visto = True
                    self._doble_board_roomid = roomid_ev
                    self._estado_sucio = True
                    self._log_once(
                        "variante_aprendida_%s" % m.group(1),
                        "CC ingest: variante aprendida del rechazo "
                        "de %s: la mesa %s es %s (el próximo "
                        "snapshot la declarará así)"
                        % (self.device_id, roomid_ev, m.group(1)))
        self._register_untranslated({
            "packet_id": ev.get("type"),
            "line_no": self._record_no,
            "reason": "receptor rechazó seq=%s (%s): %s"
                      % (ev.get("seq"), err.get("code"),
                         err.get("message"))})
        self._log_once(
            "receptor_rechaza_%s_%s" % (ev.get("type"),
                                        err.get("code")),
            "CC ingest: receptor rechazó %s seq=%s de %s (%s): %s"
            % (ev.get("type"), ev.get("seq"), self.device_id,
               err.get("code"), err.get("message")))
        return False

    def _log_once(self, key, msg):
        """Imprime msg en el journal una sola vez por clave: el
        diagnóstico debe decir cuál es la causa sin ensuciar el
        journal por paquete (el detalle completo de cada rechazo
        queda en self.untranslated, visible en stats())."""
        if key in self._logged_once:
            return
        self._logged_once.add(key)
        print(msg, flush=True)

    def _register_untranslated(self, entry):
        """Un descarte: a la lista (capada a los últimos 50) y al
        contador por motivo. La lista no crece sin límite: el
        diagnóstico en vivo lee los contadores, no el historial.
        Cada motivo imprime además una sola línea en el journal
        (una vez por motivo y dispositivo), para que el journal
        diga cuál es la causa sin ensuciarse por paquete."""
        self.untranslated.append(entry)
        if len(self.untranslated) > 50:
            del self.untranslated[:-50]
        self.counts["descartados"] += 1
        motivo = _motivo_descarte(entry.get("reason") or "")
        bucket = self.counts["descartados_por_motivo"]
        bucket[motivo] = bucket.get(motivo, 0) + 1
        self.last_rejected_at = _iso_now()
        self._log_once(
            "descarte_%s" % motivo,
            "CC ingest: descarte %s de %s: %s (%s)"
            % (motivo, self.device_id, entry.get("packet_id"),
               entry.get("reason") or ""))

    def _note_codec_pending(self, what):
        """Una hero_cards/board retenida por falta del mapa de
        cartas. Se cuenta una vez por (qué, mano): los reintentos
        de la misma calle/mano no inflan el contador."""
        key = (what, self.hand_id)
        if key in self._codec_pending_seen:
            return
        self._codec_pending_seen.add(key)
        self.counts["cartas_pendientes_codec"] += 1

    def _skip(self, record, reason):
        self._register_untranslated({
            "packet_id": record.packet_id_short,
            "direction": record.direction,
            "line_no": record.line_no,
            "reason": reason})

    def _warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    def _incidente(self, tipo, detalle):
        """Un snapshot retenido va al historial de bugs
        (docs/historial_bugs.md): la mano no arranca. El registro
        es secundario y NUNCA puede romper la ingesta."""
        if self._historial_path is None:
            return
        try:
            roomid = self.table_key \
                if isinstance(self.table_key, int) else None
            gameid = self.hand_id \
                if isinstance(self.hand_id, str) else None
            _roomid_juego, mano = parsear_gameid(gameid) \
                if gameid else (None, None)
            if roomid is None:
                roomid = _roomid_juego
            registrar_incidente(
                self._historial_path, tipo=tipo, detalle=detalle,
                usuario=self.device_id, roomid=roomid, gameid=gameid,
                mano=mano)
        except Exception:
            pass

    def _log_packetdata_shape(self, record):
        """Registra la forma del PacketData de un registro sin Json
        (una línea por PacketId): el PacketData es base64 opaco y
        no se decodifica aquí; solo se deja visible su forma para
        decidir si hace falta el esquema PPP."""
        raw = record.raw.get("PacketData")
        if isinstance(raw, str):
            if raw.isprintable():
                forma = "PacketData string len=%d inicio='%s'" % (
                    len(raw), raw[:80])
            else:
                forma = "PacketData string len=%d (no imprimible)" \
                    % len(raw)
        elif isinstance(raw, bytes):
            forma = "PacketData bytes len=%d inicio=%s" % (
                len(raw), raw[:16].hex())
        else:
            forma = "sin PacketData"
        self._log_once(
            "packetdata_forma_%s" % (record.packet_id_short or "vacio"),
            "CC ingest: registro %s de %s sin Json: %s"
            % (record.packet_id_short, self.device_id, forma))

    # ---------------------------------------------------------- despacho
    def translate_record(self, record):
        """Traduce UN registro (o lo registra como no traducido)."""
        if not isinstance(record, _Record):
            raise IngestError("se esperaba un _Record")
        short = record.packet_id_short
        # El contenido de mesa gana sobre la dirección: un registro
        # de mesa con Json se procesa aunque venga como
        # ClientToServer; el eco y las notificaciones siguen
        # descartándose.
        if record.direction == "ClientToServer" and not (
                short in TABLE_STATE_PACKET_IDS and record.has_json):
            self._skip(record, "dirección ClientToServer (eco de lo "
                       "enviado, no es estado de mesa)")
            return
        if not record.has_json or not isinstance(record.json, dict):
            self._log_packetdata_shape(record)
            self._skip(record, "sin Json parseado (solo PacketData base64)")
            return
        js = record.json
        # Descarte explícito con motivo (captura 120 s 2026-12-02):
        # estos PacketIds no tienen evento del contrato y no van a
        # packetid_sin_mapeo. Va ANTES del fallback: un ClubRoomRSP
        # (info[] con "ante" de sala) se encaminaba mal a _on_ante.
        motivo = EXPLICIT_DISCARD.get(short)
        if motivo is not None:
            self._skip(record, "%s: %s" % (short, motivo))
            return
        handler = {
            "RoomInfo": self._on_room_info,
            "ClubRoomInfo": self._on_room_info,
            "EnterRoomRSP": self._on_enter_room,
            "TableStatus": self._on_table_status,
            "TableStatusBroadcast": self._on_table_status,
            "DealerInfoRSP": self._on_dealer_info,
            "HandCardRSP": self._on_hand_card,
            "RoundStartBRC": self._on_round_start,
            "ActionBRC": self._on_action_brc,
            "ActionNotifyBRC": self._on_action_notify,
            "WinnerRSP": self._on_winner,
            "ChipsBackBRC": self._on_chips_back,
            "BombPotStartBRC": self._on_bomb_pot_start,
            "HandsInfo": self._on_hands_info,
            "HandsInfoRSP": self._on_hands_info_rsp,
            "RoundOverBRC": self._on_round_over,
            "RoundVpipBRC": self._on_stats,
            "GameDataRSP": self._on_stats,
            "AnteBRC": self._on_ante,
            "AddonBRC": self._on_addon,
            "BlindStatusBRC": self._on_blind_status,
            "MttMyRankInfoBRC": self._on_mtt_rank,
            "MttInfoRSP": self._on_mtt_info,
            "SitDownBRC": self._on_roster,
            "StandUpBRC": self._on_roster,
            "OtherLeaveRoomBRC": self._on_roster,
            "RoundHintMultipleTableRSP": self._on_round_hint,
            "FinishRoundHintRSP": self._on_finish_round_hint,
            "HandsListV2RSP": self._on_hands_list,
            "WaitListInfoBRC": self._on_wait_list,
            "ShowHandRSP": self._on_show_hand,
        }.get(short)
        if handler is None:
            routed = self._fallback_route(record, js)
            if routed is None:
                self._skip(record, "PacketId " + repr(short) + " sin mapeo "
                           "en la tabla §4.1 del informe PPP-focus (sala "
                           "que no es PPP o paquete no de mesa)")
                return
            handler, js = routed
        handler(record, js)

    def _fallback_route(self, record, js):
        """Encamina por contenido un PacketId sin mapeo directo.

        Si el Json trae los campos de un mensaje de mesa conocido,
        se encamina a su handler aunque el PacketId sea otro (alias
        de versión, p. ej. ``RoomInfoV2`` o ``TableStatusRSP``, o un
        ``RSP`` sin mapear). Solo se encamina cuando la forma es
        inequívoca; si no, None (el registro se descarta con
        ``packetid_sin_mapeo`` como antes). Devuelve
        (handler, js_normalizado) o None.

        Reglas (cada una exige los campos que definen al mensaje
        en el informe PPP-focus §2/§4.1):

        * ``info`` lista de manos (``id`` + ``kRound``) ->
          ``_on_hands_info_rsp``; ``info`` lista con ``ante`` ->
          ``_on_ante``.
        * ``roomid`` + ``seatNum`` + ``gameMode`` -> RoomInfo.
        * lista ``seat`` de asientos (o bajo ``info``) ->
          TableStatus.
        * ``bigBlind`` + (``dealer`` o ``smallBlind``) ->
          DealerInfo.
        * claves ``card1``..``card6`` del héroe, sin ``seatid`` ni
          ``uid`` (una carta mostrada de otro asiento, como
          ``ShowMyCardBRC``, no es ``hero_cards``) -> HandCard.
        * ``stage`` + ``board`` (o ``card``, cartas nuevas de la
          calle, como ``CRoundRD``) -> RoundStart (con ``card`` ->
          ``board`` y ``secondBoardCard`` -> ``secondBoard``).
        * ``seatid`` + (``actionType`` o ``type``, como
          ``ActionRD``) + ``chips``, sin ``player`` (un
          ``SeatStatus`` no es una acción) -> Action.
        * lista ``winner`` (o ``winners``) -> Winner.
        * ``bombpotTimes`` + ``handCard`` -> BombPotStart.
        * ``id`` + ``kRound`` -> HandsInfo.
        """
        # HandsInfoRSP bajo otro nombre: info[] de manos.
        info = js.get("info")
        if isinstance(info, list) and info:
            if any(isinstance(i, dict)
                   and isinstance(i.get("id"), str)
                   and isinstance(i.get("kRound"), list) for i in info):
                return self._on_hands_info_rsp, js
            # Ante: la entrada trae "ante" Y "seatid" (es lo que lee
            # _on_ante). Sin seatid, un info[] con "ante" de sala
            # (ClubRoomRSP: la ante de la sala) se encaminaba mal
            # a _on_ante (captura 120 s 2026-12-02).
            if any(isinstance(i, dict) and "ante" in i
                   and i.get("seatid") is not None for i in info):
                return self._on_ante, js
        # RoomInfo bajo otro nombre (RoomInfoV2, RoomInfoRSP, ...).
        if _as_int(js.get("roomid")) is not None \
                and _as_int(js.get("seatNum")) is not None \
                and js.get("gameMode") is not None:
            return self._on_room_info, js
        # TableStatus bajo otro nombre: lista «seat» de asientos
        # (o bajo «info», como TableStatusBroadcast).
        mesa = js
        if not isinstance(mesa.get("seat"), list) \
                and isinstance(mesa.get("info"), dict) \
                and isinstance(mesa["info"].get("seat"), list):
            mesa = mesa["info"]
        asientos = mesa.get("seat")
        if isinstance(asientos, list) and asientos and any(
                isinstance(s, dict) and s.get("seatid") is not None
                for s in asientos):
            return self._on_table_status, mesa
        # DealerInfo bajo otro nombre (DealerInfo sin RSP, ...).
        if _as_int(js.get("bigBlind")) is not None \
                and (js.get("dealer") is not None
                     or js.get("smallBlind") is not None):
            return self._on_dealer_info, js
        # HandCard bajo otro nombre: card1..card6 del héroe.
        if any(isinstance(js.get(k), int) and js.get(k) != 0
               for k in CARD_INT_KEYS) \
                and js.get("seatid") is None and js.get("uid") is None:
            return self._on_hand_card, js
        # RoundStart / CRoundRD bajo otro nombre: stage + board (o
        # card, cartas nuevas de la calle).
        if js.get("stage") is not None and (
                isinstance(js.get("board"), list)
                or isinstance(js.get("card"), list)):
            normal = dict(js)
            if "board" not in normal and isinstance(js.get("card"),
                                                     list):
                normal["board"] = js["card"]
            if "secondBoard" not in normal and isinstance(
                    js.get("secondBoardCard"), list):
                normal["secondBoard"] = js["secondBoardCard"]
            return self._on_round_start, normal
        # Action / ActionRD bajo otro nombre: seatid + tipo + chips.
        if _as_int(js.get("seatid")) is not None \
                and (js.get("actionType") is not None
                     or js.get("type") is not None) \
                and "chips" in js \
                and not isinstance(js.get("player"), dict):
            normal = dict(js)
            if "actionType" not in normal:
                normal["actionType"] = normal.get("type")
            return self._on_action_brc, normal
        # Winner bajo otro nombre: lista winner/winners.
        if (isinstance(js.get("winner"), list) and js["winner"]) \
                or (isinstance(js.get("winners"), list)
                    and js["winners"]):
            normal = dict(js)
            if "winner" not in normal and isinstance(
                    js.get("winners"), list):
                normal["winner"] = js["winners"]
            return self._on_winner, normal
        # BombPotStart bajo otro nombre.
        if js.get("bombpotTimes") is not None \
                and isinstance(js.get("handCard"), dict):
            return self._on_bomb_pot_start, js
        # HandsInfo bajo otro nombre: una mano con id + kRound.
        if isinstance(js.get("id"), str) and isinstance(
                js.get("kRound"), list):
            return self._on_hands_info, js
        return None

    # ---------------------------------------------------------- snapshot
    def _ciegas(self, room):
        """(sb, bb) del descriptor, en fichas de la mesa, o (None,
        None) si no se saben todavía.

        Fuentes, en orden (verificado en vivo 2026-12-02/03):
        1. Los posteos ACTION_SB/ACTION_BB (chips): el monto de
           cada ciega en fichas (jugador1: 2/4; jugador2: 3/6).
        2. RoomInfo.blind: la CIEGA CHICA en fichas (la grande es
           el doble). Verificado en 8 entradas 2026-12-03 (mesa
           15101584 -> 1 con cur_blind=1; 15081102 -> 2 con
           posteos SB 2/BB 4; 15081634 -> 3 con SB 3/BB 6): la
           lectura vieja (blind = ciega grande) era errónea.
        3. La ciega chica de PRE_FLOP (cur_blind) o de bomba
           (BombPotStartBRC.start_brc.cur_blind): respaldo por
           mano cuando no hay posteos (en las mesas bomba no hay
           posteos SB/BB ni ROUND_PRE_FLOP).
        NO son fuentes: DealerInfoRSP smallBlind/bigBlind son los
        ÍNDICES de asiento de las ciegas (sbIdx/bbIdx: rotan con el
        dealer, 3->4->5->0..., sesión en vivo 2026-12-02), y
        RoundHint.blind es la ciega chica en céntimos de dólar
        (7 para la mesa 15084276, cuya SB en fichas es 2), no en
        fichas de la mesa. Usar cualquiera de los dos como monto
        crea la mesa con la ciega mal."""
        sb = self._sb_post
        if sb is None:
            sb = self._sb_hint
        bb = self._bb_post
        if bb is None and sb is not None:
            bb = 2 * sb
        if sb is None and bb is not None and bb % 2 == 0:
            sb = bb // 2
        if sb is None:
            # RoomInfo.blind es la ciega CHICA en fichas.
            sb = _as_int((room or {}).get("blind"))
            if sb is not None:
                bb = 2 * sb
        if sb is None or bb is None or sb <= 0 or sb >= bb:
            return None, None
        return sb, bb

    def _ciegas_nivel(self):
        """(sb, bb) del nivel vigente del torneo, o (None, None).

        Fuentes, en orden: la ciega chica de BlindStatusBRC
        (cur_blind, la de ESTE nivel — next_blind es la del
        siguiente y NO vale), la ciega chica de PRE_FLOP de la
        mano en curso (_sb_hint, que RoundStartBRC actualiza
        antes que los posteos), y la de la mesa (_ciegas:
        posteos de la mano en curso, que ya son del nivel
        nuevo desde la primera mano del nivel). La BB es el
        doble de la SB. Solo vale si es estrictamente mayor que
        la del descriptor (un nivel sube las ciegas, nunca las
        baja): si no es mayor, se devuelve (None, None) para no
        reemitir con ciegas viejas o equivocadas.
        """
        sb = _as_int((self._nivel_torneo or {}).get("cur_blind"))
        if sb is None:
            sb = self._sb_hint
        if sb is None:
            sb, _ = self._ciegas(self.room_info or {})
        if sb is None or sb <= 0:
            return None, None
        viejo = _as_int((self.snapshot_descriptor or {}).get("sb"))
        if viejo is not None and sb <= viejo:
            return None, None
        return sb, 2 * sb

    def _bloque_torneo(self, descriptor, num_seats=None):
        """Bloque «tournament» del snapshot (torneo), o None si no
        es torneo.

        Fuentes: el campo real de MttMyRankInfoBRC (vivos/pagados)
        cuando llegó, si no el tamaño de la mesa como respaldo; el
        nivel de BlindStatusBRC cuando se conoce; las ciegas del
        descriptor. ``prizes_buyins: [1.0]`` es el respaldo
        documentado (ganador-se-lleva-todo): los premios NO vienen
        en el tráfico (MttInfoRSP trae reward_mode MTT_TOP_HEAVY
        sin montos) y NO se inventan. La capa ICM (feed_icm) usa
        este bloque; sin él usa su propio respaldo (campo = mesa),
        así que el bloque solo afina (burbuja, ICM) sin ser
        necesario para que el consejo fluya.
        """
        if not isinstance(descriptor, dict) \
                or descriptor.get("format") != "torneo":
            return None
        num_seats = _as_int(num_seats) \
            or _as_int(descriptor.get("num_seats")) \
            or len(self._roster) or 6
        campo = self._campo_torneo or {}
        vivos = _as_int(campo.get("alive")) or num_seats
        pagados = _as_int(campo.get("paid")) or 1
        if vivos < 2:
            vivos = num_seats
        if pagados < 1:
            pagados = 1
        sb = _as_int(descriptor.get("sb"))
        bb = _as_int(descriptor.get("bb"))
        bloque = {"players_remaining": vivos, "places_paid": pagados,
                  "prizes_buyins": [1.0]}
        nivel = _as_int((self._nivel_torneo or {}).get("level"))
        if nivel is not None:
            bloque["level"] = nivel
        if sb is not None:
            bloque["small_blind"] = sb
        if bb is not None:
            bloque["big_blind"] = bb
        return bloque

    def _roomid_actual(self):
        """roomid de la mesa en curso (snapshot, entrada o RoomInfo)."""
        if self.snapshot_roomid is not None:
            return self.snapshot_roomid
        if self._roomid_entrada is not None:
            return self._roomid_entrada
        return _code_int((self.room_info or {}).get("roomid"))

    def _marcar_doble_board(self):
        """Marca esta mesa como doble board confirmado en juego."""
        self._doble_board_visto = True
        self._doble_board_roomid = self._roomid_actual()
        self._estado_sucio = True

    def _doble_board_confirmado(self):
        """True si ESTA mesa (mismo roomid) ya confirmó en juego
        que es doble board (un second_board aceptado, un
        descriptor _DB restaurado de disco, o la variante
        aprendida de un rechazo del receptor). Tras un reinicio
        aún no hay snapshot/entrada/RoomInfo, así que el roomid
        en curso es el confirmado por gameid + indicios.
        """
        actual = self._roomid_actual()
        if actual is None:
            actual = self._roomid_confirmado()
        return self._doble_board_visto \
            and self._doble_board_roomid is not None \
            and self._doble_board_roomid == actual

    def _variante_snapshot(self, base, room):
        """Variante del snapshot: doble board por RoomInfo /
        TableStatus, o por doble board confirmado en juego (el
        segundo board llegó en una mano anterior y el receptor ya
        aceptó la promoción; los snapshots siguientes deben
        declarar _DB). Sin señal, la mesa queda sencilla (ver
        _variante_doble_board)."""
        variant = _variante_doble_board(
            base, room, table_status=self.table_status)
        if self._doble_board_confirmado() \
                and variant in ("PLO5", "PLO6"):
            variant = variant + "_DB"
        return variant

    def _build_descriptor(self):
        """Descriptor del snapshot desde RoomInfo (+ DealerInfoRSP).

        PLANO: variant/boards/format/sb/bb/special_hands en el nivel
        superior del evento, como lo lee el cerebro. Las ciegas
        salen de ``_ciegas`` (posteos/cur_blind/RoomInfo.blind):
        DealerInfoRSP smallBlind/bigBlind son índices de asiento,
        no montos (ver ``_ciegas``)."""
        desc = {}
        room = self.room_info or {}
        if room.get("gameMode") is not None:
            desc["variant"] = self._variante_snapshot(
                _game_mode_variant(room.get("gameMode")), room)
        # El nº de boards lo manda LA VARIANTE (2 en *_DB, 1 en el
        # resto): un descriptor con boards=2 y variante sencilla
        # (o al revés) es un descriptor que declara otra mesa y el
        # receptor lo rechaza. La doble condición ya se resolvió
        # en la variante (additionalBoard, TableStatus o doble
        # board confirmado en juego).
        boards = 2 if str(desc.get("variant") or "").endswith("_DB") else 1
        desc["boards"] = boards
        desc["format"] = _format_for_room(room)
        sb, bb = self._ciegas(room)
        if sb is not None:
            desc["sb"] = sb
        if bb is not None:
            desc["bb"] = bb
        # Factor de presentación (números en pantalla): la
        # cantidad del consejo se muestra en la unidad de la
        # pantalla (ver display_factor). Sin RoundHint no hay
        # factor y el descriptor no lo lleva: el mensaje cae a
        # las fichas del tráfico.
        factor = display_factor(sb, self._round_hint)
        if factor is not None:
            desc["display_factor"] = factor
        special = self._build_special_hands()
        if special:
            desc["special_hands"] = special
        # Estado declarado restaurado (2026-12-04, mesa 17 PLO6_DB):
        # si el RoomInfo/RoundHint aún no llegó tras el reinicio, el
        # descriptor nuevo nacería sin formato, factor ni bomba y el
        # feed declararía la mesa incompleta (mensaje en tráfico,
        # guarda de bomba sin disparar). El restaurado (misma mesa,
        # mismo roomid) los aporta hasta que lo vivo los reemplace.
        return self._completar_con_restaurado(desc)

    def _completar_con_restaurado(self, desc):
        """Rellena un descriptor nuevo con lo restaurado de disco.

        Solo completa lo que FALTA (nunca pisa lo que lo vivo ya
        declaró): variante, formato, factor de pantalla y manos
        especiales (bomba). Las ciegas NO se restauran (cambian de
        nivel en torneo; las dan los posteos/RoomInfo en vivo).
        El restaurado solo vale para ESTA mesa: el descriptor se
        limpia al cambiar de roomid y el restaurado solo se aplica
        si el roomid en vivo coincide con el guardado.
        """
        restaurado = self.snapshot_descriptor or {}
        if not isinstance(restaurado, dict) or not restaurado:
            return desc
        for clave in ("variant", "format", "display_factor",
                      "special_hands"):
            if desc.get(clave) is None \
                    and restaurado.get(clave) is not None:
                desc[clave] = restaurado[clave]
        return desc

    def _build_special_hands(self):
        """special_hands desde RoomInfo.bombpotType (verificado, §4.3).

        bombpotType 0=NONE -> nada; 1=HANDS -> every=cycleBombpotHands
        (1 o "todas" si es 1); 2=SECONDS -> every=cycleBombpotSeconds.
        multiplier SOLO si minBombTimes == maxBombTimes (un valor fijo):
        si es un rango, no se inventa.

        Respaldo tras reinicio (2026-12-04, mesa 17 PLO6_DB, mano
        124): si el RoomInfo aún no llegó (bombpotType None), la
        marca de bomba restaurada en el descriptor sobrevive — el
        snapshot nuevo la vuelve a declarar aunque el RoomInfo no
        haya llegado. Sin esto, el primer snapshot tras el reinicio
        pierde la bomba, hand_kind deja de ser «bomba», la guarda
        preflop no dispara y el ante se ve como apuesta a igualar
        (CALL 40 preflop). La marca restaurada solo vale para ESTA
        mesa (el descriptor se limpia al cambiar de roomid y el
        restaurado solo se aplica si el roomid en vivo coincide).
        """
        room = self.room_info or {}
        btype = _as_int(room.get("bombpotType"))
        if btype in (None, 0):
            restaurado = (self.snapshot_descriptor or {}).get(
                "special_hands")
            if isinstance(restaurado, dict) and restaurado:
                return dict(restaurado)
            return {}
        if btype == 1:
            every = _as_int(room.get("cycleBombpotHands"))
        elif btype == 2:
            every = _as_int(room.get("cycleBombpotSeconds"))
        else:
            every = _as_int(room.get("cycleBombpotHands"))
        if every is None:
            return {}
        if every == 1:
            every = "todas"
        bomba = {"every": every}
        lo = _as_int(room.get("minBombTimes"))
        hi = _as_int(room.get("maxBombTimes"))
        if lo is not None and hi is not None and lo == hi:
            bomba["multiplier"] = lo
        return {"bomba": bomba}

    def _build_seats(self):
        """Asientos del snapshot desde TableStatus.seat.

        kind 'yo' = player.uid == hero_uid (el héroe se resuelve por
        uid, no hay campo kind:'yo' en PPP). stack = handChips (si no,
        destopChips). Los asientos vacíos (isEmpty) no se incluyen:
        no están sentados. Un asiento OCUPADO con stack 0 sí se
        incluye (Hugo, vivo 2026-12-03: está sentado sin fichas, no
        juega esa mano y se reevalúa en la siguiente). Los valores
        de SeatStatus.status se conservan solo en el estado interno,
        sin inventar estados.
        """
        ts = self.table_status or {}
        seats = []
        for s in ts.get("seat") or []:
            if not isinstance(s, dict):
                continue
            if s.get("isEmpty"):
                continue
            seatid = _as_int(s.get("seatid"))
            if seatid is None:
                continue
            seat = _asiento_contrato(seatid)
            if seat is None:
                continue
            player = s.get("player") or {}
            uid = player.get("uid")
            stack = s.get("handChips")
            if stack is None:
                stack = s.get("destopChips")
            if stack is None:
                stack = 0
            seats.append({"seat": seat,
                          "kind": "yo" if self.hero_uid is not None
                          and uid == self.hero_uid else "rival",
                          "name": player.get("name") or "seat%s" % seat,
                          "stack": stack})
        return seats

    def _hero_seated(self):
        """¿El hero_uid actual es el uid de algún asiento sentado?"""
        if self.hero_uid is None or self.hero_uid == 0:
            return False
        ts = self.table_status or {}
        for s in ts.get("seat") or []:
            if not isinstance(s, dict):
                continue
            if (s.get("player") or {}).get("uid") == self.hero_uid:
                return True
        return False

    def _hero_envejecido(self):
        """¿El hero_uid fijado quedó envejecido? True si el Uuid
        vivo de ESTA visita (el último visto en el tráfico de
        este dispositivo, ``_last_uuid``) es el uid de exactamente
        un asiento sentado DISTINTO del hero_uid. Es la forma de
        la ronda 4/5: el uid heredado de una visita anterior (o
        de un estado restaurado) sí está sentado — pero es el
        asiento de un rival — y sin esta puerta el snapshot lo
        marcaba «yo» con las cartas del héroe real. La identidad
        manda del tráfico actual de la pantalla, no de la
        herencia; ``_resolve_hero`` (vía 1) hace el reemplazo."""
        if not self._last_uuid or not self.hero_uid:
            return False
        if self._last_uuid == self.hero_uid:
            return False
        ts = self.table_status or {}
        coinc = 0
        for s in ts.get("seat") or []:
            if not isinstance(s, dict) or s.get("isEmpty"):
                continue
            if (s.get("player") or {}).get("uid") == self._last_uuid:
                coinc += 1
        return coinc == 1

    def _resolve_hero(self):
        """Re-resuelve hero_uid a partir de los asientos del
        TableStatus actual. Solo antes del primer snapshot (nada
        aguas abajo depende aún de hero_uid). Dos vías, en orden:
        1. El último Uuid distinto de 0 visto, si es el uid de
           exactamente un asiento sentado (cura el primer Uuid
           que no era el uid del héroe).
        2. El único asiento con isSeeCard true (solo el propio
           jugador ve sus cartas). Esta vía solo se usa cuando
           aún no hay ningún héroe candidato: en showdown las
           cartas de otro jugador también pueden verse, así que
           no debe reemplazar un hero_uid ya fijado.
        Devuelve True si fijó hero_uid."""
        ts = self.table_status or {}
        uids = []
        for s in ts.get("seat") or []:
            if not isinstance(s, dict) or s.get("isEmpty"):
                continue
            uid = (s.get("player") or {}).get("uid")
            if isinstance(uid, int) and not isinstance(uid, bool) \
                    and uid != 0:
                uids.append((uid, bool(s.get("isSeeCard"))))
        if not uids:
            return False
        if self._last_uuid:
            coinc = [uid for uid, _ in uids
                     if uid == self._last_uuid]
            if len(coinc) == 1:
                self.hero_uid = coinc[0]
                self._warn("hero_uid re-resuelto por Uuid (%s): el "
                           "primer Uuid no coincidía con ningún "
                           "asiento" % self.hero_uid)
                return True
        if self.hero_uid is None or self.hero_uid == 0:
            visibles = [uid for uid, ve in uids if ve]
            if len(visibles) == 1:
                self.hero_uid = visibles[0]
                self._warn("hero_uid re-resuelto por isSeeCard "
                           "(uid=%s)" % self.hero_uid)
                return True
        return False

    # ------------------------------------------- persistencia de mesas
    def _estado_para_guardar(self):
        """El estado de esta mesa para disco (o None si aún no hay
        mesa que guardar: sin snapshot emitido no hay roomid ni
        variante confirmados).

        Se guarda mesa (roomid, variante, ciegas), roster (asiento/
        uid/nombre/fichas), héroe, letra y descriptor; la mano
        activa, solo su hand_id (diagnóstico: nunca se restaura
        como mano en curso). Sin cartas ni historiales."""
        roomid = self.snapshot_roomid
        if roomid is None:
            return None
        descriptor = dict(self.snapshot_descriptor or {})
        variante = descriptor.get("variant")
        if variante not in ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB",
                            "HOLDEM"):
            return None
        game_mode = None
        if self._round_hint is not None:
            game_mode = self._round_hint.get("gameMode")
        if game_mode is None and self.room_info is not None:
            game_mode = self.room_info.get("gameMode")
        if game_mode is None:
            # Sin gameMode no hay de dónde sacar la variante al
            # restaurar (el descriptor solo no basta): no se
            # guarda; la mesa se re-aprende por indicios.
            return None
        sb = descriptor.get("sb")
        if sb is None:
            sb = self._sb_post or self._sb_hint
        bb = descriptor.get("bb")
        if bb is None:
            bb = self._bb_post
        if bb is None and sb is not None:
            bb = 2 * sb
        if not isinstance(sb, int) or not isinstance(bb, int) \
                or sb <= 0 or sb >= bb:
            return None
        asientos = []
        for seatid, entrada in sorted(self._roster.items()):
            uid = entrada.get("uid")
            if uid is None:
                continue
            asiento = _asiento_contrato(seatid)
            if asiento is None:
                continue
            stack = self.stacks.get(asiento)
            if stack is None:
                stack = entrada.get("chips")
            if stack is None:
                continue
            asientos.append({"seatid": seatid, "uid": uid,
                             "name": entrada.get("name"),
                             "stack": int(stack)})
        if not any(a["uid"] == self.hero_uid for a in asientos):
            return None
        mano = None
        if self.hand_active and self.hand_id:
            mano = {"hand_id": self.hand_id}
        return {
            "version": 1,
            "guardado_en": _iso_now(),
            "roomid": roomid,
            "variante": variante,
            "game_mode": game_mode,
            "sb": sb,
            "bb": bb,
            "num_seats": self.snapshot_num_seats,
            "hero_uid": self.hero_uid,
            "hero_seat": self.hero_seat,
            "letra": self.letra,
            "table": self.table,
            "table_key": self.table_key,
            "descriptor": descriptor,
            "asientos": asientos,
            "stacks": {str(s): int(v)
                       for s, v in self.stacks.items()},
            "mano_activa_guardada": mano,
        }

    def _guardar_estado(self, *, forzar=False):
        """Guarda el estado en disco si hay cambios pendientes.

        Como mucho cada ESTADO_ESCRITURA_MIN_S (el forzado de
        snapshot/hand_start/hand_end no espera). Nunca lanza: un
        fallo de disco se registra y se sigue sin guardar."""
        if self._estado_path is None:
            return
        if not forzar and not self._estado_sucio:
            return
        ahora = time.monotonic()
        if not forzar and ahora - self._estado_ultima_escritura \
                < ESTADO_ESCRITURA_MIN_S:
            return
        estado = self._estado_para_guardar()
        if estado is None:
            self._estado_sucio = False
            return
        try:
            ok = guardar_estado_dispositivo(
                self._estado_path, self.device_id, estado)
        except Exception as exc:  # el disco nunca tumba el CC
            print("CC ingest: no se pudo guardar el estado de mesa "
                  "de %s: %s — se sigue sin guardar"
                  % (self.device_id, exc), flush=True)
            return
        if ok:
            self._estado_sucio = False
            self._estado_ultima_escritura = ahora

    def _descartar_restaurado_vencido(self):
        """Descarta el estado restaurado si lleva más de
        ESTADO_TTL_S sin tráfico que lo corrobore (la mesa de la
        sesión anterior ya no vale)."""
        if self._restaurado is None:
            return
        if validar_estado(self._restaurado) is None:
            self._restaurado = None
            self._roomid_restaurado = None
            self._log_once(
                "estado_restaurado_vencido",
                "CC ingest: estado restaurado de %s vencido "
                "(más de %s min sin corroboración en vivo) — se "
                "descarta" % (self.device_id, ESTADO_TTL_S // 60))

    def _aplicar_restaurado(self):
        """Aplica el estado restaurado de disco, si el roomid
        confirmado EN VIVO coincide con el guardado; si la mesa
        confirmada es otra, se descarta sin usarlo.

        Solo rellena lo que falta en vivo (lo vivo manda): el
        roster se fusiona sin pisar entradas vivas, y la
        variante/ciegas restauradas solo valen para la mesa
        guardada. La mano activa guardada NO se restaura nunca:
        hand_active queda False y la mano se reabre con el
        próximo DealerInfoRSP."""
        if self._restaurado is None:
            return
        self._descartar_restaurado_vencido()
        if self._restaurado is None:
            return
        guardado = self._restaurado
        roomid = self._roomid_confirmado()
        if roomid is None:
            # Aún sin corroboración en vivo: se espera (el
            # DealerInfoRSP/RoundHint de la próxima mano decide).
            return
        if roomid != guardado["roomid"]:
            # Otra mesa: el estado guardado era de la anterior.
            self._restaurado = None
            self._roomid_restaurado = None
            self._log_once(
                "estado_descartado_otra_mesa",
                "CC ingest: estado restaurado de %s descartado "
                "(era de la mesa %s, la mesa en vivo es %s)"
                % (self.device_id, guardado["roomid"], roomid))
            return
        if self._round_hint is None \
                and guardado.get("game_mode") is not None:
            pista = {
                "gameMode": guardado["game_mode"],
                "roomid": roomid,
                "seatNum": guardado.get("num_seats")}
            # La ciega de pantalla guardada (si el descriptor
            # trae display_factor): se reconstruye la blind del
            # RoundHint para que un snapshot rebuilt tras la
            # restauración vuelva a derivar el mismo factor.
            desc_g = guardado.get("descriptor") or {}
            factor_g = desc_g.get("display_factor")
            sb_g = guardado.get("sb")
            if isinstance(factor_g, (int, float)) \
                    and not isinstance(factor_g, bool) \
                    and float(factor_g) > 0 \
                    and isinstance(sb_g, (int, float)) \
                    and float(sb_g) > 0:
                pista["blind"] = int(round(
                    float(factor_g) * float(sb_g) * 100))
            self._round_hint = pista
        if self._sb_post is None and guardado.get("sb") is not None:
            self._sb_post = guardado["sb"]
        if self._bb_post is None and guardado.get("bb") is not None:
            self._bb_post = guardado["bb"]
        if self._sb_hint is None and guardado.get("sb") is not None:
            self._sb_hint = guardado["sb"]
        for asiento in guardado.get("asientos") or []:
            seatid = asiento["seatid"]
            if seatid not in self._roster:
                self._siembra_roster(
                    seatid, asiento["uid"],
                    name=asiento.get("name"),
                    chips=asiento.get("stack"))
        if not self.stacks and guardado.get("stacks"):
            self.stacks = {int(k): v
                           for k, v in guardado["stacks"].items()}
        if self.hero_uid is None \
                and guardado.get("hero_uid") is not None:
            self.hero_uid = guardado["hero_uid"]
        if self.hero_seat is None \
                and guardado.get("hero_seat") is not None:
            self.hero_seat = guardado["hero_seat"]
        if not self.snapshot_descriptor and guardado.get("descriptor"):
            self.snapshot_descriptor = dict(guardado["descriptor"])
            # La variante restaurada es _DB: la mesa ya era doble
            # board cuando se guardó el estado; los snapshots
            # siguientes deben declararla así (PLO5: sin esta
            # marca, un reinicio la declararía sencilla y el
            # receptor rechazaría el snapshot).
            if str(self.snapshot_descriptor.get("variant") or ""
                   ).endswith("_DB"):
                self._doble_board_visto = True
                self._doble_board_roomid = guardado["roomid"]
        if self.letra is None and _es_letra_pantalla(
                guardado.get("letra")):
            self.letra = guardado["letra"]
            self.source_screen = guardado["letra"]
        if self.table is None and guardado.get("table") is not None:
            self.table = guardado["table"]
        if self.table_key is None \
                and guardado.get("table_key") is not None:
            self.table_key = guardado["table_key"]
        self._restaurado = None
        # OJO: _roomid_restaurado NO se borra aquí: _roomid_confirmado
        # lo consulta en cada intento de snapshot, y sin él la
        # corroboración (gameid en vivo == roomid guardado) se
        # perdería justo después de aplicar. Es seguro dejarlo:
        # solo confirma si el gameid EN VIVO coincide con él, así
        # que nunca confirma una mesa distinta (si el jugador
        # cambia de mesa, el gameid nuevo no coincide y se sigue
        # el camino normal). Se borra solo al descartar por
        # mismatch o por vencimiento.
        if self._estado_restaurado_info is not None:
            self._estado_restaurado_info["aplicado"] = True
        self._log_once(
            "estado_aplicado",
            "CC ingest: estado restaurado aplicado a %s: roomid "
            "%s (%s) — variante/ciegas/roster de disco, mano "
            "cerrada (se reabre con el próximo DealerInfoRSP)"
            % (self.device_id, roomid, guardado["variante"]))

    def _reset_si_cambio_mesa(self):
        """Resetea el estado de mesa si el roomid de la mano en
        curso ya no es el del snapshot (cambio de mesa sin
        EnterRoomRSP ni DealerInfoRSP que lo disparara). Solo sin
        mano activa: con una mano en curso en la mesa anterior se
        sigue ella. Devuelve True si reseteó. Defensa en
        profundidad del arreglo 2026-12-04 (mesas 17/18): el
        camino principal es _on_dealer_info (gameid). Se usa el
        roomid del gameid (la mano que se reparte) antes que el
        confirmado: el confirmado prioriza el RoomInfo, que es
        el de la mesa VIEJA hasta que llegue el nuevo."""
        if not self.snapshot_sent or self.snapshot_roomid is None:
            return False
        if self.hand_active:
            return False
        roomid = self._roomid_gameid
        if roomid is None:
            roomid = self._roomid_confirmado()
        if roomid is None or roomid == self.snapshot_roomid:
            return False
        self._reset_mesa(roomid)
        return True

    def _ensure_snapshot(self, force=False):
        """Emite el snapshot (una sola vez) si ya hay RoomInfo +
        TableStatus.

        Sin ``force`` solo se emite si DealerInfoRSP ya llegó (para
        incluir sb/bb en el descriptor); con ``force`` (al llegar un
        evento de mano) se emite con lo que haya. Sin hero_uid no se
        puede emitir: se registra una advertencia y se reintenta en
        el siguiente registro. Si el receptor lo rechaza, se reintenta
        en el siguiente RoomInfo/TableStatus/DealerInfoRSP (el seq
        hizo rollback, así que no se desincroniza).

        Si falta RoomInfo o TableStatus (0 de ambos en 120 s de juego
        real), antes de retener se intenta el snapshot POR INDICIOS
        (``_ensure_snapshot_pista``): roomid del gameid corroborado,
        variante/ciegas/asientos del RoundHint, asientos de
        DealerInfoRSP + roster. La vía clásica no cambia: si ambos
        descriptores están, manda ella.
        """
        # Cambio de mesa sin DealerInfoRSP previo: si el roomid
        # confirmado difiere del snapshot en curso y no hay mano
        # activa, se resetea para re-detectar la mesa nueva en
        # vez de seguir con la variante vieja (ver
        # _reset_si_cambio_mesa). Antes, el cambio de mesa
        # DIFERIDO (pendiente de _on_enter_room): si el jugador
        # entró a otra mesa con una mano en curso y la mano ya se
        # cerró, el reset se ejecuta aquí (red de seguridad del
        # gancho de hand_end).
        self._ejecutar_cambio_mesa_pendiente()
        self._reset_si_cambio_mesa()
        if self.snapshot_sent:
            return False
        # Persistencia: si hay estado restaurado pendiente y la
        # mesa en vivo coincide con la guardada, se aplica aquí
        # (variante/ciegas/roster de disco) antes de decidir el
        # snapshot; si es otra mesa, se descarta.
        self._aplicar_restaurado()
        if self.room_info is None:
            if self._ensure_snapshot_pista(force):
                return True
            self._log_once(
                "snapshot_sin_roominfo",
                "CC ingest: snapshot retenido de %s: falta RoomInfo "
                "(aún no llega)" % self.device_id)
            self._warn("snapshot retenido: falta RoomInfo")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta RoomInfo (aún no llega)")
            return False
        if self.table_status is None:
            if self._ensure_snapshot_pista(force):
                return True
            self._log_once(
                "snapshot_sin_tablestatus",
                "CC ingest: snapshot retenido de %s: falta "
                "TableStatus (aún no llega)" % self.device_id)
            self._warn("snapshot retenido: falta TableStatus")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta TableStatus (aún no llega)")
            return False
        if not force and self.dealer_info is None:
            self._log_once(
                "snapshot_sin_dealerinfo",
                "CC ingest: snapshot retenido de %s: falta "
                "DealerInfoRSP (aún no llega; el snapshot espera "
                "sb/bb)" % self.device_id)
            self._warn("snapshot retenido: falta DealerInfoRSP")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta DealerInfoRSP (aún no llega; el "
                            "snapshot espera sb/bb)")
            return False
        # El héroe se fija con el Uuid del primer registro; si ese
        # Uuid era 0 (gameData.uuid aún no asignado) o no es el uid
        # de ningún asiento, el snapshot quedaría retenido para
        # siempre. Antes de retenerlo, re-resolverlo de los
        # asientos (último Uuid visto que coincida con un asiento,
        # o el único asiento con isSeeCard). Ronda 5: también se
        # re-resuelve si el hero_uid quedó ENVEJECIDO — el Uuid
        # vivo de esta visita (el último del tráfico de ESTE
        # dispositivo) apunta a otro asiento: manda el tráfico
        # actual, no el heredado.
        if not self._hero_seated() or self._hero_envejecido():
            self._resolve_hero()
        if self.hero_uid is None or self.hero_uid == 0:
            self._log_once(
                "snapshot_retenido_sin_heroe",
                "CC ingest: snapshot retenido de %s: hero_uid no "
                "resuelto (ninguna línea trae 'Uuid' válido)"
                % self.device_id)
            self._warn("snapshot retenido: hero_uid no resuelto "
                       "(ninguna línea trae 'Uuid')")
            self._incidente("SNAPSHOT_RETENIDO",
                            "hero_uid no resuelto (ninguna línea trae "
                            "'Uuid' válido)")
            return False
        descriptor = self._build_descriptor()
        seats = self._build_seats()
        heroes = [s for s in seats if s["kind"] == "yo"]
        if len(heroes) != 1:
            self._log_once(
                "snapshot_retenido_sin_heroe_uid_%s" % self.hero_uid,
                "CC ingest: snapshot retenido de %s: se esperaba "
                "exactamente un héroe (uid=%s) en %s asientos, "
                "llegaron %s"
                % (self.device_id, self.hero_uid, len(seats),
                   len(heroes)))
            self._warn("snapshot retenido: se esperaba exactamente un "
                       "héroe (uid=%s) en %s asientos, llegaron %s"
                       % (self.hero_uid, len(seats), len(heroes)))
            self._incidente("SNAPSHOT_RETENIDO",
                            "se esperaba exactamente un héroe (uid=%s) "
                            "en %s asientos, llegaron %s"
                            % (self.hero_uid, len(seats), len(heroes)))
            return False
        self.hero_seat = heroes[0]["seat"]
        # Mesas dinámicas (cerebro v2.13): la huella es SOLO el roomid
        # (RoomInfo.roomid); el tid de TableStatus es la comprobación
        # en vivo y seatNum los asientos físicos de la mesa (5..9).
        # El clubid NO forma parte de la huella.
        roomid = _code_int((self.room_info or {}).get("roomid"))
        tid = _code_int((self.table_status or {}).get("tid"))
        num_seats = _code_int((self.room_info or {}).get("seatNum"))
        if num_seats not in (5, 6, 7, 8, 9):
            num_seats = None
        ok = self._emit(build_snapshot_event, seats=seats,
                        descriptor=descriptor, hand=None,
                        table_key=roomid, tid=tid, num_seats=num_seats)
        if not ok:
            return False
        self.snapshot_sent = True
        # El primer snapshot ya trae las ciegas vigentes (de los
        # posteos): un cambio de nivel anterior a él queda
        # consumido y no debe forzar una reemisión.
        self._nivel_cambiado = False
        self.snapshot_descriptor = descriptor
        self.snapshot_seats = seats
        self.snapshot_roomid = roomid
        self.snapshot_num_seats = num_seats
        self.stacks = {s["seat"]: s["stack"] for s in seats}
        # Persistencia: el snapshot ya está fijado; se guarda ya
        # (sin esperar al throttle), para que un reinicio justo
        # después no pierda la mesa.
        self._guardar_estado(forzar=True)
        # El board que traiga TableStatus es la línea base para el
        # diff de RoundStartBRC (no se emite como evento de board).
        ts = self.table_status or {}
        if isinstance(ts.get("board"), list):
            self.seen_board = [c for c in
                               (_code_int(x) for x in ts["board"])
                               if c is not None]
        if isinstance(ts.get("secondBoard"), list):
            self.seen_second_board = [c for c in
                                      (_code_int(x)
                                       for x in ts["secondBoard"])
                                      if c is not None]
        return True

    # -------------------------------------------------- snapshot por indicios
    @staticmethod
    def _roomid_de_gameid(gameid):
        """roomid del 2º segmento de un gameid DealerInfoRSP
        ("261202103924-15070724-0000152-1" -> 15070724), o None si
        el gameid no tiene esa forma. El formato se infiere de UNA
        observación corroborada por otras dos fuentes (RoundHint y
        WaitList, mismo roomid): si un gameid futuro no encaja, no
        se inventa roomid."""
        if not isinstance(gameid, str):
            return None
        partes = gameid.split("-")
        if len(partes) < 3:
            return None
        return _code_int(partes[1]) if partes[1].isdigit() else None

    @staticmethod
    def _seq_de_gameid(gameid):
        """Nº de mano (3er segmento) de un gameid de torneo/cash
        ("261208193841-15292668-0000712-9" -> 712), o None si el
        gameid no tiene esa forma. El 3er segmento es el contador
        GLOBAL de manos de la sala (verificado contra la base de
        manos reales 2026-12-08: sin duplicados entre mesas
        físicas de la misma sala y continuo a través de los
        cambios de mesa del mismo jugador): un seq menor que el
        de una mano ya abierta en la sala es una mano PASADA,
        nunca la mano en vivo. Lo usan la monotonicidad de los
        candidatos a hand_id y la guarda de época en origen
        (ver _start_hand y docs/desincronizacion_jugador3_
        2026-12-08.md)."""
        if not isinstance(gameid, str):
            return None
        partes = gameid.split("-")
        if len(partes) < 3:
            return None
        return _code_int(partes[2]) if partes[2].isdigit() else None

    def _roomid_de_gameids(self, gameids):
        """roomid común a una lista de gameids (historial), o None
        si la lista está vacía o sus gameids no coinciden en un
        roomid: una lista mezclada no corrobora nada."""
        roomids = set()
        for gid in gameids or []:
            if not isinstance(gid, str):
                continue
            rid = self._roomid_de_gameid(gid)
            if rid is not None:
                roomids.add(rid)
        if len(roomids) == 1:
            return roomids.pop()
        return None

    def _roomid_sentado(self):
        """roomid de la mesa sentada: la última entrada
        (EnterRoomRSP), o el roomid confirmado por el gameid si
        aún no llegó la entrada. None si no se sabe todavía."""
        if self._roomid_entrada is not None:
            return self._roomid_entrada
        return self._roomid_confirmado()

    def _roomid_confirmado(self):
        """roomid de la mesa sentada, solo si dos fuentes coinciden:
        el gameid de DealerInfoRSP y otra fuente con el mismo
        roomid. RoomInfo.roomid, si está, manda (autoritativo) y no
        necesita corroboración. Sin coincidencia, None: no se
        inventa huella (un roomid erróneo crearía la mesa
        equivocada en el cerebro).

        gameid = clave de la MANO, roomid = clave de la MESA: el
        gameid lleva el roomid en su 2º segmento
        ("261202202334-15084276-0000471-1" -> 15084276) y el mismo
        roomid aparece en vivo en RoundHintMultipleTableRSP,
        FinishRoundHintRSP, BombPotStartBRC y WaitListInfoBRC, y en
        el historial en HandsListV2RSP/HandsInfoRSP (sus gameids).
        Las fuentes solo valen si coinciden con el gameid en vivo:
        un aviso de otra mesa (CallGameBRC, invitación a otra mesa;
        EnterRoomREQ, eco de la mesa a la que se entra) no confirma
        nada. Por eso el camino limpio no hace falta: el roomid
        llega por varias vías por mesa.
        """
        roomid = _code_int((self.room_info or {}).get("roomid"))
        if roomid is not None:
            return roomid
        gid = self._roomid_gameid
        if gid is None:
            return None
        # El roomid guardado en disco (persistencia de mesas): el
        # gameid EN VIVO de la mano nueva lo corrobora si coincide
        # — es tráfico vivo, no un dato inventado. Si el jugador
        # cambió de mesa, no coincide y se sigue el camino normal
        # de dos fuentes (el estado guardado se descarta en
        # _aplicar_restaurado). Sin esta corroboración, la primera
        # mano tras un reinicio se retendría por falta de roomid.
        if self._roomid_restaurado is not None \
                and gid == self._roomid_restaurado:
            return gid
        for otro in (self._roomid_hint, self._roomid_waitlist,
                     self._roomid_finish_hint, self._roomid_bomba,
                     self._roomid_historial):
            if otro is not None and otro == gid:
                return gid
        return None

    def _siembra_roster(self, seat, uid, name=None, chips=None):
        """Siembra (o actualiza sin pisar) una entrada del roster:
        asiento -> uid/name/fichas. Los datos que ya hay se
        conservan (un current_profit trae uid pero no nombre; un
        SitDownBRC trae nombre pero no stack de mano)."""
        if seat is None or uid is None:
            return
        actual = self._roster.get(seat) or {}
        if actual.get("uid") is not None and actual["uid"] != uid:
            # El asiento cambió de jugador: la entrada vieja se
            # descarta (su uid ya no está ahí).
            self._roster_by_uid.pop(actual["uid"], None)
        self._roster[seat] = {
            "uid": uid,
            "name": name or actual.get("name"),
            "chips": chips if chips is not None else actual.get("chips"),
        }
        self._roster_by_uid[uid] = seat
        # Persistencia: el roster cambió (un jugador se sentó o
        # sus fichas se actualizaron): el estado en disco queda
        # sucio y se guarda (como mucho cada
        # ESTADO_ESCRITURA_MIN_S, al final de feed_record).
        self._estado_sucio = True

    def _build_seats_pista(self, start_info):
        """Asientos del snapshot por indicios: DealerInfoRSP.startInfo
        (seatid + fichas) unido con el roster (uid + nombre).

        Como _build_seats: kind 'yo' = uid del asiento == hero_uid;
        sin uid, 'rival' con nombre "seatN". Un asiento con 0 fichas
        exactas SÍ entra, con stack 0 (Hugo, vivo 2026-12-03: está
        sentado sin fichas, no recibe cartas esa mano y se reevalúa
        en la siguiente; el receptor lo salta sin bloquear la mesa).
        Solo se salta el asiento con stack DESCONOCIDO (sin campo
        chips). OJO: un asiento en 0 a veces ni aparece en
        startInfo (vivo, mano #324 de la mesa doble: el asiento con
        0 fichas no sale en start_info) — ese caso lo cubre la
        resincronización por mano (_resync_snapshot), que pone en 0
        al asiento que falta en start_info pero sigue en el
        snapshot anterior. El start_info vivo NO trae marca
        isInGame (solo seatid/chips/squid_mark/squid_chips): la
        ausencia de start_info ES la marca de «no está en la
        mano» (sentado sin confirmar, o en espera del botón).
        Tampoco hay marca que distinga «sentado sin confirmar» de
        «sentado con 0 fichas»: los 3 SitDownBRC de las capturas
        locales son todos chips 0 con status.status 1, sin muestra
        de un sentado confirmado con fichas con la que comparar —
        el manejo por 0 fichas es el discriminador (Hugo,
        2026-12-03 ~01:28 CST)."""
        seats = []
        for s in start_info or []:
            if not isinstance(s, dict):
                continue
            seatid = _as_int(s.get("seatid"))
            if seatid is None:
                continue
            seat = _asiento_contrato(seatid)
            if seat is None:
                continue
            stack = _as_int(s.get("chips"))
            if stack is None:
                continue
            entry = self._roster.get(seatid) or {}
            uid = entry.get("uid")
            seats.append({"seat": seat,
                          "kind": "yo" if uid is not None
                          and self.hero_uid is not None
                          and uid == self.hero_uid else "rival",
                          "name": entry.get("name") or "seat%s" % seat,
                          "stack": stack})
        # Orden canónico por asiento del contrato: el start_info
        # vivo trae los asientos en orden arbitrario (mano #321 de
        # la mesa doble: [1, 2, 3, 4, 0]) y _resync_snapshot
        # compara ordenado — sin esto, el primer resync tras un
        # snapshot por indicios reemitía el snapshot entero.
        seats.sort(key=lambda s: s["seat"])
        # El PROPIO asiento no depende del roster (ronda 7,
        # 2026-12-05): el roster se siembra con los paquetes que
        # HABLAN de un asiento (SitDownBRC, current_profit de
        # WinnerRSP...), y el asiento del propio héroe puede no
        # quedar sembrado nunca — el primero en sentarse no recibe
        # su propio SitDownBRC y ningún paquete posterior lo
        # nombra. Sin su entrada, _build_seats_pista marcaba al
        # héroe como «rival», _resync_snapshot contaba 0 héroes y
        # NO reemitía el snapshot jamás: tras quebrar y recomprar,
        # el cerebro lo dejaba en 0 para siempre (la sesión nunca
        # le da el turno a un asiento sin fichas) y su pantalla
        # quedaba muda con la mesa viva. La identidad del propio
        # asiento la sabe el traductor de primera mano (hero_seat,
        # resuelto al emitir su snapshot desde TableStatus): si
        # ningún asiento salió «yo» y el suyo está en la lista, ÉL
        # es el «yo», y el roster queda sembrado con su uid para
        # las próximas pasadas.
        if self.hero_seat is not None and self.hero_uid is not None \
                and not any(s["kind"] == "yo" for s in seats):
            for s in seats:
                if s["seat"] == self.hero_seat:
                    s["kind"] = "yo"
                    # seatid PPP = asiento del contrato - 1
                    # (_asiento_contrato hace la conversión
                    # inversa). Se siembra sin pisar el nombre que
                    # el roster ya tenga para ese asiento.
                    self._siembra_roster(
                        self.hero_seat - 1, self.hero_uid,
                        name=None if s["name"] == "seat%s" % s["seat"]
                        else s["name"])
                    break
        return seats

    def _ensure_snapshot_pista(self, force=False):
        """Snapshot por indicios, sin RoomInfo/TableStatus (o con
        solo uno de los dos): las piezas que sí llegan en vivo.

        Decisión (muestras líneas 76-143, captura 120 s): el
        roomid sale del gameid de DealerInfoRSP corroborado por
        RoundHint/WaitList (15070724 en las tres fuentes); la
        variante sale del game_mode STRING del RoundHint
        ("GAME_MODE_PLO_5_CARDS_CALLTIME" -> PLO5); la ciega y el
        nº de asientos, del mismo RoundHint; los asientos, del
        startInfo de DealerInfoRSP unido con el roster (SitDownBRC
        + current_profit de WinnerRSP). El roster solo se completa
        al cerrar una mano (WinnerRSP) o al sentarse alguien: en
        arranque en frío la PRIMERA mano no tiene snapshot; desde
        la SEGUNDA, sí. El camino limpio NO existe: RoomInfo y
        TableStatus son 0 en TODA la captura en vivo
        (/tmp/cc-live.pcap, 5424+ paquetes, ~47 min, incluida la
        prueba de re-entrada completa de jugador2, 2026-12-02/03)
        — ni al entrar a la mesa llegan. Esta vía por indicios es
        la ÚNICA vía; no se espera el camino limpio. El button SÍ
        tiene fuente en esta vía: cada mano trae DOS DealerInfoRSP
        (vivo 2026-12-02/03, 37/37 manos): el primero parcial (sin
        dealer) y el segundo completo con dealer (índice 0-based,
        rota 0..5; small_blind/big_blind son los asientos de las
        ciegas, que saltan asientos vacíos). TableStatus.dIdx es
        el respaldo (nunca visto en vivo: TableStatus 0). Si el
        completo se perdiera, el candidato es inferir el button
        por los posteos de ciega (el asiento ocupado anterior a la
        SB en orden circular) — documentado, no implementado: el
        dealer cubre 37/37 manos.

        ``force`` no cambia nada aquí (DealerInfoRSP siempre hace
        falta: trae gameid y startInfo). Si falta una pieza, se
        registra cuál y se reintenta en el siguiente registro.
        """
        # Cambio de mesa sin DealerInfoRSP previo (ver
        # _reset_si_cambio_mesa): si el roomid confirmado difiere
        # del snapshot en curso y no hay mano activa, se resetea
        # para re-detectar la mesa nueva. Antes, el cambio de mesa
        # DIFERIDO (pendiente de _on_enter_room): si el jugador
        # entró a otra mesa con una mano en curso y la mano ya se
        # cerró, el reset se ejecuta aquí (red de seguridad del
        # gancho de hand_end).
        self._ejecutar_cambio_mesa_pendiente()
        self._reset_si_cambio_mesa()
        if self.snapshot_sent:
            return False
        roomid = self._roomid_confirmado()
        if roomid is None:
            self._log_once(
                "snapshot_pista_sin_roomid",
                "CC ingest: snapshot por indicios retenido de %s: "
                "falta roomid (gameid sin corroboración de RoundHint "
                "o WaitList)" % self.device_id)
            self._warn("snapshot por indicios retenido: falta roomid")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta roomid (gameid sin corroboración de "
                            "RoundHint o WaitList)")
            return False
        room = self.room_info or {}
        # La pista solo vale si es de ESTA mesa (roomid igual al
        # confirmado): un RoundHint de otra mesa (Multiple Table)
        # no fija variante/ciegas/asientos (vivo 2026-12-03).
        hint = None
        if self._round_hint is not None and _code_int(
                self._round_hint.get("roomid")) == roomid:
            hint = self._round_hint
        if room.get("gameMode") is not None:
            variant = _game_mode_variant(room.get("gameMode"))
        elif hint is not None and hint.get("gameMode") is not None:
            variant = _game_mode_variant(hint.get("gameMode"))
        elif self._mtt_info is not None \
                and self._mtt_info.get("gameMode") is not None:
            # Torneo sin RoundHint aún: el sng_info del MttInfoRSP
            # trae el game_mode (vivo 2026-12-03, mesa 15104247:
            # GAME_MODE_SNOWBALL_HUNTER_5_CARDS -> PLO5).
            variant = _game_mode_variant(
                self._mtt_info.get("gameMode"))
        else:
            variant = None
        if variant not in ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB",
                           "HOLDEM"):
            # Torneo genérico (GAME_MODE_MTT_ENTITY, numérico 17):
            # el game_mode no dice el juego. Lo que lo distingue
            # es el room_type: «MTT_ROOM» / «SNG_ROOM» sin OMAHA
            # es un torneo de Hold'em (en PPP solo hay Hold'em y
            # Omaha; un torneo que no es de Omaha es de Hold'em).
            # «OMAHA_MTT_ROOM» / «OMAHA_SNG_ROOM» NO infieren
            # nada: la variante de Omaha sale del game_mode
            # (5_CARDS / 6_CARDS). Solo el string, no el roomtype
            # numérico (su mapa Omaha/Hold'em no está verificado).
            room_type = None
            if hint is not None and hint.get("roomType") is not None:
                room_type = hint.get("roomType")
            elif self._mtt_info is not None \
                    and self._mtt_info.get("roomType") is not None:
                room_type = self._mtt_info.get("roomType")
            if isinstance(room_type, str):
                nombre = room_type.upper()
                if ("MTT" in nombre or "SNG" in nombre) \
                        and "OMAHA" not in nombre:
                    variant = "HOLDEM"
        # Doble board: la variante del snapshot ya es la doble
        # (PLO6 siempre; PLO5 con additionalBoard, TableStatus o
        # doble board confirmado en juego); el receptor no acepta
        # cambiarla después (ver _variante_doble_board).
        variant = self._variante_snapshot(variant, room)
        if variant not in ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB",
                           "HOLDEM"):
            self._log_once(
                "snapshot_pista_sin_variante",
                "CC ingest: snapshot por indicios retenido de %s: "
                "variante no conocida (%r)" % (self.device_id, variant))
            self._warn("snapshot por indicios retenido: variante "
                       "no conocida (%r)" % (variant,))
            self._incidente("SNAPSHOT_RETENIDO",
                            "variante no conocida (%r)" % (variant,))
            return False
        dealer = self.dealer_info
        if dealer is None:
            # Misma clave que la vía clásica
            # ("snapshot_sin_dealerinfo"): la pieza que falta es la
            # misma (DealerInfoRSP aún no llega); el motivo se
            # imprime una sola vez aunque lo pidan las dos vías.
            self._log_once(
                "snapshot_sin_dealerinfo",
                "CC ingest: snapshot por indicios retenido de %s: "
                "falta DealerInfoRSP (gameid y asientos)"
                % self.device_id)
            self._warn("snapshot por indicios retenido: falta "
                       "DealerInfoRSP")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta DealerInfoRSP (gameid y asientos)")
            return False
        if self.table_status is not None:
            seats = self._build_seats()
        else:
            seats = self._build_seats_pista(dealer.get("startInfo"))
        heroes = [s for s in seats if s["kind"] == "yo"]
        if len(heroes) != 1:
            self._log_once(
                "snapshot_pista_sin_heroe",
                "CC ingest: snapshot por indicios retenido de %s: "
                "se esperaba exactamente un héroe (uid=%s) en %s "
                "asientos, llegaron %s (el roster aún no cubre el "
                "asiento del héroe)"
                % (self.device_id, self.hero_uid, len(seats),
                   len(heroes)))
            self._warn("snapshot por indicios retenido: falta el "
                       "asiento del héroe en el roster")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta el asiento del héroe en el roster "
                            "(uid=%s)" % (self.hero_uid,))
            return False
        # El nº de boards lo manda LA VARIANTE (2 en *_DB, 1 en el
        # resto): declarar boards=2 con variante sencilla es un
        # descriptor que declara otra mesa y el receptor lo rechaza.
        descriptor = {"variant": variant,
                      "boards": 2 if str(variant).endswith("_DB") else 1}
        if room.get("roomType") is not None:
            descriptor["format"] = _format_for_room(room)
        elif hint is not None and hint.get("roomType") is not None:
            # El RoundHint trae el nombre («OMAHA_MTT_ROOM»);
            # _format_for_room acepta el string.
            descriptor["format"] = _format_for_room(hint)
        elif hint is not None and hint.get("roomtype") is not None:
            descriptor["format"] = _format_for_room(
                {"roomType": _as_int(hint.get("roomtype"))})
        elif self._mtt_info is not None \
                and self._mtt_info.get("roomType") is not None:
            # Torneo sin RoundHint aún: el sng_info trae el
            # room_type («OMAHA_MTT_ROOM»).
            descriptor["format"] = _format_for_room(
                {"roomType": self._mtt_info.get("roomType")})
        else:
            descriptor["format"] = "cash"
        sb, bb = self._ciegas(room)
        if bb is None:
            self._log_once(
                "snapshot_pista_sin_bb",
                "CC ingest: snapshot por indicios retenido de %s: "
                "falta ciega (ni posteos SB/BB ni cur_blind)"
                % self.device_id)
            self._warn("snapshot por indicios retenido: falta ciega "
                       "grande")
            self._incidente("SNAPSHOT_RETENIDO",
                            "falta ciega grande (ni posteos SB/BB ni "
                            "cur_blind)")
            return False
        descriptor["bb"] = bb
        descriptor["sb"] = sb
        # Factor de presentación (números en pantalla): la
        # ciega chica en fichas es la resuelta de _ciegas
        # (posteos/cur_blind; en vivo coincide con
        # RoomInfo.blind) y la de pantalla sale del RoundHint.
        factor = display_factor(sb, hint)
        if factor is not None:
            descriptor["display_factor"] = factor
        special = self._build_special_hands()
        if special:
            descriptor["special_hands"] = special
        # Estado declarado restaurado (2026-12-04, mesa 17): sin
        # RoundHint aún no hay factor; el restaurado lo aporta (y
        # el formato, la variante y la bomba) hasta que lo vivo
        # llegue. Sin esto, feed.declared nace sin formato y el
        # mensaje cae a tráfico aunque el descriptor guardado sí
        # trajera factor/formato.
        descriptor = self._completar_con_restaurado(descriptor)
        num_seats = _code_int(room.get("seatNum"))
        if num_seats is None and hint is not None:
            num_seats = _code_int(hint.get("seatNum"))
        if num_seats not in (5, 6, 7):
            num_seats = None
        if descriptor.get("format") == "torneo":
            bloque = self._bloque_torneo(descriptor, num_seats)
            if bloque is not None:
                descriptor["tournament"] = bloque
        tid = _code_int((self.table_status or {}).get("tid"))
        ok = self._emit(build_snapshot_event, seats=seats,
                        descriptor=descriptor, hand=None,
                        table_key=roomid, tid=tid, num_seats=num_seats)
        if not ok:
            return False
        self.snapshot_sent = True
        # El primer snapshot ya trae las ciegas vigentes (de los
        # posteos): un cambio de nivel anterior a él queda
        # consumido y no debe forzar una reemisión.
        self._nivel_cambiado = False
        self.snapshot_descriptor = descriptor
        self.snapshot_seats = seats
        self.snapshot_roomid = roomid
        self.snapshot_num_seats = num_seats
        self.hero_seat = heroes[0]["seat"]
        self.stacks = {s["seat"]: s["stack"] for s in seats}
        # Persistencia: el snapshot ya está fijado; se guarda ya.
        self._guardar_estado(forzar=True)
        return True

    def _reset_mesa(self, roomid):
        """Resetea el estado de MESA (no el de dispositivo) para
        cambiar a otro roomid en mitad de sesión.

        Vivo 2026-12-03, mesa 7: jugador2 pasó de 15123201 a
        15106763 sin reconectar el CC y el cerebro nunca creó mesa
        para la nueva (el snapshot se emite una sola vez por
        sesión; al entrar a otro roomid se avisaba pero se seguía
        la mesa anterior). Las manos nuevas se aplicaban a la mesa
        vieja → FUERA_DE_TURNO, pozo 0, CIERRE_FORZADO, casi sin
        consejos. Al resetear, el RoomInfo/TableStatus/DealerInfo
        de la mesa nueva emiten un snapshot nuevo (nueva mesa en
        el feed, nueva letra). Solo se resetea SIN mano activa: con
        una mano en curso en la mesa anterior, se sigue ella.

        Lo que NO se toca: el dispositivo (device_id), la
        contabilidad (counts, sent) ni el codec. El hero_uid SÍ
        se limpia (ronda 5): la identidad del héroe es DE LA
        VISITA — el tráfico de la mesa nueva lo vuelve a fijar
        con su primer Uuid. Antes sobrevivía al reset y, si el
        uid viejo era el de otro asiento de la mesa nueva (el
        laboratorio deriva los uid del asiento; en vivo basta
        cambiar de cuenta en el mismo emulador), el snapshot
        marcaba «yo» al asiento equivocado con las cartas del
        héroe real (reproducido: salas 778421/778422, ronda 4).

        El seq SÍ se resetea (a 0) y se abre una sesión nueva por
        visita (cc:<device>:<n>): la unión es POR MESA y la mesa
        nueva tiene una unión fresca cuyo flujo tiene last_seq==0;
        el receptor solo abre una sesión nueva con un snapshot con
        seq=1. Sin el reseteo, el snapshot nuevo salía con el seq
        continuando (vivo 2026-12-03: seq=73, rechazado con
        SESION_DISTINTA, y jugador2 se quedó sin consejos en la
        mesa nueva aunque el resolvedor ya la había creado como
        PLO6_DB). Sin sesión nueva, VOLVER a una mesa vieja se
        trataría como duplicado del flujo anterior (mismo
        session_id, seq <= last_seq) y se descartaría: la visita
        nueva es una sesión nueva aunque la mesa sea la misma.
        La variante / el RoomInfo restaurado también se limpian
        aquí (room_info, _round_hint, _restaurado y la marca de
        doble board): el snapshot nuevo debe declarar la variante
        de la mesa NUEVA (del RoomInfo que llega tras el reset),
        no la de la vieja.
        """
        anterior = self.snapshot_roomid
        # Sesión nueva por visita + seq a 0: el snapshot nuevo
        # sale con seq=1 y la unión de la mesa nueva lo acepta
        # como flujo nuevo (ver docstring).
        self.seq = 0
        self._sesiones_mesa += 1
        self.session_id = "cc:%s:%d" % (self.device_id,
                                        self._sesiones_mesa)
        self.source_screen = self.device_id
        self.table = None
        self.letra = None
        self.table_key = None
        self.mesa_creada = False
        self.avisos = []
        self.room_info = None
        self.table_status = None
        self.dealer_info = None
        self.snapshot_sent = False
        self.snapshot_descriptor = {}
        self.snapshot_seats = []
        self.snapshot_roomid = None
        self.snapshot_num_seats = None
        self.hero_uid = None
        self.hero_seat = None
        self.hero_cards_sent = False
        self._roster = {}
        self._roster_by_uid = {}
        self._asientos_levantados = set()
        self._round_hint = None
        self._roomid_gameid = None
        self._roomid_hint = None
        self._roomid_waitlist = None
        self._roomid_finish_hint = None
        self._roomid_bomba = None
        self._roomid_historial = None
        # La mesa sentada y el cambio pendiente son DE ESTA mesa:
        # al resetear se descartan (el llamador fija la entrada
        # nueva; un pendiente viejo no debe sobrevivir al reset).
        # Sin limpiar _roomid_entrada, el RoomInfo de la mesa
        # nueva se descartaba como «de otra mesa» (el sentado
        # seguía siendo el viejo) y la variante vieja se quedaba.
        self._roomid_entrada = None
        self._cambio_mesa_pendiente = None
        self._sb_hint = None
        self._sb_post = None
        self._bb_post = None
        # Estado de torneo: es DE ESTA mesa (nivel, campo y
        # descriptor del MTT); al cambiar de mesa se descarta y se
        # reconstruye con el tráfico de la mesa nueva.
        self._nivel_torneo = None
        self._campo_torneo = None
        self._mtt_info = None
        self._nivel_cambiado = False
        self._last_pool = None
        self._shown_cards = {}
        self.hand_active = False
        self.hand_id = None
        self.hand_id_candidates = {}
        self._seq_max_mano_sala = None
        self.pending_hand_kind = None
        self.pending_hero_cards = None
        self._button = None
        self._folded = set()
        self._hero_cards = None
        self.pending_hero_actions = []
        self.pending_bomb = None
        self._mano_atorada = False
        self.pending_prehand_actions = []
        self._prehand_gameid = None
        self.seen_board = []
        self.seen_second_board = []
        self._board_parcial = {}
        self._doble_board_visto = False
        self._doble_board_roomid = None
        self.streets_emitted = set()
        self.street_totals = {}
        self.stacks = {}
        self.call_need = {}
        self._restaurado = None
        self._roomid_restaurado = None
        self._estado_restaurado_info = None
        self._log_once(
            "cambio_mesa_%s" % roomid,
            "CC ingest: cambio de mesa en mitad de sesión (%s -> "
            "%s): estado de mesa reseteado, se emitirá un snapshot "
            "nuevo para la mesa nueva"
            % (anterior, roomid))

    def _ejecutar_cambio_mesa_pendiente(self):
        """Ejecuta el cambio de mesa diferido (ver _on_enter_room).

        Cuando el jugador entró a otra mesa con una mano en curso
        en la anterior, el cambio quedó pendiente (roomid guardado
        en _cambio_mesa_pendiente). Al cerrarse la mano (hand_end)
        o al llegar el siguiente snapshot sin mano activa, si hay
        cambio pendiente se ejecuta _reset_mesa con el roomid
        pendiente y se limpia el pendiente. Sin esto, el reseteo
        diferido NUNCA se ejecutaba: el único llamador de
        _reset_mesa era _on_enter_room y solo sin mano activa, así
        que el traductor seguía con la variante de la mesa vieja
        para la nueva (vivo 2026-12-04, mesas 17/18, roomid
        15176997: PLO6_DB para una mesa PLO5; los eventos se
        rechazaban con NUMERO_CARTAS y la mano se partía en dos
        mesas). Devuelve True si ejecutó el reset.

        El pendiente siempre es el roomid en vivo: _on_enter_room
        lo actualiza en cada entrada nueva y lo limpia si el
        jugador vuelve a la mesa del snapshot, así que al
        ejecutarlo no hace falta re-verificarlo contra otra
        fuente (el gameid de la mano que se cierra es el de la
        mesa vieja).
        """
        pendiente = self._cambio_mesa_pendiente
        if pendiente is None or self.hand_active:
            return False
        self._log_once(
            "cambio_mesa_pendiente_%s" % pendiente,
            "CC ingest: cambio de mesa diferido a %s ejecutado al "
            "cerrarse la mano (el snapshot era de %s): estado de "
            "mesa reseteado, se emitirá un snapshot nuevo para la "
            "mesa nueva" % (pendiente, self.snapshot_roomid))
        self._reset_mesa(pendiente)
        self._roomid_entrada = pendiente
        return True

    # ---------------------------------------------------------- handlers
    def _on_enter_room(self, record, js):
        """EnterRoomRSP: la respuesta al entrar a una mesa.

        Todo lo del Table Info llega aquí, en UN solo registro
        (vivo 2026-12-03, mesa 15101584, 00:40:50): su campo 6
        (protobuf) es el RoomInfo completo — ciega chica en
        fichas, asientos, additionalBoard=1 -> doble board, bomba
        cada mano. El panel Table Info no dispara petición: la
        app ya tenía estos datos desde la entrada. Sin este
        registro no hay RoomInfo en vivo (0 en todas las capturas
        por Json). El Json del registro trae además el
        table_status de la mano en curso al entrar (d_idx/sb_idx/
        bb_idx de la mano ANTERIOR): no se usa, está caduco para
        la mano nueva (el botón lo trae el DealerInfoRSP)."""
        if decode_packet_data is None:
            self._skip(record, "EnterRoomRSP sin decodificador "
                       "protobuf (ppp_protobuf no importado)")
            return
        decoded = decode_packet_data(
            "EnterRoomRSP", record.raw.get("PacketData"))
        room = (decoded or {}).get("roomInfo") if isinstance(
            decoded, dict) else None
        if not isinstance(room, dict) \
                or _code_int(room.get("roomid")) is None:
            self._skip(record, "EnterRoomRSP sin RoomInfo (campo 6 "
                       "vacío o sin roomid)")
            return
        roomid = _code_int(room.get("roomid"))
        if self.snapshot_sent and self.snapshot_roomid is not None \
                and roomid != self.snapshot_roomid:
            if self.hand_active:
                # Con una mano en curso en la mesa anterior, se
                # sigue ella hasta que la mano se cierre; el cambio
                # queda PENDIENTE (roomid guardado) y se ejecuta al
                # cerrarse la mano (ver
                # _ejecutar_cambio_mesa_pendiente). Antes NO se
                # guardaba nada (solo un warning) y el reseteo
                # diferido nunca se ejecutaba: el traductor seguía
                # con la variante de la mesa vieja para la nueva
                # (mesa partida 17/18). Agravante que se corrige
                # aquí: _roomid_entrada NO se actualiza al roomid
                # nuevo mientras el snapshot siga viejo (estado
                # mezclado: el sentado era el nuevo y la mesa la
                # vieja); tampoco se procesa el RoomInfo nuevo (se
                # re-adquiere tras el reset, por indicios o por
                # la próxima entrada).
                self._cambio_mesa_pendiente = roomid
                self._warn("EnterRoomRSP de otra mesa en mitad de "
                           "sesión (roomid %s, snapshot de %s) con "
                           "una mano activa: cambio diferido hasta "
                           "que la mano se cierre (pendiente %s)"
                           % (roomid, self.snapshot_roomid, roomid))
                return
            else:
                # Cambio de mesa sin mano activa (2026-12-03, mesa
                # 7: 15123201 -> 15106763): se resetea el estado de
                # mesa y el RoomInfo/TableStatus/DealerInfo de la
                # mesa nueva emiten un snapshot nuevo.
                self._reset_mesa(roomid)
        elif self._cambio_mesa_pendiente is not None \
                and roomid == self.snapshot_roomid:
            # El jugador volvió a la mesa del snapshot: el cambio
            # pendiente quedó obsoleto (se descarta, no se ejecuta).
            self._cambio_mesa_pendiente = None
        self._roomid_entrada = roomid
        self._on_room_info(record, room)

    def _on_room_info(self, record, js):
        # RoomInfo: solo el de la mesa sentada. El roomid del
        # registro debe ser None (no se sabe de qué mesa viene)
        # o igual al roomid sentado (entrada o gameid); si es
        # otra mesa se descarta (vivo 2026-12-03: la invitación
        # CallGameBRC a otra mesa envenenaba room_info). Cuando
        # aún no se conoce ninguna mesa (inicio de sesión), el
        # primer RoomInfo se acepta como antes (camino clásico).
        rid = _code_int(js.get("roomid"))
        sentado = self._roomid_sentado()
        if rid is not None and sentado is not None and rid != sentado:
            self._warn("RoomInfo de otra mesa (roomid %s, mesa "
                       "sentada %s): no se usa para variante/ciegas"
                       % (rid, sentado))
            self._skip(record, "RoomInfo de otra mesa (roomid %s, "
                       "mesa sentada %s)" % (rid, sentado))
            return
        self.room_info = js
        self._ensure_snapshot(force=False)

    def _on_table_status(self, record, js):
        if record.packet_id_short == "TableStatusBroadcast" \
                and isinstance(js.get("info"), dict):
            js = js["info"]
        first = self.table_status is None
        self.table_status = js
        gameid = _as_id(js.get("gameid"))
        if gameid:
            # Sobrescribe: cada TableStatus describe la mano actual.
            self.hand_id_candidates["table"] = gameid
        if not first and self.snapshot_sent:
            # Actualización de asientos entre manos: se guarda en caché
            # (el snapshot es seq=1 y no se reemite en mitad de sesión).
            self._warn("TableStatus posterior al snapshot: asientos "
                       "actualizados en caché, sin resync (snapshot es "
                       "seq=1 y solo se emite una vez)")
        # El roster TAMBIÉN se siembra desde TableStatus (ronda 8,
        # 2026-12-06; candidato E-2 de la resistencia final 2): el
        # TableStatus trae el elenco completo y vigente (seatid +
        # player.uid por asiento) y llega entre manos, pero hasta
        # hoy solo actualizaba la caché. Tras un INTERCAMBIO de
        # asientos sin SitDownBRC ni currentProfit en WinnerRSP
        # (la sesión DB de la resistencia: ni un SitDown en 70
        # manos y la sala no manda currentProfit), el roster
        # quedaba con el mapeo del arranque: _build_seats_pista
        # seguía marcando al héroe y a los rivales en el asiento
        # viejo, el resync no detectaba cambio de identidad (su
        # clave es seat/kind/stack) y ningún snapshot permutado
        # llegaba al hub — la foto del panel conservaba la
        # etiqueta de asiento original, con las cartas y los
        # nombres cruzados de la misma manera. Sembrar aquí (la
        # misma función de SitDownBRC y WinnerRSP, que ya descarta
        # la entrada vieja cuando un asiento cambia de uid)
        # mantiene el roster al día: el resync existente detecta
        # el cruce y reemite, y la rama de permutación del hub
        # (ronda 6) reasienta el resto en cadena.
        for s in js.get("seat") or []:
            if not isinstance(s, dict) or s.get("isEmpty"):
                continue
            seatid = _as_int(s.get("seatid"))
            player = s.get("player") or {}
            uid = _as_int(player.get("uid"))
            if seatid is None or uid is None:
                continue
            chips = s.get("handChips")
            if chips is None:
                chips = s.get("destopChips")
            self._siembra_roster(seatid, uid,
                                 name=player.get("name"),
                                 chips=chips)
        # Cartas del héroe visibles en su asiento (respaldo si no llega
        # HandCardRSP): solo si isSeeCard y hay códigos no nulos.
        if self.pending_hero_cards is None:
            for s in js.get("seat") or []:
                if not isinstance(s, dict):
                    continue
                player = s.get("player") or {}
                if self.hero_uid is not None \
                        and player.get("uid") == self.hero_uid \
                        and s.get("isSeeCard"):
                    codes = [c for c in
                             (_code_int(s.get(k)) for k in CARD_INT_KEYS)
                             if c is not None and c != 0]
                    if len(codes) >= 2:
                        self.pending_hero_cards = codes
        self._ensure_snapshot(force=False)

    def _resync_snapshot(self):
        """Reemite el snapshot con los stacks VIVOS de la mesa.

        Cada mano trae su DealerInfoRSP.startInfo con las fichas
        registradas de CADA asiento sentado: esos stacks son la
        verdad, y la cuenta viva del cerebro se desfaza (vivo
        2026-12-03, mesa roomid 15084276, mano #496: el asiento 6
        del contrato marcaba 0 vivo mientras la mesa decía 37 — el
        hand_start se rechazó con ASIENTO_SIN_FICHAS y la mesa se
        paró). Causa del desfase: ChipsBackBRC se descartaba sin
        contar las fichas devueltas (ver _on_chips_back), así que
        un stack que la mesa devolvía quedaba en 0 en el cerebro.

        Solo entre manos (sin mano activa) y solo para la mesa del
        snapshot emitido. Se reemite si algo cambió (stacks,
        asientos o kind) O si hay una mano atorada
        (``_mano_atorada``): en ese caso el snapshot sin mano es
        lo que resetea la sesión del receptor y destraba la mesa,
        aunque los stacks sean idénticos — sin esto el ciclo no se
        rompe (vivo 2026-12-03: todo rechazado, los stacks del
        cerebro no cambiaron y el resync nunca reemitía). Un cambio
        SOLO de nombre no reemite — los nombres vienen de fuentes
        distintas según la vía (TableStatus trae los reales, el
        roster trae «seatN» cuando no conoce el nombre) y reemitir
        por eso degradaba el snapshot (perdía los nombres reales)
        y duplicaba el snapshot tras un reinicio con estado
        restaurado (persistencia de mesas).

        Un asiento que estaba en el snapshot anterior y NO aparece
        en start_info queda en 0 (vivo, mesa doble, mano #324: el
        asiento con 0 fichas no sale en start_info): no recibe
        cartas esa mano, se salta en el orden de turnos y se
        reevalúa en la mano siguiente por si recompró (Hugo,
        2026-12-03). SALVO que se haya LEVANTADO de la mesa
        (StandUpBRC / OtherLeaveRoomBRC, ver
        ``_asientos_levantados``): ese asiento NO se repone en 0,
        se cae del snapshot y la mano siguiente se arma sin él —
        si se repusiera, la mano nueva lo traería sentado y el
        resync siguiente lo seguiría arrastrando. Tampoco se
        repone un asiento del que no queda rastro de seguir
        sentado (fuera del roster): un asiento sentado de verdad
        siempre deja rastro (SitDownBRC o current_profit de
        WinnerRSP); el que solo vive en el snapshot anterior es
        un fantasma de arranque en frío que vuelve a entrar por
        start_info si lo reparten.
        """
        if not self.snapshot_sent or self.hand_active:
            return False
        dealer = self.dealer_info or {}
        start_info = dealer.get("startInfo")
        if not isinstance(start_info, list) or not start_info:
            return False
        roomid = self._roomid_confirmado()
        if roomid is None or roomid != self.snapshot_roomid:
            return False
        fresh = self._build_seats_pista(start_info)
        fresh_by_seat = {s["seat"]: s for s in fresh}
        # Un levantado que vuelve a aparecer en start_info está de
        # vuelta en la mesa (recompró y lo reparten): deja de ser
        # un levantado aunque todavía no se haya reemitido nada.
        self._asientos_levantados -= set(fresh_by_seat)
        seats = list(fresh)
        for prev in self.snapshot_seats:
            if prev["seat"] not in fresh_by_seat:
                if prev["seat"] in self._asientos_levantados:
                    continue
                if (prev["seat"] - 1) not in self._roster:
                    continue
                seats.append({**prev, "stack": 0})
        seats.sort(key=lambda s: s["seat"])
        # Nombres (vivo 2026-12-03, mesa 6): el resync construye
        # los asientos desde start_info + roster, y si el roster no
        # trae el nombre pone el placeholder «seatN». Pero el
        # snapshot anterior trae los nombres REALES (TableStatus):
        # si se reemite con placeholders, la unión no lo reconoce
        # como crecimiento (los nombres no coinciden) y lo rechaza
        # como discrepancia — el roster queda rancio y las acciones
        # del asiento nuevo se rechazan (ASIENTO_INVALIDO). El
        # placeholder hereda el nombre real anterior del mismo
        # asiento (si el jugador cambió de verdad, el roster trae
        # su nombre real y no es placeholder).
        prev_by_seat = {s["seat"]: s for s in self.snapshot_seats}
        for s in seats:
            if s["name"] == "seat%s" % s["seat"]:
                prev = prev_by_seat.get(s["seat"])
                if prev is not None and prev.get("name") \
                        and prev["name"] != "seat%s" % s["seat"]:
                    s["name"] = prev["name"]
        heroes = [s for s in seats if s["kind"] == "yo"]
        if len(heroes) != 1:
            return False

        def _clave(s):
            # Solo asiento/kind/stack: el nombre no decide (ver
            # arriba): dos vías distintas lo traen de fuentes
            # distintas y compararlo reemitía sin necesidad.
            return (s["seat"], s["kind"], s["stack"])

        changed = [_clave(s) for s in seats] != \
            [_clave(s) for s in self.snapshot_seats]
        if not changed and not self._mano_atorada \
                and not self._nivel_cambiado:
            return False
        if self._nivel_cambiado:
            # Cambio de nivel del torneo: las ciegas suben. La
            # ciega chica vigente es la de BlindStatusBRC
            # (cur_blind); si no llegó, la de la mano en curso.
            # Sin actualizar aquí el descriptor, el receptor
            # seguiría con las ciegas del nivel viejo (la
            # corrección A-108 exige bb estrictamente mayor).
            sb_nuevo, bb_nuevo = self._ciegas_nivel()
            if sb_nuevo is not None and bb_nuevo is not None:
                self.snapshot_descriptor["sb"] = sb_nuevo
                self.snapshot_descriptor["bb"] = bb_nuevo
        if isinstance(self.snapshot_descriptor, dict) \
                and self.snapshot_descriptor.get("format") == "torneo":
            bloque = self._bloque_torneo(
                self.snapshot_descriptor, self.snapshot_num_seats)
            if bloque is not None:
                self.snapshot_descriptor["tournament"] = bloque
        tid = _code_int((self.table_status or {}).get("tid"))
        ok = self._emit(build_snapshot_event, seats=seats,
                        descriptor=self.snapshot_descriptor, hand=None,
                        table_key=roomid, tid=tid,
                        num_seats=self.snapshot_num_seats)
        if not ok:
            return False
        self._mano_atorada = False
        self._nivel_cambiado = False
        self.snapshot_seats = seats
        # Los levantados que el snapshot reemitido ya no trae quedan
        # consumidos: la mano siguiente ya se arma sin ellos. Si la
        # reemisión falló (return de arriba), el conjunto se
        # conserva y el próximo resync lo vuelve a intentar.
        self._asientos_levantados &= {s["seat"] for s in seats}
        self.hero_seat = heroes[0]["seat"]
        self.stacks = {s["seat"]: s["stack"] for s in seats}
        # Persistencia: los stacks resincronizados ya están
        # fijados; se guardan ya.
        self._guardar_estado(forzar=True)
        return True

    def _force_close_local_hand(self, reason):
        """Cierra la mano en curso del lado del traductor SIN emitir
        hand_end: la mano terminó en la realidad (llegó el
        DealerInfoRSP de la siguiente, o un hand_start de mano
        nueva) pero nunca llegó su WinnerRSP. El receptor se
        resincroniza con el snapshot que se reemite después (marca
        de mano atorada): un snapshot sin mano resetea su sesión.
        NO toca hand_id_candidates (el gameid de la mano nueva ya
        está ahí) ni pending_bomb (es de la mano que se abre)."""
        self._log_once(
            "mano_cerrada_local_%s" % self.hand_id,
            "CC ingest: mano %s cerrada localmente sin WinnerRSP "
            "(%s)" % (self.hand_id, reason))
        self.hand_active = False
        self.hand_id = None
        self.streets_emitted = set()
        self.street_totals = {}
        self.pending_hero_cards = None
        self.hero_cards_sent = False
        self.pending_hero_actions = []
        self._codec_pending_seen.clear()
        # Las mostradas de ESTA mano tampoco sobreviven al cierre
        # local: sin WinnerRSP no hay hand_end que las lleve, y
        # dejarlas las pegaría a la mano siguiente (etapa 1.5).
        self._shown_cards = {}
        self._mano_atorada = True
        # La línea base del board y el board parcial son DE ESTA
        # mano: sin limpiarlos, las cartas de la mano anterior
        # contaminan el diff de la siguiente (un flop que comparte
        # una carta con el board anterior se rechazaba como
        # inconsistente). La foto de la mano también se limpia.
        self.seen_board = []
        self.seen_second_board = []
        self._board_parcial = {}
        self._button = None
        self._folded = set()
        self._hero_cards = None

    def _on_dealer_info(self, record, js):
        self.dealer_info = js
        gameid = _as_id(js.get("gameid"))
        if gameid:
            # Sobrescribe: cada DealerInfoRSP abre SU mano.
            self.hand_id_candidates["dealer"] = gameid
            # El gameid incrusta el roomid en su 2º segmento
            # ("261202103924-15070724-0000152-1"): candidato a
            # huella de la mesa, que solo vale corroborado por
            # RoundHint o WaitList (ver _roomid_confirmado).
            self._roomid_gameid = self._roomid_de_gameid(gameid)
            # Mano anterior sin WinnerRSP: si hay una mano en curso
            # con OTRO gameid, la anterior terminó en la realidad
            # (una mano nueva no empieza con la anterior jugándose).
            # Se cierra localmente y se marca atorada para que el
            # resync de abajo reemita el snapshot aunque nada haya
            # cambiado y el receptor resetee su mano.
            if self.hand_active and self.hand_id is not None \
                    and gameid != self.hand_id:
                self._force_close_local_hand(
                    "DealerInfoRSP de mano nueva sin WinnerRSP previo")
            # Cambio de mesa por gameid (vivo 2026-12-04, mesas
            # 17/18, roomid 15176997): el jugador cambió de mesa
            # sin EnterRoomRSP y el traductor seguía con la
            # variante de la mesa vieja (PLO6_DB) para la mesa
            # nueva (PLO5): sus eventos se rechazaban con
            # NUMERO_CARTAS y la mano se partía en dos mesas (la
            # misma hand_id en mesa 17 y mesa 18). El roomid del
            # gameid es la mesa donde se reparte ESTA mano; si
            # difiere del snapshot en curso y no hay mano activa
            # (la anterior ya se cerró arriba), se resetea el
            # estado de mesa (variante, RoomInfo, descriptor) para
            # re-detectar la mesa nueva. _reset_mesa limpia
            # dealer_info, _roomid_gameid y hand_id_candidates,
            # así que se restauran después (son de ESTA mano).
            nuevo = self._roomid_gameid
            if nuevo is not None and self.snapshot_sent \
                    and self.snapshot_roomid is not None \
                    and nuevo != self.snapshot_roomid \
                    and not self.hand_active:
                self._reset_mesa(nuevo)
                self.dealer_info = js
                self.hand_id_candidates["dealer"] = gameid
                self._roomid_gameid = nuevo
        self._ensure_snapshot(force=True)
        # Resync por mano: los stacks registrados de la mesa son
        # la verdad; si cambiaron (rebuy, fichas devueltas, asiento
        # que quedó en 0), la sesión se reconstruye con ellos ANTES
        # de abrir la mano. Sin esto, la cuenta viva desfazada
        # bloqueaba la mesa (vivo 2026-12-03, ASIENTO_SIN_FICHAS).
        self._resync_snapshot()
        self._start_hand(record)

    def _hand_id(self):
        """hand_id candidato (no confirmado, informe PPP-focus §4.2)."""
        for key in ("dealer", "table", "hands_info"):
            value = self.hand_id_candidates.get(key)
            if value:
                return value
        return None

    def _fuente_candidato(self, hand_id):
        """Qué candidato trajo este hand_id («dealer», «table» o
        «hands_info»), o «?» si ya no está en el dict. Es la
        procedencia que faltó en vivo el 2026-12-08: ningún
        registro decía de dónde había salido el gameid rancio
        712-9 que el traductor de jugador3 intentó abrir."""
        for key in ("dealer", "table", "hands_info"):
            if self.hand_id_candidates.get(key) == hand_id:
                return key
        return "?"

    def _start_hand(self, record):
        """Emite hand_start desde DealerInfoRSP (o lo deja pendiente)."""
        if not self.snapshot_sent:
            self._skip(record, "hand_start sin snapshot previo "
                       "(RoomInfo/TableStatus ausentes o retenidos)")
            return
        hand_id = self._hand_id()
        if not hand_id:
            self._skip(record, "hand_start sin hand_id: ni "
                       "DealerInfoRSP.gameid ni TableStatus.gameid ni "
                       "HandsInfo.id (candidato no confirmado)")
            return
        # Guarda de época EN ORIGEN (caza de la desincronización
        # de jugador3, vivo 2026-12-08 mesa 24): tras un cambio de
        # mesa de torneo su traductor emitió un hand_start con el
        # gameid de una mano ~300 manos vieja (712-9) que un
        # candidato rancio (historial) aún guardaba; el receptor
        # lo rechazó MANO_RETROCEDIDA, pero la emisión en sí ya es
        # el síntoma: un candidato nunca debe poder reabrir una
        # mano pasada. Si el gameid elegido es de ESTA sala y su
        # nº de mano es menor que el de una mano ya abierta aquí,
        # no se emite: se registra el descarte con la procedencia
        # completa (qué candidato lo trajo) y se espera al tráfico
        # vivo (DealerInfoRSP/TableStatus de la mano real).
        seq_elegido = self._seq_de_gameid(hand_id)
        sala_elegida = self._roomid_de_gameid(hand_id)
        if seq_elegido is not None and sala_elegida is not None \
                and self._seq_max_mano_sala is not None \
                and seq_elegido < self._seq_max_mano_sala \
                and sala_elegida == self._roomid_confirmado():
            self._log_once(
                "hand_start_retrocedido_%s" % hand_id,
                "CC ingest: hand_start RETROCEDIDO en origen de %s: "
                "%s (seq %s < %s ya abierto en la sala %s); "
                "candidatos: %s — no se emite"
                % (self.device_id, hand_id, seq_elegido,
                   self._seq_max_mano_sala, sala_elegida,
                   dict(self.hand_id_candidates)))
            self._register_untranslated({
                "packet_id": record.packet_id_short,
                "direction": record.direction,
                "line_no": record.line_no,
                "reason": "hand_start retrocedido en origen: %s "
                          "(seq %s < %s ya abierto); candidato "
                          "ganador «%s», candidatos %s"
                          % (hand_id, seq_elegido,
                             self._seq_max_mano_sala,
                             self._fuente_candidato(hand_id),
                             dict(self.hand_id_candidates))})
            self._incidente(
                "MANO_RETROCEDIDA_EN_ORIGEN",
                "hand_start no emitido: %s es una mano pasada "
                "(seq %s < %s ya abierto en la sala); candidato "
                "ganador «%s»"
                % (hand_id, seq_elegido, self._seq_max_mano_sala,
                   self._fuente_candidato(hand_id)))
            return
        if self.hand_active:
            if hand_id == self.hand_id:
                self._skip(record, "hand_start sin hand_end previo de la mano "
                           "anterior (se descarta)")
                return
            # Mano nueva con la anterior aún abierta (sin WinnerRSP):
            # la anterior terminó en la realidad. Se cierra local y
            # se resincroniza para que el receptor resetee su mano
            # antes de abrir la nueva.
            self._force_close_local_hand(
                "hand_start de mano nueva sin cierre previo")
            self._resync_snapshot()
        # Se consume el candidato del dealer solo cuando la mano va
        # a abrirse (button ya resuelto): si falta el button, el
        # candidato se conserva para el siguiente intento
        # (RoundStartBRC / RoundHint); si se consumiera antes, la
        # mano quedaría sin hand_id en el reintento.
        dealer = self.dealer_info or {}
        table = self.table_status or {}
        # dealer/dIdx son índices de asiento 0-based (verificado en
        # vivo: DealerInfoRSP.dealer rota 0..5; small_blind y
        # big_blind son los asientos de las ciegas — normalmente
        # dealer+1 y dealer+2, pero saltan asientos vacíos;
        # TableStatus.dIdx es el mismo concepto); el contrato
        # numera el botón 1..9 como los asientos. El botón y las
        # ciegas se toman SIEMPRE de aquí (DealerInfoRSP explícito),
        # NUNCA se calculan contando asientos en orden: un jugador
        # en espera del botón (Hugo, vivo 2026-12-03, mano #361)
        # rompe la secuencia — está sentado después del botón, sin
        # fichas ni cartas, y el siguiente asiento no es la SB.
        button = _asiento_contrato(dealer.get("dealer"))
        if button is None:
            button = _asiento_contrato(table.get("dIdx"))
        if button is None:
            if record.packet_id_short == "DealerInfoRSP" \
                    and "dealer" not in dealer:
                # Parcial: cada mano trae DOS DealerInfoRSP (vivo
                # 2026-12-02/03, 37/37 manos): el primero sin
                # dealer (solo gameid + start_info) y el segundo
                # completo justo después. No es un fallo: se
                # reintenta con el completo (o el RoundStartBRC).
                self._skip(record, "hand_start sin button todavía: "
                           "DealerInfoRSP parcial sin campo dealer "
                           "(el completo llega después)")
            else:
                self._skip(record, "hand_start sin button: ni "
                           "DealerInfoRSP.dealer ni TableStatus.dIdx")
            return
        self.hand_id_candidates.pop("dealer", None)
        kind, _origen = resolve_hand_kind(
            self.pending_hand_kind,
            self.snapshot_descriptor.get("special_hands"))
        self.pending_hand_kind = None
        # Repartidos de ESTA mano (2026-12-03, mesa 6 mano 22): el
        # DealerInfoRSP COMPLETO trae en start_info quiénes fueron
        # repartidos (is_in_game=true). Un jugador que se sienta en
        # medio de la mano y todavía no juega (sentado después del
        # botón, esperando a que pase) NO está repartido: tiene
        # fichas > 0 y está sentado, pero no recibe cartas ni turno.
        # Sin esta lista, el cerebro lo contaba como en la mano y
        # esperaba su turno, rechazando a los demás (FUERA_DE_TURNO).
        dealt = None
        start_info = dealer.get("startInfo")
        if isinstance(start_info, list):
            dealt = sorted(
                _asiento_contrato(s.get("seatid"))
                for s in start_info
                if isinstance(s, dict) and s.get("isInGame")
                and _asiento_contrato(s.get("seatid")) is not None)
        ok = self._emit(build_hand_start_event, hand_id=hand_id,
                        button=button, hand_kind=kind, dealt=dealt)
        if not ok:
            return
        self.hand_active = True
        self.hand_id = hand_id
        # Procedencia del hand_start (instrumentación de la caza
        # 2026-12-08): una línea por mano con el candidato ganador
        # y el dict completo — la próxima vez que un hand_id
        # rancio llegue hasta aquí, el journal dirá de dónde
        # salió sin reconstruir paquetes. Y la guarda de época
        # aprende el seq de la mano recién abierta.
        self._log_once(
            "hand_start_%s" % hand_id,
            "CC ingest: hand_start %s de %s desde el candidato "
            "«%s» (candidatos: %s)"
            % (hand_id, self.device_id,
               self._fuente_candidato(hand_id),
               dict(self.hand_id_candidates)))
        if seq_elegido is not None and sala_elegida is not None \
                and sala_elegida == self._roomid_confirmado():
            if self._seq_max_mano_sala is None \
                    or seq_elegido > self._seq_max_mano_sala:
                self._seq_max_mano_sala = seq_elegido
        self.streets_emitted = set()
        self.street_totals = {}
        self._mano_atorada = False
        # Foto de la mano (ver _mano_para_snapshot): el botón y
        # los foldeados/cartas se siguen desde aquí; el board
        # parcial de la mano anterior no vale para esta.
        self._button = button
        self._folded = set()
        self._hero_cards = None
        # La bandera de cartas emitidas TAMBIÉN es de ESTA mano:
        # sin resetearla, una mano anterior que dejó hero_cards_sent
        # en True (hand_start rechazado y mano nunca cerrada
        # limpiamente, vivo 2026-12-03 mesa 6 mano 259/260) hace
        # que el HandCardRSP de la mano nueva se descarte como
        # duplicado y el cerebro juegue con las cartas obsoletas
        # de la anterior (en la 260 foldeó un trío mayor en el
        # turn con las cartas de la 259).
        self.hero_cards_sent = False
        self._board_parcial = {}
        # Acciones pre-mano retenidas (posteos que llegaron antes de
        # que se abriera la mano): se reemiten ahora, en orden, para
        # que el orden de turnos no quede desfasado.
        self._replay_prehand_actions(record)
        # Persistencia: la mano ya está abierta; se guarda ya (con
        # su hand_id, para diagnóstico: al restaurar nunca se
        # reabre como mano en curso).
        self._guardar_estado(forzar=True)
        # Mano bomba: sus cartas y posteos retenidos se emiten ahora.
        if self.pending_bomb is not None:
            self._emite_bomba_retenida(record)
        elif self.pending_hero_cards is not None:
            self._emit_hero_cards(record)

    def _emite_bomba_retenida(self, record):
        """Emite las cartas y posteos retenidos de la bomba.

        La bomba llega ~11 ms DESPUÉS del DealerInfoRSP: si la
        mano ya se abrió (camino común), el _start_hand que
        consumiría la bomba ya pasó y sus cartas quedarían
        retenidas hasta la mano SIGUIENTE (donde saldrían como
        cartas de ESA mano: erróneas). En mesa bomba sin
        HandCardRSP (la doble 15101584: HandCardRSP = 0 en toda la
        captura), la bomba es la ÚNICA fuente de cartas del héroe:
        sin esto la mesa nunca recibe hero_cards y el cerebro no
        aconseja. Si las cartas ya se enviaron (llegó HandCardRSP
        antes), no se reemiten."""
        if self.pending_bomb is None:
            return
        bomb = self.pending_bomb
        self.pending_bomb = None
        handcard = bomb.get("handcard") or {}
        codes = [c for c in
                 (_code_int(handcard.get(k)) for k in CARD_INT_KEYS)
                 if c is not None and c != 0]
        if codes:
            self.pending_hero_cards = codes
            self._emit_hero_cards(record)
        for act in bomb.get("actions") or []:
            if isinstance(act, dict):
                self._emit_action(record, act)

    def _emit_hero_cards(self, record):
        """Emite hero_cards desde los códigos int retenidos (o los
        retiene)."""
        codes = self.pending_hero_cards
        if codes is None:
            return False
        if self.hero_cards_sent:
            self.pending_hero_cards = None
            return True
        cards = self.codec.translate_list(codes)
        if cards is None:
            self._note_codec_pending("hero_cards")
            self._warn("hero_cards retenidas: codec PPP pendiente "
                       "(códigos %s sin entrada en CC_CARD_MAP)"
                       % (codes,))
            return False
        if not self.hand_active:
            return False
        ok = self._emit(build_hero_cards_event, hand_id=self.hand_id,
                        cards=cards)
        if not ok:
            return False
        self.pending_hero_cards = None
        self.hero_cards_sent = True
        # Se retienen las cartas ya emitidas: el snapshot de
        # promoción a doble board las necesita en su bloque hand
        # (known_cards) para conservar la mano en el receptor.
        self._hero_cards = list(cards)
        self._flush_hero_actions(record)
        return True

    def _flush_hero_actions(self, record):
        """Emite las acciones del héroe retenidas, en orden."""
        held, self.pending_hero_actions = self.pending_hero_actions, []
        for seat, action, amount, added in held:
            if self._emit(build_action_event, hand_id=self.hand_id,
                          seat=seat, action=action, amount=amount):
                self._note_amount(seat, action, amount, added)

    def _on_hand_card(self, record, js):
        if not js.get("canViewHand", True):
            self._skip(record, "HandCardRSP con canViewHand=false "
                       "(cartas del héroe no visibles)")
            return
        codes = [c for c in (_code_int(js.get(k)) for k in CARD_INT_KEYS)
                 if c is not None and c != 0]
        if len(codes) < 2:
            self._skip(record, "HandCardRSP sin cartas (card1..card6 "
                       "vacíos o en 0)")
            return
        if not self.hand_active:
            # Llegó antes que hand_start: se retiene para la mano.
            self.pending_hero_cards = codes
            return
        if self.hero_cards_sent:
            self._skip(record, "HandCardRSP duplicado (hero_cards ya "
                       "emitidas en esta mano)")
            return
        self.pending_hero_cards = codes
        self._emit_hero_cards(record)

    def _mano_para_snapshot(self):
        """Bloque hand para el snapshot de promoción a doble board
        (o None si la foto no se puede reconstruir).

        Solo es fiel si aún no se emitió ninguna calle (la
        promoción llega con el flop, el caso vivo): la mano está en
        preflop, boards vacíos, el bote es la suma de las apuestas
        de la calle y hand_bet == street_bet (aún no hay calles
        anteriores que barrer). El botón, los foldeados y las
        cartas del héroe se siguen en el traductor (ver
        _start_hand/_note_amount/_emit_hero_cards). Si ya avanzó
        alguna calle, la foto no se reconstruye (los botes de
        calles anteriores y las inversiones por calle no se siguen)
        y se devuelve None: el snapshot se reemite sin mano y la
        mano en curso se cierra en el receptor (la siguiente abre
        limpia)."""
        if not self.hand_active or self.hand_id is None:
            return None
        if self.streets_emitted:
            return None
        if self._button is None:
            return None
        seats_state = []
        for s in self.snapshot_seats:
            seat = s["seat"]
            apostado = self.street_totals.get(seat, 0)
            seats_state.append({
                "seat": seat,
                "stack": self.stacks.get(seat, s["stack"]),
                "street_bet": apostado,
                "hand_bet": apostado,
                "folded": seat in self._folded,
            })
        hand = {
            "hand_id": self.hand_id,
            "button": self._button,
            "street": "preflop",
            "boards": [[], []],
            "pot_carried": 0,
            "current_bet": max(self.street_totals.values(), default=0),
            "turn_seat": None,
            "seats_state": seats_state,
        }
        if self.hero_cards_sent and self._hero_cards:
            hand["known_cards"] = {
                str(self.hero_seat): list(self._hero_cards)}
        return hand

    def _promover_doble_board(self, record):
        """Re-emite el snapshot como *_DB al detectar el segundo
        board en juego.

        La mesa se declaró sencilla (sin additionalBoard en la
        entrada, o sin EnterRoomRSP fresco tras un reinicio) pero
        el tráfico trae second_board: es doble board y se enruta
        al cerebro de doble board. El snapshot re-emitido lleva la
        variante _DB y, si la mano aún no avanzó de calle, el
        bloque hand que la conserva en el receptor (ver
        _mano_para_snapshot). Devuelve True si el receptor aceptó
        la promoción (la variante queda fijada y los snapshots
        siguientes ya declaran _DB); False si la rechazó (el board
        de 2 no se emite: el receptor lo rechazaría con
        NUMERO_CARTAS)."""
        base = str(self.snapshot_descriptor.get("variant") or "")
        if base.endswith("_DB"):
            return True
        if base not in ("PLO5", "PLO6"):
            return False
        descriptor = dict(self.snapshot_descriptor)
        descriptor["variant"] = base + "_DB"
        descriptor["boards"] = 2
        seats = []
        for s in self.snapshot_seats:
            row = dict(s)
            if s["seat"] in self.stacks:
                row["stack"] = self.stacks[s["seat"]]
            seats.append(row)
        hand = self._mano_para_snapshot()
        try:
            ok = self._emit(build_snapshot_event, seats=seats,
                            descriptor=descriptor, hand=hand,
                            table_key=self.snapshot_roomid,
                            tid=_code_int(
                                (self.table_status or {}).get("tid")),
                            num_seats=self.snapshot_num_seats)
        except IngestError as exc:
            self._warn("promoción a doble board sin construir (%s)" % exc)
            return False
        if not ok:
            self._warn("promoción a doble board rechazada por el receptor "
                       "(la mesa sigue %s)" % base)
            return False
        self.snapshot_descriptor = descriptor
        self.snapshot_seats = seats
        self._marcar_doble_board()
        self._guardar_estado(forzar=True)
        self._log_once(
            "doble_board_en_juego",
            "CC ingest: mesa %s detectada doble board en juego "
            "(second_board): snapshot re-emitido como %s"
            % (self.snapshot_roomid, descriptor["variant"]))
        return True

    def _on_round_start(self, record, js):
        # La ciega chica de PRE_FLOP (cur_blind): ES el monto de la
        # ciega chica en fichas de la mesa (verificado en vivo:
        # jugador1 cur_blind=2 = post SB 2; jugador2 cur_blind=3 =
        # post SB 3; sesión 2026-12-02). Pista para el snapshot
        # por indicios (la grande es el doble).
        stage = js.get("stage")
        if stage == 1 or (isinstance(stage, str)
                          and stage.upper().endswith("PRE_FLOP")):
            cur = _as_int(js.get("curBlind"))
            if cur is not None and cur > 0:
                self._sb_hint = cur
        if not self.hand_active:
            self._ensure_snapshot(force=True)
            if self.snapshot_sent and not self.hand_active \
                    and self._hand_id() is not None:
                # La mesa se identificó tarde (el RoundHint llega
                # después del DealerInfoRSP): la mano se abre ahora,
                # antes de que lleguen acciones sin mano activa.
                self._start_hand(record)
            if not self.hand_active:
                self._skip(record, "RoundStartBRC sin mano activa "
                           "(falta hand_start)")
                return
        street = _stage_to_street(js.get("stage"))
        if street is None:
            # Preflop (stage 1) o complete (stage 5): no hay board nuevo;
            # se actualiza la línea base para el diff, PERO solo con
            # cartas de calles ya emitidas. Un RoundStartBRC de
            # preflop que ya trae el flop (o el board completo en
            # complete) NO debe sembrar la línea base con cartas de
            # una calle que aún no se emitió: eso dejaba el diff del
            # flop en 0 cartas nuevas y el flop se rechazaba como
            # inconsistente (vivo 2026-12-03). Las cartas de la calle
            # que toca las trae su propio RoundStartBRC.
            emitida = self._longitud_emitida()
            if isinstance(js.get("board"), list):
                ints = [c for c in (_code_int(x) for x in js["board"])
                        if c is not None]
                if len(ints) <= emitida:
                    self.seen_board = ints
            if isinstance(js.get("secondBoard"), list):
                ints2 = [c for c in
                         (_code_int(x) for x in js["secondBoard"])
                         if c is not None]
                if len(ints2) <= emitida:
                    self.seen_second_board = ints2
            return
        if street in self.streets_emitted:
            self._skip(record, "board de %s duplicado (calle ya emitida "
                       "en esta mano)" % street)
            return
        board = js.get("board") or []
        second = js.get("secondBoard") or []
        if second and not str(
                self.snapshot_descriptor.get("variant") or ""
                ).endswith("_DB"):
            # La mesa ES doble board en juego (llega second_board)
            # pero el snapshot se declaró sencilla: el RoomInfo de
            # entrada no trajo additionalBoard (o no llegó EnterRoom
            # fresco tras un reinicio). Se detecta por el tráfico y
            # se enruta a _DB con el snapshot re-emitido (ver
            # _promover_doble_board). Un board de 2 en una mesa
            # sencilla mentiría: si la promoción no se acepta, el
            # board se salta con diagnóstico.
            if not self._promover_doble_board(record):
                self._skip(record, "segundo board de %s en mesa "
                           "declarada sencilla y promoción a doble "
                           "board rechazada por el receptor" % street)
                return
        # Calles perdidas: si el flop se perdió pero llega el board
        # del turn (acumulado, o con la línea base de TableStatus),
        # se reconstruye el flop ANTES del turn (ver
        # _emitir_calles_perdidas). Sin el flop, el receptor seguiría
        # en preflop y rechazaría el turn con CALLE_INCORRECTA.
        if street in ("turn", "river"):
            if not self._emitir_calles_perdidas(record, street,
                                                board, second):
                # Sin cartas para reconstruir la calle perdida, la
                # lista de este mensaje queda como línea base para
                # el siguiente intento (no se pierde lo visto).
                self._registrar_visto(board, second)
                perdidas = [c for c in ("flop", "turn")
                            if c != street
                            and c not in self.streets_emitted]
                self._skip(record, "board de %s sin emitir: la calle "
                           "%s perdida sin cartas para reconstruirla "
                           "(el board no las trae)"
                           % (street, " y ".join(perdidas)))
                return
        new1, new2 = self._diff_boards_con_parcial(
            record, street, board, second)
        if new1 is None:
            self._skip(record, "board de %s inconsistente: la lista "
                       "acumulada %s no da %s cartas nuevas frente a lo "
                       "visto" % (street, board, STREET_NEW[street]))
            return
        if not self._emit_board_street(record, street, new1, new2):
            return

    def _registrar_visto(self, board, second):
        """Actualiza la línea base del diff con lo visto en un
        mensaje que no se pudo emitir (calle perdida sin cartas
        para reconstruirla): la lista acumulada manda si es más
        larga que la base; si no, se suman las cartas nuevas."""
        ints = [c for c in (_code_int(x) for x in (board or []))
                if c is not None]
        if len(ints) > len(self.seen_board):
            self.seen_board = ints
        else:
            self.seen_board = self.seen_board + [
                c for c in ints if c not in self.seen_board]
        ints2 = [c for c in (_code_int(x) for x in (second or []))
                 if c is not None]
        if ints2:
            if len(ints2) > len(self.seen_second_board):
                self.seen_second_board = ints2
            else:
                self.seen_second_board = self.seen_second_board + [
                    c for c in ints2 if c not in self.seen_second_board]

    def _cartas_calle_perdida(self, perdida, actual, ints, seen):
        """Cartas de una calle perdida, o None si no se saben.

        Fuentes, en orden: el prefijo de la lista ACUMULADA del
        mensaje actual (el board del turn trae el flop en sus 3
        primeras cartas) y la línea base vista (TableStatus.board
        al entrar, o un board anterior). Solo vale si la fuente
        trae EXACTAMENTE la longitud acumulada de la calle
        perdida: a medias no se inventa nada."""
        cum = STREET_CUMULATIVE[perdida]
        nuevo = STREET_NEW[perdida]
        if len(ints) == STREET_CUMULATIVE[actual]:
            inicio = cum - nuevo
            return list(ints[inicio:cum])
        if len(seen) == cum:
            return list(seen)
        return None

    def _emitir_calles_perdidas(self, record, street, board, second):
        """Emite las calles anteriores a ``street`` que aún no se
        emitieron, si se conocen sus cartas (ver
        _cartas_calle_perdida). Devuelve True si no faltaba ninguna
        o si todas se emitieron; False si alguna no se puede
        reconstruir (el mensaje actual no se emite: el receptor
        seguiría en preflop y lo rechazaría)."""
        faltan = []
        for candidata in ("flop", "turn"):
            if candidata == street:
                break
            if candidata not in self.streets_emitted:
                faltan.append(candidata)
        if not faltan:
            return True
        ints = [c for c in (_code_int(x) for x in (board or []))
                if c is not None]
        ints2 = [c for c in (_code_int(x) for x in (second or []))
                 if c is not None]
        doble = bool(second) or bool(ints2) or str(
            self.snapshot_descriptor.get("variant") or ""
            ).endswith("_DB")
        for perdida in faltan:
            nuevas1 = self._cartas_calle_perdida(
                perdida, street, ints, self.seen_board)
            if nuevas1 is None:
                self._log_once(
                    "calle_perdida_sin_cartas_%s" % perdida,
                    "CC ingest: calle %s perdida sin cartas para "
                    "reconstruirla (el board de %s no las trae)"
                    % (perdida, street))
                return False
            nuevas2 = None
            if doble:
                nuevas2 = self._cartas_calle_perdida(
                    perdida, street, ints2, self.seen_second_board)
                if nuevas2 is None:
                    self._log_once(
                        "calle_perdida_sin_cartas_2_%s" % perdida,
                        "CC ingest: calle %s perdida sin cartas para "
                        "el segundo board (el board de %s no las trae)"
                        % (perdida, street))
                    return False
            if not self._emit_board_street(record, perdida,
                                           nuevas1, nuevas2):
                return False
        return True

    def _diff_boards_con_parcial(self, record, street, board, second):
        """Diff de los boards con el buffer de board partido.

        Un flop partido en dos RoundStartBRC ([F1, F2] y luego
        [F3], o [F1, F2] y luego el acumulado [F1, F2, F3]) no
        tumba la calle: las cartas nuevas del mensaje incompleto
        se guardan y se suman a las del siguiente mensaje de esa
        calle. Devuelve (new1, new2) o (None, None) si ni con el
        buffer cuadran (el mensaje parcial queda guardado para el
        siguiente intento)."""
        ints = [c for c in (_code_int(x) for x in (board or []))
                if c is not None]
        ints2 = [c for c in (_code_int(x) for x in (second or []))
                 if c is not None]
        parcial = self._board_parcial.get(street) or {}
        cand1 = list(parcial.get("board") or []) + [
            c for c in ints if c not in (parcial.get("board") or [])]
        cand2 = list(parcial.get("second") or []) + [
            c for c in ints2 if c not in (parcial.get("second") or [])]
        # El segundo board puede venir solo en el primer mensaje
        # del flop partido: si el buffer ya lo trae, sigue siendo
        # doble board aunque este mensaje no lo traiga.
        tiene_second = bool(second) or bool(ints2) \
            or bool(parcial.get("second"))
        new1 = self._diff_board(cand1, self.seen_board, street)
        new2 = None
        if tiene_second:
            new2 = self._diff_board(cand2, self.seen_second_board, street)
        if new1 is None or (tiene_second and new2 is None):
            # Parcial: guarda lo nuevo que trajo este mensaje
            # (sin duplicar lo ya guardado ni lo ya visto) y
            # espera al siguiente mensaje de la calle.
            nuevos1 = [c for c in ints if c not in self.seen_board
                       and c not in (parcial.get("board") or [])]
            nuevos2 = [c for c in ints2
                       if c not in self.seen_second_board
                       and c not in (parcial.get("second") or [])]
            if nuevos1 or nuevos2:
                self._board_parcial[street] = {
                    "board": list(parcial.get("board") or []) + nuevos1,
                    "second": list(parcial.get("second") or []) + nuevos2,
                }
            return None, None
        self._board_parcial.pop(street, None)
        return new1, new2

    def _emit_board_street(self, record, street, new1, new2):
        """Traduce y emite el board de UNA calle (sencillo o doble).

        Actualiza la línea base, marca la calle emitida y, si el
        board es doble y se aceptó, marca la mesa como doble board
        confirmado. Devuelve True si se emitió (o si el codec lo
        retuvo: la calle se reintentará con el siguiente mensaje);
        False solo si el receptor rechazó el evento. En ese caso
        NO se marca la calle: el siguiente mensaje la reintenta."""
        if new2 is not None:
            cards1 = self.codec.translate_list(new1)
            cards2 = self.codec.translate_list(new2)
            if cards1 is None or cards2 is None:
                self._note_codec_pending("board:" + street)
                self._warn("board de %s retenido: codec PPP pendiente "
                           "(códigos %s/%s sin mapa)"
                           % (street, new1, new2))
                return True
            ok = self._emit(build_board_event, hand_id=self.hand_id,
                            street=street, boards=[cards1, cards2])
        else:
            cards = self.codec.translate_list(new1)
            if cards is None:
                self._note_codec_pending("board:" + street)
                self._warn("board de %s retenido: codec PPP pendiente "
                           "(códigos %s sin mapa)" % (street, new1))
                return True
            ok = self._emit(build_board_event, hand_id=self.hand_id,
                            street=street, cards=cards)
        if not ok:
            return False
        # La línea base avanza con las cartas emitidas (el board
        # acumulado hasta esta calle): el diff de la calle
        # siguiente las descuenta. Sin esto, un board acumulado
        # de la calle siguiente se leería como todo nuevo.
        self.seen_board = self.seen_board + [
            c for c in new1 if c not in self.seen_board]
        if new2 is not None:
            self.seen_second_board = self.seen_second_board + [
                c for c in new2 if c not in self.seen_second_board]
        self.streets_emitted.add(street)
        self.street_totals = {}
        self._board_parcial.pop(street, None)
        if new2 is not None:
            self._marcar_doble_board()
        return True

    def _diff_board(self, board, seen, street):
        """Cartas nuevas de una calle desde la lista acumulada.

        Devuelve la lista de nuevas o None si no cuadran. Si la lista
        acumulada no da el número esperado pero la lista en sí tiene
        exactamente ese número y no comparte cartas con lo visto, se
        trata como lista de solo-nuevas (algunos mensajes traen la
        calle, no el acumulado).

        Aceptación posicional (vivo 2026-12-03, mesa 15084276: el
        flop se rechazaba como inconsistente y el turn llegaba con
        el cerebro aún en preflop): si la lista trae EXACTAMENTE
        la longitud acumulada de la calle (flop 3, turn 4, river
        5), las cartas de la calle son las ÚLTIMAS ``expected`` por
        posición, aunque alguna (o todas) ya estuviera en ``seen``.
        ``seen`` mezcla cartas ya emitidas con cartas solo VISTAS
        en una línea base (TableStatus.board al entrar, o un
        RoundStartBRC de preflop que ya traía el flop): esas cartas
        nunca se emitieron, así que no son duplicadas — son la
        calle que toca. Sin este rescate, una línea base con el
        flop dejaba ``new`` en 0 y el flop se perdía, y con él
        toda la mano (el turn llegaba con CALLE_INCORRECTA).
        """
        expected = STREET_NEW[street]
        ints = [c for c in (_code_int(x) for x in (board or []))
                if c is not None]
        new = [c for c in ints if c not in seen]
        if len(new) == expected:
            return new
        if len(ints) == expected and not set(ints) & set(seen):
            return ints
        if len(ints) == STREET_CUMULATIVE[street]:
            return ints[-expected:]
        return None

    def _longitud_emitida(self):
        """Longitud acumulada del board ya emitido (0/3/4/5)."""
        emitidas = [STREET_CUMULATIVE[s] for s in self.streets_emitted
                    if s in STREET_CUMULATIVE]
        return max(emitidas) if emitidas else 0

    def _on_action_brc(self, record, js):
        # Posteos de ciega: se anotan SIEMPRE (haya mano activa o
        # no): son el monto de cada ciega en fichas de la mesa y la
        # fuente del descriptor del snapshot (ver _ciegas). El
        # posteo de la mano 1 es lo que permite el snapshot de la
        # mano 2 en la vía por indicios.
        tipo = js.get("actionType")
        chips = _as_int(js.get("chips"))
        if chips is not None and chips > 0:
            num = _as_int(tipo)
            if tipo == "ACTION_SB" or num == 8:
                self._sb_post = chips
            elif tipo == "ACTION_BB" or num == 9:
                self._bb_post = chips
        self._emit_action(record, js)

    def _retain_prehand_action(self, record, js):
        """Retiene una acción que llega ANTES de que se abra su mano
        (la primera mano tras un reinicio: el DealerInfoRSP llega
        antes que el RoundHint, el snapshot se retiene y los posteos
        de ciegas llegarían sin mano activa). Se reemiten al abrirse
        la mano; sin ellas el orden de turnos queda desfasado toda
        la mano (vivo 2026-12-03, mano #523: el cerebro esperaba el
        posteo de la SB y la mesa ya iba por el de la BB). Devuelve
        True si la retuvo. Sin mano pendiente (resto de la mano
        cerrada), no retiene nada."""
        pending_id = self._hand_id()
        if pending_id is None or pending_id == self.hand_id:
            return False
        if self.pending_prehand_actions \
                and self._prehand_gameid != pending_id:
            # Acciones de una mano que nunca se abrió: se descartan,
            # la mano pendiente ahora es otra.
            self.pending_prehand_actions = []
        action, _skip_reason = _action_from_type(js.get("actionType"))
        if action is None:
            return False
        seat = _asiento_contrato(js.get("seatid"))
        if seat is None:
            return False
        chips = _as_int(js.get("chips"))
        amount = self._action_amount(seat, action, chips)
        if amount is None and action not in ("fold", "check"):
            return False
        if len(self.pending_prehand_actions) >= 12:
            return False
        self.pending_prehand_actions.append(
            (seat, action, amount, chips if chips is not None else 0))
        self._prehand_gameid = pending_id
        return True

    def _replay_prehand_actions(self, record):
        """Reemite las acciones pre-mano retenidas, en orden, al
        abrirse la mano. Solo las de ESTA mano (mismo gameid); las
        de una mano que nunca se abrió se descartan."""
        if not self.pending_prehand_actions:
            return
        held, self.pending_prehand_actions = \
            self.pending_prehand_actions, []
        gameid = self._prehand_gameid
        self._prehand_gameid = None
        if gameid != self.hand_id:
            return
        for seat, action, amount, added in held:
            # Puerta de hero_cards, igual que en _emit_action: la
            # primera acción del héroe espera a sus cartas.
            if seat == self.hero_seat and not self.hero_cards_sent:
                self.pending_hero_actions.append(
                    (seat, action, amount, added))
                continue
            if self._emit(build_action_event, hand_id=self.hand_id,
                          seat=seat, action=action, amount=amount):
                self._note_amount(seat, action, amount, added)

    def _emit_action(self, record, js):
        """Emite una acción ActionBRC/ActionRD (o la retiene/salta)."""
        if not self.hand_active:
            if self._retain_prehand_action(record, js):
                return
            self._skip(record, "acción sin mano activa (falta hand_start)")
            return
        action, skip_reason = _action_from_type(js.get("actionType"))
        if action is None:
            self._skip(record, skip_reason or "ActionType sin mapeo")
            return
        seat = _asiento_contrato(js.get("seatid"))
        if seat is None:
            self._skip(record, "acción sin seatid")
            return
        chips = _as_int(js.get("chips"))
        amount = self._action_amount(seat, action, chips)
        if amount is None and action not in ("fold", "check"):
            self._skip(record, "acción %s sin chips (monto no "
                       "determinable, no se inventa)" % action)
            return
        # Puerta de hero_cards: la primera acción del héroe espera.
        if seat == self.hero_seat and not self.hero_cards_sent:
            self.pending_hero_actions.append(
                (seat, action, amount,
                 chips if chips is not None else 0))
            return
        if self._emit(build_action_event, hand_id=self.hand_id,
                      seat=seat, action=action, amount=amount):
            self._note_amount(seat, action, amount,
                              chips if chips is not None else 0)
        self._check_hand_chips(record, js, seat, chips)

    def _action_amount(self, seat, action, chips):
        """Monto del contrato desde ActionBRC.chips (lo que AÑADE).

        Suposición documentada (informe PPP-focus §4.4, validada con
        la aritmética de handChips del log de ejemplo): ``chips`` es
        lo que añade la acción. ``call`` = chips; ``bet``/``raise`` =
        total de calle previo + chips; ``post`` = chips.
        """
        if action in ("fold", "check"):
            return None
        if chips is None:
            return None
        if action == "call":
            return chips
        if action in ("bet", "raise"):
            return self.street_totals.get(seat, 0) + chips
        if action == "post":
            return chips
        return chips

    def _note_amount(self, seat, action, amount, added):
        """Actualiza totales de calle y stacks seguidos del traductor.

        ``amount`` es el monto del contrato (en bet/raise, el TOTAL de
        la calle); ``added`` es lo que el asiento pone AHORA (en
        bet/raise, ``chips``): el stack solo baja por lo añadido, no
        por el total de calle.
        """
        if action == "fold":
            # Asientos foldeados: la foto de la mano del snapshot
            # de promoción a doble board los necesita (ver
            # _mano_para_snapshot).
            self._folded.add(seat)
        if action == "call":
            self.street_totals[seat] = self.street_totals.get(seat, 0) \
                + (amount or 0)
        elif action in ("bet", "raise"):
            self.street_totals[seat] = amount
        elif action == "post":
            self.street_totals[seat] = self.street_totals.get(seat, 0) \
                + (amount or 0)
        if added:
            self.stacks[seat] = self.stacks.get(seat, 0) - added

    def _check_hand_chips(self, record, js, seat, chips):
        """Cruce de montos: handChips debe cuadrar con los stacks.

        Si el registro trae ``handChips`` y no coincide con el stack
        seguido (snapshot menos lo añadido), se registra una
        advertencia: la suposición 'chips = lo añadido' podría no
        valer para ese caso. No rompe el flujo.
        """
        hand_chips = _as_int(js.get("handChips"))
        if hand_chips is None or seat not in self.stacks:
            return
        if hand_chips != self.stacks[seat]:
            self._warn("montos: handChips=%s en asiento %s no cuadra con "
                       "el stack seguido %s (chips=%s); la suposición "
                       "'chips = lo añadido' podría no valer aquí (ver "
                       "informe PPP-focus §4.4)"
                       % (hand_chips, seat, self.stacks[seat], chips))

    def _on_action_notify(self, record, js):
        # Notificación de turno (no es una acción): se guarda el
        # callNeedChips por asiento para validar calls, sin emitir.
        seat = _asiento_contrato(js.get("seatid"))
        need = _as_int(js.get("callNeedChips"))
        if seat is not None and need is not None:
            self.call_need[seat] = need
        self._skip(record, "ActionNotifyBRC es notificación de turno "
                   "(callNeedChips/minChipin/maxChipin), no una acción")

    def _on_chips_back(self, record, js):
        """Fichas devueltas al asiento (ChipsBackBRC).

        Muestra viva: {"seatid": 2, "chips": 150} (§2.3: seatid
        int, chips long). No hay evento del contrato para esto, así
        que el registro se descarta con el motivo de siempre
        ("chips_devueltas"), pero las fichas SÍ se acreditan en la
        cuenta propia del traductor (self.stacks): antes se
        descartaba sin contarlas y la cuenta se desfazaba — el
        desfase que paró la mesa roomid 15084276 en vivo
        (2026-12-03, mano #496: un asiento marcaba 0 vivo mientras
        la mesa decía 37). La cuenta propia solo alimenta los
        avisos de _check_hand_chips; los stacks del receptor se
        resincronizan cada mano desde DealerInfoRSP.start_info
        (_resync_snapshot), que es la verdad de la mesa.
        """
        seat = _asiento_contrato(_as_int(js.get("seatid")))
        chips = _as_int(js.get("chips"))
        if seat is not None and chips:
            self.stacks[seat] = self.stacks.get(seat, 0) + chips
            self._estado_sucio = True
        self._skip(record, "ChipsBackBRC: fichas devueltas al "
                   "asiento, sin evento del contrato")

    def _on_winner(self, record, js):
        # El roster se siembra SIEMPRE de este registro, haya mano
        # activa o no: winner[] y current_profit[] traen asiento <->
        # uid de los 6 asientos al cerrar la mano (muestra líneas
        # 136-137: current_profit con seatid/uid/current_profit por
        # asiento, héroe 14070811 en el asiento 0 — decodificado del
        # PacketData, el Json del archivo está truncado por el
        # analizador, no por el tráfico). Es dato de mesa, no de
        # mano: sin él, el snapshot por indicios no cubre nunca el
        # asiento del héroe. Si current_profit falta, no pasa nada.
        for w in (js.get("winner") or js.get("winners") or []):
            if isinstance(w, dict):
                self._siembra_roster(_as_int(w.get("seatid")),
                                     _as_int(w.get("uid")))
        for cp in js.get("currentProfit") or []:
            if isinstance(cp, dict):
                self._siembra_roster(_as_int(cp.get("seatid")),
                                     _as_int(cp.get("uid")))
        if not self.hand_active:
            # La mano terminó sin abrirse (hand_start rechazado o
            # sin llegar): las cartas del héroe retenidas para ella
            # son obsoletas y no deben filtrarse a la mano
            # siguiente. Sin esto, el _start_hand de la mano nueva
            # emite las retenidas como si fueran suyas (vivo
            # 2026-12-03 mesa 6: las de la 259 salieron para la
            # 260) y el HandCardRSP real de la nueva se descarta
            # como duplicado.
            if self.pending_hero_cards is not None:
                # Instrumentación (caza 2026-12-08): que unas
                # cartas mueran aquí SIN dejar rastro fue parte
                # de la desincronización de jugador3 (sus cartas
                # dejaron de fusionarse sin que ningún registro
                # dijera dónde se perdieron). Ahora queda línea.
                self._log_once(
                    "cartas_descartadas_sin_mano_%s"
                    % (tuple(self.pending_hero_cards),),
                    "CC ingest: cartas del héroe retenidas de %s se "
                    "descartan en WinnerRSP sin mano activa local "
                    "(nunca se emitieron como hero_cards)"
                    % self.device_id)
            self.pending_hero_cards = None
            self._skip(record, "WinnerRSP sin mano activa (falta hand_start)")
            return
        winners = []
        for w in (js.get("winner") or js.get("winners") or []):
            if not isinstance(w, dict):
                continue
            seat = _asiento_contrato(w.get("seatid"))
            if seat is not None and seat not in winners:
                winners.append(seat)
        if not winners:
            self._skip(record, "WinnerRSP sin ganadores (winner vacío)")
            return
        # Acciones del héroe retenidas sin cartas: no se envían.
        if self.pending_hero_actions:
            held, self.pending_hero_actions = self.pending_hero_actions, []
            for seat, action, amount, added in held:
                self._register_untranslated({
                    "packet_id": record.packet_id_short,
                    "direction": record.direction,
                    "line_no": record.line_no,
                    "reason": "acción del héroe %s (asiento %s) retenida "
                              "sin hero_cards al cerrar la mano"
                              % (action, seat)})
        # Cartas del héroe retenidas sin codec: se registran aquí.
        if self.pending_hero_cards is not None:
            if not self.hero_cards_sent:
                # Instrumentación (caza 2026-12-08): la mano cierra
                # con las cartas del héroe NUNCA emitidas — la
                # firma exacta de la era -6 de jugador3 (la unión
                # quedó SIN_CARTAS_DEL_HEROE mano tras mano sin
                # que ningún registro dijera dónde se perdieron).
                # Una línea por mano en el journal, siempre.
                self._log_once(
                    "cartas_nunca_emitidas_%s" % self.hand_id,
                    "CC ingest: la mano %s de %s cierra con las "
                    "cartas del héroe retenidas y NUNCA emitidas "
                    "(hero_cards_sent=False): la unión jugó la "
                    "mano sin las cartas de esta pantalla"
                    % (self.hand_id, self.device_id))
            self.pending.append({
                "what": "hero_cards retenidas",
                "codes": list(self.pending_hero_cards),
                "reason": "sin codec para traducirlas al cerrar la mano "
                          "(o HandCardRSP sin mano activa)"})
            self.pending_hero_cards = None
        # Las cartas mostradas del showdown (ShowHandRSP) viajan
        # CON el hand_end hacia el grabador (etapa 1.5): hasta
        # ahora se quedaban en memoria y se perdían. Se consumen
        # aquí — lo no emitido no debe filtrarse a la mano
        # siguiente.
        shown = None
        if self._shown_cards:
            shown = {seat: list(cards)
                     for seat, cards in self._shown_cards.items()}
        ok = self._emit(build_hand_end_event, hand_id=self.hand_id,
                        winners=winners, shown_cards=shown)
        self._shown_cards = {}
        # La mano terminó en la realidad aunque el receptor rechazara
        # el hand_end: se limpia el estado local para no bloquear la
        # mano siguiente (el rechazo ya quedó registrado). Si el
        # receptor lo rechazó, su mano sigue abierta: marca de mano
        # atorada para que el próximo resync reemita el snapshot
        # aunque nada haya cambiado y la destrabe.
        self._mano_atorada = not ok
        self.hand_active = False
        self.hand_id = None
        self.hand_id_candidates = {}
        self.streets_emitted = set()
        self.street_totals = {}
        self.pending_hero_cards = None
        self.hero_cards_sent = False
        self._codec_pending_seen.clear()
        # Como en _force_close_local_hand: la línea base del board
        # y la foto de la mano son de la mano que se cierra.
        self.seen_board = []
        self.seen_second_board = []
        self._board_parcial = {}
        self._button = None
        self._folded = set()
        self._hero_cards = None
        # Persistencia: la mano ya está cerrada; se guarda ya (sin
        # mano activa guardada).
        self._guardar_estado(forzar=True)
        # Cambio de mesa diferido (2026-12-04, mesas 17/18): si el
        # jugador entró a otra mesa con esta mano en curso, el
        # cambio pendiente se ejecuta AHORA que la mano se cerró
        # (el reset limpia la variante vieja; el snapshot nuevo
        # de la mesa nueva se emite con el tráfico que sigue).
        self._ejecutar_cambio_mesa_pendiente()
        return ok

    def _on_bomb_pot_start(self, record, js):
        # Bomba: el anuncio llega ~11 ms DESPUÉS del DealerInfoRSP
        # de la misma mano (vivo 2026-12-02, mesa bomba 15100193:
        # dealer 23:46:11.528, bomb 23:46:11.539), así que cuando
        # _start_hand ya emitió el hand_start de esta mano,
        # pending_hand_kind cae en el hand_start SIGUIENTE. En mesa
        # bomba en todas las manos da igual (todas son bomba desde
        # la segunda); en bomba periódica, la mano bomba sale sin
        # kind y la siguiente sale marcada bomba. Afinarlo
        # exigiría retrasar el hand_start o un evento de enmienda
        # (fuera de este pase). Sus cartas y posteos quedan
        # retenidos (no hay hand_id todavía para abrirla).
        self.pending_hand_kind = "bomba"
        handcard = js.get("handCard") or {}
        actions = [a for a in (js.get("actions") or [])
                   if isinstance(a, dict)]
        self.pending_bomb = {"bombpotTimes": js.get("bombpotTimes"),
                             "handcard": handcard, "actions": actions}
        # La ciega chica de ESTA mano (startBrc.curBlind, en
        # fichas): en mesa bomba no hay posteos SB/BB ni
        # ROUND_PRE_FLOP, así que es el respaldo por mano para las
        # ciegas del snapshot (ver _ciegas). Vivo 2026-12-03, mesa
        # doble 15101584: cur_blind=1 en las 15 manos bomba (SB=1,
        # BB=2; RoomInfo.blind=1 lo confirma).
        start_brc = js.get("startBrc") or {}
        cur_blind = _as_int(start_brc.get("curBlind"))
        if cur_blind is not None and cur_blind > 0:
            self._sb_hint = cur_blind
        # El roomid de la mesa bomba: otra fuente de corroboración
        # del roomid (vivo 2026-12-02/03: 13x 15081102 + 1x
        # 15100193). Llega ~11 ms después del DealerInfoRSP de la
        # misma mano.
        roomid = _code_int(js.get("roomid"))
        if roomid is not None:
            self._roomid_bomba = roomid
        # Si el snapshot se completó con este roomid y la mano ya
        # tiene button, se abre aquí: la mano bomba queda marcada
        # bomba desde el principio (no cae en la siguiente). Si no
        # se puede abrir, no se registra nada: el RoundStartBRC la
        # reintentará. En el camino común (snapshot ya completo en
        # el DealerInfoRSP) la mano ya se abrió con kind normal y
        # este reintento no corre: el desfase de una mano sigue
        # ahí (ver comentario de arriba).
        self._ensure_snapshot(force=True)
        if self.snapshot_sent and not self.hand_active \
                and self._hand_id() is not None \
                and self._button_conocido():
            self._start_hand(record)
        elif self.hand_active:
            # La mano ya se abrió con el DealerInfoRSP (la bomba
            # llega ~11 ms después): las cartas de ESTA bomba se
            # emiten ahora, no en la mano siguiente (ver
            # _emite_bomba_retenida).
            self._emite_bomba_retenida(record)

    def _button_conocido(self):
        """True si hay fuente de button (DealerInfoRSP.dealer o
        TableStatus.dIdx) con un asiento válido del contrato."""
        dealer = self.dealer_info or {}
        table = self.table_status or {}
        return (_asiento_contrato(dealer.get("dealer")) is not None
                or _asiento_contrato(table.get("dIdx")) is not None)

    def _registra_candidato_historial(self, hand_id):
        """Registra el candidato «hands_info» SIN moverlo hacia
        atrás en la misma sala. El código anterior sobrescribía
        con CADA HandsInfo de la lista («la última es la mano más
        reciente», supuesto de orden nunca verificado): si PPP
        devuelve la lista de la más reciente a la más vieja, el
        candidato terminaba siendo la mano MÁS VIEJA de la página
        — el mecanismo que pudo sembrar el gameid rancio 712-9 de
        la desincronización de jugador3 (2026-12-08). Con seqs
        comparables manda el mayor; sin seqs comparables se
        conserva el comportamiento anterior (sobrescribir)."""
        actual = self.hand_id_candidates.get("hands_info")
        if actual:
            seq_nuevo = self._seq_de_gameid(hand_id)
            seq_actual = self._seq_de_gameid(actual)
            if seq_nuevo is not None and seq_actual is not None \
                    and self._roomid_de_gameid(hand_id) == \
                    self._roomid_de_gameid(actual) \
                    and seq_nuevo < seq_actual:
                return
        self.hand_id_candidates["hands_info"] = hand_id

    def _on_hands_info(self, record, js):
        # Historial de manos: registra el candidato a hand_id y, solo
        # si la mano es la activa y alguna calle aún no se emitió,
        # emite su board desde CRoundRD.card (cartas nuevas por calle).
        hand_id = _as_id(js.get("id"))
        if hand_id:
            # Registra sin retroceder (ver
            # _registra_candidato_historial).
            self._registra_candidato_historial(hand_id)
            # El id es un gameid: su roomid corrobora la mesa
            # (ver _roomid_confirmado). El historial es de manos
            # pasadas, pero es de LA mesa sentada.
            rid = self._roomid_de_gameid(hand_id)
            if rid is not None:
                self._roomid_historial = rid
        if not self.hand_active or hand_id != self.hand_id:
            self._skip(record, "HandsInfo es historial (no en vivo); "
                       "solo registra el candidato a hand_id")
            return
        if not self._emit_hands_info_boards(record, js):
            self._skip(record, "HandsInfo sin calles nuevas que emitir "
                       "(ya emitidas en vivo o sin codec)")

    def _on_hands_info_rsp(self, record, js):
        """HandsInfoRSP: la respuesta que trae la lista de manos
        (``HandsInfoRSP.info`` es List<HandsInfo>, verificado,
        informe PPP-focus §4.2).

        Cada HandsInfo de la lista registra su id como candidato a
        hand_id SIN retroceder (manda el seq mayor de la lista: el
        orden de la lista nunca se verificó — ver
        _registra_candidato_historial); solo la mano activa emite
        sus boards desde kRound, igual que HandsInfo.
        """
        infos = [i for i in (js.get("info") or [])
                 if isinstance(i, dict)]
        if not infos:
            self._skip(record, "HandsInfoRSP sin manos (info vacío)")
            return
        for info in infos:
            hand_id = _as_str(info.get("id"))
            if hand_id:
                # Registra sin retroceder: con la lista en
                # cualquier orden, el candidato queda en la mano
                # de seq MAYOR (ver _registra_candidato_historial;
                # antes cada entrada sobrescribía y mandaba la
                # última de la lista).
                self._registra_candidato_historial(hand_id)
                # El id es un gameid: su roomid corrobora la mesa
                # (ver _roomid_confirmado).
                rid = self._roomid_de_gameid(hand_id)
                if rid is not None:
                    self._roomid_historial = rid
        if not self.hand_active:
            self._skip(record, "HandsInfoRSP es historial (no en vivo); "
                       "solo registra el candidato a hand_id")
            return
        emitted = False
        vivo = False
        for info in infos:
            if _as_str(info.get("id")) == self.hand_id:
                vivo = True
                emitted = self._emit_hands_info_boards(record, info) \
                    or emitted
        if not vivo:
            self._skip(record, "HandsInfoRSP es historial (ninguna mano "
                       "de la lista es la mano viva); solo registra el "
                       "candidato a hand_id")
            return
        if not emitted:
            self._skip(record, "HandsInfoRSP sin calles nuevas que emitir "
                       "(ya emitidas en vivo o sin codec)")

    def _emit_hands_info_boards(self, record, js):
        """Emite los boards por calle de un HandsInfo (kRound).

        Devuelve True si emitió al menos una calle."""
        emitted = False
        for rnd in js.get("kRound") or []:
            if not isinstance(rnd, dict):
                continue
            street = _stage_to_street(rnd.get("stage"))
            if street is None or street in self.streets_emitted:
                continue
            codes = [c for c in (_code_int(x) for x in (rnd.get("card") or []))
                     if c is not None]
            if len(codes) != STREET_NEW[street]:
                continue
            cards = self.codec.translate_list(codes)
            if cards is None:
                self._note_codec_pending("board:" + street)
                self._warn("board de %s (HandsInfo) retenido: codec PPP "
                           "pendiente" % street)
                continue
            second = [c for c in
                      (_code_int(x) for x in (rnd.get("secondBoardCard") or []))
                      if c is not None]
            if second:
                if len(second) != STREET_NEW[street]:
                    continue
                # Segundo board en mesa declarada sencilla: se
                # detecta y se enruta a _DB como en RoundStartBRC
                # (ver _promover_doble_board); sin promoción no se
                # emite (el receptor lo rechazaría).
                if not str(self.snapshot_descriptor.get("variant") or ""
                           ).endswith("_DB"):
                    if not self._promover_doble_board(record):
                        continue
                cards2 = self.codec.translate_list(second)
                if cards2 is None:
                    self._note_codec_pending("board:" + street)
                    continue
                ok = self._emit(build_board_event, hand_id=self.hand_id,
                                street=street, boards=[cards, cards2])
            else:
                ok = self._emit(build_board_event, hand_id=self.hand_id,
                                street=street, cards=cards)
            if ok:
                self.streets_emitted.add(street)
                self.street_totals = {}
                # La línea base avanza con las cartas emitidas
                # (igual que en _emit_board_street).
                self.seen_board = self.seen_board + [
                    c for c in codes if c not in self.seen_board]
                if second:
                    self.seen_second_board = self.seen_second_board + [
                        c for c in second
                        if c not in self.seen_second_board]
                    self._marcar_doble_board()
                emitted = True
        return emitted

    def _on_round_over(self, record, js):
        # El pozo SÍ llega como campo: {"pool": [150]} (muestra
        # líneas 76-143). Se anota (último pozo visto, visible en
        # stats()/cc-estado); sigue sin evento del contrato.
        pool = js.get("pool")
        if isinstance(pool, list) and pool:
            valores = [v for v in (_as_int(x) for x in pool)
                       if v is not None]
            if valores:
                self._last_pool = valores
        self._skip(record, "RoundOverBRC solo trae botes (pool), "
                   "sin evento del contrato")

    def _on_stats(self, record, js):
        self._skip(record, "%s son estadísticas de sala/sesión, no "
                   "eventos de mano del contrato" % record.packet_id_short)

    def _on_ante(self, record, js):
        # AnteBRC: posteos de ante por asiento (info[].seatid/ante).
        if not self.hand_active:
            self._skip(record, "AnteBRC sin mano activa (falta hand_start)")
            return
        emitted = 0
        for info in js.get("info") or []:
            if not isinstance(info, dict):
                continue
            seat = _asiento_contrato(info.get("seatid"))
            ante = _as_int(info.get("ante"))
            if seat is None or ante is None:
                continue
            if seat == self.hero_seat and not self.hero_cards_sent:
                self.pending_hero_actions.append((seat, "post", ante, ante))
                emitted += 1
                continue
            if self._emit(build_action_event, hand_id=self.hand_id,
                          seat=seat, action="post", amount=ante):
                self._note_amount(seat, "post", ante, ante)
                emitted += 1
        if emitted == 0:
            self._skip(record, "AnteBRC sin antes por asiento (info vacío)")

    def _on_addon(self, record, js):
        self._skip(record, "AddonBRC es recarga de fichas, no acción "
                   "de mano del contrato")

    def _on_blind_status(self, record, js):
        """BlindStatusBRC: nivel vigente del torneo.

        No es un evento de mano (se descarta con el motivo de
        siempre), pero SÍ es estado de mesa: guarda el nivel
        (nº de nivel, siguiente ciega, tiempo restante, ciega
        chica vigente) en ``_nivel_torneo``. Si el nivel cambió
        y el snapshot ya se emitió, las ciegas subieron: se marca
        ``_nivel_cambiado`` y se intenta el resync, que reemite
        el snapshot con las ciegas nuevas (el receptor lo aplica
        como cambio de nivel, corrección A-108). Entre manos; si
        hay una mano en curso, el resync lo reintenta en la
        siguiente mano (DealerInfoRSP). La ciega chica vigente
        es ``curBlind`` (la de ESTE nivel); ``nextBlind`` es la
        del nivel SIGUIENTE (solo informativa, nunca se usa como
        ciega vigente: vivo 2026-12-03, foto2 del torneo, la
        pantalla muestra «Next: 1,500/3,000» durante el nivel
        1,200/2,400).
        """
        nivel = _as_int(js.get("currentBlindLevel"))
        siguiente = js.get("nextBlind")
        tiempo = _as_int(js.get("time"))
        cur = _as_int(js.get("curBlind"))
        if cur is None:
            cur = _as_int(js.get("blind"))
        if cur is None:
            cur = _as_int(js.get("smallBlind"))
        anterior = self._nivel_torneo or {}
        self._nivel_torneo = {"level": nivel, "next_blind": siguiente,
                              "time": tiempo, "cur_blind": cur}
        self._estado_sucio = True
        if self.snapshot_sent and nivel is not None \
                and anterior.get("level") is not None \
                and nivel != anterior.get("level"):
            # Cambio de nivel (las ciegas suben, nunca bajan). Solo
            # se marca: el resync lo hace el DealerInfoRSP de la
            # mano siguiente, que trae el start_info con los stacks
            # vigentes. Resincronizar AQUÍ reconstruiría los
            # asientos desde el start_info de la mano VIEJA y
            # resetearía los stacks, deshaciendo los posteos y el
            # bote de la mano que acaba de terminar (vivo 2026-12-03,
            # torneo foto1->foto2: el héroe quedaba en 2.810.000 en
            # vez de 3.010.000).
            self._nivel_cambiado = True
        self._skip(record, "BlindStatusBRC es estado de ciegas, no "
                   "evento de mano del contrato")

    def _on_mtt_rank(self, record, js):
        """MttMyRankInfoBRC: campo del torneo (vivos, pagados,
        posición del héroe).

        No es un evento de mano: se guarda en ``_campo_torneo``
        y alimenta el bloque «tournament» del snapshot (la capa
        ICM necesita el campo real, no solo la mesa). Si el
        snapshot ya se emitió, el bloque guardado se actualiza
        en su sitio para que la próxima reemisión lo lleve; no
        se fuerza una reemisión solo por el campo (llega varias
        veces por mano y el cambio es informativo hasta la
        siguiente mano).
        """
        vivos = _as_int(js.get("alivePlayerNum"))
        pagados = _as_int(js.get("itmPlayerNum"))
        puesto = _as_int(js.get("rank"))
        if vivos is None and pagados is None and puesto is None:
            self._skip(record, "MttMyRankInfoBRC sin campo "
                       "(alive_player_num/itm_player_num/rank)")
            return
        self._campo_torneo = {"alive": vivos, "paid": pagados,
                              "rank": puesto}
        self._estado_sucio = True
        if self.snapshot_sent and isinstance(
                self.snapshot_descriptor, dict):
            bloque = self._bloque_torneo(self.snapshot_descriptor)
            if bloque is not None:
                self.snapshot_descriptor["tournament"] = bloque
        self._skip(record, "MttMyRankInfoBRC es campo del torneo "
                   "(vivos/pagados/posición), no evento de mano")

    def _on_mtt_info(self, record, js):
        """MttInfoRSP: descriptor del torneo (sng_info).

        No es un evento de mano: guarda el sng_info (game_mode,
        room_type, blind, seat_num) en ``_mtt_info`` como
        respaldo para variante y formato cuando el RoundHint aún
        no llegó, y reintenta el snapshot por indicios (que es
        la vía que arma la mesa de torneo).
        """
        info = js.get("sngInfo")
        if not isinstance(info, dict):
            # El sng_info puede venir en el nivel superior.
            info = js if isinstance(js.get("gameMode"), str) else None
        if not isinstance(info, dict) or not info:
            self._skip(record, "MttInfoRSP sin sng_info")
            return
        self._mtt_info = dict(info)
        self._estado_sucio = True
        self._ensure_snapshot(force=True)
        self._skip(record, "MttInfoRSP es descriptor del torneo "
                   "(sng_info), no evento de mano")

    def _on_roster(self, record, js):
        """SitDownBRC / StandUpBRC / OtherLeaveRoomBRC: cambio de
        roster (un jugador se sienta, se levanta o sale de la mesa).

        La muestra (líneas 76-143) SÍ trae el Json: SitDownBRC trae
        uid+name por asiento (brief + status.player, con seatid y
        chips); StandUpBRC trae {"seatid"}; OtherLeaveRoomBRC trae
        {"uid"}. Así que el roster se mantiene de verdad (asiento
        -> uid/nombre/fichas): sin snapshot, el dato queda retenido
        para el próximo snapshot.

        Con snapshot Y mano en curso, el que se levanta NO puede
        esperar: sale de la rotación DE INMEDIATO con un evento
        ``seat_left`` (vivo 2026-12-03, mano #554: Breveraise se
        levantó en media mano y el cerebro dejó de aconsejar porque
        siguió esperando su turno). El resync NO sirve aquí: solo
        corre entre manos, y un snapshot a media mano con el elenco
        cambiado resetearía la sesión del receptor (bote, calle y
        apuestas perdidos). El ``seat_left`` no toca nada de eso:
        solo marca la mano del asiento como muerta y avanza el
        turno si era él quien estaba en turno. Sin mano en curso,
        no hay nada que destrabar: se registra sin aplicar y la
        resincronización entre manos arma la siguiente sin él
        (ver ``_resync_snapshot`` y ``_asientos_levantados``).
        """
        short = record.packet_id_short
        asiento = None  # asiento del contrato que se fue (si lo hay)
        if short == "SitDownBRC":
            seat = _as_int(js.get("seatid"))
            brief = js.get("brief") or {}
            player = (js.get("status") or {}).get("player") or {}
            uid = _as_int(brief.get("uid"))
            if uid is None:
                uid = _as_int(player.get("uid"))
            name = _as_str(brief.get("name")) \
                or _as_str(player.get("name"))
            self._siembra_roster(seat, uid, name=name,
                                 chips=_as_int(js.get("chips")))
            # Vuelve a sentarse: ya no es un levantado (si se había
            # ido en media mano y recompró entre manos, la siguiente
            # lo trae en start_info y juega normal).
            contrato = _asiento_contrato(seat)
            if contrato is not None:
                self._asientos_levantados.discard(contrato)
        elif short == "StandUpBRC":
            seat = _as_int(js.get("seatid"))
            if seat is not None and seat in self._roster:
                viejo = self._roster.pop(seat)
                if viejo.get("uid") is not None:
                    self._roster_by_uid.pop(viejo["uid"], None)
                self._estado_sucio = True
                asiento = _asiento_contrato(seat)
        elif short == "OtherLeaveRoomBRC":
            uid = _as_int(js.get("uid"))
            if uid is not None and uid in self._roster_by_uid:
                seat = self._roster_by_uid.pop(uid)
                self._roster.pop(seat, None)
                self._estado_sucio = True
                asiento = _asiento_contrato(seat)
        if asiento is not None and asiento != self.hero_seat:
            # El héroe nunca entra: si se levanta, la mano
            # siguiente lo sigue trayendo en 0 (ver __init__).
            self._asientos_levantados.add(asiento)
        if not self.snapshot_sent:
            self._skip(record, "roster sin snapshot (%s): cambio de "
                       "asientos sin snapshot previo; el dato queda "
                       "retenido para el próximo snapshot"
                       % short)
            return
        if asiento is not None and self.hand_active \
                and self.hand_id is not None \
                and any(s["seat"] == asiento
                        for s in self.snapshot_seats):
            # El que se fue estaba en la mano en curso: sale de la
            # rotación ahora mismo. Sin _skip: el registro produjo
            # un evento del contrato (no es un descarte).
            ok = self._emit(build_seat_left_event,
                            hand_id=self.hand_id, seat=asiento)
            if ok:
                return
            self._skip(record, "roster seat_left rechazado (%s): "
                       "el receptor no aplicó la salida del asiento "
                       "%s en media mano" % (short, asiento))
            return
        self._skip(record, "roster sin evento del contrato (%s): "
                   "cambio de asientos, se registra sin aplicar"
                   % short)

    def _on_round_hint(self, record, js):
        """RoundHintMultipleTableRSP: pista de la mesa sentada.

        Muestra viva: {"roomid": 15070724, "room_name": "Clubinho
        30", "blind": 10, "seat_num": 6, "room_type": "OMAHA_ROOM",
        "game_mode": "GAME_MODE_PLO_5_CARDS_CALLTIME", ...}. Es la
        única fuente en vivo de variante (string, no el int 210 del
        lobby) y la corroboración del roomid del gameid. "Multiple
        Table" avisa: podría ser otra mesa del mismo jugador — por
        eso el roomid solo vale si coincide con el del gameid (ver
        _roomid_confirmado), nunca solo. Se anota la pista y se
        intenta el snapshot por indicios; si la mano ya tiene
        DealerInfoRSP y el snapshot se completa, la mano se abre
        aquí (el RoundStartBRC llegó antes que el RoundHint).
        """
        rid = _code_int(js.get("roomid"))
        sentado = self._roomid_sentado()
        if rid is not None and sentado is not None and rid != sentado:
            self._warn("RoundHint de otra mesa (roomid %s, mesa "
                       "sentada %s): no se usa para variante/ciegas"
                       % (rid, sentado))
            self._skip(record, "RoundHint de otra mesa (roomid %s, "
                       "mesa sentada %s)" % (rid, sentado))
            return
        self._round_hint = js
        self._roomid_hint = _code_int(js.get("roomid"))
        self._ensure_snapshot(force=True)
        if self.snapshot_sent and not self.hand_active \
                and self._hand_id() is not None:
            # El snapshot se completó con esta pista y hay una mano
            # esperando abrirse (su DealerInfoRSP llegó antes que el
            # RoundHint): se abre aquí; si falta el button, queda
            # retenida y el RoundStartBRC la reintenta.
            self._start_hand(record)
        if self.hand_active:
            return
        self._skip(record, "RoundHintMultipleTableRSP es pista de "
                   "mesa (roomid/variante/ciegas anotados), sin "
                   "evento del contrato")

    def _on_finish_round_hint(self, record, js):
        """FinishRoundHintRSP: fin de ronda, solo trae el roomid.

        Muestra viva (captura 2026-12-02/03, 73x): {"roomid":
        15084276} — nada más. Es la segunda fuente más frecuente
        de roomid tras el RoundHint (48x 15084276 + 25x 15081102
        en esta captura). No trae variante ni ciegas: solo
        corrobora el roomid del gameid (ver _roomid_confirmado) y
        reintenta el snapshot / hand_start, como el RoundHint.
        """
        self._roomid_finish_hint = _code_int(js.get("roomid"))
        self._ensure_snapshot(force=True)
        if self.snapshot_sent and not self.hand_active \
                and self._hand_id() is not None:
            self._start_hand(record)
        if self.hand_active:
            return
        self._skip(record, "FinishRoundHintRSP es pista de mesa "
                   "(roomid anotado), sin evento del contrato")

    def _on_hands_list(self, record, js):
        """HandsListV2RSP: el historial de manos de la mesa.

        Muestra viva (captura 2026-12-02/03, 4x: Hugo abrió el
        historial a mano): {"begin": "0", "game_ids":
        ["261202202334-15084276-0000466-1", ...]}. Cada gameid
        lleva el roomid en su 2º segmento (gameid = clave de la
        mano, roomid = clave de la mesa): si todos los gameids de
        la lista coinciden en un roomid, es la corroboración del
        roomid del gameid en vivo (ver _roomid_confirmado). El
        historial es de manos PASADAS: no da el button de la mano
        en curso (ese sale del DealerInfoRSP en vivo) ni abre
        manos por sí solo; solo corrobora la mesa. El historial
        automático al entrar a la mesa es cambio lado APK (2.0.6);
        aquí solo se aprovecha cuando llega (clic manual).
        """
        roomid = self._roomid_de_gameids(js.get("game_ids")
                                         or js.get("gameIds") or [])
        if roomid is not None:
            self._roomid_historial = roomid
        self._ensure_snapshot(force=True)
        if self.snapshot_sent and not self.hand_active \
                and self._hand_id() is not None:
            self._start_hand(record)
        if self.hand_active:
            return
        self._skip(record, "HandsListV2RSP es el historial "
                   "(gameids anotados), sin evento del contrato")

    def _on_wait_list(self, record, js):
        """WaitListInfoBRC: lista de espera de la mesa.

        Muestra viva: {"users": [...], "roomid": 15070724}. Los
        usuarios en espera no son estado de mano; el roomid se
        anota como segunda corroboración del gameid (misma mesa
        que el RoundHint)."""
        self._roomid_waitlist = _code_int(js.get("roomid"))
        self._skip(record, "WaitListInfoBRC es la lista de espera "
                   "de la mesa (roomid anotado), sin evento del "
                   "contrato")

    def _on_show_hand(self, record, js):
        """ShowHandRSP: cartas mostradas en el showdown, por asiento.

        Muestra viva: {"info": [{"seatid": 1, "card1": 780, ...},
        {"seatid": 4, ...}], "win_rate_enable": true}. Son los 10
        enteros del showdown (asientos 1 y 4, 0-based) y la tercera
        fuente de códigos del codec confirmado (780=Qh, 265=9d,
        775=7h, 777=9h, 774=6h, 776=8h, 778=Th, 523=Jc, 781=Kh,
        1030=6s). Sin snapshot no hay mesa a la que colgarlas; con
        snapshot, se guardan por asiento ya decodificadas con el
        mapa (como hero_cards: sin codec no se emite nada con
        cartas inventadas). El asiento guardado es el del
        contrato (seatid+1).
        """
        if not self.snapshot_sent:
            self._skip(record, "ShowHandRSP sin snapshot previo "
                       "(cartas mostradas sin mesa)")
            return
        guardados = 0
        for info in js.get("info") or []:
            if not isinstance(info, dict):
                continue
            seat = _asiento_contrato(info.get("seatid"))
            codes = [c for c in
                     (_code_int(info.get(k)) for k in CARD_INT_KEYS)
                     if c is not None and c != 0]
            if seat is None or len(codes) < 2:
                continue
            cards = self.codec.translate_list(codes)
            if cards is None:
                # Sin mapa para algún código: se registra como
                # pendiente de codec (como hero_cards) y no se
                # guarda a medias.
                self._note_codec_pending("showdown")
                continue
            self._shown_cards[seat] = cards
            guardados += 1
        if guardados == 0:
            self._skip(record, "ShowHandRSP sin cartas mostradas "
                       "(info vacío o sin codec)")
            return
