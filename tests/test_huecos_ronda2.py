"""Regresiones de la ronda 2 de huecos de la integración CC
(2026-12-05; ciclo autorizado por el Ingeniero Hugo Ortsac el
2026-12-04: error que salga se corrige y se re-prueba).

Hueco 1 — la Falla 2 clásica a 1 pantalla seguía viva (sonda
``sonda_hero_cards_tardias`` de la batería): las cartas del
héroe llegan DESPUÉS de su primera acción; la acción queda
diferida en su slot de unión y, al aterrizar las cartas, el
slot se drena. La costura: ``_union_apply_slot_version`` marca
la huella del slot ANTES de aplicar (para que el barrido
anidado no lo resuelva dos veces) y la puerta de ``advice()``
saltaba los slots ya marcados — así que un lector concurrente
(el empuje del servidor no toma el candado del hub) podía
calcular el consejo en la ventana entre «huella marcada» y
«acción reflejada en la sesión»: con las cartas ya puestas y
el turno aún abierto salía el veredicto del estado PRE-acción
(un FOLD preflop) que aterrizaba sobre el turno del flop.
Correcciones: el slot «aplicando» cuenta como pendiente para
la puerta del consejo de SU asiento (feed_core), y en la ruta
de envío el consejo se valida contra la firma del estado
VIGENTE y un FOLD con to_call vigente ≤ 0 no sale jamás
(feed_server).

Hueco 2 — residuo del hallazgo A a 3 pantallas
(``reg_ases_preflop_jugador3``): el primer consejo salía
``CALL 0.14`` cuando igualar costaba ``0.49``: calculado sobre
el estado canónico previo a la subida, con el voto aún en
aplicación. Corrección: en ``_cc_send_advice`` la firma del
consejo se compara con la firma reconstruida del estado
VIGENTE (la foto anotada del último evento aplicado); si el
estado material cambió desde el cálculo, el consejo no sale
— el fresco lo trae el siguiente evento o el empuje.

La lógica de decisión (equity, políticas) no se toca.
"""

import io
import sys
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_camino_consejo import CaminoCase, snap_union, HERO_BTN  # noqa: E402

import feed_server  # noqa: E402


# ---------------------------------------------------------------------
# Hueco 1, lado del hub: la costura del drenaje
# ---------------------------------------------------------------------

class TestCosturaDelDrenaje(CaminoCase):
    """Durante la aplicación canónica de la acción diferida
    del héroe (el drenaje al llegar sus cartas), ningún lector
    puede obtener el consejo de ese turno: la acción aún no se
    refleja en la sesión y el consejo saldría del estado
    previo (el FOLD rancio de la sonda)."""

    def test_consejo_bloqueado_mientras_se_aplica_la_accion(self):
        seats = [(1, "rival", "SB"), (2, "rival", "BB"),
                 (3, "yo", "Heroe")]
        hub, tid, get_table, get_session = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "SB"), (2, "BB"), (3, "Heroe")]

        def upost(ev, expect=200):
            return post(ev, session="sA", screen="A", expect=expect)

        upost(snap_union(3, rows, set()))
        upost({"type": "hand_start", "hand_id": "h-r2",
               "button": 3, "hand_kind": "normal"})
        upost({"type": "action", "seat": 1, "action": "post",
               "amount": 0.5})
        upost({"type": "action", "seat": 2, "action": "post",
               "amount": 1.0})
        # La acción del héroe sin cartas: slot diferido.
        _st, pl = upost({"type": "action", "seat": 3,
                         "action": "call", "amount": 1.0})
        self.assertTrue(pl.get("union_pending"), pl)

        # Espía: cuando la acción del héroe se esté aplicando
        # canónicamente (el drenaje), un lector concurrente
        # pregunta por el consejo EN ESE INSTANTE.
        en_vuelo = []
        original = hub._apply_canonical

        def espia(table_id, feed, event):
            if event.get("type") == "action" \
                    and event.get("seat") == 3:
                en_vuelo.append(hub.advice(tid))
            return original(table_id, feed, event)

        hub._apply_canonical = espia
        try:
            upost({"type": "hero_cards", "cards": HERO_BTN})
        finally:
            hub._apply_canonical = original

        self.assertTrue(en_vuelo,
                        "el drenaje no aplicó la acción del héroe")
        for adv in en_vuelo:
            self.assertFalse(
                adv.get("available"),
                "durante la aplicación de su propia acción el "
                f"consejo del héroe salió igual: {adv}")
        # El estado quedó curado: la acción entró y el turno
        # avanzó a la SB.
        ses = get_session(get_table(tid))
        snap = ses.snapshot()
        self.assertEqual(snap["pot_total"], 2.5)
        self.assertEqual(snap["turn_seat"], 1)
        # Y el consejo del flop, cuando llega su turno, es uno
        # solo y nunca un FOLD gratis.
        post({"type": "action", "seat": 1, "action": "call",
              "amount": 0.5}, session="sA", screen="A")
        post({"type": "action", "seat": 2, "action": "check"},
             session="sA", screen="A")
        post({"type": "board", "street": "flop",
              "cards": ["2c", "7d", "Jh"]},
             session="sA", screen="A")
        post({"type": "action", "seat": 1, "action": "check"},
             session="sA", screen="A")
        post({"type": "action", "seat": 2, "action": "check"},
             session="sA", screen="A")
        adv = hub.advice(tid)
        self.assertTrue(adv.get("available"), adv)
        dec = adv.get("decision") or {}
        if dec.get("action") == "FOLD":
            self.assertGreater(
                float(ses.legal_limits(3)["to_call"]), 0)


# ---------------------------------------------------------------------
# Huecos 1 y 2, lado del servidor: la validación al enviar
# ---------------------------------------------------------------------

class FakeBridge:
    def __init__(self):
        self.sent = []

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class FakePanel:
    def __init__(self, mapping):
        self.mapping = mapping

    def assignment_for_letter(self, table_id, letra):
        usuario = self.mapping.get((int(table_id), str(letra)))
        if usuario is None:
            return None
        return {"usuario": usuario, "letra": letra}


def _photo(to_call, *, seat_heroe=4, acciones=3, pot=28.0,
           hand_number=9, current_bet=None):
    seats = []
    for s in (1, 2, 3, 4):
        seats.append({
            "seat": s,
            "folded": False,
            "to_call": to_call if s == seat_heroe else 0.0,
            "street_bet": 0.0,
            "stack": 100.0,
        })
    return {"hand": {
        "hand_number": hand_number,
        "hand_active": True,
        "street": "preflop",
        "pot_total": pot,
        "current_bet": to_call if current_bet is None
        else current_bet,
        "boards": [],
        "action_log": [{"seat": 2}] * acciones,
        "seats": seats,
    }}


class _BaseEnvio(unittest.TestCase):
    def setUp(self):
        self._guardados = {}
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE", "_ULTIMO_CONSEJO",
                       "_TURNOS_ENVIADOS"):
            d = getattr(feed_server, nombre)
            self._guardados[nombre] = dict(d)
            d.clear()
        self._en_curso_guardado = set(feed_server._ENVIOS_EN_CURSO)
        feed_server._ENVIOS_EN_CURSO.clear()
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1"})

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre)
            d.clear()
            d.update(valor)
        feed_server._ENVIOS_EN_CURSO.clear()
        feed_server._ENVIOS_EN_CURSO.update(
            self._en_curso_guardado)


class TestFirmaVigenteAlEnviar(_BaseEnvio):
    """El consejo calculado sobre un estado que ya cambió no
    sale; el calculado sobre el estado vigente sí, con su
    monto exacto."""

    def test_ases_monto_viejo_no_sale_y_el_exacto_si(self):
        # Hallazgo A en sus números de tráfico: el consejo se
        # calculó cuando igualar costaba 14 (la ciega grande,
        # antes de la subida); para cuando va a salir, igualar
        # cuesta 49. El CALL con el monto de 14 NO sale.
        advice_viejo = {"available": True, "seat": 4,
                        "street": "preflop",
                        "decision": {"action": "CALL",
                                     "amount": 14.0}}
        foto_previa = _photo(14.0, acciones=3, pot=28.0)
        firma_vieja = feed_server._firma_consejo(advice_viejo,
                                                 foto_previa)
        foto_vigente = _photo(49.0, acciones=4, pot=63.0)
        feed_server._anotar_foto_envio(2, foto_vigente)
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", advice_viejo,
                                        firma=firma_vieja)
        self.assertEqual(self.bridge.sent, [])
        self.assertIn("el estado cambió", buf.getvalue())
        # El consejo fresco, calculado sobre el estado vigente,
        # sale con el monto EXACTO.
        advice_fresco = {"available": True, "seat": 4,
                         "street": "preflop",
                         "decision": {"action": "CALL",
                                      "amount": 49.0}}
        firma_fresca = feed_server._firma_consejo(advice_fresco,
                                                  foto_vigente)
        feed_server._cc_send_advice(2, "A", advice_fresco,
                                    firma=firma_fresca)
        self.assertEqual(len(self.bridge.sent), 1)
        self.assertEqual(
            float(self.bridge.sent[0][1].get("amount")), 49.0)

    def test_fold_del_estado_previo_no_sale(self):
        # La sonda de cartas tardías en la ruta de envío: el
        # FOLD se calculó sobre el estado preflop (to_call 5,
        # sin la acción del héroe); al ir a salir, la acción ya
        # entró y el to_call vigente del héroe es 0.
        advice_fold = {"available": True, "seat": 4,
                       "street": "preflop",
                       "decision": {"action": "FOLD",
                                    "amount": 0.0}}
        foto_previa = _photo(5.0, acciones=2, pot=15.0)
        firma = feed_server._firma_consejo(advice_fold,
                                           foto_previa)
        foto_vigente = _photo(0.0, acciones=3, pot=20.0,
                              current_bet=5.0)
        feed_server._anotar_foto_envio(2, foto_vigente)
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", advice_fold,
                                        firma=firma)
        self.assertEqual(self.bridge.sent, [])

    def test_fold_con_to_call_vigente_cero_sale_como_check(self):
        # ACTUALIZADO 2026-12-08 (regla de oro: nunca un turno
        # sin decisión). La versión de la ronda 2 frenaba el
        # FOLD gratis y no salía NADA — en vivo (mesa 26,
        # 19:40:49 UTC) eso dejó el turno MUDO y el jugador
        # picó a mano. La guarda se mantiene (un FOLD jamás
        # sale como FOLD con to_call ≤ 0) pero ahora la puerta
        # CONVIERTE: sale el CHECK que la propia guarda
        # nombraba. Aunque la firma coincida (el consejo se
        # calculó ya con to_call 0), lo que sale es CHECK.
        advice_fold = {"available": True, "seat": 4,
                       "street": "flop",
                       "decision": {"action": "FOLD",
                                    "amount": 0.0}}
        foto = _photo(0.0, acciones=5, pot=20.0, current_bet=0.0)
        foto["hand"]["street"] = "flop"
        firma = feed_server._firma_consejo(advice_fold, foto)
        feed_server._anotar_foto_envio(2, foto)
        buf = io.StringIO()
        with redirect_stdout(buf):
            feed_server._cc_send_advice(2, "A", advice_fold,
                                        firma=firma)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        _dev, decision = self.bridge.sent[0]
        self.assertEqual(decision["action"], "CHECK")
        self.assertEqual(decision["amount"], 0.0)
        self.assertIn("to_call", buf.getvalue())

    def test_consejo_vigente_no_se_bloquea(self):
        # Sin falso positivo: firma y estado vigentes coinciden
        # → el consejo sale una vez.
        advice = {"available": True, "seat": 4,
                  "street": "preflop",
                  "decision": {"action": "CALL", "amount": 49.0}}
        foto = _photo(49.0, acciones=4, pot=63.0)
        firma = feed_server._firma_consejo(advice, foto)
        feed_server._anotar_foto_envio(2, foto)
        feed_server._cc_send_advice(2, "A", advice, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1)


class PuenteLento:
    """Puente falso cuyo envío se queda «en curso» hasta que la
    prueba lo libera: reproduce la ventana en la que el camino
    del evento y el empuje mandaban el mismo consejo a la vez."""

    def __init__(self):
        self.sent = []
        self.liberar = threading.Event()
        self.entro = threading.Event()

    def send_decision(self, device_id, decision, *, delay_ms=None,
                      subtype=0):
        self.entro.set()
        self.liberar.wait(timeout=5)
        self.sent.append((device_id, decision))
        return True

    def is_connected(self, device_id):
        return True


class TestDuplicadoConcurrente(_BaseEnvio):
    """Dos hilos con la MISMA firma a la vez (el evento y el
    empuje): un solo envío — el segundo se frena por la reserva
    en curso, no llega ni al socket."""

    def test_dos_hilos_misma_firma_un_solo_envio(self):
        advice = {"available": True, "seat": 4,
                  "street": "preflop",
                  "decision": {"action": "CALL", "amount": 49.0}}
        foto = _photo(49.0, acciones=4, pot=63.0)
        firma = feed_server._firma_consejo(advice, foto)
        feed_server._anotar_foto_envio(2, foto)
        lento = PuenteLento()
        feed_server._CC = lento
        hilo_a = threading.Thread(
            target=feed_server._cc_send_advice,
            args=(2, "A", advice), kwargs={"firma": firma})
        hilo_a.start()
        # A ya reservó la firma y está dentro del envío.
        self.assertTrue(lento.entro.wait(timeout=5))
        salida_b = io.StringIO()
        with redirect_stdout(salida_b):
            # B vuelve SIN enviar: la reserva lo frena.
            feed_server._cc_send_advice(2, "A", advice,
                                        firma=firma)
        self.assertIn("está enviando", salida_b.getvalue())
        lento.liberar.set()
        hilo_a.join(timeout=5)
        self.assertEqual(len(lento.sent), 1)
        # Y la reserva quedó liberada tras el envío registrado.
        self.assertEqual(feed_server._ENVIOS_EN_CURSO, set())


if __name__ == "__main__":
    unittest.main()
