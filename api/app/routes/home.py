"""El Inicio (I1) en una sola llamada."""

from dataclasses import asdict
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import home as logic
from app import home_catalog
from app.accounts import AccountError
from app.routes.deps import CurrentSession, current_session
from app.routes.moves import MoveSummaryOut

router = APIRouter(tags=["inicio"])


class TopCategoryOut(BaseModel):
    id: int
    name: str
    icon: str | None
    color: int | None
    amount: Decimal
    share: int


class ForeignOut(BaseModel):
    currency: str
    amount: Decimal
    rate: Decimal
    rate_date: dt.date
    stale: bool


class HomeAccountOut(BaseModel):
    id: int
    name: str
    icon: str | None
    currency: str
    amount: Decimal
    base: Decimal


class HomeSetupAccountOut(BaseModel):
    id: int
    name: str
    icon: str | None
    subtitle: str | None
    amount: Decimal
    currency: str
    shown: bool


class HomeSetupOut(BaseModel):
    accounts: list[HomeSetupAccountOut]
    account_id: int | None


class HomeSetupIn(BaseModel):
    order: Annotated[list[int], Field(max_length=200)]    # todas las cuentas de dinero, en el orden del Inicio
    hidden: Annotated[list[int], Field(max_length=200)] = []   # las que no se ven en el Inicio
    account_id: int | None = None                          # la del + fuera de una cuenta; None = elegirla cada vez


class HomeOut(BaseModel):
    currency: str
    real_total: Decimal
    have_total: Decimal
    custody_total: Decimal
    owe_total: Decimal
    overdue_pending: int
    unclassified: int
    month: str
    income_total: Decimal
    expense_total: Decimal
    saved: Decimal
    saved_percent: int | None
    top: list[TopCategoryOut]
    recent: list[MoveSummaryOut]
    foreign: list[ForeignOut]
    accounts: list[HomeAccountOut]


class GroupPaceOut(BaseModel):
    id: int
    name: str
    icon: str | None
    color: int | None
    amount: Decimal
    previous: Decimal


class SpendDayOut(BaseModel):
    date: dt.date
    amount: Decimal


class SpendingOut(BaseModel):
    month: str
    through: dt.date | None
    expense: Decimal
    previous: Decimal
    groups: list[GroupPaceOut]
    days: list[SpendDayOut]


class UpcomingOut(BaseModel):
    date: dt.date
    kind: Literal["recurring", "loan", "card", "partner"]
    name: str
    currency: str
    amount: Decimal              # + entra, − sale
    base: Decimal | None         # en moneda base al tipo de hoy (None si falta el tipo)
    recurring_id: int | None
    account_id: int | None       # el préstamo o la tarjeta
    partner_id: int | None


class UpcomingListOut(BaseModel):
    today: dt.date
    currency: str
    items: list[UpcomingOut]


class FrequentOut(BaseModel):
    ref: str
    category_id: int
    category: str
    icon: str | None
    color: int | None
    account_id: int
    account: str
    currency: str
    amount: Decimal | None       # si casi siempre es el mismo
    count: int
    last: dt.date


class SharedMoveOut(BaseModel):
    id: int
    date: dt.date
    ref: str
    people: list[str]
    mine: Decimal
    total: Decimal
    paid_by_other: bool


class SharedOut(BaseModel):
    month: str
    mine: Decimal
    total: Decimal
    owed: Decimal                # lo que todavía te deben de estos gastos
    owe: Decimal                 # y lo que todavía debes
    moves: list[SharedMoveOut]


@router.get("/home", summary="El Inicio: hoy y el mes elegido")
def home(month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
         session: CurrentSession = Depends(current_session)) -> HomeOut:
    return HomeOut.model_validate(asdict(logic.home(session.user_id, month)))


@router.get("/home/spending", summary="El gasto del mes día por día y contra el mes anterior hasta el mismo día")
def spending(month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
             session: CurrentSession = Depends(current_session)) -> SpendingOut:
    return SpendingOut.model_validate(asdict(logic.spending(session.user_id, month)))


@router.get("/home/upcoming", summary="Lo que viene: recurrentes, cuotas, pagos de tarjeta y cobros con personas, por fecha")
def upcoming(start: Annotated[dt.date, Query(alias="from")], end: Annotated[dt.date, Query(alias="to")],
             session: CurrentSession = Depends(current_session)) -> UpcomingListOut:
    try:
        return UpcomingListOut.model_validate(asdict(home_catalog.upcoming(session.user_id, start, end)))
    except AccountError as e:
        raise HTTPException(e.status, str(e)) from None


@router.get("/home/frequent", summary="Registrar rápido: tus gastos de siempre de los últimos 90 días")
def frequent(session: CurrentSession = Depends(current_session)) -> list[FrequentOut]:
    return [FrequentOut.model_validate(asdict(f)) for f in home_catalog.frequent(session.user_id)]


@router.get("/home/shared", summary="Lo compartido: los gastos del mes con la parte de otra persona")
def shared(month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
           session: CurrentSession = Depends(current_session)) -> SharedOut:
    return SharedOut.model_validate(asdict(home_catalog.shared(session.user_id, month)))


@router.get("/home/setup", summary="Más › Inicio: las cuentas del Inicio, su orden y la cuenta del +")
def setup(session: CurrentSession = Depends(current_session)) -> HomeSetupOut:
    return HomeSetupOut.model_validate(asdict(logic.setup(session.user_id)))


@router.put("/home/setup", summary="Guardar Más › Inicio")
def save_setup(body: HomeSetupIn, session: CurrentSession = Depends(current_session)) -> HomeSetupOut:
    try:
        return HomeSetupOut.model_validate(asdict(logic.save_setup(session.user_id, body.order, body.hidden, body.account_id)))
    except AccountError as e:
        raise HTTPException(e.status, str(e)) from None
