"""Ronda 3 (2026-12-05): el hallazgo B con su mecanismo — el
cambio de LETRA en la misma mesa dejaba la pantalla muda.

Mecanismo (reproducido en limpio contra el cerebro integrado,
batería b_ases_mesa_reusada y prototipo con 3 traductores):

- La letra de una pantalla se LIBERA cuando su dispositivo se
  desconecta y se REASIGNA por primer avistamiento al volver. Si
  el orden de avistamiento cambia entre una visita y otra, la
  pantalla recibe OTRA letra (jugador2 era C y vuelve como B).
- La identidad del flujo en la unión es (sesión, letra): los
  eventos firmados con la letra nueva caen en un flujo virgen
  (last_seq=0) que solo se abre con un snapshot con seq=1. Pero
  el traductor emite su snapshot UNA vez por visita a la sala y
  su seq ya va por 14+: TODO lo demás (hero_cards, acciones,
  hand_end) se rechazaba con SESION_DISTINTA, con rollback del
  seq en cada intento — la pantalla quedaba muda hasta reiniciar
  el proceso, y la mesa degradaba a voto solitario (consejos a
  ~6 s por vencimiento) o a silencio.
- En vivo NO muerde mientras nadie se desconecta: las letras no
  cambian dentro de una sesión continua y se juegan muchas manos
  seguidas; muerde al RECONECTAR (o al asignarse las letras en
  otro orden), que es justo lo que la batería modela al cerrar y
  reabrir las conexiones entre la mano A y la B.

Correcciones:

1. cc_ingest.CcTranslator.adopt: si la letra adoptada CAMBIA
   respecto a la anterior (y ya se había emitido el snapshot),
   se renueva la sesión de feed — seq a 0, sesión nueva por
   visita (cc:<device>:<n>) — y el snapshot se reemite de
   inmediato con seq=1 bajo la identidad nueva. Es el mismo
   patrón probado del cambio de mesa (_reset_mesa), aplicado al
   cambio de identidad del flujo sin tocar la mesa ni la mano.
2. feed_core (unión): un flujo NUEVO cuyo primer evento es un
   snapshot con la mano ya en curso alinea su índice público
   con los datos que la mano ya tiene en el registro de slots;
   sin alinear, votaría cada dato en el slot del anterior y
   quedaría desalineado toda la mano.

La lógica de decisión (equity, políticas) no se toca.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app_local"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from cc_ingest import CcTranslator  # noqa: E402
from test_camino_consejo import CaminoCase, snap_union  # noqa: E402
from test_cc_ingest import (MAPA_PRUEBA, load_card_map_text,  # noqa: E402
                            mano_plo5_legal, paquete_cspacket)


def _codec():
    return load_card_map_text(json.dumps({"int_to_card": MAPA_PRUEBA}))


def _registros_mano(sufijo_gameid=""):
    registros = json.loads(json.dumps(mano_plo5_legal()))
    if sufijo_gameid:
        for r in registros:
            js = r.get("Json")
            if isinstance(js, dict) \
                    and isinstance(js.get("gameid"), str):
                js["gameid"] = js["gameid"] + sufijo_gameid
    return registros


def _snapshots(eventos):
    return [e for e in eventos if e["type"] == "snapshot"]


class TestRenovacionPorLetra(unittest.TestCase):
    """El traductor renueva su sesión cuando la letra cambia."""

    def _traductor(self, aplicados, holder):
        def apply(device_id, event):
            aplicados.append(event)
            return {"ok": True, "applied": True, "table": 5,
                    "letra": holder["letra"],
                    "table_key": event.get("table_key")}
        return CcTranslator(device_id="jugador1", apply=apply,
                            card_codec=_codec())

    def test_cambio_de_letra_renueva_sesion_y_snapshot_seq_1(self):
        """Mano 1 con letra C; mano 2 (misma sala) con letra B.

        Sin la corrección: la mano 2 no trae snapshot nuevo y sus
        eventos salen con la sesión vieja firmando «B» (el flujo
        nuevo de la unión, que exige snapshot seq=1). Con ella: el
        snapshot de la mano 2 sale con seq=1, sesión nueva
        (cc:jugador1:1) y firmado con la letra nueva.
        """
        aplicados = []
        holder = {"letra": "C"}
        translator = self._traductor(aplicados, holder)
        for registro in _registros_mano():
            translator.feed_packet(paquete_cspacket(registro))
        snaps = _snapshots(aplicados)
        self.assertEqual(len(snaps), 1, snaps)
        self.assertEqual(snaps[0]["session"], "cc:jugador1")
        self.assertEqual(translator.letra, "C")
        seq_antes = translator.seq
        self.assertGreater(seq_antes, 1)
        # Mano 2, misma sala, la reasignación da otra letra.
        holder["letra"] = "B"
        marca = len(aplicados)
        for registro in _registros_mano("-b"):
            translator.feed_packet(paquete_cspacket(registro))
        mano2 = aplicados[marca:]
        snaps2 = _snapshots(mano2)
        self.assertEqual(len(snaps2), 1,
                         "la mano 2 debió reemitir el snapshot: %s"
                         % [e["type"] for e in mano2])
        nuevo = snaps2[0]
        self.assertEqual(nuevo["seq"], 1, nuevo)
        self.assertEqual(nuevo["session"], "cc:jugador1:1", nuevo)
        self.assertEqual(nuevo["source_screen"], "B", nuevo)
        self.assertEqual(translator.session_id, "cc:jugador1:1")
        # El evento que REVELA el cambio (el hand_start de la
        # mano 2) viajó aún con la identidad vieja — es su payload
        # el que trae la letra nueva —; todo lo POSTERIOR al
        # snapshot renovado viaja en la sesión nueva, con el seq
        # subiendo desde 2 y firmado con la letra nueva.
        idx = mano2.index(nuevo)
        previos = mano2[:idx]
        self.assertEqual([e["type"] for e in previos],
                         ["hand_start"], previos)
        self.assertEqual(previos[0]["session"], "cc:jugador1")
        resto = mano2[idx + 1:]
        self.assertTrue(resto)
        for e in resto:
            self.assertEqual(e["session"], "cc:jugador1:1", e)
            self.assertEqual(e["source_screen"], "B", e)
        seqs = [e["seq"] for e in resto]
        self.assertEqual(seqs, sorted(seqs), seqs)
        self.assertGreaterEqual(seqs[0], 2, seqs)

    def test_misma_letra_no_renueva(self):
        """Si la reasignación devuelve la MISMA letra, no hay
        renovación: un solo snapshot y la sesión continúa."""
        aplicados = []
        holder = {"letra": "C"}
        translator = self._traductor(aplicados, holder)
        for registro in _registros_mano():
            translator.feed_packet(paquete_cspacket(registro))
        for registro in _registros_mano("-b"):
            translator.feed_packet(paquete_cspacket(registro))
        self.assertEqual(len(_snapshots(aplicados)), 1)
        self.assertEqual(translator.session_id, "cc:jugador1")

    def test_primera_adopcion_no_renueva(self):
        """La primera letra (sin anterior) no renueva la sesión:
        el flujo aún no existe y el snapshot ya salió con ella."""
        aplicados = []
        holder = {"letra": "A"}
        translator = self._traductor(aplicados, holder)
        for registro in _registros_mano():
            translator.feed_packet(paquete_cspacket(registro))
        self.assertEqual(len(_snapshots(aplicados)), 1)
        self.assertEqual(translator.session_id, "cc:jugador1")
        self.assertEqual(translator.letra, "A")


class TestAlineacionFlujoNuevo(CaminoCase):
    """Un flujo nuevo que se suma a mitad de mano vota alineado."""

    def test_flujo_nuevo_a_mitad_de_mano_alinea_su_indice(self):
        seats = [(1, "yo", "Uno"), (2, "compañero", "Dos"),
                 (3, "compañero", "Tres")]
        hub, tid, _gt, _gs = self.make_hub(seats)
        post = self.poster(hub, tid)
        rows = [(1, "Uno"), (2, "Dos"), (3, "Tres")]
        hero_of = {"A": 3, "B": 1, "C": 2}
        session_of = {"A": "sA", "B": "sB", "C": "sC"}
        team = {1, 2, 3}

        def upost(ev, screen, session=None):
            return post(ev, session=session or session_of[screen],
                        screen=screen)

        for sc in "ABC":
            upost(snap_union(hero_of[sc], rows, team), sc)
        for sc in "ABC":
            upost({"type": "hand_start", "hand_id": "h-r3",
                   "button": 3, "hand_kind": "normal"}, sc)
        cards = {3: ["As", "Kd", "Qh", "9c", "4d"],
                 1: ["2s", "3d", "5h", "6c", "8d"],
                 2: ["7s", "8h", "Td", "Jc", "9s"]}
        for sc in "ABC":
            upost({"type": "hero_cards",
                   "cards": cards[hero_of[sc]]}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 1, "action": "post",
                   "amount": 0.5}, sc)
        for sc in "ABC":
            upost({"type": "action", "seat": 2, "action": "post",
                   "amount": 1.0}, sc)
        # La mano lleva 3 datos públicos (hand_start + 2 posteos).
        # El flujo renovado de B (sesión nueva, misma letra y
        # héroe) declara su snapshot AHORA, a mitad de mano.
        upost(snap_union(1, rows, team), "B", session="sB2")
        union = hub._feed(tid).union
        stream = union.streams["sB2@B"]
        self.assertEqual(stream.public_index, 3,
                         "el flujo nuevo debió alinearse con los "
                         "3 datos que la mano ya tiene")
        self.assertEqual(stream.hand_id, "h-r3")
        # El dato que sigue (la subida del botón, asiento 3): lo
        # votan A y el flujo nuevo; con el voto alineado hay
        # mayoría y el dato se APLICA. Sin alinear, el voto del
        # flujo nuevo caería en el slot del hand_start (ya
        # aplicado) como discrepancia y el dato quedaría
        # pendiente con un solo voto.
        upost({"type": "action", "seat": 3, "action": "raise",
               "amount": 2.0}, "A")
        _st, pl = upost({"type": "action", "seat": 3,
                         "action": "raise", "amount": 2.0},
                        "B", session="sB2")
        self.assertTrue(pl.get("applied"), pl)
        discrepancias = [a for a in union.alarms
                         if a.get("kind") == "dato_publico_discrepa"
                         and a.get("stream") == "sB2@B"]
        self.assertEqual(discrepancias, [])


class _Resolvedor:
    """Réplica mínima de _resolver_evento + _cc_apply_event de
    feed_server: asigna la letra por primer avistamiento (se
    libera entre «conexiones»), normaliza source_screen de
    dispositivo a letra y devuelve la letra en el payload, que
    es lo que el traductor adopta."""

    def __init__(self, hub, tid):
        self.hub, self.tid = hub, tid
        self.letras = {}
        self.registro = []

    def liberar(self):
        self.letras = {}

    def apply(self, device_id, event):
        ev = dict(event)
        ev["table"] = self.tid
        letra = self.letras.get(device_id)
        if letra is None:
            usadas = set(self.letras.values())
            letra = next(L for L in "ABC" if L not in usadas)
            self.letras[device_id] = letra
        screen = ev.get("source_screen")
        if screen == device_id or screen == device_id.split("-")[0]:
            ev["source_screen"] = letra
        status, payload = self.hub.apply_event(ev)
        self.registro.append((device_id, ev.get("type"), status,
                              payload))
        out = dict(payload)
        out["letra"] = letra
        out["table"] = self.tid
        if ev.get("table_key") is not None:
            out["table_key"] = ev.get("table_key")
        return out


def _consejos(registro):
    out = []
    for _dev, _tipo, status, payload in registro:
        if status != 200:
            continue
        adv = payload.get("advice")
        if adv and adv.get("available"):
            out.append(adv)
        for sadv in (payload.get("advice_streams") or {}).values():
            if sadv and sadv.get("available"):
                out.append(sadv)
    return out


def _make_hub_traduccion():
    """Un FeedHub con su mesa creada con la ciega del tráfico de
    la fixture (20), como la crearía el resolutor de mesas
    dinámicas desde el descriptor del snapshot."""
    import tempfile

    from feed_core import FeedHub
    from gear_core import GearStore
    from plo6_engine.table_session import TableSession
    from plo6_engine.tables import TableStore

    tmp = tempfile.TemporaryDirectory()
    tpath = Path(tmp.name) / "mesas.sqlite"
    sessions = {}

    def get_table(tid):
        s = TableStore(str(tpath))
        try:
            return s.get_table(int(tid))
        except Exception:
            return None
        finally:
            s.close()

    def get_session(table):
        ses = sessions.get(int(table["id"]))
        if ses is None:
            ses = TableSession(table)
            sessions[int(table["id"])] = ses
        return ses

    def get_photo(tid):
        table = get_table(tid)
        return None if table is None else get_session(table).snapshot()

    def reseat(tid, cast):
        s = TableStore(str(tpath))
        try:
            table = s.get_table(int(tid))
            for row in table["seats"]:
                if row["kind"] != "empty":
                    s.unseat(int(tid), row["seat"])
            for seat in sorted(cast):
                c = cast[seat]
                s.seat_player(int(tid), seat, c["kind"], c["name"],
                              stack_bb=c["stack"])
        finally:
            s.close()

    def _con_s(fn):
        def run(tid, *a):
            s = TableStore(str(tpath))
            try:
                fn(s, tid, *a)
            finally:
                s.close()
        return run

    store = TableStore(str(tpath))
    table = store.create_table("Mesa ronda3", "PLO5", big_blind=20.0,
                               num_seats=6)
    tid = int(table["id"])
    store.close()
    hub = FeedHub(
        get_table=get_table, get_session=get_session,
        reset_session=lambda t: sessions.pop(int(t), None),
        get_photo=get_photo, bump=lambda t: None, reseat=reseat,
        set_stacks=_con_s(lambda s, t, m: [
            s.set_stack(int(t), int(k), float(v))
            for k, v in m.items()]),
        set_big_blind=_con_s(lambda s, t, bb: s.set_big_blind(
            int(t), float(bb))),
        grow_table=_con_s(lambda s, t, n: s.grow_table(int(t),
                                                       int(n))),
        set_variant=_con_s(lambda s, t, v: s.set_variant(int(t),
                                                         str(v))),
        advice_sims=50, config_path=None, log_path=None,
        hand_recorder=None, gear_store=GearStore(config_path=None))
    hub.set_mode(tid, "externa")
    return hub, tid, tmp


class TestDosManosMismaSala(unittest.TestCase):
    """LA FORMA EXACTA del hallazgo B: dos manos, la misma sala
    y los mismos dispositivos, UN solo proceso — con las letras
    reasignadas en otro orden en la segunda mano. Ambas manos
    con consejo; la segunda sin un solo SESION_DISTINTA."""

    def test_segunda_mano_con_letras_permutadas_da_consejo(self):
        hub, tid, tmp = _make_hub_traduccion()
        self.addCleanup(tmp.cleanup)
        res = _Resolvedor(hub, tid)
        trads = {}
        for dev in ("jugador1", "jugador2", "jugador3"):
            trads[dev] = CcTranslator(
                device_id=dev,
                apply=lambda d, e, _dev=dev: res.apply(_dev, e),
                card_codec=_codec())
        # ---- Mano 1: avistamiento en orden 1, 2, 3 -> A, B, C.
        for registro in _registros_mano():
            for dev in ("jugador1", "jugador2", "jugador3"):
                trads[dev].feed_packet(paquete_cspacket(registro))
        self.assertEqual(
            {d: t.letra for d, t in trads.items()},
            {"jugador1": "A", "jugador2": "B", "jugador3": "C"})
        consejos1 = _consejos(res.registro)
        self.assertGreaterEqual(len(consejos1), 2,
                                "la mano 1 debió dar consejos")
        marca = len(res.registro)
        # ---- Desconexión: las letras se liberan.
        res.liberar()
        # ---- Mano 2: misma sala; avistamiento 3, 2, 1 -> las
        # letras de jugador1 y jugador3 se permutan (A<->C) y la
        # de jugador2 se conserva (B).
        for registro in _registros_mano("-b"):
            for dev in ("jugador3", "jugador2", "jugador1"):
                trads[dev].feed_packet(paquete_cspacket(registro))
        registro2 = res.registro[marca:]
        rechazos = [(d, t, s, (p.get("error") or {}).get("code"))
                    for d, t, s, p in registro2 if s != 200]
        self.assertEqual(rechazos, [],
                         "la mano 2 no debió tener rechazos")
        for dev, t in trads.items():
            sd = [u for u in t.untranslated
                  if "SESION_DISTINTA" in (u.get("reason") or "")]
            self.assertEqual(sd, [],
                             "%s descartó con SESION_DISTINTA en "
                             "la mano 2" % dev)
        # Las sesiones de los flujos permutados se renovaron; la
        # del flujo que conservó su letra, no.
        self.assertEqual(trads["jugador1"].session_id,
                         "cc:jugador1:1")
        self.assertEqual(trads["jugador3"].session_id,
                         "cc:jugador3:1")
        self.assertEqual(trads["jugador2"].session_id,
                         "cc:jugador2")
        self.assertEqual(
            {d: t.letra for d, t in trads.items()},
            {"jugador1": "C", "jugador2": "B", "jugador3": "A"})
        # La mano 2 también da consejos al héroe (asiento 1), y
        # todo CALL que salga lleva el monto vigente de su foto
        # (current_bet - street_bet del héroe): nada de montos de
        # un estado anterior.
        consejos2 = _consejos(registro2)
        self.assertGreaterEqual(len(consejos2), 2,
                                "la mano 2 debió dar consejos")
        for _dev, _tipo, status, payload in registro2:
            if status != 200:
                continue
            adv = payload.get("advice")
            if not adv or not adv.get("available"):
                continue
            dec = adv.get("decision") or {}
            if dec.get("action") != "CALL":
                continue
            hand = (payload.get("state") or {}).get("hand") or {}
            seat_row = next(
                (r for r in hand.get("seats") or []
                 if r.get("seat") == adv.get("seat")), None)
            self.assertIsNotNone(seat_row)
            esperado = max(0.0, float(hand.get("current_bet") or 0)
                           - float(seat_row.get("street_bet") or 0))
            self.assertAlmostEqual(float(dec.get("amount")),
                                   esperado, places=2)


if __name__ == "__main__":
    unittest.main()
