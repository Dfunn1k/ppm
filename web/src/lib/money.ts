// Cómo se escriben y se leen los montos según el idioma (los mismos separadores que res_lang).
// La API manda los montos como texto exacto ("1284.90"); aquí se formatean sin pasar por float.
const SEPARATORS: Record<string, { decimal: string; thousands: string }> = {
  "es-PE": { decimal: ".", thousands: "," },
  "es-ES": { decimal: ",", thousands: "." },
};

function sep(lang: string) {
  return SEPARATORS[lang] ?? SEPARATORS["es-PE"]!;
}

// Cómo se escribe cada moneda que usa la persona (GET /me → formats): su símbolo en su formato y sus
// decimales. Lo carga App al saber quién entró; sin datos, los de es-PE de siempre.
type CurrencyFormat = { code: string; symbol: string; decimals: number };
const FORMATS = new Map<string, CurrencyFormat>();
const NO_CENTS = new Set<string>();   // los símbolos de las monedas sin decimales (el yen, el peso chileno)

export function setCurrencyFormats(list: CurrencyFormat[]) {
  FORMATS.clear();
  NO_CENTS.clear();
  for (const f of list) {
    FORMATS.set(f.code, f);
    if (f.decimals === 0) NO_CENTS.add(f.symbol);
  }
}

/** «S/ 1,284.90»: el símbolo antes, con espacio; lo negativo con signo menos (no guion). En una moneda
 *  sin decimales, «CLP 15,000» (si alguna vez trae céntimos, se muestran: nunca se esconde un monto). */
export function formatAmount(amount: number | string, symbol: string, lang = "es-PE"): string {
  const s = sep(lang);
  const text = typeof amount === "number" ? amount.toFixed(2) : amount.trim();
  const negative = text.startsWith("-");
  const [whole = "0", cents = ""] = text.replace(/^[-+]/, "").split(".");
  const grouped = whole.replace(/^0+(?=\d)/, "").replace(/\B(?=(\d{3})+(?!\d))/g, s.thousands);
  const two = (cents + "00").slice(0, 2);
  const tail = symbol && NO_CENTS.has(symbol) && two === "00" ? "" : `${s.decimal}${two}`;
  return `${negative ? "− " : ""}${symbol ? `${symbol} ` : ""}${grouped}${tail}`;
}

/** El número grande de un widget chico del Inicio (boceto Caso38): desde mil, sin céntimos y redondeado
 *  al entero más cercano («S/ 1,472»), para que quepa entero en su celda; debajo de mil, exacto. El monto
 *  exacto está a un toque, en lo que abre el widget. */
export function formatWhole(amount: string, symbol: string, lang = "es-PE"): string {
  const text = amount.trim();
  const negative = text.startsWith("-");
  const [whole = "0", cents = ""] = text.replace(/^[-+]/, "").split(".");
  if (whole.replace(/^0+/, "").length < 4) return formatAmount(amount, symbol, lang);
  const near = (BigInt(whole) + ((cents + "00").slice(0, 2) >= "50" ? 1n : 0n)).toString();
  const grouped = near.replace(/\B(?=(\d{3})+(?!\d))/g, sep(lang).thousands);
  return `${negative ? "− " : ""}${symbol ? `${symbol} ` : ""}${grouped}`;
}

/** Una cantidad entera (filas, adjuntos), con separador de miles y sin decimales: «12,480». */
export function formatCount(n: number, lang = "es-PE"): string {
  return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, sep(lang).thousands);
}

/** Solo el número, sin símbolo: «8,240.30». */
export function formatNumber(amount: number | string, lang = "es-PE"): string {
  return formatAmount(amount, "", lang);
}

/** Lo que la persona escribe («8,240.30» o «8.240,30») → texto exacto para la API («8240.30»), o null. */
export function parseAmount(input: string, lang = "es-PE"): string | null {
  const s = sep(lang);
  let text = input.trim().replace(/\s/g, "").replaceAll(s.thousands, "");
  if (s.decimal !== ".") text = text.replace(s.decimal, ".");
  if (!/^-?\d+(\.\d{1,2})?$/.test(text)) return null;
  const [whole, cents = ""] = text.split(".");
  return `${whole}.${(cents + "00").slice(0, 2)}`;
}

// --- Escribir un monto como en la app del BCP ----------------------------------------------------
// Solo se escriben cifras: el punto ya está puesto y cada cifra entra por la derecha (1 → 0.01,
// 12 → 0.12, 125 → 1.25). Borrar quita la última. Pegar, o llenar el campo de una vez, se lee como
// está escrito («100» → 100.00). Elegido por Dany el 7-dic-2026.

type Typing = { lang?: string; decimals?: number; signed?: boolean };
const MAX_DIGITS = 14;   // 999,999,999,999.99

/** Las cifras (sin ceros delante) como se ven en el campo: «123450» → «1,234.50». */
function shown(digits: string, negative: boolean, lang: string, decimals: number): string {
  const d = digits.replace(/^0+/, "").slice(0, MAX_DIGITS);
  if (!d) return negative ? "-" : "";
  const s = sep(lang);
  const padded = d.padStart(decimals + 1, "0");
  const whole = padded.slice(0, padded.length - decimals);
  const tail = decimals ? `${s.decimal}${padded.slice(-decimals)}` : "";
  return `${negative ? "-" : ""}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, s.thousands)}${tail}`;
}

/** Un monto escrito entero («1,234.5», «100», el de la API) tal como se ve en el campo, o null si no se lee. */
export function readAmount(text: string, { lang = "es-PE", decimals = 2, signed = false }: Typing = {}): string | null {
  const parsed = parseAmount(text.replace("−", "-"), lang);
  if (parsed === null || (!signed && isNegative(parsed))) return null;
  const [whole = "0", cents = ""] = parsed.replace("-", "").split(".");
  if (cents.slice(decimals).replace(/0/g, "")) return null;   // céntimos en una moneda que no los tiene
  return shown(`${whole}${cents.slice(0, decimals)}`, isNegative(parsed), lang, decimals);
}

/** ¿Se pegó o se llenó de una vez? Entró más de un carácter, o algo reemplazó parte de lo que había
 *  (escribir una cifra sobre todo lo seleccionado no cuenta: esa cifra empieza de nuevo, como en el BCP). */
function replaced(before: string, after: string): boolean {
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let end = 0;
  while (end < before.length - start && end < after.length - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  const added = after.length - start - end;
  const removed = before.length - start - end;
  return added > 1 || (added === 1 && removed > 0 && after.length > 1);
}

/** Lo que queda en el campo después de un cambio: `before` es lo que había, `raw` lo que trae el input. */
export function typeAmount(before: string, raw: string, opts: Typing = {}): string {
  const { lang = "es-PE", decimals = 2, signed = false } = opts;
  if (replaced(before, raw)) {   // se pegó o se llenó de una vez: se lee como está escrito
    const read = readAmount(raw, opts);
    if (read !== null) return read;
  }
  const minus = signed && (raw.match(/[-−]/g)?.length ?? 0) % 2 === 1;   // otro «-» le quita el signo
  return shown(raw.replace(/\D/g, ""), minus, lang, decimals);
}

export function isZero(amount: string) {
  return /^-?0*(\.0*)?$/.test(amount);
}

export function isNegative(amount: string) {
  return amount.trim().startsWith("-") && !isZero(amount);
}

/** Símbolo de cada moneda en es-PE (res_currency_format). */
export const CURRENCY_SYMBOL: Record<string, string> = { PEN: "S/", USD: "US$", EUR: "€" };

export const CURRENCY_NAME: Record<string, string> = { PEN: "soles", USD: "dólares", EUR: "euros" };

/** Una moneda para elegirla: «Soles», o su código («CLP») si no tiene nombre corto. El símbolo va
 *  aparte, en gris debajo en una lista larga; en los botones no hace falta, ya está junto al monto. */
export function currencyOption(code: string): { value: string; label: string; hint?: string } {
  const name = CURRENCY_NAME[code];
  const sym = symbolOf(code);
  const label = name ? `${name[0]!.toUpperCase()}${name.slice(1)}` : code;
  return { value: code, label, hint: sym === label ? undefined : sym };
}

/** Los decimales de una moneda (0 en el yen o el peso chileno; 2 si no se sabe). */
export function decimalsOf(code: string | null | undefined) {
  return (code ? FORMATS.get(code)?.decimals : undefined) ?? 2;
}

export function symbolOf(code: string | null | undefined) {
  return code ? (FORMATS.get(code)?.symbol ?? CURRENCY_SYMBOL[code] ?? code) : "";
}

// --- Cuentas exactas con el tipo de cambio (BigInt, nunca float) --------------------------------

/** «3.4430» → 34430n con 4 decimales (`places`). Lo que sobra de decimales se corta. */
function scaled(text: string, places: number): bigint {
  const t = text.trim();
  const negative = t.startsWith("-");
  const [whole = "0", frac = ""] = t.replace(/^[-+]/, "").split(".");
  const n = BigInt(`${whole || "0"}${(frac + "0".repeat(places)).slice(0, places)}`);
  return negative ? -n : n;
}

/** Divide redondeando la mitad hacia arriba (lejos del cero), como la API. */
function roundDiv(n: bigint, d: bigint): bigint {
  const negative = n < 0n !== d < 0n;
  const [a, b] = [n < 0n ? -n : n, d < 0n ? -d : d];
  const q = (a * 2n + b) / (b * 2n);
  return negative ? -q : q;
}

function unscaled(n: bigint, places: number): string {
  const negative = n < 0n;
  const digits = (negative ? -n : n).toString().padStart(places + 1, "0");
  const text = places ? `${digits.slice(0, -places)}.${digits.slice(-places)}` : digits;
  return negative ? `-${text}` : text;
}

/** Monto × tipo de cambio, en céntimos exactos: «20.00» × «3.443» = «68.86». */
export function multiply(amount: string, rate: string): string {
  return unscaled(roundDiv(scaled(amount, 2) * scaled(rate, 6), 1_000_000n), 2);
}

/** Céntimos (un entero, como los que suma Dividir) como monto de la API: 1234 → «12.34». */
export function fromCents(cents: number): string {
  return unscaled(BigInt(Math.round(cents)), 2);
}

/** a ÷ b con `places` decimales: el costo promedio «740.00» ÷ «200.00» = «3.700». */
export function divide(a: string, b: string, places = 3): string {
  return unscaled(roundDiv(scaled(a, 2) * 10n ** BigInt(places), scaled(b, 2)), places);
}

/** a − b, en céntimos. */
export function add(a: string, b: string): string {
  return unscaled(scaled(a, 2) + scaled(b, 2), 2);
}

export function subtract(a: string, b: string): string {
  return unscaled(scaled(a, 2) - scaled(b, 2), 2);
}

/** Un tipo de la API («3.447000») como se escribe: con 3 decimales (los de SUNAT) desde 0.1; si
 *  vale menos (una moneda que vale poco en soles), con los que tenga hasta 6: «0.000136». */
export function rateText(rate: string): string {
  const six = scaled(rate, 6);
  if ((six < 0n ? -six : six) >= 100_000n) return unscaled(roundDiv(six, 1000n), 3);
  return unscaled(six, 6).replace(/(\.\d{3}\d*?)0+$/, "$1");
}

/** a × b ÷ c, en céntimos: lo que costó una parte de lo que hay («100.00» × «740.00» ÷ «200.00» = «370.00»). */
export function proportion(a: string, b: string, c: string): string {
  return unscaled(roundDiv(scaled(a, 2) * scaled(b, 2), scaled(c, 2)), 2);
}
