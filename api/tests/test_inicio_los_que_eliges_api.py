"""Los widgets que eliges del Inicio (boceto Caso33, tanda 2): una categoría, una etiqueta o una cuenta.
Guardan cuál (y la etiqueta, cuándo), solo puede ser algo tuyo, se repiten con otro cuál y se quitan
solos si borras lo que muestran."""

import psycopg
import pytest

from tests.conftest import owner_url
from tests.test_movimientos_api import Ana


@pytest.fixture(autouse=True)
def borrar_usuarios_de_prueba():
    yield
    with psycopg.connect(owner_url()) as c:
        c.execute("DELETE FROM res_users WHERE login LIKE '%@prueba.ppm'")


def grupo(ana: Ana) -> int:
    return ana.c.get("/categories", params={"kind": "expense"}).json()["groups"][0]["id"]


def test_se_guardan_con_cual_y_se_repiten_con_otro():
    ana = Ana()
    viaje = ana.c.post("/tags", json={"name": "Viaje Cusco"}).json()["id"]
    propio = [
        {"id": "category", "size": "s", "ref": ana.cat["Restaurantes y delivery"]},
        {"id": "category", "size": "m", "ref": grupo(ana)},                 # un grupo también
        {"id": "tag", "size": "m", "ref": viaje, "period": "year"},
        {"id": "tag", "size": "s", "ref": viaje, "period": "month"},        # la misma, otro cuándo
        {"id": "account", "size": "m", "ref": ana.bcp},
        {"id": "pending", "size": "m"},
    ]
    assert ana.c.patch("/me", json={"home_layout": propio}).json()["home_layout"] == propio
    assert ana.c.get("/me").json()["home_layout"][2] == {"id": "tag", "size": "m", "ref": viaje, "period": "year"}

    def error(layout):
        r = ana.c.patch("/me", json={"home_layout": layout})
        assert r.status_code == 400, r.text
        return r.json()["detail"]

    assert error([propio[0], propio[0]]) == "El widget «category» está dos veces"
    assert error([{"id": "category", "size": "s"}]) == "El widget «category» necesita cuál mostrar, y que sea tuyo"
    assert error([{"id": "category", "size": "s", "ref": ana.bcp}]).startswith("El widget «category» necesita")
    assert error([{"id": "account", "size": "s", "ref": ana.cat["Alquiler"]}]).startswith("El widget «account» necesita")
    assert error([{"id": "account", "size": "l", "ref": ana.bcp}]) == "El widget «account» no viene en ese tamaño"
    assert error([{"id": "pending", "size": "m", "ref": ana.bcp}]) == "El widget «pending» no se elige"
    assert error([{"id": "tag", "size": "s", "ref": viaje}]) == "Cuándo va solo en el de una etiqueta: el mes o el año"
    assert error([{"id": "account", "size": "s", "ref": ana.bcp, "period": "month"}]).startswith("Cuándo va solo")


def test_solo_algo_tuyo():
    ana, beto = Ana(), Ana()
    suya = beto.c.post("/tags", json={"name": "Boda"}).json()["id"]
    for w in ({"id": "tag", "size": "s", "ref": suya, "period": "month"}, {"id": "account", "size": "s", "ref": beto.bcp},
              {"id": "category", "size": "s", "ref": beto.cat["Alquiler"]}):
        r = ana.c.patch("/me", json={"home_layout": [w]})
        assert r.status_code == 400, w


def test_si_borras_lo_que_muestra_el_widget_se_quita_solo():
    ana = Ana()
    viaje = ana.c.post("/tags", json={"name": "Viaje Cusco"}).json()["id"]
    ana.c.patch("/me", json={"home_layout": [
        {"id": "tag", "size": "s", "ref": viaje, "period": "month"}, {"id": "recent", "size": "m"}]})
    assert ana.c.delete(f"/tags/{viaje}").status_code in (200, 204)
    assert ana.c.get("/me").json()["home_layout"] == [{"id": "recent", "size": "m"}]
