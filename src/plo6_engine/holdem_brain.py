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
from itertools import combinations
from typing import Sequence

from . import brain as _omaha_brain
from .brain import Action, Decision, street_of
from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .evaluator import _EVALUATOR
from .holdem import (
    _holdem_score,
    simulate_holdem_equity,
    validate_holdem_board,
    validate_holdem_hole,
)
from .nuts import GRADE_NOT_NUTS, GRADE_NUTS, GRADE_SECOND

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
    # FRENO ANTE RESUBIDA (2026-12-08, Cuadrilla C;
    # docs/freno_db_holdem.md): el tope duro del informe de Nena
    # §4 en la puerta PROPIA de Hold'em (este cerebro no comparte
    # el ``decide()`` de Omaha). Solo postflop y solo si la acción
    # le volvió resubida al héroe (memoria del estado: la misma
    # definición que en Omaha). Sin la mejor mano posible del
    # board (grado NUTS de la escalera Hold'em, ver
    # ``holdem_nut_grade``): prohibido resubir; igualar solo con
    # proyecto real (``holdem_reraised_brake_min_strong_outs`` outs fuertes — color o
    # escalera, como los ``strong_outs`` de Omaha) y precio
    # barato (pot odds <= ``holdem_reraised_brake_max_call_pot_frac`` y to_call <=
    # ``holdem_reraised_brake_max_call_stack_frac`` * hero_stack) en flop/turn, con la
    # equity recalculada contra rango fuerte
    # (``holdem_reraised_brake_range_discount``) cubriendo el precio; en river y
    # ante all-in rival, fold. False = apagado (identidad: ni la
    # memoria ni el grado se computan).
    holdem_reraised_brake: bool = False
    holdem_reraised_brake_max_call_pot_frac: float = 0.25
    holdem_reraised_brake_max_call_stack_frac: float = 0.25
    holdem_reraised_brake_min_strong_outs: int = 8
    holdem_reraised_brake_range_discount: float = 0.0
    # Descuento por compromiso de stack (Cuadrilla F2, 2026-12-08;
    # docs/autopsia_showdown_holdem.md): cuando igualar se lleva al
    # menos ``stack_commit_frac`` de lo que le queda detrás al héroe,
    # el rango que apuesta por el stack NO es aleatorio — la equity
    # Monte Carlo (contra manos aleatorias) se multiplica por
    # (1 - ``stack_commit_equity_discount``) antes de TODAS las
    # puertas (continuación y raise; preflop y postflop). Con el
    # descuento en 0.0 la rama ni se evalúa: identidad bit a bit.
    # ADOPTADO 2026-12-13 en los perfiles vivos (HOLDEM_PROFILES
    # llevan 0.20; docs/adopciones_2026-12-13.md): re-medición
    # A-186, banco 1 z +5.61 y banco 2 z +5.65. El default de la
    # CLASE queda en 0.0 a propósito: las políticas de laboratorio
    # (holdem_lab_policies) heredan de la clase y sus tests de
    # identidad lo asumen; lo vivo manda vía perfil.
    stack_commit_frac: float = 0.5
    stack_commit_equity_discount: float = 0.0
    # PUERTA SNG DE AUTOPSIA (banco de autopsia de torneo,
    # 2026-12-14; docs/banco_autopsia_torneo_resultado.md):
    # margen extra de equity exigido a un CALL en la capa ICM
    # (``puerta_icm_holdem``) cuando el spot es burbuja o el
    # call es caro (to_call >= 0.25 * pot) — la autopsia de la
    # liga de torneo midió ahí la pérdida de los tres perfiles
    # T (calls finales y calls caros de burbuja). NO es el
    # freno de torneo (descartado, z −3.67): ese vive en
    # ``decide_holdem`` sobre spots resubidos; esta puerta vive
    # en la capa ICM y solo quita igualadas. El cerebro cash no
    # la ve: viaja del perfil a la puerta por parámetro. Con
    # 0.0 la rama ni se evalúa en la puerta: identidad bit a
    # bit. Default de clase Y de perfiles en 0.0: nada adoptado.
    sng_call_gate_extra_margin: float = 0.0
    # PUERTA SNG DE CALLS FINALES (banco de torneo de calls
    # finales, 2026-12-15; docs/banco_torneo_calls_finales_
    # resultado.md): variante de la puerta anterior SIN la
    # rama de burbuja y sin condición de precio. La puerta de
    # burbuja + caros firmó EN CONTRA (pooled z −3.63) porque
    # su rama de burbuja foldeaba calls caros netamente
    # ganadores (+63,578 en el brazo OFF), mientras su corte
    # de calls finales mejoraba en los tres perfiles
    # (+39,867 fichas). Esta perilla hermana exige el mismo
    # margen extra SOLO a los CALL que CIERRAN LA ACCIÓN
    # (tras ellos el héroe no puede volver a decidir en la
    # mano: call que lo deja all-in, todos los rivales vivos
    # all-in, o river sin rival con fichas que pueda actuar
    # tras él) — la operacionalización al decidir de la
    # definición de «call final» de la autopsia (mano cuyo
    # registro cierra con hero_last_action == "call"). La
    # bandera de cierre la computa el llamador (el motor del
    # banco) y viaja a ``puerta_icm_holdem`` por parámetro,
    # como la anterior. NO es el freno de torneo (descartado,
    # z −3.67). Con 0.0 la rama ni se evalúa: identidad bit a
    # bit. Default de clase Y de perfiles en 0.0: nada
    # adoptado.
    sng_final_call_extra_margin: float = 0.0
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
# (filosofía portada, declarada en el docstring del módulo), con
# F2 ENCENDIDO (stack_commit_equity_discount=0.20) en los tres
# desde la adopción del 2026-12-13 (docs/adopciones_2026-12-13.md).
# MARGEN 0.12 ENCENDIDO (safety_margin=0.12) en los tres desde la
# adopción del 2026-12-15 (docs/adopcion_margen_holdem_2026-12-15.md;
# banco de autopsia Hold'em: firma en los tres perfiles y en el
# pooled, z +5.74). El default de CLASE sigue en 0.03 a propósito:
# es la base del laboratorio (LAB_M012 ya trae su 0.12 explícito)
# y EQUILIBRADO lo fija aquí de forma explícita desde esta
# adopción, ya no por herencia de la clase.
HOLDEM_PROFILES: dict[str, HoldemPolicy] = {
    HoldemProfileName.SEGURO: HoldemPolicy(
        safety_margin=0.12,
        raise_edge=0.20,
        raise_min_equity=0.62,
        bet_min_equity=0.68,
        preflop_rel_margin=0.28,
        preflop_rel_floor=1.10,
        preflop_raise_rel_edge=0.60,
        preflop_raise_min_rel=1.24,
        stack_commit_equity_discount=0.20,
    ),
    HoldemProfileName.EQUILIBRADO: HoldemPolicy(
        safety_margin=0.12,
        stack_commit_equity_discount=0.20,
    ),
    HoldemProfileName.AGRESIVO: HoldemPolicy(
        preflop_rel_margin=-0.22,
        preflop_rel_floor=0.95,
        preflop_raise_rel_edge=0.40,
        preflop_raise_min_rel=1.05,
        safety_margin=0.12,
        bet_min_equity=0.62,
        stack_commit_equity_discount=0.20,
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
    #: Memoria de subidas de la mano en curso (2026-12-08,
    #: Cuadrilla C): la MISMA memoria que el ``DecisionState`` de
    #: Omaha, con la misma semántica — ``raises_faced_street``:
    #: subidas que ya ocurrieron en ESTA calle antes de la
    #: decisión (la apuesta inicial postflop vale 1; preflop, la
    #: primera subida libre vale 1 y las ciegas no cuentan);
    #: ``raises_faced_hand``: el acumulado de toda la mano;
    #: ``hero_last_action``: última acción del héroe en esta
    #: calle ("bet"/"raise"/"call"/"check"/"post"/"fold" o
    #: None); ``raises_since_hero_action``: subidas posteriores a
    #: esa acción. Con ``hero_last_action`` presente y
    #: ``raises_since_hero_action >= 1`` y ``to_call > 0``, la
    #: acción le volvió RESUBIDA al héroe. La plomea la sesión
    #: (``decision_context``, la misma fuente que Omaha) vía
    #: ``feed_core``; sin memoria declarada (los defaults), el
    #: freno no puede disparar y la decisión es la de siempre.
    raises_faced_street: int = 0
    raises_faced_hand: int = 0
    hero_last_action: str | None = None
    raises_since_hero_action: int = 0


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
    # Memoria de subidas: la misma validación que el
    # ``DecisionState`` de Omaha (conteos enteros >= 0, la mano
    # no puede traer menos que la calle, acción válida).
    for name, value in (
        ("raises_faced_street", state.raises_faced_street),
        ("raises_faced_hand", state.raises_faced_hand),
        ("raises_since_hero_action", state.raises_since_hero_action),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise InvalidCardError(f"{name} debe ser un entero >= 0: {value!r}")
    if state.raises_faced_hand < state.raises_faced_street:
        raise InvalidCardError(
            "raises_faced_hand no puede ser menor que raises_faced_street: "
            f"{state.raises_faced_hand} < {state.raises_faced_street}"
        )
    if state.hero_last_action is not None and state.hero_last_action not in (
        "bet",
        "raise",
        "call",
        "check",
        "post",
        "fold",
    ):
        raise InvalidCardError(
            f"hero_last_action inválida: {state.hero_last_action!r} "
            "(válidas: bet, raise, call, check, post, fold)"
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


@dataclass(frozen=True)
class HoldemNutGrade:
    """Grado de nuts de la mano hecha en Hold'em (escalera del board)."""

    grade: str  # GRADE_NUTS | GRADE_SECOND | GRADE_NOT_NUTS
    hero_score: int  # puntuación treys de su mejor 5 (menor = mejor)
    hero_category_name: str
    nuts_score: int  # mejor puntuación alcanzable por un par no visto
    rungs_above: int  # escalones distintos por encima de su mano

    def to_dict(self) -> dict:
        return {
            "grade": self.grade,
            "hero_category": self.hero_category_name,
            "rungs_above": self.rungs_above,
        }


def holdem_nut_grade(
    hand: Sequence[CardLike],
    board: Sequence[CardLike],
    dead_cards: Sequence[CardLike] = (),
) -> HoldemNutGrade:
    """Clasifica la mano hecha del héroe por cercanía a las nuts.

    El equivalente Hold'em de ``nuts.nut_grade`` (que es de Omaha:
    exactamente 2 de mano + 3 del board). Aquí la mano es la mejor
    5 entre las 2 propias y el board parcial (3, 4 o 5 cartas), y
    la escalera rival se construye enumerando todos los pares de
    cartas NO vistas (las muertas declaradas salen del conjunto):
    el grado cuenta cuántos resultados DISTINTOS de esos pares
    quedan estrictamente por encima de la mano del héroe —
    0 → NUTS (nadie puede tener algo mejor; a lo sumo empatan),
    1 → SEGUNDA_NUTS, 2+ → NO_NUTS. Es el «traer lo mejor» del
    freno: exacto y determinista, sin leer rangos ni historia.
    En flop/turn es el grado de la mano ACTUAL: las cartas por
    venir pueden cambiar las nuts.
    """
    hole_cards = validate_holdem_hole(as_cards(hand), context="la mano del héroe")
    board_cards = validate_holdem_board(as_cards(board), context="el board")
    if len(board_cards) not in (3, 4, 5):
        raise InvalidCardError(
            f"holdem_nut_grade requiere un board de 3, 4 o 5 cartas; "
            f"recibidas: {len(board_cards)}"
        )
    dead = as_cards(dead_cards)
    ensure_no_duplicates(
        list(hole_cards) + list(board_cards) + list(dead),
        "mano + board + cartas muertas (grado de nuts Hold'em)",
    )
    board_ints = [c.treys_int for c in board_cards]
    hero_score = _holdem_score([c.treys_int for c in hole_cards], board_ints)
    known = set(hole_cards) | set(board_cards) | set(dead)
    unseen = [c for c in FULL_DECK if c not in known]
    ladder: set[int] = set()
    for pair in combinations(unseen, 2):
        ladder.add(
            _holdem_score([pair[0].treys_int, pair[1].treys_int], board_ints)
        )
    nuts_score = min(ladder) if ladder else hero_score
    rungs_above = sum(1 for s in ladder if s < hero_score)
    if rungs_above == 0:
        grade = GRADE_NUTS
    elif rungs_above == 1:
        grade = GRADE_SECOND
    else:
        grade = GRADE_NOT_NUTS
    return HoldemNutGrade(
        grade=grade,
        hero_score=hero_score,
        hero_category_name=_EVALUATOR.class_to_string(
            _EVALUATOR.get_rank_class(hero_score)
        ),
        nuts_score=nuts_score,
        rungs_above=rungs_above,
    )


def holdem_strong_outs(
    hand: Sequence[CardLike],
    board: Sequence[CardLike],
    dead_cards: Sequence[CardLike] = (),
) -> int:
    """Outs fuertes de Hold'em: cartas no vistas que completan
    color o escalera en la siguiente carta.

    Espejo de los ``strong_outs`` de Omaha (``team_policy``: solo
    proyecto de color + escalera, sin contar mejoras de par): se
    enumeran las cartas no vistas y cuenta cada una que, al
    sumarse al board, le da al héroe color o escalera hecha
    (clases treys 1, 4 o 5). Si el héroe YA trae color o escalera
    hecha, no hay proyecto que contar: 0 (su mano está hecha, no
    «va a» una carta). Solo flop/turn; en river no hay carta que
    ver y devuelve 0.
    """
    hole_cards = validate_holdem_hole(as_cards(hand), context="la mano del héroe")
    board_cards = validate_holdem_board(as_cards(board), context="el board")
    if len(board_cards) not in (3, 4):
        return 0
    dead = as_cards(dead_cards)
    ensure_no_duplicates(
        list(hole_cards) + list(board_cards) + list(dead),
        "mano + board + cartas muertas (outs Hold'em)",
    )
    board_ints = [c.treys_int for c in board_cards]
    hole_ints = [c.treys_int for c in hole_cards]
    current_class = _EVALUATOR.get_rank_class(
        _holdem_score(hole_ints, board_ints)
    )
    if current_class in (1, 4, 5):
        return 0  # ya trae color o escalera hecha: no es proyecto
    known = set(hole_cards) | set(board_cards) | set(dead)
    outs = 0
    for card in FULL_DECK:
        if card in known:
            continue
        new_class = _EVALUATOR.get_rank_class(
            _holdem_score(hole_ints, board_ints + [card.treys_int])
        )
        if new_class in (1, 4, 5):
            outs += 1
    return outs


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

    # Descuento por compromiso de stack (F2): ver HoldemPolicy. La
    # equity «cruda» queda en la explicación; las puertas usan la
    # ajustada. Descuento 0.0 ⇒ ni se toca la variable (identidad).
    stack_commit_applied = (
        policy.stack_commit_equity_discount > 0.0
        and state.hero_stack > 0
        and state.to_call >= policy.stack_commit_frac * state.hero_stack
    )
    if stack_commit_applied:
        equity = equity * (1.0 - policy.stack_commit_equity_discount)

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
        "stack_commit_applied": bool(stack_commit_applied),
        "stack_commit_equity_discount": (
            policy.stack_commit_equity_discount if stack_commit_applied else 0.0
        ),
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

    # FRENO ANTE RESUBIDA (Cuadrilla C, 2026-12-08;
    # docs/freno_db_holdem.md): veredicto del tope duro del §4 en
    # esta puerta propia. «Me volvieron a subir» se deriva de la
    # memoria del estado con la MISMA definición que en Omaha.
    # Vale None (no ata), "CAP" (prohibido resubir; la igualada
    # queda la de las puertas) o "FOLD" (fold forzado). Con la
    # perilla en False no se computa nada: identidad.
    hero_was_reraised = bool(
        state.to_call > 0
        and state.hero_last_action
        in ("bet", "raise", "check", "call", "post")
        and state.raises_since_hero_action >= 1
    )
    holdem_brake_verdict: str | None = None
    holdem_brake_note = ""
    holdem_brake_grade: HoldemNutGrade | None = None
    holdem_brake_outs: int | None = None
    if (
        policy.holdem_reraised_brake
        and street != "preflop"
        and hero_was_reraised
    ):
        holdem_brake_grade = holdem_nut_grade(hand, board, dead)
        if holdem_brake_grade.grade != GRADE_NUTS:
            holdem_brake_equity = equity * (1.0 - policy.holdem_reraised_brake_range_discount)
            if state.to_call >= state.hero_stack:
                # All-in rival: fold salvo las nuts (ya filtrado).
                holdem_brake_verdict = "FOLD"
            elif street == "river":
                # Sin carta que ver y sin lo mejor: fold.
                holdem_brake_verdict = "FOLD"
            else:
                holdem_brake_outs = holdem_strong_outs(hand, board, dead)
                holdem_brake_cheap = (
                    pot_odds <= policy.holdem_reraised_brake_max_call_pot_frac
                    and state.to_call
                    <= policy.holdem_reraised_brake_max_call_stack_frac * state.hero_stack
                )
                holdem_brake_verdict = (
                    "CAP"
                    if (
                        holdem_brake_outs >= policy.holdem_reraised_brake_min_strong_outs
                        and holdem_brake_cheap
                        and holdem_brake_equity >= pot_odds
                    )
                    else "FOLD"
                )
        if holdem_brake_verdict is not None:
            explanation["hero_was_reraised"] = True
            explanation["holdem_reraised_brake"] = {
                "grade": holdem_brake_grade.grade if holdem_brake_grade else None,
                "verdict": holdem_brake_verdict,
                "strong_outs": holdem_brake_outs,
            }
            holdem_brake_note = (
                f"; FRENO Hold'em ante resubida: grado "
                f"{holdem_brake_grade.grade if holdem_brake_grade else '?'}, "
                f"veredicto {holdem_brake_verdict}"
                + (
                    f", outs fuertes {holdem_brake_outs}"
                    if holdem_brake_outs is not None
                    else ""
                )
            )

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
            f"{margin:.2f}{reference_note}{position_note}{holdem_brake_note}.]"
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

    # Con apuesta enfrente. El freno, si forzó fold, manda sobre
    # las puertas; si topó la subida (CAP), la rama de raise se
    # salta y la decisión cae a la igualada de las puertas (que
    # el propio freno ya juzgó pagable: proyecto real y precio
    # barato con la equity recalculada cubriendo el precio).
    if holdem_brake_verdict == "FOLD":
        return finish(
            Action.FOLD,
            0.0,
            f"Fold por el FRENO de Hold'em ante resubida: la "
            f"acción le volvió resubida y no trae la mejor mano "
            f"posible del board (grado "
            f"{holdem_brake_grade.grade if holdem_brake_grade else '?'}); sin "
            f"lo mejor no se resube y solo se paga con proyecto "
            f"real a precio barato — este spot no lo cumple "
            f"(equity {equity:.3f} contra precio {pot_odds:.3f}).",
        )
    if equity < continue_threshold:
        return finish(
            Action.FOLD,
            0.0,
            f"Fold: equity {equity:.3f} < pot odds {pot_odds:.3f} "
            f"+ margen {margin:.2f} (umbral {continue_threshold:.3f}).",
        )

    if equity >= raise_threshold and limits.can_raise and holdem_brake_verdict is None:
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
