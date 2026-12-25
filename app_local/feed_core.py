"""EL ENCHUFE DE DATOS — receptor de eventos de un alimentador externo.

Contrato completo en ``docs/enchufe.md`` (ese documento ES la
especificación para el lado del usuario). Este módulo es el lado del
programa: recibe eventos JSON por mesa, los valida TODOS antes de
aplicarlos y los aplica SOLO por las acciones discretas que ya
existen (``TableSession`` vía las funciones inyectadas del servidor);
un evento inválido NO se aplica y el estado queda como estaba.

INTERRUPTOR DE FUENTE (pedido expreso del usuario, 2026-11-05): cada
mesa tiene una fuente de datos con tres modos —

- ``manual`` (DEFAULT): el enchufe está apagado; los eventos externos
  se rechazan y el programa se comporta EXACTAMENTE como siempre.
- ``prueba``: manda el alimentador sintético interno (feed_synth);
  los eventos externos se rechazan (la fuente es la interna).
- ``externa``: se aceptan los eventos del alimentador del usuario.

El modo se persiste en un JSON local (``data/feed_config.json`` o la
ruta que pase el servidor) y cambiarlo NO toca la mesa ni la mano en
curso: solo cambia quién puede empujar eventos.

Sin dependencias nuevas: solo la librería estándar, como el resto de
``app_local``. El extractor del usuario NO vive aquí ni se construye:
esto es únicamente el receptor y su contrato.

v2 (2026-11-05, órdenes del usuario, con corrección de alcance del
mismo día): DESCRIPTOR DE MESA en el ``snapshot`` — variante,
boards, formato (cash|torneo) y ciegas EN FICHAS (``sb``/``bb``) —
para mesas **PLO5** (cash y torneo), que es lo que se acabó primero.

v2.1 (2026-11-05, orden del usuario de las 22:34: «hay que ir
haciendo también el seis»): el receptor acepta también **PLO6 de
board sencillo** (``variant: "PLO6"`` con ``boards: 1``), cash y
torneo, con la misma disciplina de validación: la mesa registrada
manda y el snapshot contradictorio se rechaza sin tocar el estado.
El consejo sale del cerebro en modo 6 cartas (el cerebro deriva la
variante del tamaño de la mano). Lo que SIGUE fuera, declarado:
el **DOBLE board** (``boards: 2`` y las mesas ``PLO5_DB``/``PLO6_DB``)
→ ``VARIANTE_NO_SOPORTADA`` — el PLO6 doble board existe como motor
y banco (``docs/plo6_doble.md``) pero su integración sigue aparcada
por orden expresa del usuario («ese todavía no»).

v2.2 (2026-11-05, decisión expresa del usuario de las 23:34):
BLINDAJE del ``hand_start`` — si algún asiento OCUPADO llega con
el stack vivo en 0 exacto, el evento se rechaza con el código
nuevo ``ASIENTO_SIN_FICHAS`` (409) y el estado queda intacto,
como todo rechazo del receptor. Cierra el hallazgo declarado en
la anomalía A-017: un alimentador que dejaba asientos en 0 y
seguía abriendo manos producía la «mano fantasma» (calles sin
posteos ni bote, porque la sesión nunca da el turno a un asiento
sin fichas). La puerta es sobre el 0 EXACTO: un stack corto pero
mayor que 0 abre normal (puede postear parcial, all-in: caso
legal, no se bloquea). El ``snapshot`` NO se bloquea: sigue
siendo la vía de recarga/recuperación (reinicia la sesión con
los stacks registrados de la mesa), y el alimentador sintético
—corregido en A-017— ya resincroniza antes de abrir mano, así
que su flujo sigue válido con el blindaje puesto.

v2.2-superseded (2026-12-03, vivo, decisión de Hugo): el
blindaje v2.2 queda SUSTITUIDO — un asiento ocupado en 0 NO
bloquea la mano. En vivo se vio que el 0 pasa (el que queda sin
fichas no recibe cartas y se queda sentado ~30 s para recomprar)
y que el blindaje paraba TODA la mesa por un asiento (mesa
roomid 15084276, mano #496: el asiento 6 del contrato marcaba 0
vivo mientras la mesa decía 37). La mano se abre, el asiento en
0 simplemente no actúa (la sesión nunca le da el turno) y se
reevalúa cada mano: el ingestor resincroniza los stacks vivos
desde DealerInfoRSP.start_info antes de cada mano. El código
``ASIENTO_SIN_FICHAS`` ya no se emite; el rechazo A-017
(«mano fantasma» por alimentador que dejaba asientos en 0 y
abría manos) queda cubierto por la resincronización por mano
en vez de por el bloqueo.

v2.3 (2026-11-09, integración de doble board, docs/plo6_doble.md
§12): el receptor acepta también las mesas de DOBLE BOARD
``PLO6_DB`` y ``PLO5_DB`` con ``boards: 2`` (cash y torneo),
siguiendo el diseño de §8 de ese documento: el evento ``board``
trae LAS DOS listas de cartas nuevas por separado y en orden
(``boards: [[...], [...]]``; también se acepta ``cards`` como
lista de dos listas), la validación de duplicadas cubre las 10
cartas de ambos boards más las manos conocidas, el consejo pasa
ambos boards al cerebro (``double_board``) y expone equity por
board y scoop, y la foto/snapshot llevan ambos boards. El tamaño
de la mano del héroe sale de la variante (6 en PLO6_DB, 5 en
PLO5_DB). ``VARIANTE_NO_SOPORTADA`` queda SOLO para variantes
fuera del motor (p. ej. ``PLO7``) o conteos de boards que la
mesa no sigue. Sin tocar ningún parámetro del cerebro: las
candidatas DB medidas quedaron en 0 y así siguen.

v2.9 (2026-11-30, pedido del Ingeniero: «no pusiste en el
enchufe lo de Hold'em»): el receptor sigue también mesas
**HOLDEM** (Texas Hold'em): 2 cartas, un board, NO-LIMIT
(la sesión de la mesa trae el límite: ``TableSession``
deriva ``bet_limit`` de la variante — sin este paso un
shove no-limit ni siquiera se podía registrar, porque la
sesión validaba todo contra el tope pot-limit). El consejo
de una mesa HOLDEM lo da SU cerebro
(``holdem_brain.decide_holdem``) por la rama
``_holdem_advice``: estado propio, rivales = solo asientos
«rival», y las cartas de los compañeros como CARTAS
MUERTAS de la simulación (ese cerebro no tiene capa de
equipo; ``simulate_holdem_equity`` y
``HoldemDecisionState`` aceptan ``dead_cards`` desde esta
versión, vacío = bit a bit lo de siempre). La marcha del
asiento se traduce a su perfil con
``HOLDEM_PROFILE_BY_GEAR`` (declarado SIN MEDIR, como el
cerebro de Hold'em entero: una v1 que porta la filosofía
del de Omaha). El modo pozo calcula su equity con el
simulador de la variante de la mesa. Regresión:
``tests/test_feed_holdem.py``.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import weakref
from collections import deque
from pathlib import Path

from plo6_engine.cards import CardError, as_cards, ensure_no_duplicates
from plo6_engine.table_session import STREET_NAMES, TableSessionError

# Unión multialimentador (docs/union_multialimentador.md): las
# piezas puras viven en feed_union.py (módulo hermano, como
# gear_core); la integración con este receptor está en los métodos
# «unión» de FeedHub. Un evento SIN «source_screen» no toca nada
# de esto: sigue el camino de UN alimentador de siempre.
from feed_union import (  # noqa: E402
    PUBLIC_EVENT_TYPES,
    UNION_CHAIN_TIMEOUT_S,
    UNION_PENDING_TIMEOUT_S,
    UnionTableState,
    public_fingerprint,
    snapshot_change_facets,
    snapshot_is_level_up,
    snapshot_is_roster_growth,
    snapshot_is_roster_permutation,
    snapshot_is_roster_replacement,
    snapshot_is_roster_shrink,
    snapshot_is_stack_resync,
    snapshot_is_variant_promotion,
    source_screen_of,
)

# Historial de bugs y parones (docs/historial_bugs.md): los
# rechazos que paran la mano van a data/historial_bugs.jsonl, una
# línea por incidente. El registro es secundario y nunca puede
# romper la mano.
from historial_bugs import (  # noqa: E402
    CODIGOS_HISTORIAL,
    extraer_contexto,
    parsear_gameid,
    registrar_incidente,
)

MODE_MANUAL = "manual"
MODE_PRUEBA = "prueba"
MODE_EXTERNA = "externa"
MODES = (MODE_MANUAL, MODE_PRUEBA, MODE_EXTERNA)

#: Variantes que el enchufe sigue: PLO5 y PLO6 de board sencillo
#: y, desde la integración v2.3 (2026-11-09), también PLO5_DB y
#: PLO6_DB de DOBLE board (cash y torneo en las cuatro). Desde
#: v2.9 (2026-11-30), también HOLDEM (Texas Hold'em, 2 cartas,
#: un board, no-limit): el consejo lo da el cerebro de Hold'em
#: (``holdem_brain.decide_holdem``), no el de Omaha.
FEED_VARIANTS = ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB", "HOLDEM")

#: La marcha del asiento traducida al perfil del cerebro de
#: Hold'em (v2.9, declarado SIN MEDIR: las marchas se firmaron
#: para Omaha; en Hold'em la foto suelta se lee como el perfil
#: AGRESIVO del cerebro de Hold'em y las fotos base como su
#: EQUILIBRADO). Sin almacén de marchas, Hold'em aconseja con
#: su EQUILIBRADO, que es el default de ese cerebro.
HOLDEM_PROFILE_BY_GEAR = {
    "BASE_C1": "EQUILIBRADO",
    "BASE": "EQUILIBRADO",
    "SUELTO": "AGRESIVO",
    "MUY_SUELTO": "AGRESIVO",
}


def num_boards_for_variant(variant) -> int:
    """Nº de boards que sigue una variante (2 si es ``*_DB``)."""
    return 2 if str(variant).endswith("_DB") else 1


def is_double_board_variant(variant) -> bool:
    return num_boards_for_variant(variant) == 2

#: Formatos de mesa que el descriptor puede declarar (v2). El
#: formato es declarativo: cash y torneo se siguen con las mismas
#: reglas de la sesión (las ciegas las declaran los posteos, no
#: suben solas); sirve para que el alimentador DIGA qué mesa es y
#: para que la pantalla lo muestre.
TABLE_FORMATS = ("cash", "torneo")

EVENT_TYPES = ("snapshot", "hand_start", "hero_cards", "board", "action",
               "hand_end", "seat_left")

#: Cartas NUEVAS que trae el evento «board» de cada calle.
BOARD_NEW_CARDS = {"flop": 3, "turn": 1, "river": 1}

#: Nombres de posición entre los asientos OCUPADOS, contando desde el
#: botón (convención declarada del enchufe): con 6 es la fila completa;
#: al bajar asientos se retiran primero MP y luego CO/UTG según el
#: conteo (con 4, el cuarto asiento actúa como UTG preflop). Con 7
#: ocupados entra el HIJACK entre MP y CO (mesas dinámicas, v2.13).
_POSITION_TABLE = {
    2: ("BTN", "BB"),
    3: ("BTN", "SB", "BB"),
    4: ("BTN", "SB", "BB", "UTG"),
    5: ("BTN", "SB", "BB", "UTG", "CO"),
    6: ("BTN", "SB", "BB", "UTG", "MP", "CO"),
    7: ("BTN", "SB", "BB", "UTG", "MP", "HJ", "CO"),
    8: ("BTN", "SB", "BB", "UTG", "UTG+1", "MP", "HJ", "CO"),
    9: ("BTN", "SB", "BB", "UTG", "UTG+1", "MP", "MP+1", "HJ", "CO"),
}


class FeedError(Exception):
    """Rechazo estructurado de un evento del enchufe.

    Lleva el código del contrato (``docs/enchufe.md``, tabla de
    errores), el estado HTTP sugerido y si el alimentador debe
    resincronizar con un snapshot.
    """

    def __init__(self, code: str, message: str, *, status: int = 400,
                 needs_snapshot: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.needs_snapshot = needs_snapshot
        #: «expected_seq» propio del rechazo, cuando no es el de la
        #: sesión de la mesa (en la unión cada flujo lleva SU seq:
        #: el esperado es el de ese flujo, no el canónico).
        self.expected_seq: int | None = None


def _es_numero(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _money(value) -> float:
    return round(float(value), 2)


def _congelar(value):
    """Versión hashable de un valor del estado (para firmas):
    dicts a tuplas ordenadas, listas a tuplas, tal cual el resto."""
    if isinstance(value, dict):
        return tuple(sorted(
            ((k, _congelar(v)) for k, v in value.items()),
            key=lambda par: str(par[0])))
    if isinstance(value, (list, tuple)):
        return tuple(_congelar(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return tuple(sorted((_congelar(v) for v in value), key=repr))
    return value


def _firma_estado_consejo(*, feed, snap, target, target_cards,
                            boards_firma, hero_row, limits,
                            num_opponents, ctx, partner_hands_list,
                            partner_actives_list, gear_id, variant,
                            num_boards, n_sims, vista_companeros):
    """Firma del estado canónico del que depende un consejo
    (falla 4a del diagnóstico CC, integración 2026-12-05): si la
    firma coincide con la del último consejo calculado para el
    asiento, el Monte Carlo daría EXACTAMENTE el mismo resultado
    (misma semilla: nº de mano × 100000 + largo del log) y
    ``advice()`` sirve el consejo guardado sin recalcular.

    La firma cubre TODO lo que alimenta la decisión: mano y
    calle, turno, largo del log de acciones, bote y apuesta
    vigente, stacks y aportaciones, cartas del héroe y boards,
    contexto de la sesión (subidas enfrentadas, última acción),
    compañeros conocidos y su estado, la huella de asientos
    (kinds, stacks, folds — lo que la capa ICM consume), la
    marcha del asiento, el bloque de torneo y lo declarado por
    la mesa (factor de pantalla incluido), la variante y el nº
    de simulaciones. Cualquier cambio real del estado cambia la
    firma; un cambio de marcha/modelo cambia ``gear_id``."""
    return (
        feed.hand_id,
        snap.get("hand_number"),
        snap.get("street"),
        snap.get("turn_seat"),
        snap.get("button"),
        snap.get("big_blind"),
        snap.get("last_raise_size"),
        len(snap.get("action_log") or ()),
        snap.get("pot_total"),
        snap.get("current_bet"),
        (limits or {}).get("to_call"),
        hero_row.get("stack"),
        hero_row.get("street_bet"),
        hero_row.get("hand_bet"),
        tuple(target_cards or ()),
        boards_firma,
        num_opponents,
        ctx.get("raises_faced_street"),
        ctx.get("raises_faced_hand"),
        ctx.get("hero_last_action"),
        ctx.get("raises_since_hero_action"),
        bool(ctx.get("hero_checked_and_raised", False)),
        _congelar(ctx.get("still_to_act")),
        ctx.get("total_invested_pct"),
        tuple(tuple(h) for h in partner_hands_list),
        tuple(partner_actives_list),
        tuple(
            (s.get("seat"), s.get("kind"), s.get("stack"),
             s.get("hand_bet"), bool(s.get("folded")))
            for s in snap.get("seats") or ()),
        gear_id,
        variant,
        num_boards,
        feed.hand_kind,
        _congelar(feed.tournament),
        _congelar(feed.declared),
        bool(vista_companeros),
        n_sims,
    )


def _parse_hand_order(hand_id):
    """(sala, nº de mano) de un hand_id, o None si no se puede
    saber su orden (ronda 6, 2026-12-05).

    Formato vivo: ``YYMMDDHHMMSS-<sala>-<mano>-1`` (lo cubre
    ``parsear_gameid``). Formato de los alimentadores de prueba:
    ``<prefijo>-<sala>-<mano>-1``. En ambos, la sala y la mano
    son los dos segmentos numéricos anteriores al último; la
    lectura tolerante cubre los dos sin inventar orden donde el
    id no lo trae (ids cortos del laboratorio, p. ej. «h-12»,
    devuelven None y el orden lo da el ordinal de apertura)."""
    if not isinstance(hand_id, str) or not hand_id:
        return None
    roomid, mano = parsear_gameid(hand_id)
    if roomid is not None and mano is not None:
        return (str(roomid), int(mano))
    parts = hand_id.split("-")
    if len(parts) >= 3 and parts[-2].isdigit() \
            and parts[-3].isdigit():
        return (parts[-3], int(parts[-2]))
    return None


def clip_raise_to_legal(action: str, amount: float, *, limits,
                       street_bet: float):
    """Recorta una subida (BET/RAISE) del consejo al máximo legal.

    Regla de Hugo (vivo 2026-12-03): el cerebro NUNCA manda una
    subida imposible. El tope es ``effective_max_raise_to`` de la
    sesión — el menor entre el máximo pot-limit y lo que algún
    rival vivo puede igualar por completo (su apuesta de calle +
    su stack) —, así que una subida por encima se RECORTA a ese
    tope en vez de mandar una subida ilegal que el receptor (o
    la mesa real) rechaza. Ejemplo de Hugo: alguien sube a 2 (su
    all-in) y el siguiente tiene solo 1.5 — el héroe no puede
    subir a all-in porque nadie tiene más; la subida se capa a
    lo que el campo puede igualar (2, el all-in del primero; el
    de 1.5 iguala corto).

    ``amount`` son las fichas que el héroe AÑADE ahora (la
    semántica de ``Decision.amount``); el tope es un TOTAL de
    calle, así que el añadido máximo es tope − apuesta de calle.
    Si recortar deja de ser subida (el tope no supera la apuesta
    vigente, o queda por debajo de la subida mínima sin ser
    all-in del héroe), la acción cae a CALL (o CHECK si no hay
    nada que igualar) — salvo en el spot all-in: si NADIE puede
    igualar (``max_matchable_to`` is None, todos los rivales que
    quedan están all-in o foldeados), el botón que aparece es
    CALL, no CHECK, aunque no haya nada que igualar (Hugo
    2026-12-03, mano #297, corrección 22:53 CST), y la acción
    cae a CALL con monto 0.

    Devuelve ``(acción, monto, nota)``; ``nota`` es None cuando
    no hubo recorte, y un dict con el monto pedido, el tope y la
    acción resultante cuando lo hubo (o cuando la subida cayó
    a igualar/pasar).
    """
    if action not in ("RAISE", "BET"):
        return action, amount, None
    limits = limits or {}
    # Resubida que NO supera la apuesta vigente (vivo
    # 2026-12-08, mano 921): si hay algo que igualar y el
    # añadido no pasa del por_igualar, el total de calle queda
    # en o bajo la apuesta vigente — eso no es una subida, es
    # igualar (corto si el stack no llega), y como RAISE es
    # inejecutable: no hay botón de «resubir» a un total que
    # no supera lo puesto. Cae a CALL con el monto de igualar
    # vigente ANTES de cualquier otra cuenta — la excepción
    # del all-in corto del piso legal (más abajo) dejaba
    # pasar justo este caso: total == all-in del héroe pero
    # aun así ≤ apuesta vigente salía como RAISE intacta.
    if _money(limits.get("to_call") or 0) > 0 \
            and _money(amount) <= _money(limits.get("to_call") or 0):
        return "CALL", _money(limits.get("call_amount") or 0), {
            "pedido": _money(amount), "tope": None,
            "accion": "CALL",
            "motivo": "la «subida» no supera la apuesta "
                      "vigente: degradada a igualar",
        }
    cap_total = limits.get("effective_max_raise_to")
    if cap_total is None:
        cap_total = limits.get("max_raise_to")
    call_amount = _money(limits.get("call_amount") or 0)
    to_call = _money(limits.get("to_call") or 0)
    if cap_total is None or not limits.get("can_raise", True):
        # Nadie puede igualar nada (o no se puede subir): la
        # única jugada legal es igualar o pasar.
        # Spot all-in (Hugo 2026-12-03, mano #297, corrección
        # 22:53 CST): si nadie puede igualar
        # (``max_matchable_to`` is None — todos los rivales que
        # quedan están all-in o foldeados), el botón que aparece
        # es CALL, no CHECK — aunque no haya nada que igualar.
        # La app solo muestra el botón call en ese spot (sin
        # botón de raise), así que el consejo es CALL con monto 0
        # (como el CALL con chips=0 del receptor KK). En cualquier
        # otro caso en que no se puede subir, sigue la regla
        # normal: CHECK si no hay nada que igualar, CALL si lo
        # hay.
        if limits.get("max_matchable_to") is None:
            fallback = "CALL"
        else:
            fallback = "CHECK" if to_call <= 0 else "CALL"
        return fallback, 0.0 if fallback == "CHECK" else call_amount, {
            "pedido": _money(amount), "tope": None,
            "accion": fallback,
            "motivo": "sin tope efectivo: nadie puede igualar",
        }
    cap_total = _money(cap_total)
    max_added = _money(cap_total - _money(street_bet))
    if _money(amount) <= max_added:
        # Piso legal (ronda 6, 2026-12-05): el recorte de siempre
        # solo miraba el TOPE; una subida cuyo TOTAL de calle
        # (apuesta de calle + añadido) queda BAJO el mínimo legal
        # salía tal cual, y el propio receptor la rechazaría
        # SUBIDA_ILEGAL (resistencia final: el arnés cazó el
        # consejo bajo el mínimo en el torneo, mano 20). Si el
        # total no llega al mínimo y NO es el all-in del héroe
        # (el all-in corto SÍ es legal: ``table_session`` lo
        # acepta expresamente), el añadido se ajusta al mínimo
        # legal — la intención de subir se conserva con el tamaño
        # legal menor —; si el mínimo no es alcanzable (supera el
        # tope efectivo, o supera lo que el héroe puede poner sin
        # ser su all-in exacto), la subida cae a igualar/pasar,
        # como en el resto de la función.
        min_total = limits.get("min_raise_to")
        all_in_to = limits.get("all_in_to")
        total = _money(_money(street_bet) + _money(amount))
        if min_total is not None \
                and total < _money(min_total) \
                and (all_in_to is None
                     or total != _money(all_in_to)):
            min_added = _money(_money(min_total)
                               - _money(street_bet))
            if min_added <= max_added \
                    and (all_in_to is None
                         or _money(min_total) <= _money(all_in_to)):
                return action, float(min_added), {
                    "pedido": _money(amount), "tope": cap_total,
                    "accion": action,
                    "motivo": "subida ajustada al mínimo legal",
                    "minimo": _money(min_total),
                }
            fallback = "CHECK" if to_call <= 0 else "CALL"
            return fallback, \
                0.0 if fallback == "CHECK" else call_amount, {
                    "pedido": _money(amount), "tope": cap_total,
                    "accion": fallback,
                    "motivo": "el mínimo legal no es alcanzable",
                    "minimo": _money(min_total),
                }
        return action, amount, None
    min_total = limits.get("min_raise_to")
    if (max_added <= call_amount
            or (min_total is not None
                and cap_total < _money(min_total))):
        # Recortar deja de ser subida: el tope no supera la
        # apuesta vigente, o queda por debajo de la subida mínima
        # sin ser el all-in del héroe (el all-in corto sí es
        # legal, pero aquí el tope no es el all-in del héroe:
        # su stack es mayor que el añadido capado).
        fallback = "CHECK" if to_call <= 0 else "CALL"
        return fallback, 0.0 if fallback == "CHECK" else call_amount, {
            "pedido": _money(amount), "tope": cap_total,
            "accion": fallback,
            "motivo": "el tope efectivo no deja subida legal",
        }
    return action, float(max_added), {
        "pedido": _money(amount), "tope": cap_total,
        "accion": action,
        "motivo": "subida recortada al máximo legal",
    }


def position_name(occupied: list[int], button, seat: int):
    """Nombre de posición del asiento entre los OCUPADOS de la mesa.

    Botón muerto (Hugo, 2026-12-03): si el botón está en un asiento
    VACÍO (el del botón se salió), el botón se QUEDA ahí y la rotación
    lo incluye como BTN (no es un jugador): el siguiente ocupado es
    la ciega chica. Sin esto, el botón muerto se tomaba como si
    estuviera en el primer ocupado y la ciega chica salía marcada
    como BTN.
    """
    if button is None or seat not in occupied:
        return None
    order = sorted(occupied)
    if button in order:
        rotated = order[order.index(button):] + order[:order.index(button)]
    else:
        seats = sorted(order + [button])
        start = seats.index(button)
        rotated = seats[start:] + seats[:start]
    if seat not in rotated:
        return None
    names = _POSITION_TABLE.get(len(rotated))
    if names is None:
        return None
    return names[rotated.index(seat)]


class _TableFeed:
    """Seguimiento del enchufe de UNA mesa (secuencia y fase)."""

    def __init__(self) -> None:
        self.session_id = None
        self.last_seq = 0
        self.phase = "idle"  # idle | hand
        self.hand_id = None
        #: Época de manos (ronda 6, 2026-12-05): ordinal de
        #: apertura de cada hand_id visto en esta mesa y la
        #: última mano abierta. Es la referencia contra la que
        #: se detecta el RETROCESO de mano: una pantalla que
        #: vuelve de una reconexión reanuda con su contador de
        #: mano reiniciado y sus etiquetas viejas no pueden
        #: arrastrar la mano canónica hacia atrás (la mesa moría
        #: desde la mano 49 de la resistencia final: la mano 1
        #: fantasma se abría sobre la 49 viva y todo evento real
        #: moría MANO_DISTINTA, sin resync posible).
        self.hand_ordinals: dict[str, int] = {}
        self.hand_ordinal_seq = 0
        self.last_hand_id = None
        self.hero_cards: list[str] = []
        # Boards de la mano: UNA lista por board, por separado y en
        # orden (doble board, §12). ``board`` (abajo) es la vista del
        # primer board, por compatibilidad con board sencillo.
        self._boards: list[list[str]] = [[]]
        self.known_cards: dict[int, list[str]] = {}
        #: Acciones del héroe rechazadas por
        #: CARTAS_HEROE_AUSENTES en el camino de UN alimentador
        #: (sin unión): el rechazo no deja rastro en ningún otro
        #: sitio y la acción ES la verdad (el héroe ya actuó en
        #: la realidad), así que se anotan para reaplicarlas en
        #: cuanto sus cartas lleguen (ver _replay_hero_actions).
        #: En la unión NO se usa: ahí la acción vive en su slot
        #: de voto, que queda diferido hasta que las cartas
        #: aterricen.
        self.hero_actions_sin_cartas: list[dict] = []
        #: Partes del DESCRIPTOR declaradas por los snapshots de la
        #: sesión (lo que la mesa no guarda: formato y ciega chica;
        #: variante/boards/ciega grande se leen de la mesa misma).
        self.declared: dict = {}
        #: Tipo de mano EFECTIVO de la mano en curso (v2.5):
        #: "normal" / "bomba" / "pozo_fold" — la etiqueta del
        #: hand_start o del snapshot, con la regla declarada de la
        #: mesa como respaldo (docs/peticion_tipos_de_mano.md).
        #: ``hand_kind_raw`` guarda una etiqueta NO reconocida, tal
        #: cual llegó, para que quede visible y se clasifique.
        self.hand_kind: str | None = None
        self.hand_kind_raw = None
        #: Regla de manos especiales declarada por la mesa en los
        #: snapshots (``special_hands``), tal cual llegó.
        self.special_hands: dict = {}
        #: Bloque de torneo declarado por los snapshots (v2.10):
        #: campo y premios del torneo en curso
        #: (``players_remaining``, ``places_paid``,
        #: ``prizes_buyins``), tal cual llegó. Es el dato que la
        #: capa ICM / burbuja consume; sin bloque no hay capa.
        self.tournament: dict | None = None
        #: Datos lentos por asiento, capturados de los snapshots
        #: (v2.5): identidad (player_id), estadísticas CRUDAS de la
        #: sala y estado (conectado/desconectado/sentado fuera).
        #: Se guardan; el cerebro aún no los consume en vivo.
        self.players: dict[int, dict] = {}
        #: Veredicto de patrón de la ÚLTIMA mano cerrada: la
        #: etiqueta declarada contra el patrón observado (alarma,
        #: nunca bloqueo — petición de tipos, punto 6).
        self.pattern_check: dict | None = None
        #: Último consejo calculado y disponible para el héroe
        #: (mano 20, mesa 14, 2026-12-04): {hand_id, street, seat,
        #: action, amount} — la referencia contra la que se
        #: detecta si el héroe jugó distinto al consejo
        #: (desviación). Se actualiza en ``_advice_if_hero_turn``
        #: y ``_advice_for_stream`` cada vez que hay consejo
        #: disponible; son los valores ya recortados (los que
        #: viajan a la APK).
        self.last_advice: dict | None = None
        #: Caché del consejo por firma de estado (falla 4a del
        #: diagnóstico CC, integración 2026-12-05): {asiento:
        #: (firma, resultado)} — si el estado canónico no cambió
        #: desde el último cálculo (misma firma de
        #: ``_firma_estado_consejo``), ``advice()`` sirve el
        #: consejo guardado y NO repite el Monte Carlo; cualquier
        #: cambio real del estado (o de marcha/modelo) cambia la
        #: firma y fuerza el recálculo.
        self.advice_cache: dict[int, tuple] = {}
        #: Desviaciones del héroe respecto al consejo en la sesión
        #: (mano 20, mesa 14, 2026-12-04): lista de {hand_id,
        #: street, seat, consejo, real} — el héroe jugó distinto
        #: a lo aconsejado («este era el consejo y tú hiciste
        #: esto», como la APK vieja). Se anota en la bitácora
        #: (note "desviacion") y se expone en status() para el
        #: panel; no bloquea nada, es solo un registro.
        self.deviations: list[dict] = []
        #: Registro de PUERTAS del consejo (ronda 7, 2026-12-05):
        #: cada vez que ``advice()`` (o quien pide consejo por una
        #: pantalla) no produce consejo, la puerta que lo frenó
        #: deja aquí su motivo estructurado — era la queja nº 2
        #: del brief original (las diez puertas «not available»
        #: no dejaban rastro y una pantalla podía quedar muda
        #: toda la sesión sin que nadie supiera por qué puerta).
        #: ``advice_gate_counts`` acumula TODAS las negativas por
        #: código; ``advice_gate_log`` guarda la PRIMERA de cada
        #: (mano, asiento, código) — el rastro legible sin la
        #: inundación de los refrescos — y se vuelca también a la
        #: bitácora de la mesa (note «consejo_puerta») y al log
        #: persistente del enchufe. Solo registra: el consejo que
        #: se devuelve es exactamente el de siempre.
        self.advice_gate_log: deque = deque(maxlen=1000)
        self.advice_gate_counts: dict[str, int] = {}
        self._advice_gate_seen: set = set()
        self._advice_gate_hand = None
        self.accepted = 0
        self.rejected = 0
        self.duplicates = 0
        self.log: deque = deque(maxlen=200)
        #: Unión multialimentador: inerte (sin flujos) hasta que
        #: llega el primer evento con «source_screen»; el camino
        #: de un solo alimentador no la consulta.
        self.union: UnionTableState = UnionTableState()

    # -- boards: una lista por board; «board» = el primero ---------
    @property
    def board(self) -> list[str]:
        return self._boards[0] if self._boards else []

    @board.setter
    def board(self, value) -> None:
        if self._boards:
            self._boards[0] = list(value)
        else:
            self._boards = [list(value)]

    @property
    def boards(self) -> list[list[str]]:
        return self._boards

    @boards.setter
    def boards(self, value) -> None:
        boards = [list(b) for b in value] if value else [[]]
        self._boards = boards

    def reset_boards(self, num_boards: int) -> None:
        self._boards = [[] for _ in range(max(1, int(num_boards)))]

    def reset_tracking(self) -> None:
        """Olvida sesión/secuencia/fase (la MESA no se toca).

        Los datos de MESA (``special_hands``, ``players``,
        ``pattern_check``) NO se olvidan: son capturas de la
        mesa, no de la sesión."""
        self.session_id = None
        self.last_seq = 0
        self.phase = "idle"
        self.hand_id = None
        self.hand_ordinals = {}
        self.hand_ordinal_seq = 0
        self.last_hand_id = None
        self.hero_cards = []
        self.hero_actions_sin_cartas = []
        self._boards = [[]]
        self.known_cards = {}
        self.declared = {}
        self.hand_kind = None
        self.hand_kind_raw = None
        self.advice_gate_log = deque(maxlen=1000)
        self.advice_gate_counts = {}
        self._advice_gate_seen = set()
        self._advice_gate_hand = None

    def note(self, kind: str, detail: dict) -> None:
        entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind}
        entry.update(detail)
        self.log.append(entry)

    def status(self, mode: str) -> dict:
        boards = [list(b) for b in self._boards]
        result = {
            "mode": mode,
            "session": self.session_id,
            "last_seq": self.last_seq,
            "expected_seq": self.last_seq + 1,
            "phase": self.phase,
            "hand_id": self.hand_id,
            "hand_kind": self.hand_kind,
            "hand_kind_raw": self.hand_kind_raw,
            "special_hands": self.special_hands,
            "tournament": self.tournament,
            "players": {str(s): dict(p) for s, p in self.players.items()},
            "pattern_check": self.pattern_check,
            "last_advice": dict(self.last_advice)
            if self.last_advice else None,
            "deviations": [dict(d) for d in self.deviations],
            "hero_cards_known": bool(self.hero_cards),
            "board": list(self.board),
            "boards": boards,
            "board2": list(boards[1]) if len(boards) > 1 else None,
            "num_boards": len(boards),
            "double_board": len(boards) == 2,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "duplicates": self.duplicates,
            "log": list(self.log)[-25:],
        }
        # La unión solo aparece en la foto cuando está ACTIVA
        # (llegó al menos un flujo con «source_screen»): con un
        # solo alimentador la foto es la de siempre, bit a bit.
        # Sus ALARMAS viven aquí: visibles en la foto del enchufe.
        if self.union.active:
            result["union"] = self.union.status()
        return result


#: Tipos de mano que el receptor reconoce (v2.5; petición de
#: tipos de mano del Ingeniero, 2026-11-30).
HAND_KINDS = ("normal", "bomba", "pozo_fold")

#: Margen de seguridad v1 del modo pozo o fold, sobre el umbral
#: de equilibrio: se paga solo si la equity lo supera por esto.
#: Puerta v1, a medir — no es un default firmado.
POZO_SAFETY_MARGIN = 0.03


def _resolve_hand_kind(raw, special_hands):
    """Tipo EFECTIVO de una mano: (tipo, crudo_no_reconocido).

    La etiqueta manda. Una etiqueta NO reconocida no tumba la
    mano: la mano corre como «normal» y el crudo queda visible
    para clasificarlo (la regla de captura: reportar tal cual).
    Sin etiqueta, suple la regla declarada de la mesa SOLO si
    declara UN tipo y es permanente (``every`` 1 / «todas»):
    una regla periódica no puede suplir la etiqueta de una
    mano concreta. En cualquier otro caso, «normal».
    """
    if isinstance(raw, str) and raw.strip():
        kind = raw.strip().lower()
        if kind in HAND_KINDS:
            return kind, None
        return "normal", raw
    if isinstance(special_hands, dict):
        declared = [k for k in special_hands if k in HAND_KINDS]
        if len(declared) == 1:
            rule = special_hands.get(declared[0])
            every = rule.get("every") if isinstance(rule, dict) else None
            if every == 1 or (isinstance(every, str) and every.strip().lower()
                              in ("todas", "all", "siempre")):
                return declared[0], None
    return "normal", None


def _pattern_alerts(declared: str, log) -> list:
    """Etiqueta declarada vs patrón observado (v2.5).

    Devuelve ALERTAS — nunca bloquea: solo contradicciones
    claras, porque una mano corta de cualquier formato puede
    parecerse a otra (petición de tipos, punto 6: la etiqueta
    manda; el patrón es la alarma).
    """
    alerts: list[str] = []
    # El registro trae marcas de cambio de calle (seat None,
    # kind «street»): no son acciones de nadie y no cuentan.
    acts = [e for e in log if e.get("seat") is not None]
    pre = [e for e in acts if e["street"] == "preflop"]
    flop = [e for e in acts if e["street"] == "flop"]
    later = [e for e in acts if e["street"] in ("turn", "river")]
    voluntary_pre = [e for e in pre
                     if e["kind"] in ("call", "check", "raise")]
    flop_levels = {e["raise_to"] for e in flop
                   if e.get("raise_to") is not None}
    if declared == "pozo_fold":
        if len(flop_levels) > 1:
            alerts.append(
                "Etiquetada pozo_fold pero en el flop hubo más "
                "de un nivel de apuesta (alguien subió sobre el "
                "pago del pozo).")
        if later:
            alerts.append(
                "Etiquetada pozo_fold pero hubo acciones en "
                "turn/river (en ese formato se abren solos).")
    elif declared == "bomba":
        if voluntary_pre:
            alerts.append(
                "Etiquetada bomba pero hubo acciones "
                "voluntarias preflop (en bomba se va directo "
                "al flop).")
    elif declared == "normal" and flop:
        pot_at_flop = sum(float(e["amount"]) for e in pre)
        first_flop_bet = next(
            (float(e["amount"]) for e in flop
             if e["kind"] in ("raise", "bet")), None)
        if (first_flop_bet is not None and pot_at_flop > 0
                and abs(first_flop_bet - pot_at_flop) < 0.01
                and len(flop_levels) <= 1 and not later):
            alerts.append(
                "Sin etiqueta especial, pero el patrón parece "
                "pozo o fold (la apuesta del flop iguala el "
                "bote, sin subidas ni acción posterior): si la "
                "mesa es de ese formato, falta la etiqueta.")
    return alerts


def _street_for_board(board: list) -> str | None:
    """La calle que corresponde a la longitud de un board
    acumulado (0/3/4/5 → preflop/flop/turn/river), o None si
    la longitud no es una calle válida. Respaldo de
    ``cards_view`` cuando la sesión no está a mano: la misma
    regla que ``TableSession._street_index_for_length``."""
    return {0: "preflop", 3: "flop", 4: "turn", 5: "river"}.get(
        len(board) if isinstance(board, list) else -1)


class FeedHub:
    """El receptor del enchufe: un estado de seguimiento por mesa.

    El servidor inyecta cómo llegar a la mesa (``get_table``), a su
    sesión de mano (``get_session``), cómo resetear esa sesión cuando
    un snapshot cambia el elenco (``reset_session``), la foto completa
    (``get_photo``) y cómo subir la versión de la mesa tras aplicar un
    evento (``bump``). Así el receptor consume la mesa por las vías
    que ya existen y no reimplementa nada del núcleo.
    """

    def __init__(self, *, get_table, get_session, reset_session, get_photo,
                 bump=None, reseat=None, set_stacks=None,
                 set_big_blind=None, grow_table=None, seat_one=None,
                 config_path=None, advice_sims: int = 300,
                 log_path=None, historial_path=None, hand_recorder=None,
                 gear_store=None, set_variant=None,
                 holdem_model_store=None) -> None:
        self._get_table = get_table
        self._get_session = get_session
        self._reset_session = reset_session
        self._get_photo = get_photo
        self._bump = bump
        self._reseat_cb = reseat
        self._set_stacks_cb = set_stacks
        # Subida de nivel de torneo (v2.9): sin este cable, un
        # snapshot que declara otra ciega grande se rechaza como
        # siempre; con él, la declaración es un CAMBIO DE NIVEL
        # que se aplica a la mesa antes de reconstruir la sesión
        # — solo si el formato efectivo es «torneo» y la ciega
        # SUBE (corrección A-108; ver _validate_descriptor).
        self._set_big_blind_cb = set_big_blind
        # Crecimiento de mesa (v2.13): sin este cable, un snapshot
        # con un asiento más alto que los de la mesa se rechaza;
        # con él, la mesa CRECE hasta ese asiento (5..9) antes de
        # aplicar el snapshot.
        self._grow_table_cb = grow_table
        # Sentar UN asiento nuevo corroborado (vivo 2026-12-04, mesa
        # 13/14): sin este cable, la admisión es solo en memoria (la
        # sesión): la mano sigue, y el próximo snapshot fija el
        # roster del almacén. Con él, el asiento queda sentado en el
        # almacén como rival, con el stack mínimo que la acción
        # prueba (ver _admitir_asiento_nuevo).
        self._seat_one_cb = seat_one
        # Promoción a doble board (v2.14): sin este cable, un
        # snapshot que declara la variante _DB de una mesa sencilla
        # se rechaza como siempre (SNAPSHOT_INVALIDO); con él, la
        # declaración es la DETECCIÓN en juego del segundo board y
        # la mesa se enruta al cerebro de doble board (ver
        # _ev_snapshot). Solo vale sencilla -> _DB.
        self._set_variant_cb = set_variant
        self._advice_sims = advice_sims
        # Grabador de manos reales (observador puro, opcional):
        # docs/manos_reales.md. Sin grabador, el enchufe es el de
        # siempre, bit a bit.
        self._hand_recorder = hand_recorder
        self._recorder_errors = 0
        # Selector de marcha por asiento (docs/selector_marchas.md):
        # sin almacén inyectado, el consejo es el de siempre, bit a
        # bit (ninguna marcha se resuelve ni se anota).
        self._gear_store = gear_store
        # Modelos Shanky de Hold'em por asiento (2026-12-08,
        # docs/enchufe_perfiles_shanky.md): sin almacén inyectado,
        # el consejo de Hold'em es el de siempre, bit a bit (la
        # ruta de marchas -> holdem_brain). Con almacén, un
        # asiento con modelo SHANKY_* lo decide el intérprete
        # PPL; el resto sigue por la ruta de siempre.
        self._holdem_model_store = holdem_model_store
        self._lock = threading.RLock()
        self._feeds: dict[int, _TableFeed] = {}
        #: Hilo barredor perezoso de la unión (redisparo del
        #: consejo, 2026-12-03): se arranca SOLO cuando un slot
        #: queda pendiente (una sola pantalla reportó un dato
        #: público con 3+ flujos) y barre los slots vencidos
        #: cada segundo aunque no llegue ningún evento ni nadie
        #: pregunte. Demonio con weakref al hub: no impide la
        #: salida del proceso y muere con el hub (un hilo por
        #: hub, nunca acumulados).
        self._union_sweeper_started = False
        self._union_sweeper_thread = None
        #: Guarda de reentrada del refresco de consejos de la
        #: unión: mientras se evalúan los consejos de todas las
        #: pantallas de una mesa, ``advice()`` no vuelve a barrer
        #: slots (el barrido ya ocurrió y reentrar sería
        #: recursivo).
        self._en_refresco_consejos = False
        self._config_path = Path(config_path) if config_path else None
        self._log_path = Path(log_path) if log_path else None
        # Historial de bugs (docs/historial_bugs.md): sin ruta no
        # se registra nada (las pruebas que no lo piden no lo ven).
        self._historial_path = (Path(historial_path)
                                if historial_path else None)
        self._modes: dict[int, str] = {}
        # Interruptor de vista de compañeros (prueba de Hugo,
        # 2026-12-03): con la vista PRENDIDA (default) el juego
        # en equipo es el de siempre; con la vista APAGADA el
        # cerebro NO conoce las cartas de los compañeros y NO
        # sabe que son compañeros — los trata como rivales
        # desconocidos — y el panel no muestra sus cartas. Vive
        # en el mismo feed_config.json que los modos de fuente;
        # la persistencia es cortesía y la memoria manda (igual
        # que los modos). Sin archivo, o ilegible, o sin la
        # clave: PRENDIDO (el comportamiento de hoy).
        self._vista_companeros = True
        if self._config_path is not None:
            try:
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                for key, value in (raw.get("tables") or {}).items():
                    if value in MODES:
                        self._modes[int(key)] = value
                valor = raw.get("vista_companeros", True)
                if isinstance(valor, bool):
                    self._vista_companeros = valor
            except (OSError, ValueError, AttributeError):
                self._modes = {}  # config ilegible: todo manual (el default seguro)
                self._vista_companeros = True

    # ------------------------------------------------------------------
    # interruptor de fuente
    # ------------------------------------------------------------------
    def mode(self, table_id: int) -> str:
        return self._modes.get(int(table_id), MODE_MANUAL)

    # ------------------------------------------------------------------
    # interruptor de vista de compañeros
    # ------------------------------------------------------------------
    def vista_companeros(self) -> bool:
        """¿El cerebro ve las cartas de los compañeros?

        PRENDIDO (default): el juego en equipo es el de siempre
        (las cartas del compañero viajan al consejo y el panel
        las muestra en vivo). APAGADO (prueba de Hugo): el
        consejo no recibe manos de compañero — la capa de equipo
        se apaga y sus cartas dejan de estar muertas en el mazo
        — y el panel no muestra las cartas del equipo.
        """
        return bool(self._vista_companeros)

    def set_vista_companeros(self, enabled: bool) -> dict:
        """Prende o apaga la vista de compañeros.

        Reversible sin tocar código: queda guardado en
        feed_config.json y entra en el siguiente consejo y en
        la siguiente vista en vivo, sin reiniciar ni re-sentar
        a nadie (la mano en curso sigue con el consejo que ya
        se dio; el cambio vale desde el siguiente consejo).
        """
        if not isinstance(enabled, bool):
            raise FeedError(
                "VISTA_COMPANEROS_INVALIDA",
                "«vista_companeros» debe ser true o false.")
        with self._lock:
            self._vista_companeros = enabled
            self._save_config()
        return {"vista_companeros": bool(self._vista_companeros)}

    def set_mode(self, table_id: int, mode: str) -> dict:
        if mode not in MODES:
            raise FeedError(
                "MODO_INVALIDO",
                f"Modo de fuente desconocido: {mode!r} "
                f"(válidos: {', '.join(MODES)}).",
            )
        table_id = int(table_id)
        with self._lock:
            self._modes[table_id] = mode
            feed = self._feed(table_id)
            # Cambiar de fuente NO pierde la mesa: la sesión de mano
            # queda como está; solo se olvida el seguimiento de
            # secuencia (la fuente nueva arranca su sesión con un
            # snapshot o un hand_start, seq desde 1).
            feed.reset_tracking()
            # La unión también arranca de cero con la fuente nueva
            # (los flujos se re-registran con su snapshot); las
            # ALARMAS se conservan: son historial visible.
            feed.union.streams.clear()
            feed.union.slots.clear()
            feed.union.merged_cards.clear()
            feed.union.snapshot_fingerprint = None
            feed.union.last_snapshot_apply_seq = -1
            feed.union.primary_session = None
            feed.union.primary_hero_seat = None
            feed.union.last_canonical_event = None
            feed.note("mode", {"mode": mode})
            self._save_config()
        return self.status(table_id)

    def _save_config(self) -> None:
        """Guarda feed_config.json: el interruptor de vista de
        compañeros y los modos de fuente por mesa. La
        persistencia es cortesía; la memoria manda."""
        if self._config_path is None:
            return
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "vista_companeros": bool(self._vista_companeros),
                "tables": {str(k): v for k, v in sorted(self._modes.items())},
            }
            self._config_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass  # la persistencia es cortesía; la memoria manda

    def status(self, table_id: int) -> dict:
        table_id = int(table_id)
        with self._lock:
            feed = self._feed(table_id)
            result = feed.status(self.mode(table_id))
            result["descriptor"] = self._descriptor(table_id, feed)
            # Puertas del consejo (ronda 7): los motivos por los
            # que el cerebro NO aconsejó, por código y con el
            # rastro reciente — la foto que el vigilante y el
            # panel enseñan cuando una pantalla está muda.
            result["advice_gates"] = {
                "counts": dict(feed.advice_gate_counts),
                "recent": list(feed.advice_gate_log)[-100:],
            }
            if self._hand_recorder is not None:
                try:
                    rec = self._hand_recorder.status()
                except Exception as exc:  # el estado tampoco se rompe
                    rec = {"error": f"{type(exc).__name__}: {exc}"}
                rec["hub_errors"] = self._recorder_errors
                result["recorder"] = rec
            return result

    def cards_view(self, table_id: int) -> dict:
        """Cartas en vivo de una mesa: SOLO lo que el cerebro YA
        tiene del feed (nada nuevo se captura).

        Mesa (id, nombre, variante, ciega grande), calle, fase,
        hand_id, boards (uno por board) y, por asiento ocupado,
        su nombre, su tipo (yo/compañero/rival), sus cartas
        conocidas (o None si no las hay) y si ya se retiró. La
        calle y los retirados salen de la foto pública de la
        sesión de la mano en curso (su «street» y su «folded»
        por asiento); sin mano en curso, calle None, retirados
        en falso y cartas None (con el elenco si lo hay).

        SIN ninguna clave de apuestas: ni stack, ni street_bet /
        hand_bet, ni bote. Mesa inexistente → 404.
        """
        table_id = int(table_id)
        with self._lock:
            table = self._get_table(table_id)
            if table is None:
                raise FeedError(
                    "MESA_NO_EXISTE",
                    f"No existe la mesa nº {table_id} en el programa.",
                    status=404)
            feed = self._feed(table_id)
            # Sin mano en curso no hay boards que mostrar (el
            # seguimiento guarda un board vacío por defecto).
            boards = ([list(b) for b in feed.boards]
                      if feed.phase == "hand" else [])
            calle = None
            retirados: dict[int, bool] = {}
            if feed.phase == "hand":
                try:
                    foto = self._get_session(table).snapshot()
                    calle = foto.get("street")
                    for row in foto.get("seats") or []:
                        if isinstance(row, dict) \
                                and isinstance(row.get("seat"), int):
                            retirados[int(row["seat"])] = bool(
                                row.get("folded"))
                except Exception:
                    calle = None
                if calle not in STREET_NAMES:
                    # La sesión no está a mano: la calle se deriva
                    # de la longitud del primer board (0/3/4/5).
                    calle = _street_for_board(
                        boards[0] if boards else [])
            jugadores = []
            for row in table["seats"]:
                if row.get("kind") == "empty":
                    continue
                seat = int(row["seat"])
                cartas = feed.known_cards.get(seat)
                # Las cartas del equipo SÍ se muestran en el panel
                # (2026-12-04, Hugo: necesita ver las cartas de
                # cada jugador para verificar que el cerebro leyó
                # las correctas). El interruptor «vista_companeros»
                # solo gobierna el CONSEJO (advice(): con la vista
                # apagada, las cartas de los compañeros no se usan
                # en la decisión), no la vista del superadmin: el
                # panel es autenticado y las cartas ya están en el
                # feed (para validación de duplicados). Sin cartas
                # aún para la mano en curso, cartas es None («sin
                # cartas», no un valor inventado).
                jugadores.append({
                    "seat": seat,
                    "name": row.get("name") or "",
                    "kind": row.get("kind"),
                    "cartas": list(cartas) if cartas else None,
                    "folded": bool(retirados.get(seat, False)),
                })
            return {
                "mesa": {"id": table["id"], "name": table["name"],
                         "variant": table["variant"],
                         "big_blind": _money(table["big_blind"])},
                "calle": calle,
                "fase": feed.phase,
                "hand_id": feed.hand_id,
                "boards": boards,
                "jugadores": jugadores,
            }

    def _descriptor(self, table_id: int, feed: _TableFeed) -> dict:
        """El descriptor de la mesa (v2): qué mesa es.

        Variante, boards y ciega grande salen de la MESA creada en el
        programa (la fuente de verdad); formato y ciega chica son los
        que el alimentador declaró en su último snapshot aceptado
        (``None`` si aún no los declara).
        """
        variant = feed.declared.get("variant")
        boards = feed.declared.get("boards")
        bb = feed.declared.get("bb")
        try:
            table = self._get_table(table_id)
        except Exception:
            table = None
        if table is not None:
            variant = table["variant"]
            boards = num_boards_for_variant(variant)
            bb = _money(table["big_blind"])
        desc = {
            "variant": variant,
            "boards": boards,
            "format": feed.declared.get("format"),
            "sb": feed.declared.get("sb"),
            "bb": bb,
        }
        if feed.declared.get("display_factor") is not None:
            desc["display_factor"] = feed.declared["display_factor"]
        return desc

    def display_factor(self, table_id: int) -> float | None:
        """Factor de presentación de la mesa (unidad de pantalla
        por ficha del tráfico), o None si el snapshot no lo
        declaró: el consejo se muestra entonces en fichas del
        tráfico. Lo usa ``feed_server._cc_send_advice`` como
        respaldo cuando el dict de decisión aún no lo trae."""
        try:
            feed = self._feeds.get(int(table_id))
        except (TypeError, ValueError):
            return None
        if feed is None:
            return None
        return self._factor_pantalla(feed)

    @staticmethod
    def _factor_pantalla(feed) -> float | None:
        """Factor de presentación de la mesa (unidad de pantalla
        por ficha del tráfico).

        Primero el declarado por el snapshot/eventos; si la mesa
        no lo declaró (vivo 2026-12-04, mesa 14 PLO6_DB: el
        snapshot por indicios nació antes del primer RoundHint y
        el factor quedó en None, así que el overlay mostraba
        «CALL 15» en fichas de tráfico), el de su formato y
        variante: torneo 0.01; cash sencillo (PLO5/PLO6) 0.035;
        cash doble board (PLO6_DB) 0.03 — el factor del doble
        board es (blind/100)/sb = (3/100)/1 = 0.03, y Hugo lo
        confirmó en vivo 2026-12-04: el consejo de 96 tiene que
        decir 2.88, no 3.36. Sin formato conocido, None: el
        mensaje cae a las fichas del tráfico, nunca se rompe
        el envío."""
        factor = feed.declared.get("display_factor")
        if isinstance(factor, bool) \
                or not isinstance(factor, (int, float)) \
                or float(factor) <= 0:
            factor = None
        else:
            return float(factor)
        if feed.declared.get("tournament") is not None \
                or feed.declared.get("format") == "torneo":
            return 0.01
        if feed.declared.get("format") == "cash":
            variant = str(feed.declared.get("variant") or "").upper()
            if "_DB" in variant:
                return 0.03
            return 0.035
        return None

    def _anotar_factor_pantalla(self, table_id: int,
                                event: dict) -> None:
        """Declara el factor de pantalla de la mesa desde un evento
        que lo trae (el traductor lo anota en cada evento en cuanto
        se puede calcular). El primero vale; un factor inválido no
        se anota y nunca rompe nada."""
        factor = event.get("display_factor")
        if isinstance(factor, bool) \
                or not isinstance(factor, (int, float)) \
                or float(factor) <= 0:
            return
        try:
            feed = self._feed(int(table_id))
        except Exception:
            return
        if feed.declared.get("display_factor") is None:
            feed.declared["display_factor"] = float(factor)

    @staticmethod
    def _redondeo_pantalla(amount, factor) -> float:
        """Cantidad en unidad de pantalla, redondeada a 2 decimales
        con aritmética DECIMAL exacta (mitad-par): 15 x 0.035 son
        0.525 y la pantalla muestra 0.52; con float, 15*0.035 da
        0.52500000000000002 y redondea a 0.53 (vivo 2026-12-04,
        mesa 14). El mismo redondeo que ``cc_server.screen_amount``."""
        try:
            from decimal import Decimal, ROUND_HALF_EVEN
            return float(
                (Decimal(str(amount)) * Decimal(str(factor))).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_EVEN))
        except Exception:
            return round(float(amount) * float(factor), 2)

    def _display_pot(self, feed, snap) -> float | None:
        """Pozo en unidad de pantalla (2.1, no 60), si la mesa
        tiene el factor. El pozo interno sigue en fichas del
        tráfico; hacia afuera va convertido."""
        factor = self._factor_pantalla(feed)
        if factor is None:
            return None
        try:
            return self._redondeo_pantalla(snap["pot_total"], factor)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _decision_display(feed, decision: dict) -> dict:
        """El dict de decisión con su ``display_factor`` y su
        ``display_amount`` (la cantidad en unidad de pantalla), si
        la mesa tiene el factor: el puente CC muestra la cantidad
        en pantalla y ejecuta en fichas del tráfico. Sin factor,
        el dict sale tal cual (el mensaje cae a las fichas)."""
        factor = FeedHub._factor_pantalla(feed)
        if factor is None:
            return decision
        out = dict(decision)
        out["display_factor"] = float(factor)
        amount = out.get("amount")
        if isinstance(amount, (int, float)) \
                and not isinstance(amount, bool) and amount:
            out["display_amount"] = FeedHub._redondeo_pantalla(
                amount, factor)
        return out

    def _feed(self, table_id: int) -> _TableFeed:
        feed = self._feeds.get(table_id)
        if feed is None:
            feed = _TableFeed()
            self._feeds[table_id] = feed
        return feed

    # ------------------------------------------------------------------
    # barrido de slots vencidos de la unión (redisparo del consejo,
    # 2026-12-03)
    # ------------------------------------------------------------------
    def resolver_slots_vencidos(self, table_id=None) -> dict:
        """Resuelve los slots de unión VENCIDOS: pendientes con ≥1
        voto y edad mayor que ``UNION_PENDING_TIMEOUT_S`` (5 s).

        Cada slot se resuelve como si todos hubieran votado:
        mayoría si la hay; si no, la primera versión recibida, con
        alarmas a las versiones perdedoras (la misma regla del
        escape de ``total_voters >= n_streams``). Un slot cuya
        aplicación canónica falla (dato rancio: la mano ya cerró
        o cambió) NO se reintenta eternamente: queda como alarma
        ``union_slot_descartado`` y se elimina.

        Con ``table_id`` barre solo esa mesa; sin él, todas las
        mesas con unión activa. No rompe nunca: cada slot y cada
        mesa van envueltos por separado. Devuelve lo resuelto y
        lo descartado (para pruebas y para la foto del enchufe).

        Excepción (cartas tardías, Fase 1/2 del diagnóstico CC):
        un slot cuya aplicación falla con
        CARTAS_HEROE_AUSENTES NO es rancio — la acción es del
        héroe y sus cartas aún no aterrizan: queda DIFERIDO (no
        se descarta) y se aplica cuando las cartas lleguen. Y
        cada mesa que resolvió algo trae en ``advice_streams``
        los consejos que la aplicación abrió para OTRAS
        pantallas (el primer turno de la mano lo abre el voto
        ajeno o el vencimiento, no un evento del dueño).
        """
        resolved: list[dict] = []
        discarded: list[dict] = []
        consejos: dict = {}
        if table_id is not None:
            targets = [int(table_id)]
        else:
            targets = list(self._feeds.keys())
        with self._lock:
            for tid in targets:
                try:
                    feed = self._feeds.get(tid)
                    if feed is None or not feed.union.active:
                        continue
                    union = feed.union
                    resueltos_antes = len(resolved)
                    # Orden por mano (hallazgo α, ronda 4): los
                    # slots se recorren en orden de creación y,
                    # dentro de una mano, la cadena se FRENA en el
                    # primer slot que no se aplica (aún no vence o
                    # quedó diferido): resolver uno posterior
                    # validaría contra un estado al que le falta
                    # una acción anterior ya reportada. Un slot
                    # descartado NO frena: su hueco ya no existe y
                    # la cadena puede seguir.
                    #
                    # Cadena por vencimiento (ronda 8, E-1): una
                    # vez que la cabeza de la mano se resolvió
                    # POR VENCIMIENTO (o se descartó) en ESTE
                    # barrido, los slots siguientes de la mano se
                    # juzgan con el tope de cadena
                    # (UNION_CHAIN_TIMEOUT_S), no con el entero:
                    # en un tramo degradado cada slot pagaba sus
                    # 5 s en serie y el turno canónico llegaba
                    # 10–15 s tarde — el reingresado tras la
                    # recompra expiraba antes de ser alcanzado.
                    # Las reglas de aplicación no cambian.
                    manos_frenadas: set = set()
                    manos_en_cadena: set = set()
                    for slot in list(union.slots.values()):
                        if slot.hand_id in manos_frenadas:
                            continue
                        if slot.applied_fingerprint is not None:
                            continue
                        vencido = slot.is_expired(
                            UNION_PENDING_TIMEOUT_S) or (
                            slot.hand_id in manos_en_cadena
                            and bool(slot.versions)
                            and slot.age_seconds()
                            > UNION_CHAIN_TIMEOUT_S)
                        if not vencido:
                            manos_frenadas.add(slot.hand_id)
                            continue
                        if union.slots.get(
                                (slot.hand_id, slot.index)) is not slot:
                            continue
                        info = {"table": tid, "hand_id": slot.hand_id,
                                "index": slot.index}
                        try:
                            self._union_resolve_slot(tid, feed, slot)
                        except Exception as exc:
                            if isinstance(exc, FeedError) and \
                                    exc.code == \
                                    "CARTAS_HEROE_AUSENTES":
                                if not slot.diferido_sin_cartas:
                                    slot.diferido_sin_cartas = True
                                    union.note_alarm(
                                        "union_slot_diferido",
                                        {"hand_id": slot.hand_id,
                                         "index": slot.index,
                                         "message": "La acción es "
                                                    "del héroe y sus "
                                                    "cartas aún no "
                                                    "llegan: el slot "
                                                    "queda diferido, "
                                                    "no descartado; "
                                                    "se aplica al "
                                                    "aterrizar las "
                                                    "cartas."})
                                    feed.note(
                                        "union_slot_diferido", info)
                                # Diferido = la cadena de ESTA
                                # mano se frena aquí (orden, ronda
                                # 4): los slots posteriores no se
                                # resuelven en este barrido.
                                manos_frenadas.add(slot.hand_id)
                                continue
                            union.slots.pop(
                                (slot.hand_id, slot.index), None)
                            manos_en_cadena.add(slot.hand_id)
                            union.note_alarm(
                                "union_slot_descartado",
                                {"hand_id": slot.hand_id,
                                 "index": slot.index,
                                 "error": f"{type(exc).__name__}: {exc}",
                                 "message": "El slot vencido no se "
                                            "pudo aplicar (dato rancio: "
                                            "la mano ya cerró o cambió): "
                                            "se descarta, no se "
                                            "reintenta."})
                            feed.note("union_slot_descartado", info)
                            discarded.append(info)
                        else:
                            manos_en_cadena.add(slot.hand_id)
                            resolved.append(info)
                    if len(resolved) > resueltos_antes:
                        # La aplicación pudo abrir el turno del
                        # héroe de otra pantalla: su consejo se
                        # evalúa y sale en este mismo barrido.
                        disp = self._union_consejos_disponibles(
                            tid, feed)
                        if disp:
                            consejos[tid] = disp
                except Exception:
                    # Una mesa rota no para el barrido de las demás.
                    continue
        return {"resolved": resolved, "discarded": discarded,
                "timeout_s": UNION_PENDING_TIMEOUT_S,
                "advice_streams": consejos}

    def _ensure_union_sweeper(self) -> None:
        """Arranca el hilo barredor perezoso de la unión (una sola
        vez por hub): demonio que cada 1 s barre los slots
        vencidos aunque no llegue ningún evento ni nadie pregunte
        — es lo que desatasca el caso automático, donde el héroe
        no actúa sin consejo y la sala no manda nada más.

        El hilo solo guarda un weakref al hub: no lo mantiene
        vivo (muere con él) ni impide la salida del proceso.
        Se llama con el lock del hub tomado (desde
        ``_union_public`` cuando un slot queda pendiente).
        """
        if self._union_sweeper_started:
            return
        self._union_sweeper_started = True
        ref = weakref.ref(self)

        def _loop():
            hub = None
            while True:
                time.sleep(1.0)
                hub = ref()
                if hub is None:
                    return
                try:
                    hub.resolver_slots_vencidos()
                except Exception:
                    pass
                # La referencia se SUELTA antes de dormir: si se
                # quedara en la variable local durante el sleep,
                # el weakref nunca moriría (el marco del hilo la
                # retiene) y el hilo —y el hub entero— vivirían
                # para siempre (fuga de un hilo por hub cerrado).
                hub = None

        thread = threading.Thread(
            target=_loop, name="feed-union-sweeper", daemon=True)
        thread.start()
        self._union_sweeper_thread = thread

    # ------------------------------------------------------------------
    # bitácora persistente de rechazos (la del enchufe, en disco)
    # ------------------------------------------------------------------
    def _log_rejection(self, table_id: int, event, code: str, message: str) -> None:
        if self._log_path is None:
            return
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            entry = {
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "table": table_id,
                "code": code,
                "message": message,
                "event_type": event.get("type") if isinstance(event, dict) else None,
                "seq": event.get("seq") if isinstance(event, dict) else None,
            }
            with self._log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------------
    # registro de puertas del consejo (ronda 7, 2026-12-05)
    # ------------------------------------------------------------------
    def _registrar_puerta_consejo(self, table_id, feed, target,
                                  codigo: str, note: str,
                                  **extra) -> None:
        """Deja rastro estructurado de una NEGATIVA de consejo.

        La queja nº 2 del brief original: las puertas «not
        available» de ``advice()`` no dejaban rastro — una
        pantalla podía quedar muda toda la sesión (el entrante
        del torneo largo, la pantalla apagada desde la mano 2
        de la ronda 6) sin que ningún log dijera qué puerta la
        frenaba ni con qué estado. Desde esta ronda, TODA
        negativa queda registrada con su código, el asiento, la
        mano y el estado que la explica:

        - en los contadores de la mesa (``advice_gate_counts``:
          TODAS las negativas, por código);
        - en el registro legible de la mesa
          (``advice_gate_log`` + note «consejo_puerta»): solo la
          PRIMERA negativa de cada (mano, asiento, código) —
          el refresco de la unión pregunta por todas las
          pantallas en cada evento y sin este filtro el rastro
          se inundaría de «no es su turno»;
        - en el log persistente del enchufe (la misma ruta de
          ``_log_rejection``), con ``kind: advice_gate``.

        SOLO registra: nunca lanza y nunca toca el consejo que
        se devuelve — el comportamiento es bit a bit el de
        siempre.
        """
        try:
            if feed is None and table_id is not None:
                feed = self._feeds.get(int(table_id))
            entry = {
                "code": codigo,
                "seat": target,
                "hand_id": feed.hand_id if feed is not None else None,
                "note": note,
            }
            entry.update(extra)
            if feed is not None:
                feed.advice_gate_counts[codigo] = \
                    feed.advice_gate_counts.get(codigo, 0) + 1
                if feed._advice_gate_hand != feed.hand_id:
                    feed._advice_gate_hand = feed.hand_id
                    feed._advice_gate_seen = set()
                clave = (feed.hand_id, target, codigo)
                if clave in feed._advice_gate_seen:
                    return
                feed._advice_gate_seen.add(clave)
                registro = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "table": table_id, **entry}
                feed.advice_gate_log.append(registro)
                feed.note("consejo_puerta", dict(entry))
            else:
                registro = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "table": table_id, **entry}
            if self._log_path is not None:
                try:
                    self._log_path.parent.mkdir(
                        parents=True, exist_ok=True)
                    with self._log_path.open("a",
                                             encoding="utf-8") as fh:
                        fh.write(json.dumps(
                            {"kind": "advice_gate", **registro},
                            ensure_ascii=False) + "\n")
                except OSError:
                    pass
        except Exception:
            pass

    def _registrar_incidente(self, event, exc) -> None:
        """Un rechazo de los que paran la mano va al historial de
        bugs (docs/historial_bugs.md): una línea por incidente, con
        usuario, roomid, gameid y mano cuando el evento los trae.
        Solo los códigos de CODIGOS_HISTORIAL; el resto es ruido
        operativo y se queda en la bitácora. Como el resto del
        registro, es secundario y NUNCA puede romper la mano.
        """
        if self._historial_path is None \
                or exc.code not in CODIGOS_HISTORIAL:
            return
        try:
            ctx = extraer_contexto(event)
            registrar_incidente(
                self._historial_path, tipo=exc.code,
                detalle=exc.message, usuario=ctx.get("usuario"),
                roomid=ctx.get("roomid"), gameid=ctx.get("gameid"),
                mano=ctx.get("mano"))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # entrada de eventos
    # ------------------------------------------------------------------
    def apply_event(self, event, *, internal: bool = False) -> tuple[int, dict]:
        """Aplica UN evento del contrato. Devuelve (status, payload).

        ``internal=True`` es la vía del alimentador sintético (modo
        prueba): salta la puerta de modo pero pasa por TODA la misma
        validación y aplicación que un evento externo.
        """
        if not isinstance(event, dict):
            return 400, {"ok": False, "error": {
                "code": "JSON_INVALIDO",
                "message": "El evento debe ser un objeto JSON."}}
        # Alias del emisor (v2.4, 2026-11-30, pedido del Ingeniero
        # para que su emisor entre sin traducir nombres):
        # «session_id» vale por «session» y «table_id» por «table»
        # cuando el campo canónico NO viene; si vienen los dos, el
        # canónico manda. La normalización es aquí, a la entrada,
        # para que todo lo demás (validación, bitácora, grabador)
        # vea siempre los nombres del contrato.
        if "session" not in event and isinstance(
                event.get("session_id"), str):
            event["session"] = event["session_id"]
        if "table" not in event and isinstance(
                event.get("table_id"), int) and not isinstance(
                event.get("table_id"), bool):
            event["table"] = event["table_id"]
        table_id = event.get("table")
        if isinstance(table_id, bool) or not isinstance(table_id, int):
            return 400, {"ok": False, "error": {
                "code": "JSON_INVALIDO",
                "message": "Falta «table» (el nº de mesa del programa, entero)."}}
        # Unión multialimentador: un evento con «source_screen»
        # pertenece a UN flujo de la unión (cada pantalla, su
        # emisor); sin ese campo, el camino es el de siempre.
        screen = None if internal else source_screen_of(event)
        with self._lock:
            # Factor de pantalla que viaja en el evento (2026-12-03,
            # mesa 6): el traductor lo anota en cada evento en cuanto
            # se puede calcular; aquí se declara en la mesa (el
            # primero vale) para que el consejo salga en números de
            # pantalla aunque el snapshot naciera sin él. Se anota
            # ANTES de aplicar el evento, para que quede declarado
            # aunque el evento se rechace después. Nunca rompe la
            # aplicación.
            self._anotar_factor_pantalla(table_id, event)
            try:
                if screen is not None:
                    result = self._apply_union_locked(
                        table_id, event, screen)
                else:
                    result = self._apply_locked(table_id, event,
                                                internal=internal)
            except FeedError as exc:
                feed = self._feed(table_id)
                feed.rejected += 1
                feed.note("rejected", {
                    "code": exc.code, "message": exc.message,
                    "type": event.get("type"), "seq": event.get("seq")})
                self._log_rejection(table_id, event, exc.code, exc.message)
                self._registrar_incidente(event, exc)
                payload = {
                    "ok": False,
                    "table": table_id,
                    "state_unchanged": True,
                    "error": {"code": exc.code, "message": exc.message},
                }
                if exc.needs_snapshot:
                    payload["error"]["needs_snapshot"] = True
                    payload["error"]["expected_seq"] = (
                        exc.expected_seq if exc.expected_seq is not None
                        else feed.last_seq + 1)
                try:
                    payload["state"] = self._get_photo(table_id)
                except Exception:
                    payload["state"] = None
                return exc.status, payload
        # El evento se aplicó: el grabador de manos reales observa
        # (docs/manos_reales.md). Fuera del lock y envuelto entero:
        # el registro es secundario y NUNCA puede romper la mano.
        # En la unión, lo que el grabador observa es el evento
        # CANÓNICO aplicado (una sola vez por dato, sin los
        # reportes duplicados de las demás pantallas).
        if screen is not None:
            canonical = self._feed(table_id).union.last_canonical_event
            if result[1].get("applied") and canonical is not None:
                self._notify_recorder(table_id, canonical, result[1])
        else:
            self._notify_recorder(table_id, event, result[1])
        return result

    def _notify_recorder(self, table_id: int, event: dict,
                         payload: dict) -> None:
        recorder = self._hand_recorder
        if recorder is None:
            return
        try:
            recorder.observe(table_id, event, payload)
        except Exception as exc:
            self._recorder_errors += 1
            try:
                with self._lock:
                    self._feed(table_id).note("recorder_error", {
                        "error": f"{type(exc).__name__}: {exc}",
                        "type": event.get("type"),
                        "seq": event.get("seq")})
            except Exception:
                pass

    def _apply_locked(self, table_id: int, event: dict, *, internal: bool):
        mode = self.mode(table_id)
        if not internal:
            if mode == MODE_MANUAL:
                raise FeedError(
                    "FUENTE_NO_ACTIVA",
                    "El enchufe de esta mesa está APAGADO (fuente: manual). "
                    "Activa la fuente «externa» en la sección Mesas del "
                    "programa para aceptar eventos.",
                    status=409)
            if mode == MODE_PRUEBA:
                raise FeedError(
                    "FUENTE_EN_PRUEBA",
                    "La fuente de esta mesa es la de PRUEBA (alimentador "
                    "sintético interno): los eventos externos no se "
                    "aceptan en este modo.",
                    status=409)
        elif mode != MODE_PRUEBA:
            raise FeedError(
                "FUENTE_NO_ACTIVA",
                "El alimentador sintético solo corre con la fuente en "
                "modo «prueba».",
                status=409)

        table = self._get_table(table_id)
        if table is None:
            raise FeedError("MESA_NO_EXISTE",
                            f"No existe la mesa nº {table_id} en el programa.",
                            status=404)
        feed = self._feed(table_id)

        etype = event.get("type")
        if etype not in EVENT_TYPES:
            raise FeedError(
                "TIPO_DESCONOCIDO",
                f"Tipo de evento desconocido: {etype!r} "
                f"(válidos: {', '.join(EVENT_TYPES)}).")
        session_id = event.get("session")
        if not isinstance(session_id, str) or not session_id.strip():
            raise FeedError(
                "JSON_INVALIDO",
                "Falta «session» (el identificador de tu sesión de "
                "alimentación, texto no vacío).")
        seq = event.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
            raise FeedError(
                "JSON_INVALIDO",
                "Falta «seq» válido: entero desde 1, +1 por evento, "
                "sin saltos, dentro de la misma sesión.")

        # Sesión y secuencia: la sesión nueva solo entra con snapshot
        # y seq=1 (resincronización completa); dentro de la sesión,
        # seq repetido = duplicado idempotente (ack sin reaplicar) y
        # seq saltado = fuera de orden (hay que resincronizar).
        fresh_session = False
        if feed.session_id is None or session_id != feed.session_id:
            if etype == "snapshot" and seq == 1:
                feed.reset_tracking()
                feed.session_id = session_id
                fresh_session = True
            else:
                raise FeedError(
                    "SESION_DISTINTA",
                    "La sesión del evento no es la sesión activa de la "
                    "mesa (o aún no hay ninguna): una sesión nueva solo "
                    "puede abrirse con un evento «snapshot» con seq=1.",
                    status=409, needs_snapshot=True)
        if not fresh_session:
            if seq <= feed.last_seq:
                feed.duplicates += 1
                feed.note("duplicate", {"type": etype, "seq": seq})
                return 200, {
                    "ok": True, "applied": False, "duplicate": True,
                    "table": table_id, "session": feed.session_id,
                    "seq": seq, "last_seq": feed.last_seq,
                    "state": self._get_photo(table_id),
                    "advice": self._advice_if_hero_turn(table_id),
                }
            if seq != feed.last_seq + 1:
                raise FeedError(
                    "SEQ_FUERA_DE_ORDEN",
                    f"Se esperaba seq={feed.last_seq + 1} y llegó "
                    f"seq={seq}: faltan eventos o la sesión se desfasó. "
                    "Resincroniza con un «snapshot».",
                    status=409, needs_snapshot=True)

        handler = {
            "snapshot": self._ev_snapshot,
            "hand_start": self._ev_hand_start,
            "hero_cards": self._ev_hero_cards,
            "board": self._ev_board,
            "action": self._ev_action,
            "hand_end": self._ev_hand_end,
            "seat_left": self._ev_seat_left,
        }[etype]
        detail = handler(table_id, table, feed, event)

        feed.last_seq = seq
        feed.accepted += 1
        feed.note("accepted", {"type": etype, "seq": seq})
        if self._bump is not None:
            self._bump(table_id)
        payload = {
            "ok": True, "applied": True, "table": table_id,
            "session": feed.session_id, "seq": seq, "last_seq": feed.last_seq,
            "detail": detail,
            "state": self._get_photo(table_id),
            "advice": self._advice_if_hero_turn(table_id),
        }
        return 200, payload

    # ------------------------------------------------------------------
    # UNIÓN MULTIALIMENTADOR (docs/union_multialimentador.md)
    #
    # Un evento con «source_screen» pertenece a UN flujo de la
    # unión: cada pantalla trae su sesión y su seq PROPIOS, su
    # snapshot con SU «yo» y sus eventos públicos duplicados. La
    # unión verifica en cruz lo público, fusiona lo privado y
    # habla con el receptor de siempre por UNA sesión canónica
    # (la de la primera pantalla) con eventos ya depurados: cada
    # dato público entra UNA sola vez. Las decisiones de la v1
    # están documentadas en feed_union.py y en el apéndice del
    # documento de diseño.
    # ------------------------------------------------------------------
    def _apply_union_locked(self, table_id: int, event: dict,
                            screen: str):
        mode = self.mode(table_id)
        if mode == MODE_MANUAL:
            raise FeedError(
                "FUENTE_NO_ACTIVA",
                "El enchufe de esta mesa está APAGADO (fuente: manual). "
                "Activa la fuente «externa» en la sección Mesas del "
                "programa para aceptar eventos.",
                status=409)
        if mode == MODE_PRUEBA:
            raise FeedError(
                "FUENTE_EN_PRUEBA",
                "La fuente de esta mesa es la de PRUEBA (alimentador "
                "sintético interno): los eventos externos no se "
                "aceptan en este modo.",
                status=409)
        table = self._get_table(table_id)
        if table is None:
            raise FeedError("MESA_NO_EXISTE",
                            f"No existe la mesa nº {table_id} en el programa.",
                            status=404)
        feed = self._feed(table_id)
        union = feed.union
        union.last_canonical_event = None
        # Barrido de vencidos en cada evento de unión (redisparo
        # del consejo, 2026-12-03): un slot que se quedó pendiente
        # con ≥1 voto y ya superó el tope se resuelve ANTES de
        # votar el evento nuevo, para que el dato no llegue tarde
        # a una mano que ya avanzó.
        self.resolver_slots_vencidos(table_id)
        etype = event.get("type")
        if etype not in EVENT_TYPES:
            raise FeedError(
                "TIPO_DESCONOCIDO",
                f"Tipo de evento desconocido: {etype!r} "
                f"(válidos: {', '.join(EVENT_TYPES)}).")
        session_id = event.get("session")
        if not isinstance(session_id, str) or not session_id.strip():
            raise FeedError(
                "JSON_INVALIDO",
                "Falta «session» (el identificador de tu sesión de "
                "alimentación, texto no vacío).")
        seq = event.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
            raise FeedError(
                "JSON_INVALIDO",
                "Falta «seq» válido: entero desde 1, +1 por evento, "
                "sin saltos, dentro de la misma sesión.")
        alias = event.get("screen_alias")
        if isinstance(alias, str) and alias and alias != screen:
            # A-115 (ronda 5): el resolutor del servidor reescribió
            # la identidad de esta pantalla a su letra (apareció o
            # cambió su asignación del panel) y anotó la identidad
            # anterior en «screen_alias»: su flujo migra a la letra
            # en vez de abrirse uno virgen condenado a
            # SESION_DISTINTA.
            union.migrar_flujo(session_id, alias, screen)
        stream = union.stream(session_id, screen)
        # Secuencia POR FLUJO: cada pantalla lleva la suya; un seq
        # repetido de ESE flujo es duplicado idempotente y uno
        # saltado pide SU resincronización, sin tocar a los demás.
        if stream.last_seq == 0:
            if not (etype == "snapshot" and seq == 1):
                exc = FeedError(
                    "SESION_DISTINTA",
                    "El flujo de esta pantalla aún no tiene sesión en "
                    "la unión: un flujo nuevo solo puede abrirse con "
                    "un evento «snapshot» con seq=1.",
                    status=409, needs_snapshot=True)
                exc.expected_seq = 1
                raise exc
        else:
            if seq <= stream.last_seq:
                stream.duplicates += 1
                feed.note("union_duplicate", {
                    "stream": stream.key, "type": etype, "seq": seq})
                dup = {
                    "ok": True, "applied": False, "duplicate": True,
                    "table": table_id, "session": session_id,
                    "source_screen": screen, "seq": seq,
                    "last_seq": stream.last_seq,
                    "union": union.status(),
                    "state": self._get_photo(table_id),
                    "advice": self._advice_for_stream(table_id, stream),
                }
                # Un duplicado también es una respuesta viva: si
                # el turno del héroe de OTRA pantalla está abierto
                # (su consejo nunca salió), sale aquí también.
                otros = {sc: adv for sc, adv in
                         self._union_consejos_disponibles(
                             table_id, feed).items()
                         if sc != screen}
                if otros:
                    dup["advice_streams"] = otros
                return 200, dup
            if seq != stream.last_seq + 1:
                exc = FeedError(
                    "SEQ_FUERA_DE_ORDEN",
                    f"Al flujo {stream.key} le toca seq="
                    f"{stream.last_seq + 1} y llegó seq={seq}: "
                    "resincroniza ESTA pantalla con un «snapshot».",
                    status=409, needs_snapshot=True)
                exc.expected_seq = stream.last_seq + 1
                raise exc
        # Realineación del flujo rezagado (ronda 6, 2026-12-05):
        # una pantalla que volvió con su contador de mano
        # reiniciado nombra manos VIEJAS en sus eventos. Su
        # hand_start no se vota (al resolverse el slot abriría la
        # mano fantasma sobre la viva: el envenenamiento de la
        # resistencia final) y el resto de sus datos de la mano
        # se re-etiquetan a la mano en curso: son datos DE ESTA
        # mano con la etiqueta de la anterior.
        extra = None
        if etype == "hand_start":
            extra = self._union_hand_start_rezagado(
                table_id, feed, stream, event)
        if extra is None:
            if etype in ("hero_cards", "board", "action",
                         "hand_end", "seat_left"):
                event = self._union_reescribir_rezago(
                    feed, stream, event)
            if etype == "snapshot":
                event = self._union_snapshot_rezagado(
                    feed, stream, event)
                extra = self._union_snapshot(table_id, table, feed,
                                             stream, event)
            elif etype == "hero_cards":
                extra = self._union_hero_cards(table_id, table, feed,
                                               stream, event)
            else:
                extra = self._union_public(table_id, table, feed,
                                           stream, event)
        stream.last_seq = seq
        stream.accepted += 1
        feed.note("union_accepted", {
            "stream": stream.key, "type": etype, "seq": seq,
            "applied": bool(extra.get("applied"))})
        # Refresco de consejos de la unión (primer turno, Fase 2
        # del diagnóstico CC): la aplicación canónica que este
        # evento disparó pudo abrir el turno del héroe de OTRA
        # pantalla — ese consejo se evalúa AHORA y viaja en este
        # mismo payload (``advice_streams``), no cuando su dueño
        # mande otro evento (tarde y rancio: su propia acción).
        # El de la pantalla que firma ya va en ``advice``, como
        # siempre (y se reutiliza el cálculo del refresco, sin
        # pagar dos veces el Monte Carlo).
        consejos = self._union_consejos_disponibles(table_id, feed)
        propio = consejos.get(screen)
        payload = {
            "ok": True, "table": table_id, "session": session_id,
            "source_screen": screen, "seq": seq,
            "last_seq": stream.last_seq,
            "union": union.status(),
            "state": self._get_photo(table_id),
            "advice": propio if propio is not None
                      else self._advice_for_stream(table_id, stream),
        }
        otros = {sc: adv for sc, adv in consejos.items()
                 if sc != screen}
        if otros:
            payload["advice_streams"] = otros
        payload.update(extra)
        return 200, payload

    def _apply_canonical(self, table_id: int, feed: _TableFeed,
                         canonical: dict) -> dict:
        """Aplica UN evento canónico (ya depurado por la unión) por
        el receptor de siempre y devuelve su payload.

        El evento canónico habla con la sesión primaria y con el
        seq que le toca en la sesión de la mesa. Si el receptor lo
        rechaza, el rechazo sube como FeedError con su código: la
        unión no aplica nada a medias, como manda el contrato.
        """
        canonical = dict(canonical)
        canonical.pop("source_screen", None)
        if canonical.get("type") == "snapshot" \
                and feed.session_id is not None \
                and feed.session_id != canonical.get("session"):
            # La unión toma la mesa: la sesión anterior (de un solo
            # alimentador, o de una unión anterior) se olvida y el
            # snapshot canónico abre la suya con seq=1.
            feed.reset_tracking()
        canonical["seq"] = feed.last_seq + 1
        _status, payload = self._apply_locked(table_id, canonical,
                                              internal=False)
        if not payload.get("ok"):
            err = payload.get("error") or {}
            raise FeedError(err.get("code", "ERROR_UNION"),
                            err.get("message", ""),
                            status=_status,
                            needs_snapshot=bool(err.get("needs_snapshot")))
        feed.union.last_canonical_event = dict(canonical)
        return payload

    def _union_alarm(self, feed: _TableFeed, kind: str, stream,
                     event: dict, detail: dict) -> dict:
        entry = feed.union.note_alarm(kind, {
            "stream": stream.key,
            "source_screen": stream.source_screen,
            "hero_seat": stream.hero_seat,
            "type": event.get("type"),
            "hand_id": event.get("hand_id"),
            **detail,
        })
        feed.note("union_alarma", {
            "kind": kind, "stream": stream.key,
            "type": event.get("type"),
            "hand_id": event.get("hand_id")})
        return entry

    def _canonical_snapshot(self, feed: _TableFeed, stream,
                            event: dict, merged_cards: dict) -> dict:
        """El snapshot CANÓNICO de la mesa unida, desde el snapshot
        de una pantalla: el héroe primario es el «yo»; los demás
        héroes de pantalla son «compañero»; el resto, lo declarado
        (un «yo» ajeno no primario se degrada a compañero: en la
        mesa del programa solo hay UN «yo»). Las cartas conocidas
        son la FUSIÓN de las privadas de todas las pantallas."""
        union = feed.union
        team = set(union.team_seats())
        if stream.hero_seat is not None:
            team.add(stream.hero_seat)
        seats = []
        cast_seats = set()
        for row in event.get("seats") or []:
            seat = row.get("seat")
            cast_seats.add(seat)
            declared = row.get("kind")
            if seat == union.primary_hero_seat:
                kind = "yo"
            elif seat in team:
                kind = "compañero"
            elif declared == "yo":
                kind = "compañero"
            else:
                kind = declared
            entry = {"seat": seat, "kind": kind,
                     "name": row.get("name"), "stack": row.get("stack")}
            for extra_key in ("player_id", "stats", "status"):
                if row.get(extra_key) is not None:
                    entry[extra_key] = row[extra_key]
            seats.append(entry)
        canonical = {
            "table": event.get("table"),
            "session": union.primary_session,
            "type": "snapshot",
            "seats": seats,
            "hand": None,
        }
        for field in ("variant", "boards", "format", "sb", "bb",
                      "big_blind", "display_factor", "special_hands",
                      "tournament"):
            if event.get(field) is not None:
                canonical[field] = event[field]
        # La capacidad declarada de la mesa (v2.13): el snapshot
        # dice cuántos lugares hay (RoomInfo.seatNum), no solo
        # cuántos jugadores hay sentados. El receptor la usa para
        # crecer la mesa aunque el asiento nuevo aún esté vacío.
        if event.get("num_seats") is not None:
            canonical["num_seats"] = event["num_seats"]
        hand = event.get("hand")
        if isinstance(hand, dict):
            chand = dict(hand)
            chand["known_cards"] = {
                str(seat): list(cards)
                for seat, cards in sorted(merged_cards.items())
                if seat in cast_seats
            }
            canonical["hand"] = chand
        return canonical

    def _merge_cards_into_feed(self, feed: _TableFeed, seat: int,
                               cards: list[str]) -> None:
        """Inyecta las cartas fusionadas de un asiento en el
        seguimiento en curso (cuando el snapshot que las trajo no
        se reaplica, para no rebobinar la mano)."""
        if feed.phase != "hand":
            return
        groups: dict[str, list[str]] = {}
        for j, b in enumerate(feed.boards):
            groups[f"board {j + 1}"] = list(b)
        for other, known in feed.known_cards.items():
            if other != seat:
                groups[f"asiento {other}"] = known
        groups[f"asiento {seat}"] = list(cards)
        self._check_no_duplicates(groups)
        if seat == feed.union.primary_hero_seat:
            if feed.hero_cards and sorted(feed.hero_cards) != sorted(cards):
                raise FeedError(
                    "CARTAS_YA_DECLARADAS",
                    "El héroe primario ya tenía cartas declaradas en "
                    "esta mano y las fusionadas no coinciden.",
                    status=409)
            feed.hero_cards = list(cards)
        feed.known_cards[seat] = list(cards)

    def _union_hand_start_rezagado(self, table_id: int,
                                   feed: _TableFeed, stream,
                                   event: dict):
        """El hand_start de un flujo REZAGADO (ronda 6,
        2026-12-05): nombra una mano anterior a la de referencia
        de la mesa. Devuelve el ``extra`` de confirmación si el
        evento queda absorbido por la realineación, o None si no
        es rezagado (el camino de siempre decide).

        Votarlo sería el envenenamiento: el slot se resolvería
        tarde o temprano y su aplicación canónica cerraría la
        mano viva para abrir la vieja (la mesa de la resistencia
        final murió así desde la mano 49, y la sonda de
        reingreso falló su vara: el que volvía 0/2 y los demás
        0/4). En su lugar: el hand_start se confirma contra la
        mano vigente y el flujo queda marcado rezagado — sus
        datos siguientes se re-etiquetan a la mano en curso al
        entrar (``_union_reescribir_rezago``).

        Con la mano viva, su índice público NO se mueve: el
        hand_start absorbido no es un dato de la mano canónica
        (ese ya lo votó antes de desconectarse), es un artefacto
        de su contador reiniciado — sumarle el índice lo
        desalinearía un slot entero y su siguiente dato real
        caería en un slot fantasma que acabaría aplicándose
        APARTE del bueno (la acción contada dos veces). Entre
        manos, queda ``esperando_apertura``: el avance llega
        cuando el hand_start canónico se aplique (ver
        ``_union_despues_de_aplicar``). Entre manos y SIN otra
        pantalla en la unión no se absorbe: un flujo solo no
        puede quedar condenado a que nadie abra la mano (su
        camino es el de siempre, con la guardia MANO_RETROCEDIDA
        del receptor como freno)."""
        hand_id = event.get("hand_id")
        if hand_id is None or hand_id == feed.hand_id:
            return None
        if not self._es_mano_retrocedida(feed, hand_id):
            return None
        if feed.phase != "hand" and len(feed.union.streams) <= 1:
            return None
        stream.hand_id_rezagado = hand_id
        feed.note("union_flujo_rezagado", {
            "stream": stream.key, "hand_id": hand_id,
            "hand_vigente": feed.hand_id or feed.last_hand_id})
        if feed.phase == "hand":
            stream.hand_id = feed.hand_id
            return {"applied": False, "union_confirmed": True,
                    "detail": {"union": "lagging_hand_start",
                               "type": "hand_start",
                               "hand_id": feed.hand_id,
                               "rezagado": hand_id}}
        stream.esperando_apertura = True
        return {"applied": False, "union_confirmed": True,
                "detail": {"union": "lagging_hand_start_idle",
                           "type": "hand_start",
                           "hand_id": hand_id,
                           "rezagado": hand_id}}

    def _union_reescribir_rezago(self, feed: _TableFeed, stream,
                                 event: dict) -> dict:
        """Re-etiqueta a la mano en curso un dato (cartas, board,
        acción, cierre) de un flujo rezagado (ronda 6): el dato
        ES de esta mano — la pantalla lo vio y lo reportó — pero
        su etiqueta nombra la mano vieja de su contador
        reiniciado. Sin re-etiquetar, el dato moría MANO_DISTINTA
        y la pantalla que volvió se quedaba sin cartas ni
        acciones en la mesa (y su cierre no cerraba nada). Con
        la etiqueta canónica, el dato vota y se aplica como el
        de cualquier pantalla. Un dato de una mano que no es ni
        la vigente ni una rezagada no se toca: el camino de
        siempre lo juzga."""
        hand_id = event.get("hand_id")
        if hand_id is None or feed.phase != "hand" \
                or hand_id == feed.hand_id:
            return event
        if not self._es_mano_retrocedida(feed, hand_id):
            return event
        stream.hand_id_rezagado = hand_id
        ev = dict(event)
        ev["hand_id"] = feed.hand_id
        feed.note("union_evento_realineado", {
            "stream": stream.key, "type": event.get("type"),
            "hand_id_rezagado": hand_id,
            "hand_vigente": feed.hand_id})
        return ev

    def _union_snapshot_rezagado(self, feed: _TableFeed, stream,
                                 event: dict) -> dict:
        """El snapshot de un flujo rezagado (ronda 6): su bloque
        de mano nombra la mano vieja. Se re-etiqueta SOLO el
        hand_id del bloque a la mano en curso, para que su
        huella pública sea comparable con la canónica; el resto
        del bloque (bote, apuestas, estados) sigue siendo el de
        su foto vieja y la comparación de siempre decide (lo
        normal: discrepancia y fusión de cartas, sin aplicar).
        La guardia MANO_RETROCEDIDA de ``_ev_snapshot`` queda
        como freno trasero si alguna vez coincidiera entero."""
        hand = event.get("hand")
        if not isinstance(hand, dict):
            return event
        hand_id = hand.get("hand_id")
        if hand_id is None or feed.phase != "hand" \
                or hand_id == feed.hand_id:
            return event
        if not self._es_mano_retrocedida(feed, hand_id):
            return event
        stream.hand_id_rezagado = hand_id
        ev = dict(event)
        bloque = dict(hand)
        bloque["hand_id"] = feed.hand_id
        ev["hand"] = bloque
        feed.note("union_snapshot_realineado", {
            "stream": stream.key, "hand_id_rezagado": hand_id,
            "hand_vigente": feed.hand_id})
        return ev

    def _union_snapshot(self, table_id: int, table: dict,
                        feed: _TableFeed, stream, event: dict) -> dict:
        union = feed.union
        seats_raw = event.get("seats")
        heroes = [row.get("seat") for row in seats_raw or []
                  if isinstance(row, dict) and row.get("kind") == "yo"]
        if len(heroes) != 1:
            raise FeedError(
                "MESA_SIN_HEROE",
                "El snapshot de una pantalla debe traer EXACTAMENTE "
                f"un asiento «yo» (el suyo); trae {len(heroes)}.")
        stream.hero_seat = heroes[0]
        # Flujo NUEVO que se suma con la mano ya en curso (ronda 3,
        # 2026-12-05): su índice público nace en 0, pero la mano ya
        # lleva datos en el registro de slots — si votara desde 0,
        # cada voto caería en el slot del dato ANTERIOR (ya
        # aplicado), el flujo quedaría desalineado toda la mano
        # (alarmas de discrepancia, ningún voto útil) y la mesa
        # volvería a depender del vencimiento de 5 s para avanzar.
        # Se alinea con el dato que sigue: el número de slots que
        # la mano ya tiene. Solo flujos frescos (este snapshot es
        # su PRIMER evento: accepted aún es 0 porque se incrementa
        # al volver de aquí): un flujo vivo que resincroniza con
        # un snapshot conserva su índice, que ya está alineado.
        if stream.accepted == 0 and feed.phase == "hand" \
                and feed.hand_id is not None:
            indices = [idx for (hid, idx) in union.slots
                       if hid == feed.hand_id]
            stream.public_index = (max(indices) + 1) if indices else 0
            stream.hand_id = feed.hand_id
        if union.primary_hero_seat is None:
            union.primary_hero_seat = stream.hero_seat
        # Cambio de asiento del héroe (2026-12-04, torneo mesa 12,
        # jugador1): el héroe pasa del asiento 2 al 6 (balanceo del
        # torneo / cambio de mesa con el mismo roomid) y el cerebro
        # se quedaba sin sus cartas mano tras mano
        # (CARTAS_HEROE_AUSENTES): el ``primary_hero_seat`` se fijaba
        # una sola vez y nunca se actualizaba, así que las cartas
        # del asiento nuevo no entraban en ``feed.hero_cards``
        # (``_merge_cards_into_feed`` solo las pone si el asiento
        # es el primario) y el snapshot con el elenco nuevo se
        # rechazaba como discrepancia (el reemplazo exige mayoría
        # y aquí solo se movió el héroe). La pantalla primaria es
        # la autoridad de SU asiento: si su «yo» cambió de asiento,
        # es un cambio de asiento, no una discrepancia.
        old_hero_seat = union.primary_hero_seat
        hero_moved = (
            old_hero_seat is not None
            and stream.session == union.primary_session
            and stream.source_screen == union.primary_source_screen
            and stream.hero_seat != old_hero_seat)
        if hero_moved:
            # El héroe primario se movió: el asiento nuevo es el
            # primario desde ahora, para que sus cartas (del
            # snapshot o del hero_cards que sigue) entren en
            # ``feed.hero_cards`` y el consejo vuelva en esta mano
            # o en la siguiente, sin reinicio. Las cartas viejas
            # del asiento anterior no valen para el nuevo.
            union.primary_hero_seat = stream.hero_seat
            feed.hero_cards = []
            feed.hero_actions_sin_cartas = []
            union.merged_cards.pop(old_hero_seat, None)
        # Cartas privadas que ESTA pantalla declara de su héroe en
        # la mano del snapshot: se fusionan (son su verdad privada).
        merged_new: dict[int, list[str]] = {}
        hand = event.get("hand")
        if isinstance(hand, dict):
            known_raw = hand.get("known_cards") or {}
            if isinstance(known_raw, dict):
                for key, raw in known_raw.items():
                    try:
                        seat = int(key)
                    except (TypeError, ValueError):
                        continue
                    if seat == stream.hero_seat:
                        merged_new[seat] = self._parse_cards(
                            raw, context=f"cartas del asiento {seat} "
                                         "del snapshot de la unión")
        fp = public_fingerprint(event)
        hand_present = isinstance(hand, dict)
        pending_merged = (dict(union.merged_cards) if hand_present
                          else {})
        pending_merged.update(merged_new)
        # ¿Se aplica el snapshot canónico? La primera vez, siempre.
        # Con la misma huella pública, solo si reaplicarlo no
        # rebobina la mano (nada entró desde el último snapshot, o
        # no hay mano en curso). Con huella distinta: si el
        # snapshot SOLO AÑADE asientos (cambio de elenco, regla
        # v2.13) también se aplica — con el mismo guarda de no
        # rebobinar — y la mesa crece; si no, NO se aplica
        # (alarma) — la parte pública ya aplicada manda.
        apply_it = False
        discrepancy = False
        growth = False
        growth_pending = False
        shrink = False
        shrink_pending = False
        promotion = False
        level_up = False
        level_up_pending = False
        replacement = False
        replacement_pending = False
        permutation = False
        permutation_pending = False
        stack_resync = False
        stack_resync_pending = False
        compound = None
        compound_pending = None
        reseat = False
        reseat_pending = False
        if union.snapshot_fingerprint is None:
            apply_it = True
        elif fp == union.snapshot_fingerprint:
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
        elif snapshot_is_variant_promotion(
                union.snapshot_fingerprint, event):
            # Promoción a doble board EN JUEGO (detección por
            # second_board): la mesa se declaró sencilla y el
            # snapshot re-emitido la declara _DB. Se aplica AUNQUE
            # haya mano en curso: el bloque hand del snapshot
            # reconstruye la mano en la variante nueva (es justo
            # lo que evita rebobinarla); el receptor la enruta al
            # cerebro de doble board y descarta la sesión sencilla.
            apply_it = True
            promotion = True
        elif snapshot_is_roster_growth(union.snapshot_fingerprint, event):
            # Cambio de elenco, no mala lectura: mismo descriptor,
            # mismo elenco con los mismos nombres, solo asientos
            # nuevos (los stacks y la mano no se comparan: cambian
            # durante el juego). Se aplica y la mesa crece.
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                growth = True
            else:
                # La mano está en curso: crecer ahora rebobinaría
                # la mano. El cambio espera al próximo snapshot
                # entre manos (entonces la regla lo aplica).
                growth_pending = True
                discrepancy = True
        elif snapshot_is_level_up(union.snapshot_fingerprint, event):
            # Subida de nivel del torneo (BlindStatusBRC): misma
            # mesa, mismo elenco, misma variante, ciegas MAYORES.
            # Se aplica y la mesa sube de nivel (la corrección
            # A-108 del receptor la fija como ciega vigente); sin
            # esta rama la unión la tomaba por discrepancia pública
            # y la mesa se quedaba con las ciegas del nivel viejo.
            # El mismo guarda que crecer/encoger: si la mano está
            # en curso, la subida espera al próximo snapshot entre
            # manos (entonces la regla la aplica).
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                level_up = True
            else:
                level_up_pending = True
                discrepancy = True
        elif snapshot_is_roster_shrink(union.snapshot_fingerprint, event):
            # Cambio de elenco, no mala lectura: mismo descriptor,
            # mismo elenco menos los que se fueron (los stacks y la
            # mano no se comparan: cambian durante el juego). Se
            # aplica y la mesa encoge (vivo 2026-12-03, mano #554:
            # el que se levantó en media mano ya no sale en la
            # mano siguiente; sin esta rama la unión lo dejaba en
            # alarma sin aplicar).
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                shrink = True
            else:
                # La mano está en curso: encoger ahora rebobinaría
                # la mano. El cambio espera al próximo snapshot
                # entre manos (entonces la regla lo aplica).
                shrink_pending = True
                discrepancy = True
        elif snapshot_is_roster_replacement(
                union.snapshot_fingerprint, event):
            # Reemplazo COMPLETO del elenco (balance de mesa de
            # torneo, 2026-12-03, jugador3): misma mesa, mismo
            # descriptor, pero el elenco cambió entero (ni crecer ni
            # encoger: el héroe cambia de asiento y los rivales son
            # otros). Se aplica y la mesa cambia de elenco. El mismo
            # guarda que crecer/encoger: si la mano está en curso,
            # el cambio espera al próximo snapshot entre manos
            # (entonces la regla lo aplica).
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                replacement = True
            else:
                replacement_pending = True
                discrepancy = True
        elif snapshot_is_roster_permutation(
                union.snapshot_fingerprint, event):
            # Permutación del elenco (ronda 6, 2026-12-05): los
            # mismos jugadores en los mismos asientos, con los
            # nombres cruzados — un INTERCAMBIO de asientos. Sin
            # esta rama no era ni crecimiento ni encogida ni
            # reemplazo (la mayoría conserva su asiento) y caía
            # en discrepancia PARA SIEMPRE: la atribución
            # canónica asiento↔pantalla nunca se realineaba con
            # la mesa repartida y la mesa se desincronizaba sin
            # reparación posible entre manos (resistencia final,
            # cash 1c, manos 76–81). Se aplica y la mesa
            # reasienta el elenco cruzado; el mismo guarda que
            # crecer/encoger: si la mano está en curso, la
            # permutación espera al próximo snapshot entre manos.
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                permutation = True
            else:
                permutation_pending = True
                discrepancy = True
        elif snapshot_is_stack_resync(
                union.snapshot_fingerprint, event):
            # Resincronización de stacks (ronda 7, 2026-12-05):
            # mismo descriptor, mismo elenco, misma mano pública;
            # SOLO cambiaron los stacks (recompra tras quebrar,
            # fichas devueltas, rebuy). Sin esta rama el snapshot
            # no encajaba en ninguna categoría — la huella incluye
            # los stacks y las de elenco no los comparan — y caía
            # en discrepancia PARA SIEMPRE: la sesión canónica se
            # quedaba con su contabilidad y el jugador recomprado
            # seguía en 0, sin turno ni consejo, con la mesa viva.
            # Se aplica con el mismo guarda de no rebobinar que
            # crecer/encoger: con la mano en curso espera al
            # próximo snapshot entre manos (el traductor lo
            # reemite en cada mano, antes del hand_start).
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                stack_resync = True
            else:
                stack_resync_pending = True
                discrepancy = True
        elif snapshot_change_facets(
                union.snapshot_fingerprint, event):
            # Cambio COMPUESTO (ronda 7, 2026-12-05): el
            # snapshot cambia dos o más dimensiones a la vez,
            # cada una por una vía conocida (elenco que crece Y
            # ciegas que suben — la entrada de un jugador al
            # inicio de un nivel de torneo —, elenco que cambia
            # Y stacks, etc.). Las ramas de arriba son de un
            # solo cambio y un compuesto no encajaba en
            # ninguna: caía en discrepancia y, como la huella
            # solo se actualiza al aplicar, la mesa canónica se
            # congelaba en la foto vieja PARA SIEMPRE (los
            # entrantes no existían en la sesión: sin turno ni
            # consejo, con la mesa viva). Se aplica con el
            # mismo guarda de no rebobinar que las demás: con
            # la mano en curso espera al próximo snapshot entre
            # manos.
            facets = snapshot_change_facets(
                union.snapshot_fingerprint, event)
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                compound = facets
            else:
                compound_pending = facets
                discrepancy = True
        elif hero_moved:
            # Cambio de asiento del héroe (2026-12-04, mesa 12):
            # el héroe primario se movió de asiento (el resto del
            # elenco casi no cambió, así que ni crecer/encoger ni
            # reemplazo lo cubren y caía en discrepancia). Se aplica
            # y la mesa mueve al héroe; el mismo guarda que
            # crecer/encoger: si la mano está en curso, el cambio
            # espera al próximo snapshot entre manos.
            if feed.phase != "hand" \
                    or feed.last_seq == union.last_snapshot_apply_seq:
                apply_it = True
                reseat = True
            else:
                reseat_pending = True
                discrepancy = True
        else:
            discrepancy = True
        if apply_it:
            canonical = self._canonical_snapshot(
                feed, stream, event, pending_merged)
            payload = self._apply_canonical(table_id, feed, canonical)
            union.snapshot_fingerprint = fp
            union.last_snapshot_apply_seq = feed.last_seq
            union.merged_cards = pending_merged
            detail = {"snapshot": "applied",
                      "union_snapshot": True,
                      "canonical_detail": payload.get("detail")}
            if growth:
                detail["roster_growth"] = True
            if shrink:
                detail["roster_shrink"] = True
            if promotion:
                detail["variant_promotion"] = True
            if level_up:
                detail["level_up"] = True
            if replacement:
                detail["roster_replacement"] = True
            if permutation:
                detail["roster_permutation"] = True
            if stack_resync:
                detail["stack_resync"] = True
            if compound:
                detail["compound_change"] = True
                if compound.get("growth"):
                    detail["roster_growth"] = True
                if compound.get("shrink"):
                    detail["roster_shrink"] = True
                if compound.get("replacement"):
                    detail["roster_replacement"] = True
                if compound.get("permutation"):
                    detail["roster_permutation"] = True
                if compound.get("level_up"):
                    detail["level_up"] = True
                if compound.get("stack_resync"):
                    detail["stack_resync"] = True
            if reseat:
                detail["hero_reseat"] = True
            return {"applied": True, "detail": detail}
        union.merged_cards.update(merged_new)
        for seat, cards in merged_new.items():
            self._merge_cards_into_feed(feed, seat, cards)
        extra = {"applied": False,
                 "detail": {"snapshot": "merged_only",
                            "union_snapshot": True}}
        if discrepancy:
            if growth_pending:
                message = ("El snapshot solo AÑADE asientos "
                           "(cambio de elenco), pero la mano está "
                           "en curso: NO se aplicó para no "
                           "rebobinarla; se aplicará con el próximo "
                           "snapshot entre manos.")
            elif shrink_pending:
                message = ("El snapshot solo QUITA asientos "
                           "(cambio de elenco), pero la mano está "
                           "en curso: NO se aplicó para no "
                           "rebobinarla; se aplicará con el próximo "
                           "snapshot entre manos.")
            elif level_up_pending:
                message = ("El snapshot es una SUBIDA DE NIVEL del "
                           "torneo, pero la mano está en curso: NO se "
                           "aplicó para no rebobinarla; se aplicará "
                           "con el próximo snapshot entre manos.")
            elif replacement_pending:
                message = ("El snapshot REEMPLAZA el elenco entero "
                           "(cambio de mesa del torneo), pero la mano "
                           "está en curso: NO se aplicó para no "
                           "rebobinarla; se aplicará con el próximo "
                           "snapshot entre manos.")
            elif permutation_pending:
                message = ("El snapshot PERMUTA el elenco "
                           "(intercambio de asientos: los mismos "
                           "jugadores, los nombres cruzados), pero "
                           "la mano está en curso: NO se aplicó "
                           "para no rebobinarla; se aplicará con "
                           "el próximo snapshot entre manos.")
            elif reseat_pending:
                message = ("El snapshot mueve al héroe de asiento "
                           "(cambio de asiento), pero la mano está "
                           "en curso: NO se aplicó para no "
                           "rebobinarla; se aplicará con el próximo "
                           "snapshot entre manos.")
            elif stack_resync_pending:
                message = ("El snapshot solo cambia los STACKS "
                           "del elenco (resincronización: recompra "
                           "o fichas devueltas), pero la mano está "
                           "en curso: NO se aplicó para no "
                           "rebobinarla; se aplicará con el próximo "
                           "snapshot entre manos.")
            elif compound_pending:
                message = ("El snapshot cambia VARIAS cosas a la "
                           "vez por vías conocidas (elenco y/o "
                           "ciegas y/o stacks: p. ej. la entrada "
                           "de un jugador al inicio de un nivel), "
                           "pero la mano está en curso: NO se "
                           "aplicó para no rebobinarla; se "
                           "aplicará con el próximo snapshot "
                           "entre manos.")
            else:
                message = ("La parte pública del snapshot de esta "
                           "pantalla no coincide con la ya aplicada "
                           "a la mesa unida: su versión NO se "
                           "aplicó; sus cartas privadas sí se "
                           "fusionaron.")
            alarm = self._union_alarm(
                feed, "snapshot_publico_discrepa", stream, event,
                {"message": message})
            extra["union_discrepancy"] = True
            extra["union_alarm"] = alarm
            if growth_pending:
                extra["roster_growth_pending"] = True
            if shrink_pending:
                extra["roster_shrink_pending"] = True
            if level_up_pending:
                extra["level_up_pending"] = True
            if replacement_pending:
                extra["roster_replacement_pending"] = True
            if permutation_pending:
                extra["roster_permutation_pending"] = True
            if stack_resync_pending:
                extra["stack_resync_pending"] = True
            if compound_pending:
                extra["compound_change_pending"] = True
            if reseat_pending:
                extra["hero_reseat_pending"] = True
        else:
            extra["union_confirmed"] = True
        return extra

    def _union_hero_cards(self, table_id: int, table: dict,
                          feed: _TableFeed, stream,
                          event: dict) -> dict:
        union = feed.union
        if stream.hero_seat is None:
            exc = FeedError(
                "SESION_DISTINTA",
                "Esta pantalla aún no abrió su flujo con un "
                "«snapshot»: la unión no sabe cuál es su asiento.",
                status=409, needs_snapshot=True)
            exc.expected_seq = stream.last_seq + 1
            raise exc
        _variant, hand_size, _nb = self._table_variant(table)
        self._require_hand(feed, event)
        seat = stream.hero_seat
        cards = self._parse_cards(event.get("cards"),
                                  context="cartas del héroe de la "
                                          "pantalla")
        if len(cards) != hand_size:
            raise FeedError(
                "NUMERO_CARTAS",
                f"La mano del asiento {seat} en {table['variant']} "
                f"lleva {hand_size} cartas; llegaron {len(cards)}.")
        known = union.merged_cards.get(seat)
        if known is not None:
            if sorted(known) == sorted(cards):
                return {"applied": False, "union_confirmed": True,
                        "detail": {"hero_cards": "already_known",
                                   "seat": seat}}
            raise FeedError(
                "CARTAS_YA_DECLARADAS",
                f"El asiento {seat} ya tenía cartas fusionadas en "
                "esta mano y las nuevas no coinciden: si la lectura "
                "era errónea, resincroniza con un «snapshot».",
                status=409)
        self._merge_cards_into_feed(feed, seat, cards)
        union.merged_cards[seat] = cards
        if seat == union.primary_hero_seat:
            canonical = {
                "table": table_id, "session": union.primary_session,
                "type": "hero_cards", "hand_id": event.get("hand_id"),
                "cards": cards,
            }
            self._apply_canonical(table_id, feed, canonical)
            # Con las cartas YA en el estado canónico, los slots
            # diferidos con acciones del héroe se aplican AHORA,
            # en orden: el estado queda curado ANTES de que el
            # payload de esta misma respuesta evalúe el consejo
            # (sin esto, el consejo salía sobre el turno muerto
            # que la acción diferida ya había movido — el FOLD
            # rancio de la Fase 1).
            self._union_drenar_acciones_heroe(table_id, feed)
        elif self._bump is not None:
            self._bump(table_id)
        return {"applied": True,
                "detail": {"hero_cards": "registered", "seat": seat,
                           "union_merged": True}}

    def _union_drenar_acciones_heroe(self, table_id: int,
                                     feed: _TableFeed) -> None:
        """Drena los slots DIFERIDOS con acciones del héroe
        primario al aterrizar sus cartas, en orden de creación.

        Solo se drenan los slots marcados ``diferido_sin_cartas``
        (su aplicación ya se intentó y el receptor la rechazó
        por CARTAS_HEROE_AUSENTES): un slot que simplemente aún
        no tiene votos no se adelanta aquí — lo resuelven el
        voto, el avance o el vencimiento, como siempre. Best
        effort: si un slot drenado falla por otra causa, queda
        como alarma ``union_slot_descartado`` y el drenaje se
        detiene (los siguientes dependían de él).
        """
        union = feed.union
        hero = union.primary_hero_seat
        if hero is None:
            return
        for slot in list(union.slots.values()):
            if slot.applied_fingerprint is not None:
                continue
            if not slot.diferido_sin_cartas:
                continue
            if union.slots.get(
                    (slot.hand_id, slot.index)) is not slot:
                continue
            es_del_heroe = any(
                v["event"].get("type") == "action"
                and v["event"].get("seat") == hero
                for v in slot.versions.values())
            if not es_del_heroe:
                continue
            if self._union_bloqueado_por_anterior(feed, slot):
                # Orden (hallazgo α, ronda 4): un dato anterior
                # de esta mano sigue sin aplicar y no es un slot
                # diferido del héroe (p. ej. un dato público aún
                # pendiente de voto): drenar la acción del héroe
                # ahora la aplicaría contra un estado incompleto
                # (bote y por-igualar una acción atrás). El
                # drenaje se detiene; cuando el dato anterior
                # aterrice (voto, avance o vencimiento), la
                # cadena se completa por esas mismas vías.
                return
            try:
                self._union_resolve_slot(table_id, feed, slot)
            except Exception as exc:
                union.slots.pop((slot.hand_id, slot.index), None)
                union.note_alarm(
                    "union_slot_descartado",
                    {"hand_id": slot.hand_id, "index": slot.index,
                     "error": f"{type(exc).__name__}: {exc}",
                     "message": "El slot diferido no se pudo "
                                "aplicar ni con las cartas del "
                                "héroe ya en la mesa: se "
                                "descarta."})
                feed.note("union_slot_descartado",
                          {"hand_id": slot.hand_id,
                           "index": slot.index})
                return
            slot.diferido_sin_cartas = False
            feed.note("union_slot_drenado",
                      {"hand_id": slot.hand_id,
                       "index": slot.index})

    def _union_apply_slot_version(self, table_id: int, feed: _TableFeed,
                                  slot, win_fp: str) -> dict | None:
        """Aplica la versión ganadora de UN slot a la sesión de la
        mesa (el evento canónico, por el receptor de siempre) y
        anota como ALARMA las versiones perdedoras (una por
        versión), nunca como fusión silenciosa.

        El slot se marca aplicado ANTES de aplicar: la aplicación
        canónica vuelve a preguntar por el consejo y el barrido
        anidado no debe resolver este slot dos veces. Si la
        aplicación falla, la marca se retira y el error sube (el
        llamador decide si tumbar el evento o descartar el slot).
        """
        union = feed.union
        win_event = slot.versions[win_fp]["event"]
        canonical = dict(win_event)
        canonical["session"] = union.primary_session
        canonical["table"] = table_id
        slot.applied_fingerprint = win_fp
        # Mientras la aplicación canónica corre, el slot queda
        # «aplicando»: su huella ya está marcada (para que el
        # barrido anidado no lo resuelva dos veces), pero la
        # sesión aún no refleja la acción — un lector concurrente
        # del consejo (el empuje del servidor no toma el candado
        # del hub) no debe juzgar el turno de ESE asiento hasta
        # que la acción aterrice (ronda 2, 2026-12-05: era la
        # ventana por la que salía el consejo calculado sobre el
        # estado previo a la acción del propio héroe).
        slot.aplicando = True
        prev_slot = union.aplicando_slot
        prev_hilo = union.aplicando_hilo
        union.aplicando_slot = slot
        union.aplicando_hilo = threading.get_ident()
        try:
            canonical_payload = self._apply_canonical(
                table_id, feed, canonical)
        except Exception:
            slot.applied_fingerprint = None
            raise
        finally:
            slot.aplicando = False
            union.aplicando_slot = prev_slot
            union.aplicando_hilo = prev_hilo
        for other_fp in slot.arrival:
            if other_fp != win_fp \
                    and other_fp not in slot.alarmed_fingerprints:
                slot.alarmed_fingerprints.add(other_fp)
                voters = slot.versions[other_fp]["voters"]
                for s in union.streams.values():
                    if s.key in voters:
                        self._union_alarm(
                            feed, "dato_publico_discrepa", s,
                            slot.versions[other_fp]["event"],
                            {"message": "La versión de este "
                                        "flujo de un dato público "
                                        "no coincide con la "
                                        "aplicada a la mesa "
                                        "unida: NO se aplicó.",
                             "voters": voters})
                        break
        return canonical_payload

    def _union_despues_de_aplicar(self, feed: _TableFeed, slot) -> None:
        """Contabilidad tras aplicar la versión ganadora de un slot.

        Un ``hand_end`` aplicado cierra la mano: se reinician las
        votaciones (y se olvidan las cartas fusionadas). Un
        ``hand_start`` aplicado abre mano nueva: las cartas
        fusionadas de la mano anterior no valen.
        """
        union = feed.union
        win_event = slot.versions[slot.applied_fingerprint]["event"]
        etype = win_event.get("type")
        if etype == "hand_end":
            union.reset_hand_votes()
            union.merged_cards.clear()
        elif etype == "hand_start":
            union.merged_cards.clear()
            # Flujos rezagados en espera (ronda 6): su hand_start
            # viejo se confirmó entre manos sin votar; con la
            # mano canónica ya abierta, su índice público avanza
            # como si lo hubiera votado y su mano pasa a ser la
            # canónica — su primer dato real cae en el slot que
            # sigue al hand_start, alineado con los demás.
            for s in union.streams.values():
                if s.esperando_apertura:
                    s.esperando_apertura = False
                    s.public_index += 1
                    s.hand_id = slot.hand_id

    def _union_resolve_slot(self, table_id: int, feed: _TableFeed,
                            slot) -> dict | None:
        """Resuelve UN slot pendiente: mayoría si la hay; si no, la
        PRIMERA versión recibida (el mismo escape que ya existe
        para ``total_voters >= n_streams``). Es la resolución que
        usan el avance, el vencimiento y el propio voto en curso
        cuando no hay mayoría posible.
        """
        win_fp = slot.majority_fingerprint()
        if win_fp is None:
            if not slot.arrival:
                return None
            win_fp = slot.arrival[0]
        payload = self._union_apply_slot_version(
            table_id, feed, slot, win_fp)
        self._union_despues_de_aplicar(feed, slot)
        return payload

    def _union_bloqueado_por_anterior(self, feed: _TableFeed,
                                      slot) -> bool:
        """True si un slot ANTERIOR de la MISMA mano sigue sin
        aplicar (pendiente o diferido): aplicar ``slot`` ahora
        validaría y aplicaría contra un estado canónico al que
        le falta una acción ya reportada — el bote y el
        por-igualar irían UNA acción atrás.

        Es el hallazgo (α) de la ronda 4 (2026-12-05),
        reproducido en determinista: el call del héroe queda
        DIFERIDO por cartas tardías y el fold siguiente se
        aplicaba por resincronización saltándoselo; la subida
        posterior se validaba contra el bote SIN ese call y
        moría SUBIDA_ILEGAL siendo legal (o, si el turno caía
        en resync, se aplicaba con force y al drenar el call la
        apuesta vigente RETROCEDÍA: el estado quedaba corrupto).
        El orden de creación de los slots de una mano es el
        orden en que los flujos reportaron los datos, así que
        «anterior» es orden del dict. Los slots de OTRA mano no
        frenan: cada mano es su propia cadena.
        """
        union = feed.union
        for otro in union.slots.values():
            if otro is slot:
                return False
            if otro.hand_id != slot.hand_id:
                continue
            if otro.applied_fingerprint is None and otro.versions:
                return True
        return False

    def _union_resolve_earlier_pending(self, table_id: int,
                                       feed: _TableFeed,
                                       current_slot) -> None:
        """Resolución por AVANCE (redisparo del consejo,
        2026-12-03): al llegar un voto para un slot, resolver
        antes los slots pendientes ANTERIORES a él (en orden de
        creación, que es el orden en que los flujos los
        reportaron): un flujo que ya avanzó al slot nuevo no va
        a votar el anterior, así que su voto ya no puede llegar.

        Solo se resuelven los slots creados ANTES que el actual:
        un slot creado después (otro flujo iba por delante) se
        resuelve cuando le toque su turno en el orden. Si
        resolver uno anterior cierra la mano (``hand_end``), las
        votaciones se reinician y el slot actual queda fuera del
        registro: el llamador lo vuelve a buscar y le devuelve
        los votos que ya tenía (ver ``_union_public``).

        Best effort: un slot anterior cuya aplicación canónica
        falla (dato rancio) NO tumba el voto en curso: queda
        como alarma ``union_slot_descartado`` y se elimina.
        Excepción (cartas tardías): un slot que falla con
        CARTAS_HEROE_AUSENTES queda DIFERIDO (no se descarta)
        y FRENA a los siguientes — el orden manda: aplicar un
        dato posterior sin él dejaría el estado cojo.
        """
        union = feed.union
        ordered = list(union.slots.values())
        try:
            pos = ordered.index(current_slot)
        except ValueError:
            return
        for slot in ordered[:pos]:
            if slot.applied_fingerprint is not None:
                continue
            if not slot.versions:
                continue
            if union.slots.get(
                    (slot.hand_id, slot.index)) is not slot:
                continue
            try:
                self._union_resolve_slot(table_id, feed, slot)
            except Exception as exc:
                if isinstance(exc, FeedError) and \
                        exc.code == "CARTAS_HEROE_AUSENTES":
                    if not slot.diferido_sin_cartas:
                        slot.diferido_sin_cartas = True
                        union.note_alarm(
                            "union_slot_diferido",
                            {"hand_id": slot.hand_id,
                             "index": slot.index,
                             "message": "La acción pendiente "
                                        "anterior es del héroe y "
                                        "sus cartas aún no "
                                        "llegan: queda diferida y "
                                        "frena a los siguientes "
                                        "slots (el orden manda)."})
                        feed.note("union_slot_diferido",
                                  {"hand_id": slot.hand_id,
                                   "index": slot.index})
                    return
                union.slots.pop((slot.hand_id, slot.index), None)
                union.note_alarm(
                    "union_slot_descartado",
                    {"hand_id": slot.hand_id, "index": slot.index,
                     "error": f"{type(exc).__name__}: {exc}",
                     "message": "El slot pendiente anterior no se "
                                "pudo aplicar al avanzar la votación "
                                "(dato rancio): se descarta, no se "
                                "reintenta."})
                feed.note("union_slot_descartado",
                          {"hand_id": slot.hand_id,
                           "index": slot.index})

    def _union_public(self, table_id: int, table: dict,
                      feed: _TableFeed, stream, event: dict) -> dict:
        union = feed.union
        etype = event["type"]
        # Guardas de cierre ya consumado: el dato ya entró a la
        # mesa por el voto de otra pantalla y esta llega tarde.
        if etype == "hand_end" and feed.phase != "hand":
            return {"applied": False, "union_confirmed": True,
                    "detail": {"union": "already_closed",
                               "type": etype}}
        if etype == "hand_start" and feed.phase == "hand" \
                and feed.hand_id == event.get("hand_id"):
            stream.public_index += 1
            stream.hand_id = event.get("hand_id")
            return {"applied": False, "union_confirmed": True,
                    "detail": {"union": "already_open", "type": etype}}
        hand_key = event.get("hand_id") or feed.hand_id \
            or stream.hand_id
        if etype == "hand_start":
            stream.hand_id = event.get("hand_id")
            hand_key = event.get("hand_id")
        slot = union.slot(hand_key, stream.public_index)
        fp = public_fingerprint(event)
        # Resolución por AVANCE (redisparo del consejo, 2026-12-03):
        # antes de votar este slot, se resuelven los pendientes
        # anteriores — un flujo que ya llegó aquí no va a votar
        # aquellos. Los votos que este slot ya tenía de otros
        # flujos se guardan: si resolver un anterior cierra la
        # mano (hand_end), las votaciones se reinician y este slot
        # queda fuera del registro, así que se vuelve a buscar (o
        # se crea) y se le devuelven sus votos (re-votar es
        # idempotente: add_vote no duplica votantes).
        carried = [(fp0, v["event"], voter)
                   for fp0, v in slot.versions.items()
                   for voter in v["voters"]]
        self._union_resolve_earlier_pending(table_id, feed, slot)
        slot = union.slot(hand_key, stream.public_index)
        for fp0, ev0, voter in carried:
            slot.add_vote(fp0, ev0, voter)
        slot.add_vote(fp, dict(event), stream.key)
        n_streams = len(union.streams)
        applied_now = False
        outcome = None
        canonical_payload = None

        # Diferimiento por cartas tardías: si el receptor
        # rechaza la aplicación con CARTAS_HEROE_AUSENTES, la
        # acción es del héroe y sus cartas aún no aterrizan —
        # el slot queda DIFERIDO (pendiente, con el voto ya
        # aceptado para que el seq de este flujo avance y las
        # cartas puedan entrar después), NO se propaga el 409
        # (que dejaba el slot sin aplicar y el seq sin consumir:
        # el siguiente evento moría en SEQ_FUERA_DE_ORDEN y la
        # mano entera quedaba sin consejo). El slot se aplica
        # al aterrizar las cartas (drenaje), por avance o por
        # vencimiento.
        diferido = False

        def _resolver(slot_):
            nonlocal diferido
            try:
                return self._union_resolve_slot(table_id, feed, slot_)
            except FeedError as exc:
                if exc.code != "CARTAS_HEROE_AUSENTES":
                    raise
                diferido = True
                if not slot_.diferido_sin_cartas:
                    slot_.diferido_sin_cartas = True
                    self._union_alarm(
                        feed, "union_slot_diferido", stream, event,
                        {"message": "La acción es del héroe y sus "
                                    "cartas aún no llegan: el slot "
                                    "queda diferido, no rechazado; "
                                    "se aplica al aterrizar las "
                                    "cartas."})
                return None

        if slot.applied_fingerprint is not None:
            if fp == slot.applied_fingerprint:
                outcome = "confirmed"
            else:
                outcome = "discrepancy"
                if fp not in slot.alarmed_fingerprints:
                    slot.alarmed_fingerprints.add(fp)
                    self._union_alarm(
                        feed, "dato_publico_discrepa", stream, event,
                        {"message": "Este flujo reportó una versión "
                                    "distinta de un dato público ya "
                                    "aplicado: su versión NO se "
                                    "aplicó."})
        elif self._union_bloqueado_por_anterior(feed, slot):
            # Orden ante todo (hallazgo α, ronda 4): un dato
            # anterior de ESTA mano sigue sin aplicar (p. ej. el
            # call del héroe, diferido por cartas tardías). Este
            # dato NO se aplica todavía — ni por mayoría ni por
            # primera versión — porque se validaría contra un
            # estado al que le falta esa acción (bote y
            # por-igualar una acción atrás: la subida legal que
            # moría SUBIDA_ILEGAL). El voto queda registrado y
            # el dato se aplica cuando la cadena se complete:
            # por avance al votar el dato siguiente, por el
            # drenaje al llegar las cartas, o por vencimiento.
            outcome = "pending"
        elif n_streams <= 2:
            # Con 1–2 flujos no hay mayoría posible: manda la
            # PRIMERA versión recibida (decisión documentada); la
            # segunda, si discrepa, cae en la rama de arriba como
            # alarma sin aplicarse.
            canonical_payload = _resolver(slot)
            if diferido:
                outcome = "pending"
            else:
                applied_now = True
                outcome = "applied"
        else:
            majority = slot.majority_fingerprint()
            total_voters = sum(len(v["voters"])
                               for v in slot.versions.values())
            if majority is not None:
                canonical_payload = _resolver(slot)
                if diferido:
                    outcome = "pending"
                else:
                    applied_now = True
                    outcome = "applied" if fp == majority \
                        else "discrepancy"
            elif total_voters >= n_streams:
                # Todos votaron y nadie llegó a dos: se aplica la
                # primera recibida y las demás quedan como alarma.
                canonical_payload = _resolver(slot)
                if diferido:
                    outcome = "pending"
                else:
                    applied_now = True
                    outcome = "applied" if fp == slot.arrival[0] \
                        else "discrepancy"
            else:
                outcome = "pending"
        # El índice público del flujo avanza con su voto — SALVO
        # que aplicar este voto cerrara la mano: reset_hand_votes
        # ya puso a cero el índice de TODOS los flujos (el slot
        # ya no está en el registro) y no se le suma 1 encima.
        if union.slots.get((hand_key, stream.public_index)) is slot:
            stream.public_index += 1
        if outcome == "pending":
            # Primera vez que un slot queda pendiente: aquí nace
            # el hilo barredor perezoso, que lo resolverá por
            # vencimiento aunque no llegue nada más.
            self._ensure_union_sweeper()
        extra = {"applied": applied_now,
                 "detail": {"union": outcome, "type": etype,
                            "hand_id": hand_key}}
        if canonical_payload is not None:
            extra["detail"]["canonical_detail"] = \
                canonical_payload.get("detail")
        if outcome == "confirmed":
            extra["union_confirmed"] = True
        elif outcome == "pending":
            extra["union_pending"] = True
        elif outcome == "discrepancy":
            extra["union_discrepancy"] = True
        return extra

    def _record_last_advice(self, table_id: int, result: dict) -> None:
        """Guarda el último consejo disponible como referencia para
        la detección de desviación (mano 20, mesa 14, 2026-12-04):
        el consejo que el héroe vio, contra el que se compara su
        acción real en ``_ev_action``. Solo se guarda cuando hay
        consejo disponible; son los valores ya recortados (los que
        viajan a la APK)."""
        if not isinstance(result, dict) or not result.get("available"):
            return
        decision = result.get("decision") or {}
        action = decision.get("action")
        if action is None:
            return
        feed = self._feed(int(table_id))
        feed.last_advice = {
            "hand_id": feed.hand_id,
            "street": result.get("street"),
            "seat": result.get("seat"),
            "action": str(action).upper(),
            "amount": _money(decision.get("amount") or 0.0),
        }

    def _guardar_cache_consejo(self, feed, target: int,
                                 firma, result, spot=None) -> None:
        """Guarda el consejo calculado bajo su firma de estado
        (falla 4a): solo consejos disponibles, y en copia
        profunda — quien recibe el consejo puede tocar su dict
        sin envenenar la caché. La entrada guarda además la
        CLAVE DEL SPOT (2026-12-08): la caché se SIRVE por el
        spot, no por la firma — el primer consejo de un turno
        es EL consejo de ese turno aunque el estado parpadee
        (ver advice())."""
        if isinstance(result, dict) and result.get("available"):
            feed.advice_cache[int(target)] = (
                firma, copy.deepcopy(result), spot)

    def _advice_for_stream(self, table_id: int, stream):
        """El consejo del héroe de UNA pantalla de la unión (el de
        SU asiento), o None si no es su turno o no hay consejo."""
        if stream is None or stream.hero_seat is None:
            # La pantalla ni siquiera llega a ``advice()``: su
            # flujo aún no declaró su asiento (su snapshot no ha
            # pasado por la unión). Sin este registro era la
            # muda perfecta: ningún consejo intentado, ningún
            # motivo en ningún log (ronda 7).
            self._registrar_puerta_consejo(
                table_id, self._feeds.get(int(table_id)), None,
                "FLUJO_SIN_ASIENTO_HEROE",
                "El flujo de esta pantalla aún no declara su "
                "asiento de héroe: el consejo ni se intenta.",
                stream=(None if stream is None else stream.key))
            return None
        try:
            result = self.advice(table_id,
                                 hero_seat=stream.hero_seat)
        except Exception as exc:
            self._registrar_puerta_consejo(
                table_id, self._feeds.get(int(table_id)),
                stream.hero_seat, "EXCEPCION_AL_CONSEJAR",
                f"advice() lanzó {type(exc).__name__}: {exc}",
                stream=stream.key)
            return None
        if result.get("available"):
            self._record_last_advice(table_id, result)
            return result
        return None

    def _union_consejos_disponibles(self, table_id: int,
                                    feed: _TableFeed) -> dict:
        """El consejo disponible AHORA para cada pantalla de la
        unión: {source_screen: consejo}.

        Se evalúa tras cada aplicación canónica (voto, avance,
        vencimiento, snapshot, cartas): la aplicación pudo
        abrir el turno del héroe de una pantalla que NO es la
        que firmó el evento en curso, y su consejo debe salir
        en ese momento — si se espera a su próximo evento, el
        consejo llega tarde y rancio (Fase 2 del diagnóstico
        CC, 2026-12-04: el primer turno de la mano, 5/5
        corridas: el turno lo abrían los postes votados por
        otras pantallas y el consejo del primer actor solo
        salía en la respuesta a su PROPIA acción, ya movido
        el estado). Solo el asiento en turno paga el Monte
        Carlo; los demás salen por las puertas baratas de
        ``advice()``.
        """
        if self._en_refresco_consejos or not feed.union.active:
            return {}
        self._en_refresco_consejos = True
        try:
            out: dict = {}
            for stream in list(feed.union.streams.values()):
                if stream.hero_seat is None:
                    self._registrar_puerta_consejo(
                        table_id, feed, None,
                        "FLUJO_SIN_ASIENTO_HEROE",
                        "El flujo de esta pantalla aún no "
                        "declara su asiento de héroe: el consejo "
                        "ni se intenta.",
                        stream=stream.key)
                    continue
                try:
                    res = self.advice(table_id,
                                      hero_seat=stream.hero_seat)
                except Exception as exc:
                    self._registrar_puerta_consejo(
                        table_id, feed, stream.hero_seat,
                        "EXCEPCION_AL_CONSEJAR",
                        f"advice() lanzó {type(exc).__name__}: "
                        f"{exc}",
                        stream=stream.key)
                    continue
                if res.get("available"):
                    self._record_last_advice(table_id, res)
                    out[stream.source_screen] = res
            return out
        finally:
            self._en_refresco_consejos = False

    def _union_accion_pendiente(self, feed: _TableFeed, seat: int):
        """El primer slot de unión SIN aplicar que trae una
        acción ya recibida del asiento en la mano en curso, o
        None. Sirve de puerta en ``advice()``: mientras esa
        acción no entre al estado canónico, el consejo saldría
        sobre un estado incompleto (el patrón del consejo
        rancio de las cartas tardías).

        Un slot «aplicando» (su aplicación canónica en curso,
        con la huella ya marcada) cuenta como pendiente para
        ESTA puerta: la sesión aún no refleja su acción y un
        lector concurrente juzgaría el estado previo (ronda 2,
        2026-12-05).

        Y si hay CUALQUIER aplicación canónica en curso en
        OTRO hilo, el estado está a mitad de actualizar para
        todos los asientos (el turno puede haber saltado ya al
        héroe con el to_call aún viejo — el monto del hallazgo
        A): se devuelve ese slot y el consejo espera a que la
        aplicación aterrice. El hilo que aplica no se bloquea:
        su consejo del payload se calcula al final de la
        aplicación, con la acción ya cometida."""
        union = feed.union
        if getattr(union, "aplicando_hilo", None) is not None \
                and union.aplicando_hilo != threading.get_ident() \
                and getattr(union, "aplicando_slot", None) is not None:
            return union.aplicando_slot
        for slot in union.slots.values():
            if slot.applied_fingerprint is not None \
                    and not getattr(slot, "aplicando", False):
                continue
            if slot.hand_id is not None and feed.hand_id is not None \
                    and slot.hand_id != feed.hand_id:
                continue
            for version in slot.versions.values():
                ev = version["event"]
                if ev.get("type") == "action" \
                        and ev.get("seat") == seat:
                    return slot
        return None

    # ------------------------------------------------------------------
    # validaciones comunes
    # ------------------------------------------------------------------
    def _table_variant(self, table: dict) -> tuple[str, int, int]:
        """(variante, tamaño de mano, nº de boards) de la mesa.

        El tamaño de mano y el nº de boards salen de la variante
        registrada (HAND_SIZE_BY_VARIANT): PLO6_DB da 6 cartas y 2
        boards de forma natural. VARIANTE_NO_SOPORTADA queda solo
        para variantes fuera del motor.
        """
        variant = table["variant"]
        if variant not in FEED_VARIANTS:
            raise FeedError(
                "VARIANTE_NO_SOPORTADA",
                f"La mesa es {variant} y el enchufe solo sigue mesas "
                "PLO5, PLO6, PLO5_DB y PLO6_DB (board sencillo y "
                "doble board; cash y torneo).")
        from plo6_engine.tables import HAND_SIZE_BY_VARIANT
        return variant, HAND_SIZE_BY_VARIANT[variant], \
            num_boards_for_variant(variant)

    def _hero_seat(self, table: dict) -> int:
        heroes = [s["seat"] for s in table["seats"] if s["kind"] == "yo"]
        if len(heroes) != 1:
            raise FeedError(
                "MESA_SIN_HEROE",
                "La mesa debe tener EXACTAMENTE un asiento «yo» para "
                "que el enchufe siga la mano y dé consejo; hay "
                f"{len(heroes)}.")
        return heroes[0]

    def _parse_cards(self, raw, *, context: str) -> list[str]:
        if not isinstance(raw, list) or any(not isinstance(c, str) for c in raw):
            raise FeedError(
                "CARTAS_INVALIDAS",
                f"{context}: se esperaba una lista de cartas en texto "
                "(p. ej. [\"As\", \"Kd\"]).")
        try:
            cards = as_cards(raw)
        except CardError as exc:
            raise FeedError("CARTAS_INVALIDAS", f"{context}: {exc}") from exc
        return [str(c) for c in cards]

    def _check_no_duplicates(self, groups: dict[str, list[str]]) -> None:
        """Ninguna carta repetida entre héroe, board y compañeros."""
        all_cards: list = []
        parsed: dict[str, list] = {}
        for label, raw in groups.items():
            cards = as_cards(raw)
            parsed[label] = cards
            all_cards.extend(cards)
        try:
            ensure_no_duplicates(all_cards, "las cartas conocidas de la mesa")
        except CardError as exc:
            raise FeedError("CARTA_DUPLICADA", str(exc)) from exc

    # ------------------------------------------------------------------
    # época de manos (ronda 6, 2026-12-05): el retroceso de hand_id
    # ------------------------------------------------------------------
    def _registrar_apertura_mano(self, feed: _TableFeed,
                                 hand_id) -> None:
        """Anota la apertura de una mano en la época de la mesa:
        su ordinal (si es la primera vez que se ve) y la última
        mano abierta. Lo llaman ``_ev_hand_start`` y
        ``_ev_snapshot`` al abrir/restaurar la mano: son los dos
        únicos caminos que abren mano en el receptor."""
        if hand_id is None:
            return
        if hand_id not in feed.hand_ordinals:
            feed.hand_ordinal_seq += 1
            feed.hand_ordinals[hand_id] = feed.hand_ordinal_seq
        feed.last_hand_id = hand_id

    def _es_mano_retrocedida(self, feed: _TableFeed, hand_id) -> bool:
        """True si ``hand_id`` es una mano ANTERIOR a la de
        referencia de la mesa (la viva, o la última abierta si
        ahora no hay ninguna): el envenenamiento por retroceso
        de la resistencia final (2026-12-05).

        La pantalla que vuelve de una reconexión reanuda con su
        contador de mano reiniciado: sus etiquetas nombran manos
        viejas. Sin esta guardia, su «hand 1» se abría SOBRE la
        mano 49 viva (el cierre forzado de la mano atorada no
        distinguía) y la mesa entera moría: todo evento real se
        rechazaba MANO_DISTINTA contra la mano fantasma y el
        resync no podía reparar («no (mano activa)»: la fantasma
        contaba como activa).

        El orden se juzga por el nº de mano del propio id cuando
        AMBOS ids lo traen y son de la misma sala (formato vivo
        y formato de los alimentadores de prueba), y si no, por
        el ordinal de apertura registrado en esta mesa. Sin
        ninguna de las dos referencias no se afirma retroceso:
        el comportamiento es el de siempre."""
        if hand_id is None:
            return False
        ref = feed.hand_id if feed.phase == "hand" \
            else feed.last_hand_id
        if ref is None or hand_id == ref:
            return False
        orden_in = _parse_hand_order(hand_id)
        orden_ref = _parse_hand_order(ref)
        if orden_in is not None and orden_ref is not None \
                and orden_in[0] == orden_ref[0]:
            return orden_in[1] < orden_ref[1]
        ord_in = feed.hand_ordinals.get(hand_id)
        ord_ref = feed.hand_ordinals.get(ref)
        if ord_in is not None and ord_ref is not None:
            return ord_in < ord_ref
        return False

    def _require_hand(self, feed: _TableFeed, event: dict) -> None:
        if feed.phase != "hand":
            raise FeedError(
                "SIN_MANO",
                "Este evento necesita una mano en curso: manda antes "
                "«hand_start» (o un «snapshot» con la mano).",
                status=409)
        hand_id = event.get("hand_id")
        if hand_id is not None and feed.hand_id is not None \
                and hand_id != feed.hand_id:
            raise FeedError(
                "MANO_DISTINTA",
                f"El evento trae hand_id={hand_id!r} pero la mano en "
                f"curso es {feed.hand_id!r}.",
                status=409)

    # ------------------------------------------------------------------
    # snapshot — resincronización completa
    # ------------------------------------------------------------------
    def _validate_descriptor(self, table: dict, variant: str,
                               event: dict,
                               feed: _TableFeed | None = None) -> dict:
        """Valida el DESCRIPTOR DE MESA del snapshot (v2) y devuelve
        las partes declaradas (para el estado del enchufe y la UI).

        REGLA (documentada en docs/enchufe.md §5.1): la mesa se crea
        en el programa y su variante MANDA — el descriptor la
        DECLARA y debe coincidir con ella; si la contradice, el
        snapshot se rechaza (SNAPSHOT_INVALIDO) sin tocar el
        estado. La ciega grande manda como NIVEL VIGENTE: desde
        v2.9 un snapshot puede declarar la del nivel nuevo de un
        torneo y eso es un cambio de nivel que se aplica a la
        mesa (con el cable del anfitrión; sin él, el rechazo de
        siempre), SOLO si se cumplen las DOS condiciones de la
        corrección A-108: (1) el formato EFECTIVO es «torneo» — el
        declarado en este snapshot si viene; si no viene, el ya
        registrado en la sesión del enchufe para esta mesa
        (``feed.declared``); si no hay ninguno, NO es torneo — y
        (2) la ciega declarada es ESTRICTAMENTE MAYOR que la
        vigente de la mesa (un nivel de torneo sube, nunca baja).
        En cualquier otro caso con ciega distinta, el rechazo
        SNAPSHOT_INVALIDO de siempre, sin tocar el estado. El
        formato y la ciega chica no viven en la
        mesa: los declara el alimentador y quedan registrados
        tal cual. ``boards`` debe coincidir con
        el nº de boards de la variante de la mesa (2 en PLO5_DB /
        PLO6_DB, 1 en el resto): un conteo distinto es un descriptor
        que declara otra mesa → VARIANTE_NO_SOPORTADA. Los montos
        son fichas de la mesa.
        """
        declared: dict = {}
        expected_boards = num_boards_for_variant(variant)
        declared_variant = event.get("variant")
        if declared_variant is not None:
            if declared_variant not in FEED_VARIANTS:
                raise FeedError(
                    "VARIANTE_NO_SOPORTADA",
                    f"El descriptor declara variante "
                    f"{declared_variant!r} y el enchufe solo sigue "
                    "PLO5, PLO6, PLO5_DB, PLO6_DB y HOLDEM (board "
                    "sencillo y doble board; cash y torneo).")
            if declared_variant != variant:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"El snapshot declara variante {declared_variant!r} "
                    f"pero la mesa es {variant}: crea la mesa con la "
                    "variante de tu partida.")
            declared["variant"] = variant
        boards = event.get("boards")
        if boards is not None:
            if isinstance(boards, bool) or boards not in (1, 2):
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"«boards» del descriptor debe ser 1 o 2; llegó "
                    f"{boards!r}.")
            if boards != expected_boards:
                raise FeedError(
                    "VARIANTE_NO_SOPORTADA",
                    f"El descriptor declara boards={boards} pero la "
                    f"mesa es {variant} y sigue {expected_boards} "
                    "board(s): declara el conteo de la mesa creada.")
            declared["boards"] = expected_boards
        fmt = event.get("format")
        if fmt is not None:
            if fmt not in TABLE_FORMATS:
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"«format» del descriptor debe ser "
                    f"{' o '.join(TABLE_FORMATS)}; llegó {fmt!r}.")
            declared["format"] = fmt
        # Ciegas EN FICHAS: «bb» es el nombre del descriptor v2 y
        # «big_blind» el alias v1; si vienen los dos, deben coincidir.
        bb_new = event.get("bb")
        bb_old = event.get("big_blind")
        if bb_new is not None and bb_old is not None:
            if not _es_numero(bb_new) or not _es_numero(bb_old) \
                    or _money(bb_new) != _money(bb_old):
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"El descriptor trae «bb»={bb_new!r} y "
                    f"«big_blind»={bb_old!r} y no coinciden: manda UNA "
                    "ciega grande, en fichas.")
        declared_bb = bb_new if bb_new is not None else bb_old
        if declared_bb is not None:
            if not _es_numero(declared_bb) or float(declared_bb) <= 0:
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"La ciega grande del descriptor debe ser un "
                    f"número positivo; llegó {declared_bb!r}.")
            if _money(declared_bb) != _money(table["big_blind"]):
                # Cambio de nivel (v2.9, corregido en A-108): en
                # un torneo las ciegas SUBEN; un snapshot que
                # declara la ciega del nivel nuevo no contradice
                # la mesa — la pone al día — SOLO si el formato
                # efectivo es «torneo» Y la ciega declarada es
                # estrictamente mayor que la vigente, y el
                # anfitrión sabe fijarla. Formato efectivo: el
                # declarado en ESTE snapshot si viene; si no, el
                # ya registrado en la sesión (feed.declared); si
                # no hay ninguno, no es torneo. En cualquier otro
                # caso (cash, formato no torneo o ciega que baja),
                # el rechazo de siempre, sin tocar el estado.
                effective_format = declared.get("format")
                if effective_format is None and feed is not None:
                    effective_format = feed.declared.get("format")
                is_level_up = (
                    self._set_big_blind_cb is not None
                    and effective_format == "torneo"
                    and _money(declared_bb) > _money(table["big_blind"]))
                if not is_level_up:
                    raise FeedError(
                        "SNAPSHOT_INVALIDO",
                        f"El snapshot declara ciega grande "
                        f"{declared_bb!r} pero la mesa tiene "
                        f"{table['big_blind']}: la ciega de la mesa "
                        "manda; créala con la ciega de tu partida.")
                declared["bb_change"] = {
                    "from": _money(table["big_blind"]),
                    "to": _money(declared_bb)}
            declared["bb"] = _money(declared_bb)
        sb = event.get("sb")
        if sb is not None:
            # La ciega chica se contrasta con la ciega grande de
            # SU PROPIO nivel: si el snapshot trae la bb (y con
            # ella un cambio de nivel), la sb nueva puede ser
            # exactamente la bb vieja (25/50 → 50/100) y eso es
            # una ciega chica de verdad en su nivel.
            table_bb = _money(declared["bb"]) if "bb" in declared \
                else _money(table["big_blind"])
            if not _es_numero(sb) or float(sb) <= 0 \
                    or _money(sb) >= table_bb:
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"«sb» del descriptor debe ser un monto en fichas "
                    f"mayor que 0 y menor que la ciega grande "
                    f"({table_bb}); llegó {sb!r}. No se exige que sea "
                    "exactamente la mitad: se exige que sea una ciega "
                    "chica de verdad.")
            declared["sb"] = _money(sb)
        # Factor de presentación (números en pantalla): unidad de
        # pantalla por ficha del tráfico (PLO5: 0.035; doble:
        # 0.03). Solo presentación — la ejecución y las cuentas
        # siguen en fichas del tráfico — así que se registra tal
        # cual, sin tocar ciegas ni montos. Un factor no positivo
        # invalida el descriptor; sin factor, no hay conversión.
        factor = event.get("display_factor")
        if factor is not None:
            if not _es_numero(factor) or float(factor) <= 0:
                raise FeedError(
                    "DESCRIPTOR_INVALIDO",
                    f"«display_factor» del descriptor debe ser un "
                    f"número positivo; llegó {factor!r}.")
            declared["display_factor"] = float(factor)
        return declared

    def _ev_snapshot(self, table_id: int, table: dict, feed: _TableFeed,
                     event: dict) -> dict:
        variant, hand_size, num_boards = self._table_variant(table)
        # Promoción a doble board EN JUEGO (detección por
        # second_board): la mesa se declaró sencilla y el
        # alimentador re-emite el snapshot como _DB. El receptor
        # acepta el cambio de variante sencilla -> _DB (y solo
        # ese): la mesa se enruta al cerebro de doble board y la
        # sesión de board sencillo se descarta (la mano, si el
        # snapshot la trae, se reconstruye desde su bloque hand).
        # Sin el cable, el cambio se rechaza como siempre
        # (SNAPSHOT_INVALIDO). Cualquier otro cambio de variante
        # (p. ej. _DB -> sencilla, o PLO5 -> PLO6) sigue
        # rechazándose en _validate_descriptor.
        declared_variant = event.get("variant")
        if declared_variant is not None and declared_variant != variant \
                and (variant, declared_variant) in (
                    ("PLO5", "PLO5_DB"), ("PLO6", "PLO6_DB")):
            if self._set_variant_cb is None:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"El snapshot declara variante "
                    f"{declared_variant!r} pero la mesa es {variant}: "
                    "el cambio de variante sencilla a doble board "
                    "necesita el cable de variante del servidor.")
            self._set_variant_cb(table_id, declared_variant)
            table = self._get_table(table_id)
            variant, hand_size, num_boards = self._table_variant(table)
            self._reset_session(table_id)
        declared = self._validate_descriptor(table, variant, event, feed)

        # Bloque de torneo (v2.10): la FORMA se valida aquí,
        # antes de tocar estado — un bloque que no es objeto
        # invalida el snapshot entero. El contenido (campo y
        # premios) lo valida la capa al usarlo; un bloque
        # incompleto simplemente no activa la capa.
        bloque_torneo = event.get("tournament")
        if bloque_torneo is not None and not isinstance(bloque_torneo, dict):
            raise FeedError(
                "DESCRIPTOR_INVALIDO",
                f"«tournament» del snapshot debe ser un objeto "
                f"con players_remaining, places_paid y "
                f"prizes_buyins; llegó {bloque_torneo!r}.")

        seats_raw = event.get("seats")
        if not isinstance(seats_raw, list) or not seats_raw:
            raise FeedError(
                "SNAPSHOT_INVALIDO",
                "El snapshot necesita «seats»: la lista completa de "
                "asientos ocupados (asiento, tipo, nombre, stack).")
        # Asientos de ESTA mesa (v2.13): el máximo lo manda la
        # mesa, no el 6 fijo de siempre. Si el snapshot trae un
        # asiento más alto que los de la mesa, la mesa CRECE
        # hasta él (5..9) antes de validar: la mesa de la sala
        # era más grande de lo que el primer avistamiento vio.
        # Lo mismo vale para la capacidad DECLARADA (num_seats):
        # el snapshot dice cuántos lugares hay aunque el asiento
        # nuevo aún esté vacío. Un asiento mayor de 9 es un
        # snapshot inválido; un num_seats declarado fuera de
        # 5..9 se ignora (el elenco sigue mandando).
        from plo6_engine.tables import (MAX_SEATS_PER_TABLE,
                                        MIN_SEATS_PER_TABLE)
        table_max = int(table.get("num_seats") or 6)
        highest = 0
        for row in seats_raw:
            if isinstance(row, dict):
                seat = row.get("seat")
                if isinstance(seat, int) and not isinstance(seat, bool):
                    highest = max(highest, seat)
        declared_seats = event.get("num_seats")
        if isinstance(declared_seats, bool) \
                or not isinstance(declared_seats, int) \
                or not MIN_SEATS_PER_TABLE <= declared_seats \
                <= MAX_SEATS_PER_TABLE:
            declared_seats = None
        target_seats = max(highest, declared_seats or 0)
        if target_seats > table_max:
            if target_seats > MAX_SEATS_PER_TABLE:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"Asiento inválido en el snapshot: {target_seats} "
                    f"(las mesas son de 5 a {MAX_SEATS_PER_TABLE} "
                    "asientos).")
            if self._grow_table_cb is not None:
                self._grow_table_cb(table_id, target_seats)
                table = self._get_table(table_id)
                table_max = int(table.get("num_seats") or 6)
                try:
                    session = self._get_session(table)
                    if hasattr(session, "set_num_seats"):
                        session.set_num_seats(table_max)
                except Exception:
                    pass
        cast: dict[int, dict] = {}
        players_capture: dict[int, dict] = {}
        for entry in seats_raw:
            if not isinstance(entry, dict):
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"Asiento inválido en el snapshot: {entry!r}")
            seat = entry.get("seat")
            kind = entry.get("kind")
            name = entry.get("name")
            stack = entry.get("stack")
            if isinstance(seat, bool) or not isinstance(seat, int) \
                    or not 1 <= seat <= table_max:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"Asiento inválido en el snapshot: {seat!r}")
            if seat in cast:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"El asiento {seat} viene dos veces.")
            if kind not in ("yo", "compañero", "rival"):
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"Tipo de ocupante inválido en el asiento {seat}: "
                    f"{kind!r} (yo/compañero/rival).")
            if not isinstance(name, str) or not name.strip():
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"El asiento {seat} necesita nombre.")
            if not _es_numero(stack) or float(stack) < 0:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"Stack inválido en el asiento {seat}: {stack!r}")
            cast[seat] = {"kind": kind, "name": name.strip(),
                          "stack": _money(stack)}
            # Datos lentos del jugador (v2.5): identidad,
            # estadísticas CRUDAS de la sala y estado del
            # asiento. Se capturan tal cual; un dato mal
            # formado no tumba el snapshot (se guarda crudo).
            extra: dict = {}
            if entry.get("player_id") is not None:
                extra["player_id"] = entry.get("player_id")
            if isinstance(entry.get("stats"), dict):
                extra["stats"] = dict(entry["stats"])
            elif entry.get("stats") is not None:
                extra["stats_raw"] = entry.get("stats")
            if isinstance(entry.get("status"), str) \
                    and entry["status"].strip():
                extra["status"] = entry["status"].strip().lower()
            if extra:
                extra["name"] = name.strip()
                players_capture[seat] = extra
        if len(cast) < 2:
            raise FeedError("SNAPSHOT_INVALIDO",
                            "Una mesa necesita al menos 2 asientos ocupados.")
        heroes = [s for s, c in cast.items() if c["kind"] == "yo"]
        if len(heroes) != 1:
            raise FeedError(
                "MESA_SIN_HEROE",
                "El snapshot debe traer EXACTAMENTE un asiento «yo»; "
                f"trae {len(heroes)}.")

        hand = event.get("hand")
        hand_detail = None
        if hand is not None:
            hand_detail = self._validate_snapshot_hand(
                table, cast, hand, hand_size, num_boards)
            if self._es_mano_retrocedida(feed,
                                          hand_detail["hand_id"]):
                # Retroceso de hand_id (ronda 6, 2026-12-05):
                # el snapshot trae la mano de ANTES (la foto
                # rezagada de una pantalla que volvió con su
                # contador reiniciado): restaurarla rebobinaría
                # la mesa a una mano muerta sobre la viva — el
                # mismo envenenamiento que por hand_start, por
                # la puerta del snapshot. Se rechaza en la
                # validación, SIN tocar el estado: la foto que
                # vale es la de la mano vigente.
                raise FeedError(
                    "MANO_RETROCEDIDA",
                    f"El snapshot trae la mano "
                    f"{hand_detail['hand_id']!r}, anterior a la "
                    f"de la mesa "
                    f"({feed.hand_id or feed.last_hand_id!r}): "
                    "ninguna foto entrante puede retroceder la "
                    "mano canónica.",
                    status=409)

        # ---- todo validado: se aplica ----
        # Cambio de nivel (v2.9): la ciega nueva se fija en la
        # mesa ANTES de reconstruir la sesión, para que la
        # sesión y el cerebro lean el nivel vigente.
        bb_change = declared.get("bb_change")
        if bb_change is not None:
            self._set_big_blind_cb(table_id, bb_change["to"])
        level_note = ({"blind_level_changed": bb_change}
                      if bb_change is not None else {})
        current = {s["seat"]: s for s in table["seats"] if s["kind"] != "empty"}
        cast_differs = (
            set(current) != set(cast)
            or any(current[s]["kind"] != cast[s]["kind"]
                   or current[s]["name"] != cast[s]["name"] for s in cast)
        )
        if cast_differs:
            self._reseat(table_id, cast)
        else:
            self._sync_stacks(table_id, table, cast)
        # Regla de manos especiales declarada por la mesa y
        # datos lentos de los jugadores (v2.5): capturas de la
        # MESA — sobreviven a sesiones y a manos.
        special = event.get("special_hands")
        if isinstance(special, dict):
            feed.special_hands = dict(special)
        if "tournament" in event:
            # Dato lento de la mesa: el bloque nuevo REEMPLAZA
            # al anterior (el campo cambia al caer jugadores);
            # un null explícito lo retira.
            feed.tournament = dict(bloque_torneo) \
                if isinstance(bloque_torneo, dict) else None
        feed.players.update(players_capture)
        feed.known_cards = {}
        feed.hero_cards = []
        feed.hero_actions_sin_cartas = []
        feed.reset_boards(num_boards)
        if hand_detail is None:
            self._reset_session(table_id)
            feed.phase = "idle"
            feed.hand_id = None
            feed.hand_kind = None
            feed.hand_kind_raw = None
            feed.declared.update(declared)
            return {"snapshot": "applied", "hand": None,
                    "descriptor": self._descriptor(table_id, feed),
                    **level_note}
        session = self._get_session(self._get_table(table_id))
        session.restore_hand_state(**hand_detail["restore"])
        feed.phase = "hand"
        feed.hand_id = hand_detail["hand_id"]
        self._registrar_apertura_mano(feed, hand_detail["hand_id"])
        kind, raw_unknown = _resolve_hand_kind(
            hand.get("hand_kind"), feed.special_hands)
        feed.hand_kind = kind
        feed.hand_kind_raw = raw_unknown
        if raw_unknown is not None:
            feed.note("hand_kind_desconocido", {
                "hand_id": feed.hand_id, "hand_kind_raw": raw_unknown,
                "tratada_como": kind})
        feed.boards = hand_detail["boards"]
        feed.known_cards = hand_detail["known_cards"]
        hero = heroes[0]
        feed.hero_cards = list(feed.known_cards.get(hero, []))
        feed.declared.update(declared)
        return {"snapshot": "applied", "hand": feed.hand_id,
                "street": hand_detail["restore"]["street_index"],
                "descriptor": self._descriptor(table_id, feed),
                **level_note}

    def _parse_snapshot_boards(self, hand: dict, num_boards: int,
                                 street: str,
                                 expected_board: int) -> list[list[str]]:
        """Los boards COMPLETOS de la mano del snapshot (§12).

        Forma canónica: ``boards`` — una lista por board, por
        separado y en orden. En doble board también se acepta el
        par ``board`` + ``board2``. En board sencillo, ``board``
        (plano) sigue siendo la forma histórica y ``boards`` con
        una sola lista equivale. Cada board debe llevar el nº de
        cartas de la calle; un board plano en una mesa de doble
        board es ambiguo y se rechaza.
        """
        raw_boards = hand.get("boards")
        if raw_boards is not None:
            if not isinstance(raw_boards, list) \
                    or len(raw_boards) != num_boards:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"«boards» de la mano debe traer {num_boards} "
                    f"lista(s) (una por board); llegó {raw_boards!r}.")
            boards = [self._parse_cards(b, context=f"board {j + 1} del snapshot")
                      for j, b in enumerate(raw_boards)]
        elif num_boards == 2:
            if hand.get("board2") is None:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    "La mano de doble board debe traer «boards» (una "
                    "lista por board) o el par «board» + «board2»: un "
                    "board plano solo no dice cuál es cuál.")
            boards = [
                self._parse_cards(hand.get("board") or [],
                                  context="board 1 del snapshot"),
                self._parse_cards(hand.get("board2") or [],
                                  context="board 2 del snapshot"),
            ]
        else:
            boards = [self._parse_cards(hand.get("board") or [],
                                        context="board del snapshot")]
        for j, b in enumerate(boards):
            if len(b) != expected_board:
                raise FeedError(
                    "SNAPSHOT_INVALIDO",
                    f"En {street} cada board lleva {expected_board} "
                    f"cartas; el board {j + 1} del snapshot trae "
                    f"{len(b)}.")
        return boards

    def _validate_snapshot_hand(self, table: dict, cast: dict, hand,
                                hand_size: int, num_boards: int = 1) -> dict:
        if not isinstance(hand, dict):
            raise FeedError("SNAPSHOT_INVALIDO",
                            "«hand» debe ser un objeto o null.")
        hand_id = hand.get("hand_id")
        if hand_id is None:
            raise FeedError("SNAPSHOT_INVALIDO",
                            "La mano del snapshot necesita «hand_id».")
        button = hand.get("button")
        # Botón muerto (Hugo, 2026-12-03): el botón puede estar en
        # un asiento vacío (el del botón se salió y se queda ahí);
        # basta con que sea un asiento de la mesa, no uno ocupado.
        table_max = int(table.get("num_seats") or 6)
        if isinstance(button, bool) or not isinstance(button, int) \
                or not 1 <= button <= table_max:
            raise FeedError("SNAPSHOT_INVALIDO",
                            f"Botón inválido en el snapshot: {button!r}")
        street = hand.get("street")
        if street not in STREET_NAMES:
            raise FeedError("SNAPSHOT_INVALIDO",
                            f"Calle inválida en el snapshot: {street!r}")
        street_index = STREET_NAMES.index(street)
        expected_board = (0, 3, 4, 5)[street_index]
        boards = self._parse_snapshot_boards(
            hand, num_boards, street, expected_board)
        board = boards[0]
        known_cards: dict[int, list[str]] = {}
        known_raw = hand.get("known_cards") or {}
        if not isinstance(known_raw, dict):
            raise FeedError("SNAPSHOT_INVALIDO",
                            "«known_cards» debe ser {asiento: [cartas]}.")
        for key, raw in known_raw.items():
            try:
                seat = int(key)
            except (TypeError, ValueError):
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"Asiento inválido en known_cards: {key!r}")
            if seat not in cast:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"known_cards del asiento {seat}, que no "
                                "está ocupado.")
            cards = self._parse_cards(raw, context=f"cartas del asiento {seat}")
            if len(cards) != hand_size:
                raise FeedError(
                    "NUMERO_CARTAS",
                    f"Las cartas conocidas del asiento {seat} deben ser "
                    f"{hand_size} en {table['variant']}; llegaron {len(cards)}.")
            known_cards[seat] = cards
        # Duplicadas sobre AMBOS boards completos + las manos
        # conocidas (en mesa llena de doble board, 10 + manos).
        groups = {f"board {j + 1}": b for j, b in enumerate(boards)}
        for seat, cards in known_cards.items():
            groups[f"asiento {seat}"] = cards
        self._check_no_duplicates(groups)

        seats_state_raw = hand.get("seats_state")
        if not isinstance(seats_state_raw, list):
            raise FeedError(
                "SNAPSHOT_INVALIDO",
                "La mano del snapshot necesita «seats_state»: el estado "
                "de cada asiento ocupado (stack, street_bet, folded).")
        seats_state: dict[int, dict] = {}
        for entry in seats_state_raw:
            if not isinstance(entry, dict):
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"seats_state inválido: {entry!r}")
            seat = entry.get("seat")
            if isinstance(seat, bool) or not isinstance(seat, int) \
                    or seat not in cast:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"seats_state de asiento no ocupado: {seat!r}")
            row = {}
            for field in ("stack", "street_bet"):
                value = entry.get(field)
                if not _es_numero(value) or float(value) < 0:
                    raise FeedError(
                        "SNAPSHOT_INVALIDO",
                        f"«{field}» del asiento {seat} inválido: {value!r}")
                row[field] = _money(value)
            row["hand_bet"] = _money(entry.get("hand_bet", row["street_bet"]))
            if not _es_numero(entry.get("hand_bet", row["hand_bet"])):
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"«hand_bet» del asiento {seat} inválido.")
            row["folded"] = bool(entry.get("folded", False))
            seats_state[seat] = row
        if set(seats_state) != set(cast):
            raise FeedError(
                "SNAPSHOT_INVALIDO",
                "seats_state debe cubrir TODOS los asientos ocupados "
                f"({sorted(cast)}); llegaron {sorted(seats_state)}.")
        pot_carried = hand.get("pot_carried")
        current_bet = hand.get("current_bet")
        turn_seat = hand.get("turn_seat")
        last_raise_size = hand.get("last_raise_size")
        for label, value in (("pot_carried", pot_carried),
                             ("current_bet", current_bet)):
            if not _es_numero(value) or float(value) < 0:
                raise FeedError("SNAPSHOT_INVALIDO",
                                f"«{label}» de la mano inválido: {value!r}")
        if turn_seat is not None and (
                isinstance(turn_seat, bool) or not isinstance(turn_seat, int)
                or turn_seat not in cast):
            raise FeedError("SNAPSHOT_INVALIDO",
                            f"turn_seat inválido: {turn_seat!r}")
        if last_raise_size is not None and (
                not _es_numero(last_raise_size) or float(last_raise_size) <= 0):
            raise FeedError("SNAPSHOT_INVALIDO",
                            f"last_raise_size inválido: {last_raise_size!r}")
        hand_number = hand.get("hand_number", 1)
        if isinstance(hand_number, bool) or not isinstance(hand_number, int) \
                or hand_number < 1:
            raise FeedError("SNAPSHOT_INVALIDO",
                            f"hand_number inválido: {hand_number!r}")
        restore = {
            "hand_number": hand_number,
            "button": button,
            "street_index": street_index,
            "pot_carried": _money(pot_carried),
            "current_bet": _money(current_bet),
            "last_raise_size": (
                _money(last_raise_size) if last_raise_size is not None else None),
            "turn_seat": turn_seat,
            "seats_state": seats_state,
            "boards": boards,
        }
        return {"hand_id": hand_id, "board": board, "boards": boards,
                "known_cards": known_cards, "restore": restore}

    def _reseat(self, table_id: int, cast: dict) -> None:
        """Reconstruye el elenco de la mesa desde el snapshot, por las
        vías del almacén de mesas que inyecta el servidor (la sesión
        se resetea: cambió el elenco, como al sentar/levantar a
        mano). El receptor nunca abre bases por su cuenta."""
        if self._reseat_cb is None:
            raise FeedError(
                "SNAPSHOT_INVALIDO",
                "El elenco del snapshot difiere del de la mesa y este "
                "receptor no puede re-sentar mesas: sienta el elenco "
                "en el programa o manda un snapshot con el mismo "
                "elenco.")
        self._reseat_cb(table_id, cast)
        self._reset_session(table_id)

    def _sync_stacks(self, table_id: int, table: dict, cast: dict) -> None:
        """Elenco igual, stacks distintos: se ajusta lo registrado
        por la vía que inyecta el servidor."""
        current = {s["seat"]: s for s in table["seats"]}
        changed = {s: cast[s]["stack"] for s in cast
                   if _money(current[s]["stack_bb"]) != cast[s]["stack"]}
        if not changed:
            return
        if self._set_stacks_cb is None:
            raise FeedError(
                "SNAPSHOT_INVALIDO",
                "Los stacks del snapshot difieren de los de la mesa y "
                "este receptor no puede ajustarlos.")
        self._set_stacks_cb(table_id, changed)

    @staticmethod
    def _stack_minimo_para_accion(session, action, amount) -> float:
        """Stack mínimo que la acción prueba para un asiento nuevo.

        El asiento admitido entra con lo justo para que SU acción
        sea válida; si después actúa más, la resincronización de
        stack de ``_ev_action`` lo repone (el tráfico vivo manda).
        «post»/«bet»/«raise» traen el monto en el evento; «call»
        sin monto iguala la apuesta vigente (su street_bet es 0);
        «check»/«fold» no necesitan fichas.
        """
        if action == "post" or action in ("bet", "raise"):
            return _money(amount) if _es_numero(amount) else 0.0
        if action == "call":
            if _es_numero(amount):
                return _money(amount)
            return _money(max(0.0, session.current_bet))
        return 0.0

    def _admitir_asiento_nuevo(self, table_id: int, table: dict,
                               feed: _TableFeed, seat,
                               stack_minimo: float):
        """Admite un asiento NUEVO corroborado en el roster y en la
        sesión. Devuelve la lista de ocupados actualizada, o None si
        el asiento no se puede admitir (fuera de rango o mal formado:
        entonces el rechazo ASIENTO_INVALIDO de siempre sigue).

        Vivo 2026-12-04, mesa 13 (PLO5 cash, jugador3) y mesa 14
        (PLO6_DB, jugador2): un jugador se sienta en un asiento
        vacío y ya está jugando la mano en curso, pero el roster del
        cerebro no lo trae — el snapshot que lo añade llega entre
        manos o no llega a tiempo. Sus acciones se rechazaban
        ASIENTO_INVALIDO y el hand_end con él de ganador se
        rechazaba («El ganador 4 no está sentado en la mesa») y la
        mano se abandonaba (CIERRE_FORZADO); la mano siguiente
        también se desincronizaba. La acción (o el cierre) ES la
        corroboración de que el asiento está ocupado: se admite sin
        resetear la sesión ni tocar bote, calle, apuestas ni a los
        demás asientos. El stack es el mínimo que la acción prueba;
        el próximo snapshot/resync desde start_info lo corrige. La
        admisión es idempotente: si el asiento ya está en el roster
        o en la sesión, no se duplica. Sin el cable de sentar
        (``seat_one``), la admisión es solo en memoria (la sesión):
        la mano sigue, y el próximo snapshot fija el roster del
        almacén.
        """
        num_seats = int(table.get("num_seats") or 6)
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or not 1 <= seat <= num_seats:
            return None
        session = self._get_session(table)
        occupied = [s["seat"] for s in table["seats"]
                    if s["kind"] != "empty"]
        nombre = "seat%s" % seat
        minimo = _money(stack_minimo) if _es_numero(stack_minimo) else 0.0
        if seat not in occupied and self._seat_one_cb is not None:
            try:
                self._seat_one_cb(table_id, seat, "rival", nombre, minimo)
            except Exception:
                # El almacén no lo sentó (p. ej. ya ocupado ahí):
                # la admisión en memoria sigue valiendo para la mano.
                pass
        try:
            session.add_seat(seat, "rival", nombre, minimo)
        except TableSessionError:
            # Ya estaba en la sesión: la admisión es idempotente.
            pass
        feed.note("asiento_nuevo_admitido", {
            "asiento": seat, "stack_minimo": minimo, "mesa": table_id})
        return [s["seat"] for s in session.snapshot()["seats"]
                if s["kind"] != "empty"]

    def _force_close_hand(self, table_id: int, table: dict,
                          feed: _TableFeed, *, reason: str,
                          hand_id=None, event=None) -> dict:
        """Cierra a la fuerza una mano que quedó abierta sin un
        cierre válido.

        Vivo 2026-12-03, mesa 4: el hand_end fue rechazado
        GANADORES_INVALIDOS (bote en 0 porque todas las acciones
        se rechazaron FUERA_DE_TURNO) y cada mano nueva se rechazó
        MANO_ACTIVA para siempre — la mano anterior nunca cerró.
        La mano terminó en la realidad; dejarla abierta envenena
        la mesa. No se otorga bote (no hay reparto válido que
        hacer): los stacks se corrigen con el próximo
        snapshot/resync desde start_info. La anomalía queda
        registrada en el log de la mesa y en la bitácora.
        """
        old = feed.hand_id or hand_id
        feed.note("mano_cerrada_a_la_fuerza", {
            "mano": old, "motivo": reason})
        self._log_rejection(table_id, {"type": "hand_end"},
                            "CIERRE_FORZADO",
                            f"Mano {old} cerrada a la fuerza: {reason}")
        # Historial de bugs (docs/historial_bugs.md): el cierre
        # forzado es un incidente (CIERRE_FORZADO en
        # CODIGOS_HISTORIAL): la mano se perdió sin otorgar bote.
        # El contexto (usuario) sale del evento que lo provoca;
        # la mano y la mesa, de la mano cerrada, no de la nueva.
        # Como el resto del registro, es secundario y nunca puede
        # romper la mano.
        if self._historial_path is not None:
            try:
                ctx = extraer_contexto(event)
                _roomid, mano = parsear_gameid(old) \
                    if isinstance(old, str) else (None, None)
                registrar_incidente(
                    self._historial_path, tipo="CIERRE_FORZADO",
                    detalle=f"Mano {old} cerrada a la fuerza: {reason}",
                    usuario=ctx.get("usuario"),
                    roomid=_roomid if _roomid is not None else table_id,
                    gameid=old if isinstance(old, str) else None,
                    mano=mano)
            except Exception:
                pass
        self._reset_session(table_id)
        _v, _hs, num_boards = self._table_variant(table)
        feed.phase = "idle"
        feed.hand_id = None
        feed.hand_kind = None
        feed.hand_kind_raw = None
        feed.hero_cards = []
        feed.hero_actions_sin_cartas = []
        feed.reset_boards(num_boards)
        feed.known_cards = {}
        # El cierre forzado también entierra el estado de la
        # UNIÓN de la mano cerrada (hallazgo β, ronda 4,
        # 2026-12-05): el cierre natural ya lo hace al aplicar
        # el hand_end (``_union_despues_de_aplicar``), pero el
        # forzado nace dentro del receptor y no pasaba por ahí
        # — las cartas fusionadas sobrevivían y, con el hand_id
        # REUTILIZADO entre visitas a la misma sala, la mano
        # siguiente heredaba el conflicto: su hero_cards moría
        # con CARTAS_YA_DECLARADAS contra las cartas de la mano
        # muerta. Se limpian las cartas fusionadas y los slots
        # SIN APLICAR de la mano cerrada (zombis: su mano ya no
        # existe y frenarían la cadena de la siguiente). El
        # slot que se está aplicando en este instante (el que
        # trajo el hand_end inválido o el hand_start que forzó
        # el cierre) no se toca: su aplicación está en curso y
        # su contabilidad corre por el camino de siempre.
        union = feed.union
        if union.active:
            union.merged_cards.clear()
            en_curso = union.aplicando_slot
            for key, slot in list(union.slots.items()):
                if key[0] == old \
                        and slot.applied_fingerprint is None \
                        and slot is not en_curso:
                    union.slots.pop(key, None)
        return {"hand_end": "forced_close", "mano": old,
                "motivo": reason}

    # ------------------------------------------------------------------
    # hand_start / hero_cards / board / action / hand_end
    # ------------------------------------------------------------------
    def _ev_hand_start(self, table_id: int, table: dict, feed: _TableFeed,
                       event: dict) -> dict:
        _variant, _hand_size, num_boards = self._table_variant(table)
        self._hero_seat(table)
        hand_id = event.get("hand_id")
        if hand_id is None:
            raise FeedError("JSON_INVALIDO",
                            "«hand_start» necesita «hand_id».")
        session = self._get_session(table)
        # Mano atorada (vivo 2026-12-03, mesa 4): si hay una mano
        # en curso y llega el hand_start de OTRA mano, la anterior
        # terminó en la realidad sin cierre válido — se cierra a la
        # fuerza ANTES de abrir la nueva, nunca se rechaza la nueva
        # por la anterior. Una mano atorada no para la mesa.
        stuck = feed.phase == "hand" or (
            session.hand_active
            and (session.pot_total > 0 or session.action_log))
        if stuck:
            if feed.phase == "hand" and hand_id == feed.hand_id:
                # La misma mano ya está abierta: reintento
                # idempotente (segunda pantalla de la unión, o
                # reemisión del mismo hand_start).
                return {"hand_started": hand_id, "button": session.button,
                        "boards": [list(b) for b in feed.boards],
                        "hand_kind": feed.hand_kind,
                        "already_open": True}
            if self._es_mano_retrocedida(feed, hand_id):
                # Retroceso de hand_id (ronda 6, 2026-12-05): el
                # hand_start nombra una mano ANTERIOR a la viva —
                # es el flujo de una pantalla que volvió con su
                # contador reiniciado, no una mano nueva. Cerrar
                # la viva para abrir la vieja es el envenenamiento
                # de la resistencia final (la mesa murió desde la
                # mano 49): la mano viva MANDA y la vieja se
                # rechaza; el flujo rezagado se realinea en la
                # unión (sus datos se re-etiquetan a la mano en
                # curso) o resincroniza con un snapshot de la
                # mano vigente.
                raise FeedError(
                    "MANO_RETROCEDIDA",
                    f"El hand_start trae hand_id={hand_id!r}, una "
                    f"mano anterior a la que está en curso "
                    f"({feed.hand_id!r}): ninguna mano entrante "
                    "puede retroceder la mano canónica de la mesa.",
                    status=409)
            self._force_close_hand(
                table_id, table, feed,
                reason="nueva mano sin cierre previo",
                hand_id=feed.hand_id, event=event)
            session = self._get_session(table)
        elif self._es_mano_retrocedida(feed, hand_id):
            # Sin mano viva, el retroceso se juzga contra la
            # ÚLTIMA mano abierta: un hand_start rezagado que
            # llega entre manos tampoco puede abrir su mano
            # vieja como si fuera nueva (la fantasma nacería
            # entre manos y los eventos reales de la siguiente
            # mano chocarían contra ella igual).
            raise FeedError(
                "MANO_RETROCEDIDA",
                f"El hand_start trae hand_id={hand_id!r}, una "
                f"mano anterior a la última abierta "
                f"({feed.last_hand_id!r}): ninguna mano entrante "
                "puede retroceder la mano canónica de la mesa.",
                status=409)
        button = event.get("button")
        occupied = [s["seat"] for s in table["seats"] if s["kind"] != "empty"]
        num_seats = int(table.get("num_seats") or 6)
        if isinstance(button, bool) or not isinstance(button, int) \
                or not 1 <= button <= num_seats:
            raise FeedError(
                "ASIENTO_INVALIDO",
                f"Botón inválido: {button!r} (asientos ocupados: {occupied}).")
        if button not in occupied:
            # Botón muerto (Hugo, 2026-12-03, mesa 6): el jugador
            # del botón se salió y el botón se QUEDA en ese asiento
            # vacío — NO se mueve al siguiente ocupado. La mano se
            # abre igual; las ciegas las postean los siguientes
            # ocupados (obligadas) y el turno las salta. Antes, el
            # hand_start se rechazaba entero y la mano se saltaba
            # («mano que no juega»).
            feed.note("boton_muerto", {
                "boton": button, "ocupados": occupied,
                "mano": hand_id})
        # Asientos en 0 (Hugo, vivo 2026-12-03 — sustituye el
        # blindaje v2.2): un asiento ocupado con el stack vivo en 0
        # NO juega la mano (no recibe cartas; la sesión nunca le da
        # el turno: _next_actor exige stack > 0) pero TAMPOCO
        # bloquea la mesa. El sistema lo deja sentado ~30 s para que
        # recompre y se reevalúa cada mano: el ingestor
        # resincroniza los stacks vivos desde
        # DealerInfoRSP.start_info antes de cada mano. Sin
        # temporizador en el cerebro. La mano se abre y el asiento
        # en 0 simplemente no actúa; se deja nota de diagnóstico.
        sin_fichas = [
            row["seat"] for row in session.snapshot()["seats"]
            if row["kind"] != "empty" and _money(row["stack"]) == 0
        ]
        if sin_fichas:
            feed.note("asientos_sin_fichas_saltados", {
                "asientos": sin_fichas, "mano": hand_id})
        # La sesión abre con la lista de boards de la variante:
        # una lista vacía por board, por separado (§12, punto 7).
        empty_boards = [[] for _ in range(num_boards)]
        # Repartidos de ESTA mano (2026-12-03, mesa 6 mano 22): el
        # hand_start trae «dealt» (asientos del contrato con
        # is_in_game=true en el DealerInfoRSP). Sin la lista
        # (alimentadores viejos), todos los ocupados, como siempre.
        dealt = event.get("dealt")
        if isinstance(dealt, list):
            dealt = [int(s) for s in dealt
                     if isinstance(s, int) and not isinstance(s, bool)]
        else:
            dealt = None
        try:
            result = session.begin_hand(
                button=button, boards=empty_boards, dealt=dealt)
        except TableSessionError as exc:
            raise FeedError("MANO_ACTIVA", str(exc), status=409) from exc
        feed.phase = "hand"
        feed.hand_id = hand_id
        self._registrar_apertura_mano(feed, hand_id)
        feed.hero_cards = []
        feed.hero_actions_sin_cartas = []
        feed.reset_boards(num_boards)
        feed.known_cards = {}
        # Tipo de mano (v2.5): la etiqueta del hand_start manda;
        # sin ella, la regla permanente declarada de la mesa.
        kind, raw_unknown = _resolve_hand_kind(
            event.get("hand_kind"), feed.special_hands)
        feed.hand_kind = kind
        feed.hand_kind_raw = raw_unknown
        if raw_unknown is not None:
            feed.note("hand_kind_desconocido", {
                "hand_id": hand_id, "hand_kind_raw": raw_unknown,
                "tratada_como": kind})
        return {"hand_started": hand_id, "button": result["button"],
                "boards": empty_boards, "hand_kind": kind}

    def _ev_hero_cards(self, table_id: int, table: dict, feed: _TableFeed,
                       event: dict) -> dict:
        _variant, hand_size, _num_boards = self._table_variant(table)
        hero = self._hero_seat(table)
        self._require_hand(feed, event)
        cards = self._parse_cards(event.get("cards"),
                                  context="cartas del héroe")
        if len(cards) != hand_size:
            raise FeedError(
                "NUMERO_CARTAS",
                f"La mano del héroe en {table['variant']} lleva "
                f"{hand_size} cartas; llegaron {len(cards)}.")
        if feed.hero_cards:
            if sorted(feed.hero_cards) == sorted(cards):
                return {"hero_cards": "already_known"}
            raise FeedError(
                "CARTAS_YA_DECLARADAS",
                "El héroe ya tenía cartas declaradas en esta mano y "
                "las nuevas no coinciden: si la lectura era errónea, "
                "resincroniza con un «snapshot».",
                status=409)
        # Duplicadas contra AMBOS boards + las demás manos conocidas.
        groups = {"héroe": cards}
        for j, b in enumerate(feed.boards):
            groups[f"board {j + 1}"] = list(b)
        for seat, known in feed.known_cards.items():
            if seat != hero:
                groups[f"asiento {seat}"] = known
        self._check_no_duplicates(groups)
        feed.hero_cards = cards
        feed.known_cards[hero] = cards
        out = {"hero_cards": "registered", "seat": hero}
        # Cartas tardías (Fase 1 del diagnóstico CC): si el
        # héroe ya había actuado y su acción se rechazó por
        # CARTAS_HEROE_AUSENTES, se reaplica AHORA — el estado
        # queda curado antes de que el payload de esta misma
        # respuesta evalúe el consejo, y ningún consejo calculado
        # sin cartas sobrevive a este momento.
        reaplicadas = self._replay_hero_actions(table_id, table, feed)
        if reaplicadas:
            out["hero_action_replayed"] = reaplicadas
        return out

    def _accion_ya_en_log(self, session, entrada: dict) -> bool:
        """True si el log de la sesión ya trae la acción anotada
        (el emisor la reintentó tras las cartas y ya entró): no
        se reaplica dos veces."""
        for e in session.action_log:
            if e.get("seat") != entrada["seat"]:
                continue
            if e.get("action") != entrada["action"]:
                continue
            if e.get("street") != entrada.get("street"):
                continue
            if entrada["action"] == "call":
                if _money(e.get("amount") or 0) == \
                        _money(entrada.get("amount") or 0):
                    return True
            elif entrada["action"] in ("bet", "raise"):
                if _money(e.get("raise_to") or 0) == \
                        _money(entrada.get("amount") or 0):
                    return True
            else:  # fold / check: asiento+acción+calle bastan
                return True
        return False

    def _replay_hero_actions(self, table_id: int, table: dict,
                             feed: _TableFeed) -> list:
        """Reaplica las acciones del héroe que se rechazaron por
        CARTAS_HEROE_AUSENTES ahora que las cartas ya están.

        Devuelve las acciones reaplicadas (para el detalle del
        evento hero_cards). Las de otra mano se descartan
        (rancias); las que ya entraron por reintento del emisor
        no se duplican. Si una reaplicación falla, se anota y
        se para: las siguientes dependían de ella.
        """
        pendientes = feed.hero_actions_sin_cartas
        if not pendientes:
            return []
        feed.hero_actions_sin_cartas = []
        session = self._get_session(table)
        aplicadas = []
        for entrada in pendientes:
            if entrada.get("hand_id") != feed.hand_id:
                continue  # de otra mano: rancia, se descarta
            if self._accion_ya_en_log(session, entrada):
                continue  # ya entró por reintento del emisor
            ev = {"type": "action", "seat": entrada["seat"],
                  "action": entrada["action"],
                  "amount": entrada.get("amount"),
                  "hand_id": entrada.get("hand_id")}
            try:
                self._ev_action(table_id, table, feed, ev)
            except FeedError as exc:
                feed.note("accion_heroe_replay_falla", {
                    "seat": entrada["seat"],
                    "action": entrada["action"],
                    "code": exc.code})
                break
            aplicadas.append(entrada["action"])
            feed.note("accion_heroe_reaplicada", {
                "seat": entrada["seat"],
                "action": entrada["action"],
                "hand_id": entrada.get("hand_id")})
        return aplicadas

    def _parse_board_event(self, event: dict, num_boards: int,
                           street: str) -> list[list[str]]:
        """Las cartas NUEVAS de la calle, una lista POR board (§12).

        Board sencillo: la forma histórica — ``cards`` plano (o
        ``boards`` con una lista). Doble board: ``boards`` con las
        DOS listas por separado y en el mismo orden de la mesa
        (también se acepta ``cards`` como lista de dos listas). Un
        ``cards`` plano en doble board es ambiguo: no dice qué
        cartas van a cada board → NUMERO_CARTAS.
        """
        expected = BOARD_NEW_CARDS[street]
        raw_boards = event.get("boards")
        raw_cards = event.get("cards")
        if raw_boards is None and isinstance(raw_cards, list) \
                and raw_cards and all(isinstance(c, list) for c in raw_cards):
            raw_boards = raw_cards
            raw_cards = None
        if raw_boards is not None:
            if not isinstance(raw_boards, list) \
                    or len(raw_boards) != num_boards:
                raise FeedError(
                    "NUMERO_CARTAS",
                    f"El evento «board» de esta mesa trae "
                    f"{num_boards} lista(s) de cartas nuevas (una por "
                    f"board); llegó {raw_boards!r}.")
            new_boards = []
            for j, raw in enumerate(raw_boards):
                cards = self._parse_cards(
                    raw, context=f"cartas nuevas del board {j + 1} "
                                 f"({street})")
                if len(cards) != expected:
                    raise FeedError(
                        "NUMERO_CARTAS",
                        f"El {street} trae {expected} carta(s) NUEVAS "
                        f"por board; el board {j + 1} trae {len(cards)}.")
                new_boards.append(cards)
            return new_boards
        if num_boards == 2:
            raise FeedError(
                "NUMERO_CARTAS",
                "En doble board el evento «board» debe traer las "
                "cartas nuevas de AMBOS boards por separado: "
                "«boards»: [[...], [...]] (una lista por board, en "
                "el mismo orden); un «cards» plano no dice qué va "
                "a cada board.")
        cards = self._parse_cards(raw_cards,
                                  context=f"cartas del {street}")
        if len(cards) != expected:
            raise FeedError(
                "NUMERO_CARTAS",
                f"El {street} trae {expected} carta(s) "
                f"NUEVAS; llegaron {len(cards)}.")
        return [cards]

    def _parse_accumulated_board_event(self, event: dict, num_boards: int,
                                       street: str) -> list[list[str]]:
        """El board ACUMULADO de una calle (flop 3, turn 4, river 5
        por board): la forma que trae el board del turn cuando el
        flop no se emitió — el acumulado trae dentro las cartas que
        faltan. Devuelve las listas acumuladas por board."""
        cumulative = {"flop": 3, "turn": 4, "river": 5}[street]
        raw_boards = event.get("boards")
        raw_cards = event.get("cards")
        if raw_boards is None and isinstance(raw_cards, list) \
                and raw_cards and all(isinstance(c, list) for c in raw_cards):
            raw_boards = raw_cards
            raw_cards = None
        if raw_boards is not None:
            if not isinstance(raw_boards, list) \
                    or len(raw_boards) != num_boards:
                raise FeedError(
                    "NUMERO_CARTAS",
                    f"El board acumulado del {street} trae "
                    f"{num_boards} lista(s) (una por board); llegó "
                    f"{raw_boards!r}.")
            acc = []
            for j, raw in enumerate(raw_boards):
                cards = self._parse_cards(
                    raw, context=f"board acumulado {j + 1} ({street})")
                if len(cards) != cumulative:
                    raise FeedError(
                        "NUMERO_CARTAS",
                        f"El board acumulado del {street} trae "
                        f"{cumulative} cartas por board; el board "
                        f"{j + 1} trae {len(cards)}.")
                acc.append(cards)
            return acc
        if num_boards == 2:
            raise FeedError(
                "NUMERO_CARTAS",
                "En doble board el board acumulado debe traer las "
                "cartas de AMBOS boards por separado: "
                "«boards»: [[...], [...]] (una lista por board).")
        cards = self._parse_cards(
            raw_cards, context=f"board acumulado del {street}")
        if len(cards) != cumulative:
            raise FeedError(
                "NUMERO_CARTAS",
                f"El board acumulado del {street} trae {cumulative} "
                f"cartas; llegaron {len(cards)}.")
        return [cards]

    def _ev_board(self, table_id: int, table: dict, feed: _TableFeed,
                  event: dict) -> dict:
        _variant, _hand_size, num_boards = self._table_variant(table)
        self._require_hand(feed, event)
        session = self._get_session(table)
        street = event.get("street")
        if street not in BOARD_NEW_CARDS:
            raise FeedError(
                "CALLE_INCORRECTA",
                f"Calle de board inválida: {street!r} (flop/turn/river).",
                status=409)
        current = STREET_NAMES[session.street_index]
        expected_next = {"preflop": "flop", "flop": "turn",
                         "turn": "river"}.get(current)
        orden = ["preflop", "flop", "turn", "river"]
        if expected_next is None \
                or orden.index(street) < orden.index(expected_next):
            raise FeedError(
                "CALLE_INCORRECTA",
                f"La mesa está en {current} y el evento trae el "
                f"{street}: el board avanza flop → turn → river, una "
                "calle por evento.",
                status=409)
        if street != expected_next:
            # La calle salta por encima de la que toca (el flop no
            # se emitió y llega el board del turn): el evento debe
            # traer el board ACUMULADO de la calle, que trae dentro
            # las cartas que faltan. Se aplican las calles que
            # faltan en orden (flop y luego turn), en vez de
            # rechazar el turn con CALLE_INCORRECTA y dejar la mano
            # atorada en preflop sin consejo (vivo 2026-12-03). Un
            # turn con SOLO su carta nueva no trae las que faltan y
            # se sigue rechazando (no se inventa el flop).
            return self._ev_board_salto(
                table_id, table, feed, event, session, street,
                current, num_boards)
        new_boards = self._parse_board_event(event, num_boards, street)
        # Duplicadas sobre las 10 cartas de AMBOS boards (acumulados
        # + nuevos) + las manos conocidas. Las cartas conocidas YA
        # incluyen las del héroe (hero_cards y el snapshot las
        # guardan en known_cards por asiento).
        groups: dict[str, list[str]] = {}
        for j, b in enumerate(feed.boards):
            groups[f"board {j + 1}"] = list(b)
        for j, cards in enumerate(new_boards):
            groups[f"board nuevo {j + 1}"] = cards
        for seat, known in feed.known_cards.items():
            groups[f"asiento {seat}"] = known
        self._check_no_duplicates(groups)
        try:
            result = session.apply_board(new_boards)
        except TableSessionError as exc:
            raise FeedError("CALLE_INCORRECTA", str(exc), status=409) from exc
        feed.boards = [list(b) for b in result["boards"]]
        detail = {"board": result["street"], "cards": new_boards[0],
                  "board_so_far": list(feed.board),
                  "boards": [list(b) for b in feed.boards]}
        if num_boards == 2:
            detail["cards_boards"] = new_boards
            detail["board2_so_far"] = list(feed.boards[1])
        return detail

    @staticmethod
    def _trae_solo_nuevas(event: dict, street: str) -> bool:
        """True si el evento trae por board SOLO las cartas nuevas
        de la calle (flop 3, turn 1, river 1), no el acumulado."""
        n = BOARD_NEW_CARDS[street]
        raw_boards = event.get("boards")
        raw_cards = event.get("cards")
        if raw_boards is None and isinstance(raw_cards, list) \
                and raw_cards and all(isinstance(c, list)
                                      for c in raw_cards):
            raw_boards = raw_cards
            raw_cards = None
        if isinstance(raw_boards, list):
            return bool(raw_boards) and all(
                isinstance(b, list) and len(b) == n for b in raw_boards)
        return isinstance(raw_cards, list) and len(raw_cards) == n

    def _ev_board_salto(self, table_id: int, table: dict, feed: _TableFeed,
                        event: dict, session, street: str, current: str,
                        num_boards: int) -> dict:
        """Board de una calle que salta por encima de la que toca
        (p. ej. turn en preflop, con el flop perdido): el evento
        debe traer el board ACUMULADO de la calle, que trae dentro
        las cartas que faltan. Se parte el acumulado en las calles
        que faltan y se aplican en orden (flop y luego turn); el
        prefijo acumulado debe coincidir con el board ya emitido
        (si no, el alimentador trae otro flop: se rechaza). Sin
        board acumulado (el turn trae solo su carta nueva), no hay
        de dónde sacar el flop y se rechaza con CALLE_INCORRECTA
        como siempre: el flop no se inventa."""
        orden = ["preflop", "flop", "turn", "river"]
        calles = orden[orden.index(current) + 1:orden.index(street) + 1]
        try:
            acc = self._parse_accumulated_board_event(
                event, num_boards, street)
        except FeedError as exc:
            # El evento trae SOLO las cartas nuevas de la calle (no
            # el acumulado): el diagnóstico de siempre es
            # CALLE_INCORRECTA (la calle no toca), no NUMERO_CARTAS
            # — el problema no es el conteo, es que el flop no se
            # emitió y el board no trae sus cartas.
            if exc.code == "NUMERO_CARTAS" \
                    and self._trae_solo_nuevas(event, street):
                raise FeedError(
                    "CALLE_INCORRECTA",
                    f"La mesa está en {current} y el evento trae el "
                    f"{street} con solo sus cartas nuevas: el flop "
                    "no se emitió y el board no trae las cartas que "
                    "faltan; no se inventa.",
                    status=409) from exc
            raise
        ya = len(session.boards[0]) if session.boards else 0
        for j, b in enumerate(acc):
            emitido = list(session.boards[j]) if session.boards else []
            if list(b[:ya]) != emitido:
                raise FeedError(
                    "CALLE_INCORRECTA",
                    f"El board acumulado del {street} no coincide "
                    f"con el {current} ya emitido (board {j + 1}): "
                    f"el acumulado trae {list(b[:ya])} y la mesa "
                    f"llevaba {emitido}.")
        chunks = []
        for calle in calles:
            n = BOARD_NEW_CARDS[calle]
            chunks.append([list(b[ya:ya + n]) for b in acc])
            ya += n
        groups: dict[str, list[str]] = {}
        for j, b in enumerate(feed.boards):
            groups[f"board {j + 1}"] = list(b)
        for k, calle in enumerate(calles):
            for j, cards in enumerate(chunks[k]):
                groups[f"board nuevo {calle} {j + 1}"] = cards
        for seat, known in feed.known_cards.items():
            groups[f"asiento {seat}"] = known
        self._check_no_duplicates(groups)
        result = None
        for chunk in chunks:
            try:
                result = session.apply_board(chunk)
            except TableSessionError as exc:
                raise FeedError(
                    "CALLE_INCORRECTA", str(exc), status=409) from exc
        feed.boards = [list(b) for b in result["boards"]]
        detail = {"board": result["street"], "cards": chunks[-1][0],
                  "board_so_far": list(feed.board),
                  "boards": [list(b) for b in feed.boards],
                  "calles_recuperadas": calles[:-1]}
        if num_boards == 2:
            detail["cards_boards"] = chunks[-1]
            detail["board2_so_far"] = list(feed.boards[1])
        return detail

    def _detectar_desviacion(self, table_id: int, feed: _TableFeed,
                             session, seat: int, out: dict) -> dict | None:
        """Compara la acción real del héroe con el último consejo.

        Mano 20, mesa 14 (2026-12-04): el cerebro dijo CHECK en
        el turn y el héroe apostó 32 — eso es una desviación
        («este era el consejo y tú hiciste esto», como la APK
        vieja). Se registra en la bitácora (note "desviacion") y
        en ``feed.deviations`` para que el panel/overlay la
        muestre. No bloquea nada: es solo un registro.

        Solo se compara si hay un último consejo para ESTA mano,
        ESTA calle y ESE asiento (el consejo que el héroe vio).
        Los posteos son forzados, no decisiones: no se comparan.
        La acción se normaliza (BET/RAISE del consejo son la
        misma «agresiva» que el «raise» de la sesión); el monto
        comparado es lo que el héroe AÑADE — el consejo trae «a
        añadir» y la acción real también (``out["amount"]`` es lo
        añadido: en bet/raise el TOTAL menos lo que ya llevaba,
        en call lo que iguala, en check/fold 0).
        """
        last = feed.last_advice
        if not last:
            return None
        if last.get("hand_id") != feed.hand_id:
            return None
        if last.get("seat") != seat:
            return None
        street = STREET_NAMES[session.street_index]
        if last.get("street") != street:
            return None
        consejo_accion = str(last.get("action") or "").upper()
        real_accion = str(out.get("action") or "").upper()
        # Normalizar: BET y RAISE del consejo son la misma
        # «agresiva» que el «raise» de la sesión (la sesión no
        # distingue primera apuesta de subida).
        def _norm(a):
            return "RAISE" if a in ("BET", "RAISE") else a
        consejo_n = _norm(consejo_accion)
        real_n = _norm(real_accion)
        consejo_monto = _money(last.get("amount") or 0.0)
        real_monto = _money(out.get("amount") or 0.0)
        if consejo_n == real_n and consejo_monto == real_monto:
            return None
        desviacion = {
            "hand_id": feed.hand_id,
            "street": street,
            "seat": seat,
            "consejo": {"action": consejo_accion,
                        "amount": consejo_monto},
            "real": {"action": real_accion, "amount": real_monto},
        }
        feed.deviations.append(desviacion)
        feed.note("desviacion", dict(desviacion))
        return desviacion

    def _ev_action(self, table_id: int, table: dict, feed: _TableFeed,
                   event: dict) -> dict:
        self._require_hand(feed, event)
        hero = self._hero_seat(table)
        session = self._get_session(table)
        if not session.hand_active:
            raise FeedError(
                "SIN_MANO",
                "La mano de la sesión ya se cerró: manda «hand_end» o "
                "resincroniza con un «snapshot».",
                status=409)
        seat = event.get("seat")
        occupied = [s["seat"] for s in table["seats"] if s["kind"] != "empty"]
        admitido_nuevo = False
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or seat not in occupied:
            # Asiento nuevo corroborado (vivo 2026-12-04, mesa 13/14):
            # un jugador se sentó en un asiento vacío y ya está
            # actuando en la mano en curso, pero el roster no lo trae.
            # La acción ES la corroboración: se admite (sin resetear
            # la sesión) y se sigue. Un asiento fuera de rango o mal
            # formado sigue rechazándose como siempre.
            admitidos = self._admitir_asiento_nuevo(
                table_id, table, feed, seat,
                self._stack_minimo_para_accion(
                    session, event.get("action"), event.get("amount")))
            if admitidos is not None:
                occupied = admitidos
                admitido_nuevo = True
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or seat not in occupied:
            raise FeedError(
                "ASIENTO_INVALIDO",
                f"Asiento de la acción inválido: {seat!r} "
                f"(ocupados: {occupied}).")
        action = event.get("action")
        if action not in ("fold", "check", "call", "bet", "raise", "post"):
            raise FeedError(
                "ACCION_DESCONOCIDA",
                f"Acción desconocida: {action!r} (fold/check/call/"
                "bet/raise/post).")
        snap_seat = next(s for s in session.snapshot()["seats"]
                         if s["seat"] == seat)
        if snap_seat["folded"]:
            raise FeedError(
                "ASIENTO_FOLDEADO",
                f"El asiento {seat} ya se retiró en esta mano.")
        # Resincronización de turno (vivo 2026-12-03, mesa 6 mano
        # #101 y mesa 7): el turno del cerebro se queda atrás — un
        # asiento con el stack desfasado que sí juega (emmaunav
        # marca 2 fichas y apuesta 10), o una acción perdida — y las
        # acciones reales llegan en orden pero con otro asiento en
        # turno. El tráfico vivo manda: el asiento del evento ES el
        # que actúa ahora. Se resincroniza el turno al evento y se
        # sigue (no se tira el evento: tirarlo dejaba al cerebro
        # atrás, sin consejo, y en cascada de rechazos — cada
        # acción siguiente también se rechazaba). La marca queda en
        # el resultado para que la bitácora lo vea. El «post» sigue
        # exento como siempre (FORCE_BB fuera de turno por diseño).
        # PERO la acción debe poder ser válida: un «call» sin nada
        # que igualar (to_call==0) o un «check» con apuesta
        # enfrente nunca son válidos, ni en turno ni fuera de él.
        # En ese caso se rechaza como FUERA_DE_TURNO (el contrato
        # anterior: el error es de turno, no de acción), sin
        # resincronizar. Solo se resincroniza cuando la acción
        # podría ser válida (bet/raise, call con algo que igualar,
        # fold, check sin apuesta enfrente).
        # Un asiento recién admitido (vivo 2026-12-04, mesa 13
        # mano 52): el roster no lo traía, así que el bote está
        # corto (sus apuestas no se contaron) y su subida real
        # supera el máximo pot-limit del bote falso. La admisión
        # ES evidencia de desync: se marca resync para que la
        # subida se acepte y el bote se reconstruya con ella, en
        # vez de rechazarla como SUBIDA_ILEGAL y trabar la mano.
        resync = admitido_nuevo
        if session.turn_seat is not None and seat != session.turn_seat \
                and action != "post":
            limits_ahora = session.legal_limits(seat)
            if (action == "call" and limits_ahora["to_call"] <= 0) \
                    or (action == "check"
                        and limits_ahora["to_call"] > 0):
                # Resincronización de la acción del HÉROE (vivo
                # 2026-12-04, mesa 12 mano 689): el turno se quedó
                # atorado en otro asiento (una acción previa se
                # perdió) y la acción del héroe se rechaza en
                # cadena como FUERA_DE_TURNO, así que el cerebro
                # deja de aconsejar aunque tenga cartas y board.
                # La acción ES la verdad: en el juego real solo
                # se puede actuar en su turno, así que si alguien
                # pasa es que no hay nada que igualar (la apuesta
                # vigente del cerebro está rancia) y si iguala es
                # que sí hay algo que igualar (la apuesta vigente
                # está corta). Se resincroniza la apuesta vigente
                # a lo que la acción prueba y se acepta, en vez de
                # quedarse atorado.
                # (vivo 2026-12-04, mesa 20: lo mismo le pasa a un
                # RIVAL fuera de turno — el turno se queda atorado
                # en el asiento 1, las acciones del 3 se rechazan
                # en cadena como FUERA_DE_TURNO y el consejo deja
                # de fluir para todos. El tráfico vivo manda para
                # cualquier asiento, no solo para el héroe.)
                if action == "check":
                    turno_antes = session.turn_seat
                    resync = True
                    session.current_bet = _money(
                        snap_seat["street_bet"])
                    session.set_turn(seat)
                    feed.note("turno_resincronizado",
                              {"seat": seat, "action": action,
                               "turno_antes": turno_antes,
                               "to_call_antes":
                                   limits_ahora["to_call"]})
                elif action == "call" \
                        and _es_numero(event.get("amount")) \
                        and float(event.get("amount")) > 0:
                    turno_antes = session.turn_seat
                    resync = True
                    # Misma invariante que la corrección de la
                    # mano 1428 (2026-12-24): el nivel de la calle
                    # nunca baja dentro de la calle. Aquí la
                    # dirección es MAYOR por precondición de la
                    # rama (se entra solo si el por-igualar del
                    # asiento es <= 0, o sea nivel <= su apuesta de
                    # calle, y el amount es positivo: calle +
                    # amount siempre supera el nivel); la guarda
                    # lo deja explícito y a prueba de cambios en
                    # la precondición.
                    _nivel_call = _money(
                        snap_seat["street_bet"]
                        + float(event.get("amount")))
                    if _nivel_call > session.current_bet:
                        session.current_bet = _nivel_call
                    session.set_turn(seat)
                    feed.note("turno_resincronizado",
                              {"seat": seat, "action": action,
                               "turno_antes": turno_antes,
                               "to_call_antes":
                                   limits_ahora["to_call"]})
                else:
                    # «call» sin monto: no se puede recomponer la
                    # apuesta vigente, pero el turno sí avanza al
                    # asiento del evento (el tráfico vivo manda).
                    turno_antes = session.turn_seat
                    resync = True
                    session.set_turn(seat)
                    feed.note("turno_resincronizado",
                              {"seat": seat, "action": action,
                               "turno_antes": turno_antes,
                               "to_call_antes":
                                   limits_ahora["to_call"]})
            else:
                resync = True
                session.set_turn(seat)
        if seat == hero and not feed.hero_cards \
                and action != "post":
            # Un posteo no es una decisión: no necesita las cartas
            # del héroe (el FORCE_BB se postea ANTES de repartir).
            if not feed.union.active:
                # Camino de UN alimentador: el rechazo no deja
                # rastro en ningún otro sitio y la acción ES la
                # verdad (el héroe ya actuó en la realidad: sin
                # este apunte, al llegar las cartas el cerebro
                # aconsejaría sobre un turno que ya no existe —
                # el FOLD rancio de la Fase 1 del diagnóstico
                # CC). Se anota para reaplicarla en cuanto las
                # cartas aterricen (_replay_hero_actions). En la
                # unión no hace falta: la acción vive en su slot
                # de voto, que queda diferido.
                entrada = {
                    "seat": seat, "action": action,
                    "amount": event.get("amount"),
                    "hand_id": feed.hand_id,
                    "street": session.snapshot()["street"],
                }
                if entrada not in feed.hero_actions_sin_cartas:
                    feed.hero_actions_sin_cartas.append(entrada)
                    feed.note("accion_heroe_sin_cartas", {
                        "seat": seat, "action": action,
                        "amount": event.get("amount"),
                        "hand_id": feed.hand_id})
            raise FeedError(
                "CARTAS_HEROE_AUSENTES",
                "Es acción del héroe y el programa no conoce sus "
                "cartas: manda «hero_cards» antes de su primera "
                "acción (sin cartas no hay consejo posible).",
                status=409)

        amount = event.get("amount")
        try:
            if action == "fold":
                result = session.fold(seat)
            elif action == "post":
                if not _es_numero(amount) or float(amount) <= 0:
                    raise FeedError(
                        "MONTO_INVALIDO",
                        "«post» necesita «amount» positivo (las fichas "
                        f"que pone el asiento); llegó {amount!r}.")
                if _money(amount) > _money(snap_seat["stack"]):
                    # Resincronización de stack: el stack del
                    # cerebro está desfasado y el posteo real lo
                    # supera. El evento prueba que el asiento tiene
                    # al menos eso: se repone lo justo.
                    resync = True
                    session.resync_stack(seat, float(amount))
                    snap_seat = next(
                        s for s in session.snapshot()["seats"]
                        if s["seat"] == seat)
                if _money(amount) > _money(snap_seat["stack"]):
                    raise FeedError(
                        "MONTO_EXCEDE_STACK",
                        f"El asiento {seat} pone {float(amount):.2f} pero "
                        f"su stack es {snap_seat['stack']:.2f}.")
                # Posteo fuera de turno (FORCE_BB): suma al pozo
                # SIN mover el turno (mesa 7, mano #30). El posteo
                # en turno (SB/BB en orden) avanza el turno como
                # siempre.
                result = session.post(
                    seat, float(amount),
                    advance_turn=(session.turn_seat is None
                                  or seat == session.turn_seat))
            elif action == "check":
                limits = session.legal_limits(seat)
                if limits["to_call"] > 0:
                    raise FeedError(
                        "ACCION_NO_COINCIDE",
                        f"El asiento {seat} enfrenta {limits['to_call']:.2f} "
                        "por igualar: no puede pasar (check); la acción "
                        "es call o fold.")
                result = session.call(seat)
            elif action == "call":
                limits = session.legal_limits(seat)
                if limits["to_call"] <= 0:
                    raise FeedError(
                        "ACCION_NO_COINCIDE",
                        "No hay nada que igualar: la acción es check, "
                        "no call.")
                if amount is not None:
                    if not _es_numero(amount):
                        raise FeedError(
                            "MONTO_INVALIDO",
                            f"«amount» de call debe ser número; llegó {amount!r}.")
                    if _money(amount) != _money(limits["call_amount"]):
                        # Resincronización del call, POR DIRECCIÓN
                        # (corrección 2026-12-24, mano 1428). El
                        # contrato (enchufe §5.6): en «call», amount
                        # es lo que el asiento añade para igualar O
                        # todo su resto si es all-in. Según la
                        # dirección de la diferencia, la variable
                        # desfasada es DISTINTA:
                        #
                        # - amount MAYOR que el por-igualar (vivo
                        #   2026-12-03, mesa 7: se perdió una subida):
                        #   el call prueba un nivel mayor que el del
                        #   cerebro; la apuesta vigente real es su
                        #   apuesta de calle más eso. Se sube el
                        #   nivel y se repone el stack si hace falta.
                        #   Esta dirección SOLO puede subir el nivel
                        #   (calle + amount > calle + por-igualar =
                        #   nivel vigente).
                        #
                        # - amount MENOR que el por-igualar (vivo
                        #   2026-12-24, mesa 32, mano 1428): es un
                        #   all-in corto / call parcial — el asiento
                        #   puso todo su resto, que era menos de lo
                        #   que el cerebro le atribuía (su stack
                        #   estaba desfasado AL ALZA). El nivel de
                        #   la calle NO se toca — bajarlo aquí
                        #   destruyó el spot de la 1428: el héroe
                        #   apostó 97, el HJ igualó corto 16, el
                        #   resync viejo pisó el nivel a 16 y la
                        #   resubida legal del CO a 404 (el máximo
                        #   pot-limit exacto) se rechazó
                        #   SUBIDA_ILEGAL con «máximo 242». Lo que
                        #   se corrige es el STACK del asiento: pasa
                        #   a ser exactamente el monto puesto (queda
                        #   all-in) y el call cobra eso. El nivel de
                        #   una calle NUNCA baja dentro de la calle.
                        resync = True
                        if _money(amount) > _money(limits["to_call"]):
                            session.current_bet = _money(
                                snap_seat["street_bet"]
                                + float(amount))
                            # El stack también puede estar desfasado
                            # (el asiento iguala más de lo que el
                            # cerebro le da): se repone lo justo.
                            session.resync_stack(
                                seat, float(amount))
                        elif _money(amount) > 0:
                            session.set_stack(seat, float(amount))
                        limits = session.legal_limits(seat)
                        if _money(amount) != _money(
                                limits["call_amount"]):
                            raise FeedError(
                                "MONTO_NO_COINCIDE",
                                "En «call», amount es lo que el asiento AÑADE "
                                f"y debe ser exactamente {limits['call_amount']:.2f} "
                                f"(lo que falta por igualar, o su resto si es "
                                f"all-in); llegó {float(amount):.2f}.")
                result = session.call(seat)
            else:  # bet / raise: amount = TOTAL de la calle tras la acción
                if not _es_numero(amount) or float(amount) <= 0:
                    raise FeedError(
                        "MONTO_INVALIDO",
                        "«bet»/«raise» necesitan «amount»: el TOTAL de "
                        "la aportación de la calle del asiento tras la "
                        f"acción; llegó {amount!r}.")
                total = _money(amount)
                limits = session.legal_limits(seat)
                stack_total = _money(snap_seat["street_bet"] + snap_seat["stack"])
                if total > stack_total:
                    # Resincronización de stack (vivo 2026-12-03,
                    # mesa 6 mano #104: emmaunav sube a 10.00 con
                    # stack 2.00 en el cerebro — su stack real es
                    # mayor, el del cerebro está desfasado). El
                    # evento prueba que el asiento tiene al menos
                    # lo que su subida exige: se repone lo justo.
                    resync = True
                    session.resync_stack(
                        seat,
                        _money(total - snap_seat["street_bet"]))
                    snap_seat = next(
                        s for s in session.snapshot()["seats"]
                        if s["seat"] == seat)
                    stack_total = _money(
                        snap_seat["street_bet"] + snap_seat["stack"])
                    limits = session.legal_limits(seat)
                if not limits["can_raise"] \
                        and limits["max_matchable_to"] is None \
                        and total > _money(session.current_bet):
                    # Resincronización del rival RECARGADO
                    # (vivo 2026-12-24, mesa 32, mano 1514 — la
                    # otra cara del defecto de la 1428): el
                    # rival quebró, recargó en el juego real y
                    # la sesión nunca se enteró — su stack
                    # quedó en 0 y cada acción suya se aceptó
                    # reponiendo lo justo (all-in ficticio tras
                    # otro). Cuando el único rival vivo figura
                    # all-in con 0, ``legal_limits`` apaga
                    # ``can_raise`` del que sube
                    # (``max_matchable_to`` None: nadie puede
                    # igualar) y su resubida REAL muere
                    # SUBIDA_ILEGAL en ``raise_to`` — ``force``
                    # salta solo el tope pot-limit, no esa
                    # puerta — y la mesa se congela. La subida
                    # misma es la evidencia del desync: el
                    # juego real no ofrece resubir contra un
                    # campo all-in, así que alguien vivo tenía
                    # fichas detrás. Se repone el stack del
                    # rival vivo — el de mayor apuesta de calle,
                    # el agresor vigente — hasta que pueda
                    # igualar el total (total − su apuesta de
                    # calle: lo justo que la subida prueba),
                    # se marca resync y se recalculan los
                    # límites; la subida sigue por la vía
                    # normal. Sin rival vivo que curar, no se
                    # toca nada y el rechazo dice su causa.
                    candidatos = [
                        s for s in session.snapshot()["seats"]
                        if s["seat"] != seat and not s["folded"]
                        and s["stack"] is not None]
                    if candidatos:
                        rival = max(
                            candidatos,
                            key=lambda s: (
                                _money(s["street_bet"]),
                                -s["seat"]))
                        resync = True
                        session.resync_stack(
                            rival["seat"],
                            _money(total
                                   - _money(rival["street_bet"])))
                        feed.note("resync_rival_recargado", {
                            "seat": seat, "action": action,
                            "rival": rival["seat"],
                            "stack_antes": rival["stack"],
                            "total": total})
                        limits = session.legal_limits(seat)
                if total > stack_total:
                    raise FeedError(
                        "MONTO_EXCEDE_STACK",
                        f"Subir a {total:.2f} supera lo que el asiento "
                        f"{seat} puede poner: lleva {snap_seat['street_bet']:.2f} "
                        f"en la calle y su stack es {snap_seat['stack']:.2f} "
                        f"(máximo posible {stack_total:.2f}).")
                if limits["max_raise_to"] is not None \
                        and total > _money(limits["max_raise_to"]):
                    if not resync:
                        # Sin evidencia de desync, la subida es
                        # genuinamente ilegal (supera el máximo
                        # pot-limit del spot): se rechaza.
                        raise FeedError(
                            "SUBIDA_ILEGAL",
                            f"Subir a {total:.2f} supera el máximo pot-limit "
                            f"del spot ({limits['max_raise_to']:.2f}): bote "
                            f"{session.pot_total:.2f}, por igualar "
                            f"{limits['to_call']:.2f}.")
                    # Con desync (turno o stack ya resincronizados),
                    # el bote del cerebro está desfasado y el tope
                    # calculado no vale (vivo 2026-12-03, mesa 6
                    # mano #101: la subida a 44.00 supera el máximo
                    # calculado con el bote desfasado — el bote real
                    # es mayor porque se perdió el preflop). El
                    # juego ya validó la subida; se aplica con force
                    # (salta solo el tope pot-limit).
                if total <= _money(session.current_bet):
                    raise FeedError(
                        "SUBIDA_ILEGAL",
                        f"Subir a {total:.2f} no supera la apuesta "
                        f"vigente ({session.current_bet:.2f}): eso es "
                        "igualar (call), no subir.")
                result = session.raise_to(seat, total, force=resync)
        except TableSessionError as exc:
            raise FeedError("SUBIDA_ILEGAL", str(exc)) from exc
        out = {"action": result["action"], "seat": seat,
               "amount": result.get("amount")}
        if resync:
            # La acción se aplicó tras resincronizar turno/apuesta/
            # stack con el tráfico vivo (el estado del cerebro estaba
            # desfasado). Queda marcado para que la bitácora y el
            # diagnóstico lo vean.
            out["resync"] = True
        # Desviación (mano 20, mesa 14, 2026-12-04): si el héroe
        # jugó distinto al último consejo que vio, se registra
        # (bitácora + feed.deviations) y se expone en el detalle
        # para el panel/overlay. Los posteos son forzados, no
        # decisiones: no se comparan.
        if seat == hero and action != "post":
            desviacion = self._detectar_desviacion(
                table_id, feed, session, seat, out)
            if desviacion is not None:
                out["desviacion"] = desviacion
        return out

    def _ev_seat_left(self, table_id: int, table: dict, feed: _TableFeed,
                      event: dict) -> dict:
        """``seat_left``: un asiento se levanta en media mano
        (StandUpBRC / OtherLeaveRoomBRC del traductor CC).

        Vivo 2026-12-03, mano #554: un jugador se levantó durante
        la mano y el cerebro siguió esperando su turno — el turno
        del héroe no llegó nunca y el consejo murió. El asiento
        sale de la rotación DE INMEDIATO (``session.stand_up``:
        su mano muere; el turno solo avanza si era él quien estaba
        en turno) SIN tocar bote, calle ni apuestas: no es un
        snapshot y no resetea la sesión. No es una acción y por
        eso no exige ser su turno: una acción ``fold`` del que se
        fue se rechazaría FUERA_DE_TURNO si no era su turno, que
        es justo el atorón que se arregla.

        Idempotente a propósito: si la mano ya cerró (el evento
        llega tarde por la unión) o el asiento ya estaba retirado,
        se aplica como no-op en vez de rechazarse — el asiento ya
        está fuera de la mano en ambos casos y no hay nada que
        corregir. El asiento SÍ debe ser un asiento ocupado de la
        mesa; si no, es un dato malo y se rechaza ASIENTO_INVALIDO.
        """
        seat = event.get("seat")
        occupied = [s["seat"] for s in table["seats"] if s["kind"] != "empty"]
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or seat not in occupied:
            raise FeedError(
                "ASIENTO_INVALIDO",
                f"Asiento inválido en «seat_left»: {seat!r} "
                f"(ocupados: {occupied}).")
        session = self._get_session(table)
        if feed.phase != "hand" or not session.hand_active:
            return {"seat_left": seat, "ya_cerrada": True,
                    "turn_seat": session.turn_seat}
        snap_seat = next(s for s in session.snapshot()["seats"]
                         if s["seat"] == seat)
        if snap_seat["folded"]:
            return {"seat_left": seat, "ya_retirado": True,
                    "turn_seat": session.turn_seat}
        try:
            result = session.stand_up(seat)
        except TableSessionError as exc:
            raise FeedError("ASIENTO_FOLDEADO", str(exc)) from exc
        feed.note("asiento_levantado_media_mano", {
            "asiento": seat, "mano": feed.hand_id,
            "turno": result["turn_seat"]})
        return {"seat_left": seat, "turn_seat": result["turn_seat"]}

    def _ev_hand_end(self, table_id: int, table: dict, feed: _TableFeed,
                     event: dict) -> dict:
        self._require_hand(feed, event)
        session = self._get_session(table)
        winners = event.get("winners")
        # Cierre inválido (vivo 2026-12-03, mesa 4): un hand_end con
        # ganadores raros o bote en 0 se rechazaba y la mano quedaba
        # abierta PARA SIEMPRE (cada mano nueva, MANO_ACTIVA). La
        # mano terminó en la realidad: se cierra a la fuerza y se
        # registra la anomalía; no se otorga bote. Los stacks se
        # corrigen con el próximo snapshot/resync desde start_info.
        problema = None
        if not isinstance(winners, list) or not winners \
                or any(isinstance(w, bool) or not isinstance(w, int)
                       for w in winners):
            problema = ("«hand_end» necesita «winners»: lista de "
                        "asientos ganadores (uno o varios; el bote "
                        "se reparte).")
        else:
            occupied = [s["seat"] for s in table["seats"]
                        if s["kind"] != "empty"]
            snap = {s["seat"]: s for s in session.snapshot()["seats"]}
            for w in winners:
                if w not in occupied:
                    # Ganador nuevo corroborado (vivo 2026-12-04, mesa
                    # 13): el ganador se sentó en un asiento vacío y
                    # jugó la mano, pero el roster no lo trae. El
                    # cierre ES la corroboración: se admite y se
                    # otorga el bote normal, no se cierra a la fuerza.
                    # Un ganador fuera de rango sigue siendo inválido.
                    admitidos = self._admitir_asiento_nuevo(
                        table_id, table, feed, w, 0.0)
                    if admitidos is not None:
                        occupied = admitidos
                        snap = {s["seat"]: s
                                for s in session.snapshot()["seats"]}
                if w not in occupied:
                    problema = (f"El ganador {w} no está sentado "
                                "en la mesa.")
                    break
                if snap[w]["folded"]:
                    problema = (f"El asiento {w} está foldeado: no "
                                "puede ganar el bote.")
                    break
            if problema is None and session.pot_total <= 0:
                problema = ("No hay bote que otorgar (el bote es 0): "
                            "revisa los posteos de la mano o "
                            "resincroniza con un snapshot.")
            if problema is None and session.pot_total > 0:
                # Estructura rota (vivo 2026-12-08, mesa 24, mano
                # 1059-6): un ganador que según la sesión canónica
                # no aportó NADA en toda la mano — la firma de un
                # alimentador desincronizado cuyos posteos y
                # acciones nunca llegaron (esa mano quedó grabada
                # «ganada con aportado 0» y nadie se enteró). El
                # cierre es válido (la mano terminó en la
                # realidad; bloquearlo repetiría el atasco de
                # 2026-12-03): se otorga el bote y se deja la
                # alarma en el historial y en la bitácora, que es
                # lo que faltó en vivo.
                for w in winners:
                    if snap[w]["hand_bet"] <= 0:
                        feed.note("mano_estructura_rota", {
                            "hand_id": feed.hand_id,
                            "asiento_ganador": w,
                            "bote": session.pot_total})
                        if self._historial_path is not None:
                            try:
                                ctx = extraer_contexto(event)
                                _roomid, mano = parsear_gameid(
                                    feed.hand_id) \
                                    if isinstance(feed.hand_id, str) \
                                    else (None, None)
                                registrar_incidente(
                                    self._historial_path,
                                    tipo="MANO_ESTRUCTURA_ROTA",
                                    detalle=(
                                        "La mano %s cierra con el "
                                        "asiento %s ganando un bote "
                                        "de %s sin haber aportado "
                                        "nada según la sesión "
                                        "canónica (alimentador "
                                        "desincronizado: sus posteos/"
                                        "acciones no llegaron)"
                                        % (feed.hand_id, w,
                                           session.pot_total)),
                                    usuario=ctx.get("usuario"),
                                    roomid=_roomid
                                    if _roomid is not None
                                    else table_id,
                                    gameid=feed.hand_id
                                    if isinstance(feed.hand_id, str)
                                    else None,
                                    mano=mano)
                            except Exception:
                                pass
        if problema is not None:
            result = self._force_close_hand(
                table_id, table, feed,
                reason=f"hand_end inválido: {problema}",
                hand_id=feed.hand_id, event=event)
            result["winners_rechazados"] = winners
            return result
        # Verificación por patrón (v2.5): la etiqueta contra el
        # patrón observado de la mano que cierra — alarma
        # visible en la foto y en la bitácora, nunca bloqueo.
        alerts = _pattern_alerts(feed.hand_kind or "normal",
                                 session.action_log)
        feed.pattern_check = {
            "hand_id": feed.hand_id,
            "declared": feed.hand_kind or "normal",
            "alerts": alerts,
            "ok": not alerts,
        }
        if alerts:
            feed.note("patron_sospechoso", {
                "hand_id": feed.hand_id,
                "declared": feed.hand_kind or "normal",
                "alerts": alerts})
        try:
            result = session.award_pot(winners)
        except TableSessionError as exc:
            # Igual que arriba: el reparto falló pero la mano
            # terminó — se cierra a la fuerza, no se deja abierta.
            forced = self._force_close_hand(
                table_id, table, feed,
                reason=f"reparto fallido: {exc}",
                hand_id=feed.hand_id, event=event)
            forced["winners_rechazados"] = winners
            return forced
        _v, _hs, num_boards_end = self._table_variant(table)
        feed.phase = "idle"
        feed.hand_id = None
        feed.hand_kind = None
        feed.hand_kind_raw = None
        feed.hero_cards = []
        feed.hero_actions_sin_cartas = []
        feed.reset_boards(num_boards_end)
        feed.known_cards = {}
        return {"hand_end": result["awards"], "total": result["total"]}

    # ------------------------------------------------------------------
    # consejo (cuando es turno del héroe)
    # ------------------------------------------------------------------
    def advice(self, table_id: int, *, sims=None, hero_seat=None) -> dict:
        """Consejo del cerebro para el héroe si es SU turno ahora.

        Devuelve siempre un dict: ``available`` dice si hay consejo y
        ``note`` explica por qué no, cuando no lo hay. Nunca finge:
        sin cartas del héroe o fuera de su turno, no hay consejo.

        ``hero_seat`` (unión multialimentador): el asiento para el
        que se pide el consejo cuando la mesa la alimentan varias
        pantallas — cada pantalla recibe el consejo de SU héroe.
        Sin ese parámetro, el consejo es el del «yo» de la mesa,
        exactamente como siempre.
        """
        table = self._get_table(int(table_id))
        if table is None:
            self._registrar_puerta_consejo(
                table_id, None, hero_seat, "MESA_NO_EXISTE",
                "La mesa no existe.")
            return {"available": False, "note": "La mesa no existe."}
        feed = self._feed(int(table_id))
        # Barrido de vencidos en cada lectura de consejo (redisparo
        # del consejo, 2026-12-03): si un dato público se quedó
        # pendiente porque una pantalla se quedó muda, aquí se
        # resuelve y el turno canónico se mueve ANTES de juzgar
        # de quién es el turno. Sin este barrido, preguntar por
        # el consejo con el turno congelado devolvería siempre
        # «no es el turno del héroe». `_advice_for_stream` pasa
        # por aquí, así que la lectura por pantalla también barre.
        # Durante el refresco de consejos de la unión el barrido
        # ya ocurrió (es quien disparó esta evaluación): no se
        # reentra.
        if not self._en_refresco_consejos:
            self.resolver_slots_vencidos(table_id)
        try:
            hero = self._hero_seat(table)
        except FeedError as exc:
            self._registrar_puerta_consejo(
                table_id, feed, hero_seat,
                "HEROE_PRIMARIO_NO_RESUELTO", exc.message,
                error_code=exc.code)
            return {"available": False, "note": exc.message}
        target = hero if hero_seat is None else int(hero_seat)
        if target == hero:
            target_cards = list(feed.hero_cards)
            if not target_cards:
                # Cartas del primario SOLO en las conocidas
                # (vivo 2026-12-08, mesa 24): la fusión de la
                # unión o una migración de asiento dejó las
                # cartas del héroe en known_cards sin poblar
                # hero_cards, y la puerta SIN_CARTAS dejaba el
                # turno mudo en silencio. Si la mesa conoce las
                # cartas de SU héroe por cualquier vía, son las
                # suyas: se usan para el consejo y queda
                # registrado (la puerta lo anota una vez por
                # mano, como todas las puertas).
                conocidas = list(feed.known_cards.get(hero, []))
                if conocidas:
                    target_cards = conocidas
                    self._registrar_puerta_consejo(
                        table_id, feed, target,
                        "CARTAS_DEL_HEROE_DESDE_CONOCIDAS",
                        "hero_cards vacío: el consejo usa las "
                        "cartas conocidas del héroe (fusión de "
                        "la unión).")
        else:
            target_cards = list(feed.known_cards.get(target, []))
        session = self._get_session(table)
        snap = session.snapshot()
        if not snap["hand_active"]:
            self._registrar_puerta_consejo(
                table_id, feed, target, "SIN_MANO_ACTIVA",
                "No hay mano activa en la sesión.",
                phase=feed.phase)
            return {"available": False,
                    "note": "No hay mano activa en la sesión."}
        if snap["turn_seat"] != target:
            self._registrar_puerta_consejo(
                table_id, feed, target, "NO_ES_SU_TURNO",
                f"Es el turno del asiento {snap['turn_seat']}, "
                "no el del héroe.",
                turn_seat=snap["turn_seat"],
                street=snap.get("street"))
            return {"available": False,
                    "note": f"Es el turno del asiento {snap['turn_seat']}, "
                            "no el del héroe."}
        if feed.phase != "hand" or not target_cards:
            self._registrar_puerta_consejo(
                table_id, feed, target, "SIN_CARTAS_DEL_HEROE",
                "El programa no conoce las cartas del héroe "
                "en esta mano (falta «hero_cards»).",
                phase=feed.phase,
                es_primario=(target == hero),
                cartas_conocidas=sorted(feed.known_cards),
                cartas_fusionadas=sorted(feed.union.merged_cards),
                cartas_primario=len(feed.hero_cards))
            return {"available": False,
                    "note": "El programa no conoce las cartas del héroe "
                            "en esta mano (falta «hero_cards»)."}
        from plo6_engine.brain import DecisionState, decide

        hero_row = next(s for s in snap["seats"] if s["seat"] == target)
        # Héroe retirado (2026-12-03, mesa 7): una vez que el héroe
        # foldea, NO vuelve a haber consejo en esa mano — está fuera
        # y cualquier consejo posterior (p. ej. un CALL en el flop
        # tras foldear preflop) es para una mano que ya no juega.
        # El turno solo no basta como freno: si el fold no quedó
        # registrado o el turno se desincronizó, el turno puede
        # volver al héroe y el consejo saldría igual sin esta guarda.
        if hero_row.get("folded"):
            self._registrar_puerta_consejo(
                table_id, feed, target, "HEROE_YA_FOLDEO",
                "El héroe ya se retiró en esta mano.",
                street=snap.get("street"))
            return {"available": False,
                    "note": "El héroe ya se retiró en esta mano."}
        # Puerta de la unión (cartas tardías, Fases 1/2 del
        # diagnóstico CC): si hay un slot pendiente con una
        # acción YA RECIBIDA de este asiento, el estado canónico
        # aún no la refleja — el consejo saldría sobre un estado
        # incompleto (el patrón del consejo rancio: calculado
        # para un turno que la acción pendiente ya movió). No se
        # aconseja hasta que el slot se aplique.
        if feed.union.active and \
                self._union_accion_pendiente(feed, target) is not None:
            self._registrar_puerta_consejo(
                table_id, feed, target, "ACCION_PROPIA_PENDIENTE_UNION",
                "Hay una acción de este asiento ya recibida y "
                "pendiente de aplicar en la unión: el estado aún "
                "no la refleja y el consejo saldría rancio.",
                street=snap.get("street"))
            return {"available": False,
                    "note": "Hay una acción de este asiento ya "
                            "recibida y pendiente de aplicar en "
                            "la unión: el estado aún no la refleja "
                            "y el consejo saldría rancio."}
        limits = hero_row["limits"] or session.legal_limits(target)
        occupied = [s["seat"] for s in snap["seats"] if s["kind"] != "empty"]
        # Rivales en la mano: solo asientos con fichas. Un asiento
        # con 0 fichas (sentado sin confirmar, sin cartas — Hugo,
        # vivo 2026-12-03 ~01:28 CST) está en el snapshot pero NO
        # juega la mano: no cuenta como rival ni recibe turno.
        num_opponents = sum(
            1 for s in snap["seats"]
            if s["kind"] != "empty" and s["seat"] != target
            and not s["folded"] and (s.get("stack") or 0) > 0)
        ctx = session.decision_context(target)
        # Boards al cerebro (§12, punto 4): en doble board viajan
        # AMBOS boards por separado — (board1, board2) — y el
        # cerebro decide con double_board=True, exponiendo equity
        # por board y scoop; en sencillo, la lista plana de siempre.
        _variant, _hand_size, num_boards = self._table_variant(table)
        if num_boards == 2:
            boards_state = (
                list(feed.boards[0]),
                list(feed.boards[1]) if len(feed.boards) > 1 else [],
            )
        else:
            boards_state = list(feed.board)
        # Manos de los compañeros conocidos (si el snapshot las
        # declaró): viajan en el estado (las leen la protección
        # DB §10/§15, el techo y las puertas de equipo) Y entran
        # como manos CONOCIDAS en la simulación de equity del
        # consejo — la misma inyección de la mesa de banco
        # (table.py, pareja) y del espectador: sus cartas quedan
        # MUERTAS para las manos rivales y las completaciones de
        # board, y cada compañero que sigue vivo descuenta un
        # rival desconocido. Sin esta envoltura el consejo
        # simulaba con las cartas del compañero vivas en el mazo
        # (auditoría de equity en equipo 2026-11-09, anomalía
        # A-048).
        # Plomería D1 (2026-11-10, cierra A-049): se recogen
        # TODOS los compañeros con cartas conocidas, en orden de
        # asiento — antes el bucle se detenía en el primero y el
        # segundo compañero quedaba VIVO en el mazo del consejo.
        partner_hands_list: list[list] = []
        partner_actives_list: list[bool] = []
        # Interruptor de vista de compañeros (prueba de Hugo,
        # 2026-12-03): APAGADO, no hay compañeros para el consejo
        # — las listas quedan vacías, la capa de equipo se apaga
        # y las cartas de los compañeros dejan de estar muertas
        # en el mazo: el cerebro las trata como rivales
        # desconocidos (el consejo es el mismo que si el
        # compañero fuera un rival). Sin esta puerta, el consejo
        # simulaba con las cartas del compañero vivas en el mazo
        # (auditoría de equity en equipo 2026-11-09, anomalía
        # A-048) — con la vista prendida eso sigue igual.
        if self.vista_companeros():
            for s in sorted(snap["seats"], key=lambda r: r["seat"]):
                # Para el «yo» de siempre: los compañeros de siempre.
                # Para otro asiento de la unión: TODOS los demás
                # asientos del equipo con cartas conocidas (el «yo»
                # incluido) son sus compañeros a efectos del consejo.
                if target == hero:
                    is_partner = s["kind"] == "compañero"
                else:
                    is_partner = s["kind"] in ("yo", "compañero") \
                        and s["seat"] != target
                if is_partner and s["seat"] in feed.known_cards:
                    partner_hands_list.append(
                        list(feed.known_cards[s["seat"]])
                    )
                    partner_actives_list.append(not s["folded"])
        partner_hand = partner_hands_list[0] if partner_hands_list else None
        n_active_partners = sum(1 for a in partner_actives_list if a)
        # Caché del consejo por firma de estado (falla 4a del
        # diagnóstico CC, integración 2026-12-05): las puertas
        # baratas de arriba ya corrieron sobre el estado VIVO
        # (turno, fold, acción pendiente de la unión); si la
        # firma del estado canónico coincide con la del último
        # consejo calculado para este asiento, el Monte Carlo
        # daría el mismo resultado (misma semilla) y se sirve el
        # guardado SIN recalcular. Un cambio de marcha/modelo
        # cambia la firma (gear_id) y fuerza el recálculo.
        _gear_id_firma = None
        if self._gear_store is not None:
            _gear_id_firma, _pol_firma = \
                self._gear_store.policy_for_seat(
                    int(table_id), target, table["seats"])
        if num_boards == 2:
            _boards_firma = (
                tuple(boards_state[0]), tuple(boards_state[1]))
        else:
            _boards_firma = tuple(boards_state)
        _firma_consejo = _firma_estado_consejo(
            feed=feed, snap=snap, target=target,
            target_cards=target_cards, boards_firma=_boards_firma,
            hero_row=hero_row, limits=limits,
            num_opponents=num_opponents, ctx=ctx,
            partner_hands_list=partner_hands_list,
            partner_actives_list=partner_actives_list,
            gear_id=_gear_id_firma, variant=_variant,
            num_boards=num_boards,
            n_sims=sims if sims else self._advice_sims,
            vista_companeros=self.vista_companeros())
        # Clave del SPOT (2026-12-08, mano 921 de mesa 24): lo
        # que el héroe ENFRENTA — mano, calle, por_igualar, su
        # apuesta de calle, la apuesta vigente, sus cartas y
        # los boards. Durante un turno real NADA de eso puede
        # cambiar (nadie más actúa mientras él decide), así
        # que cualquier cambio de la firma completa dentro del
        # mismo spot es PARPADEO de la reconstrucción del
        # estado: la unión re-fusiona las fotos de las
        # pantallas y el bote salta (5.0M -> 7.5M) y el log
        # gana copias de acciones ya conocidas (7 -> 10) sin
        # que el spot se mueva. Con la firma completa de clave,
        # cada parpadeo recalculaba el Monte Carlo con otra
        # semilla (nº de mano x 100000 + largo del log) y el
        # consejo del MISMO turno salió CALL, RAISE, CALL,
        # CALL. Desde hoy la caché se sirve por el spot: el
        # primer consejo calculado para el spot ES el consejo
        # del turno. La firma completa se sigue guardando en
        # la entrada, como registro del estado con el que se
        # calculó.
        _clave_spot = (
            feed.hand_id,
            snap.get("hand_number"),
            snap.get("street"),
            target,
            (limits or {}).get("to_call"),
            hero_row.get("street_bet"),
            snap.get("current_bet"),
            tuple(target_cards or ()),
            _boards_firma,
            # Las manos de los compañeros conocidos: son un
            # insumo de la decisión (cartas muertas del mazo y
            # capa de equipo) y SÍ pueden completarse a mitad
            # de turno sin parpadeo — la pantalla del compañero
            # aterriza tarde (la familia de las cartas tardías)
            # y el consejo debe recalcularse con ellas, como
            # hacía la firma completa. Lo que parpadea es el
            # bote y el log, no las cartas.
            tuple(tuple(h) for h in partner_hands_list),
            tuple(partner_actives_list),
            _gear_id_firma,
            _variant,
            num_boards,
            sims if sims else self._advice_sims,
            # Lo que NO es estado de la mesa pero SÍ cambia la
            # decisión sin tocar el spot: el interruptor de
            # vista de compañeros (las cartas del compañero
            # son muertas o rivales según él), el tipo de mano
            # y el contexto de torneo/declarado que la capa
            # ICM consume. Cambiar cualquiera a mitad de turno
            # ES otro consejo, no parpadeo (lo cazó la batería
            # del interruptor de compañeros).
            self.vista_companeros(),
            feed.hand_kind,
            _congelar(feed.tournament),
            _congelar(feed.declared),
        )
        _cache_hit = feed.advice_cache.get(target)
        if _cache_hit is not None and len(_cache_hit) >= 3 \
                and _cache_hit[2] == _clave_spot:
            return copy.deepcopy(_cache_hit[1])
        # Mano bomba (Hugo 2026-12-03, mesa 11 PLO6_DB): en mesa
        # bomba la mano arranca en el flop — no hay decisión
        # preflop. El ante es forzado (lo postean todos) y el
        # cerebro no debe aconsejar ni CALL ni FOLD (ni RAISE)
        # en preflop; el consejo vuelve en el flop, donde sí hay
        # decisión. Sin esta guarda, el ante se ve como una
        # apuesta a igualar (to_call = ante) y el cerebro manda
        # FOLD con mano débil (vivo 2026-12-03, mesa 11 mano #37
        # y #42). La etiqueta «bomba» la resuelve el receptor
        # desde la etiqueta de la mano o desde la regla permanente
        # de la mesa (special_hands bomba every=todas).
        if feed.hand_kind == "bomba" \
                and snap.get("street") == "preflop":
            self._registrar_puerta_consejo(
                table_id, feed, target, "BOMBA_PREFLOP_SIN_DECISION",
                "Mano bomba: no hay decisión preflop "
                "(la mano arranca en el flop).")
            return {"available": False,
                    "note": "Mano bomba: no hay decisión preflop "
                            "(la mano arranca en el flop)."}
        # Modo pozo o fold (v2.5): la mano etiquetada tiene UNA
        # sola decisión — pagar el pozo o foldear en el flop — y
        # el cerebro normal podría decir RAISE o CHECK, que esa
        # mesa no permite. Va por su propio camino, con la
        # cuenta del formato explicada en el propio consejo.
        if feed.hand_kind == "pozo_fold":
            _res_pozo = self._pozo_advice(
                table_id=table_id,
                feed=feed, snap=snap, hero=target, hero_row=hero_row,
                limits=limits, boards_state=boards_state,
                num_boards=num_boards,
                partner_hands_list=partner_hands_list,
                partner_actives_list=partner_actives_list,
                sims=sims,
                hero_cards=(None if target == hero else target_cards))
            self._guardar_cache_consejo(
                feed, target, _firma_consejo, _res_pozo,
                _clave_spot)
            return _res_pozo
        # Hold'em (v2.9): la mesa HOLDEM la aconseja SU cerebro
        # (holdem_brain), con su estado propio — 2 cartas, un
        # board, no-limit — y las cartas de los compañeros como
        # cartas muertas del mazo. El modo pozo ya salió arriba:
        # _pozo_advice calcula su equity con el simulador de la
        # variante de la mesa.
        if _variant == "HOLDEM":
            _res_holdem = self._holdem_advice(
                feed=feed, snap=snap, table=table, target=target,
                hero_row=hero_row, limits=limits,
                bet_limit=session.bet_limit,
                partner_hands_list=partner_hands_list,
                sims=sims, target_cards=target_cards, ctx=ctx)
            self._guardar_cache_consejo(
                feed, target, _firma_consejo, _res_holdem,
                _clave_spot)
            return _res_holdem
        # Estado en cero (vivo 2026-12-08 19:39:57 UTC, mesa
        # 24): una foto reconstruida sin posteos dejó la sesión
        # con el bote en 0 y nada que igualar en pleno turno del
        # héroe, y el estado degenerado llegaba hasta decide(),
        # que lanzaba InvalidCardError («Bote y cantidad por
        # igualar no pueden ser ambos 0»): el turno moría EN LA
        # EXCEPCIÓN, sin consejo y sin respaldo. Un turno real
        # nunca tiene el bote en 0 — las ciegas o los antes ya
        # lo forman antes de que nadie decida —, así que bote 0
        # con por_igualar 0 es una foto a medio reconstruir: se
        # niega el consejo AQUÍ, con su puerta registrada, y la
        # capa de envío pone el respaldo legal si la foto viva
        # confirma el turno (feed_server, empuje de consejos).
        # La puerta va en el camino de Omaha (aquí, tras los
        # desvíos de pozo y Hold'em): Hold'em tiene su propio
        # tratamiento del bote en cero (el «posteo forzado» de
        # la ciega) y no se le cambia la nota.
        if float(snap["pot_total"]) <= 0 \
                and float(limits["to_call"]) <= 0:
            self._registrar_puerta_consejo(
                table_id, feed, target, "ESTADO_SIN_BOTE",
                "Estado degenerado: bote y cantidad por "
                "igualar son ambos 0 en pleno turno (foto a "
                "medio reconstruir); no se aconseja.",
                street=snap.get("street"))
            return {"available": False,
                    "note": "Estado degenerado: bote 0 y nada "
                            "que igualar (foto a medio "
                            "reconstruir)."}
        state = DecisionState(
            hand=list(target_cards),
            boards=boards_state,
            num_opponents=max(1, num_opponents),
            pot=snap["pot_total"],
            to_call=limits["to_call"],
            hero_stack=hero_row["stack"],
            hero_committed=hero_row["street_bet"],
            last_raise_size=snap["last_raise_size"],
            big_blind=snap["big_blind"],
            position=position_name(occupied, snap["button"], target),
            raises_faced_street=ctx["raises_faced_street"],
            raises_faced_hand=ctx["raises_faced_hand"],
            hero_last_action=ctx["hero_last_action"],
            raises_since_hero_action=ctx["raises_since_hero_action"],
            hero_checked_and_raised=bool(
                ctx.get("hero_checked_and_raised", False)
            ),
            still_to_act=ctx["still_to_act"],
            total_invested_pct=ctx["total_invested_pct"],
            partner_hand=partner_hand,
            partner_hands=tuple(
                tuple(h) for h in partner_hands_list
            ),
            partner_actives=tuple(partner_actives_list),
        )
        # Sin decisión real: la BB aún no ha posteado (preflop,
        # solo la SB). El posteo de la ciega es forzado, no una
        # decisión: aconsejar ahí es aconsejar foldear la ciega
        # antes de postearla (vivo 2026-12-03, torneo foto1: tras
        # el posteo de la SB, el cerebro aconsejó FOLD a la BB con
        # to_call=100000 — la BB aún no posteada — y luego CHECK
        # con to_call=0; el FOLD es espurio y en semi/automático
        # la APK lo ejecutaría). La señal es inequívoca: preflop,
        # héroe en BB, sin nada aportado en la calle y la apuesta
        # vigente es justo la SB (la mitad de la BB). En bomba no
        # hay posteo de ciegas (la apuesta vigente es 0), así que
        # no se suprime nada ahí; postflop el street_bet se
        # resetea cada calle y la BB sí decide de verdad.
        if (snap.get("street") == "preflop"
                and state.position == "BB"
                and not state.hero_committed
                and snap.get("big_blind")
                and snap.get("current_bet")
                == snap["big_blind"] / 2):
            self._registrar_puerta_consejo(
                table_id, feed, target, "BB_AUN_SIN_POSTEAR",
                "La BB aún no ha posteado (solo la SB); "
                "el posteo es forzado, sin decisión.")
            return {"available": False,
                    "note": "La BB aún no ha posteado (solo la SB); "
                            "el posteo es forzado, sin decisión."}
        n_sims = sims if sims else self._advice_sims
        seed = snap["hand_number"] * 100000 + len(snap["action_log"])
        # La MARCHA del asiento del héroe (selector por asiento,
        # docs/selector_marchas.md): su foto manda en el consejo.
        # Sin almacén, o con la marcha en Base (C1) — cuya policy
        # resuelta es None — la llamada a decide es EXACTAMENTE la
        # histórica (sin policy): identidad bit a bit.
        gear_id = None
        gear_policy = None
        if self._gear_store is not None:
            gear_id, gear_policy = self._gear_store.policy_for_seat(
                int(table_id), target, table["seats"])
        decide_kwargs = (
            {"policy": gear_policy} if gear_policy is not None else {})
        # Capa ICM / burbuja (v2.10): si la mesa es de torneo,
        # el consejo pasa por decide_for_descriptor — la capa
        # de torneo del programa local — con los stacks
        # TOTALES de la mesa (detrás + lo aportado en la
        # mano, que es lo que la cuenta ICM conserva). El
        # contexto sale del bloque «tournament» del snapshot;
        # sin bloque rige el contexto por defecto del modelo
        # (ganador-se-lleva-todo: feed_icm.bloque_por_defecto).
        # En mesa cash no hay descriptor y el consejo es el
        # de siempre, bit a bit.
        import feed_icm
        from plo6_engine.tournament_brain import decide_for_descriptor

        hero_total = float(hero_row["stack"]) \
            + float(hero_row["hand_bet"])
        opp_totales = tuple(
            float(s["stack"]) + float(s["hand_bet"])
            for s in snap["seats"]
            if s["kind"] != "empty" and s["seat"] != target)
        torneo_desc = feed_icm.descriptor_torneo(
            _variant, feed.declared.get("format"), feed.tournament,
            big_blind=float(snap["big_blind"]),
            small_blind=feed.declared.get("sb"),
            jugadores_mesa=len(occupied))

        def _decide(st):
            if torneo_desc is not None:
                tdec = decide_for_descriptor(
                    torneo_desc, st,
                    hero_stack_chips=hero_total,
                    opponent_stacks_chips=opp_totales,
                    num_simulations=n_sims, seed=seed,
                    **decide_kwargs)
                if tdec is not None:
                    return tdec
            return decide(st, num_simulations=n_sims, seed=seed,
                          **decide_kwargs)

        if partner_hands_list:
            import threading

            import plo6_engine.brain as brain_module

            original = brain_module.simulate_equity
            owner = threading.get_ident()

            def _wrapped(hands, **kwargs):  # noqa: ANN001, ANN202
                if threading.get_ident() != owner:
                    return original(hands, **kwargs)
                if n_active_partners:
                    kwargs["unknown_opponents"] = max(
                        0,
                        kwargs.get("unknown_opponents", 0)
                        - n_active_partners,
                    )
                if brain_module.get_profile(
                    "EQUILIBRADO"
                ).folded_partner_dead_only:
                    # D3: el compañero foldeado está FUERA —
                    # sus cartas solo son muertas del mazo del
                    # consejo; contienden los que siguen vivos.
                    live = [
                        list(h)
                        for h, a in zip(
                            partner_hands_list, partner_actives_list
                        )
                        if a
                    ]
                    dead = tuple(
                        c
                        for h, a in zip(
                            partner_hands_list, partner_actives_list
                        )
                        if not a
                        for c in h
                    )
                    if dead:
                        kwargs["dead_cards"] = dead
                    return original([hands[0]] + live, **kwargs)
                return original(
                    [hands[0]]
                    + [list(h) for h in partner_hands_list],
                    **kwargs,
                )

            brain_module.simulate_equity = _wrapped
            try:
                decision = _decide(state)
            finally:
                brain_module.simulate_equity = original
        else:
            decision = _decide(state)
        # Recorte de subida (Hugo 2026-12-03): el cerebro nunca
        # manda una subida por encima del máximo legal (tope
        # efectivo: lo que algún rival vivo puede igualar, y el
        # máximo pot-limit). Se recorta aquí, en el consejo, antes
        # de que viaje como SCAction a la APK.
        action, amount, cap_note = clip_raise_to_legal(
            decision.action.value, decision.amount,
            limits=limits,
            street_bet=float(hero_row["street_bet"]))
        # Guarda dura (Hugo 2026-12-03, mesa 6): si no hay nada que
        # igualar (to_call <= 0), el consejo NUNCA es FOLD — pasar
        # es gratis y siempre al menos tan bueno como foldear. Si
        # el motor dice FOLD con to_call == 0 (mano débil o estado
        # desincronizado), se convierte a CHECK. El motor ya tiene
        # la rama to_call == 0 (check o apuesta por valor); esta
        # guarda es el último freno, no el camino normal.
        if action == "FOLD" and float(limits["to_call"]) <= 0:
            action = "CHECK"
            amount = 0.0
            cap_note = (
                "FOLD con to_call==0 convertido a CHECK "
                "(pasar es gratis)")
        # Validación de emisión (hallazgo A del diagnóstico CC,
        # 2026-12-04: el primer consejo de la mano salió CALL
        # 14.0 cuando igualar costaba 49 — tasado sobre un
        # estado anterior): el consejo se contrasta contra el
        # estado canónico VIGENTE al salir, no solo contra el
        # snapshot con el que se decidió. Si el turno ya no es
        # del héroe o la calle cambió, el consejo es rancio y
        # se descarta (quien pregunta, vuelve a preguntar); si
        # es un CALL, el monto es el call_amount vigente; si es
        # FOLD y ya no hay nada que igualar, es CHECK.
        fresh = session.snapshot()
        if not fresh["hand_active"] \
                or fresh["turn_seat"] != target \
                or fresh["street"] != snap["street"]:
            self._registrar_puerta_consejo(
                table_id, feed, target,
                "ESTADO_CAMBIO_TRAS_EL_CALCULO",
                "El estado cambió tras el cálculo: "
                "el consejo sería rancio y se descarta.",
                street=snap.get("street"))
            return {"available": False,
                    "note": "El estado cambió tras el cálculo: "
                            "el consejo sería rancio y se "
                            "descarta."}
        fresh_limits = session.legal_limits(target)
        if action == "CALL":
            vigente = float(fresh_limits["call_amount"])
            if _money(amount) != _money(vigente):
                cap_note = (
                    f"monto del CALL corregido al vigente: "
                    f"{float(amount):.2f} -> {vigente:.2f} "
                    f"(el cálculo traía el de un estado anterior)")
                amount = vigente
        elif action == "FOLD" \
                and float(fresh_limits["to_call"]) <= 0:
            action = "CHECK"
            amount = 0.0
            cap_note = (
                "FOLD con to_call==0 convertido a CHECK "
                "(pasar es gratis)")
        if action in ("RAISE", "BET"):
            # Re-recorte contra el estado VIGENTE (ronda 6,
            # 2026-12-05): el primer recorte juzgó contra los
            # límites del snapshot de decisión; si entre el
            # cálculo y la emisión el mínimo legal se movió, la
            # subida se re-recorta contra los límites frescos —
            # ningún consejo sale bajo el mínimo vigente ni sobre
            # el tope vigente.
            fresh_row = next(
                (s for s in fresh["seats"]
                 if s.get("seat") == target), {})
            action, amount, nota_fresca = clip_raise_to_legal(
                action, amount, limits=fresh_limits,
                street_bet=float(fresh_row.get("street_bet") or 0))
            if nota_fresca is not None:
                cap_note = nota_fresca
        ex = decision.explanation
        if cap_note is not None:
            ex = dict(ex)
            ex["raise_capado"] = cap_note
        result = {
            "available": True,
            "seat": target,
            "street": ex["street"],
            "variant": ex["variant"],
            "equity": ex["equity"],
            "equity_ci": ex["equity_ci"],
            "adjusted_equity": ex["adjusted_equity"],
            "num_simulations": ex["num_simulations"],
            # Doble board (§12): equity POR BOARD y scoop arriba
            # del todo — en doble board la combinada sola engaña.
            "double_board": num_boards == 2,
            "boards": [list(b) for b in feed.boards],
            "equity_board1": ex.get("equity_board1"),
            "equity_board2": ex.get("equity_board2"),
            "scoop_rate": ex.get("scoop_rate"),
            "decision": self._decision_display(feed, {
                "action": action,
                "amount": amount,
                "explanation": ex,
            }),
        }
        # Pozo en unidad de pantalla (2026-12-03, Hugo: el pozo
        # 2.1 en pantalla debe reportarse 2.1, no 60): el pozo
        # interno sigue en fichas del tráfico; hacia afuera va
        # convertido con el factor de la mesa, si se conoce.
        display_pot = self._display_pot(feed, snap)
        if display_pot is not None:
            result["display_pot"] = display_pot
        if ex.get("tournament") is not None:
            result["tournament"] = {
                **ex["tournament"],
                "contexto": "declarado" if feed.tournament
                else "por_defecto",
            }
        elif torneo_desc is not None:
            result["tournament_note"] = (
                "Mesa de torneo, pero la capa ICM no cubre "
                "esta variante (doble board): consejo del "
                "cerebro cash.")
        if self._gear_store is not None:
            from gear_core import gear_label
            result["gear"] = gear_id
            result["gear_label"] = gear_label(gear_id)
        self._guardar_cache_consejo(
            feed, target, _firma_consejo, result, _clave_spot)
        return result

    def _holdem_advice(self, *, feed, snap, table, target,
                       hero_row, limits, bet_limit,
                       partner_hands_list, sims,
                       target_cards, ctx=None) -> dict:
        """Consejo de Hold'em (v2.9): el cerebro de Hold'em.

        Estado propio de ese cerebro: 2 cartas, un board, el
        límite de apuesta de la sesión (no-limit en Hold'em) y
        las cartas de los compañeros como CARTAS MUERTAS — ese
        cerebro no tiene capa de equipo, pero las cartas de un
        socio no pueden estar en un rival ni en el board. Los
        rivales del estado son SOLO los asientos «rival» vivos
        (los compañeros no son oponentes). La marcha del
        asiento se traduce a su perfil con
        HOLDEM_PROFILE_BY_GEAR (declarado sin medir).

        Ruta Shanky (2026-12-08): si el asiento tiene un modelo
        SHANKY_* del panel fijado para esta mano (ver
        ``holdem_model_core``), el consejo lo da el intérprete
        PPL con ese perfil (``_holdem_advice_shanky``) y la
        puerta ICM no se apila sobre él; la ruta de marchas de
        arriba queda intacta para los demás asientos.
        """
        # Sin bote ni cantidad por igualar no hay decisión que
        # tomar: es el posteo forzado de la ciega (el héroe es la
        # ciega chica y aún no se ha posteado nada). El motor
        # Hold'em lo rechaza (pot + to_call <= 0) y el consejo
        # no se finge: se devuelve no disponible y el posteo lo
        # hace el juego, no el cerebro.
        if float(snap["pot_total"]) <= 0 \
                and float(limits["to_call"]) <= 0:
            self._registrar_puerta_consejo(
                table["id"], feed, target,
                "HOLDEM_SIN_BOTE_NI_POR_IGUALAR",
                "Aún no hay bote ni cantidad por igualar: "
                "la ciega es un posteo forzado, no una "
                "decisión.")
            return {"available": False,
                    "note": "Aún no hay bote ni cantidad por igualar: "
                            "la ciega es un posteo forzado, no una "
                            "decisión."}
        from plo6_engine.holdem_brain import (
            HoldemDecisionState,
            decide_holdem,
        )

        occupied = [s["seat"] for s in snap["seats"]
                    if s["kind"] != "empty"]
        # Rivales en la mano: solo asientos con fichas (igual que
        # en PLO: el sentado sin confirmar, con 0 fichas, no cuenta).
        # Con la vista de compañeros APAGADA (prueba de Hugo), los
        # compañeros cuentan como rivales desconocidos (igual que
        # en Omaha, donde ya cuentan): sus cartas dejan de estar
        # muertas y el cerebro no sabe que son compañeros.
        num_opponents = sum(
            1 for s in snap["seats"]
            if (s["kind"] == "rival"
                or (not self.vista_companeros()
                    and s["kind"] == "compañero"))
            and not s["folded"]
            and (s.get("stack") or 0) > 0)
        dead_cards = tuple(
            c for h in partner_hands_list for c in h)
        gear_id = None
        profile = "EQUILIBRADO"
        if self._gear_store is not None:
            gear_id, _policy = self._gear_store.policy_for_seat(
                int(table["id"]), target, table["seats"])
            profile = HOLDEM_PROFILE_BY_GEAR.get(
                str(gear_id), "EQUILIBRADO")
        state = HoldemDecisionState(
            hand=list(target_cards),
            board=list(feed.board),
            num_opponents=max(1, num_opponents),
            pot=snap["pot_total"],
            to_call=limits["to_call"],
            hero_stack=hero_row["stack"],
            hero_committed=hero_row["street_bet"],
            last_raise_size=snap["last_raise_size"],
            big_blind=snap["big_blind"],
            position=position_name(occupied, snap["button"], target),
            bet_limit=bet_limit,
            dead_cards=dead_cards,
            # Memoria de subidas (2026-12-08, Cuadrilla C): la
            # misma fuente que Omaha (``decision_context`` de la
            # sesión, ya calculada por ``advice`` antes del
            # despacho); sin ctx (llamadas directas) el estado va
            # con la memoria en sus defaults y el freno de
            # Hold'em no puede disparar.
            raises_faced_street=(ctx or {}).get("raises_faced_street", 0),
            raises_faced_hand=(ctx or {}).get("raises_faced_hand", 0),
            hero_last_action=(ctx or {}).get("hero_last_action"),
            raises_since_hero_action=(ctx or {}).get(
                "raises_since_hero_action", 0),
        )
        n_sims = sims if sims else self._advice_sims
        seed = snap["hand_number"] * 100000 + len(snap["action_log"])
        # Ruta Shanky (2026-12-08, docs/enchufe_perfiles_shanky.md):
        # si el asiento tiene un modelo SHANKY_* fijado para esta
        # mano, decide NUESTRO intérprete PPL con ese perfil sobre
        # el mismo estado vivo; si no, el cerebro de Hold'em de
        # siempre, bit a bit. El modelo se fija por mano en el
        # almacén (un cambio a mitad de mano no se cuela).
        shanky_model = None
        # La identidad de la mano para la fijación: el hand_id
        # del tráfico + el número de la sesión (el número solo
        # NO basta: la sesión lo mantiene entre manos cuando el
        # snapshot resincroniza, y la fijación se colaría a la
        # mano siguiente).
        hand_key = (feed.hand_id, snap["hand_number"])
        if self._holdem_model_store is not None:
            shanky_model = self._holdem_model_store.model_for_hand(
                int(table["id"]), target, hand_key)
        if shanky_model is not None:
            action, amount, ex = self._holdem_advice_shanky(
                model=shanky_model, feed=feed, snap=snap,
                table=table, target=target, state=state,
                limits=limits, n_sims=n_sims, seed=seed,
                hand_key=hand_key)
            profile = shanky_model
        else:
            decision = decide_holdem(state, num_simulations=n_sims,
                                     seed=seed, profile=profile)
            ex = decision.explanation
            action = decision.action.value
            amount = decision.amount
        # Capa ICM / burbuja (v2.10) en Hold'em: con el bloque
        # de torneo declarado, la decisión cash pasa por la
        # puerta y los pisos de la capa de torneo, replicados
        # en semántica no-limit por feed_icm (la cuenta ICM y
        # las constantes son las de tournament_brain). Sin
        # bloque, la decisión es la cash de siempre, bit a bit.
        import feed_icm

        torneo_info = None
        tctx = feed_icm.contexto(
            "HOLDEM", feed.declared.get("format"), feed.tournament,
            big_blind=float(snap["big_blind"]),
            small_blind=feed.declared.get("sb"),
            hero_total=float(hero_row["stack"])
            + float(hero_row["hand_bet"]),
            opp_totales=tuple(
                float(s["stack"]) + float(s["hand_bet"])
                for s in snap["seats"]
                if s["kind"] != "empty" and s["seat"] != target),
            jugadores_mesa=len(occupied))
        if tctx is not None and shanky_model is not None:
            # DECISIÓN DE CAPAS (docs/enchufe_perfiles_shanky.md):
            # la puerta ICM NO se apila sobre un perfil Shanky.
            # Los perfiles MTT ya traen su lógica de torneo
            # (juegan por stack en ciegas, con sus push/fold) y
            # los de cash no se midieron con la puerta encima:
            # apilarla sería una mezcla sin medir que además
            # reescribiría decisiones del perfil. El perfil
            # decide solo; la omisión queda anotada.
            ex = dict(ex)
            ex["tournament"] = {
                "puerta_icm": "omitida",
                "motivo": "el perfil Shanky decide sin la puerta "
                          "ICM (su lógica de torneo es la suya)",
                "contexto": "declarado" if feed.tournament
                            else "por_defecto",
            }
        if tctx is not None and shanky_model is None:
            action, amount, torneo_info = feed_icm.puerta_icm_holdem(
                action=action, amount=float(amount), ex=ex,
                to_call=float(limits["to_call"]),
                call_amount=float(limits["call_amount"]),
                max_additional=float(hero_row["stack"]),
                hero_behind=float(hero_row["stack"]),
                hero_contrib=float(hero_row["hand_bet"]),
                pot=float(snap["pot_total"]),
                tctx=tctx)
            torneo_info["contexto"] = "declarado" \
                if feed.tournament else "por_defecto"
            ex = dict(ex)
            ex["tournament"] = torneo_info
        # Recorte de subida (Hugo 2026-12-03): igual que en Omaha —
        # después de la puerta ICM, que también puede cambiar la
        # acción y el monto. El consejo nunca sale con una subida
        # por encima del máximo legal (tope efectivo y pot-limit).
        action, amount, cap_note = clip_raise_to_legal(
            action, amount, limits=limits,
            street_bet=float(hero_row["street_bet"]))
        # Guarda dura (Hugo 2026-12-03, mesa 6): si no hay nada que
        # igualar (to_call <= 0), el consejo NUNCA es FOLD — pasar
        # es gratis. Igual que en Omaha.
        if action == "FOLD" and float(limits["to_call"]) <= 0:
            action = "CHECK"
            amount = 0.0
            cap_note = (
                "FOLD con to_call==0 convertido a CHECK "
                "(pasar es gratis)")
        # Validación de emisión (hallazgo A, igual que en
        # Omaha): el consejo se contrasta contra el estado
        # VIGENTE al salir; turno movido o calle cambiada =
        # consejo rancio, se descarta; un CALL sale con el
        # call_amount vigente.
        session = self._get_session(table)
        fresh = session.snapshot()
        if not fresh["hand_active"] \
                or fresh["turn_seat"] != target \
                or fresh["street"] != snap["street"]:
            self._registrar_puerta_consejo(
                table["id"], feed, target,
                "ESTADO_CAMBIO_TRAS_EL_CALCULO",
                "El estado cambió tras el cálculo: "
                "el consejo sería rancio y se descarta.",
                street=snap.get("street"), variante="HOLDEM")
            return {"available": False,
                    "note": "El estado cambió tras el cálculo: "
                            "el consejo sería rancio y se "
                            "descarta."}
        fresh_limits = session.legal_limits(target)
        if action == "CALL":
            vigente = float(fresh_limits["call_amount"])
            if _money(amount) != _money(vigente):
                cap_note = (
                    f"monto del CALL corregido al vigente: "
                    f"{float(amount):.2f} -> {vigente:.2f} "
                    f"(el cálculo traía el de un estado anterior)")
                amount = vigente
        elif action == "FOLD" \
                and float(fresh_limits["to_call"]) <= 0:
            action = "CHECK"
            amount = 0.0
            cap_note = (
                "FOLD con to_call==0 convertido a CHECK "
                "(pasar es gratis)")
        if action in ("RAISE", "BET"):
            # Re-recorte contra el estado VIGENTE (ronda 6,
            # 2026-12-05): igual que en Omaha — ningún consejo
            # sale bajo el mínimo legal vigente ni sobre el tope.
            fresh_row = next(
                (s for s in fresh["seats"]
                 if s.get("seat") == target), {})
            action, amount, nota_fresca = clip_raise_to_legal(
                action, amount, limits=fresh_limits,
                street_bet=float(fresh_row.get("street_bet") or 0))
            if nota_fresca is not None:
                cap_note = nota_fresca
        if cap_note is not None:
            ex = dict(ex)
            ex["raise_capado"] = cap_note
        result = {
            "available": True,
            "seat": target,
            "street": ex["street"],
            "variant": "HOLDEM",
            "equity": ex["equity"],
            "equity_ci": ex["equity_ci"],
            "adjusted_equity": ex["adjusted_equity"],
            "num_simulations": ex["num_simulations"],
            "double_board": False,
            "boards": [list(feed.board)],
            "equity_board1": None,
            "equity_board2": None,
            "scoop_rate": None,
            "bet_limit": ex["bet_limit"],
            "holdem_profile": profile,
            "decision": self._decision_display(feed, {
                "action": action,
                "amount": amount,
                "explanation": ex,
            }),
        }
        display_pot = self._display_pot(feed, snap)
        if display_pot is not None:
            result["display_pot"] = display_pot
        if torneo_info is not None:
            result["tournament"] = torneo_info
        if self._gear_store is not None:
            from gear_core import gear_label
            result["gear"] = gear_id
            result["gear_label"] = gear_label(gear_id)
        return result

    def _holdem_advice_shanky(self, *, model, feed, snap, table,
                              target, state, limits, n_sims, seed,
                              hand_key):
        """La decisión de un asiento con modelo Shanky (2026-12-08).

        El perfil lo ejecuta NUESTRO intérprete PPL
        (``holdem_model_core`` + ``plo6_engine.holdem_profiles``)
        sobre el PPLState construido del MISMO estado vivo que
        alimenta a ``holdem_brain``. La equity se simula SOLO
        como dato informativo para la foto y el registro (la
        decisión es del perfil, no de la equity). Devuelve
        (acción, monto a añadir, explicación) en el mismo
        formato que ``decide_holdem`` para que la cola común
        (recorte legal, guarda FOLD->CHECK, validación de
        frescura) se aplique igual a las dos rutas.
        """
        from plo6_engine.cards import as_cards
        from plo6_engine.holdem import simulate_holdem_equity

        from holdem_model_core import (
            SHANKY_REGISTRY,
            build_ppl_state,
            shanky_key,
        )

        store = self._holdem_model_store
        hand = as_cards(state.hand)
        board = as_cards(state.board)
        dead = as_cards(state.dead_cards)
        res = simulate_holdem_equity(
            [hand], board=board, num_simulations=n_sims, seed=seed,
            unknown_opponents=state.num_opponents, dead_cards=dead)
        hero = res.players[0]
        session = self._get_session(table)
        ctx = session.decision_context(target)
        occupied = [s["seat"] for s in snap["seats"]
                    if s["kind"] != "empty"]
        ppl_state = build_ppl_state(
            snap=snap, hero_seat=target, hero_cards=hand,
            position=position_name(occupied, snap["button"], target),
            still_to_act=ctx["still_to_act"],
            to_call=float(limits["to_call"]))
        player = store.player(int(table["id"]), target, model,
                              hand_key, seed=seed)
        decision = player.decide(ppl_state)
        last = player.last_decision
        _fname, kind, name = SHANKY_REGISTRY[shanky_key(model)]
        if last is not None:
            detalle = f"regla de la sección {last.section}: " \
                      f"«{last.rule_text}»"
        else:
            detalle = "ninguna regla disparó: default del " \
                      "intérprete (check sin apuesta, fold con " \
                      "apuesta)"
        ex = {
            "variant": "Texas Hold'em",
            "bet_limit": state.bet_limit,
            "street": snap["street"],
            "profile": model,
            "engine": "shanky_ppl",
            "shanky_kind": kind,
            "position": state.position,
            "equity": hero.equity,
            "equity_ci": [hero.equity_ci_low, hero.equity_ci_high],
            "adjusted_equity": hero.equity,
            "equity_informativa": True,
            "num_simulations": n_sims,
            "seed": seed,
            "num_opponents": state.num_opponents,
            "dead_cards": [str(c) for c in dead],
            "ppl_rule": last.rule_text if last is not None else None,
            "ppl_action": decision.explanation.get("ppl_action"),
            "reason": f"Perfil Shanky {name} ({kind}) vía el "
                      f"intérprete PPL propio: {detalle}. "
                      f"[Modelo {model}; la equity mostrada es "
                      f"informativa: decide el perfil.]",
        }
        return decision.action.value, decision.amount, ex

    def _pozo_advice(self, *, feed, snap, hero, hero_row, limits,
                     boards_state, num_boards, partner_hands_list,
                     partner_actives_list, sims, hero_cards=None,
                     table_id=None) -> dict:
        """Consejo del modo pozo o fold (v2.5).

        La mano tiene UNA decisión: en el flop, pagar el pozo o
        foldear. La cuenta: pagar P con k pagadores en total
        deja el bote final en (k+1)·P — el equilibrio es equity
        ≥ 1/(k+1). Los que ya pagaron cuentan seguros; de los
        que faltan por decidir se supone que paga la mitad (v1,
        a medir). La equity se simula contra TODOS los rivales
        vivos: quien foldee detrás no contienden, así que la
        lectura es conservadora. Fuera del flop no hay
        decisión: el preflop es posteo forzado y el turn y el
        river se abren solos.
        """
        street = snap["street"]
        base = {"hand_kind": "pozo_fold", "street": street,
                "double_board": num_boards == 2,
                "boards": [list(b) for b in feed.boards]}
        display_pot = self._display_pot(feed, snap)
        if display_pot is not None:
            base["display_pot"] = display_pot
        if street != "flop":
            note = (
                "Mano pozo o fold: el preflop es posteo forzado, "
                "sin decisión; la única decisión de la mano es "
                "en el flop."
                if street == "preflop" else
                "Mano pozo o fold: pagado el flop, el turn y el "
                "river se abren solos; no hay decisión en esta "
                "calle.")
            self._registrar_puerta_consejo(
                table_id, feed, hero, "POZO_SIN_DECISION_EN_ESTA_CALLE",
                note, street=street)
            return {"available": False, "note": note, **base}
        from plo6_engine.simulator import simulate_equity

        to_call = float(limits["to_call"])
        pot_now = float(snap["pot_total"])
        bet_level = float(snap["current_bet"])
        price = to_call if to_call > 0 else pot_now
        if price <= 0:
            self._registrar_puerta_consejo(
                table_id, feed, hero, "POZO_SIN_PRECIO",
                "Mano pozo o fold: no hay bote que pagar en el "
                "flop (el bote está en 0).", street=street)
            return {"available": False,
                    "note": "Mano pozo o fold: no hay bote que "
                            "pagar en el flop (el bote está en 0).",
                    **base}
        hero_stack = float(hero_row["stack"])
        pay_amount = min(price, hero_stack)
        live_rivals = [
            s for s in snap["seats"]
            if s["kind"] != "empty" and s["seat"] != hero
            and not s["folded"]
        ]
        paid_before = sum(
            1 for s in live_rivals
            if bet_level > 0 and float(s["street_bet"]) >= bet_level)
        if bet_level > 0:
            behind = sum(1 for s in live_rivals
                         if float(s["street_bet"]) < bet_level)
        else:
            behind = len(live_rivals)
        k_eff = paid_before + 1 + behind // 2
        threshold = 1.0 / (k_eff + 1)
        # Equity: el héroe y los socios vivos conocidos entran
        # como manos conocidas; los socios foldeados son cartas
        # muertas; el resto de rivales vivos, desconocidos.
        # «hero_cards» solo lo pasa la unión, cuando el consejo es
        # para un héroe que no es el «yo» de la mesa; sin él, la
        # mano es la del héroe de siempre (feed.hero_cards).
        hero_hand = list(hero_cards) if hero_cards is not None \
            else list(feed.hero_cards)
        hands = [hero_hand]
        dead: list = []
        n_active_partners = 0
        for hand, active in zip(partner_hands_list,
                                partner_actives_list):
            if active:
                hands.append(list(hand))
                n_active_partners += 1
            else:
                dead.extend(hand)
        unknown = max(0, len(live_rivals) - n_active_partners)
        n_sims = sims if sims else self._advice_sims
        seed = snap["hand_number"] * 100000 + len(snap["action_log"])
        if snap["variant"] == "HOLDEM":
            # Pozo en Hold'em (v2.9): la misma cuenta del
            # formato (precio, k, umbral 1/(k+1)) con la equity
            # de Hold'em — mejor 5 de 7 — y los socios vivos
            # como manos conocidas y los foldeados como cartas
            # muertas, igual que en Omaha.
            from plo6_engine.holdem import simulate_holdem_equity

            res_h = simulate_holdem_equity(
                hands, board=list(boards_state),
                num_simulations=n_sims, seed=seed,
                unknown_opponents=unknown,
                dead_cards=tuple(dead))
            me_h = res_h.players[0]
            equity = float(me_h.equity)
            equity_ci = [float(me_h.equity_ci_low),
                         float(me_h.equity_ci_high)]
            sims_out = res_h.simulations
            eq_b1 = eq_b2 = scoop = None
        else:
            sim_kwargs = dict(
                num_simulations=n_sims, seed=seed,
                unknown_opponents=unknown,
                unknown_hand_size=len(hero_hand),
                dead_cards=tuple(dead))
            if num_boards == 2:
                res = simulate_equity(
                    hands,
                    boards=(list(boards_state[0]),
                            list(boards_state[1])),
                    **sim_kwargs)
            else:
                res = simulate_equity(hands, board=list(boards_state),
                                      **sim_kwargs)
            me = res.players[0]
            equity = float(me.equity)
            equity_ci = [float(me.equity_ci_low),
                         float(me.equity_ci_high)]
            sims_out = res.simulations
            eq_b1 = (float(me.equity_board1)
                     if num_boards == 2 else None)
            eq_b2 = (float(me.equity_board2)
                     if num_boards == 2 else None)
            scoop = (float(me.scoop_rate)
                     if num_boards == 2 else None)
        margin = POZO_SAFETY_MARGIN
        pays = equity >= threshold + margin
        if pays:
            action = "CALL" if to_call > 0 else "BET"
            amount = pay_amount
        else:
            action = "FOLD"
            amount = 0.0
        explanation = {
            "modo": "pozo_fold",
            "regla": "Pagar el pozo o foldear: la única "
                     "decisión de la mano es esta, en el flop.",
            "precio": price,
            "pagas": pay_amount,
            "todo_in": pay_amount < price,
            "ya_pagaron": paid_before,
            "por_decidir": behind,
            "pagadores_supuestos": k_eff,
            "supuesto": "De los que faltan por decidir se "
                        "supone que paga la mitad (v1, a "
                        "medir); la equity se simula contra "
                        "todos los rivales vivos.",
            "umbral_equilibrio": threshold,
            "margen_seguridad": margin,
            "umbral_con_margen": threshold + margin,
            "equity": equity,
            "cuenta": (
                f"Pagar {pay_amount:g} con {k_eff} pagador(es) "
                f"en total deja el bote en "
                f"{(k_eff + 1) * price:g}; el equilibrio es "
                f"equity ≥ {threshold:.3f} y la tuya es "
                f"{equity:.3f}."),
        }
        return {
            "available": True,
            "seat": hero,
            "street": "flop",
            "variant": snap["variant"],
            "equity": equity,
            "equity_ci": equity_ci,
            "num_simulations": sims_out,
            "equity_board1": eq_b1,
            "equity_board2": eq_b2,
            "scoop_rate": scoop,
            "decision": self._decision_display(feed, {
                "action": action,
                "amount": amount,
                "explanation": explanation,
            }),
            **base,
        }

    def _advice_if_hero_turn(self, table_id: int):
        try:
            result = self.advice(table_id)
        except Exception as exc:
            self._registrar_puerta_consejo(
                table_id, self._feeds.get(int(table_id)), None,
                "EXCEPCION_AL_CONSEJAR",
                f"advice() lanzó {type(exc).__name__}: {exc}",
                stream="primario")
            return None
        if result.get("available"):
            self._record_last_advice(table_id, result)
            return result
        return None
