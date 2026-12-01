"""Presupuesto con tope y reparto: el mes con lo planeado al lado de lo gastado, guardar el plan desde un
mes, borrarlo y los movimientos de una línea. La lógica está en app/budget.py; aquí solo se traduce de y
a JSON."""

import datetime as dt
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import budget
from app.accounts import AccountError
from app.routes.deps import CurrentSession, current_session

router = APIRouter(tags=["presupuesto"])

Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


def _http(e: AccountError) -> HTTPException:
    return HTTPException(e.status, str(e))


# --- Salida -----------------------------------------------------------------------------------

class BudgetCategoryOut(BaseModel):
    id: int
    name: str
    icon: str | None
    color: int | None
    active: bool
    planned: Decimal | None          # su monto, si el grupo se reparte por categoría
    spent: Decimal                   # lo gastado en el mes (un reembolso resta)
    average: Decimal                 # lo gastado por mes, en promedio, en los meses de antes


class BudgetGroupOut(BaseModel):
    id: int
    name: str
    icon: str | None
    color: int | None
    active: bool
    planned: Decimal | None          # el monto del grupo entero; None si no tiene o va por categoría
    spent: Decimal                   # todo lo gastado en el grupo
    average: Decimal
    children: list[BudgetCategoryOut]


class UnplannedOut(BaseModel):
    id: int
    name: str
    group: str | None
    icon: str | None
    color: int | None
    spent: Decimal


class AveragesOut(BaseModel):
    first: dt.date | None            # el primer mes del promedio
    last: dt.date | None
    months: int                      # entre cuántos meses se divide (0 a 3)
    total: Decimal                   # lo gastado por mes en todo


class AgeOut(BaseModel):
    days: int | None                 # la edad del dinero; None sin gastos todavía
    outflows: int                    # cuántos gastos promedia (hasta 10)


class BudgetMonthOut(BaseModel):
    started: bool                    # tienes algún plan
    month: dt.date
    plan_from: dt.date | None        # desde qué mes vale el plan de este mes; None: no tiene
    first: dt.date | None            # el primer mes con plan
    amount: Decimal                  # el tope
    planned: Decimal                 # lo repartido
    to_save: Decimal                 # para ahorrar: el tope menos lo repartido
    spent: Decimal                   # todo lo gastado en el mes
    left: Decimal                    # el tope menos lo gastado
    groups: list[BudgetGroupOut]
    unplanned: list[UnplannedOut]
    unclassified: Decimal            # lo que salió a Por clasificar: todavía no cuenta
    averages: AveragesOut
    age: AgeOut


class BudgetLineOut(BaseModel):
    move_id: int
    date: dt.date
    ref: str
    amount: Decimal                  # lo gastado; un reembolso, negativo
    category: str
    icon: str | None
    color: int | None


# --- Entrada ----------------------------------------------------------------------------------

class PlanLineIn(BaseModel):
    account_id: int                  # un grupo de gasto entero o una categoría
    amount: Amount


class PlanIn(BaseModel):
    date_from: Month                 # desde qué mes vale
    amount: Amount                   # el tope
    lines: list[PlanLineIn] = Field(default_factory=list, max_length=500)


# --- Rutas ------------------------------------------------------------------------------------

@router.get("/budget", summary="El presupuesto de un mes: el tope, lo repartido y lo gastado")
def get_budget(month: Annotated[Month | None, Query()] = None,
               session: CurrentSession = Depends(current_session)) -> BudgetMonthOut:
    try:
        return BudgetMonthOut(**asdict(budget.month_view(session.user_id, budget.parse_month(month) if month else None)))
    except AccountError as e:
        raise _http(e) from None


@router.put("/budget", summary="Guardar el plan desde un mes, hasta que lo cambies")
def save_plan(body: PlanIn, session: CurrentSession = Depends(current_session)) -> BudgetMonthOut:
    try:
        return BudgetMonthOut(**asdict(budget.save(session.user_id, budget.parse_month(body.date_from), body.amount,
                                                   [(x.account_id, x.amount) for x in body.lines])))
    except AccountError as e:
        raise _http(e) from None


@router.delete("/budget", summary="Borrar el presupuesto: todos los planes")
def reset(session: CurrentSession = Depends(current_session)) -> BudgetMonthOut:
    return BudgetMonthOut(**asdict(budget.reset(session.user_id)))


@router.get("/budget/lines/{account_id}", summary="Los movimientos del mes que cuentan en una línea")
def line_moves(account_id: int, month: Annotated[Month, Query()],
               session: CurrentSession = Depends(current_session)) -> list[BudgetLineOut]:
    try:
        return [BudgetLineOut(**asdict(x)) for x in budget.line_moves(session.user_id, account_id, budget.parse_month(month))]
    except AccountError as e:
        raise _http(e) from None
