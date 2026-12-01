#!/usr/bin/env python3
"""EL SERVIDOR DEL EQUIPO: solo el cerebro, esperando datos.

Esta es la pieza que se sube al servidor rentado (decisión
del Ingeniero, 2026-11-30): el MISMO receptor del enchufe
(``feed_core`` + la unión de pantallas) y el MISMO cerebro
(el motor ``plo6_engine``), sin la interfaz del programa
local, sin simulador, sin mesas de práctica, sin Mata Ases.
Aquí no se reparten cartas: se reciben los datos de las
pantallas de los jugadores y se devuelve el consejo de cada
asiento en la respuesta del mismo envío.

Rutas (las únicas que existen en esta caja):

    POST /api/feed/event    un evento del contrato (con llave)
    POST /api/feed/source   el interruptor de fuente (con llave)
    GET  /api/feed/state    la foto de la mesa (con llave)
    GET  /api/feed/advice   el consejo, recalculado (con llave)
    GET  /api/feed/source   el interruptor (con llave)
    GET  /salud             «estoy vivo» (sin llave, no dice nada más)

La llave: una por pantalla, en ``feed_keys.json`` junto a
los datos (ver ``feed_keys.py``). Sin ese archivo no hay
candado, igual que en el programa local — pero en el
servidor rentado el archivo SIEMPRE va; la instalación lo
genera antes de abrir el puerto (``--generar-llaves``), y al
arrancar sin llaves esta caja lo avisa en voz alta.

Configuración: la misma del programa local —
``link_config.json`` (rol/puerto), y las variables
``PLO6_*`` de rutas (mesas, manos, feed, marchas, llaves).

Uso en la caja:

    python feed_server.py --crear-mesa "Mesa del equipo"
    python feed_server.py --generar-llaves A B C
    python feed_server.py            # a escuchar
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _find_root() -> Path:
    """La raíz del paquete: donde viven ``src/`` y ``app_local/``.

    En el repo este archivo está en ``servidor/`` (la raíz es
    su padre); en el paquete del servidor está en la raíz
    misma. Se aceptan las dos formas.
    """
    here = Path(__file__).resolve().parent
    for cand in (here, here.parent):
        if (cand / "src" / "plo6_engine").is_dir() \
                and (cand / "app_local" / "feed_core.py").is_file():
            return cand
    raise SystemExit(
        "No encuentro el motor (src/plo6_engine) ni el receptor "
        "(app_local/feed_core.py): el paquete está incompleto.")


ROOT = _find_root()
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app_local"))

from feed_core import FeedHub  # noqa: E402
from feed_keys import (  # noqa: E402
    check_feed_key,
    default_keys_path,
    generate_keys,
    load_feed_keys,
    rejection_payload,
)
from gear_core import GearStore  # noqa: E402
from hand_recorder import HandRecorder  # noqa: E402
from link_config import detect_center_ip, load_link_config  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import (  # noqa: E402
    TableNotFoundError,
    TableStore,
    build_table_state,
)

DATA_DIR = ROOT / "data"
_LOCK = threading.RLock()
_SESSIONS: dict[int, TableSession] = {}


def _clamp_int(raw, default, lo, hi):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


def _open_store() -> TableStore:
    db_path = os.environ.get("PLO6_TABLES_DB") or None
    return TableStore(db_path) if db_path else TableStore()


def _get_table(table_id):
    store = _open_store()
    try:
        return store.get_table(int(table_id))
    except TableNotFoundError:
        return None
    finally:
        store.close()


def _get_session(table):
    with _LOCK:
        session = _SESSIONS.get(table["id"])
        if session is None:
            session = TableSession(table)
            _SESSIONS[table["id"]] = session
        return session


def _reset_session(table_id):
    with _LOCK:
        _SESSIONS.pop(int(table_id), None)


def _reseat(table_id, cast):
    store = _open_store()
    try:
        table = store.get_table(int(table_id))
        for s in table["seats"]:
            if s["kind"] != "empty":
                store.unseat(int(table_id), s["seat"])
        for seat in sorted(cast):
            c = cast[seat]
            store.seat_player(int(table_id), seat, c["kind"],
                              c["name"], stack_bb=c["stack"])
    finally:
        store.close()


def _set_stacks(table_id, stacks):
    store = _open_store()
    try:
        for seat, stack in stacks.items():
            store.set_stack(int(table_id), int(seat), float(stack))
    finally:
        store.close()


def _set_big_blind(table_id, big_blind):
    store = _open_store()
    try:
        store.set_big_blind(int(table_id), float(big_blind))
    finally:
        store.close()


def _bump(table_id):
    store = _open_store()
    try:
        store.bump_version(int(table_id))
    except Exception:
        pass
    finally:
        store.close()


_GEARS = GearStore(
    config_path=os.environ.get("PLO6_GEARS_CONFIG")
    or (DATA_DIR / "gear_config.json"),
    defaults_path=os.environ.get("PLO6_GEARS_DEFAULTS") or None,
)


def _build_recorder():
    raw = os.environ.get("PLO6_HANDS_DB")
    if raw is not None and raw.strip().lower() in ("", "off", "none"):
        return None
    try:
        return HandRecorder(raw or (DATA_DIR / "manos_reales.sqlite"))
    except Exception:
        return None


_RECORDER = _build_recorder()

_FEED = FeedHub(
    get_table=_get_table,
    get_session=_get_session,
    reset_session=_reset_session,
    get_photo=lambda table_id: _photo(table_id),
    bump=_bump,
    reseat=_reseat,
    set_stacks=_set_stacks,
    set_big_blind=_set_big_blind,
    config_path=os.environ.get("PLO6_FEED_CONFIG")
    or (DATA_DIR / "feed_config.json"),
    log_path=os.environ.get("PLO6_FEED_LOG")
    or (DATA_DIR / "feed_bitacora.jsonl"),
    advice_sims=_clamp_int(os.environ.get("PLO6_FEED_ADVICE_SIMS"),
                           300, 50, 5000),
    hand_recorder=_RECORDER,
    gear_store=_GEARS,
)


def _photo(table_id):
    store = _open_store()
    try:
        table = store.get_table(int(table_id))
    except TableNotFoundError:
        return None
    finally:
        store.close()
    session = _get_session(table)
    photo = build_table_state(table, session.snapshot())
    try:
        photo["feed"] = _FEED.status(table_id)
    except Exception:
        photo["feed"] = None
    try:
        photo["gears"] = _GEARS.status(table_id, table["seats"])
    except Exception:
        photo["gears"] = None
    photo["practice"] = None  # en el servidor no hay práctica
    return photo


# ---------------------------------------------------------------------
# El candado (las mismas reglas que en el programa local)
# ---------------------------------------------------------------------

_KEYS, _KEYS_ERROR = load_feed_keys()


def _guard(headers, body=None, is_event=False):
    """(status, payload) si el candado rechaza; None si pasa."""
    if _KEYS_ERROR:
        return 503, {
            "ok": False, "code": "LLAVES_ROTAS",
            "error": "El archivo de llaves del servidor está "
                     "roto; el enchufe está cerrado."}
    if not _KEYS:
        return None
    provided = headers.get("X-Feed-Key") if headers is not None \
        else None
    if not provided and isinstance(body, dict):
        provided = body.get("feed_key")
    screen = body.get("source_screen") if isinstance(body, dict) \
        else None
    code = check_feed_key(_KEYS, provided, source_screen=screen,
                          require_screen=is_event)
    if code is None:
        return None
    return rejection_payload(code)


# ---------------------------------------------------------------------
# HTTP: solo el enchufe
# ---------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silencio en la consola
        pass

    def _send_json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",
                         "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/salud":
            self._send_json(200, {"ok": True, "servidor": "feed"})
            return
        if path not in ("/api/feed/state", "/api/feed/advice",
                        "/api/feed/source"):
            self._send_json(404, {"error": "Servidor del equipo: "
                                           "aquí solo vive el enchufe."})
            return
        guard = _guard(self.headers)
        if guard is not None:
            self._send_json(*guard)
            return
        query = urllib.parse.parse_qs(self.path.partition("?")[2])
        try:
            table_id = int(query.get("table", ["0"])[0])
        except (TypeError, ValueError):
            self._send_json(400, {"error": "Falta «table» válido."})
            return
        if _get_table(table_id) is None:
            self._send_json(
                404, {"error": f"No existe la mesa nº {table_id}."})
            return
        if path == "/api/feed/state":
            self._send_json(200, {
                "feed": _FEED.status(table_id),
                "state": _photo(table_id),
                "advice": _FEED.advice(table_id),
            })
        elif path == "/api/feed/advice":
            sims_raw = query.get("sims", [None])[0]
            sims = _clamp_int(sims_raw, 0, 50, 20000) \
                if sims_raw else None
            self._send_json(
                200, {"advice": _FEED.advice(table_id, sims=sims)})
        else:
            self._send_json(200, {"feed": _FEED.status(table_id)})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path not in ("/api/feed/event", "/api/feed/source"):
            self._send_json(404, {"error": "Servidor del equipo: "
                                           "aquí solo vive el enchufe."})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("El cuerpo debe ser un objeto JSON.")
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": f"JSON inválido: {exc}"})
            return
        guard = _guard(self.headers, body,
                       is_event=(path == "/api/feed/event"))
        if guard is not None:
            self._send_json(*guard)
            return
        if path == "/api/feed/event":
            with _LOCK:
                status, payload = _FEED.apply_event(body)
            self._send_json(status, payload)
        else:
            from feed_core import FeedError
            try:
                table_id = int(body.get("table")
                               or body.get("table_id") or 0)
            except (TypeError, ValueError):
                self._send_json(400,
                                {"error": "Falta «table» válido."})
                return
            if _get_table(table_id) is None:
                self._send_json(
                    404, {"error": f"No existe la mesa nº {table_id}."})
                return
            try:
                with _LOCK:
                    feed_status = _FEED.set_mode(
                        table_id, str(body.get("mode") or ""))
            except FeedError as exc:
                self._send_json(400, {"error": exc.message,
                                      "code": exc.code})
                return
            self._send_json(200, {"feed": feed_status,
                                  "state": _photo(table_id)})


# ---------------------------------------------------------------------
# CLI de instalación y arranque
# ---------------------------------------------------------------------

def _crear_mesa(nombre: str, variante: str, ciega: float) -> int:
    store = _open_store()
    try:
        table = store.create_table(nombre, variante,
                                   big_blind=ciega)
        table_id = table["id"]
    finally:
        store.close()
    _FEED.set_mode(table_id, "externa")
    print(f"Mesa creada: nº {table_id} «{nombre}» ({variante}), "
          "fuente externa ACTIVA.")
    print("Ese número es el «table» que va en cada evento.")
    return 0


def _generar_llaves(pantallas) -> int:
    path = default_keys_path()
    if path.exists():
        print(f"Ya existe {path}: no lo piso. Si hace falta "
              "reemplazar TODAS las llaves, borre el archivo y "
              "vuelva a correr este comando.")
        return 1
    keys = generate_keys(pantallas)
    path.write_text(
        json.dumps({"pantallas": keys}, indent=2,
                   ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(f"Archivo de llaves escrito: {path}")
    print("Llaves (se muestran UNA vez; repártalas en privado):")
    for screen, key in keys.items():
        print(f"  Pantalla {screen}: {key}")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--crear-mesa"]:
        nombre = args[1] if len(args) > 1 else "Mesa del equipo"
        variante = "PLO5"
        ciega = 1.0
        rest = args[2:]
        i = 0
        while i < len(rest):
            if rest[i] == "--variante" and i + 1 < len(rest):
                variante = rest[i + 1]
                i += 2
            elif rest[i] == "--ciega" and i + 1 < len(rest):
                ciega = float(rest[i + 1])
                i += 2
            else:
                i += 1
        return _crear_mesa(nombre, variante, ciega)
    if args[:1] == ["--generar-llaves"]:
        if len(args) < 2:
            print("Faltan las pantallas: --generar-llaves A B C")
            return 1
        return _generar_llaves(args[1:])

    host = os.environ.get("PLO6_HOST", "127.0.0.1")
    port = int(os.environ.get("PLO6_PORT", "8765"))
    explicit_host = "PLO6_HOST" in os.environ
    explicit_port = "PLO6_PORT" in os.environ
    i = 0
    while i < len(args):
        if args[i] == "--host" and i + 1 < len(args):
            host = args[i + 1]
            explicit_host = True
            i += 2
        elif args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1])
            explicit_port = True
            i += 2
        else:
            i += 1
    link_cfg, problems = load_link_config()
    for prob in problems:
        print(f"AVISO: la configuración del enlace no se "
              f"aplicó: {prob}")
    if link_cfg and link_cfg["rol"] == "centro":
        if not explicit_host:
            host = "0.0.0.0"
        if not explicit_port:
            port = link_cfg["puerto"]
    if _KEYS_ERROR:
        print(f"AVISO: {_KEYS_ERROR} — el enchufe queda CERRADO.")
    elif _KEYS:
        print(f"Enchufe protegido: {len(_KEYS)} llave(s), "
              "una por pantalla.")
    else:
        print("AVISO: no hay archivo de llaves — el enchufe "
              "está ABIERTO. En el servidor rentado genere las "
              "llaves antes de jugar (--generar-llaves).")
    server = ThreadingHTTPServer((host, port), Handler)
    print("Servidor del equipo (solo el cerebro, esperando datos)")
    print(f"Escuchando en {host}:{port}")
    if link_cfg and link_cfg["rol"] == "centro":
        ip = detect_center_ip()
        if ip:
            print(f"Dirección de esta caja en la red: {ip}:{port}")
    print("Detener: Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
