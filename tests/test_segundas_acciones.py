"""Segundas acciones en la misma calle — la escalera del consejo.

Especificación: prompt de Nena «segundas acciones en el cerebro»
(2026-12-03, §5) + añadido del Ingeniero (la misma escalera en
PLO6 board sencillo y en modo torneo).

El hueco que estas pruebas cazan (antes / después):

- ANTES: la sesión solo contaba las subidas posteriores a la
  última acción del héroe si esa acción había sido apostar/subir.
  Si el héroe PASÓ y le subieron, ``raises_since_hero_action``
  quedaba en 0 y ``hero_was_reraised`` en falso: el cerebro
  decidía el regreso sin el spot «pasé y me subieron» como caso
  propio (aunque el consejo sí se recalculaba por evento).
- DESPUÉS: el conteo corre desde CUALQUIER acción del héroe
  (check/call/post/bet/raise), la bandera «me volvieron a subir»
  se prende también tras el check, y el spot lleva nombre propio
  (``hero_checked_and_raised``) de la sesión a la explicación del
  cerebro. El consejo se recalcula con el estado fresco en CADA
  regreso de la acción al héroe, dentro de la misma calle.

Las aserciones de contexto (conteo y banderas en la explicación)
son las que nacen rojas; las de ruta (consejo fresco en el
payload del evento que le devuelve el turno, montos en unidades
de pantalla, nunca FOLD con to_call == 0, sin consejo si el
héroe ya foldeó) son las guardas.

El arnés es el del receptor de verdad (TableStore + FeedHub con
sus callbacks), espejo de tests/test_historial_bugs.py.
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
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402

SESSION = "cc:jugador1"
GAMEID = "261202202334-15099991-0000104-1"


def _callbacks(tables_path, sessions):
    def get_table(tid):
        s = TableStore(tables_path)
        try:
            return s.get_table(int(tid))
        except Exception:
            return None
        finally:
            s.close()

    def get_session(table):
        session = sessions.get(int(table["id"]))
        if session is None:
            session = TableSession(table)
            sessions[int(table["id"])] = session
        return session

    def reset_session(tid):
        sessions.pop(int(tid), None)

    def get_photo(tid):
        table = get_table(tid)
        if table is None:
            return None
        return build_table_state(table, get_session(table).snapshot())

    def bump(tid):
        s = TableStore(tables_path)
        try:
            s.bump_version(int(tid))
        finally:
            s.close()

    def reseat(tid, cast):
        s = TableStore(tables_path)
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
        s = TableStore(tables_path)
        try:
            for seat, stack in stacks.items():
                s.set_stack(int(tid), int(seat), float(stack))
        finally:
            s.close()

    def set_big_blind(tid, bb):
        s = TableStore(tables_path)
        try:
            s.set_big_blind(int(tid), float(bb))
        finally:
            s.close()

    def grow_table(tid, n):
        s = TableStore(tables_path)
        try:
            s.grow_table(int(tid), int(n))
        finally:
            s.close()

    def set_variant(tid, variant):
        s = TableStore(tables_path)
        try:
            s.set_variant(int(tid), str(variant))
        finally:
            s.close()

    return dict(get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant)


def roster(hero_seat, n=3, stack=1000.0):
    out = []
    for seat in range(1, n + 1):
        out.append({
            "seat": seat,
            "kind": "yo" if seat == hero_seat else "rival",
            "name": "Hero" if seat == hero_seat else f"V{seat}",
            "stack": stack,
        })
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0

    def tearDown(self):
        self._tmp.cleanup()

    # -- infraestructura ------------------------------------------
    def mesa(self, variant, *, bb=20.0, num_seats=6):
        store = TableStore(self.tables_path)
        try:
            mesa = store.create_table(
                "Mesa segundas acciones", variant=variant,
                big_blind=bb, num_seats=num_seats)
        finally:
            store.close()
        return int(mesa["id"])

    def hub(self, tid):
        hub = FeedHub(
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None,
            gear_store=GearStore(config_path=None),
            **_callbacks(self.tables_path, self._sessions))
        hub.set_mode(tid, "externa")
        return hub

    def send(self, hub, tid, type_, **kw):
        self._seq += 1
        ev = {"table": tid, "session": SESSION, "seq": self._seq,
              "type": type_}
        ev.update(kw)
        status, payload = hub.apply_event(ev)
        self.assertEqual(status, 200, payload)
        return payload

    def snap(self, hub, tid, seats, *, variant, bb, sb, **extra):
        ev_extra = dict(extra)
        return self.send(
            hub, tid, "snapshot", variant=variant, bb=bb, sb=sb,
            seats=seats, **ev_extra)

    def act(self, hub, tid, seat, action, amount=None):
        kw = {"hand_id": GAMEID, "seat": seat, "action": action}
        if amount is not None:
            kw["amount"] = amount
        return self.send(hub, tid, "action", **kw)

    # -- aserciones del frente ------------------------------------
    def advice_of(self, payload):
        advice = payload.get("advice")
        self.assertIsNotNone(advice, f"sin consejo en el payload: {payload}")
        return advice

    def assert_no_advice(self, payload):
        """Sin consejo para el héroe: en la ruta directa el
        payload trae advice=None cuando no es su turno (o un
        consejo no disponible); nunca una decisión."""
        advice = payload.get("advice")
        if advice is not None:
            self.assertFalse(advice["available"], advice)

    def assert_fresh_facing(self, payload, *, last, since,
                            checked_raised):
        """Consejo fresco enfrentando apuesta: no es el CHECK
        viejo, y la explicación identifica el spot con el conteo
        real de subidas desde la última acción del héroe."""
        advice = self.advice_of(payload)
        self.assertTrue(advice["available"], advice)
        decision = advice["decision"]
        self.assertNotEqual(
            decision["action"], "CHECK",
            f"consejo viejo (CHECK) reciclado: {decision}")
        ex = decision["explanation"]
        self.assertEqual(ex["hero_last_action"], last)
        self.assertEqual(ex["raises_since_hero_action"], since)
        self.assertTrue(ex["hero_was_reraised"], ex)
        self.assertEqual(
            bool(ex["hero_checked_and_raised"]), checked_raised, ex)
        return advice

    def preflop_limp(self, hub, tid, hero_cards, *, button=3,
                     sb_seat=1, bb_seat=2, others=(3,)):
        """Posteos y limps hasta el check de la ciega grande.
        Devuelve el payload del check de la BB."""
        self.send(hub, tid, "hand_start", hand_id=GAMEID,
                  button=button)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=list(hero_cards))
        self.act(hub, tid, sb_seat, "post", 10.0)
        self.act(hub, tid, bb_seat, "post", 20.0)
        for seat in others:
            self.act(hub, tid, seat, "call", 20.0)
        self.act(hub, tid, sb_seat, "call", 10.0)
        return self.act(hub, tid, bb_seat, "check")


class TestSecuencia1CasoReal(Base):
    """§5.1 — mesa 6 PLO5, mano #104 (el caso de la foto): flop
    8♠ J♣ 10♥, héroe K♥ Q♣ 8♥ 5♦ 4♣, bote 0.70 de pantalla, el
    héroe pasa y el rival apuesta 0.35 de pantalla (10 fichas con
    factor 0.035). Debe llegar consejo NUEVO para enfrentar 0.35,
    en unidades de pantalla, en la misma calle."""

    def test_check_y_subida_mano_104(self):
        tid = self.mesa("PLO5", bb=4.0)
        hub = self.hub(tid)
        seats = [
            {"seat": 1, "kind": "rival", "name": "V1", "stack": 400.0},
            {"seat": 2, "kind": "yo", "name": "Triniux",
             "stack": 400.0},
            {"seat": 3, "kind": "rival", "name": "Emmaunav",
             "stack": 400.0},
            {"seat": 4, "kind": "rival", "name": "V4", "stack": 400.0},
            {"seat": 5, "kind": "rival", "name": "V5", "stack": 400.0},
        ]
        self.snap(hub, tid, seats, variant="PLO5", bb=4.0, sb=2.0,
                  display_factor=0.035)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=5)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["Kh", "Qc", "8h", "5d", "4c"])
        # Preflop: tres limpers, la chica completa, el héroe (BB)
        # pasa gratis. Bote: 5 × 4 = 20 fichas = 0.70 de pantalla.
        self.act(hub, tid, 1, "post", 2.0)
        self.act(hub, tid, 2, "post", 4.0)
        self.act(hub, tid, 3, "call", 4.0)
        self.act(hub, tid, 4, "call", 4.0)
        self.act(hub, tid, 5, "call", 4.0)
        p = self.act(hub, tid, 1, "call", 2.0)
        # El consejo del héroe llega en el payload del evento que
        # le da el turno (la igualada de la chica).
        advice = self.advice_of(p)
        self.assertTrue(advice["available"])
        # Regla dura: con to_call == 0 nunca FOLD.
        self.assertNotEqual(advice["decision"]["action"], "FOLD")
        self.act(hub, tid, 2, "check")
        # Flop 8♠ J♣ 10♥. La chica pasa; le toca al héroe.
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["8s", "Jc", "Th"]])
        p = self.act(hub, tid, 1, "check")
        advice = self.advice_of(p)
        self.assertTrue(advice["available"])
        self.assertNotEqual(advice["decision"]["action"], "FOLD")
        # El héroe pasa. Emmaunav apuesta 10 (= 0.35 de pantalla).
        self.act(hub, tid, 2, "check")
        self.act(hub, tid, 3, "bet", 10.0)
        self.act(hub, tid, 4, "fold")
        self.act(hub, tid, 5, "fold")
        p = self.act(hub, tid, 1, "fold")
        # El consejo nuevo llega EN EL PAYLOAD del evento que le
        # devuelve el turno, en la misma calle.
        advice = self.assert_fresh_facing(
            p, last="check", since=1, checked_raised=True)
        decision = advice["decision"]
        if decision["action"] == "CALL":
            # Unidades de pantalla: CALL 0.35, no 10 del tráfico.
            self.assertEqual(decision["amount"], 10.0)
            self.assertAlmostEqual(decision["display_amount"], 0.35)
        # El contexto de la sesión cuenta lo mismo.
        ctx = self._sessions[tid].decision_context(2)
        self.assertEqual(ctx["raises_since_hero_action"], 1)
        self.assertTrue(ctx["hero_was_reraised"])
        self.assertTrue(ctx["hero_checked_and_raised"])


class TestSecuencia2Escalera(Base):
    """§5.2 — check, subida, pago y resubida: consejo nuevo en el
    segundo Y en el tercer regreso de la misma calle."""

    def test_segundo_y_tercer_regreso(self):
        tid = self.mesa("PLO5")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(1), variant="PLO5", bb=20.0,
                  sb=10.0)
        self.preflop_limp(hub, tid, ["As", "Ah", "Kd", "Qc", "3d"])
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["2c", "7d", "9s"]])
        # El héroe (SB, primero en el flop) pasa; el BB apuesta 40.
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 40.0)
        p = self.act(hub, tid, 3, "fold")
        self.assert_fresh_facing(
            p, last="check", since=1, checked_raised=True)
        # El héroe paga; el mismo rival RESUBE a 120: tercer
        # regreso en la misma calle, consejo nuevo otra vez.
        self.act(hub, tid, 1, "call", 40.0)
        p = self.act(hub, tid, 2, "raise", 120.0)
        advice = self.assert_fresh_facing(
            p, last="call", since=1, checked_raised=False)
        self.assertEqual(
            advice["decision"]["explanation"]["raises_faced_street"],
            2)


class TestSecuencia3CheckGratis(Base):
    """§5.3 — ciega grande con check gratis y apuesta en la calle
    siguiente; y la regla dura: con to_call == 0 nunca FOLD."""

    def test_check_gratis_y_apuesta_despues(self):
        tid = self.mesa("PLO5")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(2), variant="PLO5", bb=20.0,
                  sb=10.0)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["7c", "6d", "5h", "4s", "2c"])
        self.act(hub, tid, 1, "post", 10.0)
        self.act(hub, tid, 2, "post", 20.0)
        self.act(hub, tid, 3, "call", 20.0)
        p = self.act(hub, tid, 1, "call", 10.0)
        # Le toca al héroe (BB) con to_call == 0: nunca FOLD.
        advice = self.advice_of(p)
        self.assertTrue(advice["available"])
        self.assertEqual(advice["decision"]["action"], "CHECK")
        self.act(hub, tid, 2, "check")
        # Flop: todos pasan. Turn: la chica apuesta 30.
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["Kc", "8d", "3s"]])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "check")
        self.act(hub, tid, 3, "check")
        self.send(hub, tid, "board", hand_id=GAMEID, street="turn",
                  boards=[["Qh"]])
        p = self.act(hub, tid, 1, "bet", 30.0)
        advice = self.advice_of(p)
        self.assertTrue(advice["available"])
        self.assertNotEqual(advice["decision"]["action"], "CHECK")


class TestSecuencia4ResubidaPreflop(Base):
    """§5.4 — el héroe sube preflop y le resuben: aquí la bandera
    SÍ se prendía hoy; se verifica que el consejo sea el correcto
    y fresco, no la subida vieja."""

    def test_subida_y_resubida(self):
        tid = self.mesa("PLO5")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(3), variant="PLO5", bb=20.0,
                  sb=10.0)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["As", "Ah", "Ks", "Kh", "Qd"])
        self.act(hub, tid, 1, "post", 10.0)
        self.act(hub, tid, 2, "post", 20.0)
        # El héroe (botón) sube a 60; la chica foldea; la grande
        # RESUBE a 140: el consejo del regreso es fresco.
        self.act(hub, tid, 3, "raise", 60.0)
        self.act(hub, tid, 1, "fold")
        p = self.act(hub, tid, 2, "raise", 140.0)
        self.assert_fresh_facing(
            p, last="raise", since=1, checked_raised=False)


class TestSecuencia5DobleBoard(Base):
    """§5.5 — PLO6 doble board (bomba, mesa 7): misma lógica."""

    def test_bomba_doble_board(self):
        tid = self.mesa("PLO6_DB")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(1), variant="PLO6_DB", bb=20.0,
                  sb=10.0, boards=2, hand=None)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3,
                  hand_kind="bomba")
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["As", "Kd", "Qd", "Jd", "Td", "9d"])
        for seat in (1, 2, 3):
            self.act(hub, tid, seat, "post", 10.0)
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["9s", "8h", "6c"], ["Qs", "7h", "3c"]])
        # El héroe (primero tras el botón) pasa; el rival apuesta.
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 30.0)
        p = self.act(hub, tid, 3, "fold")
        self.assert_fresh_facing(
            p, last="check", since=1, checked_raised=True)


class TestSecuencia6HeroeFoldeado(Base):
    """§5.6 — el héroe ya foldeó: NO debe llegar consejo. (La
    guarda explícita contra un snapshot desincronizado que le
    fije el turno vive en la rama fold-y-resnapshot; aquí se
    verifica la propiedad por construcción: foldeado, el turno
    nunca le regresa y ningún payload trae consejo disponible.)"""

    def test_sin_consejo_tras_fold(self):
        tid = self.mesa("PLO5")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(3), variant="PLO5", bb=20.0,
                  sb=10.0)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["7c", "6d", "5h", "4s", "2c"])
        self.act(hub, tid, 1, "post", 10.0)
        self.act(hub, tid, 2, "post", 20.0)
        p = self.act(hub, tid, 3, "fold")
        self.assert_no_advice(p)
        self.act(hub, tid, 1, "call", 10.0)
        p = self.act(hub, tid, 2, "check")
        self.assert_no_advice(p)
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["Kc", "8d", "3s"]])
        p = self.act(hub, tid, 1, "bet", 20.0)
        self.assert_no_advice(p)
        self.assertFalse(hub.advice(tid)["available"])


class TestPlo6BoardSencillo(Base):
    """Añadido del Ingeniero: la misma escalera en PLO6 sencillo."""

    def test_escalera_plo6(self):
        tid = self.mesa("PLO6")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(1), variant="PLO6", bb=20.0,
                  sb=10.0)
        self.preflop_limp(
            hub, tid, ["As", "Ah", "Kd", "Qc", "3d", "2h"])
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["2c", "7d", "9s"]])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 40.0)
        p = self.act(hub, tid, 3, "fold")
        self.assert_fresh_facing(
            p, last="check", since=1, checked_raised=True)
        self.act(hub, tid, 1, "call", 40.0)
        p = self.act(hub, tid, 2, "raise", 120.0)
        self.assert_fresh_facing(
            p, last="call", since=1, checked_raised=False)


class TestModoTorneo(Base):
    """Añadido del Ingeniero: la escalera en modo torneo — la
    capa ICM juzga encima en cada regreso (contexto por defecto
    WTA si el snapshot no declara bloque)."""

    def test_escalera_torneo(self):
        tid = self.mesa("PLO5")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(1), variant="PLO5", bb=20.0,
                  sb=10.0, format="torneo")
        self.preflop_limp(hub, tid, ["As", "Ah", "Kd", "Qc", "3d"])
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["2c", "7d", "9s"]])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 40.0)
        p = self.act(hub, tid, 3, "fold")
        advice = self.assert_fresh_facing(
            p, last="check", since=1, checked_raised=True)
        # La capa de torneo viajó en el consejo (ICM encima).
        self.assertIn("tournament", advice)


class TestHoldemHereda(Base):
    """Hold'em hereda el mecanismo común del feed: consejo fresco
    cuando la acción regresa tras su check (guarda de ruta)."""

    def test_check_y_apuesta_holdem(self):
        tid = self.mesa("HOLDEM")
        hub = self.hub(tid)
        self.snap(hub, tid, roster(2), variant="HOLDEM", bb=20.0,
                  sb=10.0)
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["As", "Kd"])
        self.act(hub, tid, 1, "post", 10.0)
        self.act(hub, tid, 2, "post", 20.0)
        self.act(hub, tid, 3, "call", 20.0)
        self.act(hub, tid, 1, "call", 10.0)
        self.act(hub, tid, 2, "check")
        self.send(hub, tid, "board", hand_id=GAMEID, street="flop",
                  boards=[["2c", "7d", "9s"]])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "check")
        self.act(hub, tid, 3, "bet", 20.0)
        p = self.act(hub, tid, 1, "fold")
        advice = self.advice_of(p)
        self.assertTrue(advice["available"])
        self.assertNotEqual(advice["decision"]["action"], "CHECK")


if __name__ == "__main__":
    unittest.main()
