# Re-análisis de fugas sobre las ligas — 2026-12-14

**VERSIÓN CORREGIDA (2026-12-15).** La versión original de este
documento calculó todos sus cortes por modelo con la atribución de
asientos equivocada. La §0 asienta la corrección completa: qué
estaba mal, cómo se detectó, el método correcto y qué cambió. Las
cifras de la versión original quedan constadas en el Apéndice A
(antes vs después); no se borra su rastro.

**Orden:** el Ingeniero Hugo Ortsac («sigue trabajando, reanalizando
todo y viendo qué más podemos corregir y mejorar», 2026-12-14
23:30 CST).
**Mandato:** solo análisis y propuestas sobre los datos de las
ligas. Sin bancos lanzados, sin tocar código de políticas, sin
adoptar nada.
**Metodología:** la de `plo6-engine/docs/auditoria_fugas_2026-12-13.md`
(patrones de costo por modelo, n, neto, z), aplicada a la muestra
fresca de las ligas en vez de las 939 manos reales viejas.

## 0. CORRECCIÓN — atribución de asientos (2026-12-15)

**Qué estaba mal.** La liga rotó los modelos por sesión: el
modelo del asiento s en la sesión k es `entrants[(s − k) % 6]`
(`run_liga_cash.py`), y cada archivo de sesión lo trae grabado en
`models_by_seat` (con `per_model[modelo]["seat"]`). La versión
original de este re-análisis atribuyó cada asiento al entrante nº
del asiento — la foto de la sesión 0 — en las 24 sesiones
(atribución FIJA). Con 24 sesiones, cada asiento lo ocupan los 6
modelos 4 veces cada uno: los cortes «por modelo» originales eran
mezclas de los seis modelos con pesos distintos, no el modelo
nombrado. El reparto salió diluido y en varios cortes asignó la
fuga al modelo equivocado.

**Cómo se detectó.** La cuadrilla del banco de river DB
(`docs/banco_river_db_resultado.md` §1) reprodujo el corte de
river de este documento y encontró que las cifras solo salían con
la atribución fija; con la rotada, reconciliada contra
`per_model`, el corte era otro. La cuadrilla del banco de turn
(`docs/banco_turn_plo5_resultado.md` §1) encontró lo mismo en su
corte. Esta corrección rehace TODOS los cortes del documento con
la atribución correcta.

**Método correcto (repetible).** Para cada sesión se lee
`models_by_seat` del propio archivo de la sesión (idéntico en el
JSON de sesión y en su sidecar de decisiones) y ese es el modelo
de cada asiento en esa sesión; equivalentemente,
`per_model[modelo]["seat"]`. Reconciliación exigida y cumplida:
en las 72 sesiones, la suma de los `records` por asiento iguala
`per_model[modelo].net_bb` **al centavo** (0 discrepancias) y la
mesa suma 0; los totales globales por modelo de esta corrección
igualan los de `per_model` sumados y los publicados por la propia
liga (`docs/liga_cash_modelos_resultado.md`, cuyo agregador sí
usaba el asiento de `per_model`: la liga misma nunca estuvo mal,
solo este re-análisis). Script: `benchmarks/reanalisis_correccion.py`
(salida cruda en `benchmarks/reanalisis_correccion_out.json`); el
script también recalcula la atribución fija y reproduce **al
centavo** cada cifra publicada por la versión original, lo que
confirma que el único error era la atribución y que las
definiciones de bucket de esta corrección son las del original.

**Qué NO cambió.** Todo corte pooled (los 6 modelos sumados) es
invariante a la atribución — es una suma sobre asientos — y se
verificó numéricamente idéntico bajo ambas atribuciones, corte
por corte: los n y netos totales de cada bucket, y sus z pooled,
estaban bien. Lo que estaba mal es solo el **reparto por modelo**.
Los resultados globales por modelo de la liga tampoco se tocan.

**Qué cambió, en una línea por frente.** El turn de PLO5
sobrevive y sale más nítido; el river/call pooled firma en las
tres variantes, pero sus portadores cambian: en PLO5 la fuga de
river es de los perfiles de un board y de C2_MUY_SUELTO, **no**
de C2_BASE (su bucket corregido es plano); en Hold'em los vivos
y la clase pierden fuerte en river y LAB_M012 **no** (el
argumento original de que «el margen 0.12 no agota la fuga
porque LAB_M012 también pierde en river» se cae: era otro
asiento); en DB la señal es de C2_MUY_SUELTO y EQUILIBRADO, con
CEREBRO_1 al borde y CEREBRO_2/C2_BASE sin fuga. Las ciegas de
Hold'em se reordenan (firma VIVO_SEGURO, ya no VIVO_AGRESIVO) y
la candidata de ciegas de C2_BASE en PLO5 desaparece. El detalle,
corte por corte, en §2–§5 y el Apéndice A.

## 1. Inventario de datos en disco (qué se puede y qué no se puede cortar)

### Liga de cash — `benchmarks/liga_cash_runs/` (72 sesiones, serie 4,000,000)

Por sesión y variante (PLO5, PLO5 doble board, Hold'em; 24 sesiones
de 420 manos por variante, 10,080 manos por modelo y variante):

- `liga_<variante>_sNN.json`: `models_by_seat` (el modelo de cada
  asiento EN ESA sesión — la atribución correcta, §0), `per_model`
  (neto bb, recargas, stack final) y `records`: por mano, **delta
  en bb de cada asiento** y una **bandera de showdown de la mano**
  (no por asiento).
- `liga_<variante>_sNN.decisions.json`: **todas las decisiones de
  todos los asientos**: `[índice de mano, asiento, calle (0
  preflop, 1 flop, 2 turn, 3 river), acción, to_call, bote, monto
  puesto]`. El asiento se convierte a modelo con el
  `models_by_seat` de la MISMA sesión, nunca con una foto fija.

**Utilizable:** cortes por modelo × calle × acción × cuota
(to_call/bote), última decisión por calle, posición (el botón
rota `mano % 6`, igual que en el agregador de la liga), neto por
mano atribuido al bucket (misma convención de la auditoría: el
neto es del asiento-mano completo, **no es costo causal por
decisión**), z calculado como media entre sesiones ÷ su error
estándar (24 sesiones).

**NO guardado (límites duros):** sin equity ni pot odds por
decisión (no se puede reconstruir el margen equity−cuota de la
auditoría vieja), sin cartas de nadie, sin stacks por mano, sin
quién mostró en el showdown (solo la bandera de la mano), sin
desglose de mitades/scoop en doble board (solo el delta neto),
sin identidad de rival por mano más allá del modelo del asiento.

### Liga de torneo — `benchmarks/liga_torneo_runs/` (24 bloques)

Solo **agregados por SNG** (`per_sng`: finish, prize, roi, manos,
bust, `final_call_hands/net`, conteos de burbuja, ajustes ICM).
**No hay decisiones por mano guardadas**: ningún corte nuevo por
decisión es posible en torneo con lo que hay en disco. Los únicos
cortes posibles (calls finales, calls caros de burbuja) ya son el
banco de autopsia de torneo en curso. Dato suelto: bust temprano
(antes de la mitad de las manos del SNG) en 38/160 (T_SEGURO),
40/160 (T_EQUILIBRADO) y 51/160 SNG (T_AGRESIVO) — sin
decisiones guardadas no se puede atribuir a un patrón; se
declara, no se propone banco. (Esta sección no depende de la
atribución de la liga de cash: intacta.)

### Advertencia de lectura (vale para todo el documento)

Los buckets de «manos donde el modelo pagó en la calle X» cargan
un **sesgo de selección**: pagar significa que alguien apostó, y
esas manos parten en desventaja. Por eso hasta modelos ganadores
muestran neto negativo en sus buckets de call. La lectura válida
es **comparativa** (mismo bucket entre modelos y contra el
resultado global del modelo) y de **uniformidad** (cuando los
seis modelos de una variante pierden en el mismo bucket con z
fuerte, hay un problema de la puerta compartida, no de un
perfil). Los z de buckets que se solapan no se suman entre sí.
En los cortes amplios de «todas las manos» (ciegas, posición) se
añade la comparación contra el global del modelo en la variante:
un modelo que pierde en todo pierde también en cada corte
amplio, y eso no es una fuga de ese corte.

## 2. Los dos pendientes de la auditoría vieja, con la atribución correcta

### (a) River/call como última decisión — CONFIRMADO pooled; el reparto cambia

En la auditoría vieja quedó «vigilado» con n=21, z −1.62. En la
liga, el bucket pooled firma en las tres variantes (invariante
a la atribución): PLO5 n=1,158, −30,535.1 bb, z **−4.39**;
PLO5DB n=707, −6,485.6 bb, z **−4.99**; Hold'em n=1,225,
−69,105.4 bb, z **−7.29**. Por modelo (n = manos cuya última
decisión del modelo fue CALL en river; neto atribuido a la
mano), atribución correcta:

**PLO5:**

| Modelo | n | Neto (bb) | bb/100 | z |
|---|---:|---:|---:|---:|
| EQUILIBRADO | 221 | −8,330.6 | −82.6 | **−4.03** |
| SEGURO | 215 | −8,283.6 | −82.2 | **−3.04** |
| C2_MUY_SUELTO | 191 | −7,597.5 | −75.4 | **−2.63** |
| AGRESIVO | 232 | −6,141.4 | −60.9 | **−2.51** |
| C2_BASE | 140 | −1,376.4 | −13.7 | −0.83 |
| C2_SUELTO | 159 | +1,194.3 | +11.8 | +0.50 |

**PLO5 doble board** (reproducido al centavo contra
`docs/banco_river_db_resultado.md` §1):

| Modelo | n | Neto (bb) | bb/100 | z |
|---|---:|---:|---:|---:|
| EQUILIBRADO | 178 | −2,539.1 | −25.2 | **−3.39** |
| C2_MUY_SUELTO | 130 | −2,662.5 | −26.4 | **−3.08** |
| CEREBRO_1 | 173 | −1,445.3 | −14.3 | **−1.98** |
| C2_BASE | 69 | −347.5 | −3.4 | −0.99 |
| C2_SUELTO | 88 | +150.3 | +1.5 | +0.45 |
| CEREBRO_2 | 69 | +358.4 | +3.6 | +1.58 |

**Hold'em:**

| Modelo | n | Neto (bb) | bb/100 | z |
|---|---:|---:|---:|---:|
| CLASE_EQUILIBRADO | 241 | −18,245.9 | −181.0 | **−5.44** |
| VIVO_SEGURO | 242 | −15,225.2 | −151.0 | **−4.31** |
| VIVO_EQUILIBRADO | 242 | −17,419.8 | −172.8 | **−2.93** |
| VIVO_AGRESIVO | 248 | −11,535.5 | −114.4 | **−2.93** |
| LAB_M012_F2 | 113 | −4,189.4 | −41.6 | −1.51 |
| LAB_M012 | 139 | −2,489.6 | −24.7 | −0.98 |

Lectura corregida:

- **PLO5:** la fuga de river es de los tres perfiles de un board
  y de C2_MUY_SUELTO. **C2_BASE no la tiene** (z −0.83; la
  versión original lo ponía como el peor, z −3.76: era la mezcla
  de su asiento) y C2_SUELTO es positivo. Consecuencia: el solape
  que la versión original declaraba con la extensión de
  llamadas delgadas (solo C2_BASE) pierde sustento **en este
  corte** — la extensión se sostiene o cae por su propio banco
  pareado (su bucket es el de margen de continuación en todas
  las calles, no este), pero ya no puede citarse el river de
  C2_BASE como evidencia a su favor.
- **PLO5DB:** la fuga vive en C2_MUY_SUELTO (su bucket caro
  concentra el daño, ver el documento del banco de river DB) y
  en EQUILIBRADO (z −3.39, que la versión original leía como
  −0.33), con CEREBRO_1 al borde (z −1.98). En CEREBRO_2/C2_BASE
  (la misma política en dos asientos) el bucket combinado es
  ≈ 0 y en C2_SUELTO es positivo: ahí no hay fuga. El banco de
  river DB en curso ya corre con esta corrección asentada en su
  propio documento; EQUILIBRADO quedó fuera de su alcance por
  no ser un cerebro DB ni una marcha C2 — hallazgo que queda
  para el Ingeniero.
- **Hold'em:** los tres vivos y la clase pierden fuerte; los
  dos de laboratorio, que traen el margen 0.12, pierden mucho
  menos y LAB_M012 no firma (z −0.98). La lectura se invierte
  respecto a la versión original: el contraste ahora es
  evidencia **a favor** de que el margen postflop ataca esta
  fuga — es exactamente lo que el banco de autopsia Hold'em en
  curso está midiendo. Si ese banco firma, el «resto de river»
  que la versión original anticipaba queda reducido a lo que
  ese mismo banco no capture; no se propone banco de river de
  Hold'em separado hasta ver su veredicto.

### (b) Showdown general — la conclusión se sostiene, con dos matices nuevos

Manos con showdown donde el modelo no foldeó (aproximación: su
última decisión no fue fold; la bandera es de la mano, límite
declarado), atribución correcta:

- **PLO5:** los perfiles y las marchas C2_BASE/C2_SUELTO firman
  en **positivo** (C2_BASE +134.1 bb/100, z +3.82; C2_SUELTO
  +147.0, z +3.89) y EQUILIBRADO/SEGURO/AGRESIVO quedan planos
  (z +0.66 a +1.37); % de manos mostradas con delta > 0:
  40.6–45.4%. **Matiz nuevo:** C2_MUY_SUELTO sí firma en
  negativo (−243.0 bb/100, z −3.21, n=2,722) — la frase original
  «ningún modelo firma en negativo» se cae para él; es el peor
  modelo global de la variante y llega a showdown con lo peor,
  coherente con su bucket de river. Pooled: +250.6 bb/100
  (suma), z +16.28 — llegar a showdown, en conjunto, gana.
- **PLO5DB:** neto positivo firmado en CEREBRO_2 (+38.6,
  z +5.37), C2_SUELTO (+41.6, z +5.22) y C2_BASE (+30.3,
  z +3.71); CEREBRO_1 positivo sin firmar (+29.4, z +1.44);
  % con delta > 0: 56.0–59.6% (inflado por mitades); cuota de
  mostradas con delta ≤ 0 ≈ 41.7% pooled. **Matices:** el
  positivo que la versión original daba a EQUILIBRADO (z +2.39)
  se cae (−9.6, z −0.44), y C2_MUY_SUELTO firma en negativo
  (−43.0, z −2.56). El «75% cobra nada» de la auditoría vieja
  sigue **sin ser reproducible** con lo guardado (sin desglose
  de mitades un delta ≤ 0 no distingue «cobró nada» de «cobró
  mitad invirtiendo más»), y el neto pooled de showdown en DB
  es positivo: la fuga de DB-showdown de los datos reales **no
  aparece en la liga**.
- **Hold'em:** % con delta > 0: 44.3–48.2%; los vivos y la
  clase quedan negativos sin firmar (z −0.30 a −1.03) — la
  versión original hacía firmar «bordeando» a VIVO_AGRESIVO
  (z −1.51): corregido es z −0.89, ya no firma — y los de
  laboratorio firman en positivo (LAB_M012 +413.7, z +2.35;
  LAB_M012_F2 +320.7, z +2.05).

Conclusión (sobrevive): con muestra grande de laboratorio,
llegar a showdown no es en sí la fuga para el conjunto; la fuga
está en **cómo se llega** (los calls que conducen ahí, §2a y
§3), con la excepción declarada de C2_MUY_SUELTO, que pierde
también en el showdown mismo en ambas variantes Omaha.

## 3. Ranking de candidatas, corregido

Vara de lectura: |z| ≥ 1.5 y n suficiente; accionable = perilla
nueva o existente, postflop preferente. Los bancos en curso
(autopsia C2 raise postflop enfrentando, autopsia Hold'em
margen 0.12, autopsia torneo, extensión llamadas delgadas
C2_BASE, banco de turn PLO5, banco de river DB) se excluyen
salvo solape declarado.

### Candidata 1 — Calls de TURN en PLO5: SOBREVIVE, más nítida

Manos donde el modelo pagó al menos un call en turn (PLO5,
todos los modelos pierden, incluidos los ganadores de la
variante), atribución correcta — cifras idénticas a las que la
cuadrilla del banco de turn ya asentó en su documento:

| Modelo | n | Neto (bb) | bb/100 | z |
|---|---:|---:|---:|---:|
| C2_MUY_SUELTO | 332 | −22,066.3 | −218.9 | **−7.53** |
| EQUILIBRADO | 287 | −13,632.8 | −135.2 | **−4.46** |
| AGRESIVO | 331 | −13,346.8 | −132.4 | **−4.15** |
| SEGURO | 272 | −8,784.0 | −87.1 | **−2.89** |
| C2_SUELTO | 229 | −2,673.1 | −26.5 | −1.62 |
| C2_BASE | 228 | −2,081.0 | −20.6 | −1.62 |

Pooled: 1,679 manos, −62,584.0 bb, z **−9.60** (invariante: era
el total correcto también en la versión original; lo que estaba
mal era el reparto, que la diluía parejo entre modelos). El
banco de turn ya corre sobre esta candidata con el corte
corregido (`turn_call_margin_floor` 0.15, serie 4,600,000).

Y en PLO5DB el mismo bucket, corregido, pierde en CEREBRO_1
(−25.4, z −3.61), C2_MUY_SUELTO (−51.1, z −4.15), EQUILIBRADO
(−30.4, z −2.79) y C2_SUELTO (−4.8, z −3.16, n=98); **no** en
C2_BASE (+2.8, z +0.56 — la versión original lo ponía como el
peor de DB con −30.1, z −3.08: se cae) ni en CEREBRO_2 (+0.9).
Queda como **extensión declarada** del banco de turn (la puerta
es compartida), a decidir con su veredicto de un board.

### Candidata 2 — River/call en doble board: SE REORDENA (banco ya lanzado con la corrección)

Es el corte §2a restringido a DB. Portadores corregidos:
C2_MUY_SUELTO (z −3.08, bucket caro dominante) y CEREBRO_1
(z −1.98, borde, con su mitad barata pesando más que la cara);
EQUILIBRADO firma más fuerte (z −3.39) pero quedó fuera del
alcance del banco por no compartir la ruta de los cerebros DB.
CEREBRO_2 y C2_BASE, que la versión original nombraba como los
dos portadores (z −2.75 y −2.09), **no tienen la fuga**
(+1.58 y −0.99): entran al banco como controles declarados. El
banco de river DB (margen extra 0.10 con guarda de pago barato,
serie 4,700,000) ya corre con esta lectura asentada en su
documento; su veredicto dirá si la palanca sirve donde la fuga
sí está.

### Candidata 3 — Defensa de ciegas en Hold'em vivo, corte amplio: SOBREVIVE, reordenada

**Todas** las manos jugadas desde SB/BB, paguen o no (n=3,360
por modelo), atribución correcta:

| Modelo | Neto (bb) | bb/100 | z | (global del modelo) |
|---|---:|---:|---:|---:|
| VIVO_SEGURO | −17,021.2 | −168.9 | **−2.35** | −131.1 |
| VIVO_EQUILIBRADO | −16,979.0 | −168.4 | −1.70 | −179.7 |
| VIVO_AGRESIVO | −13,451.1 | −133.4 | −1.57 | −206.8 |
| CLASE_EQUILIBRADO | −13,674.4 | −135.7 | −1.35 | −55.4 |
| LAB_M012_F2 | +6,264.7 | +62.1 | +0.68 | +204.6 |
| LAB_M012 | +22,590.5 | +224.1 | +1.83 | +368.4 |

La versión original ponía a VIVO_AGRESIVO como el caso con
holgura (−226.3, z −3.07): corregido, es el vivo que **menos**
pierde desde ciegas y pierde menos que su propio global; el
que firma es VIVO_SEGURO, y el contraste robusto es de grupo:
los tres vivos y la clase pierden desde ciegas mientras los
dos de laboratorio ganan. **Límite honesto (el mismo):** parte
de esta fuga vive en la selección preflop desde ciegas (frente
congelado en Omaha; en Hold'em cambiar rangos de defensa es
decisión expresa del Ingeniero): se marca como **mixta
preflop/postflop** — el componente postflop (pagar fuera de
posición en flop/turn desde ciegas) sí es atacable con la
familia de margen, y el banco que se corra debería declarar el
corte por posición de ciegas como secundario para separar
ambos componentes. Se mantiene como candidata tras el banco de
autopsia Hold'em en curso, que prueba el margen y no una
candidata de ciegas.

### Candidata 4 — Ciegas PLO5 C2_BASE: SE CAE. Posición tardía: queda solo como vigilancia

- C2_BASE desde ciegas en PLO5, corregido: −20.2 bb/100,
  z −1.01 (la versión original: −50.2, z −2.33). Ya no firma;
  ningún modelo de PLO5 firma desde ciegas con la atribución
  correcta (SEGURO incluso gana, +98.3). **La candidata
  desaparece.**
- C2_SUELTO en posición tardía (BTN/CO) en PLO5DB, corregido:
  −18.4 bb/100, z −2.17 (original: −28.4, z −2.84). Sobrevive
  atenuada como número, pero con la normalización de §1 pierde
  fuerza como «fuga de posición»: C2_SUELTO pierde −46.2
  bb/100 en su global de DB, así que perder −18.4 desde las
  posiciones buenas es perder **menos** que su media — es su
  nivel en la variante, no un mecanismo de posición. Lo mismo
  vale para su corte de ciegas en DB (−22.4, z −3.73, también
  mejor que su global) y para los cortes tardíos de PLO5 de
  C2_SUELTO (−63.4, z −3.03) y C2_MUY_SUELTO (−100.0,
  z −2.11), ambos mejores que sus globales (−73.8 y −135.7).
  Se mantiene solo como **corte a vigilar** en el próximo
  banco DB, sin banco propio.

### Candidata 5 — Check-back de river sin valor en Hold'em: SOBREVIVE SOLO EN AGRESIVO (y aparece la clase)

Manos cuya última decisión fue CHECK en river (Hold'em),
atribución correcta: VIVO_AGRESIVO n=1,131, −46.4 bb/100,
z **−2.67** (la señal se mantiene y crece); CLASE_EQUILIBRADO
n=946, −39.5, z **−2.92** (nuevo: la versión original lo leía
plano). **VIVO_SEGURO se cae**: corregido es +11.3, z +1.10 —
cambió de signo (original: −27.5, z −1.93). Puede ser valor no
cobrado (apostar en vez de chequear) o manos que iban perdiendo
de cualquier modo — sin cartas guardadas no se distingue. Sigue
siendo la evidencia más débil del ranking: medición secundaria
para un futuro banco de river de Hold'em, no banco propio.

## 4. Descartado y por qué (actualizado)

- **Fold de river como última decisión** (negativo en todos con
  ambas atribuciones; z corregidos entre −3.26 y −11.98 según
  modelo y variante): artefacto contable — foldear pierde lo ya
  invertido por definición; sin equity guardada no dice si el
  fold era correcto. No es fuga medible con lo que hay. El
  descarte sobrevive.
- **Bet/raise postflop sin enfrentar** (positivo en todos con
  ambas atribuciones; z corregidos +2.87 a +8.60): espejo del
  sesgo de selección. Sin fuga. El descarte sobrevive.
- **Raise postflop enfrentando apuesta en LAB_M012**: la
  versión original lo descartó citando −160.0 bb/100, z −2.13.
  Esas cifras eran de la atribución fija; corregido, LAB_M012
  **gana** en ese bucket: +233.3 bb/100, z **+2.11** (n=783). El
  descarte sobrevive y sale reforzado — no hay nada que
  corregir ahí. En PLO5 el bucket solo pierde fuerte en
  C2_MUY_SUELTO (−223.9, z −4.26); en C2_BASE y C2_SUELTO es
  positivo (+36.5 y +35.4, sin firmar) — dato a tener presente
  al leer el banco de autopsia C2 en curso, cuyo corte propio
  (manos p1 descompuestas) es otro bucket y se sostiene o cae
  por su Δ pareado.
- **Calls baratos de river (cuota pot-odds ≤ 0.15)** — el spot
  de la doctrina del Ingeniero: con la atribución correcta, las
  decisiones así son 0–15 por modelo y variante en toda la liga
  (con la fija eran 3–12). **No ocurre casi nunca en el
  laboratorio** (los perfiles rivales no apuestan river tan
  barato); imposible concluir nada. No se descarta la
  doctrina: no hay muestra. El descarte sobrevive.
- **Calls de flop** (negativos en casi todos con ambas
  atribuciones): corregido, el z más fuerte ya no es
  VIVO_AGRESIVO (−4.36) sino VIVO_EQUILIBRADO (−7.14, −426.0
  bb/100), y los de laboratorio no firman (LAB_M012 −0.78,
  LAB_M012_F2 −0.59; con la fija LAB_M012 aparecía en −3.59).
  Se solapan con la continuación general y con el margen de
  Hold'em en curso / llamadas delgadas; sin aislamiento posible
  sin equity por decisión. Quedan como contexto de la
  candidata 1 (el turn separa mejor: es uniforme incluso en
  los modelos ganadores de PLO5; el flop no).
- **Posición temprana/tardía general:** sin separación de cero
  una vez normalizado contra el global de cada modelo (§3,
  candidata 4). La posición, como en la auditoría vieja, no es
  la fuga.
- **Showdown DB «cobrar nada»:** no reproducible (ver §2b) y
  su magnitud exacta no es computable sin desglose de mitades.
- **Torneo:** sin decisiones guardadas no hay corte nuevo
  posible; los agregados existentes ya alimentan el banco en
  curso.

## 5. Qué sobrevive y qué se cae (resumen de la corrección)

**SOBREVIVE:**
1. **Turn en PLO5 como candidata nº 1** — los 6 modelos en
   negativo (z −1.62 a −7.53), pooled z −9.60; el banco ya
   corre con el corte corregido.
2. **River/call como fuga real** — pooled firmado en las tres
   variantes (z −4.39 / −4.99 / −7.29): era y es invariante a
   la atribución.
3. **Showdown general no es la fuga** para el conjunto (con la
   excepción nueva de C2_MUY_SUELTO).
4. **Ciegas de Hold'em como candidata** (mixta, tras el banco
   del margen), con el contraste vivos/clase vs laboratorio
   intacto.
5. **Check-back de river** como señal menor, solo VIVO_AGRESIVO
   (+ CLASE como secundario).
6. Todos los descartes de §4 (fold de river, bets sin
   enfrentar, calls baratos sin muestra, flop sin aislamiento)
   y los límites de datos de §1, incluido que el «75% cobra
   nada» de DB no es reproducible.

**SE CAE (era la atribución fija):**
1. **C2_BASE como portador del river/call de PLO5** (z −3.76 →
   −0.83) y, con él, el solape declarado entre ese corte y la
   extensión de llamadas delgadas.
2. **«LAB_M012 también pierde en river»** (−122.7, z −3.12 →
   −24.7, z −0.98) y la conclusión que colgaba de él («el
   margen no agota la fuga de river en Hold'em»): la lectura
   corregida apunta al contrario.
3. **CEREBRO_2 como portador del river DB** (z −2.75 → +1.58)
   y la mitad de la candidata 2 original; la señal DB es de
   C2_MUY_SUELTO y EQUILIBRADO, con CEREBRO_1 al borde.
4. **C2_BASE como peor del turn en DB** (−30.1, z −3.08 →
   +2.8, z +0.56).
5. **La candidata de ciegas de C2_BASE en PLO5** (z −2.33 →
   −1.01) y el orden interno de las ciegas de Hold'em
   (AGRESIVO «con holgura» → el que menos pierde; firma
   SEGURO).
6. **El check-back de VIVO_SEGURO** (−27.5, z −1.93 → +11.3,
   z +1.10: cambió de signo) y el showdown «bordeando» de
   VIVO_AGRESIVO en Hold'em (z −1.51 → −0.89).
7. **El positivo de showdown DB de EQUILIBRADO** (z +2.39 →
   −0.44) y la frase «ningún modelo firma showdown PLO5 en
   negativo» (C2_MUY_SUELTO: z −3.21).
8. **El raise enfrentando de LAB_M012 como negativo**
   (−160.0, z −2.13 → +233.3, z +2.11: cambió de signo).

**POOLED:** ningún corte pooled del documento original estaba
mal — n, netos y z pooled son idénticos bajo ambas atribuciones
(verificado corte por corte); la atribución solo reparte entre
modelos. Tampoco estaban mal los totales de bucket (p. ej. el
turn de PLO5: 1,679 manos y −62,584 bb en ambas versiones).

## 6. Resumen para decidir

1. **Turn en PLO5** — uniforme en los 6 modelos (z −1.62 a
   −7.53, pooled −9.60): la candidata nueva más fuerte; su
   banco ya corre con el corte corregido. La extensión a DB
   (CEREBRO_1, C2_MUY_SUELTO, EQUILIBRADO) queda declarada
   para decidir con ese veredicto.
2. **River DB** — banco ya lanzado con la corrección; la fuga
   está en C2_MUY_SUELTO y CEREBRO_1 (y en EQUILIBRADO, fuera
   del alcance de ese banco: decidir si se mide aparte).
3. **River en Hold'em** — no hace falta banco nuevo por ahora:
   el patrón corregido (vivos y clase firman, LAB_M012 no) es
   el que el banco de autopsia Hold'em en curso está probando
   con el margen 0.12. Su veredicto manda sobre cualquier resto
   de river.
4. **Ciegas Hold'em vivo (corte amplio)** — firma VIVO_SEGURO
   (z −2.35); mixta preflop/postflop, declarar el corte en el
   banco que se corra y separar componentes.
5. Lo demás o es artefacto (fold river, bets), o no tiene
   muestra (calls baratos de river), o ya está en curso, o se
   cayó con la corrección (§5).

Nada adoptado ni encendido: candidatas con su evidencia
corregida y su límite, para que el Ingeniero ordene los bancos
que quiera.

## Apéndice A — Antes (atribución fija) vs después (atribución correcta)

Cortes principales; «antes» = cifras publicadas por la versión
original (reproducidas al centavo por el script de corrección
bajo la atribución fija), «después» = atribución correcta
(`models_by_seat`, reconciliada contra `per_model`).

**River/call última decisión — PLO5:**

| Modelo | Antes n / bb/100 / z | Después n / bb/100 / z |
|---|---|---|
| C2_BASE | 219 / −93.3 / −3.76 | 140 / −13.7 / −0.83 |
| SEGURO | 193 / −56.4 / −2.73 | 215 / −82.2 / −3.04 |
| C2_MUY_SUELTO | 201 / −63.8 / −2.11 | 191 / −75.4 / −2.63 |
| EQUILIBRADO | 185 / −39.6 / −1.51 | 221 / −82.6 / −4.03 |
| AGRESIVO | 192 / −34.2 / −1.47 | 232 / −60.9 / −2.51 |
| C2_SUELTO | 168 / −15.6 / −0.78 | 159 / +11.8 / +0.50 |
| Pooled | 1,158 / −30,535.1 bb / −4.39 | idéntico |

**River/call última decisión — PLO5DB:**

| Modelo | Antes n / bb/100 / z | Después n / bb/100 / z |
|---|---|---|
| CEREBRO_1 | 120 / −19.7 / −3.20 | 173 / −14.3 / −1.98 |
| CEREBRO_2 | 105 / −14.6 / −2.75 | 69 / +3.6 / +1.58 |
| C2_BASE | 117 / −12.6 / −2.09 | 69 / −3.4 / −0.99 |
| C2_SUELTO | 142 / −5.2 / −0.75 | 88 / +1.5 / +0.45 |
| C2_MUY_SUELTO | 115 / −9.7 / −1.74 | 130 / −26.4 / −3.08 |
| EQUILIBRADO | 108 / −2.5 / −0.33 | 178 / −25.2 / −3.39 |
| Pooled | 707 / −6,485.6 bb / −4.99 | idéntico |

**River/call última decisión — Hold'em:**

| Modelo | Antes n / bb/100 / z | Después n / bb/100 / z |
|---|---|---|
| VIVO_EQUILIBRADO | 207 / −120.0 / −3.89 | 242 / −172.8 / −2.93 |
| VIVO_AGRESIVO | 207 / −184.5 / −3.42 | 248 / −114.4 / −2.93 |
| LAB_M012 | 213 / −122.7 / −3.12 | 139 / −24.7 / −0.98 |
| CLASE_EQUILIBRADO | 204 / −113.6 / −3.03 | 241 / −181.0 / −5.44 |
| VIVO_SEGURO | 216 / −99.0 / −2.60 | 242 / −151.0 / −4.31 |
| LAB_M012_F2 | 178 / −45.8 / −1.44 | 113 / −41.6 / −1.51 |
| Pooled | 1,225 / −69,105.4 bb / −7.29 | idéntico |

**Calls de turn — PLO5** (totales idénticos: 1,679 manos,
−62,584 bb, pooled z −9.60):

| Modelo | Antes n / bb/100 / z | Después n / bb/100 / z |
|---|---|---|
| EQUILIBRADO | 290 / −133.8 / −4.93 | 287 / −135.2 / −4.46 |
| C2_MUY_SUELTO | 287 / −123.9 / −4.60 | 332 / −218.9 / −7.53 |
| C2_BASE | 285 / −75.2 / −3.35 | 228 / −20.6 / −1.62 |
| SEGURO | 288 / −103.3 / −3.16 | 272 / −87.1 / −2.89 |
| AGRESIVO | 246 / −81.3 / −2.92 | 331 / −132.4 / −4.15 |
| C2_SUELTO | 283 / −103.4 / −2.75 | 229 / −26.5 / −1.62 |

**Calls de turn — PLO5DB** (solo los citados por la original):

| Modelo | Antes bb/100 / z | Después bb/100 / z |
|---|---|---|
| C2_BASE | −30.1 / −3.08 | +2.8 / +0.56 |
| CEREBRO_1 | −23.3 / −2.58 | −25.4 / −3.61 |
| C2_MUY_SUELTO | −14.1 / −2.16 | −51.1 / −4.15 |

**Ciegas (todas las manos, n=3,360 por modelo):**

| Corte | Antes bb/100 / z | Después bb/100 / z |
|---|---|---|
| HE VIVO_AGRESIVO | −226.3 / −3.07 | −133.4 / −1.57 |
| HE VIVO_SEGURO | −166.0 / −1.92 | −168.9 / −2.35 |
| PLO5 C2_BASE | −50.2 / −2.33 | −20.2 / −1.01 |
| DB C2_SUELTO (BTN/CO) | −28.4 / −2.84 | −18.4 / −2.17 |

**Check-back de river — Hold'em:**

| Modelo | Antes n / bb/100 / z | Después n / bb/100 / z |
|---|---|---|
| VIVO_AGRESIVO | 960 / −30.0 / −2.13 | 1,131 / −46.4 / −2.67 |
| VIVO_SEGURO | 950 / −27.5 / −1.93 | 810 / +11.3 / +1.10 |

**Showdown (última decisión ≠ fold):**

| Corte | Antes z | Después z |
|---|---|---|
| PLO5, rango de los 6 | −0.72 a +1.68 (ninguno firma en negativo) | C2_MUY_SUELTO −3.21; C2_BASE +3.82; C2_SUELTO +3.89; resto +0.66 a +1.37 |
| DB CEREBRO_2 | +2.09 | +5.37 |
| DB EQUILIBRADO | +2.39 | −0.44 |
| HE VIVO_AGRESIVO | −1.51 (n=2,313, −120.9) | −0.89 (n=2,725, −103.5) |

**Otros citados:** calls de flop, z máximo citado −5.11
(VIVO_AGRESIVO, fija) → corregido: VIVO_EQUILIBRADO −7.14,
VIVO_AGRESIVO −4.36, LAB_M012 −0.78. Raise enfrentando de
LAB_M012: −160.0 / −2.13 → +233.3 / +2.11. Calls baratos de
river (pot-odds ≤ 0.15): n por modelo 3–12 (fija) → 0–15
(correcta); sin muestra en ambas.

## Apéndice B — Método y reproducción

- Atribución correcta: `models_by_seat` del archivo de cada
  sesión (o `per_model[modelo]["seat"]`); la rotación es
  `entrants[(s − k) % 6]` para la sesión k
  (`benchmarks/run_liga_cash.py`, líneas del corredor).
- Atribución errónea original: modelo = `entrants[asiento]`
  para toda sesión (la foto de la sesión 0).
- Reconciliación: por sesión y asiento, Σ `records[h][asiento]`
  = `per_model[modelo].net_bb` al centavo — 72/72 sesiones sin
  discrepancia; la mesa suma 0 por sesión; los globales por
  modelo igualan los publicados por la liga.
- Buckets (idénticos a los de la versión original; el script
  reproduce sus cifras al centavo bajo la atribución fija):
  última decisión del modelo en la mano por calle/acción;
  «pagó en la calle X» = ≥ 1 CALL en esa calle; showdown =
  bandera de la mano y última decisión ≠ FOLD; posición con
  botón = `mano % 6`, SB/BB = botón+1/+2, BTN/CO = botón y
  botón−1; neto del bucket = delta de la mano completa; z =
  media entre sesiones del neto por 100 manos ÷ su error
  estándar (24 sesiones); bb/100 sobre las 10,080 manos de la
  variante.
- Script: `benchmarks/reanalisis_correccion.py`; salida
  completa (todos los cortes × variantes × modelos × ambas
  atribuciones, con pooled): `benchmarks/reanalisis_correccion_out.json`.
