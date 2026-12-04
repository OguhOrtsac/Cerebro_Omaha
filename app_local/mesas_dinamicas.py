"""MESAS DINÁMICAS — la huella de la mesa y su primer avistamiento.

Diseño acordado con el Ingeniero (2026-12-01, documento
``docs/mesas_dinamicas.md``): la letra ya NO se asigna en el
login — el login solo autentica — y las mesas ya NO se crean
a mano antes de jugar. El cerebro CREA la mesa cuando el
alimentador la ve por primera vez: el primer snapshot trae la
huella de la mesa de la sala y el cerebro la construye con la
variante, la ciega y los asientos que el snapshot declara.

La huella es SOLO ``roomid`` (corrección del Ingeniero,
2026-12-01): en PPPoker los jugadores pueden entrar a la
MISMA mesa desde clubes distintos, así que el ``clubid``
partiría una mesa en varias — dos pantallas en la misma mesa
entrando por clubes distintos recibirían huellas distintas y
cada una sería A en su propia mesa, en vez de A y B en la
misma. Por eso el ``clubid`` NO forma parte de la huella.

- ``RoomInfo.roomid`` (int, campo protobuf 1) es el id de mesa;
  el alimentador ya lo lee hoy (``table_from_records()``).
- ``TableStatus.tid`` (int, campo 10) es la comprobación en
  vivo: si ``tid != roomid``, se AVISA y no se asume nada (la
  huella sigue siendo ``roomid``).
- El ``PPPPackage.table_id`` del cable NO llega por el canal
  actual del log (17770), así que no se usa aquí.
- No existe ningún campo llamado ``tableId`` ni «ID mesa» con
  ese nombre literal.

Forma canónica de la huella: el texto del ``roomid``
(p. ej. ``"101"``). El snapshot la puede traer como
``table_key`` o ``huella`` (el entero, el texto ``"101"`` o
``{"roomid": 101}``) o como el campo suelto ``roomid``. Un
``clubid`` que venga junto al ``roomid`` se IGNORA (no forma
parte de la huella); un ``clubid`` solo, sin ``roomid``, no es
huella.

Este módulo es PURO (sin red, sin HTTP, sin panel): parsea la
huella, infiere el nº de asientos de un snapshot y resuelve
el nº de mesa del programa para un evento (creando la mesa si
el snapshot es el primer avistamiento). El pegamento HTTP
vive en ``feed_server.py``.
"""

from __future__ import annotations

from plo6_engine.tables import (
    MAX_SEATS_PER_TABLE,
    MIN_SEATS_PER_TABLE,
    VARIANTS,
)

#: Asientos de una mesa dinámica (5..9 jugadores: 5/6/7 en Omaha,
#: 6 o 9 en Hold'em).
MIN_TABLE_SEATS = MIN_SEATS_PER_TABLE
MAX_TABLE_SEATS = MAX_SEATS_PER_TABLE


class TableResolutionError(ValueError):
    """No se pudo resolver la mesa de un evento.

    Lleva el código del contrato y el estado HTTP, como
    :class:`feed_core.FeedError`, para que el servidor lo
    traduzca tal cual en la respuesta del POST.
    """

    def __init__(self, code: str, message: str, *,
                 status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _clean_roomid(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TableResolutionError(
            "HUELLA_INVALIDA",
            f"«roomid» de la huella debe ser un entero; llegó "
            f"{value!r}.")
    if value <= 0:
        raise TableResolutionError(
            "HUELLA_INVALIDA",
            f"«roomid» de la huella debe ser positivo; llegó "
            f"{value!r}.")
    return value


def parse_table_key(raw) -> str | None:
    """La huella canónica (el texto del ``roomid``, p. ej.
    ``"101"``) de un valor crudo, o None si no trae huella
    (None o cadena vacía).

    Acepta el entero, el texto con solo dígitos o el objeto
    ``{"roomid": 101}`` (un ``clubid`` que venga en el objeto
    se ignora: no forma parte de la huella). Cualquier otra
    forma es HUELLA_INVALIDA: una huella a medias es peor que
    ninguna, porque agruparía mal las pantallas. Un texto con
    dos puntos (``"7:101"``, la forma antigua con clubid) se
    rechaza: la huella es SOLO el roomid.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise TableResolutionError(
            "HUELLA_INVALIDA",
            f"La huella debe ser el roomid (entero); llegó {raw!r}.")
    if isinstance(raw, int):
        return str(_clean_roomid(raw))
    if isinstance(raw, str):
        if not raw.strip():
            return None
        if ":" in raw:
            raise TableResolutionError(
                "HUELLA_INVALIDA",
                "La huella es SOLO el roomid (p. ej. «101»): el "
                f"clubid no forma parte de ella; llegó {raw!r}.")
        try:
            return str(_clean_roomid(int(raw.strip())))
        except (TypeError, ValueError) as exc:
            raise TableResolutionError(
                "HUELLA_INVALIDA",
                f"La huella debe ser el roomid (entero, p. ej. "
                f"«101»); llegó {raw!r}.") from exc
    if isinstance(raw, dict):
        if "roomid" not in raw:
            return None
        return str(_clean_roomid(raw.get("roomid")))
    raise TableResolutionError(
        "HUELLA_INVALIDA",
        f"La huella debe ser el roomid (entero, texto u objeto "
        f"{{roomid}}); llegó {raw!r}.")


def table_key_of(event: dict) -> str | None:
    """La huella canónica de un evento, o None si no la trae.

    Orden: ``table_key`` manda, luego ``huella`` y luego el
    campo suelto ``roomid``. Si trae varias formas y no
    coinciden, es HUELLA_INVALIDA.
    """
    if not isinstance(event, dict):
        return None
    found: list[str] = []
    for field in ("table_key", "huella", "roomid"):
        if event.get(field) is not None:
            parsed = parse_table_key(event.get(field))
            if parsed is not None:
                found.append(parsed)
    if not found:
        return None
    if len(set(found)) > 1:
        raise TableResolutionError(
            "HUELLA_INVALIDA",
            "El evento trae dos huellas distintas: "
            f"{', '.join(sorted(set(found)))}.")
    return found[0]


def table_key_roomid(key: str) -> int:
    """El roomid (entero) de una huella canónica."""
    return int(key)


def table_display_name(key: str) -> str:
    """Nombre legible de una mesa creada por avistamiento."""
    return f"Mesa {table_key_roomid(key)}"


def num_seats_for_snapshot(event: dict) -> int:
    """Nº de asientos físicos con el que nace la mesa del
    snapshot.

    Si el snapshot declara ``num_seats`` (o su alias
    ``asientos``) con 5..9, manda él — es el ``seatNum``
    de la sala. Si no lo declara, se infiere del asiento
    ocupado más alto, con suelo 5: una mesa con 2 ocupados
    en los asientos 1 y 2 nace con 5 y CRECE si un snapshot
    posterior trae un asiento más alto (ver ``grow_table``).
    Un valor declarado fuera de 5..9 es DESCRIPTOR_INVALIDO.
    """
    declared = None
    for field in ("num_seats", "asientos"):
        if event.get(field) is not None:
            declared = event.get(field)
            break
    if declared is not None:
        if isinstance(declared, bool) \
                or not isinstance(declared, int) \
                or not MIN_TABLE_SEATS <= declared <= MAX_TABLE_SEATS:
            raise TableResolutionError(
                "DESCRIPTOR_INVALIDO",
                f"«num_seats» del snapshot debe ser "
                f"{MIN_TABLE_SEATS}, {MIN_TABLE_SEATS + 1} o "
                f"{MAX_TABLE_SEATS}; llegó {declared!r}.")
        return declared
    highest = 0
    for row in event.get("seats") or []:
        if isinstance(row, dict):
            seat = row.get("seat")
            if isinstance(seat, int) and not isinstance(seat, bool):
                highest = max(highest, seat)
    return max(MIN_TABLE_SEATS, min(highest, MAX_TABLE_SEATS))


def _es_numero(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _tid_avisos(event: dict, roomid: int) -> list[dict]:
    """Avisos de la comprobación en vivo ``tid`` vs ``roomid``.

    El snapshot puede traer ``tid`` (de ``TableStatus``). Si lo
    trae y no coincide con el ``roomid`` de la huella, se AVISA
    y no se asume nada: la huella sigue siendo el roomid. Un
    ``tid`` ausente o mal formado no tumba el evento (es solo
    una comprobación opcional).
    """
    tid = event.get("tid")
    if tid is None or isinstance(tid, bool) \
            or not isinstance(tid, int):
        return []
    if tid == roomid:
        return []
    return [{"code": "TID_NO_COINCIDE",
             "message": f"El snapshot trae roomid {roomid} pero "
                        f"tid {tid}: la huella sigue siendo el "
                        "roomid; revisa la lectura de la mesa."}]


def resolve_event_table(store, event: dict
                        ) -> tuple[int | None, bool, list[dict]]:
    """Resuelve el nº de mesa del programa para un evento.

    Devuelve ``(table_id, creada, avisos)``. Con huella: busca
    la mesa por huella; si no existe y el evento es un
    ``snapshot``, CREA la mesa con la variante, la ciega y los
    asientos del descriptor; si no existe y no es snapshot, la
    mesa aún no se ha visto: MESA_NO_EXISTE (el flujo debe
    abrirse con un ``snapshot``). Sin huella: devuelve el nº
    que el evento trae (o None si no trae ninguno) y el camino
    de siempre decide.

    Si el evento trae huella Y nº de mesa y no coinciden, la
    huella (roomid) manda sobre el nº: el nº es un resto de la
    mesa anterior del alimentador (cambio de mesa sin reset) y
    se registra el conflicto como aviso, sin tumbar el evento
    (vivo 2026-12-04, mesas 17/18: el nº 17 apuntaba a la mesa
    vieja y el 409 dejaba al jugador sin mesa ni consejo).

    Si un snapshot trae una variante distinta a la de la mesa
    que ya existe para ese roomid, NO se crea una segunda mesa:
    la primera que estableció la mesa manda; el snapshot se
    acepta para esa mesa con SU variante (se pisa la del evento
    para no corromper el declared del feed) y se registra el
    conflicto como aviso. EXCEPCIÓN: la promoción a doble board
    en juego (misma base + «_DB», p. ej. PLO6 -> PLO6_DB cuando
    el tráfico trae second_board) NO es conflicto: la variante
    del evento pasa tal cual para que la unión la aplique como
    promoción; pisarla dejaría la mesa sencilla y el board de 2
    se rechazaría con NUMERO_CARTAS.

    ``avisos`` trae la comprobación ``tid`` vs ``roomid`` cuando
    discrepan (sin tumbar el evento).
    """
    key = table_key_of(event)
    table_raw = event.get("table") or event.get("table_id")
    table_id = None
    if isinstance(table_raw, int) and not isinstance(table_raw, bool):
        table_id = table_raw
    if key is None:
        return table_id, False, []
    roomid = table_key_roomid(key)
    avisos = _tid_avisos(event, roomid)
    found = store.find_by_huella(key)
    if found is not None:
        if table_id is not None and int(found["id"]) != table_id:
            # La huella manda sobre el nº (ver docstring): el nº
            # es un resto de la mesa anterior; se registra y se
            # sigue la huella, sin tumbar el evento.
            avisos.append({
                "code": "HUELLA_NO_COINCIDE",
                "message": f"La huella {key} es la mesa nº "
                           f"{found['id']} del programa, no la nº "
                           f"{table_id}: manda la huella (el nº es "
                           "de la mesa anterior del alimentador)."})
        if event.get("type") == "snapshot" \
                and event.get("variant") is not None \
                and event.get("variant") != found.get("variant"):
            # Promoción a doble board EN JUEGO (misma base + _DB):
            # el snapshot re-emitido declara PLO6_DB porque el
            # tráfico trajo second_board (vivo 2026-12-03, mano
            # #321). NO es un conflicto: la variante del evento
            # pasa tal cual para que la unión la aplique como
            # promoción (snapshot_is_variant_promotion); pisarla
            # a la sencilla dejaría la mesa en PLO6 y el board de
            # 2 se rechazaría con NUMERO_CARTAS.
            _base = str(found.get("variant") or "")
            _nueva = str(event.get("variant") or "")
            if _base in ("PLO5", "PLO6") \
                    and _nueva == _base + "_DB":
                return int(found["id"]), False, avisos
            # Conflicto de variante para el mismo roomid: la
            # primera que estableció la mesa manda. Se pisa la
            # variante (y los boards) del evento con la de la
            # mesa para que el feed no corrompa su declared, y
            # se registra el conflicto.
            avisos.append({
                "code": "VARIANTE_CONFLICTO",
                "message": f"La mesa nº {found['id']} (huella "
                           f"{key}) es {found.get('variant')} pero "
                           f"el snapshot declara "
                           f"{event.get('variant')}: manda la "
                           "primera (la variante del snapshot se "
                           "ignora)."})
            event["variant"] = found.get("variant")
            event["boards"] = 2 if str(
                found.get("variant") or "").endswith("_DB") else 1
        return int(found["id"]), False, avisos
    if event.get("type") != "snapshot":
        raise TableResolutionError(
            "MESA_NO_EXISTE",
            f"La mesa con huella {key} aún no se ha visto: el "
            "flujo debe abrirse con un «snapshot».",
            status=404)
    variant = event.get("variant")
    if variant not in VARIANTS:
        raise TableResolutionError(
            "DESCRIPTOR_INVALIDO",
            "El primer snapshot de una mesa nueva debe declarar "
            f"su variante (PLO5, PLO6, PLO5_DB, PLO6_DB o HOLDEM); "
            f"llegó {variant!r}.")
    bb = event.get("bb")
    if bb is None:
        bb = event.get("big_blind")
    if not _es_numero(bb) or float(bb) <= 0:
        raise TableResolutionError(
            "DESCRIPTOR_INVALIDO",
            "El primer snapshot de una mesa nueva debe declarar "
            f"su ciega grande («bb», en fichas, positiva); llegó "
            f"{bb!r}.")
    num_seats = num_seats_for_snapshot(event)
    table = store.create_table(
        table_display_name(key), variant, big_blind=float(bb),
        num_seats=num_seats, huella=key)
    return int(table["id"]), True, avisos
