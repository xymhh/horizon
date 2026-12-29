FROM node:22-slim AS frontend-build
WORKDIR /app/frontend
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.12-slim
# ffmpeg 供媒体信息提取；playwright 系统依赖供 cloakbrowser 的 Chromium
# 跑 hdhaven 人机验证（Turnstile）自动登录用。
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
        fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea fontconfig \
        fonts-noto-color-emoji fonts-freefont-ttf fonts-unifont \
        fonts-ipafont-gothic fonts-wqy-zenhei fonts-tlwg-loma-otf \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CLOAKBROWSER_AUTO_UPDATE=false
COPY backend/requirements.txt ./requirements.txt
# cloakbrowser 新版浏览器二进制需 license key（免费领取）才能下载，
# 构建时没 key 就跳过，运行时填了 CLOAKBROWSER_LICENSE_KEY 后首次登录自动下载。
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install-deps chromium \
    && (python -m cloakbrowser install || true) \
    && rm -rf /var/lib/apt/lists/*
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
ARG HORIZON_GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$HORIZON_GIT_SHA
ENV HORIZON_GIT_SHA=$HORIZON_GIT_SHA
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
