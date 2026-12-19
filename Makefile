.PHONY: build up down restart ps logs migrate test test-unit test-integration lint check

SERVICE_DIR := course-service
IMAGE := course-service/mihailov:20261219

build:
	docker build -t $(IMAGE) ./$(SERVICE_DIR)

up:
	docker compose up -d --build

down:
	docker compose down

restart:
	docker compose restart

ps:
	docker compose ps

logs:
	docker compose logs -f --tail=100

migrate:
	docker compose run --rm migrations

test:
	cd $(SERVICE_DIR) && uv run pytest

test-unit:
	cd $(SERVICE_DIR) && uv run pytest -m unit --no-cov

test-integration:
	cd $(SERVICE_DIR) && uv run pytest -m integration --no-cov

lint:
	cd $(SERVICE_DIR) && uv run ruff check src tests scripts migrations/env.py && uv run mypy src

check: lint test
