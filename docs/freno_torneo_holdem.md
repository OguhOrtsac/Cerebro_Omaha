# Freno ante resubida en el camino de TORNEO de Hold'em (Cuadrilla E, 2026-12-08)

Orden del Ingeniero Hugo Ortsac (2026-12-08 23:41): «también el
torneo va a tener freno porque también jugaba bien culero». Rama
`freno-torneo-holdem` desde `paquete-mejoras-2026-12-08`, todo en
local, sin PR y sin despliegue. Los defaults NO se tocaron: el
freno de torneo entra apagado (`holdem_reraised_brake = False` en
todos los perfiles) y este documento trae la medición que decide
si se propone su activación.

## 1. El camino de torneo, verificado

El camino de torneo de Hold'em es el MISMO `_holdem_advice` del
feed que el de cash (no hay una segunda ruta): el estado se
construye con la memoria de resubida de la sesión
(`decision_context`, la misma fuente que Omaha), decide
`decide_holdem` — con el freno DENTRO, en su puerta propia — y
después la capa ICM (`feed_icm.puerta_icm_holdem`) juzga la
decisión cuando la mesa está declarada torneo. Verificado por
ejecución (pruebas F1–F3 de `tests/test_freno_torneo_holdem.py`):
con la perilla armada en el perfil, el freno dispara en mesa
declarada torneo igual que en cash (spot HE-1: TT en A-A-7,
apuesta del héroe, resubida del rival -> FOLD con veredicto en
la explicación y la capa de torneo viajando en el consejo); con
la perilla apagada, la explicación no trae veredicto alguno
(identidad bit a bit).

Los perfiles Shanky MTT del enchufe NO se tocan: deciden solos,
sin puerta ICM y sin freno (decisión de capas ya asentada en
`docs/enchufe_perfiles_shanky.md`).

## 2. Interacción ICM <-> freno, spot por spot (declarada y probada)

El freno vive dentro de `decide_holdem`; la capa ICM lo recibe
ya aplicado y lee su veredicto de la explicación
(`holdem_reraised_brake.verdict`). El orden de capas es:
cerebro (freno dentro) -> puerta ICM -> recortes de legalidad.

| Spot | Quién manda | Por qué |
|---|---|---|
| Preflop, cualquier tier (empuje 4–12 BB, desesperación <= 4 BB) | Solo ICM | El freno es solo postflop: nunca dispara preflop. Sin interacción (probado en T5). |
| Postflop, tier normal o empuje (> 4 BB) | Freno primero, ICM encima | La puerta ICM solo convierte CALL/RAISE en FOLD (equity < q* comprometiendo >= 40% del stack); jamás resucita un FOLD. Un CALL topado por el freno (CAP: proyecto real y precio barato) puede caer además por la puerta en burbuja (probado en T3); con igualada bajo el compromiso mínimo la puerta ni se evalúa (T4). Los dos filtros solo QUITAN igualadas. |
| Postflop, tier desesperación (<= 4 BB) | **El freno** | La desesperación es la ÚNICA pieza que resucita un FOLD (a CALL, con la equity cruda contra el precio puro). Ante un FOLD del freno, NO resucita (arreglo de esta cuadrilla en `feed_icm.puerta_icm_holdem`, probado en T1 y de punta a punta en F3). Sin veredicto del freno, la desesperación resucita como siempre (T2). |

**El criterio del conflicto (desesperación vs freno), asentado:**
la desesperación precia contra manos aleatorias con la equity
cruda, y el spot de resubida trae la información de que un rival
resubió al héroe postflop — justo donde la equity contra
aleatorias sobreestima, que es la enfermedad medida del banco
real (etapa 2 del historial: 102 spots D6 en el banco de captura
con 1 solo fold; los asientos que cierran pagando netean
-239,012). Y el caso all-in del freno (`to_call >= hero_stack`)
haría de la resurrección una igualada por la vida del torneo sin
la mejor mano. La desesperación conserva toda su fuerza en los
spots SIN memoria de resubida: ahí el freno calla y la capa es
la de siempre, bit a bit. El bloqueo queda declarado en el
propio ajuste del consejo («desesperación postflop NO resucita:
... manda el freno») y el veredicto viaja en
`tournament.freno_resubida`.

## 3. El primer banco de torneo de Hold'em del proyecto

Hasta hoy no existía NINGÚN banco de torneo de Hold'em medido
(el lab solo tenía cash; la referencia MTT era un puntero). El
banco nuevo vive en `benchmarks/`:

- `holdem_sng.py` — motor SNG: 6 asientos, stacks persistentes,
  ciegas crecientes (nivel cada 8 manos), eliminación y premios.
  Reutiliza `settle_pots_holdem` (conservación exacta verificada
  por invariantes en cada mano) y lleva la memoria de resubida
  con la semántica exacta de `decision_context`.
- `run_holdem_sng_bench.py` — un bloque x un brazo. El héroe
  decide como en el camino vivo: `decide_holdem` (freno según
  el brazo) + `puerta_icm_holdem` con el contexto verdadero del
  SNG. La ÚNICA diferencia entre brazos es la perilla del freno.
- `drive_holdem_sng.py` — conductor idempotente (bloques solo
  al completarse; relanzar retoma sin repetir), a lo mucho 2
  carriles porque el banco del freno PLO5 corre en la misma
  máquina. Servicio systemd `freno-torneo-holdem`.
- `aggregate_holdem_sng.py` — el pareado y su firma.

**Diseño declarado:**

- Estructura: SNG de 6, 1,000 fichas (50 BB al nivel 1 — el
  orden de los stacks reales: el héroe vivo jugaba ~36 BB a
  media torneo), niveles (10/20, 20/40, 30/60, 50/100, 80/160,
  120/240, 200/400, 300/600, 500/1000, 800/1600, 1200/2400,
  2000/4000) cada 8 manos. Pozo 600 (buy-in 100): cobran 2 —
  390 (65%) y 210 (35%). Sin antes ni rake (declarado).
- Campo: el del laboratorio de Hold'em — tighttom, Grinder,
  wildbill, timidtom, modernmikecash (los 5 perfiles PPL del
  banco de cash y del cara a cara). El asiento del héroe rota
  por índice de SNG (0..5) igual en ambos brazos.
- Pareado por reparto: la semilla del SNG
  (serie fresca 2,700,000+) fija el mazo de cada mano con un
  RNG por (SNG, mano) ajeno a las decisiones; los PPL se
  siembran igual en ambos brazos.
- Sims del héroe: 60 (el estándar del laboratorio).
- Medición por brazo: ROI por SNG (premio - buy-in), lugares,
  bustos del héroe, spots postflop ante resubida
  (folds/calls/raises del héroe) y neto de los CALL finales
  (manos cuya última acción del héroe fue igualar — la
  métrica del agujero de la etapa 2).
- Vara de firma, la de siempre: **z >= +1.5 y |Δ| >= 2**,
  con Δ en puntos de ROI (puntos porcentuales de buy-in por
  SNG) del pareado por bloque.

## 4. Resultados del banco (estado a la entrega)

El banco quedó **corriendo** como servicio systemd
`freno-torneo-holdem` (conductor idempotente, 2 carriles;
si la máquina se reinicia, se retoma sin repetir bloques con:
`systemd-run --unit=freno-torneo-holdem --working-directory=/home/hatch/workspace/projects/cerebro-paquete /home/hatch/workspace/projects/plo6-engine/.venv/bin/python /home/hatch/workspace/projects/cerebro-paquete/benchmarks/drive_holdem_sng.py --blocks 0-11 --sngs 20 --parallel 2 --outdir /home/hatch/workspace/projects/cerebro-paquete/benchmarks/freno_torneo_runs`).
Diseño lanzado: 12 bloques x 20 SNG x 2 brazos = 480 SNG.

**Piloto (bloque 0, brazo APAGADO, 20 SNG):** ROI del héroe
+0.38 (8 ITM, 6 ganados, 12 bustos). La enfermedad también
vive en torneo: 50 spots postflop ante resubida -> 8 folds
(16.0%), 39 calls, 3 raises; neto de CALL finales **-16,780
fichas** en 51 manos. Es la línea base contra la que el brazo
encendido se pareará.

**Muestra suelta ya jugada (1 SNG pareado, semilla 2700000,
NO es medida — n=1):** sin freno el héroe cayó en la mano 34
con 2 calls y 1 fold en sus spots resubidos y -2,595 en calls
finales; con freno cayó en la mano 64, con 4 veredictos del
freno (4 folds, 0 calls en el spot) y -1,125 en calls
finales. Dirección correcta, sin ningún valor de firma.

**Veredicto:** pendiente — el pareado por bloques (Δ y z
contra la vara z >= +1.5 y |Δ| >= 2 puntos de ROI) se lee con
`benchmarks/aggregate_holdem_sng.py --outdir
benchmarks/freno_torneo_runs` conforme los bloques caen. La
activación del freno de torneo NO se propone hasta que el
banco firme; los defaults quedan apagados.

Nota de corrida: la primera pasada del piloto se lanzó como
proceso de fondo y el entorno lo cortó (SIGTERM) con el
bloque ON del piloto a medias — el bloque no se escribió
(los bloques solo se escriben al completarse) y el servicio
lo retomó limpio. Registrado aquí por el protocolo sin
mentiras; ninguna cifra del piloto ON parcial se usa.

## 5. Lo que NO se tocó

- Ningún default: perfiles, marchas y perillas quedan como
  venían; el freno de torneo nace apagado y su activación es
  palabra del Ingeniero con este banco firmado o no firmado.
- Los perfiles Shanky (cash y MTT): deciden solos.
- El freno Omaha y el de doble board: intactos.
