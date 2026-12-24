"""FRENO ANTE RESUBIDA EN EL CAMINO DE TORNEO DE HOLD'EM
(2026-12-08, Cuadrilla E; docs/freno_torneo_holdem.md).

El freno de Hold'em (Cuadrilla C) vive dentro de
``decide_holdem`` y la memoria de resubida llega por la misma
fuente (``decision_context``) en cash y en torneo: el camino
de torneo comparte ``_holdem_advice`` y solo añade la capa
ICM (``feed_icm.puerta_icm_holdem``) DESPUÉS del cerebro.
Este archivo prueba:

A. La interacción ICM <-> freno, spot por spot, directa
   sobre ``puerta_icm_holdem``:
   - T1: FOLD del freno + desesperación postflop que lo
     resucitaría por equity cruda -> manda el freno, sigue
     FOLD (el criterio asentado).
   - T2: el mismo spot SIN veredicto del freno -> la
     desesperación resucita a CALL (comportamiento de
     siempre, identidad).
   - T3: CALL topado por el freno (CAP) en burbuja con
     equity bajo q* -> la puerta ICM foldea ENCIMA del
     freno (los dos filtros solo quitan igualadas).
   - T4: CAP con igualada bajo el compromiso mínimo de la
     puerta -> la puerta no se evalúa y el CALL queda.
   - T5: desesperación PREFLOP sin freno (el freno nunca
     dispara preflop) -> resucita como siempre.

B. El camino completo del feed en mesa de TORNEO declarada
   (arnés de test_segundas_acciones.py):
   - F1: con el freno ARMADO en el perfil, el spot resubido
     del flop (TT en A-A-7, el patrón HE-1) sale FOLD con
     el veredicto en la explicación y la capa de torneo
     viajando en el consejo.
   - F2: el mismo spot con el freno APAGADO (default): la
     explicación no trae veredicto alguno (identidad).
   - F3: desesperación de punta a punta: héroe con 4 BB,
     resubida all-in del rival en el flop y la equity cruda
     muy sobre el precio — sin el arreglo de la Cuadrilla E
     la capa ICM resucitaba la igualada; con el freno
     armado y el arreglo, el consejo es FOLD y el ajuste
     declara el bloqueo.
"""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_icm  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine import holdem_brain  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402
from plo6_engine.tournament_brain import (  # noqa: E402
    DESPERATION_MIN_REL_EQUITY,
    TournamentContext,
)

SESSION = "sesion-freno-torneo"
GAMEID = "game-freno-torneo-001"


# ---------------------------------------------------------------------
# A. Interacción ICM <-> freno sobre puerta_icm_holdem
# ---------------------------------------------------------------------

def _ex(*, street="flop", equity=0.60, pot_odds=0.25,
        brake=None, relative_equity=None, continue_threshold=0.30):
    ex = {
        "street": street,
        "equity": equity,
        "adjusted_equity": equity,
        "pot_odds": pot_odds,
        "continue_threshold": continue_threshold,
        "relative_equity": relative_equity,
    }
    if brake is not None:
        ex["holdem_reraised_brake"] = brake
    return ex


def _ctx(*, hero_chips, bb=100.0, opps=(1000.0, 1000.0),
         players=6, places=2, prizes=(3.9, 2.1)):
    return TournamentContext(
        players_remaining=players,
        places_paid=places,
        prizes_buyins=prizes,
        hero_stack_chips=hero_chips,
        opponent_stacks_chips=opps,
        big_blind_chips=bb,
    )


class TestInteraccionIcmFreno(unittest.TestCase):
    def test_t1_freno_manda_sobre_desesperacion_postflop(self):
        """FOLD del freno con 3.5 BB y equity cruda (0.60)
        muy sobre el precio puro (0.25): la desesperación
        resucitaría la igualada, pero ante resubida manda
        el freno -> sigue FOLD y el ajuste lo declara."""
        action, amount, info = feed_icm.puerta_icm_holdem(
            action="FOLD", amount=0.0,
            ex=_ex(brake={"verdict": "FOLD", "grade": "SECOND",
                          "strong_outs": 0}),
            to_call=100.0, call_amount=100.0,
            max_additional=250.0, hero_behind=250.0,
            hero_contrib=100.0, pot=400.0,
            tctx=_ctx(hero_chips=350.0))
        self.assertEqual(action, "FOLD")
        self.assertEqual(amount, 0.0)
        self.assertEqual(info["tier"], "desesperación")
        self.assertEqual(info["freno_resubida"], "FOLD")
        self.assertTrue(
            any("NO resucita" in a for a in info["adjustments"]),
            info)

    def test_t2_sin_freno_la_desesperacion_resucita(self):
        """El MISMO spot sin veredicto del freno: la
        desesperación postflop resucita el FOLD a CALL
        (comportamiento histórico, bit a bit)."""
        action, amount, info = feed_icm.puerta_icm_holdem(
            action="FOLD", amount=0.0, ex=_ex(),
            to_call=100.0, call_amount=100.0,
            max_additional=250.0, hero_behind=250.0,
            hero_contrib=100.0, pot=400.0,
            tctx=_ctx(hero_chips=350.0))
        self.assertEqual(action, "CALL")
        self.assertEqual(amount, 100.0)
        self.assertNotIn("freno_resubida", info)
        self.assertTrue(
            any("desesperación postflop" in a
                for a in info["adjustments"]), info)

    def test_t3_puerta_icm_foldea_encima_del_cap(self):
        """CALL topado por el freno (CAP) en plena burbuja
        (quedan 3, cobran 2) comprometiendo el 53% del
        stack con equity 0.30: la puerta ICM evalúa q* y
        foldea ENCIMA del freno — los dos filtros solo
        quitan igualadas."""
        action, amount, info = feed_icm.puerta_icm_holdem(
            action="CALL", amount=800.0,
            ex=_ex(equity=0.30, pot_odds=0.33,
                   brake={"verdict": "CAP", "grade": "SECOND",
                          "strong_outs": 9}),
            to_call=800.0, call_amount=800.0,
            max_additional=1500.0, hero_behind=1500.0,
            hero_contrib=200.0, pot=1600.0,
            tctx=_ctx(hero_chips=1700.0, opps=(2000.0, 2000.0),
                      players=3, places=2))
        self.assertEqual(action, "FOLD")
        self.assertIsNotNone(info["icm"])
        self.assertGreater(info["icm"]["q_star"], 0.30)
        self.assertEqual(info["freno_resubida"], "CAP")

    def test_t4_cap_bajo_compromiso_minimo_queda_call(self):
        """CAP con igualada chica (20% del stack detrás,
        bajo el 40% de la puerta y sin ser all-in): la
        puerta ICM ni se evalúa y el CALL del freno
        queda intacto."""
        action, amount, info = feed_icm.puerta_icm_holdem(
            action="CALL", amount=300.0,
            ex=_ex(equity=0.30, pot_odds=0.20,
                   brake={"verdict": "CAP", "grade": "SECOND",
                          "strong_outs": 9}),
            to_call=300.0, call_amount=300.0,
            max_additional=1500.0, hero_behind=1500.0,
            hero_contrib=100.0, pot=1200.0,
            tctx=_ctx(hero_chips=1600.0, opps=(2000.0, 2000.0),
                      players=3, places=2))
        self.assertEqual(action, "CALL")
        self.assertEqual(amount, 300.0)
        self.assertIsNone(info["icm"])
        self.assertEqual(info["freno_resubida"], "CAP")

    def test_t5_desesperacion_preflop_sin_freno_intacta(self):
        """Preflop el freno nunca dispara (es solo
        postflop): la desesperación preflop resucita el
        FOLD por equity relativa como siempre."""
        action, amount, info = feed_icm.puerta_icm_holdem(
            action="FOLD", amount=0.0,
            ex=_ex(street="preflop", equity=0.40, pot_odds=0.30,
                   relative_equity=DESPERATION_MIN_REL_EQUITY + 0.30),
            to_call=100.0, call_amount=100.0,
            max_additional=250.0, hero_behind=250.0,
            hero_contrib=100.0, pot=300.0,
            tctx=_ctx(hero_chips=350.0))
        self.assertEqual(action, "CALL")
        self.assertEqual(amount, 100.0)
        self.assertNotIn("freno_resubida", info)


# ---------------------------------------------------------------------
# B. Camino del feed en mesa de torneo (arnés de
#    test_segundas_acciones.py)
# ---------------------------------------------------------------------

def _callbacks(tables_path, sessions):
    def get_table(tid):
        s = TableStore(str(tables_path))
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
        s = TableStore(str(tables_path))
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
        s = TableStore(str(tables_path))
        try:
            for seat, stack in stacks.items():
                s.set_stack(int(tid), int(seat), float(stack))
        finally:
            s.close()

    def set_big_blind(tid, bb):
        s = TableStore(str(tables_path))
        try:
            s.set_big_blind(int(tid), float(bb))
        finally:
            s.close()

    def grow_table(tid, n):
        s = TableStore(str(tables_path))
        try:
            s.grow_table(int(tid), int(n))
        finally:
            s.close()

    def set_variant(tid, variant):
        s = TableStore(str(tables_path))
        try:
            s.set_variant(int(tid), variant)
        finally:
            s.close()

    return dict(get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table,
                set_variant=set_variant)


def roster(hero_seat, stacks=(1000.0, 1000.0, 1000.0)):
    out = []
    for i, stack in enumerate(stacks):
        seat = i + 1
        out.append({
            "seat": seat,
            "kind": "yo" if seat == hero_seat else "rival",
            "name": "Hero" if seat == hero_seat else f"V{seat}",
            "stack": stack,
        })
    return out


class FrenoTorneoFeedCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tables_path = Path(self._tmp.name) / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        self._perfil_original = holdem_brain.HOLDEM_PROFILES[
            "EQUILIBRADO"]

    def tearDown(self):
        holdem_brain.HOLDEM_PROFILES["EQUILIBRADO"] = \
            self._perfil_original
        self._tmp.cleanup()

    def armar_freno(self):
        holdem_brain.HOLDEM_PROFILES["EQUILIBRADO"] = replace(
            self._perfil_original, holdem_reraised_brake=True)

    def mesa_torneo(self):
        store = TableStore(self.tables_path)
        try:
            mesa = store.create_table(
                "Mesa freno torneo", variant="HOLDEM",
                big_blind=20.0, num_seats=6)
        finally:
            store.close()
        tid = int(mesa["id"])
        gears = GearStore(config_path=None)
        # Marcha del héroe fijada a mano (2026-12-23): la
        # batería arma el freno sobre el perfil EQUILIBRADO
        # (armar_freno) y a ese perfil solo se llega por la
        # ruta C1 (marcha BASE_C1). La batería nació con el
        # default solo = BASE_C1; el default cambió por orden
        # del Ingeniero el 2026-12-23 (solo = SUELTO, que en
        # Hold'em se traduce a AGRESIVO) y sin amarrar el
        # asiento 2 el consejo saldría del perfil equivocado.
        gears.set_selection(tid, 2, "BASE_C1")
        hub = FeedHub(
            advice_sims=50, config_path=None, log_path=None,
            hand_recorder=None,
            gear_store=gears,
            **_callbacks(self.tables_path, self._sessions))
        hub.set_mode(tid, "externa")
        return tid, hub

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

    def _preflop_limp(self, hub, tid):
        self.act(hub, tid, 1, "post", 10.0)
        self.act(hub, tid, 2, "post", 20.0)
        self.act(hub, tid, 3, "call", 20.0)
        self.act(hub, tid, 1, "call", 10.0)
        self.act(hub, tid, 2, "check")


class TestFrenoEnMesaTorneo(FrenoTorneoFeedCase):
    def _spot_resubido_flop(self, hub, tid, cartas, board):
        self.send(hub, tid, "hand_start", hand_id=GAMEID, button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=cartas)
        self._preflop_limp(hub, tid)
        self.send(hub, tid, "board", hand_id=GAMEID,
                  street="flop", boards=[board])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 40.0)
        self.act(hub, tid, 3, "raise", 120.0)
        return self.act(hub, tid, 1, "fold")

    def test_f1_freno_armado_dispara_en_torneo(self):
        """TT en A-A-7 (el patrón HE-1) en mesa declarada
        torneo: el héroe apuesta el flop, el rival resube
        y el consejo sale FOLD por el freno, con el
        veredicto en la explicación y la capa de torneo
        en el consejo."""
        self.armar_freno()
        tid, hub = self.mesa_torneo()
        self.send(hub, tid, "snapshot", variant="HOLDEM",
                  bb=20.0, sb=10.0, seats=roster(2),
                  format="torneo")
        p = self._spot_resubido_flop(
            hub, tid, ["Ts", "Th"], ["Ac", "Ad", "7s"])
        advice = p.get("advice")
        self.assertIsNotNone(advice, p)
        self.assertTrue(advice["available"], advice)
        decision = advice["decision"]
        self.assertEqual(decision["action"], "FOLD", decision)
        brake = decision["explanation"].get("holdem_reraised_brake")
        self.assertIsNotNone(brake, decision)
        self.assertEqual(brake["verdict"], "FOLD")
        self.assertIn("tournament", advice)

    def test_f2_freno_apagado_identidad_en_torneo(self):
        """El mismo spot con el perfil de siempre (freno
        apagado): la explicación NO trae veredicto del
        freno — el camino de torneo sin armar es el de
        siempre."""
        tid, hub = self.mesa_torneo()
        self.send(hub, tid, "snapshot", variant="HOLDEM",
                  bb=20.0, sb=10.0, seats=roster(2),
                  format="torneo")
        p = self._spot_resubido_flop(
            hub, tid, ["Ts", "Th"], ["Ac", "Ad", "7s"])
        advice = p.get("advice")
        self.assertIsNotNone(advice, p)
        self.assertTrue(advice["available"], advice)
        decision = advice["decision"]
        self.assertNotIn("holdem_reraised_brake",
                         decision["explanation"], decision)
        self.assertIn(decision["action"], ("CALL", "RAISE"),
                      decision)

    def test_f3_desesperacion_no_resucita_ante_resubida(self):
        """Héroe con 80 fichas (4 BB): apuesta 20 en el
        flop A-7-2 con A-K y el rival le resube a 60 — la
        igualada es su vida entera (40). El freno foldea
        por la regla all-in; la capa ICM está en
        desesperación (4.0 BB) y la equity cruda (~0.85)
        cubre de sobra el precio puro (0.25): sin el
        arreglo, la desesperación resucitaba el CALL.
        Con freno + arreglo: FOLD, y el ajuste lo declara."""
        self.armar_freno()
        tid, hub = self.mesa_torneo()
        self.send(hub, tid, "snapshot", variant="HOLDEM",
                  bb=20.0, sb=10.0,
                  seats=roster(2, stacks=(1000.0, 80.0, 1000.0)),
                  format="torneo")
        self.send(hub, tid, "hand_start", hand_id=GAMEID,
                  button=3)
        self.send(hub, tid, "hero_cards", hand_id=GAMEID,
                  cards=["Ah", "Kh"])
        self._preflop_limp(hub, tid)
        self.send(hub, tid, "board", hand_id=GAMEID,
                  street="flop", boards=[["As", "7d", "2c"]])
        self.act(hub, tid, 1, "check")
        self.act(hub, tid, 2, "bet", 20.0)
        self.act(hub, tid, 3, "raise", 60.0)
        p = self.act(hub, tid, 1, "fold")
        advice = p.get("advice")
        self.assertIsNotNone(advice, p)
        self.assertTrue(advice["available"], advice)
        decision = advice["decision"]
        self.assertEqual(decision["action"], "FOLD", decision)
        brake = decision["explanation"].get("holdem_reraised_brake")
        self.assertIsNotNone(brake, decision)
        self.assertEqual(brake["verdict"], "FOLD")
        torneo = advice.get("tournament")
        self.assertIsNotNone(torneo, advice)
        self.assertEqual(torneo["tier"], "desesperación")
        self.assertEqual(torneo["freno_resubida"], "FOLD")
        self.assertTrue(
            any("NO resucita" in a
                for a in torneo["adjustments"]), torneo)


if __name__ == "__main__":
    unittest.main()
