# -*- coding: utf-8 -*-
"""DESPLAZAMIENTO DE LA PUERTA DE RAISE POSTFLOP ENFRENTANDO
APUESTA — ``postflop_facing_raise_shift`` (banco de autopsia C2,
liga de cash 2026-12-14: la fuga común de los C2 es pagar preflop
y no llegar a showdown, y su dinero postflop en esas manos va
sobre todo a RAISES enfrentando apuesta que luego se abandonan;
banco en docs/banco_autopsia_c2_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy`` y en las tres marchas CEREBRO_2: el
   knob nace apagado.
2. IDENTIDAD con el knob en 0.0 explícito: acción y monto
   idénticos a la política sin tocar, postflop enfrentando,
   postflop sin enfrentar y preflop (la guarda es ``!= 0.0``:
   en 0.0 el código no suma nada).
3. COMPORTAMIENTO con +0.10: un spot postflop enfrentando apuesta
   con equity ajustada 0.635 (puerta base 0.55, puerta con
   desplazamiento 0.65) pasa de RAISE a CALL por el fall-through
   existente, y la explicación marca el desplazamiento aplicado
   con la puerta subida exactamente en 0.10.
4. El desplazamiento NO toca la apuesta sin apuesta enfrente
   (``to_call == 0``): la decisión es idéntica y la explicación
   marca NO aplicado.
5. El desplazamiento NO toca preflop: un spot preflop decide
   igual con +0.10 y la explicación expone None en los campos
   del knob.
6. El desplazamiento NO toca la puerta de continuación: un spot
   que iguala sigue igualando con +0.10 (solo cambia su puerta
   de raise en la explicación).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import DecisionState, Policy, decide  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000


def spot_raise_enfrentando() -> DecisionState:
    # Flop, héroe enfrenta apuesta: equity ajustada reproducida
    # 0.635 vs puerta de raise base 0.55 -> RAISE; con +0.10 la
    # puerta sube a 0.65 y la subida marginal cae a CALL.
    return DecisionState(
        hand=["Js", "Td", "9h", "8s", "6c"], boards=["Qs", "9d", "2c"],
        num_opponents=1, pot=1000.0, to_call=200.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=200.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_call_enfrentando() -> DecisionState:
    # Flop enfrentando apuesta con equity ajustada 0.47: CALL en
    # ambos brazos (la puerta de continuación no se toca).
    return DecisionState(
        hand=["As", "Kd", "Qh", "8s", "6c"], boards=["Ts", "9d", "8c"],
        num_opponents=1, pot=1000.0, to_call=200.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=200.0, big_blind=10.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1)


def spot_bet_sin_enfrentar() -> DecisionState:
    # Flop sin apuesta enfrente (to_call == 0): el knob no aplica.
    return DecisionState(
        hand=["As", "Kd", "Qh", "8s", "6c"], boards=["Ks", "9d", "8c"],
        num_opponents=1, pot=1000.0, to_call=0.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=None, big_blind=10.0,
        position="BTN", raises_faced_street=0, raises_faced_hand=0)


def spot_preflop() -> DecisionState:
    return DecisionState(
        hand=["As", "Kd", "Qh", "8s", "6c"], boards=[],
        num_opponents=1, pot=110.0, to_call=90.0, hero_stack=5000.0,
        hero_committed=0.0, last_raise_size=90.0, big_blind=10.0,
        position="BB", raises_faced_street=1, raises_faced_hand=1,
        still_to_act=0, total_invested_pct=0.01)


class TestAutopsiaC2FacingRaise(unittest.TestCase):
    def test_default_apagado(self):
        self.assertEqual(Policy().postflop_facing_raise_shift, 0.0)
        for gear in GEARS.values():
            self.assertEqual(gear.postflop_facing_raise_shift, 0.0)

    def test_identidad_en_cero_postflop_enfrentando(self):
        st = spot_raise_enfrentando()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.0),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertFalse(b.explanation["postflop_facing_raise_applied"])
        self.assertEqual(
            b.explanation["postflop_facing_raise_shift_applied"], 0.0
        )

    def test_identidad_en_cero_preflop(self):
        st = spot_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.0),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)

    def test_shift_010_convierte_raise_en_call(self):
        st = spot_raise_enfrentando()
        off = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        on = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.10),
        )
        self.assertEqual(off.action.value, "RAISE")
        self.assertEqual(on.action.value, "CALL")
        self.assertTrue(on.explanation["postflop_facing_raise_applied"])
        self.assertAlmostEqual(
            on.explanation["postflop_facing_raise_shift_applied"], 0.10
        )
        self.assertAlmostEqual(
            on.explanation["raise_threshold"]
            - off.explanation["raise_threshold"],
            0.10,
            places=9,
        )

    def test_shift_no_toca_bet_sin_enfrentar(self):
        st = spot_bet_sin_enfrentar()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.10),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertFalse(b.explanation["postflop_facing_raise_applied"])

    def test_shift_no_toca_preflop(self):
        st = spot_preflop()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.10),
        )
        self.assertEqual(a.action, b.action)
        self.assertEqual(a.amount, b.amount)
        self.assertIsNone(b.explanation["postflop_facing_raise_shift"])
        self.assertIsNone(b.explanation["postflop_facing_raise_applied"])

    def test_shift_no_toca_puerta_continuacion(self):
        st = spot_call_enfrentando()
        a = decide(st, num_simulations=SIMS, seed=0, policy=Policy())
        b = decide(
            st, num_simulations=SIMS, seed=0,
            policy=Policy(postflop_facing_raise_shift=0.10),
        )
        self.assertEqual(a.action.value, "CALL")
        self.assertEqual(b.action.value, "CALL")
        self.assertEqual(a.amount, b.amount)
        self.assertEqual(
            a.explanation["continue_threshold"],
            b.explanation["continue_threshold"],
        )


if __name__ == "__main__":
    unittest.main()
