"""Historial de bugs y parones del cerebro (pedido del Ingeniero,
2026-12-03): cada mano que se para y ya no continúa queda registrada
con mano, mesa, por qué se paró y si ya se arregló. Él irá diciendo
«en qué mano se trabó» y el historial dice por qué.

El archivo es ``data/historial_bugs.jsonl``: una línea JSON por
incidente, en UTC. Se abre en modo append en cada escritura y nunca
se trunca: sobrevive a reinicios y a despliegues (el despliegue solo
hace ``git pull`` + restart y ``data/`` no se toca; el archivo es
dato de ejecución, no va en git). El registro es secundario y NUNCA
puede romper la mano: cualquier error de E/S se traga en silencio.

Un reintento del mismo incidente (p. ej. el alimentador reenvía el
``hand_start`` bloqueado en cada mano nueva) NO duplica la línea:
es el mismo incidente mientras siga pendiente. El detalle completo
de cada reintento queda en ``data/feed_bitacora.jsonl``.

Formato de cada línea (ver ``docs/historial_bugs.md``)::

    {"ts_utc": "2026-12-03T06:41:36Z", "tipo": "ASIENTO_SIN_FICHAS",
     "detalle": "No se puede abrir la mano: ...",
     "usuario": "jugador1", "roomid": 15084276,
     "gameid": "261202202334-15084276-0000497-1", "mano": 497,
     "estado": "pendiente"}
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

#: Rechazos del receptor que paran la mano y van al historial.
#: Los demás códigos (FUENTE_NO_ACTIVA, JSON_INVALIDO,
#: SEQ_FUERA_DE_ORDEN, MANO_ACTIVA...) son ruido operativo o de
#: configuración y se quedan solo en la bitácora.
CODIGOS_HISTORIAL = frozenset({
    "ASIENTO_SIN_FICHAS",
    "SUBIDA_ILEGAL",
    "FUERA_DE_TURNO",
    "ACCION_NO_COINCIDE",
    "CALLE_INCORRECTA",
    "MONTO_NO_COINCIDE",
    "MONTO_INVALIDO",
    "SNAPSHOT_RETENIDO",
    # Cierre forzado (PR #18, fusión historial-bugs): una mano
    # atorada se cerró a la fuerza (nueva mano sin hand_end, o
    # hand_end con ganadores inválidos/bote 0). Lo registra el
    # receptor en _force_close_hand, no un rechazo.
    "CIERRE_FORZADO",
    # Estructura rota al cierre (caza de la desincronización de
    # jugador3, 2026-12-08): la mano cierra otorgando el bote a
    # un asiento que según la sesión canónica no aportó nada —
    # la firma de un alimentador desincronizado cuyos posteos/
    # acciones nunca llegaron (en vivo, la mano 1059-6 quedó
    # registrada «ganada con aportado 0» sin ninguna alarma). Lo
    # registra el receptor en _ev_hand_end; es detección, el
    # cierre procede igual.
    "MANO_ESTRUCTURA_ROTA",
    # hand_start retrocedido contenido EN ORIGEN (misma caza):
    # el traductor CC se negó a emitir un hand_start con un
    # gameid de una mano ya pasada de la misma sala (candidato
    # rancio). Lo registra el traductor (cc_ingest).
    "MANO_RETROCEDIDA_EN_ORIGEN",
})

ESTADO_PENDIENTE = "pendiente"
ESTADO_EN_ARREGLO = "en_arreglo"
ESTADO_ARREGLADO = "arreglado"
ESTADOS = (ESTADO_PENDIENTE, ESTADO_EN_ARREGLO, ESTADO_ARREGLADO)

#: gameid en vivo: YYMMDDHHMMSS-roomid-mano-1 (el roomid es el
#: 2º segmento y la mano el 3º). Cualquier otro hand_id no se
#: descompone: roomid/mano quedan en None.
_GAMEID_RE = re.compile(r"^\d{12}-(\d+)-(\d+)-\d+$")

#: Cuántas líneas finales se revisan para el deduplicado: el
#: historial crece de a un incidente, no de a un paquete.
_ULTIMAS_PARA_DEDUPE = 200


def _ts_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parsear_gameid(gameid):
    """(roomid, mano) de un gameid, o (None, None) si no es un gameid."""
    if not isinstance(gameid, str):
        return None, None
    match = _GAMEID_RE.match(gameid.strip())
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2))


def extraer_contexto(event):
    """Usuario, roomid, gameid y mano de un evento del contrato.

    El usuario sale de la sesión (``cc:jugador1`` o
    ``jugador1@A``); el roomid y la mano, del gameid que el evento
    trae en ``hand_id`` (o de ``table_key`` si el evento lo trae).
    Lo que no se pueda saber queda en None: un incidente sin mano
    sigue siendo un incidente.
    """
    ctx = {"usuario": None, "roomid": None, "gameid": None, "mano": None}
    if not isinstance(event, dict):
        return ctx
    hand_id = event.get("hand_id")
    if isinstance(hand_id, str) and hand_id.strip():
        ctx["gameid"] = hand_id.strip()
        roomid, mano = parsear_gameid(ctx["gameid"])
        ctx["roomid"] = roomid
        ctx["mano"] = mano
    table_key = event.get("table_key")
    if ctx["roomid"] is None and isinstance(table_key, int) \
            and not isinstance(table_key, bool) and table_key > 0:
        ctx["roomid"] = table_key
    session = event.get("session")
    if isinstance(session, str) and session.strip():
        session = session.strip()
        if session.startswith("cc:"):
            ctx["usuario"] = session[3:] or None
        elif "@" in session:
            ctx["usuario"] = session.split("@", 1)[0] or None
    if ctx["usuario"] is None:
        screen = event.get("source_screen")
        # La pantalla firma con su usuario hasta que el primer
        # snapshot le da letra; una letra sola (A/B/C) no es un
        # usuario.
        if isinstance(screen, str) and len(screen.strip()) > 1:
            ctx["usuario"] = screen.strip()
    return ctx


def _clave_incidente(entry):
    return (entry.get("tipo"), entry.get("roomid"), entry.get("gameid"),
            entry.get("mano"), entry.get("detalle"))


def _leer_lineas(path):
    try:
        with Path(path).open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return []


def _ya_pendiente(path, clave):
    """¿Hay ya un incidente pendiente idéntico al de la clave?"""
    try:
        with Path(path).open(encoding="utf-8") as fh:
            lineas = fh.readlines()[-_ULTIMAS_PARA_DEDUPE:]
    except OSError:
        return False
    for line in lineas:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("estado") == ESTADO_ARREGLADO:
            continue
        if _clave_incidente(entry) == clave:
            return True
    return False


def registrar_incidente(path, *, tipo, detalle, usuario=None, roomid=None,
                        gameid=None, mano=None, estado=ESTADO_PENDIENTE,
                        ts=None):
    """Añade UNA línea al historial. Devuelve True si se escribió.

    Un incidente idéntico que siga pendiente no se duplica (los
    reintentos del mismo bloqueo son el mismo incidente). Nunca
    lanza: si no se puede escribir, devuelve False.
    """
    if path is None or not tipo or not detalle:
        return False
    entry = {"ts_utc": ts or _ts_utc(), "tipo": str(tipo),
             "detalle": str(detalle), "estado": estado}
    if usuario is not None:
        entry["usuario"] = usuario
    if roomid is not None:
        entry["roomid"] = roomid
    if gameid is not None:
        entry["gameid"] = gameid
    if mano is not None:
        entry["mano"] = mano
    try:
        if _ya_pendiente(path, _clave_incidente(entry)):
            return False
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def leer_historial(path):
    """Todas las líneas del historial como dicts (las malas se saltan)."""
    if path is None:
        return []
    entries = []
    try:
        with Path(path).open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return entries


def marcar(path, *, tipo, gameid=None, mano=None, estado):
    """Marca incidentes como en_arreglo/arreglado. Devuelve cuántos
    cambió. La reescritura es atómica (temporal + reemplazo): el
    archivo nunca queda a medias."""
    if path is None or estado not in ESTADOS:
        return 0
    path = Path(path)
    entries = leer_historial(path)
    cambiados = 0
    for entry in entries:
        if entry.get("tipo") != tipo:
            continue
        if gameid is not None and entry.get("gameid") != gameid:
            continue
        if mano is not None and entry.get("mano") != mano:
            continue
        if entry.get("estado") == estado:
            continue
        entry["estado"] = estado
        entry["actualizado_utc"] = _ts_utc()
        cambiados += 1
    if not cambiados:
        return 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=path.name + ".",
                                   dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for entry in entries:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
        return cambiados
    except OSError:
        try:
            os.unlink(tmp)
        except (OSError, NameError):
            pass
        return 0
