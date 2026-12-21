# Auditoría de sizing por calle — 2026-12-18

Orden del Ingeniero (2026-12-18 00:08 CST): «hay que ajustar el
tamaño de apuesta que hacemos cada calle». Esta auditoría re-mide
el sizing en el laboratorio con los datos guardados de los bancos
de equipo y de la liga cash. La auditoría de fugas de manos
reales del 2026-12-13 no encontró fuga de sizing, pero con 1,215
decisiones de un solo día y de otro contexto (mesa real PLO6);
aquí la muestra es de laboratorio, dos órdenes mayor, y el
resultado es distinto — ver §5.

Alcance vigente al diseñar la corrección (decisiones del
Ingeniero 2026-12-18 00:12 y 00:14 CST): EQUILIBRADO, SEGURO y
AGRESIVO quedan apartados del frente Omaha/PLO5; se reportan
como dato histórico. La corrección (perilla y banco) cubre solo
**C2_BASE, C2_SUELTO y C2_MUY_SUELTO**. El código de los
perfiles no se toca.

## 1. Método y límites (declarados)

**Cómo decide el tamaño el cerebro (código).** La fracción sale
de `sizing_tiers` en `Policy` vía `_sizing_fraction(equity
ajustada)`: escalera (equity mínima → fracción del bote tras
igualar). C2_BASE y perfiles base: (0.75→1.00, 0.65→0.75,
0→0.50); C2_SUELTO: (0.72→1.00, 0.60→0.78, 0→0.58);
C2_MUY_SUELTO: (0.70→1.00, 0.55→0.80, 0→0.65). **La escalera es
la misma en flop, turn y river**: no hay diferenciación por
calle en el sizing base (solo las candidatas de spot —
INDUCCIÓN, ESCALADA_CALLE, BOTE_NUTS, PROTECCIÓN, CHECK_RAISE—,
todas en None en las marchas C2). La apuesta por valor usa
fracción × bote; la subida por valor, igualada + fracción ×
bote tras igualar, con topes pot-limit.

**Fuentes y qué se pudo medir:**

| Fuente | Muestra | Monto por apuesta | Fracción |
|---|---|---|---|
| Liga cash PLO5 (`liga_cash_runs`) | 24 sesiones, 10,080 manos, campo espejo (los 6 modelos entre sí) | EXACTO (`decision.amount` registrado por el arnés) | directa |
| Equipo cash (`equipo_plo5_runs`) | 488 bloques (448 cribado + 40 validación), campo PPL | NO guardado: **reconstruido** postflop | reconstruida |
| Equipo torneo (`equipo_torneo_runs`) | 224 bloques | sin pot por decisión | NO reconstruible |

Reconstrucción en equipo: las decisiones guardan
`to_call` y `pot` pero no el monto apostado; las manos guardan
la inversión por calle del asiento. Si el héroe subió exactamente
una vez en la calle, monto = inversión de la calle − Σ `to_call`
de sus calls en esa calle. Cobertura: **73,441 de 79,369 calles
postflop con subida reconstruidas (92.5%)**; 5,928 calles con
2+ subidas del héroe quedan fuera; 0 montos inválidos.
**Preflop queda fuera de la reconstrucción** (las ciegas están
dentro de `inv_preflop` sin registro de quién las puso). La
fracción se define como el cerebro la usa: apuesta sin apuesta
enfrente = monto/bote; subida = (monto − to_call)/(bote +
to_call), es decir incremento sobre el bote tras igualar.

**Atribución de neto:** a cada apuesta/subida se le atribuye el
delta completo de la mano de ese asiento. Es un corte
transversal por calle (una mano puede contar en flop y en
river), el mismo criterio de las autopsias previas; no es una
partición. Los z de equipo son por archivo (488 valores) y los
de liga por sesión (24 valores).

**Confusión declarada (la más importante):** la fracción es
función de la equity ajustada POR DISEÑO. La cubeta 0.33–0.66
contiene las manos más débiles que aún apuestan; que pierda no
prueba por sí solo que el TAMAÑO sea el error — puede ser el
rango. Por eso el patrón se lleva a banco pareado (§6), no a
adopción directa.

**La cubeta <0.33 no es un escalón de la escalera:** mezcla
apuestas topadas por stack, min-raises e invitaciones de
equipo. Su neto es fuertemente positivo en equipo (flop
+70.19 bb/mano, n=513; turn +42.53, n=1,442; river +27.96,
n=1,632) por selección (all-ins cortos y spots de equipo con
mano combinada fuerte); no se diseña nada sobre ella.

## 2. Distribución de tamaños

En la liga (montos exactos), las fracciones postflop se apilan
en los tres escalones de la escalera — 0.50, 0.75 y 1.00 del
bote tras igualar — como era de esperar:

| Calle | n apuestas/subidas | en 0.50±0.05 | en 0.75±0.05 | en 1.00 | inversión media por apuesta |
|---|---:|---:|---:|---:|---:|
| Preflop | 10,343 | 6,411 (62%) | 562 | 16 | 13.2 bb |
| Flop | 5,791 | 928 | 1,935 | 2,018 | 42.2 bb |
| Turn | 4,742 | 570 | 1,250 | 2,152 | 60.2 bb |
| River | 4,145 | 337 | 829 | 2,390 | 65.0 bb |

En equipo (diagnóstico 2026-12-17), la inversión total del trío
promedio se reparte: preflop 35.0%, flop 25.1%, turn 23.4%,
river 16.5%.

## 3. Neto por cubeta de tamaño y calle

### 3.1 Contra el campo PPL (equipo cash, reconstruido)

Neto atribuido por asiento-mano (bb y bb/mano; z por archivo):

| Calle | Cubeta | n | Neto (bb) | bb/mano | z |
|---|---|---:|---:|---:|---:|
| Flop | <0.33 | 513 | +36,008 | +70.19 | +10.32 |
| Flop | **0.33–0.66** | 6,306 | **−12,843** | **−2.04** | **−3.22** |
| Flop | 0.66–1.00 | 24,241 | +134,744 | +5.56 | +15.69 |
| Turn | <0.33 | 1,442 | +61,330 | +42.53 | +12.77 |
| Turn | **0.33–0.66** | 4,110 | **−25,633** | **−6.24** | **−6.94** |
| Turn | 0.66–1.00 | 17,937 | +145,053 | +8.09 | +20.89 |
| River | <0.33 | 1,632 | +45,623 | +27.96 | +9.05 |
| River | 0.33–0.66 | 2,375 | +13,049 | +5.49 | +4.55 |
| River | 0.66–1.00 | 14,577 | +101,885 | +6.99 | +19.33 |

Detalle que afina el patrón: dentro de la cubeta media, el
daño está en las manos que llegan a **showdown** (flop: neto
showdown −32,443 contra neto total −12,843, es decir sin
showdown la cubeta gana +19,600; turn: −50,104 contra −25,633,
sin showdown +24,471). Apostar medio en flop/turn gana cuando
la mano se cierra sin mostrar y sangra cuando pagan y se
muestra: el tamaño no expulsa lo que nos gana y la mano que
llega pagando hasta el final es mejor que la nuestra del
escalón bajo.

### 3.2 Liga cash (campo espejo, montos exactos)

| Calle | Cubeta | n | Neto (bb) | bb/mano | z |
|---|---|---:|---:|---:|---:|
| Flop | 0.33–0.66 | 1,235 | −10,710 | −8.67 | −1.31 |
| Flop | 0.66–1.00 | 4,495 | +88,103 | +19.60 | +7.16 |
| Turn | 0.33–0.66 | 817 | −9,938 | −12.16 | −1.64 |
| Turn | 0.66–1.00 | 3,768 | +97,947 | +25.99 | +11.08 |
| River | 0.33–0.66 | 512 | −22,374 | −43.70 | −4.96 |
| River | 0.66–1.00 | 3,501 | +92,319 | +26.37 | +14.40 |
| Preflop | 0.33–0.66 | 9,411 | +49,274 | +5.24 | +4.80 |
| Preflop | 0.66–1.00 | 910 | −15,481 | −17.01 | −2.28 |

La cubeta media pierde en flop y turn en la liga también
(mismo signo que contra PPL; z por sesión más flojo por ser 24
sesiones). En river las fuentes **discrepan**: liga −43.70
(z −4.96) contra equipo +5.49 (z +4.55). En preflop el patrón
se invierte (la cubeta alta pierde) — se reporta sin diseñar
nada: el frente preflop está congelado y en equipo no es
reconstruible.

## 4. Por modelo (equipo cash, cubeta 0.33–0.66)

bb/mano de la cubeta media, flop / turn:

| Modelo | Flop (n) | Turn (n) | Escalón bajo de su escalera |
|---|---:|---:|---:|
| C2_SUELTO | **−6.35** (1,460) | **−3.65** (856) | 0.58 |
| AGRESIVO (histórico) | −1.45 (1,418) | **−8.30** (1,021) | 0.50 |
| C2_BASE | −0.49 (1,352) | **−5.16** (812) | 0.50 |
| SEGURO (histórico) | +4.44 (207) | −5.20 (253) | 0.50 |
| EQUILIBRADO (histórico) | −1.22 (1,116) | **−14.43** (697) | 0.50 |
| C2_MUY_SUELTO | −0.53 (753) | +3.26 (471) | **0.65** |

La lectura que sostiene el diseño: la fuga de la cubeta media
aparece en flop y/o turn en todos los modelos cuyo escalón
bajo es 0.50–0.58, y **no aparece en C2_MUY_SUELTO, cuyo
escalón bajo ya es 0.65** y por tanto casi no apuesta en esa
cubeta (sus fracciones caen en 0.66–1.00, que gana: flop
+8.47, turn +8.49, river +10.60 bb/mano). No es prueba causal
—MSU difiere en más perillas—, pero es la comparación natural
que apunta al escalón, no al modelo.

## 5. Cruce con las fugas conocidas

Descomposición del dinero invertido por asiento-mano (equipo
cash pooled, 488 archivos; el dinero de calls es exacto desde
las decisiones, la agresión postflop es inversión de calle
menos calls, y el residual preflop es subidas propias preflop
más ciegas):

| Grupo | Asientos-mano | Neto (bb) | Inversión (bb) | Calls | Agresión propia postflop | Residual preflop |
|---|---:|---:|---:|---:|---:|---:|
| Banda 50+ bb con showdown | 23,102 | −146,830 | 2,229,206 | 1,017,913 (**45.7%**) | 916,832 (41.1%) | 294,560 (13.2%) |
| Banda 50+ bb sin showdown | 6,362 | +161,739 | 483,525 | 84,556 (17.5%) | 357,392 (**73.9%**) | 41,590 (8.6%) |
| Todo showdown | 63,611 | −192,479 | 2,462,132 | 1,162,017 (47.2%) | 959,151 (39.0%) | 341,164 (13.9%) |
| Todo | 437,760 | −149,874 | 3,916,050 | 1,504,579 (38.4%) | 1,787,276 (45.6%) | 624,497 (15.9%) |

(Los números exactos de cada grupo están en
`benchmarks/auditoria_sizing_2026-12-18.json`.)

Conclusiones del cruce:

1. **El agujero 50+ con showdown NO nace principalmente de
   nuestros tamaños.** El 45.7% del dinero de esas manos es
   dinero de CALLS ante tamaños rivales; la agresión propia
   postflop es 41.1% y el residual preflop (subidas propias +
   ciegas) 13.2%. Aunque todo nuestro sizing postflop fuera
   perfecto, la mayor tajada del agujero seguiría entrando por
   la puerta de los calls — que es la fuga ya conocida (calls
   finales de river/turn del diagnóstico) y NO es sizing.
2. **Nuestra agresión gana cuando la mano no llega a
   showdown** (banda 50+ sin showdown: +161,739 con 73.9% del
   dinero puesto por agresión propia). El problema no es
   «apostar» en abstracto: es el escalón bajo en flop/turn
   cuando pagan hasta mostrar (§3.1).
3. Los calls finales de river/turn (la fuga mayor del
   diagnóstico: −116,227 y −89,086 bb) son decisiones de CALL:
   el sizing propio solo los toca de forma indirecta (el bote
   que construimos antes fija el precio que enfrentamos). El
   banco de sizing no pretende corregir esa fuga; ataca la
   cubeta media de apuestas propias, que es secundaria y
   acotada.

**Torneo (solo agregados; sin pot por decisión no hay
fracciones):** neto sobre invertido por calle del equipo —
preflop −7.4% (70.69M fichas), flop +6.1% (52.12M), turn +3.9%
(37.94M), river −5.4% (25.51M). No se puede atribuir a tamaños
con lo guardado; la fuga dominante de torneo es la fase final
(diagnóstico) y los gates de esa zona ya firmaron en contra
dos veces. El diseño de corrección es solo cash.

## 6. Veredicto y corrección diseñada

**Sí hay patrón con peso, y es accionable:**

1. La cubeta 0.33–0.66 en **flop y turn** pierde en dos
   fuentes independientes (campo PPL: z −3.22 y −6.94; liga:
   mismo signo), y es exactamente donde aterriza el escalón
   bajo de la escalera (0.50 en C2_BASE, 0.58 en C2_SUELTO).
2. La marcha con escalón bajo 0.65 (C2_MUY_SUELTO) no muestra
   la fuga.
3. En river no hay patrón consistente entre fuentes → el
   river queda fuera del brazo.
4. El sizing NO es la fuga principal del sistema (esa es el
   dinero de calls, §5.1): es una fuga secundaria, acotada a
   una cubeta y dos calles. La expectativa honesta del banco
   es recuperar una parte menor del neto, no cerrar el
   agujero de equipo.

**Corrección diseñada (preparada, NO lanzada):**

- Perilla nueva `Policy.sizing_street_mult` (flop, turn,
  river), default (1.0, 1.0, 1.0) = identidad exacta,
  implementada en `brain.py` (tras `_sizing_fraction` en la
  apuesta por valor y la subida por valor; no toca preflop,
  calls, checks, candidatas de spot ni doble board) con
  `tests/test_sizing_street_mult.py` (5 tests: default neutro
  en todo el alcance, identidad, escalado 0.50→0.65 en apuesta
  y subida de flop, river intacto). Suite de regresión corrida
  junto a las perillas hermanas: 18/18 verde.
- Banco **B4-SIZING-CALLE**: pareado OFF (1.0, 1.0, 1.0) vs
  ON (1.3, 1.3, 1.0) — el ×1.3 lleva el escalón bajo de
  C2_BASE de 0.50 a 0.65 y el de C2_SUELTO de 0.58 a 0.754,
  al borde de la cubeta que gana; el escalón medio sube al
  tope pot-limit y el alto ya está en el tope, así que la
  mordida efectiva es el escalón bajo (declarado en el
  LANZAMIENTO). Solo tríos de marchas C2 (46, 52, 55, 50,
  53), 8 perfiles PPL, 960 manos/bloque, 40 unidades por
  brazo, serie 6,700,000. Manifiesto
  `benchmarks/equipo_sizing_jobs.json`; lanzamiento y
  agregación en `benchmarks/equipo_sizing_runs/LANZAMIENTO.md`;
  veredicto en `docs/banco_sizing_calle_resultado.md`.
- Piloto corrido (trío 46 vs Cash_plo5, 240 manos/brazo,
  `benchmarks/equipo_sizing_piloto/`): la perilla mueve los
  tamaños exactamente como fue diseñada — flop: 0.50×6 → 0.65×6
  y 0.75×12 → 0.97–0.98×12; turn: 0.50×11 → 0.65×9 y 0.75×8 →
  0.97–0.98×9; river idéntico (0.50 y 0.75 intactos) — sin
  romper el arnés. Detalle en el doc del banco. (El neto del
  piloto es un solo bloque por brazo: no es evidencia.)

**Dato que faltaría para medir mejor:** guardar el monto
exacto de cada decisión en los sidecars de equipo (como ya
hace la liga) eliminaría la reconstrucción, habilitaría
preflop y las calles con 2+ subidas, y permitiría atribuir el
neto desde la calle de la apuesta en vez de la mano completa.
Queda como recomendación de instrumentación, no como bloqueo:
la cobertura reconstruida (92.5%) basta para el patrón de
flop/turn.

## Artefactos

- Script: `benchmarks/auditoria_sizing_2026-12-18.py`
- Datos: `benchmarks/auditoria_sizing_2026-12-18.json`
- Perilla: `src/plo6_engine/brain.py` (`sizing_street_mult`,
  `_sizing_fraction_calle`); tests:
  `tests/test_sizing_street_mult.py`
- Banco: `benchmarks/equipo_sizing_jobs.json`,
  `benchmarks/equipo_sizing_runs/LANZAMIENTO.md`,
  `docs/banco_sizing_calle_resultado.md`, piloto en
  `benchmarks/equipo_sizing_piloto/`
- Nada adoptado (la perilla queda en (1.0, 1.0, 1.0) en todas
  las policies vivas), nada lanzado en firme, nada desplegado.
