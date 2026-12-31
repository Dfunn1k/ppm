// M2 · Detalle de un movimiento: los datos, lo dividido, el costo del cambio (o la ganancia) al cambiar
// de moneda, con quién (y qué deudas cancela), las líneas de un asiento manual, editar, confirmar o
// pasar a por confirmar, y borrar. Una compra en cuotas muestra su calendario y no se edita; si es
// tuya, se pueden cancelar las cuotas que faltan (y borrar esa cancelación la deshace). Lo repartido
// en el tiempo muestra sus partes y «Cancelar lo que falta»; sus partes se arman solas.
import { Button, IconButton } from "@/components/Button";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";

import { useAccounts, useDeleteMove, useMe, useMove, useSetMoveState } from "@/api/hooks";
import { MoveAttachments } from "@/components/Attachments";
import { CancelPlanSheet } from "@/components/CancelPlanSheet";
import { PrepaymentNote, PrepayPlanSheet } from "@/components/PrepayPlanSheet";
import { CategoryChip } from "@/components/CategorySheet";
import { ClassifySheet } from "@/components/ClassifySheet";
import { DeferralSection, deferralCaption } from "@/components/Deferral";
import { Kbd } from "@/components/ShortcutsHelp";
import { MoveTagsRow } from "@/components/Tags";
import { keyLabel, useShortcuts } from "@/lib/shortcuts";
import { WithPartnerRow } from "@/components/WithPartner";
import { Activities } from "@/components/Pending";
import { type Maturity, MaturitySheet } from "@/components/MaturitySheet";
import { Avatar } from "@/components/MoveBits";
import { DebtParts, type Line as DebtLine, SharedDebtSheet, SharedDebts } from "@/components/SharedDebts";
import { CardOpeningSheet } from "@/components/CardOpeningSheet";
import { Sheet } from "@/components/Sheet";
import { Pill } from "@/components/Pill";
import { Chip } from "@/components/Chip";
import { ErrorAlert, Facts, Icon } from "@/components/ui";
import { momentParts, shortDate } from "@/lib/dates";
import { KIND_NAME, flow, isPersonKind, tone as toneOf } from "@/lib/kinds";
import { add, divide, formatAmount, isNegative, rateText, subtract, symbolOf } from "@/lib/money";
import { useBack } from "@/lib/transitions";
import { listText } from "@/lib/utils";
import { DetailSkeleton } from "@/components/Skeleton";

const FX_GROUP = { gain: "Ingresos", loss: "Gastos financieros" } as const;
const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre", "noviembre", "diciembre"];
const DAYS = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"];

function fullDate(iso: string) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${DAYS[new Date(y!, m! - 1, d!).getDay()]} ${d} de ${MONTHS[m! - 1]} de ${y}`;
}

export function DetalleMovimiento() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const location = useLocation();
  const back = useBack();
  const me = useMe().data;
  const move = useMove(id);
  const accounts = useAccounts().data;
  const state = useSetMoveState(id);
  const remove = useDeleteMove(id);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [canceling, setCanceling] = useState(false);
  const [prepaying, setPrepaying] = useState(false);
  const undoCancel = useDeleteMove(move.data?.plan?.canceled?.move_id ?? 0);
  const [classifying, setClassifying] = useState(false);
  const [dating, setDating] = useState<(Maturity & { owesMe: boolean; who?: string | null }) | null>(null);
  // La persona del gasto compartido que tocaste (sigue puesta mientras su hoja baja)
  const [picked, setPicked] = useState<DebtLine | null>(null);
  const [pickedOpen, setPickedOpen] = useState(false);
  const [pickedPart, setPickedPart] = useState<string | null>(null);   // en un préstamo en partes, cuál
  const [cardOpening, setCardOpening] = useState(false);
  const { keys, hints } = useShortcuts();
  if (move.isPending || !me) return <DetailSkeleton back="/movimientos" rows={3} />;
  if (move.isError) {
    return (
      <main className="mx-auto max-w-md px-6 pt-8">
        <ErrorAlert>{move.error.message}</ErrorAlert>
        <Link to="/movimientos" className="mt-4 block text-primary-strong underline">Volver a movimientos</Link>
      </main>
    );
  }
  const d = move.data;
  const s = d.summary;
  const lang = me.lang ?? "es-PE";
  const transfer = s.kind === "transfer";
  const f = flow(s.kind, s.incoming);
  const unclassified = s.kind === "unclassified";
  const bank = d.bank ?? [];
  // Las deudas que nacen con este movimiento (no los pagos): cada una puede tener su vencimiento
  const debts = ["lend", "borrow", "opening", "expense"].includes(s.kind)
    ? d.lines.filter((l) => l.partner_id && l.line_id) : [];
  // Un gasto compartido (o que pagó otra persona): cada persona en una sola fila, con su monto y su
  // vencimiento, en lugar de «Parte de…» arriba y «Parte 1 de 3» abajo (boceto Caso19, opción B, 27-nov)
  const shared = s.kind === "expense" && debts.length > 0 && (d.splits.some((x) => !x.category) || !!d.paid_by_partner_id);
  const splits = shared ? d.splits.filter((x) => x.category) : d.splits;
  const owedToMe = debts.every((l) => Number(l.debit) > 0);
  const owedLabel = owedToMe ? (debts.length > 1 ? "Te deben" : "Te debe") : "Le debes";
  const dateOf = (l: DebtLine) => setDating({ line_id: l.line_id!, date_maturity: l.date_maturity, maturity_manual: l.maturity_manual,
    maturity_closing: l.maturity_closing, owesMe: Number(l.debit) > 0, who: shared ? l.partner : undefined });
  const sign = d.deferral ? (d.deferral.kind === "income" ? "+ " : "− ") : f === "in" ? "+ " : f === "out" ? "− " : "";
  const tone = d.deferral ? toneOf(d.deferral.kind) : f === "none" ? "" : toneOf(s.kind);
  const person = isPersonKind(s.kind) || s.kind === "offset" || s.kind === "write_off" || s.kind === "opening" || d.paid_by_partner_id;
  const partnerId = d.partner_id ?? d.paid_by_partner_id ?? s.partner_id;
  const plan = d.plan;
  const cancels = d.cancels;
  const locked = d.locked;
  // Repartido en el tiempo: el original (de la cuenta a lo que espera), una parte o su cancelación
  const deferral = d.deferral;
  const of = d.deferral_of;
  const part = of && of.sequence != null;
  // Lo de antes de PPM con una persona se corrige en su formulario; el saldo inicial de una cuenta, desde la cuenta
  // El saldo inicial de una tarjeta: «Editar» abre «Corregir lo que debías al empezar» (decisión «Saldo
  // inicial de una tarjeta», 29-nov)
  const openingCard = s.kind === "opening" && !s.partner && !locked
    ? (accounts?.owe ?? []).find((a) => a.card && d.lines.some((l) => l.account_id === a.id))?.id : undefined;
  const editable = s.kind !== "offset" && s.kind !== "write_off" && (s.kind !== "opening" || !!s.partner) && !unclassified && !plan && !cancels
    && !deferral && !of && !d.prepays && !locked;
  const canceled = plan?.canceled;
  // Solo una compra tuya (con su categoría) que aún tiene cuotas por facturar
  const cancelable = !!plan && transfer && !!plan.category && !canceled && Number(plan.remaining) > 0 && s.posted;   // aunque la compra esté en un mes cerrado: la cancelación va con su propia fecha
  // Pago dirigido (Caso44): compras tuyas, o prestadas sin interés, con cuotas por facturar
  const prepayable = !!plan?.can_prepay && s.posted;
  const prepays = d.prepays;
  // Saldo inicial con una persona: lo que ya había antes de PPM (te debía, o le debías)
  const opening = s.kind === "opening" && s.partner
    ? d.lines.some((l) => l.partner_id && Number(l.debit) > 0) ? `${s.partner} ya te debía esto cuando empezaste a usar PPM.` : `Ya le debías esto a ${s.partner} cuando empezaste a usar PPM.`
    : null;
  const [from, to] = transfer ? s.account.split(" → ") : [s.account, null];
  // El ícono de la cuenta, como en Cuentas; si todavía no llegó la lista, el de una billetera.
  const iconOf = (name: string | null | undefined) =>
    [...(accounts?.have ?? []), ...(accounts?.owe ?? [])].find((a) => a.name === name)?.icon ?? "account_balance_wallet";
  const exchange = transfer && s.to_currency !== s.currency && s.to_amount;
  // En un cambio que toca la moneda base, el tipo sale de los dos montos
  const exchangeRate = exchange
    ? s.to_currency === me.currency ? divide(s.to_amount!, s.amount) : s.currency === me.currency ? divide(s.amount, s.to_amount!) : null
    : null;
  const gain = s.fx != null && !isNegative(s.fx);
  // Un cobro o un pago en otra moneda: cuánto de la deuda canceló, a qué tipo y cuánto valía en libros
  const debtCross = !transfer && s.to_currency && s.to_amount && s.to_currency !== s.currency ? s.to_amount : null;
  const debtRate = debtCross
    ? s.currency === me.currency ? divide(s.amount, debtCross) : s.to_currency === me.currency ? divide(debtCross, s.amount) : null
    : null;
  const debtBook = debtCross && s.fx != null ? (s.kind === "collect" ? subtract(s.base, s.fx) : add(s.base, s.fx)) : null;

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 pb-28">
      <div className="-mx-2.5 flex items-center justify-between">
        <IconButton icon="arrow_back" label="Volver" onClick={back} />
        <span className="pr-2.5 text-label text-muted-foreground">
          {deferral ? (deferral.kind === "expense" ? "Gasto repartido" : "Ingreso repartido") : exchange ? "Cambio de moneda" : plan && transfer ? "Gasto en cuotas" : plan && s.kind === "lend" ? "Préstamo en cuotas" : plan ? "Cuotas de antes de PPM" : KIND_NAME[s.kind]}
        </span>
      </div>

      {locked && (
        <div role="status" className="mt-2 flex items-start gap-2 rounded-md bg-muted p-3 text-caption">
          <Icon name="lock" />
          <span>
            <b>Periodo cerrado hasta el {shortDate(me.lock_date!)}.</b> Este movimiento no se cambia ni se borra. Para corregirlo,
            reabre en <Link to="/mas/cierre" className="font-semibold underline">Más › Cierre de periodo</Link>.
          </span>
        </div>
      )}
      {!s.posted && (
        <div role="status" className="mt-2 flex items-center gap-2 rounded-md bg-attention-soft py-2.5 pr-2.5 pl-3 text-caption text-attention">
          <Icon name="schedule" /><span className="flex-1"><b>Por confirmar.</b> No cuenta en tus saldos todavía.</span>
          {!locked && (
            <button type="button" disabled={state.isPending} onClick={() => state.mutate(false)}
              className="flex min-h-control flex-none items-center gap-1 rounded-full bg-primary px-3.5 text-body-sm font-semibold text-primary-foreground">
              <Icon name="check" />Confirmar
            </button>
          )}
        </div>
      )}
      <h1 className="mt-4 text-title-hero">{s.ref}</h1>
      {s.part != null && s.parts != null && <span className="mt-2 flex"><Pill>{s.part} de {s.parts}</Pill></span>}
      {s.app && d.app_at && (() => {
        const at = momentParts(d.app_at, me.tz);
        return (
          <span className="mt-2 flex items-center gap-1 text-caption text-muted-foreground">
            <Icon name="hub" size="sm" />Lo anotó {s.app} {at.today ? "hoy" : `el ${at.day}`}, {at.time}
          </span>
        );
      })()}
      {cancels && (
        <Link to={`/movimientos/${cancels.move_id}`} className="mt-3 flex items-center gap-3 rounded-lg bg-muted py-2 pr-2 pl-4 hover:bg-accent">
          <Icon name="event_busy" />
          <span className="flex-1 text-body-sm">Cancela las cuotas que faltaban de «{cancels.ref}». Para deshacerla, bórrala.</span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
      )}
      {prepays && (
        <Link to={`/movimientos/${prepays.move_id}`} className="mt-3 flex items-center gap-3 rounded-lg bg-muted py-2 pr-2 pl-4 hover:bg-accent">
          <Icon name="call_split" />
          <span className="flex-1 text-body-sm">Pago dirigido a las cuotas de «{prepays.ref}». {s.posted ? "Para deshacerlo, bórralo." : "Las cuotas cambian cuando lo confirmes."}</span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
      )}
      {of && (
        <Link to={`/movimientos/${of.move_id}`} className="mt-3 flex items-center gap-3 rounded-lg bg-muted py-2 pr-2 pl-4 hover:bg-accent">
          <Icon name={part ? "date_range" : "event_busy"} />
          <span className="flex-1 text-body-sm">
            {part ? `Parte ${of.sequence} de ${of.parts} de «${of.ref}». Se arma sola: para cambiarla, ve al original.`
              : `Cancela lo que faltaba de «${of.ref}». Para deshacerla, bórrala.`}
          </span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
      )}
      {unclassified && (
        <div className="mt-4 flex items-center gap-3 rounded-lg bg-attention-soft py-2 pr-2 pl-4 text-attention">
          <Icon name="inbox" />
          <span className="flex-1 text-body-sm">Falta decir en qué fue. Hasta entonces no cuenta como {f === "in" ? "ingreso" : "gasto"}.</span>
          <button type="button" onClick={() => setClassifying(true)}
            className="min-h-control flex-none rounded-full bg-primary px-3.5 text-body-sm font-semibold text-primary-foreground">Clasificar</button>
        </div>
      )}
      {opening && <p className="mt-2 text-caption text-muted-foreground">{opening}</p>}
      <span className={`mt-3 flex flex-wrap items-center gap-x-1 ${exchange ? "text-amount-display-2 whitespace-nowrap" : "text-amount-display"} ${tone}`}>
        {sign}{formatAmount(s.amount, symbolOf(s.currency), lang)}
        {exchange && <><Icon name="arrow_forward" size="md" className="text-muted-foreground" />{formatAmount(s.to_amount!, symbolOf(s.to_currency), lang)}</>}
      </span>
      {plan?.price && plan.installment_amount && (
        <Facts items={[["Cuotas", `${plan.n_installments} de ${formatAmount(plan.installment_amount, symbolOf(plan.currency), lang)}`], ["Precio", formatAmount(plan.price, symbolOf(plan.currency), lang)]]} />
      )}
      {deferral && (
        <span className="text-caption text-muted-foreground tabular-nums">
          {deferralCaption(deferral, (v) => formatAmount(v, symbolOf(me.currency), lang))}
        </span>
      )}
      {s.currency !== me.currency && !transfer && (
        <span className="text-caption text-muted-foreground tabular-nums">
          Son {formatAmount(s.base, symbolOf(me.currency), lang)}{d.rate ? ` al ${rateText(d.rate)}` : ""}
        </span>
      )}

      <div className="mt-5 flex flex-col">
        {person && partnerId && (
          <Link to={`/personas/${partnerId}`} className="flex min-h-14 items-center gap-3 border-b border-border">
            <Avatar name={s.partner} />
            <span className="flex flex-1 flex-col">
              <span className="text-caption text-muted-foreground">{d.paid_by_partner_id ? "Pagó" : "Con"}</span>
              <span className="font-semibold">{s.partner}</span>
            </span>
            <Icon name="chevron_right" size="md" className="text-muted-foreground" />
          </Link>
        )}
        {deferral ? (
          deferral.kind === "expense"
            ? <Field icon={iconOf(from)} label="Salió de" value={from!} />
            : <Field icon={iconOf(to)} label="Entró a" value={to!} />
        ) : (transfer || d.account_id) && s.kind !== "other" && (
          <Field icon={iconOf(from)} label={f === "in" ? "Entró a" : "Salió de"} value={from!} />
        )}
        {plan?.category && <Field icon="category" label="En qué" value={plan.category} />}
        {transfer && !plan && !deferral && (
          <Field icon={iconOf(to)} label="Entró a" value={to!}
            amount={s.to_amount && s.to_currency !== s.currency ? formatAmount(s.to_amount, symbolOf(s.to_currency), lang) : undefined} />
        )}
        {debtCross && (
          <Field icon="handshake" label="Canceló de la deuda" value={formatAmount(debtCross, symbolOf(s.to_currency), lang)} />
        )}
        {(exchangeRate ?? debtRate) && (
          <div className="flex min-h-row-sm items-center gap-3 border-b border-border">
            <Icon name="currency_exchange" className="w-9 text-center text-muted-foreground" />
            <span className="flex-1">Tipo de cambio</span>
            <span className="font-semibold tabular-nums">{exchangeRate ?? debtRate}</span>
          </div>
        )}
        {splits.length > 0 && (
          <div className="flex flex-col border-b border-border py-2">
            <span className="text-caption text-muted-foreground">{s.kind === "income" ? "De qué" : "En qué"}</span>
            {splits.map((x) => (
              <div key={x.category?.id ?? `p${x.partner_id}`} className="flex min-h-12 items-center gap-3">
                {x.category && <CategoryChip category={x.category} size={32} />}
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="font-semibold">{x.category?.name ?? `Parte de ${x.partner}`}</span>
                  {shared && <span className="text-caption text-muted-foreground">Tu parte</span>}
                </span>
                {(splits.length > 1 || shared) && <span className="tabular-nums">{formatAmount(x.amount, symbolOf(s.currency), lang)}</span>}
              </div>
            ))}
          </div>
        )}
        {shared && (
          <SharedDebts debts={debts} settled={d.settled} owesMe={owedToMe} label={owedLabel} lang={lang}
            onPick={(l) => { setPicked(l); setPickedOpen(true); }} />
        )}
        {/* En un gasto compartido, las personas ya salen arriba: «Con quién: Nadie» se contradiría */}
        {((s.kind === "expense" && !shared) || s.kind === "income" || s.kind === "refund" || d.with_partner_id) && (
          <WithPartnerRow moveId={s.id} partnerId={d.with_partner_id ?? null} partner={d.with_partner ?? null} locked={locked} />
        )}
        {s.kind === "other" && d.lines.length > 0 && (
          <div className="flex flex-col border-b border-border py-2">
            <div className="grid grid-cols-entry gap-2 text-label text-muted-foreground">
              <span>Cuenta</span><span className="text-right">Entra a</span><span className="text-right">Sale de</span>
            </div>
            {d.lines.map((l, i) => (
              <div key={i} className="grid min-h-11 grid-cols-entry items-center gap-2 tabular-nums">
                {/* La persona en pastilla al lado de la cuenta (caso 9, opción C) */}
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="truncate font-semibold">{l.account}</span>
                  {l.partner && <Pill><Icon name="person" size="sm" className="mr-0.5" />{l.partner}</Pill>}
                </span>
                <span className="text-right">{Number(l.debit) ? l.debit : ""}</span>
                <span className="text-right">{Number(l.credit) ? l.credit : ""}</span>
              </div>
            ))}
          </div>
        )}
        {d.settled.length > 0 && !shared && (
          <div className="flex flex-col border-b border-border py-2">
            <span className="text-caption text-muted-foreground">{s.kind === "collect" || s.kind === "repay" || s.kind === "offset" ? "Cancela" : "Lo pagado"}</span>
            {d.settled.map((x) => (
              <Link key={x.line_id} to={`/movimientos/${x.move_id}`} className="flex min-h-11 items-center gap-3">
                <span className="flex-1 truncate font-semibold">{x.ref}</span>
                <span className="text-caption text-muted-foreground">{shortDate(x.date)}</span>
                <span className="tabular-nums">{formatAmount(x.amount, symbolOf(debtCross ? s.to_currency : s.currency), lang)}</span>
              </Link>
            ))}
          </div>
        )}
        <div className="flex min-h-row-sm items-center gap-3 border-b border-border">
          <Icon name="event" className="w-9 text-center text-muted-foreground" />
          <span>{fullDate(s.date)}</span>
        </div>
        {s.kind !== "opening" && <MoveTagsRow moveId={s.id} tags={d.tags} inherited={d.tags_inherited} />}
      </div>

      {debts.length > 0 && !shared && (
        <DebtParts debts={debts} settled={d.settled} lang={lang}
          onPick={(l, k) => { setPicked(l); setPickedPart(debts.length > 1 ? `Parte ${k + 1} de ${debts.length}` : null); setPickedOpen(true); }}
          onDate={dateOf} />
      )}

      {bank.length > 0 && (
        <>
          <section aria-label="Lo que dice el banco" className="mt-4 flex flex-col gap-2 rounded-lg bg-muted px-4 py-3">
            <h2 className="text-label text-muted-foreground">Lo que dice el banco</h2>
            {bank.map((b) => (
              <div key={b.statement_id} className="flex flex-col gap-1">
                <span className="text-code">{b.payment_ref}</span>
                <span className="flex items-center justify-between gap-2 text-caption text-muted-foreground">
                  <span>{b.operation_number ? <>Operación <span className="font-mono text-foreground">{b.operation_number}</span></> : ""}</span>
                  <Link to={`/extractos/${b.statement_id}`} className="flex items-center gap-0.5 font-semibold text-foreground">
                    <span className="max-w-45 truncate">{b.statement}</span><Icon name="chevron_right" />
                  </Link>
                </span>
              </div>
            ))}
          </section>
          <span className="mt-2 text-caption text-muted-foreground">El nombre de arriba es tuyo y lo puedes cambiar; lo que dice el banco no cambia.</span>
        </>
      )}

      {plan && (
        <section aria-label="Cuotas" className="mt-4 flex flex-col">
          <div className="flex justify-between border-b border-border pb-1 text-label text-muted-foreground tabular-nums">
            <span>
              {/* De antes de PPM, las facturadas antes cuentan en el total (decisión «Cuotas de antes de PPM con
                  su número real», boceto Caso29) */}
              {plan.n_installments === 1 ? "1 cuota" : `${plan.n_installments} cuotas`}: {listText([
                plan.prior ? `${plan.prior} antes de PPM` : null,
                !plan.prior || plan.lines.some((x) => x.billed) ? billedText(plan.lines.filter((x) => x.billed).length) : null,
                canceled && canceledText(plan.lines.filter((x) => x.canceled).length)])}
            </span>
            <span>Quedan {formatAmount(plan.remaining, symbolOf(plan.currency), lang)}</span>
          </div>
          {plan.lines.map((x) => (
            <div key={x.sequence} className="flex min-h-11 items-center gap-3 border-b border-border py-1.5">
              <span className={`grid size-6.5 flex-none place-items-center rounded-full text-caption-sm font-semibold ${x.billed ? "bg-primary text-primary-foreground" : "bg-muted"}`}>
                {x.sequence}
              </span>
              <span className={`flex flex-1 flex-col ${x.canceled ? "text-muted-foreground" : ""}`}>
                <span>Corte del {shortDate(x.closing_date)}</span>
                {x.interest != null && (
                  <span className="text-caption text-muted-foreground tabular-nums">
                    Capital {formatAmount(subtract(x.principal, x.interest), symbolOf(plan.currency), lang)} + interés {formatAmount(x.interest, symbolOf(plan.currency), lang)}
                  </span>
                )}
              </span>
              {x.billed && <span className="text-caption font-semibold text-income">Facturada</span>}
              {x.canceled && <span className="text-caption font-semibold text-muted-foreground">Cancelada</span>}
              {!x.billed && paidAhead(x) && <Chip tone="income">Pagada</Chip>}
              {!x.billed && Number(x.prepaid ?? 0) > 0 && !paidAhead(x) ? (
                // Pago dirigido: lo de antes tachado y lo que el banco aún cobra
                <span className="flex w-24 flex-col items-end tabular-nums">
                  <span className="text-caption-sm text-muted-foreground line-through">{formatAmount(add(x.principal, x.saved ?? "0"), symbolOf(plan.currency), lang)}</span>
                  <span className="font-medium">{formatAmount(subtract(x.principal, x.prepaid ?? "0"), symbolOf(plan.currency), lang)}</span>
                </span>
              ) : !x.billed && paidAhead(x) ? null : (
                <span className={`w-24 text-right font-medium tabular-nums ${x.canceled ? "text-muted-foreground line-through" : ""}`}>{formatAmount(x.principal, symbolOf(plan.currency), lang)}</span>
              )}
            </div>
          ))}
          <p className="mt-3 text-caption text-muted-foreground">
            {transfer
              ? `Cada cuota es gasto${plan.category ? ` de «${plan.category}»` : ""} en el corte que la factura. Con el estado de cuenta, la cuota facturada se divide en capital e interés.`
              : s.kind === "lend"
              ? "No es tu gasto: te debe todas las cuotas y cada una vence con su corte."
              : "Una compra de antes de PPM: no es un gasto de este mes. Si te equivocaste, bórrala y vuelve a anotarla desde la tarjeta."}
          </p>
          {plan.prepayments.length > 0 && (
            <div className="mt-3 flex flex-col gap-2">
              {plan.prepayments.map((p) => <PrepaymentNote key={p.move_id} p={p} currency={plan.currency} lang={lang} />)}
            </div>
          )}
          {canceled && (
            <div className="mt-3 flex flex-col gap-1 rounded-lg bg-muted p-3.5">
              <span className="font-semibold">
                {canceled.kind === "returned" ? "Lo devolviste" : "Pagaste lo que faltaba"} el {shortDate(canceled.date)}
              </span>
              <span className="text-caption text-muted-foreground">
                {canceled.kind === "returned"
                  ? `Las cuotas que faltaban (${formatAmount(canceled.amount, symbolOf(plan.currency), lang)}) salieron de la tarjeta. No es gasto tuyo.`
                  : `El banco te cobró ${formatAmount(canceled.charged ?? "0", symbolOf(plan.currency), lang)}, que van a ${plan.category ?? "su categoría"}.`
                    + (Number(subtract(canceled.amount, canceled.charged ?? canceled.amount)) > 0
                      ? ` Te ahorraste ${formatAmount(subtract(canceled.amount, canceled.charged ?? canceled.amount), symbolOf(plan.currency), lang)} de interés.` : "")}
              </span>
              {canceled.payment_move_id && (
                <span className="text-caption text-muted-foreground">Deshacer también borra el pago de la tarjeta que se registró con ella.</span>
              )}
              {undoCancel.error && <ErrorAlert>{undoCancel.error.message}</ErrorAlert>}
              <button type="button" disabled={undoCancel.isPending} onClick={() => undoCancel.mutate()}
                className="mt-1 min-h-control self-start text-body-sm font-semibold underline">
                Deshacer
              </button>
            </div>
          )}
        </section>
      )}

      {deferral && <div className="mt-1"><DeferralSection moveId={s.id} deferral={deferral} title={s.ref} posted={s.posted} locked={locked} /></div>}

      {s.fx != null && (d.cost != null || debtBook != null) && (
        <section aria-label={gain ? "Ganancia por tipo de cambio" : "Costo del cambio"}
          className="mt-4 flex flex-col gap-2 rounded-xl border border-border bg-card p-3.5">
          <span className="flex items-center gap-3">
            <CategoryChip category={{ icon: "currency_exchange", color: gain ? 10 : 1 }} />
            <span className="flex flex-1 flex-col">
              <span className="font-semibold">{gain ? "Ganancia por tipo de cambio" : "Costo del cambio"}</span>
              <span className="text-caption text-muted-foreground">{FX_GROUP[gain ? "gain" : "loss"]}</span>
            </span>
            <span className={`font-semibold tabular-nums ${gain ? "text-income" : "text-expense"}`}>
              {gain ? "+ " : "− "}{formatAmount(s.fx.replace("-", ""), symbolOf(me.currency), lang)}
            </span>
          </span>
          <dl className="grid grid-cols-pairs gap-y-0.5 border-t border-border pt-2 text-caption text-muted-foreground tabular-nums">
            {debtBook != null ? (
              <>
                <dt>La deuda valía</dt>
                <dd>{formatAmount(debtBook, symbolOf(me.currency), lang)}</dd>
                <dt>{s.kind === "collect" ? "Te pagaron" : "Pagaste"}</dt>
                <dd>{formatAmount(s.base, symbolOf(me.currency), lang)}</dd>
              </>
            ) : (
              <>
                <dt>Te costaron (a {d.cost_rate ? rateText(d.cost_rate) : ""} en promedio)</dt>
                <dd>{formatAmount(d.cost!, symbolOf(me.currency), lang)}</dd>
                <dt>Recibiste</dt>
                <dd>{formatAmount(s.to_amount ?? "0", symbolOf(s.to_currency), lang)}</dd>
              </>
            )}
          </dl>
        </section>
      )}

      <MoveAttachments moveId={s.id} caption={{ name: s.ref, amount: formatAmount(s.amount, symbolOf(s.currency), lang) }} />
      <Activities target={{ move_id: s.id }} />

      <div className="min-h-6 flex-1" />
      <div className="flex flex-col gap-2">
        {(state.error || remove.error) && <ErrorAlert>{(state.error ?? remove.error)?.message}</ErrorAlert>}
        {prepayable && (
          <Button variant="secondary" start="call_split" onClick={() => setPrepaying(true)}>Pago dirigido a las cuotas</Button>
        )}
        {cancelable && (
          <>
            <Button variant="secondary" start="event_busy" onClick={() => setCanceling(true)}>Cancelar las cuotas que faltan</Button>
            <p className="text-caption text-muted-foreground">Si lo devolviste o pagaste lo que faltaba. Las cuotas ya facturadas se quedan donde están.</p>
          </>
        )}
        {openingCard != null && (
          <Button icon="edit" onClick={() => setCardOpening(true)}>Editar</Button>
        )}
        {editable && (
          // Desde la tablet, Editar se abre en el panel de Registrar sobre este movimiento (App.tsx)
          <Link to={`/movimientos/${s.id}/editar`} state={{ background: location }}
            className="flex min-h-button items-center justify-between rounded-lg bg-primary px-5 font-semibold text-primary-foreground hover:bg-primary/90">
            <span>Editar</span>
            <span className="flex items-center gap-2">{hints && <Kbd dark>{keyLabel(keys.edit)}</Kbd>}<Icon name="edit" size="md" /></span>
          </Link>
        )}
        {s.posted && !(plan || cancels || deferral || of) && !locked && (
          <Button variant="secondary" start={s.posted ? "schedule" : "check"} pending={state.isPending} onClick={() => state.mutate(s.posted)}>
            {s.posted ? "Pasar a por confirmar" : "Confirmar"}
          </Button>
        )}
        {!locked && !part && <button type="button" onClick={() => setConfirmDelete(true)}
          className="flex min-h-control items-center justify-center gap-1.5 rounded-md text-body-sm font-semibold text-destructive hover:bg-destructive-soft">
          <Icon name={cancels || of ? "undo" : "delete"} />
          {plan ? "Borrar la compra y sus cuotas" : cancels || of ? "Deshacer la cancelación" : deferral ? "Borrar el movimiento y su reparto" : "Borrar movimiento"}
        </button>}
        {hints && (
          <p aria-label="Atajos" className="mt-1 flex flex-wrap justify-center gap-x-4 gap-y-1 text-caption text-muted-foreground">
            <span className="flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> otro movimiento</span>
            {editable && <span className="flex items-center gap-1"><Kbd>{keyLabel(keys.edit)}</Kbd> editar</span>}
            <span className="flex items-center gap-1"><Kbd>{keyLabel(keys.register)}</Kbd> registrar</span>
            <span className="flex items-center gap-1"><Kbd>{keyLabel(keys.help)}</Kbd> todos los atajos</span>
          </p>
        )}
      </div>

      {plan && cancelable && <CancelPlanSheet plan={plan} title={s.ref} open={canceling} onClose={() => setCanceling(false)} />}
      {plan && prepayable && <PrepayPlanSheet plan={plan} since={s.date} open={prepaying} onClose={() => setPrepaying(false)} />}

      {unclassified && classifying && (
        <ClassifySheet open onClose={() => setClassifying(false)} items={[{
          move_id: s.id, title: bank[0]?.payment_ref ?? s.ref, date: shortDate(s.date), account: s.account,
          account_id: d.account_id ?? 0, currency: s.currency, amount: f === "out" ? `-${s.amount}` : s.amount,
        }]} />
      )}

      {debts.length > 0 && (
        <SharedDebtSheet open={pickedOpen} line={picked} settled={d.settled} owesMe={picked ? Number(picked.debit) > 0 : owedToMe} lang={lang}
          heading={shared ? `Su parte de «${s.ref}»` : pickedPart ?? (picked && Number(picked.debit) > 0 ? `Te debe por «${s.ref}»` : `Le debes por «${s.ref}»`)}
          onClose={() => setPickedOpen(false)}
          onDate={(l) => { setPickedOpen(false); dateOf(l); }} />
      )}
      {openingCard != null && (
        <CardOpeningSheet cardId={openingCard} open={cardOpening} onClose={() => setCardOpening(false)}
          onSaved={(c) => {
            // Corregirlo lo registra de nuevo: se pasa al nuevo (o a la tarjeta, si quedó en cero)
            setCardOpening(false);
            const o = c.openings.find((x) => x.currency === s.currency) ?? c.openings[0];
            navigate(o ? `/movimientos/${o.move_id}` : `/tarjetas/${openingCard}`, { replace: true });
          }} />
      )}
      {dating && (
        <MaturitySheet key={dating.line_id} open onClose={() => setDating(null)} item={dating}
          title={(() => { const who = dating.who ?? s.partner; return dating.owesMe ? `¿Hasta cuándo te paga${who ? ` ${who.split(" ")[0]}` : ""}?` : `¿Hasta cuándo le pagas${who ? ` a ${who.split(" ")[0]}` : ""}?`; })()} />
      )}

      <Sheet title={cancels || of ? "¿Deshacer la cancelación?" : "¿Borrar este movimiento?"} open={confirmDelete} onClose={() => setConfirmDelete(false)}>
        <div className="flex flex-col gap-4 px-3">
          <p className="text-muted-foreground">
            {cancels
              ? `Las cuotas que faltaban de «${cancels.ref}» vuelven a su calendario y a la tarjeta.`
              : of
              ? `Las partes que faltaban de «${of.ref}» vuelven a su calendario y lo devuelto sale de la cuenta.`
              : `«${s.ref}» desaparece de tus movimientos${plan ? ", con sus cuotas," : deferral ? ", con las partes que ya contaron," : ""} y sus montos vuelven a las cuentas. No se puede deshacer.`}
            {bank.length > 0 && " Si vuelves a importar el extracto, regresa: el banco dice que pasó."}
          </p>
          <Button variant="destructive" icon={cancels || of ? "undo" : "delete"} pending={remove.isPending}
            onClick={() => remove.mutate(undefined, { onSuccess: () => navigate(plan ? `/tarjetas/${plan.card_id}` : cancels ? `/movimientos/${cancels.move_id}` : of ? `/movimientos/${of.move_id}` : "/movimientos", { replace: true }) })}>
            {cancels || of ? "Deshacer la cancelación" : "Borrar movimiento"}
          </Button>
<Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>Cancelar</Button>
        </div>
      </Sheet>
    </main>
  );
}

/** Una cuota que ya le pagaste toda al banco con un pago dirigido. */
function paidAhead(x: { principal: string; prepaid?: string }) {
  return Number(x.prepaid ?? 0) > 0 && Number(x.prepaid) >= Number(x.principal);
}

function billedText(n: number) {
  return n === 1 ? "1 facturada" : `${n} facturadas`;
}

function canceledText(n: number) {
  return n === 1 ? "1 cancelada" : `${n} canceladas`;
}

function Field({ icon, label, value, amount }: { icon: string; label: string; value: string; amount?: string }) {
  return (
    <div className="flex min-h-14 items-center gap-3 border-b border-border">
      <span className="grid size-9 flex-none place-items-center rounded-full bg-secondary text-secondary-foreground"><Icon name={icon} /></span>
      <span className="flex flex-1 flex-col">
        <span className="text-caption text-muted-foreground">{label}</span>
        <span className="font-semibold">{value}</span>
      </span>
      {amount && <span className="text-amount">{amount}</span>}
    </div>
  );
}
