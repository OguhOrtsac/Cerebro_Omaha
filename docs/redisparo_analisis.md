# El re-disparo del consejo — análisis (2026-12-03)

Orden del Ingeniero Hugo Ortsac (13:41 CST, jugando en vivo): empieza la
mano, el cerebro aconseja CHECK, el héroe da check, un rival apuesta/sube
detrás — y el cerebro **no vuelve a aconsejar nada**. La acción regresa al
héroe con apuesta enfrente y no hay re-evaluación de call/fold/raise. Y la
escalera completa tampoco está garantizada: paga, otro sube más, hay que
decidir otra vez — cada peldaño de la misma calle debe producir consejo
fresco.

Este documento es la fase de análisis: la ruta del consejo recorrida en el
código actual, el punto exacto donde la escalera se rompe, y el contraste
con la arquitectura de referencia (el perfil MTT-SNGplo5 de Shanky, del que
salió nuestro modo torneo PLO5). El arreglo y su verificación van en
`docs/redisparo_reporte.md`.

---

## 1. La ruta del consejo hoy, paso a paso

1. **El traductor** (`app_local/cc_ingest.py`, solo lectura para este
   frente) convierte el tráfico PPP en eventos del contrato. Emite un
   evento `action` por **cada** ActionBRC/ActionRD encaminado — sin
   deduplicar por asiento ni por calle (verificado en `_emit_action`).
   Si el receptor **rechaza** un evento, el traductor hace rollback de su
   seq, lo registra como no traducido y **sigue**: el evento se pierde
   para siempre; nada lo reintenta dentro de la mano.
2. **El receptor** (`FeedHub.apply_event` en `app_local/feed_core.py`)
   aplica el evento (camino directo o unión multialimentador) y en el
   **ack de ese mismo evento** incluye el consejo:
   `_advice_if_hero_turn(table_id)` (directo) o
   `_advice_for_stream(table_id, stream)` (unión). Es decir: el consejo
   se calcula **solo como efecto lateral del ack del evento que se
   acaba de aplicar**. No existe ningún otro disparador.
3. **`advice()`** decide si hay consejo: exige mano activa,
   `snap["turn_seat"] == asiento del héroe`, cartas conocidas y fase
   «hand». Con eso arma el `DecisionState` **fresco** (to_call, bote,
   último agresor, `raises_faced_street`, `raises_since_hero_action`,
   `still_to_act`…) y llama al cerebro (con la capa ICM encima si la
   mesa es de torneo). El estado que se presenta al cerebro **ya es**
   el que pide el spot: no falta ningún campo.
4. **El turno** lo lleva la sesión (`src/plo6_engine/table_session.py`):
   `_next_actor` rota al siguiente asiento vivo con fichas (y repartido,
   si hay lista `dealt`). Los métodos de acción de la sesión
   (`call`/`raise_to`/`fold`) **no validan turno**: validan el estado
   propio del asiento y avanzan el turno desde el actor. La única
   puerta de turno está en el receptor, `_ev_action`: si el asiento del
   evento no es `session.turn_seat` (y no es un `post`), el evento se
   **rechaza** con `FUERA_DE_TURNO` y **no se aplica**.
5. **El envío** (`feed_server._cc_send_advice`): manda el consejo del
   ack como SCAction al dispositivo de la letra que provocó el evento.
   Sin consejo en el ack, no se manda nada.

## 2. Qué SÍ funciona (verificado por ejecución, no de memoria)

Con sondas sintéticas de punta a punta (contrato directo, unión de un
flujo, ruta CC con tráfico sintético y mesa bomba PLO6_DB), la escalera
**limpia** funciona en todas las variantes: check → apuesta detrás →
consejo nuevo; call → re-subida detrás → consejo nuevo otra vez; y lo
mismo en la calle siguiente. El cerebro juzga cada peldaño con el estado
fresco, igual que en los bancos locales (donde el bucle de ronda de
`table.py` vuelve a preguntar siempre que la contribución queda por
debajo de la apuesta vigente, con la maquinaria A-007).

**Conclusión parcial: el rompimiento no está en la lógica del consejo ni
en el cerebro. Está en la fragilidad de la cadena que lleva hasta él.**

## 3. El punto exacto donde la escalera se rompe

La cadena tiene un eslabón único y fatal: **si UNA sola acción de la
calle no se aplica, la apuesta que trae el turno de vuelta se rechaza
y el consejo muere por el resto de la calle**, sin recuperación posible
dentro de la mano:

- La rotación de turno de la sesión es un modelo del orden real. Si un
  evento de acción se pierde antes (un registro que el traductor
  descarta con motivo, un eco, un desfase de stacks que hace que
  `_next_actor` salte al actor real, un posteo no visto…), la sesión
  queda esperando a **otro** asiento.
- Cuando llega la acción real siguiente (la apuesta del rival), su
  asiento no es `turn_seat` → `_ev_action` la rechaza con
  `FUERA_DE_TURNO` → **la apuesta nunca entra al estado**.
- El traductor registra el rechazo y continúa (su seq no se consume),
  pero el evento está perdido: la sesión sigue esperando al mismo
  asiento, así que la siguiente acción real también llega «fuera de
  turno» → **cascada de rechazos**. El turno nunca regresa al héroe,
  `advice()` nunca ve `turn_seat == héroe`, y no hay consejo — ni en
  esa calle ni, si el desfase persiste, en la mano.
- No existe resincronización a mitad de mano: el resync del traductor
  (`_resync_snapshot`) solo corre **entre manos** y emite el snapshot
  sin bloque de mano. El contrato sí admite snapshot con mano
  (restauración completa con `turn_seat`), pero ningún alimentador lo
  produce a mitad de mano.

Que esto no es teoría lo documenta el propio historial del proyecto
(`docs/historial_bugs.md`): mano #523 — «orden de turnos desfasado un
paso… el héroe no recibió consejo en esa mano»; mano #554 — un asiento
se levantó y «el turno del héroe no llegó nunca y el consejo murió»;
mano #497 — un desfase de stacks paró la mesa sin consejos. Cada caso
se arregló por su causa puntual; la **clase** del fallo — un paso de
desfase mata el consejo sin recuperación — sigue abierta, y es la que
el Ingeniero vio hoy: su check sí se aconsejó (el primer consejo
llegó), y a partir de la subida del rival, silencio.

Dos agravantes de visibilidad:

- `_advice_if_hero_turn` y `_advice_for_stream` tragan **toda**
  excepción de `advice()` y devuelven None en silencio: si un punto de
  decisión se pierde por un error interno, no queda ni rastro.
- El rechazo `FUERA_DE_TURNO` sí va al historial de bugs, pero el
  sistema lo trata como error del alimentador y no como lo que es en
  vivo: la señal de que el modelo de turno se desfasó de la mesa real.

## 4. La referencia: cómo lo resuelve el perfil de Shanky

El modo torneo PLO5 se sembró del perfil `MTT-SNGplo5` de Shanky
(`~/workspace/projects/shanky-profiles/PLO5/MTT-SNGplo5.txt`, 2,384
líneas; disección previa en `docs/torneo_plo5.md` del proyecto
plo6-engine). Sus umbrales ya se juzgaron en su día y se rechazaron con
evidencia — **no se importa ningún número**. Lo que se toma como base,
por orden expresa del Ingeniero, es su **forma de actuar**:

1. **Arquitectura reactiva por punto de decisión.** El motor de Shanky
   re-evalúa el perfil **desde arriba en cada punto de decisión** del
   jugador: cada vez que la acción llega a él, el estado completo y
   fresco entra (`amounttocall` en 555 reglas, `pot`, `stacksize`,
   `position`, `opponents`, `stilltoact` en 66) y la primera regla que
   casa manda. No hay «plan» que sobreviva entre decisiones: hay
   re-consulta garantizada.
2. **La escalera es nativa en su vocabulario.** `raises` (las subidas
   enfrentadas en la calle) aparece en **580 reglas**: su mapa de
   spots está indexado por (calle × raises × amounttocall) —
   `raises = 0`, `raises = 1`, `raises <= 2`, con respuestas distintas
   para cada peldaño (call force / raisepot force / fold force).
3. **El check-raise es emergente, no planeado.** Con `amounttocall = 0`
   y mano fuerte, una regla puede mandar check; cuando la acción
   regresa con `amounttocall > 0` y `raises = 1`, **otra** regla —
   evaluada fresca — manda call o raise. Dos evaluaciones
   independientes: el spot check→subida→decidir está cubierto porque
   **todo** punto de decisión está cubierto.
4. **«Haber ya actuado» no es un estado especial**: es simplemente
   otro punto de decisión con otros valores (`raises` y
   `amounttocall` ya cambiaron). Su perfil no necesita saber que
   actuó: el estado fresco lo dice todo.

**Contraste con nuestra ruta:** nuestro cerebro ya recibe el
equivalente exacto de ese estado fresco (`to_call`,
`raises_faced_street`, `raises_since_hero_action`, `still_to_act`,
`hero_last_action`) — la presentación del estado **no** es el hueco.
El hueco es de **cobertura de llegada**: Shanky garantiza la
re-consulta porque su motor la dispara por turno, sí o sí; nuestra
ruta solo llega a la re-consulta si **todos** los eventos anteriores
se aplicaron en orden perfecto. La mesa real no es perfecta; el
historial lo demuestra. El arreglo, por tanto, no toca ni el cerebro
ni sus números: hace que la ruta **llegue** a cada punto de decisión
aunque la cadena traiga un paso de desfase — espejando la cobertura
de spots del perfil: todo spot donde su perfil tiene respuesta (cada
retorno de la acción al héroe, con el precio que sea) debe terminar en
una decisión fresca de nuestro cerebro.

## 5. Reconciliación de alcance (2026-12-03, tras el prompt de Nena)

Este análisis se escribió con el encargo amplio del Ingeniero
(13:41). El prompt de Nena para el mismo frente precisó después la
división del trabajo, y manda donde difieren:

- **La desincronización de §3** (la acción real rechazada con
  `FUERA_DE_TURNO` / `MONTO_NO_COINCIDE` porque el stack de un
  rival está desfasado) la arregla OTRA cuadrilla en la rama
  `fold-y-resnapshot` (resync de turno/stack/apuesta en
  `_ev_action`). La propuesta original de esta sección («la mesa
  manda», aceptar-y-reanclar) **NO se construyó aquí**: sería
  duplicar ese frente. Queda el diagnóstico de §3 como evidencia.
- **Esta rama (`redisparo-consejo`) construyó dos piezas:**
  1. **La unión con pantallas mudas** (hallazgo hermano, en
     `docs/redisparo_consejo.md`): con 3+ flujos, un dato público
     reportado por una sola pantalla quedaba `union_pending` para
     siempre y el turno canónico se congelaba — el mismo síntoma
     por otra puerta. Resolución por avance y por vencimiento
     (5 s) con barredor perezoso, en `feed_union.py`/`feed_core.py`.
  2. **La segunda acción tras el check como caso propio del
     cerebro** (el hueco exacto del prompt): `hero_was_reraised`
     solo se prendía si la última acción del héroe era
     apostar/subir; si PASÓ y le subieron, el conteo de subidas
     desde su acción quedaba en 0 y ningún modelo trataba el spot
     como caso propio. Arreglo en `table_session.py` (el conteo
     corre desde cualquier acción; el spot lleva nombre,
     `hero_checked_and_raised`), `brain.py` (la puerta de «me
     volvieron a subir» acepta también el check/call/post y la
     explicación expone el spot) y el paso del campo en
     `feed_core.py`.
- La nota de visibilidad (`advice_error` al tragar excepciones de
  `advice()`) quedó **propuesta, no implementada**: declarada en
  el reporte como pendiente menor.

Detalle, pruebas y antes/después por secuencia:
`docs/redisparo_reporte.md`.
