# Autopsia de la hemorragia en showdown de Hold'em (Cuadrilla F2)

Orden del Ingeniero (2026-12-08 23:41): cuadrillas para que los
cerebros jueguen mejor, viendo en qué están fallando. Este frente
abre el cubo de showdown de nuestro `holdem_brain` con
MARGEN_POSTFLOP_012 — la hemorragia medida en el banco directo
(docs/holdem_cara_a_cara.md): **−813 bb/100 de showdown** y nivel
propio −44.81 ± 10.10 bb/100 contra el campo mixto, con
shapeshifter v.17 ganando el cara a cara (Δ pareado +51.56,
z +4.99). Shapeshifter es la base propuesta; esto es saber EN QUÉ
falla el nuestro, calle por calle y clase por clase, porque ese
conocimiento mejora a todos los cerebros.

Trabajo en local, sobre un clon fresco de la rama
`paquete-mejoras-2026-12-08` (clon `cerebro-f2`, rama
`f2-autopsia-showdown-holdem`). Sin PR, sin despliegue. La
maquinaria del lab (`run_holdem_lab.py`, `run_shanky_bench.py`,
`aggregate_holdem_lab.py`, `holdem_lab_policies.py`) no vive en el
repo del paquete: se trajo de `plo6-engine` y queda versionada en
esta rama. Incidencia de corrida: un reemplazo de VM mató los
carriles a mitad de camino (anomalía A-169 en
plo6-engine/docs/anomalias.md); relanzamiento idempotente, ningún
bloque perdido ni repetido.

## Método

Grabadora rica (`benchmarks/run_holdem_autopsy.py`): el MISMO
banco del cara a cara (campo mixto tighttom/Grinder/wildbill/
timidtom/modernmikecash, bloques de 960 manos, 60 sims, serie
2,400,000) registrando por mano de showdown las cartas del héroe,
el board final, su clase de mano (treys), el bote, su inversión,
su última acción (calle, tipo, equity, si enfrentaba apuesta) y
sus outs a escalera/color en flop/turn (enumeración exacta).

**Verificación de replicación**: los 32 bloques de la autopsia
reproducen los bloques guardados del cara a cara con **0
registros distintos en 30,720 manos** y netos por asiento
idénticos. La descomposición de abajo ES el −813, no una muestra
parecida: cubo de showdown n = 4,134 manos (13.5 %), neto
−33,622 bb = **−813 bb/100 de showdown** = −109.4 bb/100 del
total. W$SD del héroe: 29.0 %.

## La descomposición

### Por calle de la última acción del héroe

| Calle | n | Neto (bb) | bb/100 | Ganadas | Inversión media |
|---|---|---|---|---|---|
| preflop | 554 | **−18,700** | −60.9 | 33.4 % | 100.0 |
| flop | 232 | **−6,456** | −21.0 | 37.1 % | 100.0 |
| turn | 118 | **−4,130** | −13.4 | 34.7 % | 100.0 |
| river | 3,230 | −4,337 | −14.1 | 27.4 % | 3.3 |

Toda mano cuya última acción fue preflop/flop/turn terminó con el
stack entero dentro (inversión media 100.0 bb): **904 manos
all-in antes del river, −29,285 bb (−95.3 bb/100) = el 87 % del
cubo**. Las 3,230 manos que llegan a decidir en el river son
baratas (inversión media 3.3 bb) y pierden poco.

### Por clase de mano final

| Clase | n | Neto (bb) | bb/100 | Ganadas |
|---|---|---|---|---|
| par | 2,050 | **−24,063** | −78.3 | 26.8 % |
| aire (carta alta sin proyecto ≥8 outs) | 821 | **−9,489** | −30.9 | 14.5 % |
| dos pares | 784 | **−8,344** | −27.2 | 41.6 % |
| proyecto (carta alta con ≥8 outs en flop/turn) | 186 | −393 | −1.3 | 9.1 % |
| trío o mejor | 293 | **+8,666** | +28.2 | 63.8 % |

### El cruce que manda: clase × all-in (inversión ≥ 99 bb)

| Clase all-in | n | Neto (bb) | Ganadas |
|---|---|---|---|
| par | 363 | **−22,225** | 19.3 % |
| aire | 101 | **−8,291** | 8.9 % |
| dos pares | 262 | **−8,280** | 35.5 % |
| trío o mejor | 195 | +8,628 | 73.8 % |

Y por tamaño de bote: los botes > 80 bb concentran −30,880 bb
(92 % del cubo); el par en botes > 80 gana el 18.9 % de las
veces. Por tipo de última acción, el CALL es la vía de entrada:
−29,064 bb (n = 1,058, inversión media 86.0). Por posición, las
ciegas cargan el grueso (BB −11,309; SB −8,513; el par desde BB
−6,510 y desde SB −6,459): defender y pagar el stack desde las
ciegas es el spot modal.

### Lo que NO es el problema (hipótesis refutadas por el dato)

- **Pagar en el river**: los calls de river pierden −667 bb en
  total (n = 171; con par, −556 en 126 manos ganando el 54 %).
  El 2 % del cubo. La imagen clásica del «call-down de river» no
  es la fuga de este cerebro.
- **Pagar proyectos hasta el final**: −393 bb (n = 186). El 1 %.
- **El juego sin showdown** sigue siendo su fuente (+517 bb/100
  de cubo en la serie del lab): el cerebro gana cuando los demás
  se retiran; se desangra cuando alguien le juega el stack.

## Los patrones (ranked)

1. **Comprometer el stack entero antes del river contra equity
   de manos aleatorias** — 904 manos, **−29,285 bb (−95.3
   bb/100), el 87 % del cubo**. El cerebro iguala (CALL es su
   última acción en el grueso) all-ins y apuestas de stack con la
   equity Monte Carlo contra manos ALEATORIAS: un par máximo vale
   «0.85» contra un rival al azar, pero el rango que apuesta 90 bb
   no es al azar — es el 19.3 % de victorias reales de su par
   all-in lo que lo demuestra. La puerta actual (pot odds +
   margen 0.12 sobre equity-vs-aleatorios) no distingue una
   apuesta de 5 bb de una de 95: el precio relativo es parecido,
   el rango que la paga no.
2. **Un par no aguanta el stack, en ninguna calle** — all-in con
   par: −22,225 bb (n = 363, gana 19.3 %); el subconjunto preflop
   (pares medios y cartas altas que acaban en par pagando el
   all-in) es el tramo mayor: −18,700 bb en 554 manos. Es la cara
   por clase del patrón 1.
3. **Dos pares y aire también se juegan el stack** — dos pares
   all-in −8,280 (n = 262, 35.5 %) y aire all-in −8,291
   (n = 101, 8.9 %): ni la segunda clase «hecha» ni los
   proyectos/aire que el cerebro decide empujar o pagar con todo
   el stack cubren su precio contra rangos reales. Con trío o
   mejor, en cambio, jugarse el stack GANA (+8,628, 73.8 %): el
   cerebro sabe con qué ir, falla con qué pagar.

## La corrección (una perilla, apagada por default)

En `HoldemPolicy` (rama `f2-autopsia-showdown-holdem`):

- `stack_commit_equity_discount` (default **0.0** = la rama ni se
  evalúa: identidad bit a bit) y `stack_commit_frac` (0.5).
- En `decide_holdem`: si igualar compromete al menos la fracción
  del stack que le queda detrás (`to_call >= stack_commit_frac *
  hero_stack`), la equity Monte Carlo se multiplica por
  (1 − descuento) ANTES de todas las puertas (la relativa de
  preflop y la de pot odds postflop, continuación y raise). La
  explicación registra `stack_commit_applied` y el descuento; la
  equity cruda queda intacta en su clave.

**Identidad probada** (descuento 0.0): tests unitarios de la
perilla (4, en `tests/test_holdem_desc_stack_f2.py`, incluido el
spot que voltea: par máximo/kicker máximo en turn ante 90 bb —
equity cruda 0.888 paga sin descuento, foldea con 0.20) y
replicación a nivel bloque: el bloque semilla 2,400,000 corrido
con el código editado y la política m012 reproduce el bloque
guardado del cara a cara con 960/960 registros idénticos. Suite
completa del clon con el cambio: **844 tests en verde** (los 840
del paquete + los 4 de la perilla), corrida por archivo con
registro reanudable tras dos reemplazos de VM.

## El banco de la corrección

Diseño declarado antes de correr: mismo campo mixto, bloques de
960, 60 sims, serie FRESCA 2,600,000 (sin colisión con 920,000 /
2,100,000 / 2,400,000 ni las demás del proyecto), 16 bloques por
brazo (15,360 manos), pareado por mano con
`aggregate_holdem_lab.py --pair`. Regla de extensión declarada:
si |Δ| ≥ 2 y |z| < 1.5, +16 bloques por brazo con serie 2,700,000.
Vara: z ≥ +1.5 Y |Δ| ≥ 2 bb/100.

- Brazo base (MARGEN_POSTFLOP_012): **−61.59 ± 14.71 bb/100**
  (VPIP 34.0 / PFR 10.2; su cubo de showdown, −842 bb/100sd).
- Brazo corrección (m012 + descuento 0.20 al comprometer ≥ 50 %
  del resto): **+6.08 ± 10.89 bb/100** (VPIP 33.4 / PFR 10.3; su
  cubo de showdown mejora a −387 bb/100sd; llega a showdown en
  el 13.3 % contra 14.6 %).
- **Pareado: Δ = +67.66 ± 9.81 bb/100, z = +6.90** (n = 15,360
  manos pareadas). FIRMA muy por encima de la vara; la extensión
  no hizo falta.
- Por posición (Δ pareado): BB **+149.78** (z +4.09), SB
  **+138.79** (z +4.59), CO +73.41 (z +2.95), BTN +41.30
  (z +1.89), MP +10.20 (z +1.17, n.s.), UTG −7.49 (z −1.31,
  n.s.). La corrección paga exactamente donde la autopsia
  localizó la hemorragia: las ciegas.

Nota de serie, la de siempre: los niveles absolutos se mueven
entre series (la base vale −44.81 en la serie 2,400,000 y −61.59
en la 2,600,000); el veredicto es el pareado sobre el mismo
reparto.

## Qué queda y qué no prueba este banco

- La perilla queda **lista y firmada en su banco, con default
  0.0**: ningún perfil ni el cerebro en vivo cambian. Encenderla
  (en el laboratorio fue `MARGEN_POSTFLOP_012_DESCSTACK`) es
  decisión del Ingeniero, como la adopción de shapeshifter.
- La corrección ataca el patrón mayor; el resto del cubo (el par
  en botes chicos pierde −1,838 sin all-in; el aire en botes
  chicos, −741) queda para frentes siguientes.

## Límites: lo que el campo del lab NO puede probar

- El campo son **5 perfiles PPL fijos** que no se adaptan: si el
  héroe foldea más ante el stack, estos perfiles no responden
  empujando más (un humano sí puede). La dosis (0.20 / 0.5) está
  medida SOLO contra estos rangos que se juegan el stack; contra
  humanos que farolean el all-in más, el descuento puede
  sobre-foldear, y contra humanos más cerrados, quedarse corto.
  Eso solo se ve contra humanos: queda dicho como límite, no como
  conclusión.
- El campo cae a la decisión por defecto del intérprete en ~35 %
  de sus decisiones (medido en la Fase 1 del lab): parte de sus
  all-ins son guion y parte ruido del intérprete; la autopsia no
  puede separar cuánto del rango «que apuesta el stack» es
  intención del perfil y cuánto defecto del intérprete.
- Mesa 6-max cash con stacks reiniciados a 100 bb por mano, sin
  rake ni dinámica de stacks profundos ni metajuego entre manos:
  el spot «pagar el stack» en mesas reales con stacks de 200 bb+
  y lecturas por jugador queda fuera del alcance de este banco.
- 60 simulaciones por decisión (el estándar del lab): el ruido de
  equity es el mismo en ambos brazos y el pareado lo cancela en
  lo sustancial, pero las decisiones individuales al filo de la
  puerta pueden diferir de las de 300 sims de la sesión viva.
