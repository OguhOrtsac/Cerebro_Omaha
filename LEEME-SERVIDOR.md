# EL SERVIDOR DEL EQUIPO — qué es esta carpeta y cómo se instala

Esta carpeta es **todo lo que se sube al servidor rentado**:
el cerebro y el receptor del enchufe, esperando datos. No
trae la interfaz del programa local, ni el simulador, ni
las mesas de práctica, ni Mata Ases — en esta caja no se
reparten cartas; se reciben los datos de las pantallas de
los jugadores y se devuelve el consejo de cada asiento.

## Contenido

- `feed_server.py` — el servidor (Python puro, solo usa la
  librería `treys` que ya usa el motor).
- `src/plo6_engine/` — el motor: el cerebro, el evaluador,
  el simulador de equity, las mesas y las sesiones.
- `app_local/` — solo las piezas del enchufe:
  `feed_core.py` (el receptor), `feed_union.py` (la unión
  de pantallas), `feed_keys.py` (la llave), `link_config.py`
  (la configuración del enlace), `gear_core.py` (las
  marchas firmadas) y `hand_recorder.py` (la base de manos
  reales, que se va formando con lo que llega).
- `data/gear_defaults.json` — las marchas firmadas del
  equipo (las mismas del programa local).
- `iniciar-servidor.sh` — arranque a mano.
- `cerebro.service` — la unidad de systemd para que el
  cerebro corra siempre y vuelva solo si la caja se
  reinicia.

## Instalación en la caja (Ubuntu, una sola vez)

Instalación de un solo comando (como root, lo hace todo: paquetes, paquete, mesa, llaves y servicio): `curl -fsSL https://raw.githubusercontent.com/OguhOrtsac/Cerebro_Omaha/main/instalar.sh | bash`

A mano, paso a paso:

```bash
sudo apt update && sudo apt install -y python3 python3-pip
pip3 install treys
# subir esta carpeta a la caja, p. ej. a ~/cerebro, y entrar:
cd ~/cerebro
python3 feed_server.py --crear-mesa "Mesa del equipo"
python3 feed_server.py --generar-llaves A B C
```

El primer comando crea la mesa y la deja con la fuente
externa activa (imprime su número: es el `table` de cada
evento). El segundo genera la llave de cada pantalla y las
muestra UNA vez: hay que repartirlas en privado y guardar
el archivo `feed_keys.json` que queda junto a los datos
(no se sube a ningún repositorio).

Arranque a mano:

```bash
./iniciar-servidor.sh
```

O como servicio permanente (recomendado):

```bash
sudo cp cerebro.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cerebro
```

El servicio lee `link_config.json` si existe junto al
programa; para la caja rentada basta el de la unidad (rol
centro, puerto 8765). La dirección pública de la caja es el
`centro_host` que va en la configuración de cada extractor,
con la llave de su pantalla en el campo `llave`.

## Comprobar que vive

En la caja el servicio habla HTTPS (ver la sección
siguiente); el `-k` acepta el certificado propio en esta
comprobación local:

```bash
curl -k https://127.0.0.1:8765/salud
# → {"ok": true, "servidor": "feed"}
```

Sin llave, `POST /api/feed/event` responde 401; con la
llave de otra pantalla, 403. Todo lo que no sea el enchufe
(y el panel, si está sembrado) responde 404.

## HTTPS (v2.12): la decisión

En la caja rentada, **todo el servicio viaja por HTTPS**
— el enchufe y el Super Panel, incluido el login — porque
por el login viajan contraseñas y en HTTP puro viajarían
legibles. Como la caja es una IP sin dominio, no hay
autoridad pública que firme el certificado: el instalador
genera **un certificado propio** en la propia caja
(`/opt/cerebro/tls.crt` + `tls.key`, la IP pública como
nombre válido), una sola vez — nunca lo regenera, porque
su **huella SHA-256 queda fijada en la app de cada
jugador**: la app solo confía en el servidor que presente
esa huella, y el instalador la imprime en su rótulo final.
Al entrar al panel desde el navegador, este mostrará el
aviso típico de «certificado propio»: se acepta una vez
comprobando que la huella es la del instalador.

El servidor solo habla HTTPS si el entorno trae
`PLO6_TLS_CERT` y `PLO6_TLS_KEY` (la unidad de systemd que
escribe el instalador las trae puestas). Sin esas
variables sirve HTTP como siempre: la copia local del
programa no cambia en nada. Con las variables puestas y
archivos que no cargan, el arranque **falla** con mensaje
claro — nada de caer en silencio a HTTP.
