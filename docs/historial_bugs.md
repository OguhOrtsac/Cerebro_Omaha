# Historial de bugs y parones del cerebro

Pedido del Ingeniero, 2026-12-03 ~00:50 CST: cada vez que una mano se
para y ya no continúa, debe quedar registrado **qué mano, qué mesa,
por qué se paró y si ya se arregló**. Él irá diciendo «en qué mano se
trabó» y este historial dice por qué. También vale para los casos
que él ya vio al crear el juego: hay situaciones raras que no deben
hacer que el cerebro truene (una subida que nadie puede igualar, un
asiento en 0 que espera recomprar) y se van sacando poco a poco.

> **Unión pendiente:** la rama `historial-bugs` tiene este mismo
> documento con la semilla de la noche del 2026-12-03 (9 incidentes,
> 05:41-06:49 UTC) y el módulo `app_local/historial_bugs.py` que
> registra solo. Esta rama (`mano-atorada`) trae el formato y la
> semilla del ciclo del atorón (07:10-07:20 UTC). Al fusionar, hay
> que unir las dos semillas en un solo documento y un solo
> `data/historial_bugs.jsonl`. Esta rama NO trae el módulo de
> registro: el cierre forzado queda anotado en la bitácora
> (`CIERRE_FORZADO`, ver abajo) y, al unir con `historial-bugs`,
> `CIERRE_FORZADO` debe entrar en `CODIGOS_HISTORIAL` para que los
> cierres forzados también queden como incidentes.

## Dónde vive

`data/historial_bugs.jsonl` en la caja: una línea JSON por incidente,
en UTC. El archivo es **dato de ejecución, no va en git**: el
despliegue solo hace `git pull` + restart y `data/` no se toca, así
que sobrevive a reinicios y a despliegues. Cada escritura abre el
archivo en modo append y nunca lo trunca; un reinicio a mitad de
nada no lo deja a medias.

Lo escribe el cerebro solo (módulo `app_local/historial_bugs.py`,
rama `historial-bugs`): el receptor, cuando rechaza un evento de los
que paran la mano, y el traductor CC, cuando el snapshot queda
retenido. El registro es secundario y **nunca puede romper la mano**:
si no se puede escribir, se traga el error en silencio.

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
| `CIERRE_FORZADO` | Una mano se cerró a la fuerza (nueva mano sin `hand_end`, o `hand_end` con ganadores inválidos/bote 0): la mesa sigue, pero la mano anterior se perdió sin otorgar bote. Lo anota el receptor en la bitácora; entra en `CODIGOS_HISTORIAL` al unir con `historial-bugs`. |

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
marcar("data/historial_bugs.jsonl", tipo="MANO_ACTIVA",
       gameid="261202202334-15084276-0000471-1", estado="arreglado")
```

## Semilla: el ciclo del atorón (2026-12-03, jugador1, mesa 15084276)

Sacado de `data/feed_bitacora.jsonl` y del journal (horas UTC;
restar 6 h para CST). Es el parón que se repetía solo: cada
reinicio volvía a atorarse en la primera mano (~2 min después),
porque la cadena se rearmaba sola. La semilla de la noche anterior
(05:41-06:49 UTC, 9 incidentes) vive en la rama `historial-bugs`
y se une a esta al fusionar.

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
