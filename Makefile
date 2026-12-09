# Same targets locally and in CI. Uses Docker Compose, or podman-compose when Docker is absent.
COMPOSE ?= $(shell command -v docker >/dev/null 2>&1 && echo "docker compose" || echo "podman-compose")
RUN_API = $(COMPOSE) run --rm api

.PHONY: up down build migrate makemigrations shell test lint check logs

up:            ## start the local stack
	$(COMPOSE) up -d --build

down:          ## stop the local stack
	$(COMPOSE) down

build:
	$(COMPOSE) build api

migrate:
	$(RUN_API) python manage.py migrate

makemigrations:
	$(RUN_API) python manage.py makemigrations

shell:
	$(RUN_API) python manage.py shell

logs:
	$(COMPOSE) logs -f api worker beat

test:          ## backend tests
	$(RUN_API) pytest

lint:          ## backend lint
	$(RUN_API) ruff check .
	$(RUN_API) ruff format --check .

check: lint test   ## everything CI runs; grows as the web and mobile apps land
	$(RUN_API) python manage.py makemigrations --check --dry-run
