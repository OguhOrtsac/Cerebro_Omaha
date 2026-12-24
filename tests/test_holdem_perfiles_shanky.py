"""Enchufe de perfiles Shanky como modelos de Hold'em (2026-12-08).

Pedido del Ingeniero: los perfiles Shanky de Hold'em (cash y
MTT) pasan a ser modelos seleccionables desde el Super Panel,
ejecutados por NUESTRO intérprete PPL, con el cambio en
caliente de siempre (pendiente -> siguiente mano) y sin tocar
los defaults (EQUILIBRADO/AGRESIVO vía marchas) ni Omaha.

Cobertura:
- el catálogo del panel: orden (defaults, los dos
  recomendados en verde, el resto), 37 modelos, y que un
  modelo Shanky NO se traduce a marcha;
- la traducción no-limit del motor (porte del banco justo);
- el constructor del PPLState desde la foto viva;
- el almacén de modelos: fijación por mano y limpieza;
- extremo a extremo por el enchufe: cash con Shapeshifter en
  las cuatro calles, MTT con Millennium y stack corto (con la
  puerta ICM omitida y anotada), la ruta de siempre intacta
  sin modelo Shanky, y el cambio en caliente (la mano en
  curso termina con el perfil anterior; la siguiente ya
  decide con el nuevo).
"""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))

from feed_core import FeedHub  # noqa: E402
from gear_core import GearStore  # noqa: E402
from holdem_model_core import (  # noqa: E402
    HoldemModelStore,
    build_ppl_state,
    holdem_model_catalog,
    is_shanky_model,
)
from panel_core import (  # noqa: E402
    PanelStore,
    gear_for_model,
    model_ids_for_variant,
    models_for_variant,
)
from plo6_engine.cards import as_cards  # noqa: E402
from plo6_engine.holdem_profiles import (  # noqa: E402
    HoldemProfilePlayer,
    to_decision_nl,
)
from plo6_engine.ppl import PPLState, load_profile  # noqa: E402
from plo6_engine.table_session import TableSession  # noqa: E402
from plo6_engine.tables import TableStore, build_table_state  # noqa: E402

SHAPESHIFTER = "SHANKY_SHAPESHIFTER"
MILLENNIUM = "SHANKY_MILLENNIUM_MTT"
DOODLE = "SHANKY_DOODLE"


# =====================================================================
# catálogo del panel
# =====================================================================
class TestCatalogo(unittest.TestCase):
    def test_orden_defaults_recomendados_resto(self):
        cat = holdem_model_catalog()
        ids = [m["id"] for m in cat]
        self.assertEqual(ids[:2], ["EQUILIBRADO", "AGRESIVO"])
        self.assertEqual(ids[2:4], [SHAPESHIFTER, MILLENNIUM])
        self.assertEqual(
            [m["recomendado"] for m in cat[:4]],
            [False, False, True, True])
        self.assertTrue(all(not m["recomendado"] for m in cat[4:]))
        # 2 nuestros + 35 Shanky (17 cash + 18 MTT).
        self.assertEqual(len(cat), 37)
        kinds = [m["kind"] for m in cat[2:]]
        self.assertEqual(kinds.count("cash"), 17)
        self.assertEqual(kinds.count("mtt"), 18)

    def test_el_panel_sirve_el_mismo_catalogo(self):
        self.assertEqual(models_for_variant("HOLDEM"),
                         holdem_model_catalog())
        self.assertIn(SHAPESHIFTER, model_ids_for_variant("HOLDEM"))
        self.assertIn(MILLENNIUM, model_ids_for_variant("HOLDEM"))

    def test_shanky_no_se_traduce_a_marcha(self):
        self.assertIsNone(gear_for_model("HOLDEM", SHAPESHIFTER))
        self.assertEqual(gear_for_model("HOLDEM", "EQUILIBRADO"),
                         "BASE")
        self.assertTrue(is_shanky_model(SHAPESHIFTER))
        self.assertFalse(is_shanky_model("EQUILIBRADO"))
        self.assertFalse(is_shanky_model("SHANKY_NO_EXISTE"))

    def test_omaha_no_se_toca(self):
        self.assertEqual(model_ids_for_variant("PLO5"),
                         ["BASE_C1", "BASE", "SUELTO", "MUY_SUELTO"])


# =====================================================================
# traducción no-limit (motor)
# =====================================================================
def _spec(kind, value=None):
    return SimpleNamespace(kind=kind, value=value)


def _state(**kw):
    base = dict(
        street="preflop", hand=tuple(as_cards(["As", "Kd"])),
        board=(), pot=1.5, to_call=1.0, hero_stack=99.0,
        hero_committed_street=0.0, total_invested=0.0,
        current_bet=1.0, last_raise_size=1.0, big_blind=1.0,
        position_name="BTN", num_opponents=2,
        opponents_at_table=2)
    base.update(kw)
    return PPLState(**base)


class TestTraduccionNL(unittest.TestCase):
    def test_raisemax_es_allin_real(self):
        d = to_decision_nl(_spec("raisemax"), _state())
        self.assertEqual(d.action.value, "RAISE")
        self.assertEqual(d.amount, 99.0)  # todo el stack detrás

    def test_raise_n_es_el_total_de_la_calle(self):
        d = to_decision_nl(_spec("raise_n", 3.0), _state())
        self.assertEqual(d.action.value, "RAISE")
        self.assertEqual(d.amount, 3.0)

    def test_minimo_nolimit_levanta_lo_corto(self):
        # Vigente 4, última subida 3: el mínimo NL es 7. Un
        # raise de 10% del bote quedaría corto y se levanta.
        st = _state(pot=10.0, to_call=4.0, current_bet=4.0,
                    last_raise_size=3.0, hero_stack=100.0)
        d = to_decision_nl(_spec("raise_pct", 10.0), st)
        self.assertEqual(d.action.value, "RAISE")
        self.assertEqual(d.amount, 7.0)

    def test_fold_y_call_sin_nada_que_igualar_son_check(self):
        st = _state(to_call=0.0, current_bet=0.0, pot=2.0)
        self.assertEqual(
            to_decision_nl(_spec("fold"), st).action.value, "CHECK")
        self.assertEqual(
            to_decision_nl(_spec("call"), st).action.value, "CHECK")

    def test_sin_regla_disparada_default_del_interprete(self):
        # littlegreen solo trae reglas preflop: en river no
        # dispara nada y manda el default declarado.
        store = HoldemModelStore()
        player = store.player(1, 1, "SHANKY_LITTLEGREEN", 1)
        st = _state(street="river",
                    board=tuple(as_cards(["Qc", "7d", "2s", "9h", "3c"])),
                    to_call=5.0, current_bet=5.0)
        self.assertEqual(player.decide(st).action.value, "FOLD")
        st2 = _state(street="river",
                     board=tuple(as_cards(["Qc", "7d", "2s", "9h", "3c"])),
                     to_call=0.0, current_bet=0.0)
        self.assertEqual(player.decide(st2).action.value, "CHECK")


# =====================================================================
# el PPLState desde la foto viva
# =====================================================================
class TestEstadoPPL(unittest.TestCase):
    def _snap(self):
        seats = [
            {"seat": 1, "kind": "yo", "name": "Yo", "stack": 96.0,
             "street_bet": 3.0, "hand_bet": 3.0, "folded": False,
             "to_call": 0.0},
            {"seat": 2, "kind": "rival", "name": "R1", "stack": 97.0,
             "street_bet": 3.0, "hand_bet": 3.0, "folded": False,
             "to_call": 0.0},
            {"seat": 3, "kind": "rival", "name": "R2", "stack": 99.0,
             "street_bet": 1.0, "hand_bet": 1.0, "folded": True,
             "to_call": None},
        ]
        log = [
            {"seq": 0, "hand": 1, "street": "preflop", "seat": 2,
             "kind": "post", "action": "post", "amount": 0.5,
             "raise_to": None},
            {"seq": 1, "hand": 1, "street": "preflop", "seat": 3,
             "kind": "post", "action": "post", "amount": 1.0,
             "raise_to": None},
            {"seq": 2, "hand": 1, "street": "preflop", "seat": 1,
             "kind": "raise", "action": "raise", "amount": 3.0,
             "raise_to": 3.0},
            {"seq": 3, "hand": 1, "street": "preflop", "seat": 2,
             "kind": "call", "action": "call", "amount": 2.5,
             "raise_to": None},
            {"seq": 4, "hand": 1, "street": "preflop", "seat": 3,
             "kind": "fold", "action": "fold", "amount": 0.0,
             "raise_to": None},
        ]
        return {"seats": seats, "board": [], "street": "preflop",
                "pot_total": 7.0, "current_bet": 3.0,
                "last_raise_size": 2.0, "big_blind": 1.0,
                "button": 1, "action_log": log, "hand_number": 1}

    def test_campos_clave(self):
        st = build_ppl_state(snap=self._snap(), hero_seat=1,
                             hero_cards=["As", "Ah"], position="BTN",
                             still_to_act=0, to_call=0.0)
        self.assertEqual(st.street, "preflop")
        self.assertEqual(st.pot, 7.0)
        self.assertEqual(st.hero_committed_street, 3.0)
        self.assertEqual(st.total_invested, 3.0)
        self.assertEqual(st.num_opponents, 1)  # el 3 foldeó
        self.assertEqual(st.opponents_on_flop, 1)
        self.assertEqual(st.counts("preflop")["raises"], 0)
        self.assertEqual(st.counts("preflop")["bets"], 1)  # la apertura
        self.assertEqual(st.counts("preflop")["calls"], 1)
        self.assertEqual(st.counts("preflop")["folds"], 1)
        self.assertEqual(st.hero_actions, [("preflop", "bet")])
        # Orden teórico 3-max: BTN(1) actúa primero -> posición 1.
        self.assertEqual(st.first_raiser_position, 1)
        self.assertTrue(st.preflop_last_aggressor_is_hero)


# =====================================================================
# el almacén: fijación por mano
# =====================================================================
class TestAlmacen(unittest.TestCase):
    def test_fijacion_por_mano(self):
        store = HoldemModelStore()
        store.set_selection(7, 1, SHAPESHIFTER)
        self.assertEqual(store.model_for_hand(7, 1, 10), SHAPESHIFTER)
        # Cambio a mitad de la mano 10: la mano sigue con el anterior.
        store.set_selection(7, 1, DOODLE)
        self.assertEqual(store.model_for_hand(7, 1, 10), SHAPESHIFTER)
        # La mano 11 ya decide con el nuevo.
        self.assertEqual(store.model_for_hand(7, 1, 11), DOODLE)

    def test_modelo_nuestro_limpia_la_seleccion(self):
        store = HoldemModelStore()
        store.set_selection(7, 1, SHAPESHIFTER)
        store.set_selection(7, 1, "EQUILIBRADO")
        self.assertIsNone(store.selection(7, 1))
        self.assertIsNone(store.model_for_hand(7, 1, 3))

    def test_jugador_reinicia_variables_por_mano(self):
        store = HoldemModelStore()
        p1 = store.player(7, 1, SHAPESHIFTER, 10)
        p1.uservars["userx"] = True
        p2 = store.player(7, 1, SHAPESHIFTER, 11)
        self.assertIs(p1, p2)
        self.assertEqual(p2.uservars, {})


# =====================================================================
# extremo a extremo por el enchufe
# =====================================================================
class Host:
    def __init__(self, tmp, *, advice_sims=150):
        self.db_path = str(Path(tmp) / "tables.sqlite")
        self.store = TableStore(self.db_path)
        self.sessions: dict[int, TableSession] = {}
        self._sessions_lock = threading.Lock()
        self.bumps: list[int] = []
        self.gears = GearStore(
            config_path=str(Path(tmp) / "gear_config.json"))
        self.models = HoldemModelStore()
        self.hub = FeedHub(
            get_table=self.get_table,
            get_session=self.get_session,
            reset_session=self.reset_session,
            get_photo=self.photo,
            bump=self.bumps.append,
            reseat=self.reseat,
            set_stacks=self.set_stacks,
            set_big_blind=self.set_big_blind,
            config_path=str(Path(tmp) / "feed_config.json"),
            advice_sims=advice_sims,
            gear_store=self.gears,
            holdem_model_store=self.models,
        )

    def _store(self):
        return TableStore(self.db_path)

    def reseat(self, table_id, cast):
        store = self._store()
        try:
            table = store.get_table(int(table_id))
            for s in table["seats"]:
                if s["kind"] != "empty":
                    store.unseat(int(table_id), s["seat"])
            for seat in sorted(cast):
                c = cast[seat]
                store.seat_player(int(table_id), seat, c["kind"],
                                  c["name"], stack_bb=c["stack"])
        finally:
            store.close()

    def set_stacks(self, table_id, stacks):
        store = self._store()
        try:
            for seat, stack in stacks.items():
                store.set_stack(int(table_id), int(seat), float(stack))
        finally:
            store.close()

    def set_big_blind(self, table_id, big_blind):
        store = self._store()
        try:
            store.set_big_blind(int(table_id), float(big_blind))
        finally:
            store.close()

    def get_table(self, table_id):
        store = self._store()
        try:
            return store.get_table(int(table_id))
        except Exception:
            return None
        finally:
            store.close()

    def get_session(self, table):
        with self._sessions_lock:
            if table["id"] not in self.sessions:
                self.sessions[table["id"]] = TableSession(table)
            return self.sessions[table["id"]]

    def reset_session(self, table_id):
        with self._sessions_lock:
            self.sessions.pop(int(table_id), None)

    def photo(self, table_id):
        store = self._store()
        try:
            table = store.get_table(int(table_id))
        finally:
            store.close()
        photo = build_table_state(table, self.get_session(table).snapshot())
        photo["feed"] = self.hub.status(int(table_id))
        return photo

    def make_table(self, *, stack=100.0, bb=1.0):
        table = self.store.create_table("Mesa holdem", "HOLDEM",
                                        big_blind=bb)
        tid = table["id"]
        self.store.seat_player(tid, 1, "yo", "Yo", stack_bb=stack)
        self.store.seat_player(tid, 2, "rival", "Rival 1",
                               stack_bb=stack)
        self.store.seat_player(tid, 3, "rival", "Rival 2",
                               stack_bb=stack)
        return tid

    def snap(self, table_id):
        return self.get_session(self.get_table(table_id)).snapshot()


class Driver:
    def __init__(self, hub, table_id, session="test-s"):
        self.hub = hub
        self.table_id = table_id
        self.session = session
        self.seq = 0

    def send(self, event, *, internal=False):
        self.seq += 1
        full = {"table": self.table_id, "session": self.session,
                "seq": self.seq, **event}
        status, payload = self.hub.apply_event(full, internal=internal)
        if not payload.get("ok"):
            self.seq -= 1
        return status, payload


def cast(stack):
    return [
        {"seat": 1, "kind": "yo", "name": "Yo", "stack": stack},
        {"seat": 2, "kind": "rival", "name": "Rival 1",
         "stack": stack},
        {"seat": 3, "kind": "rival", "name": "Rival 2",
         "stack": stack},
    ]


def abre_mano(d: Driver, *, hand_id="h1", cards=("As", "Ah"),
              stack=100.0, formato=None):
    ev = {"type": "snapshot", "variant": "HOLDEM", "big_blind": 1.0,
          "seats": cast(stack), "hand": None}
    if formato:
        ev["format"] = formato
    st, pl = d.send(ev)
    assert pl["ok"], pl
    st, pl = d.send({"type": "hand_start", "hand_id": hand_id,
                     "button": 1})
    assert pl["ok"], pl
    st, pl = d.send({"type": "action", "hand_id": hand_id, "seat": 2,
                     "action": "post", "amount": 0.5})
    assert pl["ok"], pl
    st, pl = d.send({"type": "action", "hand_id": hand_id, "seat": 3,
                     "action": "post", "amount": 1.0})
    assert pl["ok"], pl
    st, pl = d.send({"type": "hero_cards", "hand_id": hand_id,
                     "cards": list(cards)})
    assert pl["ok"], pl
    return pl


def actua_segun_consejo(d: Driver, host: Host, tid, hand_id, seat,
                        adv):
    dec = adv["decision"]
    action = dec["action"]
    if action in ("RAISE", "BET"):
        ev = {"action": "raise", "amount": dec["amount"]}
    elif action == "CALL":
        ev = {"action": "call", "amount": dec["amount"]}
    elif action == "CHECK":
        ev = {"action": "check"}
    else:
        ev = {"action": "fold"}
    st, pl = d.send({"type": "action", "hand_id": hand_id,
                     "seat": seat, **ev})
    assert pl["ok"], pl
    return pl


def rival_responde(d: Driver, host: Host, tid, hand_id, seat):
    """El rival pasa si no hay nada que igualar; si lo hay, iguala."""
    snap = host.snap(tid)
    row = next(s for s in snap["seats"] if s["seat"] == seat)
    if (row["to_call"] or 0) > 0:
        ev = {"action": "call", "amount": row["to_call"]}
    else:
        ev = {"action": "check"}
    st, pl = d.send({"type": "action", "hand_id": hand_id,
                     "seat": seat, **ev})
    assert pl["ok"], pl
    return pl


class TestEnchufeShanky(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.host = Host(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _assert_consejo_sano(self, adv, modelo):
        self.assertIsNotNone(adv)
        self.assertTrue(adv["available"], adv)
        self.assertEqual(adv["variant"], "HOLDEM")
        self.assertEqual(adv["holdem_profile"], modelo)
        ex = adv["decision"]["explanation"]
        self.assertEqual(ex["engine"], "shanky_ppl")
        self.assertIn(adv["decision"]["action"],
                      ("CHECK", "CALL", "RAISE", "BET", "FOLD"))
        if adv["decision"]["action"] in ("RAISE", "BET"):
            self.assertGreater(adv["decision"]["amount"], 0)

    def test_cash_shapeshifter_cuatro_calles(self):
        host = self.host
        tid = host.make_table()
        host.hub.set_mode(tid, "externa")
        host.models.set_selection(tid, 1, SHAPESHIFTER)
        d = Driver(host.hub, tid)
        pl = abre_mano(d)
        adv = pl["advice"]
        self._assert_consejo_sano(adv, SHAPESHIFTER)
        self.assertEqual(adv["street"], "preflop")
        # El héroe sigue el consejo; el 2 iguala/pasa y el 3 se va.
        actua_segun_consejo(d, host, tid, "h1", 1, adv)
        rival_responde(d, host, tid, "h1", 2)
        st, pl = d.send({"type": "action", "hand_id": "h1", "seat": 3,
                         "action": "fold"})
        self.assertTrue(pl["ok"], pl)
        # Flop: el rival pasa y el consejo es del héroe.
        st, pl = d.send({"type": "board", "hand_id": "h1",
                         "street": "flop",
                         "cards": ["Ac", "7d", "2s"]})
        self.assertTrue(pl["ok"], pl)
        st, pl = d.send({"type": "action", "hand_id": "h1", "seat": 2,
                         "action": "check"})
        self.assertTrue(pl["ok"], pl)
        adv = pl["advice"]
        self._assert_consejo_sano(adv, SHAPESHIFTER)
        self.assertEqual(adv["street"], "flop")
        actua_segun_consejo(d, host, tid, "h1", 1, adv)
        rival_responde(d, host, tid, "h1", 2)
        # Turn (el evento trae solo la carta nueva).
        st, pl = d.send({"type": "board", "hand_id": "h1",
                         "street": "turn", "cards": ["9c"]})
        self.assertTrue(pl["ok"], pl)
        st, pl = d.send({"type": "action", "hand_id": "h1", "seat": 2,
                         "action": "check"})
        self.assertTrue(pl["ok"], pl)
        adv = pl["advice"]
        self._assert_consejo_sano(adv, SHAPESHIFTER)
        self.assertEqual(adv["street"], "turn")
        actua_segun_consejo(d, host, tid, "h1", 1, adv)
        rival_responde(d, host, tid, "h1", 2)
        # River.
        st, pl = d.send({"type": "board", "hand_id": "h1",
                         "street": "river", "cards": ["4h"]})
        self.assertTrue(pl["ok"], pl)
        st, pl = d.send({"type": "action", "hand_id": "h1", "seat": 2,
                         "action": "check"})
        self.assertTrue(pl["ok"], pl)
        adv = pl["advice"]
        self._assert_consejo_sano(adv, SHAPESHIFTER)
        self.assertEqual(adv["street"], "river")

    def test_mtt_millennium_stack_corto_y_icm_omitida(self):
        host = self.host
        tid = host.make_table(stack=10.0)
        host.hub.set_mode(tid, "externa")
        host.models.set_selection(tid, 1, MILLENNIUM)
        d = Driver(host.hub, tid)
        pl = abre_mano(d, hand_id="m1", cards=("As", "Kd"),
                       stack=10.0, formato="torneo")
        adv = pl["advice"]
        self._assert_consejo_sano(adv, MILLENNIUM)
        # Stack corto: ninguna subida puede pasar del stack.
        if adv["decision"]["action"] in ("RAISE", "BET"):
            self.assertLessEqual(adv["decision"]["amount"], 10.0)
        # La puerta ICM NO se apiló sobre el perfil: anotado.
        ex = adv["decision"]["explanation"]
        self.assertEqual(ex["tournament"]["puerta_icm"], "omitida")

    # RESUELTO (2026-12-23, decisión expresa del Ingeniero):
    # en una mesa Hold'em SIN asignación manda AGRESIVO.
    # Este test quedó marcado como fallo deliberado en la
    # limpieza de defaults porque las dos rutas estaban en
    # desacuerdo: la traducción por marcha ya daba AGRESIVO
    # (HOLDEM_GEAR_TO_MODEL[SUELTO]) y el default del panel
    # decía EQUILIBRADO (DEFAULT_MODEL_BY_VARIANT). Con su
    # decisión, el panel quedó alineado a AGRESIVO y ambas
    # rutas coinciden; la aserción espera AGRESIVO.
    def test_sin_modelo_shanky_manda_la_ruta_de_siempre(self):
        host = self.host
        tid = host.make_table()
        host.hub.set_mode(tid, "externa")
        d = Driver(host.hub, tid)
        pl = abre_mano(d)
        adv = pl["advice"]
        self.assertTrue(adv["available"], adv)
        self.assertEqual(adv["holdem_profile"], "AGRESIVO")
        ex = adv["decision"]["explanation"]
        self.assertEqual(ex["variant"], "Texas Hold'em")
        self.assertNotEqual(ex.get("engine"), "shanky_ppl")

    def test_cambio_en_caliente_entre_manos(self):
        host = self.host
        tid = host.make_table()
        host.hub.set_mode(tid, "externa")
        host.models.set_selection(tid, 1, SHAPESHIFTER)
        d = Driver(host.hub, tid)
        pl = abre_mano(d, hand_id="h1")
        self._assert_consejo_sano(pl["advice"], SHAPESHIFTER)
        # A mitad de la mano 1 el admin cambia la selección:
        # la mano 1 SIGUE con Shapeshifter (fijación por mano).
        host.models.set_selection(tid, 1, DOODLE)
        actua_segun_consejo(d, host, tid, "h1", 1, pl["advice"])
        rival_responde(d, host, tid, "h1", 2)
        d.send({"type": "action", "hand_id": "h1", "seat": 3,
                "action": "fold"})
        st, pl = d.send({"type": "board", "hand_id": "h1",
                         "street": "flop",
                         "cards": ["Qc", "7d", "2s"]})
        self.assertTrue(pl["ok"], pl)
        st, pl = d.send({"type": "action", "hand_id": "h1", "seat": 2,
                         "action": "check"})
        self.assertTrue(pl["ok"], pl)
        self._assert_consejo_sano(pl["advice"], SHAPESHIFTER)
        # Cierra la mano 1 y abre la 2: ya decide Doodle.
        actua_segun_consejo(d, host, tid, "h1", 1, pl["advice"])
        rival_responde(d, host, tid, "h1", 2)
        st, pl = d.send({"type": "hand_end", "hand_id": "h1",
                         "winners": [1]})
        self.assertTrue(pl["ok"], pl)
        pl = abre_mano(d, hand_id="h2", cards=("Ks", "Kh"))
        self._assert_consejo_sano(pl["advice"], DOODLE)


class TestPanelCambioShanky(unittest.TestCase):
    """El mecanismo del panel con un modelo Shanky: pendiente a
    mitad de mano, aplicado al cambiar la mano."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.panel = PanelStore(str(Path(self._tmp.name) / "panel.sqlite"))
        self.user = self.panel.create_user("jugadorx", "clave-segura-1")

    def tearDown(self):
        self._tmp.cleanup()

    def test_pendiente_y_aplicacion(self):
        p = self.panel
        uid = self.user["id"] if isinstance(self.user, dict) \
            else self.user
        p.assign(50, uid, "A", SHAPESHIFTER, variant="HOLDEM")
        p.set_modelo_pendiente(50, "A", MILLENNIUM, variant="HOLDEM",
                               mano_actual="h1")
        # Misma mano: no se aplica.
        applied = p.apply_pending_models(50, "h1")
        self.assertEqual(applied, [])
        self.assertEqual(p.assignments(50)[0]["modelo"], SHAPESHIFTER)
        # Mano distinta: se aplica.
        applied = p.apply_pending_models(50, "h2")
        self.assertEqual(len(applied), 1)
        self.assertEqual(p.assignments(50)[0]["modelo"], MILLENNIUM)

    def test_modelo_shanky_no_aplica_a_omaha(self):
        p = self.panel
        uid = self.user["id"] if isinstance(self.user, dict) \
            else self.user
        with self.assertRaises(Exception):
            p.assign(51, uid, "A", SHAPESHIFTER, variant="PLO5")


if __name__ == "__main__":
    unittest.main()
