"""La conciliación con lo que debías del estado anterior (decisión «Conciliación con la deuda anterior»,
29-nov). El SUB TOTAL del BCP es saldo anterior + consumos − pagos del ciclo: PPM lo compara con lo mismo,
por moneda. El caso de Dany: Visa Qore, ciclo del 26/10/26 al 25/11/26 (tests/fixtures/bcp_visa_2026-11.txt,
el texto del PDF anonimizado), con el estado de octubre ya importado."""

from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from app import card_pdf
from tests.conftest import owner_url
from tests.test_estado_de_cuenta_api import TEXT as OCTUBRE
from tests.test_estado_de_cuenta_api import qore, upload
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con

NOVIEMBRE = (Path(__file__).parent / "fixtures" / "bcp_visa_2026-11.txt").read_text()
CORTE = "2026-11-25"

PEN = [("2026-10-29", "88.90"), ("2026-10-31", "169.90"), ("2026-10-31", "233.90"), ("2026-10-31", "446.70"),
       ("2026-11-03", "32.90"), ("2026-11-05", "17.00"), ("2026-11-05", "76.00"), ("2026-11-06", "22.90"),
       ("2026-11-09", "22.90"), ("2026-11-15", "46.83"), ("2026-11-15", "28.49"), ("2026-11-21", "15.80"),
       ("2026-11-21", "63.00")]
USD = [("2026-11-01", "23.60"), ("2026-11-02", "7.60"), ("2026-11-04", "133.38"), ("2026-11-09", "1.50"),
       ("2026-11-09", "3.99"), ("2026-11-17", "24.11")]


@pytest.fixture
def ana() -> Con:
    return Con()


@pytest.fixture
def pdf(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(card_pdf, "pdf_text", lambda data, fit=False, password=None: data.decode())


def desgravamen(ana: Con, card: int, amount: str, on: str) -> None:
    ana.register(kind="expense", account_id=card, amount=amount, date=on, ref="Desgravamen",
                 splits=[{"category_id": ana.cat["Seguros"], "amount": amount}])


def noviembre(ana: Con, *, pagos: tuple = (("200.00", "2026-11-02"), ("920.23", "2026-11-20")),
              usd: str | None = "134.00", octubre: bool = True, cargo: bool = True) -> int:
    """La tarjeta con octubre (importado) y los consumos y pagos de noviembre en PPM."""
    card, _ = qore(ana)
    desgravamen(ana, card, "2.41", "2026-10-25")
    if octubre:
        upload(ana, card, OCTUBRE)
    for on, amount in PEN:
        ana.buy(card, amount, on)
    for on, amount in USD:
        ana.buy(card, amount, on, currency="USD", rate="3.500")
    for amount, on in pagos:
        ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount=amount, date=on)
    if usd:   # desde la cuenta en dólares: cuenta en US$, la moneda en la que el banco lo abona
        ana.register(kind="transfer", account_id=ana.bbva, to_account_id=card, amount=usd, currency="USD", date="2026-11-04")
    if cargo:   # el desgravamen del corte, registrado a mano
        desgravamen(ana, card, "6.73", CORTE)
    return card


def by(r: dict) -> dict:
    return {c["currency"]: c for c in r["currencies"]}


def test_el_caso_qore_de_noviembre_cuadra_en_soles_y_en_dolares(ana: Con, pdf):
    card = noviembre(ana)
    r = upload(ana, card, NOVIEMBRE)
    pen, usd = by(r)["PEN"], by(r)["USD"]
    assert (usd["subtotal"], usd["bank_subtotal"], usd["consumed"], usd["previous"], usd["paid"]) == \
        ("91.02", "91.02", "194.18", "30.84", "134.00")
    assert (pen["subtotal"], pen["bank_subtotal"], pen["consumed"], pen["previous"], pen["paid"]) == \
        ("1527.24", "1527.24", "1527.24", "1120.23", "1120.23")
    # Lo leído ya cuenta lo que debías antes: no hay avisos de «Lectura»
    assert (pen["read"], usd["read"]) == ("1527.24", "91.02")
    assert not any(e.startswith("Lectura") for e in r["explanations"])
    assert ("Subtotal en US$: cuadra al céntimo. Pagaste US$ 134.00 y debías US$ 30.84 del estado anterior: el banco "
            "aplicó US$ 103.16 a favor contra tus consumos.") in r["explanations"]
    assert "Subtotal en S/: cuadra al céntimo. Pagaste S/ 1,120.23, justo lo que debías del estado anterior." \
        in r["explanations"]
    assert not any("sin explicar" in e or "viene del ciclo anterior" in e for e in r["explanations"])
    # El SALDO ANTERIOR es el total facturado de octubre (con su desgravamen), no su subtotal
    assert (pen["previous_ppm"], usd["previous_ppm"]) == ("1120.23", "30.84")


def test_octubre_sigue_cuadrando_sin_deuda_anterior(ana: Con, pdf):
    card, _ = qore(ana)
    r = upload(ana, card, OCTUBRE)
    pen = by(r)["PEN"]
    assert (pen["previous"], pen["paid"], pen["subtotal"]) == ("0.00", "0.00", "1117.82")
    assert "Subtotal en S/: cuadra al céntimo." in r["explanations"]


def test_un_pago_parcial_deja_lo_que_falta_en_este_estado(ana: Con, pdf):
    card = noviembre(ana, pagos=(("200.00", "2026-11-02"),))
    text = NOVIEMBRE.replace("      20Nov  20Nov PAGO BANCA MOVIL                      PAGO      920.23-\n", "") \
        .replace("SUB TOTAL                                      1,527.24", "SUB TOTAL                                      2,447.47")
    r = upload(ana, card, text)
    assert by(r)["PEN"]["subtotal"] == "2447.47"
    assert ("Subtotal en S/: cuadra al céntimo. Pagaste S/ 200.00 de los S/ 1,120.23 que debías del estado anterior: "
            "los S/ 920.23 que faltaban pasan a este estado.") in r["explanations"]


def test_un_saldo_a_favor_que_viene_de_antes(ana: Con, pdf):
    """Pagaste de más en octubre: el BCP imprime el SALDO ANTERIOR en negativo y lo resta solo."""
    card = noviembre(ana, pagos=(), usd=None, octubre=False)
    text = (NOVIEMBRE.replace("1,120.23  30.84", "  50.00-  30.84")
            .replace("      03Nov  02Nov PAGO BANCA MOVIL                      PAGO      200.00-\n", "")
            .replace("      20Nov  20Nov PAGO BANCA MOVIL                      PAGO      920.23-\n", "")
            .replace("      05Nov  04Nov PAGO BANCA MOVIL                      PAGO              134.00-\n", "")
            .replace("SUB TOTAL                                      1,527.24  91.02",
                     "SUB TOTAL                                      1,477.24 225.02"))
    r = upload(ana, card, text)
    pen = by(r)["PEN"]
    assert (pen["previous"], pen["subtotal"], pen["bank_subtotal"]) == ("-50.00", "1477.24", "1477.24")
    assert any(e.startswith("Subtotal en S/: cuadra al céntimo. Tenías S/ 50.00 a favor del estado anterior")
               for e in r["explanations"])


def test_un_pago_de_ppm_al_final_del_ciclo_que_el_banco_pone_en_el_siguiente(ana: Con, pdf):
    card = noviembre(ana)
    ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount="50.00", date="2026-11-24")
    r = upload(ana, card, NOVIEMBRE)
    e = next(x for x in r["explanations"] if x.startswith("Subtotal en S/"))
    assert "el pago de S/ 50.00 del 24 nov está en PPM en este ciclo y el banco lo puso en el siguiente" in e
    assert "pago cerca del corte" in e and "sin explicar" not in e


def test_un_pago_del_banco_al_empezar_el_ciclo_que_en_ppm_quedo_en_el_anterior(ana: Con, pdf):
    card = noviembre(ana, pagos=(("920.23", "2026-11-20"),))
    ana.register(kind="transfer", account_id=ana.bcp, to_account_id=card, amount="200.00", date="2026-10-25")
    text = NOVIEMBRE.replace("03Nov  02Nov PAGO BANCA MOVIL", "27Oct  26Oct PAGO BANCA MOVIL")
    r = upload(ana, card, text)
    e = next(x for x in r["explanations"] if x.startswith("Subtotal en S/"))
    assert "el pago de S/ 200.00 del 25 oct está en PPM en el ciclo anterior y el banco lo puso en este" in e
    assert "sin explicar" not in e


def test_si_el_saldo_anterior_no_coincide_con_ppm_lo_dice(ana: Con, pdf):
    card = noviembre(ana)
    text = (NOVIEMBRE.replace("SALDO ANTERIOR                                 1,120.23",
                              "SALDO ANTERIOR                                 1,125.00")
            .replace("SUB TOTAL                                      1,527.24", "SUB TOTAL                                      1,532.01")
            .replace("MONTO TOTAL FACTURADO                          1,533.97", "MONTO TOTAL FACTURADO                          1,538.74"))
    r = upload(ana, card, text)
    # La fila del total (decisión «Conciliación del total facturado»): lo que debías al empezar en PPM sale
    # del libro, no del PDF anterior, y la diferencia viene del ciclo anterior
    t = by(r)["PEN"]["total"]
    assert (t["ppm"], t["bank"], t["previous"], t["bank_previous"], t["from_cycle"], t["from_statement"]) == \
        ("1533.97", "1538.74", "1120.23", "1125.00", "2026-10-25", True)
    assert t["opening_fix"] is None
    assert ("Total facturado en S/: el banco cobra S/ 4.77 más que PPM. Lo que debías al empezar este ciclo en PPM "
            "(S/ 1,120.23) no es el saldo anterior del banco (S/ 1,125.00): la diferencia viene del ciclo del 25 oct.") \
        in r["explanations"]
    assert "Subtotal en S/: cuadra al céntimo." in " ".join(r["explanations"])   # no culpa a este ciclo


def test_el_total_del_bcp_cuadra_con_su_desglose(ana: Con, pdf):
    card = noviembre(ana)
    r = upload(ana, card, NOVIEMBRE)
    pen, usd = by(r)["PEN"]["total"], by(r)["USD"]["total"]
    parts = ("ppm", "bank", "previous", "bank_previous", "purchases", "bank_purchases", "fees", "bank_fees",
             "paid", "bank_paid")
    assert tuple(pen[k] for k in parts) == ("1533.97", "1533.97", "1120.23", "1120.23", "1527.24", "1527.24",
                                            "6.73", "6.73", "1120.23", "1120.23")
    assert tuple(usd[k] for k in parts) == ("91.02", "91.02", "30.84", "30.84", "194.18", "194.18",
                                            "0.00", "0.00", "134.00", "134.00")
    assert r["explanations"][:2] == ["Total facturado en S/: cuadra al céntimo.", "Total facturado en US$: cuadra al céntimo."]


def olvidar_saldo_anterior(card: int) -> None:
    """Como un estado importado antes de esta versión: sin el SALDO ANTERIOR guardado."""
    with psycopg.connect(owner_url()) as c:
        c.execute("UPDATE account_credit_card_statement_currency SET bank_previous = NULL, subtotal_carries = false"
                  " WHERE card_account_id = %s", (card,))
        c.execute("UPDATE account_credit_card SET bank_id = (SELECT id FROM res_bank WHERE name = 'BCP' LIMIT 1)"
                  " WHERE account_id = %s", (card,))


def test_un_estado_viejo_del_bcp_usa_el_total_facturado_del_anterior(ana: Con, pdf):
    card = noviembre(ana)
    upload(ana, card, NOVIEMBRE)
    olvidar_saldo_anterior(card)
    r = ana.c.get(f"/cards/{card}/statements/{CORTE}").json()
    pen, usd = by(r)["PEN"], by(r)["USD"]
    assert (pen["previous"], usd["previous"]) == ("1120.23", "30.84")     # el total facturado de octubre
    assert (pen["subtotal"], usd["subtotal"]) == ("1527.24", "91.02")
    assert "sin explicar" not in " ".join(r["explanations"])


def test_sin_saldo_anterior_ni_estado_anterior_pide_volver_a_importar(ana: Con, pdf):
    card = noviembre(ana, octubre=False)
    upload(ana, card, NOVIEMBRE)
    olvidar_saldo_anterior(card)
    r = ana.c.get(f"/cards/{card}/statements/{CORTE}").json()
    assert by(r)["USD"]["previous"] is None
    assert ("Subtotal en US$: el banco suma lo que debías del estado anterior y no sabemos cuánto era. "
            "Vuelve a importar el PDF para leerlo.") in r["explanations"]
    assert "sin explicar" not in " ".join(r["explanations"])


def test_el_lector_del_bcp_lee_el_saldo_anterior():
    p = card_pdf.parse_text(NOVIEMBRE)
    assert {c.currency: c.previous for c in p.currencies} == {"PEN": Decimal("1120.23"), "USD": Decimal("30.84")}
    assert card_pdf._balances(p)


def test_el_signo_de_un_abono_no_lo_pasa_a_la_columna_de_los_dolares():
    """El caso de Dany (Visa Qore, ciclo del 26/11/26 al 27/12/26): «1,533.97-» es un pago en soles que
    termina justo en el límite de su columna. Contando el «-» caía en Dólares."""
    titulos = "Tipo de".ljust(64) + " Soles  Dólares"           # «Soles» termina en 70 y «Dólares» en 79: corte 74
    def fila(texto: str, numero: str, fin: int) -> str:        # el número termina en `fin`; su «-», después
        return texto.ljust(fin - len(numero.rstrip("-"))) + numero
    p = card_pdf.parse_text("\n".join([
        "Estado de Cuenta Tarjeta VISA BCP", "4111-11XX-XXXX-1111 26/11/26 27/12/26",
        "Línea utilizada S/", "7,000 1,466.03 5,533.97", titulos,
        fila("  SALDO ANTERIOR", "1,000.00", 74),
        fila("  15Dic  15Dic PAGO BANCA MOVIL    PAGO", "1,533.97-", 74),
        fila("  15Dic  15Dic PAGO BANCA MOVIL    PAGO", "45.10-", 79),
        fila(fila("  SUB TOTAL", "533.97-", 74), "45.10-", 82),     # a favor en las dos monedas
    ]))
    assert [(x.name, x.amount, x.currency) for x in p.lines] == [
        ("PAGO BANCA MOVIL", Decimal("-1533.97"), "PEN"), ("PAGO BANCA MOVIL", Decimal("-45.10"), "USD")]
    assert {c.currency: (c.previous, c.subtotal) for c in p.currencies} == {
        "PEN": (Decimal("1000.00"), Decimal("-533.97")), "USD": (Decimal("0.00"), Decimal("-45.10"))}
    assert card_pdf._balances(p)
