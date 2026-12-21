# Banco B8 — Equity por rango con el acantilado ESS suavizado (board sencillo)

**Estado: PREPARADO, NO LANZADO (2026-12-21).**
Lanzamiento: `benchmarks/equipo_rango_ess_runs/LANZAMIENTO.md`.
Diseño: `docs/correccion_equity_rango_ess_diseno.md`.

- Candidata: `Policy.sb_range_ess_blend`, con
  `sb_range_alpha = 1.0`, `sb_range_bet_mult = 1.0` y
  `sb_range_fine_blend = 0.0` en ambos brazos — B8-OFF
  δ = 0.0 (la configuración exacta de producción: la
  guarda ESS ≥ 8 binaria descarta entera la equity
  condicionada bajo el umbral) vs B8-ON δ = 1.0 (con
  0 < ESS < 8, la equity de continuación es uniforme +
  (ESS/8)·(ponderada − uniforme) sobre los mismos
  rollouts; con ESS ≥ 8 no cambia nada; board sencillo,
  solo turn/river).
- Equipo: 80 unidades (5 tríos solo-C2 × 8 perfiles × 2
  brazos, 960 manos), serie 6,940,000: 40/40 por brazo.
- Individual: 96 unidades (3 marchas × 8 perfiles × 2
  bloques × 2 brazos, 960 manos), serie 6,950,000:
  48/48 por brazo.
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100 (Δ pareado ON − OFF).
  La evidencia es el Δ pareado de esta serie; ningún neto
  absoluto se compara contra bancos previos (lección de
  la reconciliación B6↔B7).

## Veredicto — PENDIENTE

- **Equipo (pooled, 40 bloques, 38,400 manos):** —
- **Individual (pooled, 48 bloques, 46,080 manos):** —
- Conclusión: —

## Adopción

Pendiente del veredicto. Si δ firma, su adopción la
decide Chessai con verificación 2–3 veces bajo la
delegación del Ingeniero del 2026-12-20 17:57; despliegue
y GitHub siguen siendo palabra del Ingeniero. En
producción, al preparar este banco: `sb_range_alpha` =
1.0 y `sb_range_bet_mult` = 1.0 en las tres marchas C2
(adoptadas 2026-12-19 y 2026-12-20, commits locales
5124035 y ae313f6); `sb_range_fine_blend` = 0.0 (B7 no
firmó) y `sb_range_ess_blend` = 0.0. Todo en local: nada
a GitHub ni a la caja.
