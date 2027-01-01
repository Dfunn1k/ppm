"""El pago dirigido y la cuota del mes (0057). El caso de Dany: una compra de S/ 1,450.23 del 29/11 en 6 cuotas,
un pago dirigido de S/ 500.00 el 20/12 y el banco que igual cobra la cuota 1/6 (241.70) en el corte del 27/12;
después faltan S/ 708.53."""

from datetime import date
from decimal import Decimal

import psycopg
import pytest

from app import card_pdf, db
from app.card_pdf import ParsedCurrency, ParsedInstallment, ParsedLine, ParsedStatement
from app.db import act_as_user
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con

D = Decimal
CORTE = date(2026, 12, 27)


class Caso(Con):
    """Ana con su tarjeta (corte el 25) y un reloj que se mueve."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.hoy = "2026-11-29"

        def con_reloj(conn: psycopg.Connection, user_id: int) -> None:
            act_as_user(conn, user_id)
            conn.execute("SELECT set_config('ppm.today', %s, true)", (self.hoy,))
        monkeypatch.setattr(db, "act_as_user", con_reloj)
        super().__init__()
        self.monkeypatch = monkeypatch
        self.visa = self.card(name="Visa Qore", closing_day=25, last4="1111")["account"]["id"]

    def cocina(self, kind: str = "lend", **extra) -> int:
        who = ({"partner_id": self.c.post("/partners", json={"name": "Mamá"}).json()["id"]} if kind == "lend"
               else {"splits": [{"category_id": self.cat["Hogar"], "amount": "1450.23"}]})
        return self.register(kind=kind, account_id=self.visa, amount="1450.23", installments=6, ref="Cocina Samsung",
                             date="2026-11-29", **who, **extra)["summary"]["id"]

    def plan(self, move: int) -> dict:
        return self.c.get(f"/moves/{move}").json()["plan"]

    def paga(self, move: int, status: int = 200, **body) -> dict:
        r = self.c.post(f"/plans/{self.plan(move)['plan_id']}/prepay",
                        json={"amount": "500.00", "account_id": self.bcp, "mode": "next", **body})
        assert r.status_code == status, r.text
        return r.json()

    def faltan(self, move: int) -> list[str]:
        return [str(D(x["principal"]) - D(x["prepaid"])) for x in self.plan(move)["lines"]]

    def importa(self, total: str = "241.70", sequence: int = 1, closing: date = CORTE, desde: date = date(2026, 11, 26),
                interest: str = "0.00", n: int = 6) -> dict:
        t, i = D(total), D(interest)
        st = ParsedStatement("BCP", "1111", desde, closing, None, D(5000), D(0), D(5000),
                             [ParsedCurrency("PEN", subtotal=t, billed=t)],
                             [ParsedLine(closing, "CUOTA DEL MES", t, "PEN", "move")],
                             [ParsedInstallment(date(2026, 11, 29), "SAMSUNG", "PEN", D("1450.23"), sequence, n, t - i, i, t)])
        self.monkeypatch.setattr(card_pdf, "parse_pdf", lambda data, password=None: st)
        r = self.c.post(f"/cards/{self.visa}/statements", files={"file": ("a.pdf", b"x", "application/pdf")})
        assert r.status_code == 201, r.text
        return r.json()


@pytest.fixture
def caso(monkeypatch: pytest.MonkeyPatch) -> Caso:
    return Caso(monkeypatch)


def por_pagar(caso: Caso) -> tuple[str, str]:
    (s,) = [x for x in caso.detail(caso.visa)["status"] if x["currency"] == "PEN"]
    return s["to_pay"], s["unbilled"]


def test_el_pago_baja_las_que_siguen_y_la_del_mes_se_cobra(caso: Caso):
    move = caso.cocina()
    caso.hoy = "2026-12-20"
    caso.paga(move)
    assert caso.faltan(move) == ["241.71", "0.00", "0.00", "225.13", "241.71", "241.68"]
    caso.hoy = "2026-12-31"
    assert por_pagar(caso) == ("241.71", "708.52")

    r = caso.importa()                                     # con el céntimo del banco
    assert (r["installments"][0]["move_id"], r["installments"][0]["differs"]) == (move, None)
    assert caso.faltan(move) == ["241.70", "0.00", "0.00", "225.13", "241.70", "241.70"]
    assert por_pagar(caso) == ("241.70", "708.53")
    assert not any("pago dirigido" in e for e in r["explanations"])
    assert "Total facturado en S/: cuadra al céntimo." in r["explanations"]


@pytest.mark.parametrize("mode", ["next", "smaller"])
def test_un_pago_que_ya_tacho_la_cuota_del_mes_se_acomoda_al_importar(caso: Caso, mode: str):
    """Lo registrado antes de este cambio: PPM daba la cuota 1 por cubierta."""
    move = caso.cocina()
    debe = caso.detail(caso.visa)["status"][0]["total_debt"]
    caso.hoy = "2026-12-20"
    caso.paga(move, mode=mode, bills_current=False)
    assert caso.faltan(move)[0] == ("0.00" if mode == "next" else "158.38")
    caso.hoy = "2026-12-31"

    for _ in range(2):                                     # reimportarlo no cambia nada más
        r = caso.importa()
        assert r["installments"][0]["move_id"] == move
        assert ("El banco cobró entera la cuota 1 de 6 de «Cocina Samsung»: tu pago dirigido pasó a las cuotas que siguen."
                in r["explanations"])
        faltan = caso.faltan(move)
        assert faltan[0] == "241.70" and sum(map(D, faltan)) == D("950.23")
        assert faltan[1:3] == (["0.00", "0.00"] if mode == "next" else ["141.71", "141.71"])
        assert por_pagar(caso) == ("241.70", "708.53")
    (pago,) = caso.plan(move)["prepayments"]
    assert (pago["amount"], pago["mode"]) == ("500.00", mode)
    # Deshacerlo devuelve las cuotas enteras, y la deuda de la tarjeta, la de antes
    assert caso.c.delete(f"/moves/{pago['move_id']}").status_code == 204
    assert sum(map(D, caso.faltan(move))) == D("1450.23") and {x["prepaid"] for x in caso.plan(move)["lines"]} == {"0.00"}
    assert caso.detail(caso.visa)["status"][0]["total_debt"] == debe


def test_si_el_banco_achico_las_cuotas_se_deja_igual(caso: Caso):
    """Dany no sabe cómo lo aplicó: lo dice la cuota 2 del estado siguiente (708.53 entre 5)."""
    move = caso.cocina()
    caso.hoy = "2026-12-20"
    caso.paga(move)
    caso.hoy = "2026-12-31"
    caso.importa()
    caso.hoy = "2027-01-31"
    r = caso.importa("141.70", 2, date(2027, 1, 27), date(2026, 12, 28))
    assert r["installments"][0]["move_id"] == move
    assert any("de otra forma: achicó las cuotas que quedaban" in e for e in r["explanations"])
    assert caso.faltan(move)[:2] == ["241.70", "141.70"] and sum(map(D, caso.faltan(move))) == D("950.23")
    assert caso.plan(move)["prepayments"][0]["mode"] == "smaller"


def test_una_compra_tuya_con_interes(caso: Caso):
    """Aquí el interés que no se cobra también sale de la cuota 1 y pasa a las que siguen, y el gasto cuadra."""
    move = caso.cocina("expense", installment_amount="260.00")
    caso.hoy = "2026-12-20"
    caso.paga(move, mode="smaller", remaining="1000.23", bills_current=False)
    caso.hoy = "2026-12-31"
    caso.detail(caso.visa)
    r = caso.importa("260.00", interest="30.00")
    assert r["installments"][0]["move_id"] == move and any("cobró entera la cuota 1 de 6" in e for e in r["explanations"])
    faltan = [D(x) for x in caso.faltan(move)]
    assert faltan[0] == 260 and sum(faltan) == D("1000.23")
    dia = caso.c.get("/moves", params={"month": "2026-12"}).json()
    (cuota,) = [m for d in dia["days"] for m in d["moves"] if m["part"] == 1]
    assert cuota["amount"] == "260.00"


def test_otra_cuota_que_no_es_ninguna_de_las_formas_queda_a_la_vista(caso: Caso):
    move = caso.cocina()
    caso.hoy = "2026-12-20"
    caso.paga(move)
    antes = caso.plan(move)["lines"]
    caso.hoy = "2026-12-31"
    r = caso.importa("199.99")
    assert r["installments"][0]["move_id"] is None
    assert [x["prepaid"] for x in caso.plan(move)["lines"]] == [x["prepaid"] for x in antes]


def test_el_centimo_del_redondeo_sin_pago_dirigido(caso: Caso):
    move = caso.cocina("expense")
    caso.hoy = "2026-12-31"
    r = caso.importa()
    assert r["installments"][0]["move_id"] == move
    assert caso.faltan(move) == ["241.70"] * 5 + ["241.73"]
    assert caso.importa()["installments"][0]["move_id"] == move


def test_en_un_mes_cerrado_la_cuota_no_cambia(caso: Caso):
    move = caso.cocina("expense")
    caso.hoy = "2026-12-31"
    caso.c.get("/me")                                      # al abrir la app, la cuota 1 queda en su corte (25/12)
    cierre = caso.c.put("/closing", json={"lock_date": "2026-12-30"})
    assert cierre.status_code == 200, cierre.text
    r = caso.importa()
    assert caso.faltan(move)[0] == "241.71" and r["installments"][0]["move_id"] is None


def test_lo_que_no_cabe(caso: Caso):
    move = caso.cocina()
    caso.hoy = "2026-12-20"
    assert caso.paga(move, 400, amount="1300.00")["detail"] == \
        "Con la cuota del mes aparte, no puede pasar de S/ 1,208.52"
    caso.paga(move, amount="1208.52")
    assert caso.paga(move, 400, amount="10.00")["detail"] == "Solo queda la cuota del mes, y el banco ya la va a cobrar"
    caso.paga(move, amount="241.71", bills_current=False)
    assert caso.plan(move)["remaining"] == "0.00"


def test_manda_la_fecha_del_pago_y_no_el_dia_en_que_se_anota(caso: Caso):
    """Un pago del 20/12 anotado en enero: la cuota 2 (25/01) no es la del mes del pago."""
    move = caso.cocina()
    caso.hoy = "2027-01-05"
    caso.paga(move, date="2026-12-20")
    assert caso.faltan(move)[:3] == ["241.71", "0.00", "0.00"]
