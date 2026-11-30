"""Una recurrente terminada (decisión «Una recurrente terminada», 29-nov): se puede volver a empezar desde la
próxima fecha o borrar; lo que ya registró se queda. El caso de Dany: terminó sin querer el desgravamen."""

import pytest

from tests.test_movimientos_api import HOY, borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con


@pytest.fixture
def ana() -> Con:
    return Con()


def desgravamen(ana: Con) -> tuple[int, int]:
    card = ana.card(closing_day=HOY.day)["account"]["id"]       # hoy es el corte: sale el de hoy
    d = ana.c.post(f"/cards/{card}/charges", json={"kind": "insurance", "amount": "6.73"}).json()
    return card, d["charges"][0]["id"]


def state(ana: Con, rid: int, action: str) -> int:
    return ana.c.post(f"/recurring/{rid}/state", json={"action": action}).status_code


def test_volver_a_empezar_una_terminada(ana: Con):
    card, rid = desgravamen(ana)
    assert state(ana, rid, "end") == 204
    assert ana.c.get(f"/recurring/{rid}").json()["row"]["state"] == "done"
    assert state(ana, rid, "restart") == 204
    r = ana.c.get(f"/recurring/{rid}").json()
    assert r["row"]["state"] == "active" and r["next"][0]["date"] > HOY.isoformat()   # desde la próxima fecha
    assert len(r["done"]) == 1                                                        # el de hoy sigue, uno solo
    [c] = ana.detail(card)["charges"]
    assert (c["name"], c["amount"], c["next_date"] is not None) == ("Seguro de desgravamen", "6.73", True)


def test_solo_vuelve_a_empezar_una_terminada(ana: Con):
    _, rid = desgravamen(ana)
    assert state(ana, rid, "restart") == 400


def test_borrar_una_terminada_deja_sus_movimientos(ana: Con):
    card, rid = desgravamen(ana)
    move = ana.c.get(f"/recurring/{rid}").json()["done"][0]["move_id"]
    assert ana.c.delete(f"/recurring/{rid}").status_code == 400          # activa: primero se termina
    assert state(ana, rid, "end") == 204
    assert ana.c.delete(f"/recurring/{rid}").status_code == 204
    assert ana.c.get(f"/recurring/{rid}").status_code == 404
    assert ana.detail(card)["charges"] == []
    assert ana.c.get(f"/moves/{move}").status_code == 200                 # lo registrado se queda


def test_con_fin_ya_cumplido_no_vuelve_a_empezar(ana: Con):
    body = {"move": {"kind": "expense", "account_id": ana.bcp, "amount": "10", "ref": "Una vez",
                     "splits": [{"category_id": ana.cat["Hogar"], "amount": "10"}]},
            "rule": {"interval": "month", "start": HOY.isoformat(), "end_type": "count", "max_count": 1}, "mode": "auto"}
    r = ana.c.post("/recurring", json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    ana.c.get("/me")
    assert ana.c.get(f"/recurring/{rid}").json()["row"]["state"] == "done"
    r = ana.c.post(f"/recurring/{rid}/state", json={"action": "restart"})
    assert r.status_code == 400 and "llegó a su fin" in r.json()["detail"]
