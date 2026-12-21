# Banco B4 — Sizing por calle (multiplicador flop/turn ×1.3)

**Estado: CERRADO 2026-12-18 21:01 CST (80/80, fallos=0). NO FIRMA.** Diseño en
`benchmarks/equipo_sizing_runs/LANZAMIENTO.md`; manifiesto en
`benchmarks/equipo_sizing_jobs.json` (serie 6,700,000).
Evidencia que lo motiva: `docs/auditoria_sizing_2026-12-18.md`.

## Diseño en breve

- Perilla: `Policy.sizing_street_mult` (flop, turn, river),
  default (1.0, 1.0, 1.0) = identidad
  (`tests/test_sizing_street_mult.py`, 5 tests verdes).
- Brazos: B4-OFF (1.0, 1.0, 1.0) vs B4-ON (1.3, 1.3, 1.0),
  pareados por semilla (arnés A-186).
- Alcance: solo marchas C2 (decisión del Ingeniero 2026-12-18
  00:14 CST). Tríos 46 (BAS×3), 52 (SUE×3), 55 (MSU×3),
  50 (BAS-SUE-MSU), 53 (SUE-SUE-MSU); 8 perfiles PPL; bloques
  de 960 manos; 40 unidades por brazo.
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100, pooled y por trío.
- Agregación: `aggregate_equipo_bancos.py --phase-off B4-OFF
  --phase-on B4-ON` (comando exacto en el LANZAMIENTO).

## Piloto (2026-12-18, antes de lanzar) — CERRADO

Trío 46 (BAS-BAS-BAS) vs Cash_plo5, 240 manos por brazo, misma
semilla 6,700,000, en `benchmarks/equipo_sizing_piloto/`
(645 s OFF y 610 s ON bajo contención de CPU). Fracciones
reconstruidas con el método de la auditoría:

| Calle | OFF (fracción × n) | ON (fracción × n) |
|---|---|---|
| Flop | 0.50×6, 0.75×12, 1.00×20 | **0.65×6, 0.97–0.98×12**, 1.00×20 |
| Turn | 0.50×11, 0.75×8, 1.00×5 | **0.65×9, 0.97–0.98×9**, 1.00×5 |
| River | 0.50×3, 0.75×2, 1.00×14 | 0.50×3, 0.75×2, 1.00×13 (idéntico: mult river = 1.0) |

La perilla mueve exactamente lo diseñado: el escalón bajo pasa
de 0.50 a 0.65 en flop y turn, el medio de 0.75 a ~0.98, el
alto queda en el tope 1.00 y el river no se mueve. El neto del
piloto (OFF −299.84 bb, ON −431.63 bb en 240 manos) es UN solo
bloque: no es evidencia de nada y no se lee como veredicto —
el piloto solo verifica mecánica.

## Veredicto (cierre 2026-12-18 21:01 CST)

Conductor: `FIN unidades=80 fallos=0` (journal de
`equipo-sizing-vigilancia.service`, 21:01:30 CST). Conteo en
disco verificado por la vigilancia: OFF 40/40, ON 40/40.
Agregación corrida por la vigilancia con el comando exacto del
LANZAMIENTO (`aggregate_equipo_bancos.py --phase-off B4-OFF
--phase-on B4-ON`, exit 0; salida en
`benchmarks/equipo_sizing_runs/resumen_b4.json`): 40 bloques
pareados, 38,400 manos, 0 sin pareja.

| Alcance | Neto OFF (bb/100) | Neto ON (bb/100) | Δ ON−OFF | z | Firma |
|---|---|---|---|---|---|
| Pooled | +2.31 | +1.23 | −1.07 ± 3.52 | −0.30 | NO |
| Trío 46 BAS×3 | −10.85 | −8.62 | +2.22 ± 7.56 | +0.29 | NO |
| Trío 50 BAS-SUE-MSU | +8.33 | +9.87 | +1.55 ± 7.28 | +0.21 | NO |
| Trío 52 SUE×3 | +4.34 | −0.37 | −4.71 ± 7.04 | −0.67 | NO |
| Trío 53 SUE-SUE-MSU | +8.93 | +7.66 | −1.27 ± 7.56 | −0.17 | NO |
| Trío 55 MSU×3 | +0.79 | −2.37 | −3.16 ± 9.69 | −0.33 | NO |

**NO FIRMA** (vara z ≥ +1.5 y |Δ| ≥ 2): el multiplicador de
sizing por calle (1.3, 1.3, 1.0) no recupera neto pareado ni
pooled ni en ningún trío; el Δ pooled es levemente negativo
dentro del ruido. La perilla `sizing_street_mult` queda en su
default (1.0, 1.0, 1.0). **Nada adoptado** — la adopción sigue
siendo palabra del Ingeniero. Banco CERRADO, no se relanza.
