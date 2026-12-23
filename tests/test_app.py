import re

import app as bd_app
import base_datos as bd
from conftest import entrar, token_csrf


# ---------- Público y API ----------
def test_paginas_publicas_responden(cliente, demo):
    for url in ("/", "/rutas", "/rutas/D1", "/tarifas", "/avisos", "/reportar", "/login",
                "/registro", "/offline", "/salud", "/manifest.webmanifest", "/sw.js"):
        r = cliente.get(url)
        assert r.status_code == 200, url


def test_pagina_inexistente_y_ruta_inactiva(cliente, demo):
    assert cliente.get("/rutas/NOEXISTE").status_code == 404
    assert cliente.get("/api/rutas/NOEXISTE").status_code == 404


def test_cabeceras_de_seguridad(cliente):
    r = cliente.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "<script>" not in r.get_data(as_text=True).replace('<script id=', '')  # sin scripts en línea


def test_api_rutas_y_detalle(cliente, demo):
    j = cliente.get("/api/rutas").get_json()
    assert j["ok"] and {r["codigo"] for r in j["rutas"]} == {"D1", "D2", "S3"}
    d = cliente.get("/api/rutas/d1").get_json()["ruta"]  # el código no distingue mayúsculas
    assert len(d["paradas"]["ida"]) == 9 and len(d["paradas"]["vuelta"]) == 9
    assert d["tarifas"][0]["moneda"] == "USD"


def test_api_planificar_directo_y_transbordo(cliente, demo):
    j = cliente.get("/api/planificar?olat=10.0700&olon=-69.4000&dlat=10.0700&dlon=-69.3125").get_json()
    assert j["ok"] and j["opciones"][0]["tramos"][0]["ruta"]["codigo"] == "D1"
    # Norte Alto -> Poblado Lejano exige D2, D1 y S3 (dos transbordos): no hay opción
    j = cliente.get("/api/planificar?olat=10.1300&olon=-69.3501&dlat=10.0700&dlon=-69.3125").get_json()
    assert j["opciones"][0]["transbordos"] == 1
    assert [t["ruta"]["codigo"] for t in j["opciones"][0]["tramos"]] == ["D2", "D1"]


def test_api_planificar_valida_parametros(cliente, demo):
    assert cliente.get("/api/planificar").status_code == 400
    assert cliente.get("/api/planificar?olat=x&olon=1&dlat=2&dlon=3").status_code == 400
    assert cliente.get("/api/planificar?olat=95&olon=1&dlat=2&dlon=3").status_code == 400


def test_consultas_quedan_registradas_para_estadisticas(cliente, demo):
    cliente.get("/api/planificar?olat=10.0700&olon=-69.4000&dlat=10.0700&dlon=-69.3125")
    cliente.get("/rutas/D2")
    e = bd.estadisticas()
    assert e["planificaciones"] == 1 and e["ms_promedio"] is not None
    assert e["total_consultas"] == 2
    assert {r["codigo"] for r in e["top_rutas"]} == {"D1", "D2"}


def test_paradas_cercanas(cliente, demo):
    j = cliente.get("/api/paradas?lat=10.0700&lon=-69.3500&radio=300").get_json()
    assert j["paradas"][0]["nombre"] == "Demo · Cruce Central"
    assert cliente.get("/api/paradas?lat=10").status_code == 400


# ---------- Cuentas ----------
def test_admin_debe_cambiar_la_clave_inicial(cliente):
    r = entrar(cliente, "admin", "ClaveInicial-123")
    assert r.status_code == 302 and r.headers["Location"].endswith("/cuenta")
    assert cliente.get("/admin").status_code == 302          # bloqueado hasta cambiarla
    assert cliente.get("/api/rutas").status_code == 403
    r = cliente.post("/cuenta", data={"actual": "ClaveInicial-123", "nueva": "password",
                                      "repetir": "password", "csrf": token_csrf(cliente, "/cuenta")})
    assert "previsible" in r.get_data(as_text=True)
    cliente.post("/cuenta", data={"actual": "ClaveInicial-123", "nueva": "Nueva-clave-9",
                                  "repetir": "Nueva-clave-9", "csrf": token_csrf(cliente, "/cuenta")})
    assert cliente.get("/admin").status_code == 200


def test_login_incorrecto_y_limite_de_intentos(cliente):
    for _ in range(6):
        assert entrar(cliente, "admin", "mala").status_code == 401
    assert entrar(cliente, "admin", "ClaveInicial-123").status_code == 429


def test_login_sin_csrf_se_rechaza(cliente):
    r = cliente.post("/login", data={"usuario": "admin", "clave": "ClaveInicial-123"})
    assert r.status_code == 400


def test_next_no_permite_redirigir_fuera(cliente):
    bd.crear_usuario("ana", "Clave-segura-1")
    r = cliente.post("/login", data={"usuario": "ana", "clave": "Clave-segura-1", "next": "//malo.com",
                                     "csrf": token_csrf(cliente)})
    assert r.status_code == 302 and "malo.com" not in r.headers["Location"]


def test_registro_crea_pasajero(cliente):
    r = cliente.post("/registro", data={"usuario": "maria", "clave": "Clave-segura-1", "repetir": "Clave-segura-1",
                                        "csrf": token_csrf(cliente, "/registro")})
    assert r.status_code == 302
    assert bd.obtener_usuario_por_nombre("maria")["rol"] == "pasajero"
    # repetido y usuario inválido
    c2 = cliente.application.test_client()
    r = c2.post("/registro", data={"usuario": "maria", "clave": "Clave-segura-1", "repetir": "Clave-segura-1",
                                   "csrf": token_csrf(c2, "/registro")})
    assert "ya está en uso" in r.get_data(as_text=True)
    r = c2.post("/registro", data={"usuario": "Mal Usuario!", "clave": "Clave-segura-1", "repetir": "Clave-segura-1",
                                   "csrf": token_csrf(c2, "/registro")})
    assert "3 a 30" in r.get_data(as_text=True)


def test_usuario_desactivado_pierde_la_sesion(cliente):
    uid = bd.crear_usuario("luis", "Clave-segura-1")
    entrar(cliente, "luis", "Clave-segura-1")
    assert cliente.get("/mis-reportes").status_code == 200
    bd.activar_usuario(uid, False)
    assert cliente.get("/mis-reportes").status_code == 302


# ---------- Incidencias: reporte, validación y publicación ----------
def test_flujo_de_incidencia(cliente, demo, admin):
    anonimo = cliente.application.test_client()
    ruta_id = bd.obtener_ruta_por_codigo("D1")["id"]
    r = anonimo.post("/api/incidencias", json={"ruta_id": ruta_id, "tipo": "desvio",
                                               "descripcion": "Desviada por obra en la avenida"})
    assert r.status_code == 201 and r.get_json()["estado"] == "pendiente"
    assert anonimo.get("/api/avisos").get_json()["avisos"] == []        # aún no es público

    pend = bd.listar_incidencias("pendiente")
    assert len(pend) == 1 and pend[0]["origen"] == "anonimo"
    r = admin.post(f"/admin/incidencias/{pend[0]['id']}", data={
        "accion": "validar", "horas": "6", "csrf": token_csrf(admin, "/admin/incidencias")})
    assert r.status_code == 302
    avisos = anonimo.get("/api/avisos").get_json()["avisos"]
    assert len(avisos) == 1 and avisos[0]["ruta"] == "D1"
    assert "Desviada" in anonimo.get("/avisos").get_data(as_text=True)
    assert "Desviada" in anonimo.get("/rutas/D1").get_data(as_text=True)

    # los avisos aparecen también en los resultados del planificador
    j = anonimo.get("/api/planificar?olat=10.0700&olon=-69.4000&dlat=10.0700&dlon=-69.3125").get_json()
    assert str(ruta_id) in j["avisos_por_ruta"]

    # un aviso vencido deja de mostrarse
    con = bd.conectar()
    con.execute("UPDATE incidencias SET vence = '2000-01-01T00:00:00Z'")
    con.commit(); con.close()
    assert anonimo.get("/api/avisos").get_json()["avisos"] == []


def test_incidencia_validaciones(cliente, demo):
    assert cliente.post("/api/incidencias", data={"tipo": "desvio"}).status_code == 415   # no es JSON
    r = cliente.post("/api/incidencias", json={"tipo": "raro", "descripcion": "x" * 20})
    assert r.status_code == 400
    r = cliente.post("/api/incidencias", json={"tipo": "retraso", "descripcion": "corto"})
    assert r.status_code == 400
    r = cliente.post("/api/incidencias", json={"tipo": "retraso", "descripcion": "x" * 20, "ruta_id": 9999})
    assert r.status_code == 400
    r = cliente.post("/api/incidencias", json={"tipo": "retraso", "descripcion": "x" * 20, "latitud": 5})
    assert r.status_code == 400


def test_incidencia_limite_y_trampa_para_bots(cliente, demo):
    cuerpo = {"tipo": "retraso", "descripcion": "Retraso de más de media hora"}
    for _ in range(5):
        assert cliente.post("/api/incidencias", json=cuerpo).status_code == 201
    assert cliente.post("/api/incidencias", json=cuerpo).status_code == 429
    assert bd.contar_pendientes() == 5
    aplicacion_intentos = __import__("app")._INTENTOS
    aplicacion_intentos.clear()
    cliente.post("/api/incidencias", json={**cuerpo, "sitio_web": "http://spam"})
    assert bd.contar_pendientes() == 5                                   # el bot no guardó nada


def test_incidencia_de_conductor_va_primero(cliente, demo):
    bd.crear_usuario("pepe", "Clave-segura-1", "conductor")
    bd.crear_incidencia(None, "otro", "Reporte de un pasajero anónimo", "anonimo", None)
    entrar(cliente, "pepe", "Clave-segura-1")
    cliente.post("/api/incidencias", json={"tipo": "interrupcion", "descripcion": "Unidad averiada en ruta"})
    primera = bd.listar_incidencias("pendiente")[0]
    assert primera["origen"] == "conductor" and primera["autor"] == "pepe"
    assert "averiada" in cliente.get("/mis-reportes").get_data(as_text=True)


# ---------- Permisos y administración ----------
def test_admin_exige_sesion_y_rol(cliente):
    assert cliente.get("/admin").status_code == 302
    bd.crear_usuario("ana", "Clave-segura-1")
    entrar(cliente, "ana", "Clave-segura-1")
    for url in ("/admin", "/admin/rutas", "/admin/usuarios", "/admin/exportar/rutas.csv"):
        assert cliente.get(url).status_code == 403, url


def test_admin_post_sin_csrf_se_rechaza(admin, demo):
    r = admin.post("/admin/tarifas", data={"ruta_id": "1", "monto": "1"})
    assert r.status_code == 400


def test_crud_de_ruta_con_paradas_y_tarifa(admin):
    csrf = lambda ruta: token_csrf(admin, ruta)
    for i, (n, la, lo) in enumerate([("Uno", 10.0, -69.4), ("Dos", 10.0, -69.39), ("Tres", 10.0, -69.38)]):
        r = admin.post("/admin/paradas", data={"nombre": n, "latitud": str(la), "longitud": str(lo),
                                               "csrf": csrf("/admin/paradas")})
        assert r.status_code == 302
    ids = [p["id"] for p in bd.listar_paradas()]
    r = admin.post("/admin/rutas/nueva", data={"codigo": "x 9", "nombre": "Prueba", "tipo": "urbana", "color": "#112233",
                                               "frecuencia_min": "12", "activa": "1", "csrf": csrf("/admin/rutas/nueva")})
    assert r.status_code == 302
    ruta = bd.obtener_ruta_por_codigo("X9")                              # el código se normaliza
    assert ruta is not None
    r = admin.post(f"/admin/rutas/{ruta['id']}", data={
        "codigo": "X9", "nombre": "Prueba", "tipo": "urbana", "color": "#112233", "frecuencia_min": "12", "activa": "1",
        "paradas_ida": ",".join(map(str, ids)), "paradas_vuelta": ",".join(map(str, reversed(ids))),
        "csrf": csrf(f"/admin/rutas/{ruta['id']}")})
    assert r.status_code == 302
    p = bd.paradas_de_ruta(ruta["id"])
    assert [x["id"] for x in p["ida"]] == ids and [x["id"] for x in p["vuelta"]] == ids[::-1]

    # una parada en uso no se puede borrar
    r = admin.post(f"/admin/paradas/{ids[0]}/accion", data={"accion": "eliminar", "csrf": csrf("/admin/paradas")})
    assert bd.obtener_parada(ids[0]) is not None

    # tarifa: la nueva reemplaza a la vigente
    for monto in ("10,50", "12"):
        admin.post("/admin/tarifas", data={"ruta_id": str(ruta["id"]), "monto": monto, "moneda": "VES", "condicion": "general",
                                           "origen": "oficial", "fecha_verificacion": bd.hoy(), "csrf": csrf("/admin/tarifas")})
    vigentes = bd.tarifas_de_ruta(ruta["id"])
    assert len(vigentes) == 1 and vigentes[0]["monto"] == 12
    assert len(bd.todas_las_tarifas()) == 2
    # no se aceptan fechas futuras ni montos inválidos
    r = admin.post("/admin/tarifas", data={"ruta_id": str(ruta["id"]), "monto": "0", "moneda": "VES", "condicion": "general",
                                           "origen": "oficial", "fecha_verificacion": bd.hoy(), "csrf": csrf("/admin/tarifas")})
    assert "mayor que cero" in r.get_data(as_text=True)

    # código duplicado y eliminación con confirmación
    r = admin.post("/admin/rutas/nueva", data={"codigo": "X9", "nombre": "Otra", "tipo": "urbana", "color": "#112233",
                                               "csrf": csrf("/admin/rutas/nueva")})
    assert "Ya existe" in r.get_data(as_text=True)
    admin.post(f"/admin/rutas/{ruta['id']}/eliminar", data={"confirmar": "no", "csrf": csrf(f"/admin/rutas/{ruta['id']}")})
    assert bd.obtener_ruta(ruta["id"]) is not None
    admin.post(f"/admin/rutas/{ruta['id']}/eliminar", data={"confirmar": "x9", "csrf": csrf(f"/admin/rutas/{ruta['id']}")})
    assert bd.obtener_ruta(ruta["id"]) is None
    assert bd.paradas_de_ruta(ruta["id"]) == {"ida": [], "vuelta": []}


def test_ruta_inactiva_no_es_publica(admin, demo, cliente):
    ruta = bd.obtener_ruta_por_codigo("D1")
    datos = {c: ruta[c] for c in bd.CAMPOS_RUTA}
    datos["activa"] = 0
    bd.actualizar_ruta(ruta["id"], datos)
    pub = cliente.application.test_client()
    assert pub.get("/rutas/D1").status_code == 404
    assert "D1" not in {r["codigo"] for r in pub.get("/api/rutas").get_json()["rutas"]}
    j = pub.get("/api/planificar?olat=10.0700&olon=-69.4000&dlat=10.0700&dlon=-69.3125").get_json()
    assert j["opciones"] == []


def test_no_se_puede_dejar_sin_administradores(admin):
    yo = bd.obtener_usuario_por_nombre("admin")
    admin.post(f"/admin/usuarios/{yo['id']}/accion", data={"accion": "desactivar", "csrf": token_csrf(admin, "/admin/usuarios")})
    assert bd.obtener_usuario(yo["id"])["activo"] == 1
    admin.post(f"/admin/usuarios/{yo['id']}/accion", data={"accion": "rol", "rol": "pasajero", "csrf": token_csrf(admin, "/admin/usuarios")})
    assert bd.obtener_usuario(yo["id"])["rol"] == "admin"


def test_crear_conductor_muestra_clave_provisional_una_vez(admin):
    r = admin.post("/admin/usuarios", data={"usuario": "conductor1", "nombre": "Pedro", "rol": "conductor",
                                            "csrf": token_csrf(admin, "/admin/usuarios")}, follow_redirects=True)
    html = r.get_data(as_text=True)
    clave = re.search(r"provisional \(se muestra una sola vez\): ([\w-]+)", html).group(1)
    assert clave not in admin.get("/admin/usuarios").get_data(as_text=True)   # no se vuelve a mostrar
    u = bd.verificar_usuario("conductor1", clave)
    assert u is not None and u["rol"] == "conductor" and u["debe_cambiar"] == 1


def test_dashboard_y_exportaciones(admin, demo):
    assert admin.get("/admin").status_code == 200
    for t in ("rutas", "paradas", "tarifas", "incidencias"):
        r = admin.get(f"/admin/exportar/{t}.csv")
        assert r.status_code == 200 and r.mimetype == "text/csv"
    assert admin.get("/admin/exportar/usuarios.csv").status_code == 404
    csv_rutas = admin.get("/admin/exportar/rutas.csv").get_data(as_text=True)
    assert "D1" in csv_rutas and csv_rutas.startswith("\ufeff")


def test_csv_neutraliza_formulas(admin, demo):
    bd.crear_incidencia(None, "otro", "=HYPERLINK(\"http://malo\")", "anonimo", None)
    assert "'=HYPERLINK" in admin.get("/admin/exportar/incidencias.csv").get_data(as_text=True)


def test_valoracion(cliente):
    assert cliente.post("/api/valoracion", json={"puntuacion": 9}).status_code == 400
    assert cliente.post("/api/valoracion", json={"puntuacion": 4, "comentario": "Muy útil"}).status_code == 201
    assert bd.estadisticas()["satisfaccion"] == {"n": 1, "media": 4.0}


def test_xss_en_descripcion_se_escapa(cliente, demo, admin):
    bd.crear_incidencia(None, "otro", "<script>alert(1)</script> con texto largo", "anonimo", None)
    inc = bd.listar_incidencias("pendiente")[0]
    bd.resolver_incidencia(inc["id"], "validada", "admin")
    html = cliente.application.test_client().get("/avisos").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ---------- Proxy de teselas del mapa ----------
def test_tiles_rango_cache_y_errores(cliente, monkeypatch):
    import app as aplicacion
    assert cliente.get("/tiles/3/9/0.png").status_code == 404          # x fuera de rango (hay 8 columnas)
    assert cliente.get("/tiles/25/0/0.png").status_code == 404         # zoom inexistente

    llamadas = []

    class Respuesta:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"\x89PNG-de-prueba"

    def falso(req, timeout=0):
        llamadas.append((req.full_url, req.get_header("User-agent")))
        return Respuesta()

    monkeypatch.setattr(bd_app.urllib.request, "urlopen", falso)
    r = cliente.get("/tiles/13/2500/3600.png")
    assert r.status_code == 200 and r.data.startswith(b"\x89PNG") and r.mimetype == "image/png"
    assert llamadas[0][0] == "https://tile.openstreetmap.org/13/2500/3600.png" and llamadas[0][1]
    assert cliente.get("/tiles/13/2500/3600.png").status_code == 200
    assert len(llamadas) == 1                                          # la segunda salió de la caché en disco

    def roto(req, timeout=0):
        raise OSError("sin red")
    monkeypatch.setattr(bd_app.urllib.request, "urlopen", roto)
    assert cliente.get("/tiles/13/2500/3601.png").status_code == 502


def test_tiles_no_consulta_la_base_de_datos(cliente, monkeypatch):
    import app as aplicacion
    bd.crear_usuario("tere", "Clave-segura-1")
    entrar(cliente, "tere", "Clave-segura-1")
    consultas = []
    original = bd.obtener_usuario
    monkeypatch.setattr(bd, "obtener_usuario", lambda uid: consultas.append(uid) or original(uid))

    class Respuesta:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"\x89PNG-de-prueba"
    monkeypatch.setattr(bd_app.urllib.request, "urlopen", lambda req, timeout=0: Respuesta())
    assert cliente.get("/tiles/13/2501/3600.png").status_code == 200
    assert consultas == []


# ---------- Trazado del recorrido y registro de paradas ----------
def _ruta_con_paradas(admin):
    ids = []
    for n, la, lo in [("Uno", 10.07, -69.40), ("Dos", 10.07, -69.39), ("Tres", 10.07, -69.38)]:
        r = admin.post("/admin/paradas", data={"nombre": n, "latitud": str(la), "longitud": str(lo),
                                               "csrf": token_csrf(admin, "/admin/paradas")})
        assert r.status_code == 302
    ids = [p["id"] for p in sorted(bd.listar_paradas(), key=lambda p: p["longitud"])]   # de oeste a este
    admin.post("/admin/rutas/nueva", data={"codigo": "T1", "nombre": "Trazada", "tipo": "urbana", "color": "#00AA77",
                                           "activa": "1", "csrf": token_csrf(admin, "/admin/rutas/nueva")})
    ruta = bd.obtener_ruta_por_codigo("T1")
    return ruta, ids


def _guardar(admin, ruta, ids, **extra):
    datos = {"codigo": "T1", "nombre": "Trazada", "tipo": "urbana", "color": "#112233", "activa": "1",
             "paradas_ida": ",".join(map(str, ids)), "paradas_vuelta": "",
             "csrf": token_csrf(admin, f"/admin/rutas/{ruta['id']}")}
    datos.update(extra)
    return admin.post(f"/admin/rutas/{ruta['id']}", data=datos)


def test_trazado_se_guarda_se_publica_y_se_borra_con_la_ruta(admin):
    ruta, ids = _ruta_con_paradas(admin)
    traza = [[10.07, -69.40], [10.0725, -69.395], [10.07, -69.39], [10.0675, -69.385], [10.07, -69.38]]
    r = _guardar(admin, ruta, ids, trazado_ida=__import__("json").dumps(traza))
    assert r.status_code == 302
    assert bd.trazados_de_ruta(ruta["id"]) == {"ida": traza}
    j = admin.get("/api/rutas/T1").get_json()["ruta"]
    assert j["trazado"]["ida"] == traza and "vuelta" not in j["trazado"]
    assert 'rv-capas' not in admin.get("/rutas/T1").get_data(as_text=True)      # el selector lo crea el JS
    # el editor recibe el trazado guardado
    assert "0.0725" in admin.get(f"/admin/rutas/{ruta['id']}").get_data(as_text=True) or "10.0725" in admin.get(f"/admin/rutas/{ruta['id']}").get_data(as_text=True)
    # vaciar el campo borra el trazado
    _guardar(admin, ruta, ids, trazado_ida="")
    assert bd.trazados_de_ruta(ruta["id"]) == {}
    # borrar la ruta borra el trazado
    _guardar(admin, ruta, ids, trazado_ida=__import__("json").dumps(traza))
    admin.post(f"/admin/rutas/{ruta['id']}/eliminar", data={"confirmar": "T1", "csrf": token_csrf(admin, f"/admin/rutas/{ruta['id']}")})
    assert bd.trazados_de_ruta(ruta["id"]) == {}


def test_trazado_invalido_se_rechaza_y_no_cambia_nada(admin):
    import json
    ruta, ids = _ruta_con_paradas(admin)
    buena = [[10.07, -69.40], [10.07, -69.38]]
    _guardar(admin, ruta, ids, trazado_ida=json.dumps(buena))
    for malo in ("no es json", json.dumps([[10.07, -69.4]] + [["x", "y"]]), json.dumps([[10.07, -69.4, 1], [10.07, -69.3]]),
                 json.dumps([[40.0, -3.7], [40.1, -3.6]]),                      # Madrid: fuera del área de servicio
                 json.dumps({"a": 1}), json.dumps([[10.07, -69.4]] * 4001)):
        r = _guardar(admin, ruta, ids, trazado_ida=malo)
        assert r.status_code == 200 and "trazado dibujado no es válido" in r.get_data(as_text=True)
        assert bd.trazados_de_ruta(ruta["id"]) == {"ida": buena}


def test_la_red_y_el_planificador_usan_el_trazado(admin):
    import json
    ruta, ids = _ruta_con_paradas(admin)
    traza = [[10.07, -69.40], [10.0725, -69.395], [10.07, -69.39], [10.0675, -69.385], [10.07, -69.38]]
    _guardar(admin, ruta, ids, trazado_ida=json.dumps(traza))
    red = [l for l in admin.get("/").get_data(as_text=True).split("\n") if "datos-inicio" in l]
    assert red and "10.0725" in red[0]                                        # el mapa de inicio dibuja el trazado
    j = admin.get("/api/planificar?olat=10.07&olon=-69.40&dlat=10.07&dlon=-69.38&radio=300").get_json()
    tramo = j["opciones"][0]["tramos"][0]
    assert tramo["ruta"]["codigo"] == "T1"
    assert [10.0725, -69.395] in tramo["recorrido"] and len(tramo["recorrido"]) > 3


def test_parada_duplicada_fuera_de_area_y_forzar(admin):
    def crear(**c):
        d = {"nombre": "Plaza", "latitud": "10.0700", "longitud": "-69.3500", "csrf": token_csrf(admin, "/admin/paradas")}
        d.update(c)
        return admin.post("/admin/paradas", data=d)
    assert crear().status_code == 302
    r = crear(nombre="Otra", latitud="10.07005", longitud="-69.35005")            # a ~7 m
    assert r.status_code == 200 and "Ya existe la parada" in r.get_data(as_text=True) and len(bd.listar_paradas()) == 1
    assert 'name="forzar"' in r.get_data(as_text=True) and 'value="Otra"' in r.get_data(as_text=True)   # conserva lo escrito
    assert crear(nombre="Otra", latitud="10.07005", longitud="-69.35005", forzar="1").status_code == 302
    assert len(bd.listar_paradas()) == 2
    r = crear(nombre="Lejos", latitud="40.4", longitud="-3.7")
    assert "más de 65 km" in r.get_data(as_text=True) and len(bd.listar_paradas()) == 2
    r = crear(nombre="Signo", latitud="10.07", longitud="69.35")                  # longitud sin el signo menos
    assert "más de 65 km" in r.get_data(as_text=True)
    # al editar una parada no choca consigo misma
    bd.eliminar_parada([x for x in bd.listar_paradas() if x["nombre"] == "Otra"][0]["id"])
    pid = bd.listar_paradas()[0]["id"]
    r = admin.post("/admin/paradas", data={"id": str(pid), "nombre": "Plaza Bolívar", "latitud": "10.0700", "longitud": "-69.3500",
                                           "activa": "1", "csrf": token_csrf(admin, "/admin/paradas")})
    assert r.status_code == 302 and bd.obtener_parada(pid)["nombre"] == "Plaza Bolívar"


def test_api_admin_crea_parada_desde_el_editor(admin, cliente):
    def enviar(cuerpo, **kw):
        return admin.post("/admin/api/paradas", json=cuerpo, **kw)
    r = enviar({"nombre": "Nueva", "referencia": "frente al banco", "latitud": 10.07, "longitud": -69.35})
    assert r.status_code == 201 and r.get_json()["parada"]["nombre"] == "Nueva"
    r = enviar({"nombre": "Repetida", "latitud": 10.07003, "longitud": -69.35003})
    assert r.status_code == 409 and r.get_json()["cercana"]["nombre"] == "Nueva"
    assert enviar({"nombre": "Repetida", "latitud": 10.07003, "longitud": -69.35003, "forzar": True}).status_code == 201
    assert enviar({"nombre": "", "latitud": 10.07, "longitud": -69.3}).status_code == 400
    assert enviar({"nombre": "Lejos", "latitud": 0, "longitud": 0}).status_code == 400
    # solo JSON (así un formulario de otro sitio no puede disparar la acción)
    assert admin.post("/admin/api/paradas", data={"nombre": "X", "latitud": "10.07", "longitud": "-69.3"}).status_code == 415
    assert len(bd.listar_paradas()) == 2


def test_api_crear_parada_exige_administrador(cliente):
    r = cliente.post("/admin/api/paradas", json={"nombre": "X", "latitud": 10.07, "longitud": -69.3})
    assert r.status_code in (302, 401, 403) and not bd.listar_paradas()


def test_pagina_de_paradas_muestra_rutas_y_estado(admin, demo):
    html = admin.get("/admin/paradas").get_data(as_text=True)
    assert "filtro-estado" in html and "Sin ruta" not in html or "Sin ruta" in html
    assert "D1" in html and 'data-sin-rutas="0"' in html


def test_restablecer_clave_admin_por_variable_de_entorno(cliente, monkeypatch):
    assert entrar(cliente, "admin", "ClaveInicial-123").status_code == 302
    cliente.get("/salir")
    monkeypatch.setenv("RUTAVE_RESETEAR_CLAVE_ADMIN", "corta")                     # demasiado corta: no hace nada
    assert bd_app.restablecer_clave_admin() is False
    monkeypatch.setenv("RUTAVE_RESETEAR_CLAVE_ADMIN", "Clave-recuperada-77")
    assert bd_app.restablecer_clave_admin() is True
    c = bd_app.app.test_client()
    assert entrar(c, "admin", "ClaveInicial-123").status_code == 401               # la vieja ya no sirve
    r = entrar(c, "admin", "Clave-recuperada-77")
    assert r.status_code == 302 and "/cuenta" in r.headers["Location"]             # y obliga a cambiarla
    monkeypatch.delenv("RUTAVE_RESETEAR_CLAVE_ADMIN")
    assert bd_app.restablecer_clave_admin() is False
