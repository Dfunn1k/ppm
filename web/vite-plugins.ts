// Los plugins de Vite propios de PPM (auditoría de velocidad, 21-dic-2026).
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import type { Plugin } from "vite";

import { iconFontUrl } from "./src/lib/iconFontUrl";

const sha = (b: Buffer | string) => createHash("sha256").update(b).digest("hex");

// Un Chrome actual: Google Fonts da woff2 según el navegador que pide
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

/** Baja de Google la fuente estática con esos íconos; la guarda en .vite/ para no pedirla en cada arranque. */
async function download(icons: string[], fill: boolean): Promise<Buffer> {
  const url = iconFontUrl(icons, fill);
  const dir = join(process.cwd(), ".vite", "ppm-icons");
  const file = join(dir, `${sha(url).slice(0, 16)}.woff2`);
  if (existsSync(file)) return readFileSync(file);
  const css = await (await fetch(url, { headers: { "user-agent": UA } })).text();
  const src = /url\((https:[^)]+)\)\s*format\('woff2'\)/.exec(css)?.[1];
  if (!src) throw new Error(`Google Fonts no devolvió la fuente de íconos: ${css.slice(0, 200)}`);
  const res = await fetch(src);
  if (!res.ok) throw new Error(`No se pudo bajar la fuente de íconos (${res.status})`);
  const buf = Buffer.from(await res.arrayBuffer());
  mkdirSync(dir, { recursive: true });
  writeFileSync(file, buf);
  return buf;
}

type Font = { family: string; path: string; buf: Buffer };

/** La fuente de íconos de la interfaz, servida por PPM y estática: dos archivos (normal y rellena) con
 *  solo los íconos de src/data/ui-icons.json. index.html la declara y precarga la normal, así ya no
 *  espera una hoja de estilos de otro dominio antes de pintar. La rellena se baja solo si se usa. */
export function iconFont(): Plugin {
  const icons = JSON.parse(readFileSync(new URL("./src/data/ui-icons.json", import.meta.url), "utf8")) as string[];
  let fonts: Promise<Font[]> | null = null;
  const load = () => (fonts ??= Promise.all([
    download(icons, false).then((buf) => ({ family: "PPM Icons", path: `assets/icons-${sha(buf).slice(0, 8)}.woff2`, buf })),
    download(icons, true).then((buf) => ({ family: "PPM Icons Fill", path: `assets/icons-fill-${sha(buf).slice(0, 8)}.woff2`, buf })),
  ]));
  let build = false;
  return {
    name: "ppm-icon-font",
    configResolved(config) { build = config.command === "build"; },
    async buildStart() {
      if (!build) return;
      for (const f of await load()) this.emitFile({ type: "asset", fileName: f.path, source: f.buf });
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (!req.url?.startsWith("/assets/icons")) return next();
        load().then((all) => {
          const hit = all.find((f) => `/${f.path}` === req.url);
          if (!hit) return next();
          res.setHeader("content-type", "font/woff2");
          res.end(hit.buf);
        }, next);
      });
    },
    transformIndexHtml: {
      order: "pre",
      async handler(html) {
        const [normal, fill] = await load();
        const face = (f: Font) => `@font-face{font-family:"${f.family}";font-style:normal;font-weight:400;font-display:block;src:url(/${f.path}) format("woff2")}`;
        return html.replace("<!--ppm-icon-font-->",
          `<link rel="preload" href="/${normal!.path}" as="font" type="font/woff2" crossorigin />\n    <style>${face(normal!)}${face(fill!)}</style>`);
      },
    },
  };
}

/** Precarga las fuentes de texto que pinta la primera pantalla: el título grande (Bricolage, lo que
 *  Lighthouse mide como LCP en el Inicio) y IBM Plex Sans normal y seminegrita. Sin esto el navegador
 *  las descubre recién al leer el CSS. Solo al construir: en desarrollo los nombres no llevan huella. */
export function preloadFonts(): Plugin {
  const wanted = [/bricolage-grotesque-latin-opsz-normal-.*\.woff2$/, /ibm-plex-sans-latin-400-normal-.*\.woff2$/, /ibm-plex-sans-latin-600-normal-.*\.woff2$/];
  return {
    name: "ppm-preload-fonts",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(_html, ctx) {
        const files = Object.keys(ctx.bundle ?? {});
        return wanted.flatMap((re) => {
          const f = files.find((n) => re.test(n));
          if (!f) throw new Error(`No encontré la fuente para precargar: ${re}`);
          return [{ tag: "link", attrs: { rel: "preload", href: `/${f}`, as: "font", type: "font/woff2", crossorigin: "" }, injectTo: "head" as const }];
        });
      },
    },
  };
}

/** El service worker guarda los archivos de la app en una caja con el nombre de esta compilación: al
 *  salir una versión nueva, sw.js cambia, el navegador lo actualiza y borra la caja anterior (antes la
 *  caja se llamaba siempre igual y juntaba los archivos de todas las versiones en el celular). */
export function swVersion(version: string): Plugin {
  return {
    name: "ppm-sw-version",
    apply: "build",
    writeBundle(options, bundle) {
      const dir = options.dir ?? "dist";
      const file = join(dir, "sw.js");
      const id = sha(Object.keys(bundle).sort().join()).slice(0, 8);
      const src = readFileSync(file, "utf8");
      if (!src.includes("__PPM_BUILD__")) throw new Error("sw.js no tiene __PPM_BUILD__");
      writeFileSync(file, src.replace("__PPM_BUILD__", `${version}-${id}`));
    },
  };
}
