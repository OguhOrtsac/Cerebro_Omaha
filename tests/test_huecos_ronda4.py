"""Ronda 4 (2026-12-05): los dos hallazgos que el hallazgo B
tenía enmascarados (informe de la ronda 3, §5.3).

(α) SUBIDA_ILEGAL SOBRE UNA SUBIDA LEGAL — el estado canónico
    validaba contra un bote al que le faltaba UNA acción ya
    reportada. Mecanismo reproducido en determinista (esta
    misma batería, sin la corrección):

    1. El call del héroe queda DIFERIDO en su slot (sus cartas
       aún no llegan: CARTAS_HEROE_AUSENTES) — el estado
       canónico va legítimamente una acción atrás, con el
       turno en el héroe.
    2. El dato SIGUIENTE (el fold de la SB) se resolvía y se
       aplicaba por resincronización de turno SALTÁNDOSE el
       call diferido; cada reintento del slot diferido desde
       el barrido de anteriores volvía a ejecutar el prólogo
       de resync de ``_ev_action`` — ``set_turn`` al asiento
       del héroe ANTES de que la puerta de cartas rechazara —
       y dejaba el turno «devuelto» al héroe (la forma de la
       falla 6 actuando a través del barrido).
    3. La subida de la BB (máximo pot-limit LEGAL contando el
       call: bote 8.5, por igualar 2.5, subir a 14.5) se
       validaba entonces contra el bote SIN el call (5.0):
       con el turno «natural» moría SUBIDA_ILEGAL (tope 11.0)
       y la acción se perdía — la forma del registro vivo de
       datos 2 («bote 77.00, por igualar 35.00», subida a
       203.00 rechazada) —; con el turno recién «devuelto»
       entraba por resync y se aplicaba con force fuera de
       orden, y al drenar el call su rama de resync fijaba la
       apuesta vigente en 3.5: la apuesta RETROCEDÍA de 14.5
       a 3.5 y la mano quedaba corrupta.

    Corrección (el orden manda, en la capa de aplicación de
    la unión — la validación pot-limit no se toca): ningún
    dato público se aplica mientras un dato ANTERIOR de la
    misma mano siga sin aplicar. La guarda vive en
    ``_union_bloqueado_por_anterior`` y se aplica en el voto
    (``_union_public``), en el barrido de vencidos
    (``resolver_slots_vencidos`` frena la cadena de la mano
    en el primer slot que no se aplica) y en el drenaje de
    acciones del héroe. Con la cadena frenada, la subida se
    valida cuando el call ya aterrizó: bote completo, tope
    exacto, se aplica sin resync.

(β) CARTAS FUSIONADAS QUE SOBREVIVEN A UN CIERRE_FORZADO —
    la limpieza de las cartas fusionadas de la unión vivía
    SOLO en la contabilidad del slot aplicado
    (``_union_despues_de_aplicar``: al aplicar un hand_end o
    un hand_start). El cierre FORZADO nace dentro del
    receptor (``_force_close_hand``) y hay caminos que lo
    ejecutan SIN que esa contabilidad corra — el probado
    aquí: el hand_start de la mano nueva cierra la atascada
    y su aplicación FALLA después (botón inválido), así que
    el slot nunca «se aplicó» y la limpieza nunca corrió.
    Las cartas (y los slots sin aplicar) de la mano muerta
    sobrevivían y, con el hand_id REUTILIZADO entre visitas
    a la misma sala, la mano siguiente heredaba el conflicto
    y su hero_cards moría con CARTAS_YA_DECLARADAS (la forma
    del registro vivo de datos 2, 2026-12-05 10:42:05).
    Corrección: el propio ``_force_close_hand`` limpia las
    cartas fusionadas y los slots sin aplicar de la mano
    cerrada (sin tocar el slot cuya aplicación está en
    curso, que es el que trajo el cierre): el cierre limpia
    por sí mismo, no por la contabilidad de otro.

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

from test_camino_consejo import CaminoCase, snap_union  # noqa: E402

ACES = ["As", "Ad", "Kc", "Qd", "Jh"]
CARTAS_B = ["2s", "3d", "5h", "6c", "8d"]
CARTAS_C = ["7s", "8h", "Td", "Jc", "9s"]
OTRAS = ["Ks", "Kh", "Qc", "Jd", "Ts"]


class AlfaCase(CaminoCase):
    """La mesa del hallazgo (α): 4 asientos, 3 pantallas; el
    héroe (BTN, pantalla A) es el primario y sus cartas son
    las que llegan tarde."""

    def armar_hasta_call_diferido(self):
        seats = [(1, "compañero", "SB"), (2, "compañero", "BB"),
                 (3, "rival", "CO"), (4, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "SB"), (2, "BB"), (3, "CO"), (4, "Heroe")]
        hero_of = {"A": 4, "B": 1, "C": 2}
        session_of = {"A": "sA", "B": "sB", "C": "sC"}
        team = {1, 2, 3, 4}

        def upost(ev, screen, expect=200):
            return post(ev, session=session_of[screen],
                        screen=screen, expect=expect)

        for sc in "ABC":
            upost(snap_union(hero_of[sc], rows, team), sc)
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-alfa",
                   "button": 4, "hand_kind": "normal"}, sc)
        # Las cartas de B y C llegan; las del héroe, NO: es la
        # condición que difiere su call.
        upost({"type": "hero_cards", "cards": CARTAS_B}, "B")
        upost({"type": "hero_cards", "cards": CARTAS_C}, "C")
        for sc in "ABC":
            upost({"type": "action", "seat": 1, "action": "post",
                   "amount": 0.5}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 2, "action": "post",
                   "amount": 1.0}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 3, "action": "raise",
                   "amount": 3.5}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 4, "action": "call",
                   "amount": 3.5}, sc)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["pot_total"], 5.0)
        self.assertEqual(snap["turn_seat"], 4)
        return hub, tid, get_table, get_session, upost


class TestOrdenTrasCallDiferido(AlfaCase):
    """(α) por el camino del voto: fold y subida quedan
    pendientes tras el call diferido y la cadena se aplica
    EN ORDEN cuando las cartas aterrizan."""

    def test_fold_y_subida_esperan_al_call_diferido(self):
        hub, tid, get_table, get_session, upost = \
            self.armar_hasta_call_diferido()
        # El fold de la SB: llega a mayoría, pero NO se aplica
        # (el call anterior sigue diferido): queda pendiente,
        # sin error y sin saltar por encima.
        for sc in "ABC":
            _st, pl = upost({"type": "action", "seat": 1,
                             "action": "fold"}, sc)
        self.assertTrue(pl.get("union_pending"), pl)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["pot_total"], 5.0)
        self.assertEqual(snap["turn_seat"], 4)
        self.assertFalse([s for s in snap["seats"]
                          if s["seat"] == 1 and s["folded"]])
        # La subida de la BB al máximo pot-limit legal contando
        # el call (bote 8.5, por igualar 2.5 -> 14.5): tampoco
        # se aplica ni se rechaza SUBIDA_ILEGAL — espera.
        for sc in "ABC":
            _st, pl = upost({"type": "action", "seat": 2,
                             "action": "raise", "amount": 14.5},
                            sc)
            self.assertNotEqual(
                (pl.get("error") or {}).get("code"),
                "SUBIDA_ILEGAL", pl)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["pot_total"], 5.0)
        self.assertAlmostEqual(snap["current_bet"], 3.5)
        # Aterrizan las cartas del héroe: el call se drena. El
        # dato siguiente (fold del CO) hace avanzar la cadena:
        # fold de la SB y subida de la BB se aplican EN ORDEN,
        # la subida validada contra el bote completo (8.5):
        # entra exacta, sin resync.
        upost({"type": "hero_cards", "cards": ACES}, "A")
        for sc in "ABC":
            upost({"type": "action", "seat": 3,
                   "action": "fold"}, sc)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["current_bet"], 14.5)
        self.assertAlmostEqual(snap["pot_total"], 22.0)
        orden = [(a["seat"], a["action"]) for a in ses.action_log]
        self.assertEqual(orden[:6],
                         [(1, "post"), (2, "post"), (3, "raise"),
                          (4, "call"), (1, "fold"), (2, "raise")],
                         orden)
        union = hub._feed(tid).union
        self.assertFalse(
            [a for a in union.alarms
             if "SUBIDA_ILEGAL" in str(a)], union.alarms)
        # Y el segundo turno del héroe existe: hay consejo.
        adv = hub.advice(tid)
        self.assertTrue(adv.get("available"), adv)


class TestOrdenEnElBarrido(AlfaCase):
    """(α) por el camino del vencimiento: con los datos
    posteriores votados por UNA sola pantalla (sin mayoría),
    el barrido de vencidos frena la cadena de la mano en el
    call diferido — no resuelve ni el fold ni la subida
    contra el estado incompleto."""

    def test_barrido_frena_en_el_slot_diferido(self):
        hub, tid, get_table, get_session, upost = \
            self.armar_hasta_call_diferido()
        # Solo la pantalla A reporta el fold y la subida: los
        # slots quedan pendientes con un voto (nadie los
        # resuelve al votar).
        upost({"type": "action", "seat": 1, "action": "fold"},
              "A")
        upost({"type": "action", "seat": 2, "action": "raise",
               "amount": 14.5}, "A")
        union = hub._feed(tid).union
        for slot in union.slots.values():
            slot.created_at -= 10.0
        hub.resolver_slots_vencidos(tid)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["pot_total"], 5.0,
                               "el barrido aplicó datos por "
                               "encima del call diferido")
        self.assertAlmostEqual(snap["current_bet"], 3.5)
        pendientes = [s for s in union.slots.values()
                      if s.applied_fingerprint is None]
        self.assertEqual(len(pendientes), 3,
                         "call diferido, fold y subida deben "
                         "seguir pendientes tras el barrido")
        self.assertFalse(
            [a for a in union.alarms
             if a.get("kind") == "union_slot_descartado"],
            union.alarms)
        # Llegan las cartas: el call se drena; un nuevo barrido
        # (con los slots otra vez vencidos) completa la cadena
        # en orden y la subida entra con el bote completo.
        upost({"type": "hero_cards", "cards": ACES}, "A")
        for slot in union.slots.values():
            slot.created_at -= 10.0
        hub.resolver_slots_vencidos(tid)
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertAlmostEqual(snap["current_bet"], 14.5)
        self.assertAlmostEqual(snap["pot_total"], 22.0)
        orden = [(a["seat"], a["action"]) for a in ses.action_log]
        self.assertEqual(orden[:6],
                         [(1, "post"), (2, "post"), (3, "raise"),
                          (4, "call"), (1, "fold"), (2, "raise")],
                         orden)


class TestCierreForzadoUnion(CaminoCase):
    """(β): el cierre forzado limpia las cartas fusionadas y
    los slots sin aplicar de la mano cerrada; el hand_id
    reutilizado no arrastra nada de la mano muerta."""

    def _hub_una_pantalla(self):
        seats = [(1, "rival", "SB"), (2, "rival", "BB"),
                 (3, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "SB"), (2, "BB"), (3, "Heroe")]

        def upost(ev, expect=200):
            return post(ev, session="sA", screen="A",
                        expect=expect)

        upost(snap_union(3, rows, set()))
        return hub, tid, upost

    def _snapshot_mano(self, conocidas):
        """El snapshot de una visita que entra a la sala con la
        mano «h-beta» recién abierta (posteos puestos, turno
        del héroe): la parte pública es LA MISMA en las dos
        visitas (mismo hand_id reutilizado, mismo botón, mismos
        stacks); lo único que cambia es qué cartas declara."""
        return {
            "type": "snapshot", "variant": "PLO5",
            "big_blind": 1.0,
            "seats": [
                {"seat": 1, "kind": "rival", "name": "SB",
                 "stack": 100.0},
                {"seat": 2, "kind": "rival", "name": "BB",
                 "stack": 100.0},
                {"seat": 3, "kind": "yo", "name": "Heroe",
                 "stack": 100.0}],
            "hand": {
                "hand_id": "h-beta", "button": 3,
                "hand_kind": "normal", "street": "preflop",
                "board": [],
                "known_cards": conocidas,
                "seats_state": [
                    {"seat": 1, "stack": 99.5, "street_bet": 0.5,
                     "hand_bet": 0.5, "folded": False},
                    {"seat": 2, "stack": 99.0, "street_bet": 1.0,
                     "hand_bet": 1.0, "folded": False},
                    {"seat": 3, "stack": 100.0, "street_bet": 0.0,
                     "hand_bet": 0.0, "folded": False}],
                "pot_carried": 0.0, "current_bet": 1.0,
                "turn_seat": 3}}

    def test_cartas_fusionadas_no_sobreviven_al_cierre_forzado(
            self):
        seats = [(1, "rival", "SB"), (2, "rival", "BB"),
                 (3, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)

        def upost(ev, expect=200):
            return post(ev, session="sA", screen="A",
                        expect=expect)

        # Visita 1: el snapshot abre la mano con las cartas
        # del héroe declaradas — quedan fusionadas en la unión.
        upost(self._snapshot_mano({"3": ACES}))
        union = hub._feed(tid).union
        self.assertEqual(union.merged_cards.get(3), ACES)
        self.assertEqual(hub._feed(tid).hero_cards, ACES)
        # Cierre FORZADO por el camino que NO limpia: llega el
        # hand_start de otra mano con la anterior atascada —
        # el receptor la cierra a la fuerza — y la aplicación
        # del hand_start FALLA DESPUÉS (botón fuera de rango).
        # La contabilidad del slot que limpia las fusionadas
        # al aplicar un hand_start/hand_end nunca corre (la
        # aplicación no aterrizó): si el propio cierre no
        # limpia, las cartas de la mano muerta sobreviven.
        st, pl = upost({"type": "hand_start",
                        "hand_id": "h-otra", "button": 99,
                        "hand_kind": "normal"}, expect=None)
        self.assertEqual(st, 400, pl)
        self.assertEqual(
            (pl.get("error") or {}).get("code"),
            "ASIENTO_INVALIDO", pl)
        self.assertIsNone(hub._feed(tid).hand_id)
        self.assertTrue(
            any(n.get("kind") == "mano_cerrada_a_la_fuerza"
                for n in hub._feed(tid).log))
        self.assertEqual(union.merged_cards, {},
                         "las cartas fusionadas de la mano "
                         "cerrada a la fuerza deben limpiarse "
                         "en el propio cierre")
        # Visita 2 (la forma del registro vivo): el snapshot
        # reabre la mano con el MISMO hand_id y la misma parte
        # pública, pero SIN declarar cartas — llegan en el
        # evento siguiente. Sin la corrección, la reapertura
        # arrastraba las cartas fusionadas de la mano muerta
        # (la parte pública coincide, así que el snapshot se
        # aplica y su bloque de mano hereda la fusión vieja) y
        # el hero_cards moría con CARTAS_YA_DECLARADAS. (El
        # hand_start rechazado no consumió su seq: el snapshot
        # repite el número, como manda el contrato.)
        post(self._snapshot_mano({}), session="sA", screen="A",
             seq_repeat=True)
        self.assertEqual(hub._feed(tid).hand_id, "h-beta")
        self.assertEqual(hub._feed(tid).hero_cards, [],
                         "la mano reabierta no debe heredar "
                         "las cartas de la mano muerta")
        _st, pl = upost({"type": "hero_cards", "cards": OTRAS},
                        expect=None)
        self.assertNotEqual(
            (pl.get("error") or {}).get("code"),
            "CARTAS_YA_DECLARADAS", pl)
        self.assertEqual(hub._feed(tid).hero_cards, OTRAS)

    def test_slots_sin_aplicar_no_sobreviven_al_cierre_forzado(
            self):
        hub, tid, upost = self._hub_una_pantalla()
        upost({"type": "hand_start", "hand_id": "h-beta2",
               "button": 3, "hand_kind": "normal"})
        # Una acción del héroe SIN cartas: su slot queda
        # DIFERIDO (sin aplicar) en el registro de la unión.
        upost({"type": "action", "seat": 1, "action": "post",
               "amount": 0.5})
        upost({"type": "action", "seat": 2, "action": "post",
               "amount": 1.0})
        upost({"type": "action", "seat": 3, "action": "call",
               "amount": 1.0})
        union = hub._feed(tid).union
        zombis = [s for s in union.slots.values()
                  if s.hand_id == "h-beta2"
                  and s.applied_fingerprint is None]
        self.assertEqual(len(zombis), 1, union.status())
        self.assertTrue(zombis[0].diferido_sin_cartas)
        # La mano quedó atascada (su call nunca aterrizó) y
        # llega el hand_start de la mano NUEVA: al aplicarse,
        # el receptor cierra la anterior A LA FUERZA. El slot
        # zombi de la mano muerta se va con ella (si
        # sobreviviera y el hand_id se reutilizara, frenaría
        # la cadena de la mano siguiente para siempre).
        _st, pl = upost({"type": "hand_start",
                         "hand_id": "h-beta3", "button": 3,
                         "hand_kind": "normal"})
        self.assertTrue(pl.get("applied"), pl)
        feed = hub._feed(tid)
        self.assertEqual(feed.hand_id, "h-beta3")
        self.assertTrue(
            any(n.get("kind") == "mano_cerrada_a_la_fuerza"
                for n in feed.log), list(feed.log)[-3:])
        self.assertEqual(
            [s for s in union.slots.values()
             if s.hand_id == "h-beta2"
             and s.applied_fingerprint is None], [])
        # Y la mano nueva fluye: sus cartas se aceptan y su
        # primer dato público se aplica.
        upost({"type": "hero_cards", "cards": OTRAS})
        _st, pl = upost({"type": "action", "seat": 1,
                         "action": "post", "amount": 0.5})
        self.assertTrue(pl.get("applied"), pl)


if __name__ == "__main__":
    unittest.main()
