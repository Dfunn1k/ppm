// Una barra de avance o de proporción, con un solo trato para el lector de pantalla: un medidor
// (role="meter") que dice su valor en palabras. El trigo es solo para «para mayo» (regla del trigo).
import { cva, type VariantProps } from "class-variance-authority";

import { catBg } from "@/components/Avatar";
import { cn } from "@/lib/utils";

export const barVariants = cva("block h-full rounded-full", {
  variants: {
    tone: { foreground: "bg-foreground", primary: "bg-primary", trigo: "bg-trigo", expense: "bg-expense", income: "bg-income", category: "" },
  },
  defaultVariants: { tone: "foreground" },
});

export function ProgressBar({ value, max = 1, tone, color, size = "sm", label, mark, className }: VariantProps<typeof barVariants> & {
  value: number; max?: number;
  /** Una rayita en ese valor (boceto Caso40): dónde deberías ir hoy a tu ritmo. La dice el `label`. */
  mark?: number | null;
  /** El color de categoría, si `tone` es category. */
  color?: number | null;
  /** sm 6 px, md 10 px, lg 14 px (la barra «para mayo» del Inicio). */
  size?: "sm" | "md" | "lg";
  /** Lo que dice el lector de pantalla: «57 % de lo que entró». Sin él, la barra es decorativa. */
  label?: string;
  className?: string;
}) {
  const pct = Math.max(0, Math.min(100, Math.round((value / (max || 1)) * 100)));
  const a11y = label ? { role: "meter", "aria-label": label, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct, "aria-valuetext": label } : { "aria-hidden": true };
  const track = (props: object) => (
    <span {...props} className={cn("block overflow-hidden rounded-full bg-muted", size === "sm" ? "h-1.5" : size === "md" ? "h-2.5" : "h-3.5", mark == null && className)}>
      <span className={cn(barVariants({ tone }), tone === "category" && catBg(color))} style={{ width: `${pct}%` }} />
    </span>
  );
  if (mark == null) return track(a11y);
  const at = Math.max(0, Math.min(100, (mark / (max || 1)) * 100));
  return (
    <span {...a11y} className={cn("relative block", className)}>
      {track({})}
      <span data-mark className="absolute -inset-y-1 w-0.5 -translate-x-1/2 rounded-full bg-primary ring-2 ring-card" style={{ left: `${at}%` }} />
    </span>
  );
}

/** Una barra partida (boceto Caso40): cada parte con el color de su categoría, en proporción a su valor.
 *  Decorativa: lo que dice lo dicen las filas de abajo. */
export function SplitBar({ parts, className }: { parts: { key: string | number; value: number; color: number | null }[]; className?: string }) {
  const total = parts.reduce((t, p) => t + Math.max(p.value, 0), 0) || 1;
  return (
    <span aria-hidden="true" className={cn("flex h-3.5 gap-0.5 overflow-hidden rounded-full bg-muted", className)}>
      {parts.filter((p) => p.value > 0).map((p) => (
        <span key={p.key} className={cn("block h-full", catBg(p.color))} style={{ width: `${(p.value / total) * 100}%` }} />
      ))}
    </span>
  );
}
