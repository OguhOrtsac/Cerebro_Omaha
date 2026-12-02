# Cerebro Omaha — el servidor del equipo

**Qué es esto.** El cerebro de póker Omaha de nuestro
equipo, en su forma de SERVIDOR: un programa que no reparte
cartas ni muestra pantallas — **espera los datos de las
mesas que le mandan las pantallas de los jugadores, decide
qué debe hacer cada jugador de nuestro equipo y devuelve
la decisión en la misma conexión**. Corre en un servidor
rentado, encendido siempre, para que cada jugador alimente
desde su casa (cada quien en su ciudad) y reciba su consejo
sin depender de la computadora de nadie.

**Qué NO es.** No se conecta a ninguna sala de póker, no
lee pantallas, no hace clics. La extracción de los datos de
la mesa (el «emisor» o «extractor») es un programa aparte,
del lado de cada jugador; este repositorio es solo el lado
que recibe, junta y decide. Tampoco es el programa local
completo: el programa con interfaz, simulador, mesas de
práctica y Mata Ases vive en el repositorio hermano
**Sistema_Omaha** — ahí se prueban las versiones nuevas
antes de subirlas a este cerebro real.

---

## 0. Puesta al día en cinco minutos

Si acabas de abrir este repositorio — persona o
inteligencia artificial — esto es el proyecto entero en
nueve hechos:

1. **Hay dos casas.** El programa local completo (con
   interfaz, simulador y mesas de práctica) vive en el
   repositorio hermano **Sistema_Omaha**: ahí se instala,
   se juega y se calan las versiones nuevas. ESTE
   repositorio es el cerebro real en forma de servidor:
   lo que aquí está, es lo que corre en la caja rentada.
2. **El cerebro no reparte ni mira pantallas.** Espera los
   datos de la mesa que le manda el extractor de cada
   jugador (un programa aparte, del lado de cada quien),
   reconstruye la mano, decide y devuelve el consejo en la
   misma conexión.
3. **El equipo juega junto.** Cada pantalla ve solo las
   cartas de su jugador; todos reportan todo, y el
   servidor JUNTA los flujos: verifica en cruz lo público
   y fusiona las cartas privadas de los compañeros, que
   para el consejo son cartas conocidas.
4. **Decide con equity Monte Carlo** sobre el estado
   reconstruido (por board, con scoop en doble board), con
   la capa de equipo y la doctrina de tamaños del equipo:
   EXPRIMIR, no ahuyentar.
5. **Tres tipos de mano**: normal, bomba (todos pagan la
   ciega multiplicada y directo al flop) y pozo o fold
   (pagar el pozo o retirarse, una vez; su regla es la
   equity de equilibrio 1/(k+1) más un margen de 0.03).
6. **Las marchas firmadas** — la política por asiento —
   son SOLO = BASE_C1, PAREJA = SUELTO FIRMADO, TRÍO =
   BASE. «Firmadas» quiere decir medidas en bancos
   pareados hasta firmar mejoría: nada entra al cerebro
   por intuición, y lo que no firma queda apagado y
   declarado.
7. **La caja está cerrada con llave**: una llave secreta
   por pantalla, amarrada a su pantalla; sin ella no entra
   ni un evento. El archivo de llaves se genera dentro de
   la caja y NUNCA está en este repositorio.
8. **El Super Panel vive aquí mismo** (desde v2.11):
   la web app del superadministrador servida por este
   mismo servidor en `/panel` — usuarios y contraseñas
   (solo hash), login de jugador que el cerebro recibe y
   el panel ve al momento, letra A/B/C automática por
   orden de conexión (el admin puede cambiarla y lo
   manual manda), modelo por pantalla filtrado por
   juego, y estadísticas por jugador con ciegas por
   cada 100 manos. Lo que el panel asigna, el cerebro
   lo aplica al aconsejar. El panel no existe hasta
   sembrar la cuenta del admin al instalar
   (`--panel-crear-admin`); sin esa siembra, `/panel`
   es 404. Detalle: `docs/panel_super_reporte.md`.
   En la sección «Mesa» vive además la vista
   **«Mesas activas — cartas en vivo»**: el board y las
   cartas por asiento de cada mesa con mano en curso,
   solo con lo que el cerebro YA tiene del feed (nada
   nuevo se captura; sin apuestas, sin bote, sin
   stacks), con semáforo por jugador y refresco cada 5 s
   solo mientras se está mirando. Detalle:
   `docs/panel_administrador.md`.
9. **Estado al 2026-12-01**: contrato del enchufe
   v2.12 (Hold'em desde v2.9, capa de torneo ICM y
   burbuja desde v2.10, Super Panel desde v2.11, todo
   el servicio por HTTPS con certificado propio desde
   v2.12), corte del servidor verificado por
   equivalencia contra el programa completo, suite de
   1352 pruebas (1 saltada). Lo que falta está
   declarado en §9, no escondido.

**Lo que necesita para funcionar (la lista completa):**

- Una máquina con **Python 3.10+** y la dependencia
  `treys` (`pip install treys`). Nada más: el servidor
  HTTP es biblioteca estándar.
- **La mesa del equipo creada** en su almacén (una vez,
  con `--crear-mesa`): sin mesa no hay a dónde mandar.
- **Las llaves generadas** (una vez, con
  `--generar-llaves`): el archivo `feed_keys.json` que
  nace en la caja.
- **Datos entrando**: los eventos del contrato (§3) desde
  el extractor de cada pantalla, cada uno firmado con su
  `source_screen` y su llave.
- Opcional: las variables de entorno `PLO6_*` (§5) si se
  quieren mover las rutas de sus archivos.

**Orden de lectura recomendado:** este README entero →
`docs/conexion_emisor.md` (la especificación del emisor)
→ `docs/ejemplo_mano.md` (una mano completa, de los
eventos al consejo) → `docs/enchufe.md` (el contrato
normativo) → `LEEME-SERVIDOR.md` (instalar y operar).

---

## 1. Cómo está creado (arquitectura)

Todo es **Python 3.10+**, con una sola dependencia externa:
`treys` (el evaluador de manos). El servidor HTTP usa solo
la biblioteca estándar. Tres capas:

### 1.1 El motor — `src/plo6_engine/`

El cerebro propiamente dicho, sin red ni pantallas:

- `cards.py` / `evaluator.py` — cartas y la mano Omaha
  exacta (la mejor mano usa exactamente 2 cartas propias y
  3 del board, por board).
- `simulator.py` — Monte Carlo de equity: por board,
  combinada, probabilidad de scoop y su intervalo de
  confianza al 95%. Es la base numérica de cada decisión.
- `brain.py` — la decisión (`decide()`): recibe UN estado
  ya reconstruido (`DecisionState`) y devuelve acción,
  monto y la explicación completa y auditable de por qué.
  Perfiles SEGURO / EQUILIBRADO / AGRESIVO. Nunca decide
  sobre mensajes sueltos: decide sobre el estado.
- `db_brains.py` / `db_rivals.py` — el segundo cerebro
  (CEREBRO_2) para PLO6 de doble board y sus rivales de
  laboratorio (ROCA_DB, CAZADOR_DB, AMPLIO_DB, AGRESIVO_DB),
  con las piezas validadas en bancos medidos (entre ellas
  la defensa contra cuarteo con estrés 0.5).
- `team_policy.py` / `team.py` / `trio_coord.py` — la capa
  de EQUIPO: cuando hay compañeros vivos en la mano, sus
  cartas son cartas conocidas (cartas muertas para los
  rivales) y la equity se calcula con ellas; la regla de
  ataque dice que si ya no queda ningún rival vivo, la
  capa de equipo se apaga por el resto de la mano.
- `tables.py` / `table_session.py` — el almacén de mesas
  (SQLite) y la sesión de mano pura: el estado sobre el
  que el receptor reconstruye cada mano.
- `opponents.py` / `brain_opponents.py` — la base de tipos
  de rival (ROCA/SELECTIVO/SUELTO/MUY_SUELTO ×
  PAGADOR/AGRESIVO/PASIVO) con la que el cerebro ajusta su
  lectura por tipo y por tamaño de apuesta enfrentado.
- `holdem.py` / `holdem_brain.py` / `holdem_table.py` —
  el cerebro de **Texas Hold'em** (v1): equity de Hold'em
  (mejor 5 de 7), preflop en escala relativa y postflop en
  pot odds + margen, no-limit o pot-limit. Desde el
  contrato v2.10 el enchufe también sigue mesas HOLDEM y
  este cerebro las aconseja (ver §3.7).
- El resto del paquete (torneo, Mata Ases) viaja porque
  el motor es uno solo, pero **este servidor no lo
  sirve**: aquí corre el enchufe de Omaha cash y de
  Hold'em.

### 1.2 El receptor — `app_local/` (solo las piezas del enchufe)

- `feed_core.py` — el receptor del contrato (ver §3):
  mantiene por mesa el estado de la mano reconstruido
  evento a evento, la disciplina de secuencia, el
  interruptor de fuente (manual / prueba / externa), la
  foto de la mesa y el consejo. Reconstruye el
  `DecisionState` que el cerebro consume.
- `feed_union.py` — la UNIÓN MULTIALIMENTADOR (ver §4):
  junta los flujos de varias pantallas sobre la misma
  mesa, verifica en cruz los datos públicos y fusiona las
  cartas privadas de cada compañero.
- `feed_keys.py` — la llave de acceso, una por pantalla
  (ver §6).
- `feed_icm.py` — la plomería de la capa de torneo en el
  enchufe (ver §3.8): arma el contexto ICM desde el
  bloque `tournament` del snapshot (o el contexto por
  defecto) y aplica la puerta y los pisos a las
  decisiones de Hold'em en semántica no-limit. La
  matemática vive en el motor (`tournament_brain`).
- `link_config.py` — la configuración del enlace: el
  archivito `link_config.json` que dice quién es cada
  máquina (rol centro/cliente, dirección fija, pantalla,
  llave). Abrir y jugar, sin teclear direcciones.
- `gear_core.py` — las MARCHAS (gears) por asiento: la
  política con la que decide cada asiento del equipo. Las
  marchas firmadas tras los bancos de mesas bomba son:
  **SOLO = BASE_C1, PAREJA = SUELTO FIRMADO, TRÍO = BASE**,
  y viven en `data/gear_defaults.json`.
- `hand_recorder.py` — el grabador de manos reales: cada
  mano que pasa por el enchufe queda en
  `data/manos_reales.sqlite`. Es la materia prima de los
  perfiles de rival propios (ver §7).

### 1.3 El servidor — `feed_server.py`

La entrada de esta caja: un HTTP mínimo que sirve SOLO
las rutas del enchufe (ver §5), con la llave puesta. No
tiene interfaz web: cualquier otra ruta responde 404.

---

## 2. Cómo decide el cerebro

1. De los eventos recibidos, el receptor reconstruye la
   mano completa: cartas del héroe, board(s), pozo, stacks,
   quién apostó cuánto y en qué orden. La memoria de la
   mano (cuántas subidas enfrentó, su última acción, quién
   falta por actuar, cuánto lleva invertido) se deriva de
   la SECUENCIA ORDENADA de acciones, ciegas incluidas.
2. Con ese estado calcula la equity por Monte Carlo contra
   los rivales vivos — con las cartas conocidas de los
   compañeros como cartas reales y las de los compañeros
   retirados como cartas muertas — y decide: fold, check,
   call, bet o raise, con monto según la doctrina de
   tamaños del equipo (EXPRIMIR, no ahuyentar: la apuesta
   se gradúa por calle y por textura, no se regala ni se
   espanta sin motivo).
3. En mesas de **doble board** la equity va por board, con
   su scoop; en manos **bomba** (todos pagan la ciega
   multiplicada y se va directo al flop) el cerebro ya
   trae las marchas firmadas de ese mundo; en manos
   **pozo o fold** (ver §3.4) la mano tiene UNA sola
   decisión y el cerebro la toma con su regla propia.
4. La respuesta viaja en el cuerpo de la misma petición
   que dejó al héroe por actuar: acción, monto, equity,
   explicación completa. Ninguna decisión es una caja
   negra: cada consejo se puede auditar campo por campo.

**Disciplina de mejora (cómo se ganó su lugar cada
pieza).** Nada entra al cerebro por intuición: cada cambio
se mide en bancos pareados contra el cerebro anterior y
solo se adopta lo que firma mejoría (z ≥ +1.5 con efecto
mínimo, y validación en serie fresca donde el frente lo
exige). Lo que no firma queda apagado y declarado. Por eso
este cerebro es conservador: prefiere no tener una pieza
que tenerla sin medir.

---

## 3. Los datos que espera (el contrato del enchufe, v2.12)

El detalle normativo vive en `docs/` (en especial
`docs/conexion_emisor.md`, la especificación para quien
construye el emisor, y `docs/enchufe.md`, el contrato
completo). Esto es el resumen fiel.

### 3.1 Transporte

- `POST /api/feed/event`, un evento JSON por petición, a
  `http://<dirección-del-servidor>:8765`.
- En la caja rentada, TODO viaja por **HTTPS** (v2.12):
  certificado propio generado al instalar, con la IP
  como nombre válido; el cliente fija la huella SHA-256
  del certificado (la imprime el instalador) y solo
  confía en el servidor que la presente. Sin las
  variables `PLO6_TLS_CERT`/`PLO6_TLS_KEY` el servidor
  sirve HTTP como antes (la copia local no cambia); con
  las variables puestas y archivos que no cargan, el
  arranque falla — nada de caer en silencio a HTTP.
- El consejo regresa en la RESPUESTA de la misma petición
  cuando el evento deja a un héroe por actuar. También se
  puede consultar: `GET /api/feed/advice` y
  `GET /api/feed/state` (con llave).

### 3.2 Campos comunes de cada evento

| Campo | Qué es |
|---|---|
| `table` | El número de la mesa en el servidor (entero). Se acepta el alias `table_id`. |
| `session` | El nombre de la sesión del emisor (texto). Alias aceptado: `session_id`. Si llegan los dos, manda el canónico. |
| `seq` | El correlativo del evento DENTRO de su flujo: 1, 2, 3… sin saltos. |
| `type` | Uno de los seis tipos de §3.3. |
| `source_screen` | El nombre de la pantalla que manda (su letra). En el servidor del equipo es OBLIGATORIO y debe ser el de su llave. |

Disciplina de flujo: un evento fuera de orden se rechaza
SIN consumirse (`SEQ_FUERA_DE_ORDEN`) y el bueno puede
entrar después; un `seq` repetido es idempotente (se
reconoce como duplicado y no se reaplica). Al abrir o
reabrir, cada pantalla manda primero su `snapshot`
completo: es la vía de resincronización de la mesa.

### 3.3 Los seis tipos de evento

1. `snapshot` — la foto completa de la mesa: variante,
   ciega grande, los asientos (quién es «yo», quién es
   «compañero», quién es rival; stacks) y la mano en curso
   si la hay. En el snapshot viajan también los datos
   lentos (§3.5) y las reglas especiales de la mesa
   (§3.4).
2. `hand_start` — empieza una mano: su `hand_id`, el botón
   y su `hand_kind` (§3.4).
3. `hero_cards` — las cartas del jugador de ESA pantalla.
4. `board` — las cartas de una calle (flop/turn/river; en
   doble board, los dos boards).
5. `action` — una acción de un asiento. **Convención de
   montos, la única**: en `call` el monto es lo que el
   jugador AÑADE; en `bet`/`raise` es el TOTAL de la calle;
   en `post` (ciegas y posteos de bomba) es lo que pone.
   De esta secuencia ordenada sale todo: pozo, `to_call`,
   lo comprometido por cada quien y la memoria de subidas.
6. `hand_end` — cierra la mano (quién ganó qué); al
   cerrarla, el receptor contrasta el tipo declarado de la
   mano contra su patrón real y deja la alarma visible si
   no cuadran.

### 3.4 Los tipos de mano (`hand_kind`)

El rótulo manda; el patrón es la alarma. El rótulo sale de
la regla que la sala anuncia, no de cómo se jugó la mano.

- `normal` — la mano de siempre, con su ronda preflop.
- `bomba` — todos pagan la ciega multiplicada (×3, ×5, ×10,
  lo que diga la mesa) y se va directo al flop; desde el
  flop las apuestas son normales. Hay mesas que son bomba
  SIEMPRE (cada mano): la regla de la mesa lo declara con
  `"every": 1` y, si a una mano le falta el rótulo, su tipo
  sale de la regla declarada de la mesa — nunca de un
  «normal» por defecto.
- `pozo_fold` — cada N manos: todos postean lo mismo y en
  el flop cada quien paga EL POZO o se retira, una sola
  vez; después el turn y el river se abren solos, sin
  apuestas. Su decisión es binaria y tiene regla propia:
  pagar P con k pagadores totales deja un pozo final de
  (k+1)·P, así que la equity de equilibrio es **1/(k+1)**
  (2 pagadores → 33%, 3 → 25%); el cerebro estima cuántos
  de los que faltan pagarán (la mitad, supuesto v1
  declarado en la explicación) y exige además un margen de
  seguridad de 0.03 sobre el umbral.

Las reglas especiales de la mesa pueden declararse en el
snapshot: `special_hands: {"bomba": {"every": 10,
"multiplier": 5}, "pozo_fold": {"every": 5}}`.

### 3.5 Los datos lentos (por jugador, desde el día uno)

En el snapshot, cada asiento puede traer:

- `player_id` — el identificador del jugador en la sala.
  Es LA identidad (único, no cambia); el apodo es un
  atributo. Con él se construye nuestra propia base de
  rivales.
- `name` — el apodo visible.
- `stats` — las estadísticas que la sala muestra de ese
  jugador (VPIP, PFR, fold a 3-bet, c-bet, fold a c-bet,
  % de 3-bet…), **tal cual las muestra la sala: con su
  rótulo propio y con el NÚMERO DE MANOS que las respalda**
  (el denominador). El emisor nunca interpreta ni
  renombra; el mapeo a nuestros tipos de rival se hace de
  este lado.
- `status` — conectado / desconectado / sitting out.

**Estado honesto:** estos datos ya se capturan y se
guardan; el consejo en vivo TODAVÍA no los consume como
entrada directa. Es la capa siguiente (la «versión más
alta» del cerebro: leer a ESTE rival desde SU historial en
vez de rangos de población), y entrará en pasos medidos.
La captura no puede esperar: el historial no se puede
reconstruir después.

### 3.6 Lo que NO se pide

- Nada de dinero ni pesos: todo el sistema trabaja en
  fichas, con las ciegas como referencia.
- Las cartas de los rivales que no se mostraron: no
  existen para el cerebro.
- Interpretaciones del emisor: el emisor reporta lo que la
  sala muestra, con sus rótulos; interpretar es de este
  lado.

### 3.7 Texas Hold'em (v2.9)

El mismo enchufe espera mesas de Hold'em: la mesa se crea
con la variante `"HOLDEM"` y se alimenta con los mismos
seis eventos y la misma convención de montos. Cambia lo
del juego, nada del transporte:

- `hero_cards` trae **2 cartas**; el board es el de
  siempre (3/1/1) y la mano es la mejor 5 de 7.
- La mesa es **NO-LIMIT por defecto**: la sesión acepta
  subidas por encima del tope pot-limit (el shove entra
  tal cual) y lo expone como `bet_limit` en su foto. Una
  mesa pot-limit de Hold'em se declara al crearla.
- El consejo lo da el **cerebro de Hold'em**
  (`holdem_brain`), con su estado propio; el ack trae
  `variant: "HOLDEM"`, `bet_limit` y `holdem_profile`.
- Los compañeros no son oponentes para ese cerebro: sus
  cartas conocidas entran como **cartas muertas** de la
  simulación (fuera del mazo: ni rivales ni board).
- La marcha del asiento se traduce a su perfil (fotos
  base → EQUILIBRADO; fotos sueltas → AGRESIVO),
  declarado sin medir, como ese cerebro entero (v1).
- Bomba y pozo o fold se etiquetan igual; el pozo
  calcula su cuenta con la equity de Hold'em.
- **Torneo (MTT)**: con `format: "torneo"` la mesa se
  sigue igual que cash, en Hold'em y en Omaha. La
  **subida de nivel** se aplica por snapshot: la ciega
  grande de la mesa es su nivel vigente y un snapshot
  entre manos con la ciega nueva la cambia (el acuse lo
  confirma con `blind_level_changed`) — solo en torneo
  y solo hacia arriba (corrección A-108). La capa de
  estrategia de torneo vive en §3.8.

### 3.8 La capa de torneo: ICM y burbuja (v2.10)

En una mesa de torneo (Omaha de board sencillo o
Hold'em), el consejo pasa por la capa de torneo del
proyecto (`tournament_brain`, la misma del programa
local) cuando el snapshot declara el bloque
`"tournament"`:

```json
{"players_remaining": 4, "places_paid": 3,
 "prizes_buyins": [3.0, 1.8, 1.2]}
```

- La **puerta ICM de igualar**: si igualar compromete
  ≥40% del stack del héroe o es all-in, el precio se
  juzga en equity de premio (ICM de Malmuth-Harville
  sobre los stacks de la mesa y los premios declarados),
  no en fichas. El consejo trae `tournament.icm` con la
  cuenta completa: `q_star` (la equity de equilibrio en
  premio), `pot_odds`, `commit_frac` y `bubble`.
- Los **pisos de stack corto**: empuje (≤12 BB) y
  desesperación (≤4 BB), con sus ajustes declarados en
  `tournament.adjustments`.
- **Sin bloque declarado**, el modelo de torneo sigue
  funcional con su contexto por defecto
  (ganador-se-lleva-todo sobre la mesa): q* se reduce
  exactamente a las pot odds y los pisos quedan armados;
  el consejo lo marca `tournament.contexto:
  "por_defecto"` (con bloque: `"declarado"`).
- **No cubre doble board** (la capa es de board
  sencillo): una mesa *_DB de torneo recibe el consejo
  de cash y una nota que lo declara. El modo pozo o fold
  tampoco pasa por la capa.
- En Hold'em la puerta y los pisos se aplican en
  semántica no-limit (empujar = all-in) con las mismas
  constantes y la misma cuenta ICM, vía
  `app_local/feed_icm.py`.

---

## 4. La unión de varias pantallas

Cada jugador ve solo sus cartas; lo público (board,
acciones, botón, stacks) lo ven todos. Por eso la regla
del equipo es **todos reportan todo**: cada pantalla manda
el flujo completo desde su máquina, firmado con su
`source_screen`.

El servidor agrupa los flujos por mesa y:

- Cada flujo lleva su propia disciplina de `seq`.
- Los datos públicos se identifican por su lugar en la
  mano y se VOTAN por huella: lo que dos pantallas
  reportan igual se aplica una sola vez; con 3+ pantallas
  un dato espera mayoría de 2; si nadie alcanza dos, entra
  el primero y el resto queda como ALARMA visible en la
  foto (`feed.union`), nunca en silencio.
- Las cartas privadas se fusionan: las de cada pantalla se
  vuelven las cartas conocidas de su asiento para el
  consejo de los demás.
- El consejo de cada pantalla viaja en la respuesta de SUS
  eventos, calculado para SU asiento con las cartas de los
  compañeros como conocidas.

**Límites declarados de la unión v1:** si una mayoría
tardía contradice un dato ya aplicado, no se reescribe la
mano (la vía de reparación es el snapshot); una pantalla
que entra a media mano sin snapshot puede votar en
lugares equivocados (disciplina del emisor: abrir siempre
con snapshot); los asientos se identifican por la
numeración común de la sala — el remapeo por `player_id`
está capturado pero aún no se usa para remapear; el GET
de consejo devuelve el del «yo» canónico (el de cada
pantalla va en sus respuestas).

---

## 5. Cómo está almacenado

Todo vive junto al programa, en archivos propios — no hay
base de datos externa ni servicio alguno:

| Archivo | Qué guarda |
|---|---|
| `data/tables.sqlite` | Las mesas del servidor (la crea `--crear-mesa`). |
| `data/manos_reales.sqlite` | TODAS las manos que pasaron por el enchufe: la base de manos reales y de perfiles de rival. |
| `data/feed_config.json` | El interruptor de fuente por mesa (`{"tables": {"1": "externa"}}`). |
| `data/feed_bitacora.jsonl` | La bitácora de eventos y notas del receptor (incluye las alarmas de patrón y de unión). |
| `data/gear_config.json` | Las marchas por asiento si se ajustan sobre los defaults. |
| `data/gear_defaults.json` | Las marchas FIRMADAS del equipo (vienen en el repo). |
| `feed_keys.json` | Las llaves de las pantallas. **NUNCA se sube a este repositorio**: se genera en la caja con `--generar-llaves` y vive solo ahí. |

Las rutas se pueden mover con las variables de entorno
`PLO6_TABLES_DB`, `PLO6_HANDS_DB`, `PLO6_FEED_CONFIG`,
`PLO6_FEED_LOG`, `PLO6_GEARS_CONFIG`, `PLO6_FEED_KEYS`,
`PLO6_LINK_CONFIG`, `PLO6_HOST`, `PLO6_PORT` y
`PLO6_FEED_ADVICE_SIMS`.

Si un día se cambia de servidor, se migran estos archivos
y el cerebro sigue con su memoria: mesas, manos y perfiles
viajan con ellos.

---

## 6. La llave y la seguridad de la caja

- Cada pantalla tiene SU llave secreta (32 caracteres,
  aleatoria), y la llave está **amarrada a su pantalla**:
  el `source_screen` de cada evento debe ser el de la
  llave. Rechazos: sin llave o inventada → 401
  `LLAVE_INVALIDA`; evento sin pantalla → 400
  `FALTA_PANTALLA`; llave de otra pantalla → 403
  `LLAVE_DE_OTRA_PANTALLA`. Las lecturas (state/advice)
  también piden la llave.
- La llave viaja en el encabezado `X-Feed-Key` o en el
  campo `feed_key` del cuerpo. Cada extractor guarda la
  suya en su `link_config.json` (campo `llave`) y la manda
  solo: nadie la teclea al jugar.
- Archivo de llaves roto → el enchufe se CIERRA completo
  (503 `LLAVES_ROTAS`): falla cerrado, nunca abierto.
- En esta caja solo existe el enchufe: no hay interfaz ni
  más rutas que las de §3.1 y `GET /salud` (que no dice
  nada más que «estoy vivo»).
- La copia local del programa (Sistema_Omaha) no lleva
  archivo de llaves y funciona como siempre, sin candado.

## 7. Operación

Instalación y arranque: `LEEME-SERVIDOR.md` (en esta misma
carpeta). En corto:

```bash
python3 feed_server.py --crear-mesa "Mesa del equipo"   # una vez
python3 feed_server.py --generar-llaves A B C           # una vez
python3 feed_server.py                                   # a escuchar
```

En producción corre como servicio (unidad `cerebro.service`
incluida): si la caja se reinicia, el cerebro vuelve solo.
Al arrancar anuncia su modo: con llaves, imprime «Enchufe
protegido: N llave(s)»; sin llaves, avisa en voz alta que
el enchufe está abierto.

**Cómo fluyen las versiones.** El laboratorio es el
repositorio hermano **Sistema_Omaha** (el programa local
completo, instalable en Windows, con el que se juega y se
prueba en casa). Lo que ahí se prueba y se firma, se trae
a este repositorio como paquete del servidor y se
despliega en la caja. Este repo es la fuente del cerebro
REAL: lo que aquí está, es lo que corre.

**Plan B.** Si el proveedor falla una noche, el mismo
cerebro puede correr en la PC de un jugador como centro de
una red privada (Tailscale), sin reconstruir nada: la guía
está en `docs/guia_red_privada.md`.

## 8. Estado y verificación (al 2026-11-30)

- Contrato del enchufe: **v2.10** (alias de campos, tipos
  de mano, modo pozo, unión multipantalla, datos lentos,
  llave por pantalla, mesas HOLDEM con su cerebro y la
  capa ICM/burbuja en el consejo de torneo, §3.8).
- El corte del servidor se verificó por EQUIVALENCIA
  contra el programa completo: la misma corriente de
  eventos produce en los dos el mismo consejo (acción,
  monto y equity) y la misma foto final de la mano.
- Suite completa del proyecto: 1329 pruebas, 1 saltada —
  incluye las del receptor, la unión, el enlace, este
  servidor y la capa de torneo (7 pruebas nuevas, con la
  q* de la burbuja calculada a mano antes de correr:
  0.4489 contra 0.4488 del código).
- Auditorías HTTP reales contra el servidor: 9/9 en el
  candado (sin llave, llave ajena, ruta cerrada, llave
  correcta por encabezado y por cuerpo).
- **Actualización v2.12 (2026-12-01)**: todo el servicio
  de la caja viaja por HTTPS con certificado propio —
  decisión del Ingeniero, porque por el login del panel
  viajan contraseñas —. El instalador lo genera una sola
  vez (nunca lo regenera: su huella queda fijada en la
  app de cada jugador) y la unidad de systemd pasa las
  rutas al servidor (`PLO6_TLS_CERT`/`PLO6_TLS_KEY`).
  Pruebas: `tests/test_feed_server_tls.py` — sin las
  variables, HTTP de siempre; con certificado, HTTPS y
  el certificado servido es exactamente ese (huella
  comparada); con rutas TLS rotas, el arranque falla con
  mensaje claro.

## 9. Lo que falta (declarado, no escondido)

- El consejo en vivo aún no consume las estadísticas ni el
  historial de cada rival (se capturan desde el día uno;
  su consumo entra en pasos medidos, como todo aquí).
- La unión no remapea asientos por `player_id` todavía.
- El consejo por asiento se pide en las respuestas de cada
  pantalla; el GET de consejo es el del «yo» canónico.
- El supuesto v1 del modo pozo (la mitad de los que faltan
  pagan) y su margen de 0.03 están declarados en cada
  explicación, listos para medirse y ajustarse con datos
  reales.
- El cerebro de Hold'em es una **v1 sin medir en bancos**
  (porta la filosofía del de Omaha; sus desplazamientos
  por posición vienen de Omaha sin medir en Hold'em) y la
  traducción de marchas a sus perfiles también está
  declarada sin medir. El enchufe lo sirve y lo verifica;
  su calibración es trabajo pendiente, como manda la
  disciplina de la casa.
- La capa ICM en Hold'em replica la puerta y los pisos
  de Omaha en semántica no-limit con las mismas
  constantes, **sin medición propia**; y su cuenta de
  premio usa los stacks de la mesa como el campo (la
  aproximación declarada de la capa: el campo completo
  del torneo solo manda en la bandera de burbuja).

---

## Apéndice — mapa de archivos de este repositorio

**En la raíz:**

| Archivo | Qué es |
|---|---|
| `feed_server.py` | LA ENTRADA: el servidor HTTP que solo sirve el enchufe. Aquí se arranca todo. |
| `panel.html` | La página del Super Panel (una sola, vanilla): login del admin, conectados, usuarios, mesa (con «Mesas activas — cartas en vivo»), estadísticas y Mi perfil, con barra inferior siempre visible. |
| `README.md` | Este informe. |
| `LEEME-SERVIDOR.md` | Instalación y arranque en la caja, paso a paso. |
| `iniciar-servidor.sh` | Arranque a mano. |
| `cerebro.service` | La unidad de systemd: arranque automático y resurrección si el proceso cae. |

**`app_local/` — las piezas del enchufe:**

| Archivo | Qué es |
|---|---|
| `feed_core.py` | El receptor del contrato: reconstruye la mano y pide el consejo. |
| `feed_union.py` | La unión de varias pantallas sobre la misma mesa. |
| `feed_keys.py` | La llave por pantalla y sus rechazos. |
| `feed_icm.py` | La plomería de la capa ICM/burbuja en el enchufe (§3.8). |
| `panel_core.py` | El Super Panel sin HTTP: usuarios con hash, sesiones de jugador, presencia, asignaciones (automática por conexión y manual del admin), atribución de manos y estadísticas bb/100. Su base (`panel.sqlite`) y su configuración nacen en la caja, nunca en el repo. |
| `link_config.py` | El archivito de enlace de cada máquina (rol, dirección, pantalla, llave). |
| `gear_core.py` | Las marchas por asiento. |
| `hand_recorder.py` | El grabador de manos reales. |

**`src/plo6_engine/` — el motor:** la decisión vive en
`brain.py` (y `db_brains.py` para doble board); la equity
en `cards.py`, `evaluator.py` y `simulator.py`; el equipo
en `team_policy.py`, `team.py` y `trio_coord.py`; los
tipos de rival en `opponents.py` y `brain_opponents.py`;
la mesa y su estado en `tables.py` y `table_session.py`;
el cerebro de Hold'em en `holdem_brain.py`, con su equity
en `holdem.py`. El resto del paquete (torneo, Mata Ases)
viaja porque el motor es uno solo; este servidor no lo
sirve.

**`data/`:** `gear_defaults.json` — las marchas firmadas
del equipo. Los demás archivos de datos (mesas, manos,
llaves) nacen en la caja al instalar, no en el repo.

**`docs/` — el detalle:**

| Documento | Qué es |
|---|---|
| `conexion_emisor.md` | LA especificación para quien construye el extractor. |
| `enchufe.md` | El contrato normativo completo, versión por versión. |
| `ejemplo_mano.md` | Una mano completa: de los eventos al consejo. |
| `union_multialimentador.md` | El diseño de la unión de pantallas. |
| `mapeo_campos_cerebro.md` | Campo por campo: qué dato alimenta qué parte del cerebro. |
| `peticion_alimentador.md` | La petición original al extractor (qué se le pide y qué no). |
| `peticion_tipos_de_mano.md` | La petición del rótulo de tipo de mano. |
| `guia_servidor_rentado.md` | La guía de contratación e instalación del servidor. |
| `guia_red_privada.md` | El plan B: la red privada si el proveedor falla. |
| `auditoria_conexion_2026-11-30.md` | El acta de la auditoría de la conexión. |
| `panel_administrador.md` | La especificación del Super Panel: cómo funciona. |
| `puente_cc.md` | El puente CC: del consejo del cerebro a la mesa como SCAction. |
| `panel_super_reporte.md` | El reporte de construcción del Super Panel v1: activación, flujo en dos direcciones, pruebas con números y límites declarados. |

---

*Este README es el informe del cerebro-servidor. El
detalle normativo del contrato está en `docs/`; el
historial completo de diseño, bancos y mediciones vive en
el proyecto principal (repositorio hermano Sistema_Omaha,
carpeta `docs/`).*
