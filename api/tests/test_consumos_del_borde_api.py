"""Los consumos del borde (0058). El caso de Dany: el banco cerró el 27/12 (PPM esperaba el 25) y tres compras
del 26/12 (300, 60 y 120) no salieron en el estado de cuenta: salen en el siguiente, sin cambiar su fecha."""

from datetime import date
from decimal import Decimal

import pytest

from app import card_pdf
from app.card_pdf import ParsedCurrency, ParsedInstallment, ParsedLine, ParsedStatement
from tests.test_cuota_del_mes_api import Caso, caso, por_pagar  # noqa: F401
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401

D = Decimal
DIC, ENE = date(2026, 12, 27), date(2027, 1, 27)


def importa(caso: Caso, compras: list[tuple[str, str]], closing: date = DIC, desde: date = date(2026, 11, 26),
            cuotas: list[ParsedInstallment] | None = None, unread: list[str] | None = None) -> dict:
    total = sum((D(a) for _, a in compras), D(0))
    st = ParsedStatement("BCP", "1111", desde, closing, None, D(5000), total, D(5000) - total,
                         [ParsedCurrency("PEN", subtotal=total, billed=total, previous=D(0))],
                         [ParsedLine(date.fromisoformat(on), "TIENDA", D(a), "PEN", "move") for on, a in compras],
                         cuotas or [], unread or [])
    caso.monkeypatch.setattr(card_pdf, "parse_pdf", lambda data, password=None: st)
    r = caso.c.post(f"/cards/{caso.visa}/statements", files={"file": ("a.pdf", b"x", "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()


def ciclo(caso: Caso, closing: date) -> list[tuple[str, str]]:
    return sorted((i["date"], i["amount"]) for c in caso.detail(caso.visa)["cycles"] if c["closing_date"] == closing.isoformat()
                  for i in c["items"])


@pytest.fixture
def tres(caso: Caso) -> dict[str, int]:
    caso.hoy = "2026-12-31"
    return {a: caso.buy(caso.visa, a, on)["summary"]["id"]
            for on, a in (("2026-12-10", "80.00"), ("2026-12-26", "45.00"), ("2026-12-26", "300.00"), ("2026-12-26", "60.00"),
                          ("2026-12-26", "120.00"))}


def test_lo_que_el_banco_no_trae_pasa_al_ciclo_siguiente_con_su_fecha(caso: Caso, tres):
    for _ in range(2):                          # importarlo otra vez da lo mismo
        r = importa(caso, [("2026-12-10", "80.00"), ("2026-12-26", "45.00")])
        assert r["unmatched"] == []
        assert sorted((x["move_id"], x["amount"]) for x in r["deferred"]) == \
            sorted((tres[a], a) for a in ("300.00", "60.00", "120.00"))
        assert "Total facturado en S/: cuadra al céntimo." in r["explanations"]
        assert por_pagar(caso) == ("125.00", "480.00")
    assert ciclo(caso, DIC) == [("2026-12-10", "80.00"), ("2026-12-26", "45.00")]
    siguiente = caso.detail(caso.visa)["next_closing"]
    assert ciclo(caso, date.fromisoformat(siguiente)) == \
        [("2026-12-26", "120.00"), ("2026-12-26", "300.00"), ("2026-12-26", "60.00")]
    # La línea parte de lo que dijo el banco y suma lo que todavía no procesó
    assert caso.detail(caso.visa)["used"] == "605.00"
    assert caso.c.get(f"/moves/{tres['300.00']}").json()["summary"]["date"] == "2026-12-26"

    # En enero el banco los trae con su fecha y cuadra
    caso.hoy = "2027-01-31"
    r = importa(caso, [("2026-12-26", a) for a in ("300.00", "60.00", "120.00")], ENE, date(2026, 12, 28))
    assert r["unmatched"] == [] and all(x["move_id"] for x in r["lines"]) and r["deferred"] == []


def test_si_al_reimportar_el_banco_si_la_trae_vuelve_a_su_ciclo(caso: Caso, tres):
    importa(caso, [("2026-12-10", "80.00"), ("2026-12-26", "45.00")])
    r = importa(caso, [("2026-12-10", "80.00"), ("2026-12-26", "45.00"), ("2026-12-26", "300.00")])
    assert sorted(x["amount"] for x in r["deferred"]) == ["120.00", "60.00"] and r["unmatched"] == []
    assert por_pagar(caso) == ("425.00", "180.00")


def test_lo_que_no_es_del_borde_o_parece_mal_escrito_queda_a_la_vista(caso: Caso, tres):
    # La del 10 no es de los últimos días; la de 45.00 el banco la trae de 45.50: es un monto mal escrito
    r = importa(caso, [("2026-12-26", "45.50")])
    assert sorted(x["amount"] for x in r["unmatched"]) == ["45.00", "80.00"]
    assert sorted(x["amount"] for x in r["deferred"]) == ["120.00", "300.00", "60.00"]


def test_con_lineas_sin_leer_no_se_mueve_nada(caso: Caso, tres):
    r = importa(caso, [("2026-12-10", "80.00")], unread=["26Dic 26Dic T1ENDA 300.0O"])
    assert r["deferred"] == [] and len(r["unmatched"]) == 4


def test_editar_el_monto_o_la_fecha_la_devuelve_a_su_ciclo(caso: Caso, tres):
    importa(caso, [("2026-12-10", "80.00"), ("2026-12-26", "45.00")])

    def editar(move: int, amount: str, on: str, ref: str = "Con nota") -> None:
        r = caso.c.put(f"/moves/{move}", json={"kind": "expense", "account_id": caso.visa, "amount": amount, "date": on,
                                               "ref": ref, "splits": [{"category_id": caso.cat["Hogar"], "amount": amount}]})
        assert r.status_code == 200, r.text
    editar(tres["300.00"], "300.00", "2026-12-26")          # solo la nota: sigue en el siguiente
    assert por_pagar(caso) == ("125.00", "480.00")
    editar(tres["300.00"], "310.00", "2026-12-26")
    assert por_pagar(caso) == ("435.00", "180.00")
    editar(tres["60.00"], "60.00", "2026-12-24")
    assert por_pagar(caso) == ("495.00", "120.00")


@pytest.mark.parametrize("kind", ["expense", "lend"])
def test_una_compra_en_cuotas_del_borde_empieza_en_el_siguiente(caso: Caso, kind: str):
    caso.hoy = "2026-12-31"
    who = ({"partner_id": caso.c.post("/partners", json={"name": "Mamá"}).json()["id"]} if kind == "lend"
           else {"splits": [{"category_id": caso.cat["Hogar"], "amount": "300.00"}]})
    move = caso.register(kind=kind, account_id=caso.visa, amount="300.00", installments=3, date="2026-12-26", **who)["summary"]["id"]
    caso.buy(caso.visa, "80.00", "2026-12-10")
    importa(caso, [("2026-12-10", "80.00")])
    assert caso.plan(move)["lines"][0]["closing_date"] > "2026-12-27"
    assert por_pagar(caso) == ("80.00", "300.00")
    gasto = caso.c.get("/moves", params={"month": "2026-12"}).json()
    assert not [m for d in gasto["days"] for m in d["moves"] if m.get("part") == 1 and m["kind"] == "expense"]
    # Si el banco sí trae su cuota 1, se queda
    cuota = ParsedInstallment(date(2026, 12, 26), "TIENDA", "PEN", D(300), 1, 3, D(100), D(0), D(100))
    r = importa(caso, [("2026-12-10", "80.00"), ("2026-12-27", "100.00")], cuotas=[cuota])
    assert r["installments"][0]["move_id"] == move and r["deferred"] == []
    assert caso.plan(move)["lines"][0]["closing_date"] == "2026-12-27" and por_pagar(caso) == ("180.00", "200.00")


def test_sin_el_estado_anterior_la_compra_del_borde_entra_en_el_que_la_trae(caso: Caso, tres):
    """Diciembre no se importó: enero empieza el 28/12 y trae tres compras del 26/12."""
    caso.hoy = "2027-01-31"
    r = importa(caso, [("2026-12-26", a) for a in ("300.00", "60.00", "120.00")], ENE, date(2026, 12, 28))
    assert all(x["move_id"] for x in r["lines"]) and r["unmatched"] == []
    assert ("2026-12-26", "300.00") in ciclo(caso, ENE) and ("2026-12-26", "45.00") not in ciclo(caso, ENE)


def test_en_un_mes_cerrado_tambien_pasa(caso: Caso, tres):
    """Su gasto y su fecha no cambian, así que el cierre no lo impide."""
    assert caso.c.put("/closing", json={"lock_date": "2026-12-30"}).status_code == 200
    r = importa(caso, [("2026-12-10", "80.00"), ("2026-12-26", "45.00")])
    assert len(r["deferred"]) == 3 and por_pagar(caso) == ("125.00", "480.00")
