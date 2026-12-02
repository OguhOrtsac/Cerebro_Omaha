# Puente CC: del consejo del cerebro a la mesa

El cerebro calcula el consejo, pero el consejo por sí solo no
juega: tiene que llegar a la APK como una orden de jugada. Ese
es este puente. La APK ya trae de fábrica el cliente CC
(`CCServerController`): al arrancar conecta por TCP con el
servidor que diga su preferencia `config` y ejecuta lo que le
llega como `SCAction` (overlay, retardo, receptor por
plataforma). Lo que faltaba era el servidor CC del lado del
cerebro; ahora vive en el mismo proceso que el feed.

## La cadena completa

```
Mesa (PPP) -> APK (módulo) -> alimentador -> POST /api/feed/event
  -> cerebro calcula el consejo (hero_cards, seq 5)
  -> la respuesta del POST lleva el consejo (como siempre)
  -> Y ADEMÁS el cerebro manda SCAction por TCP al APK
  -> APK: overlay «CALL 20» -> retardo -> ejecuta en el juego
```

El consejo sigue viajando en la respuesta del POST (el
alimentador lo ve y lo registra); el envío CC es adicional y
nunca rompe el feed: si el CC falla o la APK no está
conectada, la respuesta del POST sale igual y solo queda el
aviso en el registro del servidor.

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

Al arrancar, el registro dice: `Puente CC activo en
0.0.0.0:19001 (el consejo llega a la APK como SCAction).`
Cada envío deja una línea: `CC: consejo CALL 20.0 mesa 2
letra A usuario jugador1 -> enviado` (o `SIN CONEXIÓN CC`).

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
`tests/test_cc_wiring.py` (4 pruebas del enganche
feed -> CC con dobles falsos). Correr:

```
python3 -m unittest discover -s tests
```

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
- `CSPacket` (tipo 6, tráfico de mesa desde la APK) solo se
  cuenta por ahora; el feed HTTP sigue siendo el camino de
  entrada de los eventos.
