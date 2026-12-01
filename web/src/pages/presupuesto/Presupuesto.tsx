// Presupuesto (boceto Caso30, sección 1): el mes con el tope arriba (lo gastado de lo que pensabas
// gastar), cada línea del plan con su barra, «Sin plan» con lo que gastaste en categorías sin monto,
// Por clasificar si hay algo y la edad del dinero. La primera vez, «Ponle un tope a tu mes».
// En escritorio es la lista de la izquierda; la línea elegida se abre al lado.
import { useState } from "react";
import { Link, useLocation } from "react-router";

import { type BudgetMonth, useBudget } from "@/api/hooks";
import { CategoryChip } from "@/components/CategorySheet";
import { OptionList, Sheet } from "@/components/Sheet";
import { ListSkeleton } from "@/components/Skeleton";
import { IconButton } from "@/components/Button";
import { ProgressBar } from "@/components/ProgressBar";
import { ErrorAlert, Facts, Icon, PrimaryLink } from "@/components/ui";
import { isNegative, isZero } from "@/lib/money";
import { monthName, monthOnly, monthOptions } from "@/lib/months";

import { abs, AgeOfMoney, budgetLines, Heading, LineRow, useBudgetMonth, useMoney, withMonth } from "./common";
import { ResetSheet } from "./Borrar";

export function Presupuesto() {
  const [month, setMonth] = useBudgetMonth();
  const budget = useBudget(month);
  const { money } = useMoney();
  const [picking, setPicking] = useState(false);
  const [menu, setMenu] = useState(false);
  const [erasing, setErasing] = useState(false);
  const path = useLocation().pathname;

  if (budget.isPending) return <ListSkeleton title="Presupuesto" />;
  if (budget.isError) return <main className="mx-auto max-w-md px-6 pt-8"><ErrorAlert>{budget.error.message}</ErrorAlert></main>;
  const b = budget.data;
  if (!b.started) return <Empezar budget={b} />;

  const lines = budgetLines(b);
  const over = isNegative(b.left);
  const selected = (id: number) => path === `/presupuesto/lineas/${id}`;

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-7 pb-28 lg:px-6 lg:pt-7 lg:pb-10">
      <div className="flex items-center justify-between">
        <span className="hidden text-label text-muted-foreground lg:block">Presupuesto</span>
        <button type="button" aria-haspopup="dialog" onClick={() => setPicking(true)} className="flex min-h-control items-center gap-0.5 text-title-2 lg:hidden">
          {monthName(month)}<Icon name="expand_more" size="md" className="text-muted-foreground" />
        </button>
        <IconButton icon="more_vert" label="Más opciones del presupuesto" aria-haspopup="dialog" onClick={() => setMenu(true)} className="-mr-2.5" />
      </div>
      <button type="button" aria-haspopup="dialog" onClick={() => setPicking(true)}
        className="mt-2 hidden min-h-control items-center gap-0.5 self-start text-title-2 font-extrabold lg:flex">
        {monthName(month)}<Icon name="expand_more" className="text-muted-foreground" />
      </button>

      {b.plan_from === null ? (
        <p className="mt-6 text-muted-foreground">
          Tu presupuesto empieza en {monthName(b.first!.slice(0, 7)).toLowerCase()}. Este mes no tiene plan.
        </p>
      ) : (
        <>
          <section aria-label="Tu tope del mes" className="mt-3 flex flex-col gap-1.5 rounded-xl border border-border bg-card p-4">
            <span className="text-caption text-muted-foreground">Gastaste</span>
            <span className="flex flex-wrap items-baseline gap-x-2">
              <span className={`text-amount-display ${over ? "text-expense" : ""}`}>{money(b.spent)}</span>
              <span className="text-caption text-muted-foreground tabular-nums">de {money(b.amount)}</span>
            </span>
            <ProgressBar value={Number(b.amount) > 0 ? Math.min(Math.max(Number(b.spent) / Number(b.amount), 0), 1) : over ? 1 : 0}
              tone={over ? "expense" : "foreground"} label={`Gastaste ${money(b.spent)} de ${money(b.amount)}`} />
            <Facts className="mt-2" items={[
              ["Planeado", money(b.planned)],
              isNegative(b.to_save) ? ["Repartiste de más", money(abs(b.to_save))] : ["Para ahorrar", money(b.to_save)],
            ]} />
            <span className={`mt-1 text-caption tabular-nums ${over ? "font-semibold text-expense" : "text-muted-foreground"}`}>
              {over ? `Te pasaste ${money(abs(b.left))} del tope.` : `Te quedan ${money(b.left)} del tope. Si no gastas más, ahorras ${money(b.left)}.`}
            </span>
          </section>

          <Heading label="Tu presupuesto" right="Te quedan" />
          {lines.length === 0 && (
            <span className="py-3 text-caption text-muted-foreground">Todavía no repartiste tu tope. Cámbialo en el menú.</span>
          )}
          {lines.map((l) => <LineRow key={l.id} line={l} month={month} money={money} selected={selected(l.id)} />)}

          {b.unplanned.length > 0 && <Heading label="Sin plan" right="Gastaste" />}
          {b.unplanned.map((u) => (
            <Link key={u.id} to={withMonth(`/presupuesto/lineas/${u.id}`, month)} aria-current={selected(u.id) ? "page" : undefined}
              className="flex min-h-row items-center gap-3 border-b border-border py-2.5 lg:-mx-3 lg:px-3 lg:aria-[current=page]:bg-muted lg:aria-[current=page]:mark-selected">
              <CategoryChip category={{ icon: u.icon, color: u.color ?? 0 }} />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate font-semibold">{u.name}</span>
                  <span className="flex-none font-semibold tabular-nums">{money(u.spent)}</span>
                </span>
                <span className="text-caption text-muted-foreground">
                  {u.group ? `${u.group}. ` : ""}No tiene monto, pero cuenta para el tope.
                </span>
              </span>
            </Link>
          ))}

          {!isZero(b.unclassified) && (
            <Link to="/por-clasificar" className="mt-4 flex min-h-row items-center gap-3 rounded-xl bg-attention-soft px-3 py-2">
              <span className="grid size-9 flex-none place-items-center rounded-full bg-card text-attention"><Icon name="inbox" /></span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="font-semibold">Por clasificar</span>
                <span className="text-caption text-attention tabular-nums">{money(b.unclassified)} que todavía no cuentan. Clasifícalos.</span>
              </span>
              <Icon name="chevron_right" className="text-muted-foreground" />
            </Link>
          )}
        </>
      )}
      <AgeOfMoney age={b.age} />

      <Sheet title="Elige el mes" open={picking} onClose={() => setPicking(false)}>
        <OptionList search={false} value={month} options={monthOptions().map((v) => ({ value: v, label: monthName(v) }))}
          onPick={(v) => { setMonth(v); setPicking(false); }} />
      </Sheet>
      <Sheet title="Presupuesto" open={menu} onClose={() => setMenu(false)}>
        <div className="mt-2 flex flex-col">
          <Link to={withMonth("/presupuesto/armar", month)} onClick={() => setMenu(false)}
            className="flex min-h-row-option items-center gap-3 border-b border-border py-2">
            <Icon name="edit" size="md" />
            <span className="flex flex-1 flex-col"><span className="font-semibold">Cambiar el presupuesto</span>
              <span className="text-caption text-muted-foreground">El tope y cuánto va a cada categoría</span></span>
          </Link>
          <button type="button" onClick={() => { setMenu(false); setErasing(true); }} className="flex min-h-row-option items-center gap-3 py-2 text-left text-destructive">
            <Icon name="delete" size="md" />
            <span className="flex flex-1 flex-col"><span className="font-semibold">Borrar el presupuesto</span>
              <span className="text-caption text-muted-foreground">Empezar de cero. Tus movimientos no cambian</span></span>
          </button>
        </div>
      </Sheet>
      <ResetSheet open={erasing} onClose={() => setErasing(false)} />
    </main>
  );
}

/** La primera vez (boceto Caso30, sección 2): qué es y tu promedio de gastos como guía. */
function Empezar({ budget: b }: { budget: BudgetMonth }) {
  const { money } = useMoney();
  const a = b.averages;
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-10 pb-28 lg:pb-10">
      <h1 className="text-title-1">Ponle un tope a tu mes</h1>
      <p className="mt-3 text-muted-foreground">
        Decide cuánto vas a gastar y repártelo entre tus categorías. Lo que no repartes es lo que vas a ahorrar. A fin de mes ves cuánto te quedó.
      </p>
      {a.months > 0 && (
        <div className="mt-4 flex flex-col gap-1 rounded-xl border border-border bg-card p-4">
          <span className="text-caption text-muted-foreground">
            {a.months === 1 ? `Tus gastos de ${monthOnly(a.first!.slice(0, 7)).toLowerCase()}` : `Tus gastos de los últimos ${a.months} meses`}
          </span>
          <span className="text-amount-display-2">{money(a.total)}</span>
          <span className="text-caption text-muted-foreground">{a.months === 1 ? "Te sirve de guía para el tope." : "al mes, en promedio. Te sirve de guía para el tope."}</span>
        </div>
      )}
      <PrimaryLink to="/presupuesto/armar" className="mt-8">Armar mi presupuesto</PrimaryLink>
    </main>
  );
}
