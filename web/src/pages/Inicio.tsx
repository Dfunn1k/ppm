// I1 · Inicio: lo que realmente tengo hoy (los dólares al tipo de hoy) arriba y fijo; debajo, tus widgets
// en una cuadrícula (boceto Caso32, 9-dic): Pendientes, Para mayo (en trigo, el sello de PPM),
// Presupuesto, en qué se va la plata, mis cuentas y los últimos movimientos, más los del catálogo
// (Caso33, 10-dic: inicio/catalogo.tsx) y los que eliges (una categoría, una etiqueta o una cuenta:
// inicio/eliges.tsx), en el orden y el tamaño que elegiste en «Editar el Inicio».
// Se guarda en tu cuenta. El ojo esconde todos los montos.
import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";

import { type Home, useBudget, useHome, useMe, usePending, useUpdateMe } from "@/api/hooks";
import { usePanelFor } from "@/components/AppNav";
import { FitRows } from "@/components/FitRows";
import { Avatar } from "@/components/Avatar";
import { Button, IconButton } from "@/components/Button";
import { CategoryChip } from "@/components/CategorySheet";
import { FilterChip } from "@/components/Chip";
import { MoveAmount, MoveIcon, MoveLine, MoveName, moveBits } from "@/components/MoveBits";
import { activityCaption, NoticeAmounts, noticeView, sectionOf } from "@/components/Pending";
import { Pill } from "@/components/Pill";
import { SectionAction, SectionHeading } from "@/components/SectionHeading";
import { ProgressBar } from "@/components/ProgressBar";
import { OptionList, Sheet } from "@/components/Sheet";
import { HomeSkeleton } from "@/components/Skeleton";
import { ErrorAlert, Facts, Icon } from "@/components/ui";
import { shortDate, todayISO } from "@/lib/dates";
import { useDragSort } from "@/lib/dragSort";
import {
  type BodySize, bodySize, type ChosenId, isChosen, moveTo, PERIOD_NAME, SIZE_NAME, type Size, TILE, type Widget, widgetKey,
  WIDGETS,
} from "@/lib/homeLayout";
import { CURRENCY_NAME, formatAmount, formatWhole, isNegative, isZero, multiply, rateText, symbolOf } from "@/lib/money";
import { monthName, monthOptions } from "@/lib/months";
import { cn } from "@/lib/utils";
import { CatalogBody, catalogHas, inCatalog, useCatalogData } from "@/pages/inicio/catalogo";
import { CARD, type Ctx, Heading, type PendingItem } from "@/pages/inicio/common";
import { isQuery, QueryBody, queryHas } from "@/pages/inicio/consultas";
import { ChosenBody, chosenHas, chosenName, chosenOptions, NOTHING, PICK } from "@/pages/inicio/eliges";
import { Gallery } from "@/pages/inicio/Galeria";
import { budgetLines, LeftPill } from "@/pages/presupuesto/common";

const ONE: Record<string, string> = { USD: "dólar", EUR: "euro" };

/** En Editar (hasta que se edite en el mismo Inicio), cada widget es una caja con sus controles y su vista
 *  previa: 2 columnas en el celular y la tablet, 4 desde 1024 px; el chico es media fila en la computadora. */
function editPlace(size: Size) {
  if (size === "s") return "col-span-2 lg:col-span-1";
  return size === "m" ? "col-span-2" : "col-span-2 lg:row-span-2";
}

export function Inicio() {
  const me = useMe().data;
  const [params, setParams] = useSearchParams();
  const month = params.get("mes") ?? todayISO().slice(0, 7);
  const home = useHome(month);
  const layout = me?.home_layout ?? [];
  const update = useUpdateMe();
  const [picking, setPicking] = useState(false);
  // El modo Editar vive en la dirección (?editar=1): se puede abrir directo y sobrevive a recargar
  const editing = params.has("editar");
  // Pendientes y los datos de cada widget se esperan junto con el resto: si llegan después, empujan lo
  // de abajo. Solo se piden los de los widgets puestos.
  const pending = usePending();
  // En Editar se piden los datos de todos, para las vistas previas de la galería
  const catalog = useCatalogData(layout, month, editing);
  const setEditing = (on: boolean) => setParams((p) => {
    const next = new URLSearchParams(p);
    if (on) next.set("editar", "1"); else next.delete("editar");
    return next;
  }, { replace: true });
  const notice = (useLocation().state as { notice?: string } | null)?.notice;
  const lang = me?.lang ?? "es-PE";
  const hidden = !!me?.ui_private;
  // Con el widget Por clasificar puesto, Pendientes no lo repite (Caso33, 3A)
  const items = usePendingItems(lang, hidden, layout.some((w) => w.id === "unclassified"));

  if (!me?.currency || home.isPending || pending.isPending || (!editing && catalog.isPending)) return <HomeSkeleton />;
  if (home.isError) return <main className="mx-auto max-w-md px-6 pt-8 md:max-w-160"><ErrorAlert>{home.error.message}</ErrorAlert></main>;
  const h = home.data;
  const amount = (v: string, cur: string) => (hidden ? `${symbolOf(cur)} ••••` : formatAmount(v, symbolOf(cur), lang));
  const money = (v: string) => amount(v, h.currency);
  const big = (v: string, cur = h.currency) => (hidden ? `${symbolOf(cur)} ••••` : formatWhole(v, symbolOf(cur), lang));
  const ctx: Ctx = {
    h, month, lang, hidden, amount, money, big, noticeDays: me.notice_days, pending: items, lateCount: pending.data?.late ?? 0, d: catalog.data,
  };
  const b = catalog.data.budget;
  // Un widget sin nada que mostrar no ocupa lugar (como antes): Pendientes al día, sin plan, sin gastos
  const own: Partial<Record<Widget["id"], boolean>> = {
    pending: items.length > 0, saved: true, recent: true,
    budget: !!b?.started && b.plan_from !== null, spending: h.top.length > 0, accounts: h.accounts.length > 0,
  };
  const has = (w: Widget) => (isChosen(w.id) ? chosenHas(w, ctx.d) : isQuery(w.id) ? queryHas(w.id, bodySize(w.size), ctx.d)
    : inCatalog(w.id) ? catalogHas(w.id, ctx) : !!own[w.id]);
  const save = (next: Widget[]) => update.mutate({ home_layout: next });
  const shown = layout.filter(has);

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-8 pb-28 md:max-w-160 md:pb-10 lg:max-w-7xl lg:px-10 lg:pt-10">
      {editing ? (
        <EditHome layout={layout} custom={me.home_layout_custom} ctx={ctx} has={has} onSave={save}
          onReset={() => update.mutate({ home_layout_reset: true })} onDone={() => setEditing(false)} error={update.error?.message} />
      ) : (
        <>
          <Top ctx={ctx} name={me.name} onPick={() => setPicking(true)} onHide={() => update.mutate({ ui_private: !hidden })}
            onEdit={() => setEditing(true)} notice={notice} />
          <div className="@container mt-5 lg:mt-6">
            {/* Celdas cuadradas (boceto Caso38): cada widget mide lo que su tamaño */}
            <div className="tile-grid">
              {shown.map((w) => (
                <div key={widgetKey(w)} className={cn("flex min-h-0 min-w-0 flex-col", TILE[w.size])}>
                  <WidgetBody w={w} size={bodySize(w.size)} ctx={ctx} />
                </div>
              ))}
            </div>
            {shown.length === 0 && <p className="text-caption text-muted-foreground">Quitaste todos los widgets. Con «Editar el Inicio» los vuelves a poner.</p>}
          </div>
          <Button variant="secondary" start="dashboard_customize" className="mt-5 w-full lg:hidden" onClick={() => setEditing(true)}>
            Editar el Inicio
          </Button>
        </>
      )}

      <Sheet title="Elige el mes" open={picking} onClose={() => setPicking(false)}>
        <OptionList search={false} value={month} options={monthOptions().map((v) => ({ value: v, label: monthName(v) }))}
          onPick={(v) => {
            setParams(v === todayISO().slice(0, 7) ? {} : { mes: v }, { replace: true });   // Editar no tiene el mes
            setPicking(false);
          }} />
      </Sheet>
    </main>
  );
}

/** Lo fijo de arriba (3A): el mes, el ojo y lo que realmente tengo hoy. */
function Top({ ctx, name, onPick, onHide, onEdit, notice }: {
  ctx: Ctx; name: string; onPick: () => void; onHide: () => void; onEdit: () => void; notice?: string;
}) {
  const { h, month, hidden, amount, money } = ctx;
  // Lo que tienes, guardas y debes, como etiqueta y valor (caso 7)
  const today = hidden
    ? <span className="inline-flex items-center gap-1"><Icon name="visibility_off" size="sm" />Montos escondidos. Toca el ojo para verlos</span>
    : <Facts items={[
      ["Tienes", money(h.have_total)],
      !isZero(h.custody_total) && ["Guardas", money(h.custody_total)],
      ["Debes", isZero(h.owe_total) ? "Nada" : money(h.owe_total)],
    ]} />;
  return (
    // En escritorio el saldo va a la izquierda y el mes, el ojo y Editar a la derecha
    <div className="flex flex-col lg:flex-row-reverse lg:items-end lg:gap-6">
      <div className="flex items-center gap-2 lg:flex-none">
        <button type="button" aria-haspopup="dialog" onClick={onPick} className="flex min-h-control flex-1 items-center gap-0.5 text-title-2 lg:flex-none lg:rounded-lg lg:border lg:border-border lg:px-4 lg:text-body lg:font-semibold">
          {monthName(month)}<Icon name="expand_more" size="md" className="text-muted-foreground" />
        </button>
        <button type="button" aria-pressed={hidden} aria-label={hidden ? "Mostrar los montos" : "Esconder los montos"}
          onClick={onHide}
          className={`grid size-control flex-none place-items-center rounded-full ${hidden ? "bg-secondary text-secondary-foreground" : "hover:bg-muted"}`}>
          <Icon name={hidden ? "visibility_off" : "visibility"} size="md" />
        </button>
        <Button variant="secondary" start="dashboard_customize" className="hidden lg:inline-flex" onClick={onEdit}>Editar</Button>
        <Link to="/mas/cuenta" aria-label={`Mi cuenta: ${name}`}
          className="grid size-control flex-none place-items-center rounded-full bg-secondary font-semibold text-secondary-foreground lg:hidden">
          {name[0]?.toUpperCase()}
        </Link>
      </div>
      <div className="flex flex-col lg:min-w-0 lg:flex-1">
        {notice && <div className="mt-4 lg:mt-0 lg:mb-4"><ErrorAlert>{notice}</ErrorAlert></div>}
        <span className="mt-5 text-caption text-muted-foreground lg:mt-0">Lo que realmente tengo hoy</span>
        <h1 className="text-amount-display">{money(h.real_total)}</h1>
        <span className="mt-1 text-caption text-muted-foreground tabular-nums">{today}</span>
        {h.foreign.map((f) => (
          <Facts key={f.currency} className="mt-1" items={[
            [`Tus ${CURRENCY_NAME[f.currency] ?? f.currency}`, amount(f.amount, f.currency)],
            ["Son", money(multiply(f.amount, f.rate))],
            [`1 ${ONE[f.currency] ?? f.currency} ${f.rate_date === todayISO() ? "hoy" : `el ${shortDate(f.rate_date)}`}`, rateText(f.rate)],
          ]} />
        ))}
        {h.foreign.filter((f) => f.stale).map((f) => (
          <div key={f.currency} role="status" className="mt-4 flex items-start gap-3 rounded-md bg-attention-soft p-3 text-caption text-attention">
            <Icon name="currency_exchange" />
            <span>
              <b>El tipo de cambio del {ONE[f.currency] ?? f.currency} es del {shortDate(f.rate_date)}.</b>{" "}
              SUNAT no publica uno nuevo desde hace {daysSince(f.rate_date)} días; tus {CURRENCY_NAME[f.currency] ?? f.currency} se cuentan con ese mientras tanto.
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Lo de adentro de un widget, en su tamaño. */
function WidgetBody({ w, size, ctx }: { w: Widget; size: BodySize; ctx: Ctx }) {
  if (isChosen(w.id)) return <ChosenBody w={w} size={size} ctx={ctx} />;
  if (isQuery(w.id)) return <QueryBody id={w.id} size={size} ctx={ctx} />;
  if (inCatalog(w.id)) return <CatalogBody id={w.id} size={size} ctx={ctx} />;
  switch (w.id) {
    case "pending": return <PendingCard ctx={ctx} rows={size === "l" ? 6 : 3} />;
    case "saved": return size === "s" ? <SavedSmall ctx={ctx} /> : <SavedCard ctx={ctx} />;
    case "budget": return <BudgetCard month={ctx.month} money={ctx.money} big={ctx.big} small={size === "s"} />;
    case "spending": return <SpendingCard ctx={ctx} rows={size === "l" ? 6 : 3} />;
    case "accounts": return <AccountsCard ctx={ctx} list={size === "l"} />;
    case "recent": return <RecentCard ctx={ctx} rows={size === "l" ? 6 : 3} />;
  }
}

/** Para mayo, ancho: el de siempre. */
function SavedCard({ ctx: { h, hidden, money } }: { ctx: Ctx }) {
  const percent = h.saved_percent ?? 0;
  const negative = isNegative(h.saved);
  return (
    <section aria-label="Para mayo" className={cn(CARD, "flex-1 gap-3")}>
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-label text-muted-foreground">Para mayo</h2>
        <span className="text-caption text-muted-foreground tabular-nums">{h.saved_percent === null ? "" : `${hidden ? "••" : percent} % de lo que entró`}</span>
      </div>
      <ProgressBar value={hidden ? 0 : Math.max(percent, 0)} max={100} tone="trigo" size="lg"
        label={hidden ? "Barra de lo que te quedó en el mes" : negative || percent === 0 ? "Este mes no creció tu patrimonio" : `Te quedó el ${percent} % de lo que entró`} />
      <span className="font-semibold tabular-nums">{savedSentence(h, money)}</span>
      <div className="grid grid-cols-2 gap-3 border-t border-border pt-3 tabular-nums">
        <span className="flex flex-col">
          <span className="text-caption text-muted-foreground">Entró</span>
          <span className="flex items-center gap-0.5 font-semibold text-income"><Icon name="south_west" />+ {money(h.income_total)}</span>
        </span>
        <span className="flex flex-col">
          <span className="text-caption text-muted-foreground">Salió</span>
          <span className="flex items-center gap-0.5 font-semibold text-expense"><Icon name="north_east" />− {money(h.expense_total)}</span>
        </span>
      </div>
    </section>
  );
}

function savedSentence(h: Home, money: (v: string) => string) {
  if (isNegative(h.saved)) return `Este mes salió ${money(h.saved.replace("-", ""))} más de lo que entró.`;
  if (isZero(h.income_total) && isZero(h.expense_total)) return "Todavía no hay movimientos este mes.";
  return `Tu patrimonio creció ${money(h.saved)} este mes.`;
}

/** Para mayo, chico: el porcentaje, la barra y cuánto creció. */
function SavedSmall({ ctx: { h, hidden, money } }: { ctx: Ctx }) {
  const percent = h.saved_percent ?? 0;
  const negative = isNegative(h.saved);
  const quiet = isZero(h.income_total) && isZero(h.expense_total);
  return (
    <section aria-label="Para mayo" className={cn(CARD, "flex-1 gap-2")}>
      <h2 className="text-label text-muted-foreground">Para mayo</h2>
      <span className="text-amount-xl">{hidden ? "•• %" : h.saved_percent === null ? "—" : `${percent} %`}</span>
      <ProgressBar value={hidden ? 0 : Math.max(percent, 0)} max={100} tone="trigo"
        label={hidden ? "Barra de lo que te quedó en el mes" : negative || percent === 0 ? "Este mes no creció tu patrimonio" : `Te quedó el ${percent} % de lo que entró`} />
      <span className={cn("text-caption tabular-nums", negative ? "font-semibold text-expense" : "text-muted-foreground")}>
        {quiet ? "Sin movimientos este mes." : negative
          ? <>Salió <span className="whitespace-nowrap">{money(h.saved.replace("-", ""))}</span> más.</>
          : <>Creció <span className="whitespace-nowrap">{money(h.saved)}</span>.</>}
      </span>
    </section>
  );
}

/** El presupuesto en una mirada (boceto Caso30, sección 4): lo gastado de tu tope, lo que te queda y
 *  las líneas que se pasaron. En chico, solo lo gastado y lo que queda. Solo si el mes tiene plan. */
function BudgetCard({ month, money, big, small }: { month: string; money: (v: string) => string; big: (v: string) => string; small: boolean }) {
  const b = useBudget(month).data;
  if (!b?.started || b.plan_from === null) return null;
  const over = isNegative(b.left);
  const reds = budgetLines(b).filter((l) => isNegative(l.left));
  const to = month === todayISO().slice(0, 7) ? "/presupuesto" : `/presupuesto?mes=${month}`;
  const bar = (
    <ProgressBar value={Number(b.amount) > 0 ? Math.min(Math.max(Number(b.spent) / Number(b.amount), 0), 1) : over ? 1 : 0}
      tone={over ? "expense" : "foreground"} />
  );
  const left = over
    ? <>Te pasaste <span className="whitespace-nowrap">{money(b.left.replace("-", ""))}</span> del tope.</>
    : <>Te quedan <span className="whitespace-nowrap">{money(b.left)}</span>.</>;
  if (small) {
    return (
      <Link to={to} className={cn(CARD, "flex-1 gap-2")}>
        <span className="text-label text-muted-foreground">Presupuesto de {monthName(month).split(" ")[0]!.toLowerCase()}</span>
        <span className={cn("text-amount-xl", over && "text-expense")}>{big(b.spent)}</span>
        {bar}
        <span className={cn("text-caption tabular-nums", over ? "font-semibold text-expense" : "text-muted-foreground")}>{left}</span>
        {reds.length > 0 && (
          <span className="text-caption font-semibold text-expense">{reds.length === 1 ? `${reds[0]!.name} se pasó.` : `${reds.length} líneas se pasaron.`}</span>
        )}
      </Link>
    );
  }
  return (
    <Link to={to} className={cn(CARD, "flex-1 gap-2")}>
      <span className="text-label text-muted-foreground">Presupuesto de {monthName(month).split(" ")[0]!.toLowerCase()}</span>
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span className={`text-amount-xl ${over ? "text-expense" : ""}`}>{money(b.spent)}</span>
        <span className="text-caption text-muted-foreground tabular-nums">de {money(b.amount)}</span>
      </span>
      {bar}
      <span className={`text-caption tabular-nums ${over ? "font-semibold text-expense" : "text-muted-foreground"}`}>{left}</span>
      <FitRows>{reds.slice(0, 2).map((l) => (
        <span key={l.id} className="flex items-center justify-between gap-2 border-t border-border pt-2 text-body-sm">
          <span className="truncate">{l.name}</span><LeftPill value={l.left} money={money} />
        </span>
      ))}</FitRows>
      {reds.length > 2 && <span className="text-caption text-expense">y {reds.length - 2} más se pasaron</span>}
      <span className="mt-auto self-end text-caption font-semibold text-primary-strong underline">Ver presupuesto</span>
    </Link>
  );
}

function SpendingCard({ ctx: { h, month, money }, rows }: { ctx: Ctx; rows: number }) {
  return (
    <section aria-label="En qué se va la plata" className={cn(CARD, "flex-1")}>
      <Heading label="En qué se va la plata" to={`/movimientos?mes=${month}&tipo=expense`} link="Ver todo" />
      <FitRows>{h.top.slice(0, rows).map((t) => (
        <Link key={t.id} to={`/movimientos?mes=${month}&categoria=${t.id}&categoria_nombre=${encodeURIComponent(t.name)}`}
          className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <CategoryChip category={t} />
          <span className="flex min-w-0 flex-1 flex-col gap-1.5">
            <span className="flex justify-between gap-2">
              <span className="truncate font-semibold">{t.name}</span>
              <span className="flex-none text-amount whitespace-nowrap">{money(t.amount)}</span>
            </span>
            <ProgressBar value={t.share} max={100} tone="category" color={t.color} />
          </span>
        </Link>
      ))}</FitRows>
    </section>
  );
}

/** Mis cuentas: en ancho, tarjetas que se deslizan; en grande, en lista (las que caben). */
function AccountsCard({ ctx: { h, amount, money }, list }: { ctx: Ctx; list: boolean }) {
  const rows = h.accounts.map((a) => (
          <Link key={a.id} to={`/cuentas/${a.id}`}
            className={list
              ? "flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0"
              : "flex w-38 flex-none flex-col gap-1 rounded-xl border border-border bg-background p-3"}>
            {list ? <Avatar kind="account" icon={a.icon ?? "payments"} /> : (
              <span className="flex min-w-0 items-center gap-1.5 text-caption text-muted-foreground">
                <Icon name={a.icon ?? "payments"} size="sm" /><span className="truncate">{a.name}</span>
              </span>
            )}
            {list && <span className="min-w-0 flex-1 truncate font-semibold">{a.name}</span>}
            <span className={cn("flex flex-col", list && "items-end")}>
              <span className="font-semibold tabular-nums">{amount(a.amount, a.currency)}</span>
              {a.currency !== h.currency && <span className="text-caption text-muted-foreground tabular-nums">{money(a.base)} hoy</span>}
            </span>
          </Link>
  ));
  return (
    <section aria-label="Mis cuentas" className={cn(CARD, "flex-1 gap-2", list && "gap-0")}>
      <Heading label="Mis cuentas" to="/mas/inicio" link="Elegir cuáles" />
      {list ? <FitRows>{rows}</FitRows> : <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 lg:-mx-5 lg:px-5">{rows}</div>}
    </section>
  );
}

function RecentCard({ ctx: { h, lang, hidden }, rows }: { ctx: Ctx; rows: number }) {
  return (
    <section aria-label="Últimos movimientos" className={cn(CARD, "flex-1")}>
      <Heading label="Últimos movimientos" to="/movimientos" link="Ver todos" />
      {h.recent.length === 0 && <span className="py-3 text-caption text-muted-foreground">Todavía no registras nada. Toca + para empezar.</span>}
      <FitRows>{h.recent.slice(0, rows).map((x) => (
        <Link key={x.id} to={`/movimientos/${x.id}`} className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <MoveIcon move={x} />
          <span className="flex min-w-0 flex-1 flex-col">
            <MoveName move={x} />
            <MoveLine bits={moveBits(x, h.currency, lang, x.date === todayISO() ? "Hoy" : shortDate(x.date))} tags={x.tags} />
          </span>
          {hidden ? <span className="text-amount text-muted-foreground">••••</span> : <MoveAmount move={x} base={h.currency} lang={lang} />}
        </Link>
      ))}</FitRows>
    </section>
  );
}

const ORDER = { late: 0, today: 1, soon: 2 } as const;

/** En modo privado, «S/ 50.00» → «S/ ••••» en los textos de los avisos. */
const AMOUNT = /(S\/|US\$|€)\s?[\d.,]+/g;

/** Los avisos y actividades, del más urgente al menos; sin los por clasificar si tienen su widget. */
function usePendingItems(lang: string, hidden: boolean, noUnclassified: boolean): PendingItem[] {
  const box = usePending().data;
  if (!box) return [];
  return [
    ...box.notices.filter((n) => !(noUnclassified && n.kind === "suspense")).map((n) => {
      const v = noticeView(n, box.today, lang);
      return { key: n.key, to: v.to, title: v.name, amounts: hidden ? v.amounts.map((a) => a.replace(AMOUNT, "$1 ••••")) : v.amounts, caption: v.caption, late: n.late, date: n.date, section: sectionOf(n, box.today) };
    }),
    ...box.activities.map((a) => ({
      key: `a${a.id}`, to: "/pendientes", title: a.summary, amounts: [] as string[], caption: activityCaption(a, box.today), late: a.late, date: a.date,
      section: sectionOf(a, box.today),
    })),
  ].sort((x, y) => ORDER[x.section] - ORDER[y.section] || x.date.localeCompare(y.date));
}

/** Pendientes: cuántos hay, cuántos vencidos y los más urgentes que caben (hasta 3 en ancho y 6 en grande). */
function PendingCard({ ctx: { pending: items, lateCount }, rows }: { ctx: Ctx; rows: number }) {
  const panelFor = usePanelFor();
  if (items.length === 0) return null;
  return (
    <section aria-label="Pendientes" className={cn(CARD, "flex-1")}>
      <SectionHeading action={<SectionAction to="/pendientes" className="underline">Ver todo</SectionAction>}>
        <span className="flex items-center gap-1.5">
          Pendientes<Pill>{items.length}</Pill>{lateCount > 0 && <Pill attention>{lateCount === 1 ? "1 vencido" : `${lateCount} vencidos`}</Pill>}
        </span>
      </SectionHeading>
      <FitRows>{items.slice(0, rows).map((i) => (
        <Link key={i.key} to={i.to} state={panelFor(i.to)} className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <span aria-hidden="true" className={`size-2 flex-none rounded-full ${i.late ? "bg-attention" : "bg-muted-foreground"}`} />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate font-semibold">{i.title}</span>
            <span className={`truncate text-caption ${i.late ? "text-attention" : "text-muted-foreground"}`}>{i.caption}</span>
          </span>
          <NoticeAmounts amounts={i.amounts} />
        </Link>
      ))}</FitRows>
    </section>
  );
}

/** El modo Editar (boceto Caso32, sección 3): cada widget con su manija para arrastrar (2B), sus
 *  flechas, sus tamaños y la × para quitarlo; los que eliges, además, «Cuál» (y la etiqueta, cuándo:
 *  Caso33, tanda 2). Cada cambio se guarda al momento; «Listo» solo sale. */
function EditHome({ layout, custom, ctx, has, onSave, onReset, onDone, error }: {
  layout: Widget[]; custom: boolean; ctx: Ctx; has: (w: Widget) => boolean;
  onSave: (next: Widget[]) => void; onReset: () => void; onDone: () => void; error?: string;
}) {
  const [focus, setFocus] = useState<string | null>(null);
  const [gallery, setGallery] = useState(false);
  const [which, setWhich] = useState<Widget | null>(null);   // el que está eligiendo «Cuál»
  const { drag, handle } = useDragSort((from, to) => onSave(moveTo(layout, from, to)));
  const list = drag ? moveTo(layout, drag.from, drag.over) : layout;
  const at = (w: Widget) => `[data-widget="${widgetKey(w)}"]`;

  // Al mover, quitar o agregar, el foco sigue al widget (o a su botón de agregar)
  useEffect(() => {
    if (!focus) return;
    // La lista cambia un instante después de guardar: se espera a que el destino exista
    const el = document.querySelector<HTMLElement>(focus);
    const target = el && (el as HTMLButtonElement).disabled
      ? document.querySelector<HTMLElement>(`${focus.split(" ")[0]} button:not(:disabled)`) : el;
    if (!target) return;
    target.focus();
    setFocus(null);
  }, [focus, layout]);

  const move = (i: number, by: number, tool: string) => {
    onSave(moveTo(layout, i, i + by));
    setFocus(`${at(layout[i]!)} [data-tool="${tool}"]`);
  };
  // Al quitar uno, el foco pasa al que quedó en su lugar (o a «Agregar un widget» si no queda ninguno)
  const remove = (i: number) => {
    const next = layout[i + 1] ?? layout[i - 1];
    onSave(layout.filter((_, k) => k !== i));
    setFocus(next ? `${at(next)} [data-tool="up"]` : "[data-add-open]");
  };
  const add = (w: Widget) => {
    onSave([...layout, w]);
    setFocus(`${at(w)} [data-tool="up"]`);
  };
  /** Cambiar algo de un widget (su tamaño, cuál o cuándo) y dejar el foco en `tool`. */
  const change = (w: Widget, next: Widget, tool?: string) => {
    onSave(layout.map((x) => (widgetKey(x) === widgetKey(w) ? next : x)));
    if (tool) setFocus(`${at(next)} [data-tool="${tool}"]`);
  };
  /** Lo que se puede elegir: sin lo que ya tiene otro widget igual (con el mismo cuándo). */
  const options = (id: ChosenId, period: Widget["period"], except?: Widget) => chosenOptions(id, ctx.d).filter((o) =>
    !layout.some((x) => x !== except && x.id === id && (x.period ?? null) === (period ?? null) && String(x.ref) === o.value));

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-title-2">Editar el Inicio</h1>
        <Button size="sm" icon={false} className="w-auto flex-none justify-center" onClick={onDone}>Listo</Button>
      </div>
      <p className="mt-1 text-caption text-muted-foreground">
        Lo de arriba (el mes, el ojo y lo que tienes hoy) no se mueve. Arrastra un widget de su manija o usa las flechas; cada cambio se guarda solo.
      </p>
      {error && <div className="mt-3"><ErrorAlert>{error}</ErrorAlert></div>}

      <div className="@container mt-4">
        <ul aria-label="Tus widgets" className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-5">
          {list.map((w, i) => {
            const meta = WIDGETS[w.id];
            const chosen = isChosen(w.id);
            const name = chosen ? chosenName(w, ctx.d) : meta.name;
            const dragged = drag !== null && i === drag.over;
            return (
              <li key={widgetKey(w)} data-widget={widgetKey(w)} data-sort-index={i}
                className={cn("flex min-w-0 flex-col gap-2 rounded-xl border-2 border-dashed border-border bg-card p-3",
                  editPlace(w.size), dragged && "border-solid border-ring shadow-lg")}>
                <div className="flex items-center gap-1">
                  <span aria-hidden="true" {...handle(i)} title="Arrastrar"
                    className="grid size-control flex-none cursor-grab touch-none place-items-center rounded-full text-muted-foreground hover:bg-muted active:cursor-grabbing">
                    <Icon name="drag_indicator" size="md" />
                  </span>
                  <h2 className="flex min-w-0 flex-1 flex-col">
                    {chosen && <span className="text-caption text-muted-foreground">{meta.name}</span>}
                    <span className="truncate font-semibold">{name}</span>
                  </h2>
                  <IconButton icon="close" label={`Quitar ${name}`} onClick={() => remove(i)} />
                </div>
                {/* Los tamaños y las flechas: en una fila si caben; si no (un chico en la computadora), en dos */}
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <div role="radiogroup" aria-label={`Tamaño de ${name}`} className="flex flex-wrap gap-2">
                    {meta.sizes.map((s) => (
                      <FilterChip key={s} radio pressed={w.size === s} onClick={() => w.size !== s && change(w, { ...w, size: s })}>
                        {SIZE_NAME[s]}
                      </FilterChip>
                    ))}
                  </div>
                  <div className="ml-auto flex">
                    <IconButton icon="arrow_upward" label={`Subir ${name}`} data-tool="up" disabled={i === 0} onClick={() => move(i, -1, "up")} />
                    <IconButton icon="arrow_downward" label={`Bajar ${name}`} data-tool="down" disabled={i === list.length - 1} onClick={() => move(i, 1, "down")} />
                  </div>
                </div>
                {chosen && (
                  <div className="flex flex-wrap items-center gap-2">
                    <button type="button" data-tool="which" aria-haspopup="dialog" onClick={() => setWhich(w)}
                      className="flex min-h-control min-w-0 items-center gap-1 rounded-lg border border-border px-3 text-left">
                      <span className="text-muted-foreground">Cuál:</span>
                      <span className="truncate font-semibold">{name}</span>
                      <Icon name="expand_more" className="text-muted-foreground" />
                    </button>
                    {w.id === "tag" && (
                      <div role="radiogroup" aria-label={`Cuándo de ${name}`} className="flex flex-wrap gap-2">
                        {(["month", "year"] as const).map((p) => {
                          const taken = layout.some((x) => x !== w && x.id === "tag" && x.ref === w.ref && x.period === p);
                          return (
                            <FilterChip key={p} radio pressed={w.period === p} disabled={taken && w.period !== p}
                              onClick={() => w.period !== p && change(w, { ...w, period: p }, "which")}>
                              {PERIOD_NAME[p]}
                            </FilterChip>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
                <div inert aria-hidden="true" className="max-h-48 overflow-hidden opacity-50">
                  {has(w)
                    ? <WidgetBody w={w} size={bodySize(w.size)} ctx={ctx} />
                    : <span className="text-caption">Ahora no tiene nada que mostrar: aparece cuando haya.</span>}
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      {list.length === 0 && <p className="text-caption text-muted-foreground">Quitaste todos los widgets.</p>}
      <Button variant="secondary" start="add" className="mt-6" data-add-open onClick={() => setGallery(true)}>
        Agregar un widget
      </Button>
      <Gallery open={gallery} onClose={() => setGallery(false)} layout={layout} has={has} onAdd={add}
        options={(id, period) => options(id, period)} nothing={NOTHING}
        preview={(w, size) => <WidgetBody w={w} size={bodySize(size)} ctx={ctx} />} />
      {which && isChosen(which.id) && (
        <Sheet title={PICK[which.id]} open onClose={() => setWhich(null)}>
          <OptionList value={String(which.ref)} options={options(which.id, which.period, which)}
            onPick={(v) => {
              setWhich(null);
              if (v !== String(which.ref)) change(which, { ...which, ref: Number(v) }, "which");
              else setFocus(`${at(which)} [data-tool="which"]`);
            }} />
        </Sheet>
      )}
      {custom && (
        <Button variant="ghost" className="mt-4 self-start" onClick={onReset}>Volver al Inicio de siempre</Button>
      )}
    </>
  );
}

/** Cuántos días pasaron desde esa fecha hasta hoy. */
function daysSince(iso: string) {
  const [y, m, d] = iso.split("-").map(Number);
  const [ty, tm, td] = todayISO().split("-").map(Number);
  return Math.round((Date.UTC(ty!, tm! - 1, td!) - Date.UTC(y!, m! - 1, d!)) / 86_400_000);
}
