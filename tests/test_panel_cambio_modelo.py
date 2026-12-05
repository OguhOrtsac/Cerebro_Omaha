"""Arreglos de la rama panel-cambio-modelo-mystery-bounty (2026-12-04).

1. Panel /asignar: el cambio de modelo no bloquea la ingesta
   (la sincronización inmediata sale de /asignar; el mecanismo es
   modelo_pendiente + aplicación en la siguiente mano).
2. MYSTERY_BOUNTY -> HOLDEM (torneo Hold'em sin NLH/HOLD en el
   nombre; GAME_MODE_MTT_ENTITY sigue por room_type).
3. Restauración del estado declarado tras reinicio (factor +
   bomba): el descriptor guardado puebla feed.declared.
4. Autodiagnóstico: AVISO cuando el consejo cae a tráfico por
   falta de factor; vigilante de mesa atorada.
5. Mesa partida (bug 5): reset de variante al cambiar de mesa;
   un roomid no se parte en dos mesas. Reset DIFERIDO: si el
   cambio llega con mano en curso, queda pendiente y se ejecuta
   al cerrarse la mano (o en el siguiente snapshot sin mano).
6. Consejo enviado-no-mostrado (bug 6): confirmación de envío
   (socket roto -> ERROR y desconexión, no «enviado»); ALL del
   SCSettings solo con los tres modos (Hugo: sin botones de tipo
   de juego en el overlay; la variante la trae el tráfico).
7. Panel: se quita «Conectados ahora» (siempre vacía).
8. Panel: «Mesas activas» solo con héroe nuestro jugando ahora.
9/10. Panel: cartas del héroe y boards (ambos en doble board).
11. Sitting out / robar la ciega: PENDIENTE (sin señal en el
    tráfico; ver reporte). No hay test aquí.
Parón recurrente: sin deadlock clásico (locks RLock, orden
consistente); GearStore ya no reescribe el archivo sin cambio.
"""

import io
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import cc_ingest  # noqa: E402
import feed_server  # noqa: E402
from cc_ingest import CcTranslator, _game_mode_variant  # noqa: E402
from cc_server import (  # noqa: E402
    CCBridge,
    DEFAULT_SETTINGS,
    screen_amount,
)
from feed_core import FeedHub, _TableFeed  # noqa: E402
from gear_core import GearStore  # noqa: E402
from mesas_dinamicas import resolve_event_table  # noqa: E402
from panel_core import PanelStore  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402


# ---------------------------------------------------------------- MYSTERY
class TestMysteryBounty(unittest.TestCase):
    def test_mystery_bounty_es_holdem(self):
        # Vivo 2026-12-04, mesa 15164050: el torneo Hold'em manda
        # GAME_MODE_MYSTERY_BOUNTY (sin NLH/HOLD/PLO/OMAHA).
        self.assertEqual(
            _game_mode_variant("GAME_MODE_MYSTERY_BOUNTY"), "HOLDEM")

    def test_mtt_entity_no_mapea_directo_a_holdem(self):
        # GAME_MODE_MTT_ENTITY (17) sigue por room_type (MTT sin
        # OMAHA -> HOLDEM); el game_mode solo no lo resuelve.
        self.assertNotEqual(
            _game_mode_variant("GAME_MODE_MTT_ENTITY"), "HOLDEM")

    def test_plo_sigue_siendo_plo(self):
        # Los game_mode de Omaha NO se resuelven a HOLDEM (ni el
        # MYSTERY_BOUNTY con OMAHA en el nombre).
        self.assertNotEqual(
            _game_mode_variant("GAME_MODE_PLO_5_CARDS_CALLTIME"),
            "HOLDEM")
        self.assertNotEqual(
            _game_mode_variant("GAME_MODE_MYSTERY_BOUNTY_OMAHA"),
            "HOLDEM")


# ------------------------------------------------------------------- PANEL
class TestPanelModeloPendiente(unittest.TestCase):
    """El mecanismo que /asignar usa ahora: pendiente + aplicación
    en la siguiente mano (sin sincronización inmediata)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = PanelStore(Path(self._tmp.name) / "panel.sqlite")
        self.user = self.store.create_user(
            "jugador3", "password123", nombre="Jugador 3")
        self.table_id = 15

    def tearDown(self):
        self._tmp.cleanup()

    def _asignar_base(self):
        self.store.assign(self.table_id, self.user["id"], "A",
                          "BASE_C1", variant="PLO5",
                          dispositivo="jugador3")

    def test_pendiente_no_toca_el_modelo_actual(self):
        self._asignar_base()
        self.store.set_modelo_pendiente(
            self.table_id, "A", "SUELTO", variant="PLO5",
            mano_actual=235)
        asign = self.store.assignment_for_letter(self.table_id, "A")
        self.assertEqual(asign["modelo"], "BASE_C1")
        self.assertEqual(asign["modelo_pendiente"], "SUELTO")

    def test_pendiente_se_aplica_en_la_mano_siguiente(self):
        self._asignar_base()
        self.store.set_modelo_pendiente(
            self.table_id, "A", "SUELTO", variant="PLO5",
            mano_actual=235)
        # Misma mano: no se aplica todavía.
        self.store.apply_pending_models(self.table_id, 235)
        asign = self.store.assignment_for_letter(self.table_id, "A")
        self.assertEqual(asign["modelo"], "BASE_C1")
        # Mano siguiente: se aplica y se limpia el pendiente.
        self.store.apply_pending_models(self.table_id, 236)
        asign = self.store.assignment_for_letter(self.table_id, "A")
        self.assertEqual(asign["modelo"], "SUELTO")
        self.assertIsNone(asign.get("modelo_pendiente"))


# ------------------------------------------------------- RESTAURACIÓN (3)
class TestRestauracionDeclarada(unittest.TestCase):
    """El descriptor guardado puebla lo declarado (factor+bomba)."""

    def _translator(self):
        return CcTranslator(
            device_id="jugador2",
            apply=lambda device, ev: {"ok": True},
            estado_path=None, historial_path=None)

    def test_completar_con_restaurado_llena_lo_que_falta(self):
        tr = self._translator()
        tr.snapshot_descriptor = {
            "variant": "PLO6_DB", "format": "cash",
            "display_factor": 0.034,
            "special_hands": {"bomba": {"every": "todas"}},
        }
        desc = tr._completar_con_restaurado({})
        self.assertEqual(desc.get("variant"), "PLO6_DB")
        self.assertEqual(desc.get("format"), "cash")
        self.assertEqual(desc.get("display_factor"), 0.034)
        self.assertEqual(desc.get("special_hands"),
                         {"bomba": {"every": "todas"}})

    def test_completar_con_restaurado_no_pisa_lo_vivo(self):
        tr = self._translator()
        tr.snapshot_descriptor = {
            "variant": "PLO6_DB", "format": "cash",
            "display_factor": 0.034,
            "special_hands": {"bomba": {"every": "todas"}},
        }
        desc = tr._completar_con_restaurado({"variant": "PLO5"})
        self.assertEqual(desc.get("variant"), "PLO5")
        self.assertEqual(desc.get("format"), "cash")

    def test_factor_respaldo_doble_board_0_03_y_mensaje_1_2(self):
        # Mesa PLO6_DB restaurada sin RoomInfo y sin factor
        # declarado: el respaldo por formato/variante es 0.03 y
        # el consejo de 40 sale como 1.2 en pantalla, no 40.
        feed = _TableFeed()
        feed.declared = {"format": "cash", "variant": "PLO6_DB"}
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.03)
        self.assertEqual(
            screen_amount(40, {"display_factor": 0.03}), 1.2)

    def test_factor_sin_formato_es_none(self):
        feed = _TableFeed()
        feed.declared = {}
        self.assertIsNone(FeedHub._factor_pantalla(feed))

    def test_factor_declarado_manda(self):
        feed = _TableFeed()
        feed.declared = {"format": "cash", "variant": "PLO6_DB",
                         "display_factor": 0.034}
        self.assertEqual(FeedHub._factor_pantalla(feed), 0.034)


class TestGearStoreSinCambioNoGuarda(unittest.TestCase):
    def test_set_selection_igual_no_reescribe(self):
        store = GearStore(config_path=None)
        store.set_selection(17, 1, "BASE_C1")
        with mock.patch.object(store, "_save") as save:
            store.set_selection(17, 1, "BASE_C1")
            save.assert_not_called()
        with mock.patch.object(store, "_save") as save:
            store.set_selection(17, 1, "SUELTO")
            save.assert_called_once()


# ------------------------------------------------------------ MESA PARTIDA
class TestResetCambioMesa(unittest.TestCase):
    """Bug 5: al cambiar de mesa (roomid distinto) el traductor
    resetea la variante y el estado, y re-detecta la nueva."""

    def _translator_en_plo6db(self):
        tr = CcTranslator(
            device_id="jugador2",
            apply=lambda device, ev: {"ok": True},
            estado_path=None, historial_path=None)
        tr.snapshot_sent = True
        tr.snapshot_roomid = 15139914
        tr.table = 17
        tr.table_key = "15139914"
        tr.room_info = {"roomid": 15139914,
                        "gameMode": "GAME_MODE_PLO_6_CARDS",
                        "additionalBoard": 1}
        tr.snapshot_descriptor = {"variant": "PLO6_DB",
                                  "format": "cash"}
        tr._doble_board_visto = True
        tr._doble_board_roomid = 15139914
        tr.hero_uid = 14070302
        tr.hero_seat = 3
        return tr

    def test_dealer_info_de_otra_mesa_resetea_la_variante(self):
        tr = self._translator_en_plo6db()
        tr._ensure_snapshot = lambda force=False: False
        tr._resync_snapshot = lambda: False
        tr._start_hand = lambda record: None
        # DealerInfoRSP de la mesa nueva (PLO5, roomid 15176997):
        # su gameid lleva el roomid nuevo en el 2º segmento.
        tr._on_dealer_info(
            None, {"gameid": "261205062339-15176997-0000002-1"})
        self.assertFalse(tr.snapshot_sent)
        self.assertEqual(tr.snapshot_descriptor, {})
        self.assertIsNone(tr.room_info)
        self.assertIsNone(tr.table)
        self.assertFalse(tr._doble_board_visto)
        # El gameid de la mano nueva sobrevive al reset (para que
        # el snapshot nuevo confirme el roomid).
        self.assertEqual(tr._roomid_gameid, 15176997)
        self.assertEqual(
            tr.hand_id_candidates.get("dealer"),
            "261205062339-15176997-0000002-1")

    def test_dealer_info_de_la_misma_mesa_no_resetea(self):
        tr = self._translator_en_plo6db()
        tr._ensure_snapshot = lambda force=False: False
        tr._resync_snapshot = lambda: False
        tr._start_hand = lambda record: None
        tr._on_dealer_info(
            None, {"gameid": "261205062339-15139914-0000124-1"})
        self.assertTrue(tr.snapshot_sent)
        self.assertEqual(
            tr.snapshot_descriptor.get("variant"), "PLO6_DB")

    def test_reset_si_cambio_mesa_por_roomid_confirmado(self):
        tr = self._translator_en_plo6db()
        tr._roomid_gameid = 15176997
        tr._roomid_hint = 15176997  # corrobora el gameid
        self.assertTrue(tr._reset_si_cambio_mesa())
        self.assertFalse(tr.snapshot_sent)
        self.assertIsNone(tr.snapshot_roomid)

    def test_cambio_mesa_diferido_se_ejecuta_al_cerrar_la_mano(self):
        # Caso vivo 2026-12-04, mesas 17/18: mesa PLO6_DB con mano
        # en curso -> mesa PLO5 15176997. Sin reinicio, el cambio
        # se difiere (pendiente) y se ejecuta al cerrarse la mano;
        # el traductor re-detecta PLO5 (5 cartas, board plano) y
        # no se parte la mesa (el resolver ya lo cubre: un roomid,
        # una mesa).
        tr = self._translator_en_plo6db()
        tr.hand_active = True
        tr.hand_id = "261203063141-15139914-0000124-1"
        tr._roomid_entrada = 15139914
        room_nueva = {"roomid": 15176997,
                      "gameMode": "GAME_MODE_PLO_5_CARDS",
                      "additionalBoard": 0}
        record = SimpleNamespace(
            raw={"PacketData": "AAAA"},
            packet_id_short="EnterRoomRSP",
            direction="ServerToClient", line_no=1)
        with mock.patch.object(
                cc_ingest, "decode_packet_data",
                return_value={"roomInfo": room_nueva}):
            tr._on_enter_room(record, {})
        # El cambio quedó PENDIENTE (no se ejecutó con la mano en
        # curso) y NO hay estado mezclado: el snapshot sigue la
        # mesa vieja y la entrada también (la RoomInfo nueva no se
        # procesó).
        self.assertEqual(tr._cambio_mesa_pendiente, 15176997)
        self.assertEqual(tr.snapshot_roomid, 15139914)
        self.assertEqual(tr.snapshot_descriptor.get("variant"),
                         "PLO6_DB")
        self.assertEqual(tr._roomid_entrada, 15139914)
        # El RoomInfo sigue siendo el de la mesa vieja (el nuevo
        # no se procesó mientras la mano siga en curso).
        self.assertEqual(tr.room_info.get("roomid"), 15139914)
        self.assertEqual(tr.room_info.get("additionalBoard"), 1)
        self.assertTrue(tr.hand_active)
        # La mano se cierra (WinnerRSP): el cambio pendiente se
        # ejecuta (reset a la mesa nueva).
        tr._on_winner(
            SimpleNamespace(packet_id_short="WinnerRSP",
                            direction="ServerToClient", line_no=2),
            {"winner": [{"seatid": 0}], "currentProfit": []})
        self.assertIsNone(tr._cambio_mesa_pendiente)
        self.assertFalse(tr.snapshot_sent)
        self.assertIsNone(tr.snapshot_roomid)
        self.assertEqual(tr.snapshot_descriptor, {})
        self.assertFalse(tr._doble_board_visto)
        self.assertFalse(tr.hand_active)
        self.assertEqual(tr._roomid_entrada, 15176997)
        # La mesa nueva se re-detecta PLO5: la variante vieja
        # PLO6_DB no contamina (el RoomInfo nuevo trae PLO5 sin
        # additionalBoard).
        variante = tr._variante_snapshot(
            _game_mode_variant(room_nueva["gameMode"]), room_nueva)
        self.assertEqual(variante, "PLO5")
        self.assertFalse(tr._doble_board_confirmado())

    def test_cambio_diferido_se_descarta_si_vuelve_a_la_mesa_vieja(self):
        # El jugador entra a otra mesa con mano en curso (pendiente)
        # pero vuelve a la mesa del snapshot antes de que la mano se
        # cierre: el pendiente queda obsoleto y se descarta.
        tr = self._translator_en_plo6db()
        tr.hand_active = True
        tr.hand_id = "261203063141-15139914-0000124-1"
        tr._roomid_entrada = 15139914
        room_nueva = {"roomid": 15176997,
                      "gameMode": "GAME_MODE_PLO_5_CARDS"}
        record = SimpleNamespace(
            raw={"PacketData": "AAAA"},
            packet_id_short="EnterRoomRSP",
            direction="ServerToClient", line_no=1)
        with mock.patch.object(
                cc_ingest, "decode_packet_data",
                return_value={"roomInfo": room_nueva}):
            tr._on_enter_room(record, {})
        self.assertEqual(tr._cambio_mesa_pendiente, 15176997)
        # Vuelve a entrar a la mesa vieja (la del snapshot).
        room_vieja = {"roomid": 15139914,
                      "gameMode": "GAME_MODE_PLO_6_CARDS",
                      "additionalBoard": 1}
        with mock.patch.object(
                cc_ingest, "decode_packet_data",
                return_value={"roomInfo": room_vieja}):
            tr._on_enter_room(record, {})
        self.assertIsNone(tr._cambio_mesa_pendiente)
        self.assertEqual(tr.snapshot_roomid, 15139914)
        self.assertEqual(tr.snapshot_descriptor.get("variant"),
                         "PLO6_DB")

    def test_cambio_pendiente_se_ejecuta_en_ensure_snapshot(self):
        # Red de seguridad: si la mano se cerró sin WinnerRSP (sin
        # pasar por _on_winner), el siguiente snapshot sin mano
        # activa ejecuta el cambio pendiente.
        tr = self._translator_en_plo6db()
        tr.hand_active = False
        tr._cambio_mesa_pendiente = 15176997
        tr._ensure_snapshot = lambda force=False: False
        # _ensure_snapshot_pista llama al ejecutor antes de
        # comprobar snapshot_sent; aquí se prueba el ejecutor
        # directo (el gancho es la misma llamada).
        self.assertTrue(tr._ejecutar_cambio_mesa_pendiente())
        self.assertIsNone(tr._cambio_mesa_pendiente)
        self.assertFalse(tr.snapshot_sent)
        self.assertEqual(tr._roomid_entrada, 15176997)


class TestResolverSinPartirMesa(unittest.TestCase):
    """Bug 5 (resolutor): un roomid no se parte en dos mesas."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = TableStore(Path(self._tmp.name) / "mesas.sqlite")

    def tearDown(self):
        self._tmp.cleanup()

    def _snapshot(self, roomid, variant="PLO5", table=None):
        return {"type": "snapshot", "table": table,
                "session": "ses-1", "seq": 1,
                "source_screen": "jugador1",
                "table_key": roomid, "variant": variant,
                "boards": 1, "format": "cash", "sb": 2.0, "bb": 4.0,
                "seats": [{"seat": s, "kind": "rival",
                           "name": f"J{s}", "stack": 2000.0}
                          for s in range(1, 6)]}

    def test_mismo_roomid_variante_distinta_una_sola_mesa(self):
        id1, creada, _ = resolve_event_table(
            self.store, self._snapshot(15176997, "PLO5"))
        self.assertTrue(creada)
        # Segunda pantalla, misma mesa física, variante rancia
        # (PLO6_DB): NO se crea otra mesa; manda la primera.
        id2, creada2, avisos = resolve_event_table(
            self.store, self._snapshot(15176997, "PLO6_DB"))
        self.assertFalse(creada2)
        self.assertEqual(id2, id1)
        self.assertTrue(any(a.get("code") == "VARIANTE_CONFLICTO"
                            for a in avisos), avisos)

    def test_mismo_roomid_numero_distinto_resuelve_huella(self):
        id1, _, _ = resolve_event_table(
            self.store, self._snapshot(15176997, "PLO5"))
        resuelto, creada, avisos = resolve_event_table(
            self.store, self._snapshot(15176997, "PLO5",
                                      table=id1 + 9))
        self.assertEqual(resuelto, id1)
        self.assertFalse(creada)
        self.assertTrue(any(a.get("code") == "HUELLA_NO_COINCIDE"
                            for a in avisos), avisos)

    def test_promocion_doble_board_pasa_sin_override(self):
        # La promoción a doble board EN JUEGO (PLO6 -> PLO6_DB por
        # second_board) NO es un conflicto de variante: el resolver
        # deja pasar la variante del evento para que la unión la
        # aplique como promoción. Pisarla a la sencilla dejaba la
        # mesa en PLO6 y el board de 2 se rechazaba con
        # NUMERO_CARTAS (test_entrada_perdida_reenruta_a_doble).
        id1, _, _ = resolve_event_table(
            self.store, self._snapshot(15176997, "PLO6"))
        ev = self._snapshot(15176997, "PLO6_DB")
        ev["boards"] = 2
        id2, creada2, avisos = resolve_event_table(self.store, ev)
        self.assertFalse(creada2)
        self.assertEqual(id2, id1)
        self.assertEqual(ev["variant"], "PLO6_DB")
        self.assertEqual(ev["boards"], 2)
        self.assertFalse(any(a.get("code") == "VARIANTE_CONFLICTO"
                             for a in avisos), avisos)


# ------------------------------------------------------- CONSEJO / ENVÍO
class TestEnvioConsejo(unittest.TestCase):
    """Bug 6: el envío confirma si los bytes salieron; un socket
    roto se cierra y se reporta como ERROR, no como «enviado»."""

    def test_all_solo_los_tres_modos(self):
        # Corrección de Hugo 2026-12-04: ALL trae SOLO los tres
        # modos (manual/semiautomático/automático); los tipos de
        # juego (plo5, plo6, nlh, holdem) NO se muestran en el
        # overlay — la variante la trae el tráfico de la mesa.
        # selectedGameType se sigue mandando aparte para que la
        # APK sepa la variante, pero no aparece como botón.
        all_ = DEFAULT_SETTINGS["gameTypes"]["options"]["ALL"]
        self.assertEqual(all_,
                         ["manual", "semiautomatic", "automatic"])
        for nombre in ("plo5", "plo6", "nlh", "holdem"):
            self.assertNotIn(nombre, all_)
        self.assertEqual(
            DEFAULT_SETTINGS["gameTypes"]["options"][
                "selectedGameType"], "plo5")

    def test_socket_roto_devuelve_false_y_desconecta(self):
        bridge = CCBridge()
        # Un socketpair: el puente escribe en uno, el otro se
        # cierra para simular un cliente muerto.
        a, b = socket.socketpair()
        b.close()
        with mock.patch.object(
                bridge, "_clients",
                {"jugador1": {"conn": a, "lock": __import__(
                    "threading").Lock(), "usuario": "jugador1"}}):
            with mock.patch.object(bridge, "_lock",
                                   __import__("threading").RLock()):
                # Forzar el fallo: cerrar también el lado del
                # puente tras registrar el cliente.
                a.close()
                enviado = bridge.send_action(
                    "jugador1", "CHECK", 0.0, message="CHECK")
        self.assertFalse(enviado)
        self.assertFalse(bridge.is_connected("jugador1"))

    def test_is_connected(self):
        bridge = CCBridge()
        a, b = socket.socketpair()
        try:
            with mock.patch.object(
                    bridge, "_clients",
                    {"jugador1": {"conn": a, "lock": __import__(
                        "threading").Lock()}}):
                self.assertTrue(bridge.is_connected("jugador1"))
                self.assertFalse(bridge.is_connected("jugador2"))
        finally:
            a.close()
            b.close()

    def test_delay_accion_entre_1000_y_3000_ms(self):
        # Cambio de Hugo 2026-12-04: el retardo aleatorio de la
        # acción en SEMI/AUTO pasa de 2000-5000 ms a 1000-3000 ms,
        # y se mide desde que le toca el turno al héroe, no
        # desde que llega el consejo. El texto del consejo sigue
        # inmediato; solo cambia el rango del delay de ejecución.
        from cc_server import (  # noqa: E402
            ACTION_DELAY_MAX_MS,
            ACTION_DELAY_MIN_MS,
            decision_delay_ms,
        )
        self.assertEqual(ACTION_DELAY_MIN_MS, 1000)
        self.assertEqual(ACTION_DELAY_MAX_MS, 3000)
        import random as _random
        rng = _random.Random(1234)
        for _ in range(200):
            d = decision_delay_ms("CALL", rng=rng)
            self.assertGreaterEqual(d, ACTION_DELAY_MIN_MS)
            self.assertLessEqual(d, ACTION_DELAY_MAX_MS)


# ------------------------------------------------------------------ PANEL
class TestPanelSinConectadosAhora(unittest.TestCase):
    """Bug 7: la sección «Conectados ahora» ya no se renderiza."""

    def test_panel_no_tiene_conectados_ahora(self):
        html = (ROOT / "panel.html").read_text(encoding="utf-8")
        # La tarjeta (el botón con el 🟢) ya no existe; solo queda
        # el comentario que explica que se quitó.
        self.assertNotIn("🟢 Conectados ahora", html)
        self.assertNotIn("conectados-lista", html)
        self.assertNotIn('id="conectados-lista"', html)
        # La lista de asignados SÍ queda (es la que usa Hugo).
        self.assertIn("asignados-lista", html)
        self.assertIn("En la mesa (asignados)", html)


class TestMesasActivasEstrictas(unittest.TestCase):
    """Bug 8: solo mesas con héroe nuestro conectado y sentado."""

    def test_sin_equipo_no_cuenta(self):
        vista = {"fase": "hand", "hand_id": "h1",
                 "jugadores": [
                     {"seat": 1, "kind": "rival", "cartas": None},
                     {"seat": 2, "kind": "rival", "cartas": None}]}
        self.assertFalse(
            feed_server._mesa_tiene_equipo_conectado(18, vista))

    def test_equipo_sin_conexion_no_cuenta(self):
        vista = {"fase": "hand", "hand_id": "h1",
                 "jugadores": [
                     {"seat": 1, "kind": "yo", "cartas": ["Ah"]},
                     {"seat": 2, "kind": "rival", "cartas": None}]}
        with mock.patch.object(feed_server, "_CC", None), \
                mock.patch.object(feed_server, "_screen_seats",
                                  return_value={"A": 1}):
            self.assertFalse(
                feed_server._mesa_tiene_equipo_conectado(18, vista))

    def test_equipo_conectado_si_cuenta(self):
        vista = {"fase": "hand", "hand_id": "h1",
                 "jugadores": [
                     {"seat": 1, "kind": "yo", "cartas": ["Ah"]},
                     {"seat": 2, "kind": "rival", "cartas": None}]}
        puente = mock.Mock()
        puente.is_connected.return_value = True
        panel = mock.Mock()
        panel.assignment_for_letter.return_value = {
            "usuario": "jugador3", "dispositivo": "jugador3-abc"}
        with mock.patch.object(feed_server, "_CC", puente), \
                mock.patch.object(feed_server, "_PANEL", panel), \
                mock.patch.object(feed_server, "_screen_seats",
                                  return_value={"A": 1}):
            self.assertTrue(
                feed_server._mesa_tiene_equipo_conectado(18, vista))


# --------------------------------------------------------- CARTAS / BOARDS
class TestPanelCartasYBoards(unittest.TestCase):
    """Bugs 9/10: el panel muestra las cartas del héroe (aunque
    la vista de compañeros esté apagada) y los boards."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 18 PLO5", "PLO5", big_blind=4.0,
            num_seats=5, huella="15176997")["id"]
        store.close()

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                from plo6_engine.table_session import TableSession
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def get_photo(tid):
            from plo6_engine.tables import build_table_state
            table = get_table(tid)
            return build_table_state(table,
                                     get_session(table).snapshot())

        def reseat(tid, cast):
            s = TableStore(self.tables_path)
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
            s = TableStore(self.tables_path)
            try:
                for seat, stack in stacks.items():
                    s.set_stack(int(tid), int(seat), float(stack))
            finally:
                s.close()

        self._feed = FeedHub(
            get_table=get_table, get_session=get_session,
            reset_session=lambda tid: self._sessions.pop(int(tid),
                                                         None),
            get_photo=get_photo,
            bump=lambda tid: None, reseat=reseat,
            set_stacks=set_stacks,
            set_big_blind=lambda tid, bb: None,
            grow_table=lambda tid, n: None,
            set_variant=lambda tid, v: None,
            advice_sims=10, config_path=None, log_path=None,
            hand_recorder=None, gear_store=GearStore(
                config_path=None))
        self._feed.set_mode(self.table_id, "externa")
        # Vista de compañeros APAGADA (como en vivo).
        self._feed.set_vista_companeros(False)

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "ses-18", "seq": self._seq,
                 "source_screen": "jugador3",
                 "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        return payload

    def test_cartas_del_heroe_se_ven_con_vista_apagada(self):
        self.assertFalse(self._feed.vista_companeros())
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1,
            format="cash", sb=2.0, bb=4.0,
            seats=[{"seat": s,
                    "kind": "yo" if s == 3 else "rival",
                    "name": "pp14070302" if s == 3 else f"J{s}",
                    "stack": 2000.0} for s in range(1, 6)]))
        self._aplicar(self._ev(type="hand_start",
                               hand_id="261205062339-15176997-0000021-1",
                               button=1))
        self._aplicar(self._ev(type="hero_cards", seat=3,
                               cards=["Kc", "Jh", "7h", "6c", "6d"]))
        vista = self._feed.cards_view(self.table_id)
        heroe = next(j for j in vista["jugadores"]
                     if j["seat"] == 3)
        self.assertEqual(heroe["cartas"],
                         ["Kc", "Jh", "7h", "6c", "6d"])

    def test_sin_cartas_muestra_none_sin_romperse(self):
        self._aplicar(self._ev(
            type="snapshot", variant="PLO5", boards=1,
            format="cash", sb=2.0, bb=4.0,
            seats=[{"seat": s,
                    "kind": "yo" if s == 3 else "rival",
                    "name": "pp14070302" if s == 3 else f"J{s}",
                    "stack": 2000.0} for s in range(1, 6)]))
        self._aplicar(self._ev(type="hand_start",
                               hand_id="261205062339-15176997-0000021-1",
                               button=1))
        vista = self._feed.cards_view(self.table_id)
        heroe = next(j for j in vista["jugadores"]
                     if j["seat"] == 3)
        self.assertIsNone(heroe["cartas"])

    def test_doble_board_muestra_los_dos_boards(self):
        store = TableStore(self.tables_path)
        tid_db = store.create_table(
            "Mesa 17 PLO6_DB", "PLO6_DB", big_blind=4.0,
            num_seats=5, huella="15139914")["id"]
        store.close()
        self._feed.set_mode(tid_db, "externa")
        seq = [0]

        def ev(**extra):
            seq[0] += 1
            e = {"session": "ses-17", "seq": seq[0],
                 "source_screen": "jugador2", "table": tid_db}
            e.update(extra)
            return e

        status, _ = self._feed.apply_event(ev(
            type="snapshot", variant="PLO6_DB", boards=2,
            format="cash", sb=2.0, bb=4.0,
            seats=[{"seat": s,
                    "kind": "yo" if s == 1 else "rival",
                    "name": "mikee007" if s == 1 else f"J{s}",
                    "stack": 2000.0} for s in range(1, 6)]))
        self.assertEqual(status, 200)
        status, _ = self._feed.apply_event(ev(
            type="hand_start",
            hand_id="261205062339-15139914-0000124-1", button=1))
        self.assertEqual(status, 200)
        status, _ = self._feed.apply_event(ev(
            type="board", street="flop",
            boards=[["8s", "Jc", "Th"], ["2c", "7d", "9s"]]))
        self.assertEqual(status, 200)
        vista = self._feed.cards_view(tid_db)
        self.assertEqual(len(vista["boards"]), 2)
        self.assertEqual(vista["boards"][0], ["8s", "Jc", "Th"])
        self.assertEqual(vista["boards"][1], ["2c", "7d", "9s"])


# -------------------------------------------------------------- VIGILANTE
class TestVigilante(unittest.TestCase):
    """El vigilante detecta la mesa atorada y la registra."""

    def test_mesa_atorada_se_detecta(self):
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = 18
        tr._resync_snapshot.return_value = False
        tr._ensure_snapshot.return_value = False
        feed = mock.Mock()
        feed.advice.return_value = {
            "available": True, "note": "turno del héroe",
            "decision": {"action": "CALL", "amount": 5.0}}
        with mock.patch.object(feed_server, "_FEED", feed), \
                mock.patch.object(feed_server, "_CC_TRANSLATORS",
                                  {"jugador3": tr}), \
                mock.patch.dict(feed_server._ULTIMO_CONSEJO, {},
                                clear=True):
            feed_server._ULTIMA_VIGILANCIA = 0.0
            buf = io.StringIO()
            with redirect_stdout(buf):
                atoradas = feed_server._vigilante()
            self.assertEqual(len(atoradas), 1)
            self.assertEqual(atoradas[0]["table_id"], 18)
            self.assertIn("ATORADA", buf.getvalue())
            self.assertIn("mesa 18", buf.getvalue())

    def test_mesa_con_consejo_reciente_no_es_atorada(self):
        import time as _time
        tr = mock.Mock()
        tr.hand_active = True
        tr.table = 18
        feed = mock.Mock()
        feed.advice.return_value = {"available": True, "note": "",
                                    "decision": {"action": "CALL"}}
        with mock.patch.object(feed_server, "_FEED", feed), \
                mock.patch.object(feed_server, "_CC_TRANSLATORS",
                                  {"jugador3": tr}), \
                mock.patch.dict(feed_server._ULTIMO_CONSEJO,
                                {18: _time.monotonic()}, clear=True):
            feed_server._ULTIMA_VIGILANCIA = 0.0
            atoradas = feed_server._vigilante()
            self.assertEqual(atoradas, [])


if __name__ == "__main__":
    unittest.main()
