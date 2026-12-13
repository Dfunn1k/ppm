import { describe, expect, it } from "vitest";

import type { OpenItem, PartnerDetail } from "@/api/hooks";

import { fileName, jpegPdf, longDay, pageSlices, shareText } from "./compartir";

function item(x: Partial<OpenItem>): OpenItem {
  return {
    line_id: 1, move_id: 1, date: "2026-11-22", ref: "Cena", currency: "PEN", amount: "40.00", open: "40.00", days: 20,
    date_maturity: null, maturity_manual: null, maturity_closing: null, part: null, parts: null, interest: null, billed: null,
    ...x,
  };
}

function luis(owes: OpenItem[], owe: OpenItem[], net: string, keep: { currency: string; amount: string }[] = []): PartnerDetail {
  return {
    partner: { id: 7, name: "Luis Pérez", phone: null, email: null, owes_me: [], i_owe: [], keep, net, last_date: null } as unknown as PartnerDetail["partner"],
    owes_me: owes, i_owe: owe, keep_since: keep.length ? "2026-11-01" : null,
  };
}

describe("el texto para compartir", () => {
  it("dice lo de cada lado en tu voz, con lo pagado, y el total", () => {
    const d = luis(
      [item({ line_id: 1, date: "2026-10-20", ref: "Préstamo para el viaje", amount: "250.00", open: "150.00" }),
       item({ line_id: 2, date: "2026-11-22", ref: "Cena de cumpleaños" })],
      [item({ line_id: 3, date: "2026-12-06", ref: "Almuerzo del sábado", amount: "45.00", open: "45.00" })],
      "145.00",
    );
    expect(shareText(d, "2026-12-12", "es-PE", "PEN")).toBe([
      "Hola Luis, te paso cómo vamos al 12 dic:",
      "",
      "Me debes S/ 190.00",
      "• 20 oct, Préstamo para el viaje: S/ 150.00. Me pagaste S/ 100.00 de S/ 250.00",
      "• 22 nov, Cena de cumpleaños: S/ 40.00",
      "",
      "Yo te debo S/ 45.00",
      "• 6 dic, Almuerzo del sábado: S/ 45.00",
      "",
      "En total, me debes S/ 145.00.",
    ].join("\n"));
  });

  it("con un solo lado no pone total, y dice lo que le guardas", () => {
    const d = luis([], [item({ ref: "Almuerzo", amount: "45.00", open: "45.00" })], "-45.00", [{ currency: "PEN", amount: "100.00" }]);
    const t = shareText(d, "2026-12-12", "es-PE", "PEN");
    expect(t).toContain("Yo te debo S/ 45.00");
    expect(t).toContain("Te guardo S/ 100.00 tuyos, desde el 1 nov.");
    expect(t).not.toContain("En total");
  });

  it("una compra en cuotas va en una línea, con las que faltan", () => {
    const parts = [1, 2, 3].map((n) => item({ line_id: n, move_id: 9, ref: "Laptop", part: n + 1, parts: 4, amount: "100.00", open: "100.00" }));
    expect(shareText(luis(parts, [], "300.00"), "2026-12-12", "es-PE", "PEN"))
      .toContain("• 22 nov, Laptop: S/ 300.00. 3 de 4 cuotas por pagar");
  });
});

describe("los nombres y las fechas", () => {
  it("arma un nombre de archivo sin tildes ni espacios", () => {
    expect(fileName("Luis Pérez Núñez", "2026-12-12", "pdf")).toBe("cuentas-luis-perez-nunez-2026-12-12.pdf");
  });
  it("escribe el día largo", () => {
    expect(longDay("2026-12-02")).toBe("2 de diciembre de 2026");
  });
});

describe("las páginas del PDF", () => {
  it("no parte un bloque: la página termina antes del que no cabe", () => {
    const blocks = [{ top: 0, bottom: 300 }, { top: 310, bottom: 600 }, { top: 610, bottom: 900 }];
    expect(pageSlices(blocks, 1000, 700)).toEqual([[0, 610], [610, 1000]]);
  });
  it("un bloque más alto que la página se corta donde toque", () => {
    expect(pageSlices([{ top: 0, bottom: 1500 }], 1500, 700)).toEqual([[0, 700], [700, 1400], [1400, 1500]]);
  });
  it("si todo cabe, una sola página", () => {
    expect(pageSlices([{ top: 0, bottom: 100 }], 400, 700)).toEqual([[0, 400]]);
  });
});

describe("el PDF", () => {
  it("es un PDF con una página por imagen y una tabla de objetos que apunta bien", () => {
    const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xd9]);
    const bytes = jpegPdf([
      { jpeg, width: 10, height: 20, drawWidth: 515, drawHeight: 300 },
      { jpeg, width: 10, height: 5, drawWidth: 515, drawHeight: 75 },
    ]);
    const text = new TextDecoder("latin1").decode(bytes);
    expect(text.startsWith("%PDF-1.4")).toBe(true);
    expect(text).toContain("/Count 2");
    expect(text.trimEnd().endsWith("%%EOF")).toBe(true);
    const xref = Number(text.match(/startxref\n(\d+)/)![1]);
    expect(text.slice(xref, xref + 4)).toBe("xref");
    const offsets = [...text.slice(xref).matchAll(/^(\d{10}) 00000 n $/gm)].map((m) => Number(m[1]));
    expect(offsets).toHaveLength(8);
    offsets.forEach((o, k) => expect(text.slice(o, o + `${k + 1} 0 obj`.length)).toBe(`${k + 1} 0 obj`));
  });
});
