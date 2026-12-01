// Una línea del presupuesto (boceto Caso30, sección 1, «Al abrir una línea»): lo que te queda o cuánto
// te pasaste, lo planeado, lo gastado y tu promedio, el ritmo del mes y los movimientos que cuentan en
// ella. Son los mismos que suma Reportes › Gastos. También abre lo de «Sin plan».
import { useParams } from "react-router";
import { Link } from "react-router";

import { useBudget, useBudgetLines } from "@/api/hooks";
import { buttonVariants } from "@/components/Button";
import { CategoryChip } from "@/components/CategorySheet";
import { DetailSkeleton } from "@/components/Skeleton";
import { BackLink } from "@/components/PageHeader";
import { ProgressBar } from "@/components/ProgressBar";
import { SectionHeading } from "@/components/SectionHeading";
import { ErrorAlert, Facts, Icon } from "@/components/ui";
import { shortDate, todayISO } from "@/lib/dates";
import { useDesktop } from "@/lib/desktop";
import { isNegative } from "@/lib/money";
import { monthOnly } from "@/lib/months";
import { cn } from "@/lib/utils";

import { abs, budgetLines, lineShare, useBudgetMonth, useMoney, withMonth } from "./common";

/** «Vas en el día 22 de 31 y gastaste el 47 %»: solo en el mes de hoy y si la línea tiene monto. */
function rhythm(month: string, planned: number, spent: number) {
  const today = todayISO();
  if (today.slice(0, 7) !== month || planned <= 0) return null;
  const [y, m] = month.split("-").map(Number);
  const days = new Date(y!, m!, 0).getDate();
  return `Vas en el día ${Number(today.slice(8, 10))} de ${days} y gastaste el ${Math.round(Math.max(spent, 0) / planned * 100)} %.`;
}

export function Linea() {
  const id = Number(useParams().id);
  const [month] = useBudgetMonth();
  const budget = useBudget(month);
  const moves = useBudgetLines(id, month);
  const { money } = useMoney();
  const desktop = useDesktop();
  const back = withMonth("/presupuesto", month);

  if (budget.isPending) return <DetailSkeleton back={back} />;
  if (budget.isError) return <main className="mx-auto max-w-md px-6 pt-8"><ErrorAlert>{budget.error.message}</ErrorAlert></main>;
  const b = budget.data;
  const line = budgetLines(b).find((l) => l.id === id);
  const loose = b.unplanned.find((u) => u.id === id);
  if (!line && !loose) {
    return <main className="mx-auto max-w-md px-6 pt-8"><ErrorAlert>Esta categoría no tiene nada en {monthOnly(month).toLowerCase()}.</ErrorAlert></main>;
  }
  const name = line?.name ?? loose!.name;
  const group = line?.group ?? loose?.group ?? null;
  const icon = line?.icon ?? loose!.icon;
  const color = line?.color ?? loose!.color;
  const over = line ? isNegative(line.left) : false;
  const pace = line ? rhythm(month, Number(line.planned), Number(line.spent)) : null;

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 pb-28 lg:max-w-220 lg:px-14 lg:pt-8 lg:pb-10">
      <div className="-mx-2.5 flex min-h-control items-center">
        <BackLink to={back} label="Volver al presupuesto" className="lg:invisible" />
      </div>
      <span className="mt-1 flex items-center gap-2.5">
        <CategoryChip category={{ icon, color: color ?? 0 }} size={28} />
        <span className="text-label text-muted-foreground">{group ?? monthOnly(month)}</span>
      </span>
      <h1 className="mt-1.5 text-title-hero break-words">{name}</h1>

      <div className="flex flex-col lg:mt-4 lg:max-w-90">
        {line ? (
          <>
            <span className="mt-3 text-caption text-muted-foreground lg:mt-0">{over ? "Te pasaste" : "Te queda"}</span>
            <span className={`text-amount-display ${over ? "text-expense" : ""}`}>{money(abs(line.left))}</span>
            <ProgressBar className="my-2" value={lineShare(line)} tone={over ? "expense" : "category"} color={color}
              label={`Gastaste ${money(line.spent)} de ${money(line.planned)}`} />
            <Facts items={[["Planeado", money(line.planned)], ["Gastaste", money(line.spent)],
              Number(line.average) > 0 && ["Promedio", money(line.average)]]} />
            {pace && <span className="mt-2 text-caption text-muted-foreground">{pace}</span>}
            <Link to={withMonth("/presupuesto/armar", month)} className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "mt-4 self-start")}>
              <Icon name="edit" /><span>Cambiar el monto</span>
            </Link>
          </>
        ) : (
          <>
            <span className="mt-3 text-caption text-muted-foreground lg:mt-0">Gastaste</span>
            <span className="text-amount-display">{money(loose!.spent)}</span>
            <span className="mt-1 text-caption text-muted-foreground">No tiene monto en tu presupuesto, pero cuenta para el tope.</span>
            <Link to={withMonth("/presupuesto/armar", month)} className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "mt-4 self-start")}>
              <Icon name="add" /><span>Ponerle un monto</span>
            </Link>
          </>
        )}
      </div>

      <SectionHeading className="mt-6">Lo que gastaste en {monthOnly(month).toLowerCase()}</SectionHeading>
      {moves.data && moves.data.length === 0 && (
        <span className="py-3 text-caption text-muted-foreground">Nada todavía en {monthOnly(month).toLowerCase()}.</span>
      )}
      {moves.isError && <ErrorAlert>{moves.error.message}</ErrorAlert>}
      {(moves.data ?? []).map((x) => (
        <Link key={x.move_id} to={`/movimientos/${x.move_id}`}
          className="flex min-h-row-option items-center gap-3 border-b border-border py-2 lg:grid lg:grid-cols-post-ledger lg:gap-3">
          {desktop && <span className="text-caption text-muted-foreground">{shortDate(x.date)}</span>}
          <span className="flex min-w-0 flex-1 items-center gap-3">
            <CategoryChip category={{ icon: x.icon, color: x.color ?? color ?? 0 }} size={32} />
            <span className="flex min-w-0 flex-col lg:flex-row lg:items-baseline lg:gap-2">
              <span className="truncate font-semibold">{x.ref}</span>
              <span className="truncate text-caption text-muted-foreground">{desktop ? x.category : `${shortDate(x.date)}, ${x.category}`}</span>
            </span>
          </span>
          <span className={`text-right font-semibold tabular-nums ${isNegative(x.amount) ? "text-income" : ""}`}>
            {isNegative(x.amount) ? `+ ${money(abs(x.amount))}` : money(x.amount)}
          </span>
        </Link>
      ))}
    </main>
  );
}
