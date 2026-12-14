// Las piezas de una fila de movimiento, iguales en Movimientos, en el Inicio y en una persona:
// su ícono, su monto con signo y la línea chica de abajo, que también usan una cuenta y una tarjeta.
import type { MoveSummary, TagRef } from "@/api/hooks";
import { flow, isPersonKind, tone } from "@/lib/kinds";
import { cn } from "@/lib/utils";
import { divide, formatAmount, formatNumber, symbolOf } from "@/lib/money";

import { Avatar as Circle, catBg } from "./Avatar";
import { CategoryChip } from "./CategorySheet";
import { Pill } from "./Pill";
import { TagChips } from "./Tags";
import { Icon } from "./ui";

/** Las iniciales de una persona en su círculo (`Avatar` de persona, 40 px). `size` con un número queda solo
 *  para las pantallas que todavía no pasaron a los moldes (Fase 4). */
export function Avatar({ name, size }: { name: string | null | undefined; size?: number }) {
  const initial = (name ?? "?").trim()[0]?.toUpperCase() ?? "?";
  if (size === undefined) return <Circle kind="person" initials={initial} />;
  return (
    <span aria-hidden="true" className={cn("grid flex-none place-items-center rounded-full bg-secondary font-semibold text-secondary-foreground",
      size <= 28 ? "size-7 text-caption" : size <= 32 ? "size-8 text-caption" : "size-10 text-body")}>
      {initial}
    </span>
  );
}

export function MoveIcon({ move: x }: { move: MoveSummary }) {
  if (x.kind === "transfer") {
    return <Circle kind="account" icon="sync_alt" />;
  }
  if (x.kind === "unclassified") {
    return <Circle kind="attention" icon="inbox" />;
  }
  if (isPersonKind(x.kind) || x.kind === "offset") return <Avatar name={x.partner} />;
  if (x.kind === "other") {
    return <Circle kind="account" icon="edit_note" />;
  }
  const single = x.categories.length === 1 ? x.categories[0]! : null;
  return <CategoryChip category={single ?? { icon: "call_split", color: x.categories[0]?.color ?? 0 }} />;
}

/** Un dato de la línea chica: su ícono (o el punto de color de una etiqueta) y su texto. */
export type Bit = { icon?: string; text?: string; label?: string; attention?: boolean; shrink?: boolean };

const pending: Bit = { icon: "schedule", text: "Por confirmar", attention: true };
const clip: Bit = { icon: "attach_file", label: "Tiene adjunto" };

/** La línea chica de una fila de movimiento, igual en todas las listas. Cada dato empieza con su ícono,
 * así no hace falta separador. Las etiquetas van debajo como chips (fila angosta: el celular y las
 * listas) o en la misma línea con su punto de color (fila ancha: las tablas de la computadora). */
export function MoveLine({ bits, tags, wide }: { bits: Bit[]; tags: TagRef[]; wide?: boolean }) {
  if (!bits.length && !tags.length) return null;
  return (
    <>
      {(bits.length > 0 || (wide && tags.length > 0)) && (
        <span className="flex min-w-0 items-center gap-2 overflow-hidden whitespace-nowrap text-caption text-muted-foreground">
          {bits.map((b, i) => (
            <span key={i} aria-label={b.label} title={b.label}
              className={`inline-flex min-w-0 items-center gap-1 ${b.shrink ? "shrink" : "flex-none"} ${b.attention ? "font-semibold text-attention" : ""}`}>
              {b.icon && <Icon name={b.icon} size="sm" />}
              {b.text && <span className="truncate">{b.text}</span>}
            </span>
          ))}
          {wide && tags.map((t) => (
            <span key={t.id} className="inline-flex flex-none items-center gap-1">
              <span aria-hidden="true" className={cn("size-2 rounded-full", catBg(t.color))} />{t.name}
            </span>
          ))}
        </span>
      )}
      {!wide && tags.length > 0 && <span className="mt-1"><TagChips tags={tags} small /></span>}
    </>
  );
}

/** El tipo de cambio de una compra o venta de moneda: cuántos de la base por uno de la otra. */
function rate(x: MoveSummary, base: string, lang: string): string | null {
  if (!x.to_amount || !x.to_currency || x.to_currency === x.currency) return null;
  const a = x.amount.replace("-", ""), b = x.to_amount.replace("-", "");
  if (!Number(a) || !Number(b)) return null;
  return `${formatAmount(x.to_amount, symbolOf(x.to_currency), lang)} a ${x.currency === base ? divide(a, b, 3) : divide(b, a, 3)}`;
}

/** La línea chica de un movimiento en Movimientos e Inicio: por confirmar, la app que lo anotó (Claude),
 * la fecha (si no hay rótulo de día), la cuenta con su ícono, con quién, el cambio y el clip. La
 * categoría no: ya es el ícono. */
export function moveBits(x: MoveSummary, base: string, lang: string, date?: string): Bit[] {
  const bits: Bit[] = [];
  if (!x.posted) bits.push(pending);
  if (x.app) bits.push(appBit(x.app));
  if (date) bits.push({ text: date });
  const account: Bit = { icon: x.account_icon ?? "payments", text: x.account, shrink: true };
  const person: Bit = { icon: "person", text: x.partner ?? "", shrink: true };
  if (x.kind === "unclassified") bits.push({ text: "Por clasificar", shrink: true }, account);
  else if (x.kind === "offset" || x.kind === "write_off") bits.push(x.partner ? person : account);
  else if (isPersonKind(x.kind)) bits.push(person, account);
  else if ((x.kind === "expense" || x.kind === "income") && !x.account_icon) bits.push({ icon: "person", text: x.account, shrink: true });   // «Pagó Juan», «Cobró Juan»
  else bits.push(account);
  const fx = x.kind === "transfer" ? rate(x, base, lang) : null;
  if (fx) bits.push({ icon: "currency_exchange", text: fx });
  if (x.attachments > 0) bits.push(clip);
  return bits;
}

/** Lo anotó una app conectada (boceto Caso35, 1A): su nombre con el ícono de Apps conectadas. */
export const appBit = (name: string): Bit => ({ icon: "hub", text: name });

export const pendingBit = pending;
export const clipBit = clip;

/** `plain`: sin la flecha y en tinta, salvo lo que entra en verde (los widgets del Inicio, boceto Caso39). */
export function MoveAmount({ move: x, base, lang, plain = false }: { move: MoveSummary; base: string; lang: string; plain?: boolean }) {
  const f = flow(x.kind, x.incoming);
  const value = x.currency === base && f !== "none" ? formatNumber(x.amount, lang) : formatAmount(x.amount, symbolOf(x.currency), lang);
  // En la fila se ve «− 412.30» (la moneda de siempre no se repite); el lector dice «Salió S/ 412.30»
  const full = formatAmount(x.amount.replace("-", ""), symbolOf(x.currency), lang);
  return (
    <span className={cn("flex items-center gap-0.5 text-amount whitespace-nowrap", plain ? f === "in" && "text-income" : tone(x.kind))}>
      <span aria-hidden="true" className="flex items-center gap-0.5">
        {f !== "none" && !plain && <Icon name={f === "in" ? "south_west" : "north_east"} size="sm" />}
        {f === "in" ? "+ " : f === "out" ? "− " : ""}{value}
      </span>
      <span className="sr-only">{f === "in" ? `Entró ${full}` : f === "out" ? `Salió ${full}` : full}</span>
    </span>
  );
}

/** El nombre de un movimiento en su fila. Una cuota o una parte repartida se llama como la compra y
 *  lleva al lado cuál es, en pastilla: «Laptop [3 de 12]» (caso 10, opción E). */
export function MoveName({ move: x }: { move: Pick<MoveSummary, "ref" | "part" | "parts"> }) {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span className="truncate font-semibold">{x.ref}</span>
      {x.part != null && x.parts != null && <Pill>{x.part} de {x.parts}</Pill>}
    </span>
  );
}
