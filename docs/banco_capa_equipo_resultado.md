# Banco B2 — capa de equipo ON/OFF pareada (PLO5 cash)

Orden del Ingeniero (2026-12-17 00:39–00:43 CST): modificar los
cerebros para que mejoren y se note, medido pareado con las
mismas manos. Candidato 2 del diagnóstico
`docs/diagnostico_equipo_fugas_2026-12-17.md` (§7.2).

## Diseño (asentado antes de correr)

- **Pregunta:** ¿la capa de equipo suma o resta en cash? El
  banco de tríos corrió sin brazo OFF por orden expresa (la
  pregunta era combinatoria), así que su efecto causal quedó
  SIN MEDIR en paquete2: en el cribado cambió el 23.07% de las
  acciones y la asociación cruda fue negativa (−198,858 bb en
  manos con cambio vs +62,397 sin cambio), inseparable del
  sesgo de selección. Este banco la mide pareada por primera
  vez.
- **Brazos:** B2-ON = vista de compañeros como hoy
  (``partner_hands`` inyectadas en config trío); B2-OFF = mismo
  trío con el interruptor nuevo de la mesa ``team_vision=False``
  (default True = identidad): el socio tratado como rival
  desconocido — sin inyección de manos, sin descuento de
  desconocidos en la simulación y sin exención de plomería del
  apostador-socio; equivalente al interruptor
  ``vista_companeros`` del producto.
- **Alcance:** los 3 tríos declarados en el diagnóstico (53
  SUE-SUE-MSU, 37 AGR-AGR-BAS, 0 SEG-SEG-SEG) × los 8 perfiles
  PPL originales × 960 manos = 24 unidades/brazo, 23,040 manos
  pareadas.
- **Serie 6,400,000** (fresca; la misma semilla en ambos brazos:
  cartas idénticas mano a mano, arnés A-186). Autopsia por
  bloque como en el banco de equipo.
- **Métrica:** Δ pareado ON − OFF del neto del equipo, bb/100,
  pooled y por trío. **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100. Si
  OFF ≥ ON, la capa se rediseña antes de seguir combinando
  tríos.
- Lanzamiento: `benchmarks/equipo_capa_runs/LANZAMIENTO.md`;
  manifiesto `benchmarks/equipo_capa_jobs.json`; agregador
  `benchmarks/aggregate_equipo_bancos.py`.

## Piloto

`benchmarks/piloto_bancos_equipo_2026-12-17.py` (1 bloque de 240
manos por brazo, trío 53 vs Cash_plo5, en memoria), corrido
2026-12-17: **OK** — ON y OFF difieren en 207 de 240 manos; el
brazo ON registró la actividad de la capa (1,552 decisiones en
sombra, 401 cambios de acción, 39 de monto) y el brazo OFF
registró exactamente cero actividad de la capa, como debe ser
con el socio como rival desconocido.

## Lanzamiento

Lanzado 2026-12-17 como unidad systemd transitoria
`equipo-capa-vigilancia` (comando exacto en el LANZAMIENTO);
el primer bloque quedó verificado en CPU.

## Veredicto (cerrado 2026-12-17 16:47 CST)

**CERRADO 48/48** — la unidad `equipo-capa-vigilancia` terminó
con `FIN unidades=48 fallos=0` a las 16:47:13 CST (fin normal,
no caída). Agregación pareada corrida con el comando exacto
del LANZAMIENTO (`aggregate_equipo_bancos.py`, salida en
`benchmarks/equipo_capa_runs/resumen_b2.json`, exit 0):
24 bloques pareados, 23,040 manos, 0 sin pareja por brazo.

- **Pooled: la capa de equipo FIRMA a favor.** Δ pareado
  ON − OFF = **+43.93 ± 21.93 bb/100, z +2.00** (vara
  z ≥ +1.5 y |Δ| ≥ 2 cumplida). Neto ON −26.22 bb/100 contra
  neto OFF −70.15 bb/100: con la capa se pierde mucho menos.
- **Por trío:** trío 37 (AGR-AGR-BAS) firma solo:
  Δ +97.37 ± 41.10, z +2.37. Trío 53 (SUE-SUE-MSU):
  Δ +21.57 ± 45.49, z +0.47, no firma. Trío 0 (SEG-SEG-SEG):
  Δ +12.86 ± 23.83, z +0.54, no firma.
- **Lectura honesta:** la capa SUMA (su efecto causal es
  positivo y firma pooled), pero no basta: ambos brazos
  quedan en neto negativo. La capa no es la fuga; el
  problema sigue dentro de los cerebros, como marcó el
  diagnóstico de fugas.
- **Nada se adopta** con este banco: solo mide la capa.
