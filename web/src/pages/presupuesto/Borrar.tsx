// Borrar el presupuesto: todos los planes, en todos los meses. No toca los movimientos, porque el
// presupuesto es una capa aparte de la billetera (decisión «Borrar en el presupuesto»).
import { useNavigate } from "react-router";

import { useResetBudget } from "@/api/hooks";
import { Button } from "@/components/Button";
import { Sheet } from "@/components/Sheet";
import { ErrorAlert, Icon } from "@/components/ui";

export function ResetSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const reset = useResetBudget();
  const navigate = useNavigate();
  return (
    <Sheet title="Borrar el presupuesto" open={open} onClose={onClose}>
      <div className="flex flex-col gap-3 px-3">
        <p className="text-muted-foreground">Se borran tu tope y cuánto pusiste a cada categoría, en todos los meses.</p>
        <div className="flex items-start gap-2 rounded-md bg-muted p-3 text-caption text-muted-foreground">
          <Icon name="verified_user" size="sm" />
          <span>Tus movimientos, cuentas, categorías y reportes no cambian. Puedes armarlo de nuevo cuando quieras.</span>
        </div>
        {reset.error && <ErrorAlert>{reset.error.message}</ErrorAlert>}
        <Button variant="destructive" pending={reset.isPending} icon="delete" className="mt-1"
          onClick={() => { reset.mutateAsync().then(() => { onClose(); navigate("/presupuesto", { replace: true }); }, () => {}); }}>
          Borrar el presupuesto
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>Cancelar</Button>
      </div>
    </Sheet>
  );
}
