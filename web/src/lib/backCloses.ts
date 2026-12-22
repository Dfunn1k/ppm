// «Atrás» cierra lo que está abierto encima (auditoría 21-dic): una hoja o el visor de adjuntos. Antes el
// botón o el gesto de atrás del celular te sacaba de la pantalla con la hoja abierta.
//
// Se usa lo que trae el navegador, CloseWatcher: mientras está abierto, atrás de Android y Escape le
// piden cerrarse a él en vez de navegar, sin tocar el historial (Chrome y Edge desde 2024). Donde no
// existe, Escape lo sigue cerrando con su propio manejador (`hasCloseWatcher` le dice si hace falta).
// Probamos antes una entrada «fantasma» en el historial, pero choca con las pantallas que se reemplazan
// desde una hoja (Registrar › Más): atrás volvía a la de antes del reemplazo.
import { useEffect, useRef } from "react";

type Watcher = { onclose: (() => void) | null; destroy: () => void };
type WatcherCtor = new () => Watcher;

const Ctor = (globalThis as { CloseWatcher?: WatcherCtor }).CloseWatcher;

/** El navegador avisa atrás y Escape por CloseWatcher: el manejador propio de Escape sobra. */
export const hasCloseWatcher = typeof Ctor === "function";

export function useBackCloses(open: boolean, onClose: () => void) {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!open || !Ctor) return;
    let watcher: Watcher;
    try { watcher = new Ctor(); } catch { return; }
    watcher.onclose = () => close.current();
    return () => { watcher.onclose = null; watcher.destroy(); };
  }, [open]);
}
