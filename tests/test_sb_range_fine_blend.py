# -*- coding: utf-8 -*-
"""EQUITY CONDICIONADA POR EL RANGO DEL APOSTADOR CON
RESOLUCIÓN DENTRO DE CLASE DE LA FUERZA — ``sb_range_fine_blend``
(corrección del cerebro común, 2026-12-20; diseño en
docs/correccion_equity_rango_fino_diseno.md).

La v1 (``sb_range_alpha``, banco B5: FIRMÓ FUERTE) y su
escalado por tamaño (``sb_range_bet_mult``, banco B6: FIRMÓ)
ponderan la línea del apostador con una verosimilitud que
mira su mano muestreada SOLO por la clase treys (9 cubetas):
dentro de una clase, la mano a las nuts y la más débil
pesan idéntico. El diagnóstico post-B6
(benchmarks/diagnostico_b6_on_2026-12-20.json) midió la fuga
que queda con α=1 y β=1: los calls que cierran la acción en
turn/river siguen perdiendo con firma y el héroe cobra solo
el 35.6 % de sus calls finales en el showdown. Esta perilla
añade la resolución interna: s + γ·(s_fina − centro fino de
la clase), con los centros de clase intactos.

Lo que se afirma:

1. ``sb_range_fine_blend`` nace apagada en todo el alcance:
   default 0.0 en ``Policy``, en los perfiles vivos de un
   board y en las tres marchas C2 (y β sigue en 0.0; α solo
   está adoptada en las marchas C2).
2. IDENTIDAD con γ = 0.0 y la configuración de B6 (α = 1.0,
   β = 1.0): acción, monto, equity condicionada y ESS
   idénticos a la configuración sin la perilla en turn,
   river, flop, preflop y doble board — la fuerza es
   exactamente la de clase y no se computa score fino
   alguno en la decisión.
3. IDENTIDAD con α = 0.0 aunque γ = 1.0: la candidata vive
   dentro del disparo de ``sb_range_alpha``; sin α no corre
   nada.
4. RESOLUCIÓN DENTRO DE CLASE (unidad): en un board de
   color, la fuerza ajustada con γ = 1 ordena el color a
   las nuts (0.710) por encima del medio (0.640) y del
   débil (0.631), donde la de clase da 0.625 a los tres; y
   dos pares altos (0.289) por encima de dos pares bajos
   (0.212), donde la de clase da 0.25 a ambos. El centro de
   la clase no se mueve: la mano media de la clase queda
   pegada al valor de clase.
5. COMPORTAMIENTO en RIVER con γ = 1.0: el color medio
   (T9 de espadas) que la configuración de B6 SUBE
   (condicionada 0.518) foldea cuando la resolución interna
   carga la parte alta de la clase del apostador
   (condicionada 0.384, bajo el umbral 0.393): la candidata
   cambia la EQUITY de entrada, no una puerta — la misma
   composición declarada de α y β.
6. SOLO TURN/RIVER: en flop no aplica aunque γ = 1.0.
"""

import dataclasses
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.brain import (  # noqa: E402
    PROFILES, DecisionState, Policy, _bettor_strengths,
    _bettor_strengths_fine, decide,
)
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402
from treys import Card  # noqa: E402

SIMS = 2000
SEED = 777
BASE = GEARS["C2_BASE"]
B6 = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=1.0,
    sb_range_fine_blend=0.0)
FINA = dataclasses.replace(
    BASE, sb_range_alpha=1.0, sb_range_bet_mult=1.0,
    sb_range_fine_blend=1.0)
SOLO_GAMMA = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=0.0,
    sb_range_fine_blend=1.0)
CERO = dataclasses.replace(
    BASE, sb_range_alpha=0.0, sb_range_bet_mult=0.0,
    sb_range_fine_blend=0.0)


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
    # River: el héroe trae el color a la T (Ts9s) en un board
    # de tres espadas y enfrenta una apuesta de 500 sobre
    # 1000 con un apostador de 4 acciones agresivas. Con la
    # fuerza de clase (γ=0) la equity condicionada es 0.518 y
    # la mano SUBE; con la resolución dentro de clase (γ=1)
    # la parte alta de la clase de color del apostador pesa
    # lo que le toca, la condicionada cae a 0.384 — bajo el
    # umbral de continuación 0.393 — y la mano foldea.
    # Reproducido por ejecución a 2,000 sims, semilla 777.
    return spot(["Ts", "9s", "Kc", "8d", "3h"],
                ["Ks", "Qs", "7s", "4h", "2d"], 1000.0, 500.0, 4)


def ints(cards):
    return [Card.new(c) for c in cards]


class TestSbRangeFineBlend(unittest.TestCase):
    def test_default_apagado_en_todo_el_alcance(self):
        self.assertEqual(Policy().sb_range_fine_blend, 0.0)
        self.assertEqual(Policy().sb_range_bet_mult, 0.0)
        self.assertEqual(Policy().sb_range_alpha, 0.0)
        for nombre, pol in list(PROFILES.items()) + list(GEARS.items()):
            self.assertEqual(
                pol.sb_range_fine_blend, 0.0,
                f"{nombre} trae la resolución fina encendida",
            )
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

    def test_identidad_gamma_cero_con_b6(self):
        for state in (
            spot_turn(), spot_river(), spot_flop(),
            spot_preflop(), spot_doble(), spot_color_medio(),
        ):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=B6)
            d_off = decide(
                state, num_simulations=SIMS, seed=SEED,
                policy=dataclasses.replace(B6, sb_range_fine_blend=0.0))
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

    def test_sin_alpha_gamma_no_corre(self):
        for state in (spot_turn(), spot_river(), spot_color_medio()):
            d_ref = decide(state, num_simulations=SIMS, seed=SEED,
                           policy=CERO)
            d_g = decide(state, num_simulations=SIMS, seed=SEED,
                         policy=SOLO_GAMMA)
            self.assertEqual(d_ref.action, d_g.action)
            self.assertEqual(d_ref.amount, d_g.amount)
            self.assertFalse(d_g.explanation["sb_range_applied"])

    def test_resolucion_dentro_de_clase(self):
        board = ints(["Ks", "Qs", "7s", "4h", "2d"])
        casos = {
            "nuts": ["As", "Js", "9c", "8d", "3h"],
            "medio": ["Ts", "9s", "9c", "8d", "3h"],
            "debil": ["6s", "5s", "9c", "8d", "3h"],
        }
        clase = {}
        fina = {}
        for nombre, hole in casos.items():
            h = ints(hole)
            clase[nombre] = _bettor_strengths(h, [board])[0]
            fina[nombre] = _bettor_strengths_fine(h, [board], 1.0)[0]
        # La de clase no distingue: 0.625 para los tres.
        self.assertEqual(clase["nuts"], 0.625)
        self.assertEqual(clase["nuts"], clase["medio"])
        self.assertEqual(clase["medio"], clase["debil"])
        # La fina ordena dentro de la clase y conserva el
        # centro: la mano media queda pegada a 0.625.
        self.assertGreater(fina["nuts"], fina["medio"])
        self.assertGreater(fina["medio"], fina["debil"])
        self.assertAlmostEqual(fina["nuts"], 0.710, places=2)
        self.assertAlmostEqual(fina["medio"], 0.640, places=2)
        self.assertAlmostEqual(fina["debil"], 0.631, places=2)
        # Dos pares: la de clase da 0.25 a ambos; la fina
        # separa los altos de los bajos.
        altos = _bettor_strengths_fine(
            ints(["Kh", "Qh", "9c", "8s", "3d"]), [board], 1.0)[0]
        bajos = _bettor_strengths_fine(
            ints(["7h", "4d", "9c", "8s", "3d"]), [board], 1.0)[0]
        self.assertAlmostEqual(altos, 0.289, places=2)
        self.assertAlmostEqual(bajos, 0.212, places=2)
        self.assertGreater(altos, 0.25)
        self.assertLess(bajos, 0.25)

    def test_river_convierte_raise_en_fold(self):
        state = spot_color_medio()
        d_b6 = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=B6)
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=FINA)
        self.assertEqual(d_b6.action.value, "RAISE")
        self.assertEqual(d_on.action.value, "FOLD")
        e = d_on.explanation
        self.assertTrue(e["sb_range_applied"])
        self.assertEqual(e["sb_range_fine_blend"], 1.0)
        self.assertLess(
            e["sb_range_conditioned_equity"],
            d_b6.explanation["sb_range_conditioned_equity"],
        )
        self.assertLess(
            e["sb_range_continue_equity"], e["continue_threshold"])

    def test_flop_no_aplica(self):
        state = spot_flop()
        d_on = decide(state, num_simulations=SIMS, seed=SEED,
                      policy=FINA)
        self.assertFalse(d_on.explanation["sb_range_applied"])


if __name__ == "__main__":
    unittest.main()
