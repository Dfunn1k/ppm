// I1 · Inicio: lo que realmente tengo hoy (los dólares al tipo de hoy) arriba y fijo; debajo, tus widgets
// en una cuadrícula (boceto Caso32, 9-dic): Pendientes, Para mayo (en trigo, el sello de PPM),
// Presupuesto, en qué se va la plata, mis cuentas y los últimos movimientos, más los del catálogo
// (Caso33, 10-dic: inicio/catalogo.tsx) y los que eliges (una categoría, una etiqueta o una cuenta:
// inicio/eliges.tsx), en el orden y el tamaño que elegiste en «Editar el Inicio».
// Se guarda en tu cuenta. El ojo esconde todos los montos.
import { lazy, type ReactNode, Suspense, useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";

import { type Home, useBudget, useHome, useMe, usePending, useUpdateMe } from "@/api/hooks";
import { usePanelFor } from "@/components/AppNav";
import { FitRows, Grouped } from "@/components/FitRows";
import { Avatar } from "@/components/Avatar";
import { Button } from "@/components/Button";
import { CategoryChip } from "@/components/CategorySheet";
import { Chip, FilterChip } from "@/components/Chip";
import { clipBit, MoveAmount, MoveIcon, MoveLine, MoveName, moveBits } from "@/components/MoveBits";
import { activityCaption, NoticeAmounts, noticeView, sectionOf } from "@/components/Pending";
import { Pill } from "@/components/Pill";
import { SectionAction, SectionHeading } from "@/components/SectionHeading";
import { ProgressBar, SplitBar } from "@/components/ProgressBar";
import { OptionList, Sheet } from "@/components/Sheet";
import { HomeSkeleton } from "@/components/Skeleton";
import { ErrorAlert, Facts, Icon } from "@/components/ui";
import { shortDate, todayISO } from "@/lib/dates";
import {
  type BodySize, bodySize, type ChosenId, isChosen, moveTo, PERIOD_NAME, type Size, SIZE_NAME, TILE, type Widget, widgetKey,
  WIDGETS,
} from "@/lib/homeLayout";
import { CURRENCY_NAME, formatAmount, formatWhole, isNegative, isZero, multiply, rateText, symbolOf } from "@/lib/money";
import { monthName, monthOptions } from "@/lib/months";
import { cn } from "@/lib/utils";
import { CatalogBody, catalogHas, inCatalog, useCatalogData } from "@/pages/inicio/catalogo";
import { CARD, type Ctx, Heading, LABEL, monthPace, type PendingItem, SMALL } from "@/pages/inicio/common";
import { isQuery, QueryBody, queryHas } from "@/pages/inicio/consultas";
import { ChosenBody, chosenHas, chosenName, chosenOptions, NOTHING, PICK } from "@/pages/inicio/eliges";
import { Gallery } from "@/pages/inicio/Galeria";
import { abs, budgetLines } from "@/pages/presupuesto/common";

const ONE: Record<string, string> = { USD: "dólar", EUR: "euro" };

export function Inicio() {
  const me = useMe().data;
  const [params, setParams] = useSearchParams();
  const month = params.get("mes") ?? todayISO().slice(0, 7);
  const home = useHome(month);
  const layout = me?.home_layout ?? [];
  const update = useUpdateMe();
  const [picking, setPicking] = useState(false);
  const [gallery, setGallery] = useState(false);
  const [menu, setMenu] = useState<string | null>(null);       // el widget con su menú abierto
  const [focus, setFocus] = useState<string | null>(null);     // a dónde va el foco cuando la lista cambie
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
  // Al quitar, agregar o mover desde el menú, el foco sigue al widget (o a «Agregar» si no queda ninguno).
  // La lista cambia un instante después de guardar: se espera a que el destino exista
  useEffect(() => {
    if (!focus) return;
    const el = document.querySelector<HTMLElement>(focus);
    if (!el) return;
    el.focus();
    setFocus(null);
  }, [focus, layout]);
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
  const grab = (w: Widget) => `[data-widget="${widgetKey(w)}"] [data-tool="grab"]`;
  const edit: Edit = {
    remove: (w) => {
      const i = layout.indexOf(w);
      const next = layout[i + 1] ?? layout[i - 1];
      save(layout.filter((x) => x !== w));
      setMenu(null);
      setFocus(next ? grab(next) : "[data-add-open]");
    },
    add: (w) => {
      save([...layout, w]);
      setFocus(grab(w));
    },
    change: (w, next) => {
      save(layout.map((x) => (x === w ? next : x)));
      if (menu === widgetKey(w)) setMenu(widgetKey(next));
    },
    move: (w, by) => {
      const i = layout.indexOf(w);
      save(moveTo(layout, i, i + by));
    },
    // Lo que se puede elegir: sin lo que ya tiene otro widget igual (con el mismo cuándo)
    options: (id, period, except) => chosenOptions(id, catalog.data).filter((o) => !layout.some((x) =>
      x !== except && x.id === id && (x.period ?? null) === (period ?? null) && String(x.ref) === o.value)),
  };
  const menuOf = menu ? layout.find((w) => widgetKey(w) === menu) : undefined;

  const nameOf = (w: Widget) => (isChosen(w.id) ? chosenName(w, ctx.d) : WIDGETS[w.id].name);

  const tileBody = (w: Widget, size: Size) => (editing && !has(w)
    ? <div className={cn(CARD, "flex-1 gap-1")}><span className="font-semibold">{nameOf(w)}</span><span className="text-caption text-muted-foreground">Ahora no tiene nada que mostrar: aparece cuando haya.</span></div>
    : <WidgetBody w={w} size={bodySize(size)} ctx={ctx} />);
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-8 pb-28 md:max-w-160 md:pb-10 lg:max-w-7xl lg:px-10 lg:pt-10">
      {editing && <EditBar onAdd={() => setGallery(true)} onDone={() => setEditing(false)} />}
      {/* La barra flota arriba: este espacio, de su mismo alto, evita que tape tus montos */}
      {editing && <div aria-hidden="true" className="pt-safe-top"><div className="h-14" /></div>}
      <Top ctx={ctx} name={me.name} onPick={() => setPicking(true)} onHide={() => update.mutate({ ui_private: !hidden })}
        onEdit={() => setEditing(true)} editing={editing} notice={notice} />
      {editing && update.error && <div className="mt-3"><ErrorAlert>{update.error.message}</ErrorAlert></div>}
      <div className="mt-5 lg:mt-6">
        {editing && <p className="mb-3 text-caption text-muted-foreground">Arrastra un widget para moverlo. Estira su esquina para cambiarle el tamaño, o tócala para ver más.</p>}
        {/* Celdas cuadradas (boceto Caso38): cada widget mide lo que su tamaño; en Editar, se mueve ahí mismo */}
        <Suspense fallback={<StillBoard widgets={layout.filter(has)} body={tileBody} onEnterEdit={() => setEditing(true)} />}>
          <Board layout={layout} editing={editing} has={has} nameOf={nameOf} onEnterEdit={() => setEditing(true)} onSave={save}
            onRemove={(w) => edit.remove(w)} onMenu={(w) => setMenu(widgetKey(w))} body={tileBody} />
        </Suspense>
        {!editing && shown.length === 0 && <p className="text-caption text-muted-foreground">Quitaste todos los widgets. Con «Editar el Inicio» los vuelves a poner.</p>}
        {editing && layout.length === 0 && <p className="text-caption text-muted-foreground">Quitaste todos los widgets. Con «Agregar» los vuelves a poner.</p>}
      </div>
      {editing ? (
        me.home_layout_custom && (
          <Button variant="ghost" className="mt-6 self-start" onClick={() => update.mutate({ home_layout_reset: true })}>Volver al Inicio de siempre</Button>
        )
      ) : (
        <Button variant="secondary" start="dashboard_customize" className="mt-5 w-full lg:hidden" onClick={() => setEditing(true)}>
          Editar el Inicio
        </Button>
      )}
      {editing && (
        <>
          <Gallery open={gallery} onClose={() => setGallery(false)} layout={layout} has={has} onAdd={edit.add}
            options={(id, period) => edit.options(id, period)} nothing={NOTHING}
            preview={(w, size) => <WidgetBody w={w} size={bodySize(size)} ctx={ctx} />} />
          {menuOf && <WidgetMenu w={menuOf} name={nameOf(menuOf)} index={layout.indexOf(menuOf)} count={layout.length} edit={edit}
            onClose={() => setMenu(null)} />}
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
function Top({ ctx, name, onPick, onHide, onEdit, editing, notice }: {
  ctx: Ctx; name: string; onPick: () => void; onHide: () => void; onEdit: () => void; editing: boolean; notice?: string;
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
        {!editing && <Button variant="secondary" start="dashboard_customize" className="hidden lg:inline-flex" onClick={onEdit}>Editar</Button>}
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
    case "pending": return <PendingCard ctx={ctx} size={size} />;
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
          <span className="font-semibold text-income">+ {money(h.income_total)}</span>
        </span>
        <span className="flex flex-col">
          <span className="text-caption text-muted-foreground">Salió</span>
          <span className="font-semibold">− {money(h.expense_total)}</span>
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

/** El presupuesto en una mirada (boceto Caso40): la barra con la rayita de tu ritmo. En chico, lo que te
 *  queda; en ancho, lo gastado de tu tope y las dos líneas más cerca de su tope. Solo si el mes tiene plan. */
function BudgetCard({ month, money, big, small }: { month: string; money: (v: string) => string; big: (v: string) => string; small: boolean }) {
  const b = useBudget(month).data;
  if (!b?.started || b.plan_from === null) return null;
  const over = isNegative(b.left);
  const to = month === todayISO().slice(0, 7) ? "/presupuesto" : `/presupuesto?mes=${month}`;
  const total = Number(b.amount);
  const pace = monthPace(month, todayISO());
  const spentPct = total > 0 ? Math.round((Number(b.spent) / total) * 100) : 0;
  const bar = (
    <ProgressBar value={total > 0 ? Math.min(Math.max(Number(b.spent) / total, 0), 1) : over ? 1 : 0} tone={over ? "expense" : "foreground"}
      mark={pace} label={`Gastaste el ${spentPct} % del tope${pace === null ? "" : `; a tu ritmo irías en el ${Math.round(pace * 100)} %`}`} />
  );
  const reds = budgetLines(b).filter((l) => isNegative(l.left));
  if (small) {
    return (
      <Link to={to} className={SMALL}>
        <span className={LABEL}>Presupuesto</span>
        <span className={cn("text-amount-xl", over && "text-expense")}>{big(abs(b.left))}</span>
        <span className={cn("text-caption tabular-nums", over ? "font-semibold text-expense" : "text-muted-foreground")}>
          {over ? "te pasaste del tope" : <>quedan de <span className="whitespace-nowrap">{big(b.amount)}</span></>}
        </span>
        {reds.length > 0 && (
          <span className="text-caption font-semibold text-expense">{reds.length === 1 ? `${reds[0]!.name} se pasó.` : `${reds.length} líneas se pasaron.`}</span>
        )}
        <span className="mt-auto">{bar}</span>
      </Link>
    );
  }
  // Las dos líneas más cerca de su tope (o pasadas): las que hay que mirar, en una frase cada una
  const near = budgetLines(b).filter((l) => Number(l.planned) > 0)
    .sort((x, y) => Number(y.spent) / Number(y.planned) - Number(x.spent) / Number(x.planned)).slice(0, 2);
  return (
    <Link to={to} className={SMALL}>
      <span className={LABEL}>Presupuesto de {monthName(month).split(" ")[0]!.toLowerCase()}</span>
      <span className="flex flex-wrap items-baseline gap-x-2">
        <span className={cn("text-amount-xl", over && "text-expense")}>{money(b.spent)}</span>
        <span className="text-caption text-muted-foreground tabular-nums">de {money(b.amount)}</span>
      </span>
      {bar}
      <FitRows>{near.map((l) => (
        <span key={l.id} className={cn("truncate pt-1 text-caption tabular-nums", isNegative(l.left) ? "font-semibold text-expense" : "text-muted-foreground")}>
          {l.name}: {isNegative(l.left) ? `te pasaste ${money(abs(l.left))}` : `quedan ${money(l.left)}`}
        </span>
      ))}</FitRows>
    </Link>
  );
}

function SpendingCard({ ctx: { h, month, money, hidden }, rows }: { ctx: Ctx; rows: number }) {
  const large = rows > 3;
  const shown = h.top.slice(0, rows);
  return (
    <section aria-label="En qué se va la plata" className={cn(CARD, "flex-1")}>
      <Heading label="En qué se va la plata" to={`/movimientos?mes=${month}&tipo=expense`} link="Ver todo" />
      {large && (
        <div className="flex flex-col gap-2 pb-2">
          <span className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-amount-xl">{money(h.expense_total)}</span>
            <span className="text-caption text-muted-foreground">gastaste este mes</span>
          </span>
          {!hidden && <SplitBar parts={h.top.map((t) => ({ key: t.id, value: Number(t.amount), color: t.color }))} />}
        </div>
      )}
      <FitRows>{shown.map((t) => (
        <Link key={t.id} to={`/movimientos?mes=${month}&categoria=${t.id}&categoria_nombre=${encodeURIComponent(t.name)}`}
          className="flex min-h-row-sm items-center gap-3 border-b border-border last:border-b-0">
          <CategoryChip category={t} />
          <span className="flex min-w-0 flex-1 flex-col gap-1.5">
            <span className="flex items-baseline justify-between gap-2">
              <span className="truncate font-semibold">{t.name}</span>
              <span className="flex flex-none items-baseline gap-2">
                {large && !hidden && <span className="text-caption text-muted-foreground tabular-nums">{Math.round(t.share)} %</span>}
                <span className="text-amount whitespace-nowrap">{money(t.amount)}</span>
              </span>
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

/** «Hoy», «Ayer» o «12 dic». */
function dayName(iso: string) {
  const today = todayISO();
  if (iso === today) return "Hoy";
  const y = new Date(`${today}T00:00:00Z`);
  y.setUTCDate(y.getUTCDate() - 1);
  return iso === y.toISOString().slice(0, 10) ? "Ayer" : shortDate(iso);
}

/** Últimos movimientos (boceto Caso39): en grande, agrupados por día. Debajo del nombre, una sola cosa: lo
 *  que falta (por confirmar, en ámbar), la persona o la cuenta; sin fechas repetidas ni pastillas cortadas. */
function RecentCard({ ctx: { h, lang, hidden }, rows }: { ctx: Ctx; rows: number }) {
  const shown = h.recent.slice(0, rows);
  const grouped = rows > 3;
  return (
    <section aria-label="Últimos movimientos" className={cn(CARD, "flex-1")}>
      <Heading label="Últimos movimientos" to="/movimientos" link="Ver todos" />
      {h.recent.length === 0 && <span className="py-3 text-caption text-muted-foreground">Todavía no registras nada. Toca + para empezar.</span>}
      <FitRows>{shown.map((x, k) => {
        const one = moveBits(x, h.currency, lang).filter((b) => b !== clipBit && b.icon !== "hub" && b.icon !== "currency_exchange")[0];
        return (
          <Grouped key={x.id} label={grouped && (k === 0 || shown[k - 1]!.date !== x.date) ? dayName(x.date) : null}>
            <Link to={`/movimientos/${x.id}`} className="flex min-h-row-sm items-center gap-3 border-b border-border">
              <MoveIcon move={x} />
              <span className="flex min-w-0 flex-1 flex-col">
                <MoveName move={x} />
                <MoveLine bits={one ? [one] : []} tags={[]} />
              </span>
              {hidden ? <span className="text-amount text-muted-foreground">••••</span> : <MoveAmount move={x} base={h.currency} lang={lang} plain />}
            </Link>
          </Grouped>
        );
      })}</FitRows>
    </section>
  );
}

/** Lo vencido primero; después lo que se paga hoy, lo demás de hoy y al final lo que puede esperar. */
const rank = (i: { section: "late" | "today" | "soon"; later: boolean; amounts: string[] }) =>
  i.section === "late" ? 0 : i.later ? 3 : i.amounts.length > 0 ? 1 : 2;

/** En modo privado, «S/ 50.00» → «S/ ••••» en los textos de los avisos. */
const AMOUNT = /(S\/|US\$|€)\s?[\d.,]+/g;

/** Los avisos y actividades, del más urgente al menos; sin los por clasificar si tienen su widget. */
function usePendingItems(lang: string, hidden: boolean, noUnclassified: boolean): PendingItem[] {
  const box = usePending().data;
  if (!box) return [];
  return [
    ...box.notices.filter((n) => !(noUnclassified && n.kind === "suspense")).map((n) => {
      const v = noticeView(n, box.today, lang);
      return { key: n.key, to: v.to, title: v.name, amounts: hidden ? v.amounts.map((a) => a.replace(AMOUNT, "$1 ••••")) : v.amounts, caption: v.caption, late: n.late, date: n.date, section: sectionOf(n, box.today), icon: v.icon, later: n.kind === "suspense" || sectionOf(n, box.today) === "soon" };
    }),
    ...box.activities.map((a) => ({
      key: `a${a.id}`, to: "/pendientes", title: a.summary, amounts: [] as string[], caption: activityCaption(a, box.today), late: a.late, date: a.date,
      section: sectionOf(a, box.today), icon: "task_alt", later: sectionOf(a, box.today) === "soon",
    })),
  ].sort((x, y) => rank(x) - rank(y) || x.date.localeCompare(y.date));
}

/** Lo que vence hoy o ya venció, con monto: va en ámbar. */
const urgent = (i: PendingItem) => i.section === "late" || (i.section === "today" && i.amounts.length > 0);

/** Pendientes (boceto Caso39): cada uno con su ícono, lo urgente primero y en ámbar. En chico, cuántos hay
 *  y el más urgente; en grande, agrupados en «Hoy» y «Cuando puedas», y si caben todos, que lo demás está al día. */
function PendingCard({ ctx: { pending: items, lateCount }, size }: { ctx: Ctx; size: BodySize }) {
  const panelFor = usePanelFor();
  if (items.length === 0) return null;
  const first = items[0]!;
  if (size === "s") {
    return (
      <Link to="/pendientes" className={SMALL}>
        <span className={LABEL}>Pendientes</span>
        <span className="text-amount-xl">{items.length}</span>
        <span className="text-caption text-muted-foreground">por hacer{lateCount > 0 && `, ${lateCount === 1 ? "1 vencido" : `${lateCount} vencidos`}`}</span>
        <Chip tone={urgent(first) ? "attention" : "muted"} icon={first.icon} className="mt-auto max-w-full self-start">
          <span className="min-w-0 truncate">{first.title}</span>
        </Chip>
      </Link>
    );
  }
  const rows = size === "l" ? 6 : 3;
  const shown = items.slice(0, rows);
  const label = (i: PendingItem, k: number) => {
    if (size !== "l") return null;
    const group = (x: PendingItem) => (x.later ? "Cuando puedas" : "Hoy");
    return k === 0 || group(shown[k - 1]!) !== group(i) ? group(i) : null;
  };
  return (
    <section aria-label="Pendientes" className={cn(CARD, "flex-1")}>
      <SectionHeading action={<SectionAction to="/pendientes" className="underline">Ver todo</SectionAction>}>
        <span className="flex items-center gap-1.5">
          Pendientes<Pill>{items.length}</Pill>{lateCount > 0 && <Pill attention>{lateCount === 1 ? "1 vencido" : `${lateCount} vencidos`}</Pill>}
        </span>
      </SectionHeading>
      <FitRows>{shown.map((i, k) => (
        <Grouped key={i.key} label={label(i, k)}>
          <Link to={i.to} state={panelFor(i.to)} className="flex min-h-row-sm items-center gap-3 border-b border-border">
            <Avatar kind={urgent(i) ? "attention" : "status"} icon={i.icon} />
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate font-semibold">{i.title}</span>
              <span className={cn("truncate text-caption", urgent(i) ? "text-attention" : "text-muted-foreground")}>{i.caption}</span>
            </span>
            <NoticeAmounts amounts={i.amounts} />
          </Link>
        </Grouped>
      ))}</FitRows>
      {size === "l" && items.length <= rows && <span className="mt-auto pt-3 text-caption text-muted-foreground">Lo demás está al día.</span>}
    </section>
  );
}

type Edit = {
  remove: (w: Widget) => void; add: (w: Widget) => void; change: (w: Widget, next: Widget) => void; move: (w: Widget, by: number) => void;
  options: (id: ChosenId, period: Widget["period"], except?: Widget) => { value: string; label: string; hint?: string }[];
};

/** Editar en el mismo Inicio (boceto Caso38, parte 2): arriba, fija, «Agregar», el título y «Listo». Cada
 *  cambio se guarda solo; «Listo» solo sale. Mide 56 px; la página le deja ese espacio y la ayuda va
 *  arriba de los widgets (14-dic, opción 1B). */
function EditBar({ onAdd, onDone }: { onAdd: () => void; onDone: () => void }) {
  // Lo que recibe el foco con Tab no queda tapado por la barra: la página deja su alto libre arriba
  useEffect(() => {
    const html = document.documentElement;
    html.style.scrollPaddingTop = "5rem";
    return () => { html.style.scrollPaddingTop = ""; };
  }, []);
  return (
    <div className="edit-bar-in pt-safe-top fixed inset-x-0 top-0 z-nav border-b border-border bg-background md:left-rail">
      <div className="mx-auto flex h-14 max-w-md items-center gap-3 px-4 md:max-w-160 lg:max-w-7xl lg:px-10">
        <Button variant="secondary" size="sm" start="add" className="w-auto flex-none" data-add-open onClick={onAdd}>Agregar</Button>
        <h1 className="min-w-0 flex-1 truncate text-center font-semibold">Editar el Inicio</h1>
        <Button size="sm" icon={false} className="w-auto flex-none justify-center" onClick={onDone}>Listo</Button>
      </div>
    </div>
  );
}

// El tablero que se arrastra (dnd-kit y motion) llega aparte, justo después de pintar: mientras tanto
// los widgets se ven en la misma cuadrícula, quietos (auditoría de velocidad, 21-dic)
// Se empieza a bajar apenas se carga este archivo, a la par de los datos: casi siempre llega antes que ellos.
const board = import("@/pages/inicio/tablero");
const Board = lazy(() => board.then((m) => ({ default: m.Board })));

/** Los widgets en su cuadrícula, sin arrastrar: lo mismo que pinta el tablero fuera de Editar. */
function StillBoard({ widgets, body, onEnterEdit }: { widgets: Widget[]; body: (w: Widget, size: Size) => ReactNode; onEnterEdit: () => void }) {
  // Si alguien mantiene presionado antes de que llegue el tablero, igual entra a Editar (sin tomar el widget)
  const press = useRef<{ timer: number; x: number; y: number } | null>(null);
  const cancel = () => { if (press.current) window.clearTimeout(press.current.timer); press.current = null; };
  useEffect(() => cancel, []);
  return (
    <div className="@container">
      <div className="tile-grid"
        onTouchStart={(e) => { const t = e.touches[0]; if (!t) return; cancel(); press.current = { x: t.clientX, y: t.clientY, timer: window.setTimeout(() => { press.current = null; onEnterEdit(); }, 500) }; }}
        onTouchMove={(e) => { const t = e.touches[0]; if (t && press.current && Math.hypot(t.clientX - press.current.x, t.clientY - press.current.y) > 8) cancel(); }}
        onTouchEnd={cancel} onTouchCancel={cancel}>
        {widgets.map((w) => (
          <div key={widgetKey(w)} data-widget={widgetKey(w)} className={cn("relative flex min-h-0 min-w-0 flex-col no-callout", TILE[w.size])}>
            <div className="flex min-h-0 flex-1 flex-col">{body(w, w.size)}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** El menú de un widget (al tocar su esquina): su tamaño, cuál y cuándo (los que eliges), moverlo un
 *  lugar y quitarlo. Es también el camino del lector de pantalla, que no arrastra. */
function WidgetMenu({ w, name, index, count, edit, onClose }: {
  w: Widget; name: string; index: number; count: number; edit: Edit; onClose: () => void;
}) {
  const [which, setWhich] = useState(false);
  const meta = WIDGETS[w.id];
  const chosen = isChosen(w.id);
  return (
    <Sheet title={name} open onClose={onClose}>
      <div className="flex flex-col gap-5 pb-2">
        {meta.sizes.length > 1 && (
          <div className="flex flex-col gap-2">
            <span className="text-label text-muted-foreground">Tamaño</span>
            <div role="radiogroup" aria-label={`Tamaño de ${name}`} className="flex flex-wrap gap-2">
              {meta.sizes.map((s) => (
                <FilterChip key={s} radio pressed={w.size === s} onClick={() => w.size !== s && edit.change(w, { ...w, size: s })}>
                  {SIZE_NAME[s]}
                </FilterChip>
              ))}
            </div>
          </div>
        )}
        {chosen && (
          <div className="flex flex-col gap-2">
            <span className="text-label text-muted-foreground">{meta.name}</span>
            <button type="button" aria-haspopup="dialog" onClick={() => setWhich(true)}
              className="flex min-h-control min-w-0 items-center gap-1 self-start rounded-lg border border-border px-3 text-left">
              <span className="text-muted-foreground">Cuál:</span>
              <span className="truncate font-semibold">{name}</span>
              <Icon name="expand_more" className="text-muted-foreground" />
            </button>
            {w.id === "tag" && (
              <div role="radiogroup" aria-label={`Cuándo de ${name}`} className="flex flex-wrap gap-2">
                {(["month", "year"] as const).map((p) => {
                  const taken = edit.options("tag", p, w).every((o) => o.value !== String(w.ref));
                  return (
                    <FilterChip key={p} radio pressed={w.period === p} disabled={taken && w.period !== p}
                      onClick={() => w.period !== p && edit.change(w, { ...w, period: p })}>
                      {PERIOD_NAME[p]}
                    </FilterChip>
                  );
                })}
              </div>
            )}
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" start="arrow_back" className="w-auto" disabled={index === 0}
            onClick={() => edit.move(w, -1)}>Mover antes</Button>
          <Button variant="secondary" size="sm" start="arrow_forward" className="w-auto" disabled={index === count - 1}
            onClick={() => edit.move(w, 1)}>Mover después</Button>
        </div>
        <p className="text-caption text-muted-foreground">Está en el lugar {index + 1} de {count}.</p>
        <Button variant="destructive" size="sm" start="close" className="w-auto self-start" onClick={() => edit.remove(w)}>
          Quitar del Inicio
        </Button>
      </div>
      {which && isChosen(w.id) && (
        <Sheet title={PICK[w.id]} open onClose={() => setWhich(false)}>
          <OptionList value={String(w.ref)} options={edit.options(w.id, w.period, w)}
            onPick={(v) => {
              setWhich(false);
              if (v !== String(w.ref)) edit.change(w, { ...w, ref: Number(v) });
            }} />
        </Sheet>
      )}
    </Sheet>
  );
}

/** Cuántos días pasaron desde esa fecha hasta hoy. */
function daysSince(iso: string) {
  const [y, m, d] = iso.split("-").map(Number);
  const [ty, tm, td] = todayISO().split("-").map(Number);
  return Math.round((Date.UTC(ty!, tm! - 1, td!) - Date.UTC(y!, m! - 1, d!)) / 86_400_000);
}
