"""Regresión: una mano SNG con todos all-in debe repartirse.

El banco real (semilla 2700001) quedó girando en ``_next_live``
al intentar abrir una calle postflop sin ningún stack positivo.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

from holdem_sng import NUM_SEATS, SngEngine  # noqa: E402
from plo6_engine.brain import Action, Decision  # noqa: E402


class _AllInProfile:
    def new_hand(self, hand_no=None, seat=-1):
        pass

    def decide(self, state):
        # Los perfiles PPL expresan el monto en BB.
        return Decision(Action.RAISE, 10_000.0, {})


class TestSngTodosAllIn(unittest.TestCase):
    def test_mano_con_todos_all_in_cierra_y_conserva(self):
        engine = SngEngine(
            seed=2_700_001,
            hero_seat=1,
            # El decididor cerebral expresa el monto en fichas.
            brain_decider=lambda *args: Decision(
                Action.RAISE, 10_000.0, {}),
            ppl_players={
                seat: _AllInProfile()
                for seat in range(NUM_SEATS) if seat != 1
            },
        )

        record = engine._play_hand()

        self.assertEqual(sum(record.deltas), 0)
        self.assertEqual(
            sum(seat.stack for seat in engine.seats),
            NUM_SEATS * engine.start_stack,
        )


if __name__ == "__main__":
    unittest.main()
