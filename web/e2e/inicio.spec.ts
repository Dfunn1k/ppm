// El Inicio, Más, Mi cuenta y Apariencia de punta a punta.
import { expect, type Page, test } from "@playwright/test";

const PASSWORD = "pan-para-mayo-2026";

async function readyUser(page: Page) {
  const email = `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@prueba.ppm`;
  await page.goto("/crear-cuenta");
  await page.getByLabel("¿Cómo te llamamos?").fill("Ana");
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await page.getByRole("button", { name: "Siguiente" }).click();
  await expect(page.getByRole("heading", { name: "¿Usas otras monedas?" })).toBeVisible();   // el paso 2 ya se dibujó
  await page.getByRole("button", { name: "Siguiente" }).click();
  await page.getByLabel("Lo que hay hoy en Efectivo").fill("1000");
  await page.getByRole("button", { name: "Guardar y empezar" }).click();
  await expect(page).toHaveURL("/inicio");
  return email;
}

async function record(page: Page, body: Record<string, unknown>, categoria: string, monto: string) {
  const kind = body.kind === "income" ? "income" : "expense";
  const cats = (await (await page.request.get(`/api/categories?kind=${kind}`)).json()).groups
    .flatMap((g: { children: { id: number; name: string }[] }) => g.children);
  const efectivo = (await (await page.request.get("/api/accounts")).json()).have[0].id;
  const r = await page.request.post("/api/moves", {
    data: { account_id: efectivo, amount: monto, splits: [{ category_id: cats.find((c: { name: string }) => c.name === categoria).id, amount: monto }], ...body },
  });
  expect(r.ok()).toBeTruthy();
}

test("el Inicio: para mayo, en qué se va la plata y los últimos movimientos", async ({ page }) => {
  await readyUser(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("S/ 1,000.00");
  await expect(page.getByText("Sin movimientos este mes.")).toBeVisible();          // Para mayo chico, aunque esté solo

  await record(page, { kind: "income", ref: "Sueldo" }, "Salario y facturas", "2000");
  await record(page, { kind: "expense", ref: "Mercado" }, "Supermercado y mercado", "300");
  await record(page, { kind: "expense", ref: "Almuerzo" }, "Restaurantes y delivery", "100");
  await record(page, { kind: "expense", ref: "Taxi" }, "Taxi y apps", "100");
  await page.reload();

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("S/ 2,500.00");
  const mayo = page.getByRole("region", { name: "Para mayo" });
  await expect(mayo).toContainText("Creció S/ 1,500.00.");
  await expect(mayo).toContainText("75 %");
  const plata = page.getByRole("region", { name: "En qué se va la plata" });
  const filas = plata.getByRole("link", { name: /S\/ / });
  await expect(filas.first()).toContainText("Comida y bebida");   // la principal suma a sus hijas
  await expect(filas.first()).toContainText("S/ 400.00");
  await expect(page.getByRole("region", { name: "Últimos movimientos" }).getByRole("link", { name: /Taxi/ })).toBeVisible();

  // Otro mes: cambia lo del mes, no lo de hoy
  await page.getByRole("button", { name: /\d{4}$/ }).click();
  await page.getByRole("radio").nth(2).click();
  await expect(mayo).toContainText("Sin movimientos este mes.");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("S/ 2,500.00");
});

test("Editar el Inicio: quitar, mover, cambiar de tamaño, arrastrar y volver al de siempre", async ({ page }) => {
  await readyUser(page);
  for (const ref of ["Uno", "Dos", "Tres", "Cuatro"]) await record(page, { kind: "expense", ref }, "Taxi y apps", "10");
  await page.reload();
  const recientes = page.getByRole("region", { name: "Últimos movimientos" });
  await expect(recientes.getByRole("link", { name: /S\/|10\.00/ })).toHaveCount(2);       // ancho: las que caben enteras (2 en el celular)

  await page.getByRole("button", { name: "Editar el Inicio" }).click();
  const widgets = page.getByRole("list", { name: "Tus widgets" }).getByRole("heading", { level: 2 });
  await expect(widgets).toHaveText(["Pendientes", "Para mayo", "Presupuesto", "En qué se va la plata", "Mis cuentas", "Últimos movimientos"]);
  // Con las flechas: el foco sigue al widget
  await page.getByRole("button", { name: "Subir Últimos movimientos" }).click();
  await expect(page.getByRole("button", { name: "Subir Últimos movimientos" })).toBeFocused();
  await expect(widgets.nth(4)).toHaveText("Últimos movimientos");
  await page.getByRole("radiogroup", { name: "Tamaño de Últimos movimientos" }).getByRole("radio", { name: "Grande" }).click();
  await page.getByRole("button", { name: "Quitar Pendientes" }).click();
  // Arrastrando de la manija: Mis cuentas sobre Últimos movimientos (lejos de los bordes, que desplazan solos)
  await page.locator('[data-widget="recent"]').evaluate((e) => { e.scrollIntoView({ block: "start" }); window.scrollBy(0, -160); });
  const from = (await page.locator('[data-widget="accounts"] [title="Arrastrar"]').boundingBox())!;
  const to = (await page.locator('[data-widget="recent"]').boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width / 2, to.y + 40, { steps: 8 });
  await page.mouse.up();
  await expect(widgets).toHaveText(["Para mayo", "Presupuesto", "En qué se va la plata", "Mis cuentas", "Últimos movimientos"]);
  await page.getByRole("button", { name: "Listo" }).click();

  // Se guardó en la cuenta: sigue igual al recargar
  await page.reload();
  await expect(recientes.getByRole("link", { name: /10\.00/ })).toHaveCount(4);            // grande: hasta 6
  await expect(page.getByRole("region", { name: "Pendientes" })).toHaveCount(0);
  const orden = await page.getByRole("region").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")));
  expect(orden.indexOf("Mis cuentas")).toBeLessThan(orden.indexOf("Últimos movimientos"));
  expect(orden.indexOf("Para mayo")).toBeLessThan(orden.indexOf("Mis cuentas"));

  await page.getByRole("button", { name: "Editar el Inicio" }).click();
  await page.getByRole("button", { name: "Volver al Inicio de siempre" }).click();
  await expect(widgets.first()).toHaveText("Pendientes");
  await expect(page.getByRole("button", { name: "Volver al Inicio de siempre" })).toHaveCount(0);
});

test("la galería: buscar, elegir el pasillo y el tamaño, y agregar un widget del catálogo", async ({ page }) => {
  await readyUser(page);
  await record(page, { kind: "expense", ref: "Menú" }, "Restaurantes y delivery", "15");
  await page.goto("/inicio?editar=1");
  const widgets = page.getByRole("list", { name: "Tus widgets" }).getByRole("heading", { level: 2 });
  await page.getByRole("button", { name: "Agregar un widget" }).click();
  const hoja = page.getByRole("dialog", { name: "Agregar al Inicio" });
  // Los que ya tienes dicen «Ya está»; los demás, su +
  await expect(hoja.getByRole("button", { name: "Agregar Pendientes" })).toHaveCount(0);
  await hoja.getByRole("radio", { name: "El mes" }).click();
  await expect(hoja.getByRole("region", { name: "Personas" })).toHaveCount(0);
  await hoja.getByRole("searchbox", { name: "Buscar un widget" }).fill("salio");      // sin tilde también
  await expect(hoja.getByRole("listitem")).toHaveCount(1);
  await hoja.getByRole("button", { name: "Agregar Entró y salió" }).click();
  // Elegir el tamaño, con la vista previa
  const tam = page.getByRole("dialog", { name: "Entró y salió" });
  await tam.getByRole("radio", { name: "Chico" }).click();
  await tam.getByRole("button", { name: "Agregar al Inicio" }).click();
  await expect(widgets.last()).toHaveText("Entró y salió");
  await expect(page.getByRole("button", { name: "Subir Entró y salió" })).toBeFocused();
  // Uno de un solo tamaño se agrega de una
  await page.getByRole("button", { name: "Agregar un widget" }).click();
  await page.getByRole("dialog", { name: "Agregar al Inicio" }).getByRole("button", { name: "Agregar Edad del dinero" }).click();
  await expect(widgets.last()).toHaveText("Edad del dinero");
  await page.getByRole("button", { name: "Listo" }).click();
  // En el Inicio: el chico con lo que te quedó (− S/ 15.00, sin ingresos)
  await expect(page.getByRole("link", { name: /Te faltó/ })).toContainText("S/ 15.00");
  const me = await (await page.request.get("/api/me")).json();
  expect(me.home_layout.slice(-2)).toEqual([{ id: "flow", size: "s" }, { id: "age", size: "s" }]);
});

test("los que eliges: una etiqueta y una categoría, con cuál y cuándo, y varias del mismo", async ({ page }) => {
  await readyUser(page);
  const viaje = await (await page.request.post("/api/tags", { data: { name: "Viaje Cusco" } })).json();
  await page.request.post("/api/tags", { data: { name: "Boda" } });
  await record(page, { kind: "expense", ref: "Hostal", tag_ids: [viaje.id] }, "Restaurantes y delivery", "410");
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "recent", size: "m" }] } });
  await page.goto("/inicio?editar=1");
  const widgets = page.getByRole("list", { name: "Tus widgets" }).getByRole("heading", { level: 2 });
  // En la galería: el pasillo «Los que eliges», elegir cuál y cuándo; sin elegir no se agrega
  await page.getByRole("button", { name: "Agregar un widget" }).click();
  const hoja = page.getByRole("dialog", { name: "Agregar al Inicio" });
  await hoja.getByRole("radio", { name: "Los que eliges" }).click();
  await hoja.getByRole("button", { name: "Agregar Una etiqueta" }).click();
  const paso = page.getByRole("dialog", { name: "Una etiqueta" });
  await expect(paso.getByRole("button", { name: "Agregar al Inicio" })).toBeDisabled();
  await paso.getByRole("radio", { name: "Este año" }).click();
  await paso.getByRole("radio", { name: "Viaje Cusco" }).click();
  await paso.getByRole("button", { name: "Agregar al Inicio" }).click();
  await expect(widgets.last()).toContainText("Viaje Cusco");
  await expect(page.getByRole("button", { name: "Subir Viaje Cusco" })).toBeFocused();
  // La misma etiqueta otra vez, del mes: la galería no ofrece la que ya está con el mismo cuándo
  await page.getByRole("button", { name: "Agregar un widget" }).click();
  await page.getByRole("dialog", { name: "Agregar al Inicio" }).getByRole("button", { name: "Agregar Una etiqueta" }).click();
  await paso.getByRole("radio", { name: "Este año" }).click();
  await expect(paso.getByRole("radio", { name: "Viaje Cusco" })).toHaveCount(0);
  await paso.getByRole("radio", { name: "Este mes" }).click();
  await paso.getByRole("radio", { name: "Viaje Cusco" }).click();
  await paso.getByRole("radio", { name: "Chico" }).click();
  await paso.getByRole("button", { name: "Agregar al Inicio" }).click();
  await expect(widgets).toHaveCount(3);
  // «Cuál» en Editar: cambiar la del mes a Boda, y el foco vuelve a «Cuál»
  await page.getByRole("listitem").filter({ has: page.getByRole("radio", { name: "Este mes", checked: true }) })
    .getByRole("button", { name: /^Cuál/ }).click();
  await page.getByRole("dialog", { name: "Elige la etiqueta" }).getByRole("radio", { name: "Boda" }).click();
  await expect(widgets.last()).toContainText("Boda");
  await expect(page.getByRole("listitem").last().getByRole("button", { name: /^Cuál/ })).toBeFocused();
  // Una categoría: un grupo entero o una de sus categorías
  await page.getByRole("button", { name: "Agregar un widget" }).click();
  await page.getByRole("dialog", { name: "Agregar al Inicio" }).getByRole("button", { name: "Agregar Una categoría" }).click();
  const cat = page.getByRole("dialog", { name: "Una categoría" });
  await cat.getByRole("searchbox").fill("restaurantes");
  await cat.getByRole("radio", { name: /Restaurantes y delivery/ }).click();
  await cat.getByRole("button", { name: "Agregar al Inicio" }).click();
  await page.getByRole("button", { name: "Listo" }).click();
  const me = await (await page.request.get("/api/me")).json();
  expect(me.home_layout.slice(1).map((w: { id: string; period?: string }) => [w.id, w.period ?? null])).toEqual([
    ["tag", "year"], ["tag", "month"], ["category", null]]);
  // En el Inicio: lo gastado con la etiqueta en el año, y al tocarlo, el reporte con ella abierta
  const año = page.getByRole("link", { name: /^Viaje Cusco/ });
  await expect(año).toContainText("S/ 410.00");
  await expect(año).toContainText("Este año, 1 movimiento");
  await expect(page.getByRole("link", { name: /^Restaurantes y delivery/ })).toContainText("S/ 410.00");
  await año.click();
  await expect(page.getByRole("button", { name: /Viaje Cusco/ })).toHaveAttribute("aria-expanded", "true");
});

test("los que piden una consulta: lo que viene, el calendario, registrar rápido y lo compartido", async ({ page }) => {
  await readyUser(page);
  // En la zona de la persona (Lima), no en la del equipo: de noche en UTC ya es mañana y la pollada «de hoy» quedaba en el futuro
  const iso = (n: number) => new Date(Date.now() + n * 86_400_000).toLocaleDateString("sv-SE", { timeZone: "America/Lima" });
  const cats = (await (await page.request.get("/api/categories?kind=expense")).json()).groups
    .flatMap((g: { children: { id: number; name: string }[] }) => g.children);
  const cat = (name: string) => cats.find((c: { name: string }) => c.name === name).id;
  const efectivo = (await (await page.request.get("/api/accounts")).json()).have[0].id;
  // Netflix se repite cada mes desde dentro de 5 días
  const rec = await (await page.request.post("/api/recurring", { data: {
    move: { kind: "expense", account_id: efectivo, amount: "44.90", ref: "Netflix", splits: [{ category_id: cat("Software y apps"), amount: "44.90" }] },
    rule: { interval: "month", start: iso(5) }, mode: "reminder" } })).json();
  // El menú de siempre, tres veces
  for (const d of [-1, -2, -4]) {
    await page.request.post("/api/moves", { data: { kind: "expense", account_id: efectivo, amount: "15.00", ref: "Menú", date: iso(d),
      splits: [{ category_id: cat("Restaurantes y delivery"), amount: "15.00" }] } });
  }
  // Una pollada con Luis: tu parte 40 de 80
  const luis = (await (await page.request.post("/api/partners", { data: { name: "Luis Pérez" } })).json()).id;
  await page.request.post("/api/moves", { data: { kind: "expense", account_id: efectivo, amount: "80.00", ref: "Pollada", date: iso(0),
    splits: [{ category_id: cat("Restaurantes y delivery"), amount: "40.00" }, { partner_id: luis, amount: "40.00" }] } });
  await page.request.patch("/api/me", { data: { home_layout: [
    { id: "upcoming", size: "m" }, { id: "calendar", size: "m" }, { id: "quick", size: "m" }, { id: "shared", size: "m" }] } });
  await page.goto("/inicio");

  const viene = page.getByRole("region", { name: "Lo que viene" });
  await expect(viene.getByRole("link", { name: /Netflix/ })).toHaveAttribute("href", `/recurrentes/${rec.id}`);
  await expect(viene).toContainText("− 44.90");
  // El calendario: el día de Netflix tiene algo; al tocarlo, se abre en una hoja (en el celular no cabe abajo)
  const cal = page.getByRole("region", { name: "Calendario del mes" });
  await cal.getByRole("button", { name: new RegExp(`^\\S+ ${Number(iso(5).slice(8))} de .*: 1 cosa`) }).click();
  const hoja = page.getByRole("dialog");
  await expect(hoja.getByRole("link", { name: /Netflix/ })).toHaveAttribute("href", `/recurrentes/${rec.id}`);
  await page.keyboard.press("Escape");
  await expect(hoja).toHaveCount(0);
  // Lo compartido: tu parte y lo que te deben
  const comp = page.getByRole("region", { name: /Lo compartido/ });
  await expect(comp.getByRole("link", { name: /Pollada/ })).toContainText("Con Luis Pérez");
  await expect(comp).toContainText("De esto te deben");
  // Registrar rápido: el menú ya lleno, con el monto marcado; un toque más y se guarda
  await page.getByRole("region", { name: "Registrar rápido" }).getByRole("button", { name: /Menú/ }).click();
  await expect(page).toHaveURL("/registrar");
  await expect(page.getByRole("textbox", { name: "¿Cuánto gastaste?" })).toHaveValue("15.00");
  await page.getByRole("button", { name: "Registrar gasto" }).click();
  await expect(page).toHaveURL("/movimientos");
  const f = await (await page.request.get("/api/home/frequent")).json();
  expect([f[0].ref, f[0].count, f[0].account_id]).toEqual(["Menú", 4, efectivo]);
});

test("con el widget Por clasificar, Pendientes no lo repite", async ({ page }) => {
  await readyUser(page);
  await page.goto("/registrar");
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("48.90");
  await page.getByRole("button", { name: /En qué/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: /Lo clasifico después/ }).click();
  await page.getByRole("button", { name: "Registrar gasto" }).click();
  await expect(page).toHaveURL("/movimientos");
  await page.goto("/inicio");
  await expect(page.getByRole("region", { name: "Pendientes" }).getByRole("link", { name: /por clasificar/ })).toBeVisible();
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "pending", size: "m" }, { id: "unclassified", size: "s" }] } });
  await page.reload();
  const widget = page.getByRole("link", { name: /^Por clasificar/ });
  await expect(widget).toContainText("1");
  await widget.click();
  await expect(page).toHaveURL("/por-clasificar");
  await page.goBack();
  await expect(page.getByRole("region", { name: "Pendientes" })).toHaveCount(0);           // solo tenía ese aviso
});

test("el aviso de los por confirmar lleva al movimiento", async ({ page }) => {
  await readyUser(page);
  await record(page, { kind: "expense", ref: "Luz", pending: true }, "Servicios", "80");
  await page.reload();
  await page.getByRole("region", { name: "Pendientes" }).getByRole("link", { name: /1 movimiento por confirmar/ }).click();
  await expect(page).toHaveURL(/\/movimientos\/\d+$/);
  await expect(page.getByText("Luz").first()).toBeVisible();
});

test("Apariencia: el tema y el acento se ven al instante y quedan guardados", async ({ page }) => {
  await readyUser(page);
  await page.getByRole("link", { name: "Más" }).click();
  await page.getByRole("link", { name: /Apariencia/ }).click();
  await page.getByRole("radio", { name: "Oscuro" }).click();
  await page.getByRole("radio", { name: "Morado" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-accent", "morado");

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-accent", "morado");
  await expect(page.getByRole("radio", { name: "Morado" })).toHaveAttribute("aria-checked", "true");
});

test("Mi cuenta: cambiar la contraseña y cerrar sesión", async ({ page }) => {
  const email = await readyUser(page);
  await page.goto("/mas/cuenta");
  await page.getByRole("button", { name: /Cambiar contraseña/ }).click();
  const hoja = page.getByRole("dialog");
  await hoja.getByLabel("Contraseña actual").fill("no-es-esta");
  await hoja.getByLabel("Contraseña nueva").fill("otra-frase-larga");
  await hoja.getByRole("button", { name: "Guardar contraseña" }).click();
  await expect(hoja.getByText("No es tu contraseña actual")).toBeVisible();
  await hoja.getByLabel("Contraseña actual").fill(PASSWORD);
  await hoja.getByRole("button", { name: "Guardar contraseña" }).click();
  await expect(page.getByRole("status")).toContainText("Contraseña cambiada");

  await page.getByRole("button", { name: "Cerrar sesión", exact: true }).click();
  await expect(page).toHaveURL("/entrar");
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill("otra-frase-larga");
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page).toHaveURL("/inicio");
});
