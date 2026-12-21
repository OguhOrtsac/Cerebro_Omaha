# Deuda BTN postflop PLO5 — cribado 2026-12-10

## Puerta (árbol vigente y vigencia de la deuda)
- Árbol vigente: `cerebro-paquete2`, rama `paquete-mejoras-2026-12-08`,
  HEAD `5aab0c0` (2026-12-10, integración Cuadrilla G; `docs/paquete_2026-12-08.md`
  lo declara el clon del paquete, el clon `cerebro-paquete` no se tocó).
  `plo6-engine` es el árbol histórico (docs/posicion.md, afinacion.md y el
  arnés viven ahí); su `brain.py` difiere del vigente en 578 líneas de diff
  (frenos apagados por defecto, redisparo, etc.). Se mide sobre paquete2.
- `Policy`/`PROFILES`: `src/plo6_engine/brain.py` (Policy l.281,
  `position_postflop_margin_shift` l.621 vacío por defecto; EQUILIBRADO
  l.885: `safety_margin=0.06`, shift {SB:+0.03, BB:+0.03} F3B). **BTN no
  tiene desplazamiento postflop en ningún perfil.**
- La deuda NO quedó superada por medición equivalente: afinacion.md
  (2026-11-06, DESPUÉS de adoptar F2C safety 0.03→0.06 global y F3B ciegas)
  la declara dos veces «NO medidas… pendientes, sin número»; faltantes_shanky
  §1.6: postflop por posición «SIN adoptar» fuera de ciegas; búsqueda por
  frases equivalentes (BTN/botón+postflop, conversión) en docs de los tres
  árboles no da ningún banco BTN posterior. Matiz declarado: el diagnóstico
  original (−1.8 bb/mano entrada, entrada 36.6 %) es del cerebro SIN ajuste
  de posición y con safety 0.03; el cribado mide el candidato sobre el
  cerebro de HOY y de paso reporta el BTN actual de la BASE. MP y la matriz
  preflop congelada (2026-11-10) no se tocan.

## Diseño (método afinacion.md, arnés verificado en miniatura)
- Arnés: `benchmarks/run_tuning_bench.py` copiado de plo6-engine (no existía
  en paquete2) sobre `run_shanky_bench._run_block_plo5` del árbol vigente;
  humo 12 manos verde, importando `cerebro-paquete2/src/.../brain.py`
  (verificado por `__file__`). Intérprete: venv de plo6-engine (paquete2 no
  tiene .venv; al sistema le falta `treys`).
- Brazos (EQUILIBRADO + override; el dict CONSERVA SB/BB +0.03):
  BASE {} · BTNP03 {SB .03, BB .03, BTN +.03} (disciplina, hipótesis
  «paga de más en BTN») · BTNM03 {SB .03, BB .03, BTN −.03} (alivio en
  posición, dirección contraria de control).
- Config A (individual), 4 perfiles Shanky del cribado original
  (VPIP, Raise_Pot_VPIP, NIT, Cash), 4 bloques x 480 manos, 60 sims,
  semillas frescas 1261000+b, mismas cartas entre brazos. 48 bloques,
  n=7,680 manos/brazo (mismo n que F3B), BTN ≈1,280/brazo.
- Conductor idempotente `benchmarks/drive_btn_plo5.py` (nice, 3 en
  paralelo, salta JSON existentes); agregador
  `benchmarks/aggregate_btn_plo5.py` (Δ pareado total y solo-BTN, EE, z).
- Vara de lectura: la de la casa (z ≥ +1.5 y |Δ| ≥ 2) para hablar de
  firma; cribado config A solo — un positivo exigiría validación (C/pareja
  y más bloques) antes de adoptar. NADA se adopta en esta tarea.

## Estado — CERRADO 48/48, NINGÚN BRAZO FIRMÓ (2026-12-10)
- La cuadrilla original fue cancelada con 27/48 en disco; la cuadrilla
  restante verificó en código el salto (`run_tuning_bench.py`: JSON
  existente = `[skip]`), validó los 27 (parsean, 480 manos y 480
  registros, 60 sims, config A, overrides correctos; ninguno corrupto)
  y relanzó el mismo conductor: 27 `[skip]` + 21 `[ok]` (134.8–201.9 s
  por bloque, sin atasco A-183), `FIN jobs=48 fallos=0`. Disco final:
  48/48 JSON válidos, 16 por brazo, n=7,680 manos/brazo (BTN 1,280),
  mismo orden de posiciones entre brazos. Salida completa del
  agregador: `benchmarks/btn_plo5_resultado.txt`.

## Números (agregador, tal cual; bb/100 ± EE)
- BASE hoy por posición (n=1,280 c/u): **BTN −104.6 ± 91.7 (z −1.14)** ·
  CO +115.4 ± 71.9 (z +1.61) · MP −51.8 ± 44.8 · UTG +29.0 ± 32.5 ·
  SB −132.3 ± 65.8 · BB −234.4 ± 63.3. El BTN actual sigue en negativo
  puntual, pero con EE ancho: no es prueba de fuga por sí solo.
- **BTNP03** (BTN +0.03, disciplina) vs BASE, 16 bloques pareados:
  total Δ −23.3 ± 12.2 (z −1.92, n=7,680) · solo-BTN Δ −15.9 ± 24.9
  (z −0.64, n=1,280) · 334/7,680 manos distintas.
- **BTNM03** (BTN −0.03, alivio) vs BASE, 16 bloques pareados:
  total Δ −14.7 ± 9.6 (z −1.53, n=7,680) · solo-BTN Δ −3.2 ± 20.5
  (z −0.16, n=1,280) · 216/7,680 manos distintas.

## Salvedad de medición (A-186, registro en plo6-engine/docs/anomalias.md)
- Las cartas sí son idénticas entre brazos (el RNG de la mesa solo
  barajea; stacks a 100 bb cada mano), pero la semilla de decisión
  lleva un contador global (`_decision_seq`) y cada perfil PPL un RNG
  secuencial: tras la primera decisión cambiada (siempre una mano BTN,
  verificado bloque a bloque), el ruido de decisión diverge el resto
  del bloque. Por eso un parámetro que solo muerde en BTN mueve manos
  no-BTN: el total negativo de ambos brazos lo domina Cash bloque 3
  (BTNP03: 145 manos distintas, 116 no-BTN, −1,776.5 bb no-BTN contra
  −279.2 bb BTN; BTNM03: −1,083.4 bb no-BTN). Diagnóstico de
  sensibilidad, NO veredicto: sin Cash b3, BTNP03 total +3.7 ± 4.6
  (z +0.80) / BTN +6.3 ± 16.3 (z +0.38) y BTNM03 total +2.3 ± 3.5
  (z +0.66) / BTN +14.1 ± 12.9 (z +1.09). El EE mano a mano subestima
  la correlación por bloque, así que tampoco el z negativo del total
  prueba daño.

## Veredicto
- Contra la vara de la casa (z ≥ +1.5 y |Δ| ≥ 2): **ninguna dirección
  firma** — ni disciplina (+0.03) ni alivio (−0.03), en total ni en
  solo-BTN, con o sin el bloque de cascada. Es cribado config A: un
  positivo habría exigido validación (C/pareja y más bloques) antes de
  adoptar, y no lo hubo. **NADA se adopta; `position_postflop_margin_shift`
  queda como estaba (SB/BB +0.03, BTN sin desplazamiento).** La deuda
  queda medida y sin candidato que la cobre a este tamaño; si se
  re-abre, primero conviene cerrar A-186 (semillas por mano) para que
  el pareo mida el parámetro y no la cascada. Decisión del Ingeniero.
