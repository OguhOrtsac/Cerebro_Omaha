# Persistencia de mesas en disco

El cerebro recuerda sus mesas entre reinicios: el estado de cada
pantalla se guarda en `data/estado_mesas.json` y se restaura al
arrancar, para que un reinicio del servicio (despliegue, o el
reinicio sin explicar del 2026-12-03 06:49:31 UTC) no borre las
mesas aprendidas ni pare el consejo. Aprobado por Hugo 2026-12-03.

## El problema que resuelve

Todo el estado de mesa vivía solo en memoria (un `CcTranslator`
por pantalla). Al reiniciar, el cerebro perdía las mesas: la
primera mano tras el reinicio se retenía (falta variante/roomid,
porque el RoundHint de corroboración llega después del
DealerInfoRSP) y la mesa se podía atorar (ciclo: snapshot
retenido -> posteos perdidos -> turnos desfasados -> bote 0 ->
`MANO_ACTIVA` para siempre; ver MEMORY.md).

## El archivo

`data/estado_mesas.json`, JSON versionado, una entrada por
pantalla (`device_id` = usuario del panel). Escritura atómica
(temporal + `os.replace`): un corte a mitad no deja el archivo a
medias. Lo escriben solo los traductores (bajo el `_LOCK` del
servidor, así que las pantallas no se pisan); lo lee el traductor
al crearse.

```json
{
  "version": 1,
  "dispositivos": {
    "jugador1": {
      "version": 1,
      "guardado_en": "2026-12-03T07:17:31.123456+00:00",
      "roomid": 15084276,
      "variante": "PLO5",
      "game_mode": "GAME_MODE_PLO_5_CARDS",
      "sb": 2,
      "bb": 4,
      "num_seats": 6,
      "hero_uid": 14070159,
      "hero_seat": 1,
      "letra": "A",
      "table": 4,
      "table_key": 15084276,
      "descriptor": {"variant": "PLO5", "boards": 1,
                     "format": "cash", "sb": 2, "bb": 4},
      "asientos": [{"seatid": 0, "uid": 14070159,
                    "name": "Hero", "stack": 560}],
      "stacks": {"1": 560},
      "mano_activa_guardada": {"hand_id": "261202202334-15084276-0000471-1"}
    }
  }
}
```

Se guarda mesa (roomid, variante, ciegas), roster
(asiento/uid/nombre/fichas), héroe, letra y descriptor. La mano
activa guardada es solo su `hand_id`, para diagnóstico. **No se
guardan cartas, ni historiales, ni el `seq`** (el `seq` vuelve a
1 porque el feed también reinicia y su sesión es nueva).

## Cuándo se escribe

- Ya, sin esperar: al emitir el snapshot, al abrir una mano
  (`hand_start`) y al cerrarla (`hand_end`). Son las transiciones
  que un reinicio justo después no debe perder.
- Como mucho cada 5 s si hay cambios pendientes (acciones, cambios
  de roster, fichas devueltas): el traductor marca el estado sucio
  y lo escribe al final de cada registro, con throttle.

## Qué pasa al arrancar

1. El traductor carga su entrada **pendiente** (no la aplica
   todavía).
2. La primera mano trae su `DealerInfoRSP` con el `gameid`, que
   incrusta el roomid: si ese roomid **coincide** con el guardado,
   el estado se aplica (variante, ciegas, roster, héroe, letra).
   Esa corroboración es tráfico en vivo, no un dato inventado: es
   lo que permite que el snapshot salga con el primer
   `DealerInfoRSP`, antes de que llegue el `RoundHint`.
3. La mano activa guardada **nunca** se restaura como mano en
   curso: `hand_active` queda en `False` y la mano se reabre con
   el próximo `DealerInfoRSP`. Una mano guardada no puede
   bloquear la siguiente.
4. Si la mesa confirmada en vivo es **otra** (el jugador cambió de
   mesa), el estado guardado se descarta sin usarlo y la mesa
   nueva se arma con datos en vivo.
5. Si el estado está **corrupto, incompleto o viejo** (más de 30
   min sin corroboración en vivo), se ignora y se sigue el camino
   actual (snapshot por indicios), sin romper nada.
6. Si el estado restaurado no recibe tráfico que lo corrobore en
   30 min, se descarta.

El estado restaurado se ve en `stats()` del traductor
(`estado_disco`: `restaurado`, `aplicado`, `roomid`, `variante`,
`guardado_en`, `pendiente`) y por tanto en `/panel/api/admin/cc-estado`.

## Detalles y límites

- La restauración acelera la **vía por indicios** (la que se usa
  en vivo, sin RoomInfo/TableStatus): variante, ciegas y roster
  ya están cuando llega el primer `DealerInfoRSP`. La vía clásica
  no cambia.
- Los modos de fuente del feed (`externa`) persisten aparte, en
  `data/feed_config.json` (mecanismo previo, no de este cambio):
  sin ellos, el snapshot tras el reinicio se rechazaría con
  `FUENTE_NO_ACTIVA` aunque la mesa se restaurara bien.
- El `roomid` guardado solo confirma si el `gameid` en vivo
  coincide: no puede crear la mesa equivocada. Los campos
  restaurados (variante, ciegas, roster) se aplican solo si falta
  el dato en vivo — lo vivo manda.
- Si el jugador cambia de **cuenta de juego** en la misma mesa, el
  roster guardado trae el uid viejo: el snapshot puede retenerse
  hasta que el roster se actualice en vivo (SitDownBRC/WinnerRSP),
  como sin persistencia. Es el mismo límite de antes, no uno nuevo.
- Los campos de pista restaurados (`_round_hint`, posteos de
  ciega) no llevan roomid: si el jugador cambia de mesa, el
  `RoundHint` en vivo los sobrescribe; la comprobación de roomid
  del `RoundHint` es trabajo de la rama doble-board, no de esta.
- El resync por mano ya no reemite por un cambio **solo de
  nombre**: compara (asiento, kind, stack). Los nombres vienen de
  fuentes distintas según la vía (TableStatus trae los reales, el
  roster trae «seatN» cuando no conoce el nombre) y reemitir por
  eso degradaba el snapshot y lo duplicaba tras un reinicio con
  estado restaurado. El resync sigue reemitiendo cuando cambian
  stacks o asientos, que es su trabajo.

## Pruebas

`tests/test_estado_mesas.py` (21 pruebas): guardar/cargar, dos
pantallas en un archivo, corrupto/viejo/inválido, primera mano
tras reinicio (abre sin RoundHint), control sin estado (se
retiene como antes), mano activa guardada (no bloquea), otra
mesa (se descarta), y reinicio del servicio de punta a punta
(FeedHub nuevo, mismas sqlite, el consejo vuelve).
