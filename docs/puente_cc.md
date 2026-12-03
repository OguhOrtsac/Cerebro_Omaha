# Puente CC: del consejo del cerebro a la mesa

El cerebro calcula el consejo, pero el consejo por sí solo no
juega: tiene que llegar a la APK como una orden de jugada. Ese
es este puente. La APK ya trae de fábrica el cliente CC
(`CCServerController`): al arrancar conecta por TCP con el
servidor que diga su preferencia `config` y ejecuta lo que le
llega como `SCAction` (overlay, retardo, receptor por
plataforma). Lo que faltaba era el servidor CC del lado del
cerebro; ahora vive en el mismo proceso que el feed.

## La cadena completa (desde el 2026-12-02: por el CC)

```
Mesa (PPP) -> APK (módulo) -> 17770 -> MyService -> CSPacket (tipo 6)
  -> puente CC del cerebro -> traductor -> POST interno /api/feed/event
  -> cerebro calcula el consejo (hero_cards, seq 5)
  -> el cerebro manda SCAction por TCP al APK
  -> APK: overlay «CALL 20» -> retardo -> ejecuta en el juego
```

El consejo sigue viajando en la respuesta del POST (el
alimentador lo ve y lo registra); el envío CC es adicional y
nunca rompe el feed: si el CC falla o la APK no está
conectada, la respuesta del POST sale igual y solo queda el
aviso en el registro del servidor.

**Por qué no por el 17770.** El lector del laboratorio se
conectaba al 17770 del emulador esperando el tráfico del
juego, pero ese servidor (`NetServerLocal`, dentro del
proceso de la APK) NO reenvía el tráfico a sus clientes TCP:
el tag `"traffic"` va solo a `MyService.onTrafficReceived`,
y los únicos llamadores de `NetServerLocal.sendMessage` son
`Session.sendBroadcastFromMain` (tag `"broadcast"`) y
`Session.sendCCMessage` (tag `"cc"`). Verificado en el
smali de la 2.0.5 y en vivo: un lector en el 17770 recibió
3 frames PkgLocal serializados en Java (tag `"cc"`, uno con
el JSON del SCSettings) y 0 de tráfico. El tráfico del
juego sale de la APK solo por el canal CC, como `CSPacket`
(tipo 6). Por eso ya no hace falta ningún programa
alimentador en el PC del usuario para los datos: la APK
misma los manda por su canal CC, que ya está conectado
siempre.

## Los datos de la mesa por el CC (CSPacket)

`CSPacket` (tipo 6) — verificado en el smali de la APK
2.0.5 (`CCServerController.sendMessage`, ~línea 1149, y el
descriptor de `Messages$CSPacket`):

| Campo protobuf | N.º | Qué lleva |
|---|---|---|
| `direction` | 1 | enum DIRECTION: IN=1 (del servidor al juego) u OUT=2 (del juego al servidor); el tráfico de mesa es IN (el JSON dice `"PacketDirection": "ServerToClient"`) |
| `format` | 2 | int32, siempre **1** |
| `type` | 3 | string: el **`PacketId`** del registro (p. ej. `"RoomInfo"`, `"TableStatus"`, `"ActionBRC"`) |
| `data` | 4 | bytes: **el JSON entero de `toLogString` en UTF-8** (`{"Date","Pid","Uuid","PacketId","PacketDirection","PacketData","location","Json":{...}}`); solo cuando el PacketId contiene `"PokerBros"`, `data` es el `PacketData` como cadena |
| `deviceId` | 5 | string: **vacío** en este camino (la APK no lo pone) — el puente usa el `deviceId` del `CSLogin` de la conexión (el usuario del panel) |

El puente (`app_local/cc_server.py`) decodifica cada
`CSPacket` con el codec protobuf que ya tenía y lo entrega
a un callback de ingesta registrado (`CCBridge.on_cspacket`),
junto con el `deviceId` de la conexión. Un paquete
malformado (protobuf roto o `data` que no es JSON de
tráfico) se registra y se descarta SIN romper la conexión
CC ni el feed: el callback nunca lanza.

El traductor (`app_local/cc_ingest.py`, `CcTranslator`)
convierte cada registro de tráfico en los 6 eventos del
contrato del feed (`snapshot`, `hand_start`, `hero_cards`,
`board`, `action`, `hand_end`) con las mismas reglas que el
traductor del laboratorio (`feeder/ppp_translator.py`): el
descriptor del snapshot va **plano** en el evento (no
anidado), las variantes en mayúsculas del cerebro
(`gameMode` 0/200 -> `HOLDEM`, 10/210 -> `PLO5`, 18/211 ->
`PLO6`), el formato por `roomType` (2/3/10/11 -> `torneo`,
el resto -> `cash`), y el `seq` desde 1 sin huecos por
sesión (una sesión por dispositivo: `cc:<usuario>`). Los
registros de salas que no son PPP o de paquetes
desconocidos se descartan con registro. Un evento
rechazado por el receptor se registra y NO es fatal: la
mano siguiente no queda bloqueada.

**Resolución del héroe (corrección del 2026-12-02).** `Uuid`
es `gameData.uuid`: vale **0** hasta que el juego procesa su
`UserLoginREQ`, y el registro de tráfico de ese mismo
`UserLoginREQ` se manda **antes** de extraer el uid. El
traductor fijaba `hero_uid` con el `Uuid` del primer registro
y nunca lo volvía a resolver: si ese primer registro traía
`Uuid: 0`, el snapshot quedaba retenido para siempre (ningún
asiento tiene uid 0) con el tráfico fluyendo — la app mandaba
~2,5 MB por el CC y cero mesas. Ahora: (1) un `Uuid == 0`
nunca fija `hero_uid` (se trata como aún no resuelto, igual
que ausente); (2) si el snapshot lleva retenido sin héroe, el
traductor lo re-resuelve de los asientos del `TableStatus`
actual: el último `Uuid` distinto de 0 que coincida con un
asiento sentado, o el único asiento con `isSeeCard` true (esta
segunda vía solo cuando aún no hay ningún héroe candidato, no
reemplaza un `hero_uid` ya fijado). **Diagnóstico:** el
traductor imprime en el journal, una sola vez por clave, el
motivo cuando retiene un snapshot (`snapshot retenido de
<usuario>: hero_uid no resuelto` / `se esperaba exactamente un
héroe (uid=...)`), cuando un CSPacket no trae JSON de tráfico
y cuando el receptor rechaza un evento con su código
(`receptor rechazó <tipo> seq=<n> de <usuario> (<código>)`); el
detalle de cada rechazo queda en `stats()` (`untranslated`,
`warnings`, `last_uuid`).

El cableado (`feed_server.py`, `_cc_ingest_packet` y
`_cc_apply_event`) mete cada evento ingerido por el MISMO
camino interno que usa el handler de `POST /api/feed/event`:
el resolutor de mesas dinámicas (el primer snapshot crea
la mesa por su huella `roomid` y asigna la letra desde el
usuario del panel), la unión, el consejo y el envío por
`_cc_send_advice`. El consejo vuelve por el CC como
`SCAction` a la APK de esa pantalla, sin envíos duplicados:
la ingesta usa el mismo `_cc_send_advice` que el POST, y
nunca dispara un envío por sí sola fuera de ese camino.
Todo corre bajo el mismo `_LOCK` del feed, porque el
puente atiende cada conexión en su propio hilo.

El mapa de cartas (`CC_CARD_MAP`, ruta a un JSON
`{"int_to_card": {"12": "As", ...}}`, variable de
entorno) se carga una sola vez al arrancar el puente. Sin
mapa, `hero_cards` y `board` quedan pendientes y el resto
del flujo (snapshot, hand_start, acciones, hand_end)
sigue: las cartas nunca se inventan. **El codec real de
PPP sigue sin confirmarse** (solo se cerrará con tráfico
en vivo, correlacionando los enteros de la captura con
las cartas conocidas de la mesa).

## Protocolo CC (verificado en estático contra el DEX)

- TCP en claro, puerto **19001** (variable `CC_PORT`). Un
  paquete = cabecera de 22 bytes big-endian (`int64 size`,
  `int8 type`, `int32 timestamp` en segundos, `int64 nsequence`,
  `int8 zlib`) + datos. Con `zlib = 0` (codec directo) los
  datos son el protobuf en claro. Este servidor solo habla
  `zlib = 0`; la APK lleva `cc_transfer_method="0"`.
- Conversación: `CSLogin` (tipo 0, `deviceId`/`password` de la
  `config` de la APK) -> `SCLogin` (tipo 1,
  `loginSuccess=true`, `workMode=2` SEMIAUTOMATIC). Con
  `loginSuccess=false` la APK desconecta y reintenta en bucle.
- `CSPing` (tipo 7, vacío) cada 3 s desde la APK ->
  `SCFuelBalance` (tipo 5, `coinsQty=1.000.000`), que es lo que
  la APK usa para medir el ping y para el saldo del overlay
  (con saldo alto no aparece la etiqueta «LB»).
- `SCAction` (tipo 4): `type` (enum ACTION: BET=1, CHECK=2,
  FOLD=3, RAISE=4, CALL=5...), `subtype` (0 normal, 1 all-in),
  `delay` (ms, 800 por defecto: el overlay se ve antes de
  ejecutar), `amount` (float32, fichas a AÑADIR, tal cual las
  da el cerebro), `message` (p. ej. «CALL 20», lo que muestra
  el overlay), `arguments` (JSON, vacío en jugadas normales).
  No hay ACK. Una sola orden por turno: si llega otra antes
  de ejecutar, la APK descarta la anterior (solo sobrevive la
  última programada).

## Quién recibe la orden

El puente es letra -> usuario del panel -> `deviceId` CC:

1. El evento que produce el consejo llega con su `source_screen`
   (la letra) y su token del panel.
2. El panel resuelve la letra a su usuario (`assignment_for_letter`).
3. La APK se identifica en su `CSLogin` con ese mismo usuario
   como `deviceId` (la APK modificada escribe tras su login
   `config = "45.32.207.189:19001:<usuario>:cc"`).
4. El cerebro manda el `SCAction` a la conexión CC de ese
   `deviceId`.

Con varias pantallas en la unión, el consejo es el del asiento
«yo» de la mesa: solo se envía si la pantalla que publicó el
evento es la dueña de ese asiento, para no mandar a otra
pantalla la jugada de otro héroe. Sin consejo disponible, sin
letra, sin usuario o sin conexión CC, no se manda nada.

La contraseña del `CSLogin` se acepta siempre y solo se
registra: por eso la APK escribe la cadena fija `"cc"` y NO la
clave del panel, que no debe viajar en claro por este canal
(el canal CC es en claro por diseño de la APK; la clave del
panel solo viaja por el login HTTPS del panel).

## Arranque y variables

El puente arranca solo con el servidor (`feed_server.py`,
`main()`), en el mismo host que el feed HTTP y en el puerto
`CC_PORT` (19001). Variables:

| Variable | Defecto | Qué hace |
|---|---|---|
| `CC_ENABLED` | `1` | `!= 1` apaga el puente (el feed sigue). |
| `CC_PORT` | `19001` | Puerto TCP del servidor CC. |
| `CC_ACTION_DELAY_MS` | `800` | Retardo del SCAction (ms). |
| `CC_FUEL_COINS` | `1000000` | Saldo que se responde al ping. |
| `CC_CARD_MAP` | *(vacío)* | Ruta a un JSON `{"int_to_card": {...}}` con el mapa de enteros PPP a cartas (p. ej. `{"12": "As"}`). Sin él, las cartas quedan pendientes y el resto del flujo sigue. Se carga una sola vez al arrancar el puente. |

Al arrancar, el registro dice: `Puente CC activo en
0.0.0.0:19001 (el consejo llega a la APK como SCAction).`
Cada envío deja una línea: `CC: consejo CALL 20.0 mesa 2
letra A usuario jugador1 -> enviado` (o `SIN CONEXIÓN CC`).

El servidor se construye con `SO_REUSEADDR` activo (subclase
`_ReuseAddressTCPServer` con `allow_reuse_address = True` como
atributo de clase): antes se asignaba después de construir el
servidor, cuando el puerto ya estaba enlazado sin él, y un
reinicio inmediato tras una conexión CC reciente fallaba con
`[Errno 98] Address already in use` (el socket quedaba en
TIME_WAIT; pasó en 4 de 6 reinicios el 2026-12-02).

## Lado de la APK (resumen)

- La APK modificada (Camino B) hace login contra
  `POST /panel/api/login` por HTTPS con la huella fijada, y
  escribe: `config = "45.32.207.189:19001:<usuario>:cc"`,
  `selected_room=2` (PPP), `use_cc=true`,
  `cc_transfer_method="0"`, `actions_enabled=true`, `daemon=0`.
- `MyService` conecta el CC al arrancar si la `config` es
  válida (4 partes por `:`, puerto > 0). Sin `config` válida,
  la extracción local sigue funcionando pero no llegan órdenes.
- El interruptor `actions_enabled` de la APK sigue mandando:
  si está apagado, la APK muestra «Bot moves disabled» y no
  ejecuta.

## Los modos del overlay (SCSettings)

El overlay solo muestra los botones de juego y de modo
(PLO5/PLO6, Manual/Semiautomático/Automático) cuando el
servidor CC le envía un `SCSettings` (tipo 11) con
`code == "SETTINGS"`. `Overlay.syncModes()` apaga los 16
botones en cada pasada si no hay ese mensaje: por eso en la
prueba del 2026-12-02 el cuadrito solo mostraba el
interruptor y el tráfico, sin los tres modos. No fue un bug
de la APK: el login original tampoco alimentaba los modos,
siempre venían del servidor CC del operador.

El puente manda el `SCSettings` tras cada `CSLogin` (y en
cada reconexión), con este payload (JSON en el campo `data`,
protobuf campo 1):

```json
{"code": "SETTINGS", "gameTypes": {"options": {
  "ALL": ["plo5", "plo6", "manual", "semiautomatic", "automatic"],
  "selectedGameType": "plo5",
  "selectedMode": "semiautomatic"}}}
```

Los nombres del arreglo `ALL` van en minúscula (el overlay
los pasa por `toLowerCase` antes de resolver el ID del
layout); `selectedMode` debe coincidir en caso con su
entrada del arreglo. Si los botones aparecen pero ninguno
queda marcado como activo, probar `selectedMode` en
mayúsculas.

Cuando el usuario toca un modo en el overlay, la APK manda
`CSSettings` (tipo 14) con `{code: "SETTINGS",
settings: {game_type, working_mode}}`. El puente lo guarda
por dispositivo (visible en `connected_devices()` como
`working_mode` / `game_type`) y le devuelve un `SCSettings`
con esa selección, para que el marcado no se pierda en la
siguiente sincronización del overlay. El modo elegido
sobrevive a la reconexión del mismo dispositivo.

El `workMode=2` del `SCLogin` NO tiene nada que ver con
esto: nadie en la APK lo conecta con el selector de modo.

## Pruebas

`tests/test_cc_server.py` (13 pruebas, cliente simulado haciendo
de APK: handshake, ping, SCAction, reconexión, rechazo de
codec, SCSettings tras el login, CSSettings y su eco) y
`tests/test_cc_ingest.py` (11 pruebas: CSPacket encode -> parse
-> traducido -> aplicado; el mock del laboratorio da 11 eventos
con seq 1..11; una mano PLO5 completa por el camino interno
crea la mesa con huella «101», asigna la letra A a jugador1 y
produce SCAction; paquete malformado y JSON desconocido no
tumban nada; sin mapa de cartas, `hero_cards`/`board` quedan
pendientes y el resto aplica; un CSPacket malformado no cierra
la conexión CC del puente real) y
`tests/test_cc_wiring.py` (4 pruebas del enganche
feed -> CC con dobles falsos). Correr:

```
python3 -m unittest discover -s tests
```

La suite completa está en 95 pruebas en verde.

## Límites declarados

- El canal CC es en claro (diseño de la APK, codec 0). La
  clave del panel nunca va por ahí (se usa la cadena fija
  `"cc"`); el `deviceId` (usuario del panel) sí viaja en claro.
- No hay confirmación de ejecución: el servidor sabe que
  envió el `SCAction`, no que la APK lo ejecutó (la APK solo
  lo confirma en su overlay: «Applied action: ...»).
- El `SCAction` se envía una vez por consejo, en el POST del
  evento que lo produce (`hero_cards`). Releer el consejo por
  `GET /api/feed/advice` no reenvía la orden.
- El valor de fichas de un CALL en PPP se verifica en vivo en
  el emulador (los informes del laboratorio difieren en si el
  CALL lleva el monto o 0); el puente manda el `amount` del
  cerebro tal cual.
- `CSPacket` (tipo 6, tráfico de mesa desde la APK) ahora es
  el camino de entrada de los datos de la mesa (ver la
  sección de arriba). El feed HTTP sigue aceptando eventos
  POST como antes, y el alimentador del laboratorio sigue
  sirviendo para pruebas, pero ya no hace falta en el PC del
  usuario para jugar.
- La ingesta por CC NO hace latido del panel (no hay token
  en ese canal): la presencia («último latido») de un jugador
  sigue quedando en su hora de login. Y confía en el
  `deviceId` del `CSLogin` como usuario, igual que ya hacía
  el puente para el `SCAction`: quien conecte al 19001 con
  un `deviceId` podría inyectar tráfico como ese usuario; no
  se añadió autenticación nueva a este canal.
- El codec real de cartas de PPP, el `hand_id` y la
  semántica de `ActionBRC.chips` (incluido el valor de fichas
  de un CALL) siguen sin verificarse: solo se cierran con
  tráfico en vivo.

## Estado instantáneo del puente CC y la ingesta (cc-estado y /salud)

Problema que resuelve: hasta ahora, saber si llegan los datos al
cerebro exigía entrar a la consola Vultr (30-60 min por revisión).
Los contadores ya vivían en memoria; lo único que faltaba era
exponerlos. Ahora se ven en segundos, sin entrar al servidor.

### Qué cuenta cada lado

- **Puente** (`CCBridge.stats()`, `app_local/cc_server.py`): por
  dispositivo (usuario del panel), acumulados desde que arrancó el
  proceso y que sobreviven a las reconexiones y a las
  desconexiones: CSLogin recibidos, CSPackets recibidos, CSPings
  recibidos, SCAction enviados, y el último visto de cada tipo
  (`last_login`, `last_packet`, `last_ping`, `last_scaction`).
  También cuenta cuántos CSPackets llegaron en el último minuto.
  Antes, `packets` se reiniciaba a 0 en cada CSLogin; ahora se
  arrastra entre reconexiones (y `connected_devices()` también lo
  muestra acumulado).
- **Ingesta** (`CcTranslator.stats()`, `app_local/cc_ingest.py`):
  por dispositivo, CSPackets recibidos, registros PPP procesados,
  eventos aplicados (y por tipo), descartados con su motivo
  (`descartados_por_motivo`, con las claves que ya usaba el
  traductor: `json_invalido`, `packetid_sin_mapeo`,
  `receptor_rechazo`, `sin_mano_activa`, `sin_hand_id`, etc.),
  últimos descartes (los 5 últimos, con `packet_id` y `reason`),
  cartas pendientes por falta del mapa de cartas
  (`cartas_pendientes_codec`, una vez por qué+mano) y si hay
  hero_cards pendientes ahora mismo, y las marcas de tiempo de
  última aplicación y último rechazo. La lista de descartes está
  capada a los últimos 50 para que no crezca sin límite.
- **Global** (`feed_server.py`, `_CC_INGEST_STATS`): paquetes que
  entraron al callback de ingesta y paquetes descartados por
  excepción antes de llegar al traductor.

### GET /panel/api/admin/cc-estado (sesión de admin)

En `_panel_get`, junto a `/panel/api/admin/mesas-activas`, con la
misma autenticación (`_require_admin()`, cookie `panel_admin`).
Devuelve `desde` (arranque del proceso), el estado del puente
(activo, puerto), el mapa de cartas (cargado, nº de códigos), los
contadores globales de ingesta y una fila por dispositivo con sus
contadores del puente y su ingesta (letra, mesa, huella, snapshot
enviado, avisos y pendientes incluidos). **Nunca cartas ni datos
de juego: solo contadores, tiempos y motivos.**

Ejemplo de lectura mientras Hugo juega: un dispositivo conectado
con `packets` subiendo y `eventos_aplicados` en 0 y `descartados`
subiendo con motivo `receptor_rechazo` dice que la app sí manda y
la ingesta lo está tirando; `packets` en 0 con el dispositivo
conectado dice que la app no manda paquetes de juego (solo pings);
`cartas_pendientes_codec` mayor que 0 con `hero_cards` aplicado en
0 dice que las cartas llegan pero no hay mapa para traducirlas.

### GET /salud (público, sin sesión)

`{"ok": true, "servidor": "feed", "cc": {...}}`. Los mismos
totales en agregado, **sin identificadores**: dispositivos CC
conectados, CSPackets recibidos (total y último minuto), eventos
aplicados, descartados, último paquete recibido, última aplicación
y último rechazo (timestamps ISO), si hay cartas pendientes y si
hay mapa de cartas cargado, y `desde`. Ni usuarios, ni letras, ni
mesas, ni huellas, ni cartas, ni datos de juego. Es lo que Nena
consulta por HTTPS desde fuera, sin sesión, cada pocos segundos,
para decir si llegan los datos sin entrar a Vultr ni pedir códigos.

### Pruebas

`tests/test_cc_estado.py` (8 tests): contadores del puente con la
APK simulada (login/ping/paquete/consejo) y su supervivencia a la
reconexión y a la desconexión; contadores de la ingesta con una
mano PLO5 completa más descartes, y sin mapa de cartas (las cartas
pendientes se cuentan); el endpoint con sesión (200, contadores
correctos, sin cartas) y sin sesión (401); `/salud` con los
agregados sin identificadores y sin puente (ceros, sin fallar).
Dos tests más fijan la forma que lee la tarjeta del panel: todos
los campos que muestra (incluidos `snapshot_sent`, `warnings`,
`table`, `mesa_creada` y el `reason` de cada descarte) y el caso
de solo login + ping sin paquetes (`ingesta` nula, último paquete
nulo). La lógica de presentación de la tarjeta (solo
dispositivos conectados; mesas en dos grupos) se verifica con
node sobre las funciones puras de `panel.html`, no con la suite
de Python.

### La tarjeta del panel («Puente CC — datos en vivo»)

En `panel.html`, sección «Mesa», junto a «Mesas activas», la
tarjeta consulta `GET /panel/api/admin/cc-estado` cada 5 s **solo
mientras está abierta y la página está en primer plano** (mismo
patrón que la vista de cartas en vivo: arranca al entrar a la
sección Mesa, se detiene al salir, al cerrar la tarjeta o al
ocultar la página; tráfico cero fuera de la vista). **Solo lo
vivo: muestra únicamente los dispositivos conectados ahora mismo**
— una pantalla que se desconecta desaparece de la lista (su
historial queda en el servidor) — y por dispositivo un semáforo
(verde parpadeando si llegaron paquetes en los últimos 60 s, rojo
si está conectado pero lleva más de 60 s sin paquetes), su letra,
la mesa nº y la huella en la que está sentada ahora, paquetes
recibidos, pings y consejos enviados, eventos aplicados y
descartados con su motivo, los últimos descartes con `packet_id`
y motivo, si el snapshot ya se envió, las cartas pendientes por
falta del mapa, y la última vez de paquete, aplicación y rechazo.
Arriba, los totales globales (paquetes y excepciones) y si el mapa
de cartas está cargado. La tarjeta **no lista mesas**: solo dice
en qué mesa está cada pantalla conectada. **Nunca muestra valores
de cartas ni datos del juego** (sin apuestas, bote ni stacks):
solo contadores, motivos y tiempos, igual que el endpoint, que ya
los garantiza sin cartas.

La vista «Mesas activas» cambió en la misma línea (solo
presentación, ninguna mesa se borra): ahora separa arriba **«En
vivo ahora»** (mano en curso, punto verde parpadeando) y debajo
**«Sin mano en curso»** (punto gris, sin alarmar), con chip
«prueba» en las mesas cuyo nombre dice «Mesa de prueba» — el
servidor no trae otra marca de prueba. Así las mesas creadas sin
mano no se mezclan con las que están jugando.
