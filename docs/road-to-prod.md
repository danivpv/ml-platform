# Path to Production

Companion to `ml-platform-prd.md`. This is the v2+ roadmap: the epics required to scale the ML Platform for multi-user collaboration and production readiness, in the order they are built. Epics after Epic 4 are not ordered yet.

## Epic 1: Developer Experience & Delivery (in progress)

- **Local Development (done):** `docker compose` runs the API, Postgres, MLflow, SeaweedFS, DynamoDB Local and the job containers without AWS.
- **Agent Conventions (done):** `AGENTS.md` holds the design patterns and working agreements for coding agents; agent skills are configured outside the repo.
- **AWS Access & Environments:** The CDK app deploys one stage per account (`dev`, `prod`). What remains: create the accounts in AWS Organizations, IAM Identity Center permission sets in place of IP-locked security groups, and bootstrap the accounts with cross-account trust. Staging later.

## Epic 2: Online Serving (next)

- **Feature Materialization:** Feast materialization from the offline store (S3) to the online store (DynamoDB), run as a scheduled one-step job through the existing `JobRunner` and `Scheduler`.
- **Schedule Reliability:** Schedules target the task definition family so a deploy does not break them, with a dead-letter queue, a retry policy and an alarm on failed runs.
- **BentoML Online Serving:** An online serving endpoint on ECS Fargate that loads MLflow `@champion` models at runtime. Framework-level process isolation keeps one memory leak from crashing all models, and models scale horizontally without paying a 200MB base RAM tax per model.
- **Online Feature Retrieval:** Feast's DynamoDB online store (`get_online_features()`) for low-latency feature lookups during inference.
- **Rollout:** Model and image changes reach serving with `make deploy-dev` until the Epic 4 pipeline promotes them.

## Epic 3: Training, Pipelines & Multi-Model Support

- **Real Use Case Implementation:** Introduce a second real-world use case (e.g., fraud detection or pricing) to force the decoupling of the current hardcoded training loops.
- **Training Protocol:** Define a strict `BaseMLModel` protocol and `TrainingDispatcher` so the same ECS training container can dynamically pull features and train any conformant model using metadata from the catalog.
- **Pipeline Orchestration:** One generic Step Functions state machine runs ordered steps (PRD 2.8).
- **Run History & Audit:** Pipeline versions, schedules pinned to a version, run records from AWS state-change events, and an append-only audit log (PRD 2.9).
- **Reproducibility:** Pin the training data snapshot (anchor `get_historical_features()` to a fixed timestamp) and log dependency lockfile hashes on the MLflow run.
- **IAM Boundaries:** Scope the API's `ecs:RunTask` to the job task definition families (PRD 4.1).

## Epic 4: DevSecOps & FinOps Guardrails

- **CI/CD & Gates:** A pipeline promoting the stages (tool open: CDK Pipelines or GitHub Actions): a non-mutating check step (lint, types, tests), synth (it needs no account lookups), container image scanning, deploy to dev, manual approval before prod. `make deploy-prod` goes once the pipeline promotes prod.
- **Supply Chain:** Automated library upgrades (e.g., Dependabot's `uv` and `docker` ecosystems) and dependency and container CVE scanning in the pipeline. Base images pinned by digest; uv is already its own `FROM` stage so update tools see it.
- **Python Upgrade:** Move to Python 3.14 or later: `.python-version`, `requires-python`, the base image tag in the four Dockerfiles and the sample in `docs/dependency-architecture.md`. Upgrade the tools with it: ty (locked at 0.0.56, now past 1.0), Ruff (locked at 0.15.20) and the FastAPI ecosystem (FastAPI, Pydantic, SQLModel). ty in particular ships new checks fast; review its release notes for what to enable.
- **IAM Least Privilege:** Drop the training and inference roles' grants on the MLflow artifacts bucket if MLflow proxies artifact uploads, which a dev run confirms.
- **Security Linting:** Security lint rules for Python and `cdk-nag` for the CDK app, as blocking gates; typing as a blocking gate. Add the check-only `pre-commit/pre-commit-hooks` hooks to `.pre-commit-config.yaml`: `detect-private-key`, `detect-aws-credentials` and `check-added-large-files`.
- **Network Least Privilege:** Remove preparatory ingress rules.
- **WAF & HTTPS:** ACM-issued TLS and AWS WAF in front of the Application Load Balancer.
- **Data Protection:** SSE-KMS with customer-managed keys (CMK) on S3 buckets holding sensitive training data.
- **Cost Guardrails:** Required cost allocation tags, budgets, and a NAT Gateway data-charge audit (Gateway Endpoints for S3 and DynamoDB).
- **Compute Costs:** Fargate versus EC2 launch types, Graviton (ARM64, cheaper per vCPU on Fargate, needs ARM image builds), and VPC endpoints for ECR.

## Later Epics (unordered)

### Production Readiness

- **High Availability:** A per-stage deploy parameter like `retain_data`: prod gets Multi-AZ RDS, one NAT gateway per zone and two tasks per service. Today both stages run them in one zone.

### Packaging

- **uv Workspace:** One package per service and per library (published to CodeArtifact later), keeping the CDK logical-unit layout. Declared dependencies would replace the shared `runtime/` and its extra rebuilds (PRD 2.13).

### Observability
Today: a CloudWatch dashboard and alarms on infrastructure metrics, and JSON logs on stdout.
- **Request Tracing:** A correlation ID middleware carrying trace IDs across logs and downstream AWS calls; OpenTelemetry or X-Ray on the API.
- **Log-Driven Alarms:** Metric filters and alarms on JSON log fields (e.g., `$.level = "ERROR"`).
- **Service Identity:** A `service` field on every log line from `OTEL_SERVICE_NAME`, set per deployment. Error bodies as RFC 9457 Problem Details, with the error id as an extension field. Today only the error id range (catalog `1xxx`, training `2xxx`) names the service.

### Advanced Lifecycle & UI
- **Promotion Mechanism:** MLflow model aliases (`@champion`, `@challenger`) rather than fixed stages.
- **Approval Gates:** Automated sign-off before an alias moves (e.g., don't reassign `@champion` unless the new version beats the current one on a validation set).
- **API Enhancements:**
  - `POST /v1/models/{name}/promote` → Reassign `@champion` alias (with validation gate).
  - `DELETE /v1/models/{name}/champion` → Roll back to the previous version via alias reassignment.
- **Next.js Integration:** A web application for model interaction, prediction debugging, and catalog discovery.

### Model Monitoring & Validation
- **Drift & Performance Tracking:** Continuous monitoring to detect feature drift and accuracy decay (this tells you when a model has silently gone stale).
- **Input Validation:** Extend runtime pydantic schemas with strict sanity bounds (not just types) so malformed inputs are rejected before they reach the scoring layer.

### Agent Access
- **MCP Interface:** Expose the platform's commands and queries as MCP tools through Amazon Bedrock AgentCore Gateway, behind the same validation, errors and IAM as HTTP clients.

### Long-Term Data Platform & ETL Integration

In v1 and v2, feature engineering is handled via lightweight domain ETL scripts that output Parquet files to the offline S3 bucket. As the platform scales, this evolves into a formal Data Platform integration:
- **Dedicated Transformation Engines:** Replacing single-node scripts with scalable ETL pipelines (e.g., AWS Glue, EMR Spark, or dbt on Snowflake/Redshift) that run on automated cron schedules.
- **Data Quality & Schema Contracts:** Automated data validation (e.g., Great Expectations) enforcing nullity, type checks, and distribution bounds before allowing Feast to ingest.
- **Cross-Team Feature Governance:** Decoupling raw data preparation from ML training jobs entirely, enabling data engineering teams to own offline S3 feature generation.
