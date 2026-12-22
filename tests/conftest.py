import os
import re
import sys
import tempfile

# La configuración se lee al importar: hay que fijarla antes.
_DIR = tempfile.mkdtemp(prefix="rutave-test-")
os.environ["RUTAVE_DATOS"] = _DIR
os.environ["RUTAVE_DB"] = os.path.join(_DIR, "test.db")
os.environ["RUTAVE_CLAVE_ADMIN"] = "ClaveInicial-123"
_URL_PG = os.environ.get("RUTAVE_TEST_DATABASE_URL", "")
if _URL_PG:                      # python -m pytest con RUTAVE_TEST_DATABASE_URL=postgresql://...
    os.environ["DATABASE_URL"] = _URL_PG
    os.environ.setdefault("RUTAVE_PG_SSLMODE", "disable")
else:
    os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import app as aplicacion  # noqa: E402
import base_datos as bd  # noqa: E402
import sembrar_demo  # noqa: E402


@pytest.fixture(autouse=True)
def base_limpia():
    """Cada prueba empieza con la base vacía y sin límites de intentos."""
    if _URL_PG:
        import psycopg
        with psycopg.connect(_URL_PG, autocommit=True) as con:
            con.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % bd.PG_ESQUEMA)
    elif os.path.exists(os.environ["RUTAVE_DB"]):
        os.remove(os.environ["RUTAVE_DB"])
    bd._ESTADO["listo"] = False
    bd.inicializar()
    aplicacion._INTENTOS.clear()
    yield


@pytest.fixture
def demo():
    sembrar_demo.sembrar()


@pytest.fixture
def cliente():
    aplicacion.app.config["TESTING"] = True
    return aplicacion.app.test_client()


def token_csrf(cliente, ruta="/login"):
    html = cliente.get(ruta).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def entrar(cliente, usuario, clave):
    return cliente.post("/login", data={"usuario": usuario, "clave": clave, "csrf": token_csrf(cliente)})


@pytest.fixture
def admin(cliente):
    """Cliente con sesión de administrador (contraseña ya cambiada)."""
    entrar(cliente, "admin", "ClaveInicial-123")
    cliente.post("/cuenta", data={"actual": "ClaveInicial-123", "nueva": "OtraClave-456",
                                  "repetir": "OtraClave-456", "csrf": token_csrf(cliente, "/cuenta")})
    return cliente
