// A dónde vuelve la flecha: a la pantalla de antes, salvo que sea un formulario, una de adentro o esta misma.
import { beforeEach, describe, expect, it } from "vitest";

import { previousScreen } from "./history";

const put = (key: string, path: string) =>
  sessionStorage.setItem("ppm:antes", JSON.stringify({ [key]: { path, search: "?mes=2026-12", title: "Gastos" } }));

describe("previousScreen", () => {
  beforeEach(() => sessionStorage.clear());

  it("vuelve a la pantalla de antes, con su mes", () => {
    put("a", "/mas/reportes/gastos");
    expect(previousScreen("a", "/movimientos")).toEqual({ path: "/mas/reportes/gastos", search: "?mes=2026-12", title: "Gastos" });
  });

  it("sin entrada anotada (enlace directo), al lugar fijo", () => {
    expect(previousScreen("a", "/personas")).toBeNull();
  });

  it("no vuelve a un formulario ya guardado ni a una pantalla de adentro", () => {
    put("a", "/cuentas/nueva/tarjeta");
    expect(previousScreen("a", "/tarjetas/4")).toBeNull();
    put("a", "/movimientos/9/editar");
    expect(previousScreen("a", "/movimientos/9")).toBeNull();
    put("a", "/tarjetas/4/conciliar");
    expect(previousScreen("a", "/tarjetas/4")).toBeNull();
    put("a", "/presupuesto/armar");
    expect(previousScreen("a", "/presupuesto")).toBeNull();
  });
});
