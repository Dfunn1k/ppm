"""El catálogo de widgets del Inicio (boceto Caso33): los widgets nuevos se guardan como los de
siempre, y el gasto del mes se compara contra el mes anterior hasta el mismo día."""

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
import pytest

from tests.conftest import owner_url
from tests.test_movimientos_api import Ana

HOY = datetime.now(ZoneInfo("America/Lima")).date()
MES = HOY.strftime("%Y-%m")
ANTES = (HOY.replace(day=1) - timedelta(days=1)).replace(day=1)   # el 1 del mes anterior


@pytest.fixture(autouse=True)
def borrar_usuarios_de_prueba():
    yield
    with psycopg.connect(owner_url()) as c:
        c.execute("DELETE FROM res_users WHERE login LIKE '%@prueba.ppm'")


@pytest.fixture
def ana() -> Ana:
    return Ana()


def gasto(ana: Ana, categoria: str, monto: str, dia: date):
    return ana.register(kind="expense", account_id=ana.bcp, amount=monto, date=dia.isoformat(),
                        splits=[{"category_id": ana.cat[categoria], "amount": monto}])


def test_los_widgets_del_catalogo_se_guardan_con_sus_tamanos(ana: Ana):
    propio = [{"id": "cards", "size": "l"}, {"id": "perday", "size": "s"}, {"id": "age", "size": "s"},
              {"id": "networth", "size": "m"}, {"id": "pending", "size": "m"}]
    assert ana.c.patch("/me", json={"home_layout": propio}).json()["home_layout"] == propio
    r = ana.c.patch("/me", json={"home_layout": [{"id": "unclassified", "size": "m"}]})
    assert (r.status_code, r.json()["detail"]) == (400, "El widget «unclassified» no viene en ese tamaño")
    r = ana.c.patch("/me", json={"home_layout": [{"id": "where", "size": "l"}]})
    assert r.status_code == 400
    # El panorámico (boceto Caso38): solo en los que tienen grande
    assert ana.c.patch("/me", json={"home_layout": [{"id": "networth", "size": "xl"}]}).json()["home_layout"] == [
        {"id": "networth", "size": "xl"}]
    # Pendientes en chico (boceto Caso39, tanda 1): cuántos hay y lo más urgente
    assert ana.c.patch("/me", json={"home_layout": [{"id": "pending", "size": "s"}]}).json()["home_layout"] == [
        {"id": "pending", "size": "s"}]
    r = ana.c.patch("/me", json={"home_layout": [{"id": "age", "size": "xl"}]})
    assert (r.status_code, r.json()["detail"]) == (400, "El widget «age» no viene en ese tamaño")
    # El Inicio de siempre no cambia: los nuevos se agregan desde la galería
    assert [w["id"] for w in ana.c.patch("/me", json={"home_layout_reset": True}).json()["home_layout"]] == [
        "pending", "saved", "budget", "spending", "accounts", "recent"]


def test_el_mes_contra_el_anterior_hasta_el_mismo_dia(ana: Ana):
    ultimo = ANTES.replace(day=calendar.monthrange(ANTES.year, ANTES.month)[1])
    gasto(ana, "Alquiler", "1000", HOY.replace(day=1))
    gasto(ana, "Supermercado y mercado", "120", HOY)
    gasto(ana, "Alquiler", "900", ANTES)                       # el 1 del mes anterior: siempre cuenta
    gasto(ana, "Restaurantes y delivery", "60", ultimo)        # su último día: solo si hoy es ese día o después
    s = ana.c.get("/home/spending", params={"month": MES}).json()
    cuenta_ultimo = HOY.day >= ultimo.day
    assert s["through"] == HOY.isoformat()
    assert Decimal(s["expense"]) == Decimal("1120")
    assert Decimal(s["previous"]) == Decimal("900") + (Decimal("60") if cuenta_ultimo else 0)
    grupos = {g["name"]: (Decimal(g["amount"]), Decimal(g["previous"])) for g in s["groups"]}
    assert grupos["Vivienda"] == (Decimal("1000"), Decimal("900"))
    assert grupos["Comida y bebida"] == (Decimal("120"), Decimal("60") if cuenta_ultimo else Decimal("0"))
    # Un día por cada día del mes hasta hoy, con lo gastado
    assert [d["date"] for d in s["days"]] == [(HOY.replace(day=1) + timedelta(days=i)).isoformat() for i in range(HOY.day)]
    por_dia = {d["date"]: Decimal(d["amount"]) for d in s["days"]}
    assert sum(por_dia.values()) == Decimal("1120")
    assert por_dia[HOY.isoformat()] == (Decimal("1120") if HOY.day == 1 else Decimal("120"))


def test_un_mes_que_ya_paso_se_compara_entero(ana: Ana):
    ultimo = ANTES.replace(day=calendar.monthrange(ANTES.year, ANTES.month)[1])
    gasto(ana, "Alquiler", "900", ANTES)
    gasto(ana, "Restaurantes y delivery", "60", ultimo)
    s = ana.c.get("/home/spending", params={"month": ANTES.strftime("%Y-%m")}).json()
    assert (s["through"], Decimal(s["expense"]), Decimal(s["previous"])) == (None, Decimal("960"), Decimal("0"))
    assert len(s["days"]) == ultimo.day
    assert ana.c.get("/home/spending", params={"month": "2026-1"}).status_code == 422
