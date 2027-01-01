"""Guardar: registrar, editar, confirmar o pasar a por confirmar, y borrar un movimiento."""

import datetime as dt
from dataclasses import replace

import psycopg

from app import tags as tags_
from app.accounts import AccountError, _translate
from app.db import one, scalar, user_transaction
from app.moves.build import _build, _state, _write
from app.moves.common import PERSON_ROLES, RECONCILED_ROLES, _limit_message, _partner, owed
from app.moves.deferrals import DEFERRAL_NOT_EDITABLE, _deferral, _deferral_link, _edit_deferral, _saved_deferral
from app.moves.models import MoveInput
from app.moves.plans import (
    CANCEL_NOT_EDITABLE,
    PLAN_NOT_EDITABLE,
    PREPAY_NOT_EDITABLE,
    _canceled_plan_of,
    _has_plan,
    _installments,
    _prepaid_plan_of,
)
from app.moves.read import _kind_of
from app.moves.reconciliation import _pairs, _settle_first, reconcile


def create(user_id: int, m: MoveInput, app_id: int | None = None) -> int:
    """Registra el movimiento. `app_id`: lo anota una app conectada (Claude), que queda como marca."""
    with user_transaction(user_id) as conn:
        try:
            with conn.transaction():
                return _create(conn, m, app_id)
        except psycopg.Error as e:
            raise _translate(e) from None


def _create(conn: psycopg.Connection, m: MoveInput, app_id: int | None = None) -> int:
    on, state = _state(conn, m)
    default_ref, lines = _build(conn, m, on)
    move_id = scalar(conn,
        "INSERT INTO account_move (date, ref, state, oauth_client_id) VALUES (%s, %s, %s, %s) RETURNING id",
        (on, (m.ref or "").strip() or default_ref, state, app_id))
    _write(conn, move_id, lines)
    if m.tag_ids:
        tags_.write_tags(conn, move_id, m.tag_ids)
    if m.installments is not None:
        _installments(conn, m, move_id)
    if m.deferral is not None:
        _deferral(conn, m, move_id, on)
    if m.chosen_debts and m.kind in ("collect", "repay"):
        _settle_first(conn, move_id, m.chosen_debts)
    reconcile(conn, _pairs(conn, move_id))
    return move_id


NOT_EDITABLE = {"opening": "Un saldo inicial no se edita aquí: corrígelo desde su cuenta o, si es con una persona, "
                           "con «Editar» en su detalle",
                "offset": "Una compensación no se edita: bórrala y vuelve a compensar",
                "write_off": "Una deuda dada por perdida no se edita: bórrala si te equivocaste"}


def update(user_id: int, move_id: int, m: MoveInput) -> None:
    """Editar: se cambia la cabecera y se reemplazan los apuntes (nadie audita; un historial
    limpio vale más que el rastro del error). Después se vuelve a conciliar."""
    with user_transaction(user_id) as conn:
        kind = _kind_of(conn, move_id)
        if _has_plan(conn, move_id):
            raise AccountError(400, PLAN_NOT_EDITABLE)
        if _canceled_plan_of(conn, move_id) is not None:
            raise AccountError(400, CANCEL_NOT_EDITABLE)
        if _prepaid_plan_of(conn, move_id) is not None:
            raise AccountError(400, PREPAY_NOT_EDITABLE)
        link = _deferral_link(conn, move_id)
        if link in DEFERRAL_NOT_EDITABLE:
            raise AccountError(400, DEFERRAL_NOT_EDITABLE[link])
        if link == "original" and not m.deferral_set:
            m = replace(m, deferral=_saved_deferral(conn, move_id))
        if kind in NOT_EDITABLE:
            raise AccountError(400, NOT_EDITABLE[kind])
        try:
            with conn.transaction():
                before = _pairs(conn, move_id)
                on, state = _state(conn, m)
                if not m.with_partner_set:
                    m = replace(m, with_partner_id=_with_partner(conn, move_id))
                default_ref, lines = _build(conn, m, on, move_id)
                charged = _card_charge(conn, move_id)
                conn.execute("DELETE FROM account_move_line WHERE move_id = %s", (move_id,))
                conn.execute("UPDATE account_move SET date = %s, ref = %s, state = %s WHERE id = %s",
                             (on, (m.ref or "").strip() or default_ref, state, move_id))
                _write(conn, move_id, lines)
                if link == "original":
                    _edit_deferral(conn, m, move_id, on, state)
                elif m.deferral is not None:
                    _deferral(conn, m, move_id, on)
                if _card_charge(conn, move_id) != charged:      # otra tarjeta u otro monto: su ciclo es el de su fecha
                    conn.execute("UPDATE account_move SET card_date = NULL WHERE id = %s AND card_date IS NOT NULL", (move_id,))
                if m.tag_ids is not None:
                    tags_.write_tags(conn, move_id, m.tag_ids)
                if m.chosen_debts and m.kind in ("collect", "repay"):
                    _settle_first(conn, move_id, m.chosen_debts)
                reconcile(conn, before | _pairs(conn, move_id))
        except psycopg.Error as e:
            raise _translate(e) from None


def _card_charge(conn: psycopg.Connection, move_id: int) -> list[tuple]:
    """Lo que el movimiento le cobra a una tarjeta: cuál, la moneda y cuánto."""
    return conn.execute("""SELECT l.account_id, l.currency_id, l.amount_currency FROM account_move_line l
                             JOIN account_credit_card c ON c.account_id = l.account_id
                            WHERE l.move_id = %s ORDER BY l.account_id, l.amount_currency""", (move_id,)).fetchall()


def _with_partner(conn: psycopg.Connection, move_id: int) -> int | None:
    """Con quién fue (lo informativo de las categorías): si el formulario no lo manda, se queda."""
    return scalar(conn, """
        SELECT (SELECT l.partner_id FROM account_move_line l
                  JOIN account_account a ON a.id = l.account_id AND a.account_type IN ('income', 'expense')
                 WHERE l.move_id = %s AND l.partner_id IS NOT NULL ORDER BY l.id LIMIT 1)""", (move_id,))


def set_with_partner(user_id: int, move_id: int, partner_id: int | None) -> None:
    """Cambiar o quitar con quién fue, desde el detalle. Solo informativo: no crea deudas."""
    with user_transaction(user_id) as conn:
        if conn.execute("SELECT 1 FROM account_move WHERE id = %s", (move_id,)).fetchone() is None:
            raise AccountError(404, "No encontramos ese movimiento")
        if partner_id is not None:
            _partner(conn, partner_id)
        try:
            with conn.transaction():
                n = conn.execute("""
                    UPDATE account_move_line l SET partner_id = %s FROM account_account a
                     WHERE a.id = l.account_id AND a.account_type IN ('income', 'expense')
                       AND l.move_id = %s""", (partner_id, move_id)).rowcount
        except psycopg.Error as e:
            raise _translate(e) from None
    if n == 0:
        raise AccountError(400, "Este movimiento no tiene categoría: «Con quién» va en un gasto o un ingreso")


def set_pending(user_id: int, move_id: int, pending: bool) -> None:
    with user_transaction(user_id) as conn:
        if conn.execute("SELECT 1 FROM account_move WHERE id = %s", (move_id,)).fetchone() is None:
            raise AccountError(404, "No encontramos ese movimiento")
        if pending and _canceled_plan_of(conn, move_id) is not None:
            raise AccountError(400, "Una cancelación de cuotas no pasa a por confirmar: bórrala para deshacerla")
        if pending and _prepaid_plan_of(conn, move_id) is not None:
            raise AccountError(400, "Un pago dirigido no pasa a por confirmar: bórralo para deshacerlo")
        if pending and _deferral_link(conn, move_id) is not None:
            raise AccountError(400, "Lo repartido en el tiempo no pasa a por confirmar: bórralo si te equivocaste")
        try:
            with conn.transaction():
                if not pending and _kind_of(conn, move_id) in ("collect", "repay", "custody_out"):
                    _check_limit_on_post(conn, move_id)
                conn.execute("UPDATE account_move SET state = %s WHERE id = %s",
                             ("draft" if pending else "posted", move_id))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
                reconcile(conn, _pairs(conn, move_id))
                if not pending:
                    conn.execute("SELECT post_deferrals()")   # un pago con fecha futura: ya llegó
        except psycopg.Error as e:
            raise _translate(e) from None


def _check_limit_on_post(conn: psycopg.Connection, move_id: int) -> None:
    """Al confirmar un cobro, un pago o una devolución, tampoco puede pasar de lo que hay."""
    row = one(conn, """
        SELECT a.system_role, l.partner_id, l.currency_id, abs(l.amount_currency), p.name, trim(c.name)
          FROM account_move_line l JOIN account_account a ON a.id = l.account_id
          JOIN res_partner p ON p.id = l.partner_id JOIN res_currency c ON c.id = l.currency_id
         WHERE l.move_id = %s AND a.system_role = ANY(%s)""", (move_id, list(PERSON_ROLES)))
    role, partner, cur_id, amount, name, cur = row
    kind = {"receivable": "collect", "payable": "repay", "custody": "custody_out"}[role]
    have = owed(conn, role, partner, cur_id, move_id)
    if amount > have:
        raise AccountError(400, _limit_message(kind, name, cur, have))


def set_maturity(user_id: int, line_id: int, on: dt.date | None) -> None:
    """La fecha de vencimiento de una deuda (lo que te deben o lo que debes), puesta a mano o quitada.
    En una parte de una compra en cuotas, quitarla vuelve a la fecha de pago de la tarjeta."""
    with user_transaction(user_id) as conn:
        row = conn.execute("""
            SELECT l.partner_id, l.account_id FROM account_move_line l JOIN account_account a ON a.id = l.account_id
             WHERE l.id = %s AND a.system_role = ANY(%s)""", (line_id, list(RECONCILED_ROLES))).fetchone()
        if row is None:
            raise AccountError(404, "No encontramos esa deuda")
        conn.execute("UPDATE account_move_line SET date_maturity = %s WHERE id = %s", (on, line_id))
        partner, account = row
        reconcile(conn, {(partner, account)})


def delete(user_id: int, move_id: int) -> None:
    with user_transaction(user_id) as conn:
        kind = _kind_of(conn, move_id)
        on_card = conn.execute("SELECT 1 FROM account_move_line l JOIN account_credit_card cc ON cc.account_id = l.account_id"
                               " WHERE l.move_id = %s", (move_id,)).fetchone() is not None
        if kind == "opening" and not _pairs(conn, move_id) and not on_card:
            raise AccountError(400, "Un saldo inicial se corrige desde su cuenta")
        link = _deferral_link(conn, move_id)
        if link == "part":
            raise AccountError(400, "Una parte de un reparto no se borra sola: cancela lo que falta "
                                    "o borra el movimiento original")
        pairs = _pairs(conn, move_id)
        try:
            with conn.transaction():
                if link == "original":   # con su cancelación, si la hay: sin el reparto no tiene sentido
                    conn.execute("DELETE FROM account_move WHERE id = (SELECT cancel_move_id FROM account_deferral"
                                 " WHERE move_id = %s)", (move_id,))
                conn.execute("DELETE FROM account_move WHERE id = %s", (move_id,))
                reconcile(conn, pairs)
                if link == "cancel":     # deshacer: vuelven las partes que ya tocaban
                    conn.execute("SELECT post_deferrals()")
        except psycopg.Error as e:
            raise _translate(e) from None
