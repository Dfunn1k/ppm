// Los widgets del catálogo del Inicio (boceto Caso33, tanda 1, 10-dic): los que usan datos que PPM ya
// calcula para otra pantalla. Cada uno es una ventana chica a esa pantalla y al tocarlo vas a ella. Los
// datos se piden solo si un widget que los usa está puesto (useCatalogData).
import { Link } from "react-router";

import {
  type MonthFilters, useAccountDetails, useAccounts, useBudget, useCategories, useCategoryReport, useHomeFrequent, useHomeShared,
  useCards, useHomeSpending, useHomeUpcoming, useLoans, useMonths, useUnclassified,
  useNetWorthReport, usePeopleReport, useTagReport, useTags,
} from "@/api/hooks";
import { CategoryChip } from "@/components/CategorySheet";
import { FitRows } from "@/components/FitRows";
import { Chip } from "@/components/Chip";
import { Avatar } from "@/components/MoveBits";
import { ProgressBar } from "@/components/ProgressBar";
import { Facts, Icon, LoanProgress } from "@/components/ui";
import { daysUntil } from "@/lib/cards";
import { MONTHS, shortDate, todayISO } from "@/lib/dates";
import { type BodySize as Size, bodySize, type Widget, type WidgetId, WIDGETS } from "@/lib/homeLayout";
import { CURRENCY_NAME, fromCents, isNegative, isZero, multiply, rateText, subtract } from "@/lib/money";
import { monthName } from "@/lib/months";
import { cn } from "@/lib/utils";
import { NET_PARTS } from "@/pages/reportes/common";

import { CARD, type CatalogData, type Ctx, Heading, LABEL, monthPace, SMALL } from "./common";
import { calendarRange, upcomingRange } from "./consultas";

/** Los widgets de este archivo. */
export const CATALOG = ["cards", "unclassified", "people", "loans", "compare", "flow", "perday", "daily",
  "networth", "dollar", "age", "where"] as const satisfies readonly WidgetId[];
export type CatalogId = (typeof CATALOG)[number];
export const inCatalog = (id: WidgetId): id is CatalogId => (CATALOG as readonly string[]).includes(id);

/** Qué consulta usa cada widget (el Presupuesto, del paso 1, también usa la suya). */
const NEEDS = {
  accounts: ["cards", "loans", "dollar", "where", "account"],
  people: ["people"],
  spending: ["compare", "daily"],
  networth: ["networth", "dollar"],
  budget: ["budget", "perday", "age", "daily", "category"],
  categories: ["category"],
  tags: ["tag"],
  upcoming: ["upcoming"],
  frequent: ["quick"],
  shared: ["shared"],
} as const satisfies Record<string, readonly WidgetId[]>;

/** Los datos de los widgets puestos (o de todos, en Editar: `all`, para la galería). `isPending` mientras
 *  falte alguno. De los que eliges se piden también sus movimientos, para que el Inicio no salte. */
export function useCatalogData(list: readonly Widget[], month: string, all: boolean): { isPending: boolean; data: CatalogData } {
  const ids = all ? (Object.keys(WIDGETS) as WidgetId[]) : list.map((w) => w.id);
  const want = (k: keyof typeof NEEDS) => NEEDS[k].some((id) => ids.includes(id));
  const accounts = useAccounts(want("accounts"));
  const loanIds = ids.includes("loans") ? (accounts.data?.owe ?? []).filter((a) => a.kind === "loan").map((a) => a.id) : [];
  const loans = useLoans(loanIds);
  const cardIds = ids.includes("cards") ? (accounts.data?.owe ?? []).filter((a) => a.kind === "card").map((a) => a.id) : [];
  const cards = useCards(cardIds);
  const unclassified = useUnclassified(undefined, ids.includes("unclassified"));
  const people = usePeopleReport(want("people"));
  const spending = useHomeSpending(month, want("spending"));
  const networth = useNetWorthReport(want("networth"));
  const budget = useBudget(month, want("budget"));
  const categories = useCategories("expense", want("categories"));
  const expenses = useCategoryReport("expense", month, want("categories"));
  const tags = useTags(want("tags"));
  const period = (p: "month" | "year") => all ? want("tags") : list.some((w) => w.id === "tag" && w.period === p);
  const tagMonth = useTagReport(month, period("month"));
  const tagYear = useTagReport(month.slice(0, 4), period("year"));
  const near = upcomingRange();
  const upcoming = useHomeUpcoming(near.from, near.to, want("upcoming"));
  const calendar = (size: Size) => all || list.some((w) => w.id === "calendar" && bodySize(w.size) === size);
  const weeks = calendarRange("m", month);
  const whole = calendarRange("l", month);
  const calendarWeeks = useHomeUpcoming(weeks.from, weeks.to, calendar("m"));
  const calendarMonth = useHomeUpcoming(whole.from, whole.to, calendar("l"));
  const frequent = useHomeFrequent(want("frequent"));
  const shared = useHomeShared(month, want("shared"));
  const details = useAccountDetails([...new Set(list.filter((w) => w.id === "account" && w.ref).map((w) => w.ref!))]);
  const moves = useMonths(list.filter((w) => w.id === "category" && w.size === "m" && w.ref).map((w) => categoryMoves(month, w.ref!)));
  // Una consulta apagada sigue «pending» en TanStack: solo cuenta la que se pidió
  const isPending = (want("accounts") && accounts.isPending) || loans.isPending || cards.isPending || (ids.includes("unclassified") && unclassified.isPending) || (want("people") && people.isPending)
    || (want("spending") && spending.isPending) || (want("networth") && networth.isPending) || (want("budget") && budget.isPending)
    || (want("categories") && (categories.isPending || expenses.isPending)) || (want("tags") && tags.isPending)
    || (period("month") && tagMonth.isPending) || (period("year") && tagYear.isPending) || details.isPending || moves.isPending
    || (want("upcoming") && upcoming.isPending) || (calendar("m") && calendarWeeks.isPending) || (calendar("l") && calendarMonth.isPending)
    || (want("frequent") && frequent.isPending) || (want("shared") && shared.isPending);
  return {
    isPending,
    data: {
      accounts: accounts.data, people: people.data, loans: loans.data, cards: cards.data,
      unclassified: ids.includes("unclassified") ? unclassified.data : undefined, spending: spending.data, networth: networth.data, budget: budget.data,
      categories: categories.data, expenses: expenses.data, tags: tags.data,
      tagMonth: period("month") ? tagMonth.data : undefined, tagYear: period("year") ? tagYear.data : undefined,
      upcoming: want("upcoming") ? upcoming.data : undefined, frequent: want("frequent") ? frequent.data : undefined,
      shared: want("shared") ? shared.data : undefined,
      calendarWeeks: calendar("m") ? calendarWeeks.data : undefined, calendarMonth: calendar("l") ? calendarMonth.data : undefined,
    },
  };
}

/** Los movimientos de una categoría (o de un grupo, con sus categorías) en el mes. */
export const categoryMoves = (month: string, id: number): MonthFilters => ({ month, category_id: id });

// --- Lo que muestra cada uno ---------------------------------------------------------------------

const cardsOf = (d: CatalogData) => (d.accounts?.owe ?? []).filter((a) => a.kind === "card")
  .sort((a, b) => (a.card?.date_due ?? "9999").localeCompare(b.card?.date_due ?? "9999") || a.name.localeCompare(b.name));

const loansOf = (d: CatalogData) => d.loans.filter((l) => l.active && Number(l.debt) > 0)
  .sort((a, b) => (a.next?.occurrence ?? "9999").localeCompare(b.next?.occurrence ?? "9999"));

const moneyAccounts = (d: CatalogData) => (d.accounts?.have ?? [])
  .filter((a) => (a.kind === "cash" || a.kind === "bank") && Number(a.base_total) > 0)
  .sort((a, b) => Number(b.base_total) - Number(a.base_total));

const rateOf = (d: CatalogData) => d.accounts?.rates.find((r) => r.currency === "USD") ?? d.accounts?.rates[0];

/** Cuánto puedes gastar por día lo que queda del mes: solo el mes de hoy, con tope. */
function perDay(ctx: Ctx) {
  const b = ctx.d.budget;
  const today = todayISO();
  if (!b?.started || b.plan_from === null || ctx.month !== today.slice(0, 7)) return null;
  const [y, m, day] = today.split("-").map(Number) as [number, number, number];
  const days = new Date(y, m, 0).getDate();
  const leftDays = days - day + 1;                                     // hoy también cuenta
  const each = isNegative(b.left) ? null : fromCents(Math.floor((Number(b.left) * 100) / leftDays));
  const pace = fromCents(Math.round((Number(b.amount) * 100 * day) / days));   // lo que llevarías gastado a tu ritmo
  return { b, each, leftDays, ahead: subtract(b.spent, pace) };
}

/** Un widget sin nada que mostrar no ocupa lugar. */
export function catalogHas(id: CatalogId, ctx: Ctx): boolean {
  const { d, h } = ctx;
  switch (id) {
    case "cards": return cardsOf(d).length > 0;
    case "unclassified": return true;                                   // con cero dice «Todo clasificado»
    case "people": return !!d.people && (!isZero(d.people.owes_me) || !isZero(d.people.i_owe));
    case "loans": return loansOf(d).length > 0;
    case "compare": return !!d.spending && (!isZero(d.spending.expense) || !isZero(d.spending.previous));
    case "flow": return !isZero(h.income_total) || !isZero(h.expense_total);
    case "perday": return perDay(ctx) !== null;
    case "daily": return !!d.spending && d.spending.days.some((x) => Number(x.amount) > 0);
    case "networth": return (d.networth?.months.length ?? 0) > 1;
    case "dollar": return !!rateOf(d);
    case "age": return d.budget?.age.days != null;
    case "where": return moneyAccounts(d).length > 0;
  }
}

export function CatalogBody({ id, size, ctx }: { id: CatalogId; size: Size; ctx: Ctx }) {
  if (!catalogHas(id, ctx)) return null;
  switch (id) {
    case "cards": return <Cards ctx={ctx} size={size} />;
    case "unclassified": return <Unclassified ctx={ctx} />;
    case "people": return <People ctx={ctx} size={size} />;
    case "loans": return <Loans ctx={ctx} size={size} />;
    case "compare": return <Compare ctx={ctx} small={size === "s"} />;
    case "flow": return <Flow ctx={ctx} small={size === "s"} />;
    case "perday": return <PerDay ctx={ctx} small={size === "s"} />;
    case "daily": return <Daily ctx={ctx} large={size === "l"} />;
    case "networth": return <NetWorth ctx={ctx} large={size === "l"} />;
    case "dollar": return <Dollar ctx={ctx} small={size === "s"} />;
    case "age": return <Age ctx={ctx} />;
    case "where": return <Where ctx={ctx} />;
  }
}


/** Cuándo se paga, en pastilla: ámbar si ya está cerca (con el aviso de Pendientes) o si falta la fecha. */
function Due({ iso, noticeDays }: { iso: string | null | undefined; noticeDays: number }) {
  if (!iso) return <Chip tone="attention">Sin fecha de pago</Chip>;
  const n = daysUntil(iso, todayISO());
  const when = n < 0 ? `${shortDate(iso)}, ya pasó` : n === 0 ? "Pagas hoy" : n === 1 ? "Pagas mañana" : `Pagas el ${shortDate(iso)}`;
  return <Chip tone={n <= noticeDays ? "attention" : "muted"}>{when}</Chip>;
}

/** Cuánto de la línea usa una tarjeta (de su detalle), en por ciento; null si no tiene línea. */
function lineOf(ctx: Ctx, id: number) {
  const c = ctx.d.cards.find((x) => x.account.id === id);
  if (!c || Number(c.credit_limit) <= 0) return null;
  const percent = Math.min(100, Math.max(0, Math.round((Number(c.used) / Number(c.credit_limit)) * 100)));
  return { percent, available: c.available, currency: c.limit_currency };
}

/** Mis tarjetas (boceto Caso39, 1A): cada tarjeta es un bloque con lo que pagas y cuándo, y una barra de
 *  cuánto de la línea usas; en grande, también cuánto te queda. */
function Cards({ ctx, size }: { ctx: Ctx; size: Size }) {
  const { amount, noticeDays, hidden } = ctx;
  const cards = cardsOf(ctx.d);
  const toPay = (c: (typeof cards)[number]) => c.card?.to_pay ?? [];
  const bar = (line: ReturnType<typeof lineOf>, name: string) => line && (
    <ProgressBar value={hidden ? 0 : line.percent} max={100} label={hidden ? `Barra de la línea de ${name}` : `${name} usa el ${line.percent} % de su línea`} />
  );
  if (size === "s") {
    const c = cards.find((x) => toPay(x).length > 0) ?? cards[0]!;
    const [first, ...rest] = toPay(c);
    const line = lineOf(ctx, c.id);
    const due = c.card?.date_due;
    return (
      <Link to={`/tarjetas/${c.id}`} className={SMALL}>
        <span className={LABEL}>Mis tarjetas</span>
        <span className="text-amount-xl">{first ? ctx.big(first.amount, first.currency) : "Nada por pagar"}</span>
        <span className="truncate text-caption text-muted-foreground">{first && due ? `${c.name}, el ${shortDate(due)}` : c.name}</span>
        {rest.length > 0 && <span className="sr-only">Y {rest.map((p) => ctx.amount(p.amount, p.currency)).join(" y ")}</span>}
        {line && <span className="mt-auto flex flex-col gap-1">{bar(line, c.name)}<span className="text-caption text-muted-foreground tabular-nums">Usas {hidden ? "••" : line.percent} %</span></span>}
      </Link>
    );
  }
  return (
    <section aria-label="Mis tarjetas" className={cn(CARD, "flex-1")}>
      <Heading label="Mis tarjetas" to="/cuentas" link="Ver cuentas" />
      <FitRows>{cards.slice(0, size === "l" ? 6 : 3).map((c) => {
        const [first, ...rest] = toPay(c);
        const line = lineOf(ctx, c.id);
        return (
          <Link key={c.id} to={`/tarjetas/${c.id}`} className="flex flex-col gap-1 border-b border-border py-2">
            <span className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate font-semibold">{c.name}</span>
              <span className="text-amount whitespace-nowrap">{first ? amount(first.amount, first.currency) : "Nada por pagar"}</span>
            </span>
            <span className="flex items-center justify-between gap-3">
              {first ? <Due iso={c.card?.date_due} noticeDays={noticeDays} /> : <span />}
              {line && <span className="text-caption text-muted-foreground tabular-nums">Usas {hidden ? "••" : line.percent} %</span>}
            </span>
            {bar(line, c.name)}
            {size === "l" && (rest.length > 0 || line) && (
              <span className="text-caption text-muted-foreground tabular-nums">
                {rest.length > 0 && `Y ${rest.map((p) => amount(p.amount, p.currency)).join(" y ")}. `}
                {line && `Te quedan ${amount(line.available, line.currency)} de línea.`}
              </span>
            )}
          </Link>
        );
      })}</FitRows>
    </section>
  );
}

/** Por clasificar (boceto Caso39): cuántos, desde cuándo esperan y «Clasificar» a la vista; con cero, lo
 *  celebra en vez de desaparecer. */
function Unclassified({ ctx: { h, d } }: { ctx: Ctx }) {
  if (h.unclassified === 0) {
    return (
      <Link to="/por-clasificar" className={SMALL}>
        <span className={LABEL}>Por clasificar</span>
        <Icon name="task_alt" className="text-income" />
        <span className="font-semibold">Todo clasificado</span>
        <span className="text-caption text-muted-foreground">No hay nada del banco esperando.</span>
      </Link>
    );
  }
  const oldest = (d.unclassified ?? []).reduce<string | null>((min, x) => (min === null || x.date < min ? x.date : min), null);
  return (
    <Link to="/por-clasificar" className={SMALL}>
      <span className={LABEL}>Por clasificar</span>
      <span className="text-amount-xl">{h.unclassified}</span>
      <span className="text-caption text-muted-foreground">del banco</span>
      <span className="mt-auto flex flex-col">
        {oldest && <span className="text-caption text-muted-foreground">Desde el {shortDate(oldest)}</span>}
        <span className="flex items-center gap-1 font-semibold">Clasificar<Icon name="arrow_forward" size="sm" /></span>
      </span>
    </Link>
  );
}

// --- Personas ------------------------------------------------------------------------------------

function People({ ctx, size }: { ctx: Ctx; size: Size }) {
  const { money } = ctx;
  const p = ctx.d.people!;
  const totals = <Facts items={[!isZero(p.owes_me) && ["Te deben", money(p.owes_me)], !isZero(p.i_owe) && ["Debes", money(p.i_owe)]]} />;
  if (size === "s") {
    const owed = !isZero(p.owes_me);
    return (
      <Link to="/personas" className={SMALL}>
        <span className={LABEL}>Personas</span>
        <span className={cn("text-amount-xl", owed && "text-income")}>{ctx.big(owed ? p.owes_me : p.i_owe)}</span>
        <span className="text-caption text-muted-foreground">{owed ? "te deben" : "debes"}</span>
        {owed && !isZero(p.i_owe) && <span className="mt-auto text-caption tabular-nums">Debes {money(p.i_owe)}</span>}
      </Link>
    );
  }
  const rows = [
    ...p.debtors.map((x) => ({ id: x.partner_id, name: x.name, amount: x.amount, days: x.oldest_days, late: x.overdue, owes: true })),
    ...p.creditors.map((x) => ({ id: x.partner_id, name: x.name, amount: x.amount, days: x.oldest_days, late: false, owes: false })),
  ].sort((a, b) => b.days - a.days).slice(0, size === "l" ? 6 : 3);
  return (
    <section aria-label="Quién me debe y a quién debo" className={cn(CARD, "flex-1")}>
      <Heading label="Personas" to="/personas" link="Ver todas" />
      {size === "l" && <div className="pb-2">{totals}</div>}
      <FitRows>{rows.map((r) => (
        <Link key={`${r.owes}${r.id}`} to={`/personas/${r.id}`} className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <Avatar name={r.name} />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate font-semibold">{r.name}</span>
            <span className={cn("text-caption", r.late ? "text-attention" : "text-muted-foreground")}>
              {r.days === 0 ? "Desde hoy" : r.days === 1 ? "Hace 1 día" : `Hace ${r.days} días`}
            </span>
          </span>
          <span className="flex flex-none flex-col items-end">
            <span className="text-caption text-muted-foreground">{r.owes ? "Te debe" : "Le debes"}</span>
            <span className={cn("text-amount whitespace-nowrap", r.owes && "text-income")}>{money(r.amount)}</span>
          </span>
        </Link>
      ))}</FitRows>
    </section>
  );
}

function LoanBlock({ ctx: { amount }, loan: l, title }: { ctx: Ctx; loan: CatalogData["loans"][number]; title?: boolean }) {
  const total = l.paid_count + l.left_count;
  const progress = Number(l.start_debt) > 0 ? Math.min(100, Math.round((1 - Number(l.debt) / Number(l.start_debt)) * 100)) : 0;
  const label = `${l.paid_count} de ${total} cuotas`;
  return (
    <Link to={`/prestamos/${l.account_id}`} className="flex flex-col gap-1.5 border-b border-border py-2 last:border-b-0">
      <span className="flex items-baseline justify-between gap-2">
        <span className="flex min-w-0 flex-col">
          <span className={cn("truncate", title ? "text-label text-muted-foreground" : "font-semibold")}>{l.name}</span>
          <span className="text-caption text-muted-foreground tabular-nums">{label}. Te falta {amount(l.debt, l.currency)}</span>
        </span>
        {l.next && (
          <span className="flex flex-none flex-col items-end">
            <span className="text-amount whitespace-nowrap">{amount(l.next.total, l.currency)}</span>
            <span className="text-caption text-muted-foreground whitespace-nowrap">el {shortDate(l.next.occurrence)}</span>
          </span>
        )}
      </span>
      <LoanProgress paid={l.paid_count} total={total} progress={progress} label={label} />
    </Link>
  );
}

function Loans({ ctx, size }: { ctx: Ctx; size: Size }) {
  const loans = loansOf(ctx.d);
  if (size === "s") {
    const l = loans[0]!;
    const total = l.paid_count + l.left_count;
    const progress = Number(l.start_debt) > 0 ? Math.min(100, Math.round((1 - Number(l.debt) / Number(l.start_debt)) * 100)) : 0;
    return (
      <Link to={`/prestamos/${l.account_id}`} className={SMALL}>
        <span className={LABEL}>Te falta</span>
        <span className="text-amount-xl">{ctx.big(l.debt, l.currency)}</span>
        <span className="truncate text-caption text-muted-foreground">{l.name}</span>
        <LoanProgress paid={l.paid_count} total={total} progress={progress} label={`${l.paid_count} de ${total} cuotas`} />
        <span className="text-caption text-muted-foreground">{l.paid_count} de {total} cuotas</span>
      </Link>
    );
  }
  return (
    <section aria-label="Mis préstamos" className={cn(CARD, "flex-1")}>
      <Heading label="Mis préstamos" to="/cuentas" link="Ver cuentas" />
      <FitRows>{loans.slice(0, size === "l" ? 3 : 1).map((l) => <LoanBlock key={l.account_id} ctx={ctx} loan={l} />)}</FitRows>
    </section>
  );
}

// --- El mes --------------------------------------------------------------------------------------

/** «noviembre» o «noviembre al día 10». */
function previousName(month: string, through: string | null | undefined) {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const prev = new Date(y, m - 2, 1);
  const name = monthName(`${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, "0")}`).split(" ")[0]!.toLowerCase();
  return through ? `${name} al día ${Number(through.slice(8))}` : name;
}

/** Cuánto cambió el gasto contra el mes pasado (boceto Caso40): «17 % menos», en verde si bajó y en ámbar
 *  si subió, y contra qué. */
function Change({ now, before, against }: { now: string; before: string; against: string }) {
  const a = Number(now), b = Number(before);
  if (!b) return <span className="text-caption text-muted-foreground">Sin datos de {against} para comparar</span>;
  const pct = Math.round(((a - b) / Math.abs(b)) * 100);
  if (pct === 0) return <span className="text-caption text-muted-foreground">Igual que {against}</span>;
  return (
    <span className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-caption text-muted-foreground">
      <Chip tone={pct < 0 ? "income" : "attention"}>{Math.abs(pct)} % {pct < 0 ? "menos" : "más"}</Chip>
      <span>que {against}</span>
    </span>
  );
}

function Compare({ ctx: { d, month, money, big }, small }: { ctx: Ctx; small: boolean }) {
  const s = d.spending!;
  const to = `/mas/reportes/gastos?p=${month}`;
  const change = <Change now={s.expense} before={s.previous} against={previousName(month, s.through)} />;
  if (small) {
    return (
      <Link to={to} className={SMALL}>
        <span className={LABEL}>Gastaste</span>
        <span className="text-amount-xl">{big(s.expense)}</span>
        {change}
      </Link>
    );
  }
  // Lo que más cambió, en palabras: «S/ 424.17 menos»
  const moved = [...s.groups].sort((x, y) => Math.abs(Number(subtract(y.amount, y.previous))) - Math.abs(Number(subtract(x.amount, x.previous))))
    .filter((g) => !isZero(subtract(g.amount, g.previous))).slice(0, 3);
  return (
    <section aria-label="Este mes y el pasado" className={cn(CARD, "flex-1")}>
      <Heading label="Este mes y el pasado" to={to} link="Ver gastos" />
      <span className="text-amount-xl">{money(s.expense)}</span>
      {change}
      <div className="mt-2 flex min-h-0 flex-1 flex-col">
        <FitRows>{moved.map((g) => {
          const diff = subtract(g.amount, g.previous);
          const up = !isNegative(diff);
          return (
              <span key={g.id} className="flex min-h-row-sm items-center gap-3 border-b border-border">
                <CategoryChip category={g} />
                <span className="min-w-0 flex-1 truncate font-semibold">{g.name}</span>
                <span className={cn("flex-none text-amount whitespace-nowrap", !up && "text-income")}>
                  {money(diff.replace("-", ""))} {up ? "más" : "menos"}
                </span>
              </span>
          );
        })}</FitRows>
      </div>
    </section>
  );
}

function Flow({ ctx: { h, hidden, month, money, big }, small }: { ctx: Ctx; small: boolean }) {
  const to = `/mas/reportes/flujo?p=${month}`;
  const short = isNegative(h.saved);
  if (small) {
    return (
      <Link to={to} className={SMALL}>
        <span className={LABEL}>{short ? "Te faltó" : "Te quedó"}</span>
        <span className={cn("text-amount-xl", short ? "text-expense" : "text-income")}>{big(h.saved.replace("-", ""))}</span>
        <span className="text-caption text-muted-foreground">
          {short ? "Salió más de lo que entró." : h.saved_percent === null ? "Este mes no entró nada." : `${hidden ? "••" : h.saved_percent} % de lo que entró.`}
        </span>
      </Link>
    );
  }
  const max = Math.max(Number(h.income_total), Number(h.expense_total));
  const rows = [
    { label: "Entró", value: h.income_total, tone: "income" as const },
    { label: "Salió", value: h.expense_total, tone: "expense" as const },
    { label: short ? "Faltó" : "Quedó", value: h.saved.replace("-", ""), tone: short ? "expense" as const : "trigo" as const },
  ];
  return (
    <section aria-label="Entró y salió" className={cn(CARD, "flex-1 gap-2")}>
      <Heading label="Entró y salió" to={to} link="Ver flujo" />
      <FitRows>{rows.map((r) => (
        <span key={r.label} className="grid grid-cols-3 items-center gap-3">
          <span className="font-semibold">{r.label}</span>
          <ProgressBar value={hidden ? 0 : Number(r.value)} max={max} tone={r.tone} size="md" />
          <span className="text-right text-amount whitespace-nowrap">{money(r.value)}</span>
        </span>
      ))}</FitRows>
    </section>
  );
}

/** Puedes gastar por día (boceto Caso40): en chico, el número y cuántos días; en ancho, además la barra
 *  con la rayita de tu ritmo y si vas por encima o por debajo. */
function PerDay({ ctx, small }: { ctx: Ctx; small: boolean }) {
  const { money } = ctx;
  const { b, each, leftDays, ahead } = perDay(ctx)!;
  const over = each === null;
  const head = (
    <>
      <span className={LABEL}>Puedes gastar</span>
      <span className={cn("text-amount-xl", over && "text-expense")}>{(small ? ctx.big : money)(over ? b.left.replace("-", "") : each!)}</span>
      <span className={cn("text-caption tabular-nums", over ? "font-semibold text-expense" : "text-muted-foreground")}>
        {over ? "Te pasaste del tope del mes." : leftDays === 1 ? "por día, solo hoy" : small ? `por día, ${leftDays} días más` : <>por día: te quedan <span className="whitespace-nowrap">{money(b.left)}</span> para {leftDays} días.</>}
      </span>
    </>
  );
  if (small) return <Link to="/presupuesto" className={SMALL}>{head}</Link>;
  const behind = isNegative(ahead);
  const total = Number(b.amount);
  const pace = monthPace(ctx.month, todayISO());
  return (
    <Link to="/presupuesto" className={SMALL}>
      {head}
      <span className="mt-auto flex flex-col gap-2">
        <ProgressBar value={total > 0 ? Math.min(Math.max(Number(b.spent) / total, 0), 1) : 1} tone={over ? "expense" : "foreground"} mark={pace}
          label={`Gastaste el ${total > 0 ? Math.round((Number(b.spent) / total) * 100) : 100} % del tope${pace === null ? "" : `; a tu ritmo irías en el ${Math.round(pace * 100)} %`}`} />
        {!over && !isZero(ahead) && (
          <span className="self-start">
            <Chip tone={behind ? "income" : "attention"}>Vas {money(ahead.replace("-", ""))} {behind ? "por debajo" : "por encima"} de tu ritmo</Chip>
          </span>
        )}
      </span>
    </Link>
  );
}

/** Gasto día a día (boceto Caso40): la escala llega hasta 3 veces tu promedio, para que un día grande (el
 *  alquiler) no aplaste a los demás; el que pasa de ahí se dibuja cortado y su monto va en «El día que más».
 *  Debajo, el primer día, hoy y el último, para ubicarse. */
function Daily({ ctx: { d, month, money, hidden }, large }: { ctx: Ctx; large: boolean }) {
  const s = d.spending!;
  const [y, m] = month.split("-").map(Number) as [number, number];
  const inMonth = new Date(y, m, 0).getDate();
  const today = todayISO();
  // Grande: el mes entero (lo que falta, en gris). Mediano: los últimos 14 días.
  const shown = large ? s.days : s.days.slice(-14);
  const future = large ? inMonth - s.days.length : 0;
  const values = shown.map((x) => Math.max(Number(x.amount), 0));
  const avg = Number(s.expense) / Math.max(s.days.length, 1);
  const pace = d.budget?.started && d.budget.plan_from !== null ? Number(d.budget.amount) / inMonth : null;
  const line = large && pace !== null ? pace : avg;
  const top = Math.max(Math.min(Math.max(...values, 1), avg * 3), line * 1.15, 1);
  const peak = shown.reduce((a, x) => (Number(x.amount) > Number(a.amount) ? x : a), shown[0]!);
  const avgText = money(fromCents(Math.round(avg * 100)));
  const dayMonth = (iso: string) => `${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
  const day = (iso: string) => (iso === today ? "hoy" : dayMonth(iso));
  const todayAt = shown.findIndex((x) => x.date === today);
  const at = todayAt < 0 ? -1 : (todayAt + 0.5) / (shown.length + future);
  const last = large ? dayMonth(`${month}-${String(inMonth).padStart(2, "0")}`) : day(shown.at(-1)!.date);
  return (
    <Link to={`/movimientos?mes=${month}&tipo=expense`} className={cn(CARD, "flex-1 gap-2")}>
      <span className={LABEL}>Gasto día a día</span>
      <div className={cn("flex flex-col gap-1", large && "min-h-28 flex-1")}>
        <div role="img" aria-label={`Una barra por día. Promedio: ${avgText} por día. El día que más: ${shortDate(peak.date)}, ${money(peak.amount)}.`}
          className={cn("relative flex items-end gap-0.5 border-b border-border", large ? "flex-1" : "h-16")}>
          {!hidden && (
            <span aria-hidden="true" className={cn("absolute inset-x-0 border-t-2 border-dashed", large && pace !== null ? "border-primary" : "border-muted-foreground")}
              style={{ bottom: `${(line / top) * 100}%` }} />
          )}
          {shown.map((x, i) => {
            const cut = !hidden && values[i]! > top;
            return (
              <span key={x.date} aria-hidden="true" className="flex h-full flex-1 flex-col justify-end">
                {cut && <span className={cn("mb-0.5 h-1.5 rounded-t-xs", x.date === today ? "bg-primary" : "bg-foreground")} />}
                <span className={cn(cut ? "rounded-none" : "rounded-t-xs", x.date === today ? "bg-primary" : "bg-foreground")}
                  style={{ height: `${hidden ? 8 : cut ? 90 : Math.max((values[i]! / top) * 100, 2)}%` }} />
              </span>
            );
          })}
          {Array.from({ length: future }, (_, i) => <span key={`f${i}`} aria-hidden="true" className="h-1 flex-1 rounded-t-xs bg-muted" />)}
        </div>
        <span aria-hidden="true" className="relative flex justify-between text-caption-sm text-muted-foreground tabular-nums">
          <span>{dayMonth(shown[0]!.date)}</span>
          {large && at > 0.2 && at < 0.8 && <span className="absolute -translate-x-1/2 font-semibold text-foreground" style={{ left: `${at * 100}%` }}>hoy</span>}
          <span>{last}</span>
        </span>
      </div>
      {large ? (
        <Facts items={[["El día que más", `${shortDate(peak.date)}, ${money(peak.amount)}`], ["Promedio", avgText],
          pace !== null && ["Tu ritmo", money(fromCents(Math.round(pace * 100)))]]} />
      ) : (
        <span className="text-caption text-muted-foreground">La raya es tu promedio: {avgText} por día.</span>
      )}
    </Link>
  );
}

// --- Tu plata ------------------------------------------------------------------------------------

/** La línea de los cierres de los últimos meses, sin ejes: es una mirada, el detalle está en Patrimonio. */
function Line({ values }: { values: number[] }) {
  const min = Math.min(...values), max = Math.max(...values);
  const y = (v: number) => 38 - ((v - min) / (max - min || 1)) * 34;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 100},${y(v)}`).join(" ");
  return (
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true" className="h-16 w-full">
      <polygon points={`0,40 ${pts} 100,40`} className="fill-trigo opacity-25" />
      <polyline points={pts} fill="none" strokeWidth="2" vectorEffect="non-scaling-stroke" className="stroke-trigo" />
    </svg>
  );
}

function NetWorth({ ctx: { d, money, hidden }, large }: { ctx: Ctx; large: boolean }) {
  const n = d.networth!;
  const first = n.months[0]!;
  const grew = subtract(n.today, first.amount);
  const up = !isNegative(grew);
  return (
    <Link to="/mas/reportes/patrimonio" className={cn(CARD, "flex-1 gap-2")}>
      <span className={LABEL}>Tu patrimonio en el año</span>
      {large && <span className="text-amount-xl">{money(n.today)}</span>}
      {!hidden && <Line values={n.months.map((p) => Number(p.amount))} />}
      <span className={cn("flex items-center gap-0.5 text-caption font-semibold tabular-nums", up ? "text-income" : "text-expense")}>
        <Icon name={up ? "north_east" : "south_east"} size="sm" />
        {up ? "Creció" : "Bajó"} {money(grew.replace("-", ""))} desde {shortDate(first.date)}
      </span>
      {large && (
        <div className="mt-1 flex min-h-0 flex-1 flex-col">
          <FitRows>{n.have.filter((p) => !isZero(p.amount)).map((p) => (
            <span key={p.key} className="flex min-h-control items-center justify-between gap-2 border-b border-border">
              <span className="truncate">{NET_PARTS[p.key]?.label ?? p.key}</span><span className="text-amount whitespace-nowrap">{money(p.amount)}</span>
            </span>
          ))}</FitRows>
          {/* Lo que debes va siempre, abajo: es lo que resta */}
          {!isZero(n.owe) && (
            <span className="flex min-h-control items-center justify-between gap-2 border-t-2 border-border">
              <span>Debes</span><span className="text-amount whitespace-nowrap text-expense">− {money(n.owe.replace("-", ""))}</span>
            </span>
          )}
        </div>
      )}
    </Link>
  );
}

function Dollar({ ctx: { d, h, amount, money }, small }: { ctx: Ctx; small: boolean }) {
  const r = rateOf(d)!;
  const name = r.currency === "USD" ? "Dólar" : r.currency === "EUR" ? "Euro" : r.currency;
  const held = h.foreign.find((f) => f.currency === r.currency);
  const gain = d.networth?.foreign.find((f) => f.currency === r.currency);
  const diff = gain ? subtract(gain.today, gain.book) : null;
  const facts = held && (
    <Facts items={[
      [`Tus ${CURRENCY_NAME[held.currency] ?? held.currency}`, amount(held.amount, held.currency)],
      ["Son", money(multiply(held.amount, held.rate))],
      diff !== null && !isZero(diff) && ["Por el cambio", `${isNegative(diff) ? "−" : "+"} ${money(diff.replace("-", ""))}`],
    ]} className="flex-col" />
  );
  return (
    <Link to="/mas/tipo-de-cambio" className={cn(SMALL, !small && held && "@2xs:grid @2xs:grid-cols-2 @2xs:gap-x-4")}>
      <span className="flex min-w-0 flex-col gap-2">
      <span className={LABEL}>{name}, SUNAT</span>
      <span className="grid grid-cols-2 gap-2">
        <span className="flex flex-col"><span className="text-caption text-muted-foreground">Compra</span><span className="text-amount-lg">{rateText(r.buy)}</span></span>
        <span className="flex flex-col"><span className="text-caption text-muted-foreground">Venta</span><span className="text-amount-lg">{rateText(r.sell)}</span></span>
      </span>
      <span className={cn("text-caption", r.stale ? "font-semibold text-attention" : "text-muted-foreground")}>
        {r.date === todayISO() ? "De hoy" : `Del ${shortDate(r.date)}`}
      </span>
      </span>
      {/* Las dos columnas, solo si el Inicio tiene dos por fila (a 280 px va una y no caben) */}
      {!small && held && <span className="hidden min-w-0 border-l border-border pl-4 @2xs:block">{facts}</span>}
    </Link>
  );
}

function Age({ ctx: { d } }: { ctx: Ctx }) {
  const days = d.budget!.age.days!;
  return (
    <Link to="/presupuesto" className={SMALL}>
      <span className={LABEL}>Edad del dinero</span>
      <span className="text-amount-xl">{days === 1 ? "1 día" : `${days} días`}</span>
      <span className="text-caption text-muted-foreground">Lo que gastas llegó hace {days === 1 ? "1 día" : `${days} días`}.</span>
      {days >= 30 && <Chip tone="income" className="mt-auto self-start">Tienes colchón</Chip>}
    </Link>
  );
}

const SHADES = ["bg-foreground", "bg-primary", "bg-trigo", "bg-muted-foreground"] as const;

function Where({ ctx: { d, hidden, money } }: { ctx: Ctx }) {
  const list = moneyAccounts(d);
  const total = list.reduce((s, a) => s + Number(a.base_total), 0);
  const top = list.slice(0, 3);
  const rest = list.slice(3).reduce((s, a) => s + Number(a.base_total), 0);
  const parts = [...top.map((a) => ({ key: String(a.id), name: a.name, value: Number(a.base_total) })),
    ...(rest > 0 ? [{ key: "otras", name: list.length === 4 ? list[3]!.name : `Otras ${list.length - 3}`, value: rest }] : [])];
  const pct = (v: number) => Math.round((v / total) * 100);
  return (
    <section aria-label="Dónde tienes tu plata" className={cn(CARD, "flex-1 gap-2")}>
      <Heading label="Dónde tienes tu plata" to="/cuentas" link="Ver cuentas" />
      <div role="img" aria-label={parts.map((p) => `${p.name}: ${hidden ? "••" : pct(p.value)} %`).join(", ")}
        className="flex h-3.5 gap-0.5 overflow-hidden rounded-full">
        {parts.map((p, i) => <span key={p.key} className={SHADES[i]} style={{ width: `${hidden ? 100 / parts.length : pct(p.value)}%` }} />)}
      </div>
      <FitRows>
        {parts.map((p, i) => (
          <span key={p.key} aria-hidden="true" className="flex items-center gap-2 border-b border-border py-2 last:border-b-0">
            <span className={cn("size-2.5 flex-none rounded-full", SHADES[i])} />
            <span className="min-w-0 flex-1 truncate">{p.name}</span>
            <span className="flex-none text-caption text-muted-foreground tabular-nums">{money(String(p.value))}</span>
            <span className="w-12 flex-none text-right font-semibold tabular-nums">{hidden ? "••" : pct(p.value)} %</span>
          </span>
        ))}
      </FitRows>
    </section>
  );
}
