"""Grado de nuts de la mano hecha (auditoría Shanky §1.8 / §3.2).

Los perfiles leídos distinguen en cada línea postflop si la mano hecha
es las NUTS, la segunda nuts o una mano hecha «vulnerable»: un color al
rey y un color al as caen en la misma categoría gruesa (COLOR) pero no
valen lo mismo contra rangos que suben, sobre todo en river. Nuestro
sistema tenía la categoría (evaluador) y la equity promedio (que
mezcla todos los desenlaces), pero no esta distinción. Esta función la
calcula con el evaluador que ya tenemos, sin inventar nada:

- La mejor mano ACTUAL del héroe se evalúa con la regla Omaha
  (exactamente 2 de mano + 3 del board, con el board parcial que haya:
  3, 4 o 5 cartas).
- La ESCALERA de manos posibles del board se construye enumerando
  todos los pares de cartas NO vistas (mazo menos la mano del héroe y
  menos el board): cualquier mano rival usa exactamente 2 cartas, así
  que el mejor resultado alcanzable por algún rival es el mejor
  resultado alcanzable por algún par no visto, y los escalones
  siguientes son los demás resultados DISTINTOS de esos pares.
- El grado del héroe cuenta cuántos escalones distintos de esa
  escalera quedan ESTRICTAMENTE por encima de su mano:
  0 → ``NUTS`` (nadie puede tener algo mejor; a lo sumo empatan, y si
  la mano del héroe supera incluso al mejor par no visto — porque las
  cartas de las nuts las trae él — también es NUTS), 1 →
  ``SEGUNDA_NUTS``, 2 o más → ``NO_NUTS``.

Declarado: es el grado contra el board y las cartas conocidas, sin
leer rangos ni historia de la mano (eso lo aportan la equity y, en su
caso, el conteo de subidas). Board simple solamente. En flop/turn el
grado es el de la mano ACTUAL: las cartas por venir pueden cambiar
las nuts, y así se declara en el detalle.

Rendimiento: enumerar los 861 pares no vistos con el evaluador
directo cuesta ~0.45 s en river — demasiado para decidir en mesa —,
así que la escalera se construye con una poda SEGURA
(``_pair_ceiling_class``): cada par trae una cota optimista de la
mejor clase que podría alcanzar (condiciones necesarias sobre el
board completo, sobre-inclusivas); si esa cota ya es una clase peor
que la mano del héroe, el par no puede aportar ningún escalón por
encima y se salta. Los pares restantes se evalúan exactos. El
resultado es idéntico al de la enumeración completa (verificado por
test diferencial contra fuerza bruta en ``test_faltantes.py``) y el
costo típico cae a decenas de milisegundos.
"""

from __future__ import annotations

from dataclasses import dataclass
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
    validate_hole,
)
from .evaluator import _EVALUATOR

#: Grados posibles de la mano hecha respecto a las nuts del board.
GRADE_NUTS = "NUTS"
GRADE_SECOND = "SEGUNDA_NUTS"
GRADE_NOT_NUTS = "NO_NUTS"


def _best_score_partial(hole_ints: Sequence[int], board_ints: Sequence[int]) -> int:
    """Mejor puntuación treys con 2 de la mano + 3 del board disponible.

    ``board_ints`` puede traer 3, 4 o 5 cartas (flop/turn/river): se
    prueban todas las tercias del board disponible. Menor = mejor.
    """
    evaluate = _EVALUATOR.evaluate
    best = 7463  # peor puntuación posible en treys + 1
    for hp in combinations(range(len(hole_ints)), 2):
        for bt in combinations(range(len(board_ints)), 3):
            score = evaluate(
                [],
                [
                    hole_ints[hp[0]],
                    hole_ints[hp[1]],
                    board_ints[bt[0]],
                    board_ints[bt[1]],
                    board_ints[bt[2]],
                ],
            )
            if score < best:
                best = score
                if best == 1:  # escalera real: no se puede mejorar
                    return best
    return best


def _pair_ceiling_class(
    pair: tuple[Card, Card],
    board_rank_count: dict[int, int],
    board_suit_count: dict[str, int],
    board_suit_ranks: dict[str, set[int]],
) -> int:
    """Techo de categoría de un par no visto: la MEJOR clase treys que
    ese par podría alcanzar en este board, como cota optimista.

    Las condiciones son NECESARIAS calculadas sobre el board COMPLETO
    (aunque la mano final use solo 3 de sus cartas): son
    sobre-inclusivas a propósito — pueden decir «posible» de más,
    jamás de menos — así que descartar un par cuyo techo sea una
    clase PEOR que la del héroe es seguro: su mejor puntuación real
    cae en una clase peor y por tanto es mayor (peor) que la del
    héroe. Los pares no descartados se evalúan exactos.
    """
    r1, r2 = pair[0].rank, pair[1].rank
    s1, s2 = pair[0].suit, pair[1].suit
    pair_rank_count: dict[int, int] = {}
    for r in (r1, r2):
        pair_rank_count[r] = pair_rank_count.get(r, 0) + 1
    combined = dict(board_rank_count)
    for r, n in pair_rank_count.items():
        combined[r] = combined.get(r, 0) + n
    board_ranks = set(board_rank_count)

    def _straight_possible(
        rank_set: set[int], anchor_ranks: set[int]
    ) -> bool:
        ranks = set(rank_set)
        if 14 in ranks:
            ranks.add(1)  # el as también vale bajo
        anchors = set(anchor_ranks)
        if 14 in anchors:
            anchors.add(1)
        for low in range(1, 11):
            window = {low, low + 1, low + 2, low + 3, low + 4}
            # La ventana debe cubrirse usando al menos 3 rangos del
            # ancla (solo hay 2 cartas de mano para el resto).
            if len(window & anchors) >= 3 and window <= ranks:
                return True
        return False

    # Escalera de color (clase 1): un palo con 3+ en el board, el par
    # entero de ese palo y ventana de escalera en sus rangos.
    for suit, count in board_suit_count.items():
        if count >= 3 and s1 == suit and s2 == suit:
            suited_ranks = board_suit_ranks[suit] | {r1, r2}
            if _straight_possible(suited_ranks, board_suit_ranks[suit]):
                return 1
    # Póker (2): rango con 2+ en el board que el par completa a 4.
    for r, bc in board_rank_count.items():
        if bc >= 2 and bc + pair_rank_count.get(r, 0) >= 4:
            return 2
    # Full (3): algún rango llega a 3+ (con 1+ del board) y otro a 2+.
    trips = any(
        bc >= 1 and combined[r] >= 3 for r, bc in board_rank_count.items()
    )
    if trips and sum(1 for n in combined.values() if n >= 2) >= 2:
        return 3
    # Color (4): algún palo llega a 5 entre board y par.
    for suit, count in board_suit_count.items():
        extra = (1 if s1 == suit else 0) + (1 if s2 == suit else 0)
        if count + extra >= 5:
            return 4
    # Escalera (5).
    if _straight_possible(board_ranks | {r1, r2}, board_ranks):
        return 5
    # Trío (6): rango con 1+ en el board que llega a 3.
    if any(bc >= 1 and combined[r] >= 3 for r, bc in board_rank_count.items()):
        return 6
    # Doble par (7): dos rangos con 2+.
    if sum(1 for n in combined.values() if n >= 2) >= 2:
        return 7
    # Par (8): algún rango con 2+.
    if any(n >= 2 for n in combined.values()):
        return 8
    return 9


@dataclass(frozen=True)
class NutGrade:
    """Resultado de clasificar la mano hecha por su grado de nuts."""

    grade: str  # GRADE_NUTS | GRADE_SECOND | GRADE_NOT_NUTS
    hero_score: int  # puntuación treys de la mejor mano actual (menor = mejor)
    hero_category: int  # clase treys 1..9 de esa mano
    hero_category_name: str
    nuts_score: int  # mejor puntuación alcanzable por un par no visto
    nuts_category: int
    nuts_category_name: str
    rungs_above: int  # escalones distintos por encima de la mano del héroe
    detail: str

    def to_dict(self) -> dict:
        return {
            "grade": self.grade,
            "hero_category": self.hero_category_name,
            "nuts_category": self.nuts_category_name,
            "rungs_above": self.rungs_above,
            "detail": self.detail,
        }


def nut_grade(
    hand: Sequence[CardLike],
    board: Sequence[CardLike],
    extra_dead: Sequence[CardLike] | None = None,
) -> NutGrade:
    """Clasifica la mano hecha del héroe por cercanía a las nuts.

    ``hand``: mano Omaha de 4, 5 o 6 cartas. ``board``: UN board de
    3, 4 o 5 cartas (con menos de 3 no hay mano hecha que graduar).

    ``extra_dead`` (plomería D1, 2026-11-10): cartas conocidas
    muertas ADEMÁS de la mano y de este board — en doble board, el
    OTRO board y las manos de los compañeros — que también salen
    del conjunto de pares rivales. El grado pasa a medirse contra
    el mazo que de verdad queda (nuts EFECTIVAS: un color al rey
    con el as de ese palo muerto en el otro board es la mayor mano
    posible de este board; un full sobre 444 con el cuarto 4
    muerto fuera no teme ningún póker). Sin el parámetro, la
    referencia es la abstracta de siempre, bit a bit.
    """
    hole_cards = as_cards(hand)
    board_cards = as_cards(board)
    validate_hole(hole_cards, "la mano del héroe")
    if len(board_cards) not in (3, 4, 5):
        raise InvalidCardError(
            f"nut_grade requiere un board de 3, 4 o 5 cartas; "
            f"recibidas: {len(board_cards)}"
        )
    validate_board(board_cards)
    dead_extra = as_cards(extra_dead) if extra_dead else []
    ensure_no_duplicates(
        list(hole_cards) + list(board_cards) + list(dead_extra),
        "mano + board + muertas extra (grado de nuts)",
    )

    board_ints = [c.treys_int for c in board_cards]
    hero_score = _best_score_partial(
        [c.treys_int for c in hole_cards], board_ints
    )
    hero_category = _EVALUATOR.get_rank_class(hero_score)

    known = set(hole_cards) | set(board_cards) | set(dead_extra)
    unseen = [c for c in FULL_DECK if c not in known]
    board_rank_count: dict[int, int] = {}
    board_suit_count: dict[str, int] = {}
    board_suit_ranks: dict[str, set[int]] = {}
    for c in board_cards:
        board_rank_count[c.rank] = board_rank_count.get(c.rank, 0) + 1
        board_suit_count[c.suit] = board_suit_count.get(c.suit, 0) + 1
        board_suit_ranks.setdefault(c.suit, set()).add(c.rank)
    ladder: set[int] = set()
    for pair in combinations(unseen, 2):
        # Poda segura: si el techo de categoría del par es una clase
        # PEOR que la mano del héroe, su mejor puntuación no puede
        # quedar por encima de la del héroe (las clases treys son
        # intervalos ordenados) y no aporta escalones a la escalera.
        ceiling = _pair_ceiling_class(
            pair, board_rank_count, board_suit_count, board_suit_ranks
        )
        if ceiling > hero_category:
            continue
        ladder.add(
            _best_score_partial([pair[0].treys_int, pair[1].treys_int], board_ints)
        )
    if ladder:
        rungs = sorted(ladder)  # menor = mejor
        nuts_score = rungs[0]
        rungs_above = sum(1 for s in rungs if s < hero_score)
    else:
        # Ningún par no visto alcanza siquiera la clase del héroe
        # (p. ej. trae la escalera de color y bloquea la rival): la
        # escalera rival está vacía y el techo es su propia mano.
        nuts_score = hero_score
        rungs_above = 0
    if rungs_above == 0:
        grade = GRADE_NUTS
    elif rungs_above == 1:
        grade = GRADE_SECOND
    else:
        grade = GRADE_NOT_NUTS
    nuts_category = _EVALUATOR.get_rank_class(nuts_score)

    hero_cat_name = _EVALUATOR.class_to_string(hero_category)
    nuts_cat_name = _EVALUATOR.class_to_string(nuts_category)
    street_note = (
        "grado de la mano ACTUAL (quedan cartas por venir: las nuts "
        "pueden cambiar)" if len(board_cards) < 5 else "board completo"
    )
    if grade == GRADE_NUTS:
        detail = (
            f"{hero_cat_name}: son las nuts de este board — ningún par "
            f"de cartas no vistas forma una mano mejor ({street_note})."
        )
    elif grade == GRADE_SECOND:
        detail = (
            f"{hero_cat_name}: es la SEGUNDA nuts — solo la supera "
            f"{nuts_cat_name} (un escalón por encima; {street_note})."
        )
    else:
        detail = (
            f"{hero_cat_name}: NO son las nuts — hay {rungs_above} "
            f"escalones posibles por encima y el techo del board es "
            f"{nuts_cat_name} ({street_note})."
        )
    return NutGrade(
        grade=grade,
        hero_score=hero_score,
        hero_category=hero_category,
        hero_category_name=hero_cat_name,
        nuts_score=nuts_score,
        nuts_category=nuts_category,
        nuts_category_name=nuts_cat_name,
        rungs_above=rungs_above,
        detail=detail,
    )
