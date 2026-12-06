"""Regresión permanente de las 11 fallas de la caja
(post-despliegue del PR #38, 2026-12-06).

La causa raíz: las guardas de envío juzgan contra la «foto
viva» (``_foto_viva_envio``), que salía de ``_photo`` →
``_get_session`` — y ``_get_session`` CREA la sesión sobre la
marcha. Una sesión recién nacida trae ``hand_number=1`` y
``hand_active=True`` sin que nadie haya jugado: si la mesa
existe en el almacén (en la caja siempre: son las mesas
declaradas del equipo), todo consejo se juzgaba contra esa
mano fantasma nº 1 — el CALL salía «corregido» a CHECK, los
envíos morían como «consejo rancio» y la guarda del FOLD
callaba con el asiento vacío. En el árbol de desarrollo el
almacén está vacío y la foto viva salía None: la suite pasaba
en local y fallaba 11 pruebas en la caja, siempre.

El arreglo: sin sesión nacida del tráfico no hay foto viva
(``_foto_viva_envio`` devuelve None y las guardas caen a la
foto anotada). Estas pruebas siembran el almacén EXACTO de la
caja — mesas 1/2/3 declaradas, asiento 1 «yo», 2/3/5 rivales,
4 y 6 vacíos — y verifican que la ruta de envío sigue
mandando el consejo correcto. Si alguien vuelve a dejar que
una lectura fabrique la foto viva, esto se pone en rojo
también en el árbol de desarrollo.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

import feed_server  # noqa: E402
from plo6_engine.tables import TableStore  # noqa: E402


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

    def assignment_for_device_on(self, device, table_id):
        return None


def _sembrar_almacen_caja(path):
    """El almacén de la caja: mesas 1/2/3 declaradas como las
    del equipo (asiento 1 «yo», 2/3/5 rivales, 4 y 6 vacíos)."""
    store = TableStore(str(path))
    try:
        for n in (1, 2, 3):
            store.create_table(f"Mesa {n}", "PLO5", big_blind=1.0)
            store.seat_player(n, 1, "yo", "Hero")
            store.seat_player(n, 2, "rival", "Rival2")
            store.seat_player(n, 3, "rival", "Rival3")
            store.seat_player(n, 5, "rival", "Rival5")
    finally:
        store.close()


def _foto_ficcion(hand_number=7, to_call=5.0):
    seats = []
    for s in (1, 2, 3):
        seats.append({
            "seat": s,
            "folded": False,
            "to_call": to_call if s == 1 else 0.0,
            "street_bet": 0.0,
            "stack": 100.0,
        })
    return {"hand": {
        "hand_number": hand_number,
        "hand_active": True,
        "street": "preflop",
        "pot_total": 15.0,
        "current_bet": to_call,
        "boards": [],
        "action_log": [{"seat": 2}],
        "seats": seats,
    }}


class _BaseAlmacenCaja(unittest.TestCase):
    """Siembra el almacén de la caja en un temporal y aísla
    los registros en memoria del envío y de sesiones."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "tables.sqlite"
        _sembrar_almacen_caja(self.db_path)
        self._env = mock.patch.dict(
            os.environ, {"PLO6_TABLES_DB": str(self.db_path)})
        self._env.start()
        self._guardados = {}
        for nombre in ("_CONSEJOS_ENVIADOS",
                       "_ULTIMO_CONSEJO_PANTALLA", "_FOTO_ENVIO",
                       "_RESYNC_PENDIENTE", "_ULTIMO_CONSEJO"):
            d = getattr(feed_server, nombre)
            self._guardados[nombre] = dict(d)
            d.clear()
        self._sesion_previa = feed_server._SESSIONS.get(2)
        feed_server._reset_session(2)
        self._old_cc = feed_server._CC
        self._old_panel = feed_server._PANEL
        self.bridge = FakeBridge()
        feed_server._CC = self.bridge
        feed_server._PANEL = FakePanel({(2, "A"): "jugador1"})

    def tearDown(self):
        feed_server._CC = self._old_cc
        feed_server._PANEL = self._old_panel
        feed_server._reset_session(2)
        if self._sesion_previa is not None:
            feed_server._SESSIONS[2] = self._sesion_previa
        for nombre, valor in self._guardados.items():
            d = getattr(feed_server, nombre)
            d.clear()
            d.update(valor)
        self._env.stop()
        self._tmp.cleanup()


class TestFotoVivaSinSesion(_BaseAlmacenCaja):
    def test_sin_sesion_del_trafico_no_hay_foto_viva(self):
        # La mesa 2 EXISTE en el almacén sembrado (como en la
        # caja), pero nadie ha jugado en este proceso: la foto
        # viva NO puede nacer de la lectura.
        self.assertIsNone(feed_server._foto_viva_envio(2))
        # Y la mirada no creó la sesión de rebote.
        self.assertNotIn(2, feed_server._SESSIONS)

    def test_con_sesion_del_trafico_la_foto_viva_existe(self):
        # Cuando el tráfico sí creó la sesión (el camino de
        # eventos la crea vía _get_session), la foto viva se
        # lee como siempre: el arreglo no apaga la ronda 6.
        table = feed_server._get_table(2)
        self.assertIsNotNone(table)
        feed_server._get_session(table)
        self.assertIsNotNone(feed_server._foto_viva_envio(2))

    def test_el_call_sale_call_con_el_almacen_de_la_caja(self):
        # Familia A de las 11: sin firma, la puerta de
        # legalidad al envío «corregía» el CALL a CHECK contra
        # el to_call 0 de la mano fantasma.
        advice = {"available": True, "seat": 1,
                  "street": "preflop",
                  "decision": {"action": "CALL", "amount": 20.0}}
        feed_server._cc_send_advice(2, "A", advice)
        self.assertEqual(
            self.bridge.sent,
            [("jugador1", {"action": "CALL", "amount": 20.0})])

    def test_con_firma_se_envia_una_sola_vez(self):
        # Familia B de las 11: con firma, la guarda de mano
        # mataba el envío como «rancio» (fantasma 1 ≠ ficción
        # 7) antes de cualquier otra guarda.
        advice = {"available": True, "seat": 1,
                  "street": "preflop",
                  "decision": {"action": "CALL", "amount": 5.0}}
        photo = _foto_ficcion()
        firma = feed_server._firma_consejo(advice, photo)
        self.assertIsNotNone(firma)
        feed_server._anotar_foto_envio(2, photo)
        feed_server._cc_send_advice(2, "A", advice, firma=firma)
        feed_server._cc_send_advice(2, "A", advice, firma=firma)
        self.assertEqual(len(self.bridge.sent), 1,
                         self.bridge.sent)
        self.assertEqual(self.bridge.sent[0][1]["action"], "CALL")


if __name__ == "__main__":
    unittest.main()
