# Banco de LLAMADAS DELGADAS (thin calls) — resultado

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 («marchas forzadas,
muchas pruebas»). **Origen:** auditoría de fugas 2026-12-13
(`plo6-engine/docs/auditoria_fugas_2026-12-13.md`), candidata 1.

**Veredicto: NO FIRMA.** Δ pareado **+4.22 ± 3.37 bb/100,
z +1.25** — supera el piso de efecto (|Δ| ≥ 2) pero no la vara
de firma (z ≥ +1.5). El knob queda en el código **apagado**
(default 0.0); **nada se adoptó ni se encendió.**

---

## 1. La candidata y la puerta (verificación en código)

La auditoría midió en manos reales (corte 2026-12-08): CALLs con
margen equity − pot odds de 0 a 0.10 perdieron −5,136 fichas
(n=65, z −1.75); margen negativo −3,149 (n=71, z −1.36); margen
≥ 0.10 plano.

**Verificación de la «puerta compartida»:** la puerta de
continuación postflop de `brain.Policy.decide` (margen compuesto
= `safety_margin` + desplazamiento por posición + memoria de
subidas, comparado como `equity ajustada ≥ pot odds + margen`)
SÍ es compartida por PLO5, PLO6 board sencillo, doble board
(`db_brains` importa `Policy` de `brain`) y Omaha torneo
(`tournament_brain` importa de `brain`). **Hold'em NO la
comparte:** tiene su propia puerta en
`holdem_brain.decide_holdem` con su propia `HoldemPolicy`. La
frase de la auditoría («compartida por PLO5, PLO6, doble board
y Hold'em») es correcta en 3 de 4: el knob de este banco no
toca Hold'em.

**Knob nuevo:** `Policy.cont_call_margin_floor` (default 0.0).
Si vale > 0, el margen de continuación **postflop** compuesto no
puede quedar por debajo del piso: `margin = max(margin, piso)`.
Solo postflop — el preflop tiene su puerta relativa y su frente
sigue congelado (orden 2026-11-10; la continuación preflop
pagando es la candidata 3 de la auditoría, que requiere palabra
expresa aparte y NO se midió aquí). La guarda es `> 0.0`: en
0.0 el código no entra y la identidad es exacta.

**Identidad probada antes de correr:**
- `tests/test_cont_call_margin_floor.py`: 5 tests (default 0.0
  en Policy y en las tres marchas; identidad en 0.0 postflop y
  preflop; el piso 0.10 convierte un CALL de margen 0.030 en
  FOLD con margen aplicado 0.100; un piso bajo el margen
  compuesto no alivia nada).
- Identidad a nivel de bloque: bloque de 120 manos TC-OFF vs
  TC-CERO (knob presente en 0.0): `records` y sidecar de
  decisiones **bit a bit idénticos** (directorio
  `benchmarks/llamadas_identidad/`).

## 2. Diseño (declarado antes de correr)

- Árbol: `cerebro-paquete2`, arnés de semillas A-186 (puro).
- Serie fresca **3,500,000** (usadas: 2,100,000 / 2,400,000 /
  2,600,000 / 2,700,000 / 3,100,000 / 3,200,000 / 3,300,000 /
  3,400,000 — sin colisión).
- Marcha **C2_BASE** tal cual está adoptada hoy (con el freno
  ESP encendido en BASE desde 2026-12-13).
- Brazos: **TC-OFF** (sin sobrescritura) vs **TC-ON**
  (`cont_call_margin_floor = 0.10`).
- Campo: los 8 perfiles PPL de los bancos del freno
  (Cash, FastFred, MTT-SNG, NIT, Raise_Pot_Cash, Raise_Pot_VPIP,
  SAT, VPIP de PLO5), 60 sims por decisión, ciegas 0.5/1,
  stacks 100 bb, sin rake.
- **16 bloques × 960 manos por brazo** = 8 perfiles × 2 bloques,
  15,360 manos por brazo, pareadas por semilla
  (semilla = 3,500,000 + índice_perfil×1000 + bloque).
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100.
- Conductor idempotente con checkpoints en disco bajo el árbol
  del proyecto (`benchmarks/drive_llamadas.py` +
  `llamadas_jobs.json`; bloques en `benchmarks/llamadas_runs/`),
  nunca en /tmp (lección A-196). Corrió con paralelismo 2,
  compartiendo CPU con los bancos paralelos del día. Cierre:
  **32/32 unidades, 0 fallos.**
- Grabadora de decisiones por bloque (sidecar `.decisions.json`):
  calle, acción, equity cruda y ajustada, pot odds, margen
  aplicado y delta de la mano — para el corte por margen, no
  solo el neto.

## 3. Resultado

Niveles (media de celdas, bb/100): TC-OFF **+3.56 ± 16.95**;
TC-ON **+7.78 ± 16.61** (n=15,360 por brazo).

**Δ pareado por mano (TC-ON − TC-OFF): +4.22 ± 3.37 bb/100,
z +1.25**, 15,360 manos pareadas, 16 celdas. Por celda el signo
es mixto (VPIP +20.2/+21.4 en ambos bloques; FastFred −12.2/−2.2;
el resto disperso alrededor de cero): la dirección es positiva
pero el ruido manda. **No firma.**

## 4. El corte por margen (lo que pedía la auditoría)

CALLs postflop por bucket de margen (equity ajustada − pot
odds; neto = delta de la mano atribuido a la decisión, la
convención de la auditoría — una mano con varios calls aporta
a cada bucket que tocó; n = decisiones):

| Bucket | TC-OFF n | TC-OFF neto (bb) | TC-ON n | TC-ON neto (bb) |
|---|---:|---:|---:|---:|
| < 0 | 0 | 0.0 | 0 | 0.0 |
| **0–0.10** | **172** | **−1,637.2** | **2** | **+4.7** |
| 0.10–0.25 | 766 | −5,502.1 | 759 | −5,405.3 |
| ≥ 0.25 | 183 | −609.1 | 174 | −21.6 |
| Total calls postflop | 1,121 | | 935 | |

- El comportamiento es el diseñado: el piso **elimina casi por
  completo** el bucket 0–0.10 (172 → 2 calls; los 2 restantes
  entran por rutas expresas ajenas a la puerta principal) y
  reduce los calls postflop totales en 186.
- El bucket < 0 viene **vacío en ambos brazos**: en el
  laboratorio la puerta nunca paga con equity ajustada bajo pot
  odds; los calls de margen negativo de la muestra real no se
  reproducen con esta definición de margen (equity ajustada) —
  en vivo la equity registrada y las rutas de alivio (p. ej.
  alivio por proyecto en DB) pueden producirlos. Se declara
  como límite de comparabilidad, no como refutación.
- **Corte pareado del spot:** en las 169 manos donde TC-OFF pagó
  postflop con margen 0–0.10, TC-ON foldeó en 167 (y chequeó de
  vuelta en 2); el Δ de neto en esas manos fue **+3.83 bb por
  mano ± 3.06 (z +1.25)** — positivo, en la misma magnitud que
  el Δ global, y tampoco firma por sí solo.
- Secundario (candidata 4 de la auditoría): W$SD del héroe
  10.2% (OFF, 4,940 manos mostradas) → 9.8% (ON, 4,836): sin
  mejora; el piso no firma tampoco por esa vía.

## 5. Estado final

- `cont_call_margin_floor` queda en `brain.Policy` con default
  **0.0 (apagado)** en todas las marchas; verificado por tests.
- Suite tocada tras el banco: `test_cont_call_margin_floor.py`
  + `test_freno_resubida.py` + `test_arnes_semillas_a186.py`:
  **22 passed + 8 subtests, 0 fallos.**
- Artefactos: `benchmarks/run_llamadas_bench.py`,
  `drive_llamadas.py`, `aggregate_llamadas.py`,
  `llamadas_jobs.json`, `llamadas_runs/` (32 bloques + sidecars),
  `llamadas_resumen.json`, `llamadas_drive.log`.
- Todo en local. Nada adoptado, nada encendido, nada desplegado.
  Si el Ingeniero quiere re-medir con más bloques (la señal es
  positiva pero ruidosa: z +1.25 con n=15,360), la serie y el
  diseño quedan listos para extender; la decisión es suya.

---

## 6. EXTENSIÓN (2026-12-15) — el pooled FIRMA

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 22:47 («Lanza los
bancos de las mejoras de las autopsias»). Mismo diseño que el
banco original, sin tocar la candidata: TC-OFF vs TC-ON (piso
0.10), marcha C2_BASE, 8 perfiles PPL, bloques de 960 manos,
60 sims, arnés A-186. **Serie fresca 4,400,000**; bloques
NUEVOS 2–5 por perfil = **32 bloques nuevos por brazo** (el
doble de los 16 originales), 30,720 manos nuevas por brazo.
Cierre de datos: **64/64 unidades, 0 fallos** (06:16 CST).
Diseño y relanzamiento: `benchmarks/llamadas_ext_runs/
LANZAMIENTO.md`.

**Integridad verificada ANTES de agregar (ojo A-197/A-198):**
los 64 archivos de bloque de la extensión cubren exactamente
los 8 perfiles × 2 brazos × bloques 2–5, sin duplicados ni
huecos; cada bloque trae `llamadas_meta.gear = C2_BASE` (el
nombre de archivo no lleva la marcha — defecto latente del
corredor — pero el manifiesto es de una sola marcha y el dato
interno lo confirma bloque a bloque), 960 manos y 960 records,
semilla = 4,400,000 + índice_perfil×1000 + bloque, 60 sims, y
su sidecar de decisiones presente y no vacío. El original
también re-verificado: 32/32 con la misma vara. **El cierre
es completo; no hubo saltos falsos.**

**Desviación declarada de la agregación:** el primer intento
pooled produjo una agregación vacía porque los enlaces del
directorio combinado se crearon con rutas relativas resueltas
desde el directorio equivocado (1 enlace colgante, 0 bloques
leídos). Se reconstruyó con enlaces absolutos (192 archivos:
96 bloques + 96 sidecars) y la agregación corrió válida; los
totales pooled cuadran al centavo contra original + extensión
(bucket 0–0.10 OFF: 172 + 304 = 476 calls; neto −1,637.2 +
−2,939.2 = −4,576.4 bb; manos del spot: 169 + 300 = 469).

### 6.1 Extensión sola (32 bloques/brazo, 30,720 manos/brazo)

Niveles (media de celdas, bb/100): TC-OFF **−10.05 ± 12.21**;
TC-ON **−5.31 ± 12.06**.

**Δ pareado por mano (TC-ON − TC-OFF): +4.73 ± 1.85 bb/100,
z +2.56** — la extensión sola ya supera la vara completa
(z ≥ +1.5 y |Δ| ≥ 2). Corte del spot 0–0.10: en las 300 manos
donde TC-OFF pagó postflop con margen 0–0.10, TC-ON foldeó en
291 (chequeó 5, pagó 2, subió 2); Δ en esas manos **+4.98 bb
por mano, z +2.66**. W$SD: 10.9% → 10.7%, sin mejora (misma
salvedad del banco original).

### 6.2 Pooled original + extensión (48 bloques/brazo, 46,080 manos/brazo)

Niveles: TC-OFF **−5.51 ± 9.91**; TC-ON **−0.95 ± 9.77**.

**Δ pareado por mano: +4.56 ± 1.67 bb/100, z +2.73**,
46,080 manos pareadas, 48 celdas. **Supera la vara: FIRMA.**

Corte por margen pooled (CALLs postflop; neto = delta de la
mano atribuido a la decisión, convención de la auditoría):

| Bucket | TC-OFF n | TC-OFF neto (bb) | TC-ON n | TC-ON neto (bb) |
|---|---:|---:|---:|---:|
| < 0 | 0 | 0.0 | 0 | 0.0 |
| **0–0.10** | **476** | **−4,576.4** | **12** | **+32.1** |
| 0.10–0.25 | 2,355 | −14,864.3 | 2,327 | −13,726.6 |
| ≥ 0.25 | 545 | −360.2 | 528 | +487.8 |
| Total calls postflop | 3,376 | | 2,867 | |

- El mecanismo es el diseñado, ahora con 3× muestra: el piso
  elimina el bucket 0–0.10 casi por completo (476 → 12 calls;
  los 12 restantes entran por rutas expresas ajenas a la
  puerta principal) y reduce los calls postflop totales en
  509. El bucket < 0 sigue vacío en ambos brazos (mismo
  límite de comparabilidad declarado en el banco original).
- **Corte pareado del spot pooled:** en las 469 manos donde
  TC-OFF pagó postflop con margen 0–0.10, TC-ON foldeó en 458
  (chequeó 7, pagó 2, subió 2); Δ de neto en esas manos
  **+4.57 bb por mano ± 1.63 (z +2.81)** — el efecto vive
  donde la candidata decía que vivía.
- Honestidad por celda: el signo sigue mixto. FastFred es
  negativo en sus 6 celdas pooled (−12.2 a −0.05) y MTT-SNG
  y SAT quedan ~planos; el Δ lo cargan Cash (+19.6/+42.5/
  +25.8/+30.5 en los bloques nuevos), VPIP y NIT. La firma
  es del conjunto pareado, no de cada perfil.
- Secundario: W$SD pooled 10.7% (OFF, 14,764 manos mostradas)
  → 10.4% (ON, 14,487): sin mejora; la firma no viene por
  esa vía, igual que en el banco original.

### 6.3 Veredicto final del frente

| Lectura | Δ (bb/100) | z | Contra la vara |
|---|---:|---:|---|
| Original (15,360 manos/brazo) | +4.22 ± 3.37 | +1.25 | NO FIRMA |
| Extensión sola (30,720 manos/brazo) | +4.73 ± 1.85 | +2.56 | FIRMA |
| **Pooled (46,080 manos/brazo)** | **+4.56 ± 1.67** | **+2.73** | **FIRMA** |

**VEREDICTO FINAL DEL FRENTE: FIRMA** — con el pooled como
lectura que manda, el piso `cont_call_margin_floor = 0.10`
supera la vara completa (z +2.73 ≥ +1.5 y |Δ| +4.56 ≥ 2).
El veredicto original de la sección de cabecera («NO FIRMA»
con n=15,360) queda como registro histórico de la primera
lectura; no se borró ni se alteró.

**Nada se adoptó:** verificado por ejecución al asentar —
`Policy.cont_call_margin_floor = 0.0` (default en
`brain.py`, guarda `> 0.0`) y 0.0 en las tres marchas
(C2_BASE, C2_SUELTO, C2_MUY_SUELTO); `tests/
test_cont_call_margin_floor.py`: 5 passed. Encender el piso
en 0.10 es **decisión del Ingeniero**, que se le presenta
con estas tres lecturas; este asentamiento no la ejecuta.

Artefactos de la extensión: `benchmarks/llamadas_ext_jobs.json`,
`benchmarks/llamadas_ext_runs/` (64 bloques + sidecars),
`benchmarks/llamadas_ext_resumen.json`,
`benchmarks/llamadas_pooled_runs/` (enlaces a ambos runs) y
`benchmarks/llamadas_pooled_resumen.json`. Todo en local.
