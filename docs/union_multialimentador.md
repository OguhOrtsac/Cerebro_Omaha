# Unión multialimentador — diseño (NO construido)

**Definido por el Ingeniero, 2026-11-30.** Su arquitectura para
datos reales, en sus palabras reconstruidas: él construye UN
extractor por pantalla/computadora donde está jugando uno de los
nuestros. Cada pantalla solo ve lo de SU jugador — sus cartas y
lo público de la mesa — y NO conoce la información de las demás
pantallas. Cada extractor manda su propio flujo hacia el
programa, y **el programa es el servidor donde vive el cerebro:
él junta los flujos**.

## Cómo se junta (su diseño)

1. **Agrupar por mesa.** Cada flujo trae el ID de la mesa; todos
   los flujos con el mismo ID son la misma mesa, y sus «yo» son
   compañeros entre sí, cada uno en su posición.
2. **Lo público llega duplicado y se VERIFICA.** Las apuestas,
   el board, el botón y los stacks los ve toda la mesa, así que
   cada extractor los manda también: si el asiento 1, el 3 y el
   5 reportan «el asiento 2 subió a 10», los tres reportes deben
   COINCIDIR. La coincidencia es la prueba de que son la misma
   mesa y la misma mano, y de que ninguna lectura está mal. Un
   flujo que discrepa se marca desincronizado y se le pide
   resincronizar (snapshot), como ya hace el contrato.
3. **Lo privado llega una sola vez y se UNE.** Las cartas de
   cada jugador solo las manda su propia pantalla; al unirse, se
   convierten en las `known_cards` de los compañeros para el
   cerebro de cada uno: el consejo de cada asiento se calcula
   con las cartas de los tres ya muertas en el mazo y con los
   compañeros vivos descontados de los rivales desconocidos.

## Lo que cada extractor debe añadir para que la unión sea posible

- **El ID de la mesa**, idéntico en todos los extractores de esa
  mesa (la llave de agrupación).
- **Una referencia COMÚN de asientos.** Si cada pantalla numera
  los asientos desde su propia vista (cada quien se ve a sí
  mismo como «el de abajo»), el servidor no puede unir: hace
  falta un marco compartido. Dos anclas válidas:
  (a) los números de asiento fijos del sitio, si el extractor
  puede leerlos; (b) la **identidad de cada jugador**: su ID de
  la sala (único; agregado suyo, 2026-11-30) y su apodo, visibles
  en todas las pantallas — con ID + stack el servidor ancla cada
  asiento entre flujos aunque cada pantalla numere distinto.
- **La mano alineable**: el nº de mano del sitio si es visible,
  o la secuencia/board que permitan emparejar la misma mano
  entre flujos.

## Estado y relación con el contrato vigente

- El enchufe actual (v2.3, `docs/enchufe.md`) espera **UN**
  alimentador por mesa que ya declara en su snapshot las cartas
  de los compañeros (`known_cards`). La capa de unión de este
  documento — varios flujos «yo» que el servidor agrupa,
  verifica y fusiona — **NO está construida**: es trabajo del
  lado del programa, a construir cuando el Ingeniero lo ordene.
- Nada de este diseño toca la línea de la sala real: los
  extractores son del Ingeniero; el servidor solo recibe,
  verifica, une y aconseja.

## Apéndice — Estado de construcción (2026-11-30, v1 CONSTRUIDA)

**Construida la v1 de la unión**, por orden del Ingeniero («Tipo
empezar a construir todo lo que estás viendo que va a hacer
falta»). Piezas:

- `app_local/feed_union.py` (nuevo): las piezas puras — huella
  canónica de la parte pública de un evento (ignora sesión, seq,
  `source_screen`, el «yo» de cada pantalla y las cartas
  conocidas: eso es identidad del flujo o dato privado, no dato
  público), registro de flujos, votación por dato público y
  alarmas.
- `app_local/feed_core.py` (integración en `FeedHub`): un evento
  con `source_screen` se enruta a la unión; un evento sin ese
  campo sigue el camino de UN alimentador bit a bit como
  siempre (la suite completa lo verifica: sin `source_screen` la
  foto ni siquiera trae bloque «union»).
- `tests/test_feed_union.py` (nuevo, 6 tests): dos pantallas
  fusionan cartas y cada héroe recibe el consejo de SU asiento
  con las cartas del compañero como conocidas; discrepancia
  pública → alarma visible en la foto y versión minoritaria
  fuera; tres pantallas → la mayoría 2 de 3 desempata; una sola
  pantalla se comporta como siempre; la huella pública ignora
  la identidad del flujo.

### Cómo quedó, en corto

- **Identidad del flujo:** `session` + `source_screen`. Cada
  flujo lleva SU `seq` (duplicado idempotente y fuera de orden
  se juzgan por flujo, sin tocar a los demás) y abre con su
  propio `snapshot` con `seq = 1`, como manda el contrato.
- **Sesión canónica:** la unión habla con el receptor de
  siempre por UNA sesión (la de la primera pantalla) y le pasa
  cada dato ya depurado UNA sola vez. El grabador de manos
  reales observa el evento canónico aplicado, no los reportes
  duplicados.
- **Snapshot canónico:** el «yo» de la primera pantalla es el
  «yo» de la mesa; los demás héroes de pantalla entran como
  «compañero»; un «yo» ajeno declarado en un snapshot se
  degrada a compañero. Las `known_cards` del snapshot canónico
  son la FUSIÓN de las cartas privadas de todas las pantallas.
- **Verificación en cruz:** cada dato público de la mano se
  identifica por su orden dentro de la mano (el enésimo
  `hand_start`/`board`/`action`/`hand_end` que reporta cada
  flujo para el mismo `hand_id`) y se vota por huella. La foto
  del enchufe trae el bloque `feed.union` con los flujos, las
  cartas fusionadas, las votaciones y las ALARMAS
  (`dato_publico_discrepa`, `snapshot_publico_discrepa`).
- **Consejo por asiento:** `FeedHub.advice(table_id,
  hero_seat=…)` calcula el consejo para el asiento pedido con
  sus cartas y con TODOS los demás asientos del equipo con
  cartas conocidas como compañeros (la misma inyección de
  cartas muertas del consejo en equipo). El ack de cada evento
  de la unión trae el consejo del héroe de LA pantalla que lo
  mandó, cuando es su turno. Sin `hero_seat`, `advice()` es el
  de siempre.

### Decisiones donde el diseño dejaba huecos

1. **Héroe primario = el «yo» de la primera pantalla.** La mesa
   del programa exige exactamente un «yo»; hacía falta elegir
   cuál de los «yo» de pantalla lo es. El consejo no se
   empobrece: se calcula por asiento para cada pantalla.
2. **Dos pantallas sin mayoría posible:** se aplica la PRIMERA
   versión recibida de un dato público y la discrepancia queda
   como alarma (la segunda versión no se aplica). Es la regla
   fijada en el encargo de construcción.
3. **Tres o más pantallas: el dato espera a la mayoría.** No se
   aplica hasta que DOS flujos coinciden (el ack del voto en
   espera responde `union_pending: true`, `applied: false`).
   Si TODOS los flujos registrados votan y ninguna versión
   llega a dos, se aplica la primera recibida y las demás
   quedan como alarma — nadie se queda esperando un desempate
   imposible.
4. **El snapshot no vota por orden: se contrasta por huella.**
   Si su parte pública coincide con la aplicada, se reaplica
   solo cuando no rebobina la mano (nada entró desde el último
   snapshot, o no hay mano en curso); si no, solo se fusionan
   sus cartas privadas. Si su parte pública DISCREPA, no se
   aplica (alarma `snapshot_publico_discrepa`), pero las cartas
   privadas de su héroe SÍ se fusionan: son su verdad privada
   y la única fuente que las tiene. Excepción (v2.13, mesas
   dinámicas): si el snapshot SOLO AÑADE asientos — mismo
   descriptor, mismo elenco con los mismos nombres, solo
   asientos nuevos — es un cambio de elenco, no una mala
   lectura: SE APLICA y la mesa crece (los stacks y la mano no
   se comparan: cambian durante el juego). Si llega en medio
   de una mano, espera al próximo snapshot entre manos
   (`roster_growth_pending`). Simétrico (2026-12-03, rama
   standup-media-mano, vivo mano #554): si el snapshot SOLO
   QUITA asientos — mismo descriptor, cada asiento del snapshot
   nuevo estaba en el aplicado con el mismo nombre — también es
   un cambio de elenco: SE APLICA y la mesa encoge (el que se
   levantó en media mano ya no sale en la mano siguiente); en
   medio de una mano espera igual (`roster_shrink_pending`).
5. **Un reporte discrepante o en espera SÍ consume el `seq` de
   su flujo** (el flujo reportó; su siguiente dato es el
   siguiente), pero NO consume nada en la sesión canónica.

### Qué NO cubre la v1

- **Reparación de una versión aplicada que la mayoría tardía
  contradice:** con 2 flujos manda la primera (decisión 2) y
  con 3+ el dato espera a la mayoría (decisión 3), así que el
  caso no debería darse; pero si una mayoría 2 de 3 se formara
  DESPUÉS de aplicado un dato (p. ej. un cuarto flujo tardío),
  la v1 lo deja como alarma — no rebobina la sesión. La vía de
  reparación sigue siendo el `snapshot`, como en todo el
  contrato.
- **Flujos que se unen a media mano sin snapshot con mano:** un
  flujo nuevo solo abre con snapshot; si su snapshot no trae la
  mano en curso, sus reportes públicos no se alinean por orden
  con los de los demás (la identidad del dato es el ordinal
  dentro de la mano) y pueden votar en casillas equivocadas.
  La disciplina pedida al emisor es la del contrato: abrir (y
  reabrir) con el snapshot completo, mano incluida.
- **Ancla de asientos por identidad de jugador:** la v1 usa la
  numeración común de asientos de la sala (la referencia que el
  diseño marca como principal). El ancla alternativa por
  `player_id` + stack (para pantallas que numeren distinto) no
  está construida: los `player_id` ya se capturan en los
  snapshots (v2.5), pero la unión aún no re-mapea asientos con
  ellos.
- **Consejo por asiento vía HTTP:** el servidor no cambió; el
  `GET /api/feed/advice` sigue dando el consejo del «yo» de la
  mesa. El consejo por pantalla viaja en el ack de cada evento
  de esa pantalla (y está disponible en `FeedHub.advice(...,
  hero_seat=…)` para quien lo integre).
- **Modo «prueba»:** el alimentador sintético no trae
  `source_screen` y no pasa por la unión; la unión es solo para
  la fuente «externa», como el diseño manda.
