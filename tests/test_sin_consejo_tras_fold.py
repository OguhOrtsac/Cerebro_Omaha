"""Sin consejo tras foldear (2026-12-03, mesa 7 PLO6 doble board).

Vivo: el héroe (mikee007, A Q J 7 5 3) foldeó preflop y en el flop el
cerebro le aconsejó CALL 21.0 fichas (0.63 en pantalla), con el héroe
ya fuera de la mano. El log: FOLD 0.0 a las 19:05:32 y CALL 21.0 a las
19:06:09, para la misma mano. El cerebro no tenía freno de «héroe
fuera de la mano»: advice() solo comprobaba hand_active, turn_seat y
cartas, no hero_row["folded"].

El arreglo (feed_core.advice): si el héroe está foldeado en esta
mano, no hay consejo (available=False, nota «El héroe ya se retiró
en esta mano.»), antes de las ramas pozo_fold y HOLDEM.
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


def asientos(n, heroe=1, stack=2000.0):
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": float(stack)}
            for s in range(1, n + 1)]


class TestSinConsejoTrasFold(unittest.TestCase):
    """Héroe foldea preflop -> ningún consejo en esa mano."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa fold PLO5", "PLO5", big_blind=4.0, num_seats=6,
            huella="105")["id"]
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

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, seq, **extra):
        event = {"session": "ses-fold", "seq": seq,
                 "source_screen": "jugador1", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _sesion(self):
        return self._feed._get_session(
            self._feed._get_table(self.table_id))

    def test_heroe_foldea_preflop_sin_consejo_en_flop(self):
        """El héroe foldea preflop; en el flop no hay consejo.

        La mano: botón 5, SB 6, BB héroe (1). El héroe foldea
        preflop (su turno, tras igualar el BB). En el flop, aunque
        el turno volviera al héroe por desync (se fuerza el turno
        al héroe para simularlo, como en vivo), advice() no
        aconseja: el héroe ya se retiró.
        """
        self._aplicar(self._ev(1, type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               seats=asientos(6, heroe=1)))
        self._aplicar(self._ev(2, type="hand_start", hand_id="h-fold",
                               button=5, hand_kind="normal"))
        # La mano de la foto: A Q J 7 5 3 (en PLO5 se usan 5).
        self._aplicar(self._ev(3, type="hero_cards", seat=1,
                               cards=["As", "Qc", "Js", "7d", "5s"]))
        self._aplicar(self._ev(4, type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(5, type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(6, type="action", seat=2, action="raise",
                               amount=12.0))
        self._aplicar(self._ev(7, type="action", seat=3, action="fold"))
        self._aplicar(self._ev(8, type="action", seat=4, action="fold"))
        self._aplicar(self._ev(9, type="action", seat=5, action="fold"))
        self._aplicar(self._ev(10, type="action", seat=6, action="call",
                               amount=10.0))
        # El héroe foldea preflop (frente a la subida a 12).
        self._aplicar(self._ev(11, type="action", seat=1,
                               action="fold"))
        snap = self._sesion().snapshot()
        hero = next(s for s in snap["seats"] if s["seat"] == 1)
        self.assertTrue(hero["folded"], snap)
        # Flop: 2 y 6 siguen; el héroe ya está fuera.
        self._aplicar(self._ev(12, type="board", street="flop",
                               cards=["Qd", "Jh", "5c"]))
        # En vivo el turno volvió al héroe por desync y el cerebro
        # aconsejó CALL en el flop (dos pares en el flop). Se fuerza
        # el turno al héroe para simular ese desync: la guarda debe
        # frenar el consejo aunque el turno sea del héroe.
        self._sesion().turn_seat = 1
        consejo = self._feed.advice(self.table_id)
        print("\nDIAG consejo tras fold (turno forzado al héroe): %s"
              % (consejo,))
        self.assertFalse(consejo.get("available"), consejo)
        self.assertIn("retir", consejo.get("note", ""), consejo)
        self.assertIsNone(consejo.get("decision"), consejo)

    def test_heroe_foldea_preflop_el_turno_lo_salta(self):
        """En el flujo normal, tras el fold el turno salta al héroe.

        Sin forzar el turno: el héroe foldeó y el turno nunca vuelve
        a él, así que tampoco hay consejo para él en el flop.
        """
        self._aplicar(self._ev(1, type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               seats=asientos(6, heroe=1)))
        self._aplicar(self._ev(2, type="hand_start", hand_id="h-fold2",
                               button=5, hand_kind="normal"))
        self._aplicar(self._ev(3, type="hero_cards", seat=1,
                               cards=["As", "Qc", "Js", "7d", "5s"]))
        self._aplicar(self._ev(4, type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(5, type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(6, type="action", seat=2, action="call",
                               amount=4.0))
        self._aplicar(self._ev(7, type="action", seat=3, action="fold"))
        self._aplicar(self._ev(8, type="action", seat=4, action="fold"))
        self._aplicar(self._ev(9, type="action", seat=5, action="fold"))
        self._aplicar(self._ev(10, type="action", seat=6, action="call",
                               amount=2.0))
        self._aplicar(self._ev(11, type="action", seat=1,
                               action="fold"))
        self._aplicar(self._ev(12, type="board", street="flop",
                               cards=["Qd", "Jh", "5c"]))
        snap = self._sesion().snapshot()
        # El turno tras el flop es del asiento 6 (el héroe foldeó
        # y se le salta): no hay consejo para el héroe.
        self.assertNotEqual(snap["turn_seat"], 1, snap)
        consejo = self._feed.advice(self.table_id)
        self.assertFalse(consejo.get("available"), consejo)


if __name__ == "__main__":
    unittest.main()
