"""Cerebro de decisión v1 para Mata Ases (Matahaces / Kill Aces).

Módulo LOCAL de estudio construido sobre ``plo6_engine.mataases``:
recibe un estado de decisión ya conocido (cartas propias, ayudas,
bote, cantidad por igualar, stack) y devuelve una acción con su
explicación numérica completa. No se conecta a ninguna sala, no lee
pantallas y no ejecuta clics: es lógica de decisión pura, auditable
número por número.

Reglas del juego que este cerebro respeta (fuente rectora:
https://mata-ases.com/, fijadas en ``mataases.py``):

- Cada jugador termina con 5 cartas propias; las calles de decisión
  tienen 2, 3, 4 y 5 cartas propias.
- Hay 3 ayudas comunitarias, de las que cada jugador usa UNA o
  NINGUNA en su mano final (regla 4-o-5 propias).
- Para ganar el showdown se necesita mínimo PAR DE ASES o mejor
  (calificación). Si nadie califica, el bote no se entrega.
- Es SIN LÍMITE: apuesta mínima = el brinco de la mesa; máxima =
  todo el stack (all-in posible en cualquier calle).

Política v1 (determinista dada la semilla; umbrales en
``MataasesPolicy`` y en los presets ``MATA_PROFILES``):

- La equity que manda es la de ``simulate_mataases``, que ya
  incorpora la regla de calificación: una mano que no califica al
  showdown no gana, y si nadie califica nadie cobra.
- REGLA DURA DE MANO MUERTA: con las 5 cartas propias repartidas y
  las 3 ayudas conocidas, la mejor mano legal ya está determinada.
  Si NO califica, no puede mejorar (no vienen más cartas y las
  ayudas ya están a la vista): ante cualquier apuesta se foldea y
  sin apuesta enfrente se pasa (check), pero NUNCA se apuesta por
  valor con ella. La explicación lo declara: «mano muerta, no
  califica». La regla es estructural: aplica igual en los tres
  perfiles, no es un umbral.
- Pot odds = por igualar / (bote + por igualar), con la igualada
  recortada al stack.
- Descuento por fragilidad de calificación (calles intermedias):
  la equity cruda se descuenta según la probabilidad de terminar
  calificando::

      factor = 1 - w * (1 - prob_qualify_hero)
      equity_ajustada = equity * factor

  donde ``w`` es el peso del perfil para la calle (temprana o
  tardía). Con ``prob_qualify_hero = 1`` no hay descuento; cuanto
  más baja la probabilidad de calificar, mayor el descuento.
  Equivalentemente, el umbral efectivo sobre la equity cruda sube:
  ``(pot_odds + margen) / factor``.
- Continuar (call) exige ``equity_ajustada >= pot_odds + margen``.
  El margen de las calles tempranas (2 y 3 cartas propias, las
  calles de entrada) es ``early_safety_margin``; el de las tardías
  (4 y 5 cartas), ``safety_margin``. Por debajo: fold (o check si
  es gratis).
- Raise por valor: ``equity_ajustada >= máx(pot_odds + raise_edge,
  raise_min_equity)`` y subida legal posible. Apuesta por valor sin
  apuesta enfrente: ``equity_ajustada >= bet_min_equity``. Los
  campos ``early_*`` de la política, cuando no son None, sustituyen
  a los generales SOLO en las calles tempranas.
- Tamaños SIN LÍMITE (no hay máximo pot-limit): la subida es una
  fracción del bote tras igualar según la fuerza (mismos escalones
  que brain.py: >= 0.75 de equity ajustada -> bote completo;
  >= 0.65 -> 3/4; resto de la zona de raise -> 1/2), recortada al
  intervalo legal [incremento mínimo, lo que queda de stack]. El
  incremento mínimo es el tamaño de la última subida
  (``last_raise_size``) o, si no se da, la apuesta enfrentada; sin
  apuesta enfrente, la apuesta mínima es el brinco (``min_bet``).
  Si el tamaño calculado agota el stack, la decisión es all-in y
  la explicación lo declara.
- ``prob_pot_rollover`` (probabilidad de que el bote no se entregue
  porque nadie califica) se calcula y se declara SIEMPRE en la
  explicación, pero en la v1 **no entra en la fórmula**: la equity
  del simulador ya paga 0 en exactamente esos escenarios, así que
  descontarla otra vez sería doble conteo. Queda como información
  de mesa (un bote que probablemente rueda cambia el contexto del
  torneo/partida, no la equity de esta mano).

Perfiles (``MATA_PROFILES``; la misma filosofía que brain.py):

- ``EQUILIBRADO``: los valores base de ``MataasesPolicy``. Default.
- ``SEGURO`` (tight): juega pocas manos. Márgenes temprano y tardío
  más altos, peso de calificación más pesado y umbrales de raise y
  de apuesta por valor más altos en todas las calles.
- ``AGRESIVO``: afloja SOLO en las calles tempranas (margen
  temprano 0.01, raise temprano desde 0.45 de equity ajustada,
  apuesta temprana desde 0.50, peso de calificación temprano más
  ligero) para entrar con más manos; en las calles tardías se cuida
  igual o más que EQUILIBRADO (margen tardío 0.05 contra 0.04, peso
  de calificación 0.30 contra 0.25, apuesta por valor 0.62 contra
  0.60; el raise tardío es idéntico). Y con la mano muerta foldea
  igual que todos: la regla dura no tiene perfil.

CEREBRO v2 (al final de este módulo, tras la v1 intacta): hereda el
núcleo de apuestas de la v1 y añade (a) la elección de visibilidad
de cada carta nueva con criterio propio
(:func:`choose_new_card_face_down`), (b) el voto de reparto del
bote acumulado cuando nadie califica (:func:`decide_split` /
``wants_split``) y (c) el presupuesto de simulaciones por
estimación parametrizado en la política con el valor medido en el
banco interno v1-vs-v2 (docs/mataases_cerebro_v2.md). La v1 sigue
seleccionable: :func:`decide_mataases` no cambia en nada.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, fields, replace
from typing import Sequence

from .brain import Action, Decision, ProfileName
from .mataases_bluff import maybe_bluff
from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .mataases import MataasesHand, best_hand_mataases, simulate_mataases
from .semillas import mezclar_semilla, semilla_decision, semilla_desde_vista

#: Calles con 2 o 3 cartas propias = calles tempranas (de entrada).
EARLY_MAX_OWN_CARDS = 3


def mataases_street(num_own_cards: int) -> str:
    """Calle derivada del número de cartas propias del héroe."""
    return {
        2: "reparto",
        3: "tercera",
        4: "cuarta",
        5: "quinta",
    }[num_own_cards]


@dataclass(frozen=True)
class MataasesPolicy:
    """Umbrales exactos de la política de Mata Ases (auditables).

    Los valores por defecto SON el perfil EQUILIBRADO. Los campos
    ``early_*`` opcionales, cuando no son None, sustituyen al valor
    general SOLO en las calles tempranas (2 y 3 cartas propias).
    """

    safety_margin: float = 0.04  # calles tardías (4 y 5 cartas)
    early_safety_margin: float = 0.06  # calles tempranas (2 y 3 cartas)
    qualify_penalty_weight: float = 0.25  # tardío
    early_qualify_penalty_weight: float | None = None  # None = el tardío
    raise_edge: float = 0.15
    raise_min_equity: float = 0.55
    bet_min_equity: float = 0.60
    # Overrides SOLO calles tempranas (None = usar el general)
    early_raise_edge: float | None = None
    early_raise_min_equity: float | None = None
    early_bet_min_equity: float | None = None
    # (equity ajustada mínima, fracción del bote tras igualar), de mayor a menor
    sizing_tiers: tuple[tuple[float, float], ...] = (
        (0.75, 1.0),
        (0.65, 0.75),
        (0.0, 0.50),
    )


# Presets oficiales. EQUILIBRADO es exactamente MataasesPolicy().
MATA_PROFILES: dict[str, MataasesPolicy] = {
    ProfileName.SEGURO.value: MataasesPolicy(
        safety_margin=0.06,
        early_safety_margin=0.12,  # entra con muy pocas manos
        qualify_penalty_weight=0.40,
        early_qualify_penalty_weight=0.45,
        raise_edge=0.20,
        raise_min_equity=0.62,
        bet_min_equity=0.68,
    ),
    ProfileName.EQUILIBRADO.value: MataasesPolicy(),
    ProfileName.AGRESIVO.value: MataasesPolicy(
        # Calles tempranas sueltas: entra con muchas más manos.
        early_safety_margin=0.01,
        early_raise_edge=0.08,
        early_raise_min_equity=0.45,
        early_bet_min_equity=0.50,
        early_qualify_penalty_weight=0.15,
        # Calles tardías cuidadosas: continuar cuesta MÁS que en
        # EQUILIBRADO (0.05 > 0.04), calificar pesa más (0.30 > 0.25)
        # y apostar por valor también (0.62 > 0.60); el raise tardío
        # queda idéntico (0.15 / 0.55).
        safety_margin=0.05,
        qualify_penalty_weight=0.30,
        bet_min_equity=0.62,
    ),
}

DEFAULT_MATA_PROFILE = ProfileName.EQUILIBRADO.value


def get_mata_profile(name: str | ProfileName) -> MataasesPolicy:
    """Devuelve el preset de un perfil por nombre (admite el Enum)."""
    key = name.value if isinstance(name, ProfileName) else str(name).strip().upper()
    try:
        return MATA_PROFILES[key]
    except KeyError:
        raise InvalidCardError(
            f"Perfil desconocido: {name!r}. Perfiles válidos: "
            f"{', '.join(sorted(MATA_PROFILES))}"
        ) from None


@dataclass(frozen=True)
class MataasesDecisionState:
    """Estado de decisión de Mata Ases: lo que el héroe sabe al actuar.

    ``own_cards``: sus cartas propias conocidas, de 2 a 5 (la calle
    se deriva de cuántas tenga). ``community``: las 3 ayudas si ya
    se revelaron, o vacío si aún no. ``known_dead``: cartas
    conocidas fuera del mazo que no son de nadie en concreto (en el
    juego real: las cartas visibles de los rivales), solo estrechan
    el mazo en el simulador (aproximación v1 de ``mataases.py``).
    ``pot`` es el bote total ANTES de la acción del héroe (incluye
    lo ya apostado en esta calle, también su aportación previa
    ``hero_committed``). ``to_call`` es lo que le falta por igualar.
    ``min_bet`` es el brinco de la mesa: la apuesta mínima legal.
    ``last_raise_size`` es el tamaño del último incremento de
    apuesta/subida en esta calle (para el mínimo de raise); si es
    None se usa ``to_call`` al enfrentar una apuesta.
    """

    own_cards: Sequence[CardLike]
    num_opponents: int
    pot: float
    to_call: float
    hero_stack: float
    community: Sequence[CardLike] = ()
    known_dead: Sequence[CardLike] = ()
    min_bet: float = 1.0
    hero_committed: float = 0.0
    last_raise_size: float | None = None
    position: str | None = None


@dataclass(frozen=True)
class NoLimitLimits:
    """Límites sin límite (no-limit) del héroe en este estado."""

    call_amount: float  # fichas que añade ahora para igualar
    pot_after_call: float  # bote si el héroe iguala
    min_raise_increment: float | None  # incremento mínimo legal
    max_additional: float  # máximo que puede añadir ahora = su stack
    can_raise: bool


def _validate_state(state: MataasesDecisionState) -> None:
    if (
        not isinstance(state.num_opponents, int)
        or isinstance(state.num_opponents, bool)
        or not 1 <= state.num_opponents <= 9
    ):
        raise InvalidCardError(
            f"num_opponents debe ser un entero entre 1 y 9; "
            f"recibido: {state.num_opponents!r}"
        )
    for name, value in (
        ("pot", state.pot),
        ("to_call", state.to_call),
        ("hero_stack", state.hero_stack),
        ("hero_committed", state.hero_committed),
    ):
        if value < 0:
            raise InvalidCardError(f"{name} no puede ser negativo: {value}")
    if state.min_bet <= 0:
        raise InvalidCardError(f"min_bet (brinco) debe ser positivo: {state.min_bet}")
    if state.pot + state.to_call <= 0:
        raise InvalidCardError("Bote y cantidad por igualar no pueden ser ambos 0.")
    if state.last_raise_size is not None and state.last_raise_size <= 0:
        raise InvalidCardError(
            f"last_raise_size debe ser positivo o None: {state.last_raise_size}"
        )


def _normalize_state(
    state: MataasesDecisionState,
) -> tuple[tuple[Card, ...], tuple[Card, ...], tuple[Card, ...]]:
    own = as_cards(state.own_cards)
    if len(own) not in (2, 3, 4, 5):
        raise InvalidCardError(
            f"las cartas propias deben ser 2, 3, 4 o 5 (las calles de "
            f"Mata Ases); recibidas: {len(own)}"
        )
    comm = as_cards(state.community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las ayudas comunitarias son 0 o 3; recibidas: {len(comm)}"
        )
    dead = as_cards(state.known_dead)
    ensure_no_duplicates(
        own + comm + dead, "cartas conocidas (propias + ayudas + muertas)"
    )
    return own, comm, dead


def no_limit_limits(state: MataasesDecisionState) -> NoLimitLimits:
    """Límites no-limit del héroe en este estado.

    Sin apuesta enfrente (``to_call = 0``): la apuesta mínima es el
    brinco (``min_bet``) y la máxima, todo el stack. Con apuesta
    enfrente: el incremento mínimo de una subida es el tamaño de la
    última subida (``last_raise_size``) o, si no se da, la apuesta
    enfrentada (``to_call``); el máximo sigue siendo todo el stack:
    no hay tope de bote, esa es la diferencia con ``pot_limit_limits``.
    """
    _validate_state(state)
    pot = float(state.pot)
    to_call = float(state.to_call)
    stack = float(state.hero_stack)

    call_amount = min(to_call, stack)
    pot_after_call = pot + call_amount

    if to_call > 0:
        min_increment = float(
            state.last_raise_size if state.last_raise_size is not None else to_call
        )
    else:
        min_increment = float(state.min_bet)

    can_raise = stack > call_amount and (stack - call_amount) >= min_increment
    return NoLimitLimits(
        call_amount=call_amount,
        pot_after_call=pot_after_call,
        min_raise_increment=min_increment if can_raise else None,
        max_additional=stack,
        can_raise=can_raise,
    )


def _sizing_fraction(adjusted_equity: float, policy: MataasesPolicy) -> float:
    for min_equity, fraction in policy.sizing_tiers:
        if adjusted_equity >= min_equity:
            return fraction
    return policy.sizing_tiers[-1][1]


def decide_mataases(
    state: MataasesDecisionState,
    profile: str | ProfileName | None = None,
    *,
    policy: MataasesPolicy | None = None,
    simulations: int = 1000,
    seed: int | None = 0,
) -> Decision:
    """Decisión de Mata Ases: acción, monto a añadir y explicación.

    El modo de juego se elige con ``profile`` (``"SEGURO"``,
    ``"EQUILIBRADO"`` — el default — o ``"AGRESIVO"``). Si se pasa
    una ``policy`` explícita, ella manda y el perfil se reporta como
    ``"PERSONALIZADO"`` en la explicación. La decisión es un
    ``Decision`` de brain.py (``Action`` + monto + explicación).
    """
    if policy is not None:
        profile_label = "PERSONALIZADO"
    elif profile is not None:
        policy = get_mata_profile(profile)
        profile_label = (
            profile.value
            if isinstance(profile, ProfileName)
            else str(profile).strip().upper()
        )
    else:
        policy = MATA_PROFILES[DEFAULT_MATA_PROFILE]
        profile_label = DEFAULT_MATA_PROFILE

    _validate_state(state)
    own, comm, dead = _normalize_state(state)

    street = mataases_street(len(own))
    early = len(own) <= EARLY_MAX_OWN_CARDS

    # La mejor mano actual solo está determinada al showdown: 5
    # propias Y las 3 ayudas a la vista. Solo entonces puede
    # declararse mano muerta sin ninguna duda.
    current_best: MataasesHand | None = None
    if len(own) == 5 and len(comm) == 3:
        current_best = best_hand_mataases(own, comm)
    dead_hand = current_best is not None and not current_best.qualifying

    sim = simulate_mataases(
        own,
        community=comm,
        num_opponents=state.num_opponents,
        simulations=simulations,
        seed=seed,
        known_dead=dead,
    )
    equity = float(sim["equity"])
    prob_qualify = float(sim["prob_qualify_hero"])
    prob_rollover = float(sim["prob_pot_rollover"])

    # Descuento por fragilidad de calificación (ver docstring).
    if early and policy.early_qualify_penalty_weight is not None:
        qualify_weight = policy.early_qualify_penalty_weight
    else:
        qualify_weight = policy.qualify_penalty_weight
    qualify_factor = 1.0 - qualify_weight * (1.0 - prob_qualify)
    adjusted = equity * qualify_factor

    limits = no_limit_limits(state)
    call_amount = limits.call_amount
    pot_odds = call_amount / (state.pot + call_amount) if call_amount > 0 else 0.0

    margin = policy.early_safety_margin if early else policy.safety_margin
    continue_threshold = pot_odds + margin
    effective_raw_threshold = (
        continue_threshold / qualify_factor if qualify_factor > 0 else float("inf")
    )

    if early:
        raise_edge = (
            policy.early_raise_edge
            if policy.early_raise_edge is not None
            else policy.raise_edge
        )
        raise_min_equity = (
            policy.early_raise_min_equity
            if policy.early_raise_min_equity is not None
            else policy.raise_min_equity
        )
        bet_min_equity = (
            policy.early_bet_min_equity
            if policy.early_bet_min_equity is not None
            else policy.bet_min_equity
        )
    else:
        raise_edge = policy.raise_edge
        raise_min_equity = policy.raise_min_equity
        bet_min_equity = policy.bet_min_equity
    raise_threshold = max(pot_odds + raise_edge, raise_min_equity)

    explanation: dict = {
        "game": "MATA_ASES",
        "street": street,
        "own_cards": len(own),
        "early_street": early,
        "profile": profile_label,
        "position": state.position,
        "equity": equity,
        "prob_win": float(sim["prob_win"]),
        "prob_win_sole": float(sim["prob_win_sole"]),
        "prob_qualify_hero": prob_qualify,
        "prob_pot_rollover": prob_rollover,
        "rollover_in_formula": False,
        "rollover_note": (
            "prob_pot_rollover se declara pero NO entra en la fórmula "
            "de la v1: la equity del simulador ya paga 0 cuando nadie "
            "califica; descontarla otra vez sería doble conteo."
        ),
        "qualify_penalty_weight": qualify_weight,
        "qualify_discount_factor": qualify_factor,
        "adjusted_equity": adjusted,
        "pot_odds": pot_odds,
        "continue_threshold": continue_threshold,
        "effective_raw_equity_threshold": effective_raw_threshold,
        "raise_threshold": raise_threshold if state.to_call > 0 else None,
        "bet_threshold": bet_min_equity if state.to_call == 0 else None,
        "safety_margin": margin,
        "margin_applied": margin,
        "current_hand": current_best.as_dict() if current_best else None,
        "dead_hand": dead_hand,
        "no_limit": {
            "call_amount": limits.call_amount,
            "pot_after_call": limits.pot_after_call,
            "min_raise_increment": limits.min_raise_increment,
            "max_additional": limits.max_additional,
            "can_raise": limits.can_raise,
            "min_bet": float(state.min_bet),
        },
        "num_simulations": simulations,
        "seed": seed,
        "num_opponents": state.num_opponents,
    }

    def finish(action: Action, amount: float, reason: str) -> Decision:
        amount = float(amount)
        explanation["all_in"] = amount > 0 and amount >= float(state.hero_stack)
        explanation["reason"] = (
            f"{reason} [Perfil {profile_label}; calle {street} "
            f"({len(own)} cartas propias); margen aplicado {margin:.2f}; "
            f"equity {equity:.3f}, ajustada {adjusted:.3f} (factor de "
            f"calificación {qualify_factor:.3f}); prob. de calificar "
            f"{prob_qualify:.3f}; prob. de que el bote no se entregue "
            f"{prob_rollover:.3f}.]"
        )
        return Decision(action=action, amount=amount, explanation=explanation)

    # REGLA DURA DE MANO MUERTA: antes que cualquier umbral y en
    # todos los perfiles. La mano ya no puede mejorar y no califica:
    # no se paga ni un centavo por ella ni se apuesta en su nombre.
    if dead_hand:
        assert current_best is not None
        detail = (
            f"Mano muerta, no califica: tu mejor mano legal es "
            f"{current_best.hand_class} y Mata Ases exige mínimo par "
            f"de ases o mejor para ganar el showdown; con las 5 "
            f"cartas propias y las 3 ayudas a la vista ya no puede "
            f"mejorar."
        )
        if state.to_call > 0:
            return finish(
                Action.FOLD,
                0.0,
                detail + " Ante una apuesta: fold, aunque la mano "
                "parezca «la mejor hasta ahora» — sin calificar no "
                "cobra nada.",
            )
        return finish(
            Action.CHECK,
            0.0,
            detail + " Sin apuesta enfrente: check; jamás se apuesta "
            "por valor con una mano que no puede cobrar.",
        )

    # Sin apuesta enfrente: check o apuesta por valor.
    if state.to_call == 0:
        if adjusted >= bet_min_equity and limits.can_raise:
            fraction = _sizing_fraction(adjusted, policy)
            amount = fraction * float(state.pot)
            amount = max(float(state.min_bet), amount)
            amount = min(amount, limits.max_additional)
            explanation["sizing_fraction"] = fraction
            return finish(
                Action.RAISE,
                amount,
                f"Apuesta por valor: equity ajustada {adjusted:.3f} "
                f">= umbral de apuesta {bet_min_equity:.2f}; tamaño "
                f"{fraction:.2f} del bote, sin límite (recortado a "
                f"[brinco, stack]).",
            )
        return finish(
            Action.CHECK,
            0.0,
            f"Check: equity ajustada {adjusted:.3f} bajo el umbral "
            f"de apuesta por valor {bet_min_equity:.2f} y no hay "
            f"apuesta enfrente.",
        )

    # Con apuesta enfrente.
    if adjusted < continue_threshold:
        return finish(
            Action.FOLD,
            0.0,
            f"Fold: equity ajustada {adjusted:.3f} < pot odds "
            f"{pot_odds:.3f} + margen {margin:.2f} (umbral "
            f"{continue_threshold:.3f}; sobre la equity cruda el "
            f"umbral efectivo es {effective_raw_threshold:.3f} por "
            f"el descuento de calificación).",
        )

    if adjusted >= raise_threshold and limits.can_raise:
        fraction = _sizing_fraction(adjusted, policy)
        increment = fraction * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        increment = min(increment, limits.max_additional - call_amount)
        explanation["sizing_fraction"] = fraction
        return finish(
            Action.RAISE,
            call_amount + increment,
            f"Raise por valor: equity ajustada {adjusted:.3f} >= "
            f"umbral de raise {raise_threshold:.3f}; incremento "
            f"{fraction:.2f} del bote tras igualar, sin límite "
            f"(recortado a [mínimo legal, stack]).",
        )

    return finish(
        Action.CALL,
        call_amount,
        f"Call: equity ajustada {adjusted:.3f} cubre el umbral de "
        f"continuación {continue_threshold:.3f} pero no el de raise "
        f"{raise_threshold:.3f}"
        + ("." if limits.can_raise else " (además no hay subida legal posible)."),
    )


# ===========================================================================
# CEREBRO v2
# ===========================================================================
#
# La v2 NO reescribe el núcleo de apuestas de la v1: lo hereda entero
# (``decide_mataases`` con los mismos umbrales y la misma regla dura
# de mano muerta) y añade las tres piezas que la v1 no tenía:
#
# (a) VISIBILIDAD PROPIA: la elección de si cada carta nueva se
#     recibe boca arriba o boca abajo la decide el cerebro con un
#     puntaje de ocultación por carta (:func:`concealment_score` y
#     :func:`choose_new_card_face_down`), en lugar de la heurística
#     prestada que el adaptador del banco tomaba de la política de
#     respaldo de la mesa.
# (b) VOTO DE REPARTO: cuando nadie califica y la mesa pregunta a
#     los que quedaron si reparten el bote acumulado o continúan
#     (regla de casa dictada por el Ingeniero: reparto solo si TODOS
#     aceptan; con un solo desacuerdo se abre otra mano con el bote
#     acumulado, SIN recargas para nadie y con el all-in llegando
#     hasta donde su stack alcanza), el cerebro vota con criterio
#     numérico (:func:`decide_split`): compara su parte igualitaria
#     cierta contra el valor esperado de la cadena de continuación.
# (c) PRESUPUESTO DE SIMULACIONES PARAMETRIZADO: el campo
#     ``simulations`` de :class:`MataasesPolicyV2` fija cuántas
#     simulaciones Monte Carlo usa cada estimación cuando decide la
#     política de mesa. El banco interno v1-vs-v2 pareado por
#     semilla (3 × 400 manos, campo base) NO midió diferencia
#     entre 20, 50 y 100 simulaciones por estimación — las tres
#     quedaron dentro del ruido del campo — así que el defecto se
#     queda en 20, el más barato de los estadísticamente iguales
#     (detalle y cifras en docs/mataases_cerebro_v2.md).


@dataclass(frozen=True)
class MataasesPolicyV2(MataasesPolicy):
    """Política v2: los umbrales exactos de la v1 + parámetros v2.

    Hereda TODOS los campos de :class:`MataasesPolicy` (el núcleo de
    apuestas es el de la v1, sin tocar) y añade:

    - ``simulations``: presupuesto Monte Carlo por estimación cuando
      la política de mesa decide sin que el llamador fije otro.
    - ``vis_*``: pesos del puntaje de ocultación (visibilidad).
    - ``split_*``: margen del voto de reparto (fracción del bote
      acumulado que se exige de más a la continuación para votar
      «continuar»; positivo = más favorable al reparto) y el
      presupuesto de la cadena Monte Carlo del voto.
    """

    simulations: int = 20
    # Visibilidad: puntaje de ocultación de una carta.
    vis_ace_score: float = 1.0  # un as oculto es lo que más se esconde
    vis_trips_score: float = 0.85  # completa un trío con dos visibles/oculta
    vis_pair_score: float = 0.60  # empareja otra carta propia: par oculto
    vis_draw_score: float = 0.30  # tercera+ del mismo palo: proyecto
    vis_rank_weight: float = 0.10  # las cartas altas esconden un poco más
    vis_flip_margin: float = 0.15  # histéresis para voltear la oculta
    # Voto de reparto del bote acumulado.
    split_margin_fraction: float = 0.0
    split_simulations: int = 300
    split_max_rounds: int = 25
    # Stack que se asume para cada rival cuando la vista del voto no
    # trae los stacks ajenos (la SplitVoteView de la mesa no los
    # trae): None = asumir el stack del propio héroe (simétrico).
    split_assumed_opponent_stack: float | None = None
    # Farol medido (módulo mataases_bluff): capa conmutable sobre la
    # decisión del núcleo. APAGADO por defecto — con el flag en
    # False, decide_mataases_v2 ni invoca la capa y la decisión es
    # bit a bit la de la v2. Las frecuencias son topes por perfil
    # (probabilidad de convertir un spot elegible); el resto son
    # puertas y tamaños declarados del módulo de farol.
    bluff_enabled: bool = False
    bluff_semi_frequency: float = 0.20  # EQUILIBRADO
    bluff_semi_qualify_gate: float = 0.55  # P(calificar) del proyecto
    bluff_semi_max_opponents: int = 3  # el farol multiway muere: tope
    bluff_semi_min_fold_equity: float = 0.10
    bluff_semi_fraction: float = 0.75  # tamaño del semi-farol (del bote tras igualar)
    bluff_pure_frequency: float = 0.12  # EQUILIBRADO
    bluff_pure_max_opponents: int = 2
    bluff_pure_min_fold_equity: float = 0.40
    bluff_pure_fraction: float = 0.75  # tamaño que representa fuerza
    bluff_pure_weak_qualify_gate: float = 0.25  # penúltima calle: pq <= esto
    bluff_pure_weak_equity_gate: float = 0.22  # penúltima calle: equity <= esto
    bluff_fold_compliance: float = 0.85  # P(no calificado abandona | apuesta)
    bluff_simulations: int = 200  # Monte Carlo de la fold equity
    # Estudio de tamaños SIN LÍMITE (docs/mataases_tamanos.md):
    # cómo se dimensionan las apuestas/subidas POR VALOR del núcleo.
    # La lógica de seguir/retirarse NO se toca en ningún modo: solo
    # cambia la fracción de bote del monto cuando el núcleo ya
    # decidió apostar/subir por valor.
    #   "tiers"    = el comportamiento histórico (defecto): los
    #                escalones de ``sizing_tiers`` por equity
    #                ajustada (1.0 / 0.75 / 0.50 del bote).
    #   "fixed"    = fracción fija ``sizing_fraction`` del bote en
    #                toda apuesta/subida por valor.
    #   "allin"    = todo el stack en toda apuesta/subida por valor.
    #   "doctrina" = por clase de spot cuando ya estamos matando
    #                (ver :func:`doctrine_spot_class`): extracción
    #                con tamaño chico en textura segura, protección
    #                con tamaño grande (o all-in con SPR corto) en
    #                textura peligrosa; fuera de esos spots manda
    #                "tiers".
    sizing_mode: str = "tiers"
    sizing_fraction: float = 1.0  # solo con sizing_mode="fixed"
    doctrine_extract_fraction: float = 1.0 / 3.0  # clase A: extracción
    doctrine_protect_fraction: float = 1.0  # clase B: protección
    doctrine_protect_allin_spr: float = 1.5  # clase B: all-in si stack <= esto × bote tras igualar
    doctrine_qualify_min: float = 0.90  # P(calificar) mínima para «ya estamos matando»
    doctrine_safe_win_min: float = 0.75  # P(ganar) mínima para textura «segura» (clase A)
    # Umbral de la densidad de cartas peligrosas del conteo simple:
    # se conserva SOLO como diagnóstico (la clasificación no lo
    # usa: el conteo satura en mesa de 7 — ver doctrine_spot_class).
    doctrine_danger_threshold: float = 0.30


def _as_v2(policy: MataasesPolicy, **overrides) -> MataasesPolicyV2:
    """Envuelve una política v1 en su versión v2 (mismos umbrales)."""
    values = {f.name: getattr(policy, f.name) for f in fields(MataasesPolicy)}
    values.update(overrides)
    return MataasesPolicyV2(**values)


#: Presets v2: los umbrales de apuestas son EXACTAMENTE los de la v1;
#: solo cambia el margen del voto (SEGURO reparte más fácil, AGRESIVO
#: prefiere seguir jugando la cadena) y los parámetros v2 comunes.
MATA_PROFILES_V2: dict[str, MataasesPolicyV2] = {
    ProfileName.SEGURO.value: _as_v2(
        MATA_PROFILES[ProfileName.SEGURO.value],
        split_margin_fraction=0.05,
        bluff_semi_frequency=0.10,
        bluff_pure_frequency=0.05,
    ),
    ProfileName.EQUILIBRADO.value: _as_v2(
        MATA_PROFILES[ProfileName.EQUILIBRADO.value]
    ),
    ProfileName.AGRESIVO.value: _as_v2(
        MATA_PROFILES[ProfileName.AGRESIVO.value],
        split_margin_fraction=-0.05,
        bluff_semi_frequency=0.35,
        bluff_pure_frequency=0.25,
    ),
}


def get_mata_profile_v2(name: str | ProfileName) -> MataasesPolicyV2:
    """Devuelve el preset v2 de un perfil por nombre (admite el Enum)."""
    key = name.value if isinstance(name, ProfileName) else str(name).strip().upper()
    try:
        return MATA_PROFILES_V2[key]
    except KeyError:
        raise InvalidCardError(
            f"Perfil desconocido: {name!r}. Perfiles válidos: "
            f"{', '.join(sorted(MATA_PROFILES_V2))}"
        ) from None


def _resolve_v2_policy(
    profile: str | ProfileName | None,
    policy: MataasesPolicy | MataasesPolicyV2 | None,
) -> tuple[MataasesPolicyV2, str]:
    """Resuelve (política v2, etiqueta de perfil) como en la v1."""
    if policy is not None:
        if isinstance(policy, MataasesPolicyV2):
            return policy, "PERSONALIZADO"
        return _as_v2(policy), "PERSONALIZADO"
    if profile is not None:
        resolved = get_mata_profile_v2(profile)
        label = (
            profile.value
            if isinstance(profile, ProfileName)
            else str(profile).strip().upper()
        )
        return resolved, label
    return MATA_PROFILES_V2[DEFAULT_MATA_PROFILE], DEFAULT_MATA_PROFILE


# ---------------------------------------------------------------------------
# (a) Visibilidad: qué carta conviene esconder
# ---------------------------------------------------------------------------


def concealment_score(
    card: CardLike,
    others: Sequence[CardLike],
    policy: MataasesPolicyV2 | None = None,
) -> float:
    """Cuánto vale ESCONDER ``card`` dadas las demás cartas propias.

    La idea rectora: lo que se esconde es la información que más le
    diría a la mesa sobre tu fuerza y tu camino a calificar.

    - Un **as** es lo más valioso de esconder (puntaje
      ``vis_ace_score``): un as a la vista anuncia que estás en el
      camino de la calificación o ya la tienes si hay otro as.
    - Una carta que **completa un trío** con dos propias (del mismo
      rango) esconde una mano ya calificada y fuerte
      (``vis_trips_score``).
    - Una carta que **empareja** a otra propia esconde un par — y
      con él, el camino corto a dos pares que califican
      (``vis_pair_score``).
    - Una carta que deja **tres o más del mismo palo** suma el
      puntaje de proyecto (``vis_draw_score``): esconde un proyecto
      de color que se cierra con cartas propias + una ayuda.
    - Las cartas altas esconden un poco más que las bajas
      (``vis_rank_weight`` escalado por el rango).

    ``others`` son las demás cartas propias del héroe (las visibles
    y la otra candidata a oculta). El puntaje es relativo: solo se
    usa comparando las dos candidatas a ser la carta oculta.
    """
    pol = policy if policy is not None else MataasesPolicyV2()
    c = as_cards((card,))[0]
    oth = as_cards(tuple(others))
    ranks = Counter(x.rank for x in oth)
    if c.rank == 14:
        score = pol.vis_ace_score
    elif ranks.get(c.rank, 0) >= 2:
        score = pol.vis_trips_score
    elif ranks.get(c.rank, 0) == 1:
        score = pol.vis_pair_score
    else:
        score = 0.0
    same_suit = sum(1 for x in oth if x.suit == c.suit)
    if same_suit >= 2:
        score += pol.vis_draw_score
    score += pol.vis_rank_weight * (c.rank - 2) / 12.0
    return score


def choose_new_card_face_down(
    own_up: Sequence[CardLike],
    own_down: CardLike,
    new_card: CardLike,
    *,
    policy: MataasesPolicyV2 | None = None,
) -> bool:
    """Decide si la carta nueva se recibe boca abajo (True) o arriba.

    La restricción del juego es «máximo una oculta»: si la nueva va
    boca abajo, la oculta actual se voltea y pasa a ser visible para
    todos. La elección real, entonces, es QUÉ carta queda oculta: la
    nueva o la que ya estaba. Se esconde la de mayor puntaje de
    ocultación, con una histéresis (``vis_flip_margin``): voltear la
    oculta actual tiene un costo de información — la carta que se
    voltea deja de ser un misterio — así que la nueva solo la
    desplaza si la supera por un margen claro.
    """
    pol = policy if policy is not None else MataasesPolicyV2()
    up = as_cards(tuple(own_up))
    down = as_cards((own_down,))[0]
    new = as_cards((new_card,))[0]
    ensure_no_duplicates(up + (down, new), "cartas de la elección de visibilidad")
    score_new = concealment_score(new, up + (down,), pol)
    score_down = concealment_score(down, up + (new,), pol)
    return score_new > score_down + pol.vis_flip_margin


# ---------------------------------------------------------------------------
# (b) Voto de reparto del bote acumulado (regla de casa)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MataasesSplitView:
    """Lo que el cerebro sabe cuando la mesa pregunta por el reparto.

    La pregunta llega cuando una mano terminó sin que nadie
    calificara y el bote quedó acumulado. Votan SOLO los jugadores
    que quedaron en la mano (los que no se retiraron); los que
    foldearon están fuera tanto del reparto como de la continuación.

    - ``accumulated_pot``: el bote acumulado en disputa.
    - ``ante``: el ante (brinco) que cada jugador pagaría por mano
      en la continuación.
    - ``hero_stack``: las fichas con las que el héroe quedó.
    - ``opponent_stacks``: las fichas de los demás que quedaron.

    Regla de casa que el voto pondera: si TODOS aceptan, el bote se
    reparte a partes iguales ya. Si UNO solo no acepta, se abre
    otra mano con el bote acumulado, sin recargas para nadie (cada
    quien juega con las fichas que trae; el que está all-in llega
    hasta donde su stack alcance) y solo entre los que quedaron.
    """

    accumulated_pot: float
    ante: float
    hero_stack: float
    opponent_stacks: tuple[float, ...]
    split_share_override: float | None = None


def _coerce_split_view(
    view, *, assumed_opponent_stack: float | None = None
) -> MataasesSplitView:
    """Acepta la vista completa o la vista real de la mesa.

    La ``SplitVoteView`` de ``mataases_table`` trae el bote, la parte
    exacta del asiento (``equal_share``), su stack, el ante y los
    asientos que quedaron — pero NO los stacks de los demás. Sin ese
    dato, la cadena asume que cada rival trae el stack del héroe
    (supuesto simétrico declarado, sobreescribible con
    ``assumed_opponent_stack`` / el campo de la política
    ``split_assumed_opponent_stack``), y la parte cierta es el
    ``equal_share`` exacto de la mesa, no bote/n redondeado.
    """
    if isinstance(view, MataasesSplitView):
        return view
    if hasattr(view, "accumulated_pot"):
        try:
            return MataasesSplitView(
                accumulated_pot=float(view.accumulated_pot),
                ante=float(view.ante),
                hero_stack=float(view.hero_stack),
                opponent_stacks=tuple(float(s) for s in view.opponent_stacks),
            )
        except (AttributeError, TypeError, ValueError) as exc:
            raise InvalidCardError(
                "vista de voto ilegible (forma accumulated_pot): "
                f"{view!r} ({exc})"
            ) from None
    if hasattr(view, "equal_share") and hasattr(view, "survivors"):
        try:
            hero_stack = float(view.stack)
            n_opps = max(0, len(view.survivors) - 1)
            opp_stack = (
                float(assumed_opponent_stack)
                if assumed_opponent_stack is not None
                else hero_stack
            )
            return MataasesSplitView(
                accumulated_pot=float(view.pot),
                ante=float(view.ante),
                hero_stack=hero_stack,
                opponent_stacks=(opp_stack,) * n_opps,
                split_share_override=float(view.equal_share),
            )
        except (AttributeError, TypeError, ValueError) as exc:
            raise InvalidCardError(
                "vista de voto ilegible (forma SplitVoteView de la "
                f"mesa): {view!r} ({exc})"
            ) from None
    raise InvalidCardError(
        "wants_split necesita una vista con accumulated_pot, ante, "
        "hero_stack y opponent_stacks, o la SplitVoteView de la mesa "
        f"(pot, equal_share, stack, survivors, ante); recibido: {view!r}"
    )


def _validate_split_view(view: MataasesSplitView) -> None:
    if view.accumulated_pot <= 0:
        raise InvalidCardError(
            f"el bote acumulado debe ser positivo: {view.accumulated_pot}"
        )
    if view.ante <= 0:
        raise InvalidCardError(f"el ante debe ser positivo: {view.ante}")
    if view.hero_stack < 0 or any(s < 0 for s in view.opponent_stacks):
        raise InvalidCardError("los stacks no pueden ser negativos")


def _continuation_chain_once(
    accumulated_pot: float,
    ante: float,
    stacks: Sequence[float],
    rng: random.Random,
    max_rounds: int,
) -> float:
    """Una cadena de continuación; devuelve la ganancia neta del héroe.

    Modelo declarado de la continuación (regla de casa): solo juegan
    los que quedaron, cada mano nueva cuesta el ante a cada quien
    (o todo su stack si es menor: ese es su alcance, la fracción del
    bote que puede cobrar si gana), NO hay recargas, y el bote
    acumulado crece con los antes hasta que alguien califica y lo
    cobra — o hasta que un solo jugador conserva fichas y se lo
    lleva sin oposición. Las rondas modelan SOLO el ante (sin
    apuestas posteriores): es la aproximación v1 del voto, pensada
    para ponderar el bote acumulado, que es lo que está en disputa.
    Si las rondas se agotan con bote vivo (raro: el rollover por
    ronda es ≤ ~34 % mano a mano y ≤ ~13 % con 4+), el cierre le
    asigna al héroe su parte igualitaria entre los que tienen
    fichas.
    """
    live = [float(s) for s in stacks]
    pot = float(accumulated_pot)
    hero_net = 0.0
    for _ in range(max_rounds):
        alive = [i for i, s in enumerate(live) if s > 0]
        if len(alive) <= 1:
            if alive and alive[0] == 0:
                hero_net += pot
            pot = 0.0
            break
        contrib: dict[int, float] = {}
        for i in alive:
            pay = min(float(ante), live[i])
            live[i] -= pay
            contrib[i] = pay
            pot += pay
            if i == 0:
                hero_net -= pay
        deck = list(FULL_DECK)
        rng.shuffle(deck)
        pos = 0
        hands: dict[int, list[Card]] = {}
        for i in alive:
            hands[i] = deck[pos : pos + 5]
            pos += 5
        community = deck[pos : pos + 3]
        bests = {i: best_hand_mataases(hands[i], community) for i in alive}
        qualified = {i: b for i, b in bests.items() if b.qualifying}
        if not qualified:
            continue  # nadie califica: el bote rueda a la siguiente mano
        best_score = min(b.score for b in qualified.values())
        winners = [i for i, b in qualified.items() if b.score == best_score]
        share = pot / len(winners)
        paid_out = 0.0
        for i in winners:
            reach = min(1.0, contrib[i] / float(ante)) if ante > 0 else 1.0
            take = share * reach
            live[i] += take
            paid_out += take
            if i == 0:
                hero_net += take
        pot -= paid_out
        if pot <= 1e-9:
            pot = 0.0
            break
        # Si un ganador all-in no alcanzó a cobrar todo (reach < 1),
        # el excedente sigue acumulado y la cadena continúa.
    else:
        alive = [i for i, s in enumerate(live) if s > 0]
        if pot > 0 and 0 in alive:
            hero_net += pot / len(alive)
    return hero_net


def estimate_continuation_value(
    view: MataasesSplitView,
    *,
    simulations: int = 300,
    seed: int | None = 0,
    max_rounds: int = 25,
) -> dict:
    """Valor esperado de CONTINUAR (no repartir) para el héroe.

    Monte Carlo de la cadena de continuación (ver
    :func:`_continuation_chain_once`): ganancia neta media del
    héroe en fichas — lo que cobra del bote acumulado y los antes
    frescos, menos los antes que paga — con las fichas reales de
    los que quedaron y sin recargas.
    """
    _validate_split_view(view)
    if simulations <= 0:
        raise InvalidCardError(f"simulations debe ser positivo: {simulations}")
    stacks = (float(view.hero_stack),) + tuple(
        float(s) for s in view.opponent_stacks
    )
    rng = random.Random(seed)
    total = 0.0
    for _ in range(simulations):
        total += _continuation_chain_once(
            view.accumulated_pot, view.ante, stacks, rng, max_rounds
        )
    return {
        "continuation_ev": total / simulations,
        "split_share": (
            float(view.split_share_override)
            if view.split_share_override is not None
            else float(view.accumulated_pot) / len(stacks)
        ),
        "n_players": len(stacks),
        "simulations": simulations,
        "max_rounds": max_rounds,
        "seed": seed,
    }


def decide_split(
    view,
    profile: str | ProfileName | None = None,
    *,
    policy: MataasesPolicy | MataasesPolicyV2 | None = None,
    simulations: int | None = None,
    seed: int | None = 0,
) -> dict:
    """Voto del cerebro ante la pregunta «¿repartir o continuar?».

    Criterio: se vota REPARTIR (True) cuando la parte igualitaria
    cierta, MÁS el margen del perfil (``split_margin_fraction``
    del bote acumulado), cubre el valor esperado de continuar::

        wants_split  <=>  bote/n + margen * bote  >=  EV(continuar)

    El margen se suma a la parte cierta: positivo = más favorable
    al reparto, la convención que declaran el docstring del campo
    en :class:`MataasesPolicyV2` y los comentarios de los presets.
    (La fórmula histórica comparaba ``bote/n >= EV + margen`` —
    el margen positivo ENDURECÍA el reparto, al revés de lo
    declarado; signo corregido el 2026-12-23, ver
    ``docs/higiene_doble_board_2026-12-23.md``.)

    Casos estructurales, antes que el Monte Carlo: si el héroe es
    el único que quedó, el bote es suyo de cualquier forma y se
    toma ya (True); si el héroe no tiene fichas, no puede pagar el
    ante de la continuación y su única vía de cobrar es el reparto
    (True). Devuelve el dict de explicación completo; el booleano
    del voto va en ``wants_split``.
    """
    pol, label = _resolve_v2_policy(profile, policy)
    v = _coerce_split_view(
        view, assumed_opponent_stack=pol.split_assumed_opponent_stack
    )
    _validate_split_view(v)
    n = 1 + len(v.opponent_stacks)
    split_share = (
        float(v.split_share_override)
        if v.split_share_override is not None
        else float(v.accumulated_pot) / n
    )
    margin_chips = pol.split_margin_fraction * float(v.accumulated_pot)

    if n == 1:
        return {
            "wants_split": True,
            "split_share": split_share,
            "continuation_ev": float(v.accumulated_pot),
            "margin_chips": margin_chips,
            "n_players": 1,
            "simulations": 0,
            "profile": label,
            "reason": (
                "Eres el único que quedó en la mano: el bote acumulado "
                "es tuyo repartiendo o continuando; se toma ya, sin "
                "arriesgarlo en otra mano."
            ),
        }
    if v.hero_stack <= 0:
        return {
            "wants_split": True,
            "split_share": split_share,
            "continuation_ev": 0.0,
            "margin_chips": margin_chips,
            "n_players": n,
            "simulations": 0,
            "profile": label,
            "reason": (
                "Sin fichas no puedes pagar el ante de la continuación "
                "(no hay recargas): tu única vía de cobrar algo del "
                "bote acumulado es el reparto."
            ),
        }

    sims = simulations if simulations is not None else pol.split_simulations
    estimate = estimate_continuation_value(
        v, simulations=sims, seed=seed, max_rounds=pol.split_max_rounds
    )
    ev = float(estimate["continuation_ev"])
    wants = split_share + margin_chips >= ev
    verdict = "repartir" if wants else "continuar"
    return {
        "wants_split": wants,
        "split_share": split_share,
        "continuation_ev": ev,
        "margin_chips": margin_chips,
        "n_players": n,
        "simulations": sims,
        "profile": label,
        "reason": (
            f"Voto: {verdict}. Parte igualitaria cierta "
            f"{split_share:.1f} más margen del perfil "
            f"{margin_chips:+.1f} = {split_share + margin_chips:.1f} "
            f"contra valor esperado de continuar "
            f"{ev:.1f} (cadena sin recargas, {sims} simulaciones): "
            f"{split_share + margin_chips:.1f} "
            f"{'>=' if wants else '<'} "
            f"{ev:.1f}."
        ),
    }


def wants_split(
    view,
    profile: str | ProfileName | None = None,
    *,
    policy: MataasesPolicy | MataasesPolicyV2 | None = None,
    simulations: int | None = None,
    seed: int | None = 0,
) -> bool:
    """El voto en una línea: True = acepta repartir el bote acumulado."""
    return bool(
        decide_split(
            view, profile, policy=policy, simulations=simulations, seed=seed
        )["wants_split"]
    )


# ---------------------------------------------------------------------------
# (d) Tamaños sin límite: clases de spot de la doctrina
# ---------------------------------------------------------------------------

#: Fracción «infinita» para expresar el all-in a través de los
#: escalones de tamaño del núcleo: el monto calculado se recorta al
#: stack en ``decide_mataases``, así que cualquier fracción enorme
#: equivale a empujar todo. Se usa en el modo ``allin`` y en la
#: clase B de la doctrina con SPR corto.
ALL_IN_SIZING_FRACTION = 1e9


def _live_danger_cards(
    own: tuple[Card, ...],
    comm: tuple[Card, ...],
    dead: tuple[Card, ...],
) -> tuple[int, int]:
    """(cartas peligrosas vivas, cartas no vistas) contra el héroe.

    Conteo simple de «textura peligrosa», solo con lo observable
    (las cartas mostradas de los rivales = ``dead``, las ayudas =
    ``comm`` y las propias). Se conserva como DIAGNÓSTICO: medido
    en spots reales satura (densidad ≥ 0.90 en el 100% de los
    spots con P(calificar) ≥ 0.90), así que la clasificación de la
    doctrina usa ``prob_win`` de la simulación — ver
    :func:`doctrine_spot_class`. Una carta no vista cuenta como
    PELIGROSA si le abre a algún rival un camino de calificación
    que hoy no tiene cerrado:

    - es un **as**: con otro as (visible, oculto o la ayuda) forma
      el par de ases que califica;
    - **empareja un rango visible** (de un rival o de las ayudas):
      alimenta dos pares o trío, que califican;
    - es del **palo con ≥3 cartas visibles de rivales**: alimenta
      el color (4–5 propias + a lo sumo 1 ayuda);
    - su rango cae en una **ventana de escalera** (5 rangos, con el
      as alto o bajo) que ya muestra ≥3 rangos distintos entre
      rivales y ayudas: alimenta la escalera.

    Aproximación declarada: no se asignan las cartas a un rival
    concreto (la misma limitación v1 de ``known_dead``: se sabe qué
    cartas están muertas, no de quién son); el conteo mide la
    densidad de salidas vivas en el mazo, no la probabilidad exacta
    de que un rival específico complete.
    """
    known = set(own) | set(comm) | set(dead)
    unseen = [c for c in FULL_DECK if c not in known]
    visible_ranks = {c.rank for c in dead} | {c.rank for c in comm}
    suit_counts = Counter(c.suit for c in dead)
    flush_suits = {s for s, n in suit_counts.items() if n >= 3}
    # Ventanas de escalera con ≥3 rangos distintos ya visibles.
    straight_ranks: set[int] = set()
    windows = [set(range(low, low + 5)) for low in range(2, 11)]
    windows.append({14, 2, 3, 4, 5})  # la rueda: el as juega bajo
    for window in windows:
        if len(window & visible_ranks) >= 3:
            straight_ranks |= window
    danger = 0
    for card in unseen:
        if (
            card.rank == 14
            or card.rank in visible_ranks
            or card.suit in flush_suits
            or card.rank in straight_ranks
        ):
            danger += 1
    return danger, len(unseen)


def doctrine_spot_class(
    state: MataasesDecisionState,
    policy: MataasesPolicyV2 | None = None,
    *,
    simulations: int | None = None,
    seed: int | None = 0,
) -> dict | None:
    """Clase de spot de la doctrina de tamaños, o None si no aplica.

    La doctrina del Ingeniero (2026-11-15) separa dos clases cuando
    YA ESTAMOS MATANDO — calificados (o con la calificación casi
    cerrada: ``prob_qualify_hero >= doctrine_qualify_min``) y con
    mano para apostar por valor:

    - **Clase A — extracción** (textura segura): el campo rara vez
      nos alcanza — ``prob_win >= doctrine_safe_win_min`` en la
      misma simulación —; tamaño chico
      (``doctrine_extract_fraction`` del bote) para que paguen.
    - **Clase B — protección** (textura peligrosa): calificados
      pero con probabilidad real de que el campo nos alcance o ya
      nos tenga (``prob_win < doctrine_safe_win_min``); tamaño
      grande (``doctrine_protect_fraction``) y all-in si el stack
      efectivo es corto (``hero_stack <=
      doctrine_protect_allin_spr × bote tras igualar``): cobrarle
      caro a los proyectos o cerrar la mano ya.

    Devuelve None cuando el héroe aún no está matando (su
    calificación no está casi cerrada): ahí la doctrina no dice
    nada y manda el tamaño histórico por escalones. La
    clasificación usa la MISMA simulación que el núcleo va a
    calcular (mismos parámetros y semilla: el resultado es
    idéntico).

    Por qué el peligro se mide con ``prob_win`` y no contando
    cartas: el conteo simple de «cartas que completan algo»
    (ases, emparejar rangos visibles, palos con ≥3 visibles,
    ventanas de escalera) se midió en spots reales de esta mesa
    (sonda del estudio de tamaños, 45 decisiones con
    P(calificar) ≥ 0.90) y SATURA: la densidad salió ≥ 0.90 en el
    100% de los spots — con 6 rivales mostrando 12+ cartas, casi
    toda carta no vista «completa algo» para alguien, y la clase
    A nunca se disparaba. ``prob_win`` de la simulación es la
    medida exacta de lo mismo que el conteo intentaba aproximar:
    integra sobre todas las cartas no vistas y todas las manos
    rivales compatibles con lo mostrado cuántas veces el campo
    termina ganándonos. El conteo se sigue calculando y se
    reporta en el resultado como diagnóstico
    (``danger_cards``/``danger_density``), pero no clasifica.
    """
    pol = policy if policy is not None else MataasesPolicyV2()
    _validate_state(state)
    own, comm, dead = _normalize_state(state)
    sims = simulations if simulations is not None else pol.simulations
    sim = simulate_mataases(
        own,
        community=comm,
        num_opponents=state.num_opponents,
        simulations=sims,
        seed=seed,
        known_dead=dead,
    )
    prob_qualify = float(sim["prob_qualify_hero"])
    if prob_qualify < pol.doctrine_qualify_min:
        return None
    danger, unseen = _live_danger_cards(own, comm, dead)
    density = danger / unseen if unseen else 0.0
    prob_win = float(sim["prob_win"])
    call_amount = min(float(state.to_call), float(state.hero_stack))
    pot_after_call = float(state.pot) + call_amount
    if prob_win < pol.doctrine_safe_win_min:
        spot_class = "B"
        if (
            pot_after_call > 0
            and float(state.hero_stack)
            <= pol.doctrine_protect_allin_spr * pot_after_call
        ):
            fraction = ALL_IN_SIZING_FRACTION
            sizing_kind = "allin_proteccion"
        else:
            fraction = float(pol.doctrine_protect_fraction)
            sizing_kind = "proteccion"
    else:
        spot_class = "A"
        fraction = float(pol.doctrine_extract_fraction)
        sizing_kind = "extraccion"
    return {
        "sizing_class": spot_class,
        "sizing_kind": sizing_kind,
        "sizing_fraction_applied": fraction,
        "danger_cards": danger,
        "unseen_cards": unseen,
        "danger_density": density,
        "prob_qualify_hero": prob_qualify,
        "prob_win": prob_win,
    }


# ---------------------------------------------------------------------------
# Decisión v2 (núcleo v1 + piezas v2)
# ---------------------------------------------------------------------------


def decide_mataases_v2(
    state: MataasesDecisionState,
    profile: str | ProfileName | None = None,
    *,
    policy: MataasesPolicy | MataasesPolicyV2 | None = None,
    simulations: int | None = None,
    seed: int | None = 0,
) -> Decision:
    """Decisión de Mata Ases con el cerebro v2.

    El núcleo de apuestas es EXACTAMENTE el de la v1 (se delega en
    :func:`decide_mataases` con los umbrales del perfil v2, que son
    los mismos números que los de la v1). Lo propio de la v2: el
    presupuesto de simulaciones sale de la política cuando el
    llamador no fija otro, y la explicación declara
    ``brain_version: 2``. Las otras dos piezas v2 no viven en esta
    función sino en sus hooks: la visibilidad en
    :func:`choose_new_card_face_down` y el voto en
    :func:`decide_split` / :func:`wants_split`.

    Capa de farol (conmutable): si la política trae
    ``bluff_enabled`` (defecto: apagado), la decisión del núcleo
    pasa por :func:`mataases_bluff.maybe_bluff`, que puede
    convertirla en semi-farol o farol puro bajo las guardas del
    módulo. Con el flag apagado la capa ni se invoca.

    Tamaños sin límite (conmutables): ``sizing_mode`` de la
    política (defecto ``"tiers"``, el comportamiento histórico)
    reescribe los escalones con los que el núcleo dimensiona sus
    apuestas/subidas por valor — fracción fija, all-in o la
    doctrina por clase de spot (:func:`doctrine_spot_class`) — sin
    tocar la lógica de seguir/retirarse. La explicación declara
    ``sizing_mode`` y, cuando la doctrina clasifica el spot,
    ``sizing_class`` (A extracción / B protección) con su conteo
    de cartas peligrosas. Detalle y medición:
    docs/mataases_tamanos.md.
    """
    pol, label = _resolve_v2_policy(profile, policy)
    sims = simulations if simulations is not None else pol.simulations
    # Tamaños sin límite (pieza (d)): el modo de tamaño reescribe
    # SOLO los escalones de fracción de bote con los que el núcleo
    # dimensiona sus apuestas/subidas por valor. Con el modo
    # histórico ("tiers") la política efectiva es la misma y la
    # delegación es bit a bit la de siempre.
    effective = pol
    sizing_info: dict = {"sizing_mode": pol.sizing_mode}
    if pol.sizing_mode == "fixed":
        effective = replace(
            pol, sizing_tiers=((0.0, float(pol.sizing_fraction)),)
        )
        sizing_info["sizing_fraction_applied"] = float(pol.sizing_fraction)
    elif pol.sizing_mode == "allin":
        effective = replace(
            pol, sizing_tiers=((0.0, ALL_IN_SIZING_FRACTION),)
        )
        sizing_info["sizing_fraction_applied"] = ALL_IN_SIZING_FRACTION
    elif pol.sizing_mode == "doctrina":
        spot = doctrine_spot_class(state, pol, simulations=sims, seed=seed)
        if spot is not None:
            effective = replace(
                pol,
                sizing_tiers=((0.0, float(spot["sizing_fraction_applied"])),),
            )
            sizing_info.update(spot)
    if effective is pol:
        if policy is not None:
            decision = decide_mataases(state, policy=pol, simulations=sims, seed=seed)
        elif profile is not None:
            decision = decide_mataases(state, profile=label, simulations=sims, seed=seed)
        else:
            decision = decide_mataases(
                state, profile=DEFAULT_MATA_PROFILE, simulations=sims, seed=seed
            )
    else:
        decision = decide_mataases(
            state, policy=effective, simulations=sims, seed=seed
        )
        # La delegación con política explícita etiqueta el perfil
        # como PERSONALIZADO; se restaura la etiqueta resuelta para
        # que la explicación siga diciendo el perfil real.
        decision.explanation["profile"] = label
    decision.explanation.update(sizing_info)
    decision.explanation["brain_version"] = 2
    decision.explanation["policy_simulations"] = pol.simulations
    if pol.bluff_enabled:
        # Capa de farol (mataases_bluff): solo con el flag encendido.
        # Con el flag apagado esta rama no existe y la decisión es
        # bit a bit la de la v2 — la identidad es estructural.
        bluff_decision = maybe_bluff(state, decision, pol, seed=seed)
        if bluff_decision is not None:
            return bluff_decision
    return decision


# ---------------------------------------------------------------------------
# Política de mesa (protocolo SeatView) del cerebro de Mata Ases
# ---------------------------------------------------------------------------


class MataasesBrainPolicy:
    """Adaptador del cerebro al protocolo de la mesa de banco.

    La mesa (``mataases_table``) pide ``policy(view) -> Decision``
    con la :class:`SeatView` de la mesa, llama a
    ``choose_face_down(view, new_card)`` cuando reparte una carta
    nueva y — con el hook de voto de la mesa — a
    ``wants_split(view)`` cuando nadie califica. Esta clase es ese
    adaptador, con la versión del cerebro seleccionable:

    - ``version=1``: reproduce el adaptador histórico de
      ``benchmarks/run_mataases_brain_batch.py``, incluida la
      heurística de visibilidad HEREDADA de la política de respaldo
      (boca abajo si la nueva es un as o empata el rango de la
      oculta). Sirve para comparar contra la v2 en igualdad de
      campo y semilla.
    - ``version=2`` (default): la visibilidad la decide el criterio
      propio de la v2 y el presupuesto de simulaciones por defecto
      es el de la política v2.

    El voto de reparto es maquinaria v2 en ambas versiones: una
    política configurada en v1 responde el voto con el criterio v2
    de su mismo perfil.
    """

    def __init__(
        self,
        profile: str | ProfileName | None = None,
        *,
        version: int = 2,
        simulations: int | None = None,
        seed: int | None = 0,
        bluff: bool = False,
    ) -> None:
        if version not in (1, 2):
            raise InvalidCardError(f"versión de cerebro válida: 1 o 2; {version}")
        self._version = version
        self._policy_v2, self._profile_label = _resolve_v2_policy(profile, None)
        self._simulations = simulations
        self._seed_base = (
            seed if seed is not None else random.Random().randrange(2**31)
        )
        # Farol medido (mataases_bluff): solo versión 2 y solo si se
        # pide explícito; con bluff=False (defecto) el comportamiento
        # es el histórico, decisión a decisión.
        self._bluff = bool(bluff) and version == 2
        self.name = f"cerebro_v{version}_{self._profile_label.lower()}" + (
            "_farol" if self._bluff else ""
        )

    # -- traducción vista de mesa -> estado del cerebro ------------------
    @staticmethod
    def _trim_dead(view) -> tuple:
        """Recorta las muertas al presupuesto del mazo (fórmula del
        banco: el simulador reparte 5 cartas nuevas por rival)."""
        own = list(view.own_cards)
        comm = list(view.community)
        num_opps = max(1, view.num_active_opponents)
        needed = (5 - len(own)) + num_opps * 5 + (3 - len(comm))
        budget = 52 - len(own) - len(comm) - needed
        return tuple(list(view.known_dead)[: max(0, budget)])

    def state_from_view(self, view) -> MataasesDecisionState:
        """Traduce la SeatView de la mesa al estado del cerebro."""
        return MataasesDecisionState(
            own_cards=tuple(view.own_cards),
            num_opponents=view.num_active_opponents,
            pot=float(view.pot),
            to_call=float(view.to_call),
            hero_stack=float(view.stack),
            community=tuple(view.community),
            known_dead=self._trim_dead(view),
            min_bet=float(view.ante),
            hero_committed=float(view.committed_street),
            last_raise_size=None,
        )

    def _seed_for_view(self, view) -> int:
        return semilla_desde_vista(
            self._seed_base, view, dominio="mataases-cerebro")

    def decision_from_state(
        self, state: MataasesDecisionState, *, seed: int | None = None
    ) -> Decision:
        """Decide con semilla pura del spot (A-186).

        Sin vista de mesa, la semilla sale del estado completo: sigue
        sin depender de llamadas anteriores.
        """
        if seed is None:
            seed = mezclar_semilla(
                self._seed_base, state, dominio="mataases-cerebro-estado")
        if self._version == 1:
            sims = self._simulations if self._simulations is not None else 20
            return decide_mataases(
                state,
                profile=self._profile_label,
                simulations=sims,
                seed=seed,
            )
        if self._bluff:
            # Misma política del perfil con el flag de farol
            # encendido: los umbrales no cambian, solo se añade la
            # capa. La etiqueta de perfil de la explicación pasa a
            # «PERSONALIZADO» por ir la política explícita (la
            # decisión en acción y monto es la que manda).
            pol = replace(self._policy_v2, bluff_enabled=True)
            return decide_mataases_v2(
                state,
                policy=pol,
                simulations=self._simulations,
                seed=seed,
            )
        return decide_mataases_v2(
            state,
            profile=self._profile_label,
            simulations=self._simulations,
            seed=seed,
        )

    # -- protocolo de la mesa --------------------------------------------
    def __call__(self, view):
        from .mataases_table import Decision as TableDecision

        if view.num_active_opponents == 0:
            return TableDecision("check" if view.to_call == 0 else "call")
        decision = self.decision_from_state(
            self.state_from_view(view), seed=self._seed_for_view(view))
        if decision.action == Action.FOLD:
            return TableDecision("fold")
        if decision.action == Action.CHECK:
            return TableDecision("check")
        if decision.action == Action.CALL:
            return TableDecision("call")
        raise_to = view.committed_street + int(round(decision.amount))
        return TableDecision("raise", raise_to)

    def choose_face_down(self, view, new_card) -> bool:
        """Visibilidad de la carta nueva, según la versión.

        v1: heurística heredada del respaldo. v2: criterio propio
        (:func:`choose_new_card_face_down`).
        """
        if self._version == 1:
            return new_card.rank == 14 or new_card.rank == view.own_down.rank
        return choose_new_card_face_down(
            view.own_up, view.own_down, new_card, policy=self._policy_v2
        )

    def wants_split(self, view) -> bool:
        """Voto de reparto (hook de la mesa): criterio v2 del perfil."""
        return wants_split(
            view, policy=self._policy_v2,
            seed=semilla_decision(
                self._seed_base, getattr(view, "hand_no", 0),
                "voto", view.seat, 0, dominio="mataases-voto-cerebro"))


def make_mataases_brain_policy(
    profile: str | ProfileName | None = None,
    *,
    version: int = 2,
    simulations: int | None = None,
    seed: int | None = 0,
    bluff: bool = False,
) -> MataasesBrainPolicy:
    """Fábrica de la política de mesa del cerebro de Mata Ases.

    Nota deliberada: NO se llama ``make_policy`` — ese es el nombre
    que la mesa busca para auto-enganchar un cerebro externo por
    defecto, y activarlo cambiaría el comportamiento histórico de
    los bancos (la política de respaldo dejaría de ser el default).
    Quien quiera sentar el cerebro real lo pasa explícitamente,
    como hace ``benchmarks/run_mataases_brain_batch.py``.

    ``bluff=True`` enciende la capa de farol medido
    (``mataases_bluff``) sobre la v2; por defecto va apagada.
    """
    return MataasesBrainPolicy(
        profile, version=version, simulations=simulations, seed=seed, bluff=bluff
    )
