import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ErrorBoundary, ErrorScreen, isLoadError } from "./ErrorBoundary";

// React y el borde escriben el error en la consola: aquí es lo esperado
beforeEach(() => { vi.spyOn(console, "error").mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); });

function Falla(): never {
  throw new Error("algo que nadie previó");
}

const at = (path: string, ui: React.ReactNode) => render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);

test("si nada falla, no se nota", () => {
  at("/cuentas", <ErrorBoundary><p>Tus cuentas</p></ErrorBoundary>);
  expect(screen.getByText("Tus cuentas")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("una pantalla que falla dice qué pasó, sin el texto del error, y lo de afuera sigue", () => {
  at("/cuentas", <><nav>El riel</nav><ErrorBoundary><Falla /></ErrorBoundary></>);
  expect(screen.getByRole("heading", { name: "Esta pantalla falló" })).toBeInTheDocument();
  expect(screen.getByText("El riel")).toBeInTheDocument();
  expect(screen.queryByText(/nadie previó/)).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Ir al Inicio" })).toHaveAttribute("href", "/inicio");
});

test("al ir a otra pantalla se vuelve a dibujar", () => {
  let roto = true;
  const Pantalla = () => { if (roto) throw new Error("x"); return <p>Ya se ve</p>; };
  at("/cuentas", <><Link to="/movimientos">Movimientos</Link><ErrorBoundary><Pantalla /></ErrorBoundary></>);
  expect(screen.getByRole("alert")).toBeInTheDocument();
  roto = false;
  fireEvent.click(screen.getByRole("link", { name: "Movimientos" }));
  expect(screen.getByText("Ya se ve")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("en el Inicio solo se ofrece volver a cargar", () => {
  const reload = vi.fn();
  at("/inicio", <ErrorScreen error={new Error("x")} reload={reload} />);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Volver a cargar" }));
  expect(reload).toHaveBeenCalledOnce();
});

test.each([
  "Failed to fetch dynamically imported module: https://ppm/assets/Cuentas-abc.js",
  "error loading dynamically imported module",
  "Importing a module script failed.",
])("un archivo que no llegó habla de la conexión: %s", (message) => {
  expect(isLoadError(new Error(message))).toBe(true);
  at("/cuentas", <ErrorScreen error={new Error(message)} />);
  expect(screen.getByRole("heading", { name: "No se pudo abrir esta pantalla" })).toBeInTheDocument();
});
