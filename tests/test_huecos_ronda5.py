"""Ronda 5 (2026-12-05): resolución de héroe del traductor CC.

Hallazgo (ronda 4, §4; reproducido en limpio en la ronda 5): el
roster canónico marcaba «yo» al asiento 4 («RivalCO») CON LOS
ASES y al héroe real (asiento 5, jugador3) como rival sin
cartas. De ahí: declaraciones de cartas chocadas
(CARTAS_YA_DECLARADAS), el call del héroe entrando como acción
de rival, un resync sobre el roster equivocado inflando el bote
y una subida legal muriendo SUBIDA_ILEGAL.

Mecanismo (probado con el traductor real, en proceso):

- ``CcTranslator`` fijaba ``hero_uid`` con el primer Uuid del
  tráfico y NO lo revisaba nunca: ``feed_record`` solo lo fija
  si es None y ``_reset_mesa`` lo preservaba explícitamente
  («lo que no se toca: el dispositivo (device_id, hero_uid)»).
- En la mesa nueva, la única re-resolución posible corría solo
  si el héroe NO estaba sentado (``_hero_seated``). Si el uid
  heredado era el de OTRO asiento de la mesa nueva — en el
  laboratorio los uid se derivan del asiento, así que el uid de
  una visita anterior ES el uid de un rival de la mesa nueva —,
  el héroe «estaba sentado» y ``_build_seats`` marcaba «yo» a
  ese rival; las HandCardRSP de la pantalla (que no traen
  asiento) se atribuían a su asiento.
- En vivo el Uuid es el uid de la CUENTA del cliente: constante
  entre mesas para la misma cuenta, así que el caso exige un
  cambio de cuenta en el mismo dispositivo (emulador que
  re-entra con otra cuenta, cuentas que se intercambian entre
  emuladores del equipo) con la cuenta vieja sentada en la mesa
  nueva. No se puede descartar — y la identidad correcta no
  cuesta nada: la identidad del héroe es la del tráfico ACTUAL
  de ESTA pantalla en ESTA visita.

Correcciones (cc_ingest):

1. ``_reset_mesa`` limpia ``hero_uid``: la identidad es de la
   visita; el primer Uuid de la mesa nueva lo vuelve a fijar.
2. Puerta ``_hero_envejecido`` en ``_ensure_snapshot``: si el
   Uuid vivo de la visita (``_last_uuid``) es el uid de
   exactamente un asiento sentado distinto del ``hero_uid``
   fijado (p. ej. aplicado desde un estado restaurado de
   disco), se re-resuelve con ``_resolve_hero`` antes de emitir
   el snapshot.

La lógica de decisión no se toca.
"""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from cc_ingest import CcTranslator, load_card_map_text  # noqa: E402
from panel_core import PanelStore  # noqa: E402
from test_camino_consejo import CaminoCase, snap_union  # noqa: E402
from test_cc_ingest import MAPA_PRUEBA, paquete_cspacket  # noqa: E402
import test_cc_ingest as _tc  # noqa: E402
# _enter_room es classmethod de TestDobleBoard (EnterRoomRSP con
# el RoomInfo en PacketData: la señal de entrada a la mesa).
_enter_room = _tc.TestDobleBoard._enter_room


def rec(pid, packet_id, js, *, uuid=None):
    """Un registro de tráfico PPP; ``uuid=None`` omite el campo
    (hay registros sin Uuid en el tráfico real)."""
    r = {"Date": "2026-12-05T10:00:00", "Pid": pid,
         "PacketId": packet_id, "PacketDirection": "ServerToClient",
         "PacketData": "cHBw", "location": "Table", "Json": js}
    if uuid is not None:
        r["Uuid"] = uuid
    return r


def _room(roomid, gameid):
    return {"roomid": roomid, "roomName": "Mesa R5 %s" % roomid,
            "blind": 10, "ante": 0, "seatNum": 6, "roomType": 1,
            "gameMode": 10, "roomMode": 3, "bombpotType": 0,
            "cycleBombpotHands": 10, "cycleBombpotSeconds": 0,
            "handsToBombpot": 7, "isInBombpot": False,
            "additionalBoard": 0, "bombpotAdditionalBoard": 0,
            "minBombTimes": 2, "maxBombTimes": 5, "clubid": 7,
            "clubName": "Club Lab"}


def _mesa(roomid, gameid, asientos):
    return {"isPlaying": False, "actionIdx": 0, "dIdx": 0,
            "sbIdx": 0, "bbIdx": 0, "seat": asientos, "pool": [0],
            "stage": 1, "board": [], "tid": roomid,
            "gameid": gameid}


def _asiento(seatid, uid, name, chips=8500):
    return {"seatid": seatid,
            "player": {"uid": uid, "name": name},
            "handChips": chips, "destopChips": chips,
            "hasCard": False, "status": 0, "isEmpty": False,
            "isInGame": True}


def _dealer(gameid, dealer, sb, bb, seatids, chips=8500):
    return {"dealer": dealer, "smallBlind": sb, "bigBlind": bb,
            "gameid": gameid, "handsToBombpot": 7,
            "isInSquidRound": False,
            "startInfo": [{"seatid": s, "chips": chips,
                           "isInGame": True} for s in seatids]}


def _traductor(aplicados):
    def falso_apply(device_id, event):
        aplicados.append(event)
        return {"ok": True, "applied": True, "table": 9,
                "letra": "A", "table_key": "x"}

    codec = load_card_map_text(json.dumps(
        {"int_to_card": MAPA_PRUEBA}))
    return CcTranslator(device_id="prueba1-androidx",
                        apply=falso_apply, card_codec=codec)


def _alimentar(t, registros):
    for r in registros:
        t.feed_packet(paquete_cspacket(r))


class TestHeroeEntreMesas(unittest.TestCase):
    """La forma exacta de la ronda 4: el dispositivo jugó antes
    otra mesa donde su uid era 700003; en la mesa de los ases su
    uid es 700004 y el 700003 está sentado como RivalCO."""

    def test_el_heroe_es_el_del_trafico_actual(self):
        aplicados = []
        t = _traductor(aplicados)

        # --- Mesa previa (201): el héroe es el seatid 2 (uid
        # 700003). Se cierra la mano con WinnerRSP.
        asientos1 = [_asiento(0, 700001, "rA"),
                     _asiento(1, 700002, "rB"),
                     _asiento(2, 700003, "heroePrevio"),
                     _asiento(3, 700004, "rC")]
        _alimentar(t, [
            rec("p-1", "RoomInfo", _room(201, "g-r5-1"), uuid=700003),
            rec("p-2", "TableStatus",
                _mesa(201, "g-r5-1", asientos1), uuid=700003),
            rec("p-3", "DealerInfoRSP",
                _dealer("g-r5-1", 0, 1, 2, [0, 1, 2, 3]),
                uuid=700003),
            rec("p-4", "HandCardRSP",
                {"card1": 12, "card2": 27, "card3": 5, "card4": 18,
                 "card5": 33, "canViewHand": True, "isAllin": False},
                uuid=700003),
            rec("p-5", "WinnerRSP",
                {"winner": [{"seatid": 2, "uid": 700003,
                             "chips": 100, "type": 0, "poolid": 0}]},
                uuid=700003),
        ])
        self.assertEqual(t.hero_uid, 700003)
        snap1 = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snap1), 1)
        yo1 = [s for s in snap1[0]["seats"] if s["kind"] == "yo"]
        self.assertEqual([(s["seat"], s["name"]) for s in yo1],
                         [(3, "heroePrevio")])
        aplicados.clear()

        # --- Entrada a la mesa nueva (sin mano activa): el
        # EnterRoomRSP dispara el reset de mesa.
        t.feed_packet(paquete_cspacket(
            _enter_room("e-202", _room(202, "g-r5-2"))))
        self.assertFalse(t.snapshot_sent)

        # --- Mesa de los ases (202): seatids 1..4 como en el
        # laboratorio; jugador3 (el héroe, uid 700004) es el
        # seatid 4 -> contrato 5; RivalCO (uid 700003) seatid 3.
        asientos2 = [_asiento(1, 700001, "RivalSB"),
                     _asiento(2, 700002, "RivalBB"),
                     _asiento(3, 700003, "RivalCO"),
                     _asiento(4, 700004, "jugador3")]
        _alimentar(t, [
            rec("a-1", "RoomInfo", _room(202, "g-r5-2"), uuid=700004),
            rec("a-2", "TableStatus",
                _mesa(202, "g-r5-2", asientos2), uuid=700004),
            rec("a-3", "DealerInfoRSP",
                _dealer("g-r5-2", 4, 1, 2, [1, 2, 3, 4]),
                uuid=700004),
            rec("a-4", "HandCardRSP",
                {"card1": 12, "card2": 27, "card3": 5, "card4": 18,
                 "card5": 33, "canViewHand": True, "isAllin": False},
                uuid=700004),
        ])
        self.assertEqual(t.hero_uid, 700004)
        self.assertEqual(t.hero_seat, 5)
        snap2 = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snap2), 1)
        kinds = {s["seat"]: (s["kind"], s["name"])
                 for s in snap2[0]["seats"]}
        self.assertEqual(kinds[5], ("yo", "jugador3"))
        self.assertEqual(kinds[4], ("rival", "RivalCO"))
        self.assertIn("hero_cards",
                      [e["type"] for e in aplicados])


class TestHeroeEnvejecidoSinCambioDeMesa(unittest.TestCase):
    """La puerta _hero_envejecido sola: hero_uid fijado a un uid
    sentado pero ajeno (la forma que deja un estado restaurado
    de disco) y el tráfico de la visita — sin Uuid hasta el
    DealerInfoRSP — trae el Uuid verdadero."""

    def test_la_puerta_corrige_antes_del_snapshot(self):
        aplicados = []
        t = _traductor(aplicados)
        # Estado heredado: el héroe «es» el uid 700003.
        t.hero_uid = 700003
        asientos = [_asiento(1, 700001, "RivalSB"),
                    _asiento(2, 700002, "RivalBB"),
                    _asiento(3, 700003, "RivalCO"),
                    _asiento(4, 700004, "jugador3")]
        _alimentar(t, [
            rec("b-1", "RoomInfo", _room(202, "g-r5-2")),
            rec("b-2", "TableStatus", _mesa(202, "g-r5-2", asientos)),
            rec("b-3", "DealerInfoRSP",
                _dealer("g-r5-2", 4, 1, 2, [1, 2, 3, 4]),
                uuid=700004),
        ])
        self.assertEqual(t.hero_uid, 700004)
        snap = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertEqual(len(snap), 1)
        kinds = {s["seat"]: (s["kind"], s["name"])
                 for s in snap[0]["seats"]}
        self.assertEqual(kinds[5], ("yo", "jugador3"))
        self.assertEqual(kinds[4], ("rival", "RivalCO"))


class TestAsignacionManualReemplazaAuto(unittest.TestCase):
    """A-116: la asignación manual sobre la letra que el MISMO
    jugador tenía por la automática moría con IntegrityError
    UNIQUE (asignaciones.table_id, asignaciones.letra) y la
    petición HTTP quedaba sin respuesta.

    Forma exacta: la fila automática se registra con la clave
    del dispositivo (usuario-AndroidID); la manual del panel
    llega sin dispositivo (queda el nombre de usuario). El
    INSERT ... ON CONFLICT es por (table_id, dispositivo) — con
    dispositivos distintos no pisaba la fila automática y el
    UNIQUE (table_id, letra) explotaba. La regla del Ingeniero:
    lo manual siempre gana — la manual REEMPLAZA a la
    automática del mismo jugador.
    """

    def test_manual_sobre_auto_del_mismo_jugador(self):
        tmp = tempfile.mkdtemp()
        panel = PanelStore(db_path=Path(tmp) / "panel.sqlite")
        uid = panel.create_user("jugador9", "password")["id"]
        auto = panel.auto_assign(
            uid, 7, variant="PLO5",
            dispositivo="jugador9-androidz")
        self.assertEqual(auto["letra"], "A")
        self.assertEqual(auto["origen"], "automatica")
        # La asignación manual del panel: misma letra, mismo
        # jugador, sin dispositivo (antes: IntegrityError).
        manual = panel.assign(7, uid, "A", "SUELTO",
                              variant="PLO5")
        self.assertEqual(manual["letra"], "A")
        self.assertEqual(manual["origen"], "manual")
        self.assertEqual(manual["modelo"], "SUELTO")
        self.assertEqual(manual["user_id"], uid)
        filas = [f for f in panel.assignments(7)
                 if f["letra"] == "A"]
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]["origen"], "manual")

    def test_manual_sobre_manual_de_otro_sigue_siendo_error(self):
        # Lo que NO cambia: la letra manual de OTRO jugador no
        # se mueve en silencio (LETRA_OCUPADA, respuesta válida).
        from panel_core import PanelError
        tmp = tempfile.mkdtemp()
        panel = PanelStore(db_path=Path(tmp) / "panel.sqlite")
        u1 = panel.create_user("jugador8", "password")["id"]
        u2 = panel.create_user("jugador7", "password")["id"]
        panel.assign(7, u1, "A", "BASE", variant="PLO5")
        with self.assertRaises(PanelError) as ctx:
            panel.assign(7, u2, "A", "BASE", variant="PLO5")
        self.assertEqual(ctx.exception.code, "LETRA_OCUPADA")


class TestMigracionDeFlujoPorAlias(CaminoCase):
    """A-115, la forma que la ronda 3 NO cubría (reprobada con
    la sonda de letra/unión contra el cerebro con rondas 2–4:
    5 rechazos SESION_DISTINTA en 3 manos):

    la asignación automática solo da las letras A/B/C; una
    pantalla sin letra fluye en la unión con su CLAVE DE
    DISPOSITIVO. Cuando el panel le asigna una letra a media
    sesión (asignación manual del PR #33, p. ej. al fijarle el
    modelo), el resolutor del servidor empieza a firmar sus
    eventos con la letra — la identidad del flujo cambia — y la
    unión abría un flujo virgen que rechazaba todo lo que no
    fuera un snapshot con seq=1 (que nunca llega: el seq de la
    pantalla ya va por 25+). La pantalla quedaba muda.

    Corrección: el resolutor anota la identidad anterior en
    ``screen_alias`` y la unión MIGRA el flujo (mismo last_seq,
    mismo héroe, mismos votos) a la letra.
    """

    def test_la_letra_nueva_hereda_el_flujo(self):
        seats = [(1, "yo", "Uno"), (2, "rival", "Dos"),
                 (3, "rival", "Tres")]
        hub, tid, *_ = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
        dev = "prueba4-43827d55533492b3"
        # La pantalla fluye con su clave de dispositivo.
        post(snap_union(1, rows, set()), session="sX", screen=dev)
        post({"type": "hand_start", "hand_id": "h-mig",
              "button": 1, "sb": 2, "bb": 3},
             session="sX", screen=dev)
        # Aparece su asignación: el resolutor firma con la letra
        # D y anota el alias (antes: SESION_DISTINTA 409).
        status, payload = post(
            {"type": "hero_cards",
             "cards": ["As", "Ad", "Jh", "8c", "5d"],
             "screen_alias": dev},
            session="sX", screen="D", expect=None)
        self.assertEqual(status, 200, payload)
        union = hub._feed(tid).union
        claves = [k for k in union.streams
                  if k.startswith("sX@")]
        self.assertEqual(claves, ["sX@D"])
        flujo = union.streams["sX@D"]
        self.assertEqual(flujo.last_seq, 3)
        self.assertEqual(flujo.hero_seat, 1)

    def test_cambio_de_letra_hereda_el_flujo(self):
        # La forma exacta de la sonda (diag. 2026-12-05): la
        # pantalla fluía firmando la letra D (la automática que
        # adoptó); el panel le asignó la B a media sesión y el
        # traductor empezó a firmar B — su flujo seguía bajo D y
        # el snapshot de la mano 2 (seq 28) murió SESION_DISTINTA.
        # Con el alias (la identidad efectiva anterior, que lleva
        # el resolutor del servidor) el flujo migra D -> B.
        seats = [(1, "yo", "Uno"), (2, "rival", "Dos"),
                 (3, "rival", "Tres")]
        hub, tid, *_ = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
        post(snap_union(1, rows, set()), session="sX", screen="D")
        post({"type": "hand_start", "hand_id": "h-mig2",
              "button": 1, "sb": 2, "bb": 3},
             session="sX", screen="D")
        status, payload = post(
            {"type": "hero_cards",
             "cards": ["As", "Ad", "Jh", "8c", "5d"],
             "screen_alias": "D"},
            session="sX", screen="B", expect=None)
        self.assertEqual(status, 200, payload)
        union = hub._feed(tid).union
        claves = [k for k in union.streams
                  if k.startswith("sX@")]
        self.assertEqual(claves, ["sX@B"])
        self.assertEqual(union.streams["sX@B"].last_seq, 3)
        self.assertEqual(union.streams["sX@B"].hero_seat, 1)

    def test_sin_alias_el_flujo_nuevo_sigue_rechazado(self):
        # Control: sin alias no hay migración posible — un flujo
        # nuevo que no abre con snapshot seq=1 se rechaza igual
        # que siempre (la migración no abre una puerta genérica).
        seats = [(1, "yo", "Uno"), (2, "rival", "Dos"),
                 (3, "rival", "Tres")]
        hub, tid, *_ = self.make_hub(seats)
        post = self.poster(hub, tid)
        status, payload = post(
            {"type": "hand_start", "hand_id": "h-x",
             "button": 1, "sb": 2, "bb": 3},
            session="sY", screen="D", expect=None)
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"]["code"],
                         "SESION_DISTINTA")


def _tabla_sesion(tid):
    return {"id": tid, "variant": "PLO5", "big_blind": 1.0,
            "num_seats": 6, "seats": []}


class TestCandadoHojaSesiones(unittest.TestCase):
    """A-117: el congelamiento total del camino del feed.

    El ciclo, nombrado con el volcado faulthandler del proceso
    congelado (2026-12-05, sesión de resistencia de la ronda 5,
    mano ~48; los stacks completos van en el informe):

    - Hilo LECTOR CC: con ``feed_server._LOCK`` (en
      ``_cc_ingest_packet``) espera el candado del HUB en
      ``_panel_sync_gears`` -> ``_screen_seats`` ->
      ``hub.status()`` (feed_core.py:918).
    - Hilo de EMPUJE: con el candado del HUB (en ``advice()`` ->
      ``resolver_slots_vencidos`` -> aplicación canónica de un
      slot vencido -> ``_ev_action``) espera ``feed_server._LOCK``
      en ``_get_session`` (feed_server.py:181).
    - Detrás: 5 lectores en ``_LOCK``, el barredor de la unión y
      el vigilante en el candado del hub, y el barredor de
      sockets atorado en ``_cc_device_disconnect`` — su expulsión
      es el último renglón del log, como en las tres veces de la
      resistencia. /salud y el panel (sin candados) seguían
      vivos; ``GET /api/feed/state`` (con ``_LOCK``) colgaba.

    Corrección: ``_get_session``/``_reset_session`` usan un
    candado HOJA (``_SESSIONS_LOCK``) que solo protege el dict
    de sesiones: quien trae el candado del hub nunca espera el
    global, y el ciclo no puede cerrarse.
    """

    def test_get_session_no_espera_el_lock_global(self):
        tabla = _tabla_sesion(987001)
        feed_server._reset_session(987001)
        listo = threading.Event()
        resultado = {}

        def pedir():
            resultado["sesion"] = feed_server._get_session(tabla)
            resultado["misma"] = (
                feed_server._get_session(tabla)
                is resultado["sesion"])
            feed_server._reset_session(987001)
            listo.set()

        feed_server._LOCK.acquire()
        try:
            hilo = threading.Thread(target=pedir, daemon=True)
            hilo.start()
            self.assertTrue(
                listo.wait(5),
                "_get_session esperó el _LOCK global: el ciclo "
                "de A-117 sigue abierto")
        finally:
            feed_server._LOCK.release()
        hilo.join(5)
        self.assertTrue(resultado.get("misma"))

    # Nota: el entrelazado completo del ciclo (empuje con el
    # candado del hub + lector con el _LOCK) no se reproduce
    # como prueba de suite a propósito: sin la corrección los
    # dos hilos quedan en deadlock REAL y el candado del hub
    # del proceso de pruebas no se puede liberar desde fuera —
    # la prueba envenenaría la suite entera. La pata que la
    # corrección elimina es la de arriba (determinista y sin
    # residuo); el ciclo completo queda probado por el volcado
    # faulthandler del proceso congelado y por la re-corrida de
    # la sesión de resistencia contra el cerebro corregido.


if __name__ == "__main__":
    unittest.main()
