# Una mano completa: de los eventos al consejo

Este es el recorrido entero de UNA mano por el enchufe:
lo que la pantalla manda, en qué orden, y lo que el
cerebro devuelve. Los consejos y las equities de este
ejemplo son REALES: salieron de la auditoría de
equivalencia del 2026-11-30, donde esta misma corriente se
le pasó al programa completo y al servidor solo, y los dos
devolvieron exactamente lo mismo.

La mesa: PLO5 (Omaha de 5 cartas), ciega grande 1.0, tres
asientos — el héroe en el asiento 1 (pantalla «A») y dos
rivales. Cada evento es un `POST /api/feed/event` con la
llave de la pantalla A; la respuesta de cada petición trae
el acuse y, cuando el evento deja al héroe por actuar, su
consejo.

## 1. La foto de la mesa (`snapshot`, seq 1)

Al abrir, la pantalla manda la mesa entera:

```json
{"type": "snapshot", "table": 1, "session": "noche-1",
 "seq": 1, "source_screen": "A", "variant": "PLO5",
 "big_blind": 1.0,
 "seats": [
   {"seat": 1, "kind": "yo",    "name": "Heroe", "stack": 100.0},
   {"seat": 2, "kind": "rival", "name": "R1",    "stack": 100.0},
   {"seat": 3, "kind": "rival", "name": "R2",    "stack": 100.0}],
 "hand": null}
```

## 2. Empieza la mano (`hand_start`, seq 2)

```json
{"type": "hand_start", "table": 1, "session": "noche-1",
 "seq": 2, "source_screen": "A", "hand_id": "h-0001",
 "button": 1, "hand_kind": "normal"}
```

## 3. Las ciegas (dos `action` de tipo `post`, seq 3 y 4)

En `post`, el monto es lo que el jugador pone:

```json
{"type": "action", "table": 1, "session": "noche-1",
 "seq": 3, "source_screen": "A", "seat": 2,
 "action": "post", "amount": 0.5}
{"type": "action", "table": 1, "session": "noche-1",
 "seq": 4, "source_screen": "A", "seat": 3,
 "action": "post", "amount": 1.0}
```

## 4. Las cartas del héroe (`hero_cards`, seq 5)

```json
{"type": "hero_cards", "table": 1, "session": "noche-1",
 "seq": 5, "source_screen": "A", "seat": 1,
 "cards": ["As", "Ah", "Kd", "Qc", "Js"]}
```

## 5. La acción preflop y EL PRIMER CONSEJO

El asiento 2 iguala (`call`: el monto es lo que AÑADE) y
le toca al héroe:

```json
{"type": "action", "table": 1, "session": "noche-1",
 "seq": 6, "source_screen": "A", "seat": 2,
 "action": "call", "amount": 0.5}
```

La respuesta de ESTA petición ya trae el consejo, porque
el evento dejó al héroe por actuar. Lo esencial:

```json
{"applied": true,
 "advice": {"available": true, "action": "call",
            "amount": 1.0, "equity": 0.4369, "...": "..."}}
```

Par de ases con cartas altas contra dos rivales: equity
0.4369, igualar la ciega (call a 1.0). El asiento 3 pasa
(`check`) y la mano va al flop.

## 6. El flop (`board`, seq 9) y EL CONSEJO DEL FLOP

```json
{"type": "board", "table": 1, "session": "noche-1",
 "seq": 9, "source_screen": "A", "street": "flop",
 "cards": ["Ac", "7d", "2s"]}
```

Los dos rivales pasan hasta el héroe (`check`, seq 10 y
11) y la respuesta trae el segundo consejo:

```json
{"applied": true,
 "advice": {"available": true, "action": "raise",
            "amount": 3.0, "equity": 0.7788, "...": "..."}}
```

El as del flop le da al héroe el set mayor: equity 0.7788
y el cerebro sube a 3.0. Así sigue la mano — evento a
evento, consejo a consejo — hasta el `hand_end`, que la
cierra y la deja grabada en la base de manos reales.

## Lo que este ejemplo enseña

- **El consejo viaja en la respuesta del evento que deja
  al héroe por actuar.** No hay que preguntar aparte.
- **La secuencia lo es todo**: pozo, stacks, cuánto falta
  por igualar y la memoria de subidas salen de las
  acciones ordenadas, con la convención de montos del
  contrato (`call` = lo que añade; `bet`/`raise` = el
  total de la calle; `post` = lo que pone).
- **El cerebro no vio nada que no esté aquí**: ni las
  cartas de los rivales ni dato alguno fuera del flujo.
- Con más pantallas del equipo en la mesa, cada una manda
  ESTE MISMO flujo desde su máquina y el servidor lo junta
  (la unión, §4 del README): el consejo de cada pantalla
  sale calculado para su asiento.
