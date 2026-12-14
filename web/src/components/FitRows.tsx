// Las filas de un widget del Inicio (boceto Caso38): se ven solo las que caben enteras en su celda. La
// que no cabe se va a una segunda columna que no se ve (fit-rows en styles.css) y aquí queda inerte:
// no recibe el foco con el teclado ni la lee el lector de pantalla.
import { type ReactNode, useLayoutEffect, useRef } from "react";

import { cn } from "@/lib/utils";

export function FitRows({ className, children }: { className?: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const mark = () => {
      for (const row of Array.from(el.children) as HTMLElement[]) row.inert = row.offsetLeft > 0;
    };
    mark();
    const watch = new ResizeObserver(mark);
    watch.observe(el);
    return () => watch.disconnect();
  });
  return <div ref={box} className={cn("fit-rows", className)}>{children}</div>;
}
