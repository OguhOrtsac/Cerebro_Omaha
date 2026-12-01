# Super Panel — reporte de construcción (v1)

Qué se construyó, cómo se activa, cómo quedó probado y qué
límites declara esta primera versión. La especificación que
manda es `docs/panel_administrador.md`, con dos reglas
posteriores del Ingeniero que la ajustan y quedan recogidas
aquí: la **asignación automática de letras por orden de
conexión** (2026-12-01 00:33) y la **cuenta inicial del
superadministrador con sección «Mi Perfil»** (00:37).

Todo el trabajo es local al repo: no se subió nada a GitHub
y no se tocó el servidor de Vultr.

---

## 1. Qué se construyó (archivos)

| Archivo | Qué es |
|---|---|
| `app_local/panel_core.py` (nuevo) | La lógica del panel, sin HTTP: usuarios con contraseña en hash (`hashlib.pbkdf2_hmac`, sal por usuario), login directo de jugador, presencia/conectados, asignaciones letra+modelo con filtro por variante, asignación AUTOMÁTICA por orden de conexión, cuenta del superadministrador con «Mi Perfil», atribución de manos al usuario y estadísticas (manos, neto en fichas y en ciegas, bb/100, por sesión y por modelo). Solo librería estándar. |
| `servidor/panel.html` (nuevo) | La web app del panel: una sola página servida por el propio servidor, PWA móvil primero, tema de fieltro verde, tarjetas con su propia área de scroll y minimizables, y barra inferior SIEMPRE visible: **Conectados · Usuarios · Mesa · Estadísticas · Mi perfil**. Vanilla HTML/CSS/JS, sin frameworks. Sin sesión de admin válida no se ve nada: la página abre con su pantalla de login y la app queda oculta hasta que `GET /panel/api/admin/yo` responde 200. |
| `servidor/feed_server.py` (modificado) | Gana las rutas `/panel` y `/panel/api/*` SOLO si el panel está configurado; el cableado panel↔cerebro (ver §4); y la CLI `--panel-crear-admin`. Las rutas del enchufe no cambian de comportamiento y el candado de llaves queda intacto. |
| `app_local/hand_recorder.py` (modificado) | Corrección de un defecto previo destapado por estas pruebas (ver §6): el grabador ahora desenvuelve el detalle canónico de la unión. |
| `tests/test_panel_core.py` (nuevo) | 14 pruebas unitarias del núcleo. |
| `tests/test_panel_server.py` (nuevo) | 2 pruebas HTTP reales contra el servidor standalone como proceso aparte (puerto de prueba). |
| `tests/test_hand_recorder.py` (modificado) | +1 prueba de regresión del defecto de la unión. |

## 2. Cómo se activa el panel en el servidor

El panel **no existe** hasta que se crea la cuenta del
superadministrador. Sin esa configuración, `/panel` y
`/panel/api/*` responden 404 como cualquier otra ruta ajena
al enchufe (probado).

### La cuenta inicial se siembra AL INSTALAR, nunca en el repo

El repositorio es público: **ninguna credencial vive en el
código ni en ningún archivo versionado**. Lo único que viaja
en el repo es el mecanismo:

```bash
# En la consola de la caja, al instalar (una sola vez):
PLO6_PANEL_ADMIN_PASSWORD=<la-contraseña> \
  python servidor/feed_server.py --panel-crear-admin <usuario>
```

- La contraseña llega por la variable de entorno (o, sin
  ella, la CLI la pide por consola con `getpass`, sin eco).
- Se guarda **solo como hash** en dos sitios locales de la
  caja que NO se versionan: `data/panel_config.json`
  (configuración) y `data/panel.sqlite` (la base del panel).
- La cuenta inicial que dictó el Ingeniero es **provisional
  a propósito**: entra con ella y la cambia enseguida desde
  «Mi Perfil» (ver §3). Sus valores no aparecen en este
  reporte ni en ningún archivo del proyecto.
- Alternativa sin archivo: arrancar el servidor con
  `PLO6_PANEL_ADMIN_PASSWORD_HASH` (y `PLO6_PANEL_ADMIN_USER`)
  en el entorno.
- Al arrancar, el servidor **siembra** la cuenta de la
  configuración en la base del panel (solo si la base aún no
  tiene una). Desde esa siembra, **la base manda**: los
  cambios de «Mi Perfil» sobreviven a reinicios y a que la
  configuración vieja siga existiendo. Recrear la cuenta con
  `--panel-crear-admin <usuario> --forzar` reescribe también
  la base, para que el reseteo sea real.

## 3. «Mi Perfil» y la puerta de entrada

- El panel abre con su **pantalla de login** (usuario y
  contraseña del superadministrador, cookie de sesión
  `HttpOnly`, 12 h). Sin sesión válida, ninguna ruta
  `/panel/api/admin/*` responde datos (401).
- La sección **Mi perfil** (quinto botón de la barra
  inferior) permite al administrador cambiar **su usuario
  y/o su contraseña**, confirmando siempre con su
  **contraseña actual**. El cambio se guarda como hash en
  `panel.sqlite` y vale desde el siguiente ingreso (la
  sesión abierta no se corta).

## 4. Panel + cerebro: el flujo en dos direcciones

El cerebro es el centro; panel y cerebro viven en el mismo
servidor standalone y comparten el almacén del panel
(`panel.sqlite`, clase `PanelStore`).

### Dirección APK → cerebro → panel

La APK de los jugadores **solo habla con el cerebro**; el
panel se entera porque el cerebro registra todo en el
almacén compartido y el panel lo lee en vivo (la vista de
Conectados se refresca sola cada 5 s):

| Dato | Endpoint del cerebro | Dónde queda | Qué ve el panel |
|---|---|---|---|
| Login (usuario/contraseña) | `POST /panel/api/login` | Tabla `sesiones_jugador` (token + latido) | El jugador aparece en **Conectados** con su hora de entrada |
| Presencia / mesa actual | `POST /panel/api/heartbeat` {token, table} | Misma tabla (`ultimo_latido`, `mesa_actual`) | «Último latido hace X s · en la mesa nº N» |
| Entrada a una mesa | login o heartbeat con `table` | Tabla `asignaciones` (automática, §5) | Su letra y modelo en Conectados y en Mesa |
| Eventos de la mesa | `POST /api/feed/event` (llave o token) | El enchufe de siempre + el grabador (`data/manos_reales.sqlite`) | La foto de la mesa, las pantallas y su asiento |
| Cierre de cada mano | el `hand_end` aplicado | Tabla `mano_usuarios`: asiento → usuario, con la letra y el modelo vigentes | **Estadísticas** por jugador: manos, neto, neto en ciegas, bb/100, por sesión y por modelo |
| Cierre de sesión | `POST /panel/api/logout` | Se borra la sesión y se liberan sus letras automáticas | Deja de estar conectado; su letra vuelve al pool |

### Dirección panel → cerebro

Lo que el admin crea o cambia en el panel es lo que el
cerebro valida y aplica:

| Lo que hace el admin | Dónde queda | Cómo lo aplica el cerebro |
|---|---|---|
| Crear usuario / restablecer contraseña / desactivar | Tabla `usuarios` (solo hash) | El login valida contra esas cuentas; desactivar cierra sus sesiones al momento |
| Asignar letra y modelo a mano | Tabla `asignaciones` (origen `manual`) | La marcha/perfil se escribe en el selector por asiento (`GearStore`) del asiento de su pantalla ANTES de aconsejar: el consejo de ese jugador sale con ese modelo |
| Cambiar su propio usuario/contraseña | Tabla `admin_cuenta` | El siguiente login del panel valida contra la base |
| (automático) Letra por orden de conexión | Tabla `asignaciones` (origen `automatica`) | La misma escritura en el selector por asiento: con su letra automática el jugador ya recibe consejo, sin esperar al admin |

### La credencial del enchufe: llave O token

- La **llave por pantalla** sigue siendo la credencial de
  siempre y su candado no cambió en nada.
- Con el panel activo, el **token del login** también sirve
  como credencial de esa pantalla (`X-Panel-Token` o campo
  `panel_token`): un evento firmado con token solo pasa si
  el usuario tiene letra en esa mesa y firma **como su
  propia letra** (firmar como otra pantalla → rechazo,
  probado).
- **Sin letra no hay consejo** en la mesa del equipo: el
  consejo se sustituye por el aviso `blocked: "sin_letra"`.
  Con la asignación automática, eso solo ocurre si las tres
  letras están ocupadas o si el admin dejó al jugador sin
  letra a propósito.

## 5. La asignación automática por orden de conexión

Regla del Ingeniero (2026-12-01 00:33), implementada en
`PanelStore.auto_assign` y disparada desde el login con
mesa, el heartbeat con mesa, el candado del enchufe y el
flujo de eventos:

1. Al entrar a una mesa, el jugador recibe **solo la
   primera letra libre**: el primero es la **A**, el segundo
   la **B**, el tercero la **C**, con el **modelo por
   defecto de la variante** (Omaha: `BASE`; Hold'em:
   `EQUILIBRADO`). Con su letra automática **ya puede
   jugar** sin esperar al administrador.
2. Al **cerrar sesión**, su letra automática **se libera**
   y queda para el siguiente que entre. (Si le queda otra
   sesión viva, la letra se queda con él.)
3. Si las tres letras están ocupadas, el que entra queda
   **conectado pero sin letra (en espera)** hasta que se
   libere una.
4. **El admin manda**: su asignación es `manual` y la
   automática nunca la pisa — una letra manual está ocupada
   aunque su dueño no esté conectado. El admin puede tomar
   una letra automática en cualquier momento (el dueño
   automático queda sin letra y la lógica le rellenará otra
   libre), y si mueve a un jugador de letra, la que se
   libera vuelve al pool automático. Entre dos asignaciones
   manuales, la letra ocupada sigue siendo error
   (`LETRA_OCUPADA`): nada manual se mueve en silencio.
5. Red de seguridad: la letra automática de una pantalla
   que desaparece sin cerrar sesión (sin latido dentro de
   la ventana de presencia, 120 s) se **recicla** sola
   cuando otro jugador entra a la mesa.

Todo queda auditado en la tabla `registro_asignaciones`
(`asignar`, `desasignar`, `auto_asignar`, `auto_liberada`,
`auto_reciclada`, `auto_desplazada`).

## 6. Defecto previo encontrado y corregido (grabador + unión)

Las pruebas de punta a punta destaparon un defecto que **no
era del panel**: cuando una mano la alimentan **dos o más
pantallas** (la unión), el acuse trae el detalle verdadero
envuelto en `detail.canonical_detail`, y el grabador de
manos leía el detalle de fuera — que no trae premios —, así
que la mano quedaba grabada con **premio 0 para todos**
(neto = −lo aportado) y el neto del equipo mal sumado.

- Corrección: `HandRecorder.observe` desenvuelve el detalle
  canónico antes de procesar cualquier evento
  (`_unwrap_union_detail`). Con una sola pantalla el
  comportamiento no cambia.
- Regresión: `test_mano_de_la_union_se_graba_con_premios`
  juega la mano guiada por dos pantallas y exige los netos
  reales {1: +4.5, 2: −3.5, 3: −1.0}.
- Alcance honesto: la base de manos real del servidor está
  vacía (0 manos), así que en producción no hay datos
  dañados. Si en el programa local se grabó alguna mano
  alimentada por dos pantallas antes de esta corrección,
  esa mano quedó con premios 0 y habría que revisarla.

## 7. Resultados de las pruebas (con números)

Todo con `.venv/bin/python`:

| Suite | Resultado |
|---|---|
| `tests/test_panel_core.py` (núcleo: hash, catálogo sin mezcla, login directo, presencia, letra única, filtro por variante, bb/100 con datos sembrados, atribución, automática por orden de conexión, liberación al cerrar sesión, admin manda, reciclaje, «Mi Perfil») | **14 pasadas** |
| `tests/test_panel_server.py` (HTTP real: sin configurar → 404 y el enchufe vivo; flujo completo de punta a punta) | **2 pasadas** |
| `tests/test_hand_recorder.py` (incluye la regresión de la unión) | dentro de la corrida conjunta: **26 pasadas** entre grabador + panel |
| Regresión del enchufe: `test_feed`, `test_feed_holdem`, `test_feed_icm`, `test_feed_union`, `test_feed_keys`, `test_feed_server`, `test_link_config`, `test_tournament_brain`, `test_tournament`, `test_table_session`, `test_tables`, `test_holdem_brain`, `test_gear_selector` | **199 pasadas** |
| Los 13 smokes del proyecto (`app_local/smoke_*.py`) | **13 × TODO BIEN** |
| Suite completa del repo (`pytest tests/`) | **1349 pasadas, 1 saltada** |

La prueba HTTP de punta a punta verifica, en un solo flujo
contra el servidor real: panel sin configurar → 404; login
del admin (mal → 401, bien → cookie); crear usuarios;
login de jugador directo y presencia en Conectados;
pantallas alimentando con llaves; consejo bloqueado
`sin_letra` antes de tener letra; **letra automática A con
modelo BASE al primer heartbeat con mesa**; override del
admin a **MUY_SUELTO** (la pareja firmada es SUELTO: si el
consejo sale MUY_SUELTO, el modelo aplicado es el del
panel) y `aplicada: true` sobre el asiento 1; lalo entra y
recibe la **B automática en el propio login**; el **token
de lalo firma su `hand_start` sin llave** y se aplica,
mientras que **su token firmando como pantalla A es
rechazado**; la mano completa se juega entre las dos
pantallas y el consejo del turno del asiento 1 trae
`gear == "MUY_SUELTO"`; al cerrar la mano, las estadísticas
de pepe salen por **atribución**: 1 mano, neto **+4.5**,
**bb/100 = 450.0**, desglose por modelo MUY_SUELTO (lalo:
1 mano, −3.5, bb/100 −350.0); lalo **cierra sesión y su B
se libera**; el siguiente en entrar toma la B, el cuarto la
C y el **quinto queda conectado sin letra**; y «Mi Perfil»
rechaza la contraseña actual incorrecta (401), acepta el
cambio de usuario y contraseña, y la cuenta vieja deja de
entrar mientras la nueva entra.

## 8. Límites declarados de la v1

1. **La atribución usa la asignación vigente cuando el
   cerebro procesa el `hand_end`.** Si el admin cambia una
   letra o un modelo a media mano, la mano se atribuye con
   lo vigente al cierre, no con lo que había al repartir.
2. **Asientos sin pantalla que los declare no se
   atribuyen**: si un asiento del equipo no tiene pantalla
   alimentando (la unión no conoce su asiento), sus manos
   quedan sin dueño en `mano_usuarios` y las estadísticas
   de ese jugador caen al respaldo por «nombre en mesa».
3. **El desglose por modelo solo existe para manos
   atribuidas** (las anteriores al panel, vía nombre en
   mesa, no traen modelo).
4. **La letra automática se sostiene con la presencia**: la
   APK debe mantener el heartbeat; si una pantalla deja de
   latir más de 120 s, su letra automática puede reciclarse
   a otro jugador que entre (su siguiente heartbeat le daría
   otra letra libre y el panel lo mostraría al momento).
5. **Mata Ases no es variante del enchufe**: su «modelo»
   (cerebro v3) existe en el catálogo del panel solo como
   registro; no hay mesas de Mata Ases alimentadas por el
   enchufe y ninguna marcha que escribir.
6. **Hold'em**: los perfiles del panel se traducen a la
   marcha representante del mapa que ya existía
   (EQUILIBRADO → BASE, AGRESIVO → SUELTO); el cerebro de
   Hold'em sigue declarado sin medir, como estaba.
7. **La sesión del admin no se invalida al cambiar la
   contraseña** desde «Mi Perfil» (hay un solo
   superadministrador; el cambio vale desde el siguiente
   ingreso).
8. **Empaquetado pendiente** (paso siguiente, tras la
   verificación del agente principal): el bundle del
   servidor deberá incluir `servidor/panel.html` junto a
   `feed_server.py` y `app_local/panel_core.py`; en esta
   entrega no se tocó `tools/armar_servidor.py`.
