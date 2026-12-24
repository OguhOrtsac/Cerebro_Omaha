"""EL SUPER PANEL — la lógica de administración del cerebro.

Implementa la especificación de ``docs/panel_administrador.md``
(ese documento manda): el panel del superadministrador que vive
en el servidor del equipo. Aquí está SOLO la lógica (sin HTTP):
el servidor standalone (``servidor/feed_server.py``) la expone
en ``/panel`` y ``/panel/api/*`` cuando el panel está
configurado; sin configuración, esas rutas no existen.

Piezas:

- **Usuarios y contraseñas**: los crea el superadministrador.
  La contraseña se guarda SOLO como hash
  (``hashlib.pbkdf2_hmac``, sal por usuario); nunca texto
  plano, nunca se devuelve en ninguna respuesta.
- **Login de jugador**: valida usuario/contraseña y deja
  pasar DIRECTO (sin aprobación ni suspensión, como manda la
  especificación corregida el 2026-12-01). El login abre una
  sesión con token y registra PRESENCIA; el «conectado» se
  mantiene con latidos (heartbeat).
- **Cuenta del superadministrador y «Mi Perfil»**: la cuenta
  inicial se SIEMBRA al instalar en el servidor (la CLI
  ``--panel-crear-admin`` la crea leyendo la contraseña de
  una variable de entorno o de la consola: el valor NUNCA
  está en el código ni en ningún archivo del repositorio).
  Al arrancar, el servidor siembra esa cuenta en la base
  local del panel (``panel.sqlite``, que no se versiona) y
  desde ahí la base MANDA sobre la configuración: el admin
  cambia su propio usuario y su propia contraseña desde la
  sección «Mi Perfil» del panel (con su contraseña actual
  como confirmación) y el cambio persiste en la base.
- **Asignaciones**: por mesa, el admin asigna a un usuario su
  LETRA (A/B/C, única por mesa) y su MODELO, filtrado por la
  variante de la mesa (ver ``models_for_variant``): Omaha
  ofrece marchas; Hold'em, perfiles; nunca se mezcla. La
  letra es POR DISPOSITIVO (la clave es usuario + "-" +
  AndroidID): un mismo usuario desde dos pantallas tiene dos
  letras en la misma mesa, y el usuario sigue siendo el
  dueño a efectos de estadísticas.
- **Asignación AUTOMÁTICA por orden de conexión** (regla del
  Ingeniero, 2026-12-01 00:33): al entrar a una mesa, el
  jugador recibe solo la primera letra libre (el primero es
  la A, el segundo la B, el tercero la C) con el modelo por
  defecto de la variante, y con su letra automática ya puede
  jugar sin esperar al administrador. Al CERRAR SESIÓN su
  letra automática se libera. Si las tres están ocupadas,
  queda conectado pero sin letra (en espera). EL ADMIN
  MANDA: su asignación es «manual», la automática nunca la
  pisa, y el admin puede tomar una letra automática en
  cualquier momento (desplaza al dueño automático) o mover
  a un jugador de letra — la que se libera vuelve al pool.
- **Estadísticas**: al cerrarse cada mano, el cerebro la
  ATRIBUYE al usuario de la pantalla que ocupaba el asiento
  (tabla ``mano_usuarios``, con la letra y el modelo de la
  asignación vigente en ese momento) y las estadísticas
  salen de ahí: manos, neto en fichas y en ciegas, bb/100,
  por sesión y por modelo. Para las manos anteriores al
  panel queda el respaldo del ``nombre_en_mesa`` del perfil.
  Los límites exactos viven en ``stats_limits()``.

Sin dependencias nuevas: solo la librería estándar.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

# ------------------------------------------------------------------
# contraseñas (hash con sal, pbkdf2_hmac de la librería estándar)
# ------------------------------------------------------------------
_PBKDF2_ITERATIONS = 120_000


def hash_password(password: str) -> str:
    """Hash almacenable: ``pbkdf2_sha256$iter$sal_hex$hash_hex``."""
    if not isinstance(password, str) or not password:
        raise ValueError("La contraseña no puede estar vacía.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return (f"pbkdf2_sha256${_PBKDF2_ITERATIONS}$"
            f"{salt.hex()}${digest.hex()}")


def verify_password(password: str, stored: str) -> bool:
    """¿La contraseña tecleada corresponde al hash guardado?"""
    if not isinstance(password, str) or not isinstance(stored, str):
        return False
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"),
            bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


# ------------------------------------------------------------------
# catálogo de modelos por variante (el filtro que no mezcla)
# ------------------------------------------------------------------
#: Marchas de Omaha (las del selector de marchas, gear_core).
OMAHA_MODELS = ("BASE_C1", "BASE", "SUELTO", "MUY_SUELTO")
#: Las variantes Omaha del enchufe: board sencillo y DOBLE
#: board comparten cerebro y marchas — el catálogo es el mismo
#: (cierre DB pre-subida, 2026-12-06: PLO6_DB quedaba fuera y
#: su catálogo salía vacío, con MODELO_NO_APLICA en toda
#: asignación y modelo null en las automáticas).
OMAHA_VARIANTS = ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB")
OMAHA_MODEL_LABELS = {
    "BASE_C1": "Base (C1)",
    "BASE": "Base",
    "SUELTO": "Suelto",
    "MUY_SUELTO": "Muy suelto",
}
#: Perfiles de Hold'em de ``holdem_brain`` (los del mapa
#: HOLDEM_PROFILE_BY_GEAR de feed_core, declarado sin medir
#: como el cerebro entero). Desde 2026-12-08 el catálogo de
#: Hold'em suma los perfiles Shanky ejecutados por nuestro
#: intérprete PPL (ver ``holdem_model_core`` y
#: docs/enchufe_perfiles_shanky.md): estos dos quedan PRIMEROS
#: y sin tocar (los defaults de siempre); el catálogo completo
#: y su orden viven en ``holdem_model_core.holdem_model_catalog``.
HOLDEM_MODELS = ("EQUILIBRADO", "AGRESIVO")
#: De perfil de Hold'em a la marcha que lo produce en el
#: selector por asiento: EQUILIBRADO es la foto de BASE y de
#: BASE_C1 en el mapa; se usa BASE como representante.
#: AGRESIVO es la foto de SUELTO y de MUY_SUELTO; se usa
#: SUELTO como representante.
HOLDEM_MODEL_TO_GEAR = {"EQUILIBRADO": "BASE", "AGRESIVO": "SUELTO"}
HOLDEM_GEAR_TO_MODEL = {"BASE": "EQUILIBRADO", "BASE_C1": "EQUILIBRADO",
                        "SUELTO": "AGRESIVO", "MUY_SUELTO": "AGRESIVO"}
#: Mata Ases no es variante del enchufe (no hay mesas de Mata
#: Ases alimentadas): su único «modelo» es el cerebro v3 y la
#: asignación queda solo registrada, sin marcha que escribir.
MATA_ASES_MODELS = ("V3",)

LETRAS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def models_for_variant(variant) -> list[dict]:
    """Los modelos asignables en una mesa de esta variante.

    Es EL filtro de la especificación: Omaha → marchas;
    Hold'em → perfiles; Mata Ases → su v3. Variante
    desconocida → lista vacía (nada asignable, nunca mezcla).
    """
    v = str(variant or "").upper()
    if v in OMAHA_VARIANTS:
        return [{"id": g, "label": OMAHA_MODEL_LABELS[g]}
                for g in OMAHA_MODELS]
    if v == "HOLDEM":
        from holdem_model_core import holdem_model_catalog
        return holdem_model_catalog()
    if v in ("MATA_ASES", "MATA ASES", "MATA-ASES"):
        return [{"id": "V3", "label": "Cerebro v3"}]
    return []


def model_ids_for_variant(variant) -> list[str]:
    return [m["id"] for m in models_for_variant(variant)]


def gear_for_model(variant, model) -> str | None:
    """La marcha del selector por asiento que produce este
    modelo, o None si el modelo no se traduce a marcha (Mata
    Ases) o no pertenece a la variante."""
    v = str(variant or "").upper()
    if v in OMAHA_VARIANTS:
        return model if model in OMAHA_MODELS else None
    if v == "HOLDEM":
        return HOLDEM_MODEL_TO_GEAR.get(model)
    return None


def model_for_gear(variant, gear_id) -> str | None:
    """El modelo del panel que corresponde a una marcha puesta
    en el selector por asiento (para mostrar lo aplicado)."""
    v = str(variant or "").upper()
    if v in OMAHA_VARIANTS:
        return gear_id if gear_id in OMAHA_MODELS else None
    if v == "HOLDEM":
        return HOLDEM_GEAR_TO_MODEL.get(gear_id)
    return None


#: El modelo con el que entra una asignación AUTOMÁTICA (la
#: de orden de conexión): el neutro de cada variante. El
#: administrador puede cambiarlo en cualquier momento, y al
#: hacerlo la asignación pasa a ser manual (manda él).
#: HOLDEM = AGRESIVO desde el 2026-12-23 (decisión expresa
#: del Ingeniero): en una mesa Hold'em SIN asignación manda
#: AGRESIVO, y esta vía del panel queda alineada con la
#: traducción por marcha (HOLDEM_GEAR_TO_MODEL[SUELTO] =
#: AGRESIVO); antes el panel decía EQUILIBRADO y las dos
#: rutas quedaban en desacuerdo.
DEFAULT_MODEL_BY_VARIANT = {"PLO5": "SUELTO", "PLO6": "SUELTO",
                            "PLO5_DB": "SUELTO", "PLO6_DB": "SUELTO",
                            "HOLDEM": "AGRESIVO",
                            "MATA_ASES": "V3"}


def default_model_for_variant(variant) -> str | None:
    return DEFAULT_MODEL_BY_VARIANT.get(
        str(variant or "").upper().replace(" ", "_").replace(
            "-", "_"))


#: EL DEFAULT POR COMPOSICIÓN (regla del Ingeniero,
#: 2026-12-03): cuando se sientan 2 o 3 del equipo, el modelo
#: automático ya no es el neutro fijo: es el MEDIDO para esa
#: composición en las mesas bomba de doble board (los
#: defaults firmados de ``gear_core``, ``gear_defaults.json``
#: v2, provisional=false): solo = SUELTO, pareja = SUELTO
#: (+46.40 ± 13.70 bb/100, z +3.39, firmado) y trío = SUELTO.
#: Historia: hasta el 2026-12-22 el solo era BASE_C1 (su
#: decisión del 2026-11-10) y el trío era BASE (ninguna marcha
#: ni mezcla lo superó en bomba); el 2026-12-23 ordenó primero
#: que los defaults queden con el paquete adoptado (freno
#: Omaha y α/β de Cerebro 2) y precisó el mismo día que los
#: perfiles mejorados asignados deben ser SUELTO o MUY_SUELTO,
#: NO BASE — se usa SUELTO en los tres tamaños porque
#: MUY_SUELTO no trae el freno del paquete adoptado. BASE_C1
#: salió de los defaults, aunque sigue seleccionable a mano.
#: Solo Omaha tiene medición por composición;
#: Hold'em y Mata Ases devuelven None (su neutro de siempre)
#: y en el panel se enseñan como «sin medir», jamás con un
#: número inventado.
COMPOSITION_MODEL_BY_SIZE = {1: "SUELTO", 2: "SUELTO"}


def composition_default_model(variant, team_size) -> str | None:
    """El modelo automático según CUÁNTOS del equipo están
    sentados en la mesa, o None si la variante no tiene
    default por composición medido."""
    v = str(variant or "").upper().replace(" ", "_").replace(
        "-", "_")
    if v not in OMAHA_VARIANTS:
        return None
    try:
        n = int(team_size)
    except (TypeError, ValueError):
        return None
    if n <= 1:
        return COMPOSITION_MODEL_BY_SIZE[1]
    if n == 2:
        return COMPOSITION_MODEL_BY_SIZE[2]
    return "SUELTO"


# ------------------------------------------------------------------
# configuración del panel (cuenta del superadministrador)
# ------------------------------------------------------------------
def default_panel_config_path() -> Path:
    raw = os.environ.get("PLO6_PANEL_CONFIG")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent.parent / "data" \
        / "panel_config.json"


def default_panel_db_path() -> Path:
    raw = os.environ.get("PLO6_PANEL_DB")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent.parent / "data" \
        / "panel.sqlite"


def load_panel_config(path=None) -> tuple[dict | None, str | None]:
    """(config, error): la cuenta del superadministrador.

    Fuentes, en orden: la variable ``PLO6_PANEL_ADMIN_PASSWORD_HASH``
    (con ``PLO6_PANEL_ADMIN_USER``, default «admin») o el archivo
    de configuración (``PLO6_PANEL_CONFIG`` o
    ``data/panel_config.json``::

        {"admin_usuario": "hugo", "admin_password_hash": "pbkdf2_..."}

    Sin ninguna fuente → (None, None): el panel NO existe (sus
    rutas son 404, como todo lo demás en el servidor). Archivo
    presente pero roto → (None, "mensaje"): el panel queda
    cerrado y el arranque lo avisa en voz alta.
    """
    env_hash = os.environ.get("PLO6_PANEL_ADMIN_PASSWORD_HASH")
    if env_hash:
        return {"admin_usuario":
                os.environ.get("PLO6_PANEL_ADMIN_USER") or "admin",
                "admin_password_hash": env_hash}, None
    p = Path(path) if path else default_panel_config_path()
    if not p.exists():
        return None, None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"el archivo del panel no se pudo leer ({exc})"
    if not isinstance(raw, dict) \
            or not raw.get("admin_usuario") \
            or not raw.get("admin_password_hash"):
        return None, ("el archivo del panel debe traer "
                      "«admin_usuario» y «admin_password_hash»")
    return {"admin_usuario": str(raw["admin_usuario"]),
            "admin_password_hash": str(raw["admin_password_hash"])}, None


def write_panel_config(path, admin_usuario: str,
                       admin_password_hash: str) -> None:
    p = Path(path) if path else default_panel_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(
        {"admin_usuario": admin_usuario,
         "admin_password_hash": admin_password_hash},
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ------------------------------------------------------------------
# errores con código (el mismo estilo que el enchufe)
# ------------------------------------------------------------------
class PanelError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ------------------------------------------------------------------
# el almacén del panel
# ------------------------------------------------------------------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY,
    usuario TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    nombre_en_mesa TEXT,
    activo INTEGER NOT NULL DEFAULT 1,
    creado_en REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sesiones_jugador (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES usuarios (id),
    creado_en REAL NOT NULL,
    ultimo_latido REAL NOT NULL,
    mesa_actual INTEGER
);
CREATE TABLE IF NOT EXISTS sesiones_admin (
    token TEXT PRIMARY KEY,
    creado_en REAL NOT NULL,
    expira REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_cuenta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    usuario TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    actualizado_en REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS actualizacion (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    update_version TEXT NOT NULL DEFAULT '',
    update_url TEXT NOT NULL DEFAULT '',
    actualizado_en REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS asignaciones (
    table_id INTEGER NOT NULL,
    letra TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES usuarios (id),
    dispositivo TEXT NOT NULL,
    modelo TEXT,
    modelo_pendiente TEXT,
    modelo_pendiente_mano TEXT,
    origen TEXT NOT NULL DEFAULT 'manual',
    actualizado_en REAL NOT NULL,
    PRIMARY KEY (table_id, letra),
    UNIQUE (table_id, dispositivo)
);
CREATE TABLE IF NOT EXISTS panel_meta (
    clave TEXT PRIMARY KEY,
    valor TEXT
);
CREATE TABLE IF NOT EXISTS nombres_rivales (
    table_id INTEGER NOT NULL,
    rival_ref TEXT NOT NULL,
    nombre TEXT NOT NULL,
    actualizado_en REAL NOT NULL,
    PRIMARY KEY (table_id, rival_ref)
);
CREATE TABLE IF NOT EXISTS registro_asignaciones (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    table_id INTEGER NOT NULL,
    letra TEXT,
    user_id INTEGER,
    dispositivo TEXT,
    accion TEXT NOT NULL,
    modelo TEXT
);
CREATE TABLE IF NOT EXISTS mano_usuarios (
    mano_id INTEGER NOT NULL,
    table_id INTEGER NOT NULL,
    sesion TEXT,
    seat INTEGER NOT NULL,
    user_id INTEGER NOT NULL REFERENCES usuarios (id),
    letra TEXT,
    modelo TEXT,
    neto REAL NOT NULL,
    bb REAL NOT NULL,
    registrada_en REAL NOT NULL,
    PRIMARY KEY (mano_id, seat)
);
"""

#: Segundos sin latido para seguir contando como «conectado».
PRESENCE_WINDOW_S = 120.0
#: Vida de la sesión del superadministrador.
ADMIN_SESSION_S = 12 * 3600.0

TEAM_KINDS = ("yo", "compañero")


def _now() -> float:
    return time.time()


def _iso(ts) -> str | None:
    if ts is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


class PanelStore:
    """Usuarios, sesiones, presencia, asignaciones y
    estadísticas del panel. Todo en un SQLite propio
    (``panel.sqlite``); las estadísticas leen la base de
    manos reales SIN escribir en ella."""

    def __init__(self, db_path, *, hands_db_path=None,
                 presence_window: float = PRESENCE_WINDOW_S) -> None:
        self.db_path = str(db_path)
        self.hands_db_path = str(hands_db_path) if hands_db_path \
            else None
        self.presence_window = float(presence_window)
        self._lock = threading.RLock()
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path,
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            # Migración suave: bases creadas antes de la
            # regla de asignación automática no traen la
            # columna «origen» (toda fila vieja era del admin).
            cols = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(asignaciones)").fetchall()]
            if "origen" not in cols:
                self._conn.execute(
                    "ALTER TABLE asignaciones ADD COLUMN "
                    "origen TEXT NOT NULL DEFAULT 'manual'")
            # Migración multi-sesión: la letra es POR DISPOSITIVO
            # (usuario + "-" + AndroidID), no por usuario. Una
            # base vieja no trae la columna «dispositivo»: se
            # reconstruye la tabla (SQLite no deja cambiar el
            # UNIQUE con ALTER) y cada fila vieja queda con
            # dispositivo = su usuario (sin reclamar); si el
            # user_id no tiene usuario, 'u' + user_id para no
            # perder la fila.
            cols = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(asignaciones)").fetchall()]
            if "dispositivo" not in cols:
                self._conn.execute(
                    "CREATE TABLE asignaciones_nueva ("
                    "table_id INTEGER NOT NULL, "
                    "letra TEXT NOT NULL, "
                    "user_id INTEGER NOT NULL REFERENCES usuarios "
                    "(id), "
                    "dispositivo TEXT NOT NULL, "
                    "modelo TEXT, "
                    "origen TEXT NOT NULL DEFAULT 'manual', "
                    "actualizado_en REAL NOT NULL, "
                    "PRIMARY KEY (table_id, letra), "
                    "UNIQUE (table_id, dispositivo))")
                self._conn.execute(
                    "INSERT INTO asignaciones_nueva (table_id, "
                    "letra, user_id, dispositivo, modelo, origen, "
                    "actualizado_en) SELECT a.table_id, a.letra, "
                    "a.user_id, COALESCE(u.usuario, 'u' || "
                    "a.user_id), a.modelo, a.origen, "
                    "a.actualizado_en FROM asignaciones a LEFT "
                    "JOIN usuarios u ON u.id = a.user_id")
                self._conn.execute("DROP TABLE asignaciones")
                self._conn.execute(
                    "ALTER TABLE asignaciones_nueva RENAME TO "
                    "asignaciones")
            log_cols = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(registro_asignaciones)"
                ).fetchall()]
            if "dispositivo" not in log_cols:
                self._conn.execute(
                    "ALTER TABLE registro_asignaciones ADD COLUMN "
                    "dispositivo TEXT")
            # Migración 2026-12-03: el cambio de modelo pedido
            # desde la vista en vivo queda PENDIENTE y entra en
            # la siguiente mano (columnas modelo_pendiente*).
            asig_cols = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(asignaciones)").fetchall()]
            if "modelo_pendiente" not in asig_cols:
                self._conn.execute(
                    "ALTER TABLE asignaciones ADD COLUMN "
                    "modelo_pendiente TEXT")
            if "modelo_pendiente_mano" not in asig_cols:
                self._conn.execute(
                    "ALTER TABLE asignaciones ADD COLUMN "
                    "modelo_pendiente_mano TEXT")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # usuarios
    # ------------------------------------------------------------------
    @staticmethod
    def _user_public(row) -> dict:
        return {
            "id": row["id"],
            "usuario": row["usuario"],
            "nombre": row["nombre"],
            "nombre_en_mesa": row["nombre_en_mesa"],
            "activo": bool(row["activo"]),
            "creado_en": _iso(row["creado_en"]),
        }

    def _get_user(self, user_id: int):
        return self._conn.execute(
            "SELECT * FROM usuarios WHERE id = ?",
            (int(user_id),)).fetchone()

    def create_user(self, usuario: str, password: str, *,
                    nombre: str = "",
                    nombre_en_mesa: str | None = None) -> dict:
        usuario = (usuario or "").strip()
        if not usuario:
            raise PanelError("USUARIO_VACIO",
                             "El usuario no puede estar vacío.")
        if not password:
            raise PanelError("PASSWORD_VACIA",
                             "La contraseña no puede estar vacía.")
        with self._lock:
            try:
                cur = self._conn.execute(
                    "INSERT INTO usuarios (usuario, nombre, "
                    "password_hash, nombre_en_mesa, activo, "
                    "creado_en) VALUES (?, ?, ?, ?, 1, ?)",
                    (usuario, (nombre or "").strip(),
                     hash_password(password),
                     (nombre_en_mesa or "").strip() or None, _now()))
                self._conn.commit()
            except sqlite3.IntegrityError:
                raise PanelError(
                    "USUARIO_DUPLICADO",
                    f"Ya existe el usuario «{usuario}».")
            return self._user_public(self._get_user(cur.lastrowid))

    def list_users(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM usuarios ORDER BY usuario").fetchall()
            return [self._user_public(r) for r in rows]

    def set_password(self, user_id: int, password: str) -> dict:
        if not password:
            raise PanelError("PASSWORD_VACIA",
                             "La contraseña no puede estar vacía.")
        with self._lock:
            if self._get_user(user_id) is None:
                raise PanelError("USUARIO_NO_EXISTE",
                                 "Ese usuario no existe.", 404)
            self._conn.execute(
                "UPDATE usuarios SET password_hash = ? WHERE id = ?",
                (hash_password(password), int(user_id)))
            self._conn.commit()
            return self._user_public(self._get_user(user_id))

    def set_active(self, user_id: int, activo: bool) -> dict:
        with self._lock:
            if self._get_user(user_id) is None:
                raise PanelError("USUARIO_NO_EXISTE",
                                 "Ese usuario no existe.", 404)
            self._conn.execute(
                "UPDATE usuarios SET activo = ? WHERE id = ?",
                (1 if activo else 0, int(user_id)))
            if not activo:
                # Desactivar también cierra sus sesiones: deja
                # de estar conectado en ese momento, y sus
                # letras AUTOMÁTICAS vuelven al pool (las
                # manuales quedan: son palabra del admin).
                self._conn.execute(
                    "DELETE FROM sesiones_jugador WHERE user_id = ?",
                    (int(user_id),))
                self._release_auto_assignments(user_id)
            self._conn.commit()
            return self._user_public(self._get_user(user_id))

    # ------------------------------------------------------------------
    # cuenta y sesión del superadministrador («Mi Perfil»)
    # ------------------------------------------------------------------
    def admin_account(self) -> dict | None:
        """La cuenta del superadministrador GUARDADA en la
        base del panel (la sembrada al instalar y la que
        «Mi Perfil» actualiza), o None si aún no hay."""
        with self._lock:
            row = self._conn.execute(
                "SELECT usuario, password_hash FROM "
                "admin_cuenta WHERE id = 1").fetchone()
            if row is None:
                return None
            return {"admin_usuario": row["usuario"],
                    "admin_password_hash": row["password_hash"]}

    # ------------------------------------------------------------------
    # actualización de la app (lo que el login le anuncia)
    # ------------------------------------------------------------------
    def get_update_info(self) -> dict:
        """La versión más reciente y su enlace de descarga, o
        dos cadenas vacías si aún no hay nada anunciado."""
        with self._lock:
            row = self._conn.execute(
                "SELECT update_version, update_url FROM "
                "actualizacion WHERE id = 1").fetchone()
            if row is None:
                return {"update_version": "",
                        "update_url": ""}
            return {"update_version": row["update_version"] or "",
                    "update_url": row["update_url"] or ""}

    def set_update_info(self, update_version,
                        update_url) -> dict:
        """Guarda la versión y el enlace que el login les
        anuncia a las apps. Con la versión vacía se borra el
        anuncio (las dos van juntas: sin versión no hay
        enlace). El enlace debe ser https: la app lo baja
        con su cliente seguro y un http plano no pasa."""
        version = (update_version or "").strip()
        url = (update_url or "").strip()
        if not version:
            if url:
                raise PanelError(
                    "ACTUALIZACION_INCOMPLETA",
                    "Sin versión no hay enlace: vacía los dos "
                    "campos para quitar el anuncio.")
            version = ""
            url = ""
        elif not url.startswith("https://"):
            raise PanelError(
                "ACTUALIZACION_URL",
                "El enlace de descarga debe empezar por "
                "https:// (la app lo baja con su cliente "
                "seguro).")
        with self._lock:
            self._conn.execute(
                "INSERT INTO actualizacion (id, update_version, "
                "update_url, actualizado_en) VALUES (1, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET update_version = "
                "excluded.update_version, update_url = "
                "excluded.update_url, actualizado_en = "
                "excluded.actualizado_en",
                (version, url, _now()))
            self._conn.commit()
            return {"update_version": version, "update_url": url}

    def _effective_admin(self, config) -> dict | None:
        """La cuenta que MANDA: la de la base si existe; si
        no, la de la configuración (entorno/archivo)."""
        return self.admin_account() or config

    def seed_admin_account(self, usuario: str,
                           password_hash: str) -> bool:
        """Siembra la cuenta inicial en la base SOLO si aún
        no hay una (al arrancar el servidor, desde la
        configuración creada al instalar). Devuelve True si
        sembró; si ya había cuenta, no toca nada: la base
        manda y conserva los cambios de «Mi Perfil»."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO admin_cuenta (id, "
                "usuario, password_hash, actualizado_en) "
                "VALUES (1, ?, ?, ?)",
                (usuario, password_hash, _now()))
            self._conn.commit()
            return cur.rowcount == 1

    def set_admin_account(self, usuario: str,
                          password_hash: str) -> None:
        """Fija la cuenta del superadministrador en la base
        (la usa la CLI de instalación cuando se recrea la
        cuenta a propósito, p. ej. con --forzar)."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO admin_cuenta (id, usuario, "
                "password_hash, actualizado_en) VALUES "
                "(1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "usuario = excluded.usuario, "
                "password_hash = excluded.password_hash, "
                "actualizado_en = excluded.actualizado_en",
                (usuario, password_hash, _now()))
            self._conn.commit()

    def admin_change_profile(self, config, password_actual: str,
                             *, nuevo_usuario: str | None = None,
                             nueva_password: str | None = None
                             ) -> dict:
        """«Mi Perfil»: el administrador cambia SU usuario
        y/o SU contraseña, confirmando con la contraseña
        actual. El cambio se guarda en la base del panel
        (hash, nunca texto plano) y manda desde ese momento.
        """
        nuevo_usuario = (nuevo_usuario or "").strip() or None
        if nuevo_usuario is None and not nueva_password:
            raise PanelError(
                "CAMBIO_VACIO",
                "Nada que cambiar: escribe el nuevo usuario "
                "y/o la nueva contraseña.")
        with self._lock:
            effective = self._effective_admin(config)
            if not effective or not verify_password(
                    password_actual,
                    effective.get("admin_password_hash", "")):
                raise PanelError(
                    "ADMIN_INVALIDO",
                    "La contraseña actual no es correcta.", 401)
            usuario_final = nuevo_usuario or effective[
                "admin_usuario"]
            hash_final = hash_password(nueva_password) \
                if nueva_password else effective[
                    "admin_password_hash"]
            self.set_admin_account(usuario_final, hash_final)
            return {"usuario": usuario_final}

    def admin_login(self, config: dict, usuario: str,
                    password: str) -> str:
        effective = self._effective_admin(config)
        if not effective \
                or usuario != effective.get("admin_usuario") \
                or not verify_password(
                    password,
                    effective.get("admin_password_hash", "")):
            raise PanelError("ADMIN_INVALIDO",
                             "Usuario o contraseña incorrectos.", 401)
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._conn.execute(
                "INSERT INTO sesiones_admin (token, creado_en, "
                "expira) VALUES (?, ?, ?)",
                (token, _now(), _now() + ADMIN_SESSION_S))
            self._conn.commit()
        return token

    def admin_session_valid(self, token) -> bool:
        if not token:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT expira FROM sesiones_admin WHERE token = ?",
                (token,)).fetchone()
            return row is not None and row["expira"] > _now()

    def admin_logout(self, token) -> None:
        if not token:
            return
        with self._lock:
            self._conn.execute(
                "DELETE FROM sesiones_admin WHERE token = ?",
                (token,))
            self._conn.commit()

    # ------------------------------------------------------------------
    # login y presencia de jugador
    # ------------------------------------------------------------------
    def player_login(self, usuario: str, password: str) -> dict:
        """Valida y deja pasar DIRECTO (sin aprobación): abre
        la sesión y registra la presencia."""
        usuario = (usuario or "").strip()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM usuarios WHERE usuario = ?",
                (usuario,)).fetchone()
            if row is None:
                raise PanelError("USUARIO_NO_EXISTE",
                                 "Ese usuario no existe.", 401)
            if not row["activo"]:
                raise PanelError(
                    "USUARIO_INACTIVO",
                    "Esta cuenta está desactivada.", 403)
            if not verify_password(password, row["password_hash"]):
                raise PanelError("PASSWORD_INCORRECTA",
                                 "Contraseña incorrecta.", 401)
            token = secrets.token_urlsafe(32)
            self._conn.execute(
                "INSERT INTO sesiones_jugador (token, user_id, "
                "creado_en, ultimo_latido, mesa_actual) "
                "VALUES (?, ?, ?, ?, NULL)",
                (token, row["id"], _now(), _now()))
            self._conn.commit()
            result = {"token": token,
                      "usuario": self._user_public(row),
                      "asignaciones": self.assignments_for_user(
                          row["id"])}
            # La app se entera de que hay versión nueva por
            # aquí: si el superadministrador anunció una,
            # viaja en la misma respuesta del login y la app
            # guarda update_version/update_url en sus
            # preferencias (el botón de actualizar aparece
            # solo cuando la anunciada es mayor que la
            # instalada). Sin anuncio, no viaja nada.
            info = self.get_update_info()
            if info["update_version"]:
                result.update(info)
            return result

    def _session_user(self, token):
        if not token:
            return None
        return self._conn.execute(
            "SELECT u.* FROM sesiones_jugador s JOIN usuarios u "
            "ON u.id = s.user_id WHERE s.token = ?",
            (token,)).fetchone()

    def user_for_token(self, token) -> dict | None:
        """El usuario dueño de un token de sesión de jugador
        (la credencial con la que su pantalla habla con el
        cerebro), o None si el token no existe o la cuenta
        está desactivada."""
        with self._lock:
            row = self._session_user(token)
            if row is None or not row["activo"]:
                return None
            return self._user_public(row)

    def user_for_usuario(self, usuario) -> dict | None:
        """El usuario por su nombre de login, o None si no
        existe o la cuenta está desactivada. Es la identidad
        que trae el canal CC: la APK se identifica en su
        CSLogin con el usuario del panel (su deviceId) y no
        lleva token, así que la ingesta CC resuelve el usuario
        por nombre en vez de por token."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM usuarios WHERE usuario = ?",
                (str(usuario or "").strip(),)).fetchone()
            if row is None or not row["activo"]:
                return None
            return self._user_public(row)

    def heartbeat(self, token: str, *, table_id=None) -> dict:
        with self._lock:
            row = self._session_user(token)
            if row is None:
                raise PanelError("SESION_INVALIDA",
                                 "La sesión no existe o ya cerró.",
                                 401)
            if not row["activo"]:
                raise PanelError(
                    "USUARIO_INACTIVO",
                    "Esta cuenta está desactivada.", 403)
            self._conn.execute(
                "UPDATE sesiones_jugador SET ultimo_latido = ?, "
                "mesa_actual = COALESCE(?, mesa_actual) "
                "WHERE token = ?",
                (_now(),
                 int(table_id) if table_id is not None else None,
                 token))
            self._conn.commit()
            return {"usuario": self._user_public(row),
                    "asignaciones": self.assignments_for_user(
                        row["id"])}

    def player_logout(self, token: str) -> None:
        """Cierra la sesión y LIBERA las letras automáticas
        del jugador (regla del Ingeniero): quedan disponibles
        para el siguiente que entre. Las asignaciones
        MANUALES no se tocan: son del administrador y siguen
        vigentes aunque el jugador no esté conectado."""
        with self._lock:
            row = self._conn.execute(
                "SELECT user_id FROM sesiones_jugador "
                "WHERE token = ?", (token,)).fetchone()
            self._conn.execute(
                "DELETE FROM sesiones_jugador WHERE token = ?",
                (token,))
            # Solo se libera cuando no le queda NINGUNA
            # sesión viva: si su otra pantalla sigue abierta,
            # su letra automática se queda con él.
            if row is not None and not self._user_is_live(
                    row["user_id"]):
                self._release_auto_assignments(row["user_id"])
            self._conn.commit()

    def connected(self) -> list[dict]:
        """Los conectados AHORA: última sesión viva por usuario
        (latido dentro de la ventana de presencia)."""
        cutoff = _now() - self.presence_window
        with self._lock:
            rows = self._conn.execute(
                "SELECT u.*, MAX(s.ultimo_latido) AS latido, "
                "(SELECT mesa_actual FROM sesiones_jugador s2 "
                "WHERE s2.user_id = u.id ORDER BY s2.ultimo_latido "
                "DESC LIMIT 1) AS mesa_actual "
                "FROM sesiones_jugador s JOIN usuarios u "
                "ON u.id = s.user_id "
                "WHERE s.ultimo_latido >= ? GROUP BY u.id "
                "ORDER BY latido DESC", (cutoff,)).fetchall()
            out = []
            for row in rows:
                item = self._user_public(row)
                item["ultimo_latido"] = _iso(row["latido"])
                item["hace_s"] = round(_now() - row["latido"], 1)
                item["mesa_actual"] = row["mesa_actual"]
                item["asignaciones"] = self.assignments_for_user(
                    row["id"])
                out.append(item)
            return out

    def connected_sessions(self) -> list[dict]:
        """Los conectados AHORA, POR SESIÓN (punto 2 de la
        lista, 2026-12-03): con multi-sesión un mismo usuario
        puede estar en dos emuladores a la vez, y la vista de
        Conectados debe mostrarlo POR DISPOSITIVO, no colapsado
        por usuario. Cada sesión viva (cada login en cada
        emulador) es una fila, con su mesa y la antigüedad de
        su último latido. La identidad del dispositivo (el
        AndroidID) vive en las asignaciones de la mesa: la
        vista la cruza por usuario y mesa."""
        cutoff = _now() - self.presence_window
        with self._lock:
            rows = self._conn.execute(
                "SELECT u.*, s.ultimo_latido AS latido, "
                "s.mesa_actual AS mesa_actual "
                "FROM sesiones_jugador s JOIN usuarios u "
                "ON u.id = s.user_id "
                "WHERE s.ultimo_latido >= ? "
                "ORDER BY s.ultimo_latido DESC",
                (cutoff,)).fetchall()
            out = []
            for row in rows:
                item = self._user_public(row)
                item["ultimo_latido"] = _iso(row["latido"])
                item["hace_s"] = round(_now() - row["latido"], 1)
                item["mesa_actual"] = row["mesa_actual"]
                item["asignaciones"] = self.assignments_for_user(
                    row["id"])
                out.append(item)
            return out

    # ------------------------------------------------------------------
    # asignaciones (letra + modelo por mesa)
    # ------------------------------------------------------------------
    def _log_assignment(self, table_id, letra, user_id, accion,
                        modelo, dispositivo=None) -> None:
        self._conn.execute(
            "INSERT INTO registro_asignaciones (at, table_id, "
            "letra, user_id, dispositivo, accion, modelo) VALUES "
            "(?, ?, ?, ?, ?, ?, ?)",
            (_now(), int(table_id), letra,
             int(user_id) if user_id is not None else None,
             dispositivo, accion, modelo))

    def _release_auto_assignments(self, user_id: int) -> int:
        """Libera TODAS las letras automáticas de un usuario
        (al cerrar sesión o al desactivar su cuenta): vuelven
        al pool de la mesa. Las manuales no se tocan.
        Devuelve cuántas liberó. Llamar con el candado puesto
        y confirmar (commit) fuera."""
        rows = self._conn.execute(
            "SELECT table_id, letra, modelo FROM asignaciones "
            "WHERE user_id = ? AND origen = 'automatica'",
            (int(user_id),)).fetchall()
        for row in rows:
            self._conn.execute(
                "DELETE FROM asignaciones WHERE table_id = ? "
                "AND user_id = ?",
                (row["table_id"], int(user_id)))
            self._log_assignment(row["table_id"], row["letra"],
                                 user_id, "auto_liberada",
                                 row["modelo"])
        return len(rows)

    def release_auto_assignments_for_device(
            self, dispositivo: str) -> int:
        """Libera TODAS las letras automáticas de UN DISPOSITIVO
        (todas las mesas): vuelven al pool. Las manuales no se
        tocan, y las de los OTROS dispositivos del mismo usuario
        tampoco. Devuelve cuántas liberó. Como los demás métodos
        públicos: toma el candado y confirma (commit) dentro —
        el único llamador es la desconexión CC, un evento
        aislado, no parte de una transacción mayor."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT table_id, letra, user_id, modelo FROM "
                "asignaciones WHERE dispositivo = ? AND origen = "
                "'automatica'", (str(dispositivo),)).fetchall()
            for row in rows:
                self._conn.execute(
                    "DELETE FROM asignaciones WHERE table_id = ? "
                    "AND letra = ?",
                    (row["table_id"], row["letra"]))
                self._log_assignment(row["table_id"], row["letra"],
                                     row["user_id"], "auto_liberada",
                                     row["modelo"], str(dispositivo))
            self._conn.commit()
            return len(rows)

    def _user_is_live(self, user_id: int) -> bool:
        """¿Tiene este usuario una sesión con latido dentro de
        la ventana de presencia? Solo un jugador VIVO sostiene
        su letra automática: si su pantalla desapareció sin
        cerrar sesión, la letra vuelve al pool sola."""
        cutoff = _now() - self.presence_window
        row = self._conn.execute(
            "SELECT COUNT(*) FROM sesiones_jugador WHERE "
            "user_id = ? AND ultimo_latido >= ?",
            (int(user_id), cutoff)).fetchone()
        return bool(row and row[0])

    def assign(self, table_id: int, user_id: int, letra: str,
               modelo: str | None, *, variant: str,
               dispositivo: str | None = None) -> dict:
        """Asigna letra y modelo a un usuario en una mesa:
        es la palabra del ADMINISTRADOR (origen «manual»).

        La letra es única por mesa. Si la tiene otro jugador
        con asignación MANUAL, es error (el admin desasigna
        primero, nada manual se mueve en silencio). Si la
        tiene con asignación AUTOMÁTICA, el admin MANDA: la
        toma y el dueño automático queda sin letra (su lógica
        le rellenará otra libre en su próximo latido). El
        modelo se valida contra el catálogo de la variante:
        un modelo de otro juego es error, nunca se guarda.

        El «dispositivo» es la clave usuario + "-" + AndroidID
        de la pantalla; sin él la asignación queda reservada
        para el usuario (dispositivo = su usuario, sin
        reclamar) y el primer dispositivo suyo que entre con
        ``auto_assign`` la reclama.
        """
        letra = (letra or "").strip().upper()
        if letra not in LETRAS:
            raise PanelError("LETRA_INVALIDA",
                             f"La letra debe ser una de la A a la Z (vino "
                             f"«{letra}»).")
        allowed = model_ids_for_variant(variant)
        if modelo is not None and modelo not in allowed:
            raise PanelError(
                "MODELO_NO_APLICA",
                f"El modelo «{modelo}» no aplica a una mesa "
                f"{variant}: los de esta mesa son "
                f"{', '.join(allowed) or 'ninguno'}.")
        with self._lock:
            fila_usuario = self._get_user(user_id)
            if fila_usuario is None:
                raise PanelError("USUARIO_NO_EXISTE",
                                 "Ese usuario no existe.", 404)
            dispositivo = dispositivo or fila_usuario["usuario"]
            holder = self._conn.execute(
                "SELECT user_id, origen, dispositivo FROM "
                "asignaciones WHERE "
                "table_id = ? AND letra = ?",
                (int(table_id), letra)).fetchone()
            if holder is not None \
                    and holder["user_id"] == int(user_id) \
                    and holder["dispositivo"] != dispositivo:
                # El MISMO jugador ya tiene esta letra por otra
                # vía (la automática, registrada con la clave de
                # su dispositivo): la manual la REEMPLAZA. Sin
                # este reemplazo, el INSERT de abajo no pisaba la
                # fila (su ON CONFLICT es por (table_id,
                # dispositivo), y el dispositivo difiere) y moría
                # con IntegrityError UNIQUE (table_id, letra) —
                # la petición HTTP quedaba sin respuesta
                # (A-116, resistencia 2026-12-05).
                self._conn.execute(
                    "DELETE FROM asignaciones WHERE table_id = ? "
                    "AND letra = ?",
                    (int(table_id), letra))
                self._log_assignment(
                    table_id, letra, holder["user_id"],
                    "auto_reemplazada", None, holder["dispositivo"])
                holder = None
            if holder is not None \
                    and holder["user_id"] != int(user_id):
                if holder["origen"] == "manual":
                    raise PanelError(
                        "LETRA_OCUPADA",
                        f"La letra {letra} de esta mesa ya la "
                        f"tiene otro jugador por asignación del "
                        f"administrador; desasígnala primero.")
                # El admin manda sobre lo automático: desplaza.
                self._conn.execute(
                    "DELETE FROM asignaciones WHERE table_id = ? "
                    "AND letra = ?",
                    (int(table_id), letra))
                self._log_assignment(
                    table_id, letra, holder["user_id"],
                    "auto_desplazada", None, holder["dispositivo"])
            self._conn.execute(
                "INSERT INTO asignaciones (table_id, letra, "
                "user_id, dispositivo, modelo, origen, "
                "actualizado_en) VALUES "
                "(?, ?, ?, ?, ?, 'manual', ?) "
                "ON CONFLICT(table_id, dispositivo) "
                "DO UPDATE SET letra = excluded.letra, "
                "user_id = excluded.user_id, "
                "modelo = excluded.modelo, "
                "origen = 'manual', "
                "actualizado_en = excluded.actualizado_en",
                (int(table_id), letra, int(user_id), dispositivo,
                 modelo, _now()))
            self._log_assignment(table_id, letra, user_id,
                                 "asignar", modelo, dispositivo)
            self._conn.commit()
            return self._assignment_row(table_id, letra)

    def auto_assign(self, user_id: int, table_id: int, *,
                    variant: str, dispositivo: str | None = None,
                    is_live=None, mano_actual=None) -> dict | None:
        """LA ASIGNACIÓN AUTOMÁTICA por orden de conexión
        (regla del Ingeniero, 2026-12-01 00:33).

        Al entrar a una mesa, el DISPOSITIVO (no el usuario:
        un mismo usuario puede jugar desde varias pantallas a
        la vez) recibe SOLO la primera letra libre (A, luego
        B, luego C) con el modelo por defecto de la variante,
        y ya puede jugar sin esperar al administrador.
        Devuelve la asignación o None si las 26 letras están
        ocupadas (queda conectado, en espera).

        Nunca pisa lo manual: una letra con asignación manual
        está ocupada aunque su dueño no esté conectado, y un
        dispositivo que ya tiene asignación en la mesa (manual
        o automática) la conserva tal cual. Si el admin reservó
        una letra manual para este usuario sin reclamar
        (dispositivo == usuario), este dispositivo la RECLAMA.
        Las letras automáticas de dispositivos que ya no están
        vivos se reciclan: la vida se pregunta con ``is_live``
        (por dispositivo) cuando se pasa, o con la presencia
        del usuario (``_user_is_live``) cuando no.
        """
        with self._lock:
            fila_usuario = self._get_user(user_id)
            if fila_usuario is None:
                return None
            usuario = fila_usuario["usuario"]
            dispositivo = dispositivo or usuario
            # (a) Este dispositivo YA tiene letra en la mesa.
            existing = self.assignment_for_device_on(
                dispositivo, table_id)
            if existing is not None:
                return existing
            # (b) Reclamo de manual: el admin reservó una letra
            # para el usuario sin dispositivo; el primer
            # dispositivo suyo que entra se la queda.
            manual = self._conn.execute(
                "SELECT letra, modelo FROM asignaciones WHERE "
                "table_id = ? AND user_id = ? AND origen = "
                "'manual' AND dispositivo = ?",
                (int(table_id), int(user_id), usuario)).fetchone()
            if manual is not None:
                self._conn.execute(
                    "UPDATE asignaciones SET dispositivo = ?, "
                    "actualizado_en = ? WHERE table_id = ? "
                    "AND letra = ?",
                    (dispositivo, _now(), int(table_id),
                     manual["letra"]))
                self._log_assignment(
                    table_id, manual["letra"], user_id,
                    "auto_reclamar", manual["modelo"], dispositivo)
                self._conn.commit()
                return self._assignment_row(table_id,
                                            manual["letra"])
            rows = self._conn.execute(
                "SELECT letra, user_id, dispositivo, origen FROM "
                "asignaciones WHERE table_id = ?",
                (int(table_id),)).fetchall()
            occupied = set()
            for row in rows:
                if row["origen"] == "manual":
                    occupied.add(row["letra"])
                else:
                    if is_live is not None:
                        vive = is_live(row["dispositivo"])
                    else:
                        vive = self._user_is_live(row["user_id"])
                    if vive:
                        occupied.add(row["letra"])
                    else:
                        # Automática de un dispositivo muerto: se
                        # recicla y la letra vuelve al pool.
                        self._conn.execute(
                            "DELETE FROM asignaciones WHERE "
                            "table_id = ? AND letra = ?",
                            (int(table_id), row["letra"]))
                        self._log_assignment(
                            table_id, row["letra"], row["user_id"],
                            "auto_reciclada", None,
                            row["dispositivo"])
            free = [letra for letra in LETRAS
                    if letra not in occupied]
            if not free:
                self._conn.commit()
                return None
            letra = free[0]
            # El modelo automático: en Omaha manda el DEFAULT
            # POR COMPOSICIÓN con el tamaño del equipo YA
            # sentado (los que quedan tras el reciclaje + este
            # que entra); en las demás variantes, su neutro.
            n_equipo = self._conn.execute(
                "SELECT COUNT(*) FROM asignaciones WHERE "
                "table_id = ?",
                (int(table_id),)).fetchone()[0] + 1
            modelo = composition_default_model(variant, n_equipo)
            if modelo is None:
                modelo = default_model_for_variant(variant)
            self._conn.execute(
                "INSERT INTO asignaciones (table_id, letra, "
                "user_id, dispositivo, modelo, origen, "
                "actualizado_en) "
                "VALUES (?, ?, ?, ?, ?, 'automatica', ?)",
                (int(table_id), letra, int(user_id), dispositivo,
                 modelo, _now()))
            self._log_assignment(table_id, letra, user_id,
                                 "auto_asignar", modelo, dispositivo)
            # Al cambiar el tamaño del equipo, el default por
            # composición se reaplica a TODAS las automáticas
            # de la mesa (las manuales son la palabra del
            # admin y no se tocan). Va por modelo_pendiente:
            # entra en la siguiente mano, nunca a mitad de
            # la que se está jugando.
            self._refresh_auto_models(table_id, variant,
                                      mano_actual=mano_actual)
            self._conn.commit()
            return self._assignment_row(table_id, letra)

    def _refresh_auto_models(self, table_id: int,
                             variant: str,
                             mano_actual=None) -> None:
        """Reaplica el default por composición a las
        asignaciones AUTOMÁTICAS de la mesa. Se llama con el
        candado puesto, justo después de sentarse un
        dispositivo nuevo: si la mesa pasó de solo a pareja
        (o a trío), las marchas automáticas se mueven juntas,
        igual que hace la capa de marchas cuando nadie fijó
        una selección a mano.

        El cambio NO entra a mitad de mano: se deja como
        PENDIENTE (``modelo_pendiente`` con la mano vigente
        como referencia) y lo aplica ``apply_pending_models``
        al ver una mano distinta, igual que un cambio pedido
        por el admin. Una asignación que ya trae un pendiente
        (palabra del admin) no se pisa."""
        if composition_default_model(variant, 1) is None:
            return
        rows = self._conn.execute(
            "SELECT letra, user_id, dispositivo, modelo, "
            "origen, modelo_pendiente FROM asignaciones "
            "WHERE table_id = ?",
            (int(table_id),)).fetchall()
        modelo = composition_default_model(variant, len(rows))
        if modelo is None:
            return
        for r in rows:
            if r["origen"] == "automatica" \
                    and r["modelo"] != modelo \
                    and r["modelo_pendiente"] is None:
                self.set_modelo_pendiente(
                    table_id, r["letra"], modelo,
                    variant=variant, mano_actual=mano_actual)

    def unassign(self, table_id: int, user_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT letra, modelo FROM asignaciones WHERE "
                "table_id = ? AND user_id = ?",
                (int(table_id), int(user_id))).fetchone()
            if row is None:
                return False
            self._conn.execute(
                "DELETE FROM asignaciones WHERE table_id = ? "
                "AND user_id = ?", (int(table_id), int(user_id)))
            self._log_assignment(table_id, row["letra"], user_id,
                                 "desasignar", row["modelo"])
            self._conn.commit()
            return True

    # ------------------------------------------------------------------
    # cambio de modelo DESDE LA VISTA EN VIVO (punto 8 de la
    # lista del Ingeniero, 2026-12-03): el admin escoge el
    # modelo en la propia mesa en vivo y el cambio entra EN
    # LA SIGUIENTE MANO, nunca a mitad de la que se está
    # jugando. El servidor anota el modelo pendiente con la
    # mano vigente al pedirlo y lo aplica al ver una mano
    # distinta (``apply_pending_models``).
    # ------------------------------------------------------------------
    def set_modelo_pendiente(self, table_id: int, letra: str,
                             modelo: str, *, variant: str,
                             mano_actual=None) -> dict:
        """Deja ``modelo`` como pendiente de la asignación de
        esa letra: el modelo vigente NO se toca. El modelo se
        valida contra el catálogo de la variante, igual que
        en ``assign``."""
        letra = (letra or "").strip().upper()
        allowed = model_ids_for_variant(variant)
        if modelo not in allowed:
            raise PanelError(
                "MODELO_NO_APLICA",
                f"El modelo «{modelo}» no aplica a una mesa "
                f"{variant}: los de esta mesa son "
                f"{', '.join(allowed) or 'ninguno'}.")
        with self._lock:
            row = self._assignment_row(table_id, letra)
            if row is None:
                raise PanelError(
                    "SIN_ASIGNACION",
                    f"La letra {letra} no tiene asignación en "
                    f"esta mesa: no hay a quién cambiarle el "
                    f"modelo.", 404)
            self._conn.execute(
                "UPDATE asignaciones SET modelo_pendiente = ?, "
                "modelo_pendiente_mano = ?, actualizado_en = ? "
                "WHERE table_id = ? AND letra = ?",
                (modelo, None if mano_actual is None
                 else str(mano_actual), _now(), int(table_id),
                 letra))
            self._log_assignment(table_id, letra, row["user_id"],
                                 "modelo_pendiente", modelo,
                                 row["dispositivo"])
            self._conn.commit()
            return self._assignment_row(table_id, letra)

    def apply_pending_models(self, table_id: int,
                             mano_actual=None) -> list[dict]:
        """Aplica los modelos pendientes de la mesa cuyos
        cambios se pidieron en una mano DISTINTA a la actual
        (o antes de que hubiera mano): esos ya están «en la
        siguiente mano». Devuelve las asignaciones cambiadas.
        Lo llama el servidor antes de cada evento del feed."""
        applied = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT letra, modelo_pendiente, "
                "modelo_pendiente_mano, user_id, dispositivo "
                "FROM asignaciones WHERE table_id = ? AND "
                "modelo_pendiente IS NOT NULL",
                (int(table_id),)).fetchall()
            for r in rows:
                pedida = r["modelo_pendiente_mano"]
                if pedida is not None and mano_actual is not None \
                        and str(mano_actual) == pedida:
                    continue  # sigue la misma mano: aún no toca
                self._conn.execute(
                    "UPDATE asignaciones SET modelo = ?, "
                    "modelo_pendiente = NULL, "
                    "modelo_pendiente_mano = NULL, "
                    "actualizado_en = ? WHERE table_id = ? AND "
                    "letra = ?",
                    (r["modelo_pendiente"], _now(),
                     int(table_id), r["letra"]))
                self._log_assignment(
                    table_id, r["letra"], r["user_id"],
                    "modelo_aplicado", r["modelo_pendiente"],
                    r["dispositivo"])
                applied.append(
                    self._assignment_row(table_id, r["letra"]))
            if applied:
                self._conn.commit()
            return applied

    # ------------------------------------------------------------------
    # nombres de rivales (punto 8): el admin le pone nombre a
    # un rival en la vista en vivo y el nombre queda ligado a
    # su ``rival_ref`` en ESA mesa, persistente entre manos y
    # sesiones: es el «contra quién» del banco de manos.
    # ------------------------------------------------------------------
    def rival_names(self, table_id: int) -> dict:
        """{rival_ref: nombre} puestos por el admin en la
        mesa (solo los que tienen nombre)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT rival_ref, nombre FROM nombres_rivales "
                "WHERE table_id = ?", (int(table_id),)).fetchall()
            return {r["rival_ref"]: r["nombre"] for r in rows}

    def set_rival_name(self, table_id: int, rival_ref: str,
                       nombre: str) -> dict:
        """Pone (o quita, con el nombre vacío) el nombre de un
        rival de la mesa. Devuelve el mapa vigente."""
        ref = str(rival_ref or "").strip()
        if not ref:
            raise PanelError("RIVAL_INVALIDO",
                             "Falta la referencia del rival.")
        clean = " ".join(str(nombre or "").split())[:60]
        with self._lock:
            if clean:
                self._conn.execute(
                    "INSERT INTO nombres_rivales (table_id, "
                    "rival_ref, nombre, actualizado_en) VALUES "
                    "(?, ?, ?, ?) ON CONFLICT(table_id, "
                    "rival_ref) DO UPDATE SET nombre = "
                    "excluded.nombre, actualizado_en = "
                    "excluded.actualizado_en",
                    (int(table_id), ref, clean, _now()))
            else:
                self._conn.execute(
                    "DELETE FROM nombres_rivales WHERE "
                    "table_id = ? AND rival_ref = ?",
                    (int(table_id), ref))
            self._conn.commit()
            return self.rival_names(table_id)

    def _assignment_row(self, table_id: int, letra: str) -> dict:
        # LEFT JOIN a propósito (2026-12-03): una asignación
        # cuyo usuario ya no existe (bases que pasaron por
        # migraciones) NO debe tumbar la lectura de TODAS las
        # asignaciones de la mesa — eso dejaba el panel sin
        # cargar (Conectados moría con la conexión cortada).
        # La fila se devuelve con un nombre de respaldo y el
        # admin la puede desasignar.
        row = self._conn.execute(
            "SELECT a.*, u.usuario FROM asignaciones a LEFT "
            "JOIN usuarios u ON u.id = a.user_id WHERE "
            "a.table_id = ? AND a.letra = ?",
            (int(table_id), letra)).fetchone()
        if row is None:
            return None
        return {"table_id": row["table_id"], "letra": row["letra"],
                "user_id": row["user_id"],
                "usuario": row["usuario"]
                or f"u{row['user_id']}",
                "dispositivo": row["dispositivo"],
                "modelo": row["modelo"],
                "modelo_pendiente": row["modelo_pendiente"],
                "modelo_pendiente_mano":
                    row["modelo_pendiente_mano"],
                "origen": row["origen"],
                "actualizado_en": _iso(row["actualizado_en"])}

    def assignments(self, table_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT letra FROM asignaciones WHERE table_id = ? "
                "ORDER BY letra", (int(table_id),)).fetchall()
            return [self._assignment_row(table_id, r["letra"])
                    for r in rows]

    def assignments_for_user(self, user_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT table_id, letra FROM asignaciones WHERE "
                "user_id = ? ORDER BY table_id",
                (int(user_id),)).fetchall()
            return [self._assignment_row(r["table_id"], r["letra"])
                    for r in rows]

    def assignment_for_user_on(self, user_id: int,
                               table_id) -> dict | None:
        """La asignación de ESTE usuario en ESTA mesa, o None."""
        if table_id is None:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT letra FROM asignaciones WHERE "
                "table_id = ? AND user_id = ?",
                (int(table_id), int(user_id))).fetchone()
            if row is None:
                return None
            return self._assignment_row(int(table_id), row["letra"])

    def assignment_for_device_on(self, dispositivo: str,
                                 table_id) -> dict | None:
        """La asignación de ESTE DISPOSITIVO en ESTA mesa, o
        None: un mismo usuario puede tener dos letras en la
        misma mesa (una por pantalla) y esta es la que distingue
        cada pantalla."""
        if table_id is None or not dispositivo:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT letra FROM asignaciones WHERE "
                "table_id = ? AND dispositivo = ?",
                (int(table_id), str(dispositivo))).fetchone()
            if row is None:
                return None
            return self._assignment_row(int(table_id), row["letra"])

    def assignment_for_letter(self, table_id: int,
                              letra: str) -> dict | None:
        """La asignación de ESTA letra en ESTA mesa, o None:
        sin fila, esa pantalla no está en la mesa del equipo."""
        with self._lock:
            row = self._conn.execute(
                "SELECT letra FROM asignaciones WHERE "
                "table_id = ? AND letra = ?",
                (int(table_id), str(letra))).fetchone()
            if row is None:
                return None
            return self._assignment_row(int(table_id), row["letra"])

    # ------------------------------------------------------------------
    # atribución de manos (el cerebro → las estadísticas)
    # ------------------------------------------------------------------
    def attribute_pending_hands(self, table_id: int,
                                seat_to_user: dict) -> int:
        """Atribuye al usuario de cada pantalla las manos
        cerradas de la mesa que aún no tienen dueño.

        ``seat_to_user``: {asiento: (user_id, letra, modelo)}
        — el mapa que el servidor construye con la unión
        (pantalla → su asiento) y las asignaciones del panel.
        Lee la base de manos reales y escribe SOLO en la
        tabla propia ``mano_usuarios``: es idempotente (una
        mano ya atribuida no se toca) y devuelve cuántas
        filas nuevas escribió.
        """
        if not seat_to_user:
            return 0
        conn = self._hands_conn()
        if conn is None:
            return 0
        # EL MARCADOR DE REINICIO manda también aquí: tras un
        # reinicio de estadísticas, las manos del banco
        # anteriores al marcador NO se vuelven a atribuir
        # (si se atribuyeran, los contadores «volverían
        # solos» a los números viejos). Solo se atribuyen las
        # manos cerradas después del reinicio (id mayor que
        # el del marcador; el banco numera al cerrar).
        mano_min = self.stats_epoch()["mano_id"]
        try:
            hands = conn.execute(
                "SELECT id, sesion_feed, bb FROM manos WHERE "
                "table_id = ? AND cerrada = 'hand_end' "
                "AND id > ?",
                (int(table_id), mano_min)).fetchall()
            written = 0
            with self._lock:
                for hand in hands:
                    done = self._conn.execute(
                        "SELECT COUNT(*) FROM mano_usuarios "
                        "WHERE mano_id = ?",
                        (hand["id"],)).fetchone()[0]
                    if done:
                        continue
                    seats = conn.execute(
                        "SELECT seat, neto FROM mano_asientos "
                        "WHERE mano_id = ? AND neto IS NOT NULL",
                        (hand["id"],)).fetchall()
                    for row in seats:
                        owner = seat_to_user.get(int(row["seat"]))
                        if owner is None:
                            continue
                        user_id, letra, modelo = owner
                        cur = self._conn.execute(
                            "INSERT OR IGNORE INTO mano_usuarios "
                            "(mano_id, table_id, sesion, seat, "
                            "user_id, letra, modelo, neto, bb, "
                            "registrada_en) VALUES (?, ?, ?, ?, "
                            "?, ?, ?, ?, ?, ?)",
                            (hand["id"], int(table_id),
                             hand["sesion_feed"], int(row["seat"]),
                             int(user_id), letra, modelo,
                             float(row["neto"]),
                             float(hand["bb"] or 1.0), _now()))
                        written += cur.rowcount
                self._conn.commit()
            return written
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # estadísticas (desde la base de manos reales, solo lectura)
    # ------------------------------------------------------------------
    def _meta_get(self, clave: str):
        row = self._conn.execute(
            "SELECT valor FROM panel_meta WHERE clave = ?",
            (clave,)).fetchone()
        return None if row is None else row["valor"]

    def _meta_set(self, clave: str, valor) -> None:
        self._conn.execute(
            "INSERT INTO panel_meta (clave, valor) VALUES (?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor = "
            "excluded.valor", (clave, None if valor is None
                               else str(valor)))

    def stats_epoch(self) -> dict:
        """El MARCADOR de reinicio vigente: desde cuándo
        cuentan las estadísticas (el último reinicio, o None
        si nunca se han reiniciado). Guarda el instante y el
        id de la última mano del banco en ese momento: las
        manos del banco con id menor o igual son anteriores
        al reinicio y ya no cuentan ni se vuelven a atribuir
        (el banco en sí no se toca)."""
        with self._lock:
            ts_raw = self._meta_get("stats_desde_ts")
            mano_raw = self._meta_get("stats_desde_mano_id")
        ts = float(ts_raw) if ts_raw else 0.0
        mano_id = int(mano_raw) if mano_raw else 0
        return {"desde": _iso(ts) if ts else None,
                "desde_ts": ts, "mano_id": mano_id}

    def reset_stats(self) -> dict:
        """REINICIO DE ESTADÍSTICAS (punto 3 de la lista del
        Ingeniero, 2026-12-03, con el mecanismo preciso del
        reporte de Nena): los contadores vuelven a cero
        BORRANDO la tabla de atribución ``mano_usuarios`` Y
        guardando un MARCADOR de reinicio (instante + id de
        la última mano del banco en ese momento).

        El marcador es lo que impide que los números viejos
        «vuelvan solos»: el atribuidor solo atribuye manos
        del banco con id MAYOR que el del marcador (las
        cerradas después del reinicio), y las lecturas de
        respaldo/equipo que van directo al banco cortan en el
        mismo punto.

        El banco ``manos_reales.sqlite`` NO se toca: es el
        material de estudio y la fuente de las mediciones de
        combinaciones (puntos 9 y 10). Borrarlo sería
        irreversible y no es lo pedido.
        (La propuesta aplicada es la de la lista: contadores
        a cero conservando el historial; el borrado total
        solo se haría con su orden expresa.)"""
        mano_id = 0
        conn = self._hands_conn()
        if conn is not None:
            try:
                row = conn.execute(
                    "SELECT COALESCE(MAX(id), 0) AS m FROM manos"
                ).fetchone()
                mano_id = int(row["m"])
            except Exception:
                mano_id = 0
            finally:
                conn.close()
        with self._lock:
            self._conn.execute("DELETE FROM mano_usuarios")
            self._meta_set("stats_desde_ts", repr(_now()))
            self._meta_set("stats_desde_mano_id", str(mano_id))
            self._conn.commit()
            return self.stats_epoch()

    @staticmethod
    def stats_limits() -> list[str]:
        return [
            "La fuente principal es la ATRIBUCIÓN: al cerrarse "
            "cada mano, el cerebro la apunta al usuario de la "
            "pantalla que ocupaba ese asiento, con la letra y "
            "el modelo que el panel tenía asignados en ese "
            "momento. Por eso el desglose por modelo solo "
            "existe para las manos atribuidas.",
            "Las manos alimentadas ANTES de activar el panel "
            "(o sin pantalla que declare su asiento) no tienen "
            "dueño: para esas se usa el respaldo del «nombre "
            "en mesa» — cuentan para el usuario cuyo nombre "
            "en mesa coincide con el nombre del asiento del "
            "equipo en el elenco grabado.",
            "Solo cuentan las manos cerradas con reparto "
            "(cerrada = hand_end) y con neto registrado.",
        ]

    def _stats_attributed(self, user_id: int):
        """(total, por_sesion, por_modelo) desde mano_usuarios,
        contando SOLO lo atribuido desde la época vigente (el
        último reinicio de estadísticas, si lo hubo)."""
        desde_ts = self.stats_epoch()["desde_ts"]
        filtro = " AND registrada_en >= ?" if desde_ts else ""
        params = (int(user_id),) + ((desde_ts,) if desde_ts
                                    else ())
        with self._lock:
            total = self._conn.execute(
                "SELECT COUNT(*) AS manos, "
                "COALESCE(SUM(neto), 0) AS neto, "
                "COALESCE(SUM(neto / bb), 0) AS neto_bb "
                "FROM mano_usuarios WHERE user_id = ?" + filtro,
                params).fetchone()
            sessions = self._conn.execute(
                "SELECT table_id, sesion, COUNT(*) AS manos, "
                "COALESCE(SUM(neto), 0) AS neto, "
                "COALESCE(SUM(neto / bb), 0) AS neto_bb "
                "FROM mano_usuarios WHERE user_id = ?" + filtro +
                " GROUP BY table_id, sesion "
                "ORDER BY table_id, sesion",
                params).fetchall()
            models = self._conn.execute(
                "SELECT modelo, COUNT(*) AS manos, "
                "COALESCE(SUM(neto), 0) AS neto, "
                "COALESCE(SUM(neto / bb), 0) AS neto_bb "
                "FROM mano_usuarios WHERE user_id = ?" + filtro +
                " GROUP BY modelo ORDER BY modelo",
                params).fetchall()

        def block(r):
            hands = int(r["manos"])
            neto_bb = round(float(r["neto_bb"]), 4)
            return {"manos": hands,
                    "neto": round(float(r["neto"]), 2),
                    "neto_bb": neto_bb,
                    "bb100": self._bb100(neto_bb, hands)}

        return (
            block(total),
            [{"table_id": r["table_id"], "sesion": r["sesion"],
              **block(r)} for r in sessions],
            [{"modelo": r["modelo"], **block(r)} for r in models],
        )

    def _hands_conn(self):
        if not self.hands_db_path or not Path(self.hands_db_path).exists():
            return None
        conn = sqlite3.connect(
            f"file:{self.hands_db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _bb100(neto_bb: float, hands: int):
        if not hands:
            return None
        return round(neto_bb / hands * 100.0, 2)

    def user_stats(self, user_id: int) -> dict:
        """Manos, neto en fichas y en ciegas, y bb/100 del
        usuario: total, por sesión del enchufe y por modelo.

        Fuente principal: la atribución que el cerebro hace
        al cerrar cada mano (``mano_usuarios``). Respaldo
        para lo anterior al panel: el «nombre en mesa».
        """
        with self._lock:
            user = self._get_user(user_id)
            if user is None:
                raise PanelError("USUARIO_NO_EXISTE",
                                 "Ese usuario no existe.", 404)
            public = self._user_public(user)
            asign = self.assignments_for_user(user_id)
        result = {"usuario": public, "nombre_en_mesa":
                  user["nombre_en_mesa"],
                  "desde": self.stats_epoch()["desde"],
                  "modelo_actual": asign[0]["modelo"] if asign
                  else None,
                  "asignaciones": asign,
                  "fuente": "sin_datos",
                  "total": {"manos": 0, "neto": 0.0, "neto_bb": 0.0,
                            "bb100": None},
                  "por_sesion": [],
                  "por_modelo": [],
                  "limites": self.stats_limits()}
        total, por_sesion, por_modelo = self._stats_attributed(
            user_id)
        if total["manos"]:
            result.update({"fuente": "atribucion",
                           "total": total,
                           "por_sesion": por_sesion,
                           "por_modelo": por_modelo})
            return result
        name = user["nombre_en_mesa"]
        if not name:
            result["limites"] = [
                "Este perfil no tiene manos atribuidas ni "
                "«nombre en mesa»: sin esos datos no hay "
                "vínculo con el registro de manos."
            ] + result["limites"]
            return result
        conn = self._hands_conn()
        if conn is None:
            return result
        mano_id = self.stats_epoch()["mano_id"]
        try:
            total_row = conn.execute(
                "SELECT COUNT(*) AS manos, "
                "COALESCE(SUM(a.neto), 0) AS neto, "
                "COALESCE(SUM(a.neto / m.bb), 0) AS neto_bb "
                "FROM mano_asientos a JOIN manos m "
                "ON m.id = a.mano_id "
                "WHERE a.name = ? AND a.kind IN ('yo', 'compañero') "
                "AND m.cerrada = 'hand_end' AND a.neto IS NOT NULL "
                "AND m.id > ?",
                (name, mano_id)).fetchone()
            rows = conn.execute(
                "SELECT m.table_id AS table_id, "
                "m.sesion_feed AS sesion, COUNT(*) AS manos, "
                "COALESCE(SUM(a.neto), 0) AS neto, "
                "COALESCE(SUM(a.neto / m.bb), 0) AS neto_bb "
                "FROM mano_asientos a JOIN manos m "
                "ON m.id = a.mano_id "
                "WHERE a.name = ? AND a.kind IN ('yo', 'compañero') "
                "AND m.cerrada = 'hand_end' AND a.neto IS NOT NULL "
                "AND m.id > ? "
                "GROUP BY m.table_id, m.sesion_feed "
                "ORDER BY m.table_id, m.sesion_feed",
                (name, mano_id)).fetchall()
        finally:
            conn.close()
        hands = int(total_row["manos"])
        if not hands:
            return result
        neto_bb = round(float(total_row["neto_bb"]), 4)
        result.update({
            "fuente": "nombre_en_mesa",
            "total": {
                "manos": hands,
                "neto": round(float(total_row["neto"]), 2),
                "neto_bb": neto_bb,
                "bb100": self._bb100(neto_bb, hands),
            },
            "por_sesion": [
                {"table_id": r["table_id"], "sesion": r["sesion"],
                 "manos": int(r["manos"]),
                 "neto": round(float(r["neto"]), 2),
                 "neto_bb": round(float(r["neto_bb"]), 4),
                 "bb100": self._bb100(float(r["neto_bb"]),
                                      int(r["manos"]))}
                for r in rows],
        })
        return result

    def team_stats(self) -> dict:
        """El neto del EQUIPO entero (lo que el grabador ya
        suma por mano): total y por sesión."""
        result = {"total": {"manos": 0, "neto": 0.0, "neto_bb": 0.0,
                            "bb100": None},
                  "por_sesion": [],
                  "desde": self.stats_epoch()["desde"]}
        conn = self._hands_conn()
        if conn is None:
            return result
        mano_id = self.stats_epoch()["mano_id"]
        try:
            total = conn.execute(
                "SELECT COUNT(*) AS manos, "
                "COALESCE(SUM(neto_equipo), 0) AS neto, "
                "COALESCE(SUM(neto_equipo_bb), 0) AS neto_bb "
                "FROM manos WHERE cerrada = 'hand_end' "
                "AND neto_equipo IS NOT NULL AND id > ?",
                (mano_id,)).fetchone()
            rows = conn.execute(
                "SELECT table_id, sesion_feed AS sesion, "
                "COUNT(*) AS manos, "
                "COALESCE(SUM(neto_equipo), 0) AS neto, "
                "COALESCE(SUM(neto_equipo_bb), 0) AS neto_bb "
                "FROM manos WHERE cerrada = 'hand_end' "
                "AND neto_equipo IS NOT NULL AND id > ? "
                "GROUP BY table_id, sesion_feed "
                "ORDER BY table_id, sesion_feed",
                (mano_id,)).fetchall()
        finally:
            conn.close()
        hands = int(total["manos"])
        neto_bb = round(float(total["neto_bb"]), 4)
        result["total"] = {"manos": hands,
                           "neto": round(float(total["neto"]), 2),
                           "neto_bb": neto_bb,
                           "bb100": self._bb100(neto_bb, hands)}
        result["por_sesion"] = [
            {"table_id": r["table_id"], "sesion": r["sesion"],
             "manos": int(r["manos"]),
             "neto": round(float(r["neto"]), 2),
             "neto_bb": round(float(r["neto_bb"]), 4),
             "bb100": self._bb100(float(r["neto_bb"]),
                                  int(r["manos"]))}
            for r in rows]
        return result
