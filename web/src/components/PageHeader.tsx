// La cabecera de una pantalla a la que entras (design-system/components/PageHeader): la flecha para
// volver, la etiqueta opcional, el título en title-hero y las acciones a la derecha. En un panel de
// escritorio la flecha no se ve, porque la lista está al lado (styles.css, .pane). La flecha vuelve a
// donde estabas (BackLink).
import type { MouseEvent, ReactNode } from "react";
import { Link } from "react-router";

import { Icon } from "@/components/Icon";
import { usePane } from "@/components/Split";
import { type Previous, usePrevious } from "@/lib/history";
import { useBack } from "@/lib/transitions";
import { cn } from "@/lib/utils";

/** Las listas que en escritorio están a la izquierda (components/Split.tsx, App.tsx). */
const LIST_ROOTS = ["/movimientos", "/cuentas", "/presupuesto", "/personas", "/mas", "/mas/reportes", "/mas/recurrentes"];

/** En un panel de escritorio la flecha sobra si lleva a la lista que está al lado (o si la pantalla es
 *  la lista: ahí está el riel). Una pantalla de más adentro (el estado de cuenta de una tarjeta,
 *  Exportar en Mi cuenta) sí la muestra: su pantalla de antes no está en la lista. Antes lo hacía una
 *  regla de styles.css que escondía todo botón «Volver…», también el paso atrás del importador. */
export function useBackHidden(to: string | undefined, arrival = false): boolean {
  const pane = usePane();
  if (!pane || arrival) return false;
  if (pane === "list") return true;
  return !to || LIST_ROOTS.includes(to.split(/[?#]/)[0]!);
}

/** La flecha para volver. Si llegaste desde otra pantalla de PPM, vuelve a ella tal como la dejaste
 *  (con atrás del historial); si abriste el enlace directo, va a `to`, su lugar fijo (decisión «Volver
 *  a donde estabas», 9-dic). */
export function BackLink({ to, label, className, arrival }: {
  to: string; label: string; className?: string;
  /** En una pestaña (Movimientos), de dónde llegaste: useArrival. */
  arrival?: Previous & { go: () => void };
}) {
  const previous = usePrevious();
  const prev = arrival ?? previous;
  const back = useBack();
  const hidden = useBackHidden(to, !!arrival);
  const onClick = prev ? (e: MouseEvent) => { e.preventDefault(); if (arrival) arrival.go(); else back(); } : undefined;
  return (
    <Link to={prev ? prev.path + prev.search : to} onClick={onClick} data-back={prev ? "true" : undefined} data-arrival={arrival ? "true" : undefined} aria-label={prev?.title ? `Volver a ${prev.title}` : prev ? "Volver" : label} className={cn("grid size-control flex-none place-items-center rounded-full hover:bg-muted active:bg-muted", hidden && "invisible", className)}>
      <Icon name="arrow_back" size="md" />
    </Link>
  );
}

export function PageHeader({ back, eyebrow, title, actions, children, className }: {
  /** A dónde vuelves y cómo se llama la flecha: «Volver a cuentas». */
  back?: { to: string; label: string };
  eyebrow?: ReactNode;
  title: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("flex flex-col", className)}>
      {(back || actions) && (
        <div className="-mx-2.5 flex min-h-control items-center justify-between">
          {back ? <BackLink {...back} /> : <span />}
          {actions && <div className="flex items-center gap-1">{actions}</div>}
        </div>
      )}
      {eyebrow && <p className="mt-2 text-label text-muted-foreground">{eyebrow}</p>}
      <h1 className={cn("text-title-hero break-words", eyebrow ? "mt-1.5" : "mt-2")}>{title}</h1>
      {children}
    </header>
  );
}
