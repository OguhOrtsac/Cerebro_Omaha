"""Banco local de Texas Hold'em: mesa de 6 asientos, NO-LIMIT, 2 cartas.

Simulación 100 % local, en una sola máquina: sin red, sin gráficos,
sin lectura de pantallas y sin conexión a ninguna sala. Su propósito
es MEDIR cerebros de Hold'em entre sí: el nuestro
(``holdem_brain.decide_holdem``) y perfiles externos portados
(p. ej. los perfiles Holdem de Shanky), asiento contra asiento y con
conservación exacta de fichas.

Por qué un módulo nuevo y no reusar ``table.Table``: la mesa de Omaha
está acoplada a su juego en los dos puntos que definen las reglas —
su ``settle_pots`` puntúa con la regla de Omaha (exactamente 2 de
mano + 3 de board, vía ``evaluator._best_score``) y sus estados son
los de ``brain`` (manos de 5/6 cartas) — así que ``table.py`` queda
intacto y este módulo REUTILIZA su lógica de botes: capas de
aportación (side pots), reparto de empates con el resto de centavos
de uno en uno a los ganadores en orden de asiento, y la máquina de
calles y de reapertura de la acción. La única diferencia de reparto
es la puntuación: aquí manda la mejor 5 de 7 de Hold'em
(``holdem._holdem_score``) sobre un solo board.

Reglas de la mesa (simplificado pero consistente; la corrección del
dinero manda sobre el realismo fino, igual que en el banco Omaha):

- No-limit Hold'em, 6 asientos, ciegas 0.5/1, stacks reiniciados a
  100 ciegas al inicio de CADA mano (cada mano es una medición
  independiente; el resultado de la tanda es la suma de deltas).
- Sin rake, sin straddles, sin cartas quemadas, sin time banks.
- Botón rotando por asiento; orden de acción estándar 6-max.
- All-ins con botes laterales (side pots) por capas de aportación.
- Cualquier aumento del bote por igualar reabre la acción para quien
  no haya igualado la apuesta vigente (no se modela la regla fina de
  «un all-in corto no reabre»).
- Dinero interno en centavos enteros (ciega grande = 100): la
  conservación de fichas es exacta, sin error de punto flotante.

Quién decide en cada asiento: un «decididor» con la firma
``decide(state, num_simulations, seed) -> Decision``. Sin
decididores explícitos, todos los asientos usan nuestro cerebro con
perfiles de ``holdem_brain`` (por defecto 0 y 1 EQUILIBRADO y los
rivales en ciclo SEGURO/EQUILIBRADO/AGRESIVO/EQUILIBRADO, como en el
banco Omaha). Un perfil externo solo necesita cumplir esa firma para
sentarse: ese es el enchufe de los puertos de Shanky.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from random import Random
from typing import Callable, Sequence

from .brain import Action, Decision
from .cards import FULL_DECK, Card, InvalidCardError
from .holdem import _holdem_score
from .semillas import OrdinalesDecision, mezclar_semilla, semilla_decision
from .holdem_brain import (
    BET_LIMIT_NO_LIMIT,
    HoldemDecisionState,
    decide_holdem,
    holdem_limits,
)

BB_CENTS = 100  # ciega grande = 1.0 unidad = 100 centavos
SB_CENTS = 50
NUM_SEATS = 6

_POSITION_NAMES = ("BTN", "SB", "BB", "UTG", "MP", "CO")

#: Firma de un decididor de asiento: (estado, simulaciones, semilla).
Decider = Callable[[HoldemDecisionState, int, int], Decision]


def make_brain_decider(profile: str) -> Decider:
    """Decididor que envuelve nuestro cerebro con un perfil dado."""

    def _decide(
        state: HoldemDecisionState, num_simulations: int, seed: int
    ) -> Decision:
        return decide_holdem(
            state, num_simulations=num_simulations, seed=seed, profile=profile
        )

    return _decide


def settle_pots_holdem(
    contributions: Sequence[int],
    folded: Sequence[bool],
    holes: Sequence[Sequence[Card]],
    board: Sequence[Card],
) -> list[int]:
    """Reparte el bote de Hold'em con side pots por capas de aportación.

    Misma lógica de capas que ``table.settle_pots`` (que no se toca):
    por cada nivel de aportación se forma un bote con quienes lo
    alcanzaron, elegibles solo los no retirados que contribuyeron a
    ese nivel; empates repartidos con el resto de centavos de uno en
    uno a los ganadores en orden de asiento. La suma devuelta es
    exactamente ``sum(contributions)``. La puntuación es la mejor 5
    de 7 de Hold'em sobre el board único (completo si hay showdown).
    """
    n = len(contributions)
    payouts = [0] * n
    total = sum(contributions)
    live = [s for s in range(n) if not folded[s]]
    if total == 0:
        return payouts
    if len(live) == 1:
        payouts[live[0]] = total
        return payouts
    if len(board) != 5:
        raise InvalidCardError(
            f"settle_pots_holdem con showdown requiere el board completo "
            f"(5 cartas); recibidas: {len(board)}"
        )

    board_ints = [c.treys_int for c in board]
    worst = 7463  # peor que cualquier puntuación real de treys
    scores = [
        _holdem_score([c.treys_int for c in holes[s]], board_ints)
        if not folded[s]
        else worst
        for s in range(n)
    ]

    levels = sorted({c for c in contributions if c > 0})
    prev = 0
    for level in levels:
        contributors = [s for s in range(n) if contributions[s] >= level]
        amount = (level - prev) * len(contributors)
        prev = level
        eligible = [s for s in contributors if not folded[s]]
        if not eligible:  # red de seguridad; en juego correcto no ocurre
            eligible = live[:]
        best = min(scores[s] for s in eligible)
        winners = sorted(s for s in eligible if scores[s] == best)
        share, remainder = divmod(amount, len(winners))
        for i, w in enumerate(winners):
            payouts[w] += share + (1 if i < remainder else 0)
    return payouts


@dataclass(frozen=True)
class HoldemHandOutcome:
    deltas_cents: tuple[int, ...]  # neto por asiento en esta mano
    payouts_cents: tuple[int, ...]
    showdown: bool


@dataclass
class _HandContext:
    button: int
    holes: list[tuple[Card, ...]]
    stacks: list[int]
    folded: list[bool]
    hand_contrib: list[int]
    street_contrib: list[int]
    acted: list[bool]
    board: list[Card]
    current_bet: int
    last_raise_cents: int | None
    deck: list[Card]
    deck_pos: int
    hand_no: int
    # Liga de cash (2026-12-14): stacks iniciales de ESTA mano por
    # asiento (sesiones con stacks persistentes). Vacío = disciplina
    # clásica; la conservación se verifica contra la suma cuando
    # viene llena. Identidad a stacks iguales probada por tests.
    start_stacks: list[int] | None = None


class HoldemTable:
    """Mesa de Hold'em de 6 asientos que juega manos completas."""

    def __init__(
        self,
        *,
        seed: int = 0,
        decision_simulations: int = 60,
        start_stack_bb: float = 100.0,
        deciders: dict[int, Decider] | None = None,
        profiles: dict[int, str] | None = None,
        check_invariants: bool = False,
    ) -> None:
        self.seed = seed
        self.decision_simulations = decision_simulations
        self.start_stack_cents = int(round(start_stack_bb * BB_CENTS))
        self.check_invariants = check_invariants
        self._decision_ordinals = OrdinalesDecision()

        profiles = profiles or {}
        default_cycle = {
            0: "EQUILIBRADO",
            1: "EQUILIBRADO",
            2: "SEGURO",
            3: "EQUILIBRADO",
            4: "AGRESIVO",
            5: "EQUILIBRADO",
        }
        self.deciders: dict[int, Decider] = {}
        self.decider_labels: dict[int, str] = {}
        for seat in range(NUM_SEATS):
            if deciders and seat in deciders:
                self.deciders[seat] = deciders[seat]
                self.decider_labels[seat] = "externo"
            else:
                profile = profiles.get(seat, default_cycle[seat])
                self.deciders[seat] = make_brain_decider(profile)
                self.decider_labels[seat] = f"cerebro {profile}"

    # -- utilidades internas -------------------------------------------------

    def _assert_conserved(self, ctx: _HandContext) -> None:
        if not self.check_invariants:
            return
        total = sum(ctx.stacks) + sum(ctx.hand_contrib)
        expected = (
            sum(ctx.start_stacks)
            if ctx.start_stacks
            else NUM_SEATS * self.start_stack_cents
        )
        assert total == expected, (
            f"Conservación violada: stacks+bote={total} != {expected}"
        )

    def _decision_seed(self, hand_no: int, street_index: int, seat: int) -> int:
        # A-186: pura por spot; ordinal solo de este asiento/calle/mano.
        ordinal = self._decision_ordinals.siguiente(hand_no, street_index, seat)
        return semilla_decision(
            self.seed, hand_no, street_index, seat, ordinal,
            dominio="holdem-cash-cerebro",
        )

    # -- flujo de la mano ----------------------------------------------------

    def play_hand(
        self,
        button: int,
        hand_no: int = 0,
        start_stacks_cents: list[int] | None = None,
    ) -> HoldemHandOutcome:
        self._decision_ordinals.nueva_mano()
        deck = list(FULL_DECK)
        Random(mezclar_semilla(
            self.seed, hand_no, dominio="holdem-cash-mazo")).shuffle(deck)
        holes: list[tuple[Card, ...]] = []
        pos = 0
        for _ in range(NUM_SEATS):
            holes.append(tuple(deck[pos : pos + 2]))
            pos += 2

        if start_stacks_cents is None:
            start_stacks = [self.start_stack_cents] * NUM_SEATS
        else:
            start_stacks = [int(x) for x in start_stacks_cents]
            if len(start_stacks) != NUM_SEATS or any(
                x < 0 for x in start_stacks
            ):
                raise ValueError(
                    "start_stacks_cents debe traer un stack >= 0 "
                    f"por asiento ({NUM_SEATS})"
                )

        ctx = _HandContext(
            button=button,
            holes=holes,
            stacks=list(start_stacks),
            start_stacks=list(start_stacks),
            folded=[False] * NUM_SEATS,
            hand_contrib=[0] * NUM_SEATS,
            street_contrib=[0] * NUM_SEATS,
            acted=[False] * NUM_SEATS,
            board=[],
            current_bet=0,
            last_raise_cents=None,
            deck=deck,
            deck_pos=pos,
            hand_no=hand_no,
        )

        # Ciegas
        sb_seat = (button + 1) % NUM_SEATS
        bb_seat = (button + 2) % NUM_SEATS
        self._post(ctx, sb_seat, SB_CENTS)
        self._post(ctx, bb_seat, BB_CENTS)
        ctx.current_bet = max(ctx.street_contrib)
        ctx.last_raise_cents = BB_CENTS
        self._assert_conserved(ctx)

        # Preflop
        self._betting_round(ctx, first_actor=(button + 3) % NUM_SEATS, street_index=0)
        self._assert_conserved(ctx)

        # Flop / turn / river
        street_index = 1
        for street_cards in (3, 1, 1):
            if sum(1 for f in ctx.folded if not f) <= 1:
                break
            for _ in range(street_cards):
                ctx.board.append(ctx.deck[ctx.deck_pos])
                ctx.deck_pos += 1
            ctx.street_contrib = [0] * NUM_SEATS
            ctx.acted = [False] * NUM_SEATS
            ctx.current_bet = 0
            ctx.last_raise_cents = None
            self._betting_round(
                ctx, first_actor=(button + 1) % NUM_SEATS, street_index=street_index
            )
            street_index += 1
            self._assert_conserved(ctx)

        live = [s for s in range(NUM_SEATS) if not ctx.folded[s]]
        payouts = settle_pots_holdem(
            ctx.hand_contrib, ctx.folded, ctx.holes, ctx.board
        )
        assert sum(payouts) == sum(ctx.hand_contrib), "El reparto no conserva el bote"
        deltas = tuple(payouts[s] - ctx.hand_contrib[s] for s in range(NUM_SEATS))
        if self.check_invariants:
            final_total = sum(
                ctx.start_stacks[s] + deltas[s] for s in range(NUM_SEATS)
            )
            assert final_total == sum(ctx.start_stacks)
        return HoldemHandOutcome(
            deltas_cents=deltas,
            payouts_cents=tuple(payouts),
            showdown=len(live) > 1,
        )

    def _post(self, ctx: _HandContext, seat: int, amount: int) -> None:
        paid = min(amount, ctx.stacks[seat])
        ctx.stacks[seat] -= paid
        ctx.street_contrib[seat] += paid
        ctx.hand_contrib[seat] += paid

    def _betting_round(
        self, ctx: _HandContext, *, first_actor: int, street_index: int
    ) -> None:
        pointer = first_actor
        while True:
            live = [s for s in range(NUM_SEATS) if not ctx.folded[s]]
            if len(live) <= 1:
                return
            with_chips = [s for s in live if ctx.stacks[s] > 0]
            actor: int | None = None
            if len(with_chips) <= 1:
                if with_chips and ctx.street_contrib[with_chips[0]] < ctx.current_bet:
                    actor = with_chips[0]
                else:
                    return
            else:
                for k in range(NUM_SEATS):
                    s = (pointer + k) % NUM_SEATS
                    if ctx.folded[s] or ctx.stacks[s] == 0:
                        continue
                    if ctx.street_contrib[s] < ctx.current_bet or not ctx.acted[s]:
                        actor = s
                        break
                if actor is None:
                    return
            self._act(ctx, actor, street_index)
            pointer = (actor + 1) % NUM_SEATS

    def _act(self, ctx: _HandContext, seat: int, street_index: int) -> None:
        live_count = sum(1 for f in ctx.folded if not f)
        to_call_cents = ctx.current_bet - ctx.street_contrib[seat]
        state = HoldemDecisionState(
            hand=ctx.holes[seat],
            board=list(ctx.board),
            num_opponents=live_count - 1,
            pot=sum(ctx.hand_contrib) / BB_CENTS,
            to_call=to_call_cents / BB_CENTS,
            hero_stack=ctx.stacks[seat] / BB_CENTS,
            hero_committed=ctx.street_contrib[seat] / BB_CENTS,
            last_raise_size=(
                ctx.last_raise_cents / BB_CENTS
                if ctx.last_raise_cents is not None
                else None
            ),
            big_blind=1.0,
            position=_POSITION_NAMES[(seat - ctx.button) % NUM_SEATS],
            bet_limit=BET_LIMIT_NO_LIMIT,
        )
        limits = holdem_limits(state)
        decision = self.deciders[seat](
            state,
            self.decision_simulations,
            self._decision_seed(ctx.hand_no, street_index, seat),
        )
        max_additional = int(round(limits.max_additional * BB_CENTS))
        stack = ctx.stacks[seat]

        def apply_add(amount: int) -> None:
            amount = max(0, min(amount, stack))
            ctx.stacks[seat] -= amount
            ctx.street_contrib[seat] += amount
            ctx.hand_contrib[seat] += amount

        ctx.acted[seat] = True
        action = decision.action
        if action == Action.FOLD:
            if to_call_cents > 0:
                ctx.folded[seat] = True
            return
        if action == Action.CHECK:
            return
        if action == Action.CALL:
            apply_add(min(to_call_cents, stack))
            return
        # RAISE (o apuesta inicial si current_bet == 0): no-limit, el
        # único tope es el stack; el mínimo sigue la última subida.
        desired = int(round(decision.amount * BB_CENTS))
        desired = min(desired, max_additional, stack)
        new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_cents, stack))  # degradado a call
            return
        min_increment = (
            ctx.last_raise_cents if ctx.current_bet > 0 else BB_CENTS
        ) or BB_CENTS
        min_new_bet = (
            ctx.current_bet + min_increment if ctx.current_bet > 0 else BB_CENTS
        )
        if new_bet < min_new_bet and desired < stack:
            desired = min(min_new_bet - ctx.street_contrib[seat], stack)
            new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_cents, stack))
            return
        increment = new_bet - ctx.current_bet
        apply_add(desired)
        ctx.current_bet = new_bet
        if ctx.last_raise_cents is None or increment >= ctx.last_raise_cents:
            ctx.last_raise_cents = increment


def run_batch_holdem(
    *,
    hands: int = 300,
    seed: int = 0,
    decision_simulations: int = 60,
    profiles: dict[int, str] | None = None,
    deciders: dict[int, Decider] | None = None,
    start_stack_bb: float = 100.0,
    check_invariants: bool = False,
) -> dict:
    """Corre una tanda completa de Hold'em y devuelve el reporte.

    Sin ``deciders``, los asientos usan nuestro cerebro con
    ``profiles`` por asiento (o el reparto por defecto). Con
    ``deciders`` se sientan decididores externos (los puertos de
    perfiles) en los asientos dados. La suma de netos de todos los
    asientos es 0 por construcción: el banco es de suma cero.
    """
    table = HoldemTable(
        seed=seed,
        decision_simulations=decision_simulations,
        start_stack_bb=start_stack_bb,
        deciders=deciders,
        profiles=profiles,
        check_invariants=check_invariants,
    )

    net_cents = [0] * NUM_SEATS
    showdowns = 0
    start = time.perf_counter()
    for hand_no in range(hands):
        outcome = table.play_hand(button=hand_no % NUM_SEATS, hand_no=hand_no)
        for s in range(NUM_SEATS):
            net_cents[s] += outcome.deltas_cents[s]
        if outcome.showdown:
            showdowns += 1
    runtime = time.perf_counter() - start

    def bb(cents: int) -> float:
        return round(cents / BB_CENTS, 2)

    per_seat = []
    for s in range(NUM_SEATS):
        net_bb = bb(net_cents[s])
        per_seat.append(
            {
                "seat": s,
                "decider": table.decider_labels[s],
                "net_bb": net_bb,
                "bb_per_100": round(net_bb / hands * 100, 2) if hands else 0.0,
            }
        )
    return {
        "variant": "Texas Hold'em",
        "bet_limit": BET_LIMIT_NO_LIMIT,
        "hands": hands,
        "seed": seed,
        "decision_simulations": decision_simulations,
        "big_blind": 1.0,
        "start_stack_bb": start_stack_bb,
        "per_seat": per_seat,
        "showdown_hands": showdowns,
        "total_net_bb_all_seats": bb(sum(net_cents)),
        "runtime_seconds": round(runtime, 2),
    }
