# Adopción sb_range_bet_mult β=1.0 — 2026-12-20

**Orden:** palabra del Ingeniero Hugo Ortsac en el chat «Proyecto Omaha»,
2026-12-20 17:55 CST (opción tocada en el widget de decisión presentado
tras el cierre del banco B6).

**Evidencia (banco B6-EQUITY-RANGO-TAMAÑO, cerrado 2026-12-20 05:42,
176/176):** FIRMÓ en ambos cortes sobre la vara z ≥ +1.5 y |Δ| ≥ 2 —
equipo Δ +12.44 ± 2.93 bb/100, z +4.25 (neto +13.52 → +25.95; firman
los tríos 55/53/50, los cinco en positivo); individual Δ +5.98 ± 2.09,
z +2.86 (neto −10.58 → −4.60; firman SUELTO y MUY_SUELTO).
Veredicto: `docs/banco_equity_rango_tamano_resultado.md`.

**Cambio aplicado (solo local, sin despliegue ni GitHub):**
- `src/plo6_engine/db_brains.py`: `'sb_range_bet_mult': 1.0` en
  `_CEREBRO_2_FIELDS` (foto CEREBRO_2), con comentario de adopción.
- `src/plo6_engine/cerebro2_variantes.py`: `'sb_range_bet_mult': 1.0`
  en `_BASE_FIELDS`; las marchas SUELTO y MUY_SUELTO lo heredan.
- Alcance intacto fuera de C2: default de la clase `Policy` en 0.0,
  CEREBRO_1 en 0.0, perfiles vivos (PROFILES) en 0.0 — verificado
  por ejecución.

**Guardas actualizadas:** la adopción rompió las guardas de alcance
que afirmaban β=0.0 en las marchas y la referencia «solo α» de
`tests/test_sb_range_bet_mult.py` (heredaba β de la nueva BASE);
ambos archivos de tests (`test_sb_range_bet_mult.py`,
`test_sb_range_fine_blend.py`) quedaron con el alcance adoptado:
marchas C2 = 1.0, resto = 0.0, referencias OFF explícitas.
Batería sb_range (alpha + bet_mult + fine_blend): **23/23 passed**.
Humos: **13/13 PASS**.

**Banco B7 no se toca:** sus brazos fijan α y β por manifiesto
(`--knobs` con `dataclasses.replace`), así que la adopción de
producción no altera ninguna unidad de B7 en curso.

**Nota de gobierno (misma sesión, 2026-12-20 17:57):** el Ingeniero
delegó las adopciones futuras: Chessai analiza si conviene, decide y
adopta sin preguntar, con verificación 2–3 veces antes de adoptar.
Despliegue y GitHub siguen reservados a su palabra.
