"""Personas a través de la API: prestar, cobrar, pagar, guardar y devolver plata de otros, dividir un
gasto con alguien, el gasto que pagó otra persona, reembolsos, asientos manuales, compensar y dar
por perdido. Las deudas se concilian solas, de la más antigua a la más nueva."""

from datetime import timedelta
from decimal import Decimal

import pytest

from tests.test_movimientos_api import HOY, MES, Ana, borrar_usuarios_de_prueba  # noqa: F401

AYER = (HOY - timedelta(days=1)).isoformat()
ANTEAYER = (HOY - timedelta(days=2)).isoformat()


class Con(Ana):
    def person(self, name: str) -> int:
        r = self.c.post("/partners", json={"name": name})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def detail(self, partner_id: int) -> dict:
        r = self.c.get(f"/partners/{partner_id}")
        assert r.status_code == 200, r.text
        return r.json()

    def fails(self, **body) -> str:
        r = self.c.post("/moves", json=body)
        assert r.status_code == 400, r.text
        return r.json()["detail"]


@pytest.fixture
def ana() -> Con:
    return Con()


def test_prestar_y_cobrar_concilia_la_deuda_mas_antigua(ana: Con):
    sandra = ana.person("Sandra Machado")
    cena = ana.register(kind="lend", account_id=ana.bcp, amount="59.00", partner_id=sandra, date=ANTEAYER)
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=sandra, date=AYER)
    assert cena["summary"]["kind"] == "lend"
    assert cena["summary"]["partner"] == "Sandra Machado"
    assert cena["summary"]["ref"] == "Préstamo a Sandra"
    assert ana.balance(ana.bcp) == "891.00"

    pago = ana.register(kind="collect", account_id=ana.bcp, amount="20.00", partner_id=sandra)
    assert pago["summary"]["kind"] == "collect"
    assert [s["amount"] for s in pago["settled"]] == ["20.00"]

    d = ana.detail(sandra)
    assert [(i["amount"], i["open"]) for i in d["owes_me"]] == [("59.00", "39.00"), ("50.00", "50.00")]
    assert d["owes_me"][0]["days"] == 2
    assert d["partner"]["owes_me"][0]["amount"] == "89.00"
    assert d["partner"]["net"] == "89.00"


def test_no_se_cobra_mas_de_lo_que_te_deben(ana: Con):
    sandra = ana.person("Sandra Machado")
    ana.register(kind="lend", account_id=ana.bcp, amount="39.00", partner_id=sandra)
    msg = ana.fails(kind="collect", account_id=ana.bcp, amount="60.00", partner_id=sandra)
    assert msg.startswith("Sandra te debe S/ 39.00. Escribe hasta S/ 39.00")
    assert ana.fails(kind="collect", account_id=ana.bcp, amount="1.00", partner_id=ana.person("Luis")) \
        == "Luis no te debe nada en PEN"


def test_elegir_otra_deuda(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="30.00", partner_id=sandra, date=ANTEAYER)
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=sandra, date=AYER)
    nueva = ana.detail(sandra)["owes_me"][1]["line_id"]
    ana.register(kind="collect", account_id=ana.bcp, amount="50.00", partner_id=sandra, debt_line_id=nueva)
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["30.00"]


def _cuatro_deudas(ana: Con, quien: int) -> list[int]:
    """Cuatro préstamos de 10, 20, 30 y 40, del más antiguo al más nuevo."""
    for dias, monto in ((4, "10.00"), (3, "20.00"), (2, "30.00"), (1, "40.00")):
        ana.register(kind="lend", account_id=ana.bcp, amount=monto, partner_id=quien,
                     date=(HOY - timedelta(days=dias)).isoformat())
    return [i["line_id"] for i in ana.detail(quien)["owes_me"]]


def test_marcar_varias_deudas_paga_justo_esas(ana: Con):
    sandra = ana.person("Sandra")
    d10, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    pago = ana.register(kind="collect", account_id=ana.bcp, amount="60.00", partner_id=sandra,
                        debt_line_ids=[d40, d20])
    assert sorted(s["amount"] for s in pago["settled"]) == ["20.00", "40.00"]
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == [(d10, "10.00"), (d30, "30.00")]


def test_marcar_varias_y_paga_menos_la_ultima_queda_a_medias(ana: Con):
    sandra = ana.person("Sandra")
    d10, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    # Se pagan en el orden en que se marcaron: primero la de 40 (más nueva), y a la de 20 le tocan 5
    ana.register(kind="collect", account_id=ana.bcp, amount="45.00", partner_id=sandra, debt_line_ids=[d40, d20])
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == \
        [(d10, "10.00"), (d20, "15.00"), (d30, "30.00")]


def test_el_orden_en_que_se_marcan_decide(ana: Con):
    sandra = ana.person("Sandra")
    d10, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    # Las mismas dos, al revés: primero la de 20 y a la de 40 le tocan 25
    ana.register(kind="collect", account_id=ana.bcp, amount="45.00", partner_id=sandra, debt_line_ids=[d20, d40])
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == \
        [(d10, "10.00"), (d30, "30.00"), (d40, "15.00")]


def test_marcar_varias_y_paga_mas_el_resto_va_a_la_mas_antigua(ana: Con):
    sandra = ana.person("Sandra")
    _, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    ana.register(kind="collect", account_id=ana.bcp, amount="45.00", partner_id=sandra, debt_line_ids=[d30])
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == \
        [(d20, "15.00"), (d40, "40.00")]


def test_pagar_varias_deudas_que_tu_debes(ana: Con):
    maria = ana.person("María")
    for dias, monto in ((3, "10.00"), (2, "20.00"), (1, "30.00")):
        ana.register(kind="borrow", account_id=ana.bcp, amount=monto, partner_id=maria,
                     date=(HOY - timedelta(days=dias)).isoformat())
    d10, d20, d30 = [i["line_id"] for i in ana.detail(maria)["i_owe"]]
    ana.register(kind="repay", account_id=ana.bcp, amount="40.00", partner_id=maria, debt_line_ids=[d10, d30])
    assert [(i["line_id"], i["open"]) for i in ana.detail(maria)["i_owe"]] == [(d20, "20.00")]


def test_editar_un_cobro_cambia_las_deudas_marcadas(ana: Con):
    sandra = ana.person("Sandra")
    d10, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    pago = ana.register(kind="collect", account_id=ana.bcp, amount="30.00", partner_id=sandra,
                        debt_line_ids=[d10, d20])
    r = ana.c.put(f"/moves/{pago['summary']['id']}", json={
        "kind": "collect", "account_id": ana.bcp, "amount": "30.00", "partner_id": sandra, "debt_line_ids": [d30]})
    assert r.status_code == 200, r.text
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == \
        [(d10, "10.00"), (d20, "20.00"), (d40, "40.00")]


def test_marcar_una_deuda_de_otra_persona_no_se_puede(ana: Con):
    sandra, luis = ana.person("Sandra"), ana.person("Luis")
    d10, *_ = _cuatro_deudas(ana, sandra)
    ana.register(kind="lend", account_id=ana.bcp, amount="5.00", partner_id=luis)
    de_luis = ana.detail(luis)["owes_me"][0]["line_id"]
    assert ana.fails(kind="collect", account_id=ana.bcp, amount="15.00", partner_id=sandra,
                     debt_line_ids=[d10, de_luis]) == "Esa deuda no es de esta persona o ya está pagada"
    assert ana.fails(kind="collect", account_id=ana.bcp, amount="15.00", partner_id=sandra,
                     debt_line_ids=[d10, 999999]) == "Esa deuda no es de esta persona o ya está pagada"
    # Nada quedó a medias: el cobro fallido no tocó ninguna deuda
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["10.00", "20.00", "30.00", "40.00"]


def test_me_prestaron_y_pague(ana: Con):
    maria = ana.person("María López")
    ana.register(kind="borrow", account_id=ana.bcp, amount="300.00", partner_id=maria)
    assert ana.balance(ana.bcp) == "1300.00"
    assert ana.detail(maria)["i_owe"][0]["open"] == "300.00"
    assert ana.fails(kind="repay", account_id=ana.bcp, amount="301.00", partner_id=maria) \
        .startswith("Le debes S/ 300.00 a María")
    ana.register(kind="repay", account_id=ana.bcp, amount="300.00", partner_id=maria)
    d = ana.detail(maria)
    assert d["i_owe"] == [] and d["partner"]["i_owe"] == []


def test_plata_que_guardo_entra_y_se_devuelve(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="custody_in", account_id=ana.bcp, amount="200.00", partner_id=sandra)
    cuentas = ana.c.get("/accounts").json()
    assert cuentas["custody_total"] == "200.00"
    assert ana.fails(kind="custody_out", account_id=ana.bcp, amount="250.00", partner_id=sandra) \
        == "Guardas S/ 200.00 de Sandra. Escribe hasta S/ 200.00"
    r = ana.register(kind="custody_out", account_id=ana.bcp, amount="50.00", partner_id=sandra)
    assert r["summary"]["kind"] == "custody_out" and r["summary"]["ref"] == "Devolución a Sandra"
    d = ana.detail(sandra)
    assert d["partner"]["keep"][0]["amount"] == "150.00"
    assert d["keep_since"] == HOY.isoformat()


def test_dividir_un_gasto_con_una_persona(ana: Con):
    ana_t = ana.person("Ana Torres")
    r = ana.register(kind="expense", account_id=ana.bcp, amount="200.00", splits=[
        {"category_id": ana.cat["Restaurantes y delivery"], "amount": "100.00"},
        {"partner_id": ana_t, "amount": "100.00"}])
    assert r["summary"]["kind"] == "expense"
    assert r["summary"]["amount"] == "200.00" and r["summary"]["base"] == "100.00"   # tu gasto es tu parte
    assert [(s["partner"], s["amount"]) for s in r["splits"]] == [(None, "100.00"), ("Ana Torres", "100.00")]
    assert ana.detail(ana_t)["owes_me"][0]["open"] == "100.00"
    mes = ana.c.get("/moves", params={"month": MES}).json()
    assert mes["expense_total"] == "100.00"


def test_al_dividir_una_parte_es_tuya(ana: Con):
    luis = ana.person("Luis")
    assert ana.fails(kind="expense", account_id=ana.bcp, amount="50.00",
                     splits=[{"partner_id": luis, "amount": "50.00"}]) \
        == "Al dividir, al menos una parte es tuya: elige su categoría"


def test_gasto_que_pago_otra_persona(ana: Con):
    sandra = ana.person("Sandra")
    r = ana.register(kind="expense", amount="45.00", paid_by_partner_id=sandra,
                     splits=[{"category_id": ana.cat["Restaurantes y delivery"], "amount": "45.00"}])
    assert r["summary"]["account"] == "Pagó Sandra"
    assert r["paid_by_partner_id"] == sandra and r["account_id"] is None
    assert ana.balance(ana.bcp) == "1000.00"                          # no salió de tus cuentas
    assert ana.detail(sandra)["i_owe"][0]["open"] == "45.00"
    assert ana.c.get("/moves", params={"month": MES}).json()["expense_total"] == "45.00"


def test_reembolso_resta_del_gasto(ana: Con):
    ropa = ana.cat["Ropa y calzado"]
    ana.register(kind="expense", account_id=ana.bcp, amount="120.00", splits=[{"category_id": ropa, "amount": "120.00"}])
    r = ana.register(kind="refund", account_id=ana.bcp, amount="80.00", splits=[{"category_id": ropa, "amount": "80.00"}])
    assert r["summary"]["kind"] == "refund"
    mes = ana.c.get("/moves", params={"month": MES}).json()
    assert mes["expense_total"] == "40.00" and mes["income_total"] == "0.00"
    assert ana.balance(ana.bcp) == "960.00"


def test_asiento_manual(ana: Con):
    ana_t = ana.person("Ana Torres")
    cuentas = {a["name"]: a for a in ana.c.get("/manual-accounts").json()}
    assert "Saldos iniciales" not in cuentas and "BBVA $" not in cuentas     # ni el saldo inicial ni dólares
    assert cuentas["Por cobrar"]["partner_required"]
    lineas = [{"account_id": ana.bcp, "credit": "120.00"},
              {"account_id": ana.cat["Restaurantes y delivery"], "debit": "100.00"},
              {"account_id": cuentas["Por cobrar"]["id"], "debit": "10.00", "partner_id": ana_t}]
    assert ana.fails(kind="manual", lines=lineas) == "Falta S/ 10.00 en «Entra a» para que cuadre"
    lineas[2]["debit"] = "20.00"
    r = ana.register(kind="manual", lines=lineas, ref="Cena con Ana")
    assert r["summary"]["kind"] == "expense"                           # cuadra como un gasto dividido
    assert len(r["lines"]) == 3
    sin_persona = [{"account_id": ana.bcp, "credit": "5.00"}, {"account_id": cuentas["Por cobrar"]["id"], "debit": "5.00"}]
    assert ana.fails(kind="manual", lines=sin_persona) == "«Por cobrar» necesita con quién"


def test_compensar(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="39.00", partner_id=sandra)
    ana.register(kind="expense", amount="50.00", paid_by_partner_id=sandra,
                 splits=[{"category_id": ana.cat["Eventos"], "amount": "50.00"}])
    r = ana.c.post(f"/partners/{sandra}/offset")
    assert r.status_code == 201, r.text
    assert ana.c.get(f"/moves/{r.json()['move_id']}").json()["summary"]["kind"] == "offset"
    d = ana.detail(sandra)
    assert d["owes_me"] == [] and [i["open"] for i in d["i_owe"]] == ["11.00"]
    assert d["partner"]["net"] == "-11.00"
    assert ana.balance(ana.bcp) == "961.00"                            # no se movió plata
    assert ana.c.post(f"/partners/{sandra}/offset").json()["detail"].startswith("Para compensar, Sandra")


def test_dar_por_perdido(ana: Con):
    luis = ana.person("Luis Pérez")
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=luis)
    r = ana.c.post(f"/partners/{luis}/write-off")
    assert r.status_code == 201, r.text
    m = ana.c.get(f"/moves/{r.json()['move_id']}").json()
    assert m["summary"]["kind"] == "write_off" and m["summary"]["categories"][0]["name"] == "Deudas incobrables"
    assert ana.detail(luis)["owes_me"] == []
    assert ana.c.get("/moves", params={"month": MES}).json()["expense_total"] == "50.00"   # es un gasto del mes
    assert ana.c.put(f"/moves/{r.json()['move_id']}", json={"kind": "lend", "account_id": ana.bcp,
                                                             "amount": "1.00", "partner_id": luis}).status_code == 400


def test_dar_por_perdida_solo_una_deuda(ana: Con):
    """El caso de Dany (17-dic): le deben 70 y 250 y solo pierde la de 70."""
    luis = ana.person("Luis")
    ana.register(kind="lend", account_id=ana.bcp, amount="250.00", partner_id=luis, date=ANTEAYER)
    ana.register(kind="lend", account_id=ana.bcp, amount="70.00", partner_id=luis, date=AYER)
    d250, d70 = [i["line_id"] for i in ana.detail(luis)["owes_me"]]
    r = ana.c.post(f"/partners/{luis}/write-off", json={"debt_line_ids": [d70]})
    assert r.status_code == 201, r.text
    m = ana.c.get(f"/moves/{r.json()['move_id']}").json()
    assert m["summary"]["kind"] == "write_off" and m["summary"]["amount"] == "70.00"
    assert [(s["line_id"], s["amount"]) for s in m["settled"]] == [(d70, "70.00")]
    assert [(i["line_id"], i["open"]) for i in ana.detail(luis)["owes_me"]] == [(d250, "250.00")]
    assert ana.c.get("/moves", params={"month": MES}).json()["expense_total"] == "70.00"
    assert ana.c.delete(f"/moves/{r.json()['move_id']}").status_code == 204   # borrarlo la devuelve
    assert [i["open"] for i in ana.detail(luis)["owes_me"]] == ["250.00", "70.00"]


def test_dar_por_perdidas_varias_cada_una_por_lo_que_falta(ana: Con):
    sandra = ana.person("Sandra")
    d10, d20, d30, d40 = _cuatro_deudas(ana, sandra)
    ana.register(kind="collect", account_id=ana.bcp, amount="5.00", partner_id=sandra)   # la de 10 queda en 5
    r = ana.c.post(f"/partners/{sandra}/write-off", json={"debt_line_ids": [d40, d10]})
    assert r.status_code == 201, r.text
    assert ana.c.get(f"/moves/{r.json()['move_id']}").json()["summary"]["amount"] == "45.00"
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == [(d20, "20.00"), (d30, "30.00")]


def test_dar_por_perdido_marcando_todas_es_como_sin_elegir(ana: Con):
    sandra = ana.person("Sandra")
    ids = _cuatro_deudas(ana, sandra)
    r = ana.c.post(f"/partners/{sandra}/write-off", json={"debt_line_ids": ids})
    assert ana.c.get(f"/moves/{r.json()['move_id']}").json()["summary"]["amount"] == "100.00"
    assert ana.detail(sandra)["owes_me"] == []


def test_dar_por_perdido_deudas_que_no_valen(ana: Con):
    sandra, luis = ana.person("Sandra"), ana.person("Luis")
    d10, *_ = _cuatro_deudas(ana, sandra)
    ana.register(kind="lend", account_id=ana.bcp, amount="15.00", partner_id=luis)
    (de_luis,) = [i["line_id"] for i in ana.detail(luis)["owes_me"]]
    ana.register(kind="collect", account_id=ana.bcp, amount="10.00", partner_id=sandra, debt_line_ids=[d10])
    def falla(ids: list[int]) -> tuple[int, str]:
        r = ana.c.post(f"/partners/{sandra}/write-off", json={"debt_line_ids": ids})
        return r.status_code, r.json()["detail"]
    assert falla([]) == (400, "Marca al menos una deuda")
    assert falla([de_luis]) == (400, "Esa deuda no es de esta persona o ya está pagada")
    assert falla([d10]) == (400, "Esa deuda no es de esta persona o ya está pagada")      # ya pagada
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["20.00", "30.00", "40.00"]  # nada cambió


def test_dar_por_perdida_una_deuda_en_dolares_va_por_su_valor_en_libros(ana: Con):
    luis = ana.person("Luis")
    for monto, tc in (("10", "3.70"), ("30", "3.80")):
        r = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "USD", "amount": monto,
                                                         "rate": tc})
        assert r.status_code == 201, r.text
    d10, _d30 = [i["line_id"] for i in ana.detail(luis)["owes_me"]]
    r = ana.c.post(f"/partners/{luis}/write-off", json={"debt_line_ids": [d10]})
    assert r.status_code == 201, r.text
    lineas = ana.c.get(f"/moves/{r.json()['move_id']}").json()["lines"]
    assert sorted((ln["debit"], ln["credit"], ln["currency"], ln["amount"]) for ln in lineas) == [
        ("0.00", "37.00", "USD", "-10.00"), ("37.00", "0.00", "PEN", "37.00")]
    assert [i["open"] for i in ana.detail(luis)["owes_me"]] == ["30.00"]


def test_borrar_o_editar_el_cobro_devuelve_la_deuda(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="40.00", partner_id=sandra)
    pago = ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=sandra)
    assert ana.detail(sandra)["owes_me"] == []
    r = ana.c.put(f"/moves/{pago['summary']['id']}", json={"kind": "collect", "account_id": ana.bcp,
                                                            "amount": "15.00", "partner_id": sandra})
    assert r.status_code == 200, r.text
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["25.00"]
    assert ana.c.delete(f"/moves/{pago['summary']['id']}").status_code == 204
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["40.00"]


def test_un_cobro_por_confirmar_no_cancela_hasta_confirmarlo(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="40.00", partner_id=sandra)
    pago = ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=sandra, pending=True)
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["40.00"]
    r = ana.c.post(f"/moves/{pago['summary']['id']}/state", json={"pending": False})
    assert r.status_code == 200, r.text
    assert ana.detail(sandra)["owes_me"] == []


def test_lista_de_personas(ana: Con):
    sandra, luis, maria = ana.person("Sandra"), ana.person("Luis"), ana.person("María")
    ana.register(kind="lend", account_id=ana.bcp, amount="39.00", partner_id=sandra)
    ana.register(kind="custody_in", account_id=ana.bcp, amount="200.00", partner_id=sandra)
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=luis)
    ana.register(kind="expense", amount="50.00", paid_by_partner_id=sandra,
                 splits=[{"category_id": ana.cat["Eventos"], "amount": "50.00"}])
    o = ana.c.get("/partners/overview").json()
    assert (o["owes_me_total"], o["i_owe_total"], o["keep_total"]) == ("89.00", "50.00", "200.00")
    assert [p["name"] for p in o["people"]] == ["Luis", "Sandra", "María"]   # primero quien tiene pendientes
    assert next(p for p in o["people"] if p["id"] == sandra)["net"] == "-11.00"
    assert next(p for p in o["people"] if p["id"] == maria)["last_date"] is None

    cuentas = ana.c.get("/accounts").json()
    por_cobrar = next(a for a in cuentas["have"] if a["kind"] == "receivable")
    assert por_cobrar["partners"] == 2


def test_editar_persona(ana: Con):
    sandra = ana.person("Sandra")
    r = ana.c.patch(f"/partners/{sandra}", json={"name": "Sandra Machado", "phone": " 987 654 321 ",
                                                 "email": "Sandra@Correo.com"})
    assert r.status_code == 204, r.text
    p = ana.detail(sandra)["partner"]
    assert (p["name"], p["phone"], p["email"]) == ("Sandra Machado", "987 654 321", "sandra@correo.com")
    assert ana.c.patch(f"/partners/{sandra}", json={"name": "S", "email": "no-es-correo"}).status_code == 400
    r = ana.c.post("/partners", json={"name": "Ana Torres", "phone": "999"})
    assert r.status_code == 201 and ana.detail(r.json()["id"])["partner"]["phone"] == "999"


# --- Saldo inicial con una persona ------------------------------------------------------------

HACE_MESES = (HOY - timedelta(days=140)).isoformat()


def test_ya_me_debia_desde_hace_meses(ana: Con):
    luis = ana.person("Luis Pérez")
    antes = Decimal(ana.c.get("/accounts").json()["real_total"])
    r = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "PEN", "amount": "300.00",
                                                     "date": HACE_MESES, "ref": "Lo del celular"})
    assert r.status_code == 201, r.text
    d = ana.detail(luis)
    assert [(i["ref"], i["open"], i["days"]) for i in d["owes_me"]] == [("Lo del celular", "300.00", 140)]
    assert ana.balance(ana.bcp) == "1000.00"                         # no movió tus cuentas
    assert Decimal(ana.c.get("/accounts").json()["real_total"]) == antes + 300   # lo que te deben suma
    m = ana.c.get(f"/moves/{r.json()['move_id']}").json()
    assert (m["summary"]["kind"], m["summary"]["partner"]) == ("opening", "Luis Pérez")

    ana.register(kind="collect", account_id=ana.bcp, amount="100.00", partner_id=luis)
    assert [i["open"] for i in ana.detail(luis)["owes_me"]] == ["200.00"]


def test_lo_de_antes_de_ppm_se_corrige_en_el_mismo_movimiento(ana: Con):
    luis, rosa = ana.person("Luis Pérez"), ana.person("Rosa Díaz")
    move = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "PEN", "amount": "300.00",
                                                        "date": HACE_MESES, "ref": "Lo del celular"}).json()["move_id"]
    ana.register(kind="collect", account_id=ana.bcp, amount="100.00", partner_id=luis)

    def edit(**body):
        base = {"partner_id": luis, "side": "owes_me", "currency": "PEN", "amount": "300.00", "date": HACE_MESES}
        return ana.c.put(f"/moves/{move}/opening", json={**base, **body})

    r = edit(amount="50.00")                                         # ya te pagó 100
    assert r.status_code == 400 and "menor que lo ya cobrado" in r.json()["detail"]
    assert [i["open"] for i in ana.detail(luis)["owes_me"]] == ["200.00"]   # no cambió nada

    assert edit(amount="250.00", date=AYER, ref="El celular y la funda").status_code == 204
    m = ana.c.get(f"/moves/{move}").json()
    assert (m["summary"]["id"], m["summary"]["amount"], m["summary"]["date"], m["summary"]["ref"]) == \
        (move, "250.00", AYER, "El celular y la funda")
    assert [(i["amount"], i["open"]) for i in ana.detail(luis)["owes_me"]] == [("250.00", "150.00")]

    # Con otra persona o en otra moneda, el cobro de Luis se quedaría sin deuda: no se puede
    assert edit(partner_id=rosa).status_code == 400
    r = ana.c.put(f"/moves/{move}/opening", json={"partner_id": luis, "side": "owes_me", "currency": "USD",
                                                  "amount": "100.00", "rate": "3.70", "date": HACE_MESES})
    assert r.status_code == 400                                       # el cobro en soles se queda sin deuda


def test_corregir_quien_y_de_que_lado(ana: Con):
    luis, rosa = ana.person("Luis Pérez"), ana.person("Rosa Díaz")
    move = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "PEN", "amount": "80.00",
                                                        "date": HACE_MESES}).json()["move_id"]
    r = ana.c.put(f"/moves/{move}/opening", json={"partner_id": rosa, "side": "i_owe", "currency": "PEN",
                                                  "amount": "80.00", "date": HACE_MESES})
    assert r.status_code == 204, r.text
    assert ana.detail(luis)["owes_me"] == []
    assert [i["open"] for i in ana.detail(rosa)["i_owe"]] == ["80.00"]
    r = ana.c.put(f"/moves/{ana.register(kind='lend', account_id=ana.bcp, amount='5', partner_id=rosa)['summary']['id']}/opening",
                  json={"partner_id": rosa, "side": "i_owe", "currency": "PEN", "amount": "1"})
    assert r.status_code == 404


def test_ya_le_debia_y_se_corrige_borrandolo(ana: Con):
    maria = ana.person("María")
    r = ana.c.post(f"/partners/{maria}/opening", json={"side": "i_owe", "currency": "PEN", "amount": "80.00",
                                                      "date": HACE_MESES})
    assert r.status_code == 201, r.text
    assert ana.detail(maria)["i_owe"][0]["ref"] == "Saldo inicial"
    move = r.json()["move_id"]
    assert ana.c.put(f"/moves/{move}", json={"kind": "repay", "account_id": ana.bcp, "amount": "1.00",
                                             "partner_id": maria}).status_code == 400
    assert ana.c.delete(f"/moves/{move}").status_code == 204
    assert ana.detail(maria)["i_owe"] == []


def test_saldo_inicial_con_persona_reglas(ana: Con):
    luis = ana.person("Luis")
    manana = (HOY + timedelta(days=1)).isoformat()
    r = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "PEN", "amount": "5", "date": manana})
    assert r.json()["detail"] == "Un saldo inicial es de hoy o de antes: elige otra fecha"
    r = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "EUR", "amount": "5"})
    assert r.json()["detail"].startswith("No usas EUR")
    r = ana.c.post(f"/partners/{luis}/opening", json={"side": "owes_me", "currency": "USD", "amount": "10",
                                                     "rate": "3.70"})
    assert r.status_code == 201, r.text
    assert ana.detail(luis)["partner"]["owes_me"][0]["currency"] == "USD"


def test_cobro_de_250_para_10_20_y_870_la_ultima_queda_a_medias(ana: Con):
    """El caso de Dany (15-dic): le devuelven S/ 250 y marca, en orden, las de 10, 20 y 870."""
    sandra = ana.person("Sandra")
    for dias, monto in ((3, "870.00"), (2, "10.00"), (1, "20.00")):
        ana.register(kind="lend", account_id=ana.bcp, amount=monto, partner_id=sandra,
                     date=(HOY - timedelta(days=dias)).isoformat())
    d870, d10, d20 = [i["line_id"] for i in ana.detail(sandra)["owes_me"]]
    pago = ana.register(kind="collect", account_id=ana.bcp, amount="250.00", partner_id=sandra,
                        debt_line_ids=[d10, d20, d870])
    assert pago["summary"]["amount"] == "250.00"
    assert [(i["line_id"], i["open"]) for i in ana.detail(sandra)["owes_me"]] == [(d870, "650.00")]
