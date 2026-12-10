"""Los widgets del Inicio que piden una consulta nueva (boceto Caso33, tanda 3): Lo que viene (y el
Calendario), Registrar rápido y Lo compartido."""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_personas_api import Con
from tests.test_recurrentes_api import new_loan

HOY = datetime.now(ZoneInfo("America/Lima")).date()
MES = HOY.strftime("%Y-%m")


@pytest.fixture
def ana() -> Con:
    return Con()


def gasto(ana: Con, ref: str, monto: str, dia, categoria="Restaurantes y delivery", cuenta=None):
    return ana.register(kind="expense", account_id=cuenta or ana.efectivo, amount=monto, ref=ref, date=dia.isoformat(),
                        splits=[{"category_id": ana.cat[categoria], "amount": monto}])


def test_lo_que_viene_junta_recurrentes_prestamos_y_personas_por_fecha(ana: Con):
    en5 = HOY + timedelta(days=5)
    r = ana.c.post("/recurring", json={
        "move": {"kind": "expense", "account_id": ana.bcp, "amount": "44.90", "ref": "Netflix",
                 "splits": [{"category_id": ana.cat["Software y apps"], "amount": "44.90"}]},
        "rule": {"interval": "month", "start": en5.isoformat()}, "mode": "reminder"})
    assert r.status_code == 201, r.text
    loan = new_loan(ana)
    luis = ana.person("Luis Pérez")
    m = ana.register(kind="lend", account_id=ana.bcp, amount="400.00", partner_id=luis)
    line = next(x for x in ana.c.get(f"/moves/{m['summary']['id']}").json()["lines"] if x["partner_id"])
    en9 = HOY + timedelta(days=9)
    assert ana.c.put(f"/move-lines/{line['line_id']}/maturity", json={"date": en9.isoformat()}).status_code == 204

    u = ana.c.get("/home/upcoming", params={"from": HOY.isoformat(), "to": (HOY + timedelta(days=40)).isoformat()}).json()
    assert u["currency"] == "PEN"
    items = u["items"]
    assert [i["date"] for i in items] == sorted(i["date"] for i in items)
    netflix = [i for i in items if i["name"] == "Netflix"]
    assert netflix[0] == {**netflix[0], "kind": "recurring", "date": en5.isoformat(), "amount": "-44.90", "base": "-44.90"}
    assert any(i["kind"] == "loan" and i["account_id"] == loan and Decimal(i["amount"]) < 0 for i in items)
    luis_paga = next(i for i in items if i["kind"] == "partner")
    assert (luis_paga["partner_id"], luis_paga["date"], luis_paga["amount"]) == (luis, en9.isoformat(), "400.00")
    # Lo que ya pasó no viene: el rango empieza hoy
    antes = ana.c.get("/home/upcoming", params={"from": (HOY - timedelta(days=20)).isoformat(), "to": HOY.isoformat()}).json()
    assert all(i["date"] >= HOY.isoformat() for i in antes["items"])
    r = ana.c.get("/home/upcoming", params={"from": HOY.isoformat(), "to": (HOY + timedelta(days=90)).isoformat()})
    assert r.status_code == 400


def test_registrar_rapido_trae_tus_gastos_de_siempre(ana: Con):
    for d, monto in ((1, "15.00"), (3, "15.00"), (8, "15.00"), (20, "18.00")):
        gasto(ana, "Menú", monto, HOY - timedelta(days=d))
    for d, monto in ((2, "12.00"), (4, "9.50"), (6, "14.00")):
        gasto(ana, "Taxi", monto, HOY - timedelta(days=d), "Taxi y apps")
    gasto(ana, "Café", "9.50", HOY - timedelta(days=1))                     # solo 2 veces: no cuenta
    gasto(ana, "Café", "9.50", HOY - timedelta(days=2))
    gasto(ana, "Menú", "15.00", HOY - timedelta(days=120))                  # hace más de 90 días: no cuenta
    f = ana.c.get("/home/frequent").json()
    assert [(x["ref"], x["count"], x["amount"]) for x in f] == [("Menú", 4, "15.00"), ("Taxi", 3, None)]
    assert (f[0]["category"], f[0]["account_id"], f[0]["currency"]) == ("Restaurantes y delivery", ana.efectivo, "PEN")


def test_lo_compartido_del_mes_y_tu_parte(ana: Con):
    luis, rosa = ana.person("Luis Pérez"), ana.person("Rosa Díaz")
    ana.register(kind="expense", account_id=ana.bcp, amount="120.00", ref="Pollada", date=HOY.isoformat(),
                 splits=[{"category_id": ana.cat["Restaurantes y delivery"], "amount": "40.00"},
                         {"partner_id": luis, "amount": "40.00"}, {"partner_id": rosa, "amount": "40.00"}])
    ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=rosa)
    gasto(ana, "Menú", "15.00", HOY)                                        # sin nadie más: no es compartido
    s = ana.c.get("/home/shared", params={"month": MES}).json()
    assert (s["mine"], s["total"], s["owed"], s["owe"]) == ("40.00", "120.00", "40.00", "0.00")
    assert [(x["ref"], x["people"], x["mine"]) for x in s["moves"]] == [("Pollada", ["Luis Pérez", "Rosa Díaz"], "40.00")]


def test_los_widgets_nuevos_se_guardan(ana: Con):
    propio = [{"id": "upcoming", "size": "l"}, {"id": "calendar", "size": "m"}, {"id": "quick", "size": "s"},
              {"id": "shared", "size": "m"}]
    assert ana.c.patch("/me", json={"home_layout": propio}).json()["home_layout"] == propio
    assert ana.c.patch("/me", json={"home_layout": [{"id": "calendar", "size": "s"}]}).status_code == 400
