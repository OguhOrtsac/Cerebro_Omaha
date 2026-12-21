"""PUERTA SNG DE AUTOPSIA (banco de autopsia de torneo,
2026-12-14; docs/banco_autopsia_torneo_resultado.md).

La candidata: margen extra de equity (perilla
``sng_call_gate_extra_margin`` de ``HoldemPolicy``, default
0.0) exigido en ``puerta_icm_holdem`` a los CALL en burbuja o
caros (to_call >= 0.25 * pot) — los spots donde la autopsia de
la liga de torneo midió la pérdida de los perfiles T. NO es el
freno de torneo (descartado, z −3.67): no se toca ni se revive.

Se prueba:
- la perilla nace en 0.0 en la clase y en los tres perfiles
  vivos, con el freno de torneo apagado y F2 en 0.20;
- identidad: margen 0.0 explícito == no pasar el parámetro,
  bit a bit (acción, monto e info) en seis spots;
- la puerta dispara solo donde fue declarada: burbuja o call
  caro, fuera de desesperación, solo sobre CALL.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_icm  # noqa: E402
from plo6_engine.holdem_brain import HOLDEM_PROFILES, HoldemPolicy  # noqa: E402
from plo6_engine.tournament_brain import TournamentContext  # noqa: E402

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


def _puerta(*, margen=None, **kw):
    args = dict(
        action=kw.get("action", "CALL"),
        amount=kw.get("amount", 300.0),
        ex=_ex(equity=kw.get("equity", 0.30),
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
        args["sng_call_extra_margin"] = margen
    return feed_icm.puerta_icm_holdem(**args)


class TestPerilla(unittest.TestCase):
    def test_default_cero_en_clase_y_perfiles(self):
        self.assertEqual(HoldemPolicy().sng_call_gate_extra_margin, 0.0)
        for nombre, perfil in HOLDEM_PROFILES.items():
            self.assertEqual(perfil.sng_call_gate_extra_margin, 0.0, nombre)
            # El freno de torneo sigue DESCARTADO y F2 adoptado.
            self.assertFalse(perfil.holdem_reraised_brake, nombre)
            self.assertEqual(perfil.stack_commit_equity_discount, 0.20, nombre)


class TestIdentidad(unittest.TestCase):
    SPOTS = [
        dict(),  # burbuja + caro, equity en la banda
        dict(equity=0.40),  # burbuja + caro, equity sobrada
        dict(players=6, to_call=100.0, call_amount=100.0,
             amount=100.0, pot_odds=0.10, equity=0.15),  # ni burbuja ni caro
        dict(players=6),  # caro fuera de burbuja
        dict(hero_chips=350.0, hero_behind=250.0, to_call=100.0,
             call_amount=100.0, amount=100.0, pot=300.0),  # desesperación
        dict(action="RAISE", amount=900.0),  # raise en burbuja
    ]

    def test_margen_cero_es_identidad_bit_a_bit(self):
        for spot in self.SPOTS:
            with self.subTest(spot=spot):
                sin = _puerta(**spot)
                con = _puerta(margen=0.0, **spot)
                self.assertEqual(sin, con)


class TestPuerta(unittest.TestCase):
    def test_burbuja_caro_equity_en_banda_foldea(self):
        action, amount, info = _puerta(margen=MARGEN)
        self.assertEqual((action, amount), ("FOLD", 0.0))
        self.assertTrue(info["sng_call_gate"]["bubble"])
        self.assertTrue(
            any(a.startswith("autopsia torneo") for a in info["adjustments"]),
            info)

    def test_burbuja_caro_equity_sobrada_queda_call(self):
        action, amount, _ = _puerta(margen=MARGEN, equity=0.40)
        self.assertEqual((action, amount), ("CALL", 300.0))

    def test_sin_proteccion_no_dispara(self):
        # Ni burbuja (6 jugadores) ni caro (100 < 0.25 * 900):
        # equity 0.15 < 0.10 + 0.10 y aun así el CALL queda.
        action, _, info = _puerta(
            margen=MARGEN, players=6, to_call=100.0,
            call_amount=100.0, amount=100.0, pot_odds=0.10,
            equity=0.15)
        self.assertEqual(action, "CALL")
        self.assertNotIn("sng_call_gate", info)

    def test_caro_fuera_de_burbuja_si_dispara(self):
        action, _, info = _puerta(margen=MARGEN, players=6)
        self.assertEqual(action, "FOLD")
        self.assertFalse(info["sng_call_gate"]["bubble"])
        self.assertTrue(info["sng_call_gate"]["expensive"])

    def test_desesperacion_no_dispara(self):
        action, amount, info = _puerta(
            margen=MARGEN, hero_chips=350.0, hero_behind=250.0,
            to_call=100.0, call_amount=100.0, amount=100.0, pot=300.0)
        self.assertEqual((action, amount), ("CALL", 100.0))
        self.assertNotIn("sng_call_gate", info)

    def test_raise_no_se_toca(self):
        action, amount, info = _puerta(margen=MARGEN, action="RAISE",
                                       amount=900.0)
        self.assertEqual((action, amount), ("RAISE", 900.0))
        self.assertNotIn("sng_call_gate", info)


if __name__ == "__main__":
    unittest.main()
