# -*- coding: utf-8 -*-
"""EQUITY CONDICIONADA POR EL RANGO DEL APOSTADOR EN BOARD
SENCILLO — ``sb_range_alpha`` (corrección del cerebro común,
2026-12-18; diseño en docs/correccion_equity_rango_diseno.md).

El puerto a board sencillo de la §13 de doble board, restringido
a turn y river: la equity que sostiene un CALL deja de ser la
uniforme contra manos aleatorias y pasa a ser la ponderada por
la verosimilitud de la línea del apostador,
w = (0.10 + 0.90·s)^(α·A).

Lo que se afirma:

1. Alcance según la ADOPCIÓN del 2026-12-19 (palabra del
   Ingeniero tras la firma fuerte del banco B5): default 0.0
   en ``Policy`` y en los perfiles vivos de un board
   (SEGURO/EQUILIBRADO/AGRESIVO, no adoptada ahí); α = 1.0
   en las tres marchas C2. Antes de la adopción la perilla
   nació apagada en todo el alcance.
2. IDENTIDAD con la perilla en 0.0: acción, monto y margen
   aplicado idénticos a la política sin tocar, en turn, river,
   flop y preflop, con y sin conteo del apostador plomeado (la
   guarda es ``> 0.0``: en 0.0 no se pide simulación extra).
3. COMPORTAMIENTO con α = 1.0 en TURN: un spot de par alto que
   la equity uniforme sostiene (CALL) cae al juzgar la
   continuación contra el rango que apuesta (FOLD); la equity
   condicionada queda expuesta y es menor que la uniforme.
4. COMPORTAMIENTO con α = 1.0 en RIVER: dos pares bajos que la
   uniforme subía (RAISE) foldean: la candidata cambia la
   EQUITY de entrada, no una puerta, así que una subida
   marginal cuya continuación condicionada no pasa cae a FOLD
   por la puerta de continuación — la composición declarada
   de §13, distinta de los pisos de margen (que se topan en
   la puerta de raise para no degradar RAISE a FOLD).
5. SOLO TURN/RIVER: en flop la candidata no aplica aunque el
   conteo viaje plomeado (applied False, decisión intacta).
6. SIN CONTEO NO HAY CONDICIONAMIENTO: sin
   ``bettor_aggressive_actions`` (None) o con 0 acciones, no
   aplica y la decisión es la de siempre.
7. GUARDA ESS: con 10 sims y α = 3.0 el tamaño efectivo de
   muestra de los pesos cae bajo 8 y la estimación se
   descarta (applied False; manda la uniforme).
8. A 60 SIMS (las del banco) la candidata SÍ aplica en el
   spot de river (ESS ≥ 8): el banco mide la palanca, no el
   fallback.
9. NO TOCA DOBLE BOARD ni PREFLOP: en doble board la
   candidata de board sencillo no aplica (ahí manda §13/§16)
   y la decisión es idéntica; en preflop, idéntica (frente
   congelado).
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
SEED = 777
BASE = GEARS["C2_BASE"]
ON = dataclasses.replace(BASE, sb_range_alpha=1.0)
OFF = dataclasses.replace(BASE, sb_range_alpha=0.0)


def spot(hand, board, pot, to_call, actions, nopp=1):
    return DecisionState(
        hand=hand, boards=board, num_opponents=nopp, pot=pot,
        to_call=to_call, hero_stack=5000.0, hero_committed=0.0,
        last_raise_size=to_call, big_blind=10.0, position="BTN",
        raises_faced_street=1, raises_faced_hand=actions or 1,
        bettor_aggressive_actions=actions)


def spot_turn():
    # Turn: par de reyes con J de segunda, contra 1 rival que
    # trae 2 acciones agresivas en la mano. Equity uniforme
    # reproducida 0.526 (puerta 0.393: CALL); condicionada
    # 0.387: bajo la puerta (FOLD).
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h"], 1000.0, 500.0, 2)


def spot_river():
    # River: dos pares bajos (7 y 4) contra 1 rival con 4
    # acciones agresivas. Uniforme 0.566: la puerta de raise
    # pasa (RAISE); condicionada 0.171: la continuación no
    # pasa y la mano cae a FOLD.
    return spot(["7h", "4d", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h", "2s"], 1000.0, 600.0, 4)


def spot_flop():
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c"], 1000.0, 500.0, 2)


def spot_preflop():
    return DecisionState(
        hand=["Jd", "4h", "Kh", "8h", "8s"], boards=[],
        num_opponents=1, pot=201.0, to_call=89.0, hero_stack=4944.0,
        hero_committed=56.0, last_raise_size=89.0, big_blind=10.0,
        position="BB", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, bettor_aggressive_actions=3)


def spot_doble():
    return DecisionState(
        hand=["Kh", "Jd", "9c", "8s", "3d", "2d"],
        boards=[["Ks", "Qd", "7c", "4h"], ["Ah", "5d", "6c", "9h"]],
        num_opponents=1, pot=1000.0, to_call=500.0,
        hero_stack=5000.0, hero_committed=0.0,
        last_raise_size=500.0, big_blind=10.0, position="BTN",
        raises_faced_street=1, raises_faced_hand=2,
        bettor_aggressive_actions=2)


class TestSbRangeAlpha(unittest.TestCase):
    def test_default_segun_adopcion_2026_12_19(self):
        # ADOPTADA por palabra del Ingeniero (2026-12-19) SOLO
        # en las tres marchas C2; el resto del alcance sigue
        # en 0.0 (docs/adopcion_sb_range_alpha_2026-12-19.md).
        self.assertEqual(Policy().sb_range_alpha, 0.0)
        for nombre, pol in PROFILES.items():
            self.assertEqual(
                pol.sb_range_alpha, 0.0,
                f"{nombre} trae la equity por rangos de board "
                f"sencillo encendida sin adopción",
            )
        for nombre, pol in GEARS.items():
            self.assertEqual(
                pol.sb_range_alpha, 1.0,
                f"{nombre} no trae la adopción α=1.0 del "
                f"2026-12-19",
            )

    def test_identidad_en_cero(self):
        apagada = dataclasses.replace(BASE, sb_range_alpha=0.0)
        for state in (
            spot_turn(), spot_river(), spot_flop(),
            spot_preflop(), spot_doble(),
        ):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=OFF)
            d_off = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=apagada)
            self.assertEqual(d_ref.action, d_off.action)
            self.assertEqual(d_ref.amount, d_off.amount)
            self.assertEqual(
                d_ref.explanation.get("margin_applied"),
                d_off.explanation.get("margin_applied"),
            )
            self.assertFalse(d_off.explanation["sb_range_applied"])
            self.assertIsNone(d_off.explanation["sb_range_ess"])

    def test_turn_convierte_call_en_fold(self):
        state = spot_turn()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=OFF)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=ON)
        self.assertEqual(d_off.action.value, "CALL")
        self.assertEqual(d_on.action.value, "FOLD")
        e = d_on.explanation
        self.assertTrue(e["sb_range_applied"])
        self.assertLess(
            e["sb_range_conditioned_equity"], e["equity"])
        self.assertEqual(
            e["continue_equity"], e["sb_range_continue_equity"])
        self.assertLess(
            e["sb_range_continue_equity"], e["continue_threshold"])

    def test_river_convierte_raise_en_fold(self):
        state = spot_river()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=OFF)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=ON)
        self.assertEqual(d_off.action.value, "RAISE")
        self.assertEqual(d_on.action.value, "FOLD")
        self.assertTrue(d_on.explanation["sb_range_applied"])

    def test_flop_no_aplica(self):
        state = spot_flop()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=BASE)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=ON)
        self.assertFalse(d_on.explanation["sb_range_applied"])
        self.assertIsNone(
            d_on.explanation["sb_range_conditioned_equity"])
        self.assertEqual(d_off.action, d_on.action)
        self.assertEqual(d_off.amount, d_on.amount)

    def test_sin_conteo_no_aplica(self):
        for actions in (None, 0):
            state = spot(["Kh", "Jd", "9c", "8s", "3d"],
                         ["Ks", "Qd", "7c", "4h"],
                         1000.0, 500.0, actions)
            d_off = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=BASE)
            d_on = decide(state, num_simulations=SIMS, seed=SEED,
                          policy=ON)
            self.assertFalse(d_on.explanation["sb_range_applied"])
            self.assertEqual(d_off.action, d_on.action)
            self.assertEqual(d_off.amount, d_on.amount)

    def test_guarda_ess_descarta(self):
        state = spot(["Kh", "Jd", "9c", "8s", "3d"],
                     ["Ks", "Qd", "7c", "4h", "2s"],
                     1000.0, 500.0, 3)
        on3 = dataclasses.replace(BASE, sb_range_alpha=3.0)
        d_off = decide(state, num_simulations=10, seed=SEED,
                       policy=BASE)
        d_on = decide(state, num_simulations=10, seed=SEED,
                      policy=on3)
        self.assertLess(d_on.explanation["sb_range_ess"], 8.0)
        self.assertFalse(d_on.explanation["sb_range_applied"])
        self.assertEqual(d_off.action, d_on.action)
        self.assertEqual(d_off.amount, d_on.amount)

    def test_aplica_a_60_sims_del_banco(self):
        state = spot(["Kh", "Jd", "9c", "8s", "3d"],
                     ["Ks", "Qd", "7c", "4h", "2s"],
                     1000.0, 500.0, 3)
        d_on = decide(state, num_simulations=60, seed=SEED,
                      policy=ON)
        self.assertTrue(d_on.explanation["sb_range_applied"])
        self.assertGreaterEqual(d_on.explanation["sb_range_ess"], 8.0)

    def test_doble_board_no_aplica(self):
        state = spot_doble()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=BASE)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=ON)
        self.assertFalse(d_on.explanation["sb_range_applied"])
        self.assertEqual(d_off.action, d_on.action)
        self.assertEqual(d_off.amount, d_on.amount)

    def test_preflop_identico(self):
        state = spot_preflop()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=BASE)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=ON)
        self.assertFalse(d_on.explanation["sb_range_applied"])
        self.assertEqual(d_off.action, d_on.action)
        self.assertEqual(d_off.amount, d_on.amount)


if __name__ == "__main__":
    unittest.main()
