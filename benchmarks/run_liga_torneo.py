"""Liga de TORNEO — un bloque de SNG de Hold'em por perfil.

Fase 2 de la liga (diseño en ``docs/liga_diseno.md``). Perfiles
creados desde el estado adoptado vigente: T_SEGURO, T_EQUILIBRADO
y T_AGRESIVO son los perfiles vivos de Hold'em (F2 0.20), con el
freno de torneo DESCARTADO apagado (verificado por ejecución al
arrancar: si la perilla viniera encendida, el corredor se niega).

El héroe decide como en el banco de torneo y el camino vivo:
``decide_holdem`` + ``puerta_icm_holdem`` con el contexto real
del SNG, contra el campo PPL estándar (tighttom, Grinder,
wildbill, timidtom, modernmikecash), asiento rotando por índice
de SNG y semillas pareadas entre perfiles (misma semilla de SNG
para los tres perfiles = mismo reparto).

La grabadora es más rica que la del banco del freno (que queda
intacto): anota calle, acción, to_call, bote, stack del héroe y
jugadores restantes, para la autopsia de torneo (burbuja, pagos
caros, bust temprano). La ruta de decisión no cambia.

Uso:
    .venv/bin/python benchmarks/run_liga_torneo.py \
        --profile T_EQUILIBRADO --block 0 --sngs 20 \
        --seed-base 4100000 --outdir benchmarks/liga_torneo_runs
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import feed_icm  # noqa: E402
from holdem_sng import BUYIN, NUM_SEATS, PLACES_PAID, PRIZES_BUYINS, SngEngine  # noqa: E402
from plo6_engine.brain import Action, Decision  # noqa: E402
from plo6_engine.holdem_brain import decide_holdem, get_holdem_profile, holdem_limits  # noqa: E402
from plo6_engine.holdem_profiles import load_holdem_profile_player  # noqa: E402
from plo6_engine.tournament_brain import TournamentContext  # noqa: E402

PROFILES_DIR = ROOT / "data" / "shanky_holdem"
FIELD_FILES = (
    "tighttom.txt", "Grinder.txt", "wildbill.txt",
    "timidtom.txt", "modernmikecash.txt",
)
STREET_BY_BOARD = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}
LEAGUE_PROFILES = {"T_SEGURO": "SEGURO", "T_EQUILIBRADO": "EQUILIBRADO",
                   "T_AGRESIVO": "AGRESIVO"}


def league_policy(name: str):
    policy = get_holdem_profile(LEAGUE_PROFILES[name])
    brake = getattr(policy, "holdem_reraised_brake", False)
    assert brake is False, (
        f"{name}: el freno de torneo está ENCENDIDO; sigue "
        "descartado (z −3.67) y la liga no lo revive")
    assert policy.stack_commit_equity_discount == 0.20, (
        f"{name}: F2 debería ser 0.20 (adoptado) y es "
        f"{policy.stack_commit_equity_discount}")
    return policy


def _hero_decider(policy, recorder: list[dict]):
    def decide(state, num_simulations, seed, info):
        decision = decide_holdem(
            state, num_simulations=num_simulations, seed=seed,
            policy=policy)
        ex = decision.explanation
        bb = float(info["bb_chips"])
        limits = holdem_limits(state)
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
            tctx=tctx)
        recorder.append({
            "street": STREET_BY_BOARD[len(state.board)],
            "action": action,
            "to_call_bb": round(float(state.to_call), 2),
            "pot_bb": round(float(state.pot), 2),
            "hero_stack_bb": round(
                float(info["hero_total_chips"]) / bb, 2),
            "players_remaining": int(info["players_remaining"]),
            "icm_adjustments": len(tinfo["adjustments"]),
        })
        return Decision(Action(action), float(amount), ex)

    return decide


def _run_sng(*, sng_seed: int, hero_seat: int, policy, sims: int) -> dict:
    recorder: list[dict] = []
    field_seats = [s for s in range(NUM_SEATS) if s != hero_seat]
    ppl_players = {}
    for i, seat in enumerate(field_seats):
        ppl_players[seat] = load_holdem_profile_player(
            PROFILES_DIR / FIELD_FILES[i], seed=sng_seed * 10 + seat)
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
        "hero_decisions": len(recorder),
        "icm_adjustments": sum(d["icm_adjustments"] for d in recorder),
        "bubble_decisions": len(bubble),
        "bubble_calls": sum(1 for d in bubble if d["action"] == "CALL"),
        "bubble_raises": sum(
            1 for d in bubble if d["action"] in ("RAISE", "BET")),
        "bubble_folds": sum(1 for d in bubble if d["action"] == "FOLD"),
        "bubble_calls_big": sum(
            1 for d in bubble
            if d["action"] == "CALL" and d["pot_bb"] > 0
            and d["to_call_bb"] >= 0.25 * d["pot_bb"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Liga de torneo: un bloque")
    parser.add_argument("--profile", required=True,
                        choices=sorted(LEAGUE_PROFILES))
    parser.add_argument("--block", type=int, required=True)
    parser.add_argument("--sngs", type=int, default=20)
    parser.add_argument("--seed-base", type=int, default=4_100_000)
    parser.add_argument("--sims", type=int, default=60)
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    out_path = outdir / f"liga_torneo_{args.profile}_b{args.block}.json"
    if out_path.exists():
        print(f"[skip] {out_path} ya existe", flush=True)
        return 0
    policy = league_policy(args.profile)
    per_sng = []
    t0 = time.perf_counter()
    try:
        for idx in range(args.sngs):
            sng_seed = args.seed_base + args.block * 10_000 + idx
            per_sng.append(_run_sng(
                sng_seed=sng_seed, hero_seat=idx % NUM_SEATS,
                policy=policy, sims=args.sims))
    except Exception:
        fail = outdir / f"liga_torneo_{args.profile}_b{args.block}_FAILED.json"
        fail.write_text(json.dumps(
            {"traceback": traceback.format_exc()}, indent=1))
        raise
    total_prize = sum(s["prize"] for s in per_sng)
    payload = {
        "kind": "liga_torneo_block",
        "profile": args.profile,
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
