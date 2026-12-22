# -*- coding: utf-8 -*-
"""Configuración de RUTA VE.

La configuración vive en ``config.json`` junto a ``app.py`` (o en la carpeta
indicada por la variable RUTAVE_DATOS). La primera vez se crea sola, con una
clave secreta aleatoria y una contraseña inicial aleatoria para el
administrador (se muestra una sola vez en la consola y hay que cambiarla en el
primer acceso).

Variables de entorno útiles en producción:
  RUTAVE_DATOS          carpeta de config.json, base SQLite y logs
  DATABASE_URL          conexión PostgreSQL (si existe, no se usa SQLite)
  RUTAVE_CLAVE_SECRETA  clave de firma de sesiones
  RUTAVE_CLAVE_ADMIN    contraseña inicial del administrador
  RUTAVE_COOKIE_SEGURA  1 si el sitio se sirve por HTTPS
  RUTAVE_PROXY          1 si hay un proxy inverso de confianza (Caddy/Nginx)
"""
from __future__ import annotations

import json
import os
import secrets
import sys

VERSION = "1.0.0"

DIR_PROGRAMA = os.path.dirname(os.path.abspath(__file__))
DIR_DATOS = os.environ.get("RUTAVE_DATOS") or DIR_PROGRAMA

DATABASE_URL = (os.environ.get("DATABASE_URL") or os.environ.get("RUTAVE_DATABASE_URL") or "").strip()
ES_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
PG_ESQUEMA = os.environ.get("RUTAVE_PG_SCHEMA", "rutave").strip() or "rutave"

RUTA_CONFIG = os.path.join(DIR_DATOS, "config.json")
RUTA_DB = os.environ.get("RUTAVE_DB") or os.path.join(DIR_DATOS, "datos", "rutave.db")

DEFECTOS = {
    "host": "127.0.0.1",
    "puerto": 5000,
    "usuario_admin": "admin",
    "clave_admin": "",
    "clave_secreta": "",
    "cookie_segura": False,
    # Ciudad / zona del piloto: centro inicial del mapa.
    "centro_lat": 10.0678,
    "centro_lon": -69.3467,
    "zoom_inicial": 13,
    "zona_horaria": "America/Caracas",
    # Un aviso validado sin fecha de vencimiento deja de mostrarse tras N horas.
    "horas_vigencia_aviso": 24,
    # Velocidades de referencia para estimar tiempos (ver planificador.py).
    "velocidad_bus_kmh": 18,
    "velocidad_caminando_m_min": 75,
}


def cargar() -> dict:
    cfg = dict(DEFECTOS)
    existente = {}
    if os.path.exists(RUTA_CONFIG):
        try:
            with open(RUTA_CONFIG, "r", encoding="utf-8-sig") as fh:
                guardado = json.load(fh)
            if isinstance(guardado, dict):
                existente = guardado
                cfg.update(guardado)
        except (OSError, ValueError) as exc:
            print(f"[config] No se pudo leer {RUTA_CONFIG}: {exc}", file=sys.stderr)

    cambiado = False
    if not cfg.get("clave_secreta"):
        cfg["clave_secreta"] = secrets.token_hex(32)
        cambiado = True
    if not cfg.get("clave_admin"):
        cfg["clave_admin"] = secrets.token_urlsafe(9)
        cfg["_clave_admin_nueva"] = True
        cambiado = True

    if not existente or cambiado:
        guardar({k: v for k, v in cfg.items() if not k.startswith("_")})

    for variable, campo in (("RUTAVE_CLAVE_SECRETA", "clave_secreta"),
                            ("RUTAVE_CLAVE_ADMIN", "clave_admin")):
        if os.environ.get(variable):
            cfg[campo] = os.environ[variable].strip()
    if os.environ.get("RUTAVE_COOKIE_SEGURA"):
        cfg["cookie_segura"] = os.environ["RUTAVE_COOKIE_SEGURA"].strip().lower() in ("1", "true", "si", "sí")
    return cfg


def guardar(cfg: dict) -> None:
    try:
        os.makedirs(DIR_DATOS, exist_ok=True)
        temporal = RUTA_CONFIG + ".tmp"
        with open(temporal, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2, ensure_ascii=False)
        os.replace(temporal, RUTA_CONFIG)
        try:
            os.chmod(RUTA_CONFIG, 0o600)
        except OSError:
            pass
    except OSError as exc:
        print(f"[config] No se pudo guardar la configuración: {exc}", file=sys.stderr)


CFG = cargar()
