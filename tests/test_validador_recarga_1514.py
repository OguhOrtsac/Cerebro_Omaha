"""Regresión: el rival RECARGADO que la sesión no ve (mano 1514).

Vivo 2026-12-24, mesa 32, mano 1514 (PLO5 cash): la otra cara
del defecto de la 1428, investigada por Nena y verificada
contra el código y la bitácora. PAOLABRACHO quebró en la 1508
y RECARGÓ en el juego real, pero la sesión nunca se enteró:
de la 1509 a la 1514 su stack de inicio figura 0 y cada
acción suya (aportó 16 y 22 en esas manos) se aceptó
reponiendo el stack justo — un all-in ficticio tras otro.

En la 1514: seat1 (SB) resube a 8 y en la sesión queda
all-in (stack 0 tras la subida). seat2 (BB, stack 257)
resube en el juego real y el receptor lo rechaza
SUBIDA_ILEGAL (bitácora 21:14:10 UTC, seq 2165). El mensaje
engaña — «su stack no supera la apuesta vigente» — porque
seat2 SÍ tenía stack: el rechazo real es ``can_raise`` en
falso en ``legal_limits``, porque ``max_matchable_to`` es
None: el único rival vivo (seat1) figura all-in con 0, y
nadie más queda vivo (el héroe y los demás foldearon).

La rama bet/raise de ``_ev_action`` no tenía resync para
este caso: el único que trae repone el stack del que SUBE
cuando su total lo supera, y ``force`` en ``raise_to`` salta
solo el tope pot-limit, NO la puerta de ``can_raise``. La
acción se tiró, el turno quedó atorado y la mesa se
congeló hasta el reinicio del servicio (15:21 CST).

La corrección (propuesta de Nena, verificada): en la rama
bet/raise, si ``can_raise`` es falso SOLO porque
``max_matchable_to`` es None y el tráfico trae una subida
con total mayor que el nivel vigente, la subida ES la
evidencia del desync (el juego real no ofrece resubir
contra un campo all-in: alguien vivo tenía fichas detrás):
se repone el stack del rival vivo — el de mayor apuesta de
calle, el agresor vigente — hasta que pueda igualar el
total (total − su apuesta de calle), se marca resync, se
recalculan los límites y la subida se aplica. Y el mensaje
de ``raise_to`` cuando ``can_raise`` cae por esta causa
dice la causa real, no culpa al stack del que sube.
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
from plo6_engine.table_session import (  # noqa: E402
    TableSession, TableSessionError)


def asientos(n, heroe=6, stacks=None):
    stacks = stacks or {}
    return [{"seat": s,
             "kind": "yo" if s == heroe else "rival",
             "name": f"J{s}", "stack": float(stacks.get(s, 2000.0))}
            for s in range(1, n + 1)]


class TestValidadorRecarga1514(unittest.TestCase):
    """El spot de la 1514 y la cura del rival recargado."""

    FACTOR = 0.035

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 1514 PLO5", "PLO5", big_blind=4.0, num_seats=6,
            huella="106")["id"]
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
        event = {"session": "ses-1514", "seq": self._seq,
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

    def _hasta_allin_del_recargado(self):
        """La 1514 hasta la trampa: SB all-in ficticio a 8.

        Stacks de la sesión al abrir la mano: seat1 con 8 (el
        resto que la sesión le atribuye tras las reposiciones
        justas de la 1509–1513; en el juego real había
        recargado), seat2 con 261 (tras postear 4 le quedan
        los 257 de la bitácora). Botón = héroe (asiento 6).
        Postean 2/4, foldean 3/4/5 y el héroe, y seat1 resube
        a 8: el máximo pot-limit de su spot y su all-in
        exacto en la sesión (apuesta de calle 8, stack 0).
        """
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1, format="cash",
            sb=2.0, bb=4.0, display_factor=self.FACTOR,
            seats=asientos(6, heroe=6,
                           stacks={1: 8.0, 2: 261.0})))
        self._aplicar(self._ev(type="hand_start", hand_id="h-1514",
                               button=6, hand_kind="normal"))
        # Las cartas reales del héroe en la 1514.
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=["As", "Ac", "4h", "Kc", "4s"]))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=4.0))
        for seat in (3, 4, 5, 6):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="fold"))
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=8.0))
        snap = self._snap()
        seat1 = self._seat(snap, 1)
        self.assertEqual(seat1["street_bet"], 8.0, snap)
        self.assertEqual(seat1["stack"], 0.0, snap)
        # La trampa quedó armada: para seat2 no hay subida
        # posible según la sesión, porque el único rival vivo
        # figura all-in con 0 y nadie puede igualar nada.
        limits = self._session().legal_limits(2)
        self.assertFalse(limits["can_raise"], limits)
        self.assertIsNone(limits["max_matchable_to"], limits)
        self.assertIsNone(limits["max_raise_to"], limits)
        return snap

    # -- (a) el spot exacto de la 1514 ------------------------------

    def test_a_resubida_del_bb_se_aplica_tras_curar_al_recargado(self):
        """SB all-in ficticio a 8 -> BB resube a 24: APLICADA.

        24 es el máximo pot-limit exacto del spot una vez
        curado el stack del recargado (bote 12, por igualar
        4: 4 + (12 + 4) + 4 = 24 sobre su apuesta de calle).
        Sin la corrección, la resubida moría SUBIDA_ILEGAL
        con el mensaje engañoso y la mano se congelaba.
        Con ella: resync marcado, el stack de seat1 queda en
        16 (lo justo para igualar el total: 24 − su apuesta
        de calle 8) y la subida se aplica.
        """
        self._hasta_allin_del_recargado()
        status, payload = self._aplicar(
            self._ev(type="action", seat=2, action="raise",
                     amount=24.0))
        self.assertTrue(payload.get("applied"), payload)
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 24.0, snap)
        self.assertEqual(snap["pot_total"], 32.0, snap)
        seat1 = self._seat(snap, 1)
        self.assertEqual(seat1["stack"], 16.0, snap)
        seat2 = self._seat(snap, 2)
        self.assertEqual(seat2["street_bet"], 24.0, snap)
        self.assertEqual(seat2["stack"], 237.0, snap)

    # -- (b) el mensaje dice la causa real --------------------------

    def test_b_mensaje_de_raise_to_distigue_la_causa(self):
        """A nivel sesión (sin la cura del feed), el rechazo
        por ``max_matchable_to`` None ya no culpa al stack
        del que sube: seat2 tiene 257 y el mensaje viejo
        decía que su stack no superaba la apuesta vigente."""
        self._hasta_allin_del_recargado()
        with self.assertRaises(TableSessionError) as ctx:
            self._session().raise_to(2, 24.0)
        mensaje = str(ctx.exception)
        self.assertIn("ningún rival vivo", mensaje)
        self.assertIn("all-in", mensaje)
        self.assertNotIn("su stack no supera", mensaje)

    def test_c_mensaje_clasico_cuando_el_stack_si_es_la_causa(self):
        """Si el que no puede subir es el propio asiento por
        su stack (y sí hay rival que puede igualar), el
        mensaje de siempre queda intacto."""
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1, format="cash",
            sb=2.0, bb=4.0, display_factor=self.FACTOR,
            seats=asientos(6, heroe=6, stacks={2: 7.0})))
        self._aplicar(self._ev(type="hand_start", hand_id="h-1514-c",
                               button=6, hand_kind="normal"))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=["As", "Ac", "4h", "Kc", "4s"]))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=4.0))
        for seat in (3, 4, 5, 6):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="fold"))
        # seat1 sube a 8 CON fichas detrás (no es all-in):
        # hay rival que puede igualar; seat2 quedó con 3.
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=8.0))
        limits = self._session().legal_limits(2)
        self.assertFalse(limits["can_raise"], limits)
        self.assertIsNotNone(limits["max_matchable_to"], limits)
        with self.assertRaises(TableSessionError) as ctx:
            self._session().raise_to(2, 12.0)
        self.assertIn("su stack no supera la apuesta vigente",
                      str(ctx.exception))

    # -- (d) sin desync no hay cura ---------------------------------

    def test_d_sin_desync_la_resubida_no_toca_stacks(self):
        """Con el campo sano (seat1 sube a 8 con fichas
        detrás), la resubida de seat2 a 24 se aplica por la
        vía normal y el stack de seat1 no se toca: la cura
        solo se dispara con ``max_matchable_to`` en None."""
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1, format="cash",
            sb=2.0, bb=4.0, display_factor=self.FACTOR,
            seats=asientos(6, heroe=6, stacks={2: 261.0})))
        self._aplicar(self._ev(type="hand_start", hand_id="h-1514-d",
                               button=6, hand_kind="normal"))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=["As", "Ac", "4h", "Kc", "4s"]))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=2, action="post",
                               amount=4.0))
        for seat in (3, 4, 5, 6):
            self._aplicar(self._ev(type="action", seat=seat,
                                   action="fold"))
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=8.0))
        self._aplicar(self._ev(type="action", seat=2, action="raise",
                               amount=24.0))
        snap = self._snap()
        self.assertEqual(snap["current_bet"], 24.0, snap)
        seat1 = self._seat(snap, 1)
        self.assertEqual(seat1["stack"], 1992.0, snap)


if __name__ == "__main__":
    unittest.main()
