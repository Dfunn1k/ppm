"""Repartir en el tiempo un gasto o un ingreso: el calendario de partes y su detalle."""

import calendar
import datetime as dt
from decimal import Decimal

import psycopg

from app.accounts import AccountError
from app.db import one, row_as, scalar
from app.moves.common import ZERO, _round
from app.moves.models import Category, DeferralCancel, DeferralDetail, DeferralInput, DeferralOf, DeferralPart, MoveInput

DEFERRAL_ROLE = {"expense": "prepaid", "income": "unearned"}


MAX_DEFERRAL_DAYS = 1830   # unos cinco años, como el máximo de cuotas


def _add_months(on: dt.date, k: int) -> dt.date:
    """El mismo día k meses después; si ese mes es más corto, su último día (31 ene → 28 feb)."""
    y, m = divmod(on.month - 1 + k, 12)
    year, month = on.year + y, m + 1
    return dt.date(year, month, min(on.day, calendar.monthrange(year, month)[1]))


def deferral_schedule(total: Decimal, d: DeferralInput, start: dt.date) -> list[tuple[dt.date, int | None, Decimal]]:
    """Las partes (fecha, días que cubre, monto). Por días: una por mes, según los días que cubre,
    con fecha el primer día que cubre; por meses: iguales, el mismo día de cada mes. La última cierra
    el redondeo."""
    out: list[tuple[dt.date, int | None, Decimal]] = []
    if d.method == "days":
        if d.end is None or d.end <= start:
            raise AccountError(400, "Elige hasta cuándo cubre: un día después de que empieza")
        span = (d.end - start).days + 1
        if span > MAX_DEFERRAL_DAYS:
            raise AccountError(400, "Se reparte en cinco años como máximo")
        cur, used = start, ZERO
        while cur <= d.end:
            seg_end = min(dt.date(cur.year, cur.month, calendar.monthrange(cur.year, cur.month)[1]), d.end)
            days = (seg_end - cur).days + 1
            amount = total - used if seg_end == d.end else _round(total * days / span)
            out.append((cur, days, amount))
            used += amount
            cur = seg_end + dt.timedelta(days=1)
        if len(out) < 2:
            raise AccountError(400, "Para repartirlo, que cubra más de un mes")
    elif d.method == "months":
        n = d.months or 0
        if not 2 <= n <= 60:
            raise AccountError(400, "Se reparte en 2 a 60 meses")
        part = _round(total / n)
        out = [(_add_months(start, k), None, part if k < n - 1 else total - part * (n - 1)) for k in range(n)]
    else:
        raise AccountError(400, "Elige si se reparte por días o por meses")
    if any(a <= 0 for _, _, a in out):
        raise AccountError(400, "Es muy poco para repartirlo en tantas partes")
    return out


def _deferral(conn: psycopg.Connection, m: MoveInput, move_id: int, on: dt.date) -> None:
    """Guarda el calendario y pasa lo que ya llegó (si empezó antes de hoy)."""
    d = m.deferral
    if d is None:
        raise RuntimeError("_deferral sin reparto")   # no pasa: solo se llama si hay reparto
    total = scalar(conn, "SELECT abs(balance) FROM account_move_line WHERE move_id = %s"
                         " AND account_id = system_account(%s)", (move_id, DEFERRAL_ROLE[m.kind]))
    category = m.splits[0].category_id
    start = d.start or on
    lock = scalar(conn, "SELECT lock_date FROM res_users WHERE id = current_user_id()")
    if lock is not None and start <= lock:     # lo cerrado no se toca: la parte quedaría colgada
        raise AccountError(400, f"El periodo está cerrado hasta el {lock:%d/%m/%Y}: que cubra desde el "
                                f"{lock + dt.timedelta(days=1):%d/%m/%Y} o después")
    parts = deferral_schedule(total, d, start)
    deferral_id = scalar(conn, """
        INSERT INTO account_deferral (move_id, kind, method, date_start, date_end, n_months, amount, category_account_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                               (move_id, m.kind, d.method, start, d.end if d.method == "days" else None,
                                d.months if d.method == "months" else None, total, category))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO account_deferral_line (deferral_id, sequence, date, days, amount)"
                        " VALUES (%s, %s, %s, %s, %s)",
                        [(deferral_id, i, when, days, amount) for i, (when, days, amount) in enumerate(parts, 1)])
    conn.execute("SELECT post_deferrals()")


DEFERRAL_NOT_EDITABLE = {
    "original": "Un movimiento repartido en el tiempo no se edita: bórralo y regístralo de nuevo",
    "part": "Una parte de un reparto se arma sola: para cambiarla, cancela lo que falta o borra el movimiento original",
    "cancel": "Una cancelación de un reparto no se edita: bórrala para deshacerla y vuelve a cancelar"}


def _deferral_link(conn: psycopg.Connection, move_id: int) -> str | None:
    """Qué es el movimiento en un reparto: 'original' (el pago o el cobro), 'part' (una parte que ya
    contó), 'cancel' (la cancelación de lo que faltaba) o None."""
    return scalar(conn, """
        SELECT CASE WHEN EXISTS (SELECT 1 FROM account_deferral WHERE move_id = %(m)s) THEN 'original'
                    WHEN EXISTS (SELECT 1 FROM account_move WHERE id = %(m)s AND deferral_id IS NOT NULL) THEN 'part'
                    WHEN EXISTS (SELECT 1 FROM account_deferral WHERE cancel_move_id = %(m)s) THEN 'cancel' END""",
                  {"m": move_id})


def _deferral_detail(conn: psycopg.Connection, move_id: int) -> DeferralDetail | None:
    head = conn.execute("""
        SELECT d.id, d.kind, d.method, d.date_start, d.date_end, d.n_months, d.amount,
               a.id, a.name, coalesce(a.icon, p.icon), coalesce(a.color, p.color), d.cancel_move_id
          FROM account_deferral d JOIN account_account a ON a.id = d.category_account_id
          LEFT JOIN account_account p ON p.id = a.parent_id
         WHERE d.move_id = %s""", (move_id,)).fetchone()
    if head is None:
        return None
    did, kind, method, start, end, months, amount, cid, cname, icon, color, cancel_id = head
    parts = [DeferralPart(seq, on, days, amt, mid, state == "posted", mid is None and cancel_id is not None)
             for seq, on, days, amt, mid, state in conn.execute("""
                SELECT l.sequence, l.date, l.days, l.amount, m.id, m.state
                  FROM account_deferral_line l
                  LEFT JOIN account_move m ON m.deferral_id = l.deferral_id AND m.deferral_sequence = l.sequence
                 WHERE l.deferral_id = %s ORDER BY l.sequence""", (did,))]
    canceled = None
    if cancel_id is not None:
        hold = DEFERRAL_ROLE[kind]
        on, refund, account, rest, cur, refund_cur, fx = one(conn, """
            SELECT m.date,
                   coalesce((SELECT abs(l.balance) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                              WHERE l.move_id = m.id AND a.account_type IN ('asset', 'liability')
                                AND a.system_role IS DISTINCT FROM %(r)s), 0),
                   (SELECT a.name FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                     WHERE l.move_id = m.id AND a.account_type IN ('asset', 'liability')
                       AND a.system_role IS DISTINCT FROM %(r)s),
                   coalesce((SELECT abs(l.balance) FROM account_move_line l
                              WHERE l.move_id = m.id AND l.account_id = %(c)s), 0),
                   (SELECT trim(c.name) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                      JOIN res_currency c ON c.id = l.currency_id
                     WHERE l.move_id = m.id AND a.account_type IN ('asset', 'liability')
                       AND a.system_role IS DISTINCT FROM %(r)s),
                   (SELECT abs(l.amount_currency) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                     WHERE l.move_id = m.id AND a.account_type IN ('asset', 'liability')
                       AND a.system_role IS DISTINCT FROM %(r)s),
                   coalesce((SELECT -sum(l.balance) FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                              WHERE l.move_id = m.id AND a.system_role IN ('fx_gain', 'fx_loss')), 0)
              FROM account_move m WHERE m.id = %(m)s""", {"m": cancel_id, "r": hold, "c": cid})
        canceled = DeferralCancel(cancel_id, on, _round(refund), account, _round(rest), cur,
                                  _round(refund_cur) if refund_cur is not None else None, _round(fx))
    remaining = sum((x.amount for x in parts if x.move_id is None and not x.canceled), ZERO)
    return DeferralDetail(kind, method, start, end, months, amount, Category(cid, cname, icon, color),
                          parts, remaining, canceled)


def _deferral_of(conn: psycopg.Connection, move_id: int) -> DeferralOf | None:
    return row_as(conn, DeferralOf, """
        SELECT o.id AS move_id, o.ref, x.deferral_sequence AS sequence,
               (SELECT count(*) FROM account_deferral_line l WHERE l.deferral_id = d.id) AS parts
          FROM account_move x
          JOIN account_deferral d ON d.id = x.deferral_id OR d.cancel_move_id = x.id
          JOIN account_move o ON o.id = d.move_id
         WHERE x.id = %s""", (move_id,))
