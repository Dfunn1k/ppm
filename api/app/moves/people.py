"""Lo que se mueve con otra persona: prestar, cobrar, pagar, guardar y devolver su plata."""

import datetime as dt
from decimal import Decimal

import psycopg

from app.accounts import AccountError
from app.db import one, scalar
from app.moves.common import (
    PERSON_KINDS,
    Line,
    _Acc,
    _accounts,
    _cost,
    _first,
    _limit_message,
    _money_account,
    _partner,
    _rate,
    _round,
    _side,
    _use_currency,
    owed,
)
from app.moves.models import MoveInput
from app.moves.plans import _installment_total, _parts


def _build_person(conn: psycopg.Connection, m: MoveInput, on: dt.date, base_id: int,
                  move_id: int | None) -> tuple[str, list[Line]]:
    role, into = PERSON_KINDS[m.kind]
    name = _partner(conn, m.partner_id, "a quién" if m.kind in ("lend", "repay", "custody_out") else "quién")
    accs = _accounts(conn, [m.account_id] if m.account_id else [])
    # Prestar la tarjeta: la persona compra con tu tarjeta; el banco te cobra a ti y ella te debe a ti
    card = m.kind == "lend" and m.account_id in accs and accs[m.account_id].card
    money = _money_account(accs, m.account_id, "adonde entra" if into else "de donde sale",
                           _use_currency(conn, m.currency, base_id) if card else None)
    # Cobrar o pagar en otra moneda: la deuda es en dólares y la plata entra o sale en soles (o al revés)
    debt_id, debt_code, debt_amount = money.currency_id, money.currency or "", m.amount
    if m.debt_currency is not None or m.debt_amount is not None:
        if m.kind not in ("collect", "repay"):
            raise AccountError(400, "En otra moneda va solo un cobro o un pago de una deuda")
        debt_id, debt_code = _use_currency(conn, m.debt_currency, base_id)
        if debt_id == money.currency_id:
            debt_amount = m.amount
        elif m.debt_amount is None or m.debt_amount <= 0:
            raise AccountError(400, f"Escribe cuánto de la deuda en {debt_code} cancela")
        else:
            debt_amount = m.debt_amount
    cross = debt_id != money.currency_id
    # Un cobro, un pago o una devolución no pueden pasar de lo que hay (no queda un «me deben» negativo)
    if m.kind in ("collect", "repay", "custody_out"):
        have = owed(conn, role, m.partner_id, debt_id, move_id)  # type: ignore[arg-type]
        if debt_amount > have:
            raise AccountError(400, _limit_message(m.kind, name, debt_code, have))
    person = scalar(conn, "SELECT system_account(%s)", (role,))
    n = _first(name)
    if cross:
        lines = _cross_person(conn, m, on, base_id, move_id, money, person, role, debt_id, debt_amount)  # type: ignore[arg-type]
        return (f"{n} me pagó" if m.kind == "collect" else f"Pago a {n}"), lines
    rate = _rate(conn, money, base_id, on, m.rate)
    base = _round(m.amount * rate)
    ref = {"lend": f"Préstamo a {n}", "borrow": f"Préstamo de {n}", "collect": f"{n} me pagó",
           "repay": f"Pago a {n}", "custody_in": f"Plata de {n} para guardar",
           "custody_out": f"Devolución a {n}"}[m.kind]
    if m.installments is not None:
        if not card:
            raise AccountError(400, "En cuotas va solo un gasto o un préstamo con tarjeta")
        return ref, _lend_in_installments(conn, m, money, person, rate, base_id)
    return ref, [_side(money.id, base, money.currency_id, m.amount, None, into),  # type: ignore[arg-type]
                 _side(person, base, money.currency_id, m.amount, m.partner_id, not into)]  # type: ignore[arg-type]


def _debt_book(conn: psycopg.Connection, account: int, partner: int, currency: int, base_id: int,
               amount: Decimal, move_id: int | None) -> Decimal:
    """Cuánto vale en libros (en moneda base) esa parte de lo que se debe con una persona: a su valor
    promedio, como lo que sale de una cuenta en otra moneda. Si se cancela todo, su valor exacto."""
    if currency == base_id:
        return amount
    qty, book = one(conn, """
        SELECT coalesce(sum(l.amount_currency), 0), coalesce(sum(l.balance), 0)
          FROM account_move_line l JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted'
         WHERE l.account_id = %s AND l.partner_id = %s AND l.currency_id = %s AND mv.id <> coalesce(%s, 0)""",
        (account, partner, currency, move_id))
    if amount == abs(qty):
        return abs(book)
    return _round(amount * abs(book) / abs(qty))


def _cross_person(conn: psycopg.Connection, m: MoveInput, on: dt.date, base_id: int, move_id: int | None,
                  money: _Acc, person: int, role: str, debt_id: int, debt_amount: Decimal) -> list[Line]:
    """Un cobro o un pago en otra moneda, como una casa de cambio que cancela la deuda: la deuda baja en
    su moneda, a su valor en libros, y la plata entra o sale en la de la cuenta. Si lo que entró (o lo
    que costó lo que salió) no es igual a lo que valía la deuda, la diferencia es la realizada:
    «Ganancia por tipo de cambio» o «Costo del cambio»."""
    book = _debt_book(conn, person, m.partner_id, debt_id, base_id, debt_amount, move_id)  # type: ignore[arg-type]
    if m.kind == "collect":
        got = m.amount if money.currency_id == base_id else book
        lines = [_side(money.id, got, money.currency_id, m.amount, None, True),  # type: ignore[arg-type]
                 _side(person, book, debt_id, debt_amount, m.partner_id, False)]
        diff = got - book
    else:
        paid = m.amount if money.currency_id == base_id else _cost(conn, money, m.amount, on, move_id, m.rate)
        lines = [_side(money.id, paid, money.currency_id, m.amount, None, False),  # type: ignore[arg-type]
                 _side(person, book, debt_id, debt_amount, m.partner_id, True)]
        diff = book - paid
    if diff:
        fx = scalar(conn, "SELECT system_account(%s)", ("fx_gain" if diff > 0 else "fx_loss",))
        lines.append((fx, Decimal(0), diff, base_id, -diff, None) if diff > 0
                     else (fx, -diff, Decimal(0), base_id, -diff, None))
    return lines


def _lend_in_installments(conn: psycopg.Connection, m: MoveInput, money: _Acc, person: int, rate: Decimal,
                          base_id: int) -> list[Line]:
    """Le presté la tarjeta en cuotas: la tarjeta sube por todas las cuotas y la persona te las debe
    todas desde la compra, una parte por cuota. No hay reparto de capital e interés: no es tu gasto."""
    total = _installment_total(m)
    parts = _parts(m, total)
    total_base = _round(total * rate)
    bases = [_round(p * rate) for p in parts[:-1]]
    bases.append(total_base - sum(bases, Decimal(0)))
    lines: list[Line] = [_side(money.id, total_base, money.currency_id, total, None, False)]  # type: ignore[arg-type]
    lines += [_side(person, b, money.currency_id, p, m.partner_id, True)  # type: ignore[arg-type]
              for p, b in zip(parts, bases, strict=True)]
    return lines
