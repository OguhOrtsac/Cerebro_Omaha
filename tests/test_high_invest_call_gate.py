# -*- coding: utf-8 -*-
"""PUERTA DE INVERSIÓN ALTA — ``high_invest_call_extra_margin``
(diagnóstico de equipo 2026-12-17, fuga NUEVA 2 de cash: la banda
de inversión 50+ bb con showdown pierde −121,793 bb en el cribado
de equipo; banco en docs/banco_puerta_inversion_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy``, en los perfiles vivos de un board
   (SEGURO/EQUILIBRADO/AGRESIVO) y en las tres marchas C2: la
   perilla nace apagada en todo el alcance del banco.
2. IDENTIDAD con la perilla en 0.0: acción, monto y margen
   aplicado idénticos a la política sin tocar (la guarda es
   ``> 0.0``: en 0.0 el código no entra), en spots que cruzan y
   que no cruzan el umbral.
3. COMPORTAMIENTO con el extra en 0.10: un spot de TURN donde el
   héroe ya metió 40 bb en la mano y el call de 35 bb cruza las
   50 bb pasa de CALL a FOLD, el extra aplicado es 0.10 y la
   guarda no bloquea.
4. GUARDA DE PAGO BARATO (doctrina del Ingeniero): con
   ``to_call`` = 10 bb exactas el extra NO se aplica aunque el
   call cruce el umbral (guard_blocked=True, acción intacta); y
   con cuota ``pot_odds`` ≤ 0.10 tampoco.
5. SIN CRUCE NO HAY PUERTA: con ~5 bb metidas y el mismo call de
   35 bb (total ~40 bb < 50) la decisión no se mueve; y sin
   ``total_invested_pct`` declarado la perilla tampoco actúa.
6. NO TOCA PREFLOP (frente congelado): los campos de la
   explicación son None en preflop y la decisión no cambia.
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


def spot_turn(pct, pot=1000.0, to_call=350.0) -> DecisionState:
    # Turn: escalera abierta + par contra 1 rival; equity ajustada
    # reproducida ~0.368, pot odds 0.259 con pot=1000/to_call=350
    # -> valor ~0.109 sobre pot odds, margen de puerta 0.030
    # (SEGURO trae safety_margin 0.05: margen compuesto 0.08).
    # big_blind=10: el call de 350 son 35 bb; el ``pct`` fija lo
    # ya invertido en la mano vía la fracción del stack inicial
    # (hero_stack=5000 = 500 bb detrás).
    return DecisionState(
        hand=["9s", "8d", "7c", "6h", "5s"],
        boards=["Td", "Jc", "2h", "3s"],
        num_opponents=1, pot=pot, to_call=to_call, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=to_call, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1,
        total_invested_pct=pct)


def spot_preflop() -> DecisionState:
    return DecisionState(
        hand=["Jd", "4h", "Kh", "8h", "8s"], boards=[],
        num_opponents=1, pot=201.0, to_call=89.0, hero_stack=4944.0,
        hero_committed=56.0, last_raise_size=89.0, big_blind=10.0,
        position="BB", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.60)


# pct para «ya metí X bb con 500 bb detrás»: pct = X / (X + 500).
PCT_40BB = 40.0 / 540.0
PCT_45BB = 45.0 / 545.0


class TestHighInvestCallGate(unittest.TestCase):
    def test_default_apagado_en_todo_el_alcance(self):
        self.assertEqual(Policy().high_invest_call_extra_margin, 0.0)
        for nombre, pol in list(PROFILES.items()) + list(GEARS.items()):
            self.assertEqual(
                pol.high_invest_call_extra_margin, 0.0,
                f"{nombre} trae la puerta de inversión encendida",
            )

    def test_identidad_en_cero(self):
        base = PROFILES["SEGURO"]
        apagada = dataclasses.replace(
            base, high_invest_call_extra_margin=0.0)
        for state in (
            spot_turn(PCT_40BB),
            spot_turn(0.01),
            spot_turn(None),
            spot_preflop(),
        ):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
            d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=apagada)
            self.assertEqual(d_ref.action, d_off.action)
            self.assertEqual(d_ref.amount, d_off.amount)
            self.assertEqual(
                d_ref.explanation.get("margin_applied"),
                d_off.explanation.get("margin_applied"),
            )

    def test_cruce_convierte_call_en_fold(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        state = spot_turn(PCT_40BB)  # 40 bb metidas + call 35 bb = 75 > 50
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_off.action.value, "CALL")
        self.assertEqual(d_on.action.value, "FOLD")
        self.assertAlmostEqual(
            d_on.explanation["high_invest_call_extra_applied"], 0.10)
        self.assertFalse(d_on.explanation["high_invest_call_guard_blocked"])

    def test_guarda_to_call_barato(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        # 45 bb metidas + call de 100 (10 bb exactas) = 55 > 50:
        # cruza, pero el pago es barato -> la guarda exenta.
        state = spot_turn(PCT_45BB, to_call=100.0)
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_on.action, d_off.action)
        self.assertEqual(
            d_on.explanation["high_invest_call_extra_applied"], 0.0)
        self.assertTrue(d_on.explanation["high_invest_call_guard_blocked"])

    def test_guarda_cuota_minima(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        # pot_odds = 350/6350 ≈ 0.055 ≤ 0.10 -> guarda, aunque cruza.
        state = spot_turn(PCT_40BB, pot=6000.0)
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_on.action, d_off.action)
        self.assertEqual(
            d_on.explanation["high_invest_call_extra_applied"], 0.0)
        self.assertTrue(d_on.explanation["high_invest_call_guard_blocked"])

    def test_sin_cruce_no_actua(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        state = spot_turn(0.01)  # ~5 bb metidas + 35 = ~40 < 50
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_on.action, d_off.action)
        self.assertEqual(
            d_on.explanation["high_invest_call_extra_applied"], 0.0)
        self.assertFalse(d_on.explanation["high_invest_call_guard_blocked"])

    def test_sin_dato_de_inversion_no_actua(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        state = spot_turn(None)
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_on.action, d_off.action)
        self.assertEqual(
            d_on.explanation["high_invest_call_extra_applied"], 0.0)

    def test_no_toca_preflop(self):
        base = PROFILES["SEGURO"]
        on = dataclasses.replace(base, high_invest_call_extra_margin=0.10)
        state = spot_preflop()
        d_off = decide(state, num_simulations=SIMS, seed=SEED, policy=base)
        d_on = decide(state, num_simulations=SIMS, seed=SEED, policy=on)
        self.assertEqual(d_on.action, d_off.action)
        self.assertEqual(d_on.amount, d_off.amount)
        self.assertIsNone(
            d_on.explanation["high_invest_call_extra_applied"])


if __name__ == "__main__":
    unittest.main()
