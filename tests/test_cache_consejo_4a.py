"""Caché del consejo por firma de estado (falla 4a del
diagnóstico CC, integración 2026-12-05).

El gancho declarado por la cuadrilla del servidor: en el camino
del consejo, NO recalcular el Monte Carlo cuando el estado
canónico no cambió desde el último cálculo — la firma (mano,
calle, turno, largo del log, bote, apuesta vigente, stacks,
cartas, boards, contexto, compañeros, huella de asientos,
marcha, torneo, sims) coincide ⇒ el consejo servido es el
mismo y ``simulate_equity`` no vuelve a correr. Cualquier
cambio real — una acción nueva, otra marcha, otros sims —
cambia la firma y SÍ recalcula.

La lógica de decisión no se toca: esto es fontanería de
cómputo, verificada contando las llamadas al simulador.
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import plo6_engine.brain as brain_module  # noqa: E402
import plo6_engine.simulator as simulator_module  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402

SESSION = "cc:jugador1"
GAMEID = "261205000000-15099991-0000001-1"


class ContadorSims:
    """Envuelve simulate_equity contando llamadas; delega en
    la función verdadera (capturada antes de parchear)."""

    def __init__(self):
        self.calls = 0
        self._orig = simulator_module.simulate_equity

    def __call__(self, hands, **kwargs):
        self.calls += 1
        return self._orig(hands, **kwargs)

    def instalar(self):
        brain_module.simulate_equity = self
        simulator_module.simulate_equity = self
        return self

    def quitar(self):
        brain_module.simulate_equity = self._orig
        simulator_module.simulate_equity = self._orig


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tables_path = Path(self._tmp.name) / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        self.gears = GearStore(config_path=None)

    def tearDown(self):
        self._tmp.cleanup()

    def _callbacks(self):
        # Espejo exacto del arnés probado de test_camino_consejo.py
        # (los callbacks del receptor de verdad).
        sessions = self._sessions
        tpath = str(self.tables_path)

        def get_table(tid):
            s = TableStore(tpath)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            ses = sessions.get(int(table["id"]))
            if ses is None:
                ses = TableSession(table)
                sessions[int(table["id"])] = ses
            return ses

        def reset_session(tid):
            sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return get_session(table).snapshot()

        def reseat(tid, cast):
            s = TableStore(tpath)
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
            s = TableStore(tpath)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(tpath)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(tpath)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        def set_variant(tid, variant):
            s = TableStore(tpath)
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        return dict(get_table=get_table, get_session=get_session,
                    reset_session=reset_session, get_photo=get_photo,
                    bump=lambda t: None, reseat=reseat,
                    set_stacks=set_stacks, set_big_blind=set_big_blind,
                    grow_table=grow_table, set_variant=set_variant)

    def mesa_y_hub(self):
        store = TableStore(self.tables_path)
        try:
            mesa = store.create_table(
                "Mesa cache 4a", variant="PLO5", big_blind=4.0,
                num_seats=6)
            tid = int(mesa["id"])
            for seat, kind, name in ((1, "rival", "V1"),
                                     (2, "yo", "Heroe"),
                                     (3, "rival", "V3")):
                store.seat_player(tid, seat, kind, name,
                                  stack_bb=100)
        finally:
            store.close()
        hub = FeedHub(advice_sims=50, config_path=None,
                      log_path=None, hand_recorder=None,
                      gear_store=self.gears, **self._callbacks())
        hub.set_mode(tid, "externa")
        return hub, tid

    def send(self, hub, tid, type_, **kw):
        self._seq += 1
        ev = {"table": tid, "session": SESSION, "seq": self._seq,
              "type": type_}
        ev.update(kw)
        status, payload = hub.apply_event(ev)
        self.assertEqual(status, 200, payload)
        return payload

    def act(self, hub, tid, seat, action, amount=None):
        kw = {"hand_id": GAMEID, "seat": seat, "action": action}
        if amount is not None:
            kw["amount"] = amount
        return self.send(hub, tid, "action", **kw)

    def hasta_turno_del_heroe(self, hub, tid):
        """Snapshot + mano hasta el check gratis de la BB
        (héroe, asiento 2): devuelve el consejo del payload
        del evento que le da el turno."""
        seats = [
            {"seat": 1, "kind": "rival", "name": "V1",
             "stack": 400.0},
            {"seat": 2, "kind": "yo", "name": "Heroe",
             "stack": 400.0},
            {"seat": 3, "kind": "rival", "name": "V3",
             "stack": 400.0},
        ]
        self.send(hub, tid, "snapshot", variant="PLO5", bb=4.0,
                  sb=2.0, seats=seats)
        self.send(hub, tid, "hand_start", hand_id=GAMEID,
                  button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["Kh", "Qc", "8h", "5d", "4c"])
        self.act(hub, tid, 1, "post", 2.0)
        self.act(hub, tid, 2, "post", 4.0)
        self.act(hub, tid, 3, "call", 4.0)
        payload = self.act(hub, tid, 1, "call", 2.0)
        advice = payload.get("advice")
        self.assertIsNotNone(advice, payload)
        self.assertTrue(advice["available"], advice)
        return advice


class TestCacheConsejo4a(Base):
    def test_mismo_estado_no_recalcula_y_sirve_el_mismo(self):
        hub, tid = self.mesa_y_hub()
        del_payload = self.hasta_turno_del_heroe(hub, tid)
        contador = ContadorSims().instalar()
        try:
            res = hub.advice(tid)
            self.assertTrue(res["available"], res)
            # El estado no cambió desde el cálculo que viajó en
            # el payload: ni UNA simulación nueva.
            self.assertEqual(contador.calls, 0,
                             "se recalculó el Monte Carlo con el "
                             "mismo estado")
            # Y el consejo servido es EL MISMO.
            self.assertEqual(res["decision"]["action"],
                             del_payload["decision"]["action"])
            self.assertEqual(res["decision"]["amount"],
                             del_payload["decision"]["amount"])
            self.assertEqual(res["equity"],
                             del_payload["equity"])
            # Otra lectura más: sigue sin recalcular.
            res2 = hub.advice(tid)
            self.assertEqual(contador.calls, 0)
            self.assertEqual(res2["decision"],
                             res["decision"])
        finally:
            contador.quitar()

    def test_otros_sims_si_recalculan(self):
        hub, tid = self.mesa_y_hub()
        self.hasta_turno_del_heroe(hub, tid)
        contador = ContadorSims().instalar()
        try:
            res = hub.advice(tid, sims=999)
            self.assertTrue(res["available"], res)
            self.assertGreater(contador.calls, 0,
                               "con otros sims debió recalcular")
        finally:
            contador.quitar()

    def test_cambio_de_marcha_si_recalcula(self):
        hub, tid = self.mesa_y_hub()
        # Punto de partida fijado a mano (2026-12-23): el
        # cambio de marcha que se mide es BASE_C1 -> SUELTO.
        # El default solo cambió a SUELTO por orden del
        # Ingeniero el 2026-12-23; sin amarrar el arranque en
        # BASE_C1, el «cambio» sería a la misma marcha que ya
        # trae el asiento y no habría nada que recalcular.
        self.gears.set_selection(tid, 2, "BASE_C1")
        self.hasta_turno_del_heroe(hub, tid)
        contador = ContadorSims().instalar()
        try:
            self.gears.set_selection(tid, 2, "SUELTO")
            res = hub.advice(tid)
            self.assertTrue(res["available"], res)
            self.assertGreater(contador.calls, 0,
                               "con otra marcha debió recalcular")
            self.assertEqual(res.get("gear"), "SUELTO")
        finally:
            contador.quitar()

    def test_estado_nuevo_si_recalcula(self):
        hub, tid = self.mesa_y_hub()
        self.hasta_turno_del_heroe(hub, tid)
        contador = ContadorSims().instalar()
        try:
            # El héroe pasa; flop; la SB pasa y el turno vuelve
            # al héroe en un estado NUEVO: el camino recalcula.
            self.act(hub, tid, 2, "check")
            self.send(hub, tid, "board", hand_id=GAMEID,
                      street="flop", boards=[["8s", "Jc", "Th"]])
            payload = self.act(hub, tid, 1, "check")
            self.assertGreater(contador.calls, 0,
                               "con estado nuevo debió recalcular")
            advice = payload.get("advice")
            self.assertIsNotNone(advice, payload)
            self.assertTrue(advice["available"], advice)
            self.assertEqual(advice["street"], "flop")
            # Y el estado nuevo también queda en caché.
            contador.calls = 0
            res = hub.advice(tid)
            self.assertEqual(contador.calls, 0)
            self.assertEqual(res["decision"]["action"],
                             advice["decision"]["action"])
        finally:
            contador.quitar()


if __name__ == "__main__":
    unittest.main()
