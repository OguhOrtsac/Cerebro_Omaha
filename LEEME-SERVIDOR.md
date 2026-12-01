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

```bash
curl http://127.0.0.1:8765/salud
# → {"ok": true, "servidor": "feed"}
```

Sin llave, `POST /api/feed/event` responde 401; con la
llave de otra pantalla, 403. Todo lo que no sea el enchufe
responde 404: en esta caja no hay nada más.
