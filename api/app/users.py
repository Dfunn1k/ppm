"""Lógica de la persona: sus datos y la configuración inicial (los 3 pasos)."""

import datetime as dt
from dataclasses import dataclass, field
from typing import LiteralString

import psycopg
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import row_as, rows_as, scalar, user_transaction
from app.errors import PPMError


class SetupError(PPMError):
    """setup_user rechazó los datos (país, moneda, idioma o zona desconocidos, o ya configurado)."""


@dataclass(frozen=True)
class CurrencyFormat:
    code: str                 # 'USD'
    symbol: str               # cómo se escribe en tu formato: 'US$'; sin fila en res_currency_format, el código
    decimals: int             # 0 en el yen o el peso chileno


# Los atajos de escritorio que se pueden cambiar y su tecla de fábrica. Esc, Ctrl + Enter y las
# flechas quedan fijas: son convenciones que todo programa respeta.
SHORTCUTS = {"register": "n", "search": "/", "edit": "e", "help": "?"}


class ShortcutError(PPMError):
    """Un atajo que no se puede guardar."""


# Tu Inicio con widgets (0051): los widgets de debajo del saldo y los tamaños que ofrece cada uno. Desde el
# Inicio nuevo (boceto Caso38, 14-dic) son celdas cuadradas: s = chico (1 celda), m = ancho (2 en una fila),
# l = grande (2×2) y xl = panorámico (4×2, en la computadora; en el celular se ve como grande).
# El catálogo (boceto Caso33, 10-dic) suma los de la tanda 1: los que usan datos que PPM ya calcula.
WIDGETS: dict[str, tuple[str, ...]] = {
    "pending": ("s", "m", "l", "xl"), "budget": ("s", "m"), "saved": ("s", "m"),
    "spending": ("m", "l", "xl"), "accounts": ("m", "l", "xl"), "recent": ("m", "l", "xl"),
    # El día a día
    "cards": ("s", "m", "l", "xl"), "unclassified": ("s",),
    # Personas
    "people": ("s", "m", "l", "xl"), "loans": ("s", "m", "l", "xl"),
    # El mes
    "compare": ("s", "m"), "flow": ("s", "m"), "perday": ("s", "m"), "daily": ("m", "l", "xl"),
    # Tu plata
    "networth": ("m", "l", "xl"), "dollar": ("s", "m"), "age": ("s",), "where": ("m",),
    # Los que eliges (tanda 2): guardan cuál (ref) y se pueden poner varias veces, uno por cada cuál
    "category": ("s", "m"), "tag": ("s", "m"), "account": ("s", "m"),
    # Los que piden una consulta nueva (tanda 3)
    "upcoming": ("m", "l", "xl"), "calendar": ("m", "l", "xl"), "quick": ("s", "m", "l", "xl"), "shared": ("s", "m"),
}
CHOSEN = ("category", "tag", "account")
PERIODS = ("month", "year")    # de una etiqueta: lo del mes o lo del año


@dataclass(frozen=True)
class Widget:
    id: str                   # una llave de WIDGETS: 'pending', 'saved' (Para mayo), 'cards'…
    size: str                 # 's', 'm', 'l' o 'xl'
    ref: int | None = None    # de los que eliges: la categoría (o grupo), la etiqueta o la cuenta
    period: str | None = None # de una etiqueta: 'month' o 'year'

    @property
    def key(self) -> tuple:
        """Lo que no se repite en el Inicio: el widget, y en los que eliges, cuál y cuándo."""
        return (self.id, self.ref, self.period)


# El Inicio de siempre: el de quien no lo cambió (boceto Caso32)
DEFAULT_LAYOUT = (Widget("pending", "m"), Widget("saved", "s"), Widget("budget", "s"), Widget("spending", "m"),
                  Widget("accounts", "m"), Widget("recent", "m"))


class LayoutError(PPMError):
    """Un Inicio que no se puede guardar."""


def home_layout(saved: list[dict] | None, refs: dict[str, set[int]] | None = None) -> list[Widget]:
    """Lo guardado, sin lo que ya no existe ni tamaños que el widget ya no ofrece; sin nada, el de siempre.
    Con refs (lo tuyo que existe, de _refs), un widget que eliges cuya categoría, etiqueta o cuenta
    borraste se quita solo."""
    if saved is None:
        return list(DEFAULT_LAYOUT)
    out = []
    for w in saved:
        if w.get("size") not in WIDGETS.get(w.get("id") or "", ()):
            continue
        if w["id"] in CHOSEN and refs is not None and w.get("ref") not in refs[w["id"]]:
            continue
        out.append(Widget(w["id"], w["size"], w.get("ref"), w.get("period")))
    return out


def _refs(conn) -> dict[str, set[int]]:
    """Lo que un widget que eliges puede mostrar: tus categorías de gasto (y sus grupos), tus etiquetas
    y tus cuentas activas (las de Mis cuentas). La RLS deja ver solo lo tuyo."""
    def ids(sql: LiteralString) -> set[int]:
        return {i for (i,) in conn.execute(sql)}

    return {
        "category": ids("SELECT id FROM account_account WHERE active AND account_type = 'expense'"),
        "tag": ids("SELECT id FROM account_tag"),
        "account": ids("SELECT id FROM account_account WHERE active AND account_type IN ('asset', 'liability')"
                       " AND system_role IS DISTINCT FROM 'custody'"),
    }


def shortcut_map(saved: dict[str, str] | None) -> dict[str, str]:
    return {**SHORTCUTS, **{k: v for k, v in (saved or {}).items() if k in SHORTCUTS}}


@dataclass(frozen=True)
class Me:
    id: int
    name: str
    email: str
    configured: bool          # ya pasó por los 3 pasos
    country: str | None       # 'PE'
    currency: str | None      # moneda base: 'PEN'
    lang: str | None          # 'es-PE'
    tz: str
    ui_theme: str
    ui_accent: str
    currencies: list[str]     # todas las que usa, la base primero
    is_admin: bool = False    # está en ADMIN_EMAILS: ve y corrige el tipo de cambio (Z1)
    notice_days: int = 3      # Pendientes: con cuántos días avisan el pago de tarjeta y los vencimientos
    ui_private: bool = False  # modo privado: los montos del Inicio escondidos
    home_account_id: int | None = None   # la cuenta con que arranca el + fuera de una cuenta; None = elegirla cada vez
    lock_date: dt.date | None = None     # cierre de periodo: nada con fecha hasta ese día se toca
    icons: list[str] = field(default_factory=list)   # los íconos de sus categorías y cuentas (la fuente a la medida)
    formats: list[CurrencyFormat] = field(default_factory=list)   # cómo se escribe cada moneda que usa
    google_email: str | None = None   # la cuenta de Google con que entra, si la vinculó
    has_password: bool = True         # False si creó la cuenta con Google y aún no tiene contraseña
    shortcuts: dict[str, str] = field(default_factory=lambda: dict(SHORTCUTS))   # tecla de cada atajo
    shortcut_hints: bool = True       # mostrar las pistas de los atajos en la pantalla
    home_layout: list[Widget] = field(default_factory=lambda: list(DEFAULT_LAYOUT))   # los widgets del Inicio
    home_layout_custom: bool = False  # False: el Inicio de siempre


@dataclass(frozen=True)
class _MeRow:
    """La fila de res_users tal como sale de la base; `get_me` la convierte en `Me`."""
    id: int
    name: str
    email: str
    configured: bool
    country: str | None
    currency: str | None
    lang: str | None
    tz: str
    ui_theme: str
    ui_accent: str
    currencies: list[str]
    notice_days: int
    ui_private: bool
    home_account_id: int | None
    lock_date: dt.date | None
    icons: list[str]
    formats: list[list[str]]          # [código, símbolo, decimales]
    google_email: str | None
    has_password: bool
    shortcuts: dict[str, str] | None
    shortcut_hints: bool
    home_layout: list[dict] | None


def get_me(user_id: int) -> Me:
    with user_transaction(user_id) as conn:
        r = row_as(conn, _MeRow, """
            SELECT u.id, u.name, u.login AS email, u.currency_id IS NOT NULL AS configured, co.code AS country,
                   trim(cur.name) AS currency, l.code AS lang, u.tz, u.ui_theme, u.ui_accent,
                   coalesce((SELECT array_agg(trim(c.name) ORDER BY c.id <> u.currency_id, c.name)
                               FROM res_users_currency uc JOIN res_currency c ON c.id = uc.currency_id),
                            '{}') AS currencies,
                   u.notice_days, u.ui_private,
                   (SELECT a.id FROM account_account a WHERE a.id = u.home_account_id AND a.active) AS home_account_id,
                   u.lock_date,
                   coalesce((SELECT array_agg(DISTINCT a.icon ORDER BY a.icon) FROM account_account a
                              WHERE a.icon IS NOT NULL), '{}') AS icons,
                   coalesce((SELECT array_agg(ARRAY[trim(c.name), coalesce(f.symbol, trim(c.name)), c.decimal_places::text]
                                              ORDER BY c.id <> u.currency_id, c.name)
                               FROM res_users_currency uc JOIN res_currency c ON c.id = uc.currency_id
                               LEFT JOIN res_currency_format f ON f.currency_id = c.id AND f.lang_id = u.lang_id),
                            '{}') AS formats,
                   u.oauth_email AS google_email, u.password IS NOT NULL AS has_password, u.ui_shortcuts AS shortcuts,
                   u.ui_shortcut_hints AS shortcut_hints, u.home_layout
              FROM res_users u
              LEFT JOIN res_country co  ON co.id = u.country_id
              LEFT JOIN res_currency cur ON cur.id = u.currency_id
              LEFT JOIN res_lang l      ON l.id = u.lang_id
        """)
        if r is None:
            raise LookupError("La sesión no tiene persona")   # no pasa: la seguridad por fila deja ver la suya
        layout = r.home_layout
        refs = _refs(conn) if layout is not None and any(w.get("id") in CHOSEN for w in layout) else None
    return Me(r.id, r.name, r.email, r.configured, r.country, r.currency, r.lang, r.tz, r.ui_theme, r.ui_accent,
              currencies=list(r.currencies), is_admin=r.email.lower() in get_settings().admin_emails,
              notice_days=r.notice_days, ui_private=r.ui_private, home_account_id=r.home_account_id,
              lock_date=r.lock_date, icons=list(r.icons), formats=[CurrencyFormat(c, s, int(d)) for c, s, d in r.formats],
              google_email=r.google_email, has_password=r.has_password, shortcuts=shortcut_map(r.shortcuts),
              shortcut_hints=r.shortcut_hints, home_layout=home_layout(layout, refs), home_layout_custom=layout is not None)


def update(user_id: int, name: str | None, ui_theme: str | None, ui_accent: str | None,
           notice_days: int | None = None, ui_private: bool | None = None) -> Me:
    """Lo que la persona cambia de sí misma: su nombre, cómo se ve PPM y con cuánto aviso."""
    with user_transaction(user_id) as conn:
        conn.execute(
            "UPDATE res_users SET name = coalesce(%s, name), ui_theme = coalesce(%s, ui_theme),"
            " ui_accent = coalesce(%s, ui_accent), notice_days = coalesce(%s, notice_days),"
            " ui_private = coalesce(%s, ui_private)",
            (name.strip() if name else None, ui_theme, ui_accent, notice_days, ui_private))
    return get_me(user_id)


def set_home_layout(user_id: int, layout: list[Widget] | None) -> None:
    """Guardar los widgets del Inicio, en su orden; None vuelve al Inicio de siempre. Cada widget va una
    vez y en un tamaño que ofrece; la lista puede quedar vacía (todos quitados). Los que eliges van
    con cuál (tuyo) y pueden repetirse con otro cuál; el de una etiqueta, además, con cuándo."""
    with user_transaction(user_id) as conn:
        if layout is not None:
            refs = _refs(conn) if any(w.id in CHOSEN for w in layout) else {}
            seen: set[tuple] = set()
            for w in layout:
                if w.id not in WIDGETS:
                    raise LayoutError(400, f"No hay un widget «{w.id}»")
                if w.size not in WIDGETS[w.id]:
                    raise LayoutError(400, f"El widget «{w.id}» no viene en ese tamaño")
                if w.id in CHOSEN and w.ref not in refs[w.id]:
                    raise LayoutError(400, f"El widget «{w.id}» necesita cuál mostrar, y que sea tuyo")
                if w.id not in CHOSEN and w.ref is not None:
                    raise LayoutError(400, f"El widget «{w.id}» no se elige")
                if (w.id == "tag") != (w.period is not None) or (w.period is not None and w.period not in PERIODS):
                    raise LayoutError(400, "Cuándo va solo en el de una etiqueta: el mes o el año")
                if w.key in seen:
                    raise LayoutError(400, f"El widget «{w.id}» está dos veces")
                seen.add(w.key)
        value = None if layout is None else Jsonb([_saved(w) for w in layout])
        conn.execute("UPDATE res_users SET home_layout = %s", (value,))


def _saved(w: Widget) -> dict:
    out: dict = {"id": w.id, "size": w.size}
    if w.ref is not None:
        out["ref"] = w.ref
    if w.period is not None:
        out["period"] = w.period
    return out


def set_shortcuts(user_id: int, changes: dict[str, str] | None, hints: bool | None) -> None:
    """Cambiar teclas (solo una letra, número o símbolo; dos atajos no comparten tecla) o, con
    changes = {}, volver a las de fábrica. hints prende o apaga las pistas en la pantalla."""
    with user_transaction(user_id) as conn:
        if changes is not None:
            saved = scalar(conn, "SELECT ui_shortcuts FROM res_users")
            wanted = shortcut_map(saved) if changes else dict(SHORTCUTS)
            for action, key in changes.items():
                if action not in SHORTCUTS:
                    raise ShortcutError(400, "Ese atajo no se puede cambiar")
                if len(key) != 1 or not key.isprintable() or key.isspace():
                    raise ShortcutError(400, "Elige una sola tecla: una letra, un número o un símbolo")
                wanted[action] = key.lower()
            if len(set(wanted.values())) != len(wanted):
                raise ShortcutError(400, "Esa tecla ya la usa otro atajo")
            own = {k: v for k, v in wanted.items() if SHORTCUTS[k] != v}
            conn.execute("UPDATE res_users SET ui_shortcuts = %s", (Jsonb(own),))
        if hints is not None:
            conn.execute("UPDATE res_users SET ui_shortcut_hints = %s", (hints,))


def setup(user_id: int, country: str, other_currencies: list[str], lang: str | None, tz: str | None) -> Me:
    with user_transaction(user_id) as conn:
        try:
            with conn.transaction():
                conn.execute("SELECT setup_user(%s, %s, %s, %s)", (country, other_currencies, lang, tz))
        except psycopg.errors.RaiseException as e:
            raise SetupError(400, e.diag.message_primary or "No se pudo configurar tu cuenta") from None
    return get_me(user_id)


@dataclass(frozen=True)
class Option:
    code: str
    name: str


@dataclass(frozen=True)
class Bank:
    id: int
    name: str
    cci_code: str | None     # con qué empieza su CCI: '002'


@dataclass(frozen=True)
class CurrencyOption:
    code: str
    name: str
    decimals: int


@dataclass(frozen=True)
class Catalog:
    countries: list[Option]
    currencies: list[CurrencyOption]
    langs: list[Option]
    banks: list[Bank]        # los del país de la persona


def get_catalog(user_id: int) -> Catalog:
    with user_transaction(user_id) as conn:
        return Catalog(
            countries=rows_as(conn, Option, "SELECT code, name FROM res_country ORDER BY name"),
            currencies=rows_as(conn, CurrencyOption,
                               "SELECT trim(name) AS code, full_name AS name, decimal_places AS decimals"
                               " FROM res_currency ORDER BY full_name"),
            langs=rows_as(conn, Option, "SELECT code, name FROM res_lang ORDER BY name"),
            banks=rows_as(conn, Bank, "SELECT b.id, b.name, b.cci_code FROM res_bank b"
                          " WHERE b.country_id = coalesce((SELECT country_id FROM res_users), b.country_id)"
                          " ORDER BY b.name"),
        )


class CurrencyError(PPMError):
    """No se puede agregar o quitar esa moneda (desconocida, la principal o con cuentas)."""


@dataclass(frozen=True)
class MyCurrency:
    code: str
    name: str                 # 'Dólar estadounidense'
    symbol: str
    decimals: int
    base: bool                # la moneda principal: no se quita
    accounts: list[str]       # las cuentas en esa moneda (con ellas no se quita)
    rate: str | None          # de dónde sale su tipo de cambio: 'SUNAT', 'manual' o None (todavía no hay)


def my_currencies(user_id: int) -> list[MyCurrency]:
    """Más › Monedas y formato: la principal y las demás, con sus cuentas y su tipo de cambio."""
    with user_transaction(user_id) as conn:
        rows = conn.execute("""
            SELECT trim(c.name), c.full_name, coalesce(f.symbol, trim(c.name)), c.decimal_places,
                   c.id = u.currency_id,
                   coalesce((SELECT array_agg(a.name ORDER BY a.name) FROM account_account a
                              WHERE a.currency_id = c.id AND a.active AND a.system_role IS NULL
                                AND a.account_type IN ('asset', 'liability')), '{}'),   -- las tuyas, no las de la app
                   (SELECT r.source FROM res_currency_rate r WHERE r.currency_id = c.id
                       AND r.name <= user_today()                       -- el de hoy o el último anterior
                     ORDER BY r.name DESC LIMIT 1)
              FROM res_users_currency uc
              JOIN res_currency c ON c.id = uc.currency_id
              CROSS JOIN res_users u
              LEFT JOIN res_currency_format f ON f.currency_id = c.id AND f.lang_id = u.lang_id
             ORDER BY c.id <> u.currency_id, c.name""").fetchall()
    return [MyCurrency(code, name, sym, dec, base, list(accs), rate) for code, name, sym, dec, base, accs, rate in rows]


def add_currency(user_id: int, code: str) -> None:
    with user_transaction(user_id) as conn:
        found = conn.execute("SELECT id FROM res_currency WHERE name = upper(%s)", (code,)).fetchone()
        if not found:
            raise CurrencyError(400, f"No conozco la moneda {code}")
        conn.execute("INSERT INTO res_users_currency (currency_id) VALUES (%s) ON CONFLICT DO NOTHING", found)


def remove_currency(user_id: int, code: str) -> None:
    """Solo se quita si no es la principal y nada la usa: ni cuentas ni movimientos en esa moneda."""
    with user_transaction(user_id) as conn:
        row = conn.execute("""
            SELECT c.id, c.id = u.currency_id,
                   (SELECT array_agg(a.name ORDER BY a.name) FROM account_account a
                     WHERE a.currency_id = c.id AND a.account_type IN ('asset', 'liability')),
                   EXISTS (SELECT 1 FROM account_move_line l WHERE l.currency_id = c.id)
              FROM res_users_currency uc JOIN res_currency c ON c.id = uc.currency_id CROSS JOIN res_users u
             WHERE c.name = upper(%s)""", (code,)).fetchone()
        if not row:
            return
        cid, base, accounts, moved = row
        if base:
            raise CurrencyError(409, "La moneda principal no se quita: todo tu historial está en ella")
        if accounts:
            raise CurrencyError(409, f"No se puede quitar: la usan {', '.join(accounts)}")
        if moved:
            raise CurrencyError(409, "No se puede quitar: hay movimientos en esa moneda")
        conn.execute("DELETE FROM res_users_currency WHERE currency_id = %s", (cid,))


def set_lang(user_id: int, code: str) -> None:
    with user_transaction(user_id) as conn:
        if conn.execute("UPDATE res_users SET lang_id = l.id FROM res_lang l WHERE l.code = %s", (code,)).rowcount == 0:
            raise CurrencyError(400, f"No conozco el formato {code}")
