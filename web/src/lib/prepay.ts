// Pago dirigido a las cuotas: el mismo reparto que hace la API (app/moves/prepay.py · split_prepayment),
// para mostrar en la hoja cómo quedan las cuotas antes de registrar. En céntimos enteros.
import { fromCents } from "./money";

export type PrepayMode = "next" | "fewer" | "smaller";

const cents = (s: string) => Math.round(Number(s) * 100);

/** Cuánto tacha el pago de cada cuota que falta facturar ([número, lo que el banco aún cobra]):
 *  next, desde la que sigue; fewer, desde la última; smaller, baja las más altas hasta dejarlas
 *  parejas y la última cierra el céntimo. Devuelve [número, cuánto] de las que cambian. */
export function splitPrepayment(open: [number, string][], amount: string, mode: PrepayMode): [number, string][] {
  const xs = open.map(([seq, x]) => [seq, cents(x)] as const);
  let left = cents(amount);
  const total = xs.reduce((s, [, x]) => s + x, 0);
  if (left <= 0 || left > total) return [];
  if (mode !== "smaller") {
    const out: [number, string][] = [];
    for (const [seq, x] of mode === "next" ? xs : [...xs].reverse()) {
      if (left === 0) break;
      const take = Math.min(left, x);
      if (take > 0) out.push([seq, fromCents(take)]);
      left -= take;
    }
    return out.sort((a, b) => a[0] - b[0]);
  }
  // El nivel: las k más altas bajan parejo hasta (suma de ellas − pago) / k
  const desc = xs.map(([, x]) => x).sort((a, b) => b - a);
  let acc = 0, num = 0, k = 1;
  for (let i = 0; i < desc.length; i++) {
    acc += desc[i]!;
    const next = desc[i + 1] ?? 0;
    if ((acc - left) >= next * (i + 1)) { num = acc - left; k = i + 1; break; }
  }
  const cut = xs.map(([seq, x]) => [seq, x, Math.max(0, Math.floor((x * k - num) / k))] as [number, number, number]);
  let rest = left - cut.reduce((s, [, , c]) => s + c, 0);
  for (let i = cut.length - 1; i >= 0 && rest > 0; i--) {
    const [, x, c] = cut[i]!;
    const add = Math.min(rest, x - c);
    cut[i]![2] = c + add;
    rest -= add;
  }
  return cut.filter(([, , c]) => c > 0).map(([seq, , c]) => [seq, fromCents(c)] as [number, string]);
}
