"""Los errores que ve la persona, en un solo lugar.

La lógica lanza un `PPMError` (o una de sus hijas: `AccountError`, `RateError`…) con el código HTTP y
el mensaje en las palabras de la gente; un solo traductor, registrado en `main.py`, lo convierte en
la respuesta `{"detail": mensaje}`, la misma forma que `HTTPException` de FastAPI. Las rutas no
atrapan errores para traducirlos: solo atrapan los que cambian lo que hacen (volver a una página
con un aviso, en el inicio con Google).

Quedan fuera, a propósito: los de OAuth (`oauth.OAuthError`, `oauth.BadClient`), que responden con
el formato del estándar, y los que solo dirigen el flujo dentro de la lógica (`google.GoogleError`,
`statement_file.FileError`).
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class PPMError(Exception):
    """Un pedido que no se puede cumplir. `status` dice por qué (400, 401, 404, 409, 410, 423, 429 o 502) y el
    mensaje es para la persona."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _respond(_request: Request, e: Exception) -> JSONResponse:
    if not isinstance(e, PPMError):   # no pasa: solo se registra para PPMError
        raise e
    return JSONResponse({"detail": str(e)}, status_code=e.status)


def install(app: FastAPI) -> None:
    """Registra el traductor: todo PPMError que llega hasta la ruta sale como respuesta."""
    app.add_exception_handler(PPMError, _respond)
