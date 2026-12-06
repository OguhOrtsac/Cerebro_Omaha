#!/usr/bin/env bash
# Despliegue del cerebro en un solo comando.
#
# Uso desde la consola del servidor (como root, en /opt/cerebro):
#   bash desplegar.sh <SHA-esperado>
#   bash desplegar.sh --verificar-solo
#
# Lo que hace (en orden): git pull y comprobar que el HEAD resultante
# es exactamente el SHA dado; suite completa (reinstala treys solo si
# falla su import); reinicio del servicio (con un segundo reinicio si
# el puerto 19001 no levanta, máximo 2 reinicios en total);
# verificación de servicio activo, puertos 8765+19001 en el mismo
# proceso python3, /salud ok, handshake CC en vivo, marcadores del
# Super Panel en el panel servido, tablas 1/2/3 en "externa" y fila de
# anuncio sin cambios. No toca código, base de datos, claves, contenido
# del panel ni UFW más allá de pull + restart + lecturas.
# Sin preguntas interactivas; no usa sudo (la consola ya es root).
set -euo pipefail

PASO="inicio"
VEREDICTO_HECHO=0
SHA_ESPERADO=""
SOLO_VERIFICAR=0

if [[ "${1:-}" == "--verificar-solo" ]]; then
    SOLO_VERIFICAR=1
elif [[ -n "${1:-}" ]]; then
    SHA_ESPERADO="$1"
else
    echo "Uso: bash desplegar.sh <SHA-esperado> | --verificar-solo" >&2
    exit 2
fi

# Cualquier salida sin veredicto OK es un FALLO con el paso en el que se quedó.
al_salir() {
    if [[ "$VEREDICTO_HECHO" -eq 0 ]]; then
        echo "VEREDICTO: FALLO paso=$PASO" >&2
    fi
}
trap al_salir EXIT

paso() {
    PASO="$1"
    echo "== [$PASO] $2"
}

# PID del proceso python3 que escucha un puerto (vacío si no escucha).
pid_puerto() {
    ss -tlnp 2>/dev/null | grep -E ":$1[[:space:]]" | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -n 1
}

# Fila de anuncio (versión|url) de data/panel.sqlite, id=1.
fila_anuncio() {
    python3 -c "import sqlite3; c=sqlite3.connect('data/panel.sqlite'); print('|'.join(str(v) for v in c.execute('SELECT update_version, update_url FROM actualizacion WHERE id=1').fetchone()))"
}

# --- Comprobaciones de solo lectura (también las usa --verificar-solo). ---
verificar_servicio_y_puertos() {
    paso "servicio" "Comprobando servicio activo y puertos 8765+19001 en el mismo proceso"
    systemctl is-active --quiet cerebro
    PID8765="$(pid_puerto 8765)"
    PID19001="$(pid_puerto 19001)"
    echo "   pid 8765=$PID8765  pid 19001=$PID19001"
    [[ -n "$PID8765" ]] || { echo "   ERROR: nada escucha en 8765" >&2; return 1; }
    [[ -n "$PID19001" ]] || { echo "   ERROR: nada escucha en 19001" >&2; return 1; }
    [[ "$PID8765" == "$PID19001" ]] || { echo "   ERROR: 8765 y 19001 no están en el mismo proceso" >&2; return 1; }
    PID_SERVIDOR="$PID8765"
    echo "   servicio activo, mismo proceso python3 pid=$PID_SERVIDOR"
}

verificar_salud() {
    paso "salud" "Comprobando GET /salud"
    SALUD="$(curl -sk https://127.0.0.1:8765/salud)"
    echo "   $SALUD"
    # Sin tubería echo|grep: con pipefail, grep -q cierra al primer
    # acierto y echo muere por SIGPIPE — la tubería devuelve 141 y el
    # paso falla en falso en la caja cargada (visto 2026-12-06).
    case "$SALUD" in
        *'"ok": true'*|*'"ok":true'*) ;;
        *) echo "   ERROR: /salud no dice ok" >&2; return 1 ;;
    esac
}

verificar_handshake() {
    paso "handshake" "Handshake CC en vivo con /tmp/cc_test.py"
    if [[ ! -f /tmp/cc_test.py ]]; then
        echo "   AVISO: /tmp/cc_test.py no existe, se salta el handshake (seguir con el resto)"
        return 0
    fi
    python3 /tmp/cc_test.py 2>&1 | tee /tmp/handshake.log
    grep -q "HANDSHAKE" /tmp/handshake.log || { echo "   ERROR: el handshake no llegó" >&2; return 1; }
    grep -q "1000000" /tmp/handshake.log || { echo "   ERROR: el Fuel no es 1000000" >&2; return 1; }
}

# Marcadores del panel servido: el título y una tarjeta viva. La tarjeta
# del Puente CC salió del panel por orden de Hugo (2026-12-03), así que
# "cc-estado" ya no existe en panel.html y "Puente" solo sobrevive en el
# comentario que explica su salida: buscarlos marcaba FALLO paso=panel
# en falso en cada despliegue aunque todo estuviera bien.
verificar_panel() {
    paso "panel" "Comprobando que el panel servido es el Super Panel actual"
    PANEL="$(curl -sk https://127.0.0.1:8765/panel)"
    # case en vez de echo|grep -q: misma carrera SIGPIPE/pipefail que
    # en verificar_salud — la página capturada SÍ traía los dos
    # marcadores en la corrida que marcó FALLO (2026-12-06).
    case "$PANEL" in
        *"Super Panel"*) ;;
        *) echo "   ERROR: el panel no contiene 'Super Panel'" >&2; return 1 ;;
    esac
    case "$PANEL" in
        *"Mesas activas"*) ;;
        *) echo "   ERROR: el panel no contiene 'Mesas activas'" >&2; return 1 ;;
    esac
    echo "   panel servido contiene el Super Panel (título, tarjeta Mesas activas)"
}

verificar_config_y_anuncio() {
    paso "config" "Comprobando feed_config (tablas 1/2/3 en externa) y fila de anuncio"
    python3 -c "
import json, sys
cfg = json.load(open('data/feed_config.json'))
t = cfg.get('tables', {})
ok = all(t.get(str(n)) == 'externa' for n in (1, 2, 3))
print('   feed_config:', t)
sys.exit(0 if ok else 1)
" || { echo "   ERROR: alguna tabla no está en externa" >&2; return 1; }
    ANUNCIO_DESPUES="$(fila_anuncio)"
    echo "   anuncio: $ANUNCIO_DESPUES"
    if [[ -n "${ANUNCIO_ANTES:-}" && "$ANUNCIO_DESPUES" != "$ANUNCIO_ANTES" ]]; then
        echo "   ERROR: la fila de anuncio cambió (antes: $ANUNCIO_ANTES)" >&2
        return 1
    fi
    echo "   anuncio sin cambios"
}

reiniciar_con_reintento() {
    paso "reinicio" "Reiniciando el servicio cerebro"
    systemctl restart cerebro
    sleep 4
    if [[ -n "$(pid_puerto 19001)" ]]; then
        echo "   puente 19001 arriba al primer reinicio"
        return 0
    fi
    echo "   AVISO: 19001 no levantó al primer reinicio ([Errno 98] conocido) — segundo reinicio"
    systemctl restart cerebro
    sleep 4
    if [[ -n "$(pid_puerto 19001)" ]]; then
        echo "   puente 19001 arriba al segundo reinicio"
        return 0
    fi
    echo "   ERROR: 19001 no levantó tras 2 reinicios" >&2
    return 1
}

# --- Entrada. ---
paso "entrar" "Entrando en /opt/cerebro"
cd /opt/cerebro
[[ -f feed_server.py ]] || { echo "   ERROR: no está feed_server.py, ¿es /opt/cerebro?" >&2; exit 1; }

ANUNCIO_ANTES="$(fila_anuncio)"
echo "   anuncio antes: $ANUNCIO_ANTES"

if [[ "$SOLO_VERIFICAR" -eq 1 ]]; then
    echo "   modo --verificar-solo: solo comprobaciones, sin pull/suite/reinicio"
    verificar_servicio_y_puertos
    verificar_salud
    verificar_handshake
    verificar_panel
    verificar_config_y_anuncio
    VEREDICTO_HECHO=1
    echo "VEREDICTO: VERIFICACION OK pid=$PID_SERVIDOR"
    exit 0
fi

# --- 1. Pull y HEAD exacto. ---
paso "pull" "git pull (esperado $SHA_ESPERADO)"
git pull
HEAD="$(git rev-parse HEAD)"
echo "   HEAD=$HEAD"
[[ "$HEAD" == "$SHA_ESPERADO" ]] || { echo "   ERROR: HEAD ($HEAD) != esperado ($SHA_ESPERADO)" >&2; exit 1; }
git log --oneline -1

# --- 2. Suite (treys solo si falla su import). ---
paso "suite" "Suite completa (python3 -m unittest discover -s tests)"
python3 -c "import treys" 2>/dev/null || {
    echo "   treys no importa, reinstalando"
    pip3 install --break-system-packages treys
}
python3 -m unittest discover -s tests > /tmp/suite.log 2>&1
grep -E "^Ran |^OK|^FAILED" /tmp/suite.log
grep -q "^OK" /tmp/suite.log || { echo "   ERROR: la suite falló, ver /tmp/suite.log" >&2; exit 1; }

# --- 3. Reinicio (con reintento por Errno 98). ---
reiniciar_con_reintento

# --- 4. Verificaciones. ---
verificar_servicio_y_puertos
verificar_salud
verificar_handshake
verificar_panel
verificar_config_y_anuncio

VEREDICTO_HECHO=1
echo "VEREDICTO: DESPLIEGUE OK head=$HEAD pid=$PID_SERVIDOR"
