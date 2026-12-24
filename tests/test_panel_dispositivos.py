"""Letras por dispositivo (multi-sesión): un mismo usuario del
panel jugando a la vez desde varios emuladores.

La letra es POR DISPOSITIVO (usuario + "-" + AndroidID), no por
usuario: dos pantallas del mismo usuario en la misma mesa tienen
dos letras distintas, y la manual que el admin reservó para el
usuario la reclama el primer dispositivo que entra. Sin red ni
APK: el PanelStore sobre bases temporales.
"""

import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))

from panel_core import PanelStore  # noqa: E402

#: El esquema ANTERIOR de las tablas que toca la migración (sin
#: la columna «dispositivo»): así queda una base vieja.
ESQUEMA_VIEJO = """
CREATE TABLE usuarios (
    id INTEGER PRIMARY KEY,
    usuario TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    nombre_en_mesa TEXT,
    activo INTEGER NOT NULL DEFAULT 1,
    creado_en REAL NOT NULL
);
CREATE TABLE asignaciones (
    table_id INTEGER NOT NULL,
    letra TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES usuarios (id),
    modelo TEXT,
    origen TEXT NOT NULL DEFAULT 'manual',
    actualizado_en REAL NOT NULL,
    PRIMARY KEY (table_id, letra),
    UNIQUE (table_id, user_id)
);
CREATE TABLE registro_asignaciones (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    table_id INTEGER NOT NULL,
    letra TEXT,
    user_id INTEGER,
    accion TEXT NOT NULL,
    modelo TEXT
);
"""


def base_vieja(path, *, usuario="jugador1", user_id=1,
               con_usuario=True):
    """Una base con el esquema ANTERIOR (sin «dispositivo») y
    una asignación existente en la mesa 2, letra A."""
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(ESQUEMA_VIEJO)
        if con_usuario:
            conn.execute(
                "INSERT INTO usuarios (id, usuario, nombre, "
                "password_hash, activo, creado_en) VALUES "
                "(?, ?, '', 'x', 1, ?)",
                (user_id, usuario, time.time()))
        conn.execute(
            "INSERT INTO asignaciones (table_id, letra, user_id, "
            "modelo, origen, actualizado_en) VALUES "
            "(2, 'A', ?, 'BASE', 'manual', ?)",
            (user_id, time.time()))
        conn.commit()
    finally:
        conn.close()


class TestLetrasPorDispositivo(unittest.TestCase):
    """La letra vive por dispositivo, no por usuario."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        self.j1 = self._panel.create_user("jugador1",
                                          "secreto1")["id"]
        self.j2 = self._panel.create_user("jugador2",
                                          "secreto2")["id"]
        self.j3 = self._panel.create_user("jugador3",
                                          "secreto3")["id"]
        # Conectados: sin latido, el auto_assign reciclaría sus
        # letras automáticas como de pantallas muertas (regla
        # que ya existía antes del cambio por dispositivo).
        for i in (1, 2, 3):
            self._panel.player_login(f"jugador{i}", f"secreto{i}")

    def tearDown(self):
        self._panel.close()
        self._tmp.cleanup()

    def test_migracion_base_vieja_sin_dispositivo(self):
        path = Path(self._tmp.name) / "vieja.sqlite"
        base_vieja(path)
        panel = PanelStore(db_path=path, hands_db_path=None)
        try:
            # La fila vieja queda con dispositivo = su usuario.
            fila = panel.assignment_for_letter(2, "A")
            self.assertIsNotNone(fila)
            self.assertEqual(fila["dispositivo"], "jugador1")
            self.assertEqual(fila["usuario"], "jugador1")
            self.assertEqual(fila["origen"], "manual")
            # El UNIQUE nuevo: el primer dispositivo reclama la
            # manual reservada y el segundo toma otra letra en
            # la misma mesa (antes era imposible: un solo
            # renglón por usuario y mesa).
            primera = panel.auto_assign(
                self.j1, 2, variant="PLO5",
                dispositivo="jugador1-aaa")
            self.assertEqual(primera["letra"], "A")
            self.assertEqual(primera["dispositivo"], "jugador1-aaa")
            segunda = panel.auto_assign(
                self.j1, 2, variant="PLO5",
                dispositivo="jugador1-bbb")
            self.assertEqual(segunda["letra"], "B")
            self.assertEqual(segunda["dispositivo"], "jugador1-bbb")
            # El registro también trae la columna nueva y el
            # dispositivo quedó guardado en el log.
            conn = sqlite3.connect(str(path))
            try:
                cols = [r[1] for r in conn.execute(
                    "PRAGMA table_info(registro_asignaciones)")]
                self.assertIn("dispositivo", cols)
                log = conn.execute(
                    "SELECT dispositivo FROM registro_asignaciones "
                    "WHERE accion = 'auto_asignar'").fetchone()
                self.assertEqual(log[0], "jugador1-bbb")
            finally:
                conn.close()
        finally:
            panel.close()

    def test_migracion_fila_sin_usuario_no_se_pierde(self):
        path = Path(self._tmp.name) / "huerfana.sqlite"
        base_vieja(path, con_usuario=False, user_id=99)
        panel = PanelStore(db_path=path, hands_db_path=None)
        try:
            conn = sqlite3.connect(str(path))
            try:
                fila = conn.execute(
                    "SELECT dispositivo FROM asignaciones WHERE "
                    "table_id = 2 AND letra = 'A'").fetchone()
            finally:
                conn.close()
            self.assertIsNotNone(fila)
            self.assertEqual(fila[0], "u99")
        finally:
            panel.close()

    def test_dos_dispositivos_mismo_usuario_misma_mesa(self):
        a = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-aaa")
        b = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-bbb")
        self.assertEqual(a["letra"], "A")
        self.assertEqual(a["dispositivo"], "jugador1-aaa")
        self.assertEqual(b["letra"], "B")
        self.assertEqual(b["dispositivo"], "jugador1-bbb")
        # Cada dispositivo ve solo su letra.
        self.assertEqual(
            self._panel.assignment_for_device_on(
                "jugador1-aaa", 2)["letra"], "A")
        self.assertEqual(
            self._panel.assignment_for_device_on(
                "jugador1-bbb", 2)["letra"], "B")
        self.assertIsNone(
            self._panel.assignment_for_device_on("jugador1-ccc", 2))
        # El camino por usuario sigue devolviendo una (la
        # primera) para compatibilidad con el camino HTTP.
        por_usuario = self._panel.assignment_for_user_on(self.j1, 2)
        self.assertIsNotNone(por_usuario)
        self.assertIn(por_usuario["letra"], ("A", "B"))
        # Y la lista del usuario trae las dos, cada una con su
        # dispositivo.
        propias = self._panel.assignments_for_user(self.j1)
        self.assertEqual(sorted(f["letra"] for f in propias),
                         ["A", "B"])
        self.assertEqual(
            sorted(f["dispositivo"] for f in propias),
            ["jugador1-aaa", "jugador1-bbb"])
        # Repetir no duplica: el mismo dispositivo conserva su
        # letra.
        otra_vez = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-aaa")
        self.assertEqual(otra_vez["letra"], "A")
        self.assertEqual(len(self._panel.assignments(2)), 2)

    def test_reclamo_de_manual(self):
        manual = self._panel.assign(2, self.j1, "B", "SUELTO",
                                    variant="PLO5")
        self.assertEqual(manual["dispositivo"], "jugador1")
        self.assertEqual(manual["origen"], "manual")
        # El primer dispositivo reclama la B manual reservada.
        primera = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-aaa")
        self.assertEqual(primera["letra"], "B")
        self.assertEqual(primera["dispositivo"], "jugador1-aaa")
        self.assertEqual(primera["origen"], "manual")
        self.assertEqual(primera["modelo"], "SUELTO")
        # El segundo dispositivo ya no la puede reclamar: toma
        # la siguiente libre.
        segunda = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-bbb")
        self.assertEqual(segunda["letra"], "A")
        self.assertEqual(segunda["origen"], "automatica")

    def test_release_solo_ese_dispositivo(self):
        self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-aaa")
        self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1-bbb")
        self._panel.auto_assign(
            self.j1, 3, variant="PLO6", dispositivo="jugador1-aaa")
        # Una manual del mismo dispositivo NO se libera.
        self._panel.assign(4, self.j1, "A", "BASE", variant="PLO5",
                           dispositivo="jugador1-aaa")
        # La liberación la confirma quien llama (como
        # _release_auto_assignments): aquí la misma conexión
        # ya ve el cambio.
        liberadas = self._panel.release_auto_assignments_for_device(
            "jugador1-aaa")
        self.assertEqual(liberadas, 2)
        self.assertIsNone(
            self._panel.assignment_for_device_on("jugador1-aaa", 2))
        self.assertIsNone(
            self._panel.assignment_for_device_on("jugador1-aaa", 3))
        # La manual del dispositivo y la automática del otro
        # dispositivo del mismo usuario siguen.
        self.assertEqual(
            self._panel.assignment_for_device_on(
                "jugador1-aaa", 4)["letra"], "A")
        self.assertEqual(
            self._panel.assignment_for_device_on(
                "jugador1-bbb", 2)["letra"], "B")

    def test_reciclaje_por_dispositivo(self):
        viva = "jugador1-aaa"
        muerta = "jugador1-zzz"
        self._panel.auto_assign(self.j1, 2, variant="PLO5",
                                dispositivo=viva,
                                is_live=lambda d: True)
        self._panel.auto_assign(self.j1, 2, variant="PLO5",
                                dispositivo=muerta,
                                is_live=lambda d: True)
        self.assertEqual(
            self._panel.assignment_for_device_on(viva, 2)["letra"],
            "A")
        self.assertEqual(
            self._panel.assignment_for_device_on(muerta, 2)["letra"],
            "B")
        # Solo la del dispositivo muerto se recicla; la del
        # vivo no se toca.
        entrada = self._panel.auto_assign(
            self.j2, 2, variant="PLO5", dispositivo="jugador2-aaa",
            is_live=lambda d: d == viva)
        self.assertEqual(entrada["letra"], "B")
        self.assertEqual(
            self._panel.assignment_for_device_on(viva, 2)["letra"],
            "A")
        self.assertIsNone(
            self._panel.assignment_for_device_on(muerta, 2))

    def test_regresion_un_solo_dispositivo(self):
        a = self._panel.auto_assign(self.j1, 2, variant="PLO5")
        self.assertEqual(a["letra"], "A")
        self.assertEqual(a["dispositivo"], "jugador1")
        # Regla 2026-12-03 (punto 9 de la lista): el modelo
        # automático ya no es el neutro fijo — manda el default
        # por composición medido. El default solo era BASE_C1
        # por esa regla; el Ingeniero la levantó el 2026-12-23
        # («usa SUELTO o MUY_SUELTO, pero mejorados»): solo =
        # SUELTO.
        self.assertEqual(a["modelo"], "SUELTO")
        # Sin dispositivo se comporta como antes: el mismo
        # usuario conserva su letra y no se duplica.
        otra_vez = self._panel.auto_assign(self.j1, 2,
                                           variant="PLO5")
        self.assertEqual(otra_vez["letra"], "A")
        self.assertEqual(len(self._panel.assignments(2)), 1)
        b = self._panel.auto_assign(self.j2, 2, variant="PLO5")
        c = self._panel.auto_assign(self.j3, 2, variant="PLO5")
        self.assertEqual((b["letra"], c["letra"]), ("B", "C"))
        cuarto = self._panel.create_user("jugador4",
                                         "secreto4")["id"]
        self._panel.player_login("jugador4", "secreto4")
        # Regla 2026-12-03 (punto 6): las letras ya no topan
        # en la C — van de la A a la Z, así que el cuarto
        # jugador recibe la D (antes se quedaba sin letra).
        cuarto_asign = self._panel.auto_assign(
            cuarto, 2, variant="PLO5")
        self.assertIsNotNone(cuarto_asign)
        self.assertEqual(cuarto_asign["letra"], "D")
        # El admin mueve la letra del usuario: el upsert va por
        # dispositivo y no deja dos filas del mismo usuario.
        movida = self._panel.assign(2, self.j1, "B", "SUELTO",
                                    variant="PLO5")
        self.assertEqual(movida["letra"], "B")
        self.assertEqual(movida["origen"], "manual")
        self.assertEqual(
            [f["letra"]
             for f in self._panel.assignments_for_user(self.j1)],
            ["B"])
        self.assertIsNone(self._panel.assignment_for_user_on(
            self.j2, 2))


class TestVistaAsignacionSinSeats(unittest.TestCase):
    """La vista de asignación no truena cuando la mesa viene SIN
    «seats» (2026-12-03: Hugo asignó una letra manual a jugador1
    y ya no pudo ver las mesas en vivo — KeyError: 'seats' en
    _panel_assignment_view, porque list_tables no trae asientos).
    La mesa dinámica del feed no trae «seats»; la vista debe
    tolerarla y mostrar la asignación sin asiento."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self._panel = PanelStore(db_path=tmp / "panel.sqlite",
                                 hands_db_path=None)
        self.j1 = self._panel.create_user("jugador1",
                                          "secreto1")["id"]
        self._panel.player_login("jugador1", "secreto1")
        # La asignación manual de Hugo (letra A, modelo SUELTO).
        self.asign = self._panel.assign(
            1, self.j1, "A", "SUELTO", variant="PLO5",
            dispositivo="jugador1")
        # La vista corre con los globales del servidor.
        import feed_server
        from gear_core import GearStore
        self._feed_server = feed_server
        self._old = {}
        for name, value in {"_PANEL": self._panel,
                            "_FEED": None,
                            "_GEARS": GearStore(config_path=None)}.items():
            self._old[name] = getattr(feed_server, name)
            setattr(feed_server, name, value)

    def tearDown(self):
        for name, value in self._old.items():
            setattr(self._feed_server, name, value)
        self._panel.close()
        self._tmp.cleanup()

    def test_mesa_sin_seats_una_asignacion_letra_sin_asiento(self):
        # Mesa dinámica como la devuelve list_tables: sin «seats».
        table = {"id": 1, "name": "Mesa 6", "variant": "PLO5",
                 "big_blind": 20.0, "version": 1,
                 "created_at": "2026-12-03", "huella": 15099991,
                 "num_seats": 6,
                 "counts": {"yo": 1, "rival": 5}}
        self.assertNotIn("seats", table)
        # Una sola asignación y la letra sin asiento declarado
        # (la manual no viene de ninguna pantalla): antes tronaba
        # con KeyError: 'seats'; ahora devuelve la vista.
        view = self._feed_server._panel_assignment_view(
            table, self.asign)
        self.assertEqual(view["letra"], "A")
        self.assertEqual(view["modelo"], "SUELTO")
        self.assertIsNone(view["seat"])
        self.assertFalse(view["aplicada"])

    def test_mesa_con_seats_sigue_resolviendo_el_yo(self):
        # Con asientos, el camino de siempre no cambia: la única
        # asignación cae en el asiento «yo».
        table = {"id": 1, "name": "Mesa 6", "variant": "PLO5",
                 "big_blind": 20.0, "version": 1,
                 "created_at": "2026-12-03", "huella": 15099991,
                 "num_seats": 6,
                 "seats": [{"seat": 1, "kind": "yo", "name": "Hero",
                            "stack_bb": 100.0},
                           {"seat": 2, "kind": "rival", "name": "V",
                            "stack_bb": 100.0}]}
        view = self._feed_server._panel_assignment_view(
            table, self.asign)
        self.assertEqual(view["seat"], 1)

    def test_asignacion_manual_reemplaza_la_automatica_mismo_dispositivo(self):
        # La manual del admin REEMPLAZA a la automática del mismo
        # dispositivo (ON CONFLICT (table_id, dispositivo)): no
        # deja dos filas para (mesa, dispositivo).
        automatica = self._panel.auto_assign(
            self.j1, 2, variant="PLO5", dispositivo="jugador1")
        self.assertEqual(automatica["letra"], "A")
        self.assertEqual(automatica["origen"], "automatica")
        manual = self._panel.assign(
            2, self.j1, "A", "SUELTO", variant="PLO5",
            dispositivo="jugador1")
        self.assertEqual(manual["origen"], "manual")
        self.assertEqual(manual["modelo"], "SUELTO")
        filas = [a for a in self._panel.assignments(2)
                 if a["dispositivo"] == "jugador1"]
        self.assertEqual(len(filas), 1, filas)
        self.assertEqual(filas[0]["letra"], "A")
        self.assertEqual(filas[0]["origen"], "manual")


if __name__ == "__main__":
    unittest.main()
