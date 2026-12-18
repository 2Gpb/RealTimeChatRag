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
