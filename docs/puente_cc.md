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

**Mapeo por contenido (alias de PacketId).** El traductor
clasifica por `PacketId` con el mapa de §4.1 del informe
PPP-focus (18 entradas: `RoomInfo`/`ClubRoomInfo`,
`TableStatus`/`TableStatusBroadcast`, `DealerInfoRSP`,
`HandCardRSP`, `RoundStartBRC`, `ActionBRC`,
`ActionNotifyBRC`, `WinnerRSP`, `BombPotStartBRC`,
`HandsInfo`, `RoundOverBRC`, `RoundVpipBRC`, `GameDataRSP`,
`AnteBRC`, `AddonBRC`, `BlindStatusBRC`). Además mapea
directamente `HandsInfoRSP` (la respuesta que trae la lista
de manos, `HandsInfoRSP.info`, verificado §4.2): cada
`HandsInfo` de la lista registra su `id` como candidato a
`hand_id` y solo la mano activa emite sus boards desde
`kRound`, igual que `HandsInfo`. Y cuando un `PacketId` no
está en el mapa, el traductor lo encamina **por el contenido
de su `Json`** antes de descartarlo: `roomid`+`seatNum`+
`gameMode` -> RoomInfo; lista `seat` de asientos (o bajo
`info`) -> TableStatus; `bigBlind`+(`dealer` o
`smallBlind`) -> DealerInfo; `card1`..`card6` del héroe sin
`seatid` ni `uid` -> HandCard; `stage`+`board` (o `card`,
como `CRoundRD`) -> RoundStart; `seatid`+(`actionType` o
`type`, como `ActionRD`)+`chips`, sin `player` ->
Action; lista `winner`/`winners` -> Winner;
`bombpotTimes`+`handCard` -> BombPotStart; `id`+`kRound` ->
HandsInfo; `info` lista de manos -> HandsInfoRSP, `info`
lista con `ante` -> Ante. El ruido sigue descartado por
diseño con su motivo: los latidos (`HeartBeatRSP`/`REQ`) y
las cartas mostradas de otro asiento (`ShowMyCardBRC`) no
tienen campos de mesa y quedan en `packetid_sin_mapeo`; los
ecos `ClientToServer` se descartan antes de intentar el
encaminamiento. Lo que el contenido no identifica (p. ej.
`data` solo-`PacketData` sin `Json`, o el `PacketData` de
los PacketId con «PokerBros») sigue pendiente de la captura
en vivo; ver «Límites declarados».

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
  `delay` (ms, pausa aleatoria por decisión — ver «Pausa de
  meditación» abajo —; el overlay se ve antes de ejecutar),
  `amount` (float32, fichas a AÑADIR, tal cual las
  da el cerebro), `message` (lo que muestra el overlay; ver
  «Números en pantalla» abajo), `arguments` (JSON, vacío en
  jugadas normales).
  No hay ACK. Una sola orden por turno: si llega otra antes
  de ejecutar, la APK descarta la anterior (solo sobrevive la
  última programada).

## Números en pantalla

La pantalla muestra los montos en otra escala que las fichas
del tráfico (un CALL de 8 fichas se ve como 0.28), y el
overlay debe mostrar los números de la pantalla: el `message`
del SCAction lleva la cantidad en la unidad de la pantalla
(«CALL 0.28»), mientras el `amount` sigue en fichas del
tráfico (8.0) — la ejecución no cambia, la APK sigue poniendo
la cantidad correcta en fichas. Nada se multiplica en el
sistema: es la misma ficha contada en otra escala, solo
presentación.

El factor es por mesa y viaja con el snapshot: el traductor
(`cc_ingest.py`, `display_factor`) lo deriva de la ciega
chica en fichas y de `RoundHint.blind` — factor =
(RoundHint.blind / 100) / ciega chica en fichas (PLO5: 0.035;
doble: 0.03) — y lo declara como `display_factor` en el
descriptor; el feed lo guarda en la mesa (`feed.declared`) y
lo pone en cada decisión (`decision["display_factor"]`), y
`feed_server._cc_send_advice` lo completa desde la mesa si la
decisión aún no lo trae. El puente (`cc_server.py`,
`screen_amount` en `send_decision`) multiplica el `amount`
por el factor y redondea a 2 decimales para el `message`. Sin
factor en la mesa (sin RoundHint), el mensaje cae a las
fichas del tráfico («CALL 8») y el envío nunca se rompe.

## Pausa de meditación

El SCAction se manda DE INMEDIATO cuando la decisión está
tomada — el texto del consejo llega rápido al overlay — pero
la ACCIÓN (el clic) se toma después, con una pausa aleatoria
POR DECISIÓN (`decision_delay_ms()` en
`app_local/cc_server.py`): un solo rango, 2000–6000 ms,
para TODAS las decisiones. El retraso VARIABLE enmascara el
motivo ante los rivales (no saben si se tarda por duda o por
buena mano); la decisión en sí no cambia, solo el momento de
la acción. En MANUAL el consejo llega lo más rápido que se
pueda, sin retraso: Hugo lee el mensaje y decide si lo sigue
o no; los 2–6 s son su tiempo para meditarlo antes de
picarle él. El tope es 6000 y no 8000 porque en el código no
hay ninguna señal en vivo del temporizador de turno del
juego: `CALLTIME` es solo el tipo 28 del protocolo CC y
`calltimeMinutes` la duración configurada de la mesa, no una
cuenta atrás del turno en curso. Un retardo explícito del
llamador (`delay_ms` de `send_decision`/`send_action`) se
usa tal cual, sin aleatoriedad ni tope; y un retardo fijo en
el constructor del puente (o la variable
`CC_ACTION_DELAY_MS`) también fija el retardo para todas.
Todo en fichas y ciegas; el `delay` es tiempo, no dinero.

## Quién recibe la orden

El puente es letra -> DISPOSITIVO -> `SCAction`:

1. El evento que produce el consejo llega con su `source_screen`
   (la letra) y su token del panel.
2. El panel resuelve la letra a su asignación, que guarda la
   CLAVE DE DISPOSITIVO (`usuario` o `usuario-AndroidID`).
3. La APK se identifica en su `CSLogin` con el usuario del panel
   como `deviceId` (la APK modificada escribe tras su login
   `config = "45.32.207.189:19001:<usuario>:cc"`) y con su
   AndroidID en el campo 7 (`serial`).
4. El cerebro manda el `SCAction` a la conexión CC de esa clave
   de dispositivo.

Con varias pantallas en la unión, el consejo es el del asiento
«yo» de la mesa: solo se envía si la pantalla que publicó el
evento es la dueña de ese asiento, para no mandar a otra
pantalla la jugada de otro héroe. Sin consejo disponible, sin
letra, sin dispositivo o sin conexión CC, no se manda nada.

## Multi-sesión: un usuario, varios emuladores (2026-12-03)

El mismo usuario del panel puede jugar a la vez desde VARIOS
emuladores, cada uno con una cuenta de juego distinta. Cada
emulador es una pantalla aparte:

- **Clave de dispositivo** = `usuario` + `-` + AndroidID (campo
  7 del `CSLogin`, que la APK ya manda; verificado en el pcap
  vivo del 2026-12-03: jugador1 `43827d55533492b0`, jugador2
  `258634aeb3e3871d`). Con `-`, nunca `:` (rompería el parseo
  de la config de 4 partes). Sin serial, la clave es solo el
  usuario (un solo dispositivo, como antes). **No hizo falta
  ningún cambio en la APK.**
- **Puente CC** (`app_local/cc_server.py`): las conexiones se
  llevan por clave de dispositivo, no por usuario. Dos
  conexiones del mismo usuario con AndroidID distinto coexisten
  (antes la segunda reemplazaba a la primera). Cada `SCAction`
  se enruta a la conexión de su dispositivo; el campo `deviceId`
  DENTRO del `SCAction` sigue siendo el usuario del panel.
- **Letras** (`app_local/panel_core.py`): se asignan por
  (mesa, clave de dispositivo), no por (mesa, usuario). Dos
  pantallas del mismo usuario en la MISMA mesa reciben letras
  distintas (la primera en sentarse = A, la segunda = B). El
  mismo usuario en mesas DISTINTAS sigue funcionando (cada
  roomid es una mesa aparte). Al caer la conexión de un
  dispositivo se liberan solo SUS letras automáticas.
- **Panel**: la tarjeta «Puente CC — datos en vivo» muestra por
  dispositivo (nombre = usuario, más el AndroidID corto para
  distinguir los emuladores); `cc-estado` devuelve `usuario` y
  `android_id` por fila.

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
| `CC_ACTION_DELAY_MS` | *(vacío)* | Retardo fijo del SCAction (ms). Sin ella, pausa aleatoria por decisión (2500–4500 ms; FOLD 3500–6000 ms; tope 6000 ms). |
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
  "ALL": ["plo5", "plo6", "holdem", "manual", "semiautomatic", "automatic"],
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

## Hold'em por el CC

El camino de datos por CSPacket ya sirve mesas Hold'em, sin
tocar la APK:

- El traductor (`cc_ingest.py`) mapea `gameMode` 0/200 a la
  variante `HOLDEM` (ver arriba): el héroe recibe 2 cartas
  propias (`HandCardRSP` con `card1`/`card2`) y el consejo
  sale del cerebro de Hold'em (`holdem_brain.py`), no del de
  Omaha. El perfil de la marcha se traduce con
  `HOLDEM_PROFILE_BY_GEAR` (BASE_C1/BASE → EQUILIBRADO,
  SUELTO/MUY_SUELTO → AGRESIVO).
- La fila de variantes del overlay es solo de muestra (la
  variante la define la mesa en la que se sienta el jugador);
  `"holdem"` está en el arreglo `ALL` del `SCSettings` para
  que aparezca junto a `plo5`/`plo6`.
- Las mesas Hold'em de PPPoker son de 6 o de 9 asientos: el
  modelo de mesa acepta de 5 a 9 asientos (antes 5..7) en
  todo el camino (tablas, sesión, snapshot, traductor CC).
- Sin bote ni cantidad por igualar no hay decisión que
  tomar: al inicio de la mano, si el héroe es la ciega
  chica, el consejo devuelve no disponible («la ciega es un
  posteo forzado, no una decisión») en lugar de pedirle al
  motor Hold'em que decida — ese motor rechaza
  `pot + to_call <= 0`. El posteo lo hace el juego, no el
  cerebro; el primer consejo real llega cuando el turno
  vuelve al héroe con bote.

## Pruebas

`tests/test_cc_server.py` (14 pruebas, cliente simulado haciendo
de APK: handshake, ping, SCAction, reconexión, rechazo de
codec, SCSettings tras el login, CSSettings y su eco — incluido
`holdem`) y
`tests/test_cc_ingest.py` (15 pruebas: CSPacket encode -> parse
-> traducido -> aplicado; el mock del laboratorio da 11 eventos
con seq 1..11; una mano PLO5 completa por el camino interno
crea la mesa con huella «101», asigna la letra A a jugador1 y
produce SCAction; **una mano Hold'em completa (21 eventos) por
el mismo camino, con consejo del motor Hold'em, y el arranque
de una mano Hold'em en mesa de 9 asientos (huella «103») con
consejo al volver el turno al héroe**; paquete malformado y JSON
desconocido no tumban nada; sin mapa de cartas, `hero_cards`/`board` quedan
pendientes y el resto aplica; un CSPacket malformado no cierra
la conexión CC del puente real) y
`tests/test_cc_wiring.py` (4 pruebas del enganche
feed -> CC con dobles falsos). Correr:

```
python3 -m unittest discover -s tests
```

La suite completa está en 101 pruebas en verde.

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
enviado, avisos y pendientes incluidos). Cada fila trae además
`usuario` y `android_id` para distinguir dos emuladores del mismo
usuario (multi-sesión). **Nunca cartas ni datos de juego: solo
contadores, tiempos y motivos.**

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

Bajo los descartes por motivo, la tarjeta muestra además la **lista
de PacketIds sin mapeo** (`sin_mapeo_por_packetid` por dispositivo
en el endpoint): cada `PacketId` que el traductor no reconoce, con
su conteo, agregado sobre los últimos 50 descartes de esa pantalla
— por ejemplo `HeartBeatRSP: 868`. Es la lista que decide el
arreglo del traductor: si `RoomInfo`, `TableStatus` o
`DealerInfoRSP` llegan con otro nombre, aparecen aquí y se mapean
en el siguiente cambio; si no aparecen, es que nunca llegan y el
problema está aguas arriba (la app o el proxy no los mandan). El
journal también deja una línea por motivo de descarte (una vez por
motivo y dispositivo, en `_register_untranslated`), así que cada
motivo queda visible sin ensuciar el journal por paquete.

La vista «Mesas activas» cambió en la misma línea (solo
presentación, ninguna mesa se borra): ahora separa arriba **«En
vivo ahora»** (mano en curso, punto verde parpadeando) y debajo
**«Sin mano en curso»** (punto gris, sin alarmar), con chip
«prueba» en las mesas cuyo nombre dice «Mesa de prueba» — el
servidor no trae otra marca de prueba. Así las mesas creadas sin
mano no se mezclan con las que están jugando.

### Robustez de la ingesta

Cuando el snapshot no sale, el journal dice **qué pieza falta**:
`snapshot retenido de <usuario>: falta RoomInfo (aún no llega)`,
`falta TableStatus` o `falta DealerInfoRSP (aún no llega; el
snapshot espera sb/bb)` — una línea por pieza y dispositivo
(`_log_once`), y la misma advertencia queda en `warnings[]` de
`cc-estado`. Sin esas piezas ni siquiera hay una línea: ese era
el silencio que dejaba el diagnóstico a ciegas.

Un registro sin `Json` (solo `PacketData`) deja además la **forma
del PacketData** en el journal, una línea por `PacketId`:
`PacketData string len=N inicio='…'` (primeros 80 caracteres si
son imprimibles), `PacketData bytes len=N inicio=<hex>` o
`sin PacketData`. El motivo de descarte sigue siendo `sin_json`;
el `PacketData` no se decodifica (eso exige el esquema PPP).

Los **códigos de carta/board, `tid`, `num_seats`, `roomid` y
`gameid` se aceptan como strings**: el JSON de protobuf renderiza
los int64 como texto, así que un `"12"`, un `tid: "101"` o un
`gameid: 12345` ya no se pierden (helpers `_code_int` y `_as_id`,
junto a `_as_int`, que ya aceptaba strings desde la lista de
sin mapeo).

**Contenido de mesa gana sobre la dirección**: un registro de
mesa con `Json` se procesa aunque venga como `ClientToServer`.
Los PacketIds de mesa son `RoomInfo`, `ClubRoomInfo`,
`TableStatus`, `TableStatusBroadcast`, `DealerInfoRSP`,
`HandCardRSP`, `RoundStartBRC`, `ActionBRC`, `WinnerRSP`,
`BombPotStartBRC`, `HandsInfo` y `AnteBRC`. Las notificaciones
y estadísticas (`ActionNotifyBRC`, `RoundVpipBRC`, `GameDataRSP`,
`RoundOverBRC`, `AddonBRC`, `BlindStatusBRC`) y los PacketIds
sin mapeo siguen descartándose como eco cuando vienen como
`ClientToServer`.
## Despliegue en un solo comando (`desplegar.sh`)

El despliegue ya no se hace pegando comandos uno por uno en la consola.
El script `desplegar.sh` hace todo el procedimiento probado de
las PR #4–#13 y se queda en un solo veredicto.

### Cómo correrlo

Desde la consola noVNC de cerebro-omaha, como root, en `/opt/cerebro`,
pegar una sola línea (el guion bajo no se escribe directo en noVNC:
pegar con el portapapeles, que lo transmite bien):

```console
cd /opt/cerebro && bash desplegar.sh <SHA-de-main-tras-el-merge>
```

El SHA es el head de `main` tras fusionar la PR (el commit de merge
que devuelve GitHub). Sin ese dato el script no arranca.

### Qué comprueba, en orden

1. `git pull` y que el HEAD resultante sea exactamente el SHA dado;
   si no coincide, falla sin seguir.
2. Suite completa (`python3 -m unittest discover -s tests`); reinstala
   `treys` solo si falla su import. Imprime la línea `Ran … OK` y
   falla si hay un solo fallo.
3. `systemctl restart cerebro`.
4. Servicio activo y puertos 8765 + 19001 en el mismo proceso python3.
5. `GET /salud` dice ok.
6. Handshake CC en vivo con `/tmp/cc_test.py` (SCLogin + SCSettings +
   Fuel 1,000,000). Si el archivo no existe, avisa y sigue.
7. El panel servido contiene la tarjeta (`Puente`, `cc-estado`).
8. `data/feed_config.json` con las tablas 1, 2 y 3 en `externa`.
9. La fila de anuncio (`actualizacion`, id=1) sin cambios: se lee
   antes del pull y se compara después del reinicio.

Al final imprime una sola línea:

```text
VEREDICTO: DESPLIEGUE OK head=<sha> pid=<pid>
```

o, si algo falla:

```text
VEREDICTO: FALLO paso=<paso>
```

### La regla del segundo reinicio

El puente CC a veces no levanta al primer reinicio (`[Errno 98]
Address already in use`, visto tras la PR #10). El script ya lo
contempla: si el puerto 19001 no está tras el primer reinicio,
reinicia una segunda vez y vuelve a comprobar. Máximo 2 reinicios
en total; si tras el segundo sigue sin 19001, el veredicto es FALLO
y no se toca código.

### Si falla

Parar ahí. Anotar el paso del veredicto y lo que imprimió ese paso.
No reintentar a ciegas: un segundo `bash desplegar.sh …`
repite el pull (que ya estará al día) y la suite, pero si el fallo
fue el reinicio o una verificación, mirar primero el journal
(`journalctl -u cerebro -n 100`) y `/tmp/suite.log` o
`/tmp/handshake.log` según el paso.

### Solo verificar, sin desplegar

```console
cd /opt/cerebro && bash desplegar.sh --verificar-solo
```

Corre solo las comprobaciones (servicio, puertos, /salud, handshake,
panel, config y anuncio), sin pull, sin suite y sin reinicio. Sirve
para mirar el estado del servidor en cualquier momento.

### Qué NO hace el script

No toca código, base de datos, claves, contenido del panel ni UFW
más allá de pull + restart + lecturas. No instala nada salvo `treys`
cuando su import falla. No pide nada interactivo ni usa sudo (la
consola ya es root).

## Decodificador protobuf de PacketData (`app_local/ppp_protobuf.py`)

Algunos registros PPPoker llegan por el puente CC con `data` = solo
el `PacketData` (base64 del cuerpo protobuf, sin envoltura toLogString
con `Json`). El mecanismo de decodificación existe solo en el APK
(clase `shell.ppp.<PacketId>` + `parseFrom`); este módulo lo
reimplementa con el formato de cable protobuf y las tablas de campos
del informe PPP-focus §2. Solo stdlib, sin runtime protobuf ni clases
generadas.

### Uso

```python
from app_local.ppp_protobuf import decode_packet_data

d = decode_packet_data("RoomInfo", "<base64>")
# {'roomid': 9, 'roomName': 'Mesa', 'seatNum': 6, 'gameMode': 10, ...}
# o None si el PacketId no tiene tabla, el base64 es inválido o los
# bytes no parsean.
```

Devuelve un dict campo→valor (anidados como dicts, repetidos como
listas). Los códigos de carta quedan como INT: el codec int→carta es
un mapa aparte (`CC_CARD_MAP`), este módulo nunca inventa letras.
Los números de campo fuera de la tabla se saltan por tipo de cable.
Un mensaje anidado sin tabla (p. ej. `SeatStatus`) se devuelve como
bytes crudos, para no perder el dato.

### PacketIds con tabla

`RoomInfo`, `TableStatus`, `HandsInfo` (+ `PlayerHands` anidado),
`ActionBRC`, `ActionREQ`, `RoundStartBRC`, `RoundOverBRC`,
`HandCardRSP`, `BombPotStartBRC`, `WinnerRSP` (solo campo `winner`).

### Sin tabla todavía

`DealerInfoRSP`, `ClubRoomInfo`, `SeatStatus`, `UserBrief`,
`CRoundRD`, `ActionRD`, `ActionNotifyBRC`, `MultiBoard`,
`WinningInfo`, `AnteBRC`, `AddonBRC`, `BlindStatusBRC`,
`RoundVpipBRC`, `GameDataRSP`, las envolturas `TableStatusBroadcast`
/ `HandsInfoRSP`, `ShowMyCardBRC` (sin forma en el material) y
`TableGameOverRSP`. Sus números de campo se pueden extraer de los
decompilados en `output/analysis/ppp/shell/` (lectura plana); la
captura en vivo decide cuáles urgen.

### Plegado pendiente (no hecho en esta rama)

Cablear en `cc_ingest.py` la ruta `json_invalido` / `sin_json` hacia
`decode_packet_data`: cuando un CSPacket traiga solo PacketData y su
`type` (PacketId) tenga tabla, decodificarlo y pasarlo por
`translate_record` como si trajera `Json`. Ese plegado es un paso
aparte, con sus tests.

## Plegado de la captura de 120 s (2026-12-02, juego real)

Captura en el 19001 mientras Hugo jugaba: 970 paquetes TCP, 453
tramas — 293 CSPacket (todos IN, app→puente), 80 CSPing, 80
SCFuelBalance. 0 CSLogin / 0 SCAction (conexión ya establecida).
33 PacketIds distintos. Archivos en la caja: `/tmp/cc-capture2.pcap`
+ `/tmp/captura_analisis.txt`. Veredictos del checklist (14 ítems,
`report_datos_tratamiento.md` §f) en
`~/workspace/apk_lab/output/report_plegado_captura.md`.

### El Json vivo viene en snake_case

El hallazgo grande: el Json de toLogString trae los nombres de
campo del proto (snake_case: `action_type`, `hand_chips`,
`seat_num`, `game_mode`, `room_name`, `big_blind`...), y el
traductor leía camelCase (nombres Java del informe §2). Probado
antes del plegado: un ActionBRC vivo se descartaba con
`actionType sin valor numérico`. El mock del laboratorio y el
fixture usan camelCase, así que el desajuste no se veía en las
pruebas. `_Record` normaliza ahora las claves del Json a camelCase
(recursivo, `_normalize_keys` / `_to_camel`); los valores no se
tocan y las claves de una palabra no cambian. Si ya existe la
forma camelCase, esa manda.

### RoomInfo y TableStatus: 0 en 120 s de juego (y en 47 min)

No llegó ningún `RoomInfo` ni `TableStatus` en toda la ventana,
pero sí `DealerInfoRSP` 4x, `HandCardRSP` 2x, `RoundStartBRC` 5x
y `ActionBRC` 22x: los eventos de mano fluyen, los descriptores
de mesa no se re-emiten durante el juego. **Con solo esa ventana
no se podía construir un snapshot**: sin `RoomInfo` no hay roomid
(huella), variante ni seatNum; sin `TableStatus` no hay asientos
con uid (el `startInfo` de DealerInfoRSP no trae uid/name). La
lista de salas de `ClubRoomRSP.info[]` es el lobby, no la mesa
sentada: no se usa como mesa. No se inventa snapshot.
**Prueba hecha (re-entrada, Hugo con jugador2, 2026-12-02/03)**:
salió de la mesa, la cerró y volvió a entrar mirando la tarjeta
del panel — `RoomInfo` 0 y `TableStatus` 0 en TODA la captura en
vivo (`/tmp/cc-live.pcap`, 5424+ paquetes, ~47 min, incluida la
re-entrada completa). **El camino limpio NO existe**: ni al entrar
llegan `RoomInfo`/`TableStatus`. La vía por indicios es la ÚNICA
vía; no se espera el camino limpio.

**Segundo plegado (muestras líneas 76-143 de la misma captura,
2026-12-02): el snapshot SÍ se puede construir por indicios desde
la segunda mano** — ver «Snapshot por indicios» más abajo. La
primera mano en arranque en frío sigue sin snapshot; el button
SÍ tiene fuente en esa vía (ver abajo: dos `DealerInfoRSP` por
mano, el segundo con `dealer`).

Otros datos de la captura: 0/293 registros sin Json (todos JSON
completo, números JSON, nunca strings); Uuid solo 14070159 y
14070811, nunca 0 (dos pantallas); `HeartBeatREQ`/`RSP` con Json
`{}` vacío (160/293, puro latido); `ChipsBackBRC` top-level 1x
(`{"seatid": 2, "chips": 150}`); `ShowMyCardBRC` 0 en esa ventana
(2x en la captura en vivo 2026-12-02/03, con motivo explícito);
`SeatStatus` top-level 0 (solo anidado, cerrado);
`TableGameOverRSP` y `JackPotMultiBoardBRC` 0 (siguen pendientes).

### Descartes explícitos (ya no tapan `packetid_sin_mapeo`)

`EXPLICIT_DISCARD` en `cc_ingest.py` + motivos nuevos en
`_motivo_descarte` (`club_lobby`, `latido`, `chips_devueltas`,
`pendiente_muestra`, `roster_sin_snapshot`, `roster_sin_evento`):

- Club/lobby: `ClubRoomREQ/RSP`, `ClubActivityInfoREQ/RSP`,
  `ClubStormInfoREQ/RSP`, `CheckUserRoomREQ/RSP`. (`ReportGPS`
  ya no va aquí: es un reporte GPS del dispositivo, motivo
  `gps_reporte`; ver el segundo plegado.)
- Latido: `HeartBeatREQ/RSP`.
- `ChipsBackBRC`: fichas devueltas, sin evento del contrato (no
  se ajustan los stacks: no se sabe cuándo se devuelven).
- PENDING-SAMPLE, decidido en el segundo plegado (muestras
  líneas 76-143; ya ninguno es `pendiente_muestra`):
  `ZoomFoldBRC` → `zoom_fold_vacio`; `MultipleTableHoleCardRSP`
  → `multimesa_protobuf` (Json `{}` con PacketData: las cartas
  de multimesa viven en protobuf, sin tabla en el decodificador);
  `SquidMarkInfoBRC` → `squid_marca`; `ShowStraddleRSP` →
  `straddle_ok`; `RiskNotifyBRC`, `RunItMultiTimesAcceptRSP`,
  `RiskEndBRC` → `run_it_multi` (negociación run-it-multiple
  times / EV chop); `RebuyNotifyRSP` → `rebuy_aviso`;
  `ReportGPS` → `gps_reporte`; `RoundHintMultipleTableRSP` →
  `pista_mesa` (ahora con handler: pista de mesa, ver abajo);
  `WaitListInfoBRC` → `lista_espera` (ahora con handler);
  `ShowHandRSP` → `sin_snapshot` sin snapshot, con snapshot
  guarda las cartas mostradas ya decodificadas (ahora con handler).
- Roster (`SitDownBRC` / `StandUpBRC` / `OtherLeaveRoomBRC`):
  sin snapshot → `roster_sin_snapshot` (el dato queda retenido
  en la caché del traductor, ya no se pierde); con snapshot →
  se registra sin aplicar (`roster_sin_evento`). Su Json SÍ está
  en las muestras del segundo plegado: `SitDownBRC` trae
  `brief {uid, name, icon_url, certification}` y
  `status.player {uid, name, ...}` + `seatid` + `chips`; el
  roster guarda uid/nombre por asiento y `StandUpBRC` /
  `OtherLeaveRoomBRC` lo quitan.

Dos correcciones del encaminamiento que trajo la captura:

- `ClubRoomRSP` se encaminaba mal a `_on_ante` (su `info[]` trae
  `"ante"` de sala): el descarte explícito va antes del fallback,
  y la regla de Ante del fallback exige ahora `"seatid"` en la
  entrada de `info[]` (un Ante real trae `{seatid, ante}`).
- Los REQ de club que llegan como `ClientToServer` siguen siendo
  eco (`eco_cliente_servidor`); el descarte explícito es para
  los RSP.

### Snapshot por indicios (segundo plegado, muestras 76-143)

Las muestras de la segunda mitad de la captura (2026-12-02,
juego real, `~/workspace/apk_lab/output/capturas/`) cambian la
decisión del snapshot: **sin `RoomInfo` ni `TableStatus` el
snapshot se puede construir por indicios desde la segunda mano**
(`_ensure_snapshot_pista` en `cc_ingest.py`, solo cuando falta
al menos uno de los dos descriptores; si ambos están, manda la
vía clásica). La primera mano en arranque en frío sigue sin
snapshot: el roster solo se completa al cerrar una mano
(`WinnerRSP`) o al sentarse alguien.

Piezas del indicio (mesa sentada, roomid 15070724,
"Clubinho 30", PLO5, ciega 10, 6 asientos):

- **Roomid (gameid = clave de la mano, roomid = clave de la
  mesa)**: el `gameid` de `DealerInfoRSP` lo incrusta como
  segundo segmento (`261202103924-15070724-0000152-1`) y lo
  corroboran `RoundHintMultipleTableRSP.roomid`,
  `FinishRoundHintRSP.roomid` (solo trae eso, 73x en la captura
  en vivo), `BombPotStartBRC.roomid`, `WaitListInfoBRC.roomid` y
  el historial (`HandsListV2RSP.game_ids` y `HandsInfoRSP.info[].id`:
  cada gameid lleva el roomid en su 2º segmento). El roomid del
  lobby (`ClubRoomRSP.info[0].roomid` 15088005) nunca es la
  huella. Sin corroboración (gameid de una mesa y RoundHint de
  otra) no hay roomid: no se inventa huella. Ojo: RoundHint es
  "MultipleTable" y su roomid podría ser otra mesa del mismo
  jugador; por eso el gameid (que pertenece a la mano
  repartida) es la fuente primaria y las demás solo corroboran
  (tienen que coincidir con él). NO corroboran: `CallGameBRC`
  (invitación a OTRA mesa, PLO4) ni `EnterRoomREQ` (eco
  ClientToServer de la mesa a la que se entra, no
  necesariamente la sentada).
- **Variante**: `RoundHintMultipleTableRSP.game_mode` es un
  STRING (`"GAME_MODE_PLO_5_CARDS_CALLTIME"` → PLO5 vía el
  `_game_mode_variant` existente), no el int 210 de
  `ClubRoomRSP`. En vivo las dos mesas reportan
  `"GAME_MODE_PLO_5_CARDS"` (sin `_CALLTIME`, 51x + 29x): la
  bomba no cambia el string. Un game_mode string desconocido no
  inventa variante.
- **Ciegas y asientos**: los asientos salen de
  `DealerInfoRSP.startInfo` (6 asientos con sus fichas:
  560/134/5244/3690/536/5154). Las ciegas del descriptor son
  MONTOS en fichas de la mesa: los posteos `ACTION_SB` /
  `ACTION_BB` (`ActionBRC.chips`: 2/4 en la mesa 15084276, 3/6
  en la otra) o, si aún no hay posteos, `RoundStartBRC`
  PRE_FLOP `cur_blind` (la ciega chica: 2, y la grande es el
  doble). NO son montos: `DealerInfoRSP.smallBlind` /
  `bigBlind` son los ÍNDICES de asiento de las ciegas (rotan
  con el dealer y saltan asientos vacíos), ni
  `RoundHint.blind` (la ciega chica en CÉNTIMOS de dólar: 7
  para la mesa 15084276, cuya SB en fichas es 2). Siguen
  aplicando las reglas del snapshot: sin asientos con stack 0,
  exactamente un héroe.
- **Numeración de asientos**: los `seatid` de PPP son 0-based
  (0..5) y el contrato del cerebro numera 1..7. El traductor
  convierte con `_asiento_contrato` (seatid+1) en todo lo que
  emite (snapshot, hand_start, acciones, ganadores, cartas
  mostradas); el receptor rechaza el asiento 0 con
  `SNAPSHOT_INVALIDO` (sesión en vivo 2026-12-02: el snapshot
  por indicios se emitió con el asiento del héroe en 0). Las
  claves INTERNAS (roster, `_shown_cards` antes de decodificar)
  siguen en seatid.
- **Roster**: `SitDownBRC` guarda uid/nombre por asiento;
  `WinnerRSP.current_profit` (del PacketData decodificado, el
  Json del archivo está truncado) siembra los 6 asientos con su
  uid al cerrar la mano — héroe 14070811 en el asiento 0.
  `StandUpBRC` y `OtherLeaveRoomBRC` quitan del roster.
- **El button SÍ tiene fuente en esta vía**: cada mano trae DOS
  `DealerInfoRSP` (vivo 2026-12-02/03, 37/37 manos): el primero
  parcial (solo `gameid` + `start_info`, sin `dealer`) y el
  segundo completo justo después, con `dealer`,
  `small_blind` y `big_blind` explícitos. El `dealer` es el
  índice de asiento 0-based y rota +1 por mano (validado con
  foto de Hugo: mano #476 dealer=3, siguiente dealer=4,
  SB=5, BB=0 héroe). La transcripción anterior solo mostraba
  `start_info` + `gameid` y se había pasado por alto el campo
  `dealer`. El `hand_start` se arma con `dealer`+1; el
  `TableStatus.dIdx` es el respaldo (nunca visto en vivo:
  `TableStatus` 0). Si el completo se perdiera, el candidato
  es inferir el button por los posteos de ciega (el asiento
  ocupado anterior a la SB en orden circular) — documentado,
  no implementado: el dealer cubre 37/37 manos. El parcial
  retiene el `hand_start` con "sin button todavía" (no es un
  fallo: el completo llega después).
- **El pozo sí llega como campo**: `RoundOverBRC {"pool":
  [150]}`; se anota en `stats()["pistas"]["ultimo_pozo"]`.
- **Mano bomba (kind)**: `BombPotStartBRC` llega ~11 ms
  DESPUÉS del `DealerInfoRSP` de la misma mano, así que en el
  camino común la mano bomba se abre con kind normal y la
  SIGUIENTE sale marcada bomba (desfase de una mano, documentado
  en `_on_bomb_pot_start`). Si el snapshot se completa después
  del anuncio de bomba, la mano sí se abre marcada bomba. El
  arreglo completo (retrasar el `hand_start` o un evento de
  enmienda del kind) necesita un cambio de contrato y queda
  fuera de este pase. En mesa bomba en todas las manos el
  desfase no se nota desde la segunda mano.

`stats()` añade el bloque `"pistas"` (`roomid_confirmado`,
`roomid_gameid`, `roomid_pista`, `roomid_finish`,
`roomid_bomba`, `roomid_historial`, `variante_pista`,
`roster_asientos`, `asiento_heroe`, `ultimo_pozo`) y
`cartas_pendientes_ahora` añade `"showdown"` (hay cartas del
showdown guardadas).

#### Codec de carta CONFIRMADO en vivo (2026-12-02)

Sesión en vivo 2026-12-02 ~23:42-23:47 CST, mesa 15084276, PLO5:
Hugo sentado, fotos de sus cartas contra los ints del tráfico en
el momento. Cada entero es **palo*256+rango**: palo 1=diamantes,
2=tréboles, 3=corazones, 4=picas; rango = valor (J=11, Q=12, K=13,
**A=14**). **20/20 cartas en 4 manos**: mano 2 Jc6h6d4c3c =
{523,774,262,516,515}; mano 3 KdQhTh5h3h = {269,780,778,773,771};
mano 4 AcAdKsQc5h = {526,270,1037,524,773}; mano 5 Ac9d6s5d3d =
{526,265,1030,261,259}. El As=14 se confirmó también en un
`ShowHandRSP` (782=Ah). La mano 2 no desambiguaba los palos 1 y 3
(tenía 6h y 6d); la mano 3 lo resolvió (1=diamantes, 3=corazones).
El board llega por el mismo codec en `RoundStartBRC` con stages
string (mano 6: flop [258,267,262] = 2dJd6d; turn [775] = 7h;
river [263] = 7d; turn/river traen solo la carta nueva). Los 15
enteros de la muestra anterior decodifican así: 770=2h, 1029=5s,
1034=Ts, 1026=2s, 515=3c, 780=Qh, 265=9d, 775=7h, 777=9h, 774=6h,
776=8h, 778=Th, 523=Jc, 781=Kh, 1030=6s.

Cableado en `cc_ingest.py` como `CC_CARD_MAP` (52 códigos) y
`carta_ppp_desde_codigo` / `descomponer_codigo_carta`: es el mapa
por defecto del traductor y de `feed_server._cc_card_codec()` (la
variable `CC_CARD_MAP` con un archivo JSON sigue mandando si se
pone). Con el mapa, `hero_cards`, board y `ShowHandRSP` fluyen
decodificados; sin mapa para un código, quedan pendientes de codec
(nunca se inventa una carta). Antes era `CODIGO_CARTA_HIPOTESIS`
(no cableado); la hipótesis quedó confirmada y el símbolo se
retiró.

#### Tabla por PacketId (muestras 76-143)

| PacketId | Decisión |
|---|---|
| `HandCardRSP` | Cartas del héroe (5 ints); se decodifican con el mapa confirmado y fluyen como `hero_cards`. |
| `ShowHandRSP` | Con snapshot guarda las cartas mostradas por asiento ya decodificadas; sin snapshot `sin_snapshot`. |
| `SitDownBRC` | Roster: guarda uid/nombre por asiento. |
| `StandUpBRC` / `OtherLeaveRoomBRC` | Roster: quitan el asiento / el uid. |
| `RoundHintMultipleTableRSP` | Pista de mesa (roomid/variante/ciegas/asientos); intenta el snapshot por indicios. |
| `FinishRoundHintRSP` | Solo `{"roomid": N}`: corrobora el roomid (2ª fuente más frecuente) e intenta el snapshot por indicios. |
| `HandsListV2RSP` | Historial: `game_ids` con el roomid en el 2º segmento; corrobora el roomid. No da el button de la mano en curso. |
| `HandsInfoRSP` | Historial: cada `info[].id` es un gameid (corrobora el roomid); la mano activa emite sus boards desde `kRound`. |
| `BombPotStartBRC` | Anuncia la bomba (~11 ms después del `DealerInfoRSP`): marca `hand_kind` bomba (con el desfase documentado), retiene sus cartas/posteos y anota su `roomid` (corrobora). |
| `WaitListInfoBRC` | Lista de espera; anota su roomid (corrobora). |
| `RoundOverBRC` | Anota `pool`; sin evento del contrato. |
| `WinnerRSP` | Sin mano activa: siembra el roster desde `winner[]` + `current_profit[]`; con mano activa cierra la mano. |
| `RoundStartBRC` | Anota `cur_blind` en PRE_FLOP (pista de ciega chica); reintenta el hand_start si hay snapshot; emite el board por calle (stages string o int; turn/river con solo la carta nueva). |
| `ActionNotifyBRC` | Notificación de turno (sin evento). |
| `ZoomFoldBRC` | Descarte explícito `zoom_fold_vacio` (Json `{}` y PacketData vacíos). |
| `MultipleTableHoleCardRSP` | Descarte explícito `multimesa_protobuf` (Json `{}` con PacketData; cartas multimesa en protobuf, sin tabla). |
| `SquidMarkInfoBRC` | Descarte explícito `squid_marca`. |
| `ShowStraddleRSP` | Descarte explícito `straddle_ok`. |
| `RiskNotifyBRC` / `RunItMultiTimesAcceptRSP` / `RiskEndBRC` | Descarte explícito `run_it_multi`. |
| `RebuyNotifyRSP` | Descarte explícito `rebuy_aviso`. |
| `ReportGPS` | Descarte explícito `gps_reporte` (reporte GPS del dispositivo, no lobby). |
| `HeartBeatREQ/RSP` | Latido (Json `{}` confirmado). |
| `ShowMyCardBRC` | Vivo 2026-12-02/03 (2x): carta mostrada de otro asiento, descarte explícito (sin evento del contrato). |
| `TableGameOverRSP` / `JackPotMultiBoardBRC` | Siguen 0: siguen pendientes. |

### El decodificador protobuf NO se cablea (decisión)

La captura tuvo 0/293 registros sin Json: no hay nada que
decodificar en este tráfico. `app_local/ppp_protobuf.py` queda
como módulo probado (10 PacketIds con tabla, 11 tests) sin usar
por `cc_ingest.py`. El cableado de la ruta `json_invalido` /
`sin_json` hacia `decode_packet_data` espera a que un registro
PacketData-solo aparezca en vivo.
