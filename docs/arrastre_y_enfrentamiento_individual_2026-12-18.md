# Arrastre en tríos y banco de enfrentamiento individual — 2026-12-18

Orden del Ingeniero (2026-12-18 00:06): investigar si en los
tríos de equipo un perfil pierde mucho y **arrastra** a los
demás (su ejemplo: C2_MUY_SUELTO), y preparar el
enfrentamiento individual de los modelos **sin visión de
equipo** para aislar a cada uno.

Alcance actualizado por sus órdenes de 00:12 y 00:14:
**EQUILIBRADO, SEGURO y AGRESIVO quedan APARTADOS del frente
Omaha/PLO5**. En la Parte 1 aparecen solo como dato histórico
ya medido, sin conclusiones accionables ni propuestas. El
banco preparado (Parte 2) sienta **solo a Cerebro 2**: C2_BASE,
C2_SUELTO, C2_MUY_SUELTO. Ningún código de perfil se borra ni
se toca. Todo en local; nada adoptado, nada lanzado en firme,
nada desplegado. Los bancos en curso (pisos B1, inversión B3,
validación de torneo) no se tocaron.

---

## PARTE 1 — ANÁLISIS DE ARRASTRE (datos ya guardados, sin corridas nuevas)

Script: `benchmarks/arrastre_equipo_2026-12-18.py`; salida
cruda: `benchmarks/arrastre_equipo_2026-12-18.json`.
Fuentes: cribado cash de equipo (448 bloques, 56 tríos × 8
perfiles PPL, 240 manos/bloque, serie 4,900,000), validación
cash (40 bloques, 5 tríos × 960 manos/bloque), cribado de
torneo (224 bloques, 56 tríos × 4 campos × 25 SNG, serie
5,000,000) y el diagnóstico
`docs/diagnostico_equipo_fugas_2026-12-17.md` (sus cortes por
asiento se confirman aquí: la reconciliación contra los
resúmenes oficiales es exacta).

### 1.1 Método

- **Apareamiento.** En cash, la semilla de un bloque depende
  solo del perfil rival ⇒ los 56 tríos comparten las mismas
  1,920 manos por perfil: los contrastes se calculan por
  *slot* apareado (perfil × bloque, 8 slots) y el error es el
  del contraste, no el del neto crudo. En torneo, la semilla
  depende de (campo, t) ⇒ apareado por (campo, t), 100 slots.
- **Tres lecturas por modelo M:**
  1. **Asiento propio**: neto asentado por asiento-modelo.
  2. **Con/sin**: neto de los OTROS dos asientos en tríos que
     contienen a M vs tríos que no lo contienen (mismo slot).
  3. **Contraste de intercambio (swap)**: con los compañeros
     {X, Y} fijos, se cambia solo el tercer asiento M↔M′ y se
     mide cuánto rinden X e Y con cada uno. Es la lectura más
     limpia de "efecto compañero": mismos compañeros, mismas
     cartas, solo cambia M. 240 contrastes por modelo en cash,
     3,000 en torneo.
- **Confusión declarada (canibalización):** los tres asientos
  del trío comparten botes entre sí. Un modelo que gana
  muchos botes deja mecánicamente menos para sus compañeros
  aunque juegue perfecto. Por eso "arrastre" en sentido
  dañino exige las dos cosas a la vez: compañeros peor CON él
  **y** trío total peor CON él. Si solo bajan los compañeros
  pero el trío no empeora, es redistribución interna, no
  arrastre.

### 1.2 Neto asentado por modelo (asiento propio)

**Cash, cribado (bb/100 por asiento, 1,920 manos/trío):**

| Modelo | Neto propio | z |
|---|---|---|
| C2_MUY_SUELTO | **+27.33** | +0.46 |
| SEGURO *(histórico)* | −37.40 | −1.11 |
| AGRESIVO *(histórico)* | −49.83 | −1.63 |
| C2_SUELTO | −50.17 | −1.52 |
| C2_BASE | −62.97 | **−2.78** |
| EQUILIBRADO *(histórico)* | −74.92 | −2.71 |

**Cash, validación fresca (bb/100 por asiento, 7,680 manos/trío; solo los 5 tríos finalistas):**

| Modelo | Neto propio | z |
|---|---|---|
| C2_MUY_SUELTO | **+147.90** | **+2.56** |
| C2_BASE | −20.44 | −1.15 |
| SEGURO *(histórico)* | −23.29 | −2.28 |
| AGRESIVO *(histórico)* | −40.90 | −2.40 |
| C2_SUELTO | −105.79 | **−2.95** |

**Torneo, cribado (ROI por asiento-SNG, 100 SNG/trío):**

| Modelo | ROI propio | z |
|---|---|---|
| C2_MUY_SUELTO | **+0.01** | +0.26 |
| SEGURO *(histórico)* | −0.04 | −0.92 |
| EQUILIBRADO *(histórico)* | −0.04 | −0.90 |
| C2_BASE | −0.05 | −1.55 |
| C2_SUELTO | −0.09 | −2.32 |
| AGRESIVO *(histórico)* | −0.13 | **−3.25** |

Confirma el diagnóstico: C2_MUY_SUELTO es el único asiento en
positivo en cash (y el mejor en torneo; en fichas agrupadas
del diagnóstico, +1,542,000). La hipótesis del Ingeniero
queda **refutada en su forma dañina** ya en esta tabla: el
ejemplo que puso es el asiento que MENOS pierde — en
validación fresca es el único que gana con firma (z +2.56).

### 1.3 Efecto compañero

**Cash, cribado** (bb/100 por asiento; Δ = con M − sin M):

| Modelo | Otros con/sin M (Δ, z) | Swap D (z) | Trío con/sin M (Δ, z) |
|---|---|---|---|
| C2_BASE | +10.53 (z +1.38) | +24.06 (z +0.99) | −13.58 (z −0.83) |
| C2_SUELTO | +13.94 (z +1.15) | **+29.97 (z +1.56)** | +13.73 (z +0.98) |
| C2_MUY_SUELTO | −45.72 (z −1.71) | **−99.60 (z −1.98)** | +18.42 (z +0.55) |
| SEGURO *(hist.)* | −6.84 (z −0.34) | −6.75 (z −0.14) | −17.45 (z −0.76) |
| AGRESIVO *(hist.)* | +11.85 (z +0.92) | +28.56 (z +0.79) | +10.09 (z +0.39) |
| EQUILIBRADO *(hist.)* | +14.18 (z +0.86) | +23.76 (z +0.76) | −25.39 (z −1.99) |

**Torneo, cribado** (ROI por asiento-SNG):

| Modelo | Swap D (z) | Trío con/sin M (Δ, z) |
|---|---|---|
| C2_BASE | +0.02 (z +0.30) | +0.044 (z +0.96) |
| C2_SUELTO | **+0.17 (z +2.78)** | **+0.118 (z +1.75)** |
| C2_MUY_SUELTO | **−0.19 (z −2.36)** | −0.082 (z −1.03) |
| SEGURO *(hist.)* | 0.00 (z +0.01) | +0.078 (z +1.06) |
| AGRESIVO *(hist.)* | +0.07 (z +1.26) | −0.085 (z −1.83) |
| EQUILIBRADO *(hist.)* | −0.07 (z −1.36) | −0.052 (z −1.09) |

En la validación cash los contrastes de compañero quedan en
su mayoría degenerados (solo 5 tríos: hay pocos tríos sin cada
modelo), no concluyentes; la lectura con/sin sí replica:
con C2_MUY_SUELTO los otros asientos rinden −72.16 (z −3.52)
peor y con C2_SUELTO +83.00 (z +2.53) mejor — el mismo patrón
del cribado, con cartas frescas.

### 1.4 Veredictos por modelo

**Nadie arrastra en el sentido fuerte** (compañeros peor con
él Y trío peor con él, ambos con firma). El daño de los tríos
viene de los asientos propios, no de un veneno de equipo.

**Cerebro 2 (modelos activos):**

- **C2_MUY_SUELTO — NO arrastra al equipo; SÍ apaga a sus
  compañeros (redistribución).** Es el mejor asiento en ambos
  bancos (cash +27.33 y validación +147.90 con firma z +2.56;
  torneo +0.01, el mejor). Pero sus compañeros rinden peor
  con él con firma en los dos frentes: swap cash −99.60 ±
  50.27 (z −1.98) y torneo −0.19 ± 0.08 (z −2.36). El trío
  total NO empeora con él (cash +18.42 nominal, z +0.55;
  torneo −0.082, z −1.03; ninguno firma). Lectura: gana él y
  reparte menos — canibalización de botes dentro del equipo
  (y posiblemente la capa enrutando valor a la mano fuerte);
  con estos datos no se distinguen los mecanismos. La Parte 2
  lo discrimina: si su neto individual contra el campo
  también es positivo, su número de trío es habilidad contra
  el campo y no solo quitarle a los compañeros.
- **C2_SUELTO — CARGA a los compañeros; su problema es su
  propio asiento.** Es el único modelo cuya presencia firma
  EN POSITIVO para los demás en ambos bancos: swap cash
  +29.97 (z +1.56), torneo +0.17 (z +2.78), y el trío de
  torneo firma mejor con él (+0.118, z +1.75). Pero su
  asiento pierde: cash −50.17, validación −105.79 (z −2.95),
  torneo −0.09 (z −2.32). No arrastra a nadie: pierde él
  solo mientras levanta a los otros dos.
- **C2_BASE — NEUTRO como compañero; pierde por su propio
  asiento.** Swap sin firma en ambos frentes (cash +24.06,
  z +0.99; torneo +0.02, z +0.30) y trío sin firma. Su
  asiento es el peor de Cerebro 2 en cash (−62.97, z −2.78)
  y en torneo concentra su pérdida en la fase final
  (diagnóstico: −1,294,055 fichas, 87% de su total).

**Históricos (solo dato, sin conclusiones accionables):**
SEGURO fue neutro como compañero en ambos bancos. En
AGRESIVO, el trío de torneo firmó peor con él (−0.085,
z −1.83) empujado por su propio asiento (−0.13, z −3.25), no
por daño a compañeros (swap +0.07, sin firma). EQUILIBRADO
tuvo el peor asiento cash del cribado (−74.92, z −2.71) con
compañeros nominalmente mejor con él (sin firma).

### 1.5 Límites

- La canibalización mecánica (§1.1) acota lo que el swap
  puede probar: mide redistribución + daño real juntos; el
  deslinde fino lo da la medición individual de la Parte 2.
- Torneo: aún no hay validación fresca de tríos (corre); los
  z del cribado son con 100 SNG/trío.
- Los z del swap usan el error del contraste apareado por
  slot; son la vara de siempre (firma: z ≥ +1.5 y |Δ| ≥ 2).

---

## PARTE 2 — BANCO DE ENFRENTAMIENTO INDIVIDUAL: DISEÑO PREPARADO (NO LANZADO)

Carpeta: `benchmarks/enfrentamiento_individual_runs/`
(LANZAMIENTO.md con el comando exacto). Serie **6,600,000**
verificada libre en disco. Manifiesto listo:
`benchmarks/enfrentamiento_individual_jobs.json`. Conductor:
`benchmarks/drive_individual.py`. Agregador:
`benchmarks/aggregate_individual.py`. **Se lanza cuando
cierren los bancos activos, por orden del chat principal.**

### 2.1 Medición (i) — cada modelo SOLO contra el campo

Corredor: `benchmarks/run_individual_bench.py`. Mesa 6-max
PLO5 cash, config «independientes»: **1 héroe** (asiento 0, el
modelo bajo medición, estado adoptado actual) + **5 copias del
perfil PPL del bloque** en los asientos 1–5, rotando los 8
perfiles de siempre, originales. Sin compañeros no hay capa
que prender: el corredor **verifica** en cada bloque que
ninguna decisión del héroe traiga `partner_hands`
(`vision_check`; el bloque falla si aparece alguna).
Autopsia por bloque en el formato de los bancos de equipo
(inversión por calle y asiento, tipo de cierre, decisiones con
`to_call`/bote), para los mismos cortes del diagnóstico.

- Volumen: 3 modelos × 8 perfiles × 4 bloques × **960 manos**
  = **96 unidades**; 30,720 manos por modelo (un solo asiento:
  error por modelo comparable o mejor que el de los bancos de
  equipo, donde 1,920–7,680 manos eran del trío completo).
- Semillas pareadas entre modelos: 6,600,000 + perfil×100 +
  bloque — las mismas cartas para los 3 modelos en cada slot.

### 2.2 Medición (ii) — liga interna de Cerebro 2

Corredor: `benchmarks/run_liga_c2_bench.py`. Los 3 modelos
entre sí en la misma mesa 6-max, **2 asientos por modelo**,
rotación por sesión (`models_by_seat[s] = ENTRANTS[(s −
sesión) % 3]`, período 3: cada modelo pasa por todos los
pares de asientos). Como la liga cash 2026-12-14 (serie
4,000,000) pero con el estado adoptado actual y sin capa de
equipo (config «independientes» + `vision_check` sobre TODAS
las decisiones). Stacks persistentes dentro de la sesión
(arranque 100 bb; recarga a 100 bb al inicio de mano con
stack ≤ 20 bb, anotada por asiento), reconciliación exacta
por asiento y mesa suma cero verificadas en el corredor. El
neto se atribuye por asiento (un modelo suma sus dos
asientos; el agregador normaliza por asientos-mano reales).

- Volumen: **24 sesiones × 420 manos** = 10,080 manos de
  mesa; 20,160 asientos-mano por modelo. Semillas
  6,601,000–6,601,023.

### 2.3 Cruce con los tríos y vara

- **Valor del equipo por combinación**: para cada trío del
  cribado formado SOLO por modelos C2 (20 de los 56; los
  otros 36 llevan algún apartado y quedan fuera del cruce,
  porque su neto individual no se mide): neto real del trío −
  suma de los netos individuales (i) de sus 3 asientos =
  cuánto suma (o resta) jugar en equipo esa combinación. Por
  modelo: media del valor en los tríos que lo contienen.
- **Arrastre confirmado o refutado**: si el neto individual
  de C2_MUY_SUELTO contra el campo es positivo, su dominio en
  trío es habilidad contra el campo; si solo gana dentro del
  trío y fuera no, era redistribución. Ídem al revés para el
  efecto compañero positivo de C2_SUELTO.
- Vara de firma: **z ≥ +1.5 y |Δ| ≥ 2 bb/100**, como siempre.
  Nada se adopta con el resultado.

### 2.4 Piloto (corrido 2026-12-18, carpeta `piloto/`)

Manifiesto piloto: `benchmarks/enfrentamiento_individual_piloto_jobs.json`
(series 6,610,000/6,611,000, fuera de la serie del banco).

- **(i) Individual, C2_MUY_SUELTO vs Cash_plo5, 60 manos:**
  bloque íntegro; **140 decisiones del héroe, 0 con
  `partner_hands`** — la visión está apagada de verdad (la
  config «independientes» no inyecta compañeros y el estado
  nace sin ellos). Neto +256.52 bb/100: ruido de 60 manos, NO
  es un resultado. (Antes del apartado de las 00:12 corrió
  también un bloque piloto de EQUILIBRADO con el mismo
  resultado de arnés — 126 decisiones, 0 con `partner_hands`;
  queda solo como evidencia de arnés, el modelo ya no está en
  el diseño.)
- **(ii) Liga C2, sesión 0 piloto, 42 manos:** **617
  decisiones, 0 con `partner_hands`**; asientos
  [BASE, SUELTO, MSU, BASE, SUELTO, MSU] (2 por modelo,
  rotación correcta); reconciliación por asiento exacta y
  **mesa suma 0.00**; recargas y stacks persistentes
  operativos. Costo bajo contención (3 bancos activos): 137 s
  / 42 manos ≈ 3.3 s/mano con 6 asientos cerebro; el costo
  real se medirá al lanzar sin contención.

### 2.5 Estado

**PREPARADO Y VERIFICADO POR PILOTO. NO LANZADO.** El
lanzamiento espera el cierre de los bancos activos (pisos
B1, inversión B3, validación de torneo) y la orden del chat
principal; el comando exacto (unidad systemd transitoria,
rutas absolutas) está en
`benchmarks/enfrentamiento_individual_runs/LANZAMIENTO.md`.

## PARTE 3 — RESULTADOS DEL BANCO (cerrado 2026-12-18 13:37 CST)

Banco lanzado el 2026-12-18 06:49 por el chat principal tras
el cierre de B1/B3/torneo/capa. Cierre verificado por la
vigilancia el 2026-12-18 13:47: conductor terminó normal
(«FIN unidades=120 fallos=0», 13:37), conteos en disco
**96/96 individuales** (32 por modelo) y **24/24 liga**.
Agregación corrida por la vigilancia con el comando exacto
del LANZAMIENTO (`aggregate_individual.py`, exit 0);
resumen en
`benchmarks/enfrentamiento_individual_runs/resumen_individual.json`.
Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100. **Nada se adopta.**

### 3.1 Individual contra el campo PPL (30,720 manos/modelo)

| Modelo | Neto (bb/100) | z vs 0 | Pareado vs los otros dos | z |
|---|---|---|---|---|
| C2_BASE | −30.99 ± 10.01 | −3.09 | +6.06 ± 12.71 | +0.48 |
| C2_SUELTO | −25.49 ± 11.09 | −2.30 | +14.31 ± 8.42 | **+1.70** |
| C2_MUY_SUELTO | −48.60 ± 20.27 | −2.40 | −20.37 ± 17.56 | −1.16 |

- Los tres pierden contra el campo jugando solos, con firma
  contra cero los tres: la pérdida es del cerebro común, no
  del formato de equipo.
- En el pareado entre modelos **solo firma C2_SUELTO como el
  menos malo en solitario** (+14.31, z +1.70). C2_MUY_SUELTO
  es el peor en solitario (−48.60) pero su desventaja pareada
  no firma (z −1.16).

### 3.2 Liga interna C2 (24 sesiones, suma cero entre ellos)

| Modelo | Neto (bb/100) | z vs 0 |
|---|---|---|
| C2_BASE | −30.57 ± 30.12 | −1.01 |
| C2_SUELTO | −130.62 ± 20.93 | −6.24 |
| C2_MUY_SUELTO | +161.20 ± 36.51 | +4.41 |

- Dentro de la familia, C2_MUY_SUELTO domina con firma y
  C2_SUELTO es el peor con firma — lo contrario de su orden
  contra el campo. Es un efecto de emparejamiento entre
  marchas (la liga es suma cero entre hermanos), NO habilidad
  contra el campo: el mismo C2_MUY_SUELTO es el peor de los
  tres en solitario contra PPL (§3.1).

### 3.3 Valor del equipo (real del trío − suma individual, cruce del agregador)

| Modelo | Valor medio (bb/100) | z | Tríos |
|---|---|---|---|
| C2_BASE | −51.42 ± 12.98 | **−3.96** | 6 |
| C2_SUELTO | −16.66 ± 22.43 | −0.74 | 6 |
| C2_MUY_SUELTO | +13.93 ± 18.72 | +0.74 | 6 |

- **El equipo le cuesta a C2_BASE con firma en contra**
  (−51.42, z −3.96): sus tríos rinden peor que la suma de
  sus asientos en solitario. Para C2_SUELTO y C2_MUY_SUELTO
  el valor del equipo no firma en ningún sentido.

### 3.4 Veredicto

Ninguna marcha gana al campo ni sola ni en equipo; la
corrección sigue siendo el cerebro común. C2_SUELTO es el
mejor en solitario (firma pareada) y el peor entre hermanos;
C2_MUY_SUELTO gana la liga interna pero es el peor contra
el campo; jugar en equipo resta con firma solo en los
tríos con C2_BASE. **Nada se adopta; ninguna marcha se
retira con este banco** — cualquier decisión es del
Ingeniero.
