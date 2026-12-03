# Re-disparo del consejo — reporte de entrega (rama `redisparo-consejo`)

**Base:** `main` en `ee293d0`. **Estado:** construido y verificado
en local; sin push, sin PR, sin despliegue (protocolo del
Ingeniero: él confirma el estado de despliegue y se re-chequea su
`main` antes de juntar ramas). **Suite:** 410/410 en verde
(387 de `main` + 23 nuevas), con la forma del repo
(`python -m unittest discover -s tests`; en esta VM el intérprete
con `treys` es el venv de plo6-engine — la forma literal del
prompt asume el site-packages de la caja de Nena).

## El síntoma y sus tres mecanismos (no confundirlos)

El Ingeniero, jugando en vivo (2026-12-03 13:26): aconseja CHECK,
pasa, un rival apuesta/sube detrás y no llega consejo nuevo. La
investigación separó TRES mecanismos distintos con el mismo
síntoma:

1. **La desincronización** (la causa raíz del caso vivo, según el
   diagnóstico de Nena): el stack de un rival está desfasado, la
   subida real se rechaza con `FUERA_DE_TURNO` /
   `MONTO_NO_COINCIDE`, el turno nunca regresa. **La lleva la
   cuadrilla `fold-y-resnapshot`. Esta rama NO la toca.**
2. **La unión con pantallas mudas** (hallazgo de esta cuadrilla,
   reproducido exacto): con 3+ flujos, un dato público reportado
   por una sola pantalla quedaba `union_pending` PARA SIEMPRE
   (sin mayoría y sin otro escape que el voto de todos); el turno
   canónico se congelaba y el consejo moría. **Arreglado aquí
   (pieza A).**
3. **La segunda acción tras el check no era un caso del cerebro**
   (el hueco del prompt de Nena): el consejo sí se recalcula por
   evento y el turno sí regresa, pero `hero_was_reraised` solo se
   prendía si la última acción del héroe era apostar/subir; si
   PASÓ y le subieron, `raises_since_hero_action` quedaba en 0 y
   el spot no existía como caso propio. **Arreglado aquí
   (pieza B).**

La referencia de cobertura es la forma de actuar del perfil
MTT-SNGplo5 de Shanky (orden del Ingeniero): re-evaluación fresca
en CADA punto de decisión, la escalera indexada por
(calle × raises × amounttocall), «haber actuado» sin estado
especial. Sus umbrales NO se importaron (juzgados y rechazados
con evidencia en el modo torneo); se espeja el mapa de spots.
Disección completa en `docs/redisparo_analisis.md` §4.

## Pieza A — la unión ya no congela el consejo

- `app_local/feed_union.py`: `UNION_PENDING_TIMEOUT_S = 5.0`;
  `VoteSlot` sella su creación (`created_at`, reloj monótono) y
  expone `age_seconds()` / `is_expired()`; el estado del slot
  declara su edad.
- `app_local/feed_core.py`: resolución de slots pendientes **por
  avance** (al votar un slot posterior, los anteriores se
  resuelven antes: mayoría si la hay; si no, primera recibida,
  con alarmas a las perdedoras — el mismo escape que ya existía
  para `total_voters >= n_streams`) y **por vencimiento**
  (`FeedHub.resolver_slots_vencidos`: slot con ≥1 voto y edad
  > 5 s se resuelve igual; si su aplicación canónica falla por
  dato rancio, se descarta con alarma `union_slot_descartado`, no
  se reintenta). El barrido corre en cada lectura de
  consejo/estado, en cada evento de unión y cada segundo en un
  **hilo barredor perezoso** (demonio, weakref al hub: muere con
  él, un hilo por hub).
- Pruebas: `tests/test_redisparo.py` — `TestUnion` (E1 sin
  regresión: mayoría y alarma de discrepancia; E2 por avance; E2
  por vencimiento; el hilo barredor desatasca sin que llegue
  nada; voto tardío → alarma sin reaplicar; el hilo muere con el
  hub) y `TestVoteSlot` (edad y vencimiento). En `main` el
  archivo ni carga (`UNION_PENDING_TIMEOUT_S` no existe): rojo
  por construcción.

## Pieza B — la segunda acción tras el check, caso propio

- `src/plo6_engine/table_session.py`:
  - `_record` sella `_raises_after_action[seat] = raises_street`
    en TODA acción registrada (antes el sello solo existía en
    `raise_to`): ahora hay base para contar subidas desde
    cualquier última acción.
  - `decision_context`: `raises_since_hero_action` se calcula
    desde la última acción sea cual sea (check/call/post/
    bet/raise); `hero_was_reraised` = última acción presente y
    conteo ≥ 1; campo nuevo **`hero_checked_and_raised`** =
    última acción `check` y conteo ≥ 1 (el spot con nombre).
- `src/plo6_engine/brain.py`:
  - `DecisionState` gana `hero_checked_and_raised: bool = False`.
  - La puerta interna `hero_was_reraised` acepta última acción
    en (bet, raise, **check, call, post**) con
    `raises_since_hero_action >= 1` y `to_call > 0`.
  - La explicación expone `hero_checked_and_raised`.
- `app_local/feed_core.py` (`advice()`): pasa
  `ctx["hero_checked_and_raised"]` al `DecisionState`.
- **Impacto en las decisiones de hoy, declarado:** los
  parámetros `reraised_*` valen 0.0 en las políticas adoptadas,
  así que ninguna decisión numérica cambia; lo que cambia es que
  el contexto y la explicación identifican el spot con la verdad
  (conteo y banderas) y la puerta queda armada para el día en que
  esos márgenes se midan. La candidata check-raise sigue APAGADA
  (`checkraise_fraction = None` en toda política vigente: fue
  medida en 2026-11-06 y no adoptada; no se enciende sin banco).
- Pruebas: `tests/test_segundas_acciones.py` — las 6 secuencias
  del prompt (§5) + PLO6 board sencillo + modo torneo + Hold'em.

## Antes / después por secuencia (prompt §5 + añadidos)

| Secuencia | Antes (main ee293d0) | Después (esta rama) |
|---|---|---|
| 1. Check y subida (mano #104, mesa 6) | Consejo fresco llega, pero con el spot invisible: `raises_since=0`, `hero_was_reraised=False`, sin `hero_checked_and_raised` | Consejo nuevo en la misma calle enfrentando 0.35 **de pantalla** (10 fichas × 0.035; `display_amount=0.35` si es CALL), contexto: last=`check`, since=1, reraised=True, checked_and_raised=True |
| 2. Check, subida, pago, resubida | Segundo regreso sin spot; tercer regreso igual | Consejo nuevo en el 2º regreso (check/1/checked) y en el 3º (last=`call`, since=1, reraised=True, `raises_faced_street=2`) |
| 3. Check gratis de BB y apuesta en el turn | OK de ruta; regla dura sin prueba | Con `to_call==0` el consejo es CHECK (nunca FOLD); en el turn llega consejo fresco para la apuesta nueva |
| 4. Subida preflop y resubida | La bandera sí se prendía (last=`raise`) | Verificado: consejo fresco y correcto, banderas intactas |
| 5. Doble board PLO6 (bomba) | Spot invisible como en la 1 | Consejo nuevo con el spot identificado (check/1/checked) |
| 6. Héroe foldeado | Sin consejo por construcción (el turno nunca le regresa) | Verificado igual. La guarda EXPLÍCITA contra un snapshot desincronizado que le fije el turno vive en `fold-y-resnapshot` (prompt §5.6): no se rehízo |
| + PLO6 board sencillo | Spot invisible | Escalera completa con el spot identificado en 2º y 3º regreso |
| + Modo torneo PLO5 | Spot invisible | Consejo fresco en el regreso con la capa ICM encima (`tournament` en el consejo, contexto WTA por defecto) |
| + Hold'em | — | Hereda la capa común: consejo fresco tras check y apuesta (guarda de ruta) |

Rojo→verde medido: sin el arreglo, `test_segundas_acciones`
da 5 fallos + 1 error (todos en el conteo/banderas del spot) y
`test_redisparo` no carga; con el arreglo, 9/9 y 14/14, y la
suite completa 410/410.

## Cambios cruzados

**Ninguno.** No se tocó `cc_ingest.py`, `cc_server.py`,
`panel_core.py`, `panel.html`, llaves, certificado ni datos en
vivo. El servidor en vivo quedó intacto (el Ingeniero estaba
jugando).

## Pendientes declarados (no arreglados aquí, por alcance)

1. La nota `advice_error` cuando `_advice_if_hero_turn` /
   `_advice_for_stream` tragan una excepción de `advice()`:
   propuesta en el análisis, NO implementada. Silencio actual si
   un punto de decisión se pierde por error interno.
2. El arnés de banco del laboratorio (`src/plo6_engine/table.py`
   ~552 y `tournament.py` ~727) construye
   `raises_since_hero_action` con la misma puerta vieja
   (solo bet/raise): los bancos midieron el spot del check con el
   conteo en 0. No se tocó (fuera de la lista de archivos del
   prompt); alinearlo cambia la comparabilidad de los bancos —
   decisión de Nena/Ingeniero.
3. La restauración de snapshot (`restore_hand_state`) no
   reconstruye los sellos de subidas por asiento: tras una foto a
   mitad de mano el conteo usa la base 0 (misma aproximación que
   ya existía para el caso bet/raise).

## Archivos tocados (lista exacta para el chequeo de fusión)

- `app_local/feed_core.py` (pieza A: resolución/barrido de la
  unión; pieza B: un paso de campo en `advice()`)
- `app_local/feed_union.py` (pieza A: timeout, edad de slot)
- `src/plo6_engine/table_session.py` (pieza B: sello y contexto)
- `src/plo6_engine/brain.py` (pieza B: campo, puerta, explicación)
- `tests/test_redisparo.py` (nuevo: multidecisión + unión)
- `tests/test_segundas_acciones.py` (nuevo: secuencias §5)
- `docs/redisparo_analisis.md` (análisis + reconciliación §5)
- `docs/redisparo_consejo.md` (hallazgo de la unión, estado al día)
- `docs/redisparo_reporte.md` (este reporte)
