"""Claude en PPM (boceto Caso35): el portero OAuth y el conector MCP, de punta a punta.

El recorrido es el de Claude: descubre al portero, se registra, pide entrar, la persona toca
«Permitir», canjea el código con PKCE y llama a las herramientas con el cliente oficial de MCP."""

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import anyio
import httpx2
import psycopg
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.db import scalar
from app.main import app
from tests.conftest import owner_url
from tests.test_movimientos_api import Ana, borrar_usuarios_de_prueba  # noqa: F401

HOY = datetime.now(ZoneInfo("America/Lima")).date()
VUELTA = "https://claude.ai/api/mcp/auth_callback"
RECURSO = "http://localhost:5173/api/mcp"


@pytest.fixture(autouse=True)
def borrar_apps_de_prueba():
    yield
    with psycopg.connect(owner_url()) as c:
        c.execute("DELETE FROM oauth_client WHERE name LIKE 'Claude prueba%' OR name LIKE 'ChatGPT prueba%'")


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def registrar(ana: Ana, metodo: str = "none", nombre: str = "Claude prueba", vuelta: str = VUELTA) -> dict:
    r = ana.c.post("/oauth/register", json={"redirect_uris": [vuelta], "client_name": nombre,
                                            "token_endpoint_auth_method": metodo})
    assert r.status_code == 201, r.text
    return r.json()


def pedido(client_id: str, challenge: str, vuelta: str = VUELTA) -> dict:
    return {"client_id": client_id, "redirect_uri": vuelta, "response_type": "code", "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "xyz", "resource": RECURSO}


def conectar(ana: Ana, metodo: str = "none", nombre: str = "Claude prueba", vuelta: str = VUELTA) -> tuple[dict, dict]:
    """Todo el recorrido hasta tener las llaves. Devuelve (la app registrada, las llaves)."""
    cliente = registrar(ana, metodo, nombre, vuelta)
    verifier, challenge = pkce()
    q = pedido(cliente["client_id"], challenge, vuelta)
    r = ana.c.get("/oauth/authorize", params=q, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("http://localhost:5173/conectar?")
    r = ana.c.post("/oauth/decision", json={**q, "allow": True})
    assert r.status_code == 200, r.text
    llegada = urlsplit(r.json()["redirect"])
    params = parse_qs(llegada.query)
    assert f"{llegada.scheme}://{llegada.netloc}{llegada.path}" == q["redirect_uri"]
    assert params["state"] == ["xyz"] and params["iss"] == ["http://localhost:5173"]
    form = {"grant_type": "authorization_code", "code": params["code"][0], "redirect_uri": q["redirect_uri"],
            "code_verifier": verifier, "client_id": cliente["client_id"]}
    if "client_secret" in cliente:
        form["client_secret"] = cliente["client_secret"]
    r = ana.c.post("/oauth/token", data=form)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return cliente, r.json()


@pytest.fixture
def ana() -> Ana:
    return Ana()


# --- El portero --------------------------------------------------------------------------------

def test_se_descubre_el_portero(ana: Ana):
    pr = ana.c.get("/.well-known/oauth-protected-resource/api/mcp").json()
    assert pr["resource"] == RECURSO and pr["authorization_servers"] == ["http://localhost:5173"]
    asm = ana.c.get("/.well-known/oauth-authorization-server").json()
    assert asm["issuer"] == "http://localhost:5173"
    assert asm["authorization_endpoint"] == "http://localhost:5173/api/oauth/authorize"
    assert asm["code_challenge_methods_supported"] == ["S256"]
    r = ana.c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    assert 'resource_metadata="http://localhost:5173/.well-known/oauth-protected-resource/api/mcp"' in r.headers["www-authenticate"]


def test_la_pregunta_dice_quien_pide_y_como_quien_entras(ana: Ana):
    cliente = registrar(ana)
    q = pedido(cliente["client_id"], pkce()[1])
    r = ana.c.post("/oauth/request", json=q)
    assert r.status_code == 200, r.text
    assert r.json()["app"] == "Claude prueba" and r.json()["host"] == "claude.ai" and r.json()["name"] == "Ana"
    ana.c.post("/auth/logout")
    assert ana.c.post("/oauth/request", json=q).status_code == 401   # sin sesión: primero Iniciar sesión


def test_no_permitir_vuelve_sin_codigo(ana: Ana):
    cliente = registrar(ana)
    r = ana.c.post("/oauth/decision", json={**pedido(cliente["client_id"], pkce()[1]), "allow": False})
    params = parse_qs(urlsplit(r.json()["redirect"]).query)
    assert params["error"] == ["access_denied"] and "code" not in params
    assert ana.c.get("/me/apps").json()["apps"] == []


def test_pedidos_que_no_sirven(ana: Ana):
    cliente = registrar(ana)
    _, challenge = pkce()
    # Una vuelta que no registró la app: no se vuelve a ella
    r = ana.c.get("/oauth/authorize", params={**pedido(cliente["client_id"], challenge), "redirect_uri": "https://otro.com/x"},
                  follow_redirects=False)
    assert r.status_code == 400
    # Sin PKCE: se le avisa a la app en su vuelta
    r = ana.c.get("/oauth/authorize", params={**pedido(cliente["client_id"], challenge), "code_challenge_method": "plain"},
                  follow_redirects=False)
    assert r.status_code == 302 and "error=invalid_request" in r.headers["location"]
    # Otro recurso
    r = ana.c.get("/oauth/authorize", params={**pedido(cliente["client_id"], challenge), "resource": "https://otro.com/mcp"},
                  follow_redirects=False)
    assert "error=invalid_target" in r.headers["location"]
    # Registrar con una vuelta http que no es de este equipo
    r = ana.c.post("/oauth/register", json={"redirect_uris": ["http://malo.com/cb"], "client_name": "Claude prueba"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"


def test_el_codigo_se_usa_una_vez_y_pide_el_verificador(ana: Ana):
    cliente = registrar(ana)
    verifier, challenge = pkce()
    q = pedido(cliente["client_id"], challenge)
    code = parse_qs(urlsplit(ana.c.post("/oauth/decision", json={**q, "allow": True}).json()["redirect"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": VUELTA, "client_id": cliente["client_id"]}
    r = ana.c.post("/oauth/token", data={**form, "code_verifier": pkce()[0]})
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    # El código ya se gastó con el verificador equivocado; usarlo otra vez corta la tarjeta
    r = ana.c.post("/oauth/token", data={**form, "code_verifier": verifier})
    assert r.json()["error"] == "invalid_grant"


def test_con_secreto_y_renovar_cambia_la_llave(ana: Ana):
    cliente, llaves = conectar(ana, "client_secret_basic")
    assert "client_secret" in cliente
    basic = base64.b64encode(f"{cliente['client_id']}:{cliente['client_secret']}".encode()).decode()
    r = ana.c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": llaves["refresh_token"]},
                   headers={"Authorization": f"Basic {basic}"})
    assert r.status_code == 200, r.text
    nuevas = r.json()
    assert nuevas["refresh_token"] != llaves["refresh_token"]
    # La de renovar vieja ya no sirve
    r = ana.c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": llaves["refresh_token"]},
                   headers={"Authorization": f"Basic {basic}"})
    assert r.json()["error"] == "invalid_grant"
    # Sin el secreto, no
    r = ana.c.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": nuevas["refresh_token"],
                                         "client_id": cliente["client_id"]})
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"


def test_apps_conectadas_y_desconectar(ana: Ana):
    _, llaves = conectar(ana)
    apps = ana.c.get("/me/apps").json()
    assert apps["connector_url"] == RECURSO
    assert [(a["name"], a["moves"], a["pending"]) for a in apps["apps"]] == [("Claude prueba", 0, 0)]
    assert ana.c.delete(f"/me/apps/{apps['apps'][0]['id']}").status_code == 204
    assert ana.c.get("/me/apps").json()["apps"] == []
    r = ana.c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                   headers={"Authorization": f"Bearer {llaves['access_token']}"})
    assert r.status_code == 401 and 'error="invalid_token"' in r.headers["www-authenticate"]


def test_el_registro_abierto_se_limpia_solo(ana: Ana):
    """Las apps de más de un día a las que nadie dejó entrar se van; las que entraron alguna vez se quedan."""
    viejas = [registrar(ana)["client_id"] for _ in range(2)]
    conectada, _ = conectar(ana)
    with psycopg.connect(owner_url()) as c:
        c.execute("UPDATE oauth_client SET create_date = now() - interval '2 days' WHERE client_id = ANY(%s)",
                  ([*viejas, conectada["client_id"]],))
    nueva = registrar(ana)["client_id"]
    with psycopg.connect(owner_url()) as c:
        quedan = {r[0] for r in c.execute("SELECT client_id FROM oauth_client WHERE client_id = ANY(%s)",
                                          ([*viejas, conectada["client_id"], nueva],))}
    assert quedan == {conectada["client_id"], nueva}


def test_cerrar_en_todos_lados_tambien_desconecta(ana: Ana):
    conectar(ana)
    assert ana.c.post("/auth/logout-all").status_code in (200, 204)
    with psycopg.connect(owner_url()) as c:
        assert scalar(c, "SELECT count(*) FROM oauth_grant g JOIN oauth_client c ON c.id = g.client_id"
                         " WHERE c.name = 'Claude prueba'") == 0


# --- El conector -------------------------------------------------------------------------------

async def _mcp(token: str, calls: list[tuple[str, dict]]) -> tuple[list[str], list]:
    """Habla con /mcp con el cliente oficial, como lo hace Claude."""
    # Sin el proxy de producción, que quita /api: aquí la API está en la raíz
    async with (httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                   headers={"Authorization": f"Bearer {token}"}) as http,
                streamable_http_client("http://localhost:8000/mcp", http_client=http) as (read, write),
                ClientSession(read, write) as s):
        await s.initialize()
        tools = [t.name for t in (await s.list_tools()).tools]
        results = [await s.call_tool(name, args) for name, args in calls]
    return tools, results


def mcp(token: str, *calls: tuple[str, dict]) -> tuple[list[str], list]:
    return anyio.run(_mcp, token, list(calls))


def body(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


def test_claude_ve_y_anota_por_confirmar(ana: Ana):
    _, llaves = conectar(ana)
    tools, (cuentas, anotado) = mcp(llaves["access_token"],
                                    ("ver_cuentas", {}),
                                    ("anotar_movimiento", {"tipo": "expense", "cuenta_id": ana.bcp, "monto": "25.00",
                                                           "nota": "Taxi", "categoria_id": ana.cat["Taxi y apps"]}))
    assert {"ver_cuentas", "buscar_movimientos", "anotar_movimiento", "corregir_movimiento", "borrar_movimiento"} <= set(tools)
    assert "BCP" in json.dumps(body(cuentas))
    d = body(anotado)
    assert d["summary"]["posted"] is False and d["summary"]["app"] == "Claude prueba" and d["app_at"]
    assert ana.balance(ana.bcp) == "1000.00"                     # por confirmar: no mueve el saldo
    # La web lo ve con su marca y lo filtra
    mes = ana.c.get("/moves", params={"month": HOY.strftime("%Y-%m"), "app": True}).json()
    assert mes["apps"] == ["Claude prueba"] and [m["ref"] for d in mes["days"] for m in d["moves"]] == ["Taxi"]
    apps = ana.c.get("/me/apps").json()["apps"]
    assert (apps[0]["moves"], apps[0]["pending"]) == (1, 1)


@pytest.mark.parametrize("vuelta", ["https://chatgpt.com/connector_platform_oauth_redirect",
                                    "https://chatgpt.com/connector/oauth/c4ll84ck"])
def test_chatgpt_entra_por_la_misma_puerta(ana: Ana, vuelta: str):
    """ChatGPT (Caso37): se registra solo, con secreto, vuelve a una dirección suya y anota con su nombre."""
    _, llaves = conectar(ana, "client_secret_post", "ChatGPT prueba", vuelta)
    _, (anotado,) = mcp(llaves["access_token"],
                        ("anotar_movimiento", {"tipo": "expense", "cuenta_id": ana.bcp, "monto": "12.00",
                                               "nota": "Menú", "categoria_id": ana.cat["Taxi y apps"]}))
    assert body(anotado)["summary"]["app"] == "ChatGPT prueba"
    assert [a["name"] for a in ana.c.get("/me/apps").json()["apps"]] == ["ChatGPT prueba"]


def test_claude_corrige_y_borra_solo_lo_suyo_por_confirmar(ana: Ana):
    _, llaves = conectar(ana)
    cat = next(iter(ana.cat.values()))
    mio = ana.register(kind="expense", account_id=ana.bcp, amount="10.00", pending=True,
                       splits=[{"category_id": cat, "amount": "10.00"}])["summary"]["id"]
    _, (anotado,) = mcp(llaves["access_token"], ("anotar_movimiento", {"tipo": "expense", "cuenta_id": ana.bcp,
                                                                       "monto": "25.00", "categoria_id": cat}))
    suyo = body(anotado)["summary"]["id"]
    nuevo = {"tipo": "expense", "cuenta_id": ana.bcp, "monto": "15.00", "categoria_id": cat, "nota": "Taxi corregido"}
    _, (corregido, ajeno) = mcp(llaves["access_token"], ("corregir_movimiento", {"movimiento_id": suyo, **nuevo}),
                                ("corregir_movimiento", {"movimiento_id": mio, **nuevo}))
    assert body(corregido)["summary"]["amount"] == "15.00" and body(corregido)["summary"]["posted"] is False
    assert ajeno.is_error and "no lo anotaste tú" in ajeno.content[0].text
    # Confirmado por la persona: ya no lo toca
    assert ana.c.post(f"/moves/{suyo}/state", json={"pending": False}).status_code == 200
    _, (borrar,) = mcp(llaves["access_token"], ("borrar_movimiento", {"movimiento_id": suyo}))
    assert borrar.is_error and "ya está confirmado" in borrar.content[0].text
    assert ana.c.get(f"/moves/{suyo}").json()["summary"]["app"] == "Claude prueba"   # la marca se queda


def test_claude_no_ve_el_libro_de_otra_persona(ana: Ana):
    _, llaves = conectar(ana)
    beto = Ana()
    ajeno = beto.register(kind="expense", account_id=beto.bcp, amount="99.00",
                          splits=[{"category_id": next(iter(beto.cat.values())), "amount": "99.00"}])["summary"]["id"]
    _, (r,) = mcp(llaves["access_token"], ("ver_movimiento", {"movimiento_id": ajeno}))
    assert r.is_error


def test_claude_anota_un_pago_dirigido_y_las_cuotas_esperan_a_que_lo_confirmes(ana: Ana):
    tarjeta = ana.c.post("/cards", json={"name": "Visa", "closing_day": (HOY - timedelta(days=3)).day,
                                         "credit_limit": "5000"}).json()["account"]["id"]
    ayer = (HOY - timedelta(days=1)).isoformat()
    compra = ana.register(kind="expense", account_id=tarjeta, amount="1000.00", date=ayer, installments=4,
                          installment_amount="280.00", ref="Laptop",
                          splits=[{"category_id": ana.cat["Hogar"], "amount": "1000.00"}])
    taxi = ana.register(kind="expense", account_id=ana.bcp, amount="10.00",
                        splits=[{"category_id": ana.cat["Hogar"], "amount": "10.00"}])["summary"]["id"]
    _, llaves = conectar(ana)
    pago = {"compra_id": compra["summary"]["id"], "monto": "500.00", "cuenta_id": ana.bcp, "como": "smaller"}
    tools, (sin_dato, no_es, anotado) = mcp(llaves["access_token"],
                                            ("anotar_pago_dirigido", pago),
                                            ("anotar_pago_dirigido", {**pago, "compra_id": taxi}),
                                            ("anotar_pago_dirigido", {**pago, "falta_segun_banco": "560.00"}))
    assert "anotar_pago_dirigido" in tools
    assert sin_dato.is_error and "Escribe lo que falta según el banco" in sin_dato.content[0].text
    assert no_es.is_error and "no es una compra en cuotas" in no_es.content[0].text
    d = body(anotado)
    assert d["summary"]["posted"] is False and d["summary"]["app"] == "Claude prueba"
    assert d["prepays"] == {"move_id": compra["summary"]["id"], "ref": "Laptop"}

    ver = lambda: ana.c.get(f"/moves/{compra['summary']['id']}").json()["plan"]   # noqa: E731 — un atajo de la prueba
    assert ver()["remaining"] == "1120.00" and ana.balance(ana.bcp) == "990.00"
    # No se corrige, pero Claude sí puede borrar lo suyo y anotarlo de nuevo
    pid = d["summary"]["id"]
    _, (corregir, borrar, otra) = mcp(llaves["access_token"],
                                      ("corregir_movimiento", {"movimiento_id": pid, "tipo": "transfer", "cuenta_id": ana.bcp,
                                                               "monto": "400.00", "a_cuenta_id": tarjeta}),
                                      ("borrar_movimiento", {"movimiento_id": pid}),
                                      ("anotar_pago_dirigido", {**pago, "falta_segun_banco": "560.00"}))
    assert corregir.is_error and "Un pago dirigido no se edita" in corregir.content[0].text
    assert body(borrar) == {"borrado": pid}
    pid = body(otra)["summary"]["id"]
    assert ana.c.post(f"/moves/{pid}/state", json={"pending": False}).status_code == 200
    assert ver()["remaining"] == "560.00" and ana.balance(ana.bcp) == "490.00"
