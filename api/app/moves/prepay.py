"""El pago dirigido a las cuotas (como «Dirigir Pago» del BCP): un pago a la tarjeta que se le dice al
banco para qué compra en cuotas fue. En compras tuyas, con o sin interés, y en prestadas sin interés.

El cronograma de la compra no cambia (cuándo cuenta cada cuota como gasto o cuándo vence lo que te
debe la otra persona): cada cuota guarda aparte lo que ya le pagaste al banco (`prepaid`), y lo que
falta facturar en la tarjeta lo resta. Como tachar con lápiz en el cuaderno de letras lo que ya
pagaste, sin arrancar ninguna hoja. Borrar el pago lo deshace (0054).

La cuota del ciclo en que pagas el banco igual la cobra entera (ya la tiene puesta en el estado que viene):
el pago baja las que siguen, salvo que la persona diga que su banco la descontó (0057).

Con interés, pagar antes hace que el banco cobre menos: se escribe lo que falta según el banco y la
diferencia es interés que ya no llega, que sale de las cuotas que faltan (0056). PPM no lo calcula.
Por confirmar (lo anota Claude), el pago lleva apuntado qué tacharía; se tacha al confirmarlo."""

import datetime as dt
from decimal import ROUND_DOWN, Decimal

import psycopg
from psycopg.types.json import Jsonb

from app.accounts import AccountError, _translate
from app.db import scalar, user_transaction
from app.moves.common import ZERO, _accounts, _money_account, fmt
from app.moves.models import MoveInput, PlanLine
from app.moves.plans import _no_interest
from app.moves.save import _create

MODES = ("next", "fewer", "smaller")
CENT = Decimal("0.01")


def split_prepayment(open_: list[tuple[int, Decimal]], amount: Decimal, mode: str) -> list[tuple[int, Decimal]]:
    """Cuánto tacha el pago de cada cuota que falta facturar. `open_` son las cuotas (número y lo que
    el banco aún va a cobrar de ella), en orden. Devuelve (número, cuánto) solo de las que cambian.
    - next: adelanta las próximas, desde la que sigue.
    - fewer: menos cuotas, desde la última.
    - smaller: cuotas más chicas: baja las más altas hasta que todas queden parejas (con cuotas
      iguales, todas bajan lo mismo); la última cierra el céntimo."""
    if mode not in MODES:
        raise AccountError(400, "Di cómo lo aplicó el banco")
    total = sum((x for _, x in open_), ZERO)
    if amount <= 0 or amount > total:
        raise AccountError(400, "El pago va de más de 0 hasta lo que falta facturar")
    if mode in ("next", "fewer"):
        out: list[tuple[int, Decimal]] = []
        left = amount
        for seq, x in (open_ if mode == "next" else list(reversed(open_))):
            if left == 0:
                break
            take = min(left, x)
            if take > 0:
                out.append((seq, take))
            left -= take
        return sorted(out)
    # Nivelar: el nivel L en que lo que sobra por encima de L suma el pago
    level = _level([x for _, x in open_], amount)
    cut = [(seq, x, max(ZERO, x - level).quantize(CENT, rounding=ROUND_DOWN)) for seq, x in open_]
    rest = amount - sum((c for _, _, c in cut), ZERO)
    # Los céntimos que faltan por el redondeo: desde la última cuota hacia atrás, donde quepan
    fixed = []
    for seq, x, c in reversed(cut):
        if rest > 0 and c < x:
            add = min(rest, x - c)
            c += add
            rest -= add
        fixed.append((seq, c))
    return sorted((seq, c) for seq, c in fixed if c > 0)


def _level(values: list[Decimal], amount: Decimal) -> Decimal:
    """El nivel L tal que la suma de lo que pasa de L es el pago (como bajar el agua de varios vasos)."""
    xs = sorted(values, reverse=True)
    acc = ZERO
    for i, top in enumerate(xs):
        nxt = xs[i + 1] if i + 1 < len(xs) else ZERO
        acc += top
        k = i + 1
        level = (acc - amount) / k     # si las k más altas bajan parejo a este nivel
        if level >= nxt:
            return level
    return ZERO


def split_with_interest(open_: list[tuple[int, Decimal]], amount: Decimal, saved: Decimal,
                        mode: str) -> list[tuple[int, Decimal, Decimal]]:
    """Lo que baja cada cuota, partido en lo pagado y el interés que ya no se cobra: (número, pagado,
    interés). El interés va en proporción a lo que baja cada una; en todas queda al menos un céntimo
    pagado, para que ninguna cuota desaparezca del calendario."""
    cuts = split_prepayment(open_, amount + saved, mode)
    total = amount + saved
    parts = [(seq, cut, min(cut - CENT, (cut * saved / total).quantize(CENT, rounding=ROUND_DOWN))) for seq, cut in cuts]
    rest = saved - sum((i for *_, i in parts), ZERO)
    out = []
    for seq, cut, interest in reversed(parts):     # los céntimos del redondeo, desde la última
        add = min(rest, cut - CENT - interest)
        rest -= add
        out.append((seq, cut - interest - add, interest + add))
    if rest > 0:
        raise AccountError(400, "Es muy poco para repartirlo entre tantas cuotas")
    return sorted(out)


def _saved(currency: str, left: Decimal, amount: Decimal, remaining: Decimal | None, mode: str,
           with_interest: bool, room: Decimal) -> Decimal:
    """El interés que el banco ya no cobra: lo que faltaba, menos lo pagado, menos lo que falta ahora
    según el banco. Adelantar las próximas no lo cambia. `room`: cuánto puede bajar sin pagar menos
    de lo que costó."""
    after = left - amount
    if not with_interest or mode == "next":
        if remaining is not None and remaining != after:
            raise AccountError(400, f"El interés no cambia: después de este pago faltan {fmt(currency, after)}")
        return ZERO
    if remaining is None:
        raise AccountError(400, "Escribe lo que falta según el banco: al pagar antes te cobra menos interés")
    if remaining > after:
        raise AccountError(400, f"Lo que falta no puede pasar de {fmt(currency, after)}")
    if after - remaining > room:
        raise AccountError(400, "Así pagarías menos de lo que costó: revisa lo que falta según el banco")
    return after - remaining


def prepay_plan(user_id: int, plan_id: int, amount: Decimal, on: dt.date | None, account_id: int | None,
                mode: str, remaining: Decimal | None = None, pending: bool = False,
                app_id: int | None = None, bills_current: bool = True) -> tuple[int, int]:
    """Registrar un pago dirigido: el pago de la tarjeta desde tu cuenta y lo que tacha de cada cuota.
    `remaining`: lo que falta según el banco, si la compra tiene interés. `pending`: por confirmar, sin
    tachar todavía. `app_id`: lo anota una app conectada. `bills_current`: el banco igual cobra entera la
    cuota del ciclo en que se pagó, y el pago baja las que siguen. Devuelve (la compra, el pago)."""
    if mode not in MODES:
        raise AccountError(400, "Di cómo lo aplicó el banco")
    with user_transaction(user_id) as conn:
        row = conn.execute("""
            SELECT p.move_id, p.card_account_id, p.currency_id, trim(c.name), p.principal, p.price,
                   p.cancel_move_id, m.state = 'posted', m.date, m.ref, p.expense_account_id IS NOT NULL
              FROM account_installment_plan p JOIN res_currency c ON c.id = p.currency_id
              JOIN account_move m ON m.id = p.move_id WHERE p.id = %s""", (plan_id,)).fetchone()
        if row is None:
            raise AccountError(404, "No encontramos esa compra en cuotas")
        purchase, card, currency_id, currency, principal, price, canceled, posted, bought, ref, mine = row
        if canceled is not None:
            raise AccountError(400, "Esas cuotas ya se cancelaron")
        if not posted:
            raise AccountError(400, "Confirma la compra primero: todavía no cuenta en la tarjeta")
        today = scalar(conn, "SELECT user_today()")
        when = on or today
        if when > today:
            raise AccountError(400, "La fecha no puede ser futura")
        if when < bought:
            raise AccountError(400, "El pago no puede ser antes de la compra")
        last = scalar(conn, "SELECT card_last_closing(%s, user_today())", (card,))
        lines = [PlanLine(seq, closing, p, closing <= last, interest, prepaid=prepaid) for seq, closing, p, interest, prepaid in
                 conn.execute("SELECT sequence, closing_date, principal, interest, prepaid"
                              "  FROM account_installment_plan_line WHERE plan_id = %s ORDER BY sequence", (plan_id,))]
        with_interest = not _no_interest(principal, price, lines)
        if with_interest and not mine:
            raise AccountError(400, "En una compra que prestaste, el pago dirigido es solo sin interés")
        open_ = [(x.sequence, x.principal - x.prepaid) for x in lines if not x.billed and x.principal > x.prepaid]
        left = sum((x for _, x in open_), ZERO)
        if left == 0:
            raise AccountError(400, "No quedan cuotas por facturar")
        if amount > left:
            raise AccountError(400, f"No puede pasar de lo que falta facturar: {fmt(currency, left)}")
        if bills_current:
            current = min((x.closing_date for x in lines if x.closing_date >= when), default=None)
            kept = next((x for x in lines if x.closing_date == current and x.sequence in dict(open_)), None)
            if kept is not None:
                open_ = [(seq, x) for seq, x in open_ if seq != kept.sequence]
                rest = sum((x for _, x in open_), ZERO)
                if amount > rest:
                    raise AccountError(400, "Solo queda la cuota del mes, y el banco ya la va a cobrar" if rest == 0 else
                                       f"Con la cuota del mes aparte, no puede pasar de {fmt(currency, rest)}")
        room = max(ZERO, sum((x.principal for x in lines), ZERO) - (price if price is not None else principal))
        saved = _saved(currency, left, amount, remaining, mode, with_interest, room)
        accs = _accounts(conn, [account_id] if account_id is not None else [])
        money = _money_account(accs, account_id, "de donde pagaste")
        if money.currency_id != currency_id:
            raise AccountError(400, f"Elige una cuenta en la moneda de la compra ({currency})")
        parts = split_with_interest(open_, amount, saved, mode)
        try:
            with conn.transaction():
                pay = _create(conn, MoveInput("transfer", money.id, amount, when, f"Pago dirigido de {ref or 'la compra'}",
                                              pending=pending, to_account_id=card, currency=currency), app_id)
                prepayment = scalar(conn, """
                    INSERT INTO account_installment_prepayment (plan_id, move_id, mode, amount, interest, lines)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                                    (plan_id, pay, mode, amount, saved,
                                     Jsonb([{"sequence": seq, "amount": str(paid), "interest": str(interest)}
                                            for seq, paid, interest in parts])))
                conn.execute("SELECT apply_installment_prepayment(%s)", (prepayment,))   # por confirmar: no hace nada
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except psycopg.Error as e:
            raise _translate(e) from None
        return purchase, pay
