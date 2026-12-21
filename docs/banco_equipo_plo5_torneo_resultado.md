# Banco de equipo en torneo PLO5 — diseño, piloto y veredicto

Encargo del Ingeniero (2026-12-15): calar los modelos **en
forma de equipo** en PLO5 modo torneo, con el interruptor de
ver las cartas de los compañeros **prendido**, ya con las
correcciones adoptadas, para saber qué perfiles se adaptan
mejor a sus compañeros (sus ejemplos: SUELTO con dos
MUY_SUELTO; BASE con SUELTO y MUY_SUELTO) e ir combinando.

Correcciones del propio Ingeniero asentadas antes de correr:
la mesa es de **6 jugadores** (no 9 ni 7) y el equipo va
**siempre prendido** (no hay brazo OFF: la pregunta es de
combinatoria entre tríos, no de capa sí/no).

## 1. Diseño

- SNG PLO5 6-max sobre `tournament.Tournament`: 3 asientos del
  equipo (0-2) + 3 rivales PPL; stack 1500, escalera de ciegas
  del motor, buy-in 100, premios **300/180/120** (50/30/20).
- Capa de equipo ON siempre: visión de cartas de compañeros
  (activo = mano conocida; foldeado = cartas muertas) +
  coordinación postflop `team_policy` (reglas medidas de
  colisiones) + modo torneo con puerta ICM como está. Freno
  de torneo descartado, no se revive.
- Los 56 tríos con repetición sobre SEGURO, EQUILIBRADO,
  AGRESIVO, C2_BASE, C2_SUELTO, C2_MUY_SUELTO, con el estado
  adoptado vigente (freno ESP ON en BASE/SUELTO, OFF en
  MUY_SUELTO; margen Hold'em no aplica — esto es Omaha).
- Campo rival: los 8 perfiles PPL originales de los bancos
  previos, en 4 tríos rotados por unidad (tabla en
  `benchmarks/equipo_torneo_runs/LANZAMIENTO.md`), sin
  modificar.
- Métrica: ROI del equipo por SNG. Vara del veredicto:
  z ≥ +1.5 y |Δ| ≥ 2 puntos de ROI, **sobre la validación
  fresca**, no sobre el cribado.
- Fases: cribado serie **5,000,000** (224 unidades, 5,600 SNG,
  100 por trío) y validación fresca subserie **5,500,000**
  (los ~5 mejores, 400 SNG por trío).
- Autopsia por bloque en sidecars `.autopsia.json` (neto e
  inversión por calle y tipo final; calls caros, pozos
  grandes e inversión sin showdown; fase y stack; por
  asiento/modelo) para mejorar sin re-correr.
- Arnés nuevo: `benchmarks/run_equipo_torneo_bench.py`
  (asiento `TeamTournamentSeat` + `ObservedTournament`),
  conductor `benchmarks/drive_equipo_torneo.py`, agregador
  `benchmarks/aggregate_equipo_torneo.py`. Tests:
  `tests/test_banco_equipo_plo5_torneo.py` — **10/10 PASS**
  (56 tríos; visión y descuento de cartas del compañero;
  identidad sin compañeros; la coordinación cede la tercia
  menor en el spot exacto del estudio; consistencia de la
  autopsia; conservación con invariantes del motor).

## 2. Piloto (serie 5,900,000, trío BASE+SUELTO+MUY_SUELTO, campo 0)

- 3 SNG con invariantes: sin violaciones; costo ~32 s/SNG.
- Visión activa en 499/589 decisiones (85%); 67 spots de
  coordinación evaluados, **0 cambios de acción** en 130
  manos: los patrones de colisión son raros a este volumen
  (el cableado está probado por test). La tasa real sale del
  cribado.
- Autopsia orientativa (n=3, no es veredicto): la pérdida se
  concentró en fase final (−11,991 fichas) y en pozos grandes
  perdidos (16 manos, −19,864).

## 3. Cribado (serie 5,000,000) — CERRADO 224/224 (2026-12-17 00:11 CST)

Agregación: `benchmarks/equipo_torneo_runs/resumen_equipo_torneo.json`
(56 tríos, 100 SNG por trío). Ranking por ROI de equipo:

1. C2_SUELTO+C2_SUELTO+C2_SUELTO — ROI +0.0640 ± 0.0550 (z vs 0: +1.16)
2. SEGURO+SEGURO+SEGURO — ROI +0.0400 ± 0.0484 (z +0.83)
3. C2_BASE+C2_SUELTO+SEGURO — ROI +0.0100 ± 0.0508
4. C2_BASE+C2_BASE+C2_MUY_SUELTO — ROI +0.0080 ± 0.0554
5. C2_BASE+SEGURO+SEGURO — ROI +0.0020 ± 0.0526

Solo 5 tríos en positivo y ninguno firma contra cero en el
cribado (el mejor, z +1.16, bajo la vara +1.5); el cribado solo
nomina. Coordinación casi inerte en todo el banco (máx.
coord_changed=1 por trío). Último: AGRESIVO+C2_MUY_SUELTO+
C2_MUY_SUELTO, ROI −0.1540 ± 0.0464.

## 4. Validación fresca (subserie 5,500,000) — CERRADA 20/20 (2026-12-18 03:13 CST)

Manifiesto: `benchmarks/equipo_torneo_validacion_jobs.json`
— los 5 mejores tríos del cribado × 4 campos × 100 SNG por unidad
= 20 unidades, 400 SNG por trío, salida
`benchmarks/equipo_torneo_valid_runs/`. Última unidad en cerrar:
C2_BASE+SEGURO+SEGURO, campo 3 (03:13 CST); la unidad
`equipo-torneo-vigilancia` terminó normal (ya no existe).

Agregación corrida por la vigilancia (2026-12-18 03:27 CST):
`benchmarks/equipo_torneo_valid_runs/resumen_equipo_torneo_valid.json`
(5 tríos, 400 SNG por trío). Ranking por ROI de equipo:

1. SEGURO+SEGURO+SEGURO — ROI −0.0080 ± 0.0246 (z vs 0: −0.33)
2. C2_BASE+C2_BASE+C2_MUY_SUELTO — ROI −0.0370 ± 0.0267 (z −1.38)
3. C2_BASE+C2_SUELTO+SEGURO — ROI −0.0395 ± 0.0264 (z −1.50)
4. C2_BASE+SEGURO+SEGURO — ROI −0.0780 ± 0.0247 (z −3.16)
5. C2_SUELTO+C2_SUELTO+C2_SUELTO — ROI −0.0990 ± 0.0274 (z −3.62)

Coordinación casi inerte también en validación
(coord_changed 1–2 por trío en ~100k decisiones).

## 5. Veredicto

**NINGÚN trío firma a favor en la validación fresca.** Los cinco
tríos nominados por el cribado quedaron en ROI negativo con
semillas nuevas; el mejor (SEGURO×3, −0.0080) es estadísticamente
cero (z −0.33, bajo la vara z ≥ +1.5 y |Δ| ≥ 2) y el nominado nº 1
del cribado (C2_SUELTO×3) firmó EN CONTRA contra cero
(z −3.62). No hay trío recomendado para torneo y **nada se
adopta** por este banco; fijar un trío sigue siendo decisión del
Ingeniero. Corte solo-C2 (decisión 2026-12-18 de apartar la
generación Cerebro 1): el único trío puro C2 validado,
C2_BASE×2+C2_MUY_SUELTO, quedó −0.0370 ± 0.0267, sin firma.
