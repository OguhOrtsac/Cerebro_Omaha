"""GUARDA DE PAGO BARATO EN RIVER de la puerta de showdown DB
(ampliación del Ingeniero en llamada de voz, 2026-12-14 ~09:45
CST; perillas ``db_showdown_gate_cheap_*`` de ``Policy``).

La formulación de la puerta no mira el precio: su piso es
mult × cuota justa (1/(rivales+1)), independiente del pozo y de
``to_call``. En river con pozo grande y pago de pocas fichas, la
equity necesaria es mínima y la puerta no debe foldear. La
guarda (default OFF = identidad) bloquea el disparo en river si
``to_call`` ≤ 10 ciegas o ``pot_odds`` ≤ 0.10.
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
GATE = replace(BASE, db_showdown_gate=True)
GUARD = replace(GATE, db_showdown_gate_cheap_river_guard=True)


def db_decide(policy, sims=SIMS, **kw):
    kw.setdefault("num_opponents", 1)
    kw.setdefault("hero_stack", 500.0)
    return decide(
        DecisionState(**kw), policy=policy,
        num_simulations=sims, seed=SEED,
    )


# River con board 2 donado (mismo héroe del spot débil del banco
# de la puerta, extendido a river).
WEAK_RIVER_CHEAP = dict(
    hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
    boards=(
        ["Kh", "7h", "2h", "5c", "3d"],
        ["Qs", "9d", "8c", "6s", "4d"],
    ),
    pot=1000.0, to_call=5.0,  # 5 ciegas contra un pozo de 1000
)
WEAK_RIVER_EXPENSIVE = dict(WEAK_RIVER_CHEAP, pot=200.0, to_call=60.0)
WEAK_TURN_CHEAP = dict(
    hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
    boards=(
        ["Kh", "7h", "2h", "5c"],
        ["Qs", "9d", "8c", "6s"],
    ),
    pot=1000.0, to_call=5.0,
)


class TestGuardiaBarataRiver(unittest.TestCase):
    def test_defaults_apagados(self):
        p = Policy()
        self.assertIs(p.db_showdown_gate_cheap_river_guard, False)
        self.assertEqual(p.db_showdown_gate_cheap_max_bb, 10.0)
        self.assertEqual(p.db_showdown_gate_cheap_max_pot_odds, 0.10)

    def test_sin_guarda_el_river_barato_foldea(self):
        """Sin guarda, la puerta foldea el river barato: es el
        hueco que el Ingeniero señaló (el piso no mira el precio)."""
        d = db_decide(GATE, **WEAK_RIVER_CHEAP)
        self.assertEqual(d.action, Action.FOLD)
        self.assertTrue(d.explanation["db_showdown_gate"]["fired"])

    def test_guarda_bloquea_river_barato(self):
        d = db_decide(GUARD, **WEAK_RIVER_CHEAP)
        self.assertNotEqual(d.action, Action.FOLD)
        gate = d.explanation["db_showdown_gate"]
        self.assertFalse(gate["fired"])
        self.assertTrue(gate["blocked_by_cheap_river_guard"])
        self.assertEqual(gate["street"], "river")

    def test_guarda_no_bloquea_river_caro(self):
        """Pozo chico y pago de 60 ciegas: la guarda no aplica y
        la puerta dispara como siempre."""
        d = db_decide(GUARD, **WEAK_RIVER_EXPENSIVE)
        self.assertEqual(d.action, Action.FOLD)
        self.assertTrue(d.explanation["db_showdown_gate"]["fired"])

    def test_guarda_es_solo_river(self):
        """El mismo pago barato en turn NO se bloquea: en turn
        aún queda una calle por pagar."""
        d = db_decide(GUARD, **WEAK_TURN_CHEAP)
        self.assertEqual(d.action, Action.FOLD)
        self.assertTrue(d.explanation["db_showdown_gate"]["fired"])

    def test_identidad_guarda_apagada(self):
        """Guarda OFF explícito = puerta sola, bit a bit."""
        off = replace(GATE, db_showdown_gate_cheap_river_guard=False)
        for kw in (WEAK_RIVER_CHEAP, WEAK_RIVER_EXPENSIVE, WEAK_TURN_CHEAP):
            a = db_decide(GATE, **kw)
            b = db_decide(off, **kw)
            self.assertEqual(a.action, b.action)
            self.assertEqual(a.amount, b.amount)
            self.assertEqual(a.explanation, b.explanation)


if __name__ == "__main__":
    unittest.main()
