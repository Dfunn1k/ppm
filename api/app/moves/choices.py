"""Las categorías para elegir al registrar, crear una nueva, y las cuentas del asiento manual."""

from dataclasses import dataclass

import psycopg

from app.accounts import AccountError, _translate
from app.db import one_as, rows_as, scalar, user_transaction
from app.moves.models import Categories, Category, CategoryGroup, ManualAccount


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
