"""Políticas de laboratorio de Hold'em: candidatas medibles SIN
tocar ``holdem_brain.py``.

El cerebro de Hold'em acepta una política explícita
(``decide_holdem(state, policy=...)``) y la política explícita manda
sobre el perfil. Este módulo es la fábrica de candidatas del
laboratorio de mejora (docs/holdem_mejora.md): cada nombre devuelve
una ``HoldemPolicy`` NUEVA (la clase es inmutable; los dicts de
posición se copian) construida por composición sobre la v1.

Regla del laboratorio: aquí viven las candidatas; ninguna es un
default. La adopción la decide el Ingeniero con el reporte del
banco pareado (vara: z ≥ +1.5 Y |Δ| ≥ 2 bb/100 en cribado).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Callable

from .holdem_brain import HoldemPolicy, get_holdem_profile

#: Desplazamientos preflop que la v1 trae PRESTADOS de Omaha
#: (paquete V2 de docs/posicion.md, vía la Policy de Omaha). Se
#: declaran aquí para que las candidatas los referencien sin
#: importar el cerebro de Omaha.
OMAHA_MARGIN_SHIFT: dict[str, float] = {
    "UTG": -0.45,
    "MP": -0.50,
    "CO": -0.55,
    "BTN": -0.60,
    "SB": -0.50,
    "BB": -0.30,
}
OMAHA_FLOOR_SHIFT: dict[str, float] = {
    "UTG": -0.05,
    "MP": -0.05,
    "CO": -0.08,
    "BTN": -0.12,
    "SB": -0.08,
    "BB": -0.05,
}


def base_equilibrado() -> HoldemPolicy:
    """La v1 tal cual: EQUILIBRADO con los desplazamientos de Omaha."""
    return HoldemPolicy()


def sin_desplazamientos() -> HoldemPolicy:
    """EQUILIBRADO con los tres dicts de posición vacíos: aísla el
    efecto total del paquete prestado de Omaha."""
    return replace(
        HoldemPolicy(),
        position_preflop_margin_shift={},
        position_preflop_floor_shift={},
        position_postflop_margin_shift={},
    )


def desplazamientos_escala(factor: float) -> Callable[[], HoldemPolicy]:
    """EQUILIBRADO con los desplazamientos de Omaha escalados por
    ``factor`` (0.5 = la mitad de sueltos, 0.25 = un cuarto)."""

    def build() -> HoldemPolicy:
        return replace(
            HoldemPolicy(),
            position_preflop_margin_shift={
                k: round(v * factor, 4) for k, v in OMAHA_MARGIN_SHIFT.items()
            },
            position_preflop_floor_shift={
                k: round(v * factor, 4) for k, v in OMAHA_FLOOR_SHIFT.items()
            },
        )

    return build


def margen_postflop(valor: float) -> Callable[[], HoldemPolicy]:
    """EQUILIBRADO con otro ``safety_margin`` postflop (base: 0.03).

    Fase 1: el cubo de showdown pierde a −860 bb/100 — el héroe paga
    hasta el final con equity-vs-aleatorios sobreestimada. Exigir
    más colchón sobre las pot odds es la candidata directa.
    """

    def build() -> HoldemPolicy:
        return replace(HoldemPolicy(), safety_margin=valor)

    return build


def ciegas_duras() -> HoldemPolicy:
    """EQUILIBRADO con la defensa de ciegas endurecida.

    Fase 1: SB/BB pierden ~66–68 bb/100 por encima del coste de
    postear y retirarse siempre. Se sube el desplazamiento de
    margen y de piso preflop de SB (+0.10) y BB (+0.08) sobre los
    valores por defecto reales de la política (leídos de la propia
    instancia, no de una copia).
    """
    base = HoldemPolicy()
    margin = dict(base.position_preflop_margin_shift)
    floor = dict(base.position_preflop_floor_shift)
    margin["SB"] = margin.get("SB", 0.0) + 0.10
    margin["BB"] = margin.get("BB", 0.0) + 0.08
    floor["SB"] = floor.get("SB", 0.0) + 0.10
    floor["BB"] = floor.get("BB", 0.0) + 0.08
    return replace(
        base, position_preflop_margin_shift=margin, position_preflop_floor_shift=floor
    )


def combinada_x050_m008() -> HoldemPolicy:
    """Desplazamientos a la mitad + margen postflop 0.08."""
    return replace(desplazamientos_escala(0.5)(), safety_margin=0.08)


def vivo(nombre: str) -> HoldemPolicy:
    """El perfil VIVO tal cual está en ``HOLDEM_PROFILES`` (con F2
    0.20 adoptado). Es el brazo base del banco de autopsia Hold'em
    2026-12-14: sin tocar nada."""
    return get_holdem_profile(nombre)


def vivo_margen(nombre: str, margen: float | None = None) -> HoldemPolicy:
    """Perfil vivo con otro ``safety_margin`` postflop.

    Candidata del banco de autopsia Hold'em (2026-12-14): la
    diferencia concreta de decisión entre LAB_M012 (safety_margin
    0.12, sin F2) y los perfiles vivos (0.03–0.05, con F2 0.20) es
    el margen; la candidata lo aplica a cada perfil vivo SIN tocar
    F2 ni ningún otro parámetro del perfil.

    ``margen=None`` (default) devuelve el perfil vivo intacto:
    identidad exacta con lo que hoy juega. Solo con un valor
    explícito nace la candidata.
    """
    perfil = get_holdem_profile(nombre)
    if margen is None:
        return perfil
    return replace(perfil, safety_margin=float(margen))


def margen012_desc_stack() -> HoldemPolicy:
    """MARGEN_POSTFLOP_012 + descuento por compromiso de stack (F2).

    La corrección de la autopsia de showdown (2026-12-08): al
    comprometer ≥ 50 % de lo que queda detrás, la equity se
    descuenta 0.20 antes de las puertas. Todo lo demás, idéntico
    a MARGEN_POSTFLOP_012.
    """
    return replace(
        margen_postflop(0.12)(),
        stack_commit_frac=0.5,
        stack_commit_equity_discount=0.20,
    )


#: Registro de políticas inyectables por nombre (lo consume
#: benchmarks/run_holdem_lab.py --hero).
POLICIES: dict[str, Callable[[], HoldemPolicy]] = {
    "EQUILIBRADO": base_equilibrado,
    "SEGURO": lambda: get_holdem_profile("SEGURO"),
    "AGRESIVO": lambda: get_holdem_profile("AGRESIVO"),
    "SIN_DESPLAZAMIENTOS": sin_desplazamientos,
    "DESPLAZAMIENTOS_X050": desplazamientos_escala(0.5),
    "DESPLAZAMIENTOS_X025": desplazamientos_escala(0.25),
    "MARGEN_POSTFLOP_008": margen_postflop(0.08),
    "MARGEN_POSTFLOP_012": margen_postflop(0.12),
    "MARGEN_POSTFLOP_016": margen_postflop(0.16),
    "CIEGAS_DURAS": ciegas_duras,
    "COMBINADA_X050_M008": combinada_x050_m008,
    "MARGEN_POSTFLOP_012_DESCSTACK": margen012_desc_stack,
    # Banco de autopsia Hold'em 2026-12-14: brazos vivos y vivos
    # con el margen de m012 (0.12), F2 intacto en ambos.
    "VIVO_SEGURO": lambda: vivo("SEGURO"),
    "VIVO_EQUILIBRADO": lambda: vivo("EQUILIBRADO"),
    "VIVO_AGRESIVO": lambda: vivo("AGRESIVO"),
    "VIVO_SEGURO_M012": lambda: vivo_margen("SEGURO", 0.12),
    "VIVO_EQUILIBRADO_M012": lambda: vivo_margen("EQUILIBRADO", 0.12),
    "VIVO_AGRESIVO_M012": lambda: vivo_margen("AGRESIVO", 0.12),
}


def get_lab_policy(name: str) -> HoldemPolicy:
    """Instancia fresca de la política de laboratorio ``name``."""
    key = str(name).strip().upper()
    try:
        return POLICIES[key]()
    except KeyError:
        raise ValueError(
            f"Política de laboratorio desconocida: {name!r}. "
            f"Válidas: {', '.join(sorted(POLICIES))}"
        ) from None
