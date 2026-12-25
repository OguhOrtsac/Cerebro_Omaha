"""Estado de mano de una mesa y botones de acción pot-limit.

Lógica PURA (sin base de datos ni red): una :class:`TableSession`
guarda el estado vivo de UNA mesa — stacks vivos por asiento,
aportaciones de la calle, bote de calles anteriores, apuesta vigente,
tamaño de la última subida, asientos foldeados, botón, calle y turno —
y aplica las acciones discretas que el diseño del usuario pide:

- ``fold(seat)`` — foldear.
- ``call(seat)`` — igualar: cobra el monto EXACTO por igualar
  (o lo que quede de stack, all-in).
- ``raise_to(seat, total)`` — subir a un total de calle, validado
  contra los límites pot-limit (abajo).
- ``post(seat, amount)`` — aportar sin subir (ciegas): reduce el
  stack y, si supera la apuesta vigente, se convierte en ella.
- ``next_street()`` — barre las aportaciones de la calle al bote.
- ``award_pot(winners)`` — otorga el bote al ganador o ganadores
  (reparto en partes iguales; el resto de centavos se reparte de uno
  en uno a los primeros ganadores y se DECLARA en el detalle).
- ``new_hand()`` — mano siguiente: los stacks PERSISTEN (no vuelven
  al valor inicial) y el botón rota entre los asientos ocupados.
- ``set_stack(seat, value)`` — re-carga manual de un asiento.

Límites pot-limit (la MISMA fórmula verificada del proyecto,
``brain.pot_limit_limits``, sin tocar ese módulo; hay un test de
cruce que compara ambas implementaciones en una rejilla de estados):

- ``to_call = apuesta_vigente - aportado_por_el_asiento``.
- Igualar añade ``min(to_call, stack)``; el bote tras igualar es
  ``bote_total + igualada``.
- Incremento máximo de una subida = el bote tras igualar; el total
  máximo de la calle = ``aportado + min(stack, igualada + bote tras
  igualar)`` (topado por el stack vivo).
- Incremento mínimo: si hay apuesta vigente, ``max(última_subida,
  1 BB)`` — el mínimo de RE-subir es el tamaño de la última subida —;
  para ABRIR (sin apuesta en la calle) el mínimo es 1 ciega grande:
  «el mínimo no existe como tal, nomás es una ciega».
- All-in por debajo del mínimo: si el stack no alcanza para el
  mínimo pero sí supera la apuesta vigente, el asiento puede ir
  all-in por su resto; se declara en el detalle y NO actualiza el
  tamaño de la última subida (no reabre la acción).

Límite de apuesta (integración Hold'em del enchufe, v2.9,
2026-11-30): la sesión lee ``bet_limit`` del dict de la mesa si
viene declarado; sin declaración, Omaha es ``POT_LIMIT`` (la
fórmula de arriba, intacta) y Hold'em es ``NO_LIMIT``: el
incremento máximo de la subida pasa a ser el stack (hasta el
all-in) y todo lo demás — mínimos, all-in corto, capas — queda
igual. Sin este paso, una subida no-limit de un rival (un shove
por encima del tope pot-limit) no se podía ni registrar.

Todo el dinero se maneja en ciegas grandes (BB) con redondeo a
centavos (2 decimales) en cada mutación: la conservación de fichas
(stacks + bote + aportaciones = total inicial) es exacta al centavo
mientras no se edite un stack a mano.

La foto completa del estado sale de :meth:`TableSession.snapshot`
(dict JSON puro); combinada con la mesa persistida por
:func:`plo6_engine.tables.build_table_state` es el estado que una
futura capa de sincronía repartirá entre las copias del equipo.

Memoria de la mano (2026-11-05, auditoría de faltantes contra los
perfiles Shanky, ``docs/faltantes_shanky.md`` §3.1/§3.3/§3.4): la
sesión registra la SECUENCIA de acciones de la mano en curso
(``action_log``: por entrada, mano, calle, asiento, tipo máquina
—"raise"/"call"/"check"/"post"/"fold"— y montos) y lleva los
contadores que el cerebro consume: subidas en la calle y en la mano
(cada ``raise_to`` que eleva la apuesta vigente; las ciegas posteadas
NO cuentan, como en el arnés de banco), última acción máquina de cada
asiento en la calle (``_Seat.last_kind``, distinta de la etiqueta
visible ``last_action``), subidas posteriores a la última acción de
cada asiento e inversión acumulada de la mano por asiento
(``_Seat.hand_bet``, que NO se reinicia al cambiar de calle).
:meth:`TableSession.decision_context` expone todo eso por asiento en
el formato de los campos nuevos de ``brain.DecisionState``. El
registro sobrevive al reparto del bote (es la historia de la mano) y
se limpia al repartir la mano siguiente.

Doble board (integración 2026-11-09, ``docs/plo6_doble.md`` §12):
la sesión guarda AHORA también los boards de la mano — una lista
por board, por separado y en orden — derivados de la variante de
la mesa (``PLO5_DB``/``PLO6_DB`` = 2 boards; el resto, 1). La foto
(:meth:`TableSession.snapshot`) los expone como ``boards`` (las dos
listas), ``board`` (el primero, compatibilidad) y ``board2`` (el
segundo o ``None``), junto con ``num_boards`` y ``double_board``:
es el segundo board que viaja en la foto compartida de
``tables.build_table_state`` y, con ella, en la sincronía. Los
boards avanzan en espejo (3+3, 1+1, 1+1) con
:meth:`TableSession.apply_board`; ``begin_hand`` (alias
``hand_start``) acepta la lista de boards inicial de la variante y
``restore_hand_state`` la foto completa con ambos boards. Sin
boards declarados, el comportamiento es exactamente el previo.
"""

from __future__ import annotations

import time
from typing import Optional, Sequence

from .cards import CardError, as_cards, ensure_no_duplicates
from .tables import (KIND_COMPANERO, KIND_EMPTY, KIND_RIVAL, KIND_YO,
                     MAX_SEATS_PER_TABLE, MIN_SEATS_PER_TABLE,
                     SEATS_PER_TABLE)

BIG_BLIND = 1.0

STREET_NAMES: tuple[str, ...] = ("preflop", "flop", "turn", "river")


class TableSessionError(ValueError):
    """Acción inválida en la mesa (límites, turno, estado de la mano)."""


def _money(value: float) -> float:
    return round(float(value), 2)


class _Seat:
    __slots__ = (
        "seat",
        "kind",
        "name",
        "stack",
        "street_bet",
        "folded",
        "last_action",
        "hand_bet",
        "last_kind",
    )

    def __init__(self, seat: int, kind: str, name: str, stack: float) -> None:
        self.seat = seat
        self.kind = kind
        self.name = name
        self.stack = _money(stack)
        self.street_bet = 0.0
        self.folded = False
        # Etiqueta visible de su última acción de la calle, con los
        # nombres de la sala (Retirarse/Apostar/Pasar/Igualó/Subió/
        # Ciega); se borra al cambiar de calle.
        self.last_action: Optional[str] = None
        # Memoria de la mano (auditoría Shanky §3.1/§3.4): total
        # aportado en TODA la mano (no se reinicia por calle) y tipo
        # máquina de su última acción de la calle
        # ("raise"/"call"/"check"/"post"/"fold"), para el cerebro.
        self.hand_bet: float = 0.0
        self.last_kind: Optional[str] = None


class TableSession:
    """Estado vivo de la mano en una mesa (una instancia por mesa)."""

    def __init__(self, table: dict) -> None:
        """Se construye desde el dict de ``TableStore.get_table``.

        Los stacks vivos arrancan del stack registrado de cada
        asiento; la mano 1 queda activa con el botón en el primer
        asiento ocupado. El nº de asientos físicos lo manda la
        mesa (``num_seats``: 5..9 en las dinámicas; 6 si el
        dict no lo trae, como siempre).
        """
        self.table_id: int = int(table["id"])
        self.variant: str = table["variant"]
        _declared_seats = table.get("num_seats")
        if isinstance(_declared_seats, int) \
                and MIN_SEATS_PER_TABLE <= _declared_seats \
                <= MAX_SEATS_PER_TABLE:
            self.num_seats: int = _declared_seats
        else:
            self.num_seats: int = SEATS_PER_TABLE
        # Límite de apuesta de la mesa (integración Hold'em del
        # enchufe, v2.9): el dict de la mesa puede declararlo en
        # ``bet_limit``; sin declaración, Omaha es POT_LIMIT y
        # Hold'em es NO_LIMIT. Solo cambia el TOPE de la subida
        # en legal_limits (no-limit = hasta el all-in); el mínimo
        # y todo lo demás son los mismos.
        _declared_limit = str(table.get("bet_limit") or "") \
            .strip().upper()
        if _declared_limit in ("NO_LIMIT", "POT_LIMIT"):
            self.bet_limit: str = _declared_limit
        elif self.variant == "HOLDEM":
            self.bet_limit = "NO_LIMIT"
        else:
            self.bet_limit = "POT_LIMIT"
        bb = _money(float(table.get("big_blind") or BIG_BLIND))
        self.big_blind: float = bb if bb > 0 else BIG_BLIND
        self._seats: dict[int, _Seat] = {}
        for s in table["seats"]:
            if s["kind"] != KIND_EMPTY:
                self._seats[int(s["seat"])] = _Seat(
                    int(s["seat"]), s["kind"], s["name"], float(s["stack_bb"])
                )
        self.pot_carried: float = 0.0
        self.current_bet: float = 0.0
        self.last_raise_size: Optional[float] = None
        self.street_index: int = 0
        # Boards de la mano (integración doble board, §12): una
        # lista de cartas (texto) POR board, por separado y en
        # orden. El nº de boards lo manda la variante de la mesa.
        self.num_boards: int = 2 if str(self.variant).endswith("_DB") else 1
        self.boards: list[list[str]] = [[] for _ in range(self.num_boards)]
        occupied = sorted(self._seats)
        self.button: Optional[int] = occupied[0] if occupied else None
        self.hand_number: int = 1
        self.hand_active: bool = True
        self.turn_seat: Optional[int] = None
        # Cuándo empezó el turno vigente (monotónico, segundos):
        # lo pone set_turn() cada vez que el turno cambia de
        # asiento. El retardo de la acción se mide desde aquí
        # (cambio de Hugo 2026-12-04: de 1-3 s desde que le toca
        # el turno al héroe, no desde que llega el consejo).
        self.turn_started_at: Optional[float] = None
        # Memoria de la mano (auditoría Shanky §3.1): secuencia de
        # acciones y contadores de subidas (ver docstring del módulo).
        self.action_log: list[dict] = []
        self.raises_street: int = 0
        self.raises_hand: int = 0
        self._raises_after_action: dict[int, int] = {}
        self._acted_street: set[int] = set()
        self._street_first_actor: Optional[int] = None
        # Repartidos de la mano en curso (2026-12-03, mesa 6 mano
        # 22): asientos del contrato que SÍ recibieron cartas en
        # ESTA mano (DealerInfoRSP.start_info, is_in_game=true).
        # None = sin declarar (alimentadores viejos / pruebas
        # sintéticas): todos los ocupados, como siempre. Un
        # jugador que se sienta en medio de la mano y todavía no
        # juega (sentado después del botón, esperando a que pase)
        # NO está repartido y no recibe turno, aunque tenga fichas.
        self._dealt: set[int] | None = None
        self._set_turn_after(self.button)

    def set_num_seats(self, num_seats: int) -> None:
        """Actualiza el nº de asientos físicos (la mesa creció:
        un snapshot posterior trajo un asiento más alto que los
        que la mesa tenía). Solo sube dentro de 5..9 y nunca
        mueve a los sentados: la foto pasa a emitir los asientos
        nuevos como vacíos."""
        if isinstance(num_seats, bool) \
                or not isinstance(num_seats, int) \
                or not MIN_SEATS_PER_TABLE <= num_seats \
                <= MAX_SEATS_PER_TABLE:
            raise TableSessionError(
                f"Nº de asientos inválido: {num_seats!r} "
                f"(5..{MAX_SEATS_PER_TABLE})")
        if num_seats < self.num_seats:
            raise TableSessionError(
                f"La mesa no encoge: tiene {self.num_seats} asientos "
                f"y llegó {num_seats}.")
        self.num_seats = num_seats

    def add_seat(self, seat: int, kind: str, name: str,
                 stack: float) -> dict:
        """Sienta a un jugador NUEVO en la mesa en curso, sin resetearla.

        Vivo 2026-12-04, mesa 13 (PLO5 cash) y mesa 14 (PLO6_DB): un
        jugador se sienta en un asiento vacío y ya está jugando la
        mano en curso, pero el roster del cerebro no lo trae (el
        snapshot que lo añade llega entre manos o no llega a tiempo).
        Sus acciones se rechazaban ASIENTO_INVALIDO y el hand_end con
        él de ganador se rechazaba y la mano se abandonaba. La acción
        (o el cierre) ES la corroboración de que el asiento está
        ocupado: se admite aquí, sin tocar bote, calle, apuestas ni a
        los demás asientos. El stack es el mínimo que la acción
        prueba (quien llama lo fija); el próximo snapshot/resync
        desde start_info lo corrige. Si la mano declaró repartidos
        (``_dealt``), el admitido entra en la lista: está jugando
        esta mano, así que sí recibe turno.
        """
        if isinstance(seat, bool) or not isinstance(seat, int) \
                or not 1 <= seat <= self.num_seats:
            raise TableSessionError(
                f"Asiento inválido: {seat!r} (1..{self.num_seats}).")
        if seat in self._seats:
            raise TableSessionError(
                f"El asiento {seat} ya está ocupado en esta sesión.")
        if kind not in (KIND_YO, KIND_COMPANERO, KIND_RIVAL):
            raise TableSessionError(
                f"Tipo de ocupante inválido: {kind!r} "
                "(yo/compañero/rival).")
        if not isinstance(name, str) or not name.strip():
            raise TableSessionError("El asiento nuevo necesita nombre.")
        if isinstance(stack, bool) or not isinstance(stack, (int, float)) \
                or float(stack) < 0:
            raise TableSessionError(f"Stack inválido: {stack!r}.")
        self._seats[seat] = _Seat(seat, kind, name.strip(), float(stack))
        if self._dealt is not None:
            self._dealt.add(seat)
        return {"action": "add_seat", "seat": seat, "kind": kind,
                "name": name.strip(), "stack": _money(stack)}

    # ------------------------------------------------------------------
    # utilidades internas
    # ------------------------------------------------------------------
    def _seat(self, seat: int) -> _Seat:
        if isinstance(seat, bool) or not isinstance(seat, int) or seat not in self._seats:
            raise TableSessionError(
                f"El asiento {seat!r} no está ocupado en esta mesa."
            )
        return self._seats[seat]

    def resync_stack(self, seat: int, minimo: float) -> float:
        """Repone el stack del asiento a ``minimo`` si está por debajo.

        Resincronización (vivo 2026-12-03, mesa 6): el stack del
        cerebro está desfasado (un asiento que sí juega marca 2
        fichas y apuesta 10) y el tráfico vivo prueba que el
        asiento tiene al menos ``minimo`` fichas (su acción las
        exige). Solo sube, nunca baja: no se inventa un stack
        total, solo se garantiza que esta acción que ya ocurrió
        cabe. Devuelve el stack resultante.
        """
        st = self._seat(seat)
        if st.stack < _money(minimo):
            st.stack = _money(minimo)
        return st.stack

    def _require_active(self) -> None:
        if not self.hand_active:
            raise TableSessionError(
                "La mano ya terminó (el bote se otorgó): inicia una nueva mano."
            )

    # ------------------------------------------------------------------
    # boards (integración doble board, docs/plo6_doble.md §12)
    # ------------------------------------------------------------------
    def _clean_boards(self, boards, *, context: str) -> list[list[str]]:
        """Valida una lista de boards COMPLETOS de la variante.

        Debe traer exactamente ``num_boards`` boards, todos con el
        MISMO nº de cartas (las calles avanzan en espejo: 0, 3, 4 o
        5 por board) y sin ninguna carta repetida entre boards.
        Devuelve las listas normalizadas (texto canónico).
        """
        if not isinstance(boards, (list, tuple)):
            raise TableSessionError(
                f"{context}: se esperaba una lista de {self.num_boards} "
                f"board(s); llegó {boards!r}."
            )
        if len(boards) != self.num_boards:
            raise TableSessionError(
                f"{context}: la variante {self.variant} usa "
                f"{self.num_boards} board(s); llegaron {len(boards)}."
            )
        cleaned: list[list[str]] = []
        lengths: set[int] = set()
        for j, raw in enumerate(boards):
            if not isinstance(raw, (list, tuple)):
                raise TableSessionError(
                    f"{context}: el board {j + 1} debe ser una lista de "
                    f"cartas; llegó {raw!r}."
                )
            try:
                cards = as_cards(list(raw))
            except CardError as exc:
                raise TableSessionError(
                    f"{context}: board {j + 1}: {exc}") from exc
            if len(cards) not in (0, 3, 4, 5):
                raise TableSessionError(
                    f"{context}: el board {j + 1} lleva {len(cards)} "
                    "cartas; un board acumulado lleva 0, 3, 4 o 5."
                )
            lengths.add(len(cards))
            cleaned.append([str(c) for c in cards])
        if len(lengths) > 1:
            raise TableSessionError(
                f"{context}: los boards avanzan en espejo y deben llevar "
                f"el mismo nº de cartas; llegaron longitudes "
                f"{sorted(lengths)}."
            )
        flat = [c for b in cleaned for c in b]
        try:
            ensure_no_duplicates(as_cards(flat), context)
        except CardError as exc:
            raise TableSessionError(str(exc)) from exc
        return cleaned

    @staticmethod
    def _street_index_for_length(n: int) -> int:
        return {0: 0, 3: 1, 4: 2, 5: 3}[n]

    def decision_boards(self):
        """Los boards en el formato de ``brain.DecisionState``:
        lista plana en board sencillo; tupla de dos listas en
        doble board (``double_board=True`` en el cerebro)."""
        if self.num_boards == 2:
            return (list(self.boards[0]), list(self.boards[1]))
        return list(self.boards[0])

    def set_boards(self, boards) -> dict:
        """Fija los boards COMPLETOS de la mano en curso (validados)
        y deriva la calle de su longitud. Vía de carga, como
        ``restore_hand_state``: no es una acción de juego."""
        self._require_active()
        cleaned = self._clean_boards(boards, context="boards de la mano")
        self.boards = cleaned
        self.street_index = self._street_index_for_length(len(cleaned[0]))
        return {"action": "set_boards",
                "street": STREET_NAMES[self.street_index],
                "boards": [list(b) for b in self.boards]}

    def apply_board(self, new_boards) -> dict:
        """Avanza UNA calle con las cartas NUEVAS de cada board.

        ``new_boards`` trae una lista por board (3 por board en el
        flop, 1 en turn y river), en el mismo orden de la mesa. Se
        valida TODO antes de tocar el estado (conteos por calle,
        duplicadas contra los boards acumulados) y después se barre
        la calle con la maquinaria de siempre (``next_street``).
        """
        self._require_active()
        current_len = len(self.boards[0]) if self.boards else 0
        expected_new = {0: 3, 3: 1, 4: 1}.get(current_len)
        if expected_new is None:
            raise TableSessionError(
                "Los boards ya están completos (river): no hay calle "
                "siguiente; otorga el bote o inicia una nueva mano."
            )
        if not isinstance(new_boards, (list, tuple)) \
                or len(new_boards) != self.num_boards:
            raise TableSessionError(
                f"El evento de board debe traer {self.num_boards} "
                f"lista(s) de cartas nuevas (una por board); llegó "
                f"{new_boards!r}."
            )
        cleaned_new: list[list[str]] = []
        for j, raw in enumerate(new_boards):
            if not isinstance(raw, (list, tuple)):
                raise TableSessionError(
                    f"Las cartas nuevas del board {j + 1} deben ser una "
                    f"lista; llegó {raw!r}."
                )
            try:
                cards = as_cards(list(raw))
            except CardError as exc:
                raise TableSessionError(
                    f"Cartas nuevas del board {j + 1}: {exc}") from exc
            if len(cards) != expected_new:
                raise TableSessionError(
                    f"La calle trae {expected_new} carta(s) NUEVAS por "
                    f"board; el board {j + 1} trae {len(cards)}."
                )
            cleaned_new.append([str(c) for c in cards])
        flat = [c for b in self.boards for c in b] \
            + [c for b in cleaned_new for c in b]
        try:
            ensure_no_duplicates(as_cards(flat), "los boards de la mano")
        except CardError as exc:
            raise TableSessionError(str(exc)) from exc
        for j in range(self.num_boards):
            self.boards[j] = self.boards[j] + cleaned_new[j]
        result = self.next_street()
        result["boards"] = [list(b) for b in self.boards]
        result["new_cards"] = cleaned_new
        return result

    @property
    def pot_total(self) -> float:
        """Bote total ahora: calles anteriores + aportaciones de la calle."""
        return _money(self.pot_carried + sum(s.street_bet for s in self._seats.values()))

    def _next_actor(self, after: Optional[int]) -> Optional[int]:
        """Siguiente asiento que puede actuar tras ``after`` (circular).

        Puede actuar: ocupado, no foldeado y con fichas. Si solo queda
        un asiento sin foldear, la mano ya no tiene acción: None.
        Con la lista de repartidos declarada (``_dealt``), solo los
        repartidos actúan: el que se sentó en medio de la mano y
        todavía no juega no recibe turno (mesa 6, mano 22).

        Fin de ronda (mesa 14, mano 20, 2026-12-04): un asiento
        solo necesita actuar si todavía no decidió en esta calle
        (no está en ``_acted_street``), si le falta igualar la
        apuesta vigente (``street_bet < current_bet``) o si solo
        posteó la ciega (``last_kind == "post"``: la ciega grande
        conserva su opción aunque ya haya igualado). Si ningún
        asiento vivo necesita actuar, la ronda terminó y no hay
        turno: None. Antes, el turno volvía circularmente al
        héroe tras el último fold y ``advice()`` re-disparaba un
        consejo rancio (RAISE 100.0 tras la apuesta del héroe en
        el river) que se quedaba pegado en el overlay tras el
        cierre de la mano; ahora el consejo queda no disponible
        hasta la calle siguiente.
        """
        live = [seat_no for seat_no, s in self._seats.items()
                if not s.folded
                and (self._dealt is None or seat_no in self._dealt)]
        if len(live) <= 1:
            return None
        order = sorted(self._seats)
        if after is None:
            candidates = order
        else:
            candidates = [s for s in order if s > after] + [s for s in order if s <= after]
        for seat_no in candidates:
            seat = self._seats[seat_no]
            if seat.folded or seat.stack <= 0 \
                    or (self._dealt is not None and seat_no not in self._dealt):
                continue
            needs_to_act = (
                seat_no not in self._acted_street
                or seat.street_bet < self.current_bet
                or seat.last_kind == "post"
            )
            if needs_to_act:
                return seat_no
        return None

    def set_turn(self, seat: Optional[int]) -> None:
        """Fija el turno y sella cuándo empezó.

        Si el asiento cambia (o se fija por primera vez), el
        turno vigente empieza ahora (``turn_started_at``). Si
        se repite el mismo asiento, el sello no se toca: el
        turno no empezó de nuevo.
        """
        if seat != self.turn_seat:
            self.turn_seat = seat
            self.turn_started_at = (
                time.monotonic() if seat is not None else None)

    def _set_turn_after(self, after: Optional[int]) -> None:
        self.set_turn(self._next_actor(after))

    def _advance_turn(self, actor: int) -> None:
        self.set_turn(self._next_actor(actor))

    def _record(
        self,
        seat: int,
        kind: str,
        action: str,
        amount: float,
        raise_to: Optional[float] = None,
    ) -> None:
        """Registra una acción en la secuencia de la mano en curso.

        ``kind`` es el tipo máquina ("raise"/"call"/"check"/"post"/
        "fold") que alimenta ``decision_context``; la etiqueta
        visible de la sala vive aparte en ``_Seat.last_action``.
        """
        if self._street_first_actor is None:
            self._street_first_actor = seat
        self._acted_street.add(seat)
        self._seats[seat].last_kind = kind
        # Sello de subidas al momento de ESTA acción (cualquier
        # tipo, no solo subidas): es la base para contar cuántas
        # subidas ocurrieron DESPUÉS de la última acción del
        # asiento — también cuando pasó (check) o igualó. Sin este
        # sello en las acciones no agresivas, el spot «pasé y me
        # subieron» quedaba invisible para el contexto de decisión
        # (segunda acción tras el check, 2026-12-03). En raise_to
        # el sello ya se puso tras el incremento; este es el mismo
        # valor y no cambia ese caso.
        self._raises_after_action[seat] = self.raises_street
        self.action_log.append(
            {
                "seq": len(self.action_log),
                "hand": self.hand_number,
                "street": STREET_NAMES[self.street_index],
                "seat": seat,
                "kind": kind,
                "action": action,
                "amount": _money(amount),
                "raise_to": _money(raise_to) if raise_to is not None else None,
            }
        )

    def decision_context(self, seat: int) -> dict:
        """Memoria de la mano desde el asiento, para ``DecisionState``.

        Devuelve los campos de memoria/inversión del cerebro:
        subidas enfrentadas (calle y mano), última acción máquina
        del asiento en la calle, subidas desde esa acción (con la
        bandera ``hero_was_reraised``), cuántos quedan por actuar
        tras él en esta calle (``still_to_act``: orden cíclico desde
        el primer actor de la calle, vivos, con fichas y que aún no
        actuaron) y la fracción de su stack inicial de la mano ya
        invertida (``total_invested_pct``; el stack inicial se
        reconstruye como stack vivo + aportado en la mano).
        """
        st = self._seat(seat)
        still = 0
        if self._street_first_actor is not None:
            order = sorted(self._seats)
            first = self._street_first_actor
            rotated = [s for s in order if s >= first] + [
                s for s in order if s < first
            ]
            if seat in rotated:
                idx = rotated.index(seat)
                still = sum(
                    1
                    for s in rotated[idx + 1 :]
                    if not self._seats[s].folded
                    and self._seats[s].stack > 0
                    and s not in self._acted_street
                )
        last = st.last_kind
        # Subidas posteriores a la ÚLTIMA acción del asiento, sea
        # cual sea: apostar/subir (me resubieron), PASAR (pasé y me
        # subieron — la segunda acción tras el check es un caso
        # propio del cerebro, 2026-12-03), igualar (igualé y
        # subieron detrás) o postear la ciega (me subieron sobre la
        # ciega). Antes el conteo solo existía si la última acción
        # había sido agresiva y el spot del check quedaba en cero.
        raises_since = (
            self.raises_street - self._raises_after_action.get(seat, 0)
            if last is not None
            else 0
        )
        start_stack = _money(st.stack + st.hand_bet)
        return {
            "raises_faced_street": self.raises_street,
            "raises_faced_hand": self.raises_hand,
            "hero_last_action": last,
            "raises_since_hero_action": raises_since,
            # «Me volvieron a subir»: la acción le regresó con
            # subida tras CUALQUIER acción suya de la calle — la
            # agresiva (bet/raise) y también el check, el call y el
            # post de ciega. Antes solo contaba la agresiva.
            "hero_was_reraised": bool(
                last is not None and raises_since >= 1
            ),
            # El spot con nombre propio: pasó en esta calle y le
            # subieron detrás; la decisión que sigue es la SEGUNDA
            # acción tras el check, no la primera de la calle.
            "hero_checked_and_raised": bool(
                last == "check" and raises_since >= 1
            ),
            "still_to_act": still,
            "total_invested_pct": (
                round(st.hand_bet / start_stack, 4) if start_stack > 0 else None
            ),
            "street": STREET_NAMES[self.street_index],
            # Boards por separado (doble board, §12): el llamador
            # los pasa a DecisionState con decision_boards().
            "boards": [list(b) for b in self.boards],
            "double_board": self.num_boards == 2,
        }

    # ------------------------------------------------------------------
    # límites pot-limit
    # ------------------------------------------------------------------
    def legal_limits(self, seat: int) -> dict:
        """Límites legales del asiento ahora (fórmula pot-limit del
        proyecto; ver el docstring del módulo). En una mesa
        NO_LIMIT (Hold'em) el incremento máximo es el stack: la
        subida puede llegar hasta el all-in."""
        st = self._seat(seat)
        to_call = _money(max(0.0, self.current_bet - st.street_bet))
        call_amount = _money(min(to_call, st.stack))
        pot_after_call = _money(self.pot_total + call_amount)
        if self.current_bet > 0:
            min_increment = max(
                self.last_raise_size
                if self.last_raise_size is not None else self.big_blind,
                self.big_blind,
            )
            max_increment = pot_after_call
        else:
            min_increment = self.big_blind
            max_increment = self.pot_total
        if self.bet_limit == "NO_LIMIT":
            max_increment = st.stack
        max_additional = _money(min(st.stack, call_amount + max_increment))
        max_raise_to = _money(st.street_bet + max_additional)
        min_raise_to = _money(st.street_bet + call_amount + min_increment)
        all_in_to = _money(st.street_bet + st.stack)
        # A-007 / docs/allin_corto.md §4 — claves de stack efectivo.
        # ``max_matchable_to``: mayor total de calle que algún rival
        # vivo, no foldeado y con fichas puede igualar por completo
        # (su apuesta de calle + su stack); None si no hay ninguno.
        # Es INFORMATIVO para el tope efectivo (una subida por encima
        # de lo que nadie puede igualar sigue siendo legal: el
        # excedente vuelve en el reparto por capas), PERO decide si
        # subir es posible en absoluto (ver ``can_raise`` abajo).
        matchable = [
            _money(other.street_bet + other.stack)
            for other_seat, other in self._seats.items()
            if other_seat != seat and not other.folded and other.stack > 0
        ]
        max_matchable_to = max(matchable) if matchable else None
        # Subir exige a QUIÉN subirle (Hugo 2026-12-03, mano #297,
        # mesa 6): si todos los rivales que quedan están ALL-IN
        # (sin fichas) o foldeados, no hay nadie que pueda igualar
        # una subida — no hay apuesta posible. Antes ``can_raise``
        # solo miraba el stack del héroe y el tope pot-limit, así
        # que con el rival all-in decía que sí se podía subir y el
        # consejo mandaba RAISE 436 (el bote) en el turn/river,
        # que la app no puede ejecutar (solo botón call). Con
        # ``max_matchable_to is None`` no se puede subir: la única
        # jugada legal es igualar (si hay algo que igualar) o
        # pasar. El recorte del consejo (``clip_raise_to_legal``)
        # ya cae a CALL/CHECK cuando ``can_raise`` es falso y el
        # tope es None — aquí es donde se le dice la verdad.
        can_raise = (
            not st.folded
            and st.stack > call_amount
            and max_raise_to > self.current_bet
            and max_matchable_to is not None
        )
        # ``effective_max_raise_to``: tope práctico de subida contra
        # este campo. Si nadie puede ni igualar completa la apuesta
        # vigente, vale la apuesta vigente (subir no gana nada).
        if max_matchable_to is None:
            effective_max_raise_to = None
        elif max_matchable_to <= self.current_bet:
            effective_max_raise_to = _money(self.current_bet)
        else:
            effective_max_raise_to = _money(
                min(max_raise_to, max_matchable_to)
            )
        return {
            "to_call": to_call,
            "call_amount": call_amount,
            "pot_after_call": pot_after_call,
            "min_raise_to": min_raise_to if can_raise else None,
            "max_raise_to": max_raise_to if can_raise else None,
            "all_in_to": all_in_to,
            "can_raise": bool(can_raise),
            "can_call": bool(not st.folded and (to_call == 0 or st.stack > 0)),
            "max_matchable_to": max_matchable_to,
            "effective_max_raise_to": effective_max_raise_to,
        }

    # ------------------------------------------------------------------
    # acciones discretas (ÚNICA vía de cambio del estado de mano)
    # ------------------------------------------------------------------
    def fold(self, seat: int) -> dict:
        self._require_active()
        st = self._seat(seat)
        if st.folded:
            raise TableSessionError(f"El asiento {seat} ya se había foldeado.")
        st.folded = True
        st.last_action = "Retirarse"
        self._record(seat, "fold", "fold", 0.0)
        self._advance_turn(seat)
        return {"action": "fold", "seat": seat, "amount": 0.0}

    def stand_up(self, seat: int) -> dict:
        """Un asiento se levanta en media mano: su mano muere y sale
        de la rotación DE INMEDIATO, sin esperar su turno.

        Vivo 2026-12-03, mano #554: un jugador se levantó durante
        la mano y el cerebro siguió esperando su turno — el turno
        del héroe no llegó nunca y el consejo murió. La diferencia
        con :meth:`fold` es el turno: foldear avanza el turno
        desde el asiento que foldea (porque ES su turno); aquí el
        asiento puede NO ser el que está en turno, y mover el
        turno entonces sería regalarle la acción a otro. Por eso
        el turno solo avanza si el que se levanta ERA el asiento
        en turno (entonces pasa al siguiente vivo, como un fold);
        si no, el turno queda donde estaba. Las fichas que ya
        puso en el bote se quedan (su ``street_bet`` sigue
        contando en ``pot_total``); su stack restante se va con
        él y no se toca. El botón no se mueve: en la calle
        siguiente el primer actor se calcula tras el botón
        saltando foldeados, como siempre.
        """
        self._require_active()
        st = self._seat(seat)
        if st.folded:
            raise TableSessionError(
                f"El asiento {seat} ya se había retirado en esta mano.")
        st.folded = True
        st.last_action = "Se levantó"
        self._record(seat, "fold", "stand_up", 0.0)
        if self.turn_seat == seat:
            self.set_turn(self._next_actor(seat))
        return {"action": "stand_up", "seat": seat,
                "turn_seat": self.turn_seat}

    def call(self, seat: int) -> dict:
        """Iguala: cobra el monto exacto por igualar (o all-in)."""
        self._require_active()
        st = self._seat(seat)
        if st.folded:
            raise TableSessionError(f"El asiento {seat} está foldeado: no puede igualar.")
        limits = self.legal_limits(seat)
        to_call = limits["to_call"]
        if to_call > 0 and st.stack <= 0:
            raise TableSessionError(
                f"El asiento {seat} no tiene fichas: no puede igualar "
                f"{to_call:.2f}; re-carga su stack o fóldealo."
            )
        amount = limits["call_amount"]
        st.stack = _money(st.stack - amount)
        st.street_bet = _money(st.street_bet + amount)
        st.hand_bet = _money(st.hand_bet + amount)
        st.last_action = "Igualó" if to_call > 0 else "Pasar"
        kind = "call" if to_call > 0 else "check"
        self._record(seat, kind, kind, amount)
        self._advance_turn(seat)
        return {
            "action": "call" if to_call > 0 else "check",
            "seat": seat,
            "amount": amount,
            "all_in": st.stack == 0,
        }

    def raise_to(self, seat: int, total: float,
                 *, force: bool = False) -> dict:
        """Sube la aportación de la calle del asiento a ``total``.

        Valida mínimo y máximo pot-limit; el all-in corto (stack que
        no alcanza el mínimo pero supera la apuesta vigente) se
        permite y se declara, sin reabrir el tamaño de subida.

        ``force`` (resincronización, vivo 2026-12-03, mesa 6 mano
        #101): la subida llegó por el tráfico vivo — el juego ya la
        validó — pero el bote del cerebro está desfasado (se perdió
        una acción anterior) y el tope pot-limit calculado sale por
        debajo del total real. Con ``force`` se salta SOLO el tope
        máximo pot-limit; el resto (no foldeado, total mayor que la
        apuesta vigente, mínimo de subida, stack suficiente) se
        valida igual. Solo lo usa la resincronización del enchufe
        cuando una acción se rechaza por desync; nunca el camino
        normal.
        """
        self._require_active()
        st = self._seat(seat)
        if st.folded:
            raise TableSessionError(f"El asiento {seat} está foldeado: no puede subir.")
        if isinstance(total, bool) or not isinstance(total, (int, float)):
            raise TableSessionError(f"Monto de subida inválido: {total!r}")
        total = _money(total)
        limits = self.legal_limits(seat)
        if self.current_bet == 0 and self.pot_total == 0:
            raise TableSessionError(
                "Todavía no hay bote: primero se ponen las ciegas con "
                "«Poner ciega» (en pot-limit, la apertura y el máximo "
                "se miden sobre el bote)."
            )
        if not limits["can_raise"]:
            if limits["max_matchable_to"] is None:
                # La causa no es el stack del que sube (mano
                # 1514, 2026-12-24: el BB tenía 257 y el
                # mensaje viejo lo culpaba a él): es que
                # ningún rival vivo puede igualar — todos
                # figuran all-in o foldeados en la sesión.
                raise TableSessionError(
                    f"El asiento {seat} no puede subir: ningún rival vivo "
                    f"puede igualar — todos figuran all-in o foldeados "
                    f"en la sesión (apuesta vigente "
                    f"{self.current_bet:.2f}); solo puede igualar o foldear."
                )
            raise TableSessionError(
                f"El asiento {seat} no puede subir: su stack no supera la "
                f"apuesta vigente ({self.current_bet:.2f}); solo puede igualar o foldear."
            )
        max_raise_to = float(limits["max_raise_to"])
        min_raise_to = float(limits["min_raise_to"])
        all_in_to = float(limits["all_in_to"])
        if total > max_raise_to and not force:
            raise TableSessionError(
                f"Subida a {total:.2f} ilegal: el máximo "
                f"({self.bet_limit.lower().replace('_', '-')}) en este "
                f"spot es {max_raise_to:.2f} (bote {self.pot_total:.2f}, por "
                f"igualar {limits['to_call']:.2f}, stack {st.stack:.2f})."
            )
        if total <= self.current_bet:
            raise TableSessionError(
                f"Subir a {total:.2f} no supera la apuesta vigente "
                f"({self.current_bet:.2f}): eso sería igualar, usa IGUALAR."
            )
        short_all_in = total == all_in_to and total < min_raise_to
        if total < min_raise_to and not short_all_in:
            if self.current_bet > 0:
                raise TableSessionError(
                    f"Subida a {total:.2f} ilegal: el mínimo para subir sobre "
                    f"la apuesta de {self.current_bet:.2f} es {min_raise_to:.2f} "
                    f"(la última subida fue de "
                    f"{(self.last_raise_size or self.big_blind):.2f}; el mínimo es "
                    f"ese tamaño, no menos)."
                )
            raise TableSessionError(
                f"Abrir en {total:.2f} es ilegal: el mínimo para abrir es "
                f"una ciega grande ({min_raise_to:.2f}); «el mínimo no existe "
                f"como tal, nomás es una ciega»."
            )
        added = _money(total - st.street_bet)
        previous_bet = self.current_bet
        st.stack = _money(st.stack - added)
        st.street_bet = total
        st.hand_bet = _money(st.hand_bet + added)
        st.last_action = "Apostar" if previous_bet == 0 else "Subió"
        self.current_bet = total
        increment = _money(total - previous_bet)
        if previous_bet == 0:
            self.last_raise_size = increment
        elif increment >= (self.last_raise_size or self.big_blind):
            self.last_raise_size = increment
        # All-in corto: last_raise_size NO se actualiza (no reabre).
        # Memoria de subidas: raise_to SIEMPRE eleva la apuesta
        # vigente (validado arriba), así que cuenta como subida.
        self.raises_street += 1
        self.raises_hand += 1
        self._raises_after_action[seat] = self.raises_street
        self._record(seat, "raise", "raise", added, raise_to=total)
        self._advance_turn(seat)
        return {
            "action": "raise",
            "seat": seat,
            "amount": added,
            "raise_to": total,
            "short_all_in": bool(short_all_in),
            "all_in": st.stack == 0,
        }

    def post(self, seat: int, amount: float,
             *, advance_turn: bool = True) -> dict:
        """Aporta fichas sin que sea una subida declarada (ciegas).

        Reduce el stack y suma a la aportación de la calle; si la
        aportación supera la apuesta vigente, se convierte en la
        apuesta vigente (la ciega grande ES la apuesta a igualar).

        ``advance_turn=False`` es el posteo fuera de turno
        (FORCE_BB, 2026-12-03, mesa 7 mano #30): el jugador que se
        acaba de sentar postea la ciega para que lo repartan, y el
        posteo se acepta y suma al pozo SIN mover el turno — el
        turno solo avanza con fold/check/call/bet/raise y con los
        posteos de SB/BB en orden.
        """
        self._require_active()
        st = self._seat(seat)
        if st.folded:
            raise TableSessionError(f"El asiento {seat} está foldeado: no puede aportar.")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise TableSessionError(f"Monto a aportar inválido: {amount!r}")
        amount = _money(amount)
        if amount <= 0:
            raise TableSessionError(f"El monto a aportar debe ser positivo: {amount}")
        if amount > st.stack:
            raise TableSessionError(
                f"El asiento {seat} no tiene {amount:.2f}: su stack es {st.stack:.2f}."
            )
        st.stack = _money(st.stack - amount)
        st.street_bet = _money(st.street_bet + amount)
        st.hand_bet = _money(st.hand_bet + amount)
        st.last_action = "Ciega"
        if st.street_bet > self.current_bet:
            self.current_bet = st.street_bet
            if self.last_raise_size is None:
                # Las ciegas fijan la referencia: la «última subida»
                # para el mínimo es la ciega grande.
                self.last_raise_size = self.big_blind
        # Las ciegas posteadas NO cuentan como subidas (como en el
        # arnés de banco): se registran como "post".
        self._record(seat, "post", "post", amount)
        if advance_turn:
            self._advance_turn(seat)
        return {"action": "post", "seat": seat, "amount": amount, "all_in": st.stack == 0}

    def next_street(self) -> dict:
        self._require_active()
        if self.street_index >= len(STREET_NAMES) - 1:
            raise TableSessionError(
                "Ya están en el river: no hay calle siguiente; otorga el "
                "bote o inicia una nueva mano."
            )
        swept = _money(sum(s.street_bet for s in self._seats.values()))
        self.pot_carried = _money(self.pot_carried + swept)
        for st in self._seats.values():
            st.street_bet = 0.0
            st.last_action = None  # las etiquetas viven una calle
            st.last_kind = None  # la memoria de calle también
        self.current_bet = 0.0
        self.last_raise_size = None
        self.street_index += 1
        # Memoria de calle nueva: contadores y actuados se reinician;
        # hand_bet (inversión de la MANO) NO se toca.
        self.raises_street = 0
        self._raises_after_action = {}
        self._acted_street = set()
        self._street_first_actor = None
        self.action_log.append(
            {
                "seq": len(self.action_log),
                "hand": self.hand_number,
                "street": STREET_NAMES[self.street_index],
                "seat": None,
                "kind": "street",
                "action": "next_street",
                "amount": swept,
                "raise_to": None,
            }
        )
        # Postflop actúa primero el primer asiento vivo tras el botón.
        self._set_turn_after(self.button)
        return {"action": "next_street", "street": STREET_NAMES[self.street_index], "swept": swept}

    def award_pot(self, winners: Sequence[int]) -> dict:
        """Otorga el bote a los ganadores y cierra la mano.

        Reparto en partes iguales sobre centavos enteros; el resto
        (menos de un centavo por ganador) se da de un centavo en uno
        a los primeros ganadores de la lista y se declara en
        ``remainder_to``. Los stacks resultantes PERSISTEN para la
        mano siguiente.
        """
        self._require_active()
        if not winners:
            raise TableSessionError("Otorgar el bote requiere al menos un ganador.")
        winner_seats: list[_Seat] = []
        for seat in winners:
            st = self._seat(int(seat))
            if st.folded:
                raise TableSessionError(
                    f"El asiento {seat} está foldeado: no puede ganar el bote."
                )
            if st.seat not in [w.seat for w in winner_seats]:
                winner_seats.append(st)
        total = self.pot_total
        if total <= 0:
            raise TableSessionError("No hay bote que otorgar: el bote es 0.")
        total_cents = int(round(total * 100))
        n = len(winner_seats)
        base_cents = total_cents // n
        remainder_cents = total_cents - base_cents * n
        awards: dict[int, float] = {}
        remainder_to: list[int] = []
        for i, st in enumerate(winner_seats):
            cents = base_cents + (1 if i < remainder_cents else 0)
            if i < remainder_cents:
                remainder_to.append(st.seat)
            amount = cents / 100.0
            st.stack = _money(st.stack + amount)
            awards[st.seat] = amount
        self._clear_hand_state()
        self.hand_active = False
        self.set_turn(None)
        return {
            "action": "award_pot",
            "total": total,
            "awards": awards,
            "remainder_cents": remainder_cents,
            "remainder_to": remainder_to,
        }

    def _clear_hand_state(self) -> None:
        self.pot_carried = 0.0
        self.current_bet = 0.0
        self.last_raise_size = None
        self.street_index = 0
        self.boards = [[] for _ in range(self.num_boards)]
        self._dealt = None
        # Memoria de CALLE fuera; la de MANO (action_log, raises_hand,
        # hand_bet) sobrevive al reparto del bote y la limpia
        # new_hand() al repartir la siguiente.
        self.raises_street = 0
        self._raises_after_action = {}
        self._acted_street = set()
        self._street_first_actor = None
        for st in self._seats.values():
            st.street_bet = 0.0
            st.folded = False
            st.last_action = None
            st.last_kind = None

    def new_hand(self) -> dict:
        """Mano siguiente: stacks como quedaron; botón rota."""
        return self.begin_hand()

    def begin_hand(self, button: Optional[int] = None,
                   boards=None, dealt=None) -> dict:
        """Mano siguiente con botón EXPLÍCITO (o rotación si es None).

        Es la misma operación que :meth:`new_hand` — stacks como
        quedaron, memoria de mano limpia, la mano queda activa — pero
        el botón lo declara quien llama en vez de rotar. Lo usa el
        enchufe de datos (``app_local/feed_core.py``): el alimentador
        externo declara en qué asiento está el botón de la mano que
        empieza, y la sesión debe sentarse exactamente ahí. Con
        ``button=None`` el comportamiento es idéntico al de siempre.

        ``boards`` (integración doble board, §12): la lista de
        boards INICIAL de la variante — exactamente ``num_boards``
        listas, por separado y en orden (vacías al abrir una mano
        nueva; si traen cartas, la calle se deriva de su longitud
        común). Se valida ANTES de tocar el estado: una lista que
        no cuadra con la variante no abre la mano.

        ``dealt`` (2026-12-03, mesa 6 mano 22): los asientos del
        contrato repartidos en ESTA mano (DealerInfoRSP.start_info,
        is_in_game=true). Solo ellos reciben turno; sin la lista,
        todos los ocupados (comportamiento de siempre).
        """
        cleaned_boards = None
        if boards is not None:
            cleaned_boards = self._clean_boards(
                boards, context="boards iniciales de la mano")
        if self.pot_total > 0:
            raise TableSessionError(
                f"Queda un bote de {self.pot_total:.2f} sin otorgar: "
                "otórgalo antes de iniciar otra mano (las fichas se conservan)."
            )
        self._clear_hand_state()
        # Repartidos de ESTA mano: solo ellos reciben turno. Sin
        # lista, todos los ocupados (comportamiento de siempre).
        if dealt is not None:
            self._dealt = {int(s) for s in dealt}
        else:
            self._dealt = None
        # Memoria de MANO nueva: la secuencia y la inversión de la
        # mano anterior se archivan fuera (la historia vive en el
        # registro de la sesión solo mientras la mano está en curso
        # o recién otorgada).
        self.action_log = []
        self.raises_hand = 0
        for st in self._seats.values():
            st.hand_bet = 0.0
        occupied = sorted(self._seats)
        if button is not None:
            if isinstance(button, bool) or not isinstance(button, int) \
                    or not 1 <= button <= self.num_seats:
                raise TableSessionError(
                    f"Botón inválido: {button!r} (debe ser un asiento "
                    f"de la mesa, 1..{self.num_seats})."
                )
            # Botón muerto (Hugo, 2026-12-03): el botón se queda en
            # el asiento vacío (el del botón se salió); no se mueve.
            # _set_turn_after lo salta: el turno va al siguiente
            # ocupado (la ciega chica, obligada).
            self.button = button
        elif occupied:
            if self.button is None or self.button not in self._seats:
                self.button = occupied[0]
            else:
                after = [s for s in occupied if s > self.button]
                self.button = after[0] if after else occupied[0]
        self.hand_number += 1
        self.hand_active = True
        if cleaned_boards is not None:
            self.boards = cleaned_boards
            self.street_index = self._street_index_for_length(
                len(cleaned_boards[0]))
        # Heads-up (Hugo, 2026-12-04, mesa 21): con solo DOS
        # jugadores, el botón ES la ciega chica y habla PRIMERO
        # preflop (regla TDA/WSOP: el botón pone la chica, actúa
        # primero antes del flop y último en las calles
        # siguientes). El turno general «primer asiento tras el
        # botón» le daría el turno a la ciega grande, justo al
        # revés: el grande recibía consejo cuando no le tocaba y
        # el botón no lo recibía cuando sí. Con más de dos
        # jugadores, el turno tras el botón es el de siempre.
        _vivos = [s for s, st in self._seats.items()
                  if not st.folded and st.stack > 0
                  and (self._dealt is None or s in self._dealt)]
        if len(_vivos) == 2 and self.button in _vivos:
            self.set_turn(self.button)
        else:
            self._set_turn_after(self.button)
        return {"action": "new_hand", "hand_number": self.hand_number,
                "button": self.button,
                "boards": [list(b) for b in self.boards]}

    def hand_start(self, button: Optional[int] = None,
                   boards=None) -> dict:
        """Alias con el nombre del contrato del enchufe: abrir una
        mano declarando el botón y la lista de boards de la
        variante (ver :meth:`begin_hand`)."""
        return self.begin_hand(button=button, boards=boards)

    def restore_hand_state(self, *, hand_number: int, button: Optional[int],
                           street_index: int, pot_carried: float,
                           current_bet: float,
                           last_raise_size: Optional[float],
                           turn_seat: Optional[int],
                           seats_state: dict,
                           boards=None, board=None) -> dict:
        """Reconstruye el estado de mano desde una FOTO declarada.

        Adición para el enchufe de datos (``docs/enchufe.md``): cuando
        el alimentador externo se resincroniza con un ``snapshot`` a
        mitad de mano, la sesión debe quedar EXACTAMENTE como la foto
        dice — stacks vivos, aportaciones de la calle, foldeados,
        bote de calles anteriores, apuesta vigente, calle y turno —,
        sin reproducir las acciones una a una. ``seats_state`` mapea
        asiento → {stack, street_bet, hand_bet, folded} y debe cubrir
        todos los asientos ocupados. La memoria fina de la mano
        (secuencia de acciones, contadores de subidas) arranca vacía:
        la foto no la trae y no se inventa; la inversión por asiento
        (``hand_bet``) sí viaja en la foto y se restaura.

        No cambia la semántica de ninguna operación existente: es una
        vía de CARGA, como el constructor, no una acción de juego.
        Todo se valida ANTES de tocar el estado: una foto inválida
        deja la sesión como estaba.

        ``boards`` (integración doble board, §12): la foto puede
        traer los boards COMPLETOS de la mano — una lista por board,
        por separado y en orden — y su longitud común debe cuadrar
        con ``street_index``. ``board`` (lista plana) es el alias
        histórico de board sencillo. Sin ninguno de los dos, los
        boards quedan vacíos (la foto antigua no los traía).
        """
        if isinstance(hand_number, bool) or not isinstance(hand_number, int) \
                or hand_number < 1:
            raise TableSessionError(f"Número de mano inválido: {hand_number!r}")
        if isinstance(street_index, bool) or not isinstance(street_index, int) \
                or not 0 <= street_index < len(STREET_NAMES):
            raise TableSessionError(f"Calle inválida: {street_index!r}")
        if button is not None and (
                isinstance(button, bool) or not isinstance(button, int)
                or not 1 <= button <= self.num_seats):
            raise TableSessionError(
                f"Botón en asiento inválido: {button!r}")
        if turn_seat is not None and turn_seat not in self._seats:
            raise TableSessionError(f"Turno en asiento no ocupado: {turn_seat!r}")
        for label, value in (("bote de calles anteriores", pot_carried),
                             ("apuesta vigente", current_bet)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or float(value) < 0:
                raise TableSessionError(f"{label} inválido: {value!r}")
        if last_raise_size is not None and (
            isinstance(last_raise_size, bool)
            or not isinstance(last_raise_size, (int, float))
            or float(last_raise_size) <= 0
        ):
            raise TableSessionError(
                f"Tamaño de última subida inválido: {last_raise_size!r}")
        if not isinstance(seats_state, dict) or set(seats_state) != set(self._seats):
            raise TableSessionError(
                "La foto debe declarar el estado de TODOS los asientos "
                f"ocupados ({sorted(self._seats)}); llegaron "
                f"{sorted(seats_state) if isinstance(seats_state, dict) else seats_state!r}."
            )
        cleaned: dict[int, dict] = {}
        for seat, data in seats_state.items():
            if not isinstance(data, dict):
                raise TableSessionError(f"Estado del asiento {seat} inválido: {data!r}")
            row: dict = {}
            for field in ("stack", "street_bet", "hand_bet"):
                value = data.get(field)
                if isinstance(value, bool) or not isinstance(value, (int, float)) \
                        or float(value) < 0:
                    raise TableSessionError(
                        f"«{field}» del asiento {seat} inválido: {value!r}")
                row[field] = _money(value)
            row["folded"] = bool(data.get("folded", False))
            cleaned[int(seat)] = row
        # Boards de la foto (doble board, §12): se validan con el
        # resto, ANTES de tocar el estado.
        cleaned_boards: list[list[str]] = [[] for _ in range(self.num_boards)]
        if boards is not None:
            cleaned_boards = self._clean_boards(
                boards, context="boards de la foto")
        elif board is not None:
            if self.num_boards != 1:
                raise TableSessionError(
                    "La foto de una mesa de doble board debe traer "
                    "«boards» (una lista por board), no un board plano."
                )
            cleaned_boards = self._clean_boards(
                [board], context="board de la foto")
        expected_len = (0, 3, 4, 5)[street_index]
        if len(cleaned_boards[0]) != expected_len:
            raise TableSessionError(
                f"En {STREET_NAMES[street_index]} cada board lleva "
                f"{expected_len} cartas; la foto trae "
                f"{len(cleaned_boards[0])} por board."
            )
        # Todo validado: ahora sí se carga la foto.
        for seat, row in cleaned.items():
            st = self._seats[seat]
            st.stack = row["stack"]
            st.street_bet = row["street_bet"]
            st.hand_bet = row["hand_bet"]
            st.folded = row["folded"]
            st.last_action = None
            st.last_kind = None
        self.pot_carried = _money(pot_carried)
        self.current_bet = _money(current_bet)
        self.last_raise_size = (
            _money(last_raise_size) if last_raise_size is not None else None
        )
        self.street_index = street_index
        self.boards = cleaned_boards
        self.button = button
        self.hand_number = hand_number
        self.hand_active = True
        self.set_turn(turn_seat)
        self.action_log = []
        self.raises_street = 0
        self.raises_hand = 0
        self._raises_after_action = {}
        # Aproximación declarada: tras una foto, «ya actuó en la calle»
        # se infiere de haber aportado o estar foldeado (lo único que
        # la foto permite saber); still_to_act se calcula con eso.
        self._acted_street = {
            seat for seat, row in cleaned.items()
            if row["street_bet"] > 0 or row["folded"]
        }
        self._street_first_actor = None
        return {"action": "restore_hand_state", "hand_number": hand_number,
                "street": STREET_NAMES[street_index],
                "boards": [list(b) for b in self.boards]}

    def set_stack(self, seat: int, value: float) -> dict:
        """Re-carga (o corrige) el stack VIVO de un asiento ocupado."""
        st = self._seat(seat)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TableSessionError(f"Stack inválido: {value!r}")
        value = _money(value)
        if value < 0:
            raise TableSessionError(f"Stack negativo: {value}")
        st.stack = value
        return {"action": "set_stack", "seat": seat, "stack": value}

    # ------------------------------------------------------------------
    # foto completa del estado de mano
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        """Foto JSON completa del estado de mano (serializable)."""
        seats: list[dict] = []
        for seat_no in range(1, self.num_seats + 1):
            st = self._seats.get(seat_no)
            if st is None:
                seats.append(
                    {
                        "seat": seat_no,
                        "kind": KIND_EMPTY,
                        "name": "",
                        "stack": None,
                        "street_bet": 0.0,
                        "hand_bet": 0.0,
                        "folded": False,
                        "last_action": None,
                        "last_kind": None,
                        "to_call": None,
                        "limits": None,
                        "is_button": False,
                        "is_turn": False,
                    }
                )
                continue
            limits = None
            to_call = None
            if self.hand_active and not st.folded:
                limits = self.legal_limits(seat_no)
                to_call = limits["to_call"]
            seats.append(
                {
                    "seat": seat_no,
                    "kind": st.kind,
                    "name": st.name,
                    "stack": st.stack,
                    "street_bet": st.street_bet,
                    "hand_bet": st.hand_bet,
                    "folded": st.folded,
                    "last_action": st.last_action,
                    "last_kind": st.last_kind,
                    "to_call": to_call,
                    "limits": limits,
                    "is_button": self.button == seat_no,
                    "is_turn": self.turn_seat == seat_no,
                }
            )
        turn_limits = None
        if self.turn_seat is not None and self.hand_active:
            turn_limits = self.legal_limits(self.turn_seat)
        return {
            "table_id": self.table_id,
            "variant": self.variant,
            "bet_limit": self.bet_limit,
            "hand_number": self.hand_number,
            "hand_active": self.hand_active,
            "street_index": self.street_index,
            "street": STREET_NAMES[self.street_index],
            "pot_carried": self.pot_carried,
            "pot_total": self.pot_total,
            "current_bet": self.current_bet,
            "last_raise_size": self.last_raise_size,
            "button": self.button,
            "big_blind": self.big_blind,
            "turn_seat": self.turn_seat,
            "turn_limits": turn_limits,
            # Boards de la mano (doble board, §12): las listas por
            # separado y en orden; «board» es el primero (compati-
            # bilidad con lectores de board sencillo) y «board2» el
            # segundo (None en board sencillo). Es el segundo board
            # que viaja en la foto compartida y en la sincronía.
            "boards": [list(b) for b in self.boards],
            "board": list(self.boards[0]) if self.boards else [],
            "board2": (list(self.boards[1]) if self.num_boards == 2
                       else None),
            "num_boards": self.num_boards,
            "double_board": self.num_boards == 2,
            "seats": seats,
            # Secuencia de acciones de la mano en curso (memoria de
            # la mano; ver docstring del módulo).
            "action_log": [dict(entry) for entry in self.action_log],
            "raises_street": self.raises_street,
            "raises_hand": self.raises_hand,
        }
