// Tu Inicio con widgets (boceto Caso32, 9-dic): los widgets de debajo del saldo, sus tamaños y cómo se
// acomodan en la cuadrícula. La lista se guarda en tu cuenta (1A) con PATCH /me. Desde el Inicio nuevo
// (boceto Caso38, 14-dic) la cuadrícula es de celdas cuadradas (tile-grid en styles.css) y hay 4 tamaños.
import type { components } from "@/api/schema";

export type Widget = components["schemas"]["WidgetIn"];
export type WidgetId = Widget["id"];
export type Size = Widget["size"];
/** Cómo se dibuja por dentro: el panorámico usa por ahora lo mismo que el grande, más ancho. */
export type BodySize = Exclude<Size, "xl">;
export const bodySize = (size: Size): BodySize => (size === "xl" ? "l" : size);

/** Cuánto ocupa cada tamaño en la cuadrícula (styles.css): chico 1 celda, ancho 2, grande 2×2 y
 *  panorámico 4×2. */
export const TILE: Record<Size, string> = { s: "tile-s", m: "tile-m", l: "tile-l", xl: "tile-xl" };

/** Los pasillos de la galería «Agregar al Inicio» (boceto Caso33). */
export const AISLES = {
  day: "El día a día",
  people: "Personas",
  month: "El mes",
  money: "Tu plata",
  chosen: "Los que eliges",
} as const;
export type Aisle = keyof typeof AISLES;

/** Cada widget: su nombre, su ícono, los tamaños que ofrece (como WIDGETS en api/app/users.py), su
 *  pasillo y una línea que dice qué muestra. */
export const WIDGETS: Record<WidgetId, { name: string; icon: string; sizes: Size[]; aisle: Aisle; blurb: string }> = {
  pending: { name: "Pendientes", icon: "notifications", sizes: ["s", "m", "l", "xl"], aisle: "day", blurb: "Lo que te toca hoy y lo vencido" },
  recent: { name: "Últimos movimientos", icon: "receipt_long", sizes: ["m", "l", "xl"], aisle: "day", blurb: "Lo último que registraste" },
  cards: { name: "Mis tarjetas", icon: "credit_card", sizes: ["s", "m", "l", "xl"], aisle: "day", blurb: "Cuánto y cuándo pagas cada una" },
  upcoming: { name: "Lo que viene", icon: "event_upcoming", sizes: ["m", "l", "xl"], aisle: "day", blurb: "Pagos y cobros de los próximos días" },
  quick: { name: "Registrar rápido", icon: "bolt", sizes: ["s", "m", "l", "xl"], aisle: "day", blurb: "Tus gastos de siempre, en dos toques" },
  unclassified: { name: "Por clasificar", icon: "inbox", sizes: ["s"], aisle: "day", blurb: "Lo que trajiste del banco y falta clasificar" },
  people: { name: "Quién me debe y a quién debo", icon: "group", sizes: ["s", "m", "l", "xl"], aisle: "people", blurb: "Lo que te deben y lo que debes, por persona" },
  loans: { name: "Mis préstamos", icon: "real_estate_agent", sizes: ["s", "m", "l", "xl"], aisle: "people", blurb: "La próxima cuota y cuántas te faltan" },
  shared: { name: "Lo compartido", icon: "diversity_3", sizes: ["s", "m"], aisle: "people", blurb: "Lo que pagaste con otras personas y tu parte" },
  saved: { name: "Para mayo", icon: "trending_up", sizes: ["s", "m"], aisle: "month", blurb: "Cuánto creció tu patrimonio este mes" },
  budget: { name: "Presupuesto", icon: "savings", sizes: ["s", "m"], aisle: "month", blurb: "Lo gastado de tu tope y lo que queda" },
  spending: { name: "En qué se va la plata", icon: "donut_small", sizes: ["m", "l", "xl"], aisle: "month", blurb: "Las categorías donde más gastas" },
  compare: { name: "Este mes y el pasado", icon: "compare_arrows", sizes: ["s", "m"], aisle: "month", blurb: "Lo gastado contra el mes pasado al mismo día" },
  flow: { name: "Entró y salió", icon: "swap_vert", sizes: ["s", "m"], aisle: "month", blurb: "Lo que entró, lo que salió y lo que quedó" },
  perday: { name: "Puedes gastar por día", icon: "today", sizes: ["s", "m"], aisle: "month", blurb: "Lo que queda de tu tope para cada día" },
  daily: { name: "Gasto día a día", icon: "bar_chart", sizes: ["m", "l", "xl"], aisle: "month", blurb: "Una barra por día, con tu promedio" },
  calendar: { name: "Calendario del mes", icon: "calendar_month", sizes: ["m", "l", "xl"], aisle: "month", blurb: "Lo que viene, en un calendario" },
  accounts: { name: "Mis cuentas", icon: "account_balance_wallet", sizes: ["m", "l", "xl"], aisle: "money", blurb: "El saldo de tus cuentas de dinero" },
  networth: { name: "Tu patrimonio en el año", icon: "show_chart", sizes: ["m", "l", "xl"], aisle: "money", blurb: "Lo que tenías al cierre de cada mes" },
  dollar: { name: "El dólar hoy", icon: "currency_exchange", sizes: ["s", "m"], aisle: "money", blurb: "El tipo de SUNAT y cuánto valen tus dólares" },
  age: { name: "Edad del dinero", icon: "hourglass_top", sizes: ["s"], aisle: "money", blurb: "Hace cuánto llegó la plata que gastas" },
  where: { name: "Dónde tienes tu plata", icon: "pie_chart", sizes: ["m"], aisle: "money", blurb: "Qué parte de tu plata está en cada cuenta" },
  category: { name: "Una categoría", icon: "category", sizes: ["s", "m"], aisle: "chosen", blurb: "Lo gastado en ella este mes y su tope" },
  tag: { name: "Una etiqueta", icon: "sell", sizes: ["s", "m"], aisle: "chosen", blurb: "Lo gastado con ella en el mes o el año" },
  account: { name: "Una cuenta", icon: "account_balance", sizes: ["s", "m"], aisle: "chosen", blurb: "Su saldo y sus últimos movimientos" },
};

/** Los que eliges (Caso33, tanda 2): guardan cuál (ref) y se pueden poner varias veces. */
export const CHOSEN = ["category", "tag", "account"] as const satisfies readonly WidgetId[];
export type ChosenId = (typeof CHOSEN)[number];
export const isChosen = (id: WidgetId): id is ChosenId => (CHOSEN as readonly string[]).includes(id);

/** Lo que no se repite en el Inicio: el widget y, en los que eliges, cuál y cuándo (como Widget.key en
 *  la API). Sirve de llave en la lista y para devolver el foco. */
export function widgetKey(w: Pick<Widget, "id" | "ref" | "period">): string {
  return isChosen(w.id) ? `${w.id}-${w.ref ?? ""}-${w.period ?? ""}` : w.id;
}

export const PERIOD_NAME = { month: "Este mes", year: "Este año" } as const;

export const SIZE_NAME: Record<Size, string> = { s: "Chico", m: "Ancho", l: "Grande", xl: "Panorámico" };

/** La lista con el widget de `from` llevado a `to`. */
export function moveTo<T>(list: readonly T[], from: number, to: number): T[] {
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(Math.max(0, Math.min(to, next.length)), 0, item!);
  return next;
}

/** Los que no están en el Inicio, en el orden del catálogo (por pasillo): van a «Agregar al Inicio».
 *  Los que eliges siempre se pueden agregar otra vez, con otro cuál. */
export function missing(list: readonly Widget[]): WidgetId[] {
  const shown = new Set(list.map((w) => w.id));
  return (Object.keys(WIDGETS) as WidgetId[]).filter((id) => isChosen(id) || !shown.has(id));
}

/** Un cambio de lugar mientras se arrastra: cuándo, cómo quedaba antes y dónde iba el puntero. */
export type Swap = { at: number; before: string; x: number; y: number };

/** Si un cambio de lugar al arrastrar va (y la historia nueva) o no (`null`). Al moverse, la cuadrícula se
 *  reacomoda y el puntero puede quedar sobre otro widget, que lo devuelve, y así sin fin (14-dic: la
 *  página se caía al arrastrar uno chico entre dos grandes). Un cambio que deshace el anterior espera a
 *  que el puntero se mueva de verdad (32 px), y nunca hay más de 4 en 400 ms. */
export function letSwap(history: Swap[], before: string, next: string, at: number, x: number, y: number): Swap[] | null {
  const recent = history.filter((s) => at - s.at < 400);
  const last = recent.at(-1);
  if (last && next === last.before && Math.hypot(x - last.x, y - last.y) < 32) return null;
  if (recent.length >= 4) return null;
  return [...recent, { at, before, x, y }];
}
