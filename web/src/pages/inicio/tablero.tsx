// El tablero del Inicio (boceto Caso38, parte 2): la misma cuadrícula para mirar y para editar. En Editar
// cada widget muestra su × y su esquina; se arrastra entero y los demás se deslizan a su lugar nuevo con un
// resorte corto (Motion). La esquina se estira para cambiar el tamaño, o se toca para abrir su menú (el
// camino del teclado y del lector). En el celular, mantener presionado un widget entra a Editar y lo toma.
// Con teclado: Tab llega a cada widget, Espacio lo toma, las flechas lo mueven y Espacio lo suelta.
import {
  type Announcements, closestCenter, type CollisionDetection, DndContext, type DragEndEvent, DragOverlay,
  type DragOverEvent, type DragStartEvent, KeyboardSensor, MeasuringStrategy, MouseSensor, pointerWithin, TouchSensor,
  useSensor, useSensors,
} from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable } from "@dnd-kit/sortable";
import { AnimatePresence, motion, MotionConfig, useReducedMotion } from "motion/react";
import { type PointerEvent, type ReactNode, type RefObject, useLayoutEffect, useRef, useState } from "react";

import { Icon } from "@/components/ui";
import { letSwap, type Size, SIZE_NAME, type Swap, TILE, type Widget, widgetKey, WIDGETS } from "@/lib/homeLayout";
import { cn } from "@/lib/utils";

/** El resorte de todo el tablero: corto y casi sin rebote (unos 220 ms). */
const SPRING = { type: "spring", duration: 0.22, bounce: 0.15 } as const;

/** Cuántas celdas ocupa cada tamaño con `cols` celdas por fila (lo mismo que tile-s… en styles.css). */
export function footprint(size: Size, cols: number): [number, number] {
  const c = (n: number) => Math.min(n, cols);
  if (size === "s") return [1, 1];
  if (size === "m") return [c(2), 1];
  if (size === "l") return [c(2), 2];
  return [cols >= 4 ? 4 : cols, 2];
}

/** El tamaño que ofrece el widget más cercano a `want` celdas (ancho, alto); en un empate, el que tiene. */
export function nearestSize(sizes: readonly Size[], current: Size, want: [number, number], cols: number): Size {
  const far = (s: Size) => {
    const [w, h] = footprint(s, cols);
    return Math.abs(w - want[0]) + Math.abs(h - want[1]);
  };
  const best = Math.min(...sizes.map(far));
  return far(current) === best ? current : sizes.find((s) => far(s) === best)!;
}

/** Las medidas de la cuadrícula: celdas por fila, ancho y alto de una celda y el espacio entre ellas. */
function metrics(grid: HTMLElement) {
  const st = getComputedStyle(grid);
  const cols = st.gridTemplateColumns.split(" ").length;
  const gap = parseFloat(st.columnGap) || 0;
  const colW = (grid.clientWidth - gap * (cols - 1)) / cols;
  const rowH = parseFloat(st.gridAutoRows) || colW;
  return { cols, gap, colW, rowH };
}

// Con el dedo o el mouse, cuenta dónde está el puntero; con el teclado, el centro más cercano
const collide: CollisionDetection = (args) => (args.pointerCoordinates ? pointerWithin(args) : closestCenter(args));

type Props = {
  layout: Widget[];
  editing: boolean;
  /** Si tiene algo que mostrar: fuera de Editar, los que no tienen nada no ocupan lugar. */
  has: (w: Widget) => boolean;
  body: (w: Widget, size: Size) => ReactNode;
  nameOf: (w: Widget) => string;
  onEnterEdit: () => void;
  onSave: (next: Widget[]) => void;
  onRemove: (w: Widget) => void;
  onMenu: (w: Widget) => void;
};

export function Board({ layout, editing, has, body, nameOf, onEnterEdit, onSave, onRemove, onMenu }: Props) {
  const reduce = useReducedMotion();
  const grid = useRef<HTMLDivElement>(null);
  const [order, setOrder] = useState<Widget[] | null>(null);              // el orden mientras arrastras
  const [resizing, setResizing] = useState<{ key: string; size: Size } | null>(null);
  const [active, setActive] = useState<string | null>(null);
  // Al entrar a Editar manteniendo presionado, arriba aparece la barra y todo baja: la página se
  // desplaza lo mismo, para que el widget no se corra bajo el dedo (lo que alcance a desplazarse)
  const anchor = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (!editing || anchor.current === null || !grid.current) return;
    const moved = grid.current.getBoundingClientRect().top - anchor.current;
    anchor.current = null;
    if (moved) window.scrollBy(0, moved);
  }, [editing]);
  // Los últimos cambios de lugar, para que no reboten sin fin (ver letSwap)
  const swaps = useRef<Swap[]>([]);
  const items = (order ?? layout).map((w) => (resizing && widgetKey(w) === resizing.key ? { ...w, size: resizing.size } : w));
  const shown = editing ? items : items.filter(has);
  const ids = shown.map(widgetKey);
  const byKey = (k: string | number) => items.find((w) => widgetKey(w) === k);
  const place = (k: string | number) => ids.indexOf(String(k)) + 1;

  // Fuera de Editar, solo el dedo (mantener presionado medio segundo); en Editar, también el mouse y el teclado
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: editing ? 200 : 500, tolerance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const start = ({ active: a }: DragStartEvent) => {
    if (!editing) {
      anchor.current = grid.current?.getBoundingClientRect().top ?? null;
      onEnterEdit();
    }
    swaps.current = [];
    setActive(String(a.id));
    setOrder(layout);
    navigator.vibrate?.(10);
  };
  const over = ({ active: a, over: o, delta }: DragOverEvent) => {
    if (!o || o.id === a.id) return;
    const l = order ?? layout;
    const from = l.findIndex((w) => widgetKey(w) === a.id);
    const to = l.findIndex((w) => widgetKey(w) === o.id);
    if (from < 0 || to < 0) return;
    const next = arrayMove(l, from, to);
    const history = letSwap(swaps.current, l.map(widgetKey).join(), next.map(widgetKey).join(), performance.now(), delta.x, delta.y);
    if (!history) return;
    swaps.current = history;
    setOrder(next);
  };
  const end = (_e: DragEndEvent) => {
    if (order && order.some((w, i) => widgetKey(w) !== widgetKey(layout[i]!))) onSave(order);
    setOrder(null);
    setActive(null);
  };
  const cancel = () => {
    swaps.current = [];
    setOrder(null);
    setActive(null);
  };

  const announcements: Announcements = {
    onDragStart: ({ active: a }) => `Tomaste ${nameOf(byKey(a.id)!)}, lugar ${place(a.id)} de ${ids.length}.`,
    // Sobre su propio lugar no dice nada: ya lo dijo al tomarlo
    onDragOver: ({ active: a, over: o }) => (o && o.id !== a.id ? `${nameOf(byKey(a.id)!)}, lugar ${place(o.id)} de ${ids.length}.` : undefined),
    onDragEnd: ({ active: a, over: o }) => `Soltaste ${nameOf(byKey(a.id)!)} en el lugar ${place(o?.id ?? a.id)} de ${ids.length}.`,
    onDragCancel: ({ active: a }) => `Cancelaste. ${nameOf(byKey(a.id)!)} volvió a su lugar.`,
  };
  const dragged = active ? byKey(active) : undefined;

  return (
    <MotionConfig reducedMotion="user" transition={SPRING}>
      <DndContext sensors={sensors} collisionDetection={collide} onDragStart={start} onDragOver={over} onDragEnd={end}
        onDragCancel={cancel} measuring={{ droppable: { strategy: MeasuringStrategy.Always } }}
        accessibility={{
          announcements,
          screenReaderInstructions: { draggable: "Para mover un widget: Espacio lo toma, las flechas lo mueven y Espacio lo suelta. Esc cancela." },
        }}>
        <SortableContext items={ids} strategy={() => null}>
          <div className="@container">
            <div ref={grid} data-board role={editing ? "list" : undefined} aria-label={editing ? "Tus widgets" : undefined} className="tile-grid">
              <AnimatePresence initial={false}>
                {shown.map((w, i) => (
                  <Tile key={widgetKey(w)} w={w} editing={editing} label={`${nameOf(w)}, lugar ${i + 1} de ${shown.length}`}
                    name={nameOf(w)} grid={grid} resizing={resizing?.key === widgetKey(w)}
                    onResize={(size) => setResizing(size ? { key: widgetKey(w), size } : null)}
                    onResized={(size) => {
                      setResizing(null);
                      if (size !== w.size) onSave(layout.map((x) => (widgetKey(x) === widgetKey(w) ? { ...x, size } : x)));
                    }}
                    onRemove={() => onRemove(w)} onMenu={() => onMenu(w)}>
                    {body(w, w.size)}
                  </Tile>
                ))}
              </AnimatePresence>
            </div>
          </div>
        </SortableContext>
        {/* El que llevas: una copia levantada, con sombra; en su lugar queda el espacio marcado */}
        <DragOverlay dropAnimation={reduce ? null : { duration: 220, easing: "cubic-bezier(0.2, 0.9, 0.3, 1.1)" }}>
          {dragged && (
            <div className="flex h-full scale-103 flex-col rounded-xl shadow-lg">
              <div inert className="flex min-h-0 flex-1 flex-col">{body(dragged, dragged.size)}</div>
            </div>
          )}
        </DragOverlay>
      </DndContext>
    </MotionConfig>
  );
}

function Tile({ w, editing, label, name, grid, resizing, onResize, onResized, onRemove, onMenu, children }: {
  w: Widget; editing: boolean; label: string; name: string; grid: RefObject<HTMLDivElement | null>; resizing: boolean;
  onResize: (size: Size | null) => void; onResized: (size: Size) => void; onRemove: () => void; onMenu: () => void;
  children: ReactNode;
}) {
  const key = widgetKey(w);
  const { setNodeRef, setActivatorNodeRef, listeners, attributes, isDragging } = useSortable({
    id: key, attributes: { roleDescription: "widget que se mueve" },
  });
  const touch = useRef(false);
  return (
    <motion.div ref={setNodeRef} layout data-widget={key} role={editing ? "listitem" : undefined}
      initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.85 }}
      className={cn("relative flex min-h-0 min-w-0 flex-col", TILE[w.size], !editing && "no-callout")}
      // Fuera de Editar, mantener presionado con el dedo entra a Editar y lo toma (sin el menú del enlace)
      onTouchStart={editing ? undefined : (e) => { touch.current = true; listeners?.onTouchStart?.(e); }}
      onContextMenu={editing ? undefined : (e) => { if (touch.current) e.preventDefault(); touch.current = false; }}>
      {isDragging
        ? <div className="flex-1 rounded-xl border-2 border-dashed border-ring bg-muted" />
        : <div inert={editing} className="flex min-h-0 flex-1 flex-col">{children}</div>}
      {editing && !isDragging && (
        <>
          {/* Todo el widget se toma para arrastrarlo; con el teclado es este botón */}
          <button ref={setActivatorNodeRef} type="button" aria-label={label} data-tool="grab" {...attributes} {...listeners}
            className={cn("absolute inset-0 cursor-grab touch-manipulation rounded-xl ring-ring active:cursor-grabbing",
              resizing && "ring-2")} />
          <button type="button" aria-label={`Quitar ${name}`} onClick={onRemove}
            className="hit-area absolute -top-2 -left-2 grid size-7 place-items-center rounded-full border border-border bg-card shadow-sm">
            <Icon name="close" size="sm" />
          </button>
          <Corner w={w} name={name} grid={grid} onResize={onResize} onResized={onResized} onMenu={onMenu} />
        </>
      )}
    </motion.div>
  );
}

/** La esquina: se estira para cambiar el tamaño (salta al más cercano que ofrece el widget) o se toca
 *  para abrir el menú del widget. */
function Corner({ w, name, grid, onResize, onResized, onMenu }: {
  w: Widget; name: string; grid: RefObject<HTMLDivElement | null>;
  onResize: (size: Size | null) => void; onResized: (size: Size) => void; onMenu: () => void;
}) {
  const from = useRef<{ x: number; y: number; w: number; h: number } | null>(null);
  const stretched = useRef(false);                                 // el clic que llega al soltar no abre el menú
  const [size, setSize] = useState<Size | null>(null);
  const sizes = WIDGETS[w.id].sizes;
  const move = (e: PointerEvent<HTMLButtonElement>) => {
    const f = from.current;
    if (!f || !grid.current) return;
    const dx = e.clientX - f.x;
    const dy = e.clientY - f.y;
    if (size === null && Math.hypot(dx, dy) < 8) return;          // un toque no es estirar
    const m = metrics(grid.current);
    const want: [number, number] = [
      Math.min(Math.max(Math.round((f.w + dx + m.gap) / (m.colW + m.gap)), 1), m.cols),
      Math.min(Math.max(Math.round((f.h + dy + m.gap) / (m.rowH + m.gap)), 1), 2),
    ];
    const next = nearestSize(sizes, w.size, want, m.cols);
    stretched.current = true;
    if (next !== size) {
      setSize(next);
      onResize(next);
    }
  };
  const stop = (commit: boolean) => {
    from.current = null;
    if (size !== null) {
      if (commit) onResized(size); else onResize(null);
    }
    setSize(null);
  };
  return (
    <>
      <button type="button" aria-label={`Tamaño y más de ${name}`} aria-haspopup="dialog" data-tool="corner"
        className="hit-area absolute -right-2 -bottom-2 grid size-7 touch-none place-items-center rounded-full border border-border bg-card shadow-sm"
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          const box = e.currentTarget.parentElement!.getBoundingClientRect();
          from.current = { x: e.clientX, y: e.clientY, w: box.width, h: box.height };
        }}
        onPointerMove={move}
        onPointerUp={() => stop(true)}
        onPointerCancel={() => stop(false)}
        onKeyDown={(e) => { if (e.key === "Escape" && size !== null) stop(false); }}
        onClick={() => {
          if (stretched.current) stretched.current = false;
          else onMenu();
        }}>
        <Icon name="open_in_full" size="sm" />
      </button>
      {size !== null && (
        <span aria-live="polite" className="absolute right-6 -bottom-3 z-raised flex items-center gap-1 rounded-full bg-primary px-2.5 py-1 text-caption font-semibold text-primary-foreground shadow-sm">
          <Icon name="open_in_full" size="sm" />{SIZE_NAME[size]}
        </span>
      )}
    </>
  );
}
