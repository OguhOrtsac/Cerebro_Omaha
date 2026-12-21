# -*- coding: utf-8 -*-
"""PISO DE MARGEN DE CONTINUACIÓN POSTFLOP — ``cont_call_margin_floor``
(auditoría de fugas 2026-12-13, candidata 1 «calls finos»; banco de
llamadas delgadas 2026-12-14, docs/banco_llamadas_delgadas_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy`` y en las tres marchas CEREBRO_2: el
   knob nace apagado.
2. IDENTIDAD con el knob en 0.0: acción, monto y margen aplicado
   idénticos a la política sin tocar, postflop y preflop (la guarda
   es ``> 0.0``: en 0.0 el código no entra).
3. COMPORTAMIENTO con el piso en 0.10: un spot postflop cuyo margen
   compuesto es 0.030 (equity ajustada 0.385 vs pot odds 0.333)
   pasa de CALL a FOLD y el margen aplicado sube a 0.100.
4. El piso NO toca el preflop: con el piso en 0.10 un spot preflop
   decide bit a bit igual (la puerta preflop es relativa y su
   frente está congelado por orden del Ingeniero 2026-11-10).
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import DecisionState, Policy, decide  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000


def spot_delgado() -> DecisionState:
    # Flop: par chico + gutshot contra 1 rival; equity ajustada
    # reproducida 0.385, pot odds 0.333 -> margen 0.052 sobre pot
    # odds, 0.030 de margen de puerta (safety_margin default).
    return DecisionState(
        hand=["7s", "6d", "5c", "4h", "2s"], boards=["Ks", "9d", "8c"],
        num_opponents=1, pot=1000.0, to_call=500.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=500.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_preflop() -> DecisionState:
    return DecisionState(
        hand=["Jd", "4h", "Kh", "8h", "8s"], boards=[],
        num_opponents=1, pot=201.0, to_call=89.0, hero_stack=4944.0,
        hero_committed=56.0, last_raise_size=89.0, big_blind=10.0,
        position="BB", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.01)


class TestContCallMarginFloor(unittest.TestCase):
    def test_default_apagado(self):
        self.assertEqual(Policy().cont_call_margin_floor, 0.0)
        for gear in GEARS.values():
            self.assertEqual(gear.cont_call_margin_floor, 0.0)

    def test_identidad_en_cero_postflop(self):
        st = spot_delgado()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(cont_call_margin_floor=0.0),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertEqual(
            a.explanation["margin_applied"], b.explanation["margin_applied"]
        )

    def test_piso_010_convierte_call_en_fold(self):
        st = spot_delgado()
        off = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        on = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(cont_call_margin_floor=0.10),
        )
        self.assertEqual(off.action.value, "CALL")
        self.assertEqual(on.action.value, "FOLD")
        self.assertAlmostEqual(on.explanation["margin_applied"], 0.10)

    def test_piso_no_toca_preflop(self):
        st = spot_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(cont_call_margin_floor=0.10),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)

    def test_piso_bajo_no_baja_el_margen(self):
        # Un piso por debajo del margen compuesto no cambia nada:
        # el piso solo endurece, nunca alivia.
        st = spot_delgado()
        base = GEARS["C2_BASE"]  # safety_margin 0.08
        con_piso = dataclasses.replace(base, cont_call_margin_floor=0.05)
        a = decide(st, num_simulations=SIMS, seed=0, policy=base)
        b = decide(st, num_simulations=SIMS, seed=0, policy=con_piso)
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)


if __name__ == "__main__":
    unittest.main()
