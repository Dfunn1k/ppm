// Conectar una app (boceto Caso35): la pregunta «¿Dejas que Claude entre a tu PPM?». Llega desde
// /api/oauth/authorize con el pedido de la app en la dirección. Sin sesión, primero Iniciar sesión (o
// la bienvenida) y luego vuelve aquí solo (lib/conectar.ts). Al responder, el navegador vuelve a la app.
import { Link, Navigate, useLocation } from "react-router";

import { type AuthorizeIn, useAuthorizeDecision, useAuthorizeRequest, useMe } from "@/api/hooks";
import { AccessLayout, AccessTitle } from "@/components/AccessLayout";
import { Button, buttonVariants } from "@/components/Button";
import { ErrorAlert, Icon, PrimaryButton, Screen, Spinner } from "@/components/ui";
import { rememberConnect } from "@/lib/conectar";

const FIELDS = ["client_id", "redirect_uri", "response_type", "code_challenge", "code_challenge_method", "state", "resource"] as const;

/** El pedido de la app, tal como vino en la dirección. */
function requestOf(search: string): AuthorizeIn | null {
  const q = new URLSearchParams(search);
  const clientId = q.get("client_id");
  if (!clientId) return null;
  const out: AuthorizeIn = { client_id: clientId };
  for (const k of FIELDS) {
    const v = q.get(k);
    if (v !== null) out[k] = v;
  }
  return out;
}

const CAN = [
  { icon: "visibility", tone: "text-income", title: "Puede ver",
    text: "Tus cuentas y saldos, movimientos, reportes, presupuesto, lo que viene, categorías, etiquetas y personas" },
  { icon: "edit_note", tone: "text-attention", title: "Puede anotar",
    text: "Movimientos nuevos, siempre «Por confirmar». No cuentan en tus saldos hasta que los confirmes tú." },
  { icon: "block", tone: "text-muted-foreground", title: "No puede",
    text: "Confirmar, cambiar ni borrar lo que anotaste tú, cerrar meses ni ver tu contraseña" },
];

export function Conectar() {
  const location = useLocation();
  const me = useMe();
  const body = requestOf(location.search);
  const ready = !!me.data?.configured && body !== null;
  const ask = useAuthorizeRequest(ready ? body : null);
  const decide = useAuthorizeDecision();

  if (me.isPending) return <Spinner />;
  if (!me.data || !me.data.configured) {
    // Primero entrar (o terminar la bienvenida); después se vuelve aquí con el mismo pedido
    rememberConnect(location.search);
    return <Navigate to={me.data ? "/bienvenida/1" : "/entrar"} replace />;
  }

  const answer = (allow: boolean) =>
    decide.mutate({ ...body!, allow }, { onSuccess: (to) => window.location.assign(to) });

  return (
    <AccessLayout>
      <Screen className="lg:min-h-0 lg:max-w-120 lg:py-16">
        <span className="text-label text-muted-foreground">Conectar una app</span>
        {body === null || ask.isError ? (
          <div className="mt-4 flex flex-col gap-4">
            <h1 className="text-title-hero">No se pudo conectar</h1>
            <ErrorAlert>{ask.error?.message ?? "Falta el pedido de la app. Vuelve a agregar el conector desde tu app."}</ErrorAlert>
            <Link to="/inicio" className={buttonVariants({ variant: "secondary" })}>Ir al Inicio</Link>
          </div>
        ) : ask.isPending ? (
          <div aria-busy="true" className="mt-4 flex flex-col gap-3">
            <span role="status" className="sr-only">Cargando</span>
            <div className="h-24 rounded-xl bg-muted" />
            <div className="h-56 rounded-xl bg-muted" />
          </div>
        ) : (
          <>
            <AccessTitle title={`¿Dejas que ${ask.data.app} entre a tu PPM?`} />
            <h1 className="mt-2 text-title-hero lg:hidden">¿Dejas que {ask.data.app} entre a tu PPM?</h1>
            <p className="mt-2 text-muted-foreground lg:mt-0">
              Como {ask.data.name} ({ask.data.email}). {ask.data.app} lo pidió desde {ask.data.host}.
            </p>
            <ul className="mt-5 flex flex-col rounded-xl border border-border bg-card px-4">
              {CAN.map((c) => (
                <li key={c.title} className="flex items-start gap-3 border-b border-border py-3 last:border-b-0">
                  <Icon name={c.icon} size="md" className={c.tone} />
                  <span className="flex flex-col">
                    <span className="font-semibold">{c.title}</span>
                    <span className="text-caption text-muted-foreground">{c.text}</span>
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-caption text-muted-foreground">
              Lo ves y lo desconectas cuando quieras en Mi cuenta › Apps conectadas.
            </p>
            <div className="min-h-6 flex-1" />
            {decide.error && <div className="mb-3"><ErrorAlert>{decide.error.message}</ErrorAlert></div>}
            <PrimaryButton type="button" pending={decide.isPending && decide.variables?.allow} disabled={decide.isPending}
              onClick={() => answer(true)}>
              Permitir
            </PrimaryButton>
            <Button variant="ghost" className="mt-2" disabled={decide.isPending} onClick={() => answer(false)}>
              No permitir
            </Button>
          </>
        )}
      </Screen>
    </AccessLayout>
  );
}
