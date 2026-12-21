"""Banco de pruebas local: mesa completa de 6 asientos (dealer + apuestas).

Simulación 100% local, en una sola máquina: sin red, sin gráficos, sin
lectura de pantallas y sin conexión a ninguna sala. Su único propósito
es MEDIR: jugar muchas manos completas con el cerebro (``brain.decide``)
en los 6 asientos y registrar si los dos asientos propios (0 y 1) ganan
o pierden fichas contra los cuatro rivales (2 a 5).

El experimento central compara dos configuraciones de la pareja:

- ``independientes``: cada héroe decide viendo solo su mano, igual que
  los rivales.
- ``pareja``: cada héroe decide conociendo además la mano del otro. El
  cerebro (``brain.decide``) no acepta cartas muertas extra, así que la
  aproximación usada es interceptar la llamada a ``simulate_equity``
  durante la decisión del héroe y pasar la mano de la pareja como mano
  conocida adicional: esas cartas salen del mazo desconocido (quedan
  bloqueadas para rivales y boards) y la equity del héroe se calcula
  contra la mano real de su pareja, no contra una mano neutra. Si la
  pareja ya se retiró, su mano se sigue pasando como conocida (sus
  cartas están fuera del mazo; la simulación la trata como viva, una
  aproximación conservadora documentada). Los rivales siempre deciden
  solo con su mano.

Reglas de la mesa (simplificado pero consistente; la corrección del
dinero manda sobre el realismo fino):

- Pot-limit Omaha, 6 asientos, ciegas 0.5/1, stacks reiniciados a 100
  ciegas al inicio de CADA mano (cada mano es una medición
  independiente; el resultado de la tanda es la suma de deltas).
- Sin rake, sin straddles, sin cartas quemadas, sin time banks.
- Botón rotando por asiento; orden de acción estándar 6-max.
- All-ins con botes laterales (side pots) por capas de aportación.
- Doble board: cada capa de bote (incluidos los side pots) se divide
  en dos mitades, una por board; el centavo impar de una capa va a la
  mitad del board 2. Scoop = ganar ambas mitades. Empates repartidos:
  el resto de centavos se da de uno en uno a los ganadores en orden de
  asiento. La suma de pagos siempre es exactamente el bote.
- Reapertura estándar (A-007, corregido 2026-11-06): un all-in corto
  que no completa una subida mínima NO reabre la acción — quien ya
  actuó en la calle solo puede igualar o retirarse, salvo que lo
  subido desde su última acción (acumulado) complete una subida
  mínima; quien aún no ha actuado conserva todas sus opciones.
- Dinero interno en centavos enteros (ciega grande = 100): la
  conservación de fichas es exacta, sin error de punto flotante.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from random import Random
from typing import Sequence

from . import brain as _brain_module
from .brain import Action, DecisionState, Policy, decide, pot_limit_limits
from .cards import FULL_DECK, Card
from .evaluator import _best_score
from .semillas import OrdinalesDecision, mezclar_semilla, semilla_decision

BB_CENTS = 100  # ciega grande = 1.0 unidad = 100 centavos
SB_CENTS = 50
NUM_SEATS = 6
HERO_SEATS = (0, 1)
RIVAL_SEATS = (2, 3, 4, 5)

CONFIG_INDEPENDIENTES = "independientes"
CONFIG_PAREJA = "pareja"
CONFIG_TRIO = "trio"
CONFIGS = (CONFIG_INDEPENDIENTES, CONFIG_PAREJA, CONFIG_TRIO)

#: Asientos héroe de la config «trio» (banco de equipo PLO5,
#: 2026-12-15): tres héroes en equipo (0, 1, 2) contra tres
#: rivales (3, 4, 5) en la misma mesa de 6.
TRIO_HERO_SEATS = (0, 1, 2)

_POSITION_NAMES = ("BTN", "SB", "BB", "UTG", "MP", "CO")


@dataclass(frozen=True)
class Variant:
    key: str
    hole_cards: int
    double_board: bool
    label: str


VARIANTS: dict[str, Variant] = {
    "PLO5": Variant("PLO5", 5, False, "PLO5"),
    "PLO6": Variant("PLO6", 6, False, "PLO6"),
    "PLO5_DB": Variant("PLO5_DB", 5, True, "PLO5 doble board"),
    "PLO6_DB": Variant("PLO6_DB", 6, True, "PLO6 doble board"),
}


def _resolve_profile(name: str | None) -> tuple[Policy, str, bool]:
    """Resuelve un perfil de ``brain`` si existe; si no, la Policy default.

    Busca, en orden: ``brain.PROFILES`` (dict), ``brain.PROFILE_<NOMBRE>``
    o una función ``brain.profile_<nombre>()``. Devuelve
    (policy, nombre_para_reporte, encontrado_en_brain).
    """
    if name is None:
        return Policy(), "default", False
    profiles = getattr(_brain_module, "PROFILES", None)
    if isinstance(profiles, dict):
        for key in (name, name.upper(), name.lower()):
            if key in profiles and isinstance(profiles[key], Policy):
                return profiles[key], name, True
    attr = getattr(_brain_module, f"PROFILE_{name.upper()}", None)
    if isinstance(attr, Policy):
        return attr, name, True
    fn = getattr(_brain_module, f"profile_{name.lower()}", None)
    if callable(fn):
        candidate = fn()
        if isinstance(candidate, Policy):
            return candidate, name, True
    return Policy(), f"{name} (no encontrado en brain; Policy default)", False


@dataclass(frozen=True)
class HandOutcome:
    deltas_cents: tuple[int, ...]  # neto por asiento en esta mano
    payouts_cents: tuple[int, ...]
    pair_received_cents: int  # lo que los asientos 0+1 recibieron del bote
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
    boards: list[list[Card]]
    current_bet: int  # apuesta vigente de la calle (aportación de calle)
    last_raise_cents: int | None
    deck: list[Card]
    deck_pos: int
    hand_no: int
    # Memoria de la mano (auditoría Shanky §3.1): secuencia de la
    # acción reducida a lo que el cerebro consume. ``raises_street``
    # cuenta las acciones voluntarias que elevaron la apuesta vigente
    # en la calle (preflop las ciegas NO cuentan; la primera subida
    # libre vale 1); ``raises_hand`` acumula en toda la mano.
    # ``last_kinds`` es la última acción de cada asiento en la calle
    # ("raise"/"call"/"check"/"post"/"fold") y
    # ``raises_after_action`` el valor de ``raises_street`` justo
    # después de esa acción: la diferencia es «cuántas subidas hubo
    # desde que actuó» (si le resubieron su apuesta).
    raises_street: int = 0
    raises_hand: int = 0
    # Equity condicionada por rangos (§13, 2026-11-09): acciones
    # agresivas POR ASIENTO en toda la mano (la misma definición
    # que ``raises_hand``: cada acción voluntaria que elevó la
    # apuesta vigente) y el último agresor de la calle en curso.
    # La mesa los plomea al estado como el conteo del apostador
    # cuya apuesta enfrenta el héroe (``bettor_aggressive_actions``);
    # sin la candidata del cerebro activa no cambian ninguna
    # decisión (no consumen RNG ni alteran la acción).
    # Liga de cash (2026-12-14): stacks iniciales de ESTA mano por
    # asiento, para sesiones con stacks persistentes. Vacío = la
    # disciplina clásica (todos parten de ``start_stack_cents``);
    # con la lista llena, la conservación se verifica contra su
    # suma y ``total_invested_pct`` se mide contra el stack inicial
    # del propio asiento. Identidad: con todos los valores iguales
    # a ``start_stack_cents`` el comportamiento es idéntico.
    start_stacks: list[int] = field(default_factory=list)
    aggressive_hand: list[int] = field(
        default_factory=lambda: [0] * NUM_SEATS
    )
    last_aggressor: int | None = None
    last_kinds: list[str | None] = field(
        default_factory=lambda: [None] * NUM_SEATS
    )
    raises_after_action: list[int] = field(
        default_factory=lambda: [0] * NUM_SEATS
    )
    # A-007 — memoria de reapertura por asiento: apuesta vigente al
    # terminar su última acción de la calle (``bet_when_acted``) y
    # subida mínima vigente en ese momento (``min_raise_when_acted``).
    # Si lo subido desde entonces (acumulado) no completa una subida
    # mínima, quien ya actuó no puede resubir (solo igualar o foldear).
    bet_when_acted: list[int] = field(
        default_factory=lambda: [0] * NUM_SEATS
    )
    min_raise_when_acted: list[int] = field(
        default_factory=lambda: [BB_CENTS] * NUM_SEATS
    )
    first_actor: int = 0  # primer actor de la calle (orden de acción)


def settle_pots(
    contributions: Sequence[int],
    folded: Sequence[bool],
    holes: Sequence[Sequence[Card]],
    boards: Sequence[Sequence[Card]],
) -> list[int]:
    """Reparte el bote con side pots y (si aplica) doble board.

    Función pura y determinista. ``boards`` trae 1 board (simple) o 2
    (doble); cada board debe estar completo (5 cartas) si hay showdown.
    Devuelve pagos por asiento en centavos; la suma es exactamente
    ``sum(contributions)``.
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

    double_board = len(boards) == 2
    hole_ints = [[c.treys_int for c in h] for h in holes]
    worst = 7463  # peor que cualquier puntuación real de treys
    scores: list[list[int]] = []
    for board in boards:
        board_ints = [c.treys_int for c in board]
        scores.append(
            [
                _best_score(hole_ints[s], board_ints)[0] if not folded[s] else worst
                for s in range(n)
            ]
        )

    levels = sorted({c for c in contributions if c > 0})
    prev = 0
    for level in levels:
        contributors = [s for s in range(n) if contributions[s] >= level]
        amount = (level - prev) * len(contributors)
        prev = level
        eligible = [s for s in contributors if not folded[s]]
        if not eligible:  # red de seguridad; en juego correcto no ocurre
            eligible = live[:]
        if double_board:
            halves = (amount // 2, amount - amount // 2)
        else:
            halves = (amount,)
        for b, half in enumerate(halves):
            if half <= 0:
                continue
            best = min(scores[b][s] for s in eligible)
            winners = sorted(s for s in eligible if scores[b][s] == best)
            share, remainder = divmod(half, len(winners))
            for i, w in enumerate(winners):
                payouts[w] += share + (1 if i < remainder else 0)
    return payouts


class Table:
    """Mesa de 6 asientos que juega manos completas con el cerebro."""

    def __init__(
        self,
        variant: str = "PLO6",
        config: str = CONFIG_INDEPENDIENTES,
        *,
        seed: int = 0,
        decision_simulations: int = 60,
        start_stack_bb: float = 100.0,
        hero_policy: Policy | None = None,
        rival_policies: dict[int, Policy] | None = None,
        check_invariants: bool = False,
        seat_policies: dict[int, Policy] | None = None,
        team_shadow_count: bool = False,
        team_vision: bool = True,
    ) -> None:
        if variant not in VARIANTS:
            raise ValueError(
                f"Variante desconocida: {variant!r}; válidas: {sorted(VARIANTS)}"
            )
        if config not in CONFIGS:
            raise ValueError(f"Configuración desconocida: {config!r}; válidas: {CONFIGS}")
        self.variant = VARIANTS[variant]
        self.config = config
        self.seed = seed
        self.decision_simulations = decision_simulations
        self.start_stack_cents = int(round(start_stack_bb * BB_CENTS))
        self.check_invariants = check_invariants
        self._decision_ordinals = OrdinalesDecision()
        hero = hero_policy if hero_policy is not None else Policy()
        rivals = rival_policies or {}
        self.policies: dict[int, Policy] = {s: hero for s in HERO_SEATS}
        for s in RIVAL_SEATS:
            self.policies[s] = rivals.get(s, Policy())
        if seat_policies:
            # Sobrescritura por asiento (banco de equipo: cada
            # asiento héroe con su propio modelo). Sin este
            # argumento, las policies son las de siempre.
            self.policies.update(seat_policies)
        # Contador en sombra de la capa de equipo (solo config
        # «trio» y solo si se pide): por cada decisión héroe se
        # computa además la decisión SIN la vista de equipo, con
        # la misma semilla pura del spot, y se cuenta si la capa
        # cambió la acción o el monto. Apagado (default) no
        # computa nada y no altera ninguna decisión.
        self.team_shadow_count = bool(team_shadow_count)
        # Interruptor de la vista de equipo en config «trio»
        # (banco ON/OFF de la capa, 2026-12-17): True (default) =
        # la conducta de siempre, el héroe decide con las cartas
        # de sus compañeros inyectadas. False = el compañero se
        # trata como rival desconocido (equivalente al interruptor
        # ``vista_companeros`` del producto): sin inyección de
        # manos, sin descuento de desconocidos y sin exención de
        # plomería del apostador-socio. Solo lo lee la ruta de
        # trío; en las demás configs no cambia nada.
        self.team_vision = bool(team_vision)
        self.team_change_stats: dict = {
            "decisions": 0,
            "action_changed": 0,
            "amount_changed": 0,
        }
        # Eventos por decisión del conteo en sombra, en orden de
        # decisión: [hand_no, street_index, asiento, código] con
        # código 0 = sin cambio, 1 = cambió la acción, 2 = misma
        # acción, otro monto. Vacía si el conteo está apagado.
        self.team_change_events: list[list[int]] = []
        if config == CONFIG_TRIO:
            # El constructor del estado ya sabe no plomear la
            # agresión de un compañero (lee ``team_seats``).
            self.team_seats = frozenset(TRIO_HERO_SEATS)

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
        # A-186: pura por spot; el ordinal es solo de este
        # asiento en esta calle y mano, nunca del bloque.
        ordinal = self._decision_ordinals.siguiente(hand_no, street_index, seat)
        return semilla_decision(
            self.seed, hand_no, street_index, seat, ordinal,
            dominio="omaha-cash-cerebro",
        )

    def _decide_for(
        self,
        ctx: _HandContext,
        seat: int,
        state: DecisionState,
        street_index: int,
    ):
        """Llama a brain.decide; en config pareja inyecta la mano del socio."""
        seed = self._decision_seed(ctx.hand_no, street_index, seat)
        policy = self.policies[seat]
        if self.config == CONFIG_PAREJA and seat in HERO_SEATS:
            partner = 1 - seat
            partner_hand = ctx.holes[partner]
            partner_active = not ctx.folded[partner]
            # La misma mano del socio viaja también en el estado:
            # la lee la protección de la candidata §10 del cerebro
            # (bloqueadores). Sin esa candidata activa no cambia
            # ninguna decisión (identidad probada por tests).
            # Plomería D1 (2026-11-10): viaja además en la forma
            # de lista (``partner_hands``/``partner_actives``) —
            # en pareja la lista tiene exactamente este socio y
            # las sumas del cerebro coinciden con las de siempre.
            state = replace(
                state,
                partner_hand=tuple(partner_hand),
                partner_hands=(tuple(partner_hand),),
                partner_actives=(partner_active,),
            )
            original = _brain_module.simulate_equity

            def _wrapped(hands, **kwargs):  # noqa: ANN001, ANN202
                if (
                    policy.folded_partner_dead_only
                    and not partner_active
                ):
                    # D3: el socio foldeado está FUERA — sus
                    # cartas solo son muertas del mazo y la
                    # equity se computa contra el campo vivo.
                    kwargs["dead_cards"] = tuple(partner_hand)
                    return original(hands, **kwargs)
                if partner_active and kwargs.get("unknown_opponents", 0) >= 1:
                    kwargs["unknown_opponents"] = kwargs["unknown_opponents"] - 1
                return original([hands[0], partner_hand], **kwargs)

            _brain_module.simulate_equity = _wrapped
            try:
                return decide(
                    state,
                    num_simulations=self.decision_simulations,
                    seed=seed,
                    policy=policy,
                )
            finally:
                _brain_module.simulate_equity = original
        if self.config == CONFIG_TRIO and seat in TRIO_HERO_SEATS:
            if not self.team_vision:
                # Brazo OFF del banco ON/OFF de la capa
                # (2026-12-17): sin inyección de socios ni
                # envoltura de la simulación — la decisión
                # individual de siempre, con el compañero como
                # rival desconocido más.
                return decide(
                    state,
                    num_simulations=self.decision_simulations,
                    seed=seed,
                    policy=policy,
                )
            # Banco de equipo PLO5 (2026-12-15): el héroe decide
            # conociendo las cartas de sus DOS compañeros (asientos
            # TRIO_HERO_SEATS). Generalización de la pareja: las
            # manos de los compañeros activos viajan como manos
            # conocidas extra en la simulación (salen del mazo y
            # descuentan un rival desconocido por cabeza); las de
            # los compañeros ya retirados viajan como cartas
            # muertas si la policy así lo declara
            # (``folded_partner_dead_only``, el default adoptado),
            # o como manos conocidas sin descontar rival, como en
            # la pareja. El estado lleva la lista completa
            # (``partner_hands``/``partner_actives``) para las
            # jugadas de equipo y los techos del cerebro.
            mates = [s for s in TRIO_HERO_SEATS if s != seat]
            mate_hands = tuple(tuple(ctx.holes[s]) for s in mates)
            mate_actives = tuple(not ctx.folded[s] for s in mates)
            shadow = None
            if self.team_shadow_count:
                # Contrafactual SIN equipo: mismo estado original
                # (sin socios), misma semilla pura del spot y la
                # ``simulate_equity`` sin envolver. No toca los
                # ordinales de la mesa (la semilla es explícita):
                # la decisión real sale idéntica con o sin conteo.
                shadow = decide(
                    state,
                    num_simulations=self.decision_simulations,
                    seed=seed,
                    policy=policy,
                )
            state = replace(
                state,
                partner_hand=mate_hands[0],
                partner_hands=mate_hands,
                partner_actives=mate_actives,
            )
            original = _brain_module.simulate_equity
            active_hands = [
                mate_hands[i] for i in range(len(mates)) if mate_actives[i]
            ]
            folded_hands = [
                mate_hands[i] for i in range(len(mates)) if not mate_actives[i]
            ]
            dead_only = policy.folded_partner_dead_only
            known_extra = list(active_hands)
            if not dead_only:
                known_extra += folded_hands

            def _wrapped_trio(hands, **kwargs):  # noqa: ANN001, ANN202
                if folded_hands and dead_only:
                    prev = kwargs.get("dead_cards") or ()
                    kwargs["dead_cards"] = tuple(prev) + tuple(
                        c for h in folded_hands for c in h
                    )
                if known_extra:
                    uo = kwargs.get("unknown_opponents", 0)
                    if uo >= 1:
                        kwargs["unknown_opponents"] = max(
                            0, uo - len(active_hands)
                        )
                    return original([hands[0], *known_extra], **kwargs)
                return original(hands, **kwargs)

            _brain_module.simulate_equity = _wrapped_trio
            try:
                decision = decide(
                    state,
                    num_simulations=self.decision_simulations,
                    seed=seed,
                    policy=policy,
                )
            finally:
                _brain_module.simulate_equity = original
            if shadow is not None:
                stats = self.team_change_stats
                stats["decisions"] += 1
                if shadow.action != decision.action:
                    stats["action_changed"] += 1
                    code = 1
                elif abs(float(shadow.amount) - float(decision.amount)) > 1e-9:
                    stats["amount_changed"] += 1
                    code = 2
                else:
                    code = 0
                self.team_change_events.append(
                    [ctx.hand_no, street_index, seat, code]
                )
            return decision
        return decide(
            state,
            num_simulations=self.decision_simulations,
            seed=seed,
            policy=policy,
        )

    # -- flujo de la mano ----------------------------------------------------

    def play_hand(
        self,
        button: int,
        hand_no: int = 0,
        start_stacks_cents: list[int] | None = None,
    ) -> HandOutcome:
        self._decision_ordinals.nueva_mano()
        v = self.variant
        deck = list(FULL_DECK)
        Random(mezclar_semilla(
            self.seed, hand_no, dominio="omaha-cash-mazo")).shuffle(deck)
        holes: list[tuple[Card, ...]] = []
        pos = 0
        for _ in range(NUM_SEATS):
            holes.append(tuple(deck[pos : pos + v.hole_cards]))
            pos += v.hole_cards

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
            boards=[[] for _ in range(2 if v.double_board else 1)],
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
        ctx.last_kinds[sb_seat] = "post"
        ctx.last_kinds[bb_seat] = "post"
        ctx.current_bet = max(ctx.street_contrib)
        ctx.last_raise_cents = BB_CENTS
        self._assert_conserved(ctx)

        # Preflop
        ctx.first_actor = (button + 3) % NUM_SEATS
        self._betting_round(ctx, first_actor=ctx.first_actor, street_index=0)
        self._assert_conserved(ctx)

        # Flop / turn / river
        street_index = 1
        for street_cards in (3, 1, 1):
            if sum(1 for f in ctx.folded if not f) <= 1:
                break
            for board in ctx.boards:
                for _ in range(street_cards):
                    board.append(ctx.deck[ctx.deck_pos])
                    ctx.deck_pos += 1
            ctx.street_contrib = [0] * NUM_SEATS
            ctx.acted = [False] * NUM_SEATS
            ctx.current_bet = 0
            ctx.last_raise_cents = None
            ctx.raises_street = 0
            ctx.last_aggressor = None
            ctx.last_kinds = [None] * NUM_SEATS
            ctx.raises_after_action = [0] * NUM_SEATS
            ctx.bet_when_acted = [0] * NUM_SEATS
            ctx.min_raise_when_acted = [BB_CENTS] * NUM_SEATS
            ctx.first_actor = (button + 1) % NUM_SEATS
            self._betting_round(
                ctx, first_actor=ctx.first_actor, street_index=street_index
            )
            street_index += 1
            self._assert_conserved(ctx)

        live = [s for s in range(NUM_SEATS) if not ctx.folded[s]]
        payouts = settle_pots(ctx.hand_contrib, ctx.folded, ctx.holes, ctx.boards)
        assert sum(payouts) == sum(ctx.hand_contrib), "El reparto no conserva el bote"
        deltas = tuple(
            payouts[s] - ctx.hand_contrib[s] for s in range(NUM_SEATS)
        )
        if self.check_invariants:
            final_total = sum(
                ctx.start_stacks[s] + deltas[s] for s in range(NUM_SEATS)
            )
            assert final_total == sum(ctx.start_stacks)
        return HandOutcome(
            deltas_cents=deltas,
            payouts_cents=tuple(payouts),
            pair_received_cents=payouts[0] + payouts[1],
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
                # Nadie puede apostar contra un campo all-in; solo puede
                # quedar pendiente la decisión de igualar de quien tiene fichas.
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

    def _record_action(self, ctx: _HandContext, seat: int) -> None:
        """A-007: al terminar la acción del asiento, memoriza la
        apuesta vigente y la subida mínima de este momento; es la
        referencia para decidir si la acción se le reabre después."""
        ctx.bet_when_acted[seat] = ctx.current_bet
        ctx.min_raise_when_acted[seat] = (
            ctx.last_raise_cents if ctx.last_raise_cents is not None else BB_CENTS
        )

    def _act(self, ctx: _HandContext, seat: int, street_index: int) -> None:
        live_count = sum(1 for f in ctx.folded if not f)
        to_call_cents = ctx.current_bet - ctx.street_contrib[seat]
        had_acted = ctx.acted[seat]  # ¿ya actuó en esta calle? (A-007)
        if ctx.boards and len(ctx.boards) == 2:
            boards_state: object = (list(ctx.boards[0]), list(ctx.boards[1]))
        else:
            boards_state = list(ctx.boards[0])
        # Still-to-act: orden de acción de la calle desde el primer
        # actor; cuentan los que quedan DESPUÉS del héroe en ese
        # orden, no foldeados, con fichas y que aún no han actuado.
        order = [(ctx.first_actor + k) % NUM_SEATS for k in range(NUM_SEATS)]
        seat_idx = order.index(seat)
        still_to_act = sum(
            1
            for s in order[seat_idx + 1 :]
            if not ctx.folded[s] and not ctx.acted[s] and ctx.stacks[s] > 0
        )
        # Conteo del apostador (§13): si el héroe enfrenta una
        # apuesta, el apostador es el último agresor de la calle;
        # su conteo de acciones agresivas en la mano viaja en el
        # estado. Si el apostador es un COMPAÑERO conocido del
        # héroe (pareja fija 0–1, pareja rotada de la mesa mixta
        # o trío), NO se plomea: contra el socio la equity ya es
        # exacta y condicionarla sobre un rival aleatorio sería
        # un error.
        bettor_actions: int | None = None
        if (
            to_call_cents > 0
            and ctx.last_aggressor is not None
            and ctx.last_aggressor != seat
        ):
            partner_seats: set[int] = set()
            if self.config == CONFIG_PAREJA and seat in HERO_SEATS:
                partner_seats = {1 - seat}
            team_pair = getattr(self, "team_pair", None)
            if team_pair is not None and seat in team_pair:
                partner_seats = {s for s in team_pair if s != seat}
            team_seats = getattr(self, "team_seats", None)
            if (
                team_seats is not None
                and seat in team_seats
                and getattr(self, "team_vision", True)
            ):
                partner_seats = {s for s in team_seats if s != seat}
            if ctx.last_aggressor not in partner_seats:
                bettor_actions = ctx.aggressive_hand[ctx.last_aggressor]
        state = DecisionState(
            hand=ctx.holes[seat],
            boards=boards_state,  # type: ignore[arg-type]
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
            raises_faced_street=ctx.raises_street,
            raises_faced_hand=ctx.raises_hand,
            hero_last_action=ctx.last_kinds[seat],
            raises_since_hero_action=(
                ctx.raises_street - ctx.raises_after_action[seat]
                if ctx.last_kinds[seat] in ("raise", "bet")
                else 0
            ),
            still_to_act=still_to_act,
            total_invested_pct=ctx.hand_contrib[seat]
            / (
                ctx.start_stacks[seat]
                if ctx.start_stacks and ctx.start_stacks[seat] > 0
                else self.start_stack_cents
            ),
            bettor_aggressive_actions=bettor_actions,
        )
        limits = pot_limit_limits(state)
        decision = self._decide_for(ctx, seat, state, street_index)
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
            ctx.last_kinds[seat] = "fold"
            self._record_action(ctx, seat)
            return
        if action == Action.CHECK:
            ctx.last_kinds[seat] = "check"
            self._record_action(ctx, seat)
            return
        if action == Action.CALL:
            apply_add(min(to_call_cents, stack))
            ctx.last_kinds[seat] = "call"
            self._record_action(ctx, seat)
            return
        # A-007 — reapertura: quien ya actuó en la calle y solo
        # enfrenta incrementos que, ACUMULADOS desde su última acción,
        # no completan una subida mínima, no puede resubir: su RAISE
        # se degrada a CALL por el monto vigente. Quien aún no ha
        # actuado (had_acted False) conserva todas sus opciones.
        if (
            had_acted
            and ctx.current_bet - ctx.bet_when_acted[seat]
            < ctx.min_raise_when_acted[seat]
        ):
            apply_add(min(to_call_cents, stack))
            ctx.last_kinds[seat] = "call"
            self._record_action(ctx, seat)
            return
        # RAISE (o apuesta inicial si current_bet == 0)
        desired = int(round(decision.amount * BB_CENTS))
        desired = min(desired, max_additional, stack)
        new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_cents, stack))  # degradado a call
            ctx.last_kinds[seat] = "call"
            self._record_action(ctx, seat)
            return
        min_increment = (
            ctx.last_raise_cents if ctx.current_bet > 0 else BB_CENTS
        ) or BB_CENTS
        min_new_bet = ctx.current_bet + min_increment if ctx.current_bet > 0 else BB_CENTS
        if new_bet < min_new_bet and desired < stack:
            desired = min(min_new_bet - ctx.street_contrib[seat], stack)
            new_bet = ctx.street_contrib[seat] + desired
        if new_bet <= ctx.current_bet:
            apply_add(min(to_call_cents, stack))
            ctx.last_kinds[seat] = "call"
            self._record_action(ctx, seat)
            return
        increment = new_bet - ctx.current_bet
        apply_add(desired)
        ctx.current_bet = new_bet
        if ctx.last_raise_cents is None or increment >= ctx.last_raise_cents:
            ctx.last_raise_cents = increment
        # Memoria de subidas: esta acción SÍ elevó la apuesta vigente.
        ctx.raises_street += 1
        ctx.raises_hand += 1
        ctx.aggressive_hand[seat] += 1
        ctx.last_aggressor = seat
        ctx.last_kinds[seat] = "raise"
        ctx.raises_after_action[seat] = ctx.raises_street
        self._record_action(ctx, seat)


def run_batch(
    *,
    variant: str = "PLO6",
    config: str = CONFIG_INDEPENDIENTES,
    hands: int = 300,
    seed: int = 0,
    decision_simulations: int = 60,
    hero_profile: str | None = None,
    start_stack_bb: float = 100.0,
    check_invariants: bool = False,
) -> dict:
    """Corre una tanda completa y devuelve el reporte (dict serializable).

    Los héroes (asientos 0 y 1) usan el perfil indicado; los rivales se
    reparten entre los perfiles de ``brain`` si existen (SEGURO /
    EQUILIBRADO / AGRESIVO / EQUILIBRADO) y si no, la Policy default.
    """
    hero_policy, hero_label, hero_found = _resolve_profile(
        hero_profile if hero_profile is not None else "EQUILIBRADO"
    )
    rival_policies: dict[int, Policy] = {}
    rival_labels: dict[int, str] = {}
    profiles_in_brain = hero_found
    cycle = ("SEGURO", "EQUILIBRADO", "AGRESIVO", "EQUILIBRADO")
    for i, seat in enumerate(RIVAL_SEATS):
        policy, label, found = _resolve_profile(cycle[i])
        rival_policies[seat] = policy
        rival_labels[seat] = label
        profiles_in_brain = profiles_in_brain or found

    table = Table(
        variant,
        config,
        seed=seed,
        decision_simulations=decision_simulations,
        start_stack_bb=start_stack_bb,
        hero_policy=hero_policy,
        rival_policies=rival_policies,
        check_invariants=check_invariants,
    )

    net_cents = [0] * NUM_SEATS
    pair_won_something = 0
    showdowns = 0
    start = time.perf_counter()
    for hand_no in range(hands):
        outcome = table.play_hand(button=hand_no % NUM_SEATS, hand_no=hand_no)
        for s in range(NUM_SEATS):
            net_cents[s] += outcome.deltas_cents[s]
        if outcome.pair_received_cents > 0:
            pair_won_something += 1
        if outcome.showdown:
            showdowns += 1
    runtime = time.perf_counter() - start

    def bb(cents: int) -> float:
        return round(cents / BB_CENTS, 2)

    pair_net_bb = bb(net_cents[0] + net_cents[1])
    per_seat = []
    for s in range(NUM_SEATS):
        net_bb = bb(net_cents[s])
        per_seat.append(
            {
                "seat": s,
                "role": "heroe" if s in HERO_SEATS else "rival",
                "profile": hero_label if s in HERO_SEATS else rival_labels[s],
                "net_bb": net_bb,
                "bb_per_100": round(net_bb / hands * 100, 2) if hands else 0.0,
            }
        )
    return {
        "variant": table.variant.key,
        "variant_label": table.variant.label,
        "config": config,
        "hands": hands,
        "seed": seed,
        "decision_simulations": decision_simulations,
        "big_blind": 1.0,
        "start_stack_bb": start_stack_bb,
        "hero_profile": hero_label,
        "brain_profiles_available": profiles_in_brain,
        "pair_net_bb": pair_net_bb,
        "pair_bb_per_100": round(pair_net_bb / hands * 100, 2) if hands else 0.0,
        "per_seat": per_seat,
        "pair_won_something_hands": pair_won_something,
        "pair_won_something_pct": round(pair_won_something / hands * 100, 2)
        if hands
        else 0.0,
        "showdown_hands": showdowns,
        "total_net_bb_all_seats": bb(sum(net_cents)),
        "runtime_seconds": round(runtime, 2),
    }
