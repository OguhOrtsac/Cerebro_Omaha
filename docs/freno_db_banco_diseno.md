# Banco externo del freno de resubida de DOBLE BOARD — diseño declarado

**Fecha:** 2026-12-13. **Estado: DISEÑO Y CONDUCTOR LISTOS, BANCO NO
CORRIDO.** No se lanzó porque la re-medición A-186 en curso está usando
la CPU; lo lanza el chat principal cuando haya hueco. Todo en local,
nada adoptado: el freno sigue apagado por defecto y este banco solo
mide.

## 1. Verificación previa del freno en `cerebro-paquete2`

- **Presente.** En `src/plo6_engine/brain.py` (Policy, líneas 867–871),
  con la interfaz **unificada** con la Cuadrilla A — no con los nombres
  originales de la Cuadrilla C (`db_brake_*` en
  `docs/freno_db_holdem.md` §2), sino:
  `db_reraised_brake` (maestra), `db_reraised_brake_max_call_pot_frac`,
  `db_reraised_brake_max_call_stack_frac`,
  `db_reraised_brake_min_strong_outs`, `db_reraised_brake_range_discount`.
  La lógica vive en el mismo `decide()` guardada por `double_board`,
  con grados de nuts **por board** (el otro board y los socios como
  cartas muertas), tal como declara el doc de la Cuadrilla C.
- **Apagado por defecto, verificado por ejecución** (2026-12-13,
  `.venv` del proyecto): `Policy().db_reraised_brake is False`;
  defaults `pot_frac 0.25`, `stack_frac 0.25`, `min_outs 8`,
  `range_discount 0.0`. Sin claves de freno DB en `gear_defaults`/data.
- **Pasa por el arnés A-186 corregido.** La mesa `Table` siembra el
  mazo con `mezclar_semilla(seed, hand_no, dominio="omaha-cash-mazo")`
  y las decisiones con la identidad pura de `semillas.py`
  (base + mano + calle + asiento + ordinal); la regresión
  `tests/test_arnes_semillas_a186.py` y la batería de spots
  `tests/test_freno_db_holdem.py` (18 tests) están en el árbol.
  Prueba de humo propia de esta cuadrilla: mesa `PLO5_DB` de 12 manos
  con invariantes — misma configuración dos veces = identidad exacta;
  con el freno encendido el resultado cambia (el freno dispara en
  juego DB real, no solo en spots).
- **Corredor probado de punta a punta** con un bloque de humo de
  6 manos / 10 sims contra NIT_plo5 en `/tmp` (descartado): bloque y
  sidecar de decisiones escritos, agregador leyendo el formato.

## 2. Diseño del banco (calcado del de Omaha sencillo)

Referencia: banco SUELTO de la Cuadrilla B — 8 perfiles, bloques
0–11, 480 manos, 60 sims, n = 46,080 por brazo, que cerró sin firma
(ESP z −0.93; LAX z −0.74; DUR z −0.58;
`cerebro-freno-b/benchmarks/freno_parrilla_resultado.txt`).

- **Juego:** PLO5 doble board (`Table("PLO5_DB")`), pot-limit,
  ciegas 0.5/1, stacks de 100 bb, sin rake, invariantes activas.
- **Configuración A** (la única declarada): asiento 0 = héroe con la
  marcha `C2_SUELTO` (la misma del banco sencillo), asientos 1–5 =
  5 copias del perfil externo de la celda.
- **Campo externo (8 perfiles PPL, carpeta `shanky-profiles/PLO5`):**
  Cash_plo5, FastFred_plo5, MTT-SNGplo5, NIT_plo5,
  Raise_Pot_Cash_plo5, Raise_Pot_VPIP_plo5, SAT_PLO5, VPIP_plo5.
  *Limitación declarada:* los perfiles PPL son de un board; en doble
  board el intérprete evalúa el board 1 (convención documentada de
  `PPLTable`, la misma del espejo interno que cerró 98.7% del agujero).
- **Brazos** (declarados antes de correr; `range_discount` fijo 0.0
  en los tres, como en el banco sencillo):
  | Brazo | Freno | min_outs | tope pot odds | tope stack |
  |---|---|---|---|---|
  | `DBF-SUELTO` | apagado (baseline) | — | — | — |
  | `DBF-SUELTO-ESP` | encendido | 8 | 0.25 | 0.25 |
  | `DBF-SUELTO-LAX` | encendido | 6 | 0.33 | 0.33 |
  | `DBF-SUELTO-DUR` | encendido | 10 | 0.20 | 0.20 |
- **Pareo:** misma semilla ⇒ mismo reparto entre brazos; la
  diferencia candidato − base se calcula mano a mano sobre bloques
  comunes (la matemática de `aggregate_freno.py`, reutilizada).
- **Tamaño:** 12 bloques × 480 manos × 8 perfiles = **46,080 manos
  por brazo**, 4 brazos = 368 unidades de bloque (con sidecar).
- **Serie fresca: 3,100,000** (semilla = 3,100,000 + índice de
  bloque). Verificada sin colisión contra las series del proyecto:
  910,000/920,000 (Shanky), 966,000 (Mata Ases), 1,261,000 (BTN),
  2,100,000 (freno sencillo), 2,400,000 (Shapeshifter), 2,600,000
  (F2), 2,700,000 (torneo/quemada). Búsqueda de `3100000` en
  `docs/`, `benchmarks/` y `src/`: cero apariciones antes de este
  diseño.
- **Vara de firma:** z ≥ +1.5 **y** |Δ| ≥ 2 bb/100 en el Δ pareado
  pooled contra baseline. Sin parada temprana ni extensión fuera de
  lo declarado; cualquier extensión exige adenda escrita con serie
  fresca antes de correrla.
- **Reporte obligatorio por brazo** (además del neto): nivel A por
  celda y pooled, Δ pareado pooled y por perfil, y las estadísticas
  del spot de la grabadora — D6 estricto (fold/call/raise, total y
  river) y **agujero del CALL final** (manos cuyo último acto del
  héroe fue CALL y su neto en bb y bb/100). El veredicto no se lee
  solo del neto: el banco sencillo enseñó que el freno puede cerrar
  el agujero y aun así no firmar el neto.

## 3. Conductor listo (sin lanzar)

En `cerebro-paquete2/benchmarks/`, carpeta propia `freno_db_runs/`
(no pisa `remedicion_a186/` ni los bancos PLO5):

- `run_freno_db_bench.py` — corredor de bloque PLO5_DB con grabadora
  de decisiones (reutiliza `_Recorder` y `build_policy` del banco
  sencillo y los contadores de conducta de `run_shanky_bench.py`).
  Bloque sin archivo = bloque no corrido; fallo = `*_FAILED.json`
  con traceback y salida ≠ 0.
- `drive_freno_db.py` — conductor idempotente con rutas absolutas:
  expande `freno_db_jobs.json` en 384 unidades (4 brazos × 8 perfiles
  × 12 bloques), salta bloques existentes, bitácora por unidad en
  `benchmarks/bench_logs/freno_db/`. Relanzable tras reemplazo de VM.
- `freno_db_jobs.json` — la especificación exacta de la tabla de
  brazos de §2.
- `aggregate_freno_db.py` — agregador (envuelve `aggregate_freno.py`
  con el patrón `plo5db_...`).

**Lanzamiento (cuando el chat principal lo ordene):**

```
cd ~/workspace/projects/cerebro-paquete2
~/workspace/projects/plo6-engine/.venv/bin/python benchmarks/drive_freno_db.py \
    --jobs benchmarks/freno_db_jobs.json --parallel 1
~/workspace/projects/plo6-engine/.venv/bin/python benchmarks/aggregate_freno_db.py \
    --dir benchmarks/freno_db_runs --base DBF-SUELTO \
    --cand DBF-SUELTO-ESP --cand DBF-SUELTO-LAX --cand DBF-SUELTO-DUR \
    --out benchmarks/freno_db_runs/resumen.json
```

Notas de lanzamiento: `--parallel 1` por defecto declarado (máquina
de ~1.5 CPU compartida; subirlo es decisión de quien lance, con la
re-medición ya cerrada). El runtime por bloque DB es mayor que el de
board sencillo (la lectura categórica de CEREBRO_2 por decisión);
antes de la corrida completa conviene un bloque piloto cronometrado
para estimar el total — el piloto usa la unidad real (bloque 0 de un
perfil) y queda como bloque válido del banco, no se descarta.

## 4. Lo que este diseño NO toca

- El banco de **preflop** de doble board (cerró sin firma, capa
  apagada): fuera de alcance, no se reabre.
- Ningún default, perilla encendida ni despliegue: medir no adopta.
  Encender `db_reraised_brake` en vivo sigue esperando la palabra del
  Ingeniero, con este banco firmado o sin él.
