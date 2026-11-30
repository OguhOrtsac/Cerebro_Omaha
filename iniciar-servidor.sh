#!/bin/sh
# Arranque a mano del servidor del equipo.
# (Para operación permanente, usa la unidad de systemd: cerebro.service.)
cd "$(dirname "$0")" || exit 1
exec python3 feed_server.py
