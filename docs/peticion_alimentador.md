# LA PETICIÓN — todo lo que el cerebro necesita de tu alimentador

**Documento único acordado con el Ingeniero Hugo Ortsac,
2026-11-30.** Consolida en una sola petición todo lo hablado esa
noche: lo que el cerebro consume en vivo, cómo se unen los
flujos cuando hay varias pantallas, los datos de los jugadores
para la base propia y el historial de manos. El contrato
técnico fino (validaciones, errores, ejemplos ejecutables)
sigue en `docs/enchufe.md`; el mapeo campo a campo, en
`docs/mapeo_campos_cerebro.md`; el diseño de la unión, en
`docs/union_multialimentador.md`. Esta petición manda como
lista de trabajo.

---

¿Sabe qué, Ingeniero? Para que mi cerebro funcione necesito
estas cosas:

## Parte 1 — La mesa y la mano en vivo (sin esto no hay consejo)

1. **Qué mesa es**: la variante (`PLO5`, `PLO6`, `PLO5_DB` o
   `PLO6_DB`), si es cash o torneo, y las ciegas **en fichas**
   (la chica y la grande). Sin pesos, sin moneda: una ciega es
   una ciega en cualquier mesa.
2. **Quién está sentado**: cada asiento ocupado con su stack
   y la identidad de su jugador — `player_id` (el ID de la
   sala) y su apodo. El ID es la identidad; el apodo, un
   atributo.
3. **Quiénes somos**: de los sentados, quién es «yo» (el de
   esta pantalla), quiénes son compañeros y quiénes rivales.
4. **El botón de cada mano**: de ahí salen las posiciones.
5. **Mis cartas** — las del jugador de esta pantalla — antes
   de su primera acción de la mano (un posteo de ciega también
   cuenta como acción suya).
6. **El board, calle por calle**, solo las cartas NUEVAS de
   cada calle; en doble board, los dos boards por separado y
   en el orden en que la mesa los muestra.
7. **Todas las acciones, en el orden de la mesa**, una por
   turno, posteos de ciegas y antes incluidos, con el monto
   así: al igualar, **lo que se añade**; al apostar o subir,
   **el total de la calle**; al postear, **lo que se pone**;
   fold y check sin monto. De esta secuencia el cerebro saca
   el bote, lo que hay que igualar, el conteo de subidas, si
   le volvió resubida y cuánto lleva invertido cada quien.
8. **Quién ganó** al cerrar la mano, para que los stacks
   queden bien para la siguiente. Si en el showdown se
   enseñan cartas de rivales, mándelas también: no cambian el
   consejo de esa mano, pero alimentan el historial.

**Cartas** en formato de dos caracteres: rango (`2`–`9`, `T`,
`J`, `Q`, `K`, `A`) + palo (`s` picas, `h` corazones, `d`
diamantes, `c` tréboles). **Montos** en fichas de la mesa, con
decimales; en la frontera no se convierte nada a ciegas.

## Parte 2 — Cómo llega (la disciplina del flujo)

9. Cada alimentador **abre con la foto completa** (el
   `snapshot`: descriptor, elenco con stacks e identidades, y
   la mano completa si hay una en curso). Tras cualquier
   desfase, se resincroniza igual: la foto manda.
10. Una **sesión estable** por mesa y una **secuencia** que
    empieza en 1 y sube de 1 en 1, sin saltos. Reenviar el
    mismo número es seguro: no se aplica dos veces.
11. Todo llega por HTTP/JSON al programa
    (`POST /api/feed/event`, puerto 8765 o el de la copia),
    un evento por petición, con la mesa en modo `externa`.

## Parte 3 — Cuando somos varios (la unión la hago yo)

12. **Todos reportan todo.** Cada pantalla manda el flujo
    completo de su jugador (acordado el 2026-11-30: el
    reportero único es un punto único de error y de falla;
    la redundancia es la verificación).
13. **El mismo ID de mesa** en todos los flujos de esa mesa:
    con él agrupo — todos los «yo» de ese ID son compañeros.
14. **El mismo identificador de mano** en los tres flujos,
    para emparejar la misma mano entre pantallas.
15. **Una referencia común de asientos**: el número fijo de
    asiento del sitio, o la identidad de cada jugador (ID +
    apodo), que se ve en todas las pantallas. Si cada pantalla
    numera desde su vista, no hay unión posible.
16. Lo público (acciones, board, botón, stacks) me llega
    repetido de cada pantalla y **yo verifico que coincida**:
    con dos que coincidan, el dato queda confirmado; el flujo
    que discrepe se marca y resincroniza con su foto.

## Parte 4 — Los jugadores (la base propia)

17. **Todos los IDs y nombres** de los jugadores que se
    sienten, para guardarlos en nuestra base de rivales y
    generarles perfil.
18. **Todo lo que el perfil de cada jugador enseñe** en la
    pantalla: el VPIP (% de manos que juega), el PFR o % de
    subidas, y las situacionales que aparezcan — fold a
    3-bet, c-bet, fold a c-bet, % de 3-bet, las que haya.
19. Cada estadística viaja **tal cual la muestra la sala**,
    con la etiqueta de la sala y **el número de manos que la
    respalda** si la pantalla lo enseña. Sin ese denominador
    no sé cuánto fiarme. El extractor no interpreta ni
    renombra: el mapeo a mis campos lo hago yo.
20. **El estado de cada asiento**: conectado, desconectado,
    sentado fuera. Un asiento desconectado no actúa: no lo
    cuento como rival vivo ni espero su turno.

## Parte 5 — El historial (la versión alta del cerebro)

21. **El flujo completo de cada mano** que se juegue en las
    mesas alimentadas: queda grabado en la base de manos
    reales del programa, mano por mano, jugador por jugador.
22. De ese historial salen los **perfiles propios**: cómo
    juega cada quien según nuestras definiciones, incluyendo
    lo que la sala nunca muestra — cómo jugó contra nosotros
    y qué enseñó en los showdowns. Es la base para que el
    cerebro lea a cada rival desde SU historial y no contra
    un jugador promedio. El historial no se puede reconstruir
    después: se captura desde el primer día.
23. Fuente práctica de manos ya jugadas: el **historial /
    repeticiones de la propia sala**. Todo lo que ahí se
    enseñe sale con las etiquetas de la sala, como manda el
    punto 19.

## Lo que NO pido

- Pesos, moneda ni precio por ficha: nada.
- Las cartas de los rivales que no se enseñan: por diseño
  son desconocidas; el cerebro simula contra rangos.
- Que el extractor interprete, resuma o «traduzca» datos:
  manda lo que la pantalla dice; el juicio lo pongo yo.

---

*Con esto, del resto — validar, unir, seguir la mano,
calcular el consejo, guardar la bitácora y construir los
perfiles — se encarga el programa.*

## Parte 6 — Tipos de mesa especiales (platicado por el Ingeniero, 2026-11-30)

Dos formatos que aparecen en sus mesas y que el flujo debe
IDENTIFICAR, porque el cerebro juega distinto en cada uno:

- **Mesa bomba**: todos pagan la ciega grande multiplicada
  (3, 5 o hasta 10 veces, lo que diga la mesa), cada mano o
  cada ciertas manos, y se va directo al flop, sin preflop.
  Después, póker normal. Es el frente ya firmado del sistema
  (defaults bomba): el cerebro ya conoce ese mundo — bote
  grande, SPR corto — y los posteos llegan como acciones
  `post`, como siempre.
- **Pozo o fold**: también periódica (cada 5, cada 10 manos
  — es por MANO, no por mesa). Reglas CONFIRMADAS por el
  Ingeniero (2026-11-30): solo hay dos momentos de dinero.
  (1) Preflop: todos meten la misma cantidad (p. ej. 5 veces
  la ciega grande). (2) En el flop: **pagar lo que hay en el
  pozo, o foldear** — una sola vez. Después de que todos
  pagan o foldean, el turn y el river **se abren solos**, sin
  apuesta. No hay más decisiones en la mano. Para el cerebro
  es un MODO NUEVO con UNA sola decisión (la del flop):
  binaria, equity contra el precio. La cuenta de esa decisión:
  pagas P (el pozo) por un pozo final de (k+1)·P si pagan k
  jugadores en total, así que la equity de equilibrio es
  1/(k+1) — con 2 pagando, 33%; con 3, 25%; y cada jugador
  que pague detrás de ti abarata tu precio. En eventos del
  contrato no pide nada nuevo: el primer pagador del flop
  llega como `bet` por el monto del pozo y los demás como
  `call`; el turn y el river llegan como eventos `board` sin
  acciones entre ellos.

**La etiqueta es por mano, no por mesa**: estos formatos caen
cada N manos DENTRO de una mesa normal. El emisor debe marcar
el tipo en el `hand_start` (propuesta de campo, adaptable
como los alias: `hand_kind`: `"normal"` / `"bomba"` /
`"pozo_fold"`). Sin la etiqueta, una mano de pozo o fold se ve
como una mano normal rara y el cerebro podría aconsejar una
subida que la mesa no permite.
