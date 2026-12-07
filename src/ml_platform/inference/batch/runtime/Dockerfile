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
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-editable --no-dev --no-default-groups --group inference-training

# Cache Layer 2: Project Code & Installation
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-editable --no-dev --no-default-groups --group inference-training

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
RUN python -c "import ml_platform.inference.batch.runtime.predict"

# ECS agent injects env vars at runtime (see inference/infrastructure.py):
#   FEATURE_BUCKET       — S3 bucket for Feast offline store
#   ONLINE_TABLE         — DynamoDB table for Feast online store
#   MLFLOW_TRACKING_URI  — injected from SSM Parameter Store at task start
#   PREDICTIONS_PREFIX   — S3 URI prefix for batch prediction output
CMD ["ml-platform-predict"]
