// Mi cuenta › Apps conectadas (boceto Caso35): las apps con tarjeta de acceso a tu PPM (Claude, ChatGPT),
// cuándo la usaron, cuánto anotaron, y «Desconectar». Abajo, la dirección y dónde pegarla en cada app
// (boceto Caso37, 2A: una línea por app, con su logo).
import { useState } from "react";

import { type ConnectedApp, useApps, useDisconnectApp, useMe } from "@/api/hooks";
import { appMark, ChatGPTMark, ClaudeMark } from "@/components/AppMark";
import { Avatar } from "@/components/Avatar";
import { Button } from "@/components/Button";
import { BackLink } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { Sheet } from "@/components/Sheet";
import { ErrorAlert, Facts, Icon } from "@/components/ui";
import { copyText } from "@/lib/clipboard";
import { momentParts, momentText } from "@/lib/dates";
import { formatCount } from "@/lib/money";

function connectedText(iso: string, tz: string) {
  const m = momentParts(iso, tz);
  return m.today ? "Conectada hoy" : `Conectada el ${m.day}`;
}

export function AppsConectadas() {
  const tz = useMe().data?.tz ?? "America/Lima";
  const data = useApps();
  const disconnect = useDisconnectApp();
  const [leaving, setLeaving] = useState<ConnectedApp | null>(null);
  const [gone, setGone] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 pb-8">
      <div className="-mx-2.5 flex min-h-control items-center">
        <BackLink to="/mas/cuenta" label="Volver a Mi cuenta" />
      </div>
      <h1 className="mt-4 text-title-hero">Apps conectadas</h1>
      <p className="mt-2 text-muted-foreground">
        Las apps que pueden ver tu PPM. Ninguna puede confirmar, cambiar ni borrar lo tuyo.
      </p>

      {gone && (
        <div role="status" className="mt-4 flex items-start gap-2 rounded-md bg-muted p-3 text-caption">
          <Icon name="check_circle" fill className="text-income" />
          <span>{gone} se desconectó. Lo que ya anotó se queda en tus movimientos.</span>
        </div>
      )}
      {data.isError && <div className="mt-4"><ErrorAlert>{data.error.message}</ErrorAlert></div>}
      {data.isPending && (
        <div aria-busy="true" className="mt-4 flex flex-col gap-3">
          <span role="status" className="sr-only">Cargando</span>
          <div className="h-28 rounded-xl bg-muted" />
          <div className="h-32 rounded-xl bg-muted" />
        </div>
      )}

      {data.data && (
        <>
          {data.data.apps.length === 0 ? (
            !gone && <p className="mt-6 text-muted-foreground">Ninguna todavía.</p>
          ) : (
            <ul aria-label="Apps conectadas" className="mt-4 flex flex-col">
              {data.data.apps.map((a) => (
                <li key={a.id} className="flex flex-col gap-2 border-b border-border py-3">
                  <div className="flex min-h-control items-center gap-3.5">
                    <Avatar kind="account" icon="hub">{appMark(a.name)}</Avatar>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate font-semibold">{a.name}</span>
                      <span className="text-caption text-muted-foreground">{connectedText(a.connected_at, tz)}</span>
                    </span>
                    <Button variant="secondary" size="sm" className="flex-none" aria-label={`Desconectar ${a.name}`}
                      onClick={() => { disconnect.reset(); setLeaving(a); }}>
                      Desconectar
                    </Button>
                  </div>
                  <Facts className="pl-14" items={[
                    ["Último uso", momentText(a.last_used_at, tz)],
                    ["Anotó", `${formatCount(a.moves)} ${a.moves === 1 ? "movimiento" : "movimientos"}`],
                    a.pending > 0 && ["Por confirmar", formatCount(a.pending)],
                  ]} />
                </li>
              ))}
            </ul>
          )}

          <section aria-label="Conectar una app" className="mt-8 flex flex-col gap-2">
            <SectionHeading>Conectar una app</SectionHeading>
            <p className="text-body-sm text-muted-foreground">Pega esta dirección en la app:</p>
            <ul className="flex flex-col gap-2 text-body-sm text-muted-foreground">
              <li className="flex items-start gap-2.5">
                <ClaudeMark className="mt-0.5 size-5 flex-none" />
                <span><b className="font-semibold text-foreground">En Claude:</b> Ajustes › Conectores › Agregar conector.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <ChatGPTMark className="mt-0.5 size-5 flex-none text-foreground" />
                <span><b className="font-semibold text-foreground">En ChatGPT:</b> activa el Modo desarrollador en Ajustes y crea una app con esta dirección.</span>
              </li>
            </ul>
            <div className="flex items-center gap-2 rounded-md bg-muted py-1 pr-1 pl-3">
              <code className="min-w-0 flex-1 font-mono text-caption break-all">{data.data.connector_url}</code>
              <Button variant="ghost" size="sm" start={copied ? "check" : "content_copy"} className="flex-none no-underline"
                onClick={async () => setCopied(await copyText(data.data.connector_url))}>
                {copied ? "Copiado" : "Copiar"}
              </Button>
            </div>
            <span role="status" className="sr-only">{copied ? "Dirección copiada" : ""}</span>
          </section>
        </>
      )}

      <Sheet title={`¿Desconectar ${leaving?.name ?? ""}?`} open={leaving !== null} onClose={() => setLeaving(null)}>
        <div className="flex flex-col gap-4 px-3">
          <p className="text-muted-foreground">
            {leaving?.name} ya no podrá ver ni anotar en tu PPM. Lo que anotó se queda, y lo que está por confirmar
            sigue esperando tu OK.
          </p>
          {disconnect.error && <ErrorAlert>{disconnect.error.message}</ErrorAlert>}
          <Button variant="destructive" icon="link_off" pending={disconnect.isPending}
            onClick={() => leaving && disconnect.mutate(leaving.id, {
              onSuccess: () => { setGone(leaving.name); setLeaving(null); },
            })}>
            Desconectar
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setLeaving(null)}>Cancelar</Button>
        </div>
      </Sheet>
    </main>
  );
}
