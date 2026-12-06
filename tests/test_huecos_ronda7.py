"""Ronda 7 (2026-12-05): la pantalla que queda muda mientras la
mesa vive — el cerebro deja de computar consejo para ella sin
firmar rechazo ni dejar rastro.

UNA familia, DOS capas (reproducido de forma determinista con
el arnés de resistencia: allin_forzado sobre la pantalla
primaria en la mano 1 → quiebra → recarga automática 0→2000
entre manos; el cerebro lo dejó en 0 en las manos 2–7):

CAPA 1 — EL TRADUCTOR DEL QUEBRADO NUNCA REEMITE SU SNAPSHOT.
``_resync_snapshot`` (cc_ingest) reconstruye los asientos desde
``DealerInfoRSP.startInfo`` + el roster, y marca «yo» solo si el
uid del roster coincide con ``hero_uid``. El roster se siembra
con los paquetes que HABLAN de un asiento (SitDownBRC,
current_profit...), y el asiento del propio héroe puede no
quedar sembrado nunca (el primero en sentarse no recibe su
propio SitDownBRC): su asiento salía «rival», el resync contaba
0 héroes y no reemitía jamás. Corrección: en
``_build_seats_pista`` la identidad del PROPIO asiento no
depende del roster — si ningún asiento salió «yo» y el asiento
del héroe (``hero_seat``, resuelto al emitir su snapshot) está
en la lista, él es el «yo» y el roster queda sembrado.

CAPA 2 — EN LA UNIÓN, EL SNAPSHOT DE SOLO-STACKS NO EXISTÍA.
La huella pública del snapshot INCLUYE los stacks, así que un
snapshot que solo cambia stacks no es «la misma huella»; y las
categorías de elenco (crecer/encoger/reemplazar/permutar)
comparan asiento->nombre SIN stacks, así que tampoco es
ninguna de ellas: caía en discrepancia y no se aplicaba nunca,
ni entre manos. La sesión canónica se quedaba con su
contabilidad: el recomprado seguía en 0, ``_next_actor`` nunca
le daba el turno (exige stack > 0), ``advice()`` ni siquiera se
llamaba para él (solo la sonda de arranque de mano registraba
NO_ES_SU_TURNO) y su pantalla quedaba muda con la mesa viva.
Corrección: categoría ``snapshot_is_stack_resync`` en
feed_union + rama en ``_union_snapshot`` con el mismo guarda
de no rebobinar que crecer/encoger (a media mano espera; entre
manos aplica y la sesión se reconstruye con los stacks vivos).

La lógica de decisión (equity, políticas) no se toca.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from cc_ingest import CcTranslator  # noqa: E402
from feed_union import (public_fingerprint,  # noqa: E402
                        snapshot_change_facets,
                        snapshot_is_stack_resync)
from test_camino_consejo import CaminoCase, snap_union  # noqa: E402

HERO_BTN = ["As", "Kd", "Qh", "9c", "4d"]


def _snap_event(rows, hand=None):
    """rows: [(seat, name, stack)] con el asiento 1 como «yo»."""
    return {"type": "snapshot", "variant": "PLO5", "big_blind": 1.0,
            "seats": [{"seat": s, "kind": "yo" if s == 1 else "rival",
                       "name": n, "stack": st} for s, n, st in rows],
            "hand": hand}


class TestResyncStacksRegla(unittest.TestCase):
    """La regla pura: solo-stacks es resync; cualquier otra
    diferencia, no."""

    BASE = [(1, "Uno", 100.0), (2, "Dos", 100.0), (3, "Tres", 100.0)]

    def huella(self, rows):
        return public_fingerprint(_snap_event(rows))

    def test_solo_cambian_stacks_es_resync(self):
        nueva = [(1, "Uno", 200.0), (2, "Dos", 90.0),
                 (3, "Tres", 110.0)]
        self.assertTrue(snapshot_is_stack_resync(
            self.huella(self.BASE), _snap_event(nueva)))

    def test_recompra_desde_cero_es_resync(self):
        vieja = [(1, "Uno", 0.0), (2, "Dos", 90.0), (3, "Tres", 110.0)]
        nueva = [(1, "Uno", 200.0), (2, "Dos", 90.0),
                 (3, "Tres", 110.0)]
        self.assertTrue(snapshot_is_stack_resync(
            self.huella(vieja), _snap_event(nueva)))

    def test_sin_cambio_de_stacks_no_es_resync(self):
        self.assertFalse(snapshot_is_stack_resync(
            self.huella(self.BASE), _snap_event(list(self.BASE))))

    def test_nombre_cambiado_no_es_resync(self):
        nueva = [(1, "Uno", 200.0), (2, "Dos", 90.0),
                 (3, "Otro", 110.0)]
        self.assertFalse(snapshot_is_stack_resync(
            self.huella(self.BASE), _snap_event(nueva)))

    def test_asiento_nuevo_no_es_resync(self):
        nueva = self.BASE + [(4, "Cuatro", 100.0)]
        self.assertFalse(snapshot_is_stack_resync(
            self.huella(self.BASE), _snap_event(nueva)))

    def test_asiento_menos_no_es_resync(self):
        nueva = self.BASE[:2]
        self.assertFalse(snapshot_is_stack_resync(
            self.huella(self.BASE), _snap_event(nueva)))


class TestResyncStacksUnion(CaminoCase):
    """La mesa unida: el snapshot de solo-stacks del héroe que
    recompró SE APLICA entre manos y la mano siguiente le da el
    turno (y el consejo) como a cualquiera."""

    SEATS = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
             (3, "compañero", "Tres")]
    ROWS = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
    HERO_OF = {"A": 3, "B": 1, "C": 2}
    SESSION_OF = {"A": "sA", "B": "sB", "C": "sC"}
    TEAM = {1, 2, 3}

    def _snap(self, screen, stacks):
        ev = snap_union(self.HERO_OF[screen], self.ROWS, self.TEAM)
        for row, st in zip(ev["seats"], stacks):
            row["stack"] = st
        return ev

    def _post(self, post, ev, screen):
        return post(ev, session=self.SESSION_OF[screen],
                    screen=screen)

    def test_recomprado_vuelve_a_jugar_y_recibe_consejo(self):
        hub, tid, get_table, get_session = self.make_hub(self.SEATS)
        post = self.poster(hub, tid)
        # Arranque: las tres pantallas abren con 100 cada uno.
        for sc in "ABC":
            self._post(post, self._snap(sc, [100.0, 100.0, 100.0]), sc)
        # Entre manos: el héroe de B (asiento 1) quebró y
        # recompró: su snapshot solo cambia stacks (el suyo a
        # 200; los demás, lo que la mano dejó). Antes de la
        # corrección caía en discrepancia y no se aplicaba
        # nunca: la sesión lo dejaba en su stack viejo (o en 0)
        # y la mano siguiente ni le daba el turno.
        _st, pl = self._post(
            post, self._snap("B", [200.0, 90.0, 110.0]), "B")
        detail = pl.get("detail") or {}
        self.assertTrue(pl.get("applied"), pl)
        self.assertTrue(detail.get("stack_resync"), detail)
        ses = get_session(get_table(tid))
        stacks = {r["seat"]: r["stack"]
                  for r in ses.snapshot()["seats"]}
        self.assertEqual(stacks[1], 200.0)
        self.assertEqual(stacks[2], 90.0)
        self.assertEqual(stacks[3], 110.0)
        # La mano siguiente lo reparte y le da su turno: botón en
        # 3, SB el asiento 1, BB el 2; actúa el 3, y el turno cae
        # en el 1 con consejo disponible para B en el payload.
        for sc in "ABC":
            self._post(post, {"type": "hand_start",
                              "hand_id": "h-r7", "button": 3,
                              "hand_kind": "normal"}, sc)
        cards = {3: HERO_BTN,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            self._post(post, {"type": "hero_cards",
                              "cards": cards[self.HERO_OF[sc]]}, sc)
        for sc in "ABC":
            self._post(post, {"type": "action", "seat": 1,
                              "action": "post", "amount": 0.5}, sc)
        for sc in "ABC":
            self._post(post, {"type": "action", "seat": 2,
                              "action": "post", "amount": 1.0}, sc)
        encontrado = None
        for sc in "ABC":
            _st, pl = self._post(
                post, {"type": "action", "seat": 3,
                       "action": "call", "amount": 1.0}, sc)
            streams = pl.get("advice_streams") or {}
            if (streams.get("B") or {}).get("available"):
                encontrado = streams["B"]
        self.assertIsNotNone(
            encontrado,
            "el recomprado no recibió consejo en su primer turno "
            "tras el resync (la pantalla muda de la ronda 7)")
        self.assertEqual(encontrado.get("seat"), 1)

    def test_resync_a_media_mano_espera_y_luego_aplica(self):
        hub, tid, get_table, get_session = self.make_hub(self.SEATS)
        post = self.poster(hub, tid)
        for sc in "ABC":
            self._post(post, self._snap(sc, [100.0, 100.0, 100.0]), sc)
        for sc in "ABC":
            self._post(post, {"type": "hand_start",
                              "hand_id": "h-r7b", "button": 3,
                              "hand_kind": "normal"}, sc)
        cards = {3: HERO_BTN,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            self._post(post, {"type": "hero_cards",
                              "cards": cards[self.HERO_OF[sc]]}, sc)
        for sc in "ABC":
            self._post(post, {"type": "action", "seat": 1,
                              "action": "post", "amount": 0.5}, sc)
        # A media mano, el snapshot de solo-stacks NO se aplica
        # (rebobinaría la mano): queda pendiente y firmado.
        _st, pl = self._post(
            post, self._snap("B", [200.0, 90.0, 110.0]), "B")
        self.assertFalse(pl.get("applied"), pl)
        self.assertTrue(pl.get("stack_resync_pending"), pl)
        ses = get_session(get_table(tid))
        stacks = {r["seat"]: r["stack"]
                  for r in ses.snapshot()["seats"]}
        self.assertEqual(stacks[1], 99.5)  # 100 - 0.5 del posteo


def _snap_torneo(yo_seat, rows, sb, bb, team=()):
    """Snapshot de torneo: rows = [(seat, name, stack)]."""
    out = []
    for seat, name, stack in rows:
        if seat == yo_seat:
            kind = "yo"
        elif seat in team:
            kind = "compañero"
        else:
            kind = "rival"
        out.append({"seat": seat, "kind": kind, "name": name,
                    "stack": stack})
    return {"type": "snapshot", "variant": "PLO5",
            "format": "torneo", "sb": sb, "big_blind": bb,
            "seats": out, "hand": None}


class TestCambioCompuestoRegla(unittest.TestCase):
    """Las facetas: un cambio compuesto por vías conocidas se
    clasifica; una mezcla con una vía desconocida, no."""

    BASE = [(1, "Uno", 100.0), (2, "Dos", 100.0), (3, "Tres", 100.0)]

    def huella(self, rows, sb=75.0, bb=150.0):
        return public_fingerprint(_snap_torneo(1, rows, sb, bb))

    def test_crecer_y_subir_de_nivel_es_compuesto(self):
        nueva = self.BASE + [(4, "Cuatro", 5000.0)]
        f = snapshot_change_facets(
            self.huella(self.BASE),
            _snap_torneo(1, nueva, 100.0, 200.0))
        self.assertIsNotNone(f)
        self.assertTrue(f["growth"])
        self.assertTrue(f["level_up"])

    def test_crecer_subir_y_stacks_es_compuesto(self):
        nueva = [(1, "Uno", 80.0), (2, "Dos", 130.0),
                 (3, "Tres", 90.0), (4, "Cuatro", 5000.0)]
        f = snapshot_change_facets(
            self.huella(self.BASE),
            _snap_torneo(1, nueva, 100.0, 200.0))
        self.assertIsNotNone(f)
        self.assertTrue(f["growth"] and f["level_up"]
                        and f["stack_resync"])

    def test_renombre_con_subida_no_es_compuesto(self):
        nueva = [(1, "Uno", 100.0), (2, "Dos", 100.0),
                 (3, "Otro", 100.0), (4, "Cuatro", 5000.0)]
        self.assertIsNone(snapshot_change_facets(
            self.huella(self.BASE),
            _snap_torneo(1, nueva, 100.0, 200.0)))

    def test_ciega_que_baja_no_es_compuesto(self):
        nueva = self.BASE + [(4, "Cuatro", 5000.0)]
        self.assertIsNone(snapshot_change_facets(
            self.huella(self.BASE),
            _snap_torneo(1, nueva, 50.0, 100.0)))

    def test_sin_cambio_no_hay_facetas(self):
        self.assertIsNone(snapshot_change_facets(
            self.huella(self.BASE),
            _snap_torneo(1, list(self.BASE), 75.0, 150.0)))


class TestEntradaCompuestaUnion(CaminoCase):
    """La entrada del torneo: el primer snapshot del entrante
    trae el elenco nuevo Y las ciegas del nivel nuevo a la vez.
    Se aplica entre manos y el entrante juega (y recibe
    consejo) desde su primera mano."""

    SEATS = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
             (3, "compañero", "Tres")]
    HERO_OF = {"A": 3, "B": 1, "C": 2, "D": 4}
    SESSION_OF = {"A": "sA", "B": "sB", "C": "sC", "D": "sD"}
    # El equipo son los tres titulares (héroe + 2 compañeros,
    # el máximo del cerebro); el entrante es un rival más de la
    # mesa — como en la mesa real del Ingeniero y como salió en
    # la corrida en vivo (sin error de compañeros).
    TEAM = {1, 2, 3}
    ROWS3 = [(1, "Uno", 100.0), (2, "Dos", 100.0),
             (3, "Tres", 100.0)]

    def _post(self, post, ev, screen):
        return post(ev, session=self.SESSION_OF[screen],
                    screen=screen)

    def _abrir(self, post):
        for sc in "ABC":
            self._post(post, _snap_torneo(
                self.HERO_OF[sc], self.ROWS3, 0.5, 1.0,
                team=self.TEAM), sc)

    def test_entrante_al_inicio_de_nivel_juega_y_recibe(self):
        hub, tid, get_table, get_session = self.make_hub(self.SEATS)
        # La configuración EN VIVO del arnés: vista de
        # compañeros APAGADA (cada pantalla se aconseja con
        # sus cartas y lo público; sin ella, con 4 pantallas
        # el estado contaría 3 compañeros conocidos y la
        # validación del cerebro —máximo héroe + 2— lo
        # rechaza todo: ese es el mundo de la prueba, no el
        # del despliegue).
        hub.set_vista_companeros(False)
        post = self.poster(hub, tid)
        self._abrir(post)
        # Entre manos sube el nivel Y entra el cuarto: su primer
        # snapshot es compuesto (crecimiento + subida + stacks).
        rows4 = [(1, "Uno", 90.0), (2, "Dos", 110.0),
                 (3, "Tres", 100.0), (4, "Cuatro", 200.0)]
        _st, pl = self._post(post, _snap_torneo(
            4, rows4, 1.0, 2.0, team=()), "D")
        detail = pl.get("detail") or {}
        self.assertTrue(pl.get("applied"), pl)
        self.assertTrue(detail.get("compound_change"), detail)
        self.assertTrue(detail.get("roster_growth"), detail)
        self.assertTrue(detail.get("level_up"), detail)
        tabla = get_table(tid)
        self.assertEqual(float(tabla["big_blind"]), 2.0)
        ses = get_session(tabla)
        seats = {r["seat"] for r in ses.snapshot()["seats"]
                 if r["kind"] != "empty"}
        self.assertIn(4, seats)
        # Su primera mano: botón en 4 (el entrante), SB el 1,
        # BB el 2, abre el 3. El entrante EXISTE en la sesión
        # canónica, se le reparte, el turno LE LLEGA, su acción
        # se aplica, y su consejo viaja en el payload en su
        # primer turno (antes de la corrección la sesión ni lo
        # sentaba: cero consejo en toda su sesión).
        for sc in "ABCD":
            self._post(post, {"type": "hand_start",
                              "hand_id": "h-r7c", "button": 4,
                              "hand_kind": "normal"}, sc)
        cards = {3: HERO_BTN,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"],
                 4: ["Ah", "Kh", "Qd", "Js", "Tc"]}
        for sc in "ABCD":
            self._post(post, {"type": "hero_cards",
                              "cards": cards[self.HERO_OF[sc]]}, sc)
        for sc in "ABCD":
            self._post(post, {"type": "action", "seat": 1,
                              "action": "post", "amount": 1.0}, sc)
        consejo_titular = None
        for sc in "ABCD":
            _st, pl = self._post(
                post, {"type": "action", "seat": 2,
                       "action": "post", "amount": 2.0}, sc)
            streams = pl.get("advice_streams") or {}
            if (streams.get("A") or {}).get("available"):
                consejo_titular = streams["A"]
        # El consejo del titular (asiento 3, pantalla A) fluye
        # en la mano del entrante: la mesa no se congeló.
        self.assertIsNotNone(consejo_titular)
        consejo_entrante = None
        for sc in "ABCD":
            _st, pl = self._post(
                post, {"type": "action", "seat": 3,
                       "action": "call", "amount": 2.0}, sc)
            streams = pl.get("advice_streams") or {}
            if (streams.get("D") or {}).get("available"):
                consejo_entrante = streams["D"]
        self.assertIsNotNone(
            consejo_entrante,
            "el entrante no recibió consejo en su primera mano "
            "(la Forma A de la ronda 7)")
        self.assertEqual(consejo_entrante.get("seat"), 4)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        # El turno cayó en el entrante: está repartido y vivo
        # en la sesión canónica (antes de la corrección la
        # sesión ni lo sentaba: el turno lo saltaba siempre).
        self.assertEqual(snap["turn_seat"], 4)
        dealt = {r["seat"] for r in snap["seats"]
                 if r["kind"] != "empty"}
        self.assertIn(4, dealt)
        # Y su acción se aplica canónicamente: iguala y el
        # turno avanza al SB (asiento 1).
        for sc in "ABCD":
            self._post(post, {"type": "action", "seat": 4,
                              "action": "call", "amount": 2.0}, sc)
        snap = ses.snapshot()
        self.assertEqual(snap["turn_seat"], 1)
        # SB 1 + BB 2 + igualadas del 3 y del 4 a 2 = 7.
        self.assertEqual(snap["pot_total"], 7.0)

    def test_compuesto_a_media_mano_espera(self):
        hub, tid, get_table, get_session = self.make_hub(self.SEATS)
        post = self.poster(hub, tid)
        self._abrir(post)
        for sc in "ABC":
            self._post(post, {"type": "hand_start",
                              "hand_id": "h-r7d", "button": 3,
                              "hand_kind": "normal"}, sc)
        cards = {3: HERO_BTN,
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            self._post(post, {"type": "hero_cards",
                              "cards": cards[self.HERO_OF[sc]]}, sc)
        for sc in "ABC":
            self._post(post, {"type": "action", "seat": 1,
                              "action": "post", "amount": 0.5}, sc)
        rows4 = [(1, "Uno", 90.0), (2, "Dos", 110.0),
                 (3, "Tres", 100.0), (4, "Cuatro", 200.0)]
        _st, pl = self._post(post, _snap_torneo(
            4, rows4, 1.0, 2.0, team=()), "D")
        self.assertFalse(pl.get("applied"), pl)
        self.assertTrue(pl.get("compound_change_pending"), pl)


class TestPistaSinRosterPropio(unittest.TestCase):
    """El traductor: su propio asiento sale «yo» en la pista de
    start_info aunque el roster nunca lo haya sembrado."""

    def _traductor(self):
        def falso_apply(device_id, event):
            return {"ok": True, "applied": True, "table": 5,
                    "letra": "A", "table_key": 101}
        return CcTranslator(device_id="prueba1",
                            apply=falso_apply, card_codec=None)

    def test_sin_roster_el_propio_asiento_es_yo(self):
        tr = self._traductor()
        tr.hero_uid = 700001
        tr.hero_seat = 1
        # El roster solo conoce a los OTROS (la anatomía real:
        # el primero en sentarse nunca recibe su propio
        # SitDownBRC y nadie lo siembra).
        tr._roster = {1: {"uid": 700002, "name": "prueba2",
                          "chips": None},
                      2: {"uid": 700003, "name": "prueba3",
                          "chips": None}}
        start_info = [{"seatid": 0, "chips": 2000},
                      {"seatid": 1, "chips": 990},
                      {"seatid": 2, "chips": 1040}]
        seats = tr._build_seats_pista(start_info)
        kinds = {s["seat"]: s["kind"] for s in seats}
        self.assertEqual(kinds[1], "yo", seats)
        self.assertEqual(kinds[2], "rival", seats)
        self.assertEqual(kinds[3], "rival", seats)
        # Y el roster queda sembrado con el uid del héroe: la
        # próxima pasada ya lo reconoce por la vía normal.
        self.assertEqual(
            (tr._roster.get(0) or {}).get("uid"), 700001)

    def test_con_roster_no_se_toca_nada(self):
        tr = self._traductor()
        tr.hero_uid = 700001
        tr.hero_seat = 1
        tr._roster = {0: {"uid": 700001, "name": "prueba1",
                          "chips": None},
                      1: {"uid": 700002, "name": "prueba2",
                          "chips": None}}
        start_info = [{"seatid": 0, "chips": 500},
                      {"seatid": 1, "chips": 700}]
        seats = tr._build_seats_pista(start_info)
        kinds = {s["seat"]: s["kind"] for s in seats}
        self.assertEqual(kinds, {1: "yo", 2: "rival"})


if __name__ == "__main__":
    unittest.main()
