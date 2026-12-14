"""Presupuesto con tope y reparto (decisión «Presupuesto: un tope y su reparto», 1-dic-2026).

Un plan: cuánto vas a gastar al mes (el tope) y cuánto va a cada grupo entero o a cada categoría.
Vale desde un mes hasta que otro plan lo reemplace; los meses de antes guardan el suyo. No mira tus
cuentas ni tus ingresos, así que se arma antes de cobrar. Lo que no repartes es lo que piensas
ahorrar; es un plan, no mueve plata.

Lo gastado sale de los apuntes, con la misma regla que Reportes › Gastos: lo confirmado en categorías
de gasto. Pagar la tarjeta, pasar plata a tus ahorros o el capital de un préstamo no tocan categorías,
así que no cuentan. Un reembolso resta.

Cada categoría cuenta en la línea más precisa del plan: la suya si tiene monto, si no la de su grupo;
sin ninguna, va a «Sin plan», que también cuenta para el tope.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import psycopg

from app.accounts import AccountError, _translate
from app.db import row_as, rows_as, scalar, user_transaction

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
AGE_OUTFLOWS = 10          # la edad del dinero promedia los últimos 10 gastos (D9, como YNAB)
AVERAGE_MONTHS = 3         # el promedio que sugiere cuánto poner: los 3 meses completos de antes
AHEAD_MONTHS = 12          # hasta cuántos meses adelante se arma un plan


# --- Fechas ---------------------------------------------------------------------------------------

def parse_month(value: str) -> dt.date:
    """«2026-11» → el 1 de noviembre de 2026."""
    try:
        y, m = value.split("-")
        return dt.date(int(y), int(m), 1)
    except ValueError:
        raise AccountError(400, "El mes va como 2026-11") from None


def add_months(d: dt.date, n: int) -> dt.date:
    k = d.year * 12 + d.month - 1 + n
    return dt.date(k // 12, k % 12 + 1, 1)


def month_end(d: dt.date) -> dt.date:
    return add_months(d, 1) - dt.timedelta(days=1)


# --- Lo que devuelve ------------------------------------------------------------------------------

@dataclass(frozen=True)
class BudgetCategory:
    """Una categoría de un grupo, en un mes."""
    id: int
    name: str
    icon: str | None
    color: int | None
    active: bool
    planned: Decimal | None      # su monto, si el grupo se reparte por categoría
    spent: Decimal               # lo gastado en el mes (un reembolso resta)
    average: Decimal             # lo gastado por mes, en promedio, en los meses de antes


@dataclass(frozen=True)
class BudgetGroup:
    """Un grupo de gasto, en un mes. Con monto propio cuenta todas sus categorías; si no, puede
    repartirse por categoría (el monto va en cada una)."""
    id: int
    name: str
    icon: str | None
    color: int | None
    active: bool
    planned: Decimal | None      # el monto del grupo entero
    spent: Decimal               # todo lo gastado en el grupo
    average: Decimal
    children: list[BudgetCategory]


@dataclass(frozen=True)
class Unplanned:
    """Lo gastado en una categoría sin monto en el plan. Cuenta para el tope."""
    id: int
    name: str
    group: str | None            # el grupo, si es una categoría de un grupo
    icon: str | None
    color: int | None
    spent: Decimal


@dataclass(frozen=True)
class Averages:
    """De qué meses sale el promedio: los completos antes del mes que se arma (o del de hoy, si se arma
    uno que viene), solo los que ya tenías en PPM, hasta 3."""
    first: dt.date | None        # el primer mes que cuenta; None si no hay historia
    last: dt.date | None
    months: int                  # entre cuántos meses se divide (0 a 3)
    total: Decimal               # lo gastado por mes en todo, en promedio


@dataclass(frozen=True)
class AgeOfMoney:
    days: int | None             # None si todavía no hay gastos
    outflows: int                # cuántos gastos promedia (hasta 10)


@dataclass(frozen=True)
class BudgetMonth:
    started: bool                # tienes algún plan
    month: dt.date
    plan_from: dt.date | None    # desde qué mes vale el plan de este mes; None: este mes no tiene plan
    first: dt.date | None        # el primer mes con plan
    amount: Decimal              # el tope
    planned: Decimal             # lo repartido
    to_save: Decimal             # el tope menos lo repartido: lo que piensas ahorrar (negativo: te pasaste)
    spent: Decimal               # todo lo gastado en el mes, con plan o sin él
    left: Decimal                # el tope menos lo gastado
    groups: list[BudgetGroup]
    unplanned: list[Unplanned]
    unclassified: Decimal        # lo que salió a Por clasificar en el mes: todavía no cuenta
    averages: Averages
    age: AgeOfMoney


@dataclass(frozen=True)
class BudgetLine:
    """Un movimiento del mes que cuenta en una línea del presupuesto."""
    move_id: int
    date: dt.date
    ref: str
    amount: Decimal              # lo gastado (un reembolso, negativo)
    category: str
    icon: str | None
    color: int | None


# --- La edad del dinero (D9) ------------------------------------------------------------------

def age_of_money(flows: list[tuple[dt.date, Decimal]], as_of: dt.date) -> AgeOfMoney:
    """Primero en entrar, primero en salir: cada sol que sale de tu plata se toma de lo que llegó
    antes, y la edad de un gasto es el promedio (pesado por monto) de los días que esa plata esperó.
    Se promedian los últimos 10 gastos. Lo que se gasta sin plata (la tarjeta cuando ya no hay) tiene
    edad cero, y lo que llega después primero cubre ese hueco."""
    lots: deque[list] = deque()            # [fecha, monto que queda]
    hole = ZERO                            # lo gastado sin plata que todavía no se cubre
    ages: list[Decimal] = []
    for date, amount in flows:
        if date > as_of or amount == 0:
            continue
        if amount > 0:
            cover = min(hole, amount)
            hole -= cover
            if amount > cover:
                lots.append([date, amount - cover])
            continue
        need, weighted = -amount, ZERO
        total = need
        while need > 0 and lots:
            lot = lots[0]
            take = min(need, lot[1])
            weighted += take * (date - lot[0]).days
            lot[1] -= take
            need -= take
            if lot[1] == 0:
                lots.popleft()
        hole += need                       # lo que no alcanzó: edad cero
        ages.append(weighted / total)
    last = ages[-AGE_OUTFLOWS:]
    if not last:
        return AgeOfMoney(None, 0)
    days = (sum(last, Decimal(0)) / len(last)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return AgeOfMoney(int(days), len(last))


def _age(conn: psycopg.Connection, month: dt.date, today: dt.date) -> AgeOfMoney:
    end = month_end(month)
    flows = [(d, a) for d, a in conn.execute(
        "SELECT date, amount FROM money_flows(%s) ORDER BY date, move_id", (end,))]
    return age_of_money(flows, min(end, today))


# --- El plan --------------------------------------------------------------------------------------

def _today(conn: psycopg.Connection) -> dt.date:
    return scalar(conn, "SELECT user_today()")


@dataclass(frozen=True)
class _Plan:
    id: int
    date_from: dt.date
    amount: Decimal


def _plan(conn: psycopg.Connection, month: dt.date) -> _Plan | None:
    """El plan que vale en un mes: el último que empieza ese mes o antes."""
    return row_as(conn, _Plan, """
        SELECT id, date_from, amount FROM account_budget WHERE date_from <= %s
         ORDER BY date_from DESC LIMIT 1""", (month,))


def _spent(conn: psycopg.Connection, first: dt.date, last: dt.date) -> dict[int, Decimal]:
    """Lo gastado por categoría entre dos días, como Reportes › Gastos."""
    return dict(conn.execute("""
        SELECT l.account_id, sum(l.balance)
          FROM account_move_line l
          JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'
          JOIN account_account a ON a.id = l.account_id AND a.account_type = 'expense'
         WHERE m.date BETWEEN %s AND %s
         GROUP BY l.account_id""", (first, last)).fetchall())


def _averages(conn: psycopg.Connection, month: dt.date, today: dt.date) -> tuple[Averages, dict[int, Decimal]]:
    """El promedio por categoría: los meses completos antes del que se arma (si es uno que viene, antes
    del de hoy), solo desde que usas PPM, hasta 3. Con un mes de historia, el promedio es ese mes."""
    before = min(month, today.replace(day=1))
    since = scalar(conn, "SELECT min(date) FROM account_move WHERE state = 'posted'")
    window = [add_months(before, -k) for k in range(AVERAGE_MONTHS, 0, -1)]
    counted = [k for k in window if since is not None and k >= since.replace(day=1)]
    if not counted:
        return Averages(None, None, 0, ZERO), {}
    n = Decimal(len(counted))
    sums = _spent(conn, counted[0], month_end(counted[-1]))
    per = {a: (v / n).quantize(CENT, rounding=ROUND_HALF_UP) for a, v in sums.items()}
    total = max((sum(sums.values(), Decimal(0)) / n).quantize(CENT, rounding=ROUND_HALF_UP), ZERO)
    return Averages(counted[0], counted[-1], len(counted), total), per


def _view(conn: psycopg.Connection, month: dt.date | None) -> BudgetMonth:
    today = _today(conn)
    month = month or today.replace(day=1)
    plan = _plan(conn, month)
    first = scalar(conn, "SELECT min(date_from) FROM account_budget")
    lines: dict[int, Decimal] = {}
    if plan is not None:
        lines = dict(conn.execute(
            "SELECT account_id, amount FROM account_budget_line WHERE budget_id = %s", (plan.id,)).fetchall())
    spent = _spent(conn, month, month_end(month))
    averages, avg = _averages(conn, month, today)

    accounts = conn.execute("""
        SELECT a.id, a.parent_id, a.name, coalesce(a.icon, p.icon), coalesce(a.color, p.color), a.active
          FROM account_account a LEFT JOIN account_account p ON p.id = a.parent_id
         WHERE a.account_type = 'expense' AND a.system_role IS DISTINCT FROM 'suspense'
         ORDER BY a.id""").fetchall()
    kids: dict[int, list[tuple]] = defaultdict(list)
    for row in accounts:
        _, parent, *_ = row
        if parent is not None:
            kids[parent].append(row)

    def money(d: dict[int, Decimal], a: int) -> Decimal:
        return d.get(a, ZERO)

    groups: list[BudgetGroup] = []
    unplanned: list[Unplanned] = []
    for gid, parent, name, icon, color, active in accounts:
        if parent is not None:
            continue
        children = []
        for cid, _p, cname, cicon, ccolor, cactive in kids.get(gid, []):
            c = BudgetCategory(cid, cname, cicon, ccolor, cactive and active, lines.get(cid),
                               money(spent, cid), max(money(avg, cid), ZERO))
            if c.active or c.planned is not None or c.spent or c.average:
                children.append(c)
            if gid not in lines and cid not in lines and c.spent:
                unplanned.append(Unplanned(cid, cname, name, cicon, ccolor, c.spent))
        own_spent, own_avg = money(spent, gid), money(avg, gid)
        group_spent = own_spent + sum((money(spent, c[0]) for c in kids.get(gid, [])), ZERO)
        group_avg = own_avg + sum((money(avg, c[0]) for c in kids.get(gid, [])), ZERO)
        g = BudgetGroup(gid, name, icon, color, active, lines.get(gid), group_spent, max(group_avg, ZERO), children)
        if g.active or g.planned is not None or g.spent or children:
            groups.append(g)
        # Lo que el grupo tiene a su nombre (de antes de tener categorías) solo lo cubre su propio monto
        if gid not in lines and own_spent:
            unplanned.append(Unplanned(gid, name, None, icon, color, own_spent))

    amount = plan.amount if plan else ZERO
    planned = sum(lines.values(), ZERO)
    total_spent = sum(spent.values(), ZERO)
    unclassified = scalar(conn, """
        SELECT coalesce(sum(l.balance), 0) FROM account_move_line l
          JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'
         WHERE l.account_id = system_account('suspense') AND l.balance > 0
           AND m.date BETWEEN %s AND %s""", (month, month_end(month)))
    unplanned.sort(key=lambda u: (-u.spent, u.name))
    return BudgetMonth(first is not None, month, plan.date_from if plan else None, first, amount, planned,
                       amount - planned if plan else ZERO, total_spent, amount - total_spent if plan else ZERO,
                       groups, unplanned, Decimal(unclassified).quantize(CENT), averages, _age(conn, month, today))


def month_view(user_id: int, month: dt.date | None = None) -> BudgetMonth:
    with user_transaction(user_id) as conn:
        return _view(conn, month)


def save(user_id: int, date_from: dt.date, amount: Decimal, lines: list[tuple[int, Decimal]]) -> BudgetMonth:
    """Guardar el plan desde un mes: vale ese mes y los que siguen, hasta que lo cambies. Reemplaza los
    planes que empezaban después; los meses de antes no cambian. Una línea en cero no se guarda."""
    if amount < 0:
        raise AccountError(400, "El tope no puede ser negativo")
    for v in [amount, *(v for _a, v in lines)]:
        if v != v.quantize(CENT):
            raise AccountError(400, "Los montos van con dos decimales como máximo")
    if any(v < 0 for _a, v in lines):
        raise AccountError(400, "Un monto no puede ser negativo")
    ids = [a for a, _v in lines]
    if len(ids) != len(set(ids)):
        raise AccountError(400, "Cada categoría va una sola vez")
    with user_transaction(user_id) as conn:
        this_month = _today(conn).replace(day=1)
        if date_from < this_month:
            raise AccountError(400, "Los meses que pasaron guardan su plan: elige este mes o uno que viene")
        if date_from > add_months(this_month, AHEAD_MONTHS):
            raise AccountError(400, "Arma tu presupuesto hasta con un año de anticipación")
        found = {a for (a,) in conn.execute("SELECT id FROM account_account WHERE id = ANY(%s)", (ids,))}
        if set(ids) - found:
            raise AccountError(404, "No encontramos esa categoría")
        try:
            with conn.transaction():
                conn.execute("DELETE FROM account_budget WHERE date_from > %s", (date_from,))
                budget_id = scalar(conn, """
                    INSERT INTO account_budget (date_from, amount) VALUES (%s, %s)
                    ON CONFLICT (user_id, date_from) DO UPDATE SET amount = EXCLUDED.amount
                    RETURNING id""", (date_from, amount))
                conn.execute("DELETE FROM account_budget_line WHERE budget_id = %s", (budget_id,))
                for account_id, value in lines:
                    if value > 0:
                        conn.execute("INSERT INTO account_budget_line (budget_id, account_id, amount)"
                                     " VALUES (%s, %s, %s)", (budget_id, account_id, value))
        except psycopg.errors.ForeignKeyViolation:
            raise AccountError(404, "No encontramos esa categoría") from None
        except psycopg.Error as e:
            raise _translate(e) from None
        return _view(conn, date_from)


def reset(user_id: int) -> BudgetMonth:
    """Borrar el presupuesto: todos los planes. Los movimientos y las categorías no cambian."""
    with user_transaction(user_id) as conn:
        conn.execute("DELETE FROM account_budget WHERE user_id = current_user_id()")
        return _view(conn, None)


def line_moves(user_id: int, account_id: int, month: dt.date) -> list[BudgetLine]:
    """Los movimientos del mes que cuentan en una línea, del más nuevo al más viejo. Una categoría
    trae los suyos; un grupo entero, los de todas sus categorías; un grupo repartido, los de las
    categorías con monto. Suman lo mismo que «Gastaste» de esa línea."""
    with user_transaction(user_id) as conn:
        row = conn.execute("SELECT parent_id FROM account_account WHERE id = %s AND account_type = 'expense'",
                           (account_id,)).fetchone()
        if row is None:
            raise AccountError(404, "No encontramos esa categoría")
        (parent,) = row
        plan = _plan(conn, month)
        planned = set() if plan is None else {a for (a,) in conn.execute(
            "SELECT account_id FROM account_budget_line WHERE budget_id = %s", (plan.id,))}
        children = [a for (a,) in conn.execute("SELECT id FROM account_account WHERE parent_id = %s", (account_id,))]
        if parent is not None or not children:
            scope = [account_id]
        elif account_id not in planned and planned & set(children):
            scope = [a for a in children if a in planned]
        else:
            scope = [account_id, *children]
        return rows_as(conn, BudgetLine, """
            SELECT m.id AS move_id, m.date, m.ref, sum(l.balance) AS amount,
                   (array_agg(a.name ORDER BY abs(l.balance) DESC, l.id))[1] AS category,
                   (array_agg(coalesce(a.icon, p.icon) ORDER BY abs(l.balance) DESC, l.id))[1] AS icon,
                   (array_agg(coalesce(a.color, p.color) ORDER BY abs(l.balance) DESC, l.id))[1] AS color
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'
              JOIN account_account a ON a.id = l.account_id
              LEFT JOIN account_account p ON p.id = a.parent_id
             WHERE l.account_id = ANY(%s) AND m.date BETWEEN %s AND %s
             GROUP BY m.id, m.date, m.ref
            HAVING sum(l.balance) <> 0
             ORDER BY m.date DESC, m.id DESC""", (scope, month, month_end(month)))
