"""Cerebro de decisión v1 para Texas Hold'em (banco local de estudio).

Porta la filosofía del cerebro Omaha (``brain.py``) a Hold'em y la
declara como lo que es: una v1 construida para dar infraestructura al
banco comparativo contra perfiles externos (Shanky y futuros), NO un
cerebro «cerrado» ni medido todavía. Lo que se porta, decisión por
decisión, es:

- Preflop en la ESCALA RELATIVA a la cuota justa ``1/(n+1)``: la
  equity y las pot odds se multiplican por (rivales + 1) y se
  comparan contra un margen (puerta de precio) y un piso (puerta de
  fuerza). Es la recalibración de Omaha del 2026-11-03, porque el
  problema que corrige — la equity de cualquier mano cae con el
  número de rivales — existe igual en Hold'em.
- Desplazamiento por posición: se REUTILIZAN como punto de partida
  los valores adoptados en Omaha (paquete V2, ``docs/posicion.md``),
  leídos en tiempo de importación desde la ``Policy`` de Omaha para
  no duplicar literales. Declarado: en Hold'em esos desplazamientos
  NO se han medido; son el arranque, no el veredicto.
- Postflop: pot odds contra la equity Monte Carlo de
  ``holdem.simulate_holdem_equity`` — continuar exige equity >=
  pot odds + margen de seguridad; raise y apuesta por valor con los
  umbrales y el escalonado de tamaño (fracción del bote tras igualar)
  de la v1 de Omaha.
- Explicación obligatoria y auditable en cada decisión, con la misma
  forma de diccionario que en Omaha (equity, IC, umbrales en ambas
  escalas, desplazamientos de posición aplicados, límites legales).
- Límites validados SIEMPRE: el cerebro nunca propone un monto fuera
  de [mínimo legal, máximo permitido]. El Hold'em del banco es
  NO-LIMIT por defecto (declarado en ``HoldemDecisionState.bet_limit``
  y en cada explicación); el modo POT_LIMIT usa la misma fórmula que
  ``brain.pot_limit_limits`` (máximo = bote tras igualar), y un test
  garantiza la paridad con Omaha estado por estado.

Diferencia de reglas que el cerebro NO porta: no hay doble board ni
ajuste de scoop (Hold'em del banco es de un solo board) y la equity
es la de Hold'em (mejor 5 de 7), no la de Omaha.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from . import brain as _omaha_brain
from .brain import Action, Decision, street_of
from .cards import (
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .holdem import (
    simulate_holdem_equity,
    validate_holdem_board,
    validate_holdem_hole,
)

BET_LIMIT_NO_LIMIT = "NO_LIMIT"
BET_LIMIT_POT_LIMIT = "POT_LIMIT"
BET_LIMITS = (BET_LIMIT_NO_LIMIT, BET_LIMIT_POT_LIMIT)

# Punto de partida declarado: los desplazamientos de posición
# adoptados en Omaha (paquete V2 de docs/posicion.md). Se copian en
# cada Policy vía default_factory para no compartir el dict.
_OMAHA_DEFAULT_POLICY = _omaha_brain.Policy()


@dataclass(frozen=True)
class HoldemPolicy:
    """Umbrales de la política de Hold'em v1 (auditables).

    Los valores por defecto SON el perfil EQUILIBRADO y coinciden con
    los de Omaha v1 a propósito (port declarados, sin medir aún en
    Hold'em): postflop, margen de seguridad 0.03, raise
    pot odds + 0.15 con mínimo 0.55, apuesta por valor desde 0.60;
    preflop, las puertas relativas de Omaha (margen −0.12, piso 1.02,
    raise +0.50 con mínimo 1.15) y sus desplazamientos por posición.
    """

    safety_margin: float = 0.03
    raise_edge: float = 0.15
    raise_min_equity: float = 0.55
    bet_min_equity: float = 0.60
    # Preflop en escala relativa (cuota justa = 1.0). Solo preflop.
    preflop_rel_margin: float = -0.12
    preflop_rel_floor: float = 1.02
    preflop_raise_rel_edge: float = 0.50
    preflop_raise_min_rel: float = 1.15
    # Posición: los valores adoptados en Omaha como punto de partida
    # (NO medidos en Hold'em; ver el docstring del módulo).
    position_preflop_margin_shift: dict[str, float] = field(
        default_factory=lambda: dict(
            _OMAHA_DEFAULT_POLICY.position_preflop_margin_shift
        )
    )
    position_preflop_floor_shift: dict[str, float] = field(
        default_factory=lambda: dict(
            _OMAHA_DEFAULT_POLICY.position_preflop_floor_shift
        )
    )
    position_postflop_margin_shift: dict[str, float] = field(default_factory=dict)
    # (equity mínima, fracción del bote tras igualar), de mayor a menor
    sizing_tiers: tuple[tuple[float, float], ...] = (
        (0.75, 1.0),
        (0.65, 0.75),
        (0.0, 0.50),
    )


class HoldemProfileName:
    """Modos de juego seleccionables (mismos nombres que en Omaha)."""

    SEGURO = "SEGURO"
    EQUILIBRADO = "EQUILIBRADO"
    AGRESIVO = "AGRESIVO"


# Presets oficiales: los mismos números que los perfiles de Omaha
# (filosofía portada, declarada en el docstring del módulo).
HOLDEM_PROFILES: dict[str, HoldemPolicy] = {
    HoldemProfileName.SEGURO: HoldemPolicy(
        safety_margin=0.05,
        raise_edge=0.20,
        raise_min_equity=0.62,
        bet_min_equity=0.68,
        preflop_rel_margin=0.28,
        preflop_rel_floor=1.10,
        preflop_raise_rel_edge=0.60,
        preflop_raise_min_rel=1.24,
    ),
    HoldemProfileName.EQUILIBRADO: HoldemPolicy(),
    HoldemProfileName.AGRESIVO: HoldemPolicy(
        preflop_rel_margin=-0.22,
        preflop_rel_floor=0.95,
        preflop_raise_rel_edge=0.40,
        preflop_raise_min_rel=1.05,
        safety_margin=0.04,
        bet_min_equity=0.62,
    ),
}

DEFAULT_HOLDEM_PROFILE = HoldemProfileName.EQUILIBRADO


def get_holdem_profile(name: str) -> HoldemPolicy:
    """Devuelve el preset de un perfil de Hold'em por nombre."""
    key = str(name).strip().upper()
    try:
        return HOLDEM_PROFILES[key]
    except KeyError:
        raise InvalidCardError(
            f"Perfil de Hold'em desconocido: {name!r}. Perfiles válidos: "
            f"{', '.join(sorted(HOLDEM_PROFILES))}"
        ) from None


@dataclass(frozen=True)
class HoldemDecisionState:
    """Estado de decisión de Hold'em: todo lo que el héroe sabe al actuar.

    ``hand``: sus 2 cartas. ``board``: 0, 3, 4 o 5 cartas (la calle
    se deriva de su tamaño). ``pot`` es el bote total ANTES de la
    acción del héroe, incluyendo lo ya apostado en esta calle por
    todos (también su aportación previa ``hero_committed`` y la
    apuesta que enfrenta). ``to_call`` es lo que le falta por
    igualar. ``bet_limit``: ``"NO_LIMIT"`` (el default del banco de
    Hold'em) o ``"POT_LIMIT"``.
    """

    hand: Sequence[CardLike]
    num_opponents: int
    pot: float
    to_call: float
    hero_stack: float
    board: Sequence[CardLike] = ()
    hero_committed: float = 0.0
    last_raise_size: float | None = None
    big_blind: float = 1.0
    position: str | None = None
    bet_limit: str = BET_LIMIT_NO_LIMIT
    #: Cartas conocidas FUERA del mazo que no contienden: las de
    #: los compañeros de equipo (integración del enchufe, v2.9).
    #: El cerebro de Hold'em no tiene capa de equipo — no lee las
    #: manos de los socios como manos — pero sus cartas no pueden
    #: estar ni en un rival ni en el board, y salen del mazo de la
    #: simulación. Vacío = el comportamiento de siempre.
    dead_cards: Sequence[CardLike] = ()


@dataclass(frozen=True)
class HoldemLimits:
    """Límites legales del héroe en este estado (no-limit o pot-limit)."""

    call_amount: float  # fichas que el héroe añade ahora para igualar
    pot_after_call: float  # bote si el héroe iguala
    min_raise_increment: float | None  # incremento mínimo sobre la igualada
    max_raise_increment: float | None  # incremento máximo sobre la igualada
    min_raise_to: float | None  # apuesta total en la calle si sube al mínimo
    max_raise_to: float | None  # apuesta total en la calle si sube al máximo
    max_additional: float  # máximo de fichas que puede añadir ahora
    can_raise: bool


def _validate_state(state: HoldemDecisionState) -> None:
    if state.num_opponents < 1:
        raise InvalidCardError(
            f"num_opponents debe ser >= 1; recibido: {state.num_opponents}"
        )
    for name, value in (
        ("pot", state.pot),
        ("to_call", state.to_call),
        ("hero_stack", state.hero_stack),
        ("hero_committed", state.hero_committed),
        ("big_blind", state.big_blind),
    ):
        if value < 0:
            raise InvalidCardError(f"{name} no puede ser negativo: {value}")
    if state.pot + state.to_call <= 0:
        raise InvalidCardError("Bote y cantidad por igualar no pueden ser ambos 0.")
    if state.last_raise_size is not None and state.last_raise_size <= 0:
        raise InvalidCardError(
            f"last_raise_size debe ser positivo o None: {state.last_raise_size}"
        )
    if state.big_blind <= 0:
        raise InvalidCardError(f"big_blind debe ser positivo: {state.big_blind}")
    if state.bet_limit not in BET_LIMITS:
        raise InvalidCardError(
            f"bet_limit desconocido: {state.bet_limit!r}; válidos: {BET_LIMITS}"
        )


def holdem_limits(state: HoldemDecisionState) -> HoldemLimits:
    """Límites legales según ``state.bet_limit``, siempre validados.

    NO_LIMIT: el máximo a añadir es todo el stack (no hay tope de
    bote). POT_LIMIT: la fórmula de ``brain.pot_limit_limits`` — el
    incremento máximo sobre la igualada es el bote tras igualar
    (máximo a añadir = ``pot + 2 * to_call``, antes del stack).
    En ambos: el incremento mínimo es la última subida
    (``last_raise_size`` o la apuesta enfrentada) y, sin apuesta
    enfrente, la ciega grande.
    """
    _validate_state(state)
    pot = float(state.pot)
    to_call = float(state.to_call)
    stack = float(state.hero_stack)
    committed = float(state.hero_committed)

    call_amount = min(to_call, stack)
    pot_after_call = pot + call_amount

    if to_call > 0:
        min_increment = float(
            state.last_raise_size if state.last_raise_size is not None else to_call
        )
    else:
        min_increment = float(state.big_blind)

    if state.bet_limit == BET_LIMIT_POT_LIMIT:
        max_additional = min(stack, call_amount + pot_after_call)
    else:  # NO_LIMIT: sin tope de bote, solo el stack
        max_additional = stack
    max_raise_increment = max_additional - call_amount
    can_raise = stack > call_amount and max_raise_increment >= min_increment

    return HoldemLimits(
        call_amount=call_amount,
        pot_after_call=pot_after_call,
        min_raise_increment=min_increment if can_raise else None,
        max_raise_increment=max_raise_increment if can_raise else None,
        min_raise_to=(committed + call_amount + min_increment) if can_raise else None,
        max_raise_to=(committed + max_additional) if can_raise else None,
        max_additional=max_additional,
        can_raise=can_raise,
    )


def _sizing_fraction(equity: float, policy: HoldemPolicy) -> float:
    for min_equity, fraction in policy.sizing_tiers:
        if equity >= min_equity:
            return fraction
    return policy.sizing_tiers[-1][1]


def decide_holdem(
    state: HoldemDecisionState,
    *,
    num_simulations: int = 1000,
    seed: int | None = 0,
    policy: HoldemPolicy | None = None,
    profile: str | None = None,
) -> Decision:
    """Decisión de Hold'em: acción, monto a añadir y explicación auditable.

    Devuelve el mismo tipo ``Decision`` (y las mismas ``Action``) que
    el cerebro Omaha, para que los bancos traten ambos cerebros
    igual. ``policy`` explícita manda sobre ``profile``; sin ninguno
    manda EQUILIBRADO.
    """
    if policy is not None:
        profile_label = "PERSONALIZADO"
    elif profile is not None:
        policy = get_holdem_profile(profile)
        profile_label = str(profile).strip().upper()
    else:
        policy = HOLDEM_PROFILES[DEFAULT_HOLDEM_PROFILE]
        profile_label = DEFAULT_HOLDEM_PROFILE
    _validate_state(state)
    hand = validate_holdem_hole(as_cards(state.hand), context="la mano del héroe")
    board = validate_holdem_board(as_cards(state.board), context="el board")
    dead = as_cards(state.dead_cards)
    ensure_no_duplicates(list(hand) + list(board) + list(dead),
                         "mano + board + cartas muertas del estado")

    street = street_of([len(board)])
    result = simulate_holdem_equity(
        [hand],
        board=board,
        num_simulations=num_simulations,
        seed=seed,
        unknown_opponents=state.num_opponents,
        dead_cards=dead,
    )
    hero = result.players[0]
    equity = hero.equity

    limits = holdem_limits(state)
    call_amount = limits.call_amount
    pot_odds = call_amount / (state.pot + call_amount) if call_amount > 0 else 0.0

    # Umbrales: preflop en escala relativa (con desplazamiento por
    # posición), postflop en pot odds + margen, igual que Omaha v1.
    position = state.position
    preflop_margin_shift = (
        policy.position_preflop_margin_shift.get(position, 0.0) if position else 0.0
    )
    preflop_floor_shift = (
        policy.position_preflop_floor_shift.get(position, 0.0) if position else 0.0
    )
    postflop_margin_shift = (
        policy.position_postflop_margin_shift.get(position, 0.0) if position else 0.0
    )

    fair_share: float | None = None
    relative_equity: float | None = None
    pot_odds_relative: float | None = None
    continue_threshold_relative: float | None = None
    raise_threshold_relative: float | None = None
    if street == "preflop":
        n_players = state.num_opponents + 1
        fair_share = 1.0 / n_players
        relative_equity = equity * n_players
        pot_odds_relative = pot_odds * n_players
        continue_threshold_relative = max(
            pot_odds_relative + policy.preflop_rel_margin + preflop_margin_shift,
            policy.preflop_rel_floor + preflop_floor_shift,
        )
        continue_threshold = continue_threshold_relative / n_players
        raise_threshold_relative = max(
            pot_odds_relative + policy.preflop_raise_rel_edge,
            policy.preflop_raise_min_rel,
        )
        raise_threshold = raise_threshold_relative / n_players
        bet_min_equity = policy.preflop_raise_min_rel / n_players
        base_margin = policy.preflop_rel_margin
        margin = continue_threshold - pot_odds
    else:
        base_margin = policy.safety_margin
        margin = base_margin + postflop_margin_shift
        continue_threshold = pot_odds + margin
        raise_threshold = max(pot_odds + policy.raise_edge, policy.raise_min_equity)
        bet_min_equity = policy.bet_min_equity

    explanation: dict = {
        "variant": "Texas Hold'em",
        "bet_limit": state.bet_limit,
        "street": street,
        "profile": profile_label,
        "position": state.position,
        "equity": hero.equity,
        "equity_ci": [hero.equity_ci_low, hero.equity_ci_high],
        "adjusted_equity": equity,
        "pot_odds": pot_odds,
        "continue_threshold": continue_threshold,
        "raise_threshold": raise_threshold if state.to_call > 0 else None,
        "bet_threshold": bet_min_equity if state.to_call == 0 else None,
        "safety_margin": margin,
        "margin_applied": margin,
        "base_safety_margin": base_margin,
        "fair_share": fair_share,
        "relative_equity": relative_equity,
        "pot_odds_relative": pot_odds_relative,
        "continue_threshold_relative": continue_threshold_relative,
        "raise_threshold_relative": raise_threshold_relative,
        "preflop_rel_margin": (
            policy.preflop_rel_margin if street == "preflop" else None
        ),
        "preflop_rel_floor": (
            policy.preflop_rel_floor if street == "preflop" else None
        ),
        "position_preflop_margin_shift": (
            preflop_margin_shift if street == "preflop" else None
        ),
        "position_preflop_floor_shift": (
            preflop_floor_shift if street == "preflop" else None
        ),
        "position_postflop_margin_shift": (
            postflop_margin_shift if street != "preflop" else None
        ),
        "limits": {
            "call_amount": limits.call_amount,
            "pot_after_call": limits.pot_after_call,
            "min_raise_to": limits.min_raise_to,
            "max_raise_to": limits.max_raise_to,
            "max_additional": limits.max_additional,
            "can_raise": limits.can_raise,
        },
        "num_simulations": num_simulations,
        "seed": seed,
        "num_opponents": state.num_opponents,
        "dead_cards": [str(c) for c in dead],
    }

    def finish(action: Action, amount: float, reason: str) -> Decision:
        if street == "preflop":
            reference_note = (
                f"; referencia preflop: cuota justa {fair_share:.3f} "
                f"(1/{state.num_opponents + 1}), equity relativa "
                f"{relative_equity:.2f}, umbral relativo de continuación "
                f"{continue_threshold_relative:.2f}"
            )
        else:
            reference_note = ""
        if street == "preflop" and (preflop_margin_shift or preflop_floor_shift):
            position_note = (
                f"; ajuste por posición {position}: margen "
                f"{preflop_margin_shift:+.2f}, piso {preflop_floor_shift:+.2f} "
                f"(puerta relativa resultante "
                f"{continue_threshold_relative:.2f})"
            )
        elif street != "preflop" and postflop_margin_shift:
            position_note = (
                f"; ajuste por posición {position}: margen de "
                f"continuación {postflop_margin_shift:+.2f}"
            )
        else:
            position_note = ""
        explanation["reason"] = (
            f"{reason} [Perfil {profile_label}; Hold'em "
            f"{state.bet_limit}; calle {street}; margen aplicado "
            f"{margin:.2f}{reference_note}{position_note}.]"
        )
        return Decision(action=action, amount=float(amount), explanation=explanation)

    # Sin apuesta enfrente: check o apuesta por valor.
    if state.to_call == 0:
        if equity >= bet_min_equity and limits.can_raise:
            fraction = _sizing_fraction(equity, policy)
            amount = fraction * float(state.pot)
            amount = max(float(state.big_blind), amount)
            amount = min(amount, limits.max_additional)
            explanation["sizing_fraction"] = fraction
            return finish(
                Action.RAISE,
                amount,
                f"Apuesta por valor: equity {equity:.3f} >= "
                f"{bet_min_equity:.2f}, tamaño {fraction:.2f} del bote.",
            )
        return finish(
            Action.CHECK,
            0.0,
            f"Check: equity {equity:.3f} bajo el umbral de apuesta por "
            f"valor {bet_min_equity:.2f} y no hay apuesta enfrente.",
        )

    # Con apuesta enfrente.
    if equity < continue_threshold:
        return finish(
            Action.FOLD,
            0.0,
            f"Fold: equity {equity:.3f} < pot odds {pot_odds:.3f} "
            f"+ margen {margin:.2f} (umbral {continue_threshold:.3f}).",
        )

    if equity >= raise_threshold and limits.can_raise:
        fraction = _sizing_fraction(equity, policy)
        increment = fraction * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        increment = min(increment, limits.max_raise_increment or increment)
        explanation["sizing_fraction"] = fraction
        return finish(
            Action.RAISE,
            call_amount + increment,
            f"Raise por valor: equity {equity:.3f} >= umbral de raise "
            f"{raise_threshold:.3f}; incremento {fraction:.2f} del bote "
            f"tras igualar, dentro de [mín, máx] legal "
            f"({state.bet_limit}).",
        )

    return finish(
        Action.CALL,
        call_amount,
        f"Call: equity {equity:.3f} cubre el umbral de continuación "
        f"{continue_threshold:.3f} pero no el de raise "
        f"{raise_threshold:.3f}"
        + ("" if limits.can_raise else " (además no hay subida legal posible)"),
    )
