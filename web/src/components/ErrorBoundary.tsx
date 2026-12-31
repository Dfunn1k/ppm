// Si una pantalla falla al dibujarse, React quita todo y queda la página en blanco. Este borde lo atrapa:
// en su lugar dice qué pasó y cómo seguir. Como el fusible de un cuarto: se va la luz ahí, no en toda la
// casa. Va en tres sitios: alrededor de toda la app, dentro del marco (el riel sigue) y en el panel de
// Registrar (la pantalla de atrás sigue). Al ir a otra pantalla se vuelve a intentar solo.
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Link, useLocation } from "react-router";

import { Button, buttonVariants } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { cn } from "@/lib/utils";

/** Cada pantalla es un archivo aparte: si no llegó (sin conexión, o PPM se actualizó y ese archivo ya no
 *  está), el navegador falla con uno de estos mensajes (Chrome, Firefox y Safari). */
export function isLoadError(error: unknown): boolean {
  return error instanceof Error
    && /dynamically imported module|importing a module script failed|unable to preload css/i.test(error.message);
}

export function ErrorScreen({ error, reload = () => window.location.reload() }: { error: unknown; reload?: () => void }) {
  const home = useLocation().pathname === "/inicio";
  const load = isLoadError(error);
  return (
    <main role="alert" className="mx-auto flex min-h-dvh w-full max-w-md flex-col items-center justify-center gap-3 px-6 py-10 text-center">
      <span className="grid size-16 place-items-center rounded-full bg-muted"><Icon name="error" size="lg" /></span>
      <h1 className="text-title-2 font-bold">{load ? "No se pudo abrir esta pantalla" : "Esta pantalla falló"}</h1>
      <p className="text-muted-foreground">
        {load
          ? "Puede ser la conexión, o que PPM se acaba de actualizar. Vuelve a cargar para seguir."
          : "Lo que ya guardaste sigue en PPM. Vuelve a cargar; si se repite, abre otra pantalla."}
      </p>
      <Button className="mt-3" icon="sync" onClick={reload}>Volver a cargar</Button>
      {!home && <Link to="/inicio" className={cn(buttonVariants({ variant: "secondary" }), "w-full")}>Ir al Inicio</Link>}
    </main>
  );
}

type Props = { path: string; children: ReactNode };

/** `path` es la pantalla en la que estás: cuando cambia, se borra el error y se dibuja de nuevo. */
class Boundary extends Component<Props, { error: unknown }> {
  override state = { error: null as unknown };

  static getDerivedStateFromError(error: unknown) {
    return { error: error ?? new Error("Error sin detalle") };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("Una pantalla de PPM falló", error, info.componentStack);
  }

  override componentDidUpdate(before: Props) {
    if (this.state.error !== null && before.path !== this.props.path) this.setState({ error: null });
  }

  override render() {
    return this.state.error === null ? this.props.children : <ErrorScreen error={this.state.error} />;
  }
}

export function ErrorBoundary({ children }: { children: ReactNode }) {
  return <Boundary path={useLocation().pathname}>{children}</Boundary>;
}
