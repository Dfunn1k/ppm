// X6 · Mi cuenta: Google (vincular o desvincular), cambiar o crear la contraseña, cerrar sesión en
// todos lados, eliminar la cuenta y cerrar sesión. Nadie se queda sin llave: sin contraseña, Google no se desvincula.
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router";
import { z } from "zod";

import { ApiError, useApps, useChangePassword, useGoogleUnlink, useLogout, useLogoutAll, useMe, useProviders } from "@/api/hooks";
import { GoogleMark, googleStart } from "@/components/GoogleButton";
import { Sheet } from "@/components/Sheet";
import { BackLink } from "@/components/PageHeader";
import { ErrorAlert, Facts, Icon, PasswordField, PrimaryButton } from "@/components/ui";
import { momentParts } from "@/lib/dates";
import { capitalize, listText } from "@/lib/utils";
import { CURRENCY_NAME } from "@/lib/money";
import { Button } from "@/components/Button";

const next = z.string().min(8, { error: "Usa al menos 8 caracteres" }).max(128, { error: "Usa 128 caracteres o menos" });
const schema = z.object({ current: z.string().min(1, { error: "Escribe tu contraseña actual" }), next });
const createSchema = z.object({ current: z.string(), next });   // creó la cuenta con Google: no hay «actual»

/** Lo que Mi cuenta dice al volver de Google (?google=…): [es un error, texto]. */
function googleNews(code: string | null): [boolean, string] | null {
  switch (code) {
    case "vinculado": return [false, "Listo: ya puedes entrar con Google."];
    case "en-uso": return [true, "Esa cuenta de Google ya entra a otra cuenta de PPM. Elige otra."];
    case "cancelado": return [true, "No se completó la vinculación con Google."];
    case "fallo": return [true, "No se pudo vincular con Google. Intenta otra vez."];
    default: return null;
  }
}

function Row({ icon, title, hint, onClick, disabled }: { icon: string; title: string; hint: string; onClick?: () => void; disabled?: boolean }) {
  const body = (
    <>
      <Icon name={icon} size="md" className="w-9 text-center text-muted-foreground" />
      <span className="flex flex-1 flex-col">
        <span className="font-semibold">{title}</span>
        <span className="text-caption text-muted-foreground">{hint}</span>
      </span>
    </>
  );
  return disabled
    ? <div aria-disabled="true" className="flex min-h-row items-center gap-3.5 border-b border-border text-muted-foreground">{body}</div>
    : <button type="button" onClick={onClick} className="flex min-h-row items-center gap-3.5 border-b border-border text-left">{body}</button>;
}

export function MiCuenta() {
  const navigate = useNavigate();
  const me = useMe().data;
  const logout = useLogout();
  const logoutAll = useLogoutAll();
  const unlink = useGoogleUnlink();
  const google = useProviders().data?.google;
  const apps = useApps().data?.apps;
  const news = googleNews(useSearchParams()[0].get("google"));
  const [sheet, setSheet] = useState<null | "password" | "everywhere">(null);
  const [done, setDone] = useState<null | string>(null);
  if (!me) return null;
  const only = apps?.length === 1 ? apps[0] : undefined;
  const since = only && momentParts(only.connected_at, me.tz);
  const appsHint = !apps ? "Claude, ChatGPT y otras apps que ven tu PPM"
    : apps.length === 0 ? "Ninguna todavía"
    : only && since ? `${only.name}, ${since.today ? "desde hoy" : `desde el ${since.day}`}`
    : listText(apps.map((a) => a.name));
  const currencies = me.currencies.map((c) => CURRENCY_NAME[c] ?? c).join(" y ");

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-6 pt-4 pb-8">
      <div className="-mx-2.5 flex min-h-control items-center justify-between">
        <BackLink to="/mas" label="Volver a Más" />
      </div>
      <span className="mt-6 hidden text-label text-muted-foreground lg:block">Mi cuenta</span>
      <h1 className="mt-6 text-title-hero lg:mt-1">{me.name}</h1>
      <Facts className="mt-2" items={[["Correo", me.email], ["Monedas", capitalize(currencies)]]} />
      {(done ?? (news && !news[0] ? news[1] : null)) && (
        <div role="status" className="mt-4 flex items-start gap-2 rounded-md bg-muted p-3 text-caption">
          <Icon name="check_circle" fill className="text-income" /><span>{done ?? news?.[1]}</span>
        </div>
      )}
      {news?.[0] && !done && <div className="mt-4"><ErrorAlert>{news[1]}</ErrorAlert></div>}
      {unlink.error && <div className="mt-4"><ErrorAlert>{unlink.error.message}</ErrorAlert></div>}

      {/* En la computadora, dos tarjetas lado a lado: cómo entras y tus datos */}
      <div className="mt-6 flex flex-col lg:mt-8 lg:grid lg:grid-cols-2 lg:items-start lg:gap-6">
      <section aria-label="Cómo entras" className="flex flex-col lg:gap-2">
        <span className="hidden text-label text-muted-foreground lg:block">Cómo entras</span>
        <div className="flex flex-col lg:rounded-xl lg:border lg:border-border lg:bg-card lg:px-5 lg:[&>*:last-child]:border-b-0">
        {me.google_email ? (
          <div className="flex min-h-row items-center gap-3.5 border-b border-border py-2">
            <span className="grid w-9 place-items-center"><GoogleMark /></span>
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="font-semibold">Google</span>
              <span className="text-caption break-words text-muted-foreground">
                Entras con {me.google_email}
                {!me.has_password && <span className="block">Para desvincularla, primero crea una contraseña</span>}
              </span>
            </span>
            {me.has_password && (
              <button type="button" disabled={unlink.isPending} onClick={() => unlink.mutate()} aria-label="Desvincular Google"
                className="h-9 flex-none rounded-full border border-border px-3 text-caption font-semibold disabled:opacity-60">
                Desvincular
              </button>
            )}
          </div>
        ) : google && (
          <a href={googleStart("link")} className="flex min-h-row items-center gap-3.5 border-b border-border py-2">
            <span className="grid w-9 place-items-center"><GoogleMark /></span>
            <span className="flex flex-1 flex-col">
              <span className="font-semibold">Vincular con Google</span>
              <span className="text-caption text-muted-foreground">Para entrar con un toque, sin escribir tu contraseña</span>
            </span>
            <Icon name="chevron_right" size="md" className="text-muted-foreground" />
          </a>
        )}
        {me.has_password
          ? <Row icon="key" title="Cambiar contraseña" hint="Cierra tus otras sesiones y desconecta las apps" onClick={() => setSheet("password")} />
          : <Row icon="key" title="Crear contraseña" hint="Para entrar también con tu correo, sin Google" onClick={() => setSheet("password")} />}
        <Row icon="devices" title="Cerrar sesión en todos lados" hint="También desconecta las apps" onClick={() => setSheet("everywhere")} />
        <Link to="/mas/cuenta/apps" className="flex min-h-row items-center gap-3.5 border-b border-border">
          <Icon name="hub" size="md" className="w-9 text-center text-muted-foreground" />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="font-semibold">Apps conectadas</span>
            <span className="truncate text-caption text-muted-foreground">{appsHint}</span>
          </span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
        </div>
      </section>
      <section aria-label="Tus datos" className="flex flex-col lg:gap-2">
        <span className="hidden text-label text-muted-foreground lg:block">Tus datos</span>
        <div className="flex flex-col lg:rounded-xl lg:border lg:border-border lg:bg-card lg:px-5 lg:[&>*:last-child]:border-b-0">
        <Link to="/mas/cuenta/exportar" className="flex min-h-row items-center gap-3.5 border-b border-border">
          <Icon name="download" size="md" className="w-9 text-center text-muted-foreground" />
          <span className="flex flex-1 flex-col">
            <span className="font-semibold">Exportar mis datos</span>
            <span className="text-caption text-muted-foreground">Un ZIP con todo: para Excel y de respaldo</span>
          </span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
        <Link to="/mas/cuenta/eliminar" className="flex min-h-row items-center gap-3.5 border-b border-border text-destructive">
          <Icon name="person_remove" size="md" className="w-9 text-center" />
          <span className="flex flex-1 flex-col">
            <span className="font-semibold">Eliminar mi cuenta</span>
            <span className="text-caption text-muted-foreground">Borra tu cuenta y todo lo que registraste</span>
          </span>
          <Icon name="chevron_right" size="md" className="text-muted-foreground" />
        </Link>
        </div>
      </section>
      </div>
      {!me.google_email && google && (
        <span className="mt-3 text-caption text-muted-foreground">
          Puede ser una cuenta de Google con otro correo; PPM solo guarda con cuál entras, nunca tu contraseña de Google.
        </span>
      )}

      <div className="min-h-8 flex-1" />
      {logout.error && <ErrorAlert>{logout.error.message}</ErrorAlert>}
      <Button variant="secondary" start="logout" pending={logout.isPending} className="lg:w-72 lg:self-start"
        onClick={() => logout.mutate(undefined, { onSuccess: () => navigate("/entrar", { replace: true }) })}>
        Cerrar sesión
      </Button>

      <PasswordSheet open={sheet === "password"} create={!me.has_password} onClose={() => setSheet(null)}
        onDone={() => {
          const off = apps && apps.length > 0 ? " Las apps conectadas se desconectaron." : "";
          setDone(me.has_password ? `Contraseña cambiada. Tus otras sesiones se cerraron.${off}` : `Contraseña creada. Ya puedes entrar también con tu correo.${off}`);
          setSheet(null);
        }} />
      <Sheet title="¿Cerrar sesión en todos lados?" open={sheet === "everywhere"} onClose={() => setSheet(null)}>
        <div className="flex flex-col gap-4 px-3">
          <p className="text-muted-foreground">Se cierra en este equipo y en cualquier otro donde hayas entrado, y se desconectan las apps. Luego vuelves a entrar.</p>
          {logoutAll.error && <ErrorAlert>{logoutAll.error.message}</ErrorAlert>}
          <PrimaryButton type="button" pending={logoutAll.isPending}
            onClick={() => logoutAll.mutate(undefined, { onSuccess: () => navigate("/entrar", { replace: true }) })}>
            Cerrar en todos lados
          </PrimaryButton>
<Button variant="ghost" size="sm" onClick={() => setSheet(null)}>Cancelar</Button>
        </div>
      </Sheet>
    </main>
  );
}

function PasswordSheet({ open, create, onClose, onDone }: { open: boolean; create: boolean; onClose: () => void; onDone: () => void }) {
  const change = useChangePassword();
  const form = useForm({ resolver: zodResolver(create ? createSchema : schema), defaultValues: { current: "", next: "" } });
  const { errors } = form.formState;
  const wrong = change.error instanceof ApiError && change.error.status === 400;
  return (
    <Sheet title={create ? "Crear contraseña" : "Cambiar contraseña"} open={open} onClose={onClose}>
      <form noValidate className="flex flex-col gap-4 px-3"
        onSubmit={form.handleSubmit((v) => change.mutate({ current_password: create ? undefined : v.current, new_password: v.next }, {
          onSuccess: () => { form.reset(); onDone(); },
        }))}>
        {create
          ? <p className="text-muted-foreground">Con ella entras también con tu correo, sin Google.</p>
          : <PasswordField label="Contraseña actual" autoComplete="current-password"
              error={errors.current?.message ?? (wrong ? "No es tu contraseña actual" : undefined)} {...form.register("current")} />}
        <PasswordField label="Contraseña nueva" autoComplete="new-password" hint="Al menos 8 caracteres."
          error={errors.next?.message} {...form.register("next")} />
        {change.error && !wrong && <ErrorAlert>{change.error.message}</ErrorAlert>}
        <PrimaryButton pending={change.isPending}>Guardar contraseña</PrimaryButton>
      </form>
    </Sheet>
  );
}
