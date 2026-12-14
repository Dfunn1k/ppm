// La hojita de calendario de una fila (boceto Caso39): el día grande y el mes abajo, en lugar del círculo
// de la izquierda cuando lo que importa de la fila es su fecha. Es decorativa: la fecha la dice el texto.
import { MONTHS } from "@/lib/dates";

export function DateTile({ iso }: { iso: string }) {
  const [, m, d] = iso.split("-").map(Number) as [number, number, number];
  return (
    <span aria-hidden="true" className="flex size-avatar flex-none flex-col items-center justify-center rounded-lg bg-muted text-foreground">
      <span className="font-semibold leading-none tabular-nums">{d}</span>
      <span className="text-caption-sm uppercase text-muted-foreground">{MONTHS[m - 1]}</span>
    </span>
  );
}
