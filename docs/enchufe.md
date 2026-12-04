# El enchufe de datos — contrato para tu alimentador

**Este documento es la especificación de TU lado.** El programa local
(plo6-engine) ya tiene construido el receptor: un «enchufe» por donde
un sistema externo — el tuyo, el que lee las cartas — empuja el estado
de la mesa evento por evento, y el programa lo valida, lo sigue con su
sesión de mano y, cuando es el turno del héroe, responde con el
consejo de su cerebro. Tu extractor NO vive aquí ni se construye
aquí: aquí solo está el receptor y este contrato.

Si tu alimentador cumple este documento al pie de la letra, conectarlo
es cuestión de minutos: apuntas tus eventos a una dirección local,
enciendes el interruptor de la mesa en «externa», y el programa
empieza a seguir la mesa y a aconsejar.

**Contrato v2 (2026-11-05).** Novedad sobre la v1: el `snapshot`
declara la mesa completa con el **descriptor de mesa** (variante,
boards, formato cash o torneo y las ciegas en fichas — sección
5.1). Alcance de la v2 al nacer: solo PLO5, cash y torneo MTT;
las actualizaciones v2.1–v2.3 (abajo) ampliaron el alcance.
Todo lo de la v1 sigue válido: `big_blind` continúa aceptado
como alias de la `bb` del descriptor.

**Actualización v2.1 (2026-11-05, orden del usuario: «hay que ir
haciendo también el seis»).** El receptor acepta también **PLO6 de
board sencillo**: `variant: "PLO6"` con `boards: 1`, en cash y en
torneo, con la misma disciplina de siempre — la mesa registrada
manda, el snapshot contradictorio se rechaza sin tocar el estado,
`hero_cards` trae **6 cartas** y el consejo sale del cerebro en
modo 6 cartas. La integración completa está asentada en
`docs/plo6_sencillo.md`.

**Actualización v2.3 (2026-11-09 — DOBLE BOARD integrado).** El
receptor acepta también las mesas de doble board: `variant:
"PLO6_DB"` o `"PLO5_DB"` con `boards: 2`, en cash y en torneo.
Las reglas nuevas, en corto (detalle en la sección 5.9 y en
`docs/plo6_doble.md` — §2 detección y enrutado, §3–§4 board
robusto y avance de calle): el descriptor declara `boards: 2`; el
evento `board` trae **las dos listas por separado** en el campo
`boards` (`[[...],[...]]`, en el mismo orden que la mesa las
muestra); el `snapshot` con mano trae `hand.boards` con las dos
listas; la validación de duplicadas corre sobre **las 10 cartas
de ambos boards + las manos conocidas**; y el consejo del ack
(con `double_board: true`) expone la equity POR BOARD y el
`scoop`. `VARIANTE_NO_SOPORTADA` queda solo para lo no soportado
de verdad: una variante fuera del motor (p. ej. `PLO7`), un
`boards` que no es 1 ni 2, o un conteo de boards que la mesa
registrada no sigue (`boards: 2` en una mesa sencilla,
`boards: 1` en una DB).

**Actualización v2.4 (2026-11-30, pedido del Ingeniero: su
emisor entra sin traducir nombres).** El receptor acepta dos
alias en los campos comunes: `session_id` vale por `session` y
`table_id` vale por `table`, **cuando el campo canónico no
viene**; si vienen los dos, el canónico manda. La normalización
ocurre a la entrada de `apply_event`, así que validación,
bitácora y grabador de manos ven siempre los nombres del
contrato. Todo lo demás queda igual. (Regresión:
`test_alias_session_id_y_table_id_entran_sin_traducir` y
`test_alias_no_pisa_al_canonico` en `tests/test_feed.py`.)

**Actualización v2.5 (2026-11-30 — tipos de mano, datos
lentos y modo pozo o fold; petición de tipos en
`docs/peticion_tipos_de_mano.md`).** Cuatro novedades:

1. **Tipo de mano.** `hand_start` (y el `hand` del snapshot)
   aceptan `hand_kind`: `"normal"`, `"bomba"` o `"pozo_fold"`.
   La etiqueta manda; una etiqueta no reconocida NO se
   rechaza: la mano corre como «normal», el crudo queda
   visible en la foto (`hand_kind_raw`) y anotado en la
   bitácora, para clasificarlo después. Sin etiqueta, suple
   la regla declarada de la mesa SOLO si declara un tipo y es
   permanente (`every: 1` o `"todas"`).
2. **Regla de la mesa.** El `snapshot` puede declarar
   `special_hands` (p. ej. `{"bomba": {"every": 10,
   "multiplier": 5}}`): se guarda tal cual y viaja en la
   foto del enchufe.
3. **Datos lentos del jugador.** Cada asiento del `snapshot`
   puede traer `player_id`, `stats` (las estadísticas CRUDAS
   de la sala, con su etiqueta y su denominador) y `status`
   (conectado/desconectado/sentado fuera). Se capturan tal
   cual por asiento y viajan en la foto (`players`); el
   cerebro aún no los consume en vivo — la captura es desde
   el día uno porque el historial no se reconstruye.
4. **Modo pozo o fold.** Con `hand_kind: "pozo_fold"`, el
   consejo del flop es BINARIO: pagar el pozo (`CALL` si ya
   hay pago que igualar, `BET` por el bote si el héroe paga
   primero) o `FOLD` — nunca `RAISE` ni `CHECK`. La cuenta
   viaja en la explicación: pagar P con k pagadores en total
   deja el bote en (k+1)·P; el equilibrio es equity ≥
   1/(k+1), con margen de seguridad de 0.03 (v1). De los que
   faltan por decidir se supone que paga la mitad (v1, a
   medir) y la equity se simula contra todos los rivales
   vivos. Fuera del flop no hay consejo: el preflop es
   posteo forzado y el turn/river se abren solos (el consejo
   responde `available: false` con la nota).
   Al cierre de CADA mano, la foto trae `pattern_check`: la
   etiqueta declarada contra el patrón observado (subidas en
   un flop pozo, acciones en turn/river pozo, acciones
   voluntarias preflop en una bomba, o un patrón que parece
   pozo sin etiqueta). Es ALARMA visible, nunca bloqueo.
   (Regresión: los tests `test_hand_kind_*`, `test_pozo_*`,
   `test_patron_*` y `test_snapshot_captura_datos_lentos_*`
   en `tests/test_feed.py`.)

**Actualización v2.6 (2026-11-30 — UNIÓN MULTIALIMENTADOR
construida; diseño en `docs/union_multialimentador.md`).**
Un evento con `source_screen` entra por la unión: varias
pantallas alimentan la MISMA mesa, cada una con su `session`
y su `seq` propios. La unión habla con el receptor de
siempre por una sola sesión canónica (la de la primera
pantalla) y le pasa cada dato depurado UNA sola vez. El
«yo» canónico es el de la primera pantalla; los demás
héroes de pantalla entran como «compañero» y sus cartas
privadas se fusionan como `known_cards` de su asiento. Cada
dato público se vota por huella entre pantallas: con 2 y
discrepancia manda la primera versión y la otra queda como
ALARMA; con 3+, el dato espera a la mayoría de 2 (ack
`union_pending`). Las alarmas y el estado de la unión
viajan en la foto (`feed.union`); sin `source_screen`, la
foto ni siquiera trae ese bloque y el camino es el de
siempre, bit a bit. El consejo de cada pantalla viaja en el
ack de SUS eventos, calculado para SU asiento. Límites
declarados de la v1: no repara una versión ya aplicada que
una mayoría tardía contradiga (la vía es el `snapshot`), no
re-mapea asientos por `player_id` (usa la numeración común
de la sala) y el `GET /api/feed/advice` sigue dando el
consejo del «yo» canónico. (Regresión:
`tests/test_feed_union.py`, 6 tests.)

**Actualización v2.2 (2026-11-05, decisión expresa del usuario:
«blindar el receptor»).** El `hand_start` queda **blindado**: si
algún asiento **ocupado** llega con el stack vivo en **0 exacto**,
el evento se rechaza con el código nuevo **`ASIENTO_SIN_FICHAS`**
(409) y el estado queda intacto, como todo rechazo. Un asiento en
0 no puede actuar en absoluto — nunca es su turno, su ciega jamás
se postea y la «mano» sería una farsa sin bote (la «mano
fantasma» de la anomalía A-017, cuyo hallazgo sobre el receptor
cierra esta decisión). La puerta es sobre el **0 exacto**: un
stack corto pero mayor que 0 **sí** abre la mano (puede postear
parcial, all-in: caso legal). El `snapshot` **no** se bloquea:
sigue siendo la vía de recarga y recuperación — antes de abrir
mano con un quebrado, resincroniza con un `snapshot` (la sesión
se reinicia con los stacks registrados de la mesa) o levanta al
asiento en el programa. Detalle en la sección 5.3 y en la tabla
de errores (sección 7).

**Sustitución (2026-12-03, vivo, decisión de Hugo).** El
blindaje v2.2 queda **sustituido**: un asiento ocupado en 0 ya
**no** bloquea la mano. En vivo se vio que el 0 pasa (el que
queda sin fichas no recibe cartas y se queda sentado ~30 s para
recomprar) y que el blindaje paraba TODA la mesa por un asiento
(mesa roomid 15084276, mano #496). La mano se abre, el asiento
en 0 simplemente no actúa (la sesión nunca le da el turno) y se
reevalúa cada mano: el ingestor resincroniza los stacks vivos
desde DealerInfoRSP.start_info antes de cada mano. El código
`ASIENTO_SIN_FICHAS` ya no se emite.

**Actualización v2.9 (2026-11-30, pedido del Ingeniero:
«no pusiste en el enchufe lo de Hold'em»).** El receptor
sigue también mesas de **Texas Hold'em**: `variant:
"HOLDEM"` con `boards: 1`, en cash y en torneo. Lo que
cambia frente a Omaha, completo:

- `hero_cards` trae **2 cartas**. El board es el de
  siempre (3/1/1) y la mejor mano es la mejor 5 de 7.
- La mesa es **NO-LIMIT por defecto**: una subida por
  encima del tope pot-limit (un shove all-in) se registra
  como en la sala, no se rechaza. La sesión lo expone como
  `bet_limit` en su foto; una mesa puede declarar
  `"bet_limit": "POT_LIMIT"` al crearla si la sala es
  pot-limit.
- El consejo lo da **el cerebro de Hold'em**
  (`holdem_brain`), no el de Omaha: el ack trae `variant:
  "HOLDEM"`, `bet_limit` y `holdem_profile`. Ese cerebro
  es una v1 honesta: porta la filosofía del de Omaha
  (escala relativa preflop, pot odds + margen postflop)
  pero **no está medido en bancos** como el de Omaha —
  declarado, no escondido.
- **Equipo**: el cerebro de Hold'em no tiene capa de
  equipo; las cartas conocidas de los compañeros entran
  como **cartas muertas** de su simulación (ni un rival
  puede tenerlas ni pueden salir en el board) y los
  asientos «compañero» no cuentan como oponentes.
- **Marchas**: la marcha del asiento se traduce al
  perfil de ese cerebro (BASE_C1/BASE → EQUILIBRADO,
  SUELTO/MUY_SUELTO → AGRESIVO), declarado sin medir.
- **Bomba y pozo o fold** funcionan igual: la bomba es
  posteos y flop directo; el pozo calcula su cuenta de
  siempre (equilibrio 1/(k+1) + margen) con la equity de
  Hold'em.
- **Torneo (MTT), en Hold'em y en Omaha**: el descriptor
  declara `format: "torneo"` y la mesa se sigue igual que
  una de cash. Y la **subida de nivel** quedó cerrada en
  esta misma versión para TODAS las variantes: la ciega
  grande de la mesa es su nivel vigente, y un snapshot
  entre manos que declara la ciega nueva la aplica como
  cambio de nivel (`blind_level_changed` en el detalle
  del acuse) en vez de rebotar como contradicción — solo
  con formato «torneo» y solo si la ciega SUBE (precisión
  A-108, sección 5.1). Lo
  que el enchufe NO trae — para ninguna variante — es la
  capa de estrategia de torneo (ICM, burbuja): el consejo
  es el del cerebro de cash con los stacks y el nivel
  reales, declarado.
- La unión multipantalla y la llave no cambian: son las
  mismas para todas las variantes.

(Regresión: `tests/test_feed_holdem.py`, 12 tests;
auditoría HTTP real contra el servidor standalone con
una mesa HOLDEM: 7/7, incluido el shove del rival.)

**Actualización v2.10 (2026-11-30, pedido del Ingeniero:
la capa ICM y la burbuja).** Lo que la v2.9 declaró fuera
— la estrategia de torneo — entra en esta versión, para
Omaha de board sencillo (PLO5/PLO6) y para Hold'em:

- **El dato que faltaba viaja en el snapshot**: el bloque
  `tournament` con `players_remaining` (cuántos quedan en
  TODO el torneo), `places_paid` (cuántos cobran) y
  `prizes_buyins` (premio por lugar, en buy-ins: p. ej.
  `[3.0, 1.8, 1.2]`). Es un dato lento de la mesa, como
  `special_hands`: cada snapshot que lo trae lo REEMPLAZA
  (el campo cambia al caer un jugador — re-decláralo en el
  snapshot siguiente a cada eliminación); un `null`
  explícito lo retira; si no es un objeto, el snapshot se
  rechaza (`DESCRIPTOR_INVALIDO`). Queda visible en el
  estado del enchufe como `feed.tournament`.
- **Con el bloque, el consejo pasa por la capa de torneo**
  (la misma del programa local, `tournament_brain`): la
  **puerta ICM de igualar** (si igualar compromete ≥40%
  del stack o es all-in, el precio se juzga en equity de
  premio: el consejo trae `tournament.icm` con `q_star`,
  `pot_odds`, `commit_frac` y `bubble`), el **piso de
  empuje** (≤12 BB) y el de **desesperación** (≤4 BB). El
  consejo lo declara en `tournament` (tier, ajustes y la
  cuenta) con `contexto: "declarado"`.
- **Sin bloque, el modelo de torneo sigue funcional**
  (decisión del Ingeniero): rige un contexto por defecto
  ganador-se-lleva-todo sobre la mesa — premio único, con
  lo que q* se reduce exactamente a las pot odds (la
  puerta no aprieta) y los pisos quedan armados con los
  stacks reales. El consejo lo marca
  `contexto: "por_defecto"`. En mesa de cash no hay capa
  en ningún caso.
- **Doble board**: la capa no lo cubre (la interfaz de la
  capa es de board sencillo); una mesa *_DB de torneo se
  aconseja con el cerebro cash y el consejo lo declara en
  `tournament_note`. El modo pozo o fold tampoco pasa por
  la capa: su cuenta es la del formato.
- **Aproximación declarada** (la de la capa local): la
  equity de premio se calcula con los stacks DE LA MESA
  como el campo; `players_remaining`/`places_paid`
  mandan en la bandera de burbuja. Las constantes de la
  capa se midieron en el modo torneo local de PLO5; en
  Hold'em la puerta y los pisos se replican en semántica
  no-limit con las mismas constantes y la misma cuenta,
  sin medición propia todavía.

(Regresión: `tests/test_feed_icm.py`, 7 tests — la burbuja
de Omaha y la de Hold'em foldean por ICM lo que las pot
odds igualan, con la q* calculada a mano antes de correr:
0.4489 contra 0.4488 del código en Omaha.)

---

## 1. Transporte

- **HTTP local con JSON**, contra el servidor del programa:
  `http://127.0.0.1:8765` (el puerto que use tu copia; si arrancas el
  servidor con otro puerto, es ese).
- Es el mismo patrón que la sincronía entre computadoras que el
  programa ya usa y ya está probada en bancos: no hace falta ningún
  protocolo nuevo, ninguna librería, ningún socket crudo.
- Tu alimentador corre en la MISMA computadora que el programa (o en
  otra de la red local si el servidor se arrancó con `--host`).

### Endpoints

| Método y ruta | Para qué |
|---|---|
| `POST /api/feed/event` | Empujar UN evento del contrato (sección 3). |
| `GET /api/feed/state?table=N` | Estado del enchufe de la mesa + foto completa + consejo si es turno del héroe. |
| `GET /api/feed/advice?table=N&sims=2000` | El consejo del héroe, recalculado en el momento (solo si es su turno y se conocen sus cartas). |
| `GET /api/feed/source?table=N` | Ver el interruptor de fuente de la mesa. |
| `POST /api/feed/source` | Mover el interruptor: `{"table": N, "mode": "externa"}`. Normalmente se mueve en la pantalla del programa; el endpoint existe para automatizar. |

## 2. El interruptor de fuente (tres modos)

Cada mesa tiene su propia fuente de datos, visible en la foto de
estado (`feed.mode`) y en la sección «Mesas» del programa:

- **`manual`** (el default): el enchufe está APAGADO. Todo evento
  externo se rechaza con `FUENTE_NO_ACTIVA` y el programa se comporta
  exactamente como siempre. Así arranca todo si no tocas nada.
- **`prueba`**: manda el alimentador sintético INTERNO del programa
  (juega manos legales inventadas, sin parar). Los eventos externos
  se rechazan con `FUENTE_EN_PRUEBA`. Sirve para probar el programa
  sin tu alimentador.
- **`externa`**: el enchufe acepta TUS eventos. Solo en este modo tu
  alimentador puede empujar.

Cambiar de modo NO pierde la mesa ni la mano en curso: solo cambia
quién puede empujar eventos, y el seguimiento de secuencia arranca de
cero (tu sesión nueva entra con un `snapshot`, ver sección 4).

La caja del interruptor en la pantalla muestra también **qué mesa se
está alimentando**: la variante, el formato y las ciegas del
descriptor (sección 5.1), tal como viajan en la foto de estado
(`feed.descriptor`).

## 3. Convenciones (léelas: son la mitad del contrato)

- **Unidades — fichas, siempre.** Todos los montos (`amount`,
  `stack`, `big_blind`, `street_bet`…) viajan en **fichas de la
  mesa**, como números decimales con centavos (p. ej. `3.5`, `0.2`).
  La referencia es la ciega grande DE LA MESA (`big_blind`, que puede
  ser `1`, `0.2`, `0.8`…). **En la frontera NO se convierte nada a
  «ciegas grandes»**: si la ciega es 0.2 fichas y alguien sube a 1.4
  fichas, el evento dice `1.4`, no `7`.
- **Asientos**: enteros del 1 al nº de asientos de la mesa
  (de 5 a 9; cada mesa lleva el suyo — ver «Mesas dinámicas»
  abajo). El elenco (quién es «yo», quién compañero, quién
  rival) lo declara el `snapshot`; debe coincidir con la mesa
  creada en el programa.
- **Cartas**: texto de dos caracteres — rango (`2`–`9`, `T`, `J`,
  `Q`, `K`, `A`) + palo (`s` picas, `h` corazones, `d` diamantes,
  `c` tréboles). Se acepta sin distinción de mayúsculas y `10` por
  `T`. Ejemplos: `"As"`, `"Kd"`, `"Th"`, `"7c"`.
- **Variantes**: el enchufe sigue **PLO5 y PLO6 de board simple**
  y **PLO5_DB y PLO6_DB de doble board** (cash y torneo en
  todas), desde la v2.3 (sección 5.9), y **HOLDEM** (Texas
  Hold'em, un board, no-limit) desde la v2.9. El nº de boards lo manda
  la variante de la mesa creada; el descriptor que declare otra
  cosa se rechaza (`VARIANTE_NO_SOPORTADA` si el conteo no es el
  de la mesa; `SNAPSHOT_INVALIDO` si la variante declarada
  contradice a la mesa). El nº de cartas de la mano del héroe lo
  manda también la variante: 5 en PLO5/PLO5_DB, 6 en
  PLO6/PLO6_DB, 2 en HOLDEM.
- **La mesa se declara, no se adivina**: el `snapshot` trae el
  **descriptor de mesa** completo (variante, boards, formato y
  ciegas en fichas — sección 5.1). Tu alimentador debe decir qué
  mesa es; el programa lo contrasta con la mesa creada y lo muestra
  en la pantalla.
- **Mesas dinámicas (v2.13)**: el `snapshot` puede traer la
  huella de la mesa de la sala (`table_key`: SOLO el `roomid`,
  ver `docs/mesas_dinamicas.md`). Si el cerebro no conoce esa
  huella, CREA la mesa con la variante, la ciega y los asientos
  del descriptor, con la fuente externa ACTIVA desde que nace;
  si la conoce, alimenta esa mesa. Sin huella, la mesa debe
  existir creada a mano, como siempre. La letra (A/B/C) ya no
  se asigna en el login: se asigna en el primer avistamiento,
  en orden de llegada por mesa.
- **Campos comunes de TODO evento**: `table` (nº de mesa en el
  programa), `session` (identificador de TU sesión de alimentación:
  un texto que eliges tú y mantienes mientras alimentas la misma
  mesa), `seq` (entero: empieza en 1 y sube de 1 en 1 por evento,
  sin saltos ni repeticiones), `type` (el tipo de evento).
- Los eventos de una mano llevan además `hand_id` (tu identificador
  de la mano: lo eliges tú y es el mismo en todos los eventos de esa
  mano).

## 4. Sesiones, secuencia e idempotencia

1. **Una sesión nueva solo puede abrirse con un `snapshot` con
   `seq = 1`.** Es la resincronización completa: declara el elenco y,
   si hay mano en curso, la mano entera. Cualquier otro primer evento
   se rechaza con `SESION_DISTINTA`.
2. Dentro de la sesión, `seq` sube de 1 en 1. **Si un evento llega
   con un `seq` ya procesado** (reintento tuyo, doble envío), el
   programa responde `200` con `{"applied": false, "duplicate":
   true}` y NO lo reaplica: reintentar es seguro.
3. **Si falta un `seq`** (llega el 7 y se esperaba el 5), el evento
   se rechaza con `SEQ_FUERA_DE_ORDEN` y `needs_snapshot: true`: tu
   alimentador debe resincronizar con un `snapshot` (que entra como
   el siguiente `seq` de la misma sesión, o como `seq = 1` de una
   sesión nueva).
4. El `snapshot` MANDA: lo que declare sustituye el seguimiento
   anterior. Si declara `hand: null`, la mano que hubiera a medias en
   el programa se abandona (la sesión de mano se reinicia con el
   elenco del snapshot). Por eso el snapshot es también el mecanismo
   de corrección: si tu lectura de la mesa y la del programa
   difieren, un snapshot lo arregla todo de golpe.

## 5. Los eventos, campo por campo

El orden natural de una mano: `hand_start` → `action` (posteos) →
`hero_cards` → `action`… → `board` (flop) → `action`… → `board`
(turn) → … → `board` (river) → … → `hand_end`. El `snapshot` puede
llegar en cualquier momento y sustituye todo lo anterior.

**Los ejemplos de esta sección son LITERALES**: forman una sesión
completa y válida (sesión `ejemplo-1`, mesa nº 1 del programa, una
mesa PLO5 con ciega 1.0 ya creada y sentada con el montaje exprés:
asiento 1 «Yo», asiento 2 «Rival 1», asiento 3 «Rival 2», 100 fichas
cada uno) y el programa los acepta tal cual están escritos — son las
fixtures de la suite de contrato del proyecto.

### 5.1 `snapshot` — estado completo (resincronización)

El snapshot abre (y reabre) la sesión, y en v2 declara **qué mesa
es** con su descriptor completo:

**El descriptor de mesa** (campos del `snapshot`):

| Campo | Tipo | Qué es |
|---|---|---|
| `variant` | texto | `"PLO5"`, `"PLO6"`, `"PLO5_DB"`, `"PLO6_DB"` o `"HOLDEM"` — las variantes que el enchufe sigue (sencillo y doble board, cash y torneo; Hold'em desde v2.9). Declarar una fuera del motor (p. ej. `"PLO7"`) → `VARIANTE_NO_SOPORTADA`; declarar una distinta de la de la mesa creada → `SNAPSHOT_INVALIDO` (la mesa manda). |
| `boards` | entero | `1` = board sencillo, `2` = doble board: debe ser el conteo de la mesa creada (1 en `PLO5`/`PLO6`, 2 en `PLO5_DB`/`PLO6_DB`); si no lo es → `VARIANTE_NO_SOPORTADA`. Un valor que no sea 1 ni 2 → `DESCRIPTOR_INVALIDO`. |
| `format` | texto | `"cash"` o `"torneo"` — el formato de tu partida. Es declarativo: se registra y se muestra en la pantalla; las reglas de la sesión (límites pot-limit, posteos) son las mismas, y las ciegas de un torneo las siguen declarando tus posteos mano a mano. |
| `sb` | número | La ciega CHICA de la mesa, **en fichas** (p. ej. `0.1` si la grande es `0.2`). Debe ser > 0 y menor que la grande; **no** se exige que sea exactamente la mitad. |
| `bb` | número | La ciega GRANDE de la mesa, **en fichas** (p. ej. `0.2`, `0.8`, `1`). (`big_blind` de la v1 sigue aceptado como alias; si mandas los dos, deben coincidir.) |
| `table_key` | entero, texto u objeto | La huella de la mesa de la sala (v2.13): SOLO el `roomid` — `101`, `"101"` o `{"roomid": 101}`. Alias: `huella`; también vale el campo suelto `roomid`. Un `clubid` que venga en el objeto se ignora (dos jugadores pueden entrar a la misma mesa desde clubes distintos). Sin huella, la mesa debe existir creada a mano. |
| `tid` | entero | Opcional: el `tid` de `TableStatus`, comprobación en vivo del roomid. Si difiere, la respuesta lleva el aviso `TID_NO_COINCIDE` (sin tumbar el evento). |
| `num_seats` | entero | Opcional: nº de asientos físicos de la mesa (de 5 a 9). Si no viene, se infiere del asiento ocupado más alto, con suelo 5. Solo importa al CREAR la mesa (primer avistamiento). |

**Nada de valor en pesos**: el descriptor — y todo el contrato —
trabaja en fichas/ciegas. Una ciega es una ciega en una mesa de 2
pesos y en una de 1,000: el descriptor NO lleva moneda, ni precio
por ficha, ni montos en dinero.

**La regla del descriptor**: la mesa se crea en el programa (con su
variante y su ciega grande) y **la mesa manda**. El descriptor debe
coincidir con ella: si tu snapshot declara otra variante que la de
la mesa creada, se rechaza con
`SNAPSHOT_INVALIDO` **sin tocar el estado** — crea la mesa con los
valores de tu partida, o corrige el descriptor. **Excepción: la
promoción a doble board en juego** (detalle en
`docs/plo6_doble.md` §2): si la mesa se declaró sencilla y el
tráfico trae un `second_board`, el alimentador re-emite el snapshot
como `_DB` y el programa SÍ acepta ese cambio (solo sencilla →
`_DB`), enruta la mesa al cerebro de doble board y reconstruye la
mano en curso desde el bloque `hand` del snapshot. Cualquier otro
cambio de variante sigue rechazándose. Con huella
(`table_key`, v2.13) la mesa se crea SOLA al primer avistamiento:
el descriptor de ese snapshot ES la mesa (variante, ciega y
asientos); sin huella, la mesa debe existir creada a mano y el
descriptor debe coincidir con ella. La ciega grande es
el **nivel vigente**: desde v2.9, si tu snapshot declara OTRA
ciega grande, no es una contradicción sino la **subida de nivel
de un torneo** — el programa la aplica a la mesa, el acuse lo
confirma con `blind_level_changed: {from, to}` en el detalle, y la
sesión y el cerebro leen el nivel nuevo desde esa mano.
Precisión (corrección A-108): el cambio de nivel SOLO procede si
el formato efectivo es **«torneo»** (el declarado en ese snapshot,
o el ya registrado en la sesión si el snapshot no lo declara) **y**
la ciega nueva es **estrictamente mayor** que la vigente — un
nivel de torneo solo sube. En cualquier otro caso (mesa de cash, o
una ciega que baja), una ciega grande distinta de la de la mesa es
la contradicción de siempre: `SNAPSHOT_INVALIDO` sin tocar el
estado. Manda el
snapshot de cambio de nivel ENTRE manos (con `hand: null`), como
llega en la mesa real. El formato y la
ciega chica no viven en la mesa creada: los declara tu snapshot y
quedan registrados (viajan en la foto como `feed.descriptor` y la
pantalla los muestra junto al interruptor). Los cinco campos son
opcionales uno a uno por compatibilidad con la v1, pero la
recomendación — y lo que la checklist de la sección 9 pide — es
mandar el descriptor COMPLETO en cada snapshot.

| Campo | Tipo | Qué es |
|---|---|---|
| `seats` | lista | TODOS los asientos ocupados: `{seat, kind, name, stack}`. `kind`: `"yo"` / `"compañero"` / `"rival"` (exactamente UN `"yo"`). `stack`: las fichas del asiento **al inicio de la mano en curso** (o las actuales si no hay mano). |
| `hand` | objeto o `null` | `null` = no hay mano en curso. Con mano: ver 5.2. |

Si el elenco del snapshot (asientos, tipos, nombres) difiere del de
la mesa, el programa **re-sienta la mesa** con el snapshot y reinicia
la sesión de mano. Si solo difieren los stacks, los ajusta.

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 1,
  "type": "snapshot",
  "variant": "PLO5",
  "boards": 1,
  "format": "cash",
  "sb": 0.5,
  "bb": 1.0,
  "seats": [
    {"seat": 1, "kind": "yo", "name": "Yo", "stack": 100.0},
    {"seat": 2, "kind": "rival", "name": "Rival 1", "stack": 100.0},
    {"seat": 3, "kind": "rival", "name": "Rival 2", "stack": 100.0}
  ],
  "hand": null
}
```

### 5.2 La mano dentro del `snapshot`

| Campo | Tipo | Qué es |
|---|---|---|
| `hand_id` | texto/número | Tu identificador de la mano. |
| `hand_number` | entero (opcional) | Nº de mano en tu conteo (default 1). |
| `button` | entero | Asiento del botón. |
| `street` | texto | `"preflop"` / `"flop"` / `"turn"` / `"river"`. |
| `board` | lista de cartas | El board acumulado: 0 en preflop, 3 en flop, 4 en turn, 5 en river. En doble board es el board 1. |
| `boards` | lista de listas (doble board) | Los boards acumulados POR SEPARADO, en orden: `[[board 1],[board 2]]`, ambos de la misma longitud (0/3/4/5 según la calle). Es la forma canónica en una mesa `*_DB`; también se acepta el par `board` + `board2`. |
| `known_cards` | objeto (opcional) | `{asiento: [cartas]}`: las cartas conocidas de cada asiento (las del héroe y las de los compañeros que las compartan). El nº de cartas por mano es el de la variante (5 en PLO5, 6 en PLO6). Ninguna carta puede repetirse entre asientos ni con el board. |
| `pot_carried` | número | Bote acumulado de calles anteriores (sin las aportaciones de la calle en curso). |
| `current_bet` | número | Apuesta vigente de la calle (lo que hay que igualar, en total de calle). |
| `last_raise_size` | número o `null` | Tamaño del último incremento de subida de la calle (para el mínimo de resubida). |
| `turn_seat` | entero o `null` | Asiento al que le toca actuar (`null` si la acción de la calle está cerrada). |
| `seats_state` | lista | El estado de CADA asiento ocupado: `{seat, stack, street_bet, folded}` y opcional `hand_bet` (total aportado en toda la mano; si falta, se toma `street_bet`). `stack` aquí es el stack VIVO en este instante. |

(Este ejemplo llega al final de la sesión de ejemplos: declara una
segunda mano ya en el flop, con los stacks que dejó la primera.)

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 14,
  "type": "snapshot",
  "variant": "PLO5",
  "boards": 1,
  "format": "cash",
  "sb": 0.5,
  "bb": 1.0,
  "seats": [
    {"seat": 1, "kind": "yo", "name": "Yo", "stack": 104.5},
    {"seat": 2, "kind": "rival", "name": "Rival 1", "stack": 96.5},
    {"seat": 3, "kind": "rival", "name": "Rival 2", "stack": 99.0}
  ],
  "hand": {
    "hand_id": "ejemplo-2",
    "hand_number": 2,
    "button": 2,
    "street": "flop",
    "board": ["Kh", "9d", "4c"],
    "known_cards": {"1": ["Qh", "Jh", "Th", "8c", "3d"]},
    "pot_carried": 8.0,
    "current_bet": 2.0,
    "last_raise_size": 2.0,
    "turn_seat": null,
    "seats_state": [
      {"seat": 1, "stack": 98.5, "street_bet": 2.0, "hand_bet": 6.0, "folded": false},
      {"seat": 2, "stack": 92.5, "street_bet": 2.0, "hand_bet": 4.0, "folded": false},
      {"seat": 3, "stack": 97.0, "street_bet": 0.0, "hand_bet": 2.0, "folded": true}
    ]
  }
}
```

### 5.3 `hand_start` — empieza una mano

| Campo | Tipo | Qué es |
|---|---|---|
| `hand_id` | texto/número | Tu identificador de la mano que empieza. |
| `button` | entero | Asiento del botón de esta mano. |

Requiere que no haya otra mano en curso. Los stacks quedan como
estaban (persisten de mano en mano) y el botón es el que declaras,
no una rotación supuesta.

**Asiento en 0 (sustituye al blindaje v2.2, 2026-12-03).** Si
algún asiento ocupado llega a este `hand_start` con el stack
vivo en **0 exacto**, la mano SE ABRE igual: el asiento en 0 no
recibe cartas esa mano y la sesión nunca le da el turno; se
reevalúa en la mano siguiente por si recompró (el ingestor
resincroniza los stacks desde DealerInfoRSP.start_info antes de
cada mano). Un stack corto pero mayor que 0 abre normal y puede
postear su resto como ciega parcial (all-in legal). El código
`ASIENTO_SIN_FICHAS` (409) ya no se emite.
`snapshot` mismo nunca se bloquea por esto: es la vía de
recarga.

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 2,
  "type": "hand_start",
  "hand_id": "ejemplo-1",
  "button": 1
}
```

### 5.4 `hero_cards` — las cartas del héroe

| Campo | Tipo | Qué es |
|---|---|---|
| `cards` | lista de cartas | La mano completa del asiento «yo»: las 5 cartas de PLO5 o las 6 de PLO6, según la variante de la mesa. |

Debe llegar **antes de la primera acción del héroe — y un posteo de
ciega también es una acción del héroe**. Lo natural es mandarlo
justo después de `hand_start`: las cartas se reparten antes de que
nadie actúe, así que tu alimentador ya las conoce en ese momento.
(Si el héroe actúa sin cartas conocidas, su acción se rechaza con
`CARTAS_HEROE_AUSENTES`: sin cartas no hay consejo posible.) Ninguna
carta puede repetirse con el board ni con cartas conocidas de
compañeros. Si las cartas del héroe ya se declararon en la mano,
volver a mandar LAS MISMAS es un ack sin efecto; mandar OTRAS es
error (`CARTAS_YA_DECLARADAS`): si tu lectura era errónea, corrige
con un `snapshot`.

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 5,
  "type": "hero_cards",
  "hand_id": "ejemplo-1",
  "cards": ["As", "Ah", "Kd", "Qc", "Js"]
}
```

### 5.5 `board` — las cartas NUEVAS de una calle

| Campo | Tipo | Qué es |
|---|---|---|
| `street` | texto | `"flop"` / `"turn"` / `"river"`. |
| `cards` | lista de cartas | SOLO las cartas nuevas de esa calle: 3 en el flop, 1 en el turn, 1 en el river. NO el board acumulado. |

**Doble board (v2.3).** En una mesa `*_DB` el evento trae el campo
`boards`: una lista con UNA lista de cartas nuevas POR BOARD, en
el mismo orden en que la mesa los muestra (`[[nuevas del board
1],[nuevas del board 2]]`); los conteos son los de siempre POR
BOARD (3/1/1). También se acepta `cards` como lista de dos
listas. Un `cards` plano en una mesa DB se rechaza con
`NUMERO_CARTAS`: sería ambiguo a qué board pertenece cada carta.
La validación de duplicadas corre sobre AMBOS boards acumulados
(las 10 cartas al final) más las manos conocidas.

El board avanza de calle en calle, en orden, un evento por calle, y
solo cuando la acción de la calle anterior ya cerró (eso lo sabes
tú: eres quien lee la mesa). Al llegar el `board`, el programa barre
las aportaciones de la calle al bote y abre la calle siguiente.

**Avance de calle aunque el flop se pierda (v2.3, detalle en
`docs/plo6_doble.md` §3–§4).** Si el flop no se emitió pero llega
el board del turn con el acumulado (flop 3 + turn 1), la calle
avanza al turn: el programa parte el acumulado en las calles que
faltan, verifica que el prefijo coincida con el board ya emitido
y las aplica en orden (el detalle lleva `calles_recuperadas`).
Si el evento trae solo la carta nueva del turn (sin el acumulado),
se rechaza con `CALLE_INCORRECTA`: el flop no se emitió y el board
no trae sus cartas. El flop tampoco se rechaza porque la lista
acumulada trajera alguna carta ya vista: si trae la longitud
acumulada de la calle, se aceptan sus últimas cartas nuevas
(aceptación posicional); un board partido en dos mensajes se
completa antes de emitirse.

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 9,
  "type": "board",
  "hand_id": "ejemplo-1",
  "street": "flop",
  "cards": ["Ac", "7d", "2s"]
}
```

### 5.6 `action` — una acción de un asiento

| Campo | Tipo | Qué es |
|---|---|---|
| `seat` | entero | El asiento que actúa. Debe ser el asiento en turno según la mesa (las acciones llegan en el orden de la mesa, una por turno; los posteos de ciegas también llegan en su turno). |
| `action` | texto | `"fold"` / `"check"` / `"call"` / `"bet"` / `"raise"` / `"post"`. |
| `amount` | número | Según la acción (abajo). |

El significado de `amount` por acción — esta es la convención clave:

| Acción | `amount` | Significado |
|---|---|---|
| `fold` | — (se omite) | El asiento se retira. |
| `check` | — (se omite) | Pasar. Solo si no enfrenta apuesta (`to_call = 0`). |
| `call` | **lo que AÑADE** (opcional pero recomendado) | Las fichas que el asiento pone AHORA para igualar. Si lo mandas, debe ser exacto: lo que le falta por igualar (o todo su resto si es all-in). Si lo omites, el programa cobra lo exacto por ti. |
| `bet` / `raise` | **el TOTAL de la calle** | La aportación TOTAL del asiento en esta calle tras la acción (la misma cifra que muestra el deslizador «Subir» del programa). Debe superar la apuesta vigente y estar dentro de los límites pot-limit del spot y del stack del asiento. `bet` es abrir (sin apuesta vigente) y `raise` es subir sobre una apuesta; el programa los trata igual y valida contra la apuesta vigente. |
| `post` | **lo que pone** | Posteo sin subida declarada: ciegas (y antes, si tu mesa los usa, mándalos igual). Reduce el stack y, si supera la apuesta vigente, se convierte en ella (la ciega grande ES la apuesta a igualar). |

Las acciones se validan contra el estado real de la mesa: límites
pot-limit (mínimo = tamaño de la última subida o 1 ciega al abrir;
máximo = bote tras igualar), stacks y turno. Una acción que no cuadra
se rechaza SIN aplicarse y el estado queda como estaba.

Los posteos de las ciegas, en su turno (el asiento tras el botón
pone la chica y el siguiente la grande):

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 3,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 2,
  "action": "post",
  "amount": 0.5
}
```

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 4,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 3,
  "action": "post",
  "amount": 1.0
}
```

La subida del héroe a 3.5 en total de calle:

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 6,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 1,
  "action": "raise",
  "amount": 3.5
}
```

La igualada de la ciega chica: añade 3.0 (llevaba 0.5 puesto):

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 7,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 2,
  "action": "call",
  "amount": 3.0
}
```

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 8,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 3,
  "action": "fold"
}
```

Tras el flop, la ciega chica pasa:

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 10,
  "type": "action",
  "hand_id": "ejemplo-1",
  "street": "flop",
  "seat": 2,
  "action": "check"
}
```

El héroe apuesta 4.0 (abre la calle: su total de calle es 4.0):

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 11,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 1,
  "action": "bet",
  "amount": 4.0
}
```

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 12,
  "type": "action",
  "hand_id": "ejemplo-1",
  "seat": 2,
  "action": "fold"
}
```

### 5.7 `hand_end` — cierre de la mano

| Campo | Tipo | Qué es |
|---|---|---|
| `winners` | lista de enteros | El asiento o asientos que se llevan el bote. Con varios, el bote se reparte en partes iguales (el resto de centavos se reparte de uno en uno a los primeros de la lista y se declara en la respuesta). |

Al cerrar, los stacks resultantes PERSISTEN para la mano siguiente.
Si la mano termina porque todos se retiraron menos uno, ese uno es
el único ganador.

<!-- ejemplo-evento -->
```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 13,
  "type": "hand_end",
  "hand_id": "ejemplo-1",
  "winners": [1]
}
```

### 5.8 `seat_left` — un asiento se levanta en media mano

| Campo | Tipo | Qué es |
|---|---|---|
| `seat` | entero | El asiento que se levanta (1..nº de asientos de la mesa). |

Un jugador que se levanta en media mano (vivo 2026-12-03, mano #554:
Breveraise se levantó y el cerebro dejó de aconsejar porque siguió
esperando su turno) sale de la rotación de turnos DE INMEDIATO: su
mano muere y, si era él quien estaba en turno, el turno pasa al
siguiente asiento vivo; si no era su turno, el turno NO se mueve. El
bote, la calle y las apuestas NO se tocan: no es un snapshot y no
resetea la sesión (un snapshot a media mano con el elenco cambiado
sí la resetearía). Las fichas que ya puso en el bote se quedan.

No es una acción `fold`: un `fold` exige ser el asiento en turno y se
rechazaría `FUERA_DE_TURNO` justo cuando el que se fue NO era el
siguiente en actuar, que es el atorón que esto arregla. Por eso el
`seat_left` no exige turno.

Si la mano ya cerró o el asiento ya estaba retirado cuando llega, se
aplica como no-op (no se rechaza): el asiento ya está fuera de la
mano en ambos casos. Un asiento que no está ocupado sí se rechaza
(`ASIENTO_INVALIDO`).

La mano siguiente se arma sin él: entre manos, el snapshot
resincronizado ya no lo trae (ni en 0) y la mesa encoge el elenco —
la unión aplica un snapshot que SOLO QUITA asientos igual que uno
que solo añade (`detail.roster_shrink: true`).

Ejemplo (ilustrativo, fuera de la sesión ejemplo-1):

```json
{
  "table": 1,
  "session": "ejemplo-1",
  "seq": 14,
  "type": "seat_left",
  "hand_id": "ejemplo-1",
  "seat": 3
}
```

### 5.9 Doble board: una mano PLO6_DB completa (v2.3)

Sesión de ejemplos ejecutable sobre una mesa creada como **PLO6_DB**
(el receptor los corre tal cual en sus pruebas de contrato, sesión
`ejemplo-db-1`). Lo único que cambia respecto a la sesión PLO5 es
el descriptor (`boards: 2`), el `hero_cards` de 6, el evento
`board` con LAS DOS listas y el `snapshot` con `hand.boards`. El
consejo del ack en el turno del héroe tras el flop trae
`double_board: true`, `equity_board1`, `equity_board2` y
`scoop_rate`.

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 1,
  "type": "snapshot",
  "variant": "PLO6_DB",
  "boards": 2,
  "format": "cash",
  "sb": 0.5,
  "bb": 1.0,
  "seats": [
    {"seat": 1, "kind": "yo", "name": "Yo", "stack": 100.0},
    {"seat": 2, "kind": "rival", "name": "Rival 1", "stack": 100.0},
    {"seat": 3, "kind": "rival", "name": "Rival 2", "stack": 100.0}
  ],
  "hand": null
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 2,
  "type": "hand_start",
  "hand_id": "dbejemplo-1",
  "button": 1
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 3,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 2,
  "action": "post",
  "amount": 0.5
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 4,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 3,
  "action": "post",
  "amount": 1.0
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 5,
  "type": "hero_cards",
  "hand_id": "dbejemplo-1",
  "cards": ["As", "Ah", "Kd", "Qc", "Js", "Ts"]
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 6,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 1,
  "action": "raise",
  "amount": 3.5
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 7,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 2,
  "action": "call",
  "amount": 3.0
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 8,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 3,
  "action": "fold"
}
```

El flop llega con las dos listas por separado, en el orden de la
mesa (board 1 primero):

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 9,
  "type": "board",
  "hand_id": "dbejemplo-1",
  "street": "flop",
  "boards": [["Ac", "7d", "2s"], ["Kh", "9d", "4c"]]
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 10,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "street": "flop",
  "seat": 2,
  "action": "check"
}
```

Tras ese `check` es el turno del héroe y el ack trae el consejo en
doble board (equity por board y scoop).

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 11,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 1,
  "action": "bet",
  "amount": 4.0
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 12,
  "type": "action",
  "hand_id": "dbejemplo-1",
  "seat": 2,
  "action": "fold"
}
```

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 13,
  "type": "hand_end",
  "hand_id": "dbejemplo-1",
  "winners": [1]
}
```

Y la resincronización con mano en curso declara AMBOS boards en
`hand.boards` (los stacks son los que dejó la mano anterior):

<!-- ejemplo-evento-db -->
```json
{
  "table": 1,
  "session": "ejemplo-db-1",
  "seq": 14,
  "type": "snapshot",
  "variant": "PLO6_DB",
  "boards": 2,
  "format": "cash",
  "sb": 0.5,
  "bb": 1.0,
  "seats": [
    {"seat": 1, "kind": "yo", "name": "Yo", "stack": 104.5},
    {"seat": 2, "kind": "rival", "name": "Rival 1", "stack": 96.5},
    {"seat": 3, "kind": "rival", "name": "Rival 2", "stack": 99.0}
  ],
  "hand": {
    "hand_id": "dbejemplo-2",
    "hand_number": 2,
    "button": 2,
    "street": "flop",
    "boards": [["Kh", "9d", "4c"], ["Qd", "8s", "3c"]],
    "known_cards": {"1": ["Qh", "Jh", "Th", "8c", "3d", "2d"]},
    "pot_carried": 8.0,
    "current_bet": 2.0,
    "last_raise_size": 2.0,
    "turn_seat": null,
    "seats_state": [
      {"seat": 1, "stack": 98.5, "street_bet": 2.0, "hand_bet": 6.0, "folded": false},
      {"seat": 2, "stack": 92.5, "street_bet": 2.0, "hand_bet": 4.0, "folded": false},
      {"seat": 3, "stack": 97.0, "street_bet": 0.0, "hand_bet": 2.0, "folded": true}
    ]
  }
}
```

## 6. Lo que responde el programa

### Evento aceptado (`200`)

```json
{
  "ok": true,
  "applied": true,
  "table": 1,
  "session": "ejemplo-1",
  "seq": 6,
  "last_seq": 6,
  "detail": {"action": "raise", "seat": 1, "amount": 3.5},
  "state": { "…la foto completa de la mesa, con su bloque feed…" },
  "advice": null
}
```

- `state` es la foto completa de la mesa (la misma que usa la
  sincronía: mesa, asientos, stacks, bote, calle, turno, secuencia de
  acciones y el bloque `feed` con el estado del enchufe). El bloque
  `feed` trae el **descriptor registrado** de la mesa
  (`feed.descriptor`: variante, boards, formato y ciegas en fichas),
  y el ack de un `snapshot` aceptado lo repite en su `detail`.
- **Mesas dinámicas (v2.13)**: la respuesta del POST lleva además
  `letra` (su letra en esta mesa: `"A"`, `"B"`, `"C"` o `null`),
  `table_key` (la huella, si el evento la traía), `mesa_creada`
  (`true` solo cuando el snapshot acaba de crear la mesa) y
  `avisos` (p. ej. `TID_NO_COINCIDE`, sin tumbar el evento).
  El `table` de la respuesta es el nº de mesa del programa que
  el alimentador usa en los eventos siguientes.
- **`advice`**: si tras aplicar tu evento **es el turno del héroe** y
  el programa conoce sus cartas, aquí viene el consejo del cerebro ya
  calculado (equity, decisión y explicación). En cualquier otro caso
  es `null`. También puedes pedirlo cuando quieras con
  `GET /api/feed/advice?table=N&sims=2000` (más simulaciones = más
  fino y más lento; el del ack usa 300 por defecto).

El consejo tiene este formato:

```json
{
  "available": true,
  "seat": 1,
  "street": "flop",
  "variant": "PLO5",
  "equity": 0.865,
  "equity_ci": [0.818, 0.912],
  "adjusted_equity": 0.865,
  "num_simulations": 2000,
  "decision": {
    "action": "RAISE",
    "amount": 8.0,
    "explanation": { "…la explicación auditable completa del cerebro…" }
  }
}
```

**Consejo en doble board (v2.3).** En una mesa `*_DB` el consejo
trae además `double_board: true`, `boards` (las dos listas),
`equity_board1`, `equity_board2` y `scoop_rate` (la fracción de
simulaciones en que el héroe se lleva AMBOS boards); la explicación
de la decisión lleva los mismos campos. La `equity` combinada sola
engaña en esta variante: manda la lectura por board.

`decision.action` es una de `CHECK` / `CALL` / `RAISE` / `FOLD`;
`decision.amount` son las fichas a AÑADIR ahora (en `RAISE`, el
incremento sobre lo ya aportado en la calle para llegar a su subida).
Si pides consejo cuando NO es turno del héroe o no hay cartas, la
respuesta es `{"available": false, "note": "…"}` con el motivo: el
programa no inventa consejo.

### Duplicado (`200`, sin reaplicar)

```json
{
  "ok": true, "applied": false, "duplicate": true,
  "table": 1, "session": "ejemplo-1", "seq": 6, "last_seq": 6,
  "state": { "…" }, "advice": null
}
```

### Rechazo (el estado NO cambia)

```json
{
  "ok": false,
  "table": 1,
  "state_unchanged": true,
  "error": {"code": "CARTA_DUPLICADA", "message": "Carta duplicada en las cartas conocidas de la mesa: As. …"},
  "state": { "…la foto, tal como estaba…" }
}
```

**Garantía del receptor:** un evento rechazado NO se aplica ni a
medias — ni el estado de la mesa, ni la secuencia de la mano, ni el
contador `seq` se mueven. Puedes corregir el dato y reenviar el
mismo `seq`.

## 7. Tabla de errores

| Código | HTTP | Causa | Qué debe hacer tu alimentador |
|---|---|---|---|
| `JSON_INVALIDO` | 400 | El cuerpo no es un objeto JSON o falta un campo común (`table`, `session`, `seq`) válido. | Corrige el formato y reenvía. |
| `MESA_NO_EXISTE` | 404 | El nº de mesa no existe en el programa, o un evento que no es `snapshot` trae una huella que aún no se ha visto (el flujo debe abrirse con un `snapshot`). | Crea la mesa en el programa o corrige el nº (o abre el flujo con un `snapshot` con la huella). |
| `HUELLA_INVALIDA` | 400 | La huella (`table_key`) no es el roomid: texto con `:`, cero o negativo, dos huellas distintas en el mismo evento… | Manda el roomid (entero, texto `"101"` u objeto `{"roomid": 101}`). |
| `HUELLA_NO_COINCIDE` | 409 | El evento trae huella Y nº de mesa y no coinciden: la huella manda. | Corrige el nº de mesa (o la huella) según la mesa real. |
| `FUENTE_NO_ACTIVA` | 409 | La fuente de la mesa está en `manual`: el enchufe está apagado. | Pon la fuente en `externa` (pantalla «Mesas» o `POST /api/feed/source`). |
| `FUENTE_EN_PRUEBA` | 409 | La fuente está en `prueba`: manda el sintético interno. | Cambia la fuente a `externa` para alimentar tú. |
| `SESION_DISTINTA` | 409 | Tu `session` no es la activa (o aún no hay ninguna) y el evento no es un `snapshot` con `seq=1`. | Abre tu sesión con un `snapshot` con `seq=1`, o usa la sesión activa. |
| `SEQ_FUERA_DE_ORDEN` | 409 | El `seq` no es el siguiente esperado (la respuesta trae `expected_seq` y `needs_snapshot: true`). | Resincroniza con un `snapshot` (como siguiente `seq` de la sesión o como sesión nueva con `seq=1`). |
| `TIPO_DESCONOCIDO` | 400 | `type` no es uno de los siete del contrato. | Corrige el tipo. |
| `VARIANTE_NO_SOPORTADA` | 400 | Lo no soportado de verdad (v2.3): la variante declarada está fuera del motor (p. ej. `PLO7`) o el conteo de `boards` no es el de la mesa creada (`boards: 2` en una mesa sencilla, `boards: 1` en una DB). | El enchufe sigue PLO5, PLO6, PLO5_DB, PLO6_DB y HOLDEM (cash y torneo). Declara la variante y los boards de la mesa creada. |
| `DESCRIPTOR_INVALIDO` | 400 | El descriptor de mesa está mal formado: `boards` que no es 1 ni 2, `format` que no es `cash`/`torneo`, `sb` que no es un monto en fichas > 0 y menor que la ciega grande, o `bb` y `big_blind` que no coinciden entre sí. | Corrige el descriptor según la sección 5.1. |
| `MESA_SIN_HEROE` | 400 | La mesa (o el snapshot) no tiene EXACTAMENTE un asiento `yo`. | Sienta un único «yo». |
| `SNAPSHOT_INVALIDO` | 400 | El snapshot está mal formado: elenco incompleto, stacks inválidos, board que no cuadra con la calle, variante o ciega distintas de las de la mesa, `seats_state` incompleto… El mensaje dice el detalle. | Corrige el snapshot según el mensaje. |
| `MANO_ACTIVA` | 409 | RETIRADO como bloqueo (2026-12-03, rama `mano-atorada`): un `hand_start` de una mano NUEVA (`hand_id` distinto) cierra a la fuerza la anterior — se anota `mano_cerrada_a_la_fuerza` y `CIERRE_FORZADO` en la bitácora, no se otorga bote, los stacks se corrigen con el siguiente snapshot/resync — y abre la nueva; el mismo `hand_id` es idempotente (devuelve la mano ya abierta). Solo queda como red de seguridad si `begin_hand` falla por sí mismo. | — |
| `SIN_MANO` | 409 | El evento necesita una mano en curso y no la hay. | Manda antes `hand_start` (o un `snapshot` con la mano). |
| `MANO_DISTINTA` | 409 | El `hand_id` del evento no es el de la mano en curso. | Usa el `hand_id` de la mano abierta o ciérrala y abre la nueva. |
| `ASIENTO_INVALIDO` | 400 | Asiento fuera de 1..nº de asientos de la mesa (de 5 a 9) o no ocupado (en una acción o en el botón). | Corrige el asiento según el elenco. |
| `ASIENTO_FOLDEADO` | 400 | Acción de un asiento que ya se retiró en esta mano. | Revisa tu secuencia de acciones. |
| `ASIENTO_SIN_FICHAS` | 409 | RETIRADO (2026-12-03, sustituye al blindaje v2.2): un asiento OCUPADO en stack vivo 0 ya no bloquea la mano — la mano se abre, el asiento no actúa esa mano y se reevalúa en la siguiente (resync de stacks desde DealerInfoRSP.start_info). El código ya no se emite. | — |
| `FUERA_DE_TURNO` | 409 | La acción no es del asiento en turno. | Manda las acciones en el orden de la mesa, una por turno (ciegas incluidas). |
| `CARTAS_INVALIDAS` | 400 | Una carta no se reconoce (formato rango+palo). | Corrige la carta. |
| `CARTA_DUPLICADA` | 400 | La misma carta aparece dos veces entre héroe, board y cartas conocidas. | Corrige la lectura: en un mazo de 52 cada carta sale una sola vez. |
| `NUMERO_CARTAS` | 400 | Nº de cartas que no cuadra: la mano del héroe no trae el nº de la variante, o el `board` no trae el nº de cartas NUEVAS de su calle. | Corrige el conteo. |
| `CARTAS_YA_DECLARADAS` | 409 | El héroe ya tenía cartas en esta mano y las nuevas son OTRAS. | Si la lectura era errónea, corrige con un `snapshot`. |
| `CARTAS_HEROE_AUSENTES` | 409 | El héroe actúa y el programa no conoce sus cartas. | Manda `hero_cards` antes de la primera acción del héroe. |
| `CALLE_INCORRECTA` | 409 | El `board` no es la calle que sigue (salta una, repite una o trae una calle inválida). | Manda los boards en orden flop → turn → river. |
| `ACCION_DESCONOCIDA` | 400 | `action` no es fold/check/call/bet/raise/post. | Corrige la acción. |
| `ACCION_NO_COINCIDE` | 400 | `check` enfrentando apuesta, o `call` sin nada que igualar. | Usa la acción que corresponde al spot. |
| `MONTO_INVALIDO` | 400 | Falta `amount` donde la acción lo exige, o no es un número positivo. | Manda el monto con la convención de la sección 5.6. |
| `MONTO_NO_COINCIDE` | 400 | En `call`, el `amount` no es exactamente lo que el asiento añade para igualar. | Manda el añadido exacto (o omite `amount` y el programa cobra lo exacto). |
| `MONTO_EXCEDE_STACK` | 400 | El monto supera lo que el asiento puede poner con su stack. | Revisa el stack: si tu lectura difiere, resincroniza con `snapshot`. |
| `SUBIDA_ILEGAL` | 400 | La subida sale de los límites pot-limit del spot (ni supera la apuesta vigente, o pasa el máximo, o queda bajo el mínimo). El mensaje trae los límites. | Ajusta el monto al spot real. |
| `GANADORES_INVALIDOS` | 400 | RETIRADO (2026-12-03, rama `mano-atorada`): un `hand_end` con ganadores inválidos (asiento no sentado, foldeado, o bote en 0) ya no deja la mano abierta — se cierra a la fuerza (respuesta `hand_end: forced_close` con el motivo y los ganadores rechazados; la anomalía queda en la bitácora como `CIERRE_FORZADO`) y la mano siguiente se abre normal. El código ya no se emite. | — |
| `MODO_INVALIDO` | 400 | Modo de fuente desconocido en `POST /api/feed/source`. | Usa `manual`, `prueba` o `externa`. |

Todo rechazo queda anotado en la **bitácora del enchufe** (en la
foto de estado, `feed.log`, y en disco en `data/feed_bitacora.jsonl`)
con su código y el evento que lo provocó. Si un rechazo se repite de
forma sistemática, es señal de que un lado entiende el contrato de
otra manera: se revisa contra este documento y, si el fallo es del
programa, se registra como anomalía del proyecto y se corrige.

## 8. Modo prueba: el alimentador sintético

Con la fuente en `prueba`, el programa se alimenta solo: un
generador interno juega manos legales completas por el MISMO
receptor (pasa por la misma validación y produce consejo igual).
Acciones y ganador son aleatorios dentro de lo legal — es un
alimentador de prueba del contrato, no un jugador. Su snapshot de
apertura declara el descriptor de la mesa (variante de la mesa,
boards según la variante — 2 en una mesa `*_DB` —, formato cash y
las ciegas en fichas), como manda el contrato.

Y para ver el contrato funcionando desde fuera, el repo trae un
**alimentador de ejemplo** en Python (solo librería estándar,
comentado en español) que hace lo mismo por HTTP contra el servidor
real, y que te sirve de referencia para construir el tuyo. También
declara el descriptor completo en su snapshot inicial; con
`--formato torneo` la mesa se declara de torneo:

```
python tools/alimentador_ejemplo.py --mesa 1 --manos 3
python tools/alimentador_ejemplo.py --mesa 1 --manos 1 --mostrar-rechazo
python tools/alimentador_ejemplo.py --mesa 1 --manos 2 --formato torneo
```

(Con `--mostrar-rechazo` manda a propósito una carta duplicada para
que veas el rechazo estructurado y que el estado no se mueve.)

## 9. Lo que necesito de tu lado

Checklist exacta; con esto tu alimentador y el programa se entienden:

- [ ] **Una mesa creada en el programa** por cada partida: variante
      **PLO5, PLO6, PLO5_DB, PLO6_DB o HOLDEM** (el enchufe las sigue
      todas, cash y torneo), la ciega grande real de la mesa **en
      fichas**, y el elenco sentado (exactamente un «yo»).
- [ ] **Tu alimentador DECLARA qué mesa es**: cada `snapshot` lleva
      el descriptor completo (sección 5.1) — `variant: "PLO5"` o
      `"PLO6"`, `"PLO5_DB"`, `"PLO6_DB"` o `"HOLDEM"` (la de la mesa creada),
      `boards: 1` o `boards: 2` según la mesa, `format: "cash"` o
      `"torneo"`, y las ciegas en
      fichas `sb`/`bb` (sin pesos, sin moneda: una ciega es una
      ciega en cualquier mesa) — y el descriptor debe coincidir con
      la mesa creada: si contradice su variante,
      el snapshot se rechaza sin tocar el estado. En un torneo,
      al subir el nivel manda un snapshot entre manos con la
      ciega nueva: es un cambio de nivel y se aplica (v2.9) —
      solo en formato «torneo» y solo si la ciega sube; en cash,
      o si la ciega baja, la contradicción se rechaza con
      `SNAPSHOT_INVALIDO` (precisión A-108).
- [ ] **El interruptor de esa mesa en `externa`** antes de empujar el
      primer evento.
- [ ] **HTTP/JSON a `127.0.0.1:8765`** (o el puerto/host de tu
      copia), un evento por petición a `POST /api/feed/event`.
- [ ] **`session` estable** mientras alimentes la misma mesa, y
      **`seq` desde 1, +1 por evento**, sin saltos; reintentos con el
      mismo `seq` (son seguros: no se reaplican).
- [ ] **Abrir (y reabrir tras cualquier desfase) con `snapshot`**:
      elenco completo y, si hay mano en curso, la mano completa según
      la sección 5.2.
- [ ] **Montos en fichas** de la mesa, decimales con centavos, con la
      convención de `amount` de la sección 5.6 (en `call`, lo que se
      añade; en `bet`/`raise`, el total de la calle; en `post`, lo
      que se pone).
- [ ] **`hero_cards` antes de la primera acción del héroe**, y las
      cartas en formato `As`, `Kd`, `Th`… sin repetir ninguna con el
      board ni entre compañeros.
- [ ] **Acciones en el orden de la mesa**, una por turno, posteos de
      ciegas incluidos; `board` solo con las cartas NUEVAS de la
      calle y solo cuando la acción de la calle anterior cerró.
- [ ] **`hand_end` con los ganadores** al cerrar cada mano (el bote
      se reparte entre ellos y los stacks resultantes persisten).
- [ ] **Asiento en 0 (sustituye al blindaje v2.2, 2026-12-03)**:
      un asiento ocupado en 0 NO bloquea la mano — la mano se abre
      y el asiento no actúa esa mano; se reevalúa en la siguiente
      (resync de stacks desde DealerInfoRSP.start_info). Un stack
      corto pero mayor que 0 sí puede abrir (postea parcial,
      all-in).
- [ ] **Doble board (v2.3)**: en una mesa `*_DB`, el evento
      `board` manda las cartas nuevas de AMBOS boards en `boards`
      (`[[...],[...]]`, en el orden de la mesa) y el `snapshot`
      con mano declara `hand.boards` con las dos listas
      acumuladas; ninguna carta puede repetirse entre los dos
      boards ni con las manos conocidas (10 cartas de boards en
      total al river).
- [ ] **Atender los rechazos por su `code`**: corregir el dato y
      reenviar el mismo `seq`; ante `SEQ_FUERA_DE_ORDEN` o
      `SESION_DISTINTA`, resincronizar con `snapshot`.

Nada más. Del resto — validar, seguir la mano, calcular el consejo y
guardar la bitácora — se encarga el programa.

## 10. La vista de cartas en vivo (lo que el panel muestra)

El Super Panel tiene una vista «Mesas activas — cartas en vivo»
que muestra, por mesa, el board y las cartas de cada asiento. Es
solo una VISTA de lo que el cerebro ya tiene: **no se captura
nada nuevo** y el alimentador no tiene que mandar nada extra.

Lo que usa, todo del feed que ya llega por este contrato:

- **El board** (o los dos boards en variantes `*_DB`): del
  `board`/`boards` de la mano del snapshot (sección 5.2) y de los
  eventos `board` (sección 5.5).
- **Las cartas de cada asiento**: de `known_cards` de la mano
  del snapshot y de los eventos `hero_cards` (sección 5.4),
  fusionadas por la unión multialimentador: cada pantalla aporta
  solo las cartas de SU héroe; el resto de asientos del equipo
  se conocen cuando su propia pantalla las declara. Un asiento
  sin cartas conocidas se muestra como «sin cartas conocidas»:
  las cartas tapadas de los rivales nunca llegan al cerebro.
- **La calle y quién sigue en la mano**: de la foto de la
  sesión de la mano en curso (`street` y `folded` por asiento).
- **El nombre y el tipo de cada asiento** (`yo`/`compañero`/
  `rival`): del elenco del snapshot (sección 5.1).

**Sin apuestas en ningún nivel**: ni stack, ni `street_bet` /
`hand_bet`, ni bote, ni montos — ni en la vista ni en el JSON
que la alimenta. El método que la sirve es
`FeedHub.cards_view(table_id)` (`app_local/feed_core.py`).

Endpoints (solo sesión del administrador del panel; sin
sesión → 401):

- `GET /panel/api/admin/mesas-activas` → las mesas con sus
  conteos, activas primero (activa = hay mano en curso):

```json
{"mesas": [{"id": 1, "name": "Mesa 101", "variant": "PLO5",
            "big_blind": 20.0, "activa": true, "fase": "hand",
            "hand_id": "mano-vivo-1", "jugadores": 3,
            "rivales": 1, "con_cartas": 2}]}
```

- `GET /panel/api/admin/mesa-en-vivo?table=N` → la mesa en
  vivo (404 si la mesa no existe):

```json
{"mesa": {"id": 1, "name": "Mesa 101", "variant": "PLO5",
          "big_blind": 20.0},
 "calle": "flop", "fase": "hand", "hand_id": "mano-vivo-1",
 "rivales": 1, "boards": [["Kh", "9d", "4c"]],
 "jugadores": [
   {"seat": 1, "name": "Hugo", "kind": "yo",
    "usuario": "jugador1", "etiqueta": "Hugo",
    "cartas": ["As", "Ah", "Kd", "Qc", "Js"], "folded": false},
   {"seat": 2, "name": "Compa", "kind": "compañero",
    "usuario": "jugador2", "etiqueta": "Compa",
    "cartas": ["Ts", "9h", "8d", "7c", "6s"], "folded": false},
   {"seat": 3, "name": "RivalX", "kind": "rival",
    "usuario": null, "etiqueta": "Rival 1",
    "cartas": null, "folded": true}]}
```

Los del equipo llevan su `usuario` del panel (resuelto por la
pantalla que declaró ese asiento: letra → asignación →
usuario); los rivales llevan `usuario: null` y etiqueta
«Rival 1», «Rival 2»… numerados en orden de asiento.
