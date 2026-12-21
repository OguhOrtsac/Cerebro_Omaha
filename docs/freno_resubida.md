# Freno ante resubida — implementación (2026-12-08)

**Encargo:** la regla del §4 del informe de Nena
(`Informe_para_el_amigo_mejora_de_los_cerebros_5_wzf6.md`),
verificada antes en `docs/verificacion_freno_resubida.md`
(veredictos G y H). Rama `freno-resubida` desde el main fresco
0ec5bdf. **Nada desplegado, ningún default cambiado:** el freno
nace detrás de un interruptor en `False` en `Policy`, en los
tres perfiles oficiales y en las tres marchas de CEREBRO_2 —
con el interruptor apagado la decisión es bit a bit la de
siempre (probado en `tests/test_freno_resubida.py`).

**El archivo de especificación fina
(`ajuste_resubida_cerebro_20261208.md`) NO llegó.** Se trabajó
con el §4 del informe; toda suposición que eso obligó está
declarada en §4 de este documento.

## 1. Dónde vive

En el `decide()` de Omaha de `src/plo6_engine/brain.py` — el
camino de PLO5/PLO6, board simple y doble board, perfiles
SEGURO/EQUILIBRADO/AGRESIVO y marchas BASE/BASE_C1/SUELTO/
MUY_SUELTO (todas comparten este `decide()` vía `Policy`).
Hold'em tiene puerta propia (`decide_holdem`, sin memoria de
resubida — verificado en la verificación, detalle G.4) y **no**
se tocó: su versión la diseña otra cuadrilla.

Dispara cuando `hero_was_reraised` (el cálculo que ya existía:
`to_call > 0`, última acción del héroe en la calle ∈ {bet,
raise, check, call, post} y `raises_since_hero_action >= 1`) y
el interruptor de la política está activo.

## 2. Perillas (todas en `Policy`, prefijo `reraised_brake_`)

| Perilla | Valor | Rol |
|---|---|---|
| `reraised_brake` | `False` | Interruptor. En False = identidad exacta. |
| `reraised_brake_margin` | 0.05 | Regla 1 postflop: margen extra de continuación ante resubida (absoluto). |
| `reraised_brake_rel_margin` | 0.15 | Regla 1 preflop: idem en escala relativa. |
| `reraised_brake_river_extra_margin` | 0.10 | Regla 1 river: margen extra con 2+ subidas del rival en la calle. |
| `reraised_brake_river_min_raises` | 2 | El «2+» de la regla 1 (sobre `raises_faced_street`). |
| `reraised_brake_min_strong_outs` | 8 | Regla 3: proyecto real (`strong_outs` de `classify_hand`). |
| `reraised_brake_max_call_pot_frac` | 0.25 | Regla 3: `to_call / (pot + to_call)` máximo para pagar. |
| `reraised_brake_max_call_stack_frac` | 0.25 | Regla 3: `to_call` máximo como fracción del stack. |

Los valores de las reglas 2–4 son los del §4 del informe. Los
tres márgenes de la regla 1 son punto de partida declarado
(suposición S1): el informe pide «pedir mucha más equity» sin
cifra, porque la cifra vivía en el archivo fino que no llegó.

## 3. Las reglas, tal como quedaron implementadas

1. **Recalcular contra rango fuerte.** Con el freno activo y
   resubida sobre el héroe, el desplazamiento de memoria
   (`raises_margin_shift`) crece en `reraised_brake_rel_margin`
   (preflop) o `reraised_brake_margin` (postflop), más
   `reraised_brake_river_extra_margin` en river con
   `raises_faced_street >= 2`. Fluye a la puerta de
   continuación por el cauce existente y la explicación lo
   declara («desplazamiento por subidas»). Las perillas viejas
   (`range_discount_*`, `reraised_*_margin`) no se tocaron:
   siguen en 0.0 en todo lo adoptado.
2. **Tope duro.** Una puerta propia, antes de cualquier salida
   de la sección «con apuesta enfrente»: sin la mejor mano
   (grado `NUTS` de `nuts.nut_grade` en board simple; en doble
   board, NUTS en al menos un board — suposición S3; preflop
   no hay grado y toda mano cuenta como no-nuts — S2), el
   RAISE queda prohibido en el spot: la puerta intercepta
   también la resubida de valor, la trampa en sándwich, el
   check-raise de candidata y el check-raise F-1, que viven
   aguas abajo. Con las nuts, el flujo sigue intacto.
3. **Pagar solo para ver la carta.** Sin nuts, el CALL del
   freno exige TODO: (a) pasar la puerta de continuación
   endurecida o la de equipo — el freno solo recorta, nunca
   convierte un fold en call (S4); (b) precio barato en las
   dos cotas de la especificación (pot odds ≤ 0.25 y
   `to_call` ≤ 25% del stack); (c) en flop/turn, proyecto
   real (`strong_outs >= 8`, contadas con las cartas muertas
   conocidas); en river no hay carta que ver y el call no
   existe. Preflop el inciso (c) no aplica (S2).
4. **Resubida all-in del rival.** Si `to_call >= hero_stack`
   y no hay nuts: FOLD, antes que cualquier otra salida.

La explicación gana la clave `reraised_brake` (solo cuando el
interruptor está activo): si disparó, el grado, los outs, las
cotas de precio y el veredicto (`fold_allin` / `call` /
`fold` / `nuts_libre`). El texto del consejo nombra el freno
y la causa exacta.

**No se tocó:** umbrales de raise en general, el call preflop
barato sin resubida previa, ni ningún call sin resubida. La
fuga de la ciega chica (§6 del informe) tampoco: es otro PR si
Hugo lo pide.

## 4. Suposiciones declaradas (por la falta del archivo fino)

- **S1 — Cifras de la regla 1.** 0.05 postflop / 0.15 relativo
  preflop / +0.10 en river con 2+ subidas: punto de partida a
  medir en banco, no cifras de la especificación.
- **S2 — Preflop.** No existe grado de nuts sin board: con el
  freno, ante resubida preflop ninguna mano puede resubir
  (tope CALL) y el call exige precio barato (las dos cotas) y
  la puerta endurecida. La lectura literal alternativa —
  exigir «proyecto» también preflop — foldearía hasta los
  ases ante cualquier 3-bet sin permitir ni el call barato;
  se adoptó la lectura que conserva el call barato y se
  declara. Los dos casos preflop de la puerta (841 y 863)
  foldean por precio bajo ambas lecturas.
- **S3 — Doble board.** «Trae lo mejor» = grado NUTS en al
  menos un board (un board asegurado es media bolsa
  bloqueada); `strong_outs` = el máximo entre boards. Sin
  medición: es la lectura declarada, no una verdad medida.
- **S4 — El freno solo recorta.** El call del freno exige
  además la puerta de continuación (o la de equipo) que el
  cerebro ya pedía sin freno. La especificación define el
  call como techo («a lo mucho pagar»), no como un nuevo
  permiso para pagar lo que la puerta ya foldeaba.
- **S5 — El margen extra de river (regla 1) es casi
  inerte en la práctica:** en river, sin nuts, la regla 3 ya
  foldea todo call; el margen solo endurece la puerta que
  consultan las rutas con nuts/equipo. Se implementó como
  pide la especificación y se declara su efecto real.
- **S6 — Reconstrucción de los casos.** Las cartas de los
  asientos 2 y 3 no quedaron grabadas en la base (hueco del
  §7 del informe): en 841 y 830 el spot (bote, por igualar,
  stack, posición, memoria, marcha) es exacto de la base y la
  mano del héroe es representativa declarada, elegida por
  reproducir la equity registrada (841: Ks Kh Qs Qh Jd →
  0.459 vs 0.463 registrada, y el consejo sin freno reproduce
  hasta el monto grabado, 8,267.25; 830: Qs Js 2d 3c Kd →
  color a la Q, 0.862 vs 0.840, NO_NUTS). En 829, 854 y 863
  las cartas son las grabadas. En 863 la equity en vivo
  (0.428, 300 sims de la sesión) no se reproduce a 2,000 sims
  (0.493): sin freno la reconstrucción iguala; la regresión se
  afirma sobre el consejo CON freno, que foldea por precio
  (0.307 > 0.25) y por puerta endurecida, sin depender de la
  equity.

## 5. La puerta de verificación — los 8 casos

Tests en `tests/test_freno_resubida.py` (2,000 sims, semilla
0, la marcha real de cada asiento). Resumen:

| Caso | Sin freno | Con freno | Exigido |
|---|---|---|---|
| 841 preflop (MUY_SUELTO) | RAISE 8,267.25 | **FOLD** | FOLD ✓ |
| 830 river (MUY_SUELTO) | CALL 2,544 | **FOLD** (all-in) | FOLD ✓ |
| 829 river (SUELTO) | CALL 4,005 | **FOLD** | FOLD ✓ |
| 854 flop (SUELTO) | RAISE 460.32 | **FOLD** | a lo mucho CALL ✓ |
| Hugo sintético flop (SUELTO) | RAISE 1,314 | **CALL 300** | a lo mucho CALL ✓ |
| 863 preflop (SUELTO) | CALL 89 (reconstrucción; en vivo FOLD) | **FOLD** | sigue FOLD ✓ |
| Control nuts river | RAISE 3,000 | **RAISE 3,000** | sigue RAISE ✓ |
| Control sin resubida | RAISE 1,314 | **RAISE 1,314** (idéntico) | sin cambio ✓ |

### Texto real del consejo con el freno activo

**841 — FOLD:**
> Freno ante resubida: le resubieron y no trae las nuts (grado ninguno (preflop: no hay board)): resubir queda prohibido y no se paga porque el precio no es barato (pot odds 0.283 > 0.25); por igualar 2505 supera el 25% del stack 9915.

**830 — FOLD:**
> Freno ante resubida: el rival resubió hasta cubrir al héroe (por igualar 2544 >= stack 2544) y el héroe no trae las nuts de este board (grado NO_NUTS): fold. Sin la mejor mano no se paga una resubida all-in.

**829 — FOLD:**
> Freno ante resubida: le resubieron y no trae las nuts (grado NO_NUTS): resubir queda prohibido y no se paga porque en river no hay carta que ver; el precio no es barato (pot odds 0.313 > 0.25); por igualar 4005 supera el 25% del stack 4560.

**854 — FOLD:**
> Freno ante resubida: le resubieron y no trae las nuts (grado NO_NUTS): resubir queda prohibido y no se paga porque no hay proyecto real (outs 0 < 8); el precio no es barato (pot odds 0.333 > 0.25).

**Ejemplo de Hugo — CALL:**
> Freno ante resubida: le resubieron y no trae la mejor mano (grado NO_NUTS), así que resubir queda prohibido; se paga solo para ver la carta: proyecto real de 9 outs (>= 8) y precio barato (pot odds 0.231 <= 0.25 y por igualar 300 <= el 25% del stack), y la equity de continuación 0.616 cubre la puerta endurecida 0.326.

**863 — FOLD:**
> Freno ante resubida: le resubieron y no trae las nuts (grado ninguno (preflop: no hay board)): resubir queda prohibido y no se paga porque el precio no es barato (pot odds 0.307 > 0.25); la equity de continuación 0.493 no cubre la puerta endurecida 0.530.

**Control nuts — RAISE (el freno no interviene; veredicto `nuts_libre`):**
> Raise por valor: equity ajustada 1.000 >= umbral de raise 0.525; incremento 1.00 del bote tras igualar, dentro de [mín, máx] pot-limit.

**Control sin resubida — RAISE idéntico, sin clave `reraised_brake` en la explicación:**
> Raise por valor: equity ajustada 0.616 >= umbral de raise 0.525; incremento 0.78 del bote tras igualar, dentro de [mín, máx] pot-limit.

(Las razones completas, con la coletilla de auditoría de cada
consejo, salen de correr los tests; aquí va la primera parte,
que es la que nombra la regla.)

## 6. Segundo arreglo (commit aparte en esta rama): `seguida`

`app_local/hand_recorder.py`: el apareo consejo↔acción real
de `_marcar_decision` comparaba el tipo literal, contra lo
que su propio docstring promete («misma familia»). Nuevo
`_familia_accion`: bet ≡ raise; lo demás, por su nombre. La
acción real se sigue guardando tal cual en `accion_real`.
Las filas ya grabadas no se reescriben. Tests en
`tests/test_seguida_familias.py`. Con esto, el próximo
análisis podrá medir si el freno funcionó (la `seguida`
corregida da 99.8–100% en la base viva, según la
verificación).

## 7. Estado y siguiente paso

- Suite completa del repo en verde con la rama: 790 tests
  (772 preexistentes en 49 archivos + 18 nuevos de esta
  rama), 0 fallos, corridos archivo por archivo por la
  contención de la VM.
- El freno queda **sin adoptar en ningún perfil ni marcha**:
  encenderlo es decisión de Hugo tras medirlo en banco
  pareado, empezando por SUELTO (el primer modelo del
  informe, §3).
- No desplegar en mitad de una sesión (regla del informe,
  §5).
