"""Las compras en cuotas de una tarjeta: el total, su calendario y su detalle."""

import datetime as dt
from decimal import Decimal

import psycopg

from app.accounts import AccountError
from app.db import row_as, rows_as, scalar
from app.moves.common import ZERO, _accounts, _round
from app.moves.models import CancelOf, MoveInput, PlanCancel, PlanDetail, PlanLine, PlanPrepayment


def _installment_total(m: MoveInput) -> Decimal:
    """Lo que le deberás al banco con las cuotas: la cuota del cronograma × n (sin ella, el precio)."""
    n = m.installments or 1
    if m.installment_amount is None:
        return m.amount
    total = m.installment_amount * n
    if total < m.amount:
        raise AccountError(400, f"{n} cuotas de {m.installment_amount} no llegan a lo que costó: revisa la cuota")
    return total


def _parts(m: MoveInput, total: Decimal) -> list[Decimal]:
    """Las cuotas: la del cronograma (o el total en partes iguales); la última cierra el redondeo."""
    n = m.installments or 1
    each = m.installment_amount if m.installment_amount is not None else _round(total / n)
    parts = [each] * (n - 1) + [total - each * (n - 1)]
    if any(p <= 0 for p in parts):     # S/ 0.50 en 11: diez de 0.05 y la última en cero
        raise AccountError(400, "Es muy poco para pagarlo en tantas cuotas")
    return parts


def _installments(conn: psycopg.Connection, m: MoveInput, move_id: int) -> None:
    """Un gasto con tarjeta en cuotas: cada cuota va a la categoría en el corte que la factura.
    Prestar la tarjeta en cuotas: cada parte de la deuda toma el corte de su cuota."""
    acc = _accounts(conn, [m.account_id]).get(m.account_id) if m.account_id is not None else None
    if m.kind not in ("expense", "lend") or m.paid_by_partner_id is not None or acc is None or not acc.card:
        raise AccountError(400, "En cuotas va solo un gasto o un préstamo con tarjeta")
    _parts(m, _installment_total(m))      # que ninguna cuota quede en cero, antes de que lo diga la base
    expense = m.splits[0].category_id if m.kind == "expense" else None
    plan = scalar(conn, "SELECT create_installment_plan(%s, %s, %s, %s, %s)",
                        (move_id, m.installments, m.installment_amount, m.amount, expense))
    if m.kind == "lend":
        conn.execute("SELECT set_plan_maturities(%s)", (plan,))
    conn.execute("SELECT post_installment_billing()")   # de una compra vieja, las cuotas ya facturadas


def _has_plan(conn: psycopg.Connection, move_id: int) -> bool:
    return conn.execute("SELECT 1 FROM account_installment_plan WHERE move_id = %s", (move_id,)).fetchone() is not None


PLAN_NOT_EDITABLE = "Una compra en cuotas no se edita: bórrala y regístrala de nuevo"


CANCEL_NOT_EDITABLE = "Una cancelación de cuotas no se edita: bórrala para deshacerla y vuelve a cancelar"


PREPAY_NOT_EDITABLE = "Un pago dirigido no se edita: bórralo para deshacerlo y vuelve a registrarlo"


def _plan_detail(conn: psycopg.Connection, move_id: int) -> PlanDetail | None:
    head = conn.execute("""
        SELECT p.id, p.card_account_id, trim(c.name), p.n_installments, p.principal,
               card_last_closing(p.card_account_id, user_today()), p.installment_amount, p.price, a.name,
               p.prior_installments, p.expense_account_id IS NOT NULL
          FROM account_installment_plan p JOIN res_currency c ON c.id = p.currency_id
          LEFT JOIN account_account a ON a.id = p.expense_account_id
         WHERE p.move_id = %s""", (move_id,)).fetchone()
    if head is None:
        return None
    plan_id, card, cur, n, principal, last, each, price, category, prior, mine = head
    # De antes de PPM, cada cuota con su número real: la de adentro más las facturadas antes (0048)
    lines = [PlanLine(seq + prior, closing, amount, closing <= last, interest, prepaid=prepaid, saved=saved)
             for seq, closing, amount, interest, prepaid, saved in conn.execute("""
                 SELECT pl.sequence, pl.closing_date, pl.principal, pl.interest, pl.prepaid,
                        coalesce((SELECT sum((j->>'interest')::numeric)
                                    FROM account_installment_prepayment x, jsonb_array_elements(x.lines) j
                                   WHERE x.plan_id = pl.plan_id AND x.applied AND x.interest > 0
                                     AND (j->>'sequence')::int = pl.sequence), 0)::numeric(14,2)
                   FROM account_installment_plan_line pl WHERE pl.plan_id = %s ORDER BY pl.sequence""", (plan_id,))]
    canceled = None
    row = conn.execute("""
        SELECT p.cancel_kind, m.date, m.id, p.canceled_lines, p.cancel_payment_move_id,
               (SELECT -l.amount_currency FROM account_move_line l
                 WHERE l.move_id = m.id AND l.account_id = system_account('installments')),
               (SELECT l.amount_currency FROM account_move_line l
                 WHERE l.move_id = m.id AND l.account_id = p.card_account_id)
          FROM account_installment_plan p JOIN account_move m ON m.id = p.cancel_move_id
         WHERE p.id = %s""", (plan_id,)).fetchone()
    if row is not None:
        kind, on, cancel_id, gone, payment, amount, card_back = row
        charged = (amount - (card_back if kind == "prepaid" and card_back else ZERO)) if kind == "prepaid" else None
        canceled = PlanCancel(kind, on, cancel_id, amount, charged, payment)
        lines = sorted([*lines, *(PlanLine(x["sequence"] + prior, dt.date.fromisoformat(x["closing_date"]),
                                           Decimal(str(x["principal"])), False,
                                           None if x["interest"] is None else Decimal(str(x["interest"])), True)
                                  for x in gone or [])], key=lambda x: x.sequence)
    # Lo que falta: lo que el banco aún va a facturar (sin lo pagado por adelantado)
    remaining = sum((x.principal - x.prepaid for x in lines if not x.billed and not x.canceled), ZERO)
    prepayments = _prepayments(conn, plan_id)
    free = _no_interest(principal, price, lines)
    can = canceled is None and remaining > 0 and (free or mine)
    return PlanDetail(card, cur, n + prior, principal, remaining, lines, each, plan_id, price, category, canceled, prior,
                      prepayments, can, not free)


def _no_interest(principal: Decimal, price: Decimal | None, lines: list[PlanLine]) -> bool:
    """Una compra sin interés: las cuotas suman el precio y ninguna trae interés del banco."""
    return (price is None or price == principal) and not any(x.interest for x in lines)


def _prepayments(conn: psycopg.Connection, plan_id: int) -> list[PlanPrepayment]:
    return rows_as(conn, PlanPrepayment, """
        SELECT x.move_id, m.date, x.amount, x.mode,
               (SELECT a.name FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                 WHERE l.move_id = m.id AND l.credit > 0 ORDER BY l.id LIMIT 1) AS account,
               x.interest, m.state = 'draft' AS pending
          FROM account_installment_prepayment x JOIN account_move m ON m.id = x.move_id
         WHERE x.plan_id = %s ORDER BY m.date DESC, x.id DESC""", (plan_id,))


def _prepaid_plan_of(conn: psycopg.Connection, move_id: int) -> CancelOf | None:
    """Si el movimiento es un pago dirigido, o el interés que no se cobra por él: la compra (su id y su nota)."""
    return row_as(conn, CancelOf, "SELECT m.id AS move_id, m.ref FROM account_installment_prepayment x"
                                  " JOIN account_installment_plan p ON p.id = x.plan_id"
                                  " JOIN account_move m ON m.id = p.move_id"
                                  " WHERE %s IN (x.move_id, x.interest_move_id)", (move_id,))


def _canceled_plan_of(conn: psycopg.Connection, move_id: int) -> CancelOf | None:
    """Si el movimiento es la cancelación de unas cuotas: la compra (su id y su nota)."""
    return row_as(conn, CancelOf, "SELECT m.id AS move_id, m.ref FROM account_installment_plan p"
                                  " JOIN account_move m ON m.id = p.move_id WHERE p.cancel_move_id = %s", (move_id,))
