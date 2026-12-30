# 仓库根目录为上下文。镜像仅构建静态文件，鉴权与托管由本地 API 负责。
FROM node:24.22.3-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530 AS compile
WORKDIR /workspace/apps/web
RUN npm install --global --ignore-scripts --no-audit --no-fund pnpm@11.28.5
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts
COPY apps/contracts/openapi.json ../contracts/openapi.json
COPY apps/web/harness.lock apps/web/cordis.patch.yml apps/web/tsconfig.json ./
COPY apps/web/eslint.config.mjs apps/web/prettier.config.mjs apps/web/playwright.config.ts ./
COPY tests/e2e/poc.spec.ts /workspace/tests/e2e/poc.spec.ts
COPY apps/web/src ./src
RUN --network=none pnpm run lint && pnpm run build

FROM scratch AS assets
COPY --from=compile /workspace/apps/web/dist/index.html /index.html
COPY --from=compile /workspace/apps/web/dist/assets/ /assets/
