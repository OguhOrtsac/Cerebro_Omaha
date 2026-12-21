# Banco de torneo — puerta SNG solo en calls finales

**Autorización:** delegación de elección de bancos del Ingeniero
Hugo Ortsac, 2026-12-14 23:55 CST («Tú elige las opciones como
tú creas conveniente, ahora eres más experto en esto que yo»).
El agente principal eligió esta variante por el veredicto del
banco anterior. Todo en local, rama
`paquete-mejoras-2026-12-08`. Nada adoptado ni encendido por
este banco; la perilla queda en 0.0 pase lo que pase.

**Origen (banco de autopsia de torneo,
`docs/banco_autopsia_torneo_resultado.md`):** la puerta
`sng_call_gate_extra_margin` 0.10 (burbuja + calls caros)
firmó EN CONTRA: pooled Δ **−32.06 ± 8.83** puntos de ROI,
z **−3.63**, en contra en los tres perfiles. Pero el desglose
mostró dos ramas opuestas:

- **Calls finales: la puerta MEJORÓ el corte en los tres
  perfiles.** Neto del corte: −110,520 → −70,653 fichas
  (**+39,867**), manos 1,015 → 741 (T_SEGURO −18,285 → +72;
  T_EQUILIBRADO −46,524 → −41,395; T_AGRESIVO −45,711 →
  −29,330).
- **Calls de burbuja caros: ahí está el daño.** En el brazo
  OFF eran netamente GANADORES (**+63,578** fichas en 420
  manos) y foldearlos costó **−31,373** en el corte, con el
  efecto total en ROI mucho mayor.

Lectura: el mecanismo (exigir equity extra al igualar) ayuda
donde la autopsia lo motivó — el call que cierra la mano —
y destruye valor en la rama de burbuja. Esta variante aísla
la rama buena: mismo margen, solo cambia el disparador.

## Definición de «call final» (la de la autopsia, exacta)

La autopsia de la liga de torneo y el banco anterior definen
el corte así: **mano cuyo registro cierra con
`hero_last_action == "call"`** — la última acción del héroe
en la mano fue un CALL (así lo computan
`run_liga_torneo.py` y `run_autopsia_torneo.py` desde
`SngResult.records`). Esa es la definición que el corte del
veredicto de este banco mide, sin cambios.

**Operacionalización al decidir (declarada):** la puerta
actúa en el momento de decidir, donde el futuro no se
conoce; solo puede exigir el margen donde el cierre es
DEMOSTRABLE en ese momento. Un CALL se marca **final** si
cumple cualquiera de estos tres casos — en los tres, tras
el call el héroe no puede volver a decidir en la mano, así
que su call es necesariamente su última acción (cumple la
definición de la autopsia):

- **(A)** el call deja al héroe all-in
  (`call_amount >= hero_behind`, en fichas);
- **(B)** todos los rivales vivos en la mano están all-in
  (stack detrás = 0): nadie puede volver a apostar en la
  mano y las calles restantes se reparten sin decisiones;
- **(C)** es river y ningún rival vivo con fichas puede
  actuar tras el héroe en la ronda (nadie le debe a la
  apuesta actual ni está pendiente de actuar): el call
  cierra la última ronda y la mano va a showdown.

El motor del banco computa (B) y (C) y los pasa en
`table_info` (`opp_in_hand_behind_chips`,
`pueden_actuar_tras_heroe`, campos aditivos);
(A) sale de `call_amount`/`hero_behind`. **Brecha conocida
y declarada:** el recíproco no se promete — hay calls que
terminan siendo finales sin ser demostrables al decidir
(p. ej. un call de river con rivales detrás que luego se
retiran). La puerta cubre el subconjunto demostrable; el
corte del veredicto mide la definición completa, igual que
el banco anterior midió la suya.

## Candidata declarada ANTES de correr (2026-12-15)

Perilla hermana nueva `sng_final_call_extra_margin` en
`HoldemPolicy` (default **0.0 = identidad exacta**: la rama
ni se evalúa en `puerta_icm_holdem`, que la recibe como
parámetro opcional con el mismo default, junto con la
bandera `call_final` que computa el llamador). Brazo ON:
**0.10** — el mismo margen del banco anterior, para aislar
el efecto de cambiar el disparador.

Regla (solo camino SNG, DESPUÉS de empuje, desesperación,
puerta ICM y la puerta anterior — que en ambos brazos queda
en 0.0 —, en ese orden; la capa solo quita igualadas):

- Si la acción resultante es CALL con `to_call > 0`, el
  stack del héroe supera el tier de desesperación (> 4 BB,
  la misma exclusión de la puerta anterior: ahí manda el
  precio puro) y el call está marcado **final** (A, B o C),
  la igualada exige **equity cruda ≥ pot_odds + 0.10**; si
  no la cubre, CALL → FOLD.
- **SIN rama de burbuja:** estar en burbuja no dispara ni
  protege; un call de burbuja solo cae si además es final.
- **SIN condición de precio:** no se exige que el call sea
  «caro». Justificación: el corte que mejoró en el banco
  anterior (+39,867) está definido sin condición de precio,
  y el daño quedó identificado con la rama de burbuja en
  específico (sus calls caros eran ganadores); añadir una
  cota de precio mezclaría dos cambios a la vez y mediría
  otra candidata, no esta. Los calls finales incluyen
  igualadas baratas (call corto a un all-in, call de river
  cerrando la acción) que viven dentro del mismo corte.
- RAISE/BET no se tocan; CHECK/FOLD no se resucitan.

**NO es el freno de torneo de Hold'em:** sigue DESCARTADO
(z −3.67) y apagado; el corredor verifica por ejecución que
siga apagado en los perfiles (vía `league_policy`) y que
ambas perillas SNG nazcan en 0.0, y se niega a correr si no.

## Diseño del banco

- Arnés A-186 (semillas puras), pareado por cartas: misma
  semilla de SNG para OFF y ON (y entre perfiles), asiento
  rotando por índice, campo PPL estándar de la liga
  (tighttom, Grinder, wildbill, timidtom, modernmikecash),
  sims 60, perfiles T de la liga (perfiles vivos con
  F2 0.20; ON = `replace(perfil,
  sng_final_call_extra_margin=0.10)`).
- Serie fresca **4,800,000** (verificada sin colisión en el
  árbol: ocupadas/reservadas 4,100,000 liga de torneo,
  4,200,000 autopsia Hold'em/C2, 4,300,000 autopsia de
  torneo, 4,400,000 extensión de llamadas delgadas,
  4,500,000 reservada a la extensión DB de autopsia C2,
  4,600,000 turn PLO5, 4,700,000 river DB).
  3 perfiles × 2 brazos × 8 bloques × 20 SNG = **48
  unidades, 160 SNG por perfil y brazo** (comparable a la
  liga y al banco anterior).
- Vara de torneo: firma si **z ≥ +1.5 y |Δ| ≥ 2 puntos de
  ROI** (Δ pareado por bloque, ON − OFF, agregado por
  perfil y pooled).
- Cortes por brazo (obligatorios en el veredicto):
  - **calls finales** (definición de la autopsia: n de
    manos y neto en fichas);
  - **disparos de la puerta** (total y en burbuja) y
    oportunidades (decisiones CALL marcadas finales);
  - **control de burbuja:** decisiones de CALL en burbuja
    y manos con ≥1 call caro en burbuja (n y neto), para
    confirmar que la variante ya no los toca salvo que el
    call sea además final (contado en disparos en burbuja).
- Conductor idempotente bajo el árbol del proyecto
  (`benchmarks/torneo_calls_finales_runs/`), unidad systemd
  transitoria, parallel=1 (hay otros bancos en paralelo).

## Estado del lanzamiento (2026-12-15)

Lanzado y verificado: unidad systemd transitoria
`torneo-calls-finales-vigilancia.service` ACTIVA, conductor
idempotente corriendo (primer bloque T_SEGURO OFF b0 cerrado
rc=0 en 155.8 s bajo contención con otros cuatro bancos;
segundo bloque en curso). Comando exacto y relanzamiento en
`benchmarks/torneo_calls_finales_runs/LANZAMIENTO.md`.
Pruebas de la candidata: `tests/test_banco_torneo_calls_
finales.py` (perilla en 0.0, identidad bit a bit con margen
0.0 con y sin bandera de cierre, disparo solo en call final
— ni burbuja ni call caro sin cierre la activan; contraste
directo: el spot burbuja + caro sin cierre que la puerta
anterior foldeaba queda CALL —, sin condición de precio,
desesperación excluida, RAISE intacto, y la bandera
`es_call_final` cubriendo (A)/(B)/(C) sin cierres falsos) y
la batería vecina (puerta anterior, freno de torneo, freno
DB Hold'em, SNG all-in, F2, arnés A-186): **61 passed + 12
subtests, 0 fallos**. Humo del corredor con espía sobre la
puerta (6 SNG T_EQUILIBRADO ON): 15 oportunidades marcadas
finales, la rama evaluó en 10 y **disparó 2 veces** (river
equity 0.292 < 0.255 + 0.10 y turn 0.233 < 0.152 + 0.10,
ambas → FOLD); las demás oportunidades traían equity muy
sobre el precio o caían en desesperación (excluida). El
disparador es mucho más angosto que el de la puerta
anterior (3,892 disparos): es la consecuencia declarada de
quitar las ramas de burbuja y de precio. Estado verificado
por ejecución al lanzar: ambas perillas SNG en 0.0 en la
clase y en los perfiles vivos, freno de torneo apagado,
F2 0.20 intacto.

## Veredicto (asentado 2026-12-15, cierre 48/48)

**Integridad del cierre verificada antes de agregar**
(ojo A-197/A-198): los 48 archivos en disco coinciden
exactos con el manifiesto `torneo_calls_finales_jobs.json`
(3 perfiles × 2 brazos × 8 bloques, sin duplicados, sin
saltos); cada archivo trae `seed_base` 4,800,000, 20 SNG
en `per_sng`, sims 60, `final_extra_margin` 0.10 en ON y
0.0 en OFF, y `old_gate_margin` 0.0 en los 48. Agregación
con el agregador declarado
(`benchmarks/aggregate_torneo_calls_finales.py`, sin
desviaciones); resumen en
`benchmarks/torneo_calls_finales_runs/resumen_torneo_calls_finales.json`.

**Δ de ROI pareado por bloque (ON − OFF, puntos de ROI;
vara: firma a favor si z ≥ +1.5 y |Δ| ≥ 2; firma en
contra con la vara simétrica en negativo):**

| Perfil | ROI OFF | ROI ON | Δ ± EE | z | Veredicto |
|---|---:|---:|---:|---:|---|
| T_SEGURO | +0.288 | +0.313 | +2.44 ± 2.97 | +0.82 | NO FIRMA |
| T_EQUILIBRADO | +0.738 | +0.607 | −13.13 ± 8.23 | −1.59 | FIRMA EN CONTRA (al ras de la vara) |
| T_AGRESIVO | +0.965 | +0.918 | −4.69 ± 1.78 | −2.63 | FIRMA EN CONTRA |
| **Pooled (24 bloques)** | — | — | **−5.13 ± 3.14** | **−1.63** | **FIRMA EN CONTRA** |

**La variante NO FIRMA a favor en ningún perfil y firma
EN CONTRA en el pooled.** Quitar la rama de burbuja no
rescató a la candidata: el daño ya no viene de la burbuja
sino de los propios calls finales en EQUILIBRADO y
AGRESIVO.

**Cortes por brazo (pooled, con el detalle por perfil):**

- **Calls finales** (definición de la autopsia): OFF
  1,046 manos, neto **−82,161** fichas; ON 986 manos,
  neto **−80,641** (+1,520 pooled, pero repartido al
  revés de lo que el banco anterior sugirió):
  T_SEGURO −8,002 → +2,230 (**+10,232**, el corte sí
  mejora); T_EQUILIBRADO −40,675 → −45,859 (−5,184);
  T_AGRESIVO −33,484 → −37,012 (−3,528). La mejora del
  corte vista en el banco de autopsia (+39,867) **no se
  reprodujo** fuera de T_SEGURO: con el disparador
  aislado, el corte de calls finales empeora en dos de
  tres perfiles y el ROI pooled cae.
- **Disparos de la puerta:** 55 en total (T_SEGURO 15,
  T_EQUILIBRADO 31, T_AGRESIVO 9) sobre 948
  oportunidades marcadas finales en ON (952 en OFF) —
  el disparador angosto declarado. Solo **6 disparos
  cayeron en burbuja** (1/4/1 por perfil).
- **Control de burbuja:** la variante no tocó la rama.
  Las manos con call caro en burbuja siguen netamente
  ganadoras en ambos brazos: OFF 603 manos, **+66,810**
  fichas; ON 584 manos, **+58,403**. Decisiones de CALL
  en burbuja: 729 OFF / 700 ON. Con solo 6 disparos en
  burbuja, la diferencia del corte ON no viene de folds
  directos en burbuja sino de la divergencia de
  trayectoria tras los disparos en otras calles (cartas
  pareadas, decisiones no). Se confirma lo del banco
  anterior: los calls caros de burbuja son ganadores y
  no deben tocarse.

**Estado de perillas verificado por ejecución al
asentar:** `sng_final_call_extra_margin` = 0.0 en la
clase `HoldemPolicy` y en los tres perfiles T;
`sng_call_gate_extra_margin` = 0.0 en clase y perfiles;
freno de torneo de Hold'em apagado (`False`) en los
tres perfiles; F2 intacto en 0.20 en los tres perfiles
vivos (la clase queda en 0.0, como siempre). Nada
adoptado ni encendido; cualquier reapertura de esta
candidata es decisión nueva del Ingeniero.
