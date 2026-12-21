"""Farol por rival muerto de Mata Ases (enseñanza del Ingeniero,
2026-11-16 01:57): la lectura manda, no la categoría de la mano.

La capa de farol anterior (``mataases_bluff``) buscó el spot en las
cartas del HÉROE — su equity, su proyecto, su rollover — y encontró
cero faroles puros en su banco: el spot real del farol en Mata Ases
no es herocéntrico, es RIVAL-céntrico. La enseñanza textual del
Ingeniero:

    «Debes ir viendo las cartas del rival y ver si ya tiene algo o
    incluso ver si ahí se ve que él no va a matar ases. Si yo tengo
    un A a la vista y tampoco me salió nada, pero él no sabe porque
    tengo una cubierta, y él se nota que no pudo matar, entonces yo
    puedo enviarle all-in y raramente podría pagarme. El Mata Ases
    es mucho bluff porque se va a muchos proyectos, pero muchas
    veces no salen.»

El spot, operacionalizado con lo OBSERVABLE (nada de cartas
ocultas ajenas, nada de resultados futuros):

- Calle tardía (ventana configurable; por defecto 3–4 cartas
  propias, cuando el rival ya muestra casi toda su mano).
- TODOS los rivales vivos están visiblemente muertos: su
  P(calificar | sus cartas mostradas), estimada con
  ``mataases_read.estimate_rival_qualify`` y las muertas cruzadas
  exactas (lo que muestra un rival es muerta exacta para los
  demás), es <= ``rival_qualify_threshold`` (defecto 0.10). El
  caso extremo es el rival ESTRUCTURALMENTE muerto: sus mostradas
  ya garantizan que ningún camino cierra (la estimación devuelve
  0.0 o el atajo exacto lo certifica al revés: si las mostradas ya
  garantizan SU calificación, el spot muere al instante).
- El héroe trae historia visible creíble: un as mostrado o un par
  mostrado — la mesa puede creer que el héroe sí mató.
- El héroe tiene su carta CUBIERTA viva: el rival no sabe si esa
  carta es la que califica al héroe. Esa incertidumbre es el farol.
- Pocos rivales vivos (defecto <= 2): el spot es de pocos rivales;
  contra la mesa entera siempre hay alguien que sí mató.
- El empuje es ALL-IN (el brazo principal, como lo describe el
  Ingeniero): la amenaza completa. Hay un modo alternativo
  declarado de tamaño grande (múltiplo del bote) por si un banco
  futuro quiere medirlo; no es el defecto.

La capa envuelve la política v2 POST-decisión, como la capa de
equipo envuelve al cerebro: toma la decisión del núcleo y solo la
sustituye si el spot completo se da y la tirada de frecuencia
determinista (semilla + huella del estado, topes por perfil como
la capa anterior) lo permite. Puede convertir CHECK, CALL o FOLD
— el spot no depende de quién apostó primero, depende de que los
rivales estén muertos y el héroe represente vida — pero jamás
sustituye una subida por valor del núcleo (eso es el frente de
tamaños, ya medido). Con el interruptor apagado (defecto), la
función devuelve la MISMA decisión sin tocar nada: identidad bit a
bit, probada por test.

La estimación de cada rival usa el presupuesto
``read_simulations`` (defecto 300, como la candidata de lectura):
el error típico a P~0.10 es ~±0.017, declarado; los casos que
disparan el spot suelen estar muy por debajo del umbral o en el
cero estructural, lejos de la zona de ruido.

Todo es cálculo local sobre datos: no se conecta a ninguna sala.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from .brain import Action, Decision
from .cards import Card, CardLike, InvalidCardError, as_cards
from .mataases_brain import (
    MataasesBrainPolicy,
    MataasesDecisionState,
    no_limit_limits,
)
from .mataases_read import estimate_rival_qualify, shown_guarantees_qualify
from .mataases_team import TeamSeatPolicy
from .semillas import semilla_desde_vista

#: Topes de frecuencia por perfil, heredados de la capa de farol
#: anterior (sus topes de farol puro): el farol es raro por diseño.
DEFAULT_FREQUENCIES: dict[str, float] = {
    "SEGURO": 0.05,
    "EQUILIBRADO": 0.12,
    "AGRESIVO": 0.25,
}


@dataclass(frozen=True)
class DeadRivalBluffConfig:
    """Configuración del farol por rival muerto (todo declarado).

    - ``dead_rival_bluff_enabled``: el interruptor. En False
      (defecto) la capa no calcula nada ni toca ninguna decisión.
    - ``rival_qualify_threshold``: techo de P(calificar) por rival
      vivo para declararlo «visiblemente muerto» (defecto 0.10).
    - ``read_simulations``: presupuesto Monte Carlo por rival al
      estimar su P(calificar) desde sus mostradas.
    - ``min_own_cards`` / ``max_own_cards``: ventana de calle del
      gatillo, en cartas propias del héroe (defecto 3–4, la calle
      tardía de la enseñanza; la sombra del banco cuenta también
      el spot con 5 cartas como diagnóstico separado).
    - ``max_live_rivals``: tope de rivales vivos (defecto 2): el
      spot es de pocos rivales.
    - ``size_mode``: ``"allin"`` (defecto, el empuje completo que
      describe el Ingeniero) o ``"pot_multiple"`` (subida a
      ``size_pot_multiple`` veces el bote tras igualar, recortada
      al stack), por si un banco quiere medir el tamaño grande.
    - ``frequencies`` / ``default_frequency``: topes de la tirada
      determinista por perfil (los de la capa anterior).
    - ``defensive_simulations``: presupuesto de la medición
      defensiva de la sombra (la P(calificar) del héroe desde SUS
      mostradas, como lo vería un rival).
    """

    dead_rival_bluff_enabled: bool = False
    rival_qualify_threshold: float = 0.10
    read_simulations: int = 300
    min_own_cards: int = 3
    max_own_cards: int = 4
    max_live_rivals: int = 2
    size_mode: str = "allin"
    size_pot_multiple: float = 1.5
    frequencies: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_FREQUENCIES)
    )
    default_frequency: float = 0.12
    defensive_simulations: int = 200

    def frequency_for(self, profile_label: str | None) -> float:
        if profile_label is None:
            return self.default_frequency
        return self.frequencies.get(
            str(profile_label).strip().upper(), self.default_frequency
        )


# ---------------------------------------------------------------------------
# Historia visible del héroe y huella de frecuencia
# ---------------------------------------------------------------------------


def hero_has_credible_story(hero_up: Sequence[CardLike]) -> bool:
    """¿Lo que el héroe MUESTRA puede representar una calificación?

    Un as a la vista (la mitad del par que califica, y la cubierta
    podría ser el otro) o un par a la vista (la cubierta podría
    completar dos pares o el trío). Sin nada de eso, el all-in no
    representa ninguna mano que el rival tema.
    """
    up = as_cards(tuple(hero_up))
    if any(c.rank == 14 for c in up):
        return True
    counts = Counter(c.rank for c in up)
    return any(n >= 2 for n in counts.values())


def _roll_hit(
    *,
    seed: int | None,
    state: MataasesDecisionState,
    rival_shown: Mapping[int, Sequence[CardLike]],
    frequency: float,
) -> bool:
    """Tirada de frecuencia determinista por (semilla, huella).

    Misma disciplina que ``mataases_bluff``: un ``random.Random``
    sembrado con la huella completa del spot (cartas propias,
    ayudas, bote, por pagar, nº de rivales y las mostradas de cada
    rival), para que la decisión sea reproducible número a número.
    """
    fingerprint = "mataases-bluff-read:{}:{}:{}:{}:{}:{}:{}".format(
        seed,
        tuple(str(c) for c in state.own_cards),
        tuple(str(c) for c in state.community),
        float(state.pot),
        float(state.to_call),
        state.num_opponents,
        tuple(
            (int(seat), tuple(str(c) for c in cards))
            for seat, cards in sorted(rival_shown.items())
        ),
    )
    return random.Random(fingerprint).random() < frequency


# ---------------------------------------------------------------------------
# Evaluación del spot (pura; la usan la capa y la sombra del banco)
# ---------------------------------------------------------------------------


def evaluate_dead_rival_spot(
    state: MataasesDecisionState,
    *,
    config: DeadRivalBluffConfig,
    rival_shown: Mapping[int, Sequence[CardLike]],
    hero_up: Sequence[CardLike],
    hero_down: CardLike | None,
    seed: int | None = 0,
) -> dict:
    """Evalúa el spot de farol por rival muerto sobre un estado.

    Devuelve el dict de información completo: si el spot es
    elegible (TODAS las puertas salvo la ventana de calle y la
    tirada de frecuencia), si cae dentro de la ventana configurada,
    la lectura por rival y la razón de la primera puerta que
    falló. No decide nada: la capa (:func:`apply_dead_rival_bluff`)
    añade ventana y frecuencia; la sombra del banco usa esta misma
    función para contar frecuencias sin apostar.

    Puertas, de la más barata a la más cara:

    1. Calle con lectura posible: con menos de 3 cartas propias
       los rivales muestran 1–2 cartas y su muerte no es
       certificable; no se estima nada (declarado).
    2. Al menos un rival vivo y no más de ``max_live_rivals``
       (con más, el spot muere por conteo, sin estimar).
    3. El héroe tiene carta cubierta (sin cubierta no hay
       incertidumbre que vender).
    4. Historia visible creíble (as o par mostrado).
    5. El empuje añade fichas sobre el igualar (si el stack no
       supera lo por pagar, el all-in sería solo un call: no hay
       amenaza que vender).
    6. Lectura por rival con muertas cruzadas exactas: si las
       mostradas de un rival ya garantizan SU calificación, el
       spot muere al instante (atajo exacto); si no, su
       P(calificar) estimada debe ser <= el umbral. Salida
       temprana en el primer rival que no esté muerto.
    """
    info: dict = {
        "eligible": False,
        "in_window": False,
        "own_cards": len(state.own_cards),
        "live_rivals": len(rival_shown),
        "reads": {},
        "pmax": None,
        "pmax_seat": None,
        "credible_story": False,
        "has_cover": hero_down is not None,
        "reason": "",
    }
    own_count = len(state.own_cards)
    info["in_window"] = config.min_own_cards <= own_count <= config.max_own_cards
    if own_count < 3:
        info["reason"] = (
            "calle temprana: los rivales muestran muy poco para "
            "certificar su muerte; no se estima"
        )
        return info
    if not rival_shown:
        info["reason"] = "sin rivales vivos con cartas mostradas"
        return info
    if len(rival_shown) > config.max_live_rivals:
        info["reason"] = (
            f"{len(rival_shown)} rivales vivos > tope "
            f"{config.max_live_rivals}: el spot es de pocos rivales"
        )
        return info
    if hero_down is None:
        info["reason"] = "sin carta cubierta: no hay incertidumbre que vender"
        return info
    info["credible_story"] = hero_has_credible_story(hero_up)
    if not info["credible_story"]:
        info["reason"] = (
            "el héroe no muestra as ni par: su all-in no representa "
            "ninguna calificación creíble"
        )
        return info
    if float(state.hero_stack) <= float(state.to_call):
        info["reason"] = (
            "el stack no supera lo por pagar: el all-in no añade "
            "amenaza sobre el igualar"
        )
        return info

    own = as_cards(tuple(state.own_cards))
    comm = as_cards(tuple(state.community))
    state_dead = as_cards(tuple(state.known_dead))
    known_pool = own + state_dead
    reads: dict[int, dict] = {}
    for seat in sorted(rival_shown):
        shown = as_cards(tuple(rival_shown[seat]))
        if not shown:
            info["reason"] = f"rival {seat} sin cartas mostradas legibles"
            info["reads"] = reads
            return info
        if shown_guarantees_qualify(shown):
            reads[int(seat)] = {
                "prob_qualify": 1.0,
                "shown_strength_index": 1.0,
                "guaranteed_qualify": True,
                "exact": True,
            }
            info["reads"] = reads
            info["pmax"] = 1.0
            info["pmax_seat"] = int(seat)
            info["reason"] = (
                f"el rival {seat} ya muestra la calificación "
                "garantizada: no está muerto"
            )
            return info
        shown_set = set(shown)
        dead_parts = [c for c in known_pool if c not in shown_set]
        for other, other_cards in rival_shown.items():
            if int(other) == int(seat):
                continue
            for c in as_cards(tuple(other_cards)):
                if c not in shown_set and c not in dead_parts:
                    dead_parts.append(c)
        result = estimate_rival_qualify(
            shown,
            community=comm,
            known_dead=tuple(dead_parts),
            simulations=config.read_simulations,
            seed=(seed or 0) * 1000 + int(seat),
        )
        reads[int(seat)] = {
            "prob_qualify": result["prob_qualify"],
            "shown_strength_index": result["shown_strength_index"],
            "guaranteed_qualify": result["guaranteed_qualify"],
            "exact": False,
        }
        if result["prob_qualify"] > config.rival_qualify_threshold:
            info["reads"] = reads
            info["pmax"] = result["prob_qualify"]
            info["pmax_seat"] = int(seat)
            info["reason"] = (
                f"el rival {seat} no está visiblemente muerto: "
                f"P(calificar) {result['prob_qualify']:.3f} > umbral "
                f"{config.rival_qualify_threshold:.2f}"
            )
            return info
    info["reads"] = reads
    if reads:
        pmax_seat = max(reads, key=lambda s: reads[s]["prob_qualify"])
        info["pmax"] = reads[pmax_seat]["prob_qualify"]
        info["pmax_seat"] = pmax_seat
    info["eligible"] = True
    info["reason"] = (
        "spot completo: todos los rivales vivos visiblemente "
        "muertos y el héroe representa calificación con su cubierta"
    )
    return info


# ---------------------------------------------------------------------------
# La capa: sustitución post-decisión
# ---------------------------------------------------------------------------


def apply_dead_rival_bluff(
    decision: Decision,
    state: MataasesDecisionState,
    *,
    config: DeadRivalBluffConfig,
    rival_shown: Mapping[int, Sequence[CardLike]],
    hero_up: Sequence[CardLike],
    hero_down: CardLike | None,
    profile_label: str | None = None,
    seed: int | None = 0,
) -> tuple[Decision, dict]:
    """Aplica (o no) el farol por rival muerto sobre una decisión.

    Devuelve ``(decisión, info)``: la MISMA decisión (el mismo
    objeto) si el interruptor está apagado, si la decisión del
    núcleo ya es una subida por valor, si el spot no se da, si cae
    fuera de la ventana de calle o si la tirada de frecuencia no
    lo permite; u otra decisión RAISE con el empuje y la
    explicación ampliada con la clave ``dead_rival_bluff``.
    """
    info: dict = {
        "enabled": bool(config.dead_rival_bluff_enabled),
        "effect": "none",
        "fired": False,
        "size_mode": config.size_mode,
        "reason": "",
    }
    if not config.dead_rival_bluff_enabled:
        info["reason"] = "farol por rival muerto apagado por configuración"
        return decision, info
    if decision.action == Action.RAISE:
        info["reason"] = (
            "el núcleo ya sube por valor: la capa no sustituye "
            "subidas por valor (frente de tamaños)"
        )
        return decision, info

    spot = evaluate_dead_rival_spot(
        state,
        config=config,
        rival_shown=rival_shown,
        hero_up=hero_up,
        hero_down=hero_down,
        seed=seed,
    )
    info["spot"] = spot
    if not spot["eligible"]:
        info["reason"] = spot["reason"]
        return decision, info
    if not spot["in_window"]:
        info["reason"] = (
            f"spot fuera de la ventana de calle configurada "
            f"({config.min_own_cards}–{config.max_own_cards} cartas "
            f"propias; hay {spot['own_cards']})"
        )
        return decision, info

    frequency = config.frequency_for(profile_label)
    roll = _roll_hit(
        seed=seed,
        state=state,
        rival_shown=rival_shown,
        frequency=frequency,
    )
    info["frequency"] = frequency
    info["roll_hit"] = roll
    if not roll:
        info["reason"] = (
            f"spot elegible pero la tirada de frecuencia "
            f"({frequency:.2f} del perfil) no lo deja pasar"
        )
        return decision, info

    stack = float(state.hero_stack)
    to_call = float(state.to_call)
    if config.size_mode == "allin":
        amount = stack
        size_detail = "all-in (la amenaza completa)"
    elif config.size_mode == "pot_multiple":
        limits = no_limit_limits(state)
        if not limits.can_raise:
            info["reason"] = "sin subida legal posible para el tamaño grande"
            return decision, info
        increment = config.size_pot_multiple * limits.pot_after_call
        increment = max(increment, limits.min_raise_increment or increment)
        amount = min(limits.call_amount + increment, stack)
        if amount <= limits.call_amount:
            info["reason"] = "el tamaño grande no supera el igualar"
            return decision, info
        size_detail = (
            f"{config.size_pot_multiple:.2f}× el bote tras igualar"
        )
    else:
        raise InvalidCardError(
            f"size_mode desconocido: {config.size_mode!r} "
            "(esperado 'allin' o 'pot_multiple')"
        )

    reads_text = ", ".join(
        f"asiento {seat}: P(calificar) {r['prob_qualify']:.3f}"
        for seat, r in sorted(spot["reads"].items())
    )
    new_explanation = dict(decision.explanation or {})
    info.update(
        {
            "effect": "bluff",
            "fired": True,
            "amount": amount,
            "base_action": (
                decision.action.value
                if hasattr(decision.action, "value")
                else str(decision.action)
            ),
            "reason": (
                f"farol por rival muerto: {reads_text}; el héroe "
                f"muestra historia creíble y su cubierta puede ser "
                f"la que califica: empuje {size_detail}"
            ),
        }
    )
    new_explanation["dead_rival_bluff"] = info
    new_explanation["all_in"] = amount >= stack
    new_explanation["reason"] = (
        f"{(decision.explanation or {}).get('reason', '')} "
        f"[Farol por rival muerto: {reads_text} — todos bajo el "
        f"umbral {config.rival_qualify_threshold:.2f}; el héroe "
        f"muestra as/par y guarda una cubierta que el rival no "
        f"conoce: empuje {size_detail}.]"
    )
    return Decision(action=Action.RAISE, amount=float(amount), explanation=new_explanation), info


def _gate_reason_key(reason: str) -> str:
    """Clave corta del embudo para la razón de la primera puerta
    que cerró el spot (diagnóstico de la sombra)."""
    r = reason or ""
    if "rivales vivos > tope" in r:
        return "demasiados_rivales"
    if "sin rivales vivos" in r:
        return "sin_rivales"
    if "sin carta cubierta" in r:
        return "sin_cubierta"
    if "no muestra as ni par" in r:
        return "sin_historia_creible"
    if "el stack no supera" in r:
        return "sin_amenaza_stack"
    if "sin cartas mostradas legibles" in r:
        return "rival_sin_mostradas"
    if "ya muestra la calificación garantizada" in r:
        return "rival_ya_calificado"
    if "no está visiblemente muerto" in r:
        return "rival_vivo"
    if "calle temprana" in r:
        return "calle_temprana"
    return "otra"


# ---------------------------------------------------------------------------
# Políticas de mesa envolventes (solo y trío) + instrumentación
# ---------------------------------------------------------------------------


class _DeadBluffTracking:
    """Instrumentación compartida de las políticas envolventes.

    Solo conteo y registro: la decisión nunca depende de estos
    números. ``begin_hand`` lo llama el corredor al abrir cada
    mano; ``hand_events`` devuelve los faroles disparados en la
    mano en curso (para que el corredor clasifique el desenlace
    con el resultado de la mesa).
    """

    bluff_config: DeadRivalBluffConfig
    shadow_mode: bool = False
    _base_seed: int = 0
    _profile_label: str | None = None

    def _init_tracking(
        self,
        bluff_config: DeadRivalBluffConfig | None,
        *,
        shadow_mode: bool = False,
    ) -> None:
        self.bluff_config = bluff_config or DeadRivalBluffConfig()
        self.shadow_mode = bool(shadow_mode)
        self.bluff_stats = {"decisions": 0, "spots_eligible": 0, "fired": 0}
        self.shadow_stats = {
            "decisions": 0,
            "decisions_by_own": {},
            "spots_by_own": {},
            "spots_by_rivals": {},
            "spots_convertible": 0,
            "would_fire": 0,
            "defensive_checked": 0,
            "defensive_exposed": 0,
            "defensive_by_own": {},
            "late_by_rivals": {},
            "gate_reasons": {},
        }
        self._hand_events: list[dict] = []
        self._last_action: str | None = None
        self.last_final_hand: dict | None = None

    # -- registro por mano -------------------------------------------------
    def begin_hand(self) -> None:
        self._hand_events = []
        self._last_action = None
        self.last_final_hand = None

    def hand_events(self) -> list[dict]:
        return list(self._hand_events)

    @property
    def last_action(self) -> str | None:
        return self._last_action

    # -- la capa sobre una decisión ya tomada ------------------------------
    def _apply_layer(self, view, state, decision, *, team_seats=frozenset()):
        store = self._rival_shows_store()
        rival_shown: Mapping[int, Sequence[CardLike]] = {}
        if store is not None:
            rival_shown = store.active_shown(
                exclude=set(team_seats) | {view.seat}
            )
        seed = semilla_desde_vista(
            self._base_seed or 0, view,
            dominio="mataases-farol-lectura")
        if self.shadow_mode:
            self._tally_shadow(view, state, decision, rival_shown, seed=seed)
            return decision
        new_decision, info = apply_dead_rival_bluff(
            decision,
            state,
            config=self.bluff_config,
            rival_shown=rival_shown,
            hero_up=tuple(view.own_up),
            hero_down=view.own_down,
            profile_label=self._profile_label,
            seed=seed,
        )
        spot = info.get("spot") or {}
        if spot.get("eligible") and spot.get("in_window"):
            self.bluff_stats["spots_eligible"] += 1
        if info.get("fired"):
            self.bluff_stats["fired"] += 1
            self._hand_events.append(
                {
                    "seat": view.seat,
                    "own_cards": len(view.own_cards),
                    "street": view.street,
                    "base_action": info.get("base_action"),
                    "amount": info.get("amount"),
                    "pot": view.pot,
                    "to_call": view.to_call,
                    "reads": {
                        seat: r["prob_qualify"]
                        for seat, r in spot.get("reads", {}).items()
                    },
                }
            )
            return new_decision
        return decision

    def _rival_shows_store(self):  # pragma: no cover - se sobrescribe
        return None

    # -- sombra: conteo del spot y de la exposición defensiva --------------
    def _tally_shadow(self, view, state, decision, rival_shown, *, seed) -> None:
        stats = self.shadow_stats
        stats["decisions"] += 1
        own_count = len(view.own_cards)
        by_own = stats["decisions_by_own"]
        by_own[own_count] = by_own.get(own_count, 0) + 1
        spot = evaluate_dead_rival_spot(
            state,
            config=self.bluff_config,
            rival_shown=rival_shown,
            hero_up=tuple(view.own_up),
            hero_down=view.own_down,
            seed=seed,
        )
        base = (
            decision.action.value
            if hasattr(decision.action, "value")
            else str(decision.action)
        )
        if own_count >= 3:
            # Embudo diagnóstico de calle tardía: cuántos rivales
            # vivos había y, si no hubo spot, la PRIMERA puerta que
            # lo cerró (la evaluación sale en la primera que falla).
            n_rivals = spot["live_rivals"]
            bucket = str(n_rivals) if n_rivals <= 3 else "4+"
            lbr = stats["late_by_rivals"]
            lbr[bucket] = lbr.get(bucket, 0) + 1
            if not spot["eligible"]:
                key = _gate_reason_key(spot["reason"])
                gr = stats["gate_reasons"]
                gr[key] = gr.get(key, 0) + 1
        if spot["eligible"]:
            sbo = stats["spots_by_own"]
            sbo[own_count] = sbo.get(own_count, 0) + 1
            n_rivals = spot["live_rivals"]
            bucket = str(n_rivals) if n_rivals <= 2 else "3+"
            sbr = stats["spots_by_rivals"]
            sbr[bucket] = sbr.get(bucket, 0) + 1
            if base in ("check", "call", "fold"):
                stats["spots_convertible"] += 1
                if spot["in_window"] and _roll_hit(
                    seed=seed,
                    state=state,
                    rival_shown=rival_shown,
                    frequency=self.bluff_config.frequency_for(self._profile_label),
                ):
                    stats["would_fire"] += 1
        self._tally_defensive(view, rival_shown, seed=seed)

    def _tally_defensive(self, view, rival_shown, *, seed) -> None:
        """Exposición defensiva (solo medición): el héroe queda
        visiblemente muerto mientras un rival muestra un as — el
        spot espejo, el tamaño de lo que nos podrían aplicar. El
        campo fuerte actual no farolea así: es el límite declarado
        del campo, no una pérdida medida."""
        if len(view.own_cards) < 3:
            return
        rival_has_ace = any(
            any(c.rank == 14 for c in cards) for cards in rival_shown.values()
        )
        if not rival_has_ace:
            return
        stats = self.shadow_stats
        stats["defensive_checked"] += 1
        result = estimate_rival_qualify(
            tuple(view.own_up),
            community=tuple(view.community),
            known_dead=tuple(view.known_dead),
            simulations=self.bluff_config.defensive_simulations,
            seed=(seed or 0) * 31 + 7,
        )
        if result["prob_qualify"] <= self.bluff_config.rival_qualify_threshold:
            stats["defensive_exposed"] += 1
            own_count = len(view.own_cards)
            dbo = stats["defensive_by_own"]
            dbo[own_count] = dbo.get(own_count, 0) + 1

    # -- mano final del héroe (para «calificado por la cubierta») ---------
    def _track_final_hand(self, view, new_card, face_down_choice: bool) -> None:
        if len(view.own_cards) != 4:
            return
        new = as_cards((new_card,))[0]
        if face_down_choice:
            up = tuple(view.own_up) + (view.own_down,)
            down = new
        else:
            up = tuple(view.own_up) + (new,)
            down = view.own_down
        self.last_final_hand = {
            "own": tuple(view.own_cards) + (new,),
            "up": up,
            "down": down,
            "community": tuple(view.community),
        }


class DeadRivalBluffBrainPolicy(_DeadBluffTracking, MataasesBrainPolicy):
    """Cerebro v2 en solitario + farol por rival muerto post-decisión.

    Réplica fiel de ``MataasesBrainPolicy.__call__`` con la capa
    insertada entre la decisión del núcleo y la traducción a la
    mesa. Con el interruptor apagado (o en modo sombra) la decisión
    que llega a la mesa es exactamente la del cerebro: la capa
    devuelve el mismo objeto y no consume RNG del cerebro (sus
    lecturas y su tirada usan semillas propias).
    """

    def __init__(
        self,
        *args,
        bluff_config: DeadRivalBluffConfig | None = None,
        rival_shows=None,
        shadow_mode: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._init_tracking(bluff_config, shadow_mode=shadow_mode)
        self._rival_shows = rival_shows
        self._base_seed = kwargs.get("seed", 0) or 0
        # ``_profile_label`` ya lo fijó ``MataasesBrainPolicy.__init__``.
        self.name = f"{self.name}_farollectura" if (
            self.bluff_config.dead_rival_bluff_enabled or shadow_mode
        ) else self.name

    def _rival_shows_store(self):
        return self._rival_shows

    def __call__(self, view):
        from .mataases_table import Decision as TableDecision

        if view.num_active_opponents == 0:
            return TableDecision("check" if view.to_call == 0 else "call")
        self.bluff_stats["decisions"] += 1
        state = self.state_from_view(view)
        decision = self.decision_from_state(
            state, seed=self._seed_for_view(view))
        decision = self._apply_layer(view, state, decision)
        self._last_action = (
            decision.action.value
            if hasattr(decision.action, "value")
            else str(decision.action)
        )
        if decision.action == Action.FOLD:
            return TableDecision("fold")
        if decision.action == Action.CHECK:
            return TableDecision("check")
        if decision.action == Action.CALL:
            return TableDecision("call")
        raise_to = view.committed_street + int(round(decision.amount))
        return TableDecision("raise", raise_to)

    def choose_face_down(self, view, new_card) -> bool:
        choice = super().choose_face_down(view, new_card)
        self._track_final_hand(view, new_card, choice)
        return choice


class DeadRivalBluffTeamSeatPolicy(_DeadBluffTracking, TeamSeatPolicy):
    """Asiento de equipo + farol por rival muerto post-decisión.

    Réplica fiel de ``TeamSeatPolicy.__call__`` (transformación de
    equipo, decisión del núcleo, candidata de lectura si estuviera
    encendida) con la capa de farol insertada antes de traducir a
    la mesa. No se edita ``mataases_team.py``: la réplica vive aquí
    y se declara. Con el interruptor apagado la decisión es la de
    la política de equipo intacta.
    """

    def __init__(
        self,
        *args,
        bluff_config: DeadRivalBluffConfig | None = None,
        shadow_mode: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._init_tracking(bluff_config, shadow_mode=shadow_mode)
        self._base_seed = kwargs.get("seed", 0) or 0
        self._profile_label = self._brain._profile_label
        if self.bluff_config.dead_rival_bluff_enabled or shadow_mode:
            self.name = f"{self.name}_farollectura"

    def _rival_shows_store(self):
        return self._rival_shows

    def __call__(self, view):
        from .mataases_table import Decision as TableDecision
        from .mataases_team import apply_read_candidate, build_team_state

        if view.num_active_opponents == 0:
            return TableDecision("check" if view.to_call == 0 else "call")
        self.bluff_stats["decisions"] += 1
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
        decision = self._apply_layer(
            view, state, decision, team_seats=set(self._config.team_seats)
        )
        self._last_action = (
            decision.action.value
            if hasattr(decision.action, "value")
            else str(decision.action)
        )
        if decision.action == Action.FOLD:
            return TableDecision("fold")
        if decision.action == Action.CHECK:
            return TableDecision("check")
        if decision.action == Action.CALL:
            return TableDecision("call")
        raise_to = view.committed_street + int(round(decision.amount))
        return TableDecision("raise", raise_to)

    def choose_face_down(self, view, new_card) -> bool:
        choice = super().choose_face_down(view, new_card)
        self._track_final_hand(view, new_card, choice)
        return choice


__all__ = [
    "DEFAULT_FREQUENCIES",
    "DeadRivalBluffBrainPolicy",
    "DeadRivalBluffConfig",
    "DeadRivalBluffTeamSeatPolicy",
    "apply_dead_rival_bluff",
    "evaluate_dead_rival_spot",
    "hero_has_credible_story",
]
