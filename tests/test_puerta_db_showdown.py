"""PUERTA DE SHOWDOWN en doble board (candidata 2 de la auditoría
de fugas 2026-12-13; perillas ``db_showdown_gate*`` de ``Policy``).

La fuga medida en manos reales: en doble board, el 75% de las
manos mostradas cobró NADA (101 mostradas, −931 fichas, z −2.81).
La puerta exige fuerza en AMBOS boards para pagar en turn/river:
si la equity del board débil cae bajo el piso (múltiplo de la
cuota justa), FOLD. Default OFF = identidad bit a bit.
"""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine import Action, DecisionState, decide  # noqa: E402
from plo6_engine.brain import Policy  # noqa: E402

SIMS = 3000
SEED = 11

BASE = Policy()
ON = replace(BASE, db_showdown_gate=True)
OFF = replace(BASE, db_showdown_gate=False)


def db_decide(policy, sims=SIMS, **kw):
    kw.setdefault("num_opponents", 1)
    kw.setdefault("hero_stack", 500.0)
    return decide(
        DecisionState(**kw), policy=policy,
        num_simulations=sims, seed=SEED,
    )


# Spot débil: nuts de color en el board 1, board 2 donado.
WEAK_TURN = dict(
    hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
    boards=(
        ["Kh", "7h", "2h", "5c"],
        ["Qs", "9d", "8c", "6s"],
    ),
    pot=200.0, to_call=60.0,
)
WEAK_FLOP = dict(
    hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
    boards=(
        ["Kh", "7h", "2h"],
        ["Qs", "9d", "8c"],
    ),
    pot=200.0, to_call=60.0,
)
# Scoop: lo mejor en ambos boards (river).
STRONG_RIVER = dict(
    hand=["Ah", "Qh", "Kc", "Kd", "9s", "9h"],
    boards=(
        ["Kh", "7h", "2h", "5c", "3d"],
        ["Ks", "9d", "9c", "4s", "4d"],
    ),
    pot=200.0, to_call=60.0,
)


class TestPuertaDbShowdown(unittest.TestCase):
    def test_default_apagada(self):
        self.assertIs(Policy().db_showdown_gate, False)
        self.assertEqual(Policy().db_showdown_gate_weak_floor_mult, 1.0)

    def test_identidad_apagada(self):
        """OFF explícito = default, bit a bit (acción, monto y
        explicación) en spots DB y de board simple."""
        for kw in (WEAK_TURN, STRONG_RIVER):
            a = db_decide(BASE, **kw)
            b = db_decide(OFF, **kw)
            self.assertEqual(a.action, b.action)
            self.assertEqual(a.amount, b.amount)
            self.assertEqual(a.explanation, b.explanation)
            self.assertNotIn("db_showdown_gate", a.explanation)

    def test_turn_board_debil_foldea(self):
        """Turn con el board 2 donado: sin puerta se sigue en la
        mano; con puerta, FOLD y la clave queda en la explicación."""
        antes = db_decide(BASE, **WEAK_TURN)
        despues = db_decide(ON, **WEAK_TURN)
        self.assertNotIn("db_showdown_gate", antes.explanation)
        self.assertEqual(despues.action, Action.FOLD)
        gate = despues.explanation["db_showdown_gate"]
        self.assertTrue(gate["fired"])
        self.assertLess(gate["weak_board_equity"], gate["floor"])
        self.assertEqual(gate["street"], "turn")

    def test_flop_no_dispara(self):
        """La puerta es de turn/river: el mismo spot en flop no
        se toca (la equity del board débil aún es proyecto)."""
        despues = db_decide(ON, **WEAK_FLOP)
        self.assertNotIn("db_showdown_gate", despues.explanation)

    def test_river_fuerte_en_ambos_no_dispara(self):
        despues = db_decide(ON, **STRONG_RIVER)
        self.assertNotIn("db_showdown_gate", despues.explanation)
        self.assertNotEqual(despues.action, Action.FOLD)

    def test_board_simple_no_dispara(self):
        kw = dict(
            hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
            boards=["Qs", "9d", "8c", "6s"],
            pot=200.0, to_call=60.0,
        )
        despues = db_decide(ON, **kw)
        self.assertNotIn("db_showdown_gate", despues.explanation)


if __name__ == "__main__":
    unittest.main()
