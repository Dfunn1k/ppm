"""Un estado de cuenta con contraseña (boceto Caso47): PPM la pide (423), la usa para abrir el PDF y no la
deja en la respuesta, en los registros ni en la base."""

import logging
from datetime import date
from pathlib import Path

import psycopg
import pytest

from app import card_pdf
from tests.test_estado_de_cuenta_api import CORTE, ana, qore  # noqa: F401
from tests.test_movimientos_api import borrar_usuarios_de_prueba  # noqa: F401
from tests.test_tarjetas_api import Con

FIXTURES = Path(__file__).parent / "fixtures"
CLAVE = "pan-2026"


def locked(kind: str = "con_clave") -> bytes:
    return (FIXTURES / f"bcp_visa_2026-10_{kind}.pdf").read_bytes()


def send(con: Con, card: int, data: bytes, password: str | None = None):
    return con.c.post(f"/cards/{card}/statements", files={"file": ("EECC_VISA.pdf", data, "application/pdf")},
                      data={} if password is None else {"password": password})


@pytest.mark.parametrize("kind", ["con_clave", "con_clave_rc4"])   # AES-256 y RC4-128
def test_sin_la_contrasena_la_pide_y_con_ella_importa(ana: Con, kind: str):
    card, _ = qore(ana)
    for vacia in (None, ""):
        r = send(ana, card, locked(kind), vacia)
        assert (r.status_code, r.json()) == (423, {"detail": "Este PDF tiene contraseña"})
    for otra in ("otra", "PAN-2026", "🍞", "mal\x07", "x" * 300):
        r = send(ana, card, locked(kind), otra)
        assert (r.status_code, r.json()) == (423, {"detail": "Esa no es la contraseña de este PDF"}), otra
    assert ana.c.get(f"/cards/{card}/statements/{CORTE}").status_code == 404   # nada quedó a medias

    r = send(ana, card, locked(kind), CLAVE)
    assert (r.status_code, r.json()["closing_date"]) == (201, CORTE), r.text
    assert "Subtotal en S/: cuadra al céntimo." in r.json()["explanations"]


def test_la_contrasena_no_queda_en_ningun_lado(ana: Con, conn: psycopg.Connection, caplog: pytest.LogCaptureFixture,
                                               capfd: pytest.CaptureFixture[str]):
    card, _ = qore(ana)
    with caplog.at_level(logging.DEBUG):
        mala = send(ana, card, locked(), "clave-equivocada-77")
        buena = send(ana, card, locked(), CLAVE)
    assert (mala.status_code, buena.status_code) == (423, 201)
    salida = "".join(capfd.readouterr()) + caplog.text + mala.text + buena.text
    assert caplog.text and CLAVE not in salida and "clave-equivocada-77" not in salida
    for table in ("", "_line", "_currency", "_installment"):   # nada de lo que guarda el estado de cuenta la trae
        rows = conn.execute(f"SELECT to_jsonb(t)::text FROM account_credit_card_statement{table} t").fetchall()
        assert rows and not any(CLAVE in str(r) for r in rows), table


def test_un_pdf_sin_contrasena_entra_aunque_se_mande_una(ana: Con):
    card, _ = qore(ana)
    assert send(ana, card, locked("letra_chica"), "sobra").status_code == 201


def test_un_archivo_danado_no_pide_contrasena(ana: Con):
    card, _ = qore(ana)
    r = send(ana, card, b"%PDF-1.7 a medias")
    assert (r.status_code, r.json()["detail"]) == \
        (400, "No pudimos abrir ese PDF: descárgalo otra vez de tu banco y vuelve a subirlo")


def test_el_lector_abre_el_pdf_con_su_contrasena():
    p = card_pdf.parse_pdf(locked(), CLAVE)
    assert (p.bank, p.closing_date, p.unread) == ("BCP", date(2026, 10, 25), [])
    with pytest.raises(card_pdf.LockedPdf):
        card_pdf.parse_pdf(locked())
