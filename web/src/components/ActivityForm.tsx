// Escribir o cambiar un recordatorio (va en la hoja de components/Pending.tsx, que lo carga al abrirla).
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { type Activity, type ActivityTarget, useDeleteActivity, useSaveActivity } from "@/api/hooks";
import { todayISO } from "@/lib/dates";

import { Button } from "./Button";
import { DateField, addDays } from "./DateSheet";
import { ErrorAlert, Icon, LineField } from "./ui";

const activitySchema = z.object({
  summary: z.string().trim().min(1, { error: "Escribe qué tienes que hacer" }).max(200, { error: "Usa 200 caracteres o menos" }),
  date: z.string(),
});

export function ActivityForm({ activity, target, onDone }: { activity?: Activity; target?: ActivityTarget; onDone: () => void }) {
  const form = useForm({
    resolver: zodResolver(activitySchema),
    defaultValues: { summary: activity?.summary ?? "", date: activity?.date ?? todayISO() },
  });
  const save = useSaveActivity();
  const remove = useDeleteActivity();
  const date = form.watch("date");
  return (
    <form noValidate onSubmit={form.handleSubmit((v) => save.mutate({ id: activity?.id, ...v, target }, { onSuccess: onDone }))}
      className="mx-3 flex flex-col gap-4">
      <LineField label="Qué tienes que hacer" autoFocus={!activity} placeholder="Llamar a Damaris por la cuota"
        error={form.formState.errors.summary?.message} {...form.register("summary")} />
      <DateField label="Para cuándo" value={date} onChange={(d) => form.setValue("date", d)}
        shortcuts={[{ label: "Hoy", value: todayISO() }, { label: "Mañana", value: addDays(1) }, { label: "En una semana", value: addDays(7) }]} />
      {(save.error ?? remove.error) && <ErrorAlert>{(save.error ?? remove.error)!.message}</ErrorAlert>}
      <Button type="submit" pending={save.isPending}>{activity ? "Guardar" : "Agregar recordatorio"}</Button>
      {activity && (
        <button type="button" disabled={remove.isPending} onClick={() => remove.mutate(activity.id, { onSuccess: onDone })}
          className="flex min-h-control items-center justify-center gap-1.5 rounded-md text-body-sm font-semibold text-destructive hover:bg-destructive-soft">
          <Icon name="delete" />Borrar el recordatorio
        </button>
      )}
    </form>
  );
}
