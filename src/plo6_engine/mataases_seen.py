"""El libro de cartas vistas de Mata Ases: memoria de foldeadas.

Capacidad pedida por el Ingeniero (2026-11-16 02:19): el cerebro
debe leer qué puede tener el rival «dándole una equity a sus
cartas sabiendo que muchas no le saldrán porque otros ya
foldearon». El humano pierde ese dato — al foldear, las cartas
del que se fue dejan de verse, y entre varias mesas o con mala
memoria se olvida qué se había mostrado —; la ventaja del
cerebro es que él SÍ anota y procesa todas las cartas que fueron
visibles, incluidas las de los que ya se retiraron.

Qué encontró la auditoría (docs/mataases_memoria_foldeadas.md,
sonda ``benchmarks/audit_mataases_foldeadas.py``):

- La MESA ya recuerda: las cartas boca arriba de un asiento que
  foldea permanecen en su estado y siguen viajando en el
  ``known_dead`` de todas las vistas posteriores de la mano
  (probado dentro de la mesa real: 300/300 eventos).
- Pero TODOS los estimadores estilo v1 (cerebro v1/v2, respaldo
  de la mesa, rivales fuertes, capa de equipo, candidata de
  lectura) recortan ``known_dead`` al presupuesto del mazo
  ``44 − 5·rivales activos`` quedándose con el PREFIJO de la
  lista ordenada por (rango, palo): el recorte olvida primero
  las cartas MÁS ALTAS — ases y reyes —. En el spot decisivo de
  la auditoría (calle final, campo completo), el A♥ y la K♥ que
  un jugador mostró y foldeó NO llegaban a ningún estimador,
  mientras su 3♣ y su 7♦ sí: la P(calificar) del rival con
  proyecto de color salió 0.684 en producción contra 0.752 con
  el libro completo.
- La capa de equipo pierde además la carta OCULTA de un socio
  en el momento en que foldea (solo cuenta socios activos),
  aunque el equipo la conoce legítimamente.

Lo que construye este módulo (sin tocar ``mataases_brain.py``):

1. :class:`SeenCardsBook` — el registro por mano de TODAS las
   cartas que han sido visibles en algún momento: asiento que
   las mostró, calle en que se vieron por primera vez, si
   llegaron por el volteo de la regla del Ingeniero
   (``check_round_flip``) y si su dueño ya se retiró. Solo entra
   lo que fue VISIBLE: la oculta de un rival que foldea jamás se
   registra (nunca se vio; registrarla sería una fuga).
2. :class:`SeenBookBridge` — mixin de mesa (patrón de los puentes
   del arnés de equipos) que alimenta el libro desde el estado
   real en cada vista y, SOLO en las vistas de los asientos
   héroe declarados, REORDENA el ``known_dead`` de la vista para
   que el recorte por presupuesto de los estimadores conserve
   primero las cartas de los retirados y después las de mayor
   rango. El CONJUNTO de muertas no cambia (ni una carta más,
   ni una menos: no hay información nueva ni fuga posible) y el
   simulador construye su mazo remanente como conjunto, así que
   cuando el recorte no muerde el resultado es bit a bit el
   histórico con la misma semilla; cuando muerde, sobreviven
   las cartas que el Ingeniero mandó no olvidar. Las vistas de
   los rivales NO se tocan: la memoria del campo queda como
   estaba (es un dato de equidad del campo, auditado, no una
   palanca de este frente).
3. :class:`BookTeamSeatPolicy` — la política de equipo con la
   fusión del libro: con ``count_folded_partners=True``, la
   oculta de un socio que ya foldeó se suma a las muertas del
   estado del héroe (con prioridad en el recorte). Con False
   (defecto) la política es la de equipo intacta, bit a bit.

Identidad: sin puente instalado, o con el puente y el libro
vacío, o con la fusión de equipo apagada, todo el sistema se
comporta exactamente como antes de este módulo.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Collection, Mapping, Sequence

from .cards import Card, CardLike, as_cards
from .mataases_team import TeamSeatPolicy, build_team_state
from .semillas import semilla_desde_vista

#: La carta se vio porque su dueño la recibió/mostró boca arriba.
SEEN_SHOWN = "shown"
#: La carta se vio porque la volteó la ronda sin apuesta
#: (regla del Ingeniero, ``check_round_flip``).
SEEN_FLIPPED = "flipped"


@dataclass(frozen=True)
class SeenCard:
    """Una carta que fue visible en algún momento de la mano."""

    card: Card
    seat: int  # asiento que la mostró
    street: int  # calle en curso cuando se vio por primera vez
    kind: str  # SEEN_SHOWN | SEEN_FLIPPED


class SeenCardsBook:
    """Registro por mano de todas las cartas que fueron visibles.

    Se alimenta por sincronización desde el estado de la mesa
    (:meth:`sync` con las cartas boca arriba por asiento en un
    instante dado): toda carta boca arriba presente se registra
    la primera vez que aparece y NUNCA sale del libro durante la
    mano — aunque su dueño se retire, aunque la mesa deje de
    mostrarla —. :meth:`clear_hand` lo vacía al abrir cada mano:
    ninguna carta cruza de una mano a otra.
    """

    def __init__(self) -> None:
        self.clear_hand()

    def clear_hand(self) -> None:
        self._seen: dict[Card, SeenCard] = {}
        self._by_seat: dict[int, list[Card]] = {}
        self._owner: dict[Card, int] = {}
        self._active: set[int] = set()
        self._folded: set[int] = set()

    # -- alimentación ---------------------------------------------------
    def sync(
        self,
        up_by_seat: Mapping[int, Sequence[CardLike]],
        *,
        active_seats: Collection[int],
        street: int,
        flipped: Mapping[int, CardLike] | None = None,
    ) -> None:
        """Registra las cartas boca arriba actuales del instante.

        ``flipped``: asiento -> la carta que la mecánica de volteo
        acaba de hacer visible para ese asiento (para asentarla
        con su clase); cualquier otra carta nueva entra como
        ``SEEN_SHOWN``. Los asientos con cartas registradas que ya
        no están activos quedan marcados como retirados.
        """
        flipped_map = {
            int(seat): as_cards((card,))[0]
            for seat, card in (flipped or {}).items()
        }
        for seat, cards in sorted(up_by_seat.items()):
            seat = int(seat)
            for card in as_cards(tuple(cards)):
                if card in self._seen:
                    continue
                kind = (
                    SEEN_FLIPPED
                    if flipped_map.get(seat) == card
                    else SEEN_SHOWN
                )
                self._seen[card] = SeenCard(
                    card=card, seat=seat, street=int(street), kind=kind
                )
                self._by_seat.setdefault(seat, []).append(card)
                self._owner[card] = seat
        self._active = {int(s) for s in active_seats}
        for seat in self._by_seat:
            if seat not in self._active:
                self._folded.add(seat)

    # -- consulta ---------------------------------------------------------
    def seen_cards(self) -> tuple[Card, ...]:
        """Todas las cartas registradas, en orden de registro."""
        return tuple(self._seen)

    def records(self) -> tuple[SeenCard, ...]:
        return tuple(self._seen.values())

    def cards_of(self, seat: int) -> tuple[Card, ...]:
        return tuple(self._by_seat.get(int(seat), ()))

    def folded_seats(self) -> frozenset[int]:
        return frozenset(self._folded)

    def is_folded(self, seat: int) -> bool:
        return int(seat) in self._folded

    def folded_cards(self) -> tuple[Card, ...]:
        """Las cartas registradas de los asientos ya retirados."""
        out: list[Card] = []
        for seat in sorted(self._folded):
            out.extend(self._by_seat.get(seat, ()))
        return tuple(out)

    def flipped_cards(self) -> tuple[Card, ...]:
        return tuple(
            rec.card for rec in self._seen.values() if rec.kind == SEEN_FLIPPED
        )

    def dead_for(self, viewer_seat: int) -> tuple[Card, ...]:
        """El libro completo como muertas para un asiento: todo lo
        visto menos lo del propio asiento (sus cartas son suyas,
        no muertas). Sin recorte: es el conjunto que consumen los
        estimadores por completación (lectura, condicionado), que
        no reparten manos enteras y no tienen el problema de
        presupuesto de los estilo v1."""
        return tuple(
            card
            for card, rec in self._seen.items()
            if rec.seat != int(viewer_seat)
        )

    def prioritized_dead(
        self,
        *,
        viewer_seat: int,
        available: Sequence[CardLike],
    ) -> tuple[Card, ...]:
        """Reordena ``available`` para que el recorte conserve lo
        importante.

        ``available`` es el conjunto de muertas que la vista ya
        trae (el libro no añade ni quita cartas: devuelve el
        MISMO conjunto). Orden resultante:

        1. las cartas de los asientos RETIRADOS (por asiento y
           orden de registro) — las que el Ingeniero mandó no
           olvidar jamás —;
        2. el resto por rango descendente (los ases primero: son
           la moneda de la calificación), con el palo como
           desempate determinista;
        3. cualquier carta de ``available`` que el libro no
           conozca (no debería ocurrir: el libro registra toda
           carta visible; se conserva al final, en su orden, por
           defensa).

        Si el libro está vacío devuelve ``available`` intacto.
        """
        avail = list(as_cards(tuple(available)))
        if not self._seen or not avail:
            return tuple(avail)
        avail_set = set(avail)
        out: list[Card] = []
        used: set[Card] = set()
        for seat in sorted(self._folded):
            if seat == int(viewer_seat):
                continue
            for card in self._by_seat.get(seat, ()):
                if card in avail_set and card not in used:
                    out.append(card)
                    used.add(card)
        rest = [c for c in avail if c not in used]
        rest.sort(key=lambda c: (-c.rank, c.suit))
        out.extend(rest)
        return tuple(out)


# ---------------------------------------------------------------------------
# Puente de mesa: alimenta el libro y prioriza las vistas del héroe
# ---------------------------------------------------------------------------


class SeenBookBridge:
    """Mixin de mesa que mantiene el libro desde el estado real.

    Se compone como los puentes del arnés de equipos
    (``class MiMesa(SeenBookBridge, ProfTable)``): sincroniza el
    libro en cada construcción de vista (toda decisión y toda
    elección de visibilidad pasan por ``_view``), captura las
    cartas del volteo en ``_apply_check_flip`` antes de que se
    aplique, y limpia el libro al abrir cada mano.

    La priorización se aplica SOLO a las vistas de los asientos
    de ``seen_book_seats``: las vistas de los demás asientos (el
    campo) salen intactas, bit a bit.
    """

    seen_book: SeenCardsBook | None = None
    seen_book_seats: frozenset = frozenset()
    _seen_flip_pending: dict = {}

    def _seen_sync(self, seats, street: int) -> None:
        book = self.seen_book
        if book is None:
            return
        up_by_seat = {s: tuple(st.up) for s, st in enumerate(seats)}
        active = {s for s, st in enumerate(seats) if st.in_hand}
        flipped = self._seen_flip_pending
        self._seen_flip_pending = {}
        book.sync(
            up_by_seat, active_seats=active, street=street, flipped=flipped
        )

    def _view(
        self, seats, seat, street, community, current_bet, committed, min_raise_to
    ):
        self._seen_sync(seats, street)
        view = super()._view(
            seats, seat, street, community, current_bet, committed, min_raise_to
        )
        book = self.seen_book
        if book is not None and seat in self.seen_book_seats:
            new_dead = book.prioritized_dead(
                viewer_seat=seat, available=view.known_dead
            )
            if tuple(new_dead) != tuple(view.known_dead):
                view = replace(view, known_dead=new_dead)
        return view

    def _apply_check_flip(self, seats, had_bet):
        if (
            self.seen_book is not None
            and getattr(self.config, "check_round_flip", False)
            and not had_bet
        ):
            self._seen_flip_pending = {
                s: st.down
                for s, st in enumerate(seats)
                if st.in_hand and st.down is not None
            }
        return super()._apply_check_flip(seats, had_bet)

    def play_hand(self):
        if self.seen_book is not None:
            self.seen_book.clear_hand()
            self._seen_flip_pending = {}
        return super().play_hand()


# ---------------------------------------------------------------------------
# Capa de equipo: la oculta del socio retirado no se olvida
# ---------------------------------------------------------------------------


def merge_folded_partner_downs(
    state,
    *,
    hero_seat: int,
    team_seats: Collection[int],
    partners: Mapping,
    active_seats: Collection[int],
):
    """Suma al estado las ocultas de los socios ya retirados.

    ``build_team_state`` solo cuenta a los socios ACTIVOS: en el
    instante en que un socio foldea, su carta oculta — que el
    equipo conoce legítimamente y que está físicamente fuera del
    mazo — deja de contar como muerta y el simulador puede
    repartírsela a un rival. Esta fusión la devuelve a las
    muertas con prioridad máxima (va primera: el recorte por
    presupuesto sacrifica antes cualquier carta pública). Las
    cartas boca arriba del socio retirado ya viajan en el estado
    por la vista; aquí solo entra su oculta, una por socio
    retirado. Sin socios retirados con oculta conocida, el estado
    devuelto es el mismo objeto (identidad).
    """
    active = {int(s) for s in active_seats}
    extra: list[Card] = []
    for seat in sorted(int(s) for s in team_seats):
        if seat == int(hero_seat) or seat in active:
            continue
        info = partners.get(seat)
        if info is not None:
            extra.append(info.down)
    if not extra:
        return state
    own = as_cards(tuple(state.own_cards))
    comm = as_cards(tuple(state.community))
    dead = as_cards(tuple(state.known_dead))
    seen = set(dead) | set(own) | set(comm)
    extra = [c for c in extra if c not in seen]
    if not extra:
        return state
    merged = tuple(extra) + tuple(dead)
    needed = (5 - len(own)) + int(state.num_opponents) * 5 + (3 - len(comm))
    budget = 52 - len(own) - len(comm) - needed
    return replace(state, known_dead=merged[: max(0, budget)])


class BookTeamSeatPolicy(TeamSeatPolicy):
    """Política de equipo con la fusión del libro de foldeadas.

    Con ``count_folded_partners=False`` (defecto) es la
    :class:`TeamSeatPolicy` intacta: ``__call__`` delega entero
    en el padre (identidad estructural). Con True, replica el
    ``__call__`` del padre — el mismo patrón aceptado en
    ``mataases_bluff_read`` — insertando
    :func:`merge_folded_partner_downs` entre la transformación
    de equipo y la decisión, y después aplica la candidata de
    lectura igual que el padre.
    """

    def __init__(
        self, *args, count_folded_partners: bool = False, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self._count_folded_partners = bool(count_folded_partners)
        if self._count_folded_partners:
            self.name = f"{self.name}_libro"

    def __call__(self, view):
        if not self._count_folded_partners:
            return super().__call__(view)
        from .brain import Action
        from .mataases_table import Decision as TableDecision
        from .mataases_team import apply_read_candidate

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
        state = merge_folded_partner_downs(
            state,
            hero_seat=self._seat,
            team_seats=self._config.team_seats,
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
