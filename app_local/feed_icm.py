"""Capa ICM / burbuja para el consejo del enchufe (v2.10).

La matemática vive en ``plo6_engine.tournament_brain`` (la
misma capa medida del programa local: ``icm_equities``,
``icm_breakeven_call``, puerta de igualar, pisos de empuje y
desesperación). Este módulo es solo la plomería del enchufe:

- ``descriptor_torneo``: arma el descriptor que
  ``build_context_from_descriptor`` espera, desde el bloque
  ``tournament`` que el snapshot declaró y la mesa.
- ``puerta_icm_holdem``: la misma capa aplicada a una
  decisión de Hold'em. El cerebro de Hold'em no pasa por
  ``decide_tournament`` (su estado y sus límites son
  no-limit), así que las tres piezas se replican aquí con
  semántica NL — empujar es ir all-in — reutilizando las
  constantes y la cuenta ICM del módulo de torneo, sin
  copiar una sola cifra.

APROXIMACIÓN DECLARADA (la misma de la capa local): la
equity de premio se calcula con los stacks DE LA MESA como
el campo; ``players_remaining`` y ``places_paid`` del
bloque mandan en la bandera de burbuja y el contexto, no
reescalan la cuenta. Con premio único, q* se reduce
exactamente a las pot odds en fichas.
"""

from __future__ import annotations

from plo6_engine.tournament_brain import (
    DESPERATION_MIN_REL_EQUITY,
    DESPERATION_TIER_BB,
    ICM_GATE_MIN_COMMIT_FRAC,
    PUSH_COMMIT_FRAC,
    PUSH_EQUITY_BUFFER,
    PUSH_TIER_BB,
    TournamentContext,
    build_context_from_descriptor,
    icm_breakeven_call,
)


def bloque_por_defecto(jugadores_mesa: int) -> dict:
    """El contexto de torneo POR DEFECTO (decisión del
    Ingeniero, 2026-11-30): si la mesa es de torneo y el
    alimentador aún no declara el campo ni los premios, el
    modelo de torneo sigue funcional con un contexto
    ganador-se-lleva-todo sobre la mesa — premio único, con
    lo que la puerta ICM se reduce EXACTAMENTE a las pot
    odds en fichas (propiedad verificada de la capa) y los
    pisos de empuje y desesperación quedan armados con los
    stacks reales. Cuando el bloque declarado llega, lo
    reemplaza por completo.
    """
    return {"players_remaining": int(jugadores_mesa),
            "places_paid": 1,
            "prizes_buyins": [1.0]}


def descriptor_torneo(variant: str, formato: str | None,
                      bloque: dict | None, *,
                      big_blind: float,
                      small_blind: float | None = None,
                      jugadores_mesa: int | None = None) -> dict | None:
    """Descriptor para ``build_context_from_descriptor``.

    Devuelve None si la mesa no es de torneo. Sin bloque
    declarado, usa el contexto por defecto (ver
    ``bloque_por_defecto``) si se conoce el número de
    jugadores de la mesa. Las ciegas del contexto son las
    de la MESA (su nivel vigente): el bloque del
    alimentador declara el campo y los premios; si además
    trae ``big_blind`` y contradice el nivel de la mesa,
    manda la mesa (el nivel se mueve por el mecanismo de
    niveles, no por el bloque).
    """
    if str(formato or "").strip().lower() != "torneo":
        return None
    if not isinstance(bloque, dict):
        if jugadores_mesa is None or jugadores_mesa < 2:
            return None
        bloque = bloque_por_defecto(jugadores_mesa)
    torneo = dict(bloque)
    torneo["big_blind"] = float(big_blind)
    if small_blind is not None and torneo.get("small_blind") is None:
        torneo["small_blind"] = float(small_blind)
    return {"variant": variant, "formato": "torneo",
            "tournament": torneo}


def contexto(variant: str, formato: str | None,
             bloque: dict | None, *,
             big_blind: float,
             small_blind: float | None,
             hero_total: float,
             opp_totales: tuple[float, ...],
             jugadores_mesa: int | None = None) -> TournamentContext | None:
    """El TournamentContext de la mesa, o None sin capa.

    Omaha (PLO5/PLO6 sencillo) pasa por
    ``build_context_from_descriptor`` — la interfaz que la
    capa ya ofrecía al enchufe. Hold'em construye el
    contexto directo con las mismas validaciones: su
    interfaz de descriptor es solo Omaha, pero el contexto
    y la cuenta ICM son agnósticos al juego. Sin bloque
    declarado rige el contexto por defecto (ver
    ``bloque_por_defecto``).
    """
    desc = descriptor_torneo(
        variant, formato, bloque, big_blind=big_blind,
        small_blind=small_blind, jugadores_mesa=jugadores_mesa)
    if desc is None:
        return None
    if str(variant).strip().upper() == "HOLDEM":
        t = desc["tournament"]
        try:
            players_remaining = int(t["players_remaining"])
            places_paid = int(t["places_paid"])
            prizes = tuple(float(p) for p in t["prizes_buyins"])
        except (KeyError, TypeError, ValueError):
            return None
        if players_remaining < 2 or places_paid < 1 or not prizes:
            return None
        return TournamentContext(
            players_remaining=players_remaining,
            places_paid=places_paid,
            prizes_buyins=prizes,
            hero_stack_chips=float(hero_total),
            opponent_stacks_chips=tuple(
                float(s) for s in opp_totales),
            big_blind_chips=float(big_blind),
            level=int(t.get("level", 1)),
            small_blind_chips=(
                float(t["small_blind"])
                if t.get("small_blind") is not None else None),
        )
    return build_context_from_descriptor(
        desc, hero_stack_chips=float(hero_total),
        opponent_stacks_chips=tuple(float(s) for s in opp_totales))


def puerta_icm_holdem(*, action: str, amount: float, ex: dict,
                      to_call: float, call_amount: float,
                      max_additional: float, hero_behind: float,
                      hero_contrib: float, pot: float,
                      tctx: TournamentContext) -> tuple[str, float, dict]:
    """Aplica la capa de torneo a una decisión de Hold'em.

    ``action``/``amount`` son la decisión del cerebro cash
    (amount = fichas adicionales a poner). Devuelve
    (acción, monto, info) con info en la misma forma que la
    explicación «tournament» de Omaha: tier, hero_stack_bb,
    adjustments e icm (con q_star cuando la puerta se
    evaluó). Réplica NL de las tres piezas de
    ``decide_tournament``, en su mismo orden: empuje,
    desesperación, puerta ICM.
    """
    bb = float(tctx.big_blind_chips)
    hero_total_bb = float(tctx.hero_stack_chips) / bb
    behind_bb = float(hero_behind) / bb
    tier = (
        "desesperación"
        if hero_total_bb <= DESPERATION_TIER_BB
        else ("empuje" if hero_total_bb <= PUSH_TIER_BB else "normal")
    )
    info: dict = {"tier": tier,
                  "hero_stack_bb": round(hero_total_bb, 2),
                  "adjustments": [], "icm": None}
    street = ex["street"]
    equity = float(ex["equity"])
    adjusted = float(ex["adjusted_equity"])

    # -- Empuje (preflop): igualar comprometiendo mucho con
    # equity sobre la puerta -> all-in.
    continue_threshold = ex.get("continue_threshold")
    if (
        street == "preflop"
        and DESPERATION_TIER_BB < hero_total_bb <= PUSH_TIER_BB
        and action == "CALL"
        and continue_threshold is not None
        and adjusted >= float(continue_threshold) + PUSH_EQUITY_BUFFER
        and call_amount >= PUSH_COMMIT_FRAC * float(tctx.hero_stack_chips)
        and max_additional > call_amount
    ):
        action = "RAISE"
        amount = float(max_additional)
        info["adjustments"].append(
            f"empuje: CALL comprometiendo {call_amount / bb:.1f} de "
            f"{hero_total_bb:.1f} BB con equity ajustada {adjusted:.3f} "
            f"(puerta de continuación {float(continue_threshold):.3f} + "
            f"{PUSH_EQUITY_BUFFER:.2f}) -> all-in")

    # -- Desesperación: con <= 4 BB el ICM se evapora; manda
    # la cuota justa en fichas.
    relative_equity = ex.get("relative_equity")
    if hero_total_bb <= DESPERATION_TIER_BB and action == "FOLD":
        if street == "preflop":
            if (
                relative_equity is not None
                and float(relative_equity) >= DESPERATION_MIN_REL_EQUITY
                and call_amount > 0
            ):
                action = "CALL"
                amount = float(call_amount)
                info["adjustments"].append(
                    f"desesperación preflop: equity relativa "
                    f"{float(relative_equity):.2f} >= "
                    f"{DESPERATION_MIN_REL_EQUITY:.2f} (cuota justa) con "
                    f"{hero_total_bb:.1f} BB -> iguala en vez de foldear")
        else:
            pot_odds = float(ex["pot_odds"])
            if equity >= pot_odds and call_amount > 0:
                action = "CALL"
                amount = float(call_amount)
                info["adjustments"].append(
                    f"desesperación postflop: equity {equity:.3f} cubre "
                    f"el precio puro {pot_odds:.3f} con "
                    f"{hero_total_bb:.1f} BB -> iguala sin margen")
    if (
        hero_total_bb <= DESPERATION_TIER_BB
        and street == "preflop"
        and action == "CHECK"
        and relative_equity is not None
        and float(relative_equity) >= DESPERATION_MIN_REL_EQUITY
        and max_additional > 0
    ):
        action = "RAISE"
        amount = float(max_additional)
        info["adjustments"].append(
            f"desesperación preflop sin apuesta: equity relativa "
            f"{float(relative_equity):.2f} >= "
            f"{DESPERATION_MIN_REL_EQUITY:.2f} con {hero_total_bb:.1f} "
            "BB -> all-in en vez de pasar")

    # -- Puerta ICM de igualar.
    if (
        action in ("CALL", "RAISE")
        and to_call > 0
        and hero_total_bb > DESPERATION_TIER_BB
    ):
        commit_frac = (call_amount / hero_behind) if hero_behind > 0 else 1.0
        all_in_call = call_amount >= float(hero_behind) - 1e-9
        if commit_frac >= ICM_GATE_MIN_COMMIT_FRAC or all_in_call:
            opp_bb = tuple(
                float(s) / bb for s in tctx.opponent_stacks_chips)
            q_star = icm_breakeven_call(
                behind_bb,
                opp_bb,
                tctx.prizes_buyins,
                pot=float(pot) / bb,
                call_amount=float(call_amount) / bb,
                hero_contrib=float(hero_contrib) / bb,
            )
            info["icm"] = {
                "q_star": round(q_star, 4),
                "pot_odds": round(float(ex["pot_odds"]), 4),
                "commit_frac": round(commit_frac, 3),
                "players_remaining": tctx.players_remaining,
                "bubble": tctx.on_bubble,
            }
            if equity < q_star:
                info["adjustments"].append(
                    f"puerta ICM: equity {equity:.3f} < q* {q_star:.3f} "
                    f"(premio; pot odds en fichas "
                    f"{float(ex['pot_odds']):.3f}) comprometiendo el "
                    f"{commit_frac:.0%} del stack -> FOLD")
                return "FOLD", 0.0, info
    return action, amount, info
