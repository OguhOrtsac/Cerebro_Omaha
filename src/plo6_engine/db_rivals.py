"""Familia de rivales de DOBLE BOARD: jugadores fuertes con estilo.

Orden del Ingeniero (2026-11-08, con su corrección de las 21:58):
en doble board solo habíamos jugado contra nuestros propios
temperamentos — la misma arquitectura con otras perillas — y
contra clones todo filo se anula por simetría. La familia de
este módulo es un CAMPO REALISTA de PLO6 doble board: cuatro
jugadores COMPETENTES, cada uno con preferencias estratégicas
distintas a las nuestras. NO son cerebros con errores
implantados: comparten con el control el mismo motor de equity
exacta contra manos aleatorias y las mismas puertas; difieren
SOLO en perillas de preferencia declaradas (qué manos entran,
cuánto se defiende, cuánto se pondera un board contra el otro,
con qué fuerza se apuesta). Si una preferencia cuesta equity,
el costo es la consecuencia declarada de la preferencia — y se
mide en la calibración (``benchmarks/db_rivales_estado.md``),
no se esconde.

La familia debe poder sentarse mañana en NUESTRO asiento como
cerebro alternativo creíble según la mesa (por defecto seguimos
con EQUILIBRADO): por eso cada estilo se define como lo
definiría un jugador fuerte, con su razón estratégica escrita.

Referencias de tendencia (declaradas en ``docs/plo6_doble.md``
§11): los perfiles Shanky de PLO5 como arquetipos de estilo —
NIT el más cerrado de su campo, VPIP el más suelto, FastFred el
presionante (``docs/tamanos_shanky.md``, ``docs/banco_shanky.md``)
— traducidos a doble board (el lenguaje PPL no corre con 6
cartas: se traduce la tendencia, no el código), y la literatura
de la variante: continuar exige «equity robusta en ambos
boards, o un candado (hammer-lock) en uno» (PokerCoaching /
Lee Jones); «mejor las nuts en un board y nada en el otro que
mediocre en ambos» (Upswing / Dylan Weisman); con un board
cerrado, la otra mitad es un freeroll (PLO Genius).

Mecanismo: cada rival es una ``Policy`` construida con
``dataclasses.replace`` sobre el control (el EQUILIBRADO
afinado de ``brain.PROFILES``, que queda intacto), declarando
solo sus perillas. Sin rutas nuevas en ``brain.py``. La capa
de equipo queda neutralizada en las cuatro policies
(``team_escalation_min_combined=None``; el resto de parámetros
de equipo nace inactivo en el control) y ningún rival recibe
jamás contexto de pareja: deciden solo con sus cartas y el
estado público, como manda la regla de integridad del proyecto.
Los estrés de doble board (§9.4 y §10) quedan en 0 en los
cuatro, como en el control.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from .brain import Policy, get_profile

__all__ = [
    "ROCA_DB",
    "CAZADOR_DB",
    "AMPLIO_DB",
    "AGRESIVO_DB",
    "DB_RIVAL_IDS",
    "DB_RIVALS",
    "DB_RIVAL_INFO",
    "RivalInfo",
    "db_rival_policy",
]


def _rival(**overrides) -> Policy:
    """Policy rival: el control EQUILIBRADO con la capa de equipo
    neutralizada y las perillas de preferencia del estilo."""
    base = get_profile("EQUILIBRADO")
    knobs = {"team_escalation_min_combined": None}
    knobs.update(overrides)
    return dataclasses.replace(base, **knobs)


# ---------------------------------------------------------------------------
# Los cuatro estilos
# ---------------------------------------------------------------------------

# ROCA_DB (arquetipo NIT): premium y scoop-o-nada. Entra con
# pocas manos y exige fuerza en AMBOS boards (penalización por
# disparidad 0.30, la mayor de la familia: su lectura del
# «robust equity on both boards» de la literatura). Postflop
# foldea mucho: solo continúa con posición fuerte. Es el estilo
# de menor varianza de la familia; su costo declarado es dejar
# pasar spots finos que otros estilos cobran.
ROCA_DB = _rival(
    preflop_rel_margin=0.30,
    preflop_rel_floor=1.16,
    preflop_raise_rel_edge=0.65,
    preflop_raise_min_rel=1.30,
    safety_margin=0.12,
    raise_edge=0.20,
    raise_min_equity=0.66,
    bet_min_equity=0.72,
    one_sided_penalty=0.30,
)

# CAZADOR_DB (el «hammer-lock»): persigue UN board y lo exprime.
# Su valuación pondera el board fuerte: ``one_sided_penalty``
# NEGATIVA (−0.10) convierte el ajuste en
# ajustada = promedio + 0.10 × disparidad + bono de scoop,
# es decir 0.60 × equity del board fuerte + 0.40 × la del débil
# (la aritmética exacta va en docs/plo6_doble.md §11). No es un
# error de valuación: es la ponderación declarada de un jugador
# que juega por media bote cerrada + freeroll en la otra mitad
# (el arquetipo de Weisman: las nuts en un board y nada en el
# otro valen más que mediocre en ambos), y persigue con esa
# misma lógica los colores secundarios — un color al rey en su
# board fuerte domina ese board casi como las nuts y su equity
# exacta lo cobra. Apuesta y sube su board con fuerza (puertas
# de valor bajas, tamaños grandes) y paga el precio completo a
# sabiendas (safety = la del control) cuando su board está
# cerrado. CONSECUENCIA DECLARADA: pagará spots de cuarteo que
# el control foldea; ese costo es el precio de su preferencia y
# se mide en su huella, no se le implanta como defecto.
CAZADOR_DB = _rival(
    preflop_rel_margin=-0.16,
    preflop_rel_floor=1.00,
    preflop_raise_min_rel=1.10,
    safety_margin=0.06,
    raise_edge=0.10,
    raise_min_equity=0.50,
    bet_min_equity=0.56,
    one_sided_penalty=-0.10,
    sizing_tiers=((0.70, 1.0), (0.55, 0.75), (0.0, 0.60)),
)

# AMPLIO_DB (arquetipo VPIP): juega muchas manos porque le vale
# y defiende ancho, con las puertas de VALOR del control intactas
# (apuesta y sube solo lo que el control apostaría: juega bien lo
# que juega). Su amplitud vive en la entrada (margen y piso
# preflop bajos) y en la defensa (safety 0.03). Penalización
# 0.15: algo más tolerante con las manos de un board, parte de
# jugar más manos. Su costo declarado: paga más continuaciones
# finas que el resto de la familia.
AMPLIO_DB = _rival(
    preflop_rel_margin=-0.30,
    preflop_rel_floor=0.90,
    preflop_raise_rel_edge=0.45,
    preflop_raise_min_rel=1.08,
    safety_margin=0.03,
    raise_edge=0.15,
    raise_min_equity=0.55,
    bet_min_equity=0.60,
    one_sided_penalty=0.15,
)

# AGRESIVO_DB (arquetipo FastFred): presión constante. Entra
# suelto, sube preflop más que nadie (raise_min_rel 1.00) y
# postflop apuesta/sube ligero y grande: bet_min 0.55 y
# raise_min 0.50 son su farol declarado — el cerebro no tiene
# otra puerta de farol que apostar por debajo de la puerta de
# valor del control — y sus tiers apuestan más fracción del
# bote a igual equity. Paga MENOS que AMPLIO (safety 0.05 y
# preflop más selectivo que él): su dinero entra atacando, no
# defendiendo. Su costo declarado: varianza — construye botes
# grandes con manos que el control pasaría.
AGRESIVO_DB = _rival(
    preflop_rel_margin=-0.26,
    preflop_rel_floor=0.93,
    preflop_raise_rel_edge=0.28,
    preflop_raise_min_rel=1.00,
    safety_margin=0.05,
    raise_edge=0.09,
    raise_min_equity=0.50,
    bet_min_equity=0.55,
    sizing_tiers=((0.70, 1.0), (0.55, 0.80), (0.0, 0.65)),
)


@dataclass(frozen=True)
class RivalInfo:
    """El estilo declarado de un rival: de dónde viene y qué prefiere."""

    id: str
    name: str
    archetype: str  # referencia de estilo (Shanky / literatura)
    style: str  # la preferencia, en una frase auditable


DB_RIVALS: dict[str, Policy] = {
    "ROCA_DB": ROCA_DB,
    "CAZADOR_DB": CAZADOR_DB,
    "AMPLIO_DB": AMPLIO_DB,
    "AGRESIVO_DB": AGRESIVO_DB,
}

DB_RIVAL_INFO: dict[str, RivalInfo] = {
    "ROCA_DB": RivalInfo(
        "ROCA_DB",
        "Roca DB",
        "NIT (Shanky PLO5): el más cerrado de su campo",
        "Premium y scoop-o-nada: entra poco y exige fuerza en "
        "ambos boards; foldea mucho postflop.",
    ),
    "CAZADOR_DB": RivalInfo(
        "CAZADOR_DB",
        "Cazador DB",
        "El «hammer-lock» de la literatura de doble board "
        "(Weisman/Jones): un board cerrado + freeroll",
        "Pondera 0.60 su board fuerte y 0.40 el débil, persigue "
        "colores secundarios en su board y lo exprime apostando; "
        "acepta el cuarteo como precio declarado.",
    ),
    "AMPLIO_DB": RivalInfo(
        "AMPLIO_DB",
        "Amplio DB",
        "VPIP (Shanky PLO5): el más suelto de su campo",
        "Juega muchas manos y defiende ancho, con las puertas "
        "de valor del control intactas.",
    ),
    "AGRESIVO_DB": RivalInfo(
        "AGRESIVO_DB",
        "Agresivo DB",
        "FastFred (Shanky PLO5): el presionante de su campo",
        "Sube y apuesta ligero y grande, preflop y postflop; "
        "su dinero entra atacando, no defendiendo.",
    ),
}

DB_RIVAL_IDS = tuple(DB_RIVALS)


def db_rival_policy(rival_id: str) -> Policy:
    """La Policy de un rival de la familia, por su id."""
    key = str(rival_id).strip().upper()
    try:
        return DB_RIVALS[key]
    except KeyError:
        raise ValueError(
            f"Rival de doble board desconocido: {rival_id!r}. "
            f"Válidos: {', '.join(DB_RIVAL_IDS)}"
        ) from None
