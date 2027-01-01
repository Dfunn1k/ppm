"""El estado de cuenta de una tarjeta, importado del PDF. Su foto (línea, utilizada, disponible,
facturado y saldo de cuotas por moneda) es lo que dice el banco y no se recalcula; sus fechas Del/Al
mandan sobre el día de corte para ese ciclo. Del «Detalle plan cuotas» sale el capital y el interés
de cada cuota tuya facturada. Entre cortes, la línea es la de la última foto más lo que pasó
después (estimada): las compras y cargos la ocupan, los pagos la liberan, una compra en cuotas
ocupa su precio y las cuotas que se facturan no la cambian. Lo que no es la moneda de la línea
cuenta al tipo del ciclo abierto: el de venta del día o el escrito a mano."""

from __future__ import annotations

import contextlib
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

import psycopg
from psycopg.types.json import Jsonb

from app import card_pdf
from app.accounts import ZERO, AccountError, TodayRate, _currency_id, _today_rates, _translate
from app.db import row_as, rows_as, scalar, user_transaction

if TYPE_CHECKING:
    from app.cards import CardRate

MATCH_DAYS = 2   # un movimiento del banco y uno de PPM son el mismo si difieren hasta 2 días
LATE_DAYS = 3    # una compra de los últimos 3 días del ciclo que el banco no trae sale en el estado siguiente
PLAN_DAYS = 3    # una fila del «Detalle plan cuotas» es de una compra si su fecha difiere hasta 3 días
MAX_BYTES = 10 * 1024 * 1024


def _cents(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _card(conn: psycopg.Connection, card_id: int) -> tuple[int, str, str | None]:
    row = conn.execute("""
        SELECT cc.limit_currency_id, trim(c.name), cc.last4 FROM account_credit_card cc
          JOIN res_currency c ON c.id = cc.limit_currency_id WHERE cc.account_id = %s""", (card_id,)).fetchone()
    if row is None:
        raise AccountError(404, "No encontramos esa tarjeta")
    return row


# --- El tipo de cambio ------------------------------------------------------------------------

def open_rates(conn: psycopg.Connection, card_id: int, last: dt.date,
               today: dict[str, TodayRate] | None = None) -> dict[str, CardRate]:
    """A cuánto cuentan en la línea las monedas que no son la suya, en el ciclo abierto: el tipo
    escrito a mano desde el último corte o, si no, el de venta del día. El día del corte el ciclo
    abierto ya es el siguiente, así que lo escrito ese día cuenta."""
    from app.cards import CardRate
    today = _today_rates(conn) if today is None else today
    out = {cur: CardRate(cur, r.sell, r.date, False) for cur, r in today.items()}
    for cur, rate, on in conn.execute(
            "SELECT trim(c.name), r.rate, r.rate_date FROM account_credit_card_rate r"
            "  JOIN res_currency c ON c.id = r.currency_id"
            " WHERE r.card_account_id = %s AND r.rate_date >= %s", (card_id, last)):
        out[cur] = CardRate(cur, rate, on, True)
    return out


def set_rate(user_id: int, card_id: int, currency: str, rate: Decimal | None) -> None:
    """Escribir el tipo de cambio del ciclo abierto (o volver al del día con None)."""
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        cid = _currency_id(conn, currency)
        if rate is None:
            conn.execute("DELETE FROM account_credit_card_rate WHERE card_account_id = %s AND currency_id = %s",
                         (card_id, cid))
            return
        conn.execute("""
            INSERT INTO account_credit_card_rate (card_account_id, currency_id, rate, rate_date)
            VALUES (%s, %s, %s, user_today())
            ON CONFLICT (card_account_id, currency_id) DO UPDATE SET rate = EXCLUDED.rate, rate_date = EXCLUDED.rate_date""",
                     (card_id, cid, rate))


# --- La línea ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Line:
    used: Decimal
    matched: bool                # la foto del último corte, sin nada después: «Cuadrada con banco»
    statement: dt.date | None    # el corte de la foto de donde parte


def line(conn: psycopg.Connection, card_id: int, limit_cur: str, last: dt.date, debts: dict[str, Decimal],
         rates: dict[str, CardRate], book: dict[str, Decimal]) -> Line:
    """Lo que ocupa de la línea: la última foto del banco más lo de después. Sin estado de cuenta,
    toda la deuda (estimada)."""
    def to_limit(cur: str, amount: Decimal) -> Decimal:
        if cur == limit_cur:
            return amount
        if cur in rates:
            return _cents(amount * rates[cur].rate)
        return -book.get(cur, ZERO)

    st = conn.execute("""
        SELECT closing_date, bank_used FROM account_credit_card_statement
         WHERE card_account_id = %s AND closing_date <= user_today() ORDER BY closing_date DESC LIMIT 1""",
                      (card_id,)).fetchone()
    if st is None:
        return Line(sum((to_limit(c, d) for c, d in debts.items()), ZERO), False, None)
    closing, used = st
    after = conn.execute("""
        SELECT trim(c.name), sum(CASE WHEN p.id IS NULL THEN -l.amount_currency
                                      ELSE coalesce(p.price, p.principal) END)
          FROM account_move_line l
          JOIN account_move m ON m.id = l.move_id AND m.state = 'posted' AND coalesce(m.card_date, m.date) > %s
                             AND m.date <= user_today()
          JOIN res_currency c ON c.id = l.currency_id
          LEFT JOIN account_installment_plan p ON p.move_id = m.id
         WHERE l.account_id = %s
           -- El interés que no se cobra por un pago dirigido: la línea nunca lo contó (va por el precio)
           AND NOT EXISTS (SELECT 1 FROM account_installment_prepayment x WHERE x.interest_move_id = m.id)
         GROUP BY c.name""", (closing, card_id)).fetchall()
    for cur, amount in after:
        used += to_limit(cur, amount)
    return Line(used, not after and closing == last, closing)


# --- Importar el PDF --------------------------------------------------------------------------

def import_pdf(user_id: int, card_id: int, data: bytes, filename: str | None,
               password: str | None = None) -> dt.date:
    """Guarda el estado de cuenta (reemplaza el del mismo corte) y aplica lo que trae: las fechas
    del ciclo, la fecha de pago, la línea de crédito y el capital e interés de las cuotas. Devuelve
    su corte. `password`: la del PDF, si tiene; solo se usa para abrirlo."""
    if len(data) > MAX_BYTES:
        raise AccountError(400, "Ese PDF pesa más de 10 MB")
    parsed = card_pdf.parse_pdf(data, password)
    with user_transaction(user_id) as conn:
        _, _, last4 = _card(conn, card_id)
        if last4 and parsed.last4 and last4 != parsed.last4:
            raise AccountError(400, f"Ese estado de cuenta es de la tarjeta •••• {parsed.last4}, no de esta (•••• {last4})")
        today = scalar(conn, "SELECT user_today()")
        if parsed.closing_date > today:
            raise AccountError(400, "Ese estado de cuenta cierra después de hoy")
        try:
            with conn.transaction():
                _back_to_its_cycle(conn, card_id, parsed.closing_date)
                _save(conn, card_id, parsed, filename)
                _shift_at_the_edges(conn, card_id, parsed)
        except psycopg.Error as e:
            raise _translate(e) from None
    return parsed.closing_date


def _currency(conn: psycopg.Connection, code: str) -> int | None:
    try:
        return _currency_id(conn, code)
    except AccountError:
        return None


def _save(conn: psycopg.Connection, card_id: int, p: card_pdf.ParsedStatement, filename: str | None) -> None:
    key = (card_id, p.closing_date)
    # Lo que se acomodó de un pago dirigido la vez anterior: al reimportar ya está hecho, y se sigue contando
    noted: dict[tuple, str] = {(plan, seq): note for plan, seq, note in conn.execute("""
        SELECT plan_id, sequence, prepaid_as FROM account_credit_card_statement_installment
         WHERE card_account_id = %s AND closing_date = %s AND prepaid_as IS NOT NULL""", key)}
    conn.execute("DELETE FROM account_credit_card_statement WHERE card_account_id = %s AND closing_date = %s", key)
    conn.execute("""
        INSERT INTO account_credit_card_statement (card_account_id, closing_date, date_from, date_due, credit_limit,
                                                   bank_used, bank_available, filename, unread)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                 (*key, p.date_from, p.date_due, p.credit_limit, p.used, p.available, filename, p.unread))
    for c in p.currencies:
        cid = _currency(conn, c.currency)
        if cid is None:
            continue
        conn.execute("""
            INSERT INTO account_credit_card_statement_currency (card_account_id, closing_date, currency_id,
                                                                bank_subtotal, bank_billed, bank_installments,
                                                                bank_previous, subtotal_carries)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                     (*key, cid, c.subtotal, c.billed, c.installments, c.previous, c.carries))
    fees: list[tuple[int, card_pdf.ParsedLine]] = []
    for x in p.lines:
        cid = _currency(conn, x.currency)
        if cid is not None and x.amount:
            line_id = scalar(conn, """
                INSERT INTO account_credit_card_statement_line (card_account_id, closing_date, date, name, amount,
                                                                currency_id, kind)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                                   (*key, x.date, x.name or "Movimiento", x.amount, cid, x.kind))
            if x.kind == "fee" and x.amount > 0:
                fees.append((line_id, x))

    # Las fechas del banco: el ciclo, la fecha de pago y la línea (si es el último estado de cuenta)
    conn.execute("SELECT realign_card_closings(%s)", (card_id,))
    if p.date_due is not None and p.date_due > p.closing_date:
        conn.execute("SELECT set_card_due_date(%s, %s, %s)", (*key, p.date_due))
    conn.execute("""
        UPDATE account_credit_card SET credit_limit = %s
         WHERE account_id = %s AND NOT EXISTS (SELECT 1 FROM account_credit_card_statement
                                                WHERE card_account_id = %s AND closing_date > %s)""",
                 (p.credit_limit, card_id, card_id, p.closing_date))
    conn.execute("SELECT post_installment_billing()")

    # El «Detalle plan cuotas»: cada fila, con su compra en PPM; si es tuya, la cuota se divide
    taken: set[int] = set()
    for x in p.installments:
        cid = _currency(conn, x.currency)
        if cid is None:
            continue
        # La cuota del banco con su número real: de antes de PPM, la de adentro más las facturadas antes (0048)
        plan = conn.execute("""
            SELECT pl.plan_id, p.expense_account_id IS NOT NULL, pl.sequence
              FROM account_installment_plan p
              JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
              JOIN account_installment_plan_line pl ON pl.plan_id = p.id
                                                   AND pl.sequence + p.prior_installments = %(seq)s
             WHERE p.card_account_id = %(card)s AND p.currency_id = %(cur)s
               AND p.n_installments + p.prior_installments = %(n)s
               AND NOT (p.id = ANY(%(taken)s))
               -- La cuota entera o lo que quedó de ella tras un pago dirigido. Si la cuota sale de dividir el
               -- precio, el banco puede redondear el céntimo distinto. Con un pago dirigido y el mismo precio,
               -- otro monto es que el banco lo aplicó de otra forma (_as_the_bank)
               AND (%(total)s IN (pl.principal, pl.principal - pl.prepaid)
                    OR (p.installment_amount IS NULL AND p.cancel_move_id IS NULL
                        AND least(abs(%(total)s - pl.principal), abs(%(total)s - pl.principal + pl.prepaid)) <= 0.01)
                    OR (coalesce(p.price, p.principal) = %(price)s AND p.cancel_move_id IS NULL
                        AND EXISTS (SELECT 1 FROM account_installment_prepayment x WHERE x.plan_id = p.id AND x.applied)))
               -- Por la fecha de la compra; una de antes de PPM no la tiene (su fecha es la del saldo
               -- inicial): por el corte en que se factura esa cuota
               AND (abs(m.date - %(date)s) <= %(days)s
                    OR (pl.closing_date = %(closing)s
                        AND EXISTS (SELECT 1 FROM account_move_line o WHERE o.move_id = m.id
                                                                       AND o.account_id = system_account('opening'))))
             ORDER BY least(abs(%(total)s - pl.principal), abs(%(total)s - pl.principal + pl.prepaid)) <= 0.01 DESC,
                      coalesce(p.price, p.principal) = %(price)s DESC, abs(m.date - %(date)s), p.id
             LIMIT 1""", {"seq": x.sequence, "card": card_id, "cur": cid, "n": x.n_installments, "total": x.total,
                          "date": x.date, "days": PLAN_DAYS, "taken": list(taken), "price": x.price,
                          "closing": p.closing_date}).fetchone()
        plan_id, mine, inner = plan if plan else (None, False, None)
        note = None
        if plan_id is not None and inner is not None:
            note = _as_the_bank(conn, card_id, plan_id, inner, p.closing_date, x.total)
            if not _agrees(conn, plan_id, inner, x.total):
                plan_id, note = None, None     # no es esa compra, o no se pudo acomodar: queda a la vista
        if plan_id is not None:
            taken.add(plan_id)
            # Una cuota facturada en un periodo cerrado no se divide: queda la foto y se avisa
            if mine and not conn.execute("""
                    SELECT 1 FROM account_move m JOIN res_users u ON u.id = m.user_id
                     WHERE m.installment_plan_id = %s AND m.installment_sequence = %s AND m.date <= u.lock_date""",
                                         (plan_id, inner)).fetchone():
                conn.execute("SELECT set_installment_detail(%s, %s, %s, %s)",
                             (plan_id, inner, x.capital, x.interest))
        conn.execute("""
            INSERT INTO account_credit_card_statement_installment (card_account_id, closing_date, date, name,
                   currency_id, price, sequence, n_installments, capital, interest, plan_id, prepaid_as)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                     (*key, x.date, x.name, cid, x.price, x.sequence, x.n_installments, x.capital, x.interest, plan_id,
                      note or noted.get((plan_id, x.sequence))))

    # Al final, con las cuotas ya divididas: registrar un cargo revisa el cuadre de todo lo de antes
    _settle_fees(conn, card_id, p, fees)


# --- Los consumos del borde ------------------------------------------------------------------

def _back_to_its_cycle(conn: psycopg.Connection, card_id: int, closing: dt.date) -> None:
    """Al importar otra vez el mismo corte, lo que pasó al ciclo siguiente se vuelve a mirar desde cero."""
    conn.execute("""
        UPDATE account_move m SET card_date = NULL
         WHERE m.card_date = %(closing)s + 1
           AND EXISTS (SELECT 1 FROM account_move_line l WHERE l.move_id = m.id AND l.account_id = %(card)s)""",
                 {"closing": closing, "card": card_id})


def _shift_at_the_edges(conn: psycopg.Connection, card_id: int, p: card_pdf.ParsedStatement) -> None:
    """El banco agrupa por el día en que procesa. Una compra de los últimos días del ciclo que este estado no
    trae pasa al siguiente; una de antes del ciclo que este estado sí trae pasa a este. Su fecha no cambia
    (decisión «Los consumos del borde», opción A, elegida por Dany)."""
    if p.unread:
        return                       # puede estar entre lo que no se pudo leer: queda a la vista
    rec = _reconcile(conn, card_id, p.closing_date)
    missing = [b for b in rec.lines if b.move_id is None and not b.payment and b.amount > 0]
    in_plan = {x for (x,) in conn.execute("SELECT move_id FROM account_installment_plan WHERE card_account_id = %s", (card_id,))}

    def typed_wrong(i: Unmatched) -> bool:      # el banco tiene una casi igual: es esa, con otro monto
        return any(b.currency == i.currency and abs((b.date - i.date).days) <= MATCH_DAYS
                   and abs(b.amount - i.amount) <= i.amount / 10 for b in missing)
    late = [i.move_id for i in rec.unmatched if i.amount > 0 and i.move_id not in in_plan
            and (p.closing_date - i.date).days <= LATE_DAYS and not typed_wrong(i)]
    # En cuotas: la primera cuota sale en el «Detalle plan cuotas»; si ahí no está (ni una que pueda ser ella), pasa
    unknown = [x.date for x in rec.installments if x.move_id is None]
    for move_id, on in conn.execute("""
            SELECT m.id, m.date FROM account_installment_plan p JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
              JOIN account_installment_plan_line pl ON pl.plan_id = p.id AND pl.sequence = 1 AND pl.closing_date = %(closing)s
             WHERE p.card_account_id = %(card)s AND p.cancel_move_id IS NULL AND p.prior_installments = 0
               AND m.date BETWEEN %(closing)s - %(days)s AND %(closing)s
               AND NOT EXISTS (SELECT 1 FROM account_move_line o
                                WHERE o.move_id = m.id AND o.account_id = system_account('opening'))
               AND NOT EXISTS (SELECT 1 FROM account_installment_prepayment x WHERE x.plan_id = p.id)
               AND NOT EXISTS (SELECT 1 FROM account_credit_card_statement_installment s WHERE s.plan_id = p.id)
               AND NOT EXISTS (SELECT 1 FROM account_move b JOIN res_users u ON u.id = b.user_id      -- ya en un mes cerrado
                                WHERE b.installment_plan_id = p.id AND b.date <= u.lock_date)""",
                                    {"closing": p.closing_date, "card": card_id, "days": LATE_DAYS}).fetchall():
        if not any(abs((d - on).days) <= PLAN_DAYS for d in unknown):
            late.append(move_id)
            # Su primera cuota ya no es de este corte: se va y vuelve en el que la factura
            conn.execute("DELETE FROM account_move WHERE installment_plan_id = (SELECT id FROM account_installment_plan"
                         " WHERE move_id = %s)", (move_id,))
    if late:
        conn.execute("UPDATE account_move SET card_date = %s + 1 WHERE id = ANY(%s)", (p.closing_date, late))
    # Al revés: el banco trae una compra de antes de este ciclo que en PPM quedó en el anterior
    for b in missing:
        if b.date < p.date_from and (p.date_from - b.date).days <= LATE_DAYS + MATCH_DAYS:
            conn.execute("""
                UPDATE account_move SET card_date = %(from)s WHERE id = (
                    SELECT m.id FROM account_move m
                      JOIN account_move_line l ON l.move_id = m.id AND l.account_id = %(card)s AND l.credit > 0
                      JOIN res_currency c ON c.id = l.currency_id AND trim(c.name) = %(cur)s
                     WHERE m.state = 'posted' AND m.card_date IS NULL AND m.date < %(from)s
                       AND abs(m.date - %(date)s) <= %(days)s AND -l.amount_currency = %(amount)s
                       AND NOT EXISTS (SELECT 1 FROM account_installment_plan p WHERE p.move_id = m.id)
                       -- salvo que el estado anterior también la traiga: entonces son dos compras
                       AND NOT EXISTS (SELECT 1 FROM account_credit_card_statement_line s
                                        WHERE s.card_account_id = %(card)s AND s.closing_date < %(closing)s
                                          AND s.currency_id = l.currency_id AND s.amount = %(amount)s
                                          AND abs(s.date - m.date) <= %(days)s)
                     ORDER BY abs(m.date - %(date)s), m.id LIMIT 1)""",
                         {"from": p.date_from, "card": card_id, "cur": b.currency, "date": b.date, "days": MATCH_DAYS,
                          "amount": b.amount, "closing": p.closing_date})
    conn.execute("SELECT realign_card_closings(%s)", (card_id,))
    conn.execute("SELECT post_installment_billing()")


# --- La cuota que cobró el banco, tras un pago dirigido -------------------------------------------

CENT = Decimal("0.01")


def _agrees(conn: psycopg.Connection, plan_id: int, sequence: int, total: Decimal) -> bool:
    """Si esa cuota en PPM es la del banco: entera o lo que quedó de ella."""
    return scalar(conn, "SELECT %s IN (principal, principal - prepaid) FROM account_installment_plan_line"
                        " WHERE plan_id = %s AND sequence = %s", (total, plan_id, sequence))


def _as_the_bank(conn: psycopg.Connection, card_id: int, plan_id: int, sequence: int, closing: dt.date,
                 total: Decimal) -> str | None:
    """Deja la cuota como la cobró el banco: reparte de nuevo el pago dirigido si lo aplicó distinto y toma
    su céntimo del redondeo. Lo que no se puede, queda como estaba. Devuelve qué cambió del pago."""
    note = None
    with contextlib.suppress(psycopg.Error, AccountError), conn.transaction():
        note = _replan(conn, card_id, plan_id, sequence, closing, total)
    row = conn.execute("""
        SELECT pl.principal, pl.prepaid, p.installment_amount IS NULL AND sequence < p.n_installments
               AND NOT EXISTS (SELECT 1 FROM account_move b JOIN res_users u ON u.id = b.user_id
                                WHERE b.installment_plan_id = p.id AND b.installment_sequence = pl.sequence
                                  AND b.date <= u.lock_date)
          FROM account_installment_plan_line pl JOIN account_installment_plan p ON p.id = pl.plan_id
         WHERE pl.plan_id = %s AND pl.sequence = %s""", (plan_id, sequence)).fetchone()
    if row is None:
        return note
    principal, prepaid, free = row
    target = min((total, total + prepaid), key=lambda v: abs(v - principal))
    if free and target != principal and abs(target - principal) <= CENT:
        with contextlib.suppress(psycopg.Error), conn.transaction():
            conn.execute("SELECT adopt_installment_cent(%s, %s, %s)", (plan_id, sequence, target))
    return note


def _replan(conn: psycopg.Connection, card_id: int, plan_id: int, sequence: int, closing: dt.date,
            total: Decimal) -> str | None:
    from app.moves.prepay import MODES, split_with_interest
    prepaid = conn.execute("""
        SELECT id, mode, lines FROM account_installment_prepayment WHERE plan_id = %s AND applied ORDER BY id DESC""",
                           (plan_id,)).fetchall()
    lines = {seq: (principal, paid, later) for seq, principal, paid, later in conn.execute("""
        SELECT sequence, principal, prepaid, closing_date > %(closing)s
               -- una cuota que ya trajo otro estado de cuenta no se toca
               AND NOT EXISTS (SELECT 1 FROM account_credit_card_statement s
                                WHERE s.card_account_id = %(card)s AND s.closing_date = l.closing_date)
          FROM account_installment_plan_line l WHERE plan_id = %(plan)s ORDER BY sequence""",
                                                                      {"closing": closing, "card": card_id, "plan": plan_id})}
    principal, paid, _ = lines[sequence]
    if not prepaid or abs(total - (principal - paid)) <= CENT:
        return None                      # sin pagos dirigidos, o el banco lo aplicó como dice PPM
    interest_here = sum((Decimal(j.get("interest") or 0) for _, _, old in prepaid for j in old
                         if j["sequence"] == sequence), ZERO)
    whole = principal + interest_here    # la cuota antes de los pagos
    later = {seq for seq, (_, _, after) in lines.items() if after}

    def again(pid: int, old: list[dict], mode: str, into: set[int]) -> tuple[list[dict], dict[int, Decimal]]:
        """El pago repartido de nuevo en `into`, y cuánto queda de cada una de esas cuotas."""
        moving = [j for j in old if j["sequence"] in into | {sequence}]
        back = {j["sequence"]: Decimal(j["amount"]) + Decimal(j.get("interest") or 0) for j in moving}
        open_ = [(s, lines[s][0] - lines[s][1] + back.get(s, ZERO)) for s in sorted(into)]
        amount = sum((Decimal(j["amount"]) for j in moving), ZERO)
        interest = sum((Decimal(j.get("interest") or 0) for j in moving), ZERO)
        parts = split_with_interest([(s, x) for s, x in open_ if x > 0], amount, interest, mode)
        cut = {s: a + i for s, a, i in parts}
        new = [j for j in old if j not in moving] + [{"sequence": s, "amount": str(a), "interest": str(i)} for s, a, i in parts]
        return new, {s: x - cut.get(s, ZERO) for s, x in open_}

    def save(pid: int, new: list[dict], mode: str) -> None:
        conn.execute("SELECT replan_installment_prepayment(%s, %s, %s)",
                     (pid, Jsonb([{**j, "interest": str(j.get("interest") or 0)} for j in new]), mode))

    if abs(total - whole) <= CENT:       # la cobró entera: cada pago que la tachó pasa a las que siguen
        for pid, mode, old in prepaid:
            if any(j["sequence"] == sequence for j in old):
                new, left = again(pid, old, mode, later)
                save(pid, new, mode)
                for s, x in left.items():
                    lines[s] = (lines[s][0], lines[s][0] - x, True)
        return "full"
    if len(prepaid) == 1:                # ¿lo aplicó de otra de las formas?
        pid, mine, old = prepaid[0]
        if not any(Decimal(j.get("interest") or 0) for j in old):
            for mode in sorted(MODES, key=lambda m: m != mine):
                new, left = again(pid, old, mode, later | {sequence})
                if abs(left[sequence] - total) <= CENT:
                    save(pid, new, mode)
                    return mode
    return None


# --- Los cargos del banco al importar ---------------------------------------------------------

def _fee_category(conn: psycopg.Connection, name: str) -> tuple[int, str] | None:
    """La categoría de un cargo del banco (la misma que usa «Agregar cargo del banco») y su nombre en PPM."""
    upper = name.upper()
    cat, ref = (("Seguros", "Seguro de desgravamen") if "DESGRAVAMEN" in upper
                else ("Comisiones bancarias", "Membresía anual") if "MEMBRES" in upper
                else ("Comisiones bancarias", name))
    row = conn.execute("""
        SELECT a.id FROM account_account a JOIN account_account g ON g.id = a.parent_id
         WHERE a.name = %s AND g.name = 'Gastos financieros' AND a.active""", (cat,)).fetchone()
    if row is None:
        return None
    (category,) = row
    return category, ref


def _settle_fees(conn: psycopg.Connection, card_id: int, p: card_pdf.ParsedStatement,
                 fees: list[tuple[int, card_pdf.ParsedLine]]) -> None:
    """Cada cargo del banco del estado de cuenta, en PPM (decisión «Cargos del banco al importar el estado
    de cuenta», 29-nov): si ya está con ese monto, nada; si hay uno por confirmar, se confirma con el monto
    del banco en la fecha de corte; si no hay ninguno, se registra; si ya hay uno con otro monto, se pregunta.
    Nunca quedan dos."""
    from app import moves
    claimed: set[int] = set()
    for line_id, f in fees:
        found = _fee_category(conn, f.name)
        cid = _currency(conn, f.currency)
        if found is None or cid is None:
            continue
        cat, ref = found
        # Lo confirmado del ciclo en esa categoría, en la tarjeta y en esa moneda
        posted = conn.execute("""
            SELECT m.id, abs(c.amount_currency) FROM account_move m
              JOIN account_move_line c ON c.move_id = m.id AND c.account_id = %(card)s AND c.currency_id = %(cur)s
             WHERE m.state = 'posted' AND m.date BETWEEN %(from)s AND %(closing)s AND NOT (m.id = ANY(%(claimed)s))
               AND EXISTS (SELECT 1 FROM account_move_line k WHERE k.move_id = m.id AND k.account_id = %(cat)s)
             ORDER BY abs(c.amount_currency) = %(amount)s DESC, m.date DESC, m.id""",
                              {"card": card_id, "cur": cid, "from": p.date_from, "closing": p.closing_date,
                               "claimed": list(claimed), "cat": cat, "amount": f.amount}).fetchone()
        if posted is not None:
            claimed.add(posted[0])
            settled = "existing" if posted[1] == f.amount else "differs"
            conn.execute("UPDATE account_credit_card_statement_line SET move_id = %s, settled = %s WHERE id = %s",
                         (posted[0], settled, line_id))
            continue
        # El por confirmar que dejó el cargo que se repite (el día del corte), o uno nuevo
        draft = conn.execute("""
            SELECT m.id FROM account_move m JOIN account_recurring r ON r.id = m.recurring_id AND r.bank_charge
              JOIN account_move_line c ON c.move_id = m.id AND c.account_id = %(card)s AND c.currency_id = %(cur)s
             WHERE m.state = 'draft' AND m.date BETWEEN %(from)s AND %(closing)s + 7 AND NOT (m.id = ANY(%(claimed)s))
               AND EXISTS (SELECT 1 FROM account_move_line k WHERE k.move_id = m.id AND k.account_id = %(cat)s)
             ORDER BY abs(m.date - %(closing)s), m.id LIMIT 1""",
                             {"card": card_id, "cur": cid, "from": p.date_from, "closing": p.closing_date,
                              "claimed": list(claimed), "cat": cat}).fetchone()
        base = scalar(conn, "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")
        try:
            with conn.transaction():
                if draft is not None:
                    move_id = draft[0]
                    old_ref = scalar(conn, "SELECT ref FROM account_move WHERE id = %s", (move_id,))
                    m = moves.MoveInput(kind="expense", account_id=card_id, amount=f.amount, date=p.closing_date,
                                        ref=old_ref, pending=True, currency=None if f.currency == base else f.currency,
                                        splits=[moves.Split(cat, f.amount)])
                    _rewrite(conn, move_id, m)
                    # Confirmarlo aparte: así la plantilla del cargo toma el monto del banco para el próximo
                    conn.execute("UPDATE account_move SET state = 'posted' WHERE id = %s", (move_id,))
                    settled = "confirmed"
                else:
                    m = moves.MoveInput(kind="expense", account_id=card_id, amount=f.amount, date=p.closing_date,
                                        ref=ref, currency=None if f.currency == base else f.currency,
                                        splits=[moves.Split(cat, f.amount)])
                    move_id = moves._create(conn, m)
                    settled = "created"
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except (psycopg.Error, AccountError):
            move_id, settled = None, "locked"     # en un periodo cerrado: queda para registrarlo a mano
        # SET CONSTRAINTS dura toda la transacción: sin volver a diferirlas, el siguiente cargo se revisaría
        # antes de tener sus apuntes (y quedaría como si cayera en un periodo cerrado)
        conn.execute("SET CONSTRAINTS ALL DEFERRED")
        if move_id is not None:
            claimed.add(move_id)
        conn.execute("UPDATE account_credit_card_statement_line SET move_id = %s, settled = %s WHERE id = %s",
                     (move_id, settled, line_id))


def _rewrite(conn: psycopg.Connection, move_id: int, m) -> None:
    """Los apuntes de un movimiento con otro monto (como Editar, dentro de esta transacción)."""
    from app import moves
    before = moves._pairs(conn, move_id)
    on, state = moves._state(conn, m)
    default_ref, lines = moves._build(conn, m, on, move_id)
    conn.execute("DELETE FROM account_move_line WHERE move_id = %s", (move_id,))
    conn.execute("UPDATE account_move SET date = %s, ref = %s, state = %s WHERE id = %s",
                 (on, (m.ref or "").strip() or default_ref, state, move_id))
    moves._write(conn, move_id, lines)
    moves.reconcile(conn, before | moves._pairs(conn, move_id))


def settle_fee(user_id: int, card_id: int, closing: dt.date, line_id: int, use_bank: bool) -> None:
    """«Cambiarlo» (el cargo que ya tenías pasa al monto del banco y se omite el por confirmar de ese
    cargo en el ciclo) o «Dejarlo así»."""
    from app import moves
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        row = conn.execute("""
            SELECT l.move_id, l.amount, trim(c.name), s.date_from
              FROM account_credit_card_statement_line l JOIN res_currency c ON c.id = l.currency_id
              JOIN account_credit_card_statement s ON s.card_account_id = l.card_account_id AND s.closing_date = l.closing_date
             WHERE l.id = %s AND l.card_account_id = %s AND l.closing_date = %s AND l.settled = 'differs'""",
                           (line_id, card_id, closing)).fetchone()
        if row is None:
            raise AccountError(404, "No encontramos ese cargo del banco")
        move_id, amount, cur, date_from = row
        if not use_bank:
            conn.execute("UPDATE account_credit_card_statement_line SET settled = 'kept' WHERE id = %s", (line_id,))
            return
        head = conn.execute("""
            SELECT m.date, m.ref, k.account_id FROM account_move m
              JOIN account_move_line k ON k.move_id = m.id JOIN account_account a ON a.id = k.account_id
             WHERE m.id = %s AND a.account_type = 'expense' LIMIT 1""", (move_id,)).fetchone()
        if head is None:
            raise AccountError(404, "No encontramos ese movimiento")
        on, ref, cat = head
        base = scalar(conn, "SELECT trim(c.name) FROM res_users u JOIN res_currency c ON c.id = u.currency_id")
        m = moves.MoveInput(kind="expense", account_id=card_id, amount=amount, date=on, ref=ref,
                            currency=None if cur == base else cur, splits=[moves.Split(cat, amount)])
        try:
            with conn.transaction():
                _rewrite(conn, move_id, m)
                # El por confirmar de ese mismo cargo en el ciclo ya no hace falta
                conn.execute("""
                    DELETE FROM account_move m USING account_recurring r
                     WHERE r.id = m.recurring_id AND r.bank_charge AND m.state = 'draft'
                       AND m.date BETWEEN %(from)s AND %(closing)s + 7
                       AND EXISTS (SELECT 1 FROM account_move_line c WHERE c.move_id = m.id AND c.account_id = %(card)s)
                       AND EXISTS (SELECT 1 FROM account_move_line k WHERE k.move_id = m.id AND k.account_id = %(cat)s)""",
                             {"from": date_from, "closing": closing, "card": card_id, "cat": cat})
                conn.execute("UPDATE account_credit_card_statement_line SET settled = 'existing' WHERE id = %s", (line_id,))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except psycopg.Error as e:
            raise _translate(e) from None


# --- La conciliación --------------------------------------------------------------------------

@dataclass(frozen=True)
class StatementLine:
    date: dt.date
    name: str
    amount: Decimal              # + cargo, − abono
    currency: str
    move_id: int | None = None   # su par en PPM
    payment: bool = False        # un pago (BBVA lo marca): no entra en el subtotal


@dataclass(frozen=True)
class Unmatched:
    move_id: int
    date: dt.date
    ref: str
    amount: Decimal
    currency: str


@dataclass(frozen=True)
class StatementCurrency:
    currency: str
    subtotal: Decimal            # lo que PPM espera en el subtotal del banco: consumos (y, si el banco
                                 # arrastra la deuda anterior, + previous − paid)
    bank_subtotal: Decimal | None
    bank_billed: Decimal | None
    bank_installments: Decimal | None
    read: Decimal                # la suma de los movimientos que se leyeron del PDF (con lo que debías antes)
    consumed: Decimal = ZERO     # compras y cuotas del ciclo según PPM (sin cargos del banco)
    # Si el subtotal del banco arrastra lo que debías antes (el BCP): cuánto debías y cuánto pagaste en
    # PPM en el ciclo, en esta moneda. previous es None si no se sabe (el subtotal es solo de consumos)
    previous: Decimal | None = None
    paid: Decimal = ZERO
    previous_ppm: Decimal | None = None   # el total facturado del estado anterior en PPM, para comparar
    total: StatementTotal | None = None  # el total facturado: PPM contra el banco, con su desglose


@dataclass(frozen=True)
class StatementTotal:
    """El total facturado de una moneda: debías al empezar + compras y cuotas + cargos del banco − pagos,
    en PPM (lo que la tarjeta tenía por pagar en la fecha de corte) y en el banco (su pago total, con el
    saldo anterior, las compras, los cargos y los pagos del PDF). Decisión «Conciliación del total
    facturado», 29-nov."""
    ppm: Decimal
    bank: Decimal
    previous: Decimal            # PPM: debías al empezar el ciclo (con tu saldo inicial, aunque tenga fecha en el ciclo)
    purchases: Decimal
    fees: Decimal
    paid: Decimal                # positivo: lo que pagaste
    bank_previous: Decimal | None   # None: no se sabe (un estado del BCP viejo sin el SALDO ANTERIOR)
    bank_purchases: Decimal
    bank_fees: Decimal
    bank_paid: Decimal
    # Si la diferencia está en lo que debías y sale de tu saldo inicial: a cuánto corregirlo
    opening_fix: Decimal | None = None
    from_cycle: dt.date | None = None   # si sale de un ciclo anterior en PPM: su corte
    from_statement: bool = False        # …y si ese ciclo tiene su estado de cuenta importado


@dataclass(frozen=True)
class StatementFee:
    name: str
    amount: Decimal
    currency: str
    id: int = 0
    # Qué hizo PPM con él al importar (0046): confirmed, created, existing, differs, kept o locked; y su
    # movimiento, con su nota, su fecha y lo que tiene en PPM (si es distinto, se pregunta)
    settled: str | None = None
    move_id: int | None = None
    ref: str | None = None
    date: dt.date | None = None
    ppm_amount: Decimal | None = None


@dataclass(frozen=True)
class StatementInstallment:
    date: dt.date
    name: str
    currency: str
    price: Decimal
    sequence: int
    n_installments: int
    capital: Decimal
    interest: Decimal
    move_id: int | None          # su compra en PPM
    mine: bool                   # tuya: la cuota se dividió en capital e interés
    id: int = 0                  # la fila del «Detalle plan cuotas»
    differs: InstallmentGuess | None = None   # sin par: una compra tuya que casi es, con otra cuota
    not_split: bool = False      # tuya, pero en un periodo cerrado: no se dividió en capital e interés


@dataclass(frozen=True)
class _BankInstallment:
    """Una fila del «Detalle plan cuotas» guardada, con lo que PPM sabe de su compra."""
    date: dt.date
    name: str
    currency: str
    price: Decimal
    sequence: int
    n_installments: int
    capital: Decimal
    interest: Decimal
    move_id: int | None
    mine: bool
    id: int
    currency_id: int
    rejected: list[int]          # compras que la persona dijo que no son esta cuota
    plan_id: int | None          # la compra con la que ya cuadra
    not_split: bool = False
    prepaid_as: str | None = None   # qué se acomodó de su pago dirigido al importar
    ref: str | None = None          # el nombre de la compra en PPM

    def shown(self, differs: InstallmentGuess | None) -> StatementInstallment:
        return StatementInstallment(self.date, self.name, self.currency, self.price, self.sequence, self.n_installments,
                                    self.capital, self.interest, self.move_id, self.mine, id=self.id,
                                    differs=differs, not_split=self.not_split)


_BANK_INSTALLMENT_SQL = """
    SELECT s.date, s.name, trim(c.name) AS currency, s.price, s.sequence, s.n_installments, s.capital, s.interest,
           p.move_id, coalesce(p.expense_account_id IS NOT NULL, false) AS mine, s.id, s.currency_id,
           s.rejected_plan_ids AS rejected, s.plan_id,
           coalesce(p.expense_account_id IS NOT NULL AND pl.interest IS NULL AND s.interest > 0, false) AS not_split,
           s.prepaid_as, (SELECT m.ref FROM account_move m WHERE m.id = p.move_id) AS ref
      FROM account_credit_card_statement_installment s
      JOIN res_currency c ON c.id = s.currency_id
      LEFT JOIN account_installment_plan p ON p.id = s.plan_id
      LEFT JOIN account_installment_plan_line pl ON pl.plan_id = s.plan_id
                                                AND pl.sequence = s.sequence - p.prior_installments"""


@dataclass(frozen=True)
class InstallmentGuess:
    """Una compra tuya que sería esta cuota del banco si no fuera por el monto de la cuota."""
    plan_id: int
    move_id: int
    ref: str
    each: Decimal                # la cuota en PPM


@dataclass(frozen=True)
class Reconciliation:
    closing_date: dt.date
    date_from: dt.date
    date_due: dt.date | None
    filename: str | None
    credit_limit: Decimal
    limit_currency: str
    used: Decimal                # foto: línea utilizada
    available: Decimal           # foto: crédito disponible
    currencies: list[StatementCurrency]
    fees: list[StatementFee]     # cargos del banco del estado de cuenta
    bank_charges: Decimal        # cargos del banco del ciclo en PPM (en la moneda de la línea)
    installments: list[StatementInstallment]
    explanations: list[str] = field(default_factory=list)
    lines: list[StatementLine] = field(default_factory=list)
    unmatched: list[Unmatched] = field(default_factory=list)   # de PPM, sin par en el banco
    unread: list[str] = field(default_factory=list)            # del PDF, no se pudieron leer
    deferred: list[Unmatched] = field(default_factory=list)    # de los últimos días: el banco las cobra en el siguiente


def _money(v: Decimal, symbol: str) -> str:
    return f"{symbol} {abs(v):,.2f}"


_MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic")


def _short(d: dt.date) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]}"


@dataclass(frozen=True)
class _Item:
    move_id: int
    date: dt.date
    ref: str
    amount: Decimal
    currency: str
    closing: dt.date | None      # cuota: su corte
    payment: bool = False


def _total(c: StatementCurrency, bank: tuple, carries: bool, billed_ppm: dict[str, Decimal],
           charges: dict[str, Decimal], paid: dict[str, Decimal], lines: list[StatementLine], payments: set[int],
           fees: list[StatementFee], earlier: set[str], openings: dict[str, Decimal], date_from: dt.date,
           before_imported: bool) -> StatementTotal | None:
    """El total facturado de PPM contra el del banco, con las cuatro partes de cada uno."""
    _sub, billed, bank_prev, prev_ppm = bank
    cur = c.currency
    if billed is None or cur not in billed_ppm:
        return None
    ppm = _cents(billed_ppm[cur])
    purchases, fee, pay = c.consumed, _cents(charges[cur]), _cents(paid[cur])
    mine = [x for x in lines if x.currency == cur]
    if carries:
        # El BCP no marca sus pagos: son los abonos que emparejan con un pago tuyo o que dicen «PAGO»
        is_pay = [x for x in mine if x.amount < 0 and ((x.move_id in payments) if x.move_id is not None
                                                        else x.name.upper().startswith("PAGO"))]
    else:
        is_pay = [x for x in mine if x.payment]
    taken = {id(x) for x in is_pay}
    bank_paid = -sum((x.amount for x in is_pay), ZERO)
    bank_purchases = sum((x.amount for x in mine if id(x) not in taken and not x.payment), ZERO)
    bank_fees = sum((f.amount for f in fees if f.currency == cur), ZERO)
    if bank_prev is None:
        # Un estado importado antes de que se leyera: el BCP, del estado anterior en PPM; el BBVA y el
        # Interbank, de lo que imprime (su pago total menos el resto)
        bank_prev = prev_ppm if carries else billed - bank_purchases - bank_fees + bank_paid
    previous = ppm - purchases - fee + pay
    fix = cycle = None
    if bank_prev is not None and previous != bank_prev:
        if cur not in earlier and cur in openings:
            fix = openings[cur] - (previous - bank_prev)
        elif cur in earlier:
            cycle = date_from - dt.timedelta(days=1)
    return StatementTotal(ppm, billed, previous, purchases, fee, pay, bank_prev, _cents(bank_purchases),
                          _cents(bank_fees), _cents(bank_paid), fix, cycle, before_imported if cycle else False)


def _match(bank: list[StatementLine], items: list[_Item]) -> tuple[list[StatementLine], list[_Item]]:
    """Empareja por monto exacto, moneda y fecha ±2 días (la cuota, por su compra o por su corte)."""
    free = list(items)
    out = []
    for b in sorted(bank, key=lambda x: x.date):
        best = None
        for i in free:
            if i.currency != b.currency or abs(i.amount) != abs(b.amount):
                continue
            gap = min(abs((i.date - b.date).days), abs((i.closing - b.date).days) if i.closing else 999)
            if gap <= MATCH_DAYS and (best is None or gap < best[0]):
                best = (gap, i)
        if best:
            free.remove(best[1])
            out.append(StatementLine(b.date, b.name, b.amount, b.currency, best[1].move_id, b.payment))
        else:
            out.append(b)
    return out, free


def reconciliation(user_id: int, card_id: int, closing: dt.date) -> Reconciliation:
    with user_transaction(user_id) as conn:
        return _reconcile(conn, card_id, closing)


def _reconcile(conn: psycopg.Connection, card_id: int, closing: dt.date) -> Reconciliation:
    from app import cards
    limit_cur_id, limit_cur, _ = _card(conn, card_id)
    st = conn.execute("""
        SELECT date_from, date_due, filename, credit_limit, bank_used, bank_available, unread
          FROM account_credit_card_statement WHERE card_account_id = %s AND closing_date = %s""",
                      (card_id, closing)).fetchone()
    if st is None:
        raise AccountError(404, "Ese corte no tiene estado de cuenta importado")
    date_from, date_due, filename, limit, used, available, unread = st
    last = scalar(conn, "SELECT card_last_closing(%s, user_today())", (card_id,))
    nxt = scalar(conn, "SELECT card_closing_for(%s, %s + 1)", (card_id, last))
    cycles = cards._cycles(conn, card_id, last, nxt, {})
    cycle = next((c for c in cycles if c.closing_date == closing), None)
    # Por moneda, lo que dice el banco y el total facturado del estado anterior en PPM (el de justo
    # antes de este ciclo), que es lo que el BCP arrastra como «SALDO ANTERIOR»
    bank_cur = conn.execute("""
        SELECT trim(c.name), sc.bank_subtotal, sc.bank_billed, sc.bank_installments, sc.bank_previous,
               (SELECT p.bank_billed FROM account_credit_card_statement_currency p
                 WHERE p.card_account_id = sc.card_account_id AND p.currency_id = sc.currency_id
                   AND p.closing_date = %(from)s - 1),
               sc.subtotal_carries
          FROM account_credit_card_statement_currency sc JOIN res_currency c ON c.id = sc.currency_id
         WHERE sc.card_account_id = %(card)s AND sc.closing_date = %(closing)s
         ORDER BY sc.currency_id <> %(cur)s, c.name""",
                            {"card": card_id, "closing": closing, "cur": limit_cur_id, "from": date_from}).fetchall()
    # Un estado del BCP importado antes de que se leyera el SALDO ANTERIOR: su subtotal igual lo arrastra
    carries_by_bank = scalar(conn, """SELECT EXISTS (SELECT 1 FROM account_credit_card cc JOIN res_bank b ON b.id = cc.bank_id
                                                      WHERE cc.account_id = %s AND b.name = 'BCP')""", (card_id,))
    # El total facturado según PPM: lo que la tarjeta tenía por pagar en la fecha de corte (sin las
    # cuotas de cortes futuros ni lo de después), por moneda
    billed_ppm = dict(conn.execute("""
        SELECT trim(c.name), s.to_pay FROM credit_card_status(%s) s JOIN res_currency c ON c.id = s.currency_id
         WHERE s.account_id = %s""", (closing, card_id)).fetchall())
    # Lo que debías al empezar sale de tu saldo inicial si antes del ciclo no hay nada más en PPM
    earlier = {cur for (cur,) in conn.execute("""
        SELECT DISTINCT trim(c.name) FROM account_move_line l
          JOIN account_move m ON m.id = l.move_id AND m.state = 'posted'
          JOIN res_currency c ON c.id = l.currency_id
         WHERE l.account_id = %s AND m.date < %s
           AND NOT EXISTS (SELECT 1 FROM account_move_line x
                            WHERE x.move_id = m.id AND x.account_id = system_account('opening'))""",
                                              (card_id, date_from))}
    openings = {o.currency: o.amount for o in rows_as(conn, cards.CardOpening, cards._OPENINGS_SQL, (card_id,))}
    before_imported = conn.execute("""SELECT 1 FROM account_credit_card_statement
                                       WHERE card_account_id = %s AND closing_date = %s""",
                                   (card_id, date_from - dt.timedelta(days=1))).fetchone() is not None
    before = next((c for c in cycles if c.closing_date == date_from - dt.timedelta(days=1)), None)
    rows = conn.execute("""
        SELECT l.date, l.name, l.amount, trim(c.name), l.kind, l.id, l.settled, l.move_id, m.ref, m.date,
               (SELECT abs(x.amount_currency) FROM account_move_line x
                 WHERE x.move_id = m.id AND x.account_id = l.card_account_id LIMIT 1)
          FROM account_credit_card_statement_line l
          JOIN res_currency c ON c.id = l.currency_id
          LEFT JOIN account_move m ON m.id = l.move_id
         WHERE l.card_account_id = %s AND l.closing_date = %s ORDER BY l.date, l.id""", (card_id, closing)).fetchall()
    deferred = rows_as(conn, Unmatched, """
        SELECT m.id AS move_id, m.date, coalesce(m.ref, 'Compra') AS ref, -l.amount_currency AS amount, trim(c.name) AS currency
          FROM account_move m JOIN account_move_line l ON l.move_id = m.id AND l.account_id = %(card)s AND l.credit > 0
          JOIN res_currency c ON c.id = l.currency_id
         WHERE m.card_date = %(closing)s + 1 AND m.state = 'posted' ORDER BY m.date, m.id""",
                       {"card": card_id, "closing": closing})
    saved = rows_as(conn, _BankInstallment, _BANK_INSTALLMENT_SQL
                    + " WHERE s.card_account_id = %s AND s.closing_date = %s ORDER BY s.id", (card_id, closing))
    taken: set[int] = {b.plan_id for b in saved if b.plan_id is not None}
    plans = []
    for b in saved:
        guess = None if b.plan_id is not None else _guess(conn, card_id, b, taken)
        if guess is not None:
            taken.add(guess.plan_id)
        plans.append(b.shown(guess))

    fees = [StatementFee(n, a, c, *rest) for _, n, a, c, k, *rest in rows if k == "fee"]
    bank_lines = [StatementLine(d, n, a, c, payment=k == "payment") for d, n, a, c, k, *_ in rows if k != "fee"]

    # Lo que dice PPM del ciclo: compras y cuotas (consumos), pagos y cargos del banco, por moneda
    consumed: dict[str, Decimal] = defaultdict(lambda: ZERO)
    paid: dict[str, Decimal] = defaultdict(lambda: ZERO)
    charges: dict[str, Decimal] = defaultdict(lambda: ZERO)
    items: list[_Item] = []
    for i in (cycle.items if cycle else []):
        # Tu saldo inicial no es un consumo del ciclo; la cuota de una compra de antes de PPM, sí
        if not i.posted or (i.kind == "opening" and i.sequence is None):
            continue
        if i.kind == "payment":
            paid[i.currency] -= i.amount          # el pago baja la deuda: viene en negativo
        else:
            (charges if i.bank else consumed)[i.currency] += i.amount
        if not i.bank:
            items.append(_Item(i.move_id, i.date, i.ref, i.amount, i.currency,
                               closing if i.sequence is not None else None, i.kind == "payment"))
    read: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for b in bank_lines:
        if not b.payment:
            read[b.currency] += b.amount
    currencies = []
    carrying: dict[str, bool] = {}
    for cur, sub, billed, inst, bank_prev, prev_ppm, flagged in bank_cur:
        # El subtotal del BCP es deuda anterior + consumos − pagos (decisión «Conciliación con la deuda
        # anterior», 29-nov): lo que debías sale del PDF o, si no se leyó, del estado anterior en PPM. El
        # BBVA y el Interbank informan el saldo anterior, pero su subtotal no lo arrastra
        carries = carrying[cur] = flagged or (carries_by_bank and sub is not None)
        prev = (bank_prev if bank_prev is not None else prev_ppm) if carries else None
        expected = consumed[cur] + prev - paid[cur] if prev is not None else consumed[cur]
        read_total = read[cur] + (prev if carries and prev is not None else ZERO)
        currencies.append(StatementCurrency(cur, _cents(expected), sub, billed, inst, read_total,
                                            _cents(consumed[cur]), prev, _cents(paid[cur]) if carries else ZERO,
                                            prev_ppm if carries else None))
    unknown = {cur for cur, sub, _b, _i, bank_prev, prev_ppm, _f in bank_cur
               if sub is not None and bank_prev is None and carrying[cur] and prev_ppm is None}
    lines, free = _match(bank_lines, items)
    payments = {i.move_id for i in items if i.payment}
    bank_info = {cur: (sub, billed, bank_prev, prev_ppm) for cur, sub, billed, _i, bank_prev, prev_ppm, _f in bank_cur}
    currencies = [replace(c, total=_total(c, bank_info[c.currency], carrying[c.currency], billed_ppm, charges, paid,
                                          lines, payments, fees, earlier, openings, date_from, before_imported))
                  for c in currencies]
    unmatched = [Unmatched(i.move_id, i.date, i.ref, i.amount, i.currency) for i in free]
    # Los pagos cerca del corte: en PPM en un ciclo y en el banco en el otro (solo cuentan si el subtotal
    # del banco resta los pagos)
    near = _near_closing(closing, date_from, lines, free, before.items if before else [])
    # Lo que explica una diferencia del subtotal: sin los pagos del banco (si los marca) ni los de PPM
    explain = _explain(currencies, [x for x in lines if not x.payment],
                       [Unmatched(i.move_id, i.date, i.ref, i.amount, i.currency) for i in free
                        if not (i.payment and any(b.payment for b in bank_lines))],
                       fees, charges, unread, near, unknown)
    explain.extend(_prepaid_text(b) for b in saved if b.prepaid_as is not None)
    # Las cuotas en un periodo cerrado (not_split) las explica la app, con el nombre en negrita y la cuota en pastilla
    return Reconciliation(closing, date_from, date_due, filename, limit, limit_cur, used, available, currencies,
                          fees, _cents(charges[limit_cur]), plans, explain, lines, unmatched, unread, deferred)


_PREPAID_AS = {"next": "adelantó las próximas cuotas", "fewer": "quitó cuotas del final",
               "smaller": "achicó las cuotas que quedaban"}


def _prepaid_text(b: _BankInstallment) -> str:
    """Lo que PPM acomodó de un pago dirigido al importar, con las palabras de la gente."""
    name = f"«{b.ref or b.name}»"
    if b.prepaid_as == "full":
        return (f"El banco cobró entera la cuota {b.sequence} de {b.n_installments} de {name}: tu pago dirigido pasó a las "
                "cuotas que siguen.")
    return (f"El banco aplicó tu pago dirigido de {name} de otra forma: {_PREPAID_AS[b.prepaid_as or 'next']}. "
            "Ya lo dejamos igual en PPM.")


def _guess(conn: psycopg.Connection, card_id: int, b: _BankInstallment, taken: set[int]) -> InstallmentGuess | None:
    """Una cuota del banco sin par: la compra tuya en cuotas que lo sería salvo por el monto de la
    cuota (misma tarjeta, moneda y número de cuotas, fecha a 3 días o menos, sin cancelar)."""
    return row_as(conn, InstallmentGuess, """
        SELECT p.id AS plan_id, p.move_id, m.ref, pl.principal AS each
          FROM account_installment_plan p
          JOIN account_move m ON m.id = p.move_id AND m.state = 'posted'
          JOIN account_installment_plan_line pl ON pl.plan_id = p.id AND pl.sequence + p.prior_installments = %(seq)s
         WHERE p.card_account_id = %(card)s AND p.currency_id = %(cur)s
           AND p.n_installments + p.prior_installments = %(n)s
           AND p.expense_account_id IS NOT NULL AND p.cancel_move_id IS NULL
           AND NOT EXISTS (SELECT 1 FROM account_installment_prepayment x WHERE x.plan_id = p.id)
           AND abs(m.date - %(date)s) <= %(days)s AND pl.principal <> %(total)s
           AND NOT (p.id = ANY(%(skip)s))
         ORDER BY coalesce(p.price, p.principal) = %(price)s DESC, abs(m.date - %(date)s), p.id
         LIMIT 1""", {"seq": b.sequence, "card": card_id, "cur": b.currency_id, "n": b.n_installments,
                      "date": b.date, "days": PLAN_DAYS, "total": b.capital + b.interest, "price": b.price,
                      "skip": list(taken | set(b.rejected))})


def use_bank_installment(user_id: int, card_id: int, closing: dt.date, row_id: int) -> None:
    """«Usar la del banco»: la compra pasa a la cuota del estado de cuenta y esta cuota se divide en
    capital e interés."""
    with user_transaction(user_id) as conn:
        _card(conn, card_id)
        r = row_as(conn, _BankInstallment, _BANK_INSTALLMENT_SQL
                   + " WHERE s.id = %s AND s.card_account_id = %s AND s.closing_date = %s", (row_id, card_id, closing))
        if r is None:
            raise AccountError(404, "No encontramos esa cuota del estado de cuenta")
        if r.plan_id is not None:
            raise AccountError(400, "Esa cuota ya cuadra con su compra")
        taken = {x for (x,) in conn.execute(
            "SELECT plan_id FROM account_credit_card_statement_installment WHERE card_account_id = %s"
            " AND closing_date = %s AND plan_id IS NOT NULL", (card_id, closing))}
        guess = _guess(conn, card_id, r, taken)
        if guess is None:
            raise AccountError(400, "No encontramos una compra tuya para esa cuota")
        try:
            with conn.transaction():
                conn.execute("SELECT set_installment_amount(%s, %s)", (guess.plan_id, r.capital + r.interest))
                conn.execute("SELECT set_installment_detail(%s, %s, %s, %s)",
                             (guess.plan_id, r.sequence, r.capital, r.interest))
                conn.execute("UPDATE account_credit_card_statement_installment SET plan_id = %s WHERE id = %s",
                             (guess.plan_id, row_id))
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except psycopg.Error as e:
            raise _translate(e) from None


def reject_installment_guess(user_id: int, card_id: int, closing: dt.date, row_id: int, plan_id: int) -> None:
    """«No es esta compra»: esa cuota del banco no se vuelve a proponer con esa compra."""
    with user_transaction(user_id) as conn:
        done = conn.execute("""
            UPDATE account_credit_card_statement_installment
               SET rejected_plan_ids = array_append(rejected_plan_ids, %s)
             WHERE id = %s AND card_account_id = %s AND closing_date = %s AND plan_id IS NULL
               AND NOT (%s = ANY(rejected_plan_ids))""", (plan_id, row_id, card_id, closing, plan_id)).rowcount
        if not done:
            raise AccountError(404, "No encontramos esa cuota del estado de cuenta")


@dataclass(frozen=True)
class _Near:
    """Un pago cerca del corte: en PPM en este ciclo y en el banco en el siguiente (out), o al revés (in)."""
    currency: str
    amount: Decimal              # como lo cuenta el ciclo: el pago en negativo
    date: dt.date
    out: bool


def _near_closing(closing: dt.date, date_from: dt.date, lines: list[StatementLine], free: list[_Item],
                  before: list) -> list[_Near]:
    out = [_Near(i.currency, i.amount, i.date, True) for i in free
           if i.payment and (closing - i.date).days <= MATCH_DAYS]
    prev = [i for i in before if i.posted and i.kind == "payment" and (date_from - i.date).days <= MATCH_DAYS + 1]
    for b in lines:
        if b.move_id is not None or b.amount >= 0 or (b.date - date_from).days > MATCH_DAYS:
            continue
        twin = next((i for i in prev if i.currency == b.currency and abs(i.amount) == abs(b.amount)), None)
        if twin is not None:
            prev.remove(twin)
            out.append(_Near(b.currency, b.amount, twin.date, False))
    return out


def _paid_text(c: StatementCurrency, s: str) -> str:
    """Cómo quedó lo que debías del estado anterior con lo que pagaste en el ciclo."""
    d, p = c.previous, c.paid
    if d is None:
        return ""
    if d < 0:
        return (f" Tenías {_money(d, s)} a favor del estado anterior: el banco los aplicó contra tus consumos."
                + (f" Además pagaste {_money(p, s)}." if p else ""))
    if d == 0:
        return (f" Pagaste {_money(p, s)} sin deber nada del estado anterior: el banco lo aplicó a favor contra tus consumos."
                if p > 0 else "")
    if p > d:
        return (f" Pagaste {_money(p, s)} y debías {_money(d, s)} del estado anterior: el banco aplicó "
                f"{_money(p - d, s)} a favor contra tus consumos.")
    if p == d:
        return f" Pagaste {_money(p, s)}, justo lo que debías del estado anterior."
    if p > 0:
        return (f" Pagaste {_money(p, s)} de los {_money(d, s)} que debías del estado anterior: los "
                f"{_money(d - p, s)} que faltaban pasan a este estado.")
    return f" No hay pagos en este ciclo: los {_money(d, s)} que debías del estado anterior pasan a este estado."


def _total_text(t: StatementTotal, s: str, fees: list[StatementFee]) -> list[str]:
    """«Total facturado»: si cuadra, y si no, en qué parte está la diferencia (decisión «Conciliación del
    total facturado», boceto Caso28)."""
    gap = t.ppm - t.bank
    if gap == 0:
        return [f"Total facturado en {s}: cuadra al céntimo."]
    out = [f"Total facturado en {s}: " + (f"PPM tiene {_money(gap, s)} más que el banco." if gap > 0
                                         else f"el banco cobra {_money(gap, s)} más que PPM.")]
    rest = gap
    if t.bank_previous is not None and t.previous != t.bank_previous:
        d = t.previous - t.bank_previous
        rest -= d
        if t.from_cycle is not None:
            out[0] += (f" Lo que debías al empezar este ciclo en PPM ({_money(t.previous, s)}) no es el saldo anterior "
                       f"del banco ({_money(t.bank_previous, s)}): la diferencia viene del ciclo del {_short(t.from_cycle)}.")
        else:
            out[0] += (f" Lo que debías al empezar en PPM ({_money(t.previous, s)}) no es el saldo anterior del banco "
                       f"({_money(t.bank_previous, s)}).")
        same = next((f for f in fees if f.amount == d), None) if d > 0 else None
        if same is not None:
            out.append("Son justo los intereses y gastos del periodo anterior que cobra este estado: puede que ya "
                       "estuvieran sumados en lo que debías al empezar." if same.name.lower().startswith("intereses")
                       else f"Es justo «{same.name}» que cobra este estado: puede que ya estuviera sumado en lo que "
                            "debías al empezar.")
    pays = t.bank_paid - t.paid               # pagaste menos en PPM: PPM tiene más
    if pays:
        rest -= pays
        out.append(f"En PPM pagaste {_money(t.paid, s)} en este ciclo y el banco recibió {_money(t.bank_paid, s)}: "
                   f"revisa si {'falta' if pays > 0 else 'sobra'} un pago en PPM.")
    if rest:
        where = [w for w, d in (("el subtotal", t.purchases - t.bank_purchases),
                                ("los cargos del banco", t.fees - t.bank_fees)) if d]
        out.append(("Es la misma diferencia que hay en " if rest == gap
                    else f"Los otros {_money(rest, s)} son la diferencia que hay en ")
                   + (" y en ".join(where) if where else "el subtotal") + ": mírala en esas líneas.")
    return out


def _explain(currencies: list[StatementCurrency], lines: list[StatementLine], unmatched: list[Unmatched],
             fees: list[StatementFee], charges: dict[str, Decimal], unread: list[str],
             near: list[_Near] | None = None, unknown: set[str] | None = None) -> list[str]:
    """La lectura del PDF y de dónde sale cada diferencia del subtotal y de los cargos del banco."""
    sym = {"PEN": "S/", "USD": "US$"}
    near, unknown = near or [], unknown or set()
    out: list[str] = []
    for c in currencies:
        if c.total is not None:
            out.extend(_total_text(c.total, sym.get(c.currency, c.currency), [f for f in fees if f.currency == c.currency]))
    for c in currencies:
        s = sym.get(c.currency, c.currency)
        if c.bank_subtotal is not None and c.read != c.bank_subtotal and c.currency not in unknown:
            out.append(f"Lectura en {s}: los movimientos leídos suman {_money(c.read, s)} y el subtotal del banco "
                       f"es {_money(c.bank_subtotal, s)}."
                       + (" Revisa las líneas que no se pudieron leer." if unread else ""))
    for c in currencies:
        if c.bank_subtotal is None:
            continue
        s = sym.get(c.currency, c.currency)
        if c.currency in unknown:
            out.append(f"Subtotal en {s}: el banco suma lo que debías del estado anterior y no sabemos cuánto era. "
                       "Vuelve a importar el PDF para leerlo.")
            continue
        gap = c.bank_subtotal - c.subtotal
        paid = _paid_text(c, s)
        if gap == 0:
            out.append(f"Subtotal en {s}: cuadra al céntimo.{paid}")
            continue
        here = [n for n in near if n.currency == c.currency] if c.previous is not None else []
        near_out = sum((n.amount for n in here if n.out), ZERO)
        near_in = sum((n.amount for n in here if not n.out), ZERO)
        missing = sum((x.amount for x in lines if x.currency == c.currency and x.move_id is None), ZERO) - near_in
        extra = sum((x.amount for x in unmatched if x.currency == c.currency), ZERO) - near_out
        parts = [f"el pago de {_money(n.amount, s)} del {_short(n.date)} está en PPM en "
                 + ("este ciclo y el banco lo puso en el siguiente" if n.out
                    else "el ciclo anterior y el banco lo puso en este")
                 + ": es un pago cerca del corte" for n in here]
        if missing:
            parts.append(f"{_money(missing, s)} de movimientos del banco que no están en PPM")
        if extra:
            parts.append(f"{_money(extra, s)} de movimientos de PPM que el banco no tiene en este ciclo")
        rest = gap - missing - near_in + extra + near_out
        if rest:
            parts.append(f"{_money(rest, s)} sin explicar: revisa montos o fechas")
        out.append(f"Subtotal en {s}: {'faltan' if gap > 0 else 'sobran'} {_money(gap, s)}"
                   + (f" ({'; '.join(parts)})." if parts else ".") + paid)
    bank_fees: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for f in fees:
        bank_fees[f.currency] += f.amount
    for f in fees:
        if f.settled == "locked":
            s = sym.get(f.currency, f.currency)
            out.append(f"{f.name} de {_money(f.amount, s)}: cae en un periodo cerrado y no se pudo registrar. "
                       "Regístralo a mano si reabres el periodo.")
    asked = {f.currency for f in fees if f.settled in ("differs", "kept")}
    for cur in sorted(set(bank_fees) | {k for k, v in charges.items() if v}):
        s = sym.get(cur, cur)
        gap = bank_fees[cur] - charges[cur]
        if cur in asked:      # ya se preguntó con su cuadro («El cargo del banco es distinto») o lo dejaste así
            if gap and all(f.settled != "differs" for f in fees if f.currency == cur):
                out.append(f"Cargos del banco en {s}: los dejaste como están, con {_money(gap, s)} de diferencia con el banco.")
            continue
        if gap > 0:
            out.append(f"Cargos del banco en {s}: el banco cobró {_money(bank_fees[cur], s)} y en PPM hay "
                       f"{_money(charges[cur], s)}. Agrega el que falta en «Cargos del banco» de la tarjeta.")
        elif gap < 0:
            out.append(f"Cargos del banco en {s}: en PPM hay {_money(-gap, s)} que el banco no cobró este ciclo.")
    return out
