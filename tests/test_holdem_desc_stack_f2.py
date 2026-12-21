"""Tests de la perilla de descuento por compromiso de stack (F2).

La perilla (``stack_commit_equity_discount``) nace en 0.0 en
``HoldemPolicy``: con ese valor la decisión debe ser IDÉNTICA a la
de siempre en cualquier estado (la rama ni se evalúa). Encendida,
solo muerde cuando igualar compromete ≥ ``stack_commit_frac`` de
lo que le queda detrás al héroe.
"""

from dataclasses import replace

from plo6_engine.brain import Action
from plo6_engine.holdem_brain import (
    HOLDEM_PROFILES,
    HoldemDecisionState,
    HoldemPolicy,
    decide_holdem,
)
from plo6_engine.holdem_lab_policies import get_lab_policy


def _state(**kwargs):
    base = dict(
        hand=("Ac", "Kd"),
        num_opponents=1,
        pot=60.0,
        to_call=90.0,
        hero_stack=100.0,
        board=("Kc", "7d", "2h", "9s"),
    )
    base.update(kwargs)
    return HoldemDecisionState(**base)


def test_identidad_con_descuento_en_cero():
    """Default (0.0) vs m012: mismas decisiones en una batería."""
    base = get_lab_policy("MARGEN_POSTFLOP_012")
    states = [
        _state(),
        _state(hand=("As", "Ah"), to_call=100.0, board=()),
        _state(hand=("7c", "2d"), pot=10.0, to_call=5.0, hero_stack=50.0,
               board=("Kh", "8s", "4c")),
        _state(hand=("Ac", "Kc"), pot=60.0, to_call=60.0, hero_stack=60.0,
               board=("Qc", "Jd", "4h", "9s", "2d")),
        _state(hand=("9s", "8s"), pot=30.0, to_call=0.0, hero_stack=80.0,
               board=("7s", "6h", "2s")),
    ]
    for st in states:
        d1 = decide_holdem(st, num_simulations=400, seed=11, policy=base)
        d2 = decide_holdem(
            st,
            num_simulations=400,
            seed=11,
            policy=replace(base, stack_commit_equity_discount=0.0),
        )
        assert d1.action == d2.action
        assert d1.amount == d2.amount
        assert d2.explanation["stack_commit_applied"] is False


def test_descuento_voltea_call_de_stack_a_fold():
    """Par máximo con kicker máximo en el turn ante una apuesta de
    casi todo el stack: la equity contra aleatorios (0.888) paga sin
    descuento; descontada 0.20 se retira — el rango que apuesta el
    stack no es aleatorio."""
    st = _state()
    sin = decide_holdem(
        st, num_simulations=2000, seed=3, policy=get_lab_policy("MARGEN_POSTFLOP_012")
    )
    con = decide_holdem(
        st,
        num_simulations=2000,
        seed=3,
        policy=get_lab_policy("MARGEN_POSTFLOP_012_DESCSTACK"),
    )
    assert sin.action in (Action.CALL, Action.RAISE)
    assert con.action == Action.FOLD
    assert con.explanation["stack_commit_applied"] is True


def test_descuento_no_muerde_apuesta_chica():
    """Si la igualada es chica frente al resto, la perilla no actúa
    aunque esté encendida."""
    st = _state(to_call=10.0, pot=30.0)
    con = decide_holdem(
        st,
        num_simulations=800,
        seed=3,
        policy=get_lab_policy("MARGEN_POSTFLOP_012_DESCSTACK"),
    )
    assert con.explanation["stack_commit_applied"] is False


def test_politica_default_es_identidad():
    p = HoldemPolicy()
    assert p.stack_commit_equity_discount == 0.0


def test_perfiles_vivos_llevan_f2_encendido():
    """Adopción 2026-12-13 (docs/adopciones_2026-12-13.md): la
    ruta viva de Hold'em son los perfiles, y los tres llevan el
    descuento en 0.20; la clase sigue en 0.0 para el laboratorio."""
    for nombre, perfil in HOLDEM_PROFILES.items():
        assert perfil.stack_commit_equity_discount == 0.20, nombre
