"""Cerebro de decisión v1 (bot brain) para PLO5/PLO6, board simple y doble.

Módulo LOCAL de estudio/simulación construido sobre ``simulate_equity``:
recibe un estado de decisión ya conocido (mano propia, boards, bote,
cantidad por igualar, stack) y devuelve una acción con su explicación
numérica completa. No se conecta a ninguna sala, no lee pantallas y no
ejecuta clics: es lógica de decisión pura, auditable número por número.

Variantes cubiertas (las cuatro pedidas):
- PLO5 y PLO6 (mano de 5 o 6 cartas),
- board simple y doble board (equity combinada + scoop).

Política v1 (determinista dada la semilla; umbrales en ``Policy``):

- Pot odds = por igualar / (bote + por igualar).
- Continuar (call) postflop exige equity ajustada >= pot odds + margen
  de seguridad (0.03). Por debajo: fold (o check si es gratis).
- Continuar PREFLOP usa la escala RELATIVA a la cuota justa (ver
  «Recalibración preflop» abajo): la equity y las pot odds se
  multiplican por (rivales + 1) y se comparan contra un margen y un
  piso expresados en esa escala.
- Raise por valor postflop: equity ajustada >= máx(pot odds + 0.15,
  0.55) y subida legal posible (preflop manda la escala relativa).
  Tamaño según fuerza, como fracción del bote
  tras igualar: >= 0.75 de equity -> bote completo; >= 0.65 -> 3/4;
  resto de la zona de raise -> 1/2. Siempre recortado a [mínimo legal,
  máximo pot-limit] y al stack.
- Sin apuesta enfrente (to_call = 0): apuesta por valor si la equity
  ajustada >= 0.60 postflop (preflop: >= el piso relativo de raise
  del perfil convertido a equity absoluta), con el mismo escalonado;
  si no, check.
- Doble board: la equity combinada se AJUSTA antes de comparar:
  ``ajustada = combinada - 0.20 * (equity_fuerte - equity_débil)
  + 0.05 * scoop_rate``. Una mano que solo compite por medio bote
  (fuerte en un board, muerta en el otro) queda penalizada frente a una
  con opción real de scoop, aunque su equity combinada sea la misma.
- Preflop: no hay tablas externas; se usa la misma equity Monte Carlo
  contra N rivales aleatorios, comparada en la escala relativa.

Recalibración preflop (2026-11-03, con los datos del estudio de manos
iniciales en ``benchmarks/starting_hands.json`` y
``docs/guia_manos_iniciales.md``):

Los umbrales preflop absolutos de la v1 ignoraban que la equity de
cualquier mano cae con el número de rivales: contra 5 rivales la mejor
clase medida (premium) llega a equity ≈ 0.302, así que el umbral de
continuación de SEGURO (pot odds 0.25 + margen 0.12 = 0.37) era
inalcanzable en mesa llena — ninguna mano entraba nunca — y el raise
preflop (0.45–0.62) no lo tocaba ninguna clase contra 5; en mesa
pequeña, en cambio, el descuento absoluto dejaba pasar hasta la
basura (equity 0.455 contra 1 rival) por encima del umbral de SEGURO.

El esquema nuevo compara en la escala de la CUOTA JUSTA
``1/(n+1)`` (n = rivales): ``equity_rel = equity * (n+1)`` y
``pot_odds_rel = pot_odds * (n+1)``. Una mano promedio vale 1.0 en
esta escala, en cualquier mesa. Continuar exige superar DOS puertas:

1. Precio: ``equity_rel >= pot_odds_rel + preflop_rel_margin``
   (el margen puede ser negativo en perfiles sueltos: es el descuento
   por odds implícitas que el perfil admite, declarado como tal).
2. Fuerza: ``equity_rel >= preflop_rel_floor`` — una mano por debajo
   del piso del perfil no se juega a ningún precio (esto es lo que
   deja a la basura fuera también en mesa pequeña y en botes baratos:
   su equity_rel contra 1 rival es ≈ 0.91, bajo el piso de los tres
   perfiles).

El raise por valor preflop usa la misma escala:
``equity_rel >= máx(pot_odds_rel + preflop_raise_rel_edge,
preflop_raise_min_rel)``, y ese mínimo relativo es también el piso
para abrir (apuesta sin apuesta enfrente). Con los valores fijados,
contra 5 rivales ninguna clase medida alcanza el raise (la premium,
equity_rel ≈ 1.81, queda bajo la puerta de precio más baja, 1.90):
el raise preflop existe solo con pocos rivales, como debe ser.

Umbrales efectivos resultantes (igualando una subida al bote,
pot odds 0.25; equities medidas del estudio entre paréntesis):

- Mesa llena (5 rivales): SEGURO exige equity >= 0.297 → entran solo
  premium (0.302) y ases+Broadway (0.300). EQUILIBRADO >= 0.230 →
  suma el rundown Broadway (0.237). AGRESIVO >= 0.213 → suma doble
  par medio (0.220) y altas desconectadas (0.219). Tres pares
  (0.170), rundown medio (0.152) y basura (0.132) quedan fuera en
  los tres perfiles.
- Mesa pequeña (1 rival): las puertas de fuerza mandan (equity >=
  piso/(n+1)): SEGURO 0.55, EQUILIBRADO 0.51, AGRESIVO 0.475. La
  basura (0.455) y el rundown medio de PLO6 (0.469) quedan por
  debajo de la cuota justa y NO entran en ningún perfil.

Perfiles de juego (modos seleccionables por el usuario, en ``PROFILES``):

- ``EQUILIBRADO``: postflop, exactamente los valores v1 de arriba; es
  el default. Preflop usa la calibración relativa descrita.
- ``SEGURO`` (tight): juega pocas manos. Postflop más exigente que
  EQUILIBRADO en todo; preflop, las puertas relativas más altas.
- ``AGRESIVO``: afloja SOLO preflop (puertas relativas de continuación
  y de raise más bajas, para jugar más manos de entrada), pero postflop
  se cuida igual o más que EQUILIBRADO: su margen de continuación
  postflop es MAYOR (0.04 contra 0.03) y su umbral de apuesta por valor
  postflop también (0.62 contra 0.60); el umbral de raise postflop es
  idéntico. La asimetría es explícita: los campos ``preflop_*`` de la
  Policy solo aplican en preflop.

Tamaño de mesa: ya no hay descuento absoluto al margen (la v1 lo
tenía y dejaba pasar la basura en mesa pequeña). El tamaño de mesa
entra por la propia escala: la cuota justa 1/(n+1) ES el ajuste, y
el umbral absoluto equivalente sube solo cuando hay pocos rivales
(la puerta de fuerza de SEGURO vale 0.183 de equity contra 5 rivales
y 0.55 contra 1). La explicación declara la referencia usada:
``fair_share``, ``relative_equity``, ``pot_odds_relative`` y los
umbrales en ambas escalas.

Ajuste por posición (2026-11-04, orden del usuario): la v1 registraba
la posición en ``DecisionState`` pero no la usaba — la puerta preflop
era idéntica en UTG y en BTN, y de hecho quedaba fuera del alcance de
cualquier mano cuando el héroe abría la acción en mesa llena (la
puerta de precio de igualar 1 bb en un bote de 1.5 bb, ×6 en escala
relativa, exige 0.38 de equity contra 5: ni la clase premium medida,
0.302, la alcanza). La ``Policy`` trae ahora tres diccionarios de
desplazamiento por posición (``position_preflop_margin_shift``,
``position_preflop_floor_shift`` y ``position_postflop_margin_shift``),
que se SUMAN a ``preflop_rel_margin``, a ``preflop_rel_floor`` y al
margen de continuación postflop (``safety_margin``), respectivamente.
El postflop usa la posición como proxy de «actúa tarde/temprano
respecto a la mesa» (el estado no dice quiénes siguen vivos detrás),
y el desplazamiento postflop SOLO toca la puerta de continuación, ni
la de raise ni la de apuesta por valor. Sin posición en el estado, o
con los diccionarios vacíos, el comportamiento es exactamente el
previo. Los perfiles oficiales comparten los mismos desplazamientos
(la filosofía posicional es la misma; lo que cambia entre perfiles
sigue siendo la altura de sus puertas, y el orden estricto
SEGURO > EQUILIBRADO > AGRESIVO se conserva posición a posición).
Los valores adoptados NO son a juicio: salen de la medición en banco
antes/después documentada en ``docs/posicion.md``. El paquete
adoptado es el candidato V2 COMPLETO: en bancos pareados (mismas
cartas, 7,680 manos-héroe por variante, independientes, héroes
EQUILIBRADO) midió **+27.0 ± 37.9 bb/100 en PLO5 y +27.3 ± 37.6 en
PLO6** contra el cerebro sin ajuste — no empeora en ninguna variante
y corrige los defectos diagnosticados (UTG pasa de 0.1 % de entrada,
puerta inalcanzable, a abrir solo con la clase premium, 1.6 %; la
hemorragia de SB en PLO6 pasa de −180.7 a −26.8 bb/100 absolutos).
Un subconjunto elegido por componentes (sin MP ni BTN) se verificó
aparte y midió peor (−33.8 ± 33.3 combinado): seleccionar componentes
con lecturas ruidosas sobreajusta, y manda la medición directa del
paquete. El componente más débil del paquete es MP (−67.3 ± 37.5
combinado por posición; su daño ya está dentro de los totales
positivos): queda señalado para refinarse con bancos mayores. El
desplazamiento postflop queda en 0: ningún candidato postflop se
midió en esta ronda. Cada explicación declara el desplazamiento
aplicado y la puerta resultante.

Memoria de la mano, eje de inversión y grado de nuts (2026-11-05;
auditoría de faltantes contra los perfiles Shanky,
``docs/faltantes_shanky.md`` §3.1–§3.4): la v1 decidía cada spot
como si la mano empezara ahí — no distinguía enfrentar la primera
subida de enfrentar la cuarta, ni sabía si el héroe había apostado y
le habían resubido. ``DecisionState`` trae ahora la memoria de la
mano en curso (``raises_faced_street``/``raises_faced_hand``,
``hero_last_action``, ``raises_since_hero_action``), cuántos quedan
por actuar tras el héroe (``still_to_act``) y qué fracción de su
stack inicial ya invirtió en la mano (``total_invested_pct``). La
mesa (``table.py``/``table_session.py``) plomea esos datos desde la
secuencia real de acciones. El USO en la decisión sigue la doctrina
de la casa: parámetros de ``Policy`` en 0 por defecto (= el
comportamiento previo exacto, con test de regresión), candidatos
medidos en bancos pareados antes de adoptar ninguno, y la
explicación declarando siempre el conteo y el desplazamiento
aplicado. RESULTADO DE LA MEDICIÓN (2026-11-05, detalle en
``docs/faltantes_shanky.md`` §6): los candidatos se midieron y NO
se adoptaron — el paquete de subidas (0.15/0.15 preflop, 0.03/0.03
postflop) midió −1.2 ± 40.8 bb/100 en PLO5 y **−92.3 ± 41.4 en
PLO6** pareado (la mitad preflop sola: −90.1 ± 41.5), y el
still-to-act (0.03 por jugador) quedó neutro dentro del ruido
(combinado −4.0 ± 35.1); los cinco parámetros quedan en 0 y la
memoria viaja como dato declarado. El grado de nuts de la mano hecha (``nuts.nut_grade``: las
nuts / segunda nuts / no-nuts del board) se calcula y se EXPONE en
la explicación postflop; su uso como puerta en el cerebro queda
abierto (sin medir en esta pasada) y donde sí se usa hoy es en el
evaluador de igualar (``call_eval.py``).

Coordinación de equipo y equity contra rangos (ronda de afinación
2026-11-06, ``docs/afinacion.md``): el banco contra Shanky
(``docs/banco_shanky.md``) midió que la pareja pierde MÁS que el
individuo (−38.2 contra −33.9 bb/100 por asiento) porque cada héroe
decidía con su equity individual tratando al compañero como un
contendiente más: la simulación de la mesa en «pareja» ya traía la
equity del compañero (segundo jugador conocido del resultado, con
las cartas del equipo muertas — verificado por enumeración exacta
en ``docs/verificacion_cartas_muertas.md``), pero ninguna puerta la
usaba. Esta ronda añade, tras parámetros de ``Policy`` inactivos
por defecto (0/None = comportamiento previo exacto): la puerta de
continuación de EQUIPO (``team_call_carry``: continuar si la equity
propia + λ·la del compañero activo cubre el umbral; solo iguala),
la no-expulsión del compañero (``team_no_expel``), las tres jugadas
dictadas por el usuario (INVITACIÓN ``team_invite_fraction``,
TRAMPA EN SÁNDWICH ``team_sandwich_min_combined`` y ESCALADA
``team_escalation_min_combined``) y el descuento de la equity de
continuación contra rangos (``range_discount_*``: la equity contra
manos aleatorias sobreestima contra quien ya apostó; la fuga
medida está en las ciegas). Cada candidato se mide en bancos
pareados contra el campo Shanky antes de adoptar ninguno; los
veredictos y los valores adoptados quedan en ``docs/afinacion.md``.

Tamaños condicionales por spot (ronda de tamaños 2026-11-06,
``docs/tamanos_shanky.md``): el minado sistemático de los textos
Shanky (su apuesta estándar de valor es 70 % del bote, sus subidas
son siempre al bote, el único tercio del paquete es una sonda sin
mano, y el esqueleto Cash codifica el check-raise con las nuts en
primera posición) y la doctrina de tamaños del usuario (exprimir,
no ahuyentar: tercio de inducción, tamaño según el bote, escalada
por calle, check-raise temprano, protección multiway en board
mojado) se tradujeron a candidatas tras parámetros de ``Policy``
inactivos por defecto — INDUCCIÓN, BOTE_NUTS, ESCALADA_CALLE,
PROTECCIÓN y CHECK_RAISE — que solo fijan la fracción en su spot
declarado y se declaran en la explicación (``sizing_play``). Con
los parámetros en None la decisión es idéntica a la previa, lo que
fijan los tests de ``tests/test_sizing_candidates.py``. Ningún
valor está adoptado: la medición en bancos pareados es la etapa
siguiente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from itertools import combinations
from typing import Sequence

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
    validate_board,
)
from .evaluator import _EVALUATOR
from .nuts import (
    GRADE_NOT_NUTS,
    GRADE_NUTS,
    GRADE_SECOND,
    _best_score_partial,
    _pair_ceiling_class,
    nut_grade,
)
from . import range_read as _range_read
from . import simulator as _simulator_module
from .simulator import simulate_equity
from .team_policy import HandClass, classify_hand


class Action(str, Enum):
    FOLD = "FOLD"
    CHECK = "CHECK"
    CALL = "CALL"
    RAISE = "RAISE"


# Desplazamientos por posición ADOPTADOS (paquete V2 completo;
# medición y veredicto en docs/posicion.md). Se copian en cada Policy
# vía default_factory para que ninguna instancia comparta el dict.
_ADOPTED_PREFLOP_MARGIN_SHIFT: dict[str, float] = {
    "UTG": -0.45,
    "MP": -0.50,
    "CO": -0.55,
    "BTN": -0.60,
    "SB": -0.50,
    "BB": -0.30,
}
_ADOPTED_PREFLOP_FLOOR_SHIFT: dict[str, float] = {
    "UTG": -0.05,
    "MP": -0.05,
    "CO": -0.08,
    "BTN": -0.12,
    "SB": -0.08,
    "BB": -0.05,
}


@dataclass(frozen=True)
class Policy:
    """Umbrales exactos de la política (auditables y configurables).

    Los valores por defecto SON el perfil EQUILIBRADO. Postflop son
    los de la v1 y no han cambiado. Los campos ``preflop_*`` SOLO
    aplican en preflop y están en la escala RELATIVA a la cuota justa
    (ver el docstring del módulo): la equity y las pot odds se
    multiplican por (rivales + 1) antes de comparar, de modo que una
    mano promedio vale 1.0 contra cualquier número de rivales.

    - ``preflop_rel_margin``: margen sobre las pot odds relativas
      para continuar (puerta de precio). Negativo = el perfil admite
      igualar algo por debajo del precio justo (odds implícitas).
    - ``preflop_rel_floor``: equity relativa mínima para jugar la
      mano a CUALQUIER precio (puerta de fuerza).
    - ``preflop_raise_rel_edge``: ventaja sobre las pot odds
      relativas exigida para subir por valor.
    - ``preflop_raise_min_rel``: equity relativa mínima para subir
      por valor; también es el piso para abrir sin apuesta enfrente.
    - ``position_preflop_margin_shift`` / ``position_preflop_floor_shift``:
      desplazamiento por posición ("UTG", "MP", "CO", "BTN", "SB",
      "BB") que se suma a ``preflop_rel_margin`` / ``preflop_rel_floor``
      cuando el estado declara esa posición. Positivo = más exigente;
      negativo = más amplio. Las ciegas tienen su propio valor: ya
      tienen dinero puesto y su decisión típica es completar/igualar,
      no abrir. El valor por defecto ES el paquete adoptado (medido
      en banco, ``docs/posicion.md``): la exigencia efectiva resultante
      al abrir sigue ordenada UTG > MP > CO > BTN, pero la puerta
      temprana —antes inalcanzable para cualquier mano— queda abierta
      solo para la clase premium. Un diccionario vacío o en ceros (o
      posición ausente en el estado) = sin ajuste: comportamiento
      previo a este cambio.
    - ``position_postflop_margin_shift``: desplazamiento por posición
      que se suma SOLO al margen de continuación postflop
      (``safety_margin``): negativo en posición (alivio), positivo
      fuera de posición (exigencia extra). Por defecto vacío: ningún
      desplazamiento postflop se adoptó (no se midió candidato).
    - Memoria de subidas (auditoría Shanky §3.1): endurecimiento de
      la puerta de CONTINUACIÓN según la memoria de la mano que trae
      el estado. ``raises_preflop_rel_margin_per_raise`` /
      ``raises_postflop_margin_per_raise``: desplazamiento por cada
      subida enfrentada MÁS ALLÁ DE LA PRIMERA en la calle (la
      primera ya la cobra el precio; la 2ª es un 3-bet, la 3ª un
      4-bet: rangos mucho más estrechos), en escala relativa preflop
      y absoluta postflop. ``reraised_preflop_rel_margin`` /
      ``reraised_postflop_margin``: desplazamiento extra y plano
      cuando el héroe apostó/subió en esta calle y la acción le
      volvió resubida (``raises_since_hero_action`` >= 1). Solo
      aplican enfrentando una apuesta (``to_call`` > 0) y solo a la
      puerta de continuación, como el desplazamiento postflop por
      posición; preflop se suman SOBRE la puerta relativa resultante
      (el mayor entre el componente de margen y el piso posicional),
      porque son ortogonales a la posición. En 0 = sin uso: la
      memoria se declara en la explicación pero no mueve ninguna
      puerta.
    - ``still_to_act_preflop_rel_margin_per_player``: desplazamiento
      de la puerta relativa preflop por cada jugador que aún no ha
      actuado y queda DETRÁS del héroe en esta calle (auditoría
      §3.3): abrir con cinco por hablar no es abrir con uno. Solo
      preflop y solo a la puerta de continuación, sumado sobre la
      puerta resultante como los desplazamientos de memoria. En 0 =
      el dato se plomea y se declara, sin uso.
    - Coordinación de equipo (ronda de afinación 2026-11-06,
      ``docs/afinacion.md``): cuando la simulación de la decisión
      trae un SEGUNDO jugador conocido (el canal de la mesa en
      configuración «pareja»: la mano del compañero como conocida),
      el cerebro conoce la equity del compañero y si sigue activo.
      Parámetros, todos inactivos por defecto:
      ``team_call_carry`` (λ de la puerta de equipo: la continuación
      también pasa si equity_propia + λ·equity_compañero cubre el
      umbral de continuación — el equipo recupera precios que el
      héroe solo no recupera; la puerta de equipo SOLO iguala, nunca
      sube); ``team_no_expel`` (equity extra sobre el umbral de
      raise exigida para subir con el compañero activo: por debajo,
      la subida marginal se degrada a igualada para no expulsar al
      compañero del bote); ``team_invite_fraction`` (jugada
      INVITACIÓN: con mano hecha —tercia o mejor— en flop/turn, el
      compañero activo con equity >= ``team_invite_partner_min_equity``
      y equity combinada >= ``team_invite_min_combined``, la apuesta
      sin apuesta enfrente sale a esta fracción del bote —poca— para
      dejar entrar rivales llevando el equipo la ventaja);
      ``team_sandwich_min_combined`` (jugada TRAMPA EN SÁNDWICH:
      héroe que pasó en esta calle, trae proyecto de color a las
      nuts —as en mano—, enfrenta ahora una apuesta con el compañero
      activo y la equity combinada por encima del mínimo: la
      igualada se convierte en resubida al bote, la trampa que se
      cierra); ``team_escalation_min_combined`` /
      ``team_escalation_fraction`` (ESCALADA: con el compañero
      activo y la equity combinada por encima del mínimo, el tamaño
      de apuesta/subida por valor usa al menos esta fracción).
      Sin segundo jugador conocido (o con el compañero ya retirado)
      ninguno aplica: comportamiento individual exacto.
      ``team_attack_when_alone`` (REGLA DE ATAQUE ENTRE SOCIOS,
      orden del Ingeniero 2026-11-12, nacida ACTIVA): en el estado
      «solos» —ningún rival vivo, solo socios activos además del
      héroe— TODA la capa de equipo se apaga y el héroe decide su
      política individual contra los socios como desconocidos (sus
      cartas quedan muertas, sus manos no se conocen): puede
      apostar el bote, subir, ir all-in, pagar o retirarse sin
      suavizar. Con rivales vivos no cambia nada. Ver
      docs/ataque_entre_socios.md.
    - Equity contra rangos (misma ronda): la equity contra manos
      aleatorias sobreestima contra el rango real de quien apostó.
      ``range_discount_preflop`` / ``range_discount_postflop``:
      descuento multiplicativo sobre la equity del héroe SOLO para
      la comparación de continuación cuando enfrenta una apuesta con
      al menos una subida en la calle (la primera subida ya trae
      rango; las ciegas posteadas no cuentan). ``range_discount_
      blind_extra``: descuento adicional en SB/BB (la fuga medida
      del banco: BB −160/−257 bb/100). En 0 = sin descuento: la
      equity se compara tal cual, como siempre.
    - Freno ante resubida (orden del Ingeniero 2026-12-08,
      ``docs/freno_resubida.md``): la regla que le falta a todos
      los modelos según su observación en vivo — ante resubida el
      cerebro foldeó 1 vez de 94 en el spot estricto y 0 en river
      (verificación en ``docs/verificacion_freno_resubida.md``).
      Interruptor ``reraised_brake``: en False (el default de
      TODO lo adoptado) la decisión es bit a bit la de siempre y
      ninguna perilla de esta familia mueve nada. Con el freno
      activo y ``hero_was_reraised`` con ``to_call`` > 0:
      (1) la puerta de continuación se endurece con
      ``reraised_brake_rel_margin`` (preflop, escala relativa) o
      ``reraised_brake_margin`` (postflop, absoluto), más
      ``reraised_brake_river_extra_margin`` en river cuando la
      calle trae >= ``reraised_brake_river_min_raises`` subidas
      del rival — el recálculo contra rango fuerte de la regla,
      sumado al desplazamiento de memoria existente;
      (2) TOPE DURO: sin la mejor mano (grado de nuts ``NUTS``;
      preflop no hay grado y toda mano cuenta como no-nuts) el
      RAISE queda prohibido en ese spot, aunque la equity contra
      aleatorias sea alta — el margen solo endurece la puerta de
      continuación y la de raise es aparte, por eso el tope es
      una puerta propia y no un desplazamiento más;
      (3) el CALL solo se permite para ver la carta: proyecto
      real (``strong_outs`` >= ``reraised_brake_min_strong_outs``,
      solo flop/turn — en river no hay carta que ver) y precio
      barato (``to_call / (pot + to_call)`` <=
      ``reraised_brake_max_call_pot_frac`` y ``to_call`` <=
      ``reraised_brake_max_call_stack_frac`` del stack), además
      de pasar la puerta de continuación endurecida: el freno
      solo recorta, nunca convierte un fold en call;
      (4) si la resubida cubre al héroe (``to_call`` >=
      ``hero_stack``), FOLD salvo nuts. En doble board «trae lo
      mejor» = grado NUTS en al menos un board (suposición
      declarada en el doc). Los valores de las perillas son los
      de la especificación del informe (§4) como punto de
      partida a medir en banco: nada de esta familia está
      adoptado en ningún perfil ni marcha.
    - Rescate de la ciega chica barata (Cuadrilla F1,
      2026-12-08, ``docs/fuga_sb_preflop.md``): la fuga del
      corte D de la verificación — la SB foldea preflop por
      media ciega con equity 0.44–0.47 contra pot odds 0.25
      porque el piso relativo no mira el precio.
      ``preflop_sb_cheap_complete`` (False por defecto en todo
      lo adoptado = identidad exacta): activo, el fold preflop
      de la SB en board sencillo se convierte en CALL cuando
      igualar cuesta <= ``preflop_sb_cheap_complete_max_bb``
      ciegas grandes y la equity ajustada supera las pot odds
      + ``preflop_sb_cheap_complete_min_edge``. Es un rescate
      del fold, no una puerta nueva: solo vive donde la
      decisión ya era FOLD, nunca sube y no toca doble board.
    - Tamaños condicionales por spot (ronda de tamaños 2026-11-06,
      ``docs/tamanos_shanky.md``): la escalera de equity
      (``sizing_tiers``) no mira la mano, el board, la calle ni el
      bote; estas candidatas fijan la fracción SOLO en el spot que
      las define, y solo sustituyen el TAMAÑO — nunca abren la
      puerta de apuesta, salvo PROTECCIÓN, que es justo el hueco
      que cubre. Todas inactivas por defecto (None = la escalera de
      siempre decide):
      ``induce_fraction`` (INDUCCIÓN, doctrina del usuario contra
      la referencia Shanky, que en este spot apotea: flop/turn sin
      apuesta enfrente, board simple, mano hecha —tercia o mejor—
      con proyecto propio de color a las nuts → esta fracción en
      vez de la escalera); ``nuts_pot_tiers`` (BOTE_NUTS: con las
      nuts sin apuesta enfrente, bandas ``(tope del bote en
      ciegas grandes, fracción)`` en orden ascendente; la primera
      banda cuyo tope cubre el bote fija la fracción y fuera de
      bandas manda la escalera — espejo de la regla de NIT que
      apotea el color a las nuts con bote ≤ 8 y apuesta 67 % con
      bote mayor); ``nuts_street_fractions`` (ESCALADA_CALLE:
      fracción por calle ``(flop, turn, river)`` con las nuts sin
      apuesta enfrente; una calle en None deja esa calle a la
      escalera); precedencia entre las tres: INDUCCIÓN →
      ESCALADA_CALLE → BOTE_NUTS → escalera, y se miden en brazos
      separados, nunca combinadas; ``protect_fraction`` /
      ``protect_min_equity`` / ``protect_min_opponents``
      (PROTECCIÓN, aprobada por el usuario: flop/turn sin apuesta
      enfrente, board simple MOJADO, mano hecha —tercia o mejor—,
      al menos ``protect_min_opponents`` rivales y equity entre
      ``protect_min_equity`` y la puerta de apuesta → apuesta
      ``protect_fraction`` en vez del check de hoy);
      ``checkraise_fraction`` / ``checkraise_min_equity`` /
      ``checkraise_positions`` (CHECK_RAISE: héroe en posición
      temprana con las nuts y equity >= ``checkraise_min_equity``;
      sin apuesta enfrente y con alguien por actuar detrás, CHECK
      trampa en vez de la apuesta por valor; tras pasar y enfrentar
      apuesta, la resubida usa esta fracción aunque la escalera o
      la puerta genérica dieran menos o solo igualada — espejo de
      la regla `position = first + check + nuts → raisepot` del
      esqueleto Cash de Shanky). La jugada que fijó el tamaño se
      declara en la explicación (``sizing_play``).
    - Auditoría de DOBLE BOARD (2026-11-07, ``docs/plo6_doble.md``
      §9): candidatas SOLO de esta variante, inactivas por defecto
      — con los valores de fábrica la decisión en doble board es
      idéntica a la de siempre. ``db_preflop_penalty_scale``:
      escala de la penalización por disparidad de
      ``adjust_double_board`` SOLO preflop, donde los dos boards
      están vacíos y equity_board1/equity_board2 son variables
      intercambiables: la disparidad no trae información de la
      mano, es ruido de Monte Carlo, y la penalización lo grava
      (hueco G1). 1.0 = comportamiento de siempre; 0.0 = preflop
      sin impuesto de ruido (el bono de scoop, que sí es propiedad
      de la mano, se mantiene). ``db_raises_preflop_rel_margin_
      per_raise`` / ``db_reraised_preflop_rel_margin``: gemelos de
      la memoria de subidas general pero SOLO en doble board y
      solo preflop — la medición de board sencillo que dejó los
      generales en 0 no se transfiere a esta variante, cuyas
      equities se comprimen hacia la cuota justa (hueco G6).
      ``db_quarter_stress`` (0..1): estrés de cuarteo al CONTINUAR
      postflop en doble board — el rango que apuesta en dos boards
      se concentra en el board débil del héroe, así que la equity
      de continuación se recalcula con la equity del board débil
      reducida en esa fracción (1.0 = el board débil vale 0 al
      igualar: el valor medido contra rangos fuertes del spot G5).
      Como el descuento por rango, SOLO toca la comparación de
      continuación: ni la puerta de raise ni la de apuesta.
      ``db_bomb_spr_raise_shift``: candidata del Punto 3 de
      la cola de mejoras en BOMBA (2026-11-12; diseño
      declarado antes de medir en
      ``benchmarks/db_bomba_estado.md``). Desplazamiento que
      se suma SOLO a la puerta de raise postflop en doble
      board al enfrentar apuesta, cuando el SPR de
      compromiso —``hero_stack / (pot − to_call)``, el bote
      tal como estaba antes de la apuesta enfrentada— cae
      en [3.0, 5.0] y la mano trae la forma fuerte/débil de
      raise del Libro bomba: board fuerte
      ``max(equity_board1, equity_board2) ≥ 0.80`` y
      disparidad ``|eq1 − eq2| ≥ 0.35`` (en la captura
      bomba, las 6 subidas con esa forma fueron sin
      respaldo; 5 caían en esa banda de SPR). No toca la
      continuación, ni la apuesta sin apuesta enfrente, ni
      los tamaños. 0.0 = identidad (la puerta puede cumplir
      la forma, pero sin desplazamiento no se aplica nada).
      ``db_strong_stress`` (0..1) y ``db_strong_partner_
      attenuation`` (0..1): la candidata §10 — estrés simétrico
      sobre el board FUERTE, pero solo cuando la mano fuerte es
      vulnerable: el grado de nuts de ese board es SEGUNDA_NUTS
      o inferior (firma (c) del Libro de Pagos: segunda-mejor) o
      la mano es una escalera con empate real enumerado (firma
      (b): empatable). La lectura de protección del compañero
      atenúa el estrés según la fracción de las vías de amenaza
      (pares que empatan o ganan en el board fuerte) que usan
      cartas del socio conocido (``DecisionState.partner_hand``):
      estrés efectivo = estrés × (1 − atenuación × fracción
      bloqueada). Con atenuación 1.0 y todas las vías bloqueadas
      el estrés se apaga: la mano empatable deja de serlo.
      ``db_strong_components``: máscara de componentes de la
      §10 — ``"ambos"`` (default) dispara EMPATE y SEGUNDA_MEJOR
      con la atenuación sobre la unión de las vías activas (el
      comportamiento medido en la ronda §10); ``"empate"`` es la
      variante estrecha (2026-11-08): SEGUNDA_MEJOR no dispara
      solo, y si un spot trae ambos componentes el estrés aplica
      por el EMPATE con la atenuación calculada SOLO sobre las
      vías de empate; ``"segunda_mejor"`` es el complemento.
      Cualquier otro valor se comporta como ``"ambos"``
      (declarado). Con el estrés en 0 la máscara no hace nada.
    - Equity condicionada por rangos (2026-11-09,
      ``docs/plo6_doble.md`` §13): la candidata raíz, no un
      parche de umbral. ``db_range_alpha`` (default 0.0 =
      apagada): al enfrentar una apuesta postflop en doble
      board con el conteo de acciones agresivas del apostador
      plomeado en el estado (``bettor_aggressive_actions``),
      la equity de CONTINUACIÓN se estima contra el rango del
      apostador condicionado por su línea: cada rollout de la
      simulación se pesa con la verosimilitud de que una mano
      con su fuerza hecha (clase treys sobre los boards
      parciales, el mayor de los dos boards) haya producido
      esa agresión acumulada, w = (0.10 + 0.90·s)^(α·A). La
      media ponderada pasa por el mismo ``adjust_double_board``
      y el mismo descuento por rango: solo cambia la entrada
      de la comparación de continuación (la puerta de raise y
      la de apuesta siguen con la equity ajustada uniforme).
      Con tamaño efectivo de muestra de los pesos < 8 la
      estimación se descarta y manda la uniforme. En 0.0 no se
      pide ninguna simulación extra y la decisión es bit a
      bit la de siempre.
    - Protección del socio como regla propia (2026-11-09,
      ``docs/plo6_doble.md`` §15): ``db_partner_protection``
      (κ, 0..1, default 0.0 = apagada). La doctrina DB del
      Ingeniero — la ventaja real del equipo es la
      PROTECCIÓN: si el socio trae los bloqueadores, la mano
      de un solo board se defiende — medida por fin SOLA, no
      como atenuación del estrés de §10. Al enfrentar apuesta
      postflop en doble board con la mano del socio conocida
      y la forma de disparidad del Libro (board fuerte
      ≥ 0.70, débil ≤ 0.35, disparidad ≥ 0.40), se enumeran
      las vías que EMPATAN o GANAN la mano del héroe en su
      board fuerte (el método de §10) y la fracción ``f`` que
      usa cartas del socio; la equity de CONTINUACIÓN se
      recomputa aliviando la penalización por disparidad en
      κ·f. La equity simulada ya trae al socio muerto (la
      inyección de la mesa): la regla no la toca ni fabrica
      equity en el board débil; alivia solo el impuesto
      plano cuya justificación parcial son las firmas (b) y
      (c) del Libro. Sin socio, sin forma o sin vías vivas
      no hay regla. No se apila con la equity por rangos ni
      con los estreses: si alguno está activo, no aplica.
    - Lectura categórica del rango rival (2026-11-09,
      ``docs/plo6_doble.md`` §16): ``db_read_classes``
      (default False = apagada), el componente v2 de
      CEREBRO_2. Al enfrentar una apuesta postflop en doble
      board con el conteo del apostador plomeado, la equity
      de CONTINUACIÓN se estima contra su rango como
      distribución sobre CLASES NOMBRADAS por board
      (``range_read``: set/trío, color a las nuts, proyecto
      de color alto…), actualizada por su línea con la tabla
      de verosimilitudes declarada de ese módulo — el tamaño
      de la acción actual y si es resubida entran por cubeta
      — y con la poda por bloqueadores hecha por el propio
      mazo (la clase que necesita una carta muerta no se
      muestrea). La posterior se expone en la explicación
      nombrando las clases, junto al prior podado y al
      TECHO DE LA MESA (la probabilidad de que algún rival
      tenga una clase pagadora, §13.8): el techo se expone
      en todo postflop con el componente activo, se enfrente
      o no apuesta. Como §13, solo cambia la entrada de la
      comparación de continuación y con ESS < 8 manda la
      uniforme. No se apila con ``db_range_alpha``, los
      estreses §9.4/§10 ni la protección §15: si alguno está
      activo, la lectura no aplica (se mide sola).
    """

    safety_margin: float = 0.03
    # Piso de margen de continuación postflop (auditoría de fugas
    # 2026-12-13, candidata 1 «calls finos»): si vale > 0, el margen
    # de continuación postflop compuesto (safety_margin + posición +
    # memoria de subidas) no puede quedar por debajo de este piso:
    # no se paga con equity ajustada < pot odds + piso. SOLO postflop
    # (el preflop tiene su puerta relativa y su frente congelado).
    # 0.0 = apagado = identidad exacta (la guarda es ``> 0.0``).
    cont_call_margin_floor: float = 0.0
    # Piso de margen de continuación PREFLOP sin resubida (auditoría
    # de fugas 2026-12-13, candidata 3; congelación de preflop
    # levantada SOLO para su banco, orden del Ingeniero 2026-12-14):
    # si vale > 0, en preflop enfrentando apuesta y fuera del spot
    # D6 (el héroe no apostó/subió en la calle y le resubieron
    # encima), la puerta relativa de continuación no puede quedar
    # por debajo de pot_odds_rel + piso * n_players (el piso está en
    # escala absoluta de equity: es el espejo preflop del piso
    # postflop de la candidata 1). La puerta con piso se topa en la
    # puerta de raise: el knob solo convierte CALL en FOLD, nunca
    # RAISE en FOLD. 0.0 = apagado = identidad exacta (la guarda es
    # ``> 0.0``).
    preflop_cont_margin_floor: float = 0.0
    # Desplazamiento de la puerta de RAISE postflop enfrentando
    # apuesta (banco de autopsia C2, liga de cash 2026-12-14): si
    # vale != 0, postflop y solo con ``to_call > 0`` la puerta de
    # raise sube en este desplazamiento; la subida marginal cae
    # por el fall-through existente a la igualada (o al fold si
    # tampoco pasa la puerta de continuación). No toca preflop,
    # no toca la apuesta sin apuesta enfrente (``to_call == 0``)
    # ni la puerta de continuación. 0.0 = apagado = identidad
    # exacta (la guarda es ``!= 0.0``).
    postflop_facing_raise_shift: float = 0.0
    # Piso de margen de continuación SOLO DE TURN para CALLs
    # enfrentando apuesta (re-análisis de ligas 2026-12-14,
    # candidata 1: los calls de turn en PLO5 pierden en los 6
    # modelos de la liga): si vale > 0, SOLO en turn y SOLO con
    # ``to_call > 0`` el margen de continuación postflop compuesto
    # no puede quedar por debajo de este piso. No toca flop ni
    # river, no toca la puerta de raise, no toca el check sin
    # apuesta enfrente ni el preflop (frente congelado), y se
    # compone con ``max`` sobre el margen ya calculado (incluido
    # el piso general ``cont_call_margin_floor``, que sigue en
    # 0.0). 0.0 = apagado = identidad exacta (la guarda es
    # ``> 0.0``).
    turn_call_margin_floor: float = 0.0
    raise_edge: float = 0.15
    raise_min_equity: float = 0.55
    bet_min_equity: float = 0.60
    one_sided_penalty: float = 0.20
    scoop_bonus: float = 0.05
    # Preflop en escala relativa (cuota justa = 1.0). Solo preflop.
    preflop_rel_margin: float = -0.12
    preflop_rel_floor: float = 1.02
    preflop_raise_rel_edge: float = 0.50
    preflop_raise_min_rel: float = 1.15
    # Ajuste por posición (ver docstring del módulo y docs/posicion.md).
    # Por defecto, el paquete adoptado tras la medición en banco; un
    # diccionario vacío o en ceros reproduce el comportamiento previo.
    # El postflop queda sin desplazamiento adoptado (vacío).
    position_preflop_margin_shift: dict[str, float] = field(
        default_factory=lambda: dict(_ADOPTED_PREFLOP_MARGIN_SHIFT)
    )
    position_preflop_floor_shift: dict[str, float] = field(
        default_factory=lambda: dict(_ADOPTED_PREFLOP_FLOOR_SHIFT)
    )
    position_postflop_margin_shift: dict[str, float] = field(default_factory=dict)
    # Memoria de subidas y still-to-act (auditoría Shanky §3.1/§3.3):
    # desplazamientos de la puerta de continuación en 0 (dato
    # plomeado y declarado, sin uso). Los candidatos se midieron en
    # bancos pareados y NO se adoptaron (docs/faltantes_shanky.md
    # §6.1/§6.3): quedan en 0 por medición, no por omisión.
    raises_preflop_rel_margin_per_raise: float = 0.0
    raises_postflop_margin_per_raise: float = 0.0
    reraised_preflop_rel_margin: float = 0.0
    reraised_postflop_margin: float = 0.0
    still_to_act_preflop_rel_margin_per_player: float = 0.0
    # Coordinación de equipo (ronda de afinación 2026-11-06; ver el
    # docstring de la clase y docs/afinacion.md). Inactivos por
    # defecto: 0.0 / None = la decisión es la individual de siempre.
    team_call_carry: float = 0.0
    team_no_expel: float = 0.0
    team_invite_fraction: float | None = None
    team_invite_partner_min_equity: float = 0.25
    team_invite_min_combined: float = 0.60
    team_sandwich_min_combined: float | None = None
    team_escalation_min_combined: float | None = None
    team_escalation_fraction: float = 1.0
    # REGLA DE ATAQUE ENTRE SOCIOS (orden del Ingeniero
    # 2026-11-12; docs/ataque_entre_socios.md): nacida ACTIVA —
    # es mandato de cierre del programa, no candidata a cribado.
    # En el estado «solos» (ningún rival vivo: solo el héroe y
    # sus socios activos) la capa de equipo se apaga y el héroe
    # decide su política individual contra los socios como
    # DESCONOCIDOS: las cartas de los socios quedan muertas pero
    # sus manos no se conocen. False = comportamiento anterior
    # exacto (interruptor de la prueba de identidad).
    team_attack_when_alone: bool = True
    # El socio FOLDEADO está fuera (corrección D3, orden del
    # Ingeniero 2026-11-10; auditorías de equipo §5/D3): con
    # True, las rutas de inyección pasan sus cartas como
    # MUERTAS del simulador (salen del mazo, no contienden) y la
    # equity del héroe se computa contra el campo vivo real.
    # Con False queda la aproximación histórica declarada en
    # 2026-11-05: el foldeado sigue como contendiente «fantasma»
    # con su mano real y la equity sale menor, nunca inflada.
    # El valor corregido (True) es el comportamiento objetivo;
    # el conmutable existe para medir el antes/después en los
    # bancos pareados de pareja.
    folded_partner_dead_only: bool = True
    # Equity contra rangos en la puerta de igualar (misma ronda):
    # descuento multiplicativo sobre la equity al continuar frente a
    # una apuesta con subida en la calle; extra en ciegas. 0 = sin
    # uso (la comparación es la de siempre).
    range_discount_preflop: float = 0.0
    range_discount_postflop: float = 0.0
    range_discount_blind_extra: float = 0.0
    # Freno ante resubida (orden del Ingeniero 2026-12-08; ver
    # el docstring de la clase y docs/freno_resubida.md).
    # Interruptor en False en todo lo adoptado: identidad exacta
    # probada en tests/test_freno_resubida.py. Los umbrales son
    # los de la especificación (§4 del informe) como punto de
    # partida a medir; ninguno está adoptado.
    reraised_brake: bool = False
    reraised_brake_margin: float = 0.05
    reraised_brake_rel_margin: float = 0.15
    reraised_brake_river_extra_margin: float = 0.10
    reraised_brake_river_min_raises: int = 2
    reraised_brake_min_strong_outs: int = 8
    reraised_brake_max_call_pot_frac: float = 0.25
    reraised_brake_max_call_stack_frac: float = 0.25
    # Rescate de la ciega chica barata (Cuadrilla F1, 2026-12-08;
    # docs/fuga_sb_preflop.md): la fuga medida en el banco real
    # — BASE foldeando la SB preflop por 5 fichas con equity
    # 0.442–0.470 contra pot odds 0.25 (manos 797, 789, 799,
    # 810, 812; verificación en docs/verificacion_freno_
    # resubida.md, corte D). La puerta que foldea es el PISO
    # relativo (0.94 ⇒ 0.47 absoluto heads-up), que no mira el
    # precio: con igualar costando ≤ 1 BB y la equity por
    # encima de las pot odds + el borde, foldear tira fichas.
    # Interruptor en False en todo lo adoptado (identidad
    # exacta); activo, SOLO convierte en CALL el fold preflop
    # de la SB en board sencillo cuando ``to_call`` <=
    # ``preflop_sb_cheap_complete_max_bb`` ciegas grandes y la
    # equity ajustada supera ``pot_odds`` +
    # ``preflop_sb_cheap_complete_min_edge``. Nunca sube, nunca
    # toca otro spot: ni otra posición ni postflop. DOBLE
    # BOARD NO LO HEREDA: la puerta exige board sencillo y el
    # preflop de doble board queda bit a bit como está aunque
    # una marcha arme la perilla — la equity que el informe
    # midió es la de board sencillo, y la combinada de dos
    # boards se comprime hacia la cuota justa (la misma razón
    # del hueco G6: lo medido en board sencillo no se
    # transfiere a la variante sin banco propio).
    preflop_sb_cheap_complete: bool = False
    preflop_sb_cheap_complete_max_bb: float = 1.0
    preflop_sb_cheap_complete_min_edge: float = 0.10
    # Tamaños condicionales por spot (ronda de tamaños 2026-11-06;
    # ver el docstring de la clase y docs/tamanos_shanky.md).
    # Inactivos por defecto: None = la escalera de equity decide el
    # tamaño, como siempre.
    induce_fraction: float | None = None
    nuts_pot_tiers: tuple[tuple[float, float], ...] | None = None
    nuts_street_fractions: tuple[
        float | None, float | None, float | None
    ] | None = None
    protect_fraction: float | None = None
    protect_min_equity: float = 0.40
    protect_min_opponents: int = 2
    checkraise_fraction: float | None = None
    checkraise_min_equity: float = 0.70
    checkraise_positions: tuple[str, ...] = ("UTG", "MP")
    # Auditoría de doble board (2026-11-07; ver el docstring de la
    # clase y docs/plo6_doble.md §9). SOLO doble board; inactivas
    # por defecto: 1.0 / 0.0 = la decisión en doble board es la de
    # siempre (identidad probada en tests/test_brain_db_audit.py).
    db_preflop_penalty_scale: float = 1.0
    db_raises_preflop_rel_margin_per_raise: float = 0.0
    db_reraised_preflop_rel_margin: float = 0.0
    db_quarter_stress: float = 0.0
    # Punto 3 de la cola bomba (2026-11-12): desplazamiento
    # de la puerta de RAISE postflop en doble board al
    # enfrentar apuesta, solo con SPR de compromiso en
    # [3.0, 5.0] y forma fuerte/débil (fuerte ≥ 0.80,
    # disparidad ≥ 0.35). Ver el docstring de la clase.
    # SOLO doble board; 0.0 = identidad.
    db_bomb_spr_raise_shift: float = 0.0
    # Candidata §10 (2026-11-08; docs/plo6_doble.md §10): estrés
    # del board fuerte vulnerable + protección del compañero.
    # SOLO doble board; inactivas por defecto (0.0 = sin estrés:
    # identidad probada en tests/test_brain_db_strong.py).
    db_strong_stress: float = 0.0
    db_strong_partner_attenuation: float = 0.0
    # Máscara de componentes de la §10 (variante estrecha,
    # 2026-11-08): "ambos" = la §10 de siempre (default:
    # identidad probada en tests/test_brain_db_empate.py);
    # "empate" / "segunda_mejor" dejan fuera el otro componente.
    db_strong_components: str = "ambos"
    # Equity condicionada por rangos (2026-11-09; ver el
    # docstring de la clase y docs/plo6_doble.md §13). SOLO
    # doble board postflop al enfrentar apuesta; 0.0 = apagada
    # (identidad probada en tests/test_brain_db_range.py).
    db_range_alpha: float = 0.0
    # Modo de fuerza de la verosimilitud (iteración v1.1 tras
    # la puerta sucia de la v1, §13.6): "max" = la v1 (el mejor
    # board del apostador); "valor" = su valor de dos boards
    # con la regla de la casa — media menos la penalización
    # por disparidad de esta Policy —; "media" = la media de
    # ambos boards. Sin efecto con db_range_alpha en 0.
    db_range_strength_mode: str = "max"
    # Protección del socio como regla propia (2026-11-09;
    # docs/plo6_doble.md §15): κ de alivio de la penalización
    # por disparidad según la fracción enumerada de vías de
    # empate/derrota del board fuerte que bloquea el socio
    # conocido. SOLO doble board postflop al enfrentar
    # apuesta, con socio conocido y la forma de disparidad
    # del Libro; 0.0 = apagada (identidad probada en
    # tests/test_brain_db_protection.py). No se apila con
    # db_range_alpha ni con los estreses (si alguno está
    # activo, la protección no aplica).
    db_partner_protection: float = 0.0
    # Lectura categórica del rango rival (2026-11-09;
    # docs/plo6_doble.md §16): el componente v2 de
    # CEREBRO_2 — el rango del apostador como distribución
    # sobre CLASES NOMBRADAS por board (range_read), con la
    # tabla de verosimilitudes declarada de ese módulo, la
    # poda por bloqueadores hecha por el mazo y el techo de
    # la mesa expuesto. SOLO doble board postflop; False =
    # apagada (identidad probada en
    # tests/test_brain_db_read.py). No se apila con
    # db_range_alpha, los estreses ni la protección (si
    # alguno está activo, la lectura no aplica).
    db_read_classes: bool = False
    # Tabla de verosimilitudes de la lectura (2026-11-09;
    # docs/plo6_doble.md §19.2, componentes 1 y 2 de la
    # corrección F-1): "v1" = la tabla del diseño §16.4
    # (identidad); "v2_calle" = v1 recalibrada por calle
    # contra la población medida; "v2" = v2_calle más el
    # factor de tamaño de la acción actual. Solo muerde con
    # db_read_classes activo; las v2 viven en range_read y
    # se ajustan con benchmarks/fit_db_read_v2.py.
    # (2026-11-11, Punto 1 de la cola bomba): "bomba" = la
    # v1 recalibrada por calle y tamaño contra la población
    # de los bloques bomba (range_read.LIKELIHOOD_BOMBA;
    # ajuste benchmarks/bomba/fit_lectura_bomba.py, diseño
    # en benchmarks/db_bomba_estado.md). Candidata apagable:
    # el default sigue en "v1" y nada cambia sin nombrarla.
    db_read_table: str = "v1"
    # Precio de ver la nuestra (§19.2, componente 3 — la
    # regla del Ingeniero): en el FLOP de doble board, con
    # apuesta de precio bajo (to_call / pot <=
    # db_f1_price_pot_frac_max) y proyecto real cuya
    # probabilidad de mejora MEDIDA con el motor (range_read
    # .draw_improvement_probability) alcanza
    # db_f1_price_min_improve, el umbral de continuación
    # baja en db_f1_price_relief. 0.0 = apagado (identidad:
    # ni siquiera se computa la probabilidad de mejora).
    db_f1_price_relief: float = 0.0
    db_f1_price_pot_frac_max: float = 0.50
    db_f1_price_min_improve: float = 0.25
    db_f1_price_samples: int = 600
    # Check-raise como alternativa al fold (§19.2,
    # componente 4): donde la decisión sería FOLD aun tras
    # los componentes 1–3, si la lectura aplicó y su equity
    # de continuación quedó a db_f1_checkraise_max_gap del
    # umbral efectivo (y >= db_f1_checkraise_min_equity),
    # el héroe trae el bloqueador del color a las nuts en
    # algún board y la masa posterior débil del apostador
    # alcanza db_f1_checkraise_weak_mass, la variante RAISE
    # sustituye al fold en flop o turn. False = apagado
    # (identidad).
    db_f1_checkraise: bool = False
    db_f1_checkraise_max_gap: float = 0.12
    db_f1_checkraise_min_equity: float = 0.30
    db_f1_checkraise_weak_mass: float = 0.45
    # FRENO ANTE RESUBIDA en doble board (2026-12-08, Cuadrilla C;
    # docs/freno_db_holdem.md): el tope duro del informe de Nena
    # §4 adaptado a dos boards. SOLO doble board postflop, SOLO
    # cuando la acción le volvió resubida al héroe
    # (``hero_was_reraised``). «Traer lo mejor» se define POR
    # BOARD con el grado de nuts efectivo (``db_nut_infos``):
    # NUTS en ambos boards = la mejor mano plena (el freno no
    # ata); NUTS en un solo board = medio bote asegurado (el
    # freno ata solo si la equity del otro board cae bajo la
    # cuota justa); NUTS en ninguno = freno pleno: prohibido
    # resubir, igualar solo con proyecto real
    # (``db_reraised_brake_min_strong_outs`` outs fuertes en algún board) y
    # precio barato (pot odds <= ``db_reraised_brake_max_call_pot_frac`` y
    # to_call <= ``db_reraised_brake_max_call_stack_frac`` * hero_stack) en
    # flop/turn, y fold en river o ante all-in rival (con un
    # board NUTS el all-in se juzga por precio: medio bote ya
    # es del héroe). La equity del test de precio es la de
    # continuación con el descuento extra del freno
    # (``db_reraised_brake_range_discount``: el «recalcular contra rango
    # fuerte» del §4.1 dentro de esta regla; 0.0 = se usa la
    # equity de continuación tal cual, que ya trae el
    # ``range_discount_postflop`` que la medición fije).
    # False = apagado (identidad probada en
    # tests/test_freno_db_holdem.py: ni se computa el veredicto).
    db_reraised_brake: bool = False
    db_reraised_brake_max_call_pot_frac: float = 0.25
    db_reraised_brake_max_call_stack_frac: float = 0.25
    db_reraised_brake_min_strong_outs: int = 8
    db_reraised_brake_range_discount: float = 0.0
    # PUERTA DE SHOWDOWN en doble board (candidata 2 de la
    # auditoría de fugas 2026-12-13; docs/auditoria_fugas_2026-12-13.md
    # en plo6-engine): en las manos reales mostradas en DB, el 75%
    # cobró NADA del bote (z −2.81) — el cerebro llega al showdown
    # pagando con fuerza de UN solo board. La puerta: SOLO doble
    # board, SOLO turn/river y SOLO enfrentando apuesta — si la
    # equity del board DÉBIL (la menor de equity_board1/2, que ya
    # trae el potencial de mejora vía Monte Carlo) cae bajo el piso
    # ``db_showdown_gate_weak_floor_mult`` × cuota justa
    # (1/(rivales+1)), la decisión es FOLD: no se paga por ver ni
    # por mostrar una mano que en un board va donada. Ayuda SOLO a
    # doble board; no toca board simple, preflop ni flop.
    # False = apagada (identidad: ni se evalúa el piso ni se
    # escribe la clave en la explicación;
    # tests/test_puerta_db_showdown.py).
    db_showdown_gate: bool = False
    db_showdown_gate_weak_floor_mult: float = 1.0
    # GUARDA DE PAGO BARATO EN RIVER de la puerta de showdown
    # (ampliación del Ingeniero en llamada de voz, 2026-12-14
    # ~09:45 CST): la formulación de la puerta NO mira el precio
    # — su piso es mult × cuota justa (1/(rivales+1)), que no
    # depende ni del pozo ni de ``to_call`` — así que en river,
    # con un pozo grande y un pago de pocas fichas, la puerta
    # foldeaba manos cuya equity necesaria era mínima (medido en
    # el banco de la puerta, serie 3,600,000: de 344 disparos en
    # river, 204 (59.3%) tenían ``to_call`` ≤ 10 ciegas). Con la
    # guarda armada, la puerta NO dispara en river si el pago es
    # barato: ``to_call`` ≤ ``db_showdown_gate_cheap_max_bb``
    # ciegas grandes O cuota de precio (``pot_odds``) ≤
    # ``db_showdown_gate_cheap_max_pot_odds``. Solo river (en
    # turn aún queda una calle por pagar); solo bloquea disparos,
    # nunca crea folds nuevos. False = apagada (identidad: ni se
    # evalúa; tests/test_puerta_db_guardia_barata.py).
    db_showdown_gate_cheap_river_guard: bool = False
    db_showdown_gate_cheap_max_bb: float = 10.0
    db_showdown_gate_cheap_max_pot_odds: float = 0.10
    # MARGEN EXTRA DE RIVER EN DOBLE BOARD (candidata 2 del
    # re-análisis de ligas 2026-12-14;
    # docs/reanalisis_ligas_2026-12-14.md §2a/§3 y
    # docs/banco_river_db_resultado.md): la última decisión CALL
    # en river en PLO5DB es el bucket perdedor más limpio de los
    # cerebros DB. NO es la puerta de showdown (esa foldeaba por
    # fuerza del board débil sin mirar precio, firmó EN CONTRA y
    # sigue apagada) ni el freno DB (no firmó, apagado): esta
    # perilla endurece el PRECIO del call final — si vale > 0, en
    # doble board, SOLO river y SOLO enfrentando apuesta, el
    # margen de continuación sube en este extra, topado en la
    # puerta de raise (la perilla solo convierte CALL en FOLD,
    # jamás RAISE en FOLD, como el piso preflop de la candidata
    # 3). GUARDA DE PAGO BARATO INTEGRADA (doctrina del Ingeniero
    # en llamada 2026-12-14: pozo grande y pago barato teniendo
    # algo ⇒ se paga): si ``to_call`` ≤
    # ``db_river_call_cheap_max_bb`` ciegas grandes O la cuota
    # ``pot_odds`` ≤ ``db_river_call_cheap_max_pot_odds``, el
    # extra NO se aplica — la fuga que se ataca es el call de
    # river CARO, nunca el barato. No toca board simple (su
    # river/call se vigila, no es este banco), ni turn/flop, ni
    # preflop, ni la apuesta sin apuesta enfrente. 0.0 = apagado
    # = identidad exacta (la guarda es ``> 0.0``;
    # tests/test_db_river_call_margen.py).
    db_river_call_extra_margin: float = 0.0
    db_river_call_cheap_max_bb: float = 10.0
    db_river_call_cheap_max_pot_odds: float = 0.10
    # PUERTA DE INVERSIÓN ALTA (diagnóstico de equipo 2026-12-17,
    # fuga NUEVA 2 de cash: la banda de inversión 50+ bb CON
    # showdown pierde −121,793 bb en el cribado de equipo; el daño
    # no es «mostrar», es «mostrar con 50+ bb metidas»): si vale
    # > 0, POSTFLOP y SOLO enfrentando apuesta, cuando el CALL
    # haría cruzar la inversión TOTAL del héroe en la mano
    # (``total_invested_pct`` del stack inicial, convertido a bb,
    # más el call) el umbral ``high_invest_call_threshold_bb``,
    # el margen de continuación sube en este extra — topado en la
    # puerta de raise, como la candidata de river DB: la perilla
    # solo convierte CALL en FOLD, jamás RAISE en FOLD. GUARDA DE
    # PAGO BARATO (misma doctrina y mismo patrón que la de river
    # DB, orden del Ingeniero 2026-12-14): si ``to_call`` ≤
    # ``high_invest_call_cheap_max_bb`` ciegas O la cuota
    # ``pot_odds`` ≤ ``high_invest_call_cheap_max_pot_odds``, el
    # extra NO se aplica. Sin ``total_invested_pct`` declarado la
    # perilla no actúa (no hay dato de inversión de la mano). No
    # toca preflop (frente congelado), ni el check/bet sin apuesta
    # enfrente, ni los calls que no cruzan el umbral. 0.0 =
    # apagado = identidad exacta (la guarda es ``> 0.0``;
    # tests/test_high_invest_call_gate.py).
    high_invest_call_extra_margin: float = 0.0
    high_invest_call_threshold_bb: float = 50.0
    high_invest_call_cheap_max_bb: float = 10.0
    high_invest_call_cheap_max_pot_odds: float = 0.10
    # (equity ajustada mínima, fracción del bote tras igualar), de mayor a menor
    sizing_tiers: tuple[tuple[float, float], ...] = (
        (0.75, 1.0),
        (0.65, 0.75),
        (0.0, 0.50),
    )
    # Multiplicador de tamaño por calle postflop (flop, turn,
    # river) sobre la fracción de la escalera ``sizing_tiers``
    # (auditoría de sizing 2026-12-18, docs/auditoria_sizing_
    # 2026-12-18.md: la cubeta de fracción 0.33–0.66 —donde cae el
    # escalón bajo de la escalera— pierde en flop y turn contra el
    # campo PPL y en la liga; el multiplicador permite subir ese
    # escalón por calle sin tocar los demás mecanismos). Se aplica
    # SOLO en la apuesta por valor (sin apuesta enfrente) y en la
    # subida por valor, tras ``_sizing_fraction`` y antes de las
    # candidatas de spot (INDUCCIÓN/ESCALADA_CALLE/BOTE_NUTS/
    # CHECK_RAISE fijan su propia fracción después) y del
    # ``max`` de ESCALADA de equipo. NO toca preflop (frente
    # congelado; su tamaño va por la vía relativa), ni el check,
    # ni los calls, ni la rama F-1 de doble board.
    # (1.0, 1.0, 1.0) = identidad exacta: la multiplicación por
    # 1.0 no altera la fracción (tests/test_sizing_street_mult.py).
    sizing_street_mult: tuple[float, float, float] = (1.0, 1.0, 1.0)
    # Equity condicionada por el rango del apostador en BOARD
    # SENCILLO, SOLO TURN Y RIVER (corrección del cerebro común,
    # 2026-12-18; diseño en docs/correccion_equity_rango_
    # diseno.md): el puerto a board sencillo de la §13 de doble
    # board (``db_range_alpha``), restringido a las dos calles
    # de la fuga dominante medida (diagnóstico de equipo
    # 2026-12-17: calls finales de river −116,227 bb, z −26.8,
    # y de turn −89,086 bb, z −18.6, en cash de equipo). Hoy la
    # equity que sostiene un CALL en board sencillo es la
    # uniforme contra manos ALEATORIAS (el ``range_discount``
    # plano vale 0.0 en las tres marchas C2 y además solo
    # dispara con subida en la calle): el rango que realmente
    # apuesta nunca entra. Con α > 0, en turn/river enfrentando
    # apuesta y con el conteo de acciones agresivas del
    # apostador plomeado por la mesa, se corre la MISMA
    # simulación (misma semilla: rollouts idénticos) pidiendo
    # la estimación ponderada por la verosimilitud de su línea,
    # w = (0.10 + 0.90·s)^(α·A) — s la fuerza HECHA de su mano
    # muestreada sobre el board conocido, A sus acciones
    # agresivas en la mano — y esa equity ponderada, con el
    # mismo descuento por rango de siempre encima, pasa a ser
    # la base de la comparación de continuación. La puerta de
    # raise y la de apuesta siguen con la equity ajustada
    # uniforme; la puerta de equipo hereda la continuación,
    # como en §13. Con ESS de los pesos < 8 manda la uniforme.
    # Limitaciones declaradas (las de §13.3 que aplican): el
    # tamaño de la apuesta actual no entra (solo el conteo de
    # agresión); la fuerza es de mano HECHA (los proyectos
    # puntúan bajo: en river la clase es exacta, en turn es
    # informativa); los demás rivales vivos quedan uniformes
    # (el apostador es el rival desconocido nº 0 de la
    # simulación: los repartos son iid, así que designarlo es
    # exacto). NO toca preflop (frente congelado) ni flop.
    # 0.0 = apagada: no se pide ninguna simulación extra y la
    # decisión es bit a bit la de siempre (identidad probada en
    # tests/test_sb_range_alpha.py).
    sb_range_alpha: float = 0.0
    # Escalado del condicionamiento anterior por el TAMAÑO de
    # la apuesta actual (corrección del cerebro común,
    # 2026-12-19; diseño en
    # docs/correccion_equity_rango_tamano_diseno.md): la v1 de
    # ``sb_range_alpha`` pondera la línea SOLO por el conteo de
    # acciones agresivas — limitación declarada de §13.3 que el
    # propio diseño de B5 dejó escrita («el tamaño de la
    # apuesta actual no entra»). El diagnóstico post-B5
    # (benchmarks/diagnostico_b5_on_2026-12-19.json) midió la
    # fuga que QUEDA con α=1.0 aplicado: los calls que CIERRAN
    # la acción en river siguen perdiendo con firma fuerte
    # (equipo: n=909, −24,219 bb, z −11.17; turn: n=668,
    # −12,821 bb, z −4.58) y el daño se concentra en los calls
    # caros (≥25 bb por pagar: n=2,520, −35,870 bb, z −5.90;
    # los de <10 bb están en cero, z −0.18). Una apuesta grande
    # frente al bote previo declara un rango más concentrado
    # que una chica con el mismo conteo de agresión — la §16 de
    # doble board ya clasifica la acción actual por cubeta de
    # tamaño; aquí el tamaño entra CONTINUO en el mismo
    # estimador, no como puerta nueva: con β > 0 el exponente
    # del peso pasa a α·A·(1 + β·r), con r = apuesta enfrentada
    # / bote previo (derivación de §16.4:
    # ``size_bucket_from_state`` — apuesta = to_call +
    # hero_committed, previo = pot − apuesta; previo ≤ 0 ⇒ r
    # al tope) y r topada a ``_SB_RANGE_BET_RATIO_CAP`` = 2.0.
    # Solo actúa dentro del disparo de ``sb_range_alpha``
    # (board sencillo, turn/river, conteo plomeado): con
    # α = 0 no corre nada, y con β = 0 el exponente es
    # EXACTAMENTE α·A — identidad bit a bit con la v1 medida
    # en B5 (tests/test_sb_range_bet_mult.py). NO es un piso
    # de margen: cambia la equity de entrada del estimador,
    # como la v1. Limitaciones declaradas: r se deriva del
    # estado con la aproximación de §16.4 (el bote del estado
    # menos la apuesta enfrentada); el tamaño de las acciones
    # agresivas PREVIAS sigue sin entrar (solo su conteo); la
    # fuerza sigue siendo de mano hecha.
    # 0.0 = apagado = identidad con la v1.
    sb_range_bet_mult: float = 0.0
    # Resolución DENTRO de clase de la fuerza del apostador
    # (corrección del cerebro común, 2026-12-20; diseño en
    # docs/correccion_equity_rango_fino_diseno.md): la
    # verosimilitud de ``sb_range_alpha`` mira la mano
    # muestreada del apostador SOLO por su clase treys (9
    # cubetas, ``_bettor_strengths``): dentro de una clase, la
    # mano a las nuts y la más débil de la clase pesan
    # IDÉNTICO (medido: en un board de color, el color a las
    # nuts, el medio y el débil reciben el mismo peso 0.1926
    # con exponente 4), aunque la frecuencia real de apuesta
    # crece con fuerza dentro de la clase. El diagnóstico
    # post-B6 (benchmarks/diagnostico_b6_on_2026-12-20.json)
    # midió la fuga que QUEDA con α=1 y β=1: los calls que
    # cierran la acción en turn/river siguen perdiendo con
    # firma (equipo: river n=748, −11,997 bb, z −5.81; turn
    # n=664, −11,356 bb, z −3.90; el héroe cobra solo el
    # 35.6 % de sus calls finales en el showdown) — la equity
    # condicionada sigue optimista justo en los spots donde
    # paga, porque el rango condicionado carga de más las
    # manos débiles DENTRO de cada clase fuerte. Con γ > 0 la
    # fuerza por board pasa a ser s + γ·(s_fina − centro_fino
    # de la clase), con s_fina = 1 − (score − 1)/7461 del
    # MISMO score treys (orden total de manos hechas) y el
    # centro fino = el valor fino del punto medio del
    # intervalo de scores de la clase: los centros de clase
    # no se mueven (la mezcla en γ=1 conserva el centro de
    # cada cubeta) y solo se añade la resolución interna —
    # la mano fuerte dentro de su clase pesa más, la débil
    # menos. Solo actúa dentro del disparo de
    # ``sb_range_alpha`` (board sencillo, turn/river): con
    # α = 0 no corre nada y con γ = 0 la fuerza es
    # EXACTAMENTE la de clase de siempre — identidad bit a
    # bit con la configuración medida en B6
    # (tests/test_sb_range_fine_blend.py). NO es un piso de
    # margen ni una puerta: cambia la verosimilitud del
    # estimador, como α y β. Limitaciones declaradas: la
    # fuerza sigue siendo de mano hecha (los proyectos
    # puntúan por su componente hecha); los demás rivales
    # vivos quedan uniformes; el ajuste puede cruzar
    # ligeramente la frontera entre clases vecinas (se topa
    # a [0, 1]).
    # 0.0 = apagada = identidad con la fuerza de clase.
    sb_range_fine_blend: float = 0.0
    # Suavizado del acantilado ESS de la MISMA ruta
    # (corrección del cerebro común, 2026-12-21; diseño en
    # docs/correccion_equity_rango_ess_diseno.md): la guarda
    # ESS ≥ 8 de §13 es binaria — si el tamaño efectivo de
    # los pesos cae bajo 8, la equity condicionada se
    # DESCARTA entera y la continuación se juzga con la
    # uniforme. La sonda de 2026-12-21
    # (benchmarks/sonda_ess_sb_range_2026-12-21.json: 10,800
    # llamadas al simulador con α=1, β=1, 60 sims) midió el
    # acantilado: con exponente e = α·A·(1 + β·r) < 6 la
    # guarda nunca descarta (0.0 %); con e ≥ 9 descarta el
    # 33.7 % de las semillas (hasta 83 % en la esquina
    # A≥5, r=2) — justo donde la corrección descartada es
    # la mayor del mapa (equity ponderada − uniforme ≈
    # −0.36…−0.59: la uniforme es la lectura optimista que
    # α/β existen para corregir) y donde el ESS descartado
    # no es polvo: mediana 5.2–7.8, pegado al umbral. El
    # diagnóstico post-B6 midió la fuga residual en los
    # calls que cierran la acción en turn/river perdiendo
    # en todas las bandas (equipo river −11,997 bb,
    # z −5.81; turn −11,356 bb, z −3.90; cobra 35.6 %), y
    # B7 (resolución fina γ) NO firmó: la resolución de la
    # fuerza no era el residuo. Con δ > 0, si 0 < ESS < 8 la
    # equity que sostiene la continuación pasa a ser
    # uniforme + δ·(ESS/8)·(ponderada − uniforme) — la
    # rampa continua min(1, ESS/8) declarada como
    # alternativa en el diseño de B7, escalada por δ —
    # computada sobre los MISMOS rollouts (la ponderada y
    # la uniforme de la misma llamada al simulador). Con
    # ESS ≥ 8 no cambia nada (la ponderada manda entera,
    # como hoy) y con δ = 0 el descarte es el de siempre:
    # identidad bit a bit con la configuración medida en
    # B6/B7 (tests/test_sb_range_ess_blend.py). Solo actúa
    # dentro del disparo de ``sb_range_alpha`` (board
    # sencillo, turn/river): con α = 0 no corre nada. NO es
    # un piso de margen ni una puerta: cambia la equity de
    # entrada del estimador en la zona donde hoy se tira.
    # Limitaciones declaradas: la mezcla no crea
    # información — si la ponderada con ESS bajo es ruido
    # puro, δ solo acerca ruido atenuado, y eso lo juzga el
    # banco B8; la zona de exponente bajo (e < 6, donde la
    # guarda nunca descarta) queda intacta, así que la fuga
    # de calls baratos de river con línea poco agresiva NO
    # es de esta candidata.
    # 0.0 = apagada = identidad con el acantilado de §13.
    sb_range_ess_blend: float = 0.0


class ProfileName(str, Enum):
    """Modos de juego seleccionables por el usuario."""

    SEGURO = "SEGURO"
    EQUILIBRADO = "EQUILIBRADO"
    AGRESIVO = "AGRESIVO"


# Presets oficiales. EQUILIBRADO es Policy() MÁS el paquete adoptado
# por medición en la ronda de afinación 2026-11-06 (bancos pareados
# contra el campo Shanky real, docs/afinacion.md): validación de
# 160 bloques / 76,800 manos — COMBO − BASE = +4.9 ± 11.1 bb/100 en
# individual (neutro) y +27.0 ± 11.4 en pareja; la brecha de la
# pareja pasó de −8.9 a −0.4 bb/100 por asiento contra el individuo.
# El paquete se midió SOLO sobre EQUILIBRADO. Los mecanismos nuevos
# (margen de ciegas F3B y ESCALADA F1E) quedan activos solo en
# EQUILIBRADO; SEGURO y AGRESIVO no los activan (no medidos en ellos).
# Única excepción, declarada: en ``safety_margin`` el delta medido
# (+0.03) se trasladó también a SEGURO (0.08) y AGRESIVO (0.07), sin
# medición propia, para no romper el orden de exigencia postflop de
# la familia (SEGURO > AGRESIVO > EQUILIBRADO), que es la identidad
# declarada de los perfiles y un invariante de la auditoría cruzada.
# Preflop, los tres perfiles comparten la escala relativa y solo
# difieren en la altura de las puertas (orden estricto
# SEGURO > EQUILIBRADO > AGRESIVO en exigencia, en ambas puertas).
PROFILES: dict[str, Policy] = {
    ProfileName.SEGURO.value: Policy(
        # safety_margin: 0.05 + 0.03 del paquete F2C adoptado en
        # EQUILIBRADO (medido SOLO ahí, docs/afinacion.md). El delta
        # se aplica también aquí — SIN medición propia — únicamente
        # para preservar el orden de exigencia postflop de la familia
        # (SEGURO > AGRESIVO > EQUILIBRADO), invariante auditado en
        # tests/test_audit_cross.py. Declarado, no escondido.
        safety_margin=0.08,          # postflop también más exigente
        raise_edge=0.20,
        raise_min_equity=0.62,
        bet_min_equity=0.68,
        # Preflop tight en escala relativa: contra una subida al bote
        # en mesa llena solo entran premium y ases+Broadway (medidos).
        preflop_rel_margin=0.28,
        preflop_rel_floor=1.10,
        preflop_raise_rel_edge=0.60,
        preflop_raise_min_rel=1.24,
    ),
    ProfileName.EQUILIBRADO.value: Policy(
        # Paquete adoptado 2026-11-06 (medido; docs/afinacion.md):
        safety_margin=0.06,          # F2C: disciplina de no pagar
        position_postflop_margin_shift={"SB": 0.03, "BB": 0.03},  # F3B
        team_escalation_min_combined=0.75,  # F1E: ESCALADA de equipo
    ),
    ProfileName.AGRESIVO.value: Policy(
        # Preflop suelto en escala relativa: puertas de continuación
        # y de raise más bajas; la puerta de fuerza (0.95) sigue por
        # encima de la basura medida (0.79 en mesa llena, 0.91 HU).
        preflop_rel_margin=-0.22,
        preflop_rel_floor=0.95,
        preflop_raise_rel_edge=0.40,
        preflop_raise_min_rel=1.05,
        # Postflop cuidadoso: continuar cuesta MÁS que en EQUILIBRADO
        # (0.07 > 0.06) y apostar por valor también (0.62 > 0.60);
        # el raise postflop queda idéntico (0.15 / 0.55). El 0.07 es
        # su 0.04 histórico + el delta +0.03 del paquete F2C adoptado
        # en EQUILIBRADO (medido SOLO ahí, docs/afinacion.md): se
        # aplica sin medición propia solo para preservar el orden
        # de exigencia postflop de la familia (invariante auditado).
        safety_margin=0.07,
        bet_min_equity=0.62,
    ),
}

DEFAULT_PROFILE = ProfileName.EQUILIBRADO.value


def get_profile(name: str | ProfileName) -> Policy:
    """Devuelve el preset de un perfil por nombre (admite el Enum)."""
    key = name.value if isinstance(name, ProfileName) else str(name).strip().upper()
    try:
        return PROFILES[key]
    except KeyError:
        raise InvalidCardError(
            f"Perfil desconocido: {name!r}. Perfiles válidos: "
            f"{', '.join(sorted(PROFILES))}"
        ) from None


@dataclass(frozen=True)
class DecisionState:
    """Estado de decisión: todo lo que el cerebro puede saber al actuar.

    ``boards`` acepta un board simple (lista plana de cartas, 0 a 5) o
    doble board (tupla/lista de dos boards, cada uno de 0 a 5 cartas).
    ``pot`` es el bote total ANTES de la acción del héroe, incluyendo lo
    ya apostado en esta calle por todos (también su propia aportación
    previa ``hero_committed`` y la apuesta que enfrenta).
    ``to_call`` es lo que al héroe le falta por igualar.
    ``last_raise_size`` es el tamaño del último incremento de apuesta o
    subida en esta calle (para el min-raise); si es None se usa
    ``to_call`` (caso de enfrentar una apuesta inicial).

    Memoria de la mano en curso (auditoría Shanky §3.1/§3.3/§3.4;
    la plomea la mesa desde la secuencia real de acciones):

    - ``raises_faced_street``: nº de subidas que ya ocurrieron en
      ESTA calle antes de la decisión del héroe. Una «subida» es cada
      acción voluntaria que elevó la apuesta vigente a un nivel nuevo:
      preflop, la primera subida libre vale 1 (las ciegas puestas no
      cuentan), un 3-bet vale 2 y un 4-bet, 3; postflop, la apuesta
      inicial vale 1 y cada resubida suma una. Incluye las del propio
      héroe si la acción ya le dio la vuelta.
    - ``raises_faced_hand``: el mismo conteo acumulado en TODA la
      mano hasta esta decisión.
    - ``hero_last_action``: última acción del héroe en ESTA calle:
      "bet"/"raise" (agresiva), "call", "check", "post" (ciega) o
      None si aún no actuó en la calle.
    - ``raises_since_hero_action``: subidas de la calle posteriores a
      la última acción del héroe; con ``hero_last_action`` agresiva y
      este conteo >= 1, la acción le volvió RESUBIDA al héroe.
    - ``still_to_act``: jugadores que aún no han actuado en esta
      calle y quedan detrás del héroe en el orden de acción (None si
      la mesa no lo declara). Su uso previsto es preflop.
    - ``total_invested_pct``: fracción (0..1) del stack con el que el
      héroe EMPEZÓ la mano que ya está dentro del bote en esta mano
      (todas las calles). None si no se declara. Hoy se expone en la
      explicación y lo consume el evaluador de igualar como dato de
      compromiso; ninguna puerta lo usa sin medición.
    - ``partner_hand``: la mano del COMPAÑERO de equipo cuando la
      mesa la inyecta (configuración «pareja» / mesa mixta: la misma
      mano que la mesa ya pasa como conocida a la simulación). None
      si no hay compañero conocido. La consume la lectura de
      protección de la candidata §10 (``db_strong_stress``): los
      bloqueadores del socio solo existen si esta mano viaja en el
      estado. Sin la candidata activa no cambia ninguna decisión.
    - ``partner_hands`` / ``partner_actives`` (plomería D1,
      2026-11-10; recortes R-T1/R-T2 de la auditoría PLO5 y R1–R4
      de la auditoría DB): la LISTA de manos de los compañeros
      conocidos (0, 1 o 2 — en la mesa hay como máximo 3 de
      nosotros) y, alineado con ella, si cada uno sigue activo en
      la mano. Es la forma completa del dato: con dos compañeros,
      el campo singular solo no puede representar al equipo. Si
      viaja ``partner_hands`` (aunque sea la tupla vacía), manda
      la lista; ``partner_hand`` queda como lectura heredada para
      rutas que aún no migran (las rutas nuevas lo fijan al primer
      socio de la lista). Si NO viaja ninguno de los dos campos
      nuevos, el cerebro corre en MODO HEREDADO: toda la conducta
      de equipo es bit a bit la anterior a la plomería (bancos,
      batería de CEREBRO_1 y puertas del Libro corren sobre ese
      modo). ``partner_actives=None`` con lista presente deriva la
      actividad del descuento de desconocidos de la simulación.
    - ``bettor_aggressive_actions``: nº de acciones agresivas del
      APOSTADOR en toda la mano — cada acción voluntaria que elevó
      la apuesta vigente (la misma definición que la memoria
      ``raises_*``), incluida la apuesta que el héroe enfrenta:
      al enfrentar apuesta vale >= 1. El apostador es el último
      agresor de la calle. None si la mesa no lo plomea (o si el
      apostador es el compañero conocido: contra él la equity ya
      es exacta y no hay rango que condicionar). Lo consume la
      candidata de equity condicionada por rangos (``db_range_alpha``,
      §13): sin la candidata activa no cambia ninguna decisión.
    """

    hand: Sequence[CardLike]
    boards: Sequence[CardLike] | Sequence[Sequence[CardLike]]
    num_opponents: int
    pot: float
    to_call: float
    hero_stack: float
    hero_committed: float = 0.0
    last_raise_size: float | None = None
    big_blind: float = 1.0
    position: str | None = None
    raises_faced_street: int = 0
    raises_faced_hand: int = 0
    hero_last_action: str | None = None
    raises_since_hero_action: int = 0
    # El spot con nombre propio (2026-12-03): el héroe PASÓ en esta
    # calle y la acción le regresó con apuesta/subida; la decisión
    # es su SEGUNDA acción de la calle, no la primera. Lo calcula
    # la sesión (``decision_context``); el cerebro lo expone en la
    # explicación y lo cuenta dentro de «me volvieron a subir».
    hero_checked_and_raised: bool = False
    still_to_act: int | None = None
    total_invested_pct: float | None = None
    partner_hand: Sequence[CardLike] | None = None
    bettor_aggressive_actions: int | None = None
    # Plomería D1 (2026-11-10): lista completa de socios conocidos.
    partner_hands: tuple[Sequence[CardLike], ...] | None = None
    partner_actives: tuple[bool, ...] | None = None


@dataclass(frozen=True)
class PotLimitLimits:
    call_amount: float  # fichas que el héroe añade ahora para igualar
    pot_after_call: float  # bote si el héroe iguala
    min_raise_increment: float | None  # incremento mínimo legal sobre la igualada
    max_raise_increment: float | None  # incremento máximo pot-limit sobre la igualada
    min_raise_to: float | None  # apuesta total del héroe en la calle si sube al mínimo
    max_raise_to: float | None  # apuesta total del héroe en la calle si sube al máximo
    max_additional: float  # máximo de fichas que puede añadir ahora (con stack)
    can_raise: bool


@dataclass(frozen=True)
class Decision:
    action: Action
    amount: float  # fichas que el héroe añade ahora (0 en FOLD/CHECK)
    explanation: dict = field(default_factory=dict)


def _is_card_like(value: object) -> bool:
    return isinstance(value, (str, Card))


def _normalize_boards(
    boards: Sequence[CardLike] | Sequence[Sequence[CardLike]],
) -> tuple[tuple[tuple[Card, ...], ...], bool]:
    """Normaliza a tupla de boards; detecta board simple vs doble."""
    items = list(boards)  # type: ignore[arg-type]
    if all(_is_card_like(x) for x in items):
        board = as_cards(items)  # type: ignore[arg-type]
        validate_board(board, context="el board")
        return (board,), False
    if len(items) != 2:
        raise InvalidCardError(
            f"Doble board requiere exactamente 2 boards; recibidos: {len(items)}"
        )
    normalized = []
    for j, b in enumerate(items):
        cards = as_cards(b)  # type: ignore[arg-type]
        validate_board(cards, context=f"el board {j + 1}")
        normalized.append(cards)
    return tuple(normalized), True


def _normalize_hand(hand: Sequence[CardLike]) -> tuple[Card, ...]:
    cards = as_cards(hand)
    if len(cards) not in (5, 6):
        raise InvalidCardError(
            f"El cerebro cubre PLO5/PLO6: la mano debe tener 5 o 6 cartas; "
            f"recibidas: {len(cards)}"
        )
    ensure_no_duplicates(cards, "la mano del héroe")
    return cards


def _validate_state(state: DecisionState) -> None:
    if state.num_opponents < 1:
        raise InvalidCardError(
            f"num_opponents debe ser >= 1; recibido: {state.num_opponents}"
        )
    for name, value in (
        ("pot", state.pot),
        ("to_call", state.to_call),
        ("hero_stack", state.hero_stack),
        ("hero_committed", state.hero_committed),
        ("big_blind", state.big_blind),
    ):
        if value < 0:
            raise InvalidCardError(f"{name} no puede ser negativo: {value}")
    if state.pot + state.to_call <= 0:
        raise InvalidCardError("Bote y cantidad por igualar no pueden ser ambos 0.")
    if state.last_raise_size is not None and state.last_raise_size <= 0:
        raise InvalidCardError(
            f"last_raise_size debe ser positivo o None: {state.last_raise_size}"
        )
    if state.big_blind <= 0:
        raise InvalidCardError(f"big_blind debe ser positivo: {state.big_blind}")
    for name, value in (
        ("raises_faced_street", state.raises_faced_street),
        ("raises_faced_hand", state.raises_faced_hand),
        ("raises_since_hero_action", state.raises_since_hero_action),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise InvalidCardError(f"{name} debe ser un entero >= 0: {value!r}")
    if state.raises_faced_hand < state.raises_faced_street:
        raise InvalidCardError(
            "raises_faced_hand no puede ser menor que raises_faced_street: "
            f"{state.raises_faced_hand} < {state.raises_faced_street}"
        )
    if state.hero_last_action is not None and state.hero_last_action not in (
        "bet",
        "raise",
        "call",
        "check",
        "post",
        "fold",
    ):
        raise InvalidCardError(
            f"hero_last_action inválida: {state.hero_last_action!r} "
            "(válidas: bet, raise, call, check, post, fold)"
        )
    if state.still_to_act is not None and (
        isinstance(state.still_to_act, bool)
        or not isinstance(state.still_to_act, int)
        or state.still_to_act < 0
    ):
        raise InvalidCardError(
            f"still_to_act debe ser un entero >= 0 o None: {state.still_to_act!r}"
        )
    if state.total_invested_pct is not None and state.total_invested_pct < 0:
        raise InvalidCardError(
            f"total_invested_pct no puede ser negativo: {state.total_invested_pct}"
        )
    if state.bettor_aggressive_actions is not None and (
        isinstance(state.bettor_aggressive_actions, bool)
        or not isinstance(state.bettor_aggressive_actions, int)
        or state.bettor_aggressive_actions < 0
    ):
        raise InvalidCardError(
            "bettor_aggressive_actions debe ser un entero >= 0 o None: "
            f"{state.bettor_aggressive_actions!r}"
        )


def street_of(board_lengths: Sequence[int]) -> str:
    """Calle derivada del primer board: 0 preflop, 1-3 flop, 4 turn, 5 river."""
    n = board_lengths[0] if board_lengths else 0
    if n == 0:
        return "preflop"
    if n <= 3:
        return "flop"
    if n == 4:
        return "turn"
    return "river"


def pot_limit_limits(state: DecisionState) -> PotLimitLimits:
    """Límites pot-limit del héroe en este estado.

    Fórmula estándar PLO: la subida máxima es el tamaño del bote DESPUÉS
    de igualar. Es decir, incremento máximo sobre la igualada =
    ``pot_after_call`` y el máximo a añadir ahora =
    ``to_call + pot_after_call = pot + 2 * to_call`` (antes del stack).
    El incremento mínimo es el tamaño de la última apuesta/subida
    (``last_raise_size`` o, si no se da, la apuesta enfrentada).
    Sin apuesta enfrente (to_call = 0): apuesta mínima = ciega grande y
    máxima = el bote.
    """
    _validate_state(state)
    pot = float(state.pot)
    to_call = float(state.to_call)
    stack = float(state.hero_stack)
    committed = float(state.hero_committed)

    call_amount = min(to_call, stack)
    pot_after_call = pot + call_amount

    if to_call > 0:
        min_increment: float = float(
            state.last_raise_size if state.last_raise_size is not None else to_call
        )
        max_increment = pot_after_call
    else:
        min_increment = float(state.big_blind)
        max_increment = pot

    max_additional = min(stack, call_amount + max_increment)
    max_raise_increment = max_additional - call_amount
    can_raise = stack > call_amount and max_raise_increment >= min_increment

    return PotLimitLimits(
        call_amount=call_amount,
        pot_after_call=pot_after_call,
        min_raise_increment=min_increment if can_raise else None,
        max_raise_increment=max_raise_increment if can_raise else None,
        min_raise_to=(committed + call_amount + min_increment) if can_raise else None,
        max_raise_to=(committed + max_additional) if can_raise else None,
        max_additional=max_additional,
        can_raise=can_raise,
    )


def adjust_double_board(
    equity_board1: float,
    equity_board2: float,
    scoop_rate: float,
    policy: Policy,
    *,
    penalty_scale: float = 1.0,
) -> tuple[float, float, float]:
    """Ajuste de doble board: devuelve (equity ajustada, penalización, bono).

    Penaliza la disparidad entre boards (mano de medio bote) y premia
    ligeramente la probabilidad de scoop, sobre la equity combinada
    (promedio de ambos boards). ``penalty_scale`` (candidata de la
    auditoría DB 2026-11-07) escala SOLO la penalización: con 1.0
    —el default— el ajuste es exactamente el de siempre.
    """
    combined = (equity_board1 + equity_board2) / 2.0
    disparity = abs(equity_board1 - equity_board2)
    penalty = policy.one_sided_penalty * disparity * penalty_scale
    bonus = policy.scoop_bonus * scoop_rate
    adjusted = min(1.0, max(0.0, combined - penalty + bonus))
    return adjusted, penalty, bonus


def _sizing_fraction(adjusted_equity: float, policy: Policy) -> float:
    for min_equity, fraction in policy.sizing_tiers:
        if adjusted_equity >= min_equity:
            return fraction
    return policy.sizing_tiers[-1][1]


_SIZING_STREET_INDEX = {"flop": 0, "turn": 1, "river": 2}


def _sizing_fraction_calle(
    adjusted_equity: float, policy: Policy, street: str
) -> float:
    """Fracción de la escalera con el multiplicador por calle
    ``sizing_street_mult`` aplicado (auditoría de sizing
    2026-12-18). Fuera de flop/turn/river (preflop) devuelve la
    fracción de la escalera intacta. Con el multiplicador en
    (1.0, 1.0, 1.0) es exactamente ``_sizing_fraction``."""
    fraction = _sizing_fraction(adjusted_equity, policy)
    idx = _SIZING_STREET_INDEX.get(street)
    if idx is not None:
        fraction *= policy.sizing_street_mult[idx]
    return fraction


# Equity condicionada por rangos (§13, 2026-11-09): constantes
# declaradas del estimador. ``_RANGE_WEIGHT_FLOOR`` es la
# propensión relativa a apostar de una mano sin fuerza hecha
# frente a la mano máxima (los faroles existen: nada se
# descarta del todo). ``_RANGE_ESS_MIN`` es el tamaño efectivo
# de muestra mínimo de los pesos para fiarse de la estimación
# condicionada; por debajo manda la equity uniforme.
_RANGE_WEIGHT_FLOOR = 0.10
_RANGE_ESS_MIN = 8.0
# Tope de la razón apuesta/bote previo que escala el exponente
# del condicionamiento por tamaño (``sb_range_bet_mult``): una
# sobre-apuesta de 2× el bote previo ya concentra al máximo
# declarado; razones mayores no añaden señal, solo varianza del
# estimador (ESS).
_SB_RANGE_BET_RATIO_CAP = 2.0
# Intervalos de score treys por clase (los MAX_* de la tabla
# del evaluador: clase 1 = scores 1..10, clase 2 = 11..166,
# etc.; menor score = mano más fuerte, 7462 = la peor). El
# centro fino de cada clase es el valor fino del punto medio
# de su intervalo: la referencia contra la que la candidata
# ``sb_range_fine_blend`` mide la desviación DENTRO de clase
# sin mover el centro de la cubeta.
_CLASS_SCORE_BOUNDS: dict[int, tuple[int, int]] = {
    1: (1, 10), 2: (11, 166), 3: (167, 322), 4: (323, 1599),
    5: (1600, 1609), 6: (1610, 2467), 7: (2468, 3325),
    8: (3326, 6185), 9: (6186, 7462),
}
_CLASS_FINE_CENTER: dict[int, float] = {
    clase: 1.0 - (((lo + hi) / 2.0) - 1.0) / 7461.0
    for clase, (lo, hi) in _CLASS_SCORE_BOUNDS.items()
}


def _bettor_strengths_fine(
    hole_ints: Sequence[int], boards_ints: Sequence[Sequence[int]],
    fine_blend: float,
) -> list[float]:
    """Fuerza del apostador con resolución DENTRO de clase
    (candidata ``sb_range_fine_blend``, solo la usa la ruta
    de board sencillo): por board, la fuerza de clase de
    siempre corregida por la desviación fina de la mano
    dentro de su clase, s + γ·(s_fina − centro_fino(clase)),
    topada a [0, 1]. Con γ = 1 la mano a las nuts de su clase
    pesa más que la débil de la misma clase y el centro de
    cada cubeta queda donde estaba."""
    out: list[float] = []
    for board_ints in boards_ints:
        if len(board_ints) < 3:
            continue
        score = _best_score_partial(list(hole_ints), list(board_ints))
        rank_class = _EVALUATOR.get_rank_class(score)
        if rank_class == 0:
            rank_class = 1
        s_class = (9 - rank_class) / 8.0
        s_fine = 1.0 - (score - 1) / 7461.0
        s = s_class + fine_blend * (s_fine - _CLASS_FINE_CENTER[rank_class])
        out.append(min(1.0, max(0.0, s)))
    return out


def _bettor_strengths(
    hole_ints: Sequence[int], boards_ints: Sequence[Sequence[int]]
) -> list[float]:
    """Fuerza HECHA de la mano del apostador en CADA board
    conocido (parcial): clase treys de su mejor mano Omaha en
    ese board (1 = escalera de color … 9 = carta alta) mapeada
    a g = (9 − clase)/8 ∈ [0, 1]. Solo mira cartas conocidas
    del momento de la decisión (nada del futuro del rollout).
    Los proyectos no puntúan: limitación declarada (§13.3)."""
    out: list[float] = []
    for board_ints in boards_ints:
        if len(board_ints) < 3:
            continue
        score = _best_score_partial(list(hole_ints), list(board_ints))
        rank_class = _EVALUATOR.get_rank_class(score)
        if rank_class == 0:
            # Quirk de treys: el score 1 (la escalera de color
            # máxima) cae en la clase 0; es la mano más fuerte.
            rank_class = 1
        out.append((9 - rank_class) / 8.0)
    return out


def _bettor_strength(
    hole_ints: Sequence[int], boards_ints: Sequence[Sequence[int]]
) -> float:
    """La fuerza v1 (§13.2): el MÁXIMO entre boards — en doble
    board se apuesta con fuerza en al menos un board."""
    strengths = _bettor_strengths(hole_ints, boards_ints)
    return max(strengths) if strengths else 0.0


def _combine_strengths(
    strengths: Sequence[float], mode: str, penalty_lambda: float
) -> float:
    """Combina las fuerzas por board en la s de la verosimilitud
    según el modo declarado (§13.6, iteración v1.1): "max" la
    v1; "media" la media; "valor" la media menos la
    penalización por disparidad — el valor que el propio
    apostador le da a su mano de dos boards al decidir."""
    if not strengths:
        return 0.0
    if mode == "media":
        return sum(strengths) / len(strengths)
    if mode == "valor" and len(strengths) == 2:
        g1, g2 = strengths
        return min(1.0, max(0.0, (g1 + g2) / 2.0
                            - penalty_lambda * abs(g1 - g2)))
    return max(strengths)


def _sb_range_bet_ratio(state: "DecisionState") -> float:
    """Razón apuesta enfrentada / bote previo, derivada SOLO
    del estado con la aproximación declarada de §16.4
    (``range_read.size_bucket_from_state``): la apuesta del
    apostador frente al héroe es ``to_call + hero_committed``
    y el bote previo se aproxima restándola del bote del
    estado. Previo ≤ 0 ⇒ la apuesta domina el bote: razón al
    tope ``_SB_RANGE_BET_RATIO_CAP``."""
    bet = float(state.to_call) + float(state.hero_committed)
    prev = float(state.pot) - bet
    if prev <= 0.0:
        return _SB_RANGE_BET_RATIO_CAP
    return min(bet / prev, _SB_RANGE_BET_RATIO_CAP)


def _bettor_weight_fn(alpha: float, aggressive_actions: int,
                      mode: str = "max", penalty_lambda: float = 0.0,
                      bet_mult: float = 0.0, bet_ratio: float = 0.0,
                      fine_blend: float = 0.0):
    """Verosimilitud declarada de la línea agresiva del apostador:
    peso del rollout = (w0 + (1 − w0)·s)^(α·A), con s la fuerza
    hecha de su mano muestreada (combinada según ``mode``) y A
    sus acciones agresivas en la mano (independencia condicional
    entre calles dada la fuerza: a más agresión acumulada, el
    rango se concentra más). Con ``bet_mult`` > 0 (solo lo pasa
    la ruta de board sencillo, ``sb_range_bet_mult``) el
    exponente se escala por el tamaño de la apuesta actual:
    α·A·(1 + β·r), r la razón apuesta/bote previo topada; con
    β = 0 el exponente es exactamente α·A. Con ``fine_blend``
    > 0 (solo lo pasa la ruta de board sencillo,
    ``sb_range_fine_blend``) la fuerza por board lleva la
    resolución dentro de clase de ``_bettor_strengths_fine``;
    con γ = 0 las fuerzas son las de clase de siempre, bit a
    bit."""
    exponent = alpha * max(1, aggressive_actions)
    if bet_mult > 0.0:
        exponent *= 1.0 + bet_mult * min(
            bet_ratio, _SB_RANGE_BET_RATIO_CAP)

    def _weight(
        hole_ints: Sequence[int], boards_ints: Sequence[Sequence[int]]
    ) -> float:
        if fine_blend > 0.0:
            strengths = _bettor_strengths_fine(
                hole_ints, boards_ints, fine_blend)
        else:
            strengths = _bettor_strengths(hole_ints, boards_ints)
        s = _combine_strengths(strengths, mode, penalty_lambda)
        base = _RANGE_WEIGHT_FLOOR + (1.0 - _RANGE_WEIGHT_FLOOR) * s
        return base**exponent

    return _weight


def _board_is_wet(board: Sequence[Card]) -> bool:
    """Textura «mojada» del board (candidata PROTECCIÓN).

    Mojado = existe un proyecto vivo que le puede ganar a la mano
    hecha del héroe en la siguiente carta:

    - Color: dos o más cartas del mismo palo en el board (con dos,
      el proyecto está vivo; con tres o cuatro, el color ya es
      posible o está hecho por otro).
    - Escalera: tres o más rangos del board dentro de alguna
      ventana de cinco rangos (con dos cartas de mano en la ventana
      hay escalera posible; el as cuenta también como 1 para la
      rueda).

    Un board emparejado sin esos proyectos NO es mojado para esta
    candidata: el peligro de full contra una tercia lo cobra la
    propia equity, no esta regla.
    """
    suits: dict[str, int] = {}
    for c in board:
        suits[c.suit] = suits.get(c.suit, 0) + 1
    if any(n >= 2 for n in suits.values()):
        return True
    ranks = {c.rank for c in board}
    if 14 in ranks:
        ranks = ranks | {1}
    for low in range(1, 11):
        if sum(1 for r in ranks if low <= r <= low + 4) >= 3:
            return True
    return False


def _has_nut_flush_draw(
    hero_class: HandClass,
    board: Sequence[Card],
    dead_cards: Sequence[Card] = (),
) -> bool:
    """¿El proyecto de color del héroe es a las nuts de este board?

    Lo es si su carta más alta del palo es la más alta del palo que
    NO está en el board: el as en mano cuando el as no salió, o el
    rey en mano cuando el as del palo está en el board (el spot de
    la doctrina: tercia de ases con el as de tréboles en mesa y el
    rey en mano — «vamos al proyecto al rey»).

    ``dead_cards`` (plomería D1, R8 de la auditoría DB): cartas
    conocidas muertas fuera de este board (las de los compañeros;
    en doble board sería también el otro board, pero el único
    consumidor es de board sencillo). Si la carta que tapa el
    proyecto está muerta ahí, el proyecto es a las nuts
    EFECTIVAS: un proyecto al rey con el as en la mano del socio
    es a las nuts. Sin el parámetro, el juicio es el de siempre.
    """
    if (
        not hero_class.flush_draw
        or hero_class.flush_suit is None
        or hero_class.flush_high is None
    ):
        return False
    board_ranks = {c.rank for c in board if c.suit == hero_class.flush_suit}
    dead_ranks = {
        c.rank for c in dead_cards if c.suit == hero_class.flush_suit
    }
    top_remaining = max(
        r
        for r in range(2, 15)
        if r not in board_ranks and r not in dead_ranks
    )
    return hero_class.flush_high == top_remaining


def _db_strong_threats(
    hand: Sequence[Card],
    strong_board: Sequence[Card],
    other_board: Sequence[Card],
    hero_score: int,
    hero_category: int,
    partner_cards: Sequence[Card] | None,
) -> dict[str, int]:
    """Vías de amenaza del board fuerte y bloqueadores del socio.

    Candidata §10 (docs/plo6_doble.md §10.3): enumera los pares de
    cartas que un rival podría usar en el board fuerte (pool =
    mazo − mano del héroe − AMBOS boards; las cartas del socio
    conocido quedan DENTRO del pool: son las vías que existirían
    sin su conocimiento) y cuenta cuántos EMPATAN la mejor mano
    del héroe (score == ``hero_score``) y cuántos la GANAN
    (score <), y cuántos de cada clase usan ≥1 carta del socio
    (vías «bloqueadas»: ese rival concreto ya no puede existir).

    ``partner_cards`` es la secuencia PLANA de cartas de socio
    contra las que se cuenta el bloqueo: desde la plomería D1
    (R3 de la auditoría DB) los call sites pasan la UNIÓN de
    TODOS los socios conocidos del estado — en pareja es la mano
    del socio de siempre y los conteos son idénticos; en trío
    una vía queda bloqueada si usa ≥1 carta de CUALQUIER socio.

    Poda segura, la misma de ``nuts.nut_grade``: un par cuyo
    techo de clase sea peor que la clase del héroe no puede ni
    empatar ni ganar, y se salta sin evaluarlo. En flop/turn las
    vías son sobre la mano ACTUAL (quedan cartas por venir),
    igual que el grado de nuts.
    """
    board_rank_count: dict[int, int] = {}
    board_suit_count: dict[str, int] = {}
    board_suit_ranks: dict[str, set[int]] = {}
    for c in strong_board:
        board_rank_count[c.rank] = board_rank_count.get(c.rank, 0) + 1
        board_suit_count[c.suit] = board_suit_count.get(c.suit, 0) + 1
        board_suit_ranks.setdefault(c.suit, set()).add(c.rank)
    dead = set(hand) | set(strong_board) | set(other_board)
    partner_set = set(partner_cards) if partner_cards else set()
    board_ints = [c.treys_int for c in strong_board]
    counts = {
        "tie_total": 0,
        "tie_blocked": 0,
        "beat_total": 0,
        "beat_blocked": 0,
    }
    pool = [c for c in FULL_DECK if c not in dead]
    for pair in combinations(pool, 2):
        ceiling = _pair_ceiling_class(
            pair, board_rank_count, board_suit_count, board_suit_ranks
        )
        if ceiling > hero_category:
            continue
        score = _best_score_partial(
            [pair[0].treys_int, pair[1].treys_int], board_ints
        )
        if score == hero_score:
            counts["tie_total"] += 1
            if pair[0] in partner_set or pair[1] in partner_set:
                counts["tie_blocked"] += 1
        elif score < hero_score:
            counts["beat_total"] += 1
            if pair[0] in partner_set or pair[1] in partner_set:
                counts["beat_blocked"] += 1
    return counts


def decide(
    state: DecisionState,
    *,
    num_simulations: int = 1000,
    seed: int | None = 0,
    policy: Policy | None = None,
    profile: str | ProfileName | None = None,
) -> Decision:
    """Decisión: acción, monto a añadir ahora y explicación auditable.

    El modo de juego se elige con ``profile`` (``"SEGURO"``,
    ``"EQUILIBRADO"`` — el default — o ``"AGRESIVO"``). Si se pasa una
    ``policy`` explícita, ella manda y el perfil se reporta como
    ``"PERSONALIZADO"`` en la explicación.
    """
    if policy is not None:
        profile_label = "PERSONALIZADO"
    elif profile is not None:
        policy = get_profile(profile)
        profile_label = (
            profile.value if isinstance(profile, ProfileName) else str(profile).strip().upper()
        )
    else:
        policy = PROFILES[DEFAULT_PROFILE]
        profile_label = DEFAULT_PROFILE
    _validate_state(state)
    hand = _normalize_hand(state.hand)
    boards, double_board = _normalize_boards(state.boards)
    all_known = list(hand) + [c for b in boards for c in b]
    ensure_no_duplicates(all_known, "mano + boards del estado de decisión")

    # Manos de los compañeros conocidas (las inyecta la ruta según
    # la mesa: banco en pareja, enchufe, espectador; las leen la
    # protección §10/§15, el techo y las puertas de equipo). Cada
    # una debe ser de la misma variante que la del héroe y no
    # compartir cartas con nada conocido.
    #
    # Plomería D1 (2026-11-10): el estado puede traer la LISTA
    # completa (``partner_hands``, 0–2 socios) o el campo heredado
    # singular (``partner_hand``). Si viaja cualquiera de los dos
    # campos nuevos (``partner_hands`` o ``partner_actives``), la
    # decisión corre en MODO LISTA y manda la lista; si no, corre
    # en MODO HEREDADO y toda la conducta de equipo es bit a bit
    # la anterior (bancos, batería y puertas del Libro viven en
    # ese modo). ``partner_cards`` sigue existiendo como «el
    # primer socio» para los consumidores singulares.
    partner_list_mode = (
        state.partner_hands is not None
        or state.partner_actives is not None
    )
    raw_partner_hands: list[Sequence[CardLike]] = []
    if state.partner_hands is not None:
        raw_partner_hands = list(state.partner_hands)
    elif state.partner_hand is not None:
        raw_partner_hands = [state.partner_hand]
    if len(raw_partner_hands) > 2:
        raise InvalidCardError(
            f"Como máximo hay 2 compañeros conocidos (3 de "
            f"nosotros en la mesa); recibidos: "
            f"{len(raw_partner_hands)}"
        )
    partners_cards: list[tuple[Card, ...]] = []
    for raw_partner in raw_partner_hands:
        normalized = _normalize_hand(raw_partner)
        if len(normalized) != len(hand):
            raise InvalidCardError(
                f"La mano del compañero debe tener el mismo tamaño "
                f"que la del héroe ({len(hand)}); recibidas: "
                f"{len(normalized)}"
            )
        partners_cards.append(normalized)
    if partners_cards:
        ensure_no_duplicates(
            all_known + [c for pc in partners_cards for c in pc],
            "mano + boards + manos de los compañeros",
        )
    declared_actives: list[bool] | None = None
    if state.partner_actives is not None:
        if len(state.partner_actives) != len(partners_cards):
            raise InvalidCardError(
                f"partner_actives debe tener una entrada por "
                f"compañero conocido ({len(partners_cards)}); "
                f"recibidas: {len(state.partner_actives)}"
            )
        declared_actives = [bool(a) for a in state.partner_actives]
    partner_cards: tuple[Card, ...] | None = (
        partners_cards[0] if partners_cards else None
    )
    partners_flat: tuple[Card, ...] = tuple(
        c for pc in partners_cards for c in pc
    )

    street = street_of([len(b) for b in boards])
    variant = f"PLO{len(hand)}" + (" doble board" if double_board else "")

    # REGLA DE ATAQUE ENTRE SOCIOS (orden del Ingeniero
    # 2026-11-12; docs/ataque_entre_socios.md): detección del
    # estado «solos». Solo es posible cuando el estado declara
    # la actividad de los socios (todas las rutas reales de mesa
    # y del programa en vivo lo hacen): «solos» = interruptor
    # activo, al menos un socio activo y TODOS los demás vivos
    # son socios (num_opponents == socios activos) ⇒ ningún
    # rival vivo. En «solos» la simulación principal se corre en
    # modo DESCONOCIDOS llamando DIRECTAMENTE al simulador (sin
    # pasar por el nombre que las rutas parchean para inyectar
    # las manos de los socios): las cartas de los socios quedan
    # muertas pero sus manos no se conocen, y con el socio fuera
    # de la simulación la capa de equipo queda apagada por
    # aritmética (partner_active=False, combinada None).
    lone_wolf = False
    lone_wolf_opponents = 0
    if (
        policy.team_attack_when_alone
        and declared_actives is not None
        and partners_cards
    ):
        _n_active_declared = sum(1 for a in declared_actives if a)
        if (
            _n_active_declared >= 1
            and state.num_opponents == _n_active_declared
        ):
            lone_wolf = True
            lone_wolf_opponents = _n_active_declared

    if lone_wolf:
        if double_board:
            result = _simulator_module.simulate_equity(
                [hand],
                boards=(boards[0], boards[1]),
                num_simulations=num_simulations,
                seed=seed,
                unknown_opponents=lone_wolf_opponents,
                unknown_hand_size=len(hand),
                dead_cards=partners_flat,
            )
        else:
            result = _simulator_module.simulate_equity(
                [hand],
                board=boards[0],
                num_simulations=num_simulations,
                seed=seed,
                unknown_opponents=lone_wolf_opponents,
                unknown_hand_size=len(hand),
                dead_cards=partners_flat,
            )
    elif double_board:
        result = simulate_equity(
            [hand],
            boards=(boards[0], boards[1]),
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
        )
    else:
        result = simulate_equity(
            [hand],
            board=boards[0],
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
        )
    hero = result.players[0]

    # Escala de la penalización por disparidad (candidata de la
    # auditoría DB): solo preflop y solo en doble board — con los
    # boards vacíos, equity_board1 y equity_board2 son variables
    # intercambiables y la disparidad es ruido de Monte Carlo, no
    # unilateralidad de la mano (hueco G1, docs/plo6_doble.md §9).
    # Postflop la escala es 1.0: la disparidad ya es información.
    db_penalty_scale = (
        policy.db_preflop_penalty_scale
        if (double_board and street == "preflop")
        else 1.0
    )
    if double_board:
        adjusted, penalty, bonus = adjust_double_board(
            hero.equity_board1,
            hero.equity_board2,
            hero.scoop_rate,
            policy,
            penalty_scale=db_penalty_scale,
        )
    else:
        adjusted, penalty, bonus = hero.equity, 0.0, 0.0

    # Equity condicionada por rangos (2026-11-09, §13): al
    # enfrentar una apuesta postflop en doble board, la equity
    # contra manos ALEATORIAS no es la entrada honesta de la
    # comparación de continuación — el rango del que apostó se
    # concentra donde el héroe es débil (Libro de Pagos, firma
    # G5). Con la candidata activa (α > 0) y el conteo de
    # acciones agresivas del apostador plomeado, se corre la
    # MISMA simulación (misma semilla: rollouts idénticos)
    # pidiendo la estimación ponderada por verosimilitud de su
    # línea, y su ajustada —por el mismo adjust_double_board—
    # queda como base de la continuación. La puerta de raise y
    # la de apuesta no la consumen. Con α = 0 no se corre nada:
    # identidad bit a bit.
    db_range_conditioned_adjusted: float | None = None
    db_range_conditioned_combined: float | None = None
    db_range_ess: float | None = None
    db_range_applied = False
    if (
        double_board
        and street != "preflop"
        and state.to_call > 0
        and policy.db_range_alpha > 0.0
        and state.bettor_aggressive_actions is not None
        and state.bettor_aggressive_actions >= 1
        and state.num_opponents >= 1
        and not lone_wolf  # en «solos» el apostador es un socio:
        # su rango no se condiciona como el de un rival
    ):
        range_result = simulate_equity(
            [hand],
            boards=(boards[0], boards[1]),
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
            bettor_weight_fn=_bettor_weight_fn(
                policy.db_range_alpha, state.bettor_aggressive_actions,
                mode=policy.db_range_strength_mode,
                penalty_lambda=policy.one_sided_penalty,
            ),
        )
        if (
            range_result.range_weighted is not None
            and range_result.range_ess is not None
        ):
            db_range_ess = range_result.range_ess
            if range_result.range_ess >= _RANGE_ESS_MIN:
                weighted_hero = range_result.range_weighted[0]
                db_range_conditioned_combined = (
                    weighted_hero.equity_board1 + weighted_hero.equity_board2
                ) / 2.0
                db_range_conditioned_adjusted, _, _ = adjust_double_board(
                    weighted_hero.equity_board1,
                    weighted_hero.equity_board2,
                    weighted_hero.scoop_rate,
                    policy,
                )
                db_range_applied = True

    # Equity condicionada por el rango del apostador en BOARD
    # SENCILLO (corrección del cerebro común, 2026-12-18): el
    # espejo de §13 en la variante de la fuga dominante, SOLO
    # turn y river — en flop la fuerza hecha del apostador es
    # poco informativa y la fuga medida no está ahí. Mismo
    # estimador y mismas guardas que §13 (misma semilla, ESS
    # mínimo, en «solos» el apostador es un socio y su rango no
    # se condiciona); con un solo board la combinación de
    # fuerzas es la de ese board para cualquier modo, así que
    # se usa el modo por defecto. Con α = 0 no se corre nada:
    # identidad bit a bit.
    sb_range_conditioned: float | None = None
    sb_range_ess: float | None = None
    sb_range_applied = False
    sb_range_bet_ratio: float | None = None
    sb_range_ess_weight: float | None = None
    if (
        not double_board
        and street in ("turn", "river")
        and state.to_call > 0
        and policy.sb_range_alpha > 0.0
        and state.bettor_aggressive_actions is not None
        and state.bettor_aggressive_actions >= 1
        and state.num_opponents >= 1
        and not lone_wolf  # en «solos» el apostador es un socio:
        # su rango no se condiciona como el de un rival
    ):
        if policy.sb_range_bet_mult > 0.0:
            sb_range_bet_ratio = _sb_range_bet_ratio(state)
        sb_range_result = simulate_equity(
            [hand],
            board=boards[0],
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
            bettor_weight_fn=_bettor_weight_fn(
                policy.sb_range_alpha, state.bettor_aggressive_actions,
                bet_mult=policy.sb_range_bet_mult,
                bet_ratio=sb_range_bet_ratio or 0.0,
                fine_blend=policy.sb_range_fine_blend,
            ),
        )
        if (
            sb_range_result.range_weighted is not None
            and sb_range_result.range_ess is not None
        ):
            sb_range_ess = sb_range_result.range_ess
            if sb_range_result.range_ess >= _RANGE_ESS_MIN:
                sb_range_conditioned = (
                    sb_range_result.range_weighted[0].equity
                )
                sb_range_applied = True
                sb_range_ess_weight = 1.0
            elif (
                policy.sb_range_ess_blend > 0.0
                and sb_range_result.range_ess > 0.0
            ):
                # Suavizado del acantilado ESS (candidata
                # ``sb_range_ess_blend``, 2026-12-21): bajo el
                # umbral, la ponderada no se tira entera — entra
                # atenuada por δ·(ESS/8) sobre la uniforme de
                # los MISMOS rollouts (``players[0]`` de esta
                # misma llamada). Con δ = 0 esta rama no existe:
                # identidad bit a bit.
                sb_range_ess_weight = policy.sb_range_ess_blend * (
                    sb_range_result.range_ess / _RANGE_ESS_MIN
                )
                _sb_uniform = sb_range_result.players[0].equity
                _sb_weighted = (
                    sb_range_result.range_weighted[0].equity
                )
                sb_range_conditioned = _sb_uniform + (
                    sb_range_ess_weight * (_sb_weighted - _sb_uniform)
                )
                sb_range_applied = True

    # Lectura categórica del rango rival (2026-11-09, §16):
    # el componente v2 de CEREBRO_2. Mismo sobre que §13
    # (doble board postflop enfrentando apuesta, conteo del
    # apostador plomeado) pero la verosimilitud ya no es un
    # escalar de fuerza: es la tabla declarada de
    # ``range_read`` sobre CLASES NOMBRADAS por board, con el
    # tamaño de la acción actual (por cubeta) y si es
    # resubida. La función de peso clasifica cada mano
    # muestreada del apostador una sola vez y acumula en el
    # modelo la distribución de pares de clases (prior con
    # peso 1 — donde la poda por bloqueadores del mazo se
    # audita — y posterior con el peso). La equity ponderada
    # la calcula el simulador con esa misma función, como en
    # §13: una sola fuente de pesos. Exclusividad declarada:
    # si §13 o un estrés están activos, la lectura NO aplica
    # (cada pieza se mide sola). Con la PROTECCIÓN (§15) la
    # convivencia es POR SPOT (ensamble de CEREBRO_2,
    # 2026-11-09 18:00): la lectura computa y sustituye su
    # continuación, y el bloque §15 — que corre después y
    # recomputa la suya desde la equity uniforme, sin apilar
    # — la sobrescribe en los spots donde la protección
    # dispara; donde no dispara, manda la lectura. El TECHO
    # DE LA MESA (§13.8) se computa aparte, en todo postflop
    # con el componente activo, se enfrente o no apuesta.
    db_read_conditioned_adjusted: float | None = None
    db_read_conditioned_combined: float | None = None
    db_read_ess: float | None = None
    db_read_applied = False
    db_read_bucket: str | None = None
    db_read_is_raise = False
    db_read_prior_top: dict | None = None
    db_read_posterior_top: dict | None = None
    db_read_top_pairs: list | None = None
    db_read_ceiling: float | None = None
    # Masa posterior media en clases débiles del apostador
    # (§19.2: la pata de «debilidad leída» del check-raise).
    db_read_weak_mass: float | None = None
    if policy.db_read_classes and double_board and street != "preflop":
        if partner_list_mode:
            # Techo contra el conjunto COMPLETO de conocidas de
            # la configuración (R1/R2 de la auditoría DB): muertas
            # = héroe + TODOS los socios listados, y el conteo de
            # rivales descuenta a los socios ACTIVOS (un socio no
            # es un rival posible). Sin actividad declarada se
            # deriva del descuento de desconocidos de la
            # simulación principal, que ya corrió.
            ceiling_dead = list(hand) + list(partners_flat)
            if declared_actives is not None:
                n_active_partners = sum(
                    1 for a in declared_actives if a
                )
            else:
                sim_unknown = (
                    result.unknown_opponents.count
                    if result.unknown_opponents is not None
                    else state.num_opponents
                )
                n_active_partners = min(
                    len(partners_cards),
                    max(0, state.num_opponents - sim_unknown),
                )
            ceiling_opponents = max(
                0, state.num_opponents - n_active_partners
            )
        else:
            # Modo heredado: exactamente el cálculo anterior
            # (muertas = héroe + primer socio; conteo sin
            # descontar — recortes R1/R2 asentados, corregidos
            # solo en modo lista para no mover bancos ni batería).
            ceiling_dead = list(hand) + (
                list(partner_cards) if partner_cards is not None else []
            )
            ceiling_opponents = state.num_opponents
        db_read_ceiling = _range_read.table_ceiling(
            ceiling_dead,
            (boards[0], boards[1]),
            num_opponents=ceiling_opponents,
            samples=300,
            seed=(seed if seed is not None else 0) + 7919,
            hand_size=len(hand),
        )
    if (
        double_board
        and street != "preflop"
        and state.to_call > 0
        and policy.db_read_classes
        and policy.db_range_alpha == 0.0
        and policy.db_quarter_stress == 0.0
        and policy.db_strong_stress == 0.0
        and state.bettor_aggressive_actions is not None
        and state.bettor_aggressive_actions >= 1
        and state.num_opponents >= 1
        and not lone_wolf  # en «solos» el apostador es un socio
    ):
        db_read_bucket = _range_read.size_bucket_from_state(
            state.pot, state.to_call, state.hero_committed
        )
        db_read_is_raise = _range_read.current_raise_from_state(
            state.raises_faced_street,
            state.hero_last_action,
            state.raises_since_hero_action,
        )
        # Hechos de cada board contra el mazo que de verdad
        # queda (R6 de la auditoría DB): las referencias de un
        # board descuentan como muertas extra la mano del héroe,
        # el OTRO board y los socios conocidos — la etiqueta de
        # una clase se gradúa contra el techo real del board, no
        # contra el mazo abstracto. ``read_range()`` standalone
        # conserva la referencia abstracta (la usan la
        # calibración §16 y el ajuste v2 de F-1: no se les mueve
        # el instrumento).
        _facts_dead_1 = (
            [c.treys_int for c in hand]
            + [c.treys_int for c in boards[1]]
            + [c.treys_int for c in partners_flat]
        )
        _facts_dead_2 = (
            [c.treys_int for c in hand]
            + [c.treys_int for c in boards[0]]
            + [c.treys_int for c in partners_flat]
        )
        _read_facts = (
            _range_read.BoardFacts.from_ints(
                [c.treys_int for c in boards[0]],
                extra_dead_ints=_facts_dead_1,
            ),
            _range_read.BoardFacts.from_ints(
                [c.treys_int for c in boards[1]],
                extra_dead_ints=_facts_dead_2,
            ),
        )
        _read_model = _range_read.ReadingModel(
            *_read_facts, table=policy.db_read_table, street=street)
        _read_actions = state.bettor_aggressive_actions
        _read_bucket = db_read_bucket
        _read_raise = db_read_is_raise

        def _read_weight(hole_ints, boards_ints):  # noqa: ANN001, ANN202
            key = _range_read.classify_pair(
                hole_ints, _read_model.facts1, _read_model.facts2
            )
            w = _read_model.weight_for_key(
                key,
                aggressive_actions=_read_actions,
                size_bucket=_read_bucket,
                current_raise=_read_raise,
            )
            _read_model.observe_with_key(key, w)
            return w

        read_result = simulate_equity(
            [hand],
            boards=(boards[0], boards[1]),
            num_simulations=num_simulations,
            seed=seed,
            unknown_opponents=state.num_opponents,
            unknown_hand_size=len(hand),
            bettor_weight_fn=_read_weight,
        )
        if (
            read_result.range_weighted is not None
            and read_result.range_ess is not None
        ):
            db_read_ess = read_result.range_ess
            if read_result.range_ess >= _RANGE_ESS_MIN:
                weighted_hero = read_result.range_weighted[0]
                db_read_conditioned_combined = (
                    weighted_hero.equity_board1 + weighted_hero.equity_board2
                ) / 2.0
                db_read_conditioned_adjusted, _, _ = adjust_double_board(
                    weighted_hero.equity_board1,
                    weighted_hero.equity_board2,
                    weighted_hero.scoop_rate,
                    policy,
                )
                db_read_applied = True
                _post = _read_model.posterior()
                _prior = _read_model.prior()
                db_read_posterior_top = {
                    str(b + 1): [
                        {"clase": k, "nombre": _range_read.CLASS_NAMES[k],
                         "prob": round(p, 4)}
                        for k, p in _range_read.top_marginal(_post, b)
                    ]
                    for b in (0, 1)
                }
                db_read_prior_top = {
                    str(b + 1): [
                        {"clase": k, "nombre": _range_read.CLASS_NAMES[k],
                         "prob": round(p, 4)}
                        for k, p in _range_read.top_marginal(_prior, b)
                    ]
                    for b in (0, 1)
                }
                db_read_top_pairs = [
                    {"board1": k1, "board2": k2,
                     "nombre1": _range_read.CLASS_NAMES[k1],
                     "nombre2": _range_read.CLASS_NAMES[k2],
                     "prob": round(p, 4)}
                    for (k1, k2), p in _range_read.top_pairs(_post)
                ]
                db_read_weak_mass = sum(
                    sum(m.get(c, 0.0)
                        for c in _range_read.WEAK_READ_CLASSES)
                    for m in (
                        _range_read.marginal(_post, 0),
                        _range_read.marginal(_post, 1),
                    )
                ) / 2.0

    # Compañeros de equipo (ronda de afinación 2026-11-06 +
    # plomería D1, 2026-11-10): si la simulación trae jugadores
    # conocidos tras el héroe, son las manos de los compañeros
    # inyectadas por la ruta (mesa en pareja, enchufe, espectador)
    # EN EL MISMO ORDEN en que el estado las lista: su equity sale
    # de la MISMA simulación, con todas las cartas del equipo
    # muertas (verificado en docs/verificacion_cartas_muertas.md).
    # Un compañero está ACTIVO si la ruta lo declara
    # (``partner_actives``) o, en modo heredado, si la mesa
    # descontó un rival desconocido por él: los desconocidos de
    # la simulación son num_opponents - 1. Si ya se retiró, su
    # mano sigue en la simulación como conocida (la aproximación
    # documentada de la mesa — D3, fuera de esta corrección) pero
    # NO está activo y ninguna regla de coordinación lo usa.
    def _adjust_player(p_eq) -> float:  # noqa: ANN001, ANN202
        if double_board:
            p_adj, _, _ = adjust_double_board(
                p_eq.equity_board1,
                p_eq.equity_board2,
                p_eq.scoop_rate,
                policy,
                penalty_scale=db_penalty_scale,
            )
            return p_adj
        return p_eq.equity

    # Las equities de los socios se leen del RESULTADO de la
    # simulación — todos los jugadores conocidos que la ruta
    # haya inyectado—, no de la lista declarada: el contrato
    # histórico del cerebro (fijado por los tests de afinación)
    # es que el socio entra por la inyección y su equity llega
    # en ``result.players[1:]`` aunque el estado no declare su
    # mano. La lista declarada gobierna las CARTAS conocidas
    # (techo, amenazas, hechos de lectura), no esta aritmética.
    n_result_partners = max(0, len(result.players) - 1)
    # Socios tratados como «solo muertos» en esta decisión (D3):
    # declarados, inactivos y con el parámetro corregido activo.
    partners_dead_only = 0
    if policy.folded_partner_dead_only and declared_actives is not None:
        partners_dead_only = sum(
            1 for a in declared_actives if not a
        )
    if partners_dead_only:
        # D3: la simulación solo trae como jugadores a los
        # socios ACTIVOS (los foldeados viajaron como cartas
        # muertas del mazo): las equities del resultado se
        # alinean a la subsecuencia ACTIVA de la lista
        # declarada; el socio foldeado no trae equity (None) y
        # ninguna puerta lo lee — está fuera, no es un fantasma.
        partners_adjusted: list[float | None] = []
        cursor = 1
        for i in range(len(partners_cards)):
            if declared_actives[i] and cursor < len(result.players):
                partners_adjusted.append(
                    _adjust_player(result.players[cursor])
                )
                cursor += 1
            else:
                partners_adjusted.append(None)
        n_partners = len(partners_cards)
    else:
        n_partners = max(len(partners_cards), n_result_partners)
        partners_adjusted = []
        for idx in range(n_partners):
            if len(result.players) >= 2 + idx:
                partners_adjusted.append(
                    _adjust_player(result.players[1 + idx])
                )
            else:
                partners_adjusted.append(None)
    unknown_count = (
        result.unknown_opponents.count
        if result.unknown_opponents is not None
        else 0
    )
    if declared_actives is not None:
        partners_active_flags: list[bool] = list(declared_actives)
        partners_active_flags += [False] * (
            n_partners - len(partners_active_flags)
        )
    elif partner_list_mode:
        # Lista sin actividad declarada: los primeros ``d``
        # socios listados son los activos, con ``d`` = el
        # descuento de desconocidos que aplicó la ruta.
        n_discounted = min(
            n_partners,
            max(0, state.num_opponents - unknown_count),
        )
        partners_active_flags = [
            i < n_discounted for i in range(n_partners)
        ]
    else:
        # Modo heredado: la regla de siempre, y solo sobre el
        # PRIMER socio del resultado (la forma de pareja: el
        # segundo socio inyectado sin declarar era invisible
        # para las puertas — el recorte R4, que la corrección
        # cierra por la vía de la lista declarada, no por esta).
        if n_partners:
            partners_active_flags = [
                unknown_count == state.num_opponents - 1
            ] + [False] * (n_partners - 1)
        else:
            partners_active_flags = []
    partner_adjusted: float | None = (
        partners_adjusted[0] if partners_adjusted else None
    )
    partner_active = any(
        flag and adj is not None
        for flag, adj in zip(partners_active_flags, partners_adjusted)
    )
    # Equity combinada del equipo (R4/R-T1: en trío la forma de
    # pareja dejaba fuera al segundo socio). Modo heredado:
    # héroe + el compañero del resultado, como siempre (también
    # cuando el socio solo existe en la simulación). Modo
    # lista: héroe + Σ socios ACTIVOS; si ninguno está activo,
    # héroe + Σ todos (espejo del combinado «con fantasma» del
    # modo heredado: es exposición informativa, las puertas
    # exigen actividad aparte). Si algún socio listado no fue
    # simulado, no hay combinado: nada de sumas parciales
    # silenciosas.
    if partner_list_mode and (
        not partners_cards
        or any(
            adj is None
            for i, adj in enumerate(
                partners_adjusted[: len(partners_cards)]
            )
            # Con D3 el socio foldeado no se simula A PROPÓSITO
            # (está fuera): su None no bloquea el combinado.
            if not (
                policy.folded_partner_dead_only
                and declared_actives is not None
                and not declared_actives[i]
            )
        )
    ):
        team_combined: float | None = None
    elif not partner_list_mode and partner_adjusted is None:
        team_combined = None
    elif partner_list_mode:
        if any(partners_active_flags):
            team_combined = adjusted + sum(
                adj
                for flag, adj in zip(
                    partners_active_flags, partners_adjusted
                )
                if flag and adj is not None
            )
        else:
            team_combined = adjusted + sum(
                adj for adj in partners_adjusted if adj is not None
            )
    else:
        team_combined = adjusted + (partner_adjusted or 0.0)
    # Σ de equities ajustadas de los socios ACTIVOS (la consumen
    # el carry de equipo y los mensajes): None si no hay socio
    # activo o si alguno activo no fue simulado.
    partners_active_equity_sum: float | None = None
    if partner_active and all(
        adj is not None
        for flag, adj in zip(partners_active_flags, partners_adjusted)
        if flag
    ):
        partners_active_equity_sum = sum(
            adj
            for flag, adj in zip(
                partners_active_flags, partners_adjusted
            )
            if flag and adj is not None
        )
    # La equity del socio que mira la INVITACIÓN: en modo
    # heredado, la del compañero; en modo lista, la mayor entre
    # los socios ACTIVOS (basta uno que cumpla el mínimo).
    if partner_list_mode:
        _active_adjs = [
            adj
            for flag, adj in zip(
                partners_active_flags, partners_adjusted
            )
            if flag and adj is not None
        ]
        invite_partner_equity: float | None = (
            max(_active_adjs) if _active_adjs else None
        )
    else:
        invite_partner_equity = partner_adjusted

    limits = pot_limit_limits(state)
    call_amount = limits.call_amount
    pot_odds = call_amount / (state.pot + call_amount) if call_amount > 0 else 0.0

    # Umbrales de continuación, raise y apuesta por valor.
    #
    # PREFLOP: todo se compara en la escala relativa a la cuota justa
    # 1/(n+1) (recalibración con los datos del estudio de manos
    # iniciales; ver el docstring del módulo). ``margin`` se reporta
    # como el margen absoluto EFECTIVO (umbral − pot odds), para que
    # la explicación sea comparable con la postflop.
    #
    # POSTFLOP: la política v1 sin tocar — margen absoluto sobre las
    # pot odds y umbrales absolutos de raise/apuesta.
    # Ajuste por posición: desplazamientos de la Policy según la
    # posición declarada en el estado. Sin posición (None), posición
    # desconocida o diccionario vacío -> 0.0 (comportamiento previo).
    position = state.position
    preflop_margin_shift = (
        policy.position_preflop_margin_shift.get(position, 0.0) if position else 0.0
    )
    preflop_floor_shift = (
        policy.position_preflop_floor_shift.get(position, 0.0) if position else 0.0
    )
    postflop_margin_shift = (
        policy.position_postflop_margin_shift.get(position, 0.0) if position else 0.0
    )

    # Memoria de subidas y still-to-act (auditoría Shanky §3.1/§3.3).
    # La primera subida enfrentada ya la cobra el precio (pot odds);
    # el endurecimiento es por cada subida ADICIONAL (2ª = 3-bet,
    # 3ª = 4-bet) y, plano, cuando la acción le volvió resubida al
    # héroe tras su apuesta/subida de esta calle. Solo puerta de
    # continuación y solo enfrentando apuesta (to_call > 0); con los
    # parámetros en 0 el desplazamiento es 0 y nada cambia.
    extra_raises = (
        max(0, state.raises_faced_street - 1) if state.to_call > 0 else 0
    )
    # «Me volvieron a subir»: la acción regresó con subida tras
    # CUALQUIER acción del héroe en la calle — su apuesta/subida
    # (el caso clásico) y también su CHECK (pasó y le subieron: la
    # segunda acción tras el check es el mismo spot de decisión,
    # espejo del mapa de Shanky, donde haber actuado no existe como
    # estado especial: cada regreso es un punto de decisión nuevo
    # con el conteo de subidas desde su acción). Antes la puerta
    # solo aceptaba bet/raise y el spot del check quedaba fuera.
    hero_was_reraised = bool(
        state.to_call > 0
        and state.hero_last_action in ("bet", "raise", "check", "call", "post")
        and state.raises_since_hero_action >= 1
    )
    # FRENO ANTE RESUBIDA en doble board (Cuadrilla C, 2026-12-08;
    # docs/freno_db_holdem.md): el veredicto se computa tras las
    # puertas de continuación (donde ya existen la equity de
    # continuación, el grado de nuts por board y las pot odds) y
    # vale None (no ata), "CAP" (prohibido resubir; igualar solo
    # si el test de precio/proyecto pasa) o "FOLD" (fold forzado).
    # Con la perilla maestra en False el veredicto queda en None
    # siempre y ninguna pieza de abajo se mueve: identidad.
    db_reraised_brake_verdict: str | None = None
    db_reraised_brake_note = ""
    db_reraised_brake_detail: dict | None = None
    if street == "preflop":
        raises_margin_shift = policy.raises_preflop_rel_margin_per_raise * extra_raises
        if hero_was_reraised:
            raises_margin_shift += policy.reraised_preflop_rel_margin
        if double_board:
            # Gemelos SOLO de doble board (auditoría DB 2026-11-07,
            # hueco G6): la medición que dejó los generales en 0 es
            # de board sencillo contra Shanky y no se transfiere a
            # esta variante, cuyas equities se comprimen hacia la
            # cuota justa. En 0 = la puerta preflop de doble board
            # responde a la acción solo vía el precio, como siempre.
            raises_margin_shift += (
                policy.db_raises_preflop_rel_margin_per_raise * extra_raises
            )
            if hero_was_reraised:
                raises_margin_shift += policy.db_reraised_preflop_rel_margin
        still_to_act_shift = (
            policy.still_to_act_preflop_rel_margin_per_player * state.still_to_act
            if state.still_to_act is not None
            else 0.0
        )
    else:
        raises_margin_shift = policy.raises_postflop_margin_per_raise * extra_raises
        if hero_was_reraised:
            raises_margin_shift += policy.reraised_postflop_margin
        still_to_act_shift = 0.0

    # Freno ante resubida, regla 1 (recalcular contra rango
    # fuerte): con el freno activo y la acción resubida sobre el
    # héroe, la puerta de continuación se endurece un escalón
    # más — en river, con 2+ subidas del rival en la calle, otro
    # escalón encima. Se suma al desplazamiento de memoria para
    # que la explicación lo declare junto; con el interruptor en
    # False el desplazamiento es 0 y nada cambia. El tope duro
    # sobre el RAISE y el permiso de CALL viven en su propia
    # puerta más abajo (el margen no toca la puerta de raise).
    brake_active = bool(policy.reraised_brake and hero_was_reraised)
    brake_margin_shift = 0.0
    if brake_active:
        if street == "preflop":
            brake_margin_shift = policy.reraised_brake_rel_margin
        else:
            brake_margin_shift = policy.reraised_brake_margin
            if (
                street == "river"
                and state.raises_faced_street
                >= policy.reraised_brake_river_min_raises
            ):
                brake_margin_shift += (
                    policy.reraised_brake_river_extra_margin
                )
        raises_margin_shift += brake_margin_shift

    # Grado de nuts de la mano hecha: se CALCULA y se expone en la
    # explicación (postflop, board simple). Ninguna puerta lo usa en
    # esta pasada (uso abierto, sin medir); donde sí se usa es en el
    # evaluador de igualar.
    nut_info = None
    db_nut_infos: tuple | None = None
    if street != "preflop" and not double_board:
        nut_info = nut_grade(hand, boards[0])
    elif street != "preflop" and double_board:
        # Grado de nuts POR BOARD (auditoría DB 2026-11-07, hueco
        # G4): se calcula con la misma función de board simple, una
        # vez por board, y se expone en la explicación. NINGUNA
        # puerta lo usa en esta pasada (como nació el de board
        # simple): ``nut_info`` sigue en None en doble board para
        # que ningún uso de board simple (trampa check-raise,
        # candidatas de tamaño con las nuts) se herede sin medir.
        # Plomería D1 (R5 de la auditoría DB): el grado de cada
        # board se mide contra el mazo que de verdad queda — el
        # OTRO board y los socios conocidos viajan como muertas
        # extra (nuts EFECTIVAS). El grado de board simple de
        # arriba queda con la referencia abstracta: lo consumen
        # la trampa y las candidatas de tamaños en pareja y el
        # candado de identidad manda ahí.
        db_nut_infos = tuple(
            nut_grade(
                hand,
                board,
                extra_dead=(
                    list(boards[1 - idx]) + list(partners_flat)
                ),
            )
            if len(board) in (3, 4, 5)
            else None
            for idx, board in enumerate(boards)
        )

    # Candidata CHECK_RAISE (ronda de tamaños 2026-11-06): el spot
    # de la doctrina — héroe en posición temprana con las nuts de
    # este board y equity de monstruo. La calificación la comparten
    # la trampa (sin apuesta enfrente: pasar para resubir) y la
    # resubida (tras pasar y enfrentar la apuesta que la trampa
    # buscaba, o cualquier apuesta tras su check). Con el parámetro
    # en None la calificación es falsa y nada cambia.
    checkraise_spot = (
        policy.checkraise_fraction is not None
        and not double_board
        and street in ("flop", "turn")
        and position in policy.checkraise_positions
        and nut_info is not None
        and nut_info.grade == "NUTS"
        and adjusted >= policy.checkraise_min_equity
    )

    fair_share: float | None = None
    preflop_cont_floor_applied = False
    relative_equity: float | None = None
    pot_odds_relative: float | None = None
    continue_threshold_relative: float | None = None
    raise_threshold_relative: float | None = None
    # Punto 3 bomba: SPR de compromiso calculado en esta
    # decisión (None = no computable: preflop, board simple,
    # sin apuesta enfrente o bote previo ≤ 0), si su puerta
    # aplicó y el desplazamiento efectivamente sumado a la
    # puerta de raise (0.0 = no aplicó).
    db_bomb_spr: float | None = None
    db_bomb_spr_applied = False
    db_bomb_spr_shift_applied = 0.0
    # Candidata autopsia C2: si el desplazamiento de la puerta de
    # raise postflop enfrentando apuesta aplicó en ESTA decisión
    # y cuánto sumó (0.0 = no aplicó).
    postflop_facing_raise_applied = False
    postflop_facing_raise_shift_applied = 0.0
    # Candidata turn PLO5 (re-análisis de ligas 2026-12-14): si el
    # piso específico de turn subió el margen de continuación en
    # ESTA decisión (False = no aplicó).
    turn_call_floor_applied = False
    # Candidata river DB: cuánto sumó el margen extra de river en
    # doble board a la puerta de continuación en ESTA decisión
    # (0.0 = no aplicó) y si la guarda de pago barato lo bloqueó
    # (True = el spot era barato y el extra no se aplicó).
    db_river_call_extra_applied = 0.0
    db_river_call_guard_blocked = False
    # Puerta de inversión alta (diagnóstico de equipo 2026-12-17):
    # cuánto sumó el margen extra a la puerta de continuación en
    # ESTA decisión (0.0 = no aplicó) y si la guarda de pago
    # barato lo bloqueó (True = el spot era barato y el extra no
    # se aplicó).
    high_invest_call_extra_applied = 0.0
    high_invest_call_guard_blocked = False
    if street == "preflop":
        n_players = state.num_opponents + 1
        fair_share = 1.0 / n_players
        relative_equity = adjusted * n_players
        pot_odds_relative = pot_odds * n_players
        # Los desplazamientos de memoria/still-to-act se suman SOBRE
        # la puerta resultante (el mayor de los dos componentes): son
        # ortogonales a la posición — enfrentar la 3ª subida o tener
        # cinco por hablar endurece igual mande el margen o el piso.
        continue_threshold_relative = (
            max(
                pot_odds_relative + policy.preflop_rel_margin + preflop_margin_shift,
                policy.preflop_rel_floor + preflop_floor_shift,
            )
            + raises_margin_shift
            + still_to_act_shift
        )
        continue_threshold = continue_threshold_relative / n_players
        raise_threshold_relative = max(
            pot_odds_relative + policy.preflop_raise_rel_edge,
            policy.preflop_raise_min_rel,
        )
        raise_threshold = raise_threshold_relative / n_players
        bet_min_equity = policy.preflop_raise_min_rel / n_players
        base_margin = policy.preflop_rel_margin
        margin = continue_threshold - pot_odds
        # Piso de continuación preflop sin resubida (candidata 3):
        # fuera del spot D6 (la previa agresiva del héroe en la
        # calle con resubida encima — ese spot es del freno), la
        # puerta relativa no baja del piso; topada en la puerta de
        # raise para que el knob jamás degrade un RAISE a FOLD.
        if (
            policy.preflop_cont_margin_floor > 0.0
            and state.to_call > 0
            and not (
                state.hero_last_action in ("bet", "raise")
                and state.raises_since_hero_action >= 1
            )
        ):
            floor_relative = (
                pot_odds_relative
                + policy.preflop_cont_margin_floor * n_players
            )
            floored = min(
                max(continue_threshold_relative, floor_relative),
                raise_threshold_relative,
            )
            if floored > continue_threshold_relative:
                preflop_cont_floor_applied = True
                continue_threshold_relative = floored
                continue_threshold = (
                    continue_threshold_relative / n_players
                )
                margin = continue_threshold - pot_odds
    else:
        base_margin = policy.safety_margin
        margin = base_margin + postflop_margin_shift + raises_margin_shift
        if policy.cont_call_margin_floor > 0.0:
            margin = max(margin, policy.cont_call_margin_floor)
        # Piso específico de turn (re-análisis de ligas
        # 2026-12-14, candidata 1): solo turn y solo enfrentando
        # apuesta (un CALL); el check gratis, el flop, el river y
        # la puerta de raise quedan intactos.
        if (
            policy.turn_call_margin_floor > 0.0
            and street == "turn"
            and state.to_call > 0
        ):
            floored_margin = max(margin, policy.turn_call_margin_floor)
            if floored_margin > margin:
                turn_call_floor_applied = True
                margin = floored_margin
        continue_threshold = pot_odds + margin
        raise_threshold = max(
            pot_odds + policy.raise_edge, policy.raise_min_equity
        )
        # MARGEN EXTRA DE RIVER EN DOBLE BOARD (candidata 2 del
        # re-análisis de ligas 2026-12-14): solo doble board,
        # solo river, solo enfrentando apuesta. La guarda de pago
        # barato (doctrina del Ingeniero) exenta el spot si
        # ``to_call`` ≤ el tope de ciegas o la cuota es mínima:
        # ahí el extra NO se aplica y la decisión sigue su curso.
        # Fuera de la guarda, el extra sube el margen — topado en
        # la puerta de raise para que la perilla solo convierta
        # CALL en FOLD, nunca RAISE en FOLD.
        if (
            policy.db_river_call_extra_margin > 0.0
            and double_board
            and street == "river"
            and state.to_call > 0
        ):
            if (
                state.to_call
                <= policy.db_river_call_cheap_max_bb * state.big_blind
                or pot_odds <= policy.db_river_call_cheap_max_pot_odds
            ):
                db_river_call_guard_blocked = True
            else:
                db_river_call_extra_applied = max(
                    0.0,
                    min(
                        policy.db_river_call_extra_margin,
                        raise_threshold - continue_threshold,
                    ),
                )
                if db_river_call_extra_applied > 0.0:
                    margin += db_river_call_extra_applied
                    continue_threshold = pot_odds + margin
        # PUERTA DE INVERSIÓN ALTA (diagnóstico de equipo
        # 2026-12-17): postflop (esta rama ya es solo postflop),
        # solo enfrentando apuesta, cuando el CALL cruzaría el
        # umbral de inversión total de la mano. La inversión ya
        # metida se deriva de ``total_invested_pct`` (fracción del
        # stack con que el héroe EMPEZÓ la mano): stack inicial =
        # hero_stack + ya metido ⇒ ya metido = pct/(1−pct) ×
        # hero_stack. Sin el dato (None) o con pct ≥ 1 (sin stack
        # vivo no hay call que endurecer) la perilla no actúa.
        # Fuera de la guarda de pago barato, el extra sube el
        # margen topado en la puerta de raise: solo convierte
        # CALL en FOLD, nunca RAISE en FOLD.
        if (
            policy.high_invest_call_extra_margin > 0.0
            and state.to_call > 0
            and state.total_invested_pct is not None
            and state.total_invested_pct < 1.0
        ):
            _pct = state.total_invested_pct
            _invested_bb = (
                _pct / (1.0 - _pct) * state.hero_stack / state.big_blind
            )
            _call_bb = (
                min(state.to_call, state.hero_stack) / state.big_blind
            )
            if (
                _invested_bb + _call_bb
                > policy.high_invest_call_threshold_bb
            ):
                if (
                    state.to_call
                    <= policy.high_invest_call_cheap_max_bb
                    * state.big_blind
                    or pot_odds
                    <= policy.high_invest_call_cheap_max_pot_odds
                ):
                    high_invest_call_guard_blocked = True
                else:
                    high_invest_call_extra_applied = max(
                        0.0,
                        min(
                            policy.high_invest_call_extra_margin,
                            raise_threshold - continue_threshold,
                        ),
                    )
                    if high_invest_call_extra_applied > 0.0:
                        margin += high_invest_call_extra_applied
                        continue_threshold = pot_odds + margin
        # Punto 3 bomba (2026-11-12): con apuesta enfrente en
        # doble board, el SPR de compromiso es el stack del
        # héroe sobre el bote PREVIO a esa apuesta
        # (pot − to_call). Solo si cae en [3.0, 5.0], el board
        # fuerte alcanza 0.80 y la disparidad 0.35, la puerta
        # de raise se endurece en el desplazamiento de la
        # Policy: la subida marginal cae por el fall-through
        # existente a la igualada. Nada más se toca.
        if (
            double_board
            and state.to_call > 0
            and (state.pot - state.to_call) > 0
        ):
            db_bomb_spr = state.hero_stack / (
                state.pot - state.to_call
            )
            if (
                policy.db_bomb_spr_raise_shift != 0.0
                and 3.0 <= db_bomb_spr <= 5.0
                and max(hero.equity_board1, hero.equity_board2) >= 0.80
                and abs(hero.equity_board1 - hero.equity_board2) >= 0.35
            ):
                db_bomb_spr_applied = True
                db_bomb_spr_shift_applied = (
                    policy.db_bomb_spr_raise_shift
                )
                raise_threshold += policy.db_bomb_spr_raise_shift
        # Candidata autopsia C2 (2026-12-14): la puerta de raise
        # postflop enfrentando apuesta sube en el desplazamiento
        # de la Policy; la subida marginal cae por el fall-through
        # existente a la igualada. Solo postflop con apuesta
        # enfrente; preflop y bet sin enfrentar quedan intactos.
        if (
            policy.postflop_facing_raise_shift != 0.0
            and state.to_call > 0
        ):
            postflop_facing_raise_applied = True
            postflop_facing_raise_shift_applied = (
                policy.postflop_facing_raise_shift
            )
            raise_threshold += policy.postflop_facing_raise_shift
        bet_min_equity = policy.bet_min_equity
    # Ya no hay descuento por mesa pequeña: el tamaño de mesa entra
    # por la cuota justa (la propia referencia escala con los rivales).
    table_adjustment = 0.0

    # Equity contra rangos (ronda de afinación 2026-11-06): la equity
    # Monte Carlo es contra manos ALEATORIAS; quien ya apostó/subió
    # en esta calle trae un rango, no una mano cualquiera. El
    # descuento SOLO toca la comparación de continuación (la puerta
    # de igualar), en ambas escalas: preflop el umbral absoluto ya
    # trae la escala relativa dividida, así que descontar la equity
    # absoluta es equivalente. Sin subida en la calle (p. ej. igualar
    # la ciega grande sin subida previa) no hay rango que descontar.
    range_discount = 0.0
    if state.to_call > 0 and state.raises_faced_street >= 1:
        range_discount = (
            policy.range_discount_preflop
            if street == "preflop"
            else policy.range_discount_postflop
        )
        if position in ("SB", "BB"):
            range_discount += policy.range_discount_blind_extra
        range_discount = min(0.9, max(0.0, range_discount))
    continue_equity = adjusted * (1.0 - range_discount)

    # Equity condicionada por rangos (§13): si la estimación
    # ponderada aplicó, ELLA es la base de la continuación (con
    # el mismo descuento por rango de siempre encima). Si además
    # un estrés §9.4/§10 estuviera activo, su bloque de abajo
    # recalcula la continuación sobre las equities uniformes
    # como hoy: la composición medida es una u otra, nunca las
    # dos (declarado en §13.2).
    db_range_continue_equity: float | None = None
    if db_range_applied and db_range_conditioned_adjusted is not None:
        db_range_continue_equity = db_range_conditioned_adjusted * (
            1.0 - range_discount
        )
        continue_equity = db_range_continue_equity

    # Lectura categórica (§16): si la lectura aplicó, su
    # equity condicionada — la de las clases nombradas, no la
    # del escalar — es la base de la continuación, con el
    # mismo descuento por rango encima. §13 y los estreses
    # están excluidos por la guarda; la protección (§15),
    # si dispara en este spot, sobrescribe este valor con el
    # suyo más abajo (precedencia por spot declarada en el
    # ensamble de CEREBRO_2).
    db_read_continue_equity: float | None = None
    if db_read_applied and db_read_conditioned_adjusted is not None:
        db_read_continue_equity = db_read_conditioned_adjusted * (
            1.0 - range_discount
        )
        continue_equity = db_read_continue_equity

    # Board sencillo (corrección 2026-12-18): si la estimación
    # condicionada por el rango del apostador aplicó en turn o
    # river, ELLA es la base de la continuación, con el mismo
    # descuento por rango encima — el espejo exacto de §13. Es
    # mutuamente excluyente con §13/§16 por construcción (ellos
    # exigen doble board; esta exige board sencillo), así que
    # nunca compiten por ``continue_equity``.
    sb_range_continue_equity: float | None = None
    if sb_range_applied and sb_range_conditioned is not None:
        sb_range_continue_equity = sb_range_conditioned * (
            1.0 - range_discount
        )
        continue_equity = sb_range_continue_equity

    # Protección del socio como regla propia (§15, 2026-11-09):
    # la doctrina del Ingeniero medida SOLA, sin estrés que
    # atenuar. Con la mano del socio conocida y la forma de
    # disparidad del Libro (el valor en UN board), se enumeran
    # las vías que empatan o ganan la mano del héroe en su
    # board fuerte (el método de §10) y la fracción f que usa
    # cartas del socio; la continuación se recomputa con la
    # penalización por disparidad aliviada en κ·f. La equity
    # simulada NO se toca — ya trae al socio muerto por la
    # inyección de la mesa —: se alivia solo el impuesto
    # plano a la unilateralidad, cuya justificación parcial
    # son las firmas (b)/(c) del Libro. No se apila con la
    # equity por rangos ni con los estreses: si alguno está
    # activo, la protección no aplica (composición declarada
    # en §15.1). En 0.0 no se enumera nada: identidad.
    db_protection_applied = False
    db_protection_fraction: float | None = None
    db_protection_board: int | None = None
    db_protection_threats: dict[str, int] | None = None
    db_protected_continue_equity: float | None = None
    if (
        double_board
        and street != "preflop"
        and state.to_call > 0
        and policy.db_partner_protection > 0.0
        and not lone_wolf  # en «solos» la capa de equipo está
        # apagada: no hay socio que proteger
        and policy.db_range_alpha == 0.0
        and policy.db_quarter_stress == 0.0
        and policy.db_strong_stress == 0.0
        and len(partners_flat) > 0
        and db_nut_infos is not None
    ):
        prot_strong_idx = 0 if hero.equity_board1 >= hero.equity_board2 else 1
        prot_eq_strong = max(hero.equity_board1, hero.equity_board2)
        prot_eq_weak = min(hero.equity_board1, hero.equity_board2)
        if (
            prot_eq_strong >= 0.70
            and prot_eq_weak <= 0.35
            and (prot_eq_strong - prot_eq_weak) >= 0.40
        ):
            prot_info = db_nut_infos[prot_strong_idx]
            if prot_info is not None:
                db_protection_threats = _db_strong_threats(
                    hand,
                    boards[prot_strong_idx],
                    boards[1 - prot_strong_idx],
                    prot_info.hero_score,
                    prot_info.hero_category,
                    partners_flat,
                )
                threat_total = (
                    db_protection_threats["tie_total"]
                    + db_protection_threats["beat_total"]
                )
                if threat_total > 0:
                    threat_blocked = (
                        db_protection_threats["tie_blocked"]
                        + db_protection_threats["beat_blocked"]
                    )
                    db_protection_fraction = threat_blocked / threat_total
                    kappa = min(1.0, policy.db_partner_protection)
                    relief = kappa * db_protection_fraction
                    if relief > 0.0:
                        combined_boards = (
                            hero.equity_board1 + hero.equity_board2
                        ) / 2.0
                        protected_adjusted = min(
                            1.0,
                            max(
                                0.0,
                                combined_boards
                                - penalty * (1.0 - relief)
                                + bonus,
                            ),
                        )
                        db_protected_continue_equity = (
                            protected_adjusted * (1.0 - range_discount)
                        )
                        continue_equity = db_protected_continue_equity
                        db_protection_board = prot_strong_idx + 1
                        db_protection_applied = True

    # Estrés de cuarteo (auditoría DB 2026-11-07, hueco G5): en
    # doble board, la equity combinada contra manos ALEATORIAS
    # sobreestima la mano de un solo board cuando hay apuesta
    # enfrente, porque el rango que apuesta en dos boards se
    # concentra en el board donde el héroe es débil. Con el
    # parámetro activo (> 0), la equity de CONTINUACIÓN se
    # recalcula con la equity del board débil reducida en la
    # fracción de estrés (1.0 = el board débil vale 0 al igualar,
    # el valor que midió el spot G5 contra rivales concretos
    # fuertes en ese board). Como el descuento por rango, solo
    # toca la comparación de continuación — la puerta de raise y
    # la de apuesta siguen con la equity ajustada — y la puerta de
    # equipo hereda la equity ya estresada. En 0 = sin estrés: la
    # continuación se juzga con la equity de siempre.
    db_stressed_continue_equity: float | None = None
    # Candidata §10 (2026-11-08): estrés del board FUERTE vulnerable
    # y lectura de protección del compañero. Declarado en
    # benchmarks/db_s10_estado.md: board fuerte = el de mayor
    # equity simulada (empate → board 1). Dispara si el grado de
    # nuts de ese board es SEGUNDA_NUTS o NO_NUTS (firma (c):
    # segunda-mejor) o si la mano es una escalera con empate real
    # enumerado (firma (b): empatable — una escalera nuts también
    # se chopa). La atenuación del socio descuenta la fracción de
    # las vías de amenaza activas que usan cartas suyas.
    db_strong_trigger: str | None = None
    db_strong_board: int | None = None
    db_strong_stress_effective: float | None = None
    db_strong_threats: dict[str, int] | None = None
    db_partner_blocker_fraction: float | None = None
    db_strong_stressed_continue_equity: float | None = None
    strong_applied = False
    if (
        double_board
        and street != "preflop"
        and state.to_call > 0
        and (policy.db_quarter_stress > 0.0 or policy.db_strong_stress > 0.0)
    ):
        strong_board = max(hero.equity_board1, hero.equity_board2)
        weak_board = min(hero.equity_board1, hero.equity_board2)
        strong_idx = 0 if hero.equity_board1 >= hero.equity_board2 else 1
        strong_factor = 1.0
        if policy.db_strong_stress > 0.0:
            strong_info = (
                db_nut_infos[strong_idx] if db_nut_infos is not None else None
            )
            if strong_info is not None:
                trig_second = strong_info.grade in (
                    GRADE_SECOND,
                    GRADE_NOT_NUTS,
                )
                trig_tie = False
                if trig_second or strong_info.hero_category == 5:
                    db_strong_threats = _db_strong_threats(
                        hand,
                        boards[strong_idx],
                        boards[1 - strong_idx],
                        strong_info.hero_score,
                        strong_info.hero_category,
                        partners_flat if not lone_wolf else (),
                    )
                    trig_tie = (
                        strong_info.hero_category == 5
                        and db_strong_threats["tie_total"] > 0
                    )
                # Máscara de componentes (variante estrecha): el
                # componente fuera de la máscara no dispara, y la
                # atenuación de abajo suma solo las vías del
                # componente que queda (las partes se construyen
                # desde trig_tie / trig_second ya filtrados).
                if policy.db_strong_components == "empate":
                    trig_second = False
                elif policy.db_strong_components == "segunda_mejor":
                    trig_tie = False
                if trig_second or trig_tie:
                    parts = []
                    threat_total = 0
                    threat_blocked = 0
                    if trig_tie:
                        parts.append("EMPATE")
                        threat_total += db_strong_threats["tie_total"]
                        threat_blocked += db_strong_threats["tie_blocked"]
                    if trig_second:
                        parts.append("SEGUNDA_MEJOR")
                        threat_total += db_strong_threats["beat_total"]
                        threat_blocked += db_strong_threats["beat_blocked"]
                    db_strong_trigger = "+".join(parts)
                    db_strong_board = strong_idx + 1
                    db_partner_blocker_fraction = (
                        threat_blocked / threat_total if threat_total else 0.0
                    )
                    attenuation = min(
                        1.0, max(0.0, policy.db_strong_partner_attenuation)
                    )
                    eff = min(1.0, policy.db_strong_stress) * (
                        1.0 - attenuation * db_partner_blocker_fraction
                    )
                    db_strong_stress_effective = min(
                        1.0, max(0.0, eff)
                    )
                    strong_factor = 1.0 - db_strong_stress_effective
                    strong_applied = True
        weak_factor = (
            1.0 - min(1.0, policy.db_quarter_stress)
            if policy.db_quarter_stress > 0.0
            else 1.0
        )
        if policy.db_quarter_stress > 0.0 or strong_applied:
            stressed_combined = (
                strong_factor * strong_board + weak_factor * weak_board
            ) / 2.0
            stressed_adjusted = min(
                1.0, max(0.0, stressed_combined - penalty + bonus)
            )
            db_stressed_continue_equity = stressed_adjusted * (
                1.0 - range_discount
            )
            continue_equity = db_stressed_continue_equity
            if strong_applied:
                db_strong_stressed_continue_equity = (
                    db_stressed_continue_equity
                )

    # Puerta de equipo: equity con la que el EQUIPO continúa — la del
    # héroe (ya descontada) más la fracción λ de la SUMA de las
    # equities de los compañeros ACTIVOS que la ruta inyectó como
    # conocidos (plomería D1: en pareja la suma es el compañero de
    # siempre, idéntico). Solo existe si la Policy la activa
    # (team_call_carry > 0) y hay compañero activo; y solo puede
    # IGUALAR: subir sigue exigiendo la equity propia.
    team_continue_equity: float | None = None
    if (
        partner_active
        and partners_active_equity_sum is not None
        and policy.team_call_carry > 0.0
    ):
        team_continue_equity = (
            continue_equity
            + policy.team_call_carry * partners_active_equity_sum
        )

    # §19.2, componente 3 — PRECIO DE VER LA NUESTRA (regla
    # del Ingeniero): en el flop de doble board, enfrentando
    # una apuesta de precio bajo con un proyecto real cuya
    # probabilidad de mejora el motor mide suficiente, el
    # umbral de continuación baja en el alivio declarado.
    # Con el alivio en 0 ni siquiera se computa la
    # probabilidad: identidad bit a bit. El umbral efectivo
    # manda en la continuación y en la puerta de equipo; la
    # puerta de subida no se toca.
    db_f1_price_relief_applied = 0.0
    db_f1_improve_prob: float | None = None
    db_f1_draw_classes: list | None = None
    if (
        policy.db_f1_price_relief > 0.0
        and double_board
        and street == "flop"
        and state.to_call > 0
        and state.pot > 0
        and state.to_call / state.pot
        <= policy.db_f1_price_pot_frac_max
    ):
        _imp = _range_read.draw_improvement_probability(
            list(hand),
            (boards[0], boards[1]),
            # Plomería D1: las muertas extra son la unión de
            # TODOS los socios listados (en pareja, el socio de
            # siempre — idéntico). Con esto la componente hereda
            # el conjunto completo y la herencia de R1 que la
            # auditoría asentó en R10 queda cerrada.
            dead_extra=list(partners_flat),
            samples=policy.db_f1_price_samples,
            seed=(seed if seed is not None else 0) + 104_729,
        )
        db_f1_improve_prob = _imp["p_improve"]
        db_f1_draw_classes = list(_imp["current_classes"])
        if (
            _imp["has_draw"]
            and _imp["p_improve"] >= policy.db_f1_price_min_improve
        ):
            db_f1_price_relief_applied = policy.db_f1_price_relief
    continue_threshold_eff = (
        continue_threshold - db_f1_price_relief_applied
    )

    def _db_nut_field(index: int, field: str):
        if db_nut_infos is None or db_nut_infos[index] is None:
            return None
        return getattr(db_nut_infos[index], field)

    explanation: dict = {
        "variant": variant,
        "street": street,
        "profile": profile_label,
        "position": state.position,
        "equity": hero.equity,
        "equity_board1": hero.equity_board1,
        "equity_board2": hero.equity_board2 if double_board else None,
        "scoop_rate": hero.scoop_rate if double_board else None,
        "equity_ci": [hero.equity_ci_low, hero.equity_ci_high],
        "adjusted_equity": adjusted,
        "double_board_penalty": penalty,
        "double_board_bonus": bonus,
        "pot_odds": pot_odds,
        "continue_threshold": continue_threshold,
        "raise_threshold": raise_threshold if state.to_call > 0 else None,
        "bet_threshold": bet_min_equity if state.to_call == 0 else None,
        "safety_margin": margin,
        "margin_applied": margin,
        "base_safety_margin": base_margin,
        "table_size_adjustment": table_adjustment,
        "table_size_adjusted": table_adjustment > 0.0,
        # Referencia preflop (None postflop): la escala de la cuota
        # justa contra la que se comparó, declarada para auditar.
        "fair_share": fair_share,
        "relative_equity": relative_equity,
        "pot_odds_relative": pot_odds_relative,
        "continue_threshold_relative": continue_threshold_relative,
        "raise_threshold_relative": raise_threshold_relative,
        "preflop_rel_margin": (
            policy.preflop_rel_margin if street == "preflop" else None
        ),
        "preflop_rel_floor": (
            policy.preflop_rel_floor if street == "preflop" else None
        ),
        # Piso de continuación preflop sin resubida (candidata 3 de
        # la auditoría 2026-12-13): el knob de la Policy y si en
        # ESTA decisión el piso efectivamente subió la puerta.
        "preflop_cont_margin_floor": (
            policy.preflop_cont_margin_floor
            if street == "preflop"
            else None
        ),
        "preflop_cont_floor_applied": (
            preflop_cont_floor_applied if street == "preflop" else None
        ),
        # Ajuste por posición aplicado en ESTA decisión (0.0 = ninguno).
        # Preflop desplaza margen y piso de la puerta relativa;
        # postflop, solo el margen de continuación.
        "position_preflop_margin_shift": (
            preflop_margin_shift if street == "preflop" else None
        ),
        "position_preflop_floor_shift": (
            preflop_floor_shift if street == "preflop" else None
        ),
        "position_postflop_margin_shift": (
            postflop_margin_shift if street != "preflop" else None
        ),
        "preflop_rel_margin_effective": (
            policy.preflop_rel_margin + preflop_margin_shift
            if street == "preflop"
            else None
        ),
        "preflop_rel_floor_effective": (
            policy.preflop_rel_floor + preflop_floor_shift
            if street == "preflop"
            else None
        ),
        # Memoria de la mano (auditoría Shanky §3.1/§3.3/§3.4): el
        # conteo que traía el estado y el desplazamiento que la
        # Policy aplicó por él (0.0 = dato declarado, sin uso).
        "raises_faced_street": state.raises_faced_street,
        "raises_faced_hand": state.raises_faced_hand,
        "hero_last_action": state.hero_last_action,
        "raises_since_hero_action": state.raises_since_hero_action,
        "hero_was_reraised": hero_was_reraised,
        "hero_checked_and_raised": bool(state.hero_checked_and_raised),
        "raises_margin_shift": raises_margin_shift,
        "still_to_act": state.still_to_act,
        "still_to_act_margin_shift": (
            still_to_act_shift if street == "preflop" else None
        ),
        "total_invested_pct": state.total_invested_pct,
        # Compañero y coordinación (ronda de afinación 2026-11-06):
        # la equity del segundo jugador conocido de la simulación
        # (el compañero inyectado por la mesa en «pareja»; None si
        # no hay), si sigue activo, la equity combinada del equipo,
        # la puerta de equipo resultante y el descuento por rango
        # aplicado a la equity de continuación. ``team_play`` lo
        # rellenan las ramas de decisión cuando dispara una jugada
        # coordinada (INVITACION / SANDWICH / ESCALADA).
        "partner_equity": partner_adjusted,
        "partner_active": (
            partner_active if partner_adjusted is not None else None
        ),
        # Plomería D1: la lista completa — equities ajustadas de
        # TODOS los socios que trae la simulación (None por
        # socio no simulado) y su actividad; None si no hay
        # ningún socio en el estado ni en la simulación.
        # ``partner_equity``/``partner_active`` conservan la
        # lectura heredada (primer socio / ¿hay alguno activo?).
        "partner_equities": (
            list(partners_adjusted) if partners_adjusted else None
        ),
        "partner_actives": (
            list(partners_active_flags) if partners_adjusted else None
        ),
        # Corrección D3 (2026-11-10): el parámetro conmutable y
        # cuántos socios foldeados quedaron fuera como cartas
        # muertas en ESTA decisión (0 con el parámetro apagado o
        # sin foldeados: la aproximación fantasma histórica).
        "folded_partner_dead_only": policy.folded_partner_dead_only,
        "partners_dead_only": partners_dead_only,
        "team_combined_equity": team_combined,
        "team_call_carry": policy.team_call_carry,
        "team_continue_equity": team_continue_equity,
        # Regla de ataque entre socios (2026-11-12): el interruptor
        # de la Policy y si ESTA decisión cayó en el estado
        # «solos» (capa de equipo apagada; socios tratados como
        # desconocidos con sus cartas muertas).
        "team_attack_when_alone": policy.team_attack_when_alone,
        "lone_wolf": lone_wolf,
        "range_discount": range_discount,
        "continue_equity": continue_equity,
        # Candidatas de la auditoría DB (2026-11-07): la escala de
        # penalización aplicada en esta decisión (1.0 fuera de
        # preflop o en board simple) y el estrés de cuarteo de la
        # Policy con la equity de continuación estresada resultante
        # (None = el estrés no aplicó en esta decisión).
        "db_preflop_penalty_scale": db_penalty_scale,
        "db_quarter_stress": policy.db_quarter_stress,
        "db_stressed_continue_equity": db_stressed_continue_equity,
        # Punto 3 bomba (2026-11-12): el desplazamiento de la
        # Policy, el SPR de compromiso calculado en esta
        # decisión (None = no computable), si su puerta
        # aplicó y el desplazamiento efectivamente sumado a
        # la puerta de raise (0.0 = no aplicó). El
        # ``raise_threshold`` de arriba ya lo incluye.
        "db_bomb_spr_raise_shift": policy.db_bomb_spr_raise_shift,
        "db_bomb_spr": db_bomb_spr,
        "db_bomb_spr_applied": db_bomb_spr_applied,
        "db_bomb_spr_shift_applied": db_bomb_spr_shift_applied,
        # Candidata autopsia C2 (2026-12-14): el desplazamiento de
        # la Policy y si en ESTA decisión subió la puerta de raise
        # postflop enfrentando apuesta (None preflop).
        "postflop_facing_raise_shift": (
            policy.postflop_facing_raise_shift
            if street != "preflop"
            else None
        ),
        "postflop_facing_raise_applied": (
            postflop_facing_raise_applied if street != "preflop" else None
        ),
        "postflop_facing_raise_shift_applied": (
            postflop_facing_raise_shift_applied
            if street != "preflop"
            else None
        ),
        # Candidata turn PLO5 (re-análisis de ligas 2026-12-14):
        # el piso específico de turn de la Policy y si en ESTA
        # decisión subió el margen de continuación (None fuera
        # de turn; el ``margin_applied`` ya lo incluye).
        "turn_call_margin_floor": (
            policy.turn_call_margin_floor if street == "turn" else None
        ),
        "turn_call_floor_applied": (
            turn_call_floor_applied if street == "turn" else None
        ),
        # Candidata river DB (2026-12-14): el margen extra de la
        # Policy, cuánto sumó en ESTA decisión a la puerta de
        # continuación (0.0 = no aplicó; el ``margin_applied`` ya
        # lo incluye) y si la guarda de pago barato lo bloqueó
        # (None preflop, como la candidata C2).
        "db_river_call_extra_margin": (
            policy.db_river_call_extra_margin
            if street != "preflop"
            else None
        ),
        "db_river_call_extra_applied": (
            db_river_call_extra_applied if street != "preflop" else None
        ),
        "db_river_call_guard_blocked": (
            db_river_call_guard_blocked if street != "preflop" else None
        ),
        # Puerta de inversión alta (diagnóstico de equipo
        # 2026-12-17): el margen extra de la Policy, cuánto sumó
        # en ESTA decisión a la puerta de continuación (0.0 = no
        # aplicó; el ``margin_applied`` ya lo incluye) y si la
        # guarda de pago barato lo bloqueó (None preflop, como la
        # candidata de river DB).
        "high_invest_call_extra_margin": (
            policy.high_invest_call_extra_margin
            if street != "preflop"
            else None
        ),
        "high_invest_call_extra_applied": (
            high_invest_call_extra_applied if street != "preflop" else None
        ),
        "high_invest_call_guard_blocked": (
            high_invest_call_guard_blocked if street != "preflop" else None
        ),
        # Candidata §10 (2026-11-08): el estrés del board fuerte de
        # la Policy, el disparador que lo activó en esta decisión
        # (None = no disparó), el board estresado (1|2), la fracción
        # efectiva tras la atenuación del socio, las vías de amenaza
        # contadas (None = no se enumeró), la fracción bloqueada
        # por el socio y la equity de continuación resultante
        # (None = el estrés del board fuerte no aplicó).
        "db_strong_stress": policy.db_strong_stress,
        "db_strong_components": policy.db_strong_components,
        "db_strong_trigger": db_strong_trigger,
        "db_strong_board": db_strong_board,
        "db_strong_stress_effective": db_strong_stress_effective,
        "db_strong_threats": db_strong_threats,
        "db_partner_blocker_fraction": db_partner_blocker_fraction,
        "db_strong_stressed_continue_equity": (
            db_strong_stressed_continue_equity
        ),
        # Equity condicionada por rangos (§13, 2026-11-09): el α
        # de la Policy, el conteo de acciones agresivas del
        # apostador que traía el estado (None = no plomeado), la
        # equity de continuación condicionada resultante (None =
        # no aplicó: apagada, sin conteo, o ESS insuficiente —
        # ``db_range_ess`` lo distingue) y si la continuación se
        # juzgó con ella.
        "db_range_alpha": policy.db_range_alpha,
        "db_range_strength_mode": policy.db_range_strength_mode,
        "db_range_bettor_actions": state.bettor_aggressive_actions,
        "db_range_conditioned_equity": db_range_continue_equity,
        "db_range_conditioned_combined": db_range_conditioned_combined,
        "db_range_ess": db_range_ess,
        "db_range_applied": db_range_applied,
        # Equity condicionada por el rango del apostador en
        # BOARD SENCILLO (corrección del cerebro común,
        # 2026-12-18): el α de la Policy, el conteo de acciones
        # agresivas del apostador que traía el estado (None = no
        # plomeado), la equity ponderada cruda del héroe (None =
        # no aplicó: apagada, fuera de turn/river, sin conteo o
        # ESS insuficiente — ``sb_range_ess`` lo distingue), la
        # equity de continuación resultante tras el descuento
        # por rango y si la continuación se juzgó con ella.
        "sb_range_alpha": policy.sb_range_alpha,
        "sb_range_bettor_actions": state.bettor_aggressive_actions,
        "sb_range_conditioned_equity": sb_range_conditioned,
        "sb_range_continue_equity": sb_range_continue_equity,
        "sb_range_ess": sb_range_ess,
        "sb_range_applied": sb_range_applied,
        # Escalado por tamaño de la apuesta actual (2026-12-19):
        # el β de la Policy y la razón apuesta/bote previo
        # derivada del estado (None = β en 0 o la candidata no
        # disparó: el exponente fue exactamente α·A).
        "sb_range_bet_mult": policy.sb_range_bet_mult,
        "sb_range_bet_ratio": sb_range_bet_ratio,
        # Resolución dentro de clase de la fuerza (2026-12-20):
        # el γ de la Policy (0.0 = la fuerza fue la de clase de
        # siempre en este spot).
        "sb_range_fine_blend": policy.sb_range_fine_blend,
        # Suavizado del acantilado ESS (2026-12-21): el δ de
        # la Policy y el peso λ con el que la ponderada entró
        # atenuada cuando el ESS cayó bajo el umbral (1.0 =
        # entró entera, ESS ≥ 8; None = no aplicó).
        "sb_range_ess_blend": policy.sb_range_ess_blend,
        "sb_range_ess_weight": sb_range_ess_weight,
        # Protección del socio como regla propia (§15,
        # 2026-11-09): el κ de la Policy, si la regla aplicó
        # (la continuación se juzgó con la penalización
        # aliviada), el board protegido (1|2), la fracción f
        # de vías de empate/derrota bloqueadas por el socio
        # (None = no se enumeró: sin socio, sin forma o κ en
        # 0), los contadores de la enumeración y la equity de
        # continuación protegida resultante (None = no
        # aplicó).
        "db_partner_protection": policy.db_partner_protection,
        "db_protection_applied": db_protection_applied,
        "db_protection_board": db_protection_board,
        "db_protection_fraction": db_protection_fraction,
        "db_protection_threats": db_protection_threats,
        "db_protected_continue_equity": db_protected_continue_equity,
        # Lectura categórica del rango rival (§16, 2026-11-09):
        # si el componente está activo en la Policy, la cubeta
        # del tamaño enfrentado y si es resubida, el ESS de los
        # pesos, si la lectura aplicó (la continuación se juzgó
        # con su equity condicionada), esa equity (combinada y
        # de continuación, None = no aplicó), el prior y la
        # posterior de clases (las 3 marginales mayores por
        # board con su %: la poda por bloqueadores se audita en
        # el prior; la lectura, en la posterior), los 3 pares
        # de clases mayores y el TECHO DE LA MESA (probabilidad
        # de que algún rival tenga una clase pagadora; se
        # computa en todo postflop con el componente activo,
        # se enfrente o no apuesta; None = componente apagado
        # o preflop).
        "db_read_classes": policy.db_read_classes,
        "db_read_applied": db_read_applied,
        "db_read_bettor_actions": state.bettor_aggressive_actions,
        "db_read_size_bucket": db_read_bucket,
        "db_read_current_raise": db_read_is_raise,
        "db_read_ess": db_read_ess,
        "db_read_conditioned_combined": db_read_conditioned_combined,
        "db_read_conditioned_equity": db_read_continue_equity,
        "db_read_prior_top": db_read_prior_top,
        "db_read_posterior_top": db_read_posterior_top,
        "db_read_top_pairs": db_read_top_pairs,
        "db_read_ceiling": db_read_ceiling,
        "db_read_table": policy.db_read_table,
        # Corrección F-1 (§19.2): el alivio de precio aplicado
        # a ESTA decisión y el umbral efectivo resultante, la
        # probabilidad de mejora medida que lo sostuvo (None
        # = la regla de precio no se evaluó: apagada, otra
        # calle o precio alto), la masa débil leída del
        # apostador y si el check-raise de la variante
        # sustituyó al fold (lo fija la rama de decisión).
        "db_f1_threshold_relief": db_f1_price_relief_applied,
        "db_f1_continue_threshold": continue_threshold_eff,
        "db_f1_improve_prob": db_f1_improve_prob,
        "db_f1_draw_classes": db_f1_draw_classes,
        "db_f1_weak_mass": db_read_weak_mass,
        "db_f1_checkraise_fired": False,
        "team_play": None,
        # Candidatas de tamaño (ronda de tamaños 2026-11-06): la
        # jugada que fijó la fracción de esta decisión (None = la
        # escalera de equity de siempre) y el tamaño del bote en
        # ciegas grandes, la unidad con la que BOTE_NUTS lo
        # clasifica en bandas.
        "sizing_play": None,
        "pot_in_bb": state.pot / state.big_blind,
        # Grado de nuts de la mano hecha (postflop, board simple):
        # expuesto, sin uso como puerta en esta pasada.
        "nut_grade": nut_info.grade if nut_info is not None else None,
        "nut_hero_category": (
            nut_info.hero_category_name if nut_info is not None else None
        ),
        "nut_board_best_category": (
            nut_info.nuts_category_name if nut_info is not None else None
        ),
        "nut_detail": nut_info.detail if nut_info is not None else None,
        # Grado de nuts por board en doble board (auditoría DB
        # 2026-11-07): el mismo grado de board simple calculado por
        # board y expuesto; None en board simple, preflop o si el
        # board aún no tiene 3+ cartas. Sin uso como puerta.
        "nut_grade_board1": _db_nut_field(0, "grade"),
        "nut_hero_category_board1": _db_nut_field(0, "hero_category_name"),
        "nut_board_best_category_board1": _db_nut_field(0, "nuts_category_name"),
        "nut_detail_board1": _db_nut_field(0, "detail"),
        "nut_grade_board2": _db_nut_field(1, "grade"),
        "nut_hero_category_board2": _db_nut_field(1, "hero_category_name"),
        "nut_board_best_category_board2": _db_nut_field(1, "nuts_category_name"),
        "nut_detail_board2": _db_nut_field(1, "detail"),
        "pot_limit": {
            "call_amount": limits.call_amount,
            "pot_after_call": limits.pot_after_call,
            "min_raise_to": limits.min_raise_to,
            "max_raise_to": limits.max_raise_to,
            "max_additional": limits.max_additional,
            "can_raise": limits.can_raise,
        },
        "num_simulations": num_simulations,
        "seed": seed,
        "num_opponents": state.num_opponents,
    }

    def finish(action: Action, amount: float, reason: str) -> Decision:
        if street == "preflop":
            reference_note = (
                f"; referencia preflop: cuota justa {fair_share:.3f} "
                f"(1/{state.num_opponents + 1}), equity relativa "
                f"{relative_equity:.2f}, umbral relativo de continuación "
                f"{continue_threshold_relative:.2f}"
            )
        else:
            reference_note = ""
        if street == "preflop" and (preflop_margin_shift or preflop_floor_shift):
            position_note = (
                f"; ajuste por posición {position}: margen "
                f"{preflop_margin_shift:+.2f}, piso {preflop_floor_shift:+.2f} "
                f"(puerta relativa resultante "
                f"{continue_threshold_relative:.2f})"
            )
        elif street != "preflop" and postflop_margin_shift:
            position_note = (
                f"; ajuste por posición {position}: margen de "
                f"continuación {postflop_margin_shift:+.2f}"
            )
        else:
            position_note = ""
        # Memoria de la mano: se declara siempre que el estado traiga
        # algo que declarar (conteo, acción propia o desplazamiento).
        memory_note = ""
        if (
            state.raises_faced_street
            or state.hero_last_action is not None
            or raises_margin_shift
        ):
            memory_note = (
                f"; memoria de la mano: {state.raises_faced_street} "
                f"subida(s) en la calle, {state.raises_faced_hand} en "
                f"la mano, última acción del héroe "
                f"{state.hero_last_action or 'ninguna'}"
            )
            if hero_was_reraised:
                memory_note += (
                    "; la acción volvió RESUBIDA tras su apuesta/subida"
                )
            if raises_margin_shift:
                memory_note += (
                    f"; desplazamiento por subidas "
                    f"{raises_margin_shift:+.2f}"
                )
        still_note = ""
        if street == "preflop" and state.still_to_act is not None:
            still_note = f"; por actuar tras el héroe: {state.still_to_act}"
            if still_to_act_shift:
                still_note += (
                    f"; desplazamiento still-to-act {still_to_act_shift:+.2f}"
                )
        invested_note = ""
        if state.total_invested_pct is not None:
            invested_note = (
                f"; invertido en la mano: "
                f"{state.total_invested_pct:.0%} de su stack inicial "
                f"(dato declarado, sin regla)"
            )
        nut_note = ""
        if nut_info is not None:
            if nut_info.grade == "NUTS":
                nut_note = "; trae las nuts de este board"
            elif nut_info.grade == "SEGUNDA_NUTS":
                nut_note = "; su mano es la segunda nuts de este board"
            elif nut_info.hero_category <= 5:
                nut_note = (
                    "; ojo: mano hecha fuerte que NO es las nuts de "
                    "este board"
                )
        db_nut_note = ""
        if db_nut_infos is not None:
            grades = ", ".join(
                f"board {i}: {info.grade}"
                for i, info in enumerate(db_nut_infos, start=1)
                if info is not None
            )
            if grades:
                db_nut_note = (
                    f"; grado de nuts por board ({grades}): expuesto, "
                    f"sin uso como puerta"
                )
        db_range_note = ""
        if db_range_applied and db_range_continue_equity is not None:
            db_range_note = (
                f"; equity de continuación condicionada por el "
                f"rango del apostador ({state.bettor_aggressive_actions} "
                f"acción(es) agresiva(s) en la mano, α "
                f"{policy.db_range_alpha}): {db_range_continue_equity:.3f} "
                f"en vez de la uniforme {adjusted * (1.0 - range_discount):.3f}"
            )
        sb_range_note = ""
        if sb_range_applied and sb_range_continue_equity is not None:
            _bet_note = (
                f", tamaño de la apuesta actual r "
                f"{sb_range_bet_ratio:.2f} con β "
                f"{policy.sb_range_bet_mult}"
                if sb_range_bet_ratio is not None else ""
            )
            _ess_note = (
                f", ESS {sb_range_ess:.1f} < "
                f"{_RANGE_ESS_MIN:.0f}: ponderada atenuada con "
                f"peso {sb_range_ess_weight:.2f} (δ "
                f"{policy.sb_range_ess_blend})"
                if sb_range_ess_weight is not None
                and sb_range_ess_weight < 1.0 else ""
            )
            sb_range_note = (
                f"; equity de continuación condicionada por el "
                f"rango del apostador en board sencillo "
                f"({state.bettor_aggressive_actions} acción(es) "
                f"agresiva(s) en la mano, α "
                f"{policy.sb_range_alpha}{_bet_note}{_ess_note}): "
                f"{sb_range_continue_equity:.3f} "
                f"en vez de la uniforme {adjusted * (1.0 - range_discount):.3f}"
            )
        db_read_note = ""
        if db_read_applied and db_read_posterior_top is not None:
            _accion = "resubida" if db_read_is_raise else "apuesta"
            _por_board = "; ".join(
                f"board {b}: "
                + ", ".join(
                    f"{t['nombre']} {t['prob']:.0%}"
                    for t in db_read_posterior_top[b]
                )
                for b in ("1", "2")
            )
            db_read_note = (
                f"; lectura del apostador ({_accion} {db_read_bucket}, "
                f"{state.bettor_aggressive_actions} acción(es) "
                f"agresiva(s)): {_por_board} — equity de continuación "
                f"por clases {db_read_continue_equity:.3f} en vez de "
                f"la uniforme {adjusted * (1.0 - range_discount):.3f}"
            )
        db_ceiling_note = ""
        if (
            db_read_ceiling is not None
            and db_read_ceiling <= 0.30
            and adjusted >= 0.70
        ):
            db_ceiling_note = (
                f"; techo de la mesa bajo ({db_read_ceiling:.2f}): "
                f"mis cartas bloquean las clases fuertes rivales y "
                f"casi nadie puede pagar — inducir en vez de cobrar "
                f"(lectura expuesta, sin regla)"
            )
        lone_wolf_note = ""
        if lone_wolf:
            lone_wolf_note = (
                "; SOLOS: sin rivales vivos — la capa de equipo "
                "está apagada y decide su política individual "
                "contra los socios como desconocidos (regla de "
                "ataque entre socios)"
            )
        explanation["reason"] = (
            f"{reason} [Perfil {profile_label}; calle {street}; margen "
            f"aplicado {margin:.2f}{reference_note}{position_note}"
            f"{memory_note}{still_note}{invested_note}{nut_note}"
            f"{db_nut_note}{db_range_note}{sb_range_note}{db_read_note}"
            f"{db_ceiling_note}{db_reraised_brake_note}{lone_wolf_note}.]"
        )
        return Decision(action=action, amount=float(amount), explanation=explanation)

    # Sin apuesta enfrente: check o apuesta por valor.
    if state.to_call == 0:
        # INVITACIÓN (equipo, jugada dictada por el usuario): el de
        # la mano hecha apuesta POCO para dejar entrar rivales
        # llevando el equipo la ventaja combinada, mientras el
        # compañero (activo, con equity viva: su proyecto) espera.
        # Sustituye al check y al tamaño estándar cuando el spot es
        # el medido: flop/turn de board simple, héroe con tercia o
        # mejor, compañero activo con equity >= el mínimo y equity
        # combinada del equipo >= el mínimo de la Policy.
        if (
            policy.team_invite_fraction is not None
            and not double_board
            and partner_active
            and invite_partner_equity is not None
            and team_combined is not None
            and street in ("flop", "turn")
            and invite_partner_equity
            >= policy.team_invite_partner_min_equity
            and team_combined >= policy.team_invite_min_combined
            and limits.can_raise
        ):
            hero_class = classify_hand(hand, boards[0], compute_outs=False)
            if hero_class.category <= 6:  # tercia o mejor: mano hecha
                fraction = policy.team_invite_fraction
                amount = fraction * float(state.pot)
                amount = max(float(state.big_blind), amount)
                amount = min(amount, limits.max_additional)
                explanation["sizing_fraction"] = fraction
                explanation["team_play"] = "INVITACION"
                return finish(
                    Action.RAISE,
                    amount,
                    f"Invitación de equipo: mano hecha (categoría "
                    f"{hero_class.category}) con el compañero activo "
                    f"(su equity {invite_partner_equity:.3f}) y la "
                    f"combinada del equipo {team_combined:.3f} >= "
                    f"{policy.team_invite_min_combined:.2f}: apuesta "
                    f"pequeña {fraction:.2f} del bote para dejar "
                    f"entrar rivales llevando el equipo la ventaja.",
                )
        # TRAMPA CHECK-RAISE (candidata de tamaños): en posición
        # temprana con las nuts y alguien por actuar detrás, pasar
        # en vez de la apuesta por valor que tocaba, para resubir
        # si le apuestan (la resubida vive en la rama con apuesta
        # enfrente, con la misma calificación). Solo sustituye a
        # una apuesta que el cerebro SÍ haría (equity sobre la
        # puerta): un check que ya era check no se disfraza de
        # trampa.
        if (
            checkraise_spot
            and adjusted >= bet_min_equity
            and state.still_to_act is not None
            and state.still_to_act >= 1
        ):
            explanation["sizing_play"] = "CHECK_TRAMPA"
            return finish(
                Action.CHECK,
                0.0,
                f"Check-trampa (candidata CHECK_RAISE): las nuts "
                f"en posición temprana {position} con equity "
                f"ajustada {adjusted:.3f} >= "
                f"{policy.checkraise_min_equity:.2f} y "
                f"{state.still_to_act} por actuar detrás: se pasa "
                f"para resubir si apuestan, en vez de la apuesta "
                f"por valor que espanta.",
            )
        # PROTECCIÓN (candidata aprobada por el usuario): la mano
        # hecha en board mojado contra varios rivales cuya equity
        # cae BAJO la puerta de apuesta — hoy el cerebro pasa y
        # regala la carta que lo mata (medido: tercia de ases en
        # board de dos colores contra 3, equity 0.53 → check).
        # Con la candidata, apuesta la fracción de protección para
        # cobrarle al proyecto. Es la única candidata que abre una
        # puerta: la de este spot exacto.
        if (
            policy.protect_fraction is not None
            and not double_board
            and street in ("flop", "turn")
            and state.num_opponents >= policy.protect_min_opponents
            and adjusted < bet_min_equity
            and adjusted >= policy.protect_min_equity
            and limits.can_raise
            and _board_is_wet(boards[0])
        ):
            hero_class = classify_hand(hand, boards[0], compute_outs=False)
            if hero_class.category <= 6:  # tercia o mejor: mano hecha
                fraction = policy.protect_fraction
                amount = fraction * float(state.pot)
                amount = max(float(state.big_blind), amount)
                amount = min(amount, limits.max_additional)
                explanation["sizing_fraction"] = fraction
                explanation["sizing_play"] = "PROTECCION"
                return finish(
                    Action.RAISE,
                    amount,
                    f"Apuesta de protección (candidata): mano "
                    f"hecha (categoría {hero_class.category}) en "
                    f"board mojado contra {state.num_opponents} "
                    f"rivales, equity ajustada {adjusted:.3f} bajo "
                    f"la puerta de valor {bet_min_equity:.2f} pero "
                    f"sobre el piso de protección "
                    f"{policy.protect_min_equity:.2f}: tamaño "
                    f"{fraction:.2f} del bote para cobrarle al "
                    f"proyecto en vez de regalar la carta.",
                )
        if adjusted >= bet_min_equity and limits.can_raise:
            fraction = _sizing_fraction_calle(adjusted, policy, street)
            # Candidatas de tamaño con las nuts / de inducción
            # (ronda de tamaños): sustituyen la fracción de la
            # escalera SOLO en su spot; precedencia INDUCCIÓN →
            # ESCALADA_CALLE → BOTE_NUTS. Inactivas con sus
            # parámetros en None: la fracción es la de siempre.
            sizing_play: str | None = None
            if (
                policy.induce_fraction is not None
                and not double_board
                and street in ("flop", "turn")
            ):
                hero_class = classify_hand(
                    hand, boards[0], compute_outs=False
                )
                if hero_class.category <= 6 and _has_nut_flush_draw(
                    hero_class, boards[0], partners_flat
                ):
                    fraction = policy.induce_fraction
                    sizing_play = "INDUCCION"
            if (
                sizing_play is None
                and nut_info is not None
                and nut_info.grade == "NUTS"
            ):
                if policy.nuts_street_fractions is not None:
                    street_fraction = policy.nuts_street_fractions[
                        {"flop": 0, "turn": 1, "river": 2}[street]
                    ]
                    if street_fraction is not None:
                        fraction = street_fraction
                        sizing_play = "ESCALADA_CALLE"
                if (
                    sizing_play is None
                    and policy.nuts_pot_tiers is not None
                ):
                    pot_bb = state.pot / state.big_blind
                    for cap, tier_fraction in policy.nuts_pot_tiers:
                        if pot_bb <= cap:
                            fraction = tier_fraction
                            sizing_play = "BOTE_NUTS"
                            break
            if sizing_play is not None:
                explanation["sizing_play"] = sizing_play
            # ESCALADA (equipo): con el compañero activo y la equity
            # combinada dominante, el tamaño sube al escalón de la
            # Policy aunque la equity propia sola diera uno menor.
            if (
                policy.team_escalation_min_combined is not None
                and partner_active
                and team_combined is not None
                and team_combined >= policy.team_escalation_min_combined
            ):
                fraction = max(fraction, policy.team_escalation_fraction)
                explanation["team_play"] = "ESCALADA"
            amount = fraction * float(state.pot)
            amount = max(float(state.big_blind), amount)
            amount = min(amount, limits.max_additional)
            explanation["sizing_fraction"] = fraction
            return finish(
                Action.RAISE,
                amount,
                f"Apuesta por valor: equity ajustada {adjusted:.3f} >= "
                f"{bet_min_equity:.2f}, tamaño {fraction:.2f} del bote."
                + (
                    f" Tamaño fijado por la candidata {sizing_play} "
                    f"(ronda de tamaños, docs/tamanos_shanky.md)."
                    if sizing_play is not None
                    else ""
                ),
            )
        return finish(
            Action.CHECK,
            0.0,
            f"Check: equity ajustada {adjusted:.3f} bajo el umbral de "
            f"apuesta por valor {bet_min_equity:.2f} y no hay apuesta enfrente.",
        )

    # Con apuesta enfrente. La continuación se juzga con la equity
    # descontada por rango (continue_equity); la subida, como
    # siempre, con la equity ajustada sin descontar: el descuento es
    # de la puerta de igualar, no de la de valor.
    continue_ok = continue_equity >= continue_threshold_eff
    team_gate_ok = (
        team_continue_equity is not None
        and team_continue_equity >= continue_threshold_eff
    )

    # FRENO ANTE RESUBIDA (orden del Ingeniero 2026-12-08;
    # docs/freno_resubida.md): la puerta propia de la regla,
    # ANTES de cualquier salida de esta sección. Solo vive si el
    # interruptor de la Policy está activo y la acción le volvió
    # resubida al héroe (``brake_active`` ya trae ``to_call`` > 0
    # vía ``hero_was_reraised``). Con las nuts la decisión sigue
    # el flujo de siempre (la resubida por valor queda libre);
    # sin la mejor mano: resubida all-in del rival = FOLD, RAISE
    # prohibido, y el CALL solo pasa como pago para ver la carta
    # (proyecto real y precio barato) tras la puerta de
    # continuación endurecida por la regla 1. El freno solo
    # recorta: jamás convierte un FOLD en CALL ni un CALL en
    # RAISE.
    if brake_active and not (
        double_board and street != "preflop" and policy.db_reraised_brake
    ):
        # TERRITORIO (composición del paquete 2026-12-08): en
        # doble board postflop, si el freno DB de la Cuadrilla C
        # está armado (``db_reraised_brake``) manda él — sus
        # veredictos por board son el diseño especializado — y
        # este bloque se retira para no aplicar dos frenos al
        # mismo spot. Si el freno DB NO está armado, este bloque
        # gobierna también el doble board, con la semántica con
        # la que la Cuadrilla A lo verificó (nuts en algún board
        # = libre). El freno DB no cubre preflop: ahí este
        # bloque manda siempre. El desplazamiento de margen de
        # la regla 1 (arriba) sí aplica donde esta perilla esté
        # armada: solo endurece la puerta de continuación.
        if double_board:
            brake_nut_grade: object = [
                info.grade if info is not None else None
                for info in (db_nut_infos or ())
            ]
            brake_has_nuts = any(
                info is not None and info.grade == "NUTS"
                for info in (db_nut_infos or ())
            )
        elif nut_info is not None:
            brake_nut_grade = nut_info.grade
            brake_has_nuts = nut_info.grade == "NUTS"
        else:
            # Preflop no hay board ni grado: ninguna mano «trae
            # lo mejor» en el sentido de la regla.
            brake_nut_grade = None
            brake_has_nuts = False
        brake_strong_outs: int | None = None
        if street in ("flop", "turn"):
            if double_board:
                brake_strong_outs = max(
                    classify_hand(
                        hand, board, list(other) + list(partners_flat)
                    ).strong_outs
                    for board, other in (
                        (boards[0], boards[1]),
                        (boards[1], boards[0]),
                    )
                )
            else:
                brake_strong_outs = classify_hand(
                    hand, boards[0], partners_flat
                ).strong_outs
        brake_cheap_pot = (
            pot_odds <= policy.reraised_brake_max_call_pot_frac
        )
        brake_cheap_stack = (
            state.to_call
            <= policy.reraised_brake_max_call_stack_frac
            * state.hero_stack
        )
        brake_draw_ok = bool(
            brake_strong_outs is not None
            and brake_strong_outs >= policy.reraised_brake_min_strong_outs
        )
        brake_gate_ok = continue_ok or team_gate_ok
        brake_call_ok = bool(
            brake_gate_ok
            and brake_cheap_pot
            and brake_cheap_stack
            and (street == "preflop" or brake_draw_ok)
        )
        explanation["reraised_brake"] = {
            "fired": True,
            "has_nuts": brake_has_nuts,
            "nut_grade": brake_nut_grade,
            "strong_outs": brake_strong_outs,
            "pot_frac": pot_odds,
            "cheap_pot": brake_cheap_pot,
            "cheap_stack": brake_cheap_stack,
            "draw_ok": brake_draw_ok,
            "margin_shift": brake_margin_shift,
        }
        if isinstance(brake_nut_grade, list):
            brake_grade_txt = "por board " + "/".join(
                str(g) for g in brake_nut_grade
            )
        elif brake_nut_grade is None:
            brake_grade_txt = "ninguno (preflop: no hay board)"
        else:
            brake_grade_txt = str(brake_nut_grade)
        if not brake_has_nuts:
            if state.to_call >= state.hero_stack:
                explanation["reraised_brake"]["verdict"] = "fold_allin"
                return finish(
                    Action.FOLD,
                    0.0,
                    f"Freno ante resubida: el rival resubió hasta "
                    f"cubrir al héroe (por igualar "
                    f"{state.to_call:.0f} >= stack "
                    f"{state.hero_stack:.0f}) y el héroe no trae "
                    f"las nuts de este board (grado "
                    f"{brake_grade_txt}): fold. Sin la mejor mano "
                    f"no se paga una resubida all-in.",
                )
            if brake_call_ok:
                explanation["reraised_brake"]["verdict"] = "call"
                if street == "preflop":
                    brake_call_reason = (
                        f"precio barato (pot odds {pot_odds:.3f} "
                        f"<= {policy.reraised_brake_max_call_pot_frac:.2f} "
                        f"y por igualar {state.to_call:.0f} <= el "
                        f"{policy.reraised_brake_max_call_stack_frac:.0%} "
                        f"del stack)"
                    )
                else:
                    brake_call_reason = (
                        f"proyecto real de {brake_strong_outs} outs "
                        f"(>= {policy.reraised_brake_min_strong_outs}) "
                        f"y precio barato (pot odds {pot_odds:.3f} "
                        f"<= {policy.reraised_brake_max_call_pot_frac:.2f} "
                        f"y por igualar {state.to_call:.0f} <= el "
                        f"{policy.reraised_brake_max_call_stack_frac:.0%} "
                        f"del stack)"
                    )
                return finish(
                    Action.CALL,
                    call_amount,
                    f"Freno ante resubida: le resubieron y no trae "
                    f"la mejor mano (grado {brake_grade_txt}), así "
                    f"que resubir queda prohibido; se paga solo "
                    f"para ver la carta: {brake_call_reason}, y la "
                    f"equity de continuación "
                    f"{continue_equity:.3f} cubre la puerta "
                    f"endurecida {continue_threshold_eff:.3f}.",
                )
            brake_fold_reasons: list[str] = []
            if street == "river":
                brake_fold_reasons.append(
                    "en river no hay carta que ver"
                )
            elif street != "preflop" and not brake_draw_ok:
                brake_fold_reasons.append(
                    f"no hay proyecto real (outs "
                    f"{brake_strong_outs} < "
                    f"{policy.reraised_brake_min_strong_outs})"
                )
            if not brake_cheap_pot:
                brake_fold_reasons.append(
                    f"el precio no es barato (pot odds "
                    f"{pot_odds:.3f} > "
                    f"{policy.reraised_brake_max_call_pot_frac:.2f})"
                )
            if not brake_cheap_stack:
                brake_fold_reasons.append(
                    f"por igualar {state.to_call:.0f} supera el "
                    f"{policy.reraised_brake_max_call_stack_frac:.0%} "
                    f"del stack {state.hero_stack:.0f}"
                )
            if not brake_gate_ok:
                brake_fold_reasons.append(
                    f"la equity de continuación "
                    f"{continue_equity:.3f} no cubre la puerta "
                    f"endurecida {continue_threshold_eff:.3f}"
                )
            explanation["reraised_brake"]["verdict"] = "fold"
            return finish(
                Action.FOLD,
                0.0,
                f"Freno ante resubida: le resubieron y no trae "
                f"las nuts (grado {brake_grade_txt}): resubir "
                f"queda prohibido y no se paga porque "
                + "; ".join(brake_fold_reasons)
                + ".",
            )
        explanation["reraised_brake"]["verdict"] = "nuts_libre"

    # FRENO ANTE RESUBIDA en doble board (Cuadrilla C, 2026-12-08;
    # docs/freno_db_holdem.md): veredicto del tope duro del §4 del
    # informe, adaptado a dos boards. Solo con la perilla armada,
    # solo doble board postflop y solo si la acción le volvió
    # resubida al héroe; en cualquier otro caso el veredicto es
    # None y las puertas de abajo son las de siempre, bit a bit.
    if (
        policy.db_reraised_brake
        and double_board
        and street != "preflop"
        and hero_was_reraised
        and db_nut_infos is not None
        and all(info is not None for info in db_nut_infos)
    ):
        brake_grades = [info.grade for info in db_nut_infos]
        brake_best = sum(1 for g in brake_grades if g == "NUTS")
        brake_equity = continue_equity * (
            1.0 - policy.db_reraised_brake_range_discount
        )
        brake_price_ok = brake_equity >= pot_odds
        brake_all_in = state.to_call >= state.hero_stack
        brake_cheap = (
            pot_odds <= policy.db_reraised_brake_max_call_pot_frac
            and state.to_call
            <= policy.db_reraised_brake_max_call_stack_frac * state.hero_stack
        )
        brake_outs: int | None = None
        if street in ("flop", "turn"):
            brake_outs = max(
                classify_hand(
                    hand,
                    boards[idx],
                    dead_cards=(
                        list(boards[1 - idx]) + list(partners_flat)
                    ),
                ).strong_outs
                for idx in range(2)
            )
        brake_draw_ok = (
            brake_outs is not None
            and brake_outs >= policy.db_reraised_brake_min_strong_outs
        )
        if brake_best == 2:
            # La mejor mano en AMBOS boards (scoop asegurado):
            # el freno no ata; la decisión es la de las puertas.
            db_reraised_brake_verdict = None
        elif brake_all_in:
            # All-in rival: fold salvo traer lo mejor en algún
            # board — con medio bote asegurado, igualar se juzga
            # por el precio sobre la equity combinada.
            db_reraised_brake_verdict = (
                "CAP" if (brake_best >= 1 and brake_price_ok) else "FOLD"
            )
        elif brake_best == 1:
            # Medio bote asegurado con las nuts de un board. La
            # resubida solo se permite si el OTRO board no va
            # donado (su equity cubre la cuota justa); si va
            # donado, el tope es igualar a precio justo.
            brake_other_idx = (
                0 if brake_grades[0] != "NUTS" else 1
            )
            brake_other_eq = (
                hero.equity_board1
                if brake_other_idx == 0
                else hero.equity_board2
            )
            brake_fair = 1.0 / (state.num_opponents + 1)
            if brake_other_eq >= brake_fair:
                db_reraised_brake_verdict = None
            else:
                db_reraised_brake_verdict = "CAP" if brake_price_ok else "FOLD"
        elif street == "river":
            # Sin la mejor mano en ningún board y sin carta que
            # ver: el §4 no deja nada que pagar.
            db_reraised_brake_verdict = "FOLD"
        else:
            # Flop/turn sin la mejor mano: igualar SOLO para ver
            # la carta — proyecto real y precio barato — y la
            # equity recalculada debe cubrir el precio.
            db_reraised_brake_verdict = (
                "CAP"
                if (brake_draw_ok and brake_cheap and brake_price_ok)
                else "FOLD"
            )
        if db_reraised_brake_verdict is not None:
            db_reraised_brake_detail = {
                "grades": brake_grades,
                "best_boards": brake_best,
                "verdict": db_reraised_brake_verdict,
                "brake_equity": brake_equity,
                "strong_outs": brake_outs,
                "all_in_faced": brake_all_in,
            }
            explanation["db_reraised_brake"] = db_reraised_brake_detail
            db_reraised_brake_note = (
                f"; FRENO DB ante resubida: grados por board "
                f"{brake_grades}, veredicto {db_reraised_brake_verdict} "
                f"(equity del freno {brake_equity:.3f} contra "
                f"precio {pot_odds:.3f}"
                + (
                    f", outs fuertes {brake_outs}"
                    if brake_outs is not None
                    else ""
                )
                + ")"
            )
    # PUERTA DE SHOWDOWN en doble board (candidata 2 de la
    # auditoría de fugas 2026-12-13): con la perilla armada, en
    # turn/river enfrentando apuesta, si la equity del board débil
    # cae bajo el piso (múltiplo de la cuota justa), FOLD directo —
    # manda sobre la puerta de continuación, la de equipo y el
    # veredicto CAP del freno DB (que solo prohíbe resubir): pagar
    # para llegar a un showdown donde un board va donado es justo
    # la fuga medida. Con la perilla en False este bloque ni se
    # evalúa: identidad bit a bit.
    if policy.db_showdown_gate and double_board and street in ("turn", "river"):
        gate_weak_equity = min(hero.equity_board1, hero.equity_board2)
        gate_fair_share = 1.0 / (state.num_opponents + 1)
        gate_floor = policy.db_showdown_gate_weak_floor_mult * gate_fair_share
        gate_cheap_blocked = False
        if (
            gate_weak_equity < gate_floor
            and policy.db_showdown_gate_cheap_river_guard
            and street == "river"
            and state.to_call > 0
            and (
                state.to_call
                <= policy.db_showdown_gate_cheap_max_bb * state.big_blind
                or pot_odds <= policy.db_showdown_gate_cheap_max_pot_odds
            )
        ):
            # Guarda de pago barato en river: el precio manda —
            # la equity necesaria para que pagar sea correcto es
            # mínima y la puerta no foldea este spot. Se anota en
            # la explicación (fired=False) y la decisión sigue su
            # curso normal, como si la puerta no existiera aquí.
            gate_cheap_blocked = True
            explanation["db_showdown_gate"] = {
                "fired": False,
                "blocked_by_cheap_river_guard": True,
                "weak_board_equity": gate_weak_equity,
                "floor": gate_floor,
                "fair_share": gate_fair_share,
                "floor_mult": policy.db_showdown_gate_weak_floor_mult,
                "street": street,
                "to_call": state.to_call,
                "pot_odds": pot_odds,
                "cheap_max_bb": policy.db_showdown_gate_cheap_max_bb,
                "cheap_max_pot_odds": policy.db_showdown_gate_cheap_max_pot_odds,
            }
        if gate_weak_equity < gate_floor and not gate_cheap_blocked:
            explanation["db_showdown_gate"] = {
                "fired": True,
                "weak_board_equity": gate_weak_equity,
                "floor": gate_floor,
                "fair_share": gate_fair_share,
                "floor_mult": policy.db_showdown_gate_weak_floor_mult,
                "street": street,
            }
            return finish(
                Action.FOLD,
                0.0,
                f"Fold por la PUERTA DE SHOWDOWN de doble board: "
                f"en {street} la equity de su board débil "
                f"{gate_weak_equity:.3f} cae bajo el piso "
                f"{gate_floor:.3f} ({policy.db_showdown_gate_weak_floor_mult:.2f} "
                f"× cuota justa {gate_fair_share:.3f}): no se paga "
                f"por llegar a un showdown con un board donado.",
            )
    if db_reraised_brake_verdict == "FOLD":
        return finish(
            Action.FOLD,
            0.0,
            f"Fold por el FRENO de doble board ante resubida: la "
            f"acción le volvió resubida y no trae las nuts en "
            f"ningún board que lo cubra (grados "
            f"{db_reraised_brake_detail['grades'] if db_reraised_brake_detail else '?'}); "
            f"sin la mejor mano no se resube y solo se paga con "
            f"proyecto real a precio barato — este spot no lo "
            f"cumple (equity del freno "
            f"{db_reraised_brake_detail['brake_equity']:.3f} contra precio "
            f"{pot_odds:.3f}).",
        )
    if not continue_ok and not team_gate_ok:
        # RESCATE DE LA CIEGA CHICA BARATA (Cuadrilla F1,
        # 2026-12-08; docs/fuga_sb_preflop.md): la decisión ya
        # es FOLD por las puertas de siempre — en los spots del
        # corte D la tumba el piso relativo, que no mira el
        # precio — y el informe midió que ahí se tiran fichas:
        # SB preflop, board sencillo, igualar <= el tope de
        # ciegas de la perilla y equity ajustada por encima de
        # las pot odds + el borde ⇒ CALL. Es la corrección
        # literal del informe («si to_call <= 1 BB y equity >
        # pot_odds + 0.10, no foldear») detrás de su
        # interruptor; con el interruptor en False ni se evalúa
        # y el fold de abajo es el de siempre. Doble board
        # excluido por declaración (ver la Policy).
        if (
            policy.preflop_sb_cheap_complete
            and street == "preflop"
            and not double_board
            and position == "SB"
            and 0.0 < state.to_call
            <= policy.preflop_sb_cheap_complete_max_bb * state.big_blind
            and adjusted
            > pot_odds + policy.preflop_sb_cheap_complete_min_edge
        ):
            explanation["preflop_sb_cheap_complete"] = {
                "fired": True,
                "equity": adjusted,
                "pot_odds": pot_odds,
                "to_call": state.to_call,
                "big_blind": state.big_blind,
                "max_bb": policy.preflop_sb_cheap_complete_max_bb,
                "min_edge": policy.preflop_sb_cheap_complete_min_edge,
            }
            return finish(
                Action.CALL,
                call_amount,
                f"Call por el rescate de la ciega chica barata "
                f"(F1): la SB foldeaba por las puertas de "
                f"siempre (equity ajustada {adjusted:.3f} bajo "
                f"el umbral {continue_threshold_eff:.3f}), pero "
                f"igualar cuesta {state.to_call:.0f} <= "
                f"{policy.preflop_sb_cheap_complete_max_bb:.1f} "
                f"ciegas grandes y su equity {adjusted:.3f} "
                f"supera las pot odds {pot_odds:.3f} + el borde "
                f"{policy.preflop_sb_cheap_complete_min_edge:.2f}: "
                f"a este precio no se foldea la ciega.",
            )
        # §19.2, componente 4 — CHECK-RAISE COMO ALTERNATIVA
        # al fold (variante medida, no asumida): la decisión
        # sería FOLD aun tras la recalibración, el tamaño y
        # el precio; si la lectura aplicó y su equity quedó
        # cerca del umbral, el héroe trae el bloqueador del
        # color a las nuts y la masa leída del apostador es
        # débil, la variante sube en vez de foldear. El
        # tamaño es el de valor de la casa (la fracción de
        # la escalera sobre el bote tras igualar, con los
        # topes pot-limit de siempre).
        if (
            policy.db_f1_checkraise
            and db_reraised_brake_verdict is None
            and double_board
            and street in ("flop", "turn")
            and limits.can_raise
            and db_read_applied
            and db_read_continue_equity is not None
            and db_read_continue_equity
            >= continue_threshold_eff - policy.db_f1_checkraise_max_gap
            and db_read_continue_equity
            >= policy.db_f1_checkraise_min_equity
            and db_read_weak_mass is not None
            and db_read_weak_mass >= policy.db_f1_checkraise_weak_mass
            and _range_read.hero_has_nut_flush_blocker(
                list(hand), (boards[0], boards[1]))
        ):
            fraction = _sizing_fraction(db_read_continue_equity, policy)
            increment = fraction * limits.pot_after_call
            increment = max(
                increment, limits.min_raise_increment or increment)
            increment = min(
                increment, limits.max_raise_increment or increment)
            explanation["sizing_play"] = "F1_CHECK_RAISE"
            explanation["sizing_fraction"] = fraction
            explanation["db_f1_checkraise_fired"] = True
            return finish(
                Action.RAISE,
                call_amount + increment,
                f"Check-raise de la corrección F-1 (§19.2): la "
                f"lectura foldeaba con equity condicionada "
                f"{db_read_continue_equity:.3f} a "
                f"{continue_threshold_eff - db_read_continue_equity:.3f} "
                f"del umbral efectivo {continue_threshold_eff:.3f}, "
                f"el héroe trae el bloqueador del color a las "
                f"nuts y la masa débil leída del apostador es "
                f"{db_read_weak_mass:.2f}; se sube "
                f"{fraction:.2f} del bote tras igualar en vez "
                f"de foldear.",
            )
        return finish(
            Action.FOLD,
            0.0,
            f"Fold: equity ajustada {adjusted:.3f} < pot odds {pot_odds:.3f} "
            f"+ margen {margin:.2f} (umbral {continue_threshold_eff:.3f})"
            + (
                f"; con el descuento por rango la equity de "
                f"continuación es {continue_equity:.3f}"
                if range_discount
                else ""
            )
            + (
                f"; con el estrés de cuarteo (db_quarter_stress "
                f"{policy.db_quarter_stress:.2f}) la equity de "
                f"continuación es {db_stressed_continue_equity:.3f}"
                if db_stressed_continue_equity is not None
                else ""
            )
            + (
                f"; con el estrés del board fuerte (db_strong_stress "
                f"{policy.db_strong_stress:.2f}, disparador "
                f"{db_strong_trigger}, efectivo "
                f"{db_strong_stress_effective:.2f} tras la protección "
                f"del compañero: fracción bloqueada "
                f"{db_partner_blocker_fraction:.2f}) la equity de "
                f"continuación es {db_strong_stressed_continue_equity:.3f}"
                if db_strong_stressed_continue_equity is not None
                else ""
            )
            + (
                f"; con la protección del socio (db_partner_"
                f"protection {policy.db_partner_protection:.2f}, "
                f"fracción bloqueada {db_protection_fraction:.2f} "
                f"de las vías del board {db_protection_board}) la "
                f"equity de continuación es "
                f"{db_protected_continue_equity:.3f}"
                if db_protected_continue_equity is not None
                else ""
            )
            + (
                f"; ni la puerta de equipo la cubre (equity de "
                f"equipo {team_continue_equity:.3f} con λ="
                f"{policy.team_call_carry:.2f})"
                if team_continue_equity is not None
                else ""
            )
            + (
                f"; con el precio de ver la nuestra (§19.2: "
                f"alivio {db_f1_price_relief_applied:.2f} con "
                f"probabilidad de mejora medida "
                f"{db_f1_improve_prob:.2f}) el umbral efectivo "
                f"es {continue_threshold_eff:.3f}"
                if db_f1_price_relief_applied > 0.0
                and db_f1_improve_prob is not None
                else ""
            )
            + ".",
        )

    if (
        continue_ok
        and adjusted >= raise_threshold
        and limits.can_raise
        and db_reraised_brake_verdict is None
    ):
        # NO-EXPULSIÓN (equipo): con el compañero activo, una subida
        # apenas por encima del umbral le pone precio a SU
        # continuación; si la equity propia no supera el umbral por
        # el colchón de la Policy, la jugada coordinada es igualar y
        # dejar al compañero dentro del bote del equipo.
        if (
            policy.team_no_expel > 0.0
            and partner_active
            and adjusted < raise_threshold + policy.team_no_expel
        ):
            explanation["team_play"] = "NO_EXPULSION"
            return finish(
                Action.CALL,
                call_amount,
                f"Call coordinado (no expulsar al compañero): equity "
                f"ajustada {adjusted:.3f} supera el umbral de raise "
                f"{raise_threshold:.3f} por menos del colchón de "
                f"equipo {policy.team_no_expel:.2f} con el compañero "
                f"activo (su equity "
                f"{invite_partner_equity if invite_partner_equity is not None else 0.0:.3f}); "
                f"se iguala para no ponerle precio a su continuación.",
            )
        fraction = _sizing_fraction_calle(adjusted, policy, street)
        # ESCALADA (equipo): idéntica a la de la apuesta por valor.
        if (
            policy.team_escalation_min_combined is not None
            and partner_active
            and team_combined is not None
            and team_combined >= policy.team_escalation_min_combined
        ):
            fraction = max(fraction, policy.team_escalation_fraction)
            explanation["team_play"] = "ESCALADA"
        # CHECK_RAISE (candidata): llegó a la subida tras pasar en
        # posición temprana con las nuts: la fracción de la
        # candidata manda sobre la escalera si es mayor.
        if (
            checkraise_spot
            and policy.checkraise_fraction is not None
            and state.hero_last_action == "check"
            and fraction < policy.checkraise_fraction
        ):
            fraction = policy.checkraise_fraction
            explanation["sizing_play"] = "CHECK_RAISE"
        increment = fraction * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        increment = min(increment, limits.max_raise_increment or increment)
        explanation["sizing_fraction"] = fraction
        return finish(
            Action.RAISE,
            call_amount + increment,
            f"Raise por valor: equity ajustada {adjusted:.3f} >= umbral de "
            f"raise {raise_threshold:.3f}; incremento {fraction:.2f} del bote "
            f"tras igualar, dentro de [mín, máx] pot-limit.",
        )

    # TRAMPA EN SÁNDWICH (equipo, jugada dictada por el usuario): el
    # héroe pasó en esta calle trayendo el proyecto de color a las
    # nuts; el compañero apostó (hay subida en la calle) y los
    # rivales de en medio ya entraron; con el compañero activo y la
    # equity combinada dominante, la igualada se convierte en
    # RESUBIDA al bote: la trampa se cierra con los de en medio
    # atrapados. Aproximación declarada: el estado no dice quién
    # apostó ni quién igualó; el disparador exige check propio,
    # subida en la calle, compañero activo y combinada alta, y se
    # mide tal cual en el banco.
    if (
        policy.team_sandwich_min_combined is not None
        and db_reraised_brake_verdict is None
        and not double_board
        and partner_active
        and team_combined is not None
        and team_combined >= policy.team_sandwich_min_combined
        and street in ("flop", "turn")
        and state.hero_last_action == "check"
        and state.raises_faced_street >= 1
        and limits.can_raise
    ):
        hero_class = classify_hand(hand, boards[0], compute_outs=False)
        if hero_class.flush_draw and hero_class.flush_high == 14:
            fraction = 1.0
            increment = fraction * limits.pot_after_call
            increment = max(increment, limits.min_raise_increment or increment)
            increment = min(increment, limits.max_raise_increment or increment)
            explanation["sizing_fraction"] = fraction
            explanation["team_play"] = "SANDWICH"
            return finish(
                Action.RAISE,
                call_amount + increment,
                f"Trampa en sándwich de equipo: pasó en esta calle "
                f"con el proyecto de color a las nuts (as en mano), "
                f"hubo apuesta con el compañero activo (su equity "
                f"{invite_partner_equity if invite_partner_equity is not None else 0.0:.3f}) "
                f"y la combinada del equipo {team_combined:.3f} >= "
                f"{policy.team_sandwich_min_combined:.2f}: resubida "
                f"al bote para atrapar a los rivales de en medio.",
            )

    if not continue_ok and team_gate_ok:
        if partner_list_mode:
            team_call_reason = (
                f"Call de equipo: la equity propia de continuación "
                f"{continue_equity:.3f} no cubre el umbral "
                f"{continue_threshold:.3f}, pero la del equipo sí: "
                f"{continue_equity:.3f} + λ {policy.team_call_carry:.2f} "
                f"× suma de equities de los compañeros activos "
                f"{partners_active_equity_sum if partners_active_equity_sum is not None else 0.0:.3f} = "
                f"{team_continue_equity if team_continue_equity is not None else 0.0:.3f} "
                f">= {continue_threshold:.3f}. El precio lo recupera el "
                f"equipo (gana cualquiera de los nuestros), no el "
                f"héroe solo."
            )
        else:
            team_call_reason = (
                f"Call de equipo: la equity propia de continuación "
                f"{continue_equity:.3f} no cubre el umbral "
                f"{continue_threshold:.3f}, pero la del equipo sí: "
                f"{continue_equity:.3f} + λ {policy.team_call_carry:.2f} "
                f"× equity del compañero "
                f"{partner_adjusted if partner_adjusted is not None else 0.0:.3f} = "
                f"{team_continue_equity if team_continue_equity is not None else 0.0:.3f} "
                f">= {continue_threshold:.3f}. El precio lo recupera el "
                f"equipo (gana cualquiera de los dos), no el héroe solo."
            )
        return finish(Action.CALL, call_amount, team_call_reason)

    # CHECK_RAISE (candidata de tamaños): el héroe pasó en esta
    # calle en posición temprana trayendo las nuts y le apostaron;
    # la puerta genérica solo daba para igualar, pero la doctrina
    # es RESUBIR (no le gusta el check-call): la igualada se
    # convierte en resubida a la fracción de la candidata. Espejo
    # de la regla del esqueleto Cash de Shanky: `position = first
    # and botslastaction = check and havenuts → raisepot`.
    if (
        checkraise_spot
        and db_reraised_brake_verdict is None
        and policy.checkraise_fraction is not None
        and state.hero_last_action == "check"
        and limits.can_raise
    ):
        fraction = policy.checkraise_fraction
        increment = fraction * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        increment = min(increment, limits.max_raise_increment or increment)
        explanation["sizing_fraction"] = fraction
        explanation["sizing_play"] = "CHECK_RAISE"
        return finish(
            Action.RAISE,
            call_amount + increment,
            f"Check-raise (candidata): pasó en esta calle en "
            f"posición temprana {position} trayendo las nuts "
            f"(equity ajustada {adjusted:.3f} >= "
            f"{policy.checkraise_min_equity:.2f}) y le apostaron: "
            f"resubida con incremento {fraction:.2f} del bote tras "
            f"igualar, en vez de solo pagar.",
        )

    return finish(
        Action.CALL,
        call_amount,
        f"Call: equity ajustada {adjusted:.3f} cubre el umbral de "
        f"continuación {continue_threshold:.3f} pero no el de raise "
        f"{raise_threshold:.3f}"
        + (
            f" (con el estrés de cuarteo la equity de continuación "
            f"es {db_stressed_continue_equity:.3f})"
            if db_stressed_continue_equity is not None
            else ""
        )
        + (
            f" (con el estrés del board fuerte la equity de "
            f"continuación es {db_strong_stressed_continue_equity:.3f})"
            if db_strong_stressed_continue_equity is not None
            else ""
        )
        + (
            f" (con la protección del socio — fracción bloqueada "
            f"{db_protection_fraction:.2f} de las vías de "
            f"empate/derrota del board {db_protection_board} — la "
            f"equity de continuación es "
            f"{db_protected_continue_equity:.3f})"
            if db_protected_continue_equity is not None
            else ""
        )
        + ("" if limits.can_raise else " (además no hay subida legal posible)"),
    )
