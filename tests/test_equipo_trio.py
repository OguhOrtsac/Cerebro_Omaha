# -*- coding: utf-8 -*-
"""Config «trio» de la mesa (banco de equipo PLO5, 2026-12-15).

La mesa de 6 con tres héroes en equipo (asientos 0, 1, 2): cada
héroe decide conociendo las cartas de sus dos compañeros. La
config es opt-in: sin pedirla, la mesa se comporta como siempre
(identidad), y el conteo en sombra de la capa (decisiones que la
vista de equipo cambia) viene apagado por default y, prendido,
no altera ni una decisión.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine import table as table_module  # noqa: E402
from plo6_engine.brain import PROFILES  # noqa: E402
from plo6_engine.table import (  # noqa: E402
    CONFIG_INDEPENDIENTES,
    CONFIG_TRIO,
    NUM_SEATS,
    TRIO_HERO_SEATS,
    Table,
)


def _record_states(table):
    """Graba el estado con el que ``decide`` es llamado por héroe.

    La inyección de socios ocurre DENTRO de ``_decide_for``, así
    que se intercepta la función ``decide`` del módulo de la mesa
    y se le atribuye el asiento de la llamada en curso.
    """
    seen = []
    current: dict = {}
    orig_df = table._decide_for
    orig_decide = table_module.decide

    def rec_decide(state, **kwargs):
        seat = current.get("seat")
        if seat in TRIO_HERO_SEATS:
            ctx = current["ctx"]
            seen.append(
                {
                    "seat": seat,
                    "partner_hands": state.partner_hands,
                    "partner_actives": state.partner_actives,
                    "holes": {s: tuple(ctx.holes[s]) for s in TRIO_HERO_SEATS},
                    "folded": {s: bool(ctx.folded[s]) for s in TRIO_HERO_SEATS},
                }
            )
        return orig_decide(state, **kwargs)

    def rec_df(ctx, seat, state, street_index):
        current["seat"] = seat
        current["ctx"] = ctx
        return orig_df(ctx, seat, state, street_index)

    table._decide_for = rec_df  # type: ignore[method-assign]
    table_module.decide = rec_decide  # type: ignore[assignment]
    _RESTORES.append(lambda: setattr(table_module, "decide", orig_decide))
    return seen


_RESTORES: list = []


def _play(table, hands=24):
    nets = [0] * NUM_SEATS
    for h in range(hands):
        out = table.play_hand(h % NUM_SEATS, hand_no=h)
        for s in range(NUM_SEATS):
            nets[s] += out.deltas_cents[s]
    while _RESTORES:
        _RESTORES.pop()()
    return nets


class TestTrio(unittest.TestCase):
    def _trio_table(self, **kw):
        return Table(
            "PLO5",
            CONFIG_TRIO,
            seed=4900123,
            decision_simulations=10,
            seat_policies={s: PROFILES["EQUILIBRADO"] for s in TRIO_HERO_SEATS},
            check_invariants=True,
            **kw,
        )

    def test_trio_inyecta_ambos_socios(self):
        table = self._trio_table()
        seen = _record_states(table)
        _play(table)
        self.assertTrue(seen, "sin decisiones héroe grabadas")
        for row in seen:
            seat = row["seat"]
            mates = [s for s in TRIO_HERO_SEATS if s != seat]
            self.assertIsNotNone(row["partner_hands"])
            self.assertEqual(len(row["partner_hands"]), 2)
            for i, m in enumerate(mates):
                self.assertEqual(
                    tuple(row["partner_hands"][i]),
                    row["holes"][m],
                    "la mano inyectada no es la del compañero",
                )
                self.assertEqual(
                    bool(row["partner_actives"][i]),
                    not row["folded"][m],
                    "partner_actives no refleja si el compañero sigue",
                )

    def test_independientes_sin_info_de_equipo(self):
        table = Table(
            "PLO5",
            CONFIG_INDEPENDIENTES,
            seed=4900123,
            decision_simulations=10,
            check_invariants=True,
        )
        seen = _record_states(table)
        _play(table)
        self.assertTrue(seen)
        for row in seen:
            self.assertIsNone(row["partner_hands"])
            self.assertIsNone(row["partner_actives"])

    def test_sombra_no_cambia_resultados(self):
        off = self._trio_table()
        nets_off = _play(off)
        self.assertEqual(off.team_change_stats["decisions"], 0)
        self.assertEqual(off.team_change_events, [])
        on = self._trio_table(team_shadow_count=True)
        nets_on = _play(on)
        self.assertEqual(
            nets_off,
            nets_on,
            "el conteo en sombra alteró el juego: debe ser idéntico",
        )
        stats = on.team_change_stats
        self.assertGreater(stats["decisions"], 0)
        self.assertEqual(len(on.team_change_events), stats["decisions"])
        self.assertLessEqual(
            stats["action_changed"] + stats["amount_changed"],
            stats["decisions"],
        )

    def test_seat_policies_default_identidad(self):
        table = Table("PLO5", seed=1)
        self.assertIs(table.policies[0], table.policies[1])
        trio = self._trio_table()
        for s in TRIO_HERO_SEATS:
            self.assertIs(trio.policies[s], PROFILES["EQUILIBRADO"])
        self.assertEqual(trio.team_seats, frozenset(TRIO_HERO_SEATS))


if __name__ == "__main__":
    unittest.main()
