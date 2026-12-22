# -*- coding: utf-8 -*-
"""Punto de entrada para producción.

    gunicorn --workers 2 --threads 4 --bind 127.0.0.1:5000 wsgi:application
    waitress-serve --listen=127.0.0.1:5000 wsgi:application   (Windows)
"""
import logging
import os

from app import app as application
from app import preparar

try:
    preparar()
except Exception:  # noqa: BLE001
    # Si la base de datos no responde, el sitio arranca igual y crea el esquema
    # en la primera conexión válida.
    logging.getLogger("rutave").exception("No se pudo inicializar la base de datos al arrancar")

# Detrás de un proxy inverso (Caddy, Nginx): sin esto el servidor vería siempre
# la IP del proxy y los límites de intentos no servirían. Activar SOLO si el
# proxy es de confianza y el puerto de la aplicación no es público.
if os.environ.get("RUTAVE_PROXY") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix

    application.wsgi_app = ProxyFix(application.wsgi_app, x_for=1, x_proto=1, x_host=1)
