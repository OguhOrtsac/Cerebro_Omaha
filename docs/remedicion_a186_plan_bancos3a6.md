# Re-medición A-186 — plan declarado, bancos 3 a 6

Fecha: 2026-12-12. Continuación de `remedicion_a186_plan.md` (bancos 1–2).
Autorización expresa del Ingeniero Hugo Ortsac frente al aviso de riesgo:
2026-12-12 23:57 CST. Árbol único: `cerebro-paquete2`. Nada se adopta ni
se enciende. Vara general: **z ≥ +1.5 y |Δ| ≥ 2 bb/100** (torneo: 2
puntos de ROI), EE que respeta el pareo. Salidas bajo
`benchmarks/remedicion_a186/`.

## Banco 3 — Freno Omaha SUELTO (diseño original: cuadrilla B/B2)

- Corredor `run_freno_bench.py` + conductor `drive_freno.py` +
  agregador `aggregate_freno.py`, portados de `cerebro-freno-b` a
  paquete2 (verificado por ejecución: marchas C2_SUELTO y perillas del
  freno resuelven en el cerebro de paquete2; el corredor importa la
  `src/` de paquete2, arnés A-186).
- Brazos (jobs `freno_jobs_suelto.json` original): FRN-SUELTO (base,
  marcha C2_SUELTO, sin freno) contra FRN-SUELTO-ESP (`reraised_brake`
  con defaults), FRN-SUELTO-LAX (outs ≥ 6, topes 0.33/0.33) y
  FRN-SUELTO-DUR (outs ≥ 10, topes 0.20/0.20).
- Campo: 8 perfiles PLO5 (Cash, FastFred, MTT-SNG, NIT, Raise_Pot_Cash,
  Raise_Pot_VPIP, SAT, VPIP), config A, bloques 0–11, 480 manos/bloque,
  60 sims, serie 2,100,000. n pareado = 46,080 por brazo (bloques
  comunes 0–11), igual que la agregación original verificada.
  (La extensión EE original llevó la base a bloques 12–17 solo para su
  nivel; el pareado original también fue 0–11: se replica el pareado.)
- Lecturas: Δ pareado pooled y por perfil, nivel por brazo, spot D6
  (fold/call/raise, river) y neto del CALL final, como el original.
- Originales bajo salvedad: ESP Δ −9.75 ± 10.53 (z −0.93), LAX −7.82
  (z −0.74), DUR −6.39 (z −0.58); CALL final base −57.8 bb/100 contra
  −24.6/−23.7/−20.6 con freno.

## Banco 4 — Freno de torneo Hold'em (diseño original: cuadrilla E)

- `drive_holdem_sng.py` de paquete2 (motor `holdem_sng.py` con A-183 y
  A-186): 12 bloques × 20 SNG × 2 brazos (off/on), serie 2,700,000,
  60 sims, estructura y premios del diseño original (6-max, 1,000
  fichas, niveles cada 8 manos, cobran 2: 390/210).
- Unidad del EE: el bloque (12 pares de bloque), como el agregador
  original `aggregate_holdem_sng.py`. Δ en puntos de ROI.
- Original bajo salvedad: Δ +11.5 puntos, z +1.094; CALL final
  −152,001 → −39,014 fichas. Sin extensión: el diseño original no la
  declaró; si el resultado queda cerca de la vara se reporta tal cual.

## Banco 5a — Ciega chica Omaha (diseño original: cuadrilla F1)

- Perilla `preflop_sb_cheap_complete` portada a paquete2 como copia
  exacta de `cerebro-fuga` (la diferencia entre ambos `brain.py` eran
  solo los 3 bloques de la perilla; verificado por diff). Default
  False en Policy y marchas = identidad; su batería
  `tests/test_fuga_sb_preflop.py` corre en verde en paquete2.
- Brazos FUGA-OFF / FUGA-ON sobre C2_BASE, 8 perfiles, config A,
  bloques 0–11, 480 manos, 60 sims, serie 2,700,000 (la del diseño
  original de este banco), corredor `run_fuga_bench.py` y agregador
  `aggregate_fuga.py` portados de `cerebro-fuga`.
- Vara propia declarada en el diseño original: firma el corte SB
  (z ≥ +1.5 y Δ ≥ +2 por 100 manos de SB); si el total firma en
  contra (z ≤ −1.5), el veredicto es NO aunque el SB firme.
- Original bajo salvedad: SB Δ +5.43 ± 16.78 (z +0.32); total z +0.75.

## Banco 5b — BTN PLO5 (diseño original: cribado 2026-12-10)

- Mismo diseño del cribado: brazos BASE / BTNP03 / BTNM03 (el dict de
  desplazamiento conserva SB/BB +0.03; solo cambia BTN), 4 perfiles
  (VPIP, Raise_Pot_VPIP, NIT, Cash), config A, bloques 0–3, 480 manos,
  60 sims, serie 1,261,000, corredor `run_tuning_bench.py` de paquete2.
  Salida nueva en `benchmarks/remedicion_a186/btn/` (no se pisa el
  cribado original). Agregación con la misma matemática de
  `aggregate_btn_plo5.py` (combinado total y solo-BTN).
- Lectura que manda (declarada): el corte solo-BTN contra la vara;
  el total es guarda. Originales bajo salvedad: BTNP03 BTN Δ −15.9
  (z −0.64), total −23.3 (z −1.92); BTNM03 BTN Δ −3.2 (z −0.16).

## Banco 6 — Mata Ases (solo veredictos de adopción con Δ pareado)

Corredores `run_mataases_fase{2,3,4,5}.py` portados de plo6-engine a
paquete2/benchmarks (resuelven `src/` por ruta relativa al archivo:
en paquete2 apuntan al arnés corregido). Unidad del EE: el bloque,
como en los agregados originales. Queda fuera, con causa: Fase 1
(mundo real/autopsias descriptivas, sin Δ de adopción), auditorías y
calibraciones (descriptivas), capas de lectura/farol sin banco de
adopción propio cerrado, y el estudio v2 (previo al preset v3).

1. **Fase 2 — margen de pago en calle final** (`cond_call_margin`
   0.04/0.08 contra 0.00): configs solo y trío, 12 bloques × 200
   manos por brazo-config, semillas 984000–984011. Original: ningún
   margen firmó (solo M008 z +0.88; trío M004 z +1.08, M008 z +1.07).
2. **Fase 3 — puerta D a mesa corta** (ABCD contra ABC): solo4 y
   solo3, 12 bloques × 200 por brazo, serie del corredor (966000).
   Original: solo4 Δ +1,063.6/100 (z +1.26), solo3 −1,014.3 (z −0.80);
   no firmó, puerta OFF.
3. **Fase 4 — el voto** (VCAND contra V0; REPARTO solo descriptivo):
   4 configs (solo7, trio7, solo4, solo3) × 12 bloques × 200,
   semillas 960000–960011. Original: VCAND − V0 = 0.0 exacto
   (identidad estructural: 1 voto pivotal en 9,600 manos).
   **Declaración split_margin_fraction:** el brazo VCAND SÍ toca la
   perilla (margen candidato +0.20); se corre con el signo tal como
   está implementado — la corrección del signo NO está autorizada
   (decisión pendiente del Ingeniero) y el preset adoptado
   EQUILIBRADO (0.0) es inmune. V0 no la toca.
4. **Fase 5 — tamaños y sims** (F033, DOCT, S60, S60C contra CTRL):
   solo, mesa de 7, 12 bloques × 200 por brazo, semillas
   955000–955011. Original: F033 z −0.39, DOCT z −0.83, S60 z +0.10,
   S60C z +0.24; nada firmó.

Sin extensiones en el banco 6: los diseños originales cerraban la
candidata si el cribado no firmaba («reabrir exigiría una razón
nueva»); la re-medición replica el cribado, no lo extiende.

## Adenda banco 6 (2026-12-13, corrección de alcance de la preparación)

El alcance del banco 6 queda sustituido por el inventario de
`docs/remedicion_mataases_prep.md`: se re-miden A1 (cribado v3 serie
997000 + validación fresca 988000), A2 (libro 974000 y libro+volteo
973000), B1 (candidata E, 976000), B2 (Fase 2), B3 (Fase 3 puerta D),
B4 (Fase 4 voto) y B5 (Fase 5). Total: 624 bloques / 124,800 manos.
Orden interno: A1 → A2 → B1 → B2 → B3 → B4 → B5. Verificaciones
hechas por el coordinador antes de correr: corredores portados a
paquete2/benchmarks con salidas redirigidas a
`benchmarks/remedicion_a186/mataases/<banco>/`; guarda `_BASE_V3`
presente en el corredor del cribado con los cuatro interruptores en
False; `margen_candidata.json` (+0.20) en su sitio para B4.
split_margin_fraction: solo la toca VCAND (B4), signo sin corregir.
