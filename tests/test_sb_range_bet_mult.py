# -*- coding: utf-8 -*-
"""EQUITY CONDICIONADA POR EL RANGO DEL APOSTADOR ESCALADA POR
EL TAMAÑO DE LA APUESTA — ``sb_range_bet_mult`` (corrección del
cerebro común, 2026-12-19; diseño en
docs/correccion_equity_rango_tamano_diseno.md).

La v1 (``sb_range_alpha``, banco B5: FIRMÓ FUERTE, equipo
Δ +33.08 z +7.08 e individual Δ +21.31 z +7.68) pondera la
línea del apostador SOLO por su conteo de acciones agresivas;
el tamaño de la apuesta actual no entra (limitación declarada
de §13.3). El diagnóstico post-B5 midió la fuga que queda con
α=1.0: los calls que cierran la acción en river/turn siguen
perdiendo con firma y el daño se concentra en los calls caros
(≥25 bb). Esta perilla escala el exponente del MISMO
estimador por el tamaño: α·A·(1 + β·r), r = apuesta
enfrentada / bote previo (derivación de §16.4, topada a 2.0).

Lo que se afirma:

1. ``sb_range_bet_mult`` fue ADOPTADA el 2026-12-20 por
   palabra del Ingeniero (banco B6 FIRMÓ en ambos cortes):
   β=1.0 SOLO en las tres marchas C2; default 0.0 en
   ``Policy`` y en los perfiles vivos de un board. Su
   perilla base ``sb_range_alpha`` fue ADOPTADA el
   2026-12-19 (α=1.0 solo en las tres marchas C2; 0.0 en
   el resto del alcance).
2. IDENTIDAD con β = 0.0 y α = 1.0: acción, monto, equity
   condicionada y ESS idénticos a la v1 de B5 en turn, river,
   flop, preflop y doble board — el exponente es exactamente
   α·A y no se deriva razón alguna (``sb_range_bet_ratio``
   queda None).
3. IDENTIDAD con α = 0.0 aunque β = 1.0: la candidata vive
   dentro del disparo de ``sb_range_alpha``; sin α no corre
   nada y la decisión es la de la Policy sin tocar.
4. COMPORTAMIENTO en TURN con apuesta grande: el spot de par
   alto que la v1 sostiene (CALL, condicionada 0.387 contra
   puerta 0.291) cae a FOLD cuando el tamaño escala el
   exponente (condicionada 0.186, razón topada 2.0 expuesta).
5. APUESTA CHICA: con la misma mano y una apuesta chica
   (r ≈ 0.11) la acción no cambia (CALL en ambos) y la equity
   condicionada apenas se mueve: el escalado es continuo, no
   una puerta.
6. SOLO TURN/RIVER: en flop no aplica aunque β = 1.0.
7. LA RAZÓN DERIVADA: ``_sb_range_bet_ratio`` reproduce la
   derivación de §16.4 y topa a 2.0 (previo ≤ 0 incluido).
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import (  # noqa: E402
    PROFILES, DecisionState, Policy, _sb_range_bet_ratio, decide,
)
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402

SIMS = 2000
SEED = 777
BASE = GEARS["C2_BASE"]
SOLO_ALPHA = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=0.0)
BETA_CERO = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=0.0)
COMPLETA = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=1.0)
SOLO_BETA = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=1.0)
CERO = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=0.0)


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


def spot_apuesta_grande():
    # Turn, par alto (la mano del spot de turn de B5) pero el
    # héroe ya comprometió 400 en la calle y enfrenta 300 más:
    # la apuesta total del apostador en la calle (700) duplica
    # el bote previo (300) — razón topada a 2.0 — mientras el
    # precio de su call es moderado (puerta 0.291). La v1
    # paga (condicionada 0.387); con el tamaño, la equity
    # condicionada cae a 0.186 y la mano foldea. Reproducido
    # por ejecución a 2,000 sims, semilla 777.
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h"], 1000.0, 300.0, 2,
                committed=400.0)


def spot_apuesta_chica():
    # La misma mano en turn contra una apuesta chica: 100
    # sobre bote 1000 sin comprometido (r = 100/900 ≈ 0.11).
    return spot(["Kh", "Jd", "9c", "8s", "3d"],
                ["Ks", "Qd", "7c", "4h"], 1000.0, 100.0, 2)


class TestSbRangeBetMult(unittest.TestCase):
    def test_default_apagado_en_todo_el_alcance(self):
        self.assertEqual(Policy().sb_range_bet_mult, 0.0)
        self.assertEqual(Policy().sb_range_alpha, 0.0)
        # sb_range_bet_mult: adoptada el 2026-12-20 SOLO en
        # las marchas C2 (β=1.0); perfiles vivos quedan en 0.0.
        for nombre, pol in PROFILES.items():
            self.assertEqual(
                pol.sb_range_bet_mult, 0.0,
                f"{nombre} trae el escalado por tamaño sin "
                f"adopción",
            )
        for nombre, pol in GEARS.items():
            self.assertEqual(
                pol.sb_range_bet_mult, 1.0,
                f"{nombre} no trae la adopción β=1.0 del "
                f"2026-12-20",
            )
        # sb_range_alpha: adoptada el 2026-12-19 SOLO en las
        # marchas C2 (α=1.0); perfiles vivos quedan en 0.0.
        for nombre, pol in PROFILES.items():
            self.assertEqual(
                pol.sb_range_alpha, 0.0,
                f"{nombre} trae sb_range_alpha sin adopción",
            )
        for nombre, pol in GEARS.items():
            self.assertEqual(
                pol.sb_range_alpha, 1.0,
                f"{nombre} no trae la adopción α=1.0 del "
                f"2026-12-19",
            )

    def test_identidad_beta_cero_con_alpha(self):
        for state in (
            spot_turn(), spot_river(), spot_flop(),
            spot_preflop(), spot_doble(), spot_apuesta_grande(),
        ):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=SOLO_ALPHA)
            d_off = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=BETA_CERO)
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
            self.assertIsNone(d_off.explanation["sb_range_bet_ratio"])

    def test_sin_alpha_beta_no_corre(self):
        for state in (spot_turn(), spot_river(), spot_apuesta_grande()):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=CERO)
            d_beta = decide(state, num_simulations=SIMS, seed=SEED,
                            policy=SOLO_BETA)
            self.assertEqual(d_ref.action, d_beta.action)
            self.assertEqual(d_ref.amount, d_beta.amount)
            self.assertFalse(d_beta.explanation["sb_range_applied"])
            self.assertIsNone(d_beta.explanation["sb_range_bet_ratio"])

    def test_apuesta_grande_convierte_call_en_fold(self):
        state = spot_apuesta_grande()
        d_v1 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=SOLO_ALPHA)
        d_b6 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=COMPLETA)
        self.assertEqual(d_v1.action.value, "CALL")
        self.assertEqual(d_b6.action.value, "FOLD")
        e = d_b6.explanation
        self.assertTrue(e["sb_range_applied"])
        self.assertEqual(e["sb_range_bet_ratio"], 2.0)
        self.assertLess(
            e["sb_range_conditioned_equity"],
            d_v1.explanation["sb_range_conditioned_equity"],
        )
        self.assertLess(
            e["sb_range_continue_equity"], e["continue_threshold"])

    def test_apuesta_chica_no_cambia_la_accion(self):
        state = spot_apuesta_chica()
        d_v1 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=SOLO_ALPHA)
        d_b6 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=COMPLETA)
        self.assertEqual(d_v1.action, d_b6.action)
        self.assertAlmostEqual(
            d_b6.explanation["sb_range_bet_ratio"], 100.0 / 900.0)
        self.assertLess(
            abs(
                d_b6.explanation["sb_range_conditioned_equity"]
                - d_v1.explanation["sb_range_conditioned_equity"]
            ),
            0.05,
        )

    def test_flop_no_aplica(self):
        state = spot_flop()
        d_b6 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=COMPLETA)
        self.assertFalse(d_b6.explanation["sb_range_applied"])
        self.assertIsNone(d_b6.explanation["sb_range_bet_ratio"])

    def test_razon_derivada_y_tope(self):
        grande = spot_apuesta_grande()
        self.assertEqual(_sb_range_bet_ratio(grande), 2.0)
        chica = spot_apuesta_chica()
        self.assertAlmostEqual(
            _sb_range_bet_ratio(chica), 100.0 / 900.0)
        # Previo ≤ 0 (la apuesta es todo el bote del estado):
        # razón al tope, como la cubeta «grande» de §16.4.
        dominada = spot(["Kh", "Jd", "9c", "8s", "3d"],
                        ["Ks", "Qd", "7c", "4h"], 500.0, 500.0, 2)
        self.assertEqual(_sb_range_bet_ratio(dominada), 2.0)


if __name__ == "__main__":
    unittest.main()
