"""Heads-up: el botón ES la ciega chica y habla primero preflop.

Regla TDA/WSOP (Hugo, 2026-12-04, mesa 21): con solo DOS
jugadores, el botón pone la ciega chica, actúa PRIMERO antes
del flop y ÚLTIMO en las calles siguientes. La ciega grande
actúa segunda preflop y primera después.

Antes, ``begin_hand`` ponía el turno preflop en «el primer
asiento tras el botón» siempre: en heads-up eso le daba el
turno a la ciega grande, justo al revés — el grande recibía
consejo cuando no le tocaba y el botón no lo recibía cuando
sí le tocaba (mesa 21: jugador3, ciega grande, recibió un
RAISE cuando le tocaba al botón).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plo6_engine.table_session import TableSession  # noqa: E402


def _tabla(num_seats, asientos):
    return {
        "id": 1,
        "num_seats": num_seats,
        "variant": "PLO5",
        "formato": "cash",
        "sb": 1.0,
        "bb": 2.0,
        "button": 1,
        "seats": [
            {"seat": s, "kind": k, "name": f"J{s}", "stack_bb": 50.0}
            for s, k in asientos
        ],
    }


class TestHeadsUpBotonPrimero(unittest.TestCase):
    def test_heads_up_preflop_turno_es_el_boton(self):
        # Dos jugadores: botón (1) y ciega grande (2). Preflop
        # habla primero el botón, que es la chica.
        tabla = _tabla(2, [(1, "yo"), (2, "rival")])
        ses = TableSession(tabla)
        ses.begin_hand(button=1, boards=[[]],
                       dealt=[1, 2])
        self.assertEqual(ses.turn_seat, 1)
        # Postflop se invierte: actúa primero la ciega grande.
        ses.next_street()
        self.assertEqual(ses.turn_seat, 2)

    def test_heads_up_boton_en_el_2_tambien(self):
        # El botón alterna: si el botón es el 2, preflop habla
        # el 2 y postflop el 1.
        tabla = _tabla(2, [(1, "rival"), (2, "yo")])
        ses = TableSession(tabla)
        ses.begin_hand(button=2, boards=[[]],
                       dealt=[1, 2])
        self.assertEqual(ses.turn_seat, 2)
        ses.next_street()
        self.assertEqual(ses.turn_seat, 1)

    def test_tres_jugadores_sin_cambio(self):
        # Con más de dos, el turno preflop sigue siendo el
        # primer asiento tras el botón (comportamiento de
        # siempre; el enchufe lo corrige con el tráfico).
        tabla = _tabla(6, [(1, "yo"), (2, "rival"), (3, "rival")])
        ses = TableSession(tabla)
        ses.begin_hand(button=1, boards=[[]],
                       dealt=[1, 2, 3])
        self.assertEqual(ses.turn_seat, 2)


if __name__ == "__main__":
    unittest.main()
