"""Disciplina de semillas para bancos pareados (A-186).

Una semilla de medición debe depender solo de la identidad del
experimento y del spot: semilla base, mano, calle, asiento y ordinal
de decisión de ESE asiento en ESA calle. Nunca de cuántas acciones,
decisiones o sorteos ocurrieron antes en el bloque. Si un candidato
cambia una mano, las manos no afectadas reciben exactamente el mismo
ruido en ambos brazos.

El mezclado usa BLAKE2b sobre una representación estable de las
partes, con dominio explícito para que mazo, cerebro, perfil y capas
auxiliares no compartan corriente. No se usa ``hash()`` de Python:
su resultado para texto varía entre procesos.
"""

from __future__ import annotations

import hashlib
from typing import Hashable

_MODULO = 2**31 - 1


def mezclar_semilla(base: object, *partes: object, dominio: str) -> int:
    """Semilla pura y estable de ``base`` + identidad completa."""
    texto = "\x1f".join(
        [str(dominio), repr(base), *(repr(parte) for parte in partes)]
    )
    digest = hashlib.blake2b(texto.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % _MODULO


def semilla_decision(
    base: object,
    mano: object,
    calle: object,
    asiento: object,
    ordinal: int,
    *,
    dominio: str = "decision",
) -> int:
    """Semilla de una decisión identificada sin historia del bloque."""
    return mezclar_semilla(
        base, mano, calle, asiento, int(ordinal), dominio=dominio
    )


def semilla_perfil_mano(
    base: object, mano: object, asiento: object = -1,
    *, dominio: str = "perfil-mano",
) -> int:
    """Semilla con la que se resiembra el RNG de un perfil por mano."""
    return mezclar_semilla(base, mano, asiento, dominio=dominio)


def semilla_desde_vista(base: object, vista: object, *, dominio: str) -> int:
    """Semilla pura desde la identidad que una mesa pone en su vista.

    Las vistas históricas sin ``hand_no``/``decision_ordinal`` caen a
    0; las mesas de banco actuales siempre los rellenan.
    """
    return semilla_decision(
        base,
        getattr(vista, "hand_no", 0),
        getattr(vista, "street", 0),
        getattr(vista, "seat", -1),
        int(getattr(vista, "decision_ordinal", 0)),
        dominio=dominio,
    )


class OrdinalesDecision:
    """Ordinal local por (mano, calle, asiento), jamás global.

    El contador de un asiento/calle solo avanza cuando ese mismo
    asiento vuelve a decidir en esa misma calle y mano. Cambiar el
    número de acciones de otra mano, calle o asiento no lo mueve.
    """

    def __init__(self) -> None:
        self._conteos: dict[tuple[Hashable, Hashable, Hashable], int] = {}

    def nueva_mano(self) -> None:
        self._conteos.clear()

    def siguiente(self, mano: Hashable, calle: Hashable,
                  asiento: Hashable) -> int:
        clave = (mano, calle, asiento)
        ordinal = self._conteos.get(clave, 0)
        self._conteos[clave] = ordinal + 1
        return ordinal
