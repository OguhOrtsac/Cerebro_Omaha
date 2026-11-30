"""Mata Ases (Matahaces / Mata Aces / Kill Aces): variante mexicana.

Mezcla de Hold'em, Stud y Draw, sin límite. Este módulo es solo
cálculo local de manos y probabilidades: recibe las cartas como
datos, no se conecta a ninguna sala.

Reglas fijadas para el motor (fuentes: la página del propio usuario,
https://mata-ases.com/ —la que manda—, corroborada por PokerStars
Learn y thepokeragent):

- Reparto inicial: a cada jugador 1 carta boca arriba y 1 boca abajo;
  el dealer coloca 3 cartas comunitarias boca abajo al centro (las
  «ayudas»).
- Primera ronda de apuestas. Las fuentes difieren en la apertura
  (brinco/ante del jugador con la carta más baja, o abre el de la
  carta más alta): para la evaluación de manos no afecta y la v1
  **no lo modela**.
- Tercera carta por jugador: cada quien elige recibirla boca arriba
  o boca abajo (máximo UNA carta boca abajo por jugador en todo
  momento). Después se revelan las 3 comunitarias.
- Cuarta y quinta carta con la misma elección, con apuestas tras
  cada una. Al final cada jugador tiene 5 cartas propias
  (4 visibles, 1 oculta).
- Mano final: la mejor mano de 5 cartas usando FORZOSAMENTE 4 o 5
  cartas propias: UNA o NINGUNA carta comunitaria. Ranking
  tradicional de póker.
- CALIFICACIÓN (la regla que da nombre al juego): para ganar en el
  showdown se necesita mínimo PAR DE ASES o mejor.

Definición operativa de calificación implementada
-------------------------------------------------
Una mano de 5 cartas **califica** si su categoría (según ``treys``)
es superior a «un par» —dos pares, trío, escalera, color, full,
póker o escalera de color— **o** si es exactamente un par de ases.
Un par de reyes o menor NO califica; la carta alta tampoco.

Desenlace si nadie califica
----------------------------
En mata-ases.com el bote se declara empatado y se juegan manos de
desempate (tras dos desempates sin calificado, una tercera mano
«juego mayor» donde gana la mejor mano aunque no califique); otras
fuentes: el bote se acumula a la siguiente mano o se divide por
acuerdo. La v1 del motor lo modela como **payoff 0 para todos** en
esa mano y mide su probabilidad (``prob_pot_rollover``).

Definiciones exactas de las métricas de ``simulate_mataases``
-------------------------------------------------------------
Por simulación se completa la mano: las cartas propias que le falten
al héroe (hasta 5), 5 cartas propias por rival y las comunitarias
si no se conocen (3), todo desde el mazo remanente (52 menos propias
conocidas, comunitarias conocidas y ``known_dead``). Después se
evalúa la mejor mano legal de cada jugador y:

- ``equity``: fracción media del bote que se lleva el héroe. Si
  nadie califica, el héroe (y todos) reciben 0 en esa simulación.
  Si varios calificados empatan con la mejor mano, se reparten el
  bote a partes iguales.
- ``prob_win``: probabilidad de que el héroe quede **entre los
  ganadores** del showdown (solo o empatado con otros calificados).
  Los empates cuentan como victoria parcial: el héroe se lleva su
  parte del bote. (``prob_win_sole`` da la victoria en solitario.)
- ``prob_qualify_hero``: probabilidad de que la mano final del
  héroe califique (par de ases o mejor), gane o no.
- ``prob_pot_rollover``: probabilidad de que **ningún** jugador al
  showdown califique (el bote no se entrega en esa mano).

``known_dead`` son cartas conocidas fuera del mazo que no se asignan
a un jugador concreto (p. ej. las cartas visibles de los rivales):
en v1 se tratan solo como cartas muertas que estrechan el mazo, sin
modelar a qué rival pertenecen ni su mano parcial. Es una
aproximación documentada, no el juego completo con información de
cartas expuestas.

Todas las probabilidades y la equity están en [0, 1]. Con semilla
fija el resultado es reproducible.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .evaluator import _EVALUATOR

#: Índices (sobre propias[0..4] + comunitarias[5..7]) de las 16
#: combinaciones legales: las 5 propias solas, o 4 propias + 1
#: comunitaria (5 formas de soltar una propia × 3 comunitarias).
_COMBO_INDICES: tuple[tuple[int, ...], ...] = ((0, 1, 2, 3, 4),) + tuple(
    tuple(i for i in range(5) if i != drop) + (5 + comm,)
    for drop in range(5)
    for comm in range(3)
)

# Clases de treys (versión instalada, verificada): 0 escalera real,
# 1 escalera de color, 2 póker, 3 full, 4 color, 5 escalera, 6 trío,
# 7 dos pares, 8 un par, 9 carta alta. Todo lo <= 7 es «superior a
# un par» y califica; el 8 solo si el par es de ases; el 9 nunca.
_CLASS_TWO_PAIR_OR_BETTER = 7
_CLASS_PAIR = 8
_RANK_ACE = 14


def _qualifies(rank_class: int, five_cards: Sequence[Card]) -> bool:
    """Definición operativa de calificación (ver docstring del módulo)."""
    if rank_class <= _CLASS_TWO_PAIR_OR_BETTER:
        return True
    if rank_class == _CLASS_PAIR:
        counts = Counter(c.rank for c in five_cards)
        paired_rank = next(rank for rank, n in counts.items() if n == 2)
        return paired_rank == _RANK_ACE
    return False


@dataclass(frozen=True)
class MataasesHand:
    """Mejor mano legal de Mata Ases para un jugador al showdown."""

    cards_used: tuple[Card, ...]  # las 5 cartas de la mejor mano
    score: int  # puntuación treys (menor es mejor)
    rank_class: int  # 1 = escalera de color ... 9 = carta alta
    hand_class: str  # nombre de la categoría (texto de treys)
    qualifying: bool  # ¿califica? (par de ases o mejor)
    community_cards_used: int  # 0 o 1, por la regla 4-o-5 propias

    def as_dict(self) -> dict:
        return {
            "cards_used": [str(c) for c in self.cards_used],
            "score": self.score,
            "rank_class": self.rank_class,
            "hand_class": self.hand_class,
            "qualifying": self.qualifying,
            "community_cards_used": self.community_cards_used,
        }


def qualifies(best: MataasesHand) -> bool:
    """¿Califica la mano devuelta por :func:`best_hand_mataases`?

    Calificar = categoría superior a un par, o par de ases exacto.
    Es el mismo criterio que ``best.qualifying``; existe como función
    para que la interfaz pueda preguntarlo sin conocer el dataclass.
    """
    return best.qualifying


def _best_from_parts(
    own_cards: tuple[Card, ...],
    own_ints: Sequence[int],
    comm_cards: tuple[Card, ...],
    comm_ints: Sequence[int],
) -> MataasesHand:
    """Mejor mano entre las combinaciones legales (16 con comunitarias).

    ``own_cards`` debe tener exactamente 5 cartas y ``comm_cards``
    0 o 3 (ya validadas por el llamador).
    """
    evaluate = _EVALUATOR.evaluate
    if comm_cards:
        combos = _COMBO_INDICES
        all_cards = own_cards + comm_cards
        all_ints = list(own_ints) + list(comm_ints)
    else:
        combos = ((0, 1, 2, 3, 4),)
        all_cards = own_cards
        all_ints = list(own_ints)

    best_score = 7463  # peor puntuación posible en treys + 1
    best_idx: tuple[int, ...] | None = None
    for idx in combos:
        score = evaluate([], [all_ints[i] for i in idx])
        if score < best_score:
            best_score = score
            best_idx = idx
            if best_score == 1:  # escalera real: no se puede mejorar
                break
    assert best_idx is not None
    chosen = tuple(all_cards[i] for i in best_idx)
    rank_class = _EVALUATOR.get_rank_class(best_score)
    comm_used = sum(1 for i in best_idx if i >= 5)
    return MataasesHand(
        cards_used=chosen,
        score=best_score,
        rank_class=rank_class,
        hand_class=_EVALUATOR.class_to_string(rank_class),
        qualifying=_qualifies(rank_class, chosen),
        community_cards_used=comm_used,
    )


def best_hand_mataases(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
) -> MataasesHand:
    """Mejor mano legal de Mata Ases al showdown.

    ``own_cards``: exactamente 5 cartas propias. ``community``: 0
    (sin ayudas) o las 3 cartas comunitarias. Evalúa las 16
    combinaciones posibles (las 5 propias solas + cada 4 propias ×
    cada comunitaria) con ``treys`` y se queda con la mejor, porque
    la regla obliga a usar 4 o 5 cartas propias: como máximo UNA
    comunitaria.
    """
    own = as_cards(own_cards)
    if len(own) != 5:
        raise InvalidCardError(
            f"best_hand_mataases requiere exactamente 5 cartas propias "
            f"al showdown; recibidas: {len(own)}"
        )
    comm = as_cards(community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    ensure_no_duplicates(own + comm, "cartas propias + comunitarias")
    return _best_from_parts(
        own,
        [c.treys_int for c in own],
        comm,
        [c.treys_int for c in comm],
    )


def simulate_mataases(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
    num_opponents: int = 5,
    simulations: int = 2000,
    seed: int | None = None,
    known_dead: Sequence[CardLike] = (),
) -> dict:
    """Equity Monte Carlo del héroe en Mata Ases contra rivales al azar.

    ``own_cards``: las cartas propias conocidas del héroe, de 2 a 5
    (las calles del juego: 2 al reparto, 3, 4 y 5 al final).
    ``community``: 0 (aún no reveladas: se reparten en cada
    simulación) o las 3 ayudas conocidas. ``num_opponents``: rivales
    desconocidos, de 1 a 9, cada uno recibe 5 cartas propias al
    azar. ``known_dead``: cartas conocidas fuera del mazo que no se
    asignan a un rival concreto (aproximación v1, ver el docstring
    del módulo). Las definiciones exactas de las métricas devueltas
    están en el docstring del módulo.
    """
    own = as_cards(own_cards)
    if len(own) not in (2, 3, 4, 5):
        raise InvalidCardError(
            f"las cartas propias del héroe deben ser 2, 3, 4 o 5 "
            f"(las calles del juego); recibidas: {len(own)}"
        )
    comm = as_cards(community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    dead = as_cards(known_dead)
    if not isinstance(num_opponents, int) or isinstance(num_opponents, bool):
        raise InvalidCardError(f"num_opponents debe ser un entero: {num_opponents!r}")
    if not 1 <= num_opponents <= 9:
        raise InvalidCardError(
            f"num_opponents debe estar entre 1 y 9; recibido: {num_opponents}"
        )
    if simulations < 1:
        raise InvalidCardError(f"simulations debe ser >= 1; recibido: {simulations}")

    ensure_no_duplicates(
        own + comm + dead, "cartas conocidas (propias + comunitarias + muertas)"
    )

    used = set(own + comm + dead)
    remaining_cards: list[Card] = [c for c in FULL_DECK if c not in used]
    remaining_pairs: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in remaining_cards
    ]

    hero_need = 5 - len(own)
    comm_need = 3 - len(comm)
    cards_needed = hero_need + num_opponents * 5 + comm_need
    if cards_needed > len(remaining_cards):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan {cards_needed} "
            f"(completar héroe + {num_opponents} rivales + comunitarias) "
            f"y quedan {len(remaining_cards)}."
        )

    own_ints = [c.treys_int for c in own]
    comm_ints_known = [c.treys_int for c in comm]

    rng = random.Random(seed)
    equity_sum = 0.0
    win_count = 0
    win_sole_count = 0
    qualify_hero_count = 0
    rollover_count = 0

    for _ in range(simulations):
        deck = remaining_pairs[:]
        rng.shuffle(deck)
        pos = 0

        def take(n: int) -> list[tuple[Card, int]]:
            nonlocal pos
            chunk = deck[pos : pos + n]
            pos += n
            return chunk

        hero_dealt = take(hero_need)
        hero_own = own + tuple(c for c, _ in hero_dealt)
        hero_ints = own_ints + [i for _, i in hero_dealt]

        opp_hands: list[tuple[tuple[Card, ...], list[int]]] = []
        for _ in range(num_opponents):
            dealt = take(5)
            opp_hands.append(
                (tuple(c for c, _ in dealt), [i for _, i in dealt])
            )

        comm_dealt = take(comm_need)
        sim_comm = comm + tuple(c for c, _ in comm_dealt)
        sim_comm_ints = comm_ints_known + [i for _, i in comm_dealt]

        hero_best = _best_from_parts(hero_own, hero_ints, sim_comm, sim_comm_ints)
        if hero_best.qualifying:
            qualify_hero_count += 1

        # (score, qualifying) por jugador; el héroe es el índice 0.
        results: list[tuple[int, bool]] = [(hero_best.score, hero_best.qualifying)]
        for opp_cards, opp_ints in opp_hands:
            opp_best = _best_from_parts(opp_cards, opp_ints, sim_comm, sim_comm_ints)
            results.append((opp_best.score, opp_best.qualifying))

        qualified_scores = [s for s, q in results if q]
        if not qualified_scores:
            rollover_count += 1
            continue
        best_score = min(qualified_scores)
        winners = [
            p for p, (s, q) in enumerate(results) if q and s == best_score
        ]
        if 0 in winners:
            equity_sum += 1.0 / len(winners)
            win_count += 1
            if len(winners) == 1:
                win_sole_count += 1

    return {
        "simulations": simulations,
        "seed": seed,
        "num_opponents": num_opponents,
        "hero_cards": len(own),
        "community_known": len(comm) == 3,
        "equity": equity_sum / simulations,
        "prob_win": win_count / simulations,
        "prob_win_sole": win_sole_count / simulations,
        "prob_qualify_hero": qualify_hero_count / simulations,
        "prob_pot_rollover": rollover_count / simulations,
    }
