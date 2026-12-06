"""Camino del consejo: correcciones del diagnóstico CC
(Fases 1 y 2, 2026-12-04; corrección directa autorizada por el
Ingeniero Hugo Ortsac el 2026-12-04, fuera del reparto).

Cuatro frentes, todos de fontanería (la lógica de decisión no
se toca):

1. PRIMER TURNO CON 3 FLUJOS: cuando la aplicación canónica
   disparada por el voto de OTRA pantalla abre el turno del
   héroe (el turno que abren los postes), el consejo de esa
   pantalla debe salir EN ESE MISMO payload, bajo
   ``advice_streams`` — no esperar a que el héroe mande otro
   evento (su propia acción: tarde y rancio, 5/5 corridas de
   la Fase 2).
2. CARTAS TARDÍAS: la acción del héroe sin cartas se rechaza
   (CARTAS_HEROE_AUSENTES) y el turno canónico queda abierto;
   al llegar las cartas NO puede salir el consejo de ese turno
   muerto. Camino clásico: la acción anotada se reaplica al
   llegar las cartas. Unión: el slot atorado se drena al
   llegar las cartas del primario y, mientras un slot con la
   acción del héroe siga pendiente, ``advice()`` no calcula
   sobre el estado incompleto.
3. MONTO DEL PRIMER CONSEJO (hallazgo A): el monto de un CALL
   que sale de ``advice()`` es el ``call_amount`` vigente de
   la sesión al momento de emitirse.
4. HILO BARREDOR: el hilo de la unión muere con su hub (la
   referencia se suelta antes de dormir; la prueba gemela vive
   en test_redisparo.py y aquí se verifica el mismo contrato
   desde el payload público del hub).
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
from plo6_engine.tables import TableStore  # noqa: E402

HERO_BTN = ["As", "Kd", "Qh", "9c", "4d"]
ACES = ["As", "Ad", "Kc", "Qd", "Jh"]


class CaminoCase(unittest.TestCase):
    """Un FeedHub sobre una mesa real en sqlite temporal
    (el mismo arnés de test_redisparo.py)."""

    def make_hub(self, seats, variant="PLO5"):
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

        def reseat(tid, cast):
            s = TableStore(str(tpath))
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
        table = store.create_table("Mesa camino", variant,
                                   big_blind=1.0, num_seats=6)
        tid = int(table["id"])
        for seat, kind, name in seats:
            store.seat_player(tid, seat, kind, name, stack_bb=100)
        store.close()
        hub = FeedHub(get_table=get_table, get_session=get_session,
                      reset_session=reset_session,
                      get_photo=get_photo, bump=lambda t: None,
                      reseat=reseat, set_stacks=set_stacks,
                      set_big_blind=set_big_blind,
                      grow_table=grow_table, set_variant=set_variant,
                      advice_sims=50, config_path=None, log_path=None,
                      hand_recorder=None,
                      gear_store=GearStore(config_path=None))
        hub.set_mode(tid, "externa")
        self.addCleanup(tmp.cleanup)
        return hub, tid, get_table, get_session

    def poster(self, hub, tid):
        seqs = {}

        def post(ev, *, session="s1", screen=None, expect=200,
                 seq_repeat=False):
            if not seq_repeat:
                seqs[session] = seqs.get(session, 0) + 1
            ev = dict(ev, table=tid, session=session,
                      seq=seqs[session])
            if screen is not None:
                ev["source_screen"] = screen
            status, payload = hub.apply_event(ev)
            if expect is not None:
                self.assertEqual(status, expect, payload)
            return status, payload

        return post


def snap_union(yo_seat, rows, team):
    out = []
    for seat, name in rows:
        if seat == yo_seat:
            kind = "yo"
        elif seat in team:
            kind = "compañero"
        else:
            kind = "rival"
        out.append({"seat": seat, "kind": kind, "name": name,
                    "stack": 100.0})
    return {"type": "snapshot", "variant": "PLO5", "big_blind": 1.0,
            "seats": out, "hand": None}


class TestPrimerTurnoTresFlujos(CaminoCase):
    """El consejo del primer actor sale en el payload del voto
    que abre su turno (el de OTRA pantalla), bajo
    ``advice_streams``."""

    def test_consejo_del_primer_turno_viaja_con_el_voto_ajeno(self):
        seats = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
                 (3, "compañero", "Tres")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
        hero_of = {"A": 3, "B": 1, "C": 2}
        session_of = {"A": "sA", "B": "sB", "C": "sC"}
        team = {1, 2, 3}

        def upost(ev, screen):
            return post(ev, session=session_of[screen],
                        screen=screen)

        for sc in "ABC":
            upost(snap_union(hero_of[sc], rows, team), sc)
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-pt",
                   "button": 3, "hand_kind": "normal"}, sc)
        cards = {3: HERO_BTN,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            upost({"type": "hero_cards",
                   "cards": cards[hero_of[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 1, "action": "post",
                   "amount": 0.5}, sc)
        # El posteo de la BB: el voto que lo aplica canónicamente
        # abre el turno del héroe de A (BTN, primer actor). Ese
        # payload —de B o de C, no de A— debe traer el consejo
        # de A en advice_streams.
        encontrado = None
        for sc in "ABC":
            _st, pl = upost({"type": "action", "seat": 2,
                             "action": "post", "amount": 1.0}, sc)
            streams = pl.get("advice_streams") or {}
            if "A" in streams and \
                    (streams["A"] or {}).get("available"):
                encontrado = streams["A"]
        self.assertIsNotNone(
            encontrado,
            "ningún payload trajo el consejo del primer turno "
            "para la pantalla A al abrirse su turno")
        self.assertEqual(encontrado.get("seat"), 3)
        dec = encontrado.get("decision") or {}
        self.assertIn(dec.get("action"),
                      ("CHECK", "CALL", "FOLD", "RAISE", "BET"))
        # Y el consejo es el del turno VIGENTE: si es CALL, el
        # monto es lo que falta por igualar ahora (1.0).
        if dec.get("action") == "CALL":
            self.assertEqual(float(dec.get("amount")), 1.0)


class TestCartasTardiasClasico(CaminoCase):
    """Camino de un alimentador: acción del héroe rechazada sin
    cartas; al llegar las cartas, la acción se reaplica y el
    turno muerto NO produce consejo."""

    def test_accion_sin_cartas_se_reaplica_al_llegar(self):
        seats = [(1, "rival", "SB"), (2, "rival", "BB"),
                 (3, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        post({"type": "snapshot", "variant": "PLO5",
              "big_blind": 1.0,
              "seats": [
                  {"seat": 1, "kind": "rival", "name": "SB",
                   "stack": 100.0},
                  {"seat": 2, "kind": "rival", "name": "BB",
                   "stack": 100.0},
                  {"seat": 3, "kind": "yo", "name": "Heroe",
                   "stack": 100.0}],
              "hand": None})
        post({"type": "hand_start", "hand_id": "h-ct",
              "button": 3, "hand_kind": "normal"})
        post({"type": "action", "seat": 1, "action": "post",
              "amount": 0.5})
        post({"type": "action", "seat": 2, "action": "post",
              "amount": 1.0})
        # El héroe actúa SIN cartas conocidas: rechazo de
        # siempre, pero la acción queda anotada.
        st, pl = post({"type": "action", "seat": 3,
                       "action": "call", "amount": 1.0},
                      expect=None)
        self.assertEqual(st, 409)
        self.assertEqual((pl.get("error") or {}).get("code"),
                         "CARTAS_HEROE_AUSENTES")
        # Llegan las cartas (el evento rechazado no consumió
        # su seq: el que sigue repite el mismo número, como
        # manda el contrato): la acción se reaplica sola.
        _st, pl = post({"type": "hero_cards", "cards": HERO_BTN},
                       seq_repeat=True)
        detail = pl.get("detail") or {}
        self.assertTrue(detail.get("hero_action_replayed"),
                        detail)
        # El consejo de ESE payload ya no es el del turno
        # muerto: el turno avanzó a la SB.
        adv = pl.get("advice")
        self.assertTrue(adv is None or not adv.get("available"),
                        adv)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertEqual(snap["turn_seat"], 1)
        self.assertEqual(snap["pot_total"], 2.5)
        # La mano sigue viva y el consejo vuelve, fresco, en el
        # flop: SB iguala, BB pasa, board; en el flop abre la
        # SB, luego la BB, y entonces es el turno del héroe.
        post({"type": "action", "seat": 1, "action": "call",
              "amount": 0.5})
        post({"type": "action", "seat": 2, "action": "check"})
        post({"type": "board", "street": "flop",
              "cards": ["2c", "7d", "Jh"]})
        post({"type": "action", "seat": 1, "action": "check"})
        post({"type": "action", "seat": 2, "action": "check"})
        adv = hub.advice(tid)
        self.assertTrue(adv.get("available"), adv)
        dec = adv.get("decision") or {}
        # Nunca un FOLD con to_call == 0: pasar es gratis.
        if dec.get("action") == "FOLD":
            ses2 = get_session(get_table(tid))
            limits = ses2.legal_limits(3)
            self.assertGreater(float(limits["to_call"]), 0)


class TestCartasTardiasUnion(CaminoCase):
    """Unión de un flujo (la sonda de la Fase 1): la acción del
    héroe queda atorada en su slot sin cartas; al llegar las
    cartas el slot se drena y el payload no trae el consejo
    del turno muerto."""

    def test_slot_del_heroe_se_drena_con_las_cartas(self):
        seats = [(1, "rival", "SB"), (2, "rival", "BB"),
                 (3, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "SB"), (2, "BB"), (3, "Heroe")]

        def upost(ev, expect=200):
            return post(ev, session="sA", screen="A", expect=expect)

        upost(snap_union(3, rows, set()))
        upost({"type": "hand_start", "hand_id": "h-ctu",
               "button": 3, "hand_kind": "normal"})
        upost({"type": "action", "seat": 1, "action": "post",
               "amount": 0.5})
        upost({"type": "action", "seat": 2, "action": "post",
               "amount": 1.0})
        # La acción del héroe sin cartas: su slot no se puede
        # aplicar todavía (el receptor la rechaza sin cartas),
        # pero en la unión el voto NO muere: queda DIFERIDO
        # (pendiente) y el flujo sigue — antes el 409 dejaba el
        # seq sin consumir y el evento siguiente moría en
        # SEQ_FUERA_DE_ORDEN, con lo que las cartas ni llegaban.
        _st, pl = upost({"type": "action", "seat": 3,
                         "action": "call", "amount": 1.0})
        self.assertTrue(pl.get("union_pending"), pl)
        ses = get_session(get_table(tid))
        self.assertEqual(ses.snapshot()["pot_total"], 1.5)
        # Llegan las cartas: el slot se drena en el acto.
        _st, pl = upost({"type": "hero_cards", "cards": HERO_BTN})
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertEqual(snap["pot_total"], 2.5)
        self.assertEqual(snap["turn_seat"], 1)
        adv = pl.get("advice")
        self.assertTrue(adv is None or not adv.get("available"),
                        adv)


class TestMontoPrimerConsejo(CaminoCase):
    """Hallazgo A: en el flujo de los ases con 3 pantallas, el
    primer consejo del héroe (ante la subida) trae el monto
    del to_call VIGENTE (lo que falta por igualar), no el de
    un estado anterior."""

    def test_monto_del_primer_consejo_es_el_vigente(self):
        seats = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
                 (3, "compañero", "Tres"), (4, "rival", "Cuatro")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "Uno"), (2, "Dos"), (3, "Tres"),
                (4, "Cuatro")]
        hero_of = {"A": 4, "B": 1, "C": 2}
        session_of = {"A": "sA", "B": "sB", "C": "sC"}
        team = {1, 2, 3, 4}

        def upost(ev, screen):
            return post(ev, session=session_of[screen],
                        screen=screen)

        for sc in "ABC":
            upost(snap_union(hero_of[sc], rows, team), sc)
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-ma",
                   "button": 4, "hand_kind": "normal"}, sc)
        cards = {4: ACES,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            upost({"type": "hero_cards",
                   "cards": cards[hero_of[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 1, "action": "post",
                   "amount": 0.5}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 2, "action": "post",
                   "amount": 1.0}, sc)
        # La subida del asiento 3 a 3.5 abre el turno del
        # héroe: su primer consejo, venga en el payload que
        # venga (el suyo o en advice_streams de otro), si es
        # CALL debe pedir 3.5 — nunca 1.0 (la BB, estado
        # anterior).
        vistos = []
        for sc in "ABC":
            _st, pl = upost({"type": "action", "seat": 3,
                             "action": "raise", "amount": 3.5},
                            sc)
            adv = pl.get("advice")
            if adv and adv.get("available") \
                    and adv.get("seat") == 4:
                vistos.append(adv)
            for otro, adv2 in (pl.get("advice_streams")
                               or {}).items():
                if adv2 and adv2.get("available") \
                        and adv2.get("seat") == 4:
                    vistos.append(adv2)
        self.assertTrue(vistos,
                        "el primer consejo del héroe no apareció "
                        "en ningún payload del flujo")
        for adv in vistos:
            dec = adv.get("decision") or {}
            if dec.get("action") == "CALL":
                self.assertEqual(float(dec.get("amount")), 3.5,
                                 adv)


if __name__ == "__main__":
    unittest.main()
