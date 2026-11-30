"""Análisis de pareja: dos manos conocidas contra el resto de la mesa.

Mide, con las dos manos de los dos asientos propios conocidas (y por
tanto bloqueadas: ninguna de esas cartas puede salir en manos rivales
ni en los boards), si **entre los dos** logran ganar contra los
asientos desconocidos restantes. Es cálculo local de probabilidades:
recibe las cartas como datos, no se conecta a ninguna sala.

En cada simulación se reparten manos aleatorias a ``num_opponents``
rivales desde el mazo remanente (el mazo completo menos las cartas de
ambas manos héroe y las cartas conocidas de los boards) y se completan
los boards. Las manos rivales tienen el mismo tamaño que las héroe.

Definiciones exactas de las métricas
------------------------------------
Notación por simulación: el «payoff» de un jugador es la fracción del
bote total que se lleva.

**Board simple** (el bote se decide en un solo board; los ganadores —
la(s) mejor(es) mano(s)— se reparten el bote a partes iguales):

- ``equity_hero1`` / ``equity_hero2``: payoff medio de cada héroe
  (ganar en solitario = 1; empatar entre n ganadores = 1/n).
- ``prob_any_hero_wins``: probabilidad de que **al menos un héroe
  quede entre los ganadores del bote** (gane o empate):
  P(payoff_1 > 0 o payoff_2 > 0).
- ``prob_any_hero_scores``: idéntica a ``prob_any_hero_wins`` en board
  simple (se incluye por simetría con el doble board).
- ``prob_both_score``: probabilidad de que **ambos héroes queden
  entre los ganadores del bote**. En board simple esto solo puede
  ocurrir si empatan entre sí (con o sin rivales también en el
  reparto): ningún héroe puede «ganar por su cuenta» y que el otro
  también puntúe, porque hay un solo bote y un solo conjunto de
  ganadores.
- ``prob_pair_scoop``: probabilidad de que **la pareja se lleve el
  bote completo**: P(payoff_1 + payoff_2 = 1), es decir, ningún rival
  queda entre los ganadores. Incluye el caso de que un solo héroe
  gane en solitario.

**Doble board** (el bote se parte en dos medios botes, uno por board;
en cada board los ganadores se reparten ese medio bote a partes
iguales, así que el payoff total de un jugador es
``0.5 * share_board1 + 0.5 * share_board2``, con share en [0, 1]):

- ``equity_hero1`` / ``equity_hero2``: payoff medio sobre el bote
  total (promedio de los shares de ambos boards, como en el
  simulador). ``equity_pair`` = suma de ambas.
- ``equity_hero{i}_board{j}``: share medio del héroe i **dentro del
  medio bote del board j** (0..1; la equity total es el promedio de
  las dos).
- ``prob_any_hero_wins``: probabilidad de que **al menos un héroe se
  lleve al menos medio bote**: P(payoff_1 >= 0.5 o payoff_2 >= 0.5).
  Ganar un board en solitario ya suma 0.5; empatar los dos boards
  entre dos también puede sumar 0.5 (0.25 + 0.25).
- ``prob_any_hero_scores``: probabilidad de que al menos un héroe se
  lleve **algo** del bote (payoff > 0 en al menos un board). Es la
  versión débil de la anterior; se incluye para no perder el dato.
- ``prob_both_score``: probabilidad de que **cada héroe se lleve al
  menos medio bote, o de que uno de los dos haga scoop**:
  P( (payoff_1 >= 0.5 y payoff_2 >= 0.5) o scoop de un héroe ).
  Como todos los payoffs suman 1, «ambos >= 0.5» obliga a que cada
  uno se lleve exactamente medio bote y los rivales nada; el scoop
  se incluye porque en ese caso el bote completo es de la pareja
  aunque el otro héroe no se lleve nada directamente.
- ``prob_pair_scoop``: probabilidad de que **entre los dos se lleven
  el bote completo**: P(payoff_1 + payoff_2 = 1), es decir, ningún
  rival se lleva nada en ningún board. Incluye el scoop individual
  y el reparto «un board para cada héroe».
- ``prob_hero1_scoop`` / ``prob_hero2_scoop``: probabilidad de que
  ese héroe gane **ambos boards en solitario** (sin empate en
  ninguno), la definición de scoop del simulador.

Todas las probabilidades y equities están en [0, 1]. Con semilla fija
el resultado es reproducible.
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
    validate_board,
)
from .evaluator import _best_score

_EPS = 1e-9


def _parse_boards(
    boards: Sequence[Sequence[CardLike]] | Sequence[CardLike] | None,
) -> list[tuple[Card, ...]]:
    """Normaliza ``boards`` a una lista de 1 o 2 boards (tuplas de Card).

    Acepta: None (preflop, board simple sin cartas conocidas), una
    lista de 1 o 2 boards, o —por comodidad— un solo board dado como
    lista plana de cartas.
    """
    if boards is None:
        return [()]
    boards_seq = list(boards)
    if len(boards_seq) == 0:
        raise InvalidCardError(
            "'boards' no puede ser una lista vacía: dé None (preflop) "
            "o una lista de 1 o 2 boards."
        )
    if all(isinstance(c, (str, Card)) for c in boards_seq):
        board_list = [as_cards(boards_seq)]  # board simple en lista plana
    else:
        if len(boards_seq) not in (1, 2):
            raise InvalidCardError(
                f"'boards' debe contener 1 o 2 boards; recibidos: {len(boards_seq)}"
            )
        board_list = [as_cards(b) for b in boards_seq]  # type: ignore[arg-type]
    for j, b in enumerate(board_list):
        validate_board(b, context=f"el board {j + 1}" if len(board_list) == 2 else "el board")
    return board_list


def analyze_pair(
    hero_hands: Sequence[Sequence[CardLike]],
    boards: Sequence[Sequence[CardLike]] | Sequence[CardLike] | None = None,
    num_opponents: int = 4,
    simulations: int = 2000,
    seed: int | None = None,
) -> dict:
    """Equity conjunta de una pareja de manos conocidas contra rivales.

    ``hero_hands``: exactamente 2 manos, cada una de 5 o 6 cartas y
    ambas del mismo tamaño (PLO5 o PLO6). ``boards``: None (preflop,
    board simple) o 1 o 2 boards parciales/completos coherentes con
    la variante. ``num_opponents``: rivales desconocidos, de 1 a 8.
    Las definiciones exactas de cada métrica devuelta están en el
    docstring del módulo.
    """
    if len(hero_hands) != 2:
        raise InvalidCardError(
            f"analyze_pair requiere exactamente 2 manos héroe; "
            f"recibidas: {len(hero_hands)}"
        )
    hands: list[tuple[Card, ...]] = []
    for i, hand in enumerate(hero_hands):
        cards = as_cards(hand)
        if len(cards) not in (5, 6):
            raise InvalidCardError(
                f"la mano del héroe {i + 1}: analyze_pair cubre PLO5/PLO6 "
                f"(5 o 6 cartas); recibidas: {len(cards)}"
            )
        hands.append(cards)
    if len(hands[0]) != len(hands[1]):
        raise InvalidCardError(
            f"Ambas manos héroe deben ser del mismo tamaño (la misma "
            f"variante); recibidas: {len(hands[0])} y {len(hands[1])}"
        )
    hand_size = len(hands[0])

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
    n_players = 2 + num_opponents
    hole_ints = [[c.treys_int for c in h] for h in hands]
    known_board_ints = [[c.treys_int for c in b] for b in board_list]

    payoff_sum = [0.0, 0.0]  # equity combinada (bote total) por héroe
    board_share_sum = [[0.0, 0.0] for _ in range(n_boards)]  # [board][héroe]
    count_any_wins = 0
    count_any_scores = 0
    count_both_score = 0
    count_pair_scoop = 0
    hero_scoops = [0, 0]  # solo doble board: ambos boards en solitario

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
        sole_winner: list[int | None] = []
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
            sole_winner.append(winners[0] if len(winners) == 1 else None)

        hero_payoff = [
            sum(shares[j][h] for j in range(n_boards)) / n_boards for h in range(2)
        ]
        for h in range(2):
            payoff_sum[h] += hero_payoff[h]
            for j in range(n_boards):
                board_share_sum[j][h] += shares[j][h]

        if double_board:
            hero_scoop = [
                sole_winner[0] is not None and sole_winner[0] == sole_winner[1] == h
                for h in range(2)
            ]
            for h in range(2):
                if hero_scoop[h]:
                    hero_scoops[h] += 1
            if hero_payoff[0] > _EPS or hero_payoff[1] > _EPS:
                count_any_scores += 1
            if hero_payoff[0] >= 0.5 - _EPS or hero_payoff[1] >= 0.5 - _EPS:
                count_any_wins += 1
            if (
                hero_payoff[0] >= 0.5 - _EPS and hero_payoff[1] >= 0.5 - _EPS
            ) or hero_scoop[0] or hero_scoop[1]:
                count_both_score += 1
        else:
            if hero_payoff[0] > _EPS or hero_payoff[1] > _EPS:
                count_any_wins += 1
                count_any_scores += 1
            if hero_payoff[0] > _EPS and hero_payoff[1] > _EPS:
                count_both_score += 1

        if hero_payoff[0] + hero_payoff[1] >= 1.0 - _EPS:
            count_pair_scoop += 1

    result: dict = {
        "simulations": simulations,
        "seed": seed,
        "double_board": double_board,
        "hand_size": hand_size,
        "num_opponents": num_opponents,
        "equity_hero1": payoff_sum[0] / simulations,
        "equity_hero2": payoff_sum[1] / simulations,
        "equity_pair": (payoff_sum[0] + payoff_sum[1]) / simulations,
        "prob_any_hero_wins": count_any_wins / simulations,
        "prob_any_hero_scores": count_any_scores / simulations,
        "prob_both_score": count_both_score / simulations,
        "prob_pair_scoop": count_pair_scoop / simulations,
    }
    if double_board:
        result["equity_hero1_board1"] = board_share_sum[0][0] / simulations
        result["equity_hero1_board2"] = board_share_sum[1][0] / simulations
        result["equity_hero2_board1"] = board_share_sum[0][1] / simulations
        result["equity_hero2_board2"] = board_share_sum[1][1] / simulations
        result["prob_hero1_scoop"] = hero_scoops[0] / simulations
        result["prob_hero2_scoop"] = hero_scoops[1] / simulations
    return result
