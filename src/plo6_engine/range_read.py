"""Lectura categórica del rango rival en DOBLE BOARD (v2, §16).

El diseño vive en ``docs/plo6_doble.md`` §16 (declarado antes
de medir, notas del Ingeniero §13.7–§13.8): el rango del
apostador como distribución sobre CLASES NOMBRADAS por board
— no un escalar de fuerza — actualizada por sus acciones con
la tabla de verosimilitudes ``LIKELIHOOD_V1`` de este módulo,
con la poda por bloqueadores hecha por el propio mazo (una
clase que necesita una carta muerta no se muestrea jamás) y
con el techo de la mesa de §13.8 computado sobre las mismas
clases.

Este módulo NO decide nada: estima la lectura (prior y
posterior de pares de clases), el peso de verosimilitud de
una mano muestreada del apostador y el techo de la mesa. El
componente de ``brain.decide()`` que la consume es
``Policy.db_read_classes`` (apagado por defecto).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from itertools import combinations
from typing import Sequence

from .cards import FULL_DECK, Card, CardLike, as_cards
from .evaluator import _EVALUATOR
from .nuts import _best_score_partial

# ------------------------------------------------------------------
# Taxonomía (§16.2): 16 clases por board, partición exacta por
# primera regla que aplica. El orden de esta tupla es el orden
# de fuerza declarativo para desempates de presentación, no el
# orden de la partición (que está en ``classify_board``).

ESCALERA_COLOR = "escalera_color"
POKER = "poker"
FULL = "full"
COLOR_NUTS = "color_nuts"
COLOR_SECUNDARIO = "color_secundario"
ESCALERA_NUTS = "escalera_nuts"
ESCALERA_SECUNDARIA = "escalera_secundaria"
SET_TRIO = "set_trio"
DOS_PARE = "dos_pare"
PROYECTO_COLOR_NUTS = "proyecto_color_nuts"
PROYECTO_COLOR_ALTO = "proyecto_color_alto"
PROYECTO_COLOR_SECUNDARIO = "proyecto_color_secundario"
PROYECTO_ESCALERA = "proyecto_escalera"
PAR_ALTO = "par_alto"
PAR_BAJO = "par_bajo"
AIRE = "aire"

CLASS_KEYS: tuple[str, ...] = (
    ESCALERA_COLOR,
    POKER,
    FULL,
    COLOR_NUTS,
    COLOR_SECUNDARIO,
    ESCALERA_NUTS,
    ESCALERA_SECUNDARIA,
    SET_TRIO,
    DOS_PARE,
    PROYECTO_COLOR_NUTS,
    PROYECTO_COLOR_ALTO,
    PROYECTO_COLOR_SECUNDARIO,
    PROYECTO_ESCALERA,
    PAR_ALTO,
    PAR_BAJO,
    AIRE,
)

CLASS_NAMES: dict[str, str] = {
    ESCALERA_COLOR: "escalera de color",
    POKER: "póker",
    FULL: "full",
    COLOR_NUTS: "color a las nuts",
    COLOR_SECUNDARIO: "color secundario",
    ESCALERA_NUTS: "escalera a las nuts",
    ESCALERA_SECUNDARIA: "escalera secundaria",
    SET_TRIO: "set/trío",
    DOS_PARE: "dos pares",
    PROYECTO_COLOR_NUTS: "proyecto de color a las nuts",
    PROYECTO_COLOR_ALTO: "proyecto de color alto",
    PROYECTO_COLOR_SECUNDARIO: "proyecto de color secundario",
    PROYECTO_ESCALERA: "proyecto de escalera",
    PAR_ALTO: "par alto",
    PAR_BAJO: "par bajo",
    AIRE: "aire",
}

#: Clases que pueden pagar una apuesta fuerte (techo de la
#: mesa, §16.6): hechas de set para arriba + proyectos de
#: color fuertes. Dos pares NO paga en esta definición.
PAYING_CLASSES: frozenset[str] = frozenset({
    ESCALERA_COLOR, POKER, FULL, COLOR_NUTS, COLOR_SECUNDARIO,
    ESCALERA_NUTS, ESCALERA_SECUNDARIA, SET_TRIO,
    PROYECTO_COLOR_NUTS, PROYECTO_COLOR_ALTO,
})

# ------------------------------------------------------------------
# Tabla de verosimilitudes v1 (§16.4): propensión relativa de
# que la clase, EN SU BOARD, motive la acción observada. Es un
# prior declarado del diseño — cualquier cambio es otra
# versión que se vuelve a medir entera. Piso 0.03: los faroles
# existen y nada se descarta del todo.

LIKELIHOOD_V1: dict[str, dict[str, dict[str, float]]] = {
    # kind "bet": cubetas chica / media / grande + "generica"
    # (las acciones agresivas previas, de tamaño desconocido).
    "bet": {
        ESCALERA_COLOR: {"generica": 0.90, "chica": 0.55, "media": 0.85, "grande": 1.00},
        POKER: {"generica": 0.85, "chica": 0.50, "media": 0.80, "grande": 1.00},
        FULL: {"generica": 0.85, "chica": 0.50, "media": 0.80, "grande": 0.95},
        COLOR_NUTS: {"generica": 0.85, "chica": 0.50, "media": 0.80, "grande": 0.95},
        COLOR_SECUNDARIO: {"generica": 0.60, "chica": 0.45, "media": 0.70, "grande": 0.55},
        ESCALERA_NUTS: {"generica": 0.85, "chica": 0.50, "media": 0.80, "grande": 0.90},
        ESCALERA_SECUNDARIA: {"generica": 0.55, "chica": 0.45, "media": 0.65, "grande": 0.50},
        SET_TRIO: {"generica": 0.85, "chica": 0.55, "media": 0.85, "grande": 0.95},
        DOS_PARE: {"generica": 0.45, "chica": 0.40, "media": 0.55, "grande": 0.45},
        PROYECTO_COLOR_NUTS: {"generica": 0.60, "chica": 0.45, "media": 0.65, "grande": 0.80},
        PROYECTO_COLOR_ALTO: {"generica": 0.50, "chica": 0.40, "media": 0.55, "grande": 0.65},
        PROYECTO_COLOR_SECUNDARIO: {"generica": 0.35, "chica": 0.32, "media": 0.42, "grande": 0.45},
        PROYECTO_ESCALERA: {"generica": 0.25, "chica": 0.28, "media": 0.32, "grande": 0.30},
        PAR_ALTO: {"generica": 0.22, "chica": 0.30, "media": 0.28, "grande": 0.14},
        PAR_BAJO: {"generica": 0.09, "chica": 0.14, "media": 0.11, "grande": 0.05},
        AIRE: {"generica": 0.07, "chica": 0.16, "media": 0.09, "grande": 0.11},
    },
    # kind "raise": la acción actual es una resubida.
    "raise": {
        ESCALERA_COLOR: {"chica": 0.35, "media": 0.70, "grande": 1.00},
        POKER: {"chica": 0.30, "media": 0.65, "grande": 0.95},
        FULL: {"chica": 0.30, "media": 0.60, "grande": 0.90},
        COLOR_NUTS: {"chica": 0.30, "media": 0.60, "grande": 0.90},
        COLOR_SECUNDARIO: {"chica": 0.20, "media": 0.40, "grande": 0.35},
        ESCALERA_NUTS: {"chica": 0.30, "media": 0.60, "grande": 0.85},
        ESCALERA_SECUNDARIA: {"chica": 0.20, "media": 0.40, "grande": 0.30},
        SET_TRIO: {"chica": 0.35, "media": 0.70, "grande": 0.95},
        DOS_PARE: {"chica": 0.15, "media": 0.30, "grande": 0.25},
        PROYECTO_COLOR_NUTS: {"chica": 0.25, "media": 0.45, "grande": 0.65},
        PROYECTO_COLOR_ALTO: {"chica": 0.18, "media": 0.35, "grande": 0.45},
        PROYECTO_COLOR_SECUNDARIO: {"chica": 0.12, "media": 0.22, "grande": 0.28},
        PROYECTO_ESCALERA: {"chica": 0.08, "media": 0.15, "grande": 0.15},
        PAR_ALTO: {"chica": 0.06, "media": 0.08, "grande": 0.05},
        PAR_BAJO: {"chica": 0.03, "media": 0.03, "grande": 0.03},
        AIRE: {"chica": 0.05, "media": 0.04, "grande": 0.05},
    },
}

SIZE_BUCKETS: tuple[str, ...] = ("chica", "media", "grande")

# ------------------------------------------------------------------
# Tablas v2 (§19.2, corrección F-1): la v1 corregida contra
# la población MEDIDA de la captura de calibración (bloque 0
# de la serie 810000, 496 eventos), nunca un prior:
# ``v2_calle[calle][kind][clase][cubeta] = clip(T1 · ρ_calle,
# 0.03, 1.0)`` y ``v2 = clip(T1 · ρ_calle · τ_tamaño, 0.03,
# 1.0)`` con τ solo en la acción actual (la columna
# «genérica» recibe solo ρ). Método y encogimiento (K = 100)
# declarados en §19.2; el ajuste vive en
# ``benchmarks/fit_db_read_v2.py`` y su informe en
# ``benchmarks/db_f1/fit_v2.json``. Los literales se pegan
# bajo este comentario cuando el ajuste corre; mientras
# tanto son None y pedir una tabla v2 es un error explícito,
# jamás una tabla inventada.

# Literales del ajuste de 2026-11-09 (bloque 0, serie
# 810000; informe en benchmarks/db_f1/fit_v2.json).
LIKELIHOOD_V2_CALLE = {'flop': {'bet': {'escalera_color': {'generica': 0.3444, 'chica': 0.2105, 'media': 0.3253, 'grande': 0.3827}, 'poker': {'generica': 1.0, 'chica': 0.7472, 'media': 1.0, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 0.778, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.3328, 'chica': 0.1958, 'media': 0.3133, 'grande': 0.372}, 'color_secundario': {'generica': 1.0, 'chica': 0.7983, 'media': 1.0, 'grande': 0.9757}, 'escalera_nuts': {'generica': 1.0, 'chica': 0.708, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.8804, 'chica': 0.7204, 'media': 1.0, 'grande': 0.8004}, 'set_trio': {'generica': 1.0, 'chica': 0.7112, 'media': 1.0, 'grande': 1.0}, 'dos_pare': {'generica': 0.4239, 'chica': 0.3768, 'media': 0.5181, 'grande': 0.4239}, 'proyecto_color_nuts': {'generica': 0.6091, 'chica': 0.4568, 'media': 0.6599, 'grande': 0.8122}, 'proyecto_color_alto': {'generica': 0.7702, 'chica': 0.6161, 'media': 0.8472, 'grande': 1.0}, 'proyecto_color_secundario': {'generica': 0.2338, 'chica': 0.2137, 'media': 0.2805, 'grande': 0.3005}, 'proyecto_escalera': {'generica': 0.154, 'chica': 0.1725, 'media': 0.1971, 'grande': 0.1848}, 'par_alto': {'generica': 0.141, 'chica': 0.1922, 'media': 0.1794, 'grande': 0.0897}, 'par_bajo': {'generica': 0.03, 'chica': 0.0302, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 0.1339, 'media': 0.2679, 'grande': 0.3827}, 'poker': {'chica': 0.4483, 'media': 0.9713, 'grande': 1.0}, 'full': {'chica': 0.4668, 'media': 0.9336, 'grande': 1.0}, 'color_nuts': {'chica': 0.1175, 'media': 0.2349, 'grande': 0.3524}, 'color_secundario': {'chica': 0.3548, 'media': 0.7096, 'grande': 0.6209}, 'escalera_nuts': {'chica': 0.4248, 'media': 0.8496, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.3202, 'media': 0.6403, 'grande': 0.4802}, 'set_trio': {'chica': 0.4526, 'media': 0.9052, 'grande': 1.0}, 'dos_pare': {'chica': 0.1413, 'media': 0.2826, 'grande': 0.2355}, 'proyecto_color_nuts': {'chica': 0.2538, 'media': 0.4568, 'grande': 0.6599}, 'proyecto_color_alto': {'chica': 0.2773, 'media': 0.5391, 'grande': 0.6931}, 'proyecto_color_secundario': {'chica': 0.0801, 'media': 0.1469, 'grande': 0.187}, 'proyecto_escalera': {'chica': 0.0493, 'media': 0.0924, 'grande': 0.0924}, 'par_alto': {'chica': 0.0384, 'media': 0.0513, 'grande': 0.032}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}, 'turn': {'bet': {'escalera_color': {'generica': 0.5664, 'chica': 0.3461, 'media': 0.5349, 'grande': 0.6293}, 'poker': {'generica': 0.4969, 'chica': 0.2923, 'media': 0.4677, 'grande': 0.5846}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.9992, 'chica': 0.5878, 'media': 0.9404, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 0.9858, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.5547, 'chica': 0.4538, 'media': 0.6555, 'grande': 0.5042}, 'set_trio': {'generica': 0.9785, 'chica': 0.6332, 'media': 0.9785, 'grande': 1.0}, 'dos_pare': {'generica': 0.2613, 'chica': 0.2323, 'media': 0.3194, 'grande': 0.2613}, 'proyecto_color_nuts': {'generica': 0.1991, 'chica': 0.1493, 'media': 0.2157, 'grande': 0.2655}, 'proyecto_color_alto': {'generica': 0.2208, 'chica': 0.1767, 'media': 0.2429, 'grande': 0.2871}, 'proyecto_color_secundario': {'generica': 0.1263, 'chica': 0.1155, 'media': 0.1516, 'grande': 0.1624}, 'proyecto_escalera': {'generica': 0.0693, 'chica': 0.0777, 'media': 0.0887, 'grande': 0.0832}, 'par_alto': {'generica': 0.1312, 'chica': 0.179, 'media': 0.167, 'grande': 0.0835}, 'par_bajo': {'generica': 0.0528, 'chica': 0.0821, 'media': 0.0645, 'grande': 0.03}, 'aire': {'generica': 0.0562, 'chica': 0.1284, 'media': 0.0723, 'grande': 0.0883}}, 'raise': {'escalera_color': {'chica': 0.2203, 'media': 0.4405, 'grande': 0.6293}, 'poker': {'chica': 0.1754, 'media': 0.38, 'grande': 0.5554}, 'full': {'chica': 0.6167, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.3527, 'media': 0.7053, 'grande': 1.0}, 'color_secundario': {'chica': 0.4381, 'media': 0.8762, 'grande': 0.7667}, 'escalera_nuts': {'chica': 0.6612, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.2017, 'media': 0.4034, 'grande': 0.3025}, 'set_trio': {'chica': 0.4029, 'media': 0.8058, 'grande': 1.0}, 'dos_pare': {'chica': 0.0871, 'media': 0.1742, 'grande': 0.1452}, 'proyecto_color_nuts': {'chica': 0.083, 'media': 0.1493, 'grande': 0.2157}, 'proyecto_color_alto': {'chica': 0.0795, 'media': 0.1546, 'grande': 0.1987}, 'proyecto_color_secundario': {'chica': 0.0433, 'media': 0.0794, 'grande': 0.1011}, 'proyecto_escalera': {'chica': 0.03, 'media': 0.0416, 'grande': 0.0416}, 'par_alto': {'chica': 0.0358, 'media': 0.0477, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.0401, 'media': 0.0321, 'grande': 0.0401}}}, 'river': {'bet': {'escalera_color': {'generica': 1.0, 'chica': 0.8636, 'media': 1.0, 'grande': 1.0}, 'poker': {'generica': 1.0, 'chica': 0.7447, 'media': 1.0, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.8029, 'chica': 0.4723, 'media': 0.7556, 'grande': 0.8973}, 'color_secundario': {'generica': 1.0, 'chica': 0.8027, 'media': 1.0, 'grande': 0.9811}, 'escalera_nuts': {'generica': 1.0, 'chica': 0.7247, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.5045, 'chica': 0.4127, 'media': 0.5962, 'grande': 0.4586}, 'set_trio': {'generica': 0.6632, 'chica': 0.4291, 'media': 0.6632, 'grande': 0.7412}, 'dos_pare': {'generica': 0.2101, 'chica': 0.1868, 'media': 0.2568, 'grande': 0.2101}, 'proyecto_color_nuts': {'generica': 0.6, 'chica': 0.45, 'media': 0.65, 'grande': 0.8}, 'proyecto_color_alto': {'generica': 0.5, 'chica': 0.4, 'media': 0.55, 'grande': 0.65}, 'proyecto_color_secundario': {'generica': 0.35, 'chica': 0.32, 'media': 0.42, 'grande': 0.45}, 'proyecto_escalera': {'generica': 0.25, 'chica': 0.28, 'media': 0.32, 'grande': 0.3}, 'par_alto': {'generica': 0.039, 'chica': 0.0532, 'media': 0.0496, 'grande': 0.03}, 'par_bajo': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.0315, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 0.5496, 'media': 1.0, 'grande': 1.0}, 'poker': {'chica': 0.4468, 'media': 0.9681, 'grande': 1.0}, 'full': {'chica': 0.6192, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.2834, 'media': 0.5667, 'grande': 0.8501}, 'color_secundario': {'chica': 0.3568, 'media': 0.7135, 'grande': 0.6243}, 'escalera_nuts': {'chica': 0.4348, 'media': 0.8696, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.1834, 'media': 0.3669, 'grande': 0.2752}, 'set_trio': {'chica': 0.2731, 'media': 0.5462, 'grande': 0.7412}, 'dos_pare': {'chica': 0.07, 'media': 0.1401, 'grande': 0.1167}, 'proyecto_color_nuts': {'chica': 0.25, 'media': 0.45, 'grande': 0.65}, 'proyecto_color_alto': {'chica': 0.18, 'media': 0.35, 'grande': 0.45}, 'proyecto_color_secundario': {'chica': 0.12, 'media': 0.22, 'grande': 0.28}, 'proyecto_escalera': {'chica': 0.08, 'media': 0.15, 'grande': 0.15}, 'par_alto': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}}

LIKELIHOOD_V2 = {'flop': {'bet': {'escalera_color': {'generica': 0.3444, 'chica': 0.1764, 'media': 0.1148, 'grande': 0.9034}, 'poker': {'generica': 1.0, 'chica': 0.6701, 'media': 0.6792, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 0.8969, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.3328, 'chica': 0.1557, 'media': 0.2956, 'grande': 0.5242}, 'color_secundario': {'generica': 1.0, 'chica': 0.9027, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 1.0, 'chica': 0.8386, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.8804, 'chica': 0.7976, 'media': 0.9533, 'grande': 0.5562}, 'set_trio': {'generica': 1.0, 'chica': 0.7799, 'media': 1.0, 'grande': 1.0}, 'dos_pare': {'generica': 0.4239, 'chica': 0.3378, 'media': 0.343, 'grande': 0.1801}, 'proyecto_color_nuts': {'generica': 0.6091, 'chica': 0.369, 'media': 0.6221, 'grande': 0.566}, 'proyecto_color_alto': {'generica': 0.7702, 'chica': 0.474, 'media': 0.9507, 'grande': 1.0}, 'proyecto_color_secundario': {'generica': 0.2338, 'chica': 0.1712, 'media': 0.2087, 'grande': 0.1066}, 'proyecto_escalera': {'generica': 0.154, 'chica': 0.1558, 'media': 0.0823, 'grande': 0.1015}, 'par_alto': {'generica': 0.141, 'chica': 0.1709, 'media': 0.0843, 'grande': 0.0332}, 'par_bajo': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 0.1339, 'media': 0.2679, 'grande': 0.0935}, 'poker': {'chica': 0.4483, 'media': 0.9713, 'grande': 1.0}, 'full': {'chica': 0.4668, 'media': 0.9336, 'grande': 1.0}, 'color_nuts': {'chica': 0.1175, 'media': 0.2349, 'grande': 0.092}, 'color_secundario': {'chica': 0.3548, 'media': 0.7096, 'grande': 1.0}, 'escalera_nuts': {'chica': 0.4248, 'media': 0.8496, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.3202, 'media': 0.6403, 'grande': 0.7539}, 'set_trio': {'chica': 0.4526, 'media': 0.9052, 'grande': 1.0}, 'dos_pare': {'chica': 0.1413, 'media': 0.2826, 'grande': 0.1952}, 'proyecto_color_nuts': {'chica': 0.2538, 'media': 0.4568, 'grande': 0.3599}, 'proyecto_color_alto': {'chica': 0.2773, 'media': 0.5391, 'grande': 0.6197}, 'proyecto_color_secundario': {'chica': 0.0801, 'media': 0.1469, 'grande': 0.0865}, 'proyecto_escalera': {'chica': 0.0493, 'media': 0.0924, 'grande': 0.0635}, 'par_alto': {'chica': 0.0384, 'media': 0.0513, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}, 'turn': {'bet': {'escalera_color': {'generica': 0.5664, 'chica': 0.2901, 'media': 0.1888, 'grande': 1.0}, 'poker': {'generica': 0.4969, 'chica': 0.2622, 'media': 0.2657, 'grande': 0.852}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.9992, 'chica': 0.4673, 'media': 0.8873, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.5547, 'chica': 0.5025, 'media': 0.6006, 'grande': 0.3504}, 'set_trio': {'generica': 0.9785, 'chica': 0.6943, 'media': 1.0, 'grande': 1.0}, 'dos_pare': {'generica': 0.2613, 'chica': 0.2083, 'media': 0.2115, 'grande': 0.111}, 'proyecto_color_nuts': {'generica': 0.1991, 'chica': 0.1206, 'media': 0.2033, 'grande': 0.185}, 'proyecto_color_alto': {'generica': 0.2208, 'chica': 0.1359, 'media': 0.2726, 'grande': 0.2898}, 'proyecto_color_secundario': {'generica': 0.1263, 'chica': 0.0925, 'media': 0.1128, 'grande': 0.0576}, 'proyecto_escalera': {'generica': 0.0693, 'chica': 0.0701, 'media': 0.0371, 'grande': 0.0457}, 'par_alto': {'generica': 0.1312, 'chica': 0.1591, 'media': 0.0784, 'grande': 0.0309}, 'par_bajo': {'generica': 0.0528, 'chica': 0.0737, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.0562, 'chica': 0.119, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 0.2203, 'media': 0.4405, 'grande': 0.1537}, 'poker': {'chica': 0.1754, 'media': 0.38, 'grande': 0.9132}, 'full': {'chica': 0.6167, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.3527, 'media': 0.7053, 'grande': 0.2762}, 'color_secundario': {'chica': 0.4381, 'media': 0.8762, 'grande': 1.0}, 'escalera_nuts': {'chica': 0.6612, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.2017, 'media': 0.4034, 'grande': 0.4749}, 'set_trio': {'chica': 0.4029, 'media': 0.8058, 'grande': 0.9447}, 'dos_pare': {'chica': 0.0871, 'media': 0.1742, 'grande': 0.1203}, 'proyecto_color_nuts': {'chica': 0.083, 'media': 0.1493, 'grande': 0.1176}, 'proyecto_color_alto': {'chica': 0.0795, 'media': 0.1546, 'grande': 0.1777}, 'proyecto_color_secundario': {'chica': 0.0433, 'media': 0.0794, 'grande': 0.0468}, 'proyecto_escalera': {'chica': 0.03, 'media': 0.0416, 'grande': 0.03}, 'par_alto': {'chica': 0.0358, 'media': 0.0477, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.0401, 'media': 0.0321, 'grande': 0.03}}}, 'river': {'bet': {'escalera_color': {'generica': 1.0, 'chica': 0.7237, 'media': 0.471, 'grande': 1.0}, 'poker': {'generica': 1.0, 'chica': 0.6679, 'media': 0.6769, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 0.8029, 'chica': 0.3755, 'media': 0.713, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 0.9077, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 1.0, 'chica': 0.8584, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.5045, 'chica': 0.457, 'media': 0.5462, 'grande': 0.3187}, 'set_trio': {'generica': 0.6632, 'chica': 0.4705, 'media': 0.7717, 'grande': 0.8746}, 'dos_pare': {'generica': 0.2101, 'chica': 0.1674, 'media': 0.17, 'grande': 0.0892}, 'proyecto_color_nuts': {'generica': 0.6, 'chica': 0.3635, 'media': 0.6128, 'grande': 0.5576}, 'proyecto_color_alto': {'generica': 0.5, 'chica': 0.3077, 'media': 0.6172, 'grande': 0.6563}, 'proyecto_color_secundario': {'generica': 0.35, 'chica': 0.2564, 'media': 0.3125, 'grande': 0.1597}, 'proyecto_escalera': {'generica': 0.25, 'chica': 0.2529, 'media': 0.1336, 'grande': 0.1648}, 'par_alto': {'generica': 0.039, 'chica': 0.0473, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 0.5496, 'media': 1.0, 'grande': 0.3836}, 'poker': {'chica': 0.4468, 'media': 0.9681, 'grande': 1.0}, 'full': {'chica': 0.6192, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.2834, 'media': 0.5667, 'grande': 0.222}, 'color_secundario': {'chica': 0.3568, 'media': 0.7135, 'grande': 1.0}, 'escalera_nuts': {'chica': 0.4348, 'media': 0.8696, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.1834, 'media': 0.3669, 'grande': 0.4319}, 'set_trio': {'chica': 0.2731, 'media': 0.5462, 'grande': 0.6403}, 'dos_pare': {'chica': 0.07, 'media': 0.1401, 'grande': 0.0967}, 'proyecto_color_nuts': {'chica': 0.25, 'media': 0.45, 'grande': 0.3545}, 'proyecto_color_alto': {'chica': 0.18, 'media': 0.35, 'grande': 0.4023}, 'proyecto_color_secundario': {'chica': 0.12, 'media': 0.22, 'grande': 0.1295}, 'proyecto_escalera': {'chica': 0.08, 'media': 0.15, 'grande': 0.103}, 'par_alto': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}}

# ------------------------------------------------------------------
# Tabla BOMBA (Punto 1 de la cola de mejoras en bomba,
# 2026-11-11): la v1 corregida contra la población MEDIDA
# de los bloques bomba (192 bloques: base + marchas +
# validación; 265,690 observaciones de board con
# showdown), con la misma álgebra de §19.2 (ρ por calle y
# τ por tamaño, K = 100, clip 0.03–1.0). El ajuste vive en
# ``benchmarks/bomba/fit_lectura_bomba.py`` y su informe
# en ``benchmarks/bomba/fit_lectura_bomba.json``; el
# diseño y sus limitaciones (clase final, población
# condicionada a showdown) están declarados en
# ``benchmarks/db_bomba_estado.md`` (sección PUNTO 1).
# Las clases de proyecto no aparecen en showdowns de
# board completo: su factor es 1.0 (la v1), declarado.

LIKELIHOOD_BOMBA = {'flop': {'bet': {'escalera_color': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 1.0, 'chica': 0.7997, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 0.6978, 'chica': 0.4862, 'media': 0.9185, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.3399, 'chica': 0.2596, 'media': 0.3374, 'grande': 0.2451}, 'set_trio': {'generica': 0.8833, 'chica': 0.5003, 'media': 0.9135, 'grande': 0.7816}, 'dos_pare': {'generica': 0.2449, 'chica': 0.1124, 'media': 0.1448, 'grande': 0.0969}, 'proyecto_color_nuts': {'generica': 0.6, 'chica': 0.45, 'media': 0.65, 'grande': 0.8}, 'proyecto_color_alto': {'generica': 0.5, 'chica': 0.4, 'media': 0.55, 'grande': 0.65}, 'proyecto_color_secundario': {'generica': 0.35, 'chica': 0.32, 'media': 0.42, 'grande': 0.45}, 'proyecto_escalera': {'generica': 0.25, 'chica': 0.28, 'media': 0.32, 'grande': 0.3}, 'par_alto': {'generica': 0.0488, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'generica': 0.0387, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.4798, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'chica': 0.6071, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'chica': 0.2917, 'media': 0.6889, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.1154, 'media': 0.2077, 'grande': 0.1471}, 'set_trio': {'chica': 0.3184, 'media': 0.7523, 'grande': 0.7816}, 'dos_pare': {'chica': 0.0422, 'media': 0.079, 'grande': 0.0538}, 'proyecto_color_nuts': {'chica': 0.25, 'media': 0.45, 'grande': 0.65}, 'proyecto_color_alto': {'chica': 0.18, 'media': 0.35, 'grande': 0.45}, 'proyecto_color_secundario': {'chica': 0.12, 'media': 0.22, 'grande': 0.28}, 'proyecto_escalera': {'chica': 0.08, 'media': 0.15, 'grande': 0.15}, 'par_alto': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}, 'turn': {'bet': {'escalera_color': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 0.9287, 'chica': 0.6471, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.3617, 'chica': 0.2762, 'media': 0.3591, 'grande': 0.2608}, 'set_trio': {'generica': 0.7066, 'chica': 0.4002, 'media': 0.7307, 'grande': 0.6253}, 'dos_pare': {'generica': 0.1939, 'chica': 0.089, 'media': 0.1146, 'grande': 0.0767}, 'proyecto_color_nuts': {'generica': 0.6, 'chica': 0.45, 'media': 0.65, 'grande': 0.8}, 'proyecto_color_alto': {'generica': 0.5, 'chica': 0.4, 'media': 0.55, 'grande': 0.65}, 'proyecto_color_secundario': {'generica': 0.35, 'chica': 0.32, 'media': 0.42, 'grande': 0.45}, 'proyecto_escalera': {'generica': 0.25, 'chica': 0.28, 'media': 0.32, 'grande': 0.3}, 'par_alto': {'generica': 0.043, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}}, 'raise': {'escalera_color': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.8781, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'chica': 0.6533, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'chica': 0.3882, 'media': 0.9169, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.1228, 'media': 0.221, 'grande': 0.1565}, 'set_trio': {'chica': 0.2547, 'media': 0.6018, 'grande': 0.6253}, 'dos_pare': {'chica': 0.0334, 'media': 0.0625, 'grande': 0.0426}, 'proyecto_color_nuts': {'chica': 0.25, 'media': 0.45, 'grande': 0.65}, 'proyecto_color_alto': {'chica': 0.18, 'media': 0.35, 'grande': 0.45}, 'proyecto_color_secundario': {'chica': 0.12, 'media': 0.22, 'grande': 0.28}, 'proyecto_escalera': {'chica': 0.08, 'media': 0.15, 'grande': 0.15}, 'par_alto': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}, 'river': {'bet': {'escalera_color': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_nuts': {'generica': 1.0, 'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'generica': 0.4744, 'chica': 0.3623, 'media': 0.471, 'grande': 0.3421}, 'set_trio': {'generica': 0.7201, 'chica': 0.4079, 'media': 0.7447, 'grande': 0.6372}, 'dos_pare': {'generica': 0.1844, 'chica': 0.0847, 'media': 0.109, 'grande': 0.073}, 'proyecto_color_nuts': {'generica': 0.6, 'chica': 0.45, 'media': 0.65, 'grande': 0.8}, 'proyecto_color_alto': {'generica': 0.5, 'chica': 0.4, 'media': 0.55, 'grande': 0.65}, 'proyecto_color_secundario': {'generica': 0.35, 'chica': 0.32, 'media': 0.42, 'grande': 0.45}, 'proyecto_escalera': {'generica': 0.25, 'chica': 0.28, 'media': 0.32, 'grande': 0.3}, 'par_alto': {'generica': 0.0553, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'generica': 0.03, 'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'generica': 0.0398, 'chica': 0.03, 'media': 0.03, 'grande': 0.0421}}, 'raise': {'escalera_color': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'poker': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'full': {'chica': 1.0, 'media': 1.0, 'grande': 1.0}, 'color_nuts': {'chica': 0.8203, 'media': 1.0, 'grande': 1.0}, 'color_secundario': {'chica': 0.5609, 'media': 1.0, 'grande': 0.998}, 'escalera_nuts': {'chica': 0.6108, 'media': 1.0, 'grande': 1.0}, 'escalera_secundaria': {'chica': 0.161, 'media': 0.2898, 'grande': 0.2053}, 'set_trio': {'chica': 0.2596, 'media': 0.6133, 'grande': 0.6372}, 'dos_pare': {'chica': 0.0318, 'media': 0.0595, 'grande': 0.0405}, 'proyecto_color_nuts': {'chica': 0.25, 'media': 0.45, 'grande': 0.65}, 'proyecto_color_alto': {'chica': 0.18, 'media': 0.35, 'grande': 0.45}, 'proyecto_color_secundario': {'chica': 0.12, 'media': 0.22, 'grande': 0.28}, 'proyecto_escalera': {'chica': 0.08, 'media': 0.15, 'grande': 0.15}, 'par_alto': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'par_bajo': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}, 'aire': {'chica': 0.03, 'media': 0.03, 'grande': 0.03}}}}

#: Nombres de tabla aceptados por la lectura: la v1 del
#: diseño §16.4, las dos v2 de §19.2 y la bomba del
#: Punto 1 de la cola de mejoras en bomba (2026-11-11).
READ_TABLES: tuple[str, ...] = ("v1", "v2_calle", "v2", "bomba")

#: Calles que indexan las tablas v2 (la calle de la decisión).
READ_STREETS: tuple[str, ...] = ("flop", "turn", "river")


def _table_rows(table: str, street: str | None,
                kind: str) -> dict[str, dict[str, float]]:
    """Las filas [clase][cubeta] de una tabla para un kind:
    la v1 es la de §16.4; las v2 se indexan por la calle de
    la decisión."""
    if table == "v1":
        return LIKELIHOOD_V1[kind]
    if table not in READ_TABLES:
        raise ValueError(f"tabla de lectura desconocida: {table!r}")
    if street not in READ_STREETS:
        raise ValueError(
            f"la tabla {table!r} exige la calle de la decisión "
            f"(flop/turn/river); recibida: {street!r}")
    src = {"v2_calle": LIKELIHOOD_V2_CALLE, "v2": LIKELIHOOD_V2,
           "bomba": LIKELIHOOD_BOMBA}[table]
    if src is None:
        raise ValueError(
            f"la tabla {table!r} aún no está ajustada (§19.2)")
    return src[street][kind]


def propensity(clase: str, kind: str, bucket: str, *,
               table: str = "v1", street: str | None = None) -> float:
    """Propensión declarada de una clase para una acción
    (tabla v1 por defecto: el comportamiento de §16)."""
    if kind == "prior":
        return _table_rows(table, street, "bet")[clase]["generica"]
    return _table_rows(table, street, kind)[clase][bucket]


def pair_propensity(clase1: str, clase2: str, kind: str, bucket: str, *,
                    table: str = "v1",
                    street: str | None = None) -> float:
    """Combinación declarada por pares (§16.4): cualquiera de
    los dos boards puede motivar la acción; los dos a la vez
    no pasan de 1."""
    t1 = propensity(clase1, kind, bucket, table=table, street=street)
    t2 = propensity(clase2, kind, bucket, table=table, street=street)
    return 1.0 - (1.0 - t1) * (1.0 - t2)


def size_bucket_from_state(pot: float, to_call: float,
                           hero_committed: float) -> str:
    """Cubeta del tamaño de la acción actual, derivada SOLO
    del estado (§16.4): la apuesta enfrentada es el total de
    calle del apostador frente al héroe y el bote previo se
    aproxima restando esa apuesta del bote del estado."""
    bet = float(to_call) + float(hero_committed)
    prev = float(pot) - bet
    if prev <= 0.0:
        return "grande"
    r = bet / prev
    if r <= 0.375:
        return "chica"
    if r <= 0.75:
        return "media"
    return "grande"


def current_raise_from_state(raises_faced_street: int,
                             hero_last_action: str | None,
                             raises_since_hero_action: int) -> bool:
    """¿La acción que el héroe enfrenta es una RESUBIDA?
    Derivable del estado (§16.4): ya hubo ≥ 2 subidas en la
    calle, o el héroe apostó/subió y le subieron encima."""
    if raises_faced_street >= 2:
        return True
    return (
        hero_last_action in ("bet", "raise")
        and raises_since_hero_action >= 1
    )


# ------------------------------------------------------------------
# Cartas desde enteros treys y ventanas de escalera.

_INT_INFO: dict[int, tuple[int, str]] = {
    c.treys_int: (c.rank, c.suit) for c in FULL_DECK
}
_INT_BY_RANK_SUIT: dict[tuple[int, str], int] = {
    (c.rank, c.suit): c.treys_int for c in FULL_DECK
}

#: Las 10 ventanas de escalera como conjuntos de rangos
#: (el as vale 14; la rueda es {14, 5, 4, 3, 2}).
WINDOWS: tuple[frozenset[int], ...] = tuple(
    [frozenset({14, 13, 12, 11, 10})]
    + [frozenset(range(hi - 4, hi + 1)) for hi in range(13, 5, -1)]
    + [frozenset({14, 5, 4, 3, 2})]
)


def _window_scores() -> dict[int, frozenset[int]]:
    """Puntuación treys canónica de cada ventana (una escalera
    por ventana, palos mezclados para que no sea de color)."""
    out: dict[int, frozenset[int]] = {}
    suits = ("s", "h", "d", "c", "s")
    for w in WINDOWS:
        ranks = sorted(w, reverse=True)
        ints = [_INT_BY_RANK_SUIT[(r, suits[i])] for i, r in enumerate(ranks)]
        score = _EVALUATOR.evaluate([], ints)
        out[score] = w
    return out


_WINDOW_BY_SCORE: dict[int, frozenset[int]] = _window_scores()


def _best_partial_five(
    hole_ints: Sequence[int], board_ints: Sequence[int]
) -> tuple[int, tuple[int, ...]]:
    """Mejor puntuación treys (2 de mano + 3 del board
    disponible) y las 5 cartas que la logran."""
    evaluate = _EVALUATOR.evaluate
    best = 7463
    best_five: tuple[int, ...] | None = None
    for hp in combinations(range(len(hole_ints)), 2):
        for bt in combinations(range(len(board_ints)), 3):
            five = (
                hole_ints[hp[0]],
                hole_ints[hp[1]],
                board_ints[bt[0]],
                board_ints[bt[1]],
                board_ints[bt[2]],
            )
            score = evaluate([], list(five))
            if score < best:
                best = score
                best_five = five
                if best == 1:
                    return best, best_five
    assert best_five is not None
    return best, best_five


# ------------------------------------------------------------------
# Hechos del board (§16.3), precomputados una vez por board.


@dataclass(frozen=True)
class BoardFacts:
    board_ints: tuple[int, ...]
    board_len: int
    suit_counts: dict[str, int]
    rank_counts: dict[int, int]
    ranks: frozenset[int]
    max_rank: int
    nut_flush_score: int | None
    nut_straight_window: frozenset[int] | None
    # Por palo: (rango mayor, segundo rango) fuera del board.
    suit_tops: dict[str, tuple[int | None, int | None]]

    @classmethod
    def from_ints(
        cls,
        board_ints: Sequence[int],
        extra_dead_ints: Sequence[int] = (),
    ) -> "BoardFacts":
        """Hechos del board contra el mazo que de verdad queda.

        ``extra_dead_ints`` (plomería D1, 2026-11-10): ints de
        cartas conocidas muertas fuera de este board (la mano del
        héroe, el OTRO board, las manos de los compañeros). Las
        referencias del board —color máximo alcanzable, ventana de
        escalera máxima y cartas altas de cada palo— se calculan
        sobre el pool real (mazo − board − muertas extra): con el
        as de un palo muerto fuera, el color al rey ES el color
        máximo de este board y así se etiqueta. Sin el parámetro,
        la referencia es la abstracta de siempre, bit a bit.
        """
        ints = tuple(board_ints)
        dead_set = set(ints) | {int(c) for c in extra_dead_ints}
        suit_counts: dict[str, int] = {s: 0 for s in "shdc"}
        rank_counts: dict[int, int] = {}
        board_by_suit: dict[str, set[int]] = {s: set() for s in "shdc"}
        for ci in ints:
            rank, suit = _INT_INFO[ci]
            suit_counts[suit] += 1
            rank_counts[rank] = rank_counts.get(rank, 0) + 1
            board_by_suit[suit].add(rank)
        ranks = frozenset(rank_counts)
        pool = [c for c in FULL_DECK if c.treys_int not in dead_set]
        pool_ranks = {c.rank for c in pool}
        # Color máximo alcanzable: por palo con ≥ 3 en el board,
        # el par no visto con las dos cartas más altas del palo.
        nut_flush: int | None = None
        for suit in "shdc":
            if suit_counts[suit] >= 3:
                remaining = sorted(
                    (c for c in pool if c.suit == suit),
                    key=lambda c: -c.rank,
                )
                if len(remaining) < 2:
                    continue
                pair = [remaining[0].treys_int, remaining[1].treys_int]
                score = _best_score_partial(pair, list(ints))
                nut_flush = score if nut_flush is None else min(nut_flush, score)
        # Ventana de escalera máxima alcanzable con un par: además
        # de caber en ≤ 2 cartas, cada rango que falta debe tener
        # al menos una carta viva en el pool.
        nut_window: frozenset[int] | None = None
        nut_window_score: int | None = None
        for score, w in _WINDOW_BY_SCORE.items():
            missing = w - ranks
            if len(missing) <= 2 and all(
                r in pool_ranks for r in missing
            ):
                if nut_window_score is None or score < nut_window_score:
                    nut_window_score = score
                    nut_window = w
        suit_tops: dict[str, tuple[int | None, int | None]] = {}
        for suit in "shdc":
            rest = sorted(
                (c.rank for c in pool if c.suit == suit), reverse=True
            )
            suit_tops[suit] = (
                rest[0] if rest else None,
                rest[1] if len(rest) > 1 else None,
            )
        return cls(
            board_ints=ints,
            board_len=len(ints),
            suit_counts=suit_counts,
            rank_counts=rank_counts,
            ranks=ranks,
            max_rank=max(ranks) if ranks else 0,
            nut_flush_score=nut_flush,
            nut_straight_window=nut_window,
            suit_tops=suit_tops,
        )

    @classmethod
    def from_cards(
        cls,
        board: Sequence[CardLike],
        extra_dead: Sequence[CardLike] = (),
    ) -> "BoardFacts":
        return cls.from_ints(
            [c.treys_int for c in as_cards(board)],
            extra_dead_ints=[
                c.treys_int for c in as_cards(extra_dead)
            ] if extra_dead else (),
        )


# ------------------------------------------------------------------
# El clasificador (§16.2).


def _flush_draw_class(hole_ints: Sequence[int], facts: BoardFacts) -> str | None:
    """Clase de proyecto de color de la mano, o None si no
    trae proyecto (≥ 2 del palo en mano, exactamente 2 en el
    board, board incompleto). Con dos palos posibles manda el
    de carta más alta (el criterio de ``classify_hand``)."""
    if facts.board_len >= 5:
        return None
    hole_suit: dict[str, list[int]] = {s: [] for s in "shdc"}
    for ci in hole_ints:
        rank, suit = _INT_INFO[ci]
        hole_suit[suit].append(rank)
    best: tuple[int, str] | None = None  # (flush_high, palo)
    for suit in "shdc":
        if len(hole_suit[suit]) >= 2 and facts.suit_counts[suit] == 2:
            high = max(hole_suit[suit])
            if best is None or high > best[0]:
                best = (high, suit)
    if best is None:
        return None
    high, suit = best
    top1, top2 = facts.suit_tops[suit]
    if top1 is not None and high == top1:
        return PROYECTO_COLOR_NUTS
    if top2 is not None and high == top2:
        return PROYECTO_COLOR_ALTO
    return PROYECTO_COLOR_SECUNDARIO


def _straight_draw(hole_ints: Sequence[int], facts: BoardFacts) -> bool:
    """Proyecto de escalera (§16.2.13): una carta lo completa
    en la siguiente calle. Coincide con la existencia de outs
    de escalera de ``classify_hand`` (test diferencial)."""
    if facts.board_len >= 5:
        return False
    hole_rank_counts: dict[int, int] = {}
    for ci in hole_ints:
        rank, _ = _INT_INFO[ci]
        hole_rank_counts[rank] = hole_rank_counts.get(rank, 0) + 1
    hole = list(hole_ints)
    for i, j in combinations(range(len(hole)), 2):
        ri, _ = _INT_INFO[hole[i]]
        rj, _ = _INT_INFO[hole[j]]
        if ri == rj:
            continue
        pair_ranks = {ri, rj}
        for w in WINDOWS:
            if not pair_ranks <= w:
                continue
            needed = w - pair_ranks
            in_board = needed & facts.ranks
            missing = needed - facts.ranks
            if len(in_board) >= 2 and len(missing) <= 1:
                if missing:
                    m = next(iter(missing))
                    copies_out = (
                        4
                        - hole_rank_counts.get(m, 0)
                        - facts.rank_counts.get(m, 0)
                    )
                    if copies_out < 1:
                        continue
                return True
    return False


def classify_board(
    hole_ints: Sequence[int],
    facts: BoardFacts,
    *,
    full_draws: bool = True,
) -> str:
    """La clase (§16.2) de una mano en un board. Solo mira el
    board conocido: nada de cartas futuras. Con
    ``full_draws=False`` se saltan los proyectos de escalera
    (camino barato para el techo de la mesa, cuyas clases
    pagadoras no lo incluyen)."""
    score, five = _best_partial_five(list(hole_ints), list(facts.board_ints))
    rank_class = _EVALUATOR.get_rank_class(score)
    if rank_class == 0:  # quirk treys: el score 1 es la clase 1
        rank_class = 1
    if rank_class == 1:
        return ESCALERA_COLOR
    if rank_class == 2:
        return POKER
    if rank_class == 3:
        return FULL
    if rank_class == 4:
        return (
            COLOR_NUTS
            if facts.nut_flush_score is not None
            and score == facts.nut_flush_score
            else COLOR_SECUNDARIO
        )
    if rank_class == 5:
        window = _WINDOW_BY_SCORE.get(score)
        return (
            ESCALERA_NUTS
            if window is not None and window == facts.nut_straight_window
            else ESCALERA_SECUNDARIA
        )
    if rank_class == 6:
        return SET_TRIO
    if rank_class == 7:
        return DOS_PARE
    # Mano hecha de a lo sumo un par: mandan los proyectos.
    if facts.board_len < 5:
        fd = _flush_draw_class(hole_ints, facts)
        if fd is not None:
            return fd
        if full_draws and _straight_draw(hole_ints, facts):
            return PROYECTO_ESCALERA
    if rank_class == 8:
        five_ranks = [_INT_INFO[ci][0] for ci in five]
        pair_rank = next(
            r for r in set(five_ranks) if five_ranks.count(r) == 2
        )
        hole_int_set = set(hole_ints)
        pair_from_hole = all(
            ci in hole_int_set
            for ci in five
            if _INT_INFO[ci][0] == pair_rank
        )
        if pair_rank == facts.max_rank or (
            pair_from_hole and pair_rank > facts.max_rank
        ):
            return PAR_ALTO
        return PAR_BAJO
    return AIRE


def classify_pair(
    hole_ints: Sequence[int],
    facts1: BoardFacts,
    facts2: BoardFacts,
    *,
    full_draws: bool = True,
) -> tuple[str, str]:
    return (
        classify_board(hole_ints, facts1, full_draws=full_draws),
        classify_board(hole_ints, facts2, full_draws=full_draws),
    )


# ------------------------------------------------------------------
# El modelo de lectura: prior y posterior sobre pares de clases.


@dataclass
class ReadingModel:
    """Acumula la distribución de pares de clases del
    apostador sobre manos muestreadas: prior (peso 1) y
    posterior (peso de verosimilitud de su línea, §16.4)."""

    facts1: BoardFacts
    facts2: BoardFacts
    n: int = 0
    prior_counts: dict[tuple[str, str], float] = field(default_factory=dict)
    post_counts: dict[tuple[str, str], float] = field(default_factory=dict)
    w_sum: float = 0.0
    w_sumsq: float = 0.0
    # Tabla de verosimilitudes (§19.2): "v1" es el default y
    # reproduce §16 bit a bit; las v2 se indexan por la calle
    # de la decisión (``street``).
    table: str = "v1"
    street: str | None = None

    def weight_for_key(
        self,
        key: tuple[str, str],
        *,
        aggressive_actions: int,
        size_bucket: str,
        current_raise: bool,
    ) -> float:
        """El peso de §16.4 para un par de clases ya clasificado."""
        kind = "raise" if current_raise else "bet"
        w = pair_propensity(key[0], key[1], kind, size_bucket,
                            table=self.table, street=self.street)
        prev = max(0, aggressive_actions - 1)
        if prev:
            w *= pair_propensity(key[0], key[1], "prior", "",
                                 table=self.table,
                                 street=self.street) ** prev
        return w

    def weight(
        self,
        hole_ints: Sequence[int],
        *,
        aggressive_actions: int,
        size_bucket: str,
        current_raise: bool,
    ) -> float:
        """Peso de verosimilitud de la línea del apostador
        para una mano muestreada (§16.4)."""
        key = classify_pair(hole_ints, self.facts1, self.facts2)
        return self.weight_for_key(
            key,
            aggressive_actions=aggressive_actions,
            size_bucket=size_bucket,
            current_raise=current_raise,
        )

    def observe_with_key(self, key: tuple[str, str], weight: float) -> None:
        """Acumula un par de clases ya clasificado (el camino
        de ``decide()``: clasificar una sola vez por rollout
        sirve el peso y la distribución)."""
        self.n += 1
        self.prior_counts[key] = self.prior_counts.get(key, 0.0) + 1.0
        self.post_counts[key] = self.post_counts.get(key, 0.0) + weight
        self.w_sum += weight
        self.w_sumsq += weight * weight

    def observe(self, hole_ints: Sequence[int], weight: float) -> None:
        key = classify_pair(hole_ints, self.facts1, self.facts2)
        self.observe_with_key(key, weight)

    @property
    def ess(self) -> float:
        if self.w_sumsq <= 0.0:
            return 0.0
        return (self.w_sum * self.w_sum) / self.w_sumsq

    @staticmethod
    def _normalize(
        counts: dict[tuple[str, str], float]
    ) -> dict[tuple[str, str], float]:
        total = sum(counts.values())
        if total <= 0.0:
            return {}
        return {k: v / total for k, v in counts.items()}

    def prior(self) -> dict[tuple[str, str], float]:
        return self._normalize(self.prior_counts)

    def posterior(self) -> dict[tuple[str, str], float]:
        return self._normalize(self.post_counts)


def marginal(
    dist: dict[tuple[str, str], float], board_index: int
) -> dict[str, float]:
    """Distribución marginal de un board (0 o 1) desde la
    conjunta de pares de clases."""
    out: dict[str, float] = {}
    for (k1, k2), p in dist.items():
        k = k1 if board_index == 0 else k2
        out[k] = out.get(k, 0.0) + p
    return out


def top_pairs(
    dist: dict[tuple[str, str], float], n: int = 3
) -> list[tuple[tuple[str, str], float]]:
    order = {k: i for i, k in enumerate(CLASS_KEYS)}
    return sorted(
        dist.items(),
        key=lambda kv: (-kv[1], order[kv[0][0]], order[kv[0][1]]),
    )[:n]


def top_marginal(
    dist: dict[tuple[str, str], float], board_index: int, n: int = 3
) -> list[tuple[str, float]]:
    order = {k: i for i, k in enumerate(CLASS_KEYS)}
    return sorted(
        marginal(dist, board_index).items(),
        key=lambda kv: (-kv[1], order[kv[0]]),
    )[:n]


@dataclass(frozen=True)
class ReadingResult:
    prior: dict[tuple[str, str], float]
    posterior: dict[tuple[str, str], float]
    ess: float
    samples: int


def _remaining_deck(dead: Sequence[Card]) -> list[Card]:
    dead_set = set(dead)
    return [c for c in FULL_DECK if c not in dead_set]


def read_range(
    known_dead: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    *,
    aggressive_actions: int,
    size_bucket: str,
    current_raise: bool,
    num_samples: int = 1200,
    seed: int = 0,
    hand_size: int = 6,
    table: str = "v1",
) -> ReadingResult:
    """La lectura suelta (§16): muestrea manos del apostador
    desde el mazo restante (las cartas conocidas — héroe,
    socios, boards — ya están fuera: la poda de §16.5) y
    acumula prior y posterior con la línea observada. Con
    una tabla v2 (§19.2) la calle se deriva del largo del
    board (3 = flop, 4 = turn, 5 = river)."""
    dead_cards = as_cards(known_dead)
    board_cards = [as_cards(boards[0]), as_cards(boards[1])]
    all_dead = list(dead_cards) + [c for b in board_cards for c in b]
    facts1 = BoardFacts.from_cards(board_cards[0])
    facts2 = BoardFacts.from_cards(board_cards[1])
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board_cards[0]))
    model = ReadingModel(facts1, facts2, table=table, street=street)
    deck = _remaining_deck(all_dead)
    rng = random.Random(seed)
    for _ in range(num_samples):
        hand = rng.sample(deck, hand_size)
        ints = [c.treys_int for c in hand]
        w = model.weight(
            ints,
            aggressive_actions=aggressive_actions,
            size_bucket=size_bucket,
            current_raise=current_raise,
        )
        model.observe(ints, w)
    return ReadingResult(
        prior=model.prior(),
        posterior=model.posterior(),
        ess=model.ess,
        samples=model.n,
    )


def table_ceiling(
    known_dead: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    *,
    num_opponents: int,
    samples: int = 600,
    seed: int = 0,
    hand_size: int = 6,
) -> float:
    """El techo de la mesa (§16.6): probabilidad de que al
    menos un rival vivo tenga una clase pagadora en alguno
    de los dos boards, dadas las cartas muertas conocidas.
    Aproximación de independencia entre rivales (declarada
    en §16.6): cada mano se muestrea del mismo mazo
    restante."""
    if num_opponents < 1:
        return 0.0
    dead_cards = as_cards(known_dead)
    board_cards = [as_cards(boards[0]), as_cards(boards[1])]
    all_dead = list(dead_cards) + [c for b in board_cards for c in b]
    # Las referencias de clase de los hechos se quedan con el
    # mazo ABSTRACTO a propósito (decisión de alcance de la
    # plomería D1, asentada en docs/plomeria_partner_hands.md):
    # el conjunto PAGADOR de este instrumento —que incluye los
    # proyectos de color a las nuts/alto— y su umbral de trabajo
    # (0.30 en la línea de trampa §13.8) se calibraron contra
    # esas etiquetas; con referencias efectivas, los
    # bloqueadores del propio héroe promoverían los proyectos
    # rivales a «nuts» y el techo SUBIRÍA justo en los spots
    # donde el héroe lo bloquea todo — lo contrario de lo que el
    # instrumento mide. Los recortes del techo eran otros y ya
    # están corregidos en el call site del cerebro (R1/R2): el
    # conjunto de MUESTREO (``all_dead``/``known_dead``, que en
    # modo lista trae a TODOS los socios) y el conteo de
    # rivales. La corrección R6 de etiquetas vive en los hechos
    # de la LECTURA dentro de ``decide()``.
    facts1 = BoardFacts.from_cards(board_cards[0])
    facts2 = BoardFacts.from_cards(board_cards[1])
    deck = _remaining_deck(all_dead)
    rng = random.Random(seed)
    paying = 0
    for _ in range(samples):
        hand = rng.sample(deck, hand_size)
        ints = [c.treys_int for c in hand]
        k1, k2 = classify_pair(ints, facts1, facts2, full_draws=False)
        if k1 in PAYING_CLASSES or k2 in PAYING_CLASSES:
            paying += 1
    p_hat = paying / samples if samples else 0.0
    return 1.0 - (1.0 - p_hat) ** num_opponents


# ------------------------------------------------------------------
# Puntuación de la lectura (§16.8.1): la lectura se mide.


def log_loss(dist: dict, key, *, eps: float = 1e-6) -> float:
    """−log de la probabilidad asignada a lo que pasó."""
    import math

    return -math.log(max(dist.get(key, 0.0), eps))


def reliability(
    pairs: Sequence[tuple[float, bool]], *, bins: int = 10
) -> tuple[list[dict], float]:
    """Cubetas de calibración y error esperado (ECE) desde
    pares (probabilidad asignada, ¿pasó?)."""
    buckets: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
    for p, hit in pairs:
        idx = min(bins - 1, int(p * bins))
        buckets[idx].append((p, hit))
    rows: list[dict] = []
    ece = 0.0
    n = len(pairs)
    for i, bucket in enumerate(buckets):
        if not bucket:
            continue
        mean_p = sum(p for p, _ in bucket) / len(bucket)
        freq = sum(1 for _, h in bucket if h) / len(bucket)
        ece += (len(bucket) / n) * abs(mean_p - freq) if n else 0.0
        rows.append({
            "bin": i,
            "lo": i / bins,
            "hi": (i + 1) / bins,
            "n": len(bucket),
            "mean_p": round(mean_p, 4),
            "freq": round(freq, 4),
        })
    return rows, ece


# ------------------------------------------------------------------
# §19.2 (corrección F-1): el precio de ver la nuestra y los
# bloqueadores, medidos con el motor — nada de intuición.

#: Clases de proyecto de la taxonomía: la mano aún no es una
#: hecha; «la nuestra» es la carta que la completa.
DRAW_CLASSES: frozenset[str] = frozenset({
    PROYECTO_COLOR_NUTS, PROYECTO_COLOR_ALTO,
    PROYECTO_COLOR_SECUNDARIO, PROYECTO_ESCALERA,
})

#: Hechas que cuentan como «salió la nuestra» (set/trío o
#: mejor): dos pares NO — el proyecto que llega solo a dos
#: pares no lleva al gane en doble board.
MADE_STRONG_CLASSES: frozenset[str] = frozenset({
    SET_TRIO, ESCALERA_SECUNDARIA, ESCALERA_NUTS,
    COLOR_SECUNDARIO, COLOR_NUTS, FULL, POKER, ESCALERA_COLOR,
})

#: Clases débiles del apostador para la pata de debilidad
#: del check-raise (§19.2, componente 4).
WEAK_READ_CLASSES: frozenset[str] = frozenset({
    AIRE, PAR_BAJO, PROYECTO_COLOR_SECUNDARIO, PROYECTO_ESCALERA,
})


def draw_improvement_probability(
    hero_hand: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
    dead_extra: Sequence[CardLike] = (),
    *,
    samples: int = 600,
    seed: int = 0,
) -> dict:
    """Probabilidad MEDIDA de que «salga la nuestra» (§19.2).

    Clasifica la mano del héroe en cada board con la
    taxonomía y muestrea completaciones de AMBOS boards
    desde el mazo restante (muertas: héroe + boards +
    ``dead_extra`` — el socio conocido —; las dos
    completaciones salen del MISMO mazo sin reemplazo, como
    en el reparto real). ``p_improve`` es la fracción de
    muestras donde en al menos un board donde el héroe trae
    proyecto, su clase final es una hecha fuerte
    (``MADE_STRONG_CLASSES``). Sin proyecto en ningún board
    no se muestrea: ``p_improve = 0`` y ``has_draw = False``
    — la regla de precio no tiene nada que medir."""
    hero_cards = as_cards(hero_hand)
    hero_ints = [c.treys_int for c in hero_cards]
    board_cards = [as_cards(boards[0]), as_cards(boards[1])]
    facts = [BoardFacts.from_cards(b) for b in board_cards]
    current = [classify_board(hero_ints, f) for f in facts]
    draw_boards = tuple(c in DRAW_CLASSES for c in current)
    out = {
        "p_improve": 0.0,
        "has_draw": any(draw_boards),
        "current_classes": current,
        "draw_boards": draw_boards,
        "samples": 0,
    }
    if not out["has_draw"] or samples < 1:
        return out
    all_dead = (list(hero_cards) + list(as_cards(dead_extra))
                + [c for b in board_cards for c in b])
    deck_ints = [c.treys_int for c in _remaining_deck(all_dead)]
    need = [(5 - len(b)) for b in board_cards]
    total_need = sum(need)
    if total_need < 1 or total_need > len(deck_ints):
        return out
    rng = random.Random(seed)
    hits = 0
    for _ in range(samples):
        drawn = rng.sample(deck_ints, total_need)
        pos = 0
        improved = False
        for b in (0, 1):
            chunk = drawn[pos:pos + need[b]]
            pos += need[b]
            if not draw_boards[b]:
                continue
            final_ints = [c.treys_int for c in board_cards[b]] + chunk
            final_class = classify_board(
                hero_ints, BoardFacts.from_ints(final_ints))
            if final_class in MADE_STRONG_CLASSES:
                improved = True
        if improved:
            hits += 1
    out["p_improve"] = hits / samples
    out["samples"] = samples
    return out


_INT_BY_RANK_SUIT: dict[tuple[int, str], int] = {
    v: k for k, v in _INT_INFO.items()}


def hero_has_nut_flush_blocker(
    hero_hand: Sequence[CardLike],
    boards: tuple[Sequence[CardLike], Sequence[CardLike]],
) -> bool:
    """True si el héroe trae, en al menos un board, el
    bloqueador del color a las nuts (§19.2): el board trae
    exactamente 2 cartas de un palo y el héroe trae la carta
    más alta de ese palo que no está en el board — el
    proyecto a las nuts del apostador está muerto o
    degradado por la propia mano del héroe."""
    hero_ints = {c.treys_int for c in as_cards(hero_hand)}
    for board in boards:
        facts = BoardFacts.from_cards(as_cards(board))
        for suit in "shdc":
            if facts.suit_counts[suit] != 2:
                continue
            top = facts.suit_tops[suit][0]
            if top is None:
                continue
            blocker = _INT_BY_RANK_SUIT.get((top, suit))
            if blocker is not None and blocker in hero_ints:
                return True
    return False
