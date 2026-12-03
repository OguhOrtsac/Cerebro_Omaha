# Re-disparo del consejo en vivo en la misma calle — hallazgo y plan

**Frente ordenado por el Ingeniero (2026-12-03 13:41). Estado:
CONSTRUIDO Y VERIFICADO en la rama `redisparo-consejo` (suite
410/410); el reporte completo, con la segunda pieza de la rama
(la segunda acción tras el check como caso del cerebro) y la
división frente a `fold-y-resnapshot`, va en
`docs/redisparo_reporte.md`.**
Base: `main` en `ee293d0` (el `git fetch` no llegó al remoto en esta
sesión — egress restringido durante la preparación; se re-chequea el
`main` del Ingeniero antes de cualquier subida, como manda su protocolo).

## El síntoma (vivo, reportado por el Ingeniero 2026-12-03 13:26)

Empieza la mano, el cerebro aconseja CHECK, él da check, un rival
sube detrás y el cerebro ya no dice nada — ni call, ni fold, ni raise.
«Eso nunca lo hicimos ni siquiera en las pruebas».

## Lo que NO es (verificado por ejecución, no de memoria)

1. **El cerebro sabe juzgar el spot.** En los bancos locales la mesa
   de pruebas (`table.py`, bucle de ronda) vuelve a preguntarle al
   héroe en cada escalón de la calle; miles de manos pasaron por ahí.
2. **La capa común del feed, con eventos del contrato, SÍ re-dispara.**
   Reproducción `/tmp/repro_redisparo.py` (PLO5, un solo alimentador):
   flop, consejo CHECK (eq 0.35) → check del héroe → subida del rival
   a 3.0 → consejo FOLD disponible (eq 0.277) → pago → subida a 9.0 →
   consejo CALL 6.0 disponible (eq 0.39). La escalera completa funciona.
3. **La ruta en vivo completa, con UN solo alimentador, TAMBIÉN.**
   Reproducción `/tmp/repro_fullpath.py` (CSPacket → traductor CC →
   unión → feed → SCAction, fixture `mano_plo5_legal`): tras la
   apuesta del rival en el flop, el consejo FOLD llega a la APK como
   SCAction. Traductor y puente no rompen ese camino.

## El eslabón roto: la votación de la unión con 3+ pantallas

Reproducción `/tmp/repro_union.py` (3 pantallas A/B/C en la misma
mesa, PLO5):

- **E1 (control, las tres reportan todo):** el consejo re-dispara tras
  cada subida. Bien.
- **E2 (A reporta todo; B y C se quedan mudas tras el check del
  héroe en el flop):** la subida del rival queda `union_pending`
  PARA SIEMPRE. El turno canónico se congela en el asiento del
  apostador (4) y el consejo es `None` en todos los eventos
  siguientes. **Es el síntoma vivo, reproducido exacto.**

**Causa en código** (`feed_core._union_public`, `feed_union`):

- Con 3+ flujos, un dato público no se aplica hasta tener mayoría
  (2 votos). El único escape es que TODOS los flujos voten
  (`total_voters >= n_streams` → se aplica la primera recibida).
- No hay timeout ni resolución por avance: si dos pantallas se quedan
  mudas (emulador con lag, traductor atascado, red), el slot espera
  eternamente. Y como la mesa en la sala espera al héroe — que no
  actúa sin consejo — tampoco llegan eventos posteriores que lo
  destraben: punto muerto.
- Las pruebas nunca lo vieron porque siempre fueron de un solo
  alimentador, o con todas las pantallas en sincronía.

## La construcción (capa común del feed; vale para TODAS las variantes)

La votación es agnóstica a la variante (vota huellas de eventos, no
lógica de juego), así que el arreglo cubre PLO5, PLO6, PLO6 doble
board, torneo (ICM encima donde aplica) y Hold'em por herencia.

1. **Resolución por avance** (en `_union_public`): al llegar un voto
   para el slot S, resolver antes los slots pendientes anteriores
   (mayoría si la hay; si no, primera recibida, con alarmas a las
   versiones perdedoras — el mismo escape que ya existe para
   `total_voters >= n_streams`). Un flujo que ya avanzó al slot S no
   va a votar el S−1: su voto ya no puede llegar.
2. **Barrido de slots vencidos** (en `FeedHub`, método público
   `resolver_slots_vencidos`): un slot pendiente con ≥1 voto y edad
   mayor que `UNION_PENDING_TIMEOUT_S` (5 s) se resuelve igual
   (mayoría o primera recibida). El barrido corre en cada lectura de
   consejo/estado (`advice()`, `_advice_for_stream()`) y en cada
   evento de unión.
3. **Hilo barredor perezoso** (en `FeedHub`, demonio, con weakref):
   cada 1 s barre los slots vencidos aunque no llegue ningún evento
   ni nadie pregunte — es lo que desatasca el caso automático, donde
   el héroe no actúa sin consejo y la sala no manda nada más.
4. **Sin tocar:** el cerebro y sus defaults, el puente CC
   (`cc_server.py`), la APK, las llaves, el certificado, los datos
   de la caja, ni la ingesta CC (`cc_ingest.py`, de Nena) — el
   traductor sigue emitiendo igual; lo que cambia es que la unión
   ya no deja morir la mano por una pantalla muda.

## Pruebas (criterio de aceptación)

- Suite del repo en verde (la forma del reporte: `python -m unittest
  discover -s tests`).
- Familia nueva `tests/test_redisparo.py`: secuencia multi-decisión
  por variante (PLO5, PLO6, PLO6 doble board, torneo, Hold'em por
  herencia): check → subida → consejo; pago → subida → consejo;
  E2 de unión (pantalla muda → consejo tras el timeout/avance);
  E1 sin regresión (mayoría y alarmas de discrepancia intactas);
  voto tardío tras resolución → alarma, no reaplicación.
- Nada de push, nada de despliegue, nada de tocar la caja. Entrega:
  rama `redisparo-consejo` + este doc. La subida sigue el protocolo
  del Ingeniero (él confirma el estado del despliegue; yo re-chequeo
  su `main`; solo entonces se sube).
