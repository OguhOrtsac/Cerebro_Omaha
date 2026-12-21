# Freno ante resubida — doble board y Hold'em (Cuadrilla C, 2026-12-08)

**Encargo:** llevar la regla del freno del informe de Nena §4 a los
dos frentes que la Cuadrilla A (board sencillo) no cubre: el doble
board de CEREBRO_2 y la puerta propia de Hold'em. Diseño +
implementación + spots; la medición en bancos la hacen otras
cuadrillas. **Nada se desplegó y ningún default cambió**: ambas
reglas nacen apagadas y con ellas apagadas el comportamiento es
bit a bit el actual (probado, ver §5).

**Base:** main fresco de Cerebro_Omaha `0ec5bdf`, rama
`freno-db-holdem`. La rama de la Cuadrilla A (`freno-resubida`)
existía al empezar pero sin commits sobre la base — no había
interfaz que espejar; la interfaz de perillas de esta cuadrilla se
declara en §2 y §3, y si la de A aterriza con otros nombres habrá
que unificarlas en el merge (diferencia anotada, §6).

## 1. La regla madre (§4 del informe) y su traducción

Dispara cuando `hero_was_reraised` y `to_call > 0`, postflop:

1. Recalcular contra rango fuerte (la equity de continuación se
   descuenta; no se sigue con la equity contra manos aleatorias).
2. Tope duro: sin la mejor mano, RAISE prohibido; la decisión
   cae a CALL o FOLD.
3. CALL solo para ver la carta: proyecto real (`strong_outs >= 8`,
   flop/turn — en river no hay carta que ver) y precio barato
   (`to_call/(pot+to_call) <= 0.25` y `to_call <= 0.25*hero_stack`).
4. All-in rival (`to_call >= hero_stack`): FOLD salvo la mejor mano.
5. No se toca: umbrales de raise en general, el call preflop
   barato, el call sin resubida previa.

Alcance declarado de esta cuadrilla: **solo postflop** en ambos
frentes. Preflop no hay board y «la mejor mano» no está definida;
la guerra preflop la gobiernan las puertas relativas y los
márgenes `reraised_*` existentes, y el §4.6 protege el call
preflop barato. (El caso 841 del informe — guerra preflop — es
del frente de la Cuadrilla A; queda señalado como hueco si su
alcance también es postflop.)

## 2. Doble board (`brain.py`, perillas `db_brake_*`)

El doble board decide por el MISMO `decide()` de Omaha; el freno
vive dentro, guardado por `double_board` y por su perilla maestra,
con la mecánica de candidata de la casa (con la perilla en False
ni se computa el veredicto). No se tocó ninguna puerta de board
sencillo: los únicos cambios en rutas compartidas son condiciones
`db_brake_verdict is None` añadidas a las rutas de RAISE con
apuesta enfrente (raise por valor, sándwich, check-raise
candidata y F1), que con el veredicto en None son no-ops exactos.

### 2.1 Qué es «traer lo mejor» con dos boards

La equity combinada mezcla dos medios botes con dueños distintos;
el scoop cambia lo que «lo mejor» significa. Criterio declarado,
por board, con el grado de nuts EFECTIVO que `decide()` ya calcula
(`db_nut_infos`: el otro board y los socios conocidos viajan como
cartas muertas — un color al rey con el as muerto en el otro
board SÍ es la mejor mano posible de su board):

- **NUTS en ambos boards = la mejor mano plena.** El héroe no
  puede perder ninguna mitad y el scoop es suyo si se queda: el
  freno **no ata** (veredicto None; mandan las puertas de siempre).
- **NUTS en un solo board = medio bote asegurado.** No le pueden
  quitar esa mitad, pero la otra se está disputando de verdad:
  - Si la equity del board NO-nuts cubre la **cuota justa**
    (`1/(rivales+1)`), no va donado: el freno **no ata**.
  - Si va donado (equity bajo la cuota), la resubida queda
    prohibida: veredicto **CAP** si la equity del freno cubre el
    precio (igualar es jugar por la otra mitad a precio justo con
    media en el bolsillo) y **FOLD** si ni eso.
  - Ante **all-in rival** con un board NUTS: no hay fold forzado
    (medio bote ya es suyo); se juzga por el mismo test de precio
    → CAP o FOLD. Con cero boards NUTS, all-in = FOLD (§4.4).
- **NUTS en ningún board = freno pleno** (el §4 tal cual):
  prohibido resubir; en flop/turn igualar solo con proyecto real
  y precio barato; en river, FOLD (no hay carta que ver).

«Proyecto real» en doble board: `strong_outs >= db_brake_min_outs`
en **alguno** de los dos boards (`classify_hand` por board, con el
otro board y los socios como cartas muertas): mejorar una mitad
cambia el resultado combinado, así que el proyecto se mide donde
vive. La «equity del freno» es la equity de continuación por el
descuento extra `db_brake_range_discount` (el «recalcular contra
rango fuerte» del §4.1 dentro de esta regla; en 0.0 se usa la
equity de continuación tal cual, que ya trae el
`range_discount_postflop` que la medición fije). El test de
precio usa las pot odds de la propia decisión y los dos topes del
§4.3. El freno nunca rescata un fold: si las puertas ya foldean,
foldea; y gana al call de equipo (su fold forzado retorna antes).

### 2.2 Perillas (todas nacen en identidad)

| Perilla | Default | Qué es |
|---|---|---|
| `db_brake_reraised` | `False` | Maestra del freno DB |
| `db_brake_max_price_frac` | 0.25 | Tope de pot odds para el call (§4.3) |
| `db_brake_max_stack_frac` | 0.25 | Tope de `to_call` sobre el stack (§4.3) |
| `db_brake_min_outs` | 8 | Proyecto real (§4.3) |
| `db_brake_range_discount` | 0.0 | Descuento extra «rango fuerte» (§4.1) |

La foto de CEREBRO_1 ganó las cinco claves en su valor identidad
(mecánica documentada en `db_brains.py`); CEREBRO_2 las hereda.
Al portar esto al repo del motor (`plo6-engine`), la fixture
`tests/cerebro_1_fixture.json` debe ganar las mismas claves en
`policy_fields`, como en cada porte anterior.

## 3. Hold'em (`holdem_brain.py`, perillas `brake_*`)

Hold'em tiene puerta PROPIA (`decide_holdem`) y no conocía la
memoria de resubida (verificación G.4). Dos piezas:

### 3.1 La memoria mínima (estado)

`HoldemDecisionState` gana los cuatro campos de Omaha con la
misma semántica y la misma validación: `raises_faced_street`,
`raises_faced_hand`, `hero_last_action`, `raises_since_hero_action`
(defaults = «sin memoria»: el freno no puede disparar y todo
llamante actual queda intacto). `hero_was_reraised` se deriva
igual que en Omaha (`to_call > 0`, última acción presente,
`raises_since_hero_action >= 1`). La plomería en vivo quedó
conectada: `feed_core.advice` ya calculaba
`session.decision_context(target)` antes del despacho y ahora lo
pasa a `_holdem_advice`, que llena los cuatro campos del estado
— la misma fuente que alimenta a Omaha.

### 3.2 «Lo mejor» en Hold'em y el freno

El equivalente declarado de las nuts: el **grado NUTS de la
escalera Hold'em** (`holdem_nut_grade`, nuevo): la mejor 5 entre
las 2 propias y el board contra TODOS los pares de cartas no
vistas (las muertas declaradas salen del conjunto); 0 escalones
distintos por encima → NUTS. Es exacto y determinista, el espejo
de `nuts.nut_grade` con la regla de Hold'em (la de Omaha exige
exactamente 2 de mano y no sirve aquí). La alternativa «equity
contra rango fuerte» se descartó como definición principal: no
hay rango medido en este cerebro y un umbral de equity sería un
número inventado; el grado es verificable carta a carta.

Los outs fuertes (`holdem_strong_outs`, nuevo) espejan los de
Omaha: solo color + escalera (enumerando la carta que viene; si
ya trae color o escalera hecha no es proyecto: 0; en river: 0).

El freno (maestra `brake_reraised`, mismos umbrales que el §4:
`brake_max_price_frac` 0.25, `brake_max_stack_frac` 0.25,
`brake_min_outs` 8, `brake_range_discount` 0.0): disparado y sin
grado NUTS → all-in rival: FOLD; river: FOLD; flop/turn: CAP
(cae a la igualada de las puertas) solo con outs >= 8, precio
barato y la equity recalculada (`equity * (1 - descuento)`)
cubriendo el precio; si no, FOLD. Con grado NUTS no ata. La capa
ICM del feed corre DESPUÉS del cerebro, como hoy: el freno no la
toca.

## 4. Spots (tests/test_freno_db_holdem.py, 18 tests)

«Antes» = freno apagado (comportamiento actual); «después» = la
misma Policy con el freno armado. Equities con semilla fija.

### Doble board (CEREBRO_1 salvo DB-2/DB-3/DB-6, con CEREBRO_2)

| Spot | Antes | Después | Por qué |
|---|---|---|---|
| DB-1 river: nuts en b1, b2 donado (eq 0.35 < cuota 0.50) | RAISE | **CALL** (CAP) | Medio asegurado, el otro donado: no resubir |
| DB-2 scoop: nuts en ambos (eq 1.00/1.00) | RAISE | RAISE | La mejor mano plena: el freno no ata |
| DB-3 medio sobre la cuota (eq2 0.55 ≥ 0.50) | RAISE | RAISE | Medio asegurado sin donar: no ata |
| DB-4 river «830»: eq combinada 0.91, grados NO_NUTS/SEGUNDA_NUTS | RAISE | **FOLD** | Sin lo mejor en river no hay nada que pagar |
| DB-5 DB-4 con all-in rival (to_call = stack) | CALL 500 | **FOLD** | §4.4 |
| DB-6 flop: proyecto real (12 outs), precio barato | RAISE | **CALL** (CAP) | Pagar para ver la carta, nunca resubir |
| DB-7 DB-6 sin memoria de resubida | RAISE | RAISE | Control: sin resubida el freno no dispara |
| DB-8 preflop con resubida | = | = | Control: alcance postflop declarado |
| DB-9 identidad con la perilla en False | = | = | Sin clave `db_brake` ni nota en la razón |

### Hold'em (EQUILIBRADO salvo indicación)

| Spot | Antes | Después | Por qué |
|---|---|---|---|
| HE-1 **patrón del informe**: TT en board A-A-7, eq 0.81 vs aleatorias | RAISE | **FOLD** | NO_NUTS (le gana cualquier As y todo par mayor), 0 outs |
| HE-2 escalera real en river | RAISE | RAISE | NUTS: no ata |
| HE-3 proyecto de color, 9 outs, barato | RAISE | **CALL** (CAP) | Proyecto real a precio barato |
| HE-4 turn sin proyecto (0 outs fuertes) | CALL | **FOLD** | No hay carta que ver |
| HE-5 HE-1 con all-in rival | CALL 400 | **FOLD** | §4.4 |
| HE-6 HE-3 sin memoria | RAISE | RAISE | Control |
| HE-7 **«829»**: full de sietes en A-A-7-7, eq 0.89, river | RAISE | **FOLD** | Full bueno, no el mejor; river |
| HE-8 identidad + validación de la memoria | = | = | Defaults sin memoria; memoria inválida truena |
| HE-9 unidades | — | — | Royal = NUTS/0 escalones; TT en A-A-7 = NO_NUTS; color = 9 outs; gutshot a la rueda = 4 outs (< 8) |

## 5. Verificación

- **Spots:** `tests/test_freno_db_holdem.py` — 18/18 en verde
  (375 s: CEREBRO_2 corre su lectura categórica por decisión).
- **Identidad diferencial:** batería de 66 firmas (acción, monto
  y texto completo de la razón) — 18 de Omaha sencillo ×3
  perfiles, 24 de doble board (CEREBRO_1, CEREBRO_2 y
  EQUILIBRADO), 24 de Hold'em ×3 perfiles, con estados en la
  forma de los llamantes actuales — corrida contra el árbol
  prístino `0ec5bdf` y contra esta rama: **0 diferencias**. El
  `decide()` de board sencillo no cambió en ninguna decisión.
- **Suite del repo:** completa en verde — 773 tests en 49
  archivos (corrida por archivo, todos «passed», 0 fallos),
  incluidos los del feed/CC que ejercitan el cableado de
  memoria de `feed_core`; más los 18 de este freno: **791**.

## 6. Diferencias contra la especificación de board sencillo

1. **Interfaz de perillas propia** (`db_brake_*` / `brake_*`): la
   rama de A no había aterrizado al construir esta (existía sin
   commits); si A usa otros nombres, unificar en el merge.
2. **«Lo mejor» en doble board es por board** (grado efectivo con
   el otro board muerto), con el nivel intermedio «medio bote
   asegurado» que en board sencillo no existe: NUTS en un board
   no es «sin nuts» ni «nuts» — es medio bote, y el freno lo
   trata como tal (CAP por precio, y all-in sin fold forzado).
3. **El test de proyecto en DB toma el máximo por board**, no un
   conteo combinado: el proyecto vive en un board.
4. **En Hold'em el recálculo contra rango fuerte es una perilla
   del propio freno** (`brake_range_discount`), porque esa
   puerta no tenía `range_discount_*`; en DB el freno consume la
   equity de continuación (que ya trae el `range_discount`
   compartido) y añade el suyo opcional encima.
5. **Alcance postflop en ambos frentes** (§1): el caso preflop
   del informe queda fuera de esta cuadrilla, declarado.
