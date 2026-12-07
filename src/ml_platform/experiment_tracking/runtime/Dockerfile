# A stage of its own, so update tools see the pinned uv version
FROM ghcr.io/astral-sh/uv:0.11.25 AS uv

# ==============================================================================
# STAGE 1: THE BUILDER
# ==============================================================================
# Docker Hub's official image, mirrored on ECR Public, which rate-limits
# anonymous pulls far less
FROM public.ecr.aws/docker/library/python:3.12-slim AS builder

COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1
ENV UV_NO_PROGRESS=1
ENV UV_LINK_MODE=copy

WORKDIR /app

# Cache Layer 1: Third-Party Dependencies Only
# Uses mount caches and binds for fast, reproducible lockfile installations.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-editable --no-dev --no-default-groups --group mlflow

# Cache Layer 2: Project Code & Installation
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-editable --no-dev --no-default-groups --group mlflow

# ==============================================================================
# STAGE 2: FINAL RUNTIME
# ==============================================================================
FROM public.ecr.aws/docker/library/python:3.12-slim

WORKDIR /app

# Copy the virtual environment intact from the builder (no source files copied to runtime stage!)
COPY --from=builder /app/.venv /app/.venv

# Activate virtual environment by default
ENV PATH="/app/.venv/bin:$PATH"

# Fail the build if the image cannot import what it runs
RUN python -c "import mlflow.server, psycopg2, boto3"

# MLflow's job workers serve GenAI features (judges, online scoring, prompt
# optimization) and cost about 1.2 GB of memory. Re-enable them when LLM
# evaluation arrives.
ENV MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false

# Where the server listens, read natively by `mlflow server`. 0.0.0.0 accepts
# connections from outside the container; MLflow's default, 127.0.0.1, would
# only accept them from inside it.
# It listens on MLflow's default port, 5000.
ENV MLFLOW_HOST=0.0.0.0

# ECS agent injects the following env vars at container start via ECS Secrets:
#   PGUSER, PGPASSWORD, PGHOST, PGPORT, PGDATABASE
# and plain env vars, read natively by `mlflow server`:
#   MLFLOW_ARTIFACTS_DESTINATION
#
# The CMD below constructs the Postgres backend store URI from those vars
# so no plaintext credentials appear in this image or the task definition.
CMD ["sh", "-c", \
     "exec python -m mlflow server \
       --backend-store-uri postgresql://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${PGDATABASE} \
       --allowed-hosts '*' \
       --cors-allowed-origins '*' \
       --workers 1"]
