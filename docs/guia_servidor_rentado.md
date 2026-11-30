# GUÍA — el servidor rentado del equipo

**La ruta decidida con el Ingeniero (2026-11-30):** el
cerebro vive en un servidor rentado, encendido siempre.
Nadie instala nada en su casa: cada extractor manda a la
dirección del servidor y recibe su consejo en la misma
conexión. Esta guía dice qué se contrata, qué hace el
Ingeniero (una vez, ~15 minutos) y qué hago yo (la
instalación completa, ~30–45 minutos, sin que él toque
nada).

## Qué se contrata

El programa es liviano (Python puro, sin base de datos
externa): le sobra el servidor más chico de cualquier
proveedor serio.

| Dato | Valor |
|---|---|
| Tamaño | 1 vCPU, 1 GB de RAM (el plan de $5–6 USD/mes) |
| Sistema | Ubuntu 24.04 LTS |
| Ubicación | Dallas (cerca de SLP, Rioverde y EE. UU.) |
| Proveedores | Vultr o DigitalOcean (precios revisados 2026-11-30: $5–6 USD/mes) |

## Lo que hace el Ingeniero al contratar (una sola vez)

1. Crear su cuenta en el proveedor y pagar el servidor con
   los datos de la tabla.
2. Cuando el proveedor pregunte por una **llave SSH** (sale
   al crear el servidor, como «SSH key» o «Add SSH key»),
   pegar ESTA llave — es la mía, la pública; con ella entro
   a instalar sin contraseñas:

   ```
   ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEqQZG+v1BO9GtyXznEFLHe1awAzGrd8ogz96DO9gAxW hatch
   ```

3. Pasar a Chessai la **dirección IP del servidor** (el
   proveedor la muestra al terminar; es un número tipo
   `45.32.x.x`). Solo eso. Nada de contraseñas por chat.

## Lo que hago yo en la instalación

1. Entro al servidor con mi llave y dejo el sistema listo
   (Python y el arranque automático: si el servidor se
   reinicia, el cerebro vuelve solo). Lo que se sube a la
   caja es EL PAQUETE DEL SERVIDOR — la carpeta del
   repositorio **Cerebro_Omaha** (solo el cerebro esperando
   datos, sin el programa local completo): se copia a la
   caja y se instala con su propio `LEEME-SERVIDOR.md`
   (crear la mesa, generar las llaves, servicio systemd).
2. Creo la mesa del equipo y la dejo con la fuente externa
   activa — este paso se hace ANTES de poner el candado,
   porque crear mesas es cosa de la interfaz local.
3. Genero **una llave por pantalla** (A, B, C) con el
   generador del proyecto y coloco el archivo de llaves:
   desde ese momento, en esa caja **solo existe el
   enchufe** — la interfaz y todas las demás rutas
   desaparecen, y sin llave no entra ningún dato.
4. Pruebo de punta a punta desde fuera: dato sin llave
   (rechazado), llave de otra pantalla (rechazada), llave
   correcta (consejo de vuelta).

## Lo que recibe el Ingeniero al final

- La **dirección fija del servidor** (la IP): es el
  `centro_host` que va, una sola vez, en la configuración
  de cada extractor.
- Las **tres llaves**, una por jugador, para repartirlas él
  en privado. Cada extractor guarda la suya junto a su
  letra de pantalla en su `link_config.json` y la manda
  solo, en cada envío — nadie teclea nada al jugar.

## Cómo queda el candado (v2.8, ya construido y probado)

- Sin llave o con llave inventada → rechazado (401).
- Llave real pero firmando como otra pantalla → rechazado
  (403): una llave filtrada no sirve para suplantar a otro.
- Evento sin decir su pantalla → rechazado (400).
- Archivo de llaves roto → el enchufe se cierra completo
  (falla cerrado) y el servidor avisa al arrancar.
- En la copia local de su PC no hay archivo de llaves y no
  hay candado: el programa de siempre, intacto.

## Costo y operación

- $5–6 USD al mes, a su nombre, cancelable cuando quiera.
- El servidor no guarda nada que no sea del juego: la base
  de manos reales y los perfiles se van formando ahí; si un
  día se cambia de servidor, se migran los archivos.
- Si el proveedor falla una noche, el plan B ya existe: la
  red privada con su PC de centro (guía hermana), sin
  reconstruir nada.
