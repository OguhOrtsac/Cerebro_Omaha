# Banco de autopsia de torneo — calls finales y calls caros de burbuja

**Orden:** Ingeniero Hugo Ortsac, 2026-12-14 22:47 CST («Lanza los
bancos de las mejoras de las autopsias»). Banco 3 de la serie de
autopsias. Todo en local, rama `paquete-mejoras-2026-12-08`. Nada
adoptado ni encendido por este banco.

**Origen (autopsia de la liga de torneo, `docs/liga_torneo_perfiles_resultado.md`):**
los tres perfiles T pierden en sus CALL finales (T_SEGURO −4,099
fichas en 303 manos; T_EQUILIBRADO −39,528 en 350; T_AGRESIVO
−23,271 en 354) y en burbuja pagan casi solo calls caros
(T_EQUILIBRADO 193 de 207 calls con `to_call ≥ 0.25 × bote`, la
definición de «caro» de la propia autopsia). Propuesta asentada:
endurecer el rango de call en burbuja y revisar los calls finales
caros.

**NO es el freno de torneo de Hold'em:** ese freno (dentro de
`decide_holdem`, spots de resubida) firmó EN CONTRA en su
re-medición A-186 (z −3.67) y sigue DESCARTADO. Esta candidata
vive en la capa ICM (`puerta_icm_holdem`), no toca el freno ni lo
revive; el corredor del banco verifica por ejecución que el freno
siga apagado en los perfiles y se niega a correr si viniera
encendido.

## Candidata declarada ANTES de correr (2026-12-14)

Perilla nueva `sng_call_gate_extra_margin` en `HoldemPolicy`
(default **0.0 = identidad exacta**: la rama ni se evalúa en
`puerta_icm_holdem`, que la recibe como parámetro opcional con el
mismo default). Brazo ON: **0.10**.

Regla (solo camino SNG, DESPUÉS de empuje, desesperación y puerta
ICM, en ese orden — la capa solo quita igualadas, jamás las añade):

- Si la acción resultante es CALL con `to_call > 0`, el stack del
  héroe supera el tier de desesperación (> 4 BB) y el spot está
  PROTEGIDO:
  - **burbuja**: `players_remaining == places_paid + 1`, o
  - **call caro**: `to_call ≥ 0.25 × pot` (la definición de la
    autopsia; proxy medible del «call final caro»: el call que
    cierra la acción no se conoce al decidir, pero el call caro
    es donde la autopsia concentra la pérdida),
- entonces la igualada exige **equity cruda ≥ pot_odds + 0.10**;
  si no la cubre, CALL → FOLD. RAISE/BET no se tocan; CHECK/FOLD
  no se resucitan.

## Diseño del banco

- Arnés A-186 (semillas puras), pareado por cartas: misma semilla
  de SNG para OFF y ON (y entre perfiles), asiento rotando por
  índice, campo PPL estándar de la liga (tighttom, Grinder,
  wildbill, timidtom, modernmikecash), sims 60, perfiles T de la
  liga (perfiles vivos con F2 0.20; ON = `replace(perfil,
  sng_call_gate_extra_margin=0.10)`).
- Serie fresca **4,300,000** (verificada sin colisión en el
  árbol). 3 perfiles × 2 brazos × 8 bloques × 20 SNG = **48
  unidades, 160 SNG por perfil y brazo** (comparable a la liga).
- Vara de torneo: firma si **z ≥ +1.5 y |Δ| ≥ 2 puntos de ROI**
  (Δ pareado por bloque, ON − OFF, agregado por perfil y pooled).
- Cortes de la autopsia por brazo (obligatorios en el veredicto):
  calls finales (n de manos y neto en fichas) y calls de burbuja
  caros (n de manos con ≥1 call caro en burbuja y neto de esas
  manos), además de disparos de la puerta nueva.
- Conductor idempotente bajo el árbol del proyecto
  (`benchmarks/autopsia_torneo_runs/`), unidad systemd
  transitoria, parallel=1 (hay otros bancos en paralelo).

## Estado del lanzamiento (2026-12-14 22:54 CST)

Lanzado y verificado: unidad systemd transitoria
`autopsia-torneo-vigilancia.service` ACTIVA, conductor
idempotente corriendo (primer bloque T_SEGURO OFF b0 cerrado
rc=0 en 76.8 s bajo contención; segundo bloque en CPU, estado
R). Comando exacto y relanzamiento en
`benchmarks/autopsia_torneo_runs/LANZAMIENTO.md`. Pruebas de la
candidata: `tests/test_banco_autopsia_torneo.py` 8 passed + 6
subtests (identidad bit a bit con margen 0.0 incluida), y la
batería vecina (freno torneo/DB Hold'em, SNG all-in, F2, arnés
A-186) 46 passed en total. Ritmo medido: ~77 s/bloque con otros
bancos en paralelo → cierre estimado ~1 h si la contención se
mantiene (estimación, no compromiso).

## Veredicto (asentado 2026-12-15)

**FIRMA EN CONTRA — en los tres perfiles y en el pooled.** La
candidata se descarta tal como fue diseñada; la perilla
`sng_call_gate_extra_margin` queda en **0.0** y nada se adopta.
Agregación: `benchmarks/aggregate_autopsia_torneo.py` sobre las
48/48 unidades (0 fallos), resumen en
`benchmarks/autopsia_torneo_runs/resumen_autopsia_torneo.json`.
Δ = ON − OFF en puntos de ROI, pareado por bloque (8 bloques,
160 SNG por perfil y brazo). Vara: firma si z ≥ +1.5 y |Δ| ≥ 2.

| Perfil | ROI OFF | ROI ON | Δ (puntos) | z | Veredicto |
|---|---:|---:|---:|---:|---|
| T_SEGURO | +0.095 ± 0.063 | −0.168 ± 0.124 | −26.25 ± 16.31 | −1.61 | EN CONTRA |
| T_EQUILIBRADO | +0.491 ± 0.081 | +0.103 ± 0.145 | −38.81 ± 16.66 | −2.33 | EN CONTRA |
| T_AGRESIVO | +0.571 ± 0.109 | +0.260 ± 0.103 | −31.13 ± 14.61 | −2.13 | EN CONTRA |
| **Pooled (24 bloques)** | | | **−32.06 ± 8.83** | **−3.63** | **EN CONTRA** |

Los tres perfiles caen con la puerta encendida; ningún perfil
queda en zona de no-firma: los tres superan la vara en dirección
negativa (|z| ≥ 1.5 y |Δ| ≥ 2).

### Cortes por brazo

**Calls finales (manos y neto en fichas):** la puerta SÍ mejora
el corte que la motivó, en los tres perfiles:

| Perfil | OFF n / neto | ON n / neto | Mejora ON |
|---|---:|---:|---:|
| T_SEGURO | 322 / −18,285 | 243 / +72 | +18,357 |
| T_EQUILIBRADO | 326 / −46,524 | 240 / −41,395 | +5,129 |
| T_AGRESIVO | 367 / −45,711 | 258 / −29,330 | +16,381 |
| Total | 1,015 / −110,520 | 741 / −70,653 | +39,867 |

**Calls de burbuja caros (manos con ≥1 call caro en burbuja y
neto de esas manos):** aquí está el daño. En este banco los calls
caros de burbuja del brazo OFF fueron **netamente ganadores**
(+63,578 fichas en total), y la puerta los foldea:

| Perfil | OFF manos / neto | ON manos / neto | Daño ON |
|---|---:|---:|---:|
| T_SEGURO | 126 / +23,289 | 75 / +18,068 | −5,221 |
| T_EQUILIBRADO | 135 / +21,084 | 83 / +9,003 | −12,081 |
| T_AGRESIVO | 159 / +19,205 | 83 / +5,134 | −14,071 |
| Total | 420 / +63,578 | 241 / +32,205 | −31,373 |

(Decisiones de call caro en burbuja: OFF 159/154/173 → ON
92/94/92 por perfil.)

**Disparos de la puerta:** 3,892 en total (T_SEGURO 768,
T_EQUILIBRADO 1,426, T_AGRESIVO 1,698; OFF 0 por construcción).

### Lectura

El mecanismo funciona donde apuntaba la autopsia — el corte de
calls finales mejora en los tres perfiles (+39,867 fichas) — pero
la rama de burbuja castiga calls que en esta muestra eran
rentables: que casi todos los calls de burbuja sean «caros»
(definición de la autopsia) no significa que sean perdedores, y
exigirles +0.10 de equity destruye más valor (−31,373 en el corte,
con el efecto total en ROI mucho mayor) del que salva. El daño
domina y el ROI cae en los tres perfiles. Una variante sin la
rama de burbuja (solo calls finales) sería una candidata NUEVA,
no esta: no se corre sin orden expresa del Ingeniero.

### Estado final verificado por ejecución (2026-12-15)

- `HoldemPolicy.sng_call_gate_extra_margin` = **0.0** en la clase
  y en los tres perfiles vivos (SEGURO/EQUILIBRADO/AGRESIVO).
- Freno de torneo `holdem_reraised_brake` = **False** en la clase
  y en los perfiles vivos: sigue descartado y apagado.
- F2 intacto: `stack_commit_equity_discount` = 0.20 en los
  perfiles vivos. Nada adoptado ni encendido por este banco.
