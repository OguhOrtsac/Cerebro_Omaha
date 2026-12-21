# -*- coding: utf-8 -*-
"""SEGUIDA POR FAMILIAS — el apareo consejo↔acción real de la
columna ``seguida`` (segundo arreglo del informe 2026-12-08).

El consejo del cerebro nombra RAISE a toda subida; en la mesa
la misma jugada sin apuesta previa se registra como BET. La
comparación literal marcaba esos consejos como NO seguidos
(verificación: 112 decisiones mal marcadas en la base viva).
El apareo ahora compara por familia: bet ≡ raise.

No se reescribe historia: las filas ya grabadas quedan como
están; el mapeo aplica a las marcas nuevas.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from hand_recorder import HandRecorder, _HandTrack, _familia_accion  # noqa: E402


class TestFamiliaAccion(unittest.TestCase):
    def test_bet_y_raise_son_la_misma_familia(self):
        self.assertEqual(_familia_accion("raise"), _familia_accion("bet"))
        self.assertEqual(_familia_accion("RAISE"), _familia_accion("Bet"))

    def test_las_demas_acciones_son_su_propia_familia(self):
        for tipo in ("call", "fold", "check", "post"):
            self.assertEqual(_familia_accion(tipo), tipo)
        self.assertNotEqual(
            _familia_accion("call"), _familia_accion("raise"))
        self.assertNotEqual(
            _familia_accion("fold"), _familia_accion("bet"))


class TestMarcarDecision(unittest.TestCase):
    def _recorder_con_decision(self, tipo_consejo: str) -> HandRecorder:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rec = HandRecorder(str(Path(tmp.name) / "manos.sqlite"))
        self.addCleanup(rec.close)
        rec._conn.execute(
            "INSERT INTO manos (registrada_en, table_id, bb, equipo, "
            "parcial, cerrada) VALUES ('2026-12-08', 1, 10.0, 1, 0, "
            "'abierta')")
        mano_id = rec._conn.execute(
            "SELECT last_insert_rowid()").fetchone()[0]
        rec._conn.execute(
            "INSERT INTO decisiones (mano_id, seat, calle, tipo) "
            "VALUES (?, 1, 'flop', ?)", (mano_id, tipo_consejo))
        rec._conn.commit()
        self._mano_id = mano_id
        return rec

    def _marcar(self, rec: HandRecorder, tipo_real: str):
        hand = _HandTrack()
        hand.mano_id = self._mano_id
        hand.street = "flop"
        rec._marcar_decision(hand, 1, tipo_real)
        return rec._conn.execute(
            "SELECT seguida, accion_real FROM decisiones "
            "WHERE mano_id = ?", (self._mano_id,)).fetchone()

    def test_consejo_raise_real_bet_cuenta_seguido(self):
        rec = self._recorder_con_decision("raise")
        seguida, accion_real = self._marcar(rec, "bet")
        self.assertEqual(seguida, 1)
        self.assertEqual(accion_real, "bet")  # la real se guarda tal cual

    def test_consejo_bet_real_raise_cuenta_seguido(self):
        rec = self._recorder_con_decision("bet")
        seguida, _ = self._marcar(rec, "raise")
        self.assertEqual(seguida, 1)

    def test_consejo_raise_real_call_no_seguido(self):
        rec = self._recorder_con_decision("raise")
        seguida, _ = self._marcar(rec, "call")
        self.assertEqual(seguida, 0)

    def test_consejo_fold_real_bet_no_seguido(self):
        rec = self._recorder_con_decision("fold")
        seguida, _ = self._marcar(rec, "bet")
        self.assertEqual(seguida, 0)

    def test_consejo_check_real_check_seguido(self):
        rec = self._recorder_con_decision("check")
        seguida, _ = self._marcar(rec, "check")
        self.assertEqual(seguida, 1)


if __name__ == "__main__":
    unittest.main()
