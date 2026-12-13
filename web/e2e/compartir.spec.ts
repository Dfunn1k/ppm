// Compartir las cuentas con una persona (boceto Caso36): desde su ficha, la imagen y el PDF son la ficha
// misma (siempre en claro), con las palabras para quien lo lee; el texto va en tu voz. Se descargan de
// verdad y se revisa que sean un PNG y un PDF.
import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

async function readyUser(page: Page): Promise<number> {
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana Torres");
  await page.getByLabel("Correo").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`);
  await page.getByLabel("Contraseña", { exact: true }).fill("pan-para-mayo-2026");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("500");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
  const cash = (await (await page.request.get("/api/accounts")).json()).have[0].id as number;
  const luis = (await (await page.request.post("/api/partners", { data: { name: "Luis Pérez" } })).json()).id as number;
  const move = async (data: object) => {
    const r = await page.request.post("/api/moves", { data: { account_id: cash, partner_id: luis, ...data } });
    expect(r.ok(), await r.text()).toBeTruthy();
  };
  await move({ kind: "lend", amount: "250", ref: "Préstamo para el viaje" });
  await move({ kind: "collect", amount: "100" });
  await move({ kind: "borrow", amount: "45", ref: "Almuerzo del sábado" });
  return luis;
}

test("compartir las cuentas con Luis como imagen, PDF y texto", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });     // el papel sale en claro igual
  const luis = await readyUser(page);
  await page.goto(`/personas/${luis}`);
  await page.getByRole("button", { name: "Compartir sus cuentas" }).click();
  const sheet = page.getByRole("dialog", { name: "Compartir las cuentas con Luis" });
  await expect(sheet.getByRole("radio", { name: "Imagen" })).toHaveAttribute("aria-checked", "true");

  // La vista previa es la ficha con las palabras para Luis
  const preview = sheet.getByLabel("Vista previa", { exact: true });
  await expect(preview).toContainText("Luis Pérez");
  await expect(preview).toContainText("Le debe a Ana");
  await expect(preview).toContainText("Le debe S/ 150.00 y Ana le debe S/ 45.00.");
  await expect(preview).toContainText("Pagó S/ 100.00");
  await expect(preview).toContainText("Hecho con PPM");
  const paper = preview.locator(".tema-claro");   // la vista previa
  await expect(paper).toHaveCSS("background-color", "rgb(250, 250, 250)");

  // Imagen
  const png = sheet.getByRole("button", { name: "Descargar imagen" });
  await expect(png).toBeEnabled({ timeout: 15_000 });
  let wait = page.waitForEvent("download");
  await png.click();
  let file = await wait;
  expect(file.suggestedFilename()).toMatch(/^cuentas-luis-perez-\d{4}-\d{2}-\d{2}\.png$/);
  await file.saveAs(test.info().outputPath("cuentas.png"));   // para mirarla a ojo si hace falta
  const image = readFileSync(await file.path());
  expect(image.subarray(1, 4).toString()).toBe("PNG");
  expect(image.readUInt32BE(16)).toBe(1080);                  // el ancho de la imagen
  await expect(sheet.getByRole("status")).toContainText("se descargó");

  // PDF
  await sheet.getByRole("radio", { name: "PDF" }).click();
  const pdf = sheet.getByRole("button", { name: "Descargar PDF" });
  await expect(pdf).toBeEnabled({ timeout: 15_000 });
  wait = page.waitForEvent("download");
  await pdf.click();
  file = await wait;
  expect(file.suggestedFilename()).toMatch(/\.pdf$/);
  await file.saveAs(test.info().outputPath("cuentas.pdf"));
  const doc = readFileSync(await file.path()).toString("latin1");
  expect(doc.startsWith("%PDF-1.4")).toBe(true);
  expect(doc).toContain("/Count 1");
  expect(doc).toContain("/Filter /DCTDecode");

  // Texto, en tu voz
  await sheet.getByRole("radio", { name: "Texto" }).click();
  const text = sheet.getByLabel("Vista previa del texto");
  await expect(text).toContainText("Hola Luis, te paso cómo vamos");
  await expect(text).toContainText("Me debes S/ 150.00");
  await expect(text).toContainText("Me pagaste S/ 100.00 de S/ 250.00");
  await expect(text).toContainText("Yo te debo S/ 45.00");
  await expect(text).toContainText("En total, me debes S/ 105.00.");
  await sheet.getByRole("button", { name: "Copiar texto" }).click();
  await expect(sheet.getByRole("status")).toContainText("Texto copiado.");
  await expect(sheet.getByRole("button", { name: "Descargar imagen" })).toHaveCount(0);
});

test("sin nada pendiente con alguien no hay nada que compartir", async ({ page }) => {
  await readyUser(page);
  const nadie = (await (await page.request.post("/api/partners", { data: { name: "Carla Ríos" } })).json()).id as number;
  await page.goto(`/personas/${nadie}`);
  await expect(page.getByRole("heading", { name: "Carla Ríos" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Compartir sus cuentas" })).toHaveCount(0);
});
