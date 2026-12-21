"""Tests de la candidata del banco de autopsia Hold'em (2026-12-14).

Diagnóstico (docs/banco_autopsia_holdem_resultado.md): la
diferencia concreta entre LAB_M012 y los perfiles vivos es el
``safety_margin`` postflop (0.12 contra 0.03–0.05). La candidata
``vivo_margen(nombre, 0.12)`` aplica ese margen a cada perfil vivo
sin tocar F2 (0.20) ni ningún otro parámetro.

Identidad: con ``margen=None`` (el default), la fábrica devuelve
el perfil vivo intacto — las decisiones deben ser idénticas a las
del perfil vivo en una batería de estados.
"""

import dataclasses

from plo6_engine.holdem_brain import (
    HOLDEM_PROFILES,
    HoldemDecisionState,
    decide_holdem,
)
from plo6_engine.holdem_lab_policies import get_lab_policy, vivo_margen

NOMBRES = ("SEGURO", "EQUILIBRADO", "AGRESIVO")


def _states():
    base = dict(
        hand=("Ac", "Kd"), num_opponents=1, pot=60.0, to_call=90.0,
        hero_stack=100.0, board=("Kc", "7d", "2h", "9s"),
    )
    variantes = [
        {},
        dict(hand=("As", "Ah"), to_call=100.0, board=()),
        dict(hand=("7c", "2d"), pot=10.0, to_call=5.0, hero_stack=50.0,
             board=("Kh", "8s", "4c")),
        dict(hand=("Ac", "Kc"), pot=60.0, to_call=60.0, hero_stack=60.0,
             board=("Qc", "Jd", "4h", "9s", "2d")),
        dict(hand=("9s", "8s"), pot=30.0, to_call=0.0, hero_stack=80.0,
             board=("7s", "6h", "2s")),
        dict(hand=("Qh", "Jh"), pot=200.0, to_call=150.0,
             hero_stack=300.0, board=("Th", "4c", "3d", "2s", "Kd")),
    ]
    return [HoldemDecisionState(**{**base, **v}) for v in variantes]


def test_default_es_el_perfil_vivo_intacto():
    for nombre in NOMBRES:
        assert vivo_margen(nombre) == HOLDEM_PROFILES[nombre]
        assert vivo_margen(nombre, None) == HOLDEM_PROFILES[nombre]


def test_candidata_solo_cambia_safety_margin():
    for nombre in NOMBRES:
        vivo = HOLDEM_PROFILES[nombre]
        cand = vivo_margen(nombre, 0.12)
        assert cand.safety_margin == 0.12
        # F2 adoptado NO se toca.
        assert cand.stack_commit_equity_discount == 0.20
        for campo in dataclasses.fields(cand):
            if campo.name == "safety_margin":
                continue
            assert getattr(cand, campo.name) == getattr(vivo, campo.name), (
                nombre, campo.name)


def test_identidad_de_decisiones_con_default():
    for nombre in NOMBRES:
        vivo = HOLDEM_PROFILES[nombre]
        for st in _states():
            d1 = decide_holdem(st, num_simulations=400, seed=11, policy=vivo)
            d2 = decide_holdem(
                st, num_simulations=400, seed=11, policy=vivo_margen(nombre))
            assert d1.action == d2.action, (nombre, st)
            assert d1.amount == d2.amount, (nombre, st)


def test_registro_de_laboratorio():
    for nombre in NOMBRES:
        assert get_lab_policy(f"VIVO_{nombre}") == HOLDEM_PROFILES[nombre]
        cand = get_lab_policy(f"VIVO_{nombre}_M012")
        assert cand.safety_margin == 0.12
        assert cand.stack_commit_equity_discount == 0.20
