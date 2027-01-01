// El estado de cuenta con contraseña (boceto Caso47): la app la pide, deja corregirla sin volver a elegir el
// archivo y no la guarda.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { api } from "@/api/client";

import { ImportStatement } from "./Conciliar";

const CLAVE = "pan-2026";
const sent: (string | null)[] = [];

/** La API de mentira: 423 mientras no llegue la contraseña; con `after`, lo que responde al abrirlo. Se cambia
 *  `api.POST` y no `fetch`: el formulario de jsdom no pasa por el Request de Node. */
function stubApi(after: () => object = () => ({ data: { closing_date: "2026-10-25" }, response: new Response(null, { status: 201 }) })) {
  sent.length = 0;
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({})));
  vi.spyOn(api, "POST").mockImplementation((async (_path: string, init: { body: FormData }) => {
    const password = init.body.get("password") as string | null;
    sent.push(password);
    if (password === CLAVE) return after();
    return refuse(423, password ? "Esa no es la contraseña de este PDF" : "Este PDF tiene contraseña");
  }) as never);
}

const refuse = (status: number, detail: string) => ({ error: { detail }, response: new Response(null, { status }) });

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/tarjetas/7"]}>
        <Routes>
          <Route path="/tarjetas/:id" element={<ImportStatement cardId={7} />} />
          <Route path="/tarjetas/:id/estado/:closing" element={<p>La conciliación</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const pdf = new File(["%PDF"], "Estado_diciembre.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("PDF del estado de cuenta"), { target: { files: [pdf] } });
  return client;
}

const type = (value: string) => fireEvent.change(screen.getByLabelText("Contraseña del PDF"), { target: { value } });
const open = () => fireEvent.click(screen.getByRole("button", { name: /Abrir e importar/ }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("la pide, avisa si no es esa sin perder el archivo, y con la correcta abre la conciliación", async () => {
  stubApi();
  const client = setup();
  const sheet = await screen.findByRole("dialog", { name: "Este PDF tiene contraseña" });
  expect(within(sheet).getByText("Estado_diciembre.pdf")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();   // que tenga contraseña no es un error
  expect(screen.getByRole("button", { name: /Abrir e importar/ })).toBeDisabled();

  type("otra");
  open();
  const field = await waitFor(() => {
    const f = screen.getByLabelText("Contraseña del PDF");
    expect(f).toHaveAccessibleDescription(/Esa no es la contraseña de este PDF/);
    return f;
  });
  expect(field).toHaveFocus();
  type(CLAVE);
  await waitFor(() => expect(screen.queryByText("Esa no es la contraseña de este PDF")).not.toBeInTheDocument());
  open();

  expect(await screen.findByText("La conciliación")).toBeInTheDocument();
  expect(sent).toEqual([null, "otra", CLAVE]);
  // Al salir de la pantalla, la app ya no la tiene en memoria
  await waitFor(() => expect(client.getMutationCache().getAll()).toEqual([]));
});

test("cerrar la hoja la olvida", async () => {
  stubApi();
  setup();
  await screen.findByRole("dialog");
  type("otra");
  fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
  await waitFor(() => expect(screen.queryByLabelText("Contraseña del PDF")).not.toBeInTheDocument());
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Importar estado de cuenta/ })).toBeEnabled();
});

test("si al abrirlo no es de esta tarjeta, lo dice en la pantalla y no en la contraseña", async () => {
  stubApi(() => refuse(400, "Ese estado de cuenta es de la tarjeta •••• 1111"));
  setup();
  await screen.findByRole("dialog");
  type(CLAVE);
  open();
  expect(await screen.findByRole("alert")).toHaveTextContent("Ese estado de cuenta es de la tarjeta •••• 1111");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});
