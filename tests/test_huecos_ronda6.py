"""Ronda 6 (2026-12-05): los dos errores nuevos y los dos cabos
que destapó la resistencia final contra el cerebro corregido
(rondas 2–5), con su regresión cada uno:

1. ENVENENAMIENTO POR RETROCESO DE hand_id: la pantalla que
   vuelve de una reconexión reanuda con su contador de mano
   reiniciado y su flujo arrastraba la mano canónica HACIA
   ATRÁS (el id de la mano 1 sobre la mano 49 viva): la mano
   fantasma se abría sobre la viva, todo evento real moría
   MANO_DISTINTA y el resync no reparaba («no (mano activa)»:
   la fantasma contaba como activa). La mesa murió desde la
   mano 49 de la sesión 1 y la sonda de reingreso falló su
   vara (el que volvía 0/2, los demás 0/4). Corrección:
   guardia de época en el receptor (``MANO_RETROCEDIDA`` en
   hand_start y en snapshot) + realineación del flujo rezagado
   en la unión (su hand_start se confirma contra la mano
   vigente sin votarse; sus datos se re-etiquetan a la mano en
   curso al entrar).

2. DESINCRONIZACIÓN TRAS INTERCAMBIO DE ASIENTOS: la
   permutación del elenco (los mismos jugadores, los nombres
   cruzados entre asientos) no era crecimiento, ni encogida,
   ni reemplazo (la mayoría conserva su asiento), así que cada
   snapshot de inicio de mano caía en discrepancia y la
   atribución canónica asiento↔pantalla NUNCA se realineaba
   (cash 1c, manos 76–81: cascada de ACCION_NO_COINCIDE y
   atascos preflop en todos los asientos). Corrección: rama de
   permutación en ``_union_snapshot`` con el mismo guarda de
   no rebobinar que crecer/encoger.

3. NUMERACIÓN +1: la foto del panel listaba asientos 2..7 en
   una mesa de 6. La determinación (con la evidencia en
   ``TestNumeracionAsientos``): el +1 nace en el arnés de
   resistencia (su TransporteCC emitía el asiento del contrato
   como seatid PPP sin restar 1); el traductor convierte
   seatid+1 porque el tráfico REAL de la sala es 0-based
   (verificado en vivo el 2026-12-02) y el receptor rechaza el
   asiento 0. El cerebro no se toca; el arnés quedó corregido
   en sistema_cc/transporte_cc.py. Aquí queda fijada la
   convención por los dos lados.

4. CONSEJOS FUERA DE CONTEXTO Y BAJO EL MÍNIMO:
   - fin_de_mano: la validación al enviar juzgaba contra la
     foto ANOTADA, y el empuje anota la suya — si la mano
     cerraba entre la foto del empuje y su envío, la anotación
     resucitaba la foto de la mano viva sobre la del cierre y
     el consejo salía con la mano ya cerrada. Ahora el envío
     valida contra la foto VIVA leída al momento (del mismo
     callback con el que el hub arma los payloads).
   - bajo el mínimo: ``clip_raise_to_legal`` solo recortaba al
     TOPE; una subida cuyo total de calle queda bajo el mínimo
     legal salía tal cual (el receptor la rechazaría
     SUBIDA_ILEGAL). Ahora se ajusta al mínimo legal (o cae a
     igualar/pasar si el mínimo no es alcanzable), y ambos
     caminos de consejo re-recortan contra los límites frescos
     antes de emitir. La mano 20 del torneo queda fijada como
     lo que fue: añadido 45 sobre apuesta de calle 15 = total
     60 = el mínimo exacto — legal, sin tocar (el arnés la
     marcó ilegal por comparar el añadido contra el mínimo
     como si fuera el total; su comprobación quedó corregida).

La lógica de decisión (equity, políticas) no se toca.
"""

import io
import json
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
from cc_ingest import CcTranslator  # noqa: E402
from feed_core import clip_raise_to_legal  # noqa: E402
from feed_union import (public_fingerprint,  # noqa: E402
                        snapshot_is_roster_permutation)
from test_camino_consejo import CaminoCase, snap_union  # noqa: E402
from test_cc_ingest import (MAPA_PRUEBA, load_card_map_text,  # noqa: E402
                            mano_plo5_legal, paquete_cspacket)

# Ids de mano con orden legible (formato vivo): sala 777001.
H49 = "261205120000-777001-49-1"
H50 = "261205120000-777001-50-1"
H1 = "261205120000-777001-1-1"

ACES = ["As", "Ad", "Kc", "Qd", "Jh"]


# ----------------------------------------------------------------------
# 4b. El piso legal del consejo de subida
# ----------------------------------------------------------------------
class TestPisoLegalClip(unittest.TestCase):
    """clip_raise_to_legal: la subida nunca sale bajo el mínimo
    legal vigente (y la que ya es legal no se toca)."""

    LIMITS = {"can_raise": True, "to_call": 15.0,
              "call_amount": 15.0, "min_raise_to": 60.0,
              "max_raise_to": 315.0, "effective_max_raise_to": 315.0,
              "all_in_to": 3015.0, "max_matchable_to": 315.0}

    def test_mano20_del_torneo_era_legal_y_no_se_toca(self):
        """La mano 20 del torneo de la resistencia final: el
        héroe tenía 15 puestos en la calle y el consejo añadió
        45 — total 60, el mínimo EXACTO. Legal: sale tal cual,
        sin nota. (El arnés la marcó ilegal comparando el
        añadido, 45, contra el mínimo, 60, como si el monto del
        consejo fuera el total de calle.)"""
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 45.0, limits=dict(self.LIMITS), street_bet=15.0)
        self.assertEqual((action, amount), ("RAISE", 45.0))
        self.assertIsNone(nota)

    def test_bajo_el_minimo_se_ajusta_al_minimo(self):
        """Añadido 30 sobre 15 puestos: total 45 < mínimo 60.
        Sin la corrección salía tal cual (el receptor lo
        rechazaría SUBIDA_ILEGAL); con ella, el añadido sube a
        45 — el total llega justo al mínimo legal y la
        intención de subir se conserva."""
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 30.0, limits=dict(self.LIMITS), street_bet=15.0)
        self.assertEqual(action, "RAISE")
        self.assertEqual(amount, 45.0)
        self.assertIsNotNone(nota)
        self.assertEqual(nota["motivo"],
                         "subida ajustada al mínimo legal")
        self.assertEqual(nota["minimo"], 60.0)

    def test_allin_corto_bajo_el_minimo_es_legal(self):
        """El all-in del héroe por debajo del mínimo SÍ es
        legal (el receptor lo acepta expresamente): no se
        ajusta ni se degrada."""
        limits = dict(self.LIMITS, all_in_to=35.0,
                      max_raise_to=35.0, effective_max_raise_to=35.0,
                      max_matchable_to=35.0)
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 20.0, limits=limits, street_bet=15.0)
        self.assertEqual((action, amount), ("RAISE", 20.0))
        self.assertIsNone(nota)

    def test_minimo_inalcanzable_cae_a_igualar(self):
        """Si el tope efectivo (lo que el campo puede igualar)
        queda por debajo del mínimo legal, no hay subida legal
        que no sea el all-in: el consejo cae a CALL, como en el
        resto de la función."""
        limits = dict(self.LIMITS, effective_max_raise_to=50.0,
                      max_raise_to=50.0, max_matchable_to=50.0)
        action, amount, nota = clip_raise_to_legal(
            "RAISE", 30.0, limits=limits, street_bet=15.0)
        self.assertEqual(action, "CALL")
        self.assertEqual(amount, 15.0)
        self.assertIsNotNone(nota)


# ----------------------------------------------------------------------
# 1. Retroceso de hand_id — camino de un alimentador
# ----------------------------------------------------------------------
class TestRetrocesoClasico(CaminoCase):
    """La guardia de época en el receptor: ningún hand_start ni
    snapshot entrante retrocede la mano canónica."""

    SEATS = [(1, "rival", "SB"), (2, "rival", "BB"),
             (3, "yo", "Heroe")]

    def _mesa_con_mano_49(self):
        hub, tid, _gt, get_session = self.make_hub(self.SEATS)
        post = self.poster(hub, tid)
        post({"type": "snapshot", "variant": "PLO5",
              "big_blind": 1.0,
              "seats": [
                  {"seat": 1, "kind": "rival", "name": "SB",
                   "stack": 100.0},
                  {"seat": 2, "kind": "rival", "name": "BB",
                   "stack": 100.0},
                  {"seat": 3, "kind": "yo", "name": "Heroe",
                   "stack": 100.0}],
              "hand": None})
        post({"type": "hand_start", "hand_id": H49, "button": 3,
              "hand_kind": "normal"})
        post({"type": "hero_cards", "hand_id": H49, "cards": ACES})
        post({"type": "action", "hand_id": H49, "seat": 1,
              "action": "post", "amount": 0.5})
        post({"type": "action", "hand_id": H49, "seat": 2,
              "action": "post", "amount": 1.0})
        return hub, tid, post, get_session

    def test_hand_start_rezagado_no_mata_la_mano_viva(self):
        hub, tid, post, get_session = self._mesa_con_mano_49()
        feed = hub._feed(tid)
        status, payload = post(
            {"type": "hand_start", "hand_id": H1, "button": 3,
             "hand_kind": "normal"}, expect=None)
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"]["code"],
                         "MANO_RETROCEDIDA", payload)
        # La mano 49 sigue viva y el héroe puede actuar: la
        # mesa NO murió (era el envenenamiento de la sesión 1).
        self.assertEqual(feed.phase, "hand")
        self.assertEqual(feed.hand_id, H49)
        # El seq del evento rechazado no se consumió en el
        # receptor: el dato que sigue viaja con ese mismo seq.
        _st, pl = post({"type": "action", "hand_id": H49,
                        "seat": 3, "action": "call", "amount": 1.0},
                       seq_repeat=True)
        self.assertTrue(pl.get("applied"), pl)
        session = get_session(hub._get_table(tid))
        self.assertEqual(session.snapshot()["pot_total"], 2.5)

    def test_hand_start_rezagado_entre_manos_no_abre_fantasma(self):
        hub, tid, post, _gs = self._mesa_con_mano_49()
        post({"type": "action", "hand_id": H49, "seat": 3,
              "action": "call", "amount": 1.0})
        post({"type": "hand_end", "hand_id": H49,
              "winners": [{"seat": 3, "amount": 2.5}]})
        feed = hub._feed(tid)
        self.assertEqual(feed.phase, "idle")
        # Entre manos, el rezagado tampoco abre su mano vieja.
        status, payload = post(
            {"type": "hand_start", "hand_id": H1, "button": 3,
             "hand_kind": "normal"}, expect=None)
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"]["code"],
                         "MANO_RETROCEDIDA", payload)
        self.assertEqual(feed.phase, "idle")
        self.assertIsNone(feed.hand_id)
        # Y la mano que sigue, la de verdad, abre normal (con el
        # seq que el rechazo no consumió).
        _st, pl = post({"type": "hand_start", "hand_id": H50,
                        "button": 3, "hand_kind": "normal"},
                       seq_repeat=True)
        self.assertTrue(pl.get("applied"), pl)
        self.assertEqual(feed.hand_id, H50)

    def test_snapshot_rezagado_no_rebobina(self):
        hub, tid, post, get_session = self._mesa_con_mano_49()
        feed = hub._feed(tid)
        seats = [
            {"seat": 1, "kind": "rival", "name": "SB",
             "stack": 99.5},
            {"seat": 2, "kind": "rival", "name": "BB",
             "stack": 99.0},
            {"seat": 3, "kind": "yo", "name": "Heroe",
             "stack": 100.0}]
        hand_vieja = {
            "hand_id": H1, "button": 3, "street": "preflop",
            "board": [], "pot_carried": 0.0, "current_bet": 1.0,
            "turn_seat": 3, "last_raise_size": 1.0, "hand_number": 1,
            "seats_state": [
                {"seat": 1, "stack": 99.5, "street_bet": 0.5,
                 "hand_bet": 0.5, "folded": False},
                {"seat": 2, "stack": 99.0, "street_bet": 1.0,
                 "hand_bet": 1.0, "folded": False},
                {"seat": 3, "stack": 100.0, "street_bet": 0.0,
                 "hand_bet": 0.0, "folded": False}],
            "known_cards": {}}
        status, payload = post(
            {"type": "snapshot", "variant": "PLO5",
             "big_blind": 1.0, "seats": seats, "hand": hand_vieja},
            expect=None)
        self.assertEqual(status, 409, payload)
        self.assertEqual(payload["error"]["code"],
                         "MANO_RETROCEDIDA", payload)
        # El estado no se tocó: la 49 sigue viva con su bote.
        self.assertEqual(feed.hand_id, H49)
        session = get_session(hub._get_table(tid))
        self.assertEqual(session.snapshot()["pot_total"], 1.5)
        # Control: el snapshot de la mano VIGENTE sí aplica
        # (la resincronización legítima no se rompió; viaja con
        # el seq que el rechazo no consumió).
        hand_vigente = dict(hand_vieja, hand_id=H49, hand_number=49)
        _st, pl = post(
            {"type": "snapshot", "variant": "PLO5",
             "big_blind": 1.0, "seats": seats, "hand": hand_vigente},
            seq_repeat=True)
        self.assertTrue(pl.get("applied"), pl)
        self.assertEqual(feed.hand_id, H49)


# ----------------------------------------------------------------------
# 1. Retroceso de hand_id — la unión realinea al que vuelve
# ----------------------------------------------------------------------
class TestRetrocesoUnion(CaminoCase):
    """Con 3 pantallas, el flujo que vuelve con el contador
    reiniciado no vota su mano vieja: se realinea a la vigente
    y sus cartas y acciones cuentan en la mano en curso."""

    SEATS = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
             (3, "compañero", "Tres")]
    ROWS = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
    TEAM = {1, 2, 3}
    HERO_OF = {"A": 1, "B": 2, "C": 3}
    SESSION_OF = {"A": "sA", "B": "sB", "C": "sC"}
    CARDS = {1: ["2s", "3d", "5h", "6c", "8d"],
             2: ["7s", "8h", "Td", "Jc", "9s"],
             3: ACES}

    def _mesa_49(self):
        hub, tid, _gt, get_session = self.make_hub(self.SEATS)
        post = self.poster(hub, tid)

        def upost(ev, screen, expect=200):
            return post(ev, session=self.SESSION_OF[screen],
                        screen=screen, expect=expect)

        for sc in "ABC":
            upost(snap_union(self.HERO_OF[sc], self.ROWS,
                             self.TEAM), sc)
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": H49,
                   "button": 3, "hand_kind": "normal"}, sc)
        for sc in "AB":
            upost({"type": "hero_cards", "hand_id": H49,
                   "cards": self.CARDS[self.HERO_OF[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "hand_id": H49, "seat": 1,
                   "action": "post", "amount": 0.5}, sc)
        for sc in "ABC":
            upost({"type": "action", "hand_id": H49, "seat": 2,
                   "action": "post", "amount": 1.0}, sc)
        return hub, tid, upost, get_session

    def test_el_que_vuelve_se_realinea_y_la_mesa_no_muere(self):
        hub, tid, upost, get_session = self._mesa_49()
        feed = hub._feed(tid)
        union = feed.union
        # C vuelve de su reconexión con el contador reiniciado:
        # su «hand_start» nombra la mano 1 sobre la 49 viva.
        _st, pl = upost({"type": "hand_start", "hand_id": H1,
                         "button": 3, "hand_kind": "normal"}, "C")
        self.assertFalse(pl.get("applied"), pl)
        self.assertEqual((pl.get("detail") or {}).get("union"),
                         "lagging_hand_start", pl)
        # No hay slot de la mano fantasma y la 49 sigue viva.
        self.assertFalse([k for k in union.slots if k[0] == H1],
                         union.slots)
        self.assertEqual(feed.phase, "hand")
        self.assertEqual(feed.hand_id, H49)
        # Sus cartas llegan CON LA ETIQUETA VIEJA: entran igual
        # (re-etiquetadas a la mano en curso), sin MANO_DISTINTA.
        _st, pl = upost({"type": "hero_cards", "hand_id": H1,
                         "cards": self.CARDS[3]}, "C")
        self.assertTrue(pl.get("applied"), pl)
        self.assertEqual(union.merged_cards.get(3), self.CARDS[3])
        # Y su acción (es su turno: botón, primer actor) también
        # entra con la etiqueta vieja y se aplica con el voto de
        # las demás, que la reportan con la etiqueta buena.
        # El slot se aplica con el voto que completa la
        # mayoría (el de A: C ya había votado realineado).
        aplicados = []
        for sc, hid in (("C", H1), ("A", H49), ("B", H49)):
            _st, pl = upost({"type": "action", "hand_id": hid,
                             "seat": 3, "action": "call",
                             "amount": 1.0}, sc)
            aplicados.append(bool(pl.get("applied")))
        self.assertTrue(any(aplicados), aplicados)
        session = get_session(hub._get_table(tid))
        snap = session.snapshot()
        self.assertEqual(snap["pot_total"], 2.5)
        self.assertEqual(snap["turn_seat"], 1)


# ----------------------------------------------------------------------
# 2. Permutación del elenco tras intercambio de asientos
# ----------------------------------------------------------------------
def _snap_event(rows, hero_seat):
    seats = []
    team = {1, 2, 3}
    for seat, name in rows:
        kind = "yo" if seat == hero_seat else (
            "compañero" if seat in team else "rival")
        seats.append({"seat": seat, "kind": kind, "name": name,
                      "stack": 100.0})
    return {"type": "snapshot", "variant": "PLO5",
            "big_blind": 1.0, "seats": seats, "hand": None}


class TestPermutacionRegla(unittest.TestCase):
    """La regla pura: qué es permutación y qué no."""

    ROWS = [(1, "Uno"), (2, "Dos"), (3, "Tres"), (4, "Cuatro"),
            (5, "Cinco"), (6, "Seis")]

    def _fp(self, rows):
        return public_fingerprint(_snap_event(rows, 1))

    def test_un_intercambio_es_permutacion(self):
        rows = [(1, "Uno"), (2, "Cinco"), (3, "Tres"),
                (4, "Cuatro"), (5, "Dos"), (6, "Seis")]
        self.assertTrue(snapshot_is_roster_permutation(
            self._fp(self.ROWS), _snap_event(rows, 1)))

    def test_doble_intercambio_es_permutacion(self):
        # La dosis de cash 1c: DOS intercambios (manos 70 y 77).
        rows = [(1, "Cuatro"), (2, "Cinco"), (3, "Tres"),
                (4, "Uno"), (5, "Dos"), (6, "Seis")]
        self.assertTrue(snapshot_is_roster_permutation(
            self._fp(self.ROWS), _snap_event(rows, 1)))

    def test_renombre_no_es_permutacion(self):
        # Un nombre que no estaba en el elenco: no es un cruce
        # de asientos (sigue siendo alarma, como antes).
        rows = [(1, "Uno"), (2, "Nuevo"), (3, "Tres"),
                (4, "Cuatro"), (5, "Cinco"), (6, "Seis")]
        self.assertFalse(snapshot_is_roster_permutation(
            self._fp(self.ROWS), _snap_event(rows, 1)))

    def test_mismo_elenco_no_es_permutacion(self):
        self.assertFalse(snapshot_is_roster_permutation(
            self._fp(self.ROWS), _snap_event(self.ROWS, 1)))


class TestPermutacionUnion(CaminoCase):
    """El snapshot de inicio de mano realinea la atribución
    asiento↔pantalla contra lo repartido tras el intercambio."""

    SEATS = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
             (3, "compañero", "Tres"), (4, "rival", "Cuatro"),
             (5, "rival", "Cinco"), (6, "rival", "Seis")]
    ROWS = [(1, "Uno"), (2, "Dos"), (3, "Tres"), (4, "Cuatro"),
            (5, "Cinco"), (6, "Seis")]
    # Intercambio: el jugador de «Dos» pasa al asiento 5 y el de
    # «Cinco» al 2 (los demás no se mueven).
    ROWS_X = [(1, "Uno"), (2, "Cinco"), (3, "Tres"),
              (4, "Cuatro"), (5, "Dos"), (6, "Seis")]
    TEAM = {1, 2, 3}
    SESSION_OF = {"A": "sA", "B": "sB", "C": "sC"}

    def _abrir(self, hub, tid):
        post = self.poster(hub, tid)

        def upost(ev, screen, expect=200):
            return post(ev, session=self.SESSION_OF[screen],
                        screen=screen, expect=expect)

        hero_of = {"A": 1, "B": 2, "C": 3}
        for sc in "ABC":
            upost(snap_union(hero_of[sc], self.ROWS, self.TEAM),
                  sc)
        return upost

    def test_permutacion_entre_manos_se_aplica_y_la_mano_fluye(self):
        hub, tid, get_table, get_session = self.make_hub(self.SEATS)
        upost = self._abrir(hub, tid)
        # B declara el elenco cruzado (su héroe «Dos» ahora está
        # en el asiento 5): el snapshot se APLICA y reasienta.
        _st, pl = upost(snap_union(5, self.ROWS_X, self.TEAM), "B")
        self.assertTrue(pl.get("applied"), pl)
        self.assertTrue(
            (pl.get("detail") or {}).get("roster_permutation"),
            pl)
        table = get_table(tid)
        nombres = {r["seat"]: r["name"] for r in table["seats"]
                   if r["kind"] != "empty"}
        self.assertEqual(nombres[2], "Cinco")
        self.assertEqual(nombres[5], "Dos")
        # La mano siguiente fluye con la atribución nueva:
        # hand_start (botón 6: SB=1, BB=2), cartas y posteos se
        # aplican sin discrepancia de elenco.
        hero_of = {"A": 1, "B": 5, "C": 3}
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-perm-1",
                   "button": 6, "hand_kind": "normal"}, sc)
        cards = {1: ["2s", "3d", "5h", "6c", "8d"],
                 5: ["7s", "8h", "Td", "Jc", "9s"],
                 3: ACES}
        for sc in "ABC":
            upost({"type": "hero_cards", "hand_id": "h-perm-1",
                   "cards": cards[hero_of[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "hand_id": "h-perm-1",
                   "seat": 1, "action": "post", "amount": 0.5}, sc)
        # El slot se aplica con el voto que completa la mayoría
        # (el segundo), no con el último: se exige que ALGÚN
        # payload de la ronda lo marque aplicado.
        aplicados = []
        for sc in "ABC":
            _st, pl = upost({"type": "action", "hand_id": "h-perm-1",
                             "seat": 2, "action": "post",
                             "amount": 1.0}, sc)
            aplicados.append(bool(pl.get("applied")))
        self.assertTrue(any(aplicados), aplicados)
        session = get_session(get_table(tid))
        snap = session.snapshot()
        self.assertEqual(snap["pot_total"], 1.5)
        self.assertEqual(snap["turn_seat"], 3)

    def test_permutacion_a_media_mano_espera_y_luego_aplica(self):
        hub, tid, get_table, _gs = self.make_hub(self.SEATS)
        upost = self._abrir(hub, tid)
        # Mano en curso con datos ya aplicados tras el snapshot:
        # la permutación NO rebobina — queda pendiente.
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-perm-9",
                   "button": 6, "hand_kind": "normal"}, sc)
        # Las cartas de los tres héroes llegan: sin ellas, la
        # acción de un héroe quedaría DIFERIDA (regla de rondas
        # anteriores) y la mano no cerraría en esta prueba.
        hero_of = {"A": 1, "B": 2, "C": 3}
        cards = {1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"],
                 3: ACES}
        for sc in "ABC":
            upost({"type": "hero_cards", "hand_id": "h-perm-9",
                   "cards": cards[hero_of[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "hand_id": "h-perm-9",
                   "seat": 1, "action": "post", "amount": 0.5}, sc)
        _st, pl = upost(snap_union(5, self.ROWS_X, self.TEAM), "B")
        self.assertFalse(pl.get("applied"), pl)
        self.assertTrue(pl.get("roster_permutation_pending"), pl)
        # La mano se cierra (posteos y folds hasta el BB) y el
        # MISMO snapshot, ya entre manos, se aplica.
        for sc in "ABC":
            upost({"type": "action", "hand_id": "h-perm-9",
                   "seat": 2, "action": "post", "amount": 1.0}, sc)
        for seat in (3, 4, 5, 6, 1):
            for sc in "ABC":
                upost({"type": "action", "hand_id": "h-perm-9",
                       "seat": seat, "action": "fold"}, sc)
        for sc in "ABC":
            upost({"type": "hand_end", "hand_id": "h-perm-9",
                   "winners": [{"seat": 2, "amount": 1.5}]}, sc)
        _st, pl = upost(snap_union(5, self.ROWS_X, self.TEAM), "B")
        self.assertTrue(pl.get("applied"), pl)
        self.assertTrue(
            (pl.get("detail") or {}).get("roster_permutation"),
            pl)


# ----------------------------------------------------------------------
# 4a. Ningún consejo sale con la mano ya cerrada
# ----------------------------------------------------------------------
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


class _HubFoto:
    """El hub del que el envío lee la foto viva: devuelve la
    foto que la prueba le ponga (la mano viva o la cerrada)."""

    def __init__(self, photo):
        self.photo = photo

    def _get_photo(self, table_id):
        return self.photo

    def display_factor(self, table_id):
        return None


def _photo_servidor(hand_number=7, activa=True):
    seats = []
    for s in (1, 2, 3):
        seats.append({
            "seat": s, "folded": False,
            "to_call": 5.0 if s == 1 else 0.0,
            "street_bet": 0.0, "stack": 100.0})
    return {"hand": {
        "hand_number": hand_number, "hand_active": activa,
        "street": "preflop", "pot_total": 15.0,
        "current_bet": 5.0, "boards": [],
        "action_log": [{"seat": 2}], "seats": seats}}


ADVICE_S = {"available": True, "seat": 1, "street": "preflop",
            "decision": {"action": "CALL", "amount": 5.0}}


class TestConsejoFinDeMano(unittest.TestCase):
    """El envío valida contra la foto VIVA: si la mano cerró
    entre el cálculo y el envío, el consejo no sale — aunque la
    foto anotada (la que el empuje resucitó) diga que sigue
    viva."""

    def setUp(self):
        self._old = (feed_server._CC, feed_server._PANEL,
                     feed_server._FEED)
        self._registros = {}
        for nombre in ("_CONSEJOS_ENVIADOS", "_FOTO_ENVIO",
                       "_ULTIMO_CONSEJO_PANTALLA", "_ULTIMO_CONSEJO"):
            d = getattr(feed_server, nombre)
            self._registros[nombre] = dict(d)
            d.clear()
        self.bridge = _FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = _FakePanel()

    def tearDown(self):
        (feed_server._CC, feed_server._PANEL,
         feed_server._FEED) = self._old
        for nombre, valor in self._registros.items():
            d = getattr(feed_server, nombre)
            d.clear()
            d.update(valor)

    def test_mano_cerrada_en_vivo_frena_el_envio(self):
        viva = _photo_servidor()
        firma = feed_server._firma_consejo(ADVICE_S, viva)
        self.assertIsNotNone(firma)
        # La foto ANOTADA dice que la mano sigue viva (la
        # resucitada por el empuje): con solo ella, el consejo
        # saldría — era el fuera_de_contexto de fin_de_mano.
        feed_server._FEED = _HubFoto(viva)
        feed_server._anotar_foto_envio(2, viva)
        # La foto VIVA al enviar: la mano ya cerró.
        feed_server._FEED = _HubFoto(_photo_servidor(activa=False))
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", ADVICE_S,
                                        firma=firma)
        self.assertEqual(self.bridge.sent, [])
        self.assertIn("ya no está activa", buf.getvalue())

    def test_mano_viva_en_vivo_si_envia(self):
        # Control: con la mano viva en la foto viva y la firma
        # vigente, el consejo sale (la guarda no frena lo bueno).
        viva = _photo_servidor()
        firma = feed_server._firma_consejo(ADVICE_S, viva)
        feed_server._FEED = _HubFoto(viva)
        feed_server._anotar_foto_envio(2, viva)
        feed_server._cc_send_advice(2, "A", ADVICE_S, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1)


# ----------------------------------------------------------------------
# 3. La numeración de asientos: la convención, fijada por los dos lados
# ----------------------------------------------------------------------
def _codec():
    return load_card_map_text(json.dumps({"int_to_card": MAPA_PRUEBA}))


_CLAVES_ASIENTO = {"seatid", "dealer", "smallBlind", "bigBlind",
                   "dIdx", "sbIdx", "bbIdx"}


def _desplazar(obj, delta):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _CLAVES_ASIENTO and isinstance(v, int) \
                    and not isinstance(v, bool):
                out[k] = v + delta
            else:
                out[k] = _desplazar(v, delta)
        return out
    if isinstance(obj, list):
        return [_desplazar(v, delta) for v in obj]
    return obj


class TestNumeracionAsientos(unittest.TestCase):
    """El traductor convierte seatid (0-based, el tráfico real
    de la sala) a asiento del contrato (1-based): con seatids
    0.. la mesa canónica es 1..; con seatids corridos +1 (lo
    que el arnés de resistencia emitía) la mesa sale 2.. — el
    +1 nacía en el emisor del arnés, no en el cerebro."""

    def _snapshot(self, delta):
        aplicados = []

        def apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A",
                    "table_key": event.get("table_key")}

        tr = CcTranslator(device_id="jugador1", apply=apply,
                          card_codec=_codec())
        registros = json.loads(json.dumps(mano_plo5_legal()))
        if delta:
            registros = _desplazar(registros, delta)
        for registro in registros:
            tr.feed_packet(paquete_cspacket(registro))
        snaps = [e for e in aplicados if e["type"] == "snapshot"]
        self.assertTrue(snaps, [e["type"] for e in aplicados])
        return snaps[0]

    def test_trafico_real_0based_da_asientos_del_contrato(self):
        snap = self._snapshot(0)
        self.assertEqual([r["seat"] for r in snap["seats"]],
                         [1, 2, 3])
        self.assertEqual(snap.get("num_seats"), 6)

    def test_seatids_corridos_dan_la_mesa_corrida(self):
        snap = self._snapshot(1)
        self.assertEqual([r["seat"] for r in snap["seats"]],
                         [2, 3, 4])


if __name__ == "__main__":
    unittest.main()
