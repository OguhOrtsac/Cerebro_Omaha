# Banco B6 — Equity por rango escalada por el tamaño de la apuesta (board sencillo)

**Estado: COMPLETO 176/176, cerrado 2026-12-20 05:42 CST**
(última unidad: IND MUY_SUELTO vs VPIP_plo5, B6-ON, seed 6910701).
Lanzamiento: `benchmarks/equipo_rango_tamano_runs/LANZAMIENTO.md`.
Diseño: `docs/correccion_equity_rango_tamano_diseno.md`.

- Candidata: `Policy.sb_range_bet_mult`, con
  `sb_range_alpha = 1.0` en ambos brazos — B6-OFF β = 0.0
  (la v1 exacta que firmó en B5) vs B6-ON β = 1.0
  (α·A·(1 + β·r), r = apuesta enfrentada / bote previo
  topada a 2.0; board sencillo, solo turn/river).
- Equipo: 80 unidades (5 tríos solo-C2 × 8 perfiles × 2
  brazos, 960 manos), serie 6,900,000: 40/40 por brazo.
- Individual: 96 unidades (3 marchas × 8 perfiles × 2
  bloques × 2 brazos, 960 manos), serie 6,910,000:
  48/48 por brazo.
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100 (Δ pareado ON − OFF).
- Agregaciones corridas 2026-12-20 por la vigilancia según
  el LANZAMIENTO: `resumen_b6_equipo.json` y
  `resumen_b6_individual.json` en
  `benchmarks/equipo_rango_tamano_runs/` (0 unidades sin
  pareja en ambos cortes).

## Veredicto: FIRMA en ambos cortes

### Equipo (pooled, 40 bloques pareados, 38,400 manos)
- Δ **+12.44 ± 2.93 bb/100, z +4.25** — firma la vara.
- Neto: OFF +13.52 → ON **+25.95 bb/100**.
- Por trío: 55 Δ +20.61 (z +2.68, firma), 53 Δ +17.80
  (z +2.64, firma), 50 Δ +16.43 (z +2.50, firma),
  52 Δ +5.46 (z +0.95, no firma), 46 Δ +1.88 (z +0.33,
  no firma). Los cinco tríos en positivo.

### Individual (pooled, 48 bloques pareados, 46,080 manos)
- Δ **+5.98 ± 2.09 bb/100, z +2.86** — firma la vara.
- Neto: OFF −10.58 → ON **−4.60 bb/100** (sigue negativo
  en solitario, como todos los C2 solos; la mejora es real).
- Por marcha: C2_SUELTO Δ +7.08 (z +2.65, firma),
  C2_MUY_SUELTO Δ +9.13 (z +1.81, firma; neto ON +3.90,
  la única marcha positiva sola con β), C2_BASE Δ +1.73
  (z +0.67, no firma).

## Adopción

**Nada se adopta con este resultado.** La adopción de
`sb_range_bet_mult` queda reservada a la palabra del
Ingeniero (orden vigente). En producción: `sb_range_alpha`
= 1.0 en las tres marchas C2 (adoptada por su palabra el
2026-12-19, commit local 5124035) y `sb_range_bet_mult`
sigue en 0.0 (default de Policy y foto CEREBRO_2,
verificado en disco 2026-12-20). Todo en local: nada a
GitHub ni a la caja.

## Trabajo continuo

Al cierre de B6 no hay banco activo ni banco sucesor listo
en disco (sin documento de diseño + manifiesto +
LANZAMIENTO nuevo). Reportado al chat «Proyecto Omaha»
como cierre con veredicto y como «sin trabajo activo»,
para que el chat principal diseñe la siguiente vía.
