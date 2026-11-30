"""La LLAVE de acceso del enchufe (una por pantalla).

Cuando el cerebro corre en un servidor alcanzable por
internet (la ruta rentada, decidida con el Ingeniero el
2026-11-30), el enchufe no puede quedar abierto: cualquiera
que diera con la dirección podría inyectar datos falsos.
Cada pantalla (cada jugador) lleva SU llave, y la llave está
AMARRADA a su pantalla: la llave de A no puede firmar como
B, así que una llave filtrada no sirve para suplantar a otro
jugador ni para meter un flujo falso en la unión.

El archivo de llaves, ``feed_keys.json``, vive SOLO en el
servidor, junto al programa (la ruta se mueve con la
variable de entorno ``PLO6_FEED_KEYS``):

    {"pantallas": {"A": "clave-de-A", "B": "clave-de-B"}}

El emisor presenta su llave en el encabezado
``X-Feed-Key`` o en el campo ``feed_key`` del cuerpo JSON.

Reglas de siempre:

- **Sin archivo de llaves, no hay candado**: la copia local
  del programa (la de su PC) funciona exactamente como
  siempre. El candado existe solo donde se pone el archivo.
- **Archivo presente pero roto = enchufe cerrado** (falla
  cerrado): mejor un servidor que no acepta nada y avisa,
  que uno abierto sin querer en internet.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

KEY_HEADER = "X-Feed-Key"
KEY_FIELD = "feed_key"


def default_keys_path() -> Path:
    raw = os.environ.get("PLO6_FEED_KEYS")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent / "feed_keys.json"


def load_feed_keys(path=None) -> tuple[dict[str, str], str | None]:
    """(llaves, error): llaves va de CLAVE → pantalla.

    Sin archivo → ({}, None): sin candado. Archivo roto →
    ({}, "mensaje"): el llamador debe cerrar el enchufe.
    """
    p = Path(path) if path else default_keys_path()
    if not p.exists():
        return {}, None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, f"el archivo de llaves no se pudo leer ({exc})"
    pantallas = raw.get("pantallas") if isinstance(raw, dict) else None
    if not isinstance(pantallas, dict) or not pantallas:
        return {}, ("el archivo de llaves debe traer un objeto "
                    "«pantallas» con al menos una llave")
    keys: dict[str, str] = {}
    for screen, key in pantallas.items():
        if not isinstance(screen, str) or not screen.strip():
            return {}, f"pantalla inválida en el archivo: {screen!r}"
        if not isinstance(key, str) or len(key.strip()) < 16:
            return {}, (f"la llave de la pantalla {screen!r} es "
                        "demasiado corta (mínimo 16 caracteres)")
        key = key.strip()
        if key in keys:
            return {}, (f"la misma llave aparece en dos pantallas "
                        f"({keys[key]!r} y {screen!r}): cada "
                        "pantalla lleva la suya")
        keys[key] = screen.strip()
    return keys, None


def check_feed_key(keys: dict[str, str], provided,
                   source_screen=None,
                   require_screen: bool = False) -> str | None:
    """None si la llave pasa; si no, el código del rechazo.

    - ``LLAVE_INVALIDA``: falta la llave o no es de nadie.
    - ``FALTA_PANTALLA``: el evento no dice su pantalla y en
      este servidor cada flujo debe firmarla.
    - ``LLAVE_DE_OTRA_PANTALLA``: la llave es real, pero es
      de otra pantalla — no firma por nadie más.
    """
    if not isinstance(provided, str) or provided not in keys:
        return "LLAVE_INVALIDA"
    if require_screen and not source_screen:
        return "FALTA_PANTALLA"
    if source_screen and keys[provided] != source_screen:
        return "LLAVE_DE_OTRA_PANTALLA"
    return None


#: code → (HTTP status, mensaje): la forma única de rechazar,
#: compartida por todo servidor que sirva el enchufe.
KEY_REJECTIONS = {
    "LLAVE_INVALIDA": (
        401, "Falta la llave de acceso o no es válida."),
    "FALTA_PANTALLA": (
        400, "El evento debe decir su pantalla (source_screen)."),
    "LLAVE_DE_OTRA_PANTALLA": (
        403, "La llave es de otra pantalla."),
}


def rejection_payload(code: str) -> tuple[int, dict]:
    """(status, payload JSON) del rechazo por la llave."""
    status, message = KEY_REJECTIONS[code]
    return status, {"ok": False, "code": code, "error": message}


def generate_keys(screens) -> dict[str, str]:
    """{pantalla: llave nueva} con llaves aleatorias fuertes."""
    out: dict[str, str] = {}
    for screen in screens:
        name = str(screen).strip()
        if not name:
            raise ValueError("nombre de pantalla vacío")
        if name in out:
            raise ValueError(f"pantalla repetida: {name!r}")
        out[name] = secrets.token_urlsafe(24)
    return out
