# Banco del margen extra de river en doble board — candidata y veredicto

**Orden:** el Ingeniero Hugo Ortsac, 2026-12-14 23:55 CST — delegó
la elección de bancos («tú elige las opciones como tú creas
conveniente»); el agente principal eligió esta candidata, la nº 2
del re-análisis de ligas
(`docs/reanalisis_ligas_2026-12-14.md` §2a/§3).
**Estado:** diseño declarado antes de correr; **lanzado el
2026-12-15 ~00:19 CST** como unidad systemd transitoria
`river-db-vigilancia` (128 unidades, parallel=1; primera unidad
verificada en CPU). Veredicto al cierre, en §4.

## 1. La fuente y su reproducción (con una discrepancia declarada)

El re-análisis afirmó el corte «última decisión del modelo =
CALL en river» en PLO5DB: CEREBRO_1 n=120, −19.7 bb/100,
z −3.20; CEREBRO_2 n=105, −14.6, z −2.75; C2_BASE n=117, −12.6,
z −2.09.

**Reproducción de esta cuadrilla (2026-12-15):** esas cifras se
reproducen AL CENTAVO solo con atribución de asiento FIJA (el
modelo = el entrante nº del asiento, sin rotación). Pero la liga
rotó los modelos por sesión y su propio `per_model` — reconciliado
al centavo contra los `records` por asiento en cada sesión —
sostiene la atribución ROTADA (`models_by_seat`). Con la
atribución correcta, el corte es otro:

| Modelo | n | Neto (bb) | bb/100 | z | Baratos* n / neto | Caros n / neto |
|---|---:|---:|---:|---:|---:|---:|
| CEREBRO_1 | 173 | −1,445.3 | −14.3 | **−1.98** | 84 / −799.5 | 89 / −645.8 |
| CEREBRO_2 | 69 | +358.4 | +3.6 | +1.58 | — | — |
| C2_BASE (= CEREBRO_2) | 69 | −347.5 | −3.4 | −0.99 | — | — |
| C2_SUELTO | 88 | +150.3 | +1.5 | +0.45 | — | — |
| C2_MUY_SUELTO | 130 | −2,662.5 | −26.4 | **−3.08** | 56 / −203.8 | 74 / −2,458.7 |
| EQUILIBRADO (fuera de alcance) | 178 | −2,539.1 | −25.2 | −3.39 | 69 / −30.0 | 109 / −2,509.1 |

\* Barato = to_call ≤ 10 bb o cuota ≤ 0.10 (el spot de la guarda);
caro = el resto. El neto del bucket es el neto de la MANO
completa atribuido al bucket (convención de la auditoría: no es
costo causal por decisión).

Lectura honesta:

- La fuga de river/call en DB **sí existe** con la atribución
  correcta, pero vive en **CEREBRO_1** (z −1.98, borde) y en
  **C2_MUY_SUELTO** (z −3.08, la señal más fuerte; su bucket caro
  concentra −2,458.7 de −2,662.5: ahí la premisa de la candidata
  — el call CARO — se cumple entera).
- En **CEREBRO_2/C2_BASE** (la misma política en dos asientos) el
  bucket combinado es ≈ 0 (+10.9 bb en 138 manos) y en
  **C2_SUELTO** es positivo: ahí NO hay fuga que firmar. Entran
  al banco como controles declarados — y porque el documento
  fuente los nombraba; un Δ nulo ahí también es veredicto.
- En CEREBRO_1 el bucket barato pierde más que el caro
  (−799.5 vs −645.8): la guarda de la candidata exenta justo esa
  mitad, así que para CEREBRO_1 el banco puede dar Δ chico o
  nulo sin que eso refute la fuga — lo refutaría como palanca,
  no como diagnóstico. Declarado antes de correr.
- La discrepancia de atribución del re-análisis queda asentada
  aquí y reportada al agente principal: afecta a TODOS los
  cortes por modelo de ese documento, no solo a este.

## 2. Candidata declarada (antes de correr)

Perilla nueva en `Policy` (brain.py), default **0.0 = identidad
exacta**:

- ``db_river_call_extra_margin`` — si vale > 0, en **doble
  board, solo river, solo enfrentando apuesta**, el margen de
  continuación sube en este extra. Brazo ON = **0.10** (la
  escala de las candidatas hermanas: piso de llamadas delgadas
  0.10, puerta de torneo 0.10, desplazamiento C2 0.10).
- **Topada en la puerta de raise**: la perilla solo convierte
  CALL en FOLD, jamás RAISE en FOLD (la misma semántica del piso
  preflop de la candidata 3 de la auditoría).
- **Guarda de pago barato integrada** (doctrina del Ingeniero,
  llamada 2026-12-14: pozo grande y pago barato teniendo algo ⇒
  se paga): si ``to_call`` ≤ ``db_river_call_cheap_max_bb``
  (10.0) ciegas grandes O la cuota ``pot_odds`` ≤
  ``db_river_call_cheap_max_pot_odds`` (0.10), el extra NO se
  aplica. La fuga que se ataca es el call de river CARO.
- No toca board simple (su river/call se vigila, no es este
  banco), ni turn/flop, ni preflop, ni la apuesta sin apuesta
  enfrente. **No es ni usa la puerta de showdown DB** (firmó EN
  CONTRA, sigue apagada) **ni el freno DB** (no firmó, apagado).
- La aplicación y el bloqueo de la guarda se exponen en la
  explicación (``db_river_call_extra_applied`` /
  ``db_river_call_guard_blocked``) y el ``margin_applied`` ya
  incluye el extra cuando aplica.

Identidad probada: `tests/test_db_river_call_margen.py` —
defaults en 0.0 en Policy/CEREBRO_1/CEREBRO_2/marchas C2,
identidad bit a bit en 0.0 (acción, monto y explicación
completos en 5 spots), disparo solo en river DB caro
(CALL→FOLD medido), guarda por ciegas y por cuota (con los topes
en 0 el mismo spot sí foldea: la exención es de la guarda), no
aplica en turn ni en board simple, y no degrada un RAISE.

## 3. Alcance y diseño del banco

- **Héroes:** CEREBRO_1, CEREBRO_2, C2_SUELTO, C2_MUY_SUELTO —
  las políticas DB que comparten la ruta `brain.decide`.
  **C2_BASE no entra**: es la misma foto que CEREBRO_2
  (igualdad campo a campo verificada en `cerebro2_variantes`);
  correrla duplicaría la medición del mismo cerebro.
  EQUILIBRADO firma en el corte pero no es un cerebro DB ni una
  marcha C2: queda fuera por alcance declarado, anotado como
  hallazgo para el Ingeniero.
- **Campo:** configuración A — asiento 0 héroe, asientos 1–5 =
  5 copias del perfil PPL de la celda (los 8 perfiles de
  siempre). **Limitación declarada:** en DB los perfiles PPL
  rivales evalúan solo el board 1; es la convención de todos
  los bancos DB previos (puerta, freno, umbral).
- **Brazos:** RDB-OFF (política tal cual) vs RDB-ON (extra
  0.10). Pareado por cartas (arnés A-186): misma semilla ⇒
  mismo reparto entre brazos y héroes.
- **Serie:** 4,700,000 — verificada sin colisión en disco al
  lanzar (ocupadas hasta 4,400,000; 4,500,000 reservada para la
  extensión DB de la autopsia C2; 4,600,000 para el banco de
  calls de turn).
- **Tamaño:** 4 héroes × 2 brazos × 8 perfiles × 2 bloques ×
  480 manos = **128 unidades**; 7,680 manos/brazo por héroe,
  **30,720 manos/brazo agrupadas** (sobre el mínimo de 15,000),
  60 sims. Los bloques DB son lentos (~15 min bajo contención
  en el banco de la puerta): el banco es de muchas horas y la
  vigilancia lo mantiene vivo entre reemplazos de VM.
- **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100, por héroe y agrupado.
- **Cortes obligados por brazo** (en el agregador): calls de
  river del héroe (última decisión CALL en river: n y neto)
  separados en baratos y caros, por héroe; disparos de la
  perilla y bloqueos de la guarda.
- Conductor idempotente bajo el árbol del proyecto
  (`benchmarks/drive_river_db.py` + `river_db_jobs.json`),
  unidad systemd transitoria, parallel=1 (la máquina se
  comparte con los demás bancos). Relanzamiento y agregación
  en `benchmarks/river_db_runs/LANZAMIENTO.md`.

## 4. Veredicto — NO FIRMA en ningún héroe ni en el agrupado

Asentado el 2026-12-15, al cierre de datos 128/128 («FIN: 128
ok, 0 fallos», 08:50 CST).

**Integridad del cierre (verificada antes de agregar, ojo
A-197/A-198):** los 128 JSON cubren exactamente el manifiesto
(4 héroes × 2 brazos × 8 perfiles PPL × 2 bloques), sin
duplicados ni huecos; la meta interna de cada bloque (héroe,
brazo, perfil, `block_index`) coincide con su nombre, la semilla
es 4,700,000 + bloque, cada bloque trae 480 manos y 480 records,
los overrides son {} en OFF y `{db_river_call_extra_margin:
0.1}` en ON, y los 128 sidecars `.decisions.json` existen con
`stem` coincidente. Cero errores. **Desviación declarada (una,
de agregación, no de datos):** el agregador declarado emite
solo el pareado por héroe; el agrupado se calculó agrupando
todas las diferencias pareadas mano a mano de los 4 héroes con
las propias funciones y la misma matemática del agregador.
Resumen en `benchmarks/river_db_runs/resumen.json`.

**Pareado RDB-ON − RDB-OFF (7,680 manos pareadas por héroe;
vara z ≥ +1.5 y |Δ| ≥ 2 bb/100):**

| Héroe | Nivel OFF | Nivel ON | Δ pareado | z | Veredicto |
|---|---:|---:|---:|---:|---|
| CEREBRO_1 (candidata) | −28.52 ± 14.00 | −27.67 ± 13.93 | +0.85 ± 1.16 | +0.73 | NO FIRMA |
| C2_MUY_SUELTO (candidata) | −32.40 ± 22.01 | −30.22 ± 21.87 | +2.18 ± 2.32 | +0.94 | NO FIRMA |
| CEREBRO_2 (control) | −37.88 ± 12.22 | −38.03 ± 12.15 | −0.15 ± 1.09 | −0.14 | NO FIRMA |
| C2_SUELTO (control) | −50.45 ± 15.33 | −50.84 ± 15.30 | −0.39 ± 1.02 | −0.38 | NO FIRMA |
| **AGRUPADO (30,720 manos)** | — | — | **+0.62 ± 0.75** | **+0.83** | **NO FIRMA** |

Nadie firma en contra tampoco (ningún |z| llega a 1.5).
C2_MUY_SUELTO supera el piso de efecto (|Δ| ≥ 2) pero no la
vara de z. Los dos controles dan ≈ 0, como se espera de un
control sano: la perilla no mueve lo que no debía mover.

**Corte de river por brazo (última decisión del héroe = CALL
en river; neto = neto de la mano completa, convención de la
auditoría):**

- **Calls CAROS:** de 89 en OFF a 49 en ON (−40 foldeados por
  la perilla); el neto del bucket mejora de −507.92 a −134.15
  bb (+373.77). Por héroe: CEREBRO_1 30 → 21 calls
  (−632.26 → −425.38 bb); CEREBRO_2 12 → 2 (−67.68 → +64.13);
  C2_SUELTO 22 → 11 (−157.41 → −67.70); C2_MUY_SUELTO 25 → 15
  (**+349.43 → +294.80**: en ESTE campo — perfiles PPL,
  configuración A — los calls caros de MUY_SUELTO salieron
  netos GANADORES en OFF, al contrario del corte de la liga;
  ahí foldearlos costó en el corte, aunque su Δ total quedó
  +2.18 dentro del ruido).
- **Calls BARATOS:** intocados, al centavo — n idéntico en
  ambos brazos en los 4 héroes (101 en total) y neto idéntico
  (−127.14 bb en OFF y en ON). La guarda no dejó convertir ni
  un solo call barato.
- **Guarda y disparos (brazo ON):** la guarda bloqueó el extra
  en **615** decisiones de river enfrentando apuesta (CEREBRO_1
  162, CEREBRO_2 139, C2_SUELTO 153, C2_MUY_SUELTO 161) y la
  perilla aplicó el margen extra en **426** (109 / 76 / 104 /
  137), sobre ~1,058 decisiones de river enfrentando apuesta
  por brazo. En OFF: 0 disparos y 0 bloqueos (identidad).

**Lectura:** el mecanismo hace exactamente lo diseñado —
recorta ~45% de los calls caros de river y no toca los
baratos — pero el efecto neto no firma en ningún héroe ni en
el agrupado, y en el héroe con la señal de fuga más fuerte de
la liga (C2_MUY_SUELTO) los calls caros de este campo eran
ganadores: la fuga diagnosticada en la liga no se reproduce
como palanca contra el campo PPL. **Veredicto: NO FIRMA; la
candidata no se adopta.** Perilla verificada por ejecución en
0.0 tras el cierre (`brain.py` default 0.0, `Policy()` = 0.0,
topes de la guarda 10.0 bb / 0.10; batería
`tests/test_db_river_call_margen.py` 7/7 PASS). Nada adoptado
ni encendido.
