# Corrección del validador pot-limit: el all-in corto ya no baja el nivel de la calle (mano 1428)

**Fecha:** 2026-12-24 · **Árbol:** clon `cerebro-validador-allin`, base `main = 3bc8576c2ca0173cad6a0ee7191f0f1b1002f765` (byte a byte el código que corre la caja; sha256 de `app_local/feed_core.py` verificado idéntico antes de tocarlo).
**Autorización:** palabra expresa del Ingeniero Hugo Ortsac, 2026-12-24 14:35 CST («Autorizo: ejecuta y aplica la corrección en el clon»).
**Estado:** aplicado y verificado EN EL CLON. Sin desplegar, sin pushear. El despliegue espera la palabra del Ingeniero.

---

## 1. El defecto

### 1.1 Lo que pasó en vivo (mano 1428, mesa 32, PLO5 cash 1/2, 2026-12-24 19:57 UTC)

El héroe (Qh Qc 9c 7d Kd) apostó **97** al bote en el flop Qd 5c 2c. Un rival (HJ) igualó **corto con 16** — su resto real era 16, pero el stack que la sesión le atribuía estaba desfasado al alza. El CO resubió a **404** y el receptor la rechazó:

> `SUBIDA_ILEGAL: Subir a 404.00 supera el máximo pot-limit del spot (242.00): bote 210.00, por igualar 16.00.`

La resubida era legal y exacta: con el nivel correcto (97), el máximo pot-limit es `97 + (210 + 97) = 404`. La acción nunca entró, la sesión se desincronizó (RESYNC fallido por mano activa) y el turno del héroe murió sin consejo.

### 1.2 Mecanismo, con líneas

El validador **no** es el defecto: `legal_limits` (`src/plo6_engine/table_session.py:644`) deriva `to_call = current_bet − street_bet` y `max_raise_to = street_bet + min(stack, call_amount + pot_after_call)`; con el estado correcto da por-igualar 97 y máximo **404 exactos**. Todas las vías de `TableSession` son seguras: `raise_to` solo sube el nivel, `call()` no lo toca, `post()` solo lo sube si la aportación lo supera, `next_street()` lo reinicia al cambiar de calle.

El defecto está en la **resincronización por monto** de la rama `call` de `_ev_action` (`app_local/feed_core.py`, línea 5017 en la base): si el monto del call no coincide con el esperado, el código suponía «se perdió una subida» y reponía el nivel como

```python
session.current_bet = snap_seat["street_bet"] + amount
```

**sin mirar la dirección de la diferencia**. Secuencia de la 1428 verificada contra `mano_acciones` de la caja:

| seq | acción | estado resultante |
|---|---|---|
| 11 | héroe apuesta 97 al bote | nivel = 97, bote = 194 |
| 12 | asiento 1 foldea (por igualar 97 ✓) | nivel = 97 |
| 13 | HJ **call 16** con por-igualar 97 (all-in corto) | el resync pisa el nivel: 0 + 16 = **16** |
| — | CO resube a 404 | el validador calcula to_call 16, máximo 242 → **SUBIDA_ILEGAL** |

El bote quedó correcto (210: el call sí sumó sus 16); lo único destruido fue el nivel de la calle. La raíz: ante un call corto legítimo, la variable desfasada era **el stack del asiento** (al alza), no el nivel — y el resync «corrigió» la variable equivocada, a la baja.

El contrato ya lo decía (`docs/enchufe.md` §5.6): en `call`, `amount` es «lo que le falta por igualar (**o todo su resto si es all-in**)». Un call menor que el por-igualar es, por contrato, un all-in corto.

### 1.3 Sitios con la misma forma

- **Línea 5017 (base)** — rama `call` en turno: el sitio que disparó en la 1428. **Corregido.**
- **Línea 4895 (base)** — call fuera de turno, misma fórmula. Su precondición de rama (solo se entra si el por-igualar del asiento es ≤ 0, es decir nivel ≤ su apuesta de calle, con amount positivo) hace que la dirección sea MAYOR por construcción: calle + amount siempre supera el nivel. **Se le aplicó la guarda explícita de la misma invariante** (solo asigna si el candidato supera el nivel vigente); comportamiento idéntico en todo estado alcanzable.
- **Línea 4882 (base)** — check fuera de turno: `current_bet = street_bet` del asiento. **NO se tocó**, por decisión razonada (§3.3).

---

## 2. La corrección aplicada

Archivo: `app_local/feed_core.py` (único archivo de producción; diff total del paquete en §5).

### 2.1 Rama `call` en turno (base 5017 → ahora ~5020–5070)

La resincronización se separa **por dirección**, comparando el monto contra el **por-igualar** (`limits["to_call"]`):

- **Monto MAYOR que el por-igualar** → el call prueba un nivel mayor (subida perdida, el caso vivo de mesa 7 del 2026-12-03): se mantiene el resync histórico — el nivel se repone como `street_bet + amount` y el stack se repone con `resync_stack`. Esta dirección solo puede subir el nivel: `street_bet + amount > street_bet + to_call = current_bet`.
- **Monto MENOR que el por-igualar (y positivo)** → all-in corto / call parcial: **el nivel de la calle no se toca**; se corrige el stack del asiento a la baja con el mecanismo existente `session.set_stack(seat, amount)` — su resto pasa a ser exactamente el monto puesto, de modo que `session.call()` cobra ese monto (queda all-in) y no el por-igualar. (`resync_stack` solo sube, nunca baja; por eso esta dirección usa `set_stack`, el punto de corrección exacta de stack vivo que ya existía.)
- **Monto ≤ 0** → no se resincroniza nada; la comprobación posterior sigue rechazando con `MONTO_NO_COINCIDE`, como antes.

Tras la resincronización, la rama recomputa los límites y verifica que el monto coincide con el nuevo `call_amount` — esa verificación queda intacta en ambas direcciones.

### 2.2 Gemela de call fuera de turno (base 4895 → ahora ~4905–4909)

El candidato a nivel se calcula igual, pero solo se asigna si **supera** el nivel vigente:

```python
_nivel_call = _money(snap_seat["street_bet"] + float(event.get("amount")))
if _nivel_call > session.current_bet:
    session.current_bet = _nivel_call
```

Por la precondición de la rama, el candidato siempre supera el nivel: la guarda es defensiva y deja la invariante explícita («el nivel de una calle nunca baja dentro de la calle») a prueba de cambios futuros en la precondición.

### 2.3 Lo que queda intacto

- Un all-in que supera el nivel vigente sí lo eleva (vía `raise_to`, sin cambios; regresión (d)).
- El reinicio del nivel al cambiar de calle (`next_street`).
- La regla de no reapertura por all-in corto (vive en `raise_to`; no se tocó).
- La dirección MAYOR del resync de call (la subida perdida de mesa 7; regresión (e)).

### 2.4 Decisión sobre la gemela de check (base 4882): NO se toca

Su asignación (`current_bet = street_bet` del que pasa) **sí** puede bajar el nivel — es su propósito declarado. No se le aplica la guarda por tres razones verificadas en el código y en los casos vivos que la motivaron:

1. **Un check no trae monto ni tiene explicación all-in.** En el juego real solo se puede pasar si no se debe nada: el evento afirma que, para ese asiento, el nivel de la sesión está rancio (una acción previa se perdió). Es la única lectura consistente; en el call corto, en cambio, existe una segunda lectura (el resto del asiento) que preserva el nivel — y es la correcta por contrato.
2. **Guardarla la convertiría en rechazo.** Con el nivel preservado, la rama principal de `check` rechazaría la acción con `ACCION_NO_COINCIDE` — reviviendo los atascos documentados del 2026-12-04 (mesa 12 mano 689: el héroe rechazado en cadena y sin consejo; mesa 20: lo mismo a un rival fuera de turno), que son exactamente el fallo que esta resincronización existe para evitar.
3. **Deja nota auditable.** Esta ruta anota `turno_resincronizado` en la bitácora con el `to_call_antes`; el resync de call de la 1428 destruía el nivel en silencio para el siguiente jugador.

Los tests que cubren esta ruta (`test_turno_atorado_heroe.py`, `test_turno_atorado_rival.py`, `test_mano659_check_con_subida.py`) pasan sin cambios.

---

## 3. Regresión

Archivo nuevo: `tests/test_validador_allin_corto_1428.py` (5 tests, arnés FeedHub como el de `test_resync_accion.py`; el spot reproduce la 1428 con sus cartas y su flop: bote preflop 97 construido con acción pot-limit legal, héroe apuesta 97, HJ iguala corto 16 con la sesión creyéndole 1976, CO resube).

| Test | Qué prueba | Sin arreglo | Con arreglo |
|---|---|---|---|
| (a) `test_a_resubida_al_bote_404_se_acepta` | raise a **404** aceptada; `legal_limits` del CO da to_call 97 y máximo **404** | **ROJO** — máximo calculado **242**, nivel destruido a 16, resubida rechazada (los números exactos del journal vivo) | VERDE |
| (b) `test_b_resubida_405_sigue_rechazada` | raise a **405** sigue `SUBIDA_ILEGAL` y el estado no se mueve | ROJO solo en la aserción de estado (el nivel quedaba en 16; el rechazo sí ocurría) | VERDE |
| (c) `test_c_tras_allin_corto_el_nivel_y_el_por_igualar_quedan` | tras el call corto: nivel 97, CO debe 97, HJ all-in (stack 0, street_bet 16), bote 210 | **ROJO** — nivel 16, CO debía 16, HJ conservaba 1960 | VERDE |
| (d) `test_d_allin_que_supera_el_nivel_lo_eleva` | all-in de 70 sobre apuesta de 40 (bajo el mínimo de resubida de 80): se permite y el nivel sube a 70 | VERDE (guarda de comportamiento intacto) | VERDE |
| (e) `test_e_call_mayor_que_el_por_igualar_sube_el_nivel` | call de 70 contra por-igualar 40 (subida perdida, mesa 7): el resync sube el nivel a 70 y el call se aplica | VERDE (guarda de comportamiento intacto) | VERDE |

Corrida sin arreglo (clon prístino): **3 failed, 2 passed** — el snapshot del fallo reproduce el journal vivo al número: `current_bet 16.0`, `max_raise_to 242.0`, `pot_total 210.0`.
Corrida con arreglo: **5 passed**.

### 3.1 Test preexistente actualizado: mesa 7

`tests/test_resync_accion.py::test_mesa7_call_que_no_coincide_se_resincroniza` afirmaba la lectura vieja del escenario «apuesta 16, call añade 10» (el nivel baja a 10). Esa afirmación **es** el defecto de la 1428 con otros números: con la corrección, el mismo escenario se lee como all-in corto — el call se aplica, el stack del asiento se corrige a 10 (cobra 10 y queda en 0) y **el nivel queda en 16**. El test se actualizó a la semántica corregida, con la justificación escrita en su docstring: el caso vivo de mesa 7, según el comentario del propio resync, fue una subida **perdida** (el call debía ser 110 — dirección MAYOR, que se conserva y queda cubierta por el test (e) del archivo nuevo). El cambio es de expectativa, no de escenario: la mano sigue y el héroe recibe consejo, como el test siempre exigió.

### 3.2 Segundo test preexistente actualizado: el refinamiento de la mano 297

La primera corrida completa con el arreglo (§4) destapó un segundo dependiente del defecto: `tests/test_raise_rival_allin.py::test_refinamiento_rival_allin_mas_otro_con_fichas_si_hay_raise` (la variante de la mano #297 donde el asiento 5 se queda vivo con fichas para que el héroe sí pueda subir en el turn). Su dato del flop traía el call del asiento 5 con `amount=168` — la resta 182 − 14 de su preflop, aritmética de total de MANO. Por el contrato (§5.6), el amount de un call es lo que el asiento **añade en la calle**: igualar la subida de 182 son 182. El 168 solo «funcionaba» porque la resincronización vieja bajaba el nivel dos veces (182→168 y 190→176, dejando incluso el `street_bet` del all-in PITBULL, 190, por encima del nivel vigente: estado corrupto que el test no afirmaba). Con la corrección, el 168 se lee como all-in corto y el asiento quedaba en 0, contra la premisa del test.

Reparación fiel a la intención del test: el dato se corrigió al contrato (call **182**, luego call **8**) y el stack esperado se recalculó: 464 − 14 − 182 − 8 = **260** (antes 274, que salía de los montos fuera de contrato). Escenario, propósito y demás aserciones intactos — incluida la de fondo: en el turn el consejo al héroe es RAISE/BET porque el asiento 5 sigue vivo con fichas. La justificación quedó escrita en el comentario del propio test. Nota: el call de PITBULL (134 que lleva su total a 190, por encima del nivel 182 — su all-in real de la mano #297) ejercita la dirección MAYOR y sigue resincronizando el nivel a 190 con la corrección, como debe ser.

---

## 4. Verificación

- **Regresión nueva:** 3 rojos sin arreglo → 5 verdes con arreglo (§3).
- **Suite completa del clon, base prístina** (mismo comando, antes de tocar código): **1029 passed, 39 subtests passed, 0 fallos** (pytest, 1171 s).
- **Suite completa del clon, con el arreglo (primera corrida):** 1 failed, 1033 passed, 39 subtests — el único fallo fue el test del refinamiento de la 297 (§3.2), cuyo dato fuera de contrato dependía del defecto; reparado el dato, los 15 tests de los archivos tocados pasan.
- **Suite completa del clon, estado final (certificación):** **1034 passed, 39 subtests passed, 0 fallos** (= 1029 de la base + 5 de la regresión nueva). Corrida en dos mitades por reemplazos de VM (unidad systemd; mitad 1: 612 passed + 39 subtests, 492 s; mitad 2: 422 passed, 680 s), mismo comando pytest sobre el árbol completo de `tests/`.
- **Humos:** 13/13 PASS (`plo6-engine/app_local/smoke_*.py`, corrida individual por script, exit 0 en los 13: cards, express, feed, mataases, mataases_practice, modes, opponents, practice, spectator, sync, tables, team, test). Como está asentado desde las adopciones del 2026-12-13, los humos verifican el árbol de plo6-engine; la suite del clon es la que cubre este árbol.
- **Diff del paquete:** `app_local/feed_core.py` (único archivo de producción), `tests/test_resync_accion.py` (expectativa de mesa 7 actualizada, §3.1), `tests/test_raise_rival_allin.py` (dato del call del asiento 5 corregido al contrato, §3.2), `tests/test_validador_allin_corto_1428.py` (nuevo). Ningún otro archivo de producción.

---

## 5. Caso (α) de `docs/REPORTE_PARA_NENA.md`: raíz DISTINTA

Veredicto de la cuadrilla anterior, confirmado contra el código en esta pasada: **no se toca**.

- (α) fue una subida legal rechazada porque el estado canónico iba **una acción atrás** (un call diferido en su slot de la unión; el bote se calculó sin esa acción). Se cerró en la ronda 4 con el invariante de orden: ningún dato público se aplica mientras un dato anterior de la misma mano siga sin aplicar.
- La 1428 no tuvo diferimiento ni desorden: la secuencia grabada está completa y en orden, el bote era correcto (210) y el invariante de orden no cubre este camino — una acción **aplicada en orden** pisó el nivel a la baja por la heurística de resync por monto.
- Misma familia (el estado canónico diverge de la realidad y muere una subida legal), **mecanismo y punto de arreglo distintos**. Queda como hallazgo separado, cerrado en su día por su propia vía.

---

## 6. Despliegue futuro y reversa

**Despliegue (cuando el Ingeniero lo ordene), por la ruta de los paquetes nº 1 y nº 2:**

1. Foto del clon a GitHub (`push-files` desde este clon, respetando los topes de la foto: ≤2000 archivos, ≤16 MiB UTF-8, sin binarios ni borrados): 4 archivos — `app_local/feed_core.py`, `tests/test_resync_accion.py`, `tests/test_raise_rival_allin.py`, `tests/test_validador_allin_corto_1428.py` — más este documento.
2. PR contra `main` (3bc8576) y fusión.
3. En la caja: `bash desplegar.sh <nuevo-main>` — su puerta de suite corre la suite completa en la caja y solo reinicia si sale `OK`.
4. Verificación post-despliegue: HEAD de la caja = nuevo main, MainPID nuevo, `/salud` 200, y grep en la caja de la guarda (`set_stack` en la rama de call de `feed_core.py`).

**Reversa:** volver la caja a `3bc8576` por la misma ruta (`desplegar.sh 3bc8576…`), o revertir la foto en GitHub y redesplegar. El cambio es de un solo archivo de producción y no toca datos ni esquema.

**Nota de riesgo del despliegue:** la corrección cambia el destino de los calls cortos en vivo: un call menor que el por-igualar ahora marca al asiento all-in (stack = monto). Si el tráfico trajera un call parcial que NO fuera all-in (fuera de contrato), el asiento quedaría marcado all-in hasta que una foto o una acción posterior reponga su stack (las rutas de post/bet/raise resincronizan el stack al alza como siempre). Es el comportamiento que manda el contrato del enchufe §5.6.
