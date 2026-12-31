// Registrar (y los formularios cortos, lib/panel.ts) en escritorio: un panel que entra por la derecha sobre la pantalla en la que estabas,
// como una ficha que se apoya encima del cuaderno sin cerrarlo. Al cerrar vuelves ahí; al guardar,
// a donde Registrar lleva siempre (Movimientos o el movimiento).
import { type ReactNode, useEffect, useRef } from "react";

import { InPanel } from "@/lib/panel";
import { useBack } from "@/lib/transitions";

import { ErrorBoundary } from "./ErrorBoundary";

export function RegisterPanel({ children, label = "Registrar" }: { children: ReactNode; label?: string }) {
  const back = useBack();
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(back);
  close.current = back;

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    // Si el formulario ya enfocó su campo (el monto), se queda ahí; si no, el panel
    if (!panel.current?.contains(document.activeElement)) panel.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      // Una hoja o el visor abiertos dentro del panel se cierran primero (ellos mismos escuchan Esc)
      if (e.key === "Escape" && document.querySelectorAll('[role="dialog"][aria-modal="true"]').length === 1) { e.preventDefault(); close.current(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus(); };
  }, []);

  return (
    <div className="fixed inset-0 z-panel">
      <button type="button" aria-label="Cerrar" tabIndex={-1} onClick={() => close.current()} className="sheet-backdrop absolute inset-0 bg-overlay" />
      <div ref={panel} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}
        className="register-panel pane absolute inset-y-0 right-0 w-120 max-w-full overflow-y-auto border-l border-border bg-background shadow-lg focus:outline-none">
        <InPanel.Provider value><ErrorBoundary>{children}</ErrorBoundary></InPanel.Provider>
      </div>
    </div>
  );
}
