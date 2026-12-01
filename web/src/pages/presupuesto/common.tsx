// Las piezas que comparten las pantallas del presupuesto (boceto «Un presupuesto más simple», Caso30):
// el mes de la dirección, cómo se escribe la plata, las líneas del plan con su barra y su frase, y la
// edad del dinero.
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { type BudgetMonth, useMe } from "@/api/hooks";
import { IconButton } from "@/components/Button";
import { CategoryChip } from "@/components/CategorySheet";
import { chipVariants } from "@/components/Chip";
import { ProgressBar } from "@/components/ProgressBar";
import { SectionHeading } from "@/components/SectionHeading";
import { Icon } from "@/components/ui";
import { todayISO } from "@/lib/dates";
import { add, formatAmount, isNegative, isZero, subtract, symbolOf } from "@/lib/money";
import { cn } from "@/lib/utils";

/** El mes que se mira: «?mes=2026-10», o el de hoy. */
export function useBudgetMonth(): [string, (m: string) => void] {
  const [params, setParams] = useSearchParams();
  const month = params.get("mes") ?? todayISO().slice(0, 7);
  return [month, (m) => setParams(m === todayISO().slice(0, 7) ? {} : { mes: m }, { replace: true })];
}

/** La dirección de algo del presupuesto en el mes que se mira. */
export function withMonth(path: string, month: string) {
  return month === todayISO().slice(0, 7) ? path : `${path}?mes=${month}`;
}

/** «S/ 1,284.90» en la moneda de la persona (el presupuesto es en su moneda principal). */
export function useMoney() {
  const me = useMe().data;
  const lang = me?.lang ?? "es-PE";
  const symbol = symbolOf(me?.currency ?? "PEN");
  return { lang, money: (v: string | number) => formatAmount(v, symbol, lang) };
}

export function abs(v: string) {
  return v.replace(/^-/, "");
}

export function addMonth(ym: string, n: number) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y!, m! - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** Una línea del plan: un grupo entero, un grupo repartido por categoría o una categoría sola. */
export type Line = {
  id: number;                  // a dónde lleva: el grupo o la categoría (GET /budget/lines/{id})
  name: string;
  group: string | null;        // el grupo, si es una categoría sola de un grupo repartido
  icon: string | null;
  color: number | null;
  planned: string;
  spent: string;
  left: string;                // planned − spent: negativo si te pasaste
  average: string;
  children: { id: number; name: string; planned: string; spent: string }[];   // un grupo repartido en varias
};

const sum = (xs: string[]) => xs.reduce((s, x) => add(s, x), "0.00");

/** Las líneas del mes, de las que te pasaste a las que están más lejos de acabarse. Un grupo repartido
 *  en una sola categoría se muestra como esa categoría, con el nombre del grupo debajo. */
export function budgetLines(b: BudgetMonth): Line[] {
  const out: Line[] = [];
  for (const g of b.groups) {
    if (g.planned !== null) {
      out.push({ id: g.id, name: g.name, group: null, icon: g.icon, color: g.color, planned: g.planned, spent: g.spent,
        left: subtract(g.planned, g.spent), average: g.average, children: [] });
      continue;
    }
    const kids = g.children.filter((c) => c.planned !== null);
    if (kids.length === 1) {
      const c = kids[0]!;
      out.push({ id: c.id, name: c.name, group: g.name, icon: c.icon, color: c.color, planned: c.planned!, spent: c.spent,
        left: subtract(c.planned!, c.spent), average: c.average, children: [] });
    } else if (kids.length > 1) {
      const planned = sum(kids.map((c) => c.planned!));
      const spent = sum(kids.map((c) => c.spent));
      out.push({ id: g.id, name: g.name, group: null, icon: g.icon, color: g.color, planned, spent,
        left: subtract(planned, spent), average: sum(kids.map((c) => c.average)),
        children: kids.map((c) => ({ id: c.id, name: c.name, planned: c.planned!, spent: c.spent })) });
    }
  }
  const share = (l: Line) => (Number(l.planned) > 0 ? Number(l.spent) / Number(l.planned) : 1);
  return out.sort((x, y) => {
    const ox = isNegative(x.left);
    if (ox !== isNegative(y.left)) return ox ? -1 : 1;
    if (ox) return Number(x.left) - Number(y.left);                 // la que más se pasó, primero
    return share(y) - share(x) || x.name.localeCompare(y.name);     // luego la más cerca de acabarse
  });
}

/** Lo que queda de una línea: verde si hay, gris en cero, rojo con «Te pasaste» si se pasó. */
export function LeftPill({ value, money }: { value: string; money: (v: string) => string }) {
  const over = isNegative(value);
  const tone = over ? "expense" : isZero(value) ? "muted" : "income";
  return (
    <span className={cn(chipVariants({ tone }), "h-7 px-2.5 text-body-sm font-semibold", tone === "muted" && "text-muted-foreground")}>
      {over ? `Te pasaste ${money(abs(value))}` : money(value)}
    </span>
  );
}

/** «Gastaste S/ 765.00 de S/ 1,200.00», con el grupo delante si es una categoría sola. */
export function lineSentence(l: Line, money: (v: string) => string) {
  const s = `Gastaste ${money(l.spent)} de ${money(l.planned)}`;
  return l.group ? `${l.group}. ${s}` : s;
}

export function lineShare(l: Pick<Line, "planned" | "spent">) {
  const p = Number(l.planned);
  return p > 0 ? Math.min(Math.max(Number(l.spent) / p, 0), 1) : Number(l.spent) > 0 ? 1 : 0;
}

export function LineRow({ line: l, month, money, selected }: {
  line: Line; month: string; money: (v: string) => string; selected?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const over = isNegative(l.left);
  return (
    <div className="flex flex-col border-b border-border">
      <div className="flex items-center gap-1 lg:-mx-3 lg:px-3 lg:has-[[aria-current=page]]:bg-muted lg:has-[[aria-current=page]]:mark-selected">
        <Link to={withMonth(`/presupuesto/lineas/${l.id}`, month)} aria-current={selected ? "page" : undefined}
          className="flex min-h-row min-w-0 flex-1 items-center gap-3 py-2.5">
          <CategoryChip category={{ icon: l.icon, color: l.color ?? 0 }} />
          <span className="flex min-w-0 flex-1 flex-col gap-1.5">
            <span className="flex items-center justify-between gap-2">
              <span className="truncate font-semibold">{l.name}</span>
              <LeftPill value={l.left} money={money} />
            </span>
            <ProgressBar value={lineShare(l)} tone={over ? "expense" : "category"} color={l.color} />
            <span className={`text-caption tabular-nums ${over ? "font-semibold text-expense" : "text-muted-foreground"}`}>{lineSentence(l, money)}</span>
          </span>
        </Link>
        {l.children.length > 0 && (
          <IconButton icon={open ? "expand_less" : "expand_more"} label={open ? `Esconder las categorías de ${l.name}` : `Ver las categorías de ${l.name}`}
            aria-expanded={open} onClick={() => setOpen(!open)} className="-mr-2.5 text-muted-foreground" />
        )}
      </div>
      {open && (
        <ul className="flex flex-col pb-2 pl-12">
          {l.children.map((c) => (
            <li key={c.id} className="flex min-h-9 items-center justify-between gap-3 text-body-sm">
              <span className="truncate">{c.name}</span>
              <span className={`flex-none text-caption tabular-nums ${isNegative(subtract(c.planned, c.spent)) ? "font-semibold text-expense" : "text-muted-foreground"}`}>
                {money(c.spent)} de {money(c.planned)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** La edad del dinero (D9): cuántos días pasaron desde que llegó la plata que gastas. */
export function AgeOfMoney({ age }: { age: BudgetMonth["age"] }) {
  return (
    <div className="mt-4 flex items-center gap-3 border-t border-border py-3">
      <Icon name="hourglass" size="md" />
      <span className="flex flex-col">
        {age.days === null ? (
          <>
            <span className="font-semibold">La edad de tu plata</span>
            <span className="text-caption text-muted-foreground">Cuando gastes, aquí verás cuántos días tenía la plata que usaste.</span>
          </>
        ) : (
          <>
            <span className="font-semibold">Tu plata tiene {age.days === 1 ? "1 día" : `${age.days} días`}</span>
            <span className="text-caption text-muted-foreground">
              Hoy gastas lo que llegó hace {age.days === 1 ? "1 día" : `${age.days} días`}. Más días, más aire.
            </span>
          </>
        )}
      </span>
    </div>
  );
}

/** El encabezado de una sección de la lista: «Tu presupuesto» a la izquierda, «Te quedan» a la derecha. */
export function Heading({ label, right }: { label: string; right?: string }) {
  return (
    <SectionHeading className="mt-6" action={right && <span className="text-label text-muted-foreground">{right}</span>}>{label}</SectionHeading>
  );
}
