"""Texas Hold'em: evaluador mejor-5-de-7, equity Monte Carlo y manos iniciales.

Módulo NUEVO, hermano de ``evaluator.py``/``simulator.py`` (que quedan
intactos y siguen siendo Omaha). La diferencia de reglas es una sola y
es la que define al juego:

- Omaha: la mejor mano usa EXACTAMENTE 2 cartas de la mano y 3 del board.
- Hold'em: la mejor mano es la mejor 5 entre las 7 (2 propias + 5 del
  board), sin obligación de usar las dos propias: se puede jugar el
  board entero, una sola propia, o las dos.

Evaluación: ``treys`` evalúa directamente el conjunto de 7 cartas
(5 de board + 2 de mano) y devuelve la puntuación de su mejor 5, así
que el evaluador de showdown es una sola llamada por mano. Para
``best_holdem_hand`` (que debe NOMBRAR las 5 cartas elegidas) se
enumeran las C(7,5) = 21 combinaciones y se puntúa cada una como mano
de 5, igual que hace ``evaluator.evaluate_five`` en Omaha.

La equity Monte Carlo sigue el mismo estilo de API que
``simulator.simulate_equity``: manos conocidas de 2 cartas, board
parcial permitido (0, 3, 4 o 5 cartas), rivales desconocidos de 2
cartas, empates partidos (la equity de un empate es su fracción del
bote), intervalo de confianza al 95 % y semilla reproducible.

La clasificación de manos iniciales es DESCRIPTIVA y declarada como
heurística: notación estándar (``AKs``, ``QJo``, ``77``), rasgos
(par / suited / hueco entre rangos / cartas Broadway) y la puntuación
clásica de Chen como número de referencia público y conocido. No es
una medición propia: es el vocabulario que los perfiles (propios o
portados) y el cerebro usan para hablar de rangos.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from itertools import combinations
from typing import Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
    validate_board,
)
from .evaluator import _EVALUATOR

_Z_95 = 1.96


# ---------------------------------------------------------------------------
# Validación propia de Hold'em (cards.validate_hole es de Omaha: 4-6 cartas)
# ---------------------------------------------------------------------------


def validate_holdem_hole(
    cards: Sequence[Card], context: str = "la mano"
) -> tuple[Card, Card]:
    """Una mano de Hold'em tiene exactamente 2 cartas, sin duplicadas."""
    if len(cards) != 2:
        raise InvalidCardError(
            f"{context}: una mano de Texas Hold'em debe tener exactamente "
            f"2 cartas; recibidas: {len(cards)}"
        )
    ensure_no_duplicates(cards, context)
    return (cards[0], cards[1])


def validate_holdem_board(
    cards: Sequence[Card], context: str = "el board"
) -> tuple[Card, ...]:
    """Board de Hold'em: 0 (preflop), 3 (flop), 4 (turn) o 5 (river)."""
    validate_board(cards, context)
    if len(cards) not in (0, 3, 4, 5):
        raise InvalidCardError(
            f"{context}: un board de Hold'em tiene 0, 3, 4 o 5 cartas; "
            f"recibidas: {len(cards)}"
        )
    return tuple(cards)


# ---------------------------------------------------------------------------
# Evaluador de mano hecha (mejor 5 de 7)
# ---------------------------------------------------------------------------


def _holdem_score(hole_ints: Sequence[int], board_ints: Sequence[int]) -> int:
    """Puntuación treys de la mejor 5 de 7 (menor = mejor).

    ``treys`` recibe el board (5) y la mano (2) y puntúa el mejor
    subconjunto de 5 entre las 7: exactamente la regla de Hold'em.
    """
    return _EVALUATOR.evaluate(list(board_ints), list(hole_ints))


@dataclass(frozen=True)
class HoldemBestHand:
    cards: tuple[Card, ...]  # las 5 cartas que forman la mejor mano
    score: int  # puntuación treys (menor es mejor)
    # Clase según el build de treys en uso: 0 = escalera real,
    # 1 = escalera de color, 2 = póker, 3 = full, 4 = color,
    # 5 = escalera, 6 = tercia, 7 = doble par, 8 = par, 9 = carta alta.
    rank_class: int
    rank_name: str
    uses_hole: int  # cuántas de las 5 son cartas propias (0, 1 o 2)


def best_holdem_hand(
    hole: Sequence[CardLike], board: Sequence[CardLike]
) -> HoldemBestHand:
    """Mejor mano de Hold'em: la mejor 5 entre las 2 propias + 5 del board."""
    hole_cards = validate_holdem_hole(as_cards(hole), context="la mano")
    board_cards = validate_holdem_board(as_cards(board), context="el board")
    if len(board_cards) != 5:
        raise InvalidCardError(
            f"best_holdem_hand requiere un board completo de 5 cartas; "
            f"recibidas: {len(board_cards)}"
        )
    ensure_no_duplicates(list(hole_cards) + list(board_cards), "mano + board")

    seven = list(hole_cards) + list(board_cards)
    seven_ints = [c.treys_int for c in seven]
    evaluate = _EVALUATOR.evaluate
    best_score = 7463  # peor puntuación posible en treys + 1
    best_idx: tuple[int, ...] | None = None
    for idx in combinations(range(7), 5):
        score = evaluate([], [seven_ints[i] for i in idx])
        if score < best_score:
            best_score = score
            best_idx = idx
            if best_score == 1:  # escalera real: no se puede mejorar
                break
    assert best_idx is not None
    chosen = tuple(seven[i] for i in best_idx)
    rank_class = _EVALUATOR.get_rank_class(best_score)
    return HoldemBestHand(
        cards=chosen,
        score=best_score,
        rank_class=rank_class,
        rank_name=_EVALUATOR.class_to_string(rank_class),
        uses_hole=sum(1 for i in best_idx if i < 2),
    )


# ---------------------------------------------------------------------------
# Equity Monte Carlo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HoldemPlayerEquity:
    wins: int
    ties: int
    equity: float  # victoria = 1; empate = su fracción entre ganadores
    equity_ci_low: float
    equity_ci_high: float


@dataclass(frozen=True)
class HoldemUnknownOpponents:
    count: int
    total_wins: int
    total_ties: int
    per_opponent_equity: float  # equity media de un rival desconocido


@dataclass(frozen=True)
class HoldemSimulationResult:
    simulations: int
    seed: int | None
    players: tuple[HoldemPlayerEquity, ...]
    unknown_opponents: HoldemUnknownOpponents | None


def simulate_holdem_equity(
    hands: Sequence[Sequence[CardLike]],
    *,
    board: Sequence[CardLike] | None = None,
    num_simulations: int = 1000,
    seed: int | None = None,
    unknown_opponents: int = 0,
    dead_cards: Sequence[CardLike] = (),
) -> HoldemSimulationResult:
    """Equity Monte Carlo de Hold'em para las manos conocidas (2 cartas).

    ``board`` puede traer 0, 3, 4 o 5 cartas conocidas y se completa
    al azar desde el mazo restante. ``unknown_opponents`` reparte
    además ese número de manos aleatorias de 2 cartas por simulación.
    ``dead_cards`` (integración del enchufe, v2.9) son cartas
    conocidas que están FUERA del mazo sin contender — las de los
    compañeros de equipo: ni un rival puede tenerlas ni pueden
    salir en el board. Sin ``dead_cards`` el resultado es el de
    siempre, bit a bit.
    Misma disciplina que ``simulator.simulate_equity``: las cartas
    conocidas se respetan siempre y los empates parten su fracción.
    """
    if num_simulations < 1:
        raise InvalidCardError(
            f"num_simulations debe ser >= 1; recibido: {num_simulations}"
        )
    if unknown_opponents < 0:
        raise InvalidCardError(
            f"unknown_opponents no puede ser negativo: {unknown_opponents}"
        )
    if len(hands) < 1:
        raise InvalidCardError("Se requiere al menos una mano conocida.")

    known_hands: list[tuple[Card, Card]] = []
    for i, hand in enumerate(hands):
        known_hands.append(
            validate_holdem_hole(
                as_cards(hand), context=f"la mano del jugador {i + 1}"
            )
        )
    board_cards = validate_holdem_board(
        as_cards(board) if board is not None else (), context="el board"
    )

    dead = as_cards(dead_cards)
    ensure_no_duplicates(list(dead), "las cartas muertas")

    all_known: list[Card] = [c for h in known_hands for c in h]
    all_known.extend(board_cards)
    all_known.extend(dead)
    ensure_no_duplicates(
        all_known, "todas las cartas conocidas (manos + board + muertas)")

    used = set(all_known)
    remaining_cards: list[Card] = [c for c in FULL_DECK if c not in used]
    remaining_ints: list[int] = [c.treys_int for c in remaining_cards]

    cards_needed = unknown_opponents * 2 + (5 - len(board_cards))
    if cards_needed > len(remaining_cards):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan {cards_needed} "
            f"y quedan {len(remaining_cards)}."
        )

    n_players = len(known_hands)
    hole_ints = [[c.treys_int for c in h] for h in known_hands]
    known_board_ints = [c.treys_int for c in board_cards]

    wins = [0] * n_players
    ties = [0] * n_players
    payoff_sum = [0.0] * n_players
    payoff_sumsq = [0.0] * n_players
    opp_wins = 0
    opp_ties = 0
    opp_payoff_sum = 0.0

    rng = random.Random(seed)
    n_total = n_players + unknown_opponents
    board_need = 5 - len(known_board_ints)

    for _ in range(num_simulations):
        deck = remaining_ints[:]
        rng.shuffle(deck)
        pos = 0

        opp_hole_ints: list[list[int]] = []
        for _ in range(unknown_opponents):
            opp_hole_ints.append(deck[pos : pos + 2])
            pos += 2
        sim_board = known_board_ints + deck[pos : pos + board_need]

        all_hole_ints = hole_ints + opp_hole_ints
        scores = [
            _holdem_score(all_hole_ints[p], sim_board) for p in range(n_total)
        ]
        best = min(scores)
        winners = [p for p in range(n_total) if scores[p] == best]
        share = 1.0 / len(winners)
        for w in winners:
            if w < n_players:
                payoff_sum[w] += share
                payoff_sumsq[w] += share * share
                if len(winners) == 1:
                    wins[w] += 1
                else:
                    ties[w] += 1
            else:
                opp_payoff_sum += share
                if len(winners) == 1:
                    opp_wins += 1
                else:
                    opp_ties += 1

    players: list[HoldemPlayerEquity] = []
    for p in range(n_players):
        equity = payoff_sum[p] / num_simulations
        mean_sq = payoff_sumsq[p] / num_simulations
        var = max(mean_sq - equity * equity, 0.0)
        se = math.sqrt(var / num_simulations) if num_simulations > 1 else 0.0
        margin = _Z_95 * se
        players.append(
            HoldemPlayerEquity(
                wins=wins[p],
                ties=ties[p],
                equity=equity,
                equity_ci_low=max(0.0, equity - margin),
                equity_ci_high=min(1.0, equity + margin),
            )
        )

    unknown_summary: HoldemUnknownOpponents | None = None
    if unknown_opponents:
        unknown_summary = HoldemUnknownOpponents(
            count=unknown_opponents,
            total_wins=opp_wins,
            total_ties=opp_ties,
            per_opponent_equity=opp_payoff_sum
            / (unknown_opponents * num_simulations),
        )

    return HoldemSimulationResult(
        simulations=num_simulations,
        seed=seed,
        players=tuple(players),
        unknown_opponents=unknown_summary,
    )


# ---------------------------------------------------------------------------
# Clasificación de manos iniciales (vocabulario para perfiles y cerebro)
# ---------------------------------------------------------------------------

_RANK_CHAR: dict[int, str] = {r: "23456789TJQKA"[r - 2] for r in range(2, 15)}


def starting_hand_notation(hole: Sequence[CardLike]) -> str:
    """Notación estándar: ``AA``, ``AKs``, ``QJo``, ``T9s``…"""
    cards = validate_holdem_hole(as_cards(hole), context="la mano")
    high, low = sorted((cards[0].rank, cards[1].rank), reverse=True)
    if high == low:
        return f"{_RANK_CHAR[high]}{_RANK_CHAR[low]}"
    suited = cards[0].suit == cards[1].suit
    return f"{_RANK_CHAR[high]}{_RANK_CHAR[low]}{'s' if suited else 'o'}"


def _chen_score(high: int, low: int, is_pair: bool, is_suited: bool, gap: int) -> float:
    """Puntuación de Chen (heurística pública clásica, declarada como tal).

    Carta alta: A=10, K=8, Q=7, J=6, otra = rango/2. Par: el doble de
    la carta alta con mínimo 5. Suited: +2. Penalización por hueco:
    0 → 0, 1 → −1, 2 → −2, 3+ → −4; bono de escalera +1 si el hueco
    es 0 o 1 y la carta alta es menor que Q. Mínimo 0.
    """
    base = {14: 10.0, 13: 8.0, 12: 7.0, 11: 6.0}.get(high, high / 2.0)
    if is_pair:
        score = max(5.0, base * 2.0)
    else:
        score = base
        if is_suited:
            score += 2.0
        if gap == 1:
            score -= 1.0
        elif gap == 2:
            score -= 2.0
        elif gap >= 3:
            score -= 4.0
        if gap <= 1 and high < 12:
            score += 1.0
    return max(0.0, score)


@dataclass(frozen=True)
class StartingHandInfo:
    """Descripción usable de una mano inicial de 2 cartas."""

    cards: tuple[Card, Card]
    notation: str  # "AKs", "QJo", "77"
    high_rank: int  # rango mayor (en un par, el rango del par)
    low_rank: int
    is_pair: bool
    is_suited: bool
    gap: int  # distancia entre rangos − 1 (0 = conectadas/en par); A-2 cuenta crudo
    category: str  # etiqueta de rango (ver classify_starting_hand)
    chen_score: float  # heurística de Chen, solo referencia


def classify_starting_hand(hole: Sequence[CardLike]) -> StartingHandInfo:
    """Clasifica una mano inicial en una etiqueta de rango usable.

    Etiquetas: ``par_premium`` (QQ+), ``par_medio`` (77–JJ),
    ``par_bajo`` (22–66); con suited: ``suited_broadway`` (las dos
    T+), ``suited_conector`` (hueco ≤ 1), ``suited_as`` (con as),
    ``suited``; sin suited: ``offsuit_broadway``, ``conector``
    (hueco ≤ 1 y carta baja ≥ 5), ``offsuit_as``, ``offsuit``.
    """
    cards = validate_holdem_hole(as_cards(hole), context="la mano")
    high, low = sorted((cards[0].rank, cards[1].rank), reverse=True)
    is_pair = high == low
    is_suited = cards[0].suit == cards[1].suit
    gap = 0 if is_pair else high - low - 1

    if is_pair:
        if high >= 12:
            category = "par_premium"
        elif high >= 7:
            category = "par_medio"
        else:
            category = "par_bajo"
    elif is_suited:
        if low >= 10:
            category = "suited_broadway"
        elif gap <= 1:
            category = "suited_conector"
        elif high == 14:
            category = "suited_as"
        else:
            category = "suited"
    else:
        if low >= 10:
            category = "offsuit_broadway"
        elif gap <= 1 and low >= 5:
            category = "conector"
        elif high == 14:
            category = "offsuit_as"
        else:
            category = "offsuit"

    return StartingHandInfo(
        cards=cards,
        notation=starting_hand_notation(cards),
        high_rank=high,
        low_rank=low,
        is_pair=is_pair,
        is_suited=is_suited,
        gap=gap,
        category=category,
        chen_score=_chen_score(high, low, is_pair, is_suited, gap),
    )
