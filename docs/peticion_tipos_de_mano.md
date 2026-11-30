# PETICIÓN — los tipos de mano: qué identificar y reportar

**ESTADO (2026-11-30): IMPLEMENTADO en el receptor (contrato
v2.5).** El receptor ya lee `hand_kind` y `special_hands`
exactamente como esta petición los pide, aplica la regla de
respaldo (sin etiqueta manda la regla declarada de la mesa
cuando es permanente), trata una etiqueta desconocida como
«normal» guardando el crudo visible, corre el modo pozo o
fold en el consejo y verifica el patrón al cierre de cada
mano como alarma. La petición sigue vigente como la
instrucción para el EMISOR: lo que él debe mandar no cambia.

**Pedido del Ingeniero Hugo Ortsac, 2026-11-30.** Además de la
petición general (`docs/peticion_alimentador.md`, Parte 6),
esto es lo que hay que pedirle al emisor sobre los TIPOS de
mano: el cerebro juega distinto en cada tipo, así que cada
mano debe llegar **etiquetada desde su inicio**. La etiqueta
es por mano, no por mesa: los tipos especiales caen cada
ciertas manos dentro de una mesa normal.

## Las reglas de cada tipo (así las dictó el Ingeniero)

| Tipo | Cómo va la mano |
|---|---|
| **Normal** | La de siempre: ciegas normales y apuestas pot-limit en todas las calles |
| **Bomba** | Preflop todos pagan la ciega grande multiplicada (×3, ×5, hasta ×10, lo que diga la mesa) y se va directo al flop. **De ahí en adelante se apuesta NORMAL**, como cualquier mano |
| **Pozo o fold** | Preflop todos meten la misma cantidad. En el flop se **apuesta UNA SOLA VEZ: pagar lo que hay en el pozo, o foldear**. Después el turn y el river se abren solos, sin apuestas. Es la única diferente de verdad |

## Lo que se pide al emisor

1. **Cada mano etiquetada en su `hand_start`** con el campo
   `hand_kind` (nombre adaptable, como los alias):
   `"normal"`, `"bomba"` o `"pozo_fold"`. La etiqueta es la
   regla; si alguna vez falta, el tipo se toma de la REGLA
   DECLARADA DE LA MESA (punto 3), no de un «normal» por
   defecto — en una mesa de bomba permanente, tratar una
   mano sin etiqueta como normal sería el error caro, y en
   una de pozo o fold significaría consejos imposibles
   (subidas que la mesa no permite).
2. **La etiqueta sale de las reglas de la mesa que la sala
   anuncia** — el nombre de la mesa, el letrero de «bomba
   cada N manos», el aviso de la mano especial. El emisor lee
   esa regla y la aplica mano a mano; no la adivina por las
   cartas ni por cómo se desarrolló la mano, porque el
   cerebro necesita saber el tipo **antes** de la primera
   decisión, no después.
3. **Si la pantalla muestra la regla de la mesa** (cada
   cuántas manos cae el tipo especial, el multiplicador de
   la bomba), declararla en el `snapshot` como metadato de
   la mesa — propuesta de forma, adaptable:
   `special_hands: {"bomba": {"every": 10, "multiplier": 5},
   "pozo_fold": {"every": 5}}`. Con eso el servidor anticipa
   la cadencia y puede avisar si una etiqueta no llega
   cuando tocaba.
   **Caso permanente (dictado por el Ingeniero, 2026-11-30):
   hay mesas donde TODAS las manos son bomba.** Ahí la
   regla se declara `"every": 1` (o `"todas"`), la etiqueta
   `bomba` va en cada mano igual, y el flujo tiene su forma
   propia: la sala **cobra el posteo automáticamente** — no
   llegan acciones voluntarias preflop de nadie — y la
   primera decisión de la mano es ya en el flop. Es el mundo
   de los defaults bomba ya firmados del sistema.
4. **De la bomba, el multiplicador no es obligatorio**: los
   posteos ya traen el monto puesto por cada quien. Si la
   pantalla lo muestra, se manda; si no, no se inventa.
5. **De pozo o fold, la etiqueta es obligatoria antes del
   flop.** Su única decisión es pagar el pozo o foldear; el
   cerebro entra en ese modo solo si la mano viene marcada.
   En el flujo, el primer pagador llega como `bet` por el
   monto del pozo y los demás como `call`; turn y river
   llegan como `board` sin acciones entre ellos.
6. **Verificación de mi lado (no la hace el emisor, la hace
   el servidor):** el patrón de la mano se contrasta con la
   etiqueta — posteos parejos sin acción voluntaria preflop
   huelen a bomba; pago único del pozo en el flop y boards
   sin apuestas, a pozo o fold. Si el patrón contradice la
   etiqueta, el servidor marca el flujo y pide
   resincronizar. La etiqueta manda; el patrón es la alarma.
7. **Si aparece un tipo nuevo** que no esté en esta lista,
   el emisor lo reporta con el nombre **tal cual lo anuncia
   la sala**, sin interpretarlo (la regla de captura de
   siempre), y se clasifica entre los dos antes de que el
   cerebro lo juegue como otra cosa.

## Lo que NO se pide

- Que el emisor decida el tipo por el desarrollo de la mano:
  la etiqueta va al inicio, en el `hand_start`.
- Ningún dato extra de las cartas o las apuestas: los tipos
  se juegan con los mismos eventos de siempre (petición
  general, Partes 1 y 2). Solo cambia la etiqueta y, si se
  ve, el metadato de la regla de la mesa.
