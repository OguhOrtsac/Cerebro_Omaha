# Corrección del cerebro común — equity por rango escalada por el tamaño de la apuesta (board sencillo)

**Fecha:** 2026-12-19. **Árbol:** `cerebro-paquete2`, rama
`paquete-mejoras-2026-12-08`. **Estado:** diagnóstico minado,
candidata implementada y piloteada; perilla en OFF (0.0);
banco completo PREPARADO, NO lanzado; nada adoptado, nada
desplegado. **`sb_range_alpha` sigue en 0.0 en producción: su
adopción sigue reservada a la palabra del Ingeniero.**

**Punto de partida.** El banco B5-EQUITY-RANGO-SB cerró
176/176 y FIRMÓ FUERTE en ambos cortes (veredicto:
`docs/banco_equity_rango_resultado.md`): equipo Δ +33.08 ±
4.67 bb/100, z +7.08, neto −27.17 → **+5.91**; individual
Δ +21.31 ± 2.77, z +7.68, neto −57.49 → −36.18. Juzgar la
continuación de turn/river contra el rango que apuesta
(α=1.0) es la firma más fuerte del frente solo-C2. La orden
permanente de trabajo continuo (2026-12-18 22:23) manda, al
cerrar un banco, sacar conclusiones y preparar la siguiente
vía: este documento mina el brazo B5-ON para localizar la
fuga que QUEDA con la corrección aplicada y diseña UNA sola
candidata sobre ese diagnóstico.

---

## 1. Diagnóstico post-B5 — la fuga que queda (brazo B5-ON)

Minado de los 88 sidecars `*.autopsy.json` del brazo B5-ON
(40 equipo + 48 individual), con el brazo B5-OFF como
referencia. Script reproducible:
`benchmarks/diagnostico_b5_on_2026-12-19.py`; salida:
`benchmarks/diagnostico_b5_on_2026-12-19.json`. z por corte =
media del neto por fila-mano sobre su error estándar (la
lectura de los diagnósticos previos). Solo cortes que las
filas sostienen.

### Lo que B5 ya curó (para no re-diagnosticarlo)

- Equipo: el showdown pasó de −25,630 bb (OFF) a +3,616
  (ON, z +0.41); la inversión 50+ bb CON showdown, de
  −15,306 (z −1.71) a +8,316 (z +0.95); los calls finales,
  de −61,307 (z −8.81) a −43,070 (z −6.30).
- Individual: showdown de −40,923 (z −7.42) a −20,085
  (z −3.76); calls finales de −18,832 (z −3.75) a −7,000
  (z −1.43).

### La fuga dominante residual: los calls que CIERRAN la acción, caros, en river y turn

**Equipo B5-ON** (115,200 filas-mano; neto total +2,269 bb):

| Corte (decisión final CALL) | n | Neto (bb) | z |
|---|---|---|---|
| River | 909 | **−24,218.95** | **−11.17** |
| Turn | 668 | −12,821.14 | −4.58 |
| Flop | 868 | +277.49 | +0.07 |
| Preflop (frente congelado) | 903 | −6,307.26 | −1.49 |
| **Total calls finales** | **3,348** | **−43,069.86** | **−6.30** |

Por banda de precio del call final (equipo ON): **≥25 bb:
n=2,520, −35,869.76, z −5.90**; 10–25 bb: n=458, −6,845.67,
z −2.82; **<10 bb: n=370, −354.43, z −0.18 (cero)** — el
pago barato NO es fuga, coherente con la doctrina del
Ingeniero. El 99% del neto perdido en calls finales está en
calls con `to_call` ≥ 10 bb (−42,715.43, z −6.52).

Por trío (equipo ON), el call final pierde con firma en los
cinco: MSU×3 n=1,710, −21,003.08, z −4.27 (el mayor monto);
BAS×3 −4,151.89, z −2.82; BAS-SUE-MSU −7,021.28, z −2.49;
SUE×3 −5,010.91, z −2.58; SUE-SUE-MSU −5,882.70, z −2.00.
Por modelo de asiento (equipo ON): C2_SUELTO −12,770.83
(z −2.88), C2_BASE −4,366.98 (z −1.54), C2_MUY_SUELTO
+19,406.47 (z +2.53, gana en su asiento).

**Individual B5-ON** (46,080 filas; neto −16,670.28):

- Call final de **river: n=87, −3,814.19, z −6.80** (media
  −43.8 bb por call: pocos y muy caros). Turn: n=138,
  −2,094.93, z −1.41. Flop y preflop sin firma.
- Terminación en river: n=7,803, −14,200.58, z −2.62 — la
  única calle de terminación negativa con firma en solitario
  (turn +1,714.73, flop +4,578.85).
- Showdown: n=5,550, −20,084.77, z −3.76; inversión 50+ bb
  con showdown: n=1,483, −13,376.99, z −2.52 (en equipo ese
  corte ya quedó en cero: el residuo de inversión alta al
  showdown es un fenómeno de solitario).
- Por marcha, el call final solo firma en C2_MUY_SUELTO
  (n=584, −6,734.03, z −1.92); C2_BASE queda positivo
  (+444.64, z +0.20) y C2_SUELTO sin firma (−710.60).

**Lectura.** Con la equity ya condicionada por el conteo de
agresión del apostador, el sistema sigue pagando de más
exactamente donde el precio es alto y la acción se cierra:
river primero, turn después. Los calls baratos están sanos
y los raises finales ganan con firma en ambos cortes
(equipo +214,940.77, z +38.67). No es un problema de puerta
de margen — ese instrumento ya se midió y no firmó o firmó
en contra (B1 pisos en equipo, river DB, puerta de inversión
alta B3, puertas SNG ×2) — es el estimador: **la v1 pondera
la línea solo por CUÁNTO apostó el rival en acciones, no por
CUÁNTO apuesta ahora**. Una apuesta de 2× el bote y una de
¼ de bote con el mismo conteo A reciben hoy el mismo peso,
y no declaran el mismo rango. Es, palabra por palabra, la
limitación declarada de §13.3 que el diseño de B5 dejó
escrita: «el tamaño de la apuesta actual no entra (solo el
conteo de agresión acumulada)».

## 2. La candidata: `Policy.sb_range_bet_mult`

Perilla nueva en `Policy` (`brain.py`), default **0.0 =
identidad exacta con la v1 de B5** (con β=0 el exponente es
exactamente α·A y no se deriva razón alguna; con α=0 no
corre nada, como hoy).

- **Disparo:** el mismo de `sb_range_alpha` (board sencillo,
  turn/river, `to_call > 0`, conteo del apostador plomeado
  ≥ 1, no «solos»). β solo actúa dentro de ese disparo.
- **Mecanismo:** el exponente del peso de la §13/v1 pasa de
  α·A a **α·A·(1 + β·r)**, con r = apuesta enfrentada /
  bote previo, derivada del estado con la aproximación
  declarada de §16.4 (`range_read.size_bucket_from_state`:
  apuesta = `to_call + hero_committed`; previo =
  `pot − apuesta`; previo ≤ 0 ⇒ r al tope) y **topada a
  2.0** (`_SB_RANGE_BET_RATIO_CAP`: una sobre-apuesta de 2×
  el bote previo ya concentra al máximo declarado; más
  razón solo comería ESS). La §16 de doble board ya trata el
  tamaño de la acción actual como señal de rango (cubetas
  chica/media/grande); aquí entra CONTINUO en el mismo
  estimador de board sencillo, no como tabla nueva ni como
  puerta.
- **β del brazo ON = 1.0**, declarado antes del piloto: con
  r ∈ [0, 2] el factor va de 1.0 (apuesta ínfima: la v1
  intacta) a 3.0 (apuesta ≥ 2× el bote previo: concentración
  triple, el orden de la α=3 de la puerta de spots de §13,
  que convirtió 69% de calls perdedores rompiendo 29.9% de
  defendibles — aquí alcanzada SOLO en el extremo de tamaño,
  no en toda la línea). Es el escalado más suave que lleva
  el extremo caro al régimen fuerte medido en §13 sin tocar
  los spots baratos, que el diagnóstico muestra sanos
  (z −0.18).
- **Qué no toca:** preflop (congelado), flop, doble board
  (§13/§16 mandan), puertas de raise/apuesta, tamaños
  propios, la guarda ESS ≥ 8 (sigue mandando la uniforme si
  el escalado concentra de más: declarado, el ESS baja con
  β y la explicación lo expone).
- **Exposición:** la explicación trae `sb_range_bet_mult` y
  `sb_range_bet_ratio` (None si β=0 o no disparó), y la
  razón narra el tamaño cuando la candidata aplica.
- **Limitaciones declaradas:** (1) r se deriva del estado
  con la aproximación de §16.4 — el bote del estado incluye
  lo comprometido en la calle y la resta es una aproximación
  al bote previo real; (2) el tamaño de las acciones
  agresivas PREVIAS sigue sin entrar (solo su conteo A);
  (3) la fuerza sigue siendo de mano hecha (en river es
  exacta; en turn, los proyectos puntúan bajo — la v2 de
  fuerza con proyectos sigue siendo una vía distinta,
  declarada en el diseño de B5, y NO es esta candidata);
  (4) los demás rivales vivos quedan uniformes, como en la
  v1; (5) el brazo OFF de este banco NO es el estado de
  producción (α=0) sino la configuración exacta que firmó
  en B5 (α=1.0, β=0.0): el banco mide el INCREMENTO del
  tamaño sobre la v1, no la v1 otra vez. Si B6 firma, el
  paquete completo (α=1.0 + β=1.0) sigue sin adoptarse: la
  adopción de ambas perillas es palabra del Ingeniero.

**Pruebas** (`tests/test_sb_range_bet_mult.py`, 7/7; con la
batería de B5, 17/17): default 0.0 en Policy, perfiles vivos
y las tres marchas (y `sb_range_alpha` verificado en 0.0 en
todo el alcance); identidad con β=0 y α=1 (acción, monto,
equity condicionada y ESS idénticos a la v1 en turn, river,
flop, preflop, doble board y el spot de apuesta grande);
sin α, β no corre; comportamiento en turn con apuesta
grande (héroe con 400 comprometidos en la calle enfrenta
300, apuesta total 700 sobre previo 300, r topada 2.0): la
v1 paga (condicionada 0.387 ≥ puerta 0.291) y con β=1 la
condicionada cae a 0.186 → FOLD; apuesta chica (r ≈ 0.11):
misma acción (CALL) y condicionada apenas movida (0.387 →
0.372); flop no aplica; la razón derivada reproduce §16.4 y
topa a 2.0.

## 3. Piloto pareado (funcionamiento — Δ declarado RUIDO)

`benchmarks/piloto_sb_range_tamano_2026-12-19.py`; datos en
`benchmarks/sb_range_tamano_piloto_2026-12-19.json` y
`benchmarks/piloto_rango_tamano_runs/`. Trío BAS×3 y
C2_BASE solo contra Cash / Raise_Pot_Cash / NIT, 240 manos
por bloque y brazo, 60 sims, serie piloto 6,905,000
(individual 6,915,000). Brazos PIL-OFF (α=1.0, β=0.0) vs
PIL-ON (α=1.0, β=1.0). Resultados en §5.

## 4. Banco completo — PREPARADO, NO LANZADO

**Banco B6-EQUITY-RANGO-TAMANO-SB.** Manifiesto:
`benchmarks/equipo_rango_tamano_jobs.json`. Conductor
idempotente: `benchmarks/drive_rango_tamano.py` (espejo del
de B5 con bitácoras propias). Lanzamiento:
`benchmarks/equipo_rango_tamano_runs/LANZAMIENTO.md`.
Veredicto: `docs/banco_equity_rango_tamano_resultado.md`.

- **Series verificadas libres en disco el 2026-12-19:**
  equipo **6,900,000**, individual **6,910,000** (usadas:
  hasta 6,800,000/6,810,000 de B5 y 6,700,000 de B4; sin
  manifiestos ni archivos con las series nuevas — grep de
  `seed690*`/`seed691*` en benchmarks: vacío). Semilla =
  serie + índice_perfil×100 + bloque, la misma en ambos
  brazos (cartas pareadas, arnés A-186).
- **Brazos:** B6-OFF = `sb_range_alpha 1.0` (la v1 exacta
  de B5); B6-ON = `sb_range_alpha 1.0` +
  `sb_range_bet_mult 1.0`. Δ pareado ON − OFF aísla el
  incremento del tamaño.
- **Equipo:** tríos solo-C2 46/52/55/50/53 × 8 perfiles PPL
  originales × 960 manos = 40 unidades/brazo, 80 totales.
- **Individual:** las 3 marchas solas × 8 perfiles × 2
  bloques × 960 manos = 48 unidades/brazo, 96 totales.
- **Total: 176 unidades** (expansión del conductor
  verificada por ejecución: EQ 40+40, IND 48+48).
- **Agregación:** las de B5 (`aggregate_equipo_bancos.py` y
  `aggregate_rango_individual.py`) con fases B6-OFF/B6-ON;
  comandos exactos en el LANZAMIENTO.
- **Vara:** z ≥ +1.5 y |Δ| ≥ 2 bb/100, pooled y por
  trío/modelo.
- **Nada se adopta con el resultado:** α y β quedan en 0.0
  en producción; la adopción es palabra del Ingeniero.

### Si el mecanismo firmara en contra (alternativas cercanas, declaradas)

1. **β menor (0.5):** si el escalado sobre-concentra (el
   ESS caería y la uniforme mandaría en demasiados spots, o
   se romperían calls defendibles en el extremo caro), la
   iteración natural es β=0.5 con el mismo banco.
2. **Razón por cubeta (§16):** sustituir la r continua por
   las cubetas chica/media/grande de §16.4 con factores
   declarados por cubeta — más tosco, pero es la forma en
   que doble board ya consume el tamaño.
3. Lo que NO sigue: un piso de margen sobre calls caros de
   river (medido y no firmado en river DB y B3; el
   diagnóstico muestra el daño dentro del estimador, no en
   el umbral) ni la fuerza con proyectos como sustituto —
   esa v2 ataca el turn, y el residuo mayor está en river,
   donde la fuerza hecha ya es exacta.

## 5. Resultados del piloto (cerrado 2026-12-19)

12/12 bloques (6 equipo + 6 individual), sin fallos. Δ por
bloque (bb, 240 manos/brazo) y cambios de última decisión
por (mano, asiento) entre brazos — conteo declarado como
cota de lectura: tras el primer cambio la trayectoria
diverge, así que una transición inversa aislada
(FOLD→RAISE, 1 caso) es artefacto de esa divergencia, no
una apertura de la palanca:

| Bloque | Δ ON−OFF (bb) | Cambios |
|---|---|---|
| Trío BAS×3 vs Cash | 0.00 | ninguno |
| Trío BAS×3 vs Raise_Pot_Cash | −82.57 | 3 R→F, 2 C→F, 1 X→F, 1 F→R |
| Trío BAS×3 vs NIT | +12.66 | 3 R→F, 1 X→F |
| BAS solo vs Cash | 0.00 | ninguno |
| BAS solo vs Raise_Pot_Cash | +53.62 | 1 X→F |
| BAS solo vs NIT | −43.35 | 1 R→F |
| **Total** | **−59.64 bb / 1,440 manos** | 13 cambios, 12 hacia FOLD |

Lectura honesta:

- La palanca **muerde donde debe**: contra los perfiles que
  apuestan grande (Raise_Pot_Cash, NIT) cambia decisiones y
  casi todas son hacia FOLD — el sentido exacto del
  diagnóstico (calls/subidas marginales ante apuestas
  grandes). Contra Cash los dos bloques salieron idénticos:
  en esas 240 manos no hubo spot donde el escalado cruzara
  una puerta (o el ESS lo absorbió); declarado, no
  escondido.
- El Δ total (−4.1 bb/100) es **RUIDO DECLARADO, no
  evidencia**: a 240 manos por bloque el error típico es
  ±50–100 bb/100 y el signo cambia por perfil. El piloto
  prueba funcionamiento; el veredicto es del banco B6
  completo (176 unidades).
