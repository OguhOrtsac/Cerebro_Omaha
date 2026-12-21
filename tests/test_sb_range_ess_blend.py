# -*- coding: utf-8 -*-
"""EQUITY CONDICIONADA POR EL RANGO DEL APOSTADOR CON EL
ACANTILADO ESS SUAVIZADO — ``sb_range_ess_blend``
(corrección del cerebro común, 2026-12-21; diseño en
docs/correccion_equity_rango_ess_diseno.md).

α (``sb_range_alpha``, B5: FIRMÓ FUERTE, adoptada) y β
(``sb_range_bet_mult``, B6: FIRMÓ, adoptada) juzgan la
continuación contra el rango del apostador, pero la guarda
ESS ≥ 8 es binaria: si el tamaño efectivo de los pesos cae
bajo 8, la equity condicionada se descarta ENTERA y manda
la uniforme. La sonda de 2026-12-21
(benchmarks/sonda_ess_sb_range_2026-12-21.json, 10,800
llamadas con α=1, β=1, 60 sims) midió el acantilado: con
exponente e = α·A·(1 + β·r) < 6 la guarda nunca descarta;
con e ≥ 9 descarta el 33.7 % de las semillas, y la
corrección descartada es la mayor del mapa (ponderada −
uniforme ≈ −0.36…−0.59), con el ESS descartado pegado al
umbral (mediana 5.2–7.8). γ (``sb_range_fine_blend``, B7)
NO firmó: la resolución de la fuerza no era el residuo.
Esta perilla suaviza el acantilado: con 0 < ESS < 8, la
equity de continuación es uniforme + δ·(ESS/8)·(ponderada
− uniforme), sobre los mismos rollouts.

Lo que se afirma:

1. ``sb_range_ess_blend`` nace apagada en todo el alcance:
   default 0.0 en ``Policy``, en los perfiles vivos de un
   board y en las tres marchas C2 (α y β verificadas en su
   alcance adoptado: 1.0 solo en las marchas C2; γ en 0.0).
2. IDENTIDAD con δ = 0.0 contra la configuración de
   producción (α = 1.0, β = 1.0, γ = 0.0): acción, monto,
   equity condicionada y ESS idénticos en turn, river,
   flop, preflop, doble board y el spot de comportamiento —
   la rama de mezcla no existe con δ = 0.
3. IDENTIDAD con α = 0.0 aunque δ = 1.0: la candidata vive
   dentro del disparo de ``sb_range_alpha``; sin α no
   corre nada.
4. LA MEZCLA ES EXACTA (60 sims, el spot del acantilado):
   la condicionada con δ = 1.0 reproduce bit a bit
   uniforme + (ESS/8)·(ponderada − uniforme) con la
   uniforme, la ponderada y el ESS recomputados por
   llamada directa al simulador con la misma semilla.
5. COMPORTAMIENTO en TURN (60 sims, semilla 1): par alto
   contra una línea de 5 acciones agresivas y apuesta de
   2× el bote previo (r = 2.0): el ESS cae a 6.33 < 8, la
   configuración de producción NO aplica la condicionada
   y el héroe PAGA juzgado con la uniforme (0.525); con
   δ = 1.0 la ponderada (0.008) entra atenuada con peso
   0.791, la condicionada queda en 0.116 y la mano FOLDEA.
6. SOBRE EL UMBRAL NO CAMBIA NADA: en un spot con ESS ≥ 8,
   δ = 1.0 deja la condicionada entera (peso 1.0),
   idéntica a la de δ = 0.0.
7. SOLO TURN/RIVER: en flop no aplica aunque δ = 1.0.
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import (  # noqa: E402
    PROFILES, DecisionState, Policy, _bettor_weight_fn, decide,
)
from plo6_engine.cards import Card  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402
from plo6_engine.simulator import simulate_equity  # noqa: E402

SIMS = 2000
SEED = 777
BASE = GEARS["C2_BASE"]
PROD = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=1.0,
    sb_range_fine_blend=0.0, sb_range_ess_blend=0.0)
SUAVE = dataclasses.replace(PROD, sb_range_ess_blend=1.0)
SOLO_DELTA = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=0.0,
    sb_range_fine_blend=0.0, sb_range_ess_blend=1.0)
CERO = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=0.0,
    sb_range_fine_blend=0.0, sb_range_ess_blend=0.0)


def spot(hand, board, pot, to_call, actions, committed=0.0, nopp=1):
    return DecisionState(
        hand=hand, boards=board, num_opponents=nopp, pot=pot,
        to_call=to_call, hero_stack=5000.0, hero_committed=committed,
        last_raise_size=to_call, big_blind=10.0, position="BTN",
        raises_faced_street=1, raises_faced_hand=actions or 1,
        bettor_aggressive_actions=actions)


def spot_turn():
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h"], 1000.0, 500.0, 2)


def spot_river():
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


def spot_color_medio():
    return spot(["Ts", "9s", "Kc", "8d", "3h"],
                ["Ks", "Qs", "7s", "4h", "2d"], 1000.0, 500.0, 4)


def spot_acantilado():
    # Turn: par alto (K con J) contra una línea de 5
    # acciones agresivas y una apuesta de 1,000 sobre bote
    # 1,500 (apuesta = to_call + comprometido = 1,000;
    # previo = 500; r = 2.0, al tope): exponente
    # α·A·(1 + β·r) = 15. A 60 sims y semilla 1 el ESS de
    # los pesos cae a 6.33 < 8: la guarda de producción
    # descarta la condicionada entera.
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h"], 1500.0, 1000.0, 5)


class TestSbRangeEssBlend(unittest.TestCase):
    def test_default_apagado_en_todo_el_alcance(self):
        self.assertEqual(Policy().sb_range_ess_blend, 0.0)
        self.assertEqual(Policy().sb_range_fine_blend, 0.0)
        self.assertEqual(Policy().sb_range_bet_mult, 0.0)
        self.assertEqual(Policy().sb_range_alpha, 0.0)
        for nombre, pol in list(PROFILES.items()) + list(GEARS.items()):
            self.assertEqual(
                pol.sb_range_ess_blend, 0.0,
                f"{nombre} trae el suavizado ESS encendido",
            )
            self.assertEqual(
                pol.sb_range_fine_blend, 0.0,
                f"{nombre} trae la resolución fina encendida",
            )
        # α y β: adoptadas SOLO en las marchas C2 (1.0);
        # perfiles vivos quedan en 0.0.
        for nombre, pol in PROFILES.items():
            self.assertEqual(pol.sb_range_alpha, 0.0)
            self.assertEqual(pol.sb_range_bet_mult, 0.0)
        for nombre, pol in GEARS.items():
            self.assertEqual(pol.sb_range_alpha, 1.0)
            self.assertEqual(pol.sb_range_bet_mult, 1.0)

    def test_identidad_delta_cero_con_produccion(self):
        for state in (
            spot_turn(), spot_river(), spot_flop(),
            spot_preflop(), spot_doble(), spot_color_medio(),
            spot_acantilado(),
        ):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=PROD)
            d_off = decide(
                state, num_simulations=SIMS, seed=SEED,
                policy=dataclasses.replace(PROD, sb_range_ess_blend=0.0))
            self.assertEqual(d_ref.action, d_off.action)
            self.assertEqual(d_ref.amount, d_off.amount)
            self.assertEqual(
                d_ref.explanation.get("sb_range_conditioned_equity"),
                d_off.explanation.get("sb_range_conditioned_equity"),
            )
            self.assertEqual(
                d_ref.explanation.get("sb_range_ess"),
                d_off.explanation.get("sb_range_ess"),
            )
            self.assertEqual(
                d_ref.explanation.get("sb_range_ess_weight"),
                d_off.explanation.get("sb_range_ess_weight"),
            )

    def test_sin_alpha_delta_no_corre(self):
        for state in (spot_turn(), spot_river(), spot_acantilado()):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=CERO)
            d_d = decide(state, num_simulations=SIMS, seed=SEED,
                         policy=SOLO_DELTA)
            self.assertEqual(d_ref.action, d_d.action)
            self.assertEqual(d_ref.amount, d_d.amount)
            self.assertFalse(d_d.explanation["sb_range_applied"])

    def test_mezcla_exacta_bajo_el_umbral(self):
        state = spot_acantilado()
        d_on = decide(state, num_simulations=60, seed=1, policy=SUAVE)
        e = d_on.explanation
        self.assertTrue(e["sb_range_applied"])
        self.assertLess(e["sb_range_ess"], 8.0)
        self.assertAlmostEqual(e["sb_range_ess"], 6.328, places=3)
        self.assertAlmostEqual(
            e["sb_range_ess_weight"], e["sb_range_ess"] / 8.0,
            places=12)
        # Recomputo directo al simulador, misma semilla y
        # mismos rollouts: la condicionada de la decisión es
        # bit a bit uniforme + (ESS/8)·(ponderada − uniforme).
        hand = [Card.parse(c) for c in state.hand]
        board = [Card.parse(c) for c in
                 ["Ks", "Qd", "7c", "4h"]]
        fn = _bettor_weight_fn(
            1.0, 5, bet_mult=1.0, bet_ratio=2.0, fine_blend=0.0)
        res = simulate_equity(
            [hand], board=board, num_simulations=60, seed=1,
            unknown_opponents=1, unknown_hand_size=5,
            bettor_weight_fn=fn)
        unif = res.players[0].equity
        pond = res.range_weighted[0].equity
        esperada = unif + (res.range_ess / 8.0) * (pond - unif)
        self.assertEqual(e["sb_range_conditioned_equity"], esperada)
        self.assertLess(pond, e["sb_range_conditioned_equity"])
        self.assertLess(e["sb_range_conditioned_equity"], unif)

    def test_acantilado_convierte_call_en_fold(self):
        state = spot_acantilado()
        d_off = decide(state, num_simulations=60, seed=1, policy=PROD)
        d_on = decide(state, num_simulations=60, seed=1, policy=SUAVE)
        # Con δ = 0 el ESS (6.33) no alcanza: no aplica y el
        # héroe paga juzgado con la uniforme (0.525).
        self.assertFalse(d_off.explanation["sb_range_applied"])
        self.assertIsNone(
            d_off.explanation["sb_range_conditioned_equity"])
        self.assertEqual(d_off.action.value, "CALL")
        # Con δ = 1 la ponderada (0.008) entra con peso
        # 0.791: condicionada 0.116 y la mano foldea.
        self.assertTrue(d_on.explanation["sb_range_applied"])
        self.assertAlmostEqual(
            d_on.explanation["sb_range_ess_weight"], 0.791, places=3)
        self.assertAlmostEqual(
            d_on.explanation["sb_range_conditioned_equity"],
            0.116, places=3)
        self.assertEqual(d_on.action.value, "FOLD")

    def test_sobre_el_umbral_peso_entero(self):
        # Spot de exponente bajo (A=2, r=0.5): a 2,000 sims
        # el ESS queda muy por encima de 8 y δ no toca nada:
        # la condicionada es la ponderada entera en ambos.
        state = spot_turn()
        d_off = decide(state, num_simulations=SIMS, seed=SEED,
                       policy=PROD)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=SUAVE)
        self.assertTrue(d_on.explanation["sb_range_applied"])
        self.assertGreaterEqual(d_on.explanation["sb_range_ess"], 8.0)
        self.assertEqual(d_on.explanation["sb_range_ess_weight"], 1.0)
        self.assertEqual(
            d_on.explanation["sb_range_conditioned_equity"],
            d_off.explanation["sb_range_conditioned_equity"],
        )
        self.assertEqual(d_on.action, d_off.action)

    def test_flop_no_aplica(self):
        state = spot_flop()
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=SUAVE)
        self.assertFalse(d_on.explanation["sb_range_applied"])


if __name__ == "__main__":
    unittest.main()
