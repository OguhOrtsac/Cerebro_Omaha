# Diagnóstico de fugas — bancos de equipo PLO5 (2026-12-17)

Orden del Ingeniero (2026-12-17 00:39 CST): los bancos de equipo
mostraron que TODOS los tríos pierden en neto crudo contra el campo
PPL aun con ventaja de equipo (ver las cartas de los compañeros) y
con el freno adoptado; diagnosticar qué está mal internamente y
preparar las modificaciones. **Este documento es SOLO diagnóstico:
nada se adoptó, nada se lanzó, nada se desplegó.** Agregado del
Ingeniero (00:40): verificación de reproducibilidad de las manos
jugadas — §6.

## 1. Método e integridad

- Script: `benchmarks/diagnostico_equipo_2026-12-17.py`; salida
  numérica completa: `benchmarks/diagnostico_equipo_2026-12-17.json`.
- Fuentes: cribado CASH 448/448 bloques (serie 4,900,000) con sus
  448 sidecars `*.autopsy.json`; cribado TORNEO 224/224 bloques
  (serie 5,000,000) con sus 224 sidecars `.autopsia.json`. La
  validación fresca en curso NO se tocó (el cash se filtró por
  fase CRIBADO en la meta interna de cada bloque).
- **Integridad: 0 archivos corruptos, 0 sidecars faltantes, 0 metas
  que no coincidan con su nombre** en ambos bancos.
- **Reconciliación contra los resúmenes oficiales:** cash, neto
  por trío contra `resumen_cribado.json`: diferencia máxima
  0.005 bb/100 (redondeo del oficial). Torneo, ROI por trío contra
  `resumen_equipo_torneo.json`: diferencia máxima 0.000000. El
  `agregado` de cada sidecar de torneo reconcilia al centavo con
  las manos crudas en neto e inversión en 224/224 bloques, **con
  una excepción declarada**: su campo `calls_caros_perdidos` NO
  coincide con la derivación desde las manos crudas en 224/224
  bloques (diferencia máxima 62 por bloque; usa otra definición no
  reproducible desde lo guardado). Todos los cortes de calls caros
  de este diagnóstico se calcularon desde las manos crudas.
- Convenciones: el neto de un asiento-mano se atribuye entero al
  bucket (misma convención de la auditoría y del re-análisis de
  ligas: **no es costo causal por decisión**; los buckets de call
  cargan sesgo de selección — pagar significa que alguien apostó).
  Los buckets se solapan entre sí salvo las particiones declaradas
  (calle de fin, última decisión, fase), que sí suman al total.
  Los z de buckets se calculan a nivel de bloque (448/224 valores).
  «Pooled» en cash = suma sobre los 56 tríos = el trío promedio
  (las manos están pareadas entre tríos; los % son del promedio,
  no de una muestra de 56× manos independientes).

## 2. CASH — la foto completa (trío promedio)

Neto pooled: **−133,304 bb = −123.98 bb/100** (107,520 manos de
equipo, 322,560 asientos-mano). Inversión total 2,921,354 bb:
preflop 35.0%, flop 25.1%, turn 23.4%, river 16.5%.

Partición por calle de fin de la participación del asiento
(suma exacta al total):

| Calle de fin | n | Neto (bb) | % de la pérdida | z |
|---|---:|---:|---:|---:|
| River | 65,788 | **−110,715** | 83.0% | −12.6 |
| Preflop | 200,655 | −59,261 | 44.5% | −22.0 |
| Flop | 31,419 | −5,243 | 3.9% | −1.9 |
| Turn | 24,698 | +41,915 | compensa −31.4% | +16.3 |

Por tipo de fin: fold −333,672; showdown **−157,254** (z −18.2);
último en pie +357,622. Llegar a showdown pierde: 47,770
asientos-mano muestran y pierden en conjunto, con 1,876,672 bb
invertidas (64.3% de todo el dinero metido llega a showdown y
rinde −8.4% sobre lo invertido).

Por última decisión del asiento (partición; las manos que acaban
en RAISE ganan +491,036 en conjunto):

| Última decisión | n | Neto (bb) | z |
|---|---:|---:|---:|
| CALL river | 4,691 | **−116,227** | −26.8 |
| CALL turn | 2,294 | **−89,086** | −18.6 |
| CHECK river | 26,852 | −50,758 | −20.8 |
| CALL flop | 2,542 | −30,313 | −5.3 |
| CALL preflop | 2,143 | −7,443 | −1.4 |

Buckets de call (solapan con lo anterior): asientos-mano que
pagaron ≥1 call en turn: 10,907, **−196,805** (z −26.4); en flop:
13,346, −140,459 (z −19.3); en river: −116,227 (idéntico al de
última decisión); preflop: 104,236, −68,981.

Calls caros (algún call con to_call ≥ 10 bb en la mano), por calle
del call: turn 3,448 manos **−76,734**; flop 4,763, −70,102;
preflop 10,222, −40,590; river 1,945, −36,681 (z entre −4.7 y
−15.4; los buckets por calle se solapan entre sí).

Bandas de inversión del asiento-mano: la banda **50+ bb con
showdown: 17,682 manos, −121,793** (z −15.2), con 1,706,768 bb
invertidas (58.4% de todo el dinero). La misma banda sin showdown
gana +110,533 (se cobra sin mostrar). Pozos grandes del equipo
(inversión del trío ≥ 50 bb) perdidos: 5,682 manos, −510,660 bb
de bucket bruto. Asientos-mano que metieron ≥50 bb y cobraron 0:
10,738, −1,009,154 bb de bucket bruto.

Por perfil rival (neto/100 del trío promedio contra cada uno):
**Raise_Pot_Cash −444.71, Raise_Pot_VPIP −247.38, NIT −195.92**,
FastFred −73.04, Cash −18.90, VPIP −17.39, MTT-SNG −9.41,
SAT +14.86. El 71% de la pérdida pooled se concentra contra los
dos perfiles Raise_Pot y NIT.

Por modelo (neto por 100 asientos-mano, pooled): EQUILIBRADO
−74.92, C2_BASE −62.97, C2_SUELTO −50.17, AGRESIVO −49.83,
SEGURO −37.40, **C2_MUY_SUELTO +27.33** (único asiento en
positivo). En calls finales de river pierden los seis modelos
(−10,758 a −27,304 por modelo); en calls finales de turn también
los seis (−4,542 a −26,144).

### La capa de equipo en cash

667,745 decisiones héroe: la vista/coordinación **cambió la
acción en 154,072 (23.07%)** y el monto en 18,473 (2.77%).
ESCALADA disparó 9,573 veces (única jugada de equipo registrada
en el cribado). Asociación por asiento-mano (NO causal — no hay
brazo OFF por diseño del banco, y la capa cambia decisiones justo
en los spots disputados):

- Con ≥1 cambio de acción: 126,279 asientos-mano, **−198,858**.
- Sin cambio: 189,966 asientos-mano, **+62,397**.
- Con ESCALADA: 9,364 asientos-mano, **+111,577** (la escalada
  dispara con manos combinadas fuertes: sesgo de selección
  evidente, tampoco es su efecto causal).

(6,315 asientos-mano no tienen decisión registrada — ganan o
pierden sin actuar, p. ej. cierran por folds ajenos.)

## 3. TORNEO — la foto completa

5,600 SNG (224 bloques × 25), 615,070 asientos-mano. **ROI global
de equipo −5.51%**; neto −1,989,000 fichas sobre 186,250,466
invertidas. Solo 5/56 tríos quedaron en positivo en el cribado.

Partición por fase (suma exacta al total):

| Fase | n | Neto (fichas) | % de la pérdida | z |
|---|---:|---:|---:|---:|
| Final (≤3 vivos) | 174,726 | **−1,829,320** | 92.0% | −6.1 |
| Media | 122,763 | −245,555 | 12.3% | −2.5 |
| Burbuja | 117,010 | −101,576 | 5.1% | −0.9 |
| Temprana | 200,571 | +187,451 | compensa −9.4% | +2.2 |

Por última acción: CALL 29,970 manos, **−7,219,324** (z −29.3);
CHECK −3,035,856; FOLD −25,375,986 (mecánico: es la inversión
foldeada); RAISE +32,345,177. Calls finales caros (último call
≥ 8 bb): 11,799 manos, −4,279,369; su subconjunto perdedor: 7,499
manos, −11,179,728 de bucket bruto. Pozos grandes perdidos
(inversión ≥ 50% del stack inicial y neto < 0): 27,840
asientos-mano, −34,640,770 de bucket bruto sobre 40,482,302
invertidas. Showdown: 120,364 asientos-mano, −3,034,380 sobre
101,816,359 invertidas (54.7% del dinero llega a showdown y rinde
−3.0%). Por stack al inicio de la mano pierden los tres buckets
(medio −845,364; grande −707,118; corto −436,518). Los finishes
del equipo son casi uniformes (1º 2,579 / 2º 2,544 / 3º 2,965 de
16,800): no hay colapso de posiciones finales; la pérdida es de
dinámica de botes y calls, no de supervivencia.

Por modelo (neto en fichas del asiento, pooled): C2_MUY_SUELTO
**+1,542,000**, EQUILIBRADO +336,000, AGRESIVO +138,000, SEGURO
−1,221,000, C2_SUELTO −1,302,000, C2_BASE −1,482,000. La fase
final concentra la pérdida de C2_BASE (−1,294,055 = 87% de su
total) y de C2_SUELTO (−931,002 = 72%); C2_MUY_SUELTO gana
+706,396 en esa misma fase.

### La capa de equipo en torneo: prácticamente inerte

1,346,319 decisiones; con socio vivo 1,123,522. Vistas de
coordinación: 169,866 (15.12% de las decisiones con socio).
Consejos: 8,753 (5.15% de las vistas). Yields: 183. **Cambios de
acción por coordinación: 6 (seis) en todo el cribado.** Ajustes:
5,267. La capa de torneo casi nunca cambia nada: no puede ser la
causa de las pérdidas de torneo — y tampoco está aportando la
ventaja que el Ingeniero espera de ella.

## 4. Ranking de fugas dominantes

**CASH** (peso sobre la pérdida pooled de −133,304 bb; buckets
solapados salvo la partición por calle de fin):

1. **Calls finales de river y turn** (partición por última
   decisión): −116,227 y −89,086; juntos equivalen al 154% de la
   pérdida neta (el resto del juego compensa). Es la fuga nº 1.
2. **Showdown con inversión alta**: banda 50+ con showdown
   −121,793 (91% de la pérdida neta); el showdown total −157,254.
   No es «llegar a showdown» en abstracto: es llegar con 50+ bb
   metidas y perder.
3. **Calls en turn en cualquier punto de la mano**: −196,805
   (bucket amplio, z −26.4) y calls caros de turn −76,734.
4. **Concentración por rival**: Raise_Pot_Cash + Raise_Pot_VPIP +
   NIT = 71% de la pérdida. Los perfiles que suben el bote son
   contra quienes se pagan los calls de las fugas 1–3.
5. **Calls caros multi-calle**: 20,378 asientos-mano con algún
   call ≥10 bb suman −224,107 entre calles (solapado).

**TORNEO** (peso sobre −1,989,000 fichas):

1. **Fase final**: −1,829,320 (92.0% de la pérdida, partición
   exacta), cargada por los asientos C2_BASE y C2_SUELTO.
2. **Calls finales**: −7,219,324 de bucket (z −29.3), con los
   caros (≥8 bb) en −4,279,369.
3. **Pozos grandes perdidos**: −34,640,770 de bucket bruto
   (27,840 asientos-mano que meten ≥50% del stack y pierden).
4. **Showdown**: −3,034,380 sobre el 54.7% del dinero invertido.
5. **Capa de coordinación inerte**: 6 cambios en 1.12M decisiones
   con socio — la ventaja de equipo en torneo hoy es ~cero.

## 5. Cruce con lo ya medido: ¿fuga vieja o nueva?

- **Calls finales de river (cash) — FUGA VIEJA, la misma.** El
  re-análisis corregido de ligas la firmó pooled en PLO5
  (n=1,158, −30,535 bb, z −4.39) con portadores EQUILIBRADO,
  SEGURO, AGRESIVO y C2_MUY_SUELTO. Aquí reaparece con los mismos
  portadores y además C2_BASE/C2_SUELTO en negativo (en la liga
  salían limpios: diferencia de contexto — campo PPL y juego en
  equipo — declarada, no resuelta). El banco de river en DB con
  margen extra NO firmó (z +0.83): esa palanca, en DB, no la
  arregló; en un board con equipo no se ha medido.
- **Calls de turn (cash) — FUGA VIEJA, y ya tiene remedio firmado
  sin adoptar.** El banco de turn firmó pooled (piso
  `turn_call_margin_floor = 0.15`, Δ +3.07 ± 1.75, z +1.76). Los
  bancos de equipo corrieron con esa perilla en 0.0 porque su
  adopción espera la palabra del Ingeniero. Parte de la pérdida
  de equipo es esta fuga ya diagnosticada y ya medida.
- **Llamadas delgadas (cash) — FUGA VIEJA, mismo estado.** La
  extensión firmó pooled (piso `cont_call_margin_floor = 0.10`,
  Δ +4.56 ± 1.67, z +2.73), adopción pendiente de su sí, perilla
  en 0.0 durante los bancos de equipo. Los buckets de calls caros
  de este diagnóstico son consistentes con ella.
- **Autopsia C2 (subir el umbral al enfrentar raises postflop,
  +0.10) — NO FIRMÓ en ninguna marcha** (BASE z −0.97, SUELTO
  +0.76, MUY_SUELTO +1.45). Coherente con este diagnóstico: el
  daño está en los calls que CIERRAN la acción (river/turn), no
  en la frecuencia de continuación ante raises.
- **Torneo, gates de SNG — YA MIDIERON EN CONTRA DOS VECES**
  (autopsia torneo z −3.63; variante de solo calls finales
  z −1.63). La pérdida de fase final de este diagnóstico NO es un
  problema de puerta de calls: los gates ya demostraron que
  cerrar calls destruye más de lo que salva. Es dinámica de pozos
  grandes y showdown en fase final.
- **NUEVO 1 — la capa de torneo no actúa** (6 cambios/1.12M). En
  el motor viejo el trío firmó positivo solo por información; en
  paquete2 la ruta de torneo (vista + consejo + yield) casi nunca
  llega a cambiar una acción. Sin medición previa de esto.
- **NUEVO 2 — el showdown caro de cash.** En la liga, el showdown
  pooled de PLO5 era POSITIVO (+250.6 bb/100, z +16.28). Aquí el
  showdown total es −157,254 y la banda 50+ es el agujero: el
  corte por tamaño de inversión no se había aislado; la fuga no
  es «mostrar», es «mostrar con 50+ bb metidas contra este campo».
- **NUEVO 3 — concentración por perfil rival** (Raise_Pot_* y
  NIT = 71%): la cuantificación por rival no existía para los
  cerebros en equipo; conecta con las fugas 1–3 (se paga de más
  contra quien más sube).
- **La capa de cash: ni absuelta ni condenada.** Cambia el 23% de
  las acciones; la asociación cruda es negativa (−198,858 en
  manos cambiadas vs +62,397 en no cambiadas) pero es
  inseparable del sesgo de selección sin un brazo OFF pareado,
  que el diseño del banco excluyó por orden expresa. ESCALADA
  asocia +111,577. Su efecto causal sigue SIN MEDIR en paquete2.

## 6. Verificación de reproducibilidad (agregado del Ingeniero, 00:40)

Exigencia: que todas las manos jugadas queden guardadas para
reproducirlas idénticas con cerebros modificados y medir con LAS
MISMAS manos cuánto se gana tras modificar.

### 6.1 Qué guarda exactamente cada bloque

**Cash** (448 bloques CRIBADO + sus sidecars; la validación en
curso usa el mismo formato):

- JSON principal: meta completa del experimento (trío y modelos
  por asiento, perfil rival y su archivo, fase, semilla del
  bloque, nº de bloque, 60 sims, `team_vision` ON) y
  `block.records`: por cada una de las 240 manos, [delta del
  equipo, delta asiento 0, 1, 2, bandera de showdown]. Además
  `team_change` (decisiones, cambios de acción/monto) y
  `team_play_counts`.
- Sidecar `*.autopsy.json`: por asiento-mano — inversión por
  calle (bb), cobro, delta, tipo de fin, calle de fold, calles
  jugadas; por decisión héroe — calle, acción, to_call, bote,
  jugada de equipo, código de sombra (qué habría decidido sin
  equipo). 322,560 asientos-mano y 667,745 decisiones en total.
- **NO se guardan las cartas** (ni propias, ni de compañeros, ni
  el board) en ningún archivo del banco.

**Torneo** (224 bloques + sidecars):

- JSON principal: meta (trío, perfiles del campo por nombre,
  `seed_base`, SNGs, sims 60 / coord-sims 200, buy-in 100,
  premios 300/180/120, stack inicial 1500, asientos de equipo),
  `summary` (ROI de equipo y por asiento, totales de
  coordinación) y `rows`: por cada SNG — **su semilla propia**
  (5,000,000 + bloque×100,000 + t×131), ROI y premio del equipo,
  ROI por asiento, posiciones finales, nº de manos.
- Sidecar `.autopsia.json`: por mano y asiento (los 6) —
  inversión total y por calle, neto, cobro, última acción y su
  calle, monto del último call, showdown sí/no, stack inicial;
  por mano — fase, ciega vigente, vivos al inicio; más el
  `agregado` por bloque. 615,070 asientos-mano de equipo.
- **Tampoco se guardan las cartas** en ningún archivo del banco.

### 6.2 La reproducción exacta la garantizan las semillas, no los archivos

El arnés A-186 (`src/plo6_engine/semillas.py`) deriva cada semilla
de forma pura — BLAKE2b con dominio, de base + mano + calle +
asiento + ordinal de decisión de ese asiento en esa calle — y el
mazo es puro por mano. Ninguna semilla depende de cuántas
acciones ocurrieron antes en el bloque: si un cerebro modificado
cambia una decisión, las demás manos reciben exactamente las
mismas cartas y el mismo ruido en ambos brazos. Las series fijan
el experimento: cash, semilla de bloque = 4,900,000 +
índice_perfil×100 + bloque; torneo, semilla de SNG = 5,000,000 +
bloque×100,000 + t×131 (guardada además en cada `row`).

**Demostración por ejecución (2026-12-17):** se re-corrieron
fuera del directorio de runs, con los parámetros exactos de sus
manifiestos, un bloque de cada banco, y ambos resultados son
**bit a bit idénticos** a los guardados:

- Torneo, AGRESIVO×3, campo 0, bloque 0 (25 SNG, serie
  5,000,000): `rows` idénticas, `summary` idéntico, manos de la
  autopsia idénticas y `agregado` idéntico (ROI −0.3440).
- Cash, trío 36 AGR-AGR-AGR vs Cash_plo5 (240 manos, semilla
  4,900,000): `records` idénticos, `team_change` y
  `team_play_counts` idénticos, y del sidecar las manos Y las
  decisiones de autopsia idénticas.

### 6.3 Declaración

- **SÍ se puede re-medir un cerebro modificado contra las mismas
  manos en forma pareada, con lo guardado + las semillas**: basta
  re-lanzar los mismos manifiestos (mismos tríos, perfiles,
  series y volúmenes) con la Policy modificada; cada mano recibe
  las mismas cartas que en el cribado y el Δ pareado por mano
  aísla el efecto de la modificación. Es el mismo mecanismo con
  el que se midieron F2, el freno y los pisos firmados.
- Matiz de torneo (inherente, ya presente en todos los bancos de
  SNG previos): las cartas de cada mano son idénticas por semilla,
  pero si una decisión cambia, stacks y eliminaciones divergen
  legítimamente y las manos siguientes ya no son «la misma mesa»;
  la comparación válida es por SNG completo (ROI pareado por
  semilla de SNG), no mano a mano tras la primera divergencia.
- **Lo que falta guardar de aquí en adelante** (no bloquea la
  re-medición; es auditabilidad): (a) la meta de los bloques no
  registra la versión del código (commit) con que se corrió — un
  bloque futuro debería guardar el head del árbol para que «mismo
  experimento» sea verificable sin memoria; (b) si algún día se
  quiere inspección humana mano a mano (qué cartas tenía cada
  quién), habría que añadir cartas y board al sidecar — para
  reproducir no hace falta, porque las regenera la semilla.

## 7. Bancos candidatos listos para lanzar (diseño, en prioridad)

Vara de siempre: firma si z ≥ +1.5 y |Δ| ≥ 2 bb/100 (en torneo,
puntos de ROI). Ninguno está lanzado; cada uno espera la palabra
del Ingeniero. Todos pareados con el arnés A-186 y con autopsia
por bloque como los bancos de equipo.

1. **Los dos pisos firmados, dentro del equipo (cash).** Brazo A:
   estado adoptado actual (= cribado). Brazo B: +
   `cont_call_margin_floor = 0.10` (alcance firmado: C2_BASE) y
   `turn_call_margin_floor = 0.15` (alcance firmado: global en
   Policy). Corte: continuo, sin corte nuevo — mide cuánto de la
   pérdida de equipo recuperan las dos adopciones que ya esperan
   su sí, en el contexto donde hoy pierden. Diseño: los 5 tríos de
   la validación × 8 perfiles × 960 manos = 40 unidades por brazo,
   semillas frescas (serie nueva), Δ pareado por mano contra el
   brazo A corrido en paralelo con las mismas semillas.
2. **Capa de equipo ON/OFF pareada (cash).** La pregunta que el
   banco de tríos no pudo responder: ¿la capa suma o resta?
   Brazo ON = `partner_hands` como hoy; brazo OFF = mismo trío
   sin inyección (el compañero como rival desconocido, idéntico
   al interruptor del producto). Diseño: 3 tríos (SUE-SUE-MSU,
   AGR-AGR-BAS, SEG-SEG-SEG) × 8 perfiles × 960 manos = 24
   unidades por brazo, Δ pareado por mano. Si OFF ≥ ON, la capa
   se rediseña antes de seguir combinando tríos.
3. **Puerta de inversión alta en showdown (cash).** Perilla NUEVA
   pequeña en `Policy`, default 0.0 = identidad: margen extra
   exigible a un CALL postflop cuando la inversión total del
   asiento en la mano cruzaría 50 bb (el corte exacto de la banda
   que pierde −121,793). Valor candidato a medir: +0.10 de margen
   solo en ese corte, con la guarda de pago barato del Ingeniero
   (exento si to_call ≤ 10 bb o cuota ≤ 0.10). Diseño: 5 tríos ×
   8 perfiles × 960 manos por brazo (40/brazo), Δ pareado.
4. **Torneo: por qué la coordinación no actúa (instrumentación
   antes que banco).** Con 6 cambios en 1.12M decisiones, primero
   hay que ver en qué paso se apaga la cadena vista→consejo→yield
   (las vistas son 15.12% y los consejos 5.15% de ellas). Trabajo
   de instrumentación local sobre los sidecars y el código de la
   ruta de torneo; el banco se diseña con el umbral que resulte,
   pareado por semilla de SNG: 5 tríos × 4 campos × 100 SNG por
   brazo, vara en puntos de ROI.
5. **Torneo: pozos grandes de fase final sin gate de calls.**
   Declarado de riesgo: dos gates hermanos firmaron en contra.
   Candidato distinto: perilla NUEVA de cautela de pozo grande
   solo en fase final — margen extra cuando la inversión de la
   mano superaría el 50% del stack vigente, sin tocar calls
   baratos ni fases tempranas. Diseño: 5 tríos × 4 campos × 100
   SNG por brazo. Prioridad baja hasta ver el resultado de la
   candidata 4.

## 8. Lo que NO se hizo

No se implementó ninguna perilla, no se lanzó ningún banco, no se
tocó el motor ni las validaciones en curso, no se borró ni movió
ningún archivo de los runs (las re-corridas de §6.2 escribieron
solo en /tmp). Las adopciones pendientes (piso de llamadas
delgadas 0.10 en C2_BASE; piso de turn 0.15 global) siguen
esperando la palabra del Ingeniero, con sus perillas en 0.0.
