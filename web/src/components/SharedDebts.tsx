// «Te deben» (o «Le debes») de un gasto compartido: cada persona con su parte y si ya pagó, lo que falta
// cobrar del total y, al tocar a una, la hoja para registrar su pago, ponerle vencimiento o verla
// (decisión «Quién ya pagó en un gasto compartido», boceto Caso24, opción C, 29-nov).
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

export function SharedDebts({ debts, settled, owesMe, label, lang, onPick }: {
  debts: Line[];
  settled: Settled[];
  owesMe: boolean;
  label: string;
  lang: string;
  onPick: (l: Line) => void;
}) {
  const money = (v: string, l: Line) => formatAmount(v, symbolOf(l.currency), lang);
  // Lo que falta del total: solo si todas están confirmadas y en la misma moneda
  const states = debts.map((l) => debtState(l, settled));
  const same = debts.every((l) => l.currency === debts[0]?.currency) && states.every((x) => x.left !== null);
  const total = states.reduce((a, x) => add(a, x.total), "0");
  const left = states.reduce((a, x) => add(a, x.left ?? "0"), "0");
  const summary = !same || !debts[0] ? null
    : Number(left) === 0 ? (owesMe ? "Ya te pagaron todo" : "Ya pagaste todo")
    : `${owesMe ? "Falta cobrar" : "Falta pagar"} ${money(left, debts[0])} de ${money(total, debts[0])}`;
  return (
    <section aria-label={label} className="flex flex-col border-b border-border py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-caption text-muted-foreground">{label}</h2>
        {summary && <span className="text-caption font-semibold tabular-nums">{summary}</span>}
      </div>
      {summary && Number(left) > 0 && <ProgressBar value={Number(subtract(total, left))} max={Number(total)} tone="income" className="mt-1.5" />}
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
                <span className="flex flex-col items-end">
                  <span className={`tabular-nums ${x.done ? "text-muted-foreground" : ""}`}>{money(x.some && !x.done ? x.left! : x.total, l)}</span>
                  {x.some && !x.done && <span className="text-caption text-muted-foreground">{owesMe ? "por cobrar" : "por pagar"}</span>}
                </span>
                <Icon name="chevron_right" size="md" className="text-muted-foreground" />
              </>
            } />
        );
      })}
    </section>
  );
}

/** La hoja de una persona del gasto compartido: lo que pagó, lo que falta y qué hacer. */
export function SharedDebtSheet({ open, line, settled, owesMe, title, lang, onClose, onDate }: {
  open: boolean;
  /** Sigue puesta mientras la hoja baja al cerrarse. */
  line: Line | null;
  settled: Settled[];
  owesMe: boolean;
  title: string;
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
    <Sheet title={l?.partner ?? ""} open={open && !!l} onClose={onClose}>
      {l && x && (
        <div className="mx-3 flex flex-col gap-3 pb-1">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 text-caption text-muted-foreground">Su parte de «{title}»</span>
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
