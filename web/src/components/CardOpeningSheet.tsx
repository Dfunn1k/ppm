// «Corregir lo que debías al empezar» de una tarjeta: lo que tocaba pagar cuando empezaste a usar PPM,
// en cada moneda de la tarjeta, sin las cuotas de antes de PPM. Se abre desde el menú ⋮ de la tarjeta y
// desde «Editar» del movimiento «Saldo inicial» (decisión «Saldo inicial de una tarjeta», 29-nov, opción C),
// y desde «De dónde sale» del estado de cuenta, con el monto del banco ya escrito (`suggest`, decisión
// «Conciliación del total facturado», boceto Caso28).
import { useState } from "react";

import { useCard, useMe, useSetCardOpening } from "@/api/hooks";
import { RateField, useRateInput } from "@/components/RateField";
import { Sheet } from "@/components/Sheet";
import { ErrorAlert, PrimaryButton } from "@/components/ui";
import { shortDate, todayISO } from "@/lib/dates";
import { formatAmount, formatNumber, parseAmount, rateText, symbolOf } from "@/lib/money";
import { AmountField } from "@/pages/cuentas/CuentaForm";

/** `onSaved`: al guardar, con la tarjeta ya corregida (el saldo inicial es un movimiento nuevo).
 *  `suggest`: el monto que ya va escrito en una moneda (el que dice el banco). */
export function CardOpeningSheet({ cardId, open, onClose, onSaved, suggest }: {
  cardId: number; open: boolean; onClose: () => void; onSaved?: (card: Card) => void;
  suggest?: { currency: string; amount: string };
}) {
  const card = useCard(cardId).data;
  const me = useMe().data;
  if (!card || !me?.currency) return null;
  // Se arma de nuevo cada vez que se abre: así trae lo que hay ahora
  return open ? <Form card={card} base={me.currency} lang={me.lang ?? "es-PE"} onClose={onClose} onSaved={onSaved} suggest={suggest} /> : null;
}

type Card = NonNullable<ReturnType<typeof useCard>["data"]>;

function Form({ card, base, lang, onClose, onSaved, suggest }: {
  card: Card; base: string; lang: string; onClose: () => void; onSaved?: (card: Card) => void;
  suggest?: { currency: string; amount: string };
}) {
  const set = useSetCardOpening(card.account.id);
  const currencies = card.status.map((s) => s.currency);
  const other = currencies.find((c) => c !== base) ?? null;
  const was = (cur: string) => card.openings.find((o) => o.currency === cur);
  const start = (cur: string) => suggest?.currency === cur ? formatNumber(suggest.amount, lang)
    : was(cur) ? formatNumber(was(cur)!.amount, lang) : "";
  const [pen, setPen] = useState(start(base));
  const [usd, setUsd] = useState(other ? start(other) : "");
  const on = card.openings[0]?.date ?? todayISO();
  const rate = useRateInput(other ?? base, base, on, "sell", other && was(other)?.rate ? rateText(was(other)!.rate!) : null);
  const [problem, setProblem] = useState<string | null>(null);
  const usdValue = other ? parseAmount(usd || "0", lang) : "0.00";

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const penValue = parseAmount(pen || "0", lang);
    if (penValue === null || usdValue === null) return setProblem("Escribe un monto como 1,234.50");
    if (other && Number(usdValue) > 0 && !(Number(rate.value) > 0)) return setProblem("Escribe el tipo de cambio, como 3.762");
    setProblem(null);
    // Solo lo que cambió: cada moneda es su propio saldo inicial
    const changes = [
      Number(penValue) !== Number(was(base)?.amount ?? 0) ? { currency: base, amount: penValue, rate: null } : null,
      other && (Number(usdValue) !== Number(was(other)?.amount ?? 0) || (Number(usdValue) > 0 && was(other)?.rate != null
        && Number(rate.value) !== Number(was(other)!.rate)))
        ? { currency: other, amount: usdValue, rate: Number(usdValue) > 0 ? rate.value.trim() : null } : null,
    ].filter((x) => x !== null);
    try {
      let last: Card | null = null;
      for (const c of changes) last = await set.mutateAsync(c);
      if (last && onSaved) onSaved(last);
      else onClose();
    } catch { /* el error se muestra abajo */ }
  };

  const summary = card.openings.length
    ? `Hoy dice ${card.openings.map((o) => formatAmount(o.amount, symbolOf(o.currency), lang)).join(" y ")}, en el corte del ${shortDate(on)}. Lo reemplazamos por lo que escribas; sigue en esa fecha.`
    : "Esta tarjeta no tiene saldo inicial. Escribe lo que tocaba pagar cuando empezaste a usar PPM.";
  return (
    <Sheet title="Corregir lo que debías al empezar" open onClose={onClose}>
      <form noValidate onSubmit={save} className="flex flex-col gap-4 px-3">
        <p className="text-caption text-muted-foreground">{summary}</p>
        <AmountField label={`Lo que tocaba pagar en ${symbolOf(base)}`} symbol={symbolOf(base)} value={pen} onChange={(e) => setPen(e.target.value)} />
        {other && (
          <AmountField label={`Y en ${symbolOf(other)}`} symbol={symbolOf(other)} value={usd} onChange={(e) => setUsd(e.target.value)} />
        )}
        {other && Number(usdValue) > 0 && <RateField input={rate} currency={other} side="sell" />}
        <p className="text-caption text-muted-foreground">Las cuotas de antes de PPM no cambian: van en «Cuotas de antes de PPM».</p>
        {(problem || set.error) && <ErrorAlert>{problem ?? set.error?.message}</ErrorAlert>}
        <PrimaryButton pending={set.isPending}>Guardar</PrimaryButton>
      </form>
    </Sheet>
  );
}
