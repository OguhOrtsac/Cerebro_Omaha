"""Motor de torneos SNG PLO5: una mesa que se achica, ciegas crecientes.

Simulación 100% local (sin red, sin sala): juega torneos completos de
una mesa de 6 jugadores con stacks PERSISTENTES entre manos (a
diferencia del banco cash de ``table.py``, que reinicia stacks en cada
mano), ciegas que suben por nivel y eliminaciones. Cada asiento lo
ocupa un «decididor» intercambiable:

- ``BrainSeat``: nuestro cerebro cash (``brain.decide``) con un perfil.
- ``TournamentBrainSeat``: nuestro modo torneo
  (``tournament_brain.decide_tournament``) sobre el mismo cerebro.
- ``PPLSeat``: un perfil PPL de Shanky vía el intérprete
  (``ppl.PPLPlayer``), con el estado construido como en
  ``ppl.PPLTable`` pero con los datos del torneo: ``opponentsattable``
  es los jugadores QUE QUEDAN, y todos los montos van en BB del nivel
  vigente (la convención documentada en ``docs/ppl.md``: la moneda es
  la ciega grande; aquí la ciega grande CAMBIA por nivel, así que el
  ``stacksize`` de un mismo stack en fichas baja al subir el nivel —
  que es exactamente el eje de decisión de los perfiles de torneo).

Estructura por defecto (declarada; el banco la usa tal cual):

- 6 jugadores, stack inicial 1500 fichas, SIN antes.
- Niveles de ciegas (SB/BB en fichas), 10 manos por nivel:
  10/20, 15/30, 20/40, 30/60, 50/100, 75/150, 100/200, 150/300,
  200/400, 300/600, 500/1000, 800/1600, 1200/2400; tras el último
  nivel, se repite el último.
- Buy-in 100 (unidad abstracta); premios a los 3 primeros:
  300 / 180 / 120 (bolsa 600 = 6 buy-ins; 50% / 30% / 20%).
- Pot-limit, board simple, 5 cartas (PLO5). El reparto de botes con
  all-ins y botes laterales reutiliza ``table.settle_pots`` (la misma
  función auditada del banco cash).
- Heads-up: el botón pone la ciega pequeña y actúa primero preflop
  (regla estándar). Si dos o más jugadores caen en la misma mano, el
  orden entre ellos lo decide el stack al INICIO de esa mano (el
  mayor stack queda mejor clasificado), regla estándar de torneos.
- Reapertura tras all-in corto (A-007, la misma regla estándar que
  en ``table.py``): un all-in que no completa la subida mínima NO
  reabre la acción para quien ya actuó en la calle — solo puede
  igualar o retirarse, y su RAISE se degrada a igualar — salvo que
  lo subido ACUMULADO desde su última acción complete una subida
  mínima. La apuesta vigente de la calle es la mayor aportación,
  aunque una ciega all-in haya puesto menos que la ciega nominal
  (simplificación que se mantiene).

Invariantes con ``check_invariants=True``: en todo momento
suma(stacks) + suma(aportado en la mano) == total de fichas del
torneo; ningún stack negativo; al final, un solo jugador con todas
las fichas y premios que suman la bolsa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from random import Random
from typing import Sequence

from .brain import Action, Decision, DecisionState, Policy, decide, pot_limit_limits
from .cards import FULL_DECK, Card
from .ppl import STREETS, PPLPlayer, PPLState
from .semillas import OrdinalesDecision, mezclar_semilla, semilla_decision
from .table import NUM_SEATS, settle_pots
from .tournament_brain import TournamentContext, decide_tournament

TOTAL_SEATS = NUM_SEATS  # 6 asientos físicos; los eliminados quedan vacíos

#: (ciega pequeña, ciega grande) en fichas por nivel.
DEFAULT_LEVELS: tuple[tuple[int, int], ...] = (
    (10, 20),
    (15, 30),
    (20, 40),
    (30, 60),
    (50, 100),
    (75, 150),
    (100, 200),
    (150, 300),
    (200, 400),
    (300, 600),
    (500, 1000),
    (800, 1600),
    (1200, 2400),
)
DEFAULT_HANDS_PER_LEVEL = 10
DEFAULT_START_STACK = 1500
DEFAULT_BUYIN = 100.0
DEFAULT_PRIZES: tuple[float, ...] = (300.0, 180.0, 120.0)

_POSITION_TEMPLATES: dict[int, tuple[str, ...]] = {
    6: ("BTN", "SB", "BB", "UTG", "MP", "CO"),
    5: ("BTN", "SB", "BB", "UTG", "CO"),
    4: ("BTN", "SB", "BB", "CO"),
    3: ("BTN", "SB", "BB"),
    2: ("BTN", "BB"),
}


# ---------------------------------------------------------------------------
# Decididores (asientos)
# ---------------------------------------------------------------------------


class BrainSeat:
    """Asiento con nuestro cerebro cash (control del banco)."""

    kind = "brain"

    def __init__(
        self,
        *,
        profile: str = "EQUILIBRADO",
        policy: Policy | None = None,
        decision_simulations: int = 60,
    ) -> None:
        self.profile = profile
        self.policy = policy
        self.decision_simulations = decision_simulations
        self.stats = {"decisions": 0, "by_action": {}}

    def new_hand(self, hand_no=0, seat=-1) -> None:
        pass

    def decide(self, view: "_DecisionView") -> Decision:
        state = view.brain_state()
        decision = decide(
            state,
            num_simulations=self.decision_simulations,
            seed=view.decision_seed(),
            policy=self.policy,
            profile=None if self.policy is not None else self.profile,
        )
        self._note(decision)
        return decision

    def _note(self, decision: Decision) -> None:
        self.stats["decisions"] += 1
        key = decision.action.value
        self.stats["by_action"][key] = self.stats["by_action"].get(key, 0) + 1


class TournamentBrainSeat:
    """Asiento con nuestro modo torneo (capa sobre el cerebro cash)."""

    kind = "tournament_brain"

    def __init__(
        self,
        *,
        profile: str = "EQUILIBRADO",
        policy: Policy | None = None,
        decision_simulations: int = 60,
    ) -> None:
        self.profile = profile
        self.policy = policy
        self.decision_simulations = decision_simulations
        self.stats = {"decisions": 0, "by_action": {}, "adjustments": 0}

    def new_hand(self, hand_no=0, seat=-1) -> None:
        pass

    def decide(self, view: "_DecisionView") -> Decision:
        state = view.brain_state()
        tctx = view.tournament_context()
        decision = decide_tournament(
            state,
            tctx,
            num_simulations=self.decision_simulations,
            seed=view.decision_seed(),
            policy=self.policy,
            profile=None if self.policy is not None else self.profile,
        )
        self.stats["decisions"] += 1
        key = decision.action.value
        self.stats["by_action"][key] = self.stats["by_action"].get(key, 0) + 1
        adj = decision.explanation.get("tournament", {}).get("adjustments", [])
        self.stats["adjustments"] += len(adj)
        return decision


class PPLSeat:
    """Asiento con un perfil PPL de Shanky (vía el intérprete)."""

    kind = "ppl"

    def __init__(self, player: PPLPlayer) -> None:
        self.player = player
        self.stats = {"decisions": 0, "by_action": {}, "defaults": 0}

    def new_hand(self, hand_no=0, seat=-1) -> None:
        self.player.new_hand(hand_no, seat)

    def decide(self, view: "_DecisionView") -> Decision:
        state = view.ppl_state()
        decision = self.player.decide(state)
        self.stats["decisions"] += 1
        key = decision.action.value
        self.stats["by_action"][key] = self.stats["by_action"].get(key, 0) + 1
        if self.player.last_decision is None:
            self.stats["defaults"] += 1
        return decision


# ---------------------------------------------------------------------------
# Contexto de una mano
# ---------------------------------------------------------------------------


@dataclass
class _THandContext:
    button: int
    order: list[int]  # asientos en la mano, rotados desde el botón
    holes: list[tuple[Card, ...]]
    in_hand: list[bool]
    start_stacks: list[int]
    folded: list[bool]
    hand_contrib: list[int]
    street_contrib: list[int]
    acted: list[bool]
    board: list[Card]
    current_bet: int
    last_raise_chips: int | None
    deck: list[Card]
    deck_pos: int
    hand_no: int
    sb_chips: int
    bb_chips: int
    level_index: int
    raises_street: int = 0
    raises_hand: int = 0
    last_kinds: list[str | None] = field(
        default_factory=lambda: [None] * TOTAL_SEATS
    )
    raises_after_action: list[int] = field(
        default_factory=lambda: [0] * TOTAL_SEATS
    )
    # Conteo del apostador (espejo de table.py): acciones agresivas
    # por asiento en la mano y último agresor de la calle. Sin esto
    # el DecisionState de torneo nunca trae
    # ``bettor_aggressive_actions`` y la lectura de rango del
    # cerebro (α/β y familia) no puede disparar en torneos
    # (medición 2026-12-24: 0 aplicaciones en 2,256 decisiones).
    aggressive_hand: list[int] = field(
        default_factory=lambda: [0] * TOTAL_SEATS
    )
    last_aggressor: int | None = None
    # A-007 — memoria de reapertura por asiento (en fichas del
    # nivel): apuesta vigente al terminar su última acción de la
    # calle (``bet_when_acted``) y subida mínima vigente en ese
    # momento (``min_raise_when_acted``). Si lo subido desde
    # entonces (acumulado) no completa una subida mínima, quien ya
    # actuó no puede resubir (solo igualar o retirarse).
    bet_when_acted: list[int] = field(
        default_factory=lambda: [0] * TOTAL_SEATS
    )
    min_raise_when_acted: list[int] = field(
        default_factory=lambda: [0] * TOTAL_SEATS
    )
    first_actor: int = 0


@dataclass
class _DecisionView:
    """Lo que un decididor puede mirar: construye el estado de su tipo."""

    tournament: "Tournament"
    ctx: _THandContext
    seat: int
    street_index: int

    def decision_seed(self) -> int:
        return self.tournament._decision_seed(
            self.ctx.hand_no, self.street_index, self.seat
        )

    def brain_state(self) -> DecisionState:
        return self.tournament._brain_state(self.ctx, self.seat)

    def ppl_state(self) -> PPLState:
        return self.tournament._ppl_state(self.ctx, self.seat, self.street_index)

    def tournament_context(self) -> TournamentContext:
        return self.tournament._tournament_context(self.ctx, self.seat)


@dataclass(frozen=True)
class SeatResult:
    seat: int
    finish_position: int  # 1 = ganador
    prize: float
    roi: float  # prize/buyin - 1
    busted_hand: int | None  # nº de mano en que cayó (None si ganó)


@dataclass(frozen=True)
class TournamentResult:
    seats: tuple[SeatResult, ...]
    hands_played: int
    capped: bool  # True si se cortó por el tope de manos (no debería pasar)


# ---------------------------------------------------------------------------
# El torneo
# ---------------------------------------------------------------------------


class Tournament:
    """Un SNG completo de 6 jugadores con los decididores dados."""

    def __init__(
        self,
        seats: Sequence[BrainSeat | TournamentBrainSeat | PPLSeat],
        *,
        seed: int = 0,
        start_stack: int = DEFAULT_START_STACK,
        levels: Sequence[tuple[int, int]] = DEFAULT_LEVELS,
        hands_per_level: int = DEFAULT_HANDS_PER_LEVEL,
        buyin: float = DEFAULT_BUYIN,
        prizes: Sequence[float] = DEFAULT_PRIZES,
        start_button: int = 0,
        max_hands: int = 5000,
        check_invariants: bool = False,
    ) -> None:
        if len(seats) != TOTAL_SEATS:
            raise ValueError(
                f"El torneo es de {TOTAL_SEATS} asientos; recibidos: {len(seats)}"
            )
        self.seats = list(seats)
        self.seed = seed
        self.start_stack = int(start_stack)
        self.levels = tuple(levels)
        self.hands_per_level = int(hands_per_level)
        self.buyin = float(buyin)
        self.prizes = tuple(float(p) for p in prizes)
        self.max_hands = int(max_hands)
        self.check_invariants = check_invariants
        self._decision_ordinals = OrdinalesDecision()
        self.stacks: list[int] = [self.start_stack] * TOTAL_SEATS
        self.total_chips = self.start_stack * TOTAL_SEATS
        self._button = (start_button - 1) % TOTAL_SEATS
        self.hands_played = 0
        # Registro de acciones de la mano en curso (para el estado PPL):
        # (street_index, asiento, tipo) con tipo en bet/raise/call/check/fold.
        self._log: list[tuple[int, int, str]] = []
        self._first_actor: dict[int, int] = {}
        self._opponents_on_flop: int | None = None
        self._finish: dict[int, tuple[int, int | None]] = {}  # seat -> (pos, mano)

    # -- utilidades -----------------------------------------------------------

    def _decision_seed(self, hand_no: int, street_index: int, seat: int) -> int:
        # A-186: pura por spot; ordinal solo de este asiento/calle/mano.
        ordinal = self._decision_ordinals.siguiente(hand_no, street_index, seat)
        return semilla_decision(
            self.seed, hand_no, street_index, seat, ordinal,
            dominio="omaha-torneo-cerebro",
        )

    def _level_for_hand(self, hand_no: int) -> tuple[int, int, int]:
        idx = min(hand_no // self.hands_per_level, len(self.levels) - 1)
        sb, bb = self.levels[idx]
        return idx, sb, bb

    def _alive_seats(self) -> list[int]:
        return [s for s in range(TOTAL_SEATS) if self.stacks[s] > 0]

    def _assert_conserved(self, ctx: _THandContext) -> None:
        if not self.check_invariants:
            return
        total = sum(self.stacks) + sum(ctx.hand_contrib)
        assert total == self.total_chips, (
            f"Conservación violada: {total} != {self.total_chips}"
        )
        assert all(x >= 0 for x in self.stacks), "Stack negativo"

    def _position_name(self, ctx: _THandContext, seat: int) -> str:
        template = _POSITION_TEMPLATES[len(ctx.order)]
        return template[ctx.order.index(seat)]

    # -- flujo principal --------------------------------------------------------

    def run(self) -> TournamentResult:
        capped = False
        while len(self._alive_seats()) > 1:
            if self.hands_played >= self.max_hands:
                capped = True
                break
            self._play_hand(self.hands_played)
            self.hands_played += 1
        self._close_out(capped)
        seats = tuple(
            SeatResult(
                seat=s,
                finish_position=self._finish[s][0],
                prize=(
                    self.prizes[self._finish[s][0] - 1]
                    if self._finish[s][0] <= len(self.prizes)
                    else 0.0
                ),
                roi=(
                    (
                        self.prizes[self._finish[s][0] - 1]
                        if self._finish[s][0] <= len(self.prizes)
                        else 0.0
                    )
                    / self.buyin
                    - 1.0
                ),
                busted_hand=self._finish[s][1],
            )
            for s in range(TOTAL_SEATS)
        )
        return TournamentResult(
            seats=seats, hands_played=self.hands_played, capped=capped
        )

    def _close_out(self, capped: bool) -> None:
        """Asigna posiciones a los que siguen vivos al terminar."""
        alive = self._alive_seats()
        if not capped:
            assert len(alive) == 1, f"Quedan {len(alive)} vivos sin tope"
            self._finish[alive[0]] = (1, None)
            return
        # Corte por tope (failsafe declarado): orden por stack desc.
        ordered = sorted(alive, key=lambda s: -self.stacks[s])
        n_finished = TOTAL_SEATS - len(alive)
        for i, s in enumerate(ordered):
            self._finish[s] = (n_finished + 1 + i, None)

    def _play_hand(self, hand_no: int) -> None:
        self._decision_ordinals.nueva_mano()
        level_index, sb_chips, bb_chips = self._level_for_hand(hand_no)
        alive = self._alive_seats()
        # Botón: siguiente jugador vivo tras el botón anterior.
        nxt = (self._button + 1) % TOTAL_SEATS
        while self.stacks[nxt] <= 0:
            nxt = (nxt + 1) % TOTAL_SEATS
        self._button = nxt
        button = nxt
        order: list[int] = []
        s = button
        while len(order) < len(alive):
            if self.stacks[s] > 0:
                order.append(s)
            s = (s + 1) % TOTAL_SEATS

        deck = list(FULL_DECK)
        Random(mezclar_semilla(
            self.seed, hand_no, dominio="omaha-torneo-mazo")).shuffle(deck)
        holes: list[tuple[Card, ...]] = [()] * TOTAL_SEATS
        pos = 0
        for seat in order:
            holes[seat] = tuple(deck[pos : pos + 5])
            pos += 5

        ctx = _THandContext(
            button=button,
            order=order,
            holes=holes,
            in_hand=[self.stacks[x] > 0 for x in range(TOTAL_SEATS)],
            start_stacks=list(self.stacks),
            folded=[self.stacks[x] <= 0 for x in range(TOTAL_SEATS)],
            hand_contrib=[0] * TOTAL_SEATS,
            street_contrib=[0] * TOTAL_SEATS,
            acted=[False] * TOTAL_SEATS,
            board=[],
            current_bet=0,
            last_raise_chips=None,
            deck=deck,
            deck_pos=pos,
            hand_no=hand_no,
            sb_chips=sb_chips,
            bb_chips=bb_chips,
            level_index=level_index,
            bet_when_acted=[0] * TOTAL_SEATS,
            min_raise_when_acted=[bb_chips] * TOTAL_SEATS,
        )
        self._log = []
        self._first_actor = {}
        self._opponents_on_flop = None
        for seat in order:
            self.seats[seat].new_hand(hand_no, seat)

        # Ciegas (HU: el botón pone la pequeña).
        if len(order) == 2:
            sb_seat, bb_seat = order[0], order[1]
        else:
            sb_seat, bb_seat = order[1], order[2]
        self._post(ctx, sb_seat, sb_chips)
        self._post(ctx, bb_seat, bb_chips)
        ctx.last_kinds[sb_seat] = "post"
        ctx.last_kinds[bb_seat] = "post"
        ctx.current_bet = max(ctx.street_contrib)
        ctx.last_raise_chips = bb_chips
        self._assert_conserved(ctx)

        # Preflop: con 2-3 jugadores actúa primero el botón (con 3, la
        # ciega grande es el último); con 4+, el asiento tras la grande.
        ctx.first_actor = order[0] if len(order) <= 3 else order[3]
        self._betting_round(ctx, first_actor=ctx.first_actor, street_index=0)
        self._assert_conserved(ctx)

        # Flop / turn / river
        street_index = 1
        for street_cards in (3, 1, 1):
            if sum(1 for seat in order if not ctx.folded[seat]) <= 1:
                break
            for _ in range(street_cards):
                ctx.board.append(ctx.deck[ctx.deck_pos])
                ctx.deck_pos += 1
            ctx.street_contrib = [0] * TOTAL_SEATS
            ctx.acted = [False] * TOTAL_SEATS
            ctx.current_bet = 0
            ctx.last_raise_chips = None
            ctx.last_aggressor = None
            ctx.raises_street = 0
            ctx.last_kinds = [None] * TOTAL_SEATS
            ctx.raises_after_action = [0] * TOTAL_SEATS
            ctx.bet_when_acted = [0] * TOTAL_SEATS
            ctx.min_raise_when_acted = [bb_chips] * TOTAL_SEATS
            ctx.first_actor = order[1]
            self._betting_round(
                ctx, first_actor=ctx.first_actor, street_index=street_index
            )
            street_index += 1
            self._assert_conserved(ctx)

        payouts = settle_pots(
            ctx.hand_contrib, ctx.folded, ctx.holes, [ctx.board]
        )
        assert sum(payouts) == sum(ctx.hand_contrib), "El reparto no conserva"
        for seat in range(TOTAL_SEATS):
            self.stacks[seat] += payouts[seat]
        if self.check_invariants:
            # Tras el reparto las aportaciones ya volvieron a los
            # stacks: la conservación se mide solo sobre los stacks
            # (contar también hand_contrib duplicaría el bote).
            assert sum(self.stacks) == self.total_chips, (
                f"Conservación violada tras el reparto: "
                f"{sum(self.stacks)} != {self.total_chips}"
            )
            assert all(x >= 0 for x in self.stacks), "Stack negativo"
        self._register_busts(ctx, hand_no)

    def _register_busts(self, ctx: _THandContext, hand_no: int) -> None:
        busted = [
            seat
            for seat in ctx.order
            if self.stacks[seat] == 0 and seat not in self._finish
        ]
        if not busted:
            return
        remaining = len(self._alive_seats())
        # Los caídos en la misma mano se ordenan por stack al inicio de
        # la mano (mayor stack = mejor posición), regla estándar.
        busted.sort(key=lambda seat: -ctx.start_stacks[seat])
        for i, seat in enumerate(busted):
            self._finish[seat] = (remaining + 1 + i, hand_no)

    def _post(self, ctx: _THandContext, seat: int, amount: int) -> None:
        paid = min(amount, self.stacks[seat])
        self.stacks[seat] -= paid
        ctx.street_contrib[seat] += paid
        ctx.hand_contrib[seat] += paid

    def _record_action(self, ctx: _THandContext, seat: int) -> None:
        """A-007: al terminar la acción del asiento, memoriza la
        apuesta vigente y la subida mínima de este momento (en
        fichas); es la referencia para decidir si la acción se le
        reabre después."""
        ctx.bet_when_acted[seat] = ctx.current_bet
        ctx.min_raise_when_acted[seat] = (
            ctx.last_raise_chips
            if ctx.last_raise_chips is not None
            else ctx.bb_chips
        )

    # -- rondas de apuestas -----------------------------------------------------

    def _betting_round(
        self, ctx: _THandContext, *, first_actor: int, street_index: int
    ) -> None:
        self._first_actor[street_index] = first_actor
        pointer = first_actor
        while True:
            live = [
                seat for seat in ctx.order if not ctx.folded[seat]
            ]
            if len(live) <= 1:
                return
            with_chips = [seat for seat in live if self.stacks[seat] > 0]
            actor: int | None = None
            if len(with_chips) <= 1:
                if (
                    with_chips
                    and ctx.street_contrib[with_chips[0]] < ctx.current_bet
                ):
                    actor = with_chips[0]
                else:
                    return
            else:
                for k in range(TOTAL_SEATS):
                    seat = (pointer + k) % TOTAL_SEATS
                    if not ctx.in_hand[seat] or ctx.folded[seat]:
                        continue
                    if self.stacks[seat] == 0:
                        continue
                    if ctx.street_contrib[seat] < ctx.current_bet or not ctx.acted[seat]:
                        actor = seat
                        break
                if actor is None:
                    return
            self._act(ctx, actor, street_index)
            pointer = (actor + 1) % TOTAL_SEATS

    def _act(self, ctx: _THandContext, seat: int, street_index: int) -> None:
        view = _DecisionView(self, ctx, seat, street_index)
        decision = self.seats[seat].decide(view)
        to_call_chips = ctx.current_bet - ctx.street_contrib[seat]
        stack = self.stacks[seat]
        limits = pot_limit_limits(view.brain_state())
        max_additional = int(round(limits.max_additional * ctx.bb_chips))

        def apply_add(amount: int) -> None:
            amount = max(0, min(amount, self.stacks[seat]))
            self.stacks[seat] -= amount
            ctx.street_contrib[seat] += amount
            ctx.hand_contrib[seat] += amount

        had_acted = ctx.acted[seat]  # ¿ya actuó en esta calle? (A-007)
        ctx.acted[seat] = True
        action = decision.action
        if action == Action.FOLD:
            if to_call_chips > 0:
                ctx.folded[seat] = True
                kind = "fold"
            else:
                kind = "check"
            ctx.last_kinds[seat] = "fold" if to_call_chips > 0 else "check"
            self._log.append((street_index, seat, kind))
            self._record_action(ctx, seat)
            return
        if action == Action.CHECK:
            ctx.last_kinds[seat] = "check"
            self._log.append((street_index, seat, "check"))
            self._record_action(ctx, seat)
            return
        if action == Action.CALL:
            apply_add(min(to_call_chips, stack))
            ctx.last_kinds[seat] = "call"
            self._log.append((street_index, seat, "call"))
            self._record_action(ctx, seat)
            return
        # A-007 — reapertura: quien ya actuó en la calle y solo
        # enfrenta incrementos que, ACUMULADOS desde su última
        # acción, no completan una subida mínima, no puede resubir:
        # su RAISE se degrada a CALL por el monto vigente. Quien aún
        # no ha actuado (had_acted False) conserva todas sus opciones.
        if (
            had_acted
            and ctx.current_bet - ctx.bet_when_acted[seat]
            < ctx.min_raise_when_acted[seat]
        ):
            apply_add(min(to_call_chips, stack))
            ctx.last_kinds[seat] = "call"
            self._log.append((street_index, seat, "call"))
            self._record_action(ctx, seat)
            return
        # RAISE (o apuesta inicial)
        desired = int(round(decision.amount * ctx.bb_chips))
        desired = min(desired, max_additional, stack)
        new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_chips, stack))
            ctx.last_kinds[seat] = "call"
            self._log.append((street_index, seat, "call"))
            self._record_action(ctx, seat)
            return
        min_increment = (
            ctx.last_raise_chips if ctx.current_bet > 0 else ctx.bb_chips
        ) or ctx.bb_chips
        min_new_bet = (
            ctx.current_bet + min_increment if ctx.current_bet > 0 else ctx.bb_chips
        )
        if new_bet < min_new_bet and desired < stack:
            desired = min(min_new_bet - ctx.street_contrib[seat], stack)
            new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_chips, stack))
            ctx.last_kinds[seat] = "call"
            self._log.append((street_index, seat, "call"))
            self._record_action(ctx, seat)
            return
        increment = new_bet - ctx.current_bet
        kind = "bet" if ctx.current_bet == 0 else "raise"
        apply_add(desired)
        ctx.current_bet = new_bet
        if ctx.last_raise_chips is None or increment >= ctx.last_raise_chips:
            ctx.last_raise_chips = increment
        ctx.raises_street += 1
        ctx.raises_hand += 1
        ctx.aggressive_hand[seat] += 1
        ctx.last_aggressor = seat
        ctx.last_kinds[seat] = "raise"
        ctx.raises_after_action[seat] = ctx.raises_street
        self._log.append((street_index, seat, kind))
        self._record_action(ctx, seat)

    # -- construcción de estados -------------------------------------------------

    def _brain_state(self, ctx: _THandContext, seat: int) -> DecisionState:
        bb = float(ctx.bb_chips)
        live_count = sum(1 for s in ctx.order if not ctx.folded[s])
        order_of_street = [
            (ctx.first_actor + k) % TOTAL_SEATS for k in range(TOTAL_SEATS)
        ]
        order_of_street = [s for s in order_of_street if ctx.in_hand[s]]
        seat_idx = order_of_street.index(seat)
        still_to_act = sum(
            1
            for s in order_of_street[seat_idx + 1 :]
            if not ctx.folded[s] and not ctx.acted[s] and self.stacks[s] > 0
        )
        start = ctx.start_stacks[seat]
        # Conteo del apostador (espejo de table.py): si el héroe
        # enfrenta una apuesta, el apostador es el último agresor
        # de la calle y su conteo de acciones agresivas en la mano
        # viaja en el estado. Si el apostador es un COMPAÑERO de
        # equipo conocido del héroe, NO se plomea: contra el socio
        # la equity ya es exacta y condicionarla sobre un rival
        # aleatorio sería un error.
        bettor_actions: int | None = None
        if (
            ctx.current_bet - ctx.street_contrib[seat] > 0
            and ctx.last_aggressor is not None
            and ctx.last_aggressor != seat
        ):
            partner_seats: set[int] = set()
            seat_team = getattr(self.seats[seat], "team_seats", None)
            if seat_team is not None and seat in seat_team:
                partner_seats = {s for s in seat_team if s != seat}
            if ctx.last_aggressor not in partner_seats:
                bettor_actions = ctx.aggressive_hand[ctx.last_aggressor]
        return DecisionState(
            hand=ctx.holes[seat],
            boards=list(ctx.board),
            num_opponents=live_count - 1,
            pot=sum(ctx.hand_contrib) / bb,
            to_call=(ctx.current_bet - ctx.street_contrib[seat]) / bb,
            hero_stack=self.stacks[seat] / bb,
            hero_committed=ctx.street_contrib[seat] / bb,
            last_raise_size=(
                ctx.last_raise_chips / bb
                if ctx.last_raise_chips is not None
                else None
            ),
            big_blind=1.0,
            position=self._position_name(ctx, seat),
            raises_faced_street=ctx.raises_street,
            raises_faced_hand=ctx.raises_hand,
            hero_last_action=ctx.last_kinds[seat],
            raises_since_hero_action=(
                ctx.raises_street - ctx.raises_after_action[seat]
                if ctx.last_kinds[seat] in ("raise", "bet")
                else 0
            ),
            still_to_act=still_to_act,
            total_invested_pct=(
                ctx.hand_contrib[seat] / start if start > 0 else 0.0
            ),
            bettor_aggressive_actions=bettor_actions,
        )

    def _tournament_context(
        self, ctx: _THandContext, seat: int
    ) -> TournamentContext:
        alive_at_hand_start = [
            s for s in range(TOTAL_SEATS) if ctx.start_stacks[s] > 0
        ]
        return TournamentContext(
            players_remaining=len(alive_at_hand_start),
            places_paid=len(self.prizes),
            prizes_buyins=tuple(p / self.buyin for p in self.prizes),
            hero_stack_chips=float(self.stacks[seat] + ctx.hand_contrib[seat]),
            opponent_stacks_chips=tuple(
                float(self.stacks[s] + ctx.hand_contrib[s])
                for s in alive_at_hand_start
                if s != seat
            ),
            big_blind_chips=float(ctx.bb_chips),
            level=ctx.level_index + 1,
            small_blind_chips=float(ctx.sb_chips),
        )

    def _ppl_state(
        self, ctx: _THandContext, seat: int, street_index: int
    ) -> PPLState:
        bb = float(ctx.bb_chips)
        street = STREETS[street_index]
        board = tuple(ctx.board)
        live = [s for s in ctx.order if not ctx.folded[s]]
        if street_index >= 1 and self._opponents_on_flop is None:
            self._opponents_on_flop = len(live) - 1

        counts: dict[str, dict[str, int]] = {}
        for si, _s, kind in self._log:
            name = STREETS[si]
            bucket = counts.setdefault(
                name, {"bets": 0, "raises": 0, "calls": 0, "checks": 0, "folds": 0}
            )
            bucket[
                {"bet": "bets", "raise": "raises", "call": "calls",
                 "check": "checks", "fold": "folds"}[kind]
            ] += 1

        hero_actions = [
            (STREETS[si], kind) for si, s, kind in self._log if s == seat
        ]
        pre_first = self._first_actor.get(
            0, ctx.order[3] if len(ctx.order) >= 4 else ctx.order[0]
        )
        pre_order = [
            (pre_first + k) % TOTAL_SEATS for k in range(TOTAL_SEATS)
        ]
        pre_order = [s for s in pre_order if ctx.in_hand[s]]

        def pos_index(s: int) -> int:
            return pre_order.index(s) + 1

        pre = [(s, k) for si, s, k in self._log if si == 0]
        raisers = [s for s, k in pre if k in ("bet", "raise")]
        callers = [s for s, k in pre if k == "call"]
        street_log = [(s, k) for si, s, k in self._log if si == street_index]
        last_hero = max(
            (i for i, (s, _k) in enumerate(street_log) if s == seat), default=-1
        )
        raises_since = sum(
            1
            for s, k in street_log[last_hero + 1 :]
            if k in ("bet", "raise") and s != seat
        )
        last_aggro = max(
            (i for i, (_s, k) in enumerate(street_log) if k in ("bet", "raise")),
            default=-1,
        )
        calls_since = sum(
            1 for _s, k in street_log[last_aggro + 1 :] if k == "call"
        )
        first_actor = self._first_actor.get(street_index, ctx.order[1])
        order = [(first_actor + k) % TOTAL_SEATS for k in range(TOTAL_SEATS)]
        live_order = [s for s in order if ctx.in_hand[s] and not ctx.folded[s]]
        idx = live_order.index(seat) if seat in live_order else 0
        rel = (
            "first"
            if idx == 0
            else ("last" if idx == len(live_order) - 1 else "middle")
        )
        still = sum(
            1
            for s in order[order.index(seat) + 1 :]
            if ctx.in_hand[s] and not ctx.folded[s] and not ctx.acted[s] and s != seat
        )
        return PPLState(
            street=street,
            hand=tuple(ctx.holes[seat]),
            board=board,
            flop_board=board[:3] if len(board) >= 3 else (),
            turn_board=board[:4] if len(board) >= 4 else (),
            pot=sum(ctx.hand_contrib) / bb,
            to_call=(ctx.current_bet - ctx.street_contrib[seat]) / bb,
            hero_stack=self.stacks[seat] / bb,
            hero_committed_street=ctx.street_contrib[seat] / bb,
            total_invested=ctx.hand_contrib[seat] / bb,
            current_bet=ctx.current_bet / bb,
            last_raise_size=(
                ctx.last_raise_chips / bb
                if ctx.last_raise_chips is not None
                else None
            ),
            big_blind=1.0,
            position_name=self._position_name(ctx, seat),
            position_rel=rel,
            num_opponents=len(live) - 1,
            opponents_at_table=len(ctx.order) - 1,
            opponents_on_flop=self._opponents_on_flop or 0,
            still_to_act=still,
            opponent_stacks=tuple(
                self.stacks[s] / bb for s in live if s != seat
            ),
            opponent_is_allin=any(
                self.stacks[s] == 0 for s in live if s != seat
            ),
            street_counts=counts,
            hero_actions=hero_actions,
            first_raiser_position=pos_index(raisers[0]) if raisers else None,
            last_raiser_position=pos_index(raisers[-1]) if raisers else None,
            first_caller_position=pos_index(callers[0]) if callers else None,
            last_caller_position=pos_index(callers[-1]) if callers else None,
            opponent_called_on_flop=any(
                si == 1 and s != seat and k == "call" for si, s, k in self._log
            ),
            opponent_called_on_turn=any(
                si == 2 and s != seat and k == "call" for si, s, k in self._log
            ),
            raises_since_last_play=raises_since,
            calls_since_last_raise=calls_since,
            preflop_last_aggressor_is_hero=bool(raisers) and raisers[-1] == seat,
        )
