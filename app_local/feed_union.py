"""UNIÓN MULTIALIMENTADOR — piezas de la capa de unión del enchufe.

Diseño asentado en ``docs/union_multialimentador.md`` (definido por
el Ingeniero, 2026-11-30): VARIAS pantallas — una por jugador del
equipo, cada una con su propio emisor — alimentan la MISMA mesa del
programa y el programa JUNTA los flujos:

- se agrupa por mesa (el nº de mesa del programa);
- cada pantalla se identifica por su ``session`` + ``source_screen``
  y trae su propio ``snapshot`` con SU «yo» en SU asiento (la
  referencia de asientos es la común de la sala);
- los datos PÚBLICOS (acciones, boards, botón, stacks, bote) que
  reportan varias pantallas se VERIFICAN EN CRUZ: si coinciden se
  aplican UNA sola vez a la sesión de la mesa; si una pantalla
  discrepa de la mayoría, su versión NO se aplica y la discrepancia
  queda como ALARMA visible en la foto del enchufe — nunca fusión
  silenciosa;
- las cartas PRIVADAS se fusionan: el ``hero_cards`` de cada
  pantalla entra como cartas conocidas (``known_cards``) del
  asiento de ese jugador en la mesa unida, y el consejo de cada
  héroe usa las cartas conocidas de los compañeros que alimentan.

Este módulo trae las piezas PURAS de la unión (huellas de los datos
públicos, registro de flujos, votación por mayoría y alarmas); la
integración con el receptor vive en ``feed_core.FeedHub`` (los
eventos con ``source_screen`` se enrutan a la unión; los que no lo
traen siguen el camino de UN alimentador, bit a bit como siempre).

DECISIONES DE LA V1 donde el diseño dejaba huecos (documentadas
también en el apéndice de ``docs/union_multialimentador.md``):

1. **Héroe primario.** La mesa del programa tiene EXACTAMENTE un
   asiento «yo» (así lo exige el receptor desde la v1). La unión
   designa héroe primario al «yo» de la PRIMERA pantalla que abre
   la mesa unida; los demás «yo» entran en la mesa canónica como
   «compañero». El consejo se calcula por asiento: cada pantalla
   recibe el consejo de SU asiento cuando es su turno.
2. **Dos pantallas sin mayoría posible.** Con 2 flujos y una
   discrepancia pública no hay mayoría que desempate: se aplica
   la PRIMERA versión recibida y la discrepancia queda como
   alarma (la segunda versión no se aplica). Es la regla 5 del
   encargo de construcción.
3. **Tres o más pantallas: se espera a la mayoría.** Un dato
   público no se aplica hasta que DOS flujos coinciden en la
   misma versión (mayoría 2 de 3); el ack de un voto aún sin
   mayoría responde ``union_pending: true`` y ``applied: false``.
   Si TODOS los flujos registrados votan y ninguna versión llega
   a dos votos, se aplica la primera recibida y las demás quedan
   como alarma (nadie se queda colgado esperando un desempate
   imposible).
4. **La identidad de un dato público entre flujos** es su orden
   dentro de la mano: el enésimo evento público (``hand_start``,
   ``board``, ``action``, ``hand_end``) que reporta cada flujo
   para el mismo ``hand_id`` es el mismo dato de la mesa. Los
   ``snapshot`` no votan por orden: su parte pública se contrasta
   por huella contra la última aplicada.
5. **El snapshot manda sobre lo público, lo privado siempre se
   fusiona.** Si la parte pública de un snapshot discrepa de la
   ya aplicada, el snapshot NO se reaplica (alarma), pero las
   cartas privadas del héroe de esa pantalla SÍ se fusionan: son
   su verdad privada y la única fuente que las tiene.

6. **Un slot pendiente NO espera eternamente** (redisparo del
   consejo, 2026-12-03): se resuelve por AVANCE — al llegar un
   voto para un slot posterior, los pendientes anteriores se
   resuelven antes (mayoría si la hay; si no, primera recibida,
   con alarmas a las perdedoras) — o por VENCIMIENTO — un slot
   pendiente con ≥1 voto y edad mayor que
   ``UNION_PENDING_TIMEOUT_S`` (5 s) se resuelve igual, por el
   barrido que corre en cada lectura de consejo/estado, en cada
   evento de unión y cada segundo en el hilo barredor perezoso
   de ``FeedHub``. Un flujo que ya avanzó no va a votar el slot
   anterior, y la mesa no puede esperar a una pantalla muda.
"""

from __future__ import annotations

import json
import time
from collections import deque

#: Tipos de evento PÚBLICOS de la mano: los reporta toda pantalla
#: y se verifican en cruz. ``snapshot`` se contrasta aparte (por
#: huella) y ``hero_cards`` es PRIVADO (solo lo ve su pantalla).
#: ``seat_left`` también es público: toda pantalla ve al mismo
#: jugador levantarse de la mesa.
PUBLIC_EVENT_TYPES = ("hand_start", "board", "action", "hand_end",
                      "seat_left")

#: Votos que hacen mayoría cuando hay 3+ flujos (2 de 3).
MAJORITY_VOTES = 2

#: Edad máxima de un slot pendiente con ≥1 voto antes de que la
#: unión lo resuelva sola (redisparo del consejo, 2026-12-03): sin
#: este tope, un dato público reportado por una sola pantalla
#: quedaba ``union_pending`` PARA SIEMPRE cuando las demás se
#: quedaban mudas, y el turno canónico se congelaba (la mesa en
#: la sala espera al héroe, que no actúa sin consejo: punto
#: muerto). Pasado el tope, el slot se resuelve como si todos
#: hubieran votado: mayoría si la hay; si no, la primera versión
#: recibida, con alarmas a las perdedoras. El barrido corre en
#: cada lectura de consejo/estado y en cada evento de unión, y
#: un hilo barredor perezoso lo corre cada segundo aunque no
#: llegue nada (ver ``FeedHub.resolver_slots_vencidos``).
UNION_PENDING_TIMEOUT_S = 5.0

#: Tope de CADENA (ronda 8, 2026-12-06; candidato E-1 de la
#: resistencia final 2): cuando la cabeza de la cadena de una
#: mano ya se resolvió POR VENCIMIENTO en un barrido, los slots
#: siguientes de ESA mano no vuelven a esperar el tope entero:
#: les basta este tope menor con ≥1 voto. Sin esta regla, en un
#: tramo degradado (votos divididos o flujos desalineados que
#: nunca votan esos slots) cada acción de la cadena pagaba sus
#: 5 s completos EN SERIE y el estado canónico corría 10–15 s
#: detrás de la mesa real: el turno del reingresado tras la
#: recompra (actor temprano del preflop, ventana de 8 s)
#: expiraba antes de que la cadena lo alcanzara, dos sesiones
#: seguidas (resistencia final 2, manos 127–129 de los intentos
#: 2 y 4). La espera larga ya cumplió su función en la cabeza
#: (dar tiempo a los votos discrepantes de la mano); las
#: reglas de aplicación no cambian — mayoría si la hay, si no
#: la primera versión, con las mismas alarmas — y un slot más
#: joven que este tope sigue frenando la cadena igual que hoy.
UNION_CHAIN_TIMEOUT_S = 2.0


def source_screen_of(event: dict):
    """La identidad de pantalla del evento, o None si no la trae.

    Un evento SIN ``source_screen`` (o con él vacío) es el camino
    de UN alimentador de siempre: la unión no interviene.
    """
    raw = event.get("source_screen")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def _norm_amount(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    return value


def _public_hand(hand) -> dict:
    """La parte PÚBLICA de la mano de un snapshot (sin known_cards)."""
    if not isinstance(hand, dict):
        return {"hand": None}
    out = {}
    for key in ("hand_id", "hand_number", "button", "street",
                "pot_carried", "current_bet", "last_raise_size",
                "turn_seat", "hand_kind"):
        if key in hand:
            out[key] = hand.get(key)
    for key in ("board", "board2", "boards"):
        if hand.get(key) is not None:
            out[key] = hand.get(key)
    seats_state = hand.get("seats_state")
    if isinstance(seats_state, list):
        out["seats_state"] = [
            {k: (_norm_amount(v) if k in ("stack", "street_bet",
                                           "hand_bet") else v)
             for k, v in sorted(row.items())
             if k in ("seat", "stack", "street_bet", "hand_bet",
                      "folded")}
            for row in seats_state if isinstance(row, dict)
        ]
    return out


def public_fingerprint(event: dict) -> str:
    """Huella canónica de la parte PÚBLICA de un evento.

    Dos reportes del mismo dato de la mesa — vengan de la pantalla
    que vengan — deben dar la MISMA huella: se excluyen la sesión,
    el ``seq`` y el ``source_screen`` (identidad del flujo, no del
    dato), el ``kind`` de cada asiento del snapshot (cada pantalla
    llama «yo» a SU asiento: eso es privado, no público) y las
    ``known_cards`` del snapshot (privadas, se fusionan aparte).
    """
    etype = event.get("type")
    if etype == "snapshot":
        seats = []
        for row in event.get("seats") or []:
            if isinstance(row, dict):
                seats.append({
                    "seat": row.get("seat"),
                    "name": row.get("name"),
                    "stack": _norm_amount(row.get("stack")),
                })
        seats.sort(key=lambda r: r["seat"] if isinstance(
            r.get("seat"), int) else 0)
        body = {
            "type": "snapshot",
            "variant": event.get("variant"),
            "boards": event.get("boards"),
            "format": event.get("format"),
            "sb": _norm_amount(event.get("sb")),
            "bb": _norm_amount(event.get("bb", event.get("big_blind"))),
            "special_hands": event.get("special_hands"),
            "seats": seats,
            "hand": _public_hand(event.get("hand")),
        }
    elif etype == "hand_start":
        body = {"type": etype, "hand_id": event.get("hand_id"),
                "button": event.get("button"),
                "hand_kind": event.get("hand_kind")}
    elif etype == "board":
        body = {"type": etype, "hand_id": event.get("hand_id"),
                "street": event.get("street"),
                "cards": event.get("cards"),
                "boards": event.get("boards")}
    elif etype == "action":
        body = {"type": etype, "hand_id": event.get("hand_id"),
                "street": event.get("street"),
                "seat": event.get("seat"),
                "action": event.get("action"),
                "amount": _norm_amount(event.get("amount"))}
    elif etype == "hand_end":
        body = {"type": etype, "hand_id": event.get("hand_id"),
                "winners": event.get("winners")}
    elif etype == "seat_left":
        # Sin esta rama, dos seat_left de asientos distintos darían
        # la MISMA huella (solo el tipo) y la unión los tomaría por
        # el mismo dato: el segundo se perdería como duplicado.
        body = {"type": etype, "hand_id": event.get("hand_id"),
                "seat": event.get("seat")}
    else:
        body = {"type": etype}
    return json.dumps(body, sort_keys=True, ensure_ascii=False,
                      default=str)


def _snapshot_rosters(old_fingerprint, event):
    """(old_seats, new_seats) de dos snapshots para las reglas de
    cambio de elenco (crecer y encoger), o None si no se pueden
    comparar: el descriptor (variant, boards, format, sb, bb y
    special_hands) debe ser EL MISMO en ambos. Los asientos son
    nº -> nombre (la identidad de un asiento es su nº + su
    nombre); los stacks, la mano y el ``kind`` NO se comparan:
    los stacks y la mano cambian durante el juego, y el ``kind``
    es privado por pantalla (cada una llama «yo» a SU asiento)."""
    try:
        old = json.loads(old_fingerprint)
        new = json.loads(public_fingerprint(event))
    except (TypeError, ValueError):
        return None
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    if old.get("type") != "snapshot" or new.get("type") != "snapshot":
        return None
    for field in ("variant", "boards", "format", "sb", "bb",
                  "special_hands"):
        if old.get(field) != new.get(field):
            return None
    old_seats = {row.get("seat"): row.get("name")
                 for row in old.get("seats") or []
                 if isinstance(row, dict)}
    new_seats = {row.get("seat"): row.get("name")
                 for row in new.get("seats") or []
                 if isinstance(row, dict)}
    return old_seats, new_seats


def snapshot_is_roster_growth(old_fingerprint: str, event: dict) -> bool:
    """True si el snapshot SOLO AÑADE asientos respecto a la huella
    pública ya aplicada: un cambio de elenco, no una mala lectura
    (regla v2.13, decisión del Ingeniero 2026-12-01).

    La mesa se define por su nº de ASIENTOS físicos (5..9), no por
    cuántos jugadores hay sentados: un jugador puede llegar el
    primero y esperar a que lleguen más, y los demás se sientan
    después. Cuando el snapshot posterior trae más asientos, la
    mesa crece en vez de alarmar.

    «Solo añadir» significa, con precisión:
      * mismo descriptor (ver ``_snapshot_rosters``);
      * mismo elenco: cada asiento de la huella aplicada sigue
        presente con el MISMO nombre;
      * solo asientos NUEVOS añadidos: al menos uno más que
        antes, ninguno quitado, ningún nombre cambiado.

    Cualquier otra diferencia — asiento quitado, nombre cambiado,
    descriptor distinto — NO es crecimiento: un asiento quitado
    es encogimiento (``snapshot_is_roster_shrink``); el resto
    sigue siendo alarma (``snapshot_publico_discrepa``) como antes.
    """
    rosters = _snapshot_rosters(old_fingerprint, event)
    if rosters is None:
        return False
    old_seats, new_seats = rosters
    if len(new_seats) <= len(old_seats):
        return False
    for seat, name in old_seats.items():
        if new_seats.get(seat) != name:
            return False
    return True


def snapshot_is_roster_shrink(old_fingerprint: str, event: dict) -> bool:
    """True si el snapshot SOLO QUITA asientos respecto a la huella
    pública ya aplicada: un cambio de elenco, no una mala lectura
    (regla simétrica al crecimiento, 2026-12-03, rama
    standup-media-mano).

    Vivo 2026-12-03, mano #554: un jugador se levanta en media
    mano; entre manos el resync reemite el snapshot sin él. Sin
    esta regla, la unión lo tomaba por discrepancia pública
    (alarma ``snapshot_publico_discrepa``) y NO lo aplicaba: la
    mesa seguía trayendo al que se fue en la mano siguiente. «Solo
    quitar» significa, con precisión:
      * mismo descriptor (ver ``_snapshot_rosters``);
      * mismo elenco menos los que se fueron: cada asiento del
        snapshot nuevo estaba en el aplicado con el MISMO nombre;
      * al menos uno menos que antes, ninguno añadido, ningún
        nombre cambiado.

    Cualquier otra diferencia sigue siendo alarma, como antes.
    """
    rosters = _snapshot_rosters(old_fingerprint, event)
    if rosters is None:
        return False
    old_seats, new_seats = rosters
    if len(new_seats) >= len(old_seats):
        return False
    for seat, name in new_seats.items():
        if old_seats.get(seat) != name:
            return False
    return True


def snapshot_is_roster_replacement(old_fingerprint: str, event: dict) -> bool:
    """True si el snapshot REEMPLAZA el elenco entero respecto a la
    huella pública ya aplicada: la misma mesa (mismo descriptor),
    pero asientos y nombres nuevos — ni crecimiento ni encogida.

    Vivo 2026-12-03, torneo jugador3 (MTT PLO5, roomid 15122163):
    tras la recompra el héroe cambia de mesa (balanceo del torneo):
    mismo roomid, misma variante y ciegas, pero el elenco cambió
    entero (el héroe pasa del asiento 0 al 4 y los rivales son
    otros). Sin esta regla la unión lo tomaba por discrepancia
    pública (alarma ``snapshot_publico_discrepa``) y NO lo aplicaba:
    la mesa se quedaba con el elenco viejo (héroe en su asiento
    viejo, asientos 5-6 vacíos), las cartas del héroe llegaban a
    otro asiento (hero_cards_known False) y no había consejo en la
    mano nueva. «Reemplazo» significa, con precisión:
      * mismo descriptor (ver ``_snapshot_rosters``);
      * el elenco CAMBIA de verdad: al menos un asiento viejo
        desaparece o cambia de nombre (no es el mismo elenco con
        otros stacks: los stacks no se comparan);
      * NI crecimiento (todos los viejos presentes con el mismo
        nombre, solo asientos nuevos) NI encogida (lo simétrico):
        esas ya las cubren sus reglas y se evalúan antes;
      * Y la MAYORÍA del elenco viejo cambió (menos de la mitad
        de los asientos viejos conserva su nombre): un solo
        renombre sigue siendo alarma, no reemplazo.

    Cualquier otra diferencia sigue siendo alarma, como antes.
    """
    rosters = _snapshot_rosters(old_fingerprint, event)
    if rosters is None:
        return False
    old_seats, new_seats = rosters
    if old_seats == new_seats:
        return False
    if snapshot_is_roster_growth(old_fingerprint, event):
        return False
    if snapshot_is_roster_shrink(old_fingerprint, event):
        return False
    # Y la MAYORÍA del elenco viejo cambió: si casi todos los
    # asientos viejos siguen con el mismo nombre (un solo renombre
    # o un cambio puntual), eso sigue siendo alarma, no reemplazo
    # (test_cambiar_un_jugador_presente_sigue_siendo_alarma: un
    # nombre cambiado de 5 NO es un balanceo de torneo). En el
    # balanceo vivo (jugador3) ningún asiento conservó su nombre.
    kept = sum(1 for seat, name in old_seats.items()
               if new_seats.get(seat) == name)
    if kept * 2 >= len(old_seats):
        return False
    return True


def snapshot_is_roster_permutation(old_fingerprint: str,
                                   event: dict) -> bool:
    """True si el snapshot PERMUTA el elenco respecto a la huella
    pública ya aplicada: mismo descriptor, los MISMOS asientos y
    los MISMOS nombres, pero al menos un nombre en otro asiento
    — dos jugadores que intercambiaron asientos (o una rotación
    del elenco entre los mismos asientos).

    Resistencia final (2026-12-05), cash 1c: tras el intercambio
    de asientos de las manos 70/77, la atribución canónica
    asiento↔pantalla quedó divergente de la mesa repartida PARA
    SIEMPRE: la permutación no es crecimiento (mismo nº de
    asientos), ni encogida, ni reemplazo (la mayoría del elenco
    conserva su asiento: un intercambio de 2 en 6-max deja 4
    nombres en su sitio, y el reemplazo exige que la mayoría
    cambie), así que cada snapshot caía en discrepancia y la
    atribución nunca se realineaba — cascada de
    ACCION_NO_COINCIDE y atascos preflop en todos los asientos
    (manos 76–81, hasta 0/5 consejos).

    «Permutación» significa, con precisión:
      * mismo descriptor (ver ``_snapshot_rosters``);
      * el MISMO conjunto de asientos y el MISMO multiconjunto
        de nombres;
      * al menos un asiento con un nombre distinto del aplicado.

    Cualquier otra diferencia — asiento añadido o quitado,
    nombre que entra o sale, descriptor distinto — NO es
    permutación: la cubren las demás reglas o sigue siendo
    alarma, como antes.
    """
    rosters = _snapshot_rosters(old_fingerprint, event)
    if rosters is None:
        return False
    old_seats, new_seats = rosters
    if old_seats == new_seats:
        return False
    if set(old_seats) != set(new_seats):
        return False
    if sorted(old_seats.values()) != sorted(new_seats.values()):
        return False
    return True


def snapshot_is_stack_resync(old_fingerprint: str,
                             event: dict) -> bool:
    """True si el snapshot es una RESINCRONIZACIÓN DE STACKS
    respecto a la huella pública ya aplicada: mismo descriptor,
    mismo elenco (asiento -> nombre), la misma mano pública, y
    la ÚNICA diferencia son los stacks de los asientos.

    Ronda 7 (2026-12-05): es el snapshot que el traductor reemite
    en cada mano con los stacks vivos de la mesa (recompra tras
    quebrar, fichas devueltas, rebuy de torneo). En la unión no
    encajaba en NINGUNA categoría de aplicación: la huella
    pública incluye los stacks, así que no era «la misma
    huella»; y crecer/encoger/reemplazar/permutar comparan el
    elenco SIN stacks, así que un cambio solo de stacks tampoco
    era ninguna de ellas — caía en discrepancia y NO se aplicaba
    nunca, ni entre manos. La sesión canónica se quedaba con su
    propia contabilidad: el jugador que quebraba y recompraba
    seguía en 0 para el cerebro, la sesión nunca le daba el
    turno (``_next_actor`` exige stack > 0) y su pantalla quedaba
    muda con la mesa viva, sin rechazo firmado ni rastro.

    «Solo stacks» significa, con precisión:
      * mismo descriptor (ver ``_snapshot_rosters``);
      * el MISMO mapa asiento -> nombre;
      * la misma mano pública (``hand`` de la huella, incluidos
        sus stacks por asiento: si la mano difiere, no es un
        resync de stacks);
      * al menos un stack de asiento distinto (si ninguno
        difiere, la huella sería la misma y manda la rama de
        huella idéntica).
    """
    rosters = _snapshot_rosters(old_fingerprint, event)
    if rosters is None:
        return False
    old_seats, new_seats = rosters
    if old_seats != new_seats:
        return False
    try:
        old = json.loads(old_fingerprint)
        new = json.loads(public_fingerprint(event))
    except (TypeError, ValueError):
        return False
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    if old.get("hand") != new.get("hand"):
        return False
    old_stacks = {row.get("seat"): _norm_amount(row.get("stack"))
                  for row in old.get("seats") or []
                  if isinstance(row, dict)}
    new_stacks = {row.get("seat"): _norm_amount(row.get("stack"))
                  for row in new.get("seats") or []
                  if isinstance(row, dict)}
    if set(old_stacks) != set(new_stacks):
        return False
    return old_stacks != new_stacks


def snapshot_change_facets(old_fingerprint: str,
                           event: dict) -> dict | None:
    """Las FACETAS del cambio de un snapshot respecto a la huella
    aplicada, o None si el cambio NO es una combinación segura
    de las conocidas.

    Ronda 7 (2026-12-05), Forma A: las categorías de
    ``_union_snapshot`` son de UN solo cambio (crecer, subir de
    nivel, solo stacks...), y un snapshot que cambia DOS cosas a
    la vez no encaja en ninguna: cae en discrepancia y, como la
    huella solo se actualiza al aplicar, la divergencia se
    autobloquea PARA SIEMPRE. El caso cazado: en un torneo, los
    entrantes llegan AL INICIO DE UN NIVEL (así son las
    entradas), así que su primer snapshot difiere del canónico
    en el elenco (crecimiento) Y en las ciegas (subida de nivel)
    a la vez — ni crecimiento (exige el mismo descriptor, con
    las ciegas viejas) ni subida de nivel (exige el mismo
    elenco). La mesa canónica se quedó congelada en la foto
    anterior a la entrada: los entrantes no existían en la
    sesión, nunca les tocaba el turno y su pantalla quedaba
    muda con la mesa viva; y desde ese momento TAMPOCO
    aplicaba ningún snapshot de los titulares (su elenco ya
    incluía a los entrantes y sus ciegas ya eran las nuevas:
    el mismo cambio compuesto, para siempre).

    Esta función clasifica el cambio por DIMENSIONES, cada una
    con el criterio exacto de su regla de un solo cambio:
      * descriptor núcleo (variant, boards, format,
        special_hands): debe ser IDÉNTICO, si no -> None;
      * mano pública: debe ser la misma, si no -> None;
      * ciegas: iguales, o subida de nivel con el criterio de
        ``snapshot_is_level_up`` (torneo y bb estrictamente
        mayor, sb no menor) -> faceta ``level_up``; cualquier
        otra diferencia -> None;
      * elenco (asiento -> nombre): igual, crecimiento,
        encogida, permutación o reemplazo, cada uno con el
        criterio de su regla; una mezcla (p. ej. crecer Y
        renombrar) o un renombre suelto -> None;
      * stacks: cualquier diferencia -> faceta
        ``stack_resync`` (nunca bloquea por sí sola).

    Devuelve el dict de facetas si al menos una dimensión
    cambió por una vía conocida; None en cualquier otro caso
    (la discrepancia de siempre sigue mandando ahí).
    """
    try:
        old = json.loads(old_fingerprint)
        new = json.loads(public_fingerprint(event))
    except (TypeError, ValueError):
        return None
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    if old.get("type") != "snapshot" or new.get("type") != "snapshot":
        return None
    for field in ("variant", "boards", "format", "special_hands"):
        if old.get(field) != new.get(field):
            return None
    if old.get("hand") != new.get("hand"):
        return None
    facets = {"growth": False, "shrink": False,
              "replacement": False, "permutation": False,
              "level_up": False, "stack_resync": False}
    # Ciegas.
    old_bb = _norm_amount(old.get("bb"))
    new_bb = _norm_amount(new.get("bb"))
    old_sb = _norm_amount(old.get("sb"))
    new_sb = _norm_amount(new.get("sb"))
    if old_bb != new_bb or old_sb != new_sb:
        if old.get("format") != "torneo" \
                or new.get("format") != "torneo":
            return None
        if old_bb is None or new_bb is None or not new_bb > old_bb:
            return None
        if old_sb is not None and new_sb is not None \
                and not new_sb >= old_sb:
            return None
        facets["level_up"] = True
    # Elenco.
    old_seats = {row.get("seat"): row.get("name")
                 for row in old.get("seats") or []
                 if isinstance(row, dict)}
    new_seats = {row.get("seat"): row.get("name")
                 for row in new.get("seats") or []
                 if isinstance(row, dict)}
    if old_seats != new_seats:
        if all(new_seats.get(s) == n for s, n in old_seats.items()) \
                and len(new_seats) > len(old_seats):
            facets["growth"] = True
        elif all(old_seats.get(s) == n
                 for s, n in new_seats.items()) \
                and len(new_seats) < len(old_seats):
            facets["shrink"] = True
        elif set(old_seats) == set(new_seats) \
                and sorted(old_seats.values()) \
                == sorted(new_seats.values()):
            facets["permutation"] = True
        else:
            kept = sum(1 for s, n in old_seats.items()
                       if new_seats.get(s) == n)
            if kept * 2 >= len(old_seats):
                return None
            facets["replacement"] = True
    # Stacks.
    old_stacks = {row.get("seat"): _norm_amount(row.get("stack"))
                  for row in old.get("seats") or []
                  if isinstance(row, dict)}
    new_stacks = {row.get("seat"): _norm_amount(row.get("stack"))
                  for row in new.get("seats") or []
                  if isinstance(row, dict)}
    if old_stacks != new_stacks:
        facets["stack_resync"] = True
    if not any(facets.values()):
        return None
    return facets


def snapshot_is_level_up(old_fingerprint: str, event: dict) -> bool:
    """True si el snapshot es una SUBIDA DE NIVEL de torneo
    respecto a la huella pública ya aplicada: la misma mesa, el
    mismo elenco y la misma variante, pero las ciegas SUBIERON.

    Es el cambio de nivel del torneo (BlindStatusBRC): el
    alimentador re-emite el snapshot con la ciega del nivel nuevo.
    No es discrepancia: el descriptor cambia SOLO en sb/bb (la
    grande estrictamente mayor: un nivel sube, nunca baja), el
    formato es «torneo», el elenco es el mismo (mismos asientos
    y nombres; los stacks no se comparan: cambian durante el
    juego) y la mano no se compara (el snapshot de subida llega
    entre manos, sin bloque hand).

    Cualquier otro cambio — otra variante, asiento añadido o
    quitado, nombre cambiado, ciega que baja o formato cash —
    NO es subida de nivel.
    """
    try:
        old = json.loads(old_fingerprint)
        new = json.loads(public_fingerprint(event))
    except (TypeError, ValueError):
        return False
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    if old.get("type") != "snapshot" or new.get("type") != "snapshot":
        return False
    if old.get("format") != "torneo" or new.get("format") != "torneo":
        return False
    for field in ("variant", "boards", "special_hands"):
        if old.get(field) != new.get(field):
            return False
    old_seats = {row.get("seat"): row.get("name")
                 for row in old.get("seats") or []
                 if isinstance(row, dict)}
    new_seats = {row.get("seat"): row.get("name")
                 for row in new.get("seats") or []
                 if isinstance(row, dict)}
    if old_seats != new_seats:
        return False
    old_bb = _norm_amount(old.get("bb"))
    new_bb = _norm_amount(new.get("bb"))
    old_sb = _norm_amount(old.get("sb"))
    new_sb = _norm_amount(new.get("sb"))
    if old_bb is None or new_bb is None:
        return False
    if not new_bb > old_bb:
        return False
    if old_sb is not None and new_sb is not None \
            and not new_sb >= old_sb:
        return False
    return True


def snapshot_is_variant_promotion(old_fingerprint: str, event: dict) -> bool:
    """True si el snapshot es una PROMOCIÓN a doble board respecto
    a la huella pública ya aplicada: la mesa se declaró sencilla
    (PLO5/PLO6, 1 board) y el snapshot declara la misma base en
    _DB con 2 boards, con el mismo elenco y las mismas ciegas.

    Es la detección en juego (second_board): el tráfico demostró
    que la mesa es doble board y el alimentador re-emite el
    snapshot como _DB. No es discrepancia: el descriptor cambia
    SOLO en variant/boards (sencilla -> _DB), el elenco es el
    mismo (mismos asientos y nombres; los stacks no se comparan:
    cambian durante el juego) y la mano no se compara (el snapshot
    de promoción trae el bloque hand que reconstruye la mano en
    curso en la variante nueva).

    Cualquier otro cambio — otra variante, asiento añadido o
    quitado, nombre cambiado, ciegas distintas — NO es promoción.
    """
    try:
        old = json.loads(old_fingerprint)
        new = json.loads(public_fingerprint(event))
    except (TypeError, ValueError):
        return False
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    if old.get("type") != "snapshot" or new.get("type") != "snapshot":
        return False
    if (old.get("variant"), new.get("variant")) not in (
            ("PLO5", "PLO5_DB"), ("PLO6", "PLO6_DB")):
        return False
    if old.get("boards") != 1 or new.get("boards") != 2:
        return False
    for field in ("format", "sb", "bb", "special_hands"):
        if old.get(field) != new.get(field):
            return False
    old_seats = {row.get("seat"): row.get("name")
                 for row in old.get("seats") or []
                 if isinstance(row, dict)}
    new_seats = {row.get("seat"): row.get("name")
                 for row in new.get("seats") or []
                 if isinstance(row, dict)}
    return old_seats == new_seats


class StreamState:
    """Un flujo de la unión: una pantalla (session + source_screen)."""

    def __init__(self, session: str, source_screen: str) -> None:
        self.session = session
        self.source_screen = source_screen
        #: Asiento del «yo» de ESTA pantalla (su héroe), según su
        #: propio snapshot. None hasta que su snapshot lo declara.
        self.hero_seat: int | None = None
        self.last_seq = 0
        self.accepted = 0
        self.duplicates = 0
        #: Ordinal del siguiente dato público que este flujo va a
        #: reportar dentro de la mano en curso (la identidad del
        #: dato entre flujos, decisión 4 del módulo).
        self.public_index = 0
        self.hand_id = None
        #: Etiqueta de mano REZAGADA (ronda 6, 2026-12-05): el
        #: último hand_id viejo que este flujo nombró tras volver
        #: de una reconexión con su contador de mano reiniciado.
        #: Sus datos no nombran la mano canónica, pero SON de la
        #: mano en curso: la unión los re-etiqueta al entrar
        #: (``FeedHub._union_reescribir_rezago``) en vez de dejar
        #: que arrastren la mesa a la mano vieja.
        self.hand_id_rezagado = None
        #: El flujo rezagado ya «abrió» su mano vieja entre manos
        #: y espera la apertura canónica: cuando el hand_start
        #: canónico se aplique, su índice público avanza como si
        #: lo hubiera votado (su primer dato real cae en el slot
        #: que le toca, no en el del hand_start).
        self.esperando_apertura = False

    @property
    def key(self) -> str:
        return f"{self.session}@{self.source_screen}"

    def status(self) -> dict:
        return {
            "session": self.session,
            "source_screen": self.source_screen,
            "hero_seat": self.hero_seat,
            "last_seq": self.last_seq,
            "accepted": self.accepted,
            "duplicates": self.duplicates,
        }


class VoteSlot:
    """La votación de UN dato público de la mano.

    Guarda una versión por huella, con los flujos que la votaron.
    La versión aplicada (si la hay) es la que entró a la sesión de
    la mesa; las demás versiones son discrepancias.
    """

    def __init__(self, hand_id, index: int) -> None:
        self.hand_id = hand_id
        self.index = index
        #: Marca de tiempo de creación del slot (reloj monótono):
        #: el barrido de vencidos la usa para saber si un slot
        #: pendiente con ≥1 voto ya superó UNION_PENDING_TIMEOUT_S.
        #: El slot se crea con su primer voto, así que la creación
        #: es también la llegada del primer voto.
        self.created_at: float = time.monotonic()
        #: huella -> {"event": dict, "voters": [stream key, ...]}
        self.versions: dict[str, dict] = {}
        self.applied_fingerprint: str | None = None
        #: orden de llegada de las huellas (la primera manda en los
        #: empates sin mayoría posible).
        self.arrival: list[str] = []
        #: huellas ya anotadas como alarma (para no repetir la
        #: misma alarma cuando la votación se resuelve).
        self.alarmed_fingerprints: set = set()
        #: El receptor rechazó la versión ganadora con
        #: CARTAS_HEROE_AUSENTES (la acción es del héroe y sus
        #: cartas aún no llegaban): el slot queda DIFERIDO, no
        #: descartado — se aplica cuando las cartas aterricen
        #: (drenaje en hero_cards, avance o vencimiento).
        self.diferido_sin_cartas: bool = False
        #: La versión ganadora se está aplicando AHORA MISMO al
        #: estado canónico (la huella ya está marcada pero la
        #: sesión aún no refleja la acción). Mientras dure, el
        #: consejo para el asiento de ESA acción no puede salir:
        #: saldría calculado sobre el estado previo a la acción
        #: (la costura del FOLD rancio de las cartas tardías y
        #: del monto viejo del hallazgo A, ronda 2, 2026-12-05).
        self.aplicando: bool = False

    def add_vote(self, fingerprint: str, event: dict,
                 stream_key: str) -> dict:
        version = self.versions.get(fingerprint)
        if version is None:
            version = {"event": event, "voters": []}
            self.versions[fingerprint] = version
            self.arrival.append(fingerprint)
        if stream_key not in version["voters"]:
            version["voters"].append(stream_key)
        return version

    def majority_fingerprint(self, threshold: int = MAJORITY_VOTES):
        for fp in self.arrival:
            if len(self.versions[fp]["voters"]) >= threshold:
                return fp
        return None

    def age_seconds(self) -> float:
        """Edad del slot desde su primer voto, en segundos."""
        return time.monotonic() - self.created_at

    def is_expired(self, timeout: float = UNION_PENDING_TIMEOUT_S) -> bool:
        """True si el slot lleva pendiente más que el tope con ≥1
        voto: el barrido de vencidos debe resolverlo."""
        return self.applied_fingerprint is None and bool(self.versions) \
            and self.age_seconds() > timeout

    def status(self) -> dict:
        return {
            "hand_id": self.hand_id,
            "index": self.index,
            "applied": self.applied_fingerprint is not None,
            "diferido_sin_cartas": self.diferido_sin_cartas,
            "age_s": round(self.age_seconds(), 2),
            "versions": [
                {"voters": list(v["voters"]),
                 "applied": fp == self.applied_fingerprint}
                for fp, v in ((fp, self.versions[fp])
                              for fp in self.arrival)
            ],
        }


class UnionTableState:
    """El estado de la unión de UNA mesa (todos sus flujos)."""

    def __init__(self) -> None:
        self.streams: dict[str, StreamState] = {}
        #: Sesión y héroe de la PRIMERA pantalla: la sesión canónica
        #: con la que la unión habla con el receptor de siempre.
        #: La pantalla primaria es sesión + source_screen: dos
        #: pantallas del equipo pueden compartir la sesión (la
        #: misma mesa, dos héroes), así que la sesión sola no
        #: identifica a la primaria (un cambio de asiento solo lo
        #: declara la pantalla primaria misma).
        self.primary_session: str | None = None
        self.primary_source_screen: str | None = None
        self.primary_hero_seat: int | None = None
        #: Cartas privadas fusionadas, por asiento (la unión de lo
        #: que cada pantalla declaró de SU héroe).
        self.merged_cards: dict[int, list[str]] = {}
        #: Alarmas de discrepancia: VISIBLES en la foto del enchufe,
        #: nunca fusión silenciosa.
        self.alarms: deque = deque(maxlen=100)
        #: Votaciones de datos públicos de la mano en curso:
        #: (hand_id, ordinal) -> VoteSlot.
        self.slots: dict[tuple, VoteSlot] = {}
        #: Huella pública del último snapshot aplicado.
        self.snapshot_fingerprint: str | None = None
        #: ``last_seq`` del receptor cuando se aplicó el último
        #: snapshot canónico: un snapshot gemelo solo se reaplica
        #: si desde entonces no entró ningún dato público (si ya
        #: entraron, reaplicarlo rebobinaría la mano; en ese caso
        #: solo se fusionan las cartas privadas).
        self.last_snapshot_apply_seq = -1
        #: Último evento canónico aplicado (para el grabador).
        self.last_canonical_event: dict | None = None
        #: Aplicación canónica EN CURSO (ronda 2, 2026-12-05):
        #: el slot que se está aplicando y el hilo que lo aplica.
        #: Mientras dure, el estado de la sesión está a mitad de
        #: actualizar (p. ej. el turno ya saltó al héroe pero la
        #: subida aún no entra: el to_call que se lee es el de
        #: ANTES de la subida — el monto viejo del hallazgo A).
        #: Un lector del consejo de OTRO hilo no debe juzgar
        #: hasta que la aplicación aterrice; el hilo que aplica
        #: sí puede (su consejo del payload se calcula con la
        #: acción ya cometida, al final de la aplicación).
        self.aplicando_slot = None
        self.aplicando_hilo: int | None = None

    @property
    def active(self) -> bool:
        return bool(self.streams)

    def stream(self, session: str, source_screen: str) -> StreamState:
        key = f"{session}@{source_screen}"
        found = self.streams.get(key)
        if found is None:
            found = StreamState(session, source_screen)
            self.streams[key] = found
            if self.primary_session is None:
                self.primary_session = session
                self.primary_source_screen = source_screen
        return found

    def migrar_flujo(self, session: str, alias: str,
                     nueva: str) -> StreamState | None:
        """Re-clavea el flujo de ``alias`` a ``nueva`` dentro de
        la MISMA sesión (A-115, ronda 5): la identidad efectiva
        de la pantalla cambió a media sesión — fluía con su
        clave de dispositivo y el resolutor del servidor empezó
        a firmar sus eventos con su letra al aparecer (o cambiar)
        su asignación del panel — y sin migración la unión abría
        un flujo virgen con esa letra que rechazaba TODO lo que
        no fuera un snapshot con seq=1 (SESION_DISTINTA para el
        resto de la sesión: la pantalla quedaba muda).

        El flujo conserva su ``last_seq``, su héroe y sus votos:
        es la misma pantalla con otro nombre. Si el destino ya
        existe o el origen no, no se toca nada y se devuelve
        None (el camino de siempre decide)."""
        if not alias or alias == nueva:
            return None
        clave_vieja = f"{session}@{alias}"
        clave_nueva = f"{session}@{nueva}"
        if clave_nueva in self.streams:
            return None
        flujo = self.streams.pop(clave_vieja, None)
        if flujo is None:
            return None
        flujo.source_screen = nueva
        self.streams[clave_nueva] = flujo
        if self.primary_source_screen == alias:
            self.primary_source_screen = nueva
        return flujo

    def team_seats(self) -> list[int]:
        return sorted({s.hero_seat for s in self.streams.values()
                       if s.hero_seat is not None})

    def note_alarm(self, kind: str, detail: dict) -> dict:
        entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "kind": kind}
        entry.update(detail)
        self.alarms.append(entry)
        return entry

    def slot(self, hand_id, index: int) -> VoteSlot:
        key = (hand_id, index)
        found = self.slots.get(key)
        if found is None:
            found = VoteSlot(hand_id, index)
            self.slots[key] = found
        return found

    def reset_hand_votes(self) -> None:
        self.slots = {}
        for stream in self.streams.values():
            stream.public_index = 0
            stream.hand_id = None
            stream.esperando_apertura = False

    def status(self) -> dict:
        return {
            "active": self.active,
            "primary_session": self.primary_session,
            "primary_source_screen": self.primary_source_screen,
            "primary_hero_seat": self.primary_hero_seat,
            "streams": [s.status() for s in self.streams.values()],
            "team_seats": self.team_seats(),
            "merged_cards": {str(seat): list(cards)
                             for seat, cards
                             in sorted(self.merged_cards.items())},
            "alarms": list(self.alarms)[-25:],
            "alarm_count": len(self.alarms),
            "slots": [slot.status() for slot in self.slots.values()],
        }
