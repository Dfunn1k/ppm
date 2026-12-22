// De dónde vienes (decisión «Volver a donde estabas», 9-dic): cada entrada del historial recuerda
// la pantalla de PPM que estaba antes y su título, para que la flecha vuelva ahí y no a un lugar fijo.
// Se guarda en sessionStorage por la clave de la entrada (location.key), así sobrevive a recargar.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router";

import { opensInPanel } from "./panel";
import { useBack } from "./transitions";

export type Previous = { path: string; search: string; title: string | null };

const KEY = "ppm:antes";
const MAX = 200;

type Store = Record<string, Previous>;

function read(): Store {
  try { return JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Store; } catch { return {}; }
}

function write(store: Store) {
  const keys = Object.keys(store);
  for (const k of keys.slice(0, Math.max(0, keys.length - MAX))) delete store[k];
  try { sessionStorage.setItem(KEY, JSON.stringify(store)); } catch { /* sin espacio: la flecha va al lugar fijo */ }
}

/** El título que se ve: el último <h1> fuera de una hoja o del panel (en la computadora, el del detalle). */
function visibleTitle(): string | null {
  const all = [...document.querySelectorAll("h1")].filter((h) => !h.closest('[role="dialog"]'));
  const text = all.at(-1)?.textContent?.trim();
  return text ? text.slice(0, 60) : null;
}

/** Se monta una vez, dentro del router: anota de dónde viene cada entrada nueva. */
export function NavHistory() {
  const location = useLocation();
  const type = useNavigationType();
  const current = useRef({ key: location.key, path: location.pathname, search: location.search, title: null as string | null });

  // El título se toma justo antes de salir: con el clic o la tecla que navega
  useEffect(() => {
    const grab = () => { current.current.title = visibleTitle() ?? current.current.title; };
    document.addEventListener("pointerdown", grab, true);
    document.addEventListener("keydown", grab, true);
    return () => {
      document.removeEventListener("pointerdown", grab, true);
      document.removeEventListener("keydown", grab, true);
    };
  }, []);

  // Se anota al pintar, no en un efecto: va antes que <App /> en main.tsx, así la pantalla nueva ya
  // encuentra de dónde viene en su primera pintura (sin que la flecha aparezca después y empuje todo).
  const before = current.current;
  if (before.key !== location.key) {
    const store = read();
    if (type === "PUSH") store[location.key] = { path: before.path, search: before.search, title: before.title };
    else if (type === "REPLACE" && store[before.key]) store[location.key] = store[before.key]!;
    if (type !== "POP") write(store);
    current.current = { key: location.key, path: location.pathname, search: location.search, title: null };
  }

  return null;
}

/** La pantalla de antes, si se puede volver a ella: no un formulario ya guardado, ni una pantalla de
 *  adentro de esta (al guardar, la conciliación te trae a la tarjeta), ni esta misma. */
export function previousScreen(key: string, path: string): Previous | null {
  const prev = read()[key];
  if (!prev) return null;
  if (prev.path === path || prev.path.startsWith(`${path}/`)) return null;
  if (opensInPanel(prev.path) || /\/(editar|nueva|nuevo|armar)(\/|$)/.test(prev.path)) return null;
  return prev;
}

/** Lo mismo, como hook. */
export function usePrevious(): Previous | null {
  const { key, pathname } = useLocation();
  return useMemo(() => previousScreen(key, pathname), [key, pathname]);
}

/** Desde dónde llegaste a una pestaña (Movimientos filtrado desde Reportes): se toma al montarla y
 *  se queda aunque después abras un movimiento al lado o cambies el filtro. `go` vuelve en el
 *  historial hasta la entrada de antes de llegar, como la dejaste. Sin `when`, null. */
export function useArrival(when: boolean): (Previous & { go: () => void }) | null {
  const navigate = useNavigate();
  const { key, pathname } = useLocation();
  const [arrival] = useState(() => {
    const prev = when ? previousScreen(key, pathname) : null;
    const idx = (window.history.state as { idx?: number } | null)?.idx;
    return prev ? { prev, idx } : null;
  });
  return useMemo(() => {
    if (!arrival) return null;
    const go = () => {
      const now = (window.history.state as { idx?: number } | null)?.idx;
      if (typeof arrival.idx === "number" && typeof now === "number" && now >= arrival.idx) navigate(arrival.idx - 1 - now);
      else navigate(arrival.prev.path + arrival.prev.search);
    };
    return { ...arrival.prev, go };
  }, [arrival, navigate]);
}

/** Un estado que se queda en esta entrada del historial (el grupo abierto en Gastos): al volver con la
 *  flecha o con atrás, aparece como lo dejaste. */
export function useEntryState<T>(name: string, initial: T): [T, (v: T | ((prev: T) => T)) => void] {
  const { key } = useLocation();
  const id = `ppm:entrada:${key}:${name}`;
  const [value, setValue] = useState<T>(() => {
    try { const raw = sessionStorage.getItem(id); return raw === null ? initial : (JSON.parse(raw) as T); } catch { return initial; }
  });
  const set = useCallback((v: T | ((prev: T) => T)) => setValue((prev) => {
    const next = typeof v === "function" ? (v as (prev: T) => T)(prev) : v;
    try { sessionStorage.setItem(id, JSON.stringify(next)); } catch { /* sin espacio: se pierde al volver */ }
    return next;
  }), [id]);
  return [value, set];
}

/** Salir de un formulario guardado a `path` (al editar, el detalle del movimiento). Si llegaste desde
 *  esa misma pantalla, vuelve en el historial: así no queda una copia del detalle encima de la otra y
 *  su flecha te regresa a donde estabas antes (la tarjeta, la cuenta). Si no, la reemplaza. */
export function useLeaveTo(): (path: string) => void {
  const navigate = useNavigate();
  const back = useBack();
  const { key } = useLocation();
  return useCallback((path: string) => {
    const prev = read()[key];
    if (prev && prev.path + prev.search === path) back();
    else navigate(path, { replace: true });
  }, [back, key, navigate]);
}

/** Dónde estabas en cada entrada del historial (auditoría 21-dic). El navegador no lo maneja bien en
 *  una app así: al abrir otra pantalla seguía a la altura de la anterior (si ya estaba en memoria) y al
 *  volver a veces no alcanzaba a bajar porque la lista llegaba después. Lo que abres empieza arriba;
 *  al volver con atrás, quedas donde estabas. Cambiar solo el filtro o el mes (la misma ruta) no mueve
 *  nada. En la computadora el detalle tiene su propio scroll (.pane-detail): también empieza arriba. */
const positions = new Map<string, number>();

export function ScrollMemory() {
  const location = useLocation();
  const type = useNavigationType();
  const current = useRef({ key: location.key, path: location.pathname });

  useEffect(() => {
    if ("scrollRestoration" in window.history) window.history.scrollRestoration = "manual";
    const save = () => positions.set(current.current.key, window.scrollY);
    window.addEventListener("scroll", save, { passive: true });
    return () => window.removeEventListener("scroll", save);
  }, []);

  useLayoutEffect(() => {
    const before = current.current;
    if (before.key === location.key) return;
    current.current = { key: location.key, path: location.pathname };
    if (type === "POP") {
      const target = positions.get(location.key) ?? 0;
      // La lista puede llegar unos cuadros después: se reintenta hasta un segundo, salvo que la persona ya se mueva
      let tries = 0;
      let stop = false;
      const quit = () => { stop = true; };
      window.addEventListener("touchstart", quit, { once: true, passive: true });
      window.addEventListener("wheel", quit, { once: true, passive: true });
      const go = () => {
        if (stop) return;
        window.scrollTo(0, target);
        if (Math.abs(window.scrollY - target) > 2 && ++tries < 60) requestAnimationFrame(go);
        else { window.removeEventListener("touchstart", quit); window.removeEventListener("wheel", quit); }
      };
      go();
    } else if (before.path !== location.pathname) {
      window.scrollTo(0, 0);
      document.querySelector(".pane-detail")?.scrollTo(0, 0);
    }
  }, [location.key, location.pathname, type]);

  return null;
}
