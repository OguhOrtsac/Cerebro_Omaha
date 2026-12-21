# -*- coding: utf-8 -*-
"""FRENO ANTE RESUBIDA — la puerta de verificación de la regla
(orden del Ingeniero 2026-12-08; docs/freno_resubida.md).

Los 8 casos del §5 del informe, como tests:

1. Mano 841 (real): guerra preflop, el consejo fue RAISE a
   9,552 en total con equity registrada 0.463 -> con el freno,
   FOLD. Las cartas del asiento 3 NO quedaron grabadas (hueco
   de captura del §7 del informe): el spot se reconstruye exacto
   de la base (bote, por igualar, stack, posición, memoria) con
   una mano representativa declarada cuya equity reproducida es
   0.459 (Ks Kh Qs Qh Jd).
2. Mano 830 (real): river, CALL 2,544 con equity 0.84 tras 3+
   resubidas -> FOLD (la resubida cubre su stack exacto: regla
   del all-in). Cartas tampoco grabadas: mano representativa
   declarada (color a la Q, equity reproducida 0.862, NO_NUTS).
3. Mano 829 (real): river, CALL 4,005 con full bueno pero no el
   mejor -> FOLD. Cartas y spot exactos de la base.
4. Mano 854 (real): guerra de flop, RAISE tras resubida -> a lo
   mucho CALL. Cartas y spot exactos (decisión 798 de la base).
5. Ejemplo de Hugo (sintético declarado): par de dieces con
   proyecto de color a las nuts sobre board pareado; apostó, le
   resubieron barato -> sin freno RAISE, con freno CALL (paga
   solo para ver la carta, 9 outs).
6. Regresión 863 (real): el único fold estricto de la sesión
   sigue FOLD con el freno. (El consejo en vivo fue FOLD con la
   equity de 300 sims de la sesión, 0.428; la reconstrucción a
   2,000 sims da 0.493 y sin freno iguala: la regresión se
   afirma sobre el consejo CON freno, que foldea por precio —
   pot odds 0.307 > 0.25 — sin depender de la equity.)
7. Control positivo: con las nuts y resubido, el freno deja el
   flujo libre y sigue pudiendo RAISE.
8. Control sin resubida: enfrenta la primera apuesta (no actuó
   en la calle): el freno no dispara y la decisión es idéntica,
   en acción y monto, con el interruptor prendido o apagado.

Más la identidad global: con ``reraised_brake`` en False cada
spot decide bit a bit como la marcha sin tocar. OJO 2026-12-13:
la marcha viva C2_SUELTO ya trae el freno ENCENDIDO (adopción,
docs/adopciones_2026-12-13.md); la batería usa como base la
misma marcha con el interruptor explícitamente apagado, y el
test de defaults afirma el estado adoptado por marcha.
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import Action, DecisionState, Policy, decide  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000
# Base de la batería: C2_SUELTO con el freno explícitamente
# APAGADO (la marcha viva lo trae encendido desde 2026-12-13).
SUELTO = dataclasses.replace(GEARS["C2_SUELTO"], reraised_brake=False)
MUY_SUELTO = GEARS["C2_MUY_SUELTO"]


def con_freno(policy: Policy) -> Policy:
    return dataclasses.replace(policy, reraised_brake=True)


def decidir(state, policy):
    return decide(state, num_simulations=SIMS, seed=0, policy=policy)


# --------------------------------------------------------------- spots

def spot_841() -> DecisionState:
    # Base: mano 841, decisión 640 (asiento 3, BTN, MUY_SUELTO).
    return DecisionState(
        hand=["Ks", "Kh", "Qs", "Qh", "Jd"], boards=[],
        num_opponents=2, pot=6360.0, to_call=2505.0, hero_stack=9915.0,
        hero_committed=1285.0, last_raise_size=2505.0, big_blind=10.0,
        position="BTN", raises_faced_street=6, raises_faced_hand=6,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.11)


def spot_830() -> DecisionState:
    # Base: mano 830, decisión 505 (asiento 3, BB, MUY_SUELTO).
    return DecisionState(
        hand=["Qs", "Js", "2d", "3c", "Kd"],
        boards=["4s", "Tc", "5h", "8s", "6s"],
        num_opponents=1, pot=9591.0, to_call=2544.0, hero_stack=2544.0,
        hero_committed=3480.0, last_raise_size=2544.0, big_blind=10.0,
        position="BB", raises_faced_street=5, raises_faced_hand=6,
        hero_last_action="raise", raises_since_hero_action=1,
        total_invested_pct=0.58)


def spot_829() -> DecisionState:
    # Base: mano 829, decisión 488 (asiento 1, SB, SUELTO).
    return DecisionState(
        hand=["Js", "5c", "6s", "Qs", "6c"],
        boards=["4d", "Tc", "Td", "8d", "Th"],
        num_opponents=1, pot=8781.0, to_call=4005.0, hero_stack=4560.0,
        hero_committed=2340.0, last_raise_size=4005.0, big_blind=10.0,
        position="SB", raises_faced_street=5, raises_faced_hand=7,
        hero_last_action="raise", raises_since_hero_action=1,
        total_invested_pct=0.34)


def spot_854() -> DecisionState:
    # Base: mano 854, decisión 798 (asiento 1, BTN, SUELTO).
    return DecisionState(
        hand=["Kd", "3d", "Ah", "7s", "7h"], boards=["8c", "Th", "Ad"],
        num_opponents=1, pot=336.0, to_call=168.0, hero_stack=7953.0,
        hero_committed=69.0, last_raise_size=168.0, big_blind=10.0,
        position="BTN", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        total_invested_pct=0.01)


def spot_863() -> DecisionState:
    # Base: mano 863, decisión 914 (asiento 1, BB, SUELTO).
    return DecisionState(
        hand=["Jd", "4h", "Kh", "8h", "8s"], boards=[],
        num_opponents=1, pot=201.0, to_call=89.0, hero_stack=4944.0,
        hero_committed=56.0, last_raise_size=89.0, big_blind=10.0,
        position="BB", raises_faced_street=3, raises_faced_hand=3,
        hero_last_action="raise", raises_since_hero_action=1,
        still_to_act=0, total_invested_pct=0.01)


def spot_hugo() -> DecisionState:
    # Sintético declarado (el ejemplo en vivo de Hugo no tiene ID
    # en la base): par de dieces + color a las nuts, board
    # pareado 8-8-K, apostó 200 y le resubieron barato.
    return DecisionState(
        hand=["Ah", "Th", "Tc", "5c", "9d"], boards=["8h", "8d", "Kh"],
        num_opponents=1, pot=1000.0, to_call=300.0, hero_stack=4800.0,
        hero_committed=200.0, last_raise_size=300.0, big_blind=100.0,
        position="BTN", raises_faced_street=1, raises_faced_hand=1,
        hero_last_action="bet", raises_since_hero_action=1)


def spot_nuts() -> DecisionState:
    # Control positivo: color real (nuts) en river, resubido.
    return DecisionState(
        hand=["Js", "Ts", "2d", "3c", "4h"],
        boards=["As", "Ks", "Qs", "5d", "9c"],
        num_opponents=1, pot=2000.0, to_call=500.0, hero_stack=4000.0,
        hero_committed=1000.0, last_raise_size=500.0, big_blind=10.0,
        position="BTN", raises_faced_street=3, raises_faced_hand=5,
        hero_last_action="raise", raises_since_hero_action=1)


def spot_sin_resubida() -> DecisionState:
    # Control: la misma mano del ejemplo de Hugo pero enfrentando
    # la PRIMERA apuesta de la calle (el héroe no ha actuado).
    return DecisionState(
        hand=["Ah", "Th", "Tc", "5c", "9d"], boards=["8h", "8d", "Kh"],
        num_opponents=1, pot=1000.0, to_call=300.0, hero_stack=4800.0,
        hero_committed=0.0, last_raise_size=300.0, big_blind=100.0,
        position="BB", raises_faced_street=1, raises_faced_hand=1,
        hero_last_action=None, raises_since_hero_action=0)


CASOS = [
    ("841", spot_841, MUY_SUELTO),
    ("830", spot_830, MUY_SUELTO),
    ("829", spot_829, SUELTO),
    ("854", spot_854, SUELTO),
    ("863", spot_863, SUELTO),
    ("hugo", spot_hugo, SUELTO),
    ("nuts", spot_nuts, SUELTO),
    ("sin_resubida", spot_sin_resubida, SUELTO),
]


# --------------------------------------------------------------- tests

class TestFrenoCasosReales(unittest.TestCase):
    def test_841_raise_allin_preflop_pasa_a_fold(self):
        sin = decidir(spot_841(), MUY_SUELTO)
        con = decidir(spot_841(), con_freno(MUY_SUELTO))
        self.assertEqual(sin.action, Action.RAISE)  # el consejo grabado
        self.assertEqual(con.action, Action.FOLD)
        self.assertEqual(
            con.explanation["reraised_brake"]["verdict"], "fold")

    def test_830_call_river_tras_resubidas_pasa_a_fold(self):
        sin = decidir(spot_830(), MUY_SUELTO)
        con = decidir(spot_830(), con_freno(MUY_SUELTO))
        self.assertEqual(sin.action, Action.CALL)  # el consejo grabado
        self.assertEqual(con.action, Action.FOLD)
        # La resubida lo cubre exacto: por igualar == stack.
        self.assertEqual(
            con.explanation["reraised_brake"]["verdict"], "fold_allin")

    def test_829_call_river_full_no_mejor_pasa_a_fold(self):
        sin = decidir(spot_829(), SUELTO)
        con = decidir(spot_829(), con_freno(SUELTO))
        self.assertEqual(sin.action, Action.CALL)  # el consejo grabado
        self.assertEqual(con.action, Action.FOLD)
        self.assertNotEqual(
            con.explanation["reraised_brake"]["nut_grade"], "NUTS")

    def test_854_raise_tras_resubida_a_lo_mucho_call(self):
        sin = decidir(spot_854(), SUELTO)
        con = decidir(spot_854(), con_freno(SUELTO))
        self.assertEqual(sin.action, Action.RAISE)  # el consejo grabado
        self.assertIn(con.action, (Action.CALL, Action.FOLD))

    def test_863_regresion_sigue_fold(self):
        con = decidir(spot_863(), con_freno(SUELTO))
        self.assertEqual(con.action, Action.FOLD)  # el consejo grabado


class TestFrenoEjemploYControles(unittest.TestCase):
    def test_ejemplo_hugo_paga_para_ver_pero_no_resube(self):
        sin = decidir(spot_hugo(), SUELTO)
        con = decidir(spot_hugo(), con_freno(SUELTO))
        self.assertEqual(sin.action, Action.RAISE)
        self.assertEqual(con.action, Action.CALL)
        freno = con.explanation["reraised_brake"]
        self.assertEqual(freno["verdict"], "call")
        self.assertGreaterEqual(freno["strong_outs"], 8)

    def test_control_nuts_sigue_pudiendo_raise(self):
        sin = decidir(spot_nuts(), SUELTO)
        con = decidir(spot_nuts(), con_freno(SUELTO))
        self.assertEqual(sin.action, Action.RAISE)
        self.assertEqual(con.action, Action.RAISE)
        self.assertEqual(
            con.explanation["reraised_brake"]["verdict"], "nuts_libre")

    def test_control_sin_resubida_sin_cambio(self):
        sin = decidir(spot_sin_resubida(), SUELTO)
        con = decidir(spot_sin_resubida(), con_freno(SUELTO))
        self.assertEqual(con.action, sin.action)
        self.assertEqual(con.amount, sin.amount)
        self.assertNotIn("reraised_brake", con.explanation)


class TestFrenoIdentidad(unittest.TestCase):
    def test_defaults_del_freno_apagado(self):
        p = Policy()
        self.assertFalse(p.reraised_brake)
        self.assertEqual(p.reraised_brake_min_strong_outs, 8)
        self.assertEqual(p.reraised_brake_max_call_pot_frac, 0.25)
        self.assertEqual(p.reraised_brake_max_call_stack_frac, 0.25)
        self.assertEqual(p.reraised_brake_river_min_raises, 2)
        # Estado adoptado 2026-12-13: C2_SUELTO encendido
        # (Fase 1, banco 3 z +1.99) y C2_BASE encendido (Fase
        # 5, su propio banco z +3.28); MUY_SUELTO apagado
        # hasta que su propio banco firme.
        self.assertTrue(GEARS["C2_BASE"].reraised_brake)
        self.assertTrue(GEARS["C2_SUELTO"].reraised_brake)
        self.assertFalse(GEARS["C2_MUY_SUELTO"].reraised_brake)

    def test_interruptor_apagado_es_identidad_en_los_casos(self):
        for nombre, spot_fn, marcha in CASOS:
            with self.subTest(caso=nombre):
                a = decidir(spot_fn(), marcha)
                b = decidir(
                    spot_fn(),
                    dataclasses.replace(marcha, reraised_brake=False))
                self.assertEqual(a.action, b.action)
                self.assertEqual(a.amount, b.amount)
                self.assertNotIn("reraised_brake", b.explanation)


class TestFrenoDobleBoard(unittest.TestCase):
    def test_doble_board_resubido_sin_nuts_ni_proyecto_fold(self):
        # PLO6 doble board: le resubieron en el flop del board 1;
        # sin nuts en ningún board, sin proyecto y precio caro.
        state = DecisionState(
            hand=["Tc", "Td", "9c", "9d", "Ks", "2h"],
            boards=[["8h", "8d", "Kh"], ["2c", "3d", "4c"]],
            num_opponents=1, pot=1000.0, to_call=400.0,
            hero_stack=4800.0, hero_committed=200.0,
            last_raise_size=400.0, big_blind=100.0,
            position="BTN", raises_faced_street=1, raises_faced_hand=1,
            hero_last_action="bet", raises_since_hero_action=1)
        con = decidir(state, con_freno(SUELTO))
        self.assertEqual(con.action, Action.FOLD)
        freno = con.explanation["reraised_brake"]
        self.assertEqual(freno["verdict"], "fold")
        self.assertEqual(len(freno["nut_grade"]), 2)


if __name__ == "__main__":
    unittest.main()
