// Arrastrar para ordenar (Tu Inicio con widgets, 2B): se toma de la manija (que no desliza la pantalla,
// touch-action: none) y se suelta sobre otro. Mientras arrastras, la lista ya se ve en su orden nuevo;
// cerca del borde, la pantalla se desplaza sola. Las flechas siguen siendo el camino con teclado.
import { useEffect, useRef, useState, type PointerEvent } from "react";

export type Drag = { from: number; over: number };

export function useDragSort(onDrop: (from: number, to: number) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const current = useRef(drag);
  current.current = drag;
  const y = useRef(0);
  const dragging = drag !== null;

  useEffect(() => {
    if (!dragging) return;
    let frame = 0;
    const tick = () => {
      if (y.current < 96) window.scrollBy(0, -12);
      else if (y.current > window.innerHeight - 120) window.scrollBy(0, 12);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [dragging]);

  function handle(index: number) {
    return {
      onPointerDown: (e: PointerEvent<HTMLElement>) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture?.(e.pointerId);
        y.current = e.clientY;
        setDrag({ from: index, over: index });
      },
      onPointerMove: (e: PointerEvent<HTMLElement>) => {
        const d = current.current;
        if (!d) return;
        y.current = e.clientY;
        const el = document.elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>("[data-sort-index]");
        const over = el ? Number(el.dataset.sortIndex) : d.over;
        if (over !== d.over) setDrag({ ...d, over });
      },
      onPointerUp: () => {
        const d = current.current;
        setDrag(null);
        if (d && d.from !== d.over) onDrop(d.from, d.over);
      },
      onPointerCancel: () => setDrag(null),
    };
  }

  return { drag, handle };
}
