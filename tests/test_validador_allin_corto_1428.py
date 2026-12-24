"""Regresión: all-in corto NO baja el nivel de la calle (mano 1428).

Vivo 2026-12-24, mesa 32, mano 1428 (PLO5 cash 1/2): el héroe
apostó 97 al bote en el flop (Qd 5c 2c, tercia mayor de reinas);
un rival se jugó all-in CORTO igualando solo 16 de los 97 (su
resto real era 16, pero el stack que la sesión le atribuía estaba
desfasado al alza); el CO resubió a 404 — la resubida máxima
pot-limit EXACTA del spot (bote 210, por igualar 97: 97 + 307 =
404) — y el receptor la rechazó SUBIDA_ILEGAL («máximo 242»).

Causa: la resincronización por monto de la rama «call» de
``_ev_action`` (feed_core.py) reponía el nivel de la calle como
``street_bet + amount`` SIN mirar la dirección de la diferencia.
Ante el call corto de 16, «corrigió» el nivel de 97 a 16 y el
validador (que está bien: con el estado correcto da máximo 404)
calculó el tope con el nivel destruido.

Contrato (docs/enchufe.md §5.6): en «call», amount es lo que el
asiento añade para igualar **o todo su resto si es all-in**. Por
tanto:
- amount MAYOR que el por-igualar: el call prueba un nivel mayor
  (se perdió una subida) -> el resync SUBE el nivel (se conserva).
- amount MENOR que el por-igualar: es un all-in corto / call
  parcial -> el nivel de la calle NO se toca; lo desfasado es el
  stack del asiento, que pasa a ser exactamente el monto puesto
  (queda all-in) para que el call cobre eso y no el por-igualar.

El nivel de una calle NUNCA baja dentro de la misma calle.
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


def asientos(n, heroe=5, stacks=None):
    stacks = stacks or {}
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": float(stacks.get(s, 2000.0))}
            for s in range(1, n + 1)]


class TestValidadorAllinCorto1428(unittest.TestCase):
    """El spot de la 1428 y las dos direcciones del resync de call."""

    FACTOR = 0.035

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 1428 PLO5", "PLO5", big_blind=2.0, num_seats=6,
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
        self._seq = 0

    def tearDown(self):
        self._tmp.cleanup()

    # -- arnés ------------------------------------------------------
    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-1428", "seq": self._seq,
                 "source_screen": "jugador1", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event, debe_aplicarse=True):
        status, payload = self._feed.apply_event(event)
        if debe_aplicarse:
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("applied"), payload)
        return status, payload

    def _session(self):
        return self._feed._get_session(
            self._feed._get_table(self.table_id))

    def _snap(self):
        return self._session().snapshot()

    def _seat(self, snap, seat):
        return next(s for s in snap["seats"] if s["seat"] == seat)

    def _preflop_bote_97(self, stacks=None):
        """Preflop pot-limit legal que deja el bote en 97 exactos.

        Botón 3 (SB=4, BB=5=héroe): postean 1/2; el 6 sube a 7
        (máximo), el 1 iguala 7, el 2 resube a 24, botón y SB
        foldean, y BB/6/1 igualan a 24. Totales de calle:
        SB 1 (foldeado) + 24 x 4 = 97.
        """
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1, format="cash",
            sb=1.0, bb=2.0, display_factor=self.FACTOR,
            seats=asientos(6, heroe=5, stacks=stacks)))
        self._aplicar(self._ev(type="hand_start", hand_id="h-1428",
                               button=3, hand_kind="normal"))
        # Las cartas reales del héroe en la 1428.
        self._aplicar(self._ev(type="hero_cards", seat=5,
                               cards=["Qh", "Qc", "9c", "7d", "Kd"]))
        self._aplicar(self._ev(type="action", seat=4, action="post",
                               amount=1.0))
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=6, action="raise",
                               amount=7.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=7.0))
        self._aplicar(self._ev(type="action", seat=2, action="raise",
                               amount=24.0))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=22.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=17.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=17.0))
        snap = self._snap()
        self.assertEqual(snap["pot_total"], 97.0, snap)
        # El flop real de la 1428.
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["Qd", "5c", "2c"]))

    def _hasta_el_allin_corto(self):
        """Héroe apuesta 97, el 6 foldea, el 1 iguala CORTO 16."""
        self._preflop_bote_97()
        self._aplicar(self._ev(type="action", seat=5, action="bet",
                               amount=97.0))
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        # La sesión cree que el asiento 1 tiene 1976 (desfasado al
        # alza); su resto real era 16: el evento trae call de 16.
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=16.0))

    # -- (a) el spot exacto de la 1428 ------------------------------
    def test_a_resubida_al_bote_404_se_acepta(self):
        """Bet 97 -> all-in corto 16 -> raise a 404: ACEPTADA.

        404 es el máximo pot-limit exacto del spot (bote 210 tras
        el call corto, por igualar 97: 97 + (210 + 97) = 404). Sin
        el arreglo, el resync bajaba el nivel a 16, el máximo salía
        242 y la resubida se rechazaba SUBIDA_ILEGAL.
        """
        self._hasta_el_allin_corto()
        limits = self._session().legal_limits(2)
        self.assertEqual(limits["to_call"], 97.0, limits)
        self.assertEqual(limits["max_raise_to"], 404.0, limits)
        status, payload = self._aplicar(
            self._ev(type="action", seat=2, action="raise",
                     amount=404.0))
        self.assertTrue(payload.get("applied"), payload)
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 404.0, snap)
        self.assertEqual(snap["pot_total"], 614.0, snap)

    # -- (b) un centavo por encima del máximo sigue ilegal ----------
    def test_b_resubida_405_sigue_rechazada(self):
        """El mismo spot, raise a 405: SUBIDA_ILEGAL (la prueba
        muerde por arriba; el arreglo no abre la puerta)."""
        self._hasta_el_allin_corto()
        status, payload = self._aplicar(
            self._ev(type="action", seat=2, action="raise",
                     amount=405.0), debe_aplicarse=False)
        self.assertNotEqual(status, 200, payload)
        self.assertFalse(payload.get("applied"), payload)
        self.assertEqual(payload.get("error", {}).get("code"),
                         "SUBIDA_ILEGAL", payload)
        # El estado no se movió: el nivel sigue en 97.
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 97.0, snap)

    # -- (c) el por-igualar de un tercero no se mueve ---------------
    def test_c_tras_allin_corto_el_nivel_y_el_por_igualar_quedan(self):
        """Tras el call corto de 16: el nivel sigue en 97, el CO
        sigue debiendo 97, y el asiento corto queda all-in (stack
        corregido a su resto real: cobró 16 y quedó en 0)."""
        self._hasta_el_allin_corto()
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 97.0, snap)
        hj = self._seat(snap, 1)
        self.assertEqual(hj["street_bet"], 16.0, hj)
        self.assertEqual(hj["stack"], 0.0, hj)
        co = self._seat(snap, 2)
        self.assertEqual(co["to_call"], 97.0, co)
        # El bote sí sumó los 16: 97 + 97 + 16 = 210.
        self.assertEqual(snap["pot_total"], 210.0, snap)

    # -- (d) un all-in que supera el nivel SÍ lo eleva --------------
    def test_d_allin_que_supera_el_nivel_lo_eleva(self):
        """All-in corto como SUBIDA: apuesta de 40 y el asiento 1
        se juega su resto (70) por encima del nivel, aunque no
        alcanza el mínimo de resubida (80): se permite, no reabre
        el tamaño de subida, y el nivel sube a 70."""
        # El asiento 1 arranca con 94: tras poner 24 preflop le
        # quedan 70 exactos.
        self._preflop_bote_97(stacks={1: 94.0})
        self._aplicar(self._ev(type="action", seat=5, action="bet",
                               amount=40.0))
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=70.0))
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 70.0, snap)
        hj = self._seat(snap, 1)
        self.assertEqual(hj["stack"], 0.0, hj)
        self.assertEqual(hj["street_bet"], 70.0, hj)

    # -- (e) dirección mayor: la subida perdida sigue resincronizando
    def test_e_call_mayor_que_el_por_igualar_sube_el_nivel(self):
        """Mesa 7 (2026-12-03), la dirección que SÍ sube: apuesta
        de 40 y un call que añade 70 — el call prueba que se perdió
        una subida (el nivel real es 70): el resync lo sube y el
        call se aplica. Esta dirección se conserva intacta."""
        self._preflop_bote_97()
        self._aplicar(self._ev(type="action", seat=5, action="bet",
                               amount=40.0))
        self._aplicar(self._ev(type="action", seat=6, action="fold"))
        status, payload = self._aplicar(
            self._ev(type="action", seat=1, action="call",
                     amount=70.0))
        self.assertTrue(payload.get("applied"), payload)
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 70.0, snap)
        hj = self._seat(snap, 1)
        self.assertEqual(hj["street_bet"], 70.0, hj)


if __name__ == "__main__":
    unittest.main()
