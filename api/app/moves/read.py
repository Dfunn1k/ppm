"""Lo que se muestra: qué tipo de movimiento es cada asiento, la lista por mes y el detalle."""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import LiteralString

import psycopg

from app import move_marks
from app import tags as tags_
from app.accounts import AccountError, is_money, money_icon
from app.db import rows_as, scalar, user_transaction
from app.moves.common import PERSON_KINDS, PERSON_ROLES, RECONCILED_ROLES, ZERO, _first, _round, _round6
from app.moves.deferrals import _deferral_detail, _deferral_of
from app.moves.models import BankLine, Category, Day, LineOut, Month, MoveDetail, MoveSummary, Settled, SplitOut
from app.moves.plans import _canceled_plan_of, _plan_detail, _prepaid_plan_of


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
        prepays = _prepaid_plan_of(conn, move_id)
        locked = scalar(conn, "SELECT coalesce((SELECT m.date <= u.lock_date FROM account_move m"
                              " JOIN res_users u ON u.id = m.user_id WHERE m.id = %s), false)", (move_id,))
    if locked:
        d = replace(d, locked=True)
    if of is not None:
        d = replace(d, cancels=of)
    if prepays is not None:
        d = replace(d, prepays=prepays)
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
