"""Lógica de tarjetas (C3, C5): el alta con lo que toca pagar, el detalle con su ciclo, lo por
facturar, la línea disponible, las cuotas que faltan y los movimientos agrupados por ciclo como en
el estado de cuenta; la fecha de pago de cada ciclo y las cuotas de antes de PPM.

Una tarjeta es una cuenta que se llena al revés: cada compra sube lo que le debes al banco. Los
montos de una tarjeta van en positivo cuando suben la deuda (una compra) y en negativo cuando la
bajan (un pago o una devolución)."""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal

import psycopg

from app import card_statements, move_marks
from app.accounts import (
    _ACCOUNTS_SQL,
    ZERO,
    AccountError,
    AccountRow,
    AccountSqlRow,
    _balances,
    _bank,
    _currency_id,
    _row,
    _today_rates,
    _translate,
    card_briefs,
    is_money,
    money_icon,
)
from app.db import one_as, rows_as, rows_with, scalar, user_transaction

PAST_CYCLES = 6   # cuántos ciclos ya cerrados se muestran, además del que toca pagar


@dataclass(frozen=True)
class CardStatus:
    currency: str
    total_debt: Decimal          # todo lo que debes, con las cuotas que faltan facturar
    unbilled: Decimal            # compras después del último corte + cuotas de cortes futuros
    to_pay: Decimal              # lo facturado; negativo = saldo a favor
    next_bill: Decimal = ZERO    # lo que se factura en el próximo corte: compras y sus cuotas


@dataclass(frozen=True)
class Plan:
    id: int
    move_id: int
    name: str                    # la nota de la compra: 'Televisor'
    currency: str
    n_installments: int
    billed: int                  # cuántas cuotas ya se facturaron (corte hasta el último)
    principal: Decimal           # todas las cuotas
    remaining: Decimal           # las cuotas por venir
    next_installment: Decimal | None   # la próxima cuota
    next_closing: dt.date | None       # en qué corte llega
    opening: bool                # cuotas de antes de PPM (no fue un gasto en PPM)


@dataclass(frozen=True)
class CycleItem:
    move_id: int
    date: dt.date
    ref: str
    posted: bool
    kind: str                    # 'charge' (compra o cargo), 'payment', 'refund', 'installment' u 'opening'
    currency: str
    amount: Decimal              # + sube la deuda, − la baja
    counterpart: str | None      # la categoría o cuenta del otro lado
    counterpart_icon: str | None
    counterpart_color: int | None
    sequence: int | None = None  # cuota: cuál…
    n_installments: int | None = None   # …de cuántas
    interest: Decimal | None = None     # cuota: su interés, dentro de amount (del estado de cuenta; None = sin dato)
    bank: bool = False                  # cargo del banco (desgravamen, comisiones): va al total facturado
    tags: list = field(default_factory=list)   # list[tags.TagRef]
    attachments: int = 0


@dataclass(frozen=True)
class CardStatusAmount:
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class Cycle:
    closing_date: dt.date
    state: str                   # 'current' (cierra después), 'billed' (el que toca pagar) o 'past'
    date_due: dt.date | None
    charges: list[CardStatusAmount] = field(default_factory=list)   # compras y cuotas, por moneda
    items: list[CycleItem] = field(default_factory=list)
    statement: bool = False      # tiene su estado de cuenta importado


@dataclass(frozen=True)
class CardDetail:
    account: AccountRow
    bank_id: int | None
    bank_name: str | None
    brand: str | None
    last4: str | None
    closing_day: int
    credit_limit: Decimal
    limit_currency: str
    last_closing: dt.date
    next_closing: dt.date
    date_due: dt.date | None
    status: list[CardStatus]
    used: Decimal                # lo que ocupa de la línea, en su moneda (dólares al tipo de venta)
    available: Decimal
    plans: list[Plan]
    cycles: list[Cycle]
    charges: list["BankCharge"] = field(default_factory=list)
    rates: list["CardRate"] = field(default_factory=list)   # el ciclo abierto: a cuánto cuentan otras monedas
    line_matched: bool = False   # la línea es la foto del último estado de cuenta, sin nada después
    line_from: dt.date | None = None   # el corte del estado de cuenta de donde parte la línea
    openings: list["CardOpening"] = field(default_factory=list)   # lo que tocaba pagar al empezar, por moneda


@dataclass(frozen=True)
class CardOpening:
    """Lo que tocaba pagar al empezar a usar PPM, en una moneda (sin las cuotas de antes de PPM)."""
    currency: str
    amount: Decimal
    date: dt.date
    rate: Decimal | None         # si no es la base: a cuánto se registró
    move_id: int


@dataclass(frozen=True)
class CardRate:
    currency: str
    rate: Decimal                # tipo de venta, en la moneda de la línea por unidad
    rate_date: dt.date
    edited: bool                 # escrito a mano (si no, el del día)


@dataclass(frozen=True)
class BankCharge:
    """Un cargo del banco que se repite (desgravamen, membresía): por confirmar cada vez."""
    id: int                      # la recurrente
    name: str
    amount: Decimal              # el que se sugiere: el último confirmado
    next_date: dt.date | None    # el próximo; None = terminado
    state: str                   # 'active', 'paused' o 'done'
    drafts: int                  # cuántos esperan que los confirmes
    yearly: bool


def _cents(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"))


def _card(conn: psycopg.Connection, card_id: int) -> tuple:
    row = conn.execute(
        "SELECT cc.bank_id, bk.name, cc.brand, cc.last4, cc.closing_day, cc.credit_limit, trim(c.name)"
        "  FROM account_credit_card cc JOIN account_account a ON a.id = cc.account_id"
        "  LEFT JOIN res_bank bk ON bk.id = cc.bank_id JOIN res_currency c ON c.id = cc.limit_currency_id"
        " WHERE cc.account_id = %s AND a.active", (card_id,)).fetchone()
    if row is None:
        raise AccountError(404, "No encontramos esa tarjeta")
    return row


def _plans(conn: psycopg.Connection, card_id: int, last: dt.date) -> list[Plan]:
    """Las compras en cuotas que todavía tienen cuotas por facturar."""
    return rows_with(conn, lambda remaining, **plan: Plan(remaining=_cents(remaining), **plan), """
        SELECT p.id, p.move_id, m.ref AS name, trim(c.name) AS currency,
               p.n_installments + p.prior_installments AS n_installments,
               count(*) FILTER (WHERE pl.closing_date <= %(last)s) + p.prior_installments AS billed,
               p.principal,
               -- Sin lo pagado por adelantado (pago dirigido): lo que el banco aún va a facturar
               coalesce(sum(pl.principal - pl.prepaid) FILTER (WHERE pl.closing_date > %(last)s), 0) AS remaining,
               (array_agg(pl.principal - pl.prepaid ORDER BY pl.sequence)
                  FILTER (WHERE pl.closing_date > %(last)s AND pl.principal > pl.prepaid))[1] AS next_installment,
               min(pl.closing_date) FILTER (WHERE pl.closing_date > %(last)s) AS next_closing,
               EXISTS (SELECT 1 FROM account_move_line x WHERE x.move_id = p.move_id
                                                         AND x.account_id = system_account('opening')) AS opening
          FROM account_installment_plan p
          JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
          JOIN res_currency c ON c.id = p.currency_id
          JOIN account_installment_plan_line pl ON pl.plan_id = p.id
         WHERE p.card_account_id = %(card)s
         GROUP BY p.id, m.ref, c.name, m.date
        HAVING max(pl.closing_date) > %(last)s
           AND sum(pl.principal - pl.prepaid) FILTER (WHERE pl.closing_date > %(last)s) > 0
         ORDER BY m.date, p.id""", {"card": card_id, "last": last})


def _cycles(conn: psycopg.Connection, card_id: int, last: dt.date, nxt: dt.date,
            due: dict[dt.date, dt.date]) -> list[Cycle]:
    """Los movimientos de la tarjeta agrupados por el corte en que se facturan, como en el estado de
    cuenta: cada compra en su ciclo y, de una compra en cuotas, cada cuota en el suyo."""
    oldest = scalar(conn, "SELECT (%s::date - make_interval(months => %s))::date", (last, PAST_CYCLES))
    items: dict[dt.date, list[CycleItem]] = defaultdict(list)
    def by_closing(closing: dt.date, **item) -> tuple[dt.date, CycleItem]:
        return closing, CycleItem(**item)

    for closing, item in rows_with(conn, by_closing, f"""
        SELECT card_closing_for(%(card)s, coalesce(m.card_date, m.date)) AS closing, m.id AS move_id, m.date, m.ref,
               m.state = 'posted' AS posted,
               CASE WHEN o.role = 'opening' THEN 'opening'
                    WHEN l.credit > 0 THEN 'charge'
                    WHEN o.type IN ('income', 'expense') THEN 'refund'
                    ELSE 'payment' END AS kind,
               trim(c.name) AS currency, -l.amount_currency AS amount, o.name AS counterpart,
               o.icon AS counterpart_icon, o.color AS counterpart_color,
               o.bank OR EXISTS (SELECT 1 FROM account_recurring r WHERE r.id = m.recurring_id AND r.bank_charge) AS bank
          FROM account_move_line l
          JOIN account_move m ON m.id = l.move_id
          JOIN res_currency c ON c.id = l.currency_id
          CROSS JOIN LATERAL (
            SELECT CASE WHEN count(*) = 1 THEN min(a.name) END AS name,
                   CASE WHEN count(*) = 1 THEN min(CASE WHEN {is_money("a")} THEN {money_icon("a")}
                                                        ELSE coalesce(a.icon, pa.icon) END) END AS icon,
                   CASE WHEN count(*) = 1 THEN min(coalesce(a.color, pa.color)) END AS color,
                   min(a.system_role) AS role, min(a.account_type) AS type,
                   coalesce(bool_or(pa.name = 'Gastos financieros'), false) AS bank
              FROM account_move_line x
              JOIN account_account a ON a.id = x.account_id
              LEFT JOIN account_account pa ON pa.id = a.parent_id
             WHERE x.move_id = l.move_id AND x.id <> l.id
               -- la parte de otra persona (gasto dividido) no es otra categoría: se nombra la tuya
               AND NOT (a.system_role IS NOT DISTINCT FROM 'receivable' AND EXISTS (
                        SELECT 1 FROM account_move_line y JOIN account_account b ON b.id = y.account_id
                         WHERE y.move_id = l.move_id AND b.account_type IN ('income', 'expense')))) o
         WHERE l.account_id = %(card)s
           AND NOT EXISTS (SELECT 1 FROM account_installment_plan p WHERE p.move_id = m.id)
           AND m.installment_plan_id IS NULL          -- el interés de una cuota va con su cuota
           -- El interés que no se cobra por un pago dirigido no es un pago: ya se ve en cada cuota
           AND NOT EXISTS (SELECT 1 FROM account_installment_prepayment x WHERE x.interest_move_id = m.id)
           AND m.date > %(oldest)s
         ORDER BY m.date DESC, m.id DESC""", {"card": card_id, "oldest": oldest}):
        items[closing].append(item)
    for closing, item in rows_with(conn, by_closing, """
        -- La fecha de cada cuota: la 1, la de la compra; las demás, el día después del corte anterior
        -- (el primer día del ciclo que la cobra), para no ver en el ciclo de hoy una compra de hace meses
        SELECT pl.closing_date AS closing, m.id AS move_id,
               CASE WHEN pl.sequence = 1 THEN m.date
                    ELSE greatest(m.date, coalesce((SELECT prev.closing_date + 1 FROM account_installment_plan_line prev
                                                     WHERE prev.plan_id = pl.plan_id AND prev.sequence = pl.sequence - 1),
                                                    m.date)) END AS date,
               m.ref, true AS posted,
               CASE WHEN o.role = 'opening' THEN 'opening' ELSE 'installment' END AS kind,
               trim(c.name) AS currency, pl.principal - pl.prepaid AS amount, o.name AS counterpart, o.icon AS counterpart_icon,
               o.color AS counterpart_color, pl.sequence + p.prior_installments AS sequence,
               p.n_installments + p.prior_installments AS n_installments, pl.interest
          FROM account_installment_plan_line pl
          JOIN account_installment_plan p ON p.id = pl.plan_id
          JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
          JOIN res_currency c ON c.id = p.currency_id
          CROSS JOIN LATERAL (                         -- tuya: la categoría de la compra
            SELECT CASE WHEN count(*) = 1 THEN min(a.name) END AS name,
                   CASE WHEN count(*) = 1 THEN min(coalesce(a.icon, pa.icon)) END AS icon,
                   CASE WHEN count(*) = 1 THEN min(coalesce(a.color, pa.color)) END AS color,
                   min(a.system_role) AS role
              FROM account_account a
              LEFT JOIN account_account pa ON pa.id = a.parent_id
             WHERE a.id = p.expense_account_id
                OR (p.expense_account_id IS NULL
                    AND a.id IN (SELECT x.account_id FROM account_move_line x
                                  WHERE x.move_id = m.id AND x.account_id <> p.card_account_id))) o
         WHERE p.card_account_id = %(card)s AND pl.closing_date > %(oldest)s AND pl.closing_date <= %(next)s
           AND pl.principal > pl.prepaid               -- una cuota pagada por adelantado ya no la cobra el banco
         ORDER BY pl.closing_date DESC, m.date DESC""", {"card": card_id, "oldest": oldest, "next": nxt}):
        items[closing].append(item)

    ids = list({i.move_id for rows in items.values() for i in rows})
    tags, files = move_marks.tags(conn, ids), move_marks.attachments(conn, ids)
    for closing in items:
        items[closing] = [replace(i, tags=tags.get(i.move_id, []), attachments=files.get(i.move_id, 0)) for i in items[closing]]
    imported = {closing for (closing,) in conn.execute(
        "SELECT closing_date FROM account_credit_card_statement WHERE card_account_id = %s", (card_id,))}
    cycles = []
    for closing in sorted(set(items) | {d for d in imported if d > oldest}, reverse=True):
        rows = sorted(items[closing], key=lambda i: (i.date, i.move_id), reverse=True)
        charges: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for i in rows:
            if i.amount > 0 and i.posted:
                charges[i.currency] += i.amount
        state = "current" if closing > last else "billed" if closing == last else "past"
        cycles.append(Cycle(closing, state, due.get(closing),
                            [CardStatusAmount(c, a) for c, a in sorted(charges.items())], rows, closing in imported))
    return cycles


def detail(user_id: int, card_id: int) -> CardDetail:
    with user_transaction(user_id) as conn:
        bank_id, bank_name, brand, last4, closing_day, limit, limit_cur = _card(conn, card_id)
        r = one_as(conn, AccountSqlRow, _ACCOUNTS_SQL + " WHERE a.id = %s", (card_id,))   # _card ya vio que existe
        rates = _today_rates(conn)
        balances = _balances(conn, [card_id], rates).get(card_id, [])
        account = _row(r, balances)
        brief = card_briefs(conn).get(card_id)
        rows = conn.execute(
            "SELECT trim(c.name), s.total_debt, s.unbilled, s.to_pay, s.last_closing, s.next_closing, s.date_due"
            "  FROM credit_card_status() s JOIN res_currency c ON c.id = s.currency_id"
            " WHERE s.account_id = %s ORDER BY c.id <> (SELECT currency_id FROM res_users), c.name",
            (card_id,)).fetchall()
        last, nxt, date_due = rows[0][4], rows[0][5], rows[0][6]
        later = dict(conn.execute("""
            SELECT trim(c.name), sum(pl.principal - pl.prepaid)    -- cuotas de después del próximo corte
              FROM account_installment_plan_line pl
              JOIN account_installment_plan p ON p.id = pl.plan_id
              JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
              JOIN res_currency c ON c.id = p.currency_id
             WHERE p.card_account_id = %s AND pl.closing_date > %s GROUP BY c.name""", (card_id, nxt)).fetchall())
        status = [CardStatus(cur, _cents(debt), _cents(unbilled), _cents(to_pay), _cents(unbilled - later.get(cur, ZERO)))
                  for cur, debt, unbilled, to_pay, *_ in rows]
        # La línea: la foto del último estado de cuenta y lo de después; lo que no es su moneda, al
        # tipo de venta del ciclo abierto (el del día o el escrito a mano)
        book = {m.currency: m.book for m in balances}
        open_rates = card_statements.open_rates(conn, card_id, last, rates)
        ln = card_statements.line(conn, card_id, limit_cur, last, {s.currency: s.total_debt for s in status},
                                  open_rates, book)
        due = dict(conn.execute("SELECT closing_date, date_due FROM account_credit_card_cycle"
                                " WHERE card_account_id = %s", (card_id,)).fetchall())
        plans = _plans(conn, card_id, last)
        cycles = _cycles(conn, card_id, last, nxt, due)
        charges = _charges(conn, card_id)
        openings = rows_as(conn, CardOpening, _OPENINGS_SQL, (card_id,))
    return CardDetail(replace(account, card=brief), bank_id, bank_name, brand, last4, closing_day, limit, limit_cur,
                      last, nxt, date_due, status, ln.used, limit - ln.used, plans, cycles, charges,
                      list(open_rates.values()), ln.matched, ln.statement, openings)


# Lo que tocaba pagar al empezar: el saldo inicial de la tarjeta en cada moneda (no las cuotas de antes de PPM)
_OPENINGS_SQL = """
    SELECT trim(c.name) AS currency, abs(l.amount_currency) AS amount, m.date,
           CASE WHEN l.currency_id <> u.currency_id AND l.amount_currency <> 0
                THEN round(abs(l.balance / l.amount_currency), 6) END AS rate, m.id AS move_id
      FROM account_move m
      JOIN account_move_line l ON l.move_id = m.id AND l.account_id = %s
      JOIN res_currency c ON c.id = l.currency_id
      JOIN res_users u ON u.id = m.user_id
     WHERE EXISTS (SELECT 1 FROM account_move_line x WHERE x.move_id = m.id AND x.account_id = system_account('opening'))
       AND NOT EXISTS (SELECT 1 FROM account_installment_plan p WHERE p.move_id = m.id)
     ORDER BY l.currency_id <> u.currency_id, c.name"""


def _charges(conn: psycopg.Connection, card_id: int) -> list[BankCharge]:
    return rows_as(conn, BankCharge, """
        SELECT r.id, r.name,
               (SELECT abs(t.amount) FROM account_recurring_line t WHERE t.recurring_id = r.id AND t.account_id = %(card)s
                 LIMIT 1) AS amount,
               CASE WHEN r.state <> 'done' THEN
                 (SELECT min(d.occurrence_date) FROM account_recurring_dates(r.id, user_today() + 800) d
                   WHERE d.occurrence_date > coalesce(r.generated_until, '-infinity')) END AS next_date,
               r.state,
               (SELECT count(*) FROM account_move m WHERE m.recurring_id = r.id AND m.state = 'draft')::int AS drafts,
               r.interval_type = 'year' AS yearly
          FROM account_recurring r
         WHERE r.bank_charge
           AND EXISTS (SELECT 1 FROM account_recurring_line t WHERE t.recurring_id = r.id AND t.account_id = %(card)s)
         ORDER BY r.state = 'done', r.id""", {"card": card_id})


# --- Alta y cambios ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OpeningAmount:
    currency: str
    amount: Decimal              # lo que toca pagar en esa moneda
    rate: Decimal | None = None  # si no es la base; None = el de venta del día


def _sell_rate(conn: psycopg.Connection, currency_id: int, rate: Decimal | None, code: str) -> Decimal:
    if rate is not None:
        return rate
    try:
        with conn.transaction():
            return scalar(conn, "SELECT get_rate(%s, user_today(), 'sell')", (currency_id,))
    except psycopg.errors.NoDataFound:
        raise AccountError(400, f"Falta el tipo de cambio de {code}: escríbelo") from None


def _post_openings(conn: psycopg.Connection, card_id: int, openings: list[OpeningAmount],
                   on: dt.date | None = None) -> None:
    base = scalar(conn, "SELECT currency_id FROM res_users")
    seen = set()
    for o in openings:
        if o.amount < 0:
            raise AccountError(400, "Lo que toca pagar no puede ser negativo")
        cid = _currency_id(conn, o.currency)
        if cid in seen:
            raise AccountError(400, "Escribe cada moneda una sola vez")
        seen.add(cid)
        if o.amount == 0:
            continue
        rate = Decimal(1) if cid == base else _sell_rate(conn, cid, o.rate, o.currency.upper())
        # En el corte de antes de `on` (hoy, al crear la tarjeta; al corregirlo, la fecha que ya tenía)
        conn.execute("SELECT post_card_opening(%s, %s, %s, %s, coalesce(%s, user_today()))",
                     (card_id, cid, o.amount, rate, on))


def create(user_id: int, name: str, closing_day: int, credit_limit: Decimal, bank_id: int | None,
           brand: str | None, last4: str | None, openings: list[OpeningAmount], date_due: dt.date | None) -> int:
    """La tarjeta con lo que tocaba pagar en su último estado de cuenta (por moneda) y, si se sabe,
    hasta cuándo. Lo comprado después del corte se registra como gastos; las cuotas que faltan, con
    «Cuotas de antes de PPM»."""
    with user_transaction(user_id) as conn:
        if bank_id is not None:
            _bank(conn, bank_id)
        try:
            with conn.transaction():
                card = scalar(conn, "SELECT create_credit_card(%s, %s, %s, %s, %s, %s)",
                                    (name, closing_day, credit_limit, bank_id, brand, last4))
                _post_openings(conn, card, openings)
                if date_due is not None:
                    conn.execute("SELECT set_card_due_date(%s, card_last_closing(%s, user_today()), %s)",
                                 (card, card, date_due))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")   # el cuadre, aquí y no al final
                return card
        except psycopg.Error as e:
            raise _translate(e) from None


def update(user_id: int, card_id: int, name: str | None, closing_day: int | None, credit_limit: Decimal | None,
           bank_id: int | None, brand: str | None, last4: str | None, clear: set[str]) -> None:
    """Renombrar y editar corte, línea y datos. `clear` dice qué datos opcionales se borran."""
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        if bank_id is not None:
            _bank(conn, bank_id)
        try:
            with conn.transaction():
                if name is not None:
                    conn.execute("UPDATE account_account SET name = %s WHERE id = %s", (name.strip(), card_id))
                conn.execute("""
                    UPDATE account_credit_card
                       SET closing_day  = coalesce(%s, closing_day),
                           credit_limit = coalesce(%s, credit_limit),
                           bank_id = CASE WHEN %s THEN NULL ELSE coalesce(%s, bank_id) END,
                           brand   = CASE WHEN %s THEN NULL ELSE coalesce(%s, brand) END,
                           last4   = CASE WHEN %s THEN NULL ELSE coalesce(%s, last4) END
                     WHERE account_id = %s""",
                             (closing_day, credit_limit, "bank_id" in clear, bank_id, "brand" in clear, brand,
                              "last4" in clear, last4, card_id))
        except psycopg.Error as e:
            raise _translate(e) from None


def set_opening(user_id: int, card_id: int, currency: str, amount: Decimal, rate: Decimal | None) -> None:
    """Corrige lo que tocaba pagar al empezar, en una moneda: reemplaza ese saldo inicial (las
    cuotas de antes de PPM no se tocan)."""
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        try:
            with conn.transaction():
                cid = _currency_id(conn, currency)
                # Se queda en su fecha: corregir el monto no lo mueve al último corte
                was = conn.execute("""
                    SELECT m.date FROM account_move m
                     WHERE EXISTS (SELECT 1 FROM account_move_line l
                                    WHERE l.move_id = m.id AND l.account_id = %s AND l.currency_id = %s)
                       AND EXISTS (SELECT 1 FROM account_move_line l
                                    WHERE l.move_id = m.id AND l.account_id = system_account('opening'))
                       AND NOT EXISTS (SELECT 1 FROM account_installment_plan p WHERE p.move_id = m.id)
                     ORDER BY m.date LIMIT 1""", (card_id, cid)).fetchone()
                conn.execute("""
                    DELETE FROM account_move m
                     WHERE EXISTS (SELECT 1 FROM account_move_line l
                                    WHERE l.move_id = m.id AND l.account_id = %s AND l.currency_id = %s)
                       AND EXISTS (SELECT 1 FROM account_move_line l
                                    WHERE l.move_id = m.id AND l.account_id = system_account('opening'))
                       AND NOT EXISTS (SELECT 1 FROM account_installment_plan p WHERE p.move_id = m.id)""",
                             (card_id, cid))
                _post_openings(conn, card_id, [OpeningAmount(currency, amount, rate)], was[0] if was else None)
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except psycopg.Error as e:
            raise _translate(e) from None


def set_due_date(user_id: int, card_id: int, closing_date: dt.date, date_due: dt.date | None) -> None:
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        try:
            with conn.transaction():
                conn.execute("SELECT set_card_due_date(%s, %s, %s)", (card_id, closing_date, date_due))
        except psycopg.Error as e:
            raise _translate(e) from None


def add_installments(user_id: int, card_id: int, currency: str, each: Decimal, n: int, ref: str,
                     rate: Decimal | None, of: int | None = None) -> int:
    """Cuotas de antes de PPM: las que faltan facturar de una compra vieja, sin la del último estado
    de cuenta. No son gasto de este mes; se facturan desde el próximo corte. `of`: de cuántas cuotas
    era la compra, para que cada una tenga su número real («3 de 3»)."""
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        try:
            with conn.transaction():
                base = scalar(conn, "SELECT currency_id FROM res_users")
                cid = _currency_id(conn, currency)
                r = Decimal(1) if cid == base else _sell_rate(conn, cid, rate, currency.upper())
                move = scalar(conn, "SELECT post_card_installments_opening(%s, %s, %s, %s, %s, %s, user_today(), %s)",
                                    (card_id, cid, each, n, ref.strip(), r, of))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
                return move
        except psycopg.Error as e:
            raise _translate(e) from None
