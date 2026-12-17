// Tarjetas de punta a punta: el alta con lo que toca pagar y la fecha de pago, un gasto en cuotas,
// pagarla un bolsillo a la vez y las cuotas de antes de PPM.
import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

import { pickDate } from "./fechas";

const lima = (offsetDays: number) =>
  new Date(Date.now() + offsetDays * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" });
// El corte de la tarjeta de prueba fue hace 3 días
const CORTE = lima(-3);
const CORTE_DIA = Number(CORTE.slice(8));

/** Una persona lista: Perú con dólares, Efectivo S/ 500 y BCP S/ 1,000. */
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
  const banks = (await (await page.request.get("/api/catalog")).json()).banks as { id: number; name: string }[];
  await page.request.post("/api/accounts/bank", {
    data: { name: "BCP", currency: "PEN", bank_id: banks.find((b) => b.name === "BCP")!.id, opening: { amount: "1000" } },
  });
}

/** Una tarjeta por la API, con lo que toca pagar en soles. Devuelve su id. */
async function card(page: Page, toPay = "0") {
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa BBVA", closing_day: CORTE_DIA, credit_limit: "5000", brand: "Visa", last4: "4417",
            to_pay: [{ currency: "PEN", amount: toPay }] },
  });
  expect(r.status()).toBe(201);
  return (await r.json()).account.id as number;
}

test("crear una tarjeta con lo que toca pagar y escribir después la fecha de pago", async ({ page }) => {
  await readyUser(page);
  await page.goto("/cuentas");
  await page.getByRole("link", { name: "Nueva cuenta" }).click();
  await page.getByRole("link", { name: /Tarjeta de crédito/ }).click();
  await expect(page).toHaveURL("/cuentas/nueva/tarjeta");
  await page.getByRole("button", { name: /^Banco/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: "BBVA" }).click();
  await expect(page.getByLabel("Nombre")).toHaveValue("Visa BBVA");
  await page.getByLabel("Últimos 4").fill("4417");
  await page.getByLabel("Día de corte").fill(String(CORTE_DIA));
  await page.getByLabel(/Línea de crédito/).fill("5,000");
  await page.getByRole("textbox", { name: "¿Cuánto toca pagar?" }).fill("1284.90");
  await page.getByRole("button", { name: "Crear tarjeta" }).click();

  await expect(page).toHaveURL(/\/tarjetas\/\d+$/);
  await expect(page.getByRole("heading", { name: "Visa BBVA" })).toBeVisible();
  await expect(page.getByText("S/ 1,284.90").first()).toBeVisible();
  await expect(page.getByText("Falta la fecha de pago.")).toBeVisible();
  await page.getByRole("button", { name: "Escribir fecha de pago" }).click();
  await pickDate(page, /Último día de pago/, lima(10));
  await page.getByRole("button", { name: "Guardar fecha" }).click();
  await expect(page.getByText(/Pagar antes del: .*, Faltan: 10 días/)).toBeVisible();

  await page.goto("/cuentas");
  await expect(page.getByRole("link", { name: /Visa BBVA/ })).toContainText("Pagar S/ 1,284.90 antes del");

  // En el Inicio (boceto Caso39): lo que pagas, cuándo y cuánto de la línea usas
  await page.request.patch("/api/me", { data: { home_layout: [{ id: "cards", size: "l" }] } });
  await page.goto("/inicio");
  const tarjetas = page.getByRole("region", { name: "Mis tarjetas" });
  await expect(tarjetas.getByRole("link", { name: /Visa BBVA/ })).toContainText("S/ 1,284.90");
  await expect(tarjetas).toContainText("Usas 26 %");
  await expect(tarjetas.getByRole("meter", { name: "Visa BBVA usa el 26 % de su línea" })).toBeVisible();
  await expect(tarjetas).toContainText("Te quedan S/ 3,715.10 de línea.");
});

test("un gasto con tarjeta en 6 cuotas: cada cuota se factura en su corte", async ({ page }) => {
  await readyUser(page);
  const id = await card(page);
  await page.goto(`/registrar?cuenta=${id}`);
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("1200");
  await page.getByRole("button", { name: /En qué/ }).first().click();
  await page.getByRole("dialog").getByRole("radio", { name: "Hogar" }).click();
  await page.getByLabel("Nota").fill("Televisor");
  await page.getByRole("switch", { name: /En cuotas/ }).check();
  await expect(page.getByRole("status")).toContainText("Cuotas: 6 de S/ 200.00");
  await page.getByRole("button", { name: "Registrar gasto en 6 cuotas" }).click();
  await expect(page).toHaveURL("/movimientos");

  await page.goto(`/tarjetas/${id}`);
  const cuota = page.getByRole("region", { name: "Cuotas por venir" }).getByRole("link", { name: /Televisor/ });
  await expect(cuota).toContainText("S/ 1,200.00");
  await cuota.click();
  await expect(page.getByText("6 cuotas: 0 facturadas")).toBeVisible();
  await expect(page.getByRole("link", { name: "Editar" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Borrar la compra y sus cuotas" })).toBeVisible();
});

test("un reembolso entra a la tarjeta, en soles o en dólares, y baja lo que debes", async ({ page }) => {
  await readyUser(page);
  const id = await card(page);
  const status = async () => ((await (await page.request.get(`/api/cards/${id}`)).json()).status as
    { currency: string; total_debt: string }[]).reduce((o, s) => ({ ...o, [s.currency]: s.total_debt }), {} as Record<string, string>);
  await page.goto(`/registrar?cuenta=${id}`);
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("200");
  await page.getByRole("button", { name: /En qué/ }).first().click();
  await page.getByRole("dialog").getByRole("radio", { name: "Hogar" }).click();
  await page.getByRole("button", { name: "Registrar gasto" }).click();
  await expect(page).toHaveURL("/movimientos");

  // La tarjeta está entre las cuentas de «Entra a» (decisión «Reembolso a la tarjeta»)
  await page.goto("/registrar/reembolso");
  await page.getByRole("button", { name: /^Entra a/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: /Visa BBVA/ }).click();
  await page.getByRole("textbox", { name: "¿Cuánto te devolvieron?" }).fill("50");
  await page.getByRole("button", { name: /De qué gasto/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: "Hogar" }).click();
  await expect(page.getByText("y lo que debes en la tarjeta, también")).toBeVisible();
  await page.getByRole("button", { name: "Registrar reembolso" }).click();
  await expect(page).toHaveURL("/movimientos");
  expect((await status())["PEN"]).toBe("150.00");

  // En dólares: la moneda se elige como en un gasto con tarjeta
  await page.goto(`/registrar/reembolso?cuenta=${id}`);
  await expect(page.getByRole("button", { name: /^Entra a/ })).toContainText("Visa BBVA");
  await page.getByRole("radio", { name: "Dólares" }).click();
  await page.getByRole("textbox", { name: "¿Cuánto te devolvieron?" }).fill("10");
  await page.getByRole("button", { name: /De qué gasto/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: "Hogar" }).click();
  await page.getByLabel("Tipo de cambio").fill("3.750");
  await page.getByRole("button", { name: "Registrar reembolso" }).click();
  await expect(page).toHaveURL("/movimientos");
  expect((await status())["USD"]).toBe("-10.00");
});

test("pagar la tarjeta desde el banco deja nada por pagar", async ({ page }) => {
  await readyUser(page);
  const id = await card(page, "300");
  await page.goto(`/tarjetas/${id}`);
  await page.getByRole("link", { name: "Pagar tarjeta" }).click();
  // Como en el banco: «Total del mes» viene elegido; «Otro monto» abre el campo
  await expect(page.getByRole("radio", { name: "Total del mes" })).toBeChecked();
  await page.getByRole("radio", { name: "Otro monto" }).click();
  await page.getByRole("textbox", { name: "Otro monto" }).fill("120");
  await expect(page.getByRole("button", { name: "Pagar S/ 120.00" })).toBeVisible();
  await page.getByRole("button", { name: "Pagar toda la deuda" }).click();
  await expect(page.getByRole("textbox", { name: "Otro monto" })).toHaveValue("300.00");
  await page.getByRole("radio", { name: "Total del mes" }).click();
  await page.getByRole("button", { name: "Pagar S/ 300.00" }).click();

  await expect(page).toHaveURL(`/tarjetas/${id}`);
  await expect(page.getByText("Nada por pagar ahora")).toBeVisible();
  await page.goto("/cuentas");
  await expect(page.getByRole("link", { name: /BCP.*S\/ 700\.00/ })).toBeVisible();
});

test("sin dólares, la deuda en dólares lleva a comprarlos primero", async ({ page }) => {
  await readyUser(page);
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa BBVA", closing_day: CORTE_DIA, credit_limit: "5000",
            to_pay: [{ currency: "PEN", amount: "0" }, { currency: "USD", amount: "45", rate: "3.762" }] },
  });
  const id = (await r.json()).account.id as number;
  await page.goto(`/tarjetas/${id}/pagar?moneda=USD`);
  await expect(page.getByRole("alert")).toContainText("No tienes una cuenta en dólares con plata");
  await expect(page.getByRole("link", { name: "Comprar dólares" })).toBeVisible();
});

test("las cuotas de antes de PPM no son gasto y se facturan desde el próximo corte", async ({ page }) => {
  await readyUser(page);
  const id = await card(page);
  await page.goto(`/tarjetas/${id}`);
  await page.getByRole("link", { name: "Cuotas de antes de PPM" }).click();
  await page.getByLabel("¿Qué compraste?").fill("Laptop");
  await page.getByLabel("¿Cuánto es el capital de cada cuota?").fill("250");
  await expect(page.getByRole("status")).toContainText("Le debes S/ 1,000.00 al banco por laptop");
  await expect(page.getByRole("status")).toContainText("Las cuotas 1 a 4 de 4");
  // Era de 6: cada cuota con su número real (decisión «Cuotas de antes de PPM con su número real»)
  await page.getByRole("button", { name: "Una cuota más en la compra" }).click();
  await page.getByRole("button", { name: "Una cuota más en la compra" }).click();
  await expect(page.getByRole("status")).toContainText("Las cuotas 3 a 6 de 6");
  await page.getByRole("button", { name: "Agregar 4 cuotas" }).click();

  await expect(page).toHaveURL(`/tarjetas/${id}`);
  const laptop = page.getByRole("region", { name: "Cuotas por venir" }).getByRole("link", { name: /Laptop/ });
  await expect(laptop).toContainText("Desde: Antes de PPM");
  await expect(page.getByText("Nada por pagar ahora")).toBeVisible();
  await expect(page.getByText("Cuota 3 de 6").first()).toBeVisible();
  await laptop.click();
  await expect(page.getByText("6 cuotas: 2 antes de PPM")).toBeVisible();
});

test("el desgravamen de cada corte nace por confirmar y avisa en el Inicio", async ({ page }) => {
  await readyUser(page);
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "America/Lima" });
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: Number(today.slice(8, 10)), credit_limit: "6000", brand: "Visa" },
  });
  const card = (await r.json()).account.id as number;
  await page.goto(`/tarjetas/${card}`);
  await page.getByRole("button", { name: "Agregar cargo del banco" }).click();
  await page.getByLabel("¿Cuánto fue el último?").fill("2.41");
  await page.getByRole("button", { name: "Agregar cargo", exact: true }).click();

  const cargos = page.getByRole("region", { name: "Cargos del banco" });
  await expect(cargos).toContainText("Seguro de desgravamen");
  await expect(cargos).toContainText("1 por confirmar");
  await expect(page.getByText("Por confirmar", { exact: true })).toBeVisible();     // en el ciclo, distinto

  await page.goto("/inicio");
  const pending = page.getByRole("region", { name: "Pendientes" });
  await expect(pending).toContainText("es un cargo del banco");
  await pending.getByRole("link", { name: /1 movimiento por confirmar/ }).click();
  await expect(page).toHaveURL(/\/movimientos\/\d+$/);
});

test("importar el PDF del estado de cuenta: la foto del banco y la cuota en capital e interés", async ({ page }) => {
  await readyUser(page);
  const r = await page.request.post("/api/cards", {
    data: { name: "Visa Qore", closing_day: 25, credit_limit: "7010.91", brand: "Visa", last4: "1111" },
  });
  const card = (await r.json()).account.id as number;
  const groups = (await (await page.request.get("/api/categories?kind=expense")).json()).groups as { children: { id: number; name: string }[] }[];
  const hogar = groups.flatMap((g) => g.children).find((k) => k.name === "Hogar")!.id;
  await page.request.post("/api/moves", {
    data: { kind: "expense", account_id: card, amount: "693.00", date: "2026-10-14", ref: "Unipiel", installments: 3,
            installment_amount: "262.02", splits: [{ category_id: hogar, amount: "693.00" }] },
  });
  // El PDF: el texto anonimizado del estado de cuenta, impreso por el navegador en letra de ancho fijo
  const text = readFileSync(new URL("./fixtures/bcp_visa_2026-10.txt", import.meta.url), "utf8");
  const printer = await page.context().newPage();
  await printer.setContent(`<pre style="font: 7px/9px monospace; margin: 0">${text.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</pre>`);
  const pdf = await printer.pdf({ format: "A4", landscape: true });
  await printer.close();

  await page.goto(`/tarjetas/${card}`);
  await expect(page.getByText("Estimada")).toBeVisible();
  await page.getByLabel("PDF del estado de cuenta").setInputFiles({ name: "EECC_VISA.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.getByRole("heading", { name: "Estado de cuenta" })).toBeVisible();
  await expect(page.getByText("Ciclo: 28 set al 25 oct", { exact: false })).toBeVisible();
  const foto = page.getByRole("region", { name: "Foto del corte" });
  await expect(foto).toContainText("S/ 5,283.53");
  await expect(foto).toContainText("S/ 1,716.47");
  await expect(page.getByRole("region", { name: "Detalle plan cuotas" })).toContainText("Capital S/ 221.43 + interés S/ 40.59");

  await page.goto(`/tarjetas/${card}`);
  await expect(page.getByText("S/ 5,283.53")).toBeVisible();
  // Se ve un ciclo a la vez: se retrocede hasta el del estado (corte 25 oct). Según el día en que
  // corre, es el que acaba de cerrar o uno anterior (desde el 25 nov ya cerró otro)
  const estado = page.getByRole("link", { name: "Ver su estado de cuenta" });
  await expect(async () => {
    if (!(await estado.isVisible())) await page.getByRole("button", { name: "Ciclo anterior" }).click();
    await expect(estado).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 15000 });

  // La flecha del estado vuelve en el historial a la tarjeta tal como la dejaste, en ese mismo ciclo
  // (antes abría la tarjeta de nuevo y el atrás del celular rebotaba entre las dos)
  await estado.click();
  await expect(page.getByRole("heading", { name: "Estado de cuenta" })).toBeVisible();
  await page.getByRole("link", { name: "Volver a Visa Qore" }).click();
  await expect(page).toHaveURL(`/tarjetas/${card}`);
  await expect(estado).toBeVisible();
});

test("el estado del BCP con deuda anterior y un pago de más cuadra y dice de dónde sale", async ({ page }) => {
  await readyUser(page);
  const api = page.request;
  const json = async (r: Awaited<ReturnType<typeof api.post>>) => { if (!r.ok()) throw new Error(await r.text()); return r.json(); };
  const card = (await json(await api.post("/api/cards", { data: { name: "Visa Qore", closing_day: 25, credit_limit: "7010.91", brand: "Visa", last4: "1111" } }))).account.id as number;
  const banks = (await (await api.get("/api/catalog")).json()).banks as { id: number; name: string }[];
  const dolares = (await json(await api.post("/api/accounts/bank", { data: { name: "Cuenta digital Dolar", currency: "USD",
    bank_id: banks.find((b) => b.name === "BCP")!.id, opening: { amount: "500", date: "2026-01-01", rate: "3.70" } } }))).account.id as number;
  const groups = (await (await api.get("/api/categories?kind=expense")).json()).groups as { children: { id: number; name: string }[] }[];
  const cat = (n: string) => groups.flatMap((g) => g.children).find((k) => k.name === n)!.id;
  const buy = (amount: string, date: string, extra: object = {}) => api.post("/api/moves", { data: { kind: "expense", account_id: card, amount, date,
    splits: [{ category_id: cat("Hogar"), amount }], ...extra } }).then(json);
  const pdf = async (name: string) => {
    const text = readFileSync(new URL(`./fixtures/${name}`, import.meta.url), "utf8");
    const printer = await page.context().newPage();
    await printer.setContent(`<pre style="font: 7px/9px monospace; margin: 0">${text.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</pre>`);
    const out = await printer.pdf({ format: "A4", landscape: true });
    await printer.close();
    return out;
  };
  const upload = async (name: string) => json(await api.post(`/api/cards/${card}/statements`,
    { multipart: { file: { name: "EECC_VISA.pdf", mimeType: "application/pdf", buffer: await pdf(name) } } }));

  // Octubre: sus compras, la cuota de Unipiel y el desgravamen, y su estado
  for (const [d, a] of [["2026-10-03", "22.30"], ["2026-10-04", "16.00"], ["2026-10-06", "126.00"], ["2026-10-08", "266.30"], ["2026-10-07", "49.80"],
    ["2026-10-09", "98.60"], ["2026-10-10", "97.00"], ["2026-10-13", "19.90"], ["2026-10-16", "79.90"], ["2026-10-17", "80.00"]]) await buy(a!, d!);
  for (const [d, a] of [["2026-10-12", "6.83"], ["2026-10-17", "24.01"]]) await buy(a!, d!, { currency: "USD", rate: "3.500" });
  await buy("693.00", "2026-10-14", { ref: "Unipiel", installments: 3, installment_amount: "262.02" });
  await api.post("/api/moves", { data: { kind: "expense", account_id: card, amount: "2.41", date: "2026-10-25", splits: [{ category_id: cat("Seguros"), amount: "2.41" }] } }).then(json);
  await upload("bcp_visa_2026-10.txt");
  // Noviembre: compras, los pagos (US$ 134 desde la cuenta en dólares, más de lo que debías) y el desgravamen
  for (const [d, a] of [["2026-10-29", "88.90"], ["2026-10-31", "169.90"], ["2026-10-31", "233.90"], ["2026-10-31", "446.70"], ["2026-11-03", "32.90"],
    ["2026-11-05", "17.00"], ["2026-11-05", "76.00"], ["2026-11-06", "22.90"], ["2026-11-09", "22.90"], ["2026-11-15", "46.83"], ["2026-11-15", "28.49"],
    ["2026-11-21", "15.80"], ["2026-11-21", "63.00"]]) await buy(a!, d!);
  for (const [d, a] of [["2026-11-01", "23.60"], ["2026-11-02", "7.60"], ["2026-11-04", "133.38"], ["2026-11-09", "1.50"], ["2026-11-09", "3.99"],
    ["2026-11-17", "24.11"]]) await buy(a!, d!, { currency: "USD", rate: "3.500" });
  const bcp = ((await (await api.get("/api/accounts")).json()).have as { id: number; name: string }[]).find((a) => a.name === "BCP")!.id;
  for (const [a, d] of [["200.00", "2026-11-02"], ["920.23", "2026-11-20"]]) await api.post("/api/moves", { data: { kind: "transfer", account_id: bcp, to_account_id: card, amount: a, date: d } }).then(json);
  await api.post("/api/moves", { data: { kind: "transfer", account_id: dolares, to_account_id: card, amount: "134.00", currency: "USD", date: "2026-11-04" } }).then(json);
  // El desgravamen del corte, a mano y con otro monto: al importar, PPM pregunta
  await api.post("/api/moves", { data: { kind: "expense", account_id: card, amount: "5.00", date: "2026-11-25", ref: "Desgravamen", splits: [{ category_id: cat("Seguros"), amount: "5.00" }] } }).then(json);
  await upload("bcp_visa_2026-11.txt");

  await page.goto(`/tarjetas/${card}/estado/2026-11-25`);
  const tabla = page.getByRole("region", { name: "PPM y el banco" });
  await expect(tabla).toContainText(/Subtotal US\$\s*US\$ 91\.02\s*US\$ 91\.02\s*Cuadra/);
  await expect(tabla).toContainText(/Subtotal S\/\s*S\/ 1,527\.24\s*S\/ 1,527\.24\s*Cuadra/);
  // El total facturado, con cada parte de PPM y del banco en las mismas columnas (boceto Caso28, opción B)
  await expect(tabla).toContainText(/Total facturado US\$\s*US\$ 91\.02\s*US\$ 91\.02\s*Cuadra/);
  await expect(page.getByLabel("De dónde sale el total facturado en US$")).toContainText(
    /Debías al empezar\s*30\.84\s*30\.84\s*Compras y cuotas\s*194\.18\s*194\.18\s*Pagaste\s*− 134\.00\s*− 134\.00/);
  // En soles, el desgravamen a mano (5.00) no es el del banco (6.73): la fila de los cargos se resalta
  await expect(tabla).toContainText(/Total facturado S\/\s*S\/ 1,532\.24\s*S\/ 1,533\.97\s*S\/ 1\.73/);
  await expect(page.getByLabel("De dónde sale el total facturado en S/")).toContainText(/Cargos del banco\s*5\.00\s*6\.73\s*1\.73/);
  const sale = page.getByRole("region", { name: "De dónde sale" });
  await expect(sale).toContainText("Total facturado en S/: el banco cobra S/ 1.73 más que PPM.");
  await expect(sale).toContainText("Pagaste US$ 134.00 y debías US$ 30.84 del estado anterior: el banco aplicó US$ 103.16 a favor contra tus consumos.");
  await expect(sale).not.toContainText("sin explicar");
  await expect(sale).not.toContainText("Lectura");

  // «El cargo del banco es distinto»: se cambia al monto del banco y queda uno solo
  const distinto = page.getByRole("region", { name: "El cargo del banco es distinto" });
  await expect(distinto).toContainText("Ya tienes «Desgravamen» de S/ 5.00 en este ciclo y el banco cobró S/ 6.73.");
  await distinto.getByRole("button", { name: "Cambiarlo a S/ 6.73" }).click();
  await expect(distinto).toBeHidden();
  await expect(sale).toContainText("«Desgravamen» de S/ 6.73 ya estaba registrado.");
  await expect(sale).toContainText("Total facturado en S/: cuadra al céntimo.");
  await sale.getByRole("link", { name: "Ver el movimiento" }).click();
  await expect(page.getByText("− S/ 6.73").first()).toBeVisible();
});

test("corregir lo que debías al empezar: desde el menú de la tarjeta y desde «Editar» del saldo inicial", async ({ page }) => {
  await readyUser(page);
  const id = await card(page, "100");
  await page.goto(`/tarjetas/${id}`);
  await page.getByRole("button", { name: "Más opciones de la tarjeta" }).click();
  await page.getByRole("button", { name: "Corregir lo que debías al empezar" }).click();
  const hoja = page.getByRole("dialog", { name: "Corregir lo que debías al empezar" });
  await expect(hoja).toContainText("Hoy dice S/ 100.00");
  await hoja.getByLabel("Lo que tocaba pagar en S/").fill("150");
  await hoja.getByRole("button", { name: "Guardar" }).click();
  await expect(hoja).toBeHidden();

  // El movimiento «Saldo inicial»: «Editar» abre la misma hoja y, al guardar, queda en el nuevo
  const opening = (await (await page.request.get(`/api/cards/${id}`)).json()).openings[0];
  expect(opening.amount).toBe("150.00");
  await page.goto(`/movimientos/${opening.move_id}`);
  await page.getByRole("button", { name: "Editar" }).click();
  await expect(hoja).toContainText("Hoy dice S/ 150.00");
  await hoja.getByLabel("Lo que tocaba pagar en S/").fill("175.50");
  await hoja.getByRole("button", { name: "Guardar" }).click();
  await expect(page).not.toHaveURL(`/movimientos/${opening.move_id}`);
  await expect(page.getByText("S/ 175.50").first()).toBeVisible();
});

test("volver en la tarjeta: el ciclo que mirabas se queda al abrir un movimiento, editarlo y volver", async ({ page }) => {
  await readyUser(page);
  const id = await card(page);
  const groups = (await (await page.request.get("/api/categories?kind=expense")).json()).groups as { children: { id: number; name: string }[] }[];
  const hogar = groups.flatMap((g) => g.children).find((k) => k.name === "Hogar")!.id;
  // Una compra del ciclo que ya cerró (el corte fue hace 3 días) y otra del ciclo abierto
  for (const [date, ref] of [[lima(-10), "Ferretería"], [lima(0), "Panadería"]]) {
    await page.request.post("/api/moves", {
      data: { kind: "expense", account_id: id, amount: "80.00", date, ref, splits: [{ category_id: hogar, amount: "80.00" }] },
    });
  }

  await page.goto("/cuentas");
  await page.getByRole("link", { name: /Visa BBVA/ }).first().click();
  await expect(page).toHaveURL(`/tarjetas/${id}`);
  const compra = page.getByRole("link", { name: /Ferretería/ });
  await expect(page.getByRole("link", { name: /Panadería/ })).toBeVisible();   // empieza en el ciclo abierto
  await expect(compra).toHaveCount(0);
  await page.getByRole("button", { name: "Ciclo anterior" }).click();
  await compra.click();
  await expect(page).toHaveURL(/\/movimientos\/\d+$/);

  // Volver del movimiento: la tarjeta, en el ciclo donde estabas
  await page.getByRole("button", { name: "Volver" }).click();
  await expect(page).toHaveURL(`/tarjetas/${id}`);
  await expect(compra).toBeVisible();

  // Editarlo: al guardar quedas en el movimiento, y su flecha te regresa a la tarjeta (no a otra copia del movimiento)
  await compra.click();
  await page.getByRole("link", { name: "Editar" }).click();
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("85");
  await page.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(page).toHaveURL(/\/movimientos\/\d+$/);
  await expect(page.getByText("− S/ 85.00")).toBeVisible();
  await page.getByRole("button", { name: "Volver" }).click();
  await expect(page).toHaveURL(`/tarjetas/${id}`);
  await expect(compra).toContainText("85.00");

  // La flecha de la tarjeta te regresa a Cuentas, de donde llegaste
  await page.getByRole("link", { name: /^Volver/ }).first().click();
  await expect(page).toHaveURL("/cuentas");
});
