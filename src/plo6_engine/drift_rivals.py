"""CAMPO HUMANO: rivales de la familia DB con deriva de sesión.

Origen (observación del Ingeniero, 2026-11-10 12:49): estamos
afinando contra máquinas — la familia DB son fotos fijas de
``Policy`` y ningún rival entra en tilt, se cansa ni cambia
su juego con el tiempo que lleva sentado. Un humano sí. Este
módulo pone una máquina de estados de sesión sobre cada foto
de la familia para MEDIR cuánto vale ese «factor humano»
para nuestro cerebro (diseño declarado en
``docs/plo6_doble.md`` §25, antes de medir).

ETIQUETA: «deriva supuesta, no medida en humanos». No hay ni
una mano humana medida en el proyecto; todos los parámetros
de abajo son SUPUESTOS declarados y el producto válido es una
sensibilidad, no una afirmación sobre mesas reales.

Mecanismo: cada asiento rival lleva un ``DriftSeat`` con su
foto base. El banco conductor pide ``policy_for_hand()``
antes de cada mano y registra ``record_hand(delta_bb)``
después; la policy vigente se intercambia en
``table.policies[seat]`` entre manos (el punto donde los
arneses §11/§18 ya asignan policies por asiento). La deriva
son deltas RELATIVOS sobre la foto propia de cada estilo
(un ROCA en tilt no se convierte en AMPLIO), escalados por
la intensidad y recortados a los rangos que la familia ya
ocupa en cada perilla: la deriva nunca inventa un jugador
fuera del espacio de estilos medido.

Estados (deltas a intensidad MEDIA = 1.0; LEVE = 0.5×,
FUERTE = 1.5×):

- TILT: pierde ≥ 25 bb en una mano o ≤ −40 bb en las
  últimas 10 → dura 20 manos desde el último disparo.
  Entra y sube más ligero, paga más, ataca más ligero y
  se aferra a un board.
- GANADOR_SUELTO: neto de sesión ≥ +25 bb habiendo
  alcanzado +50 bb → juega más ancho («dinero de la casa»).
- CANSANCIO: desde la mano 151 de la sesión, un escalón
  cada 50 manos (máx. 3): creep de VPIP y de continuación,
  ADITIVO sobre el estado base que aplique.

Prioridad: TILT manda sobre GANADOR_SUELTO. Sesión = un
bloque del banco; el estado nace NEUTRO y muere con el
bloque. Con la deriva apagada, ``policy_for_hand()``
devuelve siempre el objeto base: campo estático bit a bit.
"""

from __future__ import annotations

import dataclasses
from collections import deque
from dataclasses import dataclass, field

from .brain import Policy

__all__ = [
    "NEUTRO",
    "TILT",
    "GANADOR_SUELTO",
    "CANSANCIO",
    "DRIFT_CLAMPS",
    "TILT_DELTAS",
    "WINNER_DELTAS",
    "FATIGUE_STEP_DELTAS",
    "DriftConfig",
    "DriftSeat",
    "INTENSITIES",
]

NEUTRO = "NEUTRO"
TILT = "TILT"
GANADOR_SUELTO = "GANADOR_SUELTO"
CANSANCIO = "CANSANCIO"

# Rangos que la familia DB ya ocupa en cada perilla
# (mínimos y máximos de ROCA/CAZADOR/AMPLIO/AGRESIVO_DB):
# la deriva se recorta a este espacio, nunca sale de él.
DRIFT_CLAMPS: dict[str, tuple[float, float]] = {
    "preflop_rel_margin": (-0.30, 0.30),
    "preflop_rel_floor": (0.90, 1.16),
    "preflop_raise_rel_edge": (0.28, 0.65),
    "preflop_raise_min_rel": (1.00, 1.30),
    "safety_margin": (0.03, 0.12),
    "raise_edge": (0.09, 0.20),
    "raise_min_equity": (0.50, 0.66),
    "bet_min_equity": (0.55, 0.72),
    "one_sided_penalty": (-0.10, 0.30),
}

# Deltas a intensidad 1.0 (MEDIA), relativos a la foto base.
TILT_DELTAS: dict[str, float] = {
    "preflop_rel_margin": -0.15,
    "preflop_rel_floor": -0.06,
    "preflop_raise_min_rel": -0.08,
    "safety_margin": -0.03,
    "raise_min_equity": -0.08,
    "bet_min_equity": -0.06,
    "raise_edge": -0.04,
    "one_sided_penalty": -0.08,
}

WINNER_DELTAS: dict[str, float] = {
    "preflop_rel_margin": -0.10,
    "preflop_rel_floor": -0.04,
    "preflop_raise_rel_edge": -0.08,
    "bet_min_equity": -0.03,
}

FATIGUE_STEP_DELTAS: dict[str, float] = {
    "preflop_rel_margin": -0.04,
    "safety_margin": -0.01,
    "bet_min_equity": -0.02,
}

INTENSITIES = {"leve": 0.5, "media": 1.0, "fuerte": 1.5}


@dataclass(frozen=True)
class DriftConfig:
    """Los supuestos declarados de la deriva (§25.1).

    Todos los umbrales son supuestos, no mediciones; la
    intensidad escala los deltas, no los disparadores."""

    enabled: bool = True
    intensity: float = 1.0  # 0.5 leve / 1.0 media / 1.5 fuerte
    tilt_hand_loss_bb: float = 25.0
    tilt_window_hands: int = 10
    tilt_window_loss_bb: float = 40.0
    tilt_duration_hands: int = 20
    winner_arm_bb: float = 50.0
    winner_floor_bb: float = 25.0
    fatigue_start_hand: int = 150  # índice 0: la mano 151
    fatigue_step_hands: int = 50
    fatigue_max_steps: int = 3


@dataclass
class DriftSeat:
    """Un asiento rival con estado de sesión.

    ``base_policy`` es la foto de la familia; jamás se muta.
    El conductor llama ``policy_for_hand()`` antes de cada
    mano y ``record_hand(delta_bb)`` al cerrarla."""

    base_policy: Policy
    config: DriftConfig = field(default_factory=DriftConfig)
    hands_recorded: int = 0
    session_net_bb: float = 0.0
    _recent: deque = field(
        default_factory=lambda: deque(maxlen=10))
    _tilt_until: int = 0  # tilt activo mientras hands_recorded < esto
    _winner_armed: bool = False
    _cached_hand: int = -1
    _cached_policy: Policy | None = None
    # Exposición (para el banco: verificar que la deriva
    # realmente disparó; sin exposición no hay medición).
    exposure: dict = field(default_factory=dict)
    tilt_episodes: int = 0

    def __post_init__(self) -> None:
        if self.config.tilt_window_hands != self._recent.maxlen:
            self._recent = deque(maxlen=self.config.tilt_window_hands)

    # -- estado vigente para la mano que se va a jugar ------
    def base_state(self) -> str:
        if not self.config.enabled:
            return NEUTRO
        if self.hands_recorded < self._tilt_until:
            return TILT
        if self._winner_armed and (
            self.session_net_bb >= self.config.winner_floor_bb
        ):
            return GANADOR_SUELTO
        return NEUTRO

    def fatigue_steps(self) -> int:
        if not self.config.enabled:
            return 0
        cfg = self.config
        h = self.hands_recorded
        if h < cfg.fatigue_start_hand:
            return 0
        steps = (h - cfg.fatigue_start_hand) // cfg.fatigue_step_hands + 1
        return min(cfg.fatigue_max_steps, steps)

    def segment(self) -> str:
        """Segmento de lectura para la mano en curso: el
        estado base manda; el cansancio solo segmenta si
        el estado base es NEUTRO."""
        st = self.base_state()
        if st != NEUTRO:
            return st
        if self.fatigue_steps() > 0:
            return CANSANCIO
        return NEUTRO

    def policy_for_hand(self) -> Policy:
        if not self.config.enabled:
            return self.base_policy
        if self._cached_hand == self.hands_recorded and (
            self._cached_policy is not None
        ):
            return self._cached_policy
        deltas: dict[str, float] = {}
        st = self.base_state()
        src = (
            TILT_DELTAS if st == TILT
            else WINNER_DELTAS if st == GANADOR_SUELTO
            else {}
        )
        for k, v in src.items():
            deltas[k] = deltas.get(k, 0.0) + v
        steps = self.fatigue_steps()
        for k, v in FATIGUE_STEP_DELTAS.items():
            deltas[k] = deltas.get(k, 0.0) + v * steps
        inten = self.config.intensity
        overrides = {}
        for knob, delta in deltas.items():
            if delta == 0.0:
                continue
            lo, hi = DRIFT_CLAMPS[knob]
            raw = getattr(self.base_policy, knob) + delta * inten
            overrides[knob] = min(hi, max(lo, raw))
        policy = (
            dataclasses.replace(self.base_policy, **overrides)
            if overrides
            else self.base_policy
        )
        self._cached_hand = self.hands_recorded
        self._cached_policy = policy
        seg = self.segment()
        self.exposure[seg] = self.exposure.get(seg, 0) + 1
        return policy

    # -- registro del resultado de la mano ------------------
    def record_hand(self, delta_bb: float) -> None:
        cfg = self.config
        was_tilt = self.hands_recorded < self._tilt_until
        self.hands_recorded += 1
        self.session_net_bb += delta_bb
        self._recent.append(delta_bb)
        if self.session_net_bb >= cfg.winner_arm_bb:
            self._winner_armed = True
        if cfg.enabled:
            trigger = delta_bb <= -cfg.tilt_hand_loss_bb or (
                len(self._recent) == cfg.tilt_window_hands
                and sum(self._recent) <= -cfg.tilt_window_loss_bb
            )
            if trigger:
                self._tilt_until = (
                    self.hands_recorded + cfg.tilt_duration_hands)
                if not was_tilt:
                    self.tilt_episodes += 1
        self._cached_policy = None
