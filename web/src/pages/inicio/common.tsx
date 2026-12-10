// Lo que comparten los widgets del Inicio (Inicio.tsx) y los del catálogo (catalogo.tsx): el marco de
// cada widget, su encabezado y lo que reciben para dibujarse.
import type { ReactNode } from "react";

import type { BudgetMonth, Home, HomeSpending, Loan, NetWorthReport, Overview, PeopleReport } from "@/api/hooks";
import { SectionAction, SectionHeading } from "@/components/SectionHeading";

/** El marco de cada widget: una tarjeta. */
export const CARD = "flex min-w-0 flex-col rounded-xl border border-border bg-card p-4 lg:p-5";

/** El encabezado de cada sección, con su enlace a la derecha (un <h2>; el enlace se toca en 44 px). */
export function Heading({ label, to, link }: { label: string; to: string; link: string }) {
  return <SectionHeading action={<SectionAction to={to} className="underline">{link}</SectionAction>}>{label}</SectionHeading>;
}

export type PendingItem = { key: string; to: string; title: string; amounts: string[]; caption: ReactNode; late: boolean; date: string };

/** Los datos de los widgets del catálogo: cada uno llega solo si un widget que lo usa está puesto. */
export type CatalogData = {
  accounts?: Overview; people?: PeopleReport; loans: Loan[]; spending?: HomeSpending;
  networth?: NetWorthReport; budget?: BudgetMonth;
};

export type Ctx = {
  h: Home; month: string; lang: string; hidden: boolean; noticeDays: number;
  amount: (v: string, cur: string) => string; money: (v: string) => string;
  pending: PendingItem[]; lateCount: number; d: CatalogData;
};
