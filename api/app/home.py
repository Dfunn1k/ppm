"""Lógica del Inicio (I1): lo que realmente tengo hoy, «para mayo» del mes, en qué se va la plata,
los avisos y los últimos movimientos. Todo se calcula; nada se guarda.

Inicio a tu medida (Más › Inicio): qué cuentas de dinero se ven y en qué orden, y con qué cuenta
arranca el +."""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import psycopg

from app import accounts, moves
from app.accounts import AccountError
from app.db import rows_as, scalar, user_transaction

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class TopCategory:
    id: int
    name: str
    icon: str | None
    color: int | None
    amount: Decimal              # lo gastado en el mes, en moneda base
    share: int                   # % del gasto del mes


@dataclass(frozen=True)
class Foreign:
    """La plata que tienes en otra moneda y el tipo con que cuenta hoy («Tus US$ 1,520.00 cuentan a 3.443»)."""
    currency: str
    amount: Decimal
    rate: Decimal                # compra
    rate_date: dt.date
    stale: bool                  # el tipo tiene más de 3 días


@dataclass(frozen=True)
class HomeAccount:
    """Una cuenta de dinero en el Inicio, con su saldo."""
    id: int
    name: str
    icon: str | None
    currency: str
    amount: Decimal              # en su moneda
    base: Decimal                # en moneda base, al tipo de hoy


@dataclass(frozen=True)
class SetupAccount:
    """Una cuenta de dinero en Más › Inicio."""
    id: int
    name: str
    icon: str | None
    subtitle: str | None
    amount: Decimal
    currency: str
    shown: bool


@dataclass(frozen=True)
class Setup:
    accounts: list[SetupAccount]  # efectivo y bancos, en el orden del Inicio
    account_id: int | None        # la cuenta del +; None = elegirla cada vez


@dataclass(frozen=True)
class Home:
    currency: str
    # Hoy, sin importar el mes elegido
    real_total: Decimal
    have_total: Decimal
    custody_total: Decimal
    owe_total: Decimal
    overdue_pending: int         # por confirmar cuya fecha ya llegó
    unclassified: int            # traídos del banco, falta decir en qué fueron
    # Del mes elegido
    month: str
    income_total: Decimal
    expense_total: Decimal
    saved: Decimal               # lo que entró − lo que salió (puede ser negativo)
    saved_percent: int | None    # qué parte de lo que entró; None si no entró nada
    top: list[TopCategory]       # las 6 categorías principales con más gasto (el widget mediano muestra 3)
    recent: list[moves.MoveSummary]
    foreign: list[Foreign]
    accounts: list[HomeAccount]  # las cuentas de dinero que se ven, en su orden


def home(user_id: int, ym: str) -> Home:
    o = accounts.overview(user_id)
    m = moves.month(user_id, ym)
    with user_transaction(user_id) as conn:
        overdue = scalar(conn,
            "SELECT count(*) FROM account_move WHERE state = 'draft' AND date <= user_today()")
        unclassified = scalar(conn, "SELECT count(DISTINCT move_id) FROM account_move_line"
                                    " WHERE account_id = system_account('suspense')")
        # El gasto del mes por categoría principal (la hija suma a su principal)
        rows = conn.execute("""
            SELECT r.id, r.name, r.icon, r.color, sum(l.balance)
              FROM account_move_line l
              JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted'
              JOIN account_account a ON a.id = l.account_id AND a.account_type = 'expense'
              JOIN account_account r ON r.id = coalesce(a.parent_id, a.id)
             WHERE mv.date >= %s::date AND mv.date < (%s::date + interval '1 month')
             GROUP BY r.id, r.name, r.icon, r.color
            HAVING sum(l.balance) > 0
             ORDER BY sum(l.balance) DESC, r.name
             LIMIT 6""", (f"{ym}-01", f"{ym}-01")).fetchall()
        heads = conn.execute(
            "SELECT id, date, ref, state FROM account_move WHERE date <= user_today()"
            " ORDER BY date DESC, id DESC LIMIT 12").fetchall()
        recent = [s for s in moves.summaries(conn, heads) if s.kind != "opening"][:6]   # grande: 6; mediano: 3
        money = _ordered(conn, o.have)

    spent = m.expense_total
    top = [TopCategory(i, n, ic, col, amt, _percent(amt, spent) or 0) for i, n, ic, col, amt in rows]
    saved = m.income_total - m.expense_total
    held: dict[str, Decimal] = defaultdict(Decimal)
    for a in o.have:
        if a.kind in ("cash", "bank"):
            for b in a.balances:
                held[b.currency] += b.amount
    foreign = [Foreign(r.currency, held[r.currency], r.buy, r.date, r.stale) for r in o.rates if held.get(r.currency)]
    shown = [HomeAccount(a.id, a.name, a.icon, a.currency or o.currency, a.balances[0].amount if a.balances else ZERO,
                         a.base_total) for a, hidden in money if not hidden]
    return Home(o.currency, o.real_total, o.have_total, o.custody_total, o.owe_total, overdue, unclassified,
                ym, m.income_total, m.expense_total, saved, _percent(max(saved, ZERO), m.income_total), top, recent,
                foreign, shown)


@dataclass(frozen=True)
class GroupPace:
    """Un grupo de gasto (categoría principal) este mes y el anterior, hasta el mismo día."""
    id: int
    name: str
    icon: str | None
    color: int | None
    amount: Decimal
    previous: Decimal


@dataclass(frozen=True)
class SpendDay:
    date: dt.date
    amount: Decimal              # lo gastado ese día, en moneda base (una devolución lo baja)


@dataclass(frozen=True)
class Spending:
    """Los widgets «Este mes y el pasado» y «Gasto día a día» (boceto Caso33): el gasto del mes contra el
    del mes anterior. En el mes de hoy se compara hasta el mismo día (el 10 contra el 10), porque contra
    el mes entero siempre parecería que gastas menos."""
    month: str
    through: dt.date | None      # el mes de hoy: hasta qué día se compara; None = los meses enteros
    expense: Decimal
    previous: Decimal
    groups: list[GroupPace]      # hasta 6, los que más cambiaron primero
    days: list[SpendDay]         # cada día del mes hasta hoy (o el mes entero si ya pasó)


def _month_start(ym: str) -> dt.date:
    y, m = (int(x) for x in ym.split("-"))
    return dt.date(y, m, 1)


def _next_month(d: dt.date) -> dt.date:
    return dt.date(d.year + d.month // 12, d.month % 12 + 1, 1)


def spending(user_id: int, ym: str) -> Spending:
    start = _month_start(ym)
    end = _next_month(start)
    prev = dt.date(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1)
    with user_transaction(user_id) as conn:
        today = scalar(conn, "SELECT user_today()")
        through = today if start <= today < end else None
        if through:
            cut = min(today.day, (start - prev).days)       # el 31 contra el último día de un mes de 30
            stop, prev_stop = today + dt.timedelta(days=1), prev + dt.timedelta(days=cut)
        else:
            stop, prev_stop = end, start
        base = """
              FROM account_move_line l
              JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted'
              JOIN account_account a ON a.id = l.account_id AND a.account_type = 'expense'"""
        rows = rows_as(conn, GroupPace, f"""
            SELECT r.id, r.name, r.icon, r.color,
                   coalesce(sum(l.balance) FILTER (WHERE mv.date >= %(s)s), 0) AS amount,
                   coalesce(sum(l.balance) FILTER (WHERE mv.date < %(ps)s), 0) AS previous
              {base}
              JOIN account_account r ON r.id = coalesce(a.parent_id, a.id)
             WHERE (mv.date >= %(s)s AND mv.date < %(e)s) OR (mv.date >= %(p)s AND mv.date < %(ps)s)
             GROUP BY r.id, r.name, r.icon, r.color""",
            {"s": start, "e": stop, "p": prev, "ps": prev_stop})
        per_day = dict(conn.execute(f"""
            SELECT mv.date, sum(l.balance) {base}
             WHERE mv.date >= %s AND mv.date < %s GROUP BY mv.date""", (start, stop)).fetchall())
    groups = sorted((g for g in rows if g.amount or g.previous),
                    key=lambda g: (-abs(g.amount - g.previous), g.name))[:6]
    days = [SpendDay(start + dt.timedelta(days=i), per_day.get(start + dt.timedelta(days=i), ZERO))
            for i in range((min(stop, end) - start).days)] if start <= today else []
    return Spending(ym, through, sum((g.amount for g in rows), ZERO), sum((g.previous for g in rows), ZERO), groups, days)


def _ordered(conn: psycopg.Connection, have: list[accounts.AccountRow]) -> list[tuple[accounts.AccountRow, bool]]:
    """Efectivo y bancos en el orden del Inicio (las sin lugar, al final por antigüedad), y si se esconden."""
    cash = [a for a in have if a.kind in ("cash", "bank")]
    flags = {acc: (hidden, sequence) for acc, hidden, sequence in conn.execute(
        "SELECT id, home_hidden, home_sequence FROM account_account WHERE id = ANY(%s)", ([a.id for a in cash],))}
    cash.sort(key=lambda a: (flags[a.id][1] is None, flags[a.id][1] or 0, a.id))
    return [(a, flags[a.id][0]) for a in cash]


def setup(user_id: int) -> Setup:
    o = accounts.overview(user_id)
    with user_transaction(user_id) as conn:
        money = _ordered(conn, o.have)
        account_id = conn.execute("SELECT a.id FROM res_users u JOIN account_account a"
                                  " ON a.id = u.home_account_id AND a.active").fetchone()
    return Setup([SetupAccount(a.id, a.name, a.icon, a.subtitle, a.balances[0].amount if a.balances else ZERO,
                               a.currency or o.currency, not hidden) for a, hidden in money],
                 account_id[0] if account_id else None)


def save_setup(user_id: int, order: list[int], hidden: list[int], account_id: int | None) -> Setup:
    """Guarda todo Más › Inicio de una vez: el orden de las cuentas, cuáles se esconden y la del +."""
    o = accounts.overview(user_id)
    cash = {a.id for a in o.have if a.kind in ("cash", "bank")}
    if set(order) != cash or len(order) != len(cash) or not set(hidden) <= cash:
        raise AccountError(400, "La lista de cuentas cambió: vuelve a abrir Más › Inicio")
    if account_id is not None and account_id not in {a.id for a in o.have if a.kind in ("cash", "bank", "card")}:
        raise AccountError(400, "Elige una cuenta de dinero o una tarjeta")
    with user_transaction(user_id) as conn:
        conn.execute("""
            UPDATE account_account a SET home_sequence = o.n, home_hidden = a.id = ANY(%s)
              FROM unnest(%s::bigint[]) WITH ORDINALITY AS o(id, n)
             WHERE a.id = o.id""", (hidden, order))
        conn.execute("UPDATE res_users SET home_account_id = %s", (account_id,))
    return setup(user_id)


def _percent(part: Decimal, whole: Decimal) -> int | None:
    if whole <= 0:
        return None
    return int((part * 100 / whole).quantize(Decimal(1), rounding=ROUND_HALF_UP))
