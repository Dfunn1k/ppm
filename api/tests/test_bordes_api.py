"""Bordes que encontró el mutation testing (paso 4 de la red de pruebas, 13-dic): caminos que ninguna
prueba recorría, o que recorría sin mirar el resultado. Cada prueba dice qué error sembrado atrapa."""

import datetime as dt
from decimal import Decimal

import psycopg

from app.db import scalar
from app.moves import _add_months
from tests.conftest import owner_url
from tests.test_diferidos_api import INICIO
from tests.test_movimientos_api import HOY, borrar_usuarios_de_prueba  # noqa: F401
from tests.test_personas_api import ANTEAYER, AYER, Con, ana  # noqa: F401

NADA = 2_000_000_000            # un id que no existe


def error(r) -> tuple[int, str]:
    return r.status_code, r.json()["detail"]


# --- Confirmar un cobro, un pago o una devolución que ya pasa de lo que hay ---------------------------

def confirmar(ana: Con, move_id: int):
    return ana.c.post(f"/moves/{move_id}/state", json={"pending": False})


def test_confirmar_un_cobro_que_ya_pasa_de_la_deuda(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=sandra, date=ANTEAYER)
    esperando = ana.register(kind="collect", account_id=ana.bcp, amount="50.00", partner_id=sandra, pending=True)
    ana.register(kind="collect", account_id=ana.bcp, amount="30.00", partner_id=sandra)
    assert error(confirmar(ana, esperando["summary"]["id"])) == (400, (
        "Sandra te debe S/ 20.00. Escribe hasta S/ 20.00; si te dio de más, "
        "registra el resto como «Me prestaron» o «Me dio para guardar»"))


def test_confirmar_un_pago_que_ya_pasa_de_lo_que_debes(ana: Con):
    maria = ana.person("María López")
    ana.register(kind="borrow", account_id=ana.bcp, amount="50.00", partner_id=maria, date=ANTEAYER)
    esperando = ana.register(kind="repay", account_id=ana.bcp, amount="50.00", partner_id=maria, pending=True)
    ana.register(kind="repay", account_id=ana.bcp, amount="30.00", partner_id=maria)
    assert error(confirmar(ana, esperando["summary"]["id"])) == (400, (
        "Le debes S/ 20.00 a María. Escribe hasta S/ 20.00; si le diste de más, "
        "registra el resto como «Le presté a alguien»"))


def test_confirmar_una_devolucion_que_ya_pasa_de_lo_que_guardas(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="custody_in", account_id=ana.bcp, amount="50.00", partner_id=sandra, date=ANTEAYER)
    esperando = ana.register(kind="custody_out", account_id=ana.bcp, amount="50.00", partner_id=sandra, pending=True)
    ana.register(kind="custody_out", account_id=ana.bcp, amount="30.00", partner_id=sandra)
    assert error(confirmar(ana, esperando["summary"]["id"])) == (
        400, "Guardas S/ 20.00 de Sandra. Escribe hasta S/ 20.00")


# --- Elegir qué deuda cancela un cobro ---------------------------------------------------------------

def test_elegir_una_deuda_de_menos_de_un_sol(ana: Con):
    sandra = ana.person("Sandra")
    ana.register(kind="lend", account_id=ana.bcp, amount="30.00", partner_id=sandra, date=ANTEAYER)
    ana.register(kind="lend", account_id=ana.bcp, amount="0.50", partner_id=sandra, date=AYER)
    chica = ana.detail(sandra)["owes_me"][1]["line_id"]
    ana.register(kind="collect", account_id=ana.bcp, amount="0.50", partner_id=sandra, debt_line_id=chica)
    assert [i["open"] for i in ana.detail(sandra)["owes_me"]] == ["30.00"]


def test_elegir_una_deuda_que_no_es_de_esa_persona(ana: Con):
    sandra, beto = ana.person("Sandra"), ana.person("Beto")
    ana.register(kind="lend", account_id=ana.bcp, amount="30.00", partner_id=sandra)
    ana.register(kind="lend", account_id=ana.bcp, amount="40.00", partner_id=beto)
    de_beto = ana.detail(beto)["owes_me"][0]["line_id"]
    for linea in (de_beto, NADA):
        assert ana.fails(kind="collect", account_id=ana.bcp, amount="10.00", partner_id=sandra,
                         debt_line_id=linea) == "Esa deuda no es de esta persona o ya está pagada"


# --- Lo que no existe ----------------------------------------------------------------------------------

def test_lo_que_no_existe_no_se_encuentra(ana: Con):
    assert error(ana.c.put(f"/moves/{NADA}/with-partner", json={"partner_id": None})) == \
        (404, "No encontramos ese movimiento")
    assert error(ana.c.put(f"/move-lines/{NADA}/maturity", json={"date": None})) == (404, "No encontramos esa deuda")
    gasto = ana.register(kind="expense", account_id=ana.bcp, amount="10.00",
                         splits=[{"category_id": ana.cat["Hogar"], "amount": "10.00"}])["summary"]["id"]
    assert error(ana.c.post(f"/moves/{gasto}/deferral/cancel", json={})) == \
        (404, "Ese movimiento no está repartido en el tiempo")
    t = ana.register(kind="transfer", account_id=ana.bcp, to_account_id=ana.efectivo, amount="10")["summary"]["id"]
    assert error(ana.c.put(f"/moves/{t}/with-partner", json={"partner_id": ana.person("Juan")})) == \
        (400, "Este movimiento no tiene categoría: «Con quién» va en un gasto o un ingreso")


# --- El asiento manual ---------------------------------------------------------------------------------

def test_lo_que_no_va_en_un_asiento_manual(ana: Con):
    gastos = ana.c.get("/categories", params={"kind": "expense"}).json()["groups"][0]
    with psycopg.connect(owner_url()) as c:
        saldos = scalar(c, "SELECT a.id FROM account_account a JOIN res_users u ON u.id = a.user_id"
                           " WHERE u.id = %s AND a.system_role = 'opening'", (ana.c.get("/me").json()["id"],))

    def manual(cuenta, **linea):
        return ana.fails(kind="manual", lines=[{"account_id": ana.bcp, "credit": "5.00"},
                                               {"account_id": cuenta, **(linea or {"debit": "5.00"})}])

    r = ana.c.post("/moves", json={"kind": "manual", "lines": [{"account_id": ana.bcp, "credit": "5.00"},
                                                               {"account_id": NADA, "debit": "5.00"}]})
    assert error(r) == (404, "No encontramos una de las cuentas")
    assert manual(gastos["id"]) == f"«{gastos['name']}» agrupa otras: elige una de ellas"
    assert manual(saldos) == "Un saldo inicial se corrige desde su cuenta"
    assert manual(ana.bbva) == "El asiento manual va en PEN: «BBVA $» es en USD"
    assert manual(ana.cat["Hogar"], debit="0", credit="0") == \
        "Cada línea va en «Entra a» o en «Sale de», con un monto mayor que cero"
    assert manual(ana.cat["Hogar"], debit="5.00", credit="5.00") == \
        "Cada línea va en «Entra a» o en «Sale de», con un monto mayor que cero"


# --- Cancelar lo que falta de un reparto ---------------------------------------------------------------

def repartido(ana: Con, desde=INICIO, meses=12, **extra) -> int:
    d = ana.register(kind="expense", account_id=ana.bcp, amount="1200.00", date=desde.isoformat(), ref="SOAT",
                     splits=[{"category_id": ana.cat["Seguro vehicular"], "amount": "1200.00"}],
                     deferral={"method": "months", "months": meses}, **extra)
    return d["summary"]["id"]


def cancelar(ana: Con, move: int, **body):
    return ana.c.post(f"/moves/{move}/deferral/cancel", json=body)


def test_lo_que_no_se_puede_cancelar_de_un_reparto(ana: Con):
    assert error(cancelar(ana, repartido(ana, pending=True))) == (400, "Confírmalo primero: todavía no empezó a contar")
    viejo = repartido(ana, desde=_add_months(INICIO, -1), meses=2)            # las dos partes ya contaron
    assert error(cancelar(ana, viejo)) == (400, "Ya contaron todas las partes: no queda nada que cancelar")
    move = repartido(ana)
    ultima = _add_months(INICIO, 2)                                          # la tercera parte, la última que contó
    assert error(cancelar(ana, move, date=(ultima - dt.timedelta(days=1)).isoformat())) == \
        (400, f"Ese día es antes de la parte del {ultima:%d/%m/%Y}, que ya contó")
    tarjeta = ana.c.post("/cards", json={"name": "Visa", "closing_day": 20, "credit_limit": "5000"}).json()["account"]["id"]
    assert error(cancelar(ana, move, refund="100", account_id=tarjeta)) == \
        (400, "Elige una cuenta, no una tarjeta: si volvió a la tarjeta, regístralo como reembolso")
    assert error(cancelar(ana, move, refund="100")) == (400, "Elige la cuenta adonde entró")
    adelanto = ana.register(kind="income", account_id=ana.bcp, amount="600.00", date=INICIO.isoformat(), ref="Adelanto",
                            splits=[{"category_id": ana.cat["Salario y facturas"], "amount": "600.00"}],
                            deferral={"method": "months", "months": 6})["summary"]["id"]
    assert error(cancelar(ana, adelanto, refund="100")) == (400, "Elige la cuenta de donde salió")


def test_lo_devuelto_en_dolares_de_un_reparto_en_soles(ana: Con):
    """Pagaste en soles y te devolvieron dólares: valen lo del tipo de ese día, sin diferencia de cambio."""
    r = cancelar(ana, repartido(ana), refund="100", account_id=ana.bbva, rate="3.80")
    assert r.status_code == 200, r.text
    c = r.json()["deferral"]["canceled"]
    assert (c["refund"], c["rest"], c["fx"]) == ("380.00", "520.00", "0.00")


def test_una_ganancia_de_cambio_de_centimos_tambien_es_ganancia(ana: Con):
    d = ana.register(kind="expense", account_id=ana.bbva, amount="300.00", rate="3.70", date=INICIO.isoformat(),
                     ref="Seguro de viaje", splits=[{"category_id": ana.cat["Seguro vehicular"], "amount": "300.00"}],
                     deferral={"method": "months", "months": 12})
    r = cancelar(ana, d["summary"]["id"], refund="5", account_id=ana.bbva, rate="3.80")
    assert r.status_code == 200, r.text
    c = r.json()["deferral"]["canceled"]
    assert c["fx"] == "0.50"                                     # US$ 5 valían S/ 18.50 y volvieron S/ 19.00
    s = ana.c.get(f"/moves/{c['move_id']}").json()
    assert ("Ganancia por tipo de cambio", "0.00", "0.50") in {(x["account"], x["debit"], x["credit"]) for x in s["lines"]}


# --- Personas: compensar, dar por perdido y lo de antes de PPM -----------------------------------------

def test_lo_que_no_existe_de_una_persona(ana: Con):
    assert error(ana.c.patch(f"/partners/{NADA}", json={"name": "Nadie"})) == (404, "No encontramos a esa persona")
    assert error(ana.c.post(f"/partners/{NADA}/write-off")) == (404, "No encontramos a esa persona")


def test_compensar_tambien_en_dolares(ana: Con, dolar_conocido):
    """En soles solo te debe (no hay qué compensar), en dólares se deben los dos: compensa los dólares."""
    tia = ana.person("Tía Rosa")
    ana.register(kind="lend", account_id=ana.bcp, amount="20.00", partner_id=tia)
    ana.register(kind="lend", account_id=ana.bbva, amount="30.00", rate="3.70", partner_id=tia)
    ana.register(kind="borrow", account_id=ana.bbva, amount="10.00", rate="3.70", partner_id=tia)
    r = ana.c.post(f"/partners/{tia}/offset")
    assert r.status_code == 201, r.text
    d = ana.detail(tia)
    assert sorted((i["currency"], i["open"]) for i in d["owes_me"]) == [("PEN", "20.00"), ("USD", "20.00")]
    assert d["i_owe"] == []
    m = ana.c.get(f"/moves/{r.json()['move_id']}").json()
    assert {x["amount"] for x in m["lines"]} == {"10.00", "-10.00"}           # US$ 10 de cada lado
    en_soles = {x["debit"] for x in m["lines"]} - {"0.00"}
    assert len(en_soles) == 1 and Decimal(en_soles.pop()) > 10                  # el mismo valor, pasado a soles
    assert ana.c.post(f"/partners/{ana.person('Nadie')}/offset").status_code == 400


def test_dar_por_perdido_lo_que_debe_en_dos_monedas(ana: Con):
    luis = ana.person("Luis Pérez")
    assert error(ana.c.post(f"/partners/{luis}/write-off")) == (400, "Luis no te debe nada")
    ana.register(kind="lend", account_id=ana.bcp, amount="50.00", partner_id=luis)
    ana.register(kind="lend", account_id=ana.bbva, amount="10.00", rate="3.70", partner_id=luis)
    r = ana.c.post(f"/partners/{luis}/write-off")
    assert r.status_code == 201, r.text
    assert ana.detail(luis)["owes_me"] == []                                   # las dos monedas
    m = ana.c.get(f"/moves/{r.json()['move_id']}").json()
    incobrable = sum(Decimal(x["debit"]) for x in m["lines"])
    assert incobrable == Decimal("87.00")                                      # 50 + 10 × 3.70, en un solo asiento


def test_lo_que_le_debias_en_dolares_antes_de_ppm(ana: Con, dolar_conocido):
    maria = ana.person("María López")
    r = ana.c.post(f"/partners/{maria}/opening", json={"side": "i_owe", "currency": "USD", "amount": "40.00",
                                                      "date": AYER})
    assert r.status_code == 201, r.text
    assert [(i["currency"], i["open"]) for i in ana.detail(maria)["i_owe"]] == [("USD", "40.00")]


# --- Pagar en otra moneda y elegir la deuda al pagar ---------------------------------------------------

def test_pagar_en_dolares_lo_que_debo_en_soles(ana: Con):
    tia = ana.person("Tía Rosa")
    ana.register(kind="borrow", account_id=ana.bcp, amount="100", partner_id=tia, date=AYER)
    pago = ana.register(kind="repay", account_id=ana.bbva, amount="27", rate="3.70", partner_id=tia,
                        debt_currency="PEN", debt_amount="100")
    s = pago["summary"]
    assert (s["to_currency"], s["to_amount"], s["fx"]) == ("PEN", "100.00", "0.10")   # 27 × 3.70 = 99.90
    assert ana.balance(ana.bbva) == "173.00"
    assert ana.detail(tia)["partner"]["i_owe"] == []


def test_elegir_que_deuda_pago_aunque_sea_de_centimos(ana: Con):
    maria = ana.person("María López")
    ana.register(kind="borrow", account_id=ana.bcp, amount="30.00", partner_id=maria, date=ANTEAYER)
    ana.register(kind="borrow", account_id=ana.bcp, amount="0.50", partner_id=maria, date=AYER)
    chica = ana.detail(maria)["i_owe"][1]["line_id"]
    ana.register(kind="repay", account_id=ana.bcp, amount="0.50", partner_id=maria, debt_line_id=chica)
    assert [i["open"] for i in ana.detail(maria)["i_owe"]] == ["30.00"]


def test_mas_de_lo_que_falta_en_un_asiento_manual(ana: Con):
    assert ana.fails(kind="manual", lines=[{"account_id": ana.bcp, "credit": "5.00"}]) == \
        "Un asiento manual necesita al menos dos líneas"
    assert ana.fails(kind="manual", lines=[{"account_id": ana.bcp, "credit": "100.00"},
                                           {"account_id": ana.cat["Hogar"], "debit": "120.00"}]) == \
        "Falta S/ 20.00 en «Sale de» para que cuadre"

