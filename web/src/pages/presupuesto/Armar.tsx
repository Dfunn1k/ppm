// Armar o cambiar el presupuesto (boceto Caso30, sección 2): desde qué mes vale, el tope y su reparto.
// Cada grupo lleva un monto entero (cuenta todas sus categorías) o, abierto, uno por categoría; nunca
// los dos. Cada uno muestra su promedio y «Llenar con mis promedios» los pone. Abajo, siempre a la
// vista, cuánto repartiste y cuánto queda para ahorrar. El tope no mira tus cuentas: se arma antes de
// cobrar.
import { useState } from "react";
import { useNavigate } from "react-router";

import { type BudgetGroup, type BudgetMonth, useBudget, useSaveBudget } from "@/api/hooks";
import { Button, buttonVariants } from "@/components/Button";
import { CategoryChip } from "@/components/CategorySheet";
import { BackLink } from "@/components/PageHeader";
import { Segmented } from "@/components/Sheet";
import { ListSkeleton } from "@/components/Skeleton";
import { ErrorAlert, Facts, Icon, LineField } from "@/components/ui";
import { todayISO } from "@/lib/dates";
import { add, formatNumber, isNegative, parseAmount, subtract } from "@/lib/money";
import { monthOnly } from "@/lib/months";
import { cn } from "@/lib/utils";

import { abs, addMonth, Heading, useBudgetMonth, useMoney, withMonth } from "./common";

export function Armar() {
  const [viewed] = useBudgetMonth();
  const now = todayISO().slice(0, 7);
  const first = viewed > now ? viewed : now;
  const budget = useBudget(first);
  if (budget.isPending) return <ListSkeleton title="Tu presupuesto" />;
  if (budget.isError) return <main className="mx-auto max-w-md px-6 pt-8"><ErrorAlert>{budget.error.message}</ErrorAlert></main>;
  return <Form budget={budget.data} first={first} back={withMonth("/presupuesto", viewed)} />;
}

const shown = (g: BudgetGroup) => g.active || g.planned !== null || g.children.some((c) => c.planned !== null);

function Form({ budget: b, first, back }: { budget: BudgetMonth; first: string; back: string }) {
  const { lang, money } = useMoney();
  const navigate = useNavigate();
  const save = useSaveBudget();
  const now = todayISO().slice(0, 7);
  const months = [...new Set([now, addMonth(now, 1), first])].sort();
  const groups = b.groups.filter(shown);
  const fmt = (v: string | null) => (v === null ? "" : formatNumber(v, lang));

  const [since, setSince] = useState(first);
  const [cap, setCap] = useState(b.plan_from ? fmt(b.amount) : "");
  const [split, setSplit] = useState<Record<number, boolean>>(
    Object.fromEntries(groups.map((g) => [g.id, g.planned === null && g.children.some((c) => c.planned !== null)])));
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [values, setValues] = useState<Record<number, string>>(Object.fromEntries([
    ...groups.map((g) => [g.id, fmt(g.planned)] as const),
    ...groups.flatMap((g) => g.children.map((c) => [c.id, fmt(c.planned)] as const)),
  ]));

  const parse = (v: string | undefined) => ((v ?? "").trim() === "" ? "0.00" : parseAmount(v!, lang));
  const lines: { account_id: number; amount: string }[] = [];
  let bad = false;
  for (const g of groups) {
    const ids = split[g.id] && g.children.length > 0 ? g.children.map((c) => c.id) : [g.id];
    for (const id of ids) {
      const a = parse(values[id]);
      if (a === null || isNegative(a)) bad = true;
      else if (Number(a) > 0) lines.push({ account_id: id, amount: a });
    }
  }
  const tope = parse(cap);
  if (tope === null || isNegative(tope)) bad = true;
  const planned = lines.reduce((s, l) => add(s, l.amount), "0.00");
  const toSave = subtract(tope ?? "0.00", planned);

  const groupSum = (g: BudgetGroup) => g.children.reduce((s, c) => add(s, parse(values[c.id]) ?? "0.00"), "0.00");
  const fill = () => {
    const next = { ...values };
    for (const g of groups) {
      if (split[g.id]) for (const c of g.children) next[c.id] = Number(c.average) > 0 ? fmt(c.average) : next[c.id] ?? "";
      else if (Number(g.average) > 0) next[g.id] = fmt(g.average);
    }
    setValues(next);
    if (cap.trim() === "" && Number(b.averages.total) > 0) setCap(fmt(b.averages.total));
  };
  const a = b.averages;
  const name = (d: string) => monthOnly(d.slice(0, 7)).toLowerCase();
  const period = a.months === 0 ? null : a.months === 1 ? name(a.first!) : `${name(a.first!)} a ${name(a.last!)}`;
  const submit = () => save.mutate({ date_from: since, amount: tope!, lines }, {
    onSuccess: () => navigate(withMonth("/presupuesto", since), { replace: true }),
  });
  const input = (id: number, label: string) => (
    <input inputMode="decimal" autoComplete="off" placeholder="0.00" aria-label={label}
      value={values[id] ?? ""} onChange={(e) => setValues({ ...values, [id]: e.target.value })}
      aria-invalid={parse(values[id]) === null ? true : undefined}
      className="h-control w-28 flex-none rounded-md border border-border bg-background px-3 text-right font-semibold tabular-nums aria-invalid:border-destructive" />
  );
  const avgText = (avg: string) => (Number(avg) > 0 ? `Promedio ${money(avg)}` : "Sin gastos");

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 lg:max-w-160 lg:px-14 lg:pt-8">
      <div className="-mx-2.5 flex min-h-control items-center">
        <BackLink to={back} label="Volver al presupuesto" />
      </div>
      <h1 className="mt-2 text-title-1">Tu presupuesto</h1>

      <div className="mt-5">
        <Segmented label="¿Desde qué mes?" value={since} onChange={setSince} options={months.map((m) => ({ value: m, label: monthOnly(m) }))} />
        <span className="mt-1.5 block text-caption text-muted-foreground">
          Se repite cada mes hasta que lo cambies.{since > now ? ` ${monthOnly(addMonth(since, -1))} y los meses de antes no cambian.` : " Los meses que pasaron no cambian."}
        </span>
      </div>
      <div className="mt-5">
        <LineField label="¿Cuánto vas a gastar al mes?" inputMode="decimal" placeholder="0.00" autoComplete="off" value={cap}
          onChange={(e) => setCap(e.target.value)} className="text-amount-xl tabular-nums"
          error={tope === null ? "Escribe el monto con números" : undefined}
          hint={a.months > 1 ? `Tus gastos promedian ${money(a.total)} al mes (${period}).` : a.months === 1 ? `Tus gastos de ${period}: ${money(a.total)}.` : undefined} />
      </div>

      <Heading label="Repártelo" right="Promedio en gris" />
      <button type="button" onClick={fill} className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "mt-1 mb-2 self-start gap-1.5 text-body")}>
        <Icon name="auto_fix_high" />Llenar con mis promedios
      </button>
      {groups.map((g) => {
        const isOpen = open[g.id] ?? false;
        const bySplit = split[g.id] && g.children.length > 0;
        return (
          <div key={g.id} className="flex flex-col border-b border-border">
            <div className="flex min-h-row items-center gap-3 py-2">
              <CategoryChip category={{ icon: g.icon, color: g.color ?? 0 }} />
              {g.children.length > 0 ? (
                <button type="button" aria-expanded={isOpen} onClick={() => setOpen({ ...open, [g.id]: !isOpen })}
                  className="flex min-h-control min-w-0 flex-1 flex-col items-start text-left">
                  <span className="flex max-w-full items-center gap-0.5">
                    <span className="truncate font-semibold">{g.name}</span>
                    <Icon name={isOpen ? "expand_less" : "expand_more"} className="flex-none text-muted-foreground" />
                  </span>
                  <span className="text-caption text-muted-foreground tabular-nums">{avgText(g.average)}</span>
                </button>
              ) : (
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate font-semibold">{g.name}</span>
                  <span className="text-caption text-muted-foreground tabular-nums">{avgText(g.average)}</span>
                </span>
              )}
              {bySplit
                ? <span className="w-28 flex-none px-3 text-right font-semibold text-muted-foreground tabular-nums" aria-label={`${g.name}, la suma de sus categorías`}>{formatNumber(groupSum(g), lang)}</span>
                : input(g.id, `Para ${g.name}`)}
            </div>
            {isOpen && (
              <div className="flex flex-col pb-2 pl-12">
                <Segmented size="sm" label={`¿Cómo repartes ${g.name}?`} value={bySplit ? "split" : "whole"}
                  onChange={(v) => setSplit({ ...split, [g.id]: v === "split" })}
                  options={[{ value: "whole", label: "Todo el grupo" }, { value: "split", label: "Por categoría" }]} />
                {bySplit && g.children.map((c) => (
                  <div key={c.id} className="flex min-h-row-option items-center gap-3 border-b border-border py-1.5 last:border-b-0">
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate">{c.name}</span>
                      <span className="text-caption text-muted-foreground tabular-nums">{avgText(c.average)}</span>
                    </span>
                    {input(c.id, `Para ${c.name}`)}
                  </div>
                ))}
                {!bySplit && <span className="mt-1.5 text-caption text-muted-foreground">Un solo monto para todas sus categorías.</span>}
              </div>
            )}
          </div>
        );
      })}

      <div className="sticky bottom-0 z-raised -mx-6 mt-6 flex flex-col gap-3 border-t border-border bg-background px-6 pt-3 pb-6 lg:mx-0 lg:px-0">
        <Facts items={[["Repartiste", money(planned)],
          isNegative(toSave) ? ["Te pasaste del tope", money(abs(toSave))] : ["Para ahorrar", money(toSave)]]}
          attention={isNegative(toSave)} />
        {isNegative(toSave) && <span className="text-caption text-muted-foreground">Baja alguna línea o sube el tope. Igual puedes guardarlo así.</span>}
        {save.isError && <ErrorAlert>{save.error.message}</ErrorAlert>}
        <Button onClick={submit} pending={save.isPending} disabled={bad}>Guardar</Button>
      </div>
    </main>
  );
}
