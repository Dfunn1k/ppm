// Si una pantalla falla al dibujarse, no queda la página en blanco: dice qué pasó y cómo seguir, y el
// riel de la computadora sigue ahí.
import { expect, type Page, test } from "@playwright/test";

async function readyUser(page: Page) {
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana");
  await page.getByLabel("Correo").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`);
  await page.getByLabel("Contraseña", { exact: true }).fill("pan-para-mayo-2026");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
}

test("una pantalla que falla se explica y se puede seguir", async ({ page }) => {
  await readyUser(page);
  const failed = page.getByRole("heading", { name: "Esta pantalla falló" });
  // Una respuesta que la pantalla no espera: al dibujarla, falla
  await page.route("**/api/partners/overview*", (r) => r.fulfill({ json: { people: 7, owes_me: 7, i_owe: 7, custody: 7 } }));
  await page.goto("/personas");
  await expect(failed).toBeVisible({ timeout: 15_000 });
  await page.screenshot({ path: "test-results/error-celular.png" });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/personas");
  await expect(failed).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("navigation").getByRole("link", { name: /Movimientos/ })).toBeVisible();
  await page.screenshot({ path: "test-results/error-escritorio.png" });

  await page.getByRole("link", { name: "Ir al Inicio" }).click();
  await expect(page).toHaveURL("/inicio");
  await expect(failed).toHaveCount(0);

  await page.goto("/personas");
  await expect(failed).toBeVisible({ timeout: 15_000 });
  await page.unroute("**/api/partners/overview*");
  await page.getByRole("button", { name: "Volver a cargar" }).click();
  await expect(page.getByRole("heading", { name: "Personas" })).toBeVisible();
  await expect(failed).toHaveCount(0);
});
