FROM python:3.12.13-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-default-groups --no-install-project
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1

FROM base AS rag
RUN uv sync --locked --no-default-groups --group rag --no-install-project \
    && mkdir /app/.models && chown 10001 /app/.models
ENV HOME=/app/.models

COPY conf/ conf/
COPY src/ src/
COPY data/knowledge.jsonl data/
USER 10001
CMD ["python", "-m", "src.rag.indexing"]

FROM base AS domain
COPY conf/ conf/
COPY src/ src/
COPY data/service_state.json data/
USER 10001
CMD ["uvicorn", "src.domain.main:app", "--host", "0.0.0.0", "--port", "8000"]
