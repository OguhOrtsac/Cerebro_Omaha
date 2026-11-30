"""Análisis de equipo: 2 o 3 manos conocidas contra el resto de la mesa.

Generaliza ``analyze_pair`` a equipos de **2 o 3 héroes**: todas las
manos del equipo son conocidas y por tanto están bloqueadas (ninguna
de esas cartas puede salir en manos rivales ni en los boards). Con 3
héroes en PLO5 se conocen 15 de las 52 cartas: casi un tercio del mazo
está fuera antes de repartir a los rivales, y eso cambia las equities
aunque los héroes no coordinen nada. Es cálculo local de
probabilidades: recibe las cartas como datos, no se conecta a ninguna
sala.

En cada simulación se reparten manos aleatorias a ``num_opponents``
rivales desde el mazo remanente (el mazo completo menos las cartas de
todas las manos héroe y las cartas conocidas de los boards) y se
completan los boards. Las manos rivales tienen el mismo tamaño que
las héroe.

Definiciones exactas de las métricas
------------------------------------
El «payoff» de un jugador es la fracción del bote total que se lleva.
En board simple el payoff es la parte del bote único (ganar = 1,
empatar entre n ganadores = 1/n). En doble board el bote se parte en
dos medios botes y el payoff total es el promedio de los shares de
ambos boards, como en ``analyze_pair``.

- ``equity_per_hero``: payoff medio de cada héroe (lista, en el orden
  de ``hero_hands``).
- ``joint_equity``: fracción media del bote que gana el equipo:
  esperanza de la suma de payoffs de los héroes (igual a la suma de
  ``equity_per_hero``).
- ``prob_any_hero_scores``: probabilidad de que **al menos un héroe**
  se lleve algo del bote (payoff > 0).
- ``prob_two_or_more_score``: probabilidad de que **al menos dos
  héroes** se lleven algo (payoff > 0 cada uno). En board simple con
  2 héroes coincide con el ``prob_both_score`` de ``analyze_pair``
  (ambos entre los ganadores, es decir, empate entre ellos); en doble
  board es la versión débil «ambos cobran algo», distinta del
  ``prob_both_score`` de la pareja (que exige medio bote por cabeza).
- ``prob_team_scoop``: solo en doble board: probabilidad de que el
  equipo se lleve el bote completo (suma de payoffs de los héroes
  = 1, ningún rival cobra nada). En board simple es ``None``.
- ``equity_per_hero_per_board``: solo en doble board: lista por board
  de la lista por héroe con el share medio dentro de ese medio bote.
  En board simple es ``None``.
- ``equity_per_opponent`` (extra, para conservación): payoff medio de
  un rival desconocido. Por construcción, en cada simulación los
  payoffs de todos los jugadores suman exactamente 1, así que
  ``sum(equity_per_hero) + num_opponents * equity_per_opponent == 1``
  salvo error de punto flotante.

Con 2 héroes y la misma semilla, los resultados coinciden con
``analyze_pair`` en las métricas comunes (el bucle de simulación
consume el generador aleatorio en el mismo orden); hay un test de
regresión cruzada que lo fija. Con semilla fija todo es reproducible.
"""

from __future__ import annotations

import random
from typing import Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .evaluator import _best_score
from .pair import _parse_boards

_EPS = 1e-9


def analyze_team(
    hero_hands: Sequence[Sequence[CardLike]],
    boards: Sequence[Sequence[CardLike]] | Sequence[CardLike] | None = None,
    num_opponents: int = 1,
    simulations: int = 10000,
    seed: int | None = None,
) -> dict:
    """Equity conjunta de un equipo de 2 o 3 manos conocidas.

    ``hero_hands``: 2 o 3 manos, cada una de 4, 5 o 6 cartas y todas
    del mismo tamaño (la misma variante). ``boards``: None (preflop,
    board simple) o 1 o 2 boards parciales/completos coherentes con
    la variante; también se acepta un board simple como lista plana.
    ``num_opponents``: rivales desconocidos, de 1 a 8. Las
    definiciones exactas de cada métrica devuelta están en el
    docstring del módulo.
    """
    if len(hero_hands) not in (2, 3):
        raise InvalidCardError(
            f"analyze_team requiere 2 o 3 manos héroe; "
            f"recibidas: {len(hero_hands)}"
        )
    hands: list[tuple[Card, ...]] = []
    for i, hand in enumerate(hero_hands):
        cards = as_cards(hand)
        if len(cards) not in (4, 5, 6):
            raise InvalidCardError(
                f"la mano del héroe {i + 1}: analyze_team cubre manos "
                f"de 4, 5 o 6 cartas; recibidas: {len(cards)}"
            )
        hands.append(cards)
    if len({len(h) for h in hands}) != 1:
        raise InvalidCardError(
            f"Todas las manos héroe deben ser del mismo tamaño (la "
            f"misma variante); recibidas: {[len(h) for h in hands]}"
        )
    hand_size = len(hands[0])
    n_heroes = len(hands)

    board_list = _parse_boards(boards)
    double_board = len(board_list) == 2

    if not isinstance(num_opponents, int) or isinstance(num_opponents, bool):
        raise InvalidCardError(f"num_opponents debe ser un entero: {num_opponents!r}")
    if not 1 <= num_opponents <= 8:
        raise InvalidCardError(
            f"num_opponents debe estar entre 1 y 8; recibido: {num_opponents}"
        )
    if simulations < 1:
        raise InvalidCardError(f"simulations debe ser >= 1; recibido: {simulations}")

    # Bloqueo total de conocidas: manos héroe + boards, sin duplicadas.
    all_known: list[Card] = [c for h in hands for c in h]
    for b in board_list:
        all_known.extend(b)
    ensure_no_duplicates(all_known, "las cartas conocidas (manos héroe + boards)")

    used = set(all_known)
    remaining_cards: list[Card] = [c for c in FULL_DECK if c not in used]
    remaining_ints: list[int] = [c.treys_int for c in remaining_cards]

    cards_needed = num_opponents * hand_size + sum(5 - len(b) for b in board_list)
    if cards_needed > len(remaining_cards):
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan {cards_needed} "
            f"(rivales + completar boards) y quedan {len(remaining_cards)}."
        )

    n_boards = 2 if double_board else 1
    n_players = n_heroes + num_opponents
    hole_ints = [[c.treys_int for c in h] for h in hands]
    known_board_ints = [[c.treys_int for c in b] for b in board_list]

    payoff_sum = [0.0] * n_heroes  # equity combinada (bote total)
    opp_payoff_sum = 0.0  # suma sobre todos los rivales (conservación)
    board_share_sum = [[0.0] * n_heroes for _ in range(n_boards)]
    count_any_scores = 0
    count_two_or_more = 0
    count_team_scoop = 0

    rng = random.Random(seed)

    for _ in range(simulations):
        deck = remaining_ints[:]
        rng.shuffle(deck)
        pos = 0

        opp_hole_ints: list[list[int]] = []
        for _ in range(num_opponents):
            opp_hole_ints.append(deck[pos : pos + hand_size])
            pos += hand_size

        sim_boards: list[list[int]] = []
        for j in range(n_boards):
            need = 5 - len(known_board_ints[j])
            sim_boards.append(known_board_ints[j] + deck[pos : pos + need])
            pos += need

        all_hole_ints = hole_ints + opp_hole_ints

        # share de cada jugador dentro de cada board (1 = se lleva ese
        # board entero; en doble board ese board vale medio bote).
        shares: list[list[float]] = []
        for j in range(n_boards):
            scores = [
                _best_score(all_hole_ints[p], sim_boards[j])[0]
                for p in range(n_players)
            ]
            best = min(scores)
            winners = [p for p, s in enumerate(scores) if s == best]
            share = 1.0 / len(winners)
            row = [0.0] * n_players
            for w in winners:
                row[w] = share
            shares.append(row)

        hero_payoff = [
            sum(shares[j][h] for j in range(n_boards)) / n_boards
            for h in range(n_heroes)
        ]
        for h in range(n_heroes):
            payoff_sum[h] += hero_payoff[h]
            for j in range(n_boards):
                board_share_sum[j][h] += shares[j][h]
        for p in range(n_heroes, n_players):
            opp_payoff_sum += (
                sum(shares[j][p] for j in range(n_boards)) / n_boards
            )

        scoring = sum(1 for x in hero_payoff if x > _EPS)
        if scoring >= 1:
            count_any_scores += 1
        if scoring >= 2:
            count_two_or_more += 1
        if double_board and sum(hero_payoff) >= 1.0 - _EPS:
            count_team_scoop += 1

    result: dict = {
        "simulations": simulations,
        "seed": seed,
        "double_board": double_board,
        "hand_size": hand_size,
        "num_heroes": n_heroes,
        "num_opponents": num_opponents,
        "equity_per_hero": [s / simulations for s in payoff_sum],
        "joint_equity": sum(payoff_sum) / simulations,
        "equity_per_opponent": opp_payoff_sum / (num_opponents * simulations),
        "prob_any_hero_scores": count_any_scores / simulations,
        "prob_two_or_more_score": count_two_or_more / simulations,
        "prob_team_scoop": (
            count_team_scoop / simulations if double_board else None
        ),
        "equity_per_hero_per_board": (
            [
                [board_share_sum[j][h] / simulations for h in range(n_heroes)]
                for j in range(n_boards)
            ]
            if double_board
            else None
        ),
    }
    return result
