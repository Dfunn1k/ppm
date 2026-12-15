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


def _settle_first(conn: psycopg.Connection, move_id: int, debt_line_ids: list[int]) -> None:
    """«Elegir qué deudas paga»: el cobro o el pago cancela primero las deudas que marcó la persona, de la
    más antigua a la más nueva (con el mismo orden que la conciliación automática). Si alcanza para todas,
    lo que sobra lo reparte después `reconcile`, también de la más antigua a la más nueva; si no, la
    última marcada queda a medias."""
    mine = conn.execute("""
        SELECT r.id, r.account_id, r.partner_id, r.currency_id, r.amount_residual
          FROM account_move_line_residual r WHERE r.move_id = %s""", (move_id,)).fetchone()
    if mine is None:
        return   # por confirmar: se concilia al confirmarlo
    line, account, partner, currency, left = mine
    debts = conn.execute("""
        SELECT id, account_id, partner_id, currency_id, amount_residual
          FROM account_move_line_residual WHERE id = ANY(%s)
         ORDER BY coalesce(date_maturity, maturity_closing, date), date, id""",
                         (list(dict.fromkeys(debt_line_ids)),)).fetchall()
    if len(debts) != len(set(debt_line_ids)):
        raise AccountError(400, "Esa deuda no es de esta persona o ya está pagada")
    for debt, d_account, d_partner, d_currency, d_open in debts:
        if ((d_account, d_partner, d_currency) != (account, partner, currency) or debt == line
                or (d_open > 0) == (left > 0) or not d_open):
            raise AccountError(400, "Esa deuda no es de esta persona o ya está pagada")
    for debt, _, _, _, d_open in debts:
        if not left:
            break
        amount = min(abs(d_open), abs(left))
        d, c = (debt, line) if d_open > 0 else (line, debt)
        conn.execute("INSERT INTO account_partial_reconcile (debit_move_line_id, credit_move_line_id, amount)"
                     " VALUES (%s, %s, %s)", (d, c, amount))
        left += amount if left < 0 else -amount
