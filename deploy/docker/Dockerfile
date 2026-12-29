FROM node:24-bookworm-slim AS frontend
WORKDIR /app/frontend
RUN npm install --global pnpm@11
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    KEYMIND_SNAPSHOT_DIR=/data/snapshots KEYMIND_VOICE_LOG=0 UVICORN_WORKERS=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 keymind \
    && useradd --uid 10001 --gid keymind --create-home keymind \
    && install -d -o keymind -g keymind -m 0700 /app/.local \
    && install -d -m 0555 /data/snapshots
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY knowledge/ knowledge/
# V3 知识构建需核对内部规则引用的底稿路径。
COPY docs/商品详细参数采集规范.md docs/
COPY --from=frontend /app/frontend/dist frontend/dist
USER keymind
EXPOSE 8788
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8788/api/v1/features', timeout=3).close()"]
# 空主机名让 Python 在容器内监听所有接口。只有 nginx 向宿主机映射 HTTP 端口。
CMD ["sh", "-c", "exec uvicorn backend.composition:app --host '' --port 8788 --workers \"$UVICORN_WORKERS\" --no-access-log"]
