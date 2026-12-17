// R1 · Reembolso: te devolvieron plata de un gasto. Entra a tu cuenta y resta de la categoría de
// ese gasto, como una nota de crédito: tu gasto queda neto y tus ingresos no se inflan. Entra a
// cualquier cuenta donde registras gastos: efectivo, banco, otra cuenta de dinero o una tarjeta (la
// devolución baja lo que debes, en la moneda que elijas). Decisión «Reembolso a la tarjeta», 30-nov.
import { useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";

import { type AccountRow, type Category, type MoveDetail, useAccounts, useMe, useSaveMove } from "@/api/hooks";
import { CategoryChip, CategorySheet } from "@/components/CategorySheet";
import { MasHeader } from "@/components/MasTipos";
import { afterRegister, pickAccount } from "@/lib/startAccount";
import { RateField, useRateInput } from "@/components/RateField";
import { CurrencyChoice, SheetSelect } from "@/components/Sheet";
import { accountOption } from "@/components/AccountSub";
import { IconButton } from "@/components/Button";
import { ErrorAlert, Icon, Optional, PrimaryButton, Spinner } from "@/components/ui";
import { DateSheet, dateLabel } from "@/components/DateSheet";
import { todayISO } from "@/lib/dates";
import { amountInput } from "@/lib/amountInput";
import { currencyOption, decimalsOf, formatAmount, formatNumber, parseAmount, rateText, symbolOf } from "@/lib/money";
import { useBack } from "@/lib/transitions";
import { useStartFocus } from "@/lib/desktop";
import { useLeaveTo } from "@/lib/history";

export function Reembolso({ editing }: { editing?: MoveDetail }) {
  const navigate = useNavigate();
  const leaveTo = useLeaveTo();
  const location = useLocation();
  const back = useBack();
  const [search] = useSearchParams();
  const me = useMe().data;
  const overview = useAccounts().data;
  const save = useSaveMove(editing?.summary.id);
  const lang = me?.lang ?? "es-PE";
  const [accountId, setAccountId] = useState(editing?.account_id ? String(editing.account_id) : "");
  const [amount, setAmount] = useState(editing ? formatNumber(editing.summary.amount, lang) : "");
  const focusAmount = useStartFocus<HTMLInputElement>(!editing);
  const [category, setCategory] = useState<Category | null>(editing?.splits[0]?.category ?? null);
  const [picking, setPicking] = useState(false);
  const [date, setDate] = useState(editing?.summary.date ?? todayISO());
  const [dateOpen, setDateOpen] = useState(false);
  const [note, setNote] = useState(editing && editing.summary.ref !== category?.name ? editing.summary.ref : "");
  const [problem, setProblem] = useState<string | null>(null);
  const [cardCurrency, setCardCurrency] = useState<string | null>(editing?.summary.currency ?? null);

  const base = me?.currency ?? "PEN";
  // Las mismas cuentas que Registrar para un gasto: lo que te devuelven entra a donde salió
  const accounts: AccountRow[] = overview
    ? [...overview.have, ...overview.owe].filter((a) => ["cash", "bank", "card", "other"].includes(a.kind)) : [];
  const account = editing ? accounts.find((a) => String(a.id) === accountId)
    : pickAccount(accounts, accountId, search.get("cuenta"), me?.home_account_id);
  const card = account?.kind === "card";
  const currency = card ? (cardCurrency ?? base) : account?.currency ?? base;
  const side = card || account?.kind === "other" ? "sell" : "buy";   // compra para lo que tienes, venta para lo que debes
  const rate = useRateInput(currency, base, date, side, editing?.rate ? rateText(editing.rate) : null);
  if (!me?.currency || !overview) return <Spinner />;
  const foreign = currency !== base;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setProblem(null);
    const value = parseAmount(amount || "", lang);
    if (!account) return setProblem("Elige adónde entró");
    if (!value || Number(value) <= 0) return setProblem("Escribe un monto mayor que cero");
    if (!category) return setProblem("Elige de qué gasto es el reembolso");
    if (foreign && !(Number(rate.value) > 0)) return setProblem("Escribe el tipo de cambio, como 3.443");
    save.mutate({
      kind: "refund", account_id: account.id, amount: value, date, ref: note.trim() || null, pending: false, later: false,
      currency: card ? currency : null, rate: foreign ? rate.value.trim() : null, splits: [{ category_id: category.id, amount: value }], lines: [],
    }, { onSuccess: (d) => (editing ? leaveTo(`/movimientos/${d.summary.id}`) : navigate(afterRegister(location.state), { replace: true })) });
  };

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 pb-6">
      <div className="-mx-2.5 flex items-center justify-between">
        <IconButton icon="close" label="Cerrar sin guardar" onClick={back} />
        <h1 className="pr-2.5 text-label text-muted-foreground">{editing ? "Editar movimiento" : "Nuevo movimiento"}</h1>
      </div>
      <form noValidate onSubmit={submit} className="flex flex-1 flex-col">
        <MasHeader kind="refund" locked={!!editing} account={account?.id} />
        <label className="mt-3 flex flex-col gap-0.5 text-caption font-semibold">
          ¿Cuánto te devolvieron?
          <span className="flex items-baseline gap-2 line-field border-b-2 border-input-line">
            <span aria-hidden="true" className="text-amount-input-symbol font-semibold text-muted-foreground">{symbolOf(currency)}</span>
            <input ref={focusAmount} placeholder="0.00" {...amountInput(amount, setAmount, { lang, decimals: decimalsOf(currency) })}
              className="h-16 min-w-0 flex-1 border-0 bg-transparent p-0 text-amount-input" />
          </span>
        </label>
        <div className="mt-2 flex flex-col">
          <SheetSelect label="Entra a" sheetTitle="¿A qué cuenta entró?" value={account ? String(account.id) : ""} onChange={setAccountId}
            options={accounts.map((a) => ({
              value: String(a.id), label: a.name,
              ...(a.kind === "card" ? { hint: a.subtitle ?? "Tarjeta de crédito" } : accountOption(a)),
              right: a.kind === "card" ? undefined : formatAmount(a.balances[0]?.amount ?? "0.00", symbolOf(a.currency ?? base), lang),
            }))} />
          {card && me.currencies.length > 1 && (
            <div className="mt-3">
              <CurrencyChoice label="Moneda" size="sm" value={currency} onChange={setCardCurrency}
                options={me.currencies.map(currencyOption)} />
            </div>
          )}
          {foreign && <div className="mt-3 border-b border-border pb-3"><RateField input={rate} currency={currency} /></div>}
          <button type="button" aria-haspopup="dialog" onClick={() => setPicking(true)} className="flex min-h-row items-center gap-3 border-b border-border text-left">
            {category ? <CategoryChip category={category} /> : (
              <span className="grid size-avatar flex-none place-items-center rounded-full border-2 border-dashed border-input-line"><Icon name="category" /></span>
            )}
            <span className="flex flex-1 flex-col">
              <span className="text-caption text-muted-foreground">De qué gasto</span>
              <span className="font-semibold">{category?.name ?? "Elige una categoría"}</span>
            </span>
            <Icon name="expand_more" size="md" className="text-muted-foreground" />
          </button>
          <div className="flex min-h-row-sm items-center gap-3 line-field border-b border-border">
            <button type="button" aria-expanded={dateOpen} onClick={() => setDateOpen(!dateOpen)}
              className="hit-area flex h-9 flex-none items-center gap-1 rounded-full border border-border px-3 text-caption font-semibold hover:bg-muted">
              <Icon name="event" />{dateLabel(date)}
            </button>
            <span className="flex min-w-0 flex-1 items-center gap-2"><input aria-label="Nota" placeholder="Nota" value={note} maxLength={120} onChange={(e) => setNote(e.target.value)}
              className="h-control min-w-0 flex-1 border-0 bg-transparent p-0" /><Optional /></span>
          </div>
          <DateSheet open={dateOpen} onClose={() => setDateOpen(false)} title="¿Cuándo fue?" value={date} onChange={setDate} max={todayISO()} booked />
        </div>
        {category && (
          <div className="mt-3 flex flex-col gap-1 rounded-lg border border-border bg-card px-4 py-3">
            <span className="font-semibold">Resta de {category.name}</span>
            <span className="text-caption text-muted-foreground">
              Tu gasto en esa categoría baja{amount ? ` ${formatAmount(parseAmount(amount, lang) ?? "0", symbolOf(currency), lang)}` : ""}
              {card ? " y lo que debes en la tarjeta, también" : ""}. No cuenta como ingreso.
            </span>
          </div>
        )}
        <div className="min-h-4 flex-1" />
        <div className="flex flex-col gap-3">
          {(problem || save.error) && <ErrorAlert>{problem ?? save.error?.message}</ErrorAlert>}
          <PrimaryButton pending={save.isPending}>{editing ? "Guardar cambios" : "Registrar reembolso"}</PrimaryButton>
        </div>
      </form>
      <CategorySheet kind="expense" open={picking} onClose={() => setPicking(false)} selected={category?.id}
        onPick={(c) => { setCategory(c); setPicking(false); }} />
    </main>
  );
}
