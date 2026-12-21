# -*- coding: utf-8 -*-
"""MULTIPLICADOR DE TAMAÑO POR CALLE — ``sizing_street_mult``
(auditoría de sizing 2026-12-18, docs/auditoria_sizing_2026-12-18.md:
la cubeta de fracción 0.33–0.66 —donde cae el escalón bajo de la
escalera ``sizing_tiers``— pierde en flop y turn contra el campo
PPL y en la liga cash; banco en
docs/banco_sizing_calle_resultado.md).

Lo que se afirma:

1. Default (1.0, 1.0, 1.0) en ``Policy``, en los perfiles vivos
   y en las tres marchas C2: la perilla nace neutra en todo el
   alcance.
2. IDENTIDAD con el multiplicador en (1.0, 1.0, 1.0): acción y
   monto idénticos a la política sin tocar, en apuesta por valor
   de flop, subida por valor de flop y apuesta de river.
3. COMPORTAMIENTO con (1.3, 1.3, 1.0): la apuesta de flop del
   escalón bajo pasa de 0.50 a 0.65 del bote (150 → 195) y la
   subida de flop de 350 a 425 (incremento 0.50 → 0.65 del bote
   tras igualar).
4. RIVER NO SE TOCA con el tercer componente en 1.0: la apuesta
   de river sale idéntica con el multiplicador activo.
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
SEED = 12345


def spot_flop_bet() -> DecisionState:
    # Trío en flop seco contra 2 rivales: equity ajustada en el
    # escalón bajo de C2_BASE -> fracción 0.50, apuesta 150 sobre
    # bote de 300 (verificado por ejecución 2026-12-18).
    return DecisionState(
        hand=["7s", "7d", "Kc", "Qh", "9s"],
        boards=["Ad", "7c", "2h"],
        num_opponents=2, pot=300.0, to_call=0.0, hero_stack=2000.0,
        hero_committed=0.0, big_blind=10.0, position="BTN")


def spot_flop_raise() -> DecisionState:
    # El mismo trío enfrentando apuesta en flop: subida por valor
    # del escalón bajo -> 100 de igualada + 0.50 x 500 = 350.
    return DecisionState(
        hand=["7s", "7d", "Kc", "Qh", "9s"],
        boards=["Ad", "7c", "2h"],
        num_opponents=2, pot=400.0, to_call=100.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=100.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_river_bet() -> DecisionState:
    # Trío en river contra 2 rivales: fracción 0.75, apuesta 600
    # sobre bote de 800.
    return DecisionState(
        hand=["7s", "7d", "Kc", "Qh", "9s"],
        boards=["Ad", "7c", "2h", "3s", "Kd"],
        num_opponents=2, pot=800.0, to_call=0.0, hero_stack=2000.0,
        hero_committed=0.0, big_blind=10.0, position="BTN")


class TestSizingStreetMult(unittest.TestCase):
    def test_default_neutro_en_todo_el_alcance(self):
        self.assertEqual(Policy().sizing_street_mult, (1.0, 1.0, 1.0))
        for nombre, pol in list(PROFILES.items()) + list(GEARS.items()):
            self.assertEqual(
                pol.sizing_street_mult, (1.0, 1.0, 1.0),
                f"{nombre} trae el multiplicador de tamaño movido",
            )

    def test_identidad_en_uno(self):
        base = GEARS["C2_BASE"]
        neutra = dataclasses.replace(base, sizing_street_mult=(1.0, 1.0, 1.0))
        for state in (spot_flop_bet(), spot_flop_raise(), spot_river_bet()):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
            d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=neutra)
            self.assertEqual(d_ref.action, d_off.action)
            self.assertEqual(d_ref.amount, d_off.amount)
            self.assertEqual(
                d_ref.explanation.get("sizing_fraction"),
                d_off.explanation.get("sizing_fraction"),
            )

    def test_flop_apuesta_escala(self):
        base = GEARS["C2_BASE"]
        on = dataclasses.replace(base, sizing_street_mult=(1.3, 1.3, 1.0))
        d_off = decide(spot_flop_bet(), num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(spot_flop_bet(), num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_off.action.value, "RAISE")
        self.assertEqual(d_on.action.value, "RAISE")
        self.assertAlmostEqual(d_off.explanation["sizing_fraction"], 0.50)
        self.assertAlmostEqual(d_on.explanation["sizing_fraction"], 0.65)
        self.assertAlmostEqual(d_off.amount, 150.0)
        self.assertAlmostEqual(d_on.amount, 195.0)

    def test_flop_subida_escala(self):
        base = GEARS["C2_BASE"]
        on = dataclasses.replace(base, sizing_street_mult=(1.3, 1.3, 1.0))
        d_off = decide(spot_flop_raise(), num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(spot_flop_raise(), num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_off.action.value, "RAISE")
        self.assertEqual(d_on.action.value, "RAISE")
        self.assertAlmostEqual(d_off.amount, 350.0)
        self.assertAlmostEqual(d_on.amount, 425.0)

    def test_river_no_se_toca(self):
        base = GEARS["C2_BASE"]
        on = dataclasses.replace(base, sizing_street_mult=(1.3, 1.3, 1.0))
        d_off = decide(spot_river_bet(), num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(spot_river_bet(), num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_off.action, d_on.action)
        self.assertEqual(d_off.amount, d_on.amount)


if __name__ == "__main__":
    unittest.main()
