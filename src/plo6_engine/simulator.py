"""Simulador Monte Carlo de equity para Omaha, board simple y doble board.

Diferencias frente al algoritmo original (``game_logic.simulate_rounds``):

- Las cartas conocidas de cada board se respetan SIEMPRE, tenga el board
  0, 1, 2, 3, 4 o 5 cartas. Cada board se completa por separado desde el
  mazo restante. (El original ignoraba los boards de 4 cartas totales,
  2+2, y repartía boards completamente nuevos.)
- Equity real: victoria vale 1 y un empate reparte su fracción
  (1 entre el número de ganadores). No solo conteos de wins/ties.
- Las victorias de los rivales desconocidos ya no se descartan: se
  devuelven agregadas, con su equity por rival.
- En doble board se cuenta el scoop (ganar los dos boards en solitario)
  y la equity combinada es el promedio de ambos boards (medio bote cada uno).
- Intervalo de confianza al 95% sobre la equity combinada y semilla
  reproducible: misma semilla, mismo resultado.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Callable, Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
    validate_board,
    validate_hole,
)
from .evaluator import _best_score

_Z_95 = 1.96


@dataclass(frozen=True)
class PlayerEquity:
    wins_board1: int
    ties_board1: int
    wins_board2: int  # 0 en board simple
    ties_board2: int
    equity_board1: float
    equity_board2: float  # igual a equity_board1 en board simple
    equity: float  # combinada: board simple = board1; doble = promedio
    equity_ci_low: float
    equity_ci_high: float
    scoops: int  # solo doble board: victorias en solitario en ambos boards
    scoop_rate: float


@dataclass(frozen=True)
class UnknownOpponents:
    count: int
    total_wins_board1: int
    total_ties_board1: int
    total_wins_board2: int
    total_ties_board2: int
    per_opponent_equity: float  # equity combinada media de un rival desconocido


@dataclass(frozen=True)
class WeightedEquity:
    """Equity de un jugador conocido ponderada por verosimilitud del
    apostador (rival desconocido nº 0): la misma media de pagos de
    ``PlayerEquity`` pero con cada rollout pesado por
    ``bettor_weight_fn`` — la estimación contra el rango del que
    apostó, no contra el mazo uniforme (docs/plo6_doble.md §13)."""

    equity_board1: float
    equity_board2: float  # igual a equity_board1 en board simple
    equity: float  # combinada: board simple = board1; doble = promedio
    scoop_rate: float


@dataclass(frozen=True)
class SimulationResult:
    simulations: int
    seed: int | None
    double_board: bool
    players: tuple[PlayerEquity, ...]
    unknown_opponents: UnknownOpponents | None
    # Estimación ponderada por el rango del apostador (solo si se
    # pasó ``bettor_weight_fn`` y había al menos un rival
    # desconocido): una ``WeightedEquity`` por jugador conocido y
    # el tamaño efectivo de muestra de los pesos. None = no pedida.
    range_weighted: tuple[WeightedEquity, ...] | None = None
    range_ess: float | None = None


def _board_winners(scores: Sequence[int]) -> tuple[int, list[int]]:
    best = min(scores)
    return best, [i for i, s in enumerate(scores) if s == best]


def simulate_equity(
    hands: Sequence[Sequence[CardLike]],
    *,
    board: Sequence[CardLike] | None = None,
    boards: tuple[Sequence[CardLike], Sequence[CardLike]] | None = None,
    num_simulations: int = 1000,
    seed: int | None = None,
    unknown_opponents: int = 0,
    unknown_hand_size: int = 6,
    bettor_weight_fn: Callable[[Sequence[int], Sequence[Sequence[int]]], float]
    | None = None,
    dead_cards: Sequence[CardLike] = (),
) -> SimulationResult:
    """Equity Monte Carlo de las manos conocidas.

    Debe darse exactamente uno de ``board`` (simple) o ``boards`` (doble,
    tupla de dos boards). Cada board puede traer de 0 a 5 cartas conocidas
    y se completa al azar desde el mazo restante, respetando siempre las
    conocidas. ``unknown_opponents`` reparte además ese número de manos
    aleatorias por simulación (como los rivales del algoritmo original).

    ``dead_cards`` (corrección D3, 2026-11-10): cartas conocidas
    que están FUERA de la mano — la mano foldeada de un socio,
    por ejemplo —: salen del mazo (nadie puede recibirlas ni
    completan boards) pero NO son contendientes: no reciben
    cartas ni equity. Con la lista vacía la simulación es la de
    siempre, bit a bit (mismo mazo restante, mismo flujo).

    ``bettor_weight_fn`` (opcional): verosimilitud del apostador —
    recibe la mano muestreada del rival desconocido nº 0 (enteros
    treys) y los boards CONOCIDOS (parciales, enteros treys por
    board) y devuelve el peso >= 0 de ese rollout. Con ella, el
    resultado trae además ``range_weighted`` (la equity de cada
    jugador conocido ponderada por esos pesos: la estimación
    contra el rango condicionado por la acción) y ``range_ess``
    (tamaño efectivo de muestra de los pesos). La función solo
    puede mirar la mano del apostador y los boards conocidos:
    nada de cartas futuras del rollout (eso filtraría el futuro
    a la posterior y sesgaría la estimación).
    """
    if (board is None) == (boards is None):
        raise InvalidCardError("Debe darse exactamente uno de 'board' o 'boards'.")
    if num_simulations < 1:
        raise InvalidCardError(f"num_simulations debe ser >= 1; recibido: {num_simulations}")
    if unknown_opponents < 0:
        raise InvalidCardError(f"unknown_opponents no puede ser negativo: {unknown_opponents}")
    if unknown_hand_size not in (4, 5, 6):
        raise InvalidCardError(f"unknown_hand_size debe ser 4, 5 o 6: {unknown_hand_size}")
    if len(hands) < 1:
        raise InvalidCardError("Se requiere al menos una mano conocida.")

    known_hands: list[tuple[Card, ...]] = []
    for i, hand in enumerate(hands):
        cards = as_cards(hand)
        validate_hole(cards, context=f"la mano del jugador {i + 1}")
        known_hands.append(cards)

    double_board = boards is not None
    if double_board:
        board_list = [as_cards(boards[0]), as_cards(boards[1])]  # type: ignore[index]
    else:
        board_list = [as_cards(board)]  # type: ignore[arg-type]
    for j, b in enumerate(board_list):
        validate_board(b, context=f"el board {j + 1}" if double_board else "el board")

    dead: tuple[Card, ...] = as_cards(dead_cards)
    all_known: list[Card] = [c for h in known_hands for c in h]
    for b in board_list:
        all_known.extend(b)
    all_known.extend(dead)
    ensure_no_duplicates(all_known, "todas las cartas conocidas (manos + boards + muertas)")

    used = set(all_known)
    remaining_cards: list[Card] = [c for c in FULL_DECK if c not in used]
    remaining_ints: list[int] = [c.treys_int for c in remaining_cards]

    cards_needed = unknown_opponents * unknown_hand_size + sum(
        5 - len(b) for b in board_list
    )
    if cards_needed > len(remaining_cards):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan {cards_needed} "
            f"y quedan {len(remaining_cards)}."
        )

    n_players = len(known_hands)
    n_boards = 2 if double_board else 1
    hole_ints = [[c.treys_int for c in h] for h in known_hands]
    known_board_ints = [[c.treys_int for c in b] for b in board_list]

    wins = [[0] * n_players for _ in range(n_boards)]
    ties = [[0] * n_players for _ in range(n_boards)]
    payoff_sum = [0.0] * n_players  # equity combinada por simulación
    payoff_sumsq = [0.0] * n_players
    board_payoff_sum = [[0.0] * n_players for _ in range(n_boards)]
    scoops = [0] * n_players
    opp_wins = [0] * n_boards
    opp_ties = [0] * n_boards
    opp_payoff_sum = 0.0  # suma sobre todos los rivales desconocidos

    # Acumuladores de la estimación ponderada por el rango del
    # apostador (solo si se pidió): pesos por rollout y pagos de
    # los jugadores conocidos multiplicados por el peso.
    weight_active = bettor_weight_fn is not None and unknown_opponents >= 1
    w_sum = 0.0
    w_sumsq = 0.0
    w_board_payoff_sum = [[0.0] * n_players for _ in range(n_boards)]
    w_payoff_sum = [0.0] * n_players
    w_scoops = [0.0] * n_players

    rng = random.Random(seed)
    n_total_hands = n_players + unknown_opponents

    for _ in range(num_simulations):
        deck = remaining_ints[:]
        rng.shuffle(deck)
        pos = 0

        opp_hole_ints: list[list[int]] = []
        for _ in range(unknown_opponents):
            opp_hole_ints.append(deck[pos : pos + unknown_hand_size])
            pos += unknown_hand_size

        rollout_weight = 1.0
        if weight_active:
            rollout_weight = float(
                bettor_weight_fn(opp_hole_ints[0], known_board_ints)  # type: ignore[arg-type]
            )
            if rollout_weight < 0.0:
                raise InvalidCardError(
                    "bettor_weight_fn devolvió un peso negativo: "
                    f"{rollout_weight}"
                )
            w_sum += rollout_weight
            w_sumsq += rollout_weight * rollout_weight

        sim_boards: list[list[int]] = []
        for j in range(n_boards):
            need = 5 - len(known_board_ints[j])
            sim_boards.append(known_board_ints[j] + deck[pos : pos + need])
            pos += need

        all_hole_ints = hole_ints + opp_hole_ints
        board_payoffs: list[list[float]] = []
        sole_winner: list[int | None] = []

        for j in range(n_boards):
            scores = [
                _best_score(all_hole_ints[p], sim_boards[j])[0]
                for p in range(n_total_hands)
            ]
            _, winners = _board_winners(scores)
            share = 1.0 / len(winners)
            payoffs = [0.0] * n_total_hands
            for w in winners:
                payoffs[w] = share
            board_payoffs.append(payoffs)
            sole_winner.append(winners[0] if len(winners) == 1 else None)

            for p in range(n_players):
                board_payoff_sum[j][p] += payoffs[p]
                if p in winners:
                    if len(winners) == 1:
                        wins[j][p] += 1
                    else:
                        ties[j][p] += 1
            for p in range(n_players, n_total_hands):
                opp_payoff_sum += payoffs[p] / n_boards
                if p in winners:
                    if len(winners) == 1:
                        opp_wins[j] += 1
                    else:
                        opp_ties[j] += 1

        combineds = [
            sum(board_payoffs[j][p] for j in range(n_boards)) / n_boards
            for p in range(n_players)
        ]
        for p in range(n_players):
            payoff_sum[p] += combineds[p]
            payoff_sumsq[p] += combineds[p] * combineds[p]

        if double_board and sole_winner[0] is not None and sole_winner[0] == sole_winner[1]:
            if sole_winner[0] < n_players:
                scoops[sole_winner[0]] += 1

        if weight_active and rollout_weight > 0.0:
            for p in range(n_players):
                for j in range(n_boards):
                    w_board_payoff_sum[j][p] += (
                        rollout_weight * board_payoffs[j][p]
                    )
                w_payoff_sum[p] += rollout_weight * combineds[p]
            if (
                double_board
                and sole_winner[0] is not None
                and sole_winner[0] == sole_winner[1]
                and sole_winner[0] < n_players
            ):
                w_scoops[sole_winner[0]] += rollout_weight

    players: list[PlayerEquity] = []
    for p in range(n_players):
        equity = payoff_sum[p] / num_simulations
        mean_sq = payoff_sumsq[p] / num_simulations
        var = max(mean_sq - equity * equity, 0.0)
        se = math.sqrt(var / num_simulations) if num_simulations > 1 else 0.0
        margin = _Z_95 * se
        eq_b1 = board_payoff_sum[0][p] / num_simulations
        eq_b2 = board_payoff_sum[1][p] / num_simulations if double_board else eq_b1
        players.append(
            PlayerEquity(
                wins_board1=wins[0][p],
                ties_board1=ties[0][p],
                wins_board2=wins[1][p] if double_board else 0,
                ties_board2=ties[1][p] if double_board else 0,
                equity_board1=eq_b1,
                equity_board2=eq_b2,
                equity=equity,
                equity_ci_low=max(0.0, equity - margin),
                equity_ci_high=min(1.0, equity + margin),
                scoops=scoops[p] if double_board else 0,
                scoop_rate=(scoops[p] / num_simulations) if double_board else 0.0,
            )
        )

    unknown_summary: UnknownOpponents | None = None
    if unknown_opponents:
        unknown_summary = UnknownOpponents(
            count=unknown_opponents,
            total_wins_board1=opp_wins[0],
            total_ties_board1=opp_ties[0],
            total_wins_board2=opp_wins[1] if double_board else 0,
            total_ties_board2=opp_ties[1] if double_board else 0,
            per_opponent_equity=opp_payoff_sum / (unknown_opponents * num_simulations),
        )

    range_weighted: tuple[WeightedEquity, ...] | None = None
    range_ess: float | None = None
    if weight_active and w_sum > 0.0:
        range_ess = (w_sum * w_sum / w_sumsq) if w_sumsq > 0.0 else 0.0
        range_weighted = tuple(
            WeightedEquity(
                equity_board1=w_board_payoff_sum[0][p] / w_sum,
                equity_board2=(
                    w_board_payoff_sum[1][p] / w_sum if double_board
                    else w_board_payoff_sum[0][p] / w_sum
                ),
                equity=w_payoff_sum[p] / w_sum,
                scoop_rate=(w_scoops[p] / w_sum) if double_board else 0.0,
            )
            for p in range(n_players)
        )

    return SimulationResult(
        simulations=num_simulations,
        seed=seed,
        double_board=double_board,
        players=tuple(players),
        unknown_opponents=unknown_summary,
        range_weighted=range_weighted,
        range_ess=range_ess,
    )
