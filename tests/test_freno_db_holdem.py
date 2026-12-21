"""FRENO ANTE RESUBIDA en doble board y en Hold'em (2026-12-08,
Cuadrilla C; docs/freno_db_holdem.md).

El tope duro del informe de Nena §4 adaptado a los dos frentes
que la Cuadrilla A (board sencillo) no cubre:

- DOBLE BOARD (``brain.decide`` con perillas ``db_reraised_brake_*``):
  «traer lo mejor» se define POR BOARD con el grado de nuts
  efectivo. Spots DB-1..DB-9: medio board donado, scoop pleno,
  medio asegurado sobre la cuota, el «830» de doble board,
  all-in rival, proyecto real barato, y los controles (sin
  resubida, preflop, identidad con el freno apagado).
- HOLD'EM (``holdem_brain.decide_holdem`` con perillas
  ``brake_*`` y la memoria de resubida nueva del estado):
  «lo mejor» = grado NUTS de la escalera Hold'em
  (``holdem_nut_grade``); outs fuertes = color/escalera
  (``holdem_strong_outs``). Spots HE-1..HE-9: el patrón del
  informe (par bajo el board pareado), la royal, el proyecto
  de color barato, sin proyecto / gutshot, all-in, el full
  bueno en river, y los controles.

En TODOS los spots el «antes» es la decisión con el freno
APAGADO (el comportamiento actual, bit a bit) y el «después»
la misma Policy con el freno ARMADO. Las equities se fijan
con semilla y simulaciones bastantes para que los márgenes
de cada spot sean anchos (declarados en cada test).
"""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine import Action, DecisionState, decide  # noqa: E402
from plo6_engine.cards import InvalidCardError  # noqa: E402
from plo6_engine.db_brains import CEREBRO_1  # noqa: E402
from plo6_engine.db_brains import CEREBRO_2 as _CEREBRO_2_REG  # noqa: E402

# 2026-12-13: el CEREBRO_2 registrado adoptó el freno GENERAL
# ante resubida (adopción en la marcha BASE, Fase 5). Esta
# batería aísla el freno de DOBLE BOARD, así que su base es la
# foto registrada con el freno general explícitamente apagado
# (tal como estaba la foto cuando la batería se escribió).
CEREBRO_2 = replace(_CEREBRO_2_REG, reraised_brake=False)
from plo6_engine.holdem_brain import (  # noqa: E402
    HoldemDecisionState,
    HoldemPolicy,
    decide_holdem,
    holdem_nut_grade,
    holdem_strong_outs,
)

# Memoria de resubida: el héroe subió y un rival le resubió.
MEM = dict(
    hero_last_action="raise",
    raises_since_hero_action=1,
    raises_faced_street=2,
    raises_faced_hand=4,
)

C1_ON = replace(CEREBRO_1, db_reraised_brake=True)
C2_ON = replace(CEREBRO_2, db_reraised_brake=True)

SIMS = 3000
SEED = 11


def db_decide(policy, sims=SIMS, **kw):
    kw.setdefault("num_opponents", 1)
    kw.setdefault("hero_stack", 500.0)
    return decide(
        DecisionState(**kw), policy=policy,
        num_simulations=sims, seed=SEED,
    )


class TestFrenoDobleBoard(unittest.TestCase):
    def test_db1_medio_board_donado_no_resube(self):
        """Nuts en un board, el otro donado (equity 0.35 < cuota
        justa 0.50): la base RESUBE; con el freno cae a CALL."""
        kw = dict(
            hand=["Ah", "Qh", "8d", "6d", "3s", "2c"],
            boards=(
                ["Kh", "7h", "2h", "5c", "Td"],
                ["Qs", "9d", "8c", "6s", "4d"],
            ),
            pot=260.0, to_call=120.0, **MEM,
        )
        antes = db_decide(CEREBRO_1, **kw)
        despues = db_decide(C1_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.CALL)
        self.assertEqual(despues.amount, 120.0)
        brake = despues.explanation["db_reraised_brake"]
        self.assertEqual(brake["best_boards"], 1)
        self.assertEqual(brake["verdict"], "CAP")
        self.assertNotIn("db_reraised_brake", antes.explanation)

    def test_db2_scoop_pleno_el_freno_no_ata(self):
        """Nuts en AMBOS boards (scoop asegurado): el freno no
        ata y la subida queda intacta."""
        kw = dict(
            hand=["Ah", "Qh", "Kc", "Kd", "9s", "9h"],
            boards=(
                ["Kh", "7h", "2h", "5c", "3d"],
                ["Ks", "9d", "9c", "4s", "4d"],
            ),
            pot=200.0, to_call=60.0, **MEM,
        )
        antes = db_decide(CEREBRO_2, **kw)
        despues = db_decide(C2_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.RAISE)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("db_reraised_brake", despues.explanation)

    def test_db3_medio_asegurado_sobre_la_cuota_no_ata(self):
        """Nuts en un board y el otro SOBRE la cuota justa
        (0.55 >= 0.50): medio bote asegurado sin donar el otro;
        el freno no ata."""
        kw = dict(
            hand=["Ah", "Qh", "Jc", "8d", "6s", "3c"],
            boards=(
                ["Kh", "7h", "2h", "5c", "Td"],
                ["Qs", "9d", "4s", "8h", "2d"],
            ),
            pot=200.0, to_call=150.0, **MEM,
        )
        antes = db_decide(CEREBRO_2, **kw)
        despues = db_decide(C2_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.RAISE)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("db_reraised_brake", despues.explanation)

    def test_db4_river_sin_mejor_mano_equity_alta_foldea(self):
        """El «830» de doble board: river, equity combinada 0.91
        contra aleatorias pero SIN las nuts en ningún board
        (NO_NUTS / SEGUNDA_NUTS). La base resube; el freno
        foldea: en river no hay carta que ver."""
        kw = dict(
            hand=["Qh", "Jh", "Qc", "Jc", "9s", "9h"],
            boards=(
                ["Kh", "7h", "2h", "5c", "3d"],
                ["Qd", "Jd", "8s", "3s", "5h"],
            ),
            pot=300.0, to_call=100.0, **MEM,
        )
        antes = db_decide(CEREBRO_1, **kw)
        despues = db_decide(C1_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.FOLD)
        brake = despues.explanation["db_reraised_brake"]
        self.assertEqual(brake["best_boards"], 0)
        self.assertEqual(brake["verdict"], "FOLD")

    def test_db5_allin_rival_sin_mejor_mano_foldea(self):
        """El mismo river de DB-4 pero el rival va all-in
        (to_call = todo el stack): la base iguala sus 500; el
        freno foldea — all-in rival sin traer lo mejor."""
        kw = dict(
            hand=["Qh", "Jh", "Qc", "Jc", "9s", "9h"],
            boards=(
                ["Kh", "7h", "2h", "5c", "3d"],
                ["Qd", "Jd", "8s", "3s", "5h"],
            ),
            pot=400.0, to_call=500.0, hero_stack=500.0, **MEM,
        )
        antes = db_decide(CEREBRO_1, **kw)
        despues = db_decide(C1_ON, **kw)
        self.assertEqual(antes.action, Action.CALL)
        self.assertEqual(antes.amount, 500.0)
        self.assertEqual(despues.action, Action.FOLD)
        self.assertTrue(despues.explanation["db_reraised_brake"]["all_in_faced"])

    def test_db6_proyecto_real_barato_solo_paga(self):
        """Flop sin la mejor mano en ningún board pero con
        proyecto real (12 outs fuertes) y precio barato: la
        base resube; el freno lo deja en CALL — pagar para ver
        la carta, nunca resubir."""
        kw = dict(
            hand=["Ah", "Qh", "Jc", "Tc", "9s", "8h"],
            boards=(["Kh", "7h", "2c"], ["Qd", "Jd", "3s"]),
            pot=120.0, to_call=25.0, **MEM,
        )
        antes = db_decide(CEREBRO_2, sims=2000, **kw)
        despues = db_decide(C2_ON, sims=2000, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.CALL)
        self.assertEqual(despues.amount, 25.0)
        brake = despues.explanation["db_reraised_brake"]
        self.assertEqual(brake["verdict"], "CAP")
        self.assertGreaterEqual(brake["strong_outs"], 8)

    def test_db7_control_sin_resubida_sin_cambio(self):
        """El spot de DB-6 SIN memoria de resubida: el freno
        armado no dispara y la decisión es la de la base."""
        kw = dict(
            hand=["Ah", "Qh", "Jc", "Tc", "9s", "8h"],
            boards=(["Kh", "7h", "2c"], ["Qd", "Jd", "3s"]),
            pot=120.0, to_call=25.0,
        )
        antes = db_decide(CEREBRO_1, **kw)
        despues = db_decide(C1_ON, **kw)
        self.assertEqual(despues.action, antes.action)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("db_reraised_brake", despues.explanation)

    def test_db8_preflop_fuera_del_alcance(self):
        """Preflop el freno no ata (alcance declarado: no hay
        board, no hay grado de nuts; la guerra preflop la
        gobiernan las puertas relativas de siempre)."""
        kw = dict(
            hand=["As", "Ad", "Ks", "Kd", "Qs", "Qd"],
            boards=([], []),
            pot=60.0, to_call=40.0, hero_stack=460.0,
            num_opponents=3, **MEM,
        )
        antes = db_decide(CEREBRO_1, **kw)
        despues = db_decide(C1_ON, **kw)
        self.assertEqual(despues.action, antes.action)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("db_reraised_brake", despues.explanation)

    def test_db9_identidad_freno_apagado(self):
        """Con la perilla en False no hay clave del freno en la
        explicación y la razón no lo menciona (la identidad
        completa contra el main base se prueba en la corrida
        diferencial asentada en docs/freno_db_holdem.md)."""
        kw = dict(
            hand=["Qh", "Jh", "Qc", "Jc", "9s", "9h"],
            boards=(
                ["Kh", "7h", "2h", "5c", "3d"],
                ["Qd", "Jd", "8s", "3s", "5h"],
            ),
            pot=300.0, to_call=100.0, **MEM,
        )
        d = db_decide(CEREBRO_1, **kw)
        self.assertNotIn("db_reraised_brake", d.explanation)
        self.assertNotIn("FRENO", d.explanation["reason"])


HE_ON = replace(HoldemPolicy(), holdem_reraised_brake=True)
HE_MEM = dict(
    hero_last_action="raise",
    raises_since_hero_action=1,
    raises_faced_street=2,
    raises_faced_hand=3,
)


def he_decide(policy, **kw):
    kw.setdefault("num_opponents", 1)
    kw.setdefault("hero_stack", 500.0)
    return decide_holdem(
        HoldemDecisionState(**kw), policy=policy,
        num_simulations=4000, seed=SEED,
    )


class TestFrenoHoldem(unittest.TestCase):
    def test_he1_patron_del_informe_par_bajo_board_pareado(self):
        """EL patrón del informe: board pareado A-A-7 y el héroe
        con par de dieces (dos pares, Ases y dieces). Contra
        manos aleatorias su equity es 0.81 y la base RESUBE;
        contra el rango que resube pierde contra cualquier As
        y cualquier par mayor — grado NO_NUTS, 0 outs: el
        freno FOLDEA."""
        kw = dict(
            hand=["Th", "Td"], board=["As", "Ad", "7c"],
            pot=100.0, to_call=30.0, hero_stack=400.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.FOLD)
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["grade"], "NO_NUTS")
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["verdict"], "FOLD")

    def test_he2_royal_en_river_el_freno_no_ata(self):
        """Con la mejor mano posible (escalera real) el freno
        no ata: la resubida queda intacta."""
        kw = dict(
            hand=["As", "Ks"], board=["Qs", "Js", "Ts", "2c", "3d"],
            pot=200.0, to_call=80.0, hero_stack=600.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.RAISE)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("holdem_reraised_brake", despues.explanation)

    def test_he3_proyecto_de_color_barato_solo_paga(self):
        """Proyecto de color de 9 outs a precio barato en flop:
        la base resube; el freno lo deja en CALL."""
        kw = dict(
            hand=["Qh", "Jh"], board=["Kh", "7h", "2c"],
            pot=120.0, to_call=25.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.CALL)
        self.assertEqual(despues.amount, 25.0)
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["verdict"], "CAP")
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["strong_outs"], 9)

    def test_he4_sin_proyecto_real_foldea(self):
        """Turn sin proyecto de color/escalera (0 outs fuertes)
        pagando un precio que la puerta normal sí cubre: la
        base iguala; el freno foldea — no hay carta que ver."""
        kw = dict(
            hand=["Qd", "Jd"], board=["Ts", "7c", "3h", "2d"],
            pot=90.0, to_call=30.0, hero_stack=400.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.CALL)
        self.assertEqual(despues.action, Action.FOLD)
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["strong_outs"], 0)

    def test_he5_allin_rival_sin_lo_mejor_foldea(self):
        """El spot de HE-1 con el rival all-in (to_call = todo
        el stack): la base iguala sus 400 con equity 0.81
        contra aleatorias; el freno foldea."""
        kw = dict(
            hand=["Th", "Td"], board=["As", "Ad", "7c"],
            pot=500.0, to_call=400.0, hero_stack=400.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.CALL)
        self.assertEqual(antes.amount, 400.0)
        self.assertEqual(despues.action, Action.FOLD)

    def test_he6_control_sin_resubida_sin_cambio(self):
        """El spot de HE-3 sin memoria: el freno armado no
        dispara (no hubo resubida) y la decisión es la base."""
        kw = dict(
            hand=["Qh", "Jh"], board=["Kh", "7h", "2c"],
            pot=120.0, to_call=25.0,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(despues.action, antes.action)
        self.assertEqual(despues.amount, antes.amount)
        self.assertNotIn("holdem_reraised_brake", despues.explanation)

    def test_he7_river_full_bueno_no_mejor_foldea(self):
        """El «829» de Hold'em: river con full de sietes sobre
        board A-A-7-7 — full bueno pero NO el mejor (cualquier
        As hace full de ases). Equity 0.89 contra aleatorias y
        la base resube; el freno foldea."""
        kw = dict(
            hand=["7h", "2c"], board=["As", "Ad", "7c", "7d", "2s"],
            pot=300.0, to_call=120.0, hero_stack=800.0, **HE_MEM,
        )
        antes = he_decide(HoldemPolicy(), **kw)
        despues = he_decide(HE_ON, **kw)
        self.assertEqual(antes.action, Action.RAISE)
        self.assertEqual(despues.action, Action.FOLD)
        self.assertEqual(despues.explanation["holdem_reraised_brake"]["verdict"], "FOLD")

    def test_he8_identidad_y_validacion_de_memoria(self):
        """Sin perilla no hay claves del freno; y la memoria
        inválida truena como en Omaha (acción desconocida y
        conteo de mano menor que el de la calle)."""
        kw = dict(
            hand=["Th", "Td"], board=["As", "Ad", "7c"],
            pot=100.0, to_call=30.0, hero_stack=400.0, **HE_MEM,
        )
        d = he_decide(HoldemPolicy(), **kw)
        self.assertNotIn("holdem_reraised_brake", d.explanation)
        self.assertNotIn("FRENO", d.explanation["reason"])
        with self.assertRaises(InvalidCardError):
            he_decide(
                HE_ON, hand=["Th", "Td"], board=["As", "Ad", "7c"],
                pot=100.0, to_call=30.0, hero_stack=400.0,
                hero_last_action="inventada",
            )
        with self.assertRaises(InvalidCardError):
            he_decide(
                HE_ON, hand=["Th", "Td"], board=["As", "Ad", "7c"],
                pot=100.0, to_call=30.0, hero_stack=400.0,
                raises_faced_street=3, raises_faced_hand=2,
            )

    def test_he9_grado_y_outs_unidades(self):
        """Las dos piezas nuevas, medidas a mano: la royal es
        NUTS con 0 escalones encima; los dieces en A-A-7 son
        NO_NUTS; el proyecto de color tiene 9 outs; en river
        no hay outs que contar."""
        royal = holdem_nut_grade(["As", "Ks"], ["Qs", "Js", "Ts", "2c", "3d"])
        self.assertEqual(royal.grade, "NUTS")
        self.assertEqual(royal.rungs_above, 0)
        dieces = holdem_nut_grade(["Th", "Td"], ["As", "Ad", "7c"])
        self.assertEqual(dieces.grade, "NO_NUTS")
        self.assertGreaterEqual(dieces.rungs_above, 2)
        self.assertEqual(
            holdem_strong_outs(["Qh", "Jh"], ["Kh", "7h", "2c"]), 9)
        self.assertEqual(
            holdem_strong_outs(["Qh", "Jh"], ["Kh", "7h", "2c", "5d", "6s"]),
            0,
        )
        # Gutshot puro a la rueda: A-5 sobre 9-8-3-2 solo
        # completa con un 4 (4 outs < 8: no es proyecto real).
        self.assertEqual(
            holdem_strong_outs(["Ad", "5d"], ["9s", "8c", "3h", "2d"]), 4)


if __name__ == "__main__":
    unittest.main()
