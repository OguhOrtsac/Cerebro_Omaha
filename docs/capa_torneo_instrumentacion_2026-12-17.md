# Instrumentación de la capa de equipo en TORNEO PLO5 (2026-12-17)

Encargo (del diagnóstico de fugas, candidata 4): en el banco de
equipo PLO5 TORNEO (cribado 224/224, serie 5,000,000) la capa de
equipo parecía prácticamente inerte — 6 cambios de acción en
1,123,522 decisiones con socio — y había que averiguar en qué
eslabón se corta la cadena vista → consejo → yield → cambio.
**Solo instrumentación y explicación: no se diseñó ningún banco
de corrección, no se implementó nada, no se tocó la validación
de torneo en curso ni ningún run.**

## 1. Método

- Embudo del banco completo: agregado por ejecución de los
  `summary.coord_totals` de los 224 JSON principales guardados
  en `benchmarks/equipo_torneo_runs/`.
- Detalle por decisión (lo que los sidecars NO registran):
  re-corrida instrumentada de 4 bloques guardados con sus
  semillas exactas (sims 60 / coord 200), con un asiento que
  replica la lógica de `run_equipo_torneo_bench.TeamTournamentSeat`
  y añade contadores por puerta, por categoría de consejo y por
  acción base, más una **sombra de visión** (la misma decisión
  sin inyección de compañeros, como el conteo en sombra del
  banco de cash). Script:
  `benchmarks/instr_capa_torneo_2026-12-17.py`; salidas:
  `benchmarks/instr_capa_torneo_2026-12-17.json` (muestra de
  embudo: AGRESIVO×3 f0 b0 + C2_SUELTO×3 f1 b0) y
  `benchmarks/instr_capa_torneo_yields_2026-12-17.json` (muestra
  de yields: los dos bloques guardados con más yields,
  AGRESIVO+AGRESIVO+C2_BASE f3 b0 y AGRESIVO+AGRESIVO+C2_SUELTO
  f3 b0, 7 yields cada uno).
- **Fidelidad de la réplica: verificada bit a bit.** En los 4
  bloques, los 7 totales de coordinación instrumentados
  (decisiones, con socio, vistas, consejos, yields, cambios,
  ajustes) coinciden AL ENTERO con los guardados, y los `rows`
  (ROI por SNG) coinciden exactamente. La sombra no contamina
  la partida (la semilla de decisión se captura una sola vez:
  `decision_seed()` consume un ordinal con estado).

## 2. El embudo completo

Banco completo (224 bloques, datos guardados):

| Eslabón | n | % del anterior |
|---|---:|---:|
| Decisiones héroe | 1,346,319 | — |
| Con socio en la mano (visión inyectada) | 1,123,522 | 83.45% |
| Vistas de coordinación (`coord_views`) | 169,866 | 15.12% |
| Con algún consejo (`coord_advice`) | 8,753 | 5.15% |
| Yields al héroe que decide | 183 | 2.09% de consejos; 0.108% de vistas |
| Cambios de acción (`coord_changed`) | **6** | 3.28% de yields |

Descomposición de las puertas (muestra de embudo, 11,904
decisiones; `_coordinate` se invoca tras CADA decisión):

| Puerta | n | % de decisiones |
|---|---:|---:|
| Corte por calle: preflop (sin board) | 5,802 | 48.7% |
| Corte por equipo activo: héroe solo activo del trío | 2,975 | 25.0% |
| Corte por rivales: sin rival vivo (equipo «solo») | 1,381 | 11.6% |
| **Vista** | **1,746** | **14.7%** |

Es decir: de las decisiones postflop, solo el 28.6% llega a
vista. El corte por equipo activo es siempre con exactamente
1 activo (el propio héroe): en cuanto un compañero foldea — y
en SNG de stacks cortos los compañeros foldean preflop la
mayoría de las manos — ya no hay spot que coordinar. El corte
por rivales son spots «solos» (quedan solo compañeros en la
mano): coordinar ahí no tiene objeto contra el campo y la
puerta es correcta por diseño. Contexto: en el 23.5% de las
decisiones con socio, NINGÚN socio está activo (visión = solo
cartas muertas).

Dentro de la vista (muestras combinadas, 3,931 vistas):

| Foto del spot | n | % de vistas |
|---|---:|---:|
| Ningún héroe activo con tercia | 3,041 | 77.4% |
| Exactamente 1 héroe con tercia | 842 | 21.4% |
| **2 héroes con tercia** | **48** | **1.22%** |

De las 48 vistas con dos tercias: 24 (50.0%) son del MISMO
rango (trips del board compartido: no hay «tercia menor», la
regla no aplica), en 14 (29.2%) el héroe que decide es el que
debe ceder (YIELD) y en 10 (20.8%) es el que debe continuar.
Nunca apareció en las muestras la configuración «la tercia
mayor trae el proyecto» (la otra rama sin consejo medido).

Composición del consejo (3,931 vistas; 249 con algún consejo,
6.3% — banco: 5.15%): TODOS los consejos que no son YIELD son
**CONTINUE**. Para el héroe que decide: 106 CONTINUE por
BLOQUEO_COLOR, 10 CONTINUE por COLISION_TERCIAS (es la tercia
que sigue) y 14 YIELD, todos por COLISION_TERCIAS (ninguno por
TERCIA_SECA_VS_PROYECTO en las muestras). En 119 de las 249
vistas con consejo, el consejo era solo para un compañero que
no decidía. Un CONTINUE, por construcción, nunca cambia una
acción: solo ratifica. El único consejo que puede cambiar algo
es YIELD.

El último eslabón (muestra de yields, 14 yields validados):

| Acción base al llegar el YIELD | n | Resultado |
|---|---:|---|
| CHECK sin apuesta enfrente (to_call = 0) | 11 | sin cambio |
| FOLD (el cerebro ya foldeaba) | 2 | sin cambio |
| CALL | 1 | **cambiado a FOLD** |

11 de 14 yields caen sobre un CHECK gratis: el héroe no está
arriesgando nada en ESA decisión, y el código de conversión —
deliberadamente — solo convierte CALL/RAISE o un CHECK con
apuesta enfrente. El YIELD no deja ninguna marca para la
siguiente decisión de la mano: si después le apuestan, la
coordinación se reevalúa desde cero (y para entonces la foto
puede ya no ser de dos tercias). Solo 1 de 14 yields traía un
ajuste ICM en la decisión base: el ICM no es lo que bloquea la
conversión.

Excepciones tragadas por el `try/except` de `_coordinate`
(`analyze_team`/`advise_team_spot`): **0 en 3,931 vistas
instrumentadas**. La ruta de equity/consejo llega y evalúa en
todas las calles (vistas en muestra: flop 861, turn 544, river
341) y también enfrentando apuesta (343 de 1,746 vistas con
to_call > 0).

## 3. Causas candidatas, una por una

**(a) Los spots de colisión reales son objetivamente raros —
CONFIRMADA, es la causa principal del eslabón consejo→yield.**
El YIELD exige dos héroes activos con tercia a la vez, de
rangos distintos y con la configuración de proyectos medida:
1.22% de las vistas cumplen siquiera «dos tercias», y la mitad
de esas son trips del board (mismo rango, sin cesión posible).
Con stacks cortos de SNG el embudo previo ya dejó fuera el
85% de las decisiones (preflop, compañero foldeado, o sin
rival). 183 yields en 169,866 vistas (0.108%) es lo que esa
combinatoria produce; no hay umbral escondido perdiendo spots.

**(b) Umbrales de `advise_team_spot`/`analyze_team` que casi
nunca se cumplen en contexto de torneo (equity/ICM) —
REFUTADA en su forma literal.** `advise_team_spot` no tiene
ningún umbral de equity ni de ICM: las `adjusted_equities`
solo se validan por longitud y se devuelven como eco en el
dict de salida; la recomendación es puramente clasificatoria
(categoría de la mano, rango de la tercia, banderas de
proyecto de `classify_hand`). `analyze_team` solo aporta las
equities que nadie compara contra nada. Y el ICM de
`decide_tournament` tampoco explica el último eslabón
(1/14 yields con ajuste ICM; las no-conversiones son checks
gratis y folds ya decididos).

**(c) El wrapper de equity o la inyección no llega a alguna
ruta — REFUTADA para la visión; matizada para la
coordinación.** La visión SÍ llega y actúa (ver §4: cambia la
acción en ~25% de las decisiones con socio, medido en sombra
con la réplica validada). La coordinación evalúa en flop,
turn y river y enfrentando apuestas. Lo único estructural:
un héroe all-in no decide, así que no hay decisión que
coordinar (no es un defecto: no existe acción que cambiar),
y en spots «solos» sin rival la puerta corta por diseño.

**(d) La coordinación evalúa pero su consejo coincide casi
siempre con la acción base — CONFIRMADA, es la causa
principal del eslabón yield→cambio, con una precisión:** no
es que «coincida» en abstracto; es que el YIELD llega
típicamente cuando el héroe decide SIN apuesta enfrente
(11/14 checks gratis) — el spot de colisión se detecta en la
primera acción postflop del héroe, antes de que haya nada que
pagar — y la conversión no actúa sobre checks gratis ni deja
estado para decisiones posteriores de la misma mano. Otros
2/14 ya eran FOLD del cerebro base. Solo 1/14 era un CALL
convertible (y se convirtió). Banco: 6/183 = 3.28% de
conversión, coherente con esa foto.

## 4. Contraste con cash: la brecha es de métrica y de capa, no de inercia

El 23.07% de cash y el «6 cambios» de torneo **no miden lo
mismo**:

- En cash, el banco cuenta con SOMBRA: cada decisión del héroe
  se calcula también sin equipo y se compara. El 23.07%
  (154,072 de 667,745) es el efecto de **toda** la capa de
  equipo sobre la decisión base: visión (socio activo como
  mano conocida y un rival menos; socio foldeado como cartas
  muertas) más las reglas internas del cerebro en modo lista
  (protecciones, techos, ESCALADA). La mesa cash del banco ni
  siquiera llama a `advise_team_spot`: el consejo de colisiones
  no forma parte de ese 23.07%.
- En torneo, `coord_changed` cuenta SOLO las conversiones
  YIELD del consejo de colisiones aplicado tras la decisión.
  La visión en torneo nunca se contó… hasta esta
  instrumentación: **en sombra, la visión cambia la acción en
  el 25.2% de las decisiones con socio** (5,114 de 20,298 en
  las muestras combinadas; +3.1% adicionales cambian solo el
  monto). Como fracción de TODAS las decisiones: 20.4% de
  cambios de acción — el mismo orden que el 23.07% de cash.

Diferencias estructurales reales que sí existen: (1) en cash
los stacks son profundos y persistentes — hay 3 socios activos
postflop mucho más a menudo; en SNG, la puerta de «≥2 activos
del equipo» corta el 25.0% de todas las decisiones y la de
preflop otro 48.7%; (2) torneo añade la capa ICM/empuje/
desesperación a la decisión base (5,267 ajustes en el banco),
que mueve decisiones por su cuenta pero no interactúa con el
consejo; (3) el número de socios activos por decisión con
socio en torneo: 0 activos en 23.5%, 1 en ~56%, 2 en ~20%
(muestra de embudo) — la coordinación necesita 2 socios
VIVOS en la misma mano postflop, y eso en SNG es la excepción.

**Conclusión del contraste: la capa de equipo en torneo NO
está inerte. Su mitad de visión actúa tanto como en cash. Lo
inerte es solo el añadido de coordinación por consejo
(`advise_team_spot`), que es una capa distinta, mucho más
estrecha, y que en cash directamente no se usa en el banco.**

## 5. Causa raíz y qué tendría que cambiar (sin implementarlo)

**Causa raíz (evidencia arriba): es DISEÑO + combinatoria, no
un bug.** No se encontró ningún defecto de código: la réplica
instrumentada reproduce los bloques al entero, las excepciones
de la ruta son 0, la inyección llega a todas las calles y la
visión actúa. La cadena se corta en tres sitios, todos por
diseño declarado:

1. **Alcance del consejo:** `advise_team_spot` codifica SOLO
   los patrones que el estudio de colisiones midió (flop,
   PLO5): dos tercias con configuración concreta, y bloqueo de
   color (que solo emite CONTINUE). Todo lo demás es NO_ADVICE
   por principio («el estudio no lo resolvió; no se rellena a
   juicio»). Un patrón así ocurre en ~0.1% de las vistas.
2. **Momento del YIELD:** el consejo se evalúa decisión a
   decisión, sin memoria dentro de la mano; el spot se detecta
   típicamente en un check gratis, donde no hay nada que
   convertir, y no queda ninguna marca que valga para cuando
   llegue la apuesta.
3. **Métrica:** el banco de torneo solo contó el añadido
   (conversiones YIELD); la visión — el grueso del efecto de
   equipo, ~25% de decisiones con socio — quedó fuera del
   conteo, y por eso la capa «parecía» inerte.

Qué tendría que cambiar para que la coordinación actúe
(declarado, NO implementado ni diseñado como banco):

- Que el YIELD deje estado dentro de la mano (una marca de
  «cedido» que convierta un CALL/RAISE posterior del mismo
  héroe en esa mano), o que el consejo se evalúe también —
  y sobre todo — en las decisiones con apuesta enfrente del
  spot ya detectado.
- Ampliar los patrones con consejo más allá de las dos
  colisiones de tercias exigiría medir primero esos patrones
  (un estudio de colisiones nuevo); sin medición, el propio
  diseño de `team_policy` prohíbe rellenar a juicio.
- Que el conteo del banco incluya la sombra de visión, como
  en cash, para que «la capa actúa» se mida sobre la capa
  completa y no solo sobre el añadido.

## 6. Lo que NO se hizo

No se corrigió nada, no se registró anomalía (no hay defecto
de código que registrar: la causa es de diseño y
combinatoria, con la evidencia de §§2–4), no se diseñó banco
de corrección, no se tocó la validación de torneo en curso ni
ningún archivo de los runs (las re-corridas escribieron solo
los dos JSON de instrumentación en `benchmarks/`).
