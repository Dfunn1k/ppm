"""El pago dirigido a las cuotas (0054 y 0056, boceto Caso44): un pago a la tarjeta para una compra en cuotas
sin interés. Lo que falta facturar baja, lo que toca pagar no cambia, el cronograma de la compra (y
lo que te debe la otra persona) se queda, y borrar el pago lo deshace."""

from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest
from hypothesis import given
from hypothesis import strategies as st

from app import db
from app.accounts import AccountError
from app.db import act_as_user, one
from app.moves import split_prepayment, split_with_interest
from tests.conftest import owner_url
from tests.test_movimientos_api import HOY, MES, borrar_usuarios_de_prueba  # noqa: F401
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
    """Sin decir nada, aquí el banco descuenta también la cuota del mes: el reparto entero. La cuota del mes
    que se cobra igual, en test_cuota_del_mes_api.py."""
    r = ana.c.post(f"/plans/{plan_id}/prepay", json={"bills_current": False, **body})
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

    # Prestada y con interés: lo que te debe la otra persona es tu trato con ella
    luis = ana.c.post("/partners", json={"name": "Luis"}).json()["id"]
    prestada = ana.register(kind="lend", account_id=card, amount="693.00", partner_id=luis, installments=3,
                            installment_amount="262.02", ref="Unipiel", date=DESPUES)
    assert prestada["plan"]["can_prepay"] is False and prestada["plan"]["has_interest"] is True
    r = ana.c.post(f"/plans/{prestada['plan']['plan_id']}/prepay",
                   json={"amount": "10", "account_id": ana.bcp, "mode": "next"})
    assert r.status_code == 400 and r.json()["detail"] == "En una compra que prestaste, el pago dirigido es solo sin interés"


def test_pagada_toda_no_se_puede_mas(ana: Con):
    _, _, m = cocina(ana)
    p = prepay(ana, m["plan"]["plan_id"], amount="1450.23", account_id=ana.bcp, mode="fewer")["plan"]
    assert p["remaining"] == "0.00" and p["can_prepay"] is False
    r = ana.c.post(f"/plans/{m['plan']['plan_id']}/prepay", json={"amount": "1", "account_id": ana.bcp, "mode": "next"})
    assert r.status_code == 400 and r.json()["detail"] == "No quedan cuotas por facturar"


# Con interés (0056)

@given(cuotas, st.data(), st.sampled_from(["fewer", "smaller"]))
def test_el_reparto_con_interes_cuadra_y_ninguna_cuota_desaparece(values, data, mode):
    open_ = list(enumerate(values, start=1))
    total = sum(values, D(0))
    amount = data.draw(st.decimals(min_value=D("0.01"), max_value=total, places=2))
    saved = data.draw(st.decimals(min_value=D(0), max_value=total - amount, places=2))
    try:
        parts = split_with_interest(open_, amount, saved, mode)
    except AccountError as e:
        assert str(e) == "Es muy poco para repartirlo entre tantas cuotas"
        assert amount < D("0.01") * len(values)     # solo si no alcanza a un céntimo pagado por cuota
        return
    have = dict(open_)
    assert sum((p for _, p, _ in parts), D(0)) == amount and sum((i for *_, i in parts), D(0)) == saved
    assert all(p > 0 and i >= 0 and p + i <= have[seq] for seq, p, i in parts)
    assert all(have[seq] - i > 0 for seq, _, i in parts)


def yo(ana: Con) -> int:
    return ana.c.get("/me").json()["id"]


def laptop(ana: Con, when: str = DESPUES) -> tuple[int, dict]:
    """Una laptop tuya de S/ 1,000 en 4 cuotas de S/ 280 (S/ 120 de interés), ninguna facturada."""
    card = ana.card(name="Visa Qore")["account"]["id"]
    return card, ana.buy(card, "1000.00", when, installments=4, installment_amount="280.00", ref="Laptop")


def test_con_interes_bajan_la_deuda_y_el_gasto_que_viene(ana: Con):
    card, m = laptop(ana)
    plan = m["plan"]
    assert plan["can_prepay"] is True and plan["has_interest"] is True
    debt, unbilled, to_pay = status(ana.detail(card))
    used = ana.detail(card)["used"]

    # Pagas 500 y el banco dice que ahora son 4 cuotas de 140: faltan 560 y no 620; 60 de interés que no llega
    p = prepay(ana, plan["plan_id"], amount="500.00", account_id=ana.bcp, mode="smaller", remaining="560.00")["plan"]
    assert p["remaining"] == "560.00"
    assert [D(x["principal"]) - D(x["prepaid"]) for x in p["lines"]] == [D("140.00")] * 4
    assert [x["principal"] for x in p["lines"]] == ["265.00"] * 4          # el gasto de cada cuota: 280 − 15
    assert [D(x["principal"]) + D(x["saved"]) for x in p["lines"]] == [D("280.00")] * 4     # lo que se iba a cobrar
    (x,) = p["prepayments"]
    assert (x["amount"], x["interest"], x["pending"]) == ("500.00", "60.00", False)

    d = ana.detail(card)
    after = status(d)
    assert D(after[0]) == D(debt) - 560 and D(after[1]) == D(unbilled) - 560 and after[2] == to_pay
    assert D(d["used"]) == D(used) - 560 and ana.balance(ana.bcp) == "500.00"
    # En el ciclo se ve el pago, no el interés que no se cobra
    pagos = [i["amount"] for c in d["cycles"] for i in c["items"] if i["kind"] == "payment"]
    assert pagos == ["-500.00"]

    assert ana.c.delete(f"/moves/{x['move_id']}").status_code == 204
    assert ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"] == plan
    assert status(ana.detail(card)) == (debt, unbilled, to_pay) and ana.balance(ana.bcp) == "1000.00"


def test_borrar_el_interes_que_no_se_cobra_tambien_deshace_el_pago(ana: Con):
    card, m = laptop(ana)
    before = status(ana.detail(card))
    prepay(ana, m["plan"]["plan_id"], amount="500.00", account_id=ana.bcp, mode="fewer", remaining="560.00")
    moves = [x for day in ana.c.get("/moves", params={"month": DESPUES[:7]}).json()["days"] for x in day["moves"]]
    moves += [x for day in ana.c.get("/moves", params={"month": MES}).json()["days"] for x in day["moves"]]
    interes = next(x for x in moves if x["ref"] == "Interés que no se cobra de Laptop")
    assert ana.c.get(f"/moves/{interes['id']}").json()["prepays"] == {"move_id": m["summary"]["id"], "ref": "Laptop"}
    r = ana.c.post(f"/moves/{interes['id']}/state", json={"pending": True})
    assert r.status_code == 400 and r.json()["detail"] == "Un pago dirigido no pasa a por confirmar: bórralo para deshacerlo"
    assert ana.c.delete(f"/moves/{interes['id']}").status_code == 204
    assert status(ana.detail(card)) == before and ana.balance(ana.bcp) == "1000.00"


def test_con_interes_menos_cuotas_y_pagarlo_todo(ana: Con):
    _, m = laptop(ana)
    plan_id = m["plan"]["plan_id"]
    p = prepay(ana, plan_id, amount="500.00", account_id=ana.bcp, mode="fewer", remaining="560.00")["plan"]
    assert [D(x["principal"]) - D(x["prepaid"]) for x in p["lines"]] == [D(280), D(280), D(0), D(0)]
    # Con otro pago encima, el banco ya no espera nada
    p = prepay(ana, plan_id, amount="500.00", account_id=ana.bcp, mode="fewer", remaining="0.00")["plan"]
    assert p["remaining"] == "0.00" and p["can_prepay"] is False
    assert sum(D(x["principal"]) for x in p["lines"]) == D("1000.00")        # pagaste justo lo que costó
    # El primero se deshace por su lado
    assert ana.c.delete(f"/moves/{p['prepayments'][1]['move_id']}").status_code == 204
    p = ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"]
    assert p["remaining"] == "560.00" and sum(D(x["principal"]) for x in p["lines"]) == D("1060.00")


def test_con_interes_adelantar_las_proximas_no_cambia_el_interes(ana: Con):
    _, m = laptop(ana)
    p = prepay(ana, m["plan"]["plan_id"], amount="280.00", account_id=ana.bcp, mode="next")["plan"]
    assert [x["prepaid"] for x in p["lines"]] == ["280.00", "0.00", "0.00", "0.00"]
    assert [x["principal"] for x in p["lines"]] == ["280.00"] * 4 and p["prepayments"][0]["interest"] == "0.00"


def test_con_interes_lo_que_falta_tiene_que_tener_sentido(ana: Con):
    card, m = laptop(ana)
    detail = lambda plan, **b: prepay(ana, plan, 400, account_id=ana.bcp, **b)["detail"]   # noqa: E731 — un atajo de la prueba
    plan_id = m["plan"]["plan_id"]
    assert detail(plan_id, amount="500", mode="smaller") == \
        "Escribe lo que falta según el banco: al pagar antes te cobra menos interés"
    assert detail(plan_id, amount="500", mode="fewer", remaining="620.01") == "Lo que falta no puede pasar de S/ 620.00"
    assert detail(plan_id, amount="500", mode="fewer", remaining="499.99") == \
        "Así pagarías menos de lo que costó: revisa lo que falta según el banco"
    assert detail(plan_id, amount="280", mode="next", remaining="800") == \
        "El interés no cambia: después de este pago faltan S/ 840.00"
    assert detail(plan_id, amount="0.03", mode="smaller", remaining="1000") == "Es muy poco para repartirlo entre tantas cuotas"
    sin = ana.buy(card, "600.00", DESPUES, installments=3)["plan"]["plan_id"]
    assert detail(sin, amount="100", mode="smaller", remaining="450") == \
        "El interés no cambia: después de este pago faltan S/ 500.00"


# Las cuotas que se facturan después: se compra y se paga con el reloj 200 días atrás

@pytest.fixture
def antes(ana: Con, monkeypatch):
    """Hace 200 días. Al llamarla vuelve a hoy, factura las cuotas que tocaron y devuelve (lo que queda en
    «Cuotas por venir», el gasto en Hogar con su interés)."""
    dia = HOY - timedelta(days=200)
    reloj = {"hoy": dia.isoformat()}

    def con_reloj(conn: psycopg.Connection, user_id: int) -> None:
        act_as_user(conn, user_id)
        conn.execute("SELECT set_config('ppm.today', %s, true)", (reloj["hoy"],))
    monkeypatch.setattr(db, "act_as_user", con_reloj)

    def hoy() -> tuple[Decimal, Decimal]:
        reloj["hoy"] = ""
        with db.user_transaction(yo(ana)) as conn:
            conn.execute("SELECT post_installment_billing()")
            return one(conn, """
                SELECT coalesce(sum(l.balance) FILTER (WHERE a.system_role = 'installments'), 0),
                       coalesce(sum(l.balance) FILTER (WHERE a.id = %s OR a.system_role = 'interest'), 0)
                  FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                  JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'""", (ana.cat["Hogar"],))
    hoy.dia = dia.isoformat()   # type: ignore[attr-defined]
    return hoy


@pytest.mark.parametrize("mode", ["fewer", "smaller"])
def test_al_facturarse_todo_el_gasto_es_lo_que_pagaste(ana: Con, antes, mode: str):
    _, m = laptop(ana, antes.dia)
    prepay(ana, m["plan"]["plan_id"], amount="333.33", account_id=ana.bcp, mode=mode, remaining="731.17")
    # 1,120 − 55.50 de interés que no llegó: ni un céntimo queda colgado en «Cuotas por venir»
    assert antes() == (D(0), D("333.33") + D("731.17"))


def test_deshacer_con_cuotas_ya_facturadas_devuelve_el_gasto_entero(ana: Con, antes):
    _, m = laptop(ana, antes.dia)
    p = prepay(ana, m["plan"]["plan_id"], amount="500.00", account_id=ana.bcp, mode="smaller", remaining="560.00")["plan"]
    assert antes() == (D(0), D("1060.00"))
    assert ana.c.delete(f"/moves/{p['prepayments'][0]['move_id']}").status_code == 204
    assert antes() == (D(0), D("1120.00"))


# Por confirmar: lo anota Claude

def anotado(ana: Con, plan_id: int, **kw) -> int:
    from app import moves
    _, pay = moves.prepay_plan(yo(ana), plan_id, D("500.00"), None, ana.bcp, kw.get("mode", "smaller"),
                               kw.get("remaining", D("560.00")), pending=True, bills_current=False)
    return pay


def test_por_confirmar_no_tacha_nada_hasta_confirmarlo(ana: Con):
    card, m = laptop(ana)
    before = status(ana.detail(card))
    pay = anotado(ana, m["plan"]["plan_id"])
    p = ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"]
    assert p["lines"] == m["plan"]["lines"] and p["remaining"] == "1120.00" and p["prepayments"][0]["pending"] is True
    assert status(ana.detail(card)) == before and ana.balance(ana.bcp) == "1000.00"

    r = ana.c.post(f"/moves/{pay}/state", json={"pending": False})
    assert r.status_code == 200, r.text
    p = ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"]
    assert p["remaining"] == "560.00" and p["prepayments"][0]["pending"] is False
    assert D(status(ana.detail(card))[0]) == D(before[0]) - 560 and ana.balance(ana.bcp) == "500.00"


def test_por_confirmar_se_borra_sin_tocar_las_cuotas(ana: Con):
    _, m = laptop(ana)
    pay = anotado(ana, m["plan"]["plan_id"])
    assert ana.c.delete(f"/moves/{pay}").status_code == 204
    assert ana.c.get(f"/moves/{m['summary']['id']}").json()["plan"] == m["plan"]


def test_por_confirmar_si_las_cuotas_cambiaron_se_avisa(ana: Con):
    card, m = laptop(ana)
    pay = anotado(ana, m["plan"]["plan_id"], mode="fewer")
    prepay(ana, m["plan"]["plan_id"], amount="500.00", account_id=ana.bcp, mode="fewer", remaining="560.00")
    before = status(ana.detail(card))
    r = ana.c.post(f"/moves/{pay}/state", json={"pending": False})
    assert r.status_code == 400
    assert r.json()["detail"] == "Las cuotas cambiaron desde que se anotó este pago: bórralo y regístralo de nuevo"
    assert status(ana.detail(card)) == before


def test_el_estado_de_cuenta_divide_una_cuota_pagada_a_medias(ana: Con, antes):
    """El banco trae capital + interés de lo que quedó de la cuota: antes, la importación fallaba."""
    _, m = laptop(ana, antes.dia)
    plan_id = m["plan"]["plan_id"]
    prepay(ana, plan_id, amount="500.00", account_id=ana.bcp, mode="smaller", remaining="560.00")
    antes()
    with psycopg.connect(owner_url()) as conn:
        conn.execute("SELECT set_config('app.user_id', %s, false)", (str(yo(ana)),))
        conn.execute("SELECT set_installment_detail(%s, 1, 125.00, 15.00)", (plan_id,))
        with pytest.raises(psycopg.errors.CheckViolation, match="no es la cuota"), conn.transaction():
            conn.execute("SELECT set_installment_detail(%s, 2, 100.00, 15.00)", (plan_id,))
        filas = conn.execute("""
            SELECT l.name, l.debit FROM account_move_line l JOIN account_move x ON x.id = l.move_id
             WHERE x.installment_plan_id = %s AND x.installment_sequence = 1 AND l.debit > 0 ORDER BY l.debit DESC""",
                             (plan_id,)).fetchall()
    assert filas == [("Cuota", D("250.00")), ("Interés", D("15.00"))]      # 265 de gasto: 15 son interés


def test_en_dolares_el_centimo_del_cambio_no_queda_colgado(ana: Con, antes):
    card = ana.card(name="Visa Qore")["account"]["id"]
    m = ana.buy(card, "333.33", antes.dia, currency="USD", rate="3.777", installments=7, installment_amount="51.19", ref="Curso")
    left = D("358.33") - D("100.01") - D("241.17")
    assert left > 0
    p = prepay(ana, m["plan"]["plan_id"], amount="100.01", account_id=ana.bbva, mode="smaller", remaining="241.17")["plan"]
    assert p["prepayments"][0]["interest"] == str(left)
    antes()
    with db.user_transaction(yo(ana)) as conn:
        assert one(conn, """SELECT sum(l.balance), sum(l.amount_currency) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                             WHERE a.system_role = 'installments'""") == (D(0), D(0))
