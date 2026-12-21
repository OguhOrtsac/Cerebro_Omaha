# Liga de modelos — DISEÑO DECLARADO ANTES DE CORRER (2026-12-14)

Orden del Ingeniero Hugo Ortsac, llamada de voz 2026-12-14 ~09:46
CST: «quiero que los metas a cash a todos los modelos que tenemos
y ver quién fue el que gana», con la precisión de formato de mesa
viva (stacks persistentes, recarga de quien se acaba, ~10,000
manos por variante), autopsia obligada de los perdedores, y
segunda fase de torneo con 2–3 perfiles creados desde el estado
adoptado vigente. Medición comparativa: **ganar la liga no adopta
nada**; las mejoras de la autopsia se proponen, no se aplican.

Árbol: `cerebro-paquete2`, branch `paquete-mejoras-2026-12-08`.
Arnés de semillas A-186 (semillas puras por spot en `Table`,
`HoldemTable` y motor SNG). Todo en local.

## Cambio de motor previo (declarado y probado)

Las mesas de cash reiniciaban cada asiento a 100 bb por mano. Se
añadió `start_stacks_cents` opcional a `Table.play_hand`,
`PPLTable.play_hand` y `HoldemTable.play_hand`: sin el argumento,
el comportamiento es el clásico; con la lista, la mano parte de
esos stacks y la conservación se verifica contra su suma.
Identidad probada: `tests/test_liga_stacks_persistentes.py` (5
tests) — con stacks explícitos de 100 bb los deltas son idénticos
a la llamada clásica en PLO5, PLO5_DB y Hold'em.

## Fase 1 — Cash, formato de mesa viva

- **Mesa única de 6 modelos por variante**: los seis modelos se
  sientan juntos y juegan entre sí (no contra campo externo).
- **Sesiones de 420 manos; 24 sesiones por variante = 10,080
  manos** (la meta de «unas diez mil» del Ingeniero). Primer
  corte publicable a las 12 sesiones (5,040 manos). El orden de
  los trabajos alterna variante por índice de sesión para que
  cualquier corte parcial cubra las tres variantes parejo.
- **Rotación de asientos**: en la sesión k, el modelo i ocupa el
  asiento (i + k) mod 6; en 24 sesiones cada modelo ocupa cada
  asiento exactamente 4 veces.
- **Stacks persistentes dentro de la sesión**: arranque 100 bb
  por asiento. Al inicio de cada mano, todo asiento con stack
  ≤ 20 bb **recarga a 100 bb** (la disciplina de la oleada de
  mesas bomba: recarga solo al inicio de mano y solo al ≤20%).
  La recarga se anota por modelo (número y bb). Entre sesiones
  se reinicia: las sesiones son las réplicas del error.
- **Neto del modelo** = Σ de deltas de sus manos en la sesión
  (= stack final − 100 − recargas recibidas; la agregación
  verifica la reconciliación exacta y que Σ netos = 0).
- **Métrica**: neto total y bb/100 por modelo, con error estándar
  entre sesiones; diferencias pareadas por sesión (misma sesión
  = mismas cartas para la mesa). **Empate técnico** si
  |Δ| < 1.96 × EE de la diferencia pareada.
- Ciegas 0.5/1, sin rake, 60 simulaciones por decisión,
  invariantes de conservación activas.
- **Serie fresca: 4,000,000** (semilla de sesión = base +
  índice global de trabajo). Series ocupadas verificadas en
  disco: 2,100,000–3,900,000 (re-medición, freno DB 3,100,000,
  llamadas 3,500,000, puerta DB 3,600,000/3,650,000,
  continuación 3,800,000, umbral de puerta 3,900,000).
- **Grabadora de decisiones por asiento** (para la autopsia):
  mano, asiento, calle, acción, to_call, bote y monto, en
  sidecar por sesión.

### Entrantes (inventario verificado por ejecución)

- **PLO5**: EQUILIBRADO, SEGURO, AGRESIVO (`brain.PROFILES`),
  C2_BASE, C2_SUELTO, C2_MUY_SUELTO (`cerebro2_variantes.GEARS`,
  con el freno ESP adoptado: ON en BASE y SUELTO, OFF en
  MUY_SUELTO).
- **PLO5 doble board**: CEREBRO_1, CEREBRO_2 (`db_brains`),
  C2_BASE, C2_SUELTO, C2_MUY_SUELTO, EQUILIBRADO.
- **Hold'em**: VIVO_SEGURO, VIVO_EQUILIBRADO, VIVO_AGRESIVO
  (`HOLDEM_PROFILES`, F2 0.20 adoptado), CLASE_EQUILIBRADO
  (`HoldemPolicy` de clase, F2 0.0), LAB_M012 (margen postflop
  0.12, sin F2), LAB_M012_F2 (margen 0.12 + F2 0.20, la ruta
  que el banco 2 dejó por encima de Shapeshifter).

### Huecos declarados del inventario

- Los **perfiles PPL** (8 de PLO5 cash; 13 de Hold'em cash,
  incluido Shapeshifter v.17) son el **campo externo** estándar
  de todos los bancos del laboratorio, no entrantes de la liga:
  una mesa PPL contra PPL no pasa por el arnés de cerebros y en
  doble board el intérprete PPL evalúa un solo board. Quedan
  medidos como campo en los bancos ya corridos.
- **PLO6 (6 cartas) y PLO4** no tienen mesa de banco en
  paquete2 (las mesas de cash del laboratorio son PLO5 y
  PLO5_DB): fuera de la liga, declarado.
- Mata Ases es otro juego (equipos con lectura), no un modelo
  de esta liga.

## Autopsia (obligada, por modelo)

Con la grabadora + los deltas por mano, por modelo y variante:

- Patrones con costo atribuido (= Σ de deltas de las manos que
  cumplen el patrón; atribución a nivel mano, declarada):
  (1) pagó preflop y se fue sin llegar a showdown;
  (2) calls en turn/river en manos perdidas;
  (3) calls postflop pagando ≥25% del bote en manos perdidas;
  (4) pozos grandes perdidos (delta ≤ −25 bb);
  (5) defensa de ciegas pagada y perdida.
- Sección por modelo en el documento final: qué le falló,
  dónde perdió (patrón, n, costo), y **mejora propuesta** —
  propuesta, no aplicada: cada mejora exige su propio banco.

## Fase 2 — Torneo (tras el cash, misma cola de CPU)

- Motor: SNG de Hold'em de `benchmarks/holdem_sng.py` (stacks
  persistentes, ciegas crecientes, premios 3.9/2.1 buy-ins,
  cobran 2), héroe con la capa ICM del camino vivo
  (`feed_icm.puerta_icm_holdem`), como en `run_holdem_sng_bench`.
- **Perfiles creados desde el estado adoptado vigente**:
  T_SEGURO, T_EQUILIBRADO, T_AGRESIVO = los tres perfiles vivos
  de Hold'em (F2 0.20). El freno de torneo de Hold'em sigue
  **descartado** (firmó en contra, z −3.67): su perilla queda
  apagada en los tres perfiles, verificado por ejecución.
- Formato: el motor SNG admite un solo cerebro por mesa; cada
  perfil juega de héroe contra el campo PPL estándar del banco
  de torneo (tighttom, Grinder, wildbill, timidtom,
  modernmikecash), asiento rotando por índice de SNG, semillas
  pareadas entre perfiles. 8 bloques × 20 SNG = **160 SNG por
  perfil**; métrica ROI ± EE y distribución de posiciones.
- **Serie fresca: 4,100,000.**
- Autopsia de torneo por perfil: posición de eliminación,
  manos de pago costosas cerca de la burbuja (del registro de
  decisiones del héroe) y mejoras propuestas.
- Hueco declarado: no hay arnés de SNG de Omaha en paquete2
  (existe `tournament_brain.py` para el camino vivo, sin banco);
  la fase de torneo se corre en Hold'em SNG, la variante que el
  laboratorio sostiene.

## Cola de CPU

En la máquina (~1.5 CPU) ya corren el banco del freno DB
(serie 3,100,000, parallel=2) y la barrida de umbral de la
puerta DB (parallel=1). La liga corre con **parallel=1**,
declarando la contención: los tiempos por sesión serán largos
y el primer corte (12 sesiones por variante) es el primer
producto. Conductor idempotente bajo el árbol del proyecto,
lanzado como unidad systemd transitoria con rutas absolutas;
relanzamiento exacto en `benchmarks/liga_cash_runs/LANZAMIENTO.md`.
