"""Armar los apuntes (al Debe y al Haber) a partir de lo que escribe la persona; la base revisa que
cuadren, que cada uno vaya en la moneda de su cuenta y que nada futuro quede confirmado."""

import datetime as dt
from decimal import Decimal

import psycopg

from app.accounts import AccountError
from app.db import scalar
from app.moves.common import (
    INPUT_KINDS,
    PERSON_KINDS,
    Line,
    _Acc,
    _accounts,
    _cost,
    _first,
    _money_account,
    _money_id,
    _partner,
    _rate,
    _round,
    _side,
    _use_currency,
    fmt,
)
from app.moves.deferrals import DEFERRAL_ROLE, deferral_schedule
from app.moves.models import MoveInput
from app.moves.people import _build_person
from app.moves.plans import _installment_total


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
