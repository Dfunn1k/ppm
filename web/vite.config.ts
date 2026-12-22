/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";

import { defineConfig } from "vite";

import { iconFont, preloadFonts, swVersion } from "./vite-plugins";

// La web y la API parecen «la misma casa»: el navegador llama a /api/… y Vite lo reenvía
// a la API sin el prefijo. Así la cookie de sesión funciona sola, sin CORS.
const apiTarget = process.env.API_TARGET ?? "http://localhost:8000";

// La versión de PPM (una sola para todo, decisión «Versiones de PPM»): la de package.json, al pie de Más
const version = (JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as { version: string }).version;

export default defineConfig({
  plugins: [react(), tailwindcss(), iconFont(), preloadFonts(), swVersion(version)],
  define: { __PPM_VERSION__: JSON.stringify(version) },
  build: {
    rollupOptions: {
      output: {
        // React, el router y TanStack Query en un archivo aparte: cambian poco, así una versión nueva de
        // PPM no obliga al celular a bajarlos otra vez (el resto cambia en cada versión)
        manualChunks: (id) => (/node_modules\/(\.pnpm\/[^/]+\/node_modules\/)?(react|react-dom|scheduler|react-router|@tanstack)\//.test(id) ? "vendor" : undefined),
      },
    },
  },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    port: 5173,
    allowedHosts: ["web"], // el nombre del servicio en Docker Compose, para las pruebas de Playwright
    // En Docker sobre WSL los cambios a veces no avisan: WATCH_POLLING=true los revisa cada tanto
    watch: process.env.WATCH_POLLING === "true" ? { usePolling: true, interval: 300 } : undefined,
    proxy: {
      "/api": {
        target: apiTarget,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      // Claude en PPM: el portero OAuth se descubre en la raíz, como en producción (web/Caddyfile)
      "/.well-known/oauth-": { target: apiTarget },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
