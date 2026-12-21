# Banco B1 — los dos pisos firmados, dentro del equipo (PLO5 cash)

Orden del Ingeniero (2026-12-17 00:39–00:43 CST): modificar los
cerebros para que mejoren y se note, medido pareado con las
mismas manos. Candidato 1 del diagnóstico
`docs/diagnostico_equipo_fugas_2026-12-17.md` (§7.1).

## Diseño (asentado antes de correr)

- **Pregunta:** cuánto de la pérdida de equipo recuperan, en
  contexto de equipo, las dos adopciones que ya firmaron en
  solitario y esperan la palabra del Ingeniero:
  `cont_call_margin_floor = 0.10` (extensión de llamadas
  delgadas, pooled Δ +4.56 ± 1.67, z +2.73; alcance firmado
  C2_BASE) y `turn_call_margin_floor = 0.15` (banco de turn,
  pooled Δ +3.07 ± 1.75, z +1.76; alcance firmado global en
  Policy). Los bancos de equipo corrieron con ambas en 0.0; el
  diagnóstico atribuye parte de la pérdida de equipo a esas dos
  fugas viejas sin remedio aplicado.
- **Brazos:** B1-OFF = estado adoptado actual (pisos en 0.0);
  B1-ON = ambos pisos activos a la vez en las tres policies del
  trío, vía copias `dataclasses.replace` en el runner (la Policy
  viva no se toca). **Este banco NO adopta los pisos.**
- **Alcance:** los 5 tríos de la validación del banco de equipo
  (53 SUE-SUE-MSU, 37 AGR-AGR-BAS, 44 AGR-SUE-MSU, 19
  SEG-SUE-MSU, 0 SEG-SEG-SEG) × los 8 perfiles PPL originales ×
  960 manos = 40 unidades/brazo, 38,400 manos pareadas.
- **Serie 6,300,000** (fresca; la misma semilla en ambos brazos
  por trío/perfil/bloque: cartas idénticas mano a mano, arnés
  A-186). Autopsia por bloque como en el banco de equipo.
- **Métrica:** Δ pareado ON − OFF del neto del equipo, bb/100,
  pooled y por trío. **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100.
- Lanzamiento: `benchmarks/equipo_pisos_runs/LANZAMIENTO.md`;
  manifiesto `benchmarks/equipo_pisos_jobs.json`; agregador
  `benchmarks/aggregate_equipo_bancos.py`.

## Piloto

`benchmarks/piloto_bancos_equipo_2026-12-17.py` (1 bloque de 240
manos por brazo, trío 53 vs Cash_plo5, en memoria), corrido
2026-12-17: **OK** — el brazo ON difiere del OFF en 16 manos y
el piso de turn aplicó en 136 decisiones del bloque (conteo
leído de las explicaciones reales de `decide`). La palanca
muerde en contexto de equipo.

## Lanzamiento

Lanzado 2026-12-17 como unidad systemd transitoria
`equipo-pisos-vigilancia` (comando exacto en el LANZAMIENTO);
conductor confirmó 80 unidades y el primer bloque quedó en CPU.

## Veredicto (cerrado 2026-12-18 06:27 CST)

**NO FIRMA en pooled.** Banco cerrado 80/80 (40/40 por brazo,
0 unidades sin pareja; 38,400 manos pareadas, serie 6,300,000).
Agregación corrida por la vigilancia con el comando exacto del
LANZAMIENTO (`aggregate_equipo_bancos.py`, exit 0); resumen en
`benchmarks/equipo_pisos_runs/resumen_b1.json`.

- **Pooled: Δ ON − OFF = +3.56 ± 4.90 bb/100, z +0.73** —
  bajo la vara (z ≥ +1.5 y |Δ| ≥ 2). Neto OFF −37.90 bb/100,
  neto ON −34.33 bb/100: los pisos recortan la pérdida en
  equipo, pero sin firma estadística, y ambos brazos siguen
  en neto negativo.
- **Por trío:** solo el trío 37 (AGR-AGR-BAS) firma por
  separado (Δ +16.15 ± 8.24, z +1.96). Trío 0: +4.69 ± 5.41
  (z +0.87); trío 44: +0.86 ± 13.28 (z +0.06); trío 19:
  −2.55 ± 12.37 (z −0.21); trío 53: −1.32 ± 13.19 (z −0.10).
  Ningún otro trío firma.

**Nada se adopta** con este banco: la adopción de los pisos
sigue esperando la palabra del Ingeniero.
