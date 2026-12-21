"""El pago dirigido a las cuotas (0054, boceto Caso44): un pago a la tarjeta para una compra en cuotas
sin interés. Lo que falta facturar baja, lo que toca pagar no cambia, el cronograma de la compra (y
lo que te debe la otra persona) se queda, y borrar el pago lo deshace."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.accounts import AccountError
from app.moves import split_prepayment
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import DESPUES, Con, status

D = Decimal
COCINA = [(1, D("241.71")), (2, D("241.71")), (3, D("241.71")), (4, D("241.71")), (5, D("241.71")), (6, D("241.68"))]


# El reparto, sin base de datos

def test_adelanta_las_proximas():
    assert split_prepayment(COCINA, D("580.00"), "next") == [(1, D("241.71")), (2, D("241.71")), (3, D("96.58"))]


def test_menos_cuotas_tapa_desde_la_ultima():
    assert split_prepayment(COCINA, D("580.00"), "fewer") == [(4, D("96.61")), (5, D("241.71")), (6, D("241.68"))]


def test_cuotas_mas_chicas_quedan_parejas():
    cut = dict(split_prepayment(COCINA, D("580.00"), "smaller"))
    left = [x - cut.get(seq, D(0)) for seq, x in COCINA]
    assert left == [D("145.04")] * 5 + [D("145.03")]


def test_cuotas_mas_chicas_baja_primero_las_mas_altas():
    # Tras un adelanto, la 1 y la 2 ya no se cobran y la 3 quedó en 145.13: se bajan las demás a ese nivel
    open_ = [(3, D("145.13")), (4, D("241.71")), (5, D("241.71")), (6, D("241.68"))]
    cut = dict(split_prepayment(open_, D("100.00"), "smaller"))
    assert 3 not in cut and sum(cut.values()) == D("100.00")
    left = sorted(x - cut.get(seq, D(0)) for seq, x in open_)
    assert left[0] == D("145.13") and max(left) - min(left[1:]) <= D("0.01")


@pytest.mark.parametrize("amount", ["0.00", "1450.24"])
def test_el_pago_va_dentro_de_lo_que_falta(amount):
    with pytest.raises(AccountError, match="El pago va de más de 0 hasta lo que falta facturar"):
        split_prepayment(COCINA, D(amount), "next")


cuotas = st.lists(st.decimals(min_value=D("0.01"), max_value=D("5000"), places=2), min_size=1, max_size=24)


@given(cuotas, st.data(), st.sampled_from(["next", "fewer", "smaller"]))
def test_el_reparto_suma_el_pago_y_no_pasa_de_ninguna_cuota(values, data, mode):
    open_ = list(enumerate(values, start=1))
    total = sum(values, D(0))
    amount = data.draw(st.decimals(min_value=D("0.01"), max_value=total, places=2))
    cut = split_prepayment(open_, amount, mode)
    assert sum((c for _, c in cut), D(0)) == amount
    have = dict(open_)
    assert all(D(0) < c <= have[seq] and c == c.quantize(D("0.01")) for seq, c in cut)


# Por la API

@pytest.fixture
def ana() -> Con:
    return Con()


def cocina(ana: Con) -> tuple[int, int, dict]:
    """La cocina de Mamá con la tarjeta: S/ 1,450.23 en 6 cuotas sin interés, ninguna facturada."""
    card = ana.card(name="Visa Qore")["account"]["id"]
    mama = ana.c.post("/partners", json={"name": "Mamá"}).json()["id"]
    m = ana.register(kind="lend", account_id=card, amount="1450.23", partner_id=mama, installments=6,
                     ref="Cocina Samsung", date=DESPUES)
    return card, mama, m


def prepay(ana: Con, plan_id: int, status_code: int = 200, **body) -> dict:
    r = ana.c.post(f"/plans/{plan_id}/prepay", json=body)
    assert r.status_code == status_code, r.text
    return r.json()


def test_pago_dirigido_a_la_cocina_de_mama(ana: Con):
    card, mama, m = cocina(ana)
    plan = m["plan"]
    assert plan["can_prepay"] is True and plan["prepayments"] == []
    debt, unbilled, to_pay = status(ana.detail(card))
    owes = ana.c.get(f"/partners/{mama}").json()["owes_me"]

    d = prepay(ana, plan["plan_id"], amount="580.00", account_id=ana.bcp, mode="next")
    p = d["plan"]
    assert [x["prepaid"] for x in p["lines"]] == ["241.71", "241.71", "96.58", "0.00", "0.00", "0.00"]
    assert [x["principal"] for x in p["lines"]] == [x["principal"] for x in plan["lines"]]   # el cronograma se queda
    assert p["remaining"] == "870.23"
    (x,) = p["prepayments"]
    assert (x["amount"], x["mode"], x["account"]) == ("580.00", "next", "BCP")

    # La tarjeta: debes 580 menos, por facturar 580 menos y lo que toca pagar no cambia
    after = status(ana.detail(card))
    assert D(after[0]) == D(debt) - 580 and D(after[1]) == D(unbilled) - 580 and after[2] == to_pay
    assert ana.balance(ana.bcp) == "420.00"
    # Lo que te debe Mamá no cambia
    assert ana.c.get(f"/partners/{mama}").json()["owes_me"] == owes

    pay = ana.c.get(f"/moves/{x['move_id']}").json()
    assert pay["prepays"] == {"move_id": m["summary"]["id"], "ref": "Cocina Samsung"}
    assert pay["summary"]["ref"] == "Pago dirigido de Cocina Samsung"


def test_el_pago_no_se_edita_ni_pasa_a_por_confirmar_y_borrarlo_lo_deshace(ana: Con):
    card, _, m = cocina(ana)
    before = status(ana.detail(card))
    d = prepay(ana, m["plan"]["plan_id"], amount="300.00", account_id=ana.bcp, mode="fewer")
    pid = d["plan"]["prepayments"][0]["move_id"]
    r = ana.c.put(f"/moves/{pid}", json={"kind": "transfer", "account_id": ana.bcp, "amount": "10",
                                         "to_account_id": card})
    assert r.status_code == 400 and r.json()["detail"] == "Un pago dirigido no se edita: bórralo para deshacerlo y vuelve a registrarlo"
    r = ana.c.post(f"/moves/{pid}/state", json={"pending": True})
    assert r.status_code == 400 and r.json()["detail"] == "Un pago dirigido no pasa a por confirmar: bórralo para deshacerlo"

    assert ana.c.delete(f"/moves/{pid}").status_code == 204
    p = ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"]
    assert all(x["prepaid"] == "0.00" for x in p["lines"]) and p["prepayments"] == [] and p["remaining"] == "1450.23"
    assert status(ana.detail(card)) == before and ana.balance(ana.bcp) == "1000.00"


def test_dos_pagos_se_suman_y_se_deshacen_por_separado(ana: Con):
    _, _, m = cocina(ana)
    plan_id = m["plan"]["plan_id"]
    first = prepay(ana, plan_id, amount="580.00", account_id=ana.bcp, mode="next")["plan"]["prepayments"][0]["move_id"]
    p = prepay(ana, plan_id, amount="100.00", account_id=ana.efectivo, mode="smaller")["plan"]
    assert p["remaining"] == "770.23" and len(p["prepayments"]) == 2
    assert ana.c.delete(f"/moves/{first}").status_code == 204
    p = ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"]
    assert p["remaining"] == "1350.23" and sum(D(x["prepaid"]) for x in p["lines"]) == D("100.00")


def test_en_una_compra_tuya_el_gasto_no_cambia(ana: Con):
    card = ana.card()["account"]["id"]
    m = ana.buy(card, "600.00", DESPUES, installments=3, ref="Licuadora")
    gasto = ana.c.get("/moves", params={"month": DESPUES[:7]}).json()["expense_total"]
    d = prepay(ana, m["plan"]["plan_id"], amount="150.00", account_id=ana.bcp, mode="smaller")
    assert [x["prepaid"] for x in d["plan"]["lines"]] == ["50.00", "50.00", "50.00"]
    assert ana.c.get("/moves", params={"month": DESPUES[:7]}).json()["expense_total"] == gasto
    # Con un pago dirigido, la compra no se cancela: primero se deshace el pago
    r = ana.c.post(f"/plans/{m['plan']['plan_id']}/cancel", json={"kind": "returned"})
    assert r.status_code == 400 and r.json()["detail"] == "Esta compra tiene un pago dirigido: deshazlo primero"
    # Borrar la compra se lleva también su pago
    pid = d["plan"]["prepayments"][0]["move_id"]
    assert ana.c.delete(f"/moves/{m['summary']['id']}").status_code == 204
    assert ana.c.get(f"/moves/{pid}").status_code == 404 and ana.balance(ana.bcp) == "1000.00"


def test_lo_que_no_se_puede(ana: Con):
    card, _, m = cocina(ana)
    plan_id = m["plan"]["plan_id"]
    detail = lambda **b: prepay(ana, plan_id, 400, **b)["detail"]   # noqa: E731 — un atajo de la prueba
    assert detail(amount="1450.24", account_id=ana.bcp, mode="next") == "No puede pasar de lo que falta facturar: S/ 1,450.23"
    assert detail(amount="10", account_id=ana.bbva, mode="next") == "Elige una cuenta en la moneda de la compra (PEN)"
    assert detail(amount="10", account_id=card, mode="next") == "Con una tarjeta se registran gastos, devoluciones y su pago"
    assert detail(amount="10", account_id=ana.bcp, mode="next", date="2099-01-01") == "La fecha no puede ser futura"
    assert detail(amount="10", account_id=ana.bcp, mode="next", date="2020-01-01") == "El pago no puede ser antes de la compra"

    con_interes = ana.buy(card, "693.00", DESPUES, installments=3, installment_amount="262.02", ref="Unipiel")
    assert con_interes["plan"]["can_prepay"] is False
    r = ana.c.post(f"/plans/{con_interes['plan']['plan_id']}/prepay",
                   json={"amount": "10", "account_id": ana.bcp, "mode": "next"})
    assert r.status_code == 400 and r.json()["detail"] == "El pago dirigido es solo para compras sin interés"


def test_pagada_toda_no_se_puede_mas(ana: Con):
    _, _, m = cocina(ana)
    p = prepay(ana, m["plan"]["plan_id"], amount="1450.23", account_id=ana.bcp, mode="fewer")["plan"]
    assert p["remaining"] == "0.00" and p["can_prepay"] is False
    r = ana.c.post(f"/plans/{m['plan']['plan_id']}/prepay", json={"amount": "1", "account_id": ana.bcp, "mode": "next"})
    assert r.status_code == 400 and r.json()["detail"] == "No quedan cuotas por facturar"
