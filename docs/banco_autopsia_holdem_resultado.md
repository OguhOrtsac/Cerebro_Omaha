# Banco de autopsia Hold'em — margen postflop de m012 en los perfiles vivos

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 22:47 CST («Lanza los
bancos de las mejoras de las autopsias»). Todo en local; nada
adoptado ni encendido; F2 0.20 de los perfiles vivos NO se toca.

## 1. El hallazgo de la autopsia

Liga de cash (`docs/liga_cash_modelos_resultado.md`), Hold'em,
10,080 manos por modelo: LAB_M012 **+368.43 ± 172.39 bb/100** y
LAB_M012_F2 +204.66 arriba; los tres perfiles VIVOS pierden
(SEGURO −131.15, EQUILIBRADO −179.73, AGRESIVO −206.82), sangrando
en pozos grandes (p4) y calls caros postflop (p3, to_call ≥ 25%
del bote), con la defensa de ciegas también cara.

## 2. Diagnóstico por ejecución (antes de correr el banco)

Script: `benchmarks/autopsia_holdem_runs/diag_diferencia.py`;
salida: `benchmarks/autopsia_holdem_runs/diagnostico.json`.

**Diff de parámetros leído de los objetos reales:**

- LAB_M012 es la clase `HoldemPolicy` (EQUILIBRADO de clase) con
  UNA sola diferencia: `safety_margin` **0.12** contra 0.03.
- Contra VIVO_EQUILIBRADO, m012 difiere SOLO en `safety_margin`
  (0.12 vs 0.03) y en F2 (m012 0.0; el vivo lleva el 0.20
  adoptado, que no se toca).
- Contra VIVO_SEGURO y VIVO_AGRESIVO hay además diferencias de
  identidad de perfil (preflop y puertas de raise/bet), pero el
  `safety_margin` es la diferencia postflop común a los tres
  (0.05 / 0.03 / 0.04 contra 0.12).

**Diferencial de decisiones** (mismo reparto por semilla, primera
divergencia por mano; 2 bloques × 960 manos por perfil):

- EQUILIBRADO: 64/1,920 manos divergen. Postflop, la divergencia
  es casi unidireccional: **m012 FOLD donde el vivo CALL** (flop
  31, turn 5, river 6) — exactamente el corte de la autopsia
  (calls caros y pozos grandes). Las 19 divergencias preflop
  (m012 CALL / vivo FOLD) son atribuibles a F2, que descuenta la
  equity también preflop al comprometer ≥50% del stack.
- SEGURO: 419/1,920 (domina su preflop más duro: m012 CALL /
  vivo FOLD 266).
- AGRESIVO: 251/1,920 (domina su preflop más suelto; postflop
  también aparece m012 FOLD / vivo CALL: flop 24).

## 3. Candidata declarada

**`safety_margin = 0.12` aplicado a cada perfil vivo, sin tocar
ningún otro parámetro (F2 0.20 intacto).** Es la diferencia
concreta de m012 trasladada a los vivos, conservando la identidad
preflop de cada perfil. Implementación: fábrica
`vivo_margen(nombre, margen)` en `holdem_lab_policies.py` —
con `margen=None` (default) devuelve el perfil vivo intacto
(identidad probada en `tests/test_autopsia_holdem_candidata.py`,
4 tests: igualdad de objeto, solo-cambia-el-margen, identidad de
decisiones en batería, registro de laboratorio).

## 4. Diseño del banco

- Pareado bajo el arnés A-186 (misma semilla = mismo reparto),
  héroe asiento 0 contra el campo habitual de los bancos de
  Hold'em: tighttom, Grinder, wildbill, timidtom, modernmikecash
  (PPL de Shanky), sims 60.
- Brazos por perfil: `VIVO_<PERFIL>` vs `VIVO_<PERFIL>_M012`.
- Serie fresca **4,200,000** (verificada sin colisión), 16 bloques
  × 960 manos = **15,360 manos por brazo** y perfil; 96 unidades.
- Conductor idempotente en serie (parallel=1) bajo el árbol del
  proyecto, como unidad systemd transitoria (ver LANZAMIENTO.md
  en `benchmarks/autopsia_holdem_runs/`).
- Vara: **z ≥ +1.5 y |Δ| ≥ 2 bb/100** por perfil. El reporte
  incluye el corte de la autopsia por brazo (p3 calls caros y
  p4 pozos grandes: n y neto, definiciones de la liga).

## 5. Veredicto — FIRMA en los tres perfiles (asentado 2026-12-15)

Fase de datos cerrada 96/96 (journal «FIN 96/96, fallos []»).
Integridad verificada en disco antes de agregar (ojo A-197/A-198):
los 96 JSON cubren de verdad 6 etiquetas (3 perfiles × 2 brazos)
× bloques 0–15, cada uno con meta consistente (tag, hero_policy,
game=holdem, seed = 4,200,000 + block_index, campo de 5 perfiles
PPL de Shanky, sims 60), 960 manos y 960 records por bloque y
conservación de fichas (neto por asiento suma 0); sin archivos
FAILED ni saltos idempotentes falsos. Agregación con el agregador
declarado (`aggregate_autopsia_holdem.py` →
`resumen_autopsia_holdem.json`); el pooled se calculó además
sobre los 48 Δ pareados por bloque de los tres perfiles.

**Δ pareado (candidata − vivo), vara z ≥ +1.5 y |Δ| ≥ 2 bb/100:**

| Perfil | Δ (bb/100) | z | Neto vivo | Neto candidata | Veredicto |
|---|---:|---:|---:|---:|---|
| SEGURO | +11.71 ± 3.40 | +3.44 | +8.56 | +20.28 | **FIRMA** |
| EQUILIBRADO | +15.45 ± 3.90 | +3.96 | +16.46 | +31.91 | **FIRMA** |
| AGRESIVO | +10.44 ± 4.14 | +2.52 | +7.44 | +17.88 | **FIRMA** |
| **Pooled (48 bloques)** | **+12.53 ± 2.18** | **+5.74** | — | — | **FIRMA** |

**Corte de la autopsia por brazo (n y neto en bb, 15,360 manos
por brazo):**

| Perfil | Brazo | p3 calls caros (n / neto) | p4 pozos grandes (n / neto) |
|---|---|---:|---:|
| SEGURO | vivo | 410 / −8,912.15 | 103 / −9,382.58 |
| SEGURO | candidata | 286 / −5,311.69 | 72 / −6,481.23 |
| EQUILIBRADO | vivo | 483 / −11,790.44 | 196 / −18,120.33 |
| EQUILIBRADO | candidata | 272 / −6,158.23 | 148 / −13,649.43 |
| AGRESIVO | vivo | 512 / −11,746.20 | 248 / −23,637.83 |
| AGRESIVO | candidata | 295 / −6,276.63 | 208 / −19,572.36 |

El mecanismo es el diagnosticado: el margen 0.12 corta los calls
caros postflop (p3: n cae ~30–44% y su pérdida ~40–48% según el
perfil) y reduce los pozos grandes perdidos (p4) en los tres
perfiles, sin excepción.

**Veredicto: la candidata FIRMA en SEGURO, EQUILIBRADO y
AGRESIVO, y en el pooled (z +5.74).** Nada se adopta con este
asiento: el margen de los perfiles vivos NO se cambió (verificado
por ejecución tras el cierre: SEGURO 0.05, EQUILIBRADO 0.03,
AGRESIVO 0.04, con F2 `stack_commit_equity_discount` = 0.20 en
los tres). La adopción es decisión nueva del Ingeniero.
