// Claude en PPM (boceto Caso35), de punta a punta en el navegador: una app pide entrar sin sesión
// abierta, la persona inicia sesión, vuelve sola a «¿Dejas que … entre?», permite, la app anota un gasto
// por confirmar por el conector MCP, se ve con su marca y su filtro, y se desconecta en Mi cuenta.
import { createHash, randomBytes } from "node:crypto";

import { expect, type APIRequestContext, type Page, test } from "@playwright/test";

const PASSWORD = "pan-para-mayo-2026";
const BASE = process.env.BASE_URL ?? "http://web:5173";
const BACK = "https://claude.ai/api/mcp/auth_callback";
const APP = "Claude e2e";

async function newUser(page: Page): Promise<string> {
  const email = `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`;
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Dany");
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("500");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
  return email;
}

/** La API manda a APP_URL (localhost:5173); dentro de Docker, el navegador llega a la web como web:5173.
 *  Y la vuelta a Claude no sale a internet: la contesta la prueba. */
async function routes(page: Page) {
  await page.route("**/api/oauth/authorize**", async (route) => {
    const res = await route.fetch({ maxRedirects: 0 });
    const headers = res.headers();
    if (headers.location) headers.location = headers.location.replace("http://localhost:5173", BASE);
    await route.fulfill({ response: res, headers });
  });
  await page.route("https://claude.ai/**", (route) =>
    route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Claude</title><h1>De vuelta en Claude</h1>" }));
}

async function mcp(request: APIRequestContext, token: string, id: number, method: string, params: object) {
  const r = await request.post("/api/mcp", {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18" },
    data: { jsonrpc: "2.0", id, method, params },
  });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}

test("conectar Claude sin sesión, anotar por confirmar, verlo con su marca y desconectarlo", async ({ page, playwright }) => {
  await routes(page);
  const email = await newUser(page);
  const cash = (await (await page.request.get("/api/accounts")).json()).have[0].id as number;
  const groups = (await (await page.request.get("/api/categories?kind=expense")).json()).groups as { children: { id: number; name: string }[] }[];
  const taxi = groups.flatMap((g) => g.children).find((c) => c.name === "Taxi y apps")!.id;

  // La app se registra sola y arma su pedido con PKCE
  const client = await (await page.request.post("/api/oauth/register", {
    data: { redirect_uris: [BACK], client_name: APP, token_endpoint_auth_method: "none" } })).json();
  const verifier = randomBytes(32).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const query = new URLSearchParams({ client_id: client.client_id, redirect_uri: BACK, response_type: "code",
    code_challenge: challenge, code_challenge_method: "S256", state: "e2e", resource: "http://localhost:5173/api/mcp" });

  // Sin sesión: primero Iniciar sesión, y de ahí de vuelta a la pregunta
  await page.goto("/mas/cuenta");
  await page.getByRole("button", { name: "Cerrar sesión", exact: true }).click();
  await expect(page).toHaveURL("/entrar");
  await page.goto(`/api/oauth/authorize?${query}`);
  await expect(page).toHaveURL("/entrar");
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña").fill(PASSWORD);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page).toHaveURL(/\/conectar\?/);
  await expect(page.getByRole("heading", { name: `¿Dejas que ${APP} entre a tu PPM?` }).first()).toBeVisible();
  await expect(page.getByText(`Como Dany (${email}). ${APP} lo pidió desde claude.ai.`)).toBeVisible();
  await expect(page.getByText("Puede anotar")).toBeVisible();

  await page.getByRole("button", { name: "Permitir", exact: true }).click();
  await expect(page.getByRole("heading", { name: "De vuelta en Claude" })).toBeVisible();
  const back = new URL(page.url());
  expect(back.searchParams.get("state")).toBe("e2e");
  const code = back.searchParams.get("code")!;

  // La app canjea el código y anota un gasto por el conector, como lo hace Claude
  const app = await playwright.request.newContext({ baseURL: BASE });
  const tokens = await (await app.post("/api/oauth/token", { form: {
    grant_type: "authorization_code", code, redirect_uri: BACK, code_verifier: verifier, client_id: client.client_id } })).json();
  await mcp(app, tokens.access_token, 1, "initialize", {
    protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "e2e", version: "1" } });
  const call = await mcp(app, tokens.access_token, 2, "tools/call", { name: "anotar_movimiento", arguments: {
    tipo: "expense", cuenta_id: cash, monto: "25.00", nota: "Taxi de Claude", categoria_id: taxi } });
  expect(call.result.isError ?? false).toBe(false);
  await app.dispose();

  // En Movimientos: por confirmar, con la marca de la app y su filtro
  await page.goto("/movimientos");
  const row = page.getByRole("link", { name: /Taxi de Claude/ });
  await expect(row).toContainText("Por confirmar");
  await expect(row).toContainText(APP);
  const chip = page.getByRole("button", { name: `De ${APP}` });
  await chip.click();
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: /Taxi de Claude/ })).toBeVisible();
  await row.click();
  await expect(page.getByText(new RegExp(`Lo anotó ${APP} hoy, \\d{2}:\\d{2}`))).toBeVisible();

  // Mi cuenta › Apps conectadas: la ve y la desconecta
  await page.goto("/mas/cuenta");
  await expect(page.getByRole("link", { name: /Apps conectadas/ })).toContainText(`${APP}, desde hoy`);
  await page.getByRole("link", { name: /Apps conectadas/ }).click();
  await expect(page).toHaveURL("/mas/cuenta/apps");
  const list = page.getByRole("list", { name: "Apps conectadas" });
  await expect(list).toContainText(APP);
  await expect(list).toContainText("1 movimiento");
  await expect(page.getByText("http://localhost:5173/api/mcp")).toBeVisible();
  await page.getByRole("button", { name: `Desconectar ${APP}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Desconectar" }).click();
  await expect(page.getByRole("status").filter({ hasText: "se desconectó" })).toContainText(`${APP} se desconectó`);
  await expect(page.getByRole("list", { name: "Apps conectadas" })).toHaveCount(0);
});

test("no permitir vuelve a la app sin código", async ({ page }) => {
  await routes(page);
  await newUser(page);
  const client = await (await page.request.post("/api/oauth/register", {
    data: { redirect_uris: [BACK], client_name: APP, token_endpoint_auth_method: "none" } })).json();
  const challenge = createHash("sha256").update(randomBytes(32).toString("base64url")).digest("base64url");
  await page.goto(`/api/oauth/authorize?${new URLSearchParams({ client_id: client.client_id, redirect_uri: BACK,
    response_type: "code", code_challenge: challenge, code_challenge_method: "S256", state: "s" })}`);
  await page.getByRole("button", { name: "No permitir" }).click();
  await expect(page.getByRole("heading", { name: "De vuelta en Claude" })).toBeVisible();
  const back = new URL(page.url());
  expect(back.searchParams.get("error")).toBe("access_denied");
  expect(back.searchParams.get("code")).toBeNull();
});
