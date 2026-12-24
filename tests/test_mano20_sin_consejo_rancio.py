"""Mano 20, mesa 14 (PLO6_DB, jugador2): sin consejo rancio tras
el fin de la ronda (2026-12-04).

La mano exacta (manos_reales.sqlite, id 453): héroe asiento 1
[9d, 7h, Ac, Ts, 4d, Tc], boards [6d, 2d, 8d, 3s, Jd] /
[Qs, 3h, Kd, Td, Jc], bomba, botón 4. Flop: checks. Turn:
4 check, 5 check, HÉROE BET 32, 2 call, 4 call, 5 fold.
River: 4 check, HÉROE BET 96, 2 call, 4 fold. Ganadores [1, 2].

Bug (en vivo, 19:02:49): tras el fold del asiento 4 en el river
(última acción de la ronda), el cerebro mandó RAISE 100.0 — un
segundo consejo de subida cuando el héroe YA había apostado 96
en el river — y el overlay todavía decía que iba a apostar 3
cuando la mano ya había cerrado (19:02:50).

Causa: ``_next_actor`` devolvía el siguiente asiento vivo en
círculo sin comprobar si la ronda ya había terminado, así que
tras el último fold el turno volvía al héroe y ``advice()``
re-disparaba. El arreglo: un asiento solo necesita actuar si
todavía no decidió en esta calle, si le falta igualar la
apuesta vigente o si solo posteó la ciega (opción de la ciega
grande). Si nadie necesita actuar, no hay turno y el consejo
queda no disponible hasta la calle siguiente.

El mismo patrón se daba en el turn: tras el fold del asiento 5
el cerebro mandaba CHECK 0.0 (turno de nuevo en el héroe).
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

CARTAS_HEROE = ["9d", "7h", "Ac", "Ts", "4d", "Tc"]
HAND_ID = "261204140530-15152168-0000020-1"


def asientos_mesa14(heroe=1):
    """Elenco de la mesa 14 (roomid 15152168): héroe 1.

    Solo asientos ocupados: el snapshot no admite kind "empty".
    El asiento 3 está VACÍO en la mano 20 (no posteó el ante
    bomba ni actuó); si se lo sienta como rival, el turno le
    caería a él y la prueba no reproduce la mano.
    """
    stacks = {1: 2000.0, 2: 2000.0, 4: 2000.0, 5: 2000.0}
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": "jugador2" if s == heroe else f"J{s}",
             "stack": float(stacks[s])}
            for s in (1, 2, 4, 5)]


class TestMano20SinConsejoRancio(unittest.TestCase):
    """Replay de la mano 20: fin de ronda sin consejo rancio."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 14 diag PLO6_DB", "PLO6_DB", big_blind=2.0,
            num_seats=5, huella="15152168")["id"]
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

        # El almacén de marchas queda referenciado para que
        # las baterías que lo necesiten amarren la marcha del
        # héroe (ver los tests de la mano 20, 2026-12-23).
        self._gears = GearStore(config_path=None)
        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant,
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None, gear_store=self._gears)
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-mano20", "seq": self._seq,
                 "source_screen": "jugador2", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    def _turno_y_consejo(self):
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        return snap["turn_seat"], snap

    def _apertura_mano20(self):
        """Snapshot + hand_start bomba + cartas + 4 antes de 8."""
        self._aplicar(self._ev(type="snapshot", variant="PLO6_DB",
                               boards=2, format="cash", sb=1.0, bb=2.0,
                               display_factor=0.03,
                               special_hands={"bomba": {"every": "todas"}},
                               seats=asientos_mesa14()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID,
                               button=4, hand_kind="bomba"))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=list(CARTAS_HEROE)))
        for seat in (1, 2, 4, 5):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="post", amount=8.0))

    def test_mano20_river_sin_consejo_tras_ultimo_fold(self):
        """River: héroe BET 96, 2 call, 4 fold -> sin turno ni consejo.

        ANTES: tras el fold del 4 el turno volvía al héroe (1) y
        advice() re-disparaba RAISE (en vivo 100.0 a las 19:02:49,
        un segundo antes del cierre). DESPUÉS: turno None, sin
        consejo, y tras el cierre el consejo queda no disponible.
        """
        # Marcha del héroe fijada a mano: este replay nació
        # con el default solo = BASE_C1 (respaldo del almacén)
        # y la apuesta de 96.0 es el sizing de esa ruta; el
        # default cambió por orden del Ingeniero el 2026-12-23
        # (solo = SUELTO, que aquí apuesta 99.84) y eso no
        # debe mover lo que el replay guarda: que tras el
        # último fold no salga consejo rancio.
        self._gears.set_selection(self.table_id, 1, "BASE_C1")
        self._apertura_mano20()
        # Flop 6d 2d 8d / Qs 3h Kd: checks de 4, 5, héroe, 2.
        self._aplicar(self._ev(type="board", street="flop",
                               boards=[["6d", "2d", "8d"],
                                       ["Qs", "3h", "Kd"]]))
        for seat in (4, 5, 1, 2):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="check"))
        # Turn 3s / Td: 4 check, 5 check, héroe BET 32, 2 call,
        # 4 call, 5 fold -> fin de ronda del turn.
        self._aplicar(self._ev(type="board", street="turn",
                               boards=[["3s"], ["Td"]]))
        for seat in (4, 5):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="check"))
        self._aplicar(self._ev(type="action", seat=1,
                               action="bet", amount=32.0))
        for seat in (2, 4):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="call", amount=32.0))
        p = self._aplicar(self._ev(type="action", seat=5,
                                   action="fold"))
        turno, _ = self._turno_y_consejo()
        self.assertIsNone(turno, "tras el fold del 5 en el turn "
                                 "la ronda terminó: no hay turno")
        self.assertIsNone(p.get("advice"),
                          "tras el fold del 5 en el turn no debe "
                          "salir consejo rancio (antes: CHECK 0.0)")
        # River Jd / Jc: 4 check, héroe BET 96, 2 call, 4 fold.
        self._aplicar(self._ev(type="board", street="river",
                               boards=[["Jd"], ["Jc"]]))
        p = self._aplicar(self._ev(type="action", seat=4,
                                   action="check"))
        turno, _ = self._turno_y_consejo()
        self.assertEqual(turno, 1, "tras el check del 4 en el river "
                                   "el turno es del héroe")
        consejo = p.get("advice")
        self.assertIsNotNone(consejo, "el héroe sí tiene consejo "
                                      "antes de apostar en el river")
        self.assertEqual(consejo["decision"]["action"], "RAISE")
        self.assertEqual(consejo["decision"]["amount"], 96.0)
        self._aplicar(self._ev(type="action", seat=1,
                               action="bet", amount=96.0))
        self._aplicar(self._ev(type="action", seat=2,
                               action="call", amount=96.0))
        p = self._aplicar(self._ev(type="action", seat=4,
                                   action="fold"))
        turno, _ = self._turno_y_consejo()
        self.assertIsNone(turno, "tras el fold del 4 en el river "
                                 "la ronda terminó: no hay turno")
        self.assertIsNone(p.get("advice"),
                          "tras el fold del 4 en el river no debe "
                          "salir consejo rancio (en vivo: RAISE "
                          "100.0 a las 19:02:49)")
        # Cierre: ganadores [1, 2] (reparto). Sin consejo pegado.
        self._aplicar(self._ev(type="hand_end", hand_id=HAND_ID,
                               winners=[1, 2]))
        consejo = self._feed.advice(self.table_id)
        self.assertFalse(consejo.get("available"),
                         "tras el cierre no debe quedar consejo "
                         "pegado en el overlay")

    def _detalle(self, payload):
        """Detalle canónico del evento: la unión lo envuelve en
        ``canonical_detail`` cuando hay varias pantallas."""
        detail = payload.get("detail") or {}
        return detail.get("canonical_detail") or detail

    def test_mano20_desviacion_turn_check_vs_apuesta_32(self):
        """Desviación en el turn: consejo CHECK, héroe apuesta 32.

        Mano 20 exacta: en el turn el cerebro dijo CHECK (en vivo
        19:01:55) y el héroe apostó 32 (seq 13). Eso es una
        desviación («este era el consejo y tú hiciste esto») y
        debe quedar registrada en la bitácora (note "desviacion"),
        en feed.deviations y en el detalle del evento, para que
        el panel/overlay la muestre en rojo. En el river el
        consejo RAISE 96.0 coincidió con la apuesta real de 96:
        ahí NO hay desviación.
        """
        # Marcha del héroe fijada a mano (2026-12-23): mismo
        # amarre que en el replay del river — la apuesta de
        # 96.0 es el sizing de la ruta BASE_C1 con la que
        # nació el replay; con el default nuevo (SUELTO) el
        # consejo sería 99.84 y el replay marcaría una
        # desviación falsa.
        self._gears.set_selection(self.table_id, 1, "BASE_C1")
        self._apertura_mano20()
        self._aplicar(self._ev(type="board", street="flop",
                               boards=[["6d", "2d", "8d"],
                                       ["Qs", "3h", "Kd"]]))
        for seat in (4, 5, 1, 2):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="check"))
        self._aplicar(self._ev(type="board", street="turn",
                               boards=[["3s"], ["Td"]]))
        for seat in (4, 5):
            p = self._aplicar(self._ev(type="action", seat=seat,
                                       action="check"))
        # Tras el check del 5 es turno del héroe: el consejo es CHECK.
        consejo = p.get("advice")
        self.assertIsNotNone(consejo, "debe haber consejo en el turn")
        self.assertEqual(consejo["decision"]["action"], "CHECK")
        self.assertEqual(consejo["decision"]["amount"], 0.0)
        feed = self._feed._feed(self.table_id)
        self.assertEqual(feed.last_advice["action"], "CHECK")
        self.assertEqual(feed.last_advice["street"], "turn")
        self.assertEqual(feed.deviations, [])
        # El héroe apuesta 32 en vez de pasar: desviación.
        p = self._aplicar(self._ev(type="action", seat=1,
                                   action="bet", amount=32.0))
        desv = self._detalle(p).get("desviacion")
        self.assertIsNotNone(desv, "la apuesta 32 contra CHECK debe "
                                   "marcarse como desviación")
        self.assertEqual(desv["street"], "turn")
        self.assertEqual(desv["seat"], 1)
        self.assertEqual(desv["consejo"], {"action": "CHECK",
                                           "amount": 0.0})
        self.assertEqual(desv["real"], {"action": "RAISE",
                                        "amount": 32.0})
        self.assertEqual(len(feed.deviations), 1)
        self.assertEqual(feed.deviations[0], desv)
        self.assertTrue(any(e.get("kind") == "desviacion"
                            for e in feed.log),
                        "la desviación debe quedar en la bitácora")
        # Resto del turn y river: la apuesta 96 SÍ sigue el consejo.
        for seat in (2, 4):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="call", amount=32.0))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="board", street="river",
                               boards=[["Jd"], ["Jc"]]))
        p = self._aplicar(self._ev(type="action", seat=4,
                                   action="check"))
        self.assertEqual(p["advice"]["decision"]["action"], "RAISE")
        self.assertEqual(p["advice"]["decision"]["amount"], 96.0)
        p = self._aplicar(self._ev(type="action", seat=1,
                                   action="bet", amount=96.0))
        self.assertIsNone(self._detalle(p).get("desviacion"),
                          "la apuesta 96 sigue el consejo RAISE 96: "
                          "no hay desviación")
        self.assertEqual(len(feed.deviations), 1)
        self._aplicar(self._ev(type="action", seat=2,
                               action="call", amount=96.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="hand_end", hand_id=HAND_ID,
                               winners=[1, 2]))

    def test_ciega_grande_conserva_su_opcion(self):
        """La opción de la ciega grande no se rompe con el arreglo.

        Preflop: ciegas posteadas, todos foldean hasta la ciega
        chica, que iguala; el turno debe caer en la ciega grande
        (solo posteó: last_kind == "post"), aunque ya haya
        igualado la apuesta vigente.
        """
        table = {"id": 99, "name": "Mesa BB", "variant": "PLO6_DB",
                 "big_blind": 2.0, "num_seats": 5,
                 "seats": [{"seat": s, "kind": "yo" if s == 3 else "rival",
                            "name": f"J{s}", "stack_bb": 2000.0}
                           for s in range(1, 6)]}
        ses = TableSession(table)
        ses.begin_hand(button=1)
        # Ciega chica asiento 2, ciega grande asiento 3.
        ses.post(2, 1.0, advance_turn=True)
        ses.post(3, 2.0, advance_turn=True)
        self.assertEqual(ses.turn_seat, 4, "tras las ciegas actúa UTG")
        ses.fold(4)
        ses.fold(5)
        ses.fold(1)
        self.assertEqual(ses.turn_seat, 2, "tras los folds actúa la SB")
        ses.call(2)
        self.assertEqual(ses.turn_seat, 3,
                         "la ciega grande conserva su opción tras "
                         "la igualada de la ciega chica")

    def test_redisparo_tras_check_sigue_vivo(self):
        """El re-disparo «pasé y me subieron» no se rompe.

        Flop: el héroe pasa, un rival sube; el turno debe volver
        al héroe (su street_bet quedó por debajo de la apuesta
        vigente) para enfrentar la subida.
        """
        table = {"id": 98, "name": "Mesa re-disparo",
                 "variant": "PLO6_DB", "big_blind": 2.0, "num_seats": 5,
                 "seats": [{"seat": s, "kind": "yo" if s == 1 else "rival",
                            "name": f"J{s}", "stack_bb": 2000.0}
                           for s in range(1, 6)]}
        ses = TableSession(table)
        ses.begin_hand(button=4)
        ses.post(1, 1.0, advance_turn=True)
        ses.post(2, 2.0, advance_turn=True)
        ses.next_street()  # flop; botón 4 -> actúa primero el 5
        self.assertEqual(ses.turn_seat, 5, "en el flop actúa el 5")
        ses.call(5)  # check
        self.assertEqual(ses.turn_seat, 1, "tras el check del 5 "
                                           "actúa el héroe")
        ses.call(1)  # check del héroe
        # Subida al bote (máximo pot-limit aquí: bote 3.00).
        ses.raise_to(2, 3.0)
        self.assertEqual(ses.turn_seat, 3, "tras la subida actúa el 3")
        ses.call(3)  # iguala 3
        ses.fold(4)
        # El 5 ya pasó pero le falta igualar la subida: le toca.
        self.assertEqual(ses.turn_seat, 5, "el 5 debe enfrentar la "
                                           "subida aunque ya pasó")
        ses.call(5)  # iguala 3
        # El héroe ya pasó pero le falta igualar la subida: el
        # turno vuelve a él (re-disparo, no fin de ronda).
        self.assertEqual(ses.turn_seat, 1,
                         "tras la subida del rival el turno vuelve "
                         "al héroe para enfrentarla")


if __name__ == "__main__":
    unittest.main()
