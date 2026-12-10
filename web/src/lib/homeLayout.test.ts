import { expect, test } from "vitest";

import { AISLES, alone, missing, moveTo, type Widget, widgetKey, WIDGETS } from "./homeLayout";

const w = (id: Widget["id"], size: Widget["size"]): Widget => ({ id, size });

test("mover un widget a otro lugar", () => {
  expect(moveTo(["a", "b", "c", "d"], 0, 2)).toEqual(["b", "c", "a", "d"]);
  expect(moveTo(["a", "b", "c", "d"], 3, 0)).toEqual(["d", "a", "b", "c"]);
  expect(moveTo(["a", "b"], 0, 9)).toEqual(["b", "a"]);
});

test("lo que falta va a Agregar, en el orden del catálogo", () => {
  expect(missing([w("recent", "m"), w("pending", "m")]).slice(0, 3)).toEqual(["cards", "unclassified", "people"]);
  expect(missing([])).toHaveLength(Object.keys(WIDGETS).length);
  // Los que eliges se agregan otra vez, con otro cuál
  expect(missing([{ id: "tag", size: "s", ref: 3, period: "month" }])).toContain("tag");
});

test("la llave de un widget: los que eliges con cuál y cuándo", () => {
  expect(widgetKey(w("pending", "m"))).toBe("pending");
  expect(widgetKey({ id: "tag", ref: 3, period: "year" })).toBe("tag-3-year");
  expect(widgetKey({ id: "account", ref: 7 })).toBe("account-7-");
});

test("cada widget del catálogo tiene su pasillo y al menos un tamaño", () => {
  expect(Object.keys(WIDGETS)).toHaveLength(21);
  for (const [id, meta] of Object.entries(WIDGETS)) {
    expect(Object.keys(AISLES), id).toContain(meta.aisle);
    expect(meta.sizes.length, id).toBeGreaterThan(0);
    expect(meta.blurb, id).not.toMatch(/·/);
  }
});

test("un chico sin otro chico al lado ocupa la fila entera", () => {
  expect(alone([w("pending", "m"), w("saved", "s"), w("budget", "s"), w("recent", "m")])).toEqual([false, false, false, false]);
  expect(alone([w("saved", "s"), w("recent", "m"), w("budget", "s")])).toEqual([true, false, true]);
});
