# Banco B3 — puerta de inversión alta en calls (PLO5 cash)

Orden del Ingeniero (2026-12-17 00:39–00:43 CST): modificar los
cerebros para que mejoren y se note, medido pareado con las
mismas manos. Candidato 3 del diagnóstico
`docs/diagnostico_equipo_fugas_2026-12-17.md` (§7.3).

## La perilla (implementada 2026-12-17)

``Policy.high_invest_call_extra_margin`` en
`src/plo6_engine/brain.py`, con sus campos de soporte
``high_invest_call_threshold_bb`` (50.0),
``high_invest_call_cheap_max_bb`` (10.0) y
``high_invest_call_cheap_max_pot_odds`` (0.10):

- Default **0.0 = apagada = identidad exacta**. La inversión
  total del héroe en la mano se deriva de
  ``total_invested_pct`` (fracción del stack inicial ya en el
  bote, plomeada por la mesa): ya metido = pct/(1−pct) ×
  hero_stack. Sin ese dato la perilla no actúa.
- Con la perilla > 0: postflop, solo enfrentando apuesta, si el
  CALL haría cruzar la inversión total las **50 bb**, el margen
  de continuación sube en el extra — topado en la puerta de
  raise (solo convierte CALL en FOLD, jamás RAISE en FOLD,
  como la candidata de river DB).
- **Guarda de pago barato del Ingeniero** (mismo patrón que
  ``db_river_call_extra_margin``): exento si ``to_call`` ≤ 10 bb
  o la cuota ``pot_odds`` ≤ 0.10 — la fuga que se ataca es el
  call caro con inversión alta, nunca el barato.
- No toca preflop (frente congelado), ni el check/bet sin
  apuesta enfrente, ni los calls que no cruzan el umbral.
- **Tests:** `tests/test_high_invest_call_gate.py` — default
  apagada en Policy/perfiles/marchas, identidad en 0.0 (cruce,
  no cruce, sin dato, preflop), disparo CALL→FOLD con extra
  0.10 en el cruce, guarda por to_call barato y por cuota
  mínima, campos de explicación None en preflop. Verdes junto
  con la batería de equipo y la del piso de turn.

## Diseño del banco (asentado antes de correr)

- **Pregunta:** si el extra recupera parte de la fuga NUEVA 2
  del diagnóstico: la banda de inversión 50+ bb CON showdown
  (−121,793 bb, 91% de la pérdida neta del cribado de equipo).
  No es «llegar a showdown»: es llegar con 50+ bb metidas.
- **Brazos:** B3-OFF = perilla en 0.0 (estado adoptado actual);
  B3-ON = ``high_invest_call_extra_margin = 0.10`` en las tres
  policies del trío, vía copias en el runner (la Policy viva
  queda en 0.0).
- **Alcance:** los 5 tríos de la validación del banco de equipo
  (53, 37, 44, 19, 0) × los 8 perfiles PPL originales × 960
  manos = 40 unidades/brazo, 38,400 manos pareadas.
- **Serie 6,500,000** (fresca; la misma semilla en ambos brazos:
  cartas idénticas mano a mano, arnés A-186). Autopsia por
  bloque como en el banco de equipo.
- **Métrica:** Δ pareado ON − OFF del neto del equipo, bb/100,
  pooled y por trío. **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100.
- Lanzamiento: `benchmarks/equipo_inversion_runs/LANZAMIENTO.md`;
  manifiesto `benchmarks/equipo_inversion_jobs.json`; agregador
  `benchmarks/aggregate_equipo_bancos.py`.

## Piloto

`benchmarks/piloto_bancos_equipo_2026-12-17.py` (1 bloque de 240
manos por brazo, trío 53 vs Cash_plo5, en memoria), corrido
2026-12-17: **OK** — el brazo ON difiere del OFF en 8 manos; la
puerta aplicó en 120 decisiones del bloque y la guarda de pago
barato bloqueó 18 (conteos leídos de las explicaciones reales
de `decide`).

## Lanzamiento

Lanzado 2026-12-17 como unidad systemd transitoria
`equipo-inversion-vigilancia` (comando exacto en el LANZAMIENTO);
el primer bloque quedó verificado en CPU.

## Veredicto (cerrado 2026-12-18 06:47 CST)

**NO FIRMA en pooled.** Banco cerrado 80/80 (40/40 por brazo,
0 unidades sin pareja; 38,400 manos pareadas, serie 6,500,000;
último cierre 06:32 CST). Agregación corrida por la vigilancia
con el comando exacto del LANZAMIENTO
(`aggregate_equipo_bancos.py`, exit 0); resumen en
`benchmarks/equipo_inversion_runs/resumen_b3.json`.

- **Pooled: Δ ON − OFF = +0.38 ± 3.49 bb/100, z +0.11** —
  bajo la vara (z ≥ +1.5 y |Δ| ≥ 2). Neto OFF −74.09 bb/100,
  neto ON −73.72 bb/100: la puerta de inversión alta apenas
  mueve el neto en equipo, sin firma estadística, y ambos
  brazos siguen en neto negativo.
- **Por trío:** ningún trío firma por separado. Trío 0:
  +5.93 ± 5.82 (z +1.02); trío 19: +1.90 ± 8.34 (z +0.23);
  trío 37: −0.64 ± 6.53 (z −0.10); trío 44: −3.08 ± 9.03
  (z −0.34); trío 53: −2.23 ± 8.78 (z −0.25).

**Nada se adopta** con este banco: la perilla queda en 0.0 en
producción.
