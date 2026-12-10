// Tu Inicio con widgets (boceto Caso32, 9-dic): los widgets de debajo del saldo, sus tamaños y cómo se
// acomodan en la cuadrícula. La lista se guarda en tu cuenta (1A) con PATCH /me.
import type { components } from "@/api/schema";

export type Widget = components["schemas"]["WidgetIn"];
export type WidgetId = Widget["id"];
export type Size = Widget["size"];

/** Cada widget, su nombre, su ícono y los tamaños que ofrece (como WIDGETS en api/app/users.py). */
export const WIDGETS: Record<WidgetId, { name: string; icon: string; sizes: Size[] }> = {
  pending: { name: "Pendientes", icon: "notifications", sizes: ["m", "l"] },
  saved: { name: "Para mayo", icon: "trending_up", sizes: ["s", "m"] },
  budget: { name: "Presupuesto", icon: "savings", sizes: ["s", "m"] },
  spending: { name: "En qué se va la plata", icon: "donut_small", sizes: ["m", "l"] },
  accounts: { name: "Mis cuentas", icon: "account_balance_wallet", sizes: ["m", "l"] },
  recent: { name: "Últimos movimientos", icon: "receipt_long", sizes: ["m", "l"] },
};

export const SIZE_NAME: Record<Size, string> = { s: "Chico", m: "Mediano", l: "Grande" };

/** La lista con el widget de `from` llevado a `to`. */
export function moveTo<T>(list: readonly T[], from: number, to: number): T[] {
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(Math.max(0, Math.min(to, next.length)), 0, item!);
  return next;
}

/** Los que no están en el Inicio, en el orden del catálogo: van a «Agregar al Inicio». */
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
