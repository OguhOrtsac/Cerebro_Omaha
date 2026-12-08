# -*- coding: utf-8 -*-
"""Marcadores del check de panel en desplegar.sh.

``desplegar.sh`` verifica el despliegue con ``verificar_panel()``: hace
curl al panel servido y busca marcadores (desde PR #40 con ``case`` en
vez de ``grep -q``, para no caer en la carrera SIGPIPE/pipefail). La
tarjeta del Puente CC salió del panel por orden de Hugo (2026-12-03),
así que el marcador viejo (``cc-estado``) ya no existe en ``panel.html``
y cada despliegue marcaba «FALLO paso=panel» aunque todo estuviera bien.

Esta prueba lee los marcadores que usa ``verificar_panel()`` en
``desplegar.sh`` y exige que cada uno exista en ``panel.html``. El panel
servido es ese archivo tal cual: ``feed_server.py`` lo sirve con
``_PANEL_PAGE.read_text()`` (``GET /panel``). Si alguien quita un
marcador del panel sin actualizar el script, la prueba falla antes de
desplegar; si alguien pone un marcador que no existe, también.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def marcadores_verificar_panel():
    """Los marcadores que revisa ``verificar_panel()``.

    Desde PR #40 el chequeo usa patrones ``case`` (``*"..."*``) en
    vez de ``grep -q "..."``, para no caer en la carrera
    SIGPIPE/pipefail; se extraen esos patrones.
    """
    texto = (ROOT / "desplegar.sh").read_text(encoding="utf-8")
    m = re.search(r"verificar_panel\(\) \{(.*?)\n\}", texto, re.S)
    assert m is not None, "no se encontró verificar_panel() en desplegar.sh"
    return re.findall(r'\*"([^"]+)"\*', m.group(1))


class TestDesplegarPanel(unittest.TestCase):
    def test_marcadores_existen_en_panel(self):
        panel = (ROOT / "panel.html").read_text(encoding="utf-8")
        marcadores = marcadores_verificar_panel()
        self.assertTrue(
            marcadores, "verificar_panel() no usa ningún marcador")
        for marcador in marcadores:
            with self.subTest(marcador=marcador):
                self.assertIn(
                    marcador, panel,
                    "el marcador %r de verificar_panel() no existe en "
                    "panel.html; el despliegue marcaría FALLO paso=panel "
                    "en falso" % marcador)


if __name__ == "__main__":
    unittest.main()
