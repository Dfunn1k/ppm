"""El golden master: la foto de lo que PPM le muestra a una persona con datos de todo tipo.

Analogía: antes de remodelar, se toma una foto de cada cuarto. Gabi tiene cuentas en soles y en
dólares, una tarjeta con compras en cuotas, un préstamo del banco, personas que le deben y a las que
debe, un gasto compartido, uno diferido, recurrentes, presupuesto, etiquetas, pendientes y un periodo
cerrado. Se guarda lo que la API responde en cada lectura (saldos, fichas, reportes, Inicio…) y,
después de cada cambio en el backend, tiene que salir idéntico. Si una foto cambia sin querer, la
prueba dice cuál y dónde; si el cambio era a propósito, se actualizan las fotos y el cambio queda a la
vista en el diff del PR:

    PPM_GOLDEN=actualizar uv run pytest tests/test_golden_master.py

Para que la foto no dependa del día ni de lo que otras pruebas dejaron en la base:
- El «hoy» es siempre el 15 jun 2026: el reloj de pruebas (0040) en cada sesión de la API, y el de
  Python donde la API lo lee (export).
- El tipo de cambio de esas fechas lo pone la prueba y lo borra al terminar.
- Los ids cambian en cada corrida: el de Gabi queda como «<gabi>»; cada tabla tiene su propio rango de ids en la base de pruebas (así
  un número nunca es de dos tablas a la vez) y en la foto cada id es «tabla#n», el n-ésimo que se creó
  en esta corrida. Los momentos (creado a las…) quedan como «<momento>».
"""

import datetime as dt
import json
import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

import app.db
import app.export
from app.main import app as api
from tests.conftest import owner_url

HOY = dt.date(2026, 6, 15)
FOTOS = Path(__file__).parent / "golden"
ACTUALIZAR = os.environ.get("PPM_GOLDEN") == "actualizar"
RANGO = 10**12   # cada tabla, su rango de ids: la tabla k usa [k·10¹², (k+1)·10¹²)
CORREO = f"golden-{uuid.uuid4().hex[:10]}@prueba.ppm"


def dia(atras: int) -> str:
    return (HOY - dt.timedelta(days=atras)).isoformat()


# --- La base: rangos de ids, tipo de cambio y el reloj ---------------------------------------------

def rangos(c: psycopg.Connection) -> dict[str, tuple[int, int]]:
    """Las tablas con id propio (bigint), en orden fijo: su rango y el último id usado antes de empezar."""
    tablas = [r[0] for r in c.execute("""
        SELECT table_name FROM information_schema.columns
         WHERE table_schema = 'public' AND column_name = 'id' AND is_identity = 'YES' AND data_type = 'bigint'
         ORDER BY table_name""")]
    out = {}
    for k, t in enumerate(tablas, start=1):
        base = k * RANGO
        seq = c.execute("SELECT pg_get_serial_sequence(%s, 'id')", (t,)).fetchone()[0]
        last, called = app.db.one(c, sql.SQL("SELECT last_value, is_called FROM {}").format(sql.Identifier(*seq.split("."))))
        if last < base:
            c.execute("SELECT setval(%s, %s, false)", (seq, base))
            last, called = base, False
        out[t] = (base, last if called else last - 1)
    return out


@pytest.fixture(scope="module")
def gabi() -> Iterator["Gabi"]:
    with psycopg.connect(owner_url(), autocommit=True) as c:
        inicio = rangos(c)
        usd = c.execute("SELECT id FROM res_currency WHERE name = 'USD'").fetchone()[0]
        tasas = [c.execute("INSERT INTO res_currency_rate (currency_id, name, rate_buy, rate_sell, source)"
                           " VALUES (%s, %s, %s, %s, 'manual') RETURNING id", (usd, d, compra, venta)).fetchone()[0]
                 for d, compra, venta in [("2026-01-02", "3.690", "3.705"), ("2026-04-01", "3.712", "3.728"),
                                          ("2026-06-12", "3.745", "3.760")]]
    mp = pytest.MonkeyPatch()
    original = app.db.act_as_user

    def con_reloj(conn: psycopg.Connection, user_id: int) -> None:
        original(conn, user_id)
        conn.execute("SELECT set_config('ppm.today', %s, true)", (HOY.isoformat(),))

    mp.setattr(app.db, "act_as_user", con_reloj)
    mp.setattr(app.export, "_today", lambda tz=None: HOY)
    try:
        g = Gabi(inicio)
        g.sembrar()
        yield g
    finally:
        mp.undo()
        with psycopg.connect(owner_url(), autocommit=True) as c:
            c.execute("DELETE FROM res_users WHERE login = %s", (CORREO,))
            c.execute("DELETE FROM res_currency_rate WHERE id = ANY(%s)", (tasas,))


# --- Gabi y sus datos ---------------------------------------------------------------------------------

class Gabi:
    def __init__(self, inicio: dict[str, tuple[int, int]]) -> None:
        self.inicio = inicio
        self.c = TestClient(api)
        self.ids: dict[str, int] = {}
        self.uid = 0

    def ok(self, r, que: str) -> dict:
        assert r.status_code in (200, 201, 204), f"{que}: {r.status_code} {r.text}"
        return r.json() if r.content else {}

    def post(self, url: str, body: dict | None = None, que: str = "") -> dict:
        return self.ok(self.c.post(url, json=body), que or url)

    def mov(self, **body) -> int:
        return self.post("/moves", body, f"movimiento {body.get('ref')}")["summary"]["id"]

    def sembrar(self) -> None:
        self.post("/auth/signup", {"name": "Gabi Salas", "email": CORREO, "password": "pan-para-mayo-2026"})
        self.post("/me/setup", {"country": "PE", "other_currencies": ["USD"]})
        self.uid = self.c.get("/me").json()["id"]
        bancos = {b["name"]: b["id"] for b in self.c.get("/catalog").json()["banks"]}
        cat: dict[str, int] = {}
        grupos: dict[str, int] = {}
        for kind in ("expense", "income"):
            for g in self.c.get("/categories", params={"kind": kind}).json()["groups"]:
                grupos.setdefault(g["name"], g["id"])
                for k in g["children"]:
                    cat.setdefault(k["name"], k["id"])
        ids = self.ids

        # Cuentas: efectivo, banco en soles, banco en dólares y una tarjeta
        ids["efectivo"] = self.c.get("/accounts").json()["have"][0]["id"]
        self.ok(self.c.put(f"/accounts/{ids['efectivo']}/opening", json={"amount": "350", "date": "2026-01-02"}), "efectivo")
        ids["bcp"] = self.post("/accounts/bank", {"name": "BCP sueldo", "currency": "PEN", "bank_id": bancos["BCP"],
                                                  "opening": {"amount": "4200", "date": "2026-01-02"}})["account"]["id"]
        ids["usd"] = self.post("/accounts/bank", {"name": "BBVA dólares", "currency": "USD", "bank_id": bancos["BBVA"],
                                                  "opening": {"amount": "800", "date": "2026-01-02", "rate": "3.70"}})["account"]["id"]
        ids["tarjeta"] = self.post("/cards", {"name": "Visa Qore", "closing_day": 20, "credit_limit": "6000",
                                              "brand": "Visa", "last4": "4417"})["account"]["id"]

        # Tres meses de sueldo y gastos de varios grupos (abril, mayo y junio)
        for atras in (0, 30, 60):
            self.mov(kind="income", account_id=ids["bcp"], amount="5200", date=dia(atras + 2), ref="Sueldo",
                     splits=[{"category_id": cat["Salario y facturas"], "amount": "5200"}])
            m = self.mov(kind="expense", account_id=ids["bcp"], amount="412.30", date=dia(atras + 1), ref="Plaza Vea",
                         splits=[{"category_id": cat["Supermercado y mercado"], "amount": "412.30"}])
            ids.setdefault("super", m)
            self.mov(kind="expense", account_id=ids["bcp"], amount="1200", date=dia(atras + 3), ref="Alquiler",
                     splits=[{"category_id": cat["Alquiler"], "amount": "1200"}])
            self.mov(kind="expense", account_id=ids["efectivo"], amount="38.50", date=dia(atras + 4), ref="Taxi al aeropuerto",
                     splits=[{"category_id": cat["Taxi y apps"], "amount": "38.50"}])
            self.mov(kind="expense", account_id=ids["tarjeta"], amount="186.90", date=dia(atras + 5), ref="Restaurante Central",
                     splits=[{"category_id": cat["Restaurantes y delivery"], "amount": "186.90"}])
        # En dos categorías a la vez, y una compra en dólares
        ids["dividido"] = self.mov(kind="expense", account_id=ids["bcp"], amount="250", date=dia(9), ref="Farmacia y mercado",
                                   splits=[{"category_id": cat["Supermercado y mercado"], "amount": "180"},
                                           {"category_id": cat["Farmacia"], "amount": "70"}])
        ids["dolares"] = self.mov(kind="expense", account_id=ids["usd"], amount="45.99", rate="3.72", date=dia(6),
                                  ref="Suscripción anual", splits=[{"category_id": cat["Hogar"], "amount": "45.99"}])
        # La tarjeta: una compra en 6 cuotas y un pago desde el banco
        ids["cuotas"] = self.mov(kind="expense", account_id=ids["tarjeta"], amount="1499.00", date=dia(50), ref="Televisor",
                                 installments=6, splits=[{"category_id": cat["Hogar"], "amount": "1499.00"}])
        ids["pago_tarjeta"] = self.mov(kind="transfer", account_id=ids["bcp"], to_account_id=ids["tarjeta"], amount="400.00",
                                       date=dia(10))
        # Entre cuentas: compra de dólares
        ids["cambio"] = self.mov(kind="transfer", account_id=ids["bcp"], to_account_id=ids["usd"], amount="375",
                                 to_amount="100", date=dia(12))
        # Un gasto pagado por adelantado, repartido en 12 meses
        ids["diferido"] = self.mov(kind="expense", account_id=ids["bcp"], amount="1200.00", date="2026-03-01",
                                   ref="SOAT y seguro", splits=[{"category_id": cat["Seguro vehicular"], "amount": "1200.00"}],
                                   deferral={"method": "months", "months": 12})
        # Por confirmar y por clasificar
        ids["por_confirmar"] = self.mov(kind="expense", account_id=ids["bcp"], amount="89.90", pending=True, date=dia(1),
                                        ref="Luz del Sur", splits=[{"category_id": cat["Servicios"], "amount": "89.90"}])
        ids["sin_clasificar"] = self.mov(kind="expense", account_id=ids["efectivo"], amount="48.90", later=True, date=dia(2))

        # Personas: Luis (préstamos y un cobro), Sandra y Carla en un gasto compartido, Mia pagó por Gabi
        for n in ("Luis Pérez", "Sandra Machado", "Carla Ríos", "Mia Rojas"):
            ids[n.split()[0].lower()] = self.post("/partners", {"name": n})["id"]
        ids["prestamo_luis"] = self.mov(kind="lend", account_id=ids["bcp"], amount="250", partner_id=ids["luis"], date=dia(40),
                                        ref="Préstamo para el viaje")
        self.mov(kind="collect", account_id=ids["bcp"], amount="100", partner_id=ids["luis"], date=dia(20))
        self.mov(kind="lend", account_id=ids["bcp"], amount="60", partner_id=ids["luis"], date=dia(5),
                 ref="Entradas del concierto")
        ids["compartido"] = self.mov(kind="expense", account_id=ids["bcp"], amount="120", date=dia(7), ref="Cena de cumpleaños",
                                     splits=[{"category_id": cat["Restaurantes y delivery"], "amount": "40"},
                                             {"partner_id": ids["luis"], "amount": "40"},
                                             {"partner_id": ids["sandra"], "amount": "25"},
                                             {"partner_id": ids["carla"], "amount": "15"}])
        self.mov(kind="collect", account_id=ids["bcp"], amount="25", partner_id=ids["sandra"], date=dia(3))
        self.mov(kind="collect", account_id=ids["bcp"], amount="5", partner_id=ids["carla"], date=dia(2))
        ids["pago_mia"] = self.mov(kind="expense", amount="50.00", date=dia(4), ref="Pollada", paid_by_partner_id=ids["mia"],
                                   splits=[{"category_id": cat["Restaurantes y delivery"], "amount": "50.00"}])
        self.post(f"/partners/{ids['luis']}/opening", {"side": "owes_me", "currency": "PEN", "amount": "30.00", "date": "2026-01-10",
                                                     "ref": "Lo del celular"},
                  "lo que Luis ya debía")
        self.post("/custody", {"partner_id": ids["carla"], "currency": "PEN", "amount": "200"}, "le guardo a Carla")
        self.post("/activities", {"date": dia(-5), "summary": "Cobrarle a Luis", "partner_id": ids["luis"]}, "recordatorio")

        # Recurrentes: internet (aviso), gimnasio (terminada) y un préstamo del banco
        ids["internet"] = self.post("/recurring", {
            "move": {"kind": "expense", "account_id": ids["bcp"], "amount": "89.90", "ref": "Internet",
                     "splits": [{"category_id": cat["Internet"], "amount": "89.90"}]},
            "rule": {"interval": "month", "start": dia(-10)}, "mode": "reminder"})["id"]
        ids["gimnasio"] = self.post("/recurring", {
            "move": {"kind": "expense", "account_id": ids["bcp"], "amount": "120", "ref": "Gimnasio",
                     "splits": [{"category_id": cat["Deporte"], "amount": "120"}]},
            "rule": {"interval": "month", "start": dia(-3)}, "mode": "auto"})["id"]
        self.post(f"/recurring/{ids['gimnasio']}/state", {"action": "end"}, "terminar el gimnasio")
        ids["prestamo"] = self.post("/loans", {"name": "Préstamo personal", "bank_id": bancos["Interbank"], "currency": "PEN",
                                               "fresh": False, "amount": "8000", "pay_account_id": ids["bcp"], "day": 15,
                                               "left": 18, "capital": "420.00", "interest": "95.00"})["id"]

        # Etiqueta, presupuesto e Inicio a medida
        ids["viaje"] = self.post("/tags", {"name": "Viaje a Cusco"})["id"]
        self.ok(self.c.put(f"/moves/{ids['super']}/tags", json={"tag_ids": [ids["viaje"]]}), "etiquetar")
        self.ok(self.c.put("/budget", json={"date_from": "2026-06", "amount": "3500", "lines": [
            {"account_id": grupos["Vivienda"], "amount": "1300"}, {"account_id": grupos["Transporte"], "amount": "60"},
            {"account_id": cat["Supermercado y mercado"], "amount": "800"},
            {"account_id": cat["Restaurantes y delivery"], "amount": "300"}]}), "presupuesto")
        ids["vivienda"], ids["supermercado"] = grupos["Vivienda"], cat["Supermercado y mercado"]
        self.ok(self.c.patch("/me", json={"home_layout": [
            {"id": "pending", "size": "m"}, {"id": "cards", "size": "s"}, {"id": "budget", "size": "s"},
            {"id": "people", "size": "m"}, {"id": "loans", "size": "m"}, {"id": "networth", "size": "l"},
            {"id": "category", "size": "m", "ref": cat["Supermercado y mercado"]},
            {"id": "tag", "size": "m", "ref": ids["viaje"], "period": "year"}, {"id": "upcoming", "size": "m"}]}), "Inicio")

        # Marzo cerrado: lo de antes ya no se toca
        self.ok(self.c.put("/closing", json={"lock_date": "2026-03-31"}), "cierre")

    # --- Normalizar: ids, momentos y el correo ------------------------------------------------------

    def ficha(self, valor: int) -> str | None:
        for t, (base, antes) in self.inicio.items():
            if base <= valor < base + RANGO:
                return f"{t}#{valor - antes}"
        return None

    def normalizar(self, x):
        if isinstance(x, bool) or x is None:
            return x
        if isinstance(x, int):
            return self.ficha(x) or x if x >= RANGO else x
        if isinstance(x, str):
            if x == CORREO:
                return "<correo>"
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}.*", x):
                return "<momento>"
            return re.sub(r"\d{13,}", lambda m: self.ficha(int(m.group())) or m.group(), x)
        if isinstance(x, list):
            return [self.normalizar(v) for v in x]
        if isinstance(x, dict):
            # El id de Gabi (res_users es integer: no tiene rango propio)
            return {k: "<gabi>" if k in ("id", "user_id") and x[k] == self.uid else self.normalizar(v)
                    for k, v in x.items()}
        return x


# --- Las lecturas: cada una, su foto ---------------------------------------------------------------

LECTURAS: list[tuple[str, str, dict | None]] = [
    # (nombre de la foto, ruta con {ids}, parámetros)
    ("me", "/me", None),
    ("me-currencies", "/me/currencies", None),
    ("me-deletion", "/me/deletion", None),
    ("me-export", "/me/export", None),
    ("categories-expense", "/categories", {"kind": "expense"}),
    ("categories-income", "/categories", {"kind": "income"}),
    ("accounts", "/accounts", None),
    ("account-efectivo", "/accounts/{efectivo}", None),
    ("account-bcp", "/accounts/{bcp}", None),
    ("account-usd", "/accounts/{usd}", None),
    ("account-bcp-statements", "/accounts/{bcp}/statements", None),
    ("card", "/cards/{tarjeta}", None),
    ("loan", "/loans/{prestamo}", None),
    ("manual-accounts", "/manual-accounts", None),
    ("moves-2026-04", "/moves", {"month": "2026-04"}),
    ("moves-2026-05", "/moves", {"month": "2026-05"}),
    ("moves-2026-06", "/moves", {"month": "2026-06"}),
    ("moves-2026-03", "/moves", {"month": "2026-03"}),
    ("moves-junio-tarjeta", "/moves", {"month": "2026-06", "account_id": "{tarjeta}"}),
    ("moves-junio-super", "/moves", {"month": "2026-06", "category_id": "{supermercado}"}),
    ("moves-junio-busqueda", "/moves", {"month": "2026-06", "q": "cena"}),
    ("moves-junio-por-confirmar", "/moves", {"month": "2026-06", "pending": "true"}),
    ("moves-abril-etiqueta", "/moves", {"month": "2026-04", "tag_id": "{viaje}"}),
    ("move-super", "/moves/{super}", None),
    ("move-dividido", "/moves/{dividido}", None),
    ("move-dolares", "/moves/{dolares}", None),
    ("move-cuotas", "/moves/{cuotas}", None),
    ("move-pago-tarjeta", "/moves/{pago_tarjeta}", None),
    ("move-cambio", "/moves/{cambio}", None),
    ("move-diferido", "/moves/{diferido}", None),
    ("move-por-confirmar", "/moves/{por_confirmar}", None),
    ("move-sin-clasificar", "/moves/{sin_clasificar}", None),
    ("move-prestamo-luis", "/moves/{prestamo_luis}", None),
    ("move-compartido", "/moves/{compartido}", None),
    ("move-pago-mia", "/moves/{pago_mia}", None),
    ("unclassified", "/unclassified", None),
    ("partners", "/partners", None),
    ("partners-overview", "/partners/overview", None),
    ("partner-luis", "/partners/{luis}", None),
    ("partner-sandra", "/partners/{sandra}", None),
    ("partner-carla", "/partners/{carla}", None),
    ("partner-mia", "/partners/{mia}", None),
    ("activities-luis", "/activities", {"partner_id": "{luis}"}),
    ("pending", "/pending", None),
    ("recurring", "/recurring", None),
    ("recurring-pending", "/recurring/pending", None),
    ("recurring-internet", "/recurring/{internet}", None),
    ("recurring-gimnasio", "/recurring/{gimnasio}", None),
    ("tags", "/tags", None),
    ("budget-2026-06", "/budget", {"month": "2026-06"}),
    ("budget-2026-05", "/budget", {"month": "2026-05"}),
    ("budget-line-vivienda", "/budget/lines/{vivienda}", {"month": "2026-06"}),
    ("closing", "/closing", None),
    ("home", "/home", {"month": "2026-06"}),
    ("home-frequent", "/home/frequent", None),
    ("home-setup", "/home/setup", None),
    ("home-shared", "/home/shared", {"month": "2026-06"}),
    ("home-spending", "/home/spending", {"month": "2026-06"}),
    ("home-upcoming", "/home/upcoming", {"from": "2026-06-15", "to": "2026-07-31"}),
    ("reports-summary", "/reports/summary", {"month": "2026-05"}),
    ("reports-expenses-mes", "/reports/expenses", {"period": "2026-05"}),
    ("reports-expenses-anio", "/reports/expenses", {"period": "2026"}),
    ("reports-income", "/reports/income", {"period": "2026-05"}),
    ("reports-flow", "/reports/flow", {"period": "2026-06"}),
    ("reports-flow-moves", "/reports/flow/moves", {"period": "2026-06", "kind": "expense", "direction": "out"}),
    ("reports-tags", "/reports/tags", {"period": "2026"}),
    ("reports-net-worth", "/reports/net-worth", None),
    ("reports-people", "/reports/people", None),
]


# Lo que depende de datos de todos y no del reloj de pruebas: se deja fuera de la foto, con su motivo.
# Cada uno es algo que conviene ordenar en el backend (ver la bitácora del 13-dic).
FUERA: dict[str, tuple[str, str]] = {
    # De dónde sale el tipo de cambio: el último de toda la base, aunque sea de después de «hoy»
    "me-currencies": ("rate", "usa el último tipo de cambio cargado, sin mirar user_today()"),
}


def leer(g: Gabi, nombre: str, ruta: str, params: dict | None):
    url = ruta.format(**g.ids)
    q = {k: (v.format(**g.ids) if isinstance(v, str) else v) for k, v in (params or {}).items()}
    r = g.c.get(url, params=q)
    assert r.status_code == 200, f"{url}: {r.status_code} {r.text}"
    datos: Any = g.normalizar(r.json())   # una lista o un dict, según la pantalla
    if nombre in FUERA:
        campo, _ = FUERA[nombre]
        for fila in datos if isinstance(datos, list) else [datos]:
            fila[campo] = "<fuera de la foto>"
    return datos


@pytest.mark.parametrize(("nombre", "ruta", "params"), LECTURAS, ids=[n for n, _, _ in LECTURAS])
def test_lo_que_ve_gabi_no_cambia(gabi: Gabi, nombre: str, ruta: str, params: dict | None):
    actual = json.dumps(leer(gabi, nombre, ruta, params), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    foto = FOTOS / f"{nombre}.json"
    if ACTUALIZAR:
        FOTOS.mkdir(exist_ok=True)
        foto.write_text(actual, encoding="utf-8")
    assert foto.exists(), f"Falta la foto {foto.name}: PPM_GOLDEN=actualizar uv run pytest tests/test_golden_master.py"
    guardada = foto.read_text(encoding="utf-8")
    if actual != guardada:
        raise AssertionError(f"{ruta} ya no responde lo mismo ({foto.name}).\n" + diferencias(json.loads(guardada),
                                                                                        json.loads(actual)))


def diferencias(antes, ahora, donde: str = "", out: list[str] | None = None) -> str:
    """Las primeras diferencias, con su camino: «accounts.have[2].balance: '120.00' → '125.00'»."""
    out = [] if out is None else out
    if len(out) >= 15:
        return "\n".join(out)
    if isinstance(antes, dict) and isinstance(ahora, dict):
        for k in sorted(set(antes) | set(ahora)):
            if k not in ahora:
                out.append(f"{donde}.{k}: ya no viene")
            elif k not in antes:
                out.append(f"{donde}.{k}: nuevo")
            else:
                diferencias(antes[k], ahora[k], f"{donde}.{k}", out)
    elif isinstance(antes, list) and isinstance(ahora, list):
        if len(antes) != len(ahora):
            out.append(f"{donde}: {len(antes)} elementos → {len(ahora)}")
        for i, (a, b) in enumerate(zip(antes, ahora, strict=False)):
            diferencias(a, b, f"{donde}[{i}]", out)
    elif antes != ahora:
        out.append(f"{donde}: {antes!r} → {ahora!r}")
    return "\n".join(out)
