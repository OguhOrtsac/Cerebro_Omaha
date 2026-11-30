"""Representación de cartas y validación estricta.

Cartas como objetos inmutables ``Card(rank, suit)`` con rank 2..14 y
suit en ``"s"``, ``"h"``, ``"d"``, ``"c"``. Toda validación falla con
errores claros (subclases de ``ValueError``), nunca en silencio.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Sequence

RANKS: str = "23456789TJQKA"
SUITS: str = "shdc"
_RANK_FROM_CHAR: dict[str, int] = {ch: i + 2 for i, ch in enumerate(RANKS)}
_CHAR_FROM_RANK: dict[int, str] = {v: k for k, v in _RANK_FROM_CHAR.items()}


class CardError(ValueError):
    """Base de los errores de cartas."""


class InvalidCardError(CardError):
    """Carta, longitud o formato inválido."""


class DuplicateCardError(CardError):
    """La misma carta aparece más de una vez en el conjunto conocido."""


@dataclass(frozen=True)
class Card:
    rank: int  # 2..14 (11=J, 12=Q, 13=K, 14=A)
    suit: str  # 's' | 'h' | 'd' | 'c'

    def __post_init__(self) -> None:
        if self.rank not in _CHAR_FROM_RANK:
            raise InvalidCardError(f"Rango inválido: {self.rank!r} (esperado 2..14)")
        if self.suit not in SUITS:
            raise InvalidCardError(f"Palo inválido: {self.suit!r} (esperado uno de {SUITS})")

    def __str__(self) -> str:
        return f"{_CHAR_FROM_RANK[self.rank]}{self.suit}"

    def __repr__(self) -> str:
        return str(self)

    @property
    def treys_int(self) -> int:
        """Entero de la librería treys, calculado una sola vez por carta."""
        return _treys_int(str(self))

    @classmethod
    def parse(cls, text: str) -> "Card":
        """Acepta 'As', 'Th', '10d', 'ah', etc. Falla con error claro si no."""
        if not isinstance(text, str):
            raise InvalidCardError(f"Carta inválida: {text!r} (se esperaba texto)")
        t = text.strip()
        if len(t) < 2:
            raise InvalidCardError(f"Carta inválida: {text!r}")
        suit = t[-1].lower()
        rank_txt = t[:-1].upper()
        if rank_txt == "10":
            rank_txt = "T"
        if suit not in SUITS:
            raise InvalidCardError(f"Palo no reconocido en la carta: {text!r}")
        if rank_txt not in _RANK_FROM_CHAR:
            raise InvalidCardError(f"Rango no reconocido en la carta: {text!r}")
        return cls(rank=_RANK_FROM_CHAR[rank_txt], suit=suit)


@lru_cache(maxsize=52)
def _treys_int(text: str) -> int:
    from treys import Card as TreysCard

    return TreysCard.new(text)


CardLike = Card | str


def as_card(value: CardLike) -> Card:
    return value if isinstance(value, Card) else Card.parse(value)


def as_cards(values: Iterable[CardLike]) -> tuple[Card, ...]:
    return tuple(as_card(v) for v in values)


#: Mazo completo y ordenado de 52 cartas.
FULL_DECK: tuple[Card, ...] = tuple(
    Card(rank=rank, suit=suit) for rank in range(2, 15) for suit in SUITS
)


def ensure_no_duplicates(cards: Sequence[Card], context: str) -> None:
    """Rechaza duplicadas con un mensaje que nombra la carta repetida."""
    seen: set[Card] = set()
    for card in cards:
        if card in seen:
            raise DuplicateCardError(
                f"Carta duplicada en {context}: {card}. "
                "En un mazo de 52 cartas cada carta puede aparecer una sola vez."
            )
        seen.add(card)


def validate_hole(cards: Sequence[Card], context: str = "la mano") -> None:
    if len(cards) not in (4, 5, 6):
        raise InvalidCardError(
            f"{context}: una mano de Omaha debe tener 4, 5 o 6 cartas; "
            f"recibidas: {len(cards)}"
        )
    ensure_no_duplicates(cards, context)


def validate_board(cards: Sequence[Card], context: str = "el board") -> None:
    if len(cards) > 5:
        raise InvalidCardError(
            f"{context}: un board no puede tener más de 5 cartas; "
            f"recibidas: {len(cards)}"
        )
    ensure_no_duplicates(cards, context)
