# ESPECIFICACIÓN DE CONEXIÓN — del emisor al cerebro

**Para quien construye el emisor** (el mock hoy, la extracción
mañana). Esto es lo que el cerebro necesita y a dónde hay que
mandarlo. El cerebro vive en un programa local que hace de
servidor: recibe eventos, los valida, sigue la mano y, cuando
es el turno del jugador, responde con su consejo. El contenido
completo de los datos (qué campos de la mesa, de los jugadores
y del historial) está en la petición (`docs/
peticion_alimentador.md`); el contrato fino de validación, en
`docs/enchufe.md`. Esta hoja es la conexión.

## 1. A dónde se manda

El servidor se arranca así, en la máquina donde vive el
cerebro:

```
python server.py --host 0.0.0.0 --port 8765
```

Con eso escucha en la red local, en
`http://<IP-de-esa-máquina>:8765`, y las demás pantallas lo
alcanzan. **El emisor debe ser configurable por host, puerto
y ruta**, con estos valores por defecto:

| Qué | Valor |
|---|---|
| Host | La IP local de la máquina del cerebro |
| Puerto | `8765` |
| Ruta de eventos | `POST /api/feed/event` |

Rutas hermanas, por si el emisor las ocupa:

| Método y ruta | Para qué |
|---|---|
| `POST /api/feed/event` | Empujar UN evento (la ruta principal) |
| `POST /api/feed/source` | Mover el interruptor de fuente de una mesa: `{"table": N, "mode": "externa"}` |
| `GET /api/feed/state?table=N` | La foto completa de la mesa y el estado del enchufe |
| `GET /api/feed/advice?table=N&sims=2000` | Pedir el consejo del cerebro en el momento |

## 2. Formato

- El servidor está hecho en **Python, solo librería
  estándar**. No pide ninguna librería del lado del emisor.
- El formato es **JSON tal cual**: un evento por petición
  POST, cuerpo JSON, `Content-Type: application/json`. La
  respuesta también es JSON.
- Todos los montos viajan en **fichas de la mesa** (decimales
  con centavos). Nunca pesos, nunca convertidos a ciegas.
- Las cartas son texto de dos caracteres: rango (`2`–`9`,
  `T`, `J`, `Q`, `K`, `A`) + palo (`s`, `h`, `d`, `c`).
  Ejemplo: `"As"`, `"Kd"`, `"Th"`.

## 3. Antes del primer evento

- **Texas Hold'em (v2.9):** una mesa creada con la variante
  `"HOLDEM"` se alimenta con ESTE MISMO protocolo, sin
  traducir nada: los mismos seis eventos y la misma
  convención de montos. Solo cambian tres cosas: el
  `snapshot` declara `variant: "HOLDEM"` (con `boards: 1`),
  el `hero_cards` trae **2 cartas**, y la mesa es
  **no-limit** — una subida all-in de cualquier jugador se
  reporta tal cual (el receptor la acepta; no hay tope
  pot-limit que la rechace). El consejo que vuelve es el
  del cerebro de Hold'em y trae `variant: "HOLDEM"` y
  `bet_limit: "NO_LIMIT"`. Bomba y pozo o fold se
  etiquetan igual que en Omaha.
- **Torneo (MTT), cualquier variante:** declara
  `format: "torneo"` en el `snapshot` y alimenta igual
  que cash. Cuando las ciegas suban de nivel, manda un
  `snapshot` ENTRE manos con la `bb` nueva: el cerebro la
  aplica como cambio de nivel y el acuse lo confirma con
  `blind_level_changed`. Sin ese snapshot, el cerebro
  seguiría leyendo la mano con la ciega del nivel con el
  que se creó la mesa.
- **El campo y los premios del torneo (v2.10, la capa
  ICM):** para que el consejo use la estrategia de torneo
  (puerta ICM, burbuja, pisos de stack corto), el
  `snapshot` de una mesa de torneo puede traer el bloque
  `"tournament": {"players_remaining": 4, "places_paid": 3,
  "prizes_buyins": [3.0, 1.8, 1.2]}` — cuántos quedan en
  TODO el torneo, cuántos cobran y el premio por lugar en
  buy-ins. Es un dato lento: cada snapshot que lo trae lo
  reemplaza, así que vuélvelo a mandar cuando caiga un
  jugador. Sin el bloque, el cerebro aplica su contexto
  por defecto (ganador-se-lleva-todo) y lo marca
  `contexto: "por_defecto"` en el consejo; con el bloque,
  `contexto: "declarado"` y la cuenta ICM viaja en
  `tournament.icm` del consejo. La capa cubre Omaha de
  board sencillo y Hold'em; en doble board el consejo es
  el de cash, declarado.
- La mesa debe existir en el programa, creada con la variante
  y la ciega grande de la partida, y su interruptor de fuente
  debe estar en **`externa`** (se mueve en la pantalla del
  programa o con `POST /api/feed/source`). Sin eso, todo
  evento se rechaza con `FUENTE_NO_ACTIVA`.
- **Varias pantallas por mesa: SÍ (v2.6).** Cada pantalla
  abre su propia sesión sobre la misma mesa y manda su
  `source_screen` (punto 4): el receptor junta los flujos —
  verifica en cruz los datos públicos (deben coincidir; con
  3+ pantallas manda la mayoría de 2) y fusiona las cartas
  de cada jugador como cartas conocidas de su asiento. Sin
  `source_screen`, el comportamiento es el de siempre: un
  emisor por mesa. El diseño completo está en
  `docs/union_multialimentador.md`.
- **Equipo en casas distintas: red privada (v2.7).** Si los
  jugadores no están en la misma red, el programa-centro se
  alcanza por una red privada (Tailscale): la dirección del
  centro es FIJA (su IP `100.x` o su nombre de la red, no
  cambia entre sesiones) y cada máquina la guarda UNA vez
  en su `link_config.json` — el mismo archivo que el
  programa lee al arrancar para saber su rol. El emisor lee
  de ahí su destino (`centro_host` + `puerto`) y su
  `pantalla` (su `source_screen`): al jugar nadie teclea
  direcciones. La guía de configuración única está en
  `docs/guia_red_privada.md`.
- **Servidor rentado: LA LLAVE (v2.8).** La ruta elegida
  para el equipo es un servidor rentado, y ahí el enchufe
  lleva candado: cada pantalla tiene SU llave secreta y la
  manda en el encabezado `X-Feed-Key` (o en el campo
  `feed_key` del cuerpo). La llave está amarrada a su
  pantalla: el evento debe traer el `source_screen` de la
  llave, o se rechaza (`LLAVE_INVALIDA` 401,
  `FALTA_PANTALLA` 400, `LLAVE_DE_OTRA_PANTALLA` 403). Las
  lecturas (GET state/advice) también piden la llave en el
  encabezado. En el servidor con llaves SOLO existe el
  enchufe: las demás rutas del programa no se sirven. La
  llave de cada jugador va guardada en su `link_config.json`
  (campo `llave`) y el emisor la lee de ahí — nadie la
  teclea. La guía de contratación e instalación está en
  `docs/guia_servidor_rentado.md`.
- **Todo por HTTPS (v2.12).** En el servidor rentado,
  TODO el servicio — el enchufe y el login del panel —
  viaja por **HTTPS** con un certificado propio generado
  en la caja al instalar (la IP del servidor como nombre
  válido; sin dominio no hay autoridad pública que lo
  firme). El emisor debe usar `https://` y **fijar la
  huella SHA-256 del certificado** en su configuración —
  la imprime el instalador al terminar —: solo confía en
  el servidor que presente ESA huella. En la copia local
  el servicio sigue en HTTP como siempre.

## 4. Campos obligatorios de TODO evento

| Campo | Tipo | Qué es |
|---|---|---|
| `table` | entero | El nº de mesa en el programa. **Alias aceptado: `table_id`** |
| `session` | texto | El identificador de la sesión de alimentación; estable mientras se alimenta la misma mesa. **Alias aceptado: `session_id`** |
| `seq` | entero | Empieza en 1 y sube de 1 en 1 por evento, sin saltos ni repeticiones |
| `type` | texto | Uno de los seis tipos del punto 5 |

Los alias funcionan desde la v2.4 del receptor: si el campo
canónico no viene, vale el alias; si vienen los dos, manda el
canónico. El emisor puede trabajar con `session_id` y
`table_id` de principio a fin, sin traducir.

Los eventos de una mano llevan además `hand_id` (el
identificador de la mano, el mismo en todos sus eventos).

`source_screen` (la identidad de la pantalla que emite) es
**la llave de la unión**: con él, el receptor agrupa los
flujos de la mesa por pantalla, cada uno con su `session` y
su `seq` propios. En modo unión, cada pantalla declara en
su `snapshot` a SU jugador como `kind: "yo"` (en su
asiento) y a los demás compañeros como `"compañero"`; el
consejo de cada pantalla viaja en el `advice` del ack de
SUS eventos, calculado para SU asiento y con las cartas de
los demás del equipo como conocidas. Si dos pantallas
discrepan en un dato público, la versión que no manda NO se
aplica y la discrepancia queda como alarma visible en la
foto (`GET /api/feed/state`, bloque `feed.union`).

## 5. Los seis tipos de evento y sus campos obligatorios

| Tipo | Cuándo | Campos que pide (además de los comunes) |
|---|---|---|
| `snapshot` | Abre la sesión y resincroniza; puede llegar en cualquier momento y sustituye todo lo anterior | `seats`: el elenco completo `{seat, kind, name, stack}` con exactamente un `kind: "yo"`. Recomendado el descriptor completo: `variant`, `boards`, `format`, `sb`, `bb`. Si hay mano en curso, `hand` con la mano entera (ver el contrato); si no, `hand: null`. Opcionales (v2.5): `special_hands` con la regla de manos especiales de la mesa, y en cada asiento `player_id`, `stats` (crudas, como las muestra la sala) y `status` — el receptor ya los captura y los guarda |
| `hand_start` | Empieza una mano | `hand_id`, `button` (asiento del botón). Opcional (v2.5): `hand_kind` — `"normal"`, `"bomba"` o `"pozo_fold"`, según la regla que la sala anuncia para ESA mano. El receptor ya lo lee: con `"pozo_fold"` el consejo del flop es binario (pagar el pozo o foldear, punto 8). Si la mesa es TODA de un tipo (todas bomba, p. ej.), declárelo una vez en el `snapshot` con `special_hands: {"bomba": {"every": 1}}` y las manos sin etiqueta heredan el tipo |
| `hero_cards` | Las cartas del jugador de esta pantalla; **antes de su primera acción** (un posteo de ciega también es acción suya) | `hand_id`, `cards` (5 en PLO5, 6 en PLO6, **2 en HOLDEM**) |
| `board` | Llegan las cartas de una calle | `hand_id`, `street` (`flop`/`turn`/`river`), `cards` con SOLO las cartas nuevas (3/1/1). En doble board: `boards` con las dos listas de cartas nuevas, `[[...],[...]]` |
| `action` | Una acción de un asiento, en el orden de la mesa, una por turno — posteos de ciegas incluidos | `hand_id`, `seat`, `action` (`fold`/`check`/`call`/`bet`/`raise`/`post`), `amount` según la convención del punto 6 |
| `hand_end` | Cierra la mano | `hand_id`, `winners` (lista de asientos que se llevan el bote) |

## 6. La convención de `amount` (la mitad del contrato)

| Acción | `amount` |
|---|---|
| `fold`, `check` | Se omite |
| `call` | **Lo que AÑADE** ahora para igualar (opcional: si se omite, el servidor cobra lo exacto) |
| `bet`, `raise` | **El TOTAL de la calle** tras la acción (lo que el asiento lleva puesto en esta calle) |
| `post` | **Lo que pone** (ciegas, antes) |

## 7. Disciplina de la sesión

1. Una sesión nueva **solo abre con un `snapshot` con
   `seq = 1`**.
2. Si un evento llega con un `seq` ya procesado (reintento),
   el servidor responde 200 con `applied: false, duplicate:
   true` y no lo reaplica: **reintentar es seguro**.
3. Si falta un `seq`, el evento se rechaza con
   `SEQ_FUERA_DE_ORDEN` y `needs_snapshot: true`: el emisor
   resincroniza con un `snapshot`.
4. Un asiento ocupado en stack **0 exacto** ya NO bloquea la
   mano (sustituye al blindaje v2.2, 2026-12-03): la mano se abre,
   el asiento no actúa esa mano y se reevalúa en la siguiente
   (resync de stacks desde DealerInfoRSP.start_info).

## 8. Qué responde el servidor

**Aceptado (200):** `{"ok": true, "applied": true, "table": N,
"session": "...", "seq": N, "last_seq": N, "state": {...la
foto completa de la mesa...}, "advice": ...}`. Si tras el
evento **es el turno del jugador y se conocen sus cartas**,
`advice` trae el consejo ya calculado: `equity`,
`equity_ci`, y `decision` con `action` (`CHECK`/`CALL`/
`RAISE`/`FOLD`), `amount` (fichas a añadir ahora) y la
explicación completa. En doble board trae además
`equity_board1`, `equity_board2` y `scoop_rate`. En cualquier
otro caso, `advice` es `null`.

**Consejo en una mano `pozo_fold` (v2.5):** la `decision`
solo puede ser `CALL` (igualar el pago del pozo), `BET` por
el bote (si el jugador es el primero en pagar) o `FOLD`, y
la explicación trae `modo: "pozo_fold"` con la cuenta
completa: el precio, cuántos ya pagaron, cuántos faltan por
decidir, el umbral de equilibrio `1/(k+1)` y la equity. En
el preflop de esa mano y en el turn/river, `advice` viene
`available: false` con la nota de que ahí no hay decisión.

**Rechazado (4xx):** `{"ok": false, "state_unchanged": true,
"error": {"code": "...", "message": "..."}, "state": {...}}`.
Un evento rechazado **no se aplica ni a medias**: ni el
estado ni el `seq` se mueven. Se corrige el dato y se
reenvía el mismo `seq`. La tabla de códigos está en el
contrato (`docs/enchufe.md`, sección 7).

## 9. Qué datos tienen que venir dentro de los eventos

El detalle completo es la petición (`docs/
peticion_alimentador.md`), en corto:

- La mesa declarada: variante, boards, formato y ciegas en
  fichas, en cada `snapshot`.
- El elenco con identidad: cada jugador con su **ID de la
  sala** y su apodo.
- La mano entera, evento por evento: botón, cartas del
  jugador, board por calles, **todas** las acciones en orden
  y ganadores.
- Los datos de jugador que la pantalla enseñe (VPIP, % de
  subidas, fold a 3-bet, c-bet…), **tal cual los muestra la
  sala**, con su etiqueta y el número de manos que los
  respalda, anclados al ID del jugador.
- El estado de cada asiento: conectado, desconectado,
  sentado fuera.
- Nada de pesos. Nada de cartas de rivales que no se
  enseñen. Nada de interpretaciones del emisor: manda lo que
  la pantalla dice.
