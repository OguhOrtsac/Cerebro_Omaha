# Auditoría de conexión del enchufe — 2026-11-30

Pedido del Ingeniero: «da una checada a nuestro cerebro y ve
si ya está listo para recibir la información». Verificación
por HTTP REAL contra el servidor real (puerto de prueba 8899,
bases redirigidas a /tmp; el proyecto no se tocó), con un
emisor que usa los nombres del Ingeniero (`table_id`,
`session_id`, `source_screen`) en todos los eventos.

**Resultado: 25/25 conductas correctas** (una sonda inicial
falló por un contador en el cliente de auditoría, no en el
servidor; corregida y repetida la corrida completa).

- **PLO5 normal**: snapshot con alias, mano completa, consejo
  del cerebro EN LA RESPUESTA del POST cuando el evento deja
  al héroe en turno (preflop: CALL, equity 0.39; en el flop:
  RAISE a 8.0), seq saltado rechazado sin consumirse
  (SEQ_FUERA_DE_ORDEN), duplicado idempotente, GET state y
  GET advice sanos (sin mano: `available: false` con su nota;
  el GET envuelve el consejo en `{"advice": {...}}`).
- **Bomba PLO6_DB**: los 4 posteos de 5.0 pasan y el **flop
  llega directo, sin ronda preflop** — el flujo bomba real
  entra tal cual. Consejo doble board en el ack: equity por
  board (0.615 / 0.340) y scoop (0.173).
- **Estilo pozo o fold**: el pago del pozo como `bet`/`call`
  y los boards de turn y river **sin acciones entre ellos**
  se aceptan; la mano cierra bien.

**Lo que NO está listo (declarado):**
1. El MODO pozo_fold no existe: la etiqueta `hand_kind` se
   acepta pero aún no se lee; en la decisión del pago el
   cerebro respondió como mano normal (en la prueba: FOLD;
   podría decir RAISE, que esa mesa no permite). Construirlo
   es el paso siguiente cuando el Ingeniero lo ordene.
2. La unión de varias pantallas: hoy una sesión por mesa
   (diseño en `docs/union_multialimentador.md`).
3. `source_screen` se recibe y hoy se ignora: es el campo
   de la unión.

**Cómo regresa la información**: en la respuesta del mismo
POST del evento que deja al héroe en turno (el ack trae
`advice` con equity, decisión y explicación), y por
consulta: GET /api/feed/advice y GET /api/feed/state. El
emisor no necesita canal aparte: lee la respuesta de su
propio POST.

## Addenda (misma noche) — v2.5 construida y re-auditada

Por orden del Ingeniero («empieza a construir todo lo que va
a hacer falta»), la misma noche se construyó lo que la
auditoría marcó como no listo, y se re-auditó por HTTP real
(servidor de prueba en el puerto 8899, bases redirigidas a
/tmp/audit2; el proyecto no se tocó):

- **Modo pozo_fold: EXISTE.** La mano etiquetada decide en el
  flop con la regla binaria del formato (pagar el pozo o
  foldear), con la cuenta en la explicación. Re-auditoría S3:
  frente al pago de 9.0 con un pagador antes y nadie detrás,
  el consejo del ack fue CALL 9.0 con `modo: "pozo_fold"` y
  umbral exacto 1/3 (k=2). Fuera del flop no hay consejo
  (nota de posteo forzado / cartas que se abren solas).
- **Etiquetas y regla de mesa:** `hand_kind` se lee en
  hand_start y en el snapshot; sin etiqueta manda la regla
  permanente declarada (`special_hands` con every 1) —
  re-auditoría S2: una mano sin etiqueta en mesa declarada
  toda-bomba heredó `"bomba"`. Etiqueta desconocida: corre
  como normal, crudo visible en la foto.
- **Datos lentos capturados:** player_id, stats crudas y
  status por asiento viajan en la foto (`players`) —
  re-auditoría S2 lo confirma por la red.
- **Verificación por patrón al cierre:** `pattern_check` en
  la foto; la mano pozo de S3 cerró sin alertas.
- S1 repitió la auditoría original: alias por la red,
  consejo en el ack (CALL, equity 0.39), duplicado
  idempotente, fuera de orden rechazado sin consumir.
- **Total re-auditoría: 16/16 comportamientos correctos.**
  Suite completa tras el cambio: **1285 passed, 1 skipped**
  (9 tests nuevos de la v2.5); humos 13/13.

**Sigue sin construir tras la v2.5:** la unión de varias
pantallas (una sesión por mesa todavía) — su construcción
quedó despachada a cuadrilla la misma noche, sobre el diseño
de `docs/union_multialimentador.md`, con la puerta de que la
suite existente quede verde al completo.
