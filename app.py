# -*- coding: utf-8 -*-
"""RUTA VE: sistema de información del transporte público de Barquisimeto (Flask).

Desarrollo:   python app.py
Producción:   gunicorn wsgi:application   (ver README.md)
"""
from __future__ import annotations

import logging
import json
import math
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)

import base_datos as bd
import planificador as plan
from configuracion import CFG, DIR_DATOS, DIR_PROGRAMA, VERSION

app = Flask(__name__, template_folder=os.path.join(DIR_PROGRAMA, "templates"),
            static_folder=os.path.join(DIR_PROGRAMA, "static"))
app.secret_key = CFG["clave_secreta"]
app.json.ensure_ascii = False
app.json.sort_keys = False
app.config.update(
    SESSION_COOKIE_NAME="rutave_sesion",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(CFG.get("cookie_segura")),
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=64 * 1024,
    MAX_FORM_MEMORY_SIZE=1024 * 1024,
    SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=1),
)

os.makedirs(DIR_DATOS, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(os.path.join(DIR_DATOS, "servidor.log"), encoding="utf-8"),
              logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("rutave")

try:
    ZONA = ZoneInfo(CFG.get("zona_horaria") or "America/Caracas")
except Exception:  # noqa: BLE001 - sin base de zonas horarias en el sistema
    from datetime import timezone
    ZONA = timezone(timedelta(hours=-4))

# --------------------------------------------------------------------------
# Límite de intentos (en memoria, por proceso)
# --------------------------------------------------------------------------
_INTENTOS: dict[str, list[float]] = {}
_INTENTOS_LOCK = threading.Lock()


def excede_limite(clave: str, maximo: int, ventana_s: int) -> bool:
    """True si ``clave`` ya hizo ``maximo`` intentos en la ventana (sin anotar uno nuevo)."""
    ahora = time.time()
    with _INTENTOS_LOCK:
        marcas = [m for m in _INTENTOS.get(clave, []) if ahora - m < ventana_s]
        _INTENTOS[clave] = marcas
        return len(marcas) >= maximo


def anotar(clave: str) -> None:
    with _INTENTOS_LOCK:
        _INTENTOS.setdefault(clave, []).append(time.time())
        if len(_INTENTOS) > 5000:  # evita crecer sin límite
            for k in [k for k, v in _INTENTOS.items() if not v][:1000]:
                _INTENTOS.pop(k, None)


def ip_cliente() -> str:
    return request.remote_addr or "desconocida"


# --------------------------------------------------------------------------
# Validación y limpieza de entradas
# --------------------------------------------------------------------------
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HORA_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
USUARIO_RE = re.compile(r"^[a-z0-9_.-]{3,30}$")
CODIGO_RE = re.compile(r"^[A-Z0-9-]{1,12}$")
MIN_CLAVE = 8
CLAVES_PROHIBIDAS = {"12345678", "password", "contraseña", "contrasena", "admin1234", "rutave123"}


def limpiar(valor, maximo: int) -> str:
    if valor is None:
        return ""
    texto = "".join(c for c in str(valor) if c.isprintable())
    return " ".join(texto.split())[:maximo]


def a_float(valor, minimo: float, maximo: float):
    try:
        numero = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    if math.isnan(numero) or math.isinf(numero) or not minimo <= numero <= maximo:
        return None
    return numero


def a_int(valor, minimo: int, maximo: int):
    try:
        numero = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    return numero if minimo <= numero <= maximo else None


def coordenadas(lat, lon):
    la, lo = a_float(lat, -90, 90), a_float(lon, -180, 180)
    return (la, lo) if la is not None and lo is not None else None


AREA_GRADOS = 0.6          # ~65 km alrededor del centro del mapa
PARADA_MUY_CERCA_M = 15    # otra parada a menos de esto se considera duplicada
MAX_PUNTOS_TRAZADO = 4000


def en_area_de_servicio(lat: float, lon: float) -> bool:
    return abs(lat - CFG["centro_lat"]) <= AREA_GRADOS and abs(lon - CFG["centro_lon"]) <= AREA_GRADOS


def parada_mas_cercana(lat: float, lon: float, excepto_id: int | None = None):
    """(fila, metros) de la parada más próxima, o (None, None)."""
    mejor, dist = None, None
    for p in bd.listar_paradas(solo_activas=False):
        if p["id"] == excepto_id:
            continue
        d = plan.distancia_m(lat, lon, p["latitud"], p["longitud"])
        if dist is None or d < dist:
            mejor, dist = p, d
    return mejor, dist


def leer_trazado(texto):
    """Lee el trazado enviado por el editor: JSON ``[[lat, lon], ...]``.
    Devuelve la lista (posiblemente vacía) o None si no es válido."""
    if not texto or not str(texto).strip():
        return []
    try:
        datos = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(datos, list) or len(datos) > MAX_PUNTOS_TRAZADO:
        return None
    puntos = []
    for par in datos:
        if not isinstance(par, (list, tuple)) or len(par) != 2:
            return None
        c = coordenadas(par[0], par[1])
        if c is None or not en_area_de_servicio(*c):
            return None
        puntos.append([round(c[0], 6), round(c[1], 6)])
    return puntos


def recortar_trazado(trazado, desde, hasta):
    """Tramo del trazado entre los vértices más cercanos a dos puntos ``(lat, lon)``."""
    def mas_cercano(pt):
        return min(range(len(trazado)), key=lambda k: plan.distancia_m(pt[0], pt[1], trazado[k][0], trazado[k][1]))
    i, j = mas_cercano(desde), mas_cercano(hasta)
    if i >= j:
        return None
    return [desde] + trazado[i:j + 1] + [hasta]


def clave_nueva_error(nueva: str, repetir: str, usuario: str = ""):
    if len(nueva) < MIN_CLAVE:
        return f"La contraseña debe tener al menos {MIN_CLAVE} caracteres."
    if nueva.lower() in CLAVES_PROHIBIDAS or (usuario and nueva.lower() == usuario.lower()):
        return "Esa contraseña es demasiado previsible. Elige otra."
    if nueva != repetir:
        return "La contraseña y su repetición no coinciden."
    return None


def destino_seguro(destino: str | None) -> str | None:
    """Solo rutas internas ('/algo'): evita redirecciones a otros sitios."""
    if destino and destino.startswith("/") and not destino.startswith("//") and "\\" not in destino:
        return destino
    return None


# --------------------------------------------------------------------------
# Sesión, roles y CSRF
# --------------------------------------------------------------------------
def usuario_actual():
    if "usuario_cache" not in g:
        g.usuario_cache = None
        uid = session.get("uid")
        if uid:
            fila = bd.obtener_usuario(uid)
            if fila is not None and fila["activo"]:
                g.usuario_cache = fila
            else:
                session.clear()
    return g.usuario_cache


def login_requerido(funcion):
    @wraps(funcion)
    def envoltura(*args, **kwargs):
        if usuario_actual() is None:
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "no autorizado"}), 401
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return funcion(*args, **kwargs)
    return envoltura


def rol_requerido(*roles):
    def decorador(funcion):
        @wraps(funcion)
        @login_requerido
        def envoltura(*args, **kwargs):
            if usuario_actual()["rol"] not in roles:
                abort(403)
            return funcion(*args, **kwargs)
        return envoltura
    return decorador


admin_requerido = rol_requerido("admin")


def generar_csrf() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def csrf_valido() -> bool:
    enviado, guardado = request.form.get("csrf", ""), session.get("csrf", "")
    return bool(enviado) and bool(guardado) and secrets.compare_digest(enviado, guardado)


def exigir_csrf() -> None:
    if not csrf_valido():
        abort(400, description="El formulario caducó. Vuelve a cargar la página e inténtalo de nuevo.")


@app.before_request
def exigir_cambio_de_clave():
    """Con contraseña provisional solo se puede cambiarla o salir."""
    if request.endpoint in (None, "static", "cuenta", "salir", "salud", "tile_proxy"):
        return None
    usuario = usuario_actual()
    if usuario is not None and usuario["debe_cambiar"]:
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "debes cambiar tu contraseña"}), 403
        return redirect(url_for("cuenta"))
    return None


@app.after_request
def cabeceras(respuesta: Response) -> Response:
    h = respuesta.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
    h.setdefault("Content-Security-Policy", (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "img-src 'self' data: https://tile.openstreetmap.org https://*.tile.openstreetmap.org; "
        "connect-src 'self' https://router.project-osrm.org https://nominatim.openstreetmap.org; manifest-src 'self'; worker-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ))
    if request.path.startswith("/api/") or request.endpoint not in ("static", None):
        h.setdefault("Cache-Control", "no-cache")
    return respuesta


# --------------------------------------------------------------------------
# Plantillas: filtros y variables comunes
# --------------------------------------------------------------------------
def _local(texto: str | None):
    momento = bd.desde_iso(texto)
    return momento.astimezone(ZONA) if momento else None


@app.template_filter("fecha_hora")
def f_fecha_hora(texto):
    momento = _local(texto)
    return momento.strftime("%d/%m/%Y %H:%M") if momento else "—"


@app.template_filter("fecha")
def f_fecha(texto):
    if not texto:
        return "—"
    try:
        return datetime.strptime(str(texto)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return "—"


@app.template_filter("hace")
def f_hace(texto):
    momento = bd.desde_iso(texto)
    if momento is None:
        return "—"
    s = max(0, int((bd.ahora() - momento).total_seconds()))
    if s < 60:
        return "hace un momento"
    if s < 3600:
        return f"hace {s // 60} min"
    if s < 86400:
        return f"hace {s // 3600} h"
    if s < 2592000:
        return f"hace {s // 86400} d"
    return f"hace {s // 2592000} meses"


@app.template_filter("dinero")
def f_dinero(monto, moneda="VES"):
    if monto is None:
        return "—"
    texto = f"{monto:,.2f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return ("Bs. " if moneda == "VES" else "US$ ") + texto


@app.template_filter("metros")
def f_metros(valor):
    if valor is None:
        return "—"
    return f"{valor / 1000:.1f} km".replace(".", ",") if valor >= 1000 else f"{int(round(valor))} m"


@app.template_filter("contraste")
def f_contraste(color):
    """Texto blanco u oscuro, el que mejor se lea sobre el color de la ruta."""
    try:
        r, gr, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    except (TypeError, ValueError):
        return "#ffffff"
    luminancia = (0.299 * r + 0.587 * gr + 0.114 * b) / 255
    return "#12222b" if luminancia > 0.6 else "#ffffff"


def n_avisos() -> int:
    if "n_avisos_cache" not in g:
        try:
            g.n_avisos_cache = len(bd.incidencias_vigentes())
        except Exception:  # noqa: BLE001
            g.n_avisos_cache = 0
    return g.n_avisos_cache


ETIQUETAS_TIPO = {"desvio": "Desvío", "retraso": "Retraso", "interrupcion": "Interrupción", "otro": "Otro"}
ETIQUETAS_ESTADO = {"pendiente": "Pendiente", "validada": "Validada", "rechazada": "Rechazada",
                    "resuelta": "Resuelta"}
ETIQUETAS_ROL = {"pasajero": "Pasajero", "conductor": "Conductor", "admin": "Administrador"}
app.jinja_env.globals.update(csrf_token=generar_csrf, tipo_incidencia=ETIQUETAS_TIPO,
                             estado_incidencia=ETIQUETAS_ESTADO, etiqueta_rol=ETIQUETAS_ROL,
                             n_avisos=n_avisos)


@app.context_processor
def contexto_comun() -> dict:
    usuario = usuario_actual()
    return {
        "version": VERSION,
        "usuario": usuario,
        "es_admin": bool(usuario and usuario["rol"] == "admin"),
        "centro_mapa": {"lat": CFG["centro_lat"], "lon": CFG["centro_lon"], "zoom": CFG["zoom_inicial"]},
        "endpoint": request.endpoint or "",
        "pendientes_nav": bd.contar_pendientes() if usuario and usuario["rol"] == "admin" else 0,
    }


# --------------------------------------------------------------------------
# Serialización para el frontend
# --------------------------------------------------------------------------
def d_ruta(fila) -> dict:
    return {
        "id": fila["id"], "codigo": fila["codigo"], "nombre": fila["nombre"],
        "descripcion": fila["descripcion"], "tipo": fila["tipo"], "color": fila["color"],
        "frecuencia_min": fila["frecuencia_min"], "horario_inicio": fila["horario_inicio"],
        "horario_fin": fila["horario_fin"], "verificada": bool(fila["verificada"]),
        "verificada_en": fila["verificada_en"],
    }


def d_parada(fila) -> dict:
    return {"id": fila["id"], "nombre": fila["nombre"], "referencia": fila["referencia"],
            "lat": fila["latitud"], "lon": fila["longitud"]}


def d_tarifa(fila) -> dict:
    return {"id": fila["id"], "monto": fila["monto"], "moneda": fila["moneda"],
            "condicion": fila["condicion"], "origen": fila["origen"], "fuente": fila["fuente"],
            "fecha_verificacion": fila["fecha_verificacion"]}


def d_aviso(fila) -> dict:
    return {"id": fila["id"], "tipo": fila["tipo"], "descripcion": fila["descripcion"],
            "ruta": fila["ruta_codigo"], "creada": fila["creada"], "vence": fila["vence"],
            "lat": fila["latitud"], "lon": fila["longitud"]}


def tarifa_principal(tarifas) -> dict | None:
    """La tarifa 'general' vigente (o la primera) de una lista de filas de una ruta."""
    for t in tarifas:
        if t["condicion"] == "general":
            return d_tarifa(t)
    return d_tarifa(tarifas[0]) if tarifas else None


def tarifas_por_ruta() -> dict[int, list]:
    agrupadas: dict[int, list] = {}
    for t in bd.tarifas_vigentes():
        agrupadas.setdefault(t["ruta_id"], []).append(t)
    return agrupadas


def datos_ruta(fila) -> dict:
    paradas = bd.paradas_de_ruta(fila["id"])
    return {
        **d_ruta(fila),
        "paradas": {s: [d_parada(p) for p in paradas[s] if p["activa"]] for s in bd.SENTIDOS},
        "trazado": bd.trazados_de_ruta(fila["id"]),
        "tarifas": [d_tarifa(t) for t in bd.tarifas_de_ruta(fila["id"])],
        "avisos": [d_aviso(a) for a in bd.incidencias_vigentes(fila["id"])],
    }


def lineas_para_mapa() -> list[dict]:
    trazados = bd.todos_los_trazados()
    return [{"codigo": l["ruta"]["codigo"], "nombre": l["ruta"]["nombre"], "color": l["ruta"]["color"],
             "sentido": l["sentido"],
             "puntos": trazados.get((l["ruta"]["id"], l["sentido"])) or [[p["lat"], p["lon"]] for p in l["paradas"]]}
            for l in bd.red_activa()]


# --------------------------------------------------------------------------
# Sitio público
# --------------------------------------------------------------------------
@app.route("/")
def inicio():
    paradas = [d_parada(p) for p in bd.listar_paradas() if p["n_rutas"]]
    return render_template("inicio.html", paradas=paradas, red=lineas_para_mapa(),
                           total_avisos=n_avisos())


@app.route("/rutas")
def rutas():
    tarifas = tarifas_por_ruta()
    tipo = request.args.get("tipo", "")
    lista = []
    for r in bd.listar_rutas():
        if tipo in bd.TIPOS_RUTA and r["tipo"] != tipo:
            continue
        lista.append({**d_ruta(r), "tarifa": tarifa_principal(tarifas.get(r["id"], []))})
    return render_template("rutas.html", rutas=lista, filtro=tipo)


@app.route("/rutas/<codigo>")
def ruta(codigo: str):
    fila = bd.obtener_ruta_por_codigo(codigo.upper())
    if fila is None or not fila["activa"]:
        abort(404)
    bd.registrar_consulta("ruta", fila["id"])
    return render_template("ruta.html", r=datos_ruta(fila))


@app.route("/tarifas")
def tarifas():
    return render_template("tarifas.html", tarifas=bd.tarifas_vigentes())


@app.route("/avisos")
def avisos():
    return render_template("avisos.html", avisos=bd.incidencias_vigentes())


@app.route("/offline")
def offline():
    return render_template("offline.html")


# --------------------------------------------------------------------------
# Reporte de incidencias (público, con validación posterior)
# --------------------------------------------------------------------------
def procesar_incidencia(datos: dict):
    """Valida y guarda un reporte. Devuelve ``(id, error)``."""
    ip = ip_cliente()
    if excede_limite("incidencia:" + ip, 5, 600):
        return None, "Enviaste varios reportes seguidos. Espera unos minutos."
    if datos.get("sitio_web"):  # campo trampa para bots: se descarta en silencio
        return 0, None

    tipo = datos.get("tipo")
    if tipo not in bd.TIPOS_INCIDENCIA:
        return None, "Elige el tipo de incidencia."
    descripcion = limpiar(datos.get("descripcion"), 500)
    if len(descripcion) < 10:
        return None, "Describe lo ocurrido con al menos 10 caracteres."

    ruta_id = None
    if datos.get("ruta_id") not in (None, "", 0, "0"):
        ruta_id = a_int(datos.get("ruta_id"), 1, 10**9)
        if ruta_id is None or bd.obtener_ruta(ruta_id) is None:
            return None, "La ruta elegida no existe."

    lat = lon = None
    if datos.get("latitud") not in (None, "") or datos.get("longitud") not in (None, ""):
        par = coordenadas(datos.get("latitud"), datos.get("longitud"))
        if par is None:
            return None, "La ubicación indicada no es válida."
        lat, lon = par

    usuario = usuario_actual()
    origen = usuario["rol"] if usuario else "anonimo"
    anotar("incidencia:" + ip)
    nuevo = bd.crear_incidencia(ruta_id, tipo, descripcion, origen,
                                usuario["id"] if usuario else None, lat, lon)
    bd.registrar_evento("incidencia_reportada", f"#{nuevo} {tipo} ({origen})", ip)
    return nuevo, None


@app.route("/reportar", methods=["GET", "POST"])
def reportar():
    rutas_activas = bd.listar_rutas()
    valores = {"ruta_id": request.args.get("ruta", ""), "tipo": "", "descripcion": ""}
    if request.method == "POST":
        exigir_csrf()
        valores = {k: request.form.get(k, "") for k in
                   ("ruta_id", "tipo", "descripcion", "latitud", "longitud", "sitio_web")}
        nuevo, error = procesar_incidencia(valores)
        if error:
            flash(error, "error")
        else:
            flash("Gracias. Tu reporte quedó pendiente de validación y se publicará "
                  "cuando un administrador lo confirme.", "ok")
            return redirect(url_for("mis_reportes") if usuario_actual() else url_for("reportar"))
    return render_template("reportar.html", rutas=rutas_activas, v=valores)


@app.route("/mis-reportes")
@login_requerido
def mis_reportes():
    return render_template("mis_reportes.html", reportes=bd.incidencias_de_usuario(usuario_actual()["id"]))


# --------------------------------------------------------------------------
# Cuentas
# --------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    siguiente = destino_seguro(request.values.get("next"))
    if usuario_actual() is not None:
        return redirect(siguiente or url_for("inicio"))
    if request.method == "POST":
        exigir_csrf()
        ip = ip_cliente()
        if excede_limite("login:" + ip, 6, 300):
            bd.registrar_evento("login_bloqueado", "demasiados intentos", ip)
            flash("Demasiados intentos fallidos. Espera unos minutos.", "error")
            return render_template("login.html", siguiente=siguiente or "", usuario_intento=""), 429
        nombre = request.form.get("usuario", "").strip().lower()
        fila = bd.verificar_usuario(nombre, request.form.get("clave", ""))
        if fila is not None:
            session.clear()
            session["uid"] = fila["id"]
            session.permanent = True
            generar_csrf()
            bd.registrar_evento("login_ok", fila["usuario"], ip)
            if fila["debe_cambiar"]:
                return redirect(url_for("cuenta"))
            return redirect(siguiente or (url_for("admin_inicio") if fila["rol"] == "admin" else url_for("inicio")))
        anotar("login:" + ip)
        bd.registrar_evento("login_fallido", nombre[:60], ip)
        flash("Usuario o contraseña incorrectos.", "error")
        return render_template("login.html", siguiente=siguiente or "", usuario_intento=nombre), 401
    return render_template("login.html", siguiente=siguiente or "", usuario_intento="")


@app.route("/registro", methods=["GET", "POST"])
def registro():
    if usuario_actual() is not None:
        return redirect(url_for("inicio"))
    v = {"usuario": "", "nombre": ""}
    if request.method == "POST":
        exigir_csrf()
        ip = ip_cliente()
        v = {"usuario": request.form.get("usuario", "").strip().lower(),
             "nombre": limpiar(request.form.get("nombre"), 60)}
        clave, repetir = request.form.get("clave", ""), request.form.get("repetir", "")
        error = None
        if excede_limite("registro:" + ip, 5, 3600):
            error = "Se crearon varias cuentas desde esta conexión. Inténtalo más tarde."
        elif not USUARIO_RE.match(v["usuario"]):
            error = "El usuario debe tener de 3 a 30 caracteres: letras minúsculas, números, punto, guion o guion bajo."
        elif bd.obtener_usuario_por_nombre(v["usuario"]) is not None:
            error = "Ese nombre de usuario ya está en uso."
        else:
            error = clave_nueva_error(clave, repetir, v["usuario"])
        if error:
            flash(error, "error")
        else:
            anotar("registro:" + ip)
            nuevo = bd.crear_usuario(v["usuario"], clave, "pasajero", v["nombre"])
            bd.registrar_evento("registro", v["usuario"], ip)
            session.clear()
            session["uid"] = nuevo
            session.permanent = True
            generar_csrf()
            flash("Cuenta creada. Ya puedes reportar incidencias con tu usuario.", "ok")
            return redirect(url_for("inicio"))
    return render_template("registro.html", v=v, min_clave=MIN_CLAVE)


@app.route("/salir", methods=["POST"])
def salir():
    if csrf_valido() and usuario_actual() is not None:
        bd.registrar_evento("logout", usuario_actual()["usuario"], ip_cliente())
    session.clear()
    return redirect(url_for("inicio"))


@app.route("/cuenta", methods=["GET", "POST"])
@login_requerido
def cuenta():
    usuario = usuario_actual()
    if request.method == "POST":
        exigir_csrf()
        actual = request.form.get("actual", "")
        nueva, repetir = request.form.get("nueva", ""), request.form.get("repetir", "")
        if excede_limite("clave:" + str(usuario["id"]), 6, 300):
            flash("Demasiados intentos. Espera unos minutos.", "error")
        elif bd.verificar_usuario(usuario["usuario"], actual) is None:
            anotar("clave:" + str(usuario["id"]))
            flash("La contraseña actual no es correcta.", "error")
        elif actual == nueva:
            flash("La nueva contraseña debe ser distinta de la actual.", "error")
        elif (error := clave_nueva_error(nueva, repetir, usuario["usuario"])):
            flash(error, "error")
        else:
            bd.cambiar_clave(usuario["id"], nueva)
            bd.registrar_evento("clave_cambiada", usuario["usuario"], ip_cliente())
            flash("Contraseña actualizada.", "ok")
            return redirect(url_for("admin_inicio") if usuario["rol"] == "admin" else url_for("inicio"))
    return render_template("cuenta.html", forzado=bool(usuario["debe_cambiar"]), min_clave=MIN_CLAVE)


# --------------------------------------------------------------------------
# API pública (JSON)
# --------------------------------------------------------------------------
def error_api(mensaje: str, codigo: int = 400):
    return jsonify({"ok": False, "error": mensaje}), codigo


@app.route("/api/rutas")
def api_rutas():
    tarifas = tarifas_por_ruta()
    return jsonify({"ok": True, "rutas": [
        {**d_ruta(r), "tarifa": tarifa_principal(tarifas.get(r["id"], []))} for r in bd.listar_rutas()]})


@app.route("/api/rutas/<codigo>")
def api_ruta(codigo: str):
    fila = bd.obtener_ruta_por_codigo(codigo.upper())
    if fila is None or not fila["activa"]:
        return error_api("ruta no encontrada", 404)
    bd.registrar_consulta("ruta", fila["id"])
    return jsonify({"ok": True, "ruta": datos_ruta(fila)})


@app.route("/api/paradas")
def api_paradas():
    paradas = [d_parada(p) for p in bd.listar_paradas() if p["n_rutas"]]
    if request.args.get("lat") or request.args.get("lon"):
        par = coordenadas(request.args.get("lat"), request.args.get("lon"))
        if par is None:
            return error_api("lat y lon deben ser coordenadas válidas")
        radio = a_float(request.args.get("radio", 600), 50, 3000) or 600
        paradas = plan.paradas_cercanas(paradas, par[0], par[1], radio)
    return jsonify({"ok": True, "paradas": paradas})


@app.route("/api/avisos")
def api_avisos():
    return jsonify({"ok": True, "avisos": [d_aviso(a) for a in bd.incidencias_vigentes()]})


@app.route("/api/planificar")
def api_planificar():
    origen = coordenadas(request.args.get("olat"), request.args.get("olon"))
    destino = coordenadas(request.args.get("dlat"), request.args.get("dlon"))
    if origen is None or destino is None:
        return error_api("Indica origen y destino (olat, olon, dlat, dlon).")
    radio = a_float(request.args.get("radio", 500), 150, 1500) or 500

    inicio_t = time.perf_counter()
    resultado = plan.planificar(
        bd.red_activa(), origen, destino, radio_m=radio,
        vel_bus_m_min=CFG["velocidad_bus_kmh"] * 1000 / 60,
        vel_pie_m_min=CFG["velocidad_caminando_m_min"])
    ms = round((time.perf_counter() - inicio_t) * 1000)

    opciones = resultado["opciones"]
    trazados = bd.todos_los_trazados()
    for o in opciones:
        for t in o["tramos"]:
            traza = trazados.get((t["ruta"]["id"], t.get("sentido")))
            if traza:
                corte = recortar_trazado(traza, (t["sube"]["lat"], t["sube"]["lon"]), (t["baja"]["lat"], t["baja"]["lon"]))
                if corte:
                    t["recorrido"] = corte
    ids = {t["ruta"]["id"] for o in opciones for t in o["tramos"]}
    avisos_por_ruta: dict[int, list] = {}
    for a in bd.incidencias_vigentes():
        if a["ruta_id"] in ids:
            avisos_por_ruta.setdefault(a["ruta_id"], []).append(d_aviso(a))
    primera = opciones[0]["tramos"][0]["ruta"]["id"] if opciones else None
    bd.registrar_consulta("planificar", primera, len(opciones), ms)

    return jsonify({"ok": True, "opciones": opciones, "mensaje": resultado["mensaje"],
                    "avisos_por_ruta": avisos_por_ruta, "ms": ms,
                    "nota": "Tiempos estimados con distancias en línea recta; son una referencia."})


def _cuerpo_json():
    cuerpo = request.get_json(silent=True) if request.is_json else None
    return cuerpo if isinstance(cuerpo, dict) else None


@app.route("/api/incidencias", methods=["POST"])
def api_incidencias():
    cuerpo = _cuerpo_json()  # exigir JSON impide envíos desde formularios de otros sitios
    if cuerpo is None:
        return error_api("Envía el reporte como JSON (Content-Type: application/json).", 415)
    nuevo, error = procesar_incidencia(cuerpo)
    if error:
        return error_api(error, 429 if "Espera" in error else 400)
    return jsonify({"ok": True, "id": nuevo, "estado": "pendiente"}), 201


@app.route("/api/valoracion", methods=["POST"])
def api_valoracion():
    cuerpo = _cuerpo_json()
    if cuerpo is None:
        return error_api("Envía la valoración como JSON.", 415)
    ip = ip_cliente()
    if excede_limite("valoracion:" + ip, 5, 3600):
        return error_api("Ya enviaste varias valoraciones. Gracias, inténtalo más tarde.", 429)
    puntuacion = a_int(cuerpo.get("puntuacion"), 1, 5)
    if puntuacion is None:
        return error_api("La puntuación debe ser de 1 a 5.")
    anotar("valoracion:" + ip)
    bd.guardar_valoracion(puntuacion, limpiar(cuerpo.get("comentario"), 300))
    return jsonify({"ok": True}), 201


@app.route("/salud")
def salud():
    try:
        bd.listar_rutas()
        return jsonify({"ok": True, "version": VERSION})
    except Exception:  # noqa: BLE001
        log.exception("Fallo en /salud")
        return error_api("base de datos no disponible", 503)


# --------------------------------------------------------------------------
# PWA y caché de tiles
# --------------------------------------------------------------------------
TILE_CACHE = os.path.join(DIR_DATOS, "tiles_cache")
TILE_UA = "RUTA-VE/1.0 (lexa64028@gmail.com)"


@app.route("/tiles/<int:z>/<int:x>/<int:y>.png")
def tile_proxy(z: int, x: int, y: int):
    if not (0 <= z <= 19 and 0 <= x < (1 << z) and 0 <= y < (1 << z)):
        abort(404)
    ruta_tile = os.path.join(TILE_CACHE, str(z), str(x), f"{y}.png")
    if os.path.exists(ruta_tile):
        resp = send_from_directory(os.path.dirname(ruta_tile), f"{y}.png", mimetype="image/png")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp
    url = f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    req = urllib.request.Request(url, headers={"User-Agent": TILE_UA, "Accept": "image/png"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
    except urllib.error.HTTPError as exc:
        return Response(status=exc.code)
    except Exception:
        return Response(status=502)
    if not data:
        return Response(status=502)
    os.makedirs(os.path.dirname(ruta_tile), exist_ok=True)
    tmp = ruta_tile + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, ruta_tile)
    resp = Response(data, mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/sw.js")
def service_worker():
    respuesta = send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")
    respuesta.headers["Cache-Control"] = "no-cache"
    respuesta.headers["Service-Worker-Allowed"] = "/"
    return respuesta


@app.route("/manifest.webmanifest")
def manifiesto():
    return send_from_directory(app.static_folder, "manifest.webmanifest",
                               mimetype="application/manifest+json")


# --------------------------------------------------------------------------
# Administración
# --------------------------------------------------------------------------
def leer_ruta_form(form):
    codigo = limpiar(form.get("codigo"), 12).upper().replace(" ", "")
    nombre = limpiar(form.get("nombre"), 80)
    tipo = form.get("tipo", "urbana")
    color = form.get("color", "")
    frecuencia = form.get("frecuencia_min", "").strip()
    inicio_h, fin_h = form.get("horario_inicio", "").strip(), form.get("horario_fin", "").strip()
    if not CODIGO_RE.match(codigo):
        return None, "El código debe tener de 1 a 12 caracteres: letras, números o guion (por ejemplo 7 o A-12)."
    if not nombre:
        return None, "Escribe el nombre de la ruta."
    if tipo not in bd.TIPOS_RUTA:
        return None, "Elige si la ruta es urbana o suburbana."
    if not COLOR_RE.match(color):
        return None, "El color no es válido."
    freq = None
    if frecuencia:
        freq = a_int(frecuencia, 1, 240)
        if freq is None:
            return None, "La frecuencia debe ser un número de minutos entre 1 y 240."
    for hora in (inicio_h, fin_h):
        if hora and not HORA_RE.match(hora):
            return None, "Los horarios deben tener formato HH:MM (por ejemplo 05:30)."
    return {"codigo": codigo, "nombre": nombre, "descripcion": limpiar(form.get("descripcion"), 400),
            "tipo": tipo, "color": color.upper(), "frecuencia_min": freq,
            "horario_inicio": inicio_h, "horario_fin": fin_h,
            "activa": 1 if form.get("activa") == "1" else 0}, None


def leer_ids(texto: str) -> list[int] | None:
    ids: list[int] = []
    for parte in (texto or "").split(","):
        parte = parte.strip()
        if not parte:
            continue
        numero = a_int(parte, 1, 10**9)
        if numero is None:
            return None
        ids.append(numero)
    return ids if len(ids) <= 200 else None


@app.route("/admin")
@admin_requerido
def admin_inicio():
    return render_template("admin/inicio.html", e=bd.estadisticas(),
                           pendientes=bd.listar_incidencias("pendiente", 5),
                           eventos=bd.listar_eventos(8))


@app.route("/admin/rutas")
@admin_requerido
def admin_rutas():
    tarifas = tarifas_por_ruta()
    filas = []
    for r in bd.listar_rutas(solo_activas=False):
        p = bd.paradas_de_ruta(r["id"])
        filas.append({"r": r, "n_ida": len(p["ida"]), "n_vuelta": len(p["vuelta"]),
                      "tiene_tarifa": bool(tarifas.get(r["id"]))})
    return render_template("admin/rutas.html", filas=filas)


@app.route("/admin/rutas/nueva", methods=["GET", "POST"])
@admin_requerido
def admin_ruta_nueva():
    valores = {"codigo": "", "nombre": "", "descripcion": "", "tipo": "urbana", "color": "#0B5FFF",
               "frecuencia_min": "", "horario_inicio": "", "horario_fin": "", "activa": 1}
    if request.method == "POST":
        exigir_csrf()
        datos, error = leer_ruta_form(request.form)
        valores.update({k: request.form.get(k, "") for k in valores if k != "activa"})
        valores["activa"] = 1 if request.form.get("activa") == "1" else 0
        if error is None and bd.obtener_ruta_por_codigo(datos["codigo"]) is not None:
            error = "Ya existe una ruta con ese código."
        if error:
            flash(error, "error")
        else:
            nueva = bd.crear_ruta(datos)
            bd.registrar_evento("ruta_creada", datos["codigo"], ip_cliente())
            flash("Ruta creada. Ahora agrega sus paradas.", "ok")
            return redirect(url_for("admin_ruta", ruta_id=nueva))
    return render_template("admin/ruta_form.html", v=valores, ruta=None, paradas_ruta=None, todas=[])


@app.route("/admin/rutas/<int:ruta_id>", methods=["GET", "POST"])
@admin_requerido
def admin_ruta(ruta_id: int):
    fila = bd.obtener_ruta(ruta_id)
    if fila is None:
        abort(404)
    valores = dict(fila)
    if request.method == "POST":
        request.max_content_length = 1024 * 1024   # el trazado dibujado puede pesar decenas de KB
        exigir_csrf()
        datos, error = leer_ruta_form(request.form)
        valores.update({k: request.form.get(k, "") for k in valores if k in bd.CAMPOS_RUTA and k != "activa"})
        valores["activa"] = 1 if request.form.get("activa") == "1" else 0
        ids = {s: leer_ids(request.form.get("paradas_" + s, "")) for s in bd.SENTIDOS}
        trazos = {s: leer_trazado(request.form.get("trazado_" + s, "")) for s in bd.SENTIDOS}
        if error is None and any(v is None for v in trazos.values()):
            error = ("El trazado dibujado no es válido o sale del área de servicio. "
                     "Recarga la página y vuelve a dibujarlo.")
        if error is None:
            otra = bd.obtener_ruta_por_codigo(datos["codigo"])
            if otra is not None and otra["id"] != ruta_id:
                error = "Ya existe otra ruta con ese código."
            elif any(v is None for v in ids.values()):
                error = "La lista de paradas no es válida."
            else:
                existentes = {p["id"] for p in bd.listar_paradas(solo_activas=False)}
                if any(i not in existentes for lista in ids.values() for i in lista):
                    error = "Alguna parada elegida ya no existe. Recarga la página."
        if error:
            flash(error, "error")
        else:
            bd.actualizar_ruta(ruta_id, datos)
            for sentido, lista in ids.items():
                bd.guardar_paradas_ruta(ruta_id, sentido, lista)
            for sentido, puntos in trazos.items():
                bd.guardar_trazado(ruta_id, sentido, puntos)
            bd.registrar_evento("ruta_editada", datos["codigo"], ip_cliente())
            flash("Ruta guardada.", "ok")
            return redirect(url_for("admin_ruta", ruta_id=ruta_id))
    actuales = bd.paradas_de_ruta(ruta_id)
    paradas_ruta = {s: [d_parada(p) for p in actuales[s]] for s in bd.SENTIDOS}
    trazado_ruta = {s: bd.trazados_de_ruta(ruta_id).get(s, []) for s in bd.SENTIDOS}
    if request.method == "POST":
        for s in bd.SENTIDOS:
            if trazos.get(s) is not None:
                trazado_ruta[s] = trazos[s]
        for s in bd.SENTIDOS:  # conserva lo que el administrador estaba armando
            mapa = {p["id"]: d_parada(p) for p in bd.listar_paradas(solo_activas=False)}
            ids_post = leer_ids(request.form.get("paradas_" + s, "")) or []
            paradas_ruta[s] = [mapa[i] for i in ids_post if i in mapa]
    return render_template("admin/ruta_form.html", v=valores, ruta=fila, paradas_ruta=paradas_ruta,
                           trazado_ruta=trazado_ruta,
                           todas=[d_parada(p) for p in bd.listar_paradas(solo_activas=False)],
                           tarifas=bd.tarifas_de_ruta(ruta_id))


@app.route("/admin/rutas/<int:ruta_id>/verificar", methods=["POST"])
@admin_requerido
def admin_ruta_verificar(ruta_id: int):
    exigir_csrf()
    fila = bd.obtener_ruta(ruta_id)
    if fila is None:
        abort(404)
    marcar = not fila["verificada"]
    bd.marcar_ruta_verificada(ruta_id, marcar)
    bd.registrar_evento("ruta_verificada" if marcar else "ruta_no_verificada", fila["codigo"], ip_cliente())
    flash("Ruta marcada como verificada en campo." if marcar else "Ruta marcada como sin verificar.", "ok")
    return redirect(destino_seguro(request.form.get("volver")) or url_for("admin_rutas"))


@app.route("/admin/rutas/<int:ruta_id>/eliminar", methods=["POST"])
@admin_requerido
def admin_ruta_eliminar(ruta_id: int):
    exigir_csrf()
    fila = bd.obtener_ruta(ruta_id)
    if fila is None:
        abort(404)
    if request.form.get("confirmar", "").strip().upper() != fila["codigo"]:
        flash("No se eliminó: escribe el código exacto de la ruta para confirmar.", "error")
        return redirect(url_for("admin_ruta", ruta_id=ruta_id))
    bd.eliminar_ruta(ruta_id)
    bd.registrar_evento("ruta_eliminada", fila["codigo"], ip_cliente())
    flash(f"Ruta {fila['codigo']} eliminada con sus tarifas y recorrido.", "ok")
    return redirect(url_for("admin_rutas"))


def validar_parada(nombre, referencia, lat, lon, activa=True, excepto_id=None, forzar=False):
    """Valida los datos de una parada. Devuelve (datos, error, duplicada)."""
    nombre = limpiar(nombre, 80)
    par = coordenadas(lat, lon)
    if not nombre:
        return None, "Escribe el nombre de la parada.", None
    if par is None:
        return None, "Marca la ubicación de la parada en el mapa o escribe latitud y longitud válidas.", None
    if not en_area_de_servicio(*par):
        return None, ("Esa ubicación queda a más de 65 km de Barquisimeto. Revisa las coordenadas "
                      "(en Venezuela la longitud es negativa, por ejemplo -69.35)."), None
    if not forzar:
        cercana, dist = parada_mas_cercana(par[0], par[1], excepto_id)
        if cercana is not None and dist <= PARADA_MUY_CERCA_M:
            return None, (f"Ya existe la parada «{cercana['nombre']}» a {round(dist)} m de ese punto. "
                          "Si es otra parada distinta, confirma que quieres crearla igual."), cercana
    return {"nombre": nombre, "referencia": limpiar(referencia, 120),
            "latitud": par[0], "longitud": par[1], "activa": bool(activa)}, None, None


def leer_parada_form(form, excepto_id=None):
    return validar_parada(form.get("nombre"), form.get("referencia"), form.get("latitud"), form.get("longitud"),
                          form.get("activa", "1") == "1", excepto_id, form.get("forzar") == "1")


@app.route("/admin/api/paradas", methods=["POST"])
@admin_requerido
def admin_api_parada_nueva():
    """Crea una parada desde el editor de recorridos (sin recargar la página)."""
    cuerpo = _cuerpo_json()  # exigir JSON impide envíos desde formularios de otros sitios
    if cuerpo is None:
        return error_api("Envía los datos como JSON (Content-Type: application/json).", 415)
    datos, error, cercana = validar_parada(cuerpo.get("nombre"), cuerpo.get("referencia"), cuerpo.get("latitud"),
                                           cuerpo.get("longitud"), True, None, cuerpo.get("forzar") is True)
    if error:
        respuesta = {"ok": False, "error": error}
        if cercana is not None:
            respuesta["cercana"] = d_parada(cercana)
        return jsonify(respuesta), 409 if cercana is not None else 400
    nueva = bd.crear_parada(datos["nombre"], datos["referencia"], datos["latitud"], datos["longitud"])
    bd.registrar_evento("parada_creada", datos["nombre"], ip_cliente())
    return jsonify({"ok": True, "parada": d_parada(bd.obtener_parada(nueva))}), 201


@app.route("/admin/paradas", methods=["GET", "POST"])
@admin_requerido
def admin_paradas():
    editar = bd.obtener_parada(a_int(request.args.get("editar"), 1, 10**9) or 0)
    valores = ({"id": editar["id"], "nombre": editar["nombre"], "referencia": editar["referencia"],
                "latitud": editar["latitud"], "longitud": editar["longitud"], "activa": bool(editar["activa"])}
               if editar else {"id": "", "nombre": "", "referencia": "", "latitud": "", "longitud": "", "activa": True})
    duplicada = None
    if request.method == "POST":
        exigir_csrf()
        parada_id = a_int(request.form.get("id"), 1, 10**9)
        datos, error, duplicada = leer_parada_form(request.form, parada_id)
        if error:
            flash(error, "error")
            valores = {"id": parada_id or "", "nombre": request.form.get("nombre", ""),
                       "referencia": request.form.get("referencia", ""), "latitud": request.form.get("latitud", ""),
                       "longitud": request.form.get("longitud", ""), "activa": request.form.get("activa", "1") == "1"}
        elif parada_id:
            if bd.obtener_parada(parada_id) is None:
                abort(404)
            bd.actualizar_parada(parada_id, datos["nombre"], datos["referencia"], datos["latitud"],
                                 datos["longitud"], datos["activa"])
            bd.registrar_evento("parada_editada", datos["nombre"], ip_cliente())
            flash("Parada actualizada.", "ok")
            return redirect(url_for("admin_paradas"))
        else:
            bd.crear_parada(datos["nombre"], datos["referencia"], datos["latitud"], datos["longitud"])
            bd.registrar_evento("parada_creada", datos["nombre"], ip_cliente())
            flash("Parada creada.", "ok")
            return redirect(url_for("admin_paradas"))
    todas = bd.listar_paradas(solo_activas=False)
    usos = bd.rutas_por_parada()
    return render_template("admin/paradas.html", paradas=todas, editar=editar, usos=usos, v=valores,
                           duplicada=duplicada,
                           puntos=[{**d_parada(p), "activa": bool(p["activa"]), "verificada": bool(p["verificada"]),
                                    "rutas": usos.get(p["id"], [])} for p in todas])


@app.route("/admin/paradas/<int:parada_id>/accion", methods=["POST"])
@admin_requerido
def admin_parada_accion(parada_id: int):
    exigir_csrf()
    fila = bd.obtener_parada(parada_id)
    if fila is None:
        abort(404)
    accion = request.form.get("accion")
    if accion == "eliminar":
        if bd.eliminar_parada(parada_id):
            bd.registrar_evento("parada_eliminada", fila["nombre"], ip_cliente())
            flash("Parada eliminada.", "ok")
        else:
            flash("No se puede eliminar: hay rutas que pasan por esta parada. "
                  "Quítala de esas rutas o desactívala.", "error")
    elif accion == "verificar":
        marcar = not fila["verificada"]
        bd.marcar_parada_verificada(parada_id, marcar)
        bd.registrar_evento("parada_verificada" if marcar else "parada_no_verificada", fila["nombre"], ip_cliente())
        flash("Parada marcada como verificada en campo." if marcar else "Parada marcada como sin verificar.", "ok")
    return redirect(url_for("admin_paradas"))


@app.route("/admin/tarifas", methods=["GET", "POST"])
@admin_requerido
def admin_tarifas():
    rutas_todas = bd.listar_rutas(solo_activas=False)
    valores = {"ruta_id": "", "monto": "", "moneda": "VES", "condicion": "general",
               "origen": "oficial", "fuente": "", "fecha_verificacion": date.today().isoformat()}
    if request.method == "POST":
        exigir_csrf()
        valores = {k: request.form.get(k, "").strip() for k in valores}
        ruta_id = a_int(valores["ruta_id"], 1, 10**9)
        monto = a_float(valores["monto"], 0.01, 1_000_000)
        condicion = limpiar(valores["condicion"], 30).lower() or "general"
        error = None
        if ruta_id is None or bd.obtener_ruta(ruta_id) is None:
            error = "Elige la ruta."
        elif monto is None:
            error = "El monto debe ser un número mayor que cero."
        elif valores["moneda"] not in bd.MONEDAS:
            error = "Elige la moneda."
        elif valores["origen"] not in bd.ORIGENES_TARIFA:
            error = "Indica si la tarifa es oficial o reportada."
        else:
            try:
                fecha = datetime.strptime(valores["fecha_verificacion"], "%Y-%m-%d").date()
                if fecha > date.today():
                    error = "La fecha de verificación no puede ser futura."
            except ValueError:
                error = "La fecha de verificación no es válida."
        if error:
            flash(error, "error")
        else:
            bd.registrar_tarifa(ruta_id, monto, valores["moneda"], condicion, valores["origen"],
                                limpiar(valores["fuente"], 120), valores["fecha_verificacion"])
            bd.registrar_evento("tarifa_registrada", f"ruta {ruta_id}: {monto} {valores['moneda']}", ip_cliente())
            flash("Tarifa registrada. La anterior de esa ruta y condición quedó en el historial.", "ok")
            return redirect(url_for("admin_tarifas"))
    return render_template("admin/tarifas.html", tarifas=bd.todas_las_tarifas(), rutas=rutas_todas, v=valores)


@app.route("/admin/tarifas/<int:tarifa_id>/eliminar", methods=["POST"])
@admin_requerido
def admin_tarifa_eliminar(tarifa_id: int):
    exigir_csrf()
    bd.eliminar_tarifa(tarifa_id)
    bd.registrar_evento("tarifa_eliminada", f"#{tarifa_id}", ip_cliente())
    flash("Tarifa eliminada.", "ok")
    return redirect(url_for("admin_tarifas"))


@app.route("/admin/incidencias")
@admin_requerido
def admin_incidencias():
    estado = request.args.get("estado", "pendiente")
    if estado not in bd.ESTADOS_INCIDENCIA and estado != "todas":
        estado = "pendiente"
    lista = bd.listar_incidencias(None if estado == "todas" else estado)
    return render_template("admin/incidencias.html", incidencias=lista, estado=estado,
                           pendientes=bd.contar_pendientes())


@app.route("/admin/incidencias/<int:incidencia_id>", methods=["POST"])
@admin_requerido
def admin_incidencia_accion(incidencia_id: int):
    exigir_csrf()
    if bd.obtener_incidencia(incidencia_id) is None:
        abort(404)
    destino = {"validar": "validada", "rechazar": "rechazada", "resolver": "resuelta"}.get(
        request.form.get("accion", ""))
    if destino is None:
        abort(400)
    horas = a_int(request.form.get("horas"), 1, 24 * 14)
    bd.resolver_incidencia(incidencia_id, destino, usuario_actual()["usuario"],
                           limpiar(request.form.get("nota"), 200), horas)
    bd.registrar_evento("incidencia_" + destino, f"#{incidencia_id}", ip_cliente())
    flash(f"Incidencia #{incidencia_id}: {ETIQUETAS_ESTADO[destino].lower()}.", "ok")
    return redirect(url_for("admin_incidencias", estado=request.form.get("volver", "pendiente")))


@app.route("/admin/usuarios", methods=["GET", "POST"])
@admin_requerido
def admin_usuarios():
    v = {"usuario": "", "nombre": "", "rol": "conductor"}
    if request.method == "POST":
        exigir_csrf()
        v = {"usuario": request.form.get("usuario", "").strip().lower(),
             "nombre": limpiar(request.form.get("nombre"), 60), "rol": request.form.get("rol", "")}
        if not USUARIO_RE.match(v["usuario"]):
            flash("El usuario debe tener de 3 a 30 caracteres: minúsculas, números, punto, guion o guion bajo.", "error")
        elif v["rol"] not in bd.ROLES:
            flash("Elige un rol.", "error")
        elif bd.obtener_usuario_por_nombre(v["usuario"]) is not None:
            flash("Ese nombre de usuario ya está en uso.", "error")
        else:
            provisional = secrets.token_urlsafe(8)
            bd.crear_usuario(v["usuario"], provisional, v["rol"], v["nombre"], debe_cambiar=True)
            bd.registrar_evento("usuario_creado", f"{v['usuario']} ({v['rol']})", ip_cliente())
            flash(f"Usuario creado. Contraseña provisional (se muestra una sola vez): {provisional}", "clave")
            return redirect(url_for("admin_usuarios"))
    return render_template("admin/usuarios.html", usuarios=bd.listar_usuarios(), v=v)


@app.route("/admin/usuarios/<int:usuario_id>/accion", methods=["POST"])
@admin_requerido
def admin_usuario_accion(usuario_id: int):
    exigir_csrf()
    fila = bd.obtener_usuario(usuario_id)
    if fila is None:
        abort(404)
    yo = usuario_actual()
    accion = request.form.get("accion")
    es_ultimo_admin = fila["rol"] == "admin" and fila["activo"] and bd.contar_admins_activos() <= 1
    if accion == "desactivar":
        if fila["id"] == yo["id"] or es_ultimo_admin:
            flash("No puedes desactivar tu propia cuenta ni al último administrador.", "error")
        else:
            bd.activar_usuario(usuario_id, False)
            bd.registrar_evento("usuario_desactivado", fila["usuario"], ip_cliente())
            flash(f"Usuario {fila['usuario']} desactivado.", "ok")
    elif accion == "activar":
        bd.activar_usuario(usuario_id, True)
        bd.registrar_evento("usuario_activado", fila["usuario"], ip_cliente())
        flash(f"Usuario {fila['usuario']} activado.", "ok")
    elif accion == "rol":
        rol = request.form.get("rol", "")
        if rol not in bd.ROLES:
            abort(400)
        if es_ultimo_admin and rol != "admin":
            flash("Debe quedar al menos un administrador activo.", "error")
        else:
            bd.cambiar_rol(usuario_id, rol)
            bd.registrar_evento("usuario_rol", f"{fila['usuario']} -> {rol}", ip_cliente())
            flash(f"Rol de {fila['usuario']} cambiado a {ETIQUETAS_ROL[rol].lower()}.", "ok")
    elif accion == "reiniciar":
        provisional = secrets.token_urlsafe(8)
        bd.cambiar_clave(usuario_id, provisional, debe_cambiar=True)
        bd.registrar_evento("usuario_clave_reiniciada", fila["usuario"], ip_cliente())
        flash(f"Contraseña provisional de {fila['usuario']} (se muestra una sola vez): {provisional}", "clave")
    else:
        abort(400)
    return redirect(url_for("admin_usuarios"))


@app.route("/admin/exportar/<tabla>.csv")
@admin_requerido
def admin_exportar(tabla: str):
    if tabla not in bd.EXPORTABLES:
        abort(404)
    bd.registrar_evento("exportacion", tabla, ip_cliente())
    return Response(bd.exportar_csv(tabla), mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="rutave-{tabla}-{date.today().isoformat()}.csv"'})


# --------------------------------------------------------------------------
# Errores
# --------------------------------------------------------------------------
MENSAJES_ERROR = {
    400: ("Solicitud no válida", "Algo en la solicitud no se pudo procesar."),
    403: ("Sin permiso", "Tu cuenta no tiene acceso a esta sección."),
    404: ("No encontrado", "La página que buscas no existe o fue movida."),
    413: ("Solicitud demasiado grande", "El contenido enviado supera el tamaño permitido."),
    429: ("Demasiadas solicitudes", "Espera un momento antes de volver a intentarlo."),
    500: ("Error del servidor", "Algo falló de nuestro lado. Inténtalo de nuevo en unos minutos."),
}


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def manejar_error(error):
    codigo = getattr(error, "code", 500) or 500
    if codigo == 500:
        log.exception("Error no controlado en %s", request.path)
    titulo, mensaje = MENSAJES_ERROR.get(codigo, MENSAJES_ERROR[500])
    detalle = getattr(error, "description", None) if codigo == 400 else None
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": detalle or mensaje}), codigo
    return render_template("error.html", codigo=codigo, titulo=titulo, mensaje=detalle or mensaje), codigo


# --------------------------------------------------------------------------
# Arranque
# --------------------------------------------------------------------------
def restablecer_clave_admin() -> bool:
    """Recuperación de la clave del administrador sin consola (Render gratis no tiene).
    Con la variable RUTAVE_RESETEAR_CLAVE_ADMIN=<clave nueva> se reemplaza la clave del admin y se le
    pedirá cambiarla al entrar. Quien puede fijar variables de entorno ya controla el servidor.
    Hay que quitar la variable después: mientras exista, cada reinicio vuelve a poner esa clave."""
    nueva = os.environ.get("RUTAVE_RESETEAR_CLAVE_ADMIN", "")
    if not nueva:
        return False
    admin = bd.obtener_usuario_por_nombre(CFG["usuario_admin"])
    if admin is None or len(nueva) < MIN_CLAVE:
        print(f" RUTA VE: no se restableció la clave (el admin no existe o la clave tiene menos de {MIN_CLAVE} caracteres).")
        return False
    bd.cambiar_clave(admin["id"], nueva, debe_cambiar=True)
    bd._ejecutar("UPDATE usuarios SET activo = 1 WHERE id = ?", (admin["id"],))
    bd.registrar_evento("clave_admin_restablecida", "", "")
    print(" RUTA VE: clave del administrador restablecida. Quita RUTAVE_RESETEAR_CLAVE_ADMIN del entorno.")
    return True


def preparar() -> None:
    bd.inicializar()
    # Render gratis no tiene consola: con RUTAVE_DEMO=1 se cargan rutas de ejemplo
    # una sola vez, si la base de datos todavía no tiene ninguna.
    if os.environ.get("RUTAVE_DEMO") == "1" and not bd.listar_rutas():
        import sembrar_demo
        sembrar_demo.sembrar()
    restablecer_clave_admin()
    if CFG.get("_clave_admin_nueva"):
        print("\n" + "=" * 60)
        print(" RUTA VE: primera ejecución")
        print(f" Usuario admin:      {CFG['usuario_admin']}")
        print(f" Contraseña inicial: {CFG['clave_admin']}")
        print(" Se te pedirá cambiarla al entrar. Guárdala ahora: no se vuelve a mostrar")
        print(" (queda en config.json).")
        print("=" * 60 + "\n")


if __name__ == "__main__":
    preparar()
    app.run(host=CFG["host"], port=int(CFG["puerto"]), debug=os.environ.get("RUTAVE_DEBUG") == "1")
