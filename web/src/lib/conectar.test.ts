import { afterEach, describe, expect, it, vi } from "vitest";

import { rememberConnect, takeConnect } from "./conectar";
import { momentParts, momentText } from "./dates";

describe("conectar una app sin sesión", () => {
  afterEach(() => {
    vi.useRealTimers();
    sessionStorage.clear();
  });

  it("guarda el pedido y lo devuelve una sola vez", () => {
    rememberConnect("?client_id=abc&state=1");
    expect(takeConnect()).toBe("?client_id=abc&state=1");
    expect(takeConnect()).toBeNull();
  });

  it("a los 15 minutos ya no sirve", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-12T10:00:00Z"));
    rememberConnect("?client_id=abc");
    vi.setSystemTime(new Date("2026-12-12T10:16:00Z"));
    expect(takeConnect()).toBeNull();
  });
});

describe("un momento en la zona de la persona", () => {
  it("dice hoy o el día, con la hora de Lima", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-12T20:00:00Z"));   // 3 p. m. en Lima
    expect(momentText("2026-12-12T15:42:00Z", "America/Lima")).toBe("Hoy, 10:42");
    // 11 p. m. del 11 en Lima, aunque en UTC ya es 12
    expect(momentText("2026-12-12T04:05:00Z", "America/Lima")).toBe("11 dic, 23:05");
    expect(momentParts("2026-12-01T15:00:00Z", "America/Lima")).toEqual({ today: false, day: "1 dic", time: "10:00" });
    vi.useRealTimers();
  });
});
