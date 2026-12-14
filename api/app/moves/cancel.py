"""Cancelar lo que falta de unas cuotas o de un reparto en el tiempo."""

import datetime as dt
from decimal import Decimal

import psycopg

from app.accounts import AccountError, _translate
from app.db import one, scalar, user_transaction
from app.moves.build import _write
from app.moves.common import ZERO, Line, _accounts, _base_code, _money_account, _rate, _round, _side, fmt
from app.moves.deferrals import DEFERRAL_ROLE
from app.moves.models import MoveInput
from app.moves.save import _create


def cancel_deferral(user_id: int, move_id: int, on: dt.date | None, refund: Decimal, account_id: int | None,
                    rate: Decimal | None) -> None:
    """Cancelar lo que falta de un reparto: lo que te devolvieron (o devolviste) entra a (o sale de) tu
    cuenta y el resto cuenta ese día como gasto (o ingreso). Las partes que faltaban ya no se generan."""
    with user_transaction(user_id) as conn:
        row = conn.execute("""
            SELECT d.id, d.kind, d.category_account_id, d.cancel_move_id, m.ref, m.state = 'posted'
              FROM account_deferral d JOIN account_move m ON m.id = d.move_id WHERE d.move_id = %s""",
                           (move_id,)).fetchone()
        if row is None:
            raise AccountError(404, "Ese movimiento no está repartido en el tiempo")
        did, kind, category, canceled, ref, posted = row
        if canceled is not None:
            raise AccountError(400, "Ya cancelaste lo que faltaba: borra esa cancelación para deshacerla")
        if not posted:
            raise AccountError(400, "Confírmalo primero: todavía no empezó a contar")
        try:
            with conn.transaction():
                today = scalar(conn, "SELECT user_today()")
                when = on or today
                if when > today:
                    raise AccountError(400, "La fecha no puede ser futura")
                conn.execute("SELECT post_deferrals()")   # lo que ya tocaba, con su asiento
                last, remaining = one(conn, """
                    SELECT max(l.date) FILTER (WHERE m.id IS NOT NULL),
                           coalesce(sum(l.amount) FILTER (WHERE m.id IS NULL), 0)
                      FROM account_deferral_line l
                      LEFT JOIN account_move m ON m.deferral_id = l.deferral_id AND m.deferral_sequence = l.sequence
                     WHERE l.deferral_id = %s""", (did,))
                if remaining == 0:
                    raise AccountError(400, "Ya contaron todas las partes: no queda nada que cancelar")
                if last is not None and when < last:
                    raise AccountError(400, f"Ese día es antes de la parte del {last:%d/%m/%Y}, que ya contó")
                base_id = scalar(conn, "SELECT currency_id FROM res_users")
                into = kind == "expense"   # en un gasto lo devuelto entra a tu cuenta; en un ingreso sale
                hold = scalar(conn, "SELECT system_account(%s)", (DEFERRAL_ROLE[kind],))
                lines: list[Line] = [_side(hold, remaining, base_id, remaining, None, not into)]
                back = ZERO
                if refund > 0:
                    accs = _accounts(conn, [account_id] if account_id is not None else [])
                    if account_id is not None and accs.get(account_id) is not None and accs[account_id].card:
                        raise AccountError(400, "Elige una cuenta, no una tarjeta: si volvió a la tarjeta, "
                                                "regístralo como reembolso")
                    money = _money_account(accs, account_id, "adonde entró" if into else "de donde salió")
                    r = _rate(conn, money, base_id, when, rate)
                    back = _round(refund * r)
                    # En la misma moneda en que pagaste (o cobraste): lo devuelto vale lo que costó, al tipo
                    # de entonces; la diferencia con el de hoy es la ganancia o el costo del cambio
                    worth = back
                    if money.currency_id != base_id:
                        orig = conn.execute("""
                            SELECT l.currency_id, abs(l.amount_currency), abs(l.balance) FROM account_move_line l
                             WHERE l.move_id = %s AND l.account_id <> %s ORDER BY l.id LIMIT 1""",
                                            (move_id, hold)).fetchone()
                        if orig and orig[0] == money.currency_id and orig[1]:
                            worth = _round(refund * orig[2] / orig[1])
                    if worth > remaining:
                        raise AccountError(400, f"No puede ser más de lo que falta ({fmt(_base_code(conn), remaining)})")
                    lines.append(_side(money.id, back, money.currency_id, refund, None, into))  # type: ignore[arg-type]
                    diff = (back - worth) if into else (worth - back)
                    if diff:
                        fx = scalar(conn, "SELECT system_account(%s)", ("fx_gain" if diff > 0 else "fx_loss",))
                        lines.append((fx, ZERO, diff, base_id, -diff, None) if diff > 0
                                     else (fx, -diff, ZERO, base_id, -diff, None))
                    back = worth
                rest = remaining - back
                if rest > 0:
                    lines.append(_side(category, rest, base_id, rest, None, into))
                cancel = scalar(conn,
                    "INSERT INTO account_move (date, ref, state) VALUES (%s, %s, 'posted') RETURNING id",
                    (when, f"Cancelación de {ref or 'lo repartido'}"))
                _write(conn, cancel, lines)
                conn.execute("UPDATE account_deferral SET cancel_move_id = %s WHERE id = %s", (cancel, did))
        except psycopg.Error as e:
            raise _translate(e) from None


def cancel_plan(user_id: int, plan_id: int, kind: str, on: dt.date | None, charged: Decimal | None,
                account_id: int | None) -> int:
    """Cancelar las cuotas que faltan: «Lo devolví» o «Pagué lo que faltaba». Al pagar lo que faltaba
    desde una cuenta, se registra también el pago de la tarjeta. Devuelve la compra."""
    if kind == "returned" and (charged is not None or account_id is not None):
        raise AccountError(400, "Si lo devolviste, no hay nada que pagar")
    with user_transaction(user_id) as conn:
        row = conn.execute("SELECT move_id, card_account_id, trim(c.name) FROM account_installment_plan p"
                           " JOIN res_currency c ON c.id = p.currency_id WHERE p.id = %s", (plan_id,)).fetchone()
        if row is None:
            raise AccountError(404, "No encontramos esa compra en cuotas")
        purchase, card, currency = row
        try:
            with conn.transaction():
                when = on or scalar(conn, "SELECT user_today()")
                conn.execute("SELECT cancel_installment_plan(%s, %s, %s, %s)", (plan_id, kind, when, charged))
                if account_id is not None:
                    pay = _create(conn, MoveInput("transfer", account_id, charged, when, None, to_account_id=card,  # type: ignore[arg-type]
                                                  currency=currency))
                    conn.execute("UPDATE account_installment_plan SET cancel_payment_move_id = %s WHERE id = %s",
                                 (pay, plan_id))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except psycopg.Error as e:
            raise _translate(e) from None
        return purchase
