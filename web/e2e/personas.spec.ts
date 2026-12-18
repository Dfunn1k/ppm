// Personas de punta a punta: prestar desde «Más», cobrar sin pasarse, la lista y el detalle de una
// persona, compensar, dividir un gasto con alguien, el gasto que pagó otra persona y el asiento manual.
import { expect, type Page, test } from "@playwright/test";

import { pickDate } from "./fechas";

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

async function chooseAccount(page: Page, label: "Sale de" | "Entra a", name: string) {
  await page.getByRole("button", { name: new RegExp(`^${label}`) }).click();
  await page.getByRole("radio", { name: new RegExp(`^${name}`) }).click();
}

async function newPerson(page: Page, name: string) {
  await page.getByRole("combobox").last().fill(name);
  await page.getByRole("option", { name: `Nueva persona «${name}»` }).click();
  await expect(page.getByRole("dialog").getByLabel("¿Cómo se llama?")).toHaveValue(name);
  await page.getByRole("button", { name: "Guardar persona" }).click();
}

test("prestar desde Más, cobrar sin pasarse y verlo en Personas", async ({ page }) => {
  await readyUser(page);
  await page.goto("/registrar");
  await page.getByRole("radio", { name: "Más" }).click();
  await page.getByRole("link", { name: /Le presté a alguien/ }).click();
  await expect(page).toHaveURL(/\/registrar\/persona\/lend\?cuenta=\d+$/);   // con la cuenta que ya estaba elegida
  await page.getByRole("textbox", { name: "¿Cuánto le prestaste?" }).fill("59");
  await newPerson(page, "Sandra Machado");
  await chooseAccount(page, "Sale de", "BCP");
  await expect(page.getByText("Sandra te quedará debiendo S/ 59.00")).toBeVisible();
  await page.getByRole("button", { name: "Registrar préstamo" }).click();

  await expect(page.getByRole("heading", { name: "Sandra Machado" })).toBeVisible();
  const prestamo = page.getByRole("listitem").filter({ hasText: "Préstamo a Sandra" });
  await expect(prestamo).toContainText("S/ 59.00");

  await page.getByRole("button", { name: "Registrar que me pagó" }).click();
  await page.getByRole("link", { name: /Me pagó/ }).click();
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("80");
  await expect(page.getByRole("alert")).toContainText("Sandra te debe S/ 59.00. Escribe hasta S/ 59.00");
  await expect(page.getByRole("button", { name: "Registrar cobro" })).toBeDisabled();
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("20");
  await chooseAccount(page, "Entra a", "BCP");
  const baja = page.getByRole("region", { name: "Sandra te debe" });
  await expect(baja).toContainText("S/ 59.00");
  await expect(baja).toContainText("S/ 39.00");
  await expect(baja).toContainText("Se descuenta de");
  await expect(baja).toContainText("Préstamo a Sandra");
  await page.getByRole("button", { name: "Registrar cobro" }).click();

  await expect(prestamo).toContainText("Te pagó S/ 20.00");
  await expect(prestamo).toContainText("de S/ 59.00");
  await page.goto("/cuentas");
  await page.getByRole("link", { name: /Me deben.*1 persona/ }).click();
  await expect(page).toHaveURL("/personas?ver=me-deben");
  await expect(page.getByRole("region", { name: "Me deben" }).getByRole("link", { name: /Sandra Machado/ })).toContainText("S/ 39.00");
});

test("un gasto compartido con alguien y uno que pagó otra persona se compensan", async ({ page }) => {
  await readyUser(page);
  // Pagaste tú S/ 100 y Luis pone la mitad
  await page.goto("/registrar");
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("100");
  await chooseAccount(page, "Sale de", "BCP");
  await page.getByRole("button", { name: /En qué/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: "Restaurantes y delivery" }).click();
  await page.getByRole("switch", { name: /Compartido/ }).check();
  await expect(page.getByRole("textbox", { name: "¿Cuánto costó en total?" })).toHaveValue("100.00");
  await page.getByRole("button", { name: "Agregar a alguien" }).click();
  await page.getByRole("button", { name: "Nueva persona" }).click();
  await page.getByRole("dialog").getByLabel("¿Cómo se llama?").fill("Luis Pérez");
  await page.getByRole("button", { name: "Guardar persona" }).click();
  const bloque = page.getByRole("region", { name: "Compartido" });
  await expect(bloque.getByRole("status")).toContainText("Sale S/ 100.00 de BCP. Tu parte, S/ 50.00, va a Restaurantes y delivery.");
  // Si las partes pasan el total, se avisa ahí mismo y no recién al guardar
  await bloque.getByRole("radio", { name: "Por montos" }).click();
  await bloque.getByRole("textbox", { name: "Parte de Luis Pérez" }).fill("150");
  await expect(bloque.getByRole("status")).toContainText("Las partes pasan el total por S/ 50.00. Baja alguna para que cuadre.");
  await bloque.getByRole("radio", { name: "Partes iguales" }).click();
  await page.getByRole("button", { name: "Registrar gasto compartido" }).click();
  await expect(page).toHaveURL("/movimientos");
  await expect(page.getByText("Salió − S/ 50.00")).toBeVisible();      // tu gasto es tu parte
  // En el detalle, Luis sale una sola vez: con su parte y su vencimiento (boceto Caso19, opción B)
  await page.getByRole("link", { name: /Restaurantes y delivery/ }).first().click();
  await expect(page.getByRole("region", { name: "Te debe" })).toContainText(/Luis Pérez.*Sin fecha de vencimiento.*S\/ 50\.00/);
  await expect(page.getByText(/Parte de Luis|Parte 1 de/)).toHaveCount(0);
  await expect(page.getByText("Con quién")).toHaveCount(0);           // ya dice con quién arriba

  // Pagó Luis S/ 60, mitad y mitad: le debes S/ 30
  await page.goto("/registrar");
  await page.getByRole("textbox", { name: "¿Cuánto gastaste?" }).fill("60");
  await page.getByRole("button", { name: /En qué/ }).click();
  await page.getByRole("dialog").getByRole("radio", { name: "Cafés y bares" }).click();
  await page.getByRole("switch", { name: /Compartido/ }).check();
  await page.getByRole("button", { name: "Agregar a alguien" }).click();
  await page.getByRole("dialog").getByRole("combobox").fill("luis");      // sin tilde ni mayúscula
  await page.getByRole("option", { name: /Luis Pérez/ }).click();
  await bloque.getByRole("radio", { name: "Luis" }).click();
  await expect(page.getByRole("button", { name: /^Sale de/ })).toHaveCount(0);   // de tus cuentas no sale nada
  await expect(bloque.getByRole("status")).toContainText("No sale nada de tus cuentas. Tu parte, S/ 30.00, va a Cafés y bares y se la debes a Luis.");
  await page.getByRole("button", { name: "Registrar lo que le debo" }).click();
  await expect(page).toHaveURL("/movimientos");

  await page.goto("/personas");
  await page.getByRole("link", { name: /Luis Pérez/ }).click();
  await page.getByRole("button", { name: "Compensar" }).click();
  await page.getByRole("button", { name: "Compensar S/ 30.00" }).click();
  await expect(page.getByRole("region", { name: "Te debe" })).toContainText("S/ 20.00");
  await expect(page.getByRole("region", { name: "Le debes" })).toHaveCount(0);
});

test("en un gasto compartido se ve quién ya pagó y se cobra desde su fila", async ({ page }) => {
  await readyUser(page);
  const api = page.request;
  const find = (tree: unknown, name: string): number => {
    const stack = [tree];
    while (stack.length) {
      const x = stack.pop();
      if (Array.isArray(x)) stack.push(...x);
      else if (x && typeof x === "object") {
        const o = x as Record<string, unknown>;
        if (o.name === name && typeof o.id === "number") return o.id;
        stack.push(...Object.values(o));
      }
    }
    throw new Error(name);
  };
  const bcp = find(await (await api.get("/api/accounts")).json(), "BCP");
  const cat = find(await (await api.get("/api/categories?kind=expense")).json(), "Restaurantes y delivery");
  const person = async (name: string) => (await (await api.post("/api/partners", { data: { name } })).json()).id as number;
  const [luis, rosa, jorge] = [await person("Luis Pérez"), await person("Rosa Díaz"), await person("Jorge Salas")];
  // Luis ya te debía de antes: su pago suelto va a lo más antiguo y la pollada le sigue pendiente
  await api.post("/api/moves", { data: { kind: "lend", account_id: bcp, amount: "100", partner_id: luis, date: "2026-01-05", splits: [], lines: [] } });
  const pollada = (await (await api.post("/api/moves", { data: { kind: "expense", account_id: bcp, amount: "160", ref: "Pollada del sábado", splits: [
    { category_id: cat, amount: "40" }, { partner_id: luis, amount: "40" }, { partner_id: rosa, amount: "40" }, { partner_id: jorge, amount: "40" }] } })).json()).summary.id;
  const pay = (partner_id: number, amount: string) =>
    api.post("/api/moves", { data: { kind: "collect", account_id: bcp, amount, partner_id, splits: [], lines: [] } });
  await pay(rosa, "40");
  await pay(jorge, "15");
  await pay(luis, "40");

  await page.goto(`/movimientos/${pollada}`);
  const deben = page.getByRole("region", { name: "Te deben" });
  await expect(deben).toContainText("Falta cobrar S/ 65.00 de S/ 120.00");
  await expect(deben.getByRole("button", { name: /Rosa Díaz/ })).toContainText(/Te pagó todo el/);
  await expect(deben.getByRole("button", { name: /Jorge Salas/ })).toContainText(/Te pagó S\/ 15\.00.*S\/ 25\.00.*por cobrar/);
  await expect(deben.getByRole("button", { name: /Luis Pérez/ })).toContainText(/Sin fecha de vencimiento.*S\/ 40\.00/);
  await expect(page.getByText("Lo pagado")).toHaveCount(0);   // los pagos van en la hoja de cada persona

  // Rosa: su pago y nada que cobrar
  await deben.getByRole("button", { name: /Rosa Díaz/ }).click();
  const hoja = page.getByRole("dialog", { name: "Rosa Díaz" });
  await expect(hoja).toContainText("Rosa ya te pagó su parte");
  await expect(hoja.getByRole("link", { name: /me pagó/ })).toContainText("S/ 40.00");
  await expect(hoja.getByRole("link", { name: "Registrar que te pagó" })).toHaveCount(0);
  await page.keyboard.press("Escape");

  // Luis: se cobra desde su fila y el pago va a la pollada, no a lo más antiguo
  await deben.getByRole("button", { name: /Luis Pérez/ }).click();
  await page.getByRole("dialog", { name: "Luis Pérez" }).getByRole("link", { name: "Registrar que te pagó" }).click();
  await expect(page.getByRole("textbox", { name: "¿Cuánto te pagaron?" })).toHaveValue("40.00");
  await expect(page.getByText("Se descuenta de")).toBeVisible();
  await expect(page.getByText("Pollada del sábado")).toBeVisible();      // la elegida, no el préstamo de enero
  await page.getByRole("button", { name: "Registrar cobro" }).click();
  await expect(page).toHaveURL(`/movimientos/${pollada}`);
  await expect(deben.getByRole("button", { name: /Luis Pérez/ })).toContainText(/Te pagó todo el/);
  await expect(deben).toContainText("Falta cobrar S/ 25.00 de S/ 120.00");

  // Jorge: «Poner vencimiento» desde su hoja abre la fecha
  await deben.getByRole("button", { name: /Jorge Salas/ }).click();
  await page.getByRole("dialog", { name: "Jorge Salas" }).getByRole("button", { name: "Poner vencimiento" }).click();
  await expect(page.getByRole("dialog", { name: "¿Hasta cuándo te paga Jorge?" })).toBeVisible();
});

test("el asiento manual no deja guardar hasta que cuadre", async ({ page }) => {
  await readyUser(page);
  await page.goto("/registrar/manual");
  const pick = async (name: string) => {
    await page.getByRole("button", { name: /Elige la cuenta/ }).first().click();
    await page.getByRole("dialog").getByRole("radio", { name }).click();
  };
  await pick("BCP");
  await pick("Restaurantes y delivery");
  await page.getByRole("textbox", { name: "Sale de BCP" }).fill("40");
  await page.getByRole("textbox", { name: "Entra a Restaurantes y delivery" }).fill("30");
  await expect(page.getByRole("status")).toContainText("Falta S/ 10.00 en «Entra a» para que cuadre");
  await expect(page.getByRole("button", { name: "Registrar movimiento" })).toBeDisabled();
  await page.getByRole("textbox", { name: "Entra a Restaurantes y delivery" }).fill("40");
  await expect(page.getByText("Cuadra: entran y salen S/ 40.00.")).toBeVisible();
  await page.getByRole("button", { name: "Registrar movimiento" }).click();
  await expect(page).toHaveURL("/movimientos");
});

test("lo que una persona ya me debía antes de PPM queda como deuda abierta con su fecha", async ({ page }) => {
  await readyUser(page);
  const luis = (await (await page.request.post("/api/partners", { data: { name: "Luis Pérez" } })).json()).id;
  await page.goto(`/personas/${luis}`);
  await page.getByRole("link", { name: "De antes de PPM" }).click();
  await expect(page.getByRole("heading", { name: "De antes de PPM" })).toBeVisible();
  await page.getByRole("textbox", { name: "¿Cuánto te debía?" }).fill("300");
  const hace = new Date(Date.now() - 140 * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" });
  await pickDate(page, /¿Desde cuándo\?/, hace);
  await page.getByLabel("Nota").fill("Lo del celular");
  await page.getByRole("button", { name: "Anotar lo que me debía" }).click();

  await expect(page).toHaveURL(`/personas/${luis}`);
  const deuda = page.getByRole("listitem").filter({ hasText: "Lo del celular" });
  await expect(deuda).toContainText("Hace 4 meses");
  await expect(deuda).toContainText("S/ 300.00");

  // Se corrige con «Editar», en el mismo formulario
  await deuda.getByRole("link", { name: "Lo del celular" }).click();
  await page.getByRole("link", { name: "Editar" }).click();
  await expect(page.getByText("Editar movimiento")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "¿Cuánto te debía?" })).toHaveValue("300.00");
  await expect(page.getByLabel("Nota")).toHaveValue("Lo del celular");
  await page.getByRole("textbox", { name: "¿Cuánto te debía?" }).fill("250");
  await page.getByLabel("Nota").fill("El celular");
  await page.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(page).toHaveURL(/\/movimientos\/\d+$/);
  await expect(page.getByRole("heading", { name: "El celular" })).toBeVisible();
  await expect(page.getByText("S/ 250.00").first()).toBeVisible();

  await page.goto("/cuentas");
  await expect(page.getByRole("link", { name: /BCP.*S\/ 1,000\.00/ })).toBeVisible();   // tu banco no se movió
});

test("sin deudas todavía, Personas se abre desde Cuentas y el saldo inicial se anota desde «Más»", async ({ page }) => {
  await readyUser(page);
  await page.goto("/cuentas");
  await page.getByRole("link", { name: "Personas", exact: true }).click();
  await expect(page).toHaveURL("/personas");

  await page.goto("/registrar");
  await page.getByRole("radio", { name: "Más" }).click();
  await page.getByRole("link", { name: /De antes de PPM/ }).click();
  await expect(page).toHaveURL("/registrar/saldo-inicial");
  await newPerson(page, "Rosa Díaz");
  await page.getByRole("radio", { name: "Yo le debía" }).click();
  await page.getByRole("textbox", { name: "¿Cuánto le debías?" }).fill("80");
  await page.getByRole("button", { name: "Anotar lo que le debía" }).click();

  await expect(page).toHaveURL(/\/personas\/\d+$/);
  await expect(page.getByText("S/ 80.00").first()).toBeVisible();
  await page.goto("/cuentas");
  await expect(page.getByRole("link", { name: /Debo a personas/ })).toContainText("S/ 80.00");

  // Cada fila abre Personas ya filtrada
  await page.getByRole("link", { name: /Debo a personas/ }).click();
  await expect(page).toHaveURL("/personas?ver=debo");
  await expect(page.getByRole("region", { name: "Les debo" })).toContainText("Rosa Díaz");
  await page.getByRole("button", { name: /^Me deben/ }).click();
  await expect(page.getByRole("region", { name: "Me deben" })).toContainText("Nadie por ahora.");
});

test("cobrar en soles lo que te deben en dólares", async ({ page }) => {
  await readyUser(page);
  const banks = (await (await page.request.get("/api/catalog")).json()).banks as { id: number; name: string }[];
  const bbva = (await (await page.request.post("/api/accounts/bank", {
    data: { name: "BBVA dólares", currency: "USD", bank_id: banks.find((b) => b.name === "BBVA")!.id, opening: { amount: "200", rate: "3.70" } },
  })).json()).account.id as number;
  const paul = (await (await page.request.post("/api/partners", { data: { name: "Paul" } })).json()).id as number;
  const r = await page.request.post("/api/moves", {
    data: { kind: "lend", account_id: bbva, amount: "133.38", rate: "3.50", partner_id: paul, ref: "Vuelos" },
  });
  expect(r.ok()).toBeTruthy();

  await page.goto(`/registrar/persona/collect?persona=${paul}`);
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("466.90");
  await chooseAccount(page, "Entra a", "BCP");
  const debt = page.getByRole("textbox", { name: "¿Cuánto de la deuda en dólares cancela?" });
  await expect(debt).toBeVisible();
  await debt.fill("133.38");
  await expect(page.getByText("La deuda es en dólares y la plata entra en soles: a 3.501 por US$.")).toBeVisible();
  const baja = page.getByRole("region", { name: "Paul te debe" });
  await expect(baja).toContainText("US$ 133.38");
  await expect(baja).toContainText("US$ 0.00");
  await page.getByRole("button", { name: "Registrar cobro" }).click();

  await expect(page).toHaveURL(`/personas/${paul}`);
  await expect(page.getByText("Están a mano: no hay nada pendiente.")).toBeVisible();
  await page.goto("/movimientos");
  await page.getByRole("link", { name: /Paul me pagó/ }).click();
  await expect(page.getByText("Canceló de la deuda")).toBeVisible();
  await expect(page.getByRole("link", { name: /Vuelos/ })).toContainText("US$ 133.38");   // la deuda, en su moneda
  const fx = page.getByRole("region", { name: "Ganancia por tipo de cambio" });
  await expect(fx).toContainText("+ S/ 0.07");
  await expect(fx).toContainText("La deuda valía");
});

test("al cobrar se marcan varias deudas en orden y el monto es lo que suman", async ({ page }) => {
  await readyUser(page);
  const bcp = ((await (await page.request.get("/api/manual-accounts")).json()) as { id: number; name: string }[]).find((a) => a.name === "BCP")!.id;
  const sandra = (await (await page.request.post("/api/partners", { data: { name: "Sandra Machado" } })).json()).id as number;
  const lend = (ref: string, amount: string, days: number) => page.request.post("/api/moves", { data: {
    kind: "lend", account_id: bcp, amount, partner_id: sandra, ref,
    date: new Date(Date.now() - days * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" }) } });
  await lend("Pago de servicios internet", "154.80", 120);
  await lend("Almuerzo del lunes", "18.00", 10);
  await lend("Regalo para Andrea", "23.00", 7);

  // En la persona, una tarjeta por deuda; la vieja dice cuánto tiempo lleva
  await page.goto(`/personas/${sandra}`);
  await expect(page.getByRole("listitem").filter({ hasText: "Pago de servicios internet" })).toContainText("Hace 3 meses");
  await expect(page.getByRole("listitem").filter({ hasText: "Regalo para Andrea" })).toContainText("Hace 1 semana");

  // Sin marcar nada, se descuenta de la más antigua
  await page.goto(`/registrar/persona/collect?persona=${sandra}`);
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("10");
  await chooseAccount(page, "Entra a", "BCP");
  const baja = page.getByRole("region", { name: "Sandra te debe" });
  await expect(baja).toContainText("Pago de servicios internet");

  // Sin monto escrito, marca dos, la más nueva primero: cada una lleva su número, arriba dice cuántas
  // y cuánto suman, y «Listo» pone ese monto
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("");
  await page.getByRole("button", { name: "Elegir qué deudas paga" }).click();
  const hoja = page.getByRole("dialog", { name: "¿Qué deudas paga?" });
  await expect(hoja).toContainText("Márcalas en el orden en que se pagan");
  await expect(hoja.getByRole("checkbox", { name: /Pago de servicios internet/ })).toHaveAttribute("aria-checked", "false");
  await hoja.getByRole("checkbox", { name: /Regalo para Andrea/ }).click();
  await hoja.getByRole("checkbox", { name: /Almuerzo del lunes/ }).click();
  await expect(hoja.getByRole("checkbox", { name: /Regalo para Andrea.*se paga 1\.ª/ })).toBeVisible();
  await expect(hoja.getByRole("checkbox", { name: /Almuerzo del lunes.*se paga 2\.ª/ })).toBeVisible();
  await expect(hoja).toContainText("2 de 3, en este orden");
  await hoja.getByRole("button", { name: "Listo, cobrar S/ 41.00" }).click();
  await expect(page.getByRole("textbox", { name: "¿Cuánto te pagaron?" })).toHaveValue("41.00");

  // Si paga menos, se cubre primero la que marcó primero
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("23");
  await expect(baja).toContainText("Regalo para Andrea");
  await expect(baja).not.toContainText("Almuerzo del lunes");
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("41");
  await expect(baja).toContainText("Almuerzo del lunes");
  await expect(baja).toContainText("Regalo para Andrea");
  await expect(baja).not.toContainText("Pago de servicios internet");

  // «Marcar todas» y «Quitar todas»
  await baja.getByRole("button", { name: "Cambiar las deudas que paga" }).click();
  await hoja.getByRole("button", { name: "Marcar todas" }).click();
  await expect(hoja).toContainText("3 de 3, en este orden");
  await hoja.getByRole("button", { name: "Quitar todas" }).click();
  await hoja.getByRole("checkbox", { name: /Almuerzo del lunes/ }).click();
  await hoja.getByRole("checkbox", { name: /Regalo para Andrea/ }).click();
  await hoja.getByRole("button", { name: "Listo, cobrar S/ 41.00" }).click();   // es el mismo 41: no cambia nada

  // Si ya escribió cuánto le pagaron, «Listo» no lo cambia: la última marcada recibe lo que sobra
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("30");
  await baja.getByRole("button", { name: "Cambiar las deudas que paga" }).click();
  await expect(hoja).toContainText("Te pagó S/ 30.00; la última queda a medias");
  await hoja.getByRole("button", { name: "Listo", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "¿Cuánto te pagaron?" })).toHaveValue("30.00");
  await expect(baja).toContainText("No alcanza para todas las que marcaste");
  await page.getByRole("textbox", { name: "¿Cuánto te pagaron?" }).fill("41");

  // Se guarda y se pagan justo esas dos
  await page.getByRole("button", { name: "Registrar cobro" }).click();
  await expect(page).toHaveURL(new RegExp(`/personas/${sandra}$`));
  await expect(page.getByRole("listitem").filter({ hasText: "Pago de servicios internet" })).toContainText("154.80");
  await expect(page.getByRole("listitem").filter({ hasText: "Almuerzo del lunes" })).toHaveCount(0);
  await expect(page.getByRole("listitem").filter({ hasText: "Regalo para Andrea" })).toHaveCount(0);
});

test("dar por perdida una sola deuda: las demás siguen en «me deben»", async ({ page }) => {
  await readyUser(page);
  const bcp = ((await (await page.request.get("/api/manual-accounts")).json()) as { id: number; name: string }[]).find((a) => a.name === "BCP")!.id;
  const luis = (await (await page.request.post("/api/partners", { data: { name: "Luis Pérez" } })).json()).id as number;
  const lend = (ref: string, amount: string, days: number) => page.request.post("/api/moves", { data: {
    kind: "lend", account_id: bcp, amount, partner_id: luis, ref,
    date: new Date(Date.now() - days * 86_400_000).toLocaleDateString("en-CA", { timeZone: "America/Lima" }) } });
  await lend("Préstamo para el viaje", "250.00", 20);
  await lend("Cena de cumpleaños", "70.00", 5);

  // Al abrir vienen todas marcadas: perder todo sigue siendo un toque
  await page.goto(`/personas/${luis}`);
  await page.getByRole("button", { name: "Dar por perdido lo que te debe" }).click();
  const hoja = page.getByRole("dialog", { name: "¿Qué deudas das por perdidas?" });
  await expect(hoja).toContainText("2 de 2 marcadas");
  await expect(hoja.getByRole("button", { name: "Dar por perdido S/ 320.00" })).toBeVisible();

  // Sin ninguna marcada, el botón se apaga
  await hoja.getByRole("button", { name: "Quitar todas" }).click();
  await expect(hoja).toContainText("Ninguna marcada");
  await expect(hoja.getByRole("button", { name: "Dar por perdido", exact: true })).toBeDisabled();

  // Marca solo la de 70 y la pierde; la de 250 se queda
  await hoja.getByRole("checkbox", { name: /Cena de cumpleaños/ }).click();
  await expect(hoja).toContainText("1 de 2 marcadas");
  await hoja.getByRole("button", { name: "Dar por perdido S/ 70.00" }).click();
  await expect(hoja).toBeHidden();
  await expect(page.getByRole("listitem").filter({ hasText: "Préstamo para el viaje" })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Cena de cumpleaños" })).toHaveCount(0);
  await expect(page.getByText("S/ 250.00").first()).toBeVisible();
});
