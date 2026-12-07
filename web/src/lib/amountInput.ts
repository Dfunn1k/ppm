import type { ChangeEvent, ClipboardEvent } from "react";

import { readAmount, typeAmount } from "./money";

type Options = { lang?: string; decimals?: number; signed?: boolean };

/** Lo que lleva un <input> de monto para escribirse como en la app del BCP (ver typeAmount):
 *  `<input {...amountInput(amount, setAmount, { lang })} />`. El teclado del celular es el de cifras. */
export function amountInput(value: string, onValue: (v: string) => void, opts: Options = {}) {
  return {
    value,
    inputMode: "numeric" as const,
    autoComplete: "off",
    onChange: (e: ChangeEvent<HTMLInputElement>) => onValue(typeAmount(value, e.target.value, opts)),
    onPaste: (e: ClipboardEvent<HTMLInputElement>) => {
      const read = readAmount(e.clipboardData.getData("text"), opts);
      if (read === null) return;   // si no se lee, se pega como siempre y quedan sus cifras
      e.preventDefault();
      onValue(read);
    },
  };
}
