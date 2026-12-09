# Producción: una compilación, dos destinos para una transición coordinada.
# static: archivos sin TLS/proxy; standalone: el Caddy actual con TLS y API.
FROM node:22.18.0-bookworm-slim@sha256:752ea8a2f758c34002a0461bd9f1cee4f9a3c36d48494586f60ffce1fc708e0e AS build
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
WORKDIR /web
COPY package.json pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

# El modo compartido sirve solo archivos: no termina TLS ni reenvía la API.
FROM nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3 AS static
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build --chown=nginx:nginx /web/dist /srv
USER nginx
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD wget -q -O /dev/null http://127.0.0.1/healthz || exit 1
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]

# Compatibilidad: por defecto, el servidor existente sigue funcionando hasta
# que se programe explícitamente la transición con el proxy de entrada.
FROM caddy:2.10.0-alpine@sha256:ae4458638da8e1a91aafffb231c5f8778e964bca650c8a8cb23a7e8ac557aa3c AS standalone
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
