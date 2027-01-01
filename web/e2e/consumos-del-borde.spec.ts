// Los consumos del borde: una compra de los últimos días que el estado de cuenta no trae pasa al ciclo
// siguiente con su misma fecha. Y el corte se dice «cerca del» hasta que el banco lo confirma.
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

test("una compra de los últimos días que el banco no trae sale en el próximo estado", async ({ page }) => {
  await readyUser(page);
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: 23, credit_limit: "7010.91", brand: "Visa", last4: "1111" },
  });
  const card = (await r.json()).account.id as number;
  const groups = (await (await page.request.get("/api/categories?kind=expense")).json()).groups as { children: { id: number; name: string }[] }[];
  const hogar = groups.flatMap((g) => g.children).find((k) => k.name === "Hogar")!.id;
  for (const [ref, amount, date] of [["Ferretería", "300.00", "2026-10-24"], ["Cine Tres", "126.00", "2026-10-06"]]) {
    await page.request.post("/api/moves", {
      data: { kind: "expense", account_id: card, amount, date, ref, splits: [{ category_id: hogar, amount }] },
    });
  }

  await page.goto(`/tarjetas/${card}`);
  await expect(page.getByText(/^Cierra cerca del 23 /).first()).toBeVisible();
  await page.screenshot({ path: `test-results/corte-estimado-${test.info().project.name}.png`, fullPage: true });

  const pdf = readFileSync(new URL("./fixtures/bcp_visa_2026-10_con_clave.pdf", import.meta.url));
  await page.getByLabel("PDF del estado de cuenta").setInputFiles({ name: "EECC_VISA.pdf", mimeType: "application/pdf", buffer: pdf });
  await page.getByLabel("Contraseña del PDF").fill("pan-2026");
  await page.getByRole("button", { name: "Abrir e importar" }).click();
  await expect(page).toHaveURL(`/tarjetas/${card}/estado/2026-10-25`);

  const pasan = page.getByRole("region", { name: "Salen en el próximo estado" });
  await expect(pasan).toContainText("Ferretería");
  await expect(pasan).toContainText("24 oct");
  await expect(pasan).not.toContainText("Cine Tres");
  await expect(page.getByRole("region", { name: "De PPM, sin par en el banco" })).toHaveCount(0);
  await pasan.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `test-results/consumos-del-borde-${test.info().project.name}.png` });

  // Su fecha no cambió, y el ciclo que cerró ya dice el día del banco
  await pasan.getByRole("link").click();
  await expect(page.getByText(/24 (de )?oct/).first()).toBeVisible();
  await page.goto(`/tarjetas/${card}`);
  await expect(async () => {
    const cerro = page.getByText(/el 25 oct/).first();
    if (!(await cerro.isVisible())) await page.getByRole("button", { name: "Ciclo anterior" }).click();
    await expect(cerro).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 15000 });
});
