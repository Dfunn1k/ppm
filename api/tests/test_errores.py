"""Los errores que ve la persona salen por un solo traductor (app/errors.py)."""

import ast
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import errors
from app.accounts import AccountError
from app.errors import PPMError

RUTAS = Path(__file__).parent.parent / "app" / "routes"


def test_un_ppmerror_sale_con_su_codigo_y_su_mensaje():
    api = FastAPI()
    errors.install(api)

    @api.get("/falla")
    def falla():
        raise AccountError(409, "Ya está conciliado")

    r = TestClient(api).get("/falla")
    assert (r.status_code, r.json()) == (409, {"detail": "Ya está conciliado"})


def test_las_familias_de_error_son_ppmerror():
    from app import auth, rates, users
    for cls in (AccountError, rates.RateError, users.CurrencyError, users.ShortcutError, users.LayoutError,
                users.SetupError, auth.EmailTaken, auth.BadCredentials, auth.PendingExpired, auth.GoogleInUse,
                auth.NoOtherKey, auth.WrongConfirmation):
        assert issubclass(cls, PPMError), cls.__name__


def test_ninguna_ruta_traduce_errores_a_mano():
    """Un except que solo convierte el error en HTTPException ya lo hace el traductor: no se repite."""
    a_mano = []
    for p in sorted(RUTAS.glob("*.py")):
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Raise):
                exc = n.body[0].exc
                if isinstance(exc, ast.Call) and getattr(exc.func, "id", None) in ("HTTPException", "_http"):
                    args = ast.unparse(exc)
                    if "e.status" in args or "str(e)" in args:
                        a_mano.append(f"{p.name}:{n.lineno}")
    assert not a_mano, f"Estos except traducen a mano; deja que lo haga app/errors.py: {a_mano}"
