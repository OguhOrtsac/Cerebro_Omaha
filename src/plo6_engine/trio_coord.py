"""Coordinación de TRÍO en CEREBRO_2 (docs/plo6_doble.md §20;
construcción 2026-11-10 sobre el árbol corregido por la
plomería ``partner_hands`` + D3).

La doctrina del Ingeniero: con tres héroes conocemos 18
cartas y el equipo debe hacer MÁS que compartir información.
Esta capa vive en módulo propio + envolvente funcional —
NO toca ``brain.py`` ni un solo campo de ``Policy`` (§20.3
difirió esa integración): los interruptores viven en
``TrioCoordConfig`` y con todo apagado la envolvente
devuelve la decisión base SIN computar nada (identidad bit
a bit, probada por test). Nada de esto se porta a
CEREBRO_1: la capa es solo de CEREBRO_2 en config de trío.

Piezas:

1. **Kernels de bloqueo de trío** (§20.2): el conjunto de
   conocidas como UN solo conjunto de 18 —
   ``team_known_cards``, ``strong_threats_trio`` (la
   enumeración exacta de §10/§15 generalizada a la unión de
   socios, con atribución por socio y la fracción de
   protección ``f_trio``) y los techos de trío
   ``ceiling_flush_board`` / ``ceiling_tie_flush`` contra
   las 18 + boards. En la v1 estos kernels alimentan SOLO
   las reglas nuevas de esta sección; cambiar el input de
   la regla §15 dentro de ``decide()`` es otra candidata
   («§15 con f_trio»), con su propia puerta — no viaja de
   contrabando aquí.
2. **Roles por spot** (§20.3): ATACANTE / APOYA / CEDE
   asignados con la vista de trío (una simulación con las
   tres manos conocidas, la misma inyección de TrioTable),
   con tres efectos separables y apagables por separado:
   R1 no-competir, R2 no-inflar, R3 ceder-el-paso.
3. **El bluff de amenaza de scoop** (§20.4): las 8
   condiciones exactas, dos subcasos (RESPALDADA /
   POR BLOQUEO), acción única (apuesta de bote) y
   explicación obligatoria que nombra las condiciones.

LECTURA DECLARADA de la condición 1 (asentada en
``benchmarks/db_trio_estado.md`` antes de medir): bajo la
asignación combinada de §20.3, el spot de aceptación nº 1
no dispararía jamás — el socio que respalda con el color
hecho supera en equity combinada ajustada a la escalera
empatada del héroe, y el subcaso RESPALDADA sería
inalcanzable por construcción, contra §20.6 que declara el
disparo obligado. Para la regla del bluff, la condición 1
se opera como «el héroe es el ATACANTE de su board fuerte
X» (el de mayor equity del equipo en ese board), o el
ATACANTE combinado cuando su fuerza también está en X. El
ATACANTE combinado de §20.3 sigue mandando para R1/R2/R3.

Operacionalizaciones declaradas (el diseño las nombra sin
fijar el instrumento): el «board de fuerza» de un héroe es
el de mayor equity POR BOARD de la vista de trío (la
equity ajustada del cerebro es un concepto de la combinada;
por board manda la cruda de la misma simulación); el escape
de R2 compara esa equity por board contra 0.70; la banda
marginal de R3 se lee de la propia explicación de la
decisión base (``continue_equity`` contra
``continue_threshold`` del cerebro, con el ancho declarado
de 0.08).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Collection, Mapping, Sequence

from . import range_read as _rr
from .brain import (
    Action,
    Decision,
    DecisionState,
    Policy,
    _db_strong_threats,
    adjust_double_board,
    pot_limit_limits,
)
from .cards import FULL_DECK, Card, CardLike, as_cards
from .evaluator import best_hand
from .nuts import nut_grade
from .simulator import simulate_equity

# Clases treys (evaluator): 4 = color, 5 = escalera.
_RANK_CLASS_FLUSH = 4
_RANK_CLASS_STRAIGHT = 5

#: Lo «a lo sumo par alto» de la condición 3 de §20.4.
_WEAK_CLASSES = frozenset({_rr.AIRE, _rr.PAR_BAJO, _rr.PAR_ALTO})


# ------------------------------------------------------------------
# Configuración de la capa (los interruptores viven aquí,
# no en Policy: §20.3 difirió la integración a decide()).


@dataclass(frozen=True)
class TrioCoordConfig:
    """Interruptores y constantes declaradas de la capa.

    Todo en ``False``/apagado = la envolvente devuelve la
    decisión base sin computar nada. Cada efecto se enciende
    por separado; ``enabled`` es el interruptor maestro."""

    enabled: bool = False
    roles_r1: bool = False
    roles_r2: bool = False
    roles_r3: bool = False
    bluff_scoop: bool = False
    # R2: fracción máxima del bote para APOYA/CEDE y el escape
    # de monstruo propio (§20.3: equity en su board ≥ 0.70).
    r2_max_fraction: float = 1.0 / 3.0
    r2_escape_equity: float = 0.70
    # R3: ancho de la banda marginal sobre el umbral de
    # continuación del cerebro base (§20.3: umbral + 0.08).
    r3_band_width: float = 0.08
    # Bluff (§20.4): techos y bote mínimo declarados.
    bluff_ceiling_tie_flush_max: float = 0.30
    bluff_ceiling_flush_max: float = 0.60
    bluff_min_pot_bb: float = 4.0
    # Muestras de los techos de trío (el instrumento de §16.6
    # trabaja con 600: el mismo orden).
    ceiling_samples: int = 600


CONFIG_OFF = TrioCoordConfig()
CONFIG_R1 = TrioCoordConfig(enabled=True, roles_r1=True)
CONFIG_R2 = TrioCoordConfig(enabled=True, roles_r2=True)
CONFIG_R3 = TrioCoordConfig(enabled=True, roles_r3=True)
CONFIG_ROLES = TrioCoordConfig(
    enabled=True, roles_r1=True, roles_r2=True, roles_r3=True)
CONFIG_FULL = TrioCoordConfig(
    enabled=True, roles_r1=True, roles_r2=True, roles_r3=True,
    bluff_scoop=True)

TRIO_COORD_CONFIGS: dict[str, TrioCoordConfig] = {
    "OFF": CONFIG_OFF,
    "R1": CONFIG_R1,
    "R2": CONFIG_R2,
    "R3": CONFIG_R3,
    "R123": CONFIG_ROLES,
    "FULL": CONFIG_FULL,
}


# ------------------------------------------------------------------
# 1. Kernels de bloqueo de trío (§20.2).


def team_known_cards(
    hero_hand: Sequence[CardLike],
    partner_hands: Sequence[Sequence[CardLike]],
) -> list[Card]:
    """El conjunto de conocidas del equipo: héroe + socios
    (18 cartas con dos socios)."""
    out = list(as_cards(hero_hand))
    for hand in partner_hands:
        out.extend(as_cards(hand))
    return out


def strong_threats_trio(
    hand: Sequence[CardLike],
    strong_board: Sequence[CardLike],
    other_board: Sequence[CardLike],
    partner_hands: Sequence[Sequence[CardLike]],
) -> dict:
    """Enumeración exacta de amenazas del board fuerte,
    generalizada a la unión de socios (§20.2.2).

    El pool es el de §10/§15 (mazo − héroe − ambos boards;
    las cartas de los socios quedan DENTRO como vías
    bloqueables) y una vía cuenta bloqueada si usa ≥ 1 carta
    de CUALQUIER socio. Devuelve los conteos totales (los de
    ``brain._db_strong_threats`` con la unión plana), la
    atribución por socio (la misma enumeración contra las
    cartas de cada socio por separado) y las fracciones de
    protección: ``f_trio`` sobre la unión y ``f_by_partner``
    por socio. Identidades exigidas por §20.2: con un solo
    socio, ``f_trio`` == la ``f`` de §15; monotonía:
    ``f_trio`` ≥ cada ``f`` por separado.
    """
    hero = as_cards(hand)
    strong = as_cards(strong_board)
    other = as_cards(other_board)
    partners = [as_cards(h) for h in partner_hands]
    partners_flat = [c for h in partners for c in h]
    extra_dead = list(other) + partners_flat
    info = nut_grade(hero, strong, extra_dead=extra_dead)
    totals = _db_strong_threats(
        hero, strong, other, info.hero_score, info.hero_category,
        partners_flat,
    )
    by_partner: list[dict] = []
    for partner in partners:
        by_partner.append(
            _db_strong_threats(
                hero, strong, other, info.hero_score,
                info.hero_category, list(partner),
            )
        )

    def _f(counts: dict) -> float:
        total = counts["tie_total"] + counts["beat_total"]
        if total <= 0:
            return 0.0
        return (counts["tie_blocked"] + counts["beat_blocked"]) / total

    return {
        "tie_total": totals["tie_total"],
        "tie_blocked": totals["tie_blocked"],
        "beat_total": totals["beat_total"],
        "beat_blocked": totals["beat_blocked"],
        "by_partner": by_partner,
        "f_trio": _f(totals),
        "f_by_partner": [_f(c) for c in by_partner],
        "hero_score": info.hero_score,
        "hero_category": info.hero_category,
    }


def _rival_prob(
    known_dead: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    *,
    samples: int,
    seed: int,
    hand_size: int,
    predicate,
) -> float:
    """Probabilidad de que UN rival desconocido cumpla el
    predicado, muestreando su mano del mazo que queda tras
    quitar las conocidas del equipo y ambos boards (el
    mismo instrumento de muestreo que el techo de §16.6)."""
    dead = list(as_cards(known_dead))
    board_cards = [as_cards(boards[0]), as_cards(boards[1])]
    all_dead = dead + [c for b in board_cards for c in b]
    dead_set = set(all_dead)
    deck = [c for c in FULL_DECK if c not in dead_set]
    rng = random.Random(seed)
    hits = 0
    for _ in range(samples):
        hand = rng.sample(deck, hand_size)
        if predicate(hand, board_cards):
            hits += 1
    return hits / samples if samples else 0.0


def _any_of(p_single: float, num_opponents: int) -> float:
    """De un rival a ≥ 1 de N: la aproximación de
    independencia declarada de §16.6."""
    if num_opponents < 1:
        return 0.0
    return 1.0 - (1.0 - p_single) ** num_opponents


def ceiling_flush_board(
    known_dead: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    board_index: int,
    *,
    num_opponents: int,
    samples: int = 600,
    seed: int = 0,
    hand_size: int = 6,
) -> float:
    """Techo de trío: probabilidad de que ≥ 1 rival vivo
    tenga color en UN board dado (boards completos, river),
    contra el conocimiento completo del equipo
    (``known_dead`` = las 18 del equipo)."""
    board = boards[board_index]
    if len(as_cards(board)) != 5:
        raise ValueError(
            "ceiling_flush_board exige el board completo (river)")

    def _has_flush(hand, board_cards) -> bool:
        return best_hand(hand, board_cards[board_index]).rank_class in (
            1, _RANK_CLASS_FLUSH)

    p = _rival_prob(
        known_dead, boards, samples=samples, seed=seed,
        hand_size=hand_size, predicate=_has_flush)
    return _any_of(p, num_opponents)


def ceiling_tie_flush(
    known_dead: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    hero_hand: Sequence[CardLike],
    strong_index: int,
    *,
    num_opponents: int,
    samples: int = 600,
    seed: int = 0,
    hand_size: int = 6,
) -> float:
    """Techo empate+color (§20.2.4): probabilidad de que
    ≥ 1 rival vivo EMPATE el board fuerte del héroe (su
    mejor mano ahí iguala en puntuación la del héroe) Y
    tenga el color del otro board — el combo que le cobra
    el bluff al héroe. Contra las 18 + boards."""
    strong = as_cards(boards[strong_index])
    other_index = 1 - strong_index
    if len(strong) != 5 or len(as_cards(boards[other_index])) != 5:
        raise ValueError(
            "ceiling_tie_flush exige ambos boards completos (river)")
    hero_score = best_hand(hero_hand, strong).score

    def _tie_and_flush(hand, board_cards) -> bool:
        if best_hand(hand, board_cards[strong_index]).score != hero_score:
            return False
        return best_hand(
            hand, board_cards[other_index]).rank_class in (
            1, _RANK_CLASS_FLUSH)

    p = _rival_prob(
        known_dead, boards, samples=samples, seed=seed,
        hand_size=hand_size, predicate=_tie_and_flush)
    return _any_of(p, num_opponents)


# ------------------------------------------------------------------
# 2. La vista de trío y los roles (§20.3).


@dataclass(frozen=True)
class TeamView:
    """La vista de trío de un spot: por cada héroe ACTIVO,
    sus equities por board, su combinada ajustada (la del
    propio cerebro, ``adjust_double_board`` sobre la vista
    de trío) y su scoop — de UNA simulación con las tres
    manos conocidas (la inyección de TrioTable)."""

    seats: tuple[int, ...]
    equity_board1: dict[int, float]
    equity_board2: dict[int, float]
    adjusted: dict[int, float]
    scoop: dict[int, float]
    strong_board: dict[int, int]

    def equity_on(self, seat: int, board_index: int) -> float:
        return (self.equity_board1 if board_index == 0
                else self.equity_board2)[seat]


def team_view(
    *,
    hands: Mapping[int, Sequence[CardLike]],
    active_seats: Sequence[int],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    dead_cards: Sequence[CardLike] = (),
    num_live_rivals: int,
    policy: Policy,
    num_simulations: int,
    seed: int | None,
) -> TeamView:
    """Corre la simulación de trío y ajusta cada equity con
    la fórmula del cerebro. ``hands`` trae a los héroes
    ACTIVOS (los foldeados van en ``dead_cards``: fuera,
    solo muertas — la forma D3)."""
    order = tuple(active_seats)
    result = simulate_equity(
        [hands[s] for s in order],
        boards=(boards[0], boards[1]),
        num_simulations=num_simulations,
        seed=seed,
        unknown_opponents=num_live_rivals,
        unknown_hand_size=len(as_cards(hands[order[0]])),
        dead_cards=tuple(dead_cards),
    )
    eq1: dict[int, float] = {}
    eq2: dict[int, float] = {}
    adj: dict[int, float] = {}
    scoop: dict[int, float] = {}
    strong: dict[int, int] = {}
    for seat, player in zip(order, result.players):
        eq1[seat] = player.equity_board1
        eq2[seat] = player.equity_board2
        scoop[seat] = player.scoop_rate
        adj[seat] = adjust_double_board(
            player.equity_board1, player.equity_board2,
            player.scoop_rate, policy,
        )[0]
        strong[seat] = 0 if player.equity_board1 >= player.equity_board2 else 1
    return TeamView(
        seats=order, equity_board1=eq1, equity_board2=eq2,
        adjusted=adj, scoop=scoop, strong_board=strong)


@dataclass(frozen=True)
class RoleAssignment:
    """La asignación de roles de una decisión (§20.3):
    ATACANTE = mayor equity combinada ajustada (desempate
    por scoop, luego por asiento, determinista); CEDE solo
    en colisión del mismo board siendo más débil ahí."""

    attacker: int
    roles: dict[int, str]  # asiento -> ATACANTE | APOYA | CEDE
    subtypes: dict[int, str]  # APOYA_FUERTE cuando aplica
    reasons: dict[int, str]


def assign_roles(view: TeamView) -> RoleAssignment:
    attacker = sorted(
        view.seats,
        key=lambda s: (-view.adjusted[s], -view.scoop[s], s),
    )[0]
    roles: dict[int, str] = {}
    subtypes: dict[int, str] = {}
    reasons: dict[int, str] = {}
    atk_board = view.strong_board[attacker]
    for seat in view.seats:
        if seat == attacker:
            roles[seat] = "ATACANTE"
            reasons[seat] = (
                f"mayor equity ajustada del equipo "
                f"({view.adjusted[seat]:.3f}), fuerza en el "
                f"board {atk_board + 1}")
            continue
        board = view.strong_board[seat]
        if board == atk_board and (
            view.equity_on(seat, board) < view.equity_on(attacker, board)
        ):
            roles[seat] = "CEDE"
            reasons[seat] = (
                f"colisión en el board {board + 1} del "
                f"atacante siendo más débil ahí "
                f"({view.equity_on(seat, board):.3f} < "
                f"{view.equity_on(attacker, board):.3f})")
        elif board == atk_board:
            roles[seat] = "APOYA"
            subtypes[seat] = "APOYA_FUERTE"
            reasons[seat] = (
                f"mismo board {board + 1} que el atacante "
                f"pero lo supera ahí "
                f"({view.equity_on(seat, board):.3f} >= "
                f"{view.equity_on(attacker, board):.3f}): "
                f"R3 no lo cede")
        else:
            roles[seat] = "APOYA"
            reasons[seat] = (
                f"fuerza complementaria en el board "
                f"{board + 1}: cobertura de scoop")
    return RoleAssignment(
        attacker=attacker, roles=roles, subtypes=subtypes,
        reasons=reasons)


# ------------------------------------------------------------------
# 3. La regla del bluff de amenaza de scoop (§20.4).


@dataclass(frozen=True)
class BluffVerdict:
    """El juicio de la regla sobre un spot: el subcaso que
    el spot satisface (RESPALDADA / POR BLOQUEO, lo traiga o
    no el disparo: un veredicto mudo por otra condición
    sigue nombrando el subcaso que habría aplicado — la
    aceptación del spot nº 1 lo exige) y — si no dispara —
    TODAS las condiciones que faltaron, nombradas (el
    control negativo debe poder decir cuál faltó).
    ``details`` trae los números del spot para la
    explicación obligatoria."""

    fires: bool
    subcase: str | None
    failed: tuple[str, ...]
    details: dict = field(default_factory=dict)


def _scare_suit(board: Sequence[Card]) -> str | None:
    """El palo del susto de un board de river: el que trae
    ≥ 3 cartas y cuya carta de river (la quinta) es de ese
    palo — el color «cae» en la última carta (condición 4)."""
    if len(board) != 5:
        return None
    counts: dict[str, int] = {}
    for c in board:
        counts[c.suit] = counts.get(c.suit, 0) + 1
    river_suit = board[4].suit
    if counts.get(river_suit, 0) >= 3:
        return river_suit
    return None


def evaluate_bluff_scoop(
    *,
    hero_seat: int,
    hero_hand: Sequence[CardLike],
    partner_hands: Mapping[int, Sequence[CardLike]],
    partner_active: Mapping[int, bool],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    pot: float,
    to_call: float,
    num_live_rivals: int,
    view: TeamView,
    assignment: RoleAssignment,
    config: TrioCoordConfig,
    seed: int = 0,
) -> BluffVerdict:
    """Las 8 condiciones de §20.4, TODAS, exactas. No
    decide nada: devuelve el veredicto con sus números; la
    sustitución de la acción vive en ``coordinate_decision``.
    """
    hero = as_cards(hero_hand)
    partners = {s: as_cards(h) for s, h in partner_hands.items()}
    board_cards = [as_cards(boards[0]), as_cards(boards[1])]
    details: dict = {}
    failed: list[str] = []

    # --- Condición 1: trío, doble board, river, sin apuesta
    # enfrente y el héroe es el ATACANTE de su board fuerte
    # (lectura declarada en el docstring del módulo) o el
    # ATACANTE combinado con su fuerza en ese mismo board.
    strong_idx = view.strong_board.get(hero_seat, 0)
    other_idx = 1 - strong_idx
    details["strong_board"] = strong_idx
    is_trio = len(partners) == 2
    is_river = len(board_cards[0]) == 5 and len(board_cards[1]) == 5
    if not is_trio:
        failed.append("config_no_es_trio")
    if not is_river:
        failed.append("no_es_river")
    if to_call != 0:
        failed.append("apuesta_enfrente")
    board_attacker = max(
        view.seats, key=lambda s: (view.equity_on(s, strong_idx), -s))
    details["board_attacker"] = board_attacker
    details["combined_attacker"] = assignment.attacker
    attacker_ok = (
        board_attacker == hero_seat
        or (assignment.attacker == hero_seat
            and view.strong_board[assignment.attacker] == strong_idx)
    )
    details["attacker_branch"] = (
        "board" if board_attacker == hero_seat else
        "combinado" if attacker_ok else None)
    if not attacker_ok:
        failed.append("heroe_no_es_el_atacante")

    # --- Condición 4 (el palo del susto; se evalúa antes
    # porque la 3 y la 5 lo necesitan): el susto se completó
    # al river en el OTRO board.
    scare = _scare_suit(board_cards[other_idx])
    details["scare_suit"] = scare
    if scare is None:
        failed.append("el_susto_no_se_completo_al_river")

    # --- Condición 2: escalera intocable en el board
    # fuerte — nadie puede GANARLE, solo empatarlo, y existe
    # al menos una vía de empate viva.
    threats: dict | None = None
    hero_is_straight = False
    if is_river:
        hero_is_straight = (
            best_hand(hero, board_cards[strong_idx]).rank_class
            == _RANK_CLASS_STRAIGHT)
        threats = strong_threats_trio(
            hero, board_cards[strong_idx], board_cards[other_idx],
            [partners[s] for s in sorted(partners)],
        )
        details["tie_total"] = threats["tie_total"]
        details["beat_total"] = threats["beat_total"]
        details["f_trio"] = threats["f_trio"]
    if not hero_is_straight:
        failed.append("sin_escalera_en_el_board_fuerte")
    elif threats is not None:
        if threats["beat_total"] != 0:
            failed.append("escalera_vencible")
        if threats["tie_total"] < 1:
            failed.append("sin_via_de_empate_viva")

    # --- Condición 3: el héroe NO sostiene el board del
    # susto (clase a lo sumo par alto, con las referencias
    # efectivas de la lectura corregida) y trae ≤ 1 carta
    # del palo del susto: su apuesta ahí es bluff declarado.
    if is_river:
        facts_other = _rr.BoardFacts.from_cards(
            board_cards[other_idx],
            extra_dead=list(hero) + list(board_cards[strong_idx])
            + [c for h in partners.values() for c in h],
        )
        hero_class_other = _rr.classify_board(
            [c.treys_int for c in hero], facts_other)
        details["hero_class_other_board"] = hero_class_other
        if hero_class_other not in _WEAK_CLASSES:
            failed.append("heroe_si_sostiene_el_board_del_susto")
        if scare is not None:
            hero_scare_cards = sum(1 for c in hero if c.suit == scare)
            details["hero_scare_cards"] = hero_scare_cards
            if hero_scare_cards > 1:
                failed.append("heroe_trae_el_palo_del_susto")

    # --- Condición 5: bloqueo del equipo — de los 4 rangos
    # más altos del palo del susto que NO están en el board
    # del susto, el equipo (las 18, en mano) trae ≥ 2. Una
    # carta de ese palo en el board FUERTE cuenta como
    # muerta para los techos, no como «traída» aquí.
    blocker_cards: list[tuple[str, int]] = []
    if scare is not None:
        on_scare_board = {c.rank for c in board_cards[other_idx]
                           if c.suit == scare}
        top_missing = [
            r for r in range(14, 1, -1) if r not in on_scare_board
        ][:4]
        details["blocker_ranks"] = top_missing
        team_hands = {hero_seat: hero, **partners}
        for seat, hand in team_hands.items():
            for c in hand:
                if c.suit == scare and c.rank in top_missing:
                    blocker_cards.append((str(c), seat))
        details["blocker_cards"] = blocker_cards
        if len(blocker_cards) < 2:
            failed.append("bloqueo_del_equipo_insuficiente")

    # --- Condiciones 6 y 8 (techos) y 7 (diana y bote).
    if num_live_rivals < 1:
        failed.append("sin_rival_vivo")
    if pot < config.bluff_min_pot_bb:
        failed.append("bote_bajo_el_minimo")
    known = team_known_cards(hero, [partners[s] for s in sorted(partners)])
    ceiling_tf: float | None = None
    if is_river and num_live_rivals >= 1:
        ceiling_tf = ceiling_tie_flush(
            known, (board_cards[0], board_cards[1]), hero,
            strong_idx, num_opponents=num_live_rivals,
            samples=config.ceiling_samples, seed=seed,
            hand_size=len(hero))
        details["ceiling_tie_flush"] = ceiling_tf
        if ceiling_tf > config.bluff_ceiling_tie_flush_max:
            failed.append("techo_empate_color_alto")

    # --- Condición 8: el subcaso.
    subcase: str | None = None
    if is_river:
        backing = [
            s for s in sorted(partners)
            if partner_active.get(s, False)
            and best_hand(partners[s], board_cards[other_idx]).rank_class
            in (1, _RANK_CLASS_FLUSH)
        ]
        details["backing_partners"] = backing
        if backing:
            subcase = "RESPALDADA"
        else:
            ceiling_fb = ceiling_flush_board(
                known, (board_cards[0], board_cards[1]), other_idx,
                num_opponents=max(1, num_live_rivals),
                samples=config.ceiling_samples, seed=seed,
                hand_size=len(hero))
            details["ceiling_flush_board"] = ceiling_fb
            if ceiling_fb <= config.bluff_ceiling_flush_max:
                subcase = "POR BLOQUEO"
            else:
                failed.append("sin_respaldo_y_color_no_bloqueado")
    details["subcase"] = subcase
    fires = not failed and subcase is not None
    return BluffVerdict(
        fires=fires, subcase=subcase,
        failed=tuple(failed), details=details)


# ------------------------------------------------------------------
# 4. La envolvente: roles y regla sobre la decisión base.


def coordinate_decision(
    *,
    base: Decision,
    hero_seat: int,
    state: DecisionState,
    config: TrioCoordConfig,
    assignment: RoleAssignment | None,
    view: TeamView | None,
    bluff: BluffVerdict | None,
    bettor_seat: int | None,
    team_seats: Collection[int],
    attacker_active: bool,
) -> Decision:
    """Aplica la capa sobre la decisión base del cerebro.

    Con el interruptor maestro apagado (o sin nada que
    aplicar) devuelve ``base`` SIN tocarla — el mismo objeto:
    la identidad es estructural, no aproximada. Los efectos
    se aplican en orden: bluff (sustituye), R1 (topa a
    igualar contra el atacante), R3 (foldea al CEDE en la
    banda marginal contra un rival), R2 (topa el tamaño del
    no-atacante). Cada efecto aplicado queda nombrado en la
    explicación (``db_trio_effect``) junto al rol, el
    atacante designado (``db_trio_role`` /
    ``db_trio_attacker`` de §20.3) y la nota de coordinación.
    """
    if not config.enabled:
        return base
    any_switch = (
        config.roles_r1 or config.roles_r2 or config.roles_r3
        or config.bluff_scoop)
    if not any_switch:
        return base

    expl: dict = dict(base.explanation or {})
    notes: list[str] = []
    effects: list[str] = []
    decision = base

    if assignment is not None and hero_seat in assignment.roles:
        expl["db_trio_role"] = assignment.roles[hero_seat]
        expl["db_trio_attacker"] = assignment.attacker
        expl["db_trio_role_reason"] = assignment.reasons.get(hero_seat)

    # --- El bluff sustituye (solo si el veredicto disparó).
    if config.bluff_scoop and bluff is not None:
        expl["db_trio_bluff"] = {
            "fires": bluff.fires,
            "subcase": bluff.subcase,
            "failed": list(bluff.failed),
            "details": bluff.details,
        }
        if bluff.fires:
            d = bluff.details
            blockers = ", ".join(
                f"{card} (asiento {seat})"
                for card, seat in d.get("blocker_cards", []))
            note = (
                f"BLUFF DE AMENAZA DE SCOOP ({bluff.subcase}): "
                f"escalera intocable en el board "
                f"{d['strong_board'] + 1} (empates posibles: "
                f"{d['tie_total']}, nadie puede ganarla) y el "
                f"color de {_SUIT_NAMES[d['scare_suit']]} cayó "
                f"al river en el board {2 - d['strong_board']}: "
                f"quien empata arriba solo aspira a medio bote "
                f"y la apuesta de bote le cobra el bote entero. "
                f"Bloqueo del equipo: {blockers}. Techo "
                f"empate+color {d['ceiling_tie_flush']:.3f} "
                f"(≤ 0.30).")
            if (base.action == Action.RAISE
                    and base.amount >= float(state.pot) - 1e-9):
                expl["db_trio_bluff_coincide"] = True
                notes.append(note + " El cerebro base ya "
                             "apuesta el bote: la regla coincide "
                             "y no toca la acción.")
                decision = Decision(base.action, base.amount, expl)
            else:
                limits = pot_limit_limits(state)
                amount = min(float(state.pot), limits.max_additional)
                decision = Decision(Action.RAISE, amount, expl)
                effects.append("BLUFF_SCOOP")
                notes.append(note)
            expl["db_trio_note"] = " ".join(notes)
            expl["db_trio_effect"] = effects
            return decision

    role = assignment.roles.get(hero_seat) if assignment else None

    # --- R1 — no competir: contra la apuesta/resubida del
    # ATACANTE socio, el héroe pierde la opción de resubir.
    if (
        config.roles_r1
        and role is not None
        and role != "ATACANTE"
        and assignment is not None
        and bettor_seat is not None
        and bettor_seat == assignment.attacker
        and bettor_seat != hero_seat
        and decision.action == Action.RAISE
    ):
        decision = Decision(Action.CALL, 0.0, expl)
        effects.append("R1_NO_COMPETIR")
        notes.append(
            f"R1 (no competir): quien subió es el ATACANTE "
            f"del equipo (asiento {assignment.attacker}); la "
            f"resubida queda topada a igualar.")

    # --- R3 — ceder el paso: el CEDE, contra apuesta de un
    # RIVAL con el atacante aún vivo, foldea si su
    # continuación cae en la banda marginal declarada.
    if (
        config.roles_r3
        and role == "CEDE"
        and assignment is not None
        and bettor_seat is not None
        and bettor_seat not in team_seats
        and attacker_active
        and decision.action in (Action.CALL, Action.RAISE)
    ):
        cont = (base.explanation or {}).get("continue_equity")
        thresh = (base.explanation or {}).get("continue_threshold")
        if cont is not None and thresh is not None:
            if thresh - 1e-12 <= cont <= thresh + config.r3_band_width + 1e-12:
                decision = Decision(Action.FOLD, 0.0, expl)
                effects.append("R3_CEDER_EL_PASO")
                notes.append(
                    f"R3 (ceder el paso): CEDE por colisión "
                    f"con el atacante (asiento "
                    f"{assignment.attacker}, aún vivo) y su "
                    f"continuación cae en la banda marginal "
                    f"(equity de continuación {cont:.3f} en "
                    f"[{thresh:.3f}, "
                    f"{thresh + config.r3_band_width:.3f}]): "
                    f"foldea contra el rival.")

    # --- R2 — no inflar: APOYA/CEDE no abren por encima de
    # un tercio del bote, salvo monstruo propio (escape).
    if (
        config.roles_r2
        and role in ("APOYA", "CEDE")
        and view is not None
        and decision.action == Action.RAISE
    ):
        pot = float(state.pot)
        to_call = float(state.to_call)
        if to_call == 0:
            fraction = decision.amount / pot if pot > 0 else 0.0
        else:
            fraction = ((decision.amount - to_call)
                        / (pot + to_call)) if (pot + to_call) > 0 else 0.0
        strong = view.strong_board[hero_seat]
        hero_strong_eq = view.equity_on(hero_seat, strong)
        if fraction > config.r2_max_fraction + 1e-9:
            if hero_strong_eq >= config.r2_escape_equity:
                notes.append(
                    f"R2 no aplica: escape de monstruo propio "
                    f"(equity {hero_strong_eq:.3f} en su board "
                    f"de fuerza ≥ "
                    f"{config.r2_escape_equity:.2f}).")
            else:
                capped = (
                    config.r2_max_fraction * pot if to_call == 0
                    else to_call
                    + config.r2_max_fraction * (pot + to_call))
                limits = pot_limit_limits(state)
                new_total = float(state.hero_committed) + capped
                if limits.can_raise and (
                    limits.min_raise_to is None
                    or new_total >= limits.min_raise_to - 1e-9
                ):
                    decision = Decision(Action.RAISE, capped, expl)
                    effects.append("R2_NO_INFLAR")
                    notes.append(
                        f"R2 (no inflar): rol {role} con "
                        f"fracción {fraction:.2f} > "
                        f"{config.r2_max_fraction:.2f} del "
                        f"bote y sin monstruo propio (equity "
                        f"{hero_strong_eq:.3f} en su board): "
                        f"tamaño topado a un tercio.")
                elif to_call > 0:
                    decision = Decision(Action.CALL, 0.0, expl)
                    effects.append("R2_NO_INFLAR")
                    notes.append(
                        f"R2 (no inflar): el tercio topado "
                        f"queda bajo la subida mínima legal; "
                        f"la jugada se degrada a igualar.")
                else:
                    decision = Decision(Action.CHECK, 0.0, expl)
                    effects.append("R2_NO_INFLAR")
                    notes.append(
                        f"R2 (no inflar): el tercio topado "
                        f"queda bajo la apuesta mínima legal; "
                        f"la jugada se degrada a pasar.")

    # La exposición de §20.3 (rol, atacante, veredicto del
    # bluff) viaja en TODA decisión de equipo con la capa
    # activa, dispare o no un efecto: la decisión devuelta
    # lleva la explicación enriquecida aunque la acción y el
    # monto sean los de la base.
    expl["db_trio_effect"] = effects
    if notes:
        expl["db_trio_note"] = " ".join(notes)
    if decision is base:
        decision = Decision(base.action, base.amount, expl)
    return decision


_SUIT_NAMES = {
    "s": "picas", "h": "corazones", "d": "diamantes", "c": "tréboles",
}



def coordinate_from_context(
    *,
    base: Decision,
    hero_seat: int,
    state: DecisionState,
    policy: Policy,
    config: TrioCoordConfig,
    team_hands: Mapping[int, Sequence[CardLike]],
    team_folded: Mapping[int, bool],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    bettor_seat: int | None,
    num_live_rivals: int,
    num_simulations: int,
    seed: int,
) -> Decision:
    """La envolvente completa de una decisión de trío:
    construye la vista (una simulación con las manos
    activas del equipo; los socios foldeados van como
    cartas muertas, la forma D3), asigna los roles, evalúa
    el bluff si la calle es river y aplica los efectos
    encendidos sobre la decisión base.

    Con la capa apagada devuelve ``base`` sin computar
    nada. ``team_hands`` trae a TODOS los socios conocidos
    (activos o no); ``team_folded`` dice quién sigue vivo.
    """
    if not config.enabled:
        return base
    # REGLA DE ATAQUE ENTRE SOCIOS (orden del Ingeniero
    # 2026-11-12; docs/ataque_entre_socios.md): con el equipo
    # solo en la mano (ningún rival vivo) y el interruptor activo
    # en la Policy, la capa de roles no actúa — la decisión base
    # ya viene de la política individual contra los socios como
    # desconocidos.
    if policy.team_attack_when_alone and num_live_rivals == 0:
        return base
    active_seats = tuple(
        s for s in sorted(team_hands) if not team_folded.get(s, False))
    if hero_seat not in active_seats or len(active_seats) < 2:
        return base
    dead = [
        c for s in sorted(team_hands)
        if team_folded.get(s, False) for c in as_cards(team_hands[s])
    ]
    view = team_view(
        hands={s: team_hands[s] for s in active_seats},
        active_seats=active_seats,
        boards=boards,
        dead_cards=dead,
        num_live_rivals=num_live_rivals,
        policy=policy,
        num_simulations=num_simulations,
        seed=seed,
    )
    assignment = assign_roles(view)
    bluff: BluffVerdict | None = None
    if config.bluff_scoop and len(as_cards(boards[0])) == 5:
        partners = {
            s: team_hands[s] for s in sorted(team_hands) if s != hero_seat
        }
        bluff = evaluate_bluff_scoop(
            hero_seat=hero_seat,
            hero_hand=team_hands[hero_seat],
            partner_hands=partners,
            partner_active={
                s: not team_folded.get(s, False) for s in partners
            },
            boards=boards,
            pot=float(state.pot),
            to_call=float(state.to_call),
            num_live_rivals=num_live_rivals,
            view=view,
            assignment=assignment,
            config=config,
            seed=seed,
        )
    return coordinate_decision(
        base=base,
        hero_seat=hero_seat,
        state=state,
        config=config,
        assignment=assignment,
        view=view,
        bluff=bluff,
        bettor_seat=bettor_seat,
        team_seats=set(team_hands),
        attacker_active=not team_folded.get(assignment.attacker, False),
    )
