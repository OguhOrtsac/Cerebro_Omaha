# Banco de CALLS DE TURN en PLO5 — diseño, candidata y resultado

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 23:55 («Tú elige
las opciones como tú creas conveniente, ahora eres más experto
en esto que yo»): la elección de bancos quedó delegada y el
agente principal eligió esta candidata como la nº 1 del
re-análisis de ligas. **Origen:** `docs/reanalisis_ligas_2026-12-14.md`,
candidata 1.

**Veredicto: PENDIENTE** (el banco se declara con este
documento y quedó **lanzado el 2026-12-15 ~00:29 CST** como
unidad systemd transitoria `turn-plo5-vigilancia`, verificado
activo con la primera unidad en CPU; el veredicto se asienta
al cierre en la §5).
El knob queda en el código **apagado** (default 0.0) pase lo
que pase; **nada se adopta ni se enciende con este banco.**

---

## 1. El corte, reproducido antes de proponer

Bucket de la liga de cash PLO5 (24 sesiones, 10,080 manos por
modelo): manos donde el modelo hizo ≥ 1 CALL en turn; neto =
delta de la mano completa atribuido al bucket (la convención
de la auditoría); z = media entre sesiones del neto por 100
manos ÷ su error estándar. Script:
`benchmarks/turn_corte_repro.py`.

**Totales: coinciden exactos con el re-análisis** — 1,679
manos en el bucket y −62,585 bb sumadas entre los 6 modelos.
El bucket es el mismo; lo que difiere es el reparto por modelo,
porque el re-análisis usó atribución de asiento FIJA (el
modelo = el entrante nº del asiento, sin rotación) — la misma
discrepancia que la cuadrilla del banco de river DB encontró
y asentó en `docs/banco_river_db_resultado.md` §1, y que
afecta a todos los cortes por modelo de ese documento.

Esta reproducción usa la atribución CORRECTA: la rotada
(`models_by_seat` que el propio corredor de la liga grabó en
cada sesión), **reconciliada contra `per_model` y los
`records` por asiento en las 24 sesiones de PLO5: 0
discrepancias** (la suma de deltas por asiento iguala al
centavo el neto `per_model` del modelo sentado ahí). Con esa
atribución el reparto es:

| Modelo | n | Neto (bb) | bb/100 | z |
|---|---:|---:|---:|---:|
| C2_MUY_SUELTO | 332 | −22,066 | −218.9 | **−7.53** |
| EQUILIBRADO | 287 | −13,633 | −135.2 | **−4.46** |
| AGRESIVO | 331 | −13,347 | −132.4 | **−4.15** |
| SEGURO | 272 | −8,784 | −87.1 | **−2.89** |
| C2_SUELTO | 229 | −2,673 | −26.5 | −1.62 |
| C2_BASE | 228 | −2,081 | −20.6 | −1.62 |

La conclusión del re-análisis se sostiene y sale más nítida:
**los 6 modelos pierden en el bucket de calls de turn** (todos
en negativo, z de −1.62 a −7.53), incluidos EQUILIBRADO, el
ganador de la variante. El reparto del re-análisis (n 246–290
y netos −7.6k a −13.5k en todos) queda corregido aquí: era el
artefacto de la atribución fija. **Contraste con river DB:**
allá la corrección de atribución movió la señal entre modelos
(CEREBRO_2 pasó de z −2.75 a ≈0 y la señal fuerte resultó ser
C2_MUY_SUELTO); aquí la corrección NO desarma la candidata —
la fuga sobrevive en los 6 modelos y la señal más fuerte es
también C2_MUY_SUELTO (z −7.53) — así que el alcance del
banco (los 6 modelos del corte) se mantiene como se declaró.
Sesgo de selección declarado (el mismo del re-análisis §1):
pagar en turn implica enfrentar apuesta; la lectura válida es
la uniformidad entre modelos, y la firma la da el banco
pareado, no este corte.

## 2. La candidata y su valor (declarados ANTES de correr)

**Knob nuevo:** `Policy.turn_call_margin_floor` (default 0.0).
Si vale > 0, **solo en turn y solo con `to_call > 0`** el
margen de continuación postflop compuesto (safety_margin +
posición + memoria de subidas, ya compuesto con el piso
general) no puede quedar por debajo del piso:
`margin = max(margin, piso)`. Solo convierte CALL en FOLD por
la puerta de continuación existente. **No toca** flop ni
river, no toca la puerta de raise, no toca el check sin
apuesta enfrente, no toca el preflop (frente congelado), y no
toca `cont_call_margin_floor` (sigue en 0.0; su extensión
corre aparte).

**Valor ON: 0.15 — justificado con el corte, no copiado del
0.10 de llamadas delgadas.** Evidencia de los sidecars TC-OFF
del banco de llamadas delgadas (C2_BASE, 15,360 manos, con
equity/margen por decisión; misma corrida de reproducción,
parte B):

- El margen compuesto que hoy se aplica en turn tiene mediana
  **0.060** (p75 0.090, máx 0.110): la puerta de turn pide lo
  mismo que la de flop pese a que queda una sola calle por
  realizar y el bote ya creció.
- Por banda de valor v = equity ajustada − pot odds, los calls
  de turn (n=599, neto −2,314 bb): v∈[0.05,0.10): −1.11
  bb/call (n=93); **v∈[0.10,0.125): −5.55 (n=61);
  v∈[0.125,0.15): −5.18 (n=79)** — la peor banda de turn
  empieza donde el piso de llamadas delgadas termina;
  v∈[0.15,0.175): −2.29 (n=73); v∈[0.175,0.20): −0.24 (n=66),
  ya plana.
- Un piso de **0.10** mataría solo el 16% de los calls de turn
  (los de neto casi plano, −1.11/call) y dejaría intacta la
  banda [0.10, 0.15), que concentra −747 bb. Un piso de
  **0.20** foldearía el 62% de los calls y la banda adicional
  que corta ([0.175, 0.20)) es plana: sin ganancia descriptiva.
- **0.15** corta las dos bandas negativas bajo él (233 calls,
  −850 bb atribuidas) y se detiene antes de la banda plana.
  Es ~2.5× el margen típico aplicado hoy en turn (0.060).

Caveat honesto: el neto por banda es atribuido a la mano
completa y carga el sesgo de selección del bucket; sirve para
elegir el valor a medir, no como veredicto. El veredicto lo da
el Δ pareado del banco.

## 3. Alcance exacto (quién comparte la perilla y quién entra)

La puerta de continuación postflop de `brain.Policy.decide`
es compartida por PLO5, PLO6 board sencillo, doble board
(`db_brains` importa `Policy` de `brain`) y Omaha torneo
(`tournament_brain` importa de `brain`). Hold'em NO la
comparte (puerta propia en `holdem_brain`).

**Entran al banco** — los 6 modelos del corte PLO5 de la liga,
tal cual están adoptados hoy:
- SEGURO, EQUILIBRADO, AGRESIVO (`brain.PROFILES`).
- C2_BASE, C2_SUELTO, C2_MUY_SUELTO
  (`cerebro2_variantes.GEARS`; C2_BASE/SUELTO con el freno ESP
  encendido desde las adopciones 2026-12-13).

**No entran, declarado:**
- CEREBRO_1 y CEREBRO_2: comparten la `Policy` vía `db_brains`,
  pero su variante es doble board y este banco es de PLO5 de
  un board. El bucket de turn en PLO5DB también pierde (dato
  del re-análisis) y queda como **extensión declarada**, no
  medida aquí — espejo de cómo la autopsia C2 trató su corte DB.
- El cerebro de torneo: comparte la `Policy`, pero es torneo;
  el corte es de cash PLO5.
- Hold'em: no comparte la puerta; su fuga de calls es el banco
  de autopsia Hold'em en curso (margen 0.12).

## 4. Diseño (declarado antes de correr)

- Árbol: `cerebro-paquete2`, arnés de semillas A-186 (puro).
- Serie fresca **4,600,000** — verificada libre en disco
  (ningún jobs, corredor ni documento la usa). Usadas:
  2,100,000 / 2,400,000 / 2,600,000 / 2,700,000 / 3,100,000 /
  3,200,000 / 3,300,000 / 3,400,000 / 3,500,000 / 3,600,000
  (+3,650,000 espejo) / 3,800,000 / 3,900,000 / 4,000,000 /
  4,100,000 / 4,200,000 / 4,300,000 / 4,400,000.
  **4,500,000 está RESERVADA** para la extensión DB de la
  autopsia C2 (asentado en su documento) y NO se usa aquí.
- Brazos: **TN-OFF** (sin sobrescritura) vs **TN-ON**
  (`turn_call_margin_floor = 0.15`).
- Campo: los 8 perfiles PPL de los bancos previos (Cash,
  FastFred, MTT-SNG, NIT, Raise_Pot_Cash, Raise_Pot_VPIP, SAT,
  VPIP de PLO5), 60 sims por decisión, ciegas 0.5/1, stacks
  100 bb, sin rake.
- **96 unidades** = 6 modelos × 8 perfiles × 2 brazos × 1
  bloque de 960 manos: **7,680 manos por modelo y brazo,
  46,080 manos por brazo agrupadas**. Semilla =
  4,600,000 + índice_perfil×1000 + bloque, idéntica entre
  modelos y brazos (pareo completo por cartas, como la
  autopsia C2 pareó sus marchas).
- Vara: **z ≥ +1.5 y |Δ| ≥ 2 bb/100** sobre el Δ pareado
  agrupado (media de los Δ por modelo); por modelo como
  lectura secundaria.
- Cortes obligados por brazo (del sidecar de decisiones):
  corte de calls de turn por modelo — manos con ≥ 1 CALL en
  turn (n y neto), decisiones CALL de turn y, en TN-ON,
  decisiones donde el piso aplicó; y el neto total pareado.
  Más el corte pareado del spot (manos donde TN-OFF pagó en
  turn: Δ en esas manos y última acción de turn en TN-ON).
- Conductor idempotente con checkpoints en disco bajo el
  árbol del proyecto (`benchmarks/drive_turn.py` +
  `turn_jobs.json`; bloques en `benchmarks/turn_runs/`),
  nunca en /tmp (lección A-196). Corre con paralelismo 1,
  compartiendo CPU con los otros 4 bancos en curso.
  Agregación: `benchmarks/aggregate_turn.py`.

**Identidad probada antes de correr:**
- `tests/test_turn_call_margin_floor.py`: **9 tests verdes**
  (default 0.0 en Policy, en los tres perfiles vivos y en las
  tres marchas C2; identidad en 0.0 en turn y flop; el piso
  0.15 convierte el CALL de turn del spot medido — valor
  ~0.109, margen 0.030 — en FOLD con margen aplicado 0.150;
  con 0.10 el mismo spot sigue pagando, porque la banda de
  turn llega a 0.15; el piso no toca flop, river, turn sin
  apuesta, ni preflop; un piso bajo el margen compuesto no
  alivia nada).
- Batería vecina: `test_cont_call_margin_floor.py` +
  `test_autopsia_c2_facing_raise.py` + `test_freno_resubida.py`
  + `test_arnes_semillas_a186.py`: **29 passed + 8 subtests,
  0 fallos**.
- Identidad a nivel de bloque: bloque de 960 manos TN-OFF vs
  TN-CERO (knob presente en 0.0), modelo EQUILIBRADO contra
  Cash_plo5, semilla 4,600,000: `records` y sidecar de
  decisiones (1,716 decisiones) **bit a bit idénticos**
  (directorio `benchmarks/turn_identidad/`).

## 5. Veredicto (asentado 2026-12-15, cierre real 96/96)

**FIRMA (agrupado).** Δ pareado agrupado **+3.07 ± 1.75
bb/100, z +1.76**, sobre 46,080 manos pareadas (6 modelos ×
7,680): supera la vara declarada (z ≥ +1.5 y |Δ| ≥ 2). El
piso de turn 0.15 mejora el neto agrupado de los 6 modelos.

**Por modelo (lectura secundaria):**

| Modelo | Δ (bb/100) | z | Nivel OFF | Nivel ON |
|---|---|---|---|---|
| SEGURO | +4.93 ± 2.82 | +1.75 | −31.09 | −26.16 |
| EQUILIBRADO | +1.48 ± 3.77 | +0.39 | −8.57 | −7.09 |
| AGRESIVO | +4.02 ± 3.40 | +1.18 | +7.19 | +11.20 |
| C2_BASE | −0.94 ± 3.27 | −0.29 | −13.26 | −14.20 |
| C2_SUELTO | +1.44 ± 4.16 | +0.35 | +3.96 | +5.40 |
| C2_MUY_SUELTO | +7.52 ± 6.94 | +1.08 | +41.99 | +49.51 |

Solo SEGURO firma también en solitario (z +1.75). Cinco de
seis modelos quedan en positivo; el único negativo es
C2_BASE (−0.94, dentro del ruido, z −0.29). La firma es del
agrupado, como declaró la vara — no de cada modelo.

**Mecanismo (cortes de los sidecars):** el piso aplicó en
602–1,058 decisiones por modelo y redujo las manos con call
de turn en TN-ON frente a TN-OFF en los 6 modelos (p. ej.
SEGURO 262 → 188; C2_MUY_SUELTO 380 → 170). En el corte
pareado del spot (manos donde TN-OFF pagó en turn), la
última acción de turn en TN-ON fue FOLD en 74–210 manos por
modelo y el Δ del spot es positivo en 5 de 6 modelos (solo
C2_BASE negativo, −23.06 bb/100 del spot, z −0.29): el
efecto viene de foldear los calls marginales de turn, como
diseñó la candidata.

**Constancia del cierre falso original (anomalía A-198):**
el primer «FIN unidades=96 fallos=0» (2026-12-15 02:34) fue
FALSO — el stem del corredor no incluía el modelo y solo
habían corrido las 16 unidades de SEGURO; las 80 restantes
se saltaron como «ya existe». Corrección aplicada el mismo
día: stem con el modelo, los 16 resultados de SEGURO
renombrados a `plo5_SEGURO_*` **sin re-correrlos**
(byte-idénticos, sha256 verificado; en sus sidecars solo se
actualizó el campo `stem`), humo de EQUILIBRADO aprobado y
las 80 unidades corridas de verdad con el conductor
idempotente (con tres relanzamientos por reemplazos de VM
de por medio). Cierre real verificado en disco: 96/96,
16 por modelo, nombre y `turn_meta.model` consistentes en
los 96 archivos. Agregación: `benchmarks/turn_runs/
resumen_turn.json` (`aggregate_turn.py`).

**El knob `turn_call_margin_floor` queda en 0.0.** La firma
habilita la adopción como decisión nueva del Ingeniero; no
se enciende nada por este documento.
