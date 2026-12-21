# Banco de CONTINUACIÓN PREFLOP SIN RESUBIDA — medición 2026-12-14

**Orden:** el Ingeniero Hugo Ortsac, 2026-12-14 00:48 CST («Si la
continuación del preflop también hazla»): levanta la congelación de
preflop del 2026-11-10 **SOLO para este banco**. Ningún otro trabajo
de preflop se toca: PLO6_DB preflop sigue cerrado y apagado, y la
selección preflop PLO6 SB sigue como está.

**Origen:** auditoría de fugas 2026-12-13
(`plo6-engine/docs/auditoria_fugas_2026-12-13.md`), candidata 3: la
fuga de mayor total en fichas — continuación preflop pagando sin
resubida: **n=184 decisiones reales, −7,279 fichas, z −1.88**
(atribución por asiento-mano). La auditoría la dejó como evidencia
por la congelación; este banco la mide.

---

## 1. Reproducción del corte (fuente: historial etapa 2)

Fuente: `plo6-engine/historial/etapa2/manos_reales_e2.sqlite` (corte
2026-12-08 ~18:23 CST), con el apareo decisión↔acción y las
definiciones D1/D6 del análisis de la etapa 2
(`historial/etapa2/analisis_etapa2.py`).

**Definición precisa del corte (declarada):** una decisión cuenta
como «continuación preflop pagando sin resubida» si cumple TODO:

- `calle = 'preflop'` y `por_igualar > 0` (hay apuesta enfrente);
- la acción real del asiento fue **CALL**;
- **NO es un spot D6**: en la misma calle, el héroe NO había
  apostado/subido antes y recibido una resubida encima (la previa
  del héroe en la calle no es bet/raise con un raise rival entre
  esa acción y la decisión). Es decir: el héroe paga frente a la
  apertura (o a la ciega/limpote), no frente a una 3-bet contra su
  propia subida — ese spot ya lo gobierna el freno de resubida.

**Resultado de la reproducción (esta cuadrilla, 2026-12-14):** con
el apareo de la etapa 2, el corte da **n=155 decisiones apareadas,
z = −1.89** en bb/100 (media del neto del asiento-mano atribuido
por decisión, escala bb/100 idéntica a la de la auditoría). El z
reproduce el de la auditoría (−1.88) a la centésima; el n exacto
(155 vs 184) y el total en fichas NO se reproducen con ninguna
normalización probada (factor por mesa bb≥1000→100, ni ×100
universal del grabador): la cuadrilla de auditoría no dejó su
script, y la diferencia de n es consistente con decisiones no
apareables por el apareo secuencial (35 decisiones call preflop
sin acción apareable). Se declara tal cual: **la señal (z) se
confirma; el n y las fichas de la auditoría quedan como su
titular, no como cifra re-derivada aquí.**

## 2. Candidata y knob (declarados ANTES de correr)

La puerta de continuación preflop del cerebro es RELATIVA
(`brain.decide`, rama preflop): `relative_equity = equity ajustada
× n_players` contra `continue_threshold_relative = max(pot_odds_rel
+ preflop_rel_margin + despl. posición, preflop_rel_floor + despl.)
+ despl. subidas + despl. still-to-act`. La fuga dice que pagar
preflop con margen fino (equity − pot odds < +0.10, la misma banda
que pierde en la candidata 1 postflop) no se sostiene.

**Knob nuevo:** `preflop_cont_margin_floor: float = 0.0` en
`plo6_engine.brain.Policy`. **0.0 = apagado = identidad exacta**
(la guarda es `> 0.0`, mismo patrón que `cont_call_margin_floor`).

**Comportamiento con el knob > 0:** solo en preflop, solo
enfrentando apuesta (`to_call > 0`) y solo en el spot del corte
(**no-D6**: `hero_last_action not in ("bet","raise")` o
`raises_since_hero_action == 0`), la puerta de continuación no
puede quedar por debajo de `pot_odds_rel + piso × n_players`
(el piso está en escala absoluta de equity, × n_players lo lleva
a la escala relativa: es el espejo preflop del piso +0.10 de la
candidata 1). La puerta con piso se **topa en la puerta de raise**
(`raise_threshold_relative`): el knob solo puede convertir
CALL → FOLD, nunca RAISE → FOLD. No toca postflop, no toca la
puerta de raise, no toca doble board en especial (la rama preflop
es compartida; el banco mide board sencillo, ver diseño).

**Valor a medir:** piso **0.10** (la banda de la auditoría:
margen < +0.10 pierde, ≥ +0.10 plano).

**Brazo de identidad:** `PC-CERO` (knob presente en 0.0) debe
reproducir `PC-OFF` bit a bit; si no, el banco no vale.

## 3. Diseño del banco (declarado antes de correr)

- **Serie fresca 3,800,000** (sin colisión: usadas 2,100,000 /
  2,400,000 / 2,600,000 / 2,700,000 remedición; 3,100,000 freno
  DB; 3,200,000 BTN fresca; 3,300,000 / 3,400,000 marchas;
  3,500,000 llamadas delgadas).
- Marcha **C2_BASE** tal cual está adoptada hoy (con F2 no aplica
  aquí; freno Omaha ESP de SUELTO no entra: la marcha es BASE).
- Brazos: `PC-OFF` (sin sobrescritura), `PC-ON`
  (`preflop_cont_margin_floor=0.10`), `PC-CERO`
  (`preflop_cont_margin_floor=0.0`, identidad).
- Campo: los 8 perfiles PPL de los bancos hermanos (Cash,
  FastFred, MTT-SNG, NIT, Raise_Pot_Cash, Raise_Pot_VPIP, SAT,
  VPIP — variante `_plo5`), configuración A, **2 bloques × 960
  manos por perfil y brazo = 15,360 manos por brazo**, pareadas
  por semilla (semilla = serie + índice_perfil×1000 + bloque),
  60 sims por decisión. Mismo tamaño que el banco de llamadas
  delgadas.
- **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100 sobre el neto pareado.
- **Corte específico (obligatorio en el reporte):** Δ pareado
  restringido a las manos donde el brazo OFF tomó ≥1 decisión del
  corte (preflop, CALL, to_call > 0, no-D6) — grabadora de
  decisiones por brazo con `hero_last_action`,
  `raises_since_hero_action` y `hero_was_reraised` de la
  explicación, sin consumir RNG. Además del total (guarda).
- Conductor idempotente con checkpoints BAJO el árbol del
  proyecto (`benchmarks/drive_preflop_cont.py` +
  `preflop_cont_jobs.json`), nunca en /tmp (lección A-196).

## 4. Veredicto — NO FIRMA (2026-12-14)

Banco cerrado: **48/48 unidades, 0 fallos** (16 bloques pareados
por brazo; un reemplazo de VM mató el conductor con 45/48 bloques
en disco y el relanzamiento idempotente corrió solo los 3
restantes, sin repetir trabajo). Agregación:
`benchmarks/aggregate_preflop_cont.py` sobre
`benchmarks/preflop_cont_runs/`.

- **Identidad: OK.** PC-CERO reproduce PC-OFF bit a bit en los 16
  bloques (records idénticos): el knob en 0.0 es identidad exacta,
  como afirman los tests
  (`tests/test_preflop_cont_margin_floor.py`, 7/7).
- **Total (guarda):** Δ ON − OFF = **+8.28 ± 16.00 bb/100,
  z +0.52**, n=15,360. Neto OFF −19.51 bb/100 → ON −11.22 bb/100.
- **Corte del encargo** (manos donde OFF tomó ≥1 decisión
  preflop CALL no-D6): n=4,534 manos, Δ = **+28.07 ± 54.21
  bb/100, z +0.52** — tampoco firma.
- **Comportamiento:** el piso sí muerde — las decisiones del corte
  caen de **4,974 (OFF) a 711 (ON)**: el knob foldea ~86% de los
  calls finos del corte. Pero la ganancia medida por mano
  afectada tiene varianza enorme (±54 bb/100 en el corte) y el
  efecto neto no se separa de cero a este tamaño de banco.

**Veredicto: NO FIRMA** (vara z ≥ +1.5 y |Δ| ≥ 2: el |Δ| total
cumple, el z no, en ninguno de los dos cortes). La candidata 3
queda **sin adoptar**: `preflop_cont_margin_floor` permanece en
**0.0 (apagado)** en `Policy` y en las tres marchas — el knob
queda en el código, apagado y con tests, como instrumento medido.
La señal de la auditoría (z −1.88 en datos reales) no se convierte
en ganancia firmada en el laboratorio a 15,360 manos/brazo; si
algún día se re-mide, haría falta un banco varias veces mayor
para resolver un Δ de este tamaño contra esta varianza, o un piso
distinto — eso ya es decisión del Ingeniero, no de este banco.

**Nada se adoptó ni se encendió.** El frente preflop vuelve a su
estado congelado: esta corrida fue la única excepción autorizada.
