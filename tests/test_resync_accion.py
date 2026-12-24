"""Resincronización turno/apuesta/stack (2026-12-03, mesa 6 y mesa 7).

Vivo: el cerebro rechazaba acciones (FUERA_DE_TURNO, MONTO_NO_COINCIDE,
MONTO_EXCEDE_STACK, SUBIDA_ILEGAL) porque su turno, su apuesta vigente
o su stack estaban desfasados — un asiento con el stack desfasado que
sí juega (emmaunav marca 2 fichas y apuesta 10), o una acción perdida
— y se quedaba atrás, sin aconsejar, en cascada de rechazos.

El arreglo: cuando una acción se rechaza por desync, el cerebro
resincroniza con el tráfico vivo (el asiento del evento ES el que
actúa ahora; su stack tiene al menos lo que su acción exige; la
apuesta vigente real es su apuesta de calle más lo que añade) y la
aplica, en vez de tirar el evento y quedarse atrás.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from feed_core import FeedError, FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402


def asientos(n, heroe=1, stacks=None):
    """El elenco de una mesa de ``n`` asientos, héroe en ``heroe``.

    ``stacks``: dict asiento -> stack (por defecto 2000.0).
    """
    stacks = stacks or {}
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": float(stacks.get(s, 2000.0))}
            for s in range(1, n + 1)]


class TestResyncAccion(unittest.TestCase):
    """Acción rechazada por desync -> resincronizar y aplicarla."""

    FACTOR = 0.035  # pantalla 0.07/0.14, tráfico SB 2 / BB 4

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa resync PLO5", "PLO5", big_blind=4.0, num_seats=6,
            huella="104")["id"]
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
        self._seq = 0

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-resync", "seq": self._seq,
                 "source_screen": "jugador1", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event, debe_aplicarse=True):
        status, payload = self._feed.apply_event(event)
        if debe_aplicarse:
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        return status, payload

    def _resync_de(self, payload):
        """La marca de resync vive en detail.canonical_detail."""
        return payload.get("detail", {}).get(
            "canonical_detail", {}).get("resync")

    def _snapshot(self, stacks):
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=self.FACTOR,
                               seats=asientos(6, heroe=1,
                                              stacks=stacks)))

    def _consejo(self):
        consejo = self._feed.advice(self.table_id)
        return consejo

    # -- Bug 4: mesa 6 mano #101 ---------------------------------------
    def test_mano101_rival_apuesta_grande_con_stack_desfasado(self):
        """Emmaunav (stack 0 en el cerebro) apuesta 44 en el flop.

        Antes: la apuesta se rechazaba (FUERA_DE_TURNO + stack +
        SUBIDA_ILEGAL), el cerebro se quedaba atrás y luego
        aconsejaba CALL 4.0 (mal: el call real es 44 fichas = 1.54
        en pantalla). Después: la apuesta se aplica (turno
        resincronizado, stack repuesto, subida con force) y el
        héroe, con set de 4s, recibe CALL 44 fichas (1.54).
        """
        # emmaunav (asiento 4) con stack 0: el cerebro lo salta al
        # calcular el turno (como en vivo, mano #101).
        self._snapshot({4: 0.0})
        self._aplicar(self._ev(type="hand_start", hand_id="h-101",
                               button=5, hand_kind="normal"))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=["As", "Qh", "4c", "4d", "2s"]))
        # Preflop: SB 6 postea 2, BB héroe (1) postea 4, 2 iguala 4,
        # 3 foldea, 4 se salta (stack 0), 5 foldea, 6 completa 2,
        # héroe pasa.
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="check"))
        # Flop 10d 7c 4s: el héroe tiene set de 4s.
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["Td", "7c", "4s"]))
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        turno_antes = snap["turn_seat"]
        print("\nDIAG #101 turno del cerebro tras el flop: %s "
              "(el evento trae al 4)" % (turno_antes,))
        # Emmaunav apuesta 44 fichas (1.54 en pantalla). El cerebro
        # cree que el turno es otro asiento y que emmaunav tiene 0.
        status, payload = self._aplicar(
            self._ev(type="action", seat=4, action="bet", amount=44.0))
        print("DIAG #101 apuesta emmaunav 44: applied=%s resync=%s"
              % (payload.get("applied"),
                 self._resync_de(payload)))
        self.assertTrue(payload.get("applied"), payload)
        self.assertTrue(self._resync_de(payload),
                        "la apuesta debió aplicarse por resync: %s"
                        % (payload,))
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        hero = next(s for s in snap["seats"] if s["seat"] == 1)
        print("DIAG #101 héroe: to_call=%s (debe ser 44, la apuesta "
              "real, no 4)" % (hero["to_call"],))
        self.assertEqual(hero["to_call"], 44.0, snap)
        # El asiento 6 foldea y le toca al héroe (set de 4s).
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        consejo = self._consejo()
        print("DIAG #101 consejo héroe: %s" % (consejo.get("decision"),))
        self.assertTrue(consejo.get("available"), consejo)
        decision = consejo.get("decision") or {}
        # El héroe enfrenta 44 fichas (1.54 en pantalla). Con set de
        # 4s el motor sube por valor (RAISE 94); si igualara sería
        # CALL 44. Lo prohibido es el CALL 4.0 de antes (con el
        # estado viejo, el cerebro creía que el call era 4 fichas).
        self.assertIn(decision.get("action"), ("CALL", "RAISE"),
                      consejo)
        self.assertNotEqual(
            (decision.get("action"), decision.get("amount")),
            ("CALL", 4.0),
            "el consejo no puede ser el CALL 4.0 del estado viejo: %s"
            % (consejo,))
        if decision.get("action") == "CALL":
            self.assertEqual(decision.get("amount"), 44.0, consejo)
            self.assertEqual(decision.get("display_amount"), 1.54,
                             consejo)
        else:
            # RAISE por valor: el monto que se añade supera el call
            # de 44 y el display va en pantalla.
            self.assertGreater(decision.get("amount"), 44.0, consejo)
            self.assertEqual(decision.get("display_amount"),
                             round(decision.get("amount") * 0.035, 2),
                             consejo)

    # -- Mesa 7: subida grande + call que no coincide ------------------
    def test_mesa7_call_que_no_coincide_se_resincroniza(self):
        """Apuesta de 16 y un call de 10 que no coincide.

        Vivo (mesa 7): el cerebro mandó RAISE 175.0 (enorme, por su
        estado desfasado) y un call se rechazó con MONTO_NO_COINCIDE
        (el cerebro esperaba 110.00). Aquí se reproduce el mecanismo
        con números legales pot-limit: la apuesta es 16 (el máximo
        sobre el bote de 16) y el call añade 10 (no 16).

        ACTUALIZACIÓN 2026-12-24 (mano 1428): la lectura de este
        escenario cambió. El call MENOR que el por-igualar ya NO se
        interpreta como «la apuesta vigente está desfasada» bajando
        el nivel a calle + 10: por el contrato (enchufe §5.6), un
        call menor es un all-in corto — el asiento puso todo su
        resto — y lo desfasado es su STACK, no el nivel. Bajar el
        nivel aquí fue exactamente el defecto que en la 1428 mató
        una resubida legal de 404 (ver
        tests/test_validador_allin_corto_1428.py). El caso vivo de
        mesa 7 según el comentario del propio resync fue una subida
        PERDIDA (el call debía ser 110: dirección MAYOR, que sube
        el nivel y se conserva; cubierta por el test (e) del
        archivo nuevo). Ahora: el call se aplica como all-in corto
        (el stack del asiento 3 se corrige a 10 y cobra 10), el
        nivel queda en 16, la mano sigue y el héroe recibe consejo.
        """
        self._snapshot({})
        self._aplicar(self._ev(type="hand_start", hand_id="h-m7",
                               button=5, hand_kind="normal"))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=["As", "Qh", "Kd", "Jc", "2s"]))
        # Preflop: SB 6 postea 2, BB héroe postea 4, 2 iguala 4,
        # 3 iguala 4, 4/5 foldean, 6 completa 2, héroe pasa.
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=3, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="check"))
        # Flop: 6 pasa, héroe pasa, 2 apuesta 16 (máximo
        # pot-limit sobre el bote de 16).
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["Ah", "Ts", "9c"]))
        self._aplicar(self._ev(type="action", seat=6, action="check"))
        self._aplicar(self._ev(type="action", seat=1, action="check"))
        self._aplicar(self._ev(type="action", seat=2, action="bet",
                               amount=16.0))
        # El asiento 3 iguala, pero añade 10 (no 16): la apuesta
        # vigente del cerebro está desfasada (en vivo, el cerebro
        # esperaba 110.00 y llegó otro monto).
        status, payload = self._aplicar(
            self._ev(type="action", seat=3, action="call",
                     amount=10.0))
        print("\nDIAG mesa7 call 10 tras apuesta 16: applied=%s "
              "resync=%s" % (payload.get("applied"),
                             self._resync_de(payload)))
        self.assertTrue(payload.get("applied"), payload)
        self.assertTrue(self._resync_de(payload),
                        "el call debió aplicarse por resync: %s"
                        % (payload,))
        snap = self._feed._get_session(
            self._feed._get_table(self.table_id)).snapshot()
        # Corrección 2026-12-24 (mano 1428): el nivel NO baja a
        # calle(0) + 10; queda en 16. El asiento 3 quedó all-in:
        # su stack se corrigió a su resto real (10) y el call lo
        # cobró entero.
        self.assertEqual(snap["current_bet"], 16.0, snap)
        asiento3 = next(s for s in snap["seats"] if s["seat"] == 3)
        self.assertEqual(asiento3["street_bet"], 10.0, asiento3)
        self.assertEqual(asiento3["stack"], 0.0, asiento3)
        # El asiento 6 foldea y el héroe recibe consejo (la mano
        # sigue, no se quedó atrás).
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        consejo = self._consejo()
        print("DIAG mesa7 consejo héroe: %s" % (consejo.get("decision"),))
        self.assertTrue(consejo.get("available"), consejo)


if __name__ == "__main__":
    unittest.main()
