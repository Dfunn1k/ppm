// Pago dirigido a las cuotas (boceto Caso44): la cocina que Mamá sacó con tu tarjeta, S/ 1,450.23 en 6
// cuotas sin interés. Pagas S/ 580 desde el BCP para esas cuotas: el cronograma se queda, cada cuota
// muestra lo que el banco aún cobra y «Deshacer» lo devuelve todo.
import { expect, type Page, test } from "@playwright/test";

const lima = (offsetDays: number) =>
  new Date(Date.now() + offsetDays * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" });
const CORTE_DIA = Number(lima(-3).slice(8));

async function readyUser(page: Page) {
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana");
  await page.getByLabel("Correo").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`);
  await page.getByLabel("Contraseña", { exact: true }).fill("pan-para-mayo-2026");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("500");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
  const banks = (await (await page.request.get("/api/catalog")).json()).banks as { id: number; name: string }[];
  await page.request.post("/api/accounts/bank", {
    data: { name: "BCP", currency: "PEN", bank_id: banks.find((b) => b.name === "BCP")!.id, opening: { amount: "3000" } },
  });
}

async function cocina(page: Page) {
  const card = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: CORTE_DIA, credit_limit: "5000", brand: "Visa", last4: "4917", to_pay: [] },
  });
  expect(card.status()).toBe(201);
  const cardId = (await card.json()).account.id as number;
  const mama = (await (await page.request.post("/api/partners", { data: { name: "Mamá" } })).json()).id as number;
  const r = await page.request.post("/api/moves", {
    data: { kind: "lend", account_id: cardId, amount: "1450.23", date: lima(-1), ref: "Cocina Samsung",
            partner_id: mama, installments: 6 },
  });
  expect(r.status()).toBe(201);
  return (await r.json()).summary.id as number;
}

test("pago dirigido a las cuotas de la cocina, y deshacerlo", async ({ page }) => {
  await readyUser(page);
  const id = await cocina(page);
  await page.goto(`/movimientos/${id}`);
  await page.getByRole("button", { name: "Pago dirigido a las cuotas" }).click();
  const hoja = page.getByRole("dialog", { name: "Pago dirigido a las cuotas" });
  await hoja.getByLabel("Lo que pagaste").fill("580");
  await expect(hoja).toContainText("Faltan S/ 870.23");
  await expect(hoja.getByRole("listitem", { name: /pagada/ })).toHaveCount(2);
  // La cuota del mes el banco igual la cobra: el pago baja desde la 2, salvo que tu banco la haya descontado
  const delMes = hoja.getByRole("switch", { name: /^El banco igual cobra la cuota del mes/ });
  await expect(delMes).toBeChecked();
  await expect(hoja.getByRole("listitem", { name: /^Cuota 1, .*: S\/ 241\.71$/ })).toBeVisible();
  await page.screenshot({ path: "test-results/pago-dirigido-del-mes.png" });
  await delMes.uncheck();
  await expect(hoja.getByRole("listitem", { name: /^Cuota 1, .*: pagada$/ })).toBeVisible();
  await delMes.check();
  // Con la del mes aparte, el pago no puede pasar de lo que suman las demás
  await hoja.getByLabel("Lo que pagaste").fill("1300");
  await hoja.getByRole("button", { name: "Registrar el pago" }).click();
  await expect(hoja.getByRole("alert")).toContainText("no puede pasar de S/ 1,208.52");
  await hoja.getByLabel("Lo que pagaste").fill("580");
  await hoja.getByRole("radio", { name: /Cuotas más chicas/ }).check();
  await expect(hoja.getByRole("listitem", { name: /pagada/ })).toHaveCount(0);
  await hoja.getByRole("radio", { name: /Adelanta las próximas/ }).check();
  await page.screenshot({ path: "test-results/pago-dirigido-hoja.png" });
  await hoja.getByRole("button", { name: "Registrar el pago" }).click();

  await expect(page.getByText(/Pago dirigido del/)).toBeVisible();
  await expect(page.getByText("Pagada", { exact: true })).toHaveCount(2);
  await expect(page.getByText("Quedan S/ 870.23")).toBeVisible();
  const cuotas = (await (await page.request.get(`/api/moves/${id}`)).json()).plan.lines as { prepaid: string }[];
  expect(cuotas.map((x) => x.prepaid)).toEqual(["0.00", "241.71", "241.71", "96.58", "0.00", "0.00"]);
  await page.screenshot({ path: "test-results/pago-dirigido-hecho.png", fullPage: true });
  let have = (await (await page.request.get("/api/accounts")).json()).have as { name: string; balances: { amount: string }[] }[];
  expect(have.find((a) => a.name === "BCP")!.balances[0]!.amount).toBe("2420.00");

  await page.getByRole("button", { name: "Deshacer", exact: true }).click();
  await expect(page.getByText(/Pago dirigido del/)).toHaveCount(0);
  await expect(page.getByText("Quedan S/ 1,450.23")).toBeVisible();
  have = (await (await page.request.get("/api/accounts")).json()).have as { name: string; balances: { amount: string }[] }[];
  expect(have.find((a) => a.name === "BCP")!.balances[0]!.amount).toBe("3000.00");
});

test("con interés se escribe la cuota nueva del banco y se ve lo que te ahorras", async ({ page }) => {
  await readyUser(page);
  const card = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: CORTE_DIA, credit_limit: "5000", brand: "Visa", last4: "4917", to_pay: [] },
  });
  const cardId = (await card.json()).account.id as number;
  const groups = (await (await page.request.get("/api/categories?kind=expense")).json()).groups as { children: { id: number }[] }[];
  const r = await page.request.post("/api/moves", {
    data: { kind: "expense", account_id: cardId, amount: "1000", date: lima(-1), ref: "Laptop", installments: 4, installment_amount: "280",
            splits: [{ category_id: groups[0]!.children[0]!.id, amount: "1000" }] },
  });
  expect(r.status()).toBe(201);
  await page.goto(`/movimientos/${(await r.json()).summary.id}`);
  await page.getByRole("button", { name: "Pago dirigido a las cuotas" }).click();
  const hoja = page.getByRole("dialog", { name: "Pago dirigido a las cuotas" });
  await hoja.getByLabel("Lo que pagaste").fill("500");
  // Adelantar las próximas no cambia el interés: no se pide nada más
  await expect(hoja.getByLabel(/según el banco/)).toHaveCount(0);
  await hoja.getByRole("radio", { name: /Cuotas más chicas/ }).check();
  await hoja.getByRole("button", { name: "Registrar el pago" }).click();
  await expect(hoja.getByRole("alert")).toHaveText(/Escribe la cuota nueva que dice el banco/);
  await hoja.getByRole("switch", { name: /^El banco igual cobra la cuota del mes/ }).uncheck();   // aquí el banco bajó las cuatro
  await hoja.getByLabel("La cuota nueva, según el banco").fill("140");
  await expect(hoja).toContainText("Faltan S/ 560.00");
  await expect(hoja).toContainText("Te ahorras S/ 60.00 de interés.");
  await expect(hoja.getByRole("alert")).toHaveCount(0);
  await expect(hoja.getByRole("listitem", { name: /S\/ 140\.00/ })).toHaveCount(4);
  await page.screenshot({ path: "test-results/pago-interes-hoja.png" });
  await hoja.getByRole("button", { name: "Registrar el pago" }).click();

  await expect(page.getByText("Quedan S/ 560.00")).toBeVisible();
  await expect(page.getByText("S/ 280.00", { exact: true })).toHaveCount(4);     // lo que se iba a cobrar, tachado
  await expect(page.getByText(/Te ahorraste S\/ 60\.00 de interés\./)).toBeVisible();
  await page.screenshot({ path: "test-results/pago-interes-hecho.png", fullPage: true });
  await page.getByRole("button", { name: "Deshacer", exact: true }).click();
  await expect(page.getByText("Quedan S/ 1,120.00")).toBeVisible();
});
