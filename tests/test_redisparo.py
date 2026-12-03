"""Re-disparo del consejo en vivo (docs/redisparo_consejo.md).

Familia de pruebas de la rama ``redisparo-consejo``: la secuencia
multi-decisión por variante (check → subida → consejo; pago →
subida → consejo) y la unión con pantallas mudas (E2: el consejo
debe volver por avance o por vencimiento; E1 sin regresión:
mayoría, alarmas de discrepancia y voto tardío intactos).

El harness es el de las reproducciones del hallazgo
(``repro_redisparo.py`` / ``repro_union.py``): mesa real en
sqlite temporal, sesión real y FeedHub con 50 sims por consejo.
"""

import gc
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import feed_core  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from feed_union import UNION_PENDING_TIMEOUT_S  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402

ACTIONS = ("CHECK", "CALL", "FOLD", "RAISE", "BET")

HERO_CARDS = {
    "PLO5": ["As", "5d", "9c", "8s", "4h"],
    "PLO6": ["As", "5d", "9c", "8s", "4h", "2d"],
    "PLO6_DB": ["As", "5d", "9c", "8s", "4h", "2d"],
    "HOLDEM": ["As", "5d"],
}
BOARD_FLOP = ["Kd", "7c", "3s"]
BOARD2_FLOP = ["Qh", "Jd", "Ts"]


def _board_event(variant):
    if variant.endswith("_DB"):
        return {"type": "board", "street": "flop",
                "boards": [list(BOARD_FLOP), list(BOARD2_FLOP)]}
    return {"type": "board", "street": "flop", "cards": list(BOARD_FLOP)}


class HubCase(unittest.TestCase):
    """Un FeedHub sobre una mesa real en sqlite temporal."""

    def make_hub(self, variant, seats):
        tmp = tempfile.TemporaryDirectory()
        tpath = Path(tmp.name) / "mesas.sqlite"
        sessions = {}

        def get_table(tid):
            s = TableStore(str(tpath))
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

        def bump(tid):
            pass

        def reseat(tid, cast):
            s = TableStore(str(tpath))
            try:
                table = s.get_table(int(tid))
                for row in table["seats"]:
                    if row["kind"] != "empty":
                        s.unseat(int(tid), row["seat"])
                for seat in sorted(cast):
                    c = cast[seat]
                    s.seat_player(int(tid), seat, c["kind"], c["name"],
                                  stack_bb=c["stack"])
            finally:
                s.close()

        def set_stacks(tid, stacks):
            s = TableStore(str(tpath))
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        def set_big_blind(tid, bb):
            s = TableStore(str(tpath))
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(str(tpath))
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        def set_variant(tid, variant):
            s = TableStore(str(tpath))
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        store = TableStore(str(tpath))
        table = store.create_table("Mesa redisparo", variant,
                                   big_blind=1.0, num_seats=6)
        tid = int(table["id"])
        for seat, kind, name in seats:
            store.seat_player(tid, seat, kind, name, stack_bb=100)
        store.close()
        hub = FeedHub(get_table=get_table, get_session=get_session,
                      reset_session=reset_session, get_photo=get_photo,
                      bump=bump, reseat=reseat, set_stacks=set_stacks,
                      set_big_blind=set_big_blind, grow_table=grow_table,
                      set_variant=set_variant, advice_sims=50,
                      config_path=None, log_path=None, hand_recorder=None,
                      gear_store=GearStore(config_path=None))
        hub.set_mode(tid, "externa")
        self.addCleanup(tmp.cleanup)
        return hub, tid, get_table, get_session

    def post(self, hub, tid, ev, *, session="s1", seqs=None,
             screen=None):
        """Un evento al hub; ``seqs`` lleva el seq por sesión."""
        if seqs is not None:
            seqs[session] = seqs.get(session, 0) + 1
            seq = seqs[session]
        else:
            seq = 1
        ev = dict(ev, table=tid, session=session, seq=seq)
        if screen is not None:
            ev["source_screen"] = screen
        status, payload = hub.apply_event(ev)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"), payload)
        return payload

    def assert_advice_available(self, hub, tid, *, hero_seat=None):
        adv = hub.advice(tid, hero_seat=hero_seat) \
            if hero_seat is not None else hub.advice(tid)
        self.assertTrue(adv.get("available"), adv)
        dec = adv.get("decision") or {}
        self.assertIn(dec.get("action"), ACTIONS, adv)
        self.assertIn("equity", adv)
        return adv


class TestMultidecision(HubCase):
    """check → subida → consejo; pago → subida → consejo.

    La escalera del hallazgo, por variante, con UN solo
    alimentador (source_screen «A»: la unión de un flujo aplica
    al instante, como siempre).
    """

    def run_sequence(self, variant, *, torneo=False, classic=False):
        seats = [(1, "yo", "Heroe"), (2, "rival", "R1"),
                 (3, "rival", "R2")]
        hub, tid, _gt, _gs = self.make_hub(variant, seats)
        seqs = {}
        screen = None if classic else "A"

        def post(ev):
            return self.post(hub, tid, ev, session="s1",
                             seqs=seqs, screen=screen)

        snap = {"type": "snapshot", "variant": variant, "big_blind": 1.0,
                "seats": [{"seat": 1, "kind": "yo", "name": "Heroe",
                           "stack": 100.0},
                          {"seat": 2, "kind": "rival", "name": "R1",
                           "stack": 100.0},
                          {"seat": 3, "kind": "rival", "name": "R2",
                           "stack": 100.0}],
                "hand": None}
        if torneo:
            # El contexto de torneo vive en el SNAPSHOT (el
            # hand_start no lo declara): formato + bloque.
            snap["format"] = "torneo"
            snap["tournament"] = {"players_remaining": 6,
                                  "places_paid": 2,
                                  "prizes_buyins": [3.0, 1.8]}
        post(snap)
        post({"type": "hand_start", "hand_id": "h-1", "button": 3,
              "hand_kind": "normal"})
        post({"type": "action", "seat": 1, "action": "post",
              "amount": 0.5})
        post({"type": "action", "seat": 2, "action": "post",
              "amount": 1.0})
        post({"type": "hero_cards", "seat": 1,
              "cards": HERO_CARDS[variant]})
        post({"type": "action", "seat": 3, "action": "call",
              "amount": 1.0})
        post({"type": "action", "seat": 1, "action": "call",
              "amount": 0.5})
        post({"type": "action", "seat": 2, "action": "check"})
        post(_board_event(variant))
        # Flop, turno del héroe: hay consejo antes de actuar.
        first = self.assert_advice_available(hub, tid)
        post({"type": "action", "seat": 1, "action": "check"})
        # El rival sube detrás y el otro paga: el consejo vuelve.
        post({"type": "action", "seat": 2, "action": "raise",
              "amount": 3.0})
        post({"type": "action", "seat": 3, "action": "call",
              "amount": 3.0})
        second = self.assert_advice_available(hub, tid)
        post({"type": "action", "seat": 1, "action": "call",
              "amount": 3.0})
        # Escalera: el rival vuelve a subir a 9.0, el otro
        # foldea: el consejo vuelve otra vez.
        post({"type": "action", "seat": 2, "action": "raise",
              "amount": 9.0})
        post({"type": "action", "seat": 3, "action": "fold"})
        third = self.assert_advice_available(hub, tid)
        return first, second, third

    def test_plo5(self):
        self.run_sequence("PLO5")

    def test_plo6(self):
        self.run_sequence("PLO6")

    def test_plo6_doble_board(self):
        first, _second, _third = self.run_sequence("PLO6_DB")
        self.assertTrue(first.get("double_board"))
        self.assertIsNotNone(first.get("equity_board1"))
        self.assertIsNotNone(first.get("equity_board2"))

    def test_torneo_icm_encima(self):
        _first, second, _third = self.run_sequence("PLO5", torneo=True)
        # La capa ICM está encima: el consejo trae su bloque.
        self.assertIn("tournament", second, second)

    def test_holdem_por_herencia(self):
        # Hold'em no tiene piezas propias en el arreglo: la
        # votación es agnóstica a la variante y el consejo sale
        # de su cerebro por la rama de siempre.
        first, _second, _third = self.run_sequence("HOLDEM")
        self.assertEqual(first.get("variant"), "HOLDEM")

    def test_plo5_camino_clasico_sin_source_screen(self):
        # El camino de UN alimentador de siempre (sin unión)
        # re-dispara igual: control de que el arreglo no tocó
        # esa ruta.
        self.run_sequence("PLO5", classic=True)


# ----------------------------------------------------------------------
# Unión multialimentador (3 pantallas A/B/C, PLO5)
# ----------------------------------------------------------------------

UNION_HERO_CARDS = {
    "A": ["As", "5d", "9c", "8s", "4h"],
    "B": ["Qs", "Js", "Ts", "9d", "8d"],
    "C": ["7d", "6d", "5c", "4c", "3d"],
}
UNION_BOARD = ["Kd", "7c", "3s"]
# Índices del flujo público (0 = hand_start): 8 check héroe flop,
# 9 check asiento 2, 10 check asiento 3, 11 subida asiento 4 a 3.0,
# 12 pago héroe 3.0, 13 pago asiento 2, 14 fold asiento 3,
# 15 subida asiento 4 a 9.0, 16 pago héroe 6.0, 17 fold asiento 2.
UNION_PUBLIC = [
    {"type": "hand_start", "hand_id": "h-u1", "button": 4,
     "hand_kind": "normal"},
    {"type": "action", "seat": 1, "action": "post", "amount": 0.5},
    {"type": "action", "seat": 2, "action": "post", "amount": 1.0},
    {"type": "action", "seat": 3, "action": "call", "amount": 1.0},
    {"type": "action", "seat": 4, "action": "call", "amount": 1.0},
    {"type": "action", "seat": 1, "action": "call", "amount": 0.5},
    {"type": "action", "seat": 2, "action": "check"},
    {"type": "board", "street": "flop", "cards": list(UNION_BOARD)},
    {"type": "action", "seat": 1, "action": "check"},
    {"type": "action", "seat": 2, "action": "check"},
    {"type": "action", "seat": 3, "action": "check"},
    {"type": "action", "seat": 4, "action": "raise", "amount": 3.0},
    {"type": "action", "seat": 1, "action": "call", "amount": 3.0},
    {"type": "action", "seat": 2, "action": "call", "amount": 3.0},
    {"type": "action", "seat": 3, "action": "fold"},
    {"type": "action", "seat": 4, "action": "raise", "amount": 9.0},
    {"type": "action", "seat": 1, "action": "call", "amount": 6.0},
    {"type": "action", "seat": 2, "action": "fold"},
]


class TestUnion(HubCase):
    def make_union(self):
        seats = [(1, "yo", "Heroe"), (2, "compañero", "B"),
                 (3, "compañero", "C"), (4, "rival", "R")]
        hub, tid, get_table, get_session = self.make_hub("PLO5", seats)
        seqs = {"A": 0, "B": 0, "C": 0}

        def snap_for(screen):
            yo = {"A": 1, "B": 2, "C": 3}[screen]
            rows = []
            for seat, name in ((1, "Heroe"), (2, "B"), (3, "C"),
                               (4, "R")):
                kind = ("yo" if seat == yo else
                        "compañero" if seat in (1, 2, 3) else "rival")
                rows.append({"seat": seat, "kind": kind, "name": name,
                             "stack": 100.0})
            return {"type": "snapshot", "variant": "PLO5",
                    "big_blind": 1.0, "seats": rows, "hand": None}

        def post(screen, ev):
            seqs[screen] += 1
            ev = dict(ev, table=tid, session=f"ses-{screen}",
                      seq=seqs[screen], source_screen=screen)
            status, payload = hub.apply_event(ev)
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("ok"), payload)
            return payload

        for sc in ("A", "B", "C"):
            post(sc, snap_for(sc))
        for sc in ("A", "B", "C"):
            post(sc, UNION_PUBLIC[0])
        for sc in ("A", "B", "C"):
            post(sc, {"type": "hero_cards",
                      "seat": {"A": 1, "B": 2, "C": 3}[sc],
                      "cards": UNION_HERO_CARDS[sc]})
        return hub, tid, get_table, get_session, post, seqs

    def turn_canonico(self, get_table, get_session, tid):
        return get_session(get_table(tid)).turn_seat

    def slot_de(self, hub, tid, index):
        for slot in hub.status(tid)["union"]["slots"]:
            if slot["index"] == index:
                return slot
        return None

    def test_e1_todo_reportado_redispara_sin_regresion(self):
        hub, tid, gt, gs, post, _seqs = self.make_union()
        for idx, ev in enumerate(UNION_PUBLIC[1:], start=1):
            for sc in ("A", "B", "C"):
                post(sc, ev)
            if idx == 11:
                # La subida a 3.0 se aplicó por mayoría y el
                # turno canónico es el héroe: hay consejo.
                self.assertEqual(
                    self.turn_canonico(gt, gs, tid), 1)
                self.assert_advice_available(hub, tid, hero_seat=1)
            if idx == 15:
                self.assertEqual(
                    self.turn_canonico(gt, gs, tid), 1)
                self.assert_advice_available(hub, tid, hero_seat=1)
        union = hub.status(tid)["union"]
        self.assertTrue(all(s["applied"] for s in union["slots"]),
                        union["slots"])
        self.assertEqual(union["alarms"], [])

    def test_e2_avance_resuelve_slots_anteriores(self):
        # B y C se quedan mudas tras el check del héroe en el
        # flop (índice 8): solo A reporta del 9 en adelante. El
        # tope de vencimiento se sube en esta prueba para que
        # SOLO el avance pueda resolver: nada caduca aquí.
        self.addCleanup(setattr, feed_core,
                        "UNION_PENDING_TIMEOUT_S",
                        UNION_PENDING_TIMEOUT_S)
        feed_core.UNION_PENDING_TIMEOUT_S = 3600.0
        hub, tid, gt, gs, post, _seqs = self.make_union()
        for idx in range(1, 9):
            for sc in ("A", "B", "C"):
                post(sc, UNION_PUBLIC[idx])
        # Índice 9 (check asiento 2): solo A → pendiente.
        payload = post("A", UNION_PUBLIC[9])
        self.assertTrue(payload.get("union_pending"), payload)
        self.assertIsNotNone(self.slot_de(hub, tid, 9))
        self.assertFalse(self.slot_de(hub, tid, 9)["applied"])
        # Índice 10 (check asiento 3): el voto de A resuelve
        # ANTES el slot 9 (primera recibida, sin mayoría) y el
        # turno canónico avanza al asiento 3.
        post("A", UNION_PUBLIC[10])
        self.assertTrue(self.slot_de(hub, tid, 9)["applied"])
        self.assertEqual(self.turn_canonico(gt, gs, tid), 3)
        # Índice 11 (subida a 3.0): resuelve el 10 y deja la
        # subida pendiente; el turno canónico queda en el 4.
        payload = post("A", UNION_PUBLIC[11])
        self.assertTrue(self.slot_de(hub, tid, 10)["applied"])
        self.assertTrue(payload.get("union_pending"), payload)
        self.assertEqual(self.turn_canonico(gt, gs, tid), 4)
        self.assertFalse(hub.advice(tid, hero_seat=1)["available"])

    def test_e2_vencimiento_resuelve_tras_timeout(self):
        hub, tid, gt, gs, post, _seqs = self.make_union()
        # Sin hilo en esta prueba (lo determinista es el barrido
        # explícito): el hilo tiene su propia prueba.
        hub._ensure_union_sweeper = lambda: None
        for idx in range(1, 11):
            for sc in ("A", "B", "C"):
                post(sc, UNION_PUBLIC[idx])
        payload = post("A", UNION_PUBLIC[11])
        self.assertTrue(payload.get("union_pending"), payload)
        self.assertFalse(hub.advice(tid, hero_seat=1)["available"])
        # El slot joven NO se resuelve con el barrido.
        barrido = hub.resolver_slots_vencidos(tid)
        self.assertEqual(barrido["resolved"], [])
        self.assertFalse(self.slot_de(hub, tid, 11)["applied"])
        # Envejecido más allá del tope, el barrido lo resuelve
        # (primera recibida) y el consejo vuelve.
        union = hub._feed(tid).union
        slot = union.slots[("h-u1", 11)]
        slot.created_at -= UNION_PENDING_TIMEOUT_S + 5.0
        barrido = hub.resolver_slots_vencidos(tid)
        self.assertEqual(len(barrido["resolved"]), 1)
        self.assertEqual(barrido["resolved"][0]["index"], 11)
        self.assertTrue(self.slot_de(hub, tid, 11)["applied"])
        self.assertEqual(self.turn_canonico(gt, gs, tid), 1)
        self.assert_advice_available(hub, tid, hero_seat=1)

    def test_e2_hilo_barredor_desatasca_sin_nadie(self):
        # El caso automático: la subida queda pendiente, nadie
        # manda nada más y nadie pregunta — el hilo barredor
        # la resuelve solo y el consejo aparece. El sondeo mira
        # el ESTADO (que no barre): solo el hilo puede moverlo.
        hub, tid, gt, gs, post, _seqs = self.make_union()
        for idx in range(1, 11):
            for sc in ("A", "B", "C"):
                post(sc, UNION_PUBLIC[idx])
        payload = post("A", UNION_PUBLIC[11])
        self.assertTrue(payload.get("union_pending"), payload)
        thread = hub._union_sweeper_thread
        self.assertIsNotNone(thread)
        self.assertTrue(thread.daemon)
        deadline = time.monotonic() + 20.0
        aplicado = False
        while time.monotonic() < deadline:
            slot = self.slot_de(hub, tid, 11)
            if slot is not None and slot["applied"]:
                aplicado = True
                break
            time.sleep(0.5)
        self.assertTrue(aplicado, "el hilo no resolvió la subida")
        self.assertEqual(self.turn_canonico(gt, gs, tid), 1)
        self.assert_advice_available(hub, tid, hero_seat=1)

    def test_e1_mayoria_y_alarma_de_discrepancia(self):
        hub, tid, gt, gs, post, _seqs = self.make_union()
        for idx in range(1, 11):
            for sc in ("A", "B", "C"):
                post(sc, UNION_PUBLIC[idx])
        # La subida: A y C dicen 3.0; B dice 3.5. Manda la
        # mayoría (3.0) y la versión de B queda como alarma.
        post("A", dict(UNION_PUBLIC[11]))
        post("B", dict(UNION_PUBLIC[11], amount=3.5))
        payload = post("C", dict(UNION_PUBLIC[11]))
        self.assertTrue(payload.get("applied"), payload)
        snap = gs(gt(tid)).snapshot()
        self.assertEqual(snap["current_bet"], 3.0)
        kinds = [a["kind"] for a in hub.status(tid)["union"]["alarms"]]
        self.assertIn("dato_publico_discrepa", kinds)
        self.assertEqual(self.turn_canonico(gt, gs, tid), 1)

    def test_voto_tardio_alarma_sin_reaplicar(self):
        hub, tid, gt, gs, post, _seqs = self.make_union()
        for idx in range(1, 11):
            for sc in ("A", "B", "C"):
                post(sc, UNION_PUBLIC[idx])
        post("A", dict(UNION_PUBLIC[11]))
        post("B", dict(UNION_PUBLIC[11]))
        feed = hub._feed(tid)
        last_seq_antes = feed.last_seq
        self.assertEqual(self.turn_canonico(gt, gs, tid), 1)
        # C llega tarde con otra versión (3.5): alarma, no
        # reaplicación — el turno y el seq canónico no se mueven.
        payload = post("C", dict(UNION_PUBLIC[11], amount=3.5))
        self.assertTrue(payload.get("union_discrepancy"), payload)
        self.assertFalse(payload.get("applied"), payload)
        self.assertEqual(feed.last_seq, last_seq_antes)
        self.assertEqual(self.turn_canonico(gt, gs, tid), 1)
        snap = gs(gt(tid)).snapshot()
        self.assertEqual(snap["current_bet"], 3.0)
        kinds = [a["kind"] for a in hub.status(tid)["union"]["alarms"]]
        self.assertIn("dato_publico_discrepa", kinds)

    def test_hilo_barredor_muere_con_el_hub(self):
        # Un hilo por hub, y muere con él: el hilo solo guarda
        # un weakref, así que al soltar el hub debe apagarse
        # solo en pocos segundos (no acumula hilos en tests).
        def _hilo_huerfano():
            hub, tid, _gt, _gs, post, _seqs = self.make_union()
            for idx in range(1, 9):
                for sc in ("A", "B", "C"):
                    post(sc, UNION_PUBLIC[idx])
            post("A", UNION_PUBLIC[9])  # pendiente → arranca el hilo
            return hub._union_sweeper_thread

        thread = _hilo_huerfano()
        self.assertIsNotNone(thread)
        gc.collect()
        deadline = time.monotonic() + 10.0
        while thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertFalse(thread.is_alive(),
                         "el hilo barredor siguió vivo sin su hub")
        self.assertLessEqual(threading.active_count(), 50)


class TestVoteSlot(unittest.TestCase):
    def test_edad_y_vencimiento(self):
        from feed_union import VoteSlot

        slot = VoteSlot("h-1", 0)
        self.assertFalse(slot.is_expired())
        self.assertGreaterEqual(slot.age_seconds(), 0.0)
        slot.add_vote("fp", {"type": "action"}, "s1")
        self.assertFalse(slot.is_expired())
        slot.created_at -= UNION_PENDING_TIMEOUT_S + 1.0
        self.assertTrue(slot.is_expired())
        self.assertGreater(slot.status()["age_s"],
                           UNION_PENDING_TIMEOUT_S)


if __name__ == "__main__":
    unittest.main()
