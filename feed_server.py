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
    GET  /salud             «estoy vivo» (sin llave) + agregados
                           SIN identificadores del estado CC/ingesta
                           (ver _cc_salud): totales y tiempos, sin
                           usuarios, letras, mesas ni cartas

Y SOLO si el Super Panel está configurado (cuenta del
superadministrador creada con ``--panel-crear-admin`` o la
variable ``PLO6_PANEL_ADMIN_PASSWORD_HASH``):

    GET  /panel             la página del Super Panel
    *    /panel/api/*       su API (admin con su contraseña y
                            cookie; jugadores con su token)

Sin esa configuración, ``/panel`` es 404 como todo lo demás:
en esta caja solo vive lo que se enciende a propósito.

La llave: una por pantalla, en ``feed_keys.json`` junto a
los datos (ver ``feed_keys.py``). Sin ese archivo no hay
candado, igual que en el programa local — pero en el
servidor rentado el archivo SIEMPRE va; la instalación lo
genera antes de abrir el puerto (``--generar-llaves``), y al
arrancar sin llaves esta caja lo avisa en voz alta.

Configuración: la misma del programa local —
``link_config.json`` (rol/puerto), y las variables
``PLO6_*`` de rutas (mesas, manos, feed, marchas, llaves).

HTTPS (v2.12): si el entorno trae ``PLO6_TLS_CERT`` y
``PLO6_TLS_KEY`` (rutas a los PEM), TODO el servicio —
enchufe y panel, incluido el login — viaja por HTTPS con
ese certificado propio, en el mismo puerto; el instalador
de la caja lo genera y deja las variables puestas en la
unidad de systemd. Sin las variables, HTTP plano como
siempre (la copia local no cambia). Con las variables
puestas y archivos que no cargan, el arranque FALLA con
mensaje claro: nada de caer en silencio a HTTP.

Uso en la caja:

    python feed_server.py --crear-mesa "Mesa del equipo"
    python feed_server.py --generar-llaves A B C
    PLO6_PANEL_ADMIN_PASSWORD=... python feed_server.py \
        --panel-crear-admin <usuario-del-admin>
    python feed_server.py            # a escuchar

La cuenta del superadministrador se crea SOLO en la caja:
la contraseña llega por el entorno o por la consola, se
guarda como hash en los datos locales del servidor
(``panel_config.json`` + ``panel.sqlite``, que no se
versionan) y NUNCA viaja en el código ni en el repositorio.
Después, el admin la cambia desde «Mi Perfil» en el panel.
"""

from __future__ import annotations

import json
import os
import ssl
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timezone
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

from cc_ingest import CC_CARD_MAP, CcTranslator, PppCardCodec, load_card_map  # noqa: E402
from cc_server import (  # noqa: E402
    ACTION_DELAY_MAX_MS,
    ACTION_DELAY_MIN_MS,
    CCBridge,
    delay_desde_turno,
)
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
from mesas_dinamicas import (  # noqa: E402
    TableResolutionError,
    resolve_event_table,
    table_key_of,
)
from panel_core import (  # noqa: E402
    LETRAS,
    PanelError,
    PanelStore,
    composition_default_model,
    default_panel_config_path,
    default_panel_db_path,
    gear_for_model,
    hash_password,
    load_panel_config,
    model_for_gear,
    models_for_variant,
    write_panel_config,
)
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


def _seat_one(table_id, seat, kind, name, stack):
    """Sienta UN asiento nuevo corroborado (vivo 2026-12-04, mesa
    13/14): el jugador se sentó en un asiento vacío y ya está
    jugando la mano, pero el roster no lo trae. La acción (o el
    cierre) lo corrobora y el receptor lo admite sin resetear la
    sesión; aquí queda sentado en el almacén como rival, con el
    stack mínimo que la acción prueba (el próximo snapshot/resync
    desde start_info lo corrige)."""
    store = _open_store()
    try:
        store.seat_player(int(table_id), int(seat), kind, name,
                          stack_bb=float(stack))
    finally:
        store.close()


def _set_big_blind(table_id, big_blind):
    store = _open_store()
    try:
        store.set_big_blind(int(table_id), float(big_blind))
    finally:
        store.close()


def _set_variant(table_id, variant):
    """Promoción a doble board en juego (detección por second_board):
    la mesa se declaró sencilla y el snapshot re-emitido la declara
    _DB; la mesa queda enrutada al cerebro de doble board."""
    store = _open_store()
    try:
        store.set_variant(int(table_id), str(variant))
    finally:
        store.close()


def _grow_table(table_id, num_seats):
    """Añade asientos vacíos a una mesa (mesas dinámicas, v2.13):
    la mesa crece cuando un snapshot trae un asiento más alto
    que los que tenía."""
    store = _open_store()
    try:
        store.grow_table(int(table_id), int(num_seats))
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
    seat_one=_seat_one,
    config_path=os.environ.get("PLO6_FEED_CONFIG")
    or (DATA_DIR / "feed_config.json"),
    log_path=os.environ.get("PLO6_FEED_LOG")
    or (DATA_DIR / "feed_bitacora.jsonl"),
    # Historial de bugs y parones (docs/historial_bugs.md): una
    # línea por incidente; sobrevive a reinicios y despliegues.
    historial_path=os.environ.get("PLO6_FEED_HISTORIAL")
    or (DATA_DIR / "historial_bugs.jsonl"),
    advice_sims=_clamp_int(os.environ.get("PLO6_FEED_ADVICE_SIMS"),
                           300, 50, 5000),
    hand_recorder=_RECORDER,
    gear_store=_GEARS,
    grow_table=_grow_table,
    set_variant=_set_variant,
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
# El Super Panel (SOLO si está configurado; si no, no existe)
# ---------------------------------------------------------------------

_PANEL_CFG, _PANEL_ERROR = load_panel_config()


def _hands_db_path():
    raw = os.environ.get("PLO6_HANDS_DB")
    if raw is not None and raw.strip().lower() in ("", "off", "none"):
        return None
    return raw or (DATA_DIR / "manos_reales.sqlite")


def _build_panel():
    if _PANEL_CFG is None:
        return None
    try:
        store = PanelStore(default_panel_db_path(),
                           hands_db_path=_hands_db_path())
    except Exception:
        return None
    # La cuenta inicial del superadministrador (creada al
    # instalar con --panel-crear-admin, con la contraseña
    # leída del entorno/consola de la caja, NUNCA del repo)
    # se siembra en la base local del panel: desde ahí la
    # base manda y «Mi Perfil» la puede cambiar.
    try:
        store.seed_admin_account(_PANEL_CFG["admin_usuario"],
                                 _PANEL_CFG["admin_password_hash"])
    except Exception:
        pass
    return store


_PANEL = _build_panel()


def _admin_usuario():
    """El usuario vigente del superadministrador: el de la
    base del panel si ya se sembró/cambió; si no, el de la
    configuración."""
    if _PANEL is not None:
        cuenta = _PANEL.admin_account()
        if cuenta:
            return cuenta["admin_usuario"]
    return _PANEL_CFG["admin_usuario"] if _PANEL_CFG else None

_PANEL_PAGE = Path(__file__).resolve().parent / "panel.html"


def _screen_seats(table_id):
    """{pantalla: asiento} según la unión: lo que cada pantalla
    declaró como SU héroe en su propio snapshot. Sin unión
    activa, {} (la mesa de una sola pantalla se resuelve en
    ``_panel_sync_gears`` con el asiento «yo» de la mesa)."""
    try:
        status = _FEED.status(table_id)
    except Exception:
        return {}
    out = {}
    for stream in (status.get("union") or {}).get("streams") or []:
        screen = stream.get("source_screen")
        seat = stream.get("hero_seat")
        if screen and seat is not None:
            out[str(screen)] = int(seat)
    return out


def _panel_sync_gears(table_id):
    """Escribe las asignaciones del panel donde el enchufe ya
    las respeta: la selección de marcha POR ASIENTO del
    GearStore (la misma que el consejo de Omaha y el de
    Hold'em consultan vía ``policy_for_seat``).

    El puente es pantalla → asiento: la unión sabe qué
    asiento declaró cada pantalla como suyo. Sin unión (una
    sola pantalla) y con UNA sola asignación en la mesa, la
    asignación cae en el asiento «yo». Devuelve
    {letra: asiento} con lo efectivamente aplicado.
    """
    applied = {}
    if _PANEL is None:
        return applied
    table = _get_table(table_id)
    if table is None:
        return applied
    assignments = _PANEL.assignments(table_id)
    if not assignments:
        return applied
    screen_seat = _screen_seats(table_id)
    if not screen_seat and len(assignments) == 1:
        for row in table["seats"]:
            if row.get("kind") == "yo":
                screen_seat[assignments[0]["letra"]] = int(
                    row["seat"])
                break
    for a in assignments:
        if not a["modelo"]:
            continue
        gear = gear_for_model(table["variant"], a["modelo"])
        seat = screen_seat.get(a["letra"])
        if gear is None or seat is None:
            continue
        try:
            _GEARS.set_selection(int(table_id), seat, gear)
            applied[a["letra"]] = seat
        except Exception:
            pass
    return applied


def _evento_hand_id(event):
    """El hand_id que trae el propio evento, si lo trae
    (``hand_id`` suelto o dentro de ``hand`` en un snapshot)."""
    if not isinstance(event, dict):
        return None
    if event.get("hand_id"):
        return event["hand_id"]
    hand = event.get("hand")
    if isinstance(hand, dict) and hand.get("hand_id"):
        return hand["hand_id"]
    return None


def _panel_apply_pending_models(table_id, event=None):
    """Aplica los cambios de modelo pedidos desde la vista
    en vivo cuyo turno ya llegó. La mano de referencia es la
    DEL EVENTO si la trae (el primer evento de la mano nueva
    ya entra con el modelo nuevo) y si no, la del estado del
    enchufe. Un cambio pedido a mitad de la mano N se aplica
    cuando la referencia ya no es N: nunca a mitad de la N.
    Se llama antes de aplicar el evento y otra vez después
    (la sincronización de marchas que sigue ya escribe el
    modelo nuevo)."""
    if _PANEL is None or _FEED is None:
        return
    mano = _evento_hand_id(event)
    if mano is None:
        try:
            status = _FEED.status(int(table_id))
            if isinstance(status, dict):
                mano = status.get("hand_id")
        except Exception:
            mano = None
    try:
        _PANEL.apply_pending_models(int(table_id), mano)
    except Exception:
        pass


def _dispositivo_vivo(dispositivo):
    """¿Sigue vivo este dispositivo? (para reciclar su letra
    automática cuando ya no está). Vivo = su conexión CC sigue
    abierta. Sin serial, el dispositivo es el usuario: vive si
    ALGÚN dispositivo suyo sigue conectado. Sin puente no se
    puede verificar nada: se dice que vive (no se recicla una
    letra que no se puede comprobar muerta)."""
    if _CC is not None:
        try:
            devices = _CC.connected_devices()
            if str(dispositivo) in devices:
                return True
            if "-" not in str(dispositivo):
                return any((info or {}).get("usuario") == dispositivo
                           for info in devices.values())
        except Exception:
            pass
        return False
    return True


def _panel_try_auto_assign(user, table_id, dispositivo=None,
                           mano_actual=None):
    """La asignación AUTOMÁTICA por orden de conexión: si el
    DISPOSITIVO aún no tiene letra en esta mesa, recibe la
    primera libre (con el modelo por defecto de la variante) y
    la marcha se aplica al momento. Devuelve su asignación
    vigente en la mesa, o None (las tres letras ocupadas: queda
    conectado, en espera).

    La letra es POR DISPOSITIVO, no por usuario: dos pantallas
    del mismo usuario en la misma mesa reciben letras distintas
    (la primera en sentarse = A, la segunda = B). Sin
    dispositivo (alimentador viejo), la letra es por usuario,
    como siempre.

    ``mano_actual`` es la mano vigente del evento que trae
    la sentada: el re-estampado por composición que dispara
    el auto-assign va por modelo_pendiente con esa mano como
    referencia, así entra en la siguiente mano y nunca a
    mitad de la que se está jugando."""
    if _PANEL is None or user is None or table_id is None:
        return None
    if mano_actual is None:
        try:
            status = _FEED.status(int(table_id))
            if isinstance(status, dict):
                mano_actual = status.get("hand_id")
        except Exception:
            mano_actual = None
    try:
        if dispositivo:
            asign = _PANEL.assignment_for_device_on(
                dispositivo, int(table_id))
            if asign is None:
                table = _get_table(int(table_id))
                if table is None:
                    return None
                asign = _PANEL.auto_assign(
                    user["id"], int(table_id),
                    variant=table["variant"],
                    dispositivo=dispositivo,
                    is_live=_dispositivo_vivo,
                    mano_actual=mano_actual)
        else:
            asign = _PANEL.assignment_for_user_on(user["id"],
                                                  int(table_id))
            if asign is None:
                table = _get_table(int(table_id))
                if table is None:
                    return None
                asign = _PANEL.auto_assign(user["id"], int(table_id),
                                           variant=table["variant"],
                                           mano_actual=mano_actual)
        if asign is not None:
            _panel_sync_gears(int(table_id))
        return asign
    except Exception:
        return None


# ---------------------------------------------------------------------
# Mesas dinámicas (v2.13): la mesa y la letra nacen del primer
# avistamiento, no del login ni de la creación a mano.
# ---------------------------------------------------------------------

def _resolver_evento(body, headers, usuario=None, dispositivo=None):
    """Resuelve la mesa y la letra de un evento del feed ANTES
    del candado (el candado exige mesa y letra, así que esto va
    primero) y devuelve ``(table_id, creada, table_key, letra,
    avisos)`` o None si el evento no trae huella ni usuario del
    panel (camino de siempre: llave + nº de mesa).

    ``usuario`` es el usuario del panel de la pantalla CC (su
    deviceId del CSLogin): la ingesta CC no tiene token de sesión,
    así que el usuario se resuelve por nombre en vez de por token.
    ``dispositivo`` es su clave de dispositivo (``usuario`` o
    ``usuario-AndroidID``): la letra se asigna POR DISPOSITIVO,
    no por usuario. Sin ``usuario`` el comportamiento es el de
    siempre.

    - Con huella (``table_key`` del snapshot): busca la mesa
      por huella y, si no existe y el evento es un snapshot,
      la CREA con la variante, la ciega y los asientos del
      descriptor, con la fuente externa ACTIVA desde que nace.
    - Con usuario del panel: si su DISPOSITIVO aún no tiene
      letra en esa mesa, la auto-asignación le da la primera
      libre — es el PRIMER AVISTAMIENTO el que asigna, en orden
      de llegada por mesa, no el login.
    - Normaliza ``source_screen``: la pantalla firma con su
      usuario o con su clave de dispositivo (es lo único estable
      que tiene antes de tener letra) y aquí se traduce a su
      letra, para que el candado, la unión, el consejo y el
      puente CC sigan viendo letras como siempre. Un
      ``source_screen`` que ya es letra no se toca
      (compatibilidad con el alimentador anterior).
    """
    key = table_key_of(body)
    user = _panel_token_user(headers, body)
    if user is None and usuario and _PANEL is not None:
        # Ingesta CC: la pantalla se identifica por su usuario del
        # panel (deviceId del CSLogin), sin token de sesión.
        user = _PANEL.user_for_usuario(usuario)
    if key is None and user is None:
        return None
    store = _open_store()
    try:
        table_id, creada, avisos = resolve_event_table(store, body)
    finally:
        store.close()
    if table_id is None:
        return None
    if creada:
        _FEED.set_mode(int(table_id), "externa")
    letra = None
    if user is not None:
        asign = _panel_try_auto_assign(
            user, table_id, dispositivo=dispositivo,
            mano_actual=_evento_hand_id(body))
        if asign is not None:
            letra = asign["letra"]
            screen = body.get("source_screen")
            if isinstance(screen, str) and (
                    screen == user["usuario"]
                    or (dispositivo is not None
                        and screen == dispositivo)):
                body["source_screen"] = letra
    elif isinstance(body.get("source_screen"), str) \
            and body["source_screen"] in ("A", "B", "C"):
        letra = body["source_screen"]
    return (int(table_id), bool(creada), key, letra, avisos)


def _panel_assignment_view(table, assignment):
    """La asignación con su estado de aplicación: a qué
    asiento cayó (si la pantalla ya declaró el suyo) y qué
    marcha quedó puesta en el selector.

    La mesa puede venir SIN «seats» (list_tables no los trae:
    los asientos viven en el estado vivo del feed, no en el
    dict de la mesa del panel). Antes, con una sola asignación
    y la letra sin asiento declarado, el acceso a table["seats"]
    tronaba la vista con KeyError (2026-12-03: Hugo asignó una
    letra manual y ya no pudo ver las mesas en vivo). Sin
    asientos, el asiento queda en None y la marcha cae al
    default del equipo (solo), sin tronar.
    """
    variant = table["variant"]
    screen_seat = _screen_seats(table["id"])
    seat = screen_seat.get(assignment["letra"])
    seats = table.get("seats") or []
    if seat is None and len(_PANEL.assignments(table["id"])) == 1:
        for row in seats:
            if row.get("kind") == "yo":
                seat = int(row["seat"])
                break
    gear = gear_for_model(variant, assignment["modelo"]) \
        if assignment["modelo"] else None
    aplicada = False
    if seat is not None and gear is not None:
        aplicada = _GEARS.selection(
            table["id"], seat, seats) == gear
    view = dict(assignment)
    view.update({
        "seat": seat,
        "gear": gear,
        "modelo_desde_marcha": model_for_gear(
            variant, _GEARS.selection(table["id"], seat, seats))
        if seat is not None else None,
        "aplicada": aplicada,
    })
    return view


# ---------------------------------------------------------------------
# Cartas en vivo (vista «Mesas activas» del Super Panel)
# ---------------------------------------------------------------------

def _mesa_tiene_equipo_conectado(table_id, vista):
    """True si hay al menos un jugador nuestro (héroe del equipo)
    sentado en esta mesa AHORA con su dispositivo conectado por
    CC (socket vivo en el puente). Regla estricta de Hugo
    (2026-12-04): una mesa solo aparece en «Mesas activas» si
    hay un jugador nuestro jugando en ella en este momento
    (mano en curso o héroe sentado con pantalla conectada); una
    mesa que estuvo activa hoy pero donde ya no hay nadie
    nuestro NO aparece, aunque haya tenido actividad. Sin
    puente CC (_CC es None) no se puede verificar la conexión
    viva y la mesa no cuenta como con equipo conectado."""
    if vista is None or _CC is None:
        return False
    jugadores = vista.get("jugadores") or []
    equipo_seats = {int(j["seat"]) for j in jugadores
                    if j.get("kind") in ("yo", "compañero")
                    and j.get("seat") is not None}
    if not equipo_seats:
        return False
    # Asiento -> pantalla (la unión) y pantalla -> dispositivo.
    asientos = {}
    try:
        for screen, seat in _screen_seats(table_id).items():
            asientos[int(seat)] = str(screen)
    except Exception:
        asientos = {}
    for seat in equipo_seats:
        screen = asientos.get(seat)
        dispositivo = None
        if screen:
            if _es_letra_pantalla(screen) and _PANEL is not None:
                try:
                    asign = _PANEL.assignment_for_letter(
                        int(table_id), str(screen))
                except Exception:
                    asign = None
                if asign is not None:
                    dispositivo = asign.get("dispositivo") \
                        or asign.get("usuario")
            else:
                dispositivo = screen
        if dispositivo:
            try:
                if _CC.is_connected(dispositivo):
                    return True
            except Exception:
                continue
    return False


def _mesas_activas():
    """Mesas con sus conteos de cartas en vivo, activas primero.

    SOLO aparecen las mesas con un jugador nuestro jugando
    AHORA (ver _mesa_tiene_equipo_conectado): un héroe del
    equipo sentado con su dispositivo conectado por CC (mano en
    curso o héroe sentado con pantalla conectada). Las mesas
    que estuvieron activas hoy pero donde ya no hay nadie
    nuestro NO van en la lista (regla estricta de Hugo,
    2026-12-04). Dentro de la lista, «activa» es mano en
    curso. Los conteos salen de ``FeedHub.cards_view`` (lo que
    el cerebro YA tiene del feed); una mesa sin seguimiento
    cuenta como inactiva (y sin equipo, fuera de la lista)."""
    store = _open_store()
    try:
        tables = store.list_tables()
    finally:
        store.close()
    out = []
    for t in tables:
        table_id = int(t["id"])
        vista = None
        if _FEED is not None:
            try:
                vista = _FEED.cards_view(table_id)
            except Exception:
                vista = None
        if vista is None:
            activa, fase, hand_id = False, "idle", None
            jugadores = rivales = con_cartas = 0
        else:
            jugadores = len(vista["jugadores"])
            rivales = sum(1 for j in vista["jugadores"]
                          if j["kind"] == "rival")
            con_cartas = sum(1 for j in vista["jugadores"]
                             if j["cartas"])
            activa = vista["fase"] == "hand"
            fase = vista["fase"]
            hand_id = vista["hand_id"]
        # Regla estricta: sin héroe nuestro conectado y sentado
        # ahora, la mesa no va en la lista aunque haya tenido
        # actividad hoy. (Conciliar al fusionar con la rama
        # panel-mesas-en-vivo (96a92e7): su _mesa_en_vivo() es
        # más laxa — admite updated_at últimos 10 min — y este
        # filtro estricto manda.)
        if not _mesa_tiene_equipo_conectado(table_id, vista):
            continue
        out.append({"id": table_id, "name": t["name"],
                    "variant": t["variant"],
                    "big_blind": t["big_blind"],
                    "activa": activa, "fase": fase,
                    "hand_id": hand_id, "jugadores": jugadores,
                    "rivales": rivales, "con_cartas": con_cartas})
    out.sort(key=lambda m: (not m["activa"], m["id"]))
    return out


def _es_letra_pantalla(screen) -> bool:
    """¿Es una pantalla-letra? Desde 2026-12-03 las letras
    van de la A a la Z (antes solo A, B y C): la letra es la
    que el panel asignó, sin tope de tres."""
    return isinstance(screen, str) and screen in LETRAS


def _panel_assignment_view(table, assignment):
    """La asignación con su estado de aplicación: a qué
    asiento cayó (si la pantalla ya declaró el suyo) y qué
    marcha quedó puesta en el selector."""
    variant = table["variant"]
    # Las mesas de ``list_tables`` NO traen «seats»: sin esta
    # tolerancia la vista de Conectados moría con KeyError en
    # cuanto una mesa tenía una sola asignación (la pantalla
    # aún sin asiento declarado) — el fallo del punto 0.
    seats = table.get("seats") or []
    screen_seat = _screen_seats(table["id"])
    seat = screen_seat.get(assignment["letra"])
    if seat is None and len(_PANEL.assignments(table["id"])) == 1:
        for row in seats:
            if row.get("kind") == "yo":
                seat = int(row["seat"])
                break
    gear = gear_for_model(variant, assignment["modelo"]) \
        if assignment["modelo"] else None
    aplicada = False
    if seat is not None and gear is not None:
        aplicada = _GEARS.selection(
            table["id"], seat, seats) == gear
    view = dict(assignment)
    view.update({
        "seat": seat,
        "gear": gear,
        "modelo_desde_marcha": model_for_gear(
            variant, _GEARS.selection(table["id"], seat,
                                      seats))
        if seat is not None else None,
        "aplicada": aplicada,
    })
    return view


# ---------------------------------------------------------------------
# Cartas en vivo (vista «Mesas activas» del Super Panel)
# ---------------------------------------------------------------------

def _mesa_en_vivo_view(table_id, vista):
    """La vista de cartas en vivo con las etiquetas del panel.

    Los del equipo llevan su nombre (o su usuario del panel si
    no hay nombre), SU MODELO vigente y el pendiente si el
    admin pidió un cambio que entra en la siguiente mano. Los
    rivales llevan el nombre que el admin les puso en el
    panel (ligado a su identidad en esta mesa y persistente),
    o «Rival 1», «Rival 2»… numerados en ORDEN DE ASIENTO
    (solo rivales).
    El usuario del equipo sale de la pantalla que declaró ese
    asiento: la pantalla firma con su letra (tras el primer
    avistamiento) o con su usuario; sin unión y con una sola
    asignación, esa cae en el asiento «yo», como en
    ``_panel_assignment_view``.
    """
    table = _get_table(table_id) or {}
    variant = table.get("variant") or vista["mesa"].get(
        "variant")
    seat_ref = {int(r["seat"]): r.get("rival_ref")
                for r in table.get("seats") or []}
    # La identidad estable del rival: su ``rival_ref`` del
    # elenco si lo trae; si no, el ``player_id`` de la sala
    # que el feed capturó como dato lento de ese asiento (es
    # el «contra quién» del banco de manos). Sin ninguna de
    # las dos, el rival no se puede nombrar de forma
    # persistente y queda con su «Rival N».
    if _FEED is not None:
        try:
            players = _FEED.status(table_id).get("players") or {}
        except Exception:
            players = {}
        for seat, p in players.items():
            try:
                s = int(seat)
            except (TypeError, ValueError):
                continue
            if not seat_ref.get(s) and isinstance(p, dict) \
                    and p.get("player_id") is not None:
                seat_ref[s] = str(p["player_id"])
    nombres = _PANEL.rival_names(table_id) \
        if _PANEL is not None else {}
    seat_usuario: dict[int, str] = {}
    seat_asign: dict[int, dict] = {}
    if _PANEL is not None:
        for screen, seat in _screen_seats(table_id).items():
            asign = None
            if _es_letra_pantalla(screen):
                asign = _PANEL.assignment_for_letter(
                    table_id, screen)
                if asign is not None:
                    seat_usuario[int(seat)] = asign["usuario"]
            elif screen:
                seat_usuario[int(seat)] = screen
                try:
                    asign = _PANEL.assignment_for_device_on(
                        screen, table_id)
                except Exception:
                    asign = None
            if asign is not None:
                seat_asign[int(seat)] = asign
        if not seat_usuario:
            asignaciones = _PANEL.assignments(table_id)
            if len(asignaciones) == 1:
                for j in vista["jugadores"]:
                    if j["kind"] == "yo":
                        seat_usuario[j["seat"]] = asignaciones[0][
                            "usuario"]
                        seat_asign[j["seat"]] = asignaciones[0]
                        break
    rival_n = 0
    jugadores = []
    for j in vista["jugadores"]:
        if j["kind"] == "rival":
            rival_n += 1
            ref = seat_ref.get(j["seat"])
            etiqueta = (nombres.get(ref) if ref else None) \
                or f"Rival {rival_n}"
            usuario = None
            asign = None
        else:
            ref = None
            usuario = seat_usuario.get(j["seat"])
            etiqueta = j["name"] or usuario or ""
            asign = seat_asign.get(j["seat"])
        jugadores.append({
            "seat": j["seat"], "name": j["name"],
            "kind": j["kind"], "usuario": usuario,
            "etiqueta": etiqueta, "cartas": j["cartas"],
            "folded": j["folded"],
            "rival_ref": ref,
            "modelo": asign["modelo"] if asign else None,
            "modelo_pendiente": asign["modelo_pendiente"]
            if asign else None,
            "letra": asign["letra"] if asign else None,
        })
    return {
        "mesa": vista["mesa"], "calle": vista["calle"],
        "fase": vista["fase"], "hand_id": vista["hand_id"],
        "rivales": rival_n, "boards": vista["boards"],
        "modelos": models_for_variant(variant)
        if variant else [],
        "jugadores": jugadores,
    }


def _composiciones_view(table):
    """El rendimiento MEDIDO de las combinaciones (punto 10):
    junto a cada composición, su modelo por defecto y lo que
    rindió cada marcha medida, en ciegas por 100 manos. Los
    números son los del respaldo firmado de la capa de
    marchas (``gear_defaults.json``), medidos en MESAS BOMBA
    DE DOBLE BOARD: eso se declara en la propia respuesta.
    Lo que no se midió NO se inventa: Hold'em y Mata Ases
    salen como «sin medir»."""
    info = _GEARS.defaults_info()
    view = {
        "medido_en": "Mesas bomba de doble board (PLO6_DB): "
                     "banco pareado contra el campo, defaults "
                     "firmados v2.",
        "provisional": info["provisional"],
        "variante": table["variant"] if table else None,
        "equipo_sentado": None,
        "composiciones": [],
        "sin_medir": None,
    }
    variant = table["variant"] if table else None
    if variant is not None and variant not in ("PLO5", "PLO6"):
        view["sin_medir"] = (
            f"En {variant} no hay medición por composición: "
            "el modelo automático es el neutro de la variante "
            "y cualquier número aquí sería inventado.")
        return view
    n = None
    if table is not None and _PANEL is not None:
        n = len(_PANEL.assignments(table["id"]))
    view["equipo_sentado"] = n
    actual = None
    if n is not None:
        actual = "solo" if n <= 1 else \
            "pareja" if n == 2 else "trio"
    for config in ("solo", "pareja", "trio"):
        medidas = []
        for m in models_for_variant("PLO6"):
            b = _GEARS.backing(config, m["id"])
            if b is None:
                continue
            medidas.append({
                "modelo": m["id"], "etiqueta": m["label"],
                "delta_bb100": b["delta_bb100"], "se": b["se"],
                "z": b["z"], "nivel": b["level"],
                "nota": b["note"]})
        view["composiciones"].append({
            "config": config,
            "default": info["defaults"].get(config),
            "default_modelo": composition_default_model(
                "PLO6", {"solo": 1, "pareja": 2, "trio": 3}[
                    config]),
            "es_actual": config == actual,
            "nota": info["default_notes"].get(config),
            "medidas": medidas})
    if variant == "PLO5":
        view["nota_variante"] = (
            "En PLO5 de un board manda el cerebro COMBO; las "
            "marchas por composición y sus números son los "
            "medidos en bomba de doble board.")
    return view


# ---------------------------------------------------------------------
# El candado (las mismas reglas que en el programa local)
# ---------------------------------------------------------------------

_KEYS, _KEYS_ERROR = load_feed_keys()


def _screen_of_key(headers, body=None):
    """La pantalla de la llave presentada (si es una llave
    válida del archivo), o None."""
    provided = headers.get("X-Feed-Key") if headers is not None \
        else None
    if not provided and isinstance(body, dict):
        provided = body.get("feed_key")
    if not provided:
        return None
    return _KEYS.get(str(provided))


def _panel_token_user(headers, body=None):
    """El usuario del panel dueño del token presentado
    (``X-Panel-Token`` o el campo ``panel_token``), o None.
    El token es el de la sesión del login del jugador: la
    credencial con la que SU pantalla habla con el cerebro
    cuando el panel está activo."""
    if _PANEL is None:
        return None
    token = headers.get("X-Panel-Token") if headers is not None \
        else None
    if not token and isinstance(body, dict):
        token = body.get("panel_token")
    if not token:
        return None
    try:
        return _PANEL.user_for_token(str(token))
    except Exception:
        return None


def _guard(headers, body=None, is_event=False):
    """(status, payload) si el candado rechaza; None si pasa.

    Pasan: la llave de la pantalla (el candado de siempre,
    intacto) o — con el panel activo — el token de sesión
    del login del jugador, SOLO si ese usuario tiene letra
    asignada en la mesa del evento y firma como su pantalla.
    """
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
    user = _panel_token_user(headers, body)
    if user is not None:
        if not is_event:
            return None
        table_raw = body.get("table") or body.get("table_id") \
            if isinstance(body, dict) else None
        try:
            table_id = int(table_raw) if table_raw else None
        except (TypeError, ValueError):
            table_id = None
        asign = _PANEL.assignment_for_user_on(
            user["id"], table_id) if table_id else None
        if asign is None and table_id is not None:
            # Entró con su login y aún no tiene letra: la
            # automática por orden de conexión se la da aquí
            # mismo, sin esperar al administrador.
            asign = _panel_try_auto_assign(
                user, table_id, mano_actual=_evento_hand_id(body))
        if asign is not None and screen is not None \
                and asign["letra"] == screen:
            return None
    return rejection_payload(code)


#: El consejo cuando la pantalla no tiene letra en el panel:
#: conectada sí, en la mesa del equipo no. Con la asignación
#: automática eso solo pasa si las tres letras están ocupadas
#: o si el administrador dejó a ese jugador sin letra.
_SIN_LETRA_ADVICE = {
    "available": False,
    "blocked": "sin_letra",
    "note": "Esta pantalla no tiene letra en esta mesa: las "
            "tres letras (A, B, C) están ocupadas o el "
            "administrador la dejó sin letra. En cuanto una "
            "letra quede libre, la asignación automática se "
            "la da al entrar.",
}


def _panel_screen_of(headers, body, table_id):
    """La pantalla que firma esta petición: la declarada en
    el evento, la de su llave, o la letra del usuario de su
    token en esta mesa. Si la pantalla es una clave de
    dispositivo (``usuario-AndroidID``) que aún no se tradujo
    a letra, se resuelve su letra por dispositivo."""
    if isinstance(body, dict) and body.get("source_screen"):
        screen = str(body["source_screen"])
        if screen not in ("A", "B", "C") and table_id is not None \
                and _PANEL is not None:
            try:
                asign = _PANEL.assignment_for_device_on(
                    screen, int(table_id))
            except Exception:
                asign = None
            if asign is not None:
                return asign["letra"]
        return screen
    screen = _screen_of_key(headers, body)
    if screen:
        return screen
    user = _panel_token_user(headers, body)
    if user is not None and table_id is not None:
        asign = _PANEL.assignment_for_user_on(user["id"], table_id)
        if asign is not None:
            return asign["letra"]
    return None


def _panel_block_advice(payload, table_id, screen):
    """Sin letra asignada en el panel no hay consejo en la
    mesa del equipo: se sustituye el consejo del payload."""
    if _PANEL is None or not screen:
        return payload
    try:
        if _PANEL.assignment_for_letter(
                int(table_id), str(screen)) is None:
            if payload.get("advice") is not None:
                payload = dict(payload)
                payload["advice"] = dict(_SIN_LETRA_ADVICE)
    except Exception:
        pass
    return payload


# ---------------------------------------------------------------------
# Puente CC: el consejo a la mesa como SCAction
# ---------------------------------------------------------------------

_CC = None  # CCBridge, solo cuando main() lo arranca.


def _start_cc(host):
    """Arranca el servidor CC (TCP 19001) en el mismo proceso
    que el feed. Se apaga con CC_ENABLED != 1; si no arranca,
    el feed sigue: el consejo viaja igual en la respuesta del
    POST, solo no se ejecuta solo en la mesa."""
    global _CC
    if os.environ.get("CC_ENABLED", "1") != "1":
        print("Puente CC desactivado (CC_ENABLED != 1).")
        return None
    try:
        port = int(os.environ.get("CC_PORT", "19001"))
        delay_raw = os.environ.get("CC_ACTION_DELAY_MS", "").strip()
        # Sin la variable: pausa aleatoria por decisión
        # (decision_delay_ms); con ella, retardo fijo en ms.
        delay = int(delay_raw) if delay_raw else None
        fuel = int(os.environ.get("CC_FUEL_COINS", "1000000"))
        _CC = CCBridge(host, port, fuel_coins=fuel,
                       action_delay_ms=delay)
        _cc_card_codec()  # mapa de cartas PPP confirmado en vivo
        # (CC_CARD_MAP de cc_ingest; un archivo CC_CARD_MAP manda)
        _CC.on_cspacket = _cc_ingest_packet
        # Al caer la conexión de un dispositivo se liberan sus
        # letras automáticas (las de los demás dispositivos del
        # mismo usuario no se tocan).
        _CC.on_device_disconnect = _cc_device_disconnect
        _CC.start()
        print(f"Puente CC activo en {host}:{port} "
              "(el consejo llega a la APK como SCAction).")
        return _CC
    except Exception as exc:
        print(f"AVISO: el puente CC no arrancó: {exc} — el "
              "consejo sigue viajando en la respuesta del feed.")
        _CC = None
        return None


def _cc_device_disconnect(device_key):
    """Un dispositivo CC se desconectó: se liberan sus letras
    automáticas en todas las mesas, para que otro dispositivo
    pueda tomarlas. Las letras de los OTROS dispositivos del
    mismo usuario no se tocan. Corre en el hilo de la conexión
    del puente; un fallo aquí nunca rompe el puente. (El candado
    es RLock: reentrar desde la ingesta es seguro.)"""
    if _PANEL is None:
        return
    try:
        with _LOCK:
            _PANEL.release_auto_assignments_for_device(device_key)
    except Exception:
        pass


def _cc_send_advice(table_id, screen, advice):
    """Manda el consejo de ESTE evento a la APK de la pantalla
    que lo provocó, como SCAction por el canal CC.

    El puente es letra -> DISPOSITIVO -> SCAction: la
    asignación de la letra guarda la clave de dispositivo
    (``usuario`` o ``usuario-AndroidID``) y el consejo se
    enruta a esa conexión CC. Sin consejo disponible, sin
    letra, sin dispositivo o sin conexión CC, no se manda nada
    (y nunca se rompe la respuesta del feed por esto).

    Con varias pantallas en la unión, el consejo es el del
    asiento «yo» de la mesa; solo se envía si la pantalla que
    publicó el evento es la dueña de ese asiento, para no
    mandar a otra pantalla la jugada de otro héroe.
    """
    if _CC is None or advice is None or not advice.get("available"):
        return
    decision = advice.get("decision") or {}
    if not str(decision.get("action") or ""):
        return
    if _PANEL is None or not screen:
        return
    # Números en pantalla: el consejo ya trae su
    # ``display_factor`` cuando el snapshot lo declaró (lo pone
    # feed_core al armar la decisión); si aún no lo trae, se
    # completa aquí con el factor guardado de la mesa. El puente
    # CC muestra la cantidad en unidad de pantalla y ejecuta en
    # fichas del tráfico; sin factor en ningún lado, el mensaje
    # cae a las fichas. Nunca se rompe el envío por esto.
    if decision.get("display_factor") is None \
            and decision.get("display_amount") is None:
        try:
            factor = _FEED.display_factor(int(table_id)) \
                if _FEED is not None else None
        except Exception:
            factor = None
        if factor is not None:
            decision = dict(decision)
            decision["display_factor"] = factor
    # Autodiagnóstico (2026-12-04, mesa 17: «CALL 40.0» en tráfico):
    # si el consejo va sin factor, el mensaje cae a las fichas del
    # tráfico y el jugador ve «CALL 40» en vez de «CALL 1.2». Que se
    # vea en el log AL MOMENTO (mesa/variante), no en silencio: es
    # un bug de estado declarado (snapshot sin formato/factor), no
    # un redondeo. El envío no se rompe por esto.
    if decision.get("display_factor") is None \
            and decision.get("display_amount") is None \
            and float(decision.get("amount") or 0.0) > 0:
        try:
            _v = None
            _t = _get_table(int(table_id)) if table_id is not None else None
            if _t is not None:
                _v = _t.get("variant")
        except Exception:
            _v = None
        print(f"AVISO consejo en tráfico mesa {table_id} "
              f"variante {_v}: {decision.get('action')} "
              f"{decision.get('amount')} sin display_factor "
              f"(el snapshot no declaró formato/factor; el mensaje "
              f"saldrá en fichas, no en pantalla)",
              flush=True)
    try:
        screen_seat = _screen_seats(table_id)
        hero_seat = advice.get("seat")
        if hero_seat is not None and screen in screen_seat \
                and int(screen_seat[screen]) != int(hero_seat):
            return
        asign = _PANEL.assignment_for_letter(int(table_id),
                                             str(screen))
        if asign is None:
            return
        # La clave de dispositivo de la asignación (o el usuario,
        # si la asignación es vieja y aún no trae dispositivo).
        dispositivo = asign.get("dispositivo") or asign.get("usuario")
        if not dispositivo:
            return
        # Retardo desde que empezó el turno (cambio de Hugo
        # 2026-12-04): la acción debe caer 1-3 s después de que
        # le toca el turno al héroe, NO 1-3 s después de que
        # llega el consejo — entre el cálculo y que aparezca el
        # consejo ya se va el tiempo y el clic nunca llega. Se
        # descuenta lo ya transcurrido desde que empezó el turno
        # (turn_started_at de la sesión); si ya pasaron más de
        # 3 s, el clic es inmediato. Sin sello de turno, se usa
        # el aleatorio normal (decision_delay_ms). Se lee
        # _SESSIONS directo, sin _get_session (que toma _LOCK
        # y puede crear sesión): el consejo se manda FUERA del
        # candado global, y aquí no se toca.
        delay_ms = None
        try:
            _sesion = _SESSIONS.get(int(table_id)) \
                if table_id is not None else None
            _inicio = getattr(_sesion, "turn_started_at", None) \
                if _sesion is not None else None
            delay_ms = delay_desde_turno(_inicio)
        except Exception:
            delay_ms = None
        sent = _CC.send_decision(dispositivo, decision,
                                 delay_ms=delay_ms)
        # El vigilante usa este sello: si el consejo se envió,
        # la mesa no está atorada.
        if sent:
            try:
                _ULTIMO_CONSEJO[int(table_id)] = time.monotonic()
            except Exception:
                pass
        # «enviado» = los bytes entraron al buffer del socket
        # (sendall sin error). «SIN CONEXIÓN CC» = el dispositivo
        # no tiene conexión CC viva. «ERROR envío» = estaba
        # conectado y el socket se rompió al escribir (el error
        # con el motivo ya lo imprimió send_action; aquí se deja
        # constancia de mesa/letra/dispositivo y de que la
        # pantalla debe reconectarse). Que un fallo de escritura
        # no se lea como «enviado» (2026-12-04, mesa 18).
        if sent:
            estado = "enviado"
        elif _CC.is_connected(dispositivo):
            estado = ("ERROR envío (socket roto al escribir, "
                      "conexión cerrada)")
        else:
            estado = "SIN CONEXIÓN CC"
        print(f"CC: consejo {decision.get('action')} "
              f"{decision.get('amount')} mesa {table_id} letra "
              f"{screen} dispositivo {dispositivo} -> {estado}")
    except Exception:
        pass


# ---------------------------------------------------------------------
# Ingesta CC: el tráfico de mesa llega como CSPacket (tipo 6)
# ---------------------------------------------------------------------

# Clave de dispositivo (``usuario`` o ``usuario-AndroidID``) ->
# CcTranslator de esa pantalla. El traductor sobrevive a las
# reconexiones del CC: su sesión («cc:<clave>») y su seq no se
# reinician porque el APK se reconecte; solo mueren con el
# proceso del cerebro (y con él, el estado en memoria del feed,
# así que la sesión nueva es coherente).
_CC_TRANSLATORS: dict = {}
_CC_CARD_CODEC = None
_CC_CARD_CODEC_LOADED = False
# Contadores globales de la ingesta CC (para cc-estado y /salud):
# paquetes que entraron al callback y paquetes que se descartaron
# por excepción antes de llegar al traductor (el único print de la
# ingesta). Los contadores por dispositivo viven en cada traductor.
_CC_INGEST_STATS = {"paquetes": 0, "excepciones": 0}


def _cc_card_codec():
    """El codec de cartas PPP (variable CC_CARD_MAP, opcional).

    Por defecto (sin variable) es el mapa confirmado en vivo
    (CC_CARD_MAP de cc_ingest: entero = palo*256+rango, palo
    1=diamantes, 2=tréboles, 3=corazones, 4=picas, A=14; sesión
    2026-12-02, mesa 15084276, 20/20 cartas en 4 manos). Si
    CC_CARD_MAP apunta a un archivo JSON, ese mapa manda (para
    corregir el codec sin tocar el código). Si el archivo no
    carga, se avisa y se sigue con el mapa confirmado. Se carga
    una sola vez.
    """
    global _CC_CARD_CODEC, _CC_CARD_CODEC_LOADED
    if not _CC_CARD_CODEC_LOADED:
        _CC_CARD_CODEC_LOADED = True
        path = os.environ.get("CC_CARD_MAP", "").strip()
        if path:
            try:
                _CC_CARD_CODEC = load_card_map(path)
                print(f"Mapa de cartas PPP cargado "
                      f"({len(_CC_CARD_CODEC.mapping)} códigos): {path}")
            except Exception as exc:
                print(f"AVISO: no se pudo cargar CC_CARD_MAP ({path}): "
                      f"{exc} — se usa el mapa confirmado en vivo.")
                _CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
        else:
            _CC_CARD_CODEC = PppCardCodec(CC_CARD_MAP)
    return _CC_CARD_CODEC


# Consejos pendientes de enviar, por hilo (2026-12-04, cuelgue al
# ver mesa en el panel): _cc_apply_event calcula el consejo bajo
# _LOCK pero NO lo manda ahí; lo acumula aquí y _cc_ingest_packet
# lo manda DESPUÉS de soltar _LOCK, para que un envío atascado no
# congele la ingesta, /salud ni el panel. Un hilo = una pantalla,
# así que el orden por dispositivo se mantiene.
_HILO = threading.local()


def _pending_advice():
    lst = getattr(_HILO, "pending_advice", None)
    if lst is None:
        lst = []
        _HILO.pending_advice = lst
    return lst


def _drain_pending_advice():
    """Manda los consejos acumulados por este hilo (fuera de _LOCK)."""
    lst = _pending_advice()
    while lst:
        table_id, screen, advice = lst.pop(0)
        try:
            _cc_send_advice(table_id, screen, advice)
        except Exception:
            pass


def _cc_apply_event(device_key, event):
    """Aplica UN evento de la ingesta CC por el mismo camino interno
    que el POST /api/feed/event: resolutor de mesas dinámicas (con
    el usuario del panel, no con token), unión, consejo y SCAction.

    ``device_key`` es la clave de dispositivo (``usuario`` o
    ``usuario-AndroidID``) de la pantalla que mandó el paquete; el
    usuario del panel se deriva de ella (el puente lo sabe por su
    CSLogin) y la letra se asigna POR DISPOSITIVO.

    Devuelve el payload de aplicar el evento, con letra/table_key/
    mesa_creada/avisos del resolutor cuando intervino. Nunca lanza:
    un fallo aquí se devuelve como payload de error y el traductor
    lo registra (el CC no se rompe por un evento malo).

    El consejo NO se envía aquí (2026-12-04, cuelgue al ver mesa
    en el panel): se calcula bajo _LOCK y se acumula en
    ``_pending_advice``; lo manda ``_cc_ingest_packet`` DESPUÉS de
    soltar _LOCK, para que un envío atascado por el socket CC no
    congele _LOCK (ni la ingesta, ni /salud, ni el panel). El orden
    por dispositivo se mantiene (la ingesta de una pantalla es
    secuencial en su propio hilo de conexión)."""
    to_send = None
    try:
        with _LOCK:
            try:
                usuario = device_key
                if _CC is not None:
                    try:
                        usuario = _CC.usuario_de_dispositivo(
                            device_key)
                    except Exception:
                        pass
                resuelto = _resolver_evento(
                    event, {}, usuario=usuario, dispositivo=device_key)
            except TableResolutionError as exc:
                return {"ok": False,
                        "error": {"code": exc.code,
                                  "message": exc.message}}
            if resuelto is not None:
                event["table"] = resuelto[0]
            table_id = event.get("table")
            if _PANEL is not None and table_id is not None:
                _panel_apply_pending_models(table_id, event)
                _panel_sync_gears(table_id)
            status, payload = _FEED.apply_event(event)
            if _PANEL is not None and table_id is not None \
                    and status == 200:
                _panel_apply_pending_models(table_id, event)
                _panel_sync_gears(table_id)
                if event.get("type") == "hand_end" \
                        and payload.get("applied"):
                    _panel_attribute(table_id)
                screen = _panel_screen_of({}, event, table_id)
                payload = _panel_block_advice(payload, table_id, screen)
                to_send = (table_id, screen, payload.get("advice"))
            if resuelto is not None:
                payload = dict(payload)
                payload["letra"] = resuelto[3]
                if resuelto[2] is not None:
                    payload["table_key"] = resuelto[2]
                if resuelto[1]:
                    payload["mesa_creada"] = True
                if resuelto[4]:
                    payload["avisos"] = list(resuelto[4])
            result = payload
        # No se manda aquí: se acumula para mandarlo fuera de _LOCK
        # (lo hace _cc_ingest_packet al terminar el paquete).
        if to_send is not None:
            _pending_advice().append(to_send)
        return result
    except Exception as exc:
        return {"ok": False,
                "error": {"code": "INGESTA_CC",
                          "message": f"{type(exc).__name__}: {exc}"}}


# Vigilante (2026-12-04, Hugo: «que se dé cuenta al momento
# que truena»): si una mesa tiene mano activa y el consejo está
# disponible (es turno del héroe y el cerebro lo puede calcular)
# pero no se ha enviado consejo en N segundos, registra el
# diagnóstico (qué falta, desde cuándo) y dispara una
# re-sincronización de esa mesa (reintentar el snapshot del
# traductor), sin reiniciar el servicio. Corre en el finally de
# _cc_ingest_packet (con cada paquete, fuera de _LOCK) con
# throttle: el trabajo real solo se hace cada 15 s. LÍMITES: la
# re-sincronización del traductor solo reemite el snapshot si
# no se ha enviado o si no hay mano activa; con mano activa en
# curso es no-op y el vigilante solo deja el diagnóstico (la
# recuperación real es que llegue el siguiente evento de la
# mesa). El vigilante no toca el loop de ingesta ni añade hilos.
_VIGILANTE_UMBRAL_S = 25.0
_VIGILANTE_CADA_S = 15.0
_ULTIMO_CONSEJO: dict = {}
_ULTIMA_VIGILANCIA = 0.0
_VIGILANTE_LOCK = threading.Lock()


def _vigilante():
    """Revisa las mesas con mano activa: consejo disponible pero
    sin enviar en _VIGILANTE_UMBRAL_S. Registra el diagnóstico
    y dispara una re-sincronización por mesa atorada. Devuelve
    la lista de mesas atoradas (para /salud y tests). Nunca
    lanza: un fallo aquí no debe tumbar la ingesta."""
    global _ULTIMA_VIGILANCIA
    ahora = time.monotonic()
    with _VIGILANTE_LOCK:
        if ahora - _ULTIMA_VIGILANCIA < _VIGILANTE_CADA_S:
            return []
        _ULTIMA_VIGILANCIA = ahora
    if _FEED is None:
        return []
    atoradas = []
    # Mesas con pantalla conectada y mano activa (el traductor
    # de cada dispositivo sabe su mesa y si hay mano).
    mesas = {}
    try:
        traductores = list(_CC_TRANSLATORS.values())
    except Exception:
        return []
    for tr in traductores:
        try:
            if tr is not None and getattr(tr, "hand_active", False) \
                    and getattr(tr, "table", None) is not None:
                mesas[int(tr.table)] = tr
        except Exception:
            continue
    for table_id, tr in mesas.items():
        # Si se envió consejo hace poco, no hay nada que
        # revisar (y no se paga el cálculo del consejo).
        ultimo = _ULTIMO_CONSEJO.get(int(table_id))
        if ultimo is not None \
                and ahora - ultimo < _VIGILANTE_UMBRAL_S:
            continue
        try:
            consejo = _FEED.advice(int(table_id))
        except Exception:
            continue
        if not consejo.get("available"):
            continue
        hace = (ahora - ultimo) if ultimo is not None else None
        resync = False
        try:
            resync = bool(tr._resync_snapshot())
        except Exception:
            resync = False
        try:
            resync = bool(tr._ensure_snapshot(force=True)) or resync
        except Exception:
            pass
        decision = consejo.get("decision") or {}
        print(f"VIGILANTE mesa {table_id} ATORADA: consejo "
              f"disponible ({decision.get('action')}) pero sin "
              f"enviar desde hace "
              f"{('%.0f s' % hace) if hace is not None else 'nunca'}; "
              f"nota: {consejo.get('note') or ''}; resync: "
              f"{'sí' if resync else 'no (mano activa)'}",
              flush=True)
        atoradas.append({
            "table_id": int(table_id),
            "hace_s": hace,
            "note": consejo.get("note"),
            "resync": resync,
        })
    return atoradas


def _cc_ingest_packet(device_key, packet):
    """Un CSPacket del APK (tipo 6): tráfico de mesa hacia el feed.

    Es el callback que el puente CC llama en el hilo de la conexión
    de ese dispositivo, con su CLAVE DE DISPOSITIVO (``usuario`` o
    ``usuario-AndroidID``). La traducción y la aplicación corren
    bajo _LOCK (el mismo que el POST del feed), así que la ingesta
    y el HTTP no se pisan. Los consejos que el paquete produce se
    mandan DESPUÉS de soltar _LOCK (ver _drain_pending_advice):
    un envío atascado no debe congelar la ingesta, /salud ni el
    panel (2026-12-04, cuelgue al ver mesa en el panel). Nunca
    lanza: un paquete malo se registra en el traductor y se
    descarta.
    """
    try:
        with _LOCK:
            _CC_INGEST_STATS["paquetes"] += 1
            translator = _CC_TRANSLATORS.get(device_key)
            if translator is None:
                # Persistencia de mesas (app_local/estado_mesas.py):
                # el estado de la mesa se guarda en
                # data/estado_mesas.json y se restaura al arrancar,
                # para que un reinicio del servicio no borre las
                # mesas aprendidas ni pare el consejo. El archivo
                # es compartido por todas las pantallas (una
                # entrada por device_id); la ingesta corre bajo
                # _LOCK, así que las escrituras no se pisan.
                translator = CcTranslator(
                    device_id=device_key, apply=_cc_apply_event,
                    card_codec=_cc_card_codec(),
                    estado_path=DATA_DIR / "estado_mesas.json",
                    historial_path=os.environ.get("PLO6_FEED_HISTORIAL")
                    or (DATA_DIR / "historial_bugs.jsonl"))
                _CC_TRANSLATORS[device_key] = translator
            translator.feed_packet(packet)
    except Exception as exc:
        with _LOCK:
            _CC_INGEST_STATS["excepciones"] += 1
        print(f"CC ingest: paquete de {device_key} descartado: "
              f"{type(exc).__name__}: {exc}")
    finally:
        # Fuera de _LOCK: mandar los consejos que este paquete
        # produjo (aunque el paquete fallara a mitad, los eventos
        # ya aplicados sí dejan su consejo).
        _drain_pending_advice()
        # Vigilante (throttle interno de 15 s): si una mesa con
        # mano activa lleva sin consejo aunque esté disponible,
        # lo registra y re-sincroniza. Nunca lanza.
        try:
            _vigilante()
        except Exception:
            pass


def _hace_s(iso):
    """Segundos desde un timestamp ISO (UTC), o None si no hay."""
    if not iso:
        return None
    try:
        stamp = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return max(0, int(time.time() - stamp.timestamp()))


def _cc_ingest_snapshot():
    """Foto best-effort de la ingesta SIN _LOCK (2026-12-04,
    cuelgue al ver mesa en el panel): /salud y cc-estado tienen
    que responder aunque la ingesta esté colgada con _LOCK tomado.
    Los contadores son lecturas tolerantes a quedarse un instante
    desactualizadas; ``stats()`` es puro (solo lee contadores).
    Devuelve ({device_id: stats}, ingest_stats)."""
    try:
        pares = list(_CC_TRANSLATORS.items())
    except RuntimeError:
        pares = []
    try:
        ingest = dict(_CC_INGEST_STATS)
    except RuntimeError:
        ingest = {}
    translators = {}
    for device_id, tr in pares:
        try:
            translators[device_id] = tr.stats()
        except Exception:
            translators[device_id] = {}
    return translators, ingest


def _cc_estado():
    """Snapshot del puente CC y la ingesta, para el Super Panel.

    Contadores y tiempos por dispositivo; NUNCA cartas ni datos
    de juego. Lo lee GET /panel/api/admin/cc-estado (sesión de
    admin) y lo reutiliza /salud en agregado, sin identificadores
    (ver _cc_salud)."""
    translators, ingest = _cc_ingest_snapshot()
    puente = _CC.stats() if _CC is not None else None
    codec = _cc_card_codec()

    def entrada(device_id, info, tr):
        """Una fila de dispositivo: puente + ingesta de esa pantalla.

        ``device_id`` es la clave de dispositivo; ``usuario`` y
        ``android_id`` van aparte para distinguir dos emuladores
        del mismo usuario en el panel."""
        usuario = (info or {}).get("usuario")
        serial = (info or {}).get("serial")
        if not usuario and puente is not None:
            # Pantalla sin conexión viva (solo traductor): el
            # usuario sale del registro persistente del puente.
            reg = (puente.get("dispositivos") or {}).get(device_id) or {}
            usuario = reg.get("usuario") or device_id
            serial = serial or reg.get("serial")
        return {
            "device_id": device_id,
            "usuario": usuario or device_id,
            "android_id": serial or None,
            "conectado": bool((info or {}).get("connected")),
            "connected_at": (info or {}).get("connected_at"),
            "last_ping_hace_s": _hace_s((info or {}).get("last_ping")),
            "last_packet_hace_s": _hace_s(
                (info or {}).get("last_packet")),
            "last_login_hace_s": _hace_s((info or {}).get("last_login")),
            "last_scaction_hace_s": _hace_s(
                (info or {}).get("last_scaction")),
            "logins": (info or {}).get("logins", 0),
            "packets": (info or {}).get("packets", 0),
            "pings": (info or {}).get("pings", 0),
            "scactions": (info or {}).get("scactions", 0),
            "working_mode": (info or {}).get("working_mode"),
            "game_type": (info or {}).get("game_type"),
            # La ingesta de esta pantalla (su traductor sobrevive
            # a la desconexión: sigue aquí aunque el CC se caiga).
            "ingesta": {
                "paquetes": tr.get("paquetes", 0),
                "registros": tr.get("registros", 0),
                "eventos_aplicados": tr.get("eventos_aplicados", 0),
                "sent_by_type": tr.get("sent_by_type", {}),
                "descartados": tr.get("descartados", 0),
                "descartados_por_motivo": tr.get(
                    "descartados_por_motivo", {}),
                "ultimos_descartes": (tr.get("untranslated") or [])[-5:],
                "sin_mapeo_por_packetid": tr.get(
                    "sin_mapeo_por_packetid", {}),
                "cartas_pendientes_codec": tr.get(
                    "cartas_pendientes_codec", 0),
                "cartas_pendientes_ahora": tr.get(
                    "cartas_pendientes_ahora", {}),
                "last_applied_at": tr.get("last_applied_at"),
                "last_rejected_at": tr.get("last_rejected_at"),
                "snapshot_sent": tr.get("snapshot_sent", False),
                "warnings": (tr.get("warnings") or [])[-5:],
                "pending": tr.get("pending", []),
                "letra": tr.get("letra"),
                "table": tr.get("table"),
                "table_key": tr.get("table_key"),
                "mesa_creada": tr.get("mesa_creada"),
            } if tr else None,
        }

    dispositivos = []
    vistos = set()
    if puente is not None:
        for device_id, info in sorted(
                puente["dispositivos"].items()):
            dispositivos.append(entrada(
                device_id, info, translators.get(device_id)))
            vistos.add(device_id)
    for device_id, tr in sorted(translators.items()):
        if device_id not in vistos:
            dispositivos.append(entrada(device_id, None, tr))
    return {
        "desde": puente["desde"] if puente is not None else None,
        "puente": {"activo": puente["activo"] if puente is not None
                   else False,
                   "puerto": puente["puerto"] if puente is not None
                   else None},
        "mapa_cartas": {"cargado": bool(codec and codec.configured),
                        "codigos": len(codec.mapping) if codec else 0},
        "ingesta": ingest,
        "dispositivos": dispositivos,
    }


def _cc_salud():
    """Agregados SIN identificadores del estado CC/ingesta, para
    GET /salud. Solo totales y tiempos: ni usuarios, ni letras,
    ni mesas, ni cartas, ni datos de juego. Es lo que Nena puede
    consultar por HTTPS desde fuera, sin sesión, cada pocos
    segundos, para decir si llegan los datos."""
    translators, ingest = _cc_ingest_snapshot()
    translators = list(translators.values())
    puente = _CC.stats() if _CC is not None else None
    codec = _cc_card_codec()
    if puente is not None:
        packets = puente["totales"].get("packets", 0)
        ultimo_paquete = puente.get("ultimo_paquete")
        dispositivos = puente["dispositivos_conectados"]
        ultimo_minuto = puente.get("packets_ultimo_minuto", 0)
        desde = puente.get("desde")
    else:
        packets = sum(t.get("paquetes", 0) for t in translators)
        ultimo_paquete = None
        dispositivos = 0
        ultimo_minuto = 0
        desde = None
    aplicados = sum(t.get("eventos_aplicados", 0) for t in translators)
    descartados = sum(t.get("descartados", 0) for t in translators) \
        + ingest.get("excepciones", 0)
    ultimas = [t.get("last_applied_at") for t in translators
               if t.get("last_applied_at")]
    rechazos = [t.get("last_rejected_at") for t in translators
                if t.get("last_rejected_at")]
    cartas_pendientes = any(
        (t.get("cartas_pendientes_codec", 0) or 0) > 0
        or (t.get("cartas_pendientes_ahora") or {}).get("hero_cards")
        for t in translators)
    return {
        "dispositivos_conectados": dispositivos,
        "packets_recibidos": packets,
        "packets_ultimo_minuto": ultimo_minuto,
        "eventos_aplicados": aplicados,
        "descartados": descartados,
        "ultimo_paquete": ultimo_paquete,
        "ultima_aplicacion": max(ultimas) if ultimas else None,
        "ultimo_rechazo": max(rechazos) if rechazos else None,
        "cartas_pendientes": bool(cartas_pendientes),
        "mapa_cartas": bool(codec and codec.configured),
        "desde": desde,
    }


def _panel_attribute(table_id):
    """Apunta las manos cerradas de la mesa al usuario de
    cada pantalla (la atribución de las estadísticas)."""
    if _PANEL is None:
        return
    try:
        assignments = _PANEL.assignments(table_id)
        if not assignments:
            return
        screen_seat = _screen_seats(table_id)
        if not screen_seat and len(assignments) == 1:
            table = _get_table(table_id)
            if table is not None:
                for row in table["seats"]:
                    if row.get("kind") == "yo":
                        screen_seat[assignments[0]["letra"]] = int(
                            row["seat"])
                        break
        seat_to_user = {}
        for a in assignments:
            seat = screen_seat.get(a["letra"])
            if seat is not None:
                seat_to_user[seat] = (a["user_id"], a["letra"],
                                      a["modelo"])
        if seat_to_user:
            _PANEL.attribute_pending_hands(int(table_id),
                                           seat_to_user)
    except Exception:
        pass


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

    # ------------------------------------------------------------------
    # El Super Panel (solo existe si está configurado)
    # ------------------------------------------------------------------
    def _send_html(self, status, text):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",
                         "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("El cuerpo debe ser un objeto JSON.")
            return body
        except (ValueError, json.JSONDecodeError) as exc:
            raise PanelError("JSON_INVALIDO",
                             f"JSON inválido: {exc}")

    def _admin_token(self):
        from http.cookies import SimpleCookie
        try:
            cookie = SimpleCookie(self.headers.get("Cookie") or "")
        except Exception:
            return None
        morsel = cookie.get("panel_admin")
        return morsel.value if morsel is not None else None

    def _require_admin(self):
        if _PANEL is None or not _PANEL.admin_session_valid(
                self._admin_token()):
            raise PanelError(
                "ADMIN_SESION",
                "Sesión de administrador inválida o expirada.",
                401)

    def _panel_404(self):
        self._send_json(404, {"error": "Servidor del equipo: "
                                       "aquí solo vive el enchufe."})

    def _panel_get(self, path):
        if _PANEL is None:
            self._panel_404()
            return
        try:
            if path == "/panel":
                try:
                    self._send_html(
                        200, _PANEL_PAGE.read_text(encoding="utf-8"))
                except OSError:
                    self._send_json(
                        500, {"error": "Falta panel.html junto al "
                                       "servidor."})
                return
            if path == "/panel/manifest.webmanifest":
                self._send_json(200, {
                    "name": "Super Panel — Cerebro del equipo",
                    "short_name": "Super Panel",
                    "start_url": "/panel",
                    "display": "standalone",
                    "background_color": "#07231a",
                    "theme_color": "#0b3d2e",
                    "icons": [],
                })
                return
            query = urllib.parse.parse_qs(self.path.partition("?")[2])
            if path == "/panel/api/admin/yo":
                self._require_admin()
                self._send_json(200, {"usuario": _admin_usuario()})
                return
            if path == "/panel/api/admin/perfil":
                self._require_admin()
                self._send_json(200, {"usuario": _admin_usuario()})
                return
            if path == "/panel/api/admin/actualizacion":
                self._require_admin()
                self._send_json(200, _PANEL.get_update_info())
                return
            if path == "/panel/api/admin/usuarios":
                self._require_admin()
                self._send_json(
                    200, {"usuarios": _PANEL.list_users()})
                return
            if path == "/panel/api/admin/conectados":
                self._require_admin()
                mesas = []
                store = _open_store()
                try:
                    tables = store.list_tables()
                finally:
                    store.close()
                for table in tables:
                    asign = [_panel_assignment_view(table, a)
                             for a in _PANEL.assignments(table["id"])]
                    if asign:
                        mesas.append({
                            "table_id": table["id"],
                            "variant": table["variant"],
                            "num_seats": table["num_seats"],
                            "huella": table["huella"],
                            "asignaciones": asign})
                self._send_json(200, {
                    "conectados": _PANEL.connected(),
                    "sesiones": _PANEL.connected_sessions(),
                    "mesas": mesas})
                return
            if path == "/panel/api/admin/mesas":
                self._require_admin()
                store = _open_store()
                try:
                    tables = store.list_tables()
                finally:
                    store.close()
                self._send_json(200, {"mesas": [
                    {"id": t["id"], "name": t["name"],
                     "variant": t["variant"],
                     "big_blind": t["big_blind"],
                     "num_seats": t["num_seats"],
                     "huella": t["huella"]} for t in tables]})
                return
            if path == "/panel/api/admin/mesa":
                self._require_admin()
                try:
                    table_id = int(query.get("table", ["0"])[0])
                except (TypeError, ValueError):
                    table_id = 0
                table = _get_table(table_id)
                if table is None:
                    self._send_json(
                        404, {"error": f"No existe la mesa nº "
                                       f"{table_id}."})
                    return
                _panel_sync_gears(table_id)
                screens = [{"pantalla": s, "hero_seat": seat}
                           for s, seat in sorted(
                               _screen_seats(table_id).items())]
                self._send_json(200, {
                    "mesa": {"id": table["id"], "name": table["name"],
                             "variant": table["variant"],
                             "big_blind": table["big_blind"],
                             "num_seats": table["num_seats"],
                             "huella": table["huella"]},
                    "modelos": models_for_variant(table["variant"]),
                    "pantallas": screens,
                    "asignaciones": [
                        _panel_assignment_view(table, a)
                        for a in _PANEL.assignments(table_id)],
                })
                return
            if path == "/panel/api/admin/mesa-en-vivo":
                self._require_admin()
                try:
                    table_id = int(query.get("table", ["0"])[0])
                except (TypeError, ValueError):
                    table_id = 0
                table = _get_table(table_id)
                if table is None:
                    self._send_json(
                        404, {"error": f"No existe la mesa nº "
                                       f"{table_id}."})
                    return
                vista = _FEED.cards_view(table_id)
                self._send_json(
                    200, _mesa_en_vivo_view(table_id, vista))
                return
            if path == "/panel/api/admin/mesas-activas":
                self._require_admin()
                self._send_json(200, {"mesas": _mesas_activas()})
                return
            if path == "/panel/api/admin/vista-companeros":
                # Interruptor de vista de compañeros (prueba de
                # Hugo, 2026-12-03): lee si el cerebro ve las
                # cartas de los compañeros. Se cambia con POST a
                # esta misma ruta.
                self._require_admin()
                self._send_json(
                    200, {"vista_companeros":
                          _FEED.vista_companeros()})
                return
            if path == "/panel/api/admin/cc-estado":
                self._require_admin()
                self._send_json(200, _cc_estado())
                return
            if path == "/panel/api/admin/estadisticas":
                self._require_admin()
                user_raw = query.get("user_id", [None])[0]
                if user_raw:
                    self._send_json(200, _PANEL.user_stats(
                        int(user_raw)))
                    return
                self._send_json(200, {
                    "usuarios": [_PANEL.user_stats(u["id"])
                                 for u in _PANEL.list_users()],
                    "equipo": _PANEL.team_stats(),
                    "desde": _PANEL.stats_epoch()["desde"],
                    "limites": PanelStore.stats_limits()})
                return
            if path == "/panel/api/admin/composiciones":
                self._require_admin()
                try:
                    table_id = int(query.get("table", ["0"])[0])
                except (TypeError, ValueError):
                    table_id = 0
                table = _get_table(table_id) if table_id else None
                self._send_json(
                    200, _composiciones_view(table))
                return
            self._panel_404()
        except PanelError as exc:
            self._send_json(exc.status, {
                "ok": False, "code": exc.code, "error": exc.message})

    def _panel_post(self, path):
        if _PANEL is None:
            self._panel_404()
            return
        try:
            body = self._read_body()
            if path == "/panel/api/login":
                result = _PANEL.player_login(
                    str(body.get("usuario") or ""),
                    str(body.get("password") or ""))
                mesa = body.get("table") \
                    if body.get("table") is not None \
                    else body.get("table_id")
                if mesa is not None:
                    # El login SOLO autentica (v2.13): la letra
                    # ya no se asigna aquí, sino en el primer
                    # avistamiento — cuando el alimentador de
                    # este jugador reporte la mesa en la que
                    # está sentado. Las asignaciones que ya
                    # tenga (manuales o de un avistamiento
                    # anterior) se refrescan tal cual.
                    result["asignaciones"] = \
                        _PANEL.assignments_for_user(
                            result["usuario"]["id"])
                self._send_json(200, dict(result, ok=True))
                return
            if path == "/panel/api/heartbeat":
                token = body.get("token") or ""
                auth = self.headers.get("Authorization") or ""
                if not token and auth.startswith("Bearer "):
                    token = auth[len("Bearer "):]
                mesa = body.get("table") \
                    if body.get("table") is not None \
                    else body.get("table_id")
                result = _PANEL.heartbeat(str(token),
                                          table_id=mesa)
                if mesa is not None:
                    # El latido registra presencia en la mesa
                    # (mesa_actual), pero NO asigna letra: eso
                    # es del primer avistamiento (v2.13).
                    result["asignaciones"] = \
                        _PANEL.assignments_for_user(
                            result["usuario"]["id"])
                self._send_json(200, dict(result, ok=True))
                return
            if path == "/panel/api/logout":
                _PANEL.player_logout(str(body.get("token") or ""))
                self._send_json(200, {"ok": True})
                return
            if path == "/panel/api/admin/login":
                token = _PANEL.admin_login(
                    _PANEL_CFG, str(body.get("usuario") or ""),
                    str(body.get("password") or ""))
                raw = json.dumps(
                    {"ok": True, "usuario": _admin_usuario()},
                    ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8")
                self.send_header(
                    "Set-Cookie",
                    f"panel_admin={token}; Path=/panel; HttpOnly; "
                    f"SameSite=Lax; Max-Age=43200")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/panel/api/admin/logout":
                _PANEL.admin_logout(self._admin_token())
                self._send_json(200, {"ok": True})
                return
            if path == "/panel/api/admin/perfil":
                # «Mi Perfil»: su usuario y su contraseña,
                # confirmados con la contraseña actual.
                self._require_admin()
                result = _PANEL.admin_change_profile(
                    _PANEL_CFG,
                    str(body.get("password_actual") or ""),
                    nuevo_usuario=body.get("nuevo_usuario"),
                    nueva_password=body.get("nueva_password"))
                self._send_json(200, dict(result, ok=True))
                return
            # De aquí en adelante, todo es del superadministrador.
            self._require_admin()
            if path == "/panel/api/admin/vista-companeros":
                # Interruptor de vista de compañeros (prueba de
                # Hugo, 2026-12-03): prende o apaga que el cerebro
                # vea las cartas de los compañeros. Con
                # {"vista_companeros": false} el cerebro trata a
                # los compañeros como rivales desconocidos y el
                # panel no muestra sus cartas; con true vuelve el
                # juego en equipo de siempre. Entra en el siguiente
                # consejo y en la siguiente vista en vivo, sin
                # reiniciar ni re-sentar a nadie. Solo el
                # superadministrador.
                valor = body.get("vista_companeros")
                if not isinstance(valor, bool):
                    self._send_json(
                        400, {"error": "«vista_companeros» debe ser "
                                       "true o false."})
                    return
                with _LOCK:
                    estado = _FEED.set_vista_companeros(valor)
                self._send_json(200, dict(
                    estado, ok=True,
                    nota=("Vista de compañeros APAGADA: el cerebro "
                          "trata a los compañeros como rivales "
                          "desconocidos y el panel no muestra sus "
                          "cartas." if not valor else
                          "Vista de compañeros PRENDIDA: el juego "
                          "en equipo es el de siempre.")))
                return
            if path == "/panel/api/admin/actualizacion":
                # «Actualización de la app»: la versión más
                # reciente y su enlace de descarga. El login
                # de jugador los anuncia y la app muestra el
                # botón de actualizar cuando la anunciada es
                # mayor que la instalada.
                info = _PANEL.set_update_info(
                    body.get("update_version"),
                    body.get("update_url"))
                self._send_json(200, dict(info, ok=True))
                return
            if path == "/panel/api/admin/usuarios":
                user = _PANEL.create_user(
                    str(body.get("usuario") or ""),
                    str(body.get("password") or ""),
                    nombre=str(body.get("nombre") or ""),
                    nombre_en_mesa=body.get("nombre_en_mesa"))
                self._send_json(200, {"ok": True, "usuario": user})
                return
            if path.startswith("/panel/api/admin/usuarios/"):
                rest = path[len("/panel/api/admin/usuarios/"):]
                parts = rest.split("/")
                try:
                    user_id = int(parts[0])
                except (TypeError, ValueError):
                    self._panel_404()
                    return
                if len(parts) == 2 and parts[1] == "password":
                    user = _PANEL.set_password(
                        user_id, str(body.get("password") or ""))
                    self._send_json(
                        200, {"ok": True, "usuario": user})
                    return
                if len(parts) == 2 and parts[1] == "activo":
                    user = _PANEL.set_active(
                        user_id, bool(body.get("activo")))
                    self._send_json(
                        200, {"ok": True, "usuario": user})
                    return
                self._panel_404()
                return
            if path == "/panel/api/admin/asignar":
                table_id = int(body.get("table") or 0)
                table = _get_table(table_id)
                if table is None:
                    self._send_json(
                        404, {"error": f"No existe la mesa nº "
                                       f"{table_id}."})
                    return
                asign = _PANEL.assign(
                    table_id, int(body.get("user_id") or 0),
                    str(body.get("letra") or ""),
                    body.get("modelo"),
                    variant=table["variant"])
                # Sin sincronización inmediata de marchas (2026-12-04,
                # cambio de modelo en el panel): _PANEL.assign ya deja
                # el modelo guardado, y el camino de eventos aplica
                # la marcha ( _panel_apply_pending_models +
                # _panel_sync_gears) antes y después de CADA evento,
                # así que el modelo nuevo entra en el siguiente
                # evento/consejo sin tocar nada aquí. La sincronización
                # inmediata era redundante (re-escribía la marcha
                # vigente) y hacía E/S de disco (GearStore) y lectura
                # del estado del feed dentro de la petición HTTP del
                # panel. Por eso la respuesta ya no trae «aplicadas»:
                # ningún cliente la lee (panel.html no la usa).
                view = _panel_assignment_view(table, asign)
                self._send_json(200, {"ok": True,
                                      "asignacion": view})
                return
            if path == "/panel/api/admin/desasignar":
                table_id = int(body.get("table") or 0)
                quitada = _PANEL.unassign(
                    table_id, int(body.get("user_id") or 0))
                self._send_json(200, {"ok": True,
                                      "desasignada": quitada})
                return
            if path == "/panel/api/admin/modelo-en-vivo":
                # El cambio de modelo DESDE la mesa en vivo:
                # queda pendiente y entra en la siguiente mano
                # (nunca a mitad de la que se está jugando).
                table_id = int(body.get("table") or 0)
                table = _get_table(table_id)
                if table is None:
                    self._send_json(
                        404, {"error": f"No existe la mesa nº "
                                       f"{table_id}."})
                    return
                letra = str(body.get("letra") or "").strip()
                if not letra and body.get("user_id"):
                    asign_u = _PANEL.assignment_for_user_on(
                        int(body["user_id"]), table_id)
                    if asign_u is not None:
                        letra = asign_u["letra"]
                mano = None
                try:
                    status = _FEED.status(table_id)
                    if isinstance(status, dict):
                        mano = status.get("hand_id")
                except Exception:
                    mano = None
                asign = _PANEL.set_modelo_pendiente(
                    table_id, letra,
                    str(body.get("modelo") or ""),
                    variant=table["variant"], mano_actual=mano)
                self._send_json(200, {
                    "ok": True, "asignacion": asign,
                    "nota": "El modelo nuevo entra en la "
                            "siguiente mano."})
                return
            if path == "/panel/api/admin/rival-nombre":
                table_id = int(body.get("table") or 0)
                if _get_table(table_id) is None:
                    self._send_json(
                        404, {"error": f"No existe la mesa nº "
                                       f"{table_id}."})
                    return
                nombres = _PANEL.set_rival_name(
                    table_id, str(body.get("rival_ref") or ""),
                    str(body.get("nombre") or ""))
                self._send_json(200, {"ok": True,
                                      "nombres": nombres})
                return
            if path == "/panel/api/admin/reiniciar-estadisticas":
                epoch = _PANEL.reset_stats()
                self._send_json(200, {"ok": True,
                                      "desde": epoch["desde"]})
                return
            self._panel_404()
        except PanelError as exc:
            self._send_json(exc.status, {
                "ok": False, "code": exc.code, "error": exc.message})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/salud":
            # «estoy vivo» + agregados SIN identificadores del
            # estado CC/ingesta (ver _cc_salud): Nena lo consulta
            # por HTTPS desde fuera, sin sesión, para saber en
            # segundos si llegan los datos. Ni usuarios, ni letras,
            # ni mesas, ni cartas, ni datos de juego.
            self._send_json(200, {"ok": True, "servidor": "feed",
                                  "cc": _cc_salud()})
            return
        if path == "/panel" or path.startswith("/panel/"):
            self._panel_get(path)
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
            payload = {
                "feed": _FEED.status(table_id),
                "state": _photo(table_id),
                "advice": _FEED.advice(table_id),
            }
            if _PANEL is not None:
                screen = _panel_screen_of(self.headers, None,
                                          table_id)
                payload = _panel_block_advice(
                    payload, table_id, screen)
            self._send_json(200, payload)
        elif path == "/api/feed/advice":
            sims_raw = query.get("sims", [None])[0]
            sims = _clamp_int(sims_raw, 0, 50, 20000) \
                if sims_raw else None
            payload = {"advice": _FEED.advice(table_id, sims=sims)}
            if _PANEL is not None:
                screen = _panel_screen_of(self.headers, None,
                                          table_id)
                payload = _panel_block_advice(
                    payload, table_id, screen)
            self._send_json(200, payload)
        else:
            self._send_json(200, {"feed": _FEED.status(table_id)})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/panel" or path.startswith("/panel/"):
            self._panel_post(path)
            return
        if path == "/main/account/logout":
            # Logout de la APK (2.0.4): la app POSTea
            # {"serial": <AndroidID>} y al responder borra sus
            # prefs y se cierra. Sin sesión ni llave: la APK no
            # manda token aquí. Se lee y se descarta el cuerpo
            # (el serial no se guarda ni se registra) y se
            # responde 200 para que el cierre de sesión funcione.
            # Es el destino del getLogoutUrl() fijo de la APK,
            # que antes apuntaba al servidor viejo de depuración
            # (http://5.135.36.6:8081) en HTTP plano.
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 0:
                    self.rfile.read(length)
            except (ValueError, OSError):
                pass
            self._send_json(200, {"ok": True})
            return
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
        # Mesas dinámicas (v2.13): la huella resuelve (o crea) la
        # mesa y la letra se asigna en el primer avistamiento,
        # TODO ANTES del candado (el candado exige mesa y letra).
        # Sin huella ni usuario del panel, no hay nada que
        # resolver: el camino de siempre (llave + nº de mesa).
        resuelto = None
        if path == "/api/feed/event":
            try:
                with _LOCK:
                    resuelto = _resolver_evento(body, self.headers)
            except TableResolutionError as exc:
                self._send_json(exc.status, {
                    "ok": False,
                    "table": body.get("table") or body.get("table_id"),
                    "state_unchanged": True,
                    "error": {"code": exc.code, "message": exc.message}})
                return
            if resuelto is not None:
                body["table"] = resuelto[0]
        guard = _guard(self.headers, body,
                       is_event=(path == "/api/feed/event"))
        if guard is not None:
            self._send_json(*guard)
            return
        if path == "/api/feed/event":
            table_raw = body.get("table") or body.get("table_id")
            try:
                table_id = int(table_raw) if table_raw else None
            except (TypeError, ValueError):
                table_id = None
            # El consejo se manda FUERA de _LOCK (2026-12-04,
            # cuelgue al ver mesa en el panel): el envío por el
            # socket CC puede atascarse y no debe congelar _LOCK.
            to_send = None
            with _LOCK:
                if _PANEL is not None and table_id is not None:
                    # La letra ya se asignó en el primer
                    # avistamiento (antes del candado); aquí
                    # solo se escribe la marcha del panel ANTES
                    # de aconsejar: el consejo de ESTE evento ya
                    # sale con el modelo asignado si el asiento
                    # de la pantalla ya se conocía.
                    _panel_apply_pending_models(table_id, body)
                    _panel_sync_gears(table_id)
                status, payload = _FEED.apply_event(body)
                if _PANEL is not None and table_id is not None \
                        and status == 200:
                    _panel_apply_pending_models(table_id, body)
                    _panel_sync_gears(table_id)
                    if body.get("type") == "hand_end" \
                            and payload.get("applied"):
                        _panel_attribute(table_id)
                    screen = _panel_screen_of(
                        self.headers, body, table_id)
                    payload = _panel_block_advice(
                        payload, table_id, screen)
                    to_send = (table_id, screen,
                               payload.get("advice"))
                    user = _panel_token_user(self.headers, body)
                    if user is not None:
                        try:
                            _PANEL.heartbeat(
                                str(body.get("panel_token")
                                    or self.headers.get(
                                        "X-Panel-Token") or ""),
                                table_id=table_id)
                        except Exception:
                            pass
                if resuelto is not None:
                    # Lo que el alimentador necesita saber del
                    # primer avistamiento: su letra en esta mesa,
                    # la huella que la identifica y si la mesa se
                    # acaba de crear (con su nº, que ya viaja en
                    # «table»). Los avisos (p. ej. tid distinto
                    # de roomid) no tumban el evento.
                    payload = dict(payload)
                    payload["letra"] = resuelto[3]
                    if resuelto[2] is not None:
                        payload["table_key"] = resuelto[2]
                    if resuelto[1]:
                        payload["mesa_creada"] = True
                    if resuelto[4]:
                        payload["avisos"] = list(resuelto[4])
            # Fuera de _LOCK: el envío del consejo.
            if to_send is not None:
                _cc_send_advice(*to_send)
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


def _panel_crear_admin(usuario: str, forzar: bool) -> int:
    path = default_panel_config_path()
    if path.exists() and not forzar:
        print(f"Ya existe {path}: no lo piso. Para reemplazar "
              "la cuenta del superadministrador, agregue "
              "--forzar.")
        return 1
    password = os.environ.get("PLO6_PANEL_ADMIN_PASSWORD")
    if not password:
        import getpass
        password = getpass.getpass(
            "Contraseña del superadministrador: ")
        if password != getpass.getpass("Repítala: "):
            print("Las contraseñas no coinciden; no se escribió "
                  "nada.")
            return 1
    if not password:
        print("La contraseña no puede estar vacía.")
        return 1
    password_hash = hash_password(password)
    write_panel_config(path, usuario, password_hash)
    # Si la base del panel ya existe en esta caja, la cuenta
    # recreada manda también ahí (la base es la que vale al
    # arrancar; sin este paso, un --forzar no se notaría).
    try:
        store = PanelStore(default_panel_db_path(),
                           hands_db_path=None)
        store.set_admin_account(usuario, password_hash)
        store.close()
    except Exception:
        pass
    print(f"Cuenta del superadministrador «{usuario}» escrita "
          f"en {path}")
    print("El Super Panel queda activo en /panel al arrancar "
          "el servidor (solo entra esa cuenta).")
    print("La contraseña NO quedó en ningún archivo del "
          "repositorio: vive solo en esta caja, como hash.")
    return 0


def _wrap_tls(server) -> bool:
    """Envuelve el socket del servidor en TLS si el entorno
    trae ``PLO6_TLS_CERT`` y ``PLO6_TLS_KEY``.

    Sin las dos variables: HTTP plano, como siempre (la
    copia local del Ingeniero no cambia en nada). Con las
    variables puestas pero archivos que no cargan, el
    arranque FALLA con mensaje claro: con las rutas TLS
    pedidas, nada de caer en silencio a HTTP.
    """
    cert = os.environ.get("PLO6_TLS_CERT")
    key = os.environ.get("PLO6_TLS_KEY")
    if not cert and not key:
        return False
    if not cert or not key:
        raise SystemExit(
            "PLO6_TLS_CERT y PLO6_TLS_KEY deben venir "
            "juntas y falta una de las dos: el servidor "
            "no arranca.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(certfile=cert, keyfile=key)
    except (OSError, ssl.SSLError) as exc:
        raise SystemExit(
            f"No pude cargar el certificado TLS "
            f"(PLO6_TLS_CERT={cert}, PLO6_TLS_KEY={key}): "
            f"{exc}. El servidor no arranca: con las rutas "
            "TLS puestas, nada de caer en silencio a HTTP.")
    server.socket = context.wrap_socket(server.socket,
                                        server_side=True)
    print(f"HTTPS activo (certificado propio): {cert}")
    return True


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--panel-crear-admin"]:
        usuario = args[1] if len(args) > 1 else "admin"
        return _panel_crear_admin(usuario, "--forzar" in args)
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
    if _PANEL_ERROR:
        print(f"AVISO: {_PANEL_ERROR} — el Super Panel queda "
              "CERRADO.")
    elif _PANEL is not None:
        print(f"Super Panel ACTIVO en /panel (cuenta: "
              f"{_PANEL_CFG['admin_usuario']}).")
    else:
        print("Super Panel inactivo (sin cuenta de "
              "superadministrador; créela con "
              "--panel-crear-admin).")
    server = ThreadingHTTPServer((host, port), Handler)
    tls_on = _wrap_tls(server)
    scheme = "https" if tls_on else "http"
    print("Servidor del equipo (solo el cerebro, esperando datos)")
    print(f"Escuchando en {scheme}://{host}:{port}")
    if link_cfg and link_cfg["rol"] == "centro":
        ip = detect_center_ip()
        if ip:
            print(f"Dirección de esta caja en la red: {ip}:{port}")
    print("Detener: Ctrl+C")
    _start_cc(host)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        if _CC is not None:
            _CC.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
