"""Raise contra rival all-in: ya no hay raise, solo call (2026-12-03).

Regla de Hugo (16:40 CST, foto mano #297): cuando el rival está
ALL-IN (no hay más apuestas posibles), no se sube; solo call.
El cerebro quería hacer RAISE a 15 (y algo) en el turn/river y el
sistema no lo dejaba porque el otro estaba all-in — la app solo
muestra el botón call. El cerebro no sabía reaccionar.

Corrección de Hugo (22:53 CST): en ese spot la acción NO es
CHECK, es CALL — según el botón que le aparece al jugador (la
app solo muestra el botón call, sin botón de raise y sin botón
de check). El consejo debe ser CALL con monto 0, no CHECK.

La mano exacta (mesa 6, roomid 15099991, mano #297, PLO5, blinds
0.07/0.14, factor de pantalla 0.035, mano id 399 en
manos_reales.sqlite):
- Héroe Triniux, asiento 1 (BB), Qd Qh 3c Jc 5h (trío de Q en flop).
- Preflop: asiento 6 (PITBULL, SB) post 2, héroe post 4, asiento 2
  fold, asiento 3 bet 14, asiento 4 fold, asiento 5 call 14,
  asiento 6 call 12, héroe call 10. Bote 56.
- Flop 7s 4c Qc: asiento 6 bet 56, héroe RAISE a 182, asiento 3
  fold, asiento 5 fold, asiento 6 call 134 (ALL-IN, total 190 =
  6.65 pantalla), héroe call 8. Bote 436.
- Turn 2c, river Kd. PITBULL all-in (stack 0); los demás
  foldeados. Solo queda el héroe con fichas: no hay a quién
  subirle. En vivo el cerebro mandó RAISE 444.0 (22:41:50) y
  RAISE 436.0 (22:41:54, 22:41:59, 22:42:02) — 15.54 y 15.26 en
  pantalla — que la app no puede ejecutar (sin botón de raise).

Causa: ``legal_limits`` decía ``can_raise=True`` (solo miraba el
stack del héroe y el tope pot-limit) y ``clip_raise_to_legal``
caía a ``max_raise_to`` (el bote) cuando ``effective_max_raise_to``
era None (nadie puede igualar). El raise pasaba capado al bote
en vez de convertirse a CALL.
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

CARTAS_HEROE_297 = ["Qd", "Qh", "3c", "Jc", "5h"]
HAND_ID_297 = "261203052616-15099991-0000297-1"


def asientos_mesa6(pitbull_stack=204.0):
    """Elenco de la mesa 6 (roomid 15099991): 6 asientos, héroe 1.

    Stacks de inicio de la mano #297 (manos_reales.sqlite, id 399).
    ``pitbull_stack`` permite el control con el rival CON fichas.
    """
    stacks = {1: 1211.0, 2: 1242.0, 3: 474.0, 4: 400.0, 5: 464.0,
              6: float(pitbull_stack)}
    nombres = {1: "Triniux", 2: "seat2", 3: "Pauloduguima",
               4: "seat4", 5: "seat5", 6: "PITBULL DA ROCA"}
    return [{"seat": s,
             "kind": "yo" if s == 1 else "rival",
             "name": nombres[s],
             "stack": float(stacks[s])}
            for s in range(1, 7)]


class TestRaiseRivalAllIn(unittest.TestCase):
    """Mano #297: rival all-in → sin raise, solo CALL."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 6 diag PLO5", "PLO5", big_blind=4.0,
            num_seats=6, huella="15099991")["id"]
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
            advice_sims=300, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-297", "seq": self._seq,
                 "source_screen": "jugador1", "table": self.table_id}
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
        hero = next(s for s in snap["seats"] if s["seat"] == 1)
        return snap, hero

    def _consejo(self, payload):
        consejo = payload.get("advice")
        if consejo is None or not consejo.get("available"):
            return None
        decision = consejo.get("decision") or {}
        return decision.get("action"), decision.get("amount"), consejo

    def _mano297_hasta_flop(self, pitbull_stack=204.0):
        """Snapshot + mano #297 hasta el call del héroe al all-in.

        Devuelve el payload del call del héroe en el flop.
        """
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa6(pitbull_stack)))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_297,
                               button=5))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=list(CARTAS_HEROE_297)))
        # Preflop (base, id 399): SB post 2, BB post 4, UTG fold,
        # MP bet 14, CO fold, BTN call 14, SB call 12, BB call 10.
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="fold"))
        self._aplicar(self._ev(type="action", seat=3, action="bet",
                               amount=14.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=14.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=12.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=10.0))
        # Flop 7s 4c Qc: SB bet 56, héroe raise a 182, MP fold,
        # BTN fold, SB call 134 (all-in, total 190), héroe call 8.
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["7s", "4c", "Qc"]))
        self._aplicar(self._ev(type="action", seat=6, action="bet",
                               amount=56.0))
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=182.0))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="fold"))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=134.0))
        p = self._aplicar(self._ev(type="action", seat=1, action="call",
                                   amount=8.0))
        snap, hero = self._estado()
        return p, snap, hero

    def test_mano297_turn_sin_raise_rival_allin(self):
        """Mano #297, turn: PITBULL all-in → el consejo es CALL.

        ANTES: el cerebro manda RAISE 444.0 (22:41:50 en vivo, 15.54
        en pantalla) y luego RAISE 436.0 — una subida que la app no
        puede ejecutar (sin botón de raise, solo call). DESPUÉS del
        primer arreglo el consejo en el turn era CHECK; tras la
        corrección de Hugo (22:53 CST) es CALL, porque ese es el
        botón que aparece (la app solo muestra el botón call).
        """
        _, snap, hero = self._mano297_hasta_flop()
        pitbull = next(s for s in snap["seats"] if s["seat"] == 6)
        self.assertEqual(pitbull["stack"], 0.0, snap)
        self.assertEqual(snap["pot_total"], 436.0, snap)
        p = self._aplicar(self._ev(type="board", street="turn",
                                   cards=["2c"]))
        snap, hero = self._estado()
        print("\nDIAG 297 turn: calle=%s turno=%s to_call=%s "
              "stack_rival=%s can_raise=%s eff_max=%s consejo=%s"
              % (snap["street"], snap["turn_seat"], hero["to_call"],
                 pitbull["stack"],
                 (hero["limits"] or {}).get("can_raise"),
                 (hero["limits"] or {}).get("effective_max_raise_to"),
                 self._consejo(p)))
        self.assertEqual(snap["street"], "turn", snap)
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(hero["to_call"], 0, hero)
        consejo = self._consejo(p)
        self.assertIsNotNone(consejo, "en el turn sí hay consejo")
        accion, monto, _ = consejo
        self.assertEqual(
            accion, "CALL",
            "rival all-in: ya no hay raise, solo CALL (el botón que "
            "aparece; salió %s %s)" % (accion, monto))
        self.assertEqual(monto, 0.0)

    def test_mano297_river_sin_raise_rival_allin(self):
        """Mano #297, river: PITBULL all-in → el consejo es CALL.

        Igual que el turn: en el river tampoco hay a quién subirle.
        En vivo el cerebro repitió RAISE 436.0 (22:41:54, 22:41:59,
        22:42:02). Después del arreglo es CALL (corrección de Hugo
        22:53 CST: el botón que aparece es call, no check).

        Sin acción del héroe en el turn: en la mano viva (id 399)
        no hay ninguna acción en turn ni en river — tras el call
        al all-in en el flop, el juego reparte turn y river y va
        a showdown. El board del river llega solo.
        """
        self._mano297_hasta_flop()
        self._aplicar(self._ev(type="board", street="turn",
                               cards=["2c"]))
        p = self._aplicar(self._ev(type="board", street="river",
                                   cards=["Kd"]))
        snap, hero = self._estado()
        print("\nDIAG 297 river: calle=%s turno=%s to_call=%s consejo=%s"
              % (snap["street"], snap["turn_seat"], hero["to_call"],
                 self._consejo(p)))
        self.assertEqual(snap["street"], "river", snap)
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(hero["to_call"], 0, hero)
        consejo = self._consejo(p)
        self.assertIsNotNone(consejo, "en el river sí hay consejo")
        accion, monto, _ = consejo
        self.assertEqual(
            accion, "CALL",
            "rival all-in: en el river tampoco hay raise, es CALL "
            "(salió %s %s)" % (accion, monto))
        self.assertEqual(monto, 0.0)

    def test_refinamiento_rival_allin_mas_otro_con_fichas_si_hay_raise(self):
        """Refinamiento de Hugo: un rival all-in + otro vivo con fichas
        después del héroe → el raise SÍ se permite.

        Si PITBULL está all-in pero el asiento 5 sigue vivo con
        fichas y actúa después del héroe, sí hay a quién subirle:
        el raise no se bloquea solo porque uno esté all-in.
        """
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa6()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_297,
                               button=5))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=list(CARTAS_HEROE_297)))
        # Preflop igual que la #297.
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="fold"))
        self._aplicar(self._ev(type="action", seat=3, action="bet",
                               amount=14.0))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=14.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=12.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=10.0))
        # Flop 7s 4c Qc: SB bet 56, héroe raise a 182, MP fold,
        # BTN (asiento 5) CALL 182 (iguala la subida), SB call 134
        # (all-in: su total llega a 190, por encima del nivel, y la
        # resincronización por dirección MAYOR reconstruye el nivel
        # en 190), héroe call 8, BTN call 8 (llega a 190, le quedan
        # 260 fichas).
        #
        # CORRECCIÓN 2026-12-24 (mano 1428): este test traía el
        # call del asiento 5 con amount=168 — la resta 182 − 14 de
        # su preflop, es decir, aritmética de total de MANO. Por el
        # contrato (enchufe §5.6) el amount de un call es lo que el
        # asiento AÑADE en la calle: igualar la subida de 182 son
        # 182. El 168 solo «funcionaba» porque la resincronización
        # vieja bajaba el nivel a 168 (y luego a 176), el defecto
        # de la mano 1428; con la corrección, un call de 168 contra
        # 182 por igualar se lee como all-in corto y el asiento
        # quedaba en 0, contra la premisa del test (sigue vivo con
        # fichas). Se corrige el dato al contrato (182) y el stack
        # esperado: 464 − 14 − 182 − 8 = 260.
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["7s", "4c", "Qc"]))
        self._aplicar(self._ev(type="action", seat=6, action="bet",
                               amount=56.0))
        self._aplicar(self._ev(type="action", seat=1, action="raise",
                               amount=182.0))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=182.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=134.0))
        self._aplicar(self._ev(type="action", seat=1, action="call",
                               amount=8.0))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=8.0))
        snap, hero = self._estado()
        pitbull = next(s for s in snap["seats"] if s["seat"] == 6)
        asiento5 = next(s for s in snap["seats"] if s["seat"] == 5)
        self.assertEqual(pitbull["stack"], 0.0, snap)
        self.assertEqual(asiento5["stack"], 260.0, snap)
        # Turn 2c: el héroe actúa primero; el asiento 5, vivo y con
        # fichas, actúa después de él. El raise SÍ se permite.
        p = self._aplicar(self._ev(type="board", street="turn",
                                   cards=["2c"]))
        snap, hero = self._estado()
        self.assertEqual(snap["turn_seat"], 1, snap)
        consejo = self._consejo(p)
        self.assertIsNotNone(consejo, "en el turn sí hay consejo")
        accion, monto, _ = consejo
        self.assertIn(
            accion, ("RAISE", "BET"),
            "un rival all-in + otro vivo con fichas después del héroe: "
            "el raise SÍ se permite (salió %s %s)" % (accion, monto))

    def test_control_rival_con_fichas_si_hay_raise(self):
        """Control: mismo spot pero el rival CON fichas → sí hay raise.

        PITBULL con stack 1000: tras igualar la subida a 182 le
        quedan fichas, así que en el turn sí hay a quién subirle y
        el cerebro con trío de Q debe apostar/subir (RAISE/BET).
        La guarda es solo para rivales all-in, no un apagón del
        raise.
        """
        self._mano297_hasta_flop(pitbull_stack=1000.0)
        snap, hero = self._estado()
        pitbull = next(s for s in snap["seats"] if s["seat"] == 6)
        self.assertGreater(pitbull["stack"], 0.0, snap)
        self._aplicar(self._ev(type="board", street="turn",
                               cards=["2c"]))
        # En el turn actúa primero PITBULL (tras el botón): pasa.
        self._aplicar(self._ev(type="action", seat=6, action="check"))
        snap, hero = self._estado()
        self.assertEqual(snap["turn_seat"], 1, snap)
        consejo = self._feed.advice(self.table_id)
        self.assertTrue(consejo.get("available"), consejo)
        decision = consejo.get("decision") or {}
        print("\nDIAG control turn rival con fichas: consejo=%s"
              % (decision,))
        self.assertIn(
            decision.get("action"), ("RAISE", "BET"),
            "con el rival CON fichas el raise sigue: %s" % (decision,))


    def test_mano_normal_sin_allin_y_sin_nada_que_igualar_es_check(self):
        """Control: mano normal sin all-in y sin nada que igualar → CHECK.

        La corrección (CALL en el spot all-in) NO toca el CHECK
        normal: con rivales con fichas y to_call=0, el botón es
        check y el consejo sigue siendo CHECK. Mano débil del
        héroe (K alta, proyecto a J), todos pasan hasta el turn.
        """
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0, bb=4.0,
                               display_factor=0.035,
                               seats=asientos_mesa6()))
        self._aplicar(self._ev(type="hand_start", hand_id=HAND_ID_297,
                               button=5))
        self._aplicar(self._ev(type="hero_cards", seat=1,
                               cards=["2d", "8h", "9s", "Ts", "Kd"]))
        # Preflop: SB post 2, BB post 4, UTG/MP/CO fold, BTN call 4,
        # SB call 2, héroe check. Bote 12.
        self._aplicar(self._ev(type="action", seat=6, action="post",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="post",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=2, action="fold"))
        self._aplicar(self._ev(type="action", seat=3, action="fold"))
        self._aplicar(self._ev(type="action", seat=4, action="fold"))
        self._aplicar(self._ev(type="action", seat=5, action="call",
                               amount=4.0))
        self._aplicar(self._ev(type="action", seat=6, action="call",
                               amount=2.0))
        self._aplicar(self._ev(type="action", seat=1, action="check"))
        # Flop 7s 4c Qc: todos pasan (SB, héroe, BTN).
        self._aplicar(self._ev(type="board", street="flop",
                               cards=["7s", "4c", "Qc"]))
        self._aplicar(self._ev(type="action", seat=6, action="check"))
        self._aplicar(self._ev(type="action", seat=1, action="check"))
        self._aplicar(self._ev(type="action", seat=5, action="check"))
        # Turn 2c: SB pasa, le toca al héroe con to_call=0.
        self._aplicar(self._ev(type="board", street="turn",
                               cards=["2c"]))
        self._aplicar(self._ev(type="action", seat=6, action="check"))
        snap, hero = self._estado()
        self.assertEqual(snap["turn_seat"], 1, snap)
        self.assertEqual(hero["to_call"], 0, hero)
        consejo = self._feed.advice(self.table_id)
        self.assertTrue(consejo.get("available"), consejo)
        decision = consejo.get("decision") or {}
        print("\nDIAG mano normal turn sin nada que igualar: consejo=%s"
              % (decision,))
        self.assertEqual(
            decision.get("action"), "CHECK",
            "mano normal sin all-in y to_call=0: el consejo sigue "
            "siendo CHECK (no CALL): %s" % (decision,))
        self.assertEqual(decision.get("amount"), 0.0)


if __name__ == "__main__":
    unittest.main()
