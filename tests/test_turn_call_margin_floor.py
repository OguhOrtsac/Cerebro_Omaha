# -*- coding: utf-8 -*-
"""PISO DE MARGEN DE CONTINUACIÓN SOLO DE TURN — ``turn_call_margin_floor``
(re-análisis de ligas 2026-12-14, candidata 1 «calls de turn en
PLO5»; banco en docs/banco_turn_plo5_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy``, en los perfiles vivos de un board
   (SEGURO/EQUILIBRADO/AGRESIVO) y en las tres marchas C2: el
   knob nace apagado en todo el alcance del banco.
2. IDENTIDAD con el knob en 0.0: acción, monto y margen aplicado
   idénticos a la política sin tocar, en turn y en flop (la
   guarda es ``> 0.0``: en 0.0 el código no entra).
3. COMPORTAMIENTO con el piso en 0.15: un spot de TURN cuyo
   margen compuesto es 0.030 y cuyo valor (equity ajustada −
   pot odds) es ~0.109 pasa de CALL a FOLD, el margen aplicado
   sube a 0.150 y ``turn_call_floor_applied`` queda en True.
   Con el piso en 0.10 el mismo spot SIGUE pagando (el valor
   0.109 queda sobre el piso): el piso de turn no es el de
   llamadas delgadas copiado, es el suyo.
4. SOLO TURN: el mismo spot en FLOP (valor ~0.136, CALL) no se
   mueve con el piso en 0.15 — acción, monto y margen idénticos
   y el campo de la explicación es None fuera de turn.
5. SOLO CALL enfrentando apuesta: en turn con ``to_call == 0``
   (check/bet) el piso no cambia nada, y en RIVER tampoco (la
   candidata de river es otra pieza).
6. El piso NO toca el preflop (frente congelado) y un piso por
   debajo del margen compuesto no alivia nada (solo endurece).
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import PROFILES, DecisionState, Policy, decide  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000


def spot_turn_banda() -> DecisionState:
    # Turn: escalera abierta + par contra 1 rival; equity ajustada
    # reproducida ~0.368, pot odds 0.259 -> valor ~0.109 sobre pot
    # odds, margen de puerta 0.030 (safety_margin default).
    return DecisionState(
        hand=["9s", "8d", "7c", "6h", "5s"],
        boards=["Td", "Jc", "2h", "3s"],
        num_opponents=1, pot=1000.0, to_call=350.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=350.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_flop_banda() -> DecisionState:
    # El MISMO spot una calle antes (flop): equity ajustada
    # reproducida ~0.395, valor ~0.136, CALL con margen 0.030.
    return DecisionState(
        hand=["9s", "8d", "7c", "6h", "5s"], boards=["Td", "Jc", "2h"],
        num_opponents=1, pot=1000.0, to_call=350.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=350.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_river() -> DecisionState:
    # River: dos pares altos contra 1 rival; la decisión es RAISE
    # y el margen aplicado 0.030 — el piso de turn no debe tocarla.
    return DecisionState(
        hand=["Ks", "9d", "8c", "7h", "6s"],
        boards=["Kd", "9c", "2h", "3s", "Qd"],
        num_opponents=1, pot=1000.0, to_call=350.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=350.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_turn_sin_apuesta() -> DecisionState:
    # Turn sin apuesta enfrente (to_call == 0): no hay CALL que
    # endurecer; el piso no debe cambiar la decisión.
    return DecisionState(
        hand=["9s", "8d", "7c", "6h", "5s"],
        boards=["Td", "Jc", "2h", "3s"],
        num_opponents=1, pot=650.0, to_call=0.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=None, big_blind=10.0,
        position="BTN", raises_faced_street=0, raises_faced_hand=1)


def spot_preflop() -> DecisionState:
    return DecisionState(
        hand=["Jd", "4h", "Kh", "8h", "8s"], boards=[],
        num_opponents=1, pot=201.0, to_call=89.0, hero_stack=4944.0,
        hero_committed=56.0, last_raise_size=89.0, big_blind=10.0,
        position="BB", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.01)


class TestTurnCallMarginFloor(unittest.TestCase):
    def test_default_apagado_en_todo_el_alcance(self):
        self.assertEqual(Policy().turn_call_margin_floor, 0.0)
        for nombre in ("SEGURO", "EQUILIBRADO", "AGRESIVO"):
            self.assertEqual(PROFILES[nombre].turn_call_margin_floor, 0.0)
        for gear in GEARS.values():
            self.assertEqual(gear.turn_call_margin_floor, 0.0)

    def test_identidad_en_cero_turn_y_flop(self):
        for spot in (spot_turn_banda(), spot_flop_banda()):
            a = decide(spot, num_simulations=SIMS, seed=0, policy=Policy())
            b = decide(
                spot, num_simulations=SIMS, seed=0,
                policy=Policy(turn_call_margin_floor=0.0),
            )
            self.assertEqual(a.action, b.action)
            self.assertEqual(a.amount, b.amount)
            self.assertEqual(
                a.explanation["margin_applied"],
                b.explanation["margin_applied"],
            )

    def test_piso_015_convierte_call_de_turn_en_fold(self):
        st = spot_turn_banda()
        off = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        on = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.15),
        )
        self.assertEqual(off.action.value, "CALL")
        self.assertEqual(on.action.value, "FOLD")
        self.assertAlmostEqual(on.explanation["margin_applied"], 0.15)
        self.assertTrue(on.explanation["turn_call_floor_applied"])
        self.assertAlmostEqual(
            on.explanation["turn_call_margin_floor"], 0.15
        )

    def test_piso_010_no_alcanza_la_banda_de_turn(self):
        # El valor del spot (~0.109) queda SOBRE 0.10: con el piso
        # de llamadas delgadas el call sobrevive; la banda mala de
        # turn llega hasta ~0.15 (ver el documento del banco).
        st = spot_turn_banda()
        on = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.10),
        )
        self.assertEqual(on.action.value, "CALL")
        self.assertAlmostEqual(on.explanation["margin_applied"], 0.10)
        self.assertTrue(on.explanation["turn_call_floor_applied"])

    def test_no_toca_flop(self):
        st = spot_flop_banda()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.15),
        )
        self.assertEqual(a.action.value, "CALL")
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertEqual(
            a.explanation["margin_applied"], b.explanation["margin_applied"]
        )
        self.assertIsNone(b.explanation["turn_call_floor_applied"])

    def test_no_toca_river(self):
        st = spot_river()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.15),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertEqual(
            a.explanation["margin_applied"], b.explanation["margin_applied"]
        )
        self.assertIsNone(b.explanation["turn_call_floor_applied"])

    def test_no_toca_turn_sin_apuesta(self):
        st = spot_turn_sin_apuesta()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.15),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertFalse(b.explanation["turn_call_floor_applied"])

    def test_no_toca_preflop(self):
        st = spot_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(turn_call_margin_floor=0.15),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)

    def test_piso_bajo_no_baja_el_margen(self):
        # Un piso por debajo del margen compuesto no cambia nada:
        # el piso solo endurece, nunca alivia.
        st = spot_turn_banda()
        base = GEARS["C2_BASE"]  # safety_margin 0.08
        con_piso = dataclasses.replace(base, turn_call_margin_floor=0.05)
        a = decide(st, num_simulations=SIMS, seed=0, policy=base)
        b = decide(st, num_simulations=SIMS, seed=0, policy=con_piso)
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertFalse(b.explanation["turn_call_floor_applied"])


if __name__ == "__main__":
    unittest.main()
