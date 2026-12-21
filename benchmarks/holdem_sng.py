"""Motor de SNG de Hold'em para el banco del freno de torneo
(2026-12-08, Cuadrilla E; docs/freno_torneo_holdem.md).

El PRIMER banco de torneo de Hold'em del proyecto: la mesa de
cash (``holdem_table``) reinicia stacks cada mano y no sirve
para medir torneos; este motor juega SNG de 6 asientos con
stacks persistentes, ciegas crecientes por nivel, eliminación
y premios, reutilizando el reparto de botes laterales de
``holdem_table.settle_pots_holdem`` (conservación exacta) y
los decididores de siempre: nuestro cerebro
(``holdem_brain.decide_holdem``, vía un callable del banco
que además aplica la capa ICM como el camino vivo) y los
perfiles PPL de Shanky (``holdem_profiles``).

Disciplina del motor:

- Dinero en FICHAS enteras dentro del motor; los estados de
  los cerebros van en ciegas grandes DEL NIVEL (big_blind
  1.0), como en el banco de laboratorio de cash.
- El mazo de cada mano sale de un RNG sembrado por
  (semilla del SNG, nº de mano): el reparto NO depende de
  las decisiones, así que dos brazos con la misma semilla
  de SNG reparten cartas idénticas mano a mano — el pareado
  es por SNG y por mano.
- La MEMORIA DE RESUBIDA del héroe se lleva con la semántica
  exacta de ``table_session.decision_context`` (la fuente
  viva): ``raises_street`` cuenta apuestas/subidas de la
  calle (la apuesta inicial postflop vale 1; preflop las
  ciegas son posteos y no cuentan), la foto
  ``_raises_after_action`` de cada asiento se toma tras su
  acción (tras el incremento si subió) y
  ``raises_since_hero_action`` = raises_street - foto.
- Reglas de mesa declaradas: sin antes, sin rake; all-in
  corto no reabre la acción NO se modela (igual que la mesa
  de cash: cualquier aumento del bote por igualar reabre);
  en heads-up el botón es la ciega chica y actúa primero
  preflop. Empate de eliminación en la misma mano: ordena
  el stack al inicio de la mano (más fichas, mejor lugar).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from random import Random
from typing import Callable, Sequence

from plo6_engine.brain import Action, Decision
from plo6_engine.cards import FULL_DECK, Card
from plo6_engine.holdem_brain import HoldemDecisionState
from plo6_engine.holdem_table import settle_pots_holdem
from plo6_engine.ppl import PPLState
from plo6_engine.semillas import OrdinalesDecision, semilla_decision

NUM_SEATS = 6
#: Estructura declarada del banco: 1,000 fichas (50 BB al
#: nivel 1 — el orden de los stacks reales de la sesión: el
#: héroe vivo jugaba ~36 BB a media torneo), nivel cada 8
#: manos y escalera rápida para que el SNG cierre en
#: ~50-80 manos.
START_STACK = 1000
BUYIN = 100.0
#: Pozo 6 x 100 = 600: 1º 390 (65%), 2º 210 (35%).
PRIZES = (390.0, 210.0)
PRIZES_BUYINS = (3.9, 2.1)
PLACES_PAID = 2
HANDS_PER_LEVEL = 8
#: (SB, BB) por nivel, en fichas.
LEVELS = (
    (10, 20), (20, 40), (30, 60), (50, 100), (80, 160),
    (120, 240), (200, 400), (300, 600), (500, 1000),
    (800, 1600), (1200, 2400), (2000, 4000),
)
MAX_HANDS = 800

_STREETS = ("preflop", "flop", "turn", "river")
_NAMES_BY_COUNT = {
    6: ("BTN", "SB", "BB", "UTG", "MP", "CO"),
    5: ("BTN", "SB", "BB", "UTG", "CO"),
    4: ("BTN", "SB", "BB", "CO"),
    3: ("BTN", "SB", "BB"),
    2: ("BTN", "BB"),
}
_STREET_BUCKET = {"bets": 0, "raises": 0, "calls": 0,
                  "checks": 0, "folds": 0}

#: Decididor cerebral del banco: recibe el estado (en BB del
#: nivel), las simulaciones, la semilla y la foto de la mesa
#: en fichas (``table_info``: ciegas del nivel, stack detrás
#: y aportado del héroe, totales de los rivales vivos del
#: SNG y cuántos quedan) y devuelve la decisión con el monto
#: YA en fichas (el callable aplica la capa ICM del camino
#: vivo y convierte unidades).
BrainDecider = Callable[
    [HoldemDecisionState, int, int, dict], Decision]


@dataclass
class HandRecord:
    hand_no: int
    level: int
    deltas: tuple[int, ...]
    last_action: dict[int, str]  # asiento -> última acción aplicada
    hero_last_action: str | None = None
    hero_net: int = 0


@dataclass
class SngResult:
    finish: dict[int, int]  # asiento -> lugar (1 = ganador)
    prizes: dict[int, float]  # asiento -> premio en fichas
    hands_played: int
    bust_hand: dict[int, int | None]  # asiento -> mano del busto
    records: list[HandRecord] = field(default_factory=list)


class _Seat:
    __slots__ = ("stack", "folded", "hole")

    def __init__(self, stack: int) -> None:
        self.stack = stack
        self.folded = True
        self.hole: tuple[Card, ...] = ()


class SngEngine:
    """Un SNG completo de 6 asientos hasta un ganador."""

    def __init__(
        self,
        *,
        seed: int,
        hero_seat: int,
        brain_decider: BrainDecider,
        ppl_players: dict[int, object],
        decision_simulations: int = 60,
        start_stack: int = START_STACK,
        check_invariants: bool = True,
    ) -> None:
        self.seed = seed
        self.hero_seat = hero_seat
        self.brain_decider = brain_decider
        self.ppl_players = ppl_players  # asiento -> HoldemProfilePlayer
        self.decision_simulations = decision_simulations
        self.start_stack = start_stack
        self.check_invariants = check_invariants
        self.seats = [_Seat(start_stack) for _ in range(NUM_SEATS)]
        self.button = seed % NUM_SEATS
        self.hand_no = 0
        self._decision_ordinals = OrdinalesDecision()
        self.bust_hand: dict[int, int | None] = {
            s: None for s in range(NUM_SEATS)}
        self._finish_order: list[int] = []  # del ganador al último

    # -- utilidades ------------------------------------------------

    def _alive(self) -> list[int]:
        return [s for s in range(NUM_SEATS) if self.seats[s].stack > 0]

    def _next_live(self, seat: int) -> int:
        s = seat
        while True:
            s = (s + 1) % NUM_SEATS
            if self.seats[s].stack > 0:
                return s

    def _level(self) -> tuple[int, int, int]:
        idx = min(self.hand_no // HANDS_PER_LEVEL, len(LEVELS) - 1)
        sb, bb = LEVELS[idx]
        return idx + 1, sb, bb

    def _decision_seed(self, seat: int, street_index: int) -> int:
        # A-186: pura por spot. Los stacks persistentes sí pueden
        # cambiar legítimamente manos futuras; el ruido no cascada.
        ordinal = self._decision_ordinals.siguiente(
            self.hand_no, street_index, seat)
        return semilla_decision(
            self.seed, self.hand_no, street_index, seat, ordinal,
            dominio="holdem-sng-cerebro")

    def _position_name(self, seat: int, live: list[int]) -> str:
        order = []
        s = self.button
        for _ in range(len(live)):
            order.append(s)
            s = self._next_live(s)
        names = _NAMES_BY_COUNT[len(live)]
        return names[order.index(seat)]

    # -- el SNG ------------------------------------------------------

    def play(self) -> SngResult:
        total = NUM_SEATS * self.start_stack
        records: list[HandRecord] = []
        while len(self._alive()) > 1 and self.hand_no < MAX_HANDS:
            before = [self.seats[s].stack for s in range(NUM_SEATS)]
            rec = self._play_hand()
            records.append(rec)
            if self.check_invariants:
                assert sum(self.seats[s].stack
                           for s in range(NUM_SEATS)) == total, \
                    "conservación violada tras la mano"
            # Bustos de esta mano: orden por stack al inicio
            # (más fichas -> mejor lugar entre los caídos hoy).
            busted = [s for s in range(NUM_SEATS)
                      if before[s] > 0 and self.seats[s].stack == 0]
            # Orden de caída dentro de la mano: primero el de
            # MENOS fichas al inicio (peor lugar); los lugares
            # se asignan luego en reversa, así el de más
            # fichas de la misma mano queda mejor colocado.
            for s in sorted(busted, key=lambda s: before[s]):
                self.bust_hand[s] = self.hand_no
                self._finish_order.append(s)
            self.hand_no += 1
            if len(self._alive()) > 1:
                self.button = self._next_live(self.button)
        alive = self._alive()
        winner = alive[0] if alive else max(
            range(NUM_SEATS), key=lambda s: self.seats[s].stack)
        finish: dict[int, int] = {winner: 1}
        # _finish_order trae primero al ÚLTIMO eliminado...
        # se grabó en orden de caída: el primero en caer es el
        # peor lugar. Lugares: ganador 1; el resto, de la
        # última caída a la primera.
        place = 2
        for s in reversed(self._finish_order):
            if s == winner:
                continue
            finish[s] = place
            place += 1
        # Si el tope de manos cortó el SNG, los vivos sin
        # lugar se ordenan por stack (declarado).
        for s in sorted((s for s in range(NUM_SEATS)
                         if s not in finish),
                        key=lambda s: -self.seats[s].stack):
            finish[s] = place
            place += 1
        prizes = {
            s: (PRIZES[finish[s] - 1] if finish[s] <= PLACES_PAID
                else 0.0)
            for s in range(NUM_SEATS)
        }
        return SngResult(
            finish=finish, prizes=prizes,
            hands_played=self.hand_no, bust_hand=dict(self.bust_hand),
            records=records)

    # -- una mano ----------------------------------------------------

    def _play_hand(self) -> HandRecord:
        self._decision_ordinals.nueva_mano()
        level, sb_chips, bb_chips = self._level()
        live = self._alive()
        deck_rng = Random(self.seed * 1_000_003 + self.hand_no * 97_409)
        deck = list(FULL_DECK)
        deck_rng.shuffle(deck)
        pos = 0
        for s in range(NUM_SEATS):
            seat = self.seats[s]
            if seat.stack > 0:
                seat.folded = False
                seat.hole = tuple(deck[pos:pos + 2])
                pos += 2
            else:
                seat.folded = True
                seat.hole = ()
        for seat, player in self.ppl_players.items():
            player.new_hand(self.hand_no, seat)

        hand_contrib = [0] * NUM_SEATS
        street_contrib = [0] * NUM_SEATS
        board: list[Card] = []
        self._hand_alive = list(live)
        # Memoria de resubida (semántica decision_context).
        self._raises_hand = 0
        self._log: list[tuple[int, int, str]] = []  # (calle, asiento, tipo)
        self._first_actor: dict[int, int] = {}
        self._opponents_on_flop: int | None = None

        if len(live) == 2:
            sb_seat = self.button
            bb_seat = self._next_live(self.button)
        else:
            sb_seat = self._next_live(self.button)
            bb_seat = self._next_live(sb_seat)

        # Posteos: la memoria los registra como «post» con la
        # foto de subidas en 0 (las ciegas no cuentan).
        self._raises_street = 0
        self._last_kind: dict[int, str] = {}
        self._raises_after: dict[int, int] = {}
        self._post(sb_seat, sb_chips, hand_contrib, street_contrib)
        self._post(bb_seat, bb_chips, hand_contrib, street_contrib)
        for s in (sb_seat, bb_seat):
            self._last_kind[s] = "post"
            self._raises_after[s] = 0

        first = (self.button if len(live) == 2
                 else self._next_live(bb_seat))
        self._betting_round(
            street_index=0, first_actor=first, board=board,
            hand_contrib=hand_contrib, street_contrib=street_contrib,
            bb_chips=bb_chips)
        for street_index, n_cards in ((1, 3), (2, 1), (3, 1)):
            live_now = [s for s in range(NUM_SEATS)
                        if not self.seats[s].folded]
            if len(live_now) <= 1:
                break
            for _ in range(n_cards):
                board.append(deck[pos])
                pos += 1
            for s in range(NUM_SEATS):
                street_contrib[s] = 0
            self._raises_street = 0
            self._last_kind = {}
            self._raises_after = {}
            # Con 0 o 1 jugador sin retirarse y con fichas ya
            # no puede abrirse apuesta en esta calle. Saltarla
            # conserva el resultado anterior y evita buscar
            # para siempre un asiento con stack cuando todos
            # quedaron all-in (caso real: semilla 2700001).
            if sum(self.seats[s].stack > 0 for s in live_now) <= 1:
                continue
            first = (bb_seat if len(live) == 2
                     else self._next_live(self.button))
            self._betting_round(
                street_index=street_index, first_actor=first,
                board=board, hand_contrib=hand_contrib,
                street_contrib=street_contrib, bb_chips=bb_chips)

        live_now = [s for s in range(NUM_SEATS)
                    if not self.seats[s].folded]
        if len(live_now) > 1:
            while len(board) < 5:
                board.append(deck[pos])
                pos += 1
        payouts = settle_pots_holdem(
            hand_contrib,
            [self.seats[s].folded for s in range(NUM_SEATS)],
            [self.seats[s].hole for s in range(NUM_SEATS)],
            board)
        assert sum(payouts) == sum(hand_contrib), "el reparto no conserva"
        deltas = tuple(payouts[s] - hand_contrib[s]
                       for s in range(NUM_SEATS))
        for s in range(NUM_SEATS):
            self.seats[s].stack += payouts[s]
        last_action: dict[int, str] = {}
        for _st, s, kind in self._log:
            last_action[s] = kind
        return HandRecord(
            hand_no=self.hand_no, level=level, deltas=deltas,
            last_action=last_action,
            hero_last_action=last_action.get(self.hero_seat),
            hero_net=deltas[self.hero_seat])

    def _post(self, seat: int, amount: int, hand_contrib,
              street_contrib) -> None:
        paid = min(amount, self.seats[seat].stack)
        self.seats[seat].stack -= paid
        street_contrib[seat] += paid
        hand_contrib[seat] += paid

    # -- ronda de apuestas --------------------------------------------

    def _betting_round(self, *, street_index: int, first_actor: int,
                       board: list[Card], hand_contrib,
                       street_contrib, bb_chips: int) -> None:
        self._first_actor[street_index] = first_actor
        current_bet = max(street_contrib)
        last_raise = bb_chips if street_index == 0 else None
        acted: set[int] = set()
        pointer = first_actor
        while True:
            live = [s for s in range(NUM_SEATS)
                    if not self.seats[s].folded]
            if len(live) <= 1:
                return
            with_chips = [s for s in live if self.seats[s].stack > 0]
            actor = None
            if len(with_chips) <= 1:
                if with_chips and street_contrib[with_chips[0]] < current_bet:
                    actor = with_chips[0]
                else:
                    return
            else:
                for k in range(NUM_SEATS):
                    s = (pointer + k) % NUM_SEATS
                    if self.seats[s].folded or self.seats[s].stack == 0:
                        continue
                    if street_contrib[s] < current_bet or s not in acted:
                        actor = s
                        break
                if actor is None:
                    return
            kind, current_bet, last_raise = self._act(
                actor, street_index=street_index, board=board,
                hand_contrib=hand_contrib,
                street_contrib=street_contrib,
                current_bet=current_bet, last_raise=last_raise,
                bb_chips=bb_chips)
            acted.add(actor)
            pointer = (actor + 1) % NUM_SEATS

    def _act(self, seat: int, *, street_index: int, board,
             hand_contrib, street_contrib, current_bet: int,
             last_raise: int | None, bb_chips: int):
        street = _STREETS[street_index]
        live = [s for s in range(NUM_SEATS) if not self.seats[s].folded]
        if street_index >= 1 and self._opponents_on_flop is None:
            self._opponents_on_flop = len(live) - 1
        to_call = current_bet - street_contrib[seat]
        stack = self.seats[seat].stack
        pot_chips = sum(hand_contrib)

        if seat in self.ppl_players:
            state = self._build_ppl_state(
                seat, street_index, board, live, hand_contrib,
                street_contrib, current_bet, last_raise, bb_chips)
            decision = self.ppl_players[seat].decide(state)
        else:
            state = HoldemDecisionState(
                hand=self.seats[seat].hole,
                board=list(board),
                num_opponents=len(live) - 1,
                pot=pot_chips / bb_chips,
                to_call=to_call / bb_chips,
                hero_stack=stack / bb_chips,
                hero_committed=street_contrib[seat] / bb_chips,
                last_raise_size=(
                    last_raise / bb_chips if last_raise is not None
                    else None),
                big_blind=1.0,
                position=self._position_name(seat, self._hand_alive),
                bet_limit="NO_LIMIT",
                raises_faced_street=self._raises_street,
                raises_faced_hand=self._raises_hand,
                hero_last_action=self._last_kind.get(seat),
                raises_since_hero_action=(
                    self._raises_street - self._raises_after.get(seat, 0)
                    if seat in self._last_kind else 0),
            )
            actuaron_calle = {s for si, s, _k in self._log
                              if si == street_index}
            table_info = {
                "hand_no": self.hand_no,
                "bb_chips": bb_chips,
                "hero_behind_chips": stack,
                "hero_hand_contrib_chips": hand_contrib[seat],
                "hero_total_chips": stack + hand_contrib[seat],
                "opp_totals_chips": tuple(
                    self.seats[s].stack + hand_contrib[s]
                    for s in self._hand_alive if s != seat),
                "players_remaining": len(self._hand_alive),
                # Banco de torneo de calls finales (2026-12-15):
                # stacks detrás de los rivales VIVOS EN LA MANO
                # (para saber si todos están all-in) y cuántos
                # rivales con fichas pueden aún actuar tras el
                # héroe en esta ronda (deben la apuesta actual o
                # no han actuado en la calle). Campos aditivos:
                # los demás decididores los ignoran.
                "opp_in_hand_behind_chips": tuple(
                    self.seats[s].stack for s in live if s != seat),
                "pueden_actuar_tras_heroe": sum(
                    1 for s in live
                    if s != seat and self.seats[s].stack > 0
                    and (street_contrib[s] < current_bet
                         or s not in actuaron_calle)),
            }
            decision = self.brain_decider(
                state, self.decision_simulations,
                self._decision_seed(seat, street_index), table_info)

        # Aplicación (la misma disciplina que holdem_table:
        # degradaciones a igualar y mínimo de subida). Los
        # decididores cerebrales del banco devuelven el monto
        # YA en fichas; los PPL deciden en BB del nivel y su
        # monto se convierte a fichas aquí.
        if seat in self.ppl_players:
            desired = int(round(decision.amount * bb_chips))
        else:
            desired = int(round(decision.amount))
        stack_now = self.seats[seat].stack

        def apply_add(amount: int) -> None:
            amount = max(0, min(amount, stack_now))
            self.seats[seat].stack -= amount
            street_contrib[seat] += amount
            hand_contrib[seat] += amount

        action = decision.action
        if action == Action.FOLD:
            if to_call > 0:
                self.seats[seat].folded = True
                kind = "fold"
            else:
                kind = "check"
        elif action == Action.CHECK:
            kind = "check"
        elif action == Action.CALL:
            apply_add(min(to_call, stack_now))
            kind = "call"
        else:  # RAISE / BET
            desired = min(desired, stack_now)
            new_bet = street_contrib[seat] + desired
            if new_bet <= current_bet:
                apply_add(min(to_call, stack_now))
                kind = "call" if to_call > 0 else "check"
            else:
                min_increment = last_raise if current_bet > 0 else bb_chips
                min_new_bet = current_bet + min_increment \
                    if current_bet > 0 else bb_chips
                if new_bet < min_new_bet and desired < stack_now:
                    desired = min(min_new_bet - street_contrib[seat],
                                  stack_now)
                    new_bet = street_contrib[seat] + desired
                if new_bet <= current_bet:
                    apply_add(min(to_call, stack_now))
                    kind = "call" if to_call > 0 else "check"
                else:
                    increment = new_bet - current_bet
                    apply_add(desired)
                    kind = "bet" if current_bet == 0 else "raise"
                    current_bet = new_bet
                    if last_raise is None or increment >= last_raise:
                        last_raise = increment
        # Memoria y registro: la foto se toma tras la acción
        # (tras el incremento si la acción fue apuesta/subida).
        if kind in ("bet", "raise"):
            self._raises_street += 1
            self._raises_hand += 1
        self._last_kind[seat] = kind
        self._raises_after[seat] = self._raises_street
        self._log.append((street_index, seat, kind))
        return kind, current_bet, last_raise

    # -- estado PPL (porte del _build_state del banco justo) -----------

    def _build_ppl_state(self, seat: int, street_index: int, board,
                         live: list[int], hand_contrib,
                         street_contrib, current_bet: int,
                         last_raise: int | None,
                         bb_chips: int) -> PPLState:
        street = _STREETS[street_index]
        board_t = tuple(board)
        counts: dict[str, dict[str, int]] = {}
        for si, _s, kind in self._log:
            bucket = counts.setdefault(
                _STREETS[si], dict(_STREET_BUCKET))
            bucket[{"bet": "bets", "raise": "raises", "call": "calls",
                    "check": "checks", "fold": "folds"}[kind]] += 1
        hero_actions = [(_STREETS[si], kind)
                        for si, s, kind in self._log if s == seat]
        first_actor_pre = self._first_actor.get(
            0, self._next_live(self._next_live(self.button)))
        pre_order = []
        s = first_actor_pre
        for _ in range(NUM_SEATS):
            pre_order.append(s)
            s = (s + 1) % NUM_SEATS

        def pos_index(x: int) -> int:
            return pre_order.index(x) + 1

        pre = [(s, k) for si, s, k in self._log if si == 0]
        raisers = [s for s, k in pre if k in ("bet", "raise")]
        callers = [s for s, k in pre if k == "call"]
        street_log = [(s, k) for si, s, k in self._log
                      if si == street_index]
        last_hero = max((i for i, (s, _k) in enumerate(street_log)
                         if s == seat), default=-1)
        raises_since = sum(
            1 for s, k in street_log[last_hero + 1:]
            if k in ("bet", "raise") and s != seat)
        last_aggro = max((i for i, (_s, k) in enumerate(street_log)
                          if k in ("bet", "raise")), default=-1)
        calls_since = sum(1 for _s, k in street_log[last_aggro + 1:]
                          if k == "call")
        first_actor = self._first_actor.get(street_index, first_actor_pre)
        order = []
        s = first_actor
        for _ in range(NUM_SEATS):
            order.append(s)
            s = (s + 1) % NUM_SEATS
        live_order = [s for s in order if s in live]
        idx = live_order.index(seat) if seat in live_order else 0
        rel = ("first" if idx == 0 else
               ("last" if idx == len(live_order) - 1 else "middle"))
        acted_street = {s for si, s, _k in self._log
                        if si == street_index}
        still = sum(
            1 for s in order[order.index(seat) + 1:]
            if s in live and s not in acted_street
            and self.seats[s].stack > 0)
        return PPLState(
            street=street,
            hand=tuple(self.seats[seat].hole),
            board=board_t,
            flop_board=board_t[:3] if len(board_t) >= 3 else (),
            turn_board=board_t[:4] if len(board_t) >= 4 else (),
            pot=sum(hand_contrib) / bb_chips,
            to_call=(current_bet - street_contrib[seat]) / bb_chips,
            hero_stack=self.seats[seat].stack / bb_chips,
            hero_committed_street=street_contrib[seat] / bb_chips,
            total_invested=hand_contrib[seat] / bb_chips,
            current_bet=current_bet / bb_chips,
            last_raise_size=(last_raise / bb_chips
                             if last_raise is not None else None),
            big_blind=1.0,
            position_name=self._position_name(seat, self._hand_alive),
            position_rel=rel,
            num_opponents=len(live) - 1,
            opponents_at_table=len(self._hand_alive) - 1,
            opponents_on_flop=self._opponents_on_flop or 0,
            still_to_act=still,
            opponent_stacks=tuple(
                self.seats[s].stack / bb_chips
                for s in live if s != seat),
            opponent_is_allin=any(
                self.seats[s].stack == 0 for s in live if s != seat),
            street_counts=counts,
            hero_actions=hero_actions,
            first_raiser_position=pos_index(raisers[0]) if raisers else None,
            last_raiser_position=pos_index(raisers[-1]) if raisers else None,
            first_caller_position=pos_index(callers[0]) if callers else None,
            last_caller_position=pos_index(callers[-1]) if callers else None,
            opponent_called_on_flop=any(
                si == 1 and s != seat and k == "call"
                for si, s, k in self._log),
            opponent_called_on_turn=any(
                si == 2 and s != seat and k == "call"
                for si, s, k in self._log),
            raises_since_last_play=raises_since,
            calls_since_last_raise=calls_since,
            preflop_last_aggressor_is_hero=(
                bool(raisers) and raisers[-1] == seat),
        )
