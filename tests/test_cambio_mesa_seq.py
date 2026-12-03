"""Cambio de mesa: el snapshot nuevo sale con seq=1 y sesión nueva.

Vivo 2026-12-03, jugador2 (mesa 7 -> mesa nueva 15131721): el
resnapshot de PR #22 detectaba el cambio y reseteaba, pero el
snapshot nuevo salía con el seq CONTINUANDO (73) y la unión lo
rechazaba con SESION_DISTINTA («un flujo nuevo solo puede abrirse
con un snapshot con seq=1»); la mesa nueva nunca se creaba y
jugador2 se quedó sin consejos. La unión es POR MESA y la mesa
nueva tiene una unión fresca (last_seq==0).

El arreglo (cc_ingest._reset_mesa): resetear self.seq = 0 Y abrir
una sesión nueva por visita (cc:<device>:<n>). Sin sesión nueva,
VOLVER a una mesa vieja se trataría como duplicado del flujo
anterior (mismo session_id, seq <= last_seq) y se descartaría.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from test_cc_ingest import (  # noqa: E402
    MAPA_PRUEBA,
    load_card_map_text,
    mano_plo5_legal,
    paquete_cspacket,
    rec,
)
import test_cc_ingest as _tc  # noqa: E402
# _enter_room es classmethod de TestDobleBoard; se accede por el
# módulo (no se importa la clase: unittest cargaría sus tests como
# parte de este módulo).
_enter_room = _tc.TestDobleBoard._enter_room
from cc_ingest import CcTranslator  # noqa: E402


def _translator(aplicados, apply=None):
    """Un traductor con un apply falso que acepta todo y anota."""
    if apply is None:
        def apply(device_id, event):
            aplicados.append(event)
            table = event.get("table")
            if table is None:
                key = event.get("table_key")
                table = 5 if key == 101 else 8
            return {"ok": True, "applied": True, "table": table,
                    "letra": "A",
                    "table_key": event.get("table_key")}
    codec = load_card_map_text(json.dumps(
        {"int_to_card": MAPA_PRUEBA}))
    return CcTranslator(device_id="jugador1",
                        apply=apply, card_codec=codec)


def _snapshots(aplicados):
    return [e for e in aplicados if e["type"] == "snapshot"]


def _mano_completa_en_mesa(translator, roomid):
    """Una mano completa (mano_plo5_legal) en el roomid dado.

    Se reescribe el roomid en RoomInfo/TableStatus y el gameid en
    DealerInfoRSP; el resto de registros (hand_start, cartas,
    acciones, hand_end) se alimentan tal cual. Al final la mano
    está cerrada (hand_active=False) y se puede cambiar de mesa.
    """
    base = mano_plo5_legal()
    registros = json.loads(json.dumps(base))
    registros[0]["Json"]["roomid"] = roomid
    registros[1]["Json"]["tid"] = roomid
    registros[2]["Json"]["gameid"] = "game-cc-plo5-%s" % roomid
    for registro in registros:
        translator.feed_packet(paquete_cspacket(registro))


def _mano_en_mesa(translator, roomid, table_key):
    """Una mano completa (mano_plo5_legal) en el roomid dado."""
    _mano_completa_en_mesa(translator, roomid)


class TestCambioMesaSeqSesion(unittest.TestCase):
    """El snapshot nuevo tras cambiar de mesa sale con seq=1."""

    def test_snapshot_nuevo_sale_con_seq_1_y_sesion_nueva(self):
        """Cambio 101 -> 202: el snapshot nuevo es seq=1, sesión nueva.

        Antes: el snapshot salía con el seq continuando (en vivo,
        seq=73) y la unión lo rechazaba con SESION_DISTINTA; la mesa
        nueva nunca se creaba. Después: seq=1 y sesión nueva
        (cc:jugador1:1), la unión lo acepta como flujo nuevo.
        """
        aplicados = []
        translator = _translator(aplicados)
        # Mano completa en la mesa 101.
        for registro in mano_plo5_legal():
            translator.feed_packet(paquete_cspacket(registro))
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 1, snaps)
        self.assertEqual(snaps[0]["seq"], 1, snaps[0])
        self.assertEqual(snaps[0]["session"], "cc:jugador1", snaps[0])
        self.assertEqual(translator.snapshot_roomid, 101)
        self.assertFalse(translator.hand_active)
        seq_antes = translator.seq
        self.assertGreater(seq_antes, 1,
                           "la mano debió avanzar el seq: %s" % seq_antes)
        # Entrada a otra mesa (roomid 202) sin mano activa.
        room202 = {"roomid": 202, "roomName": "Mesa CC 202",
                   "blind": 10, "ante": 0, "seatNum": 6,
                   "roomType": 1, "gameMode": 10, "roomMode": 3}
        translator.feed_packet(paquete_cspacket(
            _enter_room("e-202", room202)))
        self.assertFalse(translator.snapshot_sent)
        self.assertIsNone(translator.snapshot_roomid)
        # La mesa nueva trae su RoomInfo/TableStatus/DealerInfoRSP.
        _mano_en_mesa(translator, 202, 202)
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 2, snaps)
        nuevo = snaps[1]
        print("\nDIAG snapshot mesa nueva: seq=%s session=%s "
              "table_key=%s" % (nuevo["seq"], nuevo["session"],
                                nuevo.get("table_key")))
        # El snapshot nuevo sale con seq=1 (no continuando) y con
        # una sesión nueva por visita.
        self.assertEqual(nuevo["seq"], 1, nuevo)
        self.assertEqual(nuevo["session"], "cc:jugador1:1", nuevo)
        self.assertNotEqual(nuevo["session"], snaps[0]["session"],
                            nuevo)
        self.assertEqual(nuevo.get("table_key"), 202, nuevo)
        self.assertEqual(translator.snapshot_roomid, 202)
        self.assertEqual(translator.table, 8)

    def test_snapshot_nuevo_declara_variante_de_la_mesa_nueva(self):
        """Cambio PLO5 (101) -> PLO6_DB (202): el snapshot es PLO6_DB.

        El riesgo (vivo 2026-12-03 19:01:37 UTC): el traductor
        restauraba el RoomInfo/variante de la mesa vieja y el
        snapshot por indicios declaraba la variante VIEJA (PLO6)
        para una mesa que ya era PLO6_DB; el receptor lo rechazaba
        con SNAPSHOT_INVALIDO. _reset_mesa limpia room_info,
        _round_hint, _restaurado y la marca de doble board, así que
        el snapshot nuevo declara la variante de la mesa NUEVA
        (del RoomInfo que llega tras el reset), no la de la vieja.
        """
        aplicados = []
        translator = _translator(aplicados)
        # Mano completa en la mesa 101 (PLO5).
        for registro in mano_plo5_legal():
            translator.feed_packet(paquete_cspacket(registro))
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 1, snaps)
        self.assertEqual(snaps[0]["variant"], "PLO5", snaps[0])
        # Entrada a una mesa PLO6 doble board (roomid 202):
        # gameMode 18 + additionalBoard 1.
        room_doble = {"roomid": 202, "roomName": "Mesa CC 202 DB",
                      "blind": 10, "ante": 0, "seatNum": 6,
                      "roomType": 1, "gameMode": 18, "roomMode": 3,
                      "additionalBoard": 1}
        translator.feed_packet(paquete_cspacket(
            _enter_room("e-202db", room_doble)))
        self.assertFalse(translator.snapshot_sent)
        self.assertIsNone(translator.snapshot_roomid)
        # La mesa nueva trae su TableStatus/DealerInfoRSP (el
        # RoomInfo ya lo trajo el EnterRoom: NO se alimenta el
        # RoomInfo Json de la fixture, que es PLO5 y pisaría el
        # RoomInfo PLO6_DB del EnterRoom). El snapshot se emite al
        # llegar el DealerInfo.
        base = mano_plo5_legal()
        table_status = json.loads(json.dumps(base[1]["Json"]))
        table_status["tid"] = 202
        dealer = json.loads(json.dumps(base[2]["Json"]))
        dealer["gameid"] = "game-cc-plo5-202"
        for pid, packet_id, js in (
                ("t-202", "TableStatus", table_status),
                ("d-202", "DealerInfoRSP", dealer)):
            translator.feed_packet(paquete_cspacket(
                rec(pid, packet_id, js)))
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 2, snaps)
        nuevo = snaps[1]
        print("\nDIAG snapshot mesa nueva DB: seq=%s session=%s "
              "variant=%s boards=%s table_key=%s"
              % (nuevo["seq"], nuevo["session"], nuevo.get("variant"),
                 nuevo.get("boards"), nuevo.get("table_key")))
        self.assertEqual(nuevo["seq"], 1, nuevo)
        self.assertEqual(nuevo["session"], "cc:jugador1:1", nuevo)
        # La variante es la de la mesa NUEVA (PLO6_DB), no la de la
        # vieja (PLO5).
        self.assertEqual(nuevo.get("variant"), "PLO6_DB", nuevo)
        self.assertEqual(nuevo.get("boards"), 2, nuevo)
        self.assertEqual(nuevo.get("table_key"), 202, nuevo)

    def test_volver_a_mesa_vieja_es_sesion_nueva(self):
        """Volver a la mesa 101 tras estar en la 202: sesión nueva.

        Sin sesión nueva por visita, volver a una mesa vieja se
        trataría como duplicado del flujo anterior (mismo
        session_id, seq <= last_seq) y se descartaría. Con sesión
        nueva (cc:jugador1:2), la visita se acepta como flujo
        fresco, aunque la mesa sea la misma.
        """
        aplicados = []
        translator = _translator(aplicados)
        for registro in mano_plo5_legal():
            translator.feed_packet(paquete_cspacket(registro))
        room202 = {"roomid": 202, "roomName": "Mesa CC 202",
                   "blind": 10, "ante": 0, "seatNum": 6,
                   "roomType": 1, "gameMode": 10, "roomMode": 3}
        translator.feed_packet(paquete_cspacket(
            _enter_room("e-202", room202)))
        _mano_en_mesa(translator, 202, 202)
        self.assertEqual(translator.snapshot_roomid, 202)
        # Vuelta a la mesa 101.
        room101 = {"roomid": 101, "roomName": "Mesa CC 101",
                   "blind": 10, "ante": 0, "seatNum": 6,
                   "roomType": 1, "gameMode": 10, "roomMode": 3}
        translator.feed_packet(paquete_cspacket(
            _enter_room("e-101b", room101)))
        self.assertFalse(translator.snapshot_sent)
        _mano_en_mesa(translator, 101, 101)
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 3, snaps)
        vuelta = snaps[2]
        print("\nDIAG snapshot vuelta a mesa vieja: seq=%s session=%s "
              "table_key=%s" % (vuelta["seq"], vuelta["session"],
                                vuelta.get("table_key")))
        self.assertEqual(vuelta["seq"], 1, vuelta)
        self.assertEqual(vuelta["session"], "cc:jugador1:2", vuelta)
        self.assertEqual(vuelta.get("table_key"), 101, vuelta)
        self.assertEqual(translator.snapshot_roomid, 101)


class TestVarianteAprendidaDelRechazo(unittest.TestCase):
    """El traductor aprende la variante _DB del rechazo (capa B).

    Vivo 2026-12-03 19:01:37 UTC (tras reiniciar el servicio): el
    snapshot por indicios declaró PLO6 para la mesa 15131721, que
    ya era PLO6_DB en el feed; el receptor lo rechazó con
    SNAPSHOT_INVALIDO («la mesa es PLO6_DB»). Sin RoomInfo tras un
    reinicio, el traductor no puede saber que la mesa es doble
    board por el RoundHint (su gameMode no distingue): aprende la
    variante del rechazo y el próximo snapshot la declara así.
    """

    def test_rechazo_snapshot_invalido_ensen_a_doble_board(self):
        """Un rechazo PLO6_DB marca la mesa como doble board."""
        def apply_rechaza(device_id, event):
            return {"ok": False,
                    "error": {"code": "SNAPSHOT_INVALIDO",
                              "message": "El snapshot declara variante "
                              "'PLO6' pero la mesa es PLO6_DB: crea la "
                              "mesa con la variante de tu partida."}}

        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        translator = CcTranslator(device_id="jugador2",
                                  apply=apply_rechaza, card_codec=codec)

        def build_snapshot(table, session, seq, source_screen, **kw):
            return {"type": "snapshot", "table": table,
                    "session": session, "seq": seq,
                    "source_screen": source_screen,
                    "table_key": 202, "variant": "PLO6",
                    "boards": 1, "format": "cash", "sb": 2.0,
                    "bb": 4.0, "seats": []}

        ok = translator._emit(build_snapshot)
        self.assertFalse(ok, "el snapshot debió rechazarse")
        # El traductor aprendió: la mesa 202 es doble board.
        self.assertTrue(translator._doble_board_visto)
        self.assertEqual(translator._doble_board_roomid, 202)
        # Y el próximo snapshot para esa mesa declara _DB.
        translator.snapshot_roomid = 202
        self.assertTrue(translator._doble_board_confirmado())
        self.assertEqual(
            translator._variante_snapshot("PLO6", {}), "PLO6_DB")
        # Para otra mesa, la marca no contamina: sigue sencilla.
        translator.snapshot_roomid = 303
        self.assertFalse(translator._doble_board_confirmado())
        self.assertEqual(
            translator._variante_snapshot("PLO6", {}), "PLO6")


if __name__ == "__main__":
    unittest.main()
