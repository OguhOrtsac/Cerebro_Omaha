"""Evaluador de la mejor mano de Omaha (regla exacta: 2 de mano + 3 de board).

Corrige el problema de fondo del código original sin repetir su costo:
las cartas se convierten al formato de ``treys`` una sola vez y los
índices de las combinaciones se precalculan por tamaño de mano. Nada de
parsear texto ni de try/except que salten combinaciones en silencio:
toda entrada inválida se rechaza antes de evaluar.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Iterator, Sequence

from treys import Evaluator

from .cards import (
    Card,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
    validate_board,
    validate_hole,
)

_EVALUATOR = Evaluator()

# Índices precalculados: (n_cartas_mano) -> pares de la mano x tercias del board
_COMBINATION_INDEX: dict[int, tuple[tuple[int, ...], ...]] = {}


def combination_indices(hole_size: int) -> tuple[tuple[int, ...], ...]:
    """Índices (sobre mano+board concatenados) de cada combinación 2+3."""
    if hole_size not in _COMBINATION_INDEX:
        hole_pairs = tuple(combinations(range(hole_size), 2))
        board_triples = tuple(combinations(range(hole_size, hole_size + 5), 3))
        _COMBINATION_INDEX[hole_size] = tuple(
            hp + bt for hp in hole_pairs for bt in board_triples
        )
    return _COMBINATION_INDEX[hole_size]


def generate_valid_combinations(
    hole: Sequence[Card | str], board: Sequence[Card | str]
) -> Iterator[tuple[Card, ...]]:
    """Todas las manos de 5 que usan exactamente 2 de la mano y 3 del board.

    Con mano de 6 y board de 5 son C(6,2) x C(5,3) = 150 combinaciones.
    """
    hole_cards = as_cards(hole)
    board_cards = as_cards(board)
    validate_hole(hole_cards)
    if len(board_cards) != 5:
        raise InvalidCardError(
            f"Para generar combinaciones el board debe tener 5 cartas; "
            f"recibidas: {len(board_cards)}"
        )
    validate_board(board_cards)
    ensure_no_duplicates(hole_cards + board_cards, "mano + board")
    combined = hole_cards + board_cards
    for idx in combination_indices(len(hole_cards)):
        yield tuple(combined[i] for i in idx)


def evaluate_five(cards: Sequence[Card | str]) -> int:
    """Puntuación treys de una mano de exactamente 5 cartas (menor = mejor)."""
    five = as_cards(cards)
    if len(five) != 5:
        raise InvalidCardError(
            f"evaluate_five requiere exactamente 5 cartas; recibidas: {len(five)}"
        )
    ensure_no_duplicates(five, "la mano de 5 cartas")
    return _EVALUATOR.evaluate([], [c.treys_int for c in five])


@dataclass(frozen=True)
class BestHand:
    cards: tuple[Card, ...]
    score: int  # puntuación treys (menor es mejor)
    rank_class: int  # 1 = escalera de color ... 9 = carta alta
    rank_name: str


def _best_score(hole_ints: Sequence[int], board_ints: Sequence[int]) -> tuple[int, tuple[int, ...]]:
    combined = list(hole_ints) + list(board_ints)
    evaluate = _EVALUATOR.evaluate
    best_score = 7463  # peor puntuación posible en treys + 1
    best_idx: tuple[int, ...] | None = None
    for idx in combination_indices(len(hole_ints)):
        score = evaluate(
            [],
            [combined[idx[0]], combined[idx[1]], combined[idx[2]], combined[idx[3]], combined[idx[4]]],
        )
        if score < best_score:
            best_score = score
            best_idx = idx
            if best_score == 1:  # escalera real: no se puede mejorar
                break
    assert best_idx is not None
    return best_score, best_idx


def best_hand(hole: Sequence[Card | str], board: Sequence[Card | str]) -> BestHand:
    """Mejor mano de Omaha para manos de 4, 5 o 6 cartas y board de 5."""
    hole_cards = as_cards(hole)
    board_cards = as_cards(board)
    validate_hole(hole_cards)
    if len(board_cards) != 5:
        raise InvalidCardError(
            f"best_hand requiere un board de 5 cartas; recibidas: {len(board_cards)}"
        )
    validate_board(board_cards)
    ensure_no_duplicates(hole_cards + board_cards, "mano + board")

    score, idx = _best_score(
        [c.treys_int for c in hole_cards], [c.treys_int for c in board_cards]
    )
    combined = hole_cards + board_cards
    chosen = tuple(combined[i] for i in idx)
    rank_class = _EVALUATOR.get_rank_class(score)
    return BestHand(
        cards=chosen,
        score=score,
        rank_class=rank_class,
        rank_name=_EVALUATOR.class_to_string(rank_class),
    )
