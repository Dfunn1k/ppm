"""Los cargos del banco al importar el estado de cuenta (decisión «Cargos del banco al importar el estado
de cuenta», 29-nov): el desgravamen por confirmar se confirma con el monto del banco en la fecha de corte,
si no hay ninguno se registra, si ya está con ese monto no se toca y si hay otro monto se pregunta.
Nunca quedan dos. El caso de Dany: Visa Qore, corte 25 nov, desgravamen S/ 6.73."""

import psycopg
import pytest

from tests.conftest import owner_url
from tests.test_estado_de_cuenta_api import upload
from tests.test_estado_saldo_anterior_api import CORTE, NOVIEMBRE, by, desgravamen, noviembre, pdf  # noqa: F401
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con


@pytest.fixture
def ana() -> Con:
    return Con()


def con_desgravamen(ana: Con, **kw) -> int:
    """Noviembre en PPM sin el desgravamen del 25 nov registrado a mano."""
    return noviembre(ana, cargo=False, **kw)


def por_confirmar(ana: Con, card: int) -> int:
    """El cargo que se repite «Seguro de desgravamen», con su por confirmar del 25 nov (el último monto, 2.41)."""
    assert ana.c.post(f"/cards/{card}/charges", json={"kind": "insurance", "amount": "2.41"}).status_code == 201
    with psycopg.connect(owner_url()) as c:
        c.execute("""UPDATE account_recurring r SET date_start = %s, generated_until = NULL
                      WHERE r.bank_charge AND EXISTS (SELECT 1 FROM account_recurring_line t
                                                       WHERE t.recurring_id = r.id AND t.account_id = %s)""",
                  (CORTE, card))
    ana.c.get("/me")    # al abrir la app sale el por confirmar
    drafts = [m for d in ana.c.get("/moves", params={"month": "2026-11"}).json()["days"] for m in d["moves"]
              if not m["posted"] and m["ref"] == "Seguro de desgravamen"]
    assert [(m["date"], m["amount"]) for m in drafts] == [(CORTE, "2.41")]
    return drafts[0]["id"]


def desgravamenes(ana: Con, card: int) -> list[tuple[str, str, bool]]:
    month = ana.c.get("/moves", params={"month": "2026-11"}).json()
    return sorted((m["ref"], m["amount"], m["posted"]) for d in month["days"] for m in d["moves"]
                  if "esgravamen" in m["ref"])


def fee(r: dict) -> dict:
    [f] = r["fees"]
    return f


def test_el_por_confirmar_se_confirma_con_el_monto_del_banco(ana: Con, pdf):
    card = con_desgravamen(ana)
    move = por_confirmar(ana, card)
    r = upload(ana, card, NOVIEMBRE)
    f = fee(r)
    assert (f["settled"], f["move_id"], f["amount"], f["ref"], f["date"]) == \
        ("confirmed", move, "6.73", "Seguro de desgravamen", CORTE)
    assert desgravamenes(ana, card) == [("Seguro de desgravamen", "6.73", True)]
    # Cuadran los cargos y el próximo sugiere el monto del banco
    assert not any(e.startswith("Cargos del banco") for e in r["explanations"])
    assert ana.detail(card)["charges"][0]["amount"] == "6.73"


def test_sin_ninguno_lo_registra_en_la_fecha_de_corte(ana: Con, pdf):
    card = con_desgravamen(ana)
    r = upload(ana, card, NOVIEMBRE)
    assert fee(r)["settled"] == "created"
    assert desgravamenes(ana, card) == [("Seguro de desgravamen", "6.73", True)]


def test_el_registrado_a_mano_con_el_mismo_monto_no_se_duplica(ana: Con, pdf):
    card = noviembre(ana)      # «Desgravamen» S/ 6.73 del 25 nov, a mano
    r = upload(ana, card, NOVIEMBRE)
    assert fee(r)["settled"] == "existing"
    assert desgravamenes(ana, card) == [("Desgravamen", "6.73", True)]
    upload(ana, card, NOVIEMBRE)       # importarlo de nuevo tampoco
    assert desgravamenes(ana, card) == [("Desgravamen", "6.73", True)]


def test_con_otro_monto_pregunta_y_cambiarlo_omite_el_por_confirmar(ana: Con, pdf):
    card = con_desgravamen(ana)
    desgravamen(ana, card, "5.00", CORTE)
    por_confirmar(ana, card)
    r = upload(ana, card, NOVIEMBRE)
    f = fee(r)
    assert (f["settled"], f["ppm_amount"]) == ("differs", "5.00")
    assert desgravamenes(ana, card) == [("Desgravamen", "5.00", True), ("Seguro de desgravamen", "2.41", False)]
    assert not any("Agrega el que falta" in e for e in r["explanations"])

    r = ana.c.post(f"/cards/{card}/statements/{CORTE}/fees/{f['id']}", json={"use_bank": True})
    assert r.status_code == 200, r.text
    assert fee(r.json())["settled"] == "existing"
    assert desgravamenes(ana, card) == [("Desgravamen", "6.73", True)]     # nunca quedan dos


def test_dejarlo_asi(ana: Con, pdf):
    card = con_desgravamen(ana)
    desgravamen(ana, card, "5.00", CORTE)
    f = fee(upload(ana, card, NOVIEMBRE))
    r = ana.c.post(f"/cards/{card}/statements/{CORTE}/fees/{f['id']}", json={"use_bank": False}).json()
    assert fee(r)["settled"] == "kept"
    assert desgravamenes(ana, card) == [("Desgravamen", "5.00", True)]
    assert "Cargos del banco en S/: los dejaste como están, con S/ 1.73 de diferencia con el banco." in r["explanations"]


def test_en_un_periodo_cerrado_no_se_registra(ana: Con, pdf):
    card = con_desgravamen(ana)
    with psycopg.connect(owner_url()) as c:
        c.execute("UPDATE res_users SET lock_date = %s WHERE id = (SELECT user_id FROM account_account WHERE id = %s)",
                  (CORTE, card))
    r = upload(ana, card, NOVIEMBRE)
    assert fee(r)["settled"] == "locked"
    assert desgravamenes(ana, card) == []
    assert any("cae en un periodo cerrado" in e for e in r["explanations"])
