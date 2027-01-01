"""Claude en PPM: el conector MCP (boceto Caso35, 12-dic).

Analogía: Claude entra con una tarjeta de acceso (oauth.py). La tarjeta abre la sala, donde ve tus
cuentas, movimientos, reportes, presupuesto y lo que viene, y el buzón, donde deja notas: cada
movimiento que anota queda «Por confirmar» y lleva su marca. Solo tú confirmas lo que dejó. Puede
corregir o borrar sus propias notas mientras sigan por confirmar; lo tuyo y lo confirmado no lo toca.

Cada herramienta llama a la misma función que usa la web (las rutas de app/routes), con las mismas
reglas: los meses cerrados no se tocan, el cuadre lo revisa la base y nadie ve el libro de otro.

Va en /mcp (en producción, https://<dominio>/api/mcp) con Streamable HTTP, sin sesiones (cada pedido
trae su llave) y respuestas en JSON.
"""

import datetime as dt
import json
import tomllib
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import anyio.to_thread
from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError
from starlette.types import Receive, Scope, Send

from app import moves, oauth
from app.db import user_transaction
from app.errors import PPMError
from app.routes import accounts as accounts_routes
from app.routes import budget as budget_routes
from app.routes import home as home_routes
from app.routes import moves as moves_routes
from app.routes import partners as partners_routes
from app.routes import pending as pending_routes
from app.routes import reports as reports_routes
from app.routes import tags as tags_routes
from app.routes.deps import CurrentSession

# La versión única de PPM, sin repetirla: la de pyproject.toml
VERSION = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]["version"]

INSTRUCTIONS = """PPM («pan para mayo») es la app de finanzas personales de esta persona, con partida doble.
- Montos como texto decimal con punto («25.00»), en la moneda de la cuenta. Fechas AAAA-MM-DD; sin fecha es hoy.
- Para anotar necesitas ids: usa ver_cuentas y ver_listas (categorías, etiquetas y personas).
- Todo lo que anotas queda «Por confirmar»: no cuenta en saldos ni reportes hasta que la persona lo confirme en PPM.
- Antes de anotar algo de un estado de cuenta, busca con buscar_movimientos para no duplicarlo.
- Solo puedes corregir o borrar lo que tú anotaste y sigue por confirmar.
- Habla de «gasto», «ingreso», «transferencia», «por confirmar»; nunca de debe, haber ni asientos."""

server = MCPServer("PPM", title="PPM", instructions=INSTRUCTIONS, version=VERSION)

_caller: ContextVar[oauth.Caller] = ContextVar("ppm_caller")

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Un mes: 2026-12")]


def _session() -> CurrentSession:
    return CurrentSession(_caller.get().user_id, "")


def _run(fn, *args, **kwargs):
    """Llama a una ruta de la web y convierte su error en uno que Claude pueda leer."""
    try:
        return fn(*args, **kwargs)
    except HTTPException as e:
        raise ToolError(str(e.detail)) from None
    except PPMError as e:
        raise ToolError(str(e)) from None
    except ValidationError as e:
        raise ToolError(_validation(e)) from None


def _validation(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5])


# --- Ver ---------------------------------------------------------------------------------------

@server.tool(annotations=READ)
def ver_cuentas() -> accounts_routes.OverviewOut:
    """Tus cuentas con su saldo: lo que tienes (efectivo, bancos), lo que debes (tarjetas, préstamos) y
    lo que te deben. Trae el id de cada una, para buscar o anotar."""
    return _run(accounts_routes.overview, session=_session())


class Listas(BaseModel):
    gastos: moves_routes.CategoriesOut
    ingresos: moves_routes.CategoriesOut
    etiquetas: list[tags_routes.TagOut]
    personas: list[accounts_routes.PartnerOut]


@server.tool(annotations=READ)
def ver_listas() -> Listas:
    """Las categorías de gasto y de ingreso, las etiquetas y las personas, con sus ids. Usa las de la
    persona al anotar; si ninguna calza, anota con clasificar_despues."""
    s = _session()
    return Listas(gastos=_run(moves_routes.categories, "expense", session=s),
                  ingresos=_run(moves_routes.categories, "income", session=s),
                  etiquetas=_run(tags_routes.list_, session=s),
                  personas=_run(accounts_routes.partners, session=s))


@server.tool(annotations=READ)
def buscar_movimientos(
    mes: Month,
    texto: Annotated[str | None, Field(max_length=80, description="Busca en la nota, la cuenta, la categoría, "
                                                                  "la persona o el monto")] = None,
    cuenta_id: int | None = None,
    categoria_id: Annotated[int | None, Field(description="Una categoría o un grupo")] = None,
    etiqueta_id: int | None = None,
    tipo: moves_routes.Kind | None = None,
    solo_por_confirmar: bool = False,
    solo_de_apps: Annotated[bool, Field(description="Solo los que anotó una app, como tú")] = False,
) -> moves_routes.MonthOut:
    """Los movimientos de un mes, día por día, con lo que entró y salió. Cada uno trae su id, si está
    confirmado (posted) y, si lo anotó una app, cuál (app)."""
    return _run(moves_routes.month, mes, cuenta_id, categoria_id, tipo, texto, solo_por_confirmar,
                etiqueta_id, solo_de_apps, session=_session())


@server.tool(annotations=READ)
def ver_movimiento(movimiento_id: int) -> moves_routes.MoveDetailOut:
    """Un movimiento completo: cuentas, categorías, personas, cuotas, etiquetas y si lo anotó una app."""
    return _run(moves_routes.detail, movimiento_id, session=_session())


@server.tool(annotations=READ)
def en_que_se_va_la_plata(
    periodo: Annotated[str, Field(pattern=r"^\d{4}(-(0[1-9]|1[0-2]))?$", description="Un mes (2026-12) o un año (2026)")],
    que: Literal["gastos", "ingresos"] = "gastos",
) -> reports_routes.CategoryReportOut:
    """Reportes › Gastos o Ingresos: por grupo y categoría, contra el periodo anterior. Solo cuenta
    lo confirmado."""
    fn = reports_routes.expenses if que == "gastos" else reports_routes.income
    return _run(fn, periodo, session=_session())


@server.tool(annotations=READ)
def ver_presupuesto(mes: Month | None = None) -> budget_routes.BudgetMonthOut:
    """El presupuesto del mes (sin mes, el de hoy): el tope, cuánto va a cada categoría, lo gastado y
    lo que queda."""
    return _run(budget_routes.get_budget, mes, session=_session())


@server.tool(annotations=READ)
def lo_que_viene(desde: dt.date, hasta: dt.date) -> home_routes.UpcomingListOut:
    """Lo que viene entre dos fechas: recurrentes, cuotas de préstamos, pagos de tarjeta y cobros o
    pagos con personas, por fecha."""
    return _run(home_routes.upcoming, desde, hasta, session=_session())


@server.tool(annotations=READ)
def ver_pendientes() -> pending_routes.InboxOut:
    """Pendientes: lo por confirmar, lo por clasificar, lo que vence y los recordatorios."""
    return _run(pending_routes.inbox, session=_session())


@server.tool(annotations=READ)
def ver_personas() -> partners_routes.PartnersOverviewOut:
    """Las personas con lo que te deben, lo que les debes y lo que les guardas."""
    return _run(partners_routes.overview, session=_session())


# --- Anotar ------------------------------------------------------------------------------------

class Parte(BaseModel):
    categoria_id: int
    monto: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


Tipo = Literal["expense", "income", "transfer", "lend", "borrow", "collect", "repay"]

TIPO_HELP = ("expense gasto, income ingreso, transfer entre tus cuentas (también pagar la tarjeta), "
             "lend le prestaste, borrow te prestó, collect te pagó lo que te debía, repay pagaste lo que debías")


def _move(tipo: str, cuenta_id: int, monto: Decimal, fecha: dt.date | None, nota: str | None,
          categoria_id: int | None, partes: list[Parte] | None, clasificar_despues: bool,
          a_cuenta_id: int | None, monto_que_entro: Decimal | None, persona_id: int | None,
          cuotas: int | None, monto_cuota: Decimal | None, moneda: str | None,
          etiqueta_ids: list[int] | None, con_quien_id: int | None) -> moves.MoveInput:
    if tipo in ("expense", "income") and not clasificar_despues:
        if partes:
            splits = [{"category_id": p.categoria_id, "amount": p.monto} for p in partes]
        elif categoria_id is not None:
            splits = [{"category_id": categoria_id, "amount": monto}]
        else:
            raise ToolError("Falta la categoría: categoria_id, partes o clasificar_despues")
    else:
        splits = []
    body = {"kind": tipo, "account_id": cuenta_id, "amount": monto, "date": fecha, "ref": nota, "pending": True,
            "splits": splits, "to_account_id": a_cuenta_id, "to_amount": monto_que_entro,
            "partner_id": persona_id, "installments": cuotas, "installment_amount": monto_cuota,
            "currency": moneda, "later": clasificar_despues, "tag_ids": etiqueta_ids or []}
    if con_quien_id is not None:
        body["with_partner_id"] = con_quien_id
    try:
        return moves_routes.MoveIn.model_validate(body).logic()
    except ValidationError as e:
        raise ToolError(_validation(e)) from None


def _anotar_doc(f):
    f.__doc__ = f.__doc__.format(tipos=TIPO_HELP)
    return f


Monto = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, description="En la moneda de la cuenta")]
Fecha = Annotated[dt.date | None, Field(description="Sin fecha: hoy")]
Nota = Annotated[str | None, Field(max_length=120, description="Lo que fue: «Taxi al aeropuerto»")]
CategoriaId = Annotated[int | None, Field(description="Gasto o ingreso de una sola categoría")]
Partes = Annotated[list[Parte] | None, Field(description="Gasto o ingreso dividido en varias categorías; suman el monto")]
Despues = Annotated[bool, Field(description="Gasto o ingreso sin categoría: va a Por clasificar")]
ACuenta = Annotated[int | None, Field(description="Transferencia: adónde entra (otra cuenta o la tarjeta)")]
Entro = Annotated[Decimal | None, Field(gt=0, max_digits=14, decimal_places=2,
                                        description="Transferencia entre monedas: lo que entró a la otra cuenta")]
Persona = Annotated[int | None, Field(description="lend, borrow, collect o repay: con quién")]
Cuotas = Annotated[int | None, Field(ge=2, le=60, description="Gasto con tarjeta en cuotas: en cuántas")]
Cuota = Annotated[Decimal | None, Field(gt=0, max_digits=14, decimal_places=2,
                                        description="Cada cuota según el banco, si tiene intereses")]
Moneda = Annotated[str | None, Field(min_length=3, max_length=3,
                                     description="Con una tarjeta: en qué moneda fue (USD); sin ella, la de la cuenta")]
Etiquetas = Annotated[list[int] | None, Field(description="Ids de etiquetas")]
ConQuien = Annotated[int | None, Field(description="Gasto o ingreso: con quién fue (solo informativo)")]


def _detail(move_id: int) -> moves_routes.MoveDetailOut:
    return _run(moves_routes.detail, move_id, session=_session())


@server.tool(annotations=WRITE)
@_anotar_doc
def anotar_movimiento(tipo: Tipo, cuenta_id: int, monto: Monto, fecha: Fecha = None, nota: Nota = None,
                      categoria_id: CategoriaId = None, partes: Partes = None, clasificar_despues: Despues = False,
                      a_cuenta_id: ACuenta = None, monto_que_entro: Entro = None, persona_id: Persona = None,
                      cuotas: Cuotas = None, monto_cuota: Cuota = None, moneda: Moneda = None,
                      etiqueta_ids: Etiquetas = None, con_quien_id: ConQuien = None) -> moves_routes.MoveDetailOut:
    """Anota un movimiento nuevo. Queda «Por confirmar» hasta que la persona lo confirme en PPM.
    tipo: {tipos}. cuenta_id es de dónde sale o adónde entra la plata (ver_cuentas)."""
    who = _caller.get()
    m = _move(tipo, cuenta_id, monto, fecha, nota, categoria_id, partes, clasificar_despues, a_cuenta_id,
              monto_que_entro, persona_id, cuotas, monto_cuota, moneda, etiqueta_ids, con_quien_id)
    move_id = _run(moves.create, who.user_id, m, who.client_id)
    return _detail(move_id)


@server.tool(annotations=WRITE)
def anotar_pago_dirigido(
    compra_id: Annotated[int, Field(description="La compra en cuotas: su id de movimiento. En ver_movimiento, "
                                                "plan.can_prepay dice si se puede y plan.has_interest si tiene interés")],
    monto: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, description="Lo que pagó, en la moneda de la compra")],
    cuenta_id: Annotated[int, Field(description="De qué cuenta (efectivo o banco) salió")],
    como: Annotated[Literal["next", "fewer", "smaller"], Field(
        description="Cómo lo aplicó el banco: next adelanta las próximas, fewer menos cuotas, smaller cuotas más chicas")],
    fecha: Fecha = None,
    falta_segun_banco: Annotated[Decimal | None, Field(
        ge=0, max_digits=14, decimal_places=2,
        description="Solo si la compra tiene interés y no es next: lo que el banco aún va a cobrar en total después "
                    "de este pago. Es dato del banco: pregúntalo, no lo calcules")] = None,
    banco_cobra_la_del_mes: Annotated[bool, Field(
        description="El banco igual cobra entera la cuota del ciclo en que se pagó, y el pago baja las que siguen: lo "
                    "normal. Falso solo si la persona dice que el banco se la descontó")] = True,
) -> moves_routes.MoveDetailOut:
    """Anota un pago a la tarjeta dirigido a las cuotas de una compra («Dirigir pago» del BCP). Queda «Por
    confirmar»: las cuotas cambian recién cuando la persona lo confirma en PPM. No se corrige: bórralo y anótalo
    de nuevo."""
    who = _caller.get()
    plan = _detail(compra_id).plan
    if plan is None or plan.plan_id is None:
        raise ToolError("Ese movimiento no es una compra en cuotas")
    _, pay = _run(moves.prepay_plan, who.user_id, plan.plan_id, monto, fecha, cuenta_id, como, falta_segun_banco,
                  True, who.client_id, banco_cobra_la_del_mes)
    return _detail(pay)


def _own(move_id: int) -> None:
    """Claude solo toca lo que anotó él y sigue por confirmar (respuesta 2 del boceto)."""
    who = _caller.get()
    with user_transaction(who.user_id) as conn:
        row = conn.execute("SELECT oauth_client_id, state FROM account_move WHERE id = %s", (move_id,)).fetchone()
    if row is None:
        raise ToolError("No encontramos ese movimiento")
    client_id, state = row
    if client_id != who.client_id:
        raise ToolError("Ese movimiento no lo anotaste tú: solo la persona lo cambia, en PPM")
    if state != "draft":
        raise ToolError("Ese movimiento ya está confirmado: solo la persona lo cambia, en PPM")


@server.tool(annotations=WRITE)
@_anotar_doc
def corregir_movimiento(movimiento_id: int, tipo: Tipo, cuenta_id: int, monto: Monto, fecha: Fecha = None,
                        nota: Nota = None, categoria_id: CategoriaId = None, partes: Partes = None,
                        clasificar_despues: Despues = False, a_cuenta_id: ACuenta = None,
                        monto_que_entro: Entro = None, persona_id: Persona = None, cuotas: Cuotas = None,
                        monto_cuota: Cuota = None, moneda: Moneda = None, etiqueta_ids: Etiquetas = None,
                        con_quien_id: ConQuien = None) -> moves_routes.MoveDetailOut:
    """Corrige un movimiento que anotaste tú y sigue por confirmar. Mándalo completo, como al anotarlo:
    lo que no mandes se borra. Sigue «Por confirmar». tipo: {tipos}."""
    _own(movimiento_id)
    m = _move(tipo, cuenta_id, monto, fecha, nota, categoria_id, partes, clasificar_despues, a_cuenta_id,
              monto_que_entro, persona_id, cuotas, monto_cuota, moneda, etiqueta_ids, con_quien_id)
    _run(moves.update, _caller.get().user_id, movimiento_id, m)
    return _detail(movimiento_id)


class Borrado(BaseModel):
    borrado: int


@server.tool(annotations=DELETE)
def borrar_movimiento(movimiento_id: int) -> Borrado:
    """Borra un movimiento que anotaste tú y sigue por confirmar (por ejemplo, uno duplicado)."""
    _own(movimiento_id)
    _run(moves.delete, _caller.get().user_id, movimiento_id)
    return Borrado(borrado=movimiento_id)


# --- La puerta HTTP ----------------------------------------------------------------------------

async def _unauthorized(send: Send, error: str) -> None:
    body = json.dumps({"error": error, "error_description": "Conecta PPM otra vez desde tu app"}).encode()
    challenge = f'Bearer error="{error}", resource_metadata="{oauth.resource_metadata_url()}"'
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"www-authenticate", challenge.encode())]})
    await send({"type": "http.response.body", "body": body})


class _Endpoint:
    """/mcp: revisa la llave y atiende el pedido de MCP como esa persona y esa app. Es una clase y no
    una función para que Starlette la trate como app ASGI y no como vista."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        auth = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        who = await anyio.to_thread.run_sync(oauth.caller, token) if token else None
        if who is None:
            await _unauthorized(send, "invalid_token" if token else "invalid_request")
            return
        reset = _caller.set(who)
        try:
            # Un administrador por pedido: sin sesiones no hay nada que guardar entre uno y otro
            manager = StreamableHTTPSessionManager(app=server._lowlevel_server, json_response=True, stateless=True)
            async with manager.run():
                await manager.handle_request(scope, receive, send)
        finally:
            _caller.reset(reset)


endpoint = _Endpoint()
