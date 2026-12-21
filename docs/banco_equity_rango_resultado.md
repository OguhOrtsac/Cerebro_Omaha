# Banco B5 — Equity contra el rango del apostador (board sencillo)

**Estado: CERRADO 2026-12-19 13:20 CST — 176/176 unidades, fallos=0.**
Conductor `drive_rango.py` cerró con «FIN unidades=176 fallos=0»
(journal de `equipo-rango-vigilancia`, 13:20:41 CST). Conteos
verificados en disco por la vigilancia 2026-12-19 13:27:
EQ-OFF 40/40, EQ-ON 40/40, IND-OFF 48/48, IND-ON 48/48.

Diseño completo y resultados del piloto:
`docs/correccion_equity_rango_diseno.md`. Lanzamiento:
`benchmarks/equipo_rango_runs/LANZAMIENTO.md`.

- Candidata: `Policy.sb_range_alpha`, OFF 0.0 vs ON 1.0 —
  equity de continuación condicionada por el rango del
  apostador en board sencillo, solo turn/river.
- Equipo: 80 unidades (5 tríos solo-C2 × 8 perfiles × 2
  brazos, 960 manos), serie 6,800,000.
- Individual: 96 unidades (3 marchas × 8 perfiles × 2
  bloques × 2 brazos, 960 manos), serie 6,810,000.
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100 (Δ pareado ON − OFF).

## Veredicto — FIRMA FUERTE en equipo y en individual

Agregaciones corridas por la vigilancia 2026-12-19 con los
comandos exactos del LANZAMIENTO (ambas rc=0, sin bloques
sin pareja):
`benchmarks/equipo_rango_runs/resumen_b5_equipo.json` y
`benchmarks/equipo_rango_runs/resumen_b5_individual.json`.

### Equipo (40 bloques pareados, 38,400 manos)

- **Pooled: Δ +33.08 ± 4.67 bb/100, z +7.08 — FIRMA.**
  Neto OFF −27.17 → ON **+5.91 bb/100** (el brazo ON pasa a
  positivo; primera vez en un banco de equipo solo-C2).
- Por trío: 55 (MSU×3) Δ +62.36 ± 12.34, z +5.05, FIRMA;
  53 (SUE-SUE-MSU) Δ +41.52 ± 10.71, z +3.88, FIRMA;
  50 (BAS-SUE-MSU) Δ +31.73 ± 10.27, z +3.09, FIRMA;
  52 (SUE×3) Δ +22.21 ± 10.29, z +2.16, FIRMA;
  46 (BAS×3) Δ +7.58 ± 8.15, z +0.93, no firma solo.

### Individual (48 bloques pareados, 46,080 manos)

- **Pooled: Δ +21.31 ± 2.77 bb/100, z +7.68 — FIRMA.**
  Neto OFF −57.49 → ON −36.18 bb/100 (mejora fuerte, pero
  en solitario las tres marchas siguen en negativo).
- Por marcha, las tres firman solas: C2_MUY_SUELTO
  Δ +33.62 ± 5.76, z +5.84; C2_SUELTO Δ +16.90 ± 4.58,
  z +3.69; C2_BASE Δ +13.41 ± 3.90, z +3.44.

### Conclusión

Juzgar la continuación de turn/river contra el rango que
apuesta (α=1.0) recupera neto pareado con firma fuerte en
los dos cortes y en 4 de 5 tríos y en las 3 marchas. Es la
firma más fuerte registrada en el frente solo-C2.

**Nada se adopta con este resultado: la adopción de
`sb_range_alpha` queda reservada a la palabra del
Ingeniero** (delegación vigente lo excluye expresamente).
La perilla sigue en 0.0 en producción. Sin banco sucesor
listo en disco al cierre: el laboratorio queda sin trabajo
activo hasta que el chat principal diseñe la siguiente vía.
