import { describe, expect, it } from "vitest";

import { splitPrepayment } from "./prepay";

// La cocina de Mamá: los mismos casos que tests/test_pago_dirigido_api.py
const COCINA: [number, string][] = [[1, "241.71"], [2, "241.71"], [3, "241.71"], [4, "241.71"], [5, "241.71"], [6, "241.68"]];

describe("splitPrepayment", () => {
  it("adelanta las próximas", () => {
    expect(splitPrepayment(COCINA, "580.00", "next")).toEqual([[1, "241.71"], [2, "241.71"], [3, "96.58"]]);
  });

  it("menos cuotas tapa desde la última", () => {
    expect(splitPrepayment(COCINA, "580.00", "fewer")).toEqual([[4, "96.61"], [5, "241.71"], [6, "241.68"]]);
  });

  it("cuotas más chicas quedan parejas", () => {
    const cut = new Map(splitPrepayment(COCINA, "580.00", "smaller"));
    const left = COCINA.map(([seq, x]) => (Number(x) - Number(cut.get(seq) ?? 0)).toFixed(2));
    expect(left).toEqual(["145.04", "145.04", "145.04", "145.04", "145.04", "145.03"]);
  });

  it("sin pago o con más de lo que falta, nada", () => {
    expect(splitPrepayment(COCINA, "0", "next")).toEqual([]);
    expect(splitPrepayment(COCINA, "1450.24", "next")).toEqual([]);
  });
});
