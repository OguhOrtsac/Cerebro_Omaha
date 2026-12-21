"""Banco de EQUIPO en torneo PLO5: SNG 6-max, trío contra 3 rivales PPL.

Encargo del Ingeniero (2026-12-15): la mesa de PLO5 es de 6
jugadores (corrección suya: NO 9 ni 7) y la capa de equipo va
SIEMPRE ENCENDIDA — no hay brazo OFF. La pregunta es de
COMBINATORIA: qué trío de modelos, jugando como equipo (viendo
las cartas de los compañeros), obtiene mejor ROI de equipo en
SNG PLO5. Se criban los 56 tríos con repetición sobre los 6
modelos y los ~5 mejores se re-miden en validación fresca.

Cómo juega el equipo (capa SIEMPRE ON en cada asiento del trío):

1. VISIÓN: el estado de decisión lleva ``partner_hands`` /
   ``partner_actives`` con las manos de los dos compañeros que
   siguen en la mano, y la simulación de equity se envuelve como
   en la mesa cash (``table._decide_for``, configuración pareja
   generalizada a trío): el compañero ACTIVO entra como mano
   conocida (y deja de contar como rival desconocido); el
   compañero FOLDEADO aporta sus cartas como muertas del mazo
   (``folded_partner_dead_only``, el default adoptado). El
   cerebro decide con el modo torneo (``decide_tournament``:
   puerta ICM y demás capa vigente, SIN freno de torneo — está
   descartado, firmó en contra dos veces).
2. COORDINACIÓN postflop (``team_policy.advise_team_spot``,
   las tres reglas medidas del estudio de colisiones): con 2+
   compañeros activos se calculan las equities ajustadas del
   equipo con ``team.analyze_team`` (todas las cartas del equipo
   muertas para el campo) y, si el consejo para el héroe es
   YIELD (ceder: colisión de tercias o tercia seca contra
   proyecto del compañero), su CALL/RAISE se convierte en
   FOLD (o CHECK si no enfrenta apuesta). Cada aplicación se
   cuenta en las estadísticas del asiento y del bloque.

Los modelos juegan con el estado ADOPTADO vigente: perfiles
``brain.PROFILES`` (SEGURO/EQUILIBRADO/AGRESIVO) y marchas
``cerebro2_variantes.GEARS`` (C2_BASE y C2_SUELTO con el freno
ESP encendido; C2_MUY_SUELTO sin freno), sin tocar ninguna
perilla: las de equipo que cada Policy trae de fábrica son las
adoptadas y viajan tal cual.

Estructura del SNG (la de ``tournament.Tournament``, declarada):
6 asientos, stack inicial 1500, niveles de ciegas de su
escalera por defecto (10 manos por nivel), buy-in 100 y premios
300/180/120 (bolsa 600 = 6 buy-ins; 50%/30%/20% a los tres
primeros — el pago estándar de SNG de 6). Equipo en los
asientos 0-2; el botón inicial rota por índice de torneo
(``t % 6``) para no sesgar por asiento.

Métrica: ROI DEL EQUIPO por SNG = (premios de los 3 asientos
del equipo) / (3 × buy-in) − 1; secundario: ROI por asiento.
Vara del veredicto (en validación): z ≥ +1.5 y |Δ| ≥ 2 puntos
de ROI entre tríos comparados.

Pareado entre tríos: todos los tríos corren las MISMAS semillas
de SNG por (campo, bloque, índice) — números aleatorios comunes
para que el ranking compare tríos, no suertes. La cascada de
estado dentro del SNG (stacks, eliminaciones) es la legítima
del formato; el mazo de cada mano y las semillas de decisión
son puras por mano/spot (A-186, vía ``tournament.Tournament``).

Un fallo escribe el marcador ``*_FAILED.json`` con el traceback
y el proceso sale con código != 0 (protocolo sin mentiras).

Uso:
  python run_equipo_torneo_bench.py \
      --trio C2_SUELTO,C2_MUY_SUELTO,C2_MUY_SUELTO \
      --field 0 --block 0 --sngs 20 --seed-base 5000000 \
      --out benchmarks/equipo_torneo_runs
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import traceback
from dataclasses import replace
from itertools import combinations_with_replacement
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from plo6_engine import brain as _brain_module  # noqa: E402
from plo6_engine.brain import PROFILES, Action, Decision, Policy  # noqa: E402
from plo6_engine.cerebro2_variantes import GEARS  # noqa: E402
from plo6_engine.ppl import PPLPlayer, load_profile  # noqa: E402
from plo6_engine.semillas import mezclar_semilla  # noqa: E402
from plo6_engine.team import analyze_team  # noqa: E402
from plo6_engine.team_policy import advise_team_spot  # noqa: E402
from plo6_engine.tournament import TOTAL_SEATS, PPLSeat, Tournament  # noqa: E402
from plo6_engine.tournament_brain import decide_tournament  # noqa: E402

PROFILES_DIR = Path("/home/hatch/workspace/projects/shanky-profiles/PLO5")

MODELS: tuple[str, ...] = (
    "SEGURO",
    "EQUILIBRADO",
    "AGRESIVO",
    "C2_BASE",
    "C2_SUELTO",
    "C2_MUY_SUELTO",
)

#: Los 56 tríos con repetición sobre los 6 modelos.
ALL_TRIOS: tuple[tuple[str, str, str], ...] = tuple(
    combinations_with_replacement(MODELS, 3)
)

TEAM_SEATS: tuple[int, int, int] = (0, 1, 2)

#: Campos rivales (3 asientos PPL) que rotan por unidad; entre
#: los cuatro cubren los 8 perfiles PLO5 del proyecto.
RIVAL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("MTT-SNGplo5", "MTT-SNGplo5", "MTT-SNGplo5"),
    ("Cash_plo5", "VPIP_plo5", "NIT_plo5"),
    ("FastFred_plo5", "SAT_PLO5", "Raise_Pot_Cash_plo5"),
    ("VPIP_plo5", "FastFred_plo5", "MTT-SNGplo5"),
)


def model_policy(name: str) -> Policy:
    if name in PROFILES:
        return PROFILES[name]
    if name in GEARS:
        return GEARS[name]
    raise SystemExit(f"modelo desconocido: {name}")


def trio_key(trio: tuple[str, str, str]) -> str:
    return "+".join(sorted(trio))


# ---------------------------------------------------------------------------
# La envolvente de equity con visión de equipo (espejo de la mesa cash)
# ---------------------------------------------------------------------------


def equity_call_with_team(original, hands, *, partner_hands, partner_actives,
                          dead_only, **kwargs):
    """Llama al simulador con las cartas del equipo aplicadas.

    Compañero activo → mano conocida (no cuenta como rival
    desconocido). Compañero foldeado → sus cartas como muertas
    si ``dead_only`` (default adoptado); si no, también como
    mano conocida, como en la mesa cash. Sin compañeros, la
    llamada es la original intacta.
    """
    active = [h for h, a in zip(partner_hands, partner_actives) if a]
    folded = [h for h, a in zip(partner_hands, partner_actives) if not a]
    if dead_only:
        known = list(active)
        dead = [c for h in folded for c in h]
    else:
        known = list(partner_hands)
        dead = []
    if known:
        kwargs["unknown_opponents"] = max(
            0, int(kwargs.get("unknown_opponents", 0)) - len(known)
        )
    if dead:
        prev = tuple(kwargs.get("dead_cards", ()) or ())
        kwargs["dead_cards"] = prev + tuple(dead)
    if known:
        return original([hands[0], *known], **kwargs)
    return original(hands, **kwargs)


# ---------------------------------------------------------------------------
# Asiento del equipo (modo torneo + visión + coordinación)
# ---------------------------------------------------------------------------


class TeamTournamentSeat:
    """Asiento de torneo con la capa de equipo SIEMPRE encendida."""

    kind = "team_tournament_brain"

    def __init__(
        self,
        *,
        model: str,
        policy: Policy,
        team_seats: tuple[int, ...] = TEAM_SEATS,
        decision_simulations: int = 60,
        coord_simulations: int = 200,
    ) -> None:
        self.model = model
        self.policy = policy
        self.team_seats = tuple(team_seats)
        self.decision_simulations = decision_simulations
        self.coord_simulations = coord_simulations
        self.stats = {
            "decisions": 0,
            "by_action": {},
            "adjustments": 0,
            "partner_decisions": 0,
            "coord_views": 0,
            "coord_advice": 0,
            "coord_yields": 0,
            "coord_changed": 0,
        }

    def new_hand(self, hand_no=0, seat=-1) -> None:
        pass

    # -- decisión base con visión -------------------------------------------

    def decide(self, view) -> Decision:
        ctx = view.ctx
        seat = view.seat
        state = view.brain_state()
        partners = [
            s for s in self.team_seats if s != seat and ctx.in_hand[s]
        ]
        partner_hands = tuple(tuple(ctx.holes[s]) for s in partners)
        partner_actives = tuple(not ctx.folded[s] for s in partners)
        tctx = view.tournament_context()
        if partner_hands:
            state = replace(
                state,
                partner_hand=partner_hands[0],
                partner_hands=partner_hands,
                partner_actives=partner_actives,
            )
            self.stats["partner_decisions"] += 1
            original = _brain_module.simulate_equity

            def _wrapped(hands, **kwargs):  # noqa: ANN001, ANN202
                return equity_call_with_team(
                    original,
                    hands,
                    partner_hands=partner_hands,
                    partner_actives=partner_actives,
                    dead_only=self.policy.folded_partner_dead_only,
                    **kwargs,
                )

            _brain_module.simulate_equity = _wrapped
            try:
                decision = decide_tournament(
                    state,
                    tctx,
                    num_simulations=self.decision_simulations,
                    seed=view.decision_seed(),
                    policy=self.policy,
                )
            finally:
                _brain_module.simulate_equity = original
        else:
            decision = decide_tournament(
                state,
                tctx,
                num_simulations=self.decision_simulations,
                seed=view.decision_seed(),
                policy=self.policy,
            )
        self.stats["decisions"] += 1
        key = decision.action.value
        self.stats["by_action"][key] = self.stats["by_action"].get(key, 0) + 1
        adj = decision.explanation.get("tournament", {}).get("adjustments", [])
        self.stats["adjustments"] += len(adj)
        return self._coordinate(view, decision)

    # -- coordinación postflop (reglas medidas de colisiones) ---------------

    def _coordinate(self, view, decision: Decision) -> Decision:
        ctx = view.ctx
        seat = view.seat
        if view.street_index < 1 or not ctx.board or ctx.folded[seat]:
            return decision
        active_team = [
            s
            for s in self.team_seats
            if ctx.in_hand[s] and not ctx.folded[s]
        ]
        if len(active_team) < 2 or seat not in active_team:
            return decision
        rivals = [
            s
            for s in ctx.order
            if s not in self.team_seats and not ctx.folded[s]
        ]
        if not rivals:
            return decision
        self.stats["coord_views"] += 1
        hands = [tuple(ctx.holes[s]) for s in active_team]
        seed = mezclar_semilla(
            view.tournament.seed,
            ctx.hand_no * 16 + view.street_index,
            dominio="equipo-torneo-coord",
        ) ^ (seat + 1)
        try:
            res = analyze_team(
                hands,
                boards=list(ctx.board),
                num_opponents=len(rivals),
                simulations=self.coord_simulations,
                seed=seed,
            )
            advice = advise_team_spot(
                hands,
                list(ctx.board),
                [True] * len(active_team),
                list(res["equity_per_hero"]),
            )
        except Exception:
            return decision
        if any(a["recommendation"] != "NO_ADVICE" for a in advice):
            self.stats["coord_advice"] += 1
        mine = advice[active_team.index(seat)]
        if mine["recommendation"] != "YIELD":
            return decision
        self.stats["coord_yields"] += 1
        to_call_chips = ctx.current_bet - ctx.street_contrib[seat]
        if decision.action in (Action.CALL, Action.RAISE):
            new_action = Action.FOLD if to_call_chips > 0 else Action.CHECK
            self.stats["coord_changed"] += 1
            explanation = dict(decision.explanation)
            explanation["team_coord"] = {
                "rule": mine["rule"],
                "reason": mine["reason"],
                "from": decision.action.value,
                "to": new_action.value,
            }
            return Decision(new_action, 0.0, explanation)
        if decision.action == Action.CHECK and to_call_chips > 0:
            self.stats["coord_changed"] += 1
            explanation = dict(decision.explanation)
            explanation["team_coord"] = {
                "rule": mine["rule"],
                "reason": mine["reason"],
                "from": decision.action.value,
                "to": Action.FOLD.value,
            }
            return Decision(Action.FOLD, 0.0, explanation)
        return decision


# ---------------------------------------------------------------------------
# Autopsia: torneo observado (registra cada acción sin tocar el motor)
# ---------------------------------------------------------------------------

STREET_NAMES = ("preflop", "flop", "turn", "river")


def phase_of(alive_start: int) -> str:
    """Fase del torneo según los vivos al inicio de la mano
    (premios a 3): 6 = temprana, 5 = media, 4 = burbuja (uno
    fuera de premios), 3 o menos = final (en premios)."""
    if alive_start >= 6:
        return "temprana"
    if alive_start == 5:
        return "media"
    if alive_start == 4:
        return "burbuja"
    return "final"


def stack_bucket(stack_chips: float, bb_chips: float) -> str:
    """Cubeta de stack al inicio de la mano, en BB del nivel."""
    bb = stack_chips / bb_chips if bb_chips else 0.0
    if bb <= 10:
        return "corto"
    if bb <= 25:
        return "medio"
    return "grande"


class ObservedTournament(Tournament):
    """``Tournament`` que registra la autopsia de cada mano:
    inversión por calle y asiento (acciones + ciegas, vía los
    ganchos ``_act``/``_post``), última acción, si llegó a
    showdown, stack y fase. No altera ninguna decisión."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.hand_records: list[dict] = []
        self._cur: dict | None = None

    def _post(self, ctx, seat, amount) -> None:  # noqa: ANN001
        pre = self.stacks[seat]
        super()._post(ctx, seat, amount)
        if self._cur is not None:
            paid = pre - self.stacks[seat]
            c = self._cur[seat]
            c["invested_street"][0] += paid
            c["invested"] += paid

    def _act(self, ctx, seat, street_index) -> None:  # noqa: ANN001
        pre = ctx.hand_contrib[seat]
        super()._act(ctx, seat, street_index)
        if self._cur is not None:
            added = ctx.hand_contrib[seat] - pre
            c = self._cur[seat]
            c["invested_street"][street_index] += added
            c["invested"] += added
            c["last_street"] = street_index
            kind = ctx.last_kinds[seat]
            c["last_action"] = kind
            if kind == "call":
                c["last_call_amount"] = added
            if kind == "fold":
                c["folded"] = True

    def _play_hand(self, hand_no) -> None:  # noqa: ANN001
        before = list(self.stacks)
        _idx, _sb, bb = self._level_for_hand(hand_no)
        alive_start = sum(1 for x in before if x > 0)
        self._cur = {
            s: {
                "invested_street": [0, 0, 0, 0],
                "invested": 0,
                "last_action": None,
                "last_street": 0,
                "last_call_amount": 0,
                "folded": before[s] <= 0,
                "in_hand": before[s] > 0,
                "start_stack": before[s],
            }
            for s in range(TOTAL_SEATS)
        }
        super()._play_hand(hand_no)
        showdown = (
            sum(
                1
                for s in range(TOTAL_SEATS)
                if self._cur[s]["in_hand"] and not self._cur[s]["folded"]
            )
            >= 2
        )
        seats_rec = {}
        for s in range(TOTAL_SEATS):
            c = self._cur[s]
            if not c["in_hand"]:
                continue
            net = self.stacks[s] - before[s]
            seats_rec[s] = {
                "invested": c["invested"],
                "invested_street": list(c["invested_street"]),
                "net": net,
                "recovered": net + c["invested"],
                "last_action": c["last_action"],
                "last_street": c["last_street"],
                "last_call_amount": c["last_call_amount"],
                "showdown": bool(showdown and not c["folded"]),
                "start_stack": c["start_stack"],
            }
        self.hand_records.append(
            {
                "hand": hand_no,
                "alive_start": alive_start,
                "phase": phase_of(alive_start),
                "bb": bb,
                "seats": seats_rec,
            }
        )
        self._cur = None


def build_autopsy(hand_records: list[dict], trio) -> dict:
    """Agrega los registros por mano en los cortes de autopsia
    del equipo (y por asiento/modelo). Todo en fichas.

    - ``por_calle``: inversión exacta por calle y neto de las
      manos atribuido a la ÚLTIMA calle de acción de cada
      asiento (atribución declarada, como en las autopsias de
      las ligas).
    - ``por_tipo_final``: neto por tipo de decisión final
      (showdown si llegó; si no, su última acción).
    - Cortes: calls caros perdidos (último call ≥ 8 BB del
      nivel, sin showdown, neto < 0); pozos grandes perdidos
      (inversión ≥ 50% del stack inicial y neto < 0); inversión
      sin showdown (invertido y neto de quien no llegó).
    - ``por_fase`` y ``por_stack``: neto e inversión por fase
      del torneo y por cubeta de stack al inicio de la mano.
    """

    def blank() -> dict:
        return {
            "hands": 0,
            "invested": 0,
            "recovered": 0,
            "net": 0,
            "por_calle": {
                st: {"invested": 0, "net": 0, "hands": 0}
                for st in STREET_NAMES
            },
            "por_tipo_final": {},
            "por_fase": {},
            "por_stack": {},
            "calls_caros_perdidos": {"n": 0, "net": 0},
            "pozos_grandes_perdidos": {"n": 0, "net": 0, "invested": 0},
            "sin_showdown": {"n": 0, "invested": 0, "net": 0},
        }

    def add(dst: dict, hr: dict, srec: dict) -> None:
        dst["hands"] += 1
        dst["invested"] += srec["invested"]
        dst["recovered"] += srec["recovered"]
        dst["net"] += srec["net"]
        for i, st in enumerate(STREET_NAMES):
            dst["por_calle"][st]["invested"] += srec["invested_street"][i]
        calle = STREET_NAMES[srec["last_street"]]
        dst["por_calle"][calle]["net"] += srec["net"]
        dst["por_calle"][calle]["hands"] += 1
        tipo = "showdown" if srec["showdown"] else (srec["last_action"] or "sin_accion")
        t = dst["por_tipo_final"].setdefault(tipo, {"n": 0, "net": 0})
        t["n"] += 1
        t["net"] += srec["net"]
        f = dst["por_fase"].setdefault(hr["phase"], {"n": 0, "net": 0, "invested": 0})
        f["n"] += 1
        f["net"] += srec["net"]
        f["invested"] += srec["invested"]
        b = stack_bucket(srec["start_stack"], hr["bb"])
        bk = dst["por_stack"].setdefault(b, {"n": 0, "net": 0, "invested": 0})
        bk["n"] += 1
        bk["net"] += srec["net"]
        bk["invested"] += srec["invested"]
        if (
            not srec["showdown"]
            and srec["last_action"] == "call"
            and srec["net"] < 0
            and srec["last_call_amount"] >= 8 * hr["bb"]
        ):
            dst["calls_caros_perdidos"]["n"] += 1
            dst["calls_caros_perdidos"]["net"] += srec["net"]
        if srec["net"] < 0 and srec["invested"] >= 0.5 * srec["start_stack"]:
            dst["pozos_grandes_perdidos"]["n"] += 1
            dst["pozos_grandes_perdidos"]["net"] += srec["net"]
            dst["pozos_grandes_perdidos"]["invested"] += srec["invested"]
        if not srec["showdown"] and srec["invested"] > 0:
            dst["sin_showdown"]["n"] += 1
            dst["sin_showdown"]["invested"] += srec["invested"]
            dst["sin_showdown"]["net"] += srec["net"]

    team = blank()
    per_seat = {str(s): blank() for s in TEAM_SEATS}
    for hr in hand_records:
        for s in TEAM_SEATS:
            srec = hr["seats"].get(s)
            if srec is None:
                continue
            add(team, hr, srec)
            add(per_seat[str(s)], hr, srec)
    return {
        "meta": {
            "trio": list(trio),
            "umbral_call_caro_bb": 8,
            "umbral_pozo_grande_frac_stack": 0.5,
            "fases": "6=temprana, 5=media, 4=burbuja, <=3=final",
            "stack_buckets_bb": "corto<=10, medio<=25, grande>25",
        },
        "equipo": team,
        "por_asiento": {
            str(s): {"model": trio[i], **per_seat[str(s)]}
            for i, s in enumerate(TEAM_SEATS)
        },
    }


# ---------------------------------------------------------------------------
# Una unidad del banco: un (trío, campo, bloque)
# ---------------------------------------------------------------------------


def run_unit(
    *,
    trio: tuple[str, str, str],
    field_index: int,
    block: int,
    sngs: int,
    seed_base: int,
    sims: int,
    coord_sims: int,
    check_invariants: bool = False,
) -> dict:
    field_profiles = RIVAL_FIELDS[field_index]
    profiles = {
        name: load_profile(PROFILES_DIR / f"{name}.txt")
        for name in set(field_profiles)
    }
    rows = []
    all_hand_records: list[dict] = []
    coord_totals = {
        k: 0
        for k in (
            "decisions",
            "partner_decisions",
            "coord_views",
            "coord_advice",
            "coord_yields",
            "coord_changed",
            "adjustments",
        )
    }
    for t in range(sngs):
        seed = seed_base + block * 100_000 + t * 131
        seats = []
        team_seat_objs = []
        for i, model in enumerate(trio):
            s = TeamTournamentSeat(
                model=model,
                policy=model_policy(model),
                decision_simulations=sims,
                coord_simulations=coord_sims,
            )
            seats.append(s)
            team_seat_objs.append(s)
        for j, name in enumerate(field_profiles):
            seat_no = 3 + j
            seats.append(
                PPLSeat(PPLPlayer(profiles[name], seed=seed * 100 + seat_no))
            )
        tourney = ObservedTournament(
            seats,
            seed=seed,
            start_button=t % 6,
            check_invariants=check_invariants,
        )
        result = tourney.run()
        for hr in tourney.hand_records:
            all_hand_records.append({"sng": t, "seed": seed, **hr})
        team_prize = sum(result.seats[s].prize for s in TEAM_SEATS)
        team_roi = team_prize / (3.0 * tourney.buyin) - 1.0
        rows.append(
            {
                "t": t,
                "seed": seed,
                "team_roi": team_roi,
                "team_prize": team_prize,
                "seat_rois": [result.seats[s].roi for s in TEAM_SEATS],
                "team_finishes": [
                    result.seats[s].finish_position for s in TEAM_SEATS
                ],
                "hands": result.hands_played,
                "capped": result.capped,
            }
        )
        for s in team_seat_objs:
            for k in coord_totals:
                coord_totals[k] += int(s.stats.get(k, 0))
    n = len(rows)
    mean = sum(r["team_roi"] for r in rows) / n if n else 0.0
    if n > 1:
        var = sum((r["team_roi"] - mean) ** 2 for r in rows) / (n - 1)
        se = math.sqrt(var / n)
    else:
        se = 0.0
    per_seat = [
        sum(r["seat_rois"][i] for r in rows) / n if n else 0.0 for i in range(3)
    ]
    autopsy = {
        "meta": {
            "trio": list(trio),
            "trio_key": trio_key(trio),
            "field": field_index,
            "block": block,
            "seed_base": seed_base,
            "sngs": sngs,
        },
        "agregado": build_autopsy(all_hand_records, trio),
        "hands": all_hand_records,
    }
    return {
        "meta": {
            "trio": list(trio),
            "trio_key": trio_key(trio),
            "field": field_index,
            "field_profiles": list(field_profiles),
            "block": block,
            "seed_base": seed_base,
            "sngs": sngs,
            "sims": sims,
            "coord_sims": coord_sims,
            "buyin": 100.0,
            "prizes": [300.0, 180.0, 120.0],
            "start_stack": 1500,
            "team_seats": list(TEAM_SEATS),
            "team_always_on": True,
        },
        "summary": {
            "team_roi_mean": mean,
            "team_roi_se": se,
            "per_seat_roi_mean": per_seat,
            "coord_totals": coord_totals,
        },
        "rows": rows,
    }, autopsy


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trio", required=True,
                    help="tres modelos separados por comas (orden de asiento)")
    ap.add_argument("--field", type=int, required=True)
    ap.add_argument("--block", type=int, required=True)
    ap.add_argument("--sngs", type=int, default=20)
    ap.add_argument("--seed-base", type=int, required=True)
    ap.add_argument("--sims", type=int, default=60)
    ap.add_argument("--coord-sims", type=int, default=200)
    ap.add_argument("--out", required=True)
    ap.add_argument("--check-invariants", action="store_true")
    args = ap.parse_args()

    trio = tuple(x.strip() for x in args.trio.split(","))
    if len(trio) != 3 or any(m not in MODELS for m in trio):
        raise SystemExit(f"trío inválido: {args.trio!r}")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    block_id = f"{trio_key(trio)}__f{args.field}__b{args.block}"
    target = out_dir / f"{block_id}.json"
    failed = out_dir / f"{block_id}_FAILED.json"
    if target.exists():
        print(f"{block_id}: ya existe, se salta")
        return 0
    started = time.time()
    try:
        payload, autopsy = run_unit(
            trio=trio,
            field_index=args.field,
            block=args.block,
            sngs=args.sngs,
            seed_base=args.seed_base,
            sims=args.sims,
            coord_sims=args.coord_sims,
            check_invariants=args.check_invariants,
        )
    except Exception:
        failed.write_text(
            json.dumps(
                {"block": block_id, "traceback": traceback.format_exc()},
                indent=1,
            ),
            encoding="utf-8",
        )
        raise
    payload["meta"]["seconds"] = round(time.time() - started, 2)
    # La autopsia se escribe ANTES que el JSON principal: el
    # principal es el marcador de unidad completa.
    autopsy_target = out_dir / f"{block_id}.autopsia.json"
    autopsy_target.write_text(json.dumps(autopsy, indent=1), encoding="utf-8")
    target.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    s = payload["summary"]
    print(
        f"{block_id}: ROI equipo {s['team_roi_mean']:+.4f} "
        f"(n={args.sngs}) coord_changed={s['coord_totals']['coord_changed']} "
        f"en {payload['meta']['seconds']}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
