# Banco de autopsia C2 — puerta de raise postflop enfrentando apuesta

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 22:47 CST («Lanza los
bancos de las mejoras de las autopsias»). Banco 1 de la serie:
la fuga común de los modelos C2 señalada por la autopsia de la
liga de cash. **Todo en local; nada adoptado ni encendido.**

## 1. El corte, cuantificado con los datos de la liga

Autopsia (`docs/liga_cash_modelos_resultado.md`, patrón p1 =
pagó/subió preflop, sin showdown, delta < 0):

| Modelo | PLO5 n | PLO5 costo | PLO5DB n | PLO5DB costo |
|---|---:|---:|---:|---:|
| C2_BASE | 1,568 | −15,611 bb | 1,014 | −5,520 bb |
| C2_SUELTO | 1,733 | −20,811 bb | 1,213 | −9,528 bb |
| C2_MUY_SUELTO | 1,054 | −7,203 bb | 708 | −3,312 bb |
| CEREBRO_2 (DB) | — | — | 949 | −4,786 bb |

Descomposición propia de esas manos sobre los sidecars de
decisiones de la liga (dinero invertido por calle y acción):

- En BASE/SUELTO el **65–66% del dinero invertido en manos p1 es
  postflop** (BASE PLO5: 10,053 de 15,158 bb; SUELTO: 13,234 de
  20,298 bb). En DB la parte postflop es 45–51%.
- Dentro del postflop de BASE/SUELTO mandan los **raises del
  héroe enfrentando apuesta**: SUELTO PLO5 subió 12,080 bb
  postflop en manos p1, de los cuales **7,934 bb fueron raises
  sobre apuesta** (flop 3,037 / turn 2,940 / river 1,957); sus
  calls postflop en esas manos son solo 1,154 bb. BASE PLO5:
  8,800 bb de raises postflop, 6,087 bb enfrentando apuesta;
  calls 1,252 bb.
- En MUY_SUELTO el postflop de p1 es minoritario (33% en PLO5,
  18% en DB) y pesa más el call (1,805 bb) que el raise (466 bb):
  su fuga p1 es más preflop que la de las otras dos marchas —
  se declara; el banco lo mide igual porque la candidata es
  postflop y su efecto en MUY_SUELTO puede ser menor.

**Conclusión del corte:** hay palanca postflop real y no es el
margen de call (ya medido: llamadas delgadas, z +1.25, no firmó)
ni la selección preflop (frente congelado, no se toca). La
palanca es la **puerta de raise postflop enfrentando apuesta**:
el héroe sube sobre apuesta con equity que no sostiene la mano
y termina foldeando sin showdown; cada raise marginal mete
dinero postflop que el fold posterior no recupera.

## 2. Candidata declarada ANTES de correr

Knob nuevo en `plo6_engine.brain.Policy`:
**`postflop_facing_raise_shift`** (default **0.0 = identidad
exacta**, guarda `!= 0.0`). Con el knob en +0.10: solo postflop
y solo con apuesta enfrente (`to_call > 0`), la puerta de raise
sube en 0.10 (`raise_threshold += 0.10`, el mismo mecanismo que
el desplazamiento del Punto 3 bomba); la subida marginal cae por
el fall-through existente a la igualada (o al fold si tampoco
pasa la puerta de continuación). **No toca** preflop, no toca
la apuesta sin apuesta enfrente (`to_call == 0`, `bet_min_equity`
intacta), no toca la puerta de continuación ni el freno de
resubida. La explicación expone el knob, si aplicó y cuánto sumó.

Brazo medido: **AC-ON** = `postflop_facing_raise_shift = 0.10`.
Brazo base: **AC-OFF** = sin sobrescritura. Brazo de identidad:
**AC-CERO** = 0.0 explícito (debe reproducir AC-OFF bit a bit).

Tests: `tests/test_autopsia_c2_facing_raise.py` (7 tests:
default apagado en Policy y en las tres marchas, identidad en
0.0 postflop/preflop, RAISE→CALL con +0.10 en el spot medido
—equity ajustada 0.635, puerta 0.55→0.65—, no toca bet sin
enfrentar, no toca preflop, no toca la puerta de continuación).

## 3. Diseño del banco (declarado antes de correr)

- **Serie 4,200,000** — DESVIACIÓN DECLARADA: la serie pedida
  4,100,000 resultó ocupada en disco por la liga de torneo
  (`benchmarks/liga_torneo_jobs.json`, `seed_base: 4100000`); se
  usa la siguiente libre, 4,200,000, verificada sin colisión en
  jobs/docs/benchmarks del árbol.
- **Alcance:** PLO5 board simple — donde el corte es mayor
  (SUELTO −20,811 bb) y el arnés es el de los bancos previos de
  la oleada. El corte de doble board queda declarado como
  extensión pendiente: este banco NO lo mide.
- **Héroe:** C2 en sus tres marchas (C2_BASE, C2_SUELTO,
  C2_MUY_SUELTO) tal cual están adoptadas hoy (freno ESP ON en
  BASE y SUELTO, OFF en MUY_SUELTO; el knob nuevo nace en 0.0 en
  las tres).
- **Campo:** los 8 perfiles PPL habituales (Cash, FastFred,
  MTT-SNG, NIT, Raise_Pot_Cash, Raise_Pot_VPIP, SAT, VPIP),
  configuración A, héroe contra 5 copias del perfil, como en los
  bancos del freno/llamadas.
- **Tamaño:** 1 bloque × 960 manos por perfil, marcha y brazo =
  7,680 manos por marcha y brazo; **23,040 manos por brazo**
  agrupadas (≥15,000 pedidos). 48 unidades. Sims 60.
  Semilla = serie + índice_perfil×1000 + bloque, idéntica entre
  brazos y marchas (pareo por mano dentro de cada marcha).
- **Vara de siempre:** firma si el Δ pareado agrupado cumple
  **z ≥ +1.5 y |Δ| ≥ 2 bb/100**. El Δ por marcha se reporta
  como lectura secundaria.
- **Cortes obligados en el veredicto:** el corte p1 por brazo y
  marcha (manos que pagaron/subieron preflop y no llegaron a
  showdown: n y neto), el conteo de raises postflop enfrentando
  apuesta por brazo (si el knob muerde) y el corte pareado del
  spot (manos donde AC-OFF subió enfrentando: Δ y qué hizo
  AC-ON en ellas).
- **Conductor:** `benchmarks/drive_autopsia_c2.py`, idempotente,
  bajo el árbol del proyecto; lanzamiento como unidad systemd
  transitoria con rutas absolutas, parallel=1 (corren otros
  bancos en paralelo). Detalle en
  `benchmarks/autopsia_c2_runs/LANZAMIENTO.md`.

## 4. Estado de lanzamiento (2026-12-14 ~23:01 CST)

- **Identidad probada antes de lanzar:** bloque de 240 manos
  (C2_BASE, Cash_plo5, semilla 4200000) AC-OFF vs AC-CERO:
  records y 432 decisiones **bit a bit idénticos**
  (`benchmarks/autopsia_c2_identidad/`).
- **Tests del knob:** `tests/test_autopsia_c2_facing_raise.py`
  7/7 PASS. Batería relevante (piso preflop, puerta DB y su
  guarda, arnés A-186, freno de resubida, freno DB Hold'em):
  **54 passed + 8 subtests, 0 fallos**.
- Avance al reportar: **1/48 unidades** en disco, servicio
  activo en CPU.
- **Banco lanzado** como unidad systemd transitoria
  `autopsia-c2-vigilancia.service`, verificada **activa** con el
  conductor en CPU sobre la primera unidad (AC-OFF, C2_BASE,
  Cash_plo5). **48 unidades** en total, parallel=1.
- Estimación de cierre: cada unidad de 960 manos tomó
  ~700–900 s en los bancos hermanos bajo contención; con
  parallel=1 y otros bancos en paralelo, el cierre es de
  muchas horas — la vigilancia lo retoma si la VM se reemplaza
  (relanzamiento idempotente documentado en LANZAMIENTO.md).

## 5. Veredicto (asentado 2026-12-15; COMPLETO el mismo día)

Agregación corrida con el agregador declarado
(`benchmarks/aggregate_autopsia_c2.py`; resumen en
`benchmarks/autopsia_c2_runs/resumen_autopsia_c2.json`). Vara:
firma si z ≥ +1.5 y |Δ| ≥ 2 bb/100 sobre el Δ pareado.

**Cierre en dos corridas (A-197):** el cierre original fue
parcial — solo corrió C2_BASE (§5.1) — y tras la corrección
A-197 del corredor (el nombre de salida ahora incluye la
marcha) se corrieron las 32 unidades faltantes de SUELTO y
MUY_SUELTO (última unidad: C2_MUY_SUELTO AC-ON, 2026-12-15
05:31 CST). Con las **48/48 unidades** en disco se regeneró el
resumen y se asentó el veredicto completo por marcha (§5.3).
**El veredicto de C2_BASE se mantuvo idéntico** contra la
agregación nueva (Δ −3.26 ± 3.36, z −0.97; niveles, cortes y
aplicaciones reproducen §5.2 al decimal): sin discrepancia.

### 5.1 DESVIACIÓN GRAVE DECLARADA: solo corrió C2_BASE

El conductor cerró con «FIN unidades=48 fallos=0», pero **32 de
las 48 unidades nunca corrieron**: sus bitácoras dicen
`[skip] … ya existe`. Causa, verificada en el código y en disco:
el nombre de salida del corredor
(`benchmarks/run_autopsia_c2_bench.py`) **no incluye la marcha**
y la semilla es idéntica entre marchas (serie + índice de
perfil × 1000 + bloque), así que el archivo de C2_BASE para un
perfil/brazo dado tiene el mismo nombre que el de C2_SUELTO y
C2_MUY_SUELTO; el salto idempotente del corredor tomó el
archivo de BASE como «ya hecho» para las otras dos marchas y
devolvió rc=0. En disco hay 16 archivos de resultado (8 perfiles
× 2 brazos), **todos con `gear: C2_BASE`** en su meta. Las
unidades que sí corrieron son las 16 de C2_BASE (300–900 s por
bloque en sus bitácoras); las 32 restantes se saltaron en el
acto.

**Consecuencia (al momento del cierre original):** el banco
quedó **INCOMPLETO por defecto del corredor**. Había veredicto
válido solo para C2_BASE; para C2_SUELTO y C2_MUY_SUELTO no
existían datos. **Esto quedó resuelto el mismo 2026-12-15:**
con la corrección A-197 aplicada al corredor (nombre de salida
con la marcha; las 16 de BASE renombradas, sin re-correr) se
corrieron las 32 unidades faltantes y el banco cerró 48/48 —
el veredicto completo está en §5.3. Esta sección queda como
registro histórico del defecto.

### 5.2 C2_BASE — NO FIRMA

| | Nivel (bb/100) |
|---|---:|
| AC-OFF | +12.27 ± 26.22 |
| AC-ON (+0.10) | +9.01 ± 26.02 |
| **Δ pareado (ON − OFF)** | **−3.26 ± 3.36 bb/100, z −0.97** (7,680 manos pareadas, 8 celdas) |

**Veredicto C2_BASE: NO FIRMA.** El Δ no cumple la vara
(z −0.97 < +1.5) y el estimador puntual es negativo; tampoco
alcanza el umbral de firma en contra (z ≤ −1.5): es un no-firma
con sesgo negativo. Por celda, el daño se concentra en FastFred
(−25.78 ± 16.30) y Cash (−10.25 ± 9.04); NIT va en positivo
(+11.08 ± 11.24) sin firmar tampoco.

Cortes obligados (C2_BASE):

- **Corte p1** (pagó/subió preflop, sin showdown, delta < 0):
  AC-OFF n=794, neto **−4,406.1 bb**; AC-ON n=779, neto
  **−4,036.4 bb**. La fuga p1 se reduce ~370 bb (−8.4%) con la
  perilla, pero la mejora no se traslada al neto total.
- **Raises postflop enfrentando apuesta:** AC-OFF 354 raises
  por 8,291.8 bb; AC-ON 177 raises por 5,289.8 bb. La perilla
  **sí muerde mecánicamente**: corta los raises enfrentando a
  la mitad en número y −36% en monto.
- **Aplicaciones de la perilla:** en AC-ON la puerta de raise
  se subió en **1,809 decisiones** postflop con apuesta
  enfrente (conteo desde los sidecars: calle ≥ 1 y
  `to_call > 0`, la condición exacta del código).
- **Corte pareado del spot** (345 manos donde AC-OFF subió
  enfrentando apuesta): Δ −72.58 ± 74.91 bb/100, z −0.97 —
  sin firma; en AC-ON la última acción postflop del héroe en
  esas manos fue RAISE 190, CHECK 75, FOLD 43, CALL 37.

**Lectura:** la candidata hace exactamente lo que fue diseñada
para hacer (menos raises marginales enfrentando apuesta, fuga
p1 menor), pero en C2_BASE eso **no se convierte en ganancia**:
el dinero ahorrado en raises que foldeaban se pierde en otra
parte (las manos convertidas a call/check no rinden lo que el
raise rendía en promedio). No se adopta; la perilla queda en
0.0.

### 5.3 Veredicto COMPLETO por marcha (48/48, tras A-197)

Δ pareado AC-ON − AC-OFF por marcha (7,680 manos pareadas y
8 celdas por marcha; vara: firma si z ≥ +1.5 y |Δ| ≥ 2):

| Marcha | AC-OFF (bb/100) | AC-ON (bb/100) | Δ pareado | z | Veredicto |
|---|---:|---:|---:|---:|---|
| C2_BASE | +12.27 ± 26.22 | +9.01 ± 26.02 | **−3.26 ± 3.36** | −0.97 | **NO FIRMA** (= §5.2, sin cambio) |
| C2_SUELTO | +4.47 ± 31.42 | +8.40 ± 31.09 | **+3.94 ± 5.19** | +0.76 | **NO FIRMA** |
| C2_MUY_SUELTO | +38.31 ± 43.40 | +50.72 ± 42.60 | **+12.41 ± 8.57** | +1.45 | **NO FIRMA** |
| **Agrupado (3 marchas)** | — | — | **+4.36 ± 3.52** | **+1.24** | **NO FIRMA** |

**Ninguna marcha firma; ninguna firma en contra tampoco**
(ningún z ≤ −1.5). MUY_SUELTO es la lectura más cercana a la
vara (z +1.45, a 0.05 del umbral, con |Δ| de sobra), pero la
vara es la vara: no firma. Por celda, FastFred es negativo en
las tres marchas (BASE −25.78, SUELTO −26.26, MUY_SUELTO
−53.41) y es el daño dominante de MUY_SUELTO fuera de las
celdas positivas grandes (VPIP +58.18, SAT +30.61).

Cortes obligados por marcha:

- **Corte p1** (pagó/subió preflop, sin showdown, delta < 0):
  - BASE: OFF n=794, −4,406.1 bb → ON n=779, **−4,036.4 bb**
    (mejora ~370 bb, −8.4%).
  - SUELTO: OFF n=884, −5,326.5 bb → ON n=867, **−4,770.4 bb**
    (mejora ~556 bb, −10.4%).
  - MUY_SUELTO: OFF n=831, −3,522.0 bb → ON n=839,
    **−3,626.0 bb** (empeora ~104 bb, +3.0%).
- **Raises postflop enfrentando apuesta** (la perilla muerde
  en las tres marchas, ~−45% en número y ~−36% en monto):
  - BASE: OFF 354 raises / 8,291.8 bb → ON 177 / 5,289.8 bb.
  - SUELTO: OFF 418 / 10,983.4 bb → ON 229 / 7,122.4 bb.
  - MUY_SUELTO: OFF 497 / 16,060.0 bb → ON 286 / 9,602.5 bb.
- **Aplicaciones de la perilla** (decisiones AC-ON postflop
  con apuesta enfrente, calle ≥ 1 y `to_call > 0`): BASE
  **1,809**, SUELTO **2,021**, MUY_SUELTO **2,234**.
- **Corte pareado del spot** (manos donde AC-OFF subió
  enfrentando apuesta):
  - BASE: 345 manos, Δ −72.58 ± 74.91 bb/100, z −0.97; última
    acción AC-ON: RAISE 190, CHECK 75, FOLD 43, CALL 37.
  - SUELTO: 407 manos, Δ +74.28 ± 97.95 bb/100, z +0.76;
    RAISE 245, CHECK 78, FOLD 45, CALL 39.
  - MUY_SUELTO: 464 manos, Δ +205.37 ± 141.73 bb/100, z +1.45;
    RAISE 303, CHECK 79, CALL 70, FOLD 12.

**Lectura completa:** el patrón de BASE se repite en SUELTO —
la fuga p1 se reduce ~10% y el mecanismo muerde igual, pero
la mejora no se convierte en Δ firmado: el dinero ahorrado en
raises marginales se pierde en otra parte. En MUY_SUELTO el
Δ puntual es el mayor (+12.41) y roza la vara sin firmarla,
con la salvedad de que su corte p1 empeora ligeramente: su
ganancia no viene de la fuga p1 que motivó el banco. Con el
agrupado en z +1.24, la candidata **no se adopta en ninguna
marcha**; la perilla queda en 0.0. Si algún día se re-mide,
MUY_SUELTO es la única marcha con caso — pero eso sería
trabajo nuevo con orden del Ingeniero.

### 5.4 Verificación de cierre

- Perilla en 0.0, verificado por ejecución: default
  `postflop_facing_raise_shift: float = 0.0` en
  `plo6_engine.brain.Policy` (brain.py:644), y las tres marchas
  de `GEARS` resuelven el campo a 0.0 al instanciarse. Ningún
  archivo de perfiles/marchas en `src/` fija la perilla (solo
  `brain.py` la menciona). Tests del knob: 7/7 PASS.
- Nada adoptado ni encendido. Cualquier adopción futura sería
  por marcha y con datos de esa marcha. (Re-verificado tras el
  completamiento: `Policy` y las tres marchas de `GEARS`
  resuelven `postflop_facing_raise_shift` a **0.0** por
  ejecución, y los tests del knob pasan 7/7.)
- **Efecto sobre §6:** la puerta de arranque de la extensión
  de doble board pedía el veredicto del banco PLO5; el
  veredicto ya es completo (tres marchas + agrupado) y
  **ninguna marcha firma** — la extensión DB no arranca sin
  orden nueva del Ingeniero. El defecto del nombre de salida
  del corredor ya quedó corregido por A-197 (incluye la
  marcha).

## 6. Extensión DOBLE BOARD — corte cuantificado y banco DISEÑADO (NO lanzado)

**Estado: DISEÑO ASENTADO, BANCO NO LANZADO.** La extensión
espera el veredicto del banco PLO5 (§5): si la candidata firma
en contra en board simple, esta extensión no corre sin orden
nueva del Ingeniero. Nada se modificó en la perilla ni en
ningún default para preparar este diseño.

### 6.1 El corte p1 en doble board, cuantificado con los datos de la liga

Misma descomposición que §1 (sidecars de decisiones de la liga
de cash, `benchmarks/liga_cash_runs/liga_plo5db_s*.json`):
dinero invertido por calle y acción dentro de las manos p1
(pagó/subió preflop, sin showdown, delta < 0). Los n y netos
reproducen exacto los de la autopsia de la liga.

| Marcha | n p1 | Neto (bb) | Invertido (bb) | Preflop | Postflop | % postflop |
|---|---:|---:|---:|---:|---:|---:|
| C2_BASE | 1,014 | −5,520.2 | 5,269.2 | 2,740.0 | 2,529.2 | 48.0% |
| C2_SUELTO | 1,213 | −9,528.4 | 9,158.9 | 4,453.3 | 4,705.6 | 51.4% |
| C2_MUY_SUELTO | 708 | −3,311.8 | 3,080.2 | 2,515.7 | 564.5 | 18.3% |
| CEREBRO_2 (ref.) | 949 | −4,786.6 | 4,533.1 | 2,487.5 | 2,045.6 | 45.1% |

(El invertido sale de los montos de decisión; el neto incluye
las ciegas forzadas, que no se registran como decisión — por
eso |neto| > invertido, igual que en el corte PLO5 de §1.)

Dentro del postflop p1 de DB, por acción:

| Marcha | Raises postflop | Raises enfrentando apuesta | % del postflop | Calls postflop |
|---|---:|---:|---:|---:|
| C2_BASE | 2,255.5 | 1,554.2 | 61.5% | 273.7 |
| C2_SUELTO | 4,353.5 | 3,038.5 | 64.6% | 352.1 |
| C2_MUY_SUELTO | 229.0 | 185.8 | 32.9% | 335.5 |
| CEREBRO_2 (ref.) | 1,792.7 | 1,109.2 | 54.2% | 252.9 |

Postflop p1 por calle (bb invertidas): BASE flop 1,107.2 /
turn 648.5 / river 773.5; SUELTO 1,797.3 / 1,331.8 / 1,576.6;
MUY_SUELTO 270.7 / 293.8 / 0.0.

**Lectura:** en DB la fuga p1 total es menor que en PLO5
(−18,360 bb entre las tres marchas contra −43,625 bb), pero la
estructura es la misma en BASE y SUELTO: ~la mitad del dinero
es postflop y ~dos tercios de ese postflop son raises del héroe
enfrentando apuesta — la misma palanca de la candidata. En
MUY_SUELTO la fuga DB es 81.7% preflop (frente congelado): su
lectura en esta extensión es secundaria, igual que en §1.
CEREBRO_2 muestra el mismo patrón pero queda **fuera de
alcance**: no es una marcha C2 de `GEARS` y el banco PLO5 no
lo midió; se asienta como observación, no como brazo.

### 6.2 Verificación por ejecución: la perilla SÍ dispara en doble board

Sonda de laboratorio (no es banco; no se asentó en
benchmarks): bloques PLO5_DB de 240 manos, héroe C2 contra
Cash_plo5 configuración A, sims 60, misma semilla scratch
OFF vs ON (`postflop_facing_raise_shift = 0.10`), con
grabadora que lee `postflop_facing_raise_shift_applied` de la
explicación de cada decisión.

| Marcha | Decisiones | Postflop enfrentando | Perilla aplicada (ON) | Raises enfrentando OFF→ON | Cambios de acción |
|---|---:|---:|---:|---:|---:|
| C2_BASE | 370 | 39 | 39/39 | 4 → 4 | 0 |
| C2_SUELTO | 419 | 54 | 54/54 | 5 → 4 | 1 RAISE→CALL (river, equity ajustada 0.590) |
| C2_MUY_SUELTO | 466–473 | 70–71 | 71/71 | 10 → 4 | 6 RAISE→CALL (equity ajustada 0.514–0.559) |

- La perilla **dispara en el 100% de las decisiones postflop
  con apuesta enfrente** en las tres marchas: el camino de
  código es el mismo `brain.decide` (la condición es
  `shift != 0.0 and to_call > 0` postflop, sin excepción para
  doble board).
- Los cambios observados son **exactamente el mecanismo
  diseñado**: RAISE→CALL por el fall-through, todos con equity
  ajustada en la banda marginal [puerta, puerta+0.10), ninguno
  preflop, ninguno a FOLD directo. En BASE no cayó ningún raise
  en la banda en 240 manos (0 cambios; sus 4 raises enfrentando
  quedaron fuera de la banda).
- **Sentido en DB, con la limitación declarada:** la puerta
  compara la equity ajustada que el propio cerebro calcula
  para doble board, así que la banda marginal se aplica sobre
  la equity DB del héroe, no sobre un board solo. La limitación
  conocida es del **campo**, no de la perilla: los perfiles PPL
  rivales evalúan solo el board 1 en DB (limitación declarada
  del banco del freno DB) — es la misma convención de la liga
  y de todos los bancos DB previos, así que la medición es
  comparable dentro de esa convención.
- La sonda es de disparo, no de resultado: los netos de 240
  manos (p. ej. MUY_SUELTO +353.8 OFF vs +199.8 ON) son ruido
  de muestra chica y **no** son veredicto de nada.

**Conclusión de la sonda:** no hay que construir nada nuevo
para medir la candidata en DB — la perilla dispara y muerde
igual que en board simple. El banco extensión usa la misma
candidata (+0.10) sin tocarla.

### 6.3 Diseño del banco extensión (declarado, NO lanzado)

- **Serie RESERVADA: 4,500,000** — verificada libre en disco
  (jobs en benchmarks llegan hasta 4,400,000 de la extensión
  de llamadas delgadas; 4,100,000 = liga de torneo, 4,200,000 =
  autopsia Hold'em y este banco PLO5, 4,300,000 = autopsia
  torneo). Semilla = serie + índice_perfil×1000 + bloque,
  idéntica entre brazos y marchas, pareo por mano dentro de
  cada marcha (arnés A-186).
- **Variante:** PLO5_DB (`Table("PLO5_DB", ...)`, héroe decide
  con `brain.decide` en modo doble board), espejo del banco
  PLO5 en todo lo demás.
- **Héroe:** C2 en sus tres marchas tal cual adoptadas (freno
  ESP ON en BASE y SUELTO, OFF en MUY_SUELTO; perilla en 0.0).
- **Brazos:** AC-OFF (sin sobrescritura) vs AC-ON
  (`postflop_facing_raise_shift = 0.10`); AC-CERO (0.0
  explícito) solo para el bloque de identidad previo al
  lanzamiento, que debe reproducir AC-OFF bit a bit.
- **Campo:** los 8 perfiles PPL habituales, configuración A
  (héroe contra 5 copias del perfil), con la limitación
  declarada de §6.2 (el intérprete PPL evalúa el board 1).
- **Tamaño:** 1 bloque × 960 manos por perfil, marcha y brazo
  = 7,680 manos por marcha y brazo; **23,040 manos por brazo**
  agrupadas; **48 unidades**; sims 60. Costo declarado: el
  bloque DB de 240 manos tomó ~3.5 min bajo contención en la
  sonda, así que el bloque de 960 rondará ~15 min y el banco
  completo es de muchas horas a parallel=1 — se lanza solo
  con la máquina libre o aceptando ese plazo.
- **Vara de siempre:** firma si el Δ pareado agrupado cumple
  **z ≥ +1.5 y |Δ| ≥ 2 bb/100**. El Δ por marcha se reporta
  como lectura secundaria.
- **Cortes obligados en el veredicto:** (a) el corte p1 por
  brazo y marcha (n, neto, y descomposición preflop/postflop
  con raises enfrentando, igual que §6.1); (b) conteo y monto
  de raises postflop enfrentando apuesta por brazo; (c) el
  corte pareado del spot: manos donde AC-OFF subió enfrentando
  apuesta — Δ y qué hizo AC-ON en ellas; (d) conteo de
  aplicaciones de la perilla por brazo (campo
  `postflop_facing_raise_shift_applied` de la grabadora).
- **Corredor a construir al lanzar (no construido hoy):**
  `benchmarks/run_autopsia_c2_db_bench.py`, espejo del de
  PLO5 usando `_run_block_plo5_db` de `run_freno_db_bench.py`
  y la misma grabadora; conductor idempotente
  `benchmarks/drive_autopsia_c2_db.py` bajo el árbol del
  proyecto, lanzamiento como unidad systemd transitoria con
  rutas absolutas, parallel=1; agregador
  `benchmarks/aggregate_autopsia_c2_db.py`; salidas en
  `benchmarks/autopsia_c2_db_runs/` con su LANZAMIENTO.md.
- **Puerta de arranque:** este banco solo se lanza cuando el
  banco PLO5 (§5) haya cerrado con veredicto asentado y el
  Ingeniero lo ordene; si la candidata firma en contra en
  PLO5, la extensión queda cancelada salvo orden expresa en
  contrario. Nada se adopta sin firma y sin su palabra.
  **Actualización 2026-12-15:** el banco PLO5 ya cerró
  completo (§5.3) y ninguna marcha firmó (agrupado z +1.24);
  la candidata no firmó en contra, así que la extensión no
  queda cancelada automáticamente, pero **sigue sin arrancar
  sin orden expresa del Ingeniero**.
