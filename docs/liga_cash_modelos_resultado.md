# Liga de cash de modelos — resultado

**Fecha de cierre:** 2026-12-14 21:09 CST (conductor: «FIN: 72/72 sesiones en disco», 0 fallos; agregación corrida por la vigilancia el 2026-12-14 21:28 CST).
**Diseño:** `docs/liga_diseno.md`. **Serie:** 4,000,000. Stacks persistentes por sesión (recarga solo al inicio de mano con stack ≤20%, contada en el neto), 24 sesiones por variante, 10,080 manos por modelo y variante.
**Resumen máquina:** `benchmarks/liga_cash_runs/resumen_liga.json`.

## Tabla (bb/100 ± EE entre sesiones; recargas contadas en el neto)

### PLO5
| Modelo | Neto (bb) | bb/100 ± EE | Recargas |
|---|---|---|---|
| EQUILIBRADO | +9,782.40 | +97.05 ± 85.81 | 205 |
| AGRESIVO | +8,024.93 | +79.61 ± 75.33 | 212 |
| SEGURO | +6,774.76 | +67.21 ± 64.03 | 124 |
| C2_BASE | −3,461.80 | −34.34 ± 36.41 | 123 |
| C2_SUELTO | −7,442.18 | −73.83 ± 35.79 | 161 |
| C2_MUY_SUELTO | −13,678.11 | −135.70 ± 83.45 | 311 |

Empate técnico con el líder (diferencias pareadas por sesión): todos los demás modelos — los errores entre sesiones son grandes y ningún orden interno de PLO5 queda firmado por esta liga.

### PLO5 doble board
| Modelo | Neto (bb) | bb/100 ± EE | Recargas |
|---|---|---|---|
| CEREBRO_1 | +4,270.65 | +42.37 ± 20.70 | 44 |
| C2_MUY_SUELTO | +3,538.63 | +35.11 ± 20.55 | 51 |
| EQUILIBRADO | −140.10 | −1.39 ± 23.52 | 56 |
| CEREBRO_2 | −1,179.58 | −11.70 ± 8.41 | 32 |
| C2_BASE | −1,835.33 | −18.21 ± 10.75 | 39 |
| C2_SUELTO | −4,654.27 | −46.17 ± 9.36 | 58 |

Empate técnico con el líder: C2_MUY_SUELTO y EQUILIBRADO. CEREBRO_1 lidera con el error más chico de la liga.

### Hold'em
| Modelo | Neto (bb) | bb/100 ± EE | Recargas |
|---|---|---|---|
| LAB_M012 | +37,137.28 | +368.43 ± 172.39 | 265 |
| LAB_M012_F2 | +20,629.40 | +204.66 ± 157.29 | 343 |
| CLASE_EQUILIBRADO | −5,582.32 | −55.38 ± 106.17 | 336 |
| VIVO_SEGURO | −13,219.42 | −131.15 ± 71.85 | 275 |
| VIVO_EQUILIBRADO | −18,116.99 | −179.73 ± 100.79 | 360 |
| VIVO_AGRESIVO | −20,847.95 | −206.82 ± 112.81 | 429 |

Empate técnico con el líder: LAB_M012_F2 y CLASE_EQUILIBRADO (errores entre sesiones enormes en Hold'em). Los tres perfiles VIVOS pierden contra el campo de laboratorio.

## Autopsia de perdedores (costo atribuido por patrón; los patrones se solapan — una misma mano puede contar en varios — así que los costos NO se suman entre sí)

- **C2_MUY_SUELTO (PLO5, −13,678 bb):** su sangrado está en los pozos grandes (p4: 800 manos, costo −121,562 bb sobre 155,459 invertidas) y en calls caros postflop (p3: −61,693 bb). Propuesta: frenar la entrada a pozos grandes sin ventaja y endurecer el call caro en river; es el modelo con más recargas de PLO5 (311).
- **C2_SUELTO (PLO5 −7,442 bb; PLO5DB −4,654 bb):** el patrón dominante es pagar preflop y no llegar a showdown (p1: −20,811 bb en 1,733 manos en PLO5; −9,528 bb en 1,213 manos en DB) — paga y abandona casi todo lo invertido. Propuesta: recortar el rango de pago preflop sin posición o subir/foldear en vez de pagar.
- **C2_BASE (PLO5 −3,462 bb; PLO5DB −1,835 bb):** mismo patrón p1 (−15,611 bb en 1,568 manos; −5,520 bb en 1,014). Propuesta: la misma disciplina de pago preflop; en DB además pozos grandes (p4 −4,132 bb en solo 87 manos).
- **CEREBRO_2 (PLO5DB, −1,180 bb):** p1 −4,786 bb en 949 manos; sus calls tardíos son baratos y pocos (p2 −701 bb), así que su fuga es casi toda preflop. Propuesta: pagar menos preflop en doble board.
- **EQUILIBRADO (PLO5DB, −140 bb):** prácticamente en cero; su costo mayor es p3 (−9,772 bb) compensado por el resto del juego. Sin mejora propuesta por esta liga.
- **VIVOS de Hold'em (SEGURO −13,219; EQUILIBRADO −18,117; AGRESIVO −20,848 bb):** los tres pierden en el mismo sitio: pozos grandes (p4: −86,915 / −155,147 / −178,337 bb de costo atribuido) y calls caros postflop (p3: −49,857 / −79,931 / −80,314 bb), con la defensa de ciegas también cara (p5: −43,121 / −65,045 / −70,682 bb). Propuesta común: techo de compromiso en pozos grandes sin mano hecha y revisión de la defensa de ciegas; AGRESIVO además es el de más recargas de toda la liga (429).

## Veredicto

Liga completa y liquidada. **Ganar la liga no adopta nada**: ninguna mejora de la autopsia se aplica; quedan como propuestas para decisión del Ingeniero. Todo en local, sin despliegue.
