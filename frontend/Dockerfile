FROM node:24-bookworm-slim AS build
WORKDIR /srv/web
ENV NEXT_TELEMETRY_DISABLED=1 DOCPILOT_STANDALONE=1 API_BASE_URL=http://api:8001
COPY package.json package-lock.json ./
ARG NPM_CONFIG_REPLACE_REGISTRY_HOST=npmjs
RUN npm ci --no-audit --no-fund
COPY next.config.ts tsconfig.json ./
COPY scripts/pdf-assets.mjs ./scripts/
COPY app ./app
COPY public ./public
RUN npm run build

FROM node:24-bookworm-slim
WORKDIR /srv/web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0 API_BASE_URL=http://api:8001
COPY --from=build --chown=node:node /srv/web/.next/standalone ./
COPY --from=build --chown=node:node /srv/web/.next/static ./.next/static
COPY --from=build --chown=node:node /srv/web/public ./public
USER node
EXPOSE 3000
CMD ["node","server.js"]
