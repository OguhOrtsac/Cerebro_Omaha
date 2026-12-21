"""Stacks persistentes para la liga de cash (2026-12-14).

La mesa clásica reinicia cada asiento a 100 bb por mano. La liga
pide formato vivo: el stack persiste entre manos y el que cae a
<=20% recarga al inicio de la mano siguiente. El motor ahora
acepta ``start_stacks_cents`` por mano en ``Table.play_hand``,
``PPLTable.play_hand`` y ``HoldemTable.play_hand``.

Identidad (la prueba que manda): con los stacks explícitos
iguales al clásico (100 bb en los 6 asientos), los deltas mano a
mano deben ser IDÉNTICOS a los de la llamada clásica, en PLO5,
PLO5_DB y Hold'em. Si esto se rompe, ningún banco anterior sigue
siendo comparable.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from plo6_engine.brain import PROFILES  # noqa: E402
from plo6_engine.holdem_table import BB_CENTS, NUM_SEATS, HoldemTable  # noqa: E402
from plo6_engine.table import Table  # noqa: E402

HANDS = 24
SIMS = 10
SEED = 4_000_999


def _omaha_deltas(variant: str, explicit: bool):
    table = Table(
        variant,
        "independientes",
        seed=SEED,
        decision_simulations=SIMS,
        hero_policy=PROFILES["EQUILIBRADO"],
        rival_policies={s: PROFILES["EQUILIBRADO"] for s in range(1, 6)},
        check_invariants=True,
    )
    out = []
    for h in range(HANDS):
        if explicit:
            outcome = table.play_hand(
                h % NUM_SEATS,
                hand_no=h,
                start_stacks_cents=[100 * BB_CENTS] * NUM_SEATS,
            )
        else:
            outcome = table.play_hand(h % NUM_SEATS, hand_no=h)
        out.append(outcome.deltas_cents)
    return out


def _holdem_deltas(explicit: bool):
    table = HoldemTable(seed=SEED, decision_simulations=SIMS, check_invariants=True)
    out = []
    for h in range(HANDS):
        if explicit:
            outcome = table.play_hand(
                h % NUM_SEATS,
                hand_no=h,
                start_stacks_cents=[100 * BB_CENTS] * NUM_SEATS,
            )
        else:
            outcome = table.play_hand(h % NUM_SEATS, hand_no=h)
        out.append(outcome.deltas_cents)
    return out


def test_identidad_plo5_stacks_explicitos():
    assert _omaha_deltas("PLO5", explicit=False) == _omaha_deltas(
        "PLO5", explicit=True
    )


def test_identidad_plo5_db_stacks_explicitos():
    assert _omaha_deltas("PLO5_DB", explicit=False) == _omaha_deltas(
        "PLO5_DB", explicit=True
    )


def test_identidad_holdem_stacks_explicitos():
    assert _holdem_deltas(explicit=False) == _holdem_deltas(explicit=True)


def test_persistencia_conserva_y_mueve_stacks():
    """Encadenar los stacks finales como iniciales conserva el
    total y (con esta semilla) al menos un asiento se mueve de
    las 100 bb: la persistencia es real, no decorativa."""
    table = Table(
        "PLO5",
        "independientes",
        seed=SEED,
        decision_simulations=SIMS,
        hero_policy=PROFILES["EQUILIBRADO"],
        rival_policies={s: PROFILES["EQUILIBRADO"] for s in range(1, 6)},
        check_invariants=True,
    )
    stacks = [100 * BB_CENTS] * NUM_SEATS
    for h in range(HANDS):
        outcome = table.play_hand(
            h % NUM_SEATS, hand_no=h, start_stacks_cents=stacks
        )
        stacks = [
            stacks[s] + outcome.deltas_cents[s] for s in range(NUM_SEATS)
        ]
        assert sum(stacks) == NUM_SEATS * 100 * BB_CENTS
        assert all(s >= 0 for s in stacks)
    assert any(s != 100 * BB_CENTS for s in stacks)


def test_stacks_invalidos_rechazados():
    table = Table("PLO5", "independientes", seed=SEED, decision_simulations=SIMS)
    for bad in ([100 * BB_CENTS] * 5, [100 * BB_CENTS] * 5 + [-1]):
        try:
            table.play_hand(0, hand_no=0, start_stacks_cents=bad)
        except ValueError:
            continue
        raise AssertionError(f"debió rechazar {bad}")
