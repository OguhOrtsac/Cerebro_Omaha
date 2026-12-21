# Banco de equipo PLO5 cash — qué trío de modelos conviene

Orden del Ingeniero (2026-12-15 15:20–15:25 CST): «calar los
modelos en forma de equipo… prender el interruptor de ver las
cartas de los compañeros y ponerlos a jugar de nuevo ya con las
correcciones; saber qué nos conviene sobre todo cuando son 3, qué
perfiles elegir, ir combinando». Aclaraciones suyas del mismo día
que fijan este diseño:

1. **La mesa de PLO5 es de 6 jugadores, no de 7**: 3 héroes en
   equipo + 3 rivales.
2. **El equipo siempre debe estar prendido**: no hay brazo OFF ni
   Δ ON−OFF. La pregunta es de combinatoria — qué perfiles se
   adaptan mejor a sus compañeros (p. ej. SUELTO con 2 MUY_SUELTO,
   o BASE con SUELTO y MUY_SUELTO).
3. **Autopsia obligatoria desde el piloto**: por trío y en local,
   dónde pierde el equipo (por calle y por tipo de decisión
   final), ciegas según montos apostados por calle con cortes por
   tamaño de inversión, y quién del trío gana/pierde y en qué
   calle — guardado por bloque para mejorar sin re-correr.
4. **El campo rival es el campo PPL/Shanky fuerte de siempre**:
   los 8 perfiles de los bancos de paquete2, originales sin
   modificar, rotados por bloque. Lo «mejorado» es nuestro lado:
   las correcciones adoptadas + la capa de equipo.

## El interruptor, verificado en código

El interruptor real del producto es `vista_companeros`
(`feed_config.json`, default PRENDIDO; con él apagado el cerebro
trata al compañero como rival desconocido — test
`tests/test_interruptor_companeros.py`). En el arnés de bancos su
equivalente es la inyección de `partner_hands`/`partner_actives`
en `brain.decide`: sin inyección no hay vista de equipo; con
inyección, las cartas de los compañeros cuentan como muertas, la
equity se calcula contra sus manos reales y las jugadas de equipo
de la `Policy` (ESCALADA y demás) pueden disparar.

La mesa (`table.Table`) solo soportaba pareja (2 héroes). Se
construyó la config **«trio»**: asientos 0, 1, 2 héroes, cada uno
con su modelo (`seat_policies`), generalizando la plomería de la
pareja a dos socios (activos como manos conocidas que descuentan
rival desconocido; retirados como cartas muertas según
`folded_partner_dead_only`, que los 6 modelos traen en True). La
config es opt-in: sin pedirla la mesa se comporta bit a bit como
siempre (identidad probada en `tests/test_equipo_trio.py`, 4/4,
incluido que el conteo en sombra no altera ni una decisión).

Los modelos juegan con el estado ADOPTADO vigente, verificado por
ejecución: freno de resubida ESP ON en C2_BASE y C2_SUELTO, OFF
en MUY_SUELTO; `team_escalation_min_combined = 0.75` en
EQUILIBRADO y las tres marchas C2 (SEGURO y AGRESIVO sin
escalada); llamadas delgadas, piso de turn y demás perillas no
adoptadas en 0.0 — no se encendió nada para este banco.

Referencia histórica (motor viejo, no paquete2): equipo de 2 =
nulo; equipo de 3 firmó positivo solo por información. Este banco
no re-mide ese Δ (no hay brazo OFF): rankea tríos con la capa
prendida.

## Diseño

- **Mesa**: 6-max, `Table` config «trio», stacks de 100 bb por
  mano (cada mano es una medición independiente, como en los
  bancos previos), sin rake, invariantes activas.
- **Campo rival**: asientos 3, 4, 5 con copias del perfil PPL del
  bloque. Los 8 perfiles, por nombre: `Cash_plo5`,
  `FastFred_plo5`, `MTT-SNGplo5`, `NIT_plo5`,
  `Raise_Pot_Cash_plo5`, `Raise_Pot_VPIP_plo5`, `SAT_PLO5`,
  `VPIP_plo5` — los mismos de los bancos previos de paquete2,
  originales sin modificar. **Ninguno queda fuera**: los 8 ya
  jugaban esta misma mesa de 6 en PLO5 cash (configs A/C del
  banco Shanky), así que no hay sustituciones que declarar. Cada
  trío enfrenta a los 8 (un bloque por perfil).
- **Tríos**: las **56 combinaciones con repetición** de los 6
  modelos (SEGURO, EQUILIBRADO, AGRESIVO, C2_BASE, C2_SUELTO,
  C2_MUY_SUELTO) de 3 en 3. Dentro del trío, los modelos se
  sientan en orden canónico (asientos 0, 1, 2); el botón rota y
  cada asiento es BTN el mismo número de manos por bloque, así
  que la posición se promedia. Las permutaciones de asiento del
  mismo trío NO se miden por separado (declarado).
- **Semillas pareadas entre tríos** (arnés A-186): la semilla de
  bloque depende solo de perfil y bloque
  (`serie + índice_perfil×100 + bloque`), nunca del trío: todos
  los tríos reciben las mismas cartas mano a mano contra el
  mismo campo. Por eso el ranking del cribado se ordena por el
  **Δ pareado contra el campo** (por mano, el neto del trío
  menos la media de los demás tríos en esa misma mano), que
  cancela la suerte de cartas; el neto crudo ± su error va al
  lado, como se pidió.
- **Fase 1 — CRIBADO** (serie **4,900,000**, verificada libre en
  disco): 56 tríos × 8 perfiles × 1 bloque × **240 manos** =
  448 unidades, 1,920 manos por trío, 107,520 manos totales.
- **Fase 2 — VALIDACIÓN FRESCA**: los **5 mejores** tríos del
  cribado (por Δ pareado) se re-miden con semillas nuevas de la
  subserie **4,960,000**: 8 perfiles × 1 bloque × **960 manos** =
  40 unidades, 7,680 manos por trío (el volumen completo de los
  bancos previos). **El veredicto «qué trío conviene» sale de la
  validación, no del cribado.**
- **Métrica**: neto del equipo (suma de los 3 asientos) por 100
  manos con su error; por asiento/modelo como secundario.
- **Actividad de la capa**: conteo en sombra — por cada decisión
  héroe se computa la decisión contrafactual sin equipo con la
  misma semilla pura del spot; se registra si la capa cambió la
  acción o el monto, y qué jugadas de equipo dispararon
  (INVITACION/ESCALADA/NO_EXPULSION/SANDWICH). Así se ve qué
  tríos de verdad se coordinan y cuáles casi no se hablan.
- **Autopsia por bloque** (sidecar `*.autopsy.json` junto a cada
  bloque, desde el piloto): por mano y asiento héroe — inversión
  por calle (fotos de la contribución al cierre de cada ronda,
  ciegas incluidas en preflop), cobro, delta, tipo de fin (fold
  en qué calle / showdown / último en pie); por decisión héroe —
  calle, acción, to_call, bote, jugada de equipo y código de
  sombra. El agregador produce los cortes: neto por calle de fin
  y tipo de fin, inversión vs cobro por calle, bandas de
  inversión (0–2, 2–5, 5–10, 10–25, 25–50, 50+ bb) con y sin
  showdown, calls caros (to_call ≥ 10 bb) y su neto, pozos
  grandes del equipo perdidos (inversión ≥ 50 bb) y neto por
  asiento por calle. Todo queda en local para mejorar sin
  re-correr.

## Piloto (2026-12-15, 120 manos por unidad, con sombra)

| Unidad | Costo | Decisiones héroe | Cambió acción | Cambió monto | Jugadas |
|---|---|---|---|---|---|
| BAS-SUE-MSU vs Cash | 208.5 s (1.74 s/mano) | 818 | 190 (23.2%) | 22 | ESCALADA ×21 |
| SEG-SEG-SEG vs FastFred | 115.0 s (0.96 s/mano) | 584 | 111 (19.0%) | 11 | — |

La capa actúa, y mucho: entre una quinta y una cuarta parte de
las decisiones cambian por la vista de equipo. Los códigos de
sombra del sidecar de autopsia cuadran al número con el contador
de la mesa en ambas unidades. Costo medio medido ≈ **1.35
s/mano**: cribado ≈ 40 h y validación ≈ 2.9 h por trío a un
hilo, con checkpoints por unidad (relanzable sin repetir).

Honestidad de varianza: el neto de equipo por mano tiene
desviación de 21–52 bb según campo/trío; el error del neto crudo
a 1,920 manos es grande (±~100 bb/100). Por eso el cribado solo
nomina (con el Δ pareado, mucho más fino) y la validación fresca
a 7,680 manos decide.

## Estado

- Config «trio» construida; tests `tests/test_equipo_trio.py`
  4/4; suite completa: ver LANZAMIENTO.md.
- Cribado lanzado (ver `benchmarks/equipo_plo5_runs/
  LANZAMIENTO.md`): 448/448 CERRADO el 2026-12-16; validación
  fresca de los 5 mejores CERRADA el 2026-12-17 (40/40,
  serie 4,960,000): ningún trío firma (veredicto abajo).

## Veredicto del cribado

CERRADO 2026-12-16 14:14 CST: 448/448 unidades, 0 fallos
(conductor FIN). Agregación corrida el 2026-12-16 14:28
(`resumen_cribado.json`, 56 tríos medidos, 1,920 manos/trío).
Ranking por Δ pareado contra el campo (bb/100):

| # | Trío | Pareado/100 | Neto/100 |
|---|------|-------------|----------|
| 1 | SUE-SUE-MSU (53) | +80.23 ± 48.35 | −45.18 |
| 2 | AGR-AGR-BAS (37) | +65.94 ± 44.57 | −59.22 |
| 3 | AGR-SUE-MSU (44) | +62.27 ± 51.04 | −62.82 |
| 4 | SEG-SUE-MSU (19) | +54.81 ± 43.90 | −70.15 |
| 5 | SEG-SEG-SEG (0) | +53.42 ± 55.26 | −71.52 |
| 6 | MSU-MSU-MSU (55) | +47.01 ± 65.27 | −77.81 |

Lectura honesta: TODOS los tríos pierden en neto crudo contra
este campo; el cribado solo ordena por el Δ pareado (quién
pierde menos / rinde mejor con las mismas cartas). Ningún Δ
pareado firma contra cero a este volumen (el mejor, +80.23 ±
48.35, z ≈ +1.66, es nominación, no veredicto). La validación
fresca decide.

Validación fresca LANZADA 2026-12-16 14:29 CST: los 5 mejores
tríos (53, 37, 44, 19, 0), subserie 4,960,000, 40 unidades de
960 manos en la misma unidad systemd
`equipo-plo5-vigilancia` con `equipo_validacion_jobs.json`.

## Veredicto final (validación fresca)

CERRADO 2026-12-17 00:48 CST: validación 40/40 unidades,
0 fallos (la unidad `equipo-plo5-vigilancia` terminó normal).
Agregación corrida el 2026-12-17 (`resumen_validacion.json`,
5 tríos, 7,680 manos/trío; la agregación necesitó la corrección
A-199: el agregador no filtraba por fase y el cribado convive en
el mismo directorio). Ranking por Δ pareado contra el campo
(bb/100):

| # | Trío | Pareado/100 | Neto/100 |
|---|------|-------------|----------|
| 1 | SUE-SUE-MSU (53) | +21.78 ± 21.04 | −25.73 ± 41.37 |
| 2 | SEG-SUE-MSU (19) | +19.79 ± 22.60 | −27.32 ± 39.59 |
| 3 | SEG-SEG-SEG (0) | +7.10 ± 32.19 | −37.48 ± 23.18 |
| 4 | AGR-SUE-MSU (44) | −7.88 ± 20.65 | −49.46 ± 43.15 |
| 5 | AGR-AGR-BAS (37) | −40.78 ± 28.63 | −75.77 ± 36.30 |

**Veredicto: NINGÚN TRÍO FIRMA.** El mejor Δ pareado
(SUE-SUE-MSU, +21.78) queda en z ≈ +1.03, bajo la vara
(z ≥ +1.5 y |Δ| ≥ 2), y los cinco tríos pierden en neto crudo
contra el campo. El orden del cribado se mantiene en la cabeza
(SUE-SUE-MSU y SEG-SUE-MSU arriba), pero sin firma no hay
adopción. Nada se adopta con este banco: encender o fijar un
trío en producción es decisión posterior del Ingeniero con el
veredicto en la mano.
