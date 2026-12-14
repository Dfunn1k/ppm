"""Medir las lecturas de PPM con mucha historia: cuánto tarda cada pantalla y qué consulta pesa.

Analogía: antes de ampliar una carretera se cuenta el tráfico. Se siembra una base aparte con una persona
de mucho uso (los datos de Gabi, del golden master, más 5 años de gastos, préstamos y cuotas) y vecinos
con 2 años cada uno, para que la seguridad por fila tenga que separar. Después se pide cada lectura del
golden master varias veces y se anota la mediana; pg_stat_statements dice qué consultas se llevan el tiempo.

No es una prueba (pytest no la recoge): se corre a mano, en su propio proyecto de Docker
(docker-compose.medir.yml), que no toca la base de desarrollo:

    docker compose -f docker-compose.yml -f docker-compose.medir.yml run --rm medir sembrar     # ~3 min, una vez
    docker compose -f docker-compose.yml -f docker-compose.medir.yml run --rm medir medir       # cada lectura
    docker compose -f docker-compose.yml -f docker-compose.medir.yml run --rm medir una '/home?month=2026-06'
    docker compose -f docker-compose.yml -f docker-compose.medir.yml down -v                    # al terminar
"""

import datetime as dt
import json
import logging
import random
import sys
import time
import uuid

import psycopg
import pytest

import app.db
from tests.conftest import owner_url
from tests.test_golden_master import HOY, LECTURAS, Gabi, rangos

ESTADO = "/medir/estado.json"   # la sesión y los ids de la persona, para medir en otra corrida
MESES = 60                      # la persona de mucho uso: 5 años
POR_MES = 110                   # movimientos al mes
VECINOS = 8                     # y 8 vecinos de 2 años, con 25 al mes
VECES = 5                       # cada lectura se mide 5 veces y vale la mediana


def reloj() -> pytest.MonkeyPatch:
    """Hoy es el del golden master (15 jun 2026) en cada sesión de la API."""
    mp = pytest.MonkeyPatch()
    original = app.db.act_as_user

    def con_reloj(conn: psycopg.Connection, user_id: int) -> None:
        original(conn, user_id)
        conn.execute("SELECT set_config('ppm.today', %s, true)", (HOY.isoformat(),))

    mp.setattr(app.db, "act_as_user", con_reloj)
    return mp


def historia(g: Gabi, meses: int, por_mes: int, rnd: random.Random) -> int:
    """Años de uso en una cuenta de ahorros y una tarjeta: sueldo, gastos sueltos, compras en cuotas, pagos
    de la tarjeta y préstamos a 12 amigos (que se cobran desde el mes siguiente). Devuelve cuántos son."""
    bancos = {b["name"]: b["id"] for b in g.c.get("/catalog").json()["banks"]}
    inicio = HOY.replace(day=1) - dt.timedelta(days=31 * meses)
    banco = g.post("/accounts/bank", {"name": "Ahorros", "currency": "PEN", "bank_id": bancos["BCP"],
                                      "opening": {"amount": "9000", "date": inicio.isoformat()}})["account"]["id"]
    tarjeta = g.post("/cards", {"name": "Tarjeta vieja", "closing_day": 10, "credit_limit": "90000"})["account"]["id"]
    amigos = [g.post("/partners", {"name": f"Amigo {i} {uuid.uuid4().hex[:4]}"})["id"] for i in range(12)]
    cats = [k["id"] for grupo in g.c.get("/categories", params={"kind": "expense"}).json()["groups"]
            for k in grupo["children"]]
    deuda = dict.fromkeys(amigos, 0)
    n = 0
    for m in range(meses):
        base = inicio + dt.timedelta(days=31 * m)
        g.mov(kind="income", account_id=banco, amount="5200", date=base.isoformat(), ref="Sueldo", later=True)
        n += 1
        nuevas: dict[int, int] = {}
        for _ in range(por_mes):
            d = min(base + dt.timedelta(days=rnd.randrange(28)), HOY).isoformat()
            monto = f"{rnd.randrange(5, 400)}.{rnd.randrange(100):02d}"
            r, amigo = rnd.random(), rnd.choice(amigos)
            if r < 0.06:
                g.mov(kind="lend", account_id=banco, amount=monto, partner_id=amigo, date=d)
                nuevas[amigo] = nuevas.get(amigo, 0) + 1
            elif r < 0.10 and deuda[amigo]:
                g.mov(kind="collect", account_id=banco, amount="1.00", partner_id=amigo, date=d)
                deuda[amigo] -= 1
            elif r < 0.13:
                g.mov(kind="transfer", account_id=banco, to_account_id=tarjeta, amount=monto, date=d)
            elif r < 0.16:
                g.mov(kind="expense", account_id=tarjeta, amount=monto, date=d, ref="Compra en cuotas", installments=3,
                      splits=[{"category_id": rnd.choice(cats), "amount": monto}])
            else:
                g.mov(kind="expense", account_id=rnd.choice([banco, tarjeta]), amount=monto, date=d,
                      ref=rnd.choice(["Plaza Vea", "Tambo", "Rappi", "Uber", "Farmacia", "Cine", "Ferretería"]),
                      splits=[{"category_id": rnd.choice(cats), "amount": monto}])
            n += 1
        for a, k in nuevas.items():
            deuda[a] += k
    return n


def sembrar() -> None:
    rnd = random.Random(7)
    with psycopg.connect(owner_url(), autocommit=True) as c:
        usd = app.db.scalar(c, "SELECT id FROM res_currency WHERE name = 'USD'")
        for d, compra, venta in [("2021-01-02", "3.60", "3.62"), ("2026-01-02", "3.690", "3.705"),
                                 ("2026-04-01", "3.712", "3.728"), ("2026-06-12", "3.745", "3.760")]:
            c.execute("INSERT INTO res_currency_rate (currency_id, name, rate_buy, rate_sell, source)"
                      " VALUES (%s, %s, %s, %s, 'manual') ON CONFLICT DO NOTHING", (usd, d, compra, venta))
        inicio = rangos(c)
    mp = reloj()
    t = time.monotonic()
    vecinos = 0
    for i in range(VECINOS):
        v = Gabi(inicio)
        v.post("/auth/signup", {"name": f"Vecino {i}", "email": f"vecino-{i}-{uuid.uuid4().hex[:6]}@prueba.ppm",
                                "password": "pan-para-mayo-2026"})
        v.post("/me/setup", {"country": "PE", "other_currencies": ["USD"]})
        vecinos += historia(v, 24, 25, rnd)
        print(f"vecino {i}: {time.monotonic() - t:.0f} s", flush=True)
    g = Gabi(inicio)
    g.sembrar()
    g.ok(g.c.put("/closing", json={"lock_date": None}), "reabrir marzo para sembrar los años de antes")
    propios = historia(g, MESES, POR_MES, rnd)
    mp.undo()
    with open(ESTADO, "w") as f:
        json.dump({"ids": g.ids, "cookies": dict(g.c.cookies)}, f)
    print(f"sembrado: {propios} de la persona y {vecinos} de los vecinos, en {time.monotonic() - t:.0f} s")


def persona() -> Gabi:
    with open(ESTADO) as f:
        e = json.load(f)
    g = Gabi({})
    g.ids = e["ids"]
    for k, v in e["cookies"].items():
        g.c.cookies.set(k, v)
    return g


def consultas(c: psycopg.Connection, cuantas: int) -> None:
    for total, calls, media, q in c.execute("""
        SELECT round(total_exec_time::numeric), calls, round(mean_exec_time::numeric, 1),
               left(regexp_replace(query, '\\s+', ' ', 'g'), 140)
          FROM pg_stat_statements WHERE query NOT ILIKE '%%pg_stat%%' AND query NOT LIKE 'ANALYZE%%'
         ORDER BY total_exec_time DESC LIMIT %s""", (cuantas,)):
        print(f"{total:7} ms {calls:6}× {media:7} ms  {q}")


def medir() -> None:
    g = persona()
    with psycopg.connect(owner_url(), autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
        c.execute("ANALYZE")
        print("movimientos en la base:", app.db.scalar(c, "SELECT count(*) FROM account_move"),
              "apuntes:", app.db.scalar(c, "SELECT count(*) FROM account_move_line"))
        c.execute("SELECT pg_stat_statements_reset()")
    mp = reloj()
    filas = []
    for nombre, ruta, params in LECTURAS:
        url = ruta.format(**g.ids)
        q = {k: (v.format(**g.ids) if isinstance(v, str) else v) for k, v in (params or {}).items()}
        g.c.get(url, params=q)   # la primera calienta
        ts = []
        for _ in range(VECES):
            t = time.perf_counter()
            r = g.c.get(url, params=q)
            ts.append((time.perf_counter() - t) * 1000)
            if r.status_code != 200:
                raise SystemExit(f"{url}: {r.status_code} {r.text[:200]}")
        filas.append((sorted(ts)[VECES // 2], nombre))
    mp.undo()
    for ms, nombre in sorted(filas, reverse=True):
        print(f"{ms:8.1f} ms  {nombre}")
    print(f"total (la mediana de cada una): {sum(ms for ms, _ in filas):.0f} ms\n\nLas consultas que más tiempo se llevan:")
    with psycopg.connect(owner_url(), autocommit=True) as c:
        consultas(c, 15)


def una(ruta: str) -> None:
    """Una sola lectura: cuánto tarda y cada consulta que hace, con cuántas veces corre."""
    g = persona()
    mp = reloj()
    g.c.get(ruta)
    with psycopg.connect(owner_url(), autocommit=True) as c:
        c.execute("SELECT pg_stat_statements_reset()")
    t = time.perf_counter()
    r = g.c.get(ruta)
    print(f"{ruta}: {(time.perf_counter() - t) * 1000:.1f} ms")
    if r.status_code != 200:
        raise SystemExit(f"{ruta}: {r.status_code} {r.text[:200]}")
    mp.undo()
    with psycopg.connect(owner_url(), autocommit=True) as c:
        consultas(c, 20)


if __name__ == "__main__":
    logging.disable(logging.INFO)   # sin una línea por cada pedido
    match sys.argv[1:]:
        case ["sembrar"]:
            sembrar()
        case ["medir"]:
            medir()
        case ["una", ruta]:
            una(ruta)
        case _:
            raise SystemExit("Uso: medir.py sembrar | medir | una /ruta")
    app.db.close_pool()
