# syntax=docker/dockerfile:1.7
# SecureRAG Enterprise frontend — Vite build served by nginx with an /api proxy.
FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.ts index.html ./
COPY src ./src
# Baked-in API base is empty: the browser calls same-origin /api and nginx proxies it.
ENV VITE_API_BASE=""
RUN npm run build

FROM nginx:1.27-alpine AS runtime

RUN rm -f /etc/nginx/conf.d/default.conf \
    && addgroup -S web && adduser -S -G web web \
    && mkdir -p /var/cache/nginx /var/run \
    && chown -R web:web /var/cache/nginx /var/run /usr/share/nginx/html

COPY nginx.conf /etc/nginx/conf.d/securerag.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=5 \
    CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
