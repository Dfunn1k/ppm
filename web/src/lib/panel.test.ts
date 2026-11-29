import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";

import { opensInPanel, PANEL_ROUTES } from "./panel";

test("los formularios cortos se abren en el panel y las pantallas de revisar no", () => {
  expect(opensInPanel("/registrar?cuenta=4")).toBe(true);
  expect(opensInPanel("/cuentas/nueva")).toBe(true);
  expect(opensInPanel("/cuentas/nueva/banco")).toBe(true);
  expect(opensInPanel("/tarjetas/12/pagar")).toBe(true);
  expect(opensInPanel("/registrar/aviso/3/2026-11-29")).toBe(true);
  expect(opensInPanel("/tarjetas/12/estado/2026-10-25")).toBe(false);
  expect(opensInPanel("/extractos/5")).toBe(false);
  expect(opensInPanel("/cuentas/7/importar")).toBe(false);
  expect(opensInPanel("/presupuesto/repartir")).toBe(false);
  expect(opensInPanel("/por-clasificar")).toBe(false);
  expect(opensInPanel("/cuentas/7")).toBe(false);
});

test("App.tsx tiene una ruta de panel para cada una de la lista, y ninguna más", () => {
  const app = readFileSync(join(process.cwd(), "src/App.tsx"), "utf8");
  const block = app.slice(app.indexOf("{background && ("));
  const inApp = [...block.matchAll(/<Route path="([^"*]+)" element=\{<RegisterPanel/g)].map((m) => m[1]);
  expect(new Set(inApp)).toEqual(new Set(PANEL_ROUTES));
});
