// Lo que comparten los widgets del Inicio (Inicio.tsx) y los del catálogo (catalogo.tsx): el marco de
// cada widget, su encabezado y lo que reciben para dibujarse.
import type { ReactNode } from "react";

import type {
  BudgetMonth, CardDetail, Categories, CategoryReport, Frequent, Home, HomeShared, HomeSpending, HomeUpcoming, Loan, NetWorthReport, Overview,
  PeopleReport, Tag, TagReport, Unclassified,
} from "@/api/hooks";
import { SectionAction, SectionHeading } from "@/components/SectionHeading";
import { cn } from "@/lib/utils";

/** El marco de cada widget: una tarjeta. */
export const CARD = "flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl *:shrink-0 border border-border bg-card p-4 lg:p-5";
/** Un widget chico (o uno que se toca entero) y su rótulo. */
export const SMALL = cn(CARD, "flex-1 gap-2");
export const LABEL = "text-label text-muted-foreground";

/** El encabezado de cada sección, con su enlace a la derecha (un <h2>; el enlace se toca en 44 px). */
export function Heading({ label, to, link }: { label: string; to: string; link: string }) {
  return <SectionHeading action={<SectionAction to={to} className="underline">{link}</SectionAction>}>{label}</SectionHeading>;
}

export type PendingItem = {
  key: string; to: string; title: string; amounts: string[]; caption: ReactNode; late: boolean; date: string;
  icon: string; section: "late" | "today" | "soon";
  /** Puede esperar («Cuando puedas»): lo que hay que clasificar y lo de los próximos días. */
  later: boolean;
};

/** Los datos de los widgets del catálogo: cada uno llega solo si un widget que lo usa está puesto. */
export type CatalogData = {
  accounts?: Overview; people?: PeopleReport; loans: Loan[]; cards: CardDetail[]; spending?: HomeSpending;
  networth?: NetWorthReport; budget?: BudgetMonth;
  // Los que eliges (tanda 2): las listas de dónde se elige y lo gastado en el mes (y en el año)
  categories?: Categories; expenses?: CategoryReport; tags?: Tag[]; tagMonth?: TagReport; tagYear?: TagReport;
  // Los que piden una consulta nueva (tanda 3)
  upcoming?: HomeUpcoming; unclassified?: Unclassified[]; calendarWeeks?: HomeUpcoming; calendarMonth?: HomeUpcoming; frequent?: Frequent[]; shared?: HomeShared;
};

export type Ctx = {
  h: Home; month: string; lang: string; hidden: boolean; noticeDays: number;
  amount: (v: string, cur: string) => string; money: (v: string) => string;
  /** El número grande de un chico: desde mil, sin céntimos (formatWhole). */
  big: (v: string, cur?: string) => string;
  pending: PendingItem[]; lateCount: number; d: CatalogData;
};

/** Cuánto del mes pasó, de 0 a 1, contando hoy (boceto Caso40): para la rayita de tu ritmo. Solo el mes
 *  de hoy; otro mes no tiene ritmo. */
export function monthPace(month: string, today: string): number | null {
  if (month !== today.slice(0, 7)) return null;
  const [y, m, d] = today.split("-").map(Number) as [number, number, number];
  return d / new Date(y, m, 0).getDate();
}
