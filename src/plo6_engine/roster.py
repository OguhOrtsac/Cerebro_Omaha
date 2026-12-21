"""ROSTER de cerebros seleccionables por asiento (punto único de
verdad) y adopción de los perfiles Shanky como perfiles «_pro».

Orden del usuario (2026-11-05): los perfiles de Shanky — ya
traducidos por el intérprete PPL (``ppl.py``) — se ADOPTAN como
perfiles propios derivados con sufijo «_pro» (p. ej.
``Cash_plo5_pro``): «son nuestros». La selección de cerebro por
asiento (un combo en el programa; esta tabla en código) ofrece:

- ``mi_cerebro``: nuestro cerebro (``brain.decide``), etiquetado
  «Mi cerebro», con sus perfiles SEGURO/EQUILIBRADO/AGRESIVO como
  sub-opción.
- Los 8 perfiles Shanky ORIGINALES (directorio de perfiles): como
  rivales no ven nada del equipo — y NO pueden sentarse en el
  equipo, porque no tienen la capa de equipo.
- Los 8 perfiles «_pro» adoptados (directorio de copias _pro): el
  mismo intérprete sobre la copia adoptada del archivo (idéntica
  al original salvo la neutralización declarada del defecto de
  torneo — ver ``tools/build_pro_profiles.py`` y
  ``docs/perfiles_pro.md``).

LA VERDAD TÉCNICA de la «visión de equipo» del _pro:

- Las reglas PPL no pueden referenciar las cartas de un compañero
  (el lenguaje no lo expresa) y aquí NO se reescribe ni una regla
  ni se toca la semántica del intérprete.
- La visión es NUESTRA capa de equipo medida (``team_policy``,
  ``docs/colisiones_equipo.md``) aplicada como envoltorio SOBRE la
  decisión del perfil cuando — y solo cuando — el asiento juega en
  una sesión de equipo y el conductor le pasa el contexto de
  pareja (las cartas del compañero): si una regla medida dicta un
  ajuste para ese asiento, el ajuste se aplica sobre la acción del
  perfil y queda DECLARADO en la explicación; si ninguna regla
  medida aplica, decide el perfil intacto.
- Sin contexto de equipo, un _pro decide IDÉNTICO a su original:
  el envoltorio ni se invoca (pase directo al intérprete).

Cómo se traduce una recomendación medida a ajuste de acción
(declarado, sin inventar política nueva):

- ``YIELD`` (ceder: la colisión de tercias medida): si el perfil
  igualaba o subía, cede — FOLD si hay apuesta que igualar, CHECK
  si la opción era gratis. Si ya se retiraba o pasaba, no cambia.
- ``CONTINUE`` (seguir: la certeza de bloqueo medida): si el
  perfil se retiraba, iguala (su motivo para retirarse con color
  no-mayor era el color mayor posible, y el as de ese palo está
  en casa: la pérdida contra color mayor medida es exactamente
  0). Si ya seguía, no cambia. La capa NUNCA convierte un check
  en apuesta: el estudio midió la certeza, no una política de
  apuesta, y lo no medido no se rellena.

La capa opera en PAREJA (un compañero), como el modo equipo del
programa y la configuración C del banco; con otro número de
compañeros se abstiene (pase directo, declarado).

Todo en fichas / ciegas grandes (la moneda del intérprete).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .brain import Action, Decision, DecisionState
from .brain import decide as brain_decide
from .cards import CardLike
from .pair import analyze_pair
from .ppl import PPLPlayer, PPLState, load_profile
from .semillas import OrdinalesDecision, semilla_decision
from .team_policy import (
    CONTINUE,
    YIELD,
    advise_team_spot,
)

__all__ = [
    "MI_CEREBRO_ID",
    "MI_CEREBRO_NAME",
    "BRAIN_PROFILES",
    "KIND_NUESTRO",
    "KIND_SHANKY",
    "KIND_PRO",
    "KIND_RIVAL_DB",
    "BrainEntry",
    "TeamContext",
    "BrainPlayer",
    "ProPlayer",
    "default_profiles_dir",
    "default_pro_dir",
    "list_brains",
    "get_brain",
    "brain_ids",
    "list_db_rival_brains",
    "db_rival_brain_ids",
    "get_db_rival_brain",
    "make_player",
    "apply_team_layer",
]

MI_CEREBRO_ID = "mi_cerebro"
MI_CEREBRO_NAME = "Mi cerebro"
BRAIN_PROFILES = ("SEGURO", "EQUILIBRADO", "AGRESIVO")

KIND_NUESTRO = "nuestro"
KIND_SHANKY = "shanky"
KIND_PRO = "pro"
# Familia de rivales de DOBLE BOARD (db_rivals.py): cerebros
# propios capaces de doble board, con estilo declarado. Viven en
# un registro APARTE (list_db_rival_brains): no entran al combo
# de board simple de la app ni a list_brains() — existen para los
# bancos de doble board y como cerebros alternativos nuestros en
# esa variante (docs/plo6_doble.md §11).
KIND_RIVAL_DB = "rival_db"

_HERE = Path(__file__).resolve()
_BUNDLED_PROFILES_DIR = _HERE.parents[2] / "shanky-profiles" / "PLO5"
_DEV_PROFILES_DIR = _HERE.parents[3] / "shanky-profiles" / "PLO5"
_BUNDLED_PRO_DIR = _HERE.parents[2] / "shanky-profiles-pro" / "PLO5"
_DEV_PRO_DIR = _HERE.parents[3] / "shanky-profiles-pro" / "PLO5"


def default_profiles_dir() -> Path:
    """Directorio de perfiles originales: el empaquetado junto al
    motor si el paquete lo trae; si no, el del paquete Shanky."""
    if _BUNDLED_PROFILES_DIR.is_dir():
        return _BUNDLED_PROFILES_DIR
    return _DEV_PROFILES_DIR


def default_pro_dir() -> Path:
    """Directorio de copias adoptadas _pro (misma resolución)."""
    if _BUNDLED_PRO_DIR.is_dir():
        return _BUNDLED_PRO_DIR
    return _DEV_PRO_DIR


def pro_id(original_id: str) -> str:
    return f"{original_id}_pro"


# ---------------------------------------------------------------------------
# El catálogo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BrainEntry:
    """Un cerebro seleccionable del combo por asiento."""

    id: str
    name: str
    kind: str  # KIND_NUESTRO | KIND_SHANKY | KIND_PRO | KIND_RIVAL_DB
    team_capable: bool  # ¿puede sentarse EN el equipo (tiene capa)?
    path: Path | None = None  # archivo PPL (None para «Mi cerebro»)
    base_id: str | None = None  # para un _pro: el id de su original
    db_capable: bool = False  # ¿puede jugar DOBLE board (PLO5/PLO6 DB)?
    style: str | None = None  # estilo declarado (familia rival DB)

    def as_dict(self) -> dict:
        out = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "team_capable": self.team_capable,
        }
        if self.path is not None:
            out["file"] = self.path.name
        if self.base_id is not None:
            out["base"] = self.base_id
        if self.kind == KIND_NUESTRO:
            out["brain_profiles"] = list(BRAIN_PROFILES)
        if self.db_capable:
            out["db_capable"] = True
        if self.style is not None:
            out["style"] = self.style
        return out


def list_brains(
    profiles_dir: Path | str | None = None,
    pro_dir: Path | str | None = None,
) -> list[BrainEntry]:
    """El roster completo, en orden de combo: «Mi cerebro», los
    originales por nombre y los _pro por nombre. Solo entran los
    perfiles cuyos archivos existen en disco."""
    pdir = Path(profiles_dir) if profiles_dir else default_profiles_dir()
    qdir = Path(pro_dir) if pro_dir else default_pro_dir()
    entries = [
        BrainEntry(MI_CEREBRO_ID, MI_CEREBRO_NAME, KIND_NUESTRO, True)
    ]
    originals: list[BrainEntry] = []
    if pdir.is_dir():
        for path in sorted(pdir.glob("*.txt")):
            originals.append(BrainEntry(
                path.stem, path.stem, KIND_SHANKY, False, path))
    pros: list[BrainEntry] = []
    if qdir.is_dir():
        known = {e.id for e in originals}
        for path in sorted(qdir.glob("*.txt")):
            stem = path.stem
            base = stem[:-4] if stem.endswith("_pro") else stem
            pros.append(BrainEntry(
                stem, stem, KIND_PRO, True, path,
                base_id=base if base in known else None))
    return entries + originals + pros


def get_brain(
    brain_id: str,
    profiles_dir: Path | str | None = None,
    pro_dir: Path | str | None = None,
) -> BrainEntry:
    for entry in list_brains(profiles_dir, pro_dir):
        if entry.id == brain_id:
            return entry
    known = ", ".join(brain_ids(profiles_dir, pro_dir))
    raise ValueError(
        f"Cerebro desconocido: {brain_id!r} (disponibles: {known}).")


def brain_ids(
    profiles_dir: Path | str | None = None,
    pro_dir: Path | str | None = None,
) -> list[str]:
    return [e.id for e in list_brains(profiles_dir, pro_dir)]


# ---------------------------------------------------------------------------
# Registro de la familia rival de DOBLE BOARD (registro aparte)
# ---------------------------------------------------------------------------


def list_db_rival_brains() -> list[BrainEntry]:
    """La familia de rivales de doble board (``db_rivals.py``),
    como entradas del roster: cerebros propios capaces de doble
    board, con su estilo declarado, SIN capa de equipo
    (``team_capable=False``: un rival jamás ve cartas ajenas).

    Registro separado a propósito: ``list_brains()`` — el combo
    de board simple de la app — queda intacto con sus 17
    cerebros; esta familia existe para los bancos de doble
    board y como cerebros alternativos nuestros en esa variante
    (``docs/plo6_doble.md`` §11)."""
    from .db_rivals import DB_RIVAL_IDS, DB_RIVAL_INFO

    return [
        BrainEntry(
            rival_id,
            DB_RIVAL_INFO[rival_id].name,
            KIND_RIVAL_DB,
            False,
            db_capable=True,
            style=DB_RIVAL_INFO[rival_id].style,
        )
        for rival_id in DB_RIVAL_IDS
    ]


def db_rival_brain_ids() -> list[str]:
    return [e.id for e in list_db_rival_brains()]


def get_db_rival_brain(brain_id: str) -> BrainEntry:
    for entry in list_db_rival_brains():
        if entry.id == brain_id:
            return entry
    known = ", ".join(db_rival_brain_ids())
    raise ValueError(
        f"Rival de doble board desconocido: {brain_id!r} "
        f"(disponibles: {known}).")


# ---------------------------------------------------------------------------
# Contexto de equipo para la capa
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TeamContext:
    """Lo que el conductor de una sesión de equipo le pasa al
    decisor de un asiento de equipo: las cartas del COMPAÑERO (la
    capa opera en pareja), si sigue en la mano, y cuántos rivales
    vivos hay (para medir las equities de la pareja con las cartas
    del equipo muertas). El decisor JAMÁS recibe así las cartas de
    un rival: el contexto solo existe para asientos de equipo."""

    partner_hand: Sequence[CardLike]
    partner_active: bool
    num_opponents: int


# ---------------------------------------------------------------------------
# La capa de equipo medida sobre una decisión ya tomada
# ---------------------------------------------------------------------------


def apply_team_layer(
    decision: Decision,
    state: PPLState,
    team: TeamContext,
    *,
    sims: int = 300,
    seed: int = 0,
) -> tuple[Decision, dict | None]:
    """Aplica la política de equipo medida sobre ``decision``.

    Devuelve (decisión posiblemente ajustada, nota o None). La nota
    existe cuando una regla MEDIDA de ``team_policy`` dispara para
    este asiento, y declara: la regla, la recomendación, su razón
    (con la medición), si la acción cambió y de qué a qué. Sin
    board (preflop) no hay consejo medido: pase directo y sin nota.
    """
    board = tuple(state.board)
    if len(board) < 3:
        return decision, None
    res = analyze_pair(
        [list(state.hand), list(team.partner_hand)],
        boards=list(board),
        num_opponents=max(1, int(team.num_opponents)),
        simulations=int(sims),
        seed=int(seed),
    )
    advice = advise_team_spot(
        [list(state.hand), list(team.partner_hand)],
        list(board),
        [True, bool(team.partner_active)],
        [res["equity_hero1"], res["equity_hero2"]],
    )
    entry = advice[0]
    if entry.get("rule") is None or entry.get("recommendation") not in (
        CONTINUE,
        YIELD,
    ):
        return decision, None

    action = decision.action
    new_action = action
    new_amount = decision.amount
    if entry["recommendation"] == YIELD:
        if action == Action.CALL:
            new_action, new_amount = Action.FOLD, 0.0
        elif action == Action.RAISE:
            if state.to_call > 0:
                new_action, new_amount = Action.FOLD, 0.0
            else:
                new_action, new_amount = Action.CHECK, 0.0
    else:  # CONTINUE
        if action == Action.FOLD:
            new_action, new_amount = Action.CALL, float(state.to_call)

    adjusted = new_action != action
    note = {
        "rule": entry["rule"],
        "recommendation": entry["recommendation"],
        "reason": entry["reason"],
        "adjusted": adjusted,
        "original_action": action.value,
        "final_action": new_action.value,
    }
    if not adjusted:
        return decision, note
    explanation = dict(decision.explanation or {})
    explanation.update({
        "team_rule": note["rule"],
        "team_recommendation": note["recommendation"],
        "team_reason": note["reason"],
        "team_adjusted": True,
        "team_original_action": note["original_action"],
    })
    return Decision(new_action, new_amount, explanation), note


# ---------------------------------------------------------------------------
# Los jugadores (interfaz común: new_hand + decide(PPLState))
# ---------------------------------------------------------------------------


class BrainPlayer:
    """«Mi cerebro» como jugador con la interfaz del intérprete:
    traduce el ``PPLState`` (ciegas grandes) a ``DecisionState``
    (big_blind = 1.0, así las unidades coinciden) y decide con
    ``brain.decide``. Sin contexto de equipo: un asiento rival con
    nuestro cerebro juega SOLO, como la configuración A del banco.

    Con ``policy`` explícita (una foto de Policy — p. ej. la
    marcha elegida para ese asiento en el programa local, ver
    docs/selector_marchas.md) decide con ELLA; sin policy, con el
    perfil de siempre (EQUILIBRADO): la ruta histórica, intacta.
    """

    brain_id = MI_CEREBRO_ID

    def __init__(self, *, profile: str = "EQUILIBRADO", sims: int = 300,
                 seed: int = 0, policy=None) -> None:
        self.name = MI_CEREBRO_ID
        self.display_name = MI_CEREBRO_NAME
        self.brain_profile = str(profile).strip().upper()
        self.brain_policy = policy
        self.sims = int(sims)
        self._seed = int(seed)
        self._hand_no = 0
        self._seat = -1
        self._manos_sin_identidad = 0
        self._ordinals = OrdinalesDecision()
        self.last_decision = None  # no hay regla PPL: decide el cerebro

    def new_hand(self, hand_no=None, seat=-1) -> None:
        if hand_no is None:
            hand_no = self._manos_sin_identidad
            self._manos_sin_identidad += 1
        self._hand_no = hand_no
        self._seat = seat
        self._ordinals.nueva_mano()

    def decide(self, state: PPLState) -> Decision:
        counts = state.street_counts or {}
        street_counts = counts.get(state.street, {})
        hero_aggro_street = sum(
            1 for st, k in (state.hero_actions or [])
            if st == state.street and k in ("bet", "raise"))
        raises_street = max(
            0,
            int(street_counts.get("bets", 0))
            + int(street_counts.get("raises", 0))
            - hero_aggro_street,
        )
        raises_hand = 0
        for st, c in counts.items():
            hero_aggro = sum(
                1 for s2, k in (state.hero_actions or [])
                if s2 == st and k in ("bet", "raise"))
            raises_hand += max(
                0, int(c.get("bets", 0)) + int(c.get("raises", 0)) - hero_aggro)
        last = None
        for st, k in (state.hero_actions or []):
            if st == state.street:
                last = k
        hero_last = {"bet": "bet", "raise": "raise", "call": "call",
                     "check": "check"}.get(last or "")
        invested = float(state.total_invested)
        stack = float(state.hero_stack)
        total_pct = invested / (invested + stack) if invested + stack > 0 else 0.0
        dstate = DecisionState(
            hand=list(state.hand),
            boards=list(state.board),
            num_opponents=max(1, int(state.num_opponents)),
            pot=float(state.pot),
            to_call=float(state.to_call),
            hero_stack=stack,
            hero_committed=float(state.hero_committed_street),
            last_raise_size=state.last_raise_size,
            big_blind=1.0,
            position=state.position_name,
            raises_faced_street=raises_street,
            raises_faced_hand=raises_hand,
            hero_last_action=hero_last,
            raises_since_hero_action=int(state.raises_since_last_play),
            still_to_act=state.still_to_act,
            total_invested_pct=total_pct,
        )
        # A-186: sin contador de llamadas del bloque.
        _ordinal = self._ordinals.siguiente(
            self._hand_no, state.street, self._seat)
        _seed = semilla_decision(
            self._seed, self._hand_no, state.street, self._seat,
            _ordinal, dominio="roster-cerebro")
        if self.brain_policy is not None:
            return brain_decide(
                dstate,
                num_simulations=self.sims,
                seed=_seed,
                policy=self.brain_policy,
            )
        return brain_decide(
            dstate,
            num_simulations=self.sims,
            seed=_seed,
            profile=self.brain_profile,
        )


class ProPlayer:
    """Un perfil adoptado «_pro»: el intérprete PPL intacto sobre la
    copia adoptada, con la capa de equipo medida como envoltorio.

    ``decide(state)`` sin contexto = la decisión del perfil, sin
    tocar (idéntica a la del original salvo la neutralización
    declarada del defecto de torneo en las copias de torneo).
    ``decide(state, team=TeamContext(...))`` = la misma decisión
    pasada por ``apply_team_layer``; la nota queda en
    ``team_note`` (y dentro de la explicación si ajustó). Si la
    capa falla por un spot que no encaja, la decisión del perfil
    pasa intacta y el fallo queda en ``team_error`` — declarado,
    nunca en silencio, y la mano no se rompe por la anotación."""

    def __init__(self, player: PPLPlayer, *, base_id: str | None = None) -> None:
        self.player = player
        self.name = player.name
        self.brain_id = player.name
        self.base_id = base_id
        self.profile = player.profile
        self.last_decision = None
        self.team_note: dict | None = None
        self.team_error: str | None = None
        self.team_errors = 0

    def new_hand(self, hand_no=None, seat=-1) -> None:
        self.player.new_hand(hand_no, seat)
        self.last_decision = None
        self.team_note = None
        self.team_error = None

    def decide(
        self,
        state: PPLState,
        team: TeamContext | None = None,
        *,
        sims: int = 300,
        seed: int = 0,
    ) -> Decision:
        decision = self.player.decide(state)
        self.last_decision = self.player.last_decision
        self.team_note = None
        self.team_error = None
        if team is None:
            return decision
        try:
            decision, note = apply_team_layer(
                decision, state, team, sims=sims, seed=seed)
            self.team_note = note
        except Exception as exc:  # la capa no rompe la mano; se declara
            self.team_error = f"{type(exc).__name__}: {exc}"
            self.team_errors += 1
        return decision


# ---------------------------------------------------------------------------
# La fábrica del combo: nombre → jugador listo
# ---------------------------------------------------------------------------


def make_player(
    brain_id: str,
    *,
    seed: int = 0,
    profiles_dir: Path | str | None = None,
    pro_dir: Path | str | None = None,
    brain_profile: str = "EQUILIBRADO",
    brain_policy=None,
    sims: int = 300,
):
    """Construye el jugador de un cerebro del roster.

    Devuelve un objeto con la interfaz de jugador del proyecto
    (``new_hand()`` + ``decide(PPLState) -> Decision``; el _pro
    acepta además el contexto de equipo): sirve para la app
    (práctica y espectador) y para los bancos (``PPLTable``).
    ``brain_policy`` (solo «Mi cerebro»): la foto Policy con la
    que decide — p. ej. la marcha del asiento en el programa
    local; None = el perfil de siempre."""
    entry = get_brain(brain_id, profiles_dir, pro_dir)
    if entry.kind == KIND_NUESTRO:
        return BrainPlayer(profile=brain_profile, sims=sims, seed=seed,
                           policy=brain_policy)
    assert entry.path is not None
    player = PPLPlayer(load_profile(entry.path), seed=seed, name=entry.id)
    player.brain_id = entry.id  # type: ignore[attr-defined]
    if entry.kind == KIND_PRO:
        return ProPlayer(player, base_id=entry.base_id)
    return player
