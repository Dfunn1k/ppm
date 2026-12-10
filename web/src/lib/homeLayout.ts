// Tu Inicio con widgets (boceto Caso32, 9-dic): los widgets de debajo del saldo, sus tamaños y cómo se
// acomodan en la cuadrícula. La lista se guarda en tu cuenta (1A) con PATCH /me.
import type { components } from "@/api/schema";

export type Widget = components["schemas"]["WidgetIn"];
export type WidgetId = Widget["id"];
export type Size = Widget["size"];

/** Los pasillos de la galería «Agregar al Inicio» (boceto Caso33). */
export const AISLES = {
  day: "El día a día",
  people: "Personas",
  month: "El mes",
  money: "Tu plata",
} as const;
export type Aisle = keyof typeof AISLES;

/** Cada widget: su nombre, su ícono, los tamaños que ofrece (como WIDGETS en api/app/users.py), su
 *  pasillo y una línea que dice qué muestra. */
export const WIDGETS: Record<WidgetId, { name: string; icon: string; sizes: Size[]; aisle: Aisle; blurb: string }> = {
  pending: { name: "Pendientes", icon: "notifications", sizes: ["m", "l"], aisle: "day", blurb: "Lo que te toca hoy y lo vencido" },
  recent: { name: "Últimos movimientos", icon: "receipt_long", sizes: ["m", "l"], aisle: "day", blurb: "Lo último que registraste" },
  cards: { name: "Mis tarjetas", icon: "credit_card", sizes: ["s", "m", "l"], aisle: "day", blurb: "Cuánto y cuándo pagas cada una" },
  unclassified: { name: "Por clasificar", icon: "inbox", sizes: ["s"], aisle: "day", blurb: "Lo que trajiste del banco y falta clasificar" },
  people: { name: "Quién me debe y a quién debo", icon: "group", sizes: ["s", "m", "l"], aisle: "people", blurb: "Lo que te deben y lo que debes, por persona" },
  loans: { name: "Mis préstamos", icon: "real_estate_agent", sizes: ["s", "m", "l"], aisle: "people", blurb: "La próxima cuota y cuántas te faltan" },
  saved: { name: "Para mayo", icon: "trending_up", sizes: ["s", "m"], aisle: "month", blurb: "Cuánto creció tu patrimonio este mes" },
  budget: { name: "Presupuesto", icon: "savings", sizes: ["s", "m"], aisle: "month", blurb: "Lo gastado de tu tope y lo que queda" },
  spending: { name: "En qué se va la plata", icon: "donut_small", sizes: ["m", "l"], aisle: "month", blurb: "Las categorías donde más gastas" },
  compare: { name: "Este mes y el pasado", icon: "compare_arrows", sizes: ["s", "m"], aisle: "month", blurb: "Lo gastado contra el mes pasado al mismo día" },
  flow: { name: "Entró y salió", icon: "swap_vert", sizes: ["s", "m"], aisle: "month", blurb: "Lo que entró, lo que salió y lo que quedó" },
  perday: { name: "Puedes gastar por día", icon: "today", sizes: ["s", "m"], aisle: "month", blurb: "Lo que queda de tu tope para cada día" },
  daily: { name: "Gasto día a día", icon: "bar_chart", sizes: ["m", "l"], aisle: "month", blurb: "Una barra por día, con tu promedio" },
  accounts: { name: "Mis cuentas", icon: "account_balance_wallet", sizes: ["m", "l"], aisle: "money", blurb: "El saldo de tus cuentas de dinero" },
  networth: { name: "Tu patrimonio en el año", icon: "show_chart", sizes: ["m", "l"], aisle: "money", blurb: "Lo que tenías al cierre de cada mes" },
  dollar: { name: "El dólar hoy", icon: "currency_exchange", sizes: ["s", "m"], aisle: "money", blurb: "El tipo de SUNAT y cuánto valen tus dólares" },
  age: { name: "Edad del dinero", icon: "hourglass_top", sizes: ["s"], aisle: "money", blurb: "Hace cuánto llegó la plata que gastas" },
  where: { name: "Dónde tienes tu plata", icon: "pie_chart", sizes: ["m"], aisle: "money", blurb: "Qué parte de tu plata está en cada cuenta" },
};

export const SIZE_NAME: Record<Size, string> = { s: "Chico", m: "Mediano", l: "Grande" };

/** La lista con el widget de `from` llevado a `to`. */
export function moveTo<T>(list: readonly T[], from: number, to: number): T[] {
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(Math.max(0, Math.min(to, next.length)), 0, item!);
  return next;
}

/** Los que no están en el Inicio, en el orden del catálogo (por pasillo): van a «Agregar al Inicio». */
export function missing(list: readonly Widget[]): WidgetId[] {
  const shown = new Set(list.map((w) => w.id));
  return (Object.keys(WIDGETS) as WidgetId[]).filter((id) => !shown.has(id));
}

/** Un chico va en media fila solo si tiene al lado otro chico; si queda solo (porque el de al lado no
 *  tiene nada que mostrar, o lo quitaste), se ve como mediano, para no dejar un hueco. */
export function alone(list: readonly Widget[]): boolean[] {
  const out = list.map(() => false);
  for (let i = 0; i < list.length; i++) {
    if (list[i]!.size !== "s") continue;
    if (list[i + 1]?.size === "s") { i++; continue; }
    out[i] = true;
  }
  return out;
}
