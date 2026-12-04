"""Turno atorado por un RIVAL: el cerebro deja de aconsejar porque
las acciones del rival se rechazan en cadena como FUERA_DE_TURNO
(2026-12-04).

Vivo 2026-12-04 ~17:41 CST, mesa 20 (PLO5 cash, los tres
jugando): el turno se queda atorado en el asiento 1 y las
acciones del asiento 3 llegan rechazadas como FUERA_DE_TURNO
(«Actúa el asiento 1 y el evento trae al 3»), en cadena, así
que el consejo deja de fluir para todos. El arreglo del héroe
(mesa 12 mano 689) solo resincronizaba la acción del HÉROE; la
de un rival fuera de turno seguía rechazándose («su acción no
es autoridad de turno»).

Arreglo: el tráfico vivo manda para CUALQUIER asiento. Si un
rival pasa es que no hay nada que igualar (la apuesta vigente
está rancia) y si iguala es que sí hay algo que igualar (la
apuesta vigente está corta). Su acción resincroniza la apuesta
vigente y el turno, y se acepta, en vez de quedarse atorado.

Prueba: una subida real se pierde (el turno se queda atorado
en el 1 y la apuesta vigente queda corta); el rival del asiento
3 iguala la subida perdida. Antes: FUERA_DE_TURNO, turno
atorado, sin consejo. Después: la igualada se acepta, la
apuesta vigente se resincroniza y el turno avanza.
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

CARTAS_HEROE = ["Ah", "Kd", "Qc", "Jh", "Ts"]
HAND_1 = "261204000007-15178296-0000001-1"


def elenco():
    return [{"seat": 1, "kind": "rival", "name": "V1",
             "stack": 1000.0},
            {"seat": 2, "kind": "yo", "name": "Triniux",
             "stack": 1000.0},
            {"seat": 3, "kind": "rival", "name": "V2",
             "stack": 1000.0}]


class TestTurnoAtoradoRival(unittest.TestCase):
    """Una subida real se pierde; la igualada del RIVAL
    resincroniza el turno y el consejo vuelve."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 20 diag cash", "PLO5", big_blind=10.0,
            num_seats=5, huella="15178296")["id"]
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
        event = {"session": "ses-20", "seq": self._seq,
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

    def test_subida_perdida_igualada_del_rival_resincroniza(self):
        """El turno se queda en el 1 con la apuesta vigente
        corta; la igualada del rival (asiento 3) se acepta y la
        apuesta vigente se resincroniza."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash",
                               sb=5.0, bb=10.0,
                               display_factor=0.035,
                               seats=elenco()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_1,
                               button=1))
        self._aplicar(self._ev(type="hero_cards", seat=2,
                               cards=list(CARTAS_HEROE)))
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=5.0))
        self._aplicar(self._ev(type="action", seat=3, action="post",
                               amount=10.0))
        # En la mesa real el asiento 1 sube a 40 y el héroe
        # (asiento 2) iguala 35, pero esos dos eventos se
        # pierden: el cerebro cree que no hay subida (la
        # apuesta vigente sigue en 10) y el turno se queda
        # en el 1.
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(snap["current_bet"], 10.0, snap)
        # El rival del asiento 3 iguala 30 (40 - 10 de su
        # ciega): sin el arreglo es FUERA_DE_TURNO (call sin
        # nada que igualar, turno en el 1, en cadena); con el
        # arreglo se acepta y la apuesta vigente se
        # resincroniza a 40.
        p = self._aplicar(self._ev(type="action", seat=3,
                                   action="call", amount=30.0))
        snap = self._estado()
        self.assertEqual(snap["current_bet"], 40.0, snap)
        rival = next(s for s in snap["seats"] if s["seat"] == 3)
        self.assertEqual(rival["hand_bet"], 40.0, rival)
        # La igualada se aceptó y el turno avanzó al siguiente
        # que falta por actuar (el asiento 1, cuya subida se
        # perdió y el cerebro cree que no ha actuado).
        self.assertEqual(snap["turn_seat"], 1, snap)
        # La mano sigue: el turno avanza y el héroe vuelve a
        # tener consejo cuando le toca (el flop llega y el
        # asiento 1 pasa).
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["7d", "2d", "3h"]))
        p = self._aplicar(self._ev(type="action", seat=1,
                                   action="check"))
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 2, snap)


if __name__ == "__main__":
    unittest.main()
