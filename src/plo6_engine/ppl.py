"""Intérprete PPL (Shanky Profile Language) para el banco local.

Lee perfiles de bot de Shanky (archivos ``.txt`` con secciones ``custom``,
``preflop``, ``flop``, ``turn``, ``river`` y reglas ``When <cond> <acción>
force``) y los ejecuta como cerebros rivales dentro de NUESTRO banco de
mesas local (``table.py``). Nada de esto se conecta a ninguna sala: es un
intérprete de texto que decide sobre el estado que le pasa nuestra mesa.

ALCANCE (corrección del usuario, 2026-11-05): PLO5 y Holdem. PLO4 y
PLO4 Hi-Lo quedan FUERA por completo. Los perfiles PLO5 (5 cartas) corren
en la mesa Omaha de ``table.py``; los de Holdem comparten el vocabulario
soportado y se ejecutan por la API del intérprete (``table.py`` es una
mesa Omaha: no existe banco Holdem en el motor, se declara tal cual).

SEMÁNTICA IMPLEMENTADA (tal como se implementa, sin adornos):

- Secciones: ``custom`` se evalúa antes que la sección de la calle en
  cada decisión; después va la sección de la calle actual.
- Reglas en orden, con anidamiento por indentación: una línea ``When
  <cond>`` SIN acción es una cabecera; las líneas siguientes con mayor
  indentación son sus hijas y solo se evalúan si la condición de todas
  sus cabeceras se cumple. Las líneas con acción nunca tienen hijas.
- La primera regla de acción cuya condición se cumple EJECUTA su acción
  y detiene la evaluación (todas las acciones reales de los perfiles
  traen ``force``). Si ninguna regla dispara, el intérprete devuelve
  ``None`` y el adaptador aplica el default declarado: check si no hay
  nada que igualar, fold si lo hay.
- Las reglas cuyo "acción" es una variable de usuario (``userxxx``) NO
  son terminales: si su condición se cumple, la variable queda verdadera
  y la evaluación CONTINÚA. Las variables de usuario viven lo que dura
  la mano y se reinician en cada mano nueva.
- ``others`` dentro de un bloque vale verdadero solo si ninguna regla
  hermana anterior de ese mismo bloque tuvo su condición verdadera
  (las asignaciones de usuario cuentan como hermanas).
- ``force delay N``: el ``delay`` se parsea y se ignora (es un retardo
  de clics en el bot original; en el banco no significa nada).
- Acciones sin soporte real en un banco (``beep``, ``sitout``) se tratan
  como "sin acción": se aplica el default declarado. ``betpot`` se lee
  como apuesta del tamaño del bote. ``raisepotforce`` (errata real de
  los perfiles, acción pegada a ``force``) se normaliza a ``raisepot``.
- Reglas que no se pueden parsear o que usan símbolos sin soporte: el
  perfil carga igual, la regla queda marcada ``unsupported`` con el
  motivo y NUNCA dispara (nada falla en silencio: ver ``coverage()``).

UNIDADES (convención declarada): en nuestro banco la unidad monetaria
ES la ciega grande (``big_blind = 1.0`` en ``table.py``). Por tanto
``stacksize`` (stack en ciegas grandes, como manda Shanky),
``amounttocall``, ``potsize``, ``betsize`` y ``totalinvested`` se miden
todos en ciegas grandes y ``bigblindsize = 1.0``. Los perfiles escritos
para límites en dólares se comportan como si la ciega valiera $1.

TAMAÑOS DE APUESTA (convención declarada):
- ``raisepot``: subir al máximo pot-limit (``brain.pot_limit_limits``).
- ``raisemax`` / ``raise allin``: all-in (todo el stack disponible).
- ``raise N`` (número plano): la apuesta TOTAL de la calle queda en
  N × ciega grande (la lectura clásica preflop: «raise 2» = abrir a 2).
- ``raise N%``: subir el bote un N%: el total de la calle es lo que
  falta por igualar más N% del bote actual.
- ``bet N%``: sin apuesta enfrente, apostar N% del bote; con apuesta
  enfrente equivale a ``raise N%``.
- ``bet N`` (número plano): apostar N × ciega grande en total de calle.
- Todo tamaño se recorta a los límites pot-limit reales; si el tamaño
  pedido no supera la apuesta vigente, se degrada a call (o check).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from random import Random
from typing import Iterable, Sequence

from .brain import Action, Decision, DecisionState, pot_limit_limits
from .cards import FULL_DECK, Card, as_cards
from .evaluator import _best_score
from .semillas import semilla_perfil_mano

__all__ = [
    "PPLState",
    "PPLProfile",
    "PPLPlayer",
    "PPLTable",
    "PPLDecision",
    "load_profile",
    "load_profile_player",
    "coverage_report",
    "SUPPORTED_NUMERIC_VARS",
    "SUPPORTED_SYMBOLIC_VARS",
    "SUPPORTED_ATOMS",
]

STREETS = ("preflop", "flop", "turn", "river")
_RANK_CHARS = "23456789TJQKA"
_RANK_VAL = {ch: i + 2 for i, ch in enumerate(_RANK_CHARS)}


# ---------------------------------------------------------------------------
# Estado de decisión para el intérprete
# ---------------------------------------------------------------------------


@dataclass
class PPLState:
    """Todo lo que un perfil PPL puede mirar al decidir.

    El adaptador de mesa lo construye desde el contexto interno de
    ``table.py``; las pruebas y otros bancos pueden construirlo a mano
    (todos los campos salvo mano/board/calle tienen default).
    """

    street: str = "preflop"
    hand: tuple[Card, ...] = ()
    board: tuple[Card, ...] = ()
    flop_board: tuple[Card, ...] = ()  # las 3 del flop (si ya salió)
    turn_board: tuple[Card, ...] = ()  # las 4 hasta el turn (si ya salió)

    pot: float = 0.0  # bote total antes de la acción (ciegas grandes)
    to_call: float = 0.0  # lo que falta por igualar
    hero_stack: float = 0.0  # stack detrás (sin contar lo ya puesto)
    hero_committed_street: float = 0.0  # aportación del héroe en la calle
    total_invested: float = 0.0  # aportación del héroe en toda la mano
    current_bet: float = 0.0  # apuesta vigente de la calle (total)
    last_raise_size: float | None = None
    big_blind: float = 1.0

    position_name: str | None = None  # BTN/SB/BB/UTG/MP/CO (mesa de 6)
    position_rel: str = "middle"  # first | middle | last
    num_opponents: int = 1  # rivales vivos ahora
    opponents_at_table: int = 5  # rivales repartidos al inicio
    opponents_on_flop: int = 0  # rivales vivos al caer el flop
    still_to_act: int = 0  # jugadores por actuar detrás esta calle
    opponent_stacks: tuple[float, ...] = ()  # stacks vivos de los rivales
    opponent_is_allin: bool = False

    # Conteo de acciones de TODOS los jugadores por calle:
    # {calle: {"bets": n, "raises": n, "calls": n, "checks": n, "folds": n}}
    street_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    # Acciones del propio bot en la mano, en orden: (calle, acción)
    hero_actions: list[tuple[str, str]] = field(default_factory=list)
    # Posiciones (orden de acción preflop, 1 = primero en actuar) del
    # primer/último raiser y caller preflop; None si no hubo.
    first_raiser_position: int | None = None
    last_raiser_position: int | None = None
    first_caller_position: int | None = None
    last_caller_position: int | None = None
    # ¿Algún rival igualó en el flop / en el turn?
    opponent_called_on_flop: bool = False
    opponent_called_on_turn: bool = False
    # Subidas de rivales desde la última acción del héroe (calle actual) y
    # llamadas desde la última subida (calle actual); los calcula el banco.
    raises_since_last_play: int = 0
    calls_since_last_raise: int = 0
    # ¿La última acción agresiva preflop fue del héroe?
    preflop_last_aggressor_is_hero: bool = False

    def counts(self, street: str) -> dict[str, int]:
        base = {"bets": 0, "raises": 0, "calls": 0, "checks": 0, "folds": 0}
        base.update(self.street_counts.get(street, {}))
        return base

    @property
    def street_index(self) -> int:
        return STREETS.index(self.street)


# ---------------------------------------------------------------------------
# Patrones de mano / board:  hand = A suited A suited | hand = AK | board = KJT
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _PatternGroup:
    ranks: tuple[int, ...]  # rangos pedidos (vacío si es carta exacta)
    suited: bool = False
    exact: Card | None = None  # carta exacta pedida (p. ej. hand = As)


def _match_groups(
    groups: Sequence[_PatternGroup], cards: Sequence[Card]
) -> bool:
    """¿``cards`` contiene cartas distintas que cumplen todos los grupos?

    Grupo de rangos: cartas distintas con esos rangos (multiconjunto).
    ``suited`` con 2+ cartas: las cartas del grupo comparten palo.
    ``suited`` con 1 carta: el palo de esa carta aparece 2+ veces en
    ``cards`` (el as está "suited" con otra carta de la mano).
    Carta exacta: la carta está presente.
    """
    if not groups:
        return False
    suit_counts: dict[str, int] = {}
    for c in cards:
        suit_counts[c.suit] = suit_counts.get(c.suit, 0) + 1

    def rec(gi: int, used: frozenset[int]) -> bool:
        if gi == len(groups):
            return True
        g = groups[gi]
        if g.exact is not None:
            for i, c in enumerate(cards):
                if i not in used and c == g.exact:
                    if rec(gi + 1, used | {i}):
                        return True
            return False
        need = sorted(g.ranks)
        idxs = [i for i in range(len(cards)) if i not in used]
        for combo in combinations(idxs, len(need)):
            if sorted(cards[i].rank for i in combo) != need:
                continue
            if g.suited:
                if len(need) == 1:
                    if suit_counts[cards[combo[0]].suit] < 2:
                        continue
                elif len({cards[i].suit for i in combo}) != 1:
                    continue
            if rec(gi + 1, used | set(combo)):
                return True
        return False

    return rec(0, frozenset())


def _parse_pattern(tokens: list[str], i: int) -> tuple[tuple[_PatternGroup, ...], int]:
    """Parsea el patrón tras ``hand =`` / ``board =`` desde los tokens.

    Devuelve (grupos, siguiente_índice). Cada grupo es un token de rangos
    (``AK``, ``3344``, ``A2suited``...) opcionalmente seguido de ``suited``,
    o una carta exacta (``As``, ``Kd``...).
    """
    groups: list[_PatternGroup] = []
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        low = tok.lower()
        if low == "suited" and groups:
            last = groups[-1]
            groups[-1] = _PatternGroup(last.ranks, True, last.exact)
            i += 1
            continue
        suited = False
        core = tok
        if low.endswith("suited") and len(tok) > 6:
            suited = True
            core = tok[: -len("suited")]
        if (
            len(core) == 2
            and core[0].upper() in _RANK_VAL
            and core[1] in "shdc"
            and core[1] != core[0]
            and not (core[0].isdigit() and core[1] == "s" and False)
        ):
            # Carta exacta: rango + palo en minúscula (As, Kd, Th...)
            # Ojo: "As" también podría leerse como rango A + ... no hay
            # rango 's': si el 2º char es un palo, es carta exacta.
            groups.append(
                _PatternGroup((), suited, Card(_RANK_VAL[core[0].upper()], core[1]))
            )
            i += 1
            continue
        if core and all(ch.upper() in _RANK_VAL for ch in core):
            ranks = tuple(_RANK_VAL[ch.upper()] for ch in core)
            groups.append(_PatternGroup(ranks, suited))
            i += 1
            continue
        break
    return tuple(groups), i


# ---------------------------------------------------------------------------
# Hechos de la mano y del board (átomos have* / *onboard / *possible)
# ---------------------------------------------------------------------------

_RC_STRAIGHT_FLUSH = 1
_RC_QUADS = 2
_RC_FULL_HOUSE = 3
_RC_FLUSH = 4
_RC_STRAIGHT = 5
_RC_TRIPS = 6
_RC_TWO_PAIR = 7
_RC_PAIR = 8
_RC_HIGH = 9


from functools import lru_cache as _lru_cache
from treys import Evaluator as _TreysEvaluator

_TREYS = _TreysEvaluator()


@_lru_cache(maxsize=8192)
def _score_cached(
    hole: tuple[Card, ...], board: tuple[Card, ...]
) -> tuple[int, tuple[Card, ...]] | None:
    if len(board) < 3 or len(hole) < 2:
        return None
    hole_ints = [c.treys_int for c in hole]
    board_ints = [c.treys_int for c in board]
    best_score = 7463
    best_cards: tuple[Card, ...] | None = None
    for hp in combinations(range(len(hole)), 2):
        for bt in combinations(range(len(board)), 3):
            score = _TREYS.evaluate(
                [],
                [hole_ints[hp[0]], hole_ints[hp[1]],
                 board_ints[bt[0]], board_ints[bt[1]], board_ints[bt[2]]],
            )
            if score < best_score:
                best_score = score
                best_cards = (hole[hp[0]], hole[hp[1]],
                              board[bt[0]], board[bt[1]], board[bt[2]])
                if best_score == 1:
                    return best_score, best_cards
    return best_score, best_cards


def _score_vs_board(hole: Sequence[Card], board: Sequence[Card]) -> tuple[int, tuple[Card, ...]] | None:
    """Mejor puntuación treys usando exactamente 2 de ``hole`` y 3 de ``board``.

    Con board de 3/4/5 cartas. Devuelve (score, las 5 cartas elegidas).
    No se usa ``evaluator._best_score``: sus índices precalculados suponen
    un board de exactamente 5 cartas; aquí el bucle es propio y vale para
    flop (3), turn (4) y river (5), con caché por (mano, board).
    """
    return _score_cached(tuple(hole), tuple(board))


def _rank_class(score: int) -> int:
    # ``get_rank_class`` es función pura de la puntuación (constantes de
    # clase de treys): se usa el evaluador compartido ``_TREYS``. Crear
    # un ``Evaluator`` por llamada reconstruía las tablas de búsqueda
    # enteras (~8 ms por llamada; anomalía A-003).
    return _TREYS.get_rank_class(score)


def _windows() -> list[frozenset[int]]:
    """Las 10 ventanas de escalera (conjuntos de 5 rangos)."""
    wins = []
    for top in range(14, 5, -1):
        wins.append(frozenset((top, top - 1, top - 2, top - 3, top - 4)))
    wins.append(frozenset((14, 5, 4, 3, 2)))  # rueda A-2-3-4-5
    return wins


_WINDOWS = _windows()


def _straight_top(ranks: Iterable[int]) -> int | None:
    """Rango alto de la escalera contenida en ``ranks`` (5 en la rueda)."""
    rs = set(ranks)
    for w in _WINDOWS:
        if w <= rs:
            return 5 if w == frozenset((14, 5, 4, 3, 2)) else max(w)
    return None


class _Facts:
    """Hechos derivados de (mano, board), calculados una vez por decisión."""

    def __init__(self, hand: Sequence[Card], board: Sequence[Card]) -> None:
        self.hand = tuple(hand)
        self.board = tuple(board)
        self._nuts_cache: int | None = None
        self._draws_cache: dict | None = None

    # -- mano sola -----------------------------------------------------------
    @property
    def hand_rank_counts(self) -> dict[int, int]:
        out: dict[int, int] = {}
        for c in self.hand:
            out[c.rank] = out.get(c.rank, 0) + 1
        return out

    @property
    def suits_in_hand(self) -> int:
        out: dict[str, int] = {}
        for c in self.hand:
            out[c.suit] = out.get(c.suit, 0) + 1
        return max(out.values(), default=0)

    def _hand_straight_span(self, size: int, span: int) -> bool:
        ranks = {c.rank for c in self.hand}
        ranks_low = {1 if r == 14 else r for r in ranks}
        for base in (ranks, ranks_low):
            distinct = sorted(base)
            for combo in combinations(distinct, size):
                if combo[-1] - combo[0] == span:
                    return True
        return False

    # -- board ---------------------------------------------------------------
    @property
    def board_rank_counts(self) -> dict[int, int]:
        out: dict[int, int] = {}
        for c in self.board:
            out[c.rank] = out.get(c.rank, 0) + 1
        return out

    @property
    def suits_on_board(self) -> int:
        out: dict[str, int] = {}
        for c in self.board:
            out[c.suit] = out.get(c.suit, 0) + 1
        return max(out.values(), default=0)

    def board_straight_window_count(self, board: Sequence[Card] | None = None) -> int:
        """Nº de rangos que, añadidos al board, meten 4+ cartas en una ventana."""
        b = self.board if board is None else board
        ranks = {c.rank for c in b}
        hits = set()
        for r in range(2, 15):
            if r in ranks:
                continue
            grown = ranks | {r}
            for w in _WINDOWS:
                if len(w & grown) >= 4 and len(w & ranks) >= 3:
                    hits.add(r)
                    break
        return len(hits)

    def straight_possible(self, board: Sequence[Card] | None = None) -> bool:
        b = self.board if board is None else board
        ranks = {c.rank for c in b}
        return any(len(w & ranks) >= 3 for w in _WINDOWS)

    def one_card_straight_possible(self, board: Sequence[Card] | None = None) -> bool:
        b = self.board if board is None else board
        ranks = {c.rank for c in b}
        return any(len(w & ranks) == 4 for w in _WINDOWS)

    # -- mano hecha (con board) ----------------------------------------------
    @property
    def best(self) -> tuple[int, tuple[Card, ...]] | None:
        return _score_vs_board(self.hand, self.board)

    @property
    def rank_class(self) -> int | None:
        b = self.best
        return None if b is None else _rank_class(b[0])

    def _pair_ranks_of_best(self) -> list[int]:
        """Rangos con pareja+ dentro de las 5 cartas de la mejor mano."""
        b = self.best
        if b is None:
            return []
        counts: dict[int, int] = {}
        for c in b[1]:
            counts[c.rank] = counts.get(c.rank, 0) + 1
        return sorted((r for r, n in counts.items() if n >= 2), reverse=True)

    def _best_hole_cards(self) -> tuple[Card, ...]:
        b = self.best
        if b is None:
            return ()
        hs = set(self.hand)
        return tuple(c for c in b[1] if c in hs)

    def _set_rank(self) -> int | None:
        """Rango de la tercia si es set (2 de la mano + 1 del board)."""
        if self.rank_class != _RC_TRIPS:
            return None
        pr = self._pair_ranks_of_best()
        if not pr:
            return None
        rank = pr[0]
        if sum(1 for c in self.hand if c.rank == rank) == 2:
            return rank
        return None

    # -- nuts ------------------------------------------------------------------
    def nuts_score(self) -> int | None:
        """Mejor puntuación posible para un rival (2 cartas cualesquiera)."""
        if self._nuts_cache is not None:
            return self._nuts_cache
        if len(self.board) < 3:
            return None
        seen = set(self.hand) | set(self.board)
        unseen = [c for c in FULL_DECK if c not in seen]
        best: int | None = None
        for two in combinations(unseen, 2):
            got = _score_vs_board(two, self.board)
            if got is not None and (best is None or got[0] < best):
                best = got[0]
                if best == 1:
                    break
        self._nuts_cache = best
        return best

    def _flush_nut_rank(self) -> int | None:
        """Posición del color del héroe entre los colores posibles (1=nuts)."""
        b = self.best
        if b is None or self.rank_class != _RC_FLUSH:
            return None
        hero_score = b[0]
        # El palo del color: el que domina el board (3+ cartas)
        suit_counts: dict[str, int] = {}
        for c in self.board:
            suit_counts[c.suit] = suit_counts.get(c.suit, 0) + 1
        suit = max(suit_counts, key=lambda s: suit_counts[s])
        seen = set(self.hand) | set(self.board)
        unseen_suited = [c for c in FULL_DECK if c.suit == suit and c not in seen]
        better: set[int] = set()
        for two in combinations(unseen_suited, 2):
            got = _score_vs_board(two, self.board)
            if got is not None and _rank_class(got[0]) in (_RC_FLUSH, _RC_STRAIGHT_FLUSH) and got[0] < hero_score:
                better.add(got[0])
        return 1 + len(better)

    def _straight_nut_rank(self) -> int | None:
        b = self.best
        if b is None or self.rank_class != _RC_STRAIGHT:
            return None
        hero_score = b[0]
        seen = set(self.hand) | set(self.board)
        unseen = [c for c in FULL_DECK if c not in seen]
        better: set[int] = set()
        for two in combinations(unseen, 2):
            got = _score_vs_board(two, self.board)
            if got is not None and _rank_class(got[0]) == _RC_STRAIGHT and got[0] < hero_score:
                better.add(got[0])
        return 1 + len(better)

    # -- proyectos (draws) ------------------------------------------------------
    def draws(self) -> dict:
        """Outs y proyectos del héroe sobre el board actual (3 o 4 cartas)."""
        if self._draws_cache is not None:
            return self._draws_cache
        out = {
            "flush_draw": False, "flush_draw_suit": None, "flush_draw_rank": None,
            "backdoor_flush": False, "backdoor_nut": False,
            "straight_outs": 0, "nut_straight_draw": False,
        }
        if len(self.board) not in (3, 4):
            self._draws_cache = out
            return out
        seen = set(self.hand) | set(self.board)
        unseen = [c for c in FULL_DECK if c not in seen]
        # Color: en Omaha el proyecto exige 2 cartas del palo en la mano.
        hand_suits: dict[str, list[Card]] = {}
        for c in self.hand:
            hand_suits.setdefault(c.suit, []).append(c)
        board_suits: dict[str, int] = {}
        for c in self.board:
            board_suits[c.suit] = board_suits.get(c.suit, 0) + 1
        for suit, hcards in hand_suits.items():
            if len(hcards) != 2:
                continue
            bs = board_suits.get(suit, 0)
            if bs == 2 or (len(self.board) == 4 and bs == 2):
                out["flush_draw"] = True
                out["flush_draw_suit"] = suit
                hero_top = max(c.rank for c in hcards)
                higher_unseen = [
                    c for c in unseen if c.suit == suit and c.rank > hero_top
                ]
                out["flush_draw_rank"] = 1 + len(higher_unseen)
            if len(self.board) == 3 and bs == 1:
                out["backdoor_flush"] = True
                hero_top = max(c.rank for c in hcards)
                if not any(c.suit == suit and c.rank > hero_top for c in unseen):
                    out["backdoor_nut"] = True
        # Escalera: cartas que al salir le dan escalera (o mejor) al héroe.
        straight_outs = 0
        nut_draw = False
        for c in unseen:
            got = _score_vs_board(self.hand, tuple(self.board) + (c,))
            if got is None:
                continue
            rc = _rank_class(got[0])
            if rc in (_RC_STRAIGHT, _RC_STRAIGHT_FLUSH):
                straight_outs += 1
                new_board = tuple(self.board) + (c,)
                hero_ranks = {x.rank for x in got[1]}
                top = _straight_top(hero_ranks)
                # ¿Puede alguien tener una escalera mayor en ese board?
                board_ranks = {x.rank for x in new_board}
                best_top = None
                for w in _WINDOWS:
                    if len(w & board_ranks) >= 3:
                        t = 5 if w == frozenset((14, 5, 4, 3, 2)) else max(w)
                        if best_top is None or t > best_top:
                            best_top = t
                if top is not None and best_top is not None and top >= best_top:
                    nut_draw = True
        out["straight_outs"] = straight_outs
        out["nut_straight_draw"] = nut_draw
        self._draws_cache = out
        return out


# ---------------------------------------------------------------------------
# Resolución de variables y átomos
# ---------------------------------------------------------------------------


def _hero_last_action(state: PPLState, street: str | None = None) -> str:
    for st, act in reversed(state.hero_actions):
        if street is None or st == street:
            return act
    return "none"


def _hero_did(state: PPLState, street: str, kinds: tuple[str, ...]) -> bool:
    return any(st == street and act in kinds for st, act in state.hero_actions)


def _numeric_var(name: str, state: PPLState, facts: dict[str, _Facts], rng: Random) -> float | None:
    now = state.counts(state.street)
    if name == "stacksize":
        return state.hero_stack
    if name == "amounttocall":
        return state.to_call
    if name == "potsize":
        return state.pot
    if name == "betsize":
        return state.current_bet
    if name == "totalinvested":
        return state.total_invested
    if name == "bigblindsize":
        return state.big_blind
    if name == "raises":
        return float(now["raises"])
    if name == "bets":
        return float(now["bets"])
    if name == "calls":
        return float(now["calls"])
    if name == "checks":
        return float(now["checks"])
    if name == "folds":
        return float(now["folds"])
    if name == "raisesonflop":
        return float(state.counts("flop")["raises"])
    if name == "raisesonturn":
        return float(state.counts("turn")["raises"])
    if name == "raisessincelastplay":
        return float(state.raises_since_last_play)
    if name == "callssincelastraise":
        return float(state.calls_since_last_raise)
    if name == "stilltoact":
        return float(state.still_to_act)
    if name == "opponents":
        return float(state.num_opponents)
    if name == "opponentsattable":
        return float(state.opponents_at_table)
    if name == "opponentsonflop":
        return float(state.opponents_on_flop)
    if name == "suitsinhand":
        return float(facts["now"].suits_in_hand)
    if name == "suitsonboard":
        return float(facts["now"].suits_on_board)
    if name == "suitsonflop":
        return float(facts["flop"].suits_on_board) if "flop" in facts else 0.0
    if name == "overcards":
        f = facts["now"]
        if not f.board:
            return 0.0
        top = max(c.rank for c in f.board)
        return float(sum(1 for c in f.hand if c.rank > top))
    if name == "overcardsonboard":
        f = facts["now"]
        if not f.hand:
            return 0.0
        top = max(c.rank for c in f.hand)
        return float(sum(1 for c in f.board if c.rank > top))
    if name == "random":
        return float(rng.randint(1, 100))
    if name == "maxopponentstacksize" or name == "maxcurrentopponentstacksize":
        return max(state.opponent_stacks, default=0.0)
    if name == "minopponentstacksize":
        return min(state.opponent_stacks, default=0.0)
    if name == "opponentswithhigherstack":
        return float(sum(1 for s in state.opponent_stacks if s > state.hero_stack))
    if name == "firstraiserposition":
        return float(state.first_raiser_position or 0)
    if name == "lastraiserposition":
        return float(state.last_raiser_position or 0)
    if name == "firstcallerposition":
        return float(state.first_caller_position or 0)
    if name == "lastcallerposition":
        return float(state.last_caller_position or 0)
    if name == "botsactionsonthisround":
        return float(sum(1 for st, _ in state.hero_actions if st == state.street))
    if name == "botsactionsonflop":
        return float(sum(1 for st, _ in state.hero_actions if st == "flop"))
    if name == "botsactionspreflop":
        return float(sum(1 for st, _ in state.hero_actions if st == "preflop"))
    if name == "betmin":
        return state.big_blind
    if name == "betmax":
        return state.pot
    if name == "raisemin":
        return state.current_bet + state.big_blind
    if name == "nutfullhouseorfourofakind":
        f = facts["now"]
        if f.rank_class not in (_RC_FULL_HOUSE, _RC_QUADS):
            return 0.0
        nuts = f.nuts_score()
        best = f.best
        if nuts is None or best is None:
            return 0.0
        if best[0] < nuts:
            return 2.0
        if best[0] == nuts:
            return 1.0
        return 0.0
    return None


def _symbolic_var(name: str, state: PPLState) -> str | None:
    if name == "position":
        return state.position_rel
    if name == "botslastaction":
        return _hero_last_action(state)
    if name == "botslastpreflopaction":
        return _hero_last_action(state, "preflop")
    return None


def _pair_atom(name: str, f: _Facts) -> bool | None:
    """Átomos de pareja/set según la mejor mano (ver docs/ppl.md)."""
    rc = f.rank_class
    if rc is None:
        return False
    board_ranks = sorted({c.rank for c in f.board}, reverse=True)
    pair_ranks = f._pair_ranks_of_best()
    hole_ranks = {c.rank for c in f.hand}
    set_rank = f._set_rank()

    def board_idx(rank: int) -> int | None:
        return board_ranks.index(rank) if rank in board_ranks else None

    if name == "havetopset":
        return set_rank is not None and board_ranks and set_rank == board_ranks[0]
    if name == "have2ndtopset":
        return set_rank is not None and len(board_ranks) > 1 and set_rank == board_ranks[1]
    if name == "have3rdtopset":
        return set_rank is not None and len(board_ranks) > 2 and set_rank == board_ranks[2]
    if name == "havebottomset":
        return set_rank is not None and board_ranks and set_rank == board_ranks[-1]
    if name == "haveset":
        return set_rank is not None
    if name == "havetrips":
        return rc == _RC_TRIPS and set_rank is None
    if name in ("havetoppair", "have2ndtoppair", "have3rdtoppair",
                "have4thtoppair", "have5thtoppair", "havebottompair"):
        if rc not in (_RC_PAIR, _RC_TWO_PAIR):
            return False
        wanted = {
            "havetoppair": 0,
            "have2ndtoppair": 1,
            "have3rdtoppair": 2,
            "have4thtoppair": 3,
            "have5thtoppair": 4,
        }.get(name)
        for pr in pair_ranks:
            if pr not in hole_ranks:
                continue
            idx = board_idx(pr)
            if idx is None:
                continue
            if name == "havebottompair" and idx == len(board_ranks) - 1 and len(board_ranks) > 1:
                return True
            if wanted is not None and idx == wanted:
                return True
        return False
    if name == "havetoptwopair":
        return (
            rc == _RC_TWO_PAIR
            and len(board_ranks) > 1
            and set(pair_ranks) == {board_ranks[0], board_ranks[1]}
        )
    if name == "haveoverpair":
        if rc != _RC_PAIR or not pair_ranks:
            return False
        pr = pair_ranks[0]
        return (
            sum(1 for c in f.hand if c.rank == pr) == 2
            and bool(board_ranks)
            and pr > board_ranks[0]
        )
    if name in ("have2ndoverpair", "have3rdoverpair", "have4thoverpair", "have5thoverpair"):
        if not board_ranks:
            return False
        overs = {
            r for r, n in f.hand_rank_counts.items() if n >= 2 and r > board_ranks[0]
        }
        need = {"have2ndoverpair": 2, "have3rdoverpair": 3,
                "have4thoverpair": 4, "have5thoverpair": 5}[name]
        return len(overs) >= need
    if name == "haveunderpair":
        if rc != _RC_PAIR or not board_ranks:
            return False
        low = board_ranks[-1]
        return any(
            n >= 2 and r < low and r in pair_ranks
            for r, n in f.hand_rank_counts.items()
        )
    if name == "havetopnonboardpairedpair":
        return _pair_atom("haveoverpair", f)
    return None


def _kicker_atom(name: str, f: _Facts) -> bool | None:
    if name not in (
        "havebestkicker", "havebestkickerorbetter",
        "have2ndbestkicker", "have2ndbestkickerorbetter",
        "have3rdbestkicker", "have3rdbestkickerorbetter",
    ):
        return None
    if f.rank_class not in (_RC_PAIR, _RC_TWO_PAIR, _RC_TRIPS):
        return False
    best = f.best
    if best is None:
        return False
    pair_ranks = set(f._pair_ranks_of_best())
    side = [c for c in best[1] if c.rank not in pair_ranks]
    hole_side = [c.rank for c in side if c in set(f.hand)]
    if not hole_side:
        return False
    kicker = max(hole_side)
    used = {c.rank for c in f.hand} | {c.rank for c in f.board}
    higher_available = sum(1 for r in range(kicker + 1, 15) if r not in used)
    if name in ("havebestkicker", "havebestkickerorbetter"):
        return higher_available == 0
    if name in ("have2ndbestkicker", "have2ndbestkickerorbetter"):
        return higher_available <= 1
    return higher_available <= 2


def _have_atom(name: str, f: _Facts, state: PPLState) -> bool | None:
    rc = f.rank_class
    if name == "havepair":
        return rc == _RC_PAIR
    if name == "havetwopair":
        return rc == _RC_TWO_PAIR
    if name == "havefullhouse":
        return rc == _RC_FULL_HOUSE
    if name == "haveflush":
        return rc == _RC_FLUSH
    if name == "havestraight":
        return rc == _RC_STRAIGHT
    if name == "havequads":
        return rc == _RC_QUADS
    if name == "havestraightflush":
        return rc == _RC_STRAIGHT_FLUSH
    if name == "havenothing":
        return rc == _RC_HIGH
    if name == "havenuts":
        if rc is None:
            return False
        nuts = f.nuts_score()
        best = f.best
        return nuts is not None and best is not None and best[0] <= nuts
    if name == "havenutstraightflush":
        if rc != _RC_STRAIGHT_FLUSH:
            return False
        nuts = f.nuts_score()
        best = f.best
        return nuts is not None and best is not None and best[0] <= nuts
    if name in ("havenutflush", "have2ndnutflush", "have3rdnutflush",
                "have4thnutflush", "have5thnutflush"):
        rank = f._flush_nut_rank()
        if rank is None:
            return False
        return rank == {"havenutflush": 1, "have2ndnutflush": 2,
                        "have3rdnutflush": 3, "have4thnutflush": 4,
                        "have5thnutflush": 5}[name]
    if name in ("havenutstraight", "have2ndnutstraight", "haveunderstraight"):
        rank = f._straight_nut_rank()
        if rank is None:
            return False
        if name == "havenutstraight":
            return rank == 1
        if name == "have2ndnutstraight":
            return rank == 2
        return rank >= 3
    pair = _pair_atom(name, f)
    if pair is not None:
        return pair
    kick = _kicker_atom(name, f)
    if kick is not None:
        return kick
    # Proyectos
    d = f.draws()
    if name == "haveflushdraw":
        return bool(d["flush_draw"])
    if name in ("havenutflushdraw", "have2ndnutflushdraw", "have3rdnutflushdraw",
                "have4thnutflushdraw", "have5thnutflushdraw"):
        if not d["flush_draw"]:
            return False
        return d["flush_draw_rank"] == {
            "havenutflushdraw": 1, "have2ndnutflushdraw": 2,
            "have3rdnutflushdraw": 3, "have4thnutflushdraw": 4,
            "have5thnutflushdraw": 5}[name]
    if name == "havebackdoorflushdraw":
        return bool(d["backdoor_flush"])
    if name == "havebackdoornutflushdraw":
        return bool(d["backdoor_flush"] and d["backdoor_nut"])
    if name == "havestraightdraw":
        return d["straight_outs"] >= 4
    if name == "haveinsidestraightdraw":
        return d["straight_outs"] == 4
    if name == "havenutstraightdraw":
        return bool(d["nut_straight_draw"])
    if name == "haveinsidenutstraightdraw":
        return d["straight_outs"] == 4 and bool(d["nut_straight_draw"])
    if name == "have10outstraightdraw":
        return d["straight_outs"] >= 10
    if name == "have12outstraightdraw":
        return d["straight_outs"] >= 12
    if name == "have16outstraightdraw":
        return d["straight_outs"] >= 16
    return None


def _board_atom(name: str, f: _Facts) -> bool | None:
    counts = f.board_rank_counts
    if name == "paironboard":
        return any(n >= 2 for n in counts.values())
    if name == "tripsonboard":
        return any(n >= 3 for n in counts.values())
    if name == "quadsonboard":
        return any(n >= 4 for n in counts.values())
    if name == "twopaironboard":
        return sum(1 for n in counts.values() if n >= 2) >= 2
    if name == "flushpossible":
        return f.suits_on_board >= 3
    if name == "flushonboard":
        return len(f.board) == 5 and f.suits_on_board == 5
    if name == "straightpossible" or name == "threecardstraightonboard":
        return f.straight_possible()
    if name == "straightonboard":
        return len(f.board) == 5 and _straight_top([c.rank for c in f.board]) is not None
    if name == "fullhouseonboard":
        return sorted(counts.values(), reverse=True)[:2] == [3, 2]
    if name == "onecardflushpossible":
        return f.suits_on_board == 4
    if name == "onecardstraightpossible":
        return f.one_card_straight_possible()
    if name == "onlyonestraightpossible":
        return f.board_straight_window_count() == 1
    if name in ("straightflushpossiblebyothers", "straightflushpossible"):
        by_suit: dict[str, list[int]] = {}
        for c in f.board:
            by_suit.setdefault(c.suit, []).append(c.rank)
        return any(
            len(ranks) >= 3 and any(len(w & set(ranks)) >= 3 for w in _WINDOWS)
            for ranks in by_suit.values()
        )
    return None


SUPPORTED_NUMERIC_VARS = {
    "stacksize", "amounttocall", "potsize", "betsize", "totalinvested",
    "bigblindsize", "raises", "bets", "calls", "checks", "folds",
    "raisesonflop", "raisesonturn", "raisessincelastplay",
    "callssincelastraise", "stilltoact", "opponents", "opponentsattable",
    "opponentsonflop", "suitsinhand", "suitsonboard", "suitsonflop",
    "overcards", "overcardsonboard", "random", "maxopponentstacksize",
    "maxcurrentopponentstacksize", "minopponentstacksize",
    "opponentswithhigherstack", "firstraiserposition",
    "lastraiserposition", "firstcallerposition", "lastcallerposition",
    "betmin", "betmax", "raisemin", "nutfullhouseorfourofakind",
    "botsactionsonthisround", "botsactionsonflop", "botsactionspreflop",
}
SUPPORTED_SYMBOLIC_VARS = {"position", "botslastaction", "botslastpreflopaction"}
SUPPORTED_ATOMS = {
    # mano (preflop)
    "pairinhand", "tripsinhand", "twopairinhand", "fourcardstraightinhand",
    "fourcardswith1gapinhand", "threecardstraightinhand",
    "threecardswith1gapinhand",
    # posición escrita como un token
    "inbigblind", "insmallblind", "inbutton",
    # board (calle actual y fotos de flop/turn se añaden con sufijo)
    "paironboard", "tripsonboard", "quadsonboard", "twopaironboard",
    "flushpossible", "flushonboard", "straightpossible",
    "threecardstraightonboard", "straightonboard", "fullhouseonboard",
    "onecardflushpossible", "onecardstraightpossible",
    "onlyonestraightpossible", "straightflushpossiblebyothers",
    "straightflushpossible",
    # mano hecha y proyectos (familia have*)
    "havepair", "havetwopair", "havefullhouse", "haveflush", "havestraight",
    "havequads", "havestraightflush", "havenothing", "havenuts",
    "havenutstraightflush",
    "havenutflush", "have2ndnutflush", "have3rdnutflush", "have4thnutflush",
    "have5thnutflush", "havenutstraight", "have2ndnutstraight",
    "haveunderstraight", "haveset", "havetrips", "havetopset",
    "have2ndtopset", "have3rdtopset", "havebottomset", "havetoppair",
    "have2ndtoppair", "have3rdtoppair", "have4thtoppair", "have5thtoppair",
    "havebottompair", "havetoptwopair",
    "haveoverpair", "have2ndoverpair", "have3rdoverpair", "have4thoverpair",
    "have5thoverpair", "haveunderpair", "havetopnonboardpairedpair",
    "havebestkicker", "havebestkickerorbetter", "have2ndbestkicker",
    "have2ndbestkickerorbetter", "have3rdbestkicker",
    "have3rdbestkickerorbetter", "haveflushdraw", "havenutflushdraw",
    "have2ndnutflushdraw", "have3rdnutflushdraw", "have4thnutflushdraw",
    "have5thnutflushdraw", "havebackdoorflushdraw",
    "havebackdoornutflushdraw", "havestraightdraw", "haveinsidestraightdraw",
    "havenutstraightdraw", "haveinsidenutstraightdraw",
    "have10outstraightdraw", "have12outstraightdraw", "have16outstraightdraw",
    # historia de la mano
    "raisesbeforeflop", "nobettingonflop", "nobettingonturn",
    "botraisedbeforeflop", "botraisedonflop", "botraisedonturn",
    "botcalledbeforeflop", "botislastraiser", "opponentisallin",
    "hadoverpaironflop", "hadtoppaironflop", "calledonflop", "calledonturn",
    "opponentcalledonturn",
    # fotos del flop
    "acepresentonflop", "kingpresentonflop", "queenpresentonflop",
    "twoofonesuitpresentonflop", "paironflop", "flushpossibleonflop",
    "straightpossibleonflop", "morethanonestraightpossibleonflop",
    "paironturn", "flushpossibleonturn", "straightpossibleonturn",
    "morethanonestraightpossibleonturn", "onecardstraightpossibleonturn",
    "topflopcardpairedonturn", "rivercardisovercardtoboard",
    "uncoordinatedflop",
}


def _atom_value(
    name: str, state: PPLState, facts: dict[str, _Facts]
) -> bool | None:
    f = facts["now"]
    # Mano / preflop
    if name == "pairinhand":
        return any(n >= 2 for n in f.hand_rank_counts.values())
    if name == "tripsinhand":
        return any(n >= 3 for n in f.hand_rank_counts.values())
    if name == "twopairinhand":
        return sum(1 for n in f.hand_rank_counts.values() if n >= 2) >= 2
    if name == "fourcardstraightinhand":
        return f._hand_straight_span(4, 3)
    if name == "fourcardswith1gapinhand":
        return f._hand_straight_span(4, 4)
    if name == "threecardstraightinhand":
        return f._hand_straight_span(3, 2)
    if name == "threecardswith1gapinhand":
        return f._hand_straight_span(3, 3)
    if name == "inbigblind":
        return state.position_name == "BB"
    if name == "insmallblind":
        return state.position_name == "SB"
    if name == "inbutton":
        return state.position_name == "BTN"
    # Historia
    if name == "raisesbeforeflop":
        c = state.counts("preflop")
        return (c["bets"] + c["raises"]) > 0
    if name == "nobettingonflop":
        c = state.counts("flop")
        return (c["bets"] + c["raises"]) == 0
    if name == "nobettingonturn":
        c = state.counts("turn")
        return (c["bets"] + c["raises"]) == 0
    if name == "botraisedbeforeflop":
        return _hero_did(state, "preflop", ("bet", "raise"))
    if name == "botraisedonflop":
        return _hero_did(state, "flop", ("bet", "raise"))
    if name == "botraisedonturn":
        return _hero_did(state, "turn", ("bet", "raise"))
    if name == "botcalledbeforeflop":
        return _hero_did(state, "preflop", ("call",))
    if name == "botislastraiser":
        return state.preflop_last_aggressor_is_hero
    if name == "opponentisallin":
        return state.opponent_is_allin
    if name == "calledonflop":
        return state.opponent_called_on_flop
    if name == "calledonturn" or name == "opponentcalledonturn":
        return state.opponent_called_on_turn
    if name == "hadoverpaironflop":
        return "flop" in facts and bool(_pair_atom("haveoverpair", facts["flop"]))
    if name == "hadtoppaironflop":
        return "flop" in facts and bool(_pair_atom("havetoppair", facts["flop"]))
    # Fotos de calles anteriores
    if name in ("paironflop", "flushpossibleonflop", "straightpossibleonflop",
                "morethanonestraightpossibleonflop"):
        if "flop" not in facts:
            return False
        ff = facts["flop"]
        if name == "morethanonestraightpossibleonflop":
            return ff.board_straight_window_count() >= 2
        return {
            "paironflop": any(n >= 2 for n in ff.board_rank_counts.values()),
            "flushpossibleonflop": ff.suits_on_board >= 3,
            "straightpossibleonflop": ff.straight_possible(),
        }[name]
    if name in ("paironturn", "flushpossibleonturn", "straightpossibleonturn",
                "morethanonestraightpossibleonturn", "onecardstraightpossibleonturn"):
        if "turn" not in facts:
            return False
        tf = facts["turn"]
        if name == "morethanonestraightpossibleonturn":
            return tf.board_straight_window_count() >= 2
        if name == "onecardstraightpossibleonturn":
            return tf.one_card_straight_possible()
        return {
            "paironturn": any(n >= 2 for n in tf.board_rank_counts.values()),
            "flushpossibleonturn": tf.suits_on_board >= 3,
            "straightpossibleonturn": tf.straight_possible(),
        }[name]
    if name == "acepresentonflop":
        return "flop" in facts and any(c.rank == 14 for c in state.flop_board)
    if name == "kingpresentonflop":
        return "flop" in facts and any(c.rank == 13 for c in state.flop_board)
    if name == "queenpresentonflop":
        return "flop" in facts and any(c.rank == 12 for c in state.flop_board)
    if name == "twoofonesuitpresentonflop":
        return "flop" in facts and facts["flop"].suits_on_board >= 2
    if name == "topflopcardpairedonturn":
        if len(state.board) < 4 or not state.flop_board:
            return False
        return state.board[3].rank == max(c.rank for c in state.flop_board)
    if name == "rivercardisovercardtoboard":
        if len(state.board) < 5:
            return False
        return state.board[4].rank > max(c.rank for c in state.board[:4])
    if name == "uncoordinatedflop":
        if "flop" not in facts:
            return False
        ff = facts["flop"]
        ranks = sorted(c.rank for c in state.flop_board)
        return (
            all(n == 1 for n in ff.board_rank_counts.values())
            and ff.suits_on_board == 1
            and ranks[1] - ranks[0] > 4
            and ranks[2] - ranks[1] > 4
        )
    board = _board_atom(name, f)
    if board is not None:
        return board
    return _have_atom(name, f, state)


# ---------------------------------------------------------------------------
# Lexer y parser de condiciones
# ---------------------------------------------------------------------------


class _ParseError(ValueError):
    pass


class _Unsupported(Exception):
    pass


_TOKEN_RE = re.compile(r"\(|\)|<=|>=|=|<|>|%|[A-Za-z0-9_]+|\S")


_GLUED_NUM_OP_RE = re.compile(r"(\d+(?:\.\d+)?)(and|or|not)", re.I)


def _lex(text: str) -> list[str]:
    tokens = []
    for m in _TOKEN_RE.finditer(text):
        tok = m.group(0)
        if tok in ("(", ")", "<=", ">=", "=", "<", ">", "%") or re.fullmatch(r"[A-Za-z0-9_]+", tok):
            glued = _GLUED_NUM_OP_RE.fullmatch(tok)
            if glued and not re.fullmatch(r"[A-Za-z]+", tok):
                # Errata real: «stacksize <= 23and potsize...» (sng.txt:149)
                tokens.extend([glued.group(1), glued.group(2)])
            else:
                tokens.append(tok)
        else:
            raise _ParseError(f"carácter no soportado en la condición: {tok!r}")
    return tokens


class _CondParser:
    def __init__(self, tokens: list[str]) -> None:
        self.toks = tokens
        self.i = 0

    def peek(self) -> str | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> str:
        tok = self.peek()
        if tok is None:
            raise _ParseError("fin inesperado de la condición")
        self.i += 1
        return tok

    def parse(self):
        node = self.parse_or()
        if self.i != len(self.toks):
            raise _ParseError(f"sobran tokens: {self.toks[self.i:]!r}")
        return node

    def parse_or(self):
        parts = [self.parse_and()]
        while (self.peek() or "").lower() == "or":
            self.next()
            parts.append(self.parse_and())
        return parts[0] if len(parts) == 1 else ("or", parts)

    def parse_and(self):
        parts = [self.parse_unary()]
        while (self.peek() or "").lower() == "and":
            self.next()
            parts.append(self.parse_unary())
        return parts[0] if len(parts) == 1 else ("and", parts)

    def parse_unary(self):
        tok = self.peek()
        if tok is None:
            raise _ParseError("condición vacía")
        low = tok.lower()
        if low == "not":
            self.next()
            return ("not", self.parse_unary())
        if tok == "(":
            self.next()
            node = self.parse_or()
            if self.next() != ")":
                raise _ParseError("falta ) de cierre")
            return node
        if low == "others":
            self.next()
            return ("others",)
        if low in ("hand", "board"):
            self.next()
            if self.next() != "=":
                raise _ParseError(f"se esperaba = tras {low}")
            groups, used = _parse_pattern(self.toks, self.i)
            if not groups:
                raise _ParseError(f"patrón vacío tras {low} =")
            self.i = used
            return ("handpat" if low == "hand" else "boardpat", groups)
        if low == "in":
            self.next()
            where = self.next().lower()
            if where not in ("bigblind", "smallblind", "button"):
                raise _ParseError(f"posición no soportada tras 'in': {where}")
            return ("inpos", where)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
            name = low
            self.next()
            op = self.peek()
            if op in ("=", "<", ">", "<=", ">="):
                self.next()
                rhs = self.parse_operand()
                return ("cmp", name, op, rhs)
            return ("atom", name)
        raise _ParseError(f"token inesperado: {tok!r}")

    def parse_operand(self):
        tok = self.next()
        if re.fullmatch(r"\d+(\.\d+)?", tok):
            value = float(tok)
            if self.peek() == "%":
                self.next()
                var = self.next().lower()
                return ("pct", value, var)
            return ("num", value)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
            return ("word", tok.lower())
        raise _ParseError(f"operando no soportado: {tok!r}")


def _ast_symbols(node, out: set[str]) -> None:
    if not isinstance(node, tuple):
        return
    kind = node[0]
    if kind in ("or", "and"):
        for part in node[1]:
            _ast_symbols(part, out)
    elif kind == "not":
        _ast_symbols(node[1], out)
    elif kind == "atom":
        out.add(node[1])
    elif kind == "cmp":
        out.add(node[1])
        rhs = node[3]
        if node[1] in SUPPORTED_SYMBOLIC_VARS:
            pass  # el RHS es un valor simbólico (raise/first/...), no variable
        elif rhs[0] == "word":
            out.add(rhs[1])
        elif rhs[0] == "pct":
            out.add(rhs[2])
    elif kind == "handpat":
        out.add("hand=")
    elif kind == "boardpat":
        out.add("board=")


# ---------------------------------------------------------------------------
# Parser de perfiles
# ---------------------------------------------------------------------------


@dataclass
class _ActionSpec:
    kind: str  # fold|call|check|raisepot|raisemax|betpot|raise_n|raise_pct|bet_n|bet_pct|none
    value: float | None = None


@dataclass
class _Rule:
    section: str
    lineno: int
    text: str
    indent: int
    condition: object | None = None  # AST
    action: _ActionSpec | None = None
    assignment: str | None = None  # variable de usuario a activar
    children: list["_Rule"] = field(default_factory=list)
    symbols: set[str] = field(default_factory=set)
    unsupported: str | None = None  # motivo si la regla nunca puede disparar

    @property
    def is_header(self) -> bool:
        return self.action is None and self.assignment is None


_ACTION_REGEXES = [
    (re.compile(r"\b(raisepot|raisemax|raiseallin|raisemin|raise|call|check|fold|beep|sitout|sittingout)\s+force\s*$", re.I), "simple"),
    (re.compile(r"\b(raise|bet|raiseto)\s+(\d+(?:\.\d+)?)\s*(%)?\s+force\s*$", re.I), "sized"),
    (re.compile(r"\b(raise|bet)\s+(pot|max|allin|raisemax|betmin|betmax|raisemin)\s+force\s*$", re.I), "wordsize"),
    (re.compile(r"\bbetpot\s+force\s*$", re.I), "betpot"),
    (re.compile(r"\b(betmin|betmax|bet)\s+force\s*$", re.I), "bareword"),
]
_DELAY_RE = re.compile(r"\s+delay\s+\d+\s*$", re.I)
_GLUE_RE = re.compile(r"\b(raisepot|raisemax|call|fold|check)force\b", re.I)
_USER_TAIL_RE = re.compile(r"\b(user[A-Za-z0-9_]*)\s*$", re.I)


_FORCE_DUP_RE = re.compile(r"\bforce(\s+force)+\s*$", re.I)
_ERRATA_RE = re.compile(r"stacksizecall\b", re.I)


def _split_action(body: str) -> tuple[str, _ActionSpec | None, str | None]:
    """Separa (condición, acción, asignación) del cuerpo de una regla."""
    body = _DELAY_RE.sub("", body.strip())
    body = _GLUE_RE.sub(r"\1 force", body)
    # Erratas reales de los perfiles: «force force» duplicado al final y la
    # variable stacksize pegada a la acción call («stacksizecall»).
    body = _FORCE_DUP_RE.sub("force", body)
    body = _ERRATA_RE.sub("stacksize call", body)
    for pat, kind in _ACTION_REGEXES:
        m = pat.search(body)
        if not m:
            continue
        cond = body[: m.start()].strip()
        if kind == "simple":
            word = m.group(1).lower()
            if word in ("beep", "sitout", "sittingout"):
                return cond, _ActionSpec("none"), None
            if word == "raiseallin":
                return cond, _ActionSpec("raisemax"), None
            if word in ("raise", "raisemin"):
                # «raise force» a secas (perfiles fixed-limit): subir el
                # mínimo legal de la mesa.
                return cond, _ActionSpec("raiseminact"), None
            return cond, _ActionSpec(word), None
        if kind == "sized":
            verb, num, pct = m.group(1).lower(), float(m.group(2)), m.group(3)
            if pct:
                return cond, _ActionSpec("raise_pct" if verb != "bet" else "bet_pct", num), None
            return cond, _ActionSpec("raise_n" if verb != "bet" else "bet_n", num), None
        if kind == "wordsize":
            verb, word = m.group(1).lower(), m.group(2).lower()
            if word in ("raisemax", "max", "allin"):
                return cond, _ActionSpec("raisemax"), None
            if word == "pot":
                return cond, _ActionSpec("raisepot"), None
            if word == "raisemin":
                return cond, _ActionSpec("raiseminact"), None
            if word == "betmax":
                return cond, _ActionSpec("raisemax"), None
            return cond, _ActionSpec("bet_n", 1.0), None  # bet betmin = 1 BB
        if kind == "bareword":
            word = m.group(1).lower()
            if word == "betmax":
                return cond, _ActionSpec("raisemax"), None
            return cond, _ActionSpec("bet_n", 1.0), None  # bet / betmin = 1 BB
        return cond, _ActionSpec("betpot"), None
    m = _USER_TAIL_RE.search(body)
    if m:
        before = body[: m.start()].strip()
        prev = before.split()[-1].lower() if before.split() else ""
        # Ojo: «When userxxx» a secas NO es asignación: es una cabecera cuya
        # condición es la propia variable (bloque «When useraddstart1»).
        if before and prev not in ("and", "or", "not", "("):
            return before, None, m.group(1).lower()
    return body.strip(), None, None


def _join_rules(lines: list[tuple[int, str]]) -> list[tuple[int, int, str]]:
    """Une reglas multilínea: (indent, nº línea, texto) por regla lógica.

    Una regla empieza en una línea ``when...`` y continúa en las líneas
    siguientes (que en perfiles como Millennium ni siquiera traen ``when``:
    son la condición partida) mientras los paréntesis no cierren o el
    texto acumulado acabe en operador (and/or/not/=/</>/,/( ).
    """
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(lines):
        lineno, raw = lines[i]
        text = raw.strip()
        if not text.lower().startswith("when"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip())
        acc = text
        while i + 1 < len(lines):
            depth = acc.count("(") - acc.count(")")
            tail = acc.rstrip().lower()
            if depth > 0 or tail.endswith((" and", " or", " not", "=", "<", ">", ",", "(")):
                i += 1
                acc = acc + " " + lines[i][1].strip()
            else:
                break
        out.append((indent, lineno, acc))
        i += 1
    return out


_SECTION_NAMES = {"custom", "preflop", "flop", "turn", "river"}


def _parse_profile_text(text: str, source: str) -> "PPLProfile":
    raw_lines: list[tuple[int, str]] = []
    section_lines: dict[str, list[tuple[int, str]]] = {s: [] for s in ("custom",) + STREETS}
    current = "preflop"
    for n, raw in enumerate(text.splitlines(), start=1):
        no_comment = raw.split("//", 1)[0]
        stripped = no_comment.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if low in _SECTION_NAMES and len(stripped.split()) == 1:
            current = low
            continue
        # Se guardan TODAS las líneas de contenido: las continuaciones de
        # condiciones multilínea no empiezan por «when» y hacen falta.
        section_lines[current].append((n, no_comment.expandtabs(4)))
    profile = PPLProfile(source=source)
    defined_users: set[str] = set()
    all_rules: list[_Rule] = []
    for section, lines in section_lines.items():
        roots: list[_Rule] = []
        header_stack: list[_Rule] = []
        for indent, lineno, rule_text in _join_rules(lines):
            body = rule_text[4:].strip()  # fuera el "when"
            cond_text, action, assignment = _split_action(body)
            rule = _Rule(section=section, lineno=lineno, text=rule_text,
                         indent=indent, action=action, assignment=assignment)
            if assignment:
                defined_users.add(assignment)
            if cond_text:
                try:
                    ast = _CondParser(_lex(cond_text)).parse()
                    rule.condition = ast
                    _ast_symbols(ast, rule.symbols)
                except _ParseError as exc:
                    rule.unsupported = f"no parsea: {exc}"
            else:
                rule.condition = ("atom", "others") if False else None
                rule.unsupported = "sin condición"
            while header_stack and header_stack[-1].indent >= indent:
                header_stack.pop()
            if header_stack:
                header_stack[-1].children.append(rule)
            else:
                roots.append(rule)
            if rule.is_header and rule.unsupported is None:
                header_stack.append(rule)
            all_rules.append(rule)
        profile.sections[section] = roots
    # Símbolos sin soporte -> la regla nunca dispara (declarado en coverage)
    supported = SUPPORTED_NUMERIC_VARS | SUPPORTED_SYMBOLIC_VARS | SUPPORTED_ATOMS | {"hand=", "board="}
    for rule in all_rules:
        if rule.unsupported:
            continue
        unknown = {
            s for s in rule.symbols
            if s not in supported and not s.startswith("user")
        }
        if unknown:
            rule.unsupported = f"símbolos sin soporte: {', '.join(sorted(unknown))}"
    profile.user_vars_defined = defined_users
    profile.all_rules = all_rules
    return profile


# ---------------------------------------------------------------------------
# Evaluación
# ---------------------------------------------------------------------------


@dataclass
class PPLDecision:
    """Lo que el perfil decidió: la acción PPL y la regla que disparó."""

    action: _ActionSpec
    rule_text: str
    section: str
    lineno: int


class _Ctx:
    def __init__(self, state: PPLState, uservars: dict[str, bool], rng: Random) -> None:
        self.state = state
        self.uservars = uservars
        self.rng = rng
        self.facts: dict[str, _Facts] = {"now": _Facts(state.hand, state.board)}
        if state.flop_board:
            self.facts["flop"] = _Facts(state.hand, state.flop_board)
        if state.turn_board:
            self.facts["turn"] = _Facts(state.hand, state.turn_board)
        self.others_stack: list[list[bool]] = []

    def others(self) -> bool:
        if not self.others_stack:
            return True
        return not self.others_stack[-1][0]


_CMP = {
    "=": lambda a, b: abs(a - b) < 1e-9,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}


def _eval_node(node, ctx: _Ctx) -> bool:
    kind = node[0]
    if kind == "or":
        return any(_eval_node(p, ctx) for p in node[1])
    if kind == "and":
        return all(_eval_node(p, ctx) for p in node[1])
    if kind == "not":
        return not _eval_node(node[1], ctx)
    if kind == "others":
        return ctx.others()
    if kind == "atom":
        name = node[1]
        if name.startswith("user"):
            return bool(ctx.uservars.get(name, False))
        value = _atom_value(name, ctx.state, ctx.facts)
        if value is None:
            raise _Unsupported(name)
        return value
    if kind == "handpat":
        return _match_groups(node[1], ctx.state.hand)
    if kind == "boardpat":
        return _match_groups(node[1], ctx.state.board)
    if kind == "inpos":
        return {"bigblind": "BB", "smallblind": "SB", "button": "BTN"}[node[1]] == ctx.state.position_name
    if kind == "cmp":
        _, name, op, rhs = node
        if name in SUPPORTED_SYMBOLIC_VARS:
            left = _symbolic_var(name, ctx.state)
            if left is None or rhs[0] != "word":
                raise _Unsupported(name)
            if op != "=":
                return False
            return left == rhs[1]
        left = _numeric_var(name, ctx.state, ctx.facts, ctx.rng)
        if left is None:
            raise _Unsupported(name)
        if rhs[0] == "num":
            right = rhs[1]
        elif rhs[0] == "pct":
            base = _numeric_var(rhs[2], ctx.state, ctx.facts, ctx.rng)
            if base is None:
                raise _Unsupported(rhs[2])
            right = rhs[1] / 100.0 * base
        elif rhs[0] == "word":
            right = _numeric_var(rhs[1], ctx.state, ctx.facts, ctx.rng)
            if right is None:
                raise _Unsupported(rhs[1])
        else:
            raise _Unsupported(str(rhs))
        return _CMP[op](left, right)
    raise _Unsupported(str(kind))


def _eval_rules(rules: list[_Rule], ctx: _Ctx) -> _Rule | None:
    """Recorre un bloque en orden; devuelve la regla de acción que dispara."""
    flag = [False]  # ¿alguna hermana anterior tuvo condición verdadera?
    ctx.others_stack.append(flag)
    try:
        for rule in rules:
            if rule.unsupported is not None or rule.condition is None:
                continue
            try:
                cond = _eval_node(rule.condition, ctx)
            except _Unsupported:
                cond = False
            if cond:
                flag[0] = True
            if rule.assignment is not None:
                if cond:
                    ctx.uservars[rule.assignment] = True
                continue
            if rule.is_header:
                if cond:
                    got = _eval_rules(rule.children, ctx)
                    if got is not None:
                        return got
                continue
            if cond:
                return rule
        return None
    finally:
        ctx.others_stack.pop()


class PPLProfile:
    """Un perfil PPL parseado: secciones de reglas + reporte de cobertura."""

    def __init__(self, source: str = "") -> None:
        self.source = source
        self.sections: dict[str, list[_Rule]] = {s: [] for s in ("custom",) + STREETS}
        self.all_rules: list[_Rule] = []
        self.user_vars_defined: set[str] = set()

    def decide(
        self,
        state: PPLState,
        uservars: dict[str, bool],
        rng: Random,
    ) -> PPLDecision | None:
        """Evalúa custom + la sección de la calle; None si nada dispara."""
        ctx = _Ctx(state, uservars, rng)
        for section in ("custom", state.street):
            rule = _eval_rules(self.sections.get(section, []), ctx)
            if rule is not None and rule.action is not None:
                return PPLDecision(rule.action, rule.text, section, rule.lineno)
        return None

    def coverage(self) -> dict:
        """Cobertura del perfil: reglas soportadas / no soportadas y motivos."""
        total = len(self.all_rules)
        actions = sum(1 for r in self.all_rules if r.action is not None)
        assignments = sum(1 for r in self.all_rules if r.assignment is not None)
        headers = total - actions - assignments
        bad = [r for r in self.all_rules if r.unsupported is not None]
        return {
            "source": self.source,
            "rules": total,
            "action_rules": actions,
            "assignments": assignments,
            "headers": headers,
            "supported": total - len(bad),
            "unsupported": len(bad),
            "supported_pct": round(100.0 * (total - len(bad)) / total, 1) if total else 100.0,
            "unsupported_rules": [
                {"line": r.lineno, "section": r.section, "text": r.text[:120],
                 "reason": r.unsupported}
                for r in bad
            ],
            "user_vars": sorted(self.user_vars_defined),
        }


def load_profile(path: str | Path) -> PPLProfile:
    """Carga y parsea un perfil .txt/.ppl (texto). Nunca falla en silencio:
    las reglas problemáticas quedan marcadas en ``coverage()``."""
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    if text.startswith("﻿"):
        text = text[1:]
    return _parse_profile_text(text, source=str(p))


# ---------------------------------------------------------------------------
# Traducción de la acción PPL a brain.Decision (con límites pot-limit)
# ---------------------------------------------------------------------------


def _default_decision(state: PPLState) -> Decision:
    if state.to_call > 0:
        return Decision(Action.FOLD, 0.0, {"ppl": "default: nada disparó"})
    return Decision(Action.CHECK, 0.0, {"ppl": "default: nada disparó"})


def _to_decision(spec: _ActionSpec, state: PPLState, rule_text: str = "") -> Decision:
    info = {"ppl_rule": rule_text, "ppl_action": spec.kind}
    kind = spec.kind
    if kind == "fold":
        if state.to_call > 0:
            return Decision(Action.FOLD, 0.0, info)
        return Decision(Action.CHECK, 0.0, info)
    if kind == "check":
        if state.to_call > 0:
            return Decision(Action.FOLD, 0.0, info)
        return Decision(Action.CHECK, 0.0, info)
    if kind == "call":
        if state.to_call > 0:
            return Decision(Action.CALL, state.to_call, info)
        return Decision(Action.CHECK, 0.0, info)
    if kind == "none":  # beep / sitout: sin acción en el banco
        base = _default_decision(state)
        return Decision(base.action, base.amount, info)
    # Familia raise / bet
    dstate = DecisionState(
        hand=state.hand,
        boards=state.board,
        num_opponents=max(1, state.num_opponents),
        pot=state.pot,
        to_call=state.to_call,
        hero_stack=state.hero_stack,
        hero_committed=state.hero_committed_street,
        last_raise_size=state.last_raise_size,
        big_blind=state.big_blind,
        position=state.position_name,
    )
    limits = pot_limit_limits(dstate)
    if not limits.can_raise or limits.max_raise_to is None or limits.min_raise_to is None:
        return _call_or_check(state, info)
    committed = state.hero_committed_street
    call_total = committed + state.to_call
    if kind == "raiseminact":
        target = limits.min_raise_to
    elif kind == "raisepot":
        target = limits.max_raise_to
    elif kind == "raisemax":
        target = committed + limits.max_additional
    elif kind == "betpot":
        target = limits.max_raise_to if state.to_call > 0 else committed + state.pot
    elif kind == "raise_n":
        target = (spec.value or 0.0) * state.big_blind
    elif kind == "raise_pct":
        target = call_total + (spec.value or 0.0) / 100.0 * state.pot
    elif kind == "bet_pct":
        target = call_total + (spec.value or 0.0) / 100.0 * state.pot
    elif kind == "bet_n":
        target = committed + (spec.value or 0.0) * state.big_blind
    else:  # pragma: no cover - kinds cerrados en el parser
        return _call_or_check(state, info)
    target = min(target, limits.max_raise_to)
    if target <= call_total:
        return _call_or_check(state, info)
    if target < limits.min_raise_to:
        target = limits.min_raise_to
    add = target - committed
    add = min(add, limits.max_additional)
    if add <= state.to_call:
        return _call_or_check(state, info)
    return Decision(Action.RAISE, add, info)


def _call_or_check(state: PPLState, info: dict) -> Decision:
    if state.to_call > 0:
        return Decision(Action.CALL, state.to_call, info)
    return Decision(Action.CHECK, 0.0, info)


# ---------------------------------------------------------------------------
# Jugador PPL y adaptador al banco de mesas (table.py)
# ---------------------------------------------------------------------------


class PPLPlayer:
    """Un perfil PPL como jugador: guarda sus variables de usuario por mano."""

    def __init__(self, profile: PPLProfile, *, seed: int = 0, name: str = "") -> None:
        self.profile = profile
        self.name = name or Path(profile.source).stem or "perfil"
        self._seed_base = seed
        self._manos_sin_identidad = 0
        self.rng = Random(semilla_perfil_mano(seed, 0, dominio="ppl-omaha"))
        self.uservars: dict[str, bool] = {}
        self.last_decision: PPLDecision | None = None

    def new_hand(self, hand_no=None, seat=-1) -> None:
        # A-186: RNG nuevo por mano/asiento; las acciones de manos
        # anteriores no desplazan el azar de esta.
        if hand_no is None:
            hand_no = self._manos_sin_identidad
            self._manos_sin_identidad += 1
        self.rng = Random(semilla_perfil_mano(
            self._seed_base, hand_no, seat, dominio="ppl-omaha"))
        self.uservars = {}
        self.last_decision = None

    def decide(self, state: PPLState) -> Decision:
        got = self.profile.decide(state, self.uservars, self.rng)
        self.last_decision = got
        if got is None:
            return _default_decision(state)
        return _to_decision(got.action, state, got.rule_text)


def load_profile_player(path: str | Path, *, seed: int = 0) -> PPLPlayer:
    """Atajo: archivo de perfil -> jugador listo para el banco."""
    return PPLPlayer(load_profile(path), seed=seed)


def coverage_report(paths: Iterable[str | Path]) -> dict:
    """Reporte de cobertura de varios perfiles (para docs/ppl.md)."""
    per_file: dict[str, dict] = {}
    tot_rules = tot_ok = 0
    unknown_symbols: dict[str, int] = {}
    for p in paths:
        prof = load_profile(p)
        cov = prof.coverage()
        per_file[str(p)] = cov
        tot_rules += cov["rules"]
        tot_ok += cov["supported"]
        for r in cov["unsupported_rules"]:
            reason = r["reason"]
            if reason.startswith("símbolos sin soporte: "):
                for sym in reason[len("símbolos sin soporte: "):].split(", "):
                    unknown_symbols[sym] = unknown_symbols.get(sym, 0) + 1
    return {
        "files": per_file,
        "total_rules": tot_rules,
        "total_supported": tot_ok,
        "total_supported_pct": round(100.0 * tot_ok / tot_rules, 1) if tot_rules else 100.0,
        "unknown_symbols": dict(sorted(unknown_symbols.items(), key=lambda kv: -kv[1])),
    }


class PPLTable:
    """Adaptador: mesa de ``table.py`` con asientos ocupados por perfiles PPL.

    Se construye por composición sobre una ``Table`` ya creada: los
    asientos con jugador PPL deciden con el intérprete; el resto sigue
    con ``brain.decide`` vía la propia mesa. El registro de acciones de
    la mano (de TODOS los asientos) se intercepta envolviendo
    ``Table._decide_for`` durante el partido — sin tocar table.py.

    Los perfiles PPL son de UN board: en variantes de doble board el
    intérprete evalúa el board 1 (declarado).
    """

    def __init__(self, table, players: dict[int, PPLPlayer]) -> None:
        self.table = table
        self.players = dict(players)
        self._log: list[tuple[int, int, str]] = []
        self._first_actor: dict[int, int] = {}
        self._opponents_on_flop: int | None = None
        self._orig_decide_for = table._decide_for
        self._orig_betting_round = table._betting_round
        table._decide_for = self._decide_for  # type: ignore[method-assign]
        table._betting_round = self._betting_round  # type: ignore[method-assign]

    # -- ganchos ---------------------------------------------------------------
    def _betting_round(self, ctx, *, first_actor: int, street_index: int):
        self._first_actor[street_index] = first_actor
        return self._orig_betting_round(
            ctx, first_actor=first_actor, street_index=street_index
        )

    def play_hand(
        self, button: int, hand_no: int = 0, start_stacks_cents=None
    ):
        self._log = []
        self._first_actor = {}
        self._opponents_on_flop = None
        for seat, player in self.players.items():
            player.new_hand(hand_no, seat)
        return self.table.play_hand(
            button, hand_no, start_stacks_cents=start_stacks_cents
        )

    def run_hands(self, hands: int, *, start_button: int = 0) -> list[int]:
        """Juega ``hands`` manos y devuelve el neto por asiento (centavos)."""
        from .table import NUM_SEATS

        net = [0] * NUM_SEATS
        for h in range(hands):
            outcome = self.play_hand((start_button + h) % NUM_SEATS, hand_no=h)
            for s in range(NUM_SEATS):
                net[s] += outcome.deltas_cents[s]
        return net

    def _decide_for(self, ctx, seat: int, state, street_index: int):
        player = self.players.get(seat)
        if player is not None:
            decision = player.decide(self._build_state(ctx, seat, street_index))
        else:
            decision = self._orig_decide_for(ctx, seat, state, street_index)
        if decision.action == Action.FOLD:
            kind = "fold" if state.to_call > 0 else "check"
        elif decision.action == Action.CHECK:
            kind = "check"
        elif decision.action == Action.CALL:
            kind = "call"
        else:
            kind = "bet" if ctx.current_bet == 0 else "raise"
        self._log.append((street_index, seat, kind))
        return decision

    # -- construcción del estado PPL -------------------------------------------
    def _build_state(self, ctx, seat: int, street_index: int) -> PPLState:
        from .table import BB_CENTS, NUM_SEATS, _POSITION_NAMES

        street = STREETS[street_index]
        board = tuple(ctx.boards[0])
        live = [s for s in range(NUM_SEATS) if not ctx.folded[s]]
        if street_index >= 1 and self._opponents_on_flop is None:
            self._opponents_on_flop = len(live) - 1

        counts: dict[str, dict[str, int]] = {}
        for si, _s, kind in self._log:
            name = STREETS[si]
            bucket = counts.setdefault(
                name, {"bets": 0, "raises": 0, "calls": 0, "checks": 0, "folds": 0}
            )
            bucket[{"bet": "bets", "raise": "raises", "call": "calls",
                    "check": "checks", "fold": "folds"}[kind]] += 1

        hero_actions = [
            (STREETS[si], kind) for si, s, kind in self._log if s == seat
        ]
        # Posiciones preflop (orden de acción: 1 = primero en actuar)
        pre_order = [
            (self._first_actor.get(0, (ctx.button + 3) % NUM_SEATS) + k) % NUM_SEATS
            for k in range(NUM_SEATS)
        ]

        def pos_index(s: int) -> int:
            return pre_order.index(s) + 1

        pre = [(s, k) for si, s, k in self._log if si == 0]
        raisers = [s for s, k in pre if k in ("bet", "raise")]
        callers = [s for s, k in pre if k == "call"]
        # Calle actual: subidas desde la última acción del héroe / llamadas
        # desde la última subida
        street_log = [(s, k) for si, s, k in self._log if si == street_index]
        last_hero = max(
            (i for i, (s, _k) in enumerate(street_log) if s == seat), default=-1
        )
        raises_since = sum(
            1 for s, k in street_log[last_hero + 1:] if k in ("bet", "raise") and s != seat
        )
        last_aggro = max(
            (i for i, (_s, k) in enumerate(street_log) if k in ("bet", "raise")),
            default=-1,
        )
        calls_since = sum(
            1 for _s, k in street_log[last_aggro + 1:] if k == "call"
        )
        # Posición relativa y stilltoact en el orden de la calle
        first_actor = self._first_actor.get(street_index, (ctx.button + 1) % NUM_SEATS)
        order = [(first_actor + k) % NUM_SEATS for k in range(NUM_SEATS)]
        live_order = [s for s in order if not ctx.folded[s]]
        idx = live_order.index(seat) if seat in live_order else 0
        rel = "first" if idx == 0 else ("last" if idx == len(live_order) - 1 else "middle")
        still = sum(
            1
            for s in order[order.index(seat) + 1:]
            if not ctx.folded[s] and not ctx.acted[s] and s != seat
        )
        return PPLState(
            street=street,
            hand=tuple(ctx.holes[seat]),
            board=board,
            flop_board=board[:3] if len(board) >= 3 else (),
            turn_board=board[:4] if len(board) >= 4 else (),
            pot=sum(ctx.hand_contrib) / BB_CENTS,
            to_call=(ctx.current_bet - ctx.street_contrib[seat]) / BB_CENTS,
            hero_stack=ctx.stacks[seat] / BB_CENTS,
            hero_committed_street=ctx.street_contrib[seat] / BB_CENTS,
            total_invested=ctx.hand_contrib[seat] / BB_CENTS,
            current_bet=ctx.current_bet / BB_CENTS,
            last_raise_size=(
                ctx.last_raise_cents / BB_CENTS
                if ctx.last_raise_cents is not None
                else None
            ),
            big_blind=1.0,
            position_name=_POSITION_NAMES[(seat - ctx.button) % NUM_SEATS],
            position_rel=rel,
            num_opponents=len(live) - 1,
            opponents_at_table=NUM_SEATS - 1,
            opponents_on_flop=self._opponents_on_flop or 0,
            still_to_act=still,
            opponent_stacks=tuple(
                ctx.stacks[s] / BB_CENTS for s in live if s != seat
            ),
            opponent_is_allin=any(
                ctx.stacks[s] == 0 for s in live if s != seat
            ),
            street_counts=counts,
            hero_actions=hero_actions,
            first_raiser_position=pos_index(raisers[0]) if raisers else None,
            last_raiser_position=pos_index(raisers[-1]) if raisers else None,
            first_caller_position=pos_index(callers[0]) if callers else None,
            last_caller_position=pos_index(callers[-1]) if callers else None,
            opponent_called_on_flop=any(
                si == 1 and s != seat and k == "call" for si, s, k in self._log
            ),
            opponent_called_on_turn=any(
                si == 2 and s != seat and k == "call" for si, s, k in self._log
            ),
            raises_since_last_play=raises_since,
            calls_since_last_raise=calls_since,
            preflop_last_aggressor_is_hero=bool(raisers) and raisers[-1] == seat,
        )
