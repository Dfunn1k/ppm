// Dar por perdido (boceto Caso43, 17-dic): elegir qué deudas de la persona ya no vas a cobrar. Las
// mismas tarjetas de «¿Qué deudas paga?», con su check (aquí el orden no importa: cada marcada se
// pierde entera, por lo que falta pagar). Al abrir vienen todas marcadas, así perder todo sigue
// siendo un toque. Las que quitas siguen en «me deben».
import { useState } from "react";

import type { OpenItem } from "@/api/hooks";
import { Button } from "@/components/Button";
import { DebtCard } from "@/components/DebtCard";
import { openTotals } from "@/components/DebtList";
import { Sheet } from "@/components/Sheet";
import { ErrorAlert } from "@/components/ui";
import { formatAmount, symbolOf } from "@/lib/money";

export function PerdidoSheet({ open, onClose, items, lang, pending, error, onConfirm }: {
  open: boolean; onClose: () => void; items: OpenItem[]; lang: string; pending: boolean; error?: string;
  onConfirm: (ids: number[]) => void;
}) {
  return (
    <Sheet title="¿Qué deudas das por perdidas?" open={open} onClose={onClose}>
      {/* Se monta al abrir: cada vez arranca con todas marcadas */}
      {open && <Pick items={items} lang={lang} pending={pending} error={error} onConfirm={onConfirm} onClose={onClose} />}
    </Sheet>
  );
}

function Pick({ items, lang, pending, error, onConfirm, onClose }: {
  items: OpenItem[]; lang: string; pending: boolean; error?: string; onConfirm: (ids: number[]) => void; onClose: () => void;
}) {
  const [marked, setMarked] = useState<number[]>(() => items.map((i) => i.line_id));
  const chosen = items.filter((i) => marked.includes(i.line_id));
  const total = openTotals(chosen, lang).join(" + ");
  const allOn = chosen.length === items.length;
  return (
    <div className="flex flex-col gap-3 px-1 pt-2.5 pb-1">
      <div className="sticky top-0 z-raised -mx-1 flex flex-wrap items-center justify-between gap-x-3 gap-y-2 bg-card px-1 pb-2">
        <span aria-live="polite" className="flex flex-col tabular-nums">
          <span className="text-caption text-muted-foreground">
            {chosen.length ? `${chosen.length} de ${items.length} marcadas` : "Ninguna marcada"}
          </span>
          {chosen.length > 0 && <span className="font-display text-amount-xl font-extrabold">{total}</span>}
        </span>
        <Button variant="secondary" size="sm" onClick={() => setMarked(allOn ? [] : items.map((i) => i.line_id))}>
          {allOn ? "Quitar todas" : "Marcar todas"}
        </Button>
      </div>
      <div role="group" aria-label="¿Qué deudas das por perdidas?" className="flex flex-col gap-3">
        {items.map((i) => {
          const on = marked.includes(i.line_id);
          return (
            <button key={i.line_id} type="button" role="checkbox" aria-checked={on}
              aria-label={`${i.ref}, ${formatAmount(i.open, symbolOf(i.currency), lang)}`}
              onClick={() => setMarked(on ? marked.filter((x) => x !== i.line_id) : [...marked, i.line_id])}
              className="rounded-xl text-left">
              <DebtCard item={i} lang={lang} paid="Te pagó" selected={on} />
            </button>
          );
        })}
      </div>
      <p className="text-caption text-muted-foreground tabular-nums">
        {chosen.length
          ? `Los ${total} pasan a Deudas incobrables: cuentan como un gasto de este mes y dejan de aparecer en «me deben».`
          : "Marca las deudas que ya no vas a cobrar."}
      </p>
      <div className="sticky bottom-0 z-raised -mx-1 flex flex-col gap-2 bg-card px-1 pt-2">
        {error && <ErrorAlert>{error}</ErrorAlert>}
        <Button variant="destructive" icon="money_off" pending={pending} disabled={!chosen.length}
          onClick={() => onConfirm(chosen.map((i) => i.line_id))}>
          {chosen.length ? `Dar por perdido ${total}` : "Dar por perdido"}
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>Cancelar</Button>
      </div>
    </div>
  );
}
