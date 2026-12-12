// Conectar una app sin sesión abierta (boceto Caso35): /conectar guarda el pedido de la app, la persona
// entra (con correo o con Google, que pasa por otra página) y la app vuelve a /conectar con él.
// En sessionStorage: es de esta pestaña y se olvida al cerrarla. Vence a los 15 minutos.
const KEY = "ppm:conectar";
const TTL = 15 * 60_000;

export function rememberConnect(search: string) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ search, at: Date.now() }));
  } catch {
    // sin almacenamiento: después de entrar, la persona vuelve a agregar el conector
  }
}

/** El pedido pendiente (y lo borra), o null si no hay o venció. */
export function takeConnect(): string | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    sessionStorage.removeItem(KEY);
    const { search, at } = JSON.parse(raw) as { search: string; at: number };
    return Date.now() - at < TTL && search.startsWith("?") ? search : null;
  } catch {
    return null;
  }
}
