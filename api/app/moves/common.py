"""Lo común a todos los movimientos: constantes, redondeo, montos con su moneda, las cuentas que toca
un movimiento y cómo se arma un apunte."""

import datetime as dt
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

import psycopg

from app.accounts import AccountError
from app.db import one, rows_as, scalar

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


def _base_code(conn: psycopg.Connection) -> str:
    return scalar(conn, "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")


def _round6(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
