"""Mano 659: el cerebro aconsejó CHECK cuando había una subida que
igualar, y el botón de CHECK no existe (2026-12-04).

Vivo 2026-12-04 ~13:20 CST, mesa 12 (torneo PLO5, jugador1), mano
659 (DB id 492, 261204000007-15129937-0000659-8), foto de Hugo:
héroe Triniux asiento 6, cartas Ah 9h 8s 7c 2s. Bote en pantalla
16,800; Thoronto tiene 10,800 enfrente (subió); el héroe tiene
2,400 (su ciega grande); los botones son Fold / Call 8,400 /
Raise. El overlay del cerebro decía CHECK. No hay botón de CHECK
porque hay una subida que igualar.

La DB NO trae la subida a 10,800: solo SB 120000, BB 240000
(héroe), call 240000 (asiento 1), folds, y el héroe foldea. El
bote en la DB llega a 600,000 tráfico (6,000 en pantalla), no a
16,800. El cerebro nunca vio la subida de Thoronto: Thoronto está
en el asiento 2, que el roster tenía vacío («Asiento de la acción
inválido: 2 (ocupados: [1, 3, 4, 5, 6])» 19:18:32 UTC; el
hand_end se cerró a la fuerza porque «El ganador 2 no está
sentado en la mesa»). Sin la subida, el cerebro cree to_call=0 y
aconseja CHECK.

Es el inverso del bug FOLD-con-CHECK-gratis (PR #26): allá decía
FOLD cuando el CHECK era gratis; aquí dice CHECK cuando hay una
apuesta que igualar.

ANTES: la subida del asiento 2 se rechaza (ASIENTO_INVALIDO), el
consejo es CHECK y la mano se abandona. DESPUÉS: la subida se
registra (el asiento 2 se admite por corroboración) y el consejo
es CALL 840000 (8,400 en pantalla), nunca CHECK.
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

CARTAS_HEROE_659 = ["8s", "9h", "Ah", "7c", "2s"]
HAND_ID_659 = "261204000007-15129937-0000659-8"


def asientos_mesa12_sin_2():
    """Elenco de la mesa 12 en la mano 659: el asiento 2 vacío
    (Thoronto aún no está en el roster), héroe en el 6."""
    stacks = {1: 14128000.0, 3: 6773800.0, 4: 1000000.0,
              5: 14861000.0, 6: 16033400.0}
    nombres = {1: "seat1", 3: "seat3", 4: "seat4", 5: "seat5",
               6: "Triniux"}
    return [{"seat": s,
             "kind": "yo" if s == 6 else "rival",
             "name": nombres[s],
             "stack": float(stacks[s])}
            for s in (1, 3, 4, 5, 6)]


class TestMano659CheckConSubida(unittest.TestCase):
    """Mano 659: la subida de Thoronto (asiento 2) no se pierde."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 12 diag PLO5 torneo", "PLO5", big_blind=240000.0,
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

        # Marcha del héroe fijada a mano: esta batería nació con
        # el default solo = BASE_C1 (regla 2026-12-03) y guarda la
        # mecánica del feed y el consejo C1 de esta mano histórica;
        # el default cambió por orden del Ingeniero el 2026-12-23
        # (solo = SUELTO) y eso no debe mover lo que aquí se mide.
        store_marchas = GearStore(config_path=None)
        store_marchas.set_selection(self.table_id, 6, "BASE_C1")
        try:
            self._feed = FeedHub(
                get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant, seat_one=seat_one,
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=store_marchas)
        except TypeError:
            self._feed = FeedHub(
                get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant,
                advice_sims=300, config_path=None, log_path=None,
                hand_recorder=None,
                gear_store=store_marchas)
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-659", "seq": self._seq,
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

    def test_mano659_subida_registrada_consejo_call_840000(self):
        """La subida de Thoronto queda registrada y el consejo es
        CALL 840000 (8,400 en pantalla), nunca CHECK."""
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="torneo",
                               sb=120000.0, bb=240000.0,
                               display_factor=0.01,
                               seats=asientos_mesa12_sin_2()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_659,
                               button=4))
        self._aplicar(self._ev(type="hero_cards", seat=6,
                               cards=list(CARTAS_HEROE_659)))
        # Preflop: SB 120000 (asiento 5), BB 240000 (héroe, 6),
        # asiento 1 call 240000, Thoronto (asiento 2, NUEVO) sube
        # a 1080000 (10,800 en pantalla). Bote 1680000.
        self._aplicar(self._ev(type="action", seat=5, action="post",
                               amount=120000.0))
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=240000.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=240000.0))
        p = self._aplicar(self._ev(type="action", seat=2,
                                   action="raise", amount=1080000.0))
        snap = self._estado()
        self.assertEqual(snap["pot_total"], 1680000.0, snap)
        self.assertEqual(snap["current_bet"], 1080000.0, snap)
        # El asiento 2 quedó admitido (Thoronto ya está sentado).
        asientos = {s["seat"] for s in snap["seats"]
                    if s["kind"] != "empty"}
        self.assertIn(2, asientos, snap)
        # Folds hasta el héroe: 3, 4, 5.
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        p = self._aplicar(self._ev(type="action", seat=5,
                                   action="fold"))
        # Turno del héroe (asiento 6): por igualar 840000.
        snap = self._estado()
        self.assertEqual(snap["turn_seat"], 6, snap)
        hero = next(s for s in snap["seats"] if s["seat"] == 6)
        self.assertEqual(hero["to_call"], 840000.0, hero)
        consejo = self._consejo(p)
        print("\nDIAG 659: to_call=%s consejo=%s"
              % (hero["to_call"], consejo))
        self.assertIsNotNone(consejo, "con la subida registrada sí "
                             "hay consejo para el héroe")
        accion, monto, _ = consejo
        self.assertNotEqual(
            accion, "CHECK",
            "hay 840000 por igualar: el consejo NUNCA es CHECK "
            "(no existe el botón; salió %s %s)" % (accion, monto))
        self.assertEqual(
            accion, "CALL",
            "la subida a 1080000 deja 840000 por igualar y el "
            "consejo es CALL (salió %s %s)" % (accion, monto))
        self.assertEqual(monto, 840000.0)


if __name__ == "__main__":
    unittest.main()
