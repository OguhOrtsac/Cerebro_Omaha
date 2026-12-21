# Corrección del cerebro común — equity por rango con el acantilado ESS suavizado (board sencillo)

**Fecha:** 2026-12-21. **Árbol:** `cerebro-paquete2`, rama
`paquete-mejoras-2026-12-08`. **Estado:** diagnóstico minado,
sonda ESS corrida, candidata implementada y piloteada;
perilla en OFF (0.0); banco completo PREPARADO, NO lanzado;
nada adoptado, nada desplegado. **En producción viven
`sb_range_alpha` = 1.0 y `sb_range_bet_mult` = 1.0 en las
tres marchas C2** (adoptadas el 2026-12-19 y el 2026-12-20);
este banco mide UNA perilla nueva sobre esa configuración
exacta.

**Punto de partida.** B5 (`sb_range_alpha`) firmó fuerte y
se adoptó; B6 (`sb_range_bet_mult`) firmó en ambos cortes y
se adoptó; B7 (`sb_range_fine_blend`, γ) cerró 176/176 y NO
firmó en ningún corte (equipo Δ +0.34 ± 2.53, z +0.13;
individual Δ +0.51 ± 1.05, z +0.48 —
`docs/banco_equity_rango_fino_resultado.md`). La
reconciliación B6↔B7
(`benchmarks/reconciliacion_b6_b7_runs/INFORME.md`) resolvió
que no hubo regresión (el código actual reproduce B6-ON bit
a bit) y dejó la lección que manda en este banco: **la
evidencia de una perilla es su Δ pareado ON−OFF en la MISMA
serie; ningún neto absoluto entre series se presenta como
nivel** (la dispersión entre bloques de 960 manos es SD ≈
91–111 bb/100; el SE entre series independientes es ≈ 22
bb/100, ~8 veces el del Δ pareado). La orden permanente de
trabajo continuo (2026-12-18 22:23) manda, al cerrar un
banco, sacar conclusiones y preparar la siguiente vía: este
documento diseña UNA sola candidata sobre la fuga residual.

---

## 1. Diagnóstico — la fuga que queda con α+β (y lo que B7 descartó)

Del diagnóstico post-B6
(`benchmarks/diagnostico_b6_on_2026-12-20.json`, minado de
los 176 sidecars de B6 y reconciliado a la centésima contra
los resúmenes oficiales), brazo B6-ON = la configuración hoy
en producción:

- **Equipo:** la decisión final CALL suma n=3,258,
  **−17,592.55 bb, z −2.45**. Por calle del call final:
  **river n=748, −11,996.52 bb, z −5.81** (media −16.0
  bb/call); **turn n=664, −11,355.51 bb, z −3.90** (media
  −17.1 bb/call). Flop y preflop, positivos.
- Por banda de precio (turn+river) pierde en TODAS: river
  ≥25 bb: −6,724.84 (z −3.63); river 10–25: −3,503.28
  (z −4.73); river <10 bb: −1,768.40 (z −3.40); turn ≥25:
  −7,151.87 (z −2.98). El héroe **cobra solo el 35.6 %** de
  sus calls finales en el showdown.
- **Individual:** el mismo agujero donde el estimador manda
  (turn n=120, −2,773.11, z −2.42; −18.2 bb/call contra
  −16.5 de equipo).
- Lo que α+β ya curó (no re-diagnosticar): el showdown de
  equipo pasó a positivo y la banda de inversión 50+ con
  showdown quedó en +17,113 bb (z +1.9).

**Lo que B7 descartó:** la resolución fina de la fuerza
DENTRO de clase (γ) no mueve el neto pareado (z +0.13 /
+0.48). La tosquedad de la fuerza por clase no es el
residuo medible. Las causas secundarias que el propio
diagnóstico y el diseño de B7 dejaron declaradas son dos:
**(a) el acantilado de la guarda ESS** — con exponentes
extremos la estimación condicionada se descarta entera y
manda la uniforme — y **(b) los rivales que no apostaron
tratados como uniformes**. La §2 mide (a) por ejecución;
la §3 elige entre las vías declaradas con esos números.

## 2. Sonda ESS — el acantilado, medido (2026-12-21)

Script `benchmarks/sonda_ess_sb_range_2026-12-21.py`; datos
en `benchmarks/sonda_ess_sb_range_2026-12-21.json`. Nivel
simulador, la misma llamada que hace `decide` en la ruta
sb_range (`simulate_equity` con `_bettor_weight_fn(α, A,
bet_mult=β, bet_ratio=r)`, α=1, β=1, γ=0), con la equity
uniforme leída de `players[0]` de la MISMA llamada (mismos
rollouts). Rejilla: 3 spots de los tests de la familia
(turn par alto; river dos pares; river color medio) ×
A ∈ {1..6} × r ∈ {0.11, 0.33, 0.5, 1.0, 2.0} × 120 semillas
por celda, **60 sims** (las del banco): 10,800 llamadas.

**Fracción de semillas en que la guarda ESS ≥ 8 DESCARTA la
condicionada, por banda del exponente e = α·A·(1 + β·r):**

| banda de e | n | descarta |
|---|---|---|
| < 2 | 1,080 | **0.0 %** |
| 2–4 | 2,520 | **0.0 %** |
| 4–6 | 1,800 | **0.0 %** |
| 6–9 | 2,880 | **2.1 %** |
| ≥ 9 | 2,520 | **33.7 %** |
| **global de la rejilla** | 10,800 | **8.4 %** |

En la esquina (turn par alto, A=5–6, r=2.0, e=15–18) el
descarte llega al **83 %** de las semillas: en 5 de cada 6
veces que el apostador llega con la línea más agresiva y la
apuesta más grande, el cerebro tira la equity condicionada
y juzga la continuación con la uniforme.

**La corrección descartada es la mayor del mapa y de un
solo signo.** En las celdas con descarte, la diferencia
media (ponderada − uniforme) de los casos descartados va
de **−0.36 a −0.59** (p. ej. river dos pares, A=4, r=2:
−0.562; turn par alto, A=6, r=2: −0.453), del mismo orden
que en los casos que sí aplican de la misma celda. Es
decir: el acantilado no tira ruido simétrico — tira
sistemáticamente la lectura que dice «su rango es mucho
más fuerte que el uniforme», justo en los spots donde el
héroe está decidiendo si paga, y lo deja pagando con la
equity optimista. Y el ESS descartado **no es polvo**:
mediana 5.2–7.8 según la celda, con el percentil 25 en
4.2–7.8 — la masa del descarte vive pegada al umbral, no
en ESS ≈ 1. Una rampa λ = ESS/8 recuperaría ahí pesos de
0.5–0.99, no migajas.

**Declarado (alcance honesto de la sonda):** la rejilla
pesa (A, r) uniforme; la distribución real de (A, r) en
los spots de call final no está en los sidecars (guardan
`to_call` y bote, no el conteo del apostador), así que el
8.4 % global NO es la tasa en juego — es el mapa por
exponente. Lo que el mapa sí prueba: el descarte es cero
fuera de la zona extrema y masivo dentro de ella, y la
zona extrema (A alto y/o r grande) es por construcción la
de las líneas que más pierden en el diagnóstico (las
bandas ≥25 bb de river y turn suman −13,877 bb con firma;
un call final de river contra un apostador que apostó
flop, turn y river trae A ≥ 3 antes de contar resubidas).
La candidata NO explica la fuga de la banda barata con
exponente bajo (river <10 bb, −1,768, z −3.40: ahí la
guarda casi nunca descarta y el estimador ya manda entero)
— ese residuo queda declarado para vías futuras, no se le
carga a este banco.

## 3. Elección de la candidata — y descarte de las demás vías declaradas

**(i) Suavizar el precipicio ESS — ELEGIDA.** Es la única
vía con medición directa nueva (§2): el mecanismo de
descarte está localizado (e ≥ 9), su dirección es la de la
fuga (la uniforme optimista sustituye a la condicionada
pesimista) y su tamaño es grande (corrección media
descartada ≈ −0.45 de equity). Además es la alternativa
nº 2 que el diseño de B7 dejó declarada con su fórmula
exacta (mezcla continua con min(1, ESS/8)). Cambia solo la
guarda, dentro del disparo existente: sin plomería nueva.

**(ii) Condicionar a los rivales que no apostaron —
descartada por ahora.** El diseño de B7 ya declaró que
exige plomería nueva y una verosimilitud de línea PASIVA
(no de agresión): rompe el requisito de alcance mínimo de
esta familia de bancos (la perilla vive dentro del disparo
existente) y no hay medición que la aisle — la pérdida por
call es la misma en individual (−18.2 bb/call) que en
equipo (−16.5), sin señal de que el multiway sea el
multiplicador. Queda como vía mayor, no como este banco.

**(iii) Fuerza con proyectos (estimador v2) — descartada
por signo.** Declarado desde B5/B7: los proyectos del
apostador son manos que el héroe va ganando, así que la v2
empujaría los calls de TURN hacia ARRIBA, el signo
contrario a la fuga; y en river — la calle mayor de la
fuga (−11,997, z −5.81) — no hay proyectos que puntuar.

**(iv) α = 0.5 contra sobreconcentración — descartada por
la evidencia pareada.** α = 1.0 firmó en B5 con z +7.08
(equipo) contra α = 0; no existe medición de α = 0.5
contra α = 1.0 y diluir α atenuaría la corrección TAMBIÉN
donde el ESS es sano y la corrección ya probó recuperar
neto (la sonda: el gap ponderada−uniforme crece con el
exponente, −0.07 a e≈1 hasta −0.54 a e≈12). Ataca el mismo
acantilado de forma indirecta y con daño colateral sobre
lo firmado; el suavizado (i) ataca solo la zona de
descarte y deja intacto todo lo demás.

## 4. La candidata: `Policy.sb_range_ess_blend`

Perilla nueva en `Policy` (`brain.py`), default **0.0 =
identidad bit a bit** con la configuración de producción
(con δ=0 la rama de mezcla no existe y la guarda es la
binaria de §13; con α=0 no corre nada).

- **Disparo:** el mismo de `sb_range_alpha` (board
  sencillo, turn/river, `to_call > 0`, conteo del apostador
  plomeado ≥ 1, no «solos»). δ solo actúa dentro de ese
  disparo, y solo en su guarda.
- **Mecanismo:** si ESS ≥ 8, nada cambia (la ponderada
  manda entera). Si **0 < ESS < 8** y δ > 0, la equity que
  sostiene la continuación pasa a ser
  **uniforme + δ·(ESS/8)·(ponderada − uniforme)**, con la
  uniforme y la ponderada de la MISMA llamada al simulador
  (mismos rollouts: `players[0].equity` y
  `range_weighted[0].equity` de `sb_range_result`) y el
  mismo descuento por rango encima, como hoy. El peso
  efectivo queda expuesto (`sb_range_ess_weight`).
- **δ del brazo ON = 1.0**, declarado ANTES del piloto: la
  rampa completa min(1, ESS/8) — la forma declarada en el
  diseño de B7. Con la masa del descarte en ESS 5–8
  (§2), δ=1 recupera pesos 0.6–1.0 donde la corrección es
  mayor; un δ menor mediría la misma idea diluida. Si
  δ=1 firmara en contra por fiarse de estimaciones con
  ESS bajo, la iteración natural es δ=0.5 (§6).
- **Qué no toca:** preflop (congelado), flop, doble board
  (la ruta §13 tiene su propia guarda ESS y NO se toca: el
  alcance es la ruta de board sencillo), la verosimilitud
  (α, β, γ intactos), puertas de raise/apuesta y de
  equipo, tamaños propios.
- **Exposición:** la explicación trae `sb_range_ess_blend`
  (el δ de la Policy) y `sb_range_ess_weight` (1.0 si la
  ponderada entró entera; λ si entró atenuada; None si no
  aplicó), y la narración anota el ESS y el peso cuando la
  mezcla actuó.
- **Limitaciones declaradas:** (1) la mezcla no crea
  información: si la ponderada con ESS 5–7 fuera ruido
  puro, δ solo acercaría ruido atenuado — eso lo juzga el
  banco, no la sonda; (2) la candidata no ataca la fuga de
  exponente bajo (§2, declarado); (3) el brazo OFF de este
  banco SÍ es el estado de producción (α=1.0 y β=1.0
  adoptados, γ=0.0, δ=0.0), a diferencia de B6/B7: el
  banco mide el incremento del suavizado sobre producción,
  sin intermediarios.

**Pruebas** (`tests/test_sb_range_ess_blend.py`, 7/7;
familia sb_range completa 30/30; suite completa del
proyecto 1007 passed + 39 subtests; humos 13/13): default
0.0 en Policy,
perfiles vivos y las tres marchas (con α/β verificadas en
su alcance adoptado y γ en 0.0); identidad con δ=0 contra
producción (acción, monto, equity condicionada, ESS y peso
idénticos en turn, river, flop, preflop, doble board, el
spot de color medio y el spot del acantilado); sin α, δ no
corre; mezcla exacta bajo el umbral (la condicionada
reproduce bit a bit uniforme + (ESS/8)·(ponderada −
uniforme) recomputados por llamada directa al simulador);
comportamiento en turn a 60 sims (spot del acantilado,
semilla 1: ESS 6.33 — con δ=0 no aplica y el héroe PAGA
con la uniforme 0.525; con δ=1 la ponderada 0.008 entra
con peso 0.791, condicionada 0.116, FOLD); sobre el umbral
el peso es 1.0 y nada cambia; flop no aplica.

## 5. Piloto pareado (funcionamiento — Δ declarado RUIDO)

`benchmarks/piloto_sb_range_ess_2026-12-21.py`; datos en
`benchmarks/sb_range_ess_piloto_2026-12-21.json` y
`benchmarks/piloto_rango_ess_runs/`. Trío BAS×3 y C2_BASE
solo contra Cash / Raise_Pot_Cash / NIT, 240 manos por
bloque y brazo, 60 sims, series piloto 6,945,000 (equipo)
y 6,955,000 (individual). Brazos PIL-OFF (α=1.0, β=1.0,
γ=0.0, δ=0.0) vs PIL-ON (α=1.0, β=1.0, γ=0.0, δ=1.0).
Resultados en §7.

## 6. Banco completo — PREPARADO, NO LANZADO

**Banco B8-EQUITY-RANGO-ESS-SB.** Manifiesto:
`benchmarks/equipo_rango_ess_jobs.json`. Conductor
idempotente: `benchmarks/drive_rango_ess.py` (espejo del
de B7 con bitácoras propias). Lanzamiento:
`benchmarks/equipo_rango_ess_runs/LANZAMIENTO.md`.
Veredicto: `docs/banco_equity_rango_ess_resultado.md`.

- **Series verificadas libres en disco el 2026-12-21:**
  equipo **6,940,000**, individual **6,950,000** (usadas:
  6,920,000/6,930,000 de B7 y sus pilotos 6,925,000/
  6,935,000; sin archivos ni referencias con las series
  nuevas — grep de `694*`/`695*` en benchmarks: vacío).
  Semilla = serie + índice_perfil×100 + bloque, la misma
  en ambos brazos (cartas pareadas, arnés A-186).
- **Brazos:** B8-OFF = producción exacta (`sb_range_alpha
  1.0`, `sb_range_bet_mult 1.0`, `sb_range_fine_blend
  0.0`, `sb_range_ess_blend 0.0`); B8-ON = la misma +
  `sb_range_ess_blend 1.0`. Δ pareado ON − OFF aísla el
  suavizado del acantilado.
- **Equipo:** tríos solo-C2 46/52/55/50/53 × 8 perfiles
  PPL originales × 960 manos = 40 unidades/brazo, 80
  totales.
- **Individual:** las 3 marchas solas × 8 perfiles × 2
  bloques × 960 manos = 48 unidades/brazo, 96 totales.
- **Total: 176 unidades** (expansión del conductor
  verificada por ejecución antes de preparar: EQ 40+40,
  IND 48+48).
- **Agregación:** las de B5–B7 (`aggregate_equipo_bancos.py`
  y `aggregate_rango_individual.py`) con fases B8-OFF/
  B8-ON; comandos exactos en el LANZAMIENTO.
- **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100, pooled y por
  trío/modelo. La evidencia es el Δ pareado de ESTA serie;
  ningún neto absoluto se compara contra bancos previos
  (lección de la reconciliación B6↔B7).
- **Adopción:** si firma, la adopción de δ la decide
  Chessai con verificación 2–3 veces bajo la delegación
  del Ingeniero del 2026-12-20 17:57; despliegue y GitHub
  siguen siendo palabra del Ingeniero. Con este documento
  no se adopta nada: δ queda en 0.0 en producción.

### Si el mecanismo firmara en contra (alternativas cercanas, declaradas)

1. **δ menor (0.5):** si la rampa completa se fía de más
   de las estimaciones con ESS 4–8 (rompe calls
   defendibles en la zona extrema), la iteración natural
   es δ=0.5 con el mismo banco.
2. **Tope adaptativo del exponente:** en vez de mezclar a
   la salida, comprimir el exponente cuando el ESS
   estimado cae (e' = e·min(1, ESS/8) en una segunda
   pasada) — ataca la causa (concentración) en vez del
   síntoma (descarte), pero exige recalcular pesos y es
   otra perilla y otro banco.
3. Lo que NO sigue: condicionar a los no-apostadores como
   parche rápido (plomería nueva, §3) ni α=0.5 (descartada
   en §3 con la evidencia pareada de B5).

## 7. Resultados del piloto (cerrado 2026-12-21)

12/12 bloques (trío BAS×3 y C2_BASE solo × Cash /
Raise_Pot_Cash / NIT × 2 brazos, 240 manos, 60 sims).
Datos: `benchmarks/sb_range_ess_piloto_2026-12-21.json`.

| corte | perfil | PIL-OFF (bb) | PIL-ON (bb) | Δ (bb) | cambios última decisión |
|---|---|---|---|---|---|
| trío 46 | Cash | −551.51 | −551.51 | 0.00 | — |
| trío 46 | Raise_Pot_Cash | −79.58 | −11.83 | +67.75 | CALL→FOLD ×1 |
| trío 46 | NIT | −74.76 | −74.76 | 0.00 | — |
| solo BAS | Cash | −362.97 | −362.97 | 0.00 | — |
| solo BAS | Raise_Pot_Cash | −722.50 | −722.50 | 0.00 | — |
| solo BAS | NIT | +7.25 | +7.25 | 0.00 | — |

Δ total +67.75 bb / 1,440 manos: **RUIDO declarado**, sin
lectura. La lectura de funcionamiento es la esperada por
la sonda: en 240 manos por bloque casi ningún spot cae en
la zona de descarte (e ≥ 9) con la decisión pegada al
umbral, y el único cambio del piloto aparece exactamente
donde la sonda dice que vive el mecanismo — contra el
perfil que apuesta grande (Raise_Pot_Cash) y en la
dirección del mecanismo (un CALL→FOLD en equipo). La
conversión exacta por spot está probada a 60 sims en los
tests (spot del acantilado: uniforme 0.525 → condicionada
mezclada 0.116, CALL→FOLD, con la mezcla reproducida bit a
bit contra el simulador). El banco de 176 unidades es la
medición, no el piloto.
