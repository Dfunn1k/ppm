"""Las formas de lo que entra (lo que escribe la persona) y de lo que sale (la lista y el detalle)."""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from app import tags as tags_
from app.moves.common import ZERO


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
    debt_line_ids: list[int] = field(default_factory=list)   # cobrar o pagar: las deudas que marcó
    deferral_set: bool = True                            # False al editar = sigue repartido como estaba

    @property
    def chosen_debts(self) -> list[int]:
        """Las deudas que cancela primero: las marcadas, o la única elegida (como antes)."""
        return self.debt_line_ids or ([self.debt_line_id] if self.debt_line_id is not None else [])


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
    prepaid: Decimal = Decimal(0)    # lo que ya le pagaste al banco por adelantado (pago dirigido)
    saved: Decimal = Decimal(0)      # el interés que por eso ya no se cobra: `principal` ya no lo trae


@dataclass(frozen=True)
class PlanPrepayment:
    """Un pago dirigido a las cuotas: el pago de la tarjeta y cómo lo aplicó el banco."""
    move_id: int                 # el pago: borrarlo lo deshace
    date: dt.date
    amount: Decimal              # en la moneda de la compra
    mode: str                    # 'next' adelanta las próximas | 'fewer' menos cuotas | 'smaller' cuotas más chicas
    account: str                 # de qué cuenta salió
    interest: Decimal = Decimal(0)   # lo que el banco ya no cobra por pagar antes
    pending: bool = False        # por confirmar: todavía no tacha las cuotas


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
    prepayments: list[PlanPrepayment] = field(default_factory=list)   # pagos dirigidos, del más nuevo al más viejo
    can_prepay: bool = False                    # sin cancelar y con cuotas por facturar; prestada, solo sin interés
    has_interest: bool = False                  # las cuotas suman más que el precio: al pagar antes, el banco cobra menos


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
    account_id: int                 # para editarlo: de dónde salió (o adónde entró),…
    paid: Decimal                   # …cuánto, en la moneda de esa cuenta…
    currency: str
    rate: Decimal | None            # …y a qué tipo, si no es la base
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
    prepays: CancelOf | None = None                      # un pago dirigido a las cuotas de esta compra
    locked: bool = False                                 # en un periodo cerrado: no se cambia ni se borra
    deferral: DeferralDetail | None = None               # repartido en el tiempo: su calendario
    deferral_of: DeferralOf | None = None                # una parte de un reparto o su cancelación
    tags: list[tags_.TagRef] = field(default_factory=list)
    tags_inherited: bool = False                         # las lleva de la compra que lo originó
    with_partner_id: int | None = None                   # gasto o ingreso: con quién fue (opcional)
    with_partner: str | None = None
    app_at: dt.datetime | None = None                    # lo anotó una app (summary.app): cuándo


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
class ManualAccount:
    id: int
    name: str
    type: str                    # 'asset', 'liability', 'equity', 'income' o 'expense'
    role: str | None
    partner_required: bool       # pide con quién
    icon: str | None
    color: int | None
