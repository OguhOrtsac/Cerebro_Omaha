"""Ronda 8 (2026-12-06): los tres residuos con firma del
cerebro de la resistencia final 2 (informe
``docs/sistema_cc_resistencia_final2.md`` §6, candidatos
E-1/E-2/E-3). La lógica de decisión (equity, políticas) no
se toca.

(E-3) CONSEJOS ILEGALES RESIDUALES — en el cash intento 4
    hubo 14 consejos ilegales y SUBIDA_ILEGAL ×20 en el
    receptor pese al piso legal de la ronda 6. El recorte de
    ``advice()`` juzga contra el estado del CÁLCULO y la
    firma de envío no cubre los límites legales completos
    (el tope efectivo depende de stacks y apuestas de calle
    de los rivales): entre el cálculo y el envío el estado
    pudo moverse por un camino que la firma no ve y el
    consejo salía ilegal contra el estado vigente.
    Corrección: puerta de legalidad AL ENVÍO en
    ``feed_server._cc_send_advice`` — la última antes del
    socket — que re-juzga la decisión contra los límites
    legales de la foto VIVA (CHECK con algo por igualar sale
    CALL; CALL sale con el call_amount vigente; la subida se
    re-recorta con ``clip_raise_to_legal``). Sin la puerta,
    estas pruebas envían el consejo ilegal tal cual.

(E-1) ENTREGA TARDÍA POST-RECOMPRA — tras la recompra, los
    primeros turnos del reingresado expiraban en la ventana
    de 8 s (intentos 2 y 4, manos 127–129, patrón idéntico):
    en el tramo degradado cada slot de la cadena se resolvía
    POR VENCIMIENTO y cada uno pagaba sus 5 s EN SERIE, así
    que el estado canónico corría 10–15 s detrás de la mesa
    y el turno (temprano en el preflop) llegaba vencido.
    Corrección: tope de CADENA en
    ``FeedHub.resolver_slots_vencidos`` — resuelta la cabeza
    de la mano por vencimiento en un barrido, los slots
    siguientes de ESA mano se juzgan con
    ``UNION_CHAIN_TIMEOUT_S`` (2 s) en vez del tope entero;
    las reglas de aplicación no cambian y un slot más joven
    que el tope de cadena sigue frenando la cadena.

(E-2) ETIQUETA DE ASIENTO VIEJA TRAS INTERCAMBIO — en la
    sesión DB, la foto del panel conservaba el asiento
    ORIGINAL tras un swap (cartas y nombres consistentes por
    jugador): el roster del traductor (seatid→uid) solo se
    sembraba con SitDownBRC y WinnerRSP.currentProfit, y la
    sesión no trajo ninguno de los dos; el TableStatus, que
    SÍ trae el elenco vigente 2× por mano, solo actualizaba
    la caché. Sin roster al día, ``_build_seats_pista``
    marcaba a cada jugador en su asiento viejo, el resync no
    detectaba cambio de identidad y ningún snapshot
    permutado llegaba al hub (la rama de permutación de la
    ronda 6 ni se ejercitaba). Corrección: ``_on_table_status``
    siembra el roster con la misma ``_siembra_roster``.
"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import feed_server  # noqa: E402


# ---------------------------------------------------------------------
# E-3: puerta de legalidad al envío (feed_server)
# ---------------------------------------------------------------------

class _FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class _FakePanel:
    def assignment_for_letter(self, table_id, letra):
        if (int(table_id), str(letra)) == (2, "A"):
            return {"usuario": "jugador1", "letra": "A"}
        return None

    def assignment_for_device_on(self, device, table_id):
        return None


def _foto_con_limites(limits, street_bet=0.0):
    """La foto viva mínima que la puerta lee: la mano con la
    fila del héroe (asiento 1) y sus límites legales."""
    return {"hand": {
        "hand_number": 9,
        "hand_active": True,
        "street": "flop",
        "pot_total": 100.0,
        "current_bet": float(limits.get("to_call") or 0.0)
        + street_bet,
        "boards": [["4s", "6h", "9h"]],
        "action_log": [{"seat": 2}],
        "seats": [
            {"seat": 1, "folded": False,
             "to_call": limits.get("to_call", 0.0),
             "street_bet": street_bet, "stack": 1000.0,
             "limits": limits},
            {"seat": 2, "folded": False, "to_call": 0.0,
             "street_bet": 0.0, "stack": 1000.0},
        ],
    }}


_LIMITES_SUBIDA = {"to_call": 0.0, "call_amount": 0.0,
                   "min_raise_to": 10.0, "max_raise_to": 74.0,
                   "effective_max_raise_to": 74.0,
                   "can_raise": True, "max_matchable_to": 500.0,
                   "all_in_to": 1000.0}


class TestPuertaLegalEnvio(unittest.TestCase):
    def setUp(self):
        self._old = {n: getattr(feed_server, n)
                     for n in ("_CC", "_PANEL", "_foto_viva_envio")}
        self._registros = {}
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE", "_ULTIMO_CONSEJO"):
            d = getattr(feed_server, nombre)
            self._registros[nombre] = dict(d)
            d.clear()
        self.bridge = _FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = _FakePanel()
        self.foto = None
        feed_server._foto_viva_envio = lambda tid: self.foto

    def tearDown(self):
        for n, v in self._old.items():
            setattr(feed_server, n, v)
        for nombre, valor in self._registros.items():
            d = getattr(feed_server, nombre)
            d.clear()
            d.update(valor)

    def _envia(self, advice, limits, street_bet=0.0):
        self.foto = _foto_con_limites(limits, street_bet)
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        return self.bridge.sent[0][1], buf.getvalue()

    def test_subida_sobre_el_maximo_vivo_se_recorta(self):
        # La forma de la mano 146 del intento 4: el consejo se
        # calculó contra un bote mayor; al envío el máximo
        # pot-limit vigente es 74.0 y la subida de 77.68 NO
        # puede salir tal cual (el receptor la rechazaba
        # SUBIDA_ILEGAL).
        advice = {"available": True, "seat": 1, "street": "flop",
                  "decision": {"action": "RAISE", "amount": 77.68}}
        decision, _txt = self._envia(advice, _LIMITES_SUBIDA)
        self.assertEqual(decision["action"], "RAISE")
        self.assertAlmostEqual(decision["amount"], 74.0)

    def test_check_con_algo_por_igualar_sale_call(self):
        # Las manos 1 y 6 del intento 4: CHECK con to_call 5
        # vigente — la APK no puede ejecutarlo.
        limites = dict(_LIMITES_SUBIDA, to_call=5.0,
                       call_amount=5.0)
        advice = {"available": True, "seat": 1,
                  "street": "preflop",
                  "decision": {"action": "CHECK", "amount": 0.0}}
        decision, _txt = self._envia(advice, limites)
        self.assertEqual(decision["action"], "CALL")
        self.assertAlmostEqual(decision["amount"], 5.0)

    def test_subida_bajo_el_minimo_vivo_se_levanta(self):
        # «Subida a 37 sobre apuesta de 27, mínimo 54» (manos
        # 8/53/62 del receptor): al envío se levanta al mínimo
        # legal vigente.
        limites = {"to_call": 27.0, "call_amount": 27.0,
                   "min_raise_to": 54.0, "max_raise_to": 500.0,
                   "effective_max_raise_to": 500.0,
                   "can_raise": True, "max_matchable_to": 500.0,
                   "all_in_to": 1000.0}
        advice = {"available": True, "seat": 1, "street": "flop",
                  "decision": {"action": "RAISE", "amount": 37.0}}
        decision, _txt = self._envia(advice, limites)
        self.assertEqual(decision["action"], "RAISE")
        self.assertAlmostEqual(decision["amount"], 54.0)

    def test_call_con_monto_viejo_se_corrige(self):
        # La mano 146, segundo consejo: CALL 22.0 cuando el
        # por-igualar vigente era 22.4 (la subida fraccionaria
        # del rival): sale con el call_amount vivo.
        limites = dict(_LIMITES_SUBIDA, to_call=22.4,
                       call_amount=22.4)
        advice = {"available": True, "seat": 1,
                  "street": "preflop",
                  "decision": {"action": "CALL", "amount": 22.0}}
        decision, _txt = self._envia(advice, limites)
        self.assertEqual(decision["action"], "CALL")
        self.assertAlmostEqual(decision["amount"], 22.4)

    def test_consejo_legal_sale_intacto(self):
        advice = {"available": True, "seat": 1, "street": "flop",
                  "decision": {"action": "RAISE", "amount": 50.0}}
        decision, txt = self._envia(advice, _LIMITES_SUBIDA)
        self.assertEqual(decision["action"], "RAISE")
        self.assertAlmostEqual(decision["amount"], 50.0)
        self.assertNotIn("CORREGIDO", txt)

    def test_pozo_no_se_toca(self):
        # El modo pozo o fold paga el pozo, no el call_amount
        # de la sesión: la puerta lo deja pasar tal cual.
        limites = dict(_LIMITES_SUBIDA, to_call=5.0,
                       call_amount=5.0)
        advice = {"available": True, "seat": 1, "street": "flop",
                  "hand_kind": "pozo_fold",
                  "decision": {"action": "CALL", "amount": 999.0}}
        decision, _txt = self._envia(advice, limites)
        self.assertEqual(decision["action"], "CALL")
        self.assertAlmostEqual(decision["amount"], 999.0)


# ---------------------------------------------------------------------
# E-1: tope de cadena en el barrido de vencidos (feed_core)
# ---------------------------------------------------------------------

from test_huecos_ronda4 import ACES, AlfaCase  # noqa: E402


class TestCadenaPorVencimiento(AlfaCase):
    """La cadena que el barrido encuentra en el tramo
    degradado: el call del héroe quedó DIFERIDO (cartas
    tardías) y el fold y la subida quedaron pendientes tras
    él, reportados por una sola pantalla. Al aterrizar las
    cartas, el drenaje aplica el call y la cadena
    [fold, subida] queda para el barrido: sin el tope de
    cadena, la subida pagaba OTROS 5 s completos tras el
    fold — el estado canónico corría dos vencimientos en
    serie detrás de la mesa (la forma de las manos 127–129
    del reingresado: consejos a +10 s, ya vencido el turno).
    """

    def _cadena_tras_el_call(self):
        hub, tid, get_table, get_session, upost = \
            self.armar_hasta_call_diferido()
        # Solo la pantalla A reporta el fold y la subida: los
        # slots quedan pendientes tras el call diferido.
        upost({"type": "action", "seat": 1, "action": "fold"},
              "A")
        upost({"type": "action", "seat": 2, "action": "raise",
               "amount": 14.5}, "A")
        # Aterrizan las cartas: el call se drena y se aplica;
        # fold y subida quedan pendientes para el barrido.
        upost({"type": "hero_cards", "cards": ACES}, "A")
        union = hub._feed(tid).union
        pendientes = [s for s in union.slots.values()
                      if s.applied_fingerprint is None]
        self.assertEqual(len(pendientes), 2, pendientes)
        ses = get_session(get_table(tid))
        self.assertAlmostEqual(ses.snapshot()["pot_total"], 8.5)
        return hub, tid, get_table, get_session, pendientes

    def test_la_cadena_no_paga_cinco_segundos_por_eslabon(self):
        hub, tid, get_table, get_session, pendientes = \
            self._cadena_tras_el_call()
        # El fold (cabeza) ya venció el tope entero; la subida
        # lleva 3 s: más que el tope de cadena, menos que el
        # entero. Sin la corrección, este barrido aplica SOLO
        # el fold y la subida espera a su propio vencimiento.
        pendientes[0].created_at -= 6.0
        pendientes[1].created_at -= 3.0
        res = hub.resolver_slots_vencidos(tid)
        self.assertEqual(len(res["resolved"]), 2, res)
        snap = get_session(get_table(tid)).snapshot()
        # Ambos aplicados EN ORDEN en el mismo barrido, la
        # subida validada contra el bote completo (8.5):
        # entra a 14.5 exactos, sin SUBIDA_ILEGAL.
        self.assertAlmostEqual(snap["current_bet"], 14.5)
        self.assertAlmostEqual(snap["pot_total"], 22.0)
        orden = [(a["seat"], a["action"])
                 for a in get_session(get_table(tid)).action_log]
        self.assertEqual(orden[:6],
                         [(1, "post"), (2, "post"), (3, "raise"),
                          (4, "call"), (1, "fold"), (2, "raise")],
                         orden)
        union = hub._feed(tid).union
        self.assertFalse(
            [a for a in union.alarms
             if "SUBIDA_ILEGAL" in str(a)], union.alarms)

    def test_cabeza_joven_no_arrastra_a_su_cadena(self):
        # La otra cara (ninguna guarda se debilita): si la
        # cabeza NO ha vencido el tope entero, su cadena no se
        # mueve aunque el eslabón supere el tope corto.
        hub, tid, get_table, get_session, pendientes = \
            self._cadena_tras_el_call()
        pendientes[0].created_at -= 3.0   # cabeza: 3 s (< 5)
        pendientes[1].created_at -= 2.5   # eslabón: 2.5 s (> 2)
        res = hub.resolver_slots_vencidos(tid)
        self.assertEqual(res["resolved"], [], res)
        snap = get_session(get_table(tid)).snapshot()
        self.assertAlmostEqual(snap["pot_total"], 8.5)
        self.assertAlmostEqual(snap["current_bet"], 3.5)


# ---------------------------------------------------------------------
# E-2: el roster se siembra desde TableStatus (cc_ingest)
# ---------------------------------------------------------------------

from cc_ingest import CcTranslator, load_card_map_text  # noqa: E402
from cc_server import encode_cspacket, parse_cspacket  # noqa: E402
from test_cc_ingest import MAPA_PRUEBA, rec  # noqa: E402


def _paquete(registro):
    texto = __import__("json").dumps(registro, ensure_ascii=False)
    data = encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))
    return parse_cspacket(data)


def _room():
    return {"roomid": 101, "roomName": "Mesa CC 101", "blind": 10,
            "ante": 0, "seatNum": 6, "roomType": 1, "gameMode": 10,
            "roomMode": 3, "bombpotType": 0, "cycleBombpotHands": 10,
            "cycleBombpotSeconds": 0, "handsToBombpot": 7,
            "isInBombpot": False, "additionalBoard": 0,
            "bombpotAdditionalBoard": 0, "minBombTimes": 2,
            "maxBombTimes": 5, "clubid": 7, "clubName": "Club Lab"}


def _table_status(uid_en_0, uid_en_1):
    def asiento(seatid, uid, name):
        return {"seatid": seatid,
                "player": {"uid": uid, "name": name},
                "handChips": 5000, "destopChips": 5000,
                "hasCard": False, "status": 0, "isEmpty": False,
                "isInGame": True}
    return {"isPlaying": False, "actionIdx": 0, "dIdx": 1,
            "sbIdx": 0, "bbIdx": 1,
            "seat": [asiento(0, uid_en_0,
                             "Hero" if uid_en_0 == 1001
                             else "Villain1"),
                     asiento(1, uid_en_1,
                             "Hero" if uid_en_1 == 1001
                             else "Villain1")],
            "pool": [0], "stage": 1, "board": [], "tid": 101,
            "gameid": "game-cc-ronda8-001"}


class TestRosterDesdeTableStatus(unittest.TestCase):
    """Sin SitDownBRC ni currentProfit (la sesión DB de la
    resistencia), un intercambio de asientos solo se ve en
    el TableStatus: el roster debe seguirlo."""

    def test_el_roster_sigue_el_intercambio(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(
            __import__("json").dumps({"int_to_card": MAPA_PRUEBA}))
        tr = CcTranslator(device_id="jugador1", apply=falso_apply,
                          card_codec=codec)
        tr.feed_packet(_paquete(rec("r8-1", "RoomInfo", _room())))
        tr.feed_packet(_paquete(rec(
            "r8-2", "TableStatus", _table_status(1001, 1002))))
        # Arranque: héroe (uid 1001) en seatid 0, rival en 1.
        self.assertEqual(tr._roster[0]["uid"], 1001)
        self.assertEqual(tr._roster[1]["uid"], 1002)
        # Intercambio entre manos: el TableStatus nuevo trae
        # los uid cruzados, sin SitDown ni WinnerRSP de por
        # medio (la forma exacta de la sesión 785202).
        tr.feed_packet(_paquete(rec(
            "r8-3", "TableStatus", _table_status(1002, 1001))))
        self.assertEqual(tr._roster[0]["uid"], 1002,
                         "el roster conservó el asiento original")
        self.assertEqual(tr._roster[1]["uid"], 1001)
        # Y la pista del resync marca al héroe en su asiento
        # NUEVO (contrato 2 = seatid 1) y al rival en el 1:
        # el resync detecta el cruce y reemite el snapshot.
        start_info = [{"seatid": 0, "chips": 5000},
                      {"seatid": 1, "chips": 5000}]
        seats = tr._build_seats_pista(start_info)
        por_asiento = {s["seat"]: s for s in seats}
        self.assertEqual(por_asiento[2]["kind"], "yo")
        self.assertEqual(por_asiento[1]["kind"], "rival")
        self.assertEqual(por_asiento[1]["name"], "Villain1")


if __name__ == "__main__":
    unittest.main()
