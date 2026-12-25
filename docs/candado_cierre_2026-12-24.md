# Cierre del candado: la ráfaga residual de «un turno, una decisión»

**Fecha:** 2026-12-24 · **Clon:** `cerebro-candado-cierre` (desde `cerebro-validador-allin`, HEAD `b28827f` = el árbol desplegado en la caja, main `afecbb9`)
**Archivos tocados:** `feed_server.py` (ráfagas) y, por la pieza hermana de la §6, `app_local/feed_core.py` + `src/plo6_engine/table_session.py` (+ 2 tests nuevos). **Sin despliegue:** la palabra la tiene el Ingeniero.
**Orden:** Ingeniero Hugo Ortsac, 2026-12-24 18:13 CST — cerrar la familia de errores de «se trababa / no respondía».

---

## 1. Estado del que se parte (verificado)

El diagnóstico «sin consejo» del 2026-12-23 sentenció que nunca hubo consejo lento: hubo consejo **suprimido** por el candado (45 spots), **vetado** por firma (38 en mesa 30) o turnos inexistentes; el crash del grabador por `hand_end` string lo corrigió la guarda del paquete nº 1. El paquete nº 2 (desplegado hoy: candado con confirmación de envío + destrabe por re-emisión 1×/spot del vigilante + reintento tras veto de firma) cerró la supresión larga de la mano …636 de mesa 27.

Pero en la sesión en vivo de hoy (2026-12-24, mesa 32, ya con el paquete nº 2) el candado **no quedó cerrado del todo**: ráfagas de «un turno, una decisión» en las manos **1470** (8× en 12 s), **1471** (9× en 15 s y 10× en 19 s, dos spots de la misma mano, con VIGILANTE ATORADA y destrabe en ambos), **1476** (10× en 22 s) y **1514** (4× en ~5 s). Evidencia: `auditoria_sesion_2026-12-24.md` (Infraestructura, marcas «después» del redespliegue).

## 2. Causa raíz: dos nociones de «mismo turno» que no coinciden

El sistema juzga «este turno ya recibió su consejo» con **dos llaves distintas**:

- **La firma** (`_firma_consejo`): huella fina del estado — mano, calle, asiento, `to_call`, apuesta de calle, **stack**, **bote**, apuesta vigente, boards, **largo del `action_log`**, acción y monto. La usan el anti-duplicado, el empuje y el vigilante.
- **El spot** (`_clave_turno`): lo que el héroe enfrenta — identidad de la mano, calle, asiento, `to_call`, apuesta de calle del héroe, apuesta vigente, boards. Lo usa el candado de turno dentro de `_cc_send_advice`.

Mientras el héroe **delibera** (su turno sigue abierto), la unión re-fusiona el estado entre pantallas y la firma **parpadea** (cambian el largo del log, el bote o un stack) sin que el spot cambie un ápice. En ese hueco:

1. **El empuje** (temporizador de 2 s, `_empuje_consejos_pendientes`) compara solo firmas: firma nueva ≠ firma enviada ⇒ «hay un consejo sin entregar» ⇒ intenta el envío. La puerta de turno lo frena (bien), pero cada intento imprime «un turno, una decisión» y paga su recálculo. Con el héroe pensando 12–22 s, eso es la ráfaga: **8–10 líneas por spot, con cadencia de ~2 s** — la firma exacta de las ráfagas de la 1470, la 1471 y la 1476.
2. **El camino de eventos** (`_cc_apply_event` → `_drain_pending_advice`) hace lo mismo por evento: cada evento que reaplica el mismo spot deja un consejo pendiente que el drenaje intenta contra el spot ya decidido. En la **1514**, en plena tormenta de reaplicaciones del resync, fueron 4× en ~5 s (más rápido que el metrónomo del empuje: eran los dos caminos a la vez).
3. **El vigilante** también juzga por firma: sello por pantalla viejo (≥25 s) + firma actual ∉ firmas enviadas ⇒ declara **ATORADA** aunque la decisión del spot **sí se entregó y se confirmó**. En la **1471** lo hizo dos veces (una por spot: el CHECK del flop a los 35 s y el FOLD ante la apuesta de 29 a los 27 s) y quemó en ambos el destrabe único del spot, re-emitiendo una SCAction duplicada sobre un turno que estaba esperando al jugador, no atorado. Es la «re-emisión legítima contada mal»: el destrabe es la red diseñada para la …636 (spot registrado que nunca cuajó en la pantalla), y del lado del servidor un turno entregado con el jugador pensando es indistinguible de uno perdido — por eso la corrección **no** toca el vigilante ni el destrabe (ver §4); lo que se corta es la ráfaga que lo alimenta y el ruido que lo rodea.

**Por qué la puerta no bastaba:** el candado cumplía su función (ningún consejo duplicado llegó a la APK en estas manos; en la 1471 el héroe siguió ambos consejos y en la 1476 actuó por su cuenta). El defecto no era de la puerta: era de los **reintentos**, que no consultaban el registro de spots antes de intentar.

### Causa por ráfaga observada

| Mano | Ráfaga | Mecanismo |
|---|---|---|
| 1470 | 8× / 12 s, FOLD preflop asiento 6 | Empuje: envío FOLD confirmado, héroe delibera, firma parpadea → 8 intentos frenados. El héroe pagó (contra el consejo) antes del umbral del vigilante: sin destrabe. |
| 1471 spot 1 | 9× / 15 s, CHECK flop + ATORADA 35 s | Empuje en ráfaga; al cumplirse el umbral, el vigilante (juicio por firma) declara atorada un spot entregado y quema su destrabe re-emitiendo. |
| 1471 spot 2 | 10× / 19 s, FOLD flop ante 29 + ATORADA 27 s | Spot nuevo (el por igualar cambió 0 → 29): mismo ciclo completo, segundo destrabe de la mano (uno por spot, dentro del tope diseñado). |
| 1476 | 10× / 22 s, CHECK/FOLD flop | CHECK inicial confirmado a las 14:40:07; el empuje reintenta con la firma parpadeada y el consejo recalculado alterna CHECK/FOLD sobre fotos parpadeadas — ambos frenados por el mismo spot registrado. El héroe apostó por su cuenta y la ráfaga murió con su acción. Sin destrabe. |
| 1514 | 4× / ~5 s, RAISE preflop | RAISE confirmado (hubo además 1 duplicado benigno); la ráfaga corta viene del camino de eventos (reaplicaciones del resync) sumado al empuje. El atoro posterior de esta mano (ciclo de RESYNC por SUBIDA_ILEGAL cada ~15 s hasta el reinicio del servicio) **no** es del candado: es el defecto del rival recargado, que entró a esta misma entrega como pieza hermana — ver §6. |

## 3. La corrección (solo `feed_server.py`)

Una consulta compartida y dos consultas en los caminos de reintento. La puerta de `_cc_send_advice` **no se toca**.

- **`_spot_ya_decidido(table_id, screen, advice)`** (nueva): calcula la clave de turno con las mismas fuentes que la puerta (foto viva primero, `hand_id` del hub por `status()`) y consulta el mismo registro (`_turno_ya_enviado`). Si la clave no se puede calcular, devuelve `False` y el consejo sigue su camino histórico: la puerta decide.
- **`_empuje_consejos_pendientes`**: en la rama de firma, tras la comparación de firmas, si el spot ya está decidido se salta el ciclo **antes** de anotar foto e intentar — el trabajo del empuje en ese turno ya está hecho. En la rama de respaldo, la consulta va **antes** de construir el respaldo (con una sonda de solo asiento): un spot decidido ya no produce ni la línea RESPALDO ni la de candado por ciclo.
- **`_drain_pending_advice`**: cada pendiente cuyo spot ya está decidido se descarta en silencio al drenar; los demás se envían como siempre.

### Lo que NO se toca, y por qué

- **La puerta de turno de `_cc_send_advice`** y su línea: sigue siendo la guarda de último recurso para cualquier camino no previsto.
- **El vigilante y `_destrabe_turno_atorado`**: su regresión (`test_candado_turno_destrabe.py`, la …636) codifica el diseño vigente — spot registrado que no cuajó, héroe aún por actuar, firma parpadeada ⇒ una re-emisión. Cambiar su criterio habría reabierto la …636. Con la ráfaga cortada, el destrabe vuelve a ser lo que es: una red que se dispara una vez por spot en silencio de verdad, no el final ruidoso de 10 intentos.
- **La línea 4882 de `feed_core.py`** (check fuera de turno): no se toca — quedó asentado hoy que tocarla reviviría los atascos del 2026-12-04, y esta corrección ni siquiera vive en ese archivo.
- **El resync de la 1514**: familia distinta (resync por acción rechazada en `feed_core.py`); no era parte de la corrección del candado, pero entró a este clon como pieza hermana verificada — ver §6.

## 4. Regresión

`tests/test_candado_rafaga_reintentos.py` (nuevo, 4 tests, arnés espejo del de la …636):

| Test | Sin el arreglo | Con el arreglo |
|---|---|---|
| Empuje: parpadeo del mismo spot ×3 ciclos | **3 líneas de candado** (ráfaga reproducida) | 0 líneas, 1 solo envío |
| Empuje: spot nuevo (rival apuesta 29) sí sale | pasa | pasa (la guarda no tapa consejos reales) |
| Drenaje: 3 eventos del mismo spot | **3 líneas de candado** | 0 líneas, 1 solo envío |
| Respaldo: spot decidido sin consejo del cerebro | **líneas RESPALDO + candado por ciclo** | silencio, 1 solo envío |

Verificado en ejecución: sin el arreglo, 3 fallos y 1 pase; con el arreglo, **4/4 verdes**, y la regresión de la …636 (`test_candado_turno_destrabe.py`, 7 tests) sigue verde — el destrabe y la supresión del duplicado real quedan intactos.

**Suite completa del clon:** con solo la corrección del candado, 1038 passed + 39 subtests (0 fallos). Con ambas correcciones (candado + 1514, §6), **1042 passed + 39 subtests, 0 fallos** — los 1034 del árbol desplegado más los 8 tests nuevos (4 de ráfaga + 4 de la 1514).

## 5. Qué queda listo y qué falta para producción

Listo en el clon `cerebro-candado-cierre` (commit local, sin subir):

- La corrección de `feed_server.py` (§3) y su regresión.
- La corrección de la 1514 (§6) y su regresión.
- Este documento.

Para producción falta **solo la palabra del Ingeniero** («despliega la corrección del candado»), con el procedimiento de siempre: PR contra `main` desde el clon, puerta de suite en la caja antes de reiniciar, verificación de hash de los archivos tocados caja/clon tras el despliegue y reversa identificada (el `main` vigente al desplegar). Nada de esto se ejecutó: ni GitHub ni la caja se tocaron.

## 6. Pieza hermana: la mano 1514 — el rival recargado que la sesión no ve

Investigación de Nena (cerrada de su lado, solo lectura en la caja), **verificada aquí contra el código y reproducida en regresión** antes de aceptarla — no se dio por buena por venir de ella.

### 6.1 Lo que pasó (según su lectura de la bitácora, y lo que el código confirma)

PAOLABRACHO quebró en la 1508 y **recargó en el juego real**; la sesión nunca se enteró: de la 1509 a la 1514 su stack de inicio figura **0**, y cada acción suya (aportó 16 y 22 en esas manos) se aceptó reponiendo el stack justo — un **all-in ficticio** tras otro. En la 1514: seat1 (SB) resube a **8** y en la sesión queda all-in (stack 0); seat2 (BB, stack **257**) resube en el juego real y la bitácora (21:14:10 UTC, seq 2165) lo rechaza **SUBIDA_ILEGAL**. La mesa quedó congelada hasta el reinicio del servicio (15:21 CST) y la mano sigue abierta.

### 6.2 Verificación contra el código — las tres afirmaciones se sostienen

1. **«can_raise falso porque max_matchable_to quedó en None»** — cierto en `table_session.legal_limits`: `max_matchable_to` es el mayor (apuesta de calle + stack) entre rivales no foldeados **con stack > 0**; con seat1 all-in en 0 y todos los demás foldeados, la lista queda vacía ⇒ `None` ⇒ `can_raise = False` y `max_raise_to = None` (la regresión lo aserta sobre el estado armado).
2. **«El mensaje engaña»** — cierto: `raise_to` rechazaba con «su stack no supera la apuesta vigente», culpando al stack de seat2 (que tenía 257). La regresión reproduce el mensaje viejo palabra por palabra sin la corrección.
3. **«La rama raise no tiene resync para ese caso y force no lo salta»** — cierto: en la rama bet/raise de `_ev_action` (`feed_core.py`) el único resync repone el stack **del que sube** cuando su total lo supera; con `can_raise` en falso, `max_raise_to` llega `None` y la puerta pot-limit del feed ni siquiera se evalúa; `raise_to` valida `can_raise` **antes** del tope y `force` salta solo el tope, no esa puerta ⇒ `TableSessionError` → `SUBIDA_ILEGAL`, sin cura posible. La mano se tira y el turno queda atorado.

Nota de alcance: los datos vivos (nombre del rival, montos 16/22, seq 2165) vienen de la lectura de Nena en la caja; aquí se verificó el **mecanismo completo** en código y se reprodujo el spot exacto en regresión con esos montos (SB all-in a 8, BB con 257).

### 6.3 La corrección (su propuesta, tal cual, en `feed_core.py` y `table_session.py`)

- **`feed_core.py`, rama bet/raise**: si `can_raise` es falso **solo** porque `max_matchable_to` es `None` y el tráfico trae una subida con total mayor que el nivel vigente, la subida es la evidencia del desync (el juego real no ofrece resubir contra un campo all-in: alguien vivo tenía fichas detrás). Se repone el stack del rival vivo — el de mayor apuesta de calle, el agresor vigente — hasta que pueda igualar el total (`total − su apuesta de calle`, con `resync_stack`, que solo sube), se marca `resync` con nota `resync_rival_recargado` en la bitácora, se recalculan los límites y la subida sigue por la vía normal. Sin rival vivo que curar, no se toca nada.
- **`table_session.py`, `raise_to`**: cuando `can_raise` cae por `max_matchable_to is None`, el error dice la causa real («ningún rival vivo puede igualar — todos figuran all-in o foldeados en la sesión») en vez de culpar al stack del que sube. El mensaje clásico queda intacto cuando el stack propio sí es la causa (regresión c).

### 6.4 Regresión

`tests/test_validador_recarga_1514.py` (nuevo, 4 tests, arnés espejo del de la 1428):

| Test | Sin la corrección | Con la corrección |
|---|---|---|
| (a) SB all-in ficticio a 8 → BB resube a 24 (máximo pot-limit exacto del spot curado) | **SUBIDA_ILEGAL, mano congelada** | aplicada; stack de seat1 curado a 16; nivel 24; bote 32 |
| (b) Mensaje de `raise_to` en el spot armado | **«su stack no supera la apuesta vigente»** (engañoso) | distingue la causa real |
| (c) Mensaje clásico cuando el stack propio sí es la causa | pasa | pasa |
| (d) Sin desync (rival con fichas detrás) la resubida no toca stacks | pasa | pasa |

La regresión de la 1428 (`test_validador_allin_corto_1428.py`) sigue verde junto a esta: son las dos caras del mismo defecto y ahora las dos tienen cura y batería.
