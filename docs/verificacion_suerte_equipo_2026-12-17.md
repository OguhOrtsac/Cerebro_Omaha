# Verificación de la hipótesis de la SUERTE — bancos de equipo PLO5

**Orden del Ingeniero (2026-12-17 00:43 CST):** en el cribado de
equipo PLO5 cash los 56 tríos terminaron en neto negativo contra el
campo PPL (mejor: −45.18 bb/100) pese a jugar las mismas cartas
entre sí y tener la ventaja de equipo. ¿Ligaron los rivales mejores
cartas en esta muestra, o la pérdida es juego nuestro?

**VEREDICTO (una línea): la pérdida es juego, no reparto** — el
reparto fue parejo (cash: +0.12 ± 0.16 puntos de equity a favor de
los héroes, z +0.76; torneo: −0.10 ± 0.24 pp, z −0.44) y al
invertir los asientos la pérdida siguió a los modelos
(componente de juego −94.7 ± 38.8 bb/100, z −2.44; componente de
asiento +7.9 ± 42.8, z +0.19; la hipótesis de asiento puro quedó
rechazada con z −2.44).

Contexto del cribado cash: 0 de 56 tríos en positivo, mediana
−128.55 bb/100, media −123.98. Vara de siempre en todo lo que
sigue: firma con z ≥ +1.5 y |Δ| ≥ 2.

## Método y qué hay realmente en disco

Los archivos guardados **no contienen las cartas repartidas**: el
JSON de bloque trae netos por mano y por asiento héroe, y el
sidecar de autopsia trae inversiones y decisiones, sin cartas. La
medición fue posible porque el mazo de cada mano es una **función
pura de (semilla de bloque, nº de mano)** (disciplina A-186):

- Cash (`table.Table.play_hand`): baraja `FULL_DECK` con
  `Random(mezclar_semilla(seed, hand_no, "omaha-cash-mazo"))` y
  reparte en orden de asiento 0..5, 5 cartas por asiento.
- Torneo (`tournament.Tournament._play_hand`): mismo patrón con
  dominio `"omaha-torneo-mazo"`, repartiendo en el orden de mesa
  (desde el botón, solo asientos vivos).

La regeneración se **verificó por ejecución** contra la mesa real:
en una corrida de control, las cartas capturadas en vivo en los
asientos 0-5 (manos 0-2, semilla 4,900,000) coincidieron carta a
carta con las regeneradas. Los scripts viven en
`benchmarks/suerte_equipo_runs/` (`audit_reparto.py`,
`run_swap_bench.py`, `drive_swap.py`, `aggregate_swap.py`) y los
resultados crudos en `reparto_resultados.json` y
`swap_resultados.json` de la misma carpeta. Las validaciones en
curso (cash 4,960,000 y torneo 5,500,000) no se tocaron: las
re-corridas escriben solo en la carpeta propia, con stems `SWAP`.

**Métrica de calidad de mano inicial:** equity Monte Carlo de la
mano de 5 cartas contra UN rival aleatorio, con el
`simulate_equity` del propio motor, 60 simulaciones y semilla pura
por (bloque, mano, asiento). Límite declarado: no es equity 6-max
contra el campo real; es una vara de fuerza preflop cuyo sesgo es
idéntico en ambos lados, que es lo que la comparación héroes vs
rivales necesita. Cross-check exacto sin azar: suma de rangos,
cartas altas (T+), pares y palo dominante.

## Prueba 1 — Auditoría de cartas repartidas (cash, cribado completo)

Se regeneraron y midieron **los 1,920 repartos del cribado**
(8 semillas de bloque × 240 manos; los mismos para los 56 tríos):
11,520 manos-asiento.

| Lado | Equity media | n |
|---|---|---|
| Héroes (asientos 0-2) | 0.5011 | 5,760 |
| Rivales (asientos 3-5) | 0.4999 | 5,760 |

- **Diferencia pareada por reparto (héroes − rivales):
  +0.0012 ± 0.0016, z +0.76 — no firma.** Si acaso, los héroes
  recibieron cartas un pelo mejores.
- Por asiento: 0.5024 / 0.5017 / 0.4994 (héroes) contra
  0.5010 / 0.5005 / 0.4983 (rivales). Ningún asiento cargado.
- Heurística exacta: suma de rangos 40.12 vs 39.82; cartas altas
  1.93 vs 1.91; pares 0.554 vs 0.546; palo dominante 2.42 vs 2.42.
  Parejo por donde se mire.

Para explicar −45 bb/100 (el mejor trío) o −124 (la media) por
cartas haría falta una brecha de equity de varios puntos
porcentuales sostenida; la banda de error de la medición es
±0.16 pp y el punto estimado va en dirección contraria. **El
reparto del cribado cash fue justo.**

## Prueba 2 — Intercambio de asientos (la decisiva)

Se re-corrieron los 8 bloques del cribado con los asientos
invertidos — héroes en 3-4-5, rivales PPL en 0-1-2 — con las
**mismas semillas**, para dos tríos: el mejor del cribado
(SUE-SUE-MSU, trío 53) y el mediano (AGR-BAS-SUE, trío 41,
posición 28 de 56). 1,920 manos por trío y brazo; 3,840 manos
pareadas en total. El mazo por asiento es idéntico en ambos
brazos: lo único que cambia es quién ocupa cada asiento (y, con
él, la posición, que rota igual en ambos brazos).

| Trío | Original (0-2) | Swap (3-5) | Δ pareado (swap − orig) |
|---|---|---|---|
| SUE-SUE-MSU | −45.18 ± 86.34 | −199.50 ± 92.66 | −154.32 ± 131.07 (z −1.18) |
| AGR-BAS-SUE | −128.35 ± 68.66 | −5.76 ± 77.24 | +122.59 ± 110.33 (z +1.11) |
| **Pool** | **−86.77** | **−102.63** | **−15.86 ± 85.68 (z −0.19)** |

Lectura:

1. **Los dos Δ apuntan en direcciones opuestas** — un trío empeora
   en los asientos «buenos» y el otro mejora — y el Δ agrupado es
   −15.86 ± 85.68 (z −0.19): **no hay efecto sistemático de
   asiento**. Por trío solo, ningún Δ firma (la varianza por mano
   de PLO5 cash es enorme: errores de ±69 a ±93 bb/100 por brazo);
   la conclusión se sostiene en el pool pareado.
2. **La hipótesis de asiento puro queda rechazada.** Si todo
   fuera el asiento, el swap debería invertir el neto
   (swap = −original, es decir swap + original = 0). Lo medido:
   suma agrupada **−189.39 ± 77.60, z −2.44** — firma en contra de
   la hipótesis, más allá de la vara. Por trío: SUE-SUE-MSU
   −244.68 ± 122.07 (z −2.00, rechazada); AGR-BAS-SUE
   −134.10 ± 95.86 (z −1.40, misma dirección, sin firmar solo).
3. **Descomposición** (neto = juego + asiento; al cambiar de lado
   el asiento se invierte y el juego no): componente de **juego
   −94.70 ± 38.80 bb/100 (z −2.44, firma)** y componente de
   **asiento +7.93 ± 42.84 (z +0.19, cero)**. Es decir: de la
   pérdida agrupada de los dos tríos (−86.77 bb/100 en el brazo
   original), el asiento/reparto explica ~0 (si acaso los asientos
   0-2 ayudaban un poco) y el juego de los modelos explica todo lo
   medido, con firma.

Diferencias declaradas del brazo swap (ruido, no cartas): el
conteo en sombra de equipo fue apagado por costo (el motor
garantiza decisión real idéntica con o sin conteo: la sombra usa
semilla explícita y no toca ordinales); las semillas de decisión
del cerebro y el RNG de los perfiles PPL van atados al asiento
ocupado, así que cada lado recibe la corriente de ruido Monte
Carlo del asiento que ocupa — ruido simétrico que se promedia en
1,920 manos, pero que impide un pareo decisión a decisión: el
pareo es por mazo y mano.

## Prueba 3 — Torneo (versión corta)

- **Auditoría de reparto:** se regeneraron los repartos con los 6
  asientos vivos al inicio de la mano (`alive_start == 6` en los
  sidecars), deduplicados por (seed, sng, hand): **849 repartos
  distintos** (las 25 semillas de SNG × las manos hasta la primera
  caída; mientras nadie cae, el orden de reparto es determinista:
  botón = (t + hand) % 6). Diferencia de equity héroes − rivales:
  **−0.0010 ± 0.0024, z −0.44 — nada.** Por asiento: 0.5058 /
  0.5001 / 0.4935 contra 0.4985 / 0.5035 / 0.5005.
- **Argumento estructural:** las 25 semillas de SNG
  (5,000,000 + t×131) son **las mismas para los 56 tríos y los 4
  campos** — el conjunto de repartos es un factor común. Un
  reparto cargado a favor de los asientos héroes habría inflado a
  los 56 tríos por igual; lo observado es mediana de ROI −0.052,
  media −0.055 y **solo 5 de 56 tríos en positivo**, con el mejor
  (C2_SUELTO×3, +0.0640) en z +1.16, sin firmar.
- **Conclusión torneo:** el ROI positivo de los 5 nominados **no
  se explica por el reparto** — no hubo brecha de cartas a favor
  de los héroes, y el reparto común no puede crear diferencias
  entre tríos. Los 5 positivos son compatibles con la cola alta de
  una distribución centrada bajo cero a 100 SNG por trío (ruido),
  que es exactamente lo que la validación fresca en curso
  (5,500,000) está midiendo.

## Límites de la medición

1. **Lo guardado no trae cartas** (ni, en cash, registros de los
   asientos rivales más allá de sus netos). Todo el reparto se
   regeneró desde las semillas: es exacto por construcción
   (A-186) y se verificó contra la mesa en vivo en una muestra,
   pero no existe un registro independiente guardado contra el
   que contrastar carta a carta.
2. La equity es contra un rival aleatorio con 60 simulaciones
   (ruido MC ~±6 pp por mano, que al promediar 5,760 manos por
   lado baja a ~±0.11 pp): suficiente para detectar la brecha que
   la hipótesis de la suerte necesitaría (varios pp), no para
   resolver diferencias de décimas.
3. El intercambio de asientos se corrió en 2 de los 56 tríos y
   1,920 manos por brazo: por trío solo nada firma en ningún
   sentido; la firma (z −2.44) es del pool de 3,840 manos
   pareadas y de la descomposición agrupada.
4. En torneo solo se auditaron repartos con los 6 asientos vivos
   (849). Con asientos ya caídos, el orden de reparto depende del
   juego de cada trío y no es comparable entre tríos; para esa
   parte vale el argumento estructural de semillas comunes.
5. Nada de esto dice que los modelos pierdan contra cualquier
   campo: el campo del cribado son los 8 perfiles PPL fuertes de
   siempre, y el neto es contra ellos. Lo que queda cerrado es la
   causa: **no fue el reparto ni el asiento; es el juego de los
   modelos contra ese campo.**

## Archivos

- Scripts y crudos: `benchmarks/suerte_equipo_runs/`
  (`audit_reparto.py`, `reparto_resultados.json`,
  `run_swap_bench.py`, `drive_swap.py`, `aggregate_swap.py`,
  `swap_resultados.json`, 16 bloques `plo5_SWAP_*.json`).
- Nada adoptado, nada desplegado; validaciones en curso intactas.
