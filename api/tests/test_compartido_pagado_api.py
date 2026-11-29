"""Quién ya pagó en un gasto compartido: el detalle trae lo que falta de cada parte y los cobros que la
cancelan, para marcar a quien ya pagó (decisión «Quién ya pagó en un gasto compartido», 29-nov)."""

import pytest

from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_personas_api import Con


@pytest.fixture
def ana() -> Con:
    return Con()


def test_cada_persona_trae_lo_que_falta_y_sus_cobros(ana: Con):
    luis, rosa, jorge = ana.person("Luis Pérez"), ana.person("Rosa Díaz"), ana.person("Jorge Salas")
    # Luis ya te debía de antes: su cobro sin elegir deuda va a lo más antiguo
    ana.register(kind="lend", account_id=ana.bcp, amount="100.00", partner_id=luis, date="2026-01-05")
    m = ana.register(kind="expense", account_id=ana.bcp, amount="160.00", ref="Pollada del sábado",
                     splits=[{"category_id": ana.cat["Restaurantes y delivery"], "amount": "40.00"},
                             {"partner_id": luis, "amount": "40.00"}, {"partner_id": rosa, "amount": "40.00"},
                             {"partner_id": jorge, "amount": "40.00"}])
    move_id = m["summary"]["id"]
    ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=rosa)
    ana.register(kind="collect", account_id=ana.bcp, amount="15.00", partner_id=jorge)
    ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=luis)

    d = ana.c.get(f"/moves/{move_id}").json()
    owed = {x["partner_id"]: x for x in d["lines"] if x["partner_id"]}
    assert {p: x["residual"] for p, x in owed.items()} == {luis: "40.00", rosa: "0.00", jorge: "25.00"}
    paid = sorted((x["debt_line_id"], x["amount"]) for x in d["settled"])
    assert paid == sorted([(owed[rosa]["line_id"], "40.00"), (owed[jorge]["line_id"], "15.00")])
    assert all(x["residual"] is None for x in d["lines"] if not x["partner_id"])

    # Cobrar desde la fila: con la deuda elegida, el pago de Luis va a la pollada
    ana.register(kind="collect", account_id=ana.bcp, amount="40.00", partner_id=luis, debt_line_id=owed[luis]["line_id"])
    d = ana.c.get(f"/moves/{move_id}").json()
    assert {x["partner_id"]: x["residual"] for x in d["lines"] if x["partner_id"]}[luis] == "0.00"


def test_por_confirmar_no_trae_lo_que_falta(ana: Con):
    rosa = ana.person("Rosa Díaz")
    m = ana.register(kind="expense", account_id=ana.bcp, amount="80.00", pending=True,
                     splits=[{"category_id": ana.cat["Restaurantes y delivery"], "amount": "40.00"},
                             {"partner_id": rosa, "amount": "40.00"}])
    d = ana.c.get(f"/moves/{m['summary']['id']}").json()
    assert [x["residual"] for x in d["lines"] if x["partner_id"]] == [None]
