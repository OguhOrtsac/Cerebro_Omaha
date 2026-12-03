"""Bug FOLD cuando CHECK es gratis (2026-12-03, mesa 6 PLO5, en vivo).

El héroe es la ciega grande (pagó 0.14), nadie ha subido, y el consejo
decía FOLD. Debe decir CHECK: con to_call == 0, foldear nunca es
correcto (pasar es gratis).

La mano exacta (foto 2 de Hugo, 12:51 CST): mesa 6 PLO5, blinds
0.07/0.14 (2/4 en fichas del tráfico), pozo 0.21 (SB 2 + BB 4),
héroe QQJ72 en la ciega grande, nadie sube, turno del héroe.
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
    """El elenco de una mesa de ``n`` asientos, héroe en ``heroe``."""
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": float(stack)}
            for s in range(1, n + 1)]


class TestFoldCuandoCheckEsGratis(unittest.TestCase):
    """Héroe ciega grande, nadie sube, turno del héroe: CHECK, no FOLD."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa diag PLO5", "PLO5", big_blind=4.0, num_seats=6,
            huella="101")["id"]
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
        event = {"session": "ses-diag", "seq": seq,
                 "source_screen": "jugador1", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _mano_bb_nadie_sube(self, cartas_heroe):
        """Preflop: botón 5, SB 6, BB héroe (1). Nadie sube.

        SB postea 2, BB postea 4, UTG iguala 4, 3/4/5 foldean, SB
        completa 2. Turno del héroe (BB) con to_call == 0.
        """
        self._aplicar(self._ev(1, type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               seats=asientos(6, heroe=1)))
        self._aplicar(self._ev(2, type="hand_start", hand_id="h-diag",
                               button=5, hand_kind="normal"))
        self._aplicar(self._ev(3, type="hero_cards", seat=1,
                               cards=list(cartas_heroe)))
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

    def test_heroe_bb_nadie_sube_aconseja_check_no_fold(self):
        """La mano exacta de la foto 2: QQJ72 en la BB, nadie sube.

        Con to_call == 0 el consejo NUNCA es FOLD (guarda dura).
        Con esta mano fuerte (QQJ72, equity ~0.47) el motor apuesta
        por valor (RAISE), que también es correcto: lo prohibido es
        FOLD, no apostar.
        """
        self._mano_bb_nadie_sube(["Qh", "Qc", "Js", "7c", "2c"])
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        hero = next(s for s in snap["seats"] if s["seat"] == 1)
        print("\nDIAG snapshot: turn_seat=%s pot_total=%s current_bet=%s"
              % (snap["turn_seat"], snap["pot_total"],
                 snap["current_bet"]))
        print("DIAG héroe: street_bet=%s stack=%s to_call=%s limits=%s"
              % (hero["street_bet"], hero["stack"], hero["to_call"],
                 hero["limits"]))
        consejo = self._feed.advice(self.table_id)
        print("DIAG consejo: %s" % (consejo.get("decision"),))
        self.assertTrue(consejo.get("available"), consejo)
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(hero["to_call"], 0, hero)
        decision = consejo.get("decision") or {}
        self.assertNotEqual(decision.get("action"), "FOLD",
                            "con to_call==0 el consejo nunca es FOLD: %s"
                            % (consejo,))
        self.assertIn(decision.get("action"), ("CHECK", "RAISE"),
                      consejo)

    def test_mano_debil_bb_nadie_sube_aconseja_check_no_fold(self):
        """La mano exacta de la foto 1: Jd Ts Td 6h 3c en la BB.

        Mano débil con to_call == 0: el consejo nunca es FOLD.
        (Su equity ~0.39 supera el umbral de apuesta por valor, así
        que el motor también apuesta aquí; lo prohibido es FOLD.)
        """
        self._mano_bb_nadie_sube(["Jd", "Ts", "Td", "6h", "3c"])
        consejo = self._feed.advice(self.table_id)
        print("\nDIAG consejo mano débil: %s" % (consejo.get("decision"),))
        self.assertTrue(consejo.get("available"), consejo)
        decision = consejo.get("decision") or {}
        self.assertNotEqual(decision.get("action"), "FOLD",
                            "con to_call==0 el consejo nunca es FOLD: %s"
                            % (consejo,))
        self.assertIn(decision.get("action"), ("CHECK", "RAISE"),
                      consejo)


if __name__ == "__main__":
    unittest.main()
