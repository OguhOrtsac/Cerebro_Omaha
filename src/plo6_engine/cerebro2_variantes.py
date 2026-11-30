"""Variantes de SOLTURA de CEREBRO_2 (barrido §22, orden del
Ingeniero 2026-11-09 22:48: «irle moviendo a los stacks,
quizá a veces hacer más suelto a nuestro nuevo cerebro y
ver si ese riesgo hace ganar más»).

Módulo PROPIO de la misión de soltura: NO modifica
``db_brains.py`` ni ``brain.py``. La base es la FOTO
LITERAL de campos de CEREBRO_2 (la foto de CEREBRO_1 +
``db_read_classes=True``), copiada aquí para que ningún
movimiento de otra cuadrilla (corrección F-1) mueva el
control a mitad del barrido. Al importar se VERIFICA que
la foto coincide campo a campo con el ``CEREBRO_2``
registrado en ``db_brains`` en este momento; si difiere,
este módulo truena en vez de correr con otra base.

Las marchas usan SOLO perillas existentes de ``Policy``.
Anclas medidas de la familia (§11.3, valores absolutos
sobre el mismo control): AMPLIO_DB — margen preflop
−0.30, piso 0.90, safety 0.03 (VPIP de calibración
50.7 %); AGRESIVO_DB — raise_min_rel 1.00,
raise_edge_rel 0.28, raise_edge 0.09, bet_min 0.55,
raise_min 0.50, tiers ((0.70,1.0),(0.55,0.80),(0,0.65))
(PFR de calibración 21.3 %). La capa de equipo queda
como en la foto (las marchas son del cerebro en equipo,
no individuos entre serios).
"""

from __future__ import annotations

import dataclasses

from .brain import Policy

# Foto literal de CEREBRO_2 al declarar el barrido
# (2026-11-09): la foto de CEREBRO_1 de db_brains.py con
# db_read_classes=True. Verificada contra el registro al
# importar (ver abajo). Actualizada el 2026-11-12 con la
# adopción firmada del Punto 2 bomba: db_quarter_stress
# pasa a 0.5 en el CEREBRO_2 registrado (ver db_brains.py).
_BASE_FIELDS: dict = {
    'safety_margin': 0.06, 'raise_edge': 0.15,
    'raise_min_equity': 0.55, 'bet_min_equity': 0.6,
    'one_sided_penalty': 0.2, 'scoop_bonus': 0.05,
    'preflop_rel_margin': -0.12, 'preflop_rel_floor': 1.02,
    'preflop_raise_rel_edge': 0.5, 'preflop_raise_min_rel': 1.15,
    'position_preflop_margin_shift': {
        'UTG': -0.45, 'MP': -0.5, 'CO': -0.55, 'BTN': -0.6,
        'SB': -0.5, 'BB': -0.3},
    'position_preflop_floor_shift': {
        'UTG': -0.05, 'MP': -0.05, 'CO': -0.08, 'BTN': -0.12,
        'SB': -0.08, 'BB': -0.05},
    'position_postflop_margin_shift': {'SB': 0.03, 'BB': 0.03},
    'raises_preflop_rel_margin_per_raise': 0.0,
    'raises_postflop_margin_per_raise': 0.0,
    'reraised_preflop_rel_margin': 0.0,
    'reraised_postflop_margin': 0.0,
    'still_to_act_preflop_rel_margin_per_player': 0.0,
    'team_call_carry': 0.0, 'team_no_expel': 0.0,
    'team_invite_fraction': None,
    'team_invite_partner_min_equity': 0.25,
    'team_invite_min_combined': 0.6,
    'team_sandwich_min_combined': None,
    'team_escalation_min_combined': 0.75,
    'team_escalation_fraction': 1.0,
    'range_discount_preflop': 0.0,
    'range_discount_postflop': 0.0,
    'range_discount_blind_extra': 0.0,
    'induce_fraction': None, 'nuts_pot_tiers': None,
    'nuts_street_fractions': None, 'protect_fraction': None,
    'protect_min_equity': 0.4, 'protect_min_opponents': 2,
    'checkraise_fraction': None, 'checkraise_min_equity': 0.7,
    'checkraise_positions': ('UTG', 'MP'),
    'db_preflop_penalty_scale': 1.0,
    'db_raises_preflop_rel_margin_per_raise': 0.0,
    'db_reraised_preflop_rel_margin': 0.0,
    'db_quarter_stress': 0.5, 'db_bomb_spr_raise_shift': 0.0,
    'db_strong_stress': 0.0,
    'db_strong_partner_attenuation': 0.0,
    'db_strong_components': 'ambos', 'db_range_alpha': 0.0,
    'db_range_strength_mode': 'max',
    'db_partner_protection': 0.0, 'db_read_classes': True,
    'sizing_tiers': ((0.75, 1.0), (0.65, 0.75), (0.0, 0.5)),
}

C2_BASE: Policy = Policy(**_BASE_FIELDS)


def _check_foto() -> None:
    """La foto local debe ser HOY el CEREBRO_2 registrado."""
    from .db_brains import CEREBRO_2

    mine = dataclasses.asdict(C2_BASE)
    theirs = dataclasses.asdict(CEREBRO_2)
    if mine != theirs:
        diff = {k: (mine.get(k), theirs.get(k))
                for k in set(mine) | set(theirs)
                if mine.get(k) != theirs.get(k)}
        raise RuntimeError(
            f"La foto de cerebro2_variantes difiere del "
            f"CEREBRO_2 registrado en: {diff}")


_check_foto()

# --- Marcha 1: C2_SUELTO ---------------------------------
# Mitad de camino del control hacia las anclas de la
# familia: entrada tipo AMPLIO interpolada, presión tipo
# AGRESIVO interpolada, defensa y disparidad interpoladas.
_SUELTO: dict = {
    'preflop_rel_margin': -0.21,      # −0.12 → ancla −0.30
    'preflop_rel_floor': 0.96,        # 1.02 → ancla 0.90
    'preflop_raise_rel_edge': 0.39,   # 0.50 → ancla 0.28
    'preflop_raise_min_rel': 1.07,    # 1.15 → ancla 1.00
    'safety_margin': 0.045,           # 0.06 → ancla 0.03
    'raise_edge': 0.12,               # 0.15 → ancla 0.09
    'raise_min_equity': 0.525,        # 0.55 → ancla 0.50
    'bet_min_equity': 0.575,          # 0.60 → ancla 0.55
    'one_sided_penalty': 0.175,       # 0.20 → ancla 0.15
    'sizing_tiers': ((0.72, 1.0), (0.60, 0.78), (0.0, 0.58)),
}

# --- Marcha 2: C2_MUY_SUELTO -----------------------------
# Sobre las anclas medidas de la familia (AMPLIO en
# entrada/defensa/disparidad; AGRESIVO en presión y
# tamaños). No más allá: dos marchas = el extremo medido
# de la familia, no territorio sin mapa.
_MUY_SUELTO: dict = {
    'preflop_rel_margin': -0.30,
    'preflop_rel_floor': 0.90,
    'preflop_raise_rel_edge': 0.28,
    'preflop_raise_min_rel': 1.00,
    'safety_margin': 0.03,
    'raise_edge': 0.09,
    'raise_min_equity': 0.50,
    'bet_min_equity': 0.55,
    'one_sided_penalty': 0.15,
    'sizing_tiers': ((0.70, 1.0), (0.55, 0.80), (0.0, 0.65)),
}

C2_SUELTO: Policy = dataclasses.replace(C2_BASE, **_SUELTO)
C2_MUY_SUELTO: Policy = dataclasses.replace(
    C2_BASE, **_MUY_SUELTO)

GEARS: dict[str, Policy] = {
    "C2_BASE": C2_BASE,
    "C2_SUELTO": C2_SUELTO,
    "C2_MUY_SUELTO": C2_MUY_SUELTO,
}

GEAR_KNOBS: dict[str, dict] = {
    "C2_BASE": {},
    "C2_SUELTO": _SUELTO,
    "C2_MUY_SUELTO": _MUY_SUELTO,
}
