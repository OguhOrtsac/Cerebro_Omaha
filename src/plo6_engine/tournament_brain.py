"""Modo torneo PLO5: capa de torneo sobre el cerebro cash medido.

El cerebro cash (``brain.decide``) juzga fichas: una ficha ganada vale
lo mismo que una perdida. En un torneo eso es falso cerca de los
premios: perder el stack elimina, ganar el doble no duplica el premio.
Este módulo NO reescribe el cerebro: lo envuelve y le aplica una capa
de torneo pequeña, declarada pieza por pieza, donde cada pieza es o
aritmética estructural (ICM) o un umbral heredado del perfil de torneo
de Shanky (MTT-SNGplo5) con su argumento escrito — y el paquete entero
se valida en el banco de torneos contra el cerebro cash como control
(``benchmarks/run_tournament_bench.py``; resultados en
``docs/torneo_plo5.md``). Lo que el perfil hace y aquí NO se adopta
(foldeo total con stack profundo, entre otros) está rechazado con
evidencia en ese mismo documento.

Piezas de la capa, en el orden en que se aplican tras la decisión base:

1. **Puerta ICM de igualar** (estructural). Si igualar compromete una
   fracción grande del stack que le queda al héroe (>=
   ``ICM_GATE_MIN_COMMIT_FRAC``) o lo deja all-in, el precio de
   equilibrio deja de ser las pot odds en fichas y pasa a ser el de
   equilibrio en EQUITY DE PREMIO según el modelo ICM (Independent
   Chip Model) con los stacks y premios vigentes::

       q* = (E_premio(pasar) - E_premio(igualar y perder))
            / (E_premio(igualar y ganar) - E_premio(igualar y perder))

   Si la equity del simulador (la misma que usa el cerebro base) es
   menor que ``q*``, la decisión se rebaja a FOLD aunque en fichas
   igualar fuera correcto. Aproximación declarada: la igualada se
   trata como terminal (ganar = llevarse el bote actual; perder =
   perder lo igualado), con el total de fichas CONSERVADO entre las
   tres ramas — el bote ganado sale de la masa rival y lo perdido
   entra en ella, escalada en agregado porque el estado no dice qué
   rival metió qué — que es la aproximación estándar de los
   entrenadores ICM para decisiones de igualar all-in o casi. Con
   premio único, q* se reduce exactamente a las pot odds en fichas
   (verificado por prueba). Lejos de los premios el ICM converge al
   valor en fichas y ``q*`` converge a las pot odds: la puerta se
   apaga sola; en la burbuja exige la prima de supervivencia que
   corresponde, sin constantes mágicas. La puerta NO se aplica en el
   tier de desesperación (<= 4 BB): el modelo terminal ICM valora
   pasar como si el stack conservado mantuviera su valor, pero con
   <= 4 BB la siguiente órbita de ciegas cuesta 1.5 BB (~37% de ese
   stack) y ese valor se evapora — ahí manda el tier 3, no el ICM.

2. **Upgrade a subida al bote en tier de empuje** (heredado +
   estructural). Preflop, con stack total <= ``PUSH_TIER_BB`` (12 BB:
   el escalón de empuje del perfil), si la decisión base es CALL, la
   igualada ya compromete >= ``PUSH_COMMIT_FRAC`` (25%) de ese stack
   y la equity ajustada supera la puerta de continuación del propio
   cerebro base por >= ``PUSH_EQUITY_BUFFER`` (0.05), se sube al
   máximo pot-limit en vez de igualar: tras igualar un cuarto de un
   stack de <= 12 BB el SPR postflop queda en ~1.5 o menos — el resto
   va dentro en casi todo flop, así que se cobra ya el compromiso y
   la fold equity en vez de jugar un resto incómodo fuera de
   posición.

3. **Tier de desesperación** (heredado + aritmética de ciegas). Con
   stack total <= ``DESPERATION_TIER_BB`` (4 BB: el escalón del
   perfil; una vuelta de ciegas cuesta 1.5 BB = 37% de ese stack),
   esperar cuesta más que jugar manos medias:
   - Preflop enfrentando apuesta: si la base foldea pero la equity
     RELATIVA (escala de la cuota justa del propio cerebro) es >= 1.0
     — la mano es al menos promedio contra manos aleatorias, el punto
     de equilibrio aritmético — se iguala en vez de foldear.
   - Preflop sin apuesta enfrente: con esa misma equity relativa
     >= 1.0 se sube al máximo pot-limit en vez de pasar.
   - Postflop: si la base foldea pero la equity cubre el precio puro
     (pot odds sin margen), se iguala: con 4 BB no hay "ya vendrá
     otra mano" que pague el margen de seguridad.

Todo lo demás lo decide el cerebro base intacto: equity del
simulador, evaluador con su precio, memoria de subidas, grado de
nuts expuesto, ajuste por posición medido. La explicación de cada
decisión de torneo declara la capa aplicada (o su ausencia) con los
números ICM cuando la puerta se evaluó.

Interfaz para el enchufe (ver ``docs/torneo_plo5.md`` § interfaz):
cuando el descriptor de una mesa declara ``formato = "torneo"`` y
``variant = "PLO5"``, el cerebro que responde es
``decide_tournament`` con un ``TournamentContext`` construido por
``build_context_from_descriptor``. Este módulo solo define la
interfaz; no toca ``feed_core.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Mapping, Sequence

from .brain import (
    Action,
    Decision,
    DecisionState,
    Policy,
    decide as _cash_decide,
    pot_limit_limits,
)

# ---------------------------------------------------------------------------
# Constantes de la capa (cada una con su origen declarado arriba)
# ---------------------------------------------------------------------------

#: Fracción mínima del stack restante que una igualada debe comprometer
#: para que la puerta ICM sustituya al precio en fichas.
ICM_GATE_MIN_COMMIT_FRAC = 0.40

#: Stack total (BB del nivel vigente) bajo el cual un CALL preflop que
#: ya compromete una fracción grande del stack se convierte en subida.
PUSH_TIER_BB = 12.0

#: Fracción mínima del stack total que la igualada debe comprometer
#: para el upgrade de empuje (con ese compromiso el SPR resultante
#: queda en ~1.5 o menos).
PUSH_COMMIT_FRAC = 0.25

#: Colchón de equity ajustada sobre la puerta de continuación del
#: cerebro base que exige el upgrade de empuje (empujar pide una mano
#: de verdad, no una continuación marginal).
PUSH_EQUITY_BUFFER = 0.05

#: Stack total (BB) bajo el cual manda el tier de desesperación.
DESPERATION_TIER_BB = 4.0

#: Equity relativa mínima (cuota justa = 1.0) del tier de desesperación.
DESPERATION_MIN_REL_EQUITY = 1.0


# ---------------------------------------------------------------------------
# ICM (Independent Chip Model)
# ---------------------------------------------------------------------------


def icm_equities(
    stacks: Sequence[float], prizes: Sequence[float]
) -> tuple[float, ...]:
    """Equity de premio de cada jugador según ICM.

    ``stacks`` en cualquier unidad (solo importan las proporciones);
    ``prizes`` es el premio por lugar (1º, 2º, ...) en la unidad que se
    quiera obtener (aquí: buy-ins). Los lugares sin premio valen 0.
    Modelo estándar: la probabilidad de ganar cada lugar es
    proporcional al stack, recursivo sobre los jugadores restantes.

    Invariantes: la suma de equities es la suma de premios; stacks
    iguales -> equities iguales; un stack de 0 recibe el premio del
    último lugar en disputa (0 si no alcanza premio).
    """
    stacks_t = tuple(float(s) for s in stacks)
    prizes_t = tuple(float(p) for p in prizes)
    if not stacks_t:
        return ()
    if any(s < 0 for s in stacks_t):
        raise ValueError(f"ICM: stacks negativos: {stacks_t}")
    return _icm_cached(stacks_t, prizes_t)


@lru_cache(maxsize=8192)
def _icm_cached(
    stacks: tuple[float, ...], prizes: tuple[float, ...]
) -> tuple[float, ...]:
    n = len(stacks)
    if n == 1:
        return (prizes[0] if prizes else 0.0,)
    total = sum(stacks)
    if total <= 0:
        # Nadie tiene fichas: reparto igualitario de lo que queda
        # (caso límite defensivo; en juego real no ocurre).
        share = sum(prizes[:n]) / n if prizes else 0.0
        return tuple(share for _ in stacks)
    first = prizes[0] if prizes else 0.0
    rest_prizes = prizes[1:]
    equities = [0.0] * n
    for j in range(n):
        p_j_wins = stacks[j] / total
        if p_j_wins == 0.0:
            continue
        sub_stacks = stacks[:j] + stacks[j + 1 :]
        sub = _icm_cached(sub_stacks, rest_prizes)
        equities[j] += p_j_wins * first
        for i in range(n):
            if i == j:
                continue
            sub_idx = i if i < j else i - 1
            equities[i] += p_j_wins * sub[sub_idx]
    return tuple(equities)


def icm_breakeven_call(
    hero_stack_behind: float,
    opponent_stacks: Sequence[float],
    prizes: Sequence[float],
    *,
    pot: float,
    call_amount: float,
    hero_contrib: float = 0.0,
) -> float:
    """Equity de equilibrio (q*) de una igualada según ICM.

    Todo en la MISMA unidad (el llamante usa BB del nivel). Contabilidad
    con el total de fichas CONSERVADO en las tres ramas — los stacks
    rivales que recibe son sus TOTALES (detrás + lo que ya metieron en
    la mano, que forma parte del bote):

    - Pasar: el héroe se queda con ``hero_stack_behind``; su aportación
      previa (``hero_contrib``) pasa a la masa rival.
    - Igualar y perder: le queda ``hero_stack_behind - call_amount``;
      su aportación previa y su igualada pasan a la masa rival.
    - Igualar y ganar: se lleva el bote, ``hero_stack_behind + pot``
      (el bote ya incluye su aportación previa y la apuesta
      enfrentada; su igualada vuelve con el bote); la masa rival
      pierde lo que había metido en el bote (``pot - hero_contrib``).

    La masa rival se escala EN AGREGADO (el bote no se atribuye a un
    rival concreto: el estado no dice quién metió qué; aproximación
    declarada). Con premio único (winner-take-all), el ICM es la
    proporción de fichas y q* se reduce exactamente a las pot odds en
    fichas — propiedad verificada por prueba. Devuelve q* en [0, 1].
    """
    behind = float(hero_stack_behind)
    call = float(call_amount)
    contrib = float(hero_contrib)
    pot_f = float(pot)
    opp = tuple(float(s) for s in opponent_stacks)
    opp_total = sum(opp)

    def scaled(delta: float) -> tuple[float, ...]:
        if opp_total <= 0:
            return opp
        factor = max(0.0, (opp_total + delta) / opp_total)
        return tuple(s * factor for s in opp)

    e_fold = icm_equities((behind,) + scaled(contrib), prizes)[0]
    e_lose = icm_equities(
        (max(0.0, behind - call),) + scaled(contrib + call), prizes
    )[0]
    e_win = icm_equities(
        (behind + pot_f,) + scaled(-(pot_f - contrib)), prizes
    )[0]
    if e_win <= e_lose:
        return 0.0
    q = (e_fold - e_lose) / (e_win - e_lose)
    return min(1.0, max(0.0, q))


# ---------------------------------------------------------------------------
# Contexto de torneo y decisión
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TournamentContext:
    """Lo que la capa de torneo necesita saber de la mesa y el torneo.

    Los stacks van en FICHAS de la mesa y ``big_blind_chips`` es la
    ciega grande vigente en fichas: la capa convierte a BB del nivel
    (el stack en BB es el eje: las ciegas suben y el mismo stack en
    fichas vale menos BB cada nivel). ``hero_stack_chips`` es el stack
    TOTAL del héroe en este momento (detrás + lo ya invertido en la
    mano en curso). ``prizes_buyins`` es el premio por lugar en
    buy-ins (p. ej. (3.0, 1.8, 1.2) para un SNG de 6 con premios
    300/180/120 y buy-in 100).
    """

    players_remaining: int
    places_paid: int
    prizes_buyins: tuple[float, ...]
    hero_stack_chips: float
    opponent_stacks_chips: tuple[float, ...]
    big_blind_chips: float
    level: int = 1
    small_blind_chips: float | None = None

    @property
    def hero_stack_bb(self) -> float:
        return float(self.hero_stack_chips) / float(self.big_blind_chips)

    @property
    def on_bubble(self) -> bool:
        """True si el siguiente eliminado es el primero sin premio."""
        return self.players_remaining == self.places_paid + 1


@dataclass
class TournamentDecisionInfo:
    """Resumen de la capa aplicada (se incrusta en la explicación)."""

    applied: list[str] = field(default_factory=list)
    icm: dict | None = None
    tier: str = "normal"
    hero_stack_bb: float = 0.0


def _with_tournament_note(
    decision: Decision, info: TournamentDecisionInfo, extra_reason: str
) -> Decision:
    explanation = dict(decision.explanation)
    explanation["tournament"] = {
        "tier": info.tier,
        "hero_stack_bb": round(info.hero_stack_bb, 2),
        "adjustments": list(info.applied),
        "icm": info.icm,
    }
    reason = explanation.get("reason", "")
    explanation["reason"] = f"{reason} [Torneo: {extra_reason}]"
    return Decision(
        action=decision.action, amount=decision.amount, explanation=explanation
    )


def decide_tournament(
    state: DecisionState,
    tctx: TournamentContext,
    *,
    num_simulations: int = 1000,
    seed: int | None = 0,
    policy: Policy | None = None,
    profile: str | None = None,
) -> Decision:
    """Decisión con la capa de torneo sobre el cerebro cash.

    ``state`` es el mismo ``DecisionState`` del cerebro cash (montos en
    la unidad que traiga; la conversión a BB usa
    ``tctx.big_blind_chips`` cuando el estado viene en fichas, o
    ``state.big_blind`` — ver ``_bb`` — con la convención de que ambos
    describen la misma ciega: el estado del banco trae big_blind=1.0
    con montos YA en BB, y el del enchufe trae la ciega en fichas con
    montos en fichas; en ambos casos monto/estado.big_blind = BB).
    """
    base = _cash_decide(
        state,
        num_simulations=num_simulations,
        seed=seed,
        policy=policy,
        profile=profile,
    )
    ex = base.explanation
    bb = float(state.big_blind) if state.big_blind else float(tctx.big_blind_chips)

    def to_bb(x: float) -> float:
        return float(x) / bb

    hero_total_bb = tctx.hero_stack_chips / float(tctx.big_blind_chips)
    behind_bb = to_bb(state.hero_stack)
    info = TournamentDecisionInfo(hero_stack_bb=hero_total_bb)
    info.tier = (
        "desesperación"
        if hero_total_bb <= DESPERATION_TIER_BB
        else ("empuje" if hero_total_bb <= PUSH_TIER_BB else "normal")
    )

    street = ex["street"]
    equity = float(ex["equity"])
    adjusted = float(ex["adjusted_equity"])
    limits = pot_limit_limits(state)
    action = base.action
    amount = base.amount

    # -- Pieza 2: upgrade a subida al bote en tier de empuje (preflop) --
    continue_threshold = ex.get("continue_threshold")
    call_bb_now = to_bb(limits.call_amount)
    if (
        street == "preflop"
        and hero_total_bb <= PUSH_TIER_BB
        and hero_total_bb > DESPERATION_TIER_BB
        and action == Action.CALL
        and continue_threshold is not None
        and adjusted >= float(continue_threshold) + PUSH_EQUITY_BUFFER
        and call_bb_now >= PUSH_COMMIT_FRAC * hero_total_bb
        and limits.can_raise
    ):
        action = Action.RAISE
        amount = limits.max_additional
        info.applied.append(
            f"empuje: CALL comprometiendo {call_bb_now:.1f} de "
            f"{hero_total_bb:.1f} BB con equity ajustada {adjusted:.3f} "
            f"(puerta de continuación {float(continue_threshold):.3f} + "
            f"{PUSH_EQUITY_BUFFER:.2f}) -> subida al máximo pot-limit"
        )

    # -- Pieza 3: tier de desesperación ---------------------------------
    relative_equity = ex.get("relative_equity")
    if hero_total_bb <= DESPERATION_TIER_BB and action == Action.FOLD:
        if street == "preflop":
            if (
                relative_equity is not None
                and float(relative_equity) >= DESPERATION_MIN_REL_EQUITY
                and limits.call_amount > 0
            ):
                action = Action.CALL
                amount = limits.call_amount
                info.applied.append(
                    f"desesperación preflop: equity relativa "
                    f"{float(relative_equity):.2f} >= "
                    f"{DESPERATION_MIN_REL_EQUITY:.2f} (cuota justa) con "
                    f"{hero_total_bb:.1f} BB -> iguala en vez de foldear"
                )
        else:
            pot_odds = float(ex["pot_odds"])
            if equity >= pot_odds and limits.call_amount > 0:
                action = Action.CALL
                amount = limits.call_amount
                info.applied.append(
                    f"desesperación postflop: equity {equity:.3f} cubre el "
                    f"precio puro {pot_odds:.3f} con {hero_total_bb:.1f} BB "
                    f"-> iguala sin margen"
                )
    if (
        hero_total_bb <= DESPERATION_TIER_BB
        and street == "preflop"
        and action == Action.CHECK
        and relative_equity is not None
        and float(relative_equity) >= DESPERATION_MIN_REL_EQUITY
        and limits.can_raise
    ):
        action = Action.RAISE
        amount = limits.max_additional
        info.applied.append(
            f"desesperación preflop sin apuesta: equity relativa "
            f"{float(relative_equity):.2f} >= "
            f"{DESPERATION_MIN_REL_EQUITY:.2f} con {hero_total_bb:.1f} BB "
            f"-> abre al máximo pot-limit en vez de pasar"
        )

    # -- Pieza 1: puerta ICM de igualar ----------------------------------
    # Se evalúa sobre la acción resultante: si al final la decisión es
    # poner fichas igualando o subiendo, y la igualada compromete una
    # fracción grande de lo que queda detrás, el precio manda en
    # equity de premio, no en fichas.
    if (
        action in (Action.CALL, Action.RAISE)
        and state.to_call > 0
        and hero_total_bb > DESPERATION_TIER_BB  # en desesperación manda el tier 3
    ):
        call_bb = to_bb(limits.call_amount)
        commit_frac = call_bb / behind_bb if behind_bb > 0 else 1.0
        all_in_call = limits.call_amount >= float(state.hero_stack) - 1e-9
        if commit_frac >= ICM_GATE_MIN_COMMIT_FRAC or all_in_call:
            opp_bb = tuple(
                float(s) / float(tctx.big_blind_chips)
                for s in tctx.opponent_stacks_chips
            )
            q_star = icm_breakeven_call(
                behind_bb,
                opp_bb,
                tctx.prizes_buyins,
                pot=to_bb(state.pot),
                call_amount=call_bb,
                hero_contrib=max(0.0, hero_total_bb - behind_bb),
            )
            info.icm = {
                "q_star": round(q_star, 4),
                "pot_odds": round(float(ex["pot_odds"]), 4),
                "commit_frac": round(commit_frac, 3),
                "players_remaining": tctx.players_remaining,
                "bubble": tctx.on_bubble,
            }
            if equity < q_star:
                info.applied.append(
                    f"puerta ICM: equity {equity:.3f} < q* {q_star:.3f} "
                    f"(premio; pot odds en fichas "
                    f"{float(ex['pot_odds']):.3f}) comprometiendo el "
                    f"{commit_frac:.0%} del stack -> FOLD"
                )
                return _with_tournament_note(
                    Decision(Action.FOLD, 0.0, base.explanation),
                    info,
                    "; ".join(info.applied),
                )

    if info.applied:
        return _with_tournament_note(
            Decision(action, amount, base.explanation),
            info,
            "; ".join(info.applied),
        )
    explanation = dict(base.explanation)
    explanation["tournament"] = {
        "tier": info.tier,
        "hero_stack_bb": round(hero_total_bb, 2),
        "adjustments": [],
        "icm": info.icm,
    }
    return Decision(action=base.action, amount=base.amount, explanation=explanation)


# ---------------------------------------------------------------------------
# Interfaz para el enchufe (descriptor de mesa)
# ---------------------------------------------------------------------------


def build_context_from_descriptor(
    descriptor: Mapping,
    *,
    hero_stack_chips: float,
    opponent_stacks_chips: Sequence[float],
) -> TournamentContext | None:
    """Construye el contexto desde el descriptor de mesa del enchufe.

    Devuelve None si el descriptor no declara un torneo de una
    variante soportada (el llamante usa entonces el cerebro cash).
    Forma esperada del descriptor (contrato documentado en
    docs/torneo_plo5.md)::

        {"variant": "PLO5", "formato": "torneo",
         "tournament": {"level": 3, "small_blind": 25, "big_blind": 50,
                        "players_remaining": 5, "places_paid": 3,
                        "prizes_buyins": [3.0, 1.8, 1.2]}}

    Variantes: PLO5 y PLO6 de board sencillo. La capa (puerta ICM,
    empuje, desesperación) es matemática sobre la equity del cerebro
    cash y no depende del tamaño de la mano; el cerebro cash decide
    en modo 6 cartas cuando el estado trae 6. DECLARADO: las
    constantes de la capa se heredaron y midieron en PLO5; en PLO6
    la capa se aplica igual, SIN medición propia todavía
    (docs/plo6_sencillo.md).
    """
    if not isinstance(descriptor, Mapping):
        return None
    if str(descriptor.get("formato", "")).strip().lower() != "torneo":
        return None
    if str(descriptor.get("variant", "")).strip().upper() not in ("PLO5", "PLO6"):
        return None
    t = descriptor.get("tournament")
    if not isinstance(t, Mapping):
        return None
    try:
        big_blind = float(t["big_blind"])
        players_remaining = int(t["players_remaining"])
        places_paid = int(t["places_paid"])
        prizes = tuple(float(p) for p in t["prizes_buyins"])
    except (KeyError, TypeError, ValueError):
        return None
    if big_blind <= 0 or players_remaining < 2 or places_paid < 1 or not prizes:
        return None
    return TournamentContext(
        players_remaining=players_remaining,
        places_paid=places_paid,
        prizes_buyins=prizes,
        hero_stack_chips=float(hero_stack_chips),
        opponent_stacks_chips=tuple(float(s) for s in opponent_stacks_chips),
        big_blind_chips=big_blind,
        level=int(t.get("level", 1)),
        small_blind_chips=(
            float(t["small_blind"]) if t.get("small_blind") is not None else None
        ),
    )


def decide_for_descriptor(
    descriptor: Mapping,
    state: DecisionState,
    *,
    hero_stack_chips: float,
    opponent_stacks_chips: Sequence[float],
    num_simulations: int = 1000,
    seed: int | None = 0,
    policy: Policy | None = None,
    profile: str | None = None,
) -> Decision | None:
    """Punto de entrada para el enchufe: decide si la mesa es de torneo.

    Devuelve la ``Decision`` del modo torneo, o None si el descriptor
    no declara torneo de variante soportada (PLO5 o PLO6 de board
    sencillo; el llamante responde entonces con el cerebro cash,
    como hoy). """
    tctx = build_context_from_descriptor(
        descriptor,
        hero_stack_chips=hero_stack_chips,
        opponent_stacks_chips=opponent_stacks_chips,
    )
    if tctx is None:
        return None
    return decide_tournament(
        state,
        tctx,
        num_simulations=num_simulations,
        seed=seed,
        policy=policy,
        profile=profile,
    )
