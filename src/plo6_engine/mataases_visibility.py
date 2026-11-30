"""Visibilidad de las tercias en Mata Ases: la regla del Ingeniero.

Enseñanza dictada por el Ingeniero (2026-11-16 02:02):

    «La mayor de las veces, las tercias debemos ocultarlas dejando
    siempre una carta de la tercia oculta; pero si vemos que el otro
    tiene casi color o puede tenerlo, quizá para detener sus
    apuestas podemos mostrar la tercia, y así incluso blofear si se
    presta la oportunidad.»

La regla, rama por rama:

- **Rama por defecto**: si el héroe tiene tercia (tres cartas del
  mismo rango entre sus propias), UNA carta de la tercia queda
  SIEMPRE boca abajo: el rival no puede estar seguro de que la
  tenemos. Si la oculta actual ya es de la tercia, se conserva; si
  la carta nueva es la que completa la tercia, la nueva se oculta.
- **Excepción**: si un rival VIVO amenaza color (proyecto de color
  visible en sus cartas boca arriba), la tercia se MUESTRA: la
  carta de la tercia va boca arriba (o se voltea la que estaba
  oculta), para detener sus apuestas con la fuerza visible — y la
  imagen construida sirve después para farolear.

Este módulo NO edita ``mataases_brain``: es una capa separable que
envuelve la política de mesa del cerebro y solo intercepta
``choose_face_down``. Con el interruptor apagado (defecto), la
elección es bit a bit la de la política envuelta (la v2 hoy). La
medición de esta regla contra el campo fuerte quedó analizada en
``docs/mataases_visibilidad.md``: el canal de disuasión por fuerza
mostrada es ≈ 0 en simulación (los rivales no «temen» cartas: solo
las descuentan como muertas), así que la regla se entrega como
doctrina de mesa real conmutable, no como default medido.

Alimentación de las mostradas rivales: la ``SeatView`` de la mesa
trae las visibles ajenas como una lista plana (``known_dead``), sin
atribuir a qué rival son. La excepción necesita atribución (tres
del mismo palo repartidas entre tres rivales NO son un proyecto de
color), así que la capa consume un almacén :class:`UpCardsStore`
que un puente alimenta desde el estado interno de la mesa (el
mismo patrón del ``RivalShows`` de la lectura, ver
``benchmarks/run_mataases_lectura.py``). Sin almacén, la capa cae a
una aproximación declarada sobre la lista plana: alarma solo con
una concentración extrema de un palo entre las visibles ajenas.
En las mesas reales, la parte de lectura del Ingeniero deberá
atribuir las mostradas por rival, como con la lectura.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from .cards import Card, CardLike, as_cards
from .mataases_brain import MataasesBrainPolicy

__all__ = [
    "TripsVisibilityParams",
    "UpCardsStore",
    "trips_rank_of",
    "flush_threat_present",
    "decide_trips_visibility",
    "TripsVisibilityPolicy",
]


@dataclass(frozen=True)
class TripsVisibilityParams:
    """Parámetros declarados de la regla de visibilidad de tercias."""

    #: Interruptor maestro. Apagado (defecto): identidad con la
    #: política envuelta, decisión a decisión.
    enabled: bool = False
    #: Cartas boca arriba del mismo palo en UN rival vivo para
    #: declarar amenaza de color (con 4-5 propias y a lo más una
    #: ayuda, 3 del palo a la vista es proyecto real).
    flush_threat_min_suited_up: int = 3
    #: Con una ayuda de ese palo ya revelada, bastan estas boca
    #: arriba del mismo palo en un rival vivo.
    flush_threat_suited_up_with_ayuda: int = 2
    #: Respaldo sin atribución (lista plana de visibles ajenas):
    #: concentración de un palo que dispara la alarma. Alto a
    #: propósito: sin atribución, la señal es débil y la capa
    #: prefiere no fingir precisión que no tiene.
    flat_dead_suit_alarm: int = 6


@dataclass
class UpCardsStore:
    """Cartas boca arriba por asiento, con su actividad en la mano.

    Lo alimenta un puente desde el estado interno de la mesa en
    cada construcción de vista (antes de que la mesa pida la
    elección de visibilidad, que ocurre dentro de ``_deal_new_card``
    tras construir la vista). ``clear`` al abrir cada mano.
    """

    _shown: dict[int, tuple[Card, ...]] = field(default_factory=dict)
    _active: dict[int, bool] = field(default_factory=dict)

    def clear(self) -> None:
        self._shown.clear()
        self._active.clear()

    def set_shown(
        self, seat: int, up_cards: Sequence[CardLike], *, active: bool = True
    ) -> None:
        self._shown[seat] = as_cards(tuple(up_cards))
        self._active[seat] = bool(active)

    def snapshot(self) -> dict[int, tuple[tuple[Card, ...], bool]]:
        """{asiento: (cartas boca arriba, sigue vivo en la mano)}."""
        return {
            seat: (ups, self._active.get(seat, True))
            for seat, ups in self._shown.items()
        }


def trips_rank_of(cards_: Sequence[CardLike]) -> int | None:
    """El rango con tres o más copias en ``cards_`` (la tercia).

    Con cinco cartas propias a lo más hay un rango con ≥3 copias.
    Devuelve None si no hay tercia (ni póker).
    """
    counts = Counter(c.rank for c in as_cards(tuple(cards_)))
    for rank, n in counts.items():
        if n >= 3:
            return rank
    return None


def flush_threat_present(
    rivals_up: Mapping[int, tuple[Sequence[CardLike], bool]] | None,
    community: Sequence[CardLike] = (),
    known_dead: Sequence[CardLike] = (),
    *,
    hero_seat: int | None = None,
    params: TripsVisibilityParams | None = None,
) -> bool:
    """¿Algún rival VIVO amenaza color con sus cartas a la vista?

    Con atribución (``rivals_up``: asiento -> (boca arriba, vivo)):
    un rival vivo con ``flush_threat_min_suited_up`` cartas del
    mismo palo a la vista, o con
    ``flush_threat_suited_up_with_ayuda`` si una ayuda de ese palo
    ya está revelada. Sin atribución (``rivals_up=None``): respaldo
    declarado sobre la lista plana de visibles ajenas — alarma solo
    si un palo concentra ``flat_dead_suit_alarm`` cartas o más.
    """
    par = params if params is not None else TripsVisibilityParams()
    comm_suits = Counter(c.suit for c in as_cards(tuple(community)))
    if rivals_up is None:
        dead_suits = Counter(c.suit for c in as_cards(tuple(known_dead)))
        return any(n >= par.flat_dead_suit_alarm for n in dead_suits.values())
    for seat, (ups, active) in rivals_up.items():
        if not active or (hero_seat is not None and seat == hero_seat):
            continue
        suit_counts = Counter(c.suit for c in as_cards(tuple(ups)))
        for suit, n in suit_counts.items():
            if n >= par.flush_threat_min_suited_up:
                return True
            if (
                n >= par.flush_threat_suited_up_with_ayuda
                and comm_suits.get(suit, 0) >= 1
            ):
                return True
    return False


def decide_trips_visibility(
    own_up: Sequence[CardLike],
    own_down: CardLike,
    new_card: CardLike,
    *,
    rivals_up: Mapping[int, tuple[Sequence[CardLike], bool]] | None = None,
    community: Sequence[CardLike] = (),
    known_dead: Sequence[CardLike] = (),
    hero_seat: int | None = None,
    params: TripsVisibilityParams | None = None,
    fallback: Callable[[], bool],
) -> tuple[bool, str]:
    """Aplica la regla del Ingeniero a una elección de visibilidad.

    Devuelve ``(face_down, motivo)``: ``face_down`` es la elección
    (True = la carta nueva va boca abajo y la oculta actual se
    voltea a la vista) y ``motivo`` declara qué rama mandó:

    - ``"desactivada"``: interruptor apagado -> manda ``fallback``.
    - ``"sin_tercia_delega"``: no hay tercia en juego en esta
      elección (o la tercia ya está íntegra a la vista desde antes
      y ninguna de las dos cartas en disputa es suya) -> ``fallback``.
    - ``"defecto_oculta_tercia"``: rama por defecto — una carta de
      la tercia queda oculta.
    - ``"excepcion_muestra_tercia"``: amenaza de color rival — la
      tercia se muestra.

    ``fallback`` es la elección de la política envuelta (la v2):
    la regla solo gobierna los spots de tercia.
    """
    par = params if params is not None else TripsVisibilityParams()
    if not par.enabled:
        return fallback(), "desactivada"
    up = as_cards(tuple(own_up))
    down = as_cards((own_down,))[0]
    new = as_cards((new_card,))[0]
    rank = trips_rank_of(up + (down, new))
    if rank is None:
        return fallback(), "sin_tercia_delega"
    down_is_trips = down.rank == rank
    new_is_trips = new.rank == rank
    if not down_is_trips and not new_is_trips:
        # La tercia ya está completa y a la vista entre las boca
        # arriba (se formó en una calle anterior): en esta elección
        # no hay carta de la tercia en disputa.
        return fallback(), "sin_tercia_delega"
    threat = flush_threat_present(
        rivals_up,
        community,
        known_dead,
        hero_seat=hero_seat,
        params=par,
    )
    if threat:
        # EXCEPCIÓN: mostrar la tercia. Si la oculta es de la
        # tercia, la nueva va oculta y la de la tercia se voltea a
        # la vista; si la nueva es de la tercia, va a la vista.
        # (Con póker —las dos en disputa son del rango— mostrar
        # tres de cuatro ya revela la mano: manda el volteo.)
        if down_is_trips:
            return True, "excepcion_muestra_tercia"
        return False, "excepcion_muestra_tercia"
    # RAMA POR DEFECTO: una carta de la tercia siempre oculta. Si
    # la oculta ya es de la tercia se conserva (la nueva va a la
    # vista); si la nueva es la de la tercia, la nueva se oculta.
    if down_is_trips:
        return False, "defecto_oculta_tercia"
    return True, "defecto_oculta_tercia"


class TripsVisibilityPolicy:
    """Envuelve la política de mesa del cerebro con la regla de
    visibilidad de las tercias.

    Solo intercepta ``choose_face_down``; las decisiones de apuesta
    y el voto de reparto se delegan intactos a la política envuelta.
    Con ``params.enabled=False`` (defecto) la elección de
    visibilidad también se delega: identidad bit a bit con la
    política envuelta, contadores incluidos (no se toca nada).

    ``rival_shows``: un :class:`UpCardsStore` alimentado por un
    puente de mesa; si es None, la excepción usa el respaldo de
    lista plana sobre ``view.known_dead`` (declarado en el módulo).
    """

    def __init__(
        self,
        inner: MataasesBrainPolicy,
        *,
        params: TripsVisibilityParams | None = None,
        rival_shows: UpCardsStore | None = None,
    ) -> None:
        self._inner = inner
        self._params = params if params is not None else TripsVisibilityParams()
        self._rival_shows = rival_shows
        self.name = f"{inner.name}+vis_tercias" if self._params.enabled else inner.name
        #: Conteo por motivo de las elecciones gobernadas (solo con
        #: el interruptor encendido; apagado no se cuenta nada).
        self.visibility_stats: Counter = Counter()

    def __call__(self, view):
        return self._inner(view)

    def wants_split(self, view) -> bool:
        return self._inner.wants_split(view)

    def choose_face_down(self, view, new_card) -> bool:
        if not self._params.enabled:
            return self._inner.choose_face_down(view, new_card)
        rivals_up = (
            self._rival_shows.snapshot() if self._rival_shows is not None else None
        )
        hero_seat = getattr(view, "seat", None)
        face_down, motivo = decide_trips_visibility(
            view.own_up,
            view.own_down,
            new_card,
            rivals_up=rivals_up,
            community=tuple(getattr(view, "community", ()) or ()),
            known_dead=tuple(getattr(view, "known_dead", ()) or ()),
            hero_seat=hero_seat,
            params=self._params,
            fallback=lambda: self._inner.choose_face_down(view, new_card),
        )
        self.visibility_stats[motivo] += 1
        return face_down
