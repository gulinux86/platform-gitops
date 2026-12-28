# Build: install exactly the lockfile, run the tests, then drop anything only the
# tests needed.
FROM node:24-trixie-slim@sha256:dba4ec110a0d6a2f5c030319586a231e634325e344b80577e25f9cbf303aa6f7 AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY src ./src
COPY test ./test
COPY openapi.json ./
RUN npm test && npm prune --omit=dev

# Runtime: distroless Node.js, numeric non-root user (65532) — the platform's
# runAsNonRoot cannot verify a user given by name. No shell, no npm.
FROM gcr.io/distroless/nodejs24-debian13:nonroot@sha256:5fdb66b60fd1637afb585b529db7d4a3c58df77d6deecae93e6fb918844497fe
WORKDIR /srv
COPY --from=build /src/package.json ./
COPY --from=build /src/node_modules ./node_modules
COPY --from=build /src/src ./src
USER 65532:65532
EXPOSE 8080
CMD ["src/server.js"]
