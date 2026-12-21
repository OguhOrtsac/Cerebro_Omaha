"""Modelos de Hold'em del Super Panel: los nuestros y los Shanky.

Hasta v2.12 el catálogo de Hold'em del panel eran solo los dos
perfiles de ``holdem_brain`` (EQUILIBRADO y AGRESIVO), producidos
por las marchas del selector vía ``HOLDEM_PROFILE_BY_GEAR``. Por
pedido del Ingeniero (2026-12-08: «Chucky ya tenía todos los
perfiles, incluidos muchos de MTT... hay que pasarlos a ser
nuestros, con nuestra programación, y subirlos al cerebro para
tener de dónde escoger»), los perfiles Shanky de Hold'em se
suman como MODELOS SELECCIONABLES: los ejecuta NUESTRO
intérprete PPL (``plo6_engine.ppl`` + la traducción no-limit de
``plo6_engine.holdem_profiles``) sobre el estado vivo de la
mesa, y el cambio de modelo sigue el mecanismo de siempre del
panel (pendiente → entra en la siguiente mano), con un segundo
candado aquí: el modelo de un asiento queda FIJADO por mano en
el enchufe (la primera decisión de la mano lo fija; un cambio a
mitad de mano no se cuela ni aunque la sincronización del panel
escriba la selección nueva antes de que la mano cierre).

ORDEN DEL CATÁLOGO (pedido del Ingeniero): primero los DEFAULT
actuales (EQUILIBRADO, AGRESIVO — sin tocar), después «los dos
que le siguen», etiquetados como RECOMENDADOS (en verde en el
panel): Shapeshifter v.17 para cash y MillenniumMTTv.49 para
MTT — los dos que el laboratorio de Hold'em dejó señalados
(``docs/holdem_mejora.md`` del proyecto: shapeshifter, el modelo
elegido en cash, +21.51 ± 11.99 bb/100 como héroe; Millennium,
la referencia MTT por linaje, SIN MEDIR como héroe de torneo).
Después, todos los demás: cash primero y MTT/SNG después,
alfabéticos dentro de cada grupo.

CLASIFICACIÓN cash/MTT: la de origen de la librería Shanky
(los dos paquetes del autor: HoldemCashprofiles y
HoldemTourneyProfiles), completada por el contenido en los que
venían sueltos (kamakazi se declara «Cash v1» en su texto;
itmstrike y sng son de torneo por nombre y reglas de stack;
ticketmaster decide por stacksize en 40+ reglas: es de SNG).
Excluidos, declarados: ``optionsdoodle``/``optionsmtt`` (juegos
de opciones de otros perfiles, 0 reglas: no son perfiles) y
``holdem.ppl``/``mtt.ppl`` (binarios compilados del bot
original: nuestro intérprete lee texto, no binario).

Los textos viven en ``data/shanky_holdem/`` del repo y se
parsean UNA vez (caché); cada asiento con modelo Shanky tiene
su jugador (variables de usuario por mano) en este almacén.
"""

from __future__ import annotations

import threading
from pathlib import Path

from plo6_engine.cards import as_cards
from plo6_engine.holdem_profiles import HoldemProfilePlayer
from plo6_engine.ppl import PPLState, load_profile

#: Los dos perfiles de siempre de ``holdem_brain`` (los produce
#: la marcha vía HOLDEM_PROFILE_BY_GEAR; aquí solo se listan).
DEFAULT_HOLDEM_MODELS: tuple[dict, ...] = (
    {"id": "EQUILIBRADO", "label": "Equilibrado",
     "kind": "nuestro", "recomendado": False},
    {"id": "AGRESIVO", "label": "Agresivo",
     "kind": "nuestro", "recomendado": False},
)

#: Registro Shanky: clave -> (archivo, tipo, nombre visible).
#: El id de modelo del panel es «SHANKY_» + clave.
SHANKY_REGISTRY: dict[str, tuple[str, str, str]] = {
    # --- cash ---
    "SHAPESHIFTER": ("shapeshifter v.17.txt", "cash", "Shapeshifter v.17"),
    "SIXPACK": ("6pack.txt", "cash", "6-Pack"),
    "BEEP": ("beep.txt", "cash", "Beep (demostración)"),
    "DOODLE": ("doodle.txt", "cash", "Doodle"),
    "FIXED_LIMIT_HU": ("fixedlimitheadsup.txt", "cash",
                       "Fixed Limit Heads-Up"),
    "GRINDER": ("Grinder.txt", "cash", "Grinder"),
    "KAMAKAZI": ("kamakazi.txt", "cash", "Kamakazi Cash"),
    "LITTLEGREEN": ("littlegreen.txt", "cash", "Little Green"),
    "LITTLEGREEN2": ("littlegreen2.txt", "cash", "Little Green 2"),
    "LUCKY1_6MAX": ("Lucky1_6max.txt", "cash", "Lucky1 6-max"),
    "MODERNMIKECASH": ("modernmikecash.txt", "cash", "Modern Mike Cash"),
    "TIGHTTOM": ("tighttom.txt", "cash", "Tight Tom"),
    "TIMIDTOM": ("timidtom.txt", "cash", "Timid Tom"),
    "TRAPPERTOM": ("trappertom.txt", "cash", "Trapper Tom"),
    "TRICKYTOM": ("trickytom.txt", "cash", "Tricky Tom"),
    "TYRANTTOM": ("tyranttom.txt", "cash", "Tyrant Tom"),
    "WILDBILL": ("wildbill.txt", "cash", "Wild Bill"),
    # --- MTT / SNG ---
    "MILLENNIUM_MTT": ("MillenniumMTTv.49.txt", "mtt",
                       "Millennium MTT v.49"),
    "GUSHANSEN_MTT": ("GusHansenMTT.txt", "mtt", "Gus Hansen MTT"),
    "ITMSTRIKE_A": ("itmstrikeA.txt", "mtt", "ITM Strike A"),
    "ITMSTRIKE_C": ("itmstrikeC.txt", "mtt", "ITM Strike C"),
    "KILLPHIL_MTT": ("KillPhilMTT.txt", "mtt", "Kill Phil MTT"),
    "LION_MTT": ("LionMTTv.10.txt", "mtt", "Lion MTT v.10"),
    "LOOSENLUCKY_MTT": ("Loosenluckymtt.txt", "mtt", "Loosen Lucky MTT"),
    "MINISTACKER_MTT": ("MinestackerMTTv.7.3.txt", "mtt",
                        "Minestacker MTT v.7.3"),
    "MODERNMIKE_MTT": ("modernmikemtt.txt", "mtt", "Modern Mike MTT"),
    "MTT": ("mtt.txt", "mtt", "MTT"),
    "SEVEN": ("Sevenv.2.txt", "mtt", "Seven v.2"),
    "SNG": ("sng.txt", "mtt", "SNG"),
    "THEFIXER_SNG": ("TheFixerSNG.txt", "mtt", "The Fixer SNG"),
    "TICKETMASTER": ("ticketmaster.txt", "mtt", "TicketMaster"),
    "TICKETMASTER3": ("ticketmaster3.txt", "mtt", "TicketMaster 3"),
    "TICKETMASTER5": ("ticketmaster5.txt", "mtt", "TicketMaster 5"),
    "WEBBER_MTT": ("WebberMtt.txt", "mtt", "Webber MTT"),
    "WILDBILL_MTT": ("wildbillmtt.txt", "mtt", "Wild Bill MTT"),
}

#: Los dos recomendados del laboratorio, en este orden (cash
#: primero, MTT después), justo tras los defaults.
RECOMMENDED_KEYS: tuple[str, ...] = ("SHAPESHIFTER", "MILLENNIUM_MTT")

_PREFIX = "SHANKY_"


def shanky_model_id(key: str) -> str:
    return _PREFIX + key


def is_shanky_model(model) -> bool:
    return isinstance(model, str) and model.startswith(_PREFIX) \
        and model[len(_PREFIX):] in SHANKY_REGISTRY


def shanky_key(model: str) -> str:
    return str(model)[len(_PREFIX):]


def holdem_model_catalog() -> list[dict]:
    """El catálogo de modelos de Hold'em del panel, EN ORDEN:
    defaults nuestros, los dos recomendados (con su bandera
    ``recomendado`` para pintarlos en verde), y todos los demás
    Shanky (cash y luego MTT, alfabéticos por nombre visible
    dentro de cada grupo)."""
    out: list[dict] = [dict(m) for m in DEFAULT_HOLDEM_MODELS]
    for key in RECOMMENDED_KEYS:
        _file, kind, name = SHANKY_REGISTRY[key]
        out.append({
            "id": shanky_model_id(key),
            "label": f"Shanky · {name} ({'cash' if kind == 'cash' else 'MTT'})",
            "kind": kind, "recomendado": True,
        })
    rest = [k for k in SHANKY_REGISTRY if k not in RECOMMENDED_KEYS]
    for kind in ("cash", "mtt"):
        group = sorted(
            (k for k in rest if SHANKY_REGISTRY[k][1] == kind),
            key=lambda k: SHANKY_REGISTRY[k][2].lower())
        for key in group:
            _file, _kind, name = SHANKY_REGISTRY[key]
            out.append({
                "id": shanky_model_id(key),
                "label": f"Shanky · {name} "
                         f"({'cash' if kind == 'cash' else 'MTT'})",
                "kind": kind, "recomendado": False,
            })
    return out


def default_profiles_dir() -> Path:
    """``data/shanky_holdem`` junto a la raíz del repo."""
    return Path(__file__).resolve().parent.parent / "data" / "shanky_holdem"


class HoldemModelStore:
    """Selecciones de modelo Shanky por asiento + jugadores.

    Solo guarda modelos SHANKY_*: los dos perfiles nuestros no
    viven aquí (los sigue produciendo la marcha, como siempre).
    ``set_selection`` con un modelo no-Shanky (o None) LIMPIA la
    selección del asiento: el asiento vuelve a la ruta de
    marchas. La sincronización del panel llama esto con el
    modelo YA APLICADO de la asignación (nunca con el
    pendiente), así que el cambio entra en la siguiente mano
    por el mecanismo del panel; y ``model_for_hand`` además
    FIJA el modelo por (mesa, asiento, mano): dentro de una
    mano, la selección que valga al pedir la primera decisión
    es la que decide TODA la mano.
    """

    def __init__(self, profiles_dir=None) -> None:
        self._dir = Path(profiles_dir) if profiles_dir \
            else default_profiles_dir()
        self._lock = threading.RLock()
        self._selections: dict[tuple[int, int], str] = {}
        self._pinned: dict[tuple[int, int], tuple[object, str]] = {}
        self._profiles: dict[str, object] = {}
        self._players: dict[tuple[int, int, str], HoldemProfilePlayer] = {}
        self._player_hand: dict[tuple[int, int, str], object] = {}

    # ------------------------------------------------------
    # selecciones
    # ------------------------------------------------------
    def set_selection(self, table_id: int, seat: int, model) -> None:
        key = (int(table_id), int(seat))
        with self._lock:
            if is_shanky_model(model):
                self._selections[key] = str(model)
            else:
                self._selections.pop(key, None)

    def selection(self, table_id: int, seat: int) -> str | None:
        with self._lock:
            return self._selections.get((int(table_id), int(seat)))

    def model_for_hand(self, table_id: int, seat: int,
                       hand_key) -> str | None:
        """El modelo Shanky del asiento PARA ESTA MANO (fijado:
        la primera llamada de la mano fija el valor; las
        siguientes devuelven el mismo aunque la selección
        cambie a mitad de mano). Sin selección Shanky -> None
        (manda la ruta de marchas de siempre)."""
        key = (int(table_id), int(seat))
        with self._lock:
            pinned = self._pinned.get(key)
            if pinned is not None and pinned[0] == hand_key:
                return pinned[1]
            model = self._selections.get(key)
            if model is None:
                self._pinned.pop(key, None)
                return None
            self._pinned[key] = (hand_key, model)
            return model

    # ------------------------------------------------------
    # perfiles y jugadores
    # ------------------------------------------------------
    def profile(self, model: str):
        """El perfil PPL parseado del modelo (caché por modelo)."""
        key = shanky_key(model)
        with self._lock:
            prof = self._profiles.get(key)
            if prof is None:
                fname = SHANKY_REGISTRY[key][0]
                prof = load_profile(self._dir / fname)
                self._profiles[key] = prof
            return prof

    def player(self, table_id: int, seat: int, model: str,
               hand_key, *, seed: int = 0) -> HoldemProfilePlayer:
        """El jugador del asiento para ese modelo: uno por
        (mesa, asiento, modelo), con sus variables de usuario
        reiniciadas al cambiar la mano."""
        pkey = (int(table_id), int(seat), str(model))
        with self._lock:
            player = self._players.get(pkey)
            if player is None:
                player = HoldemProfilePlayer(
                    self.profile(model), seed=seed,
                    name=SHANKY_REGISTRY[shanky_key(model)][2])
                self._players[pkey] = player
            if self._player_hand.get(pkey) != hand_key:
                player.new_hand((int(table_id), hand_key), int(seat))
                self._player_hand[pkey] = hand_key
            return player


# ----------------------------------------------------------------------
# El estado PPL desde la foto viva de la sesión
# ----------------------------------------------------------------------

_STREET_ORDER = ("preflop", "flop", "turn", "river")


def _mapped_log(action_log) -> list[tuple[str, int, str]]:
    """El log de la sesión -> [(calle, asiento, tipo)] con el
    tipo del banco: la primera acción agresiva de la calle es
    «bet» y las siguientes «raise» (la sesión registra ambas
    como «raise»). Los posteos de ciegas no son acciones del
    juego y quedan fuera, como en el banco."""
    out: list[tuple[str, int, str]] = []
    bet_level: dict[str, float] = {}
    for e in action_log or ():
        seat = e.get("seat")
        kind = e.get("kind")
        street = e.get("street")
        if seat is None or street is None:
            continue
        if kind == "raise":
            level = bet_level.get(street, 0.0)
            mapped = "bet" if level <= 0 else "raise"
            bet_level[street] = float(e.get("raise_to") or 0.0)
            out.append((street, int(seat), mapped))
        elif kind in ("call", "check", "fold"):
            out.append((street, int(seat), kind))
    return out


def build_ppl_state(*, snap: dict, hero_seat: int, hero_cards,
                    position, still_to_act: int,
                    to_call: float | None = None) -> PPLState:
    """Construye el ``PPLState`` del héroe desde la foto de la
    sesión (``TableSession.snapshot()``): el MISMO estado vivo
    que alimenta a ``holdem_brain``, traducido al vocabulario
    del intérprete como hace el adaptador del banco justo
    (``HoldemPPLTable._build_state``).

    Aproximaciones declaradas (el enchufe no guarda más):
    ``opponents_on_flop`` = rivales que no foldearon preflop
    (exacto salvo salidas de mesa a mitad de mano), y las
    posiciones preflop de raiser/caller se numeran sobre el
    orden teórico de acción (desde el primer actor preflop),
    igual que en el banco.
    """
    seats = snap["seats"]
    hero_row = next(s for s in seats if s["seat"] == hero_seat)
    board = list(snap.get("board") or [])
    street = str(snap["street"])
    occupied = [s["seat"] for s in seats if s["kind"] != "empty"]
    live = [s["seat"] for s in seats
            if s["kind"] != "empty" and not s["folded"]]
    rivals_live = [s for s in live if s != hero_seat]

    log = _mapped_log(snap.get("action_log"))
    counts: dict[str, dict[str, int]] = {}
    for st_name, _seat, kind in log:
        bucket = counts.setdefault(
            st_name, {"bets": 0, "raises": 0, "calls": 0,
                      "checks": 0, "folds": 0})
        bucket[{"bet": "bets", "raise": "raises", "call": "calls",
                "check": "checks", "fold": "folds"}[kind]] += 1
    hero_actions = [(st_name, kind) for st_name, s, kind in log
                    if s == hero_seat]

    # Orden teórico preflop (1 = primero en actuar): desde el
    # botón, BTN/SB/BB y el primer actor es el siguiente del BB
    # (en mesa de 2 y 3, el botón).
    button = snap.get("button")
    if button in occupied:
        rotated = occupied[occupied.index(button):] \
            + occupied[:occupied.index(button)]
    else:
        rotated = list(occupied)
    if len(rotated) <= 3:
        pre_order = rotated
    else:
        pre_order = rotated[3:] + rotated[:3]

    def pos_index(seat):
        return pre_order.index(seat) + 1 if seat in pre_order else None

    pre = [(s, k) for st_name, s, k in log if st_name == "preflop"]
    raisers = [s for s, k in pre if k in ("bet", "raise")]
    callers = [s for s, k in pre if k == "call"]
    street_log = [(s, k) for st_name, s, k in log if st_name == street]
    last_hero = max((i for i, (s, _k) in enumerate(street_log)
                     if s == hero_seat), default=-1)
    raises_since = sum(1 for s, k in street_log[last_hero + 1:]
                       if k in ("bet", "raise") and s != hero_seat)
    last_aggro = max((i for i, (_s, k) in enumerate(street_log)
                      if k in ("bet", "raise")), default=-1)
    calls_since = sum(1 for _s, k in street_log[last_aggro + 1:]
                      if k == "call")

    # Posición relativa en la calle: orden cíclico desde el
    # primer actor de la calle (el de la primera acción del
    # log de la calle; si nadie actuó, preflop manda el orden
    # teórico y postflop el primer vivo tras el botón).
    if street_log:
        first_actor = street_log[0][0]
    elif street == "preflop":
        first_actor = pre_order[0] if pre_order else hero_seat
    else:
        first_actor = rotated[1] if len(rotated) > 1 else hero_seat
    order = []
    if first_actor in occupied:
        i = occupied.index(first_actor)
        order = occupied[i:] + occupied[:i]
    live_order = [s for s in order if s in live]
    if hero_seat in live_order:
        idx = live_order.index(hero_seat)
        rel = "first" if idx == 0 else (
            "last" if idx == len(live_order) - 1 else "middle")
    else:
        rel = "middle"

    folded_preflop = {s for st_name, s, k in log
                      if st_name == "preflop" and k == "fold"}
    opponents_on_flop = sum(
        1 for s in occupied
        if s != hero_seat and s not in folded_preflop)

    row_by_seat = {s["seat"]: s for s in seats}
    return PPLState(
        street=street,
        hand=tuple(as_cards(list(hero_cards))),
        board=tuple(as_cards(board)),
        flop_board=tuple(as_cards(board[:3])) if len(board) >= 3 else (),
        turn_board=tuple(as_cards(board[:4])) if len(board) >= 4 else (),
        pot=float(snap["pot_total"]),
        to_call=float(to_call if to_call is not None
                      else (hero_row.get("to_call") or 0.0)),
        hero_stack=float(hero_row["stack"] or 0.0),
        hero_committed_street=float(hero_row["street_bet"] or 0.0),
        total_invested=float(hero_row["hand_bet"] or 0.0),
        current_bet=float(snap["current_bet"] or 0.0),
        last_raise_size=snap.get("last_raise_size"),
        big_blind=float(snap["big_blind"] or 1.0),
        position_name=position,
        position_rel=rel,
        num_opponents=len(rivals_live),
        opponents_at_table=max(0, len(occupied) - 1),
        opponents_on_flop=opponents_on_flop,
        still_to_act=int(still_to_act),
        opponent_stacks=tuple(
            float(row_by_seat[s]["stack"] or 0.0) for s in rivals_live),
        opponent_is_allin=any(
            float(row_by_seat[s]["stack"] or 0.0) <= 0
            and float(row_by_seat[s]["hand_bet"] or 0.0) > 0
            for s in rivals_live),
        street_counts=counts,
        hero_actions=hero_actions,
        first_raiser_position=pos_index(raisers[0]) if raisers else None,
        last_raiser_position=pos_index(raisers[-1]) if raisers else None,
        first_caller_position=pos_index(callers[0]) if callers else None,
        last_caller_position=pos_index(callers[-1]) if callers else None,
        opponent_called_on_flop=any(
            st_name == "flop" and s != hero_seat and k == "call"
            for st_name, s, k in log),
        opponent_called_on_turn=any(
            st_name == "turn" and s != hero_seat and k == "call"
            for st_name, s, k in log),
        raises_since_last_play=raises_since,
        calls_since_last_raise=calls_since,
        preflop_last_aggressor_is_hero=bool(raisers)
        and raisers[-1] == hero_seat,
    )
