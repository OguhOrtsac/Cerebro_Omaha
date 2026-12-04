"""Asiento nuevo corroborado: un jugador que se sienta en un asiento
vacío a mitad de mano ya no truena la mesa (2026-12-04).

Vivo 2026-12-04 ~12:46 CST, mesa 13 (PLO5 cash, jugador3) y mesa 14
(PLO6_DB, jugador2): un jugador nuevo se sentó en el asiento 4, que
el roster del cerebro tenía vacío, y TODAS sus acciones se
rechazaron con ASIENTO_INVALIDO («Asiento de la acción inválido: 4
(ocupados: [1, 2, 3, 5, 6])»); el nuevo GANÓ la mano 13 y el
hand_end se rechazó porque el ganador no estaba en el roster
(CIERRE_FORZADO, mano abandonada). La mano siguiente se autocuraba
(ya con el roster actualizado), pero el bug volvía cada vez que
entraba un jugador nuevo a un asiento vacío.

La secuencia exacta de la mano 13 (roomid 15136851, pcap
/tmp/cc-live.pcap): el nuevo se sienta en seatid 3 (asiento 4 del
contrato) con 200 fichas; los dos DealerInfoRSP de la mano lo
traen; postea la ciega grande (4) y juega la mano; gana.

ANTES: la acción del asiento 4 se rechaza (ASIENTO_INVALIDO), el
hand_end con ganador 4 se rechaza (CIERRE_FORZADO) y la mano queda
abandonada. DESPUÉS: la acción corrobora el asiento (se admite con
el stack mínimo que la acción prueba), la mano cierra normal y la
siguiente mano funciona.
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

CARTAS_HEROE_13 = ["Ks", "3h", "7c", "Js", "5h"]
HAND_ID_13 = "261204051200-15136851-0000013-1"
HAND_ID_14 = "261204051200-15136851-0000014-1"


def asientos_mesa13_sin_4():
    """Elenco de la mesa 13 antes de que entre el nuevo: 5 asientos
    (el 4 vacío), héroe en el 5, botón en el 2."""
    stacks = {1: 955.0, 2: 545.0, 3: 400.0, 5: 600.0, 6: 200.0}
    nombres = {1: "seat1", 2: "seat2", 3: "seat3", 5: "jugador3",
               6: "seat6"}
    return [{"seat": s,
             "kind": "yo" if s == 5 else "rival",
             "name": nombres[s],
             "stack": float(stacks[s])}
            for s in (1, 2, 3, 5, 6)]


class TestAsientoNuevoCorrobora(unittest.TestCase):
    """Mano 13 de mesa 13: el asiento 4 nuevo se admite."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 13 diag PLO5", "PLO5", big_blind=4.0,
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

        self._feed = self._construir_feed(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant, seat_one=seat_one)
        self._feed.set_mode(self.table_id, "externa")

    @staticmethod
    def _construir_feed(**kwargs):
        """FeedHub con el cable ``seat_one`` si lo acepta; sin él
        si es el código viejo (para que el antes/después se vea
        como ASIENTO_INVALIDO y no como un TypeError de
        constructor)."""
        try:
            return FeedHub(
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=GearStore(config_path=None), **kwargs)
        except TypeError:
            kwargs.pop("seat_one", None)
            return FeedHub(
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=GearStore(config_path=None), **kwargs)

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-13", "seq": self._seq,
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

    def _mano13(self):
        """Snapshot + mano 13 hasta el river (el nuevo en el 4)."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa13_sin_4()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_13,
                               button=2))
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=list(CARTAS_HEROE_13)))
        # Preflop: SB post 2 (asiento 3), BB post 4 (asiento 4, EL
        # NUEVO: la acción corrobora el asiento), héroe call 4,
        # asiento 6 bet 18, 1 call 18, 2 call 18, 3 fold, 4 call 14,
        # héroe call 14. Bote 92.
        self._aplicar(self._ev(type="action", seat=3, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=4, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=6, action="bet",
                               amount=18.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=18.0))
        self._aplicar(self._ev(type="action", seat=2, action="call",
                               amount=18.0))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=4, action="call",
                               amount=14.0))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=14.0))
        snap = self._estado()
        self.assertEqual(snap["pot_total"], 92.0, snap)
        # Flop 7s 4c Qc, turn 2c, river Kd: todos pasan (el 3 ya
        # foldeó; el orden es 4, 5, 6, 1, 2 tras el botón 2).
        for street, cards in (("flop", ["7s", "4c", "Qc"]),
                              ("turn", ["2c"]),
                              ("river", ["Kd"])):
            self._aplicar(self._ev(type="board", street=street,
                                   cards=cards))
            for seat in (4, 5, 6, 1, 2):
                self._aplicar(self._ev(type="action", seat=seat,
                                       action="check"))
        return snap

    def test_mano13_asiento_nuevo_juega_y_gana(self):
        """El asiento 4 nuevo juega la mano y la gana: cierra normal.

        ANTES: la BB del 4 se rechazaba (ASIENTO_INVALIDO) y el
        hand_end con ganador 4 se rechazaba (CIERRE_FORZADO, mano
        abandonada). DESPUÉS: las acciones se aceptan, la mano
        cierra con ganador 4 y bote 92, y la siguiente mano funciona.
        """
        self._mano13()
        p = self._aplicar(self._ev(type="hand_end", hand_id=HAND_ID_13,
                                   winners=[4]))
        snap = self._estado()
        self.assertFalse(snap["hand_active"], snap)
        # El asiento 4 quedó sentado (admitido) en el almacén y en
        # la sesión: la siguiente mano lo trae.
        asientos = {s["seat"] for s in snap["seats"]
                    if s["kind"] != "empty"}
        self.assertIn(4, asientos, snap)
        # La mano siguiente funciona con el elenco completo.
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_14,
                               button=3))
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=list(CARTAS_HEROE_13)))
        self._aplicar(self._ev(type="action", seat=4, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=4.0))
        snap = self._estado()
        self.assertTrue(snap["hand_active"], snap)

    def test_ganador_que_nunca_actuo_se_admite_en_hand_end(self):
        """El ganador que nunca actuó (su posteo se perdió) se admite
        solo en el hand_end: la mano cierra en vez de abandonarse."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa13_sin_4()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_13,
                               button=2))
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=list(CARTAS_HEROE_13)))
        # Solo los conocidos actúan (el 4 no postea: su posteo se
        # perdió en el camino, pero gana la mano). La ciega grande
        # la pone el 5 (el 4 está vacío, se salta): el 6, el 1 y el
        # 2 igualan 4, el 3 iguala 2 y el 5 pasa.
        self._aplicar(self._ev(type="action", seat=3, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=3, action="call",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=5, action="check"))
        p = self._aplicar(self._ev(type="hand_end", hand_id=HAND_ID_13,
                                   winners=[4]))
        snap = self._estado()
        self.assertFalse(snap["hand_active"], snap)

    def test_asiento_fuera_de_rango_sigue_rechazado(self):
        """Control negativo: un asiento fuera de la mesa (9, 0) sigue
        rechazándose; la admisión no es una puerta abierta."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa13_sin_4()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_13,
                               button=2))
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=list(CARTAS_HEROE_13)))
        # Un rechazo no consume el seq del flujo: el segundo intento
        # repite el mismo seq (si no, es SEQ_FUERA_DE_ORDEN).
        status, payload = self._feed.apply_event(
            self._ev(type="action", seat=9, action="post", amount=2.0))
        self.assertEqual(status, 400, payload)
        self.assertEqual(
            (payload.get("error") or {}).get("code"),
            "ASIENTO_INVALIDO", payload)
        self._seq -= 1
        status, payload = self._feed.apply_event(
            self._ev(type="action", seat=0, action="post", amount=2.0))
        self.assertEqual(status, 400, payload)
        self.assertEqual(
            (payload.get("error") or {}).get("code"),
            "ASIENTO_INVALIDO", payload)


if __name__ == "__main__":
    unittest.main()
