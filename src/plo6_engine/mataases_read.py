"""Lectura por rival y bloqueadores de Mata Ases (solo cálculo local).

El hueco que este módulo cierra (orden del Ingeniero, 2026-11-15
21:19): el estimador de ``mataases.py`` sabe QUÉ cartas están
muertas pero NO a qué rival pertenecen. Un as boca arriba «de
alguien» no es lo mismo que un as boca arriba del rival que te está
apostando: en el primer caso solo falta un as en el mazo; en el
segundo, ese rival ya trae la mitad de la calificación en la mano.

Lo que hay aquí, todo funciones puras sobre datos (sin estado, sin
mesa, sin red):

- :func:`shown_strength_index`: índice determinista [0, 1] de la
  fuerza que un rival YA muestra con sus cartas boca arriba.
- :func:`estimate_rival_qualify`: Monte Carlo de la probabilidad
  de que UN rival concreto califique al showdown, completando SU
  mano con la restricción de sus cartas mostradas (sus desconocidas
  —la oculta y las que le falten— salen del mazo remanente real,
  con todas las demás cartas conocidas muertas).
- :func:`read_rivals`: la lectura de todos los rivales a la vez,
  con las muertas cruzadas bien hechas (lo mostrado por cada rival
  es carta muerta para la estimación de los demás).
- :func:`live_card_report`: cuántos ases y cuántas cartas de cada
  rango quedan vivas en el mazo dado un conjunto de cartas
  conocidas — la materia prima de los bloqueadores.
- :func:`blocker_effect`: efecto estimado de las cartas del equipo
  sobre la P(calificar) de un rival genérico, con muestreo PAREADO:
  el mismo mundo muestreado se evalúa sin las cartas del equipo
  como muertas y con ellas muertas (solo se re-muestrean las cartas
  que colisionan), así la diferencia mide el bloqueo y no el ruido.

Definición de calificación: la operativa de ``mataases.py`` (par
de ases o mejor, con la mejor mano legal de 4–5 propias + ≤1
ayuda). Si las cartas mostradas de un rival ya contienen par de
ases, trío o dos pares, su calificación es SEGURA (probabilidad
1.0): su mano final incluye esas cartas propias sí o sí.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Mapping, Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .mataases import _best_from_parts

_RANK_ACE = 14


# ---------------------------------------------------------------------------
# Índice de fuerza mostrada (determinista)
# ---------------------------------------------------------------------------


def shown_guarantees_qualify(shown_cards: Sequence[CardLike]) -> bool:
    """¿Las cartas mostradas YA garantizan la calificación?

    La mano final del rival incluye todas sus cartas propias, así
    que si entre las mostradas ya hay par de ases, un trío o dos
    pares, su mejor mano legal califica con probabilidad 1.
    """
    shown = as_cards(tuple(shown_cards))
    counts = Counter(c.rank for c in shown)
    if counts.get(_RANK_ACE, 0) >= 2:
        return True
    if any(n >= 3 for n in counts.values()):
        return True
    pairs = sum(1 for n in counts.values() if n == 2)
    return pairs >= 2


def shown_strength_index(shown_cards: Sequence[CardLike]) -> float:
    """Índice [0, 1] de la fuerza que un rival ya muestra boca arriba.

    Es un RESUMEN determinista para ordenar rivales de un vistazo;
    la estimación seria es la Monte Carlo de
    :func:`estimate_rival_qualify`. La escala:

    - 1.00: par de ases ya mostrado (calificación segura).
    - 0.95: trío mostrado (calificación segura).
    - 0.90: dos pares mostrados (calificación segura).
    - 0.60: un as mostrado (la mitad del camino corto a calificar).
    - 0.50: un par mostrado, sin as (califica si liga el segundo
      par, el trío o el as que empareje… caminos reales pero no
      cortos).
    - 0.38: tres o más del mismo palo mostradas (proyecto de color:
      el color califica y se cierra con propias + una ayuda).
    - 0.28: dos cartas altas (Q o mejor) sin emparejar.
    - base: 0.10 + 0.10·(rango máximo − 2)/12 — basura con una
      carta alta vale un poco más que basura pelada.
    """
    shown = as_cards(tuple(shown_cards))
    if not shown:
        return 0.0
    counts = Counter(c.rank for c in shown)
    aces = counts.get(_RANK_ACE, 0)
    if aces >= 2:
        return 1.00
    if any(n >= 3 for n in counts.values()):
        return 0.95
    pairs = sum(1 for n in counts.values() if n == 2)
    if pairs >= 2:
        return 0.90
    if aces == 1:
        return 0.60
    if pairs == 1:
        return 0.50
    suits = Counter(c.suit for c in shown)
    if max(suits.values()) >= 3:
        return 0.38
    high = sum(1 for c in shown if c.rank >= 12)
    if high >= 2:
        return 0.28
    return 0.10 + 0.10 * (max(c.rank for c in shown) - 2) / 12.0


# ---------------------------------------------------------------------------
# Estimación por rival: P(calificar) con sus mostradas como restricción
# ---------------------------------------------------------------------------


def estimate_rival_qualify(
    shown_cards: Sequence[CardLike],
    *,
    community: Sequence[CardLike] = (),
    known_dead: Sequence[CardLike] = (),
    simulations: int = 1000,
    seed: int | None = None,
) -> dict:
    """P(que ESTE rival califique al showdown) dado lo que muestra.

    ``shown_cards``: las cartas propias CONOCIDAS del rival (sus
    boca arriba; 1 a 5). El resto de su mano (su oculta y las
    cartas que aún le falten por recibir) se muestrea del mazo
    remanente. ``community``: las 3 ayudas si ya se revelaron, o
    vacío (se muestrean). ``known_dead``: TODAS las demás cartas
    conocidas fuera del mazo (las propias del héroe, las mostradas
    de los otros rivales, las de los socios, las de los retirados):
    todo lo conocido que no es de este rival ni de las ayudas.

    Devuelve el dict con ``prob_qualify``, el índice de fuerza
    mostrada, el flag de calificación segura y los metadatos de la
    corrida. Con semilla fija es reproducible.
    """
    shown = as_cards(tuple(shown_cards))
    if not 1 <= len(shown) <= 5:
        raise InvalidCardError(
            f"las cartas mostradas del rival deben ser 1 a 5; "
            f"recibidas: {len(shown)}"
        )
    comm = as_cards(tuple(community))
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    dead = as_cards(tuple(known_dead))
    ensure_no_duplicates(
        shown + comm + dead,
        "cartas conocidas (mostradas del rival + comunitarias + muertas)",
    )
    if simulations < 1:
        raise InvalidCardError(
            f"simulations debe ser >= 1; recibido: {simulations}"
        )

    guaranteed = shown_guarantees_qualify(shown)
    index = shown_strength_index(shown)

    used = set(shown + comm + dead)
    remaining: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in FULL_DECK if c not in used
    ]
    rival_need = 5 - len(shown)
    comm_need = 3 - len(comm)
    if rival_need + comm_need > len(remaining):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan "
            f"{rival_need + comm_need} (completar al rival + ayudas) "
            f"y quedan {len(remaining)}."
        )

    shown_ints = [c.treys_int for c in shown]
    comm_ints = [c.treys_int for c in comm]
    rng = random.Random(seed)
    qualify_count = 0
    for _ in range(simulations):
        deck = remaining[:]
        rng.shuffle(deck)
        drawn = deck[:rival_need]
        rival_own = shown + tuple(c for c, _ in drawn)
        # Atajo exacto: si las 5 propias ya contienen par de ases,
        # trío o dos pares, la calificación es segura sin evaluar
        # (la mejor mano legal nunca cae por debajo de eso).
        if shown_guarantees_qualify(rival_own):
            qualify_count += 1
            continue
        rival_ints = shown_ints + [i for _, i in drawn]
        if comm_need:
            comm_drawn = deck[rival_need : rival_need + comm_need]
            sim_comm = comm + tuple(c for c, _ in comm_drawn)
            sim_comm_ints = comm_ints + [i for _, i in comm_drawn]
        else:
            sim_comm = comm
            sim_comm_ints = comm_ints
        best = _best_from_parts(rival_own, rival_ints, sim_comm, sim_comm_ints)
        if best.qualifying:
            qualify_count += 1

    return {
        "prob_qualify": qualify_count / simulations,
        "shown_strength_index": index,
        "guaranteed_qualify": guaranteed,
        "shown_cards": len(shown),
        "community_known": len(comm) == 3,
        "simulations": simulations,
        "seed": seed,
    }


def read_rivals(
    rivals_shown: Mapping[int, Sequence[CardLike]],
    *,
    community: Sequence[CardLike] = (),
    extra_dead: Sequence[CardLike] = (),
    simulations: int = 1000,
    seed: int | None = None,
) -> dict[int, dict]:
    """La lectura de todos los rivales, con las muertas cruzadas.

    ``rivals_shown``: asiento -> cartas boca arriba de ese rival.
    ``extra_dead``: las demás cartas conocidas que no son de ningún
    rival leído (las propias del héroe, las de los socios, las
    mostradas de jugadores ya fuera de la lectura). Para estimar a
    cada rival, lo mostrado por TODOS los demás entra como muerta
    en su estimación: la atribución es exacta, no un bulto.

    Las semillas por rival se derivan determinísticamente de la
    semilla madre en orden de asiento.
    """
    comm = as_cards(tuple(community))
    extra = as_cards(tuple(extra_dead))
    shown_by_seat: dict[int, tuple[Card, ...]] = {
        int(seat): as_cards(tuple(cards))
        for seat, cards in sorted(rivals_shown.items())
    }
    all_shown = tuple(c for cards in shown_by_seat.values() for c in cards)
    ensure_no_duplicates(
        all_shown + comm + extra,
        "cartas conocidas (mostradas de rivales + comunitarias + muertas)",
    )
    rng = random.Random(seed)
    out: dict[int, dict] = {}
    for seat, shown in shown_by_seat.items():
        others_shown = tuple(
            c
            for other, cards in shown_by_seat.items()
            if other != seat
            for c in cards
        )
        out[seat] = estimate_rival_qualify(
            shown,
            community=comm,
            known_dead=extra + others_shown,
            simulations=simulations,
            seed=rng.randrange(2**31) if seed is not None else None,
        )
    return out


# ---------------------------------------------------------------------------
# Bloqueadores: cartas vivas y efecto del equipo sobre la calificación rival
# ---------------------------------------------------------------------------


def live_card_report(known_cards: Sequence[CardLike]) -> dict:
    """Cuántas cartas de cada rango quedan vivas tras las conocidas.

    La materia prima del bloqueo: para calificar, un rival necesita
    sobre todo ASES (el par de ases es el camino corto) y cartas
    que emparejen las suyas o entre sí (dos pares, trío). Este
    reporte cuenta, dado TODO lo conocido (propias del equipo,
    ayudas, mostradas ajenas), cuántos ases quedan en el mazo y
    cuántas copias de cada rango quedan vivas.
    """
    known = as_cards(tuple(known_cards))
    ensure_no_duplicates(known, "cartas conocidas")
    counts = Counter(c.rank for c in known)
    live_by_rank = {rank: 4 - counts.get(rank, 0) for rank in range(2, 15)}
    return {
        "known_count": len(known),
        "aces_live": live_by_rank[_RANK_ACE],
        "aces_known": counts.get(_RANK_ACE, 0),
        "live_by_rank": live_by_rank,
        "ranks_fully_dead": sorted(r for r, n in live_by_rank.items() if n == 0),
        "total_live": 52 - len(known),
    }


def blocker_effect(
    team_cards: Sequence[CardLike],
    *,
    base_dead: Sequence[CardLike] = (),
    community: Sequence[CardLike] = (),
    simulations: int = 2000,
    seed: int | None = None,
) -> dict:
    """Efecto de las cartas del equipo sobre la P(calificar) rival.

    Pregunta: ¿cuánto baja la probabilidad de que un rival
    genérico (sin cartas mostradas: su mano sale entera del mazo)
    califique, por el hecho de que las cartas del equipo estén
    fuera del mazo?

    Muestreo PAREADO: en cada simulación se reparte un mundo (las
    5 del rival + las ayudas que falten) desde el mazo SIN las
    cartas del equipo muertas — el brazo «sin bloqueo» — y el brazo
    «con bloqueo» evalúa el MISMO mundo con las cartas del equipo
    declaradas muertas: toda carta muestreada que sea del equipo
    se sustituye por otra muestreada del resto del mazo (sin
    repetir y sin cartas del equipo). Así ambos brazos comparten
    el mundo salvo exactamente en las cartas bloqueadas, y la
    diferencia mide el bloqueo, no el ruido de muestreo.

    ``base_dead``: cartas conocidas muertas en AMBOS brazos (las
    ayudas ya reveladas van en ``community``; aquí van p. ej. las
    mostradas de terceros). ``delta`` = P(sin) − P(con): lo que el
    equipo le quita al rival genérico.
    """
    team = as_cards(tuple(team_cards))
    base = as_cards(tuple(base_dead))
    comm = as_cards(tuple(community))
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    ensure_no_duplicates(
        team + base + comm,
        "cartas conocidas (equipo + muertas base + comunitarias)",
    )
    if simulations < 1:
        raise InvalidCardError(
            f"simulations debe ser >= 1; recibido: {simulations}"
        )

    team_set = set(team)
    comm_need = 3 - len(comm)
    # Mazo del brazo «sin bloqueo»: fuera solo lo base y las ayudas.
    deck_without: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in FULL_DECK if c not in set(base + comm)
    ]
    need = 5 + comm_need
    if need > len(deck_without):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan "
            f"{need} y quedan {len(deck_without)}."
        )
    comm_ints = [c.treys_int for c in comm]
    rng = random.Random(seed)
    qualify_without = 0
    qualify_with = 0
    for _ in range(simulations):
        deck = deck_without[:]
        rng.shuffle(deck)
        drawn = deck[:need]
        spare = deck[need:]
        rival_cards = tuple(c for c, _ in drawn[:5])
        rival_ints = [i for _, i in drawn[:5]]
        if comm_need:
            sim_comm = comm + tuple(c for c, _ in drawn[5:])
            sim_comm_ints = comm_ints + [i for _, i in drawn[5:]]
        else:
            sim_comm = comm
            sim_comm_ints = comm_ints
        if shown_guarantees_qualify(rival_cards):
            qualify_without += 1
        else:
            best = _best_from_parts(
                rival_cards, rival_ints, sim_comm, sim_comm_ints
            )
            if best.qualifying:
                qualify_without += 1

        # Brazo «con bloqueo»: las cartas del equipo están muertas;
        # las muestreadas que colisionan se re-muestrean del resto.
        blocked_rival: list[tuple[Card, int]] = []
        blocked_comm: list[tuple[Card, int]] = []
        spare_idx = 0

        def redraw(pair: tuple[Card, int]) -> tuple[Card, int]:
            nonlocal spare_idx
            while spare_idx < len(spare) and spare[spare_idx][0] in team_set:
                spare_idx += 1
            if spare_idx >= len(spare):
                raise InvalidCardError(
                    "mazo insuficiente para re-muestrear las cartas "
                    "bloqueadas por el equipo"
                )
            out = spare[spare_idx]
            spare_idx += 1
            return out

        for pair in drawn[:5]:
            blocked_rival.append(redraw(pair) if pair[0] in team_set else pair)
        for pair in drawn[5:]:
            blocked_comm.append(redraw(pair) if pair[0] in team_set else pair)
        rival_cards_b = tuple(c for c, _ in blocked_rival)
        rival_ints_b = [i for _, i in blocked_rival]
        if comm_need:
            sim_comm_b = comm + tuple(c for c, _ in blocked_comm)
            sim_comm_ints_b = comm_ints + [i for _, i in blocked_comm]
        else:
            sim_comm_b = comm
            sim_comm_ints_b = comm_ints
        if shown_guarantees_qualify(rival_cards_b):
            qualify_with += 1
        else:
            best_b = _best_from_parts(
                rival_cards_b, rival_ints_b, sim_comm_b, sim_comm_ints_b
            )
            if best_b.qualifying:
                qualify_with += 1

    p_without = qualify_without / simulations
    p_with = qualify_with / simulations
    report_without = live_card_report(base + comm)
    report_with = live_card_report(base + comm + team)
    return {
        "prob_qualify_without": p_without,
        "prob_qualify_with": p_with,
        "delta": p_without - p_with,
        "aces_live_without": report_without["aces_live"],
        "aces_live_with": report_with["aces_live"],
        "team_cards": len(team),
        "simulations": simulations,
        "seed": seed,
    }
