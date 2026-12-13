// Compartir las cuentas con una persona (boceto Caso36, 12-dic): el texto en tu voz, dónde cortar las
// páginas del PDF sin partir una tarjeta, y el PDF mismo. El PDF es la «fotocopia» de la ficha: cada
// página lleva una imagen JPEG del papel, así que se ve idéntico a la ficha (decisión de Dany).
import type { OpenItem, PartnerDetail } from "@/api/hooks";
import { groupDebts } from "@/components/DebtList";
import { maturityText } from "@/components/MaturitySheet";
import { add, formatAmount, isNegative, isZero, subtract, symbolOf } from "@/lib/money";

import { MONTHS } from "./dates";

const LONG_MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre",
  "octubre", "noviembre", "diciembre"];

/** «2026-12-06» → «6 dic». */
export function dayMonth(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${Number(d)} ${MONTHS[Number(m) - 1]}`;
}

/** «2026-12-12» → «12 de diciembre de 2026». */
export function longDay(iso: string): string {
  const [y, m, d] = iso.split("-");
  return `${Number(d)} de ${LONG_MONTHS[Number(m) - 1]} de ${y}`;
}

type Money = { currency: string; amount: string };
const join = (list: Money[], lang: string) => list.map((m) => formatAmount(m.amount, symbolOf(m.currency), lang)).join(" + ");

function totals(items: OpenItem[]): Money[] {
  const t: Record<string, string> = {};
  for (const i of items) t[i.currency] = add(t[i.currency] ?? "0", i.open);
  return Object.entries(t).map(([currency, amount]) => ({ currency, amount }));
}

const lower = (t: string) => t.charAt(0).toLowerCase() + t.slice(1);

/** Una línea del texto: «• 20 oct, Préstamo para el viaje: S/ 150.00. Me pagaste S/ 100.00 de S/ 250.00; vence el 20 dic». */
function line(g: OpenItem[], paid: string, lang: string): string {
  const i = g[0]!;
  const money = (v: string) => formatAmount(v, symbolOf(i.currency), lang);
  const open = g.reduce((t, x) => add(t, x.open), "0");
  const extra: string[] = [];
  if (i.parts) {
    const late = g.filter((x) => maturityText(x)?.late).length;
    extra.push(`${g.length} de ${i.parts} cuotas por pagar${late ? `, ${late} ${late === 1 ? "vencida" : "vencidas"}` : ""}`);
  } else {
    if (i.open !== i.amount) extra.push(`${paid} ${money(subtract(i.amount, i.open))} de ${money(i.amount)}`);
    const m = maturityText(i);
    if (m) extra.push(lower(m.text));
  }
  return `• ${dayMonth(i.date)}, ${i.ref}: ${money(open)}${extra.length ? `. ${capital(extra.join("; "))}` : ""}`;
}

const capital = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** El mensaje en tu voz, para pegar en cualquier app. Con los mismos datos de la ficha en cada línea. */
export function shareText(d: PartnerDetail, today: string, lang: string, base: string): string {
  const p = d.partner;
  const first = p.name.split(" ")[0] ?? p.name;
  const out = [`Hola ${first}, te paso cómo vamos al ${dayMonth(today)}:`];
  if (d.owes_me.length) {
    out.push("", `Me debes ${join(totals(d.owes_me), lang)}`, ...groupDebts(d.owes_me).map((g) => line(g, "me pagaste", lang)));
  }
  if (d.i_owe.length) {
    out.push("", `Yo te debo ${join(totals(d.i_owe), lang)}`, ...groupDebts(d.i_owe).map((g) => line(g, "te pagué", lang)));
  }
  if (p.keep.length) out.push("", `Te guardo ${join(p.keep, lang)} tuyos${d.keep_since ? `, desde el ${dayMonth(d.keep_since)}` : ""}.`);
  if (d.owes_me.length && d.i_owe.length) {
    const net = formatAmount(p.net.replace("-", ""), symbolOf(base), lang);
    out.push("", isZero(p.net) ? "En total, estamos a mano." : isNegative(p.net) ? `En total, te debo ${net}.` : `En total, me debes ${net}.`);
  }
  return out.join("\n");
}

/** El nombre del archivo: «cuentas-luis-2026-12-12.png». */
export function fileName(name: string, today: string, ext: "png" | "pdf"): string {
  const slug = name.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return `cuentas-${slug || "persona"}-${today}.${ext}`;
}

/** Dónde cortar las páginas: cada bloque (top, bottom en px del papel) va entero en una página; uno más alto
 *  que la página se corta donde toque. Devuelve [desde, hasta) de cada página. */
export function pageSlices(blocks: { top: number; bottom: number }[], total: number, page: number): [number, number][] {
  const out: [number, number][] = [];
  let start = 0;
  while (start < total) {
    let end = Math.min(start + page, total);
    if (end < total) {
      // El último bloque que empieza en esta página y no cabe entero: la página termina antes de él
      const cut = blocks.find((b) => b.top > start && b.top < end && b.bottom > end);
      if (cut) end = cut.top;
    }
    out.push([start, end]);
    start = end;
  }
  return out;
}

/** Un PDF A4 con una imagen JPEG por página, centrada arriba con su margen. Sin librerías: un PDF con
 *  imágenes es una lista de objetos y una tabla de dónde empieza cada uno. */
export function jpegPdf(pages: { jpeg: Uint8Array; width: number; height: number; drawWidth: number; drawHeight: number }[],
  margin = 40): Uint8Array {
  const W = 595.28, H = 841.89;
  const enc = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const offsets: number[] = [];
  let size = 0;
  const push = (c: Uint8Array | string) => {
    const b = typeof c === "string" ? enc.encode(c) : c;
    chunks.push(b);
    size += b.length;
  };
  const n = pages.length;
  // 1 catálogo, 2 páginas; luego, por página: la página, su contenido y su imagen
  const pageId = (k: number) => 3 + k * 3;
  const object = (id: number, body: () => void) => {
    offsets[id] = size;
    push(`${id} 0 obj\n`);
    body();
    push("\nendobj\n");
  };
  push("%PDF-1.4\n%âãÏÓ\n");
  object(1, () => push("<< /Type /Catalog /Pages 2 0 R >>"));
  object(2, () => push(`<< /Type /Pages /Count ${n} /Kids [${pages.map((_, k) => `${pageId(k)} 0 R`).join(" ")}] >>`));
  pages.forEach((pg, k) => {
    const id = pageId(k);
    const x = (W - pg.drawWidth) / 2;
    const y = H - margin - pg.drawHeight;
    const content = `q ${pg.drawWidth.toFixed(2)} 0 0 ${pg.drawHeight.toFixed(2)} ${x.toFixed(2)} ${y.toFixed(2)} cm /Im0 Do Q`;
    object(id, () => push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${W} ${H}] /Resources << /XObject << /Im0 ${id + 2} 0 R >> >> /Contents ${id + 1} 0 R >>`));
    object(id + 1, () => push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream`));
    object(id + 2, () => {
      push(`<< /Type /XObject /Subtype /Image /Width ${pg.width} /Height ${pg.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${pg.jpeg.length} >>\nstream\n`);
      push(pg.jpeg);
      push("\nendstream");
    });
  });
  const count = 3 + n * 3;
  const xref = size;
  push(`xref\n0 ${count}\n0000000000 65535 f \n`);
  for (let id = 1; id < count; id++) push(`${String(offsets[id]).padStart(10, "0")} 00000 n \n`);
  push(`trailer\n<< /Size ${count} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  const out = new Uint8Array(size);
  let at = 0;
  for (const c of chunks) { out.set(c, at); at += c.length; }
  return out;
}
