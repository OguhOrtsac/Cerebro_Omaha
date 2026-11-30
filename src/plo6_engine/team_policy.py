"""Clasificación de manos en board parcial y consejo de equipo.

Dos piezas:

1. ``classify_hand``: clasifica una mano conocida sobre un board
   parcial (flop o turn, 3 o 4 cartas; también acepta river): mano
   hecha actual (categoría treys del mejor 2+3 disponible), si la
   tercia es «set» de bolsillo o trips del board, proyecto de color
   (con su carta alta), y conteo EXACTO de outs a color o escalera
   enumerando las cartas no vistas. Las cartas «muertas» conocidas
   (las manos de los compañeros de equipo) se descuentan del mazo no
   visto: con 3 héroes en PLO5 hay 15 cartas conocidas y los outs se
   cuentan sobre las que realmente pueden salir.

2. ``advise_team_spot``: consejo de coordinación para un spot de
   equipo. Codifica SOLO las reglas que el estudio de colisiones
   (``docs/colisiones_equipo.md``,
   ``benchmarks/team_collisions.json``) midió como mejores; cada
   regla cita su medición. Lo que el estudio no resolvió se declara
   sin consejo, nunca se rellena a juicio.

Todo es cálculo local sobre cartas dadas como datos.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Sequence

from treys import Evaluator

from .cards import (
    FULL_DECK,
    Card,
    CardLike,
    InvalidCardError,
    as_cards,
    ensure_no_duplicates,
    validate_board,
    validate_hole,
)

_EVALUATOR = Evaluator()

#: Clases treys: 1 escalera de color, 2 póker, 3 full, 4 color,
#: 5 escalera, 6 tercia, 7 doble par, 8 par, 9 carta alta.
STRONG_DRAW_MIN_OUTS = 8


def _best_partial(
    hole: tuple[Card, ...], board: tuple[Card, ...]
) -> tuple[int, tuple[Card, ...]]:
    """Mejor puntuación treys usando 2 de mano + 3 del board parcial.

    Con board de 3 es la única combinación de board posible; con 4 se
    eligen 3 de las 4; con 5 coincide con ``evaluator.best_hand``.
    Devuelve (score, las 5 cartas elegidas).
    """
    best_score = 7463
    best_five: tuple[Card, ...] | None = None
    evaluate = _EVALUATOR.evaluate
    hole_ints = [c.treys_int for c in hole]
    board_ints = [c.treys_int for c in board]
    for hp in combinations(range(len(hole)), 2):
        for bt in combinations(range(len(board)), 3):
            five = (
                hole_ints[hp[0]],
                hole_ints[hp[1]],
                board_ints[bt[0]],
                board_ints[bt[1]],
                board_ints[bt[2]],
            )
            score = evaluate([], list(five))
            if score < best_score:
                best_score = score
                best_five = (
                    hole[hp[0]],
                    hole[hp[1]],
                    board[bt[0]],
                    board[bt[1]],
                    board[bt[2]],
                )
                if best_score == 1:
                    return best_score, best_five
    assert best_five is not None
    return best_score, best_five


@dataclass(frozen=True)
class HandClass:
    category: int  # clase treys 1..9 de la mejor mano parcial
    category_name: str
    trips_rank: int | None  # rango de la tercia si category == 6
    is_set: bool  # tercia con el par en la mano (pocket set)
    flush_made: bool  # color ya hecho (incluye escalera de color)
    flush_draw: bool  # proyecto de color: 2 del palo en mano y 2 en el board
    flush_suit: str | None  # palo del color hecho o del proyecto
    flush_high: int | None  # carta más alta de la mano en ese palo
    flush_outs: int  # cartas no vistas del palo que completan el color
    strong_outs: int  # outs del proyecto: color + escalera, sin doble conteo
    strong_draw: bool  # strong_outs >= 8


def classify_hand(
    hole: Sequence[CardLike],
    board: Sequence[CardLike],
    dead_cards: Sequence[CardLike] = (),
    *,
    compute_outs: bool = True,
) -> HandClass:
    """Clasifica ``hole`` sobre un board parcial de 3, 4 o 5 cartas.

    ``dead_cards``: cartas conocidas fuera del mazo además de la mano
    y el board (típicamente las manos de los compañeros de equipo);
    solo afectan al conteo de outs, que se hace sobre las cartas que
    de verdad pueden salir.
    """
    hole_cards = as_cards(hole)
    board_cards = as_cards(board)
    dead = as_cards(dead_cards)
    validate_hole(hole_cards)
    if len(board_cards) not in (3, 4, 5):
        raise InvalidCardError(
            f"classify_hand requiere un board de 3, 4 o 5 cartas; "
            f"recibidas: {len(board_cards)}"
        )
    validate_board(board_cards)
    ensure_no_duplicates(
        list(hole_cards) + list(board_cards) + list(dead),
        "mano + board + cartas muertas",
    )

    score, best_five = _best_partial(hole_cards, board_cards)
    category = _EVALUATOR.get_rank_class(score)
    category_name = _EVALUATOR.class_to_string(category)

    def _straight_available(extra: Card) -> bool:
        """¿Alguna combinación 2+3 con board+``extra`` es escalera?"""
        extended = board_cards + (extra,)
        evaluate = _EVALUATOR.evaluate
        hole_ints = [c.treys_int for c in hole_cards]
        board_ints = [c.treys_int for c in extended]
        for hp in combinations(range(len(hole_cards)), 2):
            for bt in combinations(range(len(extended)), 3):
                s = evaluate(
                    [],
                    [
                        hole_ints[hp[0]],
                        hole_ints[hp[1]],
                        board_ints[bt[0]],
                        board_ints[bt[1]],
                        board_ints[bt[2]],
                    ],
                )
                if _EVALUATOR.get_rank_class(s) in (1, 5):
                    return True
        return False

    # Tercia: rango que aparece 3 veces en las 5 elegidas; es «set»
    # si el par está en la mano (2 de la mano + 1 del board).
    trips_rank: int | None = None
    is_set = False
    if category == 6:
        for card in best_five:
            if sum(1 for c in best_five if c.rank == card.rank) == 3:
                trips_rank = card.rank
                break
        if trips_rank is not None:
            is_set = (
                sum(1 for c in hole_cards if c.rank == trips_rank) == 2
                and sum(1 for c in board_cards if c.rank == trips_rank) == 1
            )

    # Color hecho o en proyecto: hace falta exactamente 2 del palo en
    # la mano (regla 2+3) y 3 del palo entre las 3 del board elegidas
    # (hecho) o 2 en el board con una por salir (proyecto).
    board_suit = {s: sum(1 for c in board_cards if c.suit == s) for s in "shdc"}
    hole_suit = {s: sum(1 for c in hole_cards if c.suit == s) for s in "shdc"}
    flush_made = False
    flush_draw = False
    flush_suit: str | None = None
    flush_high: int | None = None
    if category in (1, 4):
        for s in "shdc":
            if hole_suit[s] == 2 and board_suit[s] >= 3:
                flush_made = True
                flush_suit = s
                flush_high = max(c.rank for c in hole_cards if c.suit == s)
                break
    if not flush_made:
        candidates = [
            s for s in "shdc" if hole_suit[s] == 2 and board_suit[s] == 2
        ]
        if candidates:
            flush_draw = True
            flush_suit = max(
                candidates,
                key=lambda s: max(c.rank for c in hole_cards if c.suit == s),
            )
            flush_high = max(c.rank for c in hole_cards if c.suit == flush_suit)

    # Outs del proyecto, exactos sobre las cartas no vistas: las del
    # palo que completan el color (todas las no vistas de ese palo,
    # como se cuentan en la mesa) más las que habilitan una escalera
    # con alguna combinación 2+3. Una carta que hace ambas cosas se
    # cuenta una sola vez (en las del palo). Si la mano ya es full o
    # mejor no hay proyecto que contar. Con compute_outs=False no se
    # enumeran las de escalera y strong_outs queda solo con las de
    # color.
    known = set(hole_cards) | set(board_cards) | set(dead)
    unseen = [c for c in FULL_DECK if c not in known]
    flush_outs = 0
    strong_outs = 0
    if flush_draw and flush_suit is not None:
        flush_outs = sum(1 for c in unseen if c.suit == flush_suit)
    if not flush_made and category not in (1, 2, 3):
        strong_outs = flush_outs
        if compute_outs and len(board_cards) < 5 and category != 5:
            for c in unseen:
                if flush_draw and c.suit == flush_suit:
                    continue  # ya contada entre las del palo
                if _straight_available(c):
                    strong_outs += 1
    strong_draw = strong_outs >= STRONG_DRAW_MIN_OUTS

    return HandClass(
        category=category,
        category_name=category_name,
        trips_rank=trips_rank,
        is_set=is_set,
        flush_made=flush_made,
        flush_draw=flush_draw,
        flush_suit=flush_suit,
        flush_high=flush_high,
        flush_outs=flush_outs,
        strong_outs=strong_outs,
        strong_draw=strong_draw,
    )


# ------------------------------------------------------------- consejo

RULE_BLOQUEO_COLOR = "BLOQUEO_COLOR"
RULE_COLISION_TERCIAS = "COLISION_TERCIAS"
RULE_TERCIA_SECA_VS_PROYECTO = "TERCIA_SECA_VS_PROYECTO"

CONTINUE = "CONTINUE"
YIELD = "YIELD"
NO_ADVICE = "NO_ADVICE"


def advise_team_spot(
    hero_hands: Sequence[Sequence[CardLike]],
    board: Sequence[CardLike],
    active: Sequence[bool],
    adjusted_equities: Sequence[float],
    classifications: Sequence[HandClass] | None = None,
) -> list[dict]:
    """Consejo de coordinación para un spot de equipo (2 o 3 héroes).

    Entradas: las manos conocidas de todo el equipo, el board (flop,
    turn o river), quién sigue en la mano (``active``), la equity
    ajustada de cada héroe contra el campo **ya calculada con todas
    las cartas del equipo muertas** (p. ej. con ``analyze_team``) y,
    opcionalmente, la clasificación de cada mano; si no se da, se
    calcula aquí con ``classify_hand`` descontando las cartas de los
    compañeros.

    Devuelve una lista con un dict por héroe:
    ``{hero_index, recommendation, rule, reason, adjusted_equity}``
    con recommendation en {CONTINUE, YIELD, NO_ADVICE}.

    SOLO codifica lo que el estudio de colisiones midió
    (``docs/colisiones_equipo.md``, ``benchmarks/team_collisions.json``;
    PLO5, flop, mesa de referencia 3 héroes + 3 rivales):

    - ``BLOQUEO_COLOR`` (escenario A, 24,000 sims por celda): si un
      héroe trae color hecho o en proyecto NO mayor (su carta alta
      del palo no es el as) y el as de ese palo está en la mano de un
      compañero —siga en la mano o ya se haya retirado—, ese color es
      el mayor efectivo: con el color completado, la probabilidad de
      perder contra un color mayor cae del 13.5% (3 rivales) a
      exactamente 0, y la equity condicional con color sube de 0.654
      a 0.780 contra 3 rivales (0.756→0.836 contra 2). El valor total
      de la certeza en equity: +2.4 puntos contra 3 rivales, +1.0
      contra 2 y ≈0 contra 1 (−0.4 ± 0.5, dentro del ruido).
    - ``COLISION_TERCIAS`` (escenario B, 25,000 reps pareadas): con
      dos tercias del equipo sin proyectos fuertes, cede la MENOR:
      +0.62 ± 0.04 bb por mano para el equipo frente a seguir ambos
      y +0.42 ± 0.05 frente a ceder la mayor (la excepción medida,
      «cede la menor salvo proyecto fuerte», salió idéntica porque
      la menor del spot no traía proyecto).
    - ``TERCIA_SECA_VS_PROYECTO`` (escenario C, 25,000 reps
      pareadas): tercia mayor seca contra tercia menor con proyecto
      fuerte: cede la MAYOR SECA, y siempre: +3.61 ± 0.07 bb por mano
      frente a seguir ambos; la contención (apostar poco y retirarse
      si el turn completa el color) solo dio +0.44 ± 0.02 (−3.18 ±
      0.07 en la comparación pareada directa contra ceder siempre)
      y ceder al de proyectos fue lo peor (−5.15 ± 0.17).

    Cualquier configuración fuera de esos tres patrones medidos —
    tres tercias activas, la tercia mayor con el proyecto, dos
    proyectos sin tercias— se declara NO_ADVICE: el estudio no la
    resolvió y esta función no rellena a juicio.
    """
    if len(hero_hands) not in (2, 3):
        raise InvalidCardError(
            f"advise_team_spot requiere 2 o 3 manos héroe; "
            f"recibidas: {len(hero_hands)}"
        )
    n = len(hero_hands)
    if len(active) != n or len(adjusted_equities) != n:
        raise InvalidCardError(
            "active y adjusted_equities deben tener una entrada por héroe"
        )
    hands = [as_cards(h) for h in hero_hands]
    board_cards = as_cards(board)
    if len(board_cards) > 5:
        raise InvalidCardError(
            f"el board no puede tener más de 5 cartas; recibidas: {len(board_cards)}"
        )
    all_known: list[Card] = [c for h in hands for c in h] + list(board_cards)
    ensure_no_duplicates(all_known, "las cartas conocidas (manos héroe + board)")
    if classifications is not None and len(classifications) != n:
        raise InvalidCardError(
            "classifications debe tener una entrada por héroe"
        )

    def no_advice(i: int, reason: str) -> dict:
        return {
            "hero_index": i,
            "recommendation": NO_ADVICE,
            "rule": None,
            "reason": reason,
            "adjusted_equity": adjusted_equities[i],
        }

    if len(board_cards) < 3:
        return [
            no_advice(i, "Sin board (preflop): el estudio de colisiones "
                         "midió spots de flop; no hay consejo medido.")
            for i in range(n)
        ]

    classes: list[HandClass] = []
    for i in range(n):
        if classifications is not None:
            classes.append(classifications[i])
        else:
            mates = [c for j, h in enumerate(hands) if j != i for c in h]
            classes.append(classify_hand(hands[i], board_cards, dead_cards=mates))

    advice: list[dict | None] = [None] * n
    for i in range(n):
        if not active[i]:
            advice[i] = no_advice(
                i,
                "Ya se retiró: no hay decisión que coordinar; sus "
                "cartas ya cuentan como muertas para el equipo.",
            )

    active_idx = [i for i in range(n) if active[i]]
    set_holders = [
        i
        for i in active_idx
        if classes[i].category == 6 and classes[i].trips_rank is not None
    ]

    def advice_for(i: int, rec: str, rule: str, reason: str) -> dict:
        return {
            "hero_index": i,
            "recommendation": rec,
            "rule": rule,
            "reason": reason,
            "adjusted_equity": adjusted_equities[i],
        }

    covered_by_set_rule: set[int] = set()
    if len(set_holders) == 2:
        low, high = sorted(set_holders, key=lambda i: classes[i].trips_rank)  # type: ignore[arg-type]
        if classes[low].trips_rank == classes[high].trips_rank:
            pass  # misma tercia (trips del board compartido): sin «menor»
        elif classes[high].strong_draw and not classes[low].strong_draw:
            pass  # la mayor trae el proyecto: no medido -> NO_ADVICE abajo
        elif not classes[high].strong_draw and classes[low].strong_draw:
            # Escenario C medido: cede la mayor seca, siempre.
            advice[high] = advice_for(
                high,
                YIELD,
                RULE_TERCIA_SECA_VS_PROYECTO,
                "Tercia mayor seca contra la tercia menor con proyecto "
                "del compañero: ceda siempre. Medido (escenario C, "
                "25,000 reps pareadas): ceder la mayor seca vale "
                "+3.61 ± 0.07 bb/mano al equipo frente a seguir ambos; "
                "la contención solo +0.44 ± 0.02 y ceder al de "
                "proyectos −5.15 ± 0.17. Los triunfos de la seca "
                "canibalizan los del compañero, que además cubre los "
                "runouts de color.",
            )
            advice[low] = advice_for(
                low,
                CONTINUE,
                RULE_TERCIA_SECA_VS_PROYECTO,
                "Su tercia con proyecto es la que captura el dinero "
                "del campo (medido, escenario C: al ceder la mayor "
                "seca, el cobro bruto de esta mano sube de 25.4 a "
                "48.9 bb por repetición): continúe.",
            )
            covered_by_set_rule = {low, high}
        elif not classes[low].strong_draw and not classes[high].strong_draw:
            # Escenario B medido: cede la menor.
            advice[low] = advice_for(
                low,
                YIELD,
                RULE_COLISION_TERCIAS,
                "Dos tercias del equipo sin proyectos: cede la menor. "
                "Medido (escenario B, 25,000 reps pareadas): "
                "+0.62 ± 0.04 bb/mano al equipo frente a seguir "
                "ambos y +0.42 ± 0.05 frente a ceder la mayor; la "
                "tercia menor, siguiendo, cobra 8.1 bb brutas por "
                "24 aportadas (−15.9 marginales).",
            )
            advice[high] = advice_for(
                high,
                CONTINUE,
                RULE_COLISION_TERCIAS,
                "La tercia mayor del equipo continúa; cede la menor "
                "(medido, escenario B: +0.62 ± 0.04 bb/mano al "
                "equipo frente a seguir ambos).",
            )
            covered_by_set_rule = {low, high}

    # Regla de bloqueo para los héroes activos no cubiertos por las
    # reglas de tercias (incluye el caso de un solo héroe en la mano
    # cuyo compañero retirado trae el as).
    for i in active_idx:
        if advice[i] is not None or i in covered_by_set_rule:
            continue
        hc = classes[i]
        if (
            (hc.flush_draw or hc.flush_made)
            and hc.flush_suit is not None
            and hc.flush_high is not None
            and hc.flush_high < 14
        ):
            ace = Card(rank=14, suit=hc.flush_suit)
            holder = next(
                (j for j in range(n) if j != i and ace in hands[j]), None
            )
            if holder is not None:
                estado = "sigue en la mano" if active[holder] else "ya se retiró"
                advice[i] = advice_for(
                    i,
                    CONTINUE,
                    RULE_BLOQUEO_COLOR,
                    f"El as de su palo está en la mano del compañero "
                    f"{holder + 1} ({estado}): ningún rival puede tener "
                    f"un color mayor que el suyo. Medido (escenario A, "
                    f"24,000 sims/celda): con el color completado, la "
                    f"probabilidad de perder contra un color mayor cae "
                    f"a exactamente 0 (era 13.5% contra 3 rivales sin "
                    f"saberlo) y la equity condicional con color sube "
                    f"de 0.654 a 0.780 contra 3 rivales. Juegue su "
                    f"color como si fuera el mayor.",
                )

    for i in range(n):
        if advice[i] is None:
            if i in set_holders and len(set_holders) != 2:
                reason = (
                    "Colisión de tercias fuera del patrón medido (el "
                    "estudio midió dos tercias activas): sin consejo."
                )
            elif i in set_holders:
                reason = (
                    "Configuración de tercias no resuelta por el "
                    "estudio (p. ej. la tercia mayor trae el proyecto "
                    "o ambas comparten rango): sin consejo."
                )
            else:
                reason = (
                    "Ninguna regla medida aplica a esta mano en este "
                    "spot: sin consejo de coordinación (la decisión "
                    "individual sale de su equity ajustada)."
                )
            advice[i] = no_advice(i, reason)
    return [a for a in advice if a is not None]
