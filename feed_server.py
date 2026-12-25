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
import sqlite3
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
from feed_core import FeedHub, clip_raise_to_legal  # noqa: E402
from feed_keys import (  # noqa: E402
    check_feed_key,
    default_keys_path,
    generate_keys,
    load_feed_keys,
    rejection_payload,
)
from gear_core import GearStore  # noqa: E402
from hand_recorder import HandRecorder  # noqa: E402
from holdem_model_core import (  # noqa: E402
    HoldemModelStore,
    is_shanky_model,
)
from link_config import detect_center_ip, load_link_config  # noqa: E402
from mesas_dinamicas import (  # noqa: E402
    TableResolutionError,
    resolve_event_table,
    table_key_of,
)
from panel_core import (  # noqa: E402
    LETRAS,
    OMAHA_VARIANTS,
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


#: Candado HOJA de las sesiones (A-117, ronda 5): solo protege
#: el dict ``_SESSIONS`` y nunca se retiene mientras se llama al
#: hub ni a ningún otro módulo. Antes ``_get_session`` y
#: ``_reset_session`` tomaban el ``_LOCK`` global del servidor,
#: y el ciclo se cerraba así (probado con el volcado
#: faulthandler del proceso congelado, 2026-12-05): un hilo
#: lector CC con ``_LOCK`` esperaba el candado del hub (en
#: ``_panel_sync_gears`` -> ``_screen_seats`` -> ``hub.status()``)
#: mientras el hilo de empuje, CON el candado del hub (en
#: ``advice()`` -> ``resolver_slots_vencidos`` -> aplicación
#: canónica de un slot), esperaba ``_LOCK`` en
#: ``_ev_action`` -> ``_get_session``. AB-BA: el feed entero se
#: congelaba con /salud y el panel vivos. Con el candado hoja,
#: quien trae el candado del hub nunca espera el global: el
#: ciclo no puede cerrarse.
_SESSIONS_LOCK = threading.Lock()


def _get_session(table):
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(table["id"])
        if session is None:
            session = TableSession(table)
            _SESSIONS[table["id"]] = session
        return session


def _reset_session(table_id):
    with _SESSIONS_LOCK:
        _SESSIONS.pop(int(table_id), None)


def _sesion_del_trafico(table_id):
    """La sesión de la mesa SI el tráfico ya la creó, o None.

    Mirar NO crea nada: es la diferencia con ``_get_session``,
    que la crea sobre la marcha. Las LECTURAS de estado (la
    foto) usan esta vía: una lectura no debe fabricar la
    sesión que dice estar leyendo (corrección post-despliegue,
    2026-12-06: la foto «viva» de una sesión recién nacida por
    la propia lectura era la mano fantasma nº 1 contra la que
    juzgaban las guardas de envío — ver ``_photo``). Quien
    aplica eventos sigue con ``_get_session``, intacto."""
    try:
        clave = int(table_id)
    except (TypeError, ValueError):
        return None
    with _SESSIONS_LOCK:
        return _SESSIONS.get(clave)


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

# Modelos Shanky de Hold'em por asiento (2026-12-08,
# docs/enchufe_perfiles_shanky.md): la sincronización del panel
# escribe aquí el modelo SHANKY_* YA APLICADO de cada asignación
# de Hold'em, y el enchufe lo consulta al aconsejar. Sin estado
# en disco: la fuente de verdad es la asignación del panel, que
# se resincroniza en cada evento.
_HOLDEM_MODELS = HoldemModelStore()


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
    holdem_model_store=_HOLDEM_MODELS,
    grow_table=_grow_table,
    set_variant=_set_variant,
)


def _photo(table_id):
    """La foto de la mesa, o None si la mesa no existe O si
    aún no tiene sesión nacida del tráfico.

    Hasta la corrección post-despliegue (2026-12-06) la foto
    pedía la sesión a ``_get_session``, que la CREA sobre la
    marcha, y una sesión recién nacida trae ``hand_number=1``
    y ``hand_active=True`` sin que nadie haya jugado. Con la
    mesa declarada en el almacén — en producción siempre: son
    las mesas del equipo —, la foto de una mesa sin jugar era
    esa mano fantasma nº 1, y las guardas de envío, que juzgan
    contra esta misma foto vía ``_foto_viva_envio``, la
    tomaban por el estado vivo: el CALL salía «corregido» a
    CHECK (to_call 0 del fantasma), los envíos morían como
    «consejo rancio» (mano 1 ≠ mano real) y la guarda del
    FOLD callaba con el asiento vacío en la mesa declarada
    (las 11 fallas de la caja; en el árbol de desarrollo el
    almacén está vacío y la foto salía None por
    ``TableNotFoundError``). Ahora la foto mira sin crear
    (``_sesion_del_trafico``): sin sesión del tráfico no hay
    foto, y cada llamador cae a su respaldo de siempre (las
    guardas, a la foto anotada; el panel/estado, a «sin
    estado todavía»)."""
    store = _open_store()
    try:
        table = store.get_table(int(table_id))
    except TableNotFoundError:
        return None
    finally:
        store.close()
    session = _sesion_del_trafico(table["id"])
    if session is None:
        return None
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
        seat = screen_seat.get(a["letra"])
        if table["variant"] == "HOLDEM" and seat is not None:
            # Modelos Shanky de Hold'em (2026-12-08): no se
            # traducen a marcha; van al almacén de modelos del
            # enchufe. Se escribe el modelo YA APLICADO de la
            # asignación (nunca el pendiente): el cambio entra
            # en la siguiente mano por el mecanismo del panel,
            # y el almacén además lo fija por mano. Un modelo
            # nuestro (EQUILIBRADO/AGRESIVO) LIMPIA la selección
            # Shanky del asiento: vuelve la ruta de marchas.
            try:
                _HOLDEM_MODELS.set_selection(
                    int(table_id), seat,
                    a["modelo"] if is_shanky_model(a["modelo"])
                    else None)
            except Exception:
                pass
        gear = gear_for_model(table["variant"], a["modelo"])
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
        if dispositivo is not None and table_id is not None:
            # A-115 (ronda 5): la identidad efectiva de la
            # pantalla en la unión puede cambiar a media sesión
            # por DOS escritores — este resolutor (reescribe la
            # firma del dispositivo a la letra de su asignación)
            # y el propio traductor (adopta la letra del veredicto
            # y firma con ella los eventos siguientes) — y cuando
            # el panel cambia la letra (asignación manual, PR
            # #33), el flujo vivo queda bajo la identidad vieja y
            # la unión abría uno virgen con la nueva que rechazaba
            # todo con SESION_DISTINTA. Se lleva la cuenta de la
            # ÚLTIMA identidad efectiva por (mesa, dispositivo):
            # si la de este evento difiere, viaja como
            # «screen_alias» y la unión MIGRA el flujo (mismo
            # last_seq, mismo héroe) en vez de abrir otro.
            efectivo = body.get("source_screen")
            if isinstance(efectivo, str) and efectivo:
                previo = _PANTALLA_EFECTIVA.get(
                    (int(table_id), dispositivo))
                if previo is not None and previo != efectivo:
                    body["screen_alias"] = previo
            # El registro SOLO se actualiza tras una aplicación
            # exitosa (en los llamadores): si este evento se
            # rechaza antes de llegar a la unión, el flujo sigue
            # bajo la identidad previa y el alias debe repetirse
            # en el siguiente evento.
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
    if variant is not None and variant not in OMAHA_VARIANTS:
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
                if payload["advice"].get("available"):
                    # Que no sea silencioso (ronda 7): había un
                    # consejo DISPONIBLE y se sustituye porque
                    # la pantalla no tiene letra en esta mesa —
                    # sin esta línea, la pantalla quedaba muda
                    # sin un solo rastro en ningún log.
                    print(f"PANEL: consejo DISPONIBLE bloqueado "
                          f"en mesa {table_id}: la pantalla "
                          f"{screen} no tiene letra asignada en "
                          f"el panel (sin letra no hay consejo "
                          f"en la mesa del equipo)", flush=True)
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
        # El vigilante en su propio hilo (falla 7): revisa
        # aunque no llegue ni un paquete.
        _vigilante_asegurar_hilo()
        # El empuje de consejos sin evento (integración
        # 2026-12-05): su propio hilo, misma razón.
        _empuje_asegurar_hilo()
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


def _registrar_decision_enviada(table_id, screen, advice, decision,
                                firma, asign, foto):
    """Captura del historial (etapa 1.5): deja en el grabador el
    consejo que SÍ se envió (ver ``HandRecorder.record_decision``).

    Se arma con lo que el envío ya tiene en la mano: el consejo
    final (el corregido al envío, que es el que el jugador vio),
    su equity y sims, el modelo vigente (el de la asignación del
    panel; si no, la marcha del consejo) y el por igualar / bote
    de la foto viva. NUNCA lanza ni frena un envío: es captura
    pura, posterior al envío, y cualquier hueco queda en NULL en
    la fila en vez de inventarse."""
    if _RECORDER is None or not isinstance(advice, dict):
        return
    try:
        seat = advice.get("seat")
        if seat is None or table_id is None:
            return
        if not isinstance(foto, dict):
            foto = _foto_viva_envio(table_id)
        por_igualar = None
        bote = None
        hand = foto.get("hand") if isinstance(foto, dict) else None
        if isinstance(hand, dict):
            bote = hand.get("pot_total")
            for row in hand.get("seats") or []:
                if isinstance(row, dict) and row.get("seat") == seat:
                    por_igualar = row.get("to_call")
                    break
        modelo = None
        if isinstance(asign, dict):
            modelo = asign.get("modelo")
        if not modelo:
            modelo = advice.get("gear")
        ex = decision.get("explanation") or {}
        _RECORDER.record_decision(int(table_id), {
            "seat": seat,
            "street": advice.get("street"),
            "action": decision.get("action"),
            "amount": decision.get("amount"),
            "equity": advice.get("equity"),
            "adjusted_equity": advice.get("adjusted_equity"),
            "sims": advice.get("num_simulations"),
            "modelo": modelo,
            "por_igualar": por_igualar,
            "bote_antes": bote,
            "pot_odds": ex.get("pot_odds"),
            "firma": firma,
            "letra": screen,
            "perfil": ex.get("profile")
            or advice.get("holdem_profile"),
            "razon": ex.get("reason"),
        })
    except Exception:
        pass


def _cc_send_advice(table_id, screen, advice, firma=None,
                    reintento=False):
    """Manda el consejo de ESTE evento a la APK de la pantalla
    que lo provocó, como SCAction por el canal CC.

    ``reintento`` marca la ÚNICA re-emisión permitida tras un
    veto de firma (defecto hermano nº 2, 2026-12-23): el
    consejo que entra con reintento=True ya es el recalculado
    sobre el estado vigente y, si la guarda de firma lo veta
    otra vez, el veto se asienta y no se insiste.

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
    # Guarda dura (ronda 2, 2026-12-05; convertida 2026-12-08):
    # un FOLD con to_call vigente ≤ 0 NO sale como FOLD jamás —
    # con 0 por igualar la jugada es CHECK, y un FOLD así solo
    # puede venir de un estado anterior en el que sí había algo
    # que igualar (el FOLD rancio de la sonda de cartas tardías
    # llegó con el turno del flop ya gratis). Hasta el
    # 2026-12-08 la puerta lo TIRABA y el turno quedaba MUDO
    # (vivo 19:40:49 UTC, mesa 26, jugador1: el cerebro dijo
    # FOLD, la puerta lo frenó «sería CHECK» y no salió NADA —
    # el jugador picó a mano). Desde la regla de oro (nunca un
    # turno sin decisión) la puerta CONVIERTE: el consejo sale
    # como CHECK 0 por el resto de la puerta, como debió ser.
    # Se juzga contra la foto viva; sin foto no se puede juzgar
    # y el envío sigue su curso.
    if str(decision.get("action") or "") == "FOLD" \
            and advice.get("seat") is not None:
        # Foto VIVA primero (ronda 6): la anotada puede ser la
        # que el empuje resucitó de antes del cierre de la mano.
        foto = _foto_viva_envio(table_id) \
            or _foto_envio_vigente(table_id)
        hand = (foto or {}).get("hand")
        if isinstance(hand, dict):
            for row in hand.get("seats") or []:
                if isinstance(row, dict) \
                        and row.get("seat") == advice.get("seat"):
                    to_call = row.get("to_call")
                    if to_call is not None and float(to_call) <= 0:
                        print(f"CC: consejo FOLD "
                              f"{decision.get('amount')} mesa "
                              f"{table_id} letra {screen} "
                              f"convertido a CHECK al envío: el "
                              f"to_call vigente del héroe es "
                              f"{to_call} (un FOLD no sale con "
                              f"to_call ≤ 0; la jugada es CHECK "
                              f"y el turno no se queda mudo)")
                        decision = {**decision,
                                    "action": "CHECK",
                                    "amount": 0.0}
                    break
    # Anti-duplicado y consejo rancio (falla 5, diagnóstico CC
    # fases 1 y 2, 2026-12-04): con la firma del estado material
    # del consejo (la calculan los caminos de eventos desde la
    # foto del propio payload), aquí se frenan dos cosas antes
    # de tocar el socket:
    #  - el consejo RANCIO: la foto vigente de la mesa ya dejó
    #    atrás a este consejo (el héroe se retiró en esta mano,
    #    la mano cerró o ya es otra mano) — se mata, no se
    #    entrega (en vivo era el FOLD/CHECK que llegaba DESPUÉS
    #    del fold del héroe y la APK lo ejecutaba igual);
    #  - el consejo DUPLICADO: esta pantalla ya recibió un
    #    consejo con exactamente esta firma (mismo turno, mismo
    #    estado) — en la APK el segundo consejo cancela al
    #    primero, así que el reenvío es daño, no redundancia.
    # Sin firma (llamadas directas antiguas) el comportamiento
    # es el de siempre.
    reservado = False
    clave_curso = None
    foto_viva = None
    if firma is not None and table_id is not None:
        # La validación se juzga contra la foto VIVA de la mesa
        # (ronda 6, 2026-12-05): entre el cálculo del consejo y
        # este envío la mano pudo CERRAR (el consejo
        # fuera_de_contexto de la resistencia final, en fase
        # fin_de_mano) y la foto anotada no siempre lo sabe —
        # el empuje anota la suya y puede resucitar la de la
        # mano viva sobre la del cierre. Sin foto viva (no se
        # pudo leer), manda la anotada de siempre.
        foto_viva = _foto_viva_envio(table_id)
        motivo = _consejo_bloqueado_por_foto(
            table_id, firma, foto=foto_viva)
        if motivo is not None:
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: {motivo}")
            return
        # Validación contra la firma VIGENTE (ronda 2,
        # 2026-12-05): la firma del consejo describe el estado
        # al calcularse; si el estado material ya cambió (otro
        # evento aterrizó entre el cálculo y este envío), el
        # consejo trae el monto/la acción de un estado anterior
        # y no sale — el fresco lo trae el siguiente evento o
        # el empuje. Era el residuo del hallazgo A a 3 pantallas
        # (CALL 0.14 calculado antes de la subida que dejó el
        # to_call en 0.49) y la vía de salida del FOLD rancio
        # de las cartas tardías a 1 pantalla.
        vigente = _firma_vigente_envio(table_id, advice,
                                       foto=foto_viva)
        if vigente is not None and vigente != firma:
            # Defecto hermano nº 2 (2026-12-23, mano 1192 de
            # mesa 30): el veto callaba y punto — si el estado
            # seguía moviéndose, ningún evento posterior traía
            # el consejo fresco y el turno moría mudo con un
            # full house en la mano. Ahora el veto dispara UN
            # recálculo inmediato sobre el estado vigente y UN
            # intento de envío con la firma nueva (tope duro:
            # un reintento por turno, _REINTENTOS_FIRMA); si el
            # reintento no produce consejo válido o la guarda
            # lo veta otra vez, el veto se asienta abajo y no
            # se insiste.
            if not reintento and _reintento_tras_veto_firma(
                    table_id, screen, advice, firma):
                return
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: el estado cambió "
                  f"desde el cálculo (firma distinta: el consejo "
                  f"saldría con datos de un estado anterior)")
            return
        # Anti-duplicado CON RESERVA (ronda 2, 2026-12-05): la
        # lectura de la firma enviada y el registro tras enviar
        # dejaban una ventana por la que el camino del evento y
        # el empuje mandaban el MISMO consejo dos veces el mismo
        # instante. El primer hilo reserva la firma aquí, antes
        # de enviar; el segundo la ve reservada y se frena.
        with _ENVIO_LOCK:
            previa = _valor_vigente(
                _CONSEJOS_ENVIADOS, (int(table_id), str(screen)))
            clave_curso = (int(table_id), str(screen), firma)
            if previa is not None and previa == firma:
                duplicado = "ya se envió"
            elif clave_curso in _ENVIOS_EN_CURSO:
                duplicado = "otro hilo ya lo está enviando"
            else:
                duplicado = None
                _ENVIOS_EN_CURSO.add(clave_curso)
                reservado = True
        if duplicado is not None:
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: duplicado del "
                  f"mismo turno y estado ({duplicado})")
            return
    # Un solo consejo por TURNO (2026-12-08, mano 921 de mesa
    # 24): el anti-duplicado por firma no basta — la firma
    # incluye el largo del log y el bote, que PARPADEAN cuando
    # la unión re-fusiona el estado entre pantallas, y en la
    # 921 el mismo spot preflop salió CALL, RAISE, CALL, CALL
    # con cuatro firmas «distintas» (en la APK cada SCAction
    # nueva cancela la anterior: el jugador se quedó sin poder
    # mover a media ejecución). Aquí el turno se identifica
    # por su SPOT (lo que el héroe enfrenta, según la foto
    # viva) y la primera decisión enviada ES la del turno:
    # cualquier consejo posterior para el mismo spot no sale,
    # traiga la firma que traiga. Vale para los consejos con
    # firma (el camino de siempre) y para los de respaldo
    # (firma None pero marcados): las llamadas directas sin
    # firma y sin marca conservan el comportamiento histórico.
    clave_turno = None
    if table_id is not None and advice.get("seat") is not None \
            and (firma is not None or advice.get("respaldo")):
        foto_turno = foto_viva or _foto_viva_envio(table_id) \
            or _foto_envio_vigente(table_id)
        hand_ref = None
        try:
            if _FEED is not None:
                hand_ref = (_FEED.status(int(table_id))
                            or {}).get("hand_id")
        except Exception:
            hand_ref = None
        clave_turno = _clave_turno(advice, foto_turno,
                                   hand_ref=hand_ref)
        if clave_turno is not None and _turno_ya_enviado(
                table_id, screen, clave_turno):
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: este turno ya "
                  f"recibió su decisión (spot mano "
                  f"{clave_turno[0]}, {clave_turno[1]}, asiento "
                  f"{clave_turno[2]}); un turno, una decisión")
            if reservado:
                _liberar_envio_en_curso(clave_curso)
            return
    # Puerta de legalidad AL ENVÍO (ronda 8, 2026-12-06): la
    # última corrección antes del socket — el consejo se juzga
    # contra los límites legales del estado VIVO, no solo
    # contra los del cálculo ni contra la firma (que no cubre
    # el tope efectivo). Ver _corregir_consejo_al_envio.
    decision = _corregir_consejo_al_envio(
        table_id, advice, decision, foto=foto_viva)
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
            # Que no sea silencioso (ronda 7): el consejo es de
            # OTRO asiento, no del que esta pantalla declaró
            # como suyo — mandarlo sería darle la jugada de otro.
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: el consejo es "
                  f"del asiento {hero_seat} y esta pantalla "
                  f"declaró el {screen_seat[screen]} como suyo",
                  flush=True)
            _liberar_envio_en_curso(clave_curso)
            return
        asign = _PANEL.assignment_for_letter(int(table_id),
                                             str(screen))
        if asign is None:
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: la pantalla no "
                  f"tiene asignación en el panel para esta mesa",
                  flush=True)
            _liberar_envio_en_curso(clave_curso)
            return
        # La clave de dispositivo de la asignación (o el usuario,
        # si la asignación es vieja y aún no trae dispositivo).
        dispositivo = asign.get("dispositivo") or asign.get("usuario")
        if not dispositivo:
            print(f"CC: consejo {decision.get('action')} "
                  f"{decision.get('amount')} mesa {table_id} "
                  f"letra {screen} NO enviado: la asignación "
                  f"no trae dispositivo ni usuario", flush=True)
            _liberar_envio_en_curso(clave_curso)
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
        # La reserva en curso se libera en cualquier desenlace:
        # si el consejo salió, manda el registro de enviados; si
        # no salió, la firma no debe quedar frenada.
        _liberar_envio_en_curso(clave_curso)
        # Confirmación del envío (arreglo del candado,
        # 2026-12-23, mano …636 de mesa 27): «salió por el
        # socket» no basta para dar el turno por decidido —
        # send_decision devuelve True cuando los bytes entran
        # al buffer (sendall sin error), pero si la conexión
        # murió al escribir o justo después, el consejo nunca
        # cuaja en la pantalla y registrar el spot lo quemaba
        # sin destrabe posible (48 s de supresión hasta morir
        # el turno). El registro de enviados — sellos, firma y
        # el spot del candado — se anota SOLO con el envío
        # confirmado: escrito Y conexión viva al salir de la
        # escritura. Sin confirmación el spot NO queda
        # registrado y el consejo puede reintentar por el
        # empuje o el siguiente evento; y si un spot confirmado
        # se atasca sin cuajar, la red del vigilante
        # (_destrabe_turno_atorado) lo libera una sola vez.
        confirmado = bool(sent)
        if sent:
            try:
                confirmado = bool(
                    _CC.is_connected(dispositivo))
            except Exception:
                confirmado = bool(sent)
        # El vigilante usa este sello: si el consejo se envió
        # (y quedó confirmado), la mesa no está atorada.
        if confirmado:
            try:
                _ULTIMO_CONSEJO[int(table_id)] = time.monotonic()
            except Exception:
                pass
            # Sellos POR PANTALLA (falla 7): el sello de mesa ya
            # no basta — el consejo a la pantalla A tapaba el
            # silencio de B y C. Se estampa la letra y el
            # dispositivo, y se registra la firma enviada (el
            # anti-duplicado de la falla 5 y la prueba del
            # vigilante de que ESTA pantalla ya tiene su
            # consejo vigente).
            if firma is not None:
                try:
                    ahora_m = time.monotonic()
                    with _ENVIO_LOCK:
                        _CONSEJOS_ENVIADOS[
                            (int(table_id), str(screen))] = \
                            (_FEED, firma)
                        _ULTIMO_CONSEJO_PANTALLA[
                            (int(table_id), str(screen))] = \
                            (_FEED, ahora_m)
                        if dispositivo:
                            _CONSEJOS_ENVIADOS[
                                (int(table_id),
                                 str(dispositivo))] = (_FEED, firma)
                            _ULTIMO_CONSEJO_PANTALLA[
                                (int(table_id),
                                 str(dispositivo))] = \
                                (_FEED, ahora_m)
                except Exception:
                    pass
            # El turno queda decidido para esta pantalla
            # (2026-12-08): el spot se anota SOLO si el consejo
            # salió — un envío fallido no quema el turno. Desde
            # el arreglo del 2026-12-23, «salió» = envío
            # CONFIRMADO (conexión viva tras la escritura): un
            # envío sin confirmar tampoco quema el turno.
            if clave_turno is not None:
                try:
                    _registrar_turno_enviado(
                        table_id, screen, clave_turno)
                except Exception:
                    pass
            # Captura del historial (etapa 1.5, 2026-12-06): el
            # consejo que SÍ salió queda registrado en el grabador
            # (tabla decisiones: consejo, equity, sims, modelo
            # vigente). Es SOLO captura — va tras el envío, envuelto
            # y sin tocar una sola decisión — y el grabador aparea
            # la fila con la acción real cuando el jugador actúe.
            _registrar_decision_enviada(
                table_id, screen, advice, decision, firma, asign,
                foto_viva)
        # «enviado» = los bytes entraron al buffer del socket
        # (sendall sin error) Y la conexión siguió viva al
        # salir de la escritura (confirmación del 2026-12-23).
        # «SIN CONFIRMAR» = escrito al socket pero la conexión
        # cayó: el consejo no se da por entregado y el turno
        # NO quedó registrado. «SIN CONEXIÓN CC» = el dispositivo
        # no tiene conexión CC viva. «ERROR envío» = estaba
        # conectado y el socket se rompió al escribir (el error
        # con el motivo ya lo imprimió send_action; aquí se deja
        # constancia de mesa/letra/dispositivo y de que la
        # pantalla debe reconectarse). Que un fallo de escritura
        # no se lea como «enviado» (2026-12-04, mesa 18).
        if sent and confirmado:
            estado = "enviado"
        elif sent:
            estado = ("SIN CONFIRMAR (escrito al socket pero "
                      "la conexión cayó; el turno no queda "
                      "registrado)")
        elif _CC.is_connected(dispositivo):
            estado = ("ERROR envío (socket roto al escribir, "
                      "conexión cerrada)")
        else:
            estado = "SIN CONEXIÓN CC"
        print(f"CC: consejo {decision.get('action')} "
              f"{decision.get('amount')} mesa {table_id} letra "
              f"{screen} dispositivo {dispositivo} -> {estado}")
    except Exception:
        _liberar_envio_en_curso(clave_curso)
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
        table_id, screen, advice, firma = lst.pop(0)
        try:
            # Ráfaga residual del candado (2026-12-24, mano
            # 1514 de mesa 32): en una tormenta de eventos del
            # mismo spot (reaplicaciones del resync), cada
            # evento dejaba su consejo pendiente y el drenaje
            # lo intentaba contra un spot YA decidido — la
            # puerta lo frenaba, pero cada freno era una línea
            # «un turno, una decisión» (4× en ~5 s en la 1514).
            # Si el spot ya tiene su decisión, el pendiente se
            # descarta aquí, en silencio: la puerta de
            # _cc_send_advice queda como guarda de último
            # recurso, no como el freno de cada reintento.
            if _spot_ya_decidido(table_id, screen, advice):
                continue
            _cc_send_advice(table_id, screen, advice, firma=firma)
        except Exception:
            pass


# ---------------------------------------------------------------------
# Registros del envío (correcciones del diagnóstico CC, 2026-12-04:
# fallas 5 y 7 y hallazgo C). Todo en memoria y con su propio
# candado — el envío corre FUERA de _LOCK a propósito y estos
# dicts no deben reintroducirlo.
# ---------------------------------------------------------------------

_ENVIO_LOCK = threading.Lock()

# Cada registro guarda, junto a su valor, el FeedHub que lo
# produjo: los registros describen el mundo de UN hub (en
# producción el hub es único y vive lo que el proceso; si el
# hub cambia, los registros del mundo anterior quedan inertes
# y nunca frenan un consejo del mundo nuevo).
# (mesa, pantalla) y (mesa, dispositivo) -> (hub, firma del
# último consejo EFECTIVAMENTE enviado a ese destino).
_CONSEJOS_ENVIADOS: dict = {}
# (mesa, pantalla, firma) con un envío EN CURSO (ronda 2,
# 2026-12-05): el anti-duplicado leía la firma enviada y el
# envío registraba DESPUÉS de mandar — dos hilos a la vez (el
# camino del evento y el empuje) pasaban la lectura a la vez y
# el consejo salía DOS VECES el mismo instante. Ahora el
# primer hilo RESERVA la firma antes de enviar y el segundo
# se frena como duplicado; la reserva se libera si el envío
# no sale (sin asignación, sin dispositivo o socket roto).
_ENVIOS_EN_CURSO: set = set()
# (mesa, pantalla) y (mesa, dispositivo) -> (hub, monotonic
# del último envío): los sellos POR PANTALLA del vigilante
# (falla 7). El sello histórico por mesa (_ULTIMO_CONSEJO) se
# mantiene.
_ULTIMO_CONSEJO_PANTALLA: dict = {}
#: A-115 (ronda 5): última identidad efectiva (source_screen ya
#: resuelto) por (mesa, dispositivo) — la memoria que permite
#: migrar el flujo de la unión cuando la identidad cambia.
_PANTALLA_EFECTIVA: dict = {}
# mesa -> (hub, {"hand_number", "hand_active",
# "folded": {seat: bool}}): la foto mínima que el envío
# consulta para matar el consejo rancio (el héroe ya foldeó /
# la mano ya cerró o avanzó).
_FOTO_ENVIO: dict = {}
# mesa -> (hub, {"causa", "device", "cuando", "hand_id"}):
# mesas marcadas para re-sincronización tras una acción
# rechazada (hallazgo C); las procesa el vigilante.
_RESYNC_PENDIENTE: dict = {}
# (mesa, pantalla) -> (hub, {"hand": identidad de la mano,
# "spots": {clave, ...}}): los TURNOS que ya recibieron su
# decisión (2026-12-08, mano 921 de mesa 24). La firma del
# consejo parpadea con la reconstrucción del estado de la
# unión (largo del log, bote), así que el anti-duplicado por
# firma no basta: en la 921 salieron CUATRO consejos para el
# mismo spot con cuatro firmas distintas, y el registro por
# firma se limpia además con cada snapshot aplicado. Un
# turno se identifica por su SPOT — (identidad de la mano:
# el hand_id del feed o, sin él, el nº de mano de la sesión;
# calle, asiento, por_igualar, apuesta de calle del héroe,
# apuesta vigente, boards) —, que es justo lo que NO cambia
# mientras el turno es el mismo. Este registro NO se limpia con los snapshots:
# se limpia solo cuando el vigilante procesa una
# resincronización por acción rechazada (el consejo no cuajó
# en la mesa y el turno sigue abierto de verdad) y se acota
# solo a la mano vigente de cada pantalla. Desde el arreglo
# del candado (2026-12-23) hay UNA vía más, acotada: el
# vigilante puede quitar la llave de UN solo spot — el
# atorado, con el héroe aún por actuar en él — para su única
# re-emisión (_destrabe_turno_atorado); ni la mesa entera ni
# los demás spots se tocan por esa vía.
_TURNOS_ENVIADOS: dict = {}
# (mesa, pantalla) -> (hub, {"hand": identidad de la mano,
# "spots": {clave, ...}}): los spots de la mano vigente que
# ya gastaron su ÚNICA re-emisión del vigilante (2026-12-23).
# Espejo de _TURNOS_ENVIADOS, acotado a la mano vigente: el
# tope es duro — una re-emisión por llave por mano, y si el
# spot se atasca otra vez ya no hay segundo destrabe.
_REEMISIONES_TURNO: dict = {}


def _clave_turno(advice, photo, hand_ref=None):
    """La clave del TURNO (spot) de un consejo según la foto:
    lo que el héroe enfrenta, sin nada que parpadee. None si
    la foto no puede decir el spot (sin mano activa, sin la
    fila del asiento). ``hand_ref`` es la identidad de la
    mano leída del hub (su hand_id) cuando el llamador la
    pudo leer: la foto del envío sale del callback de fotos
    del hub y NO trae el bloque «feed» con el hand_id, así
    que el llamador la aporta aparte."""
    if not isinstance(advice, dict) \
            or not isinstance(photo, dict):
        return None
    hand = photo.get("hand")
    if not isinstance(hand, dict) or not hand.get("hand_active"):
        return None
    seat = advice.get("seat")
    if seat is None:
        return None
    row = None
    for s in hand.get("seats") or []:
        if isinstance(s, dict) and s.get("seat") == seat:
            row = s
            break
    if row is None:
        return None
    boards = hand.get("boards") or []
    # La identidad de la mano manda el hand_id del feed (el
    # gameid de la sala): el hand_number de la SESIÓN no
    # basta — tras el cierre forzado de una mano atorada y
    # la reapertura, la sesión reconstruida numera la mano
    # nueva con el MISMO número que la muerta (las dos
    # aperturas de la batería del atorón son «mano 2» para
    # la sesión) y el spot saldría idéntico siendo OTRA
    # mano. El hand_id llega por el parámetro (leído del
    # hub) o por el bloque «feed» de la foto si lo trae; sin
    # ninguno, manda el número de siempre.
    if hand_ref is None:
        feed_block = photo.get("feed")
        if isinstance(feed_block, dict):
            hand_ref = feed_block.get("hand_id")
    if hand_ref is None:
        hand_ref = hand.get("hand_number")
    return (
        hand_ref,
        advice.get("street") or hand.get("street"),
        seat,
        float(row.get("to_call") or 0),
        float(row.get("street_bet") or 0),
        float(hand.get("current_bet") or 0),
        tuple(tuple(b) for b in boards),
    )


def _turno_ya_enviado(table_id, screen, clave):
    """True si ESTE turno (spot) ya recibió su decisión en
    esta pantalla: la primera decisión del turno es LA
    decisión, aunque el consejo nuevo traiga otra firma."""
    with _ENVIO_LOCK:
        ent = _valor_vigente(
            _TURNOS_ENVIADOS, (int(table_id), str(screen)))
    if not ent:
        return False
    return ent.get("hand") == clave[0] \
        and clave in ent.get("spots", ())


def _registrar_turno_enviado(table_id, screen, clave):
    """Anota el spot como decidido para esta pantalla. La
    entrada se acota a la mano vigente: al cambiar el nº de
    mano, los spots de la mano muerta se descartan."""
    with _ENVIO_LOCK:
        key = (int(table_id), str(screen))
        ent = _valor_vigente(_TURNOS_ENVIADOS, key)
        if ent is None or ent.get("hand") != clave[0]:
            ent = {"hand": clave[0], "spots": set()}
        ent["spots"].add(clave)
        _TURNOS_ENVIADOS[key] = (_FEED, ent)


def _limpiar_turnos_mesa(table_id):
    """Descarta los turnos registrados de una mesa: SOLO lo
    llama la resincronización por acción rechazada — el
    consejo enviado no cuajó en la mesa, el turno sigue
    abierto y una decisión fresca debe poder salir."""
    with _ENVIO_LOCK:
        for k in [k for k in _TURNOS_ENVIADOS
                  if k[0] == int(table_id)]:
            _TURNOS_ENVIADOS.pop(k, None)


def _spot_ya_decidido(table_id, screen, advice):
    """True si el SPOT de este consejo ya recibió su decisión
    en esta pantalla — la misma clave de turno y el mismo
    registro que la puerta de ``_cc_send_advice`` consulta.

    La maquinaria de reintento (el empuje y el drenaje de
    pendientes) juzgaba «ya entregado» por la FIRMA, que es
    la huella fina del estado (largo del log, bote, stack) y
    PARPADEA cuando la unión re-fusiona el estado sin que el
    spot cambie; el candado juzga por el SPOT (lo que el
    héroe enfrenta: mano, calle, asiento, por igualar,
    apuesta vigente, boards). Con la firma parpadeada, el
    empuje reintentaba cada 2 s contra un spot ya decidido y
    cada intento moría en la puerta con su línea «un turno,
    una decisión» — la ráfaga residual del 2026-12-24 (mesa
    32: 8× en la 1470, 9× y 10× en la 1471, 10× en la 1476,
    4× en la 1514). Esta consulta pone a los reintentos en
    la misma noción de turno que el candado: spot decidido
    = no se intenta. Si la clave no se puede calcular (sin
    foto, sin fila del asiento), devuelve False y el consejo
    sigue su camino de siempre: la puerta decide."""
    if table_id is None or screen is None \
            or not isinstance(advice, dict) \
            or advice.get("seat") is None:
        return False
    foto = _foto_viva_envio(table_id) \
        or _foto_envio_vigente(table_id)
    if not foto:
        return False
    hand_ref = None
    try:
        if _FEED is not None:
            hand_ref = (_FEED.status(int(table_id))
                        or {}).get("hand_id")
    except Exception:
        hand_ref = None
    clave = _clave_turno(advice, foto, hand_ref=hand_ref)
    if clave is None:
        return False
    return _turno_ya_enviado(table_id, screen, clave)


def _destrabe_turno_atorado(table_id, screen, consejo,
                            seat=None):
    """La red del vigilante para el candado de turno
    (2026-12-23, mano …636 de mesa 27): el consejo salió por
    el socket y el spot quedó registrado, pero nunca cuajó en
    la pantalla del jugador — cada recomputo del mismo spot
    se suprime («un turno, una decisión») y, con la mano
    activa, la re-sincronización del vigilante devuelve
    falso a propósito: no había NINGÚN destrabe hasta que el
    turno moría por tiempo (48 s en la …636).

    El destrabe es acotado y se juzga contra la foto viva:
      - el spot del consejo hoy disponible se reconstruye de
        la foto, con la misma clave que el envío calcula;
      - la foto confirma que el héroe SIGUE por actuar en
        ese mismo spot (mano activa, su turno, no retirado);
      - el spot está registrado en _TURNOS_ENVIADOS de ESTA
        pantalla (si no está, el atorón no es del candado y
        no se toca nada);
      - el spot no ha gastado ya su única re-emisión de la
        mano (tope duro: UNA por llave por mano, anotada en
        _REEMISIONES_TURNO).
    Cumplido todo, se quita SOLO esa llave del registro, se
    anota la re-emisión como gastada y se devuelve la clave:
    el llamador re-emite UNA vez por la puerta normal de
    envío. Sin snapshot ni resync completo. Si algo no
    cuadra, devuelve None y no toca nada."""
    if screen is None or not isinstance(consejo, dict) \
            or not consejo.get("available"):
        return None
    if seat is None:
        seat = consejo.get("seat")
    if seat is None:
        return None
    if consejo.get("seat") is None:
        consejo = {**consejo, "seat": seat}
    foto = _foto_viva_envio(table_id) \
        or _foto_envio_vigente(table_id)
    if not foto:
        return None
    hand = foto.get("hand")
    if not isinstance(hand, dict) or not hand.get("hand_active"):
        return None
    turno = hand.get("turn_seat")
    if turno is not None and turno != seat:
        return None
    fila = None
    for s in hand.get("seats") or []:
        if isinstance(s, dict) and s.get("seat") == seat:
            fila = s
            break
    if fila is None or fila.get("folded"):
        return None
    hand_ref = None
    try:
        if _FEED is not None:
            hand_ref = (_FEED.status(int(table_id))
                        or {}).get("hand_id")
    except Exception:
        hand_ref = None
    clave = _clave_turno(consejo, foto, hand_ref=hand_ref)
    if clave is None:
        return None
    key = (int(table_id), str(screen))
    with _ENVIO_LOCK:
        ent = _valor_vigente(_TURNOS_ENVIADOS, key)
        if not ent or ent.get("hand") != clave[0] \
                or clave not in ent.get("spots", ()):
            return None
        reem = _valor_vigente(_REEMISIONES_TURNO, key)
        if reem is not None and reem.get("hand") == clave[0] \
                and clave in reem.get("spots", ()):
            return None
        ent["spots"].discard(clave)
        if reem is None or reem.get("hand") != clave[0]:
            reem = {"hand": clave[0], "spots": set()}
        reem["spots"].add(clave)
        _REEMISIONES_TURNO[key] = (_FEED, reem)
    return clave


# (mesa, pantalla) -> (hub, {"hand": identidad de la mano,
# "turnos": {(mano, calle, asiento), ...}}): los turnos que
# ya gastaron su ÚNICO reintento tras veto de firma (defecto
# hermano nº 2, 2026-12-23). Espejo de _REEMISIONES_TURNO,
# acotado a la mano vigente de cada pantalla: un reintento
# por turno, y si el estado sigue cambiando el veto se
# asienta — no se insiste.
_REINTENTOS_FIRMA: dict = {}


def _reintento_firma_disponible(table_id, screen, turno):
    """True si este turno (mano, calle, asiento) aún no usó
    su reintento tras veto de firma en esta mano — y lo anota
    como gastado. La identidad del turno sale de la propia
    firma vetada: es el turno del cálculo, no el del estado
    nuevo."""
    key = (int(table_id), str(screen))
    with _ENVIO_LOCK:
        ent = _valor_vigente(_REINTENTOS_FIRMA, key)
        if ent is None or ent.get("hand") != turno[0]:
            ent = {"hand": turno[0], "turnos": set()}
        if turno in ent.get("turnos", ()):
            return False
        ent["turnos"].add(turno)
        _REINTENTOS_FIRMA[key] = (_FEED, ent)
        return True


def _reintento_tras_veto_firma(table_id, screen, advice,
                               firma_vetada):
    """El reintento único tras el veto de firma (defecto
    hermano nº 2, 2026-12-23, mano 1192 de mesa 30): la
    guarda vetó el consejo porque el estado cambió entre el
    cálculo y el envío, y el flujo viejo callaba — con el
    estado inestable de ese dispositivo, ningún evento
    posterior trajo el consejo fresco y el turno murió mudo.

    Aquí se recalcula UNA vez sobre el estado vigente (el
    consejo fresco del hub para este héroe) y se despacha
    por la puerta normal con su firma nueva: la puerta
    reaplica TODAS sus guardas (rancio, firma vigente otra
    vez, anti-duplicado, candado de turno, legalidad), así
    que sin estado válido fresco no sale basura — sale el
    veto asentado. True si el reintento se despachó; False
    si el turno ya gastó su reintento, si el hub no tiene
    consejo fresco disponible o si el consejo fresco no
    tiene firma (sin foto válida no se manda nada)."""
    if not isinstance(firma_vetada, tuple) \
            or len(firma_vetada) < 3:
        return False
    turno = (firma_vetada[0], firma_vetada[1], firma_vetada[2])
    if not _reintento_firma_disponible(table_id, screen, turno):
        return False
    seat = advice.get("seat") if isinstance(advice, dict) \
        else None
    if seat is None:
        seat = firma_vetada[2]
    # Corrección 2026-12-24 (puerta de suite de la caja,
    # despliegue del paquete nº 2): el recálculo NO puede
    # ser la vía que CREA la sesión de la mesa.
    # ``_FEED.advice()`` crea la sesión si no existe (el hub
    # la pide a ``_get_session``), y para una mesa declarada
    # en el almacén pero sin sesión de tráfico eso fabrica
    # la mano fantasma nº 1: desde ahí la foto «viva» de la
    # mesa es la fantasma y todo consejo posterior se
    # bloquea como rancio (los 3 fallos de
    # TestFirmaVigenteAlEnviar en la suite de la caja; en el
    # clon, con el almacén vacío, el defecto era invisible).
    # Sin sesión del tráfico no hay estado vigente sobre el
    # que recalcular: el veto se asienta, como antes del
    # paquete. Mirar sin crear es ``_sesion_del_trafico`` —
    # la misma corrección que ``_photo`` recibió el
    # 2026-12-06.
    if _sesion_del_trafico(int(table_id)) is None:
        return False
    try:
        if seat is not None:
            fresco = _FEED.advice(int(table_id),
                                  hero_seat=int(seat))
        else:
            fresco = _FEED.advice(int(table_id))
    except Exception:
        return False
    if not fresco or not fresco.get("available"):
        return False
    foto = _photo(table_id)
    firma_nueva = _firma_consejo(fresco, foto)
    if firma_nueva is None:
        return False
    _anotar_foto_envio(table_id, foto)
    decision = fresco.get("decision") or {}
    print(f"CC: consejo {decision.get('action')} "
          f"{decision.get('amount')} mesa {table_id} letra "
          f"{screen}: veto de firma — reintento único con el "
          f"consejo recalculado sobre el estado vigente",
          flush=True)
    _cc_send_advice(table_id, screen, fresco,
                    firma=firma_nueva, reintento=True)
    return True


def _valor_vigente(registro, clave):
    """El valor de un registro si pertenece al hub actual;
    None si no está o es de un mundo anterior."""
    entrada = registro.get(clave)
    if entrada is None:
        return None
    hub, valor = entrada
    if hub is not _FEED:
        return None
    return valor


def _firma_consejo(advice, photo):
    """Firma del estado material en el que se calculó un
    consejo: (mano, calle, asiento del héroe, su to_call, su
    apuesta de calle, su stack, bote, apuesta vigente, boards,
    nº de acciones de la mano, acción y monto del consejo).

    Dos consejos con la misma firma son EL MISMO consejo para
    el mismo estado: reenviarlo es el duplicado de la falla 5.
    Cualquier cambio material (un rival apuesta, el héroe paga,
    cambia la calle o el board) cambia la firma y el consejo
    nuevo SÍ se envía — el re-disparo tras el check queda
    intacto porque el to_call del héroe cambia con la subida
    que le llega. Sin consejo disponible no hay firma."""
    if not isinstance(advice, dict) or not advice.get("available"):
        return None
    hand = {}
    if isinstance(photo, dict):
        hand = photo.get("hand") or {}
    if not isinstance(hand, dict):
        hand = {}
    seat = advice.get("seat")
    fila = {}
    for row in hand.get("seats") or []:
        if isinstance(row, dict) and row.get("seat") == seat:
            fila = row
            break
    decision = advice.get("decision") or {}
    boards = []
    for b in hand.get("boards") or []:
        boards.append(tuple(b) if isinstance(b, (list, tuple))
                      else b)
    return (
        hand.get("hand_number"),
        advice.get("street") or hand.get("street"),
        seat,
        fila.get("to_call"),
        fila.get("street_bet"),
        fila.get("stack"),
        hand.get("pot_total"),
        hand.get("current_bet"),
        tuple(boards),
        len(hand.get("action_log") or []),
        str(decision.get("action") or ""),
        float(decision.get("amount") or 0.0),
    )


def _entrada_foto(photo):
    """La entrada de foto mínima (mano en curso, retirados, la
    mano completa) desde una foto de estado, o None si la foto
    no trae mano utilizable."""
    if not isinstance(photo, dict):
        return None
    hand = photo.get("hand")
    if not isinstance(hand, dict):
        return None
    folded = {}
    for row in hand.get("seats") or []:
        if isinstance(row, dict) and row.get("seat") is not None:
            try:
                folded[int(row["seat"])] = bool(row.get("folded"))
            except (TypeError, ValueError):
                continue
    return {
        "hand_number": hand.get("hand_number"),
        "hand_active": bool(hand.get("hand_active")),
        "folded": folded,
        # La mano completa de la foto: la validación de la
        # firma al enviar (ronda 2, 2026-12-05) reconstruye
        # con ella la firma del estado VIGENTE y la compara
        # con la del consejo — si el estado material cambió
        # desde el cálculo (subió el to_call, entró la acción
        # del héroe), el consejo no sale con datos viejos.
        "hand": hand,
    }


def _anotar_foto_envio(table_id, photo):
    """Actualiza la foto mínima de la mesa que el envío
    consulta (quién ya se retiró y en qué mano va la mesa).
    La foto sale del payload del propio evento aplicado: no
    cuesta ninguna lectura extra."""
    if table_id is None:
        return
    entrada = _entrada_foto(photo)
    if entrada is None:
        return
    try:
        clave = int(table_id)
    except (TypeError, ValueError):
        return
    with _ENVIO_LOCK:
        _FOTO_ENVIO[clave] = (_FEED, entrada)


def _foto_viva_envio(table_id):
    """La foto mínima de la mesa leída EN VIVO ahora mismo
    (ronda 6, 2026-12-05), o None si no se puede leer.

    La foto ANOTADA tiene un punto ciego: la anota quien pasa
    por el camino de eventos — y el empuje anota LA SUYA antes
    de enviar. Si la mano cerró entre la foto del empuje y su
    envío, su anotación RESUCITABA la foto de la mano viva
    sobre la del cierre que el evento hand_end acababa de
    anotar, y las guardas juzgaban contra la foto resucitada:
    el consejo salía con la mano ya cerrada (resistencia
    final: consejos ``fuera_de_contexto`` en fase fin_de_mano
    en el tramo heads-up del torneo). La validación al enviar
    lee la foto viva y la anotada queda de respaldo para
    cuando la viva no se puede leer.

    La foto viva se pide al MISMO callback con el que el hub
    arma los payloads (``_FEED._get_photo``): es la fuente
    autoritativa del estado que la firma describe — leerla de
    otro sitio podría mezclar dos registros de sesiones."""
    if table_id is None:
        return None
    photo = None
    try:
        get_photo = getattr(_FEED, "_get_photo", None)
        if get_photo is not None:
            photo = get_photo(int(table_id))
    except Exception:
        photo = None
    if photo is None:
        try:
            photo = _photo(int(table_id))
        except Exception:
            return None
    return _entrada_foto(photo)


def _consejo_bloqueado_por_foto(table_id, firma, foto=None):
    """Motivo para NO enviar un consejo, según la foto vigente
    de su mesa — o None si el consejo sigue vivo. El consejo
    rancio se mata aquí, no se entrega: si la mano ya avanzó,
    si la mano ya no está activa, o si el héroe del consejo ya
    se retiró en esta mano, mandarlo es el daño de la falla 5
    en su forma rancia (el CHECK/FOLD que la APK ejecutaba
    después del fold del héroe).

    ``foto`` permite juzgar contra una foto dada (la VIVA que
    el envío lee al momento, ronda 6); sin ella se usa la
    anotada de siempre."""
    if firma is None or table_id is None:
        return None
    try:
        clave = int(table_id)
    except (TypeError, ValueError):
        return None
    if foto is None:
        with _ENVIO_LOCK:
            foto = _valor_vigente(_FOTO_ENVIO, clave)
    if not foto:
        return None
    if foto.get("hand_number") != firma[0]:
        return "la mano ya avanzó (consejo rancio)"
    if not foto.get("hand_active"):
        return "la mano ya no está activa"
    seat = firma[2]
    if seat is not None:
        try:
            if foto.get("folded", {}).get(int(seat)):
                return "el héroe ya se retiró en esta mano"
        except (TypeError, ValueError):
            pass
    return None


def _liberar_envio_en_curso(clave):
    """Retira la reserva de un envío en curso (ronda 2): se
    libera cuando el envío ya quedó registrado como enviado
    (manda el registro) o cuando no salió por cualquier vía
    (sin asignación, sin dispositivo, socket roto), para que
    un consejo legítimo posterior con la misma firma no quede
    frenado por una reserva muerta."""
    if clave is None:
        return
    with _ENVIO_LOCK:
        _ENVIOS_EN_CURSO.discard(clave)


def _foto_envio_vigente(table_id):
    """La foto mínima anotada de la mesa (la del último evento
    aplicado), o None si aún no hay ninguna."""
    if table_id is None:
        return None
    try:
        clave = int(table_id)
    except (TypeError, ValueError):
        return None
    with _ENVIO_LOCK:
        return _valor_vigente(_FOTO_ENVIO, clave)


def _firma_vigente_envio(table_id, advice, foto=None):
    """La firma del estado VIGENTE de la mesa para ESTE consejo,
    reconstruida con la mano de la foto anotada del último evento
    aplicado — o None si aún no hay foto con mano (no se puede
    validar: el envío sigue su curso de siempre).

    Ronda 2 (2026-12-05): la firma con la que un consejo se
    calculó describe el estado de ESE momento; si entre el
    cálculo y el envío el estado material cambió (la subida del
    rival aterrizó y el to_call subió — residuo del hallazgo A a
    3 pantallas —, o la acción del héroe entró y su turno se
    cerró — el FOLD rancio de las cartas tardías —), la firma
    vigente difiere y el consejo NO sale: saldría con el monto o
    la acción de un estado anterior. El consejo fresco lo
    entrega el siguiente evento o el empuje, que recalcula
    sobre el estado vigente.

    ``foto`` (ronda 6): la foto VIVA leída al enviar manda
    sobre la anotada — la anotada la puede resucitar el empuje
    con una foto anterior al cierre de la mano."""
    if foto is None:
        foto = _foto_envio_vigente(table_id)
    if not foto:
        return None
    hand = foto.get("hand")
    if not isinstance(hand, dict):
        return None
    return _firma_consejo(advice, {"hand": hand})


def _corregir_consejo_al_envio(table_id, advice, decision,
                               foto=None):
    """Puerta de legalidad AL ENVÍO (ronda 8, 2026-12-06;
    candidato E-3 de la resistencia final 2).

    Todo lo anterior juzga el consejo contra el estado del
    CÁLCULO (el recorte de ``advice()`` y su re-recorte contra
    la foto fresca de ese instante) o contra la FIRMA material
    (que no cubre los límites legales completos: el tope
    efectivo depende de los stacks y apuestas de calle de los
    rivales, que la firma no firma). Entre el cálculo y este
    envío el estado pudo moverse por un camino que la firma no
    ve — un resync de solo-stacks que encoge lo que un rival
    puede igualar, el post del rival que aterriza tras el
    cálculo — y el consejo salía ILEGAL contra el estado
    vigente: subidas sobre el máximo pot-limit del spot o bajo
    el mínimo, y CHECK con algo por igualar, que el propio
    receptor rechazaba SUBIDA_ILEGAL o la APK no podía
    ejecutar (resistencia final 2, cash intento 4: 14 consejos
    ilegales y SUBIDA_ILEGAL ×20 pese al piso de la ronda 6).

    Esta puerta es la ÚLTIMA antes del socket y juzga contra
    los límites legales del estado VIVO (la foto leída al
    enviar, la misma fuente de las demás guardas): un CHECK
    con algo por igualar sale CALL por el importe vigente; un
    CALL sale con el ``call_amount`` vigente (y con 0 por
    igualar sale CHECK); una subida se re-recorta con
    ``clip_raise_to_legal`` contra los límites vivos. No
    debilita ninguna guarda: lo que no se puede juzgar (sin
    foto viva, sin fila del héroe, sin límites en la foto)
    sale como venía, y el modo pozo o fold no se toca (su
    precio es el de su formato, no el de los límites de la
    sesión). Si corrige, el ``display_amount`` se descarta
    para que el mensaje se recalcule del factor con el monto
    nuevo."""
    if table_id is None or not isinstance(decision, dict):
        return decision
    if not isinstance(advice, dict) \
            or advice.get("hand_kind") == "pozo_fold":
        return decision
    seat = advice.get("seat")
    if seat is None:
        return decision
    if foto is None:
        foto = _foto_viva_envio(table_id)
    if not foto:
        return decision
    hand = foto.get("hand")
    if not isinstance(hand, dict) or not hand.get("hand_active"):
        return decision
    row = None
    for r in hand.get("seats") or []:
        if isinstance(r, dict) and r.get("seat") == seat:
            row = r
            break
    if row is None:
        return decision
    limits = row.get("limits")
    if not isinstance(limits, dict) or not limits:
        return decision
    action = str(decision.get("action") or "").upper()
    amount = float(decision.get("amount") or 0.0)
    to_call = float(limits.get("to_call") or 0.0)
    call_amount = float(limits.get("call_amount") or 0.0)
    nueva = None
    motivo = None
    if action == "CHECK" and to_call > 0:
        nueva = ("CALL", call_amount)
        motivo = (f"CHECK con {to_call:.2f} por igualar en el "
                  f"estado vigente: sale CALL")
    elif action == "CALL" and to_call <= 0:
        nueva = ("CHECK", 0.0)
        motivo = ("CALL sin nada por igualar en el estado "
                  "vigente: sale CHECK")
    elif action == "CALL" \
            and round(amount, 2) != round(call_amount, 2):
        nueva = ("CALL", call_amount)
        motivo = (f"CALL con monto {amount:.2f} distinto del "
                  f"vigente {call_amount:.2f}: se corrige")
    elif action in ("RAISE", "BET"):
        street_bet = float(row.get("street_bet") or 0.0)
        try:
            a2, m2, nota = clip_raise_to_legal(
                action, amount, limits=limits,
                street_bet=street_bet)
        except Exception:
            return decision
        if a2 != action or round(float(m2), 2) != round(amount, 2):
            nueva = (a2, float(m2))
            motivo = ("re-recorte al envío contra los límites "
                      f"vivos: {nota}")
    if nueva is None:
        return decision
    corregida = dict(decision)
    corregida["action"] = nueva[0]
    corregida["amount"] = nueva[1]
    corregida.pop("display_amount", None)
    print(f"CC: consejo {action} {amount} mesa {table_id} "
          f"asiento {seat} CORREGIDO al envío -> "
          f"{nueva[0]} {nueva[1]} ({motivo})", flush=True)
    return corregida
    if not foto:
        return None
    hand = foto.get("hand")
    if not isinstance(hand, dict):
        return None
    return _firma_consejo(advice, {"hand": hand})


def _marcar_resync(table_id, causa, device_key=None, hand_id=None):
    """Hallazgo C (diagnóstico CC fase 1): una acción rechazada
    (p. ej. SUBIDA_ILEGAL) dejaba la mano sin consejos EN
    SILENCIO — el cerebro no se reponía dentro de la mano y
    nada lo anunciaba. Ahora la mesa queda marcada para
    re-sincronización (la procesa el vigilante) y el hecho se
    registra al momento con la mesa y la causa."""
    if table_id is None:
        return
    try:
        clave = int(table_id)
    except (TypeError, ValueError):
        return
    with _ENVIO_LOCK:
        _RESYNC_PENDIENTE[clave] = (_FEED, {
            "causa": causa, "device": device_key,
            "cuando": time.monotonic(), "hand_id": hand_id})
    print(f"RESYNC mesa {clave}: marcada para "
          f"re-sincronización — acción rechazada ({causa})"
          + (f" en la mano {hand_id}" if hand_id else "")
          + "; el vigilante pedirá el snapshot de la mesa.",
          flush=True)


def _notar_resultado_evento(table_id, event, status, payload,
                            device_key=None):
    """Punto de paso común de los DOS caminos de eventos (la
    ingesta CC y el POST /api/feed/event) tras aplicar un
    evento: anota la foto para el envío y aplica el hallazgo C.

    - La foto del payload alimenta ``_FOTO_ENVIO`` (la guarda
      contra el consejo rancio no cuesta lecturas extra).
    - Una ACCIÓN rechazada (status != 200: el receptor la
      devolvió con código, p. ej. SUBIDA_ILEGAL) marca la mesa
      para resync con su causa.
    - Un snapshot o un hand_start aplicados limpian la marca:
      el estado fresco ya llegó por el camino normal. Y
      renuevan el registro de envíos de la mesa: tras una
      re-sincronización (o en una mano nueva) el consejo debe
      salir AUNQUE el estado se vea idéntico al de antes del
      atasco — es el caso de la mano atorada que se destraba:
      mismos stacks, mismo spot, pero el héroe necesita su
      consejo OTRA vez."""
    if table_id is None or not isinstance(event, dict):
        return
    if isinstance(payload, dict):
        _anotar_foto_envio(table_id, payload.get("state"))
    if status == 200:
        if event.get("type") in ("snapshot", "hand_start"):
            try:
                clave = int(table_id)
            except (TypeError, ValueError):
                clave = None
            if clave is not None:
                with _ENVIO_LOCK:
                    _RESYNC_PENDIENTE.pop(clave, None)
                    for k in [k for k in _CONSEJOS_ENVIADOS
                              if k[0] == clave]:
                        _CONSEJOS_ENVIADOS.pop(k, None)
        return
    if event.get("type") == "action":
        error = {}
        if isinstance(payload, dict):
            error = payload.get("error") or {}
        _marcar_resync(
            table_id,
            error.get("code") or f"status {status}",
            device_key=device_key,
            hand_id=event.get("hand_id"))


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
    to_send_extra = []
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
            if status == 200 and table_id is not None:
                # A-115 (ronda 5): la identidad efectiva de esta
                # pantalla queda registrada SOLO si el evento se
                # aplicó — es la memoria de la migración de
                # flujo (ver _resolver_evento).
                efectivo = event.get("source_screen")
                if isinstance(efectivo, str) and efectivo:
                    _PANTALLA_EFECTIVA[(int(table_id),
                                         device_key)] = efectivo
            # Hallazgo C + foto del envío: una acción rechazada
            # marca la mesa para resync (no más manos mudas en
            # silencio) y la foto del payload alimenta la guarda
            # contra el consejo rancio.
            if table_id is not None:
                _notar_resultado_evento(table_id, event, status,
                                        payload,
                                        device_key=device_key)
            if _PANEL is not None and table_id is not None \
                    and status == 200:
                # Falla 4 (parte segura): el sync de panel se
                # hace UNA vez por evento — el par de ANTES de
                # aplicar, que es el que hace que el consejo de
                # ESTE evento ya salga con el modelo recién
                # asignado. El segundo par (después de aplicar)
                # repetía las mismas lecturas SQLite bajo _LOCK
                # y solo adelantaba lo que el siguiente evento
                # sincroniza igual antes de aconsejar; fuera.
                if event.get("type") == "hand_end" \
                        and payload.get("applied"):
                    _panel_attribute(table_id)
                screen = _panel_screen_of({}, event, table_id)
                payload = _panel_block_advice(payload, table_id, screen)
                to_send = (table_id, screen, payload.get("advice"),
                           _firma_consejo(payload.get("advice"),
                                          payload.get("state")))
                # Integración de las correcciones (2026-12-05): el
                # refresco de la unión (rama del camino del consejo)
                # calcula en ESTE payload los consejos de las OTRAS
                # pantallas cuyo turno abrió la aplicación canónica
                # (``advice_streams``) — pero el envío CC solo
                # reenviaba ``advice`` (el de la pantalla firmante) y
                # esos consejos nunca salían por el socket: el
                # cerebro los tenía «disponibles» (lo vio el
                # vigilante por pantalla: «consejo disponible pero
                # sin enviar a esta pantalla desde hace nunca») y la
                # pantalla dueña del turno se quedaba muda hasta
                # actuar por su cuenta. Aquí se encola UN envío por
                # pantalla de ``advice_streams``, con su firma: el
                # anti-duplicado y la muerte del consejo rancio de
                # _cc_send_advice se aplican igual, por pantalla.
                streams = payload.get("advice_streams") or {}
                if isinstance(streams, dict):
                    for otra_screen, otro_advice in streams.items():
                        if otro_advice is None or \
                                not otro_advice.get("available"):
                            continue
                        to_send_extra.append(
                            (table_id, str(otra_screen), otro_advice,
                             _firma_consejo(otro_advice,
                                            payload.get("state"))))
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
        for extra_send in to_send_extra:
            _pending_advice().append(extra_send)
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
# traductor), sin reiniciar el servicio.
#
# Corrección de la falla 7 (diagnóstico CC fase 2, 2026-12-04):
# el vigilante original solo corría en el finally de
# _cc_ingest_packet — si el tráfico se detenía, el vigilante
# también — y su sello era POR MESA: el consejo enviado a la
# pantalla A tapaba el silencio de B y C, y en toda la fase 2
# no dejó ni una línea con una pantalla >25 s sin consejo.
# Ahora:
#  - corre en su PROPIO HILO temporizador (arranca con el
#    puente CC en _start_cc), llegue o no tráfico; la llamada
#    desde la ingesta queda como respaldo con su throttle;
#  - los sellos son POR PANTALLA (letra y dispositivo, en
#    _ULTIMO_CONSEJO_PANTALLA): cada pantalla se juzga por SU
#    último consejo, y si ya recibió exactamente el consejo
#    hoy disponible (su firma está en _CONSEJOS_ENVIADOS) no
#    está atorada — está esperando al jugador;
#  - el diagnóstico y el intento de resync son POR PANTALLA
#    afectada: aunque el resync del traductor no pueda
#    reemitir con la mano activa, la línea queda registrada
#    con la pantalla, su dispositivo y desde cuándo;
#  - si el atorón es el candado de turno (un spot registrado
#    que nunca cuajó en esa pantalla, con el héroe aún por
#    actuar en el mismo spot), aplica el DESTRABE acotado
#    del 2026-12-23: quita solo esa llave del registro y
#    re-emite una única vez por la puerta normal de envío,
#    sin snapshot ni resync (ver _destrabe_turno_atorado);
#  - procesa además las marcas de resync del hallazgo C
#    (mesas cuya acción fue rechazada).
# El sello histórico por mesa (_ULTIMO_CONSEJO) se mantiene y
# solo se usa de respaldo cuando la pantalla no se puede
# identificar (sin asignación en el panel).
_VIGILANTE_UMBRAL_S = 25.0
_VIGILANTE_CADA_S = 15.0
_ULTIMO_CONSEJO: dict = {}
_ULTIMA_VIGILANCIA = 0.0
_VIGILANTE_LOCK = threading.Lock()
_VIGILANTE_HILO = None
_VIGILANTE_HILO_LOCK = threading.Lock()


def _vigilante_loop():
    """El temporizador del vigilante: despierta cada
    _VIGILANTE_CADA_S y revisa, haya o no haya tráfico. El
    bucle vive mientras este hilo sea EL hilo registrado en
    _VIGILANTE_HILO (ponerlo a None lo retira en su siguiente
    despertar)."""
    yo = threading.current_thread()
    while _VIGILANTE_HILO is yo:
        time.sleep(_VIGILANTE_CADA_S)
        if _VIGILANTE_HILO is not yo:
            break
        try:
            _vigilante(force=True)
        except Exception:
            pass


def _vigilante_asegurar_hilo():
    """Arranca el hilo del vigilante si no está corriendo
    (idempotente). Lo llama _start_cc: en producción el
    vigilante vive con el puente, no con el tráfico."""
    global _VIGILANTE_HILO
    hilo = _VIGILANTE_HILO
    if hilo is not None and hilo.is_alive():
        return hilo
    with _VIGILANTE_HILO_LOCK:
        hilo = _VIGILANTE_HILO
        if hilo is not None and hilo.is_alive():
            return hilo
        hilo = threading.Thread(target=_vigilante_loop,
                                name="vigilante-consejo",
                                daemon=True)
        # Se registra ANTES de arrancar: el bucle vive solo
        # mientras sea el hilo registrado, y si arrancara
        # antes de la asignación se vería huérfano y moriría.
        _VIGILANTE_HILO = hilo
        hilo.start()
        return hilo


# ---------------------------------------------------------------------
# Empuje de consejos sin evento (integración de las correcciones,
# 2026-12-05). Quedaba un hueco entre las dos ramas: cuando un
# slot de la unión se resuelve por VENCIMIENTO (votó una sola
# pantalla de tres; el voto mayoritario nunca llegó), la
# aplicación canónica la hace el hilo barredor del hub y NO hay
# payload de evento que transporte el consejo — el héroe se
# quedaba esperando un evento que solo él podía provocar
# actuando (batería Fase 2, escenario v2_voto_solitario: el
# turno del flop no recibió consejo). El vigilante detectaba el
# hueco a los 25 s, pero detectar no es entregar.
#
# Este empuje corre en su propio hilo cada _EMPUJE_CADA_S y hace
# lo que el camino de eventos hace cuando puede: por cada
# pantalla con mano activa, si el cerebro tiene consejo
# disponible para SU héroe y esta pantalla aún no recibió ESE
# consejo (su firma no está en _CONSEJOS_ENVIADOS), lo envía
# con _cc_send_advice — que reaplica el anti-duplicado y la
# muerte del consejo rancio. Con la caché de la falla 4a, pedir
# el consejo de un estado sin cambios no repaga el Monte Carlo.
# ---------------------------------------------------------------------

_EMPUJE_CADA_S = 2.0
_EMPUJE_HILO = None
_EMPUJE_HILO_LOCK = threading.Lock()


def _consejo_respaldo(table_id, seat, motivo):
    """La acción de respaldo de un turno que el cerebro no
    pudo decidir (regla de oro del Ingeniero, 2026-12-08:
    NUNCA un turno sin decisión). Solo se construye si la
    FOTO VIVA confirma que es el turno de este asiento y que
    sigue en la mano con fichas: CHECK si no hay nada que
    igualar; FOLD si lo hay. Si la foto no confirma el turno,
    no sale nada — el respaldo no inventa turnos. Ruidoso
    siempre: un respaldo es un síntoma, no un consejo."""
    photo = _photo(table_id)
    hand = (photo or {}).get("hand")
    if not isinstance(hand, dict) or not hand.get("hand_active"):
        return None
    if hand.get("turn_seat") != seat:
        return None
    row = None
    for s in hand.get("seats") or []:
        if isinstance(s, dict) and s.get("seat") == seat:
            row = s
            break
    if row is None or row.get("folded"):
        return None
    if float(row.get("stack") or 0) <= 0:
        return None
    to_call = float(row.get("to_call") or 0)
    action = "CHECK" if to_call <= 0 else "FOLD"
    print(f"RESPALDO mesa {table_id} asiento {seat}: el "
          f"cerebro no dio consejo ({motivo}); sale {action} "
          f"de respaldo para no dejar el turno mudo",
          flush=True)
    return {"available": True, "seat": seat,
            "street": hand.get("street"),
            "respaldo": True, "motivo_respaldo": motivo,
            "decision": {"action": action, "amount": 0.0}}


def _empuje_consejos_pendientes():
    """Envía los consejos disponibles que ningún evento
    transportó. Nunca lanza: un fallo aquí no debe tumbar la
    ingesta ni el vigilante."""
    if _FEED is None or _PANEL is None or _CC is None:
        return
    try:
        pares = list(_CC_TRANSLATORS.items())
    except Exception:
        return
    ahora = time.monotonic()
    for device_key, tr in pares:
        if tr is None:
            continue
        try:
            if not getattr(tr, "hand_active", False):
                continue
            table_raw = getattr(tr, "table", None)
            if table_raw is None:
                continue
            table_id = int(table_raw)
            asign = _PANEL.assignment_for_device_on(
                str(device_key), table_id)
            letra = asign.get("letra") if asign else None
            if letra is None:
                continue
            letra = str(letra)
            seat = _screen_seats(table_id).get(letra)
            if seat is None:
                continue
            # Si esta pantalla recibió consejo hace menos de un
            # ciclo, no se paga ni la consulta.
            with _ENVIO_LOCK:
                ultimo = _valor_vigente(
                    _ULTIMO_CONSEJO_PANTALLA, (table_id, letra))
                if ultimo is None:
                    ultimo = _valor_vigente(
                        _ULTIMO_CONSEJO_PANTALLA,
                        (table_id, str(device_key)))
            if ultimo is not None \
                    and ahora - ultimo < _EMPUJE_CADA_S:
                continue
            motivo_respaldo = None
            try:
                consejo = _FEED.advice(table_id,
                                        hero_seat=int(seat))
            except Exception as exc:
                # Ni siquiera la excepción deja el turno mudo
                # (vivo 2026-12-08 19:39:57 UTC: advice() lanzó
                # InvalidCardError y el turno murió sin una
                # sola acción): se cae al respaldo de abajo.
                consejo = None
                motivo_respaldo = (
                    f"advice() lanzó {type(exc).__name__}: {exc}")
            if not consejo or not consejo.get("available"):
                # Respaldo (regla de oro, 2026-12-08): si la
                # foto viva confirma que es el turno de ESTE
                # héroe, el turno no se queda mudo — sale la
                # acción legal de respaldo por la puerta normal
                # de envío (que aplica el anti-duplicado por
                # turno: un solo respaldo por spot). Sin
                # confirmación de turno, no sale nada.
                if motivo_respaldo is None:
                    motivo_respaldo = (
                        (consejo or {}).get("note")
                        or "sin consejo")
                # Ráfaga residual (2026-12-24): si el spot de
                # este turno ya tiene su decisión, ni siquiera
                # se construye el respaldo — construirlo en
                # cada ciclo dejaba su línea RESPALDO y la
                # puerta lo frenaba con la de candado, en
                # ráfaga, sobre un turno ya decidido. La sonda
                # lleva solo asiento (la calle la pone la foto
                # en _clave_turno, como en la puerta).
                if _spot_ya_decidido(
                        table_id, letra,
                        {"seat": int(seat), "street": None}):
                    continue
                respaldo = _consejo_respaldo(
                    table_id, int(seat), motivo_respaldo)
                if respaldo is None:
                    continue
                _anotar_foto_envio(table_id, _photo(table_id))
                _cc_send_advice(table_id, letra, respaldo,
                                firma=None)
                continue
            photo = _photo(table_id)
            firma = _firma_consejo(consejo, photo)
            if firma is None:
                continue
            with _ENVIO_LOCK:
                ya = _valor_vigente(_CONSEJOS_ENVIADOS,
                                     (table_id, letra))
            if ya == firma:
                continue
            # Ráfaga residual del candado (2026-12-24, mesa
            # 32, manos 1470/1471/1476): la firma parpadea con
            # la re-fusión de la unión (largo del log, bote)
            # sin que el SPOT cambie, y este empuje — cada 2 s
            # — reintentaba el envío del spot ya decidido
            # hasta que el héroe actuaba: 8–10 intentos por
            # spot, cada uno frenado por la puerta con su
            # línea «un turno, una decisión». El spot manda,
            # como en el candado: si ya tiene su decisión, el
            # trabajo del empuje en este turno ya está hecho.
            if _spot_ya_decidido(table_id, letra, consejo):
                continue
            # La foto del empuje ES el estado vigente: se anota
            # antes de enviar para que la validación de la firma
            # al enviar (ronda 2, 2026-12-05) juzgue contra ella
            # y no contra la foto del último EVENTO — un slot
            # resuelto por el barredor no deja evento y la foto
            # vieja bloquearía este consejo fresco para siempre.
            _anotar_foto_envio(table_id, photo)
            _cc_send_advice(table_id, letra, consejo, firma=firma)
        except Exception:
            continue


def _empuje_loop():
    """Temporizador del empuje: despierta cada _EMPUJE_CADA_S,
    llegue o no tráfico. Vive mientras sea el hilo registrado
    en _EMPUJE_HILO."""
    yo = threading.current_thread()
    while _EMPUJE_HILO is yo:
        time.sleep(_EMPUJE_CADA_S)
        if _EMPUJE_HILO is not yo:
            break
        try:
            _empuje_consejos_pendientes()
        except Exception:
            pass


def _empuje_asegurar_hilo():
    """Arranca el hilo del empuje si no está corriendo
    (idempotente). Lo llama _start_cc: el empuje vive con el
    puente, no con el tráfico."""
    global _EMPUJE_HILO
    hilo = _EMPUJE_HILO
    if hilo is not None and hilo.is_alive():
        return hilo
    with _EMPUJE_HILO_LOCK:
        hilo = _EMPUJE_HILO
        if hilo is not None and hilo.is_alive():
            return hilo
        hilo = threading.Thread(target=_empuje_loop,
                                name="empuje-consejo",
                                daemon=True)
        _EMPUJE_HILO = hilo
        hilo.start()
        return hilo


def _procesar_resync_pendientes(por_mesa, ahora):
    """Intenta la re-sincronización de las mesas marcadas por
    el hallazgo C (acción rechazada) y deja el resultado por
    mesa en el log. La marca se limpia solo si el resync se
    hizo o si un snapshot/hand_start posterior ya la limpió
    (ver _notar_resultado_evento); si el traductor no puede
    reemitir con la mano activa, la marca queda y el intento
    se repite en la siguiente pasada — con su línea en el log,
    nunca en silencio.

    Solo se procesan las marcas con al menos
    _VIGILANTE_UMBRAL_S de edad: la mano recién marcada tiene
    su oportunidad de curarse sola con el siguiente evento
    (el snapshot que la propia captura reemite), y el intento
    del vigilante es para la que nadie curó — la atorada de
    verdad, con el mismo umbral que define «atorada»."""
    with _ENVIO_LOCK:
        marcas = {}
        for tid, entrada in list(_RESYNC_PENDIENTE.items()):
            hub, marca = entrada
            if hub is _FEED:
                marcas[tid] = marca
            else:
                # Marca de un mundo anterior: se descarta.
                _RESYNC_PENDIENTE.pop(tid, None)
    for table_id, marca in marcas.items():
        if ahora - (marca.get("cuando") or ahora) \
                < _VIGILANTE_UMBRAL_S:
            continue
        tr = por_mesa.get(int(table_id))
        if tr is None:
            continue
        # El consejo enviado fue RECHAZADO por la mesa: no
        # cuajó, el turno sigue abierto y la re-sincronización
        # reemite el estado — los spots registrados de esta
        # mesa se descartan ANTES de reemitir, para que la
        # decisión fresca pueda salir (es el ÚNICO borrado del
        # registro de turnos: un snapshot ordinario no lo toca,
        # que era el agujero de la mano 921).
        _limpiar_turnos_mesa(table_id)
        resync = False
        try:
            resync = bool(tr._resync_snapshot())
        except Exception:
            resync = False
        try:
            resync = bool(tr._ensure_snapshot(force=True)) or resync
        except Exception:
            pass
        print(f"RESYNC mesa {table_id}: intento de "
              f"re-sincronización por acción rechazada "
              f"({marca.get('causa')}): "
              f"{'hecho' if resync else 'no (mano activa)'}",
              flush=True)
        if resync:
            with _ENVIO_LOCK:
                _RESYNC_PENDIENTE.pop(int(table_id), None)


def _vigilante(force=False):
    """Revisa las pantallas con mano activa: consejo disponible
    para SU héroe pero sin enviar a ESA pantalla en
    _VIGILANTE_UMBRAL_S. Registra el diagnóstico por pantalla
    y dispara una re-sincronización por pantalla atorada.
    Devuelve la lista de pantallas atoradas (para /salud y
    tests). Nunca lanza: un fallo aquí no debe tumbar la
    ingesta."""
    global _ULTIMA_VIGILANCIA
    ahora = time.monotonic()
    with _VIGILANTE_LOCK:
        if not force \
                and ahora - _ULTIMA_VIGILANCIA < _VIGILANTE_CADA_S:
            return []
        _ULTIMA_VIGILANCIA = ahora
    if _FEED is None:
        return []
    atoradas = []
    # Pantallas con mano activa (el traductor de cada
    # dispositivo sabe su mesa y si hay mano).
    try:
        pares = list(_CC_TRANSLATORS.items())
    except Exception:
        return []
    por_mesa = {}
    for device_key, tr in pares:
        try:
            if tr is not None and getattr(tr, "hand_active", False) \
                    and getattr(tr, "table", None) is not None:
                por_mesa.setdefault(int(tr.table), tr)
        except Exception:
            continue
    # Las marcas de resync las procesa el hilo temporizador
    # (force=True): la pasada de respaldo que corre en el
    # finally de la ingesta no debe meter re-sincronizaciones
    # en mitad del tráfico que está aplicando.
    if force:
        _procesar_resync_pendientes(por_mesa, ahora)
    for device_key, tr in pares:
        if tr is None:
            continue
        try:
            if not getattr(tr, "hand_active", False):
                continue
            table_raw = getattr(tr, "table", None)
            if table_raw is None:
                continue
            table_id = int(table_raw)
        except Exception:
            continue
        # La pantalla (letra) y el asiento de ESTE dispositivo
        # en ESTA mesa, si el panel los sabe.
        letra = None
        seat = None
        if _PANEL is not None:
            try:
                asign = _PANEL.assignment_for_device_on(
                    str(device_key), table_id)
            except Exception:
                asign = None
            if asign is not None:
                letra = asign.get("letra")
        if letra is not None:
            try:
                seat = _screen_seats(table_id).get(str(letra))
            except Exception:
                seat = None
        # El sello de ESTA pantalla (falla 7): si recibió
        # consejo hace poco, no hay nada que revisar (y no se
        # paga el cálculo del consejo). El sello de la mesa
        # solo vale de respaldo cuando la pantalla no se puede
        # identificar — con sellos por pantalla, el consejo a A
        # ya no tapa el silencio de B y C.
        with _ENVIO_LOCK:
            sellos = [
                _valor_vigente(_ULTIMO_CONSEJO_PANTALLA,
                               (table_id, str(k)))
                for k in (letra, device_key) if k is not None]
        sellos = [s for s in sellos if s is not None]
        if sellos:
            ultimo = max(sellos)
        elif letra is None:
            ultimo = _ULTIMO_CONSEJO.get(table_id)
        else:
            ultimo = None
        if ultimo is not None \
                and ahora - ultimo < _VIGILANTE_UMBRAL_S:
            continue
        try:
            if seat is not None:
                consejo = _FEED.advice(table_id,
                                        hero_seat=int(seat))
            else:
                consejo = _FEED.advice(table_id)
        except Exception:
            continue
        if not consejo.get("available"):
            continue
        # Si ESTA pantalla ya recibió exactamente el consejo
        # hoy disponible (misma firma), no está atorada: el
        # consejo llegó y está esperando al jugador.
        try:
            firma = _firma_consejo(consejo, _photo(table_id))
        except Exception:
            firma = None
        if firma is not None:
            with _ENVIO_LOCK:
                ya = [_valor_vigente(_CONSEJOS_ENVIADOS,
                                      (table_id, str(k)))
                      for k in (letra, device_key) if k is not None]
            if firma in ya:
                continue
        hace = (ahora - ultimo) if ultimo is not None else None
        # Destrabe acotado del candado de turno (2026-12-23,
        # mano …636 de mesa 27): si el atorón es un spot
        # registrado que nunca cuajó en ESTA pantalla y el
        # héroe sigue por actuar en ese mismo spot, se quita
        # SOLO esa llave del registro y se re-emite UNA vez
        # por la puerta normal de envío — sin snapshot ni
        # resync, que con la mano activa devuelven falso a
        # propósito y dejaban el turno morir por tiempo. El
        # tope es duro: una re-emisión por llave por mano.
        destrabe = None
        if letra is not None:
            try:
                destrabe = _destrabe_turno_atorado(
                    table_id, str(letra), consejo, seat=seat)
            except Exception:
                destrabe = None
        reemitido = False
        if destrabe is not None and firma is not None:
            try:
                _anotar_foto_envio(table_id, _photo(table_id))
                _cc_send_advice(table_id, str(letra), consejo,
                                firma=firma)
                reemitido = True
            except Exception:
                reemitido = False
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
        print(f"VIGILANTE mesa {table_id} ATORADA: pantalla "
              f"{letra or device_key} (dispositivo {device_key}) "
              f"con consejo disponible ({decision.get('action')}) "
              f"pero sin enviar a esta pantalla desde hace "
              f"{('%.0f s' % hace) if hace is not None else 'nunca'}; "
              f"nota: {consejo.get('note') or ''}; destrabe: "
              f"{'sí, re-emisión única del spot' if reemitido else 'sí, spot liberado' if destrabe is not None else 'no'}; "
              f"resync: "
              f"{'sí' if resync else 'no (mano activa)'}",
              flush=True)
        atoradas.append({
            "table_id": table_id,
            "hace_s": hace,
            "note": consejo.get("note"),
            "resync": resync,
            "destrabe": destrabe is not None,
            "reemitido": reemitido,
            "screen": letra,
            "device": str(device_key),
            "seat": seat,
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
                try:
                    asign = _PANEL.assign(
                        table_id, int(body.get("user_id") or 0),
                        str(body.get("letra") or ""),
                        body.get("modelo"),
                        variant=table["variant"])
                except sqlite3.Error as exc:
                    # A-116 (ronda 5): la asignación NUNCA debe
                    # dejar la petición sin respuesta — un error
                    # de base inesperado se devuelve como JSON
                    # 500, no como conexión cortada.
                    self._send_json(
                        500, {"error": "Error de base al asignar: "
                                       "%s" % exc})
                    return
                # Sin sincronización inmediata de marchas (2026-12-04,
                # cambio de modelo en el panel): _PANEL.assign ya deja
                # el modelo guardado, y el camino de eventos aplica
                # la marcha ( _panel_apply_pending_models +
                # _panel_sync_gears) una vez por evento, ANTES de
                # aplicarlo, así que el modelo nuevo entra en el
                # siguiente evento/consejo sin tocar nada aquí. La sincronización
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
                # Hallazgo C + foto del envío (ver
                # _notar_resultado_evento): acción rechazada
                # -> la mesa queda marcada para resync.
                if table_id is not None:
                    _notar_resultado_evento(table_id, body,
                                            status, payload)
                if _PANEL is not None and table_id is not None \
                        and status == 200:
                    # Falla 4 (parte segura): UNA sola
                    # sincronización de panel por evento — la de
                    # ANTES de aplicar (la que hace que el
                    # consejo de este evento salga con el modelo
                    # asignado). El segundo par repetía las
                    # lecturas SQLite bajo _LOCK tras aplicar;
                    # lo que adelantaba lo sincroniza el
                    # siguiente evento antes de aconsejar.
                    if body.get("type") == "hand_end" \
                            and payload.get("applied"):
                        _panel_attribute(table_id)
                    screen = _panel_screen_of(
                        self.headers, body, table_id)
                    payload = _panel_block_advice(
                        payload, table_id, screen)
                    to_send = (table_id, screen,
                               payload.get("advice"),
                               _firma_consejo(payload.get("advice"),
                                              payload.get("state")))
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
