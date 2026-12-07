.PHONY: up down reset seed hooks check lint lint-fix type-check test docker-test \
		synth deploy-dev deploy-prod destroy-dev clean

# ── Quality ───────────────────────────────────────────────────────────────────

check: lint type-check test

lint:
	uv run ruff check
	uv run ruff format --check
	uv run lint-imports

lint-fix:
	uv run ruff check --fix
	uv run ruff format

hooks:
	uv run pre-commit install

type-check:
	uv run --group infra ty check app.py config.py 'src/ml_platform/*.py' 'src/**/infrastructure.py' 'src/**/constants.py'
	uv run --group api --group mlflow --group inference-training ty check 'src/**/runtime' src/ml_platform/feature_store/feature_repo scripts

test:
	uv run --group infra pytest tests/unit --ignore=tests/unit/test_schemas.py
	uv run --group api pytest tests/api
	uv run --group inference-training pytest --ignore=cdk.out tests/unit/test_schemas.py

# ── Docker ────────────────────────────────────────────────────────────────────

up:
	docker compose --env-file .env.local --profile jobs create --build training inference
	docker compose --env-file .env.local up --build --watch

down:
	docker compose --env-file .env.local --profile jobs down --remove-orphans

reset:
	docker compose --env-file .env.local --profile jobs down --remove-orphans --volumes

seed:
	docker compose --env-file .env.local --profile jobs run --rm seed

docker-test:
	docker compose --env-file .env.local --profile jobs build $(MODULE)

# ── CDK ───────────────────────────────────────────────────────────────────────

synth:
	uv run --group infra cdk synth

deploy-dev:
	uv run --group infra cdk deploy "dev/*" --require-approval never

deploy-prod:
	uv run --group infra cdk deploy "prod/*"

destroy-dev:
	uv run --group infra cdk destroy "dev/*"

# ── Cleanup ───────────────────────────────────────────────────────────────────

clean:
	rm -rf cdk.out
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true