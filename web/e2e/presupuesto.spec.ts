// Presupuesto con tope y reparto, de punta a punta: la primera vez, armarlo (el tope, un grupo entero y
// otro por categoría), el mes con lo gastado contra el tope, «Sin plan», que pagar la tarjeta no
// cuenta, una línea con sus movimientos, la tarjeta del Inicio, cambiarlo desde el mes que viene y
// borrarlo.
import { expect, type Page, test } from "@playwright/test";

/** Ana con Efectivo S/ 500 y BCP S/ 1,000. Devuelve el id del BCP y sus categorías de gasto. */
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
  const r = await page.request.post("/api/accounts/bank", {
    data: { name: "BCP", currency: "PEN", bank_id: banks.find((b) => b.name === "BCP")!.id, opening: { amount: "1000" } },
  });
  const bcp = (await r.json()).account.id as number;
  const cats: Record<string, number> = {};
  const groups: Record<string, number> = {};
  for (const g of (await (await page.request.get("/api/categories?kind=expense")).json()).groups) {
    groups[g.name] = g.id;
    for (const k of g.children) cats[k.name] = k.id;
  }
  return { bcp, cats, groups };
}

function ym(offset = 0) {
  const d = new Date();
  const x = new Date(d.getFullYear(), d.getMonth() + offset, 1);
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}`;
}

test("armar el presupuesto, gastar, Sin plan, la tarjeta no cuenta y una línea", async ({ page }) => {
  const { bcp, cats } = await readyUser(page);
  const spend = (category: string, amount: string, account = bcp) => page.request.post("/api/moves", {
    data: { kind: "expense", account_id: account, amount, splits: [{ category_id: cats[category], amount }] },
  });

  // Desde Más, la primera vez
  await page.goto("/mas");
  await page.getByRole("link", { name: /Presupuesto/ }).click();
  await expect(page).toHaveURL("/presupuesto");
  await expect(page.getByRole("heading", { name: "Ponle un tope a tu mes" })).toBeVisible();
  await page.getByRole("link", { name: "Armar mi presupuesto" }).click();

  // El tope, Transporte entero y Comida por categoría
  await expect(page).toHaveURL("/presupuesto/armar");
  await page.getByLabel("¿Cuánto vas a gastar al mes?").fill("1000");
  await page.getByLabel("Para Transporte").fill("50");
  await page.getByRole("button", { name: /^Comida y bebida/ }).click();
  await page.getByRole("radio", { name: "Por categoría" }).click();
  await page.getByLabel("Para Supermercado y mercado").fill("300");
  await page.getByLabel("Para Restaurantes y delivery").fill("100");
  await expect(page.getByText("S/ 450.00", { exact: true })).toBeVisible();      // repartiste
  await expect(page.getByText("S/ 550.00", { exact: true })).toBeVisible();      // para ahorrar
  await page.getByRole("button", { name: "Guardar" }).click();
  await expect(page).toHaveURL("/presupuesto");
  const tope = page.getByRole("region", { name: "Tu tope del mes" });
  await expect(tope).toContainText("de S/ 1,000.00");
  await expect(page.getByText("La edad de tu plata")).toBeVisible();

  // Gastar, también con la tarjeta; pagarla no cuenta
  const card = (await (await page.request.post("/api/cards", { data: { name: "Visa", closing_day: 20, credit_limit: "3000", brand: "Visa", last4: "4417" } })).json()).account.id as number;
  await spend("Supermercado y mercado", "120");
  await spend("Taxi y apps", "80");
  await spend("Cafés y bares", "15");
  await spend("Hogar", "40", card);
  await page.request.post("/api/moves", { data: { kind: "transfer", account_id: bcp, to_account_id: card, amount: "40" } });
  await page.reload();
  await expect(tope).toContainText("S/ 255.00");
  await expect(tope).toContainText("Te quedan S/ 745.00 del tope");
  const transporte = page.getByRole("link", { name: /Transporte/ });
  await expect(transporte).toContainText("Te pasaste S/ 30.00");
  await expect(page.getByRole("link", { name: /^Comida y bebida/ })).toContainText("Gastaste S/ 120.00 de S/ 400.00");
  await expect(page.getByRole("link", { name: /Cafés y bares/ })).toContainText("S/ 15.00");     // sin plan
  await expect(page.getByRole("link", { name: /Hogar/ })).toContainText("S/ 40.00");

  // Las categorías de un grupo repartido
  await page.getByRole("button", { name: "Ver las categorías de Comida y bebida" }).click();
  await expect(page.getByText("S/ 120.00 de S/ 300.00")).toBeVisible();

  // Una línea, con sus movimientos
  await transporte.click();
  await expect(page.getByRole("heading", { name: "Transporte" })).toBeVisible();
  await expect(page.getByText("Te pasaste", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Taxi y apps/ })).toContainText("S/ 80.00");

  // El widget del Inicio: chico, al lado de Para mayo, dice qué línea se pasó
  await page.goto("/inicio");
  const home = page.getByRole("link", { name: /^Presupuesto/ });
  await expect(home).toContainText("S/ 745.00");                                           // lo que queda
  await expect(home).toContainText("quedan de S/ 1,000");
  await expect(home).toContainText("Transporte se pasó.");
  await expect(home.getByRole("meter")).toHaveAccessibleName(/^Gastaste el 26 % del tope; a tu ritmo irías en el \d+ %$/);
  await home.click();
  await expect(page).toHaveURL("/presupuesto");
});

test("el widget del presupuesto se quita desde Editar el Inicio", async ({ page }) => {
  await readyUser(page);
  await page.request.put("/api/budget", { data: { date_from: ym(), amount: "1000", lines: [] } });
  await page.goto("/inicio");
  await expect(page.getByRole("link", { name: /^Presupuesto/ })).toBeVisible();
  await page.getByRole("button", { name: "Editar el Inicio" }).click();
  await page.getByRole("button", { name: "Quitar Presupuesto" }).click();
  await expect(page.getByRole("button", { name: /^En qué se va la plata, lugar/ })).toBeFocused();   // el que quedó en su lugar
  await page.getByRole("button", { name: "Listo" }).click();
  await expect(page.getByText("Lo que realmente tengo hoy")).toBeVisible();
  await expect(page.getByRole("link", { name: /^Presupuesto/ })).toHaveCount(0);
});

test("cambiarlo desde el mes que viene y borrarlo", async ({ page }) => {
  const { groups } = await readyUser(page);
  expect((await page.request.put("/api/budget", {
    data: { date_from: ym(), amount: "1000", lines: [{ account_id: groups["Vivienda"], amount: "600" }] },
  })).status()).toBe(200);

  await page.goto("/presupuesto");
  await page.getByRole("button", { name: "Más opciones del presupuesto" }).click();
  await page.getByRole("link", { name: /Cambiar el presupuesto/ }).click();
  await expect(page).toHaveURL("/presupuesto/armar");
  await expect(page.getByLabel("Para Vivienda")).toHaveValue("600.00");
  await page.getByRole("radio").nth(1).click();                                    // el mes que viene
  await expect(page.getByText(/y los meses de antes no cambian/)).toBeVisible();
  await page.getByLabel("¿Cuánto vas a gastar al mes?").fill("2000");
  await page.getByRole("button", { name: "Guardar" }).click();
  await expect(page).toHaveURL(`/presupuesto?mes=${ym(1)}`);
  await expect(page.getByRole("region", { name: "Tu tope del mes" })).toContainText("de S/ 2,000.00");
  await page.goto("/presupuesto");
  await expect(page.getByRole("region", { name: "Tu tope del mes" })).toContainText("de S/ 1,000.00");

  // Borrar: vuelve la primera vez
  await page.getByRole("button", { name: "Más opciones del presupuesto" }).click();
  await page.getByRole("button", { name: /^Borrar el presupuesto/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Borrar el presupuesto" }).click();
  await expect(page.getByRole("heading", { name: "Ponle un tope a tu mes" })).toBeVisible();
});
