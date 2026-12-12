export const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"];

/** «2026-10-01» → «01 oct» (como en las listas de movimientos). */
export function shortDate(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${d} ${MONTHS[Number(m) - 1] ?? ""}`;
}

/** «2026-10-01» → «01/10/2026». */
export function longDate(iso: string): string {
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

/** Hoy en formato ISO, en la zona del dispositivo. */
export function todayISO(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** Un momento (ISO con hora) en la zona de la persona: si es hoy, el día («12 dic») y la hora («10:42»). */
export function momentParts(iso: string, tz: string): { today: boolean; day: string; time: string } {
  const parts = (d: Date) => {
    const f = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d);
    const get = (t: string) => f.find((p) => p.type === t)?.value ?? "";
    return { day: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}` };
  };
  const at = parts(new Date(iso));
  return { today: at.day === parts(new Date()).day, day: shortDate(at.day).replace(/^0/, ""), time: at.time };
}

/** «Hoy, 10:42» o «12 dic, 10:42». */
export function momentText(iso: string, tz: string): string {
  const m = momentParts(iso, tz);
  return `${m.today ? "Hoy" : m.day}, ${m.time}`;
}
