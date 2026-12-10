import { expect, test } from "vitest";

import { AISLES, alone, missing, moveTo, type Widget, WIDGETS } from "./homeLayout";

const w = (id: Widget["id"], size: Widget["size"]): Widget => ({ id, size });

test("mover un widget a otro lugar", () => {
  expect(moveTo(["a", "b", "c", "d"], 0, 2)).toEqual(["b", "c", "a", "d"]);
  expect(moveTo(["a", "b", "c", "d"], 3, 0)).toEqual(["d", "a", "b", "c"]);
  expect(moveTo(["a", "b"], 0, 9)).toEqual(["b", "a"]);
});

test("lo que falta va a Agregar, en el orden del catálogo", () => {
  expect(missing([w("recent", "m"), w("pending", "m")]).slice(0, 3)).toEqual(["cards", "unclassified", "people"]);
  expect(missing([])).toHaveLength(Object.keys(WIDGETS).length);
});

test("cada widget del catálogo tiene su pasillo y al menos un tamaño", () => {
  expect(Object.keys(WIDGETS)).toHaveLength(18);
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
