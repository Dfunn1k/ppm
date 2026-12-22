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

/** Los widgets en Editar, en orden: cada uno es un botón «Nombre, lugar i de n» (el que se toma para moverlo). */
const enEditar = (page: Page) => page.getByRole("list", { name: "Tus widgets" }).getByRole("button", { name: /, lugar \d+ de \d+$/ });
const nombres = (page: Page) => () => enEditar(page).evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")!.replace(/, lugar.*$/, "")));
const tomar = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^${name}, lugar`) });

test("Editar el Inicio: en el mismo Inicio, quitar, mover, cambiar de tamaño, arrastrar y volver al de siempre", async ({ page }) => {
  await readyUser(page);
  for (const ref of ["Uno", "Dos", "Tres", "Cuatro"]) await record(page, { kind: "expense", ref }, "Taxi y apps", "10");
  await page.reload();
  const recientes = page.getByRole("region", { name: "Últimos movimientos" });
  await expect(recientes.getByRole("link", { name: /S\/|10\.00/ })).toHaveCount(2);       // ancho: las que caben enteras (2 en el celular)

  await page.getByRole("button", { name: "Editar el Inicio" }).click();
  await expect(page).toHaveURL(/editar=1/);
  await expect(page.getByText("Lo que realmente tengo hoy")).toBeVisible();              // es el mismo Inicio
  await expect.poll(nombres(page)).toEqual(["Pendientes", "Para mayo", "Presupuesto", "En qué se va la plata", "Mis cuentas", "Últimos movimientos"]);
  // El menú de la esquina: mover un lugar y cambiar el tamaño
  await page.getByRole("button", { name: "Tamaño y más de Últimos movimientos" }).click();
  const menu = page.getByRole("dialog", { name: "Últimos movimientos" });
  await menu.getByRole("button", { name: "Mover antes" }).click();
  await expect(menu).toContainText("Está en el lugar 5 de 6.");
  await menu.getByRole("radiogroup", { name: "Tamaño de Últimos movimientos" }).getByRole("radio", { name: "Grande" }).click();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Tamaño y más de Últimos movimientos" })).toBeFocused();   // el foco vuelve a la esquina
  // Con teclado: Espacio lo toma, una flecha lo mueve y Espacio lo suelta
  await tomar(page, "Últimos movimientos").focus();
  await page.keyboard.press("Space");
  const voz = page.locator("[id^=DndLiveRegion]");                      // lo que dice el lector
  await expect(voz).toHaveText("Tomaste Últimos movimientos, lugar 5 de 6.");
  await page.keyboard.press("ArrowUp");
  await expect(voz).toHaveText("Últimos movimientos, lugar 4 de 6.");
  await page.keyboard.press("Space");
  await expect(voz).toHaveText("Soltaste Últimos movimientos en el lugar 4 de 6.");
  await expect.poll(async () => (await nombres(page)()).indexOf("Últimos movimientos")).toBe(3);
  // Quitar: el foco pasa al que quedó en su lugar
  await page.getByRole("button", { name: "Quitar Pendientes" }).click();
  await expect(tomar(page, "Para mayo")).toBeFocused();
  // Arrastrando con el mouse: Mis cuentas sobre Últimos movimientos
  await page.getByRole("button", { name: "Tamaño y más de Últimos movimientos" }).click();
  await page.getByRole("dialog", { name: "Últimos movimientos" }).getByRole("button", { name: "Mover después" }).click();
  await page.getByRole("dialog", { name: "Últimos movimientos" }).getByRole("button", { name: "Mover después" }).click();
  await page.keyboard.press("Escape");
  await expect.poll(nombres(page)).toEqual(["Para mayo", "Presupuesto", "En qué se va la plata", "Mis cuentas", "Últimos movimientos"]);
  await page.locator('[data-widget="recent"]').scrollIntoViewIfNeeded();
  const from = (await tomar(page, "Mis cuentas").boundingBox())!;
  const to = (await page.locator('[data-widget="spending"]').boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2 - 20, { steps: 4 });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 12 });
  await page.mouse.up();
  await expect.poll(nombres(page)).toEqual(["Para mayo", "Presupuesto", "Mis cuentas", "En qué se va la plata", "Últimos movimientos"]);
  await page.getByRole("button", { name: "Listo" }).click();
  await expect(page).not.toHaveURL(/editar/);

  // Se guardó en la cuenta: sigue igual al recargar
  await page.reload();
  await expect(recientes.getByRole("link", { name: /10\.00/ })).toHaveCount(4);            // grande: hasta 6
  await expect(page.getByRole("region", { name: "Pendientes" })).toHaveCount(0);
  const orden = await page.getByRole("region").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")));
  expect(orden.indexOf("Mis cuentas")).toBeLessThan(orden.indexOf("En qué se va la plata"));

  await page.getByRole("button", { name: "Editar el Inicio" }).click();
  await page.getByRole("button", { name: "Volver al Inicio de siempre" }).click();
  await expect.poll(async () => (await nombres(page)())[0]).toBe("Pendientes");
  await expect(page.getByRole("button", { name: "Volver al Inicio de siempre" })).toHaveCount(0);
});

test("la galería: buscar, elegir el pasillo y el tamaño, y agregar un widget del catálogo", async ({ page }) => {
  await readyUser(page);
  await record(page, { kind: "expense", ref: "Menú" }, "Restaurantes y delivery", "15");
  await page.goto("/inicio?editar=1");
  await page.getByRole("button", { name: "Agregar", exact: true }).click();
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
  await expect.poll(async () => (await nombres(page)()).at(-1)).toBe("Entró y salió");
  await expect(tomar(page, "Entró y salió")).toBeFocused();
  // Uno de un solo tamaño se agrega de una
  await page.getByRole("button", { name: "Agregar", exact: true }).click();
  await page.getByRole("dialog", { name: "Agregar al Inicio" }).getByRole("button", { name: "Agregar Edad del dinero" }).click();
  await expect.poll(async () => (await nombres(page)()).at(-1)).toBe("Edad del dinero");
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
  // En la galería: el pasillo «Los que eliges», elegir cuál y cuándo; sin elegir no se agrega
  await page.getByRole("button", { name: "Agregar", exact: true }).click();
  const hoja = page.getByRole("dialog", { name: "Agregar al Inicio" });
  await hoja.getByRole("radio", { name: "Los que eliges" }).click();
  await hoja.getByRole("button", { name: "Agregar Una etiqueta" }).click();
  const paso = page.getByRole("dialog", { name: "Una etiqueta" });
  await expect(paso.getByRole("button", { name: "Agregar al Inicio" })).toBeDisabled();
  await paso.getByRole("radio", { name: "Este año" }).click();
  await paso.getByRole("radio", { name: "Viaje Cusco" }).click();
  await paso.getByRole("button", { name: "Agregar al Inicio" }).click();
  await expect.poll(async () => (await nombres(page)()).at(-1)).toBe("Viaje Cusco");
  await expect(tomar(page, "Viaje Cusco")).toBeFocused();
  // La misma etiqueta otra vez, del mes: la galería no ofrece la que ya está con el mismo cuándo
  await page.getByRole("button", { name: "Agregar", exact: true }).click();
  await page.getByRole("dialog", { name: "Agregar al Inicio" }).getByRole("button", { name: "Agregar Una etiqueta" }).click();
  await paso.getByRole("radio", { name: "Este año" }).click();
  await expect(paso.getByRole("radio", { name: "Viaje Cusco" })).toHaveCount(0);
  await paso.getByRole("radio", { name: "Este mes" }).click();
  await paso.getByRole("radio", { name: "Viaje Cusco" }).click();
  await paso.getByRole("radio", { name: "Chico" }).click();
  await paso.getByRole("button", { name: "Agregar al Inicio" }).click();
  await expect(enEditar(page)).toHaveCount(3);
  // «Cuál», en el menú de la esquina: cambiar la del mes (la última) a Boda
  await page.getByRole("button", { name: "Tamaño y más de Viaje Cusco" }).last().click();
  const menu = page.getByRole("dialog", { name: "Viaje Cusco" });
  await expect(menu.getByRole("radio", { name: "Este mes" })).toBeChecked();
  await menu.getByRole("button", { name: /^Cuál/ }).click();
  await page.getByRole("dialog", { name: "Elige la etiqueta" }).getByRole("radio", { name: "Boda" }).click();
  await expect.poll(async () => (await nombres(page)()).at(-1)).toBe("Boda");
  await page.keyboard.press("Escape");
  // Una categoría: un grupo entero o una de sus categorías
  await page.getByRole("button", { name: "Agregar", exact: true }).click();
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
  await expect(año).toContainText("este año, 1 movimiento");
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
    { id: "upcoming", size: "l" }, { id: "calendar", size: "m" }, { id: "quick", size: "m" }, { id: "shared", size: "m" }] } });
  await page.goto("/inicio");

  const viene = page.getByRole("region", { name: "Lo que viene" });
  await expect(viene.getByRole("link", { name: /Netflix/ })).toHaveAttribute("href", `/recurrentes/${rec.id}`);
  await expect(viene).toContainText("− 44.90");
  // En grande (boceto Caso39): la hojita con el día, cuánto falta, el grupo y lo neto de los 30 días
  await expect(viene.getByRole("heading", { name: "Esta semana" })).toBeVisible();
  await expect(viene.getByRole("link", { name: /Netflix/ })).toContainText(`${Number(iso(5).slice(8))}`);
  await expect(viene.getByRole("link", { name: /Netflix/ })).toContainText("En 5 días");
  await expect(viene).toContainText(/Todo hasta el \d+ \w+− S\/ 44\.90/);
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
  await expect(widget).toContainText(/Desde el \d+ \w+Clasificar/);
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

test("en el celular, mantener presionado un widget entra a Editar y lo toma; un toque corto lo abre", async ({ page }) => {
  await readyUser(page);
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "saved", size: "s" }, { id: "age", size: "s" }, { id: "recent", size: "m" }] } });
  await page.goto("/inicio");
  await expect(page.locator("[data-board]")).toBeVisible();   // el tablero que se arrastra llega justo después de pintar
  const mayo = (await page.getByRole("region", { name: "Para mayo" }).boundingBox())!;
  const cdp = await page.context().newCDPSession(page);
  const touch = (type: "touchStart" | "touchMove" | "touchEnd", x?: number, y?: number) =>
    cdp.send("Input.dispatchTouchEvent", { type, touchPoints: x === undefined ? [] : [{ x, y: y! }] });
  const x = mayo.x + mayo.width / 2;
  const y = mayo.y + mayo.height / 2;
  await touch("touchStart", x, y);
  await page.waitForTimeout(700);                                                    // medio segundo, y un poco más
  await expect(page).toHaveURL(/editar=1/);
  // Arriba apareció la barra de Editar: lo de abajo se acomoda, y se mide donde quedó
  await page.waitForTimeout(300);
  const reciente = (await page.locator('[data-widget="recent"]').boundingBox())!;
  // Sin soltar: lo lleva sobre Últimos movimientos
  for (let k = 1; k <= 10; k++) await touch("touchMove", x, y + ((reciente.y + reciente.height / 2 - y) * k) / 10);
  await page.waitForTimeout(300);
  await touch("touchEnd");
  await expect.poll(nombres(page)).toEqual(["Edad del dinero", "Últimos movimientos", "Para mayo"]);
  await page.getByRole("button", { name: "Listo" }).click();
  // Un toque corto sigue abriendo lo que muestra
  await page.getByRole("region", { name: "Últimos movimientos" }).getByRole("link", { name: "Ver todos" }).tap();
  await expect(page).toHaveURL("/movimientos");
});

test("el mes en grande: lo gastado, qué parte es cada categoría y el gasto de cada día hasta hoy", async ({ page }) => {
  await readyUser(page);
  await record(page, { kind: "expense", ref: "Luz" }, "Servicios", "80");
  await record(page, { kind: "expense", ref: "Menú" }, "Restaurantes y delivery", "20");
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "spending", size: "l" }, { id: "daily", size: "l" }, { id: "compare", size: "s" }] } });
  await page.goto("/inicio");
  const plata = page.getByRole("region", { name: "En qué se va la plata" });
  await expect(plata).toContainText("S/ 100.00gastaste este mes");
  await expect(plata).toContainText("80 %");
  await expect(plata).toContainText("20 %");
  // Gasto día a día: el primer día del mes, hoy y el último, para ubicarse
  const diario = page.getByRole("link", { name: /^Gasto día a día/ });
  await expect(diario).toContainText(/^Gasto día a día1 \w+/);
  await expect(diario).toContainText("El día que más");
  // Este mes y el pasado, en chico: sin mes pasado no hay con qué comparar
  await expect(page.getByRole("link", { name: /^Gastaste/ })).toContainText("Sin datos de");
});

test("tu plata y personas: lo que te deben en grande y una categoría con sus últimos gastos", async ({ page }) => {
  await readyUser(page);
  await record(page, { kind: "expense", ref: "Plaza Vea" }, "Supermercado y mercado", "80");
  const efectivo = (await (await page.request.get("/api/accounts")).json()).have[0].id;
  const luis = (await (await page.request.post("/api/partners", { data: { name: "Luis Pérez" } })).json()).id;
  await page.request.post("/api/moves", { data: { kind: "lend", account_id: efectivo, amount: "50", partner_id: luis, splits: [], lines: [] } });
  const comida = (await (await page.request.get("/api/categories?kind=expense")).json()).groups.find((g: { name: string }) => g.name === "Comida y bebida").id;
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "people", size: "s" }, { id: "category", size: "m", ref: comida }] } });
  await page.goto("/inicio");
  const personas = page.getByRole("link", { name: /^Personas/ });
  await expect(personas).toContainText("S/ 50");
  await expect(personas).toContainText("te deben");
  // La categoría en ancho: la frase al lado del número y debajo el gasto, en una fila corta
  const categoria = page.getByRole("link", { name: /^Comida y bebida/ });
  await expect(categoria).toContainText("S/ 80.00en ");
  await expect(categoria).toContainText("Plaza Vea");
});
