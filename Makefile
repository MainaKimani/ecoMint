# Same targets locally and in CI. Uses Docker Compose, or podman-compose when Docker is absent.
COMPOSE ?= $(shell command -v docker >/dev/null 2>&1 && echo "docker compose" || echo "podman-compose")
RUN_API = $(COMPOSE) run --rm api

.PHONY: up down build migrate makemigrations shell logs test lint format \
        migrations-check schema schema-check audit check

up:               ## start the local stack
	$(COMPOSE) up -d --build

down:             ## stop the local stack
	$(COMPOSE) down

build:
	$(COMPOSE) build api

migrate:          ## apply migrations and make sure the files bucket exists
	$(RUN_API) python manage.py migrate
	$(RUN_API) python manage.py ensure_bucket

makemigrations:
	$(RUN_API) python manage.py makemigrations

shell:
	$(RUN_API) python manage.py shell

logs:
	$(COMPOSE) logs -f api worker beat

format:           ## rewrite backend code in the house style
	$(RUN_API) sh -c "ruff format . && ruff check --fix ."

schema:           ## regenerate api/openapi.yaml after changing endpoints
	$(RUN_API) python manage.py spectacular --validate --fail-on-warn --file /api/openapi.yaml

# --- checks: `make check` runs all of them, locally and in CI ---

lint:
	$(RUN_API) sh -c "ruff check . && ruff format --check ."

test:
	$(RUN_API) pytest

migrations-check: ## fails if a model change has no migration
	$(RUN_API) python manage.py makemigrations --check --dry-run

schema-check:     ## fails if api/openapi.yaml doesn't match the code (run `make schema`)
	$(RUN_API) sh -c "python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml \
		&& diff -u /api/openapi.yaml /tmp/openapi.yaml"

audit:            ## known vulnerabilities in Python dependencies
	$(RUN_API) pip-audit --progress-spinner off

# The web and mobile checks join here once those apps exist.
check: lint test migrations-check schema-check audit
