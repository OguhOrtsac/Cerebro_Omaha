"""Cerebro v3 de Mata Ases: equity CONDICIONADA por mostradas y
supervivencia (paso 2 del plan de mejora aprobado por el Ingeniero
el 2026-11-16).

La v2 (``mataases_brain``) decide con la equity de
``simulate_mataases``: cada rival recibe 5 cartas al azar del mazo
restante. La autopsia de las pérdidas de la campaña
(docs/mataases_autopsia.md) midió la consecuencia: la fuga
dominante son los PAGOS EN CALLE FINAL (−942,491 agregados, tasa
de acierto 21.5%) y las SUBIDAS PAGADAS (−450,960); el 99.5% del
dinero se compromete creyendo P(calificar) ≥ 0.90 — el cerebro
acierta SU calificación y sobreestima su equity contra los rangos
SELECCIONADOS que sobreviven hasta la calle final. Un rival que
llega vivo a la última calle no trae una mano al azar: trae una
mano compatible con sus cartas mostradas y con haber sobrevivido
a todas las apuestas anteriores.

La v3 NO reescribe el núcleo: delega en ``decide_mataases_v2`` y
aplica encima tres interruptores independientes. En una política
explícita los interruptores nacen apagados (la base de
laboratorio); con los tres apagados, la decisión es bit a bit la
de la v2 (la función devuelve la decisión del núcleo sin tocarla,
sin siquiera añadir claves a la explicación). **ADOPCIÓN
(2026-11-16):** tras el cribado y la serie de validación con
semillas frescas — firmados en solo y en trío, docs/
mataases_cerebro_v3.md §11–§12 —, los PRESETS
(:data:`MATA_PROFILES_V3`) y las fábricas por defecto nacen con
el conjunto **ABC encendido**: ese es el núcleo vigente del
cerebro. La puerta D queda apagada (no firmó).

- **A — equity condicionada para PAGAR en calle final**
  (``cond_call_enabled``): si el núcleo decidió CALL en la calle
  final (5 cartas propias), la equity se recalcula con
  :func:`simulate_mataases_conditioned`: las manos de los rivales
  vivos se completan con sus cartas MOSTRADAS fijas y atribuidas
  (muertas exactas, no una bolsa sin dueño) y cada completación
  rival se pondera por el modelo de supervivencia declarado
  (abajo). El pago exige que la equity condicionada — con el mismo
  descuento de calificación del núcleo — cubra la barra actual
  (pot odds + margen del perfil). Si no la cubre: FOLD. La puerta
  solo retira pagos; jamás crea un pago que el núcleo rechazó.
- **B — la misma equity condicionada para SUBIR por valor**
  (``cond_raise_enabled``): si el núcleo decidió RAISE por valor
  en calles tardías (4 o 5 cartas propias), la subida exige que
  la equity condicionada cubra la barra que el núcleo aplicó
  (umbral de raise con apuesta enfrente; umbral de apuesta sin
  ella). Si no la cubre, la subida se degrada a CALL (con apuesta
  enfrente) o a CHECK (sin ella): se sigue en la mano al precio
  que la equity sin condicionar ya aceptaba, pero no se mete
  dinero nuevo que la equity condicionada no sostiene. Interruptor
  separable de A: la autopsia los mide como fugas distintas.
- **C — regla dura de calle final** (``hard_bare_aces_enabled``):
  jamás pagar la calle final con la calificación mínima exacta
  (la mejor mano legal es exactamente un par de ases). La
  autopsia midió esos pagos 29/29 perdidos, cobrando 0, con costo
  de oportunidad 0. Es una regla de un renglón sobre la mano
  actual que el núcleo ya calcula: sin Monte Carlo y sin
  atribución (no necesita las mostradas de nadie).
- **D — jugar el proyecto alto contra rivales visiblemente
  débiles** (``draw_enabled``; enseñanza directa del Ingeniero,
  2026-11-16 01:58: «hay muchas veces que hay que jugar al
  proyecto alto si se nota que los otros muy apenas tienen
  1 par»): en calles intermedias (3 o 4 cartas propias, nunca la
  final), si el núcleo decidió FOLD ante una apuesta, el héroe
  trae un PROYECTO A MANO ALTA declarado (probabilidad Monte
  Carlo de terminar con escalera o mejor ≥
  ``draw_high_prob_min``) y TODOS los rivales vivos muestran
  debilidad (índice de fuerza mostrada del módulo de lectura ≤
  ``draw_weak_strength_max`` — a lo sumo un par sin as — y
  P(mano fuerte: trío o mejor) estimada ≤
  ``draw_weak_strong_max``; la P(calificar) a secas no sirve de
  criterio porque el rival del par califica a menudo, pero con
  dos pares: débil), la
  decisión se reevalúa con la equity contra RANGOS TOPADOS
  (:func:`simulate_mataases_capped`: las completaciones donde el
  rival termina con trío o mejor pesan ``draw_strong_weight``,
  porque sus mostradas lo dejan topado a mano débil). Si esa
  equity, con el mismo descuento de calificación del núcleo,
  cubre la barra de continuación, el FOLD se rescata a CALL. La
  puerta solo rescata pagos con proyecto; no sube (la subida
  chica opcional de la enseñanza queda fuera de esta candidata,
  declarado) y jamás opera en calle final, donde mandan A y C.
- **E — adaptación por perfil: endurecer el pago final contra
  ROCA en equipo** (``profile_roca_call_enabled``; punto 4 del
  plan tras la autopsia, diagnóstico en
  docs/mataases_cerebro_v3.md §16): el diagnóstico por perfil
  sobre el v3 adoptado en el mundo real midió UNA fuga clara y
  solo una — pagar en calle final contra ROCA_MA en TRÍO
  (neto asociado −4.786,6/100 por presencia, 6 ganadas de 87);
  en solo la misma clase contra ROCA es positiva y subirle a
  ROCA en trío también (+8.621,4/100). La puerta E es el
  endurecimiento mínimo de la puerta A sobre ese spot exacto:
  si el núcleo (con A ya aplicada) decidió CALL en calle
  final, el héroe juega EN EQUIPO (``team_context``), entre
  los rivales vivos atribuidos hay un ROCA_MA y la equity
  condicionada ajustada no cubre la barra de continuación
  MÁS ``profile_roca_call_margin``, el pago se retira (FOLD).
  La puerta solo retira pagos en ese spot; no toca subidas,
  no toca solo, no toca a otros perfiles. LIMITACIÓN
  DECLARADA DEL BANCO: el cerebro NO infiere el perfil del
  rival de su juego; la etiqueta («ROCA_MA») se la pasa el
  arnés, que es quien sienta a cada rival en el banco
  (``rival_profiles``, alineado con ``rivals_shown``). En una
  mesa real esa etiqueta no existe: la candidata mide si
  endurecer contra ESE arquetipo pagaría si el perfil fuera
  conocido, no una habilidad de inferencia. Con el
  interruptor apagado o el margen en 0, la puerta es la
  identidad exacta (ni siquiera se sella cambio alguno).

EL MODELO DE SUPERVIVENCIA (declarado): una completación rival
que CALIFICA pesa 1.0; una que NO califica pesa
``cond_survival_unqualified`` (defecto 0.10). Lectura: un rival
que sigue vivo en la calle final rara vez está muerto — su
probabilidad de haber sobrevivido con una mano que no califica
se modela como una fracción chica de la de haber sobrevivido
calificando. La equity condicionada es la media ponderada por
esos pesos (importance weighting sobre las completaciones
uniformes). El parámetro y la equity resultante quedan SELLADOS
en la explicación de cada decisión que la puerta evalúa
(``explanation["v3"]``).

EL DESEMLACE «nadie califica»: la equity condicionada incluye el
reparto de la regla de medición vigente (si nadie califica —ni
el héroe ni ningún rival—, el bote se reparte entre los que
quedaron: la parte del héroe es 1/(1 + rivales vivos)). La
equity de manos aleatorias de la v1/v2 paga 0 en ese desenlace.
Simplificación declarada: el reparto se modela a partes iguales
sin el tope por aportación de A-101 (en la calle final, con las
aportaciones ya hechas, el tope rara vez muerde al que decide;
el banco mide el efecto neto de la puerta tal como está).

ATRIBUCIÓN: las puertas A y B necesitan las cartas mostradas DE
CADA rival vivo (``rivals_shown``: una tupla por rival, en
cualquier orden — la equity es simétrica en los rivales). La
``SeatView`` de la mesa reparte las visibles como una bolsa de
muertas sin dueño, así que la atribución la alimenta quien corre
la mesa (en los bancos, el puente de benchmarks que vuelca las
visibles reales por asiento, el mismo patrón del frente de
lectura). Si la atribución no llega, o su conteo no coincide con
los rivales vivos del estado, A y B no se aplican en esa decisión
(el sello lo declara) y manda el núcleo; C no depende de la
atribución y se aplica igual.

Todo es cálculo local sobre datos: no se conecta a ninguna sala.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, fields, replace
from typing import Callable, Mapping, Sequence

from .brain import Action, Decision, ProfileName
from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
)
from .mataases import _best_from_parts
from .mataases_brain import (
    DEFAULT_MATA_PROFILE,
    MATA_PROFILES_V2,
    MataasesBrainPolicy,
    MataasesDecisionState,
    MataasesPolicy,
    MataasesPolicyV2,
    _as_v2,
    decide_mataases_v2,
    get_mata_profile_v2,
    wants_split as _wants_split_con_politica,
)
from .mataases_read import shown_strength_index
from .mataases_team import TeamSeatPolicy
from .semillas import mezclar_semilla, semilla_decision


# ---------------------------------------------------------------------------
# Política v3
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MataasesPolicyV3(MataasesPolicyV2):
    """Política v3: TODOS los umbrales de la v2 + los interruptores.

    Los interruptores son independientes: cada uno se puede medir
    (y adoptar) por separado. Los DEFECTOS DE CAMPO de esta clase
    quedan apagados a propósito — son la base de laboratorio, y
    con los tres en False :func:`decide_mataases_v3` es bit a bit
    la v2 —; el núcleo VIGENTE vive en los presets
    (:data:`MATA_PROFILES_V3`), que desde la adopción del
    2026-11-16 nacen con el conjunto ABC encendido.
    """

    # A: equity condicionada para pagar en calle final.
    cond_call_enabled: bool = False
    # A+: margen ADICIONAL sobre la barra de continuación al
    # juzgar el pago final por la puerta A (Fase 2 del programa
    # autónomo, docs/mataases_programa.md §6: la idea del margen
    # de defensa importada del laboratorio de Hold'em). La barra
    # efectiva es `continue_threshold + cond_call_margin`. Nace
    # en 0.0 = comportamiento adoptado exacto; los presets
    # vigentes NO lo mueven: solo lo enciende el corredor de la
    # candidata con el margen declarado por brazo.
    cond_call_margin: float = 0.0
    # B: equity condicionada para subir por valor en calles tardías.
    cond_raise_enabled: bool = False
    # C: regla dura — no pagar la calle final con par de ases pelón.
    hard_bare_aces_enabled: bool = False
    # Modelo de supervivencia: peso de una completación rival que
    # NO califica (la que califica pesa 1.0). Declarado en la
    # explicación de cada decisión evaluada por A o B.
    cond_survival_unqualified: float = 0.10
    # Presupuesto Monte Carlo de la equity condicionada por
    # decisión evaluada (la v2 decide el núcleo con 20; la puerta
    # que lo corrige usa 200: diez veces más fina que el núcleo).
    cond_simulations: int = 200
    # D: jugar el proyecto alto contra rivales visiblemente
    # débiles (enseñanza del Ingeniero, 2026-11-16 01:58).
    draw_enabled: bool = False
    # Debilidad mostrada: índice de fuerza mostrada del módulo de
    # lectura máximo (0.50 = a lo sumo un par, sin as: un as
    # mostrado ya vale 0.60 y dos pares 0.90) y P de que el rival
    # termine con MANO FUERTE calificadora (trío o mejor) máxima.
    # La P(calificar) a secas NO es el criterio: un rival que
    # muestra un par califica a menudo (dos pares), pero con mano
    # débil — que es exactamente el «apenas tienen 1 par» de la
    # enseñanza; lo que lo topa es que casi nunca llega a fuerte.
    draw_weak_strength_max: float = 0.50
    draw_weak_strong_max: float = 0.20
    # Proyecto alto declarado: P de terminar con escalera o mejor
    # (rank_class <= 5: escalera, color, full, póker, escalera de
    # color) completando solo las cartas del héroe.
    draw_high_prob_min: float = 0.20
    # Rangos topados: peso de una completación rival que termina
    # con trío o mejor (rank_class <= 6). Las que terminan en dos
    # pares o menos — el techo que sus mostradas sugieren — pesan
    # 1.0. Es el modelo declarado de la puerta D, sellado en la
    # explicación de cada decisión que evalúa.
    draw_strong_weight: float = 0.25
    # Presupuesto del Monte Carlo por rival al medir su P(mano
    # fuerte) en la puerta D (el mismo orden que usa la capa de
    # equipo para su candidata de lectura: 300).
    draw_read_simulations: int = 300
    # E: adaptación por perfil — endurecer el pago en calle
    # final contra ROCA_MA en configuración de equipo
    # (diagnóstico §16). Nace APAGADA y con margen 0: la
    # candidata de banco la enciende con el margen declarado
    # en el corredor (0.06, el precedente de endurecimiento
    # del proyecto: ``read_harden_margin`` de la capa de
    # equipo). Los presets vigentes NO la encienden.
    profile_roca_call_enabled: bool = False
    profile_roca_call_margin: float = 0.0


def _as_v3(policy: MataasesPolicyV2, **overrides) -> MataasesPolicyV3:
    """Envuelve una política v2 en su versión v3 (mismos umbrales)."""
    values = {f.name: getattr(policy, f.name) for f in fields(MataasesPolicyV2)}
    values.update(overrides)
    return MataasesPolicyV3(**values)


#: Presets v3 — EL NÚCLEO VIGENTE DEL CEREBRO. Los umbrales son
#: EXACTAMENTE los de la v2; desde la ADOPCIÓN del 2026-11-16
#: (docs/mataases_cerebro_v3.md §12: cribado z +4.83 solo /
#: +11.20 trío y serie fresca z +2.28 / +7.81, combinadas +4.76 /
#: +13.10) los presets nacen con el conjunto ABC encendido — A y
#: B firmaron por separado y el conjunto firmó dos veces; C entra
#: como miembro del conjunto validado, sin firma individual —.
#: La puerta D queda apagada: no firmó. La base de laboratorio
#: con todo apagado se obtiene apagando los interruptores
#: explícitamente (``replace``), como hacen los arneses de
#: medición (guarda anti-contaminación) y los tests de identidad.
MATA_PROFILES_V3: dict[str, MataasesPolicyV3] = {
    name: _as_v3(
        pol,
        cond_call_enabled=True,
        cond_raise_enabled=True,
        hard_bare_aces_enabled=True,
    )
    for name, pol in MATA_PROFILES_V2.items()
}


def get_mata_profile_v3(name: str | ProfileName) -> MataasesPolicyV3:
    """Devuelve el preset v3 de un perfil por nombre (admite el Enum)."""
    key = name.value if isinstance(name, ProfileName) else str(name).strip().upper()
    try:
        return MATA_PROFILES_V3[key]
    except KeyError:
        raise InvalidCardError(
            f"Perfil desconocido: {name!r}. Perfiles válidos: "
            f"{', '.join(sorted(MATA_PROFILES_V3))}"
        ) from None


def _resolve_v3_policy(
    profile: str | ProfileName | None,
    policy: MataasesPolicy | MataasesPolicyV2 | MataasesPolicyV3 | None,
) -> tuple[MataasesPolicyV3, str]:
    """Resuelve (política v3, etiqueta de perfil) como en la v2."""
    if policy is not None:
        if isinstance(policy, MataasesPolicyV3):
            return policy, "PERSONALIZADO"
        if isinstance(policy, MataasesPolicyV2):
            return _as_v3(policy), "PERSONALIZADO"
        return _as_v3(_as_v2(policy)), "PERSONALIZADO"
    if profile is not None:
        resolved = get_mata_profile_v3(profile)
        label = (
            profile.value
            if isinstance(profile, ProfileName)
            else str(profile).strip().upper()
        )
        return resolved, label
    from .mataases_brain import DEFAULT_MATA_PROFILE

    return MATA_PROFILES_V3[DEFAULT_MATA_PROFILE], DEFAULT_MATA_PROFILE


# ---------------------------------------------------------------------------
# Equity condicionada: Monte Carlo con mostradas fijas y supervivencia
# ---------------------------------------------------------------------------


def _validate_weighted_inputs(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike],
    rivals_shown: Sequence[Sequence[CardLike]],
    extra_dead: Sequence[CardLike],
) -> tuple[tuple[Card, ...], tuple[Card, ...], list[tuple[Card, ...]], tuple[Card, ...]]:
    """Validación común de los Monte Carlo ponderados (condicionado
    y topado): propias 2–5, ayudas 0 o 3, al menos un rival
    atribuido con ≤5 mostradas, sin duplicados entre todo lo
    conocido y con mazo suficiente para completar el mundo."""
    own = as_cards(own_cards)
    if len(own) not in (2, 3, 4, 5):
        raise InvalidCardError(
            f"las cartas propias del héroe deben ser 2, 3, 4 o 5; "
            f"recibidas: {len(own)}"
        )
    comm = as_cards(community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    shown_list: list[tuple[Card, ...]] = []
    for i, shown in enumerate(rivals_shown):
        s = as_cards(tuple(shown))
        if len(s) > 5:
            raise InvalidCardError(
                f"el rival {i} muestra {len(s)} cartas; máximo 5"
            )
        shown_list.append(s)
    if not shown_list:
        raise InvalidCardError(
            "rivals_shown debe traer al menos un rival (la equity "
            "ponderada es contra rivales atribuidos concretos)"
        )
    dead = as_cards(extra_dead)
    all_shown = tuple(c for s in shown_list for c in s)
    ensure_no_duplicates(
        own + comm + all_shown + dead,
        "cartas conocidas (propias + ayudas + mostradas + muertas)",
    )
    used = set(own + comm + all_shown + dead)
    remaining = 52 - len(used)
    needed = (5 - len(own)) + sum(5 - len(s) for s in shown_list) + (3 - len(comm))
    if needed > remaining:
        raise InvalidCardError(
            f"No hay cartas suficientes en el mazo: se necesitan "
            f"{needed} (completar héroe + rivales + ayudas) "
            f"y quedan {remaining}."
        )
    return own, comm, shown_list, dead


def _run_weighted(
    own: tuple[Card, ...],
    comm: tuple[Card, ...],
    shown_list: list[tuple[Card, ...]],
    dead: tuple[Card, ...],
    rival_weight: Callable,
    simulations: int,
    seed: int | None,
) -> dict:
    """El bucle Monte Carlo ponderado, compartido por la equity
    condicionada (supervivencia) y la topada (puerta D).

    El orden de reparto y el consumo del RNG son EXACTAMENTE los
    de ``simulate_mataases`` (héroe, rivales en orden, ayudas; una
    barajada por mundo): con pesos idénticamente 1.0 los mundos
    coinciden mundo a mundo con el simulador base. ``rival_weight``
    recibe la mejor mano final de cada rival y devuelve su peso en
    el mundo; el peso del mundo es el producto sobre los rivales.
    La parte del héroe sigue las reglas del juego (entre
    calificados gana la mejor; si nadie califica, la parte es el
    reparto 1/(1 + rivales), simplificación declarada sin tope
    por aportación).
    """
    if simulations < 1:
        raise InvalidCardError(f"simulations debe ser >= 1; recibido: {simulations}")
    used = set(own + comm + tuple(c for s in shown_list for c in s) + dead)
    remaining_pairs: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in FULL_DECK if c not in used
    ]
    own_ints = [c.treys_int for c in own]
    comm_ints_known = [c.treys_int for c in comm]
    shown_ints = [[c.treys_int for c in s] for s in shown_list]
    n_rivals = len(shown_list)
    reparto_share = 1.0 / (1 + n_rivals)
    hero_need = 5 - len(own)
    comm_need = 3 - len(comm)
    rival_needs = [5 - len(s) for s in shown_list]

    rng = random.Random(seed)
    w_total = 0.0
    w_share = 0.0
    w_share_sq = 0.0
    raw_share_total = 0.0
    qualify_hero_count = 0
    no_rival_qualifies_w = 0.0
    no_rival_qualifies_count = 0

    for _ in range(simulations):
        deck = remaining_pairs[:]
        rng.shuffle(deck)
        pos = 0

        def take(n: int) -> list[tuple[Card, int]]:
            nonlocal pos
            chunk = deck[pos : pos + n]
            pos += n
            return chunk

        hero_dealt = take(hero_need)
        hero_own = own + tuple(c for c, _ in hero_dealt)
        hero_ints = own_ints + [i for _, i in hero_dealt]

        rival_hands: list[tuple[tuple[Card, ...], list[int]]] = []
        for i in range(n_rivals):
            dealt = take(rival_needs[i])
            rival_hands.append(
                (
                    shown_list[i] + tuple(c for c, _ in dealt),
                    shown_ints[i] + [t for _, t in dealt],
                )
            )

        comm_dealt = take(comm_need)
        sim_comm = comm + tuple(c for c, _ in comm_dealt)
        sim_comm_ints = comm_ints_known + [t for _, t in comm_dealt]

        hero_best = _best_from_parts(hero_own, hero_ints, sim_comm, sim_comm_ints)
        if hero_best.qualifying:
            qualify_hero_count += 1

        weight = 1.0
        rival_results: list[tuple[int, bool]] = []
        any_rival_qualifies = False
        for rival_cards, rival_ints in rival_hands:
            best = _best_from_parts(rival_cards, rival_ints, sim_comm, sim_comm_ints)
            rival_results.append((best.score, best.qualifying))
            if best.qualifying:
                any_rival_qualifies = True
            weight *= rival_weight(best)
        if not any_rival_qualifies:
            no_rival_qualifies_count += 1
            no_rival_qualifies_w += weight

        if not hero_best.qualifying and not any_rival_qualifies:
            # Nadie califica: reparto de la regla de medición.
            share = reparto_share
        elif hero_best.qualifying:
            qualified_scores = [hero_best.score] + [
                sc for sc, q in rival_results if q
            ]
            best_score = min(qualified_scores)
            if hero_best.score == best_score:
                winners = 1 + sum(
                    1 for sc, q in rival_results if q and sc == best_score
                )
                share = 1.0 / winners
            else:
                share = 0.0
        else:
            share = 0.0

        w_total += weight
        w_share += weight * share
        w_share_sq += weight * weight
        raw_share_total += share

    if w_total > 0:
        equity = w_share / w_total
        ess = (w_total * w_total) / w_share_sq if w_share_sq > 0 else 0.0
        collapse = False
    else:
        # Colapso total del ponderado (pesos que anulan todos los
        # mundos): se declara y se cae a la media sin ponderar, que
        # es la equity con atribución sin ponderar.
        equity = raw_share_total / simulations
        ess = 0.0
        collapse = True

    return {
        "equity": equity,
        "equity_unweighted": raw_share_total / simulations,
        "prob_qualify_hero": qualify_hero_count / simulations,
        "prob_no_rival_qualifies": (
            no_rival_qualifies_w / w_total if w_total > 0 else 0.0
        ),
        "prob_no_rival_qualifies_unweighted": no_rival_qualifies_count / simulations,
        "mean_weight": w_total / simulations,
        "effective_simulations": ess,
        "weight_collapse": collapse,
        "reparto_share": reparto_share,
        "num_rivals": n_rivals,
        "simulations": simulations,
        "seed": seed,
    }


def simulate_mataases_conditioned(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
    rivals_shown: Sequence[Sequence[CardLike]] = (),
    *,
    extra_dead: Sequence[CardLike] = (),
    survival_unqualified: float = 0.10,
    simulations: int = 1000,
    seed: int | None = None,
) -> dict:
    """Equity del héroe contra rivales ATRIBUIDOS y sobrevivientes.

    Como :func:`plo6_engine.mataases.simulate_mataases`, pero cada
    rival vivo trae sus cartas mostradas FIJAS (``rivals_shown``:
    una secuencia por rival, con las cartas que ya muestra; el
    resto de su mano se completa del mazo remanente) y cada mundo
    se pondera por el modelo de supervivencia: el peso de un mundo
    es el producto sobre los rivales de 1.0 si ese rival califica
    en el mundo y ``survival_unqualified`` si no califica. La
    equity es la media ponderada de la parte del bote del héroe.

    La parte del héroe en cada mundo sigue las reglas del juego:
    entre los calificados gana la mejor mano (empates se parten);
    si NADIE califica — ni el héroe ni ningún rival — la parte es
    el reparto de la regla de medición, 1/(1 + nº de rivales),
    a partes iguales entre los que quedaron (simplificación
    declarada: sin tope por aportación).

    ``extra_dead``: las demás cartas conocidas fuera del mazo que
    no son de ningún rival atribuido (las mostradas de jugadores
    ya retirados, las de los socios, etc.). Las mostradas de los
    rivales NO deben venir también en ``extra_dead`` (duplicado =
    error de validación, como en el resto del motor).

    Diagnósticos devueltos: ``prob_qualify_hero`` (frecuencia sin
    ponderar de que el héroe califique: su completación no se
    condiciona), ``prob_no_rival_qualifies`` (ponderada: la masa
    de mundos donde ningún rival califica), ``mean_weight`` y
    ``effective_simulations`` (tamaño efectivo de muestra del
    ponderado, (Σw)²/Σw²: si colapsa, la equity descansa en pocos
    mundos y el dict lo declara con ``weight_collapse``).
    """
    own, comm, shown_list, dead = _validate_weighted_inputs(
        own_cards, community, rivals_shown, extra_dead
    )
    if not 0.0 <= float(survival_unqualified) <= 1.0:
        raise InvalidCardError(
            f"survival_unqualified debe estar en [0, 1]; "
            f"recibido: {survival_unqualified}"
        )
    s = float(survival_unqualified)
    result = _run_weighted(
        own,
        comm,
        shown_list,
        dead,
        lambda best: 1.0 if best.qualifying else s,
        simulations,
        seed,
    )
    result["survival_unqualified"] = s
    return result


def simulate_mataases_capped(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
    rivals_shown: Sequence[Sequence[CardLike]] = (),
    *,
    extra_dead: Sequence[CardLike] = (),
    strong_weight: float = 0.25,
    simulations: int = 1000,
    seed: int | None = None,
) -> dict:
    """Equity del héroe contra rivales TOPADOS a mano débil (D).

    El modelo declarado de la enseñanza del Ingeniero (2026-11-16
    01:58): cuando las mostradas de un rival lo dejan «muy apenas
    con un par», sus completaciones que terminan en mano FUERTE
    (trío o mejor, rank_class <= 6) no desaparecen — el rival
    puede ligar — pero pesan ``strong_weight`` (defecto 0.25),
    porque la lectura dice que su rango está topado; las que
    terminan en dos pares o menos pesan 1.0. Las mostradas quedan
    fijas y atribuidas, como en la equity condicionada, y el
    desenlace «nadie califica» vale el mismo reparto declarado.

    Es un modelo, no un teorema: la candidata D lo usa tal cual y
    el banco pareado juzga si el modelo gana fichas o no. El
    parámetro queda en el dict devuelto y en el sello de la
    decisión que lo usa.
    """
    own, comm, shown_list, dead = _validate_weighted_inputs(
        own_cards, community, rivals_shown, extra_dead
    )
    if not 0.0 <= float(strong_weight) <= 1.0:
        raise InvalidCardError(
            f"strong_weight debe estar en [0, 1]; recibido: {strong_weight}"
        )
    w = float(strong_weight)
    result = _run_weighted(
        own,
        comm,
        shown_list,
        dead,
        lambda best: 1.0 if best.rank_class >= 7 else w,
        simulations,
        seed,
    )
    result["strong_weight"] = w
    result["strong_rank_class_max"] = 6
    return result


def hero_high_draw_prob(
    own_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
    *,
    dead: Sequence[CardLike] = (),
    simulations: int = 1000,
    seed: int | None = None,
) -> dict:
    """P de que el héroe termine con MANO ALTA (escalera o mejor).

    La medida declarada del «proyecto alto» de la puerta D: se
    completan SOLO las cartas del héroe (y las ayudas, si faltan)
    desde el mazo que queda tras retirar propias, ayudas y
    ``dead`` (las mostradas rivales y demás conocidas), y se
    cuenta la fracción de mundos donde su mejor mano legal final
    tiene rank_class <= 5 (escalera, color, full, póker o
    escalera de color — las manos altas de la enseñanza). No
    interviene ningún rival: es la fuerza bruta del proyecto,
    sellable y reproducible desde la semilla.
    """
    own = as_cards(own_cards)
    if len(own) not in (2, 3, 4):
        raise InvalidCardError(
            f"el proyecto se mide con 2, 3 o 4 cartas propias; "
            f"recibidas: {len(own)}"
        )
    comm = as_cards(community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    dead_cards = as_cards(dead)
    ensure_no_duplicates(
        own + comm + dead_cards,
        "cartas conocidas (propias + ayudas + muertas)",
    )
    if simulations < 1:
        raise InvalidCardError(f"simulations debe ser >= 1; recibido: {simulations}")
    used = set(own + comm + dead_cards)
    remaining_pairs: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in FULL_DECK if c not in used
    ]
    hero_need = 5 - len(own)
    comm_need = 3 - len(comm)
    if hero_need + comm_need > len(remaining_pairs):
        raise InvalidCardError(
            "No hay cartas suficientes en el mazo para completar "
            "al héroe y las ayudas."
        )
    own_ints = [c.treys_int for c in own]
    comm_ints_known = [c.treys_int for c in comm]

    rng = random.Random(seed)
    high = 0
    for _ in range(simulations):
        deck = remaining_pairs[:]
        rng.shuffle(deck)
        dealt = deck[: hero_need + comm_need]
        hero_own = own + tuple(c for c, _ in dealt[:hero_need])
        hero_ints = own_ints + [i for _, i in dealt[:hero_need]]
        sim_comm = comm + tuple(c for c, _ in dealt[hero_need:])
        sim_comm_ints = comm_ints_known + [t for _, t in dealt[hero_need:]]
        best = _best_from_parts(hero_own, hero_ints, sim_comm, sim_comm_ints)
        if best.rank_class <= 5:
            high += 1
    return {
        "prob_high_hand": high / simulations,
        "high_rank_class_max": 5,
        "simulations": simulations,
        "seed": seed,
    }


def rival_strong_prob(
    shown_cards: Sequence[CardLike],
    community: Sequence[CardLike] = (),
    *,
    known_dead: Sequence[CardLike] = (),
    simulations: int = 300,
    seed: int | None = None,
) -> dict:
    """P de que un rival termine con MANO FUERTE (trío o mejor).

    La mitad Monte Carlo del criterio de debilidad de la puerta
    D: el módulo de lectura estima P(calificar), pero un rival
    que muestra un par califica a menudo con dos pares — mano
    débil —; lo que lo deja «topado a apenas un par», en la
    enseñanza del Ingeniero, es que casi nunca llega a trío o
    mejor. Esta función completa SOLO al rival desde sus
    mostradas (con las muertas conocidas fuera del mazo, incluida
    la mano del héroe: muertas cruzadas exactas) y cuenta la
    fracción de mundos con rank_class <= 6 (trío, escalera,
    color, full, póker, escalera de color — todo eso califica y
    es fuerte). Complementa al índice determinista
    ``shown_strength_index`` del módulo de lectura.
    """
    shown = as_cards(tuple(shown_cards))
    if len(shown) > 5:
        raise InvalidCardError(
            f"un rival no puede mostrar más de 5 cartas; recibidas: {len(shown)}"
        )
    comm = as_cards(community)
    if len(comm) not in (0, 3):
        raise InvalidCardError(
            f"las cartas comunitarias («ayudas») son 0 o 3; "
            f"recibidas: {len(comm)}"
        )
    dead = as_cards(known_dead)
    ensure_no_duplicates(
        shown + comm + dead,
        "cartas conocidas (mostradas + ayudas + muertas)",
    )
    if simulations < 1:
        raise InvalidCardError(f"simulations debe ser >= 1; recibido: {simulations}")
    used = set(shown + comm + dead)
    remaining_pairs: list[tuple[Card, int]] = [
        (c, c.treys_int) for c in FULL_DECK if c not in used
    ]
    rival_need = 5 - len(shown)
    comm_need = 3 - len(comm)
    if rival_need + comm_need > len(remaining_pairs):
        raise InvalidCardError(
            "No hay cartas suficientes en el mazo para completar "
            "al rival y las ayudas."
        )
    shown_ints = [c.treys_int for c in shown]
    comm_ints_known = [c.treys_int for c in comm]

    rng = random.Random(seed)
    strong = 0
    for _ in range(simulations):
        deck = remaining_pairs[:]
        rng.shuffle(deck)
        dealt = deck[: rival_need + comm_need]
        rival_own = shown + tuple(c for c, _ in dealt[:rival_need])
        rival_ints = shown_ints + [i for _, i in dealt[:rival_need]]
        sim_comm = comm + tuple(c for c, _ in dealt[rival_need:])
        sim_comm_ints = comm_ints_known + [t for _, t in dealt[rival_need:]]
        best = _best_from_parts(rival_own, rival_ints, sim_comm, sim_comm_ints)
        if best.rank_class <= 6:
            strong += 1
    return {
        "prob_strong": strong / simulations,
        "strong_rank_class_max": 6,
        "simulations": simulations,
        "seed": seed,
    }


# ---------------------------------------------------------------------------
# Decisión v3: núcleo v2 + las tres puertas
# ---------------------------------------------------------------------------


def _cond_seed(seed: int | None) -> int:
    """Semilla del Monte Carlo condicionado, derivada de la del núcleo.

    Derivación declarada y determinista: la puerta no comparte el
    flujo del núcleo (sus mundos son otros), pero la decisión
    completa queda reproducible desde la semilla de la decisión.
    """
    return (int(seed or 0) * 1_000_003 + 17) % (2**31)


def _prepare_shown(
    state: MataasesDecisionState,
    rivals_shown: Sequence[Sequence[CardLike]] | None,
) -> tuple[list[tuple[Card, ...]] | None, str | None]:
    """Valida la atribución contra el estado: (mostradas, error).

    La atribución sirve solo si trae exactamente un rival por cada
    rival vivo del estado; cualquier otra cosa se declara y las
    puertas A/B no se aplican (manda el núcleo).
    """
    if rivals_shown is None:
        return None, "sin atribución: no llegaron las mostradas por rival"
    shown = [as_cards(tuple(s)) for s in rivals_shown]
    if len(shown) != state.num_opponents:
        return None, (
            f"atribución con {len(shown)} rivales contra "
            f"{state.num_opponents} rivales vivos del estado: no se aplica"
        )
    if any(len(s) > 5 for s in shown):
        return None, "un rival muestra más de 5 cartas: no se aplica"
    return shown, None


def _extra_dead(
    state: MataasesDecisionState, shown: list[tuple[Card, ...]]
) -> tuple[Card, ...]:
    """Las muertas del estado que no son mostradas atribuidas."""
    shown_set = {c for s in shown for c in s}
    return tuple(c for c in as_cards(state.known_dead) if c not in shown_set)


def decide_mataases_v3(
    state: MataasesDecisionState,
    profile: str | ProfileName | None = None,
    *,
    policy: MataasesPolicy | MataasesPolicyV2 | MataasesPolicyV3 | None = None,
    simulations: int | None = None,
    seed: int | None = 0,
    rivals_shown: Sequence[Sequence[CardLike]] | None = None,
    rival_profiles: Sequence[str] | None = None,
    team_context: bool = False,
) -> Decision:
    """Decisión de Mata Ases con el cerebro v3.

    El núcleo es EXACTAMENTE el de la v2 (se delega en
    :func:`decide_mataases_v2` con la misma política, presupuesto y
    semilla). Encima, según los interruptores de la política v3:

    - C (``hard_bare_aces_enabled``): un CALL de calle final cuya
      mejor mano legal es exactamente un par de ases se vuelve
      FOLD. Se evalúa primero: es una regla dura, no una estimación.
    - A (``cond_call_enabled``): un CALL de calle final se sostiene
      solo si la equity condicionada (con el descuento de
      calificación del núcleo) cubre la barra actual de
      continuación (pot odds + margen). Si no: FOLD.
    - B (``cond_raise_enabled``): un RAISE por valor de calle
      tardía (4 o 5 propias) se sostiene solo si la equity
      condicionada cubre la barra de raise/apuesta que el núcleo
      aplicó. Si no: se degrada a CALL (con apuesta enfrente) o a
      CHECK (sin ella).

    Con los tres interruptores apagados devuelve la decisión del
    núcleo SIN TOCARLA (identidad bit a bit con la v2, incluida la
    explicación). Con alguno encendido, la explicación gana la
    clave ``v3`` con el sello completo: parámetros del modelo de
    supervivencia, si cada puerta se evaluó, la equity condicionada
    y la barra cuando se calculó, y el cambio aplicado si lo hubo.

    Sin política explícita, la resolución por perfil (o el perfil
    por defecto) devuelve el PRESET VIGENTE: desde la adopción del
    2026-11-16, el conjunto ABC encendido. Una política v2 o v3
    pasada explícitamente se respeta tal cual (envolver una v2 con
    :func:`_as_v3` no enciende nada: es la vía de laboratorio).
    """
    pol, _label = _resolve_v3_policy(profile, policy)
    decision = decide_mataases_v2(
        state, policy=pol, simulations=simulations, seed=seed
    )
    if not (
        pol.cond_call_enabled
        or pol.cond_raise_enabled
        or pol.hard_bare_aces_enabled
        or pol.draw_enabled
        or (pol.profile_roca_call_enabled and pol.profile_roca_call_margin > 0)
    ):
        return decision

    expl = decision.explanation
    n_own = len(state.own_cards)
    shown, shown_error = _prepare_shown(state, rivals_shown)
    seal: dict = {
        "layer": "v3",
        "switches": {
            "cond_call": bool(pol.cond_call_enabled),
            "cond_raise": bool(pol.cond_raise_enabled),
            "hard_bare_aces": bool(pol.hard_bare_aces_enabled),
            "draw": bool(pol.draw_enabled),
            "profile_roca_call": bool(
                pol.profile_roca_call_enabled
                and pol.profile_roca_call_margin > 0
            ),
        },
        "survival_unqualified": float(pol.cond_survival_unqualified),
        "cond_simulations": int(pol.cond_simulations),
        "attribution": (
            "ok" if shown is not None else f"no aplicada: {shown_error}"
        ),
        "A": {"evaluated": False, "changed": False, "reason": ""},
        "B": {"evaluated": False, "changed": False, "reason": ""},
        "C": {"evaluated": False, "changed": False, "reason": ""},
        "D": {"evaluated": False, "changed": False, "reason": ""},
        "E": {"evaluated": False, "changed": False, "reason": ""},
    }

    def conditioned() -> dict:
        assert shown is not None
        return simulate_mataases_conditioned(
            state.own_cards,
            community=state.community,
            rivals_shown=shown,
            extra_dead=_extra_dead(state, shown),
            survival_unqualified=pol.cond_survival_unqualified,
            simulations=pol.cond_simulations,
            seed=_cond_seed(seed),
        )

    def adjusted_conditioned(sim: dict) -> tuple[float, float]:
        """La equity condicionada con el descuento de calificación
        del núcleo (misma fórmula y mismo peso de la calle)."""
        weight = float(expl["qualify_penalty_weight"])
        factor = 1.0 - weight * (1.0 - float(sim["prob_qualify_hero"]))
        return float(sim["equity"]) * factor, factor

    def change(action: Action, amount: float, note: str) -> Decision:
        expl["v3"] = seal
        expl["all_in"] = amount > 0 and amount >= float(state.hero_stack)
        expl["reason"] = f"{expl.get('reason', '')} [v3: {note}]"
        return Decision(action=action, amount=float(amount), explanation=expl)

    # --- Puerta C: regla dura del par de ases pelón ----------------
    if pol.hard_bare_aces_enabled:
        c_info = seal["C"]
        if decision.action != Action.CALL:
            c_info["reason"] = "la decisión no es un pago"
        elif n_own != 5:
            c_info["reason"] = "la regla es solo de calle final (5 propias)"
        else:
            current = expl.get("current_hand")
            if not current:
                c_info["reason"] = "la mano actual no está determinada"
            elif current.get("qualifying") and current.get("rank_class") == 8:
                c_info.update(
                    {
                        "evaluated": True,
                        "changed": True,
                        "hand_class": current.get("hand_class"),
                        "reason": (
                            "la mejor mano legal es exactamente un par "
                            "de ases (la calificación mínima): la regla "
                            "dura retira el pago"
                        ),
                    }
                )
                seal["C"] = c_info
                return change(
                    Action.FOLD,
                    0.0,
                    "regla dura de calle final: no se paga con par de "
                    "ases pelón (la calificación mínima exacta).",
                )
            else:
                c_info.update(
                    {
                        "evaluated": True,
                        "hand_class": current.get("hand_class"),
                        "reason": "la mejor mano no es la calificación mínima exacta",
                    }
                )

    # --- Puerta A: equity condicionada para pagar en calle final --
    if pol.cond_call_enabled:
        a_info = seal["A"]
        if decision.action != Action.CALL:
            a_info["reason"] = "la decisión no es un pago"
        elif n_own != 5:
            a_info["reason"] = "la puerta es solo de calle final (5 propias)"
        elif shown is None:
            a_info["reason"] = shown_error or "sin atribución"
        else:
            sim = conditioned()
            adj, factor = adjusted_conditioned(sim)
            margin = float(pol.cond_call_margin)
            threshold = float(expl["continue_threshold"]) + margin
            if margin:
                # Con margen 0.0 el sello queda bit a bit el de
                # siempre; el margen solo se sella cuando existe.
                a_info["margin"] = margin
            a_info.update(
                {
                    "evaluated": True,
                    "equity_conditioned": float(sim["equity"]),
                    "adjusted_conditioned": adj,
                    "qualify_factor_conditioned": factor,
                    "prob_qualify_hero_conditioned": float(
                        sim["prob_qualify_hero"]
                    ),
                    "prob_no_rival_qualifies": float(
                        sim["prob_no_rival_qualifies"]
                    ),
                    "effective_simulations": float(sim["effective_simulations"]),
                    "threshold": threshold,
                }
            )
            if adj < threshold:
                a_info["changed"] = True
                a_info["reason"] = (
                    f"la equity condicionada ajustada {adj:.3f} no "
                    f"cubre la barra de continuación {threshold:.3f}: "
                    "el pago se retira"
                )
                seal["A"] = a_info
                return change(
                    Action.FOLD,
                    0.0,
                    "equity condicionada de calle final "
                    f"{adj:.3f} < barra {threshold:.3f} (pot odds + "
                    "margen"
                    + (
                        f" del núcleo + margen adicional {margin:.3f}"
                        if margin
                        else ""
                    )
                    + ", sobre equity contra rangos seleccionados "
                    "y no contra manos al azar): fold.",
                )
            a_info["reason"] = (
                f"la equity condicionada ajustada {adj:.3f} cubre la "
                f"barra {threshold:.3f}: el pago se sostiene"
            )

    # --- Puerta E: pago final contra ROCA en equipo (§16) --------
    if pol.profile_roca_call_enabled and pol.profile_roca_call_margin > 0:
        e_info = seal["E"]
        e_info["margin"] = float(pol.profile_roca_call_margin)
        e_info["team_context"] = bool(team_context)
        if decision.action != Action.CALL:
            e_info["reason"] = "la decisión no es un pago"
        elif n_own != 5:
            e_info["reason"] = "la puerta es solo de calle final (5 propias)"
        elif not team_context:
            e_info["reason"] = (
                "la fuga medida es solo de la configuración de "
                "equipo: en solo la puerta no se aplica"
            )
        elif shown is None:
            e_info["reason"] = shown_error or "sin atribución"
        elif rival_profiles is None:
            e_info["reason"] = (
                "sin etiquetas de perfil del arnés: la puerta no "
                "se aplica (limitación declarada del banco)"
            )
        elif len(rival_profiles) != state.num_opponents:
            e_info["reason"] = (
                f"etiquetas con {len(rival_profiles)} rivales contra "
                f"{state.num_opponents} rivales vivos del estado: no se aplica"
            )
        elif "ROCA_MA" not in [str(p).strip().upper() for p in rival_profiles]:
            e_info["reason"] = "ningún rival vivo atribuido es ROCA_MA"
        else:
            sim = conditioned()
            adj, factor = adjusted_conditioned(sim)
            threshold = float(expl["continue_threshold"]) + float(
                pol.profile_roca_call_margin
            )
            e_info.update(
                {
                    "evaluated": True,
                    "equity_conditioned": float(sim["equity"]),
                    "adjusted_conditioned": adj,
                    "qualify_factor_conditioned": factor,
                    "prob_qualify_hero_conditioned": float(
                        sim["prob_qualify_hero"]
                    ),
                    "prob_no_rival_qualifies": float(
                        sim["prob_no_rival_qualifies"]
                    ),
                    "effective_simulations": float(sim["effective_simulations"]),
                    "threshold": threshold,
                    "base_threshold": float(expl["continue_threshold"]),
                }
            )
            if adj < threshold:
                e_info["changed"] = True
                e_info["reason"] = (
                    f"pago final contra ROCA_MA en equipo: la equity "
                    f"condicionada ajustada {adj:.3f} no cubre la barra "
                    f"endurecida {threshold:.3f} (barra de continuación "
                    f"+ margen por perfil {pol.profile_roca_call_margin:.2f}): "
                    "el pago se retira"
                )
                seal["E"] = e_info
                return change(
                    Action.FOLD,
                    0.0,
                    "adaptación por perfil (§16): equity condicionada "
                    f"{adj:.3f} < barra endurecida contra ROCA en equipo "
                    f"{threshold:.3f}: fold.",
                )
            e_info["reason"] = (
                f"la equity condicionada ajustada {adj:.3f} cubre la "
                f"barra endurecida {threshold:.3f}: el pago se sostiene"
            )

    # --- Puerta B: equity condicionada para subir por valor -------
    if pol.cond_raise_enabled:
        b_info = seal["B"]
        if decision.action != Action.RAISE:
            b_info["reason"] = "la decisión no es una subida por valor"
        elif n_own not in (4, 5):
            b_info["reason"] = "la puerta es solo de calles tardías (4 o 5 propias)"
        elif shown is None:
            b_info["reason"] = shown_error or "sin atribución"
        else:
            sim = conditioned()
            adj, factor = adjusted_conditioned(sim)
            if float(state.to_call) > 0:
                bar = float(expl["raise_threshold"])
                bar_name = "umbral de raise"
            else:
                bar = float(expl["bet_threshold"])
                bar_name = "umbral de apuesta por valor"
            b_info.update(
                {
                    "evaluated": True,
                    "equity_conditioned": float(sim["equity"]),
                    "adjusted_conditioned": adj,
                    "qualify_factor_conditioned": factor,
                    "prob_qualify_hero_conditioned": float(
                        sim["prob_qualify_hero"]
                    ),
                    "prob_no_rival_qualifies": float(
                        sim["prob_no_rival_qualifies"]
                    ),
                    "effective_simulations": float(sim["effective_simulations"]),
                    "threshold": bar,
                    "threshold_kind": bar_name,
                }
            )
            if adj < bar:
                b_info["changed"] = True
                if float(state.to_call) > 0:
                    call_amount = float(expl["no_limit"]["call_amount"])
                    b_info["reason"] = (
                        f"la equity condicionada ajustada {adj:.3f} no "
                        f"cubre el {bar_name} {bar:.3f}: la subida se "
                        "degrada a pago"
                    )
                    seal["B"] = b_info
                    return change(
                        Action.CALL,
                        call_amount,
                        "equity condicionada "
                        f"{adj:.3f} < {bar_name} {bar:.3f}: la subida "
                        "por valor se degrada a call.",
                    )
                b_info["reason"] = (
                    f"la equity condicionada ajustada {adj:.3f} no "
                    f"cubre el {bar_name} {bar:.3f}: la apuesta se retira"
                )
                seal["B"] = b_info
                return change(
                    Action.CHECK,
                    0.0,
                    "equity condicionada "
                    f"{adj:.3f} < {bar_name} {bar:.3f}: la apuesta "
                    "por valor se retira (check).",
                )
            b_info["reason"] = (
                f"la equity condicionada ajustada {adj:.3f} cubre el "
                f"{bar_name} {bar:.3f}: la subida se sostiene"
            )

    # --- Puerta D: proyecto alto contra rivales débiles -----------
    if pol.draw_enabled:
        d_info = seal["D"]
        if decision.action != Action.FOLD:
            d_info["reason"] = "la decisión no es una retirada"
        elif float(state.to_call) <= 0:
            d_info["reason"] = "sin apuesta enfrente no hay pago que rescatar"
        elif n_own not in (3, 4):
            d_info["reason"] = "la puerta es de calles intermedias (3 o 4 propias)"
        elif shown is None:
            d_info["reason"] = shown_error or "sin atribución"
        else:
            d_info["considered"] = True
            d_info["strong_weight"] = float(pol.draw_strong_weight)
            extra = _extra_dead(state, shown)
            all_dead = tuple(c for s in shown for c in s) + extra
            rivals_info: list[dict] = []
            all_weak = True
            for i, s in enumerate(shown):
                strength = float(shown_strength_index(s))
                others_dead = tuple(
                    c for j, sj in enumerate(shown) if j != i for c in sj
                )
                est = rival_strong_prob(
                    s,
                    community=state.community,
                    known_dead=tuple(state.own_cards) + others_dead + extra,
                    simulations=int(pol.draw_read_simulations),
                    seed=(_cond_seed(seed) + 31 * (i + 1)) % (2**31),
                )
                p_strong = float(est["prob_strong"])
                weak = (
                    strength <= float(pol.draw_weak_strength_max)
                    and p_strong <= float(pol.draw_weak_strong_max)
                )
                rivals_info.append(
                    {
                        "strength_index": strength,
                        "prob_strong": p_strong,
                        "weak": weak,
                    }
                )
                all_weak = all_weak and weak
            d_info["rivals"] = rivals_info
            if not all_weak:
                d_info["reason"] = (
                    "no todos los rivales vivos muestran debilidad "
                    "(alguno supera el índice de fuerza mostrada o "
                    "la P(mano fuerte) declarados)"
                )
            else:
                draw = hero_high_draw_prob(
                    state.own_cards,
                    community=state.community,
                    dead=all_dead,
                    simulations=int(pol.cond_simulations),
                    seed=(_cond_seed(seed) + 104_729) % (2**31),
                )
                d_info["draw_high_prob"] = float(draw["prob_high_hand"])
                if float(draw["prob_high_hand"]) < float(pol.draw_high_prob_min):
                    d_info["reason"] = (
                        "el héroe no trae proyecto a mano alta "
                        f"declarado (P = {draw['prob_high_hand']:.3f} "
                        f"< {pol.draw_high_prob_min:.2f})"
                    )
                else:
                    sim = simulate_mataases_capped(
                        state.own_cards,
                        community=state.community,
                        rivals_shown=shown,
                        extra_dead=extra,
                        strong_weight=pol.draw_strong_weight,
                        simulations=int(pol.cond_simulations),
                        seed=(_cond_seed(seed) + 209_759) % (2**31),
                    )
                    adj, factor = adjusted_conditioned(sim)
                    threshold = float(expl["continue_threshold"])
                    d_info.update(
                        {
                            "evaluated": True,
                            "equity_capped": float(sim["equity"]),
                            "adjusted_capped": adj,
                            "qualify_factor_capped": factor,
                            "prob_qualify_hero_capped": float(
                                sim["prob_qualify_hero"]
                            ),
                            "effective_simulations": float(
                                sim["effective_simulations"]
                            ),
                            "threshold": threshold,
                        }
                    )
                    if adj >= threshold:
                        call_amount = float(expl["no_limit"]["call_amount"])
                        d_info["changed"] = True
                        d_info["reason"] = (
                            f"proyecto alto (P = {draw['prob_high_hand']:.3f}) "
                            "contra rivales topados: la equity contra "
                            f"rangos topados ajustada {adj:.3f} cubre la "
                            f"barra {threshold:.3f}: la retirada se "
                            "rescata a pago"
                        )
                        seal["D"] = d_info
                        return change(
                            Action.CALL,
                            call_amount,
                            "proyecto alto contra rivales visiblemente "
                            "débiles: equity contra rangos topados "
                            f"{adj:.3f} >= barra {threshold:.3f} "
                            "(la equity contra azar no la cubría): call.",
                        )
                    d_info["reason"] = (
                        "ni contra rangos topados la equity ajustada "
                        f"{adj:.3f} cubre la barra {threshold:.3f}: la "
                        "retirada se sostiene"
                    )

    expl["v3"] = seal
    return decision


# ---------------------------------------------------------------------------
# Adaptadores de mesa (protocolo SeatView)
# ---------------------------------------------------------------------------


class MataasesBrainPolicyV3(MataasesBrainPolicy):
    """Adaptador de mesa del cerebro v3: la v2 + las tres puertas.

    Hereda el adaptador de la v2 (traducción de vista y
    visibilidad) y sobrescribe la decisión y el voto: la decisión
    llama a :func:`decide_mataases_v3` con la política v3 y con la
    atribución que le alimenta ``shown_store`` (un almacén con la
    interfaz de ``RivalShows`` de la capa de equipo:
    ``active_shown(exclude=...)`` -> asiento -> cartas boca arriba).
    ``exclude_seats`` son los asientos que NO son rivales (el
    propio héroe y, en equipo, los socios). La disciplina de
    semillas es la del adaptador v2: un sorteo del RNG propio por
    decisión, del que la semilla condicionada se deriva.

    Si el almacén no trae exactamente un rival por cada rival vivo
    del estado, la atribución se declara fallida en ``v3_stats`` y
    las puertas A/B no se aplican en esa decisión (C sí: no la
    necesita). ``v3_stats`` es conteo de solo observación: la
    decisión no depende de él.

    Sin política explícita, el adaptador nace con el PRESET
    VIGENTE del perfil resuelto (:data:`MATA_PROFILES_V3`): desde
    la adopción del 2026-11-16, el conjunto ABC encendido.
    """

    def __init__(
        self,
        profile: str | ProfileName | None = None,
        *,
        policy: MataasesPolicyV3 | None = None,
        simulations: int | None = None,
        seed: int | None = 0,
        shown_store=None,
        exclude_seats: Sequence[int] = (),
        rival_profiles_by_seat: Mapping[int, str] | None = None,
        team_context: bool = False,
    ) -> None:
        super().__init__(profile, version=2, simulations=simulations, seed=seed)
        self._policy_v3 = (
            policy
            if policy is not None
            else MATA_PROFILES_V3[self._profile_label]
        )
        self._shown_store = shown_store
        self._exclude_seats = frozenset(int(s) for s in exclude_seats)
        # Puerta E (§16): etiquetas de perfil por asiento que
        # pasa EL ARNÉS (quien sienta a los rivales en el banco)
        # y si este asiento decide en configuración de equipo.
        # Sin etiquetas, la puerta E no se aplica (declarado).
        self._rival_profiles_by_seat = (
            {int(s): str(p) for s, p in rival_profiles_by_seat.items()}
            if rival_profiles_by_seat is not None
            else None
        )
        self._team_context = bool(team_context)
        switches = "".join(
            letter
            for letter, on in (
                ("A", self._policy_v3.cond_call_enabled),
                ("B", self._policy_v3.cond_raise_enabled),
                ("C", self._policy_v3.hard_bare_aces_enabled),
                ("D", self._policy_v3.draw_enabled),
                (
                    "E",
                    self._policy_v3.profile_roca_call_enabled
                    and self._policy_v3.profile_roca_call_margin > 0,
                ),
            )
            if on
        )
        self.name = (
            f"cerebro_v3_{self._profile_label.lower()}"
            f"_{switches if switches else 'base'}"
        )
        self.v3_stats: dict = {
            "decisions": 0,
            "shown_ok": 0,
            "shown_missing": 0,
            "shown_mismatch": 0,
            "cond_computed": 0,
            "a_folded": 0,
            "b_downgraded": 0,
            "c_folded": 0,
            "d_considered": 0,
            "d_rescued": 0,
            "e_evaluated": 0,
            "e_folded": 0,
        }

    def wants_split(self, view) -> bool:
        """Voto de reparto con la política V3 de este adaptador.

        El adaptador v2 vota con la política v2 de su perfil
        (``MataasesBrainPolicy.wants_split``); este adaptador
        vota con SU política v3 (el ``wants_split`` de
        ``mataases_brain`` con ``self._policy_v3``), para que los
        campos del voto de la política v3
        (``split_margin_fraction`` y compañía) sean los que
        mandan. Es el port del override de plo6-engine
        (``MataasesBrainPolicyV3.wants_split`` de ese repo) con la
        disciplina de semillas A-186 de paquete2: la MISMA
        expresión de semilla que el método v2 de este paquete
        (``semilla_decision`` con dominio
        «mataases-voto-cerebro»). Sin este override, el voto del
        adaptador v3 salía de la política v2 y cualquier perilla
        v3 del voto era una perilla muerta — así anuló en
        silencio el brazo VCAND de la remedición A-186 en
        paquete2 (dictamen:
        ``docs/frente_doble_board_deudas_2026-12-23.md``).

        IDENTIDAD con los presets vigentes: los presets v3 se
        construyen con :func:`_as_v3` desde los v2 moviendo solo
        las puertas, así que los campos del voto coinciden campo
        a campo entre el preset v2 y el v3 del mismo perfil
        (márgenes incluidos: SEGURO +0.05, EQUILIBRADO 0.0,
        AGRESIVO −0.05) y el voto es bit a bit el histórico.
        Probado en ``tests/test_higiene_doble_board_voto.py``.
        """
        return _wants_split_con_politica(
            view,
            policy=self._policy_v3,
            seed=semilla_decision(
                self._seed_base,
                getattr(view, "hand_no", 0),
                "voto",
                view.seat,
                0,
                dominio="mataases-voto-cerebro",
            ),
        )

    def decision_from_state(
        self, state: MataasesDecisionState, *, seed: int | None = None
    ) -> Decision:
        if seed is None:
            seed = mezclar_semilla(
                self._seed_base, state, dominio="mataases-cerebro-estado")
        shown: list[tuple[Card, ...]] | None = None
        profiles: list[str] | None = None
        if self._shown_store is not None:
            by_seat = self._shown_store.active_shown(exclude=self._exclude_seats)
            lst = [by_seat[s] for s in sorted(by_seat)]
            if len(lst) == state.num_opponents:
                shown = lst
                self.v3_stats["shown_ok"] += 1
                if self._rival_profiles_by_seat is not None:
                    aligned = [
                        self._rival_profiles_by_seat.get(s)
                        for s in sorted(by_seat)
                    ]
                    if all(p is not None for p in aligned):
                        profiles = [str(p) for p in aligned]
            elif not lst:
                self.v3_stats["shown_missing"] += 1
            else:
                self.v3_stats["shown_mismatch"] += 1
        decision = decide_mataases_v3(
            state,
            policy=self._policy_v3,
            simulations=self._simulations,
            seed=seed,
            rivals_shown=shown,
            rival_profiles=profiles,
            team_context=self._team_context,
        )
        self.v3_stats["decisions"] += 1
        seal = decision.explanation.get("v3") if decision.explanation else None
        if seal:
            if seal["A"].get("evaluated") or seal["B"].get("evaluated"):
                self.v3_stats["cond_computed"] += 1
            if seal["A"].get("changed"):
                self.v3_stats["a_folded"] += 1
            if seal["B"].get("changed"):
                self.v3_stats["b_downgraded"] += 1
            if seal["C"].get("changed"):
                self.v3_stats["c_folded"] += 1
            if seal["D"].get("considered"):
                self.v3_stats["d_considered"] += 1
            if seal["D"].get("changed"):
                self.v3_stats["d_rescued"] += 1
            if seal.get("E", {}).get("evaluated"):
                self.v3_stats["e_evaluated"] += 1
            if seal.get("E", {}).get("changed"):
                self.v3_stats["e_folded"] += 1
        return decision


class TeamSeatPolicyV3(TeamSeatPolicy):
    """Un asiento del equipo con el cerebro v3 bajo la capa de equipo.

    La capa de equipo (``mataases_team``, SIN tocar) transforma el
    estado (socios fuera del campo, sus cartas como muertas) y este
    adaptador decide ese estado con el cerebro v3: se construye la
    ``TeamSeatPolicy`` de siempre y se le sustituye el cerebro por
    :class:`MataasesBrainPolicyV3`, alimentado con el almacén de
    mostradas y excluyendo a todo el equipo de la atribución. La
    candidata de lectura de la capa NO se usa aquí (``rival_shows``
    queda en None): las puertas v3 son el único añadido, para que
    el banco mida solo su efecto.

    Sin ``policy_v3`` explícita, el asiento nace con el PRESET
    VIGENTE del perfil (o el perfil por defecto): desde la
    adopción del 2026-11-16, el conjunto ABC encendido.
    """

    def __init__(
        self,
        seat: int,
        config,
        shared,
        *,
        policy_v3: MataasesPolicyV3 | None = None,
        profile: str | ProfileName | None = None,
        simulations: int | None = None,
        seed: int | None = 0,
        shown_store=None,
        rival_profiles_by_seat: Mapping[int, str] | None = None,
    ) -> None:
        if policy_v3 is None:
            policy_v3 = get_mata_profile_v3(
                profile if profile is not None else DEFAULT_MATA_PROFILE
            )
        super().__init__(
            seat,
            config,
            shared,
            profile=profile,
            version=2,
            simulations=simulations,
            seed=seed,
            rival_shows=None,
        )
        self._brain = MataasesBrainPolicyV3(
            profile,
            policy=policy_v3,
            simulations=simulations,
            seed=seed,
            shown_store=shown_store,
            exclude_seats=frozenset(config.team_seats),
            rival_profiles_by_seat=rival_profiles_by_seat,
            team_context=True,
        )
        self.name = f"equipo_{self._brain.name}_asiento{seat}"

    @property
    def v3_stats(self) -> dict:
        return self._brain.v3_stats
