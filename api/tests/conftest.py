"""Las pruebas corren contra un PostgreSQL de verdad (DATABASE_URL), nunca contra una base simulada:
las reglas importantes de PPM viven en la base (cuadre, aislamiento por usuario, cuentas de sistema).

Cada prueba trabaja dentro de una transacción que se deshace al final, así no deja rastro."""

import os
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

import psycopg
import pytest

from app import db
from app.config import get_settings
from app.db import act_as_user, scalar

# mutmut corre cada mutante en una copia del proceso (fork). Si la copia usara las conexiones que heredó,
# PostgreSQL rechazaría sus consultas preparadas («already exists») y la prueba fallaría por eso, no por
# el mutante: cada copia abre su propio pool. En una corrida normal no hay fork y esto no hace nada.
os.register_at_fork(after_in_child=lambda: setattr(db, "_pool", None))


def owner_url() -> str:
    """El dueño de la base, para preparar y limpiar datos. La API de las pruebas entra como ppm_api
    (DATABASE_URL), igual que en producción; PPM_OWNER_URL dice cómo entrar como dueño."""
    return os.environ.get("PPM_OWNER_URL") or get_settings().database_url


@pytest.fixture(autouse=True, scope="session")
def filestore_temporal(tmp_path_factory):
    """Los adjuntos de las pruebas van a una carpeta temporal: en GitHub Actions no se puede escribir
    en la del servidor (/var/lib/ppm/filestore), y así nada queda en el almacén de verdad."""
    os.environ["FILESTORE_DIR"] = str(tmp_path_factory.mktemp("filestore"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True, scope="session")
def cuentas_nuevas_sin_limite():
    """Las pruebas crean cientos de cuentas desde la misma «conexión». El límite se prueba aparte, en
    test_limite_intentos.py, que lo vuelve a prender."""
    os.environ["SIGNUP_MAX_PER_HOUR"] = "0"
    get_settings.cache_clear()
    yield


@pytest.fixture
def conn():
    """Una conexión como dueño de la base; todo se deshace al terminar la prueba."""
    with psycopg.connect(owner_url()) as c:
        yield c
        c.rollback()


@pytest.fixture
def new_user(conn) -> Callable[..., int]:
    """Crea una persona como lo hará «Crear cuenta» (sin configurar todavía) y devuelve su id."""

    def make(login: str, name: str = "Prueba") -> int:
        conn.execute("RESET ROLE")
        return scalar(conn,
            "INSERT INTO res_users (name, login, password) VALUES (%s, %s, 'x') RETURNING id",
            (name, login),
        )

    return make


@pytest.fixture
def as_user(conn) -> Callable[[int], psycopg.Connection]:
    """Pasa la conexión a trabajar como esa persona (ppm_app + app.user_id)."""

    def switch(user_id: int) -> psycopg.Connection:
        conn.execute("RESET ROLE")
        act_as_user(conn, user_id)
        return conn

    return switch


def usd_today():
    """El último tipo del dólar que hay hasta hoy (compra, venta), o None si no se cargó ninguno.
    La API valora los dólares con él; las pruebas no lo fijan para no pisar el de la base."""
    with psycopg.connect(owner_url()) as c:
        return c.execute(
            "SELECT rate_buy, rate_sell FROM res_currency_rate r JOIN res_currency c ON c.id = r.currency_id"
            " WHERE c.name = 'USD' AND r.name <= (now() AT TIME ZONE 'America/Lima')::date"
            " ORDER BY r.name DESC LIMIT 1").fetchone()


def usd_value_today(amount: str, book: str) -> str:
    """Lo que vale hoy un monto en dólares que se tiene: a la compra de hoy, o en libros si no hay tipo."""
    r = usd_today()
    if r is None:
        return book
    return str((Decimal(amount) * r[0]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def in_ci() -> bool:
    return os.environ.get("CI") == "true"


@pytest.fixture
def dolar_conocido():
    """Un tipo del dólar para valorar lo que es en dólares aunque la base no tenga ninguno cargado: con
    fecha vieja (si hay uno más nuevo, vale ese) y se borra al terminar, como en el golden master."""
    with psycopg.connect(owner_url(), autocommit=True) as c:
        row = c.execute("INSERT INTO res_currency_rate (currency_id, name, rate_buy, rate_sell, source)"
                        " SELECT id, '1999-12-31', 3.70, 3.72, 'manual' FROM res_currency WHERE name = 'USD'"
                        " ON CONFLICT DO NOTHING RETURNING id").fetchone()
    yield
    if row:
        with psycopg.connect(owner_url(), autocommit=True) as c:
            c.execute("DELETE FROM res_currency_rate WHERE id = %s", (row[0],))
