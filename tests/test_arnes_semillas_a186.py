"""A-186: el ruido de un banco pareado no cascada entre manos.

La prueba central no mira solo semillas sueltas: juega una mesa cash
completa donde el candidato cambia deliberadamente TODAS sus manos
BTN y los perfiles consumen azar en cada decisión. Con stacks
reiniciados, cada mano no-BTN debe salir idéntica en deltas de los
seis asientos, pagos y showdown. Un contador global o un RNG de
bloque rompe esta prueba en cuanto cambia el número de acciones.
"""

import sys
import unittest
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

from holdem_sng import SngEngine  # noqa: E402
from plo6_engine.brain import Action, Decision  # noqa: E402
from plo6_engine.ppl import PPLPlayer, PPLProfile, PPLTable  # noqa: E402
from plo6_engine.semillas import OrdinalesDecision, semilla_decision  # noqa: E402
from plo6_engine.table import NUM_SEATS, Table, _POSITION_NAMES  # noqa: E402


def _accion_aleatoria(rng: Random, to_call: float) -> Decision:
    sorteo = rng.random()
    if sorteo < 0.35:
        return Decision(Action.FOLD if to_call > 0 else Action.CHECK, 0.0, {})
    if sorteo < 0.75:
        return Decision(Action.CALL if to_call > 0 else Action.CHECK,
                        to_call, {})
    return Decision(Action.RAISE, to_call + 2.0, {})


class _PerfilQueConsumeAzar(PPLPlayer):
    def decide(self, state):
        # Varios sorteos por decisión: si el RNG fuera de bloque,
        # cambiar una mano desplazaría todas las siguientes.
        for _ in range(3):
            self.rng.random()
        return _accion_aleatoria(self.rng, state.to_call)


class _MesaControlada(Table):
    def __init__(self, *, candidato_btn: bool):
        super().__init__("PLO5", seed=1261003, check_invariants=True)
        self.candidato_btn = candidato_btn

    def _decide_for(self, ctx, seat, state, street_index):
        seed = self._decision_seed(ctx.hand_no, street_index, seat)
        posicion = _POSITION_NAMES[(seat - ctx.button) % NUM_SEATS]
        if self.candidato_btn and seat == 0 and posicion == "BTN":
            return Decision(
                Action.FOLD if state.to_call > 0 else Action.CHECK, 0.0, {})
        return _accion_aleatoria(Random(seed), state.to_call)


def _correr_cash(candidato_btn: bool, manos: int = 120):
    mesa = _MesaControlada(candidato_btn=candidato_btn)
    jugadores = {
        seat: _PerfilQueConsumeAzar(
            PPLProfile("controlado"), seed=1261003 * 10 + seat)
        for seat in range(1, NUM_SEATS)
    }
    banco = PPLTable(mesa, jugadores)
    salida = []
    for hand_no in range(manos):
        button = hand_no % NUM_SEATS
        outcome = banco.play_hand(button, hand_no)
        salida.append((
            _POSITION_NAMES[(0 - button) % NUM_SEATS],
            outcome.deltas_cents,
            outcome.payouts_cents,
            outcome.showdown,
        ))
    return salida


class TestArnesSemillasA186(unittest.TestCase):
    def test_ordinal_solo_avanza_en_su_spot(self):
        ordinals = OrdinalesDecision()
        self.assertEqual(ordinals.siguiente(4, 1, 0), 0)
        for seat in range(6):
            for _ in range(20):
                ordinals.siguiente(4, 2, seat)
                ordinals.siguiente(3, 1, seat)
        self.assertEqual(ordinals.siguiente(4, 1, 0), 1)
        semillas = {
            semilla_decision(99, mano, calle, asiento, ordinal,
                             dominio="prueba")
            for mano in range(20) for calle in range(4)
            for asiento in range(6) for ordinal in range(5)
        }
        self.assertEqual(len(semillas), 20 * 4 * 6 * 5)

    def test_cash_solo_btn_deja_identicas_todas_las_no_btn(self):
        base = _correr_cash(False)
        candidato = _correr_cash(True)
        distintas = [i for i, (a, b) in enumerate(zip(base, candidato))
                     if a != b]
        self.assertTrue(distintas, "el control debe cambiar alguna mano BTN")
        self.assertTrue(all(base[i][0] == "BTN" for i in distintas),
                        f"manos no-BTN contaminadas: {distintas}")
        self.assertEqual(
            [x for x in base if x[0] != "BTN"],
            [x for x in candidato if x[0] != "BTN"],
        )

    def test_misma_configuracion_identidad_exacta(self):
        self.assertEqual(_correr_cash(False, 60), _correr_cash(False, 60))

    def test_perfil_resembrado_sin_historia(self):
        usado = _PerfilQueConsumeAzar(PPLProfile("x"), seed=123)
        usado.new_hand(0, 3)
        for _ in range(500):
            usado.rng.random()
        usado.new_hand(17, 3)
        fresco = _PerfilQueConsumeAzar(PPLProfile("x"), seed=123)
        fresco.new_hand(17, 3)
        self.assertEqual([usado.rng.random() for _ in range(20)],
                         [fresco.rng.random() for _ in range(20)])

    def test_sng_persistente_semilla_sin_cascada_de_ruido(self):
        # En SNG una mano cambiada sí altera stacks/eliminados de las
        # siguientes (cascada legítima de estado); lo que no puede
        # cambiar por acciones previas es la semilla del mismo spot.
        def motor():
            return SngEngine(
                seed=2700001, hero_seat=1,
                brain_decider=lambda *args: Decision(Action.CHECK, 0.0, {}),
                ppl_players={},
            )

        usado = motor()
        for mano in range(5):
            usado.hand_no = mano
            usado._decision_ordinals.nueva_mano()
            for calle in range(4):
                for _ in range(30):
                    usado._decision_seed(1, calle)
        usado.hand_no = 5
        usado._decision_ordinals.nueva_mano()
        fresco = motor()
        fresco.hand_no = 5
        self.assertEqual(usado._decision_seed(1, 2),
                         fresco._decision_seed(1, 2))

    def test_no_vuelve_contador_global_de_decisiones(self):
        textos = []
        for carpeta in (ROOT / "src", ROOT / "benchmarks"):
            for ruta in carpeta.rglob("*.py"):
                textos.append(ruta.read_text(encoding="utf-8"))
        junto = "\n".join(textos)
        self.assertNotIn("_decision_seq", junto)
        self.assertNotIn("seed=self._seed + self._calls", junto)


if __name__ == "__main__":
    unittest.main()
