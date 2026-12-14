"""Puerto de base de datos: un pool de conexiones a PostgreSQL con psycopg 3.

La lógica nunca abre conexiones por su cuenta; las pide aquí:

- `user_transaction(user_id)`: para tocar datos de una persona. La base trabaja como
  `ppm_app` y con `app.user_id` fijado, así que la seguridad por fila solo deja ver y
  escribir sus filas. Al terminar la transacción, ambas cosas se deshacen.
- `admin_transaction()`: el importador y el administrador (Z1). Trabaja como `ppm_admin`,
  sin persona: solo para lo global, como el tipo de cambio.
- `anon_transaction()`: antes de saber quién es (crear cuenta, iniciar sesión, leer la
  cookie). Trabaja como `ppm_app` sin usuario: solo puede llamar a las funciones auth_*.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.abc import Params, QueryNoTemplate
from psycopg.rows import class_row, kwargs_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(get_settings().database_url, min_size=1, max_size=10, open=True)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def act_as_user(conn: psycopg.Connection, user_id: int) -> None:
    """Dentro de la transacción abierta: trabajar como ppm_app y como esa persona."""
    conn.execute("SET LOCAL ROLE ppm_app")
    conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))


@contextmanager
def user_transaction(user_id: int) -> Iterator[psycopg.Connection]:
    """Una transacción que solo ve los datos de `user_id`. Confirma al salir sin errores."""
    with get_pool().connection() as conn, conn.transaction():
        act_as_user(conn, user_id)
        yield conn


@contextmanager
def anon_transaction() -> Iterator[psycopg.Connection]:
    """Una transacción sin persona: como ppm_app, solo para las funciones auth_*."""
    with get_pool().connection() as conn, conn.transaction():
        conn.execute("SET LOCAL ROLE ppm_app")
        yield conn


@contextmanager
def admin_transaction() -> Iterator[psycopg.Connection]:
    """Una transacción como ppm_admin, para lo que es de todos (el tipo de cambio)."""
    with get_pool().connection() as conn, conn.transaction():
        conn.execute("SET LOCAL ROLE ppm_admin")
        yield conn


def one(conn: psycopg.Connection, query: QueryNoTemplate, params: Params | None = None) -> tuple[Any, ...]:
    """La fila de una consulta que siempre devuelve una (agregados, `user_today()`, la fila de la persona).
    Si no vino ninguna es un error del programa, no de la persona: lo dice claro en vez de un TypeError."""
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise LookupError("La consulta no devolvió ninguna fila")
    return row


def scalar(conn: psycopg.Connection, query: QueryNoTemplate, params: Params | None = None) -> Any:
    """El primer valor de la fila que siempre viene: un `count(*)`, un `RETURNING id`, `system_account(...)`.
    Si no vino ninguna fila es un error del programa, como en `one`."""
    return one(conn, query, params)[0]



def rows_as[T](conn: psycopg.Connection, cls: type[T], query: QueryNoTemplate, params: Params | None = None) -> list[T]:
    """Las filas armadas en `cls` (una dataclass), columna por nombre: cada columna del SELECT se llama
    como su campo (`trim(c.name) AS currency`). Si cambia el orden del SELECT, nada se cruza."""
    return conn.cursor(row_factory=class_row(cls)).execute(query, params).fetchall()


def row_as[T](conn: psycopg.Connection, cls: type[T], query: QueryNoTemplate, params: Params | None = None) -> T | None:
    """La fila armada en `cls`, o None si no vino ninguna (un id que no existe o no es tuyo)."""
    return conn.cursor(row_factory=class_row(cls)).execute(query, params).fetchone()


def one_as[T](conn: psycopg.Connection, cls: type[T], query: QueryNoTemplate, params: Params | None = None) -> T:
    """La fila que siempre viene (conteos, la fila de la persona), armada en `cls`."""
    row = row_as(conn, cls, query, params)
    if row is None:
        raise LookupError("La consulta no devolvió ninguna fila")
    return row


def rows_with[T](conn: psycopg.Connection, make: Callable[..., T], query: QueryNoTemplate,
              params: Params | None = None) -> list[T]:
    """Como `rows_as`, pero cada fila se arma con `make(**columnas)`: para retocar algo al armarla
    (redondear, agrupar por una columna que no es del objeto)."""
    return conn.cursor(row_factory=kwargs_row(make)).execute(query, params).fetchall()
