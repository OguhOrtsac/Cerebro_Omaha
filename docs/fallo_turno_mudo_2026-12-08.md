# Fallo «turno mudo» — 2026-12-08

**Orden del Ingeniero Hugo Ortsac (13:42 CST):** «no podemos permitir que a
veces sí tome decisión y a veces no». Regla de oro que fija este trabajo:
**todo turno del héroe produce EXACTAMENTE UNA acción legal ejecutable,
siempre.**

**Rama:** `fix-turno-nunca-mudo` (desde el main fresco de Cerebro_Omaha,
`0ec5bdf`). **SIN DESPLEGAR** — el despliegue será con su palabra en
ventana limpia. Anomalías registradas: A-159, A-160, A-161 en
`docs/anomalias.md` (proyecto plo6-engine).

Evidencia viva tomada de la caja (`/opt/cerebro/data/`): `feed_bitacora.jsonl`
(4,599 líneas), `historial_bugs.jsonl` (882 líneas), `manos_reales.sqlite`
(copia consistente por la API de backup de sqlite3 vía SSH; la caja no trae
CLI de sqlite3) y el diario del servicio (`journalctl -u cerebro`). Copias
de trabajo en `~/workspace/projects/cerebro-turno-mudo-datos/`.

---

## Fallo 1 — Turno mudo por excepción (A-159)

**Evidencia.** 19:39:57 UTC, mesa 24, pantalla del asiento 2: la bitácora
registra `SIN_CARTAS_DEL_HEROE` (mano `…0001035-9`) y acto seguido
`EXCEPCION_AL_CONSEJAR` ×2: `advice()` lanzó
`InvalidCardError: Bote y cantidad por igualar no pueden ser ambos 0`
(`src/plo6_engine/brain.py:1020`, `_validate_state`; la misma validación
existe en `holdem_brain.py:221` y `mataases_brain.py:273`). Los llamadores
(`_advice_for_stream`, `_union_consejos_disponibles` en feed_core) atrapan
la excepción, la registran y devuelven None: **ninguna acción salió para
ese turno**. A las 19:42:36 la misma pantalla volvió a dar
`SIN_CARTAS_DEL_HEROE`.

**Causa raíz.** Un estado reconstruido por snapshot sin posteos dejó la
sesión canónica con bote 0 y por_igualar 0 en pleno turno del héroe (las
cartas pasaron la puerta por la fusión de la unión; el estado monetario
venía en cero). `advice()` no tenía ninguna puerta para el estado
degenerado: el estado llegaba hasta `decide()` y moría en su validación.

**Arreglo.**
- `FeedHub.advice()` (feed_core): puerta `ESTADO_SIN_BOTE` — si
  `pot_total ≤ 0` y `to_call ≤ 0` en turno del héroe, negativa registrada
  y **sin excepción** (la validación de `decide()` queda como está: es la
  última red, ya no el camino). Un turno real nunca tiene el bote en 0:
  las ciegas/antes lo forman antes de que nadie decida.
- Contención en la capa de envío (feed_server, empuje de consejos, ciclo
  de 2 s): si `advice()` no da consejo **o lanza**, y la foto viva
  confirma que es el turno de ese asiento (mano activa, `turn_seat` ==
  asiento, no foldeado, con fichas), sale **exactamente una** acción de
  respaldo legal por la puerta normal de envío — CHECK si por_igualar
  == 0, FOLD si no — con registro ruidoso (`RESPALDO mesa …`). Si la foto
  no confirma el turno, no sale nada: el respaldo no inventa turnos (en el
  incidente de las 19:39:57 el turno real era de otro asiento según la
  evaluación posterior, así que ahí el respaldo correctamente no habría
  disparado; dispara cuando el turno SÍ es del héroe y el cerebro calla).

**Replay.** `TestEstadoEnCero`: la foto en cero exacta (snapshot con
`pot_carried=0`, `current_bet=0`, turno del héroe, sus cartas conocidas)
— antes: `InvalidCardError` desde `brain.py:1020`; después: negativa
registrada, sin excepción. `TestRespaldoEmpuje`: sin consejo o con
excepción → 1 respaldo (FOLD con por_igualar > 0, CHECK con 0), el
segundo ciclo del empuje no repite; sin turno confirmado → 0 envíos.

---

## Fallo 2 — Cuatro consejos para un turno, mano 921 (A-160)

**Evidencia.** Mano 921 de mesa 24 (jugador3, BTN, 9♠ J♥ Q♣ 6♠ 9♥; mano
PPP `261208082503-15292668-0001043-9`). El diario de la caja muestra para
UN spot preflop (por_igualar 2,500,000 del tráfico): CALL 2,500,000
(19:41:15), RAISE 7,500,000 (19:41:17), CALL 2,500,000 (19:41:20),
CALL 2,500,000 (19:41:39 — el ejecutado, tabla `decisiones` id 1210,
seguida=1); y el spot de flop recibió CALL 10,000,000 **dos veces**
(19:41:52, ids 1212/1213). Perdió 102,000 fichas de pantalla en la mano.

*Nota sobre el parte inicial:* el RAISE enviado fue de 7,500,000 del
tráfico **añadidos** (75,000 de pantalla; total de calle 80,000 contra
apuesta vigente 30,000, mínimo legal 55,000): contra el estado que el
cerebro había calculado, era legal. El daño no fue una resubida ilegal
sino el **vaivén**: cuatro decisiones contradictorias en ~24 s; en la APK
cada SCAction nueva cancela la anterior, y el jugador —que estaba
ejecutando la resubida— se quedó «sin poder mover». (La guarda contra la
resubida que no supera la vigente sí existía como hueco real en otra
rama del recorte: ver Fallo 3b.)

**Causa raíz (tres piezas, verificadas en código y en las firmas de la
bitácora).**
1. La firma del consejo incluye lo que parpadea: `feed_core.
   _firma_estado_consejo` y `feed_server._firma_consejo` incluyen el
   largo del `action_log` y el `pot_total`. Con la unión re-fusionando
   fotos de 3 pantallas, el log creció 7→8→9→10 y el bote saltó
   5.0M→7.5M **sin que el spot cambiara** (por_igualar 2.5M, apuesta de
   calle 500k, apuesta vigente 3.0M, constantes en las cuatro firmas).
   La semilla del Monte Carlo es nº de mano × 100000 + largo del log:
   cada parpadeo recalculó con otra semilla, la equity saltó
   (0.548/0.618/0.565/0.540) y el consejo volteó CALL↔RAISE.
2. La deduplicación de envío compara la firma completa (que además
   incluye la propia acción y el monto): un consejo distinto nunca es
   «duplicado». No existía identidad de TURNO en ninguna capa.
3. `_notar_resultado_evento` **limpia** el registro de enviados de la
   mesa con cada evento snapshot/hand_start aplicado: con 3 pantallas
   emitiendo snapshots, el registro se borraba continuamente y ni la
   misma firma quedaba frenada (el par idéntico del flop lo prueba).

**Arreglo.**
- `feed_core.advice()`: la caché del consejo se sirve por **clave de
  spot** — (mano, calle, asiento, por_igualar, apuesta de calle del
  héroe, apuesta vigente, cartas del héroe, boards, marcha, variante,
  nº de boards, sims) **más** los insumos que sí pueden completarse a
  mitad de turno sin ser parpadeo: las manos conocidas de los
  compañeros (la pantalla del socio aterriza tarde y el consejo debe
  recalcularse con sus cartas muertas, como hacía la firma completa),
  el interruptor de vista de compañeros, el tipo de mano y el contexto
  de torneo/declarado de la capa ICM. Lo que sale de la clave es justo
  lo que parpadea: **el bote y el largo del log**. Durante un turno
  real nada de la clave puede cambiar (nadie más actúa mientras el
  héroe decide), así que todo cambio de la firma completa dentro del
  spot es parpadeo: **el primer consejo calculado ES el consejo del
  turno** y el Monte Carlo no se recalcula. La firma completa se sigue
  guardando en la entrada como registro. (La precisión de la clave la
  cazaron dos baterías vecinas: la del interruptor de compañeros —
  vista y cartas del socio — y la del atorón — la identidad de la
  mano, ver el punto siguiente.)
- `feed_server._cc_send_advice`: registro de turnos `_TURNOS_ENVIADOS`
  con la misma clave de spot leída de la **foto viva**. La primera
  decisión enviada quema el turno para esa pantalla, traiga el consejo
  la firma que traiga. El registro **no** se limpia con snapshots; solo
  lo limpia la resincronización por acción rechazada (el consejo no
  cuajó en la mesa y el turno sigue abierto de verdad), y se acota a la
  mano vigente de cada pantalla. Las llamadas directas sin firma y sin
  marca de respaldo conservan el comportamiento histórico (compatibilidad
  con la batería de la ronda 2).
- La identidad de la mano en la clave de envío es el **hand_id del feed**
  (el gameid de la sala, leído del hub al enviar), no el `hand_number`
  de la sesión: tras el cierre forzado de una mano atorada y la
  reapertura, la sesión reconstruida numera la mano nueva con el mismo
  número que la muerta (la batería del atorón lo probó: dos manos
  distintas, ambas «mano 2» para la sesión, mismo spot — la segunda
  quedaba frenada como «duplicada» hasta que la clave usó el gameid).
  En el hub la clave de spot ya incluía `feed.hand_id` desde el diseño.

**Replay.** `TestParpadeoMismoSpot` (hub): bote +3 y una acción fantasma
re-fusionada en el log sobre el mismo spot → 0 simulaciones nuevas y el
mismo consejo. `Test921UnSoloConsejoPorTurno` (envío): la secuencia
exacta CALL/RAISE/CALL/CALL con las firmas parpadeantes → **1 solo
envío, el primero**; y cuando el spot cambia de verdad (resubida del
rival, otro por_igualar) el consejo nuevo SÍ sale (el freno es por
turno, no por mano).

---

## Fallo 3 — La puerta que tiraba la decisión (A-161)

**3a. FOLD gratis tirado.** 19:40:49 UTC, mesa 26, jugador1: «CC:
consejo FOLD 0.0 mesa 26 letra A NO enviado: el to_call vigente del
héroe es 0.0 (un FOLD no sale con to_call ≤ 0; sería CHECK)». La guarda
dura de la ronda 2 frenaba el FOLD rancio — y no ponía nada en su lugar:
turno mudo, el jugador picó a mano. `_corregir_consejo_al_envio`
convertía CHECK↔CALL y recortaba RAISE, pero no FOLD→CHECK.

**Arreglo 3a.** La guarda ahora **convierte**: FOLD con por_igualar vivo
≤ 0 sale como **CHECK 0** y continúa por el resto de puertas, con el
registro de la conversión. Un FOLD jamás sale como FOLD en gratis (la
intención de la ronda 2 se conserva) y el turno no queda mudo. La prueba
de la ronda 2 (`test_fold_con_to_call_vigente_cero_no_sale_jamas`) se
actualizó a este contrato, con el motivo escrito en la propia prueba.

**3b. Resubida que no supera la vigente.** `clip_raise_to_legal`
(feed_core) dejaba pasar intacta una «resubida» cuyo total de calle no
supera la apuesta vigente cuando el total era justo el all-in del héroe
(la excepción del all-in corto del piso legal de la ronda 6): una RAISE
con añadido ≤ por_igualar es inejecutable tal cual.

**Arreglo 3b.** Guarda al frente de `clip_raise_to_legal`: con
por_igualar > 0, un añadido ≤ por_igualar degrada a **CALL** con el
monto de igualar vigente, antes de cualquier otra cuenta. **Criterio
declarado:** degradar a igualar, no inflar a la resubida mínima legal —
una resubida calculada sobre un estado posiblemente parpadeante no se
amplifica en la puerta; si el cerebro la quiere, la pedirá en el
siguiente spot con el estado ya firme. La primitiva es compartida: la
usan el propio consejo (feed_core) y la puerta de legalidad al envío
(feed_server), así que ninguna capa puede emitirla.

**Replay.** `TestFoldGratisSaleCheck`: el FOLD de la mesa 26 → sale 1
CHECK 0. `TestResubidaQueNoSupera`: all-in corto con total 25,000 ≤
vigente 30,000 → CALL 20,000 (igualar capado a su stack); la resubida
real (total 55,000 = mínimo legal) no se toca.

---

## Cartas del héroe ausentes (parte del Fallo 1)

**Evidencia.** La bitácora repite `SIN_CARTAS_DEL_HEROE` para la mesa 24
asiento 2 en las manos `…0001059-6`, `…0001065-6`, `…0001070-6`,
`…0001078-6`, con `cartas_conocidas: []` y `cartas_fusionadas: []`. La
mano 924 quedó registrada sin cartas del héroe (y como «ganada» con
aportado 0: artefacto de la desincronización). El `historial_bugs` dice
por qué su pantalla se rompió: desde 19:43:36 UTC los eventos del
dispositivo de jugador3 (`jugador3-abdccce374011f8f`) empezaron a ser
RECHAZADOS (`ACCION_NO_COINCIDE`, `SUBIDA_ILEGAL` «todavía no hay
bote», `CIERRE_FORZADO` «el bote es 0»): su vista de la mesa tenía el
bote en 0, y sus cartas/acciones dejaron de fusionarse en la sesión
canónica.

**Hueco de código (verificado).** Para el héroe primario, `advice()`
leía SOLO `feed.hero_cards`; si las cartas aterrizaban en
`known_cards` (fusión de la unión, migración de asiento) sin poblar
`hero_cards`, la puerta SIN_CARTAS cerraba igual.

**Arreglo.** Para el primario, `advice()` resuelve las cartas en orden:
`hero_cards` → `known_cards[hero]` (con registro
`CARTAS_DEL_HEROE_DESDE_CONOCIDAS`, una vez por mano). Si ni así hay
cartas y es su turno, aplica el respaldo del Fallo 1 con su registro —
la pantalla ya no se queda muda en silencio: o hay consejo, o hay
respaldo ruidoso, o la foto viva dice que no es su turno.

**Replay.** `TestCartasDesdeConocidas`: `hero_cards` vaciado con las
cartas presentes en `known_cards` → el consejo sale con esas cartas
(antes: SIN_CARTAS).

---

## Batería

- Nueva: `tests/test_turno_nunca_mudo.py` — 12 pruebas (los tres
  replays + controles: otro spot sí sale, resubida real no se toca,
  respaldo sin turno confirmado no sale). Antes de los arreglos:
  9 fallaban (las 3 de control pasaban); después: **12/12**.
- Baterías vecinas tocadas: `test_huecos_ronda2` (contrato del FOLD
  actualizado + aislamiento del registro nuevo),
  `test_fix_servidor_consejo` y `test_historial_captura` (aislamiento
  del registro nuevo); `test_cache_consejo_4a`,
  `test_consejo_streams_cc`, `test_redisparo`,
  `test_segundas_acciones`, `test_resync_accion`,
  `test_turno_atorado_heroe`, `test_turno_atorado_rival`,
  `test_huecos_ronda6`, `test_huecos_ronda8`, `test_fold_check_gratis`,
  `test_sin_consejo_tras_fold` — en verde.
- Suite completa del repo: **785 passed, 2 subtests passed, 0 fallos**
  (pytest, `PYTHONPATH=src`, Python 3.12.3 del venv del proyecto).
  En el camino, la suite cazó tres precisiones que quedaron dentro:
  la puerta del estado en cero no debe preemptar el «posteo forzado»
  de Hold'em (la puerta vive en el camino de Omaha, tras los desvíos
  de pozo y Hold'em); la identidad de la mano en la clave de envío es
  el hand_id y no el número de sesión (batería del atorón); y la
  clave de spot del hub incluye las cartas de los compañeros y el
  interruptor de vista (batería del interruptor).

## Archivos tocados

- `app_local/feed_core.py` — puerta `ESTADO_SIN_BOTE`; resolución de
  cartas del primario desde las conocidas; caché del consejo por clave
  de spot; guarda de resubida que no supera en `clip_raise_to_legal`.
- `feed_server.py` — registro de turnos `_TURNOS_ENVIADOS` + clave de
  spot en `_cc_send_advice`; conversión FOLD→CHECK en la guarda;
  respaldo del empuje (`_consejo_respaldo`); limpieza de turnos solo en
  la resincronización por acción rechazada.
- `tests/test_turno_nunca_mudo.py` — batería nueva.
- `tests/test_huecos_ronda2.py`, `tests/test_fix_servidor_consejo.py`,
  `tests/test_historial_captura.py` — aislamiento del registro nuevo
  y contrato del FOLD actualizado.
