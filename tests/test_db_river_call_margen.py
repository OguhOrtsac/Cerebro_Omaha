# -*- coding: utf-8 -*-
"""MARGEN EXTRA DE RIVER EN DOBLE BOARD — ``db_river_call_extra_margin``
(candidata 2 del re-análisis de ligas 2026-12-14;
docs/banco_river_db_resultado.md).

Lo que se afirma:

1. Default 0.0 en ``Policy``, en CEREBRO_1, en CEREBRO_2 y en las
   tres marchas C2: la perilla nace apagada en toda la ruta DB.
2. IDENTIDAD con la perilla en 0.0: acción, monto y explicación
   completos idénticos a la política sin tocar, en river DB caro,
   river DB barato, turn DB, river de board simple y preflop (la
   guarda es ``> 0.0``: en 0.0 el código no entra).
3. DISPARO: con el extra en 0.10, un spot de river DB CARO
   (to_call 90 bb, cuota 0.310) cuya equity ajustada (0.393) cubre
   la puerta de continuación (0.370) pero no la puerta + extra
   (0.470) pasa de CALL a FOLD, y el margen aplicado sube el extra.
4. GUARDA DE PAGO BARATO (doctrina del Ingeniero, 2026-12-14):
   el mismo spot con to_call ≤ 10 ciegas (aunque la cuota sea
   cara) NO se toca: CALL, extra aplicado 0.0 y bloqueo de la
   guarda registrado. Con los topes de la guarda en 0, el extra
   sí aplica y el spot foldea — la exención es de la guarda, no
   del spot. Lo mismo por la pata de cuota (cuota ≤ 0.10 con
   to_call de 90 bb).
5. SOLO RIVER DB: en turn DB y en river de board simple la
   perilla no aplica (aplicado 0.0, acción intacta).
6. SOLO CALL: una mano que sube en river DB sigue subiendo con
   la perilla armada (el extra va topado en la puerta de raise).
"""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine import Action, DecisionState, decide  # noqa: E402
from plo6_engine.brain import Policy  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402
from plo6_engine.db_brains import CEREBRO_1, CEREBRO_2  # noqa: E402

SIMS = 3000
SEED = 11

BOARDS_RIVER = (
    ["Kh", "7h", "2h", "5c", "3d"],
    ["Qs", "9d", "8c", "6s", "4d"],
)
BOARDS_TURN = (
    ["Kh", "7h", "2h", "5c"],
    ["Qs", "9d", "8c", "6s"],
)
# Mano marginal medida: equity ajustada 0.393 (sims 1500, seed 11)
# contra la puerta 0.370 del spot caro de abajo.
HAND_MARGINAL = ["Kd", "Qh", "8d", "6d", "3s"]
# Mano fuerte medida: equity ajustada 0.650 — sube en el spot.
HAND_FUERTE = ["Ah", "Qh", "8d", "6d", "3s"]

ON = replace(CEREBRO_1, db_river_call_extra_margin=0.10)


def spot(hand, boards, pot, to_call, big_blind=1.0):
    return DecisionState(
        hand=hand, boards=boards, pot=pot, to_call=to_call,
        num_opponents=1, hero_stack=5000.0, big_blind=big_blind,
        position="BTN",
    )


def spot_caro():
    # Cuota 90/290 = 0.310, 90 ciegas: caro por ambas patas.
    return spot(HAND_MARGINAL, BOARDS_RIVER, pot=200.0, to_call=90.0)


class TestDbRiverCallMargen(unittest.TestCase):
    def test_defaults_apagados(self):
        self.assertEqual(Policy().db_river_call_extra_margin, 0.0)
        self.assertEqual(Policy().db_river_call_cheap_max_bb, 10.0)
        self.assertEqual(Policy().db_river_call_cheap_max_pot_odds, 0.10)
        self.assertEqual(CEREBRO_1.db_river_call_extra_margin, 0.0)
        self.assertEqual(CEREBRO_2.db_river_call_extra_margin, 0.0)
        for gear in GEARS.values():
            self.assertEqual(gear.db_river_call_extra_margin, 0.0)

    def test_identidad_en_cero(self):
        spots = [
            spot_caro(),
            spot(HAND_MARGINAL, BOARDS_RIVER, pot=1000.0, to_call=50.0),
            spot(HAND_MARGINAL, BOARDS_TURN, pot=200.0, to_call=90.0),
            spot(HAND_MARGINAL, ["Kh", "7h", "2h", "5c", "3d"],
                 pot=200.0, to_call=90.0),
            spot(HAND_MARGINAL, [], pot=150.0, to_call=50.0),
        ]
        cero = replace(CEREBRO_1, db_river_call_extra_margin=0.0)
        for st in spots:
            a = decide(st, policy=CEREBRO_1, num_simulations=SIMS, seed=SEED)
            b = decide(st, policy=cero, num_simulations=SIMS, seed=SEED)
            self.assertEqual(a.action, b.action)
            self.assertEqual(a.amount, b.amount)
            self.assertEqual(a.explanation, b.explanation)

    def test_dispara_solo_en_river_db_caro(self):
        st = spot_caro()
        off = decide(st, policy=CEREBRO_1, num_simulations=SIMS, seed=SEED)
        on = decide(st, policy=ON, num_simulations=SIMS, seed=SEED)
        self.assertEqual(off.action, Action.CALL)
        self.assertEqual(on.action, Action.FOLD)
        self.assertAlmostEqual(
            on.explanation["db_river_call_extra_applied"], 0.10
        )
        self.assertFalse(on.explanation["db_river_call_guard_blocked"])
        self.assertAlmostEqual(
            on.explanation["margin_applied"],
            off.explanation["margin_applied"] + 0.10,
        )

    def test_guarda_por_ciegas_exenta_lo_barato(self):
        # Mismo spot caro por cuota (0.310) pero to_call = 9 bb:
        # la guarda manda y la perilla no toca el call.
        st = spot(HAND_MARGINAL, BOARDS_RIVER, pot=200.0, to_call=90.0,
                  big_blind=10.0)
        on = decide(st, policy=ON, num_simulations=SIMS, seed=SEED)
        self.assertEqual(on.action, Action.CALL)
        self.assertEqual(on.explanation["db_river_call_extra_applied"], 0.0)
        self.assertTrue(on.explanation["db_river_call_guard_blocked"])
        # Sin guarda (topes en 0) el mismo spot sí foldea: la
        # exención es de la guarda, no una propiedad del spot.
        sin_guarda = replace(
            ON, db_river_call_cheap_max_bb=0.0,
            db_river_call_cheap_max_pot_odds=0.0,
        )
        d = decide(st, policy=sin_guarda, num_simulations=SIMS, seed=SEED)
        self.assertEqual(d.action, Action.FOLD)
        self.assertAlmostEqual(
            d.explanation["db_river_call_extra_applied"], 0.10
        )

    def test_guarda_por_cuota_exenta_lo_barato(self):
        # to_call de 90 bb (caro en ciegas) pero cuota 90/1090 =
        # 0.083 ≤ 0.10: la guarda exenta por la pata de cuota.
        st = spot(HAND_MARGINAL, BOARDS_RIVER, pot=1000.0, to_call=90.0)
        on = decide(st, policy=ON, num_simulations=SIMS, seed=SEED)
        self.assertEqual(on.action, Action.CALL)
        self.assertEqual(on.explanation["db_river_call_extra_applied"], 0.0)
        self.assertTrue(on.explanation["db_river_call_guard_blocked"])
        sin_guarda = replace(
            ON, db_river_call_cheap_max_bb=0.0,
            db_river_call_cheap_max_pot_odds=0.0,
        )
        d = decide(st, policy=sin_guarda, num_simulations=SIMS, seed=SEED)
        self.assertAlmostEqual(
            d.explanation["db_river_call_extra_applied"], 0.10
        )

    def test_no_aplica_en_turn_ni_en_board_simple(self):
        for boards in (BOARDS_TURN, ["Kh", "7h", "2h", "5c", "3d"]):
            st = spot(HAND_MARGINAL, boards, pot=200.0, to_call=90.0)
            off = decide(st, policy=CEREBRO_1, num_simulations=SIMS, seed=SEED)
            on = decide(st, policy=ON, num_simulations=SIMS, seed=SEED)
            self.assertEqual(on.action, off.action)
            self.assertEqual(on.amount, off.amount)
            self.assertEqual(
                on.explanation["db_river_call_extra_applied"], 0.0
            )
            self.assertFalse(on.explanation["db_river_call_guard_blocked"])

    def test_no_degrada_raise(self):
        st = spot(HAND_FUERTE, BOARDS_RIVER, pot=200.0, to_call=60.0)
        off = decide(st, policy=CEREBRO_1, num_simulations=SIMS, seed=SEED)
        on = decide(st, policy=ON, num_simulations=SIMS, seed=SEED)
        self.assertEqual(off.action, Action.RAISE)
        self.assertEqual(on.action, Action.RAISE)
        self.assertAlmostEqual(
            on.explanation["db_river_call_extra_applied"], 0.10
        )


if __name__ == "__main__":
    unittest.main()
