"""El límite de intentos (0055): entrar, recuperar la contraseña y crear cuenta."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import attempts, auth, google
from app.config import get_settings
from app.main import app
from tests.conftest import owner_url
from tests.test_acceso import PASSWORD, borrar_usuarios_de_prueba, client, email, mailer, signup  # noqa: F401 — fixtures

MALA = "no-es-esta"
ESPERA = "Demasiados intentos. Espera 15 minutos y vuelve a probar."


@pytest.fixture(autouse=True)
def limites(monkeypatch):
    """Los topes de fábrica, y la tabla limpia antes y después."""
    def limpiar():
        with psycopg.connect(owner_url()) as c:
            c.execute("DELETE FROM res_users_attempt")

    for name in ("LOGIN_MAX_ATTEMPTS", "LOGIN_WAIT_MINUTES", "RESET_MAX_PER_HOUR", "SIGNUP_MAX_PER_HOUR"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    limpiar()
    yield
    limpiar()
    monkeypatch.undo()
    get_settings.cache_clear()


def desde(ip: str) -> TestClient:
    return TestClient(app, client=(ip, 5000))


def entrar(c: TestClient, mail: str, password: str = MALA):
    return c.post("/auth/login", json={"email": mail, "password": password})


def pasa_el_tiempo(minutes: int) -> None:
    with psycopg.connect(owner_url()) as c:
        c.execute("UPDATE res_users_attempt SET expires_at = expires_at - make_interval(mins => %s)", (minutes,))


def test_al_sexto_intento_se_espera_aunque_la_contrasena_sea_la_buena():
    mail, c = email(), client()
    signup(client(), mail)
    assert [entrar(c, mail).status_code for _ in range(5)] == [401] * 5
    r = entrar(c, mail.upper(), PASSWORD)   # mayúsculas: es el mismo correo
    assert r.status_code == 429 and r.json() == {"detail": ESPERA}


def test_pasada_la_espera_se_puede_entrar():
    mail, c = email(), client()
    signup(client(), mail)
    for _ in range(6):
        entrar(c, mail)
    pasa_el_tiempo(14)
    assert entrar(c, mail, PASSWORD).json() == {"detail": "Demasiados intentos. Espera 1 minuto y vuelve a probar."}
    pasa_el_tiempo(1)
    assert entrar(c, mail, PASSWORD).status_code == 200


def test_seguir_probando_no_alarga_la_espera():
    mail, c = email(), client()
    for _ in range(5):
        entrar(c, mail)
    pasa_el_tiempo(10)
    for _ in range(5):
        assert entrar(c, mail).json() == {"detail": "Demasiados intentos. Espera 5 minutos y vuelve a probar."}


def test_entrar_bien_borra_los_fallos():
    mail, c = email(), client()
    signup(client(), mail)
    for _ in range(2):
        assert [entrar(c, mail).status_code for _ in range(4)] == [401] * 4
        assert entrar(c, mail, PASSWORD).status_code == 200


def test_un_extrano_no_bloquea_a_la_duena():
    mail = email()
    signup(client(), mail)
    assert [entrar(desde("203.0.113.9"), mail).status_code for _ in range(6)] == [401] * 5 + [429]
    assert entrar(desde("198.51.100.4"), mail, PASSWORD).status_code == 200


def test_un_correo_sin_cuenta_se_limita_igual():
    c, mail = client(), email()
    for _ in range(5):
        assert entrar(c, mail).status_code == 401
    assert entrar(c, mail).json() == {"detail": ESPERA}


def test_muchos_a_la_vez_no_se_cuelan():
    mail = email()
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: entrar(client(), mail).status_code, range(24)))
    assert codes.count(401) == 5 and codes.count(429) == 19


def test_unir_google_comparte_la_cuenta_de_fallos():
    mail, c = email(), client()
    signup(client(), mail)
    pending = auth.google_login(google.Identity(sub=uuid.uuid4().hex, email=mail, name="Dany")).pending
    c.cookies.set("ppm_google_pending", pending or "")
    for _ in range(3):
        assert c.post("/auth/google/pending", json={"password": MALA}).status_code == 401
    for _ in range(2):
        assert entrar(c, mail).status_code == 401
    r = c.post("/auth/google/pending", json={"password": PASSWORD})
    assert r.status_code == 429 and r.json() == {"detail": ESPERA}


def test_tres_enlaces_por_hora_sin_delatar_si_hay_cuenta(mailer):
    con, sin = email(), email()
    signup(client(), con)
    for mail in (con, sin):
        codes = [client().post("/auth/password-reset", json={"email": mail}).status_code for _ in range(3)]
        assert codes == [202] * 3
        r = client().post("/auth/password-reset", json={"email": mail})
        assert r.status_code == 429
        assert r.json() == {"detail": "Ya pediste varios enlaces para ese correo. Revisa también el correo no deseado,"
                                      " o espera 60 minutos para pedir otro."}
    assert [m.to for m in mailer.sent] == [con] * 3


def test_cinco_cuentas_por_hora_desde_una_conexion():
    def crear(ip: str):
        return desde(ip).post("/auth/signup", json={"name": "Dany", "email": email(), "password": PASSWORD})

    assert [crear("203.0.113.9").status_code for _ in range(5)] == [201] * 5
    r = crear("203.0.113.9")
    assert r.status_code == 429
    assert r.json() == {"detail": "Demasiados intentos de crear una cuenta desde tu conexión."
                                  " Espera 60 minutos y vuelve a probar."}
    assert crear("198.51.100.4").status_code == 201


def test_con_tope_cero_no_hay_limite(monkeypatch):
    monkeypatch.setenv("LOGIN_MAX_ATTEMPTS", "0")
    get_settings.cache_clear()
    c, mail = client(), email()
    assert {entrar(c, mail).status_code for _ in range(8)} == {401}


@pytest.mark.parametrize(("address", "expected"), [
    ("203.0.113.9", "203.0.113.9"),
    ("::ffff:203.0.113.9", "203.0.113.9"),
    ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
    ("2001:db8:1:2:bbbb::2", "2001:db8:1:2::/64"),
    ("testclient", "testclient"),
    (None, ""),
])
def test_la_conexion(address, expected):
    assert attempts.network(address) == expected


def test_la_base_guarda_huellas_y_limpia_lo_vencido():
    mail = email()
    entrar(desde("203.0.113.9"), mail)
    with psycopg.connect(owner_url()) as c:
        (key,) = c.execute("SELECT key_hash FROM res_users_attempt").fetchone() or ("",)
    assert len(key) == 64 and mail not in key
    pasa_el_tiempo(15)
    entrar(client(), email())
    with psycopg.connect(owner_url()) as c:
        assert c.execute("SELECT 1 FROM res_users_attempt WHERE key_hash = %s", (key,)).fetchone() is None


def test_la_api_no_puede_leer_ni_borrar_la_tabla(conn, new_user, as_user):
    c = as_user(new_user("limite@prueba.ppm"))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM res_users_attempt")
