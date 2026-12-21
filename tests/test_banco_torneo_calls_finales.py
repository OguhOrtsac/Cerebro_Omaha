"""PUERTA SNG DE CALLS FINALES (banco de torneo de calls
finales, 2026-12-15; docs/banco_torneo_calls_finales_
resultado.md).

La candidata: margen extra de equity (perilla hermana
``sng_final_call_extra_margin`` de ``HoldemPolicy``, default
0.0) exigido en ``puerta_icm_holdem`` SOLO a los CALL
marcados finales (cierran la acción: (A) dejan all-in al
héroe, (B) todos los rivales vivos están all-in, o (C)
river sin rival con fichas que pueda actuar tras el héroe).
Sin rama de burbuja y sin condición de precio — la puerta
anterior (burbuja + caros) firmó EN CONTRA por su rama de
burbuja (pooled z −3.63) y esta variante aísla el
corte que sí mejoró. NO es el freno de torneo (descartado):
no se toca ni se revive.

Se prueba:
- la perilla nace en 0.0 en la clase y en los tres perfiles
  vivos (también la anterior), con el freno de torneo
  apagado y F2 en 0.20;
- identidad: margen 0.0 explícito (con y sin bandera de
  call final) == no pasar los parámetros, bit a bit;
- la puerta dispara solo en call final: ni burbuja sin
  cierre, ni call caro sin cierre, ni call barato sin
  cierre la activan; con cierre dispara a cualquier precio;
- la bandera ``es_call_final`` del corredor cubre (A), (B)
  y (C) y no marca cierres falsos.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import feed_icm  # noqa: E402
from plo6_engine.holdem_brain import HOLDEM_PROFILES, HoldemPolicy  # noqa: E402
from plo6_engine.tournament_brain import TournamentContext  # noqa: E402
from run_torneo_calls_finales import es_call_final  # noqa: E402

MARGEN = 0.10


def _ex(*, street="flop", equity=0.30, pot_odds=0.25):
    return {
        "street": street,
        "equity": equity,
        "adjusted_equity": equity,
        "pot_odds": pot_odds,
        "continue_threshold": pot_odds + 0.03,
        "relative_equity": None,
    }


def _ctx(*, hero_chips=3000.0, players=3, places=2):
    return TournamentContext(
        players_remaining=players,
        places_paid=places,
        prizes_buyins=(3.9, 2.1),
        hero_stack_chips=hero_chips,
        opponent_stacks_chips=(2000.0,) * max(players - 1, 1),
        big_blind_chips=100.0,
    )


def _puerta(*, margen=None, call_final=None, vieja=None, **kw):
    args = dict(
        action=kw.get("action", "CALL"),
        amount=kw.get("amount", 300.0),
        ex=_ex(street=kw.get("street", "flop"),
               equity=kw.get("equity", 0.30),
               pot_odds=kw.get("pot_odds", 0.25)),
        to_call=kw.get("to_call", 300.0),
        call_amount=kw.get("call_amount", 300.0),
        max_additional=2900.0,
        hero_behind=kw.get("hero_behind", 2900.0),
        hero_contrib=100.0,
        pot=kw.get("pot", 900.0),
        tctx=_ctx(hero_chips=kw.get("hero_chips", 3000.0),
                  players=kw.get("players", 3),
                  places=kw.get("places", 2)),
    )
    if margen is not None:
        args["sng_final_call_extra_margin"] = margen
    if call_final is not None:
        args["call_final"] = call_final
    if vieja is not None:
        args["sng_call_extra_margin"] = vieja
    return feed_icm.puerta_icm_holdem(**args)


class TestPerilla(unittest.TestCase):
    def test_default_cero_en_clase_y_perfiles(self):
        self.assertEqual(HoldemPolicy().sng_final_call_extra_margin, 0.0)
        self.assertEqual(HoldemPolicy().sng_call_gate_extra_margin, 0.0)
        for nombre, perfil in HOLDEM_PROFILES.items():
            self.assertEqual(perfil.sng_final_call_extra_margin, 0.0, nombre)
            self.assertEqual(perfil.sng_call_gate_extra_margin, 0.0, nombre)
            # El freno de torneo sigue DESCARTADO y F2 adoptado.
            self.assertFalse(perfil.holdem_reraised_brake, nombre)
            self.assertEqual(perfil.stack_commit_equity_discount, 0.20, nombre)


class TestIdentidad(unittest.TestCase):
    SPOTS = [
        dict(),  # burbuja + caro
        dict(call_final=True),  # burbuja + caro + final
        dict(equity=0.40, call_final=True),  # final, equity sobrada
        dict(players=6, to_call=100.0, call_amount=100.0,
             amount=100.0, pot_odds=0.10, equity=0.15,
             call_final=True),  # final sin burbuja ni caro
        dict(hero_chips=350.0, hero_behind=250.0, to_call=100.0,
             call_amount=100.0, amount=100.0, pot=300.0,
             call_final=True),  # desesperación + final
        dict(action="RAISE", amount=900.0, call_final=True),  # raise
    ]

    def test_margen_cero_es_identidad_bit_a_bit(self):
        for spot in self.SPOTS:
            with self.subTest(spot=spot):
                sin = _puerta(**spot)
                con = _puerta(margen=0.0, **spot)
                self.assertEqual(sin, con)


class TestPuertaFinal(unittest.TestCase):
    def test_final_equity_en_banda_foldea(self):
        action, amount, info = _puerta(margen=MARGEN, call_final=True)
        self.assertEqual((action, amount), ("FOLD", 0.0))
        self.assertIn("sng_final_call_gate", info)
        self.assertTrue(
            any(a.startswith("autopsia torneo final")
                for a in info["adjustments"]),
            info)

    def test_final_equity_sobrada_queda_call(self):
        action, amount, _ = _puerta(margen=MARGEN, call_final=True,
                                    equity=0.40)
        self.assertEqual((action, amount), ("CALL", 300.0))

    def test_burbuja_caro_sin_cierre_no_dispara(self):
        # El spot que la puerta ANTERIOR foldeaba (burbuja +
        # caro, equity en banda) queda CALL si el call no
        # cierra la acción: la variante no tiene rama de
        # burbuja ni de precio.
        action, _, info = _puerta(margen=MARGEN, call_final=False)
        self.assertEqual(action, "CALL")
        self.assertNotIn("sng_final_call_gate", info)
        # Contraste: la puerta anterior sí lo foldea.
        action_vieja, _, _ = _puerta(vieja=MARGEN)
        self.assertEqual(action_vieja, "FOLD")

    def test_burbuja_con_cierre_si_dispara(self):
        # Burbuja + call final: cae por FINAL, no por burbuja.
        action, _, info = _puerta(margen=MARGEN, call_final=True,
                                  players=3)
        self.assertEqual(action, "FOLD")
        self.assertIn("sng_final_call_gate", info)

    def test_final_barato_sin_burbuja_si_dispara(self):
        # Sin condición de precio: call barato (100 sobre un
        # bote de 2000), fuera de burbuja, que cierra la
        # acción -> exige el margen igual.
        action, _, info = _puerta(
            margen=MARGEN, call_final=True, players=6,
            to_call=100.0, call_amount=100.0, amount=100.0,
            pot=2000.0, pot_odds=0.05, equity=0.10)
        self.assertEqual(action, "FOLD")
        self.assertIn("sng_final_call_gate", info)

    def test_desesperacion_no_dispara(self):
        action, amount, info = _puerta(
            margen=MARGEN, call_final=True, hero_chips=350.0,
            hero_behind=250.0, to_call=100.0, call_amount=100.0,
            amount=100.0, pot=300.0)
        self.assertEqual((action, amount), ("CALL", 100.0))
        self.assertNotIn("sng_final_call_gate", info)

    def test_raise_no_se_toca(self):
        action, amount, info = _puerta(margen=MARGEN, call_final=True,
                                       action="RAISE", amount=900.0)
        self.assertEqual((action, amount), ("RAISE", 900.0))
        self.assertNotIn("sng_final_call_gate", info)


class TestBanderaCallFinal(unittest.TestCase):
    BASE = dict(board_len=3, call_amount_chips=300.0,
                hero_behind_chips=2900.0,
                opp_behind_chips=(2000.0, 1500.0),
                pueden_actuar_tras_heroe=1)

    def test_caso_a_call_all_in_del_heroe(self):
        self.assertTrue(es_call_final(
            **{**self.BASE, "call_amount_chips": 2900.0}))

    def test_caso_b_todos_los_rivales_all_in(self):
        self.assertTrue(es_call_final(
            **{**self.BASE, "opp_behind_chips": (0.0, 0.0)}))

    def test_caso_c_river_sin_nadie_tras_el(self):
        self.assertTrue(es_call_final(
            **{**self.BASE, "board_len": 5,
               "pueden_actuar_tras_heroe": 0}))

    def test_flop_sin_cierre_no_es_final(self):
        # Nadie tras él en el flop NO basta: la mano sigue y
        # el héroe volverá a decidir en turn/river.
        self.assertFalse(es_call_final(
            **{**self.BASE, "pueden_actuar_tras_heroe": 0}))

    def test_river_con_rival_pendiente_no_es_final(self):
        self.assertFalse(es_call_final(
            **{**self.BASE, "board_len": 5}))

    def test_sin_rivales_vivos_no_es_final_por_b(self):
        self.assertFalse(es_call_final(
            **{**self.BASE, "opp_behind_chips": ()}))


if __name__ == "__main__":
    unittest.main()
