"""Bomba preflop: en mesa bomba el cerebro NO aconseja en preflop (2026-12-03).

Regla de Hugo (15:41 CST, doble board): en mesa bomba (Bomb Pot
cada mano), la mano arranca en el flop — no hay decisión preflop.
El cerebro no debe aconsejar ni CALL ni FOLD en preflop. Si
detecta que es mesa bomba, no hace nada en preflop.

La mano exacta (mesa 11, roomid 15106647, mano #37, en vivo):
PLO6_DB, Bomb Pot Every hand, sb 2 bb 4, 5 asientos, héroe
mikee007 asiento 3, cartas 4h Qd 6d Ks 2s 8d, ante bomba 20 por
asiento (bote 100). En vivo el cerebro mandó FOLD 0.0 a las
21:37:07 (preflop) aunque el flop era gratis. Confirmado fresco
en mano #42 (15:42 CST, héroe A♣ Q♣ 10♦ 6♠ 5♦ 2♦, bote 2.8):
FOLD enviado 21:42:17 y 21:43:19 antes de que salga el flop.

Causa: el ante bomba es un 'post' que (a) fija current_bet en
el monto del ante (20) y (b) avanza el turno. Tras el posteo
del asiento 2, el turno cae en el héroe en PREFLOP con
to_call=20, y el cerebro decide como si hubiera una apuesta
que igualar (FOLD con mano débil). La guarda FOLD→CHECK no
salta porque to_call > 0. El ante es forzado: no hay decisión.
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

CARTAS_HEROE_37 = ["4h", "Qd", "6d", "Ks", "2s", "8d"]
CARTAS_HEROE_42 = ["Ac", "Qc", "Td", "6s", "5d", "2d"]


def asientos_mesa11(heroe=3):
    """Elenco de la mesa 11 (roomid 15106647): 5 asientos, héroe 3.

    Stacks de inicio de la mano #37 (manos_reales.sqlite).
    """
    stacks = {1: 494.0, 2: 362.0, 3: 200.0, 4: 472.0, 5: 466.0}
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": "mikee007" if s == heroe else f"J{s}",
             "stack": float(stacks[s])}
            for s in range(1, 6)]


class TestBombaSinConsejoPreflop(unittest.TestCase):
    """Mano bomba PLO6_DB: sin consejo en preflop, normal en flop."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 11 diag PLO6_DB", "PLO6_DB", big_blind=4.0,
            num_seats=5, huella="15106647")["id"]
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

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-bomba", "seq": self._seq,
                 "source_screen": "jugador2", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _estado(self):
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        hero = next(s for s in snap["seats"] if s["seat"] == 3)
        return snap, hero

    def _mano_bomba(self, hand_id, cartas, ante):
        """Snapshot + hand_start bomba + cartas + los 5 antes.

        Devuelve la lista de (asiento_posteador, payload) de cada
        ante, para ver el consejo que sale en preflop.
        """
        self._aplicar(self._ev(type="snapshot", variant="PLO6_DB",
                               boards=2, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               special_hands={"bomba": {"every": "todas"}},
                               seats=asientos_mesa11()))
        self._aplicar(self._ev(type="hand_start", hand_id=hand_id,
                               button=1, hand_kind="bomba"))
        self._aplicar(self._ev(type="hero_cards", seat=3,
                               cards=list(cartas)))
        pagos = []
        for seat in (1, 2, 3, 4, 5):
            p = self._aplicar(self._ev(type="action", seat=seat,
                                       action="post", amount=float(ante)))
            snap, hero = self._estado()
            pagos.append((seat, p, snap, hero))
            print("\nDIAG ante asiento %s: calle=%s turno=%s "
                  "current_bet=%s to_call_heroe=%s consejo=%s"
                  % (seat, snap["street"], snap["turn_seat"],
                     snap["current_bet"], hero["to_call"],
                     (p.get("advice") or {}).get("decision")
                     if p.get("advice") else None))
        return pagos

    def test_mano37_sin_consejo_en_preflop(self):
        """Mano #37 exacta: ante 20, héroe 4h Qd 6d Ks 2s 8d.

        ANTES: tras el ante del asiento 2 el turno cae en el
        héroe en preflop con to_call=20 y el cerebro manda FOLD
        (21:37:07 en vivo). DESPUÉS: ningún consejo en preflop
        en mano bomba — el ante es forzado, no hay decisión.
        """
        pagos = self._mano_bomba(
            "261203102922-15106647-0000037-1", CARTAS_HEROE_37, 20)
        for seat, payload, snap, hero in pagos:
            self.assertEqual(snap["street"], "preflop", snap)
            consejo = payload.get("advice")
            self.assertTrue(
                consejo is None or not consejo.get("available"),
                "en preflop de mano bomba no hay consejo (ni FOLD "
                "ni CALL): tras el ante del asiento %s salió %s"
                % (seat, consejo))

    def test_mano42_sin_consejo_en_preflop(self):
        """Mano #42 (FOLD fresco 21:42:17/21:43:19): ante 16.

        Misma regla con las cartas de la foto (A♣ Q♣ 10♦ 6♠ 5♦
        2♦) y ante 16 (bote 2.8 de pantalla): sin consejo en
        preflop.
        """
        pagos = self._mano_bomba(
            "261203102922-15106647-0000042-1", CARTAS_HEROE_42, 16)
        for seat, payload, snap, hero in pagos:
            self.assertEqual(snap["street"], "preflop", snap)
            consejo = payload.get("advice")
            self.assertTrue(
                consejo is None or not consejo.get("available"),
                "en preflop de mano bomba no hay consejo: tras el "
                "ante del asiento %s salió %s" % (seat, consejo))

    def test_mano37_consejo_normal_en_el_flop(self):
        """Tras el flop, el consejo vuelve: con to_call=0 es
        CHECK (nunca FOLD), y ante la apuesta de 50 decide.

        La secuencia del flop de la mano #37: asiento 2 pasa,
        héroe pasa, asiento 4 pasa, asiento 5 apuesta 50,
        asiento 1 foldea, asiento 2 iguala 50, héroe (turno).
        """
        self._mano_bomba(
            "261203102922-15106647-0000037-1", CARTAS_HEROE_37, 20)
        self._aplicar(self._ev(type="board", street="flop",
                               boards=[["8s", "Jc", "Th"],
                                       ["2c", "7d", "9s"]]))
        p = self._aplicar(self._ev(type="action", seat=2,
                                   action="check"))
        snap, hero = self._estado()
        print("\nDIAG flop turno héroe: calle=%s turno=%s to_call=%s "
              "consejo=%s"
              % (snap["street"], snap["turn_seat"], hero["to_call"],
                 (p.get("advice") or {}).get("decision")
                 if p.get("advice") else None))
        self.assertEqual(snap["street"], "flop", snap)
        self.assertEqual(snap["turn_seat"], 3, snap)
        self.assertEqual(hero["to_call"], 0, hero)
        consejo = p.get("advice")
        self.assertTrue(consejo is not None and consejo.get("available"),
                        "en el flop, con to_call=0, sí hay consejo: %s"
                        % (consejo,))
        self.assertNotEqual(
            (consejo.get("decision") or {}).get("action"), "FOLD",
            "en el flop con to_call=0 el consejo nunca es FOLD: %s"
            % (consejo,))
        # El héroe pasa; el asiento 4 pasa; el 5 apuesta 50.
        self._aplicar(self._ev(type="action", seat=3, action="check"))
        self._aplicar(self._ev(type="action", seat=4, action="check"))
        self._aplicar(self._ev(type="action", seat=5, action="bet",
                               amount=50.0))
        self._aplicar(self._ev(type="action", seat=1, action="fold"))
        p = self._aplicar(self._ev(type="action", seat=2, action="call",
                                   amount=50.0))
        snap, hero = self._estado()
        print("\nDIAG flop 2º turno héroe: to_call=%s consejo=%s"
              % (hero["to_call"],
                 (p.get("advice") or {}).get("decision")
                 if p.get("advice") else None))
        self.assertEqual(snap["turn_seat"], 3, snap)
        self.assertEqual(hero["to_call"], 50.0, hero)
        consejo = p.get("advice")
        self.assertTrue(consejo is not None and consejo.get("available"),
                        "ante la apuesta de 50 sí hay consejo: %s"
                        % (consejo,))

    def test_mano_normal_si_aconseja_en_preflop(self):
        """Control: en mano NORMAL (no bomba) el preflop sí se
        aconseja. La supresión es solo para bomba, no un apagón
        del preflop."""
        self._aplicar(self._ev(type="snapshot", variant="PLO6_DB",
                               boards=2, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa11()))
        self._aplicar(self._ev(type="hand_start", hand_id="h-normal",
                               button=1, hand_kind="normal"))
        self._aplicar(self._ev(type="hero_cards", seat=3,
                               cards=list(CARTAS_HEROE_37)))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=2.0))
        p = self._aplicar(self._ev(type="action", seat=2, action="post",
                                   amount=4.0))
        snap, hero = self._estado()
        print("\nDIAG normal preflop héroe: calle=%s turno=%s "
              "to_call=%s consejo=%s"
              % (snap["street"], snap["turn_seat"], hero["to_call"],
                 (p.get("advice") or {}).get("decision")
                 if p.get("advice") else None))
        self.assertEqual(snap["street"], "preflop", snap)
        self.assertEqual(snap["turn_seat"], 3, snap)
        consejo = p.get("advice")
        self.assertTrue(consejo is not None and consejo.get("available"),
                        "en mano normal el preflop sí se aconseja: %s"
                        % (consejo,))


if __name__ == "__main__":
    unittest.main()
