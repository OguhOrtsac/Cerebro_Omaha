# Liga de torneo (SNG Hold'em) — resultado

**Fecha de cierre:** 2026-12-14 21:27 CST (conductor: «FIN: 24/24 bloques», 0 fallos; agregación corrida por la vigilancia el 2026-12-14 21:28 CST).
**Diseño:** `docs/liga_diseno.md`. 3 perfiles nuevos de torneo (T_SEGURO, T_EQUILIBRADO, T_AGRESIVO), 8 bloques por perfil, 160 SNG por perfil. El freno de torneo de Hold'em sigue DESCARTADO (no firmó en su banco); no se revivió nada de él.
**Resumen máquina:** `benchmarks/liga_torneo_runs/resumen_liga_torneo.json`.

## Tabla (ROI medio ± EE entre bloques)

| Perfil | SNG | ROI ± EE | Premios | 1ºs | Busts (tempranos <20 manos) |
|---|---|---|---|---|---|
| T_AGRESIVO | 160 | +0.6781 ± 0.1864 | 73 | 64 | 87 (29) |
| T_EQUILIBRADO | 160 | +0.4475 ± 0.1966 | 70 | 47 | 90 (27) |
| T_SEGURO | 160 | +0.1681 ± 0.1479 | 59 | 35 | 101 (21) |

Los tres ROI son positivos. Contra cero: T_AGRESIVO z ≈ +3.6 y T_EQUILIBRADO z ≈ +2.3 firman en positivo; T_SEGURO z ≈ +1.1 no firma. La diferencia AGRESIVO−SEGURO (+0.51, EE combinada ≈ 0.24, z ≈ 2.1 sin parear) favorece al agresivo, pero no se corrió prueba pareada entre perfiles: se reporta como ventaja observada, no como firma formal.

## Autopsia

- **Los tres perfiles pierden fichas en sus CALL finales:** T_SEGURO −4,099 fichas en 303 manos (−13.5/mano), T_EQUILIBRADO −39,528 en 350 (−112.9/mano), T_AGRESIVO −23,271 en 354 (−65.7/mano). El call que cierra la acción es el patrón perdedor común.
- **Burbuja:** los calls de burbuja son casi todos caros: T_SEGURO 135 de 153, T_EQUILIBRADO 193 de 207, T_AGRESIVO 172 de 189. T_EQUILIBRADO es el que más paga en burbuja (207 calls, 159 raises, 222 folds) y el que más pierde por ello. Propuesta: endurecer el rango de call en burbuja, sobre todo en T_EQUILIBRADO, y revisar los calls finales caros en los tres perfiles.
- **Busts tempranos crecen con la agresión** (21 / 27 / 29), pero el agresivo lo compensa con muchos más primeros lugares (64 contra 35 del seguro): su varianza es de «ganar o caer», y en esta muestra gana.
- **T_SEGURO:** entra menos a premios (59/160) y se queda fuera sin pelear (101 busts, el que más, pero los menos tempranos): muere por desgaste, no por errores grandes. Propuesta: algo más de agresión tardía; es el perfil con el call final menos dañino.

## Veredicto

Liga completa y liquidada. **Ganar la liga no adopta nada**: T_AGRESIVO queda como el perfil observado más fuerte en SNG, sin que eso lo encienda ni lo adopte en ningún perfil vivo; las mejoras de la autopsia quedan como propuestas para decisión del Ingeniero. Todo en local, sin despliegue.
