# Banco B7 — Equity por rango con resolución dentro de clase de la fuerza (board sencillo)

**Estado: CERRADO 2026-12-20 22:06 CST — 176/176 unidades. NO FIRMA en ningún corte.**
Lanzamiento: `benchmarks/equipo_rango_fino_runs/LANZAMIENTO.md`.
Diseño: `docs/correccion_equity_rango_fino_diseno.md`.
Agregaciones corridas por la vigilancia el 2026-12-20 ~22:08 CST con los comandos exactos del LANZAMIENTO: `benchmarks/equipo_rango_fino_runs/resumen_b7_equipo.json` y `resumen_b7_individual.json`.

- Candidata: `Policy.sb_range_fine_blend`, con
  `sb_range_alpha = 1.0` y `sb_range_bet_mult = 1.0` en
  ambos brazos — B7-OFF γ = 0.0 (la configuración exacta
  que firmó en B6) vs B7-ON γ = 1.0 (la fuerza del
  apostador se resuelve dentro de su clase treys:
  s + γ·(s_fina − centro fino de la clase), centros de
  clase intactos; board sencillo, solo turn/river).
- Equipo: 80 unidades (5 tríos solo-C2 × 8 perfiles × 2
  brazos, 960 manos), serie 6,920,000: 40/40 por brazo.
- Individual: 96 unidades (3 marchas × 8 perfiles × 2
  bloques × 2 brazos, 960 manos), serie 6,930,000:
  48/48 por brazo.
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100 (Δ pareado ON − OFF).

## Veredicto — NO FIRMA

- **Equipo (pooled, 40 bloques, 38,400 manos):** Δ **+0.34 ± 2.53 bb/100, z +0.13** — no firma (vara z ≥ +1.5 y |Δ| ≥ 2). Neto OFF −43.10 → ON −42.76 bb/100. Ningún trío firma: 46 Δ −0.34 (z −0.13), 50 Δ +3.01 (z +0.53), 52 Δ −4.80 (z −0.67), 53 Δ +1.16 (z +0.20), 55 Δ +2.66 (z +0.44).
- **Individual (pooled, 48 bloques, 46,080 manos):** Δ **+0.51 ± 1.05 bb/100, z +0.48** — no firma. Neto OFF −32.15 → ON −31.64 bb/100. Ninguna marcha firma: C2_BASE Δ −0.25 (z −0.23), C2_SUELTO Δ −0.93 (z −0.57), C2_MUY_SUELTO Δ +2.70 (z +1.10, bajo la vara).
- Conclusión: la resolución fina dentro de clase (γ) no recupera neto pareado medible sobre α+β; el efecto es ruido en ambos cortes. La fuga de calls finales que motivó B7 no se corrige por esta vía.

## Adopción

**Nada se adopta:** `sb_range_fine_blend` (γ) queda en **0.0** en producción por no firmar — no hace falta decisión de adopción. En producción siguen: `sb_range_alpha` = 1.0 en las tres marchas C2 (adoptada 2026-12-19, commit local 5124035) y `sb_range_bet_mult` = 1.0 en las tres marchas C2 (adoptada 2026-12-20, commit local ae313f6). Todo en local: nada a GitHub ni a la caja.

## Trabajo continuo

Al cierre de B7 no existe en disco banco sucesor listo (sin diseño + manifiesto + LANZAMIENTO nuevos). Queda reportado al chat «Proyecto Omaha» como «sin trabajo activo» para que el chat principal diseñe la siguiente vía, conforme a la orden permanente del 2026-12-18 22:23.
