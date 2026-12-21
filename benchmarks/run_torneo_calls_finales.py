"""Banco de TORNEO DE CALLS FINALES — un bloque de SNG por
perfil y brazo.

Autorización: delegación de elección de bancos del Ingeniero
2026-12-14 23:55 («Tú elige las opciones como tú creas
conveniente»); el agente principal eligió esta variante por
el veredicto del banco de autopsia de torneo. Diseño y
candidata declarados en
``docs/banco_torneo_calls_finales_resultado.md`` ANTES de
correr:

- OFF: perfiles T de la liga tal cual (vivos con F2 0.20,
  freno de torneo DESCARTADO apagado — verificado por
  ejecución — y ambas perillas SNG en 0.0).
- ON: el mismo perfil con
  ``sng_final_call_extra_margin=0.10`` (puerta SNG en la
  capa ICM: margen extra SOLO a los CALL que cierran la
  acción, sin rama de burbuja y sin condición de precio).
  NO es el freno de torneo; no se revive.

Definición de «call final» de la autopsia (la del corte):
mano cuyo registro cierra con ``hero_last_action ==
"call"``. Al decidir, la puerta solo actúa sobre el
subconjunto demostrable (ver el documento): (A) el call
deja all-in al héroe, (B) todos los rivales vivos en la
mano están all-in, o (C) river sin rival con fichas que
pueda actuar tras el héroe en la ronda. El motor pasa (B)
y (C) en ``table_info`` (``opp_in_hand_behind_chips``,
``pueden_actuar_tras_heroe``).

Pareado por cartas bajo el arnés A-186: misma semilla de
SNG para ambos brazos y entre perfiles (serie 4,800,000),
asiento rotando por índice, campo PPL estándar de la liga.
La grabadora anota ``hand_no`` para unir decisiones con el
neto por mano y medir los cortes por brazo: calls finales
(n y neto), disparos de la puerta (total y en burbuja),
oportunidades, y el control de burbuja (decisiones de call
en burbuja y manos con call caro en burbuja, n y neto).

Uso:
    .venv/bin/python benchmarks/run_torneo_calls_finales.py \
        --profile T_EQUILIBRADO --arm ON --block 0 --sngs 20 \
        --seed-base 4800000 \
        --outdir benchmarks/torneo_calls_finales_runs
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import feed_icm  # noqa: E402
from holdem_sng import BUYIN, NUM_SEATS, PLACES_PAID, PRIZES_BUYINS, SngEngine  # noqa: E402
from plo6_engine.brain import Action, Decision  # noqa: E402
from plo6_engine.holdem_brain import decide_holdem, holdem_limits  # noqa: E402
from plo6_engine.holdem_profiles import load_holdem_profile_player  # noqa: E402
from plo6_engine.tournament_brain import TournamentContext  # noqa: E402
from run_liga_torneo import FIELD_FILES, LEAGUE_PROFILES, league_policy  # noqa: E402

EXTRA_MARGIN_ON = 0.10
STREET_BY_BOARD = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}


def es_call_final(*, board_len: int, call_amount_chips: float,
                  hero_behind_chips: float,
                  opp_behind_chips: tuple[float, ...],
                  pueden_actuar_tras_heroe: int) -> bool:
    """¿Este CALL cierra la acción? (subconjunto demostrable
    al decidir de la definición de la autopsia; ver el
    documento del banco)."""
    # (A) el call deja all-in al héroe.
    if call_amount_chips >= hero_behind_chips - 1e-9:
        return True
    # (B) todos los rivales vivos en la mano están all-in.
    if opp_behind_chips and all(x <= 0.0 for x in opp_behind_chips):
        return True
    # (C) river y nadie con fichas puede actuar tras él.
    if board_len == 5 and pueden_actuar_tras_heroe == 0:
        return True
    return False


def arm_policy(name: str, arm: str):
    policy = league_policy(name)  # freno apagado y F2 0.20, por ejecución
    assert policy.sng_call_gate_extra_margin == 0.0, (
        f"{name}: la puerta anterior debería estar en 0.0 en "
        f"ambos brazos y es {policy.sng_call_gate_extra_margin}")
    assert policy.sng_final_call_extra_margin == 0.0, (
        f"{name}: la perilla de calls finales debería nacer en "
        f"0.0 y es {policy.sng_final_call_extra_margin}")
    if arm == "ON":
        policy = replace(policy, sng_final_call_extra_margin=EXTRA_MARGIN_ON)
    return policy


def _hero_decider(policy, recorder: list[dict]):
    def decide(state, num_simulations, seed, info):
        decision = decide_holdem(
            state, num_simulations=num_simulations, seed=seed,
            policy=policy)
        ex = decision.explanation
        bb = float(info["bb_chips"])
        limits = holdem_limits(state)
        call_final = es_call_final(
            board_len=len(state.board),
            call_amount_chips=float(limits.call_amount) * bb,
            hero_behind_chips=float(info["hero_behind_chips"]),
            opp_behind_chips=tuple(
                float(x) for x in info["opp_in_hand_behind_chips"]),
            pueden_actuar_tras_heroe=int(
                info["pueden_actuar_tras_heroe"]))
        tctx = TournamentContext(
            players_remaining=int(info["players_remaining"]),
            places_paid=PLACES_PAID,
            prizes_buyins=PRIZES_BUYINS,
            hero_stack_chips=float(info["hero_total_chips"]),
            opponent_stacks_chips=tuple(
                float(s) for s in info["opp_totals_chips"]),
            big_blind_chips=bb,
        )
        action, amount, tinfo = feed_icm.puerta_icm_holdem(
            action=decision.action.value,
            amount=float(decision.amount) * bb,
            ex=ex,
            to_call=float(state.to_call) * bb,
            call_amount=float(limits.call_amount) * bb,
            max_additional=float(info["hero_behind_chips"]),
            hero_behind=float(info["hero_behind_chips"]),
            hero_contrib=float(info["hero_hand_contrib_chips"]),
            pot=float(state.pot) * bb,
            tctx=tctx,
            sng_call_extra_margin=policy.sng_call_gate_extra_margin,
            sng_final_call_extra_margin=policy.sng_final_call_extra_margin,
            call_final=call_final)
        recorder.append({
            "hand_no": int(info["hand_no"]),
            "street": STREET_BY_BOARD[len(state.board)],
            "action": action,
            "to_call_bb": round(float(state.to_call), 2),
            "pot_bb": round(float(state.pot), 2),
            "players_remaining": int(info["players_remaining"]),
            "call_final": bool(call_final),
            "final_call_opportunity": bool(
                call_final and decision.action.value == "CALL"
                and float(state.to_call) > 0),
            "gate_fired": any(
                a.startswith("autopsia torneo final")
                for a in tinfo["adjustments"]),
        })
        return Decision(Action(action), float(amount), ex)

    return decide


def _run_sng(*, sng_seed: int, hero_seat: int, policy, sims: int) -> dict:
    recorder: list[dict] = []
    field_seats = [s for s in range(NUM_SEATS) if s != hero_seat]
    ppl_players = {}
    for i, seat in enumerate(field_seats):
        ppl_players[seat] = load_holdem_profile_player(
            Path(__file__).resolve().parent.parent / "data" / "shanky_holdem"
            / FIELD_FILES[i], seed=sng_seed * 10 + seat)
    engine = SngEngine(
        seed=sng_seed, hero_seat=hero_seat,
        brain_decider=_hero_decider(policy, recorder),
        ppl_players=ppl_players,
        decision_simulations=sims, check_invariants=True)
    result = engine.play()
    finish = result.finish[hero_seat]
    prize = result.prizes[hero_seat]
    bubble = [d for d in recorder
              if d["players_remaining"] == PLACES_PAID + 1]
    final_calls = [r for r in result.records
                   if r.hero_last_action == "call"]
    bubble_big_hands = {
        d["hand_no"] for d in bubble
        if d["action"] == "CALL" and d["pot_bb"] > 0
        and d["to_call_bb"] >= 0.25 * d["pot_bb"]}
    bubble_big_records = [r for r in result.records
                          if r.hand_no in bubble_big_hands]
    return {
        "sng_seed": sng_seed,
        "hero_seat": hero_seat,
        "finish": finish,
        "prize": prize,
        "roi": round((prize - BUYIN) / BUYIN, 4),
        "hands": result.hands_played,
        "hero_busted": bool(
            finish > PLACES_PAID
            and result.bust_hand[hero_seat] is not None),
        "hero_bust_hand": result.bust_hand[hero_seat],
        "final_call_hands": len(final_calls),
        "final_call_net_chips": sum(r.hero_net for r in final_calls),
        "bubble_big_call_hands": len(bubble_big_records),
        "bubble_big_call_net_chips": sum(
            r.hero_net for r in bubble_big_records),
        "bubble_calls": sum(1 for d in bubble if d["action"] == "CALL"),
        "bubble_calls_big": sum(
            1 for d in bubble
            if d["action"] == "CALL" and d["pot_bb"] > 0
            and d["to_call_bb"] >= 0.25 * d["pot_bb"]),
        "gate_fires": sum(1 for d in recorder if d["gate_fired"]),
        "gate_fires_bubble": sum(
            1 for d in bubble if d["gate_fired"]),
        "final_call_opportunities": sum(
            1 for d in recorder if d["final_call_opportunity"]),
        "hero_decisions": len(recorder),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Torneo calls finales: un bloque")
    parser.add_argument("--profile", required=True,
                        choices=sorted(LEAGUE_PROFILES))
    parser.add_argument("--arm", required=True, choices=("OFF", "ON"))
    parser.add_argument("--block", type=int, required=True)
    parser.add_argument("--sngs", type=int, default=20)
    parser.add_argument("--seed-base", type=int, default=4_800_000)
    parser.add_argument("--sims", type=int, default=60)
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    out_path = outdir / (
        f"torneo_calls_finales_{args.profile}_{args.arm}"
        f"_b{args.block}.json")
    if out_path.exists():
        print(f"[skip] {out_path} ya existe", flush=True)
        return 0
    policy = arm_policy(args.profile, args.arm)
    per_sng = []
    t0 = time.perf_counter()
    try:
        for idx in range(args.sngs):
            sng_seed = args.seed_base + args.block * 10_000 + idx
            per_sng.append(_run_sng(
                sng_seed=sng_seed, hero_seat=idx % NUM_SEATS,
                policy=policy, sims=args.sims))
    except Exception:
        fail = outdir / (
            f"torneo_calls_finales_{args.profile}_{args.arm}"
            f"_b{args.block}_FAILED.json")
        fail.write_text(json.dumps(
            {"traceback": traceback.format_exc()}, indent=1))
        raise
    total_prize = sum(s["prize"] for s in per_sng)
    payload = {
        "kind": "torneo_calls_finales_block",
        "profile": args.profile,
        "arm": args.arm,
        "final_extra_margin": policy.sng_final_call_extra_margin,
        "old_gate_margin": policy.sng_call_gate_extra_margin,
        "block": args.block,
        "seed_base": args.seed_base,
        "sngs": args.sngs,
        "sims": args.sims,
        "runtime_seconds": round(time.perf_counter() - t0, 1),
        "roi_mean": round(
            (total_prize - args.sngs * BUYIN) / (args.sngs * BUYIN), 4),
        "per_sng": per_sng,
    }
    out_path.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"[ok] {out_path.name} roi={payload['roi_mean']} "
          f"({payload['runtime_seconds']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
