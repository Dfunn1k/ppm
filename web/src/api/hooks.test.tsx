// Corregir el saldo inicial de una tarjeta lo registra de nuevo: el movimiento de antes deja de existir. La
// pantalla que lo muestra no lo vuelve a pedir mientras pasa al nuevo.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { api } from "./client";
import { useCard, useMove, useSetCardOpening } from "./hooks";

afterEach(() => vi.restoreAllMocks());

test("al corregir el saldo inicial en dos monedas, el movimiento de antes nunca sale como «no encontrado»", async () => {
  // El 1 y el 2 son los saldos iniciales de hoy; cada corrección borra uno y crea el que sigue
  let openings = [{ currency: "PEN", move_id: 1 }, { currency: "USD", move_id: 2 }];
  const card = () => ({ data: { account: { id: 7 }, openings }, response: new Response() });
  vi.spyOn(api, "GET").mockImplementation((async (path: string, init: { params: { path: { move_id: number } } }) => {
    if (path === "/cards/{card_id}") return card();
    const id = init.params.path.move_id;
    return openings.some((o) => o.move_id === id)
      ? { data: { summary: { id } }, response: new Response() }
      : { error: { detail: "No encontramos ese movimiento" }, response: new Response(null, { status: 404 }) };
  }) as never);
  vi.spyOn(api, "PUT").mockImplementation((async (_path: string, init: { body: { currency: string } }) => {
    openings = openings.map((o) => (o.currency === init.body.currency ? { ...o, move_id: o.move_id + 10 } : o));
    return card();
  }) as never);

  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const seen: boolean[] = [];
  const { result } = renderHook(() => {
    const move = useMove(1);
    seen.push(move.isError);
    return { move, other: useMove(2), card: useCard(7), set: useSetCardOpening(7) };
  }, { wrapper });
  await waitFor(() => expect(result.current.move.isSuccess && result.current.other.isSuccess && result.current.card.isSuccess).toBe(true));

  await act(async () => {
    await result.current.set.mutateAsync({ currency: "PEN", amount: "175.50", rate: null });
    await result.current.set.mutateAsync({ currency: "USD", amount: "20.00", rate: "3.70" });
  });
  await waitFor(() => expect(result.current.card.data?.openings.map((o) => o.move_id)).toEqual([11, 12]));
  expect(seen).not.toContain(true);
  expect(result.current.other.isError).toBe(false);
});
