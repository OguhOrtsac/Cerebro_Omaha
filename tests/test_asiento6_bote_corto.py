"""Asiento 6 nuevo en cash: su subida se rechaza por el bote
corto (2026-12-04).

Vivo 2026-12-04 ~13:32 CST, mesa 13 (PLO5 cash, jugador3),
mano 52 (id 522, abierta): el consejo fluía hasta las 19:31:21
UTC (CHECK) y la mano 52 no recibió consejo. Héroe asiento 5,
cartas As 8h 7d 9h 3h (sí las tiene), botón en el asiento 1
(válido, no es el botón muerto de PR #28).
Bitácora 19:31:32–19:32:22: ASIENTO_INVALIDO asiento 6
(ocupados: [1, 2, 3, 4, 5]) repetido (seq 136, 138, 139) y
SUBIDA_ILEGAL repetido («Subir a 18.00 supera el máximo
pot-limit del spot (14.00): bote 6.00, por igualar 4.00» y
«Subir a 76.00 supera el máximo (12.00): bote 6.00, por
igualar 2.00»). El bote del cerebro está corto (6.00) frente
a las subidas reales (18/76): los eventos del asiento 6 se
rechazan y el bote no se actualiza, así que las subidas reales
se rechazan como SUBIDA_ILEGAL y la mano se traba entera.

Arreglo: la regla de roster ya es general (cualquier asiento
nuevo que actúa entra), pero su subida se rechazaba como
SUBIDA_ILEGAL porque el bote está corto. La admisión ES
evidencia de desync: se marca resync para que la subida se
acepte y el bote se reconstruya con ella.

Prueba: jugador nuevo se sienta en el 6 y sube por encima del
máximo del bote corto; antes: ASIENTO_INVALIDO + SUBIDA_ILEGAL
+ sin consejo; después: asiento aceptado, bote correcto,
consejo disponible.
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

CARTAS_HEROE = ["As", "8h", "7d", "9h", "3h"]
HAND_52 = "261204000007-15129937-0000052-8"


def elenco_sin_6():
    stacks = {1: 1000.0, 2: 1000.0, 3: 1000.0, 4: 1000.0, 5: 1000.0}
    return [{"seat": s,
             "kind": "yo" if s == 5 else "rival",
             "name": "jugador3" if s == 5 else "seat%d" % s,
             "stack": float(stacks[s])}
            for s in (1, 2, 3, 4, 5)]


class TestAsiento6BoteCorto(unittest.TestCase):
    """Jugador nuevo en el 6 sube por encima del bote corto:
    se acepta y el consejo vuelve."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 13 diag cash", "PLO5", big_blind=4.0,
            num_seats=6, huella="15136851")["id"]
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
        event = {"session": "ses-52", "seq": self._seq,
                 "source_screen": "jugador3", "table": self.table_id}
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

    def test_asiento6_sube_bote_corto_consejo_vuelve(self):
        """El asiento 6 nuevo sube a 30 (máximo del bote corto
        18): se acepta, el bote se reconstruye y el consejo
        vuelve para el héroe."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash",
                               sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=elenco_sin_6()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_52,
                               button=1))
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=list(CARTAS_HEROE)))
        # Preflop: SB 2 (asiento 2), BB 4 (asiento 3). Bote 6.
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=3, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=4.0))
        snap = self._estado()
        self.assertEqual(snap["pot_total"], 10.0, snap)
        # El turno SALTA el asiento 6 porque la sesión lo tiene
        # vacío (va al 1, el botón): por eso el 6 actúa «fuera de
        # turno» y la admisión + resync lo aceptan.
        self.assertEqual(snap["turn_seat"], 1, snap)
        # El asiento 6 (NUEVO, no está en el roster) sube a 30:
        # el máximo pot-limit del bote corto es 18 (10 + 4 + 4),
        # así que sin el arreglo es SUBIDA_ILEGAL (tras
        # ASIENTO_INVALIDO). Con el arreglo se admite y se acepta.
        p = self._aplicar(self._ev(type="action", seat=6,
                                   action="raise", amount=30.0))
        snap = self._estado()
        self.assertEqual(snap["pot_total"], 40.0, snap)
        self.assertEqual(snap["current_bet"], 30.0, snap)
        asientos = {s["seat"] for s in snap["seats"]
                    if s["kind"] != "empty"}
        self.assertIn(6, asientos, snap)
        # La mano sigue: 1 foldea, 2 foldea, 3 foldea → turno
        # del héroe (5), por igualar 26. Consejo disponible,
        # nunca CHECK (hay apuesta que igualar).
        self._aplicar(self._ev(type="action", seat=1, action="fold"))
        self._aplicar(self._ev(type="action", seat=2, action="fold"))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 5, snap)
        hero = next(s for s in snap["seats"] if s["seat"] == 5)
        self.assertEqual(hero["to_call"], 26.0, hero)
        consejo = self._feed.advice(self.table_id)
        print("\nDIAG 52: pot=%s to_call=%s consejo=%s"
              % (snap["pot_total"], hero["to_call"],
                 consejo.get("decision") if consejo.get("available")
                 else consejo))
        self.assertTrue(consejo.get("available"),
                        "con el asiento 6 admitido y el bote "
                        "reconstruido, el consejo debe volver")
        accion = consejo["decision"]["action"]
        self.assertNotEqual(
            accion, "CHECK",
            "hay 26 por igualar: el consejo NUNCA es CHECK")


if __name__ == "__main__":
    unittest.main()
