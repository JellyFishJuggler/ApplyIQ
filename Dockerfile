FROM node:24-bookworm-slim AS frontend-build

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY --from=frontend-build /frontend/dist ./frontend/dist

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# State lives in DATABASE_URL (Postgres + pgvector); no local volume is needed.
EXPOSE 8000

CMD ["sh", "-c", "uv run --no-sync uvicorn src.chatbot.api:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
