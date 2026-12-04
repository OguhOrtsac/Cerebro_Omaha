# Mesas dinámicas: la mesa y la letra nacen del primer avistamiento

Hasta la v2.12 las mesas se creaban a mano antes de jugar y la
letra se asignaba en el login, en el orden en que los jugadores
se conectaban. Eso no escala: las mesas de la sala son de 5, 6
o 7 jugadores, con variantes y ciegas distintas, y nadie las
puede pre-crear todas. Desde la v2.13 el cerebro CREA la mesa
cuando el alimentador la ve por primera vez, y la letra se
asigna en ese primer avistamiento, en orden de llegada por
mesa. El login solo autentica.

## La huella: SOLO el roomid

La huella que agrupa las pantallas que miran LA MISMA mesa es
el **`RoomInfo.roomid`** (entero, campo protobuf 1), el id de
mesa que el alimentador ya lee hoy (`table_from_records()`).

El `clubid` NO forma parte de la huella: en PPPoker los
jugadores pueden entrar a la MISMA mesa desde clubes
distintos, así que el clubid partiría una mesa en varias — dos
pantallas en la misma mesa entrando por clubes distintos
recibirían huellas distintas y cada una sería A en su propia
mesa, en vez de A y B en la misma. (Corrección del Ingeniero,
2026-12-01; la APK actual ya se comporta así: quienes entran
por clubes distintos se ven en la misma mesa.)

- `TableStatus.tid` (entero, campo 10) es la comprobación en
  vivo: si el snapshot trae `tid` y no coincide con el
  `roomid`, la respuesta lleva el aviso `TID_NO_COINCIDE` y la
  huella sigue siendo el roomid (se avisa, no se asume nada).
- El `PPPPackage.table_id` del cable NO llega por el canal
  actual del log (17770), así que no se usa.
- No existe ningún campo llamado `tableId` ni «ID mesa» con
  ese nombre literal.

Forma canónica: el texto del roomid (p. ej. `"101"`).

## El flujo

```
Jugador hace login (solo autentica, sin letra)
  -> se sienta en una mesa -> el alimentador manda su snapshot
     con table_key (la huella) + variante + ciega + asientos
  -> el cerebro busca la huella:
     - no la conoce y el evento es un snapshot:
       CREA la mesa (variante, ciega, nº de asientos del
       descriptor; fuente externa ACTIVA desde que nace) y
       el jugador recibe la A
     - la conoce: el jugador recibe la primera letra libre
       en esa mesa (B si ya hay A, C si ya hay A y B)
     - otra huella: OTRA mesa, con su propia A (jugando
       individualmente)
  -> la respuesta del POST dice: su letra, la huella, el nº
     de mesa del programa y si la mesa se acaba de crear
```

El alimentador firma el primer snapshot con su **usuario**
del panel (`source_screen: "jugador1"`): es lo único estable
que tiene antes de tener letra. El servidor lo traduce a su
letra antes del candado, así que el candado, la unión, el
consejo y el puente CC siguen viendo letras como siempre. La
respuesta le dice su letra; a partir de ahí puede firmar con
la letra o seguir firmando con su usuario (el servidor la
traduce igual). Un `source_screen` que ya es letra no se toca.

## El snapshot con huella

Campos nuevos, todos opcionales (sin ellos, el camino de
siempre con mesas precreadas sigue funcionando):

| Campo | Qué es |
|---|---|
| `table_key` | La huella: el roomid (entero `101`, texto `"101"` u objeto `{"roomid": 101}`). Un `clubid` que venga en el objeto se ignora. Alias: `huella`. También vale el campo suelto `roomid`. |
| `tid` | Opcional: el `tid` de `TableStatus`, comprobación en vivo. Si difiere del roomid, aviso `TID_NO_COINCIDE` en la respuesta (sin tumbar el evento). |
| `num_seats` | Opcional: nº de asientos físicos de la mesa (de 5 a 9). Si no viene, se infiere del asiento ocupado más alto, con suelo 5. |

El primer snapshot de una mesa nueva DEBE traer variante y
ciega grande (son los datos con los que nace la mesa); sin
ellos, `DESCRIPTOR_INVALIDO`.

## La respuesta del primer avistamiento

Además de lo de siempre (`ok`, `applied`, `table`, `state`,
`advice`), la respuesta del POST lleva:

| Campo | Qué es |
|---|---|
| `letra` | Su letra en esta mesa (`"A"`, `"B"`, `"C"` o `null` si las tres están ocupadas). |
| `table_key` | La huella canónica (p. ej. `"101"`), solo si el evento la traía. |
| `mesa_creada` | `true` solo cuando el snapshot acaba de crear la mesa. |
| `avisos` | Lista de avisos (p. ej. `TID_NO_COINCIDE`); no tumban el evento. |

El nº de mesa del programa (`table`) es el que el alimentador
usa en los eventos siguientes de esa mano, como siempre.

## Mesas de 5 a 9 asientos

Cada mesa lleva su `num_seats` (de 5 a 9) y su `huella` (o
`null` en las creadas a mano). Las posiciones del héroe para 7
jugadores son BTN, SB, BB, UTG, MP, HJ, CO; para 8 se añade
UTG+1, y para 9 MP+1. El motor, la
unión y el panel son agnósticos al nº de asientos: la mesa de
9 se juega entera, con consejo, como una de 6 (probado: mano
Hold'em en mesa de 9 con héroe en el asiento 6, consejo
disponible al volverle el turno).

El simulador local de torneos (`tournament.py`) sigue siendo
de 6 asientos: no es el camino del feed y no se tocó.

## Errores nuevos

| Código | HTTP | Causa |
|---|---|---|
| `HUELLA_INVALIDA` | 400 | La huella no es el roomid (texto con `:`, cero o negativo, dos huellas distintas en el mismo evento…). |
| `HUELLA_NO_COINCIDE` | 409 | El evento trae huella Y nº de mesa y no coinciden: la huella manda. |
| `MESA_NO_EXISTE` | 404 | Un evento que no es `snapshot` trae una huella que aún no se ha visto: el flujo debe abrirse con un `snapshot`. |

## El crecimiento de la mesa (regla v2.13)

La mesa se define por su nº de ASIENTOS físicos (de 5 a 9),
no por cuántos jugadores hay sentados (decisión del
Ingeniero, 2026-12-01): un jugador puede llegar el primero y
esperar a que lleguen más. Dos caminos, en este orden:

1. **El snapshot ya trae la capacidad.** El primer snapshot
   declara `num_seats` (el `seatNum` de la sala, que el
   alimentador ya manda) y la mesa NACE con esa capacidad,
   aunque solo haya 2 ocupados: llegar primero y esperar a
   que lleguen más ya funciona. Un snapshot posterior que
   declare una capacidad mayor también crece la mesa (aunque
   el asiento nuevo aún esté vacío).
2. **Regla de la unión: solo añadir asientos es un cambio de
   elenco, no una mala lectura.** Un snapshot posterior cuya
   parte pública difiere de la ya aplicada SOLO por añadir
   asientos SE APLICA y la mesa crece. «Solo añadir»
   significa, con precisión (`snapshot_is_roster_growth` en
   `app_local/feed_union.py`):
   - mismo descriptor: variante, boards, formato, sb, bb y
     `special_hands` idénticos;
   - mismo elenco: cada asiento ya aplicado sigue presente
     con el MISMO nombre (la identidad de un asiento es su
     nº + su nombre);
   - solo asientos NUEVOS añadidos: al menos uno más que
     antes, ninguno quitado, ningún nombre cambiado.
   - Lo que NO se compara: los stacks y la mano. La huella
     pública SÍ los incluye, pero cambian durante el juego:
     un snapshot posterior a una mano trae stacks distintos
     aunque el elenco sea el mismo. El `kind` tampoco se
     compara: la huella lo excluye por diseño (cada pantalla
     llama «yo» a SU asiento; es privado, no público).

   Cualquier otra diferencia — nombre cambiado, descriptor
   distinto, solo stacks movidos — sigue siendo alarma
   (`snapshot_publico_discrepa`) como antes: la parte pública ya
   aplicada manda. Un asiento quitado ya NO es alarma: es la
   regla simétrica de encogimiento (`snapshot_is_roster_shrink`
   en `app_local/feed_union.py`, 2026-12-03, rama
   standup-media-mano, vivo mano #554): un snapshot posterior
   cuya parte pública difiere SOLO por quitar asientos (mismo
   descriptor; cada asiento del snapshot nuevo estaba en el
   aplicado con el MISMO nombre; al menos uno menos, ninguno
   añadido, ningún nombre cambiado) SE APLICA y la mesa encoge —
   es el que se levantó en media mano y ya no sale en la mano
   siguiente. El nº de asientos FÍSICOS no encoge: la mesa sigue
   en su capacidad, solo quedan menos ocupados.

   Un matiz: el crecimiento NO rebobina la mano. Si el
   snapshot de crecimiento llega en medio de una mano, NO se
   aplica (alarma con `roster_growth_pending` en la
   respuesta) y se aplica con el próximo snapshot entre
   manos. La respuesta del crecimiento aplicado lleva
   `detail.roster_growth: true`. Lo mismo vale para el
   encogimiento (`roster_shrink_pending` /
   `detail.roster_shrink: true`).

## Límites declarados

- **Sin verificar en vivo:** que `roomid == tid` en tráfico
  real (los mocks usan 101 por construcción) y la unicidad
  global del `roomid` (por eso la huella es el roomid solo,
  sin clubid: si dos mesas distintas compartieran roomid, se
  mezclarían). Tampoco está verificado en vivo que
  `RoomInfo.seatNum` sea el nº de asientos físicos de la
  mesa: si no lo fuera, el camino 1 (nacer con la capacidad)
  fallaría y la regla de crecimiento (camino 2) es el
  respaldo — la mesa nace con los asientos que el primer
  snapshot reporta y crece cuando se sienta alguien más.
  Tampoco está verificado en vivo que el primer snapshot
  traiga siempre todos los asientos ocupados desde el primer
  momento.
- El login y el latido ya no asignan letra (solo la
  refrescan si ya existe, manual o de un avistamiento
  anterior). El candado conserva su asignación automática
  como respaldo: si un evento llega con token y sin letra,
  el candado intenta asignar antes de rechazar.
- Un cuarto jugador en una mesa con A, B y C ocupadas queda
  conectado sin letra (el POST se rechaza con
  `LLAVE_INVALIDA`, como antes).

## Pruebas

`tests/test_mesas_dinamicas.py` (44 pruebas): la huella
(roomid solo, clubid ignorado, forma antigua rechazada),
resolución y creación al primer avistamiento, A/B/C por
orden de llegada, misma mesa desde clubes distintos, huella
distinta → mesa distinta con su A, cuarto jugador sin letra,
login y latido sin asignar, compatibilidad con mesas
precreadas, mano completa en mesa de 7 con consejo,
crecimiento 5→7 por la vía interna, la regla de crecimiento
de la unión (solo añadir asientos se aplica y crece; quitar
un asiento, cambiar un jugador o el descriptor, o solo
mover stacks, siguen siendo alarma; el crecimiento en medio
de una mano espera al próximo snapshot entre manos), mesa
que nace con 7 por `num_seats` con solo 2 ocupados,
crecimiento 5→7 en el flujo vivo con mano completa y consejo
después, `tid` distinto (aviso) y los errores 404/409.
Correr:

```
python3 -m unittest discover -s tests
```

## Archivos

- `app_local/mesas_dinamicas.py` (nuevo): la huella y su
  primer avistamiento, puro (sin red, sin panel).
- `src/plo6_engine/tables.py`: `huella` y `num_seats` por
  mesa, `find_by_huella`, `grow_table`.
- `src/plo6_engine/table_session.py`: la sesión sigue el
  `num_seats` de su mesa.
- `app_local/feed_core.py`: posiciones para 7, crecimiento
  en `_ev_snapshot` (asiento más alto o `num_seats`
  declarado), asientos validados por mesa, regla de
  crecimiento en `_union_snapshot` (`roster_growth`) y regla
  simétrica de encogimiento (`roster_shrink`).
- `app_local/feed_union.py`: `snapshot_is_roster_growth`
  (la comparación exacta de «solo añadir asientos») y
  `snapshot_is_roster_shrink` («solo quitar asientos»).
- `feed_server.py`: resolución antes del candado, letra al
  sentarse, login/latido sin asignar, campos nuevos en la
  respuesta y en el panel.
- `docs/enchufe.md` (§3, §5.1, §6, §7) y
  `docs/panel_administrador.md` (la letra) actualizados.
