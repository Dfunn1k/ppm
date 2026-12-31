"""Lógica de movimientos: registrar un gasto, un ingreso o una transferencia (con «Dividir»), lo que
se mueve con otra persona (prestar, cobrar, pagar, guardar y devolver su plata), un reembolso o un
asiento manual; editarlos, confirmarlos o pasarlos a por confirmar, borrarlos, y la lista por mes.

Aquí se arman los apuntes (al Debe y al Haber) a partir de lo que escribe la persona; la base
revisa que cuadren, que cada uno vaya en la moneda de su cuenta y que nada futuro quede confirmado.
Después de guardar, los pagos y las deudas de cada persona se concilian (de lo más antiguo a lo más
nuevo), como el cuaderno de fiados: «pagó 60, faltan 40».

Partido por tema (orden del backend, fase 3), de abajo hacia arriba; cada uno usa solo los de antes:
- `common`: constantes, redondeo, cuentas y apuntes. `models`: lo que entra y lo que sale.
- `plans`: compras en cuotas. `deferrals`: repartos en el tiempo. `people`: con otra persona.
- `build`: armar los apuntes. `reconciliation`: conciliar deudas y pagos. `save`: guardar, editar y borrar.
- `read`: la lista por mes y el detalle. `cancel`: cancelar cuotas o repartos.
- `prepay`: el pago dirigido a las cuotas.
- `choices`: las categorías y las cuentas para elegir.
Desde fuera se usa como antes: `from app import moves` y `moves.create(...)`."""

from app.moves.build import _build, _state, _write
from app.moves.cancel import cancel_deferral, cancel_plan
from app.moves.choices import categories, create_category, manual_accounts
from app.moves.common import (
    RECONCILED_ROLES,
    SYMBOLS,
    Line,
    _accounts,
    _first,
    _limit_message,
    _partner,
    _round,
    _use_currency,
    fmt,
    owed,
)
from app.moves.deferrals import _add_months, deferral_schedule
from app.moves.models import Category, DeferralInput, ManualLine, MoveInput, MoveSummary, Split
from app.moves.plans import _installment_total, _parts
from app.moves.prepay import prepay_plan, split_prepayment, split_with_interest
from app.moves.read import detail, month, summaries
from app.moves.reconciliation import _pairs, reconcile
from app.moves.save import _create, create, delete, set_maturity, set_pending, set_with_partner, update

__all__ = [
    "RECONCILED_ROLES", "SYMBOLS", "Category", "DeferralInput", "Line", "ManualLine", "MoveInput",
    "MoveSummary", "Split", "_accounts", "_add_months", "_build", "_create", "_first", "_installment_total",
    "_limit_message", "_pairs", "_partner", "_parts", "_round", "_state", "_use_currency", "_write",
    "cancel_deferral", "cancel_plan", "categories", "create", "create_category", "deferral_schedule",
    "delete", "detail", "fmt", "manual_accounts", "month", "owed", "prepay_plan", "reconcile", "set_maturity", "set_pending",
    "set_with_partner", "split_prepayment", "split_with_interest", "summaries", "update",
]
