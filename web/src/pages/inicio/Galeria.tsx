// «Agregar al Inicio» como galería (boceto Caso33, 1A): un buscador, las pastillas de los pasillos y cada
// widget con su vista previa chica, con tus datos. Tocas + y eliges el tamaño (si tiene más de uno),
// con la vista previa en ese tamaño; los que ya tienes dicen «Ya está».
import { type ReactNode, useState } from "react";

import { Button, IconButton } from "@/components/Button";
import { Chip, FilterChip } from "@/components/Chip";
import { SearchField } from "@/components/SearchField";
import { Sheet } from "@/components/Sheet";
import { Icon } from "@/components/ui";
import { type Aisle, AISLES, SIZE_NAME, type Size, type Widget, type WidgetId, WIDGETS } from "@/lib/homeLayout";

/** El tamaño con que se ofrece primero: mediano si lo tiene. */
export const firstSize = (id: WidgetId): Size => (WIDGETS[id].sizes.includes("m") ? "m" : WIDGETS[id].sizes[0]!);

/** «Préstamos» encuentra «Mis préstamos» y «prestamos» también. */
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export function Gallery({ open, onClose, layout, has, preview, onAdd }: {
  open: boolean; onClose: () => void; layout: Widget[];
  /** Si el widget tiene algo que mostrar ahora (sin nada, la vista previa lo dice). */
  has: (id: WidgetId) => boolean;
  /** El widget dibujado en ese tamaño. */
  preview: (id: WidgetId, size: Size) => ReactNode;
  onAdd: (id: WidgetId, size: Size) => void;
}) {
  const [query, setQuery] = useState("");
  const [aisle, setAisle] = useState<Aisle | null>(null);
  const [picking, setPicking] = useState<{ id: WidgetId; size: Size } | null>(null);
  const shown = new Set(layout.map((w) => w.id));
  const q = plain(query.trim());
  const ids = (Object.keys(WIDGETS) as WidgetId[]).filter((id) =>
    (!aisle || WIDGETS[id].aisle === aisle) && (!q || plain(`${WIDGETS[id].name} ${WIDGETS[id].blurb}`).includes(q)));
  // Se vuelve a abrir limpia: sin la búsqueda ni el pasillo de la vez anterior
  const close = () => { setPicking(null); setQuery(""); setAisle(null); onClose(); };
  const add = (id: WidgetId, size: Size) => { onAdd(id, size); close(); };
  const ask = (id: WidgetId) => (WIDGETS[id].sizes.length === 1 ? add(id, WIDGETS[id].sizes[0]!) : setPicking({ id, size: firstSize(id) }));

  if (picking) {
    const meta = WIDGETS[picking.id];
    return (
      <Sheet title={meta.name} open={open} onClose={close}>
        <div className="flex flex-col gap-3">
          <Button variant="ghost" start="arrow_back" className="self-start" onClick={() => setPicking(null)}>Volver a la galería</Button>
          <p className="text-caption text-muted-foreground">{meta.blurb}.</p>
          <div role="radiogroup" aria-label={`Tamaño de ${meta.name}`} className="flex flex-wrap gap-2">
            {meta.sizes.map((s) => (
              <FilterChip key={s} radio pressed={picking.size === s} onClick={() => setPicking({ ...picking, size: s })}>{SIZE_NAME[s]}</FilterChip>
            ))}
          </div>
          {/* La vista previa en el tamaño elegido: el chico, en media fila */}
          <div inert aria-hidden="true" className="grid grid-cols-2 gap-3">
            <div className={picking.size === "s" ? "col-span-1 flex flex-col" : "col-span-2 flex flex-col"}>
              {has(picking.id) ? preview(picking.id, picking.size)
                : <span className="rounded-xl border border-dashed border-border p-4 text-caption text-muted-foreground">Ahora no tiene nada que mostrar: aparece cuando haya.</span>}
            </div>
          </div>
          <Button onClick={() => add(picking.id, picking.size)}>Agregar al Inicio</Button>
        </div>
      </Sheet>
    );
  }

  return (
    <Sheet title="Agregar al Inicio" open={open} onClose={close}>
      <div className="flex flex-col gap-3">
        <SearchField label="Buscar un widget" value={query} onChange={(e) => setQuery(e.target.value)} />
        <div role="radiogroup" aria-label="Pasillo" className="flex flex-wrap gap-2">
          <FilterChip radio pressed={aisle === null} onClick={() => setAisle(null)}>Todos</FilterChip>
          {(Object.keys(AISLES) as Aisle[]).map((a) => (
            <FilterChip key={a} radio pressed={aisle === a} onClick={() => setAisle(a)}>{AISLES[a]}</FilterChip>
          ))}
        </div>
        {ids.length === 0 && <p className="py-3 text-caption text-muted-foreground">No hay un widget con «{query.trim()}».</p>}
        {(Object.keys(AISLES) as Aisle[]).map((a) => {
          const here = ids.filter((id) => WIDGETS[id].aisle === a);
          if (here.length === 0) return null;
          return (
            <section key={a} aria-label={AISLES[a]} className="flex flex-col gap-2">
              <h3 className="text-label text-muted-foreground">{AISLES[a]}</h3>
              <ul className="flex flex-col gap-2">
                {here.map((id) => (
                  <li key={id} className="flex items-center gap-3 rounded-lg border border-border p-2">
                    <Thumb>{has(id) ? preview(id, firstSize(id)) : <Icon name={WIDGETS[id].icon} size="lg" className="m-auto text-muted-foreground" />}</Thumb>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="font-semibold">{WIDGETS[id].name}</span>
                      <span className="text-caption text-muted-foreground">{WIDGETS[id].blurb}</span>
                    </span>
                    {shown.has(id)
                      ? <Chip tone="muted" icon="check">Ya está</Chip>
                      : <IconButton icon="add" label={`Agregar ${WIDGETS[id].name}`} data-add={id} onClick={() => ask(id)} />}
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
    </Sheet>
  );
}

/** La vista previa chica: el widget de verdad a la mitad de su tamaño, sin poder tocarlo. */
function Thumb({ children }: { children: ReactNode }) {
  return (
    <span inert aria-hidden="true" className="flex h-20 w-28 flex-none overflow-hidden rounded-md bg-background">
      <span className="flex w-56 flex-none origin-top-left scale-50 flex-col">{children}</span>
    </span>
  );
}
