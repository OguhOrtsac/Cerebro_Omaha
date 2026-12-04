"""Turno atorado: tras desviarse del consejo, el cerebro deja de
aconsejar en la siguiente mano (2026-12-04).

Vivo 2026-12-04 ~13:23 CST, mesa 12 (torneo PLO5, jugador1):
- Mano 679: el cerebro aconsejó CHECK con una subida a 12,000 en
  el flop. Hugo apostó por su cuenta (pagó la subida). La mano
  cerró (hand_end, ganador asiento 6, bote 900000).
- Mano 689 (id 503, abierta): el cerebro SÍ tiene las cartas del
  héroe (asiento 6: 9c 4h Ts Ah 7h) y SÍ tiene el board (flop 7d
  2d 3h), pero NO ha mandado ningún consejo. Bitácora 19:23:15–
  19:23:53: ASIENTO_INVALIDO asiento 2 y FUERA_DE_TURNO repetido
  («Actúa el asiento 3 y el evento trae al 4» / «...trae al 6»).
  El turno está atorado en el asiento 3 y los eventos del héroe
  (asiento 6) se rechazan.
- La desviación de Hugo no rompió nada por sí sola, pero expuso
  la fragilidad: el cerebro ya venía desincronizado (perdió la
  subida) y al actuar distinto el estado divergió más y el turno
  se atoró. El cerebro tiene que aguantar que el héroe juegue
  distinto al consejo sin dejar de aconsejar en la siguiente mano.

Arreglo: la acción del HÉROE es la verdad — en el juego real
solo puede actuar en su turno. Si el héroe pasa es que no hay
nada que igualar (la apuesta vigente está rancia) y si iguala
es que sí hay algo que igualar (la apuesta vigente está corta).
Cuando su acción llegaría como FUERA_DE_TURNO por el estado
rancio, se resincroniza la apuesta vigente a lo que su acción
prueba y se acepta, en vez de quedarse atorado. Un rival fuera
de turno sigue rechazándose como siempre.

Prueba: mano 1, el consejo es CHECK y el héroe apuesta (se
desvía); la mano cierra normal. Mano 2, una subida real se
pierde (el turno se queda atorado) y el héroe iguala; antes:
FUERA_DE_TURNO, sin consejo y turno atorado; después: la
igualada se acepta, la apuesta vigente se resincroniza y el
consejo vuelve en el flop.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402

CARTAS_1 = ["2h", "Tc", "Th", "Jh", "5c"]
CARTAS_2 = ["9c", "4h", "Ts", "Ah", "7h"]
HAND_1 = "261204000007-15129937-0000679-8"
HAND_2 = "261204000007-15129937-0000689-8"


def elenco():
    stacks = {1: 17308000.0, 3: 7013800.0, 4: 5421000.0,
              5: 7460000.0, 6: 14593400.0}
    return [{"seat": s,
             "kind": "yo" if s == 6 else "rival",
             "name": "Triniux" if s == 6 else "seat%d" % s,
             "stack": float(stacks[s])}
            for s in (1, 3, 4, 5, 6)]


class TestTurnoAtoradoHeroe(unittest.TestCase):
    """El héroe se desvía en una mano; en la siguiente el turno
    se atora y su acción lo resincroniza."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 12 diag torneo", "PLO5", big_blind=240000.0,
            num_seats=6, huella="15129937")["id"]
        store.close()

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        def set_variant(tid, variant):
            s = TableStore(self.tables_path)
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        def seat_one(tid, seat, kind, name, stack):
            s = TableStore(self.tables_path)
            try:
                s.seat_player(int(tid), int(seat), str(kind),
                              str(name), stack_bb=float(stack))
            finally:
                s.close()

        try:
            self._feed = FeedHub(
                get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant, seat_one=seat_one,
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=GearStore(config_path=None))
        except TypeError:
            self._feed = FeedHub(
                get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant,
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=GearStore(config_path=None))
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-689", "seq": self._seq,
                 "source_screen": "jugador1", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _estado(self):
        return self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()

    def _consejo(self, payload):
        consejo = payload.get("advice")
        if consejo is None or not consejo.get("available"):
            return None
        decision = consejo.get("decision") or {}
        return decision.get("action"), decision.get("amount"), consejo

    def test_desviacion_y_turno_atorado_consejo_vuelve(self):
        """El héroe apuesta contra el consejo en la mano 1; en
        la mano 2 su igualada resincroniza el turno y el consejo
        vuelve en el flop."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="torneo",
                               sb=120000.0, bb=240000.0,
                               display_factor=0.01,
                               seats=elenco()))
        # ---- Mano 1: el consejo es CHECK y el héroe apuesta.
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_1,
                               button=4))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=list(CARTAS_1)))
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=120000.0))
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=240000.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=240000.0))
        self._aplicar(self._ev(type="action", seat=3, action="call",
                               amount=240000.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        p = self._aplicar(self._ev(type="action", seat=5,
                                   action="call", amount=120000.0))
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 6, snap)
        consejo = self._consejo(p)
        self.assertIsNotNone(consejo, "la mano 1 debe dar consejo")
        accion, _, _ = consejo
        self.assertEqual(accion, "CHECK",
                         "la mano 1 aconseja CHECK (sin apuesta "
                         "enfrente); el héroe se desvía y apuesta")
        # El héroe se desvía: apuesta 500000 (el consejo era CHECK).
        p = self._aplicar(self._ev(type="action", seat=6,
                                   action="bet", amount=500000.0))
        self._aplicar(self._ev(type="action", seat=1, action="fold"))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="hand_end", hand_id=HAND_1,
                               winners=[6]))
        # ---- Mano 2: subida real perdida, turno atorado.
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_2,
                               button=4))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=list(CARTAS_2)))
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=120000.0))
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=240000.0))
        # En la mesa real el asiento 1 sube a 600000, pero ese
        # evento se pierde: el cerebro cree que no hay subida
        # (to_call del héroe 0) y el turno se queda en el 1.
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(snap["current_bet"], 240000.0, snap)
        # El héroe iguala 360000 (600000 - 240000 de su ciega):
        # sin el arreglo es FUERA_DE_TURNO (call sin nada que
        # igualar, turno en el 1); con el arreglo se acepta y la
        # apuesta vigente se resincroniza a 600000.
        p = self._aplicar(self._ev(type="action", seat=6,
                                   action="call", amount=360000.0))
        snap = self._estado()
        self.assertEqual(snap["current_bet"], 600000.0, snap)
        hero = next(s for s in snap["seats"] if s["seat"] == 6)
        self.assertEqual(hero["hand_bet"], 600000.0, hero)
        # Flop 7d 2d 3h; el asiento 5 pasa y le toca al héroe:
        # el consejo vuelve (cartas y board presentes).
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["7d", "2d", "3h"]))
        p = self._aplicar(self._ev(type="action", seat=5,
                                   action="check"))
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 6, snap)
        consejo = self._consejo(p)
        print("\nDIAG 689: current_bet=%s consejo=%s"
              % (snap["current_bet"], consejo))
        self.assertIsNotNone(
            consejo,
            "tras la desviación y el turno atorado, el consejo "
            "debe volver en el flop de la mano 2")


if __name__ == "__main__":
    unittest.main()
