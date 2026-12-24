# -*- coding: utf-8 -*-
"""GUARDA DEL GRABADOR — ``hand_end`` como string (2026-12-23).

Bug de la sesión en vivo del 2026-12-23: en la caja, 8 manos de la
mesa 27 quedaron «abandonadas» (cáscara: sin cartas ni neto del
héroe) y cada una coincidió con un ``AttributeError: 'str' object
has no attribute 'items'`` en ``registro_errores``. La causa, en
``hand_recorder._on_hand_end``: ``detail["hand_end"]`` a veces llega
como string (JSON sin decodificar) y el ``.items()`` sobre los
premios reventaba, cayendo el cierre ANTES de escribir cartas y
neto del héroe.

La guarda (espejo de la de ``shown_cards`` en la misma función):
dict se usa tal cual; string se intenta decodificar con
``json.loads`` y se usa solo si resulta dict; cualquier otra cosa
se trata como {} y la mano se cierra con premios vacíos antes que
caerse.

Estas pruebas alimentan la ruta pública (``observe``) con el cierre
en cada forma y verifican que NO lanza y que la mano SÍ se cierra
con sus asientos escritos.
"""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from hand_recorder import HandRecorder  # noqa: E402

DESCRIPTOR = {"variant": "PLO5", "boards": 1, "format": "cash",
              "sb": 5.0, "bb": 10.0}
HERO_CARDS = ["As", "Kd", "7h", "3d", "5c"]


def _payload(detail=None, seats_stack=None):
    """El payload «aplicado» que el hub le pasa al grabador."""
    seats = []
    for seat, stack in (seats_stack or {}).items():
        seats.append({"seat": seat, "kind": "x", "stack": stack})
    return {"ok": True, "applied": True, "detail": detail or {},
            "state": {"hand": {"seats": seats}}}


class _Mesa:
    """Guía una mesa de 3 por el grabador con eventos del contrato."""

    def __init__(self, rec: HandRecorder, table=7):
        self.rec = rec
        self.table = table

    def snapshot(self):
        seats = [
            {"seat": 1, "kind": "yo", "name": "Heroe", "stack": 1000.0},
            {"seat": 2, "kind": "rival", "name": "RivalUno",
             "stack": 1000.0},
            {"seat": 3, "kind": "rival", "name": "RivalDos",
             "stack": 1000.0},
        ]
        self.rec.observe(self.table, {
            "type": "snapshot", "session": "gua-1", "seats": seats,
            "hand": None,
        }, _payload({"descriptor": dict(DESCRIPTOR)}))

    def hand_start(self, hand_id="gua-H1"):
        self.rec.observe(self.table, {
            "type": "hand_start", "session": "gua-1",
            "hand_id": hand_id, "button": 1,
        }, _payload({}, {1: 1000.0, 2: 1000.0, 3: 1000.0}))

    def hero_cards(self):
        self.rec.observe(self.table, {
            "type": "hero_cards", "cards": list(HERO_CARDS),
        }, _payload())

    def action(self, seat, tipo, amount):
        self.rec.observe(self.table, {
            "type": "action", "seat": seat, "action": tipo,
            "amount": amount,
        }, _payload({"amount": amount}))

    def hand_end_con_detail(self, detail):
        self.rec.observe(self.table, {
            "type": "hand_end", "winners": [1],
        }, _payload(detail, {1: 1030.0, 2: 970.0, 3: 1000.0}))


class TestGuardaHandEndString(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "hands.sqlite")
        self.rec = HandRecorder(self.db)
        self.mesa = _Mesa(self.rec)

    def tearDown(self):
        self.rec.close()
        self.tmp.cleanup()

    def _q(self, sql, params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def _mano_jugada(self):
        """Mano abierta con el héroe aportando 30 de un bote de 60."""
        self.mesa.snapshot()
        self.mesa.hand_start()
        self.mesa.hero_cards()
        self.mesa.action(2, "bet", 30.0)
        self.mesa.action(1, "call", 30.0)

    def _assert_mano_cerrada(self):
        mano = self._q("SELECT cerrada, premios_json FROM manos")[0]
        self.assertEqual(mano["cerrada"], "hand_end")
        self.assertEqual(self.rec.hands_closed, 1)
        return mano

    def test_hand_end_string_json_valido_cierra_con_premios(self):
        self._mano_jugada()
        self.mesa.hand_end_con_detail(
            {"hand_end": '{"1": 60.0}', "total": 60.0})
        mano = self._assert_mano_cerrada()
        self.assertEqual(json.loads(mano["premios_json"]),
                         {"1": 60.0})
        asiento = self._q(
            "SELECT premio, neto FROM mano_asientos "
            "WHERE seat = 1")[0]
        self.assertEqual(asiento["premio"], 60.0)
        self.assertEqual(asiento["neto"], 30.0)

    def test_hand_end_string_no_json_cierra_con_premios_vacios(self):
        self._mano_jugada()
        self.mesa.hand_end_con_detail(
            {"hand_end": "premios sin decodificar", "total": 60.0})
        mano = self._assert_mano_cerrada()
        self.assertEqual(json.loads(mano["premios_json"]), {})
        asiento = self._q(
            "SELECT premio, neto FROM mano_asientos "
            "WHERE seat = 1")[0]
        self.assertEqual(asiento["premio"], 0.0)
        self.assertEqual(asiento["neto"], -30.0)

    def test_hand_end_string_json_no_dict_cierra_vacio(self):
        self._mano_jugada()
        self.mesa.hand_end_con_detail(
            {"hand_end": "[1, 2]", "total": 60.0})
        mano = self._assert_mano_cerrada()
        self.assertEqual(json.loads(mano["premios_json"]), {})

    def test_hand_end_dict_sigue_igual_que_antes(self):
        self._mano_jugada()
        self.mesa.hand_end_con_detail(
            {"hand_end": {"1": 60.0}, "total": 60.0})
        mano = self._assert_mano_cerrada()
        self.assertEqual(json.loads(mano["premios_json"]),
                         {"1": 60.0})


if __name__ == "__main__":
    unittest.main()
