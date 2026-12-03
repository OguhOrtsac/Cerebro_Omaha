"""Persistencia del estado de mesa en disco (app_local/estado_mesas.py).

El cerebro recuerda sus mesas entre reinicios: el estado (roomid,
variante, ciegas, roster, héroe, letra) se guarda en
``data/estado_mesas.json`` y se restaura al arrancar, para que un
reinicio no borre las mesas aprendidas ni pare el consejo. La mano
activa guardada NUNCA se restaura como mano en curso.

Estas pruebas usan el traductor puro (apply falso) y el servidor
real (panel y enchufe de verdad, sobre bases temporales), como
test_cc_ingest.py. El harness del servidor es un espejo de
TestIngestaServidor.setUp (mismos callbacks y mismos tmp): un
reinicio real recrea el FeedHub (sesiones en memoria) pero conserva
las sqlite (mesas y panel).
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import feed_server  # noqa: E402
from cc_ingest import (  # noqa: E402
    CC_CARD_MAP,
    CcTranslator,
    PppCardCodec,
    load_card_map_text,
)
from cc_server import encode_cspacket, parse_cspacket  # noqa: E402
from estado_mesas import (  # noqa: E402
    ESTADO_TTL_S,
    cargar_estado_dispositivo,
    guardar_estado_dispositivo,
    validar_estado,
)
from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from panel_core import PanelStore  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import (  # noqa: E402
    TableStore,
    build_table_state,
)
from test_cc_ingest import TestIngestaServidor  # noqa: E402

ROOMID = 15084276
GAMEID_1 = "261202202334-15084276-0000471-1"
GAMEID_2 = "261202202334-15084276-0000472-1"
STACKS_1 = (560, 134, 5244, 3690, 536, 5154)
STACKS_2 = (540, 120, 5200, 3600, 500, 5100)
UIDS = (1001, 1002, 1003, 1004, 1005, 1006)


def rec(pid, packet_id, js, *, direction="ServerToClient", uuid=1001):
    """Un registro de tráfico PPP con la forma de toLogString."""
    return {"Date": "2026-12-02T14:00:00", "Pid": pid, "Uuid": uuid,
            "PacketId": packet_id, "PacketDirection": direction,
            "PacketData": "cHBw", "location": "Table", "Json": js}


def paquete_cspacket(registro):
    """Un registro de tráfico (dict) como CSPacket ya decodificado,
    igual que lo entregaría el puente: encode -> parse."""
    texto = json.dumps(registro, ensure_ascii=False)
    data = encode_cspacket(packet_type=registro["PacketId"],
                           direction=1, format=1,
                           data=texto.encode("utf-8"))
    return parse_cspacket(data)


def mano_pista(*, roomid=ROOMID, gameid=GAMEID_1, dealer=3,
               stacks=STACKS_1, con_round_hint=True, con_mano=True,
               solo_dealer=False):
    """Una mano PLO5 por indicios (vivo 2026-12-02/03, mesa
    15084276, SIN RoomInfo ni TableStatus): la primera mano se
    abre con el RoundHint; con ``solo_dealer`` solo llegan los
    DealerInfoRSP (la mano que abre tras un reinicio, antes de
    que llegue ningún RoundHint). El héroe es el asiento 0
    (uid 1001); con dealer=3 es UTG (ciega chica 4, grande 5)."""
    start_info = [{"seatid": i, "chips": c, "isInGame": True}
                  for i, c in enumerate(stacks)]
    secuencia = [
        rec("e0-rs", "RoundStartBRC",
            {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
        rec("e0-win", "WinnerRSP",
            {"winner": [],
             "current_profit": [
                 {"seatid": i, "uid": u, "current_profit": 0}
                 for i, u in enumerate(UIDS)]}),
        rec("e1-dealer-parcial", "DealerInfoRSP",
            {"start_info": [dict(s) for s in start_info],
             "gameid": gameid, "is_in_squid_round": False}),
        rec("e1-dealer", "DealerInfoRSP",
            {"start_info": [dict(s) for s in start_info],
             "gameid": gameid, "is_in_squid_round": False,
             "dealer": dealer, "small_blind": 4, "big_blind": 5}),
    ]
    if solo_dealer:
        return secuencia
    if con_round_hint:
        secuencia.append(rec(
            "e1-hint", "RoundHintMultipleTableRSP",
            {"roomtype": 24, "blind": 7, "ante": 0, "roomid": roomid,
             "room_name": "PLO5 100BB", "seat_num": 6,
             "room_mode": "ROOM_MODE_CLUB",
             "room_type": "OMAHA_ROOM",
             "game_mode": "GAME_MODE_PLO_5_CARDS"}))
    if con_mano:
        secuencia += [
            rec("e1-rs", "RoundStartBRC",
                {"stage": "ROUND_PRE_FLOP", "cur_blind": 2}),
            rec("e1-hc", "HandCardRSP",
                {"card1": 262, "card2": 774, "card3": 515,
                 "card4": 516, "card5": 523, "canViewHand": True}),
            rec("e1-sb", "ActionBRC",
                {"seatid": 4, "actionType": "ACTION_SB", "chips": 2,
                 "handChips": 534}),
            rec("e1-bb", "ActionBRC",
                {"seatid": 5, "actionType": "ACTION_BB", "chips": 4,
                 "handChips": 5150}),
            rec("e1-notify", "ActionNotifyBRC",
                {"seatid": 0, "call_need_chips": 4,
                 "min_chipin": 4, "max_chipin": 500}),
        ]
    return secuencia


def entrada_valida(**cambios):
    """Una entrada de estado válida (fresca), con los cambios que
    se pasen."""
    ahora = datetime.now(timezone.utc).isoformat()
    entrada = {
        "version": 1,
        "guardado_en": ahora,
        "roomid": ROOMID,
        "variante": "PLO5",
        "game_mode": "GAME_MODE_PLO_5_CARDS",
        "sb": 2,
        "bb": 4,
        "num_seats": 6,
        "hero_uid": 1001,
        "hero_seat": 1,
        "letra": "A",
        "table": 4,
        "table_key": ROOMID,
        "descriptor": {"variant": "PLO5", "boards": 1,
                       "format": "cash", "sb": 2, "bb": 4},
        "asientos": [
            {"seatid": i, "uid": u, "name": "s%d" % (i + 1),
             "stack": c}
            for i, (u, c) in enumerate(zip(UIDS, STACKS_1))],
        "stacks": {str(i + 1): c
                   for i, c in enumerate(STACKS_1)},
        "mano_activa_guardada": None,
    }
    entrada.update(cambios)
    return entrada


class TestEstadoMesasArchivo(unittest.TestCase):
    """El archivo data/estado_mesas.json: guardar, cargar,
    validar y compartir entre pantallas."""

    def test_guardar_y_cargar_redondo(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            entrada = entrada_valida()
            self.assertTrue(guardar_estado_dispositivo(
                ruta, "jugador1", entrada))
            self.assertTrue(ruta.exists())
            # Escritura atómica: no queda temporal a medias.
            self.assertFalse((ruta.with_name(
                ruta.name + ".tmp")).exists())
            cargado = cargar_estado_dispositivo(ruta, "jugador1")
            self.assertIsNotNone(cargado)
            self.assertEqual(cargado["roomid"], ROOMID)
            self.assertEqual(cargado["variante"], "PLO5")
            self.assertEqual(cargado["sb"], 2)
            self.assertEqual(cargado["bb"], 4)
            self.assertEqual(len(cargado["asientos"]), 6)
            self.assertEqual(cargado["hero_uid"], 1001)

    def test_dos_pantallas_comparten_el_archivo(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            self.assertTrue(guardar_estado_dispositivo(
                ruta, "jugador1", entrada_valida()))
            asientos2 = [
                {"seatid": i, "uid": u, "name": "s%d" % (i + 1),
                 "stack": c}
                for i, (u, c) in enumerate(
                    zip((2002, 2003, 2004, 2005, 2006, 2007),
                        STACKS_1))]
            self.assertTrue(guardar_estado_dispositivo(
                ruta, "jugador2",
                entrada_valida(roomid=15101584, variante="PLO6",
                               game_mode="GAME_MODE_PLO_6_CARDS",
                               hero_uid=2002, hero_seat=1,
                               descriptor={"variant": "PLO6",
                                           "boards": 1,
                                           "format": "cash",
                                           "sb": 2, "bb": 4},
                               asientos=asientos2)))
            uno = cargar_estado_dispositivo(ruta, "jugador1")
            dos = cargar_estado_dispositivo(ruta, "jugador2")
            self.assertEqual(uno["roomid"], ROOMID)
            self.assertEqual(dos["roomid"], 15101584)
            self.assertEqual(dos["variante"], "PLO6")

    def test_sin_archivo_no_hay_estado_y_no_rompe(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            self.assertIsNone(
                cargar_estado_dispositivo(ruta, "jugador1"))

    def test_archivo_corrupto_se_ignora(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            ruta.write_text("{esto no es json", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(
                    cargar_estado_dispositivo(ruta, "jugador1"))
            ruta.write_text(json.dumps({"version": 99,
                                        "dispositivos": {}}),
                            encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(
                    cargar_estado_dispositivo(ruta, "jugador1"))

    def test_estado_viejo_se_ignora(self):
        viejo = (datetime.now(timezone.utc)
                 - timedelta(seconds=ESTADO_TTL_S + 60)).isoformat()
        entrada = entrada_valida(guardado_en=viejo)
        self.assertIsNone(validar_estado(entrada))
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            # Se guarda fresco y se lee con un «ahora» posterior
            # al TTL: el archivo no miente, el tiempo lo vence.
            self.assertTrue(guardar_estado_dispositivo(
                ruta, "jugador1", entrada_valida()))
            despues = datetime.now(timezone.utc) + timedelta(
                seconds=ESTADO_TTL_S + 60)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(cargar_estado_dispositivo(
                    ruta, "jugador1", ahora=despues))

    def test_entrada_invalida_no_se_guarda(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            for mala in (
                    entrada_valida(roomid=-3),
                    entrada_valida(roomid="15084276"),
                    entrada_valida(variante="PLO9"),
                    entrada_valida(variante="plo5"),
                    entrada_valida(sb=4, bb=4),
                    entrada_valida(sb=0, bb=4),
                    entrada_valida(hero_uid=0),
                    entrada_valida(asientos=[]),
                    entrada_valida(asientos=[
                        {"seatid": 0, "uid": 1002, "name": None,
                         "stack": 100}]),
                    entrada_valida(letra="D"),
                    entrada_valida(version=2)):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertFalse(guardar_estado_dispositivo(
                        ruta, "jugador1", mala))
            self.assertFalse(ruta.exists())


class TestPersistenciaTraductor(unittest.TestCase):
    """El traductor guarda su mesa y la restaura al arrancar."""

    def _traductor(self, estado_path, aplicados=None):
        if aplicados is None:
            aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": ROOMID}

        codec = PppCardCodec(CC_CARD_MAP)
        return CcTranslator(device_id="jugador1",
                            apply=falso_apply, card_codec=codec,
                            estado_path=estado_path), aplicados

    def _alimenta(self, translator, registros):
        for registro in registros:
            translator.feed_packet(paquete_cspacket(registro))

    def test_primera_mano_tras_reinicio_abre_con_el_restaurado(self):
        # La primera mano tras un reinicio se retenía (falta
        # variante/roomid) y la mesa se atoraba. Con el estado
        # restaurado, la mano 2 abre con solo los DealerInfoRSP,
        # antes de que llegue ningún RoundHint.
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            tr1, _ = self._traductor(ruta)
            self._alimenta(tr1, mano_pista())
            stats1 = tr1.stats()
            self.assertEqual(stats1["sent_by_type"].get("snapshot"),
                             1, stats1)
            self.assertEqual(stats1["sent_by_type"].get("hand_start"),
                             1, stats1)
            guardado = cargar_estado_dispositivo(ruta, "jugador1")
            self.assertIsNotNone(guardado)
            self.assertEqual(guardado["roomid"], ROOMID)
            self.assertEqual(guardado["variante"], "PLO5")
            self.assertEqual((guardado["sb"], guardado["bb"]),
                             (2, 4))
            self.assertEqual(len(guardado["asientos"]), 6)
            # Reinicio: traductor nuevo, mismo archivo.
            tr2, _ = self._traductor(ruta)
            self.assertIsNotNone(tr2._restaurado)
            self.assertFalse(tr2.hand_active)
            self.assertIsNone(tr2.hand_id)
            self._alimenta(tr2, mano_pista(
                gameid=GAMEID_2, stacks=STACKS_2, solo_dealer=True))
            stats2 = tr2.stats()
            self.assertEqual(stats2["sent_by_type"].get("snapshot"),
                             1, stats2)
            self.assertEqual(stats2["sent_by_type"].get("hand_start"),
                             1, stats2)
            self.assertTrue(stats2["estado_disco"]["restaurado"])
            self.assertTrue(stats2["estado_disco"]["aplicado"])
            self.assertEqual(tr2.snapshot_roomid, ROOMID)
            self.assertEqual(
                tr2.snapshot_descriptor["variant"], "PLO5")

    def test_sin_estado_la_primera_mano_se_retiene_como_antes(self):
        # Control: sin archivo, los mismos DealerInfoRSP no
        # abren nada (el camino actual no cambia).
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            tr, _ = self._traductor(ruta)
            self._alimenta(tr, mano_pista(solo_dealer=True))
            stats = tr.stats()
            self.assertIsNone(
                stats["sent_by_type"].get("snapshot"), stats)
            self.assertIsNone(
                stats["sent_by_type"].get("hand_start"), stats)

    def test_mano_activa_guardada_no_bloquea_la_siguiente(self):
        # El reinicio en mitad de una mano guardaba la mano
        # activa; al restaurar, la mano NO vuelve como mano en
        # curso fantasma: la siguiente se abre limpia.
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            tr1, _ = self._traductor(ruta)
            self._alimenta(tr1, mano_pista())
            self.assertTrue(tr1.hand_active)
            guardado = cargar_estado_dispositivo(ruta, "jugador1")
            self.assertIsNotNone(guardado)
            self.assertIsNotNone(
                guardado.get("mano_activa_guardada"))
            self.assertEqual(
                guardado["mano_activa_guardada"]["hand_id"],
                GAMEID_1)
            tr2, _ = self._traductor(ruta)
            self.assertFalse(tr2.hand_active)
            self.assertIsNone(tr2.hand_id)
            self._alimenta(tr2, mano_pista(
                gameid=GAMEID_2, stacks=STACKS_2, solo_dealer=True))
            stats2 = tr2.stats()
            self.assertEqual(stats2["sent_by_type"].get("snapshot"),
                             1, stats2)
            self.assertEqual(stats2["sent_by_type"].get("hand_start"),
                             1, stats2)
            self.assertEqual(tr2.hand_id, GAMEID_2)

    def test_otra_mesa_descarta_el_estado_restaurado(self):
        # El jugador cambió de mesa tras el reinicio: el estado
        # guardado (mesa anterior) no se usa para la nueva.
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            tr1, _ = self._traductor(ruta)
            self._alimenta(tr1, mano_pista())
            self.assertIsNotNone(
                cargar_estado_dispositivo(ruta, "jugador1"))
            tr2, _ = self._traductor(ruta)
            self.assertIsNotNone(tr2._restaurado)
            otra = "261202202334-15081102-0000471-1"
            self._alimenta(tr2, mano_pista(
                roomid=15081102, gameid=otra, solo_dealer=True))
            # El gameid de otra mesa no corrobora el guardado:
            # sigue pendiente (sin usar) hasta que llegue una
            # corroboración en vivo de la mesa nueva.
            self.assertIsNotNone(tr2._restaurado)
            self.assertIsNone(
                tr2.stats()["sent_by_type"].get("snapshot"))
            # El RoundHint de la mesa nueva confirma OTRA mesa:
            # el guardado se descarta, y la mesa nueva se arma
            # con datos EN VIVO (no del estado viejo): el
            # snapshot sale con el roomid nuevo.
            self._alimenta(tr2, [rec(
                "otra-hint", "RoundHintMultipleTableRSP",
                {"roomtype": 24, "blind": 7, "ante": 0,
                 "roomid": 15081102, "room_name": "PL5 50BB",
                 "seat_num": 6, "room_mode": "ROOM_MODE_CLUB",
                 "room_type": "OMAHA_ROOM",
                 "game_mode": "GAME_MODE_PLO_5_CARDS"})])
            self.assertIsNone(tr2._restaurado)
            self.assertEqual(
                tr2.stats()["sent_by_type"].get("snapshot"), 1)
            self.assertEqual(tr2.snapshot_roomid, 15081102)

    def test_estado_corrupto_no_rompe_el_traductor(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "estado_mesas.json"
            ruta.write_text("{corrupto", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                tr, _ = self._traductor(ruta)
            self.assertIsNone(tr._restaurado)
            # El traductor sigue el camino actual: la mano por
            # indicios (con RoundHint) se abre igual.
            self._alimenta(tr, mano_pista())
            stats = tr.stats()
            self.assertEqual(stats["sent_by_type"].get("snapshot"),
                             1, stats)
            self.assertEqual(stats["sent_by_type"].get("hand_start"),
                             1, stats)

    def test_sin_ruta_de_estado_no_hay_persistencia(self):
        tr, _ = self._traductor(None)
        self.assertIsNone(tr._estado_path)
        self.assertIsNone(tr._restaurado)
        self._alimenta(tr, mano_pista())
        stats = tr.stats()
        self.assertEqual(stats["sent_by_type"].get("snapshot"),
                         1, stats)
        self.assertIsNone(stats["estado_disco"]["archivo"])


class TestPersistenciaServidor(unittest.TestCase):
    """El reinicio del servicio (proceso nuevo) reabre la mesa y
    el consejo vuelve: el traductor restaura el estado y el feed
    (también nuevo) acepta el snapshot con seq=1."""

    def setUp(self):
        self._h = TestIngestaServidor()
        self._h.setUp()
        self._old_codec = feed_server._CC_CARD_CODEC
        self._old_codec_loaded = feed_server._CC_CARD_CODEC_LOADED
        feed_server._CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        feed_server._CC_CARD_CODEC_LOADED = True
        self.data_dir = Path(self._h._tmp.name) / "data"

    def tearDown(self):
        feed_server._CC_CARD_CODEC = self._old_codec
        feed_server._CC_CARD_CODEC_LOADED = self._old_codec_loaded
        self._h.tearDown()

    def _construir_feed(self, config_path=None):
        """Un FeedHub nuevo con los mismos callbacks del harness
        (espejo de TestIngestaServidor.setUp): el reinicio recrea
        el feed (sesiones en memoria) pero conserva las sqlite."""
        tables_path = self._h.tables_path
        sesiones = self._h._sessions

        def get_table(tid):
            s = TableStore(tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = sesiones.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                sesiones[int(table["id"])] = session
            return session

        def reset_session(tid):
            sesiones.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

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

        return FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            advice_sims=50, config_path=config_path, log_path=None,
            hand_recorder=None, gear_store=GearStore(config_path=None))

    def _reiniciar_servicio(self):
        """Un reinicio del proceso: traductores y sesiones en
        memoria mueren; el FeedHub se recrea; las sqlite (mesas,
        panel), data/estado_mesas.json y los modos de fuente
        sobreviven.

        Los modos de fuente («externa») persisten en producción
        en data/feed_config.json (el FeedHub los guarda al
        cambiar y los lee al arrancar); el harness usa
        config_path=None, así que el test escribe ese archivo
        con los modos del feed viejo y el feed nuevo lo lee —
        igual que haría el arranque real."""
        cfg = self.data_dir / "feed_config.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(
            {"tables": {str(k): v
                        for k, v in self._h._feed._modes.items()}},
            ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        feed_server._CC_TRANSLATORS.clear()
        feed_server._SESSIONS.clear()
        self._h._sessions.clear()
        feed_server._FEED = self._construir_feed(config_path=cfg)

    def _alimenta_servidor(self, registros):
        for registro in registros:
            feed_server._cc_ingest_packet(
                "jugador1", paquete_cspacket(registro))

    def test_reinicio_reabre_la_mano_y_vuelve_el_consejo(self):
        self._alimenta_servidor(mano_pista())
        tr1 = feed_server._CC_TRANSLATORS["jugador1"]
        stats1 = tr1.stats()
        self.assertEqual(stats1["sent_by_type"].get("snapshot"),
                         1, stats1)
        self.assertEqual(stats1["sent_by_type"].get("hand_start"),
                         1, stats1)
        self.assertEqual(stats1["letra"], "A")
        self.assertTrue(self._h.bridge.sent,
                        "el consejo debió llegar como SCAction")
        estado_path = self.data_dir / "estado_mesas.json"
        self.assertTrue(estado_path.exists(), estado_path)
        guardado = cargar_estado_dispositivo(estado_path, "jugador1")
        self.assertIsNotNone(guardado)
        self.assertEqual(guardado["roomid"], ROOMID)
        mesa = self._h._tabla_por_huella(str(ROOMID))
        self.assertIsNotNone(mesa)
        self.assertEqual(mesa["variant"], "PLO5")
        consejos_antes = len(self._h.bridge.sent)
        # Reinicio en mitad de sesión (la mano 1 sigue activa:
        # sin WinnerRSP, no se cerró).
        self.assertTrue(tr1.hand_active)
        self._reiniciar_servicio()
        # Mano 2 SIN RoundHint previo: solo los DealerInfoRSP.
        self._alimenta_servidor(mano_pista(
            gameid=GAMEID_2, stacks=STACKS_2, solo_dealer=True))
        tr2 = feed_server._CC_TRANSLATORS["jugador1"]
        stats2 = tr2.stats()
        self.assertEqual(stats2["sent_by_type"].get("snapshot"),
                         1, stats2)
        self.assertEqual(stats2["sent_by_type"].get("hand_start"),
                         1, stats2)
        self.assertEqual(stats2["letra"], "A")
        self.assertTrue(tr2.hand_active)
        self.assertEqual(tr2.hand_id, GAMEID_2)
        mesa2 = self._h._tabla_por_huella(str(ROOMID))
        self.assertIsNotNone(mesa2)
        self.assertEqual(mesa2["variant"], "PLO5")
        # La cola de la mano (cartas + posteos + turno del héroe)
        # vuelve a aconsejar tras el reinicio.
        self._alimenta_servidor(mano_pista(
            gameid=GAMEID_2, stacks=STACKS_2, solo_dealer=False)[4:])
        self.assertGreater(len(self._h.bridge.sent), consejos_antes,
                           "el consejo debió volver tras el reinicio")


if __name__ == "__main__":
    unittest.main()
