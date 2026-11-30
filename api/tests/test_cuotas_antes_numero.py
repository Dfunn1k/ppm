"""Las cuotas de antes de PPM con su número real (0048, decisión «Cuotas de antes de PPM con su número
real», 30-nov, opción A). El caso de Dany: la Stanley, S/ 338.80 en 3 cuotas, de la que solo quedaba la
3/3 de S/ 112.94 en el corte del 10 dic. Por dentro el plan sigue de 1 a n; lo que se muestra y lo que
se busca en el estado de cuenta es la de adentro más las facturadas antes de PPM."""

from datetime import date
from decimal import Decimal

import psycopg
import pytest

from app import card_pdf, card_statements
from tests.test_asientos import cur
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas import ana, visa  # noqa: F401
from tests.test_tarjetas_api import Con


@pytest.fixture
def dany() -> Con:
    return Con()


def stanley(c: Con, **extra) -> tuple[int, dict]:
    card = c.card(name="Visa Platinum", closing_day=10, last4="1020")["account"]["id"]
    r = c.c.post(f"/cards/{card}/installments", json={"currency": "PEN", "each": "112.94", "n": 1, "ref": "Stanley", **extra})
    assert r.status_code == 201, r.text
    return card, r.json()


def test_la_tarjeta_y_el_detalle_dicen_cuota_3_de_3(dany: Con):
    card, d = stanley(dany, of=3)
    plan = next(p for p in d["plans"] if p["name"] == "Stanley")
    assert (plan["n_installments"], plan["billed"], plan["opening"]) == (3, 2, True)   # la barra: 2 de 3 llenas
    item = next(i for c in d["cycles"] for i in c["items"] if i["ref"] == "Stanley")
    assert (item["sequence"], item["n_installments"]) == (3, 3)
    m = dany.c.get(f"/moves/{plan['move_id']}").json()["plan"]
    assert (m["n_installments"], m["prior"], [x["sequence"] for x in m["lines"]]) == (3, 2, [3])


def test_sin_decir_de_cuantas_era_es_como_antes(dany: Con):
    card, d = stanley(dany)
    plan = next(p for p in d["plans"] if p["name"] == "Stanley")
    assert (plan["n_installments"], plan["billed"]) == (1, 0)
    m = dany.c.get(f"/moves/{plan['move_id']}").json()["plan"]
    assert (m["n_installments"], m["prior"], [x["sequence"] for x in m["lines"]]) == (1, 0, [1])


def test_no_puede_ser_de_menos_cuotas_de_las_que_faltan(dany: Con):
    card = dany.card(name="Visa Platinum", closing_day=10)["account"]["id"]
    r = dany.c.post(f"/cards/{card}/installments", json={"currency": "PEN", "each": "50", "n": 4, "ref": "Laptop", "of": 3})
    assert r.status_code == 400
    assert r.json()["detail"] == "La compra era de tantas cuotas como faltan o más, hasta 60"


def diciembre() -> card_pdf.ParsedStatement:
    """El estado del 11/11 al 10/12/26: solo la cuota 3/3 de la Stanley (MP*KYTPROYECTOS)."""
    return card_pdf.ParsedStatement(
        "BBVA", "1020", date(2026, 11, 11), date(2026, 12, 10), date(2027, 1, 7), Decimal("3300"), Decimal("112.94"),
        Decimal("3187.06"), [card_pdf.ParsedCurrency("PEN", Decimal("112.94"), Decimal("112.94"), Decimal("0"))],
        [card_pdf.ParsedLine(date(2026, 12, 10), "Cuota 3/3 MP*KYTPROYECTOS", Decimal("112.94"), "PEN")],
        [card_pdf.ParsedInstallment(date(2026, 9, 12), "MP*KYTPROYECTOS", "PEN", Decimal("338.80"), 3, 3,
                                    Decimal("112.94"), Decimal("0"), Decimal("112.94"))])


@pytest.mark.parametrize(("of", "matches"), [(3, True), (None, False)])
def test_la_cuota_3_de_3_del_banco_empareja_con_la_stanley(ana: psycopg.Connection, of, matches):  # noqa: F811
    """Con «era de 3», la fila 3/3 del «Detalle plan cuotas» es la Stanley; como «1 de 1», no lo era."""
    ana.execute("SELECT set_config('ppm.today', '2026-11-30', false)")
    card = visa(ana, closing_day=10)
    move = ana.execute("SELECT post_card_installments_opening(%s, %s, 112.94, 1, 'Stanley', 1, user_today(), %s)",
                       (card, cur(ana, "PEN"), of)).fetchone()[0]
    plan = ana.execute("SELECT id FROM account_installment_plan WHERE move_id = %s", (move,)).fetchone()[0]
    assert ana.execute("SELECT closing_date FROM account_installment_plan_line WHERE plan_id = %s",
                       (plan,)).fetchone()[0] == date(2026, 12, 10)
    ana.execute("SET CONSTRAINTS ALL IMMEDIATE")
    ana.execute("SET CONSTRAINTS ALL DEFERRED")
    ana.execute("SELECT set_config('ppm.today', '2026-12-15', false)")
    card_statements._save(ana, card, diciembre(), None)
    found = ana.execute("SELECT plan_id FROM account_credit_card_statement_installment WHERE card_account_id = %s",
                        (card,)).fetchone()[0]
    assert (found == plan) is matches
