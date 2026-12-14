"""El registro de cada pedido, con su número.

Analogía: cada reclamo recibe un número de ticket. Cada pedido a la API recibe un código corto (como
«7F3K2Q»): va en la cabecera `X-Request-Id` de la respuesta y en una línea JSON en la salida del
contenedor (`docker logs`), con la ruta, el estado y cuánto tardó. Si algo falla sin que nadie lo
haya previsto, la línea lleva además el error y su traza, y la persona ve el mismo código para
avisar: «Algo falló de nuestro lado. Intenta otra vez; si sigue pasando, avísanos con el código 7F3K2Q.»
Con ese código se encuentra el error: `docker compose logs api | grep 7F3K2Q`.

Lo que no entra en el registro, a propósito: la parte de la ruta después de «?» (puede llevar lo que
la persona buscó), el cuerpo del pedido y las cabeceras (llevan la sesión). Los avisos de los demás
registros de PPM (`ppm.*`) salen en el mismo formato y con el código del pedido en el que pasaron.

Los errores previstos (`PPMError`, con su mensaje para la persona) no cambian: salen por `errors.py`
y aquí solo queda su línea con el estado.
"""

import contextvars
import datetime as dt
import json
import logging
import secrets
import sys
import time
import traceback

from starlette.types import ASGIApp, Message, Receive, Scope, Send

ALFABETO = "23456789ABCDEFGHJKMNPQRSTVWXYZ"   # sin 0/O, 1/I/L ni U: se dicta y se copia sin dudas
LARGO = 6
CABECERA = "X-Request-Id"

_pedido: contextvars.ContextVar[str | None] = contextvars.ContextVar("pedido", default=None)
log = logging.getLogger("ppm.pedidos")


def nuevo_codigo() -> str:
    return "".join(secrets.choice(ALFABETO) for _ in range(LARGO))


def mensaje_de_error(codigo: str) -> str:
    return f"Algo falló de nuestro lado. Intenta otra vez; si sigue pasando, avísanos con el código {codigo}."


class Json(logging.Formatter):
    """Una línea JSON por registro: el momento (UTC), el nivel, quién lo escribe, el pedido y el mensaje,
    más los campos que traiga en `extra={"campos": {...}}`."""

    def format(self, record: logging.LogRecord) -> str:
        linea = {
            "t": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(timespec="milliseconds"),
            "nivel": record.levelname,
            "de": record.name,
            "pedido": _pedido.get(),
            "mensaje": record.getMessage(),
        }
        linea.update(getattr(record, "campos", {}))
        if record.exc_info and "traza" not in linea:
            linea["traza"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(linea, ensure_ascii=False, default=str)


class _Salida(logging.StreamHandler):
    """Escribe en la salida que haya en ese momento (en las pruebas, pytest la cambia en cada una)."""

    @property
    def stream(self):  # type: ignore[override]  — una propiedad en vez del atributo de StreamHandler
        return sys.stdout

    @stream.setter
    def stream(self, _valor) -> None:
        pass


def configurar() -> None:
    """Los registros de PPM (`ppm.*`) van a la salida en JSON. Una sola vez, aunque se llame de nuevo."""
    ppm = logging.getLogger("ppm")
    if not any(isinstance(h.formatter, Json) for h in ppm.handlers):
        salida = _Salida()
        salida.setFormatter(Json())
        ppm.addHandler(salida)
    ppm.setLevel(logging.INFO)
    ppm.propagate = False


class Registro:
    """Middleware ASGI: le da su código a cada pedido HTTP, lo registra y atrapa lo que nadie previó."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        codigo = nuevo_codigo()
        token = _pedido.set(codigo)
        inicio = time.perf_counter()
        estado = 500
        empezada = False

        async def enviar(message: Message) -> None:
            nonlocal estado, empezada
            if message["type"] == "http.response.start":
                estado = message["status"]
                empezada = True
                message.setdefault("headers", [])
                message["headers"] = [*message["headers"], (CABECERA.lower().encode(), codigo.encode())]
            await send(message)

        campos = {"metodo": scope["method"], "ruta": scope["path"]}
        try:
            await self.app(scope, receive, enviar)
        except Exception as e:   # noqa: BLE001 — lo que nadie previó: se registra y la persona recibe su código
            campos |= {"estado": 500, "ms": _ms(inicio), "error": f"{type(e).__name__}: {e}",
                       "traza": "".join(traceback.format_exception(e))}
            log.error("Error inesperado", extra={"campos": campos})
            if not empezada:
                cuerpo = json.dumps({"detail": mensaje_de_error(codigo)}, ensure_ascii=False).encode()
                await send({"type": "http.response.start", "status": 500, "headers": [
                    (b"content-type", b"application/json"), (b"content-length", str(len(cuerpo)).encode()),
                    (CABECERA.lower().encode(), codigo.encode())]})
                await send({"type": "http.response.body", "body": cuerpo})
        else:
            if not (scope["path"] == "/health" and estado < 400):   # el monitor pregunta cada pocos minutos
                log.info("Pedido", extra={"campos": campos | {"estado": estado, "ms": _ms(inicio)}})
        finally:
            _pedido.reset(token)

def _ms(inicio: float) -> float:
    return round((time.perf_counter() - inicio) * 1000, 1)
