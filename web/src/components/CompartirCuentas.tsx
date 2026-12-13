// Compartir las cuentas con una persona (boceto Caso36, aprobado el 12-dic con 1A, 2A, 3A y 4A): la hoja
// para elegir Imagen, PDF o Texto, y el papel. El papel es la ficha de la persona hecha con las mismas
// piezas (DebtList, DebtCard), siempre en claro, con las palabras para quien lo lee («Le debe a Dany»).
// La imagen es una foto del papel; el PDF, esa misma foto en hojas A4 sin partir una tarjeta. Solo se
// usa el «Compartir» del sistema (sin botones propios de ninguna app): donde no está, Descargar o Copiar.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { type PartnerDetail, useMe } from "@/api/hooks";
import { copyText } from "@/lib/clipboard";
import { dayMonth, fileName, jpegPdf, longDay, pageSlices, shareText } from "@/lib/compartir";
import { todayISO } from "@/lib/dates";
import { formatAmount, isNegative, isZero, symbolOf } from "@/lib/money";

import { Button } from "./Button";
import { Chip, FilterChip } from "./Chip";
import { DebtList, openTotals } from "./DebtList";
import { Logo } from "./InstallSheet";
import { maturityText } from "./MaturitySheet";
import { SectionHeading } from "./SectionHeading";
import { Sheet } from "./Sheet";
import { Amounts, ErrorAlert } from "./ui";

type Format = "png" | "pdf" | "txt";
type Money = { currency: string; amount: string };

const IMAGE_WIDTH = 1080;          // px de la imagen: nítida en cualquier teléfono
const PDF_WIDTH = 515.28;          // pt: el ancho de A4 menos 40 de margen a cada lado
const PDF_HEIGHT = 841.89 - 80;    // pt: el alto útil de una hoja

const join = (list: Money[], lang: string) => list.map((m) => formatAmount(m.amount, symbolOf(m.currency), lang)).join(" + ");

/** La hora de ahora en este equipo: «10:42». */
function nowTime(): string {
  return new Date().toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

/** El papel: la ficha de la persona sin botones, con la fecha y lo que se debe de cada lado. */
export function Papel({ detail: d, owner, lang, base, today, time }: {
  detail: PartnerDetail; owner: string; lang: string; base: string; today: string; time: string;
}) {
  const p = d.partner;
  const owes = d.owes_me.length > 0;
  const owe = d.i_owe.length > 0;
  const keep = p.keep.length > 0;
  const twoSides = owes && owe;
  const net = formatAmount(p.net.replace("-", ""), symbolOf(base), lang);
  const late = [...d.owes_me, ...d.i_owe].filter((i) => maturityText(i)?.late);
  const why = twoSides ? `Le debe ${join(p.owes_me, lang)} y ${owner} le debe ${join(p.i_owe, lang)}.` : "";
  return (
    <div className="tema-claro flex w-md flex-col bg-background px-6 pt-6 pb-5 text-foreground">
      <div data-bloque className="flex flex-col">
        <span className="text-label text-muted-foreground uppercase">Cuentas al {longDay(today)}</span>
        <span className="mt-2 text-title-hero break-words">{p.name}</span>
        {owes || owe ? (
          <>
            <span className="mt-3 text-caption text-muted-foreground">
              {isZero(p.net) ? "Están a mano" : isNegative(p.net) ? `${owner} le debe` : `Le debe a ${owner}`}
            </span>
            <span className="text-amount-display tabular-nums">{net}</span>
            {(twoSides || keep) && (
              <span className="mt-0.5 text-caption text-muted-foreground tabular-nums">
                {why}{keep ? `${twoSides ? " Aparte, " : ""}${owner} le guarda ${join(p.keep, lang)} suyos.` : ""}
              </span>
            )}
          </>
        ) : (
          <span className="mt-3 text-muted-foreground">{owner} le guarda {join(p.keep, lang)} suyos.</span>
        )}
        {late.length > 0 && (
          <Chip tone="attention" size="md" icon="schedule" className="mt-2 gap-1.5 self-start">
            {openTotals(late, lang).join(" + ")} vencidos
          </Chip>
        )}
      </div>

      <div className="mt-4 flex flex-col gap-4">
        <DebtList label={`Le debe a ${owner}`} header={twoSides || keep} items={d.owes_me} paid="pagó" lang={lang} readOnly />
        <DebtList label={`${owner} le debe`} header={twoSides || keep} items={d.i_owe} paid="pagó" lang={lang} readOnly />
        {keep && (
          <section data-bloque aria-label={`${owner} le guarda`} className="flex flex-col">
            <SectionHeading action={<Amounts values={p.keep.map((m) => formatAmount(m.amount, symbolOf(m.currency), lang))} className="text-label text-muted-foreground tabular-nums" />}>
              {owner} le guarda
            </SectionHeading>
            <div className="flex min-h-row-option items-center gap-3 border-b border-border py-2">
              <span className="flex flex-1 flex-col">
                <span className="font-semibold">Se la dio para guardar</span>
                {d.keep_since && <span className="text-caption text-muted-foreground">Desde el {dayMonth(d.keep_since)}</span>}
              </span>
              <Amounts values={p.keep.map((m) => formatAmount(m.amount, symbolOf(m.currency), lang))} className="text-amount" />
            </div>
          </section>
        )}
      </div>

      <div data-bloque className="mt-5 flex items-center gap-2 border-t border-border pt-3 text-caption text-muted-foreground">
        <Logo size={20} />Hecho con PPM el {dayMonth(today)} {today.slice(0, 4)}, {time}
      </div>
    </div>
  );
}

/** Una foto del papel (lazy: la librería solo se carga al compartir). */
async function photo(node: HTMLElement): Promise<HTMLCanvasElement> {
  const { domToCanvas } = await import("modern-screenshot");
  await document.fonts.ready;
  return domToCanvas(node, { scale: IMAGE_WIDTH / node.offsetWidth, backgroundColor: getComputedStyle(node).backgroundColor });
}

const blob = (c: HTMLCanvasElement, type: string, quality?: number) =>
  new Promise<Blob>((ok, fail) => c.toBlob((b) => (b ? ok(b) : fail(new Error("Sin imagen"))), type, quality));

/** El PDF: la foto cortada en hojas A4, sin partir ninguna tarjeta. */
async function pdf(node: HTMLElement, canvas: HTMLCanvasElement): Promise<Blob> {
  const box = node.getBoundingClientRect();
  const blocks = [...node.querySelectorAll<HTMLElement>("[data-bloque], li")].map((el) => {
    const r = el.getBoundingClientRect();
    return { top: r.top - box.top, bottom: r.bottom - box.top };
  });
  const perPx = PDF_WIDTH / node.offsetWidth;          // pt por px del papel
  const scale = canvas.width / node.offsetWidth;       // px de la foto por px del papel
  const pages = [];
  for (const [from, to] of pageSlices(blocks, node.offsetHeight, Math.floor(PDF_HEIGHT / perPx))) {
    const part = document.createElement("canvas");
    part.width = canvas.width;
    part.height = Math.round((to - from) * scale);
    const ctx = part.getContext("2d")!;
    ctx.fillStyle = getComputedStyle(node).backgroundColor;
    ctx.fillRect(0, 0, part.width, part.height);
    ctx.drawImage(canvas, 0, Math.round(from * scale), part.width, part.height, 0, 0, part.width, part.height);
    const jpeg = new Uint8Array(await (await blob(part, "image/jpeg", 0.92)).arrayBuffer());
    pages.push({ jpeg, width: part.width, height: part.height, drawWidth: PDF_WIDTH, drawHeight: (to - from) * perPx });
  }
  return new Blob([jpegPdf(pages) as BlobPart], { type: "application/pdf" });
}

/** ¿Este navegador comparte archivos (o texto) con el «Compartir» del sistema? */
function canShare(kind: "file" | "text"): boolean {
  if (typeof navigator === "undefined" || !navigator.share || !navigator.canShare) return false;
  try {
    return kind === "file"
      ? navigator.canShare({ files: [new File(["x"], "x.png", { type: "image/png" })] })
      : navigator.canShare({ text: "x" });
  } catch {
    return false;
  }
}

function download(file: File) {
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

const FORMATS: { id: Format; label: string; icon: string }[] = [
  { id: "png", label: "Imagen", icon: "image" },
  { id: "pdf", label: "PDF", icon: "picture_as_pdf" },
  { id: "txt", label: "Texto", icon: "notes" },
];

export function CompartirCuentas({ open, onClose, detail }: { open: boolean; onClose: () => void; detail: PartnerDetail }) {
  const me = useMe().data;
  const [format, setFormat] = useState<Format>("png");
  const [file, setFile] = useState<File | null>(null);
  const [failed, setFailed] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const paper = useRef<HTMLDivElement>(null);
  const today = todayISO();
  const [time] = useState(nowTime);
  const lang = me?.lang ?? "es-PE";
  const base = me?.currency ?? "PEN";
  const owner = (me?.name ?? "").trim().split(" ")[0] || "Tú";
  const first = detail.partner.name.split(" ")[0] ?? detail.partner.name;
  const text = shareText(detail, today, lang, base);
  const shareFiles = canShare("file");
  const shareTextOk = canShare("text");

  // El archivo se prepara antes de tocar Compartir: el navegador solo deja compartir justo después del toque
  useEffect(() => {
    if (!open || format === "txt") return;
    let live = true;
    setFile(null);
    setFailed(false);
    // Espera a que la hoja termine de subir, para fotografiar el papel ya dibujado
    const t = setTimeout(async () => {
      try {
        const node = paper.current?.firstElementChild as HTMLElement | null;
        if (!node) return;
        const canvas = await photo(node);
        const made = format === "png" ? await blob(canvas, "image/png") : await pdf(node, canvas);
        if (live) setFile(new File([made], fileName(detail.partner.name, today, format), { type: made.type }));
      } catch {
        if (live) setFailed(true);
      }
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [open, format, detail, today]);

  const share = async () => {
    try {
      if (format === "txt") await navigator.share({ text });
      else if (file) await navigator.share({ files: [file], title: `Cuentas con ${first}` });
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) setFailed(true);   // cancelar no es un error
    }
  };
  const close = () => { setDone(null); onClose(); };
  const choose = (f: Format) => { setFormat(f); setDone(null); };
  const preparing = format !== "txt" && !file && !failed;

  return (
    <Sheet title={`Compartir las cuentas con ${first}`} open={open} onClose={close}>
      <div className="flex flex-col gap-4 px-3">
        <div role="radiogroup" aria-label="Formato" className="flex flex-wrap gap-2">
          {FORMATS.map((f) => (
            <FilterChip key={f.id} radio pressed={format === f.id} icon={f.icon} onClick={() => choose(f.id)}>{f.label}</FilterChip>
          ))}
        </div>

        {format === "txt" ? (
          <p aria-label="Vista previa del texto" className="max-h-72 overflow-y-auto rounded-md bg-muted p-3 text-body-sm whitespace-pre-line">{text}</p>
        ) : (
          // Vista previa: el papel mismo, a la mitad
          <div aria-label="Vista previa" className="flex h-72 justify-center overflow-hidden rounded-md bg-muted pt-3">
            <div aria-hidden="true" className="origin-top scale-50">
              {me && <Papel detail={detail} owner={owner} lang={lang} base={base} today={today} time={time} />}
            </div>
          </div>
        )}
        {/* El que se fotografía: el mismo papel a tamaño real, fuera de la pantalla (la vista previa está achicada) */}
        {open && me && format !== "txt" && createPortal(
          <div ref={paper} aria-hidden="true" inert className="pointer-events-none fixed top-0 left-full">
            <Papel detail={detail} owner={owner} lang={lang} base={base} today={today} time={time} />
          </div>, document.body)}

        {failed && <ErrorAlert>No se pudo preparar {format === "pdf" ? "el PDF" : "la imagen"}. Prueba otra vez o elige Texto.</ErrorAlert>}
        <span role="status" className="text-caption text-muted-foreground empty:hidden">{done ?? (preparing ? "Preparando…" : "")}</span>

        {(format === "txt" ? shareTextOk : shareFiles) && (
          <Button icon="ios_share" pending={preparing} disabled={failed} onClick={share}>Compartir</Button>
        )}
        {format === "txt" ? (
          <Button variant="secondary" start="content_copy"
            onClick={async () => setDone(await copyText(text) ? "Texto copiado." : "No se pudo copiar: selecciónalo y cópialo a mano.")}>
            Copiar texto
          </Button>
        ) : (
          <Button variant="secondary" start="download" pending={preparing} disabled={failed || !file}
            onClick={() => { if (file) { download(file); setDone(`Listo: ${file.name} se descargó.`); } }}>
            {format === "pdf" ? "Descargar PDF" : "Descargar imagen"}
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={close}>Cancelar</Button>
      </div>
    </Sheet>
  );
}
