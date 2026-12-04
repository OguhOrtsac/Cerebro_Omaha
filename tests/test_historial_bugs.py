"""Historial de bugs y parones del cerebro (docs/historial_bugs.md).

El registro automático: cada rechazo del receptor que para la mano
y cada snapshot retenido del traductor CC escriben UNA línea en
``data/historial_bugs.jsonl``. El archivo se abre en append y nunca
se trunca: sobrevive a un reinicio del proceso (aquí, una segunda
instancia de FeedHub sobre el mismo archivo).
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from cc_ingest import CcTranslator  # noqa: E402
from cc_server import encode_cspacket, parse_cspacket  # noqa: E402
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from historial_bugs import (  # noqa: E402
    ESTADO_ARREGLADO,
    extraer_contexto,
    leer_historial,
    marcar,
    parsear_gameid,
    registrar_incidente,
)
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402

GAMEID_497 = "261202202334-15084276-0000497-1"
GAMEID_498 = "261202202334-15084276-0000498-1"


def paquete_cspacket(registro):
    """Un registro de tráfico (dict) como CSPacket ya decodificado."""
    texto = json.dumps(registro, ensure_ascii=False)
    data = encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))
    return parse_cspacket(data)


def rec(pid, packet_id, js, *, direction="ServerToClient"):
    """Un registro de tráfico PPP con la forma de toLogString."""
    return {"Date": "2026-12-02T14:00:00", "Pid": pid, "Uuid": 1001,
            "PacketId": packet_id, "PacketDirection": direction,
            "PacketData": "cHBw", "location": "Table", "Json": js}


class TestHistorialPuro(unittest.TestCase):
    def test_registrar_escribe_la_linea_correcta(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial_bugs.jsonl"
            ok = registrar_incidente(
                ruta, tipo="ASIENTO_SIN_FICHAS",
                detalle="No se puede abrir la mano: el asiento 6 "
                        "está sin fichas.",
                usuario="jugador1", roomid=15084276,
                gameid=GAMEID_497, mano=497,
                ts="2026-12-03T06:41:36Z")
            self.assertTrue(ok)
            lineas = ruta.read_text(encoding="utf-8").strip().split("\n")
            self.assertEqual(len(lineas), 1)
            entry = json.loads(lineas[0])
            self.assertEqual(entry, {
                "ts_utc": "2026-12-03T06:41:36Z",
                "tipo": "ASIENTO_SIN_FICHAS",
                "detalle": "No se puede abrir la mano: el asiento 6 "
                           "está sin fichas.",
                "estado": "pendiente",
                "usuario": "jugador1", "roomid": 15084276,
                "gameid": GAMEID_497, "mano": 497})

    def test_parsear_gameid(self):
        self.assertEqual(parsear_gameid(GAMEID_497), (15084276, 497))
        self.assertEqual(parsear_gameid("game-cc-plo5-001"),
                         (None, None))
        self.assertEqual(parsear_gameid(None), (None, None))
        self.assertEqual(parsear_gameid(123), (None, None))

    def test_extraer_contexto(self):
        ctx = extraer_contexto({
            "session": "cc:jugador1", "hand_id": GAMEID_497})
        self.assertEqual(ctx, {"usuario": "jugador1",
                               "roomid": 15084276,
                               "gameid": GAMEID_497, "mano": 497})
        ctx = extraer_contexto({"session": "jugador2@B",
                                "hand_id": "ejemplo-1"})
        self.assertEqual(ctx["usuario"], "jugador2")
        self.assertIsNone(ctx["roomid"])
        self.assertEqual(ctx["gameid"], "ejemplo-1")
        self.assertIsNone(ctx["mano"])
        # Una sesión sin forma de usuario no inventa usuario.
        ctx = extraer_contexto({"session": "ejemplo-1"})
        self.assertIsNone(ctx["usuario"])

    def test_reintento_del_mismo_incidente_no_duplica(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial_bugs.jsonl"
            kwargs = dict(tipo="ASIENTO_SIN_FICHAS",
                          detalle="asiento 6 sin fichas",
                          usuario="jugador1", roomid=15084276,
                          gameid=GAMEID_497, mano=497)
            self.assertTrue(registrar_incidente(ruta, **kwargs))
            self.assertFalse(registrar_incidente(ruta, **kwargs))
            self.assertFalse(registrar_incidente(
                ruta, **dict(kwargs, ts="2026-12-03T06:42:26Z")))
            self.assertEqual(len(leer_historial(ruta)), 1)
            # Otro detalle es otro incidente.
            self.assertTrue(registrar_incidente(
                ruta, **dict(kwargs, detalle="asiento 5 sin fichas")))
            self.assertEqual(len(leer_historial(ruta)), 2)
            # Arreglado, el mismo incidente vuelve a registrarse.
            self.assertEqual(marcar(ruta, tipo="ASIENTO_SIN_FICHAS",
                                    gameid=GAMEID_497,
                                    estado=ESTADO_ARREGLADO), 2)
            self.assertTrue(registrar_incidente(ruta, **kwargs))
            self.assertEqual(len(leer_historial(ruta)), 3)

    def test_marcar_actualiza_solo_el_incidente_pedido(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial_bugs.jsonl"
            registrar_incidente(ruta, tipo="SUBIDA_ILEGAL",
                                detalle="subir a 208 supera 94",
                                usuario="jugador1", roomid=15084276,
                                gameid=GAMEID_497, mano=497)
            registrar_incidente(ruta, tipo="SUBIDA_ILEGAL",
                                detalle="subir a 300 supera 94",
                                usuario="jugador1", roomid=15084276,
                                gameid=GAMEID_498, mano=498)
            self.assertEqual(marcar(ruta, tipo="SUBIDA_ILEGAL",
                                    gameid=GAMEID_497,
                                    estado=ESTADO_ARREGLADO), 1)
            entries = leer_historial(ruta)
            self.assertEqual(entries[0]["estado"], ESTADO_ARREGLADO)
            self.assertIn("actualizado_utc", entries[0])
            self.assertEqual(entries[1]["estado"], "pendiente")
            self.assertEqual(marcar(ruta, tipo="NO_EXISTE",
                                    estado=ESTADO_ARREGLADO), 0)

    def test_sin_ruta_o_ruta_ilegible_no_lanza(self):
        self.assertFalse(registrar_incidente(
            None, tipo="ASIENTO_SIN_FICHAS", detalle="x"))
        self.assertEqual(leer_historial(None), [])
        self.assertEqual(marcar(None, tipo="ASIENTO_SIN_FICHAS",
                                estado=ESTADO_ARREGLADO), 0)
        with tempfile.TemporaryDirectory() as tmp:
            bloqueada = Path(tmp) / "no-es-directorio"
            bloqueada.write_text("x", encoding="utf-8")
            self.assertFalse(registrar_incidente(
                bloqueada / "historial_bugs.jsonl",
                tipo="ASIENTO_SIN_FICHAS", detalle="x"))
            self.assertEqual(leer_historial(
                bloqueada / "historial_bugs.jsonl"), [])


def _callbacks_hub(tables_path, sessions):
    """Los cables mínimos de FeedHub sobre bases temporales."""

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

    return dict(get_table=get_table, get_session=get_session,
                reset_session=reset_session, get_photo=get_photo,
                bump=bump, reseat=reseat, set_stacks=set_stacks,
                set_big_blind=set_big_blind, grow_table=grow_table)


def _snapshot(table, session, seq, seats):
    return {"table": table, "session": session, "seq": seq,
            "type": "snapshot", "variant": "PLO5", "bb": 20.0,
            "sb": 10.0, "seats": seats}


class TestHistorialReceptor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self.historial_path = tmp / "historial_bugs.jsonl"
        self._sessions = {}
        store = TableStore(self.tables_path)
        try:
            self.mesa = store.create_table(
                "Mesa historial", variant="PLO5", big_blind=20.0,
                num_seats=6)
        finally:
            store.close()
        self.tid = int(self.mesa["id"])

    def tearDown(self):
        self._tmp.cleanup()

    def _hub(self):
        hub = FeedHub(
            advice_sims=50, config_path=None, log_path=None,
            historial_path=self.historial_path, hand_recorder=None,
            gear_store=GearStore(config_path=None),
            **_callbacks_hub(self.tables_path, self._sessions))
        # La mesa de pruebas nace con la fuente en manual; el
        # alimentador externo necesita la fuente «externa» (en vivo
        # la pone el resolutor de mesas dinámicas al crearla).
        hub.set_mode(self.tid, "externa")
        return hub

    def test_asiento_en_cero_no_bloquea_la_mano_ni_registra_incidente(self):
        # PR #17 (main, posterior a la rama): un asiento ocupado
        # con el stack vivo en 0 ya NO bloquea la mano — se salta
        # esa mano y se reevalúa en la siguiente. La rama esperaba
        # aquí el rechazo ASIENTO_SIN_FICHAS (409); hoy la mano
        # abre (200) y NO se registra incidente: un falso incidente
        # ensuciaría el historial. El código sigue en
        # CODIGOS_HISTORIAL como constancia del parón que fue.
        hub = self._hub()
        status, _ = hub.apply_event(_snapshot(
            self.tid, "cc:jugador1", 1,
            [{"seat": 1, "kind": "yo", "name": "Hero", "stack": 1000.0},
             {"seat": 2, "kind": "rival", "name": "V1", "stack": 1000.0},
             {"seat": 3, "kind": "rival", "name": "V2", "stack": 0.0}]))
        self.assertEqual(status, 200, _)
        status, payload = hub.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 2,
            "type": "hand_start", "hand_id": GAMEID_497, "button": 1})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["detail"]["hand_started"], GAMEID_497)
        self.assertFalse(self.historial_path.exists())
        # El reintento del mismo hand_start es un duplicado
        # idempotente y tampoco registra nada.
        status, payload = hub.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 2,
            "type": "hand_start", "hand_id": GAMEID_497, "button": 1})
        self.assertEqual(status, 200, payload)
        self.assertFalse(self.historial_path.exists())

    def test_cierre_forzado_queda_en_historial(self):
        # PR #18 (main): una mano nueva sin hand_end previo cierra
        # a la fuerza la anterior; el cierre queda como incidente
        # CIERRE_FORZADO con la mano y la mesa de la mano cerrada
        # (no de la nueva).
        hub = self._hub()
        status, _ = hub.apply_event(_snapshot(
            self.tid, "cc:jugador1", 1,
            [{"seat": 1, "kind": "yo", "name": "Hero", "stack": 1000.0},
             {"seat": 2, "kind": "rival", "name": "V1", "stack": 1000.0},
             {"seat": 3, "kind": "rival", "name": "V2", "stack": 1000.0}]))
        self.assertEqual(status, 200, _)
        status, payload = hub.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 2,
            "type": "hand_start", "hand_id": GAMEID_497, "button": 1})
        self.assertEqual(status, 200, payload)
        # Mano nueva sin hand_end: la #497 se cierra a la fuerza.
        status, payload = hub.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 3,
            "type": "hand_start", "hand_id": GAMEID_498, "button": 1})
        self.assertEqual(status, 200, payload)
        entries = leer_historial(self.historial_path)
        self.assertEqual(len(entries), 1, entries)
        entry = entries[0]
        self.assertEqual(entry["tipo"], "CIERRE_FORZADO")
        self.assertEqual(entry["gameid"], GAMEID_497)
        self.assertEqual(entry["mano"], 497)
        self.assertEqual(entry["roomid"], 15084276)
        self.assertEqual(entry["usuario"], "jugador1")
        self.assertEqual(entry["estado"], "pendiente")

    def test_rechazo_fuera_de_lista_no_va_al_historial(self):
        hub = self._hub()
        status, payload = hub.apply_event({
            "table": self.tid, "seq": 1, "type": "snapshot"})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "JSON_INVALIDO")
        self.assertFalse(self.historial_path.exists())

    def test_el_archivo_sobrevive_a_un_reinicio_simulado(self):
        # Primera instancia del proceso: una acción fuera de turno
        # (la rama usaba el rechazo ASIENTO_SIN_FICHAS, que PR #17
        # retiró: el asiento en 0 ya no bloquea la mano).
        hub1 = self._hub()
        status, _ = hub1.apply_event(_snapshot(
            self.tid, "cc:jugador1", 1,
            [{"seat": 1, "kind": "yo", "name": "Hero", "stack": 1000.0},
             {"seat": 2, "kind": "rival", "name": "V1", "stack": 1000.0},
             {"seat": 3, "kind": "rival", "name": "V2", "stack": 0.0}]))
        self.assertEqual(status, 200, _)
        status, payload = hub1.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 2,
            "type": "hand_start", "hand_id": GAMEID_497, "button": 1})
        self.assertEqual(status, 200, payload)
        # Un «post» con monto 0 se rechaza (MONTO_INVALIDO) y queda
        # en el historial. (Antes se usaba un «call» fuera de turno
        # del asiento 3, pero desde el arreglo del turno vivo
        # 2026-12-04, mesa 20, el tráfico vivo manda: una acción
        # fuera de turno resincroniza el turno y se acepta, así que
        # ya no es FUERA_DE_TURNO.)
        status, payload = hub1.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 3,
            "type": "action", "hand_id": GAMEID_497, "seat": 3,
            "action": "post", "amount": 0})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "MONTO_INVALIDO")
        # El reintento del mismo rechazo no duplica la línea.
        status, payload = hub1.apply_event({
            "table": self.tid, "session": "cc:jugador1", "seq": 3,
            "type": "action", "hand_id": GAMEID_497, "seat": 3,
            "action": "post", "amount": 0})
        self.assertEqual(status, 400, payload)
        self.assertEqual(len(leer_historial(self.historial_path)), 1)
        # Reinicio simulado: una instancia NUEVA sobre el mismo
        # archivo (el proceso arranca, el archivo sigue ahí).
        self._sessions.clear()
        hub2 = self._hub()
        status, _ = hub2.apply_event(_snapshot(
            self.tid, "cc:jugador1-b", 1,
            [{"seat": 1, "kind": "yo", "name": "Hero", "stack": 1000.0},
             {"seat": 2, "kind": "rival", "name": "V1", "stack": 1000.0},
             {"seat": 3, "kind": "rival", "name": "V2", "stack": 500.0}]))
        self.assertEqual(status, 200, _)
        status, payload = hub2.apply_event({
            "table": self.tid, "session": "cc:jugador1-b", "seq": 2,
            "type": "hand_start", "hand_id": GAMEID_498, "button": 1})
        self.assertEqual(status, 200, payload)
        # Mismo rechazo en la segunda sesión (otro proceso).
        status, payload = hub2.apply_event({
            "table": self.tid, "session": "cc:jugador1-b", "seq": 3,
            "type": "action", "hand_id": GAMEID_498, "seat": 3,
            "action": "post", "amount": 0})
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "MONTO_INVALIDO")
        entries = leer_historial(self.historial_path)
        self.assertEqual([e["tipo"] for e in entries],
                         ["MONTO_INVALIDO", "MONTO_INVALIDO"])
        self.assertEqual([e["mano"] for e in entries], [497, 498])
        # La segunda sesión es otra pantalla (cc:jugador1-b): el
        # usuario que registra es el de esa sesión.
        self.assertEqual(entries[1]["usuario"], "jugador1-b")


class TestHistorialIngest(unittest.TestCase):
    def test_snapshot_retenido_queda_en_historial(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial_bugs.jsonl"
            aplicados = []

            def falso_apply(device_id, event):
                aplicados.append(event)
                return {"ok": True, "applied": True, "table": 5,
                        "letra": "A", "table_key": 101}

            translator = CcTranslator(
                device_id="jugador1", apply=falso_apply,
                historial_path=ruta)
            room = {"roomid": 101, "roomName": "Mesa CC 101",
                    "blind": 20, "ante": 0, "seatNum": 6, "roomType": 1,
                    "gameMode": 10, "roomMode": 3, "bombpotType": 0,
                    "clubid": 7, "clubName": "Club Lab"}
            translator.feed_packet(
                paquete_cspacket(rec("cc-001", "RoomInfo", room)))
            self.assertFalse(translator.snapshot_sent)
            entries = leer_historial(ruta)
            # El snapshot queda retenido por dos piezas a la vez:
            # la vía clásica echa en falta TableStatus y la vía por
            # indicios, el DealerInfoRSP (gameid y asientos). Son
            # dos diagnósticos distintos del mismo parón: dos líneas.
            self.assertEqual(
                sorted(e["detalle"] for e in entries),
                ["falta DealerInfoRSP (gameid y asientos)",
                 "falta TableStatus (aún no llega)"], entries)
            self.assertTrue(all(
                e["tipo"] == "SNAPSHOT_RETENIDO"
                and e["usuario"] == "jugador1"
                and e["estado"] == "pendiente" for e in entries))
            self.assertTrue(any("retenido" in w
                                for w in translator.stats()["warnings"]))
            # El reintento con el mismo RoomInfo no duplica.
            translator.feed_packet(
                paquete_cspacket(rec("cc-001", "RoomInfo", room)))
            self.assertEqual(len(leer_historial(ruta)), 2)


class TestDobleFlopTurnReceptor(unittest.TestCase):
    """(d) Promoción a doble board en el receptor + (e) avance de
    calle con board acumulado.

    (d) Un snapshot que declara _DB sobre una mesa sencilla se
    acepta (con el cable de variante) y la mesa queda enrutada al
    cerebro de doble board; sin cable se rechaza, y bajar de _DB
    a sencilla se rechaza siempre. (e) Un board de turn con el
    acumulado recupera el flop perdido y el héroe recibe consejo
    en el turn; un turn con solo su carta nueva se sigue
    rechazando (el flop no se inventa)."""

    GAMEID = "261202202334-15084276-0000601-1"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self.historial_path = tmp / "historial_bugs.jsonl"
        self._sessions = {}

    def tearDown(self):
        self._tmp.cleanup()

    def _mesa(self, variant, *, bb=20.0):
        store = TableStore(self.tables_path)
        try:
            mesa = store.create_table(
                "Mesa doble-flop", variant=variant,
                big_blind=bb, num_seats=6)
        finally:
            store.close()
        return int(mesa["id"])

    def _variante_mesa(self, tid):
        store = TableStore(self.tables_path)
        try:
            return store.get_table(int(tid))["variant"]
        finally:
            store.close()

    def _hub(self, tid, *, con_cable=True):
        cbs = _callbacks_hub(self.tables_path, self._sessions)
        if con_cable:
            def set_variant(tid_, variant):
                s = TableStore(self.tables_path)
                try:
                    s.set_variant(int(tid_), str(variant))
                finally:
                    s.close()

            cbs["set_variant"] = set_variant
        hub = FeedHub(
            advice_sims=50, config_path=None, log_path=None,
            historial_path=self.historial_path, hand_recorder=None,
            gear_store=GearStore(config_path=None), **cbs)
        hub.set_mode(tid, "externa")
        return hub

    @staticmethod
    def _asientos(stacks=(1000.0, 1000.0, 1000.0)):
        return [{"seat": 1, "kind": "yo", "name": "Hero",
                 "stack": stacks[0]},
                {"seat": 2, "kind": "rival", "name": "V1",
                 "stack": stacks[1]},
                {"seat": 3, "kind": "rival", "name": "V2",
                 "stack": stacks[2]}]

    def _snap(self, tid, session, seq, *, variant, boards=None,
              hand=None, stacks=(1000.0, 1000.0, 1000.0)):
        ev = {"table": tid, "session": session, "seq": seq,
              "type": "snapshot", "variant": variant,
              "bb": 20.0, "sb": 10.0,
              "seats": self._asientos(stacks)}
        if boards is not None:
            ev["boards"] = boards
        if hand is not None:
            ev["hand"] = hand
        return ev

    def _ev(self, tid, session, seq, type_, **kw):
        ev = {"table": tid, "session": session, "seq": seq,
              "type": type_}
        ev.update(kw)
        return ev

    def _preflop(self, hub, tid, session, seq, *, hero_cards):
        """hand_start (botón 3) + hero_cards + posteos y calls del
        preflop (SB héroe 10, BB 20, call 20, call 10, check).
        Devuelve el siguiente seq."""
        status, payload = hub.apply_event(self._ev(
            tid, session, seq, "hand_start",
            hand_id=self.GAMEID, button=3))
        self.assertEqual(status, 200, payload)
        status, payload = hub.apply_event(self._ev(
            tid, session, seq + 1, "hero_cards",
            hand_id=self.GAMEID, cards=list(hero_cards)))
        self.assertEqual(status, 200, payload)
        for i, (seat, action, amount) in enumerate([
                (1, "post", 10.0), (2, "post", 20.0),
                (3, "call", 20.0), (1, "call", 10.0),
                (2, "check", None)]):
            kw = {"hand_id": self.GAMEID, "seat": seat,
                  "action": action}
            if amount is not None:
                kw["amount"] = amount
            status, payload = hub.apply_event(self._ev(
                tid, session, seq + 2 + i, "action", **kw))
            self.assertEqual(status, 200, payload)
        return seq + 7

    def _bloque_mano_promocion(self, hero_cards):
        """Bloque hand del snapshot de promoción (preflop, con los
        posteos del preflop ya puestos: stacks 980, apuestas 20)."""
        return {
            "hand_id": self.GAMEID, "button": 3, "street": "preflop",
            "boards": [[], []], "pot_carried": 0, "current_bet": 20,
            "turn_seat": None,
            "seats_state": [
                {"seat": 1, "stack": 980.0, "street_bet": 20.0,
                 "hand_bet": 20.0, "folded": False},
                {"seat": 2, "stack": 980.0, "street_bet": 20.0,
                 "hand_bet": 20.0, "folded": False},
                {"seat": 3, "stack": 980.0, "street_bet": 20.0,
                 "hand_bet": 20.0, "folded": False}],
            "known_cards": {"1": list(hero_cards)}}

    def _promocion(self, single, doble, hero_cards, flop, turn):
        """Mesa sencilla -> snapshot de promoción _DB con mano ->
        flop y turn de 2 boards con consejo. Devuelve el hub."""
        tid = self._mesa(single)
        hub = self._hub(tid)
        session = "cc:jugador1"
        status, payload = hub.apply_event(self._snap(
            tid, session, 1, variant=single, boards=1))
        self.assertEqual(status, 200, payload)
        seq = self._preflop(hub, tid, session, 2,
                            hero_cards=hero_cards)
        status, payload = hub.apply_event(self._snap(
            tid, session, seq, variant=doble, boards=2,
            hand=self._bloque_mano_promocion(hero_cards),
            stacks=(980.0, 980.0, 980.0)))
        self.assertEqual(status, 200, payload)
        self.assertEqual(self._variante_mesa(tid), doble)
        status, payload = hub.apply_event(self._ev(
            tid, session, seq + 1, "board", hand_id=self.GAMEID,
            street="flop", boards=flop))
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["detail"]["board"], "flop")
        self.assertIsNotNone(payload["advice"],
                             "sin consejo en el flop tras la promoción")
        status, payload = hub.apply_event(self._ev(
            tid, session, seq + 2, "board", hand_id=self.GAMEID,
            street="turn", boards=turn))
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["detail"]["board"], "turn")
        self.assertIsNotNone(payload["advice"],
                             "sin consejo en el turn tras la promoción")
        return hub

    def test_snapshot_plo6_db_desde_inicio_aceptado(self):
        tid = self._mesa("PLO6_DB")
        hub = self._hub(tid)
        status, payload = hub.apply_event(self._snap(
            tid, "cc:jugador1", 1, variant="PLO6_DB", boards=2))
        self.assertEqual(status, 200, payload)

    def test_promocion_plo6_a_db_con_mano_y_consejo(self):
        self._promocion(
            "PLO6", "PLO6_DB",
            ["As", "Kd", "Qd", "Jd", "Td", "9d"],
            [["9s", "8h", "6c"], ["Qs", "7h", "3c"]],
            [["5d"], ["2d"]])

    def test_promocion_plo5_a_db_con_mano_y_consejo(self):
        self._promocion(
            "PLO5", "PLO5_DB",
            ["As", "Kd", "Qd", "Jd", "Td"],
            [["9s", "8h", "6c"], ["Qs", "7h", "3c"]],
            [["5d"], ["2d"]])

    def test_promocion_sin_cable_se_rechaza(self):
        tid = self._mesa("PLO6")
        hub = self._hub(tid, con_cable=False)
        session = "cc:jugador1"
        status, _ = hub.apply_event(self._snap(
            tid, session, 1, variant="PLO6", boards=1))
        self.assertEqual(status, 200)
        status, payload = hub.apply_event(self._snap(
            tid, session, 2, variant="PLO6_DB", boards=2))
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "SNAPSHOT_INVALIDO")
        self.assertEqual(self._variante_mesa(tid), "PLO6")

    def test_bajada_db_a_sencilla_se_rechaza(self):
        tid = self._mesa("PLO6_DB")
        hub = self._hub(tid)
        session = "cc:jugador1"
        status, _ = hub.apply_event(self._snap(
            tid, session, 1, variant="PLO6_DB", boards=2))
        self.assertEqual(status, 200)
        status, payload = hub.apply_event(self._snap(
            tid, session, 2, variant="PLO6", boards=1))
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "SNAPSHOT_INVALIDO")
        self.assertEqual(self._variante_mesa(tid), "PLO6_DB")

    def test_turn_acumulado_tras_flop_perdido(self):
        # La secuencia viva (flop rechazado -> turn en preflop):
        # el turn trae el board ACUMULADO (flop + turn) y la calle
        # avanza al turn con consejo para el héroe.
        tid = self._mesa("PLO5")
        hub = self._hub(tid)
        session = "cc:jugador1"
        status, _ = hub.apply_event(self._snap(
            tid, session, 1, variant="PLO5", boards=1))
        self.assertEqual(status, 200)
        seq = self._preflop(hub, tid, session, 2,
                            hero_cards=["As", "Kd", "Qd", "Jd", "Td"])
        status, payload = hub.apply_event(self._ev(
            tid, session, seq, "board", hand_id=self.GAMEID,
            street="turn", cards=["9s", "8h", "6c", "5d"]))
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["detail"]["board"], "turn")
        self.assertEqual(payload["detail"]["calles_recuperadas"],
                         ["flop"])
        self.assertIsNotNone(payload["advice"],
                             "sin consejo en el turn recuperado")

    def test_turn_solo_nuevo_en_preflop_se_rechaza(self):
        # El turn con SOLO su carta nueva no trae el flop: no hay
        # de dónde sacarlo y se sigue rechazando (no se inventa).
        tid = self._mesa("PLO5")
        hub = self._hub(tid)
        session = "cc:jugador1"
        status, _ = hub.apply_event(self._snap(
            tid, session, 1, variant="PLO5", boards=1))
        self.assertEqual(status, 200)
        seq = self._preflop(hub, tid, session, 2,
                            hero_cards=["As", "Kd", "Qd", "Jd", "Td"])
        status, payload = hub.apply_event(self._ev(
            tid, session, seq, "board", hand_id=self.GAMEID,
            street="turn", cards=["5d"]))
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"]["code"], "CALLE_INCORRECTA")

    def test_bomba_flop_y_turn_aconsejan(self):
        # Mano bomba (PLO6_DB): sin preflop, la mano inicia en el
        # flop y el turn sigue, con consejo en las dos calles.
        tid = self._mesa("PLO6_DB")
        hub = self._hub(tid)
        session = "cc:jugador1"
        status, payload = hub.apply_event(self._snap(
            tid, session, 1, variant="PLO6_DB", boards=2,
            hand=None))
        self.assertEqual(status, 200, payload)
        status, payload = hub.apply_event(self._ev(
            tid, session, 2, "hand_start", hand_id=self.GAMEID,
            button=3, hand_kind="bomba"))
        self.assertEqual(status, 200, payload)
        status, payload = hub.apply_event(self._ev(
            tid, session, 3, "hero_cards", hand_id=self.GAMEID,
            cards=["As", "Kd", "Qd", "Jd", "Td", "9d"]))
        self.assertEqual(status, 200, payload)
        # El ante de la bomba (10 por asiento): sin bote el cerebro
        # no decide (bote 0 y nada por igualar); con el ante puesto
        # el flop aconseja.
        for i, seat in enumerate((1, 2, 3)):
            status, payload = hub.apply_event(self._ev(
                tid, session, 4 + i, "action", hand_id=self.GAMEID,
                seat=seat, action="post", amount=10.0))
            self.assertEqual(status, 200, payload)
        status, payload = hub.apply_event(self._ev(
            tid, session, 7, "board", hand_id=self.GAMEID,
            street="flop",
            boards=[["9s", "8h", "6c"], ["Qs", "7h", "3c"]]))
        self.assertEqual(status, 200, payload)
        self.assertIsNotNone(payload["advice"],
                             "sin consejo en el flop de la bomba")
        status, payload = hub.apply_event(self._ev(
            tid, session, 8, "board", hand_id=self.GAMEID,
            street="turn", boards=[["5d"], ["2d"]]))
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["detail"]["board"], "turn")
        self.assertIsNotNone(payload["advice"],
                             "sin consejo en el turn de la bomba")


if __name__ == "__main__":
    unittest.main()
