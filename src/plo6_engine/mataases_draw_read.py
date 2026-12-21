"""Lectura de PROYECTOS por rival de Mata Ases («a qué va»).

Principio rector dictado por el Ingeniero (2026-11-16 02:04):
para ganar fichas hay que saber leer QUÉ PUEDE TENER el rival y
A QUÉ VA, y hay que darle esa habilidad al cerebro. La primera
mitad («qué puede tener») es ``mataases_read``: la P(calificar)
de cada rival desde SUS cartas mostradas. Esta es la segunda
mitad: dado lo que un rival MUESTRA, ¿a qué proyecto va?

Lo que hay aquí, todo cálculo local sobre datos:

- :func:`live_draw_outs`: las salidas vivas EXACTAS (deterministas,
  sin azar) de los caminos de proyecto de un rival — color,
  escalera y emparejar — contadas contra el mazo no visto real
  (mostradas + ayudas + muertas conocidas fuera). Si dos salidas
  del color están muertas y conocidas, el conteo lo descuenta:
  es aritmética de mazo, no una estimación.
- :func:`estimate_rival_draws`: Monte Carlo de la mano final de
  UN rival concreto completando su mano desde sus mostradas, con
  las muertas cruzadas exactas: P(termina con color), P(termina
  con escalera), P(dos pares o mejor), P(full o mejor) y
  P(califica), más el PROYECTO PRINCIPAL del rival (el camino
  vivo de mayor probabilidad × fuerza declarada).
- :func:`read_rivals_draws`: la lectura de proyectos de todos
  los rivales a la vez, con la atribución cruzada de
  ``mataases_read`` (lo mostrado por cada rival es muerta exacta
  para los demás).
- La CANDIDATA de calle final (:func:`apply_draw_read_candidate`,
  conmutable y APAGADA por defecto): al decidir un pago contra
  quien apostó, mira la ÚLTIMA carta que se le reveló al
  apostador: si esa carta COMPLETA su proyecto principal visible
  (la probabilidad de su familia salta a casi seguro y la carta
  era una de sus salidas), el pago se endurece; si la carta deja
  SIN completar todos sus proyectos vivos (ninguna familia viva
  queda por encima del tope declarado: lo que le quede depende
  solo de su oculta), el pago se afloja en un margen declarado.
  Es una señal DISTINTA de la equity condicionada del v3
  (interruptor A): aquella condiciona por las mostradas y la
  supervivencia en general; esta mira QUÉ carta acaba de llegar
  contra SU proyecto concreto. Si ambas firman algún día, la
  combinación se medirá aparte.

Definiciones exactas de las probabilidades Monte Carlo (la mano
final es la mejor mano legal del rival: 4–5 propias + ≤1 ayuda,
con el evaluador del juego):

- ``prob_flush``: P(su mejor mano es exactamente color, clase 4).
- ``prob_straight``: P(su mejor mano es exactamente escalera,
  clase 5).
- ``prob_flush_or_better``: P(mejor mano de clase ≤ 4) — el
  proyecto de color «llegó» (color o algo mejor).
- ``prob_straight_or_better``: P(mejor mano de clase ≤ 5).
- ``prob_two_pair_or_better``: P(mejor mano de clase ≤ 7).
- ``prob_full_or_better``: P(mejor mano de clase ≤ 3).
- ``prob_qualify``: P(la mejor mano califica: clase ≤ 7 o par
  de ases), la misma definición operativa de ``mataases.py``.

Todo es cálculo local: no se conecta a ninguna sala.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Collection, Mapping, Sequence

from .brain import Action, Decision
from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .mataases import _best_from_parts
from .mataases_brain import MataasesBrainPolicy, MataasesDecisionState
from .semillas import semilla_desde_vista

# Clases de treys: 0 real, 1 escalera de color, 2 póker, 3 full,
# 4 color, 5 escalera, 6 trío, 7 dos pares, 8 un par, 9 carta alta.
_CLASS_FULL_OR_BETTER = 3
_CLASS_FLUSH = 4
_CLASS_STRAIGHT = 5
_CLASS_TWO_PAIR_OR_BETTER = 7

#: Ventanas de escalera (conjuntos de 5 rangos): de la rueda
#: (A-2-3-4-5) a la alta (T-J-Q-K-A).
_STRAIGHT_WINDOWS: tuple[frozenset[int], ...] = tuple(
    frozenset(range(low, low + 5)) for low in range(2, 11)
) + (frozenset({14, 2, 3, 4, 5}),)

#: Pesos de fuerza declarados del proyecto principal: el color es
#: el proyecto «alto» por excelencia; la escalera vale casi lo
#: mismo; el camino de emparejar (dos pares o mejor) es el camino
#: común y más débil, pesa la mitad y pico.
_MAIN_DRAW_WEIGHTS = {"color": 1.00, "escalera": 0.95, "mejora": 0.55}


# ---------------------------------------------------------------------------
# Salidas vivas exactas (deterministas)
# ---------------------------------------------------------------------------


def _unseen_cards(
    shown: tuple[Card, ...],
    comm: tuple[Card, ...],
    dead: tuple[Card, ...],
) -> list[Card]:
    used = set(shown + comm + dead)
    return [c for c in FULL_DECK if c not in used]


def live_draw_outs(
    shown_cards: Sequence[CardLike],
    *,
    community: Sequence[CardLike] = (),
    known_dead: Sequence[CardLike] = (),
) -> dict:
    """Salidas vivas EXACTAS de los proyectos de un rival.

    ``shown_cards``: las cartas propias CONOCIDAS del rival (sus
    boca arriba). ``community``: las 3 ayudas si ya se revelaron.
    ``known_dead``: todas las demás cartas conocidas fuera del
    mazo (propias del héroe, mostradas de otros, del equipo). Las
    cartas que le faltan al rival (su oculta y las por venir) son
    ``unknown_slots = 5 - len(shown)`` y saldrán del mazo no visto.

    Los caminos, evaluados de forma independiente (declarado):

    - **color**: para el palo con más cartas propias del rival,
      ``have = propias_del_palo + min(1, ayudas_del_palo)`` (la
      mano legal usa a lo sumo UNA ayuda); ``need = 5 - have``.
      Si ``need == 0`` el color ya está disponible (``made``); si
      ``1 <= need <= unknown_slots`` el proyecto está vivo y sus
      salidas son las cartas no vistas de ese palo (cada una es
      una carta que necesita cazar).
    - **escalera**: para cada ventana de 5 rangos, los rangos que
      le faltan entre sus propias; UNA ayuda puede cubrir a lo
      sumo un rango faltante (si ese rango está entre las
      ayudas). Se elige la ventana de menor ``need`` (empate: más
      salidas). Salidas: las cartas no vistas de los rangos que
      faltan.
    - **emparejar**: cartas no vistas cuyo rango coincide con
      alguna carta mostrada del rival o con alguna ayuda (ligar
      ese rango crea al menos un par en alguna combinación
      legal: emparejar una propia, o emparejar la ayuda usada).

    Devuelve el dict con los tres caminos, el conteo de no vistas
    y los slots desconocidos. Sin azar: dos llamadas con los
    mismos datos dan el mismo resultado.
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
    unseen = _unseen_cards(shown, comm, dead)
    unseen_by_suit: Counter = Counter(c.suit for c in unseen)
    unseen_by_rank: Counter = Counter(c.rank for c in unseen)
    unknown_slots = 5 - len(shown)

    # --- camino de color -------------------------------------------------
    own_suits = Counter(c.suit for c in shown)
    comm_suits = Counter(c.suit for c in comm)
    flush: dict = {
        "suit": None,
        "own": 0,
        "ayuda": 0,
        "need": None,
        "made": False,
        "live": False,
        "outs": 0,
        "out_cards": [],
    }
    best_flush: dict | None = None
    for suit in ("s", "h", "d", "c"):
        own_s = own_suits.get(suit, 0)
        if own_s == 0:
            continue
        ayuda_s = min(1, comm_suits.get(suit, 0))
        need = 5 - (own_s + ayuda_s)
        outs_cards = [c for c in unseen if c.suit == suit]
        cand = {
            "suit": suit,
            "own": own_s,
            "ayuda": ayuda_s,
            "need": need,
            "made": need == 0,
            "live": 1 <= need <= unknown_slots,
            "outs": len(outs_cards) if 1 <= need <= unknown_slots else 0,
            "out_cards": outs_cards if 1 <= need <= unknown_slots else [],
        }
        if best_flush is None or (own_s, cand["outs"]) > (
            best_flush["own"],
            best_flush["outs"],
        ):
            best_flush = cand
    if best_flush is not None:
        flush = best_flush

    # --- camino de escalera ----------------------------------------------
    own_ranks = {c.rank for c in shown}
    comm_ranks = {c.rank for c in comm}
    straight: dict = {
        "window": None,
        "need_ranks": [],
        "need": None,
        "made": False,
        "live": False,
        "outs": 0,
        "out_cards": [],
    }
    best_straight: dict | None = None
    for window in _STRAIGHT_WINDOWS:
        missing = sorted(window - own_ranks)
        covered = [r for r in missing if r in comm_ranks]
        # Si una ayuda cubre un rango, ese rango ya no hay que
        # cazarlo: la ayuda entra en la combinación por él.
        need_ranks = (
            [r for r in missing if r != covered[0]] if covered else missing
        )
        need = len(need_ranks)
        outs_cards = [c for c in unseen if c.rank in set(need_ranks)]
        cand = {
            "window": sorted(window),
            "need_ranks": need_ranks,
            "need": need,
            "made": need == 0,
            "live": 1 <= need <= unknown_slots,
            "outs": len(outs_cards) if 1 <= need <= unknown_slots else 0,
            "out_cards": outs_cards if 1 <= need <= unknown_slots else [],
        }
        if (
            best_straight is None
            or cand["need"] < best_straight["need"]
            or (
                cand["need"] == best_straight["need"]
                and cand["outs"] > best_straight["outs"]
            )
        ):
            best_straight = cand
    if best_straight is not None:
        straight = best_straight

    # --- camino de emparejar ----------------------------------------------
    pair_ranks = own_ranks | comm_ranks
    pairing_cards = [c for c in unseen if c.rank in pair_ranks]
    pairing = {
        "ranks": sorted(pair_ranks),
        "outs": len(pairing_cards),
        "out_cards": pairing_cards,
    }

    return {
        "unknown_slots": unknown_slots,
        "unseen_count": len(unseen),
        "flush": flush,
        "straight": straight,
        "pairing": pairing,
    }


# ---------------------------------------------------------------------------
# Monte Carlo de proyectos de UN rival
# ---------------------------------------------------------------------------


def estimate_rival_draws(
    shown_cards: Sequence[CardLike],
    *,
    community: Sequence[CardLike] = (),
    known_dead: Sequence[CardLike] = (),
    simulations: int = 1000,
    seed: int | None = None,
) -> dict:
    """A qué va ESTE rival: distribución de su mano final.

    Completa la mano del rival desde sus cartas mostradas (el
    resto —su oculta y las que le falten— sale del mazo remanente
    real, con todas las demás cartas conocidas muertas) y clasifica
    su mejor mano legal en cada mundo sorteado. Devuelve las
    probabilidades del docstring del módulo, las salidas vivas
    exactas de :func:`live_draw_outs` y el PROYECTO PRINCIPAL:

    - Candidatos: ``color`` (si su camino de color está vivo),
      ``escalera`` (si su ventana está viva) y ``mejora`` (el
      camino de dos pares o mejor, siempre candidato).
    - Puntaje = probabilidad acumulada de la familia × peso de
      fuerza declarado (``_MAIN_DRAW_WEIGHTS``). El proyecto
      principal es el de mayor puntaje si supera el piso
      ``main_draw_floor``; si ninguno lo supera, el rival no trae
      proyecto legible (``main_draw`` es None): va a la nada o ya
      la tiene hecha sin proyecto de por medio.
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

    outs = live_draw_outs(shown, community=comm, known_dead=dead)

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
    n_flush = 0
    n_straight = 0
    n_flush_or_better = 0
    n_straight_or_better = 0
    n_two_pair_or_better = 0
    n_full_or_better = 0
    n_qualify = 0
    for _ in range(simulations):
        deck = remaining[:]
        rng.shuffle(deck)
        drawn = deck[:rival_need]
        rival_own = shown + tuple(c for c, _ in drawn)
        rival_ints = shown_ints + [i for _, i in drawn]
        if comm_need:
            comm_drawn = deck[rival_need : rival_need + comm_need]
            sim_comm = comm + tuple(c for c, _ in comm_drawn)
            sim_comm_ints = comm_ints + [i for _, i in comm_drawn]
        else:
            sim_comm = comm
            sim_comm_ints = comm_ints
        best = _best_from_parts(rival_own, rival_ints, sim_comm, sim_comm_ints)
        cls = best.rank_class
        if cls == _CLASS_FLUSH:
            n_flush += 1
        if cls == _CLASS_STRAIGHT:
            n_straight += 1
        if cls <= _CLASS_FLUSH:
            n_flush_or_better += 1
        if cls <= _CLASS_STRAIGHT:
            n_straight_or_better += 1
        if cls <= _CLASS_TWO_PAIR_OR_BETTER:
            n_two_pair_or_better += 1
        if cls <= _CLASS_FULL_OR_BETTER:
            n_full_or_better += 1
        if best.qualifying:
            n_qualify += 1

    s = float(simulations)
    probs = {
        "prob_flush": n_flush / s,
        "prob_straight": n_straight / s,
        "prob_flush_or_better": n_flush_or_better / s,
        "prob_straight_or_better": n_straight_or_better / s,
        "prob_two_pair_or_better": n_two_pair_or_better / s,
        "prob_full_or_better": n_full_or_better / s,
        "prob_qualify": n_qualify / s,
    }

    # Probabilidad de CADA CAMINO (no acumuladas cruzadas): el
    # camino de color paga con color o mejor; el de escalera, con
    # escalera exacta (la acumulada ≤5 incluiría los colores y
    # un proyecto de color puro se leería como «escalera»); el de
    # mejora es por definición acumulada (dos pares o mejor).
    family_prob = {
        "color": probs["prob_flush_or_better"],
        "escalera": probs["prob_straight"],
        "mejora": probs["prob_two_pair_or_better"],
    }
    family_outs = {
        "color": outs["flush"],
        "escalera": outs["straight"],
        "mejora": outs["pairing"],
    }
    # Si un camino ya está HECHO con lo que se le ve (color o
    # escalera disponibles en alguna combinación legal), el rival
    # no «va» a ese proyecto: ya lo tiene. No hay proyecto
    # principal que leer; se reporta en ``made_hand``.
    made_hand = {
        "flush": bool(outs["flush"]["made"]),
        "straight": bool(outs["straight"]["made"]),
    }
    main_draw: dict | None = None
    if not (made_hand["flush"] or made_hand["straight"]):
        best_score = 0.0
        for kind in ("color", "escalera", "mejora"):
            path = family_outs[kind]
            if kind in ("color", "escalera") and not path["live"]:
                continue  # camino muerto: no es proyecto
            score = family_prob[kind] * _MAIN_DRAW_WEIGHTS[kind]
            if score > best_score:
                best_score = score
                main_draw = {
                    "kind": kind,
                    "score": score,
                    "family_prob": family_prob[kind],
                    "outs": path["outs"],
                    "out_cards": [str(c) for c in path["out_cards"]],
                }
        if main_draw is not None and best_score < 0.08:
            main_draw = None

    return {
        **probs,
        "outs": outs,
        "main_draw": main_draw,
        "made_hand": made_hand,
        "shown_cards": len(shown),
        "community_known": len(comm) == 3,
        "simulations": simulations,
        "seed": seed,
    }


def read_rivals_draws(
    rivals_shown: Mapping[int, Sequence[CardLike]],
    *,
    community: Sequence[CardLike] = (),
    extra_dead: Sequence[CardLike] = (),
    simulations: int = 1000,
    seed: int | None = None,
) -> dict[int, dict]:
    """La lectura de proyectos de todos los rivales, muertas cruzadas.

    ``rivals_shown``: asiento -> cartas boca arriba de ese rival.
    ``extra_dead``: las demás cartas conocidas que no son de
    ningún rival leído (las propias del héroe, las de los socios).
    Para estimar a cada rival, lo mostrado por TODOS los demás
    entra como muerta exacta en su estimación — la misma
    atribución cruzada de ``mataases_read.read_rivals``. Las
    semillas por rival se derivan de la semilla madre en orden de
    asiento.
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
        out[seat] = estimate_rival_draws(
            shown,
            community=comm,
            known_dead=extra + others_shown,
            simulations=simulations,
            seed=rng.randrange(2**31) if seed is not None else None,
        )
    return out



# ---------------------------------------------------------------------------
# La candidata de calle final: la carta que llega, ¿completa o quema?
# ---------------------------------------------------------------------------

#: Probabilidad acumulada de una familia para contarla «viva»
#: antes de la carta (las tres familias se evalúan así al juzgar
#: si la carta quemó TODO lo que el apostador traía vivo).
_FAMILY_LIVE_BEFORE = 0.10

def _family_prob(read: Mapping, kind: str) -> float:
    """La probabilidad del CAMINO de una familia en una lectura:
    color -> color o mejor; escalera -> escalera exacta; mejora
    -> dos pares o mejor (la misma definición con la que se elige
    el proyecto principal en :func:`estimate_rival_draws`)."""
    if kind == "color":
        return float(read["prob_flush_or_better"])
    if kind == "escalera":
        return float(read["prob_straight"])
    return float(read["prob_two_pair_or_better"])


@dataclass(frozen=True)
class DrawReadConfig:
    """Interruptor y márgenes declarados de la candidata.

    - ``enabled``: apagada por defecto; apagada, la candidata es
      la identidad exacta (devuelve el mismo objeto decisión).
    - ``simulations``: simulaciones Monte Carlo de cada lectura
      (antes/después de la carta) dentro de la candidata.
    - ``complete_threshold``: tras la carta, la probabilidad
      acumulada de la familia del proyecto principal debe llegar
      a este nivel (y la carta ser una de sus salidas) para
      declarar el proyecto COMPLETADO.
    - ``burn_family_cap``: tras la carta, TODAS las familias que
      estaban vivas deben quedar en o por debajo de este nivel
      para declarar el proyecto QUEMADO (lo que le quede al
      apostador cuelga solo de su carta oculta).
    - ``harden_margin``: puntos de equity extra exigidos al pago
      cuando el proyecto del apostador se completó.
    - ``soften_margin``: puntos de equity de alivio al pago
      cuando la carta quemó todos sus proyectos vivos.
    """

    enabled: bool = False
    simulations: int = 300
    complete_threshold: float = 0.80
    burn_family_cap: float = 0.35
    harden_margin: float = 0.06
    soften_margin: float = 0.03


def classify_arrival(
    *,
    shown_before: Sequence[CardLike],
    shown_after: Sequence[CardLike],
    community: Sequence[CardLike],
    dead_before: Sequence[CardLike] = (),
    dead_after: Sequence[CardLike] = (),
    config: DrawReadConfig,
    seed: int = 0,
) -> dict:
    """Clasifica la última carta revelada de un rival: ¿completó
    su proyecto principal visible, lo quemó, o es neutra?

    ``shown_before`` / ``shown_after``: sus cartas boca arriba
    ANTES de la última carta (foto de la calle anterior) y
    DESPUÉS (foto de la calle final). La carta recién revelada es
    la diferencia de conjuntos: con la mecánica del juego es
    exactamente una (la nueva si fue arriba, o la oculta que se
    volteó si la nueva fue abajo); si la diferencia no es una
    sola carta, la señal es ``"unknown"`` y la candidata no toca
    nada (declarado: sin foto limpia no hay lectura).

    - ``"completed"``: el proyecto principal (antes) estaba vivo,
      la carta llegada ES una de sus salidas vivas y la
      probabilidad acumulada de su familia tras la carta llega al
      umbral declarado.
    - ``"burned"``: el proyecto principal estaba vivo, la carta
      NO es una de sus salidas y TODAS las familias que estaban
      vivas quedan tras la carta en o por debajo del tope
      declarado.
    - ``"neutral"`` / ``"no_draw"`` / ``"unknown"``: sin efecto.
    """
    before = as_cards(tuple(shown_before))
    after = as_cards(tuple(shown_after))
    comm = as_cards(tuple(community))
    newly = [c for c in after if c not in set(before)]
    if len(newly) != 1 or len(after) != len(before) + 1:
        return {
            "signal": "unknown",
            "reason": "la diferencia de fotos no es exactamente "
            "una carta revelada",
            "new_card": None,
        }
    new_card = newly[0]
    read_before = estimate_rival_draws(
        before,
        community=comm,
        known_dead=as_cards(tuple(dead_before)),
        simulations=config.simulations,
        seed=seed,
    )
    main = read_before["main_draw"]
    if main is None:
        return {
            "signal": "no_draw",
            "reason": "el apostador no traía proyecto principal "
            "legible antes de la carta",
            "new_card": str(new_card),
            "read_before": read_before,
        }
    read_after = estimate_rival_draws(
        after,
        community=comm,
        known_dead=as_cards(tuple(dead_after)),
        simulations=config.simulations,
        seed=seed + 1,
    )
    kind = main["kind"]
    family_after = _family_prob(read_after, kind)
    out_cards_after_before = {str(c) for c in main["out_cards"]}
    hit_out = str(new_card) in out_cards_after_before

    if hit_out and family_after >= config.complete_threshold:
        signal = "completed"
    else:
        families = ("color", "escalera", "mejora")
        live_before = {
            k: _family_prob(read_before, k) >= _FAMILY_LIVE_BEFORE
            for k in families
        }
        burned = (not hit_out) and all(
            _family_prob(read_after, k) <= config.burn_family_cap
            for k, was_live in live_before.items()
            if was_live
        )
        signal = "burned" if burned else "neutral"
    return {
        "signal": signal,
        "new_card": str(new_card),
        "main_kind": kind,
        "main_family_prob_before": main["family_prob"],
        "main_family_prob_after": family_after,
        "hit_out": hit_out,
        "read_before": read_before,
        "read_after": read_after,
    }


def apply_draw_read_candidate(
    decision: Decision,
    state: MataasesDecisionState,
    *,
    config: DrawReadConfig,
    bettor: Mapping | None,
    seed: int = 0,
) -> Decision:
    """Aplica (o no) la lectura de proyectos a UNA decisión.

    Solo actúa en el spot exacto para el que fue pensada
    (declarado; fuera de él devuelve la decisión intacta):

    - candidata encendida y hay contexto del apostador;
    - calle final (el héroe ya tiene sus 5 cartas y las ayudas
      están reveladas);
    - hay algo que pagar (``to_call > 0``) y la decisión base es
      CALL o FOLD (jamás toca subidas ni all-ins);
    - la mano del héroe NO está muerta (sin calificación posible
      no hay pago que discutir: la capa de equipo ya lo retira).

    ``bettor``: dict con ``seat``, ``shown_before``,
    ``shown_after``, ``community``, ``dead_before`` y
    ``dead_after`` del ÚLTIMO SUBIDOR de la calle final (el
    apostador contra el que se decide). Sin apostador
    identificable no hay lectura y no se toca nada.

    Efectos (la comparación es la del propio cerebro:
    ``adjusted_equity`` contra ``pot_odds + margin_applied``):

    - proyecto COMPLETADO y la decisión es CALL dentro de la
      banda ``[pot_odds + margen, pot_odds + margen +
      harden_margin)`` -> FOLD (exigir más equity para pagarle a
      quien acaba de completar lo que se le veía venir).
    - proyecto QUEMADO y la decisión es FOLD dentro de la banda
      ``[pot_odds + margen - soften_margin, pot_odds + margen)``
      -> CALL por el monto exacto que el cerebro ya calculó
      (``no_limit.call_amount``).
    - Fuera de banda: la candidata no fuerza nada (si la equity
      ya sobra o falta por mucho, la lectura no cambia el
      veredicto) — la misma optimización de banda de la candidata
      de lectura por rival, que mantiene barata la capa.
    """
    if not config.enabled or bettor is None:
        return decision
    if decision.action not in (Action.CALL, Action.FOLD):
        return decision
    if state.to_call <= 0:
        return decision
    if len(state.own_cards) != 5 or len(state.community) != 3:
        return decision
    explanation = decision.explanation
    if explanation.get("dead_hand"):
        return decision
    pot_odds = float(explanation["pot_odds"])
    adjusted = float(explanation["adjusted_equity"])
    margin = float(explanation.get("margin_applied", 0.0))
    bar = pot_odds + margin

    if decision.action is Action.CALL and adjusted >= bar + config.harden_margin:
        return decision  # la equity sobra incluso endurecida
    if decision.action is Action.FOLD and adjusted < bar - config.soften_margin:
        return decision  # ni aflojando alcanza: no se fuerza

    verdict = classify_arrival(
        shown_before=bettor["shown_before"],
        shown_after=bettor["shown_after"],
        community=bettor["community"],
        dead_before=bettor.get("dead_before", ()),
        dead_after=bettor.get("dead_after", ()),
        config=config,
        seed=seed,
    )
    signal = verdict["signal"]
    seal = {
        "enabled": True,
        "bettor_seat": bettor["seat"],
        "signal": signal,
        "new_card": verdict.get("new_card"),
        "main_kind": verdict.get("main_kind"),
        "effect": None,
    }
    if signal == "completed" and decision.action is Action.CALL:
        seal["effect"] = "harden_call_to_fold"
        seal["required_equity"] = bar + config.harden_margin
        new_explanation = dict(explanation)
        new_explanation["draw_read"] = seal
        return Decision(
            Action.FOLD, amount=0, explanation=new_explanation
        )
    if signal == "burned" and decision.action is Action.FOLD:
        call_amount = int(
            explanation.get("no_limit", {}).get("call_amount", state.to_call)
        )
        seal["effect"] = "soften_fold_to_call"
        seal["required_equity"] = bar - config.soften_margin
        new_explanation = dict(explanation)
        new_explanation["draw_read"] = seal
        return Decision(
            Action.CALL, amount=call_amount, explanation=new_explanation
        )
    new_explanation = dict(explanation)
    new_explanation["draw_read"] = seal
    return Decision(decision.action, decision.amount, new_explanation)


# ---------------------------------------------------------------------------
# Almacén de fotos por calle + envoltorio de política
# ---------------------------------------------------------------------------


class DrawReadStore:
    """Fotos legales por calle para la candidata.

    Guarda, por calle, las cartas boca arriba de cada asiento y
    las propias del héroe, las ayudas, y quién fue el último
    subidor de cada calle (del registro de acciones). Con eso
    construye el contexto del apostador en la calle final: sus
    mostradas antes (calle anterior) y después (calle final), y
    las muertas exactas de cada foto (las propias del héroe y lo
    mostrado por los demás EN ESA CALLE). Solo información que el
    héroe puede ver en la mesa real: jamás la oculta de un rival.
    """

    def __init__(self) -> None:
        self.clear_hand()

    def clear_hand(self) -> None:
        self.shown_by_street: dict[int, dict[int, tuple[Card, ...]]] = {}
        self.hero_own_by_street: dict[int, tuple[Card, ...]] = {}
        self.community: tuple[Card, ...] = ()
        self.last_raiser_by_street: dict[int, int] = {}

    def snapshot(
        self,
        street: int,
        *,
        shown_by_seat: Mapping[int, Sequence[CardLike]],
        hero_seat: int,
        hero_own: Sequence[CardLike],
        community: Sequence[CardLike],
    ) -> None:
        self.shown_by_street[street] = {
            int(seat): as_cards(tuple(cards))
            for seat, cards in shown_by_seat.items()
        }
        self.hero_own_by_street[street] = as_cards(tuple(hero_own))
        comm = as_cards(tuple(community))
        if comm:
            self.community = comm

    def record_action(self, street: int, seat: int, action: str) -> None:
        if action == "raise":
            self.last_raiser_by_street[street] = int(seat)

    def bettor_context(
        self, *, hero_seat: int, street: int = 3
    ) -> dict | None:
        """Contexto del último subidor de la calle final.

        None si no hubo subidor, si el subidor es el propio héroe
        o si faltan las fotos de la calle anterior/final.
        """
        raiser = self.last_raiser_by_street.get(street)
        if raiser is None or raiser == hero_seat:
            return None
        prev = street - 1
        shown_prev = self.shown_by_street.get(prev, {})
        shown_now = self.shown_by_street.get(street, {})
        if raiser not in shown_prev or raiser not in shown_now:
            return None
        if prev not in self.hero_own_by_street:
            return None
        if street not in self.hero_own_by_street:
            return None

        def dead_at(st: int, exclude: int) -> tuple[Card, ...]:
            dead = list(self.hero_own_by_street[st])
            for seat, cards in self.shown_by_street[st].items():
                # Las arriba del héroe ya van dentro de sus
                # propias; las del apostador, nunca como muertas.
                if seat != exclude and seat != hero_seat:
                    dead.extend(cards)
            return tuple(dead)

        return {
            "seat": raiser,
            "shown_before": shown_prev[raiser],
            "shown_after": shown_now[raiser],
            "community": self.community,
            "dead_before": dead_at(prev, raiser),
            "dead_after": dead_at(street, raiser),
        }


class DrawReadPolicy(MataasesBrainPolicy):
    """El cerebro v2 con la candidata de proyectos ENVUELTA.

    Con la candidata apagada delega íntegro en el cerebro base
    (identidad estructural: mismo código, mismo consumo de azar).
    Encendida, calcula la decisión base igual que el padre y la
    pasa por :func:`apply_draw_read_candidate` solo en la calle
    final con algo que pagar, con el contexto del apostador que
    trae el :class:`DrawReadStore` (alimentado por el puente del
    banco: fotos por calle + registro de acciones). Las lecturas
    Monte Carlo de la candidata usan su propio generador con
    semilla propia por decisión: no perturban el azar del cerebro.
    """

    def __init__(
        self,
        profile=None,
        *,
        config: DrawReadConfig,
        store: DrawReadStore,
        hero_seat: int = 0,
        version: int = 2,
        simulations: int | None = None,
        seed: int | None = None,
    ) -> None:
        super().__init__(
            profile, version=version, simulations=simulations, seed=seed
        )
        self._draw_config = config
        self._store = store
        self._hero_seat = hero_seat
        self.draw_stats = {
            "bettor_found": 0,
            "bettor_missing": 0,
            "computed": 0,
            "hardened": 0,
            "softened": 0,
        }

    def __call__(self, view):  # SeatView -> TableDecision
        if not self._draw_config.enabled:
            return super().__call__(view)
        from .mataases_table import Decision as TableDecision

        if view.num_active_opponents == 0:
            return TableDecision("check" if view.to_call == 0 else "call")
        state = self.state_from_view(view)
        decision = self.decision_from_state(
            state, seed=self._seed_for_view(view))
        if view.street == 3 and view.to_call > 0:
            bettor = self._store.bettor_context(
                hero_seat=self._hero_seat, street=3
            )
            if bettor is None:
                self.draw_stats["bettor_missing"] += 1
            else:
                self.draw_stats["bettor_found"] += 1
                new_decision = apply_draw_read_candidate(
                    decision,
                    state,
                    config=self._draw_config,
                    bettor=bettor,
                    seed=semilla_desde_vista(
                        self._seed_base, view,
                        dominio="mataases-lectura-proyecto"),
                )
                if new_decision is not decision:
                    seal = new_decision.explanation.get("draw_read", {})
                    if seal.get("signal") in ("completed", "burned", "neutral"):
                        self.draw_stats["computed"] += 1
                    if seal.get("effect") == "harden_call_to_fold":
                        self.draw_stats["hardened"] += 1
                    elif seal.get("effect") == "soften_fold_to_call":
                        self.draw_stats["softened"] += 1
                decision = new_decision
        # La traducción a la mesa es LA DEL PADRE, al pie de la
        # letra: la subida se expresa como raise_to absoluto
        # (committed_street + amount), no como amount suelto.
        if decision.action == Action.FOLD:
            return TableDecision("fold")
        if decision.action == Action.CHECK:
            return TableDecision("check")
        if decision.action == Action.CALL:
            return TableDecision("call")
        raise_to = view.committed_street + int(round(decision.amount))
        return TableDecision("raise", raise_to)
