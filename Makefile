.PHONY: env up seed health test down

env:
	python3 tools/init_env.py

up: env
	docker compose up -d --build --wait --wait-timeout 90

seed: env
	docker compose exec -T domain python -m src.domain.seed
	docker compose run --rm --build rag

health: env
	uv run --locked --env-file .env python -m tools.health

test: env
	uv run --locked --env-file .env python -m pytest -q

down: env
	docker compose down

.PHONY: chat traces

chat: env
	uv run --locked --env-file .env python -m tools.chat $(ARGS)

traces: env
	uv run --locked --env-file .env python -m tools.traces $(IDS)

.PHONY: eval-dev evaluate eval-score
OUT ?= reports/evaluation

eval-dev: env
	uv run --locked --env-file .env python -m evaluation.run

evaluate: env
	uv run --locked --env-file .env python -m evaluation.run --live $(OUT)

eval-score:
	uv run --locked python -m evaluation.score $(OUT)

.PHONY: load
LOAD_OUT ?= reports/load

load: env
	uv run --locked --env-file .env python -m evaluation.load $(LOAD_OUT)
