// El estado de cuenta de la tarjeta, importado del PDF: la foto del banco al corte (línea, utilizada,
// disponible, facturado y saldo de cuotas), sus fechas, el capital e interés de cada cuota, si la
// lectura cuadra con el subtotal y qué movimientos no tienen par de cada lado.
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { isLockedPdf, type Reconciliation, useBankInstallment, useCard, useImportCardStatement, useMe, useReconciliation, useSettleFee } from "@/api/hooks";
import { usePanel } from "@/components/AppNav";
import { CardOpeningSheet } from "@/components/CardOpeningSheet";
import { BackLink } from "@/components/PageHeader";
import { Pill } from "@/components/Pill";
import { Sheet } from "@/components/Sheet";
import { ErrorAlert, Facts, Icon, Note, PasswordField, PrimaryButton, Screen, Segments, Spinner, Status } from "@/components/ui";
import { shortDate } from "@/lib/dates";
import { add, formatAmount, formatNumber, isNegative, multiply, subtract, symbolOf } from "@/lib/money";
import { Button } from "@/components/Button";

/** Subir el PDF del estado de cuenta: al leerlo, abre su conciliación. Si tiene contraseña, la pide en una
 *  hoja sin volver a elegir el archivo (decisión «PDF con contraseña», boceto Caso47). */
export function ImportStatement({ cardId, label = "Importar estado de cuenta (PDF)" }: { cardId: number; label?: string }) {
  const input = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const upload = useImportCardStatement(cardId);
  const [file, setFile] = useState<File | null>(null);
  const [asking, setAsking] = useState(false);
  const send = (file: File, password?: string) => upload.mutate({ file, password }, {
    onSuccess: (r) => {
      setAsking(false);
      navigate(`/tarjetas/${cardId}/estado/${r.closing_date}`);
    },
    onError: (e) => setAsking(isLockedPdf(e)),
  });
  const close = () => {
    setAsking(false);
    if (!upload.isPending) upload.reset();   // ni el aviso ni la contraseña quedan
  };
  return (
    <div className="mt-2 flex flex-col gap-1.5">
      <input ref={input} type="file" accept="application/pdf,.pdf" aria-label="PDF del estado de cuenta" className="sr-only"
        onChange={(e) => {
          const picked = e.target.files?.[0];
          e.target.value = "";
          if (!picked) return;
          setFile(picked);
          send(picked);
        }} />
      <button type="button" disabled={upload.isPending} onClick={() => input.current?.click()}
        className="flex min-h-control items-center gap-1.5 self-start font-semibold disabled:opacity-60">
        <Icon name={upload.isPending ? "progress_activity" : "upload_file"} className={upload.isPending ? "animate-spin" : ""} />
        {upload.isPending ? "Leyendo el PDF…" : label}
      </button>
      {upload.error && !isLockedPdf(upload.error) && <ErrorAlert>{upload.error.message}</ErrorAlert>}
      <Sheet title="Este PDF tiene contraseña" open={asking} onClose={close}>
        {file && (
          <PdfPassword name={file.name} pending={upload.isPending} onSend={(password) => send(file, password)}
            error={upload.variables?.password ? upload.error?.message : undefined} onEdit={() => upload.error && upload.reset()} />
        )}
      </Sheet>
    </div>
  );
}

function PdfPassword({ name, pending, error, onEdit, onSend }: {
  name: string; pending: boolean; error?: string; onEdit: () => void; onSend: (password: string) => void;
}) {
  const [password, setPassword] = useState("");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => { if (error) field.current?.focus(); }, [error]);   // no era esa: a corregirla
  return (
    <form noValidate className="flex flex-col gap-4 px-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (password && !pending) onSend(password);
      }}>
      <p className="flex min-w-0 items-center gap-2 text-muted-foreground">
        <Icon name="picture_as_pdf" /><span className="truncate">{name}</span>
      </p>
      <PasswordField ref={field} label="Contraseña del PDF" hint="La que te dio tu banco para abrirlo." error={error}
        autoComplete="off" readOnly={pending} value={password}
        onChange={(e) => {
          setPassword(e.target.value);
          onEdit();
        }} />
      <Note icon="lock">PPM la usa una vez para abrir el archivo y no la guarda.</Note>
      <PrimaryButton pending={pending} disabled={pending || !password}>{pending ? "Leyendo el PDF…" : "Abrir e importar"}</PrimaryButton>
    </form>
  );
}

export function Conciliar() {
  const { id: raw, closing = "" } = useParams();
  const id = Number(raw);
  const me = useMe().data;
  const card = useCard(id);
  const rec = useReconciliation(id, closing);
  if (!me?.currency || card.isPending || rec.isPending) return <Spinner />;
  if (card.isError || rec.isError) return <Screen><ErrorAlert>{(card.error ?? rec.error)!.message}</ErrorAlert></Screen>;
  return <View id={id} name={card.data.account.name} r={rec.data} lang={me.lang ?? "es-PE"} />;
}

function View({ id, name, r, lang }: { id: number; name: string; r: Reconciliation; lang: string }) {
  const panel = usePanel();
  const bankInstallment = useBankInstallment(id, r.closing_date);
  const settleFee = useSettleFee(id, r.closing_date);
  // Los cargos del banco que PPM registró solo al importar, y los que tienen otro monto en PPM
  // (decisión «Cargos del banco al importar el estado de cuenta», boceto Caso25)
  const settled = r.fees.filter((f) => f.settled === "confirmed" || f.settled === "created" || f.settled === "existing");
  const differs = r.fees.filter((f) => f.settled === "differs");
  const money = (v: string, cur = r.limit_currency) => formatAmount(v, symbolOf(cur), lang);
  const missing = r.lines.filter((l) => l.move_id === null);
  const notSplit = r.installments.filter((x) => x.not_split);
  const neg = (v: string) => (Number(v) === 0 ? v : isNegative(v) ? v.replace("-", "") : `-${v}`);
  const num = (v: string) => (isNegative(v) ? "− " : "") + formatNumber(v.replace("-", ""), lang);
  // «Corregir lo que debías al empezar», con el monto del banco ya escrito (decisión «Conciliación del
  // total facturado», boceto Caso28)
  const [fix, setFix] = useState<{ currency: string; amount: string } | null>(null);
  const fixes = r.currencies.filter((c) => c.total?.opening_fix != null);
  const fromCycle = r.currencies.map((c) => c.total).find((t) => t?.from_cycle != null);
  const photo: [string, string][] = [
    ["Línea de crédito", money(r.credit_limit)],
    ["Línea utilizada", money(r.used)],
    ["Crédito disponible", money(r.available)],
    ...r.currencies.filter((c) => c.bank_billed !== null)
      .map((c): [string, string] => [`Total facturado ${symbolOf(c.currency)}`, money(c.bank_billed!, c.currency)]),
    ...r.currencies.filter((c) => c.bank_installments !== null && Number(c.bank_installments) > 0)
      .map((c): [string, string] => [`Saldo de compras en cuotas ${symbolOf(c.currency)}`, money(c.bank_installments!, c.currency)]),
  ];

  return (
    <Screen className="pt-4">
      {/* La flecha vuelve en el historial a la tarjeta, tal como la dejaste (en su ciclo); con un enlace
          nuevo, la tarjeta ya no sabría de dónde venías y el atrás del celular rebotaría entre las dos */}
      <div className="-mx-2.5 flex items-center justify-between">
        <BackLink to={`/tarjetas/${id}`} label={`Volver a ${name}`} />
        <span className="pr-2.5 text-label text-muted-foreground">{name}</span>
      </div>
      <h1 className="mt-2 text-title-hero">Estado de cuenta</h1>
      <Facts className="mt-2" items={[["Ciclo", `${shortDate(r.date_from)} al ${shortDate(r.closing_date)}`], r.date_due && ["Pagar antes del", shortDate(r.date_due)]]} />
      {r.filename && <span className="text-caption text-muted-foreground">{r.filename}</span>}

      <section aria-label="Foto del corte" className="mt-5 flex flex-col">
        <span className="flex flex-col border-b border-border pb-1"><span className="text-label text-muted-foreground">Foto del corte</span><span className="text-caption text-muted-foreground">Lo que dice el banco</span></span>
        {photo.map(([label, value]) => (
          <div key={label} className="flex min-h-control items-center justify-between border-b border-border text-body-sm tabular-nums">
            <span className="font-semibold">{label}</span><span>{value}</span>
          </div>
        ))}
        <span className="mt-1.5 text-caption text-muted-foreground">
          No se recalcula: tu línea parte de aquí y suma lo que registres después del corte.
        </span>
      </section>

      {r.installments.length > 0 && (
        <section aria-label="Detalle plan cuotas" className="mt-5 flex flex-col">
          <span className="border-b border-border pb-1 text-label text-muted-foreground">Detalle plan cuotas</span>
          {r.installments.map((x) => {
            const row = (
              <>
                <span className="flex min-w-0 flex-1 flex-col">
                  {/* La barra de rayitas de las cuotas de la tarjeta (caso 7) y «3 de 12» (caso 9, opción C) */}
                  <span className="flex items-center gap-2.5">
                    <span className="truncate font-semibold">{x.name}</span>
                    <Segments done={x.sequence} total={x.n_installments} className="w-24 flex-none" />
                    <span className="flex-none text-caption text-muted-foreground tabular-nums">
                      <span className="sr-only">Cuota </span>{x.sequence} de {x.n_installments}
                    </span>
                  </span>
                  <span className="text-caption text-muted-foreground tabular-nums">
                    Capital {money(x.capital, x.currency)} + interés {money(x.interest, x.currency)}
                  </span>
                  <span className="text-caption text-muted-foreground tabular-nums">
                    {x.differs ? <Status icon="error" attention>En PPM la cuota es {money(x.differs.each, x.currency)}</Status>
                      : x.move_id === null ? <Status icon="error" attention>No está en PPM</Status>
                      : x.mine ? <Status icon="call_split">Dividida en tu gasto</Status>
                      : <Status icon="person">De otra persona: te debe la cuota completa</Status>}
                  </span>
                </span>
                <span className="text-amount">{money(add(x.capital, x.interest), x.currency)}</span>
              </>
            );
            return x.move_id === null
              ? <div key={`${x.name}-${x.sequence}`} className="flex min-h-row items-center gap-3 border-b border-border">{row}</div>
              : <Link key={`${x.name}-${x.sequence}`} to={`/movimientos/${x.move_id}`} className="flex min-h-row items-center gap-3 border-b border-border">{row}</Link>;
          })}
        </section>
      )}

      {r.installments.filter((x) => x.differs).map((x) => {
        const g = x.differs!;
        const bank = add(x.capital, x.interest);
        const up = multiply(subtract(bank, g.each), String(x.n_installments));
        return (
          <section key={x.id} aria-label="La cuota del banco es distinta"
            className="mt-4 flex flex-col gap-2 rounded-lg bg-attention-soft p-3.5 text-attention">
            <span className="flex items-center gap-1.5 text-label"><Icon name="error" size="sm" />La cuota del banco es distinta</span>
            <p className="text-body-sm text-foreground">
              {g.ref}: el banco cobra <b>{money(bank, x.currency)}</b> por cuota ({money(x.capital, x.currency)} de capital
              + {money(x.interest, x.currency)} de interés). En PPM cada cuota es {money(g.each, x.currency)}.
            </p>
            <dl className="grid grid-cols-title-amount gap-y-0.5 text-body-sm text-foreground tabular-nums">
              <dt>Las {x.n_installments} cuotas pasan a</dt><dd className="text-right font-semibold">{money(bank, x.currency)}</dd>
              <dt>La tarjeta {isNegative(up) ? "baja" : "sube"}</dt><dd className="text-right font-semibold">{money(up.replace("-", ""), x.currency)}</dd>
              <dt>Esta cuota: capital + interés</dt><dd className="text-right font-semibold">{money(x.capital, x.currency)} + {money(x.interest, x.currency)}</dd>
            </dl>
            {bankInstallment.error && <ErrorAlert>{bankInstallment.error.message}</ErrorAlert>}
            <div className="mt-1 flex flex-wrap gap-2">
              <Button size="sm" disabled={bankInstallment.isPending} onClick={() => bankInstallment.mutate({ rowId: x.id })}
                className="flex-1 basis-48">Usar la del banco</Button>
              <Button variant="secondary" size="sm" disabled={bankInstallment.isPending} className="whitespace-nowrap text-foreground"
                onClick={() => bankInstallment.mutate({ rowId: x.id, rejectPlan: g.plan_id })}>No es esta compra</Button>
            </div>
          </section>
        );
      })}

      {differs.map((f) => (
        <section key={f.id} aria-label="El cargo del banco es distinto"
          className="mt-4 flex flex-col gap-2 rounded-lg bg-attention-soft p-3.5 text-attention">
          <span className="flex items-center gap-1.5 text-label"><Icon name="error" size="sm" />El cargo del banco es distinto</span>
          <p className="text-body-sm text-foreground">
            Ya tienes {f.ref ? <>«{f.ref}»</> : "un cargo"} de <b>{money(f.ppm_amount ?? "0", f.currency)}</b> en este ciclo
            y el banco cobró <b>{money(f.amount, f.currency)}</b>.
          </p>
          {settleFee.error && <ErrorAlert>{settleFee.error.message}</ErrorAlert>}
          <div className="mt-1 flex flex-wrap gap-2">
            <Button size="sm" disabled={settleFee.isPending} onClick={() => settleFee.mutate({ lineId: f.id, useBank: true })}
              className="flex-1 basis-48">Cambiarlo a {money(f.amount, f.currency)}</Button>
            <Button variant="secondary" size="sm" disabled={settleFee.isPending} className="whitespace-nowrap text-foreground"
              onClick={() => settleFee.mutate({ lineId: f.id, useBank: false })}>Dejarlo así</Button>
          </div>
        </section>
      ))}

      {/* Una sola grilla: cada fila es una subgrilla, así los montos de todas las filas quedan en sus
          columnas. En un panel muy angosto, el nombre de la fila va en su propia línea */}
      <section aria-label="PPM y el banco" className="@container mt-5 flex flex-col">
        <div className="grid grid-cols-currency-narrow gap-x-2 @2xs:grid-cols-currency-table @2xs:gap-x-3">
          <div className="col-span-full grid grid-cols-subgrid border-b border-border pb-1 text-label text-muted-foreground">
            <span /><span className="text-right">PPM</span><span className="text-right">Banco</span>
            <span className="hidden text-right @2xs:block">Diferencia</span>
          </div>
          {r.currencies.filter((c) => c.bank_subtotal !== null).map((c) => (
            <Line key={c.currency} label={`Subtotal ${symbolOf(c.currency)}`} ppm={c.subtotal} bank={c.bank_subtotal!}
              symbol={symbolOf(c.currency)} lang={lang} />
          ))}
          {/* El total facturado, igual para los tres bancos: debías al empezar + compras y cuotas + cargos del
              banco − pagos, con cada parte de PPM y del banco en las mismas columnas; la que no coincide se
              resalta (decisión «Conciliación del total facturado», boceto Caso28, opción B) */}
          {r.currencies.filter((c) => c.total).map((c) => {
            const t = c.total!;
            const parts: [string, string, string | null][] = [
              ["Debías al empezar", t.previous, t.bank_previous],
              ["Compras y cuotas", t.purchases, t.bank_purchases],
              ["Cargos del banco", t.fees, t.bank_fees],
              ["Pagaste", neg(t.paid), neg(t.bank_paid)],
            ];
            return (
              <div key={`total-${c.currency}`} className="col-span-full grid grid-cols-subgrid border-b border-border pb-1.5">
                <Line label={`Total facturado ${symbolOf(c.currency)}`} ppm={t.ppm} bank={t.bank} symbol={symbolOf(c.currency)}
                  lang={lang} bare />
                <dl aria-label={`De dónde sale el total facturado en ${symbolOf(c.currency)}`} className="col-span-full grid grid-cols-subgrid">
                  {parts.filter(([, ppm, bank]) => Number(ppm) !== 0 || Number(bank ?? 0) !== 0).map(([label, ppm, bank]) => {
                    const d = bank === null ? null : subtract(bank, ppm);
                    const off = d !== null && Number(d) !== 0;
                    return (
                      <div key={label} className={`col-span-full grid grid-cols-subgrid py-0.5 text-caption tabular-nums ${off ? "rounded-sm bg-attention-soft" : ""}`}>
                        <dt className={`${CELL.label} pl-3 text-muted-foreground`}>{label}</dt>
                        <dd className={`${CELL.ppm} font-semibold`}>{num(ppm)}</dd>
                        <dd className={`${CELL.bank} font-semibold`}>{bank === null ? "—" : num(bank)}</dd>
                        <dd className={`${CELL.gap} font-semibold text-attention`}>{off ? num(d!) : ""}</dd>
                      </div>
                    );
                  })}
                </dl>
              </div>
            );
          })}
        </div>
        {r.fees.map((f) => (
          <div key={f.name} className="flex min-h-control items-center justify-between gap-3 border-b border-border text-body-sm tabular-nums">
            <span>{f.name}</span><span className="whitespace-nowrap">{money(f.amount, f.currency)}</span>
          </div>
        ))}
        {r.bank_charges !== "0.00" && (
          <span className="mt-1.5 text-caption text-muted-foreground">En PPM hay {money(r.bank_charges)} de cargos del banco en este ciclo.</span>
        )}
      </section>

      {(r.explanations.length > 0 || notSplit.length > 0 || settled.length > 0) && (
        <section aria-label="De dónde sale" className="mt-5 flex flex-col gap-2 rounded-lg bg-muted p-3.5">
          <span className="text-label text-muted-foreground">De dónde sale</span>
          {r.explanations.map((t) => <p key={t} className="text-body-sm">{t}</p>)}
          {fixes.map((c) => (
            <Button key={c.currency} variant="secondary" size="sm" className="self-start"
              onClick={() => setFix({ currency: c.currency, amount: c.total!.opening_fix! })}>
              Corregir lo que debías al empezar
            </Button>
          ))}
          {fromCycle && (
            <Link to={fromCycle.from_statement ? `/tarjetas/${id}/estado/${fromCycle.from_cycle}` : `/tarjetas/${id}`}
              className="self-start font-semibold underline">Ver ese ciclo</Link>
          )}
          {settled.map((f) => (
            <p key={f.id} className="text-body-sm">
              {f.settled === "existing"
                ? <>{f.ref ? <>«{f.ref}»</> : "El cargo"} de {money(f.amount, f.currency)} ya estaba registrado.</>
                : <>{f.settled === "confirmed" ? "Confirmamos" : "Registramos"} «{f.ref}» de {money(f.amount, f.currency)}
                  {f.date ? ` del ${shortDate(f.date)}` : ""} con el monto del estado de cuenta.</>}
              {f.move_id != null && <> <Link to={`/movimientos/${f.move_id}`} className="font-semibold underline">Ver el movimiento</Link></>}
            </p>
          ))}
          {/* Una cuota en un periodo cerrado: el nombre en negrita y la cuota en pastilla (caso 10, opción C) */}
          {notSplit.map((x) => (
            <p key={`${x.name}-${x.sequence}`} className="text-body-sm">
              <b>{x.name}</b> <Pill>Cuota {x.sequence} de {x.n_installments}</Pill> cae en un periodo cerrado y no se dividió en
              capital e interés. Reabre el periodo y vuelve a importar el PDF para dividirla.
            </p>
          ))}
        </section>
      )}

      {r.unread.length > 0 && (
        <section aria-label="No se pudieron leer" className="mt-5 flex flex-col gap-1.5 rounded-lg bg-attention-soft p-3.5 text-attention">
          <span className="text-label">No se pudieron leer</span>
          {r.unread.map((t) => <span key={t} className="text-code leading-5">{t}</span>)}
          <span className="text-caption">Regístralas a mano si faltan en PPM.</span>
        </section>
      )}

      {missing.length > 0 && (
        <section aria-label="Del banco, sin par en PPM" className="mt-5 flex flex-col">
          <span className="border-b border-border pb-1 text-label text-muted-foreground">Del banco, sin par en PPM</span>
          {missing.map((l, k) => (
            <div key={k} className="flex min-h-control items-center gap-3 border-b border-border">
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate font-semibold">{l.name}</span>
                <span className="text-caption text-muted-foreground">{shortDate(l.date)}</span>
              </span>
              <span className="text-amount">{money(l.amount, l.currency)}</span>
            </div>
          ))}
          <Link to={`/registrar?cuenta=${id}`} state={panel} className="flex min-h-12 items-center gap-1.5 font-semibold">
            <Icon name="add" />Registrarlo
          </Link>
        </section>
      )}
      {r.unmatched.length > 0 && (
        <section aria-label="De PPM, sin par en el banco" className="mt-5 flex flex-col">
          <span className="border-b border-border pb-1 text-label text-muted-foreground">De PPM, sin par en el banco</span>
          {r.unmatched.map((u) => (
            <Link key={`${u.move_id}-${u.amount}`} to={`/movimientos/${u.move_id}`} className="flex min-h-control items-center gap-3 border-b border-border">
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate font-semibold">{u.ref}</span>
                <Facts items={[["Del", shortDate(u.date)], ["Revisa", "El monto o la fecha"]]} attention />
              </span>
              <span className="text-amount">{money(u.amount, u.currency)}</span>
            </Link>
          ))}
        </section>
      )}

      {r.deferred.length > 0 && (
        <section aria-label="Salen en el próximo estado" className="mt-5 flex flex-col">
          <span className="border-b border-border pb-1 text-label text-muted-foreground">Salen en el próximo estado</span>
          <p className="border-b border-border py-2.5 text-caption text-muted-foreground">
            Son de los últimos días y el banco no los trae aquí: los cobra en el ciclo siguiente. Ya los pasamos, con su misma fecha.
          </p>
          {r.deferred.map((u) => (
            <Link key={u.move_id} to={`/movimientos/${u.move_id}`} className="flex min-h-control items-center gap-3 border-b border-border">
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate font-semibold">{u.ref}</span>
                <span className="text-caption text-muted-foreground">{shortDate(u.date)}</span>
              </span>
              <span className="text-amount">{money(u.amount, u.currency)}</span>
            </Link>
          ))}
        </section>
      )}

      <ImportStatement cardId={id} label="Volver a importar el PDF" />
      <div className="h-6" />
      <CardOpeningSheet cardId={id} open={fix !== null} suggest={fix ?? undefined} onClose={() => setFix(null)} />
    </Screen>
  );
}


/** Dónde va cada celda de una fila: en un panel muy angosto, el nombre y la diferencia arriba y PPM y el
 *  banco debajo; desde 18rem, las cuatro en su columna. */
const CELL = {
  label: "col-span-2 row-start-1 @2xs:col-span-1",
  ppm: "col-start-2 row-start-2 text-right whitespace-nowrap @2xs:row-start-1",
  bank: "col-start-3 row-start-2 text-right whitespace-nowrap @2xs:row-start-1",
  gap: "col-start-3 row-start-1 text-right whitespace-nowrap @2xs:col-start-4",
};

/** Una fila de «PPM y el banco»: el nombre, PPM, el banco y la diferencia («Cuadra» en verde). En un
 *  panel muy angosto el nombre va arriba, en su línea, y los montos sin el símbolo (lo dice el nombre). */
function Line({ label, ppm, bank, symbol, lang, bare = false }: {
  label: string; ppm: string; bank: string; symbol: string; lang: string; bare?: boolean;
}) {
  const gap = subtract(bank, ppm);
  const ok = Number(gap) === 0;
  const amount = (v: string) => (
    <>{isNegative(v) ? "− " : ""}<span className="hidden @2xs:inline">{symbol} </span>{formatNumber(v.replace("-", ""), lang)}</>
  );
  return (
    <div className={`col-span-full grid min-h-control grid-cols-subgrid items-center text-caption tabular-nums @2xs:text-body-sm ${bare ? "" : "border-b border-border"}`}>
      <span className={`${CELL.label} pt-1.5 font-semibold @2xs:pt-0`}>{label}</span>
      <span className={CELL.ppm}>{amount(ppm)}</span>
      <span className={CELL.bank}>{amount(bank)}</span>
      <span className={`${CELL.gap} pt-1.5 font-semibold @2xs:pt-0 ${ok ? "text-income" : "text-attention"}`}>{ok ? "Cuadra" : amount(gap)}</span>
    </div>
  );
}
