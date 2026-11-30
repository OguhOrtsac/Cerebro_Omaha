"""Módulo de FAROL del cerebro de Mata Ases (v2, conmutable).

El cerebro héroe (v1 y v2) nunca faroleaba: apostaba solo por
valor con sus umbrales. Este módulo es la capa que la orden del
Ingeniero pidió medir («si se puede bluffear, bluffear»,
2026-11-15): una capa CONMUTABLE sobre la decisión del núcleo —
con el flag ``bluff_enabled`` de :class:`MataasesPolicyV2` apagado
(defecto), :func:`decide_mataases_v2` ni siquiera entra aquí y la
decisión es bit a bit la de la v2; con el flag encendido, esta capa
puede convertir en subida algunas decisiones concretas del núcleo.
Si la capa no firma en banco pareado, el flag queda apagado y esto
queda como candidata medida y rechazada, no como comportamiento.

La particularidad del farol en Mata Ases: para COBRAR hay que
CALIFICAR (mínimo par de ases o mejor). Un farol no busca ganar el
showdown — con mano muerta su equity de showdown es 0 por
definición —: busca que TODOS se retiren. Y su credibilidad no es
abstracta: depende de las cartas que el héroe muestra y de si los
ases que representarían su calificación están vivos o muertos a la
vista. Por eso las dos piezas son conservadoras y van capadas:

- SEMI-FAROL: convertir en subida una decisión de igualar/pasar
  del núcleo cuando el héroe trae un proyecto FUERTE de
  calificación (probabilidad de calificar alta: el par de ases con
  salidas a trío/full, el proyecto que se cierra con cartas propias
  + una ayuda) y la equity de proyecto MÁS la fold equity estimada
  cruza la barra de subida por valor del núcleo. No es un farol
  desnudo: si le pagan, el héroe aún califica una fracción alta de
  las veces.
- FAROL PURO ACOTADO: apostar con mano que no califica ni va a
  calificar (calle final con mano muerta, o penúltima con
  calificación ya casi imposible), SOLO como agresor (sin apuesta
  enfrente: la regla dura de mano muerta ante apuesta sigue
  intacta — jamás se farolea pagando ni re-subiendo con mano
  muerta), contra pocos rivales, con las cartas mostradas ajenas
  haciendo improbable que hayan calificado, con un tamaño que
  representa fuerza y con el héroe mostrando material compatible
  con una calificación (un as o un par entre sus cartas).

Topes de rivales (declarados, no negociables dentro del módulo):
el farol multiway en esta variante muere — cada rival adicional
multiplica la probabilidad de que ALGUIEN haya calificado y pague
— así que el semi-farol exige ≤ ``bluff_semi_max_opponents`` (3) y
el puro ≤ ``bluff_pure_max_opponents`` (2).

Fold equity — modelo simple y declarado, sin precisión inventada.
Hay dos estimadores, según la calle, porque la pregunta cambia:

- SEMI-FAROL (calles con cartas por venir): ``q`` = probabilidad
  estimada de que UN rival cualquiera termine calificado, medida
  por Monte Carlo directo sobre el mazo restante (fuera las
  propias, las ayudas y las conocidas muertas): se reparten 5
  cartas por rival y se cuenta cuántos califican con las ayudas
  (las de verdad si ya se revelaron; repartidas si aún no). Es la
  misma aproximación v1 del proyecto (rivales al azar, conocidas
  como muertas agregadas sin dueño).
  ``p_fold_one = (1 - q) * cumplimiento`` y ``p_fold_all =
  p_fold_one ** num_opponents`` (independencia declarada): un rival
  que no va a calificar abandona ante una apuesta grande con
  probabilidad ``bluff_fold_compliance`` (0.85, declarado); un
  rival que SÍ califica se modela como que nunca abandona
  (conservador: en la mesa real algunos calificados débiles sí se
  retiran ante tamaño grande, y algunos no calificados pagan por
  curiosidad — el modelo no pretende capturar eso).
- FAROL PURO (calle final o penúltima, con las ayudas a la vista):
  la base es la ``prob_pot_rollover`` del propio simulador del
  núcleo — con el héroe muerto en la calle final, esa probabilidad
  ES «ningún rival califica» dentro del mismo modelo que el
  cerebro usa para sus decisiones por valor; en la penúltima es
  una cota inferior (incluye la no-calificación del propio héroe).
  Un rival sin calificación no puede cobrar nada al showdown, así
  que ante una apuesta que representa fuerza abandona con el mismo
  cumplimiento declarado: ``p_fold_all = rollover *
  cumplimiento ** num_opponents``. La ``q`` por rival que se
  reporta es la implícita bajo independencia:
  ``1 - rollover ** (1 / num_opponents)``.
- El sesgo conocido del modelo agregado — un as MOSTRADO por un
  rival cuenta como carta muerta neutral cuando en la mesa real
  ese rival es el más peligroso — se guarda con un VETO duro en el
  farol puro: con 2 o más ases entre las visibles ajenas no se
  farolea, porque algún rival puede estar mostrando la
  calificación misma (dos ases a la vista ya son par de ases si
  son suyos).

La tirada de frecuencia es determinista por (semilla, estado): un
``random.Random`` sembrado con la huella del estado, para que la
decisión siga siendo reproducible número a número como el resto
del cerebro.

Todo es cálculo local sobre datos: no se conecta a ninguna sala.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Sequence

from .brain import Action, Decision
from .cards import FULL_DECK, Card, CardLike, as_cards
from .mataases import best_hand_mataases

#: Tasa base de calificación de una mano al azar (medida en
#: docs/mataases_estrategia.md: ~41.4 %). Solo se usa como respaldo
#: declarado si el mazo restante no alcanza para el Monte Carlo.
BASE_QUALIFY_RATE = 0.414


def estimate_opponent_qualify_prob(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike],
    known_dead: Sequence[CardLike],
    num_opponents: int,
    *,
    simulations: int = 200,
    seed: int | None = 0,
) -> float:
    """P(un rival al azar termine calificado) por Monte Carlo.

    Reparte manos de 5 cartas a ``num_opponents`` rivales desde el
    mazo restante (fuera propias, ayudas y conocidas muertas) y
    cuenta la fracción de manos rivales que califican (mínimo par
    de ases o mejor) con las ayudas — las conocidas si ya se
    revelaron, o 3 repartidas del mazo si aún no. Aproximación v1
    declarada en el docstring del módulo.
    """
    own = as_cards(tuple(own_cards))
    comm = as_cards(tuple(community))
    dead = as_cards(tuple(known_dead))
    used = set(own) | set(comm) | set(dead)
    deck: list[Card] = [c for c in FULL_DECK if c not in used]
    need = 5 * num_opponents + (3 - len(comm))
    if simulations <= 0 or num_opponents <= 0 or len(deck) < need:
        return BASE_QUALIFY_RATE
    rng = random.Random(seed)
    qualified = 0
    total = 0
    for _ in range(simulations):
        rng.shuffle(deck)
        pos = 0
        sim_comm = list(comm)
        if len(sim_comm) < 3:
            sim_comm = deck[0:3]
            pos = 3
        for _i in range(num_opponents):
            hand = deck[pos : pos + 5]
            pos += 5
            if best_hand_mataases(hand, sim_comm).qualifying:
                qualified += 1
            total += 1
    return qualified / total if total else BASE_QUALIFY_RATE


def estimate_fold_equity(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike],
    known_dead: Sequence[CardLike],
    num_opponents: int,
    *,
    compliance: float = 0.85,
    simulations: int = 200,
    seed: int | None = 0,
) -> dict:
    """Fold equity estimada contra ``num_opponents`` rivales.

    Modelo declarado en el docstring del módulo: ``p_fold_one =
    (1 - q) * cumplimiento`` y ``p_fold_all = p_fold_one **
    num_opponents`` con independencia entre rivales.
    """
    q = estimate_opponent_qualify_prob(
        own_cards,
        community,
        known_dead,
        num_opponents,
        simulations=simulations,
        seed=seed,
    )
    p_fold_one = (1.0 - q) * compliance
    return {
        "q_opponent_qualify": q,
        "p_fold_one": p_fold_one,
        "p_fold_all": p_fold_one**num_opponents,
        "num_opponents": num_opponents,
        "compliance": compliance,
        "simulations": simulations,
        "basis": "monte_carlo_q",
    }


def estimate_fold_equity_showdown(
    prob_pot_rollover: float,
    num_opponents: int,
    *,
    compliance: float = 0.85,
) -> dict:
    """Fold equity del farol puro desde el rollover del núcleo.

    ``prob_pot_rollover`` es la probabilidad de que nadie califique
    en la simulación del propio cerebro (con héroe muerto en la
    calle final = ningún rival califica; en penúltima, cota
    inferior declarada). ``p_fold_all = rollover * cumplimiento **
    num_opponents``: si alguien califica, paga (modelo); si nadie
    califica, cada rival abandona con el cumplimiento declarado.
    """
    rollover = min(1.0, max(0.0, float(prob_pot_rollover)))
    p_fold_all = rollover * compliance**num_opponents
    q_implied = (
        1.0 - rollover ** (1.0 / num_opponents) if num_opponents > 0 else 1.0
    )
    return {
        "q_opponent_qualify": q_implied,
        "p_fold_one": (p_fold_all ** (1.0 / num_opponents))
        if num_opponents > 0
        else 0.0,
        "p_fold_all": p_fold_all,
        "num_opponents": num_opponents,
        "compliance": compliance,
        "simulations": 0,
        "prob_pot_rollover": rollover,
        "basis": "rollover_del_nucleo",
    }


def _limits(state) -> tuple[float, float, float, float, bool]:
    """Límites no-limit del estado (espejo de ``no_limit_limits``).

    Se replica la aritmética mínima aquí para no crear un ciclo de
    importación con ``mataases_brain`` (que es quien llama a esta
    capa): monto para igualar recortado al stack, bote tras igualar,
    incremento mínimo legal (la última subida o, si no hay dato, lo
    por igualar; sin apuesta enfrente, el brinco) y si la subida es
    legal.
    """
    pot = float(state.pot)
    to_call = float(state.to_call)
    stack = float(state.hero_stack)
    call_amount = min(to_call, stack)
    pot_after_call = pot + call_amount
    if to_call > 0:
        min_increment = float(
            state.last_raise_size if state.last_raise_size is not None else to_call
        )
    else:
        min_increment = float(state.min_bet)
    can_raise = stack > call_amount and (stack - call_amount) >= min_increment
    return call_amount, pot_after_call, min_increment, stack, can_raise


def _override(
    core: Decision,
    state,
    *,
    kind: str,
    amount: float,
    fe: dict,
    detail: str,
) -> Decision:
    """Construye la decisión de farol sobre la explicación del núcleo."""
    explanation = dict(core.explanation)
    amount = float(amount)
    explanation["bluff"] = {
        "kind": kind,
        **{k: v for k, v in fe.items()},
        "detail": detail,
    }
    explanation["all_in"] = amount > 0 and amount >= float(state.hero_stack)
    explanation["reason"] = detail
    return Decision(action=Action.RAISE, amount=amount, explanation=explanation)


def _semi_bluff(state, core: Decision, policy, rng: random.Random) -> Decision | None:
    """Semi-farol: proyecto fuerte de calificación que el núcleo
    solo igualaba/pasaba, convertido en subida si la equity de
    proyecto + la fold equity cruzan la barra de subida por valor.
    """
    own = as_cards(tuple(state.own_cards))
    if len(own) not in (3, 4):
        return None  # con cartas por venir; en la calle final ya no hay proyecto
    if state.num_opponents > policy.bluff_semi_max_opponents:
        return None
    expl = core.explanation
    prob_qualify = float(expl["prob_qualify_hero"])
    if prob_qualify < policy.bluff_semi_qualify_gate:
        return None
    adjusted = float(expl["adjusted_equity"])
    if core.action == Action.CALL:
        bar = float(expl["raise_threshold"])
    else:  # CHECK sin apuesta enfrente: la barra es la de apuesta por valor
        bar = float(expl["bet_threshold"])
    call_amount, pot_after_call, min_increment, stack, can_raise = _limits(state)
    if not can_raise:
        return None
    if rng.random() >= policy.bluff_semi_frequency:
        return None
    fe = estimate_fold_equity(
        own,
        as_cards(tuple(state.community)),
        as_cards(tuple(state.known_dead)),
        state.num_opponents,
        compliance=policy.bluff_fold_compliance,
        simulations=policy.bluff_simulations,
        seed=rng.randrange(2**31),
    )
    if fe["p_fold_all"] < policy.bluff_semi_min_fold_equity:
        return None
    if adjusted + fe["p_fold_all"] < bar:
        return None
    increment = policy.bluff_semi_fraction * pot_after_call
    increment = max(increment, min_increment)
    increment = min(increment, stack - call_amount)
    if increment < min_increment:
        return None
    amount = call_amount + increment
    detail = (
        f"Semi-farol: proyecto fuerte de calificación "
        f"(prob. de calificar {prob_qualify:.3f} >= puerta "
        f"{policy.bluff_semi_qualify_gate:.2f}) que el núcleo solo "
        f"llevaba a {'igualar' if core.action == Action.CALL else 'pasar'}; "
        f"equity ajustada {adjusted:.3f} + fold equity estimada "
        f"{fe['p_fold_all']:.3f} (q rival {fe['q_opponent_qualify']:.3f}, "
        f"{state.num_opponents} rival(es)) cruza la barra de subida "
        f"{bar:.3f}. Si pagan, el proyecto aún califica "
        f"{prob_qualify:.0%} de las veces. Tamaño "
        f"{policy.bluff_semi_fraction:.2f} del bote tras igualar."
    )
    return _override(core, state, kind="semi", amount=amount, fe=fe, detail=detail)


def _pure_bluff(state, core: Decision, policy, rng: random.Random) -> Decision | None:
    """Farol puro acotado: mano sin calificación (o ya casi sin
    ella) que apuesta como agresor para quedarse el bote por
    abandono, bajo todas las guardas declaradas del módulo.
    """
    if state.num_opponents > policy.bluff_pure_max_opponents:
        return None
    own = as_cards(tuple(state.own_cards))
    comm = as_cards(tuple(state.community))
    if len(comm) != 3:
        return None  # la historia se juzga con las ayudas ya a la vista
    expl = core.explanation
    final_dead = len(own) == 5 and bool(expl.get("dead_hand"))
    weak_penultimate = (
        len(own) == 4
        and float(expl["prob_qualify_hero"]) <= policy.bluff_pure_weak_qualify_gate
        and float(expl["equity"]) <= policy.bluff_pure_weak_equity_gate
    )
    if not (final_dead or weak_penultimate):
        return None
    dead = as_cards(tuple(state.known_dead))
    # VETO: dos o más ases entre las visibles ajenas — algún rival
    # puede estar mostrando la calificación misma (par de ases).
    if sum(1 for c in dead if c.rank == 14) >= 2:
        return None
    # Historia creíble: el héroe trae material compatible con una
    # calificación (un as, o un par que representa dos pares).
    ranks = Counter(c.rank for c in own)
    if not (ranks.get(14, 0) >= 1 or any(v >= 2 for v in ranks.values())):
        return None
    _call, _pac, _min_inc, stack, can_raise = _limits(state)
    if not can_raise:
        return None
    if rng.random() >= policy.bluff_pure_frequency:
        return None
    fe = estimate_fold_equity_showdown(
        float(expl["prob_pot_rollover"]),
        state.num_opponents,
        compliance=policy.bluff_fold_compliance,
    )
    if fe["p_fold_all"] < policy.bluff_pure_min_fold_equity:
        return None
    bet = policy.bluff_pure_fraction * float(state.pot)
    bet = max(bet, float(state.min_bet))
    bet = min(bet, stack)
    if bet <= 0:
        return None
    equity = float(expl["equity"])
    ev = fe["p_fold_all"] * float(state.pot) + (1.0 - fe["p_fold_all"]) * (
        equity * (float(state.pot) + bet) - bet
    )
    if ev <= 0:
        return None
    detail = (
        f"Farol puro: {'mano muerta en la calle final' if final_dead else 'calificación ya casi imposible en la penúltima calle'} "
        f"que apuesta {policy.bluff_pure_fraction:.2f} del bote para "
        f"quedárselo por abandono: fold equity estimada "
        f"{fe['p_fold_all']:.3f} (prob. de que ningún rival "
        f"califique {fe['prob_pot_rollover']:.3f} según el "
        f"simulador del núcleo, {state.num_opponents} rival(es)), "
        f"EV del farol {ev:+.1f} > 0. El héroe muestra material "
        f"compatible con calificación y ningún rival muestra dos "
        f"ases."
    )
    return _override(core, state, kind="pure", amount=bet, fe=fe, detail=detail)


def maybe_bluff(state, core: Decision, policy, *, seed: int | None = 0) -> Decision | None:
    """Punto de entrada de la capa de farol.

    Recibe el estado y la decisión del núcleo v2 (sin farol) y
    devuelve la decisión convertida si algún farol se dispara, o
    None si ninguno aplica (la decisión del núcleo queda intacta).
    Solo se llama cuando ``policy.bluff_enabled`` es True; con el
    flag apagado esta función ni se invoca y la identidad con la v2
    es estructural. ``policy`` es una ``MataasesPolicyV2`` (se lee
    por duck-typing para no crear ciclo de importación).
    """
    if core.action not in (Action.CHECK, Action.CALL):
        return None  # el farol nunca sustituye un fold ni un raise por valor
    rng = random.Random(
        "mataases-bluff:{}:{}:{}:{}:{}:{}".format(
            seed,
            tuple(str(c) for c in state.own_cards),
            tuple(str(c) for c in state.community),
            state.pot,
            state.to_call,
            state.num_opponents,
        )
    )
    # Farol puro: solo como agresor, sin apuesta enfrente.
    if core.action == Action.CHECK and float(state.to_call) == 0.0:
        pure = _pure_bluff(state, core, policy, rng)
        if pure is not None:
            return pure
    # Semi-farol: igualar o pasar con proyecto fuerte.
    return _semi_bluff(state, core, policy, rng)


__all__ = [
    "BASE_QUALIFY_RATE",
    "estimate_fold_equity",
    "estimate_fold_equity_showdown",
    "estimate_opponent_qualify_prob",
    "maybe_bluff",
]
