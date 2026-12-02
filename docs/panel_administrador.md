# Panel del superadministrador del Cerebro — cómo funciona

## Qué es

Una web app (una página que funciona como app en el celular) que vive en el mismo servidor donde está el cerebro (45.32.207.189, Vultr). Solo entra el superadministrador (el Ingeniero) con su propia cuenta. Desde ahí se controla quién usa el sistema y cómo juega cada quien.

## Usuarios y contraseñas

El superadministrador crea los perfiles de cada jugador (usuario y contraseña), puede restablecer contraseñas y desactivar cuentas. Las contraseñas se guardan cifradas (hash) en el servidor; nadie las ve en el panel. Puede haber todos los perfiles que se quieran.

## Cómo entra un jugador

Hay **una sola APK para todos**. Cada jugador entra con el usuario y la contraseña que el superadministrador le creó, y el sistema lo deja pasar: nada queda suspendido esperando aprobación. El servidor identifica a cada pantalla por su usuario de login; ya no se usan llaves repartidas.

Al entrar, el jugador aparece en el panel como **conectado**.

## La letra: A, B o C

Por default la letra se asigna **sola, en el orden en que se
sientan en una mesa**: el primer alimentador que reporta la mesa
recibe la A, el segundo la B y el tercero la C, y ya pueden jugar
sin esperar a nadie — si el superadministrador está ocupado, ellos
solos entran, se les asigna y juegan. El login solo autentica: la
letra llega con el primer snapshot de la mesa en la que el jugador
está sentado, no al entrar. Cuando un jugador cierra sesión, su
letra se libera y queda disponible para el siguiente que entre.

Y desde el panel, el superadministrador puede cambiar cualquier letra en cualquier momento: lo que él ponga a mano manda sobre lo automático.

Solo puede haber una A, una B y una C activas por mesa. Quien entre cuando las tres están ocupadas queda conectado, en espera de que se libere una; sin letra, el cerebro no le aconseja en la mesa del equipo.

## El modelo de cada pantalla

A cada letra se le asigna el modelo con el que el cerebro aconseja a ese jugador, filtrado por el juego y la variante de la mesa:

- **Omaha PLO5 / PLO6:** solo las marchas de Omaha — Base C1, Base, Suelto, Muy suelto.
- **Hold'em:** solo sus perfiles — Equilibrado, Agresivo.
- **Mata Ases:** solo su cerebro v3.

Nunca se puede asignar un modelo de otro juego, y PLO5 no se confunde con PLO6.

## Actualización de la app

En la pestaña «Actualización» el superadministrador pone la versión más reciente de la app y su enlace de descarga (una Release pública de GitHub, por ejemplo). Esa información viaja en la respuesta del login de cada jugador (`update_version` y `update_url`); la app la guarda y muestra el botón de actualizar solo cuando la anunciada es mayor que la instalada. Con los dos campos vacíos no se anuncia ninguna actualización. El enlace debe estar público mientras alguien lo descarga: si el repo es privado, la app no lo puede bajar.

El enlace no hay que escribirlo a mano: al escribir la versión, el panel lo arma solo, porque siempre sigue el mismo patrón (`https://github.com/OguhOrtsac/Sensor_poker/releases/download/v2.0.N/PokerX_v1.0.00NN_mod.apk`, con NN = 30 + N). El campo del enlace sigue siendo editable por si el nombre del archivo cambia algún día; para versiones fuera del patrón 2.0.x hay que escribir el enlace a mano.

## Vista de conectados

El panel muestra en todo momento quién está conectado, qué letra tiene asignada cada quien y con qué modelo está jugando, y quién está conectado todavía sin letra.

## Mesas activas — cartas en vivo

En la sección «Mesa» hay una tarjeta minimizable **«Mesas activas — cartas en vivo»**. Sirve sobre todo para la **primera verificación en vivo**: abrir la APK y el juego en el emulador y, al mismo tiempo, el panel, para comparar lo que se ve en la mesa real con lo que el cerebro recibió — si está leyendo bien las cartas y si las está mandando bien.

La lista muestra cada mesa creada con su nombre, su variante, si hay mano en curso, cuántos jugadores hay sentados, cuántos son rivales y cuántos tienen cartas conocidas. Las mesas con mano en curso van primero.

Al picar una mesa se abre la vista en vivo: arriba el **board** (o los dos boards si es doble board), y una fila por jugador **solo con sus cartas** — fichas grandes y legibles, con el palo ♠♥♦♣ (rojo en ♥♦). Cada fila lleva bien visible el **número de asiento** y, arriba de todo, el **hand_id** de la mano en curso, para correlacionar con la mesa real de un vistazo. Los asientos sin cartas conocidas muestran «sin cartas conocidas» (las cartas tapadas de los rivales nunca llegan al cerebro). No hay apuestas, ni bote, ni stacks: ni en la vista ni en los datos que la alimentan.

Los del equipo llevan su nombre (o su usuario del panel si no hay nombre); los rivales se numeran «Rival 1», «Rival 2», «Rival 3»… en orden de asiento.

**Semáforo por jugador** (equipo y rivales): punto **verde parpadeante** si sigue en la mano, **rojo fijo** si ya se retiró (folded).

**Refresco y tráfico.** La vista se refresca cada **5 segundos, solo mientras está abierta y la página está en primer plano**. Al pasar la página a segundo plano el refresco se pausa, y al salir de la mesa o cambiar de sección se detiene por completo: **si el administrador no está mirando, el tráfico es cero** (el servidor cobra por transferencia, así que no hay ningún polling en segundo plano).

## Estadísticas de cada jugador

Toda mano que pasa por el servidor queda registrada con el usuario que la jugó. Con ese registro, el panel lleva la cuenta de cada jugador:

- Cuántas manos ha jugado.
- Cuánto ha **ganado** y cuánto ha **perdido** (en fichas y en ciegas), por sesión y en total.
- Cuántas **ciegas gana o pierde cada 100 manos** (su ritmo real, el número que dice si va ganando o perdiendo a la larga).
- Con qué modelo jugó cada tramo, para ver qué modelo le está dando resultado a cada quien.

Las estadísticas son de cada perfil: aunque un jugador cambie de letra entre sesiones, su historial queda unido a su usuario.
