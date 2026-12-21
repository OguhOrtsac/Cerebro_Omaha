# Re-medición A-186 — resultados por banco

Árbol único: `cerebro-paquete2` (arnés de semillas puras A-186).
Autorización expresa del Ingeniero Hugo Ortsac frente al aviso de
riesgo: 2026-12-12 23:57 CST. Diseños declarados en
`remedicion_a186_plan.md` (bancos 1–2) y
`remedicion_a186_plan_bancos3a6.md` (bancos 3–6, con la adenda del
banco 6 de `remedicion_mataases_prep.md`). Vara: z ≥ +1.5 y
|Δ| ≥ 2 bb/100 (torneo: 2 puntos de ROI). **Nada se adopta, enciende
ni despliega con estos resultados: la adopción espera la palabra del
Ingeniero.**

## Banco 1 — F2: descuento de equity por compromiso de stack (Hold'em)

Diseño: m012 contra m012 + `stack_commit_equity_discount` 0.20,
campo tighttom/Grinder/wildbill/timidtom/modernmikecash, 16 bloques
× 960 por brazo, serie 2,600,000, 60 sims. 32/32 bloques en disco
(`benchmarks/remedicion_a186/f2/`), agregación pareada mano a mano
con `aggregate_holdem_lab.py --pair f2base f2desc`.

| Brazo | Nivel (bb/100) |
|---|---|
| m012 (base) | −45.79 ± 14.33 |
| m012 + descuento 0.20 | +6.58 ± 10.75 |
| **Δ pareado** | **+52.37 ± 9.34, z +5.61** (n = 15,360) |

Por posición: BB +109.63 (z +3.51), SB +94.36 (z +3.21), CO +78.21
(z +3.19), BTN +44.06 (z +2.22), MP −11.60 (z −0.71), UTG −0.42
(z −0.07). El cubo de showdown del héroe mejora de −809.10 a
−439.18 bb/100.

**Veredicto: FIRMA** contra la vara (z +5.61 ≥ +1.5, |Δ| ≥ 2), sin
extensión (no hizo falta). Comparación honesta con el original bajo
salvedad: Δ +67.66 ± 9.81, z +6.90 — la re-medición confirma la
firma con un efecto algo menor (−15.3 bb/100 de Δ) y niveles
distintos (base −61.59 → −45.79; corrección +6.08 → +6.58).

**Decisión que queda al Ingeniero:** encender
`stack_commit_equity_discount = 0.20` en el perfil vivo de Hold'em
(sigue en 0.0; nada se tocó).

## Banco 2 — Shapeshifter v.17 contra nuestro cerebro Hold'em

Diseño original: 32 bloques × 960 por brazo, serie 2,400,000, 60
sims, campo del laboratorio. 96/96 bloques en disco
(`benchmarks/remedicion_a186/shapeshifter/`): brazo principal
shapeshifter (PPL) contra m012, más el brazo informativo declarado
m012 + F2 0.20 en las mismas semillas.

| Brazo | Nivel (bb/100) |
|---|---|
| shapeshifter v.17 | +4.60 ± 5.36 |
| m012 (nuestro) | −23.30 ± 10.02 |
| m012 + F2 0.20 (informativo) | +14.66 ± 7.37 |

- **Principal: Δ (ss − m012) = +27.91 ± 10.19, z +2.74** (n =
  30,720). **FIRMA**: Shapeshifter le gana a nuestro cerebro con el
  diseño original. Por posición: SB +84.88 (z +2.82), CO +32.60,
  BB +30.56, MP +18.82, UTG +12.86, BTN −12.29.
- Informativo: Δ (ss − m012+F2) = −10.06 ± 7.90, z −1.27: nuestro
  cerebro con el descuento F2 queda numéricamente por encima de
  Shapeshifter (+14.66 contra +4.60), pero el pareado **no firma**
  en ninguna dirección. En esta misma serie, m012+F2 − m012 =
  +37.96 ± 6.72 (z +5.65), consistente con el banco 1.

Comparación honesta con el original bajo salvedad: Δ +51.56 ±
10.34, z +4.99 (ss +6.75, m012 −44.81). La firma se confirma con un
efecto casi a la mitad: la cascada vieja inflaba sobre todo el
nivel de pérdida de nuestro cerebro (−44.81 → −23.30); el nivel de
Shapeshifter apenas se movió (+6.75 → +4.60).

**Decisión que queda al Ingeniero:** adoptar Shapeshifter v.17
como base/default de Hold'em — con el matiz medido de que nuestro
cerebro + F2 (si él enciende el descuento del banco 1) queda
numéricamente arriba sin firma pareada. Nada se adoptó.

## Banco 3 — Freno de resubida Omaha SUELTO (ESP/LAX/DUR)

Diseño original B/B2 replicado: brazos sobre marcha C2_SUELTO,
8 perfiles, bloques 0–11 × 480, serie 2,100,000, 60 sims. 384/384
unidades, 0 fallos (`benchmarks/remedicion_a186/freno/`, resumen
`freno_resumen.json`). El conductor murió dos veces por reemplazo
de VM y se relanzó idempotente sin repetir bloques.

| Brazo | Nivel (bb/100) | Δ pareado vs base | z |
|---|---|---|---|
| FRN-SUELTO (base) | −59.07 ± 13.23 | — | — |
| ESP | −44.94 ± 11.21 | **+14.13 ± 7.08** | **+1.99** |
| LAX | −45.19 ± 11.21 | **+13.88 ± 7.08** | **+1.96** |
| DUR | −44.65 ± 11.19 | **+14.42 ± 7.12** | **+2.03** |

**Veredicto: las tres configuraciones FIRMAN** en cribado
(z ≥ +1.5 y |Δ| ≥ 2). Entre ellas no se separan (Δ dentro de
±0.6): no hay ganadora; ESP es la configuración de defaults.
Spot: D6 folds 5.5% → ~90% en los tres brazos; river D6 folds
2 → 170. CALL final: −64.0 bb/100 base → −26.1 / −26.4 / −26.0.
Por perfil, el freno gana fuerte contra perfiles pasivos
(VPIP +78.85 z +6.93, NIT +74.99, Raise_Pot_VPIP +69.88, MTT-SNG
+54.89, SAT +50.40) y pierde contra los agresivos (FastFred
−108.01 z −3.56, Raise_Pot_Cash −88.62, Cash −19.33 sin firma).

Comparación honesta con el original bajo salvedad: el veredicto
**se invierte**. Original: ESP Δ −9.75 (z −0.93), LAX −7.82
(z −0.74), DUR −6.39 (z −0.58) — «el neto no mejora». Re-medido:
Δ ≈ +14 en las tres, con EE pareado menor (±7.1 contra ±10.5).
La cascada de semillas vieja no solo inflaba el error: cambiaba
el signo del efecto medido en este campo.

**Decisión que queda al Ingeniero:** encender el freno de
resubida en SUELTO (y con qué configuración; ESP es la natural
por ser la de defaults). Sigue apagado; nada se tocó.

## Banco 4 — Freno de torneo Hold'em (SNG)

Diseño original replicado: 12 bloques pareados × 20 SNG (480 SNG),
serie 2,700,000, 60 sims, perfiles PPL de torneo, EE por bloque
(`benchmarks/remedicion_a186/torneo/`, resumen `torneo_resumen.json`).

| Brazo | ROI medio | ITM | Victorias | Busts |
|---|---|---|---|---|
| Freno apagado | 0.6875 | 114 | 92 | 126 |
| Freno encendido | 0.3362 | 91 | 72 | 149 |

**Δ pareado = −35.12 ± 9.57 puntos de ROI, z −3.67** (12 bloques).

**Veredicto: NO firma a favor — firma EN CONTRA.** El freno daña
el ROI de forma significativa en este formato: foldea el 99.0% de
los spots resubidos postflop (contra 33.6% apagado) y el costo en
ITM/victorias supera la mejora del agujero (CALL final −75,798 →
−51,973 fichas). Sin extensión (no estaba declarada; el resultado
además es concluyente en contra).

Comparación honesta con el original bajo salvedad: Δ +11.5
puntos, z +1.094, ROI apagado 0.3775. La re-medición invierte el
signo y el nivel base sube mucho (0.3775 → 0.6875): en formato
persistente la cascada vieja contaminaba ambos brazos.

**Decisión que queda al Ingeniero:** ninguna acción sugerida por
este banco: el freno de torneo queda apagado y el dato nuevo
apunta a no encenderlo. (La decisión formal sigue siendo suya.)

## Banco 5a — Ciega chica Omaha (`preflop_sb_cheap_complete`)

Perilla portada a paquete2 solo para medir (apagada por defecto;
verificación por ejecución y batería 13 tests en verde antes de
correr). Diseño F1 replicado: C2_BASE, 8 perfiles, bloques 0–11 ×
480, serie 2,700,000, 60 sims. 192/192 unidades, 0 fallos
(`benchmarks/remedicion_a186/fuga/`). El conductor murió una vez
por reemplazo de VM y se relanzó idempotente.

| Corte | Δ pareado (bb/100) | z |
|---|---|---|
| SB (primario) | **−15.09 ± 5.33** | **−2.83** |
| Total (guarda) | −2.51 ± 0.89 | −2.83 |

**Veredicto: NO — firma EN CONTRA en ambos cortes.** La vara
propia del banco dice: si el total firma en contra (z ≤ −1.5) el
veredicto es NO aunque la SB firmara; aquí además la SB misma
firma en contra. Completar barato desde la ciega chica pierde
dinero medido con el arnés limpio. Neto SB: −8,031.97 → −9,190.53
bb; neto total: −26,328.53 → −27,487.09 bb.

Comparación honesta con el original bajo salvedad: SB Δ +5.43 ±
16.78 (z +0.32, sin firma) y total z +0.75. La re-medición
invierte el signo con EE tres veces menor: el «no firma» original
escondía un daño real.

**Decisión que queda al Ingeniero:** ninguna acción sugerida: la
perilla sigue fuera del paquete y apagada; el dato nuevo apoya
mantenerla así. (La decisión formal sigue siendo suya.)

## Banco 5b — Margen postflop BTN PLO5 (±0.03)

Cribado original replicado: BASE / BTNP03 / BTNM03 (el dict
conserva SB/BB +0.03; solo cambia BTN), 4 perfiles, bloques 0–3 ×
480, serie 1,261,000, 60 sims. 48/48 unidades, 0 fallos
(`benchmarks/remedicion_a186/btn/`). Corte primario declarado:
manos BTN; el total es la guarda.

| Brazo | Δ BTN (bb/100) | z BTN | Δ total | z total | Manos distintas |
|---|---|---|---|---|---|
| BTNP03 | **+17.4 ± 10.3** | **+1.70** | +2.9 ± 1.7 | +1.70 | 5 / 7,680 |
| BTNM03 | **−36.5 ± 14.8** | **−2.46** | −6.1 ± 2.5 | −2.46 | 20 / 7,680 |

**Veredicto: BTNP03 FIRMA en cribado** (corte primario z +1.70 ≥
+1.5, |Δ| ≥ 2, guarda en positivo) **y BTNM03 firma en contra**:
el cuadro es coherente (subir el margen BTN ayuda, bajarlo daña).
Advertencia honesta obligada: el efecto de BTNP03 descansa en
solo **5 manos pivotales** de 7,680 — firma de cribado frágil; el
paso natural sería validación fresca antes de cualquier adopción,
y eso lo decide el Ingeniero.

Comparación honesta con el cribado original bajo salvedad:
BTNP03 BTN Δ −15.9 (z −0.64) y BTNM03 −3.2 (z −0.16): ninguna
dirección firmaba y el signo de BTNP03 era el contrario.

**Decisión que queda al Ingeniero:** si BTNP03 pasa a validación
fresca o se descarta por base pivotal delgada. Nada se adoptó.

## Banco 6 — Mata Ases (alcance corregido por la preparación)

Diseño completo de `remedicion_mataases_prep.md`: 624 bloques /
124,800 manos (A1 cribado v3 997000 + validación fresca 988000,
A2 libro 974000 y libro+volteo 973000, B1 candidata E 976000,
B2 Fase 2 984000, B3 Fase 3 966000 sin pareja4, B4 Fase 4 960000,
B5 Fase 5 955000/955100), más 24 bloques CTRL de la Fase 5 que el
conteo de la preparación omitía (sin el control compartido no
existe Δ pareada en ese banco; corrección declarada aquí). Total
en disco: 648 bloques, conservación=True en todos. Unidades:
fichas por 100 manos por asiento (la vara del programa es la
misma: z ≥ +1.5 y |Δ| ≥ 2/100; adopción exige además fresca
z ≥ +1.5 y pooled z ≥ +2). La guarda `_BASE_V3` se verificó en
paquete2 antes de A1 (cuatro interruptores en False).

Incidentes de corrida, declarados: (1) el brazo fase5 S60C de
trío NO pertenece a la serie cribado (solo corre «solo»): se
corrió con su invocación correcta, `--series validacion
--config trio` (serie 955100), 12/12 bloques; (2) el conductor
de la Fase 2 vivía en /tmp y un reemplazo de VM lo borró tras
M000: se recreó bajo el árbol del proyecto
(`benchmarks/remedicion_a186/drive_fase2.sh`) y se corrió solo
lo faltante — conteo final verificado en disco: 72/72; (3) la
perilla `cond_call_margin` de la Fase 2 no existía en la
`MataasesPolicyV3` de paquete2: se portaron sus tres cortes
desde plo6-engine (default 0.0 = identidad; verificado por diff
y por la batería de tests antes de correr B2).

### A1 — Conjunto ABC (adopción vigente bajo salvedad)

Cribado (997000), Δ contra control por asiento: solo — A
+5,709.2 ± 2,716.6 (z +2.10, firma), B +17,336.1 ± 4,951.7
(z +3.50, firma), C +204.0 (z +0.57, no), D +202.9 (z +1.00, no),
ABC +25,465.6 ± 6,108.1 (z +4.17, firma); trío — ABC +62,060.5
± 11,785.9 (z +5.27, firma). ABCD − ABC solo: −668.6 (z −0.73,
la puerta D no aporta aquí tampoco).
Validación fresca (988000): solo Δ +17,520.5 ± 4,663.2
(z +3.76); trío Δ +73,203.2 ± 9,010.1 (z +8.12). Pooled
(cribado + fresca, 24 bloques): solo z +5.59; trío z +9.21.

**Veredicto: la vara de adopción se cumple de nuevo en ambas
configuraciones** (fresca ≥ +1.5 y pooled ≥ +2). Comparación
honesta con el expediente original bajo salvedad (fresca solo
z +2.28 / pooled +4.76; trío +7.81 / +13.10): el veredicto se
confirma; la fresca de solo sale más fuerte (+3.76) y el pooled
de trío algo menor (+9.21). **Decisión del Ingeniero:** mantener
el conjunto ABC como adoptado (ya lo estaba; la re-medición
retira la salvedad sobre su evidencia).

### A2 — Libro de cartas vistas (§14/§15)

Libro contra ABC: solo Δ +4,866.9 ± 3,236.1 (**z +1.50, firma
justo en la vara**); trío Δ +923.5 ± 2,462.3 (z +0.38, sin
firma y sin daño). Con volteo (libro+volteo contra volteo):
solo z −0.53; trío z −1.20 — sin firma en ninguna dirección.
Originales: §14 solo z +1.51, trío −0.59; §15 sin daño.
**Veredicto: la retención del libro se confirma** (firma en
solo replicada casi al decimal, +1.50 contra +1.51; trío sin
daño firmado). Decisión del Ingeniero: ninguna acción nueva;
el libro sigue como está.

### B1 — Candidata E (puerta contra roca)

Solo: Δ +0.0 exacto (la puerta no se diferencia). Trío:
Δ −720.0 ± 1,009.1 (z −0.71). **Veredicto: NO firma** — igual
que el original (trío z +1.00, solo 0.0). E sigue fuera.

### B2 — Fase 2: margen adicional de la puerta A

`cond_call_margin` 0.04 / 0.08 contra 0.0. Solo: Δ +0.0 exacto
en ambos márgenes (ninguna decisión cambió). Trío: M004
+425.7 ± 383.4 (z +1.11); M008 +522.3 ± 807.2 (z +0.65).
**Veredicto: NO firma** en ninguna configuración — igual que
el original. El margen A+ sigue sin adoptarse.

### B3 — Fase 3: puerta D (draw)

ABCD − ABC: solo4 Δ +176.2 ± 176.2 (z +1.00); solo3 Δ +80.6 ±
339.4 (z +0.24). **Veredicto: NO firma** — igual que el
original (y consistente con el ABCD−ABC de A1, z −0.73). La
puerta D sigue fuera del conjunto.

### B4 — Fase 4: voto de reparto y `split_margin_fraction`

VCAND − V0 = **+0.0 exacto en los 48 bloques pareados** (las
cuatro configuraciones): votos totales 66/66/299/456 por
configuración en V0 y VCAND, y **0 votos pivotales del héroe
en 28,800 manos** (el original contó 1 en 9,600). Declaración
pedida: el único brazo que toca `split_margin_fraction` es
VCAND (+0.20), **con el signo tal como está implementado, sin
corregir** (la corrección sigue pendiente de su decisión);
el preset EQUILIBRADO (0.0) es inmune. Divergencia declarada:
el adaptador v3 de paquete2 no trae el override `wants_split`
con política v3 que sí existe en plo6-engine; con cero votos
pivotales medidos, esa divergencia no puede cambiar este
resultado (el margen solo actúa cuando el voto del héroe es
pivotal), pero portar el override es decisión suya de código,
no se hizo aquí. **Veredicto: el voto vale 0 medido de nuevo;
nada que adoptar.**

### B5 — Fase 5: tamaños y presupuesto de sims

Contra el control compartido CTRL (cribado solo): F033
Δ −5,366.7 ± 1,910.5 (**z −2.81, firma EN CONTRA**); DOCT
Δ −5,764.2 ± 2,338.7 (**z −2.46, firma EN CONTRA**); S60
Δ +2,841.6 ± 2,679.1 (z +1.06, no firma); S60C Δ +4,688.5 ±
2,903.0 (z +1.62, firma de cribado). Validación (trío, serie
955100): S60C Δ −10,387.8 ± 7,731.4 (z −1.34) — **la fresca no
confirma: la vara de adopción de S60C NO se cumple**.
Original: ningún brazo firmó. **Veredicto: tamaños nuevos
dañan firmado; más sims no se adoptan (S60C se queda en
cribado sin confirmar).**

### Fuera de alcance (declarado por la preparación, no corrido)

§13 volteo (sin Δ de adopción), V0−REPARTO como Δ (es el mundo
base), pareja4 de la Fase 3 (excluida del diseño original de
48), Fase 1 (descriptiva), §16/E2 (la candidata E vigente es
la de B1), auditoría del estimador, bancos descriptivos y de
calibración, estudio v2, G3/G8 (fuera de la cola por su
palabra).

**Decisión que queda al Ingeniero (banco 6 completo):** ABC y
el libro quedan confirmados con evidencia limpia; E, el margen
A+, la puerta D, el voto y los tamaños/sims nuevos quedan
fuera con evidencia limpia. Nada se adoptó ni se encendió en
esta corrida: los estados ya adoptados (ABC + libro) no se
tocaron.

---

## Cierre de la re-medición A-186

Los seis bancos corrieron completos contra el arnés corregido.
Firmas confirmadas: F2 (banco 1), Shapeshifter sobre nuestro
cerebro (banco 2, con el matiz del brazo informativo), freno
Omaha SUELTO en sus tres configuraciones (banco 3, veredicto
invertido respecto al original), ABC y libro de Mata Ases
(banco 6). Firmas en contra: freno de torneo Hold'em (banco
4), ciega chica (banco 5a), BTNM03 y tamaños de la Fase 5
(banco 6). BTNP03 firma en cribado con base pivotal delgada
(5 manos) y espera su palabra para validación fresca. **Nada
se adoptó, encendió ni desplegó con estos resultados.**
