"""Conciliar los pagos y las deudas de cada persona, de lo más antiguo a lo más nuevo, como el
cuaderno de fiados: «pagó 60, faltan 40»."""


import psycopg

from app.accounts import AccountError
from app.moves.common import RECONCILED_ROLES


def _pairs(conn: psycopg.Connection, move_id: int) -> set[tuple[int, int]]:
    """Las (persona, cuenta) de Por cobrar y Por pagar que toca un movimiento."""
    return {(partner, account) for partner, account in conn.execute("""
        SELECT l.partner_id, l.account_id FROM account_move_line l
          JOIN account_account a ON a.id = l.account_id
         WHERE l.move_id = %s AND l.partner_id IS NOT NULL AND a.system_role = ANY(%s)""",
                                               (move_id, list(RECONCILED_ROLES)))}


def reconcile(conn: psycopg.Connection, pairs: set[tuple[int, int]]) -> None:
    for partner, account in sorted(pairs):
        conn.execute("SELECT reconcile_partner(%s, %s)", (partner, account))


def _settle_first(conn: psycopg.Connection, move_id: int, debt_line_id: int) -> None:
    """«Elegir otra deuda»: el cobro o el pago cancela primero la deuda que eligió la persona."""
    mine = conn.execute("""
        SELECT r.id, r.account_id, r.partner_id, r.currency_id, r.amount_residual
          FROM account_move_line_residual r WHERE r.move_id = %s""", (move_id,)).fetchone()
    debt = conn.execute("""
        SELECT id, account_id, partner_id, currency_id, amount_residual
          FROM account_move_line_residual WHERE id = %s""", (debt_line_id,)).fetchone()
    if mine is None:
        return   # por confirmar: se concilia al confirmarlo
    if debt is None or debt[1:4] != mine[1:4] or debt[0] == mine[0] or (debt[4] > 0) == (mine[4] > 0) or not debt[4]:
        raise AccountError(400, "Esa deuda no es de esta persona o ya está pagada")
    amount = min(abs(debt[4]), abs(mine[4]))
    d, c = (debt[0], mine[0]) if debt[4] > 0 else (mine[0], debt[0])
    conn.execute("INSERT INTO account_partial_reconcile (debit_move_line_id, credit_move_line_id, amount)"
                 " VALUES (%s, %s, %s)", (d, c, amount))
