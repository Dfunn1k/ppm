// C3 · Cuotas de antes de PPM: una compra en cuotas que ya venías pagando. Se anotan solo las cuotas
// que todavía no te facturan (la del último estado de cuenta ya está en lo que toca pagar). No es un
// gasto de este mes: queda como lo que debes desde antes y se factura desde el próximo corte. «¿De cuántas
// era?» le da a cada cuota su número real («3 de 3»), el que trae el estado de cuenta (decisión «Cuotas de
// antes de PPM con su número real», boceto Caso29).
import { useState } from "react";
import { useNavigate, useParams } from "react-router";

import { useCard, useCardInstallments, useMe } from "@/api/hooks";
import { RateField, useRateInput } from "@/components/RateField";
import { CurrencyChoice } from "@/components/Sheet";
import { ErrorAlert, Icon, LineField, PrimaryButton, Screen, Spinner } from "@/components/ui";
import { installmentClosings } from "@/lib/cards";
import { shortDate, todayISO } from "@/lib/dates";
import { amountInput } from "@/lib/amountInput";
import { currencyOption, decimalsOf, formatAmount, multiply, parseAmount, symbolOf } from "@/lib/money";
import { FormHeader } from "@/pages/cuentas/Nueva";

export function CuotasAntes() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const me = useMe().data;
  const card = useCard(id);
  const add = useCardInstallments(id);
  const [what, setWhat] = useState("");
  const [currency, setCurrency] = useState(me?.currency ?? "PEN");
  const [each, setEach] = useState("");
  const [n, setN] = useState(4);
  // De cuántas era la compra: sigue a las que faltan mientras no la toques, y nunca es menos
  const [of, setOf] = useState<number | null>(null);
  const total = Math.max(of ?? n, n);
  const first = total - n + 1;
  const [problem, setProblem] = useState<string | null>(null);
  const base = me?.currency ?? "PEN";
  const rate = useRateInput(currency, base, todayISO(), "sell");
  if (!me?.currency || card.isPending) return <Spinner />;
  if (card.isError) return <Screen><ErrorAlert>{card.error.message}</ErrorAlert></Screen>;

  const d = card.data;
  const lang = me.lang ?? "es-PE";
  const foreign = currency !== base;
  const value = parseAmount(each || "", lang);
  const closings = installmentClosings(d.next_closing, n, d.closing_day);
  const owed = value ? multiply(value, String(n)) : null;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setProblem(null);
    if (!what.trim()) return setProblem("Escribe qué compraste, como Laptop");
    if (!value || Number(value) <= 0) return setProblem("Escribe el capital de cada cuota");
    if (foreign && !(Number(rate.value) > 0)) return setProblem("Escribe el tipo de cambio, como 3.762");
    add.mutate({ currency, each: value, n, of: total, ref: what.trim(), rate: foreign ? rate.value.trim() : null },
      { onSuccess: () => navigate(`/tarjetas/${id}`, { replace: true }) });
  };

  return (
    <Screen className="pt-4">
      <FormHeader back={`/tarjetas/${id}`} label={d.account.name} />
      <form noValidate onSubmit={submit} className="flex flex-1 flex-col">
        <h1 className="mt-2 text-title-hero">Cuotas de antes de PPM</h1>
        <p className="mt-3 text-muted-foreground">
          Una compra en cuotas que ya venías pagando. Anota solo las cuotas que todavía no te facturan: la de tu último
          estado de cuenta ya está en lo que toca pagar.
        </p>

        <div className="mt-5 flex flex-col gap-5">
          <LineField label="¿Qué compraste?" placeholder="Laptop" maxLength={120} value={what} onChange={(e) => setWhat(e.target.value)} />
          {me.currencies.length > 1 && (
            <CurrencyChoice label="Moneda" size="sm" value={currency} onChange={setCurrency}
              options={me.currencies.map(currencyOption)} />
          )}
          <LineField label="¿Cuánto es el capital de cada cuota?" placeholder="0.00" {...amountInput(each, setEach, { lang, decimals: decimalsOf(currency) })}
            className="text-amount-xl tabular-nums" />
          <div className="grid grid-cols-2 gap-4">
            <Stepper id="faltan" label="¿Cuántas faltan?" value={n} less="Una menos" more="Una más"
              onChange={(v) => setN(Math.min(59, Math.max(1, v)))} />
            <Stepper id="era" label="¿De cuántas era?" value={total} less="Una cuota menos en la compra" more="Una cuota más en la compra"
              onChange={(v) => setOf(Math.min(60, Math.max(n, v)))} />
          </div>
          {foreign && <RateField input={rate} currency={currency} side="sell" />}
        </div>

        {owed && (
          <div role="status" className="mt-5 flex flex-col gap-1 rounded-lg bg-muted p-3.5 tabular-nums">
            <span className="font-semibold">Le debes {formatAmount(owed, symbolOf(currency), lang)} al banco{what.trim() ? ` por ${what.trim().toLowerCase()}` : ""}</span>
            <span className="text-caption text-muted-foreground">
              {n === 1 ? `La cuota ${first} de ${total}, de ${formatAmount(value!, symbolOf(currency), lang)}, en el corte del ${shortDate(closings[0]!)}.`
                : `Las cuotas ${first} a ${total} de ${total}, de ${formatAmount(value!, symbolOf(currency), lang)}: la primera llega en el corte del ${shortDate(closings[0]!)} y la última el ${shortDate(closings.at(-1)!)}.`}
            </span>
          </div>
        )}
        <span className="mt-2.5 text-caption text-muted-foreground">Solo el capital, sin intereses: es lo que ocupa tu línea. No cuenta como gasto de este mes: la compra fue antes de PPM. Tus cuentas no se mueven.</span>

        <div className="min-h-6 flex-1" />
        <div className="flex flex-col gap-3">
          {(problem || add.error) && <ErrorAlert>{problem ?? add.error?.message}</ErrorAlert>}
          <PrimaryButton pending={add.isPending}>{n === 1 ? "Agregar 1 cuota" : `Agregar ${n} cuotas`}</PrimaryButton>
        </div>
      </form>
    </Screen>
  );
}


/** Un número que se cambia con − y +: cuántas cuotas faltan, o de cuántas era la compra. */
function Stepper({ id, label, value, less, more, onChange }: {
  id: string; label: string; value: number; less: string; more: string; onChange: (v: number) => void;
}) {
  const step = "hit-area grid size-9 place-items-center rounded-full border border-border hover:bg-muted";
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span id={id} className="text-caption font-semibold">{label}</span>
      <div role="group" aria-labelledby={id} className="flex h-11 items-center justify-between line-field border-b-2 border-input-line">
        <button type="button" aria-label={less} onClick={() => onChange(value - 1)} className={step}><Icon name="remove" /></button>
        <span className="text-amount-xl tabular-nums">{value}</span>
        <button type="button" aria-label={more} onClick={() => onChange(value + 1)} className={step}><Icon name="add" /></button>
      </div>
    </div>
  );
}
