# Banco de BARRIDA DE UMBRAL de la PUERTA DE SHOWDOWN en doble board

**Fecha:** 2026-12-14. **Origen:** el banco anterior de la puerta
(`docs/banco_puerta_db_showdown_resultado.md`, serie 3,600,000)
firmó EN CONTRA con el multiplicador de piso débil en 1.0:
Δ −17.53 ± 3.26 bb/100, z −5.37. **Orden:** el Ingeniero Hugo
Ortsac, en llamada de voz el 2026-12-14 ~09:43 CST: afinar la
puerta revisando el umbral antes de pensar en cualquier
adopción. Su diagnóstico aceptado: la puerta cuesta demasiado
porque foldea medios botes y proyectos con equity real. Todo en
local; nada adoptado ni encendido.

## Diseño declarado ANTES de correr

### Por qué estos multiplicadores

Con mult 1.0 el piso es la cuota justa completa: la puerta
foldea TODA mano cuyo board débil cae apenas por debajo de la
cuota justa (1/(rivales+1)). En el banco anterior disparó
**1,842 veces** (6.2% de las decisiones del héroe), redujo las
manos mostradas 22%, y aun así el % que cobra nada entre las
mostradas SUBIÓ (45.30% vs 39.59%): la puerta también foldeaba
manos que habrían cobrado la mitad. La hipótesis de la barrida:
el daño está en los disparos «por poco» — boards débiles apenas
bajo la cuota, con equity real de medio bote o de proyecto. Un
multiplicador menor exige que el board débil esté CLARAMENTE
por debajo de la cuota antes de foldear:

- **0.80** — piso = 80% de la cuota justa. Recorte suave: solo
  elimina los disparos más marginales.
- **0.65** — piso = 65% de la cuota justa. Punto medio.
- **0.50** — piso = la mitad de la cuota justa. Solo foldea
  boards débiles prácticamente muertos.

Espaciado uniforme de 0.15 entre brazos para leer la curva
efecto/umbral sin huecos; el brazo BASE de la misma serie es la
referencia pareada de los tres.

### Ampliación: guarda de pago barato en river (orden del Ingeniero, misma llamada ~09:45 CST)

Su punto: en river, con pozo muy grande, a veces solo hay que
pagar pocas fichas (~4–10 ciegas) o el rival apuesta apenas ~1
ciega; ahí el pozo manda — si tenemos algo, aunque sea dos
pares, conviene pagar, porque el costo es mínimo contra el
pozo.

**Revisión de la formulación actual: NO protege esos spots.**
El piso de la puerta es mult × cuota justa, y la cuota justa es
`1/(rivales+1)`: no depende ni del pozo ni de `to_call`. Contra
un rival, el piso con mult 1.0 es 0.50 — la puerta foldea un
river donde pagar cuesta 5 ciegas contra un pozo de 1,000
(cuota de precio real ~0.005) si la equity del board débil es
< 0.50, aunque la equity necesaria para que ese pago sea
correcto por el medio bote es mínima. La cuota justa de la
puerta es una cuota de *reparto entre jugadores*, no de
*precio*; el precio no entra en la fórmula.

**Conteo sobre el banco anterior (formulación mult 1.0, banco
externo, sidecars de `puerta_db_runs`):** de 1,842 disparos de
la puerta, 344 fueron en river; de esos, **204 (59.3%) tenían
`to_call` ≤ 10 ciegas** y 135 (39.2%) ≤ 5 ciegas — es decir,
**el 11.1% de TODOS los folds de la puerta caían en spots de
pago barato en river** por el criterio de ciegas (mediana de
`to_call` en river: 6.7 ciegas). El criterio de fracción del
pozo no se puede contar sobre ese banco: los sidecars guardan
`to_call` pero no el pozo — limitación declarada; en esta
barrida el efecto de la guarda se mide por el Δ pareado del
brazo con guarda, no por conteo retrospectivo.

**Guarda explícita implementada** (knob nuevo, default OFF =
identidad): `db_showdown_gate_cheap_river_guard` (False), con
`db_showdown_gate_cheap_max_bb` (10.0) y
`db_showdown_gate_cheap_max_pot_odds` (0.10). Con la guarda
armada, la puerta NO dispara en river si `to_call` ≤ 10
ciegas O `pot_odds` ≤ 0.10; el bloqueo queda anotado en la
explicación (`fired: False, blocked_by_cheap_river_guard:
True`) y la decisión sigue su curso normal. Solo river (en
turn aún queda una calle por pagar); solo bloquea disparos,
nunca crea folds. Tests: `tests/test_puerta_db_guardia_barata.py`
(6) + puerta (6) + A-186 (6) = **18 passed** — incluido el spot
que prueba el hueco: sin guarda, el river barato foldea; con
guarda, no.

**Brazos añadidos a la barrida por esta ampliación:**
`PDBU-M100` (mult 1.0, sin guarda — replica la formulación
anterior dentro de esta serie) y `PDBU-M100G` (mult 1.0 CON
guarda). El efecto aislado de la guarda es el pareado directo
**M100G − M100** (misma serie, mismo mult; la única diferencia
es la guarda), que el agregador reporta aparte. Total de la
barrida: **6 brazos × 32 bloques = 192 unidades**.

**Limitación declarada — lectura de rival:** la segunda parte
del punto del Ingeniero (si la línea del rival huele a
proyecto que no pegó, una mano modesta puede ganar) NO la
captura el modelo actual: la equity del board débil es Monte
Carlo contra manos aleatorias, sin lectura de línea ni de
textura por rival, y las aproximaciones disponibles (textura
del board con proyecto evidente no completado) no son
implementables con las piezas actuales sin inventar un lector
de rivales nuevo. Queda como nota de limitación, sin brazo
separado: no se inventó ningún lector sin medir.

### Diseño del banco

- Misma pieza, mismo arnés: `Policy.db_showdown_gate` con
  `db_showdown_gate_weak_floor_mult` ∈ {0.5, 0.65, 0.8, 1.0};
  brazos `PDBU-BASE` (puerta apagada), `PDBU-M050`,
  `PDBU-M065`, `PDBU-M080`, `PDBU-M100` (formulación anterior)
  y `PDBU-M100G` (mult 1.0 con la guarda de pago barato en
  river). Configuración A del freno DB: héroe `C2_SUELTO`
  vs 5 copias PPL, 8 perfiles, pareado por cartas con el arnés
  A-186. Limitación heredada declarada: los perfiles PPL
  evalúan solo el board 1 en doble board.
- **Serie fresca 3,900,000** (verificada sin colisión en disco:
  usadas 3,100,000 freno DB; 3,500,000 llamadas delgadas;
  3,600,000/3,650,000 puerta anterior; 3,800,000 continuación
  preflop). Sin espejo interno en esta barrida: el espejo del
  banco anterior no firmó en ninguna dirección (z +0.28) y el
  daño medido vino del campo PPL; el tamaño se concentra en el
  banco externo, que es el que firma.
- Tamaño por brazo: 4 bloques × 480 manos × 8 perfiles =
  **15,360 manos/brazo** (idéntico al banco anterior, para que
  el error pareado sea comparable: EE 3.26 bb/100 allá).
  Total: 192 unidades (6 brazos × 32 bloques).
- Vara de firma, la misma: **z ≥ +1.5 y |Δ| ≥ 2 bb/100** en el
  Δ pareado pooled contra PDBU-BASE.
- Reporte por brazo: Δ total pareado Y corte de showdown
  (mostradas, cobró nada / mitad / scoop, bb/100 sobre
  mostradas) y conteo de disparos de la puerta. La lectura
  clave: si algún umbral baja el % que cobra nada SIN pagar el
  costo de foldear medios botes.
- Conductor idempotente bajo el árbol del proyecto
  (`benchmarks/drive_puerta_db_umbral.py`, trabajos en
  `puerta_db_umbral_jobs.json`, salidas en
  `benchmarks/puerta_db_umbral_runs/`, bitácoras en
  `benchmarks/bench_logs/puerta_db_umbral/`). Agregación:
  `benchmarks/aggregate_puerta_db_umbral.py` →
  `puerta_db_umbral_runs/resumen_umbral.json`.
- **Limitación de CPU declarada:** el banco del freno de doble
  board sigue corriendo en esta máquina (servicio systemd
  `freno-db-vigilancia`, parallel=2, ~194/384 unidades al
  arrancar esta barrida, sobre ~1.5 CPU compartidos). Esta
  barrida corre con **parallel=1** para no ahogarlo; el cierre
  será lento y puede sufrir reemplazos de VM (el conductor
  idempotente retoma sin repetir trabajo).
- Identidad: con la puerta apagada el comportamiento es el de
  la marcha intacta; `tests/test_puerta_db_showdown.py` (6) +
  `tests/test_puerta_db_guardia_barata.py` (6) + regresión
  A-186 (6) = **18 passed** antes de correr la versión
  ampliada. Los valores de mult y la guarda solo existen como
  overrides de brazo; el default de las perillas NO cambia
  (`db_showdown_gate=False`, `db_showdown_gate_weak_floor_mult=1.0`,
  `db_showdown_gate_cheap_river_guard=False`).

## Estado

CERRADO — 2026-12-14 21:51 CST (conductor: «FIN: 192 ok, 0 fallos»;
agregación corrida por la vigilancia el 2026-12-14 22:07 CST →
`benchmarks/puerta_db_umbral_runs/resumen_umbral.json`).

## Veredicto

**NINGÚN umbral firma a favor; todos firman EN CONTRA** (vara z ≥ +1.5 y |Δ| ≥ 2 bb/100, Δ pareado contra PDBU-BASE, 15,360 manos/brazo):

| Brazo | Δ ± EE (bb/100) | z | Disparos |
|---|---|---|---|
| PDBU-M050 | −7.08 ± 2.05 | −3.45 | 969 |
| PDBU-M065 | −10.34 ± 2.58 | −4.00 | 1,360 |
| PDBU-M080 | −20.66 ± 3.81 | −5.43 | 1,682 |
| PDBU-M100 | −23.58 ± 4.11 | −5.73 | 1,995 |
| PDBU-M100G | −22.89 ± 4.11 | −5.57 | 1,845 |

El daño baja al bajar el multiplicador, pero ni siquiera en 0.50 se acerca a cero: la puerta foldea valor en todos los umbrales probados. El % que cobra nada entre las mostradas sube en todos los brazos contra la base (38.71% → 40.33% / 41.29% / 42.80% / 43.73% / 43.46%).

**Guarda de pago barato en river:** efecto aislado M100G − M100 = **+0.69 ± 0.24 bb/100, z +2.88** — la guarda sí ayuda contra la misma puerta sin guarda (bloqueó 150 disparos), pero su |Δ| < 2 no alcanza la vara y ni de lejos compensa el daño de la puerta (−22.89 con guarda). Queda como hallazgo, no como adopción.

La puerta `db_showdown_gate` queda **APAGADA** en todos sus umbrales y la guarda apagada por defecto. Nada se adopta ni se enciende; cualquier reapertura es decisión nueva del Ingeniero. Todo en local, sin despliegue.
