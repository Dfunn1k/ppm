"""Lógica de movimientos: registrar un gasto, un ingreso o una transferencia (con «Dividir»), lo que
se mueve con otra persona (prestar, cobrar, pagar, guardar y devolver su plata), un reembolso o un
asiento manual; editarlos, confirmarlos o pasarlos a por confirmar, borrarlos, y la lista por mes.

Aquí se arman los apuntes (al Debe y al Haber) a partir de lo que escribe la persona; la base
revisa que cuadren, que cada uno vaya en la moneda de su cuenta y que nada futuro quede confirmado.
Después de guardar, los pagos y las deudas de cada persona se concilian (de lo más antiguo a lo más
nuevo), como el cuaderno de fiados: «pagó 60, faltan 40»."""

import calendar
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import LiteralString

import psycopg

from app import move_marks
from app import tags as tags_
from app.accounts import AccountError, _translate, is_money, money_icon
from app.db import one, one_as, row_as, rows_as, scalar, user_transaction

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
KINDS = ("expense", "income", "transfer")
# Con otra persona: la cuenta de sistema que usa y si la plata entra (True) o sale de tu cuenta
PERSON_KINDS = {
    "lend": ("receivable", False),        # le presté a alguien
    "borrow": ("payable", True),          # me prestaron
    "collect": ("receivable", True),      # me pagaron lo que me debían
    "repay": ("payable", False),          # pagué lo que debía
    "custody_in": ("custody", True),      # me dio para guardar
    "custody_out": ("custody", False),    # le devolví o usé su plata
}
INPUT_KINDS = (*KINDS, *PERSON_KINDS, "refund", "manual")
PERSON_ROLES = ("receivable", "payable", "custody")
RECONCILED_ROLES = ("receivable", "payable")
SYMBOLS = {"PEN": "S/", "USD": "US$", "EUR": "€"}


def _round(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(currency: str, amount: Decimal) -> str:
    """Un monto como lo lee la persona: «S/ 1,234.50»."""
    return f"{SYMBOLS.get(currency, currency)} {amount:,.2f}"


# --- Lo que entra -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Split:
    category_id: int | None      # una categoría…
    amount: Decimal              # en la moneda de la cuenta de dinero
    partner_id: int | None = None   # …o la parte de otra persona (gasto dividido): te la debe


@dataclass(frozen=True)
class ManualLine:
    account_id: int
    debit: Decimal               # «Entra a», en moneda base
    credit: Decimal              # «Sale de», en moneda base
    partner_id: int | None = None


@dataclass(frozen=True)
class DeferralInput:
    """Repartir en el tiempo un gasto pagado por adelantado o un ingreso cobrado por adelantado."""
    method: str                  # 'days': cada mes según los días que cubre · 'months': partes iguales
    start: dt.date | None = None    # desde cuándo cuenta; None = la fecha del movimiento
    end: dt.date | None = None      # por días: el último día que cubre
    months: int | None = None       # por meses: en cuántos


@dataclass(frozen=True)
class MoveInput:
    kind: str                    # uno de INPUT_KINDS
    account_id: int | None       # la cuenta de dinero: de dónde sale o adónde entra
    amount: Decimal              # en la moneda de esa cuenta
    date: dt.date | None = None     # None = hoy, en la zona de la persona
    ref: str | None = None       # la nota; sin nota, una glosa que arma la app
    pending: bool = False        # por confirmar
    rate: Decimal | None = None  # soles por unidad, si la cuenta no es en moneda base; None = el del día
    splits: list[Split] = field(default_factory=list)   # gasto, ingreso o reembolso: categorías (y personas)
    to_account_id: int | None = None                     # transferencia: adónde entra
    to_amount: Decimal | None = None                     # transferencia entre monedas: lo que entró
    partner_id: int | None = None                        # con otra persona: con quién
    debt_line_id: int | None = None                      # cobrar o pagar: qué deuda cancela primero
    paid_by_partner_id: int | None = None                # gasto que pagó (o ingreso que cobró) otra persona
    lines: list[ManualLine] = field(default_factory=list)   # asiento manual
    currency: str | None = None                          # con una tarjeta (multimoneda): en qué moneda; None = la base
    installments: int | None = None                      # gasto o préstamo con tarjeta: en cuántas cuotas
    installment_amount: Decimal | None = None            # cada cuota, del cronograma del banco; None = sin intereses
    later: bool = False                                  # gasto o ingreso: «Lo clasifico después» (a Por clasificar)
    debt_currency: str | None = None                     # cobrar o pagar en otra moneda: la de la deuda…
    debt_amount: Decimal | None = None                   # …y cuánto de ella cancela
    deferral: DeferralInput | None = None                # gasto o ingreso: repartirlo en el tiempo
    tag_ids: list[int] | None = None                     # etiquetas; None al editar = las que tenía
    with_partner_id: int | None = None                   # gasto o ingreso: con quién fue (solo informativo)
    with_partner_set: bool = True                        # False al editar = se queda el que tenía


@dataclass(frozen=True)
class _Acc:
    id: int
    name: str
    type: str
    currency_id: int | None
    currency: str | None
    role: str | None
    active: bool
    has_children: bool
    partner_required: bool
    card: bool                   # una tarjeta: multimoneda, la moneda la pone el movimiento


def _accounts(conn: psycopg.Connection, ids: list[int]) -> dict[int, _Acc]:
    rows = rows_as(conn, _Acc, """
        SELECT a.id, a.name, a.account_type AS type, a.currency_id, trim(c.name) AS currency, a.system_role AS role,
               a.active, EXISTS (SELECT 1 FROM account_account k WHERE k.parent_id = a.id) AS has_children,
               a.partner_required, EXISTS (SELECT 1 FROM account_credit_card cc WHERE cc.account_id = a.id) AS card
          FROM account_account a LEFT JOIN res_currency c ON c.id = a.currency_id
         WHERE a.id = ANY(%s)""", (ids,))
    return {a.id: a for a in rows}


def _money_account(accs: dict[int, _Acc], acc_id: int | None, what: str,
                   card_currency: tuple[int, str] | None = None) -> _Acc:
    """La cuenta de dinero del movimiento. Una tarjeta solo vale si el movimiento la admite
    (`card_currency`): entonces va en esa moneda."""
    a = accs.get(acc_id) if acc_id is not None else None
    if acc_id is None:
        raise AccountError(400, f"Elige la cuenta {what}")
    if a is None or not a.active:
        raise AccountError(404, f"No encontramos la cuenta {what}")
    if a.card:
        if card_currency is None:
            raise AccountError(400, "Con una tarjeta se registran gastos, devoluciones y su pago")
        return replace(a, currency_id=card_currency[0], currency=card_currency[1])
    if a.type not in ("asset", "liability") or a.currency_id is None or a.role in ("opening", "custody"):
        raise AccountError(400, f"Elige una cuenta tuya {what}: efectivo o banco")
    return a


def _use_currency(conn: psycopg.Connection, code: str | None, base_id: int) -> tuple[int, str]:
    """La moneda de un movimiento con tarjeta: una de las que usa la persona; sin elegir, la base."""
    row = conn.execute(
        "SELECT c.id, trim(c.name) FROM res_users_currency uc JOIN res_currency c ON c.id = uc.currency_id"
        " WHERE (%s::text IS NULL AND c.id = %s) OR c.name = upper(%s)", (code, base_id, code)).fetchone()
    if row is None:
        raise AccountError(400, f"No usas {(code or '').upper()}")
    return row


def _money_id(money: _Acc | None) -> int:
    """La cuenta de dinero del movimiento. Solo falta cuando pagó o cobró otra persona, y por esas
    ramas no se llega aquí: si se llega, es un error de PPM, no de quien registra."""
    if money is None:
        raise RuntimeError("Falta la cuenta de dinero")
    return money.id


def _partner(conn: psycopg.Connection, partner_id: int | None, what: str = "con quién") -> str:
    if partner_id is None:
        raise AccountError(400, f"Elige {what}")
    row = conn.execute("SELECT name FROM res_partner WHERE id = %s AND active", (partner_id,)).fetchone()
    if row is None:
        raise AccountError(404, "No encontramos a esa persona")
    (name,) = row
    return name


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


def _day_rate(conn: psycopg.Connection, acc: _Acc, on: dt.date) -> Decimal:
    """El tipo global de ese día (o el último anterior): compra para lo que tienes, venta para lo que debes."""
    try:
        with conn.transaction():
            return scalar(conn, "SELECT get_rate(%s, %s, rate_side(%s))", (acc.currency_id, on, acc.type))
    except psycopg.errors.NoDataFound:
        raise AccountError(400, f"Falta el tipo de cambio de {acc.currency}: escríbelo") from None


def _rate(conn: psycopg.Connection, acc: _Acc, base_id: int, on: dt.date, rate: Decimal | None) -> Decimal:
    """El tipo que escribió la persona o, si no escribió ninguno, el del día."""
    if acc.currency_id == base_id:
        return Decimal(1)
    if rate is None:
        return _day_rate(conn, acc, on)
    if rate <= 0:
        raise AccountError(400, f"El tipo de cambio de {acc.currency} tiene que ser mayor que cero")
    return rate


def _cost(conn: psycopg.Connection, acc: _Acc, amount: Decimal, on: dt.date, move_id: int | None,
          rate: Decimal | None) -> Decimal:
    """Cuánto costó lo que sale de una cuenta en otra moneda: a su costo promedio, con lo confirmado
    hasta ese día (sin contar el movimiento que se está editando). Si se va todo, sale su valor exacto.
    Sin saldo para promediar, al tipo que se escribió o al del día."""
    qty, book = one(conn, """
        SELECT coalesce(sum(l.amount_currency), 0), coalesce(sum(l.balance), 0)
          FROM account_move_line l JOIN account_move mv ON mv.id = l.move_id
         WHERE l.account_id = %s AND mv.state = 'posted' AND mv.date <= %s AND mv.id <> coalesce(%s, 0)""",
        (acc.id, on, move_id))
    if qty == 0 or (qty > 0) != (book > 0):
        return _round(amount * (rate if rate and rate > 0 else _day_rate(conn, acc, on)))
    if amount == abs(qty):
        return abs(book)
    return _round(amount * book / qty)


def owed(conn: psycopg.Connection, role: str, partner_id: int, currency_id: int,
         move_id: int | None = None) -> Decimal:
    """Lo confirmado con esa persona en esa cuenta y moneda, en positivo: lo que te debe (Por cobrar),
    lo que le debes (Por pagar) o lo que guardas suyo. Sin contar el movimiento que se está editando."""
    s = scalar(conn, """
        SELECT coalesce(sum(l.amount_currency), 0)
          FROM account_move_line l JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'
         WHERE l.account_id = system_account(%s) AND l.partner_id = %s AND l.currency_id = %s
           AND m.id <> coalesce(%s, 0)""", (role, partner_id, currency_id, move_id))
    return s if role == "receivable" else -s


Line = tuple[int, Decimal, Decimal, int, Decimal, int | None]   # cuenta, debe, haber, moneda, monto con signo, persona


def _side(acc: int, base: Decimal, cur: int, amount: Decimal, partner: int | None, into: bool) -> Line:
    """Un apunte: si la plata entra a esa cuenta va al Debe; si sale, al Haber."""
    if into:
        return (acc, base, Decimal(0), cur, amount, partner)
    return (acc, Decimal(0), base, cur, -amount, partner)


def _limit_message(kind: str, name: str, currency: str, have: Decimal) -> str:
    n = _first(name)
    if kind == "collect":
        if have <= 0:
            return f"{n} no te debe nada en {currency}"
        return (f"{n} te debe {fmt(currency, have)}. Escribe hasta {fmt(currency, have)}; si te dio de más, "
                "registra el resto como «Me prestaron» o «Me dio para guardar»")
    if kind == "repay":
        if have <= 0:
            return f"No le debes nada a {n} en {currency}"
        return (f"Le debes {fmt(currency, have)} a {n}. Escribe hasta {fmt(currency, have)}; si le diste de más, "
                "registra el resto como «Le presté a alguien»")
    if have <= 0:
        return f"No guardas plata de {n} en {currency}"
    return f"Guardas {fmt(currency, have)} de {n}. Escribe hasta {fmt(currency, have)}"


def _build_person(conn: psycopg.Connection, m: MoveInput, on: dt.date, base_id: int,
                  move_id: int | None) -> tuple[str, list[Line]]:
    role, into = PERSON_KINDS[m.kind]
    name = _partner(conn, m.partner_id, "a quién" if m.kind in ("lend", "repay", "custody_out") else "quién")
    accs = _accounts(conn, [m.account_id] if m.account_id else [])
    # Prestar la tarjeta: la persona compra con tu tarjeta; el banco te cobra a ti y ella te debe a ti
    card = m.kind == "lend" and m.account_id in accs and accs[m.account_id].card
    money = _money_account(accs, m.account_id, "adonde entra" if into else "de donde sale",
                           _use_currency(conn, m.currency, base_id) if card else None)
    # Cobrar o pagar en otra moneda: la deuda es en dólares y la plata entra o sale en soles (o al revés)
    debt_id, debt_code, debt_amount = money.currency_id, money.currency or "", m.amount
    if m.debt_currency is not None or m.debt_amount is not None:
        if m.kind not in ("collect", "repay"):
            raise AccountError(400, "En otra moneda va solo un cobro o un pago de una deuda")
        debt_id, debt_code = _use_currency(conn, m.debt_currency, base_id)
        if debt_id == money.currency_id:
            debt_amount = m.amount
        elif m.debt_amount is None or m.debt_amount <= 0:
            raise AccountError(400, f"Escribe cuánto de la deuda en {debt_code} cancela")
        else:
            debt_amount = m.debt_amount
    cross = debt_id != money.currency_id
    # Un cobro, un pago o una devolución no pueden pasar de lo que hay (no queda un «me deben» negativo)
    if m.kind in ("collect", "repay", "custody_out"):
        have = owed(conn, role, m.partner_id, debt_id, move_id)  # type: ignore[arg-type]
        if debt_amount > have:
            raise AccountError(400, _limit_message(m.kind, name, debt_code, have))
    person = scalar(conn, "SELECT system_account(%s)", (role,))
    n = _first(name)
    if cross:
        lines = _cross_person(conn, m, on, base_id, move_id, money, person, role, debt_id, debt_amount)  # type: ignore[arg-type]
        return (f"{n} me pagó" if m.kind == "collect" else f"Pago a {n}"), lines
    rate = _rate(conn, money, base_id, on, m.rate)
    base = _round(m.amount * rate)
    ref = {"lend": f"Préstamo a {n}", "borrow": f"Préstamo de {n}", "collect": f"{n} me pagó",
           "repay": f"Pago a {n}", "custody_in": f"Plata de {n} para guardar",
           "custody_out": f"Devolución a {n}"}[m.kind]
    if m.installments is not None:
        if not card:
            raise AccountError(400, "En cuotas va solo un gasto o un préstamo con tarjeta")
        return ref, _lend_in_installments(conn, m, money, person, rate, base_id)
    return ref, [_side(money.id, base, money.currency_id, m.amount, None, into),  # type: ignore[arg-type]
                 _side(person, base, money.currency_id, m.amount, m.partner_id, not into)]  # type: ignore[arg-type]


def _debt_book(conn: psycopg.Connection, account: int, partner: int, currency: int, base_id: int,
               amount: Decimal, move_id: int | None) -> Decimal:
    """Cuánto vale en libros (en moneda base) esa parte de lo que se debe con una persona: a su valor
    promedio, como lo que sale de una cuenta en otra moneda. Si se cancela todo, su valor exacto."""
    if currency == base_id:
        return amount
    qty, book = one(conn, """
        SELECT coalesce(sum(l.amount_currency), 0), coalesce(sum(l.balance), 0)
          FROM account_move_line l JOIN account_move mv ON mv.id = l.move_id AND mv.state = 'posted'
         WHERE l.account_id = %s AND l.partner_id = %s AND l.currency_id = %s AND mv.id <> coalesce(%s, 0)""",
        (account, partner, currency, move_id))
    if amount == abs(qty):
        return abs(book)
    return _round(amount * abs(book) / abs(qty))


def _cross_person(conn: psycopg.Connection, m: MoveInput, on: dt.date, base_id: int, move_id: int | None,
                  money: _Acc, person: int, role: str, debt_id: int, debt_amount: Decimal) -> list[Line]:
    """Un cobro o un pago en otra moneda, como una casa de cambio que cancela la deuda: la deuda baja en
    su moneda, a su valor en libros, y la plata entra o sale en la de la cuenta. Si lo que entró (o lo
    que costó lo que salió) no es igual a lo que valía la deuda, la diferencia es la realizada:
    «Ganancia por tipo de cambio» o «Costo del cambio»."""
    book = _debt_book(conn, person, m.partner_id, debt_id, base_id, debt_amount, move_id)  # type: ignore[arg-type]
    if m.kind == "collect":
        got = m.amount if money.currency_id == base_id else book
        lines = [_side(money.id, got, money.currency_id, m.amount, None, True),  # type: ignore[arg-type]
                 _side(person, book, debt_id, debt_amount, m.partner_id, False)]
        diff = got - book
    else:
        paid = m.amount if money.currency_id == base_id else _cost(conn, money, m.amount, on, move_id, m.rate)
        lines = [_side(money.id, paid, money.currency_id, m.amount, None, False),  # type: ignore[arg-type]
                 _side(person, book, debt_id, debt_amount, m.partner_id, True)]
        diff = book - paid
    if diff:
        fx = scalar(conn, "SELECT system_account(%s)", ("fx_gain" if diff > 0 else "fx_loss",))
        lines.append((fx, Decimal(0), diff, base_id, -diff, None) if diff > 0
                     else (fx, -diff, Decimal(0), base_id, -diff, None))
    return lines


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


def _lend_in_installments(conn: psycopg.Connection, m: MoveInput, money: _Acc, person: int, rate: Decimal,
                          base_id: int) -> list[Line]:
    """Le presté la tarjeta en cuotas: la tarjeta sube por todas las cuotas y la persona te las debe
    todas desde la compra, una parte por cuota. No hay reparto de capital e interés: no es tu gasto."""
    total = _installment_total(m)
    parts = _parts(m, total)
    total_base = _round(total * rate)
    bases = [_round(p * rate) for p in parts[:-1]]
    bases.append(total_base - sum(bases, Decimal(0)))
    lines: list[Line] = [_side(money.id, total_base, money.currency_id, total, None, False)]  # type: ignore[arg-type]
    lines += [_side(person, b, money.currency_id, p, m.partner_id, True)  # type: ignore[arg-type]
              for p, b in zip(parts, bases, strict=True)]
    return lines


# --- Repartir en el tiempo --------------------------------------------------------------------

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


def _build_manual(conn: psycopg.Connection, m: MoveInput, base_id: int) -> tuple[str, list[Line]]:
    if len(m.lines) < 2:
        raise AccountError(400, "Un asiento manual necesita al menos dos líneas")
    accs = _accounts(conn, [x.account_id for x in m.lines])
    base = scalar(conn, "SELECT trim(name) FROM res_currency WHERE id = %s", (base_id,))
    lines: list[Line] = []
    for x in m.lines:
        a = accs.get(x.account_id)
        if a is None or not a.active:
            raise AccountError(404, "No encontramos una de las cuentas")
        if a.has_children:
            raise AccountError(400, f"«{a.name}» agrupa otras: elige una de ellas")
        if a.role == "opening":
            raise AccountError(400, "Un saldo inicial se corrige desde su cuenta")
        if a.currency_id is not None and a.currency_id != base_id:
            raise AccountError(400, f"El asiento manual va en {base}: «{a.name}» es en {a.currency}")
        if (x.debit > 0) == (x.credit > 0) or x.debit < 0 or x.credit < 0:
            raise AccountError(400, "Cada línea va en «Entra a» o en «Sale de», con un monto mayor que cero")
        if a.partner_required and x.partner_id is None:
            raise AccountError(400, f"«{a.name}» necesita con quién")
        if x.partner_id is not None:
            _partner(conn, x.partner_id)
        lines.append((a.id, x.debit, x.credit, base_id, x.debit - x.credit, x.partner_id))
    diff = sum((x.debit - x.credit for x in m.lines), Decimal(0))
    if diff:
        where = "Sale de" if diff > 0 else "Entra a"
        raise AccountError(400, f"Falta {fmt(base, abs(diff))} en «{where}» para que cuadre")
    return "Asiento manual", lines


def _build(conn: psycopg.Connection, m: MoveInput, on: dt.date,
           move_id: int | None = None) -> tuple[str, list[Line]]:
    """Los apuntes del movimiento y su glosa por defecto. Lanza AccountError si algo no cuadra."""
    if m.kind not in INPUT_KINDS:
        raise AccountError(400, "Elige qué tipo de movimiento es")
    if m.later and m.kind not in ("expense", "income"):
        raise AccountError(400, "«Lo clasifico después» va solo en un gasto o un ingreso")
    if m.deferral is not None and m.kind not in ("expense", "income"):
        raise AccountError(400, "Repartir en el tiempo va solo en un gasto o un ingreso")
    base_id = scalar(conn, "SELECT currency_id FROM res_users")
    if m.kind == "manual":
        return _build_manual(conn, m, base_id)
    if m.amount <= 0:
        raise AccountError(400, "Escribe un monto mayor que cero")
    if m.kind in PERSON_KINDS:
        return _build_person(conn, m, on, base_id, move_id)

    ids = [x for x in [m.account_id, m.to_account_id, *(s.category_id for s in m.splits)] if x is not None]
    accs = _accounts(conn, ids)

    if m.kind == "transfer":
        src = _money_account(accs, m.account_id, "de donde sale")
        if m.to_account_id is None:
            raise AccountError(400, "Elige adónde entra")
        # Pagar una tarjeta: un bolsillo a la vez, con plata de esa misma moneda
        if m.currency and accs.get(m.to_account_id) and accs[m.to_account_id].card \
                and m.currency.upper() != src.currency:
            name = {"USD": "dólares", "PEN": "soles"}.get(m.currency.upper(), m.currency.upper())
            raise AccountError(400, f"La deuda en {name} se paga desde una cuenta en {name}: "
                                    f"si no tienes, compra {name} primero")
        dst = _money_account(accs, m.to_account_id, "adonde entra", (src.currency_id, src.currency))  # type: ignore[arg-type]
        if src.id == dst.id:
            raise AccountError(400, "Sale y entra de la misma cuenta: elige otra")
        same = src.currency_id == dst.currency_id
        to_amount = m.amount if same else m.to_amount
        if to_amount is None or to_amount <= 0:
            raise AccountError(400, f"Escribe cuánto entró en {dst.currency}")
        # Lo que sale en otra moneda sale a su costo promedio; si entra en la base y no es igual a ese
        # costo, la diferencia es la realizada: «Ganancia por tipo de cambio» o «Costo del cambio».
        cost = m.amount if src.currency_id == base_id else _cost(conn, src, m.amount, on, move_id, m.rate)
        received = to_amount if dst.currency_id == base_id else cost
        lines: list[Line] = [(src.id, Decimal(0), cost, src.currency_id, -m.amount, None),  # type: ignore[list-item]
                             (dst.id, received, Decimal(0), dst.currency_id, to_amount, None)]  # type: ignore[list-item]
        diff = received - cost
        if diff:
            role = "fx_gain" if diff > 0 else "fx_loss"
            fx = scalar(conn, "SELECT system_account(%s)", (role,))
            lines.append((fx, Decimal(0), diff, base_id, -diff, None) if diff > 0
                         else (fx, -diff, Decimal(0), base_id, -diff, None))
        return f"Transferencia a {dst.name}", lines

    # Gasto, ingreso o reembolso. El reembolso es plata que vuelve a tu cuenta desde la categoría
    # de un gasto (como una nota de crédito): la categoría baja y no cuenta como ingreso.
    # Lo pagó (un gasto) o lo cobró (un ingreso) otra persona: de tus cuentas no sale ni entra nada;
    # en un gasto le debes tu parte, en un ingreso te la debe
    paid_by = m.paid_by_partner_id if m.kind in ("expense", "income") else None
    if m.paid_by_partner_id is not None and paid_by is None:
        raise AccountError(400, "Solo un gasto lo puede pagar otra persona, o un ingreso cobrarlo")
    # Si pagó o cobró otra persona no hay cuenta de dinero ni tarjeta: solo quién (payer)
    money: _Acc | None = None
    card, payer = False, ""
    cur_id: int
    if paid_by is not None:
        payer = _partner(conn, paid_by, "quién pagó" if m.kind == "expense" else "quién cobró")
        cur_id = base_id
        rate = Decimal(1)
    else:
        what = "adonde entra" if m.kind in ("income", "refund") else "de donde sale"
        card = accs.get(m.account_id) is not None and accs[m.account_id].card  # type: ignore[index]
        if card and m.kind == "income":
            raise AccountError(400, "Una tarjeta no recibe ingresos: si te devolvieron una compra, es un reembolso")
        money = _money_account(accs, m.account_id, what, _use_currency(conn, m.currency, base_id) if card else None)
        cur_id = money.currency_id  # type: ignore[assignment]
        rate = _rate(conn, money, base_id, on, m.rate)
    if m.later:   # «Lo clasifico después»: a Por clasificar, como lo traído del banco; no es gasto ni ingreso aún
        if (m.kind not in ("expense", "income") or paid_by is not None or m.splits or m.installments is not None
                or m.deferral is not None):
            raise AccountError(400, "«Lo clasifico después» va en un gasto o un ingreso entero: sin dividir, sin cuotas"
                                    " y pagado por ti")
        suspense = scalar(conn, "SELECT system_account('suspense')")
        total_base = _round(m.amount * rate)
        out = m.kind == "expense"
        return "Por clasificar", [_side(_money_id(money), total_base, cur_id, m.amount, None, not out),
                                  _side(suspense, total_base, cur_id, m.amount, None, out)]
    if not m.splits:
        raise AccountError(400, "Elige de qué es el ingreso" if m.kind == "income" else "Elige en qué")
    wanted = "income" if m.kind == "income" else "expense"
    for s in m.splits:
        if s.partner_id is not None:
            if m.kind not in ("expense", "income") or s.category_id is not None:
                raise AccountError(400, "La parte de otra persona va solo en un gasto o un ingreso, sin categoría")
            if paid_by is not None:
                raise AccountError(400, "Si pagó o cobró otra persona, divide solo en categorías")
            _partner(conn, s.partner_id)
        else:
            c = accs.get(s.category_id) if s.category_id is not None else None
            if c is None or not c.active:
                raise AccountError(404, "No encontramos esa categoría")
            if c.type != wanted:
                raise AccountError(400, f"«{c.name}» no es una categoría de {'gasto' if wanted == 'expense' else 'ingreso'}")
            if c.has_children:
                raise AccountError(400, f"«{c.name}» agrupa otras: elige una de ellas")
        if s.amount <= 0:
            raise AccountError(400, "Cada parte necesita un monto mayor que cero")
    own = [s for s in m.splits if s.partner_id is None]
    if m.with_partner_id is not None and m.with_partner_set:   # el que ya tenía puede estar archivado
        _partner(conn, m.with_partner_id)
    if not own:
        raise AccountError(400, "Al dividir, al menos una parte es tuya: elige su categoría")
    if sum((s.amount for s in m.splits), Decimal(0)) != m.amount:
        raise AccountError(400, "Las partes no suman el total")

    total_base = _round(m.amount * rate)
    parts: list[Decimal] = [_round(s.amount * rate) for s in m.splits[:-1]]
    parts.append(total_base - sum(parts, Decimal(0)))   # lo que falta, para que el total sea exacto
    if parts[-1] <= 0:
        raise AccountError(400, "Revisa las partes: con ese tipo de cambio no cuadran")

    out = m.kind == "expense"   # el gasto sale de la cuenta (Haber) y va a la categoría (Debe)
    # Repartido en el tiempo: lo que no se usó (o no se ganó) espera en «Pagos por adelantado» (o en
    # «Cobrado por adelantado»), en moneda base; cada parte pasa a la categoría al llegar su fecha
    if m.deferral is not None:
        if m.kind not in ("expense", "income") or paid_by is not None or m.installments is not None:
            raise AccountError(400, "Repartir en el tiempo va en un gasto o un ingreso pagado por ti, sin cuotas")
        if len(m.splits) != 1 or m.splits[0].partner_id is not None:
            raise AccountError(400, "Al repartir en el tiempo va una sola categoría, sin dividir")
        deferral_schedule(total_base, m.deferral, m.deferral.start or on)   # que se pueda repartir
        hold = scalar(conn, "SELECT system_account(%s)", (DEFERRAL_ROLE[m.kind],))
        return accs[m.splits[0].category_id].name, [  # type: ignore[index]
            _side(_money_id(money), total_base, cur_id, m.amount, None, not out),
            _side(hold, total_base, base_id, total_base, None, out)]
    if m.installment_amount is not None and (
            m.kind != "expense" or paid_by is not None or not card or m.installments is None):
        raise AccountError(400, "El monto de la cuota va solo en un gasto con tarjeta en cuotas")
    # En cuotas: la tarjeta sube por todas las cuotas y quedan «Cuotas por venir»; cada cuota se
    # vuelve gasto de su categoría en el corte que la factura
    if m.installments is not None and m.kind == "expense" and paid_by is None and card:
        if len(m.splits) != 1 or m.splits[0].partner_id is not None:
            raise AccountError(400, "En cuotas va una sola categoría; si es de otra persona, usa «Es de otra persona»")
        total = _installment_total(m)
        base = _round(total * rate)
        deferred = scalar(conn, "SELECT system_account('installments')")
        return accs[m.splits[0].category_id].name, [  # type: ignore[index]
            _side(_money_id(money), base, cur_id, total, None, False),
            _side(deferred, base, cur_id, total, None, True)]
    # La parte de otra persona: en un gasto que pagaste te la debe (Por cobrar); en un ingreso que
    # cobraste se la debes (Por pagar). Si pagó o cobró ella, tu parte queda al revés
    person_role = "receivable" if out else "payable"
    if paid_by is not None:
        payer_acc = scalar(conn, "SELECT system_account(%s)", ("payable" if out else "receivable",))
        lines = [_side(payer_acc, total_base, base_id, m.amount, paid_by, not out)]
    else:
        lines = [_side(_money_id(money), total_base, cur_id, m.amount, None, not out)]
    person_acc = None
    for s, b in zip(m.splits, parts, strict=True):
        if s.partner_id is not None:
            person_acc = person_acc or scalar(conn, "SELECT system_account(%s)", (person_role,))
            lines.append(_side(person_acc, b, cur_id, s.amount, s.partner_id, out))
        else:
            lines.append(_side(s.category_id, b, base_id, b, m.with_partner_id, out))  # type: ignore[arg-type]
    ref = accs[own[0].category_id].name  # type: ignore[index]
    if paid_by is not None:
        ref = f"{ref} ({'pagó' if out else 'cobró'} {_first(payer)})"
    return ref, lines


def _write(conn: psycopg.Connection, move_id: int, lines: list[Line]) -> None:
    for acc, debit, credit, cur, amount, partner in lines:
        conn.execute(
            "INSERT INTO account_move_line (move_id, account_id, partner_id, debit, credit, currency_id,"
            " amount_currency) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (move_id, acc, partner, debit, credit, cur, amount))
    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")   # el cuadre, aquí y no al final


def _state(conn: psycopg.Connection, m: MoveInput) -> tuple[dt.date, str]:
    today = scalar(conn, "SELECT user_today()")
    on = m.date or today
    return on, "draft" if m.pending or on > today else "posted"


# --- Conciliación -----------------------------------------------------------------------------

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


# --- Guardar ----------------------------------------------------------------------------------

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
    if m.debt_line_id is not None and m.kind in ("collect", "repay"):
        _settle_first(conn, move_id, m.debt_line_id)
    reconcile(conn, _pairs(conn, move_id))
    return move_id


def _installments(conn: psycopg.Connection, m: MoveInput, move_id: int) -> None:
    """Un gasto con tarjeta en cuotas: cada cuota va a la categoría en el corte que la factura.
    Prestar la tarjeta en cuotas: cada parte de la deuda toma el corte de su cuota."""
    acc = _accounts(conn, [m.account_id]).get(m.account_id) if m.account_id is not None else None
    if m.kind not in ("expense", "lend") or m.paid_by_partner_id is not None or acc is None or not acc.card:
        raise AccountError(400, "En cuotas va solo un gasto o un préstamo con tarjeta")
    expense = m.splits[0].category_id if m.kind == "expense" else None
    plan = scalar(conn, "SELECT create_installment_plan(%s, %s, %s, %s, %s)",
                        (move_id, m.installments, m.installment_amount, m.amount, expense))
    if m.kind == "lend":
        conn.execute("SELECT set_plan_maturities(%s)", (plan,))
    conn.execute("SELECT post_installment_billing()")   # de una compra vieja, las cuotas ya facturadas


def _has_plan(conn: psycopg.Connection, move_id: int) -> bool:
    return conn.execute("SELECT 1 FROM account_installment_plan WHERE move_id = %s", (move_id,)).fetchone() is not None


PLAN_NOT_EDITABLE = "Una compra en cuotas no se edita: bórrala y regístrala de nuevo"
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
CANCEL_NOT_EDITABLE = "Una cancelación de cuotas no se edita: bórrala para deshacerla y vuelve a cancelar"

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
        link = _deferral_link(conn, move_id)
        if link is not None:
            raise AccountError(400, DEFERRAL_NOT_EDITABLE[link])
        if kind in NOT_EDITABLE:
            raise AccountError(400, NOT_EDITABLE[kind])
        try:
            with conn.transaction():
                before = _pairs(conn, move_id)
                on, state = _state(conn, m)
                if not m.with_partner_set:
                    m = replace(m, with_partner_id=_with_partner(conn, move_id))
                default_ref, lines = _build(conn, m, on, move_id)
                conn.execute("DELETE FROM account_move_line WHERE move_id = %s", (move_id,))
                conn.execute("UPDATE account_move SET date = %s, ref = %s, state = %s WHERE id = %s",
                             (on, (m.ref or "").strip() or default_ref, state, move_id))
                _write(conn, move_id, lines)
                if m.tag_ids is not None:
                    tags_.write_tags(conn, move_id, m.tag_ids)
                if m.debt_line_id is not None and m.kind in ("collect", "repay"):
                    _settle_first(conn, move_id, m.debt_line_id)
                reconcile(conn, before | _pairs(conn, move_id))
        except psycopg.Error as e:
            raise _translate(e) from None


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


# --- Lo que sale ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Category:
    id: int
    name: str
    icon: str | None
    color: int | None            # el suyo o el de su principal


@dataclass(frozen=True)
class MoveSummary:
    id: int
    date: dt.date
    ref: str
    posted: bool
    kind: str                    # 'expense', 'income', 'transfer', 'lend', 'borrow', 'collect', 'repay',
                                 # 'custody_in', 'custody_out', 'refund', 'offset', 'write_off',
                                 # 'unclassified' (en Por clasificar) u 'other'
    currency: str                # la de la cuenta de dinero (la de donde sale, en una transferencia)
    amount: Decimal              # en esa moneda, siempre positivo: el signo lo da el tipo
    base: Decimal                # en moneda base (en un gasto, ingreso o reembolso: lo que va a categorías)
    account: str                 # la cuenta de dinero (o «A → B» en una transferencia)
    categories: list[Category]
    to_currency: str | None = None
    to_amount: Decimal | None = None
    fx: Decimal | None = None    # cambio de moneda: + ganancia, − costo del cambio (en moneda base)
    partner_id: int | None = None   # con quién, si es con otra persona
    partner: str | None = None
    incoming: bool | None = None    # por clasificar: entró (True) o salió (False) de la cuenta
    account_icon: str | None = None  # el de la cuenta de dinero (la de donde sale, en una transferencia)
    tags: list[tags_.TagRef] = field(default_factory=list)
    attachments: int = 0
    part: int | None = None      # una cuota o una parte repartida: cuál es («3» de «3 de 12»; caso 10)
    parts: int | None = None     # y de cuántas
    app: str | None = None       # la app que lo anotó (Claude), si no lo anotaste tú


@dataclass(frozen=True)
class Day:
    date: dt.date
    total: Decimal               # entradas − salidas confirmadas, en moneda base
    moves: list[MoveSummary]


@dataclass(frozen=True)
class Month:
    month: str                   # '2026-10'
    currency: str                # moneda base
    income_total: Decimal
    expense_total: Decimal       # gastos − reembolsos + deudas dadas por perdidas
    pending_count: int
    days: list[Day]
    apps: list[str] = field(default_factory=list)   # las apps que anotaron algo en el mes (el filtro «De Claude»)


@dataclass(frozen=True)
class SplitOut:
    category: Category | None    # una categoría…
    amount: Decimal              # en la moneda de la cuenta de dinero
    partner_id: int | None = None   # …o la parte de otra persona
    partner: str | None = None


@dataclass(frozen=True)
class LineOut:
    account_id: int
    account: str
    debit: Decimal               # «Entra a», en moneda base
    credit: Decimal              # «Sale de»
    currency: str
    amount: Decimal              # en la moneda del apunte, con signo
    partner_id: int | None = None
    partner: str | None = None
    line_id: int | None = None
    date_maturity: dt.date | None = None     # vence: el de a mano o la fecha de pago del ciclo de su corte
    maturity_manual: dt.date | None = None   # el puesto a mano
    maturity_closing: dt.date | None = None  # parte de una compra en cuotas: el corte de su cuota
    residual: Decimal | None = None          # una deuda confirmada: lo que falta pagar de ella, en su moneda


@dataclass(frozen=True)
class Settled:
    """Una deuda que este movimiento cancela (o un pago que la cancela)."""
    line_id: int
    move_id: int
    date: dt.date
    ref: str
    amount: Decimal
    debt_line_id: int | None = None   # el apunte de este movimiento que concilia (en un gasto compartido, de quién)


@dataclass(frozen=True)
class PlanLine:
    sequence: int
    closing_date: dt.date
    principal: Decimal
    billed: bool                 # ya llegó en un estado de cuenta (su corte ya pasó)
    interest: Decimal | None = None  # del «Detalle plan cuotas» del estado de cuenta; None = sin dato
    canceled: bool = False       # salió del calendario al cancelar las cuotas que faltaban


@dataclass(frozen=True)
class CancelOf:
    move_id: int                 # la compra en cuotas
    ref: str


@dataclass(frozen=True)
class PlanCancel:
    """Las cuotas que faltaban se cancelaron: devuelta, o pagada por adelantado."""
    kind: str                    # 'returned' | 'prepaid'
    date: dt.date
    move_id: int                 # su asiento: borrarlo la deshace
    amount: Decimal              # lo que faltaba facturar, en la moneda de la compra
    charged: Decimal | None      # pagada por adelantado: lo que cobró el banco
    payment_move_id: int | None = None   # el pago de la tarjeta que se registró con ella: deshacer lo borra


@dataclass(frozen=True)
class PlanDetail:
    card_id: int
    currency: str
    n_installments: int
    principal: Decimal           # todas las cuotas
    remaining: Decimal           # las cuotas por venir
    lines: list[PlanLine]
    installment_amount: Decimal | None = None   # la cuota del banco, si se escribió
    plan_id: int | None = None
    price: Decimal | None = None                # el precio (lo que ocupa de la línea)
    category: str | None = None                 # tuya: adónde va cada cuota
    canceled: PlanCancel | None = None          # las cuotas que faltaban, canceladas
    prior: int = 0                              # de antes de PPM: cuántas se facturaron antes (ya en n_installments)


@dataclass(frozen=True)
class DeferralPart:
    sequence: int
    date: dt.date                # cuándo cuenta
    days: int | None             # por días: cuántos cubre
    amount: Decimal              # en moneda base
    move_id: int | None = None   # su asiento, si ya contó
    posted: bool = False         # ya contó (en un mes cerrado puede quedar por confirmar)
    canceled: bool = False       # no llegó a contar: se canceló lo que faltaba


@dataclass(frozen=True)
class DeferralCancel:
    move_id: int                 # su asiento: borrarlo la deshace
    date: dt.date
    refund: Decimal              # lo que volvió (o devolviste), en moneda base
    account: str | None          # a qué cuenta entró (o de cuál salió)
    rest: Decimal                # lo que contó ese día como gasto (o ingreso)
    currency: str | None = None  # la moneda de esa cuenta…
    refund_currency: Decimal | None = None   # …y lo que volvió en ella
    fx: Decimal = ZERO           # ganancia (+) o costo (−) del cambio, en moneda base


@dataclass(frozen=True)
class DeferralDetail:
    kind: str                    # 'expense' | 'income'
    method: str                  # 'days' | 'months'
    start: dt.date
    end: dt.date | None          # por días: el último día que cubre
    months: int | None           # por meses: en cuántos
    amount: Decimal              # en moneda base
    category: Category
    parts: list[DeferralPart]
    remaining: Decimal           # lo que todavía espera
    canceled: DeferralCancel | None = None


@dataclass(frozen=True)
class DeferralOf:
    """Una parte de un reparto, o su cancelación: el movimiento original."""
    move_id: int
    ref: str
    sequence: int | None         # la parte; None = la cancelación
    parts: int


@dataclass(frozen=True)
class BankLine:
    """Lo que dice el banco de un movimiento importado: no cambia, aunque cambies la glosa."""
    statement_id: int
    statement: str               # el nombre del archivo
    account_id: int
    payment_ref: str
    operation_number: str | None


@dataclass(frozen=True)
class MoveDetail:
    summary: MoveSummary
    account_id: int | None
    to_account_id: int | None
    rate: Decimal | None         # el de la cuenta de dinero, si no es la base
    splits: list[SplitOut]
    cost: Decimal | None = None       # cambio de moneda con diferencia: lo que costó lo que salió…
    cost_rate: Decimal | None = None  # …y a qué costo promedio
    partner_id: int | None = None
    paid_by_partner_id: int | None = None
    settled: list[Settled] = field(default_factory=list)
    lines: list[LineOut] = field(default_factory=list)   # todos los apuntes (para el asiento manual)
    plan: PlanDetail | None = None                       # una compra en cuotas: su calendario
    bank: list[BankLine] = field(default_factory=list)   # lo que dijo el banco, si vino de un extracto
    cancels: CancelOf | None = None                      # cancela las cuotas que faltaban de esta compra
    locked: bool = False                                 # en un periodo cerrado: no se cambia ni se borra
    deferral: DeferralDetail | None = None               # repartido en el tiempo: su calendario
    deferral_of: DeferralOf | None = None                # una parte de un reparto o su cancelación
    tags: list[tags_.TagRef] = field(default_factory=list)
    tags_inherited: bool = False                         # las lleva de la compra que lo originó
    with_partner_id: int | None = None                   # gasto o ingreso: con quién fue (opcional)
    with_partner: str | None = None
    app_at: dt.datetime | None = None                    # lo anotó una app (summary.app): cuándo


@dataclass(frozen=True)
class _LineRow:
    """Un apunte de `_LINES_SQL`, con su cuenta y su persona."""
    move_id: int
    account_id: int
    account: str                 # el nombre de la cuenta
    type: str                    # 'asset', 'liability', 'income', 'expense', 'equity'
    role: str | None             # el rol de sistema: 'receivable', 'suspense'…
    icon: str | None
    color: int | None
    currency: str
    amount: Decimal              # en su moneda, con signo
    balance: Decimal             # en moneda base, con signo
    partner_id: int | None
    partner: str | None
    id: int
    debit: Decimal
    credit: Decimal
    due: dt.date | None          # vence: el de a mano o la fecha de pago del ciclo de su cuota
    maturity_manual: dt.date | None
    maturity_closing: dt.date | None   # el corte de su cuota


_LINES_SQL: LiteralString = f"""
SELECT l.move_id, l.account_id, a.name AS account, a.account_type AS type, a.system_role AS role,
       CASE WHEN {is_money("a")} THEN {money_icon("a")} ELSE coalesce(a.icon, p.icon) END AS icon,
       coalesce(a.color, p.color) AS color, trim(c.name) AS currency, l.amount_currency AS amount, l.balance,
       l.partner_id, rp.name AS partner, l.id, l.debit, l.credit,
       coalesce(l.date_maturity, cy.date_due) AS due, l.date_maturity AS maturity_manual, l.maturity_closing
  FROM account_move_line l
  JOIN account_account a ON a.id = l.account_id
  LEFT JOIN account_account p ON p.id = a.parent_id
  JOIN res_currency c ON c.id = l.currency_id
  LEFT JOIN res_partner rp ON rp.id = l.partner_id
  LEFT JOIN account_installment_plan ip ON ip.move_id = l.move_id
  LEFT JOIN account_credit_card_cycle cy ON cy.card_account_id = ip.card_account_id
                                        AND cy.closing_date = l.maturity_closing
 WHERE l.move_id = ANY(%s)
 ORDER BY l.move_id, l.id
"""

PERSON_KIND_BY = {("receivable", True): "lend", ("receivable", False): "collect",
                  ("payable", False): "borrow", ("payable", True): "repay",
                  ("custody", False): "custody_in", ("custody", True): "custody_out"}


def _kind(lines: list[_LineRow]) -> tuple[str, list[_LineRow], list[_LineRow], list[_LineRow], list[_LineRow]]:
    """Qué tipo de movimiento es, y sus apuntes repartidos: dinero, personas, categorías y cambio."""
    money = [x for x in lines if x.type in ("asset", "liability")]
    persons = [x for x in money if x.role in PERSON_ROLES]
    cash = [x for x in money if x.role not in (*PERSON_ROLES, "suspense")]
    cats = [x for x in lines if x.type in ("income", "expense")]
    # Entre dos cuentas de dinero, o al cobrar o pagar en otra moneda, la ganancia o el costo del cambio
    # no la vuelven gasto ni ingreso
    fx = ([x for x in cats if x.role in ("fx_gain", "fx_loss")]
          if (len(cash) == 2 and not persons) or (len(cash) == 1 and persons) else [])
    cats = [x for x in cats if x not in fx]
    expense = bool(cats) and all(x.type == "expense" for x in cats)
    if any(x.role == "opening" for x in lines):
        kind = "opening"
    elif any(x.role == "suspense" for x in lines):
        kind = "unclassified"                              # vino del banco y falta decir en qué fue
    elif expense and len(cash) == 1 and cash[0].amount < 0 and all(x.role == "receivable" and x.amount > 0 for x in persons):
        kind = "expense"
    elif expense and not cash and len(persons) == 1 and persons[0].role == "payable" and persons[0].amount < 0:
        kind = "expense"                                   # lo pagó otra persona
    elif expense and len(cash) == 1 and cash[0].amount > 0 and not persons and all(x.balance < 0 for x in cats):
        kind = "refund"
    elif (len(cats) == 1 and cats[0].role == "bad_debt" and not cash and persons
          and all(x.role == "receivable" and x.amount < 0 for x in persons)):
        kind = "write_off"
    elif (cats and all(x.type == "income" for x in cats) and len(cash) == 1 and cash[0].amount > 0
          and all(x.role == "payable" and x.amount < 0 for x in persons)):
        kind = "income"                                    # también compartido: le debes su parte
    elif (cats and all(x.type == "income" for x in cats) and not cash and len(persons) == 1
          and persons[0].role == "receivable" and persons[0].amount > 0):
        kind = "income"                                    # lo cobró otra persona: te debe tu parte
    elif not cats and len(cash) == 2 and not persons:
        kind = "transfer"
    elif (not cats and len(cash) == 1 and persons and len({(x.role, x.partner_id, x.amount > 0) for x in persons}) == 1
          and (cash[0].amount > 0) != (persons[0].amount > 0)):                # también en partes (cuotas)
        kind = PERSON_KIND_BY[(persons[0].role or "", persons[0].amount > 0)]
    elif (not cats and not cash and len(persons) == 2 and {x.role for x in persons} == {"receivable", "payable"}
          and persons[0].partner_id == persons[1].partner_id):
        kind = "offset"
    else:
        kind = "other"
    return kind, cash, persons, cats, fx


def _classify(head: tuple, lines: list[_LineRow]) -> tuple[MoveSummary, list[_LineRow]]:
    move_id, on, ref, state = head
    posted = state == "posted"
    kind, cash, persons, cats, fx = _kind(lines)
    categories = [Category(x.account_id, x.account, x.icon, x.color) for x in cats]
    who = persons[0] if persons else None
    pid, pname = (who.partner_id, who.partner) if who else (None, None)
    cat_base = sum((abs(x.balance) for x in cats), Decimal(0))

    if kind == "transfer":
        src = next(x for x in cash if x.amount < 0)
        dst = next(x for x in cash if x.amount > 0)
        s = MoveSummary(move_id, on, ref, posted, kind, src.currency, -src.amount, dst.balance,
                        f"{src.account} → {dst.account}", [], dst.currency, dst.amount,
                        -sum((x.balance for x in fx), Decimal(0)) if fx else None)
    elif kind in ("expense", "income", "refund") and cash:
        m = cash[0]
        s = MoveSummary(move_id, on, ref, posted, kind, m.currency, abs(m.amount), cat_base, m.account, categories,
                        partner_id=pid, partner=pname)
    elif kind in ("expense", "income"):   # lo pagó o lo cobró otra persona: no toca tus cuentas
        s = MoveSummary(move_id, on, ref, posted, kind, persons[0].currency, abs(persons[0].amount), cat_base,
                        f"{'Pagó' if kind == 'expense' else 'Cobró'} {_first(pname or '')}", categories,
                        partner_id=pid, partner=pname)
    elif kind == "write_off":
        s = MoveSummary(move_id, on, ref, posted, kind, persons[0].currency, sum((abs(x.amount) for x in persons), Decimal(0)),
                        cat_base, pname or "", categories, partner_id=pid, partner=pname)
    elif kind in PERSON_KINDS:
        m = cash[0]
        other = persons[0].currency != m.currency   # cobrado o pagado en otra moneda: cuánto de la deuda canceló
        owed = sum((abs(x.amount) for x in persons), Decimal(0))
        s = MoveSummary(move_id, on, ref, posted, kind, m.currency, abs(m.amount), abs(m.balance), m.account, [],
                        persons[0].currency if other else None, owed if other else None,
                        -sum((x.balance for x in fx), Decimal(0)) if fx else None,
                        partner_id=pid, partner=pname)
    elif kind == "opening" and persons:   # saldo inicial con una persona: ya te debía o ya le debías
        p = persons[0]
        s = MoveSummary(move_id, on, ref, posted, kind, p.currency, abs(p.amount), abs(p.balance), pname or "", [],
                        partner_id=pid, partner=pname)
    elif kind == "unclassified" and cash:
        m = cash[0]
        s = MoveSummary(move_id, on, ref, posted, kind, m.currency, abs(m.amount), abs(m.balance), m.account, [],
                        incoming=m.amount > 0)
    elif kind == "offset":
        r = next(x for x in persons if x.role == "receivable")
        s = MoveSummary(move_id, on, ref, posted, kind, r.currency, abs(r.amount), abs(r.balance), pname or "", [],
                        partner_id=pid, partner=pname)
    elif cash:
        m = cash[0]
        s = MoveSummary(move_id, on, ref, posted, kind, m.currency, abs(m.amount), abs(m.balance), m.account, categories,
                        partner_id=pid, partner=pname)
    else:
        s = MoveSummary(move_id, on, ref, posted, kind, lines[0].currency, abs(lines[0].amount),
                        abs(lines[0].balance), lines[0].account, categories, partner_id=pid, partner=pname)
    own = next((x for x in cash if x.amount < 0), cash[0]) if kind == "transfer" else cash[0] if cash else None
    if own is not None and kind not in ("offset", "write_off", "opening"):
        s = replace(s, account_icon=own.icon)
    return s, cash


def summaries(conn: psycopg.Connection, heads: list[tuple]) -> list[MoveSummary]:
    """Los resúmenes de varios asientos (id, fecha, glosa, estado) con una sola consulta de apuntes."""
    by_move: dict[int, list[_LineRow]] = defaultdict(list)
    for line in rows_as(conn, _LineRow, _LINES_SQL, ([move_id for move_id, *_ in heads],)):
        by_move[line.move_id].append(line)
    found = []
    for head in heads:            # (id, fecha, glosa, estado)
        move_id, *_ = head
        if by_move[move_id]:
            found.append(_classify(head, by_move[move_id])[0])
    ids = [x.id for x in found]
    tags, files, apps = move_marks.tags(conn, ids), move_marks.attachments(conn, ids), move_marks.apps(conn, ids)
    parts = {move: (part, of) for move, part, of in conn.execute(_PARTS_SQL, (ids,))}
    return [replace(x, tags=tags.get(x.id, []), attachments=files.get(x.id, 0),
                    part=parts.get(x.id, (None, None))[0], parts=parts.get(x.id, (None, None))[1],
                    app=apps[x.id][0] if x.id in apps else None) for x in found]


# Cuál cuota o parte es cada asiento: su nombre es solo el de la compra y la app pinta «3 de 12»
_PARTS_SQL = """
SELECT m.id, coalesce(m.installment_sequence + p.prior_installments, m.deferral_sequence),
       CASE WHEN m.installment_plan_id IS NOT NULL THEN p.n_installments + p.prior_installments
            ELSE (SELECT count(*) FROM account_deferral_line l WHERE l.deferral_id = m.deferral_id) END
  FROM account_move m
  LEFT JOIN account_installment_plan p ON p.id = m.installment_plan_id
 WHERE m.id = ANY(%s) AND (m.installment_sequence IS NOT NULL OR m.deferral_sequence IS NOT NULL)
"""


def _kind_of(conn: psycopg.Connection, move_id: int) -> str:
    head = conn.execute("SELECT id, date, ref, state FROM account_move WHERE id = %s", (move_id,)).fetchone()
    if head is None:
        raise AccountError(404, "No encontramos ese movimiento")
    lines = rows_as(conn, _LineRow, _LINES_SQL, ([move_id],))
    return _classify(head, lines)[0].kind if lines else "other"


def signed(s: MoveSummary) -> Decimal:
    """Cuánto entra (+) o sale (−) de lo que realmente tienes en el mes, en moneda base."""
    if s.kind in ("income", "refund"):
        return s.base
    if s.kind in ("expense", "write_off"):
        return -s.base
    return s.fx or Decimal(0)


def month(user_id: int, ym: str, account_id: int | None = None, category_id: int | None = None,
          kind: str | None = None, q: str | None = None, pending_only: bool = False,
          tag_id: int | None = None, app_only: bool = False) -> Month:
    try:
        first = dt.date.fromisoformat(f"{ym}-01")
    except ValueError:
        raise AccountError(400, "El mes va como 2026-10") from None
    nxt = dt.date(first.year + first.month // 12, first.month % 12 + 1, 1)
    with user_transaction(user_id) as conn:
        base = scalar(conn,
            "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")
        heads = conn.execute("""
            SELECT m.id, m.date, m.ref, m.state FROM account_move m
             WHERE m.date >= %s AND m.date < %s
               AND (%s::bigint IS NULL OR EXISTS (SELECT 1 FROM account_move_line l
                                                   WHERE l.move_id = m.id AND l.account_id = %s))
               AND (%s::bigint IS NULL OR EXISTS (SELECT 1 FROM account_move_line l
                                                    JOIN account_account a ON a.id = l.account_id
                                                   WHERE l.move_id = m.id AND (a.id = %s OR a.parent_id = %s)))
               AND (%s::bigint IS NULL OR EXISTS (SELECT 1 FROM account_move_tag_v v
                                                   WHERE v.move_id = m.id AND v.tag_id = %s))
             ORDER BY m.date DESC, m.id DESC""",
                             (first, nxt, account_id, account_id, category_id, category_id, category_id,
                              tag_id, tag_id)).fetchall()
        found = [s for s in summaries(conn, heads) if s.kind != "opening"]
    apps = sorted({s.app for s in found if s.app})
    if kind:
        found = [s for s in found if s.kind == kind]
    if app_only:
        found = [s for s in found if s.app]
    if pending_only:
        found = [s for s in found if not s.posted]
    if q and q.strip():
        needle = q.strip().lower()
        found = [s for s in found if needle in " ".join(
            [s.ref, s.account, s.partner or "", f"{s.amount:.2f}", *(c.name for c in s.categories)]).lower()]

    posted = [s for s in found if s.posted]
    # La ganancia o el costo de un cambio de moneda también entra o sale en el mes
    gains = sum((s.fx for s in posted if s.fx and s.fx > 0), ZERO)
    losses = -sum((s.fx for s in posted if s.fx and s.fx < 0), ZERO)

    days: dict[dt.date, list[MoveSummary]] = defaultdict(list)
    for s in found:
        days[s.date].append(s)
    return Month(
        ym, base,
        sum((s.base for s in posted if s.kind == "income"), ZERO) + gains,
        sum((s.base for s in posted if s.kind in ("expense", "write_off")), ZERO)
        - sum((s.base for s in posted if s.kind == "refund"), ZERO) + losses,
        sum(1 for s in found if not s.posted),
        [Day(d, sum((signed(s) for s in ms if s.posted), ZERO), ms) for d, ms in days.items()],
        apps,
    )


def detail(user_id: int, move_id: int) -> MoveDetail:
    d = _detail(user_id, move_id)
    with user_transaction(user_id) as conn:
        bank = rows_as(conn, BankLine, """
            SELECT s.id AS statement_id, s.name AS statement, s.account_id, b.payment_ref, b.operation_number
              FROM account_bank_statement_line b JOIN account_bank_statement s ON s.id = b.statement_id
             WHERE b.move_id = %s ORDER BY b.id""", (move_id,))
        of = _canceled_plan_of(conn, move_id)
        locked = scalar(conn, "SELECT coalesce((SELECT m.date <= u.lock_date FROM account_move m"
                              " JOIN res_users u ON u.id = m.user_id WHERE m.id = %s), false)", (move_id,))
    if locked:
        d = replace(d, locked=True)
    if of is not None:
        d = replace(d, cancels=of)
    with user_transaction(user_id) as conn:
        d = replace(d, deferral=_deferral_detail(conn, move_id), deferral_of=_deferral_of(conn, move_id))
        tag_list, inherited = tags_.move_tags(conn, move_id)
        app = move_marks.apps(conn, [move_id]).get(move_id)
        who = conn.execute("""
            SELECT p.id, p.name FROM account_move_line l
              JOIN account_account a ON a.id = l.account_id AND a.account_type IN ('income', 'expense')
              JOIN res_partner p ON p.id = l.partner_id
             WHERE l.move_id = %s ORDER BY l.id LIMIT 1""", (move_id,)).fetchone()
    with_id, with_name = who if who else (None, None)
    d = replace(d, tags=tag_list, tags_inherited=inherited, with_partner_id=with_id, with_partner=with_name)
    if app:
        app_name, app_at = app
        d = replace(d, summary=replace(d.summary, app=app_name), app_at=app_at)
    return replace(d, bank=bank) if bank else d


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


def _base_code(conn: psycopg.Connection) -> str:
    return scalar(conn, "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")


def _detail(user_id: int, move_id: int) -> MoveDetail:
    with user_transaction(user_id) as conn:
        head = conn.execute("SELECT id, date, ref, state FROM account_move WHERE id = %s", (move_id,)).fetchone()
        if head is None:
            raise AccountError(404, "No encontramos ese movimiento")
        lines = rows_as(conn, _LineRow, _LINES_SQL, ([move_id],))
        base = scalar(conn, "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")
        settled = rows_as(conn, Settled, """
            SELECT o.id AS line_id, o.move_id, m.date, m.ref, r.amount, l.id AS debt_line_id
              FROM account_move_line l
              JOIN account_partial_reconcile r ON l.id IN (r.debit_move_line_id, r.credit_move_line_id)
              JOIN account_move_line o ON o.id = CASE WHEN r.debit_move_line_id = l.id
                                                      THEN r.credit_move_line_id ELSE r.debit_move_line_id END
              JOIN account_move m ON m.id = o.move_id
             WHERE l.move_id = %s ORDER BY m.date, o.id""", (move_id,))
        # Lo que falta de cada deuda confirmada (en un gasto compartido, quién ya pagó su parte)
        residual = dict(conn.execute("""
            SELECT r.id, abs(r.amount_residual) FROM account_move_line_residual r
             WHERE r.move_id = %s AND r.partner_id IS NOT NULL""", (move_id,)).fetchall())
        plan = _plan_detail(conn, move_id)
        part = conn.execute(_PARTS_SQL, ([move_id],)).fetchone()
    summary, cash = _classify(head, lines)
    if part:
        _, part_no, of = part
        summary = replace(summary, part=part_no, parts=of)
    all_lines = [LineOut(x.account_id, x.account, x.debit, x.credit, x.currency, x.amount, x.partner_id, x.partner, x.id,
                         x.due, x.maturity_manual, x.maturity_closing, residual.get(x.id))
                 for x in lines]
    kind, _cash, persons, cats, _fx = _kind(lines)
    pid = persons[0].partner_id if persons else None

    if kind == "transfer":
        src = next(x for x in cash if x.amount < 0)
        dst = next(x for x in cash if x.amount > 0)
        rate = None if base in (src.currency, dst.currency) else _round6(abs(src.balance / src.amount))
        if summary.fx is None:   # también una compra en cuotas: de la tarjeta a «Cuotas por venir»
            return MoveDetail(summary, src.account_id, dst.account_id, rate, [], lines=all_lines, plan=plan)
        return MoveDetail(summary, src.account_id, dst.account_id, rate, [], abs(src.balance),
                          _round6(abs(src.balance / src.amount)),
                          lines=all_lines)

    if kind in ("expense", "income", "refund"):
        paid_by = None if cash else pid
        m = cash[0] if cash else persons[0]
        rate = _round6(abs(m.balance / m.amount)) if m.currency != base and m.amount else None
        parts = [x for x in lines if x.type in ("income", "expense") or (x.role in RECONCILED_ROLES and cash)]
        amounts = [abs(x.amount) if x.type not in ("income", "expense") else
                   abs(x.balance) if rate is None else _round(abs(x.balance) / rate) for x in parts]
        amounts[-1] = abs(m.amount) - sum(amounts[:-1], Decimal(0))   # que sumen exacto el total
        splits = [SplitOut(Category(x.account_id, x.account, x.icon, x.color), a) if x.type in ("income", "expense")
                  else SplitOut(None, a, x.partner_id, x.partner) for x, a in zip(parts, amounts, strict=True)]
        return MoveDetail(summary, cash[0].account_id if cash else None, None, rate, splits,
                          paid_by_partner_id=paid_by, settled=settled, lines=all_lines, plan=plan)

    m = cash[0] if cash else None
    rate = (_round6(abs(m.balance / m.amount))
            if m is not None and m.currency != base and m.amount and summary.to_currency is None
            else None)   # en otra moneda el tipo sale de los dos montos
    splits = [SplitOut(Category(x.account_id, x.account, x.icon, x.color), abs(x.balance)) for x in cats]
    return MoveDetail(summary, m.account_id if m else None, None, rate, splits, partner_id=pid,
                      settled=settled, lines=all_lines, plan=plan)


def _plan_detail(conn: psycopg.Connection, move_id: int) -> PlanDetail | None:
    head = conn.execute("""
        SELECT p.id, p.card_account_id, trim(c.name), p.n_installments, p.principal,
               card_last_closing(p.card_account_id, user_today()), p.installment_amount, p.price, a.name,
               p.prior_installments
          FROM account_installment_plan p JOIN res_currency c ON c.id = p.currency_id
          LEFT JOIN account_account a ON a.id = p.expense_account_id
         WHERE p.move_id = %s""", (move_id,)).fetchone()
    if head is None:
        return None
    plan_id, card, cur, n, principal, last, each, price, category, prior = head
    # De antes de PPM, cada cuota con su número real: la de adentro más las facturadas antes (0048)
    lines = [PlanLine(seq + prior, closing, amount, closing <= last, interest) for seq, closing, amount, interest in
             conn.execute("SELECT sequence, closing_date, principal, interest FROM account_installment_plan_line"
                          " WHERE plan_id = %s ORDER BY sequence", (plan_id,))]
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
    remaining = sum((x.principal for x in lines if not x.billed and not x.canceled), ZERO)
    return PlanDetail(card, cur, n + prior, principal, remaining, lines, each, plan_id, price, category, canceled, prior)


def _canceled_plan_of(conn: psycopg.Connection, move_id: int) -> CancelOf | None:
    """Si el movimiento es la cancelación de unas cuotas: la compra (su id y su nota)."""
    return row_as(conn, CancelOf, "SELECT m.id AS move_id, m.ref FROM account_installment_plan p"
                                  " JOIN account_move m ON m.id = p.move_id WHERE p.cancel_move_id = %s", (move_id,))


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


def _round6(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CategoryGroup:
    id: int | None
    name: str
    icon: str | None
    color: int | None
    children: list[Category]


@dataclass(frozen=True)
class Categories:
    groups: list[CategoryGroup]
    frequent: list[Category]     # las 4 más usadas en los últimos 90 días


@dataclass(frozen=True)
class _CategoryRow:
    id: int
    name: str
    icon: str | None
    color: int | None
    parent_id: int | None
    has_children: bool


def categories(user_id: int, kind: str) -> Categories:
    """Las categorías que se pueden elegir al registrar: las hojas, agrupadas por su principal.
    Las de ingreso, sueltas, van en un solo grupo «Ingresos». Las del tipo de cambio y la de deudas
    incobrables las pone la app."""
    if kind not in ("expense", "income"):
        raise AccountError(400, "Pide las de gasto o las de ingreso")
    with user_transaction(user_id) as conn:
        rows = rows_as(conn, _CategoryRow, """
            SELECT a.id, a.name, coalesce(a.icon, p.icon) AS icon, coalesce(a.color, p.color) AS color,
                   a.parent_id, EXISTS (SELECT 1 FROM account_account k WHERE k.parent_id = a.id AND k.active) AS has_children
              FROM account_account a LEFT JOIN account_account p ON p.id = a.parent_id
             WHERE a.active AND a.account_type = %s
               AND a.system_role IS DISTINCT FROM 'fx_gain' AND a.system_role IS DISTINCT FROM 'fx_loss'
               AND a.system_role IS DISTINCT FROM 'bad_debt'
             ORDER BY a.id""", (kind,))
        frequent_ids = [i for (i,) in conn.execute("""
            SELECT l.account_id FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE a.account_type = %s AND m.date >= user_today() - 90
             GROUP BY l.account_id ORDER BY count(*) DESC, max(m.date) DESC LIMIT 4""", (kind,))]

    by_id = {r.id: r for r in rows}
    leaves = {r.id: Category(r.id, r.name, r.icon, r.color) for r in rows if not r.has_children}
    groups: list[CategoryGroup] = []
    loose: list[Category] = []
    for r in rows:
        if r.parent_id is None and r.has_children:   # una principal con hijas
            groups.append(CategoryGroup(r.id, r.name, r.icon, r.color,
                                        [leaves[x.id] for x in rows if x.parent_id == r.id and x.id in leaves]))
        elif r.parent_id is None or r.parent_id not in by_id:
            loose.append(leaves[r.id])
    if loose:
        groups.append(CategoryGroup(None, "Ingresos" if kind == "income" else "Otras", None, loose[0].color, loose))
    return Categories(groups, [leaves[i] for i in frequent_ids if i in leaves])


def create_category(user_id: int, kind: str, name: str, parent_id: int | None, group: str | None,
                    icon: str | None, color: int | None) -> Category:
    """Una categoría nueva (Más › Categorías). La de gasto va dentro de un grupo que ya existe o de
    uno nuevo, que nace con ella: nunca hay grupos vacíos, porque la base no distingue un grupo vacío
    de una categoría suelta. En un grupo nuevo el ícono y el color son del grupo y ella los hereda.
    Las de ingreso van sueltas, con su ícono y su color."""
    name, group = name.strip(), (group or "").strip() or None
    if not name:
        raise AccountError(400, "Ponle un nombre")
    if kind == "income" and (parent_id is not None or group is not None):
        raise AccountError(400, "Las de ingreso van sueltas: no tienen grupo")
    if kind == "expense" and (parent_id is None) == (group is None):
        raise AccountError(400, "Elige un grupo o crea uno nuevo")
    if (kind == "income" or group is not None) and (icon is None or color is None):
        raise AccountError(400, "Elige un ícono y un color")
    with user_transaction(user_id) as conn:
        currency = scalar(conn, "SELECT currency_id FROM res_users WHERE id = current_user_id()")
        if parent_id is not None:
            row = conn.execute("""
                SELECT p.account_type, p.parent_id, p.system_role, p.active,
                       EXISTS (SELECT 1 FROM account_move_line l WHERE l.account_id = p.id)
                  FROM account_account p WHERE p.id = %s""", (parent_id,)).fetchone()
            if row is None:
                raise AccountError(404, "No encontramos ese grupo")
            p_type, p_parent, p_role, p_active, p_has_moves = row
            if not p_active or p_type != "expense":
                raise AccountError(404, "No encontramos ese grupo")
            if p_parent is not None or p_role is not None:
                raise AccountError(400, "Esa categoría no puede agrupar otras")
            if p_has_moves:
                raise AccountError(400, "Ese grupo ya tiene movimientos propios: no puede tener categorías adentro")
        try:
            with conn.transaction():
                if group is not None:
                    parent_id = scalar(conn, """
                        INSERT INTO account_account (name, account_type, currency_id, icon, color)
                        VALUES (%s, 'expense', %s, %s, %s) RETURNING id""",
                        (group, currency, icon, color))
                    icon = color = None
                new_id = scalar(conn, """
                    INSERT INTO account_account (name, account_type, parent_id, currency_id, icon, color)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                    (name, kind, parent_id, currency, icon, color))
        except psycopg.errors.UniqueViolation:
            raise AccountError(409, "Ya tienes un grupo con ese nombre" if group is not None
                               else "Ya tienes una categoría con ese nombre ahí") from None
        except psycopg.Error as e:
            raise _translate(e) from None
        return one_as(conn, Category, """
            SELECT a.id, a.name, coalesce(a.icon, p.icon) AS icon, coalesce(a.color, p.color) AS color
              FROM account_account a LEFT JOIN account_account p ON p.id = a.parent_id
             WHERE a.id = %s""", (new_id,))


@dataclass(frozen=True)
class ManualAccount:
    id: int
    name: str
    type: str                    # 'asset', 'liability', 'equity', 'income' o 'expense'
    role: str | None
    partner_required: bool       # pide con quién
    icon: str | None
    color: int | None


def manual_accounts(user_id: int) -> list[ManualAccount]:
    """Las cuentas que se pueden usar en un asiento manual: las hojas activas en moneda base o
    multimoneda, menos «Saldos iniciales»."""
    with user_transaction(user_id) as conn:
        return rows_as(conn, ManualAccount, """
            SELECT a.id, a.name, a.account_type AS type, a.system_role AS role, a.partner_required,
                   coalesce(a.icon, p.icon) AS icon, coalesce(a.color, p.color) AS color
              FROM account_account a
              JOIN res_users u ON u.id = a.user_id
              LEFT JOIN account_account p ON p.id = a.parent_id
             WHERE a.active AND (a.currency_id IS NULL OR a.currency_id = u.currency_id)
               AND a.system_role IS DISTINCT FROM 'opening'
               AND NOT EXISTS (SELECT 1 FROM account_account k WHERE k.parent_id = a.id AND k.active)
             ORDER BY array_position(ARRAY['asset', 'liability', 'expense', 'income', 'equity'], a.account_type),
                      coalesce(p.name, a.name), a.name""")
