"""Configuración del ENLACE del equipo (red privada).

Un solo archivo, ``link_config.json``, junto al programa
(``app_local/``; la ruta se puede mover con la variable de
entorno ``PLO6_LINK_CONFIG``). Lo escribe UNA vez quien
configura cada máquina y nadie lo vuelve a tocar: con él, el
programa sabe solo si esta computadora es el CENTRO del
equipo o una más, a qué dirección fija manda el extractor y
qué pantalla es esta máquina. Abrir y jugar, sin teclear
direcciones ni códigos en cada sesión (pedido del Ingeniero,
2026-11-30).

Forma del archivo:

    {"rol": "centro", "puerto": 8765, "pantalla": "A"}

    {"rol": "cliente", "centro_host": "100.101.102.103",
     "puerto": 8765, "pantalla": "B"}

- ``rol``: "centro" (esta máquina corre el cerebro y recibe
  los flujos de todos) o "cliente" (el centro vive en otra).
- ``centro_host``: la dirección FIJA del centro en la red
  privada — su IP de Tailscale (100.x) o su nombre de la red.
  No cambia entre sesiones: la red privada asigna una por
  máquina y la conserva. Obligatoria en rol cliente.
- ``puerto``: el del enchufe (8765 por defecto).
- ``pantalla``: el ``source_screen`` de ESTA máquina, para el
  extractor que corre en ella.
- ``llave``: la llave secreta de ESTA pantalla (solo en la
  ruta del servidor rentado, donde el enchufe lleva candado;
  ver ``feed_keys.py``). El extractor la lee de aquí y la
  manda en cada envío; nadie la teclea.

Sin archivo, el programa es el de siempre: local, sin
enlace. Un archivo con problemas NO se aplica (el servidor
avisa y arranca en modo local): una config rota nunca tumba
el programa ni se aplica a medias.
"""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
from pathlib import Path

DEFAULT_PORT = 8765
ROLES = ("centro", "cliente")
_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")


def default_link_path() -> Path:
    raw = os.environ.get("PLO6_LINK_CONFIG")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent / "link_config.json"


def load_link_config(path=None) -> tuple[dict | None, list[str]]:
    """(config, problemas) leídos del archivo del enlace.

    Sin archivo → (None, []): no hay enlace configurado.
    Con problemas → (None, [problemas]): no se aplica nada.
    """
    p = Path(path) if path else default_link_path()
    if not p.exists():
        return None, []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, [f"el archivo del enlace no se pudo leer ({exc})"]
    if not isinstance(raw, dict):
        return None, ["el archivo del enlace debe ser un objeto JSON"]
    problems: list[str] = []
    rol = raw.get("rol")
    if rol not in ROLES:
        problems.append(
            f"«rol» debe ser \"centro\" o \"cliente\"; llegó {rol!r}")
    puerto = raw.get("puerto", DEFAULT_PORT)
    if isinstance(puerto, bool) or not isinstance(puerto, int) \
            or not 1 <= puerto <= 65535:
        problems.append(f"«puerto» inválido: {puerto!r}")
    centro_host = raw.get("centro_host")
    if rol == "cliente" and not (isinstance(centro_host, str)
                                 and centro_host.strip()):
        problems.append(
            "«centro_host» es obligatorio en rol cliente: es la "
            "dirección fija del centro en la red privada")
    pantalla = raw.get("pantalla")
    if pantalla is not None and not (isinstance(pantalla, str)
                                     and pantalla.strip()):
        problems.append(f"«pantalla» inválida: {pantalla!r}")
    llave = raw.get("llave")
    if llave is not None and not (isinstance(llave, str)
                                  and llave.strip()):
        problems.append(f"«llave» inválida: {llave!r}")
    if problems:
        return None, problems
    return {
        "rol": rol,
        "puerto": puerto,
        "centro_host": (centro_host.strip()
                        if isinstance(centro_host, str) else None),
        "pantalla": (pantalla.strip()
                     if isinstance(pantalla, str) else None),
        "llave": (llave.strip()
                  if isinstance(llave, str) else None),
    }, []


def is_tailscale_ip(ip) -> bool:
    """¿Es una IPv4 de la red privada (Tailscale: 100.64/10)?"""
    try:
        return ipaddress.ip_address(ip) in _TAILSCALE_NET
    except (ValueError, TypeError):
        return False


def pick_center_ip(candidates) -> str | None:
    """La primera candidata que sea de la red privada."""
    for ip in candidates or []:
        if isinstance(ip, str) and is_tailscale_ip(ip):
            return ip
    return None


def _run_tailscale() -> str | None:
    try:
        done = subprocess.run(
            ["tailscale", "ip", "-4"],
            capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def detect_center_ip(local_ips=None, runner=None) -> str | None:
    """La dirección FIJA de esta máquina en la red privada.

    Primero pregunta al cliente de la red (``tailscale ip
    -4``); si no responde, busca una IPv4 100.64/10 entre las
    direcciones locales conocidas. None si no hay red privada
    detectable.
    """
    run = runner if runner is not None else _run_tailscale
    try:
        out = run()
    except Exception:
        out = None
    if out:
        for token in str(out).split():
            if is_tailscale_ip(token.strip()):
                return token.strip()
    return pick_center_ip(local_ips)
