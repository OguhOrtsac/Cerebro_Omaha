# -*- coding: utf-8 -*-
"""Cierre DB pre-subida (orden del Ingeniero, 2026-12-06):
el catálogo de modelos del panel para PLO6_DB.

Antes de este cierre, ``models_for_variant("PLO6_DB")``
devolvía la lista vacía: asignar un modelo en una mesa de
doble board respondía MODELO_NO_APLICA («los de esta mesa son
ninguno») y las asignaciones automáticas quedaban con modelo
null, aunque el cerebro DB corre las mismas cuatro marchas
Omaha que el panel ofrece en PLO5. El catálogo ahora trata las
variantes de doble board como lo que son — Omaha — por el
mismo mecanismo de las demás variantes.

Se prueba:
- el catálogo y las traducciones modelo<->marcha de PLO6_DB
  (y de PLO5_DB, la otra variante de doble board);
- los defaults automático y por composición de PLO6_DB
  (la automática ya no nace con modelo null);
- assign y el cambio en vivo (set_modelo_pendiente +
  apply_pending_models) sobre una mesa PLO6_DB;
- que la mezcla sigue prohibida: un perfil de Hold'em en una
  mesa DB es MODELO_NO_APLICA, igual que antes.
"""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from panel_core import (  # noqa: E402
    PanelError,
    PanelStore,
    composition_default_model,
    default_model_for_variant,
    gear_for_model,
    model_for_gear,
    model_ids_for_variant,
    models_for_variant,
)

MARCHAS = ["BASE_C1", "BASE", "SUELTO", "MUY_SUELTO"]


class TestCatalogoDB(unittest.TestCase):
    def test_catalogo_plo6_db_son_las_cuatro_marchas(self):
        self.assertEqual(model_ids_for_variant("PLO6_DB"), MARCHAS)
        self.assertEqual(
            [m["id"] for m in models_for_variant("PLO6_DB")],
            MARCHAS)

    def test_catalogo_plo5_db_tambien(self):
        self.assertEqual(model_ids_for_variant("PLO5_DB"), MARCHAS)

    def test_traduccion_modelo_marcha_db(self):
        for g in MARCHAS:
            self.assertEqual(gear_for_model("PLO6_DB", g), g)
            self.assertEqual(model_for_gear("PLO6_DB", g), g)

    def test_sin_mezcla_en_db(self):
        # Un perfil de Hold'em no es marcha de una mesa DB.
        self.assertIsNone(gear_for_model("PLO6_DB", "EQUILIBRADO"))
        self.assertIsNone(model_for_gear("PLO6_DB", "AGRESIVO"))

    def test_defaults_db(self):
        self.assertEqual(default_model_for_variant("PLO6_DB"),
                         "BASE")
        # El default por composición se midió JUSTO en mesas
        # bomba de doble board: solo BASE_C1, pareja SUELTO,
        # trío BASE.
        self.assertEqual(composition_default_model("PLO6_DB", 1),
                         "BASE_C1")
        self.assertEqual(composition_default_model("PLO6_DB", 2),
                         "SUELTO")
        self.assertEqual(composition_default_model("PLO6_DB", 3),
                         "BASE")


class TestPanelStoreDB(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        hands = tmp / "manos.sqlite"
        conn = sqlite3.connect(hands)
        conn.executescript(
            "CREATE TABLE manos (id INTEGER PRIMARY KEY, "
            "table_id INTEGER, sesion_feed TEXT, bb REAL, "
            "cerrada TEXT, neto_equipo REAL, "
            "neto_equipo_bb REAL);"
            "CREATE TABLE mano_asientos (mano_id INTEGER, "
            "seat INTEGER, name TEXT, kind TEXT, neto REAL);")
        conn.commit()
        conn.close()
        self.panel = PanelStore(db_path=tmp / "panel.sqlite",
                                hands_db_path=hands)
        self.uid = self.panel.create_user("jugador1",
                                          "password")["id"]

    def tearDown(self):
        self._tmp.cleanup()

    def test_assign_en_mesa_db_ya_no_es_no_aplica(self):
        row = self.panel.assign(7, self.uid, "A", "SUELTO",
                                variant="PLO6_DB")
        self.assertEqual(row["modelo"], "SUELTO")

    def test_assign_modelo_de_otro_juego_sigue_prohibido(self):
        with self.assertRaises(PanelError) as ctx:
            self.panel.assign(7, self.uid, "A", "EQUILIBRADO",
                              variant="PLO6_DB")
        self.assertEqual(ctx.exception.code, "MODELO_NO_APLICA")

    def test_cambio_en_vivo_db_entra_en_la_siguiente_mano(self):
        self.panel.assign(7, self.uid, "A", "BASE",
                          variant="PLO6_DB")
        row = self.panel.set_modelo_pendiente(
            7, "A", "MUY_SUELTO", variant="PLO6_DB",
            mano_actual="mano-1")
        # La mano en curso sigue con el modelo viejo.
        self.assertEqual(row["modelo"], "BASE")
        self.assertEqual(row["modelo_pendiente"], "MUY_SUELTO")
        # En la misma mano no aplica; en la siguiente, sí.
        self.assertEqual(
            self.panel.apply_pending_models(7, "mano-1"), [])
        aplicadas = self.panel.apply_pending_models(7, "mano-2")
        self.assertEqual(len(aplicadas), 1)
        self.assertEqual(aplicadas[0]["modelo"], "MUY_SUELTO")

    def test_auto_assign_db_nace_con_modelo(self):
        row = self.panel.auto_assign(self.uid, 7,
                                     variant="PLO6_DB",
                                     dispositivo="jugador1-dev1")
        self.assertIsNotNone(row)
        self.assertEqual(row["modelo"], "BASE_C1")


# ---------------------------------------------------------------------
# La letra de la pantalla más allá de C (cc_ingest.adopt)
#
# En las dos sesiones DB de este cierre (786603 y 786701) la
# pantalla de la letra D quedó muda casi entera (1 consejo en
# 13 turnos en la sesión limpia) con el consejo «disponible»
# según el vigilante: en la carrera de auto-asignación por
# primer avistamiento adoptó una letra de A/B/C que no era la
# suya, el panel la asignó después a D, y el traductor NUNCA
# adoptó la D — la adopción solo aceptaba («A», «B», «C») — ni
# renovó su sesión: sus eventos siguieron firmando la letra
# vieja y cayendo en el flujo ajeno. La adopción ahora acepta
# cualquier letra A–Z y la renovación por cambio de letra se
# dispara también hacia D/E/F.
# ---------------------------------------------------------------------

import json as _json  # noqa: E402

from cc_ingest import CcTranslator, load_card_map_text  # noqa: E402
from cc_server import encode_cspacket, parse_cspacket  # noqa: E402
from test_cc_ingest import MAPA_PRUEBA, rec  # noqa: E402


def _paquete(registro):
    texto = _json.dumps(registro, ensure_ascii=False)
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


def _asiento_ts(seatid, uid, name, chips=5000):
    return {"seatid": seatid,
            "player": {"uid": uid, "name": name},
            "handChips": chips, "destopChips": chips,
            "hasCard": False, "status": 0, "isEmpty": False,
            "isInGame": True}


def _table_status(pares, gameid):
    return {"isPlaying": False, "actionIdx": 0, "dIdx": 2,
            "sbIdx": 0, "bbIdx": 1,
            "seat": [_asiento_ts(s, u, n) for s, u, n in pares],
            "pool": [0], "stage": 1, "board": [], "tid": 101,
            "gameid": gameid}


def _dealer(gameid, seatids=(0, 1, 2)):
    return {"dealer": 2, "smallBlind": 0, "bigBlind": 1,
            "gameid": gameid, "handsToBombpot": 7,
            "isInSquidRound": False,
            "startInfo": [{"seatid": s, "chips": 5000,
                           "isInGame": True} for s in seatids]}


class TestAdopcionLetraMasAllaDeC(unittest.TestCase):

    def _traductor_con_snapshot(self, letra_holder):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": letra_holder["letra"], "table_key": 101}

        codec = load_card_map_text(_json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        tr = CcTranslator(device_id="jugador4", apply=falso_apply,
                          card_codec=codec)
        tr.feed_packet(_paquete(rec("d-1", "RoomInfo", _room())))
        tr.feed_packet(_paquete(rec("d-2", "TableStatus",
            _table_status([(0, 1001, "Hero"), (1, 1002, "V1"),
                           (2, 1003, "V2")], "game-letra-001"))))
        tr.feed_packet(_paquete(rec("d-3", "DealerInfoRSP",
                                    _dealer("game-letra-001"))))
        snaps = [e for e in aplicados if e.get("type") == "snapshot"]
        self.assertEqual(len(snaps), 1, aplicados)
        self.assertTrue(tr.snapshot_sent)
        return tr, aplicados

    def test_adopta_letra_d_desde_cero(self):
        codec = load_card_map_text(_json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        tr = CcTranslator(device_id="jugador4",
                          apply=lambda d, e: {"ok": True},
                          card_codec=codec)
        tr.adopt({"letra": "D"})
        self.assertEqual(tr.letra, "D")
        self.assertEqual(tr.source_screen, "D")

    def test_cambio_c_a_d_renueva_y_reemite(self):
        holder = {"letra": "C"}
        tr, aplicados = self._traductor_con_snapshot(holder)
        self.assertEqual(tr.letra, "C")
        sesion_antes = tr.session_id
        # El panel reasigna la pantalla a la letra D: desde
        # entonces el resolutor devuelve D en cada payload (el de
        # la renovación incluida).
        holder["letra"] = "D"
        tr.adopt({"letra": "D"})
        self.assertEqual(tr.letra, "D")
        self.assertEqual(tr.source_screen, "D")
        self.assertNotEqual(tr.session_id, sesion_antes,
                            "el cambio C->D no renovó la sesión: "
                            "el flujo queda soldado a la letra vieja")
        snaps = [e for e in aplicados if e.get("type") == "snapshot"]
        self.assertGreaterEqual(len(snaps), 2,
                                "la renovación no reemitió el "
                                "snapshot con seq=1 en la sesión nueva")
        self.assertEqual(snaps[-1]["session"], tr.session_id)


class TestIntercambioAsientosTraductor(unittest.TestCase):
    """E-2 a nivel traductor, con el uid siguiendo al JUGADOR
    (como en la sala real: el uid es de la cuenta): tras el
    intercambio entre manos, el resync reemite el snapshot con
    el héroe en su asiento nuevo. Es la cadena que la ronda 8
    dejó probada en roster+pista; aquí va entera."""

    def test_snapshot_reemitido_con_heroe_en_asiento_nuevo(self):
        aplicados = []

        def falso_apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}

        codec = load_card_map_text(_json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        tr = CcTranslator(device_id="jugador1", apply=falso_apply,
                          card_codec=codec)
        tr.feed_packet(_paquete(rec("s-1", "RoomInfo", _room())))
        tr.feed_packet(_paquete(rec("s-2", "TableStatus",
            _table_status([(0, 1001, "Hero"), (1, 1002, "V1"),
                           (2, 1003, "V2")], "game-swap-001"))))
        tr.feed_packet(_paquete(rec("s-3", "DealerInfoRSP",
                                    _dealer("game-swap-001"))))
        snaps1 = [e for e in aplicados if e.get("type") == "snapshot"]
        self.assertEqual(len(snaps1), 1, aplicados)
        yo1 = [s for s in snaps1[0]["seats"] if s["kind"] == "yo"]
        self.assertEqual(yo1[0]["seat"], 1)
        self.assertEqual(tr.hero_seat, 1)
        tr.feed_packet(_paquete(rec("s-4", "WinnerRSP",
            {"winner": [{"seatid": 0, "uid": 1001, "chips": 140,
                         "type": 0, "poolid": 0}]})))
        # Intercambio: el héroe (uid 1001) pasa al seatid 2.
        tr.feed_packet(_paquete(rec("s-5", "TableStatus",
            _table_status([(0, 1003, "V2"), (1, 1002, "V1"),
                           (2, 1001, "Hero")], "game-swap-002"))))
        tr.feed_packet(_paquete(rec("s-6", "DealerInfoRSP",
                                    _dealer("game-swap-002"))))
        snaps2 = [e for e in aplicados if e.get("type") == "snapshot"]
        self.assertGreaterEqual(
            len(snaps2), 2,
            "el traductor NO reemitió snapshot tras el intercambio; "
            f"eventos: {[e.get('type') for e in aplicados]}")
        yo2 = [s for s in snaps2[-1]["seats"] if s["kind"] == "yo"]
        self.assertEqual(yo2[0]["seat"], 3)
        self.assertEqual(tr.hero_seat, 3)


if __name__ == "__main__":
    unittest.main()
