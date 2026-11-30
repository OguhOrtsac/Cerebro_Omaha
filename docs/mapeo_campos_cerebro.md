# Mapeo de campos: tus mensajes → el cerebro

**Pregunta del Ingeniero (2026-11-30):** qué campos exactos de los
mensajes/modelos de su lado hay que mandar hacia el motor (el
cerebro) para funcionar con datos reales.

**Respuesta corta:** el cerebro NO lee mensajes. Lee un único
objeto de estado (`DecisionState`, `src/plo6_engine/brain.py`) que
el receptor del enchufe RECONSTRUYE desde tus eventos
(`app_local/feed_core.py`, función `advice`). Tu lado solo tiene
que mandar los 6 eventos del contrato (`docs/enchufe.md`, v2.3)
con los campos de siempre; este documento mapea cada campo que el
cerebro consume contra el dato tuyo del que sale.

## 1. Lo que el cerebro consume (DecisionState) y de dónde sale

| Campo del cerebro | Qué es | Sale de (tus mensajes) |
|---|---|---|
| `hand` | Cartas del héroe (5 en PLO5, 6 en PLO6) | `hero_cards.cards` (o `snapshot.hand.known_cards` del asiento «yo») |
| `boards` | Board(s): lista plana, o par de listas en doble board | Eventos `board` acumulados (`cards` nuevas por calle; en DB, `boards: [[…],[…]]`), o `snapshot.hand.board` / `hand.boards` |
| `num_opponents` | Rivales VIVOS (no foldeados) en la mano | Derivado: `snapshot.seats` ocupados menos el héroe, menos los que foldearon según la secuencia de `action` |
| `pot` | Bote total antes de la acción del héroe (incluye lo apostado en la calle en curso) | Derivado: suma de TODOS los `amount` de `post`/`call`/`bet`/`raise` de la mano (+ `snapshot.hand.pot_carried` si resincronizas) |
| `to_call` | Lo que le falta al héroe por igualar | Derivado: apuesta vigente de la calle (sale de los `amount` de `bet`/`raise`, que son TOTAL de calle) menos lo que el héroe ya puso en la calle |
| `hero_stack` | Stack vivo del héroe en este instante | `snapshot.seats[].stack` del «yo» menos todo lo que el héroe ha puesto desde el snapshot |
| `hero_committed` | Lo que el héroe lleva puesto en ESTA calle | Derivado de sus `action` de la calle |
| `last_raise_size` | Tamaño del último incremento de subida de la calle (para el min-raise legal) | Derivado de la secuencia de `bet`/`raise`; en snapshot: `hand.last_raise_size` |
| `big_blind` | Ciega grande en fichas (referencia de tamaños) | Descriptor del `snapshot`: `bb` (alias v1: `big_blind`) |
| `position` | Posición del héroe (BTN, SB, BB, …) | Derivado: `hand_start.button` (o `snapshot.hand.button`) + orden de asientos ocupados |
| `raises_faced_street` | Nº de subidas que ya hubo en ESTA calle | Derivado de la secuencia ordenada de `action` (las ciegas `post` NO cuentan como subida) |
| `raises_faced_hand` | El mismo conteo en toda la mano | Ídem, acumulado |
| `hero_last_action` | Última acción del héroe en esta calle | Derivado de sus `action` de la calle |
| `raises_since_hero_action` | Subidas posteriores a la última acción del héroe (detecta si le volvió resubida) | Derivado de la secuencia |
| `still_to_act` | Jugadores que aún no actúan en la calle y van detrás del héroe | Derivado: turno actual + asientos vivos que no han actuado |
| `total_invested_pct` | Fracción del stack inicial de la mano que el héroe ya metió al bote | Derivado: total aportado en la mano ÷ stack al inicio de la mano |
| `partner_hands` | Manos de los compañeros (0–2) si se conocen | `snapshot.hand.known_cards` de los asientos `kind: "compañero"` |
| `partner_actives` | Si cada compañero sigue vivo en la mano | Derivado: `folded` de cada compañero según la secuencia |

La marcha del asiento del héroe (BASE_C1/SUELTO/…) NO viaja en
tus mensajes: la pone el selector del programa según el asiento.

## 2. Lo que eso exige de tus mensajes (el material crudo)

Sin estos datos exactos, los campos de arriba no se pueden
reconstruir; con ellos, sobra todo lo demás:

1. **Descriptor** en cada `snapshot`: `variant`, `boards`,
   `format`, `sb`, `bb` (fichas, sin pesos).
2. **Elenco** en el `snapshot`: `seats[]` con `seat`, `kind`
   (`yo`/`compañero`/`rival`), `stack`, y la identidad de cada
   jugador: `player_id` (el ID de la sala) y `name` (el apodo).
   El cerebro no lee la identidad, pero la base de rivales sí:
   **el ID es la identidad** (único, no cambia); el apodo es un
   atributo (puede cambiar o repetirse). Agregado suyo,
   2026-11-30.
3. **`hand_start`** con `hand_id` y `button`.
4. **`hero_cards`** ANTES de la primera acción del héroe (un
   posteo de ciega también cuenta como su acción).
5. **TODA acción, en el orden de la mesa, una por turno** —
   posteos de ciegas incluidos — con la convención de `amount`
   del contrato: `call` = lo que AÑADE; `bet`/`raise` = TOTAL
   de la calle; `post` = lo que pone; `fold`/`check` sin monto.
   La memoria de la mano del cerebro (conteo de subidas, última
   acción del héroe, % invertido) se deriva de esta secuencia:
   si falta una acción, esa memoria queda mal aunque las cartas
   y el bote cuadren.
6. **`board`** con SOLO las cartas nuevas de la calle (en DB,
   las dos listas en `boards`).
7. **`hand_end`** con `winners` (los stacks resultantes
   persisten para la mano siguiente).

Formato de cartas: dos caracteres, rango (`2`–`9`,`T`,`J`,`Q`,
`K`,`A`) + palo (`s`/`h`/`d`/`c`). Montos: fichas de la mesa,
decimales; en la frontera NO se convierte a ciegas.

## 3. Lo que NO necesito

- Dinero/pesos, precio por ficha, moneda: nada.
- Las cartas de los rivales: por diseño son desconocidas; el
  cerebro simula contra rangos. (Las de los COMPAÑEROS sí, si
  las comparten: van en `known_cards` y mejoran la equity —
  quedan muertas en el mazo y descuentan rivales desconocidos.)
- Nombres de jugadores, `hand_number`, marcas de tiempo: no
  los lee el cerebro.
- Historial de manos anteriores: cada mano se decide con la
  mano en curso. (El registro de manos reales para análisis
  posterior sí guarda la mano completa, pero eso es la base de
  manos, no el consejo en vivo.)

## 4. Atajo válido: alimentar SOLO con snapshots

Si tu lado no puede emitir la secuencia de eventos, puedes
mandar un `snapshot` completo (sección 5.2 del contrato) cada
vez que cambie algo: trae elenco, mano, boards, `known_cards`,
`pot_carried`, `current_bet`, `last_raise_size`, `turn_seat` y
`seats_state` (stack vivo, `street_bet`, `hand_bet`, `folded`
por asiento) — con eso el consejo sale igual de exacto en
cartas, bote y stacks. **Lo único que se pierde** es la memoria
de la secuencia: los conteos de subidas (`raises_faced_*`,
`raises_since_hero_action`, `hero_last_action`) arrancan de
cero en cada snapshot, y con ellos la lectura de «le volvió
resubida». Para consejo completo, manda los eventos; para
consejo correcto en lo esencial, el snapshot basta.

## 5. Datos lentos: estadísticas del jugador y estado del asiento

**Agregado por el Ingeniero, 2026-11-30.** No son datos de la
mano en curso: cambian despacio y viajan cuando la pantalla los
muestra (p. ej. al abrir el perfil de un jugador), no por evento.

**Por JUGADOR (se anclan al apodo, no al asiento: el jugador
cambia de mesa y sus estadísticas viajan con él):**

| Dato | Para qué lo usa el sistema |
|---|---|
| `vpip` (% de manos que juega voluntariamente) | Eje suelto↔roca de la lectura de rivales (ROCA/SELECTIVO/SUELTO/MUY_SUELTO) |
| `pfr` o % de subidas, si la sala lo muestra | Eje agresivo↔pasivo (PAGADOR/AGRESIVO/PASIVO) |
| Nº de manos que respalda la estadística | El peso del dato: un VPIP sobre 15 manos es ruido; sobre 2,000 es un retrato. Sin denominador, la estadística no se fía. |
| Las situacionales que la sala muestre: fold a 3-bet, c-bet, fold a c-bet, % de 3-bet… (agregado suyo, 2026-11-30) | Materia prima de la base de rivales para mejoras FUTURAS medidas (p. ej. fold a 3-bet alimenta cuánto apretar preflop contra ese rival; su c-bet, cómo jugarle el flop). Hoy el cerebro no consume ninguna: se adoptan solo si algún día miden mejor en bancos, como todo en el sistema |
| **Regla de captura de estadísticas** | El extractor las manda TAL CUAL las muestra la sala, con la etiqueta de la sala y su denominador si lo enseña — sin interpretar ni renombrar: cada sala define sus estadísticas a su manera y el mapeo se hace de mi lado. No se inventan las que la sala no enseñe |

Destino: la base de rivales del programa (`opponents.py`,
SQLite), que ya guarda perfiles por jugador sobre esos dos
ejes. **Estado honesto:** el consejo en vivo del enchufe aún no
consume el tipo de rival como entrada directa del cerebro; ese
cableado es parte de la capa nueva. El dato se captura desde el
primer día porque es el que tarda sesiones en construirse a
mano.

**Por ASIENTO (estado, cambia en el momento):**

| Dato | Para qué |
|---|---|
| Conectado / desconectado | Un asiento desconectado no actúa: no se le espera turno ni cuenta igual como rival vivo |
| Sentado fuera (sitting out) / se levantó | El asiento no recibe cartas ni postea: fuera del elenco de la mano |
| All-in ya lo cubre la secuencia de acciones (sección 2) | — |

## 6. Historial de manos y perfiles propios

**Agregado por el Ingeniero, 2026-11-30.** Además de las
estadísticas que la sala muestra (sección 5), el sistema guarda
**todas las manos que entran por el enchufe** en la base de
manos reales (ya construida: `data/manos_reales.sqlite`,
grabadora sobre el feed v2.3). De ese historial salen perfiles
PROPIOS por jugador (clave: `player_id` de la sala):

- Las estadísticas de la sala son el retrato instantáneo, con
  las definiciones de la sala.
- El perfil propio tarda sesiones en construirse, pero usa
  NUESTRAS definiciones e incluye lo que la sala nunca muestra:
  cómo jugó contra nosotros, qué enseñó en los showdowns, en
  qué spots repite línea.

Los dos se complementan; ninguno sustituye al otro.

**La «versión más alta» del cerebro** que el Ingeniero plantea
— leer a ESTE rival desde SU historial en vez de contra rangos
de población — es la dirección (la misma lección que dejó Mata
Ases v3: equity condicionada al rival real, no contra manos al
azar). Entrará por pasos medidos, como todo. Su prerrequisito
es este: **capturar IDs y manos desde el primer día**, porque
el historial no se puede reconstruir después.

**De dónde salen las manos para el extractor (su lado):** la
propia sala guarda historial/repeticiones de manos (los enlaces
de replay que el Ingeniero ha compartido salen de ahí). Leer de
esas pantallas estáticas es mucho más fiable que leer la mesa
en vivo, y todo lo que ahí se enseñe — cartas de showdown
incluidas — sale con las etiquetas de la sala, como manda la
regla de captura de la sección 5.
