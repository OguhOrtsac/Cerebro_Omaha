# PLO6 doble board (PLO6_DB)

Doble board en el cerebro: cómo se detecta una mesa doble, cómo se
enruta al cerebro de doble board y cómo el board se acepta aunque
llegue desfasado. Todo en fichas y ciegas; nada de dinero.

## 1. La regla de detección

El cerebro DETECTA en qué mesa está y ENRUTA:

- Mesa doble board → cerebro de doble board (`PLO6_DB`, `PLO5_DB`).
- Mesa de un board → Omaha normal de un board (`PLO6`, `PLO5`).

La detección sale de los datos de la mesa, en dos señales:

1. **`additionalBoard` del EnterRoomRSP**: si trae `additionalBoard=1`
   (o `bombpotAdditionalBoard=1`), el snapshot se arma `_DB` desde
   el inicio. También vale el segundo board que traiga un
   `TableStatus` (`multiBoards` / `secondBoard` no vacía).
2. **`second_board` en juego**: si llega un segundo board en el
   tráfico, la mesa es doble aunque no haya llegado EnterRoomRSP
   fresco (tras un reinicio muchas veces no llega). El segundo board
   que llega en juego se acepta: es verdad de la mesa, no se
   descarta.

Sin ninguna señal de doble board, la mesa queda de un board y se
enruta al cerebro normal de un board. La ruta sencilla de PLO6
existe en el enchufe pero no está terminada: este documento no la
completa; solo cablea la detección y el enrutado.

## 2. Enrutado por re-emisión del snapshot

El receptor no acepta cambio de variante tras el snapshot — salvo
la promoción sencilla → `_DB`. Por eso la detección en juego
re-emite el snapshot como `_DB`:

1. El ingest (`app_local/cc_ingest.py`, `_promover_doble_board`)
   detecta el `second_board` en una mesa declarada sencilla y
   re-emite el snapshot con `variant` `_DB` y `boards: 2`, con los
   stacks actuales y, si la mano aún no avanzó de calle, el bloque
   `hand` que la conserva (botón, posteos, cartas del héroe).
2. El receptor (`app_local/feed_core.py`, `_ev_snapshot`) acepta
   SOLO el cambio sencilla → `_DB` (`PLO5` → `PLO5_DB`,
   `PLO6` → `PLO6_DB`): aplica el cambio de variante en la mesa
   (`TableStore.set_variant`, `src/plo6_engine/tables.py`),
   resetea la sesión y la reconstruye desde el bloque `hand`.
   Cualquier otro cambio de variante sigue rechazándose con
   `SNAPSHOT_INVALIDO`. Sin el cable de variante del servidor, la
   promoción también se rechaza como antes.
3. La unión (`app_local/feed_union.py`,
   `snapshot_is_variant_promotion`, y la rama en
   `FeedHub._union_snapshot`) reconoce el snapshot de promoción
   como aplicación legítima, no como discrepancia pública: mismo
   elenco, mismas ciegas, solo cambia variant/boards
   (sencilla → `_DB`). Se aplica AUNQUE haya mano en curso, porque
   el bloque `hand` reconstruye la mano en la variante nueva.
4. El board de 2 que disparó la detección se emite después, ya
   contra la mesa `_DB`, y el consejo fluye con 2 boards.

Si la promoción llega en turn/river con calles ya emitidas, el
snapshot se re-emite sin bloque `hand` (la foto no es
reconstruible) y la mano en curso se cierra en el receptor; la
siguiente abre limpia.

## 3. El board no se rechaza: aceptación robusta

El board del flop se rechazaba como `board_inconsistente` y el
turn llegaba cuando el cerebro creía seguir en preflop
(`CALLE_INCORRECTA`): al turn casi nunca había consejo. Causas
(en el ingest, `app_local/cc_ingest.py`):

- La línea base se envenenaba: el preflop sembraba `seen_board`
  con el board del mensaje aunque trajera cartas de una calle no
  emitida, y el snapshot sembraba `seen_board` desde
  `TableStatus.board`. El diff daba 0 cartas nuevas → rechazo.
- Contaminación entre manos: `seen_board` / `seen_second_board`
  nunca se limpiaban al cerrar la mano; un flop que compartía una
  carta con el board anterior daba menos de 3 nuevas → rechazo.

Arreglos:

- **Aceptación posicional** (`_diff_board`): si la lista acumulada
  trae la longitud acumulada de la calle (flop 3, turn 4, river 5),
  se aceptan sus últimas cartas nuevas aunque alguna ya estuviera
  vista (la línea base mezcla cartas emitidas con solo vistas).
- **Limpieza entre manos**: al cerrar la mano (`_on_winner`,
  `_force_close_local_hand`) se limpian `seen_board`,
  `seen_second_board`, el buffer de board partido, el botón, los
  retirados y las cartas del héroe.
- **Flop partido**: un board que llega en dos mensajes se completa
  con el buffer (`_board_parcial`); el segundo mensaje acumulado
  entero también vale.
- **La línea base ya no se siembra** con un board más largo que lo
  emitido.

## 4. La calle avanza aunque el flop se pierda

Si el flop no se emitió pero llega el board del turn, la calle
avanza al turn con el board que trae:

- **Ingest** (`_on_round_start`): antes del diff, emite las calles
  perdidas (`_emitir_calles_perdidas`): el flop se reconstruye
  desde el prefijo de la lista acumulada del mensaje actual (o de
  la línea base, si trae exactamente su longitud). Si el mensaje
  no trae las cartas que faltan, el board se salta con el motivo
  («la calle perdida sin cartas para reconstruirla») y la calle no
  avanza a ciegas.
- **Receptor** (`app_local/feed_core.py`, `_ev_board` /
  `_ev_board_salto`): si la calle salta por encima de la esperada
  y el evento trae el board acumulado, parte el acumulado en las
  calles que faltan, verifica que el prefijo coincida con el board
  ya emitido y las aplica en orden; el detalle lleva
  `calles_recuperadas` (p. ej. `["flop"]`). Si el evento trae solo
  las cartas nuevas de la calle (sin el acumulado), sigue
  rechazándose con `CALLE_INCORRECTA`: el problema no es el
  conteo, es que el flop no se emitió y el board no trae sus
  cartas.

Un board partido o con cartas repetidas no tumba la calle: el
flop de mano bomba se acepta y el turn sigue (la bomba no tiene
preflop; el consejo del flop de la bomba necesita el ante puesto
en el bote — sin bote el cerebro no decide).

## 5. Guarda del second_board

Resumen de la guarda, de principio a fin:

- Mesa declarada `_DB` desde el inicio: el `second_board` se
  acepta siempre.
- Mesa sencilla con `second_board` en juego: NO se descarta; se
  promueve a `_DB` por re-emisión del snapshot (§2) y el board de
  2 se emite.
- Si la promoción la rechaza el receptor, el board de 2 no se
  emite (el receptor lo rechazaría con `NUMERO_CARTAS`) y queda el
  registro del motivo.
- Mesa sencilla sin `second_board`: sigue sencilla; un
  `second_board` que llegue después la promueve en ese momento.

## 6. Pruebas

- `tests/test_cc_ingest.py::TestDobleBoard`: PLO6 con
  `additionalBoard=1` → `PLO6_DB` desde el primer snapshot; PLO6
  sin señal → queda `PLO6`; PLO6 sin EnterRoomRSP pero con
  `second_board` → snapshot re-emitido `PLO6_DB`, board de 2
  aceptado.
- `tests/test_cc_ingest.py::TestDobleBoardServidor::test_entrada_perdida_reenruta_a_doble_y_aconseja`:
  el flujo completo por el servidor real (sin EnterRoomRSP):
  mesa `PLO6` → flop con `second_board` → mesa `PLO6_DB`,
  snapshot re-emitido, board de 2 aplicado, consejo como SCAction
  con 2 boards, turn que sigue.
- `tests/test_cc_ingest.py::TestDobleFlopTurn`: flop envenenado
  por el preflop, flop partido, turn tras flop perdido (acumulado
  y solo-nuevo), flop que comparte carta con la mano anterior,
  bomba con flop partido y turn que sigue.
- `tests/test_historial_bugs.py::TestDobleFlopTurnReceptor`:
  promoción `PLO6`/`PLO5` → `_DB` con mano y consejo, rechazo
  sin cable y de bajada `_DB` → sencilla, turn acumulado tras
  flop perdido, bomba que aconseja en flop y turn.
- `tests/test_mesas_dinamicas.py::TestPromocionDobleBoard`:
  el predicado puro de promoción en la unión.
