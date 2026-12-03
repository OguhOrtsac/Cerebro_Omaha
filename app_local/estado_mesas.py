"""PERSISTENCIA DEL ESTADO DE MESA — el cerebro recuerda sus mesas
entre reinicios.

HOY el estado de las mesas vive solo en memoria (CcTranslator por
pantalla): cuando el servicio se reinicia — despliegue, o el
reinicio sin explicar del 2026-12-03 06:49:31 UTC — el cerebro
pierde las mesas aprendidas, la primera mano tras el reinicio se
retiene (falta variante/roomid) y la mesa se puede atorar (ciclo
documentado en MEMORY.md: snapshot retenido -> posteos perdidos ->
turnos desfasados -> bote 0 -> MANO_ACTIVA para siempre).

Este módulo guarda ese estado en disco (un JSON versionado,
``data/estado_mesas.json``, una entrada por pantalla) y lo restaura
al arrancar. El estado guardado es SOLO una pista: la mesa se
confirma con tráfico EN VIVO (el gameid de la próxima mano debe
coincidir con el roomid guardado); sin esa corroboración, el estado
se descarta y se sigue el camino actual (snapshot por indicios).
La mano activa guardada NUNCA se restaura como mano en curso: se
anota como diagnóstico y la mano se reabre con el próximo
DealerInfoRSP.

Reglas duras (como el resto de la ingesta):

  1. Nunca se inventan datos: un estado corrupto, incompleto o
     viejo se ignora y se sigue como si no hubiera archivo.
  2. La persistencia nunca tumba la ingesta: cualquier fallo de
     disco se registra y se sigue sin guardar (el camino en
     memoria no cambia).
  3. El archivo es compartido por todas las pantallas (una
     entrada por device_id): quien escribe asume que el
     servidor serializa la ingesta (el _LOCK de feed_server.py),
     como ya hace con el resto del estado.
  4. Sin cartas ni manos: el archivo guarda mesa (roomid,
     variante, ciegas), roster (asiento/uid/nombre/fichas),
     héroe y letra. La mano activa guardada es solo su hand_id,
     para diagnóstico.

Solo librería estándar.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

#: Versión del formato del archivo. Un archivo con otra versión se
#: ignora entero (nunca se migra a ciegas: la mesa se re-aprende).
ESTADO_VERSION = 1

#: Antigüedad máxima de un estado guardado para que valga (30 min):
#: un reinicio en mitad de sesión se retoma en segundos; más allá,
#: la mesa probablemente cambió (otro día, otra mesa) y el estado
#: se descarta. También es el plazo sin tráfico tras el cual un
#: estado restaurado pendiente se descarta (ver
#: CcTranslator._descartar_restaurado_vencido).
ESTADO_TTL_S = 30 * 60

#: Holgura de reloj al validar guardado_en (el archivo lo escribió
#: esta misma máquina; un futuro mayor es un reloj tocado).
ESTADO_RELOJ_HOLGURA_S = 60

#: Escritura como mucho cada N segundos si hay cambios pendientes
#: (el guardado forzado de snapshot/hand_start/hand_end no espera).
ESTADO_ESCRITURA_MIN_S = 5

#: Nombre del archivo bajo data/ (feed_server.py lo une con DATA_DIR).
ESTADO_ARCHIVO = "estado_mesas.json"

#: Variantes del contrato que pueden guardarse (las de feed_core).
VARIANTES = ("PLO5", "PLO6", "PLO5_DB", "PLO6_DB", "HOLDEM")

#: Asientos del contrato (1..9: 5..7 en Omaha, hasta 9 en Hold'em).
_ASIENTOS_MIN = 1
_ASIENTOS_MAX = 9


def _ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(texto):
    """Un ISO 8601 a datetime con zona (UTC si viene sin zona), o
    None si no se puede leer."""
    if not isinstance(texto, str) or not texto.strip():
        return None
    try:
        momento = datetime.fromisoformat(texto.strip())
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento


def _es_int(valor) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool)


def validar_estado(entrada, *, ahora=None):
    """Valida UNA entrada de dispositivo (lo guardado para una
    pantalla) y devuelve una copia limpia con solo las claves
    conocidas, o None si falta algo, algo no encaja o el estado
    es más viejo que ESTADO_TTL_S.

    No se inventa nada: un estado a medias se descarta entero
    (la mesa se re-aprende por indicios, como sin archivo)."""
    if not isinstance(entrada, dict):
        return None
    if entrada.get("version") != ESTADO_VERSION:
        return None
    guardado_en = _parse_iso(entrada.get("guardado_en"))
    if guardado_en is None:
        return None
    referencia = ahora or datetime.now(timezone.utc)
    if referencia.tzinfo is None:
        referencia = referencia.replace(tzinfo=timezone.utc)
    antiguedad = (referencia - guardado_en).total_seconds()
    if antiguedad < -ESTADO_RELOJ_HOLGURA_S \
            or antiguedad > ESTADO_TTL_S:
        return None
    roomid = entrada.get("roomid")
    if not _es_int(roomid) or roomid <= 0:
        return None
    variante = entrada.get("variante")
    if variante not in VARIANTES:
        return None
    game_mode = entrada.get("game_mode")
    if game_mode is not None and not (
            isinstance(game_mode, str) and game_mode.strip()
            or _es_int(game_mode)):
        return None
    sb = entrada.get("sb")
    bb = entrada.get("bb")
    if not _es_int(sb) or not _es_int(bb) \
            or sb <= 0 or sb >= bb:
        return None
    num_seats = entrada.get("num_seats")
    if num_seats is not None and (
            not _es_int(num_seats)
            or num_seats < 5 or num_seats > 9):
        return None
    hero_uid = entrada.get("hero_uid")
    if not _es_int(hero_uid) or hero_uid <= 0:
        return None
    hero_seat = entrada.get("hero_seat")
    if hero_seat is not None and (
            not _es_int(hero_seat)
            or hero_seat < _ASIENTOS_MIN
            or hero_seat > _ASIENTOS_MAX):
        return None
    letra = entrada.get("letra")
    if letra is not None and letra not in ("A", "B", "C"):
        return None
    table = entrada.get("table")
    if table is not None and (not _es_int(table) or table <= 0):
        return None
    table_key = entrada.get("table_key")
    if table_key is not None and not (
            _es_int(table_key) and table_key > 0
            or isinstance(table_key, str)
            and table_key.strip().isdigit()):
        return None
    descriptor = entrada.get("descriptor")
    if descriptor is not None:
        if not isinstance(descriptor, dict):
            return None
        if descriptor.get("variant") is not None \
                and descriptor.get("variant") != variante:
            return None
        boards = descriptor.get("boards")
        if boards is not None and boards not in (1, 2):
            return None
        formato = descriptor.get("format")
        if formato is not None and formato not in ("cash", "torneo"):
            return None
    asientos = entrada.get("asientos")
    if not isinstance(asientos, list) or not asientos:
        return None
    limpios = []
    heroes = 0
    for asiento in asientos:
        if not isinstance(asiento, dict):
            return None
        seatid = asiento.get("seatid")
        uid = asiento.get("uid")
        stack = asiento.get("stack")
        nombre = asiento.get("name")
        if not _es_int(seatid) or seatid < 0 or seatid > 8:
            return None
        if not _es_int(uid) or uid <= 0:
            return None
        if not _es_int(stack) or stack < 0:
            return None
        if nombre is not None and not isinstance(nombre, str):
            return None
        if uid == hero_uid:
            heroes += 1
        limpios.append({"seatid": seatid, "uid": uid,
                        "name": nombre, "stack": stack})
    if heroes != 1:
        # Sin el asiento del héroe, el estado no sirve para
        # reabrir la mesa (el snapshot por indicios lo exigiría).
        return None
    stacks = entrada.get("stacks")
    if stacks is not None:
        if not isinstance(stacks, dict):
            return None
        for clave, valor in stacks.items():
            try:
                asiento = int(clave)
            except (TypeError, ValueError):
                return None
            if asiento < _ASIENTOS_MIN or asiento > _ASIENTOS_MAX \
                    or not _es_int(valor) or valor < 0:
                return None
    mano = entrada.get("mano_activa_guardada")
    if mano is not None:
        if not isinstance(mano, dict) \
                or not isinstance(mano.get("hand_id"), str) \
                or not mano["hand_id"].strip():
            return None
    return {
        "version": ESTADO_VERSION,
        "guardado_en": entrada["guardado_en"],
        "roomid": roomid,
        "variante": variante,
        "game_mode": game_mode,
        "sb": sb,
        "bb": bb,
        "num_seats": num_seats,
        "hero_uid": hero_uid,
        "hero_seat": hero_seat,
        "letra": letra,
        "table": table,
        "table_key": table_key,
        "descriptor": (dict(descriptor)
                       if isinstance(descriptor, dict) else None),
        "asientos": limpios,
        "stacks": ({str(k): v for k, v in stacks.items()}
                   if isinstance(stacks, dict) else None),
        "mano_activa_guardada": (
            {"hand_id": mano["hand_id"]}
            if isinstance(mano, dict) else None),
    }


def _leer_archivo(ruta):
    """El JSON entero del archivo de estado, o None si no existe
    o no se puede leer (primera arranque: no hay archivo y no
    pasa nada)."""
    try:
        texto = Path(ruta).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        datos = json.loads(texto)
    except (ValueError, UnicodeDecodeError):
        print("estado_mesas: archivo corrupto (no es JSON): %s "
              "— se ignora" % ruta, flush=True)
        return None
    if not isinstance(datos, dict):
        print("estado_mesas: archivo corrupto (no es un objeto): "
              "%s — se ignora" % ruta, flush=True)
        return None
    return datos


def cargar_estado_dispositivo(ruta, device_id, *, ahora=None):
    """El estado guardado de UNA pantalla, validado, o None si no
    hay nada que valga (sin archivo, corrupto, viejo o incompleto:
    se sigue el camino actual, sin romper nada)."""
    datos = _leer_archivo(ruta)
    if datos is None:
        return None
    if datos.get("version") != ESTADO_VERSION:
        print("estado_mesas: versión %r en %s (se esperaba %s) "
              "— se ignora" % (datos.get("version"), ruta,
                               ESTADO_VERSION), flush=True)
        return None
    dispositivos = datos.get("dispositivos")
    if not isinstance(dispositivos, dict):
        print("estado_mesas: sin «dispositivos» en %s — se ignora"
              % ruta, flush=True)
        return None
    entrada = dispositivos.get(str(device_id))
    if entrada is None:
        return None
    limpio = validar_estado(entrada, ahora=ahora)
    if limpio is None:
        print("estado_mesas: estado de %s inválido o viejo en %s "
              "— se ignora" % (device_id, ruta), flush=True)
        return None
    return limpio


def guardar_estado_dispositivo(ruta, device_id, entrada) -> bool:
    """Guarda (o actualiza) la entrada de UNA pantalla en el
    archivo compartido, con escritura atómica (temporal +
    os.replace): un corte a mitad no deja el archivo a medias.
    Devuelve False si no se pudo guardar (se avisa y se sigue:
    la ingesta no depende del disco)."""
    limpio = validar_estado(entrada)
    if limpio is None:
        print("estado_mesas: no se guarda el estado de %s "
              "(inválido) — se sigue sin guardar" % device_id,
              flush=True)
        return False
    ruta = Path(ruta)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print("estado_mesas: no se puede crear %s: %s — se sigue "
              "sin guardar" % (ruta.parent, exc), flush=True)
        return False
    datos = _leer_archivo(ruta)
    if datos is None:
        datos = {"version": ESTADO_VERSION, "dispositivos": {}}
    if datos.get("version") != ESTADO_VERSION \
            or not isinstance(datos.get("dispositivos"), dict):
        # Archivo con otra versión o roto: se empieza de cero
        # (solo se pierde lo guardado, la mesa se re-aprende).
        datos = {"version": ESTADO_VERSION, "dispositivos": {}}
    datos["dispositivos"][str(device_id)] = limpio
    tmp = ruta.with_name(ruta.name + ".tmp")
    try:
        tmp.write_text(json.dumps(datos, ensure_ascii=False,
                                  indent=2),
                       encoding="utf-8")
        os.replace(tmp, ruta)
    except OSError as exc:
        print("estado_mesas: no se pudo escribir %s: %s — se "
              "sigue sin guardar" % (ruta, exc), flush=True)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


def resumen_estado(entrada):
    """Resumen sin datos sensibles para stats()/logs: solo mesa,
    variante y antigüedad (nunca nombres, uids ni cartas)."""
    if not isinstance(entrada, dict):
        return None
    return {"roomid": entrada.get("roomid"),
            "variante": entrada.get("variante"),
            "guardado_en": entrada.get("guardado_en"),
            "mano_activa_guardada": bool(
                entrada.get("mano_activa_guardada"))}
