import { expect, test } from "vitest";

import { divide, readAmount, typeAmount, formatAmount, formatNumber, formatWhole, multiply, parseAmount, proportion, rateText, subtract } from "./money";

test("es-PE: punto decimal y coma de miles, símbolo antes", () => {
  expect(formatAmount(1284.9, "S/")).toBe("S/ 1,284.90");
  expect(formatAmount("1234567.00", "US$")).toBe("US$ 1,234,567.00");
});

test("es-ES: coma decimal y punto de miles", () => {
  expect(formatAmount(1284.9, "S/", "es-ES")).toBe("S/ 1.284,90");
});

test("lo que sale lleva el signo menos, no un guion", () => {
  expect(formatAmount("-35.50", "S/")).toBe("− S/ 35.50");
});

test("los montos de la API se formatean sin perder céntimos", () => {
  expect(formatNumber("0.10")).toBe("0.10");
  expect(formatNumber("999999999999.99")).toBe("999,999,999,999.99");
});

test("lo que escribe la persona se vuelve texto exacto", () => {
  expect(parseAmount("8,240.3")).toBe("8240.30");
  expect(parseAmount(" 320 ")).toBe("320.00");
  expect(parseAmount("8.240,30", "es-ES")).toBe("8240.30");
  expect(parseAmount("-150")).toBe("-150.00");
  expect(parseAmount("1.005")).toBeNull();
  expect(parseAmount("diez")).toBeNull();
});

test("las cuentas con el tipo de cambio son exactas", () => {
  expect(multiply("20.00", "3.443")).toBe("68.86");
  expect(multiply("100.00", "3.4430")).toBe("344.30");
  expect(multiply("0.05", "3.5")).toBe("0.18");          // 0.175: la mitad sube
  expect(multiply("-0.05", "3.5")).toBe("-0.18");
  expect(divide("740.00", "200.00")).toBe("3.700");
  expect(divide("1085.10", "300.00")).toBe("3.617");
  expect(subtract("343.00", "370.00")).toBe("-27.00");
  expect(proportion("100.00", "1085.10", "300.00")).toBe("361.70");
  expect(rateText("3.4430")).toBe("3.443");
  expect(rateText("3.75")).toBe("3.750");
  expect(rateText("3.447000")).toBe("3.447");     // la API ya manda 6 decimales (0050)
  expect(rateText("0.250000")).toBe("0.250");
  // Una moneda que vale poco en soles: con sus decimales, hasta 6
  expect(rateText("0.000136")).toBe("0.000136");
  expect(rateText("0.000850")).toBe("0.00085");
  expect(rateText("0.050000")).toBe("0.050");
  expect(multiply("100000.00", "0.000136")).toBe("13.60");
});

test("estilo BCP: cada cifra entra por la derecha y el punto ya está puesto", () => {
  let v = "";
  for (const k of "1250") v = typeAmount(v, v + k);
  expect(v).toBe("12.50");
  v = typeAmount(v, v + "0");
  expect(v).toBe("125.00");
  v = typeAmount(v, v + "0");
  expect(v).toBe("1,250.00");
  expect(typeAmount("1,250.00", "1,250.0")).toBe("125.00");   // borrar quita la última
  expect(typeAmount("0.05", "0.0")).toBe("");                  // sin cifras queda vacío (se ve el 0.00 gris)
  expect(typeAmount("", "0")).toBe("");                        // un cero delante no cuenta
  expect(typeAmount("12.50", "12.50.")).toBe("12.50");         // el punto no hace nada
  expect(typeAmount("12.50", "12.50a")).toBe("12.50");
});

test("estilo BCP: pegar o llenar de una vez se lee como está escrito", () => {
  expect(typeAmount("", "100")).toBe("100.00");
  expect(typeAmount("", "1,234.5")).toBe("1,234.50");
  expect(typeAmount("", "1234.567")).toBe("12,345.67");        // no se lee: quedan sus cifras
  expect(typeAmount("1,234.50", "100")).toBe("100.00");         // reemplaza lo que había
  expect(typeAmount("1,234.50", "5")).toBe("0.05");             // lo selecciona todo y escribe una cifra
  expect(typeAmount("1,234.50", "1,2834.50")).toBe("12,834.50");        // una cifra en medio se queda en su lugar
  expect(readAmount("S/ 45")).toBeNull();
  expect(readAmount("45")).toBe("45.00");
  expect(readAmount("-45")).toBeNull();
  expect(readAmount("-45", { signed: true })).toBe("-45.00");
});

test("estilo BCP: en es-ES con coma decimal, y en monedas sin céntimos", () => {
  expect(typeAmount("12,50", "12,505", { lang: "es-ES" })).toBe("125,05");
  expect(typeAmount("1.250,00", "1.250,000", { lang: "es-ES" })).toBe("12.500,00");
  expect(typeAmount("1,500", "1,5005", { decimals: 0 })).toBe("15,005");
  expect(readAmount("15000.00", { decimals: 0 })).toBe("15,000");
  expect(readAmount("15000.50", { decimals: 0 })).toBeNull();
});

test("estilo BCP: con signo, el «-» lo pone y otro lo quita", () => {
  expect(typeAmount("", "-", { signed: true })).toBe("-");
  expect(typeAmount("-", "-5", { signed: true })).toBe("-0.05");
  expect(typeAmount("-0.05", "-0.05-", { signed: true })).toBe("0.05");
  expect(typeAmount("0.05", "0.05-")).toBe("0.05");             // sin signo, el «-» no hace nada
});

test("formatWhole: desde mil, sin céntimos y redondeado; debajo de mil, exacto", () => {
  expect(formatWhole("1471.93", "S/")).toBe("S/ 1,472");
  expect(formatWhole("2168.49", "S/")).toBe("S/ 2,168");
  expect(formatWhole("999.99", "S/")).toBe("S/ 999.99");
  expect(formatWhole("-12078.56", "S/")).toBe("− S/ 12,079");
  expect(formatWhole("9999.50", "US$")).toBe("US$ 10,000");
  expect(formatWhole("1000.00", "S/", "es-ES")).toBe("S/ 1.000");
});
