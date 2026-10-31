# syntax=docker/dockerfile:1
FROM node:24-alpine AS build
ENV NEXT_TELEMETRY_DISABLED=1 \
    NODE_EXTRA_CA_CERTS=/tmp/extra-ca/bundle.pem
# CAs opcionais da máquina: necessárias se um antivírus ou proxy inspeciona o HTTPS.
COPY --from=extra_ca . /tmp/extra-ca/
RUN find /tmp/extra-ca -name '*.crt' -exec cat {} + > /tmp/extra-ca/bundle.pem
RUN corepack enable
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM node:24-alpine AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /app
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
