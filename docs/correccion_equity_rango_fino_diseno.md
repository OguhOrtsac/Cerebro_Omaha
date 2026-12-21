# Corrección del cerebro común — equity por rango con resolución dentro de clase de la fuerza (board sencillo)

Corrección candidata del cerebro común de Cerebro 2
(2026-12-20), sucesora de B5 (`sb_range_alpha`, firmó
fuerte y fue ADOPTADA por el Ingeniero el 2026-12-19) y de
B6 (`sb_range_bet_mult`, firmó en ambos cortes el
2026-12-20; su adopción sigue reservada a su palabra).
Ataca la fuga dominante que el diagnóstico post-B6 midió
con α=1.0 y β=1.0 activos. Alcance: solo las tres marchas
de Cerebro 2 (decisión del Ingeniero 2026-12-18); preflop
congelado. Nada se adopta con este documento: la perilla
nace en 0.0 y el banco solo mide.

## 1. Diagnóstico post-B6 — la fuga que queda (brazo B6-ON)

Script `benchmarks/diagnostico_b6_on_2026-12-20.py`, datos
en `benchmarks/diagnostico_b6_on_2026-12-20.json` (minado
de los 176 sidecars `*.autopsy.json` de
`benchmarks/equipo_rango_tamano_runs/`).
**Reconciliación:** por bloque, la suma de deltas del
sidecar por asiento héroe contra `block.seat_net_bb` del
JSON principal difiere **0.0** en los 176 bloques; el neto
pooled reconstruido desde los sidecars coincide con los
resúmenes oficiales a la centésima en los cuatro cortes
(equipo OFF +13.52 / ON +25.95; individual OFF −10.58 /
ON −4.60 bb/100). Sin discrepancias.

### Lo que B6 ya curó (para no re-diagnosticarlo)

Con α+β el showdown de equipo pasó a positivo (+10,933 bb
contra +3,433 de la v1) y la banda de inversión 50+ bb con
showdown — el agujero del diagnóstico post-B5 — quedó en
+17,113 bb (z +1.9). El neto de equipo es +25.95 bb/100.
La fuga de calls finales se redujo (equipo: −43,070 bb con
α solo en B5 → −17,593 bb con α+β) pero NO se cerró: sigue
siendo la fuga dominante, mayor que el neto total del
equipo.

### La fuga dominante residual: los calls que CIERRAN la acción en turn y river

**Equipo (B6-ON, 115,200 filas mano-asiento):**

- Decisión final CALL: n=3,258, **−17,592.55 bb, z −2.45**
  (B6-OFF: −20,451.52, z −2.84 — β ayudó, no cerró).
- Por calle del call final: **river n=748, −11,996.52 bb,
  z −5.81** (media −16.0 bb/call); **turn n=664,
  −11,355.51 bb, z −3.90** (media −17.1 bb/call). Flop y
  preflop, positivos.
- Por banda de precio del call final (turn+river): pierde
  en TODAS — river ≥25 bb: −6,724.84 (z −3.63); river
  10–25: −3,503.28 (z −4.73); **river <10 bb: −1,768.40
  (z −3.40)**; turn ≥25: −7,151.87 (z −2.98). Ya no es un
  problema de precio: ni los calls baratos se salvan.
- El héroe **cobra solo el 35.6 %** de sus calls finales
  en el showdown.
- Por capa de equipo: los calls finales de turn/river en
  manos donde la capa tocó alguna decisión (jugada o
  sombra) suman **−21,888.50 bb (n=1,194, z −6.79)**; los
  de manos sin capa, −1,463.53 (n=218, z −0.96, sin
  firma). El subconjunto más tóxico: la decisión final
  MISMA cambiada por la visión (sombra en el call final):
  **n=227, −9,410.76 bb, z −15.4, media −41.5 bb/mano**.
  Declarado: es asociación con sesgo de selección (las
  manos con socio activo son las profundas y multiway),
  no causalidad — pero la puerta de equipo NO es el
  mecanismo: en la foto C2 `team_call_carry = 0.0` y
  `team_no_expel = 0.0` (verificado en
  `cerebro2_variantes.py`), la única jugada registrada en
  las decisiones es ESCALADA (5,596) y **ningún call final
  lleva jugada de equipo**: los calls los decide la puerta
  de continuación ordinaria, con la equity condicionada.
- Por trío: el 55 (MSU×3) concentra el volumen de calls
  finales (n=1,657 de 3,258; su river: −6,029.29, z
  −4.11); los demás tríos pierden en el mismo corte sin
  firmar por separado.

**Individual (B6-ON, 46,080 filas):** los calls finales
agrupados quedan en ~0 (+602.19, z +0.13) porque preflop y
flop compensan, pero el mismo agujero aparece donde el
estimador manda: **turn n=120, −2,773.11 bb, z −2.42**
(media −23.1 bb/call); manos con call en river: −1,289.68
(z −2.27). Menos volumen (201 calls finales turn/river
contra 1,412 de equipo), la misma enfermedad por call
(−18.2 bb/call contra −16.5 de equipo).

### Causa raíz en el estimador: la fuerza es una cubeta de 9 clases

La verosimilitud de α/β mira la mano muestreada del
apostador SOLO por su **clase treys** (`_bettor_strengths`:
s = (9 − clase)/8, 9 valores posibles). Dentro de una
clase, TODAS las manos pesan idéntico. Medido por
ejecución en un board de color (Ks Qs 7s 4h 2d), con el
exponente típico de river α·A·(1+β·r) = 4:

| mano del apostador | s de clase | peso clase | s fina ajustada | peso fino |
|---|---|---|---|---|
| color a las nuts (AsJs) | 0.625 | 0.1926 | 0.710 | — |
| color medio (Ts9s) | 0.625 | 0.1926 | 0.640 | — |
| color débil (6s5s) | 0.625 | 0.1926 | 0.631 | — |
| dos pares altos (KQ) | 0.250 | 0.0112 | 0.289 | — |
| dos pares bajos (74) | 0.250 | 0.0112 | 0.212 | — |

La frecuencia real con la que el campo apuesta crece
DENTRO de la clase (se apuesta el color a las nuts mucho
más que el débil), pero el peso no lo ve: el rango
condicionado carga de más la parte débil de cada clase
fuerte, la equity condicionada del héroe sale
sistemáticamente optimista justo en los spots donde paga,
y paga. En river la fuerza hecha ya es exacta — lo que
queda tosco no es la calle, es la resolución. Es la misma
familia de corrección que α (qué línea) y β (qué tamaño):
ahora, **qué tan fuerte dentro de su clase**.

Causas secundarias medidas y declaradas (NO son esta
candidata): (a) la guarda ESS tiene un acantilado — a 60
sims (las del banco), en la esquina extrema (exponente
≥ ~9: A≥3 con r=2) la estimación condicionada solo aplica
en el 25–50 % de las semillas y el resto cae a la equity
uniforme (sonda por ejecución sobre `decide`); es una
esquina, no el grueso de los spots; (b) los demás rivales
vivos quedan uniformes (limitación declarada desde §13:
condicionar a un segundo rival exige plomería nueva y una
verosimilitud de línea pasiva, no de agresión); (c) la
fuerza con proyectos (v2 declarada en el diseño de B5)
empujaría los calls de turn hacia ARRIBA (los proyectos
del apostador son manos que el héroe va ganando), el signo
contrario a la fuga medida — no es esta candidata.

### Lo que NO es (medido y descartado antes)

No es un piso de margen (B1 pisos en equipo: sin firma;
puerta de river DB: sin firma; gates SNG ×2: en contra),
no es una puerta de inversión (B3: sin firma), no es
tamaño propio (B4 sizing: sin firma), no es la puerta de
equipo (apagada en la foto C2, arriba) y no es el reparto
(verificación de suerte 2026-12-17: la pérdida es juego).

## 2. La candidata: `Policy.sb_range_fine_blend`

Perilla nueva en `Policy` (`brain.py`), default **0.0 =
identidad bit a bit** con la configuración medida en B6
(con γ=0 la fuerza es exactamente la de clase y no se
computa score fino alguno; con α=0 no corre nada).

- **Disparo:** el mismo de `sb_range_alpha` (board
  sencillo, turn/river, `to_call > 0`, conteo del
  apostador plomeado ≥ 1, no «solos»). γ solo actúa
  dentro de ese disparo, sobre la MISMA simulación y la
  MISMA semilla.
- **Mecanismo:** la fuerza por board del apostador pasa de
  s_clase a **s_clase + γ·(s_fina − centro_fino(clase))**,
  donde s_fina = 1 − (score − 1)/7461 con el score treys
  de `_best_score_partial` (el mismo que hoy produce la
  clase: orden total de manos hechas) y centro_fino(clase)
  = el valor fino del punto medio del intervalo de scores
  de la clase (intervalos = los MAX_* del evaluador,
  tabla `_CLASS_FINE_CENTER`). Los centros de clase NO se
  mueven: la mano media de cada clase conserva su s; solo
  se reparte peso DENTRO de la clase, de la parte débil a
  la fuerte. Resultado topado a [0, 1]. El exponente no
  cambia: α·A·(1 + β·r) con los α/β de cada brazo.
- **γ del brazo ON = 1.0**, declarado ANTES del piloto:
  resolución interna completa. Es el valor que separa al
  máximo las manos de una misma clase sin tocar ningún
  centro (la desviación fina máxima dentro de clase es la
  mitad del ancho fino de la clase; en la clase de color,
  la más ancha de las fuertes, ±0.086 sobre 0.625). Un γ
  menor mediría una versión diluida del mismo mecanismo;
  si γ=1 firmara en contra por sobre-resolución, la
  iteración natural es γ=0.5 (§4).
- **Qué no toca:** preflop (congelado), flop, doble board
  (§13/§16 usan `_bettor_strengths` sin γ: su camino no
  recibe la mezcla y queda bit a bit), puertas de
  raise/apuesta y de equipo, tamaños propios, la guarda
  ESS ≥ 8.
- **Exposición:** la explicación trae `sb_range_fine_blend`
  (el γ de la Policy) junto a los campos de α/β.
- **Limitaciones declaradas:** (1) la fuerza sigue siendo
  de mano hecha — los proyectos puntúan por su componente
  hecha, como en α/β; (2) los demás rivales vivos quedan
  uniformes; (3) el ajuste puede cruzar ligeramente la
  frontera entre clases vecinas (una pareja alta ajusta a
  0.279, por encima de unos dos pares bajos a 0.212: es el
  orden real de manos hechas, declarado); (4) el brazo OFF
  de este banco NO es el estado de producción (α adoptada
  = 1.0, β = 0.0) sino la configuración exacta que firmó
  en B6 (α=1.0, β=1.0, γ=0.0): el banco mide el INCREMENTO
  de la resolución fina sobre α+β, no α+β otra vez. Si B7
  firma, la adopción de γ (y la de β, aún pendiente) sigue
  siendo palabra del Ingeniero.

**Pruebas** (`tests/test_sb_range_fine_blend.py`, 6/6;
batería relacionada 150/150 y humos 13/13): default 0.0
en Policy, perfiles vivos y las tres marchas (con α
verificada en su alcance adoptado y β en 0.0); identidad
con γ=0 contra la configuración de B6 (acción, monto,
equity condicionada y ESS idénticos en turn, river, flop,
preflop, doble board y el spot de comportamiento); sin α,
γ no corre; resolución dentro de clase por unidad (color
nuts 0.710 > medio 0.640 > débil 0.631 contra 0.625 plano;
dos pares altos 0.289 > bajos 0.212 contra 0.250 plano);
comportamiento en river (el color medio T9 que la
configuración de B6 sube con condicionada 0.518 foldea con
γ=1: condicionada 0.384 < umbral 0.393 — la candidata
cambia la equity de entrada y la subida marginal cae por
la puerta de continuación, la composición declarada de
α/β); flop no aplica.

## 3. Piloto pareado (funcionamiento — Δ declarado RUIDO)

`benchmarks/piloto_sb_range_fino_2026-12-20.py`; datos en
`benchmarks/sb_range_fino_piloto_2026-12-20.json` y
`benchmarks/piloto_rango_fino_runs/`. Trío BAS×3 y C2_BASE
solo contra Cash / Raise_Pot_Cash / NIT, 240 manos por
bloque y brazo, 60 sims, series piloto 6,925,000 (equipo)
y 6,935,000 (individual). Brazos PIL-OFF (α=1.0, β=1.0,
γ=0.0) vs PIL-ON (α=1.0, β=1.0, γ=1.0). Resultados en §5.

## 4. Banco completo — PREPARADO, NO LANZADO

**Banco B7-EQUITY-RANGO-FINO-SB.** Manifiesto:
`benchmarks/equipo_rango_fino_jobs.json`. Conductor
idempotente: `benchmarks/drive_rango_fino.py` (espejo del
de B6 con bitácoras propias). Lanzamiento:
`benchmarks/equipo_rango_fino_runs/LANZAMIENTO.md`.
Veredicto: `docs/banco_equity_rango_fino_resultado.md`.

- **Series verificadas libres en disco el 2026-12-20:**
  equipo **6,920,000**, individual **6,930,000** (usadas:
  6,900,000/6,910,000 de B6 y sus pilotos 6,905,000/
  6,915,000; sin archivos con las series nuevas — conteo
  de `*seed692*`/`*seed693*` en benchmarks: vacío).
  Semilla = serie + índice_perfil×100 + bloque, la misma
  en ambos brazos (cartas pareadas, arnés A-186).
- **Brazos:** B7-OFF = `sb_range_alpha 1.0` +
  `sb_range_bet_mult 1.0` (la configuración exacta que
  firmó en B6); B7-ON = la misma + `sb_range_fine_blend
  1.0`. Δ pareado ON − OFF aísla la resolución fina.
- **Equipo:** tríos solo-C2 46/52/55/50/53 × 8 perfiles
  PPL originales × 960 manos = 40 unidades/brazo, 80
  totales.
- **Individual:** las 3 marchas solas × 8 perfiles × 2
  bloques × 960 manos = 48 unidades/brazo, 96 totales.
- **Total: 176 unidades** (expansión del conductor
  verificada por ejecución antes de preparar: EQ 40+40,
  IND 48+48).
- **Agregación:** las de B5/B6 (`aggregate_equipo_bancos.py`
  y `aggregate_rango_individual.py`) con fases B7-OFF/
  B7-ON; comandos exactos en el LANZAMIENTO.
- **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100, pooled y por
  trío/modelo.
- **Nada se adopta con el resultado:** γ queda en 0.0 en
  producción (y β igual); la adopción es palabra del
  Ingeniero.

### Si el mecanismo firmara en contra (alternativas cercanas, declaradas)

1. **γ menor (0.5):** si la resolución completa
   sobre-concentra (rompe calls defendibles contra la
   parte débil de las clases, o el ESS cae), la iteración
   natural es γ=0.5 con el mismo banco.
2. **Suavizado ESS:** sustituir el acantilado ESS ≥ 8 por
   una mezcla continua (equity uniforme + (condicionada −
   uniforme)·min(1, ESS/8)) ataca la causa secundaria (a)
   medida en la sonda; es otra perilla y otro banco.
3. Lo que NO sigue: un piso de margen sobre los calls
   finales (medido y no firmado en B1, river DB y B3; el
   diagnóstico muestra el daño dentro del estimador, no
   en el umbral) ni la fuerza con proyectos como sustituto
   — empuja los calls de turn hacia arriba, el signo
   contrario a la fuga.

## 5. Resultados del piloto (cerrado 2026-12-20)

12/12 bloques (trío BAS×3 y C2_BASE solo × Cash /
Raise_Pot_Cash / NIT × 2 brazos, 240 manos, 60 sims).
Datos: `benchmarks/sb_range_fino_piloto_2026-12-20.json`.

| corte | perfil | PIL-OFF (bb) | PIL-ON (bb) | Δ (bb) | cambios última decisión |
|---|---|---|---|---|---|
| trío 46 | Cash | +52.74 | +52.74 | 0.00 | — |
| trío 46 | Raise_Pot_Cash | +1,391.87 | +1,391.87 | 0.00 | — |
| trío 46 | NIT | +40.99 | +6.79 | −34.20 | FOLD→CHECK ×1 |
| solo BAS | Cash | −154.14 | −136.39 | +17.75 | CALL→FOLD ×1 |
| solo BAS | Raise_Pot_Cash | −309.65 | −309.65 | 0.00 | — |
| solo BAS | NIT | −142.56 | −142.56 | 0.00 | — |

Δ total −16.45 bb / 1,440 manos: **RUIDO declarado**, sin
lectura (signo mixto por perfil, como en los pilotos de
B5/B6). La palanca aplica y cambia decisiones reales de
banco en la dirección del mecanismo (un CALL→FOLD en el
corte individual; la conversión exacta por spot está
probada a 2,000 sims en los tests: river, color medio,
condicionada 0.518 → 0.384). Los cambios son pocos a
escala piloto POR CONSTRUCCIÓN: la desviación dentro de
clase está topada por la mitad del ancho fino de cada
clase (±0.086 en color), así que la candidata solo mueve
los spots que ya viven pegados al umbral — el banco de
176 unidades es la medición, no el piloto.
