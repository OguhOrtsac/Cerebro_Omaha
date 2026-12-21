# -*- coding: utf-8 -*-
"""PISO DE MARGEN DE CONTINUACIÓN PREFLOP SIN RESUBIDA —
``preflop_cont_margin_floor`` (auditoría de fugas 2026-12-13,
candidata 3 «continuación preflop pagando»; congelación de preflop
levantada SOLO para este banco por orden del Ingeniero 2026-12-14;
banco en docs/banco_continuacion_preflop_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy`` y en las tres marchas CEREBRO_2: el
   knob nace apagado.
2. IDENTIDAD con el knob en 0.0: acción, monto y margen aplicado
   idénticos a la política sin tocar, preflop y postflop (la guarda
   es ``> 0.0``: en 0.0 el código no entra).
3. COMPORTAMIENTO con el piso en 0.10: un spot preflop frente a
   apertura (no-D6) cuyo margen equity − pot odds es 0.089 pasa de
   CALL a FOLD y la explicación marca el piso aplicado.
4. El piso NO toca el spot D6 (héroe subió y le resubieron): la
   decisión es idéntica con el piso en 0.10 y la explicación marca
   el piso NO aplicado — ese spot es del freno de resubida.
5. El piso NO toca postflop: un spot de flop decide igual con el
   piso en 0.10.
6. El piso está topado en la puerta de raise: un spot que sube
   sigue subiendo con el piso en 0.10 (el knob jamás degrada un
   RAISE a FOLD).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import DecisionState, Policy, decide  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000


def spot_delgado_preflop() -> DecisionState:
    # Heads-up, BB frente a apertura: equity ajustada reproducida
    # 0.539 vs pot odds 0.450 -> margen 0.089 (< 0.10): CALL fino.
    return DecisionState(
        hand=["As", "Kd", "Qh", "8s", "6c"], boards=[],
        num_opponents=1, pot=110.0, to_call=90.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=90.0, big_blind=10.0,
        position="BB", raises_faced_street=1, raises_faced_hand=1,
        still_to_act=0, total_invested_pct=0.01)


def spot_d6_preflop() -> DecisionState:
    # El mismo spot pero D6: el héroe subió y le resubieron encima.
    return DecisionState(
        hand=["As", "Kd", "Qh", "8s", "6c"], boards=[],
        num_opponents=1, pot=110.0, to_call=90.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=90.0, big_blind=10.0,
        position="BB", raises_faced_street=2, raises_faced_hand=2,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.01)


def spot_raise_preflop() -> DecisionState:
    # 6-way con mano que sube: sin tope, el piso (pot_odds_rel +
    # 0.10*6 = 1.26) quedaría SOBRE la puerta de raise (1.16) y
    # degradaría el RAISE; el tope lo impide.
    return DecisionState(
        hand=["As", "Ah", "Ks", "Qh", "Jd"], boards=[],
        num_opponents=5, pot=800.0, to_call=100.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=100.0, big_blind=10.0,
        position="BB", raises_faced_street=1, raises_faced_hand=1,
        still_to_act=0, total_invested_pct=0.01)


def spot_postflop() -> DecisionState:
    return DecisionState(
        hand=["7s", "6d", "5c", "4h", "2s"], boards=["Ks", "9d", "8c"],
        num_opponents=1, pot=1000.0, to_call=500.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=500.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


class TestPreflopContMarginFloor(unittest.TestCase):
    def test_default_apagado(self):
        self.assertEqual(Policy().preflop_cont_margin_floor, 0.0)
        for gear in GEARS.values():
            self.assertEqual(gear.preflop_cont_margin_floor, 0.0)

    def test_identidad_en_cero_preflop(self):
        st = spot_delgado_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.0),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertEqual(
            a.explanation["margin_applied"], b.explanation["margin_applied"]
        )
        self.assertFalse(b.explanation["preflop_cont_floor_applied"])

    def test_identidad_en_cero_postflop(self):
        st = spot_postflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.0),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)

    def test_piso_010_convierte_call_en_fold(self):
        st = spot_delgado_preflop()
        off = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        on = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.10),
        )
        self.assertEqual(off.action.value, "CALL")
        self.assertEqual(on.action.value, "FOLD")
        self.assertTrue(on.explanation["preflop_cont_floor_applied"])

    def test_piso_no_toca_spot_d6(self):
        st = spot_d6_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.10),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertFalse(b.explanation["preflop_cont_floor_applied"])

    def test_piso_no_toca_postflop(self):
        st = spot_postflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.10),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)

    def test_piso_topado_en_puerta_de_raise(self):
        st = spot_raise_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(preflop_cont_margin_floor=0.10),
        )
        self.assertEqual(a.action.value, "RAISE")
        self.assertEqual(b.action.value, "RAISE")
        self.assertEqual(a.amount, b.amount)


if __name__ == "__main__":
    unittest.main()
