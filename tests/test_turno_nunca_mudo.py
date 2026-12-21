"""NUNCA UN TURNO SIN DECISIÓN (orden del Ingeniero Hugo
Ortsac, vivo 2026-12-08 13:42 CST: «no podemos permitir que a
veces sí tome decisión y a veces no»).

Los tres fallos cazados en la caja el 2026-12-08, reproducidos
con la evidencia de ``/opt/cerebro/data`` (bitácora del feed,
historial de bugs y la tabla ``decisiones`` de
``manos_reales.sqlite``):

1. TURNO MUDO POR EXCEPCIÓN — 19:39:57 UTC, mesa 24: un estado
   reconstruido por snapshot con bote 0 y por_igualar 0 llegó a
   ``advice()`` y ``decide()`` lanzó ``InvalidCardError`` («Bote
   y cantidad por igualar no pueden ser ambos 0»). El consejo
   murió en la excepción: ese turno no produjo NINGUNA acción.

2. CONSEJOS DUPLICADOS Y UNO ILEGAL — mano 921 de mesa 24
   (jugador3, BTN): CUATRO consejos para el mismo spot preflop
   (CALL, RAISE, CALL, CALL en ~24 s) y DOS para el mismo spot
   de flop. La firma anti-duplicados incluye el largo del log
   de acciones y el bote, que PARPADEAN cuando la unión
   re-fusiona el estado entre pantallas (firmas de la bitácora:
   log 7→8→9→10, bote 5.0M→7.5M con el spot idéntico: mismo
   por_igualar, misma apuesta de calle, misma apuesta vigente),
   así que cada parpadeo parecía «otro» consejo; y el registro
   de enviados se LIMPIA con cada snapshot aplicado, con lo que
   ni siquiera la misma firma quedaba frenada. En la APK cada
   SCAction nueva cancela la anterior: el jugador se quedó «sin
   poder mover» a media ejecución de la resubida.

3. FOLD MUERTO EN LA PUERTA — 19:40:49 UTC, mesa 26, jugador1:
   el consejo FOLD llegó a la puerta de envío con el
   por_igualar vivo ya en 0 y la puerta lo TIRÓ sin poner nada
   en su lugar («un FOLD no sale con to_call ≤ 0; sería
   CHECK») — el turno quedó mudo y el jugador picó a mano.

4. RESUBIDA QUE NO SUPERA — ``clip_raise_to_legal`` dejaba
   pasar intacta una «resubida» cuyo total de calle NO supera
   la apuesta vigente cuando el total era justo el all-in del
   héroe (la excepción del all-in corto): una RAISE con añadido
   ≤ por_igualar es inejecutable tal cual.

5. CARTAS DEL HÉROE SOLO EN LAS CONOCIDAS — para el héroe
   primario ``advice()`` leía SOLO ``feed.hero_cards``; si las
   cartas aterrizaron en ``known_cards`` (fusión de la unión,
   migración de asiento) pero no en ``hero_cards``, la puerta
   SIN_CARTAS dejaba el turno mudo en silencio.

La regla de oro que fijan estas pruebas: TODO turno del héroe
produce EXACTAMENTE UNA acción legal ejecutable — la primera
decisión del spot es LA decisión; si el cerebro no puede
decidir, la capa de envío pone el respaldo legal (CHECK si no
hay nada que igualar; FOLD si lo hay) y lo registra ruidoso.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
import plo6_engine.brain as brain_module  # noqa: E402
import plo6_engine.simulator as simulator_module  # noqa: E402
from feed_core import FeedHub, clip_raise_to_legal  # noqa: E402
from gear_core import GearStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402

SESSION = "cc:jugador1"
GAMEID = "261208000000-15299924-0000921-9"
CARTAS_921 = ["9s", "Jh", "Qc", "6s", "9h"]


# =====================================================================
# Arnés del hub (espejo de test_cache_consejo_4a)
# =====================================================================

class ContadorSims:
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


class BaseHub(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tables_path = Path(self._tmp.name) / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        self.gears = GearStore(config_path=None)

    def tearDown(self):
        self._tmp.cleanup()

    def _callbacks(self):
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
                "Mesa turno mudo", variant="PLO5", big_blind=4.0,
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
        """Snapshot + mano hasta la opción de la BB (héroe,
        asiento 2): el consejo del payload que le da el turno."""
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


# =====================================================================
# Fallo 1: el estado en cero no debe matar el turno en la excepción
# =====================================================================

class TestEstadoEnCero(BaseHub):
    def test_snapshot_en_cero_no_lanza_ni_aconseja(self):
        """La foto reconstruida de la 19:39:57 UTC: mano activa,
        turno del héroe, sus cartas conocidas — y bote 0 con
        por_igualar 0 (la foto llegó sin posteos). Antes:
        ``advice()`` lanzaba InvalidCardError y el turno moría
        en la excepción. Ahora: puerta ruidosa, sin consejo y
        SIN excepción (el respaldo lo pone la capa de envío si
        la foto viva confirma el turno: TestRespaldoEmpuje)."""
        hub, tid = self.mesa_y_hub()
        seats = [
            {"seat": 1, "kind": "rival", "name": "V1",
             "stack": 400.0},
            {"seat": 2, "kind": "yo", "name": "Heroe",
             "stack": 400.0},
            {"seat": 3, "kind": "rival", "name": "V3",
             "stack": 400.0},
        ]
        hand = {
            "hand_id": GAMEID, "button": 3, "street": "preflop",
            "pot_carried": 0.0, "current_bet": 0.0,
            "turn_seat": 2, "last_raise_size": None,
            "hand_number": 5, "board": [],
            "known_cards": {"2": ["Kh", "Qc", "8h", "5d", "4c"]},
            "seats_state": [
                {"seat": s, "stack": 400.0, "street_bet": 0.0,
                 "folded": False} for s in (1, 2, 3)],
        }
        self.send(hub, tid, "snapshot", variant="PLO5", bb=4.0,
                  sb=2.0, seats=seats, hand=hand)
        res = hub.advice(tid)
        self.assertFalse(res["available"], res)
        self.assertIn("0", res["note"])


# =====================================================================
# Fallo 2 (raíz en el hub): el parpadeo no debe recalcular el consejo
# =====================================================================

class TestParpadeoMismoSpot(BaseHub):
    def test_parpadeo_de_bote_y_log_sirve_el_mismo_consejo(self):
        """La secuencia de la 921 en el hub: el spot del héroe
        NO cambia (mismo por_igualar, misma apuesta de calle y
        vigente, mismas cartas y board) pero el bote «salta» y
        el log crece con una acción fantasma re-fusionada.
        Antes: la firma cambiaba (bote + largo del log) y el
        Monte Carlo se recalculaba con otra semilla — el consejo
        podía salir CALL y luego RAISE para el MISMO turno.
        Ahora: el primer consejo del spot ES el consejo del
        spot; ni una simulación más."""
        hub, tid = self.mesa_y_hub()
        primero = self.hasta_turno_del_heroe(hub, tid)
        contador = ContadorSims().instalar()
        try:
            sesion = self._sessions[tid]
            # El parpadeo de la unión: el bote reconstruido salta
            # y el log gana una copia de una acción ya conocida.
            sesion.pot_carried = sesion.pot_carried + 3.0
            sesion.action_log.append(
                {"seq": len(sesion.action_log), "seat": 3,
                 "action": "call", "street": "preflop",
                 "amount": 4.0})
            res = hub.advice(tid)
        finally:
            contador.quitar()
        self.assertTrue(res["available"], res)
        self.assertEqual(contador.calls, 0,
                         "el parpadeo recalculó el Monte Carlo "
                         "del mismo spot")
        self.assertEqual(res["decision"]["action"],
                         primero["decision"]["action"])
        self.assertEqual(res["decision"]["amount"],
                         primero["decision"]["amount"])
        self.assertEqual(res["equity"], primero["equity"])


# =====================================================================
# Fallo 5: cartas del héroe solo en las conocidas
# =====================================================================

class TestCartasDesdeConocidas(BaseHub):
    def test_heroe_con_cartas_solo_en_conocidas_si_aconseja(self):
        """Las cartas del primario aterrizaron en known_cards
        (fusión/migración) pero hero_cards quedó vacío: antes
        la puerta SIN_CARTAS dejaba el turno mudo; ahora el
        consejo usa las cartas conocidas del propio héroe."""
        hub, tid = self.mesa_y_hub()
        primero = self.hasta_turno_del_heroe(hub, tid)
        feed = hub._feeds[tid]
        self.assertTrue(feed.known_cards.get(2))
        feed.hero_cards = []
        res = hub.advice(tid)
        self.assertTrue(res["available"], res)
        self.assertEqual(res["decision"]["action"],
                         primero["decision"]["action"])


# =====================================================================
# Arnés del envío (espejo de test_fix_servidor_consejo)
# =====================================================================

class FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class FakePanel:
    def __init__(self, mapping, por_dispositivo=None):
        self.mapping = mapping
        self.por_dispositivo = por_dispositivo or {}

    def assignment_for_letter(self, table_id, letra):
        usuario = self.mapping.get((int(table_id), str(letra)))
        if usuario is None:
            return None
        return {"usuario": usuario, "letra": letra}

    def assignment_for_device_on(self, device, table_id):
        letra = self.por_dispositivo.get(
            (int(table_id), str(device)))
        if letra is None:
            return None
        return {"letra": letra}


class _BaseEnvio(unittest.TestCase):
    """Aísla los registros en memoria del envío entre pruebas
    (incluido el registro de turnos, si existe)."""

    NOMBRES = ("_CONSEJOS_ENVIADOS", "_ULTIMO_CONSEJO_PANTALLA",
               "_FOTO_ENVIO", "_RESYNC_PENDIENTE",
               "_ULTIMO_CONSEJO", "_TURNOS_ENVIADOS")

    def setUp(self):
        self._guardados = {}
        for nombre in self.NOMBRES:
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                self._guardados[nombre] = dict(d)
                d.clear()
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self._old_feed = feed_server._FEED
        self._old_photo = feed_server._photo
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel
        feed_server._FEED = self._old_feed
        feed_server._photo = self._old_photo
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre, None)
            if isinstance(d, dict):
                d.clear()
                d.update(valor)


class _FeedGuion:
    """El «hub» del envío: advice() devuelve el consejo que el
    guion de la prueba pone como vigente (como hacía el hub
    vivo entre parpadeo y parpadeo de la 921)."""

    def __init__(self):
        self.vigente = None

    def advice(self, table_id, hero_seat=None):
        return self.vigente


def _photo921(acciones=7, pot=5_000_000.0):
    """La foto del spot preflop de la mano 921 (fichas del
    tráfico): héroe asiento 2 con 500,000 aportados, apuesta
    vigente 3,000,000, por_igualar 2,500,000. Lo único que
    cambia entre una foto y la siguiente es el largo del log
    y el bote — el parpadeo de la unión."""
    seats = [
        {"seat": 1, "folded": False, "to_call": 0.0,
         "street_bet": 2_500_000.0, "stack": 20_000_000.0},
        {"seat": 2, "folded": False, "to_call": 2_500_000.0,
         "street_bet": 500_000.0, "stack": 17_500_000.0},
        {"seat": 3, "folded": False, "to_call": 0.0,
         "street_bet": 3_000_000.0, "stack": 15_000_000.0},
    ]
    return {"hand": {
        "hand_number": 921, "hand_active": True,
        "street": "preflop", "pot_total": pot,
        "current_bet": 3_000_000.0, "boards": [],
        "action_log": [{"seat": 1}] * acciones,
        "seats": seats,
    }}


class Test921UnSoloConsejoPorTurno(_BaseEnvio):
    def setUp(self):
        super().setUp()
        feed_server._PANEL = FakePanel({(24, "A"): "jugador3"})
        self.feed = _FeedGuion()
        feed_server._FEED = self.feed
        self.foto = None
        feed_server._photo = lambda tid: self.foto

    def _envia(self, advice, foto):
        self.feed.vigente = advice
        self.foto = foto
        firma = feed_server._firma_consejo(advice, foto)
        self.assertIsNotNone(firma)
        feed_server._anotar_foto_envio(24, foto)
        feed_server._cc_send_advice(24, "A", advice, firma=firma)

    def test_la_secuencia_de_la_921_sale_una_sola_vez(self):
        """CALL, RAISE, CALL, CALL para el MISMO spot (así
        salieron en vivo): solo puede salir el primero. Los
        demás son el mismo turno aunque la firma parpadee."""
        pasos = [
            ({"action": "CALL", "amount": 2_500_000.0},
             _photo921(acciones=7, pot=5_000_000.0)),
            ({"action": "RAISE", "amount": 7_500_000.0},
             _photo921(acciones=8, pot=7_500_000.0)),
            ({"action": "CALL", "amount": 2_500_000.0},
             _photo921(acciones=9, pot=7_500_000.0)),
            ({"action": "CALL", "amount": 2_500_000.0},
             _photo921(acciones=10, pot=7_500_000.0)),
        ]
        for decision, foto in pasos:
            advice = {"available": True, "seat": 2,
                      "street": "preflop", "decision": decision}
            self._envia(advice, foto)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "CALL")
        self.assertEqual(decision["amount"], 2_500_000.0)

    def test_otro_spot_si_sale(self):
        """El freno es por TURNO, no por mano: cuando el spot
        cambia de verdad (el rival resube y el por_igualar del
        héroe es otro), el consejo nuevo SÍ sale."""
        advice = {"available": True, "seat": 2,
                  "street": "preflop",
                  "decision": {"action": "CALL",
                               "amount": 2_500_000.0}}
        self._envia(advice, _photo921(acciones=7))
        foto2 = _photo921(acciones=11, pot=12_500_000.0)
        foto2["hand"]["current_bet"] = 8_000_000.0
        foto2["hand"]["seats"][1]["to_call"] = 7_500_000.0
        advice2 = {"available": True, "seat": 2,
                   "street": "preflop",
                   "decision": {"action": "CALL",
                                "amount": 7_500_000.0}}
        self._envia(advice2, foto2)
        self.assertEqual(len(self.bridge.sent), 2,
                         self.bridge.sent)


# =====================================================================
# Fallo 3: el FOLD gratis se convierte a CHECK, no se tira
# =====================================================================

def _photo_check(hand_number=7):
    seats = []
    for s in (1, 2, 3):
        seats.append({
            "seat": s, "folded": False,
            "to_call": 0.0, "street_bet": 4.0, "stack": 100.0,
        })
    return {"hand": {
        "hand_number": hand_number, "hand_active": True,
        "street": "preflop", "pot_total": 12.0,
        "current_bet": 4.0, "boards": [],
        "action_log": [{"seat": 2}],
        "seats": seats,
    }}


class TestFoldGratisSaleCheck(_BaseEnvio):
    def setUp(self):
        super().setUp()
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1"})
        self.feed = _FeedGuion()
        feed_server._FEED = self.feed
        self.foto = _photo_check()
        feed_server._photo = lambda tid: self.foto

    def test_fold_con_to_call_cero_sale_como_check(self):
        """El caso de la mesa 26 (19:40:49 UTC): el cerebro
        dijo FOLD y al llegar a la puerta el por_igualar vivo
        ya era 0. Antes la puerta lo tiraba y el turno quedaba
        mudo; ahora sale UN CHECK — la acción legal que el
        propio mensaje de la puerta nombraba."""
        advice = {"available": True, "seat": 1,
                  "street": "preflop",
                  "decision": {"action": "FOLD", "amount": 0.0}}
        self.feed.vigente = advice
        firma = feed_server._firma_consejo(advice, self.foto)
        feed_server._anotar_foto_envio(2, self.foto)
        feed_server._cc_send_advice(2, "A", advice, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "CHECK")
        self.assertEqual(decision["amount"], 0.0)


# =====================================================================
# Fallo 4: la resubida que no supera la apuesta vigente
# =====================================================================

class TestResubidaQueNoSupera(unittest.TestCase):
    LIMITS = {"to_call": 25_000.0, "call_amount": 20_000.0,
              "min_raise_to": 55_000.0, "max_raise_to": 130_000.0,
              "effective_max_raise_to": None, "stack": 20_000.0,
              "all_in_to": 25_000.0, "can_raise": True}

    def test_allin_corto_bajo_la_apuesta_vigente_es_call(self):
        """street_bet 5,000 + añadido 20,000 (su all-in) = total
        25,000 ≤ apuesta vigente 30,000: no es resubida, es
        igualar corto. Antes la excepción del all-in corto la
        dejaba pasar como RAISE inejecutable; ahora cae a CALL
        con el monto de igualar (capado a su stack)."""
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 20_000.0, limits=dict(self.LIMITS),
            street_bet=5_000.0)
        self.assertEqual(action, "CALL")
        self.assertEqual(amount, 20_000.0)
        self.assertIsNotNone(nota)

    def test_resubida_real_no_se_toca(self):
        """La resubida que SÍ supera la vigente y llega al
        mínimo sigue saliendo como RAISE con su monto."""
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 50_000.0, limits=dict(self.LIMITS),
            street_bet=5_000.0)
        self.assertEqual(action, "RAISE")
        self.assertEqual(amount, 50_000.0)


# =====================================================================
# Fallo 1+5 (capa de envío): el respaldo del empuje
# =====================================================================

class _Traductor:
    def __init__(self, table=24):
        self.hand_active = True
        self.table = table


class _FeedSinConsejo:
    """advice() sin consejo (puerta) o roto (excepción): los
    dos caminos que dejaban el turno mudo."""

    def __init__(self, modo="puerta"):
        self.modo = modo

    def advice(self, table_id, hero_seat=None):
        if self.modo == "excepcion":
            raise RuntimeError("InvalidCardError simulado")
        return {"available": False,
                "note": "sin consejo (puerta simulada)"}


def _photo_viva(turn_seat=2, to_call=25_000.0, hand_number=922):
    seats = [
        {"seat": 1, "folded": False, "to_call": 0.0,
         "street_bet": 5_000.0, "stack": 100_000.0},
        {"seat": 2, "folded": False, "to_call": to_call,
         "street_bet": 0.0, "stack": 90_000.0},
        {"seat": 3, "folded": False, "to_call": 0.0,
         "street_bet": 5_000.0, "stack": 100_000.0},
    ]
    return {"hand": {
        "hand_number": hand_number, "hand_active": True,
        "street": "preflop", "pot_total": 10_000.0,
        "current_bet": 5_000.0, "boards": [],
        "action_log": [{"seat": 1}],
        "turn_seat": turn_seat,
        "seats": seats,
    }}


class TestRespaldoEmpuje(_BaseEnvio):
    def setUp(self):
        super().setUp()
        feed_server._PANEL = FakePanel(
            {(24, "A"): "jugador3"},
            por_dispositivo={(24, "dev-j3"): "A"})
        self.foto = _photo_viva()
        feed_server._photo = lambda tid: self.foto
        self._old_traductores = dict(feed_server._CC_TRANSLATORS)
        feed_server._CC_TRANSLATORS.clear()
        feed_server._CC_TRANSLATORS["dev-j3"] = _Traductor()
        self._old_screen_seats = feed_server._screen_seats
        feed_server._screen_seats = lambda tid: {"A": 2}

    def tearDown(self):
        feed_server._CC_TRANSLATORS.clear()
        feed_server._CC_TRANSLATORS.update(self._old_traductores)
        feed_server._screen_seats = self._old_screen_seats
        super().tearDown()

    def _empuja(self, modo="puerta"):
        # UNA sola instancia de hub falso para toda la prueba:
        # los registros de envío se estampan con el hub vigente
        # y cambiarlo a mitad invalidaría el registro de
        # turnos (sería «otro mundo»).
        if getattr(self, "_feed_respaldo", None) is None:
            self._feed_respaldo = _FeedSinConsejo(modo)
        self._feed_respaldo.modo = modo
        feed_server._FEED = self._feed_respaldo
        feed_server._empuje_consejos_pendientes()

    def test_sin_consejo_el_empuje_pone_fold_una_sola_vez(self):
        """Turno del héroe confirmado por la foto viva,
        por_igualar > 0 y el cerebro sin consejo: sale UN
        FOLD de respaldo. El segundo ciclo del empuje no
        repite (el turno ya tiene su decisión)."""
        self._empuja()
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "FOLD")
        self._empuja()
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)

    def test_sin_consejo_y_sin_nada_que_igualar_sale_check(self):
        self.foto = _photo_viva(to_call=0.0)
        self._empuja()
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "CHECK")
        self.assertEqual(decision["amount"], 0.0)

    def test_excepcion_del_cerebro_tambien_tiene_respaldo(self):
        self._empuja(modo="excepcion")
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "FOLD")

    def test_si_no_es_su_turno_no_sale_nada(self):
        """El respaldo NO inventa turnos: si la foto viva dice
        que el turno es de otro asiento, silencio (correcto)."""
        self.foto = _photo_viva(turn_seat=3)
        self._empuja()
        self.assertEqual(self.bridge.sent, [])


if __name__ == "__main__":
    unittest.main()
