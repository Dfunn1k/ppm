// La persona de muestra de las capturas: una cuenta con datos de varios meses, para que cada
// pantalla muestre algo (listas, gráficos, tarjetas, personas, presupuesto). Se arma por la API,
// igual que las pruebas e2e.
import { createHash, randomBytes } from "node:crypto";

import type { APIRequestContext, Browser } from "@playwright/test";

import { type FileIds, seedFiles } from "./archivos";

export type Ids = {
  email: string;
  cash: number;
  bank: number;
  usd: number;
  card: number;
  loan: number | null;
  partner: number;
  shared: number;
  lent: number;                    // un préstamo cobrado a medias (cada parte con su estado)
  move: number;
  recurring: number | null;
  ended: number | null;            // una recurrente terminada (Volver a empezar y Borrar)
  post: number | null;
  files: FileIds | null;           // solo la persona de las pantallas: el estado de cuenta y el extracto
  connect: string;                 // el pedido de una app para /conectar (Claude en PPM)
};

const PASSWORD = "pan-para-mayo-2026";

function day(daysAgo: number): string {
  return new Date(Date.now() - daysAgo * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" });
}

async function json(r: Awaited<ReturnType<APIRequestContext["post"]>>, what: string) {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${await r.text()}`);
  return r.json();
}

/** El id de una cuenta por su nombre, en la respuesta de GET /api/accounts (se busca en todo el árbol). */
function findAccount(tree: unknown, name: string): number {
  const stack = [tree];
  while (stack.length) {
    const x = stack.pop();
    if (Array.isArray(x)) stack.push(...x);
    else if (x && typeof x === "object") {
      const o = x as Record<string, unknown>;
      if (o.name === name && typeof o.id === "number") return o.id;
      stack.push(...Object.values(o));
    }
  }
  throw new Error(`No encontré la cuenta ${name}`);
}

export async function seed(api: APIRequestContext, tag: string, browser?: Browser): Promise<Ids> {
  const email = `e2e-capturas-${tag}-${Date.now()}@prueba.ppm`;
  await json(await api.post("/api/auth/signup", { data: { name: "Ana Torres", email, password: PASSWORD } }), "signup");
  await json(await api.post("/api/me/setup", { data: { country: "PE", other_currencies: ["USD"] } }), "setup");

  const banks = (await json(await api.get("/api/catalog"), "catalog")).banks as { id: number; name: string }[];
  const bank = (name: string) => banks.find((b) => b.name === name)?.id ?? banks[0]!.id;
  const cats: Record<string, number> = {};
  for (const kind of ["expense", "income"]) {
    const groups = (await json(await api.get(`/api/categories?kind=${kind}`), "categories")).groups as
      { children: { id: number; name: string }[] }[];
    for (const g of groups) for (const k of g.children) cats[k.name] = k.id;
  }
  const cat = (name: string) => cats[name] ?? Object.values(cats)[0]!;

  // El Efectivo lo crea la configuración; aquí solo se le pone lo que hay hoy, como el paso 3
  const accounts = (await json(await api.get("/api/accounts"), "accounts")) as { groups?: unknown } | unknown;
  const cash = findAccount(accounts, "Efectivo");
  await json(await api.put(`/api/accounts/${cash}/opening`, { data: { amount: "350" } }), "opening");
  const bcp = (await json(await api.post("/api/accounts/bank", { data: { name: "BCP sueldo", currency: "PEN", bank_id: bank("BCP"), opening: { amount: "4200" } } }), "bank")).account.id;
  const usd = (await json(await api.post("/api/accounts/bank", { data: { name: "BBVA dólares", currency: "USD", bank_id: bank("BBVA"), opening: { amount: "800", rate: "3.70" } } }), "usd")).account.id;
  const card = (await json(await api.post("/api/cards", { data: { name: "Visa Qore", closing_day: 20, credit_limit: "6000", brand: "Visa", last4: "4417" } }), "card")).account.id;

  const move = async (data: object) => json(await api.post("/api/moves", { data }), `move ${JSON.stringify(data).slice(0, 80)}`);
  // Tres meses de ingresos y gastos, con categorías de varios grupos
  let first = 0;
  for (const back of [0, 30, 60]) {
    await move({ kind: "income", account_id: bcp, amount: "5200", date: day(back + 2), ref: "Sueldo", splits: [{ category_id: cat("Salario y facturas"), amount: "5200" }] });
    const m = await move({ kind: "expense", account_id: bcp, amount: "412.30", date: day(back + 1), ref: "Plaza Vea", splits: [{ category_id: cat("Supermercado y mercado"), amount: "412.30" }] });
    first ||= m.summary.id;
    await move({ kind: "expense", account_id: bcp, amount: "1200", date: day(back + 3), ref: "Alquiler", splits: [{ category_id: cat("Alquiler"), amount: "1200" }] });
    await move({ kind: "expense", account_id: cash, amount: "38.50", date: day(back + 4), ref: "Taxi al aeropuerto", splits: [{ category_id: cat("Taxi y apps"), amount: "38.50" }] });
    await move({ kind: "expense", account_id: card, amount: "186.90", date: day(back + 5), ref: "Restaurante Central", splits: [{ category_id: cat("Restaurantes"), amount: "186.90" }] });
  }
  await move({ kind: "expense", account_id: card, amount: "1499.00", date: day(20), ref: "Televisor", installments: 6, splits: [{ category_id: cat("Hogar"), amount: "1499.00" }] });
  await move({ kind: "expense", account_id: usd, amount: "45.99", rate: "3.72", date: day(6), ref: "Suscripción anual", splits: [{ category_id: cat("Hogar"), amount: "45.99" }] });

  const partner = (await json(await api.post("/api/partners", { data: { name: "Luis Pérez" } }), "partner")).id;
  const lent = (await move({ kind: "lend", account_id: bcp, amount: "250", partner_id: partner, date: day(40), ref: "Préstamo para el viaje" })).summary.id as number;
  // Luis devolvió una parte: va a lo más antiguo, este préstamo
  await move({ kind: "collect", account_id: bcp, amount: "100", partner_id: partner, date: day(20) });
  await move({ kind: "lend", account_id: bcp, amount: "60", partner_id: partner, date: day(5), ref: "Entradas del concierto" });
  // Un gasto compartido entre cuatro: pagaste tú y cada persona te debe su parte (para medir el detalle
  // con una fila por persona y, al editarlo, el bloque Compartido abierto)
  const sandra = (await json(await api.post("/api/partners", { data: { name: "Sandra Machado" } }), "partner")).id;
  const carla = (await json(await api.post("/api/partners", { data: { name: "Carla Ríos" } }), "partner")).id;
  const shared = (await move({ kind: "expense", account_id: bcp, amount: "120", date: day(7), ref: "Cena de cumpleaños", splits: [
    { category_id: cat("Restaurantes y delivery"), amount: "40" }, { partner_id: partner, amount: "40" },
    { partner_id: sandra, amount: "25" }, { partner_id: carla, amount: "15" }] })).summary.id as number;
  // Sandra ya pagó su parte y Carla una parte: el detalle marca quién ya pagó (boceto Caso24)
  await move({ kind: "collect", account_id: bcp, amount: "25", partner_id: sandra, date: day(3) });
  await move({ kind: "collect", account_id: bcp, amount: "5", partner_id: carla, date: day(2) });

  let recurringId: number | null = null;
  const rec = await api.post("/api/recurring", { data: {
    move: { kind: "expense", account_id: bcp, amount: "89.90", ref: "Internet", splits: [{ category_id: cat("Internet y teléfono"), amount: "89.90" }] },
    rule: { interval: "month" }, mode: "reminder" } });
  if (rec.ok()) recurringId = (await rec.json()).id;
  let ended: number | null = null;
  const gym = await api.post("/api/recurring", { data: {
    move: { kind: "expense", account_id: bcp, amount: "120", ref: "Gimnasio", splits: [{ category_id: cat("Deporte"), amount: "120" }] },
    rule: { interval: "month" }, mode: "auto" } });
  if (gym.ok()) {
    ended = (await gym.json()).id;
    await api.post(`/api/recurring/${ended}/state`, { data: { action: "end" } });
  }

  let loan: number | null = null;
  const l = await api.post("/api/loans", { data: { name: "Préstamo personal", bank_id: bank("Interbank"), currency: "PEN", fresh: false,
    amount: "8000", pay_account_id: bcp, day: 15, left: 18, capital: "420.00", interest: "95.00" } });
  if (l.ok()) loan = (await l.json()).id;

  const viaje = await api.post("/api/tags", { data: { name: "Viaje a Cusco" } });
  const viajeId = viaje.ok() ? (await viaje.json()).id as number : null;
  if (viajeId && first) await api.put(`/api/moves/${first}/tags`, { data: { tag_ids: [viajeId] } });

  // El presupuesto: un tope, un grupo entero y otro repartido por categoría (boceto Caso30)
  let post: number | null = null;
  const groups = (await json(await api.get("/api/categories?kind=expense"), "groups")).groups as { id: number; name: string }[];
  const group = (name: string) => groups.find((g) => g.name === name)!.id;
  const b = await api.put("/api/budget", { data: { date_from: day(0).slice(0, 7), amount: "3500", lines: [
    { account_id: group("Vivienda"), amount: "1300" }, { account_id: group("Transporte"), amount: "60" },
    { account_id: cat("Supermercado y mercado"), amount: "800" }, { account_id: cat("Restaurantes y delivery"), amount: "300" },
  ] } });
  if (b.ok()) post = group("Vivienda");

  // Tu Inicio con todos los widgets (boceto Caso33), en tamaños variados: así la auditoría los revisa todos
  const layout = await api.patch("/api/me", { data: { home_layout: [
    { id: "pending", size: "m" }, { id: "perday", size: "s" }, { id: "cards", size: "s" }, { id: "saved", size: "s" },
    { id: "budget", size: "s" }, { id: "spending", size: "m" }, { id: "compare", size: "m" }, { id: "flow", size: "s" },
    { id: "age", size: "s" }, { id: "daily", size: "l" }, { id: "people", size: "m" },
    { id: "loans", size: "m" }, { id: "networth", size: "l" }, { id: "dollar", size: "m" }, { id: "where", size: "m" },
    { id: "accounts", size: "m" }, { id: "recent", size: "m" }, { id: "unclassified", size: "s" },
    // Los que eliges (tanda 2)
    { id: "category", size: "m", ref: cat("Supermercado y mercado") }, { id: "category", size: "s", ref: group("Vivienda") },
    { id: "account", size: "s", ref: bcp }, { id: "account", size: "m", ref: cash },
    ...(viajeId ? [{ id: "tag", size: "m", ref: viajeId, period: "year" }] : []),
    // Los que piden una consulta nueva (tanda 3)
    { id: "upcoming", size: "m" }, { id: "calendar", size: "l" }, { id: "quick", size: "m" }, { id: "shared", size: "m" },
  ] } });
  if (!layout.ok()) throw new Error(`El Inicio de muestra no se guardó: ${await layout.text()}`);

  const connect = await seedApp(api, cash, cat("Taxi y apps"));
  const files = browser ? await seedFiles(api, browser, bcp, cat) : null;
  return { email, cash, bank: bcp, usd, card, loan, partner, move: first, shared, lent, recurring: recurringId, ended, post, files, connect };
}

/** Claude en PPM (boceto Caso35): Claude conectada, con un gasto anotado por confirmar, para Apps
 *  conectadas, la marca en Movimientos y su detalle. Devuelve un pedido nuevo para la pantalla /conectar. */
async function seedApp(api: APIRequestContext, cash: number, taxi: number): Promise<string> {
  const back = "https://claude.ai/api/mcp/auth_callback";
  const client = await json(await api.post("/api/oauth/register", {
    data: { redirect_uris: [back], client_name: "Claude", token_endpoint_auth_method: "none" } }), "registrar la app");
  const ask = () => {
    const verifier = randomBytes(32).toString("base64url");
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    return { verifier, query: { client_id: client.client_id, redirect_uri: back, response_type: "code",
      code_challenge: challenge, code_challenge_method: "S256", state: "capturas" } };
  };
  const first = ask();
  const { redirect } = await json(await api.post("/api/oauth/decision", { data: { ...first.query, allow: true } }), "permitir");
  const tokens = await json(await api.post("/api/oauth/token", { form: { grant_type: "authorization_code",
    code: new URL(redirect).searchParams.get("code")!, redirect_uri: back, code_verifier: first.verifier, client_id: client.client_id } }), "token");
  // ChatGPT también conectada (boceto Caso37): Apps conectadas con los dos logos
  const gptBack = "https://chatgpt.com/connector_platform_oauth_redirect";
  const gpt = await json(await api.post("/api/oauth/register", {
    data: { redirect_uris: [gptBack], client_name: "ChatGPT", token_endpoint_auth_method: "none" } }), "registrar ChatGPT");
  const gptVerifier = randomBytes(32).toString("base64url");
  const gptAsk = { client_id: gpt.client_id, redirect_uri: gptBack, response_type: "code", state: "capturas",
    code_challenge: createHash("sha256").update(gptVerifier).digest("base64url"), code_challenge_method: "S256" };
  const gptOk = await json(await api.post("/api/oauth/decision", { data: { ...gptAsk, allow: true } }), "permitir a ChatGPT");
  await json(await api.post("/api/oauth/token", { form: { grant_type: "authorization_code", code: new URL(gptOk.redirect).searchParams.get("code")!,
    redirect_uri: gptBack, code_verifier: gptVerifier, client_id: gpt.client_id } }), "token de ChatGPT");
  const mcp = (id: number, method: string, params: object) => api.post("/api/mcp", {
    headers: { Authorization: `Bearer ${tokens.access_token}`, Accept: "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18" },
    data: { jsonrpc: "2.0", id, method, params } });
  await json(await mcp(1, "initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "capturas", version: "1" } }), "mcp");
  const call = await json(await mcp(2, "tools/call", { name: "anotar_movimiento", arguments: {
    tipo: "expense", cuenta_id: cash, monto: "18.50", nota: "Taxi a la oficina", categoria_id: taxi } }), "anotar por Claude");
  if (call.result?.isError) throw new Error(`Claude no anotó: ${JSON.stringify(call.result)}`);
  return `?${new URLSearchParams(ask().query)}`;
}
