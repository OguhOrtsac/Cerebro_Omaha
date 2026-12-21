"""Capa de equipo de Mata Ases v1: SOLO información compartida.

Cuando 2 o 3 asientos de la mesa son del equipo, cada héroe decide
conociendo las cartas de sus socios: la carta oculta de cada socio
es conocida por el equipo y TODAS las cartas del equipo (visibles y
ocultas) cuentan como muertas en la equity de cada héroe. Es el
mismo principio que la Fase B de doble board en Omaha, donde el
efecto que firmó en banco fue exactamente ese — información
compartida — y nada más.

Lo que esta capa NO hace, deliberadamente:

- Ninguna regla de coordinación: no cede botes, no protege al
  socio, no manda señales, no suaviza apuestas entre socios. Cada
  héroe sigue decidiendo SU mano con SU equity; lo único que cambia
  es la información con la que la calcula. (Si al medir aparecen
  candidatas de coordinación, se documentan como candidatas sin
  activar; ver docs/mataases_cerebro_v2.md.)
- No modela las manos parciales de los socios como manos rivales:
  el socio sale del campo aleatorio del simulador (sus cartas ya se
  conocen, no se le reparten cartas al azar) y sus cartas entran
  como muertas. La equity resultante es «mi mano contra los rivales
  verdaderos, con todo lo del equipo fuera del mazo».

Activación: por configuración (:class:`MataasesTeamConfig` con los
asientos del equipo). Con la capa apagada, o si el héroe no es del
equipo, o si no queda ningún socio activo, el estado que llega al
cerebro es IDÉNTICO al del héroe solo (la función devuelve el mismo
objeto). Caso esquina declarado: si al descontar a los socios no
queda ningún rival verdadero, la capa tampoco se aplica — sin
rivales no hay equity que recalcular y el héroe decide como solo
frente a sus socios.

LA CANDIDATA DE LECTURA (frente de lectura por rival, 2026-11-15):
sobre la información compartida se monta UNA candidata de decisión
conmutable, APAGADA por defecto (``read_enabled=False``): usar la
lectura por rival de ``mataases_read`` —la P(calificar) de cada
rival según SUS cartas mostradas— para endurecer el pago cuando un
rival concreto muestra mucha fuerza de calificación, y aflojarlo
un poco cuando ningún rival muestra fuerza y el equipo bloquea
ases. No es coordinación entre socios: es el héroe decidiendo SU
mano con información pública atribuida por rival más las cartas
del equipo. Vive en :func:`apply_read_candidate` y solo se adopta
si su banco pareado firma (docs/mataases_lectura.md); sin firma
queda apagada y declarada.

Todo es cálculo local sobre datos: no se conecta a ninguna sala.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Collection, Mapping, Sequence

from .brain import Action, Decision, ProfileName
from .cards import Card, CardLike, InvalidCardError, as_cards
from .mataases_brain import (
    MataasesBrainPolicy,
    MataasesDecisionState,
    decide_mataases,
    decide_mataases_v2,
)
from .mataases_read import estimate_rival_qualify
from .semillas import semilla_desde_vista


@dataclass(frozen=True)
class PartnerInfo:
    """Las cartas conocidas de un socio (las ve todo el equipo).

    ``cards``: TODAS las cartas del socio conocidas en este momento
    (sus visibles y su oculta). ``down``: su carta oculta — la pieza
    privada que el resto de la mesa no conoce y el equipo sí.
    """

    seat: int
    cards: tuple[Card, ...]
    down: Card


@dataclass(frozen=True)
class MataasesTeamConfig:
    """Configuración de la capa de equipo.

    ``team_seats``: los asientos del equipo (2 o 3 en el uso real;
    la capa admite el conjunto que se le declare). ``enabled``:
    con False la capa está apagada y todo héroe decide como solo.

    Los campos ``read_*`` son la CANDIDATA DE LECTURA por rival
    (apagada por defecto; ver :func:`apply_read_candidate`):

    - ``read_enabled``: el interruptor. En False, la candidata no
      se calcula ni toca ninguna decisión (identidad exacta).
    - ``read_simulations``: presupuesto Monte Carlo por rival al
      estimar su P(calificar) desde sus cartas mostradas.
    - ``read_harden_threshold`` / ``read_harden_margin``: si algún
      rival activo muestra P(calificar) >= el umbral, el pago se
      endurece: para seguir pagando, la equity ajustada del héroe
      debe cubrir pot odds + margen + ``read_harden_margin`` (si
      no, el CALL se vuelve FOLD).
    - ``read_soft_threshold`` / ``read_soften_margin`` /
      ``read_soften_min_aces_blocked``: si NINGÚN rival activo
      muestra P(calificar) por encima del umbral suave Y el equipo
      (héroe + socios) tiene al menos esa cantidad de ases en la
      mano (ases bloqueados: no pueden emparejar a nadie), el pago
      se afloja: basta cubrir pot odds + margen −
      ``read_soften_margin`` (un FOLD dentro de esa banda se
      vuelve CALL). La regla dura de mano muerta manda siempre:
      la candidata jamás resucita una mano que no califica.
    """

    team_seats: frozenset[int] = frozenset()
    enabled: bool = True
    # Candidata de lectura por rival (APAGADA por defecto).
    read_enabled: bool = False
    read_simulations: int = 300
    read_harden_threshold: float = 0.75
    read_harden_margin: float = 0.06
    read_soft_threshold: float = 0.35
    read_soften_margin: float = 0.03
    read_soften_min_aces_blocked: int = 2


def build_team_state(
    base_state: MataasesDecisionState,
    *,
    hero_seat: int,
    config: MataasesTeamConfig,
    partners: Mapping[int, PartnerInfo],
    active_seats: Collection[int],
) -> tuple[MataasesDecisionState, dict]:
    """Transforma el estado del héroe solo en su estado con equipo.

    Devuelve ``(estado, info)``. Si la capa no aplica (apagada,
    héroe fuera del equipo, ningún socio activo, o ningún rival
    verdadero tras descontar a los socios), ``estado`` es el MISMO
    objeto ``base_state`` e ``info["team_applied"]`` es False con la
    razón. Si aplica:

    - ``num_opponents`` baja en el número de socios activos: el
      socio no es un rival de cartas al azar, su mano se conoce.
      (Supuesto declarado: el ``num_opponents`` del estado base
      cuenta a TODOS los demás asientos activos, socios incluidos,
      como hace la SeatView de la mesa.)
    - ``known_dead`` gana TODAS las cartas de los socios activos
      (visibles y ocultas), sin duplicar las que ya viajaban (las
      visibles del socio ya son públicas y suelen venir en el
      estado base). Las cartas del equipo van PRIMERO en la lista:
      si el mazo no alcanza para el simulador, el recorte sacrifica
      antes las muertas públicas que las del equipo.
    """
    info: dict = {
        "team_applied": False,
        "hero_seat": hero_seat,
        "partners_counted": [],
        "partner_cards_added": 0,
        "rivals": base_state.num_opponents,
        "reason": "",
    }
    if not config.enabled:
        info["reason"] = "capa de equipo apagada por configuración"
        return base_state, info
    if hero_seat not in config.team_seats:
        info["reason"] = "el héroe no pertenece al equipo declarado"
        return base_state, info

    active = set(active_seats)
    counted: list[PartnerInfo] = []
    for seat in sorted(config.team_seats):
        if seat == hero_seat or seat not in active:
            continue
        partner = partners.get(seat)
        if partner is not None:
            counted.append(partner)
    if not counted:
        info["reason"] = "ningún socio activo en la mano"
        return base_state, info

    rivals = base_state.num_opponents - len(counted)
    if rivals < 1:
        info["reason"] = (
            "sin rivales verdaderos tras descontar a los socios: "
            "la capa no se aplica y el héroe decide como solo"
        )
        return base_state, info

    own = as_cards(tuple(base_state.own_cards))
    comm = as_cards(tuple(base_state.community))
    base_dead = as_cards(tuple(base_state.known_dead))
    reserved = set(own) | set(comm)
    seen = set(base_dead)
    team_cards: list[Card] = []
    for partner in counted:
        for card in partner.cards:
            if card in reserved or card in seen:
                # Ya viaja como pública, o colisiona con propias/ayudas
                # (error del alimentador): no se duplica; queda la
                # primera aparición y el conteo lo declara abajo.
                continue
            seen.add(card)
            team_cards.append(card)
    merged = tuple(team_cards) + tuple(base_dead)

    # Presupuesto del mazo para el simulador con los rivales reales:
    # si sobran muertas, se recorta por el final (las públicas).
    needed = (5 - len(own)) + rivals * 5 + (3 - len(comm))
    budget = 52 - len(own) - len(comm) - needed
    trimmed = merged[: max(0, budget)]
    info.update(
        {
            "team_applied": True,
            "partners_counted": [p.seat for p in counted],
            "partner_cards_added": len(team_cards),
            "dead_trimmed": len(merged) - len(trimmed),
            "rivals": rivals,
            "reason": (
                f"información compartida: {len(counted)} socio(s) fuera "
                f"del campo aleatorio y {len(team_cards)} carta(s) del "
                "equipo como muertas (incluidas las ocultas)"
            ),
        }
    )
    new_state = replace(base_state, known_dead=trimmed, num_opponents=rivals)
    return new_state, info


# ---------------------------------------------------------------------------
# Candidata de lectura por rival (conmutable, APAGADA por defecto)
# ---------------------------------------------------------------------------


class RivalShows:
    """Lo que la mesa muestra de cada rival, alimentado por quien reparte.

    Canal gemelo de :class:`SharedHands`, pero para la información
    PÚBLICA atribuida: las cartas boca arriba de cada asiento y si
    sigue activo en la mano. La capa de equipo lo usa solo si la
    candidata de lectura está encendida. Quien corre la mesa lo
    alimenta en cada decisión (``set_shown`` con las visibles del
    asiento en ese instante) y lo limpia al abrir cada mano
    (``clear``): ninguna lectura cruza de una mano a otra.
    """

    def __init__(self) -> None:
        self._shown: dict[int, tuple[Card, ...]] = {}
        self._active: set[int] = set()

    def clear(self) -> None:
        self._shown.clear()
        self._active.clear()

    def set_shown(
        self,
        seat: int,
        shown_cards: Sequence[CardLike],
        *,
        active: bool = True,
    ) -> None:
        self._shown[int(seat)] = as_cards(tuple(shown_cards))
        if active:
            self._active.add(int(seat))
        else:
            self._active.discard(int(seat))

    def set_active(self, seat: int, active: bool) -> None:
        if active:
            self._active.add(int(seat))
        else:
            self._active.discard(int(seat))

    def shown(self, seat: int) -> tuple[Card, ...] | None:
        return self._shown.get(int(seat))

    def active_shown(
        self, exclude: Collection[int] = ()
    ) -> dict[int, tuple[Card, ...]]:
        """Asiento -> cartas mostradas, solo activos y no excluidos."""
        excluded = set(exclude)
        return {
            seat: cards
            for seat, cards in sorted(self._shown.items())
            if seat in self._active and seat not in excluded
        }


def apply_read_candidate(
    decision: Decision,
    state: MataasesDecisionState,
    *,
    config: MataasesTeamConfig,
    rival_shown: Mapping[int, Sequence[CardLike]],
    team_cards: Sequence[CardLike],
    seed: int | None = 0,
) -> tuple[Decision, dict]:
    """Aplica (o no) la candidata de lectura sobre una decisión ya tomada.

    Devuelve ``(decisión, info)``: la MISMA decisión si la
    candidata no cambia nada, u otra con la acción ajustada y la
    explicación ampliada. La candidata solo gobierna decisiones de
    CONTINUACIÓN frente a una apuesta (CALL o FOLD con
    ``to_call > 0``); no toca checks, apuestas ni subidas, y jamás
    toca una mano muerta (la regla dura del cerebro manda).

    La lectura: para cada rival activo se estima su P(calificar)
    desde SUS cartas mostradas con :func:`estimate_rival_qualify`,
    con todo lo demás conocido como muerta (propias, ayudas, las
    mostradas de los otros y las cartas del equipo que ya viajan
    en el ``known_dead`` del estado). Con ``pmax`` = la mayor
    P(calificar) rival:

    - ENDURECER: decisión CALL y ``pmax >= read_harden_threshold``
      y la equity ajustada no cubre el umbral endurecido
      (pot odds + margen + ``read_harden_margin``) -> FOLD.
    - AFLOJAR: decisión FOLD y ``pmax <= read_soft_threshold`` y
      el equipo bloquea al menos ``read_soften_min_aces_blocked``
      ases y la equity ajustada sí cubre el umbral aflojado
      (pot odds + margen − ``read_soften_margin``) -> CALL.

    Optimización exacta: si la equity ajustada está fuera de la
    banda en la que la candidata podría cambiar algo, la lectura
    ni se calcula (``info["computed"]`` es False) — el resultado
    es idéntico, solo más barato.
    """
    info: dict = {
        "read_enabled": bool(config.read_enabled),
        "computed": False,
        "effect": "none",
        "rivals": {},
        "pmax": None,
        "pmax_seat": None,
        "aces_blocked_by_team": 0,
        "reason": "",
    }
    if not config.read_enabled:
        info["reason"] = "candidata de lectura apagada por configuración"
        return decision, info
    if not rival_shown:
        info["reason"] = "sin cartas mostradas de rivales que leer"
        return decision, info
    if float(state.to_call) <= 0:
        info["reason"] = "sin apuesta enfrente: la candidata no gobierna"
        return decision, info
    if decision.action not in (Action.CALL, Action.FOLD):
        info["reason"] = "la candidata solo ajusta continuar (call/fold)"
        return decision, info
    explanation = decision.explanation or {}
    if explanation.get("dead_hand"):
        info["reason"] = "mano muerta: la regla dura manda, la lectura no toca"
        return decision, info

    pot_odds = float(explanation.get("pot_odds", 0.0))
    adjusted = float(explanation.get("adjusted_equity", 0.0))
    margin = float(
        explanation.get(
            "margin_applied", explanation.get("safety_margin", 0.0)
        )
    )
    if decision.action == Action.CALL and adjusted >= (
        pot_odds + margin + config.read_harden_margin
    ):
        info["reason"] = (
            "la equity ajustada cubre incluso el umbral endurecido: "
            "la lectura no puede cambiar el pago"
        )
        return decision, info
    if decision.action == Action.FOLD and adjusted < (
        pot_odds + margin - config.read_soften_margin
    ):
        info["reason"] = (
            "la equity ajustada no alcanza ni el umbral aflojado: "
            "la lectura no puede cambiar el fold"
        )
        return decision, info

    own = as_cards(tuple(state.own_cards))
    comm = as_cards(tuple(state.community))
    state_dead = as_cards(tuple(state.known_dead))
    # Las ayudas NO entran al pool de muertas: viajan aparte como
    # `community` en la estimación (si entraran en ambos lados, la
    # validación de duplicados de mataases_read las rechazaría).
    known_pool = own + state_dead
    reads: dict[int, dict] = {}
    for seat in sorted(rival_shown):
        shown = as_cards(tuple(rival_shown[seat]))
        if not shown:
            continue
        shown_set = set(shown)
        dead_for_rival = tuple(c for c in known_pool if c not in shown_set)
        result = estimate_rival_qualify(
            shown,
            community=comm,
            known_dead=dead_for_rival,
            simulations=config.read_simulations,
            seed=(seed or 0) * 1000 + int(seat),
        )
        reads[int(seat)] = {
            "prob_qualify": result["prob_qualify"],
            "shown_strength_index": result["shown_strength_index"],
            "guaranteed_qualify": result["guaranteed_qualify"],
        }
    if not reads:
        info["reason"] = "ningún rival con cartas mostradas legibles"
        return decision, info
    pmax_seat = max(reads, key=lambda s: reads[s]["prob_qualify"])
    pmax = reads[pmax_seat]["prob_qualify"]
    team = as_cards(tuple(team_cards))
    aces_blocked = sum(1 for c in team if c.rank == 14)
    info.update(
        {
            "computed": True,
            "rivals": reads,
            "pmax": pmax,
            "pmax_seat": pmax_seat,
            "aces_blocked_by_team": aces_blocked,
        }
    )

    if (
        decision.action == Action.CALL
        and pmax >= config.read_harden_threshold
        and adjusted < pot_odds + margin + config.read_harden_margin
    ):
        hardened = pot_odds + margin + config.read_harden_margin
        new_explanation = dict(explanation)
        new_explanation["read"] = {**info, "effect": "harden"}
        new_explanation["reason"] = (
            f"{explanation.get('reason', '')} [Lectura por rival: el "
            f"asiento {pmax_seat} muestra P(calificar) {pmax:.2f} >= "
            f"{config.read_harden_threshold:.2f}; la candidata "
            f"endurece el pago y la equity ajustada {adjusted:.3f} no "
            f"cubre el umbral endurecido {hardened:.3f}: fold.]"
        )
        info["effect"] = "harden"
        info["reason"] = (
            f"rival {pmax_seat} con P(calificar) {pmax:.2f}: call -> fold"
        )
        return Decision(action=Action.FOLD, amount=0.0, explanation=new_explanation), info

    if (
        decision.action == Action.FOLD
        and pmax <= config.read_soft_threshold
        and aces_blocked >= config.read_soften_min_aces_blocked
        and adjusted >= pot_odds + margin - config.read_soften_margin
    ):
        softened = pot_odds + margin - config.read_soften_margin
        call_amount = float(
            (explanation.get("no_limit") or {}).get(
                "call_amount", float(state.to_call)
            )
        )
        new_explanation = dict(explanation)
        new_explanation["read"] = {**info, "effect": "soften"}
        new_explanation["reason"] = (
            f"{explanation.get('reason', '')} [Lectura por rival: "
            f"ningún rival muestra fuerza (máx. P(calificar) "
            f"{pmax:.2f} <= {config.read_soft_threshold:.2f}) y el "
            f"equipo bloquea {aces_blocked} ases; la candidata afloja "
            f"el pago y la equity ajustada {adjusted:.3f} cubre el "
            f"umbral aflojado {softened:.3f}: call.]"
        )
        info["effect"] = "soften"
        info["reason"] = (
            f"sin fuerza rival mostrada (máx. {pmax:.2f}) y "
            f"{aces_blocked} ases bloqueados: fold -> call"
        )
        return (
            Decision(
                action=Action.CALL, amount=call_amount, explanation=new_explanation
            ),
            info,
        )

    info["reason"] = "lectura calculada; ningún ajuste aplicó"
    return decision, info


def decide_mataases_team(
    base_state: MataasesDecisionState,
    *,
    hero_seat: int,
    config: MataasesTeamConfig,
    partners: Mapping[int, PartnerInfo],
    active_seats: Collection[int],
    profile: str | ProfileName | None = None,
    version: int = 2,
    simulations: int | None = None,
    seed: int | None = 0,
    rival_shown: Mapping[int, Sequence[CardLike]] | None = None,
) -> Decision:
    """Decide con la capa de equipo aplicada (o sin ella si no aplica).

    La explicación de la decisión lleva la clave ``team`` con el
    detalle de la transformación (socios contados, cartas añadidas,
    rivales reales) o la razón por la que la capa no aplicó. Si la
    candidata de lectura está encendida (``config.read_enabled``)
    y se pasa ``rival_shown`` (asiento -> cartas boca arriba de
    cada rival activo), la explicación lleva además la clave
    ``read`` con la lectura por rival y el ajuste aplicado, si lo
    hubo. Con la candidata apagada, ``rival_shown`` se ignora y la
    decisión es idéntica a no pasarlo.
    """
    state, info = build_team_state(
        base_state,
        hero_seat=hero_seat,
        config=config,
        partners=partners,
        active_seats=active_seats,
    )
    if version == 2:
        decision = decide_mataases_v2(
            state, profile=profile, simulations=simulations, seed=seed
        )
    elif version == 1:
        sims = simulations if simulations is not None else 1000
        decision = decide_mataases(state, profile=profile, simulations=sims, seed=seed)
    else:
        raise InvalidCardError(f"versión de cerebro válida: 1 o 2; {version}")
    decision.explanation["team"] = info
    if config.read_enabled and rival_shown:
        team_seats = set(config.team_seats) | {hero_seat}
        filtered = {
            int(seat): cards
            for seat, cards in rival_shown.items()
            if int(seat) not in team_seats
        }
        team_cards = tuple(state.own_cards) + tuple(
            card for partner in partners.values() for card in partner.cards
        )
        decision, read_info = apply_read_candidate(
            decision,
            state,
            config=config,
            rival_shown=filtered,
            team_cards=team_cards,
            seed=(seed or 0) * 7919 + 13,
        )
        decision.explanation["read"] = read_info
    return decision


# ---------------------------------------------------------------------------
# Conocimiento compartido y política de asiento para bancos
# ---------------------------------------------------------------------------


class SharedHands:
    """Lo que el equipo sabe de sí mismo, alimentado por el banco/mesa.

    Quien corre la mesa conoce las cartas completas de cada asiento
    (es el dealer); este almacén es el canal por el que las cartas
    de los asientos del equipo — incluida cada oculta — llegan a la
    capa ANTES de cada decisión. ``set_hand`` se llama cuando las
    cartas de un asiento cambian (reparto y cada carta nueva) y
    ``clear`` al empezar cada mano.
    """

    def __init__(self) -> None:
        self._hands: dict[int, PartnerInfo] = {}
        self._active: set[int] = set()

    def clear(self) -> None:
        self._hands.clear()
        self._active.clear()

    def set_hand(
        self,
        seat: int,
        cards: Sequence[CardLike],
        down: CardLike,
        *,
        active: bool = True,
    ) -> None:
        known = as_cards(tuple(cards))
        down_card = as_cards((down,))[0]
        if down_card not in known:
            raise InvalidCardError(
                f"la oculta {down_card} del asiento {seat} no está entre "
                f"sus cartas conocidas {known}"
            )
        self._hands[seat] = PartnerInfo(seat=seat, cards=known, down=down_card)
        if active:
            self._active.add(seat)
        else:
            self._active.discard(seat)

    def set_active(self, seat: int, active: bool) -> None:
        if active:
            self._active.add(seat)
        else:
            self._active.discard(seat)

    def partner_info(self, seat: int) -> PartnerInfo | None:
        return self._hands.get(seat)

    def partners(self) -> dict[int, PartnerInfo]:
        return dict(self._hands)

    def active_seats(self) -> set[int]:
        return set(self._active)


class TeamSeatPolicy:
    """Política de UN asiento del equipo con el protocolo de la mesa.

    Envuelve a :class:`MataasesBrainPolicy` (el cerebro, con su
    visibilidad y su voto) y le inyecta la información compartida en
    cada decisión: traduce la vista a estado, aplica
    :func:`build_team_state` con el conocimiento compartido y decide
    sobre el estado transformado. Un banco que siente a 2–3 héroes
    crea una política por asiento compartiendo el mismo
    :class:`SharedHands` y la misma :class:`MataasesTeamConfig`.

    Limitación declarada: la SeatView actual de la mesa no dice qué
    asientos siguen activos; la actividad de cada socio la declara
    quien alimenta el :class:`SharedHands` (``set_hand(active=...)``
    / ``set_active``). Si un socio se retira y el alimentador no lo
    marca, la capa lo seguirá descontando del campo un turno de
    más — sus cartas SÍ están muertas de verdad, pero ya no es un
    rival activo menos. Los bancos deben mantener la actividad al
    día; la capa no puede adivinarla desde la vista.
    """

    def __init__(
        self,
        seat: int,
        config: MataasesTeamConfig,
        shared: SharedHands,
        *,
        profile: str | ProfileName | None = None,
        version: int = 2,
        simulations: int | None = None,
        seed: int | None = 0,
        rival_shows: "RivalShows | None" = None,
    ) -> None:
        if seat not in config.team_seats:
            raise InvalidCardError(
                f"el asiento {seat} no está en el equipo declarado "
                f"{sorted(config.team_seats)}"
            )
        self._seat = seat
        self._config = config
        self._shared = shared
        self._rival_shows = rival_shows
        self._brain = MataasesBrainPolicy(
            profile, version=version, simulations=simulations, seed=seed
        )
        self.name = f"equipo_{self._brain.name}_asiento{seat}"
        # Instrumentación de la candidata de lectura (solo conteo;
        # la decisión no depende de estos números).
        self.read_stats = {"reads_computed": 0, "hardened": 0, "softened": 0}
        self.last_read_info: dict | None = None

    def __call__(self, view):
        from .mataases_table import Decision as TableDecision

        if view.num_active_opponents == 0:
            return TableDecision("check" if view.to_call == 0 else "call")
        base_state = self._brain.state_from_view(view)
        state, _info = build_team_state(
            base_state,
            hero_seat=self._seat,
            config=self._config,
            partners=self._shared.partners(),
            active_seats=self._shared.active_seats() | {self._seat},
        )
        decision = self._brain.decision_from_state(
            state, seed=self._brain._seed_for_view(view))
        if self._config.read_enabled and self._rival_shows is not None:
            rival_shown = self._rival_shows.active_shown(
                exclude=set(self._config.team_seats) | {self._seat}
            )
            if rival_shown:
                team_cards = tuple(view.own_cards) + tuple(
                    card
                    for partner in self._shared.partners().values()
                    for card in partner.cards
                )
                decision, read_info = apply_read_candidate(
                    decision,
                    state,
                    config=self._config,
                    rival_shown=rival_shown,
                    team_cards=team_cards,
                    seed=semilla_desde_vista(
                        self._brain._seed_base, view,
                        dominio="mataases-lectura-equipo"),
                )
                self.last_read_info = read_info
                if read_info.get("computed"):
                    self.read_stats["reads_computed"] += 1
                if read_info.get("effect") == "harden":
                    self.read_stats["hardened"] += 1
                elif read_info.get("effect") == "soften":
                    self.read_stats["softened"] += 1
        if decision.action == Action.FOLD:
            return TableDecision("fold")
        if decision.action == Action.CHECK:
            return TableDecision("check")
        if decision.action == Action.CALL:
            return TableDecision("call")
        raise_to = view.committed_street + int(round(decision.amount))
        return TableDecision("raise", raise_to)

    def choose_face_down(self, view, new_card) -> bool:
        """La visibilidad es del cerebro (v2: criterio propio)."""
        return self._brain.choose_face_down(view, new_card)

    def wants_split(self, view) -> bool:
        """El voto es del cerebro (criterio v2 del perfil)."""
        return self._brain.wants_split(view)
