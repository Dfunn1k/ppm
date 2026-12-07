import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { amountInput } from "./amountInput";

function Field({ start = "" }: { start?: string }) {
  const [v, setV] = useState(start);
  return <input aria-label="Monto" placeholder="0.00" {...amountInput(v, setV)} />;
}

/** Como una tecla: el input trae lo que había más la cifra al final. */
const key = (input: HTMLInputElement, k: string) => fireEvent.change(input, { target: { value: input.value + k } });

test("las cifras entran por la derecha y el teclado es el de cifras", () => {
  render(<Field />);
  const input = screen.getByLabelText<HTMLInputElement>("Monto");
  expect(input).toHaveAttribute("inputmode", "numeric");
  for (const [k, shown] of [["1", "0.01"], ["2", "0.12"], ["5", "1.25"], ["0", "12.50"], [".", "12.50"]] as const) {
    key(input, k);
    expect(input.value).toBe(shown);
  }
  fireEvent.change(input, { target: { value: "12.5" } });   // borrar
  expect(input.value).toBe("1.25");
});

test("pegar se lee como está escrito y reemplaza lo que había", () => {
  render(<Field start="12.50" />);
  const input = screen.getByLabelText<HTMLInputElement>("Monto");
  input.setSelectionRange(0, input.value.length);
  fireEvent.paste(input, { clipboardData: { getData: () => "1,234.5" } });
  expect(input.value).toBe("1,234.50");
});
