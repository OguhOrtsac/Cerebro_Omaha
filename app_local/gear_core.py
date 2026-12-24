"""SELECTOR DE MARCHA POR ASIENTO — la marcha de cada integrante
del equipo en el programa local (docs/selector_marchas.md).

Orden del Ingeniero (2026-11-10 17:28): al usar el programa,
quiere poder seleccionar QUÉ MARCHA juega CADA integrante del
equipo, asiento por asiento — y nunca a ciegas: cada opción
muestra su respaldo medido en la configuración actual cuando
existe, y «sin medición» cuando no lo tiene.

Piezas:

- CATÁLOGO de marchas: las tres fotos de CEREBRO_2 de
  ``cerebro2_variantes`` (Base / Suelto / Muy suelto) más
  «Base (C1)», la foto estable CEREBRO_1. La selección es un
  DATO de configuración de la mesa: no es una decisión del
  cerebro y no toca ningún parámetro suyo.
- DEFAULTS POR MEDICIÓN, como DATOS CARGABLES (no quemados en
  código): un JSON con la marcha por defecto de cada
  configuración (solo/pareja/trío) y el respaldo medido de cada
  marcha en cada configuración. Orden de carga: la ruta que
  pase el servidor → ``gear_defaults.json`` junto al archivo
  de selecciones (``data/``: ahí dejará la suya la cuadrilla
  de mesas bomba) → el empaquetado junto a este módulo. La
  primera carga trae el cribado preflop como PROVISIONAL
  DECLARADO; la tabla bomba lo sustituirá dejando su archivo.
  Si ningún archivo es legible, manda un respaldo interno
  seguro (todo SUELTO desde el 2026-12-23; antes era todo
  Base (C1), el comportamiento histórico).
- SELECCIONES por mesa y asiento, persistidas en
  ``data/gear_config.json`` con el mismo patrón del interruptor
  del enchufe (``data/feed_config.json``): JSON local, la
  persistencia es cortesía y la memoria manda.

IDENTIDAD: la marcha «Base (C1)» se resuelve SIN pasar policy
a ``brain.decide`` — la ruta de siempre — porque el perfil
EQUILIBRADO que el programa usa hoy ES, campo a campo, la foto
de CEREBRO_1 (verificado por ejecución y por el test del
selector). Con todo el equipo en Base (C1), el consejo es bit a
bit el de hoy. Las demás marchas pasan su foto como ``policy``
explícita, y la explicación lo reporta («PERSONALIZADO»).

SOLO: en solitario el asiento «yo» quedó fijo en Base (C1)
por decisión del Ingeniero (2026-11-10); el 2026-12-23 él
mismo lo levantó: cambió los asientos en vivo a marchas C2 y
ordenó que los defaults queden con el paquete adoptado en
SUELTO o MUY_SUELTO mejorados (se usa SUELTO: trae el freno
y α/β), así que en solitario el default ya es SUELTO y el
asiento se puede mover como cualquier otro.
La marcha es DEL ASIENTO, no de la persona: si dos asientos se
intercambian, cada silla conserva su marcha.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from plo6_engine.brain import Policy
from plo6_engine.cerebro2_variantes import GEARS as _C2_GEARS
from plo6_engine.db_brains import CEREBRO_1

# ------------------------------------------------------------------
# catálogo de marchas
# ------------------------------------------------------------------
GEAR_BASE_C1 = "BASE_C1"
GEAR_BASE = "BASE"
GEAR_SUELTO = "SUELTO"
GEAR_MUY_SUELTO = "MUY_SUELTO"

#: (id, nombre visible) en el orden del selector.
GEAR_OPTIONS: tuple[tuple[str, str], ...] = (
    (GEAR_BASE_C1, "Base (C1)"),
    (GEAR_BASE, "Base"),
    (GEAR_SUELTO, "Suelto"),
    (GEAR_MUY_SUELTO, "Muy suelto"),
)
GEAR_LABELS: dict[str, str] = dict(GEAR_OPTIONS)
GEAR_IDS: tuple[str, ...] = tuple(g for g, _label in GEAR_OPTIONS)

#: La foto Policy de cada marcha. Base (C1) es la foto estable
#: registrada en db_brains; las demás, las fotos de soltura.
GEAR_POLICIES: dict[str, Policy] = {
    GEAR_BASE_C1: CEREBRO_1,
    GEAR_BASE: _C2_GEARS["C2_BASE"],
    GEAR_SUELTO: _C2_GEARS["C2_SUELTO"],
    GEAR_MUY_SUELTO: _C2_GEARS["C2_MUY_SUELTO"],
}

CONFIG_SOLO = "solo"
CONFIG_PAREJA = "pareja"
CONFIG_TRIO = "trio"
CONFIGS = (CONFIG_SOLO, CONFIG_PAREJA, CONFIG_TRIO)
CONFIG_LABELS = {
    CONFIG_SOLO: "solo",
    CONFIG_PAREJA: "pareja",
    CONFIG_TRIO: "trío",
}

TEAM_KINDS = ("yo", "compañero")

_BUNDLED_DEFAULTS = Path(__file__).resolve().parent / "gear_defaults.json"

#: Respaldo interno si ningún archivo de defaults es legible:
#: todo SUELTO — desde el 2026-12-23 los defaults quedan con
#: el paquete adoptado en las marchas sueltas mejoradas, por
#: su orden (SUELTO trae el freno y α/β; MUY_SUELTO no trae el
#: freno); antes era todo Base (C1), el comportamiento
#: histórico — y ningún respaldo declarado (la UI dirá
#: «sin medición»).
_FALLBACK_DEFAULTS: dict = {
    "version": 0,
    "provisional": True,
    "source": "Respaldo interno: no se pudo leer ningún archivo "
              "de defaults; todo queda en SUELTO.",
    "defaults": {c: GEAR_SUELTO for c in CONFIGS},
    "default_notes": {},
    "backing": {},
}


def gear_label(gear_id: str) -> str:
    return GEAR_LABELS.get(gear_id, gear_id)


def policy_for(gear_id: str) -> Policy:
    """La foto Policy de una marcha (KeyError si no existe)."""
    return GEAR_POLICIES[gear_id]


def decide_policy_for(gear_id: str) -> Policy | None:
    """La ``policy`` que se pasa a ``brain.decide`` por una marcha.

    ``None`` para Base (C1): NO es un atajo, es la identidad —
    ``decide`` sin policy usa el perfil EQUILIBRADO, cuya foto
    es campo a campo la de CEREBRO_1, así que la ruta de
    siempre reproduce el consejo histórico bit a bit (acción,
    monto, equity y explicación, incluido el rótulo del perfil).
    """
    if gear_id == GEAR_BASE_C1:
        return None
    return GEAR_POLICIES[gear_id]


def team_config(seats) -> str:
    """Configuración del equipo según el elenco: nº de compañeros
    sentados (0 → solo, 1 → pareja, 2 o más → trío)."""
    partners = sum(1 for s in seats if s.get("kind") == "compañero")
    if partners <= 0:
        return CONFIG_SOLO
    if partners == 1:
        return CONFIG_PAREJA
    return CONFIG_TRIO


def team_seats(seats) -> list[dict]:
    """Los asientos del equipo (yo + compañeros), en orden."""
    return sorted(
        (s for s in seats if s.get("kind") in TEAM_KINDS),
        key=lambda s: s["seat"],
    )


def _fmt_num(value: float) -> str:
    return f"{value:+.2f}" if value else "0.00"


class GearStore:
    """Defaults por medición (datos) + selecciones por mesa.

    El servidor inyecta las rutas, como hace con el enchufe y la
    práctica. Sin rutas, todo vive en memoria (las pruebas).
    """

    def __init__(self, *, config_path=None, defaults_path=None) -> None:
        self._lock = threading.RLock()
        self._config_path = Path(config_path) if config_path else None
        self._selections: dict[int, dict[int, str]] = {}
        if self._config_path is not None:
            try:
                raw = json.loads(
                    self._config_path.read_text(encoding="utf-8"))
                for key, value in (raw.get("tables") or {}).items():
                    if isinstance(value, dict):
                        clean = {
                            int(seat): str(gear)
                            for seat, gear in value.items()
                            if str(gear) in GEAR_POLICIES
                        }
                        if clean:
                            self._selections[int(key)] = clean
            except (OSError, ValueError, AttributeError):
                self._selections = {}  # ilegible: sin selecciones
        self._defaults_data, self._defaults_origin = self._load_defaults(
            defaults_path)

    # ------------------------------------------------------------------
    # defaults por medición (datos cargables)
    # ------------------------------------------------------------------
    def _load_defaults(self, defaults_path) -> tuple[dict, str]:
        candidates: list[Path] = []
        if defaults_path:
            candidates.append(Path(defaults_path))
        if self._config_path is not None:
            candidates.append(
                self._config_path.parent / "gear_defaults.json")
        candidates.append(_BUNDLED_DEFAULTS)
        seen: set[str] = set()
        for path in candidates:
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                cleaned = self._clean_defaults(data)
            except (OSError, ValueError, AttributeError, TypeError):
                continue
            if cleaned is not None:
                return cleaned, key
        return json.loads(json.dumps(_FALLBACK_DEFAULTS)), "interno"

    @staticmethod
    def _clean_defaults(data) -> dict | None:
        """Valida el JSON de defaults; None si no sirve.

        Los defaults deben nombrar las tres configuraciones con
        marchas del catálogo; el respaldo se sanea entrada a
        entrada (números o None, nivel en texto).
        """
        if not isinstance(data, dict):
            return None
        raw_defaults = data.get("defaults")
        if not isinstance(raw_defaults, dict):
            return None
        defaults = {}
        for config in CONFIGS:
            gear = raw_defaults.get(config)
            if gear not in GEAR_POLICIES:
                return None
            defaults[config] = gear
        backing: dict[str, dict[str, dict]] = {}
        raw_backing = data.get("backing") or {}
        if isinstance(raw_backing, dict):
            for config, per_gear in raw_backing.items():
                if config not in CONFIGS or not isinstance(per_gear, dict):
                    continue
                clean_gears: dict[str, dict] = {}
                for gear, entry in per_gear.items():
                    if gear not in GEAR_POLICIES \
                            or not isinstance(entry, dict):
                        continue
                    clean_entry = {
                        "level": str(entry.get("level") or "sin medición"),
                        "note": str(entry.get("note") or ""),
                    }
                    for field in ("delta_bb100", "se", "z"):
                        value = entry.get(field)
                        clean_entry[field] = (
                            float(value)
                            if isinstance(value, (int, float))
                            and not isinstance(value, bool)
                            else None
                        )
                    clean_gears[gear] = clean_entry
                if clean_gears:
                    backing[config] = clean_gears
        notes = data.get("default_notes") or {}
        return {
            "version": data.get("version"),
            "provisional": bool(data.get("provisional", True)),
            "source": str(data.get("source") or ""),
            "defaults": defaults,
            "default_notes": {
                str(k): str(v) for k, v in notes.items()
                if k in CONFIGS
            } if isinstance(notes, dict) else {},
            "backing": backing,
        }

    def defaults_info(self) -> dict:
        """Los defaults cargados y su respaldo, tal cual (para la
        foto de la mesa y las pruebas)."""
        with self._lock:
            return {
                "origin": self._defaults_origin,
                "provisional": self._defaults_data["provisional"],
                "source": self._defaults_data["source"],
                "defaults": dict(self._defaults_data["defaults"]),
                "default_notes": dict(
                    self._defaults_data["default_notes"]),
            }

    def default_gear(self, config: str) -> str:
        return self._defaults_data["defaults"][config]

    def backing(self, config: str, gear_id: str) -> dict | None:
        """El respaldo medido de (configuración, marcha) o None
        — None ES la respuesta «sin medición», no un error."""
        entry = (self._defaults_data["backing"].get(config) or {}).get(
            gear_id)
        return dict(entry) if entry else None

    def backing_text(self, config: str, gear_id: str) -> str:
        """La línea de respaldo que ve el Ingeniero en el selector."""
        entry = self.backing(config, gear_id)
        if entry is None:
            return "sin medición en esta configuración"
        level = entry["level"]
        if entry["delta_bb100"] is not None:
            text = f"Δ {_fmt_num(entry['delta_bb100'])}"
            if entry["se"] is not None:
                text += f" ± {entry['se']:.2f}"
            text += " bb/100"
            if entry["z"] is not None:
                text += f" · z {_fmt_num(entry['z'])}"
            return f"{text} · {level}"
        return level

    # ------------------------------------------------------------------
    # selecciones por mesa (persistidas)
    # ------------------------------------------------------------------
    def selections(self, table_id: int) -> dict[int, str]:
        with self._lock:
            return dict(self._selections.get(int(table_id), {}))

    def selection(self, table_id: int, seat: int, seats) -> str:
        """La marcha EFECTIVA de un asiento: la elegida si la hay;
        si no, el default de la configuración del equipo."""
        with self._lock:
            chosen = self._selections.get(int(table_id), {}).get(
                int(seat))
            if chosen in GEAR_POLICIES:
                return chosen
            return self.default_gear(team_config(seats))

    def selection_source(self, table_id: int, seat: int) -> str:
        with self._lock:
            chosen = self._selections.get(int(table_id), {}).get(
                int(seat))
            return "elegida" if chosen in GEAR_POLICIES else "default"

    def set_selection(self, table_id: int, seat: int,
                      gear_id: str | None) -> None:
        """Fija la marcha de un asiento (None = volver al default)."""
        if gear_id is not None and gear_id not in GEAR_POLICIES:
            raise ValueError(
                f"Marcha desconocida: {gear_id!r} "
                f"(válidas: {', '.join(GEAR_IDS)}).")
        table_id = int(table_id)
        seat = int(seat)
        with self._lock:
            table_sel = self._selections.setdefault(table_id, {})
            old = table_sel.get(seat)
            if gear_id is None:
                table_sel.pop(seat, None)
            else:
                table_sel[seat] = gear_id
            if not table_sel:
                self._selections.pop(table_id, None)
            # Solo persistir si algo cambió (2026-12-04, parones):
            # _panel_sync_gears corre antes y después de CADA evento
            # y llamaba a _save() siempre — reescribir
            # gear_config.json en cada evento es E/S de disco bajo
            # _LOCK en el camino caliente. Sin cambio no se toca el
            # disco; la memoria ya tiene el valor vigente.
            new = self._selections.get(table_id, {}).get(seat)
            if new != old:
                self._save()

    def _save(self) -> None:
        if self._config_path is None:
            return
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "tables": {
                    str(tid): {str(seat): gear
                               for seat, gear in sorted(sel.items())}
                    for tid, sel in sorted(self._selections.items())
                }
            }
            self._config_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass  # la persistencia es cortesía; la memoria manda

    # ------------------------------------------------------------------
    # resolución y foto para la UI
    # ------------------------------------------------------------------
    def policy_for_seat(self, table_id: int, seat: int,
                        seats) -> tuple[str, Policy | None]:
        """(marcha efectiva, policy para ``decide``) de un asiento.

        La policy es None EXACTAMENTE cuando la marcha es Base
        (C1) — ver ``decide_policy_for``: la ruta de siempre.
        """
        gear = self.selection(table_id, seat, seats)
        return gear, decide_policy_for(gear)

    def status(self, table_id: int, seats) -> dict:
        """El bloque «gears» de la foto de la mesa: por cada asiento
        del equipo, su marcha efectiva, su origen (elegida o
        default) y las opciones con su respaldo en ESTA
        configuración — lo que la pantalla pinta en el selector."""
        config = team_config(seats)
        info = self.defaults_info()
        rows = []
        for seat_row in team_seats(seats):
            seat = seat_row["seat"]
            gear = self.selection(table_id, seat, seats)
            locked = config == CONFIG_SOLO
            options = []
            for gear_id, label in GEAR_OPTIONS:
                entry = self.backing(config, gear_id)
                options.append({
                    "id": gear_id,
                    "label": label,
                    "selected": gear_id == gear,
                    "backing": entry,
                    "backing_text": self.backing_text(config, gear_id),
                })
            rows.append({
                "seat": seat,
                "name": seat_row.get("name"),
                "kind": seat_row.get("kind"),
                "gear": gear,
                "gear_label": gear_label(gear),
                "source": self.selection_source(table_id, seat),
                "locked": locked,
                "options": options,
            })
        return {
            "config": config,
            "config_label": CONFIG_LABELS[config],
            "defaults": info,
            "default_note": info["default_notes"].get(config, ""),
            "seats": rows,
        }
