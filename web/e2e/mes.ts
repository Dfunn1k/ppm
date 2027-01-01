/** El mes de hoy en Lima (AAAA-MM), con `offset` meses de más o de menos. Con la hora del contenedor (UTC), las
 *  pruebas fallaban la última noche de cada mes desde las 7 p. m.: allá ya era el mes siguiente. */
export function monthInLima(offset = 0): string {
  const [y, m] = new Date().toLocaleDateString("en-CA", { timeZone: "America/Lima" }).split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1 + offset, 1)).toISOString().slice(0, 7);
}
