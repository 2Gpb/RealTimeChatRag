FROM python:3.12.13-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-default-groups --no-install-project
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1

COPY conf/ conf/
COPY src/core/config.py src/core/

FROM base AS retrieval
RUN uv sync --locked --no-default-groups --group rag --no-install-project \
    && mkdir /app/.models && chown 10001 /app/.models
ENV HOME=/app/.models
COPY src/core/embeddings.py src/core/
COPY src/rag/schemas.py src/rag/

FROM retrieval AS rag
COPY src/rag/indexing.py src/rag/
COPY data/knowledge.jsonl data/
USER 10001
CMD ["python", "-m", "src.rag.indexing"]

FROM retrieval AS agent
RUN HOME=/root uv sync --locked --no-default-groups --group rag --group agent --no-install-project
COPY src/core/auth.py src/core/database.py src/core/domain_api.py src/core/
COPY src/rag/retrieval.py src/rag/
COPY src/memory/ src/memory/
COPY src/agent/ src/agent/
COPY prompts/ prompts/
USER 10001
CMD ["uvicorn", "src.agent.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS domain
COPY src/core/auth.py src/core/database.py src/core/domain_api.py src/core/
COPY src/domain/ src/domain/
COPY data/service_state.json data/
USER 10001
CMD ["uvicorn", "src.domain.main:app", "--host", "0.0.0.0", "--port", "8000"]
