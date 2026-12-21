# Desincronización de la pantalla de jugador3 — caza del origen (2026-12-08)

Rama `caza-desync-jugador3-2026-12-08` (desde `paquete-mejoras-2026-12-08`).
Todo en local: sin PR, sin despliegue, sin subir nada.

La cuadrilla del turno nunca mudo cerró las CONSECUENCIAS (ya no hay
turnos mudos en silencio) y declaró el ORIGEN abierto: ningún registro
decía qué corrompió la vista de jugador3 en primer lugar. Esta es la
caza de ese origen, contra la evidencia bajada de la caja
(`cerebro-turno-mudo-datos/`: bitácora del feed, historial de bugs y
copia consistente de `manos_reales.sqlite`) y contra el journal del
servicio de esa noche.

## El hecho

Sesión viva del 2026-12-08, mesa 24 (torneo PLO5, sala **15292668**).
La pantalla de jugador3 se desincronizó: su vista quedó con el bote
en 0, sus eventos fueron rechazados en cadena desde las 19:43:36 UTC,
sus cartas dejaron de fusionarse a la unión, y la mano 1059-6 (la
«924» de la base) quedó registrada como ganada por él con aportado 0.

## Línea de tiempo reconstruida (todo UTC, 2026-12-08)

Hechos verificados cruzando bitácora, historial, base de manos,
journal del servicio y `estado_mesas.json` de la caja:

- **La mesa 24 tuvo UN solo alimentador toda la noche: el
  dispositivo de jugador3 (letra A).** El censo de flujos de la
  bitácora para la mesa 24 muestra solo su flujo (las entradas de
  unión de 3 flujos —jugador1@A, jugador2@B, jugador3@C— son de la
  mesa 23, otra sesión). Sin segunda pantalla **no hay voto de
  mayoría**: cualquier divergencia de su traductor se vuelve la
  verdad canónica. Jugador1 estaba en la mesa 26 (sala 15292701,
  Hold'em, asiento 6) — su descarte de las 19:45:04 no es de esta
  mesa.
- El gameid de la sala es `YYMMDDHHMMSS-roomid-mano-mesafísica` y el
  3er segmento es el **contador global de manos de la sala**
  (verificado: sin duplicados en la base; continuo a través de sus
  cambios de mesa). Jugador3 jugó en la mesa física **5** (manos
  770–1003, asiento 6), luego en la **9** (1028–1043, asiento 2),
  luego en la **6** (1059–1078) y luego en la **8** (1098+). Su
  stack es continuo a través de las costuras: es él en todos los
  asientos.
- **19:04:29** — su dispositivo conecta; el estado persistido se
  descarta («inválido o viejo»); el traductor arranca fresco.
  **19:06:26 / 19:07:11** — snapshots retenidos (falta RoomInfo; su
  uid no está en el roster todavía). **19:07:00** — un DealerInfoRSP
  se descarta («hand_start sin snapshot previo»), pero el handler
  ya había guardado su gameid como candidato «dealer».
- **La divergencia fue crónica, no un solo golpe:** la excepción
  `InvalidCardError` («Bote y cantidad por igualar no pueden ser
  ambos 0») salta en SU flujo a las **19:10:18** (mano 786-5),
  **19:14:54** (822-5), **19:22:40** (878-5) y **19:39:57**
  (1035-9) — estados canónicos transitorios con el bote en 0 a
  mitad de mano, que luego «sanaban» (las manos quedaron completas
  en la base). La cuadrilla anterior ya contuvo la consecuencia
  (puerta `ESTADO_SIN_BOTE` + consejo de respaldo).
- **19:32:22** (mano 954-5) y **19:36:19** (987-5) —
  `SUBIDA_ILEGAL`: el receptor rechaza subidas porque su sesión
  canónica tiene la apuesta vigente en 0 (el dinero de la calle no
  está). Cada rechazo marca **RESYNC mesa 24**. La mano 954 quedó
  además grabada con un igualado de monto erróneo (asiento 1: 5,000
  donde debían ser 24,000 más): la corrupción ya estaba DENTRO del
  registro, no solo en los rechazos.
- **19:36:26** — `CIERRE_FORZADO` de la 987-5: su hand_end había
  sido rechazado y la mano seguía abierta al llegar la siguiente.
- **19:38:41 — el cambio de mesa a la física 9 y el gameid
  rancio.** Su traductor emite un `hand_start` con la mano
  **712-9** (~300 manos vieja: el contador global iba por la 1003)
  cuando la última mano canónica abierta era la 1003-5. La guarda
  de época del receptor lo rechaza (`MANO_RETROCEDIDA`) — esa
  guarda funcionó y de ese evento no hubo daño. Su traductor se
  recupera y las manos 1028/1035/1043-9 fluyen (hay consejos
  enviados 19:39:27–19:41:52).
- **19:42:36 — el quiebre persistente, mano 1059-6 (segundo
  cambio de mesa, física 6).** La mano canónica nace rota: un solo
  posteo (asiento 1, 5,000), folds de 3/4/5, una subida del asiento
  1 y los boards — sin el posteo chico, sin ninguna acción del
  héroe — y cierra con el héroe (asiento 2) **ganador +32,500 con
  aportado 0 y sin cartas**: el artefacto «ganada con aportado 0».
  La 1065-6 nace peor: **ningún posteo**; cierra forzada a las
  19:44:30 porque el bote canónico es 0.
- **La cadena de rechazos:** 19:43:36 `ACCION_NO_COINCIDE` (su
  call es check en la vista canónica: no hay nada que igualar),
  19:44:23 `SUBIDA_ILEGAL` («Todavía no hay bote»), 19:45:25
  `SUBIDA_ILEGAL` en la 1070-6 (subida por encima del máximo
  pot-limit porque en la vista canónica falta la apuesta previa),
  19:46:05 en la 1078-6 y 19:49:48 en la 1098-8 (ya en la mesa
  física 8: la divergencia lo sigue a través de los cambios).
- **Sus cartas dejaron de fusionarse desde la 1059-6:** la puerta
  registra `SIN_CARTAS_DEL_HEROE` en 1059-6, 1065-6, 1070-6 y
  1078-6 (`cartas_fusionadas: []`, `cartas_primario: 0`). Y a las
  19:43:23 su propio traductor descarta una acción suya retenida
  «sin hero_cards al cerrar la mano»: en su traductor, las cartas
  de la 1043-9 nunca se emitieron como evento `hero_cards` (la
  canónica las tenía por otra vía de su mismo flujo).
- **El resync no puede curar a mitad de mano:** los intentos de
  19:44:06 y 19:44:21 devuelven «no (mano activa)» — la maquinaria
  se niega a resincronizar con la mano abierta, y entre manos le
  pide la foto al MISMO traductor divergente. La divergencia
  sobrevive 4+ manos y dos cambios de mesa más.

## Hipótesis probadas

### H1 — Un candidato rancio a hand_id disparó el hand_start de la 712-9: **MECANISMO PROBADO en el arnés**

El traductor elige el hand_id por prioridad `dealer > table >
hands_info`. Los candidatos «dealer» y «table» los sobrescribe el
tráfico vivo de cada mano; el de «hands_info» solo lo sobrescribe
el HISTORIAL, y el código hacía esto con **cada** entrada de la
lista de `HandsInfoRSP`: la última sobrescribía a las demás, con
un docstring que afirmaba sin verificar que «la última es la mano
más reciente». Si PPP devuelve la lista de la más reciente a la
más vieja, el candidato termina siendo **la mano más vieja de la
página**.

Reproducción en el arnés local (contra el código original, sonda
de esta caza): tras jugar la mano 1003, se alimenta un
`HandsInfoRSP` con la lista `[1028, 1003, 712]` (de reciente a
vieja) y un `RoundStartBRC`: el candidato queda en la **712** y el
traductor **emite el hand_start con el gameid rancio** — la firma
exacta de las 19:38:41 (un hand_start retrocedido emitido por la
vía RoundStartBRC tras un cierre con WinnerRSP, que es cuando los
candidatos «dealer»/«table» están vacíos y manda el historial).

Lo que NO se puede probar con la evidencia que sobrevive: que ESE
paquete concreto fuera el gatillo en vivo (los registros guardan
los descartes y rechazos, no el tráfico aceptado ni los valores
de los candidatos). Las dos fuentes posibles del 712-9 eran el
historial (esta) o el DealerInfoRSP descartado de las 19:07:00
(cuyo gameid tampoco quedó registrado; pero ese candidato se
consume/sobrescribe con el tráfico vivo y no sobrevive hasta las
19:38:41 como «dealer»). El arreglo cierra la clase entera, no
solo la fuente sospechada.

### H2 — Sin voto: la mesa era de un solo alimentador: **PROBADA (condición)**

Verificada por censo de flujos (arriba). No es la causa, es el
amplificador: con tres pantallas, la unión habría votado sus
eventos divergentes; con una, su traductor ES la mesa.

### H3 — El snapshot de resync envenena la sesión canónica: **DESCARTADA en su forma simple**

En código (verificado): los snapshots del traductor CC viajan con
`hand=None` — el `_resync_snapshot()` del traductor solo actúa
entre manos y el `_ensure_snapshot` clásico nunca lleva bloque de
mano (el único snapshot con bloque es el de promoción a doble
board, que no aplica a esta mesa PLO5 sencilla). Un snapshot sin
mano REINICIA la sesión del receptor, no la reconstruye con bote
0. La forma que sí queda en pie es más débil y ya estaba contenida
por la cuadrilla anterior: reaperturas/reconstrucciones de la
sesión a mitad de mano dejan estados transitorios sin posteos
(las excepciones de bote 0 de las 19:10–19:39).

### H4 — Su traductor nunca abrió localmente las manos de la mesa física 6: **NO SOSTENIDA**

El journal no trae descartes «sin mano activa» de su dispositivo
en la ventana, y su traductor sí emitió el hand_start y parte de
los eventos públicos de la 1059-6. Lo que sí está probado es el
resultado: su flujo entregó una versión parcial de esas manos
(faltan posteos y acciones, sobran boards) y ninguna de las dos
capas lo detectó como «estructura rota» — los rechazos se
registraron uno a uno, pero nadie contó que la mano grabada era
inválida.

### Descartes adicionales (verificados)

- **Renovación de sesión por letra:** su letra fue A toda la
  noche; no hubo renovación. Descartada.
- **Confusión con jugador1:** su descarte de las 19:45:04 es de la
  mesa 26 (Hold'em). Descartada como parte de este hecho.
- **La unión de 3 pantallas fallando:** en esta mesa no existió
  unión multialimentador. Descartada.

## Causa raíz (en una línea)

El traductor de su pantalla confiaba en candidatos a hand_id sin
ninguna comprobación de frescura — el de historial se quedaba con
la última entrada de la lista, fuera la más vieja — y en una mesa
de UN solo alimentador esa divergencia no tenía voto que la
frenara: el gameid rancio se emitió (19:38:41) y, desde el
siguiente cambio de mesa, su flujo parcial (sin posteos, sin sus
cartas) se volvió la verdad canónica sin que ninguna capa
detectara la estructura rota ni el resync pudiera curarla a mitad
de mano.

## Arreglo (en esta rama)

1. **Candidato de historial monótono** (`cc_ingest`): el
   candidato «hands_info» nunca retrocede dentro de la misma
   sala — manda el seq mayor de la lista, venga en el orden que
   venga (`_registra_candidato_historial`, usado por `HandsInfo`
   y `HandsInfoRSP`). El docstring que afirmaba el orden sin
   verificar quedó corregido.
2. **Guarda de época EN ORIGEN** (`cc_ingest._start_hand`): el
   traductor recuerda el mayor nº de mano abierto en la sala
   (`_seq_max_mano_sala`, se reinicia al cambiar de sala) y se
   niega a emitir un hand_start por debajo de él: registra el
   descarte con la procedencia completa y el incidente
   `MANO_RETROCEDIDA_EN_ORIGEN` en el historial. La guarda del
   receptor sigue existiendo; ahora el síntoma ni siquiera sale
   de la pantalla.
3. **Alarma de estructura rota en el receptor**
   (`feed_core._ev_hand_end` + código `MANO_ESTRUCTURA_ROTA` en
   el historial): si una mano cierra otorgando el bote a un
   asiento con aportado 0 según la sesión canónica, queda
   registrado en el historial y en la bitácora. Es detección —
   el cierre procede igual (la mano terminó en la realidad;
   bloquearlo repetiría el atasco de 2026-12-03). La mano 1059-6
   habría saltado esta alarma la misma noche.

## Instrumentación que queda puesta (la trampa)

Lo que faltó en vivo para cerrar el gatillo exacto, implementado
y probado:

- **Procedencia de cada hand_start**: una línea por mano en el
  journal con el candidato ganador y el dict completo de
  candidatos («hand_start … desde el candidato «X» (candidatos:
  {…})»). La próxima vez, el origen de un gameid rancio se lee en
  una línea, sin reconstruir paquetes.
- **Cartas que mueren sin emitirse**: si una mano cierra con las
  cartas del héroe retenidas y nunca emitidas
  (`hero_cards_sent=False`), el journal lo dice con el hand_id; y
  si un WinnerRSP sin mano activa descarta cartas retenidas,
  también queda línea. Era la firma de la era −6 (la unión sin
  cartas mano tras mano) y moría en silencio.
- **La alarma estructural** del punto 3: convierte la corrupción
  silenciosa de la base en un incidente fechado en el historial.

Lo que sigue sin existir (declarado): registro del tráfico
ACEPTADO paquete a paquete del traductor — con él, el gatillo
exacto de la 712-9 habría quedado probado y no solo el mecanismo.
Se deja como está a propósito: el volumen en vivo es alto y las
tres líneas nuevas cubren las tres preguntas que esta caza no
pudo responder (¿de dónde salió el hand_id?, ¿dónde se perdieron
las cartas?, ¿la mano grabada era válida?).

## Verificación

- `tests/test_desync_jugador3.py` (nuevo, 4 pruebas):
  - la secuencia del arnés (mano legal con gameids de la sala →
    historial en orden reciente→vieja → RoundStartBRC) abre la
    mano correcta (1028) y NO la rancia; forzando el candidato
    rancio a mano, la guarda de época lo contiene en origen y el
    incidente queda en el historial;
  - contra el código ORIGINAL, la misma secuencia deja el
    candidato en la 712 y EMITE su hand_start (reproducción de la
    firma, sonda de esta caza);
  - las cartas retenidas nunca emitidas dejan su línea al cerrar;
  - la alarma del receptor salta con la firma de la 1059-6
    (ganador con aportado 0, snapshot con bloque de mano) y NO
    salta en el control (ganador que sí aportó).
- Suite completa del frente: **844 passed, 12 subtests
  passed** (los 840 del paquete + las 4 nuevas de esta caza;
  cero regresiones), corrida con el `.venv` del proyecto y
  `PYTHONPATH=src` sobre esta rama.

## Anomalía

Registrada como **A-166** en `docs/anomalias.md` (registro del
proyecto en plo6-engine, donde viven A-159…A-165 de este mismo
incidente y sus cuadrillas).
