# GUÍA — el equipo en red privada (una sola configuración)

**El arreglo decidido con el Ingeniero (2026-11-30):** cada
jugador está en su casa, en su ciudad. El cerebro corre en
UNA computadora (el **centro**) y las pantallas de todos le
mandan sus datos por una **red privada** (Tailscale), como
si estuvieran en la misma casa. Esta guía se sigue **una
sola vez por máquina**. Después de eso: abrir el programa y
jugar — nadie teclea direcciones ni códigos en ninguna
sesión.

## Por qué la dirección no cambia

La red privada le da a cada máquina una dirección propia
(una IP `100.x`) y un nombre, y **los conserva**: la PC
centro tiene la misma dirección hoy, mañana y el mes que
entra. Por eso la dirección se escribe una vez en la
configuración de cada extractor y no se vuelve a tocar.

La red es **gratis** para este equipo: el plan personal de
Tailscale cubre hasta 6 usuarios con dispositivos
ilimitados (precios revisados el 2026-11-30 en
tailscale.com/pricing; es para uso no comercial, que es
este caso: amigos calando su programa).

## La pieza que lo hace automático: `link_config.json`

Junto al programa (en su carpeta `app_local`) vive un
archivo chico, `link_config.json`, que dice quién es esta
máquina. El programa lo lee solo al arrancar:

**En la PC centro:**
```json
{"rol": "centro", "puerto": 8765, "pantalla": "A"}
```

**En la PC de cada otro jugador:**
```json
{"rol": "cliente", "centro_host": "100.101.102.103",
 "puerto": 8765, "pantalla": "B"}
```

- `centro_host` es la dirección fija del centro (la que el
  propio programa del centro anuncia al arrancar, ver el
  paso 3 del centro).
- `pantalla` es el nombre de ESA pantalla (`source_screen`):
  una letra por jugador, la misma siempre.
- El extractor de cada máquina lee el mismo archivo: de ahí
  sabe a dónde mandar (`centro_host` + `puerto`) y con qué
  nombre firmar (`pantalla`). Nada se teclea al jugar.
- Si el archivo no existe, el programa arranca como
  siempre, en local. Si el archivo está mal, el programa
  avisa y arranca en local: una config rota nunca lo tumba.

## Configuración única — la PC centro (la del Ingeniero)

1. Instalar **Tailscale** (tailscale.com/download) e
   iniciar sesión con su cuenta (Google, Microsoft o
   Apple). Eso crea SU red privada.
2. En la consola de Tailscale (login.tailscale.com, sección
   *Users*), **invitar a los otros dos jugadores** con su
   correo. Cada invitado acepta desde su propia máquina
   (pasos de invitado, abajo) y queda dentro de la red.
3. Dejar en la carpeta del programa el `link_config.json`
   de centro (arriba) y arrancar el programa con doble clic
   (INICIAR.bat), como siempre. Al arrancar, el programa
   anuncia en su ventana:

   ```
   MODO CENTRO: esta computadora es el cerebro del equipo.
   Dirección FIJA del centro:  100.101.102.103:8765
   ```

   **Esa es la dirección que va en el `centro_host` de los
   demás** — se copia una vez y queda.
4. La PC centro debe quedar **encendida y despierta**
   mientras se juega (en Windows: Configuración → Energía →
   Suspender: Nunca, mientras dure la sesión). Si se apaga
   a media partida, la unión deja de recibir; al volver,
   cada pantalla resincroniza con su snapshot y se sigue.

## Configuración única — cada jugador invitado

1. Aceptar la invitación de Tailscale e instalarlo en su
   PC, iniciando sesión con la cuenta invitada. Su máquina
   ya está dentro de la red privada del equipo.
2. Dejar en la carpeta del programa su `link_config.json`
   de cliente (arriba), con el `centro_host` del paso 3 del
   centro y SU letra de pantalla.
3. Su extractor manda a `http://<centro_host>:8765` — la
   ruta de siempre, `POST /api/feed/event`. Las respuestas
   (el consejo de SU asiento) regresan en la misma
   conexión.

## Cada sesión de juego (después de la configuración)

1. Centro: doble clic en INICIAR.bat. Nada más.
2. Cada jugador: abrir su extractor y jugar. Los datos
   salen solos a la dirección guardada; los consejos
   regresan solos.
3. Si una pantalla se cae y vuelve, manda su `snapshot` y
   la unión la reincorpora; la mesa no se pierde.

## Límites honestos de este arreglo

- La red privada es la cerradura: solo las máquinas
  invitadas alcanzan el centro. El enchufe sigue sin
  contraseña propia; fuera de la red privada nadie llega
  al puerto, y dentro solo están ustedes.
- El centro es una sola máquina: si esa noche el centro no
  juega, igual debe estar encendida con el programa
  abierto, o esa noche hace de centro otra PC (se mueve el
  `rol` y los demás apuntan a la nueva dirección — es el
  único dato que cambiaría).
- La latencia de internet no afecta: la decisión no es de
  milisegundos; el jugador la lee y actúa.
