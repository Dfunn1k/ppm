// Las deudas abiertas de un lado con una persona, como tarjetas (DebtCard): las de la ficha de la persona
// y las del papel que se le comparte (boceto Caso36). Las partes de una compra en cuotas van juntas,
// bajo su compra. En la ficha cada tarjeta abre su movimiento y las fechas se cambian; en el papel
// (`readOnly`) no se toca nada y las palabras son para quien lo lee («por pagar», «Pagó»).
import { useState } from "react";
import { Link } from "react-router";

import type { OpenItem } from "@/api/hooks";
import { add, formatAmount, symbolOf } from "@/lib/money";
import { capitalize, listText } from "@/lib/utils";

import { DebtCard, DueChip } from "./DebtCard";
import { MaturitySheet, maturityText } from "./MaturitySheet";
import { SectionHeading } from "./SectionHeading";
import { Amounts, Status } from "./ui";

/** Lo abierto de varias deudas, sumado por moneda y escrito: «S/ 120.00 + US$ 10.00». */
export function openTotals(items: OpenItem[], lang: string): string[] {
  const t = items.reduce<Record<string, string>>((t, i) => ({ ...t, [i.currency]: add(t[i.currency] ?? "0", i.open) }), {});
  return Object.entries(t).map(([c, v]) => formatAmount(v, symbolOf(c), lang));
}

/** Las deudas en grupos: una compra en cuotas, una sola vez, donde aparece su primera parte. */
export function groupDebts(items: OpenItem[]): OpenItem[][] {
  const groups: OpenItem[][] = [];
  for (const i of items) {
    const g = i.parts ? groups.find((x) => x[0]!.move_id === i.move_id && x[0]!.parts) : undefined;
    if (g) g.push(i);
    else groups.push([i]);
  }
  return groups;
}

/** «Vence el 20 dic» → «vence el 20 dic», cuando va después de su estado. */
const lower = (t: string) => t.charAt(0).toLowerCase() + t.slice(1);

/** Cómo se dice el estado de una cuota: desde tu lado (cobrar) o desde el de quien lee el papel (pagar). */
const WORDS = {
  mine: { due: "Por cobrar", one: "cobrada", many: "cobradas", counted: "por cobrar" },
  theirs: { due: "Por pagar", one: "pagada", many: "pagadas", counted: "por pagar" },
};

/** «3 cuotas: 1 por cobrar, 1 por facturar y 1 cobrada»: las que faltan, por estado, y las ya cobradas. */
export function cuotaCounts(g: OpenItem[], voice: keyof typeof WORDS = "mine"): string {
  const w = WORDS[voice];
  const parts = g[0]!.parts!;
  const billed = g.filter((i) => i.billed !== false).length;
  const paid = parts - g.length;
  return `${parts} cuotas: ${listText([billed && `${billed} ${w.counted}`, g.length - billed && `${g.length - billed} por facturar`,
    paid && `${paid} ${paid === 1 ? w.one : w.many}`])}`;
}

export function DebtList({ label, header, items, paid, lang, ask, readOnly }: {
  label: string; header: boolean; items: OpenItem[]; paid: string; lang: string; ask?: string; readOnly?: boolean;
}) {
  const [editing, setEditing] = useState<OpenItem | null>(null);
  if (items.length === 0) return null;
  const voice = readOnly ? "theirs" : "mine";
  const edit = readOnly ? undefined : setEditing;
  return (
    <section aria-label={label} className="flex flex-col">
      {header && (
        <SectionHeading action={<Amounts values={openTotals(items, lang)} className="text-label text-muted-foreground tabular-nums" />}>{label}</SectionHeading>
      )}
      <ul className="mt-2 flex flex-col gap-3">
        {groupDebts(items).map((g) => {
          const i = g[0]!;
          // En la ficha toda la tarjeta abre el movimiento; las fechas son botones encima, para cambiarlas
          const title = readOnly ? i.ref
            : <Link to={`/movimientos/${i.move_id}`} className="after:absolute after:inset-0 after:rounded-xl">{i.ref}</Link>;
          return <li key={i.parts ? `m${i.move_id}` : i.line_id}>{i.parts ? (
            <DebtCard item={i} lang={lang} paid={capitalize(paid)} title={title} due={false}
              amount={openTotals(g, lang)[0]}
              detail={<span className="text-muted-foreground">{cuotaCounts(g, voice)}</span>}>
              <span className="relative z-raised mt-1 flex flex-col">
                {g.map((x) => <Part key={x.line_id} item={x} lang={lang} voice={voice} onEdit={edit} />)}
              </span>
            </DebtCard>
          ) : (
            <DebtCard item={i} lang={lang} paid={capitalize(paid)} title={title} due={false}>
              {/* Sin vencimiento no se muestra nada: se pone desde el detalle del movimiento */}
              <DueChip item={i} onClick={edit && (() => edit(i))} />
            </DebtCard>
          )}</li>;
        })}
      </ul>
      {editing && ask && <MaturitySheet key={editing.line_id} open onClose={() => setEditing(null)} item={editing} title={ask} />}
    </section>
  );
}

/** Una cuota de una compra en cuotas: su número, su estado con el vencimiento y lo que falta. En la ficha
 *  es un botón para cambiar la fecha. */
function Part({ item: x, lang, voice, onEdit }: {
  item: OpenItem; lang: string; voice: keyof typeof WORDS; onEdit?: (i: OpenItem) => void;
}) {
  const m = maturityText(x);
  const body = (
    <>
      <span className="grid size-6 flex-none place-items-center rounded-full bg-muted text-caption-sm font-semibold">{x.part}</span>
      <span className={`flex flex-1 flex-col text-caption ${m?.late ? "font-semibold text-attention" : "text-muted-foreground"}`}>
        <span className="flex flex-wrap items-center gap-x-2.5">
          {x.billed === false ? <Status icon="receipt_long">Por facturar</Status> : !m?.late && <Status icon="schedule">{WORDS[voice].due}</Status>}
          {m && <span>{x.billed === false || !m.late ? lower(m.text) : m.text}</span>}
        </span>
        {x.interest && <span className="tabular-nums">Incluye {formatAmount(x.interest, symbolOf(x.currency), lang)} de interés</span>}
      </span>
      <span className="text-body-sm tabular-nums">{formatAmount(x.open, symbolOf(x.currency), lang)}</span>
    </>
  );
  const cls = "flex min-h-control items-center gap-2.5 text-left";
  return onEdit
    ? <button type="button" onClick={() => onEdit(x)} aria-label={`Parte ${x.part} de ${x.parts}: ${m?.text ?? "sin fecha"}. Cambiar la fecha`} className={cls}>{body}</button>
    : <span className={cls}>{body}</span>;
}
