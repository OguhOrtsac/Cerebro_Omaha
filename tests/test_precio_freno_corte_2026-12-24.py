# -*- coding: utf-8 -*-
"""CORTE DE PRECIO DEL FRENO POSTFLOP — regresión de la
adopción del brazo PRECIO del banco 7,150,000 (2026-12-24,
orden expresa del Ingeniero; paquete de despliegue nº 2).

La perilla ``reraised_brake_max_call_pot_frac`` pasa de
0.25 a 1/3 exacto en las marchas C2 con freno (foto
CEREBRO_2 de ``db_brains`` y foto ``_BASE_FIELDS`` de
``cerebro2_variantes``). El banco firmó en el individual:
BASE Δ +6.43 bb/100, z +4.49; SUELTO Δ +3.63, z +2.79;
pooled Δ +5.03, z +5.20 (docs/banco_rama_postflop_
resultado.md del clon cerebro-freno-rama-equity). La fase
de equipo seguía en curso al adoptarse; su veredicto se
asentará al cierre.

El spot es el ejemplo de Hugo de ``test_freno_resubida``
(par de dieces + color a las nuts en board pareado, apostó
y le resubieron, 9 outs fuertes) con el bote ajustado para
que las pot odds caigan en la banda que la adopción mueve:
(0.25, 1/3]. Con el corte viejo el freno foldea SOLO por
precio (``cheap_pot`` False, todo lo demás en verde); con
el corte adoptado paga para ver la carta.
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import Action, DecisionState, decide  # noqa: E402
from plo6_engine.brain import Policy  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402
from plo6_engine.db_brains import CEREBRO_1, CEREBRO_2  # noqa: E402

SIMS = 2000
BASE = GEARS["C2_BASE"]
SUELTO = GEARS["C2_SUELTO"]
MUY_SUELTO = GEARS["C2_MUY_SUELTO"]


def spot(pot: float) -> DecisionState:
    # pot=700, por igualar=300 -> pot odds 0.300 (en la banda).
    # pot=600, por igualar=300 -> pot odds 1/3 exacto (el borde).
    return DecisionState(
        hand=["Ah", "Th", "Tc", "5c", "9d"], boards=["8h", "8d", "Kh"],
        num_opponents=1, pot=pot, to_call=300.0, hero_stack=4800.0,
        hero_committed=200.0, last_raise_size=300.0, big_blind=100.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1,
        hero_last_action="bet", raises_since_hero_action=1)


def decidir(state, policy):
    return decide(state, num_simulations=SIMS, seed=0, policy=policy)


class TestPrecioValoresAdoptados(unittest.TestCase):
    def test_marchas_con_freno_en_un_tercio(self):
        for policy in (BASE, SUELTO, CEREBRO_2):
            self.assertTrue(policy.reraised_brake)
            self.assertEqual(
                policy.reraised_brake_max_call_pot_frac, 1.0 / 3.0)

    def test_muy_suelto_lo_hereda_inerte(self):
        self.assertFalse(MUY_SUELTO.reraised_brake)
        self.assertEqual(
            MUY_SUELTO.reraised_brake_max_call_pot_frac, 1.0 / 3.0)

    def test_default_y_cerebro_1_intactos(self):
        self.assertEqual(Policy().reraised_brake_max_call_pot_frac, 0.25)
        self.assertEqual(
            CEREBRO_1.reraised_brake_max_call_pot_frac, 0.25)


class TestPrecioSpotEnLaBanda(unittest.TestCase):
    def test_banda_030_fold_con_025_call_con_un_tercio(self):
        for marcha in (BASE, SUELTO):
            viejo = dataclasses.replace(
                marcha, reraised_brake_max_call_pot_frac=0.25)
            con_viejo = decidir(spot(700.0), viejo)
            self.assertEqual(con_viejo.action, Action.FOLD)
            freno = con_viejo.explanation["reraised_brake"]
            self.assertEqual(freno["verdict"], "fold")
            self.assertFalse(freno["cheap_pot"])
            self.assertGreaterEqual(freno["strong_outs"], 8)

            con_nuevo = decidir(spot(700.0), marcha)
            self.assertEqual(con_nuevo.action, Action.CALL)
            self.assertEqual(
                con_nuevo.explanation["reraised_brake"]["verdict"],
                "call")

    def test_borde_exacto_un_tercio_paga(self):
        con = decidir(spot(600.0), SUELTO)
        self.assertEqual(con.action, Action.CALL)
        self.assertEqual(
            con.explanation["reraised_brake"]["verdict"], "call")


if __name__ == "__main__":
    unittest.main()
