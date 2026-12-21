# A-186 — Arnés pareado sin cascada de semillas

**Fecha:** 2026-12-11  
**Árbol:** `cerebro-paquete2`, rama `paquete-mejoras-2026-12-08`, todo en local.  
**Alcance:** solo medición. No se cambió estrategia, perilla ni default; no se
re-corrió ningún banco grande, no se adoptó ni se rechazó ninguna perilla y no
se desplegó nada.

## Causa

En el cribado BTN PLO5 las cartas se repetían entre brazos, pero el ruido no:

1. `_decision_seed` sumaba `_decision_seq`, un contador global del bloque.
2. Cada perfil PPL llevaba un `Random` secuencial durante todo el bloque.
3. Al revisar todos los modelos apareció la misma familia en Hold'em cash,
   torneo Omaha, SNG Hold'em, roster y Mata Ases. En Mata Ases era más ancha:
   un RNG compartido alimentaba mazo, respaldo, política simple y voto; el
   cerebro, v3, rivales y capas de lectura/farol también tenían corrientes o
   contadores de bloque. Por eso, tras una decisión distinta, incluso mazos
   futuros podían depender de la historia.

Caso fundador: BTNP03, que solo podía morder en BTN, produjo 334 manos
distintas contra BASE; en Cash bloque 3 fueron 145, de ellas 116 no-BTN.

## Diseño

`src/plo6_engine/semillas.py` concentra una sola disciplina:

- `mezclar_semilla(base, *identidad, dominio=...)`: BLAKE2b estable entre
  procesos, sin `hash()` de Python; dominios separados para mazo, cerebro,
  perfil, voto y cada capa auxiliar.
- Semilla de decisión pura:
  **base + mano + calle + asiento + ordinal de ese asiento en esa calle**.
  `OrdinalesDecision` solo cuenta dentro de `(mano, calle, asiento)` y se
  limpia por mano. Dos decisiones del mismo asiento/calle no comparten semilla.
- RNG de perfil resembrado por **base + mano + asiento**. Dentro de una mano
  puede consumir lo que su lógica pida; la siguiente empieza siempre igual en
  ambos brazos.
- Mazo puro por **base + mano** en Omaha cash, Hold'em cash, torneo Omaha y
  Mata Ases. El SNG ya lo hacía así.
- Estimaciones cacheadas de Mata Ases se siembran desde su clave completa y
  número de simulaciones: acertar o no la caché ya no cambia el resultado.
- La memoria de escalada de rivales Mata Ases incluye mano y asiento; unas
  cartas repetidas no heredan estado de otra mano.
- Sin vista de mesa, el cerebro Mata Ases deriva su semilla del estado completo,
  nunca de llamadas anteriores.

Límite declarado: una política externa arbitraria inyectada por un corredor
nuevo todavía podría traer su propio RNG de bloque. Las políticas y perfiles
del árbol vigente ya no lo hacen; todo corredor nuevo debe usar la identidad de
la vista o `semillas.py`.

## Archivos

- Nuevo: `src/plo6_engine/semillas.py`.
- Mesas/arneses: `src/plo6_engine/table.py`, `holdem_table.py`,
  `tournament.py`, `mataases_table.py`, `benchmarks/holdem_sng.py`,
  `benchmarks/run_shanky_bench.py`.
- Perfiles: `src/plo6_engine/ppl.py`, `holdem_profiles.py`, `roster.py`,
  `app_local/holdem_model_core.py`.
- Mata Ases: `mataases_brain.py`, `mataases_v3.py`, `mataases_rivals.py`,
  `mataases_team.py`, `mataases_seen.py`, `mataases_draw_read.py`,
  `mataases_bluff_read.py`.
- Regresión: `tests/test_arnes_semillas_a186.py`.
- Se preservó el arreglo A-183 de all-in en `benchmarks/holdem_sng.py`, su
  regresión y todos los archivos/JSON del cribado BTN. La única adaptación en
  la regresión A-183 fue la firma nueva `new_hand(hand_no, seat)` de su doble.

Los RNG que quedan dentro de simuladores/lecturas son locales a una llamada y
nacen de una semilla ya pura. Las secuencias de protocolo CC/feed no alimentan
bancos y no se tocaron.

## Pruebas por ejecución

### Caso real que exhibió A-186

Se re-ejecutó únicamente Cash bloque 3 del cribado existente, 480 manos,
semilla 1261003, configuración A, 60 simulaciones, BASE contra BTNP03
(`BTN +0.03`, conservando SB/BB `+0.03` en ambos brazos según el diseño):

- Antes: **145 manos distintas, 116 no-BTN**.
- Después: **1 mano distinta de 480; 1 BTN y 0 no-BTN**.
- La única distinta fue el índice 444, BTN: BASE −10.5 bb, BTNP03 −2.0 bb,
  ambas con showdown. Hay 80 manos por posición.
- Esto es prueba del arnés, no una re-medición del cribado ni un veredicto
  sobre BTN: no se corrieron los otros bloques/perfiles.

### Regresión permanente

`tests/test_arnes_semillas_a186.py` (6 pruebas):

- 2,400 identidades de spot producen 2,400 semillas distintas; acciones en
  otras manos/calles/asientos no mueven el ordinal propio.
- Mesa cash completa controlada, 120 manos, perfiles que consumen cuatro
  sorteos por decisión y candidato que fuerza otra conducta solo en BTN:
  **13 manos distintas, las 13 BTN, 0 no-BTN**. Se comparan deltas de los seis
  asientos, pagos y showdown, no solo el neto del héroe.
- Misma configuración dos veces, 60 manos: identidad exacta.
- Perfil tras consumir 500 sorteos en una mano anterior: su corriente de la
  mano 17 es idéntica a la de un perfil fresco.
- SNG persistente: tras 600 decisiones previas, la semilla del mismo spot de
  la mano 5 es idéntica a la de un motor fresco.
- Guarda de código contra el regreso de `_decision_seq` o del contador de
  llamadas del roster en `src/` y `benchmarks/`.

### Estado persistente: qué cascada sí es legítima

En cash con stacks reiniciados, la identidad de manos no afectadas debe ser
exacta y así quedó probada. En torneo Omaha, SNG Hold'em y Mata Ases una mano
cambiada puede cambiar legítimamente stacks, eliminados, niveles por mano,
bote acumulado, continuación y asientos vivos; exigir resultados futuros
idénticos sería falso. Lo corregido y probado es que, para la misma identidad
de mano/calle/asiento/ordinal, mazo y ruido ya no dependen de cuántas acciones
hubo antes. La divergencia futura restante es estado del formato, no semillas.

## Suite y humos

- **Suite completa de `cerebro-paquete2`: 863 passed, 10 subtests passed**
  en 268.89 s (`PYTHONPATH=src`, `.venv` del proyecto, `pytest tests/ -q`).
  Cierra contra la ronda integrada anterior: 856 + 1 regresión A-183 + 6
  regresiones A-186.
- **Humos del proyecto: 13/13 PASS en 33 s** (cards, express, feed, mataases,
  mataases_practice, modes, opponents, practice, spectator, sync, tables,
  team y test). Salvedad de siempre, no escondida: viven en
  `plo6-engine/app_local/` porque `server.py`/`sync_core` no están versionados
  en Cerebro_Omaha; prueban el programa de origen, no sustituyen la suite de
  esta rama.

## Alcance histórico honesto

La corrección vive en el árbol vigente `cerebro-paquete2`. Clones y copias
históricas (`plo6-engine`, `cerebro-freno-b`, `cerebro-fuga`, `cerebro-f2`,
`cerebro-paquete`, contrafactuales viejos y `dist-servidor`) todavía contienen
arneses anteriores: no deben usarse para firmar bancos nuevos.

### Bajo salvedad en principio

Todo Δ **pareado** anterior cuyo pareo dependiera de repetir cartas en estos
arneses, porque el ruido posterior a la primera divergencia no era el mismo y
un error estándar mano a mano podía tratar cascada correlacionada por bloque
como independencia:

- Omaha cash/Shanky y doble board sobre `table.py` + PPL: cribado BTN,
  freno de resubida SUELTO, fuga/ciega chica, afinaciones y comparaciones de
  perfiles/clones corridas así.
- Hold'em cash sobre `holdem_table.py` o el laboratorio Shanky: cara a cara
  Shapeshifter y banco F2 de descuento por compromiso de stack. Sus efectos
  grandes no quedan automáticamente refutados, pero la precisión pareada y
  los cortes por posición no son prueba limpia para adoptar sin re-medir.
- Torneo Omaha sobre `tournament.py`.
- SNG Hold'em sobre `holdem_sng.py`, incluido el banco del freno de torneo;
  ahí además existía cascada legítima de stacks, ahora separada del ruido.
- Mata Ases sobre `mataases_table.py` y sus políticas/capas: salvedad más
  ancha, porque el RNG compartido podía mover hasta el mazo futuro.
- Roster y contrafactuales históricos con contador global o RNG de bloque.

«Bajo salvedad» no significa «resultado contrario» ni permite cambiar un
veredicto desde este documento. Significa que una firma, un daño o un corte
por segmento que se quiera usar para adoptar debe re-medirse en el arnés
corregido, con series y tamaño decididos antes de correr.

### No quedan bajo esta salvedad por sí mismos

- Pruebas unitarias y baterías deterministas de spots con semilla fija.
- Equity exacta y cálculos sin Monte Carlo de bloque.
- Autopsias descriptivas de manos reales o de un solo brazo, en cuanto
  describen esa muestra; si de ellas se leyó un Δ pareado entre brazos, ese Δ
  sí entra en la salvedad.
- Arreglos de seguridad/protocolo verificados por comportamiento
  (turno nunca mudo, desync, A-183), que no dependen de precisión pareada.
- Bancos cuyos brazos nunca divergieron en número de acciones o que sembraran
  cada spot/mano de forma pura demostrable; eso debe probarse banco por banco,
  no presumirse.

## Espera palabra del Ingeniero

Qué bancos re-medir y en qué orden; en particular, cualquier firma que se
quiera usar para encender F2, frenos, Shapeshifter como base, BTN o capas de
Mata Ases. Nada adoptado, nada desplegado.
