// «Te deben» (o «Le debes») de un gasto compartido: cada persona con su parte y si ya pagó, lo que falta
// cobrar del total y, al tocar a una, la hoja para registrar su pago, ponerle vencimiento o verla
// (decisión «Quién ya pagó en un gasto compartido», boceto Caso24, opción C, 29-nov). DebtParts hace lo
// mismo con lo que te deben o debes por un préstamo o de antes de PPM: cada parte con su vencimiento y su estado.
import { Link } from "react-router";

import type { MoveDetail } from "@/api/hooks";
import { usePanel } from "@/components/AppNav";
import { Button } from "@/components/Button";
import { maturityText } from "@/components/MaturitySheet";
import { Avatar } from "@/components/MoveBits";
import { ProgressBar } from "@/components/ProgressBar";
import { Row } from "@/components/Row";
import { Sheet } from "@/components/Sheet";
import { Icon, PrimaryLink } from "@/components/ui";
import { shortDate } from "@/lib/dates";
import { add, formatAmount, subtract, symbolOf } from "@/lib/money";

export type Line = MoveDetail["lines"][number];
type Settled = MoveDetail["settled"][number];

/** Una parte: lo que es, lo que falta y cuándo pagó lo último. `left` es null mientras está por confirmar. */
export function debtState(l: Line, settled: Settled[]) {
  const total = l.amount.replace("-", "");
  const left = l.residual ?? null;
  const paid = left === null ? "0.00" : subtract(total, left);
  const payments = settled.filter((x) => x.debt_line_id === l.line_id);
  const last = payments.reduce<string | null>((d, x) => (d && d > x.date ? d : x.date), null);
  return { total, left, paid, payments, last, done: left !== null && Number(left) === 0, some: Number(paid) > 0 };
}

/** «Falta cobrar S/ 65.00 de S/ 120.00» (o «Ya te pagaron todo»), si todas están confirmadas y en una moneda. */
function owedSummary(debts: Line[], states: ReturnType<typeof debtState>[], owesMe: boolean, lang: string) {
  const first = debts[0];
  if (!first || !debts.every((l) => l.currency === first.currency) || !states.every((x) => x.left !== null)) return null;
  const money = (v: string) => formatAmount(v, symbolOf(first.currency), lang);
  const total = states.reduce((a, x) => add(a, x.total), "0");
  const left = states.reduce((a, x) => add(a, x.left ?? "0"), "0");
  const text = Number(left) === 0 ? (owesMe ? "Ya te pagaron todo" : "Ya pagaste todo")
    : `${owesMe ? "Falta cobrar" : "Falta pagar"} ${money(left)} de ${money(total)}`;
  return { text, total, left };
}

/** Lo que falta de una parte, con «por cobrar» (o «por pagar») debajo. */
function LeftAmount({ amount, owesMe }: { amount: string; owesMe: boolean }) {
  return (
    <span className="flex flex-col items-end">
      <span className="tabular-nums">{amount}</span>
      <span className="text-caption text-muted-foreground">{owesMe ? "por cobrar" : "por pagar"}</span>
    </span>
  );
}

export function SharedDebts({ debts, settled, owesMe, label, lang, onPick }: {
  debts: Line[];
  settled: Settled[];
  owesMe: boolean;
  label: string;
  lang: string;
  onPick: (l: Line) => void;
}) {
  const money = (v: string, l: Line) => formatAmount(v, symbolOf(l.currency), lang);
  const states = debts.map((l) => debtState(l, settled));
  const sum = owedSummary(debts, states, owesMe, lang);
  return (
    <section aria-label={label} className="flex flex-col border-b border-border py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-caption text-muted-foreground">{label}</h2>
        {sum && <span className="text-caption font-semibold tabular-nums">{sum.text}</span>}
      </div>
      {sum && Number(sum.left) > 0 && <ProgressBar value={Number(subtract(sum.total, sum.left))} max={Number(sum.total)} tone="income" className="mt-1.5" />}
      {debts.map((l, i) => {
        const x = states[i]!;
        const m = maturityText(l);
        return (
          <Row key={l.line_id} onClick={() => onPick(l)}
            leading={x.done
              ? <span aria-hidden="true" className="grid size-8 flex-none place-items-center rounded-full bg-income-soft text-income"><Icon name="check" size="sm" fill /></span>
              : <Avatar name={l.partner} size={32} />}
            title={l.partner}
            // El estado puede bajar a una segunda línea en lugar de cortarse (a 320 px)
            subtitle={<span className="whitespace-normal">{x.done
              ? <span className="font-semibold text-income">{owesMe ? "Te pagó todo" : "Le pagaste todo"}{x.last ? ` el ${shortDate(x.last)}` : ""}</span>
              : x.some ? `${owesMe ? "Te pagó" : "Le pagaste"} ${money(x.paid, l)}`
              : <span className={m?.late ? "text-attention" : undefined}>{m?.text ?? "Sin fecha de vencimiento"}</span>}</span>}
            trailing={
              <>
                {/* Quien pagó una parte: lo que falta, con «por cobrar» debajo (como antes «Poner») */}
                {x.some && !x.done
                  ? <LeftAmount amount={money(x.left!, l)} owesMe={owesMe} />
                  : <span className={`tabular-nums ${x.done ? "text-muted-foreground" : ""}`}>{money(x.total, l)}</span>}
                <Icon name="chevron_right" size="md" className="text-muted-foreground" />
              </>
            } />
        );
      })}
    </section>
  );
}

/** La hoja de una persona del gasto compartido: lo que pagó, lo que falta y qué hacer. */
export function SharedDebtSheet({ open, line, settled, owesMe, title, heading, lang, onClose, onDate }: {
  open: boolean;
  /** Sigue puesta mientras la hoja baja al cerrarse. */
  line: Line | null;
  settled: Settled[];
  owesMe: boolean;
  /** El título de la hoja; si no viene, el nombre de la persona. */
  title?: string;
  /** Qué es esta deuda: «Su parte de «Pollada»», «Parte 2 de 3»… */
  heading: string;
  lang: string;
  onClose: () => void;
  onDate: (l: Line) => void;
}) {
  const panel = usePanel();
  const l = line;
  const x = l ? debtState(l, settled) : null;
  const money = (v: string) => (l ? formatAmount(v, symbolOf(l.currency), lang) : v);
  const first = l?.partner?.split(" ")[0] ?? "";
  const m = l ? maturityText(l) : null;
  return (
    <Sheet title={title ?? l?.partner ?? ""} open={open && !!l} onClose={onClose}>
      {l && x && (
        <div className="mx-3 flex flex-col gap-3 pb-1">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 text-caption text-muted-foreground">{heading}</span>
            <span className="flex-none font-semibold tabular-nums">{x.done ? money(x.total) : x.some ? `Faltan ${money(x.left!)}` : money(x.total)}</span>
          </div>
          {x.payments.length > 0 && (
            <div className="flex flex-col">
              <span className="text-label text-muted-foreground">{owesMe ? "Te pagó" : "Le pagaste"}</span>
              {x.payments.map((p) => (
                <Link key={p.line_id} to={`/movimientos/${p.move_id}`} onClick={onClose} className="flex min-h-11 items-center gap-3">
                  <span className="min-w-0 flex-1 truncate font-semibold">{p.ref}</span>
                  <span className="text-caption text-muted-foreground">{shortDate(p.date)}</span>
                  <span className="tabular-nums">{money(p.amount)}</span>
                </Link>
              ))}
            </div>
          )}
          {x.done ? (
            <span className="flex items-center gap-2 font-semibold text-income">
              <Icon name="check_circle" fill />{owesMe ? `${first} ya te pagó su parte` : `Ya le pagaste a ${first} tu parte`}
            </span>
          ) : (
            <>
              {m && <span className={`text-caption ${m.late ? "text-attention" : "text-muted-foreground"}`}>{m.text}</span>}
              {x.left !== null && (
                <PrimaryLink to={`/registrar/persona/${owesMe ? "collect" : "repay"}?persona=${l.partner_id}&deuda=${l.line_id}&monto=${x.left}`}
                  state={panel} onClick={onClose}>
                  {owesMe ? "Registrar que te pagó" : "Registrar que le pagaste"}
                </PrimaryLink>
              )}
              <Button variant="secondary" start="event" onClick={() => onDate(l)}>
                {m ? "Cambiar vencimiento" : "Poner vencimiento"}
              </Button>
            </>
          )}
          <Link to={`/personas/${l.partner_id}`} onClick={onClose}
            className="flex min-h-11 items-center justify-center text-body-sm font-semibold text-primary-strong underline">
            Ver a {first}
          </Link>
        </div>
      )}
    </Sheet>
  );
}

/** Lo que te deben (o debes) por un préstamo o de antes de PPM: cada parte con su vencimiento y su estado.
 *  Confirmada, se toca y abre la hoja de arriba; por confirmar, abre directo el vencimiento. */
export function DebtParts({ debts, settled, lang, onPick, onDate }: {
  debts: Line[];
  settled: Settled[];
  lang: string;
  onPick: (l: Line, k: number) => void;
  onDate: (l: Line) => void;
}) {
  const states = debts.map((l) => debtState(l, settled));
  const owesMe = debts.every((l) => Number(l.debit) > 0);
  const sum = debts.length > 1 && states.some((x) => x.some) ? owedSummary(debts, states, owesMe, lang) : null;
  return (
    <section aria-label="Vencimiento" className="mt-1 flex flex-col">
      {sum && (
        <div className="flex flex-col gap-1.5 border-b border-border py-2">
          <span className="text-caption font-semibold tabular-nums">{sum.text}</span>
          {Number(sum.left) > 0 && <ProgressBar value={Number(subtract(sum.total, sum.left))} max={Number(sum.total)} tone="income" />}
        </div>
      )}
      {debts.map((l, k) => {
        const x = states[k]!;
        const m = maturityText(l);
        const mine = Number(l.debit) > 0;
        const money = (v: string) => formatAmount(v, symbolOf(l.currency), lang);
        const draft = x.left === null;
        return (
          <button key={l.line_id} type="button" onClick={() => (draft ? onDate(l) : onPick(l, k))}
            className="flex min-h-row-sm items-center gap-3 border-b border-border py-2 text-left">
            {x.done
              ? <Icon name="check_circle" fill className="w-9 text-center text-income" />
              : <Icon name={m?.late ? "schedule" : "event_available"} className={`w-9 text-center ${m?.late ? "text-attention" : "text-muted-foreground"}`} />}
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-caption text-muted-foreground">{debts.length > 1 ? `Parte ${k + 1} de ${debts.length}` : "Vence"}</span>
              {x.done
                ? <span className="font-semibold text-income">{mine ? "Te pagó todo" : "Le pagaste todo"}{x.last ? ` el ${shortDate(x.last)}` : ""}</span>
                : <span className={`font-semibold ${m?.late ? "text-attention" : ""}`}>{m?.text ?? "Sin fecha de vencimiento"}</span>}
              {x.some && !x.done && <span className="text-caption text-muted-foreground">{mine ? "Te pagó" : "Le pagaste"} {money(x.paid)}</span>}
            </span>
            {/* Con varias partes, el monto de cada una a la derecha (caso 9, opción C); si pagó una parte, lo que falta */}
            {x.some && !x.done ? <LeftAmount amount={money(x.left!)} owesMe={mine} />
              : debts.length > 1 && <span className={`tabular-nums ${x.done ? "text-muted-foreground" : ""}`}>{money(x.total)}</span>}
            {draft
              ? <span className="text-caption font-semibold text-primary-strong">{m ? "Cambiar" : "Poner"}</span>
              : <Icon name="chevron_right" size="md" className="text-muted-foreground" />}
          </button>
        );
      })}
    </section>
  );
}
