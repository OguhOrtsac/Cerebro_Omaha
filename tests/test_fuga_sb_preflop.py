# -*- coding: utf-8 -*-
"""RESCATE DE LA CIEGA CHICA BARATA — la puerta de verificación
de la corrección F1 (orden del Ingeniero 2026-12-08;
docs/fuga_sb_preflop.md).

La fuga (informe de Nena, verificado por ejecución en
``docs/verificacion_freno_resubida.md``, corte D): BASE foldea
su ciega chica preflop por 5 fichas con equity 0.442–0.470
contra pot odds 0.25 — manos 797, 789, 799, 810, 812 de la
sesión de la mesa 23. La puerta que foldea es el PISO relativo
(1.02 − 0.08 de la SB = 0.94 ⇒ 0.47 absoluto heads-up), que no
mira el precio: la equity relativa 0.88–0.94 queda a un pelo
del piso y la mano muere aunque igualar cueste media ciega y
la equity supere el precio por ~0.20.

La corrección del informe, literal: si ``to_call <= 1 BB`` y
``equity > pot_odds + 0.10``, no foldear. Vive detrás de
``Policy.preflop_sb_cheap_complete`` (False por defecto =
identidad exacta) y SOLO convierte en CALL el fold preflop de
la SB en board sencillo.

Reconstrucción de los 5 spots (declarada, como en la batería
del freno): el spot de decisión es EXACTO de la base en los
cinco — mesa 23, ciegas 5/10, bote 15, por igualar 5, pot odds
0.25, un rival (la acción llegó foldeada a la SB: cuota justa
1/2 en el detalle grabado), posición SB, última acción «post»,
0 por actuar, marcha BASE (C2_BASE). Las CARTAS:

- 789 y 797: el asiento SB era un compañero y sus cartas NO
  quedaron grabadas (la deuda de captura de socios: 0/366).
  Mano representativa declarada, elegida para reproducir la
  equity registrada a 2,000 sims (789: 0.464 contra 0.465
  grabada; 797: 0.469 contra 0.470).
- 799, 810 y 812: el asiento SB era el asiento 1 y sus cartas
  SÍ quedaron grabadas — pero re-medidas en este arnés su
  equity es 0.468–0.519 según el presupuesto de sims: a 300
  sims (el presupuesto en vivo) la 799 foldea (0.463) y las
  otras dos ya igualan; la equity GRABADA de la decisión
  (0.448 / 0.448 / 0.442, el número sobre el que el cerebro
  decidió en vivo) es la cantidad que la regla mira, así que
  el spot se reconstruye con una mano sustituta declarada
  cuya equity reproducida a 2,000 sims coincide con la
  grabada (799: 0.450; 810: 0.448; 812: 0.440). Las cartas
  reales y su re-medición completa están en el documento.

Controles: equity bajo el umbral del rescate (mismo spot con
bote corto: pot odds 0.385 y la equity ya no supera precio +
borde) sigue FOLD; ``to_call`` > 1 BB sigue FOLD; el mismo
spot fuera de la ciega (CO) sigue FOLD; y una SB que ya
igualaba por las puertas de siempre iguala igual, sin que el
rescate dispare. Más la identidad global: con el interruptor
en False (el default de Policy y de todas las marchas) cada
spot decide bit a bit como la marcha sin tocar.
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
BASE = GEARS["C2_BASE"]


def con_rescate(policy: Policy) -> Policy:
    return dataclasses.replace(policy, preflop_sb_cheap_complete=True)


def decidir(state, policy):
    return decide(state, num_simulations=SIMS, seed=0, policy=policy)


# --------------------------------------------------------------- spots

def spot_sb(cartas, **kw) -> DecisionState:
    """El spot del corte D: SB preflop, ciegas 5/10, bote 15,
    por igualar 5 (media ciega), un rival, sin nadie por actuar."""
    datos = dict(
        hand=cartas,
        boards=[],
        num_opponents=1,
        pot=15.0,
        to_call=5.0,
        hero_stack=1000.0,
        hero_committed=5.0,
        big_blind=10.0,
        position="SB",
        hero_last_action="post",
        still_to_act=0,
    )
    datos.update(kw)
    return DecisionState(**datos)


# Mano registrada -> (cartas del spot reconstruido, equity
# grabada de la decisión en vivo).
SPOTS_CORTE_D = {
    # Compañero: cartas no grabadas; representativa declarada.
    789: (["Ts", "9s", "8c", "7d", "2h"], 0.465),
    # Compañero: cartas no grabadas; representativa declarada.
    797: (["Js", "Ts", "7c", "7h", "2d"], 0.470),
    # Reales 9c Qh 7s 7d 3h (re-medida 0.463–0.482); sustituta
    # a la equity grabada.
    799: (["Ts", "7h", "6d", "4c", "3s"], 0.448),
    # Reales Kc 2h Qd 8h 5d (re-medida 0.501–0.523); sustituta.
    810: (["Qs", "8h", "6s", "4d", "4c"], 0.448),
    # Reales 8s 8h Ks Qs 7c (re-medida 0.510–0.570); sustituta.
    812: (["Js", "8c", "5d", "5h", "2s"], 0.442),
}


class TestRescateCiegaChica(unittest.TestCase):
    def test_las_cinco_del_corte_d_pasan_de_fold_a_call(self):
        for mano, (cartas, eq_grabada) in SPOTS_CORTE_D.items():
            with self.subTest(mano=mano):
                state = spot_sb(cartas)
                sin = decidir(state, BASE)
                self.assertEqual(
                    sin.action, Action.FOLD,
                    f"mano {mano}: sin la corrección debía foldear "
                    f"(equity reproducida "
                    f"{sin.explanation['adjusted_equity']:.3f} contra "
                    f"grabada {eq_grabada})",
                )
                self.assertAlmostEqual(
                    sin.explanation["adjusted_equity"], eq_grabada,
                    delta=0.03,
                    msg=f"mano {mano}: la equity reproducida debe "
                        f"vivir en la banda grabada del corte D",
                )
                con = decidir(state, con_rescate(BASE))
                self.assertEqual(
                    con.action, Action.CALL,
                    f"mano {mano}: con la corrección debía igualar",
                )
                self.assertEqual(con.amount, 5.0)
                self.assertTrue(
                    con.explanation["preflop_sb_cheap_complete"]["fired"]
                )

    def test_equity_bajo_el_umbral_del_rescate_sigue_fold(self):
        # El spot de la 810 con bote corto: pot odds 0.385 y la
        # equity (0.448) ya NO supera precio + borde (0.485):
        # el rescate no dispara y el fold de siempre manda.
        state = spot_sb(["Qs", "8h", "6s", "4d", "4c"], pot=8.0)
        con = decidir(state, con_rescate(BASE))
        self.assertEqual(con.action, Action.FOLD)
        self.assertNotIn("preflop_sb_cheap_complete", con.explanation)

    def test_por_igualar_mayor_de_una_ciega_sigue_fold(self):
        # La misma mano de la 810, pero igualar cuesta 15
        # (1.5 BB) con el bote en 45 (mismas pot odds 0.25):
        # el precio relativo es el mismo y la equity cubre el
        # borde, pero el tope de ciegas del rescate manda.
        state = spot_sb(["Qs", "8h", "6s", "4d", "4c"], pot=45.0,
                        to_call=15.0)
        con = decidir(state, con_rescate(BASE))
        self.assertEqual(con.action, Action.FOLD)
        self.assertNotIn("preflop_sb_cheap_complete", con.explanation)

    def test_fuera_de_la_ciega_sin_cambio(self):
        # El mismo spot con posición CO: la corrección es de la
        # ciega chica y no toca ninguna otra posición.
        state = spot_sb(["Qs", "8h", "6s", "4d", "4c"], position="CO")
        sin = decidir(state, BASE)
        con = decidir(state, con_rescate(BASE))
        self.assertEqual(sin.action, Action.FOLD)
        self.assertEqual(con.action, Action.FOLD)
        self.assertNotIn("preflop_sb_cheap_complete", con.explanation)

    def test_la_que_ya_igualaba_no_cambia_ni_dispara(self):
        # Las cartas reales de la 812 (equity re-medida ~0.51):
        # la SB ya igualaba por las puertas de siempre; con la
        # corrección iguala igual y el rescate no dispara.
        state = spot_sb(["8s", "8h", "Ks", "Qs", "7c"])
        sin = decidir(state, BASE)
        con = decidir(state, con_rescate(BASE))
        self.assertEqual(sin.action, Action.CALL)
        self.assertEqual(con.action, sin.action)
        self.assertEqual(con.amount, sin.amount)
        self.assertNotIn("preflop_sb_cheap_complete", con.explanation)

    def test_default_apagado_en_policy_y_marchas(self):
        self.assertFalse(Policy().preflop_sb_cheap_complete)
        for nombre, gear in GEARS.items():
            with self.subTest(marcha=nombre):
                self.assertFalse(gear.preflop_sb_cheap_complete)

    def test_interruptor_apagado_es_identidad_en_los_spots(self):
        apagado = dataclasses.replace(BASE, preflop_sb_cheap_complete=False)
        estados = [spot_sb(c) for c, _ in SPOTS_CORTE_D.values()]
        estados.append(spot_sb(["Qs", "8h", "6s", "4d", "4c"], pot=8.0))
        estados.append(spot_sb(["Qs", "8h", "6s", "4d", "4c"],
                                pot=45.0, to_call=15.0))
        estados.append(spot_sb(["Qs", "8h", "6s", "4d", "4c"],
                               position="CO"))
        estados.append(spot_sb(["8s", "8h", "Ks", "Qs", "7c"]))
        for state in estados:
            with self.subTest(hand=list(state.hand),
                              position=state.position,
                              to_call=state.to_call):
                a = decidir(state, BASE)
                b = decidir(state, apagado)
                self.assertEqual(a.action, b.action)
                self.assertEqual(a.amount, b.amount)
                self.assertNotIn("preflop_sb_cheap_complete", b.explanation)


if __name__ == "__main__":
    unittest.main()
