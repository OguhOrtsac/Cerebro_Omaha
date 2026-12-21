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
                      tctx: TournamentContext,
                      sng_call_extra_margin: float = 0.0,
                      sng_final_call_extra_margin: float = 0.0,
                      call_final: bool = False
                      ) -> tuple[str, float, dict]:
    """Aplica la capa de torneo a una decisión de Hold'em.

    ``action``/``amount`` son la decisión del cerebro cash
    (amount = fichas adicionales a poner). Devuelve
    (acción, monto, info) con info en la misma forma que la
    explicación «tournament» de Omaha: tier, hero_stack_bb,
    adjustments e icm (con q_star cuando la puerta se
    evaluó). Réplica NL de las tres piezas de
    ``decide_tournament``, en su mismo orden: empuje,
    desesperación, puerta ICM.

    INTERACCIÓN CON EL FRENO DE HOLD'EM ANTE RESUBIDA
    (2026-12-08, Cuadrilla E; docs/freno_torneo_holdem.md):
    el freno vive DENTRO de ``decide_holdem`` (su veredicto
    viaja en ``ex["holdem_reraised_brake"]``), así que esta
    capa lo recibe ya aplicado. La interacción, spot por
    spot:

    - Preflop (cualquier tier): el freno es solo postflop,
      nunca dispara; empuje y desesperación mandan solos.
      Sin interacción.
    - Postflop, tier normal o empuje (> 4 BB): la puerta
      ICM solo convierte CALL/RAISE en FOLD, jamás resucita
      un FOLD. Un CALL topado por el freno (veredicto CAP)
      puede caer además por la puerta si la equity no cubre
      q*: los dos filtros solo QUITAN igualadas, nunca las
      añaden. Sin conflicto.
    - Postflop, tier desesperación (<= 4 BB): la ÚNICA
      pieza de la capa que resucita un FOLD (a CALL, con la
      equity cruda contra el precio puro). CONFLICTO REAL
      con un FOLD del freno, y el criterio asentado es:
      **ante resubida postflop manda el freno** — si el
      veredicto del freno es FOLD, la desesperación NO
      resucita la igualada. Motivo: la desesperación precia
      contra manos aleatorias con la equity cruda, y el
      spot de resubida trae la información de que un rival
      resubió al héroe postflop — justo donde la equity
      contra aleatorias sobreestima (la enfermedad medida
      del banco real: los CALL finales ante resubida). Y
      el caso all-in del freno (to_call >= stack) haría de
      la resurrección una igualada por la vida del torneo
      sin la mejor mano. La desesperación conserva toda su
      fuerza en los spots SIN memoria de resubida (el freno
      calla -> identidad bit a bit).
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
    # Veredicto del FRENO de Hold'em ante resubida, si el
    # cerebro lo emitió en este spot (solo postflop y solo
    # con la acción resubida de vuelta; ver la interacción
    # declarada en el docstring). Sin veredicto, esta capa
    # se comporta bit a bit como siempre.
    _brake = ex.get("holdem_reraised_brake") or {}
    brake_verdict = _brake.get("verdict") if isinstance(_brake, dict) else None
    brake_grade = _brake.get("grade") if isinstance(_brake, dict) else None
    if brake_verdict is not None:
        info["freno_resubida"] = brake_verdict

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
            if brake_verdict == "FOLD":
                # Ante resubida postflop manda el freno (ver
                # la interacción declarada en el docstring):
                # la desesperación no resucita un FOLD que el
                # freno emitió por la resubida.
                info["adjustments"].append(
                    f"desesperación postflop NO resucita: el FRENO "
                    f"de Hold'em ante resubida foldeó este spot "
                    f"(grado {brake_grade}) y ante resubida "
                    f"postflop manda el freno sobre la "
                    f"desesperación (equity cruda {equity:.3f} "
                    f"contra precio puro {pot_odds:.3f}, sin "
                    f"aplicar)")
            elif equity >= pot_odds and call_amount > 0:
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

    # -- Puerta SNG de autopsia (banco de autopsia de torneo,
    # 2026-12-14; docs/banco_autopsia_torneo_resultado.md):
    # margen extra a los CALL en burbuja o caros. Con el margen
    # en 0.0 la rama ni se evalúa: identidad bit a bit. Fuera
    # del tier de desesperación (ahí manda el precio puro, como
    # en la puerta ICM) y solo sobre CALL: solo quita igualadas.
    if (
        sng_call_extra_margin > 0.0
        and action == "CALL"
        and to_call > 0
        and hero_total_bb > DESPERATION_TIER_BB
    ):
        on_bubble = bool(tctx.on_bubble)
        expensive = float(to_call) >= 0.25 * float(pot)
        if on_bubble or expensive:
            pot_odds = float(ex["pot_odds"])
            required = pot_odds + float(sng_call_extra_margin)
            info["sng_call_gate"] = {
                "bubble": on_bubble,
                "expensive": bool(expensive),
                "equity": round(equity, 4),
                "required": round(required, 4),
            }
            if equity < required:
                motivo = ("burbuja" if on_bubble else "call caro")
                info["adjustments"].append(
                    f"autopsia torneo: puerta SNG en {motivo}: "
                    f"equity {equity:.3f} < pot odds "
                    f"{pot_odds:.3f} + margen "
                    f"{float(sng_call_extra_margin):.2f} -> FOLD")
                return "FOLD", 0.0, info

    # -- Puerta SNG de CALLS FINALES (banco de torneo de
    # calls finales, 2026-12-15;
    # docs/banco_torneo_calls_finales_resultado.md):
    # variante de la puerta anterior SIN rama de burbuja y
    # SIN condición de precio: el margen extra se exige solo
    # si el llamador marca el CALL como FINAL (cierra la
    # acción: tras él el héroe no puede volver a decidir en
    # la mano). La puerta anterior firmó en contra por su
    # rama de burbuja; su corte de calls finales mejoró en
    # los tres perfiles. Con el margen en 0.0 la rama ni se
    # evalúa: identidad bit a bit. Fuera del tier de
    # desesperación y solo sobre CALL: solo quita igualadas.
    if (
        sng_final_call_extra_margin > 0.0
        and call_final
        and action == "CALL"
        and to_call > 0
        and hero_total_bb > DESPERATION_TIER_BB
    ):
        pot_odds = float(ex["pot_odds"])
        required = pot_odds + float(sng_final_call_extra_margin)
        info["sng_final_call_gate"] = {
            "equity": round(equity, 4),
            "required": round(required, 4),
        }
        if equity < required:
            info["adjustments"].append(
                f"autopsia torneo final: puerta SNG en call "
                f"final: equity {equity:.3f} < pot odds "
                f"{pot_odds:.3f} + margen "
                f"{float(sng_final_call_extra_margin):.2f} "
                f"-> FOLD")
            return "FOLD", 0.0, info
    return action, amount, info
