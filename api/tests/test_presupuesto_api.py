"""Presupuesto con tope y reparto (1-dic-2026): el plan desde un mes, lo planeado al lado de lo gastado,
qué cuenta como gastado (lo mismo que Reportes › Gastos; pagar la tarjeta no), el promedio que sugiere
cuánto poner y la edad del dinero."""

import datetime as dt
import random
from decimal import Decimal

import pytest

from app.budget import AgeOfMoney, add_months, age_of_money
from tests.test_movimientos_api import HOY, borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con

D = Decimal
ESTE = HOY.replace(day=1)
M1 = add_months(ESTE, -1)                 # el mes pasado
M2 = add_months(ESTE, -2)
M3 = add_months(ESTE, -3)
SIGUIENTE = add_months(ESTE, 1)


def ym(d: dt.date) -> str:
    return d.strftime("%Y-%m")


def day(m: dt.date, n: int = 15) -> str:
    return m.replace(day=min(n, HOY.day) if m == ESTE else n).isoformat()


class Pres(Con):
    """Ana, con sus cuentas, que además presupuesta."""

    def __init__(self) -> None:
        super().__init__()
        self.group = {g["name"]: g["id"] for g in self.c.get("/categories", params={"kind": "expense"}).json()["groups"]}

    def budget(self, month: dt.date | None = None) -> dict:
        r = self.c.get("/budget", params={"month": ym(month)} if month else {})
        assert r.status_code == 200, r.text
        return r.json()

    def save(self, amount: str, lines: dict[str, str], since: dt.date = ESTE, status: int = 200) -> dict:
        ids = {**self.cat, **self.group}
        r = self.c.put("/budget", json={"date_from": ym(since), "amount": amount,
                                        "lines": [{"account_id": ids[k], "amount": v} for k, v in lines.items()]})
        assert r.status_code == status, r.text
        return r.json()

    def spend(self, category: str, amount: str, date: str | None = None, account: int | None = None) -> dict:
        return self.register(kind="expense", account_id=account or self.bcp, amount=amount,
                             splits=[{"category_id": self.cat[category], "amount": amount}],
                             **({"date": date} if date else {}))

    def lines(self, name: str, month: dt.date = ESTE) -> list[dict]:
        r = self.c.get(f"/budget/lines/{({**self.cat, **self.group})[name]}", params={"month": ym(month)})
        assert r.status_code == 200, r.text
        return r.json()


def group(b: dict, name: str) -> dict:
    return next(g for g in b["groups"] if g["name"] == name)


def child(b: dict, g: str, name: str) -> dict:
    return next(c for c in group(b, g)["children"] if c["name"] == name)


@pytest.fixture
def ana() -> Pres:
    return Pres()


# --- Armar y ver el mes ---------------------------------------------------------------------------

def test_sin_presupuesto(ana: Pres):
    b = ana.budget()
    assert (b["started"], b["plan_from"], b["first"], b["amount"], b["to_save"]) == (False, None, None, "0.00", "0.00")
    assert group(b, "Comida y bebida")["planned"] is None
    assert b["age"] == {"days": None, "outflows": 0}


def test_el_mes_con_lo_planeado_y_lo_gastado(ana: Pres):
    b = ana.save("4000.00", {"Supermercado y mercado": "800.00", "Restaurantes y delivery": "300.00",
                             "Vivienda": "1300.00"})
    assert (b["started"], b["plan_from"], b["amount"], b["planned"], b["to_save"]) == (
        True, ESTE.isoformat(), "4000.00", "2400.00", "1600.00")
    ana.spend("Supermercado y mercado", "100.00", day(ESTE, 2))
    ana.spend("Restaurantes y delivery", "50.00", day(ESTE, 2))
    ana.spend("Alquiler", "1000.00", day(ESTE, 1))
    ana.spend("Cafés y bares", "20.00", day(ESTE, 1))      # Comida va por categoría y Cafés no tiene monto
    ana.spend("Taxi y apps", "30.00", day(ESTE, 1))        # Transporte no tiene monto
    b = ana.budget()
    assert (b["spent"], b["left"]) == ("1200.00", "2800.00")
    comida = group(b, "Comida y bebida")
    assert (comida["planned"], comida["spent"]) == (None, "170.00")
    assert (child(b, "Comida y bebida", "Supermercado y mercado")["planned"],
            child(b, "Comida y bebida", "Supermercado y mercado")["spent"]) == ("800.00", "100.00")
    assert child(b, "Comida y bebida", "Cafés y bares")["planned"] is None
    vivienda = group(b, "Vivienda")
    assert (vivienda["planned"], vivienda["spent"]) == ("1300.00", "1000.00")
    assert [(u["name"], u["group"], u["spent"]) for u in b["unplanned"]] == [
        ("Taxi y apps", "Transporte", "30.00"), ("Cafés y bares", "Comida y bebida", "20.00")]


def test_repartir_de_mas_se_guarda_y_lo_dice(ana: Pres):
    b = ana.save("1000.00", {"Vivienda": "1200.00"})
    assert b["to_save"] == "-200.00"


def test_un_grupo_entero_o_sus_categorias_no_las_dos(ana: Pres):
    r = ana.c.put("/budget", json={"date_from": ym(ESTE), "amount": "1000", "lines": [
        {"account_id": ana.group["Comida y bebida"], "amount": "500"},
        {"account_id": ana.cat["Supermercado y mercado"], "amount": "300"}]})
    assert r.status_code == 400
    assert "grupo entero o a sus categorías" in r.json()["detail"]
    assert ana.budget()["started"] is False                # no quedó nada a medias


def test_solo_categorias_de_gasto(ana: Pres):
    r = ana.c.put("/budget", json={"date_from": ym(ESTE), "amount": "1000",
                                   "lines": [{"account_id": ana.cat["Salario y facturas"], "amount": "500"}]})
    assert r.status_code == 400
    r = ana.c.put("/budget", json={"date_from": ym(ESTE), "amount": "1000",
                                   "lines": [{"account_id": ana.bcp, "amount": "500"}]})
    assert r.status_code == 400


def test_una_linea_en_cero_no_se_guarda_y_no_se_repite(ana: Pres):
    b = ana.save("500.00", {"Vivienda": "0", "Transporte": "100.00"})
    assert (group(b, "Vivienda")["planned"], group(b, "Transporte")["planned"]) == (None, "100.00")
    r = ana.c.put("/budget", json={"date_from": ym(ESTE), "amount": "500", "lines": [
        {"account_id": ana.group["Vivienda"], "amount": "10"}, {"account_id": ana.group["Vivienda"], "amount": "20"}]})
    assert r.status_code == 400


# --- Desde qué mes -------------------------------------------------------------------------------

def test_armarlo_antes_de_cobrar_y_desde_un_mes_que_viene(ana: Pres):
    b = ana.save("3500.00", {"Vivienda": "1300.00"}, since=SIGUIENTE)
    assert b["plan_from"] == SIGUIENTE.isoformat()
    este = ana.budget()
    assert (este["started"], este["plan_from"], este["first"]) == (True, None, SIGUIENTE.isoformat())
    assert ana.budget(add_months(SIGUIENTE, 5))["amount"] == "3500.00"          # se repite


def test_los_meses_que_pasaron_guardan_su_plan(ana: Pres):
    ana.save("3000.00", {"Vivienda": "1000.00"})
    ana.save("3500.00", {"Vivienda": "1200.00"}, since=SIGUIENTE)
    assert (ana.budget()["amount"], ana.budget(SIGUIENTE)["amount"]) == ("3000.00", "3500.00")
    ana.save("2000.00", {"Transporte": "100.00"})          # desde este mes: reemplaza el que venía
    sig = ana.budget(SIGUIENTE)
    assert (sig["amount"], sig["plan_from"], group(sig, "Vivienda")["planned"]) == ("2000.00", ESTE.isoformat(), None)
    r = ana.c.put("/budget", json={"date_from": ym(M1), "amount": "100", "lines": []})
    assert r.status_code == 400
    assert ana.budget(M1)["plan_from"] is None
    r = ana.c.put("/budget", json={"date_from": ym(add_months(ESTE, 13)), "amount": "100", "lines": []})
    assert r.status_code == 400


def test_borrar_el_presupuesto(ana: Pres):
    ana.save("3000.00", {"Vivienda": "1000.00"})
    ana.save("3500.00", {}, since=SIGUIENTE)
    ana.spend("Alquiler", "100.00")
    r = ana.c.delete("/budget")
    assert r.status_code == 200
    b = ana.budget()
    assert (b["started"], b["amount"], b["spent"]) == (False, "0.00", "100.00")
    assert ana.budget(SIGUIENTE)["started"] is False


# --- Qué cuenta como gastado -------------------------------------------------------------------

def test_pagar_la_tarjeta_no_cuenta_ni_como_gasto_ni_como_ahorro(ana: Pres):
    ana.save("1000.00", {"Hogar": "300.00"})
    card = ana.card()["account"]["id"]
    ana.spend("Hogar", "200.00", account=card)                                          # la compra sí
    ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount="200")   # pagarla no
    ana.register(kind="transfer", account_id=ana.bcp, to_account_id=ana.efectivo, amount="50")
    ana.register(kind="income", account_id=ana.bcp, amount="3000",
                 splits=[{"category_id": ana.cat["Salario y facturas"], "amount": "3000"}])
    b = ana.budget()
    assert (b["spent"], b["left"], b["to_save"]) == ("200.00", "800.00", "700.00")
    assert child(b, "Compras", "Hogar")["spent"] == "200.00"


def test_un_reembolso_resta_y_un_gasto_compartido_cuenta_tu_parte(ana: Pres):
    ana.spend("Electrónica", "500.00")
    ana.register(kind="refund", account_id=ana.bcp, amount="120",
                 splits=[{"category_id": ana.cat["Electrónica"], "amount": "120"}])
    luis = ana.c.post("/partners", json={"name": "Luis"}).json()["id"]
    pc = next(a["id"] for a in ana.c.get("/manual-accounts").json() if a["name"] == "Por cobrar")
    ana.register(kind="manual", lines=[
        {"account_id": ana.cat["Restaurantes y delivery"], "debit": "50"},
        {"account_id": pc, "debit": "50", "partner_id": luis},
        {"account_id": ana.bcp, "credit": "100"}])
    b = ana.budget()
    assert child(b, "Compras", "Electrónica")["spent"] == "380.00"
    assert child(b, "Comida y bebida", "Restaurantes y delivery")["spent"] == "50.00"
    assert b["spent"] == "430.00"


def test_lo_por_clasificar_todavia_no_cuenta(ana: Pres):
    suspense = next(a["id"] for a in ana.c.get("/manual-accounts").json() if a["name"] == "Por clasificar")
    ana.register(kind="manual", lines=[{"account_id": suspense, "debit": "80"}, {"account_id": ana.bcp, "credit": "80"}])
    b = ana.budget()
    assert (b["spent"], b["unclassified"]) == ("0.00", "80.00")


def test_lo_que_no_se_confirma_no_cuenta(ana: Pres):
    ana.register(kind="expense", account_id=ana.bcp, amount="70", pending=True,
                 splits=[{"category_id": ana.cat["Hogar"], "amount": "70"}])
    assert ana.budget()["spent"] == "0.00"


def test_suma_lo_mismo_que_reportes(ana: Pres):
    rnd = random.Random(20261201)
    card = ana.card()["account"]["id"]
    gastos = ["Supermercado y mercado", "Restaurantes y delivery", "Alquiler", "Taxi y apps", "Electrónica",
              "Streaming y suscripciones", "Combustible", "Intereses"]
    for _ in range(40):
        m = rnd.choice([M1, ESTE])
        amount = f"{rnd.randint(1, 40000) / 100:.2f}"
        op = rnd.choice(["spend", "card", "refund", "pay"])
        when = day(m, rnd.randint(1, 28))
        if op == "spend":
            ana.spend(rnd.choice(gastos), amount, when)
        elif op == "card":
            ana.spend(rnd.choice(gastos), amount, when, account=card)
        elif op == "refund":
            ana.register(kind="refund", account_id=ana.bcp, amount=amount, date=when,
                         splits=[{"category_id": ana.cat[rnd.choice(gastos)], "amount": amount}])
        else:
            ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount=amount, date=when)
    for m in (M1, ESTE):
        b = ana.budget(m)
        rep = ana.c.get("/reports/expenses", params={"period": ym(m)}).json()
        assert D(b["spent"]) == D(rep["total"])
        for g in rep["groups"]:
            assert D(group(b, g["name"])["spent"]) == D(g["amount"]), g["name"]


# --- El promedio -------------------------------------------------------------------------------

def test_el_promedio_de_los_tres_meses_completos_de_antes(ana: Pres):
    for m, v in ((M3, "900.00"), (M2, "600.00"), (M1, "300.00")):
        ana.spend("Supermercado y mercado", v, day(m))
    ana.spend("Alquiler", "1200.00", day(M1))
    ana.spend("Supermercado y mercado", "5000.00", day(ESTE, 1))       # este mes no cuenta, va por la mitad
    b = ana.budget()
    assert child(b, "Comida y bebida", "Supermercado y mercado")["average"] == "600.00"
    assert group(b, "Comida y bebida")["average"] == "600.00"
    assert group(b, "Vivienda")["average"] == "400.00"
    assert b["averages"] == {"first": M3.isoformat(), "last": M1.isoformat(), "months": 3, "total": "1000.00"}
    assert ana.budget(SIGUIENTE)["averages"] == b["averages"]          # armar el que viene mira los mismos


def test_con_menos_historia_divide_solo_entre_los_meses_que_llevas(ana: Pres):
    for account, amount, extra in ((ana.efectivo, "500", {}), (ana.bcp, "1000", {}), (ana.bbva, "200", {"rate": "3.70"})):
        r = ana.c.put(f"/accounts/{account}/opening", json={"amount": amount, "date": day(M1, 1), **extra})
        assert r.status_code == 200, r.text
    ana.spend("Supermercado y mercado", "300.00", day(M1))
    b = ana.budget()
    assert child(b, "Comida y bebida", "Supermercado y mercado")["average"] == "300.00"
    assert (b["averages"]["months"], b["averages"]["first"]) == (1, M1.isoformat())


# --- Los movimientos de una línea ----------------------------------------------------------------

def test_los_movimientos_de_una_linea_suman_lo_gastado(ana: Pres):
    ana.save("2000.00", {"Supermercado y mercado": "800.00", "Restaurantes y delivery": "300.00",
                         "Vivienda": "1000.00"})
    ana.spend("Supermercado y mercado", "100.00", day(ESTE, 1))
    ana.spend("Restaurantes y delivery", "40.00", day(ESTE, 1))
    ana.spend("Cafés y bares", "15.00", day(ESTE, 1))
    ana.spend("Alquiler", "900.00", day(ESTE, 1))
    ana.spend("Servicios", "60.00", day(ESTE, 1))
    ana.spend("Alquiler", "900.00", day(M1, 1))                        # otro mes
    comida = ana.lines("Comida y bebida")                              # repartido: solo las de monto
    assert sorted(x["category"] for x in comida) == ["Restaurantes y delivery", "Supermercado y mercado"]
    vivienda = ana.lines("Vivienda")                                   # el grupo entero
    assert sum(D(x["amount"]) for x in vivienda) == D(group(ana.budget(), "Vivienda")["spent"]) == D("960.00")
    cafes = ana.lines("Cafés y bares")                                 # una categoría sin plan
    assert [(x["category"], x["amount"]) for x in cafes] == [("Cafés y bares", "15.00")]


def test_cada_quien_ve_solo_su_presupuesto(ana: Pres):
    ana.save("3000.00", {"Vivienda": "1000.00"})
    otra = Pres()
    assert otra.budget()["started"] is False
    r = otra.c.get(f"/budget/lines/{ana.group['Vivienda']}", params={"month": ym(ESTE)})
    assert r.status_code == 404
    r = otra.c.put("/budget", json={"date_from": ym(ESTE), "amount": "100",
                                    "lines": [{"account_id": ana.group["Vivienda"], "amount": "10"}]})
    assert r.status_code == 404


# --- La edad del dinero (D9) ------------------------------------------------------------------

def _d(n: int) -> dt.date:
    return dt.date(2026, 1, 1) + dt.timedelta(days=n)


def test_edad_primero_en_entrar_primero_en_salir():
    flows = [(_d(0), D(1000)), (_d(10), D(-100))]
    assert age_of_money(flows, _d(30)) == AgeOfMoney(10, 1)
    # 950 a los 20 días: 900 llegaron el día 0 y 50 no tenían plata (edad cero)
    flows += [(_d(20), D(-950))]
    assert age_of_money(flows, _d(30)) == AgeOfMoney(14, 2)            # (10 + 18.95) / 2
    # Lo que llega primero cubre el hueco; lo demás espera su turno
    flows += [(_d(30), D(500)), (_d(40), D(-450))]
    assert age_of_money(flows, _d(40)).days == round((10 + D(900 * 20) / 950 + 10) / 3)
    assert age_of_money(flows, _d(25)) == AgeOfMoney(14, 2)             # al día 25 no se ve lo de después


def test_edad_promedia_los_ultimos_diez():
    flows = [(_d(0), D(10000))] + [(_d(k), D(-1)) for k in range(1, 13)]
    assert age_of_money(flows, _d(20)) == AgeOfMoney(round(sum(range(3, 13)) / 10), 10)


def test_edad_del_dinero_en_la_api_sin_presupuesto(ana: Pres):
    ana.spend("Supermercado y mercado", "100")                          # sale del saldo inicial (1 de enero)
    b = ana.budget()
    assert b["age"] == {"days": (HOY - dt.date(2026, 1, 1)).days, "outflows": 1}
    card = ana.card()["account"]["id"]
    ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount="10")   # entre cuentas: no cuenta
    assert ana.budget()["age"]["outflows"] == 1
