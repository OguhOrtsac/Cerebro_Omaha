# Adopción 2026-12-19: sb_range_alpha = 1.0 en las tres marchas C2

**Orden:** el Ingeniero Hugo Ortsac adoptó la perilla el 2026-12-19
22:48 CST en el chat «Proyecto Omaha», tras el veredicto del banco
B5-EQUITY-RANGO-SB (176/176, fallos 0):

- Equipo: Δ ON−OFF **+33.08 ± 4.67 bb/100, z +7.08**; neto
  −27.17 → **+5.91 bb/100** (primera vez positivo en el frente solo-C2).
- Individual: Δ **+21.31 ± 2.77 bb/100, z +7.68**; neto
  −57.49 → −36.18; las tres marchas firman solas (MUY_SUELTO
  z +5.84, SUELTO +3.69, BASE +3.44).
- Veredicto completo: `docs/banco_equity_rango_resultado.md`.

**Cambio aplicado (solo local, sin push ni despliegue):**

- `src/plo6_engine/db_brains.py`: `'sb_range_alpha': 1.0` en
  `_CEREBRO_2_FIELDS`, con comentario de registro.
- `src/plo6_engine/cerebro2_variantes.py`: `'sb_range_alpha': 1.0`
  en `_BASE_FIELDS`. C2_SUELTO y C2_MUY_SUELTO la heredan de la
  foto BASE (sus dicts de reemplazo no la pisan).

**Verificado por ejecución el mismo día:**

- C2_BASE / C2_SUELTO / C2_MUY_SUELTO: `sb_range_alpha = 1.0`.
- `sb_range_bet_mult` sigue en **0.0** en las tres marchas (su
  banco B6 sigue en curso; su adopción sigue reservada).
- Frenos sin cambio: BASE/SUELTO `reraised_brake=True`,
  MUY_SUELTO `False`.
- CEREBRO_1 intacto: `sb_range_alpha = 0.0`.
- Default de clase `Policy` intacto: 0.0 (la ruta viva pasa por
  los perfiles/marchas, igual que F2).
- La foto de variantes y el CEREBRO_2 registrado coinciden
  (`_check_foto` al importar, sin error).

**Nota sobre el banco B6 en curso:** sus dos brazos fijan
`sb_range_alpha: 1.0` por perillas explícitas en el manifiesto,
así que esta adopción no altera su medición; el brazo OFF de B6
(α 1.0, β 0.0) es ahora idéntico al estado adoptado.
