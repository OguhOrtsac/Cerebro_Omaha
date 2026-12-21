"""Perfiles Shanky (PPL) como cerebro de Hold'em NO-LIMIT.

El intérprete PPL del proyecto (``ppl.py``) parsea los perfiles
de Shanky y decide sobre un ``PPLState``; su traducción de la
acción a ``brain.Decision`` (``ppl.PPLPlayer``) es POT-LIMIT,
porque nació para el banco de Omaha. Para Hold'em hace falta la
traducción NO-LIMIT: este módulo la trae al motor. Es el porte
declarado de la traducción del banco justo
(``benchmarks/run_shanky_bench.py``, ``_to_decision_nl`` y
``_HoldemPPLPlayer``, 2026-11-05), con la MISMA semántica:

- ``raisemax`` es all-in real (el stack entero).
- El mínimo de subida es el de no-limit: apuesta vigente +
  última subida (o la ciega grande al abrir).
- ``raisepot`` sigue siendo «igualar + el bote tras igualar»
  (la fórmula pot-limit, como en el banco).
- Si ninguna regla del perfil dispara, el default declarado
  del intérprete: check si no hay nada que igualar, fold si
  lo hay.

Las UNIDADES son las del intérprete: todo en ciegas grandes
(``PPLState.big_blind`` manda; el enchufe pasa la ciega real de
la mesa y las cantidades en fichas de la mesa, igual que hace
con ``holdem_brain`` — el intérprete solo compara razones
contra ``big_blind``, así que fichas con big_blind en fichas
equivale a ciegas con big_blind 1.0).

Este módulo NO decide qué perfil usa un asiento: eso es del
enchufe (``app_local/holdem_model_core.py``). Aquí solo vive el
jugador: un perfil parseado + sus variables de usuario por mano
+ su azar determinista.
"""

from __future__ import annotations

from pathlib import Path
from random import Random

from .brain import Action, Decision, DecisionState, pot_limit_limits
from .ppl import PPLProfile, PPLState, load_profile
from .semillas import semilla_perfil_mano

__all__ = [
    "HoldemProfilePlayer",
    "load_holdem_profile_player",
    "to_decision_nl",
    "default_decision_nl",
]


def default_decision_nl(state: PPLState) -> Decision:
    """El default declarado del intérprete cuando nada dispara."""
    if state.to_call > 0:
        return Decision(Action.FOLD, 0.0,
                        {"ppl": "default: nada disparó"})
    return Decision(Action.CHECK, 0.0,
                    {"ppl": "default: nada disparó"})


def _call_or_check_nl(state: PPLState, info: dict) -> Decision:
    if state.to_call > 0:
        return Decision(Action.CALL, state.to_call, info)
    return Decision(Action.CHECK, 0.0, info)


def to_decision_nl(spec, state: PPLState, rule_text: str = "") -> Decision:
    """Traduce la acción PPL a ``Decision`` con límites NO-LIMIT.

    Porte de ``_to_decision_nl`` del banco justo (ver el
    docstring del módulo): espejo de ``ppl._to_decision`` donde
    los topes son el stack y el mínimo es el de no-limit.
    ``spec`` es el ``_ActionSpec`` del intérprete (su ``kind`` y
    su ``value``); el monto devuelto es lo que el héroe AÑADE
    ahora, como en el resto de cerebros del proyecto.
    """
    info = {"ppl_rule": rule_text, "ppl_action": spec.kind}
    kind = spec.kind
    if kind == "fold":
        return (
            Decision(Action.FOLD, 0.0, info)
            if state.to_call > 0
            else Decision(Action.CHECK, 0.0, info)
        )
    if kind == "check":
        return (
            Decision(Action.FOLD, 0.0, info)
            if state.to_call > 0
            else Decision(Action.CHECK, 0.0, info)
        )
    if kind == "call":
        return (
            Decision(Action.CALL, state.to_call, info)
            if state.to_call > 0
            else Decision(Action.CHECK, 0.0, info)
        )
    if kind == "none":  # beep / sitout: sin acción jugable
        base = default_decision_nl(state)
        return Decision(base.action, base.amount, info)
    committed = state.hero_committed_street
    call_total = committed + state.to_call
    allin_total = committed + state.hero_stack
    if kind == "raisemax":
        target = allin_total
    else:
        dstate = DecisionState(
            hand=state.hand,
            boards=state.board,
            num_opponents=max(1, state.num_opponents),
            pot=state.pot,
            to_call=state.to_call,
            hero_stack=state.hero_stack,
            hero_committed=committed,
            last_raise_size=state.last_raise_size,
            big_blind=state.big_blind,
            position=state.position_name,
        )
        pl = pot_limit_limits(dstate)
        pot_raise_to = (
            pl.max_raise_to if pl.max_raise_to is not None else call_total
        )
        if kind == "raisepot":
            target = pot_raise_to
        elif kind == "raiseminact":
            target = call_total  # se levanta al mínimo NL justo después
        elif kind == "betpot":
            target = pot_raise_to if state.to_call > 0 else committed + state.pot
        elif kind == "raise_n":
            target = (spec.value or 0.0) * state.big_blind
        elif kind in ("raise_pct", "bet_pct"):
            target = call_total + (spec.value or 0.0) / 100.0 * state.pot
        elif kind == "bet_n":
            target = committed + (spec.value or 0.0) * state.big_blind
        else:  # pragma: no cover - kinds cerrados en el parser
            return _call_or_check_nl(state, info)
    # Mínimo no-limit: vigente + última subida (o la ciega al abrir).
    if state.current_bet > 0:
        min_raise_to = state.current_bet + max(
            state.last_raise_size or state.big_blind, state.big_blind
        )
    else:
        min_raise_to = state.big_blind
    target = min(target, allin_total)
    if target <= call_total:
        return _call_or_check_nl(state, info)
    if target < min_raise_to:
        target = min(min_raise_to, allin_total)
    add = target - committed
    if add <= state.to_call:
        return _call_or_check_nl(state, info)
    return Decision(Action.RAISE, add, info)


class HoldemProfilePlayer:
    """Un perfil Shanky como jugador de Hold'em: perfil parseado,
    variables de usuario por mano y azar propio determinista.

    Espejo de ``_HoldemPPLPlayer`` del banco justo, sin los
    contadores de conducta (esos son del banco, no del motor).
    """

    def __init__(self, profile: PPLProfile, *, seed: int = 0,
                 name: str = "") -> None:
        self.profile = profile
        self.name = name or Path(profile.source).stem or "perfil"
        self._seed_base = seed
        self._manos_sin_identidad = 0
        self.rng = Random(semilla_perfil_mano(seed, 0, dominio="ppl-holdem"))
        self.uservars: dict[str, bool] = {}
        self.last_decision = None

    def new_hand(self, hand_no=None, seat=-1) -> None:
        """Variables y azar viven lo que dura la mano (A-186)."""
        if hand_no is None:
            hand_no = self._manos_sin_identidad
            self._manos_sin_identidad += 1
        self.rng = Random(semilla_perfil_mano(
            self._seed_base, hand_no, seat, dominio="ppl-holdem"))
        self.uservars = {}
        self.last_decision = None

    def decide(self, state: PPLState) -> Decision:
        got = self.profile.decide(state, self.uservars, self.rng)
        self.last_decision = got
        if got is None:
            return default_decision_nl(state)
        return to_decision_nl(got.action, state, got.rule_text)


def load_holdem_profile_player(path: str | Path, *, seed: int = 0) -> HoldemProfilePlayer:
    """Atajo: archivo de perfil -> jugador de Hold'em listo."""
    return HoldemProfilePlayer(load_profile(path), seed=seed)
