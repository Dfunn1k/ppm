// Volver y la barra del navegador (auditoría 21-dic): atrás del celular cierra la hoja abierta sin salir de la pantalla (CloseWatcher), al volver
// a una lista larga quedas donde estabas, y lo que abres empieza arriba.
import { expect, type Page, test } from "@playwright/test";

const lima = (offsetDays: number) =>
  new Date(Date.now() + offsetDays * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" });

async function readyUser(page: Page) {
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana");
  await page.getByLabel("Correo").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`);
  await page.getByLabel("Contraseña", { exact: true }).fill("pan-para-mayo-2026");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("5000");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
}

/** 40 gastos en lo que va del mes, para que la lista tenga de dónde bajar. */
async function manyMoves(page: Page) {
  const cash = (await (await page.request.get("/api/accounts")).json()).have[0].id as number;
  const cats = (await (await page.request.get("/api/categories?kind=expense")).json()).groups
    .flatMap((g: { children: { id: number; name: string }[] }) => g.children);
  const cat = cats.find((c: { name: string }) => c.name === "Hogar").id as number;
  const day = Math.max(1, Number(lima(0).slice(8)) - 1);
  for (let i = 1; i <= 40; i++) {
    const r = await page.request.post("/api/moves", {
      data: { kind: "expense", account_id: cash, amount: `${i}.00`, date: `${lima(0).slice(0, 8)}${String(1 + (i % day)).padStart(2, "0")}`,
              ref: `Compra ${i}`, splits: [{ category_id: cat, amount: `${i}.00` }] },
    });
    expect(r.status()).toBe(201);
  }
}

test("la hoja se cierra con lo que el navegador entiende como «cerrar» (atrás de Android, Escape) y no sale de la pantalla", async ({ page }) => {
  await readyUser(page);
  await page.goto("/movimientos");
  await page.goto("/inicio");
  // Chrome trae CloseWatcher: es lo que escucha el botón de atrás de Android
  expect(await page.evaluate(() => "CloseWatcher" in window)).toBe(true);
  await page.getByRole("button", { name: /Diciembre|Enero|Febrero|Marzo|Abril|Mayo|Junio|Julio|Agosto|Septiembre|Octubre|Noviembre/ }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // Escape pasa por el mismo camino que atrás de Android (una «petición de cerrar» al CloseWatcher)
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).toHaveURL("/inicio");
  await page.goBack();
  await expect(page).toHaveURL("/movimientos");
});

test("en el celular, al volver a Movimientos quedas donde estabas y el detalle empieza arriba", async ({ page, isMobile }) => {
  test.skip(!isMobile, "en la computadora la lista y el detalle están lado a lado");
  await readyUser(page);
  await manyMoves(page);
  await page.goto("/movimientos");
  const link = page.getByRole("link", { name: /Compra 3\b/ });
  await link.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(400);
  await link.click();
  await expect(page).toHaveURL(/\/movimientos\/\d+/);
  await expect(page.getByRole("heading", { name: "Compra 3" })).toBeVisible();
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await page.goBack();
  await expect(page).toHaveURL("/movimientos");
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(before - 50);
});

test("en el celular, otra pantalla abre arriba aunque ya la hayas visto antes", async ({ page, isMobile }) => {
  test.skip(!isMobile, "en la computadora cada panel tiene su scroll");
  await readyUser(page);
  await manyMoves(page);
  await page.goto("/movimientos");
  await expect(page.getByRole("link", { name: /Compra 3\b/ })).toBeVisible();
  await page.getByRole("link", { name: "Más" }).last().click();
  await page.getByRole("link", { name: /Categorías/ }).click();
  await expect(page.getByRole("heading", { name: "Categorías" })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 700));
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(300);
  await page.getByRole("link", { name: "Movimientos" }).last().click();
  await expect(page).toHaveURL(/\/movimientos/);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test("con el tema oscuro elegido, la barra del navegador también va oscura", async ({ page }) => {
  await readyUser(page);
  await page.request.patch("/api/me", { data: { ui_theme: "dark" } });
  await page.goto("/inicio");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator('meta[name="theme-color"][content="#0a0a0a"]')).toHaveAttribute("media", "all");
  await expect(page.locator('meta[name="theme-color"][content="#fafafa"]')).toHaveAttribute("media", "not all");
});
