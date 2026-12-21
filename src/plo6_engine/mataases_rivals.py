"""Familia de rivales FUERTES de Mata Ases (Matahaces / Kill Aces).

Módulo LOCAL de estudio: cuatro políticas rivales completas que
deciden en la mesa de banco (``mataases_table``) con el protocolo
nativo de esa mesa — ``Policy(SeatView) -> Decision`` con
``raise_to`` = total comprometido en la calle, más
``choose_face_down(view, new_card)`` para la visibilidad de cada
carta nueva y ``wants_split(view)`` para el voto de reparto (ver
abajo). No se conecta a ninguna sala: es lógica de decisión pura.

Por qué existe: el cerebro de Mata Ases (``mataases_brain``) ganó su
banco contra la línea base deliberadamente ingenua de la mesa
(``_SimplePolicy``), y eso no prueba nada contra rivales de verdad.
Esta familia es el «contra quién jugar» serio: los cuatro perfiles
comparten el mismo núcleo de estimación — Monte Carlo de
``simulate_mataases`` con TODAS las cartas conocidas muertas (las
visibles de todos los asientos, que la mesa pasa como
``known_dead``, más las propias, incluida la oculta) — pero deciden
con lógicas estructuralmente distintas:

- ``ROCA_MA``: apretado. Puerta dura de calificación: sin camino
  probable a calificar (P(calificar) < 0.60 con cartas por venir) no
  pone ni una ficha más, aunque el precio sea barato. Sube solo con
  calificación hecha o casi hecha. Faroleo: cero, declarado.
- ``AGRESIVO_MA``: presión. Sube tamaño bote (o all-in si su stack
  es corto frente al bote) con pares de ases y proyectos premium,
  paga sin margen de seguridad, y es el único con módulo de farol:
  semi-farol con proyecto fuerte a calificar y farol de calle final
  con mano muerta SOLO si muestra dos ases (tablero que asusta).
- ``AMPLIO_MA``: pagador ancho. Persigue la calificación: si
  P(calificar) >= 0.30 paga hasta 8 puntos por encima del precio
  (odds implícitas declaradas: los botes acumulados por rollover y
  las calles futuras se lo devuelven). Casi no sube, y cuando sube
  es chico, para no echar a nadie.
- ``SELECTIVO_MA``: equilibrado de referencia. Juega la equity
  descontada por fragilidad de calificación contra el precio, con
  margen de seguridad — la misma filosofía del cerebro real
  (``mataases_brain`` EQUILIBRADO) reimplementada sobre el
  protocolo de la mesa.

Reglas estructurales que comparten los cuatro (no son parámetros):

- MANO MUERTA FINAL: con las 5 propias y las 3 ayudas a la vista,
  si la mejor mano legal no califica, no puede mejorar: ante
  apuesta se retira y gratis pasa — nunca paga ni apuesta por
  valor. (Única excepción declarada: el farol de calle final de
  AGRESIVO_MA, que no es «por valor» sino por abandono ajeno.)
- FRENO DE ESCALADA: ningún perfil re-sube en una calle donde ya
  apostó/subió, salvo con equity casi máxima (>= 0.85). Razón
  declarada: el estimador v1 mide equity contra manos AL AZAR, sin
  rangos; cuando un rival que ya vio tu apuesta decide subir, su
  mano real es mucho más fuerte que «una mano al azar», y la
  equity medida ya no describe el spot. Sin este freno, dos
  perfiles fuertes con manos calificadas se enzarzan en guerras de
  re-subidas tamaño bote hasta el all-in en casi cada mano grande
  (medido en el piloto del banco: la mesa entera se barría en
  ~30 manos). Con el freno, la segunda subida exige casi-nuts y
  el resto del spot se juega pagando o retirándose.
- La estimación recorta ``known_dead`` con la misma fórmula de
  presupuesto de mazo que la política de respaldo de la mesa: el
  simulador reparte 5 cartas nuevas por rival y en las calles
  finales las visibles ajenas pueden exceder el mazo.

El voto de reparto — ``wants_split(view) -> bool``
--------------------------------------------------
La regla de casa que el Ingeniero dictó (2026-11-15): cuando nadie
califica, a los jugadores que QUEDARON en la mano se les pregunta
si quieren repartir el bote acumulado entre ellos o abrir otra
mano con ese bote (sin recargas, y la continuación la juegan solo
los que quedaron). La mesa (``mataases_table``) ya implementa la
votación y consume exactamente este hook con su vista propia:

    wants_split(self, view: SplitVoteView) -> bool

``SplitVoteView`` trae: ``seat``, ``own_cards`` (las 5 finales),
``community`` (las 3 ayudas), ``known_dead`` (visibles ajenas),
``survivors`` (los asientos que quedaron y votan), ``pot`` (el
bote en disputa), ``equal_share`` (lo que este asiento recibiría
si se reparte), ``stack`` (sus fichas tras la mano, sin el bote),
``num_players`` y ``ante``. True = acepta repartir; False = quiere
la mano de continuación con el bote acumulado. Cada perfil vota
con su temperamento (parámetros declarados en su clase).

Parámetros: cada perfil declara los suyos en un dataclass propio
(umbrales de equity, puertas de calificación, factor de agresión,
tamaños). Las decisiones son deterministas dada la semilla del RNG
propio de cada instancia (el farol de AGRESIVO_MA lo consume).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from .cards import Card
from .mataases import best_hand_mataases, simulate_mataases
from .mataases_table import Decision, SeatView, SplitVoteView
from .semillas import mezclar_semilla, semilla_desde_vista

#: Simulaciones Monte Carlo por estimación en el banco oficial de la
#: familia (el banco del cerebro real usó 20; aquí 40 para que las
#: decisiones entre perfiles fuertes sean menos ruidosas).
DEFAULT_RIVAL_SIMULATIONS = 40


# ---------------------------------------------------------------------------
# Núcleo compartido: estimación Monte Carlo con caché
# ---------------------------------------------------------------------------


class _EquityEstimator:
    """Equity y P(calificar) del héroe con todas las conocidas muertas.

    Envuelve ``simulate_mataases`` con la caché por estado de cartas
    de la política de respaldo de la mesa: dentro de una calle las
    cartas no cambian entre decisiones del mismo asiento, así que la
    estimación se calcula una vez por (propias, ayudas, muertas,
    rivales activos) y se reutiliza con cualquier bote/apuesta.
    """

    def __init__(self, simulations: int, seed_base: int) -> None:
        self.simulations = simulations
        self._seed_base = seed_base
        self._cache: dict[tuple, dict] = {}

    def estimate(self, view: SeatView) -> dict:
        own = list(view.own_cards)
        comm = list(view.community)
        num_opps = max(1, view.num_active_opponents)
        # Presupuesto de mazo (misma fórmula que el respaldo de la
        # mesa): el simulador reparte 5 cartas nuevas por rival; si
        # las visibles exceden lo repartible, se recorta la lista.
        needed = (5 - len(own)) + num_opps * 5 + (3 - len(comm))
        budget = 52 - len(own) - len(comm) - needed
        dead = tuple(list(view.known_dead)[: max(0, budget)])
        key = (view.own_cards, view.community, dead, num_opps)
        est = self._cache.get(key)
        if est is None:
            if len(self._cache) > 50_000:  # cota blanda de memoria
                self._cache.clear()
            est = simulate_mataases(
                own,
                comm,
                num_opponents=num_opps,
                simulations=self.simulations,
                # A-186: de la clave, no de la historia/caché.
                seed=mezclar_semilla(
                    self._seed_base, key, self.simulations,
                    dominio="mataases-rival-estimacion"),
                known_dead=list(dead),
            )
            self._cache[key] = est
        return est


def _final_best(view: SeatView):
    """Mejor mano legal si ya está determinada (5 propias + ayudas)."""
    if len(view.own_cards) == 5 and len(view.community) == 3:
        return best_hand_mataases(list(view.own_cards), list(view.community))
    return None


def _pot_odds(view: SeatView) -> float:
    if view.to_call <= 0:
        return 0.0
    return view.to_call / (view.pot + view.to_call)


def _raise_target(view: SeatView, pot_fraction: float) -> int | None:
    """Total de calle para subir ``pot_fraction`` del bote tras igualar.

    Devuelve None si la subida no es legal (no supera el nivel
    actual o el stack no alcanza ni para el mínimo tras igualar).
    La mesa vuelve a sanear el objetivo; aquí basta ser legal.
    """
    if view.to_call == 0:
        target = view.committed_street + int(round(pot_fraction * view.pot))
    else:
        target = view.current_bet + int(
            round(pot_fraction * (view.pot + view.to_call))
        )
    target = max(target, view.min_raise_to)
    target = min(target, view.committed_street + view.stack)
    if target <= view.current_bet:
        return None
    if view.to_call > 0 and target <= view.committed_street + view.to_call:
        return None
    return target


def _aces_up(view: SeatView) -> int:
    return sum(1 for c in view.own_up if c.rank == 14)


class _RivalBase:
    """Esqueleto común: estimador propio, RNG propio, nombre."""

    name = "rival_base"

    #: Equity mínima para RE-subir en una calle donde ya se apostó
    #: (freno de escalada, ver docstring del módulo).
    RERAISE_MIN_EQUITY = 0.85

    def __init__(
        self,
        *,
        simulations: int = DEFAULT_RIVAL_SIMULATIONS,
        seed: int | None = 0,
    ) -> None:
        self._seed_base = (
            seed if seed is not None else random.Random().randrange(2**31)
        )
        self._estimator = _EquityEstimator(simulations, self._seed_base)
        self._raised_streets: set[tuple] = set()

    # -- utilidades internas -------------------------------------------
    def _dead_hand(self, view: SeatView) -> bool:
        best = _final_best(view)
        return best is not None and not best.qualifying

    def _made_qualifying(self, view: SeatView) -> bool:
        best = _final_best(view)
        return best is not None and best.qualifying

    # -- freno de escalada ----------------------------------------------
    def _street_key(self, view: SeatView) -> tuple:
        # Mano/asiento incluidos: unas cartas repetidas en otra
        # mano no heredan el freno de escalada (A-186).
        return (view.hand_no, view.seat, view.own_cards,
                view.community, view.street)

    def _note_raise(self, view: SeatView) -> None:
        if len(self._raised_streets) > 4096:  # cota blanda de memoria
            self._raised_streets.clear()
        self._raised_streets.add(self._street_key(view))

    def _raise_blocked(self, view: SeatView, strength: float) -> bool:
        """True si ya apostó/subió esta calle y no trae casi-nuts."""
        return (
            self._street_key(view) in self._raised_streets
            and strength < self.RERAISE_MIN_EQUITY
        )

    def _raise(self, view: SeatView, target: int) -> Decision:
        self._note_raise(view)
        return Decision("raise", target)

    # Las subclases implementan __call__, choose_face_down y wants_split.


# ---------------------------------------------------------------------------
# ROCA_MA — apretado: puerta dura de calificación
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RocaParams:
    qualify_gate: float = 0.60  # P(calificar) mínima con cartas por venir
    continue_margin: float = 0.06  # sobre pot odds, si pasa la puerta
    # AJUSTE TRAS LAS RONDAS 3 + CONFIRMACIÓN (ver
    # docs/mataases_rivales.md): con la familia ya apretada, la
    # roca quedó donadora consistente (-524 y -222 en dos familias
    # de semillas independientes; -374 combinado contra +98..+175
    # del resto). Su fuga está en la calle final: pagaba apuestas
    # con la calificación mínima (par de ases pelón) con colchón
    # 0.02 sobre una equity medida contra manos al azar, que
    # sobreestima esa mano contra rangos reales de apuesta final.
    # Se endurece SOLO la calle final, que es donde una roca debe
    # ser más roca; el resto de su identidad no se toca.
    final_continue_margin: float = 0.10  # era 0.02
    raise_qualify_gate: float = 0.90  # para subir con cartas por venir
    raise_min_equity: float = 0.50
    raise_edge: float = 0.20
    final_raise_equity: float = 0.70  # era 0.62, subir con la hecha
    open_bet_qualify_gate: float = 0.90
    open_bet_min_equity: float = 0.38  # era 0.34
    open_bet_fraction: float = 0.75
    raise_fraction: float = 1.0
    bluff_frequency: float = 0.0  # declarado: la roca no farolea


class RocaMa(_RivalBase):
    """Apretado: sigue solo con calificación hecha o proyecto fuerte.

    Su decisión característica NO es un margen más grande, es la
    PUERTA: con cartas por venir y P(calificar) < ``qualify_gate``
    se retira ante cualquier apuesta aunque el precio sea casi
    gratis — no paga por manos que probablemente no cobren nada.
    """

    name = "ROCA_MA"
    params = RocaParams()

    def __call__(self, view: SeatView) -> Decision:
        p = self.params
        if view.num_active_opponents == 0:
            return Decision("check" if view.to_call == 0 else "call")
        if self._dead_hand(view):
            return Decision("fold" if view.to_call > 0 else "check")

        est = self._estimator.estimate(view)
        equity = float(est["equity"])
        pq = float(est["prob_qualify_hero"])
        odds = _pot_odds(view)
        final = len(view.own_cards) == 5 and len(view.community) == 3

        if view.to_call == 0:
            gate = p.open_bet_qualify_gate if not final else 1.0
            if pq >= gate and equity >= p.open_bet_min_equity:
                target = _raise_target(view, p.open_bet_fraction)
                if target is not None:
                    return self._raise(view, target)
            if final and self._made_qualifying(view) and equity >= 0.60:
                target = _raise_target(view, p.raise_fraction)
                if target is not None:
                    return self._raise(view, target)
            return Decision("check")

        # Con apuesta enfrente.
        if final:
            # Calificación hecha (la muerta ya salió arriba): precio puro.
            if equity < odds + p.final_continue_margin:
                return Decision("fold")
            if equity >= p.final_raise_equity and not self._raise_blocked(
                view, equity
            ):
                target = _raise_target(view, p.raise_fraction)
                if target is not None:
                    return self._raise(view, target)
            return Decision("call")

        if pq < p.qualify_gate:
            return Decision("fold")
        if equity < odds + p.continue_margin:
            return Decision("fold")
        if (
            pq >= p.raise_qualify_gate
            and equity >= max(odds + p.raise_edge, p.raise_min_equity)
            and not self._raise_blocked(view, equity)
        ):
            target = _raise_target(view, p.raise_fraction)
            if target is not None:
                return self._raise(view, target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        """Esconde la fuerza: ases y lo que empata su oculta, abajo."""
        return new_card.rank == 14 or new_card.rank == view.own_down.rank

    def wants_split(self, view: SplitVoteView) -> bool:
        """La roca siempre acepta repartir: certeza sobre varianza."""
        return True


# ---------------------------------------------------------------------------
# AGRESIVO_MA — presión: tamaños grandes, farol acotado y declarado
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AgresivoParams:
    # AJUSTE TRAS EL ROUND-ROBIN 1 (ver docs/mataases_rivales.md):
    # la primera versión salió donadora clara del campo fuerte
    # (agregado -471/100 contra +37..+267 del resto): su presión a
    # bote completo con equity 0.42 y sus pagos sin colchón con
    # P(calificar) >= 0.35 funcionan contra la base ingenua, pero el
    # campo fuerte le paga con manos reales. Se apretaron los
    # gatillos sin tocar la identidad: sigue siendo el que paga más
    # ancho para presionar, el que más grande apuesta y el único
    # que farolea; solo exige más equity real para construir botes
    # grandes y un colchón mínimo al pagar.
    # SEGUNDO AJUSTE (ronda 2): el agregado mejoró a -211 pero el
    # perfil seguía siendo el más débil del paquete y el que más
    # sesiones perdía por limpieza (57 de 59 tandas héroe). Segundo
    # apriete, centrado en supervivencia; la identidad no cambia.
    continue_margin: float = 0.05  # era 0.00 -> 0.03 -> 0.05
    continue_qualify_gate: float = 0.45  # era 0.35
    raise_min_equity: float = 0.52  # era 0.42 -> 0.48 -> 0.52
    raise_edge: float = 0.14  # era 0.10
    raise_qualify_gate: float = 0.50
    raise_fraction: float = 0.85  # era 1.0 (bote completo tras igualar)
    open_bet_min_equity: float = 0.38  # era 0.33 -> 0.36 -> 0.38
    open_bet_qualify_gate: float = 0.55
    open_bet_fraction: float = 0.85  # era 1.0
    semibluff_frequency: float = 0.20  # era 0.35 -> 0.25 -> 0.20; proyecto premium
    semibluff_qualify_gate: float = 0.60
    semibluff_fraction: float = 0.75
    bluff_frequency: float = 0.20  # farol final con mano muerta y 2+ ases vistos
    bluff_min_aces_up: int = 2
    allin_pot_multiple: float = 1.2  # stack <= 1.2 x bote tras igualar -> all-in


class AgresivoMa(_RivalBase):
    """Presiona para echar rivales y quedarse los botes.

    Sube tamaño bote con pares de ases y proyectos premium; si su
    stack es corto frente al bote tras igualar, el tamaño se vuelve
    all-in (el recorte legal de ``_raise_target`` lo ejecuta). Es
    el único perfil con farol, y va acotado y declarado en
    ``AgresivoParams``: semi-farol con P(calificar) alta y farol de
    calle final con mano muerta SOLO mostrando dos o más ases.
    Muestra los ases (presión visible) y esconde el resto de su
    fuerza.
    """

    name = "AGRESIVO_MA"
    params = AgresivoParams()

    def __call__(self, view: SeatView) -> Decision:
        p = self.params
        if view.num_active_opponents == 0:
            return Decision("check" if view.to_call == 0 else "call")

        # Farol de calle final: mano muerta pero dos ases a la vista.
        if (
            self._dead_hand(view)
            and view.to_call == 0
            and _aces_up(view) >= p.bluff_min_aces_up
            and view.stack > view.pot
            and random.Random(semilla_desde_vista(
                self._seed_base, view,
                dominio="mataases-agresivo-farol")).random()
            < p.bluff_frequency
        ):
            target = _raise_target(view, p.raise_fraction)
            if target is not None:
                return self._raise(view, target)
        if self._dead_hand(view):
            return Decision("fold" if view.to_call > 0 else "check")

        est = self._estimator.estimate(view)
        equity = float(est["equity"])
        pq = float(est["prob_qualify_hero"])
        odds = _pot_odds(view)

        if view.to_call == 0:
            if pq >= p.open_bet_qualify_gate and equity >= p.open_bet_min_equity:
                target = _raise_target(view, p.open_bet_fraction)
                if target is not None:
                    return self._raise(view, target)
            return Decision("check")

        if pq < p.continue_qualify_gate or equity < odds + p.continue_margin:
            return Decision("fold")
        if (
            pq >= p.raise_qualify_gate
            and equity >= max(odds + p.raise_edge, p.raise_min_equity)
            and not self._raise_blocked(view, equity)
        ):
            target = _raise_target(view, p.raise_fraction)
            if target is not None:
                return self._raise(view, target)
        # Semi-farol: proyecto premium que podía pagar, a veces sube.
        if (
            pq >= p.semibluff_qualify_gate
            and not self._raise_blocked(view, equity)
            and random.Random(semilla_desde_vista(
                self._seed_base, view,
                dominio="mataases-agresivo-semifarol")).random()
            < p.semibluff_frequency
        ):
            target = _raise_target(view, p.semibluff_fraction)
            if target is not None:
                return self._raise(view, target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        """Los ases se MUESTRAN (presión); se esconde lo demás fuerte."""
        if new_card.rank == 14:
            return False
        return new_card.rank == view.own_down.rank

    def wants_split(self, view: SplitVoteView) -> bool:
        """Quiere jugarse el bote acumulado entero; solo reparte si
        su stack es tan corto (< 5 antes) que no puede pelearlo."""
        return view.stack < 5 * view.ante


# ---------------------------------------------------------------------------
# AMPLIO_MA — pagador ancho que persigue la calificación
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AmplioParams:
    chase_qualify_gate: float = 0.30  # camino vivo a calificar
    implied_allowance: float = 0.08  # paga hasta 8 pp sobre el precio
    plain_margin: float = 0.02  # sin camino: precio + esto
    final_continue_margin: float = -0.02  # al showdown es pegajoso
    raise_min_equity: float = 0.72
    raise_fraction: float = 0.50  # sube chico: no quiere echar a nadie
    open_bet_min_equity: float = 0.66
    open_bet_fraction: float = 0.50


class AmplioMa(_RivalBase):
    """Difícil de echar: persigue dos pares / trío hasta el final.

    Su rasgo no es un margen distinto, es el PRECIO que acepta por
    el camino a calificar: con P(calificar) >= ``chase_qualify_gate``
    iguala aunque la equity quede hasta ``implied_allowance`` por
    debajo de las pot odds — la apuesta declarada es que los botes
    crecidos por rollover y las calles que faltan pagan la
    diferencia. Sin camino a calificar vuelve a ser un jugador de
    precio normal. Sube rarísimo y chico.
    """

    name = "AMPLIO_MA"
    params = AmplioParams()

    def __call__(self, view: SeatView) -> Decision:
        p = self.params
        if view.num_active_opponents == 0:
            return Decision("check" if view.to_call == 0 else "call")
        if self._dead_hand(view):
            return Decision("fold" if view.to_call > 0 else "check")

        est = self._estimator.estimate(view)
        equity = float(est["equity"])
        pq = float(est["prob_qualify_hero"])
        odds = _pot_odds(view)
        final = len(view.own_cards) == 5 and len(view.community) == 3

        if view.to_call == 0:
            if equity >= p.open_bet_min_equity:
                target = _raise_target(view, p.open_bet_fraction)
                if target is not None:
                    return self._raise(view, target)
            return Decision("check")

        if final:
            # Ya calificado (lo muerto salió arriba): pegajoso.
            if equity < odds + p.final_continue_margin:
                return Decision("fold")
            if equity >= p.raise_min_equity and not self._raise_blocked(
                view, equity
            ):
                target = _raise_target(view, p.raise_fraction)
                if target is not None:
                    return self._raise(view, target)
            return Decision("call")

        if pq >= p.chase_qualify_gate:
            if equity < odds - p.implied_allowance:
                return Decision("fold")
        elif equity < odds + p.plain_margin:
            return Decision("fold")
        if equity >= p.raise_min_equity and not self._raise_blocked(view, equity):
            target = _raise_target(view, p.raise_fraction)
            if target is not None:
                return self._raise(view, target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        """No cuida su imagen: casi todo boca arriba; solo esconde
        lo que empata el rango de su oculta."""
        return new_card.rank == view.own_down.rank

    def wants_split(self, view: SplitVoteView) -> bool:
        """Prefiere que el bote siga creciendo y jugar la siguiente
        mano; solo acepta repartir si está muy corto (< 10 antes)
        y necesita las fichas seguras."""
        return view.stack < 10 * view.ante


# ---------------------------------------------------------------------------
# SELECTIVO_MA — equilibrado de referencia: equity descontada vs precio
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SelectivoParams:
    qualify_penalty_weight: float = 0.25  # descuento por fragilidad
    safety_margin: float = 0.04
    raise_edge: float = 0.15
    raise_min_equity: float = 0.55
    bet_min_equity: float = 0.60
    sizing_tiers: tuple[tuple[float, float], ...] = (
        (0.75, 1.0),
        (0.65, 0.75),
        (0.0, 0.50),
    )
    split_min_share_antes: float = 10.0  # reparte si su parte >= 10 antes


class SelectivoMa(_RivalBase):
    """Juega por equity contra el precio, con descuento de calificación.

    La variable de decisión es la equity AJUSTADA
    ``equity * (1 - w * (1 - P(calificar)))``: una mano que gana
    poco Y califica poco vale menos que su equity cruda. Es la
    filosofía del cerebro real EQUILIBRADO, reimplementada sobre el
    protocolo de la mesa — el perfil de referencia contra el que se
    leen los otros tres.
    """

    name = "SELECTIVO_MA"
    params = SelectivoParams()

    def _adjusted(self, est: dict) -> float:
        p = self.params
        return float(est["equity"]) * (
            1.0 - p.qualify_penalty_weight * (1.0 - float(est["prob_qualify_hero"]))
        )

    def _fraction(self, adjusted: float) -> float:
        for min_eq, frac in self.params.sizing_tiers:
            if adjusted >= min_eq:
                return frac
        return self.params.sizing_tiers[-1][1]

    def __call__(self, view: SeatView) -> Decision:
        p = self.params
        if view.num_active_opponents == 0:
            return Decision("check" if view.to_call == 0 else "call")
        if self._dead_hand(view):
            return Decision("fold" if view.to_call > 0 else "check")

        est = self._estimator.estimate(view)
        adjusted = self._adjusted(est)
        odds = _pot_odds(view)

        if view.to_call == 0:
            if adjusted >= p.bet_min_equity:
                target = _raise_target(view, self._fraction(adjusted))
                if target is not None:
                    return self._raise(view, target)
            return Decision("check")

        if adjusted < odds + p.safety_margin:
            return Decision("fold")
        if adjusted >= max(
            odds + p.raise_edge, p.raise_min_equity
        ) and not self._raise_blocked(view, adjusted):
            target = _raise_target(view, self._fraction(adjusted))
            if target is not None:
                return self._raise(view, target)
        return Decision("call")

    def choose_face_down(self, view: SeatView, new_card: Card) -> bool:
        """Esconde ases y lo que empata su oculta (heurística base)."""
        return new_card.rank == 14 or new_card.rank == view.own_down.rank

    def wants_split(self, view: SplitVoteView) -> bool:
        """Reparte si su parte igualitaria del bote es significativa
        (>= 10 antes); si la parte es trivial, deja que ruede."""
        return view.equal_share >= self.params.split_min_share_antes * view.ante


# ---------------------------------------------------------------------------
# Registro de la familia
# ---------------------------------------------------------------------------

#: Clases de la familia, por nombre. El banco round-robin y los
#: tests construyen instancias frescas por asiento (cada una con su
#: RNG y su caché): NO compartir una instancia entre asientos.
RIVAL_PROFILES: dict[str, type[_RivalBase]] = {
    RocaMa.name: RocaMa,
    AgresivoMa.name: AgresivoMa,
    AmplioMa.name: AmplioMa,
    SelectivoMa.name: SelectivoMa,
}


def make_rival(
    name: str,
    *,
    simulations: int = DEFAULT_RIVAL_SIMULATIONS,
    seed: int | None = 0,
) -> _RivalBase:
    """Instancia fresca de un perfil rival por nombre."""
    try:
        cls = RIVAL_PROFILES[str(name).strip().upper()]
    except KeyError:
        raise ValueError(
            f"Perfil rival desconocido: {name!r}. Válidos: "
            f"{', '.join(sorted(RIVAL_PROFILES))}"
        ) from None
    return cls(simulations=simulations, seed=seed)


__all__ = [
    "DEFAULT_RIVAL_SIMULATIONS",
    "RIVAL_PROFILES",
    "make_rival",
    "RocaMa",
    "AgresivoMa",
    "AmplioMa",
    "SelectivoMa",
    "RocaParams",
    "AgresivoParams",
    "AmplioParams",
    "SelectivoParams",
]
