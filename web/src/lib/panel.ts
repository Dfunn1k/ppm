// Qué se abre en el panel de la derecha en la computadora (decisiones «Escritorio», «Editar en la
// computadora» y «Formularios en la computadora»): Registrar, Editar y los formularios cortos de
// crear, cambiar o pagar. Las pantallas largas para revisar (estado de cuenta, extracto, importar,
// repartir) no: van en la columna del detalle, al lado de su lista. Las rutas del panel están en App.tsx.
import { createContext, useContext } from "react";
import { matchPath } from "react-router";

export const PANEL_ROUTES = [
  "/registrar",
  "/registrar/persona/:kind",
  "/registrar/reembolso",
  "/registrar/manual",
  "/registrar/saldo-inicial",
  "/registrar/aviso/:id/:occurrence",
  "/movimientos/:id/editar",
  "/mas/recurrentes/:id/editar",
  "/cuentas/nueva",
  "/cuentas/nueva/banco",
  "/cuentas/nueva/efectivo",
  "/cuentas/nueva/guardo",
  "/cuentas/nueva/tarjeta",
  "/cuentas/nueva/prestamo",
  "/cuentas/:id/editar",
  "/tarjetas/:id/pagar",
  "/tarjetas/:id/cuotas-antes",
  "/prestamos/:id/pagar",
  "/personas/:id/ya-debia",
] as const;

/** Si la dirección (con o sin ?…) se abre en el panel. */
export function opensInPanel(to: string) {
  const path = to.split(/[?#]/)[0]!;
  return PANEL_ROUTES.some((p) => matchPath(p, path));
}

/** true dentro del panel (lo pone RegisterPanel): ahí «cerrar» vuelve a la pantalla de atrás. */
export const InPanel = createContext(false);
export const useInPanel = () => useContext(InPanel);
