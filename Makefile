.PHONY: env up health down

env: .env

.env:
	@umask 077; set -eC; password=$$(python3 -c 'import secrets; print(secrets.token_hex(24))'); \
	sed "s/^POSTGRES_PASSWORD=$$/POSTGRES_PASSWORD=$$password/" .env.example > .env

up: env
	docker compose up -d --wait --wait-timeout 90

health: env
	uv run --locked --env-file .env python tools/health.py

down: env
	docker compose down
