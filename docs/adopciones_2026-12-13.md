# Adopciones 2026-12-13 — paquete cerebro-paquete2

Delegación expresa del Ingeniero (2026-12-13 09:54 CST): Chessai
decide las adopciones según el mejor análisis y lo que dé más
ganancias, con los números limpios de la re-medición A-186
(`docs/remedicion_a186_resultados.md`). Este documento asienta
qué se encendió, dónde, con qué número firmado, y qué sigue
apagado y por qué. TODO EN LOCAL: nada se subió ni se desplegó.

## Fase 0 — Espera del banco 6 (Mata Ases)

No se editó código ni defaults mientras el banco 6 corrió en
este árbol. Cierre verificado en disco y por procesos el
2026-12-13: 648 bloques (624 del diseño + 24 CTRL de la Fase 5
que la preparación omitía), conservación=True en todos, sin
procesos vivos, y la sección «Banco 6» asentada por el
coordinador de la re-medición en
`docs/remedicion_a186_resultados.md` (línea 200). Incidente del
propio banco, ya asentado ahí: el brazo fase5 S60C de trío se
corrió con su invocación correcta (`--series validacion
--config trio`, serie 955100), 12/12.

## Fase 1 — Defaults aplicados

### 1. F2 ENCENDIDO — ruta Hold'em = cerebro propio + F2

- Dónde: `src/plo6_engine/holdem_brain.py`, `HOLDEM_PROFILES`:
  los tres perfiles vivos (SEGURO, EQUILIBRADO, AGRESIVO) llevan
  `stack_commit_equity_discount = 0.20`.
- Por qué ahí y no en la clase: el default de `HoldemPolicy`
  queda en 0.0 a propósito — las políticas de laboratorio
  (`holdem_lab_policies`, la m012 medida) heredan de la clase y
  sus tests de identidad lo asumen. La ruta viva
  (`feed_core` → `decide_holdem(..., profile=...)`, y sin perfil
  el default EQUILIBRADO) pasa siempre por los perfiles.
- Número firmado (arnés limpio A-186): banco 1, Δ +52.37 ± 9.34
  bb/100, z +5.61 (base −45.79 → +6.58); banco 2, m012+F2 − m012
  = +37.96 ± 6.72, z +5.65.
- Shapeshifter NO es default: en la misma serie del banco 2,
  m012+F2 = +14.66 bb/100 contra Shapeshifter +4.60 (el pareado
  directo no firmó, z −1.27). Shapeshifter queda como perfil de
  referencia disponible en el enchufe Shanky, sin ser default.

### 2. Freno Omaha ENCENDIDO en ESP — solo marcha SUELTO

- Dónde: `src/plo6_engine/cerebro2_variantes.py`, dict
  `_SUELTO`: `'reraised_brake': True`. La configuración ESP son
  los defaults ya existentes de `Policy` (outs fuertes ≥ 8,
  topes 0.25 del bote y 0.25 del stack), sin tocarlos.
- Número firmado (banco 3, serie 2,100,000, 384/384): ESP
  Δ +14.13 ± 7.08 bb/100, z +1.99 (LAX z +1.96, DUR z +2.03;
  sin ganadora entre configuraciones, ESP es la de defaults).
  CALL final −64.0 → ~−26 bb/100; folds D6 5.5% → ~90%.
- Verificación por ejecución: con la marcha viva C2_SUELTO, el
  spot Hugo (resubida barata con proyecto) decide CALL con
  veredicto del freno «call»; con C2_BASE el mismo spot decide
  RAISE sin freno en la explicación.

### 3. Verificación de lo que sigue apagado (por ejecución)

- Freno de torneo Hold'em (`holdem_reraised_brake`): False.
  Descartado — firmó EN CONTRA en la re-medición (Δ −35.12
  ± 9.57 puntos ROI, z −3.67). No se tocó.
- Freno de doble board (`db_reraised_brake`): False. Su banco
  externo sigue sin correrse (diseño listo, serie 3,100,000).
- Perilla de ciega chica (`preflop_sb_cheap_complete`): False
  (existe en la Policy porque se portó para medirla; firmó EN
  CONTRA: SB Δ −15.09 ± 5.33, z −2.83). Descartada, no se usa.
- BTN: sin desplazamiento (ver Fase 3). `Policy()` trae
  `position_postflop_margin_shift = {}` y el perfil EQUILIBRADO
  conserva solo {SB: 0.03, BB: 0.03} adoptados; sin llave BTN.
- BTNM03: descartado (Δ −36.5 ± 14.8, z −2.46). No se tocó.

### Tests ajustados al estado adoptado (declarado)

- `tests/test_freno_resubida.py`: la batería usa como base
  C2_SUELTO con el freno explícitamente apagado (la marcha viva
  ya lo trae encendido) y el test de defaults afirma el estado
  por marcha (SUELTO True; BASE y MUY_SUELTO False).
- `tests/test_holdem_desc_stack_f2.py`: test nuevo que afirma
  los tres perfiles vivos en 0.20 y la clase en 0.0.

## Fase 2 — Ronda fresca sobre el árbol adoptado

- Suite completa de paquete2: **871 passed + 27 subtests, 0
  fallos** (289.9 s, `PYTHONPATH=src`, venv de plo6-engine).
- Humos: **13/13 PASS** (`plo6-engine/app_local/smoke_*.py`,
  corrida combinada sin fallos). Declarado: los humos viven en
  el árbol de plo6-engine y verifican ese árbol; la suite de
  paquete2 es la que cubre el árbol adoptado.
- Ningún default tuvo que revertirse: la ronda salió limpia a
  la primera con los defaults nuevos.

## Fase 3 — Validación fresca BTNP03: NO FIRMA, frente cerrado

- Diseño: el mismo del cribado (banco 5), solo BASE vs BTNP03;
  serie FRESCA 3,200,000; 2 brazos × 4 perfiles Shanky plo5
  (VPIP, Raise_Pot_VPIP, NIT, Cash) × 4 bloques × 480 manos,
  config A, 60 sims, pareo por cartas. Conductor idempotente:
  `benchmarks/adopciones/drive_btn_fresca.py`; agregador:
  `benchmarks/adopciones/aggregate_btn_fresca.py`; salida en
  `benchmarks/adopciones/btn_fresca/` (32/32 JSON, 0 fallos).
- Resultado combinado: total Δ +1.7 ± 2.4 bb/100 (z +0.70);
  **BTN Δ +10.0 ± 14.4 bb/100, z +0.70 — NO firma** (vara:
  z ≥ +1.5 y |Δ| ≥ 2). El cribado había dado z +1.70.
- Fragilidad confirmada: solo 17 manos distintas de 7,680; sin
  las 5 manos BTN de mayor |Δ|, el efecto es +0.5 ± 3.1
  (z +0.16) — el «efecto» vive en un puñado de manos, igual que
  en el cribado.
- Decisión: **BTN queda sin desplazamiento** y el frente se
  cierra. Sin cambio de default, sin ronda extra.

## Fase 5 — Freno ESP en C2_BASE y C2_MUY_SUELTO (por marcha)

Series frescas declaradas antes de correr: C2_BASE 3,300,000;
C2_MUY_SUELTO 3,400,000 (sin colisión contra 1,261,000 /
2,100,000 / 2,400,000 / 2,600,000 / 2,700,000 / 3,100,000 /
3,200,000). Mismo diseño del banco 3: 8 perfiles PPL externos,
bloques 0–11 × 480, 60 sims, pareo por cartas, reporte del
agujero del CALL final y D6 además del neto. Regla por marcha:
el freno se enciende solo si su propio banco firma
(z ≥ +1.5 y |Δ| ≥ 2 bb/100); si no firma, la marcha queda con
el freno apagado. Las tres marchas se quedan distintas.

### C2_BASE — FIRMA: freno ENCENDIDO en la marcha

- Banco: serie 3,300,000, 192/192 unidades, 0 fallos
  (`benchmarks/adopciones/freno_base_jobs.json`, conductor
  `drive_freno.py`; resumen en
  `benchmarks/adopciones/freno_base_resumen.json`).
- Pareado FRN-BASE-ESP − FRN-BASE: **Δ +29.51 ± 8.99 bb/100,
  z +3.28, n=14,880** — firma con la vara (z ≥ +1.5, |Δ| ≥ 2).
  Nivel del brazo: −76.39 → −46.09 bb/100. Por perfil: gana
  contra pasivos (NIT +90.16 z +4.86, Raise_Pot_VPIP +62.75,
  VPIP +54.68, SAT +43.90, MTT-SNG +41.70) y pierde contra
  agresivos (Raise_Pot_Cash −43.51, FastFred −41.44), el mismo
  patrón que en SUELTO pero con neto muy positivo.
- Spot: D6 folds 4.1% → 91.5% (river 0/58 → 50/58); CALL
  final 380 manos −48.1 bb/100 → 253 manos +3.7 bb/100. El
  agujero del CALL final se cierra también en BASE.
- Aplicación (precedente del 2026-11-12 con db_quarter_stress:
  la adopción firmada entra a la foto registrada):
  `db_brains.py` — `_CEREBRO_2_FIELDS` gana
  `'reraised_brake': True` con su comentario de evidencia;
  `cerebro2_variantes.py` — `_BASE_FIELDS` lo refleja para
  que la verificación de foto pase, y `_MUY_SUELTO` fija
  `'reraised_brake': False` explícito para que su medición
  no herede la firma de BASE. CEREBRO_1 no se tocó.
- Ajuste de test declarado: `tests/test_freno_db_holdem.py`
  (batería del freno de DOBLE board) usaba CEREBRO_2 como su
  «antes» sin freno general; su base ahora fija la foto con
  el freno general apagado, para seguir aislando el freno DB
  que es su sujeto. Sin ese ajuste, 2 de sus spots DB
  cambiaban por el freno general recién adoptado.
- Verificación tras el cambio: foto de variantes OK al
  importar; marchas BASE True / SUELTO True / MUY_SUELTO
  False; CEREBRO_2 True, CEREBRO_1 False; batería dirigida
  (freno resubida + freno DB/Hold'em + torneo + F2): 42
  passed + 8 subtests; humos 13/13 PASS.

### C2_MUY_SUELTO — NO FIRMA: freno queda APAGADO en la marcha

- Banco: serie 3,400,000, 192/192 unidades, 0 fallos
  (`benchmarks/adopciones/freno_muysuelto_jobs.json`;
  resumen en `benchmarks/adopciones/freno_muysuelto_resumen.json`).
- Pareado FRN-MUY-ESP − FRN-MUY: **Δ +5.46 ± 13.41 bb/100,
  z +0.41, n=17,760 — NO firma** (vara: z ≥ +1.5 y |Δ| ≥ 2).
  El neto es positivo pero la varianza entre perfiles es
  demasiado grande para firmarlo.
- La textura, declarada: el freno SÍ cierra el agujero en
  esta marcha (D6 folds 5.3% → 95.6%; CALL final −57.0 →
  −10.4 bb/100) y 5 de 8 perfiles firman positivo por su
  cuenta (NIT +81.57 z +3.56; MTT-SNG +55.26 z +4.05; SAT
  +50.20 z +3.39; Raise_Pot_VPIP +69.53 z +2.45; VPIP
  +68.06 z +2.41), pero contra el agresivo FastFred se
  hunde (−163.04 ± 52.22, z −3.12) y Cash/Raise_Pot_Cash
  también quedan negativos. En SUELTO y BASE el mismo patrón
  agresivo existía pero el neto pooled firmó; aquí no.
- Decisión por la regla de la Fase 5: **MUY_SUELTO queda con
  el freno APAGADO** — su dict ya lo fija explícitamente en
  False desde la adopción de BASE, así que no hay cambio de
  código por este veredicto. La expectativa declarada del
  Ingeniero («al final va a tener que terminar prendido en
  los tres») queda registrada; mandó el número y el número
  no firmó. Si algún día se re-mide, la hipótesis está en la
  textura: el freno ayuda en MUY_SUELTO contra pasivos y
  muere contra agresión máxima.

## Estado final adoptado (2026-12-13)

| Pieza | Estado | Evidencia |
|---|---|---|
| F2 Hold'em (perfiles vivos) | **ON, 0.20** | bancos 1–2: z +5.61 / +5.65 |
| Shapeshifter default | NO (solo referencia Shanky) | m012+F2 +14.66 vs SS +4.60 |
| Freno Omaha ESP en C2_SUELTO | **ON** | banco 3: z +1.99 |
| Freno Omaha ESP en C2_BASE | **ON** | Fase 5: z +3.28 |
| Freno Omaha ESP en C2_MUY_SUELTO | OFF (explícito) | Fase 5: z +0.41, no firma |
| BTN +0.03 (BTNP03) | NO adoptado, frente cerrado | fresca 3,200,000: z +0.70 |
| Freno de torneo Hold'em | OFF, descartado | firmó en contra: z −3.67 |
| Ciega chica SB | OFF, descartada | firmó en contra: z −2.83 |
| BTN −0.03 (BTNM03) | descartado | z −2.46 |
| Freno doble board | OFF, sin banco aún | diseño listo (serie 3,100,000) |

Ronda fresca final sobre el árbol adoptado completo (tras el
encendido en BASE): **suite 871 passed + 27 subtests, 0
fallos** (385 s); humos 13/13 PASS tras el cambio en BASE
(la ronda de la Fase 2, previa a la Fase 5, también fue
limpia: 871 + 27). Verificación final por ejecución: F2
0.20 en los tres perfiles vivos y 0.0 en la clase; marchas
BASE True / SUELTO True / MUY_SUELTO False; CEREBRO_2 con
freno True y CEREBRO_1 intacto en False; freno de torneo
False; freno DB False; perilla SB False; sin llave BTN en
ningún desplazamiento postflop.

Nada se subió a GitHub ni se desplegó a la caja: el paquete
adoptado queda en local y el despliegue se decide aparte,
verificando que no haya sesión viva.
