"""Ingresos y gastos diferidos: un gasto pagado por adelantado (o un ingreso cobrado por adelantado)
espera en «Pagos por adelantado» (o «Cobrado por adelantado») y cada parte pasa a su categoría al
llegar su fecha. Por días o por meses; cancelar lo que falta con lo que te devolvieron."""

import datetime as dt
from decimal import Decimal

import pytest

from app.accounts import AccountError
from app.moves import DeferralInput, _add_months, deferral_schedule
from tests.test_movimientos_api import HOY, MES, Ana, borrar_usuarios_de_prueba  # noqa: F401

INICIO = _add_months(HOY.replace(day=1), -2)          # hace dos meses, el día 1: ya contaron 3 partes


@pytest.fixture
def ana() -> Ana:
    return Ana()


def seguro(ana: Ana, **deferral) -> dict:
    return ana.register(kind="expense", account_id=ana.bcp, amount="1200.00", date=INICIO.isoformat(),
                        ref="SOAT y seguro", splits=[{"category_id": ana.cat["Seguro vehicular"], "amount": "1200.00"}],
                        deferral=deferral or {"method": "months", "months": 12})


def sistema(ana: Ana, kind: str) -> str:
    o = ana.c.get("/accounts").json()
    rows = [a for a in o["have"] + o["owe"] if a["kind"] == kind]
    return rows[0]["base_total"] if rows else "0.00"


# --- El calendario ------------------------------------------------------------------------------

def test_por_dias_cada_mes_segun_sus_dias():
    parts = deferral_schedule(Decimal("1200.00"), DeferralInput("days", end=dt.date(2027, 11, 15)), dt.date(2026, 11, 16))
    assert len(parts) == 13
    assert parts[0] == (dt.date(2026, 11, 16), 15, Decimal("49.32"))
    assert parts[1] == (dt.date(2026, 12, 1), 31, Decimal("101.92"))
    assert parts[3] == (dt.date(2027, 2, 1), 28, Decimal("92.05"))
    assert parts[-1][:2] == (dt.date(2027, 11, 1), 15)
    assert sum(a for _, _, a in parts) == Decimal("1200.00")           # la última cierra el redondeo


def test_por_meses_partes_iguales_el_mismo_dia():
    parts = deferral_schedule(Decimal("100.00"), DeferralInput("months", months=3), dt.date(2027, 1, 31))
    assert [(d, a) for d, _, a in parts] == [(dt.date(2027, 1, 31), Decimal("33.33")),
                                             (dt.date(2027, 2, 28), Decimal("33.33")),     # febrero es más corto
                                             (dt.date(2027, 3, 31), Decimal("33.34"))]


@pytest.mark.parametrize(("d", "message"), [
    (DeferralInput("days", end=dt.date(2026, 11, 16)), "un día después"),
    (DeferralInput("days", end=dt.date(2026, 11, 30)), "más de un mes"),
    (DeferralInput("days", end=dt.date(2032, 1, 1)), "cinco años"),
    (DeferralInput("months", months=1), "2 a 60"),
])
def test_un_reparto_que_no_se_puede(d: DeferralInput, message: str):
    with pytest.raises(AccountError, match=message):
        deferral_schedule(Decimal("100.00"), d, dt.date(2026, 11, 16))


# --- Un gasto pagado por adelantado ------------------------------------------------------------

def test_el_gasto_espera_y_cada_parte_cuenta_en_su_mes(ana: Ana):
    d = seguro(ana)
    assert d["summary"]["kind"] == "transfer"                       # de BCP a «Pagos por adelantado»
    assert ana.balance(ana.bcp) == "-200.00"
    f = d["deferral"]
    assert (f["kind"], f["method"], f["months"], f["amount"], f["category"]["name"]) == \
        ("expense", "months", 12, "1200.00", "Seguro vehicular")
    assert [p["date"] for p in f["parts"][:3]] == [INICIO.isoformat(), _add_months(INICIO, 1).isoformat(),
                                                   _add_months(INICIO, 2).isoformat()]
    assert [p["posted"] for p in f["parts"]] == [True] * 3 + [False] * 9
    assert f["remaining"] == "900.00" and sistema(ana, "prepaid") == "900.00"

    # La parte de este mes es un gasto de su categoría, desde «Pagos por adelantado»
    mes = ana.c.get("/moves", params={"month": MES}).json()
    parte = next(m for day in mes["days"] for m in day["moves"] if (m["ref"], m["part"], m["parts"]) == ("SOAT y seguro", 3, 12))
    assert (parte["kind"], parte["base"], parte["account"]) == ("expense", "100.00", "Pagos por adelantado")
    assert mes["expense_total"] == "100.00"
    r = ana.c.get("/reports/expenses", params={"period": MES}).json()
    assert r["total"] == "100.00"

    p = ana.c.get(f"/moves/{parte['id']}").json()
    assert p["deferral_of"] == {"move_id": d["summary"]["id"], "ref": "SOAT y seguro", "sequence": 3, "parts": 12}


def editar(ana: Ana, move: int, estado: int = 200, **cambio) -> dict:
    """Como lo manda el formulario: todo el movimiento, con su reparto."""
    f = ana.c.get(f"/moves/{move}").json()
    d, s = f["deferral"], f["summary"]
    amount = cambio.pop("amount", d["paid"])
    category = cambio.pop("category_id", d["category"]["id"])
    body = {"kind": d["kind"], "account_id": d["account_id"], "amount": amount, "date": s["date"], "ref": s["ref"], "rate": d["rate"],
            "splits": [{"category_id": category, "amount": amount}],
            "deferral": {k: d[k] for k in ("method", "start", "end", "months")}, **cambio}
    r = ana.c.put(f"/moves/{move}", json=body)
    assert r.status_code == estado, r.text
    return r.json()


def test_una_parte_no_se_edita_ni_se_borra_sola(ana: Ana):
    d = seguro(ana)
    parte = d["deferral"]["parts"][0]["move_id"]
    body = {"kind": "expense", "account_id": ana.bcp, "amount": "10",
            "splits": [{"category_id": ana.cat["Seguro vehicular"], "amount": "10"}]}
    r = ana.c.put(f"/moves/{parte}", json=body)
    assert r.status_code == 400 and "edita el movimiento original" in r.json()["detail"]
    r = ana.c.delete(f"/moves/{parte}")
    assert r.status_code == 400 and "no se borra sola" in r.json()["detail"]
    r = ana.c.post(f"/moves/{parte}/state", json={"pending": True})
    assert r.status_code == 400


# --- Editar el original ------------------------------------------------------------------------

def partes(d: dict) -> list[tuple[str, str, bool]]:
    return [(p["date"], p["amount"], p["posted"]) for p in d["deferral"]["parts"]]


def test_editar_el_monto_y_la_categoria_rehace_las_partes_en_su_sitio(ana: Ana):
    d = seguro(ana)
    move, ids = d["summary"]["id"], [p["move_id"] for p in d["deferral"]["parts"][:3]]
    lucho = ana.c.post("/partners", json={"name": "Lucho"}).json()["id"]
    assert ana.c.put(f"/moves/{ids[0]}/with-partner", json={"partner_id": lucho}).status_code == 200
    d = editar(ana, move, amount="2400.00", category_id=ana.cat["Hogar"], ref="Seguro del año", account_id=ana.efectivo)
    f = d["deferral"]
    assert [p["move_id"] for p in f["parts"][:3]] == ids and f["remaining"] == "1800.00"     # las mismas partes, con otro monto
    assert {p["amount"] for p in f["parts"]} == {"200.00"} and f["category"]["name"] == "Hogar"
    assert ana.balance(ana.bcp) == "1000.00" and sistema(ana, "prepaid") == "1800.00"
    parte = ana.c.get(f"/moves/{ids[0]}").json()
    assert (parte["summary"]["ref"], parte["summary"]["amount"], parte["splits"][0]["category"]["name"]) == \
        ("Seguro del año", "200.00", "Hogar")
    assert parte["with_partner"] == "Lucho"                      # lo que le pusiste a la parte se queda
    assert ana.c.get("/reports/expenses", params={"period": MES}).json()["total"] == "200.00"


def test_editar_cuanto_cubre(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    # En 2 partes en vez de 12: la tercera, que ya había contado, se va
    d = editar(ana, move, deferral={"method": "months", "start": INICIO.isoformat(), "months": 2})
    assert partes(d) == [(INICIO.isoformat(), "600.00", True), (_add_months(INICIO, 1).isoformat(), "600.00", True)]
    assert sistema(ana, "prepaid") == "0.00"
    # Desde este mes y por días: lo de antes deja de contar
    start, end = HOY.replace(day=1), _add_months(HOY.replace(day=1), 12) - dt.timedelta(days=1)
    d = editar(ana, move, deferral={"method": "days", "start": start.isoformat(), "end": end.isoformat()})
    assert len(d["deferral"]["parts"]) == 12 and [p[2] for p in partes(d)] == [True] + [False] * 11
    assert sum(Decimal(p[1]) for p in partes(d)) == Decimal("1200.00")
    mes_pasado = (HOY.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    assert ana.c.get("/reports/expenses", params={"period": mes_pasado}).json()["total"] == "0.00"
    # Y alargarlo otra vez trae las que ya tocaban
    d = editar(ana, move, deferral={"method": "months", "start": INICIO.isoformat(), "months": 12})
    assert [p[2] for p in partes(d)] == [True] * 3 + [False] * 9 and d["deferral"]["remaining"] == "900.00"


def test_sin_mandar_el_reparto_sigue_como_estaba_y_con_null_se_quita(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    body = {"kind": "expense", "account_id": ana.bcp, "amount": "600.00", "date": INICIO.isoformat(), "ref": "SOAT",
            "splits": [{"category_id": ana.cat["Seguro vehicular"], "amount": "600.00"}]}
    r = ana.c.put(f"/moves/{move}", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert {p[1] for p in partes(d)} == {"50.00"}
    d = ana.c.put(f"/moves/{move}", json={**body, "deferral": None}).json()
    assert d["deferral"] is None and d["summary"]["kind"] == "expense" and ana.balance(ana.bcp) == "400.00"
    assert ana.c.get("/reports/expenses", params={"period": MES}).json()["total"] == "0.00"     # todo contó el día del pago
    # Y uno normal se puede repartir al editarlo
    d = ana.c.put(f"/moves/{move}", json={**body, "deferral": {"method": "months", "months": 6}}).json()
    assert [p[2] for p in partes(d)] == [True] * 3 + [False] * 3 and d["deferral"]["remaining"] == "300.00"


def test_con_una_parte_en_un_mes_cerrado_solo_lo_que_no_la_mueve(ana: Ana):
    """Pagado este mes, cubre desde hace dos: el mes pasado está cerrado y el pago no."""
    move = ana.register(kind="expense", account_id=ana.bcp, amount="1200.00", date=HOY.isoformat(), ref="Seguro",
                        splits=[{"category_id": ana.cat["Seguro vehicular"], "amount": "1200.00"}],
                        deferral={"method": "months", "months": 12, "start": INICIO.isoformat()})["summary"]["id"]
    lock = HOY.replace(day=1) - dt.timedelta(days=1)
    assert ana.c.put("/closing", json={"lock_date": lock.isoformat()}).status_code == 200
    antes = ana.c.get(f"/moves/{move}").json()
    for cambio in ({"amount": "1300.00"}, {"category_id": ana.cat["Hogar"]}, {"deferral": None},
                   {"deferral": {"method": "months", "start": INICIO.isoformat(), "months": 10}}):
        assert "ya está en un mes cerrado" in editar(ana, move, 400, **cambio)["detail"]
    assert ana.c.get(f"/moves/{move}").json() == antes                                         # no quedó nada a medias
    d = editar(ana, move, account_id=ana.efectivo, ref="Seguro del auto")
    assert partes(d) == partes(antes) and ana.balance(ana.bcp) == "1000.00" and d["summary"]["ref"] == "Seguro del auto"


def test_con_lo_que_faltaba_cancelado(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    r = ana.c.post(f"/moves/{move}/deferral/cancel", json={"refund": "600", "account_id": ana.bcp})
    assert r.status_code == 200, r.text
    assert "deshaz la cancelación" in editar(ana, move, 400, amount="1300.00")["detail"]
    d = editar(ana, move, ref="SOAT 2026")
    assert d["summary"]["ref"] == "SOAT 2026" and d["deferral"]["canceled"]["refund"] == "600.00"


def test_editar_un_cobro_y_uno_en_dolares(ana: Ana):
    usd, ingreso = ana.bbva, ana.cat["Salario y facturas"]
    d = ana.register(kind="income", account_id=usd, amount="300", rate="3.70", date=INICIO.isoformat(), ref="Proyecto",
                     splits=[{"category_id": ingreso, "amount": "300"}], deferral={"method": "months", "months": 3})
    move, f = d["summary"]["id"], d["deferral"]
    assert (f["account_id"], f["paid"], f["currency"], Decimal(f["rate"]), f["amount"]) == (usd, "300.00", "USD", Decimal("3.7"), "1110.00")
    assert partes(editar(ana, move, ref="Otro nombre")) == partes(d)
    d = editar(ana, move, amount="150.00")
    assert {p[1] for p in partes(d)} == {"185.00"} and sistema(ana, "unearned") == "0.00"
    assert ana.c.get(f"/moves/{d['deferral']['parts'][0]['move_id']}").json()["summary"]["kind"] == "income"
    # De ingreso a gasto: las partes cambian de lado
    gasto = ana.cat["Seguro vehicular"]
    d = editar(ana, move, kind="expense", category_id=gasto, account_id=ana.bcp, rate=None)
    assert d["deferral"]["kind"] == "expense" and {p[1] for p in partes(d)} == {"50.00"}
    assert ana.c.get("/reports/expenses", params={"period": MES}).json()["total"] == "50.00"


def test_al_pasarlo_a_una_fecha_futura_espera_sin_partes(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    luego = HOY + dt.timedelta(days=5)
    d = editar(ana, move, date=luego.isoformat())
    assert not d["summary"]["posted"] and not any(p[2] for p in partes(d)) and ana.balance(ana.bcp) == "1000.00"
    d = editar(ana, move, date=INICIO.isoformat())
    assert d["summary"]["posted"] and d["deferral"]["remaining"] == "900.00"


def test_lo_adjunto_a_una_parte_que_se_va_queda_en_el_original(ana: Ana):
    d = seguro(ana)
    move, ultima = d["summary"]["id"], d["deferral"]["parts"][2]["move_id"]
    pdf = b"%PDF-1.7\n" + b"poliza" * 50
    r = ana.c.post(f"/moves/{ultima}/attachments", files={"file": ("poliza.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    editar(ana, move, deferral={"method": "months", "start": INICIO.isoformat(), "months": 2})
    assert [a["name"] for a in ana.c.get(f"/moves/{move}/attachments").json()] == ["poliza.pdf"]


def test_cancelar_lo_que_falta_con_lo_que_devolvieron_y_deshacer(ana: Ana):
    d = seguro(ana)
    move = d["summary"]["id"]
    r = ana.c.post(f"/moves/{move}/deferral/cancel", json={"refund": "1000", "account_id": ana.bcp})
    assert r.status_code == 400 and "más de lo que falta" in r.json()["detail"]

    r = ana.c.post(f"/moves/{move}/deferral/cancel", json={"refund": "600", "account_id": ana.bcp})
    assert r.status_code == 200, r.text
    f = r.json()["deferral"]
    assert f["remaining"] == "0.00" and sum(p["canceled"] for p in f["parts"]) == 9
    c = f["canceled"]
    assert (c["date"], c["refund"], c["account"], c["rest"]) == (HOY.isoformat(), "600.00", "BCP", "300.00")
    assert ana.balance(ana.bcp) == "400.00" and sistema(ana, "prepaid") == "0.00"
    # Los 300 que no volvieron cuentan como gasto hoy
    assert ana.c.get("/reports/expenses", params={"period": MES}).json()["total"] == "400.00"
    assert ana.c.get(f"/moves/{c['move_id']}").json()["deferral_of"]["sequence"] is None
    r = ana.c.post(f"/moves/{move}/deferral/cancel", json={})
    assert r.status_code == 400 and "Ya cancelaste" in r.json()["detail"]

    # Deshacer: borrar la cancelación devuelve las partes
    assert ana.c.delete(f"/moves/{c['move_id']}").status_code == 204
    f = ana.c.get(f"/moves/{move}").json()["deferral"]
    assert f["canceled"] is None and f["remaining"] == "900.00" and not any(p["canceled"] for p in f["parts"])
    assert ana.balance(ana.bcp) == "-200.00"


def test_cancelar_sin_que_devuelvan_nada_es_gasto_de_hoy(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    r = ana.c.post(f"/moves/{move}/deferral/cancel", json={})
    assert r.status_code == 200, r.text
    c = r.json()["deferral"]["canceled"]
    assert (c["refund"], c["account"], c["rest"]) == ("0.00", None, "900.00")
    s = ana.c.get(f"/moves/{c['move_id']}").json()["summary"]
    assert (s["kind"], s["base"]) == ("expense", "900.00")


def test_borrar_el_original_se_lleva_todo(ana: Ana):
    move = seguro(ana)["summary"]["id"]
    ana.c.post(f"/moves/{move}/deferral/cancel", json={"refund": "100", "account_id": ana.bcp})
    assert ana.c.delete(f"/moves/{move}").status_code == 204
    assert ana.balance(ana.bcp) == "1000.00" and sistema(ana, "prepaid") == "0.00"
    assert ana.c.get("/reports/expenses", params={"period": MES}).json()["total"] == "0.00"


def test_por_dias_desde_la_api(ana: Ana):
    end = _add_months(INICIO, 12) - dt.timedelta(days=1)
    f = seguro(ana, method="days", end=end.isoformat())["deferral"]
    assert (f["method"], f["end"], f["months"]) == ("days", end.isoformat(), None)
    assert len(f["parts"]) == 12 and all(p["days"] for p in f["parts"])
    assert sum(Decimal(p["amount"]) for p in f["parts"]) == Decimal("1200.00")
    assert [p["posted"] for p in f["parts"][:4]] == [True, True, True, False]


# --- Un ingreso cobrado por adelantado ---------------------------------------------------------

def test_el_adelanto_es_lo_que_debes_hasta_ganarlo(ana: Ana):
    d = ana.register(kind="income", account_id=ana.bcp, amount="3000.00", date=INICIO.isoformat(), ref="Adelanto web",
                     splits=[{"category_id": ana.cat["Salario y facturas"], "amount": "3000.00"}],
                     deferral={"method": "months", "months": 6})
    assert ana.balance(ana.bcp) == "4000.00"
    assert d["deferral"]["remaining"] == "1500.00" and sistema(ana, "unearned") == "-1500.00"
    o = ana.c.get("/accounts").json()
    assert any(a["kind"] == "unearned" for a in o["owe"])          # algo que debes, en el patrimonio
    assert ana.c.get("/reports/income", params={"period": MES}).json()["total"] == "500.00"

    r = ana.c.post(f"/moves/{d['summary']['id']}/deferral/cancel", json={"refund": "1000", "account_id": ana.bcp})
    c = r.json()["deferral"]["canceled"]
    assert (c["refund"], c["rest"]) == ("1000.00", "500.00")        # devolviste 1000; 500 los ganaste hoy
    assert ana.balance(ana.bcp) == "3000.00" and sistema(ana, "unearned") == "0.00"
    assert ana.c.get("/reports/income", params={"period": MES}).json()["total"] == "1000.00"


# --- Lo que no va -------------------------------------------------------------------------------

def test_no_cubre_desde_un_dia_cerrado(ana: Ana):
    lock = HOY.replace(day=1) - dt.timedelta(days=1)                 # cerrado hasta el fin del mes pasado
    assert ana.c.put("/closing", json={"lock_date": lock.isoformat()}).status_code == 200
    body = {"kind": "expense", "account_id": ana.bcp, "amount": "1200", "date": HOY.isoformat(),
            "splits": [{"category_id": ana.cat["Seguro vehicular"], "amount": "1200"}]}
    r = ana.c.post("/moves", json={**body, "deferral": {"method": "months", "months": 12, "start": lock.isoformat()}})
    assert r.status_code == 400 and "cerrado hasta el" in r.json()["detail"], r.text
    assert ana.balance(ana.bcp) == "1000.00"                          # no se guardó nada
    start = lock + dt.timedelta(days=1)                               # el primer día abierto, sí
    r = ana.c.post("/moves", json={**body, "deferral": {"method": "months", "months": 12, "start": start.isoformat()}})
    assert r.status_code in (200, 201), r.text
    assert all(p["posted"] for p in r.json()["deferral"]["parts"] if p["date"] <= HOY.isoformat())


def test_lo_que_no_se_reparte(ana: Ana):
    cat = ana.cat["Seguro vehicular"]
    every = {"method": "months", "months": 3}
    for body, message in [
        ({"splits": [{"category_id": cat, "amount": "50"}, {"category_id": ana.cat["Hogar"], "amount": "50"}]},
         "una sola categoría"),
        ({"later": True, "splits": []}, "Lo clasifico después"),
        ({"deferral": {"method": "months", "months": 61}}, None),
    ]:
        r = ana.c.post("/moves", json={"kind": "expense", "account_id": ana.bcp, "amount": "100",
                                       "splits": [{"category_id": cat, "amount": "100"}], "deferral": every, **body})
        assert r.status_code in (400, 422), r.text
        if message:
            assert message in r.json()["detail"]
    r = ana.c.post("/moves", json={"kind": "transfer", "account_id": ana.bcp, "to_account_id": ana.efectivo,
                                   "amount": "100", "deferral": every})
    assert r.status_code == 400 and "solo en un gasto o un ingreso" in r.json()["detail"]
