"""Caza de la desincronización de la pantalla de jugador3
(2026-12-08, mesa 24, torneo PLO5 de la sala 15292668).

Lo que pasó en vivo (bitácora + historial + base de manos de la
caja; ver docs/desincronizacion_jugador3_2026-12-08.md):

- La mesa tuvo UN solo alimentador toda la noche: el dispositivo
  de jugador3 (letra A). Sin otras pantallas no hay voto que
  absorba una divergencia suya: su vista ES la vista canónica.
- A las 19:38:41 UTC, tras un cambio de mesa de torneo, su
  traductor emitió un hand_start con el gameid de una mano ~300
  manos vieja (712-9): un candidato a hand_id rancio. El receptor
  lo rechazó (MANO_RETROCEDIDA) — la guarda del receptor
  funcionó — pero ningún registro decía DE DÓNDE había salido
  ese gameid.
- Desde la mano 1059-6 sus cartas dejaron de fusionarse
  (SIN_CARTAS_DEL_HEROE en cada mano) y las manos canónicas
  quedaron estructuralmente rotas (1059-6: un solo posteo y el
  héroe «ganando» con aportado 0; 1065-6: sin posteos, bote 0 al
  cierre) sin que ninguna alarma lo marcara.

Esta batería cubre lo implementado en esta caza:

1. El candidato «hands_info» ya no retrocede: con la lista de
   historial en orden de-más-reciente-a-más-vieja (el orden que
   el código anterior NO esperaba), el candidato queda en la
   mano de seq mayor, no en la más vieja.
2. Guarda de época EN ORIGEN: aunque un candidato rancio llegue
   a _start_hand, el traductor no emite un hand_start de una
   mano ya pasada de la misma sala; el descarte queda registrado
   con la procedencia completa y en el historial de bugs
   (MANO_RETROCEDIDA_EN_ORIGEN).
3. Procedencia: cada hand_start emitido deja en el journal una
   línea con el candidato ganador (la línea que faltó en vivo).
4. Las cartas del héroe que cierran una mano sin haberse emitido
   nunca dejan línea en el journal (antes morían en silencio).
5. Alarma del receptor: una mano que cierra otorgando el bote a
   un asiento con aportado 0 queda registrada como
   MANO_ESTRUCTURA_ROTA en el historial (detección: el cierre
   procede, la mano terminó en la realidad).
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from cc_ingest import (CcTranslator, PppCardCodec,  # noqa: E402
                       load_card_map_text)
from test_cc_ingest import (MAPA_PRUEBA, rec, paquete_cspacket,  # noqa: E402
                            mano_plo5_legal)

SALA = 15292668
MANO_A = "261208193000-15292668-0001003-5"   # mano que sí se juega
MANO_B = "261208194200-15292668-0001028-9"   # la siguiente, tras el «cambio de mesa»
MANO_RANCIA = "261208190500-15292668-0000712-9"  # ~300 manos vieja


def mano_legal_sala():
    """La mano legal del laboratorio con los gameids de la sala
    real: roomid y tid de la sala 15292668 y el gameid de MANO_A
    en TableStatus y DealerInfoRSP."""
    registros = mano_plo5_legal()
    for registro in registros:
        js = registro["Json"]
        pid = registro["PacketId"]
        if pid == "RoomInfo":
            js["roomid"] = SALA
        elif pid == "TableStatus":
            js["gameid"] = MANO_A
            js["tid"] = SALA
        elif pid == "DealerInfoRSP":
            js["gameid"] = MANO_A
    return registros


def ganador():
    return rec("cc-win", "WinnerRSP",
               {"winner": [{"seatid": 0, "uid": 1001, "chips": 140,
                            "type": 0, "poolid": 0}]})


class TestTraductorDesync(unittest.TestCase):
    """El traductor CC de la pantalla: candidatos, época y cartas."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.historial = Path(self._tmp.name) / "historial_bugs.jsonl"
        self.aplicados = []

        def falso_apply(device_id, event):
            self.aplicados.append(event)
            return {"ok": True, "applied": True, "table": 24,
                    "letra": "A", "table_key": SALA}

        self.falso_apply = falso_apply
        codec = load_card_map_text(json.dumps(
            {"int_to_card": MAPA_PRUEBA}))
        self.tr = CcTranslator(device_id="jugador3-x",
                               apply=falso_apply, card_codec=codec,
                               historial_path=self.historial)

    def tearDown(self):
        self._tmp.cleanup()

    def _alimentar(self, registros):
        salida = io.StringIO()
        with redirect_stdout(salida):
            for registro in registros:
                self.tr.feed_packet(paquete_cspacket(registro))
        return salida.getvalue()

    def _hand_starts(self):
        return [e["hand_id"] for e in self.aplicados
                if e["type"] == "hand_start"]

    def test_candidato_historial_no_retrocede_y_epoca_en_origen(self):
        # 1) La mano A se juega entera: el hand_start sale del
        # candidato «dealer» y la guarda de época aprende su seq.
        journal = self._alimentar(mano_legal_sala())
        self.assertEqual(self._hand_starts(), [MANO_A])
        self.assertEqual(self.tr._seq_max_mano_sala, 1003)
        self.assertIn("hand_start %s" % MANO_A, journal)
        # En esta secuencia el candidato ganador es «table»
        # (TableStatus llegó antes de que el snapshot saliera);
        # lo que importa es que la procedencia QUEDA escrita.
        self.assertIn("desde el candidato «", journal)

        # 2) Llega el historial en orden de-más-reciente-a-más-
        # vieja (MANO_B, MANO_A, MANO_RANCIA): con el código
        # anterior el candidato terminaba en la ÚLTIMA (la rancia);
        # ahora queda en la de seq mayor.
        self._alimentar([rec("cc-h1", "HandsInfoRSP", {"info": [
            {"id": MANO_B}, {"id": MANO_A}, {"id": MANO_RANCIA}]})])
        self.assertEqual(
            self.tr.hand_id_candidates.get("hands_info"), MANO_B)

        # 3) El RoundStartBRC de la mano nueva (la mesa se
        # identificó tarde: sin DealerInfoRSP nuevo) abre la mano
        # con el candidato de historial CORRECTO, y la procedencia
        # queda en el journal.
        journal = self._alimentar(
            [rec("cc-r1", "RoundStartBRC",
                 {"stage": 1, "board": [], "curBlind": 10,
                  "secondBoard": []})])
        self.assertEqual(self._hand_starts(), [MANO_A, MANO_B])
        self.assertIn("«hands_info»", journal)
        self.assertEqual(self.tr._seq_max_mano_sala, 1028)

        # 4) La mano B cierra. Aunque DESPUÉS un candidato rancio
        # vuelva a aparecer (cualquier fuente), la guarda de época
        # en origen impide emitir su hand_start: queda el descarte
        # con la procedencia y el incidente en el historial.
        self._alimentar([ganador()])
        self.tr.hand_id_candidates["hands_info"] = MANO_RANCIA
        self._alimentar(
            [rec("cc-r2", "RoundStartBRC",
                 {"stage": 1, "board": [], "curBlind": 10,
                  "secondBoard": []})])
        self.assertEqual(self._hand_starts(), [MANO_A, MANO_B])
        motivos = [e.get("reason", "") for e in self.tr.untranslated]
        self.assertTrue(
            any("retrocedido en origen" in m for m in motivos),
            motivos)
        lineas = self.historial.read_text(encoding="utf-8")
        self.assertIn("MANO_RETROCEDIDA_EN_ORIGEN", lineas)
        self.assertIn(MANO_RANCIA, lineas)

    def test_cartas_que_nunca_se_emitieron_dejan_linea(self):
        # Sin codec, las cartas del héroe quedan retenidas; si la
        # mano cierra sin que se emitieran, el journal lo dice
        # (en vivo morían en silencio y la unión jugaba sin las
        # cartas de la pantalla mano tras mano).
        tr = CcTranslator(device_id="jugador3-x",
                          apply=self.falso_apply,
                          card_codec=PppCardCodec())
        registros = [r for r in mano_legal_sala()
                     if r["PacketId"] in
                     ("RoomInfo", "TableStatus", "DealerInfoRSP",
                      "HandCardRSP")]
        registros.append(ganador())
        salida = io.StringIO()
        with redirect_stdout(salida):
            for registro in registros:
                tr.feed_packet(paquete_cspacket(registro))
        journal = salida.getvalue()
        self.assertIn("NUNCA emitidas", journal)
        self.assertIn(MANO_A, journal)


class TestReceptorEstructuraRota(unittest.TestCase):
    """La alarma MANO_ESTRUCTURA_ROTA del receptor (feed_core)."""

    def setUp(self):
        from feed_core import FeedHub
        from gear_core import GearStore
        from plo6_engine.tables import (TableStore, build_table_state)
        from plo6_engine.table_session import TableSession
        self._build_table_state = build_table_state
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.historial = tmp / "historial_bugs.jsonl"
        self.tables_path = tmp / "mesas.sqlite"
        self._sessions = {}
        self._seq = 0
        store = TableStore(self.tables_path)
        self.table_id = store.create_table(
            "Mesa 24 desync", "PLO5", big_blind=4.0, num_seats=6,
            huella=str(SALA))["id"]
        store.close()

        def get_table(tid):
            s = TableStore(self.tables_path)
            try:
                return s.get_table(int(tid))
            except Exception:
                return None
            finally:
                s.close()

        def get_session(table):
            session = self._sessions.get(int(table["id"]))
            if session is None:
                session = TableSession(table)
                self._sessions[int(table["id"])] = session
            return session

        def reset_session(tid):
            self._sessions.pop(int(tid), None)

        def get_photo(tid):
            table = get_table(tid)
            if table is None:
                return None
            return build_table_state(table,
                                     get_session(table).snapshot())

        def bump(tid):
            s = TableStore(self.tables_path)
            try:
                s.bump_version(int(tid))
            finally:
                s.close()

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

        def set_big_blind(tid, bb):
            s = TableStore(self.tables_path)
            try:
                s.set_big_blind(int(tid), float(bb))
            finally:
                s.close()

        def grow_table(tid, n):
            s = TableStore(self.tables_path)
            try:
                s.grow_table(int(tid), int(n))
            finally:
                s.close()

        def set_variant(tid, variant):
            s = TableStore(self.tables_path)
            try:
                s.set_variant(int(tid), str(variant))
            finally:
                s.close()

        def seat_one(tid, seat, kind, name, stack):
            s = TableStore(self.tables_path)
            try:
                s.seat_player(int(tid), int(seat), str(kind),
                              str(name), stack_bb=float(stack))
            finally:
                s.close()

        self._feed = FeedHub(
            advice_sims=300, config_path=None, log_path=None,
            historial_path=self.historial, hand_recorder=None,
            gear_store=GearStore(config_path=None),
            get_table=get_table, get_session=get_session,
            reset_session=reset_session, get_photo=get_photo,
            bump=bump, reseat=reseat, set_stacks=set_stacks,
            set_big_blind=set_big_blind, grow_table=grow_table,
            set_variant=set_variant, seat_one=seat_one)
        self._feed.set_mode(self.table_id, "externa")

    def tearDown(self):
        self._tmp.cleanup()

    def _ev(self, **extra):
        self._seq += 1
        event = {"session": "cc:jugador3-x", "seq": self._seq,
                 "source_screen": "jugador3-x", "table": self.table_id}
        event.update(extra)
        return event

    def _aplicar(self, event):
        status, payload = self._feed.apply_event(event)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("applied"), payload)
        return payload

    @staticmethod
    def _asientos():
        return [{"seat": s, "kind": "yo" if s == 2 else "rival",
                 "name": "seat%s" % s, "stack": 1000.0}
                for s in (1, 2, 3, 4, 5)]

    def test_ganador_con_aportado_cero_deja_alarma(self):
        # La firma de la mano 1059-6: la sesión canónica se
        # reconstruye (snapshot con bloque de mano) con dinero de
        # otros asientos y el héroe (asiento 2) sin aportar nada;
        # el hand_end lo declara ganador. El cierre procede (la
        # mano terminó en la realidad) y la alarma queda.
        hand = {"hand_id": MANO_B, "button": 5, "street": "preflop",
                "boards": [[]], "pot_carried": 250.0,
                "current_bet": 250.0, "turn_seat": None,
                "seats_state": [
                    {"seat": s, "stack": 1000.0,
                     "street_bet": 250.0 if s == 1 else 0.0,
                     "hand_bet": 250.0 if s == 1 else 0.0,
                     "folded": s in (3, 4, 5)}
                    for s in (1, 2, 3, 4, 5)]}
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0,
                               bb=4.0, seats=self._asientos(),
                               hand=hand))
        self._aplicar(self._ev(type="hand_end", hand_id=MANO_B,
                               winners=[2]))
        lineas = self.historial.read_text(encoding="utf-8")
        self.assertIn("MANO_ESTRUCTURA_ROTA", lineas)
        self.assertIn(MANO_B, lineas)

    def test_ganador_que_si_aporto_no_deja_alarma(self):
        # Control: la misma forma, pero el ganador sí aportó —
        # ninguna alarma.
        hand = {"hand_id": MANO_B, "button": 5, "street": "preflop",
                "boards": [[]], "pot_carried": 250.0,
                "current_bet": 250.0, "turn_seat": None,
                "seats_state": [
                    {"seat": s, "stack": 1000.0,
                     "street_bet": 250.0 if s in (1, 2) else 0.0,
                     "hand_bet": 250.0 if s in (1, 2) else 0.0,
                     "folded": s in (3, 4, 5)}
                    for s in (1, 2, 3, 4, 5)]}
        self._aplicar(self._ev(type="snapshot", variant="PLO5",
                               boards=1, format="cash", sb=2.0,
                               bb=4.0, seats=self._asientos(),
                               hand=hand))
        self._aplicar(self._ev(type="hand_end", hand_id=MANO_B,
                               winners=[2]))
        if self.historial.exists():
            self.assertNotIn(
                "MANO_ESTRUCTURA_ROTA",
                self.historial.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
