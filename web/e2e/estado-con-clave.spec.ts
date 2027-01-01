// Un estado de cuenta con contraseña (boceto Caso47): PPM la pide en una hoja, avisa si no es esa sin tener
// que elegir el archivo otra vez, y con la correcta abre la conciliación. El PDF de prueba es inventado.
import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

async function readyUser(page: Page) {
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana");
  await page.getByLabel("Correo").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`);
  await page.getByLabel("Contraseña", { exact: true }).fill("pan-para-mayo-2026");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();   // el paso 2 ya se dibujó
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("500");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
}

test("un PDF con contraseña: la pide, se corrige y abre la conciliación", async ({ page }) => {
  await readyUser(page);
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: 25, credit_limit: "7010.91", brand: "Visa", last4: "1111" },
  });
  const card = (await r.json()).account.id as number;
  const pdf = readFileSync(new URL("./fixtures/bcp_visa_2026-10_con_clave.pdf", import.meta.url));

  await page.goto(`/tarjetas/${card}`);
  const input = page.getByLabel("PDF del estado de cuenta");
  await input.setInputFiles({ name: "EECC_VISA.pdf", mimeType: "application/pdf", buffer: pdf });
  const sheet = page.getByRole("dialog", { name: "Este PDF tiene contraseña" });
  await expect(sheet.getByText("EECC_VISA.pdf")).toBeVisible();
  const open = sheet.getByRole("button", { name: "Abrir e importar" });
  await expect(open).toBeDisabled();
  await page.screenshot({ path: `test-results/clave-pide-${test.info().project.name}.png` });

  // Cerrarla no deja nada: se vuelve a elegir el archivo
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await input.setInputFiles({ name: "EECC_VISA.pdf", mimeType: "application/pdf", buffer: pdf });

  const field = sheet.getByLabel("Contraseña del PDF");
  await field.fill("otra");
  await open.click();
  await expect(sheet.getByText("Esa no es la contraseña de este PDF")).toBeVisible();
  await expect(field).toBeFocused();
  await page.screenshot({ path: `test-results/clave-mal-${test.info().project.name}.png` });

  await field.fill("pan-2026");
  await field.press("Enter");
  await expect(page).toHaveURL(`/tarjetas/${card}/estado/2026-10-25`);
  await expect(sheet).toHaveCount(0);
});
