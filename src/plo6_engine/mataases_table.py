"""Banco de pruebas de Mata Ases: manos completas en una sola máquina.

Simulación local, sin red y sin gráficos: una mesa de 6 asientos juega
manos completas de Mata Ases con un dealer interno, para MEDIR cómo se
comporta el juego: cuántos showdowns terminan sin mano calificada (el
bote se acumula a la siguiente mano), cuánto crece un bote acumulado
antes de entregarse y cómo le va a un asiento que decide con una
política «cerebro» contra rivales de política simple.

Reglas implementadas (fuente rectora: https://mata-ases.com/, tal
como las fijó ``mataases.py``):

- Ante fijo por mano y por jugador.
- Reparto inicial: 1 carta boca arriba y 1 boca abajo por jugador;
  3 ayudas boca abajo al centro.
- Ronda de apuestas; 3ª carta propia (cada quien elige arriba o
  abajo, máximo una oculta: si la nueva va abajo, la oculta anterior
  se voltea y pasa a ser visible); se revelan las ayudas; apuestas;
  4ª carta; apuestas; 5ª carta; apuestas; showdown.
- Showdown: gana la mejor mano SOLO entre las que califican (mínimo
  par de ases o mejor, definición operativa de ``mataases.py``).
  Empates entre calificados reparten. Si NADIE califica, el desenlace
  lo fija ``TableConfig.rollover_rule``:

  - ``"casa_voto"`` (defecto en corridas nuevas): la REGLA DE CASA
    dictada por el Ingeniero (2026-11-15). Se pregunta a los jugadores
    que QUEDARON en la mano (los no retirados) si quieren REPARTIR el
    bote entre ellos o CONTINUAR. Si TODOS aceptan, el bote se reparte
    entre ellos a partes iguales. Si UNO solo está en desacuerdo, se
    abre una mano de CONTINUACIÓN con el bote acumulado al centro, que
    juegan SOLO los que quedaron (confirmado por el Ingeniero: los
    retirados quedan fuera, «sería injusto que los demás se metan»),
    SIN recargas: cada quien juega con las fichas que trae y un
    all-in participa hasta donde su stack alcance. Si la continuación
    tampoco tiene calificado, la regla se repite (nuevo voto entre los
    que quedaron en ESA mano). El voto de cada asiento va por el hook
    ``wants_split`` de su política; si la política no lo define, se
    usa la heurística base :func:`base_wants_split`.
  - ``"reparto"``: la REGLA DE MEDICIÓN ordenada por el Ingeniero
    (2026-11-15 21:19) para nuestro programa y nuestros bancos: sin
    voto y sin mano de continuación, el bote se REPARTE de inmediato
    entre los que quedaron en la mano, con el tope por aportación de
    :func:`settle_split_capped` (cada quien cobra solo de las capas
    que su aportación cubre; una capa que ningún superviviente cubre
    queda como dinero muerto acumulado a la siguiente mano). La
    regla de casa con voto queda como la regla de sus mesas reales;
    esta es la regla con la que se mide en el banco.
  - ``"v1_cero"`` (comportamiento v1, para regresión): la mano paga 0
    a todos y el bote se ACUMULA íntegro a la mano siguiente normal
    (rollover real, con contador de manos que dura el bote).

- Mecánica de volteo tras ronda sin apuesta (opción
  ``TableConfig.check_round_flip``, default False): es la regla de
  las mesas del Ingeniero, CONFIRMADA por él el 2026-11-16 (la
  diferencia D1 de la anomalía A-105). Si en una ronda de apuestas
  NADIE hace una apuesta (todos pasan), todas las cartas que estaban
  ocultas se hacen visibles y se reparte una nueva carta oculta a
  cada jugador que sigue en la mano (la nueva llega cubierta, sin
  elección). Si alguien apuesta en la ronda, las ocultas se quedan
  ocultas. Pasar cuesta información. El default es False A
  PROPÓSITO: los bancos en curso miden con elección libre de
  visibilidad, y activar la mecánica a mitad de sus corridas
  contaminaría sus pareados; con False el comportamiento es bit a
  bit el histórico.

Flujo de información (el corazón del juego): las cartas boca arriba
de cada jugador son públicas. Cuando un asiento decide, las cartas
visibles de los demás se le pasan al estimador como ``known_dead``
(cartas fuera del mazo) a través de :func:`simulate_mataases` — la
misma aproximación v1 documentada en ``mataases.py``: se sabe QUÉ
cartas están muertas, no a qué rival pertenecen las que faltan.
Matiz del banco: el estimador reparte 5 cartas nuevas por rival, así
que en las calles finales (rivales con hasta 4 visibles cada uno) la
lista de muertas se recorta a lo que el mazo permite repartir — el
recorte es de 1-4 cartas y está implementado en
``_BrainFallbackPolicy._estimate``.

Simplificaciones de la v1 (declaradas, no escondidas)
----------------------------------------------------
- La liquidación de TODO showdown lleva TOPE POR APORTACIÓN
  (botes laterales estándar, :func:`settle_showdown_capped`): en la
  continuación por la regla dictada (A-101) y en las manos NORMALES
  por la orden de realismo del Ingeniero (2026-11-15 21:19, adenda
  de A-101). El mejor calificado cobra solo las capas que su
  aportación total respalda; una capa sin calificado elegible queda
  acumulada como dinero muerto. Lo que NO se capa es la victoria
  por abandono: si todos los demás se retiran, el último en pie se
  lleva el bote íntegro (los retirados ceden lo aportado, como en
  el póker real).
- Orden de acción fijo por calle, empezando en el primer asiento
  activo (rota con el número de mano). No se modela la apertura por
  carta baja/alta ni el «mejor juego a la vista abre» de las fuentes.
- Una subida all-in por debajo del incremento mínimo no «reabre» la
  acción de forma distinta: cualquier subida vuelve a pedir acción a
  los demás asientos activos (simplificación del motor de apuestas).
- Las manos de desempate de mata-ases.com NO se juegan: el desenlace
  «nadie califica» se modela con la regla configurable
  ``rollover_rule`` — por defecto la regla de casa con voto y mano de
  continuación restringida a los que quedaron (``"casa_voto"``); la
  acumulación simple del bote a la mano siguiente queda como opción
  ``"v1_cero"``.
- En la mano de continuación (regla de casa) los asientos que se
  retiraron NO participan ni pagan ante; un jugador que quedó con 0
  fichas participa como all-in por 0: recibe cartas, no apuesta y no
  posta ante (no tiene con qué), pero su aportación ARRASTRADA al
  bote acumulado sigue disputando el acumulado hasta donde cubre —
  no puede cobrar ni un centavo por encima de lo que su aportación
  total (arrastrada + la de la continuación) cubre (A-101). La
  continuación usa la mecánica normal de una mano (antes
  incluidos): lo único prohibido es añadir fichas — esta mesa nunca
  recarga entre manos, y mientras haya bote acumulado vivo ningún
  asiento puede sumar fichas a su stack salvo ganándolas en la mesa.
- El asiento «cerebro» NO usa todavía el cerebro real de Mata Ases
  (``mataases_brain.py``, de otra cuadrilla, no estaba disponible al
  construir este banco): usa la política interna de respaldo
  documentada abajo. El punto de enganche queda listo: basta pasar
  ``brain_policy=`` a :func:`run_batch` o asignar
  ``EXTERNAL_BRAIN_POLICY`` si el módulo externo aparece con una
  fábrica ``make_policy(config)`` compatible (ver
  :func:`_load_external_brain_policy`).

Política interna de respaldo del asiento cerebro
------------------------------------------------
Estima con :func:`simulate_mataases` (pocas simulaciones, con caché
por estado dentro de la calle) la equity y la probabilidad de
calificar de su mano contra los rivales activos, con las cartas
visibles ajenas como ``known_dead``. Regla (umbrales fijos):

- Sin apuesta enfrente: sube (apuesta del tamaño del bote, acotada)
  si equity ≥ 0.55 y P(calificar) ≥ 0.50; si no, pasa.
- Con apuesta enfrente: iguala si equity ≥ pot odds + 0.02 **y**
  P(calificar) ≥ 0.35 (el umbral fijo de calificación); sube si
  equity ≥ 0.65; si no se cumple, se retira.
- Carta nueva: la recibe boca abajo si es un as o si empata el rango
  de su carta oculta (esconde fuerza); en caso contrario, boca arriba.

Política simple de los demás asientos (línea base deliberadamente
ingenua): una puntuación heurística de su mano parcial (pares, ases,
cartas altas, cartas del mismo palo; con 5 cartas y ayudas reveladas
usa la mano real y si califica) define una probabilidad de continuar
que cae cuando la apuesta es grande frente a su stack; apuesta de vez
en cuando con manos fuertes y a veces sube con manos muy fuertes. La
elección de visibilidad es aleatoria (30% boca abajo). Detalle exacto
en :func:`_simple_strength` y :class:`_SimplePolicy`.

Invariante: la suma de stacks + bote en juego (incluido el acumulado)
es constante durante toda la tanda; se verifica tras cada calle y al
cierre de cada mano, y el reporte lo declara.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable, Sequence

from .cards import FULL_DECK, Card
from .mataases import best_hand_mataases, simulate_mataases
from .semillas import (
    OrdinalesDecision,
    mezclar_semilla,
    semilla_decision,
    semilla_desde_vista,
)

# ---------------------------------------------------------------------------
# Enganche con el cerebro real de Mata Ases (otra cuadrilla)
# ---------------------------------------------------------------------------


def _load_external_brain_policy(config: "TableConfig"):
    """Devuelve la política del ``mataases_brain`` externo, si existe.

    Contrato esperado del módulo externo: una fábrica
    ``make_policy(config)`` que devuelva un callable compatible con
    el protocolo interno (recibe :class:`SeatView`, devuelve
    :class:`Decision`). Si el módulo no existe o no cumple el
    contrato, devuelve ``None`` y el banco usa su política interna
    de respaldo. Nunca lanza: un cerebro externo roto no debe tumbar
    el banco de pruebas.
    """
    try:
        from . import mataases_brain as external  # type: ignore
    except Exception:
        return None
    factory = getattr(external, "make_policy", None)
    if not callable(factory):
        return None
    try:
        policy = factory(config)
    except Exception:
        return None
    return policy if callable(policy) else None


#: Política externa resuelta perezosamente en cada tanda (no al importar,
#: para que un módulo que aterrice después pueda engancharse).
EXTERNAL_BRAIN_POLICY = None


# ---------------------------------------------------------------------------
# Configuración, vista del asiento y decisiones
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableConfig:
    num_players: int = 6
    initial_stack: int = 1000
    ante: int = 10
    seed: int | None = 42
    brain_seat: int = 0
    brain_simulations: int = 20  # estimaciones Monte Carlo por estado
    brain_qualify_threshold: float = 0.35  # umbral fijo de P(calificar)
    brain_raise_equity: float = 0.65
    brain_open_equity: float = 0.55
    brain_continue_margin: float = 0.02  # sobre las pot odds
    # Desenlace «nadie califica»: "casa_voto" = regla de casa del
    # Ingeniero (voto de reparto o mano de continuación solo con los
    # que quedaron, sin recargas); "reparto" = regla de medición
    # ordenada el 2026-11-15 21:19 (reparto directo entre los que
    # quedaron, con tope por aportación, sin voto ni continuación);
    # "v1_cero" = comportamiento v1 (la mano paga 0 y el bote se
    # acumula a la mano siguiente normal).
    rollover_rule: str = "casa_voto"
    # Volteo tras ronda sin apuesta (regla de las mesas del
    # Ingeniero, CONFIRMADA por él el 2026-11-16; diferencia D1 de
    # la anomalía A-105): si en una ronda nadie apuesta, las cartas
    # cubiertas de los jugadores en mano se voltean a visibles y la
    # siguiente carta se reparte cubierta, sin elección. Default
    # False a propósito, para no contaminar los bancos en curso que
    # miden con elección libre; con False, identidad bit a bit.
    check_round_flip: bool = False


@dataclass(frozen=True)
class SeatView:
    """Lo que un asiento puede ver al decidir (información legal)."""

    seat: int
    street: int  # ronda de apuestas 0..3
    own_cards: tuple[Card, ...]  # propias actuales (2..5)
    own_up: tuple[Card, ...]  # propias visibles
    own_down: Card  # la única oculta
    community: tuple[Card, ...]  # () hasta que las ayudas se revelan
    known_dead: tuple[Card, ...]  # cartas visibles de los demás asientos
    num_active_opponents: int
    pot: int  # bote total en juego (acumulado + antes + apuestas)
    to_call: int
    current_bet: int  # nivel a igualar en esta calle
    committed_street: int  # lo ya puesto por este asiento en la calle
    stack: int
    min_raise_to: int  # mínimo total de calle para subir (o el all-in)
    ante: int
    # Identidad de medición A-186 (no información estratégica):
    # permite semillas puras sin historia del bloque.
    hand_no: int = 0
    decision_ordinal: int = 0


@dataclass(frozen=True)
class Decision:
    action: str  # "fold" | "check" | "call" | "raise"
    raise_to: int | None = None  # total a comprometer en la calle


#: Protocolo de política: vista -> decisión.
Policy = Callable[[SeatView], Decision]


@dataclass(frozen=True)
class SplitVoteView:
    """Lo que un asiento sabe al votar reparto vs. continuación.

    Es la información legal del momento del voto (regla de casa): su
    mano final ya está completa y las ayudas reveladas; las cartas
    boca arriba de los demás son públicas, como durante la mano.
    """

    seat: int
    own_cards: tuple[Card, ...]  # sus 5 cartas finales
    community: tuple[Card, ...]  # las 3 ayudas, ya reveladas
    known_dead: tuple[Card, ...]  # cartas visibles de los demás asientos
    survivors: tuple[int, ...]  # asientos que quedaron en la mano (votantes)
    pot: int  # bote en disputa: repartir ahora o seguir acumulado
    equal_share: int  # lo que recibiría este asiento si se reparte
    stack: int  # su stack tras la mano, sin contar el bote
    num_players: int
    ante: int
    hand_no: int = 0  # identidad de medición A-186


def _split_evenly(pot: int, seats: Sequence[int]) -> dict[int, int]:
    """Reparte ``pot`` a partes iguales entre ``seats`` (conservación
    exacta): el resto indivisible se entrega de a una ficha a los
    primeros asientos en orden de asiento — la misma convención
    determinista de :func:`settle_showdown`."""
    ordered = sorted(seats)
    share, remainder = divmod(pot, len(ordered))
    return {
        seat: share + (1 if i < remainder else 0)
        for i, seat in enumerate(ordered)
    }


def base_wants_split(
    view: SplitVoteView, *, simulations: int = 20, seed: int | None = None
) -> bool:
    """Heurística BASE del voto de reparto (no es una verdad estratégica).

    Se usa solo cuando la política del asiento no define el hook
    ``wants_split``. Regla: acepta repartir si su parte igualitaria es
    al menos el valor esperado de continuar, estimado de forma simple
    como ``equity de showdown × bote`` con la equity de
    :func:`simulate_mataases` (que ya vale 0 cuando nadie califica y
    reparte entre calificados empatados). No descuenta los antes ni
    las apuestas futuras de la continuación: es una estimación
    deliberadamente simple, documentada como heurística.
    """
    if view.pot <= 0:
        return True
    num_opps = max(1, len(view.survivors) - 1)
    own = list(view.own_cards)
    comm = list(view.community)
    # Mismo recorte de muertas que la política de respaldo: el
    # estimador reparte 5 cartas nuevas por rival desde el mazo.
    needed = (5 - len(own)) + num_opps * 5 + (3 - len(comm))
    budget = 52 - len(own) - len(comm) - needed
    dead = list(view.known_dead)[: max(0, budget)]
    est = simulate_mataases(
        own,
        comm,
        num_opponents=num_opps,
        simulations=simulations,
        seed=seed,
        known_dead=dead,
    )
    return view.equal_share >= est["equity"] * view.pot


def visible_known_dead(
    up_cards_by_seat: dict[int, Sequence[Card]], seat: int
) -> tuple[Card, ...]:
    """Cartas visibles de todos los asientos menos ``seat``.

    Es el flujo de información del juego: lo boca arriba es público
    (incluye cartas de asientos ya retirados: se vieron). Se devuelve
    ordenado para que las cachés y las semillas sean estables.
    """
    dead: list[Card] = []
    for other, ups in up_cards_by_seat.items():
        if other != seat:
            dead.extend(ups)
    return tuple(sorted(dead, key=lambda c: (c.rank, c.suit)))


# ---------------------------------------------------------------------------
# Liquidación del showdown (función pura, probada directamente)
# ---------------------------------------------------------------------------


def settle_showdown(
    own_hands: dict[int, Sequence[Card]],
    community: Sequence[Card],
    pot: int,
) -> tuple[dict[int, int], bool]:
    """Reparte ``pot`` entre los calificados con la mejor mano.

    Devuelve ``(pagos, rollover)``. Si ningún jugador califica,
    ``pagos`` es vacío y ``rollover`` es True: el bote no se entrega
    y se acumula a la mano siguiente. Los empates reparten a partes
    iguales; el resto de la división entera se reparte de a una ficha
    a los primeros ganadores (conservación exacta del bote).
    """
    if pot < 0:
        raise ValueError(f"el bote no puede ser negativo: {pot}")
    if not own_hands:
        return {}, pot > 0
    bests = {
        seat: best_hand_mataases(list(cards), list(community))
        for seat, cards in own_hands.items()
    }
    qualified = {s: b for s, b in bests.items() if b.qualifying}
    if not qualified:
        return {}, True
    best_score = min(b.score for b in qualified.values())
    winners = sorted(s for s, b in qualified.items() if b.score == best_score)
    share, remainder = divmod(pot, len(winners))
    payouts = {
        seat: share + (1 if i < remainder else 0)
        for i, seat in enumerate(winners)
    }
    return payouts, False


def settle_showdown_capped(
    own_hands: dict[int, Sequence[Card]],
    community: Sequence[Card],
    contributions: dict[int, int],
    dead_money: int = 0,
) -> tuple[dict[int, int], bool, int]:
    """Liquidación con TOPE POR APORTACIÓN (botes laterales estándar).

    Es la liquidación de la MANO DE CONTINUACIÓN de la regla de casa
    (A-101): cada superviviente cobra solo de las capas del bote que
    su aportación total respalda — la que ya traía aportada al bote
    acumulado más la aportada en la continuación —, como dictó el
    Ingeniero: el all-in «llega hasta donde su stack alcance».

    ``contributions`` trae la aportación total de TODOS los
    participantes de la continuación (también la de los que se
    retiraron a mitad de la mano: su dinero respalda capas pero no
    pueden ganarlas). ``dead_money`` es la parte del bote acumulado
    puesta por jugadores que ya no están en la continuación
    (retirados de las manos que formaron el acumulado): respalda las
    capas desde abajo, como un aportante más que no puede ganar.

    Devuelve ``(pagos, rollover, no_entregado)``. Si ningún jugador
    califica, ``pagos`` es vacío, ``rollover`` es True y
    ``no_entregado`` es 0 (manda el camino de voto/acumulación de la
    mesa). Si hay calificados, cada capa la gana la mejor mano
    calificada entre los que la respaldan (empates: reparto con el
    resto determinista de :func:`settle_showdown`); una capa sin
    calificado elegible NO se entrega: su importe va en
    ``no_entregado`` y la mesa lo deja acumulado. Conservación
    exacta: pagos + no_entregado = suma de aportaciones + dinero
    muerto.
    """
    if dead_money < 0:
        raise ValueError(f"el dinero muerto no puede ser negativo: {dead_money}")
    if any(c < 0 for c in contributions.values()):
        raise ValueError("las aportaciones no pueden ser negativas")
    if not own_hands:
        return {}, True, 0
    bests = {
        seat: best_hand_mataases(list(cards), list(community))
        for seat, cards in own_hands.items()
    }
    qualified = {s: b for s, b in bests.items() if b.qualifying}
    if not qualified:
        return {}, True, 0
    levels = sorted(
        {c for c in contributions.values() if c > 0}
        | ({dead_money} if dead_money > 0 else set())
    )
    payouts: dict[int, int] = {}
    unawarded = 0
    prev = 0
    for level in levels:
        thickness = level - prev
        prev = level
        backers = sum(1 for c in contributions.values() if c >= level)
        if dead_money >= level:
            backers += 1
        amount = thickness * backers
        eligible = [
            s for s in qualified if contributions.get(s, 0) >= level
        ]
        if not eligible:
            unawarded += amount
            continue
        best_score = min(qualified[s].score for s in eligible)
        winners = sorted(
            s for s in eligible if qualified[s].score == best_score
        )
        share, remainder = divmod(amount, len(winners))
        for i, seat in enumerate(winners):
            payouts[seat] = payouts.get(seat, 0) + share + (
                1 if i < remainder else 0
            )
    total = sum(contributions.values()) + dead_money
    if sum(payouts.values()) + unawarded != total:
        raise AssertionError(
            "conservación rota en settle_showdown_capped: "
            f"pagos({sum(payouts.values())}) + no_entregado({unawarded}) "
            f"!= bote({total})"
        )
    return payouts, False, unawarded


def settle_split_capped(
    contributions: dict[int, int],
    survivors: Sequence[int],
    dead_money: int = 0,
) -> tuple[dict[int, int], int]:
    """Reparto directo del bote entre los supervivientes, con TOPE
    POR APORTACIÓN (regla de medición ``"reparto"``).

    Es el desenlace «nadie califica» que el Ingeniero ordenó para
    nuestro programa y nuestros bancos (2026-11-15 21:19): sin voto
    y sin mano de continuación, el bote se reparte DE INMEDIATO
    entre los que quedaron en la mano, por capas como en
    :func:`settle_showdown_capped`: cada capa se reparte a partes
    iguales SOLO entre los supervivientes cuya aportación total la
    cubre (resto indivisible determinista: de a una ficha a los
    primeros asientos en orden de asiento, la convención de
    :func:`settle_showdown`). Una capa que ningún superviviente
    cubre NO se entrega: su importe va en ``no_entregado`` y la
    mesa lo deja acumulado como dinero muerto para la siguiente
    mano.

    ``contributions`` trae la aportación total de TODOS los
    participantes de la mano (también la de los que se retiraron:
    su dinero respalda las capas pero no pueden ganarlas).
    ``dead_money`` es el dinero muerto del acumulado previo (lo
    puesto por jugadores ya fuera): respalda las capas desde
    abajo, como un aportante más que no puede ganar.

    Devuelve ``(pagos, no_entregado)``. Conservación exacta:
    pagos + no_entregado = suma de aportaciones + dinero muerto.
    """
    if dead_money < 0:
        raise ValueError(f"el dinero muerto no puede ser negativo: {dead_money}")
    if any(c < 0 for c in contributions.values()):
        raise ValueError("las aportaciones no pueden ser negativas")
    eligible_seats = sorted(set(survivors))
    total = sum(contributions.values()) + dead_money
    if not eligible_seats:
        return {}, total
    levels = sorted(
        {c for c in contributions.values() if c > 0}
        | ({dead_money} if dead_money > 0 else set())
    )
    payouts: dict[int, int] = {}
    unawarded = 0
    prev = 0
    for level in levels:
        thickness = level - prev
        prev = level
        backers = sum(1 for c in contributions.values() if c >= level)
        if dead_money >= level:
            backers += 1
        amount = thickness * backers
        eligible = [
            s for s in eligible_seats if contributions.get(s, 0) >= level
        ]
        if not eligible:
            unawarded += amount
            continue
        share, remainder = divmod(amount, len(eligible))
        for i, seat in enumerate(eligible):
            payouts[seat] = payouts.get(seat, 0) + share + (
                1 if i < remainder else 0
            )
    if sum(payouts.values()) + unawarded != total:
        raise AssertionError(
            "conservación rota en settle_split_capped: "
            f"pagos({sum(payouts.values())}) + no_entregado({unawarded}) "
            f"!= bote({total})"
        )
    return payouts, unawarded


# ---------------------------------------------------------------------------
# Política interna de respaldo («cerebro» provisional)
# ---------------------------------------------------------------------------


class _BrainFallbackPolicy:
    """Estima equity y P(calificar) con Monte Carlo y aplica umbrales.

    Ver la descripción completa en el docstring del módulo. La caché
    es por (propias, comunitarias, muertas conocidas, rivales): dentro
    de una misma calle el estado de cartas no cambia entre decisiones,
    solo cambian el bote y la apuesta, que no afectan la estimación.
    """

    name = "interna_respaldo"

    def __init__(self, config: TableConfig, seed_base: int) -> None:
        self._config = config
        self._seed_base = seed_base
        self._cache: dict[tuple, dict] = {}

    def _estimate(self, view: SeatView) -> dict:
        own = list(view.own_cards)
        comm = list(view.community)
        num_opps = max(1, view.num_active_opponents)
        # El estimador reparte 5 cartas nuevas por rival desde el mazo
        # remanente: si las cartas visibles (known_dead) son tantas que
        # el mazo no alcanza, se recorta la lista de muertas al
        # presupuesto que el mazo permite (pasa en las calles finales,
        # cuando los rivales muestran hasta 4 cartas cada uno; el
        # recorte es de 1-4 cartas y queda documentado en el módulo).
        needed = (5 - len(own)) + num_opps * 5 + (3 - len(comm))
        budget = 52 - len(own) - len(comm) - needed
        dead = list(view.known_dead)[: max(0, budget)]
        key = (view.own_cards, view.community, tuple(dead), num_opps)
        est = self._cache.get(key)
        if est is None:
            est = simulate_mataases(
                own,
                comm,
                num_opponents=num_opps,
                simulations=self._config.brain_simulations,
                # La semilla sale de la clave de caché: ni la
                # historia ni si el estado ya estaba cacheado
                # pueden cambiar la estimación (A-186).
                seed=mezclar_semilla(
                    self._seed_base, key, self._config.brain_simulations,
                    dominio="mataases-respaldo-estimacion"),
                known_dead=dead,
            )
            self._cache[key] = est
        return est

    def __call__(self, view: SeatView) -> Decision:
        cfg = self._config
        if view.num_active_opponents == 0:
            return Decision("check" if view.to_call == 0 else "call")
        est = self._estimate(view)
        equity = est["equity"]
        p_qualify = est["prob_qualify_hero"]
        max_to = view.committed_street + view.stack

        if view.to_call == 0:
            if equity >= cfg.brain_open_equity and p_qualify >= 0.50:
                target = min(max_to, max(view.min_raise_to, view.pot))
                if target > view.current_bet:
                    return Decision("raise", target)
            return Decision("check")

        pot_odds = view.to_call / (view.pot + view.to_call)
        continues = (
            equity >= pot_odds + cfg.brain_continue_margin
            and p_qualify >= cfg.brain_qualify_threshold
        )
        if not continues:
            return Decision("fold")
        if equity >= cfg.brain_raise_equity:
            target = min(
                max_to,
                max(view.min_raise_to, view.current_bet + view.pot + view.to_call),
            )
            if target > view.current_bet:
                return Decision("raise", target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        """Esconde la carta nueva si es un as o empata su oculta."""
        return new_card.rank == 14 or new_card.rank == view.own_down.rank


# ---------------------------------------------------------------------------
# Política simple (línea base ingenua)
# ---------------------------------------------------------------------------


def _simple_strength(view: SeatView) -> float:
    """Puntuación heurística en [0, 1] de la mano parcial del asiento.

    Con 5 cartas propias y las ayudas reveladas usa la mano real:
    calificada vale ≥ 0.78 según su categoría; no calificada con par
    alto queda en la zona media. Con menos cartas: pares (más el par
    de ases), ases sueltos, cartas altas y palos repetidos suman.
    """
    own = view.own_cards
    if len(own) == 5 and len(view.community) == 3:
        best = best_hand_mataases(list(own), list(view.community))
        if best.qualifying:
            # rank_class 1 (escalera de color) .. 8 (par): mejor clase, más fuerza
            return min(0.98, 0.80 + (8 - best.rank_class) * 0.025)
        if best.rank_class == 8:  # par que no califica (no es de ases)
            return 0.45
        return 0.18

    ranks = [c.rank for c in own]
    counts = Counter(ranks)
    score = 0.15
    pairs = [r for r, n in counts.items() if n == 2]
    trips = [r for r, n in counts.items() if n >= 3]
    if trips:
        score = max(score, 0.88)
    if pairs:
        top_pair = max(pairs)
        score = max(score, 0.45 + (top_pair - 2) * 0.03)
        if top_pair == 14:
            score = max(score, 0.90)
        if len(pairs) >= 2:
            score = max(score, 0.80)
    aces = counts.get(14, 0)
    if aces and not pairs:
        score += 0.10 * aces
    if max(ranks) >= 12:
        score += 0.02
    suits = Counter(c.suit for c in own)
    if max(suits.values()) >= 3:
        score += 0.03
    return max(0.02, min(0.95, score))


class _SimplePolicy:
    """Continúa con probabilidad según su fuerza; a veces apuesta/sube."""

    name = "simple"

    def __init__(self, seed_base: int) -> None:
        self._seed_base = seed_base

    def __call__(self, view: SeatView) -> Decision:
        rng = random.Random(semilla_desde_vista(
            self._seed_base, view, dominio="mataases-simple"))
        strength = _simple_strength(view)
        max_to = view.committed_street + view.stack

        if view.to_call == 0:
            if rng.random() < strength * 0.35:
                target = min(
                    max_to, max(view.min_raise_to, max(view.ante, view.pot // 3))
                )
                if target > view.current_bet:
                    return Decision("raise", target)
            return Decision("check")

        pressure = view.to_call / max(1, view.stack + view.to_call)
        p_continue = strength * max(0.10, 1.0 - pressure)
        if rng.random() >= p_continue:
            return Decision("fold")
        if strength >= 0.85 and rng.random() < 0.35:
            target = min(
                max_to,
                max(view.min_raise_to, view.current_bet + max(view.ante, view.pot // 2)),
            )
            if target > view.current_bet:
                return Decision("raise", target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        rng = random.Random(semilla_decision(
            self._seed_base, view.hand_no, view.street, view.seat,
            len(view.own_cards), dominio="mataases-simple-visibilidad"))
        return rng.random() < 0.30


# ---------------------------------------------------------------------------
# La mesa
# ---------------------------------------------------------------------------


@dataclass
class _SeatState:
    stack: int
    up: list[Card] = field(default_factory=list)
    down: Card | None = None
    in_hand: bool = False
    # Lo que el asiento postó de ante en esta mano (solo lectura
    # para las fotos de la mesa; ninguna decisión lo usa).
    ante_paid: int = 0

    @property
    def own_cards(self) -> tuple[Card, ...]:
        cards = list(self.up)
        if self.down is not None:
            cards.append(self.down)
        return tuple(cards)


class MataasesTable:
    """Mesa de Mata Ases que juega manos completas y acumula métricas."""

    def __init__(
        self,
        config: TableConfig | None = None,
        brain_policy: Policy | None = None,
        seat_policies: Sequence[Policy | None] | None = None,
    ) -> None:
        self.config = config or TableConfig()
        cfg = self.config
        if not 2 <= cfg.num_players <= 9:
            raise ValueError(f"num_players debe estar entre 2 y 9: {cfg.num_players}")
        if not 0 <= cfg.brain_seat < cfg.num_players:
            raise ValueError(f"brain_seat fuera de rango: {cfg.brain_seat}")
        if cfg.rollover_rule not in ("casa_voto", "reparto", "v1_cero"):
            raise ValueError(
                f"rollover_rule desconocida: {cfg.rollover_rule!r} "
                "(esperado 'casa_voto', 'reparto' o 'v1_cero')"
            )
        if seat_policies is not None and len(seat_policies) != cfg.num_players:
            raise ValueError(
                f"seat_policies debe tener {cfg.num_players} entradas "
                f"(una por asiento): llegaron {len(seat_policies)}"
            )
        # A-186: ya no hay un RNG de mesa compartido por mazo y
        # decisiones. Sin semilla declarada se sortea una base por
        # tanda; con semilla, cada mano/spot deriva la suya.
        self._seed_base = (
            cfg.seed if cfg.seed is not None
            else random.Random().randrange(2**31)
        )
        self._decision_ordinals = OrdinalesDecision()
        self.stacks: list[int] = [cfg.initial_stack] * cfg.num_players
        self.total_chips = cfg.initial_stack * cfg.num_players
        self.carryover = 0  # bote acumulado sin entregar
        self.pot = 0  # bote en juego en la mano actual (incluye carryover)

        if brain_policy is not None:
            self.brain_policy = brain_policy
            self.brain_policy_name = getattr(brain_policy, "name", "externa")
        elif callable(EXTERNAL_BRAIN_POLICY):
            self.brain_policy = EXTERNAL_BRAIN_POLICY
            self.brain_policy_name = getattr(
                EXTERNAL_BRAIN_POLICY, "name", "externa"
            )
        else:
            external = _load_external_brain_policy(cfg)
            if external is not None:
                self.brain_policy = external
                self.brain_policy_name = getattr(external, "name", "externa")
            else:
                self.brain_policy = _BrainFallbackPolicy(cfg, self._seed_base)
                self.brain_policy_name = _BrainFallbackPolicy.name
        self._simple = _SimplePolicy(self._seed_base)
        self._policies: list = [
            self.brain_policy if seat == cfg.brain_seat else self._simple
            for seat in range(cfg.num_players)
        ]
        if seat_policies is not None:
            # Política por asiento: una entrada None conserva la
            # política por defecto de ese asiento (cerebro en
            # brain_seat, simple en los demás).
            for seat, policy in enumerate(seat_policies):
                if policy is not None:
                    self._policies[seat] = policy
        self._policy_names: list[str] = [
            str(getattr(policy, "name", type(policy).__name__))
            for policy in self._policies
        ]
        # Mano de continuación pendiente (regla de casa): asientos que
        # quedaron en la mano sin ganador y votaron en contra de
        # repartir (o empataron el voto: basta UN desacuerdo).
        self._pending_continuation: tuple[int, ...] | None = None
        # Aportaciones arrastradas al bote acumulado (A-101): cuánto
        # del acumulado en pie puso cada superviviente (es su tope de
        # cobro en la continuación) y cuánto es dinero muerto puesto
        # por jugadores ya fuera de la mano (retirados de las manos
        # que formaron el acumulado). Invariante entre manos:
        # carryover == suma(_carryover_contrib) + _carryover_dead.
        self._carryover_contrib: dict[int, int] = {}
        self._carryover_dead: int = 0

        # Métricas
        self.hands_played = 0
        self.showdowns = 0
        self.rollovers = 0
        self.split_votes = 0
        self.split_votes_unanimous = 0
        self.pots_split_by_vote = 0
        self.pots_split_direct = 0
        self.continuation_hands = 0
        self.check_round_flips = 0
        self.pots_awarded = 0
        self.awarded_pot_sizes: list[int] = []
        self.award_hand_numbers: list[int] = []
        self.max_carryover = 0
        self.brain_showdowns = 0
        self.brain_qualified = 0
        self.brain_pots_won = 0
        self.finished_early = False
        self._hand_number = 0

    # -- invariante ------------------------------------------------------
    def _assert_conservation(
        self, where: str, stacks: Sequence[int] | None = None
    ) -> None:
        # Durante la mano los stacks vivos son los de los asientos de la
        # mano (``stacks``); fuera de mano, los de la mesa. self.pot ya
        # incluye el carryover trasladado; fuera de mano self.pot == 0
        # y el acumulado vive en self.carryover.
        current = list(stacks) if stacks is not None else self.stacks
        carry = self.carryover if self.pot == 0 else 0
        total = sum(current) + self.pot + carry
        if total != self.total_chips:
            raise AssertionError(
                f"conservación de fichas rota en {where}: "
                f"stacks({sum(current)}) + pot({self.pot}) + "
                f"carryover({carry}) = {total} != {self.total_chips}"
            )

    def conservation_ok(self) -> bool:
        return sum(self.stacks) + self.carryover == self.total_chips and self.pot == 0

    # -- vistas ----------------------------------------------------------
    def _view(
        self,
        seats: list[_SeatState],
        seat: int,
        street: int,
        community: tuple[Card, ...],
        current_bet: int,
        committed: dict[int, int],
        min_raise_to: int,
    ) -> SeatView:
        up_by_seat = {s: tuple(st.up) for s, st in enumerate(seats)}
        st = seats[seat]
        return SeatView(
            seat=seat,
            street=street,
            own_cards=st.own_cards,
            own_up=tuple(st.up),
            own_down=st.down,  # type: ignore[arg-type]
            community=community,
            known_dead=visible_known_dead(up_by_seat, seat),
            num_active_opponents=sum(
                1 for s, sst in enumerate(seats) if s != seat and sst.in_hand
            ),
            pot=self.pot,
            to_call=max(0, current_bet - committed.get(seat, 0)),
            current_bet=current_bet,
            committed_street=committed.get(seat, 0),
            stack=st.stack,
            min_raise_to=min_raise_to,
            ante=self.config.ante,
            hand_no=self._hand_number,
        )

    # -- motor de apuestas simplificado ---------------------------------
    def _betting_round(
        self,
        seats: list[_SeatState],
        street: int,
        community: tuple[Card, ...],
    ) -> bool:
        """Juega una ronda y devuelve True si hubo alguna apuesta.

        «Hubo apuesta» = alguna subida efectiva fijó un nivel mayor
        que cero (la apertura es una subida con nivel previo 0). Una
        ronda donde nadie apuesta — todos los que podían actuar
        pasaron, y los all-in no pueden actuar — devuelve False; es
        la señal que consume la mecánica de volteo
        (``check_round_flip``). Los antes no cuentan como apuesta:
        se pagan fuera de la ronda.
        """
        cfg = self.config
        in_hand = [s for s, st in enumerate(seats) if st.in_hand]
        if len(in_hand) < 2:
            return False
        committed: dict[int, int] = {s: 0 for s in in_hand}
        current_bet = 0
        min_raise_size = cfg.ante
        any_bet = False

        start = self._hand_number % cfg.num_players
        order = sorted(in_hand, key=lambda s: (s - start) % cfg.num_players)
        pending: list[int] = list(order)

        def alive() -> list[int]:
            return [s for s, st in enumerate(seats) if st.in_hand]

        while pending:
            seat = pending.pop(0)
            st = seats[seat]
            if not st.in_hand or st.stack == 0:
                continue
            if len(alive()) < 2:
                break
            min_raise_to = min(
                committed[seat] + st.stack, current_bet + min_raise_size
            )
            view = replace(
                self._view(
                    seats, seat, street, community, current_bet,
                    committed, min_raise_to,
                ),
                decision_ordinal=self._decision_ordinals.siguiente(
                    self._hand_number, street, seat),
            )
            decision = self._policies[seat](view)
            to_call = view.to_call

            if decision.action == "fold" and to_call > 0:
                st.in_hand = False
                continue
            if decision.action == "raise" and decision.raise_to is not None:
                target = decision.raise_to
                # saneamiento: la subida debe superar el nivel actual y
                # no puede exceder el all-in del asiento.
                target = max(target, current_bet + (1 if to_call == 0 else 0))
                target = min(target, committed[seat] + st.stack)
                if target > current_bet:
                    any_bet = True
                    pay = target - committed[seat]
                    raise_size = target - current_bet
                    st.stack -= pay
                    self.pot += pay
                    committed[seat] = target
                    if raise_size >= min_raise_size:
                        min_raise_size = raise_size
                    current_bet = target
                    # todos los demás activos con fichas deben responder
                    others = [
                        s
                        for s in alive()
                        if s != seat and seats[s].stack > 0
                        and committed.get(s, 0) < current_bet
                    ]
                    pending = sorted(
                        others, key=lambda s: (s - seat) % cfg.num_players
                    )
                    continue
                # si no supera el nivel, cae a igualar/pasar
                decision = Decision("call" if to_call > 0 else "check")
            if decision.action in ("call", "check"):
                if to_call > 0:
                    pay = min(to_call, st.stack)
                    st.stack -= pay
                    self.pot += pay
                    committed[seat] += pay
                # check con apuesta enfrente queda saneado a call arriba
                continue
            # acción desconocida o fold sin apuesta: pasa si puede
            continue
        return any_bet

    # -- mecánica del Ingeniero: volteo tras ronda sin apuesta --------
    def _apply_check_flip(
        self, seats: list[_SeatState], had_bet: bool
    ) -> bool:
        """Aplica el volteo de la ronda sin apuesta, si está activo.

        Regla del Ingeniero (confirmada el 2026-11-16; D1 de
        A-105), activa solo con ``TableConfig.check_round_flip``:
        si la ronda cerró SIN ninguna apuesta (``had_bet`` False —
        los antes no cuentan y la ronda se evalúa por las acciones
        de quienes podían actuar: un asiento all-in no apuesta pero
        tampoco pasa, así que una ronda donde solo quedan all-in y
        pases cuenta como sin apuesta), TODAS las cartas cubiertas
        de los jugadores que siguen en la mano se voltean a
        visibles — quedan como mostradas para todos los efectos:
        lectura, cartas muertas conocidas y estimadores — y el
        llamador reparte la siguiente carta CUBIERTA sin consultar
        la decisión de visibilidad de la política.

        Bordes declarados: los jugadores retirados NO participan
        (su cubierta nunca se revela); con un solo jugador en mano
        no hay volteo (la mano ya está decidida por retiradas y la
        victoria por abandono cobra sin mostrar, como siempre en
        esta mesa); tras la ÚLTIMA ronda no hay carta siguiente,
        pero el volteo igualmente revela las cubiertas de los
        supervivientes antes del showdown. Devuelve True si el
        volteo ocurrió (y el llamador debe repartir cubierta).
        """
        if had_bet or not self.config.check_round_flip:
            return False
        in_hand = [s for s, st in enumerate(seats) if st.in_hand]
        if len(in_hand) < 2:
            return False
        for i in in_hand:
            st = seats[i]
            if st.down is not None:
                st.up.append(st.down)
                st.down = None
        self.check_round_flips += 1
        return True

    # -- reparto de una carta nueva con elección de visibilidad ---------
    def _deal_new_card(
        self,
        seats: list[_SeatState],
        seat: int,
        card: Card,
        street: int,
        community: tuple[Card, ...],
    ) -> None:
        st = seats[seat]
        committed = {s: 0 for s in range(self.config.num_players)}
        view = self._view(seats, seat, street, community, 0, committed, 0)
        policy = self._policies[seat]
        chooser = getattr(policy, "choose_face_down", None)
        face_down = bool(chooser(view, card)) if callable(chooser) else False
        if face_down:
            # la oculta anterior se voltea: pasa a ser visible para todos
            if st.down is not None:
                st.up.append(st.down)
            st.down = card
        else:
            st.up.append(card)

    # -- regla de casa: voto de reparto o continuación -------------------
    def _resolve_no_qualifier(
        self,
        seats: list[_SeatState],
        survivors: Sequence[int],
        community: tuple[Card, ...],
        pot_at_stake: int,
        result: dict,
    ) -> None:
        """Aplica la regla de casa tras un showdown sin calificado.

        Pregunta a cada asiento que quedó en la mano (hook
        ``wants_split`` de su política; heurística base si no lo
        define). Unanimidad -> el bote se reparte entre los que
        quedaron. Un solo desacuerdo -> el bote queda acumulado y la
        próxima mano es de continuación, solo con esos asientos.
        Modifica los stacks de ``seats`` si hay reparto y deja el
        desenlace asentado en ``result``.
        """
        cfg = self.config
        self.split_votes += 1
        shares = _split_evenly(pot_at_stake, survivors)
        up_by_seat = {s: tuple(st.up) for s, st in enumerate(seats)}
        votes: dict[int, bool] = {}
        for seat in survivors:
            view = SplitVoteView(
                seat=seat,
                own_cards=seats[seat].own_cards,
                community=tuple(community),
                known_dead=visible_known_dead(up_by_seat, seat),
                survivors=tuple(sorted(survivors)),
                pot=pot_at_stake,
                equal_share=shares[seat],
                stack=seats[seat].stack,
                num_players=cfg.num_players,
                ante=cfg.ante,
                hand_no=self._hand_number,
            )
            hook = getattr(self._policies[seat], "wants_split", None)
            if callable(hook):
                votes[seat] = bool(hook(view))
            else:
                votes[seat] = base_wants_split(
                    view,
                    simulations=cfg.brain_simulations,
                    seed=semilla_decision(
                        self._seed_base, self._hand_number, "voto", seat, 0,
                        dominio="mataases-voto-base"),
                )
        result["split_vote"] = votes
        if all(votes.values()):
            self.split_votes_unanimous += 1
            self.pots_split_by_vote += 1
            for seat, amount in shares.items():
                seats[seat].stack += amount
            self._record_award(pot_at_stake)
            result["split_by_vote"] = shares
            result["rollover"] = False
        else:
            self.carryover = pot_at_stake
            self._pending_continuation = tuple(sorted(survivors))
            result["rollover"] = True

    # -- una mano completa ----------------------------------------------
    def play_hand(self) -> dict:
        cfg = self.config
        self._hand_number += 1
        self._decision_ordinals.nueva_mano()
        seats = [_SeatState(stack=self.stacks[i]) for i in range(cfg.num_players)]
        # Foto de entrada: la aportación de cada asiento en la mano
        # se mide como diferencia de stack (la mesa nunca añade
        # fichas a mitad de mano), y la aportación arrastrada del
        # acumulado es la que la mano anterior dejó asentada.
        start_stacks = list(self.stacks)
        incoming_dragged = dict(self._carryover_contrib)
        incoming_dead = self._carryover_dead
        # Mano de continuación (regla de casa): la juegan SOLO los
        # asientos que quedaron en la mano sin ganador — incluidos los
        # que quedaron en 0 fichas (all-in: participan hasta donde su
        # stack alcance, es decir, por el bote acumulado sin apostar).
        # Los retirados de la mano anterior quedan fuera y no pagan
        # ante. Sin recargas: los stacks son exactamente los del
        # cierre anterior; esta mesa nunca añade fichas entre manos.
        is_continuation = (
            self._pending_continuation is not None
            and len(self._pending_continuation) >= 2
        )
        if is_continuation:
            active_seats = list(self._pending_continuation)  # type: ignore[arg-type]
            self._pending_continuation = None
            self.continuation_hands += 1
        else:
            self._pending_continuation = None
            active_seats = [
                i for i in range(cfg.num_players) if seats[i].stack > 0
            ]
            if len(active_seats) < 2:
                self.finished_early = True
                return {"hand": self._hand_number, "skipped": True}

        # El acumulado entra al bote de esta mano.
        self.pot = self.carryover
        self.carryover = 0

        deck = list(FULL_DECK)
        random.Random(mezclar_semilla(
            self._seed_base, self._hand_number,
            dominio="mataases-mazo")).shuffle(deck)
        pos = 0

        def take() -> Card:
            nonlocal pos
            card = deck[pos]
            pos += 1
            return card

        # Antes: todo asiento con fichas paga y entra a la mano.
        for i in active_seats:
            pay = min(cfg.ante, seats[i].stack)
            seats[i].stack -= pay
            self.pot += pay
            seats[i].in_hand = True
            seats[i].ante_paid = pay

        # Reparto inicial: 1 boca arriba, luego 1 boca abajo (mata-ases.com).
        for i in active_seats:
            seats[i].up.append(take())
        for i in active_seats:
            seats[i].down = take()
        community_hidden = tuple(take() for _ in range(3))
        community: tuple[Card, ...] = ()

        self._assert_conservation("reparto", [st.stack for st in seats])

        # Calles con su posible volteo: si la mecánica del Ingeniero
        # está activa y la ronda cerró sin apuesta, las cubiertas se
        # voltean y la carta siguiente llega cubierta sin elección
        # (``flips`` registra las calles donde ocurrió, para el
        # registro de la mano; con la opción apagada queda vacío y
        # el flujo es idéntico al histórico).
        flips: list[int] = []

        # Calle 0: apuestas sin ayudas reveladas.
        had_bet = self._betting_round(seats, 0, community)
        self._assert_conservation("calle 0", [st.stack for st in seats])

        # 3ª carta (elección de visibilidad) y se revelan las ayudas.
        flip = self._apply_check_flip(seats, had_bet)
        if flip:
            flips.append(0)
        for i in list(active_seats):
            if seats[i].in_hand:
                if flip:
                    # La cubierta anterior ya se volteó en
                    # _apply_check_flip: la nueva llega cubierta.
                    seats[i].down = take()
                else:
                    self._deal_new_card(seats, i, take(), 1, community)
        community = community_hidden
        had_bet = self._betting_round(seats, 1, community)
        self._assert_conservation("calle 1", [st.stack for st in seats])

        # 4ª carta y apuestas.
        flip = self._apply_check_flip(seats, had_bet)
        if flip:
            flips.append(1)
        for i in list(active_seats):
            if seats[i].in_hand:
                if flip:
                    seats[i].down = take()
                else:
                    self._deal_new_card(seats, i, take(), 2, community)
        had_bet = self._betting_round(seats, 2, community)
        self._assert_conservation("calle 2", [st.stack for st in seats])

        # 5ª carta y apuestas.
        flip = self._apply_check_flip(seats, had_bet)
        if flip:
            flips.append(2)
        for i in list(active_seats):
            if seats[i].in_hand:
                if flip:
                    seats[i].down = take()
                else:
                    self._deal_new_card(seats, i, take(), 3, community)
        had_bet = self._betting_round(seats, 3, community)
        self._assert_conservation("calle 3", [st.stack for st in seats])

        # Tras la última ronda no hay carta siguiente: el volteo,
        # si aplica, solo revela las cubiertas de los supervivientes
        # antes del showdown.
        if self._apply_check_flip(seats, had_bet):
            flips.append(3)

        survivors = [i for i in active_seats if seats[i].in_hand]
        pot_at_stake = self.pot
        result: dict = {
            "hand": self._hand_number,
            "pot": pot_at_stake,
            "participants": list(active_seats),
            "continuation": is_continuation,
        }
        if flips:
            result["check_flips"] = flips

        if len(survivors) == 1:
            winner = survivors[0]
            seats[winner].stack += pot_at_stake
            self.pot = 0
            self._record_award(pot_at_stake)
            result["winner_by_fold"] = winner
            # El bote (con su acumulado) se entregó íntegro: ya no
            # queda aportación arrastrada en pie.
            self._carryover_contrib = {}
            self._carryover_dead = 0
        elif len(survivors) >= 2:
            self.showdowns += 1
            own_hands = {i: list(seats[i].own_cards) for i in survivors}
            # Aportación de cada asiento EN esta mano (antes +
            # apuestas de todas las calles), por diferencia de stack.
            hand_contrib = {
                i: start_stacks[i] - seats[i].stack
                for i in range(cfg.num_players)
            }
            # Liquidación SIEMPRE con tope por aportación: en la
            # continuación por la regla dictada (A-101: «llega hasta
            # donde su stack alcance») y en las manos normales por
            # la orden de realismo del Ingeniero (2026-11-15 21:19,
            # adenda de A-101). El mejor calificado cobra solo las
            # capas que su aportación total respalda (la arrastrada
            # del acumulado + la de esta mano); una capa sin
            # calificado elegible queda acumulada como dinero
            # muerto para la siguiente mano.
            total_contrib = {
                i: incoming_dragged.get(i, 0) + hand_contrib[i]
                for i in active_seats
            }
            payouts, rollover, unawarded = settle_showdown_capped(
                own_hands, list(community), total_contrib, incoming_dead
            )
            brain = cfg.brain_seat
            if brain in survivors:
                self.brain_showdowns += 1
                if best_hand_mataases(own_hands[brain], list(community)).qualifying:
                    self.brain_qualified += 1
            if rollover:
                self.rollovers += 1
                if cfg.rollover_rule == "casa_voto":
                    self._resolve_no_qualifier(
                        seats, survivors, community, pot_at_stake, result
                    )
                    if result.get("rollover"):
                        # El bote sigue acumulado: la aportación
                        # arrastrada de cada superviviente pasa a ser
                        # la que ya traía más la de esta mano; el
                        # resto del bote es dinero muerto (lo pusieron
                        # los que se retiraron en estas manos).
                        base = incoming_dragged if is_continuation else {}
                        self._carryover_contrib = {
                            s: base.get(s, 0) + hand_contrib[s]
                            for s in survivors
                        }
                        self._carryover_dead = pot_at_stake - sum(
                            self._carryover_contrib.values()
                        )
                    else:
                        # Reparto por voto: el acumulado se consumió.
                        self._carryover_contrib = {}
                        self._carryover_dead = 0
                elif cfg.rollover_rule == "reparto":
                    # REPARTO DIRECTO (regla de medición, orden del
                    # Ingeniero 2026-11-15 21:19): sin voto y sin
                    # continuación, el bote se reparte de inmediato
                    # entre los que quedaron en la mano, por capas
                    # según la aportación total de cada uno. Una
                    # capa que ningún superviviente cubre queda
                    # como dinero muerto acumulado a la siguiente
                    # mano (que es normal: no hay continuación).
                    split_payouts, split_unawarded = settle_split_capped(
                        total_contrib, survivors, incoming_dead
                    )
                    for seat_idx, amount in split_payouts.items():
                        seats[seat_idx].stack += amount
                    self.pots_split_direct += 1
                    self._record_award(sum(split_payouts.values()))
                    result["split_direct"] = split_payouts
                    result["rollover"] = False
                    if split_unawarded:
                        result["unawarded_carryover"] = split_unawarded
                        self.carryover = split_unawarded
                        self._carryover_contrib = {}
                        self._carryover_dead = split_unawarded
                    else:
                        self._carryover_contrib = {}
                        self._carryover_dead = 0
                else:  # "v1_cero": la mano paga 0 y el bote se acumula
                    self.carryover = pot_at_stake
                    self._carryover_contrib = {}
                    self._carryover_dead = pot_at_stake
                    result["rollover"] = True
            else:
                for seat_idx, amount in payouts.items():
                    seats[seat_idx].stack += amount
                if brain in payouts:
                    self.brain_pots_won += 1
                self._record_award(sum(payouts.values()))
                result["payouts"] = payouts
                if is_continuation or unawarded:
                    result["unawarded_carryover"] = unawarded
                if unawarded:
                    # Capas sin calificado elegible (A-101): quedan
                    # acumuladas como dinero muerto para la siguiente
                    # mano, que ya es normal (la continuación se
                    # resolvió con calificado en las capas cubiertas).
                    self.carryover = unawarded
                    self._carryover_contrib = {}
                    self._carryover_dead = unawarded
                else:
                    self._carryover_contrib = {}
                    self._carryover_dead = 0
            self.pot = 0
        else:  # todos se retiraron (no debería ocurrir): el bote se acumula
            self.carryover = pot_at_stake
            self._carryover_contrib = {}
            self._carryover_dead = pot_at_stake
            self.pot = 0
            result["rollover"] = True

        self.stacks = [seats[i].stack for i in range(cfg.num_players)]
        self.max_carryover = max(self.max_carryover, self.carryover)
        self.hands_played += 1
        self._assert_conservation("cierre de mano")
        return result

    def _record_award(self, pot_size: int) -> None:
        self.pots_awarded += 1
        self.awarded_pot_sizes.append(pot_size)
        self.award_hand_numbers.append(self._hand_number)

    # -- tanda completa ---------------------------------------------------
    def run(self, num_hands: int) -> dict:
        started = time.perf_counter()
        for _ in range(num_hands):
            if self.finished_early:
                break
            self.play_hand()
        runtime = time.perf_counter() - started
        return self.report(runtime)

    def report(self, runtime_seconds: float) -> dict:
        cfg = self.config
        awarded = self.awarded_pot_sizes
        chains: list[int] = []
        prev = 0
        for hand_no in self.award_hand_numbers:
            chains.append(hand_no - prev)
            prev = hand_no
        return {
            "game": "mata_ases",
            "hands_requested": None,
            "hands_played": self.hands_played,
            "finished_early": self.finished_early,
            "seed": cfg.seed,
            "num_players": cfg.num_players,
            "ante": cfg.ante,
            "initial_stack": cfg.initial_stack,
            "brain_seat": cfg.brain_seat,
            "brain_policy": self.brain_policy_name,
            "brain_simulations": cfg.brain_simulations,
            "showdowns": self.showdowns,
            "rollovers_no_qualifier": self.rollovers,
            "pct_showdown_rollover": (
                self.rollovers / self.showdowns if self.showdowns else 0.0
            ),
            "rollover_rule": cfg.rollover_rule,
            "split_votes": self.split_votes,
            "split_votes_unanimous": self.split_votes_unanimous,
            "pots_split_by_vote": self.pots_split_by_vote,
            "pots_split_direct": self.pots_split_direct,
            "continuation_hands": self.continuation_hands,
            "check_round_flips": self.check_round_flips,
            "pots_awarded": self.pots_awarded,
            "mean_awarded_pot": (sum(awarded) / len(awarded)) if awarded else 0.0,
            "max_awarded_pot": max(awarded) if awarded else 0,
            "avg_hands_per_awarded_pot": (
                sum(chains) / len(chains) if chains else 0.0
            ),
            "max_carryover": self.max_carryover,
            "final_carryover_unawarded": self.carryover,
            "brain_seat_showdowns": self.brain_showdowns,
            "brain_seat_qualified": self.brain_qualified,
            "brain_seat_pots_won": self.brain_pots_won,
            "seat_results": [
                {
                    "seat": i,
                    "policy": self._policy_names[i],
                    "initial_stack": cfg.initial_stack,
                    "final_stack": self.stacks[i],
                    "net": self.stacks[i] - cfg.initial_stack,
                }
                for i in range(cfg.num_players)
            ],
            "brain_seat_net": self.stacks[cfg.brain_seat] - cfg.initial_stack,
            "total_net_all_seats": sum(
                s - cfg.initial_stack for s in self.stacks
            ),
            "chip_conservation_ok": self.conservation_ok(),
            "runtime_seconds": round(runtime_seconds, 3),
        }


def run_batch(
    num_hands: int = 300,
    config: TableConfig | None = None,
    brain_policy: Policy | None = None,
    seat_policies: Sequence[Policy | None] | None = None,
) -> dict:
    """Corre una tanda y devuelve el reporte (dict listo para JSON).

    ``seat_policies`` permite fijar una política por asiento (una
    entrada por asiento; ``None`` conserva la política por defecto de
    ese asiento). ``brain_policy`` sigue siendo el atajo histórico
    para el asiento ``config.brain_seat``.
    """
    table = MataasesTable(
        config=config, brain_policy=brain_policy, seat_policies=seat_policies
    )
    report = table.run(num_hands)
    report["hands_requested"] = num_hands
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Banco de pruebas de Mata Ases (manos completas, local)"
    )
    parser.add_argument("--hands", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--players", type=int, default=6)
    parser.add_argument("--ante", type=int, default=10)
    parser.add_argument("--stack", type=int, default=1000)
    parser.add_argument(
        "--brain-sims",
        type=int,
        default=20,
        help="simulaciones Monte Carlo por estimación del asiento cerebro",
    )
    parser.add_argument(
        "--rollover-rule",
        default="casa_voto",
        choices=("casa_voto", "reparto", "v1_cero"),
        help="desenlace si nadie califica (defecto: casa_voto; "
        "reparto = regla de medición de los bancos)",
    )
    parser.add_argument("--out", default=None, help="ruta del JSON de reporte")
    args = parser.parse_args(argv)

    config = TableConfig(
        num_players=args.players,
        initial_stack=args.stack,
        ante=args.ante,
        seed=args.seed,
        brain_simulations=args.brain_sims,
        rollover_rule=args.rollover_rule,
    )
    report = run_batch(num_hands=args.hands, config=config)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
