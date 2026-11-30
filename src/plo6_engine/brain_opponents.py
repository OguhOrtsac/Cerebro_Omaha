"""Cerebro v3: decisiones sensibles al rival y al tamaño enfrentado.

Envuelve a ``brain.decide()`` SIN tocarlo: la regresión está protegida
por construcción — sin rival (``opponent=None``) ``decide_vs`` devuelve
exactamente la decisión de ``decide()``, y todo ajuste se aplica como
delta declarado sobre los umbrales que la propia explicación de
``decide()`` reporta. Módulo local de estudio: no se conecta a ninguna
sala, no lee pantallas y no ejecuta clics.

Qué agrega (pedido explícito del usuario, 2026-11-03):

1. La respuesta a una apuesta depende de QUIÉN apuesta y de CUÁNTO
   apuesta, con la penalización por rango MEDIDA en el estudio de
   respuestas ante apuestas (``docs/respuestas_apuestas.md``, datos en
   ``benchmarks/bet_response_study.json``): la equity del cerebro es
   contra una mano aleatoria, pero quien apuesta no trae una mano
   aleatoria — trae la fracción ``w`` más fuerte de sus manos (``w`` =
   su VPIP). La mediana medida de lo que esa selección cuesta en
   equity es +0.08 contra la ROCA (``vpip <= 0.30``, juega 30 de 100),
   +0.07 contra el ancho medio (``w ≈ 0.55``) y +0.03 contra el
   MUY_SUELTO (``vpip ≈ 0.80``, juega 80 de 100). TODAS las clases
   penalizan positivo contra la base sin información: al suelto se le
   paga más *que a la roca* (~0.05 menos de penalización), no más que
   a un desconocido. La penalización se suma al margen de
   continuación, con dos matices medidos por la clase de mano del
   héroe: monstruo (equity ajustada >= 0.75) casi no se castiga
   (x0.25), y mano hecha media contra la ROCA se castiga 0.15 (el
   piso del rango medido +0.13…+0.30, donde viven los dos pares y
   pares que el rango de la roca tiene muertos). La apuesta
   enfrentada se clasifica por su tamaño relativo al bote previo
   (TERCIO / MEDIO / BOTE / OVERBET) y queda escrita en la
   explicación, junto con la penalización aplicada y su origen.
2. El bluff solo se anota contra quien foldea: ``bluff_candidate`` es
   una ANOTACIÓN auditable en la explicación (no convierte un fold en
   raise), exige ``fold_to_bet >= 0.55`` y una equity baja pero con
   proyecto (0.15–0.40). Contra un PAGADOR (``fold_to_bet <= 0.35``)
   jamás se marca: ese rival no foldea, farolearle es quemar fichas.
3. Asesor de tamaño por valor (``recommend_value_plan``): con mano
   hecha fuerte clasifica la textura del board (seco/húmedo, pareado)
   y recomienda cuánto apostar para que paguen — grande contra
   pagadores y sueltos en board seco, chico contra la ROCA en board
   seco (que le duela menos pagar), CHECK-trampa si la ROCA además es
   agresiva (que apueste él), y apuesta de protección en board húmedo.

Contrato del rival (lo produce la base de rivales, ``opponents.py``):
un dict con claves ``name``, ``vpip``, ``pfr``, ``aggression_factor``,
``fold_to_bet``, ``bluff_rate``, ``three_bet_pct``,
``fold_to_three_bet_pct``, ``hands_seen``, ``sample_confidence``
("baja"|"media"|"alta") y ``type``. Las tasas (vpip, pfr,
fold_to_bet, bluff_rate) se esperan como fracciones 0..1; si llegan
como porcentaje (1 < v <= 100) se dividen entre 100. El ajuste total
se pondera por la confianza de la muestra: baja x0.5, media x0.75,
alta x1.0; sin confianza declarada se estima por ``hands_seen``
(>= 200 alta, >= 50 media, >= 1 baja) y si tampoco hay muestra, x0.5.
Sin rival o sin datos utilizables: ajuste 0, comportamiento de hoy.

Estadísticas de 3-bet (2026-11-05, auditoría de faltantes pieza 5):
el HUD de la sala muestra 3-Bet y Retiro al 3-Bet, y el registro de
rivales ya las deriva (``opponents.py``). Aquí se leen SOLO para
declararlas en la explicación cuando existen — ``opponent_stats``
las trae y la razón las cita como dato declarado del HUD — SIN
ajuste numérico nuevo: ajustar por ellas exige datos reales y
medición, y llega con ellos.
"""

from __future__ import annotations

from itertools import combinations
from typing import Sequence

from .brain import (
    DEFAULT_PROFILE,
    PROFILES,
    Action,
    Decision,
    DecisionState,
    Policy,
    ProfileName,
    _normalize_boards,
    _normalize_hand,
    _sizing_fraction,
    adjust_double_board,
    decide,
    get_profile,
    pot_limit_limits,
)
from .cards import ensure_no_duplicates
from .evaluator import _EVALUATOR, evaluate_five
from .simulator import simulate_equity

# ------------------------------------------------------------- constantes

#: Peso del ajuste según la confianza de la muestra del rival.
CONFIDENCE_FACTORS: dict[str, float] = {"baja": 0.5, "media": 0.75, "alta": 1.0}

#: Etiquetas de confianza que significan «sin datos»: ajuste cero.
NO_DATA_LABELS = {"SIN_DATOS", "SIN DATOS", "NONE", ""}

#: Fronteras de clase por VPIP (fracción de manos que juega el rival).
VPIP_ROCK_MAX = 0.30       # juega <= 30 de 100: se respeta
VPIP_LOOSE_MIN = 0.56      # juega >= 56 de 100: rango ancho
VPIP_MANIAC_MIN = 0.70     # juega >= 70 de 100: MUY_SUELTO

#: Penalizaciones por rango MEDIDAS (estudio de respuestas ante
#: apuestas, benchmarks/bet_response_study.json): mediana de
#: equity(aleatoria) - equity(rango w) sobre 15 celdas PLO6, con
#: w = fracción más fuerte de las manos del apostador (proxy VPIP).
#: TODAS son positivas: cualquier rango de apuesta es mejor que una
#: mano al azar; lo que cambia entre clases es cuánto penaliza.
RANGE_WIDTH_ROCK = 0.30    # w del estudio para la ROCA
RANGE_WIDTH_MID = 0.55     # w del estudio para el ancho medio
RANGE_WIDTH_LOOSE = 0.80   # w del estudio para el MUY_SUELTO
RANGE_PENALTY_ROCK = 0.08    # mediana medida 0.0798 (máx. de celda +0.30)
RANGE_PENALTY_MID = 0.07     # mediana medida 0.0660 (máx. de celda +0.17)
RANGE_PENALTY_LOOSE = 0.03   # mediana medida 0.0259 (máx. de celda +0.07)

#: Matices medidos por clase de mano del héroe (mismo estudio).
MONSTER_EQUITY_MIN = 0.75        # equity ajustada de «monstruo»
MONSTER_PENALTY_FACTOR = 0.25    # su castigo medido es ≈ 0; se aplica x0.25
MADE_MEDIUM_ROCK_PENALTY = 0.15  # hecha media vs ROCA: piso del +0.13…+0.30
DRAW_ROCK_PENALTY = 0.05         # proyecto puro vs ROCA: medido +0.04…+0.08

#: Ajustes al umbral de raise / apuesta por valor.
VALUE_RAISE_ADJ_CALLER = -0.05   # contra pagadores el umbral BAJA (pagan)
VALUE_RAISE_ADJ_ROCK = 0.05      # contra ROCA el umbral SUBE
CALLER_FOLD_TO_BET_MAX = 0.35    # fold_to_bet <= esto = PAGADOR

#: Regla del bluff anotado (solo contra quien sí foldea, con proyecto).
BLUFF_MIN_FOLD_TO_BET = 0.55
BLUFF_EQUITY_MIN = 0.15
BLUFF_EQUITY_MAX = 0.40

#: Bandas del tamaño de apuesta enfrentada (fracción del bote previo).
BET_SIZE_THIRD_MAX = 0.40    # <= 0.40 del bote previo: TERCIO
BET_SIZE_HALF_MAX = 0.70     # 0.41–0.70: MEDIO
BET_SIZE_POT_MAX = 1.15      # 0.71–1.15: BOTE; por encima: OVERBET

#: Asesor de tamaño por valor.
VALUE_PLAN_STRONG_EQUITY = 0.65   # equity ajustada mínima de «mano fuerte»
VALUE_DRY_BIG_BAND = (0.66, 1.00)       # seco vs pagador/suelto: pagan
VALUE_DRY_BIG_FRACTION = 0.75
VALUE_DRY_DEFAULT_FRACTION = 0.75       # seco sin lectura de rival
VALUE_DRY_ROCK_BAND = (0.25, 0.40)      # seco vs ROCA: que le duela menos
VALUE_DRY_ROCK_FRACTION = 0.33
VALUE_WET_BAND = (0.66, 0.75)           # húmedo: proteger, sin pasar
VALUE_WET_FRACTION = 0.75
TRAP_AGGRESSION_FACTOR_MIN = 3.0        # ROCA con AF >= esto: CHECK-trampa


# ------------------------------------------------------- lectura del rival


def _rate(opponent: dict, key: str) -> float | None:
    """Tasa 0..1 del rival; acepta porcentaje (1 < v <= 100) → /100."""
    value = opponent.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if 1.0 < value <= 100.0:
        value /= 100.0
    if value < 0.0 or value > 1.0:
        return None
    return value


def _aggression_factor(opponent: dict) -> float | None:
    """Factor de agresión: razón (puede pasar de 1); solo >= 0 vale."""
    value = opponent.get("aggression_factor")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if value >= 0.0 else None


def confidence_factor(opponent: dict | None) -> float:
    """Peso (0..1) con que la muestra del rival respalda los ajustes."""
    if not opponent:
        return 0.0
    label = opponent.get("sample_confidence")
    if isinstance(label, str):
        key = label.strip().lower()
        if key in CONFIDENCE_FACTORS:
            return CONFIDENCE_FACTORS[key]
        if label.strip().upper() in NO_DATA_LABELS:
            return 0.0
    hands = opponent.get("hands_seen")
    if isinstance(hands, (int, float)) and not isinstance(hands, bool):
        if hands >= 200:
            return 1.0
        if hands >= 50:
            return 0.75
        if hands >= 1:
            return 0.5
        return 0.0
    return 0.5  # hay ficha pero sin muestra declarada: prudencia


def classify_opponent(opponent: dict | None) -> str | None:
    """Clase del rival por su VPIP; si no hay VPIP, por su ``type``.

    Devuelve "ROCA" | "REGULAR" | "SUELTO" | "MUY_SUELTO" | None.
    """
    if not opponent:
        return None
    vpip = _rate(opponent, "vpip")
    if vpip is not None:
        if vpip <= VPIP_ROCK_MAX:
            return "ROCA"
        if vpip >= VPIP_MANIAC_MIN:
            return "MUY_SUELTO"
        if vpip >= VPIP_LOOSE_MIN:
            return "SUELTO"
        return "REGULAR"
    label = opponent.get("type")
    if isinstance(label, str):
        label = label.strip().upper()
        if label in ("ROCA", "SELECTIVO"):
            return "ROCA"
        if label in ("MUY_SUELTO", "MUY SUELTO"):
            return "MUY_SUELTO"
        if label == "SUELTO":
            return "SUELTO"
        if label == "REGULAR":
            return "REGULAR"
    return None


def hero_hand_class(state: DecisionState, adjusted_equity: float) -> str:
    """Clase de la mano del héroe para el matiz medido de la penalización.

    Devuelve "MONSTRUO" | "HECHA_MEDIA" | "PROYECTO" | "OTRA".
    Aproximación declarada (el estudio distingue las clases por la
    mano real; aquí se infieren del estado y de la equity):

    - Sin board de 3+ cartas (preflop): "OTRA" — el estudio midió
      calles con board; sin board no se aplica matiz.
    - "MONSTRUO": equity ajustada >= MONSTER_EQUITY_MIN (0.75), el
      umbral documentado del estudio (set de ases en flop seco,
      escalera con redibujo: dominan casi todo cualquier rango).
    - "HECHA_MEDIA": la mejor mano actual ya es un par o mejor
      (``rank_class`` <= 8 del evaluador, sobre el primer board) sin
      llegar a monstruo. Aquí viven los dos pares, el par con kicker
      y el set en board peligroso que el rango de la ROCA castiga.
    - "PROYECTO": en flop/turn la mejor mano actual es carta alta
      (``rank_class`` 9): la equity vive de proyectos. El aire queda
      agrupado en esta clase; el estudio nota que para el aire el
      valor exacto del ajuste casi no cambia decisiones.
    - En river, carta alta es aire puro: "OTRA".

    En doble board se clasifica sobre el primer board (la misma
    convención que ``board_texture``).
    """
    boards, _double = _normalize_boards(state.boards)
    board = boards[0]
    if len(board) < 3:
        return "OTRA"
    if adjusted_equity >= MONSTER_EQUITY_MIN:
        return "MONSTRUO"
    hand = _normalize_hand(state.hand)
    if _current_rank_class(hand, board) <= 8:
        return "HECHA_MEDIA"
    if len(board) >= 5:
        return "OTRA"  # river con carta alta: aire, sin proyecto vivo
    return "PROYECTO"


def _current_rank_class(hand, board) -> int:
    """Clase (1-9) de la mejor mano ACTUAL con las cartas que hay.

    ``evaluator.best_hand`` exige board de 5; aquí el board puede
    tener 3 o 4 (flop/turn), así que se evalúa la mejor combinación
    legal con lo disponible: exactamente 2 de mano + 3 del board
    actual (con board de 3, la tercia es el board entero). Mismo
    patrón que usa ``mataases.py`` con ``_EVALUATOR``.
    """
    best_score = None
    for hole_pair in combinations(hand, 2):
        for board_triple in combinations(board, 3):
            score = evaluate_five(list(hole_pair) + list(board_triple))
            if best_score is None or score < best_score:
                best_score = score
    assert best_score is not None  # board >= 3 garantizado por el llamador
    return _EVALUATOR.get_rank_class(best_score)


def _penalty_by_width(width: float) -> float:
    """Penalización base interpolada entre los tres anchos medidos.

    Anclas del estudio: w 0.30 → +0.08, w 0.55 → +0.07, w 0.80 →
    +0.03; fuera del rango medido se satura en el ancla más cercana.
    """
    if width <= RANGE_WIDTH_ROCK:
        return RANGE_PENALTY_ROCK
    if width <= RANGE_WIDTH_MID:
        t = (width - RANGE_WIDTH_ROCK) / (RANGE_WIDTH_MID - RANGE_WIDTH_ROCK)
        return RANGE_PENALTY_ROCK + (RANGE_PENALTY_MID - RANGE_PENALTY_ROCK) * t
    if width <= RANGE_WIDTH_LOOSE:
        t = (width - RANGE_WIDTH_MID) / (RANGE_WIDTH_LOOSE - RANGE_WIDTH_MID)
        return RANGE_PENALTY_MID + (RANGE_PENALTY_LOOSE - RANGE_PENALTY_MID) * t
    return RANGE_PENALTY_LOOSE


def range_penalty(
    opponent: dict, opponent_class: str | None, hero_class: str
) -> tuple[float, str]:
    """Penalización por rango cruda (antes de ponderar por confianza).

    Devuelve (penalización, origen): el origen cita la medición del
    estudio de la que sale el número, para que la explicación sea
    auditable. Esquema MEDIDO (sustituye a los deltas a juicio):

    - Base por ancho del apostador (interpolada sobre su VPIP, o el
      escalón de su clase si solo hay etiqueta): ROCA +0.08, ancho
      medio +0.07, SUELTO/MUY_SUELTO +0.03. Todas positivas contra
      la base sin información.
    - Héroe MONSTRUO: la base x0.25 (castigo medido ≈ 0).
    - Héroe con mano HECHA_MEDIA contra ROCA: 0.15 (piso prudente
      del rango medido +0.13…+0.30).
    - Héroe con PROYECTO contra ROCA: 0.05 (medido +0.04…+0.08).
    """
    vpip = _rate(opponent, "vpip")
    if vpip is not None:
        base = _penalty_by_width(vpip)
        base_origin = (
            f"rango {vpip:.2f}: interpolación de las medianas medidas del "
            f"estudio (w 0.30 → +0.08 [mediana 0.0798], w 0.55 → +0.07 "
            f"[0.066], w 0.80 → +0.03 [0.026])"
        )
    elif opponent_class == "ROCA":
        base = RANGE_PENALTY_ROCK
        base_origin = "medida: rango 0.30, mediana del estudio +0.080"
    elif opponent_class == "REGULAR":
        base = RANGE_PENALTY_MID
        base_origin = "medida: rango 0.55, mediana del estudio +0.066"
    elif opponent_class in ("SUELTO", "MUY_SUELTO"):
        base = RANGE_PENALTY_LOOSE
        base_origin = "medida: rango 0.80, mediana del estudio +0.026"
    else:
        return 0.0, "sin clase de rival utilizable: sin penalización por rango"

    if hero_class == "MONSTRUO":
        return base * MONSTER_PENALTY_FACTOR, (
            f"medida en el estudio: héroe MONSTRUO (equity ajustada "
            f">= {MONSTER_EQUITY_MIN}) — el castigo contra cualquier "
            f"rango es ≈ 0 en las celdas medidas; se aplica "
            f"x{MONSTER_PENALTY_FACTOR} de la base ({base_origin})"
        )
    if opponent_class == "ROCA" and hero_class == "HECHA_MEDIA":
        return MADE_MEDIUM_ROCK_PENALTY, (
            "medida en el estudio: mano hecha media contra la ROCA — "
            "el castigo es +0.13…+0.30 (dos pares y pares que su "
            "rango tiene muertos); se aplica el piso prudente +0.15"
        )
    if opponent_class == "ROCA" and hero_class == "PROYECTO":
        return DRAW_ROCK_PENALTY, (
            "medida en el estudio: proyecto puro contra la ROCA — "
            "castigo +0.04…+0.08; se aplica +0.05"
        )
    return base, f"medida: {base_origin}"


def _value_raise_adjustment_raw(
    opponent: dict, opponent_class: str | None
) -> float:
    """Ajuste crudo al umbral de raise/apuesta por valor.

    Contra PAGADOR (fold_to_bet <= 0.35) el umbral baja: ese rival
    paga el valor, hay que cobrárselo antes. Contra ROCA sube: su
    rango de igualada es fuerte, subirle exige más mano.
    """
    adjustment = 0.0
    fold_to_bet = _rate(opponent, "fold_to_bet")
    if fold_to_bet is not None and fold_to_bet <= CALLER_FOLD_TO_BET_MAX:
        adjustment += VALUE_RAISE_ADJ_CALLER
    if opponent_class == "ROCA":
        adjustment += VALUE_RAISE_ADJ_ROCK
    return adjustment


# -------------------------------------------------- tamaño de la apuesta


def bet_size_category(to_call: float, pot: float) -> tuple[str | None, float | None]:
    """Clasifica la apuesta enfrentada por su tamaño relativo.

    La fracción es ``to_call / (pot - to_call)``: cuánto apostó el
    rival contra el bote que había ANTES de su apuesta (``pot`` del
    estado ya incluye la apuesta enfrentada). Devuelve
    (categoría, fracción); sin apuesta enfrente, (None, None). Si la
    apuesta es mayor que todo el bote previo (pot - to_call <= 0), es
    OVERBET con fracción None (no representable).
    """
    if to_call <= 0:
        return None, None
    previous_pot = pot - to_call
    if previous_pot <= 0:
        return "OVERBET", None
    fraction = to_call / previous_pot
    if fraction <= BET_SIZE_THIRD_MAX:
        return "TERCIO", fraction
    if fraction <= BET_SIZE_HALF_MAX:
        return "MEDIO", fraction
    if fraction <= BET_SIZE_POT_MAX:
        return "BOTE", fraction
    return "OVERBET", fraction


# ------------------------------------------------------------- el bluff


def _bluff_annotation(
    opponent: dict,
    *,
    adjusted_equity: float,
    street: str,
    final_action: Action,
) -> tuple[bool, str | None]:
    """¿La decisión (un fold) merece anotarse como candidato a bluff?

    Solo se anota, nunca se ejecuta: convertir la mano en raise es una
    decisión que queda fuera de la v1 auditable. Condiciones, todas:
    la acción final es FOLD, no es preflop, el rival SÍ foldea ante
    apuestas (fold_to_bet >= 0.55) y la equity ajustada es baja pero
    con proyecto (0.15–0.40: hay con qué representar y con qué ligar).
    Contra PAGADOR (fold_to_bet <= 0.35) es imposible por construcción.
    """
    if final_action is not Action.FOLD:
        return False, None
    if street == "preflop":
        return False, None
    fold_to_bet = _rate(opponent, "fold_to_bet")
    if fold_to_bet is None:
        return False, None
    if fold_to_bet <= CALLER_FOLD_TO_BET_MAX:
        return False, (
            f"No bluff: el rival es PAGADOR (fold_to_bet {fold_to_bet:.2f} "
            f"<= {CALLER_FOLD_TO_BET_MAX}); no foldea, farolearle quema fichas."
        )
    if fold_to_bet < BLUFF_MIN_FOLD_TO_BET:
        return False, None
    if not (BLUFF_EQUITY_MIN <= adjusted_equity <= BLUFF_EQUITY_MAX):
        return False, None
    return True, (
        f"Candidato a bluff (anotado, no ejecutado): el rival foldea "
        f"ante apuestas (fold_to_bet {fold_to_bet:.2f} >= "
        f"{BLUFF_MIN_FOLD_TO_BET}) y la equity ajustada "
        f"{adjusted_equity:.3f} está en la ventana de proyecto "
        f"[{BLUFF_EQUITY_MIN}, {BLUFF_EQUITY_MAX}]."
    )


# ------------------------------------------------------- decisión v3


def decide_vs(
    state: DecisionState,
    opponent: dict | None = None,
    *,
    num_simulations: int = 1000,
    seed: int | None = 0,
    policy: Policy | None = None,
    profile: str | ProfileName | None = None,
) -> Decision:
    """Decisión del cerebro v3: ``decide()`` + respuesta al rival.

    Con ``opponent=None`` devuelve la decisión de ``decide()`` tal
    cual (regresión protegida por construcción). Con rival, aplica
    sobre los umbrales de la explicación base dos deltas ponderados
    por la confianza de la muestra: la penalización por rango MEDIDA
    (``range_penalty``: según el ancho del apostador y la clase de
    mano del héroe) mueve la puerta de continuación, y el ajuste de
    valor (pagador/ROCA) mueve la puerta de raise y la de apuesta
    por valor. La explicación declara categoría de la apuesta
    enfrentada, clase del rival, penalización aplicada con su origen
    medido, clase de mano del héroe y factor de confianza, y anota
    el candidato a bluff cuando aplica.
    """
    base = decide(
        state,
        num_simulations=num_simulations,
        seed=seed,
        policy=policy,
        profile=profile,
    )
    if opponent is None:
        return base

    if policy is not None:
        effective_policy = policy
    elif profile is not None:
        effective_policy = get_profile(profile)
    else:
        effective_policy = PROFILES[DEFAULT_PROFILE]

    explanation = dict(base.explanation)
    street = explanation["street"]
    adjusted_equity = explanation["adjusted_equity"]
    pot_odds = explanation["pot_odds"]

    factor = confidence_factor(opponent)
    opponent_class = classify_opponent(opponent)
    hero_class = hero_hand_class(state, adjusted_equity)
    penalty_raw, penalty_origin = range_penalty(
        opponent, opponent_class, hero_class
    )
    margin_adj = penalty_raw * factor
    value_adj = _value_raise_adjustment_raw(opponent, opponent_class) * factor

    category, faced_fraction = (
        bet_size_category(state.to_call, state.pot)
        if state.to_call > 0
        else (None, None)
    )

    explanation.update(
        {
            "opponent_name": opponent.get("name"),
            "opponent_type": opponent.get("type"),
            "opponent_class": opponent_class,
            "opponent_stats": {
                "vpip": _rate(opponent, "vpip"),
                "pfr": _rate(opponent, "pfr"),
                "aggression_factor": _aggression_factor(opponent),
                "fold_to_bet": _rate(opponent, "fold_to_bet"),
                "bluff_rate": _rate(opponent, "bluff_rate"),
                # 3-bet del HUD: se declaran, sin ajuste numérico.
                "three_bet_pct": _rate(opponent, "three_bet_pct"),
                "fold_to_three_bet_pct": _rate(opponent, "fold_to_three_bet_pct"),
                "hands_seen": opponent.get("hands_seen"),
            },
            "sample_confidence": opponent.get("sample_confidence"),
            "confidence_factor": factor,
            "opponent_margin_adjustment": margin_adj,
            "range_penalty": penalty_raw,
            "range_penalty_applied": margin_adj,
            "range_penalty_origin": penalty_origin,
            "hero_hand_class": hero_class,
            "opponent_value_adjustment": value_adj,
            "faced_bet_category": category,
            "faced_bet_fraction": faced_fraction,
            "continue_threshold_vs_opponent": None,
            "raise_threshold_vs_opponent": None,
            "bet_threshold_vs_opponent": None,
            "adjustment_note": None,
            "bluff_candidate": False,
            "bluff_reason": None,
        }
    )

    action = base.action
    amount = base.amount
    note: str | None = None
    limits = pot_limit_limits(state)

    def raise_amount() -> tuple[float, float]:
        fraction = _sizing_fraction(adjusted_equity, effective_policy)
        increment = fraction * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        increment = min(increment, limits.max_raise_increment or increment)
        explanation["sizing_fraction"] = fraction
        return limits.call_amount + increment, fraction

    if state.to_call > 0:
        new_continue = explanation["continue_threshold"] + margin_adj
        new_raise = (
            explanation["raise_threshold"] + value_adj
            if explanation["raise_threshold"] is not None
            else None
        )
        explanation["continue_threshold_vs_opponent"] = new_continue
        explanation["raise_threshold_vs_opponent"] = new_raise

        if adjusted_equity < new_continue:
            if action is not Action.FOLD:
                action, amount = Action.FOLD, 0.0
                note = (
                    f"El ajuste por rival convierte la decisión en FOLD: "
                    f"equity ajustada {adjusted_equity:.3f} < umbral contra "
                    f"este rival {new_continue:.3f}."
                )
        elif action is Action.FOLD:
            if (
                new_raise is not None
                and adjusted_equity >= new_raise
                and limits.can_raise
            ):
                amount, _ = raise_amount()
                action = Action.RAISE
                note = (
                    f"El ajuste por rival convierte el FOLD en RAISE por "
                    f"valor: equity ajustada {adjusted_equity:.3f} >= "
                    f"umbral de raise contra este rival {new_raise:.3f}."
                )
            else:
                action, amount = Action.CALL, limits.call_amount
                note = (
                    f"El ajuste por rival convierte el FOLD en CALL: "
                    f"equity ajustada {adjusted_equity:.3f} >= umbral "
                    f"contra este rival {new_continue:.3f}."
                )
        elif action is Action.CALL:
            if (
                new_raise is not None
                and adjusted_equity >= new_raise
                and limits.can_raise
            ):
                amount, _ = raise_amount()
                action = Action.RAISE
                note = (
                    f"El ajuste por rival convierte el CALL en RAISE por "
                    f"valor contra este rival (umbral {new_raise:.3f})."
                )
        elif action is Action.RAISE:
            if new_raise is not None and adjusted_equity < new_raise:
                action, amount = Action.CALL, limits.call_amount
                note = (
                    f"El ajuste por rival baja el RAISE a CALL: la equity "
                    f"ajustada {adjusted_equity:.3f} no alcanza el umbral "
                    f"de valor contra este rival {new_raise:.3f}."
                )
    else:
        # Sin apuesta enfrente: el ajuste de valor mueve la puerta de
        # apuesta por valor (contra pagadores se abre antes a cobrar).
        bet_threshold = explanation["bet_threshold"]
        if bet_threshold is not None:
            new_bet = bet_threshold + value_adj
            explanation["bet_threshold_vs_opponent"] = new_bet
            if action is Action.CHECK and adjusted_equity >= new_bet and limits.can_raise:
                fraction = _sizing_fraction(adjusted_equity, effective_policy)
                bet_amount = max(
                    float(state.big_blind), fraction * float(state.pot)
                )
                bet_amount = min(bet_amount, limits.max_additional)
                explanation["sizing_fraction"] = fraction
                action, amount = Action.RAISE, bet_amount
                note = (
                    f"El ajuste por rival convierte el CHECK en apuesta "
                    f"por valor: equity ajustada {adjusted_equity:.3f} >= "
                    f"umbral contra este rival {new_bet:.3f}."
                )
            elif action is Action.RAISE and adjusted_equity < new_bet:
                action, amount = Action.CHECK, 0.0
                note = (
                    f"El ajuste por rival convierte la apuesta por valor "
                    f"en CHECK: la equity ajustada {adjusted_equity:.3f} "
                    f"no alcanza el umbral contra este rival {new_bet:.3f}."
                )

    bluff, bluff_reason = _bluff_annotation(
        opponent,
        adjusted_equity=adjusted_equity,
        street=street,
        final_action=action,
    )
    explanation["bluff_candidate"] = bluff
    explanation["bluff_reason"] = bluff_reason
    explanation["adjustment_note"] = note

    faced_txt = (
        f"{category} ({faced_fraction:.2f} del bote previo)"
        if category is not None and faced_fraction is not None
        else (category or "sin apuesta enfrente")
    )
    new_continue = explanation["continue_threshold_vs_opponent"]
    new_continue_txt = (
        f"{new_continue:.3f}"
        if new_continue is not None
        else f"{explanation['continue_threshold']:.3f}"
    )
    reason = explanation["reason"]
    reason += (
        f" [v3 rival: clase {opponent_class or 'sin clase'}"
        f"{' (' + str(opponent.get('type')) + ')' if opponent.get('type') else ''}, "
        f"confianza x{factor:.2f}; apuesta enfrentada: {faced_txt}; "
        f"penalización por rango {margin_adj:+.3f} (cruda "
        f"{penalty_raw:+.3f} x confianza; origen: {penalty_origin}; "
        f"mano del héroe: {hero_class}; umbral de continuación "
        f"{explanation['continue_threshold']:.3f} -> {new_continue_txt}); "
        f"ajuste de valor {value_adj:+.3f}.]"
    )
    if note:
        reason += f" [{note}]"
    if bluff_reason:
        reason += f" [{bluff_reason}]"
    three_bet = _rate(opponent, "three_bet_pct")
    fold_to_three_bet = _rate(opponent, "fold_to_three_bet_pct")
    if three_bet is not None or fold_to_three_bet is not None:
        parts = []
        if three_bet is not None:
            parts.append(f"3-bet {three_bet:.1%}")
        if fold_to_three_bet is not None:
            parts.append(f"retiro al 3-bet {fold_to_three_bet:.1%}")
        reason += (
            f" [HUD del rival: {' · '.join(parts)} — dato declarado "
            f"del HUD; sin ajuste numérico (falta medición).]"
        )
    explanation["reason"] = reason

    return Decision(action=action, amount=float(amount), explanation=explanation)


# ------------------------------------------------- textura del board


def _straight_draw_possible(ranks: Sequence[int]) -> bool:
    """¿Hay proyecto de escalera? >= 3 rangos del board caen en alguna
    ventana de 4 (p. ej. 8-9-T, 9-T-J-Q), contando el as como bajo."""
    distinct = set(ranks)
    with_ace_low = distinct | {1} if 14 in distinct else distinct
    for window_low in range(1, 12):  # ventanas [1..4] .. [11..14]
        window = set(range(window_low, window_low + 4))
        if len(with_ace_low & window) >= 3:
            return True
    return False


def board_texture(state: DecisionState) -> dict:
    """Clasifica la textura del PRIMER board del estado.

    - Proyecto de color: en board de 3-4 cartas, 2+ del mismo palo.
    - Proyecto de escalera: 3+ rangos del board dentro de una ventana
      de 4 consecutivos.
    - Pareado: algún rango repetido (peligro de full; se declara pero
      no cambia seco/húmedo por sí solo).
    Textura: "HUMEDO" si hay algún proyecto, "SECO" si no.
    """
    boards, _double = _normalize_boards(state.boards)
    board = boards[0]
    suits: dict[str, int] = {}
    ranks: dict[int, int] = {}
    for card in board:
        suits[card.suit] = suits.get(card.suit, 0) + 1
        ranks[card.rank] = ranks.get(card.rank, 0) + 1
    flush_draw = 3 <= len(board) <= 4 and any(n >= 2 for n in suits.values())
    straight_draw = len(board) >= 3 and _straight_draw_possible(list(ranks))
    paired = any(n >= 2 for n in ranks.values())
    wet = flush_draw or straight_draw
    return {
        "texture": "HUMEDO" if wet else "SECO",
        "flush_draw": flush_draw,
        "straight_draw": straight_draw,
        "paired": paired,
        "board_cards": len(board),
    }


# ------------------------------------------- asesor de tamaño por valor


def recommend_value_plan(
    state: DecisionState,
    opponent: dict | None = None,
    *,
    num_simulations: int = 1000,
    seed: int | None = 0,
) -> dict:
    """Plan de cobro con mano hecha fuerte: cuánto apostar o si pasar.

    Usa la misma equity del simulador que ``decide()`` (con el ajuste
    de doble board si aplica). Si la equity ajustada no llega a
    ``VALUE_PLAN_STRONG_EQUITY`` no hay plan de valor: CHECK.

    Con mano fuerte, en orden de reglas:
    1. Board HÚMEDO → apostar 0.75 del bote (banda 0.66–0.75): hay
       proyectos que deben pagar caro; pasar regala la carta.
    2. Board SECO + ROCA agresiva (AF >= 3.0) → CHECK-trampa: pasar
       para que apueste él; su rango de igualada es el problema.
    3. Board SECO + ROCA → apostar chico, 0.33 (banda 0.25–0.40):
       a la ROCA una apuesta grande solo la paga con manos que nos
       ganan; una chica le duele menos pagar con peor mano.
    4. Board SECO + PAGADOR o SUELTO/MUY_SUELTO → apostar grande,
       0.75 (banda 0.66–1.00): a ese rival se le cobra el máximo
       que paga, que es mucho.
    5. Board SECO sin lectura → apostar 0.75 (banda 0.66–1.00).
    """
    hand = _normalize_hand(state.hand)
    boards, double_board = _normalize_boards(state.boards)
    all_known = list(hand) + [c for b in boards for c in b]
    ensure_no_duplicates(all_known, "mano + boards del estado de decisión")

    if double_board:
        result = simulate_equity(
            [hand],
            boards=(boards[0], boards[1]),
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
        )
    else:
        result = simulate_equity(
            [hand],
            board=boards[0],
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
        )
    hero = result.players[0]
    if double_board:
        adjusted, _penalty, _bonus = adjust_double_board(
            hero.equity_board1, hero.equity_board2, hero.scoop_rate, Policy()
        )
    else:
        adjusted = hero.equity

    texture = board_texture(state)
    opponent_class = classify_opponent(opponent)
    fold_to_bet = _rate(opponent, "fold_to_bet") if opponent else None
    aggression = _aggression_factor(opponent) if opponent else None
    is_caller = fold_to_bet is not None and fold_to_bet <= CALLER_FOLD_TO_BET_MAX
    is_loose = opponent_class in ("SUELTO", "MUY_SUELTO")
    is_rock = opponent_class == "ROCA"

    plan: dict = {
        "action": "CHECK",
        "fraction_of_pot": None,
        "fraction_band": None,
        "reason": "",
        "board_texture": texture,
        "equity": hero.equity,
        "adjusted_equity": adjusted,
        "opponent_class": opponent_class,
        "strong_hand": adjusted >= VALUE_PLAN_STRONG_EQUITY,
        "num_simulations": num_simulations,
        "seed": seed,
    }

    if adjusted < VALUE_PLAN_STRONG_EQUITY:
        plan["reason"] = (
            f"Sin plan de valor: equity ajustada {adjusted:.3f} < "
            f"{VALUE_PLAN_STRONG_EQUITY} (mano no suficientemente fuerte "
            f"contra {state.num_opponents} rival(es)); pasar y reevaluar."
        )
        return plan

    if texture["texture"] == "HUMEDO":
        plan.update(
            action="BET",
            fraction_of_pot=VALUE_WET_FRACTION,
            fraction_band=list(VALUE_WET_BAND),
            reason=(
                f"Proteger en board húmedo "
                f"({'color' if texture['flush_draw'] else ''}"
                f"{'+' if texture['flush_draw'] and texture['straight_draw'] else ''}"
                f"{'escalera' if texture['straight_draw'] else ''} en proyecto): "
                f"apostar {VALUE_WET_FRACTION:.2f} del bote para que los "
                f"proyectos paguen caro; pasar regala la carta que nos gana."
            ),
        )
        return plan

    if is_rock and aggression is not None and aggression >= TRAP_AGGRESSION_FACTOR_MIN:
        plan.update(
            action="CHECK",
            reason=(
                f"Trampa en board seco: el rival es ROCA y agresivo "
                f"(factor de agresión {aggression:.1f} >= "
                f"{TRAP_AGGRESSION_FACTOR_MIN}); apostar solo lo paga con "
                f"manos que nos ganan, así que se pasa para que apueste él."
            ),
        )
        return plan

    if is_rock:
        plan.update(
            action="BET",
            fraction_of_pot=VALUE_DRY_ROCK_FRACTION,
            fraction_band=list(VALUE_DRY_ROCK_BAND),
            reason=(
                f"Cobro chico en board seco contra ROCA: apostar "
                f"{VALUE_DRY_ROCK_FRACTION:.2f} del bote (banda "
                f"{VALUE_DRY_ROCK_BAND[0]}–{VALUE_DRY_ROCK_BAND[1]}); una "
                f"apuesta grande solo la paga con manos que nos ganan."
            ),
        )
        return plan

    if is_caller or is_loose:
        who = (
            f"PAGADOR (fold_to_bet {fold_to_bet:.2f})"
            if is_caller
            else f"{opponent_class} (rango ancho)"
        )
        plan.update(
            action="BET",
            fraction_of_pot=VALUE_DRY_BIG_FRACTION,
            fraction_band=list(VALUE_DRY_BIG_BAND),
            reason=(
                f"Cobro grande en board seco contra {who}: apostar "
                f"{VALUE_DRY_BIG_FRACTION:.2f} del bote (banda "
                f"{VALUE_DRY_BIG_BAND[0]}–{VALUE_DRY_BIG_BAND[1]}); a este "
                f"rival se le cobra el máximo que paga."
            ),
        )
        return plan

    plan.update(
        action="BET",
        fraction_of_pot=VALUE_DRY_DEFAULT_FRACTION,
        fraction_band=list(VALUE_DRY_BIG_BAND),
        reason=(
            f"Cobro estándar en board seco sin lectura especial del "
            f"rival: apostar {VALUE_DRY_DEFAULT_FRACTION:.2f} del bote "
            f"(banda {VALUE_DRY_BIG_BAND[0]}–{VALUE_DRY_BIG_BAND[1]})."
        ),
    )
    return plan
