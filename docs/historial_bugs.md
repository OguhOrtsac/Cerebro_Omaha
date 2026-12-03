# Historial de bugs y parones del cerebro

Pedido del Ingeniero, 2026-12-03 ~00:50 CST: cada vez que una mano se
para y ya no continúa, debe quedar registrado **qué mano, qué mesa,
por qué se paró y si ya se arregló**. Él irá diciendo «en qué mano se
trabó» y este historial dice por qué. También vale para los casos
que él ya vio al crear el juego: hay situaciones raras que no deben
hacer que el cerebro truene (una subida que nadie puede igualar, un
asiento en 0 que espera recomprar) y se van sacando poco a poco.

## Dónde vive

`data/historial_bugs.jsonl` en la caja: una línea JSON por incidente,
en UTC. El archivo es **dato de ejecución, no va en git**: el
despliegue solo hace `git pull` + restart y `data/` no se toca, así
que sobrevive a reinicios y a despliegues. Cada escritura abre el
archivo en modo append y nunca lo trunca; un reinicio a mitad de
nada no lo deja a medias.

Lo escribe el cerebro solo (módulo `app_local/historial_bugs.py`):
el receptor, cuando rechaza un evento de los que paran la mano, y el
traductor CC, cuando el snapshot queda retenido. El registro es
secundario y **nunca puede romper la mano**: si no se puede escribir,
se traga el error en silencio.

## Formato de cada línea

| Campo | Qué es |
|---|---|
| `ts_utc` | Cuándo se registró el incidente, UTC, `2026-12-03T06:41:36Z`. |
| `tipo` | Código del fallo (tabla de abajo). |
| `detalle` | El mensaje del rechazo, tal cual. |
| `usuario` | La pantalla que jugaba (`jugador1`, `jugador2`). |
| `roomid` | La mesa de la sala (la huella, SOLO el roomid). |
| `gameid` | El id de la mano (`261202202334-15084276-0000497-1`). |
| `mano` | El nº de mano dentro de la sesión (497). |
| `estado` | `pendiente` / `en_arreglo` / `arreglado`. |
| `actualizado_utc` | Cuándo cambió el estado por última vez (solo si cambió). |

`usuario`, `roomid`, `gameid` y `mano` se omiten cuando no se
saben: un incidente sin mano sigue siendo un incidente. El `roomid`
y la `mano` se sacan del gameid (2º y 3º segmento); el `usuario`, de
la sesión (`cc:jugador1` o `jugador1@A`).

## Qué se registra solo

| Código | Qué pasó |
|---|---|
| `ASIENTO_SIN_FICHAS` | Un asiento ocupado llega al `hand_start` con el stack vivo en 0 y la mano no abre. |
| `SUBIDA_ILEGAL` | Una subida supera el máximo pot-limit del spot o el stack del que sube. |
| `FUERA_DE_TURNO` | Una acción llega de un asiento que no es el que está en turno. |
| `ACCION_NO_COINCIDE` | La acción no cuadra con lo que hay que igualar (p. ej. check cuando hay que igualar). |
| `CALLE_INCORRECTA` | El board avanza a una calle que no toca (p. ej. turn en preflop). |
| `MONTO_NO_COINCIDE` | El `amount` de un call no es exactamente lo que falta por igualar. |
| `SNAPSHOT_RETENIDO` | El snapshot no se puede armar (falta RoomInfo, TableStatus, DealerInfoRSP, héroe, ciega o roomid) y la mano no arranca. |
| `CIERRE_FORZADO` | Una mano se cerró a la fuerza (nueva mano sin `hand_end`, o `hand_end` con ganadores inválidos/bote 0): la mesa sigue, pero la mano anterior se perdió sin otorgar bote. Lo registra el receptor en el historial (PR #18, fusión `historial-bugs`). |

Lo demás (configuración, `JSON_INVALIDO`, `SEQ_FUERA_DE_ORDEN`,
`MANO_ACTIVA`...) es ruido operativo y se queda solo en la
bitácora (`data/feed_bitacora.jsonl`), que sí guarda CADA rechazo
con su `seq` y su `event_type`.

**Deduplicado:** un reintento del mismo incidente no duplica la
línea. El alimentador reenvía el `hand_start` bloqueado en cada
mano nueva y el traductor reintenta el snapshot retenido en cada
registro: mientras el incidente siga pendiente, es el mismo y queda
una sola línea (el primero que llegó marca la hora). El detalle de
cada reintento queda en la bitácora y en el journal. Un snapshot
retenido puede dejar una línea por pieza que falta (la vía clásica
echa en falta una y la vía por indicios otra): son diagnósticos
distintos del mismo parón.

## Cómo se marca un incidente

Con `marcar()` de `app_local/historial_bugs.py` (por `tipo` y, si
se sabe, por `gameid`/`mano`), o editando la línea a mano y
cambiando `"estado"`. La reescritura de `marcar()` es atómica
(temporal + reemplazo).

```python
from historial_bugs import marcar
marcar("data/historial_bugs.jsonl", tipo="ASIENTO_SIN_FICHAS",
       gameid="261202202334-15084276-0000497-1", estado="arreglado")
```

## Semilla: incidentes de la noche del 2026-12-03 (jugador1, mesa 15084276)

Sacados de `data/feed_bitacora.jsonl` y del journal de esa noche
(horas UTC; restar 6 h para CST). Los rechazos de las 06:38-06:41
no traen `gameid`/`mano` porque la bitácora de esa noche no
guardaba el `hand_id` del evento; desde que el registro automático
está vivo, cada línea nueva sí los trae.

| Hora UTC | Tipo | Mano | Qué pasó | Estado |
|---|---|---|---|---|
| 05:41:02 | `SNAPSHOT_INVALIDO` | — | `Asiento inválido en el snapshot: 0` (6 veces, 05:41-05:42, seq 1). El traductor mandaba el seatid 0 sin convertir. | arreglado (PR #16, main e332b9a) |
| 06:38:40 | `CARTA_DUPLICADA` | — | Board seq 13: carta duplicada `5d` en las cartas conocidas. La mano siguió: glitch transitorio, no parón completo. Por diagnosticar de dónde sale el segundo 5d. | pendiente |
| 06:38:49 | `FUERA_DE_TURNO` | — | Action seq 13: actúa el asiento 6 y el evento trae al 3 (y al 5, mismo segundo); 06:39:03 actúa el 2 y trae al 3 (seq 14). | pendiente |
| 06:39:01 | `SUBIDA_ILEGAL` | — | Action seq 14: subir a 208.00 supera el máximo pot-limit 94.00 (bote 76.00, por igualar 0.00). | pendiente |
| 06:39:05 | `ACCION_NO_COINCIDE` | — | Action seq 14: «No hay nada que igualar: la acción es check, no call». | pendiente |
| 06:39:23 | `CALLE_INCORRECTA` | — | Board seq 14: la mesa está en preflop y el evento trae el turn (06:39:26, el river). | pendiente |
| 06:41:19 | `MONTO_NO_COINCIDE` | — | Action seq 53: el call debe ser exactamente 348.00; llegó 283.00. | pendiente |
| 06:41:36 | `ASIENTO_SIN_FICHAS` | 497 | `hand_start` seq 54 rechazado: el asiento 6 está ocupado pero sin fichas (stack vivo en 0). La mesa dice que ese asiento tiene 37 fichas (DealerInfoRSP mano #496): la cuenta viva del cerebro se desfazó. Sin consejos desde las 06:41:31 UTC. Se repitió 8 veces hasta las 06:48:44 (el alimentador reintenta el `hand_start` en cada mano). | en_arreglo (rama `asiento-cero-no-bloquea`) |
| 06:49:33 | `REINICIO_SERVICIO` | — | El servicio se paró y se arrancó (pid 36638 → 39070), mismo código e332b9a, sin que nadie lo ordenara. La primera mano tras el reinicio quedó retenida (artefacto conocido). | pendiente (atribuir quién lo reinició) |

El `ASIENTO_SIN_FICHAS` de las 06:41:36 es la mano #497: la
`#496` terminó a las 00:44:21 CST y la foto de las 00:46:23 muestra
la #497 en curso (flop 7♠ Q♦ 3♣) mientras el cerebro seguía
bloqueado.

Líneas de la semilla, listas para añadir al archivo vivo:

```json
{"ts_utc": "2026-12-03T05:41:02Z", "tipo": "SNAPSHOT_INVALIDO", "detalle": "Asiento inválido en el snapshot: 0 (6 veces, 05:41-05:42, seq 1)", "usuario": "jugador1", "roomid": 15084276, "estado": "arreglado"}
{"ts_utc": "2026-12-03T06:38:40Z", "tipo": "CARTA_DUPLICADA", "detalle": "Carta duplicada en las cartas conocidas de la mesa: 5d (board seq 13; la mano siguió)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:38:49Z", "tipo": "FUERA_DE_TURNO", "detalle": "Actúa el asiento 6 y el evento trae al 3 (y al 5, mismo segundo); 06:39:03 actúa el 2 y trae al 3 (seq 14)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:39:01Z", "tipo": "SUBIDA_ILEGAL", "detalle": "Subir a 208.00 supera el máximo pot-limit del spot (94.00): bote 76.00, por igualar 0.00 (action seq 14)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:39:05Z", "tipo": "ACCION_NO_COINCIDE", "detalle": "No hay nada que igualar: la acción es check, no call (action seq 14)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:39:23Z", "tipo": "CALLE_INCORRECTA", "detalle": "La mesa está en preflop y el evento trae el turn (06:39:26, el river; board seq 14)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:41:19Z", "tipo": "MONTO_NO_COINCIDE", "detalle": "En «call», amount es lo que el asiento AÑADE y debe ser exactamente 348.00; llegó 283.00 (action seq 53)", "usuario": "jugador1", "roomid": 15084276, "estado": "pendiente"}
{"ts_utc": "2026-12-03T06:41:36Z", "tipo": "ASIENTO_SIN_FICHAS", "detalle": "No se puede abrir la mano: el asiento 6 está ocupado pero sin fichas (stack vivo en 0); la mesa dice 37 fichas (DealerInfoRSP mano #496): la cuenta viva se desfazó. Sin consejos desde las 06:41:31 UTC (hand_start seq 54, repetido 8 veces hasta 06:48:44)", "usuario": "jugador1", "roomid": 15084276, "gameid": "261202202334-15084276-0000497-1", "mano": 497, "estado": "en_arreglo"}
{"ts_utc": "2026-12-03T06:49:33Z", "tipo": "REINICIO_SERVICIO", "detalle": "El servicio se paró y se arrancó (pid 36638 -> 39070), mismo código e332b9a, sin que nadie lo ordenara; primera mano tras reinicio retenida", "estado": "pendiente"}
```

Notas sobre la semilla:

- `CARTA_DUPLICADA` y `SNAPSHOT_INVALIDO` no los registra el
  logger automático (no están en `CODIGOS_HISTORIAL`): el primero
  es un glitch transitorio que se vio esa noche y es candidato a
  añadir si se repite; el segundo ya está arreglado (PR #16) y
  queda aquí como constancia.
- `REINICIO_SERVICIO` tampoco lo registra el logger (no es un
  rechazo del receptor): un reinicio no lo escribe nadie desde
  dentro del proceso; queda aquí a mano hasta que se atribuya.
- La regla del asiento en 0, confirmada por Hugo esa noche: al que
  queda sin fichas no le reparten cartas, se queda en cero y el
  sistema lo deja ahí unos 30 s para que alcance a recomprar; el
  cerebro debe saltarlo esa mano y reevaluar cada mano, nunca
  bloquear la mesa por eso.

## Semilla: el ciclo del atorón (2026-12-03, jugador1, mesa 15084276)

Sacado de `data/feed_bitacora.jsonl` y del journal (horas UTC;
restar 6 h para CST). Es el parón que se repetía solo: cada
reinicio volvía a atorarse en la primera mano (~2 min después),
porque la cadena se rearmaba sola. La semilla anterior
(05:41-06:49 UTC, 9 incidentes) está en la sección de arriba; las
dos se unieron en la fusión de la rama `historial-bugs`
(2026-12-03).

| Hora UTC | Tipo | Mano | Qué pasó | Estado |
|---|---|---|---|---|
| 07:10:13 | `MANO_ACTIVA` | — | `hand_start` seq=14 rechazado («Ya hay una mano en curso»). La mano abierta antes de las 07:10:13 nunca recibió su `hand_end`. Se repitió 32 veces con el mismo seq=14 (el seq hace rollback al rechazarse) y cero eventos aplicados, aunque el tráfico seguía (180 paquetes/min, 4 WinnerRSP para jugador1 en 5 min). | arreglado (rama `mano-atorada`) |
| 07:17:31 | `REINICIO_SERVICIO` | — | Reinicio manual de Nena para destrabar la mesa (pid 40813 → 41409). NO curó el atorón: volvió a atorarse a los ~2 min (07:18:40). | arreglado (el reinicio ya no hace falta: el arreglo es en código) |
| 07:18:40 | `SNAPSHOT_RETENIDO` | 523 | Primera mano tras el reinicio: el DealerInfoRSP llegó ANTES que el RoundHint de corroboración → snapshot retenido «variante no conocida (None)» y DealerInfoRSP descartado sin_snapshot. Los RoundHint PLO5 SÍ llegaron (07:18:56 en adelante), pero tarde para esa mano. | arreglado (rama `mano-atorada`: los posteos pre-mano se retienen y se reemiten al abrirse la mano) |
| 07:19:16 | `FUERA_DE_TURNO` | 523 | La mano se abrió igual (3 eventos 07:18:57) pero sin los posteos de ciegas → orden de turnos desfasado un paso: el cerebro esperaba el posteo de la SB (asiento 5, contrato 6) y la mesa ya iba por el de la BB (héroe, asiento 0, 676 fichas). DealerInfoRSP: dealer=4, SB asiento 5, BB asiento 0. Se repitió 07:19:47, 07:19:54 y 07:19:55 (el feed espera asiento 1 y llegan 5, 6, 3). El héroe no recibió consejo en esa mano. | arreglado (rama `mano-atorada`) |
| 07:20:13 | `GANADORES_INVALIDOS` | 523 | `hand_end` seq=6 rechazado: «No hay bote que otorgar (el bote es 0)» — con todas las acciones rechazadas el bote quedó en 0. | arreglado (rama `mano-atorada`: el `hand_end` con bote 0 cierra igual, `CIERRE_FORZADO`) |
| 07:20:18 | `MANO_ACTIVA` | — | `hand_start` seq=7 rechazado: la mano #523 nunca se cerró, así que cada mano nueva se rechaza. El ciclo se repite para siempre sin el arreglo. | arreglado (rama `mano-atorada`: mano nueva cierra la anterior a la fuerza) |

Líneas de la semilla, listas para añadir al archivo vivo:

```json
{"ts_utc": "2026-12-03T07:10:13Z", "tipo": "MANO_ACTIVA", "detalle": "hand_start seq=14 rechazado MANO_ACTIVA (32 veces, mismo seq); la mano anterior nunca recibió hand_end; cero eventos aplicados con el tráfico fluyendo (180 paquetes/min)", "usuario": "jugador1", "roomid": 15084276, "estado": "arreglado"}
{"ts_utc": "2026-12-03T07:17:31Z", "tipo": "REINICIO_SERVICIO", "detalle": "Reinicio manual para destrabar (pid 40813 -> 41409); no curó el atorón, volvió a atorarse a los ~2 min", "usuario": "jugador1", "roomid": 15084276, "estado": "arreglado"}
{"ts_utc": "2026-12-03T07:18:40Z", "tipo": "SNAPSHOT_RETENIDO", "detalle": "DealerInfoRSP antes que el RoundHint: snapshot retenido 'variante no conocida (None)', DealerInfoRSP descartado sin_snapshot (mano #523)", "usuario": "jugador1", "roomid": 15084276, "mano": 523, "estado": "arreglado"}
{"ts_utc": "2026-12-03T07:19:16Z", "tipo": "FUERA_DE_TURNO", "detalle": "Orden de turnos desfasado un paso: el cerebro esperaba el posteo de la SB (asiento 5) y la mesa iba por el de la BB (héroe, asiento 0); repetido 07:19:47, 07:19:54, 07:19:55 (mano #523)", "usuario": "jugador1", "roomid": 15084276, "mano": 523, "estado": "arreglado"}
{"ts_utc": "2026-12-03T07:20:13Z", "tipo": "GANADORES_INVALIDOS", "detalle": "hand_end seq=6 rechazado: no hay bote que otorgar (el bote es 0) porque todas las acciones fueron rechazadas (mano #523)", "usuario": "jugador1", "roomid": 15084276, "mano": 523, "estado": "arreglado"}
{"ts_utc": "2026-12-03T07:20:18Z", "tipo": "MANO_ACTIVA", "detalle": "hand_start seq=7 rechazado MANO_ACTIVA: la mano #523 nunca se cerró; cada mano nueva se rechaza", "usuario": "jugador1", "roomid": 15084276, "estado": "arreglado"}
```

## Casos de asiento que no deben parar la mano (reglas vivas)

No son incidentes (no pararon ninguna mano), son los casos que
Hugo reportó el 2026-12-03 y que el arreglo verifica que no
bloqueen nunca. Si alguno llega a parar una mano, se registra
aquí como incidente con su mano y su mesa.

- **Sentado sin confirmar (Hugo, ~01:28 CST):** un jugador se
  sienta pero no le da a aceptar/confirmar y queda con 0 fichas,
  sin cartas. No entra en `start_info`, así que no entra en el
  snapshot; si entra con 0 fichas, el turno lo salta y
  `num_opponents` no lo cuenta. Marca en el tráfico: ninguna
  distinguible — los 3 SitDownBRC de las capturas locales son
  todos con `chips: 0` y `status.status: 1`, sin muestra de un
  sentado confirmado con fichas con la que comparar. El manejo
  por 0 fichas es suficiente; dato a recoger: un SitDownBRC con
  `chips > 0` para comparar el `status`.
- **Espera del botón (Hugo, ~01:31 CST, mano #361, mesa doble):**
  un jugador nuevo se sienta después del botón, en la zona de las
  ciegas, y el juego lo hace esperar hasta que pase el botón (sin
  fichas ni cartas). No está en `start_info`, no entra en la mano
  y nunca recibe turno. Botón/SB/BB se toman SIEMPRE de
  DealerInfoRSP (`dealer`, `small_blind`, `big_blind`
  explícitos), nunca se calculan contando asientos: un jugador en
  espera rompe la secuencia. El `start_info` vivo no trae marca
  `isInGame` (solo `seatid`/`chips`/`squid_mark`/`squid_chips`):
  la ausencia de `start_info` ES la marca.
- **Asiento en 0 que espera recomprar (Hugo, 2026-12-03):** al
  que queda sin fichas no le reparten cartas, se queda en cero y
  el sistema lo deja ahí unos 30 s para que alcance a recomprar;
  el cerebro lo salta esa mano y lo reevalúa en la siguiente,
  nunca bloquea la mesa por eso (PR #17).
