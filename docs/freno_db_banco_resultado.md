# Banco del FRENO DE DOBLE BOARD — resultado

**Fecha de cierre:** 2026-12-14 19:05 CST (conductor: 384/384 unidades, 0 fallos; agregación corrida por la vigilancia el 2026-12-14 19:09 CST).
**Diseño:** `docs/freno_db_banco_diseno.md`. **Serie:** 3,100,000. **Marcha:** C2_SUELTO, configuración A, 8 perfiles, 46,080 manos por brazo.
**Resumen máquina:** `benchmarks/freno_db_runs/resumen.json`.

## Números (pareado contra la base DBF-SUELTO, freno apagado)

| Brazo | Nivel A (bb/100) | Δ pareado ± EE | z | D6 n | CALL final neto |
|---|---|---|---|---|---|
| DBF-SUELTO (base) | −19.00 ± 7.71 | — | — | 821 | +6,869.9 bb (971 manos) |
| DBF-SUELTO-ESP | −19.16 ± 7.70 | −0.15 ± 0.16 | −0.94 | 817 | +6,915.2 bb (969 manos) |
| DBF-SUELTO-LAX | −19.16 ± 7.70 | −0.15 ± 0.16 | −0.94 | 817 | +6,915.2 bb (969 manos) |
| DBF-SUELTO-DUR | −19.16 ± 7.70 | −0.15 ± 0.16 | −0.94 | 817 | +6,915.2 bb (969 manos) |

Las tres configuraciones producen resultados idénticos entre sí: el freno apenas dispara en esta marcha (D6 pasa de 821 a 817 decisiones; los folds D6 no cambian, 713 en todos los brazos; en river no cambia nada: 139 decisiones, 106 folds en los cuatro brazos). Por perfil, el único movimiento es FastFred_plo5 (Δ −0.97 ± 0.97, z −1.00) y MTT-SNGplo5 / SAT_PLO5 (Δ −0.12 ± 0.59, z −0.20); el resto es 0.00 exacto.

## Veredicto

**NINGUNA configuración firma.** La vara de adopción (z ≥ +1.5 y |Δ| ≥ 2 bb/100) queda muy lejos: el efecto medido es Δ −0.15 bb/100 con z −0.94, es decir, nulo a ligeramente negativo. El freno de doble board queda **APAGADO** en C2_SUELTO.

La adopción de cualquier configuración era decisión nueva del Ingeniero, no automática; con este resultado no hay nada que adoptar. Todo en local, sin despliegue.
