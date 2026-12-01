#!/usr/bin/env bash
# =====================================================================
# INSTALADOR DE UN SOLO COMANDO — el cerebro del equipo en la caja
# rentada (Ubuntu 24.04, como root).
#
# Se pega UNA línea en la consola web de Vultr:
#
#   curl -fsSL https://raw.githubusercontent.com/OguhOrtsac/Cerebro_Omaha/main/instalar.sh | bash
#
# Qué hace, en orden:
#   1. Instala python3, pip, git y curl (apt, sin preguntas).
#   2. Instala la única librería que el motor necesita: treys.
#   3. Descarga el paquete del repo público a /opt/cerebro
#      (si ya está, lo actualiza con git pull).
#   4. Escribe la configuración del enlace (rol centro, puerto
#      8765). Verificado en feed_server.py: con rol «centro» y
#      sin --host/--port explícitos, el servidor escucha en
#      0.0.0.0 y en el puerto del archivo. El archivo vive en la
#      raíz del paquete (/opt/cerebro/link_config.json) y el
#      servicio lo encuentra por la variable PLO6_LINK_CONFIG,
#      porque la ruta por defecto del cargador es app_local/.
#   5. Crea la «Mesa del equipo» con el CLI del propio servidor
#      (solo si no existe ya: se detecta en el almacén de mesas).
#   6. Genera las llaves de las pantallas A, B y C (solo si el
#      archivo de llaves no existe) y las IMPRIME al final.
#   7. Instala la unidad systemd «cerebro» y la deja corriendo
#      y habilitada (vuelve sola si la caja se reinicia).
#   8. Abre el puerto en ufw si el cortafuegos está activo.
#   9. Comprueba que el servicio vive (systemd + GET /salud);
#      si algo falla, lo dice y sale con código distinto de 0.
#
# Es IDEMPOTENTE: se puede correr de nuevo sin duplicar la
# mesa, sin pisar las llaves ni la configuración del enlace.
# Las rutas de datos quedan fijas por variables de entorno,
# las mismas en este script y en la unidad de systemd:
#   PLO6_TABLES_DB   = /opt/cerebro/data/tables.sqlite
#   PLO6_FEED_KEYS   = /opt/cerebro/feed_keys.json
#   PLO6_LINK_CONFIG = /opt/cerebro/link_config.json
# (Sin PLO6_TABLES_DB el almacén caería en data/tables.sqlite
# del paquete, que es el mismo sitio; se fija por claridad.
# Las llaves y el enlace SÍ necesitan la variable: su ruta por
# defecto es app_local/, dentro del clon.)
# =====================================================================
set -euo pipefail

REPO_URL="https://github.com/OguhOrtsac/Cerebro_Omaha.git"
DEST="/opt/cerebro"
PUERTO=8765
IP_PUBLICA="45.32.207.189"
NOMBRE_MESA="Mesa del equipo"
PANTALLAS="A B C"

export DEBIAN_FRONTEND=noninteractive
export PLO6_TABLES_DB="$DEST/data/tables.sqlite"
export PLO6_FEED_KEYS="$DEST/feed_keys.json"
export PLO6_LINK_CONFIG="$DEST/link_config.json"

paso() { printf '\n==> %s\n' "$*"; }
fallo() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------
# 0. Debe correr como root (la consola de Vultr ya entra como root).
# ---------------------------------------------------------------------
[ "$(id -u)" -eq 0 ] \
  || fallo "Este instalador debe correr como root. Vuelve a intentarlo como root (la consola web de Vultr ya entra así)."

# ---------------------------------------------------------------------
# 1. Paquetes del sistema.
# ---------------------------------------------------------------------
paso "Instalando paquetes del sistema (python3, pip, git, curl)…"
apt-get update
apt-get install -y python3 python3-pip git curl ca-certificates

# ---------------------------------------------------------------------
# 2. La librería del motor. En Ubuntu 24.04 el pip del sistema es
#    «externally managed»: hace falta --break-system-packages.
# ---------------------------------------------------------------------
paso "Instalando la librería «treys»…"
python3 -m pip install --break-system-packages treys \
  || pip3 install --break-system-packages treys
python3 -c "import treys" \
  || fallo "La librería treys no quedó instalada; el cerebro no puede arrancar."

# ---------------------------------------------------------------------
# 3. El paquete del cerebro, desde el repo público.
# ---------------------------------------------------------------------
if [ -d "$DEST/.git" ]; then
  paso "El paquete ya está en $DEST: actualizándolo (git pull)…"
  git -C "$DEST" pull --ff-only
elif [ -e "$DEST" ]; then
  fallo "$DEST ya existe pero no es el clon del cerebro; no lo piso. Muévelo a otro nombre y vuelve a correr el instalador."
else
  paso "Descargando el cerebro desde GitHub a $DEST…"
  git clone "$REPO_URL" "$DEST"
fi
[ -f "$DEST/feed_server.py" ] \
  || fallo "El paquete quedó incompleto: no está feed_server.py en $DEST."
mkdir -p "$DEST/data"

# ---------------------------------------------------------------------
# 4. Configuración del enlace: rol centro → escucha en 0.0.0.0:8765.
# ---------------------------------------------------------------------
if [ -f "$PLO6_LINK_CONFIG" ]; then
  paso "La configuración del enlace ya existe ($PLO6_LINK_CONFIG): no la piso."
else
  paso "Escribiendo la configuración del enlace (rol centro, puerto $PUERTO)…"
  printf '{"rol": "centro", "puerto": %s}\n' "$PUERTO" > "$PLO6_LINK_CONFIG"
fi

# ---------------------------------------------------------------------
# 5. La mesa del equipo, solo si no existe (detección en el almacén,
#    con el propio código del motor).
# ---------------------------------------------------------------------
buscar_mesa() {
  python3 - "$DEST" <<'PY'
import os
import sys

sys.path.insert(0, os.path.join(sys.argv[1], "src"))
from plo6_engine.tables import TableStore

store = TableStore(os.environ["PLO6_TABLES_DB"])
try:
    for mesa in store.list_tables():
        if mesa["name"] == "Mesa del equipo":
            print(mesa["id"])
            break
finally:
    store.close()
PY
}

MESA_ID="$(buscar_mesa)"
if [ -n "$MESA_ID" ]; then
  paso "La «$NOMBRE_MESA» ya existe (nº $MESA_ID): no se crea otra."
else
  paso "Creando la «$NOMBRE_MESA» (fuente externa activa)…"
  python3 "$DEST/feed_server.py" --crear-mesa "$NOMBRE_MESA"
  MESA_ID="$(buscar_mesa)"
  [ -n "$MESA_ID" ] \
    || fallo "La mesa no apareció en el almacén después de crearla."
fi

# ---------------------------------------------------------------------
# 6. Las llaves de las pantallas, solo si no existen. El CLI se
#    niega a pisar un archivo existente; aquí ni se le llama.
# ---------------------------------------------------------------------
if [ -f "$PLO6_FEED_KEYS" ]; then
  paso "Las llaves ya existen ($PLO6_FEED_KEYS): no se regeneran."
else
  paso "Generando las llaves de las pantallas $PANTALLAS…"
  # shellcheck disable=SC2086
  python3 "$DEST/feed_server.py" --generar-llaves $PANTALLAS
fi
[ -f "$PLO6_FEED_KEYS" ] \
  || fallo "No quedó el archivo de llaves en $PLO6_FEED_KEYS."
chmod 600 "$PLO6_FEED_KEYS" || true

# ---------------------------------------------------------------------
# 7. El servicio permanente (systemd).
# ---------------------------------------------------------------------
paso "Instalando el servicio «cerebro» (systemd)…"
cat > /etc/systemd/system/cerebro.service <<EOF
[Unit]
Description=Cerebro del equipo (servidor del enchufe de poker)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$DEST
ExecStart=/usr/bin/python3 $DEST/feed_server.py
Environment=PLO6_TABLES_DB=$DEST/data/tables.sqlite
Environment=PLO6_FEED_KEYS=$DEST/feed_keys.json
Environment=PLO6_LINK_CONFIG=$DEST/link_config.json
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable cerebro
systemctl restart cerebro

# ---------------------------------------------------------------------
# 8. Cortafuegos local: solo si ufw está activo.
# ---------------------------------------------------------------------
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  paso "El cortafuegos ufw está activo: abriendo el puerto $PUERTO/tcp…"
  ufw allow "$PUERTO/tcp"
else
  paso "ufw no está activo: no hay cortafuegos local que abrir."
fi

# ---------------------------------------------------------------------
# 9. Comprobación final: servicio activo y /salud respondiendo.
# ---------------------------------------------------------------------
paso "Comprobando que el cerebro quedó vivo…"
ACTIVO=""
for _ in $(seq 1 20); do
  if systemctl is-active --quiet cerebro; then
    ACTIVO=1
    break
  fi
  sleep 1
done
if [ -z "$ACTIVO" ]; then
  systemctl status cerebro --no-pager || true
  fallo "El servicio «cerebro» no arrancó. Revisa el registro con: journalctl -u cerebro -n 50"
fi

SALUD=""
for _ in $(seq 1 20); do
  if SALUD="$(curl -fsS "http://127.0.0.1:$PUERTO/salud" 2>/dev/null)"; then
    break
  fi
  sleep 1
done
if [ -z "$SALUD" ]; then
  journalctl -u cerebro -n 30 --no-pager || true
  fallo "El servidor no respondió en http://127.0.0.1:$PUERTO/salud."
fi
paso "El servidor respondió: $SALUD"

# ---------------------------------------------------------------------
# Rótulo final: las llaves (se leen del archivo, así una segunda
# corrida las vuelve a mostrar) y la dirección del enchufe.
# ---------------------------------------------------------------------
cat <<EOF

=====================================================================
  LLAVES DE LAS PANTALLAS — cópialas y repártelas en privado
  (cada jugador pone la suya en su extractor; no se suben a
  ningún repositorio ni se mandan por chat en grupo)
=====================================================================
EOF
python3 - "$PLO6_FEED_KEYS" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    datos = json.load(fh)
for pantalla, llave in datos["pantallas"].items():
    print(f"  Pantalla {pantalla}: {llave}")
PY
cat <<EOF
=====================================================================
  El enchufe del equipo quedó escuchando en:
      http://$IP_PUBLICA:$PUERTO
  La mesa del equipo es la nº $MESA_ID
  (ese número va como «table» en cada evento del enchufe).

  El cerebro corre como servicio «cerebro» y vuelve solo si
  la caja se reinicia. Para ver su registro:
      journalctl -u cerebro -f
=====================================================================
EOF
