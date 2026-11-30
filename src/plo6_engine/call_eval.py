"""Evaluador de igualar: ¿conviene pagar la apuesta enfrentada?

Combina la equity real del simulador con la aritmética de pot odds y la
REGLA DE PRECIO BARATO medida en el estudio `benchmarks/call_study.py`
(guía: `docs/guia_igualar.md`, datos: `benchmarks/cuando_igualar.json`):

- Precio barato: required_equity = to_call/(pot+to_call) ≤ 0.12 (el caso
  del Ingeniero: 2 BB sobre un bote grande dan 0.08–0.12).
- Piso de mano: par o mejor, o proyecto de 8+ outs (flop/turn). Medido:
  todo par supera el precio barato en flop y turn incluso contra 3
  rivales (par débil: 0.153 flop / 0.145 turn); los proyectos de 8+ outs
  también (0.212–0.570). El gutshot de 4 outs solo lo supera en flop.
- Bajo el piso (aire: sin par y sin proyecto de 8+ outs) el veredicto es
  NO PAGAR aunque sea barato. Medido: el aire sin nada vale 0.003–0.044
  en turn y ~0.000 en river contra 1–3 rivales; en flop contra 3 vale
  0.068. (Su equity de flop contra 1–2 manos ALEATORIAS llega a
  0.116–0.242, pero eso es contra manos aleatorias, no contra el rango
  de quien apuesta; por eso el piso es una regla dura y no un promedio.)

Sobre el piso manda la aritmética: equity medida contra required_equity,
con el intervalo de confianza como zona de borde. Si se pasa el stack,
se adjunta la decisión completa del cerebro (`brain.decide`, solo
lectura) junto a la aritmética — el evaluador no lo sustituye.

Grado de nuts e inversión (2026-11-05, auditoría de faltantes
`docs/faltantes_shanky.md` §3.2/§3.4): con board, la evaluación ANOTA
el grado de nuts de la mano hecha (`nuts.nut_grade`: las nuts /
segunda nuts / no-nuts del board, con la categoría de la mano y la
del techo del board). La anotación afina la LECTURA del veredicto —
con las nuts ninguna mano posible gana, solo hay empates; con un
color o una escalera que NO es las nuts, la probabilidad contra
manos ALEATORIAS sobreestima la situación contra los rangos que de
verdad apuestan y suben, porque esos rangos traen las nuts con mucha
más frecuencia que una mano al azar — pero NO cambia el veredicto
por sí sola: voltear el veredicto por grado exige medición (queda
declarado abierto). Si se declara `total_invested_pct` (fracción del
stack inicial ya dentro en esta mano), se expone como dato de
compromiso en la explicación, también sin regla nueva: manda el
precio.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .cards import CardError, as_cards, ensure_no_duplicates, validate_board, validate_hole
from .nuts import nut_grade as _nut_grade
from .simulator import simulate_equity
from .team_policy import classify_hand

#: Precio (required equity) a partir del cual igualar es "barato":
#: 2 BB sobre botes de ~15–23 BB dan 0.08–0.12 (estudio, guía de igualar).
CHEAP_PRICE_MAX = 0.12

#: Outs mínimos para que un proyecto cuente como «proyecto real» del piso.
MIN_DRAW_OUTS = 8

#: Categoría treys de par (las menores o iguales son par o mejor).
_PAIR_CLASS = 8


@dataclass(frozen=True)
class CallEvaluation:
    equity: float
    equity_ci95: float
    pot_odds: float  # to_call : (pot + to_call), como razón to_call/premio
    required_equity: float
    cheap_price: bool
    floor_ok: bool
    floor_detail: str
    verdict: str  # "pagar" | "no_pagar" | "borde"
    explanation: str
    brain_decision: dict | None = None
    # Grado de nuts de la mano hecha (con board): anotación de
    # lectura; NO cambia el veredicto (ver docstring del módulo).
    nut_grade: str | None = None
    nut_category: str | None = None
    nut_board_best_category: str | None = None
    nut_detail: str | None = None
    # Eje de inversión declarado por el llamante (dato, sin regla).
    total_invested_pct: float | None = None

    def to_dict(self) -> dict:
        return {
            "equity": round(self.equity, 4),
            "equity_ci95": round(self.equity_ci95, 4),
            "pot_odds": round(self.pot_odds, 4),
            "required_equity": round(self.required_equity, 4),
            "cheap_price": self.cheap_price,
            "floor_ok": self.floor_ok,
            "floor_detail": self.floor_detail,
            "verdict": self.verdict,
            "explanation": self.explanation,
            "brain_decision": self.brain_decision,
            "nut_grade": self.nut_grade,
            "nut_category": self.nut_category,
            "nut_board_best_category": self.nut_board_best_category,
            "nut_detail": self.nut_detail,
            "total_invested_pct": self.total_invested_pct,
        }


def evaluar_igualar(hand, board, pot, to_call, num_opponents, *,
                    seed: int | None = 0, sims: int = 2000,
                    hero_stack: float | None = None,
                    total_invested_pct: float | None = None) -> CallEvaluation:
    """Evalúa si conviene igualar `to_call` en un bote `pot`.

    `pot` es el bote ANTES de igualar, ya con la apuesta enfrentada
    dentro; `to_call` es lo que falta por poner. La equity se mide
    contra `num_opponents` manos aleatorias del tamaño de la mano dada.
    `total_invested_pct` (opcional) es la fracción del stack inicial
    del héroe ya invertida en esta mano: se declara en la explicación
    como dato de compromiso, sin regla nueva.
    """
    hero = as_cards(hand)
    board_cards = as_cards(board)
    validate_hole(hero)
    validate_board(board_cards)
    ensure_no_duplicates(list(hero) + list(board_cards), "mano + board")
    if pot <= 0:
        raise CardError(f"El bote debe ser positivo; recibido: {pot}")
    if to_call < 0:
        raise CardError(f"Lo por igualar no puede ser negativo: {to_call}")
    if not 1 <= num_opponents <= 9:
        raise CardError(f"Rivales entre 1 y 9; recibidos: {num_opponents}")
    if total_invested_pct is not None and total_invested_pct < 0:
        raise CardError(
            f"total_invested_pct no puede ser negativo: {total_invested_pct}")

    required = to_call / (pot + to_call) if to_call > 0 else 0.0
    cheap = required <= CHEAP_PRICE_MAX

    # Piso de mano (solo postflop: el estudio es flop/turn/river).
    floor_ok = True
    floor_detail = "sin board: el piso medido no aplica (manda la aritmética)"
    info = None
    if len(board_cards) >= 3:
        info = classify_hand(hero, board_cards)
        has_pair = info.category <= _PAIR_CLASS
        has_draw = len(board_cards) < 5 and info.strong_outs >= MIN_DRAW_OUTS
        floor_ok = has_pair or has_draw
        if has_pair:
            floor_detail = f"trae {info.category_name}: cumple el piso (par o mejor)"
        elif has_draw:
            floor_detail = (f"proyecto real de {info.strong_outs} outs: "
                            f"cumple el piso (8+ outs)")
        else:
            floor_detail = (f"bajo el piso: {info.category_name} sin proyecto "
                            f"de 8+ outs ({info.strong_outs})")

    # Grado de nuts de la mano hecha (anotación de lectura; NO toca
    # el veredicto: su uso como regla exige medición, declarado
    # abierto en docs/faltantes_shanky.md §3.2).
    ng = _nut_grade(hero, board_cards) if len(board_cards) >= 3 else None
    nut_note = ""
    if ng is not None:
        if ng.grade == "NUTS":
            nut_note = (
                " Grado de nuts: trae las NUTS de este board — ninguna "
                "mano posible la supera (a lo sumo empatan); la equity "
                "no está inflada por manos mejores.")
        elif ng.grade == "SEGUNDA_NUTS":
            nut_note = (
                f" Grado de nuts: su mano es la SEGUNDA nuts — solo la "
                f"supera {ng.nuts_category_name}; contra rangos que "
                f"apuestan/suben, esa única mano mejor pesa más que "
                f"contra manos aleatorias.")
        elif ng.hero_category <= 5:
            # Escalera, color (o mejor) que no es las nuts: el caso
            # donde la equity contra manos aleatorias más engaña.
            nut_note = (
                f" Grado de nuts: {ng.hero_category_name} que NO es las "
                f"nuts — el techo del board es {ng.nuts_category_name} "
                f"({ng.rungs_above} escalones por encima): la equity "
                f"contra manos aleatorias sobreestima la mano contra "
                f"rangos que apuestan/suben.")
        else:
            nut_note = (
                f" Grado de nuts: {ng.hero_category_name}, no son las "
                f"nuts (techo del board: {ng.nuts_category_name}).")
    invested_note = ""
    if total_invested_pct is not None:
        invested_note = (
            f" Ya lleva invertido el {total_invested_pct:.0%} de su "
            "stack inicial en esta mano (dato de compromiso declarado; "
            "el veredicto lo manda el precio, sin regla nueva).")

    res = simulate_equity([hero], board=board_cards, num_simulations=sims,
                          seed=seed, unknown_opponents=num_opponents,
                          unknown_hand_size=len(hero))
    equity = float(res.players[0].equity)
    se = math.sqrt(max(equity * (1 - equity), 1e-9) / max(res.simulations, 1))
    ci = 1.96 * se

    brain_dict = None
    if hero_stack is not None and to_call > 0:
        from .brain import DecisionState, decide  # solo lectura
        dec = decide(DecisionState(
            hand=hero, boards=board_cards, num_opponents=num_opponents,
            pot=float(pot), to_call=float(to_call),
            hero_stack=float(hero_stack)), num_simulations=600, seed=seed)
        brain_dict = {"action": dec.action.value, "amount": dec.amount,
                      "explanation": dec.explanation}

    if to_call == 0:
        verdict = "pagar"
        explanation = ("No hay apuesta que igualar (pasar es gratis): "
                       "la evaluación de precio no aplica.")
    elif not floor_ok:
        verdict = "no_pagar"
        explanation = (
            f"No pagar aunque el precio sea "
            f"{'barato' if cheap else 'el que sea'}: la mano está bajo el "
            f"piso medido ({floor_detail}). El estudio midió el aire sin "
            f"nada en 0.003–0.044 en turn y ~0.000 en river contra 1–3 "
            f"rivales, y 0.068 en flop contra 3; su equity de flop contra "
            f"manos aleatorias no es la equity contra el rango de quien "
            f"apuesta. Equity aquí: {equity:.3f} ±{ci:.3f} contra "
            f"{required:.3f} requerida — el piso manda sobre la aritmética.")
    elif equity - ci > required:
        verdict = "pagar"
        explanation = (
            f"La equity {equity:.3f} ±{ci:.3f} supera la requerida "
            f"{required:.3f} (precio {required:.1%}). {floor_detail}.")
        if cheap:
            explanation += (
                " Precio muy barato: con este piso de mano conviene pagar "
                "(regla medida: todo par y todo proyecto de 8+ outs supera "
                "el precio 0.12 en flop/turn incluso contra 3 rivales).")
    elif equity + ci <= required:
        verdict = "no_pagar"
        explanation = (
            f"La equity {equity:.3f} ±{ci:.3f} no alcanza la requerida "
            f"{required:.3f} (precio {required:.1%}). {floor_detail}, "
            f"pero a este precio no alcanza.")
    else:
        verdict = "borde"
        explanation = (
            f"Borde: la equity {equity:.3f} ±{ci:.3f} se cruza con la "
            f"requerida {required:.3f}; el intervalo de confianza no "
            f"separa la decisión. {floor_detail}.")

    explanation += nut_note + invested_note
    return CallEvaluation(
        equity=equity, equity_ci95=ci,
        pot_odds=(to_call / pot) if to_call > 0 else 0.0,
        required_equity=required, cheap_price=cheap,
        floor_ok=floor_ok, floor_detail=floor_detail,
        verdict=verdict, explanation=explanation,
        brain_decision=brain_dict,
        nut_grade=ng.grade if ng is not None else None,
        nut_category=ng.hero_category_name if ng is not None else None,
        nut_board_best_category=ng.nuts_category_name if ng is not None else None,
        nut_detail=ng.detail if ng is not None else None,
        total_invested_pct=total_invested_pct)
