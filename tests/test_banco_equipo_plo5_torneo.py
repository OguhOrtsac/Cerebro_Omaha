"""Tests del banco de equipo en torneo PLO5 (SNG 6-max, trío).

Cubren: la enumeración de los 56 tríos; que el asiento del
equipo VE las cartas de los compañeros y las descuenta (activo
= mano conocida y un rival desconocido menos; foldeado =
cartas muertas); que sin compañeros la capa no cambia nada
(identidad contra el asiento de torneo pelado); y que un
mini-SNG completo con el equipo encendido cierra con los
invariantes de conservación del motor.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))

from plo6_engine.brain import PROFILES  # noqa: E402
from plo6_engine.ppl import PPLPlayer, load_profile  # noqa: E402
from plo6_engine.tournament import (  # noqa: E402
    PPLSeat,
    Tournament,
    TournamentBrainSeat,
)
from run_equipo_torneo_bench import (  # noqa: E402
    ALL_TRIOS,
    MODELS,
    ObservedTournament,
    TeamTournamentSeat,
    build_autopsy,
    equity_call_with_team,
    model_policy,
    trio_key,
)

PROFILES_DIR = Path("/home/hatch/workspace/projects/shanky-profiles/PLO5")

FAST_LEVELS = ((25, 50), (50, 100), (100, 200))


def _ppl_seat(name: str, seed: int) -> PPLSeat:
    return PPLSeat(PPLPlayer(load_profile(PROFILES_DIR / f"{name}.txt"),
                             seed=seed))


# ---------------------------------------------------------------------------
# Enumeración de tríos
# ---------------------------------------------------------------------------


def test_hay_56_trios_con_repeticion():
    assert len(ALL_TRIOS) == 56
    assert len(set(ALL_TRIOS)) == 56
    # Los ejemplos del Ingeniero están en el espacio:
    assert ("C2_SUELTO", "C2_MUY_SUELTO", "C2_MUY_SUELTO") in ALL_TRIOS
    assert ("C2_BASE", "C2_SUELTO", "C2_MUY_SUELTO") in ALL_TRIOS
    for m in MODELS:
        assert (m, m, m) in ALL_TRIOS


def test_modelos_resuelven_a_politicas_adoptadas():
    for m in MODELS:
        pol = model_policy(m)
        assert pol is not None
    # El freno adoptado viaja tal cual: ON en BASE y SUELTO,
    # OFF en MUY_SUELTO (adopciones 2026-12-13).
    assert model_policy("C2_BASE").reraised_brake is True
    assert model_policy("C2_SUELTO").reraised_brake is True
    assert model_policy("C2_MUY_SUELTO").reraised_brake is False


# ---------------------------------------------------------------------------
# La envolvente de equity: el equipo ve y descuenta las cartas
# ---------------------------------------------------------------------------


def _captura():
    visto = {}

    def fake_original(hands, **kwargs):
        visto["hands"] = [tuple(h) for h in hands]
        visto["kwargs"] = kwargs
        return "OK"

    return visto, fake_original


def test_companero_activo_es_mano_conocida_y_resta_un_rival():
    visto, fake = _captura()
    hero = ("As", "Ks", "Qs", "Js", "Ts")
    socio = ("Ac", "Kc", "Qc", "Jc", "Tc")
    out = equity_call_with_team(
        fake,
        [hero],
        partner_hands=(socio,),
        partner_actives=(True,),
        dead_only=True,
        unknown_opponents=3,
        num_simulations=10,
    )
    assert out == "OK"
    assert visto["hands"] == [hero, socio]
    assert visto["kwargs"]["unknown_opponents"] == 2
    assert not visto["kwargs"].get("dead_cards")


def test_companero_foldeado_aporta_cartas_muertas():
    visto, fake = _captura()
    hero = ("As", "Ks", "Qs", "Js", "Ts")
    socio = ("Ac", "Kc", "Qc", "Jc", "Tc")
    equity_call_with_team(
        fake,
        [hero],
        partner_hands=(socio,),
        partner_actives=(False,),
        dead_only=True,
        unknown_opponents=3,
        num_simulations=10,
    )
    # No es contendiente: no entra como mano ni resta rivales;
    # sus 5 cartas salen del mazo como muertas.
    assert visto["hands"] == [hero]
    assert visto["kwargs"]["unknown_opponents"] == 3
    assert tuple(visto["kwargs"]["dead_cards"]) == socio


def test_dos_companeros_uno_activo_uno_foldeado():
    visto, fake = _captura()
    hero = ("As", "Ks", "Qs", "Js", "Ts")
    s1 = ("Ac", "Kc", "Qc", "Jc", "Tc")
    s2 = ("Ad", "Kd", "Qd", "Jd", "Td")
    equity_call_with_team(
        fake,
        [hero],
        partner_hands=(s1, s2),
        partner_actives=(True, False),
        dead_only=True,
        unknown_opponents=4,
        num_simulations=10,
    )
    assert visto["hands"] == [hero, s1]
    assert visto["kwargs"]["unknown_opponents"] == 3
    assert tuple(visto["kwargs"]["dead_cards"]) == s2


def test_sin_companeros_la_llamada_es_intacta():
    visto, fake = _captura()
    hero = ("As", "Ks", "Qs", "Js", "Ts")
    equity_call_with_team(
        fake,
        [hero],
        partner_hands=(),
        partner_actives=(),
        dead_only=True,
        unknown_opponents=2,
        num_simulations=10,
    )
    assert visto["hands"] == [hero]
    assert visto["kwargs"]["unknown_opponents"] == 2
    assert "dead_cards" not in visto["kwargs"]


# ---------------------------------------------------------------------------
# La coordinación SÍ actúa cuando el patrón medido aparece
# ---------------------------------------------------------------------------


def test_coordinacion_cede_la_tercia_menor():
    from types import SimpleNamespace

    from plo6_engine.brain import Action, Decision
    from plo6_engine.cards import as_cards

    seat = TeamTournamentSeat(
        model="C2_BASE",
        policy=model_policy("C2_BASE"),
        decision_simulations=10,
        coord_simulations=400,
    )
    # Board Kc 7s 2d: el héroe trae tercia de 7 (la menor) y el
    # compañero tercia de K (la mayor) — el patrón COLISION de
    # tercias del estudio: cede la menor.
    hero = as_cards(["7h", "7d", "As", "3c", "4d"])
    partner = as_cards(["Kh", "Kd", "5c", "6s", "8h"])
    rival = as_cards(["Qh", "Qd", "9c", "Td", "3s"])
    ctx = SimpleNamespace(
        hand_no=0,
        holes=[hero, partner, (), rival, (), ()],
        in_hand=[True, True, False, True, False, False],
        folded=[False, False, True, False, True, True],
        order=[0, 1, 3],
        board=as_cards(["Kc", "7s", "2d"]),
        current_bet=100,
        street_contrib=[0, 0, 0, 100, 0, 0],
    )
    view = SimpleNamespace(
        ctx=ctx, seat=0, street_index=1,
        tournament=SimpleNamespace(seed=123),
    )
    out = seat._coordinate(view, Decision(Action.CALL, 2.0, {}))
    assert out.action == Action.FOLD
    assert seat.stats["coord_yields"] == 1
    assert seat.stats["coord_changed"] == 1


# ---------------------------------------------------------------------------
# Identidad sin compañeros y mini-SNG con el equipo encendido
# ---------------------------------------------------------------------------


def _mini_sng(seat0, seed=99):
    seats = [seat0] + [
        _ppl_seat("MTT-SNGplo5", seed * 100 + s) for s in range(1, 6)
    ]
    t = Tournament(
        seats,
        seed=seed,
        start_stack=200,
        levels=FAST_LEVELS,
        hands_per_level=5,
        check_invariants=True,
    )
    return t.run()


def test_sin_companeros_identidad_contra_asiento_pelado():
    policy = PROFILES["EQUILIBRADO"]
    solo = TeamTournamentSeat(
        model="EQUILIBRADO",
        policy=policy,
        team_seats=(0,),
        decision_simulations=10,
        coord_simulations=50,
    )
    pelado = TournamentBrainSeat(policy=policy, decision_simulations=10)
    r1 = _mini_sng(solo)
    r2 = _mini_sng(pelado)
    assert r1.hands_played == r2.hands_played
    assert [s.prize for s in r1.seats] == [s.prize for s in r2.seats]
    assert solo.stats["partner_decisions"] == 0
    assert solo.stats["coord_changed"] == 0


def test_mini_sng_equipo_encendido_ve_a_los_companeros():
    trio = ("C2_BASE", "C2_SUELTO", "C2_MUY_SUELTO")
    seats = []
    team_objs = []
    for m in trio:
        s = TeamTournamentSeat(
            model=m,
            policy=model_policy(m),
            decision_simulations=10,
            coord_simulations=50,
        )
        seats.append(s)
        team_objs.append(s)
    seats += [_ppl_seat("MTT-SNGplo5", 7 * 100 + s) for s in range(3, 6)]
    t = Tournament(
        seats,
        seed=7,
        start_stack=200,
        levels=FAST_LEVELS,
        hands_per_level=5,
        check_invariants=True,
    )
    result = t.run()
    assert result.hands_played > 0
    # Cada asiento del equipo decidió viendo al menos a un
    # compañero en alguna mano, y los contadores de
    # coordinación existen (la capa está cableada).
    for s in team_objs:
        assert s.stats["decisions"] > 0
        assert s.stats["partner_decisions"] > 0
        assert s.stats["coord_views"] >= 0
    # Conservación de premios: la bolsa completa se reparte.
    assert sum(s.prize for s in result.seats) == 600.0
    assert trio_key(trio) == "C2_BASE+C2_MUY_SUELTO+C2_SUELTO"


def test_autopsia_consistente_con_los_registros():
    trio = ("SEGURO", "EQUILIBRADO", "AGRESIVO")
    seats = [
        TeamTournamentSeat(
            model=m,
            policy=model_policy(m),
            decision_simulations=10,
            coord_simulations=50,
        )
        for m in trio
    ]
    seats += [_ppl_seat("MTT-SNGplo5", 3 * 100 + s) for s in range(3, 6)]
    t = ObservedTournament(
        seats,
        seed=3,
        start_stack=200,
        levels=FAST_LEVELS,
        hands_per_level=5,
        check_invariants=True,
    )
    t.run()
    assert t.hand_records, "el observador no registró manos"
    aut = build_autopsy(t.hand_records, trio)
    eq = aut["equipo"]
    # La inversión por calle suma la inversión total, y el neto
    # por calle y por fase suma el neto total del equipo.
    inv_calles = sum(v["invested"] for v in eq["por_calle"].values())
    net_calles = sum(v["net"] for v in eq["por_calle"].values())
    net_fases = sum(v["net"] for v in eq["por_fase"].values())
    assert inv_calles == eq["invested"]
    assert net_calles == eq["net"]
    assert net_fases == eq["net"]
    assert eq["recovered"] == eq["net"] + eq["invested"]
    assert eq["recovered"] >= 0
    # Por asiento: la suma de los tres asientos es el equipo.
    per = aut["por_asiento"]
    assert sum(per[str(s)]["net"] for s in (0, 1, 2)) == eq["net"]
    assert sum(per[str(s)]["invested"] for s in (0, 1, 2)) == eq["invested"]
    # Cada registro de asiento cuadra por calle.
    for hr in t.hand_records:
        for srec in hr["seats"].values():
            assert sum(srec["invested_street"]) == srec["invested"]
            assert srec["recovered"] == srec["net"] + srec["invested"]
