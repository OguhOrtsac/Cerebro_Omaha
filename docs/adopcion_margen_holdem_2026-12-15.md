# Adopción: margen de seguridad 0.12 en los perfiles vivos de Hold'em (2026-12-15)

Adopción LOCAL ejecutada bajo la delegación de adopciones del
Ingeniero del 2026-12-13 (Chessai decide las adopciones locales
según el mejor análisis; el despliegue a servidor/GitHub NO está
cubierto y no se hizo). Todo queda en el árbol local
`cerebro-paquete2`, rama `paquete-mejoras-2026-12-08`.

## Evidencia (banco de autopsia Hold'em, serie 4,200,000)

Candidata: `safety_margin = 0.12` aplicado a cada perfil vivo, sin
tocar ningún otro parámetro (F2 intacto). Banco pareado bajo el
arnés A-186, 16 bloques × 960 manos = 15,360 manos por brazo y
perfil, héroe contra el campo habitual. Fuente:
`benchmarks/autopsia_holdem_runs/resumen_autopsia_holdem.json` y
`docs/banco_autopsia_holdem_resultado.md`.

Δ pareado (candidata − vivo), vara z ≥ +1.5 y |Δ| ≥ 2 bb/100:

| Perfil | Δ (bb/100) | z | Neto vivo | Neto candidata | Veredicto |
|---|---:|---:|---:|---:|---|
| SEGURO | +11.71 ± 3.40 | +3.44 | +8.56 | +20.28 | FIRMA |
| EQUILIBRADO | +15.45 ± 3.90 | +3.96 | +16.46 | +31.91 | FIRMA |
| AGRESIVO | +10.44 ± 4.14 | +2.52 | +7.44 | +17.88 | FIRMA |
| **Pooled (48 bloques)** | **+12.53 ± 2.18** | **+5.74** | — | — | **FIRMA** |

Mecanismo confirmado en el corte, en los tres perfiles:

- Calls caros (p3): SEGURO −8,912 → −5,312 bb; EQUILIBRADO
  −11,790 → −6,158 bb; AGRESIVO −11,746 → −6,277 bb (y bajan en
  número: 410→286, 483→272, 512→295).
- Pozos grandes perdidos (p4): SEGURO −9,383 → −6,481 bb;
  EQUILIBRADO −18,120 → −13,649 bb; AGRESIVO −23,638 → −19,572 bb.

Diagnóstico previo del mismo banco: la única diferencia postflop
entre LAB_M012 y los perfiles vivos era este margen (0.12 contra
0.05/0.03/0.04); el diferencial de decisiones mostró que donde el
vivo pagaba, m012 foldeaba, justo en los cortes p3/p4.

## Qué cambió exactamente

Archivo: `src/plo6_engine/holdem_brain.py`, bloque
`HOLDEM_PROFILES`:

| Perfil | `safety_margin` antes | `safety_margin` después |
|---|---:|---:|
| SEGURO | 0.05 (explícito) | **0.12** |
| EQUILIBRADO | 0.03 (heredado del default de clase) | **0.12** (ahora explícito en el perfil) |
| AGRESIVO | 0.04 (explícito) | **0.12** |

Más el comentario sobre el bloque, que registra la adopción con
su fecha y su fuente, en el mismo estilo del registro de F2.

## Qué NO cambió

- **F2 intacto**: `stack_commit_equity_discount = 0.20` sigue en
  los tres perfiles vivos (adopción 2026-12-13).
- **Default de clase intacto**: `HoldemPolicy.safety_margin`
  sigue en 0.03 y su F2 en 0.0. Es la base del laboratorio:
  `base_equilibrado()` y las candidatas de
  `holdem_lab_policies.py` heredan de ahí, y LAB_M012
  (`MARGEN_POSTFLOP_012`) ya traía su 0.12 explícito por su
  cuenta — queda idéntico.
- Ningún perfil Shanky, ninguna otra perilla, ningún otro
  parámetro de los perfiles (raise_edge, pisos preflop, etc.).
- Las perillas de los bancos en curso que viven en el mismo
  archivo (`sng_call_gate_extra_margin`,
  `sng_final_call_extra_margin`) quedan en 0.0 en clase y
  perfiles: nada de eso se adoptó aquí.

## Búsqueda de sobrescrituras (punto 2 de la orden)

Se buscó `safety_margin` en todo el árbol (`src/`, `app_local/`,
`tests/`, `benchmarks/`). Resultado: el margen vivo de Hold'em se
fija en UN solo lugar, `HOLDEM_PROFILES` de `holdem_brain.py`.
Los demás `safety_margin` del árbol pertenecen a otros juegos o
roles y no alimentan a los perfiles vivos de Hold'em:
`brain.py` y `cerebro2_variantes.py` (Omaha), `db_brains.py` y
`db_rivals.py` (doble board y sus rivales), `mataases_brain.py` y
`mataases_rivals.py` (Mata Ases), `drift_rivals.py` (rivales de
deriva). En `app_local/` no hay ningún `safety_margin`: el panel y
el modelo vivo consumen los perfiles por nombre vía
`get_holdem_profile`/`HOLDEM_PROFILES` (exportados en
`plo6_engine/__init__.py`), y las fábricas de laboratorio
`vivo()`/`vivo_margen()` leen del mismo dict, así que recogen el
valor nuevo sin cambios. `plo6_engine/holdem_profiles.py` es el
intérprete de perfiles Shanky (PPL): no fija ningún margen de
`HoldemPolicy`.

## Verificación fresca (tras el cambio)

Valores resueltos por ejecución (`get_holdem_profile`):

- SEGURO: margen 0.12, F2 0.20.
- EQUILIBRADO: margen 0.12, F2 0.20.
- AGRESIVO: margen 0.12, F2 0.20.
- Clase `HoldemPolicy()`: margen 0.03, F2 0.0 (intactos).
- LAB_M012 (`MARGEN_POSTFLOP_012`): margen 0.12, F2 0.0
  (intacto, como antes de la adopción).
- `vivo(nombre) == HOLDEM_PROFILES[nombre]` en los tres;
  `vivo_margen(nombre, None)` sigue siendo identidad exacta.
- Perillas SNG en perfiles: 0.0 / 0.0 (sin adoptar).

Suite completa del árbol (corrida posterior al cambio, bajo
contención de CPU con una segunda corrida en paralelo):
**947 passed, 43 subtests passed, 3 failed**. Los 3 fallos, con
su causa verificada por re-corrida aislada de ambos archivos
(**8 passed, 0 failures**):

- `test_db_river_call_margen.py::test_aplicada_solo_en_river_con_to_call_positivo`
  — test de la candidata de river en doble board (Omaha) de otro
  banco en curso; no usa los perfiles de Hold'em. En la corrida
  completa salió un neto distinto al esperado; aislado pasa.
- `test_holdem_sng_allin.py::test_asientos_concurrentes_no_cuelga`
  (×2) — `TimeoutError` de concurrencia bajo carga; aislado pasa.

Los tres son atribuibles a la contención de la corrida paralela,
no a este cambio: la batería dirigida de Hold'em
(`-k "holdem or autopsia or freno_torneo or desc_stack"`,
**124 passed + 6 subtests, 0 failures**) cubre perfiles vivos,
la candidata de la autopsia, F2 y el freno de torneo, y pasa
entera con el margen ya adoptado.

Smokes estándar (los 13 de `plo6-engine/app_local`, corrida
habitual de la vigilancia): **13/13 PASS**, incluido
`smoke_feed.py`.

## Alcance

Adopción local solamente. Nada se empujó a GitHub ni se desplegó
a la caja; eso sigue esperando la palabra expresa del Ingeniero.
