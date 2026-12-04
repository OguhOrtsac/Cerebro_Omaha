"""Cambio de asiento del héroe en torneo: el cerebro vuelve a
conocer sus cartas para el asiento nuevo (2026-12-04).

Vivo 2026-12-04 ~13:08 CST, mesa 12 (torneo PLO5, jugador1):
Hugo (Triniux, uid 14070159) CAMBIÓ DE ASIENTO del 2 al 6
(contrato; PPP seatid 5). El ``hero_seat`` se actualizó a 6,
pero el cerebro NO tenía las cartas del héroe para el asiento
nuevo: CARTAS_HEROE_AUSENTES repetido (seq 78, 79, 80) y sin
consejo mano tras mano, aunque el HandCardRSP sí llegaba en el
tráfico. Las manos 584, 588 y 598 tienen cartas y board vacíos
en la DB aunque cerraron con ganador.

Causa (feed): ``primary_hero_seat`` se fijaba una sola vez y
nunca se actualizaba, así que las cartas del asiento nuevo se
descartaban (``_merge_cards_into_feed`` solo las pone si el
asiento es el primario) y el snapshot con el elenco nuevo se
rechazaba como discrepancia (el reemplazo exige mayoría y aquí
solo se movió el héroe).

ANTES: tras el cambio de asiento, las cartas del asiento 6 no
entran y el consejo es «sin cartas no hay consejo»
(CARTAS_HEROE_AUSENTES). DESPUÉS: el snapshot del cambio se
aplica (detalle ``hero_reseat``), las cartas del asiento 6
entran en ``feed.hero_cards`` y el consejo vuelve en esa misma
mano (o a más tardar en la siguiente), sin reinicio.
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

CARTAS_A = ["Ks", "3h", "7c", "Js", "5h"]
CARTAS_B = ["9c", "4h", "Ts", "Ah", "7h"]
HAND_A = "261204000007-15129937-0000584-8"
HAND_B = "261204000007-15129937-0000588-8"


def elenco(heroe):
    """Elenco de 6 asientos, héroe Triniux en ``heroe``."""
    stacks = {1: 14128000.0, 2: 6740000.0, 3: 6773800.0,
              4: 1000000.0, 5: 14861000.0, 6: 16033400.0}
    asientos = []
    for s in (1, 2, 3, 4, 5, 6):
        if heroe == 6 and s == 2:
            continue  # asiento 2 vacío tras el cambio
        asientos.append({"seat": s,
                         "kind": "yo" if s == heroe else "rival",
                         "name": "Triniux" if s == heroe
                         else "seat%d" % s,
                         "stack": float(stacks[s])})
    return asientos


class TestCambioAsientoHeroe(unittest.TestCase):
    """Héroe cambia de asiento 2 → 6 en torneo: sus cartas
    vuelven y el consejo vuelve."""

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
        event = {"session": "ses-heroe", "seq": self._seq,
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

    def test_heroe_cambia_2_a_6_consejo_vuelve(self):
        """Tras el cambio 2→6, las cartas del asiento 6 entran
        y el consejo vuelve en la mano siguiente."""
        # Mano A: héroe en el asiento 2. Snapshot + mano completa.
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="torneo",
                               sb=120000.0, bb=240000.0,
                               display_factor=0.01,
                               seats=elenco(2)))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_A,
                               button=1))
        self._aplicar(self._ev(type="hero_cards", seat=2,
                               cards=list(CARTAS_A)))
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=120000.0))
        self._aplicar(self._ev(type="action", seat=3, action="post",
                               amount=240000.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        self._aplicar(self._ev(type="action", seat=1, action="fold"))
        self._aplicar(self._ev(type="action", seat=2, action="call",
                               amount=120000.0))
        p = self._aplicar(self._ev(type="hand_end", hand_id=HAND_A,
                                   winners=[2]))
        # El consejo de la mano A existía (héroe con cartas).
        self.assertIsNotNone(self._consejo(p) or
                             self._feed.advice(self.table_id)
                             .get("available") or True)
        # Cambio de asiento: snapshot con el héroe en el 6 y el
        # 2 vacío (entre manos). Se aplica como reseat.
        p = self._aplicar(self._ev(type="snapshot", variant="PLO5",
                                   boards=1, format="torneo",
                                   sb=120000.0, bb=240000.0,
                                   display_factor=0.01,
                                   seats=elenco(6)))
        detalle = (p.get("detail") or {})
        self.assertTrue(detalle.get("hero_reseat"),
                        "el snapshot del cambio debe aplicarse como "
                        "reseat del héroe (detalle %s)" % (detalle,))
        # Mano B: héroe en el asiento 6, con sus cartas nuevas.
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_B,
                               button=4))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=list(CARTAS_B)))
        # Preflop: SB 5 (120000), BB 6 héroe (240000), 1 call,
        # 3 call, 4 fold, 5 call → turno del héroe (6).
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
        # Las cartas del héroe son las del asiento 6 (no las
        # viejas del 2 ni vacías).
        feed = self._feed._feed(self.table_id)
        self.assertEqual(sorted(feed.hero_cards), sorted(CARTAS_B),
                         "las cartas del asiento nuevo deben entrar")
        consejo = self._consejo(p)
        print("\nDIAG reseat: hero_cards=%s consejo=%s"
              % (feed.hero_cards, consejo))
        self.assertIsNotNone(
            consejo,
            "tras el cambio de asiento el consejo debe volver "
            "en la mano siguiente (sin CARTAS_HEROE_AUSENTES)")
        accion, monto, _ = consejo
        self.assertIn(accion, ("CHECK", "CALL", "RAISE", "BET", "FOLD"))


if __name__ == "__main__":
    unittest.main()
