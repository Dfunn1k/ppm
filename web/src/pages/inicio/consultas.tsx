// Los widgets del Inicio que piden una consulta nueva (boceto Caso33, tanda 3, 10-dic): Lo que viene, el
// Calendario del mes, Registrar rápido y Lo compartido. Sus datos llegan en useCatalogData (catalogo.tsx)
// solo si están puestos.
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import type { HomeUpcoming, UpcomingItem } from "@/api/hooks";
import { Avatar as Circle } from "@/components/Avatar";
import { FitRows } from "@/components/FitRows";
import { CategoryChip } from "@/components/CategorySheet";
import { Avatar } from "@/components/MoveBits";
import { Sheet } from "@/components/Sheet";
import { Facts, Icon } from "@/components/ui";
import { MONTHS, shortDate, todayISO } from "@/lib/dates";
import type { BodySize as Size, WidgetId } from "@/lib/homeLayout";
import { add, formatNumber, isNegative, isZero } from "@/lib/money";
import { monthName } from "@/lib/months";
import { cn } from "@/lib/utils";

import { CARD, type CatalogData, type Ctx, Heading, LABEL, SMALL } from "./common";

export const QUERIES = ["upcoming", "calendar", "quick", "shared"] as const satisfies readonly WidgetId[];
export type QueryId = (typeof QUERIES)[number];
export const isQuery = (id: WidgetId): id is QueryId => (QUERIES as readonly string[]).includes(id);

// --- Las fechas ----------------------------------------------------------------------------------

const DAY = 86_400_000;
const toDate = (iso: string) => new Date(`${iso}T00:00:00Z`);
const toISO = (d: Date) => d.toISOString().slice(0, 10);
export const plusDays = (iso: string, n: number) => toISO(new Date(toDate(iso).getTime() + n * DAY));
const WEEKDAYS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const SHORT_DAYS = ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"];

/** «Vie 12 dic». */
const dayLabel = (iso: string) => `${SHORT_DAYS[toDate(iso).getUTCDay()]} ${shortDate(iso)}`;

/** Lo que viene en el widget: desde mañana (lo de hoy está en Pendientes) hasta dentro de 30 días. */
export function upcomingRange() {
  const today = todayISO();
  return { from: plusDays(today, 1), to: plusDays(today, 30) };
}

/** El calendario ancho: dos semanas desde el lunes de esta; el grande: el mes que miras. */
export function calendarRange(size: Size, month: string) {
  if (size === "l") {
    const [y, m] = month.split("-").map(Number) as [number, number];
    return { from: `${month}-01`, to: toISO(new Date(Date.UTC(y, m, 0))) };
  }
  const today = todayISO();
  const monday = plusDays(today, -((toDate(today).getUTCDay() + 6) % 7));
  return { from: monday, to: plusDays(monday, 13) };
}

// --- Si tienen algo que mostrar ------------------------------------------------------------------

export function queryHas(id: QueryId, size: Size, d: CatalogData): boolean {
  switch (id) {
    case "upcoming": return (d.upcoming?.items.length ?? 0) > 0;
    case "calendar": return !!(size === "l" ? d.calendarMonth : d.calendarWeeks);   // un mes sin nada también se ve
    case "quick": return (d.frequent?.length ?? 0) > 0;
    case "shared": return (d.shared?.moves.length ?? 0) > 0;
  }
}

export function QueryBody({ id, size, ctx }: { id: QueryId; size: Size; ctx: Ctx }) {
  if (!queryHas(id, size, ctx.d)) return null;
  switch (id) {
    case "upcoming": return <Upcoming ctx={ctx} large={size === "l"} />;
    case "calendar": return <Calendar ctx={ctx} large={size === "l"} />;
    case "quick": return <Quick ctx={ctx} size={size} />;
    case "shared": return <Shared ctx={ctx} small={size === "s"} />;
  }
}

// --- Lo que viene --------------------------------------------------------------------------------

const ICON: Record<Exclude<UpcomingItem["kind"], "partner">, string> = { recurring: "event_repeat", loan: "real_estate_agent", card: "credit_card" };

/** Adónde lleva cada cosa que viene. */
function linkOf(i: UpcomingItem) {
  switch (i.kind) {
    case "recurring": return `/recurrentes/${i.recurring_id}`;
    case "loan": return `/prestamos/${i.account_id}`;
    case "card": return `/tarjetas/${i.account_id}`;
    case "partner": return `/personas/${i.partner_id}`;
  }
}

/** «Luis te paga» o «Le pagas a Luis»; lo demás, su nombre. */
function nameOf(i: UpcomingItem) {
  if (i.kind !== "partner") return i.name;
  return isNegative(i.amount) ? `Le pagas a ${i.name}` : `${i.name} te paga`;
}

/** − 44.90 o + 400.00, con el símbolo si no es la moneda base. */
function Signed({ ctx, value, currency }: { ctx: Ctx; value: string; currency: string }) {
  const out = isNegative(value);
  const text = ctx.hidden ? "••••"
    : currency === ctx.h.currency ? formatNumber(value.replace("-", ""), ctx.lang) : ctx.amount(value.replace("-", ""), currency);
  return <span className={cn("flex-none text-amount whitespace-nowrap", !out && "text-income")}>{out ? "−" : "+"} {text}</span>;
}

function UpcomingRow({ ctx, item: i }: { ctx: Ctx; item: UpcomingItem }) {
  return (
    <Link to={linkOf(i)} className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
      {i.kind === "partner" ? <Avatar name={i.name} /> : <Circle icon={ICON[i.kind]} />}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate font-semibold">{nameOf(i)}</span>
        <span className="text-caption text-muted-foreground">{dayLabel(i.date)}</span>
      </span>
      <Signed ctx={ctx} value={i.amount} currency={i.currency} />
    </Link>
  );
}

/** Lo neto de una lista, en moneda base (lo que no tiene tipo de cambio no suma). */
const net = (items: UpcomingItem[]) => items.reduce((s, i) => (i.base ? add(s, i.base) : s), "0");

function Upcoming({ ctx, large }: { ctx: Ctx; large: boolean }) {
  const items = ctx.d.upcoming!.items;
  const week = items.filter((i) => i.date <= plusDays(todayISO(), 7));
  const total = net(week);
  return (
    <section aria-label="Lo que viene" className={cn(CARD, "flex-1")}>
      <Heading label="Lo que viene" to="/recurrentes" link="Ver recurrentes" />
      <FitRows>{items.slice(0, large ? 6 : 3).map((i) => <UpcomingRow key={`${i.kind}${i.recurring_id ?? i.account_id ?? i.partner_id}${i.date}`} ctx={ctx} item={i} />)}</FitRows>
      {week.length > 0 && !isZero(total) && (
        <span className="mt-auto flex items-center justify-between gap-2 pt-3 text-caption text-muted-foreground tabular-nums">
          En los próximos 7 días
          <span className={cn("font-semibold", isNegative(total) ? "text-foreground" : "text-income")}>
            {isNegative(total) ? "−" : "+"} {ctx.money(total.replace("-", ""))}
          </span>
        </span>
      )}
    </section>
  );
}

// --- Calendario del mes --------------------------------------------------------------------------

/** Las cosas de cada día. */
function byDay(list: HomeUpcoming | undefined) {
  const out = new Map<string, UpcomingItem[]>();
  for (const i of list?.items ?? []) out.set(i.date, [...(out.get(i.date) ?? []), i]);
  return out;
}

function Calendar({ ctx, large }: { ctx: Ctx; large: boolean }) {
  const today = todayISO();
  const range = calendarRange(large ? "l" : "m", ctx.month);
  const days = byDay(large ? ctx.d.calendarMonth : ctx.d.calendarWeeks);
  const first = [...days.keys()].sort()[0];
  const [picked, setPicked] = useState<string | null>(null);
  const [sheet, setSheet] = useState(false);
  const side = useRef<HTMLDivElement>(null);
  const shown = picked ?? first ?? null;
  const count = (toDate(range.to).getTime() - toDate(range.from).getTime()) / DAY + 1;
  const lead = (toDate(range.from).getUTCDay() + 6) % 7;            // el mes no siempre empieza en lunes
  const cells = [...Array<null>(lead).fill(null), ...Array.from({ length: count }, (_, k) => plusDays(range.from, k))];
  const title = large ? monthName(ctx.month) : "Las próximas dos semanas";
  // Lo del día: al lado del mes si el widget es bien ancho (el panorámico); si no, en una hoja (boceto Caso38)
  const pick = (iso: string) => {
    setPicked(iso);
    if (side.current?.offsetParent == null) setSheet(true);
  };
  const detail = (iso: string | null) => (!iso || (days.get(iso) ?? []).length === 0
    ? <p className="py-3 text-caption text-muted-foreground">{iso ? `El ${dayLabel(iso).toLowerCase()} no viene nada.` : "No viene nada en estos días."}</p>
    : (days.get(iso) ?? []).map((i) => <UpcomingRow key={`${i.kind}${i.recurring_id ?? i.account_id ?? i.partner_id}`} ctx={ctx} item={i} />));
  return (
    <section aria-label="Calendario del mes" className={cn(CARD, "@container flex-1 gap-2")}>
      <h2 className={LABEL}>{title}</h2>
      <div className="flex min-h-0 flex-1 gap-5">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="grid grid-cols-7 text-center text-caption-sm font-semibold text-muted-foreground uppercase" aria-hidden="true">
            {["L", "M", "M", "J", "V", "S", "D"].map((d, k) => <span key={k}>{d}</span>)}
          </div>
          <div role="group" aria-label={title} className="grid grid-cols-7">
            {cells.map((iso, k) => {
              if (!iso) return <span key={`x${k}`} />;
              const list = days.get(iso) ?? [];
              const pays = list.some((i) => isNegative(i.amount));
              const gets = list.some((i) => !isNegative(i.amount));
              const past = iso < today;
              const [, mm, dd] = iso.split("-");
              const what = list.length === 0 ? "nada" : list.length === 1 ? "1 cosa" : `${list.length} cosas`;
              return (
                <button key={iso} type="button" aria-pressed={iso === picked} aria-haspopup="dialog"
                  aria-label={`${WEEKDAYS[toDate(iso).getUTCDay()]} ${Number(dd)} de ${MONTHS[Number(mm) - 1]}: ${what}`}
                  onClick={() => pick(iso)}
                  className={cn("hit-area mx-auto flex size-9 flex-col items-center justify-center rounded-full text-body tabular-nums",
                    past && "text-muted-foreground", iso === today && "font-semibold ring-2 ring-foreground ring-inset",
                    iso === picked && "bg-primary font-semibold text-primary-foreground")}>
                  {Number(dd)}
                  <span aria-hidden="true" className="flex h-1.5 gap-0.5">
                    {pays && <span className="size-1.5 rounded-full bg-attention" />}
                    {gets && <span className="size-1.5 rounded-full bg-income" />}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
        <div ref={side} className="hidden min-h-0 w-72 flex-none flex-col gap-1 border-l border-border pl-5 @2xl:flex">
          {shown && <h3 className={LABEL}>{dayLabel(shown)}</h3>}
          <FitRows>{detail(shown)}</FitRows>
        </div>
      </div>
      <Sheet title={picked ? dayLabel(picked) : title} open={sheet} onClose={() => setSheet(false)}>
        <div className="flex flex-col pb-2">{detail(picked)}</div>
      </Sheet>
    </section>
  );
}

// --- Registrar rápido ----------------------------------------------------------------------------

/** Cada fila abre Registrar ya lleno. Es un botón y no un enlace: en el celular la transición entre
 *  pantallas navega por los enlaces sin su estado (lib/transitions.tsx), y aquí el estado es el gasto. */
function Quick({ ctx, size }: { ctx: Ctx; size: Size }) {
  const navigate = useNavigate();
  const list = ctx.d.frequent!.slice(0, size === "s" ? 2 : size === "m" ? 4 : 8);
  const open = (f: (typeof list)[number]) => navigate("/registrar", { state: { quick: f } });
  const price = (f: (typeof list)[number]) => (f.amount ? ctx.amount(f.amount, f.currency) : null);
  if (size === "s") {
    return (
      <section aria-label="Registrar rápido" className={SMALL}>
        <h2 className={LABEL}>Registrar rápido</h2>
        {list.map((f) => (
          <button key={`${f.ref}${f.category_id}${f.account_id}`} type="button" onClick={() => open(f)}
            className="flex min-h-control items-center justify-between gap-2 border-t border-border text-left">
            <span className="truncate font-semibold">{f.ref}</span>
            {price(f) && <span className="flex-none text-caption tabular-nums">{price(f)}</span>}
          </button>
        ))}
      </section>
    );
  }
  return (
    <section aria-label="Registrar rápido" className={cn(CARD, "flex-1")}>
      <Heading label="Registrar rápido" to="/registrar" link="Otro gasto" />
      <FitRows>{list.map((f) => (
        <button key={`${f.ref}${f.category_id}${f.account_id}`} type="button" onClick={() => open(f)}
          className="flex min-h-row-sm items-center gap-3 border-b border-border text-left last:border-b-0">
          <CategoryChip category={f} />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate font-semibold">{f.ref}</span>
            <span className="truncate text-caption text-muted-foreground">{price(f) ? `${price(f)}, ${f.account}` : f.account}</span>
          </span>
          <Icon name="add" className="text-muted-foreground" />
        </button>
      ))}</FitRows>
    </section>
  );
}

// --- Lo compartido -------------------------------------------------------------------------------

/** «Luis», «Luis y Carla», «Luis, Carla y Rosa». */
const people = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} y ${names.at(-1)}`);

function Shared({ ctx, small }: { ctx: Ctx; small: boolean }) {
  const s = ctx.d.shared!;
  const { money } = ctx;
  const when = ctx.month === todayISO().slice(0, 7) ? "este mes" : `en ${monthName(ctx.month).split(" ")[0]!.toLowerCase()}`;
  if (small) {
    return (
      <Link to="/personas" className={SMALL}>
        <span className={LABEL}>Lo compartido</span>
        <span className="text-amount-xl">{ctx.big(s.mine)}</span>
        <span className="text-caption text-muted-foreground tabular-nums">Tu parte {when}, de <span className="whitespace-nowrap">{money(s.total)}</span></span>
      </Link>
    );
  }
  return (
    <section aria-label="Lo compartido" className={cn(CARD, "flex-1")}>
      <Heading label={`Lo compartido ${when}`} to="/personas" link="Ver personas" />
      <FitRows>{s.moves.slice(0, 3).map((m) => (
        <Link key={m.id} to={`/movimientos/${m.id}`} className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate font-semibold">{m.ref}</span>
            <span className="truncate text-caption text-muted-foreground">
              {m.paid_by_other ? `Pagó ${people(m.people)}` : `Con ${people(m.people)}`}, {shortDate(m.date)}
            </span>
          </span>
          <span className="flex flex-none flex-col items-end">
            <span className="text-caption text-muted-foreground">tu parte</span>
            <span className="text-amount whitespace-nowrap">{ctx.hidden ? "••••" : formatNumber(m.mine, ctx.lang)}</span>
          </span>
        </Link>
      ))}</FitRows>
      {(!isZero(s.owed) || !isZero(s.owe)) && (
        <Facts className="pt-3" items={[!isZero(s.owed) && ["De esto te deben", money(s.owed)], !isZero(s.owe) && ["De esto debes", money(s.owe)]]} />
      )}
    </section>
  );
}
