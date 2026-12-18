FROM python:3.12.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-dev --no-install-project

ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1

COPY conf/ conf/
COPY src/ src/
COPY data/service_state.json data/

USER 10001

CMD ["uvicorn", "src.domain.main:app", "--host", "0.0.0.0", "--port", "8000"]
