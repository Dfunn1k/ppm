// Pago dirigido a las cuotas (boceto Caso44, 20-dic): como «Dirigir Pago» del BCP, un pago a la tarjeta
// que se le dice al banco para qué compra fue. Se pide lo que pagaste, la fecha, de qué cuenta y cómo lo
// aplicó el banco; «Así quedan» muestra cada cuota que falta facturar como una barra antes de registrar.
// El cronograma de la compra (y lo que te debe la otra persona) no cambia.
// La cuota del ciclo en que pagas el banco igual la cobra entera: el pago baja las que siguen. Si tu banco la
// descontó, se apaga el interruptor (decisión «Pago dirigido y la cuota del mes», 31-dic).
// Con interés, pagar antes hace que el banco cobre menos: se pide lo que dice el banco (la cuota nueva, o
// cuánto falta si quita cuotas) y se ve el interés que ya no llega. PPM no lo calcula.
import { useState } from "react";
import { Link } from "react-router";

import { type MoveDetail, useAccounts, useDeleteMove, useMe, usePrepayPlan } from "@/api/hooks";
import { DateField } from "@/components/DateSheet";
import { Sheet, SheetSelect } from "@/components/Sheet";
import { ErrorAlert, Icon, LineField, PrimaryButton, Status, SwitchRow } from "@/components/ui";
import { amountInput } from "@/lib/amountInput";
import { shortDate, todayISO } from "@/lib/dates";
import { add, decimalsOf, formatAmount, isNegative, multiply, parseAmount, subtract, symbolOf } from "@/lib/money";
import { type PrepayMode, splitPrepayment } from "@/lib/prepay";

type Plan = NonNullable<MoveDetail["plan"]>;

const MODES: [PrepayMode, string, string][] = [
  ["next", "Adelanta las próximas", "Quedan pagadas las que siguen; los cortes no cambian"],
  ["fewer", "Menos cuotas", "Tapa desde la última: terminas antes"],
  ["smaller", "Cuotas más chicas", "Lo que falta se reparte entre las que quedan"],
];

export function PrepayPlanSheet({ plan, since, open, onClose }: { plan: Plan; since: string; open: boolean; onClose: () => void }) {
  const me = useMe().data;
  const overview = useAccounts().data;
  const prepay = usePrepayPlan(plan.plan_id ?? 0);
  const lang = me?.lang ?? "es-PE";
  const cur = plan.currency;
  const money = (v: string) => formatAmount(v, symbolOf(cur), lang);

  const [typed, setTyped] = useState("");
  const [date, setDate] = useState(todayISO());
  const [accountId, setAccountId] = useState<string | null>(null);
  const [mode, setMode] = useState<PrepayMode>("next");
  const [bank, setBank] = useState("");     // con interés: lo que dice el banco
  const [billsCurrent, setBillsCurrent] = useState(true);   // el banco igual cobra la cuota del ciclo en que pagaste
  const [problem, setProblem] = useState<string | null>(null);

  const sources = (overview?.have ?? []).filter((a) => ["cash", "bank"].includes(a.kind) && a.currency === cur)
    .sort((x, y) => Number(x.kind !== "bank") - Number(y.kind !== "bank"));
  const source = accountId ?? (sources[0] ? String(sources[0].id) : "");

  // Las cuotas que el banco aún va a cobrar (la API las numera con su número real)
  const open_ = plan.lines.filter((x) => !x.billed && !x.canceled && Number(x.principal) > Number(x.prepaid ?? "0"))
    .map((x) => ({ seq: x.sequence, month: shortDate(x.closing_date).split(" ").at(-1) ?? "", left: subtract(x.principal, x.prepaid ?? "0.00"), closing: x.closing_date }));
  const amount = parseAmount(typed, lang);
  // La del ciclo de la fecha del pago: la primera que cierra ese día o después. Si es la única, no hay a cuál pasarlo
  const first = plan.lines.find((x) => x.closing_date >= date)?.sequence;
  const current = open_.length > 1 ? open_.find((x) => x.seq === first) : undefined;
  const aside = billsCurrent ? current : undefined;
  const payable = open_.filter((x) => x !== aside);
  const room = aside ? subtract(plan.remaining, aside.left) : plan.remaining;
  const top = Math.max(...open_.map((x) => Number(x.left)), 0.01);
  const plain = amount && Number(amount) <= Number(plan.remaining) ? subtract(plan.remaining, amount) : plan.remaining;
  // Al adelantar las próximas el banco no recalcula: solo se pide en las otras dos
  const asks = plan.has_interest && mode !== "next";
  const said = asks ? parseAmount(bank, lang) : null;
  const remaining = said && (mode === "smaller" ? add(multiply(said, String(payable.length)), aside?.left ?? "0.00") : said);
  const saved = remaining && !isNegative(subtract(plain, remaining)) ? subtract(plain, remaining) : "0.00";
  const cut = new Map(amount ? splitPrepayment(payable.map((x) => [x.seq, x.left]), add(amount, saved), mode) : []);
  const after = cut.size ? subtract(plain, saved) : plan.remaining;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setProblem(null);
    if (!amount || Number(amount) <= 0) return setProblem("Escribe lo que pagaste");
    if (Number(amount) > Number(plan.remaining)) return setProblem(`No puede pasar de lo que falta facturar: ${money(plan.remaining)}`);
    if (Number(amount) > Number(room)) return setProblem(`Con la cuota del mes aparte, no puede pasar de ${money(room)}`);
    if (!source) return setProblem(`No tienes una cuenta en ${cur} para pagar`);
    if (asks && !remaining) return setProblem(mode === "smaller" ? "Escribe la cuota nueva que dice el banco" : "Escribe cuánto falta según el banco");
    if (remaining && isNegative(subtract(plain, remaining))) return setProblem(`Con ese pago no pueden faltar más de ${money(plain)}`);
    prepay.mutate({ amount, date, account_id: Number(source), mode, remaining: remaining ?? undefined, bills_current: !!aside }, { onSuccess: onClose });
  };

  return (
    <Sheet title="Pago dirigido a las cuotas" open={open} onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-4 px-3">
        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1.5 text-caption font-semibold">
            Lo que pagaste
            <span className="flex h-11 items-center gap-1.5 line-field border-b-2 border-input-line">
              <span aria-hidden="true" className="text-muted-foreground">{symbolOf(cur)}</span>
              <input {...amountInput(typed, setTyped, { lang, decimals: decimalsOf(cur) })} placeholder="0.00"
                className="h-10 min-w-0 flex-1 border-0 bg-transparent p-0 text-body-lg tabular-nums" />
            </span>
          </label>
          <DateField label="Fecha" value={date} onChange={setDate} max={todayISO()} min={since} booked sheetTitle="¿Cuándo lo pagaste?" />
        </div>

        <SheetSelect label="Desde" sheetTitle="¿De qué cuenta lo pagaste?" value={source} onChange={setAccountId}
          options={sources.map((a) => ({ value: String(a.id), label: a.name, hint: formatAmount(a.balances[0]?.amount ?? "0.00", symbolOf(cur), lang) }))} />

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-label text-muted-foreground">¿Cómo lo aplicó el banco?</legend>
          {MODES.map(([value, label, hint]) => (
            <label key={value}
              className={`flex min-h-14 cursor-pointer items-center gap-3 rounded-lg px-3.5 py-2.5 ${mode === value ? "border-2 border-primary" : "border border-border"}`}>
              <input type="radio" name="modo" checked={mode === value} onChange={() => { setMode(value); setBank(""); setProblem(null); }} className="size-5 accent-primary" />
              <span className="flex flex-1 flex-col">
                <span className="font-semibold">{label}</span>
                <span className="text-caption text-muted-foreground">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>

        {asks && (
          <LineField label={mode === "smaller" ? "La cuota nueva, según el banco" : "Lo que falta en total, según el banco"}
            hint="Al pagar antes, el banco te cobra menos interés. El monto sale en su app."
            {...amountInput(bank, (v) => { setBank(v); setProblem(null); }, { lang, decimals: decimalsOf(cur) })} placeholder="0.00" />
        )}

        {current && (
          <SwitchRow title="El banco igual cobra la cuota del mes" strong
            hint={`${money(current.left)} en el corte del ${shortDate(current.closing)}. Es lo normal: tu pago baja las que siguen.`}
            checked={billsCurrent} onChange={(v) => { setBillsCurrent(v); setProblem(null); }} />
        )}

        <section aria-label="Así quedan las cuotas" className="flex flex-col gap-2 rounded-lg bg-muted p-3.5">
          <span className="flex justify-between text-label text-muted-foreground tabular-nums">
            <span>Así quedan</span><span>Faltan {money(after)}</span>
          </span>
          <ol className="grid auto-cols-fr grid-flow-col items-end gap-1.5">
            {open_.map((x) => {
              const left = subtract(x.left, cut.get(x.seq) ?? "0.00");
              const paid = Number(left) === 0;
              return (
                <li key={x.seq} className="flex flex-col items-center gap-1"
                  aria-label={`Cuota ${x.seq}, corte de ${x.month}: ${paid ? "pagada" : money(left)}`}>
                  <span aria-hidden="true" className="text-caption-sm font-semibold tabular-nums">{paid ? "✓" : Math.round(Number(left))}</span>
                  <span aria-hidden="true" className="flex h-14 w-full items-end overflow-hidden rounded-sm bg-border">
                    {/* El alto es lo que queda de la cuota frente a la más alta: un valor dinámico */}
                    <span className="w-full bg-primary" style={{ height: `${Math.round((Number(left) / top) * 100)}%` }} />
                  </span>
                  <span aria-hidden="true" className="text-caption-sm text-muted-foreground">{x.month}</span>
                </li>
              );
            })}
          </ol>
          {Number(saved) > 0 && cut.size > 0 && (
            <span className="text-caption font-semibold text-income">Te ahorras {money(saved)} de interés.</span>
          )}
          {plan.prepayments.length === 0 && plan.lines.some((x) => x.billed) && (
            <span className="text-caption text-muted-foreground">Las cuotas facturadas no cambian.</span>
          )}
        </section>

        {(problem || prepay.error) && <ErrorAlert>{problem ?? prepay.error?.message}</ErrorAlert>}
        <PrimaryButton pending={prepay.isPending}>Registrar el pago</PrimaryButton>
      </form>
    </Sheet>
  );
}

const MODE_DONE: Record<PrepayMode, string> = {
  next: "Adelantó las próximas cuotas",
  fewer: "Quitó cuotas del final",
  smaller: "Achicó las cuotas que quedaban",
};

/** Un pago dirigido ya registrado, debajo de las cuotas: cuándo, cuánto, desde dónde y «Deshacer». */
export function PrepaymentNote({ p, currency, lang }: { p: Plan["prepayments"][number]; currency: string; lang: string }) {
  const undo = useDeleteMove(p.move_id);
  return (
    <div className="flex flex-col gap-1 rounded-lg bg-muted p-3.5">
      <span className="flex items-center gap-2.5">
        <Icon name="call_split" />
        <span className="flex-1 font-semibold">Pago dirigido del {shortDate(p.date)}</span>
        <span className="font-semibold tabular-nums">{formatAmount(p.amount, symbolOf(currency), lang)}</span>
      </span>
      {p.pending ? <Status icon="schedule" attention>Por confirmar: las cuotas cambian cuando lo confirmes</Status> : (
        <span className="text-caption text-muted-foreground">
          Desde {p.account}. {MODE_DONE[p.mode]}.{Number(p.interest) > 0 && ` Te ahorraste ${formatAmount(p.interest, symbolOf(currency), lang)} de interés.`}
        </span>
      )}
      {undo.error && <ErrorAlert>{undo.error.message}</ErrorAlert>}
      {p.pending ? (
        <Link to={`/movimientos/${p.move_id}`} className="mt-1 inline-flex min-h-control items-center self-start text-body-sm font-semibold underline">Ver el pago</Link>
      ) : (
        <button type="button" disabled={undo.isPending} onClick={() => undo.mutate()}
          className="mt-1 min-h-control self-start text-body-sm font-semibold underline">
          Deshacer
        </button>
      )}
    </div>
  );
}
