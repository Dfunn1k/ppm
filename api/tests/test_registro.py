"""Cada pedido lleva su código, y lo que nadie previó queda registrado con él (app/registro.py)."""

import json
import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import errors, registro
from app.accounts import AccountError
from app.main import app as api

CODIGO = re.compile(rf"^[{registro.ALFABETO}]{{{registro.LARGO}}}$")


class Lineas(logging.Handler):
    """Junta las líneas JSON que escribe el registro de pedidos."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(registro.Json())
        self.lineas: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lineas.append(json.loads(self.format(record)))


@pytest.fixture
def lineas():
    h = Lineas()
    registro.log.addHandler(h)
    yield h.lineas
    registro.log.removeHandler(h)


@pytest.fixture
def cliente() -> TestClient:
    app = FastAPI()
    errors.install(app)
    app.add_middleware(registro.Registro)

    @app.get("/bien")
    def bien():
        return {"ok": True}

    @app.get("/prevista")
    def prevista():
        raise AccountError(409, "Ya está conciliado")

    @app.get("/inesperada")
    def inesperada():
        raise RuntimeError("la cuenta 42 no tiene moneda")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return TestClient(app)


def test_cada_pedido_tiene_su_codigo(cliente, lineas):
    a, b = cliente.get("/bien"), cliente.get("/bien")
    assert CODIGO.match(a.headers[registro.CABECERA]) and CODIGO.match(b.headers[registro.CABECERA])
    assert a.headers[registro.CABECERA] != b.headers[registro.CABECERA]
    assert [(x["pedido"], x["metodo"], x["ruta"], x["estado"]) for x in lineas] == [
        (a.headers[registro.CABECERA], "GET", "/bien", 200), (b.headers[registro.CABECERA], "GET", "/bien", 200)]
    assert all(x["ms"] >= 0 and "error" not in x for x in lineas)


def test_lo_inesperado_le_da_a_la_persona_el_codigo_para_avisar(cliente, lineas):
    r = cliente.get("/inesperada")
    codigo = r.headers[registro.CABECERA]
    assert r.status_code == 500
    assert r.json() == {"detail": f"Algo falló de nuestro lado. Intenta otra vez; si sigue pasando, avísanos con el código {codigo}."}
    (linea,) = lineas
    assert (linea["nivel"], linea["pedido"], linea["estado"]) == ("ERROR", codigo, 500)
    assert linea["error"] == "RuntimeError: la cuenta 42 no tiene moneda"
    assert "in inesperada" in linea["traza"]   # la traza llega hasta la función que falló


def test_lo_previsto_sale_con_su_mensaje_y_su_codigo(cliente, lineas):
    r = cliente.get("/prevista")
    assert (r.status_code, r.json()) == (409, {"detail": "Ya está conciliado"})
    (linea,) = lineas
    assert (linea["nivel"], linea["pedido"], linea["estado"]) == ("INFO", r.headers[registro.CABECERA], 409)
    assert "traza" not in linea


def test_no_registra_lo_que_la_persona_busco(cliente, lineas):
    cliente.get("/bien", params={"q": "farmacia de mamá"})
    (linea,) = lineas
    assert linea["ruta"] == "/bien"
    assert "farmacia" not in json.dumps(linea, ensure_ascii=False)


def test_el_monitor_no_llena_el_registro(cliente, lineas):
    r = cliente.get("/health")
    assert r.status_code == 200 and CODIGO.match(r.headers[registro.CABECERA])
    assert lineas == []


def test_los_demas_registros_de_ppm_llevan_el_codigo_del_pedido(cliente):
    h = Lineas()
    otro = logging.getLogger("ppm.prueba")
    otro.addHandler(h)
    try:
        @cliente.app.get("/avisa")  # type: ignore[attr-defined]  — la app de la prueba
        def avisa():
            otro.warning("Algo raro con %s", "el tipo de cambio")
            return {}

        r = cliente.get("/avisa")
    finally:
        otro.removeHandler(h)
    (linea,) = h.lineas
    assert (linea["pedido"], linea["mensaje"], linea["de"]) == (
        r.headers[registro.CABECERA], "Algo raro con el tipo de cambio", "ppm.prueba")


def test_la_api_de_verdad_lo_usa():
    r = TestClient(api).get("/health")
    assert CODIGO.match(r.headers[registro.CABECERA])
    assert logging.getLogger("ppm").propagate is False
