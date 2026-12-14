"""Los widgets del Inicio que piden una consulta nueva (boceto Caso33, tanda 3, 10-dic):

- Lo que viene y el Calendario del mes: los recurrentes, las cuotas de préstamos, los pagos de tarjeta y
  los cobros y pagos con personas que vienen, juntos por fecha. Cada cosa ya existía por separado.
- Registrar rápido: tus gastos de siempre de los últimos 90 días.
- Lo compartido: los gastos del mes que pagaste con otras personas (o que pagó otra persona) y tu parte.

Todo se calcula; nada se guarda."""

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

import psycopg

from app.accounts import AccountError
from app.db import one, user_transaction

ZERO = Decimal("0.00")
MAX_DAYS = 62                    # Lo que viene: hasta dos meses por consulta (el calendario pide uno)
FREQUENT_DAYS = 90               # Registrar rápido: lo de los últimos 90 días
FREQUENT_MIN = 3                 # …que se repitió al menos 3 veces
FREQUENT_TOP = 8
SAME_AMOUNT = Decimal("0.6")     # el monto va lleno si al menos 6 de cada 10 veces fue el mismo


# --- Lo que viene ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Upcoming:
    date: dt.date
    kind: str                    # 'recurring', 'loan', 'card' o 'partner'
    name: str                    # la recurrente, el préstamo, la tarjeta o la persona
    currency: str
    amount: Decimal              # + entra, − sale
    base: Decimal | None         # en moneda base al tipo de hoy (None si falta el tipo)
    recurring_id: int | None = None
    account_id: int | None = None   # el préstamo o la tarjeta
    partner_id: int | None = None


@dataclass(frozen=True)
class UpcomingList:
    today: dt.date
    currency: str                # moneda base
    items: list[Upcoming]        # de lo más cercano a lo más lejano


def _rates(conn: psycopg.Connection, today: dt.date) -> dict[str, Decimal]:
    """El tipo de venta más reciente de cada moneda (como el de las cuotas de préstamos)."""
    return dict(conn.execute("""
        SELECT DISTINCT ON (r.currency_id) trim(c.name), r.rate_sell
          FROM res_currency_rate r JOIN res_currency c ON c.id = r.currency_id
         WHERE r.name <= %s ORDER BY r.currency_id, r.name DESC""", (today,)).fetchall())


def upcoming(user_id: int, start: dt.date, end: dt.date) -> UpcomingList:
    """Lo que viene entre start y end (desde hoy: lo que ya pasó está en Pendientes o ya se registró)."""
    if end < start or (end - start).days > MAX_DAYS:
        raise AccountError(400, f"Lo que viene se pide de a {MAX_DAYS} días como mucho")
    with user_transaction(user_id) as conn:
        conn.execute("SELECT account_recurring_run()")      # lo automático que ya tocaba ya no viene
        today, base = one(conn, "SELECT user_today(), trim(c.name) FROM res_users u"
                                   " JOIN res_currency c ON c.id = u.currency_id")
        start = max(start, today)
        rates = _rates(conn, today)
        rows: list[tuple] = []
        # Recurrentes y cuotas de préstamos: la primera línea es la de la cuenta de dinero (+ entra, − sale)
        rows += [("loan" if loan else "recurring", *r[:4], rid, loan, None) for *r, rid, loan in conn.execute("""
            SELECT coalesce(e.new_date, d.occurrence_date), r.name, trim(c.name),
                   round(l.amount * coalesce(e.new_total / nullif(t.total, 0), 1), 2), r.id, lo.account_id
              FROM account_recurring r
              JOIN res_currency c ON c.id = r.currency_id
             CROSS JOIN LATERAL account_recurring_dates(r.id, %(end)s) d
              LEFT JOIN account_recurring_exception e
                     ON e.recurring_id = r.id AND e.occurrence_date = d.occurrence_date
             CROSS JOIN LATERAL (SELECT amount FROM account_recurring_line
                                  WHERE recurring_id = r.id ORDER BY id LIMIT 1) l
             CROSS JOIN LATERAL (SELECT sum(amount) AS total FROM account_recurring_line
                                  WHERE recurring_id = r.id AND amount > 0) t
              LEFT JOIN account_loan lo ON lo.recurring_id = r.id
             WHERE r.state = 'active'
               AND d.occurrence_date > coalesce(r.generated_until, '-infinity')
               AND e.action IS DISTINCT FROM 'skip'""", {"end": end}).fetchall()]
        # Lo que pagas de cada tarjeta
        rows += [("card", d, name, cur, -amount, None, acc, None) for acc, name, cur, d, amount in conn.execute("""
            SELECT s.account_id, a.name, trim(c.name), s.date_due, s.to_pay
              FROM credit_card_status() s
              JOIN account_account a ON a.id = s.account_id AND a.active
              JOIN res_currency c ON c.id = s.currency_id
             WHERE s.to_pay > 0 AND s.date_due BETWEEN %s AND %s""", (start, end)).fetchall()]
        # Lo que te pagan y lo que pagas a personas, el día que vence (+ te deben, − debes)
        rows += [("partner", d, name, cur, amount, None, None, pid) for pid, name, cur, d, amount in conn.execute("""
            SELECT r.partner_id, p.name, trim(c.name), r.date_maturity, sum(r.amount_residual)
              FROM account_move_line_residual r
              JOIN account_account a ON a.id = r.account_id AND a.system_role IN ('receivable', 'payable')
              JOIN res_partner p ON p.id = r.partner_id
              JOIN res_currency c ON c.id = r.currency_id
             WHERE r.amount_residual <> 0 AND r.date_maturity BETWEEN %s AND %s
             GROUP BY r.partner_id, p.name, c.name, r.date_maturity, a.system_role""", (start, end)).fetchall()]
    items = []
    for kind, d, name, cur, amount, rid, acc, pid in rows:
        if not start <= d <= end or not amount:
            continue
        rate = Decimal(1) if cur == base else rates.get(cur)
        items.append(Upcoming(d, kind, name, cur, amount, (amount * rate).quantize(Decimal("0.01")) if rate else None,
                              rid, acc, pid))
    items.sort(key=lambda i: (i.date, i.amount > 0, i.name))      # el mismo día, primero lo que sale
    return UpcomingList(today, base, items)


# --- Registrar rápido ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Frequent:
    ref: str                     # como lo escribiste la última vez
    category_id: int
    category: str
    icon: str | None
    color: int | None
    account_id: int              # de dónde sale
    account: str
    currency: str
    amount: Decimal | None       # si casi siempre es el mismo; si no, lo escribes
    count: int                   # cuántas veces en los últimos 90 días
    last: dt.date


def frequent(user_id: int) -> list[Frequent]:
    """Tus gastos de siempre: los de una sola categoría y una cuenta de dinero que repetiste (con la misma
    descripción, categoría y cuenta) al menos 3 veces en los últimos 90 días, de los más repetidos."""
    with user_transaction(user_id) as conn:
        rows = conn.execute("""
            WITH m AS (
              SELECT mv.id, mv.date, mv.ref,
                     max(l.account_id) FILTER (WHERE a.account_type = 'expense') AS cat,
                     max(l.account_id) FILTER (WHERE a.account_type IN ('asset', 'liability')) AS acc,
                     -sum(l.amount_currency) FILTER (WHERE a.account_type IN ('asset', 'liability')) AS amount,
                     max(l.currency_id) FILTER (WHERE a.account_type IN ('asset', 'liability')) AS cur
                FROM account_move mv
                JOIN account_move_line l ON l.move_id = mv.id
                JOIN account_account a ON a.id = l.account_id
               WHERE mv.state = 'posted' AND mv.date > user_today() - %s AND mv.date <= user_today()
               GROUP BY mv.id
              HAVING count(*) = 2
                 AND count(*) FILTER (WHERE a.account_type = 'expense') = 1
                 AND count(*) FILTER (WHERE a.account_type IN ('asset', 'liability') AND a.system_role IS NULL) = 1
            )
            SELECT (array_agg(m.ref ORDER BY m.date DESC, m.id DESC))[1], k.id, k.name,
                   coalesce(k.icon, g.icon), coalesce(k.color, g.color), a.id, a.name, trim(c.name),
                   array_agg(m.amount), count(*), max(m.date)
              FROM m
              JOIN account_account k ON k.id = m.cat AND k.active
              LEFT JOIN account_account g ON g.id = k.parent_id
              JOIN account_account a ON a.id = m.acc AND a.active
              JOIN res_currency c ON c.id = m.cur
             WHERE m.amount > 0
             GROUP BY lower(trim(m.ref)), k.id, k.name, k.icon, g.icon, k.color, g.color, a.id, a.name, c.name
            HAVING count(*) >= %s
             ORDER BY count(*) DESC, max(m.date) DESC, k.name
             LIMIT %s""", (FREQUENT_DAYS, FREQUENT_MIN, FREQUENT_TOP)).fetchall()
    out = []
    for ref, cid, cname, icon, color, aid, aname, cur, amounts, count, last in rows:
        value, times = Counter(amounts).most_common(1)[0]
        out.append(Frequent(ref.strip(), cid, cname, icon, color, aid, aname, cur,
                            value if times >= SAME_AMOUNT * count else None, count, last))
    return out


# --- Lo compartido ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class SharedMove:
    id: int
    date: dt.date
    ref: str
    people: list[str]
    mine: Decimal                # tu parte, en moneda base
    total: Decimal               # tu parte más la de los demás (si lo pagó otra persona, solo la tuya)
    paid_by_other: bool          # lo pagó otra persona: le debes tu parte


@dataclass(frozen=True)
class Shared:
    month: str
    mine: Decimal
    total: Decimal
    owed: Decimal                # de estos, lo que todavía te deben
    owe: Decimal                 # y lo que todavía debes
    moves: list[SharedMove] = field(default_factory=list)   # del más nuevo al más viejo


def shared(user_id: int, ym: str) -> Shared:
    """Los gastos del mes con la parte de otra persona: pagaste tú y te deben su parte, o pagó otra
    persona y le debes la tuya. En moneda base."""
    y, m = (int(x) for x in ym.split("-"))
    start = dt.date(y, m, 1)
    end = dt.date(y + m // 12, m % 12 + 1, 1)
    with user_transaction(user_id) as conn:
        rows = conn.execute("""
            SELECT mv.id, mv.date, mv.ref,
                   array_agg(DISTINCT p.name) FILTER (WHERE a.system_role IN ('receivable', 'payable')),
                   coalesce(sum(l.balance) FILTER (WHERE a.account_type = 'expense'), 0),
                   coalesce(sum(l.balance) FILTER (WHERE a.system_role = 'receivable'), 0),
                   bool_or(a.system_role = 'payable'),
                   coalesce(sum(l.balance * r.amount_residual / nullif(l.amount_currency, 0))
                            FILTER (WHERE a.system_role = 'receivable'), 0),
                   coalesce(sum(l.balance * r.amount_residual / nullif(l.amount_currency, 0))
                            FILTER (WHERE a.system_role = 'payable'), 0)
              FROM account_move mv
              JOIN account_move_line l ON l.move_id = mv.id
              JOIN account_account a ON a.id = l.account_id
              LEFT JOIN res_partner p ON p.id = l.partner_id
              LEFT JOIN account_move_line_residual r ON r.id = l.id
             WHERE mv.state = 'posted' AND mv.date >= %s AND mv.date < %s
             GROUP BY mv.id, mv.date, mv.ref
            HAVING bool_or(a.account_type = 'expense') AND NOT bool_or(a.account_type = 'income')
               AND bool_or(a.system_role IN ('receivable', 'payable'))
               AND coalesce(sum(l.balance) FILTER (WHERE a.system_role = 'receivable'), 0) >= 0
               AND coalesce(sum(l.balance) FILTER (WHERE a.system_role = 'payable'), 0) <= 0
               AND coalesce(sum(l.balance) FILTER (WHERE a.account_type = 'expense'), 0) > 0
             ORDER BY mv.date DESC, mv.id DESC""", (start, end)).fetchall()
    cents = Decimal("0.01")
    moves = [SharedMove(mid, d, ref, sorted(people or []), mine, mine + theirs, bool(other))
             for mid, d, ref, people, mine, theirs, other, _, _ in rows]
    return Shared(ym, sum((x.mine for x in moves), ZERO), sum((x.total for x in moves), ZERO),
                  sum((owed for *_, owed, _ in rows), ZERO).quantize(cents),
                  (-sum((owe for *_, owe in rows), ZERO)).quantize(cents),
                  moves)
