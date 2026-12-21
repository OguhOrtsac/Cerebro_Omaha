# -*- coding: utf-8 -*-
"""FASE HISTORIAL — ETAPA 1.5: los añadidos de captura del paquete.

El diseño de la etapa 1 (docs/historial_etapa1.md §6) dejó cuatro
huecos de captura que cerraban el historial antes de la subida:

1. ``decisiones`` quedaba en 0 filas: nadie escribía el consejo
   ENVIADO. Ahora el grabador ofrece ``record_decision`` y el
   camino de envío lo llama por cada consejo que SÍ sale, con su
   equity, sus sims y el modelo/marcha vigente; cuando el jugador
   actúa en esa calle, la fila se marca (``seguida``/``accion_real``).
2. Los stats de sala por rival y por mano no se persistían: nueva
   tabla ``rival_stats_mano`` alimentada desde el snapshot.
3. Las cartas MOSTRADAS de rivales en showdown se perdían (el
   traductor CC las guardaba en memoria y nunca salían): ahora
   viajan en el evento ``hand_end`` (``shown_cards``) y el grabador
   las persiste en el asiento del rival (``mostrado`` = 1).
4. El ``player_id`` de sala no llegaba a la base: ahora es columna
   de ``mano_asientos`` y clave de ``rival_stats_mano``.

Todo es captura: ninguna prueba de este archivo toca una decisión
del cerebro, solo lo que queda grabado.
"""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from hand_recorder import HandRecorder  # noqa: E402

DESCRIPTOR = {"variant": "PLO5", "boards": 1, "format": "cash",
              "sb": 5.0, "bb": 10.0}
HERO_CARDS = ["As", "Kd", "7h", "3d", "5c"]
RIVAL_SHOWN = ["Qh", "9d", "7h", "9h", "6h"]


def _payload(detail=None, seats_stack=None):
    """El payload «aplicado» que el hub le pasa al grabador."""
    seats = []
    for seat, stack in (seats_stack or {}).items():
        seats.append({"seat": seat, "kind": "x", "stack": stack})
    return {"ok": True, "applied": True, "detail": detail or {},
            "state": {"hand": {"seats": seats}}}


class _Mesa:
    """Guía una mesa de 3 por el grabador con eventos del contrato."""

    def __init__(self, rec: HandRecorder, table=7):
        self.rec = rec
        self.table = table

    def snapshot(self, con_stats=True):
        seats = [
            {"seat": 1, "kind": "yo", "name": "Heroe", "stack": 1000.0},
            {"seat": 2, "kind": "rival", "name": "RivalUno",
             "stack": 1000.0},
            {"seat": 3, "kind": "rival", "name": "RivalDos",
             "stack": 1000.0},
        ]
        if con_stats:
            seats[1]["player_id"] = "sala-42"
            seats[1]["stats"] = {"VPIP": 31, "PFR": 12, "hands": 850}
        self.rec.observe(self.table, {
            "type": "snapshot", "session": "cap-1", "seats": seats,
            "hand": None,
        }, _payload({"descriptor": dict(DESCRIPTOR)}))

    def hand_start(self, hand_id="cap-H1"):
        self.rec.observe(self.table, {
            "type": "hand_start", "session": "cap-1",
            "hand_id": hand_id, "button": 1,
        }, _payload({}, {1: 1000.0, 2: 1000.0, 3: 1000.0}))

    def hero_cards(self):
        self.rec.observe(self.table, {
            "type": "hero_cards", "cards": list(HERO_CARDS),
        }, _payload())

    def action(self, seat, tipo, amount, added=None):
        self.rec.observe(self.table, {
            "type": "action", "seat": seat, "action": tipo,
            "amount": amount,
        }, _payload({"amount": amount if added is None else added}))

    def board(self, calle, cartas):
        self.rec.observe(self.table, {
            "type": "board", "street": calle,
        }, _payload({"boards": [list(cartas)]}))

    def hand_end(self, shown=None):
        ev = {"type": "hand_end", "winners": [1]}
        if shown:
            ev["shown_cards"] = shown
        self.rec.observe(self.table, ev, _payload(
            {"hand_end": {"1": 60.0}, "total": 60.0},
            {1: 1030.0, 2: 970.0, 3: 1000.0}))


class TestCapturaRecorder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "hands.sqlite")
        self.rec = HandRecorder(self.db)
        self.mesa = _Mesa(self.rec)

    def tearDown(self):
        self.rec.close()
        self.tmp.cleanup()

    def _q(self, sql, params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def _abre_mano(self):
        self.mesa.snapshot()
        self.mesa.hand_start()
        self.mesa.hero_cards()

    # -- añadido 1: decisiones -------------------------------------
    def test_decision_se_registra_y_se_marca_seguida(self):
        self._abre_mano()
        ok = self.rec.record_decision(7, {
            "seat": 1, "street": "preflop", "action": "CALL",
            "amount": 10.0, "equity": 0.512, "adjusted_equity": 0.49,
            "sims": 300, "modelo": "BASE_C1", "por_igualar": 10.0,
            "bote_antes": 15.0, "pot_odds": 0.4, "firma": ("H1", 1),
            "letra": "A"})
        self.assertTrue(ok)
        self.mesa.action(1, "call", 10.0)
        filas = self._q("SELECT * FROM decisiones")
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual(f["tipo"], "call")
        self.assertEqual(f["calle"], "preflop")
        self.assertAlmostEqual(f["equity"], 0.512)
        self.assertEqual(f["sims"], 300)
        self.assertEqual(f["modelo"], "BASE_C1")
        self.assertEqual(f["seguida"], 1)
        self.assertEqual(f["accion_real"], "call")
        detalle = json.loads(f["detalle_json"])
        self.assertEqual(detalle["origen"], "consejo_vivo")
        self.assertEqual(detalle["accion"], "CALL")

    def test_decision_no_seguida_se_marca_cero(self):
        self._abre_mano()
        self.assertTrue(self.rec.record_decision(7, {
            "seat": 1, "street": "preflop", "action": "FOLD",
            "amount": 0.0, "equity": 0.2, "sims": 300,
            "modelo": "BASE_C1", "por_igualar": 10.0}))
        self.mesa.action(1, "call", 10.0)
        f = self._q("SELECT * FROM decisiones")[0]
        self.assertEqual(f["seguida"], 0)
        self.assertEqual(f["accion_real"], "call")

    def test_decision_del_redisparo_marca_la_ultima(self):
        # Dos consejos en la misma calle (check y re-disparo tras la
        # subida de un rival): la acción del héroe responde al
        # ÚLTIMO; el primero queda sin marca, no «seguido».
        self._abre_mano()
        self.rec.record_decision(7, {
            "seat": 1, "street": "preflop", "action": "CHECK",
            "amount": 0.0, "sims": 300, "modelo": "BASE_C1"})
        self.mesa.action(2, "raise", 40.0)
        self.rec.record_decision(7, {
            "seat": 1, "street": "preflop", "action": "CALL",
            "amount": 40.0, "sims": 300, "modelo": "BASE_C1"})
        self.mesa.action(1, "call", 40.0)
        filas = self._q("SELECT * FROM decisiones ORDER BY id")
        self.assertEqual(len(filas), 2)
        self.assertIsNone(filas[0]["seguida"])
        self.assertEqual(filas[1]["seguida"], 1)

    def test_decision_sin_mano_abierta_no_escribe(self):
        self.assertFalse(self.rec.record_decision(7, {
            "seat": 1, "street": "preflop", "action": "CALL",
            "amount": 10.0}))
        self.assertEqual(self._q("SELECT * FROM decisiones"), [])

    # -- añadidos 2 y 4: rival_stats_mano y player_id ---------------
    def test_stats_de_sala_por_rival_y_player_id(self):
        self._abre_mano()
        filas = self._q("SELECT * FROM rival_stats_mano")
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual(f["seat"], 2)
        self.assertEqual(f["player_id"], "sala-42")
        self.assertEqual(f["name"], "RivalUno")
        self.assertEqual(json.loads(f["stats_json"]),
                         {"VPIP": 31, "PFR": 12, "hands": 850})
        self.assertEqual(f["n_manos"], 850)
        asientos = {r["seat"]: r for r in self._q(
            "SELECT seat, player_id FROM mano_asientos")}
        self.assertEqual(asientos[2]["player_id"], "sala-42")
        self.assertIsNone(asientos[3]["player_id"])

    def test_sin_stats_no_se_inventan_filas(self):
        self.mesa.snapshot(con_stats=False)
        self.mesa.hand_start()
        self.assertEqual(self._q("SELECT * FROM rival_stats_mano"), [])

    # -- añadido 3: cartas mostradas --------------------------------
    def test_cartas_mostradas_del_rival_se_persisten(self):
        self._abre_mano()
        self.mesa.action(2, "bet", 30.0)
        self.mesa.action(1, "call", 30.0)
        self.mesa.hand_end(shown={"2": list(RIVAL_SHOWN)})
        asiento = self._q(
            "SELECT cartas_json, mostrado FROM mano_asientos "
            "WHERE seat = 2")[0]
        self.assertEqual(json.loads(asiento["cartas_json"]), RIVAL_SHOWN)
        self.assertEqual(asiento["mostrado"], 1)
        mano = self._q("SELECT cartas_json FROM manos")[0]
        self.assertEqual(json.loads(mano["cartas_json"])["2"],
                         RIVAL_SHOWN)

    def test_sin_mostradas_el_rival_queda_sin_cartas(self):
        self._abre_mano()
        self.mesa.hand_end()
        asiento = self._q(
            "SELECT cartas_json, mostrado FROM mano_asientos "
            "WHERE seat = 2")[0]
        self.assertIsNone(asiento["cartas_json"])
        self.assertEqual(asiento["mostrado"], 0)


class TestMigracionBaseVieja(unittest.TestCase):
    """Una base creada con el esquema anterior (la del servidor en
    vivo) gana las columnas y la tabla nuevas al abrir el grabador,
    sin perder lo que traía."""

    DDL_VIEJO = """
    CREATE TABLE manos (id INTEGER PRIMARY KEY, registrada_en TEXT
        NOT NULL, cerrada_en TEXT, table_id INTEGER NOT NULL,
        sesion_feed TEXT, hand_id TEXT, variant TEXT, boards INTEGER,
        formato TEXT, sb REAL, bb REAL NOT NULL DEFAULT 1.0,
        button INTEGER, equipo INTEGER NOT NULL DEFAULT 1,
        parcial INTEGER NOT NULL DEFAULT 0,
        cerrada TEXT NOT NULL DEFAULT 'abierta', verificacion TEXT,
        bote_total REAL, neto_equipo REAL, neto_equipo_bb REAL,
        boards_json TEXT, ganadores_json TEXT, premios_json TEXT,
        cartas_json TEXT);
    CREATE TABLE mano_asientos (mano_id INTEGER NOT NULL, seat
        INTEGER NOT NULL, kind TEXT, name TEXT, posicion TEXT,
        stack_inicio REAL, stack_fin REAL,
        aportado REAL NOT NULL DEFAULT 0, premio REAL, neto REAL,
        cartas_json TEXT, mostrado INTEGER NOT NULL DEFAULT 0,
        foldeado INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (mano_id, seat));
    CREATE TABLE mano_acciones (mano_id INTEGER NOT NULL, seq
        INTEGER NOT NULL, seat INTEGER, calle TEXT NOT NULL,
        tipo TEXT NOT NULL, monto REAL NOT NULL DEFAULT 0,
        total_calle REAL, bote_antes REAL, por_igualar REAL,
        PRIMARY KEY (mano_id, seq));
    CREATE TABLE decisiones (id INTEGER PRIMARY KEY, mano_id INTEGER
        NOT NULL, seat INTEGER NOT NULL, calle TEXT NOT NULL,
        tipo TEXT NOT NULL, por_igualar REAL, bote_antes REAL,
        pot_odds REAL, equity REAL, equity_ajustada REAL,
        veredicto TEXT, firma TEXT, costo_bb REAL, equity_exacta REAL,
        veredicto_exacto TEXT, sims INTEGER, detalle_json TEXT);
    CREATE TABLE registro_errores (id INTEGER PRIMARY KEY, at TEXT
        NOT NULL, table_id INTEGER, detalle TEXT);
    """

    def test_migracion(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "hands.sqlite")
            conn = sqlite3.connect(db)
            conn.executescript(self.DDL_VIEJO)
            conn.execute(
                "INSERT INTO manos (registrada_en, table_id) "
                "VALUES ('2026-12-01T00:00:00', 3)")
            conn.commit()
            conn.close()
            rec = HandRecorder(db)
            try:
                self.assertFalse(rec.broken)
                conn = sqlite3.connect(db)
                cols_a = {r[1] for r in conn.execute(
                    "PRAGMA table_info(mano_asientos)")}
                cols_d = {r[1] for r in conn.execute(
                    "PRAGMA table_info(decisiones)")}
                tablas = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE "
                    "type='table'")}
                conn.close()
                self.assertIn("player_id", cols_a)
                self.assertIn("modelo", cols_d)
                self.assertIn("seguida", cols_d)
                self.assertIn("accion_real", cols_d)
                self.assertIn("rival_stats_mano", tablas)
                # Lo viejo sigue ahí.
                self.assertEqual(rec.status()["hands_recorded"], 1)
            finally:
                rec.close()


class _FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class _FakePanelCaptura:
    def assignment_for_letter(self, table_id, letra):
        return {"usuario": "jugador1", "letra": letra,
                "dispositivo": "dev-1", "modelo": "SUELTO"}


def _foto_envio():
    seats = [{"seat": s, "folded": False,
              "to_call": 5.0 if s == 1 else 0.0,
              "street_bet": 0.0, "stack": 100.0} for s in (1, 2, 3)]
    return {"hand": {"hand_number": 7, "hand_active": True,
                     "street": "preflop", "pot_total": 15.0,
                     "current_bet": 5.0, "boards": [],
                     "action_log": [{"seat": 2}], "seats": seats}}


ADVICE_CAPTURA = {
    "available": True, "seat": 1, "street": "preflop",
    "equity": 0.512, "adjusted_equity": 0.49, "num_simulations": 300,
    "gear": "BASE_C1",
    "decision": {"action": "CALL", "amount": 5.0,
                 "explanation": {"pot_odds": 0.25,
                                 "profile": "EQUILIBRADO",
                                 "reason": "prueba de captura"}},
}


class TestCapturaEnElEnvio(unittest.TestCase):
    """El camino de envío real: un consejo que SALE por
    ``_cc_send_advice`` deja su fila en ``decisiones`` con el
    modelo de la asignación del panel; un consejo frenado por el
    anti-duplicado (no enviado) NO deja una segunda fila."""

    def setUp(self):
        import feed_server
        self.fs = feed_server
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "hands.sqlite")
        self.rec = HandRecorder(self.db)
        mesa = _Mesa(self.rec, table=2)
        mesa.snapshot()
        mesa.hand_start()
        mesa.hero_cards()
        self.mesa = mesa
        self._old = (feed_server._CC, feed_server._PANEL,
                     feed_server._RECORDER)
        self.bridge = _FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = _FakePanelCaptura()
        feed_server._RECORDER = self.rec
        self._guardados = {}
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE", "_ULTIMO_CONSEJO",
                       "_TURNOS_ENVIADOS"):
            d = getattr(feed_server, nombre)
            self._guardados[nombre] = dict(d)
            d.clear()

    def tearDown(self):
        (self.fs._CC, self.fs._PANEL, self.fs._RECORDER) = self._old
        for nombre, valor in self._guardados.items():
            d = getattr(self.fs, nombre)
            d.clear()
            d.update(valor)
        self.rec.close()
        self.tmp.cleanup()

    def test_envio_bueno_deja_decision(self):
        fs = self.fs
        foto = _foto_envio()
        firma = fs._firma_consejo(ADVICE_CAPTURA, foto)
        self.assertIsNotNone(firma)
        fs._anotar_foto_envio(2, foto)
        fs._cc_send_advice(2, "A", ADVICE_CAPTURA, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1)
        # El duplicado del mismo estado no sale ni se graba.
        fs._cc_send_advice(2, "A", ADVICE_CAPTURA, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1)
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        filas = [dict(r) for r in conn.execute(
            "SELECT * FROM decisiones")]
        conn.close()
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual(f["tipo"], "call")
        self.assertEqual(f["modelo"], "SUELTO")
        self.assertAlmostEqual(f["equity"], 0.512)
        self.assertEqual(f["sims"], 300)
        # Y la acción real del héroe la aparea como seguida.
        self.mesa.action(1, "call", 10.0)
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        f = dict(conn.execute("SELECT * FROM decisiones").fetchone())
        conn.close()
        self.assertEqual(f["seguida"], 1)
        self.assertEqual(f["accion_real"], "call")


class TestMostradasEnElTraductor(unittest.TestCase):
    """El evento hand_end del traductor CC lleva las cartas
    mostradas recogidas por ShowHandRSP (antes morían en memoria)."""

    def test_hand_end_lleva_shown_cards(self):
        from test_cc_ingest import (  # noqa: E402
            TestMapaConfirmadoEnVivo, paquete_cspacket)
        h = TestMapaConfirmadoEnVivo(
            methodName="test_showdown_vivo_decodifica")
        aplicados = []
        tr = h._traductor(aplicados)
        h._abre_mano_por_indicios(tr, h.GAMEID_471)
        tr.feed_packet(paquete_cspacket(h._rec_vivo(
            "h1-sh", "ShowHandRSP",
            {"info": [{"seatid": 1, "card1": 780, "card2": 265,
                       "card3": 775, "card4": 777, "card5": 774},
                      {"seatid": 4, "card1": 776, "card2": 778,
                       "card3": 523, "card4": 781, "card5": 1030}],
             "win_rate_enable": True})))
        tr.feed_packet(paquete_cspacket(h._rec_vivo(
            "h1-win", "WinnerRSP", dict(h.WINNER_VIVO))))
        ends = [e for e in aplicados if e["type"] == "hand_end"]
        self.assertEqual(len(ends), 1)
        self.assertEqual(
            ends[0].get("shown_cards"),
            {"2": ["Qh", "9d", "7h", "9h", "6h"],
             "5": ["8h", "Th", "Jc", "Kh", "6s"]})
        # Consumidas al emitir: no se filtran a la mano siguiente.
        self.assertEqual(tr._shown_cards, {})


if __name__ == "__main__":
    unittest.main()
