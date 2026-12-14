// Los widgets que eliges del Inicio (boceto Caso33, tanda 2, 10-dic): una categoría, una etiqueta o una
// cuenta que tú escoges. Guardan cuál (ref) y se pueden poner varias veces, uno por cada cuál. Usan datos
// que PPM ya calcula: el reporte de Categorías y el presupuesto, el de Etiquetas y el detalle de la cuenta.
import { Link } from "react-router";

import { useAccount, useMonth } from "@/api/hooks";
import { catBg } from "@/components/Avatar";
import { FitRows } from "@/components/FitRows";
import { CategoryChip } from "@/components/CategorySheet";
import type { Option } from "@/components/Sheet";
import { ProgressBar } from "@/components/ProgressBar";
import { Icon } from "@/components/ui";
import { shortDate, todayISO } from "@/lib/dates";
import { type BodySize as Size, type ChosenId, type Widget, WIDGETS } from "@/lib/homeLayout";
import { add, formatNumber, isNegative, isZero } from "@/lib/money";
import { monthName } from "@/lib/months";
import { cn } from "@/lib/utils";

import { categoryMoves } from "./catalogo";
import { CARD, type CatalogData, type Ctx, LABEL, SMALL } from "./common";

type Chosen = Pick<Widget, "id" | "ref" | "period">;

const monthWord = (month: string) => monthName(month).split(" ")[0]!.toLowerCase();

/** La categoría o el grupo de ese id, con su grupo (el color y el ícono los hereda de él). */
function categoryOf(d: CatalogData, id: number | null | undefined) {
  for (const g of d.categories?.groups ?? []) {
    if (g.id === id) return { id, name: g.name, icon: g.icon, color: g.color, group: true };
    const c = g.children.find((x) => x.id === id);
    if (c) return { id, name: c.name, icon: c.icon ?? g.icon, color: c.color ?? g.color, group: false };
  }
  return null;
}

const tagOf = (d: CatalogData, id: number | null | undefined) => d.tags?.find((t) => t.id === id) ?? null;
const accountOf = (d: CatalogData, id: number | null | undefined) =>
  [...(d.accounts?.have ?? []), ...(d.accounts?.owe ?? [])].find((a) => a.id === id) ?? null;

/** El nombre de lo elegido («Comida y bebida», «Viaje Cusco», «BCP sueldo»); sin elegir, el del widget. */
export function chosenName(w: Chosen, d: CatalogData): string {
  const found = w.id === "category" ? categoryOf(d, w.ref) : w.id === "tag" ? tagOf(d, w.ref) : accountOf(d, w.ref);
  return found?.name ?? WIDGETS[w.id].name;
}

/** Existe lo elegido: si lo borraste, la API ya quitó el widget; mientras llega, no ocupa lugar. */
export function chosenHas(w: Chosen, d: CatalogData): boolean {
  if (w.id === "category") return !!categoryOf(d, w.ref);
  if (w.id === "tag") return !!tagOf(d, w.ref) && !!(w.period === "year" ? d.tagYear : d.tagMonth);
  return !!accountOf(d, w.ref);
}

/** Lo que se puede elegir para ese widget. Las categorías: cada grupo y debajo las suyas. */
export function chosenOptions(id: ChosenId, d: CatalogData): Option[] {
  if (id === "category") {
    return (d.categories?.groups ?? []).filter((g) => g.id !== null).flatMap((g) => [
      { value: String(g.id), label: g.name, hint: "El grupo entero" },
      ...g.children.map((c) => ({ value: String(c.id), label: c.name, hint: g.name })),
    ]);
  }
  if (id === "tag") return (d.tags ?? []).filter((t) => t.active).map((t) => ({ value: String(t.id), label: t.name }));
  return [...(d.accounts?.have ?? []), ...(d.accounts?.owe ?? [])].map((a) => ({ value: String(a.id), label: a.name, hint: a.subtitle ?? undefined }));
}

/** El título de la hoja donde se elige. */
export const PICK: Record<ChosenId, string> = { category: "Elige la categoría", tag: "Elige la etiqueta", account: "Elige la cuenta" };

/** Qué decir cuando no hay nada para elegir. */
export const NOTHING: Record<ChosenId, { text: string; to: string; link: string }> = {
  category: { text: "Todavía no tienes categorías de gasto.", to: "/mas/categorias", link: "Ver categorías" },
  tag: { text: "Todavía no tienes etiquetas. Ponle una a un gasto, como «Viaje a Cusco», y aquí la eliges.", to: "/mas/etiquetas", link: "Ver mis etiquetas" },
  account: { text: "Todavía no tienes cuentas.", to: "/cuentas", link: "Ver cuentas" },
};

export function ChosenBody({ w, size, ctx }: { w: Chosen; size: Size; ctx: Ctx }) {
  if (!chosenHas(w, ctx.d)) return null;
  switch (w.id) {
    case "category": return <CategoryWidget id={w.ref!} ctx={ctx} small={size === "s"} />;
    case "tag": return <TagWidget id={w.ref!} year={w.period === "year"} ctx={ctx} small={size === "s"} />;
    case "account": return <AccountWidget id={w.ref!} ctx={ctx} small={size === "s"} />;
  }
}

/** Una fila corta de una línea, para que en ancho entren dos debajo del número. */
const SHORT = "flex min-h-7 items-center justify-between gap-3 border-t border-border text-caption";

// --- Una categoría -------------------------------------------------------------------------------

/** Lo gastado en la categoría (o el grupo) en el mes y, si tiene línea en tu presupuesto, de cuánto. */
function CategoryWidget({ id, ctx, small }: { id: number; ctx: Ctx; small: boolean }) {
  const { d, month, money } = ctx;
  const c = categoryOf(d, id)!;
  const groups = d.expenses?.groups ?? [];
  const spent = (groups.find((g) => g.id === id) ?? groups.flatMap((g) => g.children).find((x) => x.id === id))?.amount ?? "0";
  // La línea del presupuesto: la del grupo o la de la categoría, si tiene tope
  const b = d.budget?.started && d.budget.plan_from !== null ? d.budget : null;
  const line = b && (b.groups.find((g) => g.id === id) ?? b.groups.flatMap((g) => g.children).find((x) => x.id === id));
  const planned = line?.planned ?? null;
  const used = planned === null ? spent : line!.spent;
  const over = planned !== null && Number(used) > Number(planned);
  const to = `/movimientos?mes=${month}&categoria=${id}&categoria_nombre=${encodeURIComponent(c.name)}`;
  const recent = useMonth(categoryMoves(month, id), !small).data;
  const last = (recent?.days ?? []).flatMap((x) => x.moves).slice(0, 2);
  const amounts = (
    <>
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span className={cn("text-amount-xl", over && "text-expense")}>{(small ? ctx.big : money)(used)}</span>
        {planned !== null ? <span className="text-caption text-muted-foreground tabular-nums">de {money(planned)}</span>
          : !small && <span className="text-caption text-muted-foreground">en {monthWord(month)}</span>}
      </span>
      {planned !== null && (
        <ProgressBar value={Number(planned) > 0 ? Math.min(Math.max(Number(used) / Number(planned), 0), 1) : over ? 1 : 0}
          tone={over ? "expense" : "category"} color={c.color} label={`${c.name}: ${money(used)} de ${money(planned)}`} />
      )}
      {(small || over) && (
        <span className={cn("text-caption tabular-nums", over ? "font-semibold text-expense" : "text-muted-foreground")}>
          {planned === null ? `En ${monthWord(month)}` : over ? "Te pasaste del tope" : "De tu tope del mes"}
        </span>
      )}
    </>
  );
  return (
    <Link to={to} className={small ? SMALL : cn(CARD, "flex-1 gap-2")}>
      <span className="flex min-w-0 items-center gap-2">
        <CategoryChip category={c} size={24} />
        <span className={cn(LABEL, "truncate")}>{c.name}</span>
      </span>
      {amounts}
      <FitRows className="mt-auto">{!small && last.map((m) => (
        <span key={m.id} className={SHORT}>
          <span className="min-w-0 flex-1 truncate">{m.ref || m.partner || c.name}</span>
          <span className="flex-none text-muted-foreground">{m.date === todayISO() ? "hoy" : shortDate(m.date)}</span>
          <span className="flex-none font-semibold tabular-nums">{ctx.hidden ? "••••" : money(m.amount)}</span>
        </span>
      ))}</FitRows>
    </Link>
  );
}

// --- Una etiqueta --------------------------------------------------------------------------------

/** Lo gastado con la etiqueta en el mes o el año y, en ancho, en qué categorías. */
function TagWidget({ id, year, ctx, small }: { id: number; year: boolean; ctx: Ctx; small: boolean }) {
  const { d, month, money } = ctx;
  const t = tagOf(d, id)!;
  const line = (year ? d.tagYear : d.tagMonth)?.tags.find((x) => x.id === id);
  const when = year ? (month.slice(0, 4) === todayISO().slice(0, 4) ? "Este año" : `En ${month.slice(0, 4)}`)
    : month === todayISO().slice(0, 7) ? "Este mes" : `En ${monthWord(month)}`;
  const count = line?.moves ?? 0;
  const period = year ? month.slice(0, 4) : month;
  return (
    <Link to={`/mas/reportes/etiquetas?p=${period}&etiqueta=${id}`} className={small ? SMALL : cn(CARD, "flex-1 gap-2")}>
      <span className="flex min-w-0 items-center gap-2">
        <span aria-hidden="true" className={cn("grid size-6 flex-none place-items-center rounded-full text-on-category", catBg(t.color))}>
          <Icon name="sell" size="sm" />
        </span>
        <span className={cn(LABEL, "truncate")}>{t.name}</span>
      </span>
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span className="text-amount-xl">{(small ? ctx.big : money)(line?.amount ?? "0")}</span>
        <span className="text-caption text-muted-foreground tabular-nums">
          {small ? when : when.toLowerCase()}, {count === 1 ? "1 movimiento" : `${count} movimientos`}
        </span>
      </span>
      <FitRows className="mt-auto">{!small && (line?.categories ?? []).slice(0, 3).map((k) => (
        <span key={k.id} className={SHORT}>
          <span className="truncate">{k.name}</span>
          <span className="flex-none font-semibold tabular-nums">{money(k.amount)}</span>
        </span>
      ))}</FitRows>
    </Link>
  );
}

// --- Una cuenta ----------------------------------------------------------------------------------

/** El saldo de una cuenta, cuánto cambió en el mes y, en ancho, sus últimos movimientos. */
function AccountWidget({ id, ctx, small }: { id: number; ctx: Ctx; small: boolean }) {
  const { d, amount, hidden } = ctx;
  const a = accountOf(d, id)!;
  const detail = useAccount(id).data;
  const thisMonth = todayISO().slice(0, 7);
  const cur = a.balances[0]?.currency ?? a.currency ?? ctx.h.currency;
  const lines = detail?.lines ?? [];
  // Lo que cambió en el mes de hoy: solo si el detalle trae el mes entero (su movimiento más viejo es de antes)
  const whole = lines.length > 0 && lines[lines.length - 1]!.date < `${thisMonth}-01`;
  const change = whole
    ? lines.filter((l) => l.date.startsWith(thisMonth) && l.currency === cur && l.counterpart_role !== "opening")   // el saldo inicial no es un cambio
      .reduce((s, l) => add(s, l.amount), "0") : null;
  const signed = (v: string) => (hidden ? "••••" : `${isNegative(v) ? "−" : "+"} ${formatNumber(v.replace("-", ""), ctx.lang)}`);
  const balances = a.balances.length > 0 ? a.balances : [{ currency: cur, amount: "0" }];
  return (
    <Link to={`/cuentas/${id}`} className={small ? SMALL : cn(CARD, "flex-1 gap-2")}>
      <span className={cn(LABEL, "truncate")}>{a.name}</span>
      {/* En chico, un saldo de seis cifras no cabe en grande en media fila del celular */}
      {balances.map((b) => <span key={b.currency} className="text-amount-xl">{small ? ctx.big(b.amount, b.currency) : amount(b.amount, b.currency)}</span>)}
      {change !== null && !isZero(change) && (
        <span className={cn("flex items-center gap-0.5 text-caption font-semibold tabular-nums", isNegative(change) ? "text-expense" : "text-income")}>
          <Icon name={isNegative(change) ? "north_east" : "south_west"} size="sm" />
          {signed(change)} en {monthWord(thisMonth)}
        </span>
      )}
      <FitRows className="mt-auto">{!small && lines.slice(0, 2).map((l) => (
        <span key={l.id} className={SHORT}>
          <span className="min-w-0 flex-1 truncate">{l.counterpart ?? l.ref}</span>
          <span className="flex-none text-muted-foreground">{l.date === todayISO() ? "hoy" : shortDate(l.date)}</span>
          <span className={cn("flex-none font-semibold whitespace-nowrap tabular-nums", !isNegative(l.amount) && "text-income")}>
            {signed(l.amount)}
          </span>
        </span>
      ))}</FitRows>
    </Link>
  );
}
