# -*- coding: utf-8 -*-
"""Base de datos de RUTA VE (SQLite o PostgreSQL).

Las consultas se escriben una sola vez con marcadores ``?``. Si existe la
variable DATABASE_URL se usa PostgreSQL (``_ConexionPG`` adapta la sintaxis);
si no, un archivo SQLite que no requiere instalar nada.

Tablas:
  usuarios       cuentas con rol (pasajero, conductor, admin)
  rutas          líneas de transporte (código, color, frecuencia, horario)
  paradas        puntos georreferenciados
  ruta_paradas   paradas de cada ruta, en orden y por sentido (ida / vuelta)
  tarifas        monto con fecha de verificación y origen (oficial / reportada)
  incidencias    reportes de desvíos, retrasos e interrupciones (con validación)
  consultas      registro anónimo de búsquedas (alimenta las estadísticas)
  valoraciones   encuesta de satisfacción de 1 a 5
  eventos        auditoría de accesos y cambios del panel
"""
from __future__ import annotations

import json
import csv
import io
import logging
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from configuracion import CFG, DATABASE_URL, ES_POSTGRES, PG_ESQUEMA, RUTA_DB

log = logging.getLogger("rutave")

ROLES = ("pasajero", "conductor", "admin")
TIPOS_RUTA = ("urbana", "suburbana")
SENTIDOS = ("ida", "vuelta")
TIPOS_INCIDENCIA = ("desvio", "retraso", "interrupcion", "otro")
ESTADOS_INCIDENCIA = ("pendiente", "validada", "rechazada", "resuelta")
MONEDAS = ("VES", "USD")
ORIGENES_TARIFA = ("oficial", "reportada")

# {TS} = columna de fecha ISO-8601 de ancho fijo. En PostgreSQL se declara con
# COLLATE "C" para que ordene y compare byte a byte, igual que SQLite.
ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario      TEXT NOT NULL UNIQUE,
    nombre       TEXT DEFAULT '',
    clave_hash   TEXT NOT NULL,
    rol          TEXT NOT NULL DEFAULT 'pasajero',
    activo       INTEGER NOT NULL DEFAULT 1,
    debe_cambiar INTEGER NOT NULL DEFAULT 0,
    creado       {TS}
);

CREATE TABLE IF NOT EXISTS rutas (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo         TEXT NOT NULL UNIQUE,
    nombre         TEXT NOT NULL,
    descripcion    TEXT DEFAULT '',
    tipo           TEXT NOT NULL DEFAULT 'urbana',
    color          TEXT NOT NULL DEFAULT '#0B5FFF',
    frecuencia_min INTEGER,
    horario_inicio TEXT DEFAULT '',
    horario_fin    TEXT DEFAULT '',
    activa         INTEGER NOT NULL DEFAULT 1,
    verificada     INTEGER NOT NULL DEFAULT 0,
    verificada_en  {TS},
    creada         {TS},
    actualizada    {TS}
);

CREATE TABLE IF NOT EXISTS paradas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre        TEXT NOT NULL,
    referencia    TEXT DEFAULT '',
    latitud       REAL NOT NULL,
    longitud      REAL NOT NULL,
    activa        INTEGER NOT NULL DEFAULT 1,
    verificada    INTEGER NOT NULL DEFAULT 0,
    verificada_en {TS},
    creada        {TS}
);

CREATE TABLE IF NOT EXISTS ruta_paradas (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ruta_id   INTEGER NOT NULL REFERENCES rutas(id) ON DELETE CASCADE,
    parada_id INTEGER NOT NULL REFERENCES paradas(id) ON DELETE RESTRICT,
    sentido   TEXT NOT NULL DEFAULT 'ida',
    orden     INTEGER NOT NULL,
    UNIQUE (ruta_id, sentido, orden)
);

CREATE TABLE IF NOT EXISTS ruta_trazados (
    ruta_id     INTEGER NOT NULL REFERENCES rutas(id) ON DELETE CASCADE,
    sentido     TEXT NOT NULL,
    puntos      TEXT NOT NULL,
    actualizado {TS},
    PRIMARY KEY (ruta_id, sentido)
);

CREATE TABLE IF NOT EXISTS tarifas (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ruta_id            INTEGER NOT NULL REFERENCES rutas(id) ON DELETE CASCADE,
    monto              REAL NOT NULL,
    moneda             TEXT NOT NULL DEFAULT 'VES',
    condicion          TEXT NOT NULL DEFAULT 'general',
    origen             TEXT NOT NULL DEFAULT 'oficial',
    fuente             TEXT DEFAULT '',
    fecha_verificacion TEXT NOT NULL,
    vigente            INTEGER NOT NULL DEFAULT 1,
    creada             {TS}
);

CREATE TABLE IF NOT EXISTS incidencias (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ruta_id     INTEGER REFERENCES rutas(id) ON DELETE SET NULL,
    tipo        TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pendiente',
    origen      TEXT NOT NULL DEFAULT 'anonimo',
    usuario_id  INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    latitud     REAL,
    longitud    REAL,
    creada      {TS} NOT NULL,
    revisada_por TEXT DEFAULT '',
    revisada_en {TS},
    vence       {TS},
    nota_admin  TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS consultas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo       TEXT NOT NULL,
    ruta_id    INTEGER,
    resultados INTEGER,
    ms         INTEGER,
    fecha      {TS} NOT NULL
);

CREATE TABLE IF NOT EXISTS valoraciones (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    puntuacion INTEGER NOT NULL,
    comentario TEXT DEFAULT '',
    fecha      {TS} NOT NULL
);

CREATE TABLE IF NOT EXISTS eventos (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo    TEXT NOT NULL,
    detalle TEXT DEFAULT '',
    ip      TEXT DEFAULT '',
    fecha   {TS} NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ruta_paradas_ruta  ON ruta_paradas(ruta_id, sentido, orden);
CREATE INDEX IF NOT EXISTS idx_ruta_paradas_par   ON ruta_paradas(parada_id);
CREATE INDEX IF NOT EXISTS idx_tarifas_ruta       ON tarifas(ruta_id, vigente);
CREATE INDEX IF NOT EXISTS idx_incidencias_estado ON incidencias(estado, creada);
CREATE INDEX IF NOT EXISTS idx_consultas_fecha    ON consultas(fecha, tipo);
CREATE INDEX IF NOT EXISTS idx_eventos_fecha      ON eventos(fecha)
"""


def _esquema(postgres: bool) -> str:
    texto = ESQUEMA.replace("{TS}", 'TEXT COLLATE "C"' if postgres else "TEXT")
    if postgres:
        texto = texto.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        texto = re.sub(r"\bREAL\b", "DOUBLE PRECISION", texto)
    return texto


# --------------------------------------------------------------------------
# Adaptador PostgreSQL con la parte de la API de sqlite3 que usa este módulo
# --------------------------------------------------------------------------
class Fila(tuple):
    """Fila de Postgres que se usa como ``sqlite3.Row``: por posición o nombre."""

    def __new__(cls, valores, nombres):
        objeto = super().__new__(cls, valores)
        objeto._nombres = list(nombres)
        return objeto

    def __getitem__(self, clave):
        if isinstance(clave, str):
            try:
                return tuple.__getitem__(self, self._nombres.index(clave))
            except ValueError:
                raise KeyError(clave) from None
        return tuple.__getitem__(self, clave)

    def keys(self):
        return list(self._nombres)


def _fabrica_filas(cursor):
    nombres = [columna.name for columna in (cursor.description or [])]
    return lambda valores: Fila(valores, nombres)


def _traducir(sql: str) -> str:
    return sql.replace("%", "%%").replace("?", "%s")


class _ConexionPG:
    def __init__(self, conexion):
        self._con = conexion

    def execute(self, sql: str, params=()):
        return self._con.execute(_traducir(sql), tuple(params))

    def executescript(self, script: str) -> None:
        for sentencia in script.split(";"):
            if sentencia.strip():
                self._con.execute(sentencia)

    def commit(self) -> None:
        self._con.commit()

    def rollback(self) -> None:
        self._con.rollback()

    def close(self) -> None:
        self._con.close()


_ESTADO = {"listo": False, "en_curso": False}


def _abrir_pg(crear_esquema: bool = False) -> _ConexionPG:
    import os

    import psycopg  # solo se necesita en modo PostgreSQL

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", PG_ESQUEMA):
        raise RuntimeError("RUTAVE_PG_SCHEMA solo admite letras, números y guion bajo.")
    con = psycopg.connect(
        DATABASE_URL,
        row_factory=_fabrica_filas,
        connect_timeout=10,
        sslmode=os.environ.get("RUTAVE_PG_SSLMODE", "require"),
        prepare_threshold=None,  # compatible con poolers (Supabase, PgBouncer)
    )
    if crear_esquema:
        con.execute('CREATE SCHEMA IF NOT EXISTS "%s"' % PG_ESQUEMA)
    con.execute('SET search_path TO "%s"' % PG_ESQUEMA)
    con.commit()
    return _ConexionPG(con)


# --------------------------------------------------------------------------
# Utilidades de fecha
# --------------------------------------------------------------------------
def ahora() -> datetime:
    return datetime.now(timezone.utc)


def iso(momento: datetime | None = None) -> str:
    return (momento or ahora()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def desde_iso(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def hoy() -> str:
    return date.today().isoformat()


# --------------------------------------------------------------------------
# Conexión e instalación
# --------------------------------------------------------------------------
def conectar():
    if ES_POSTGRES:
        if not _ESTADO["listo"] and not _ESTADO["en_curso"]:
            inicializar()
        return _abrir_pg()
    import os

    carpeta = os.path.dirname(RUTA_DB)
    if carpeta:
        os.makedirs(carpeta, exist_ok=True)
    con = sqlite3.connect(RUTA_DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def inicializar() -> None:
    _ESTADO["en_curso"] = True
    try:
        con = _abrir_pg(crear_esquema=True) if ES_POSTGRES else conectar()
        try:
            con.executescript(_esquema(ES_POSTGRES))
            _asegurar_admin(con)
            con.commit()
        finally:
            con.close()
        _ESTADO["listo"] = True
    finally:
        _ESTADO["en_curso"] = False


def _asegurar_admin(con) -> None:
    hay_admin = con.execute("SELECT COUNT(*) FROM usuarios WHERE rol = 'admin'").fetchone()[0]
    if not hay_admin:
        con.execute(
            "INSERT INTO usuarios (usuario, nombre, clave_hash, rol, activo, debe_cambiar, creado) "
            "VALUES (?, ?, ?, 'admin', 1, 1, ?)",
            (CFG["usuario_admin"], "Administrador", generate_password_hash(CFG["clave_admin"]), iso()),
        )


def _insertar(con, sql: str, params) -> int:
    """INSERT con ``RETURNING id`` (SQLite >= 3.35 y PostgreSQL)."""
    return int(con.execute(sql + " RETURNING id", params).fetchone()["id"])


def _uno(sql: str, params=()):
    con = conectar()
    try:
        return con.execute(sql, params).fetchone()
    finally:
        con.close()


def _todos(sql: str, params=()):
    con = conectar()
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _ejecutar(sql: str, params=()) -> int:
    con = conectar()
    try:
        cur = con.execute(sql, params)
        con.commit()
        return max(0, cur.rowcount)
    finally:
        con.close()


# --------------------------------------------------------------------------
# Usuarios
# --------------------------------------------------------------------------
def crear_usuario(usuario: str, clave: str, rol: str = "pasajero", nombre: str = "",
                  debe_cambiar: bool = False) -> int:
    if rol not in ROLES:
        raise ValueError("rol inválido")
    con = conectar()
    try:
        nuevo = _insertar(
            con,
            "INSERT INTO usuarios (usuario, nombre, clave_hash, rol, activo, debe_cambiar, creado) "
            "VALUES (?, ?, ?, ?, 1, ?, ?)",
            (usuario, nombre, generate_password_hash(clave), rol, 1 if debe_cambiar else 0, iso()),
        )
        con.commit()
        return nuevo
    finally:
        con.close()


def obtener_usuario(usuario_id: int):
    return _uno("SELECT * FROM usuarios WHERE id = ?", (usuario_id,))


def obtener_usuario_por_nombre(usuario: str):
    return _uno("SELECT * FROM usuarios WHERE usuario = ?", (usuario,))


def verificar_usuario(usuario: str, clave: str):
    """Devuelve la fila del usuario si las credenciales son correctas y está activo."""
    fila = obtener_usuario_por_nombre(usuario)
    if fila is not None and fila["activo"] and check_password_hash(fila["clave_hash"], clave):
        return fila
    return None


def listar_usuarios():
    return _todos("SELECT * FROM usuarios ORDER BY rol, usuario")


def cambiar_clave(usuario_id: int, nueva: str, debe_cambiar: bool = False) -> None:
    _ejecutar("UPDATE usuarios SET clave_hash = ?, debe_cambiar = ? WHERE id = ?",
              (generate_password_hash(nueva), 1 if debe_cambiar else 0, usuario_id))


def activar_usuario(usuario_id: int, activo: bool) -> None:
    _ejecutar("UPDATE usuarios SET activo = ? WHERE id = ?", (1 if activo else 0, usuario_id))


def cambiar_rol(usuario_id: int, rol: str) -> None:
    if rol not in ROLES:
        raise ValueError("rol inválido")
    _ejecutar("UPDATE usuarios SET rol = ? WHERE id = ?", (rol, usuario_id))


def contar_admins_activos() -> int:
    return _uno("SELECT COUNT(*) FROM usuarios WHERE rol = 'admin' AND activo = 1")[0]


# --------------------------------------------------------------------------
# Rutas
# --------------------------------------------------------------------------
CAMPOS_RUTA = ("codigo", "nombre", "descripcion", "tipo", "color", "frecuencia_min",
               "horario_inicio", "horario_fin", "activa")


def listar_rutas(solo_activas: bool = True):
    sql = "SELECT * FROM rutas"
    if solo_activas:
        sql += " WHERE activa = 1"
    return _todos(sql + " ORDER BY codigo")


def obtener_ruta(ruta_id: int):
    return _uno("SELECT * FROM rutas WHERE id = ?", (ruta_id,))


def obtener_ruta_por_codigo(codigo: str):
    return _uno("SELECT * FROM rutas WHERE codigo = ?", (codigo,))


def crear_ruta(datos: dict) -> int:
    momento = iso()
    con = conectar()
    try:
        nueva = _insertar(
            con,
            "INSERT INTO rutas (codigo, nombre, descripcion, tipo, color, frecuencia_min, "
            "horario_inicio, horario_fin, activa, creada, actualizada) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [datos[c] for c in CAMPOS_RUTA] + [momento, momento],
        )
        con.commit()
        return nueva
    finally:
        con.close()


def actualizar_ruta(ruta_id: int, datos: dict) -> None:
    asignaciones = ", ".join(f"{c} = ?" for c in CAMPOS_RUTA)
    _ejecutar(f"UPDATE rutas SET {asignaciones}, actualizada = ? WHERE id = ?",
              [datos[c] for c in CAMPOS_RUTA] + [iso(), ruta_id])


def eliminar_ruta(ruta_id: int) -> None:
    _ejecutar("DELETE FROM rutas WHERE id = ?", (ruta_id,))


def marcar_ruta_verificada(ruta_id: int, verificada: bool) -> None:
    _ejecutar("UPDATE rutas SET verificada = ?, verificada_en = ? WHERE id = ?",
              (1 if verificada else 0, iso() if verificada else None, ruta_id))


# --------------------------------------------------------------------------
# Paradas
# --------------------------------------------------------------------------
def listar_paradas(solo_activas: bool = True):
    sql = ("SELECT p.*, (SELECT COUNT(DISTINCT rp.ruta_id) FROM ruta_paradas rp "
           "WHERE rp.parada_id = p.id) AS n_rutas FROM paradas p")
    if solo_activas:
        sql += " WHERE p.activa = 1"
    return _todos(sql + " ORDER BY p.nombre")


def obtener_parada(parada_id: int):
    return _uno("SELECT * FROM paradas WHERE id = ?", (parada_id,))


def crear_parada(nombre: str, referencia: str, latitud: float, longitud: float) -> int:
    con = conectar()
    try:
        nueva = _insertar(
            con,
            "INSERT INTO paradas (nombre, referencia, latitud, longitud, activa, creada) "
            "VALUES (?, ?, ?, ?, 1, ?)",
            (nombre, referencia, latitud, longitud, iso()),
        )
        con.commit()
        return nueva
    finally:
        con.close()


def actualizar_parada(parada_id: int, nombre: str, referencia: str, latitud: float,
                      longitud: float, activa: bool) -> None:
    _ejecutar("UPDATE paradas SET nombre = ?, referencia = ?, latitud = ?, longitud = ?, activa = ? "
              "WHERE id = ?", (nombre, referencia, latitud, longitud, 1 if activa else 0, parada_id))


def rutas_por_parada() -> dict:
    """``{parada_id: ["D1", "S3", ...]}`` con los códigos de las rutas que pasan por cada parada."""
    resultado: dict[int, list[str]] = {}
    for f in _todos("SELECT DISTINCT rp.parada_id, r.codigo FROM ruta_paradas rp "
                    "JOIN rutas r ON r.id = rp.ruta_id ORDER BY r.codigo"):
        resultado.setdefault(f["parada_id"], []).append(f["codigo"])
    return resultado


def parada_en_uso(parada_id: int) -> bool:
    return _uno("SELECT COUNT(*) FROM ruta_paradas WHERE parada_id = ?", (parada_id,))[0] > 0


def eliminar_parada(parada_id: int) -> bool:
    """Borra la parada si ninguna ruta la usa. Devuelve False si está en uso."""
    if parada_en_uso(parada_id):
        return False
    _ejecutar("DELETE FROM paradas WHERE id = ?", (parada_id,))
    return True


def marcar_parada_verificada(parada_id: int, verificada: bool) -> None:
    _ejecutar("UPDATE paradas SET verificada = ?, verificada_en = ? WHERE id = ?",
              (1 if verificada else 0, iso() if verificada else None, parada_id))


# --------------------------------------------------------------------------
# Paradas de cada ruta (orden y sentido)
# --------------------------------------------------------------------------
def paradas_de_ruta(ruta_id: int) -> dict:
    """``{"ida": [filas...], "vuelta": [filas...]}`` ordenadas."""
    filas = _todos(
        """SELECT rp.sentido, rp.orden, p.id, p.nombre, p.referencia, p.latitud, p.longitud, p.activa
             FROM ruta_paradas rp JOIN paradas p ON p.id = rp.parada_id
            WHERE rp.ruta_id = ? ORDER BY rp.sentido, rp.orden""",
        (ruta_id,),
    )
    resultado = {s: [] for s in SENTIDOS}
    for fila in filas:
        resultado[fila["sentido"]].append(fila)
    return resultado


def guardar_paradas_ruta(ruta_id: int, sentido: str, parada_ids: list[int]) -> None:
    """Reemplaza, en una sola transacción, la secuencia de paradas de un sentido."""
    if sentido not in SENTIDOS:
        raise ValueError("sentido inválido")
    con = conectar()
    try:
        con.execute("DELETE FROM ruta_paradas WHERE ruta_id = ? AND sentido = ?", (ruta_id, sentido))
        for orden, parada_id in enumerate(parada_ids, start=1):
            con.execute(
                "INSERT INTO ruta_paradas (ruta_id, parada_id, sentido, orden) VALUES (?, ?, ?, ?)",
                (ruta_id, parada_id, sentido, orden),
            )
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def trazados_de_ruta(ruta_id: int) -> dict:
    """``{"ida": [[lat, lon], ...], "vuelta": [...]}``: el recorrido dibujado sobre las calles.
    Un sentido sin trazado no aparece en el resultado."""
    resultado = {}
    for fila in _todos("SELECT sentido, puntos FROM ruta_trazados WHERE ruta_id = ?", (ruta_id,)):
        try:
            puntos = json.loads(fila["puntos"])
        except ValueError:
            continue
        if isinstance(puntos, list) and len(puntos) >= 2:
            resultado[fila["sentido"]] = puntos
    return resultado


def todos_los_trazados() -> dict:
    """``{(ruta_id, sentido): [[lat, lon], ...]}`` de las rutas activas."""
    resultado = {}
    for fila in _todos("SELECT t.ruta_id, t.sentido, t.puntos FROM ruta_trazados t "
                       "JOIN rutas r ON r.id = t.ruta_id AND r.activa = 1"):
        try:
            puntos = json.loads(fila["puntos"])
        except ValueError:
            continue
        if isinstance(puntos, list) and len(puntos) >= 2:
            resultado[(fila["ruta_id"], fila["sentido"])] = puntos
    return resultado


def guardar_trazado(ruta_id: int, sentido: str, puntos: list) -> None:
    """Guarda el trazado de un sentido; con menos de 2 puntos lo borra."""
    if sentido not in SENTIDOS:
        raise ValueError("sentido inválido")
    con = conectar()
    try:
        con.execute("DELETE FROM ruta_trazados WHERE ruta_id = ? AND sentido = ?", (ruta_id, sentido))
        if len(puntos) >= 2:
            con.execute("INSERT INTO ruta_trazados (ruta_id, sentido, puntos, actualizado) VALUES (?, ?, ?, ?)",
                        (ruta_id, sentido, json.dumps(puntos, separators=(",", ":")), iso()))
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def red_activa() -> list[dict]:
    """Toda la red para el planificador: una "línea" por ruta activa y sentido."""
    filas = _todos(
        """SELECT r.id AS ruta_id, r.codigo, r.nombre AS ruta_nombre, r.color, r.frecuencia_min,
                  rp.sentido, rp.orden, p.id AS parada_id, p.nombre, p.latitud, p.longitud
             FROM ruta_paradas rp
             JOIN rutas r   ON r.id = rp.ruta_id AND r.activa = 1
             JOIN paradas p ON p.id = rp.parada_id AND p.activa = 1
            ORDER BY r.id, rp.sentido, rp.orden"""
    )
    lineas: dict[tuple, dict] = {}
    for f in filas:
        clave = (f["ruta_id"], f["sentido"])
        linea = lineas.get(clave)
        if linea is None:
            linea = lineas[clave] = {
                "ruta": {"id": f["ruta_id"], "codigo": f["codigo"], "nombre": f["ruta_nombre"],
                         "color": f["color"], "frecuencia_min": f["frecuencia_min"]},
                "sentido": f["sentido"],
                "paradas": [],
            }
        linea["paradas"].append({"id": f["parada_id"], "nombre": f["nombre"],
                                 "lat": f["latitud"], "lon": f["longitud"]})
    return list(lineas.values())


# --------------------------------------------------------------------------
# Tarifas
# --------------------------------------------------------------------------
def tarifas_vigentes():
    return _todos(
        """SELECT t.*, r.codigo AS ruta_codigo, r.nombre AS ruta_nombre, r.color AS ruta_color
             FROM tarifas t JOIN rutas r ON r.id = t.ruta_id
            WHERE t.vigente = 1 AND r.activa = 1
            ORDER BY r.codigo, t.condicion"""
    )


def todas_las_tarifas():
    return _todos(
        """SELECT t.*, r.codigo AS ruta_codigo, r.nombre AS ruta_nombre
             FROM tarifas t JOIN rutas r ON r.id = t.ruta_id
            ORDER BY r.codigo, t.vigente DESC, t.fecha_verificacion DESC"""
    )


def tarifas_de_ruta(ruta_id: int):
    return _todos("SELECT * FROM tarifas WHERE ruta_id = ? AND vigente = 1 ORDER BY condicion",
                  (ruta_id,))


def registrar_tarifa(ruta_id: int, monto: float, moneda: str, condicion: str, origen: str,
                     fuente: str, fecha_verificacion: str) -> int:
    """Crea una tarifa y retira la vigente anterior de la misma ruta y condición."""
    con = conectar()
    try:
        con.execute("UPDATE tarifas SET vigente = 0 WHERE ruta_id = ? AND condicion = ? AND vigente = 1",
                    (ruta_id, condicion))
        nueva = _insertar(
            con,
            "INSERT INTO tarifas (ruta_id, monto, moneda, condicion, origen, fuente, "
            "fecha_verificacion, vigente, creada) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (ruta_id, monto, moneda, condicion, origen, fuente, fecha_verificacion, iso()),
        )
        con.commit()
        return nueva
    finally:
        con.close()


def eliminar_tarifa(tarifa_id: int) -> None:
    _ejecutar("DELETE FROM tarifas WHERE id = ?", (tarifa_id,))


# --------------------------------------------------------------------------
# Incidencias
# --------------------------------------------------------------------------
_SELECT_INCIDENCIA = """
    SELECT i.*, r.codigo AS ruta_codigo, r.nombre AS ruta_nombre, r.color AS ruta_color,
           u.usuario AS autor
      FROM incidencias i
      LEFT JOIN rutas r    ON r.id = i.ruta_id
      LEFT JOIN usuarios u ON u.id = i.usuario_id
"""


def crear_incidencia(ruta_id, tipo: str, descripcion: str, origen: str, usuario_id,
                     latitud=None, longitud=None) -> int:
    con = conectar()
    try:
        nueva = _insertar(
            con,
            "INSERT INTO incidencias (ruta_id, tipo, descripcion, estado, origen, usuario_id, "
            "latitud, longitud, creada) VALUES (?, ?, ?, 'pendiente', ?, ?, ?, ?, ?)",
            (ruta_id, tipo, descripcion, origen, usuario_id, latitud, longitud, iso()),
        )
        con.commit()
        return nueva
    finally:
        con.close()


def obtener_incidencia(incidencia_id: int):
    return _uno(_SELECT_INCIDENCIA + " WHERE i.id = ?", (incidencia_id,))


def listar_incidencias(estado: str | None = None, limite: int = 200):
    if estado:
        return _todos(_SELECT_INCIDENCIA + " WHERE i.estado = ? ORDER BY "
                      "CASE i.origen WHEN 'conductor' THEN 0 ELSE 1 END, i.creada DESC LIMIT ?",
                      (estado, limite))
    return _todos(_SELECT_INCIDENCIA + " ORDER BY i.creada DESC LIMIT ?", (limite,))


def incidencias_de_usuario(usuario_id: int):
    return _todos(_SELECT_INCIDENCIA + " WHERE i.usuario_id = ? ORDER BY i.creada DESC LIMIT 100",
                  (usuario_id,))


def incidencias_vigentes(ruta_id: int | None = None):
    """Avisos validados que todavía no vencieron."""
    sql = _SELECT_INCIDENCIA + " WHERE i.estado = 'validada' AND (i.vence IS NULL OR i.vence >= ?)"
    params: list = [iso()]
    if ruta_id is not None:
        sql += " AND i.ruta_id = ?"
        params.append(ruta_id)
    return _todos(sql + " ORDER BY i.creada DESC", params)


def resolver_incidencia(incidencia_id: int, estado: str, revisor: str, nota: str = "",
                        vigencia_horas: int | None = None) -> bool:
    if estado not in ESTADOS_INCIDENCIA or estado == "pendiente":
        raise ValueError("estado inválido")
    horas = vigencia_horas if vigencia_horas else int(CFG["horas_vigencia_aviso"])
    vence = iso(ahora() + timedelta(hours=horas)) if estado == "validada" else None
    return _ejecutar(
        "UPDATE incidencias SET estado = ?, revisada_por = ?, revisada_en = ?, nota_admin = ?, "
        "vence = ? WHERE id = ?",
        (estado, revisor, iso(), nota, vence, incidencia_id),
    ) > 0


def contar_pendientes() -> int:
    return _uno("SELECT COUNT(*) FROM incidencias WHERE estado = 'pendiente'")[0]


# --------------------------------------------------------------------------
# Consultas, valoraciones y auditoría
# --------------------------------------------------------------------------
def registrar_consulta(tipo: str, ruta_id: int | None = None, resultados: int | None = None,
                       ms: int | None = None) -> None:
    try:
        _ejecutar("INSERT INTO consultas (tipo, ruta_id, resultados, ms, fecha) VALUES (?, ?, ?, ?, ?)",
                  (tipo, ruta_id, resultados, ms, iso()))
    except Exception:  # noqa: BLE001 - una estadística nunca debe romper una consulta
        log.exception("No se pudo registrar la consulta")


def guardar_valoracion(puntuacion: int, comentario: str) -> None:
    _ejecutar("INSERT INTO valoraciones (puntuacion, comentario, fecha) VALUES (?, ?, ?)",
              (puntuacion, comentario[:300], iso()))


def registrar_evento(tipo: str, detalle: str = "", ip: str = "") -> None:
    try:
        _ejecutar("INSERT INTO eventos (tipo, detalle, ip, fecha) VALUES (?, ?, ?, ?)",
                  (tipo[:40], detalle[:300], ip[:64], iso()))
    except Exception:  # noqa: BLE001
        log.exception("No se pudo registrar el evento")


def listar_eventos(limite: int = 30):
    return _todos("SELECT * FROM eventos ORDER BY id DESC LIMIT ?", (limite,))


def valoraciones_recientes(limite: int = 10):
    return _todos("SELECT * FROM valoraciones WHERE comentario <> '' ORDER BY id DESC LIMIT ?", (limite,))


def _porcentaje(parte: int, total: int) -> int | None:
    return round(parte * 100 / total) if total else None


def estadisticas() -> dict:
    """Indicadores de evaluación de la propuesta: tiempo de consulta, datos
    verificados, satisfacción, rutas más buscadas e incidencias."""
    desde_7d = iso(ahora() - timedelta(days=7))
    con = conectar()
    try:
        plan = con.execute(
            "SELECT COUNT(*) AS n, AVG(ms) AS ms, "
            "COALESCE(SUM(CASE WHEN resultados = 0 THEN 1 ELSE 0 END), 0) AS vacias "
            "FROM consultas WHERE tipo = 'planificar'").fetchone()
        plan_7d = con.execute(
            "SELECT COUNT(*) AS n, AVG(ms) AS ms FROM consultas WHERE tipo = 'planificar' AND fecha >= ?",
            (desde_7d,)).fetchone()
        total_consultas = con.execute("SELECT COUNT(*) FROM consultas").fetchone()[0]
        top = con.execute(
            """SELECT r.codigo, r.nombre, r.color, COUNT(*) AS veces
                 FROM consultas c JOIN rutas r ON r.id = c.ruta_id
                WHERE c.ruta_id IS NOT NULL
                GROUP BY r.id, r.codigo, r.nombre, r.color
                ORDER BY veces DESC, r.codigo LIMIT 5""").fetchall()
        estados = {fila["estado"]: fila["n"] for fila in con.execute(
            "SELECT estado, COUNT(*) AS n FROM incidencias GROUP BY estado").fetchall()}
        rutas = con.execute("SELECT COUNT(*), COALESCE(SUM(verificada), 0) FROM rutas WHERE activa = 1").fetchone()
        paradas = con.execute("SELECT COUNT(*), COALESCE(SUM(verificada), 0) FROM paradas WHERE activa = 1").fetchone()
        tarifas = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN origen = 'oficial' THEN 1 ELSE 0 END), 0) "
            "FROM tarifas WHERE vigente = 1").fetchone()
        sat = con.execute("SELECT COUNT(*) AS n, AVG(puntuacion) AS media FROM valoraciones").fetchone()
        actividad = []
        for i in range(6, -1, -1):
            dia = date.today() - timedelta(days=i)
            n = con.execute("SELECT COUNT(*) FROM consultas WHERE substr(fecha, 1, 10) = ?",
                            (dia.isoformat(),)).fetchone()[0]
            actividad.append({"etiqueta": dia.strftime("%d/%m"), "total": n})
    finally:
        con.close()

    maximo = max([d["total"] for d in actividad] + [1])
    for dia in actividad:
        dia["alto"] = max(3, round(dia["total"] / maximo * 100)) if dia["total"] else 3

    return {
        "total_consultas": total_consultas,
        "planificaciones": plan["n"],
        "planificaciones_7d": plan_7d["n"],
        "ms_promedio": round(plan["ms"]) if plan["ms"] is not None else None,
        "ms_promedio_7d": round(plan_7d["ms"]) if plan_7d["ms"] is not None else None,
        "pct_sin_resultado": _porcentaje(plan["vacias"], plan["n"]),
        "top_rutas": [dict(f) for f in top],
        "incidencias": {e: estados.get(e, 0) for e in ESTADOS_INCIDENCIA},
        "verificado": {
            "rutas": {"total": rutas[0], "verificadas": rutas[1], "pct": _porcentaje(rutas[1], rutas[0])},
            "paradas": {"total": paradas[0], "verificadas": paradas[1], "pct": _porcentaje(paradas[1], paradas[0])},
            "tarifas": {"total": tarifas[0], "verificadas": tarifas[1], "pct": _porcentaje(tarifas[1], tarifas[0])},
        },
        "satisfaccion": {"n": sat["n"], "media": round(sat["media"], 2) if sat["media"] is not None else None},
        "actividad": actividad,
    }


# --------------------------------------------------------------------------
# Exportación CSV
# --------------------------------------------------------------------------
def _celda_csv(valor) -> str:
    """Evita que un texto se interprete como fórmula al abrirlo en Excel."""
    if valor is None:
        return ""
    texto = str(valor)
    if texto[:1] in ("=", "+", "-", "@", "\t", "\r"):
        texto = "'" + texto
    return texto


EXPORTABLES = {
    "rutas": ("SELECT codigo, nombre, tipo, frecuencia_min, horario_inicio, horario_fin, activa, "
              "verificada, verificada_en FROM rutas ORDER BY codigo"),
    "paradas": ("SELECT id, nombre, referencia, latitud, longitud, activa, verificada, verificada_en "
                "FROM paradas ORDER BY nombre"),
    "tarifas": ("SELECT r.codigo AS ruta, t.monto, t.moneda, t.condicion, t.origen, t.fuente, "
                "t.fecha_verificacion, t.vigente FROM tarifas t JOIN rutas r ON r.id = t.ruta_id "
                "ORDER BY r.codigo, t.fecha_verificacion DESC"),
    "incidencias": ("SELECT i.id, r.codigo AS ruta, i.tipo, i.descripcion, i.estado, i.origen, "
                    "i.latitud, i.longitud, i.creada, i.revisada_por, i.revisada_en "
                    "FROM incidencias i LEFT JOIN rutas r ON r.id = i.ruta_id ORDER BY i.creada DESC"),
}


def exportar_csv(tabla: str) -> str:
    if tabla not in EXPORTABLES:
        raise KeyError(tabla)
    con = conectar()
    try:
        cur = con.execute(EXPORTABLES[tabla])
        columnas = [c[0] for c in cur.description]
        filas = cur.fetchall()
    finally:
        con.close()
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    escritor.writerow(columnas)
    for fila in filas:
        escritor.writerow([_celda_csv(v) for v in tuple(fila)])
    return "\ufeff" + buffer.getvalue()
