# ML Platform MVP — Product Requirements Document

**Timebox:** 16 hours per phase (built solo)
**Goal:** Develop an ML platform for the full model lifecycle applying industry best practices. Understand the reasoning and tradeoffs behind these best practices.
**Guiding constraints:** lowest reasonable cost, AWS-native services only, one AWS account per stage (dev and prod may share a sandbox account until CI/CD), no monorepo (one component, several logical units).

---

## 1. Scope boundaries

**v1 — single-model pipeline:**
- In v1, we built a single model pipeline with foundational scaffolding that can easily evolve.
- CDK app with feature store, experiment tracking, training, and batch inference constructs
- Feast: offline store (S3) + online store (DynamoDB) + registry
- MLflow: tracking server (Fargate), Postgres backend store, S3 artifacts, model registry
- Scikit-learn training and batch inference
- Minimal CloudWatch monitoring for infra health
- Manual `cdk deploy` via CLI/SSO profile throughout the build

**v2 — Model Catalog & Platform Boundary (current active scope):**
- Integrated a Model Catalog using a FastAPI runtime to serve as the orchestrator.
- Established the platform boundary with an Application Load Balancer (ALB) and NAT Gateway, routing internet traffic securely to isolated private subnets.
- Integrated ORM and Alembic for async SQLAlchemy schema migrations on the existing RDS Postgres database.
- Implemented scalable software design patterns including CQRS (Command Query Responsibility Segregation) and a Domain-Driven exception catalog.
- Added automated EventBridge schedule management via `aioboto3`.
- Local platform in Docker Compose built from the same Dockerfiles, entrypoints and environment contract as ECS, with jobs and schedules run locally (2.5).
- `JobRunner` and `Scheduler` interfaces with AWS and local backends, chosen once at startup (2.6).
- One CDK Stage per account (`dev`, `prod`) with stage-scoped names, a schedule group per stage, and data retention per stage (2.10).
- CI/CD (planned with the DevSecOps and FinOps guardrails, `road-to-prod.md` Epic 4; tool open: CDK Pipelines or GitHub Actions).

**Next: online serving.** Scheduled feature materialization, schedule reliability, BentoML on Fargate and Feast online retrieval. The epic order is in `road-to-prod.md`.

**Explicitly out of scope for v1/v2:**
- Real-time inference endpoint (Online Serving)
- Multi-step pipelines and run records (planned in 2.8 and 2.9)
- Model-quality monitoring (drift, accuracy decay)

---

## 2. Architecture decision log

Each entry: the user story it satisfies, alternatives considered, and what we're building.
*(Note: Decisions from Phase 1 are archived in the series documentation. The logs below reflect decisions made in the current development phase).*

### 2.1 Platform Boundary & Network Hardening (ALB + NAT Gateway)

**User story:** As the platform owner, I want to securely expose the Model Catalog API without placing containers directly in public subnets, establishing a robust security boundary.

| | |
|---|---|
| Alternatives considered | Defer network hardening to v3 to maintain development speed; keep using public subnets with IP-locked security groups |
| Decision | **Application Load Balancer (ALB) in public subnets, Fargate tasks in Private Subnets with a NAT Gateway** |
| Rationale | Taking the hit on development speed to set up the NAT/ALB *now* prevents massive technical debt and shadow-IT deployments later. An API boundary is completely meaningless if developers can bypass it via public IP addresses. The ALB is the way in for people; services reach each other by a private DNS name (Cloud Map namespace `<app>-<stage>.internal`, a private hosted zone that needs no domain). Through the ALB, a task's request would leave by the NAT gateway and be dropped by the ALB's security group. |

### 2.2 API Runtime & CQRS Pattern

**User story:** As a backend developer, I want a structured, scalable way to handle API business logic so that read queries and write commands remain decoupled and testable as the catalog grows.

| | |
|---|---|
| Alternatives considered | Django or Flask; Monolithic Service Class |
| Decision | **FastAPI with CQRS (Command Query Responsibility Segregation)** |
| Rationale | Django is too opinionated and ships with a synchronous ORM that fights our async architecture. Flask lacks native async and Pydantic validation. FastAPI provides native `async/await` (crucial so our EventBridge calls don't block the server). Structurally, using CQRS over a Monolithic Service Class prevents the inevitable 1000-line "God class" with a gigantic `__init__`, keeping commands and queries highly cohesive and testable. |

### 2.3 Database Migrations (Alembic + Async SQLAlchemy)

**User story:** As the platform operator, I want schema changes applied safely and version-controlled, avoiding ad-hoc SQL executions against the RDS database.

| | |
|---|---|
| Alternatives considered | SQLModel `metadata.create_all()`; manual SQL scripts |
| Decision | **Alembic migrations with async SQLAlchemy** |
| Rationale | `create_all()` is unacceptable for production as it doesn't handle schema evolution (like altering columns). Alembic provides a robust, version-controlled migration lifecycle. Using async SQLAlchemy aligns with FastAPI's async event loop, preventing database I/O from blocking the API. |

### 2.4 Observability: Structured Logging & Domain Exceptions

**User story:** As a client of the API, I want predictable error responses, and as an operator, I want to trace failures natively in CloudWatch without manual string parsing.

| | |
|---|---|
| Alternatives considered | Standard `logging.info()` string logs and raising raw `HTTPException(500)` in route handlers |
| Decision | **JSON-structured logging and a centralized Domain-Driven exception catalog** |
| Rationale | Raising generic HTTP exceptions scatters web logic throughout the domain. By combining JSON-structured logging (which CloudWatch parses natively) with strict Domain Exceptions (e.g., `ModelNotFoundError`), we guarantee that every error traces back to a specific domain operation rather than a generic web framework crash. A central exception handler maps these to standard API responses. |

### 2.5 Feedback Ladder (Local to Cloud)

**User story:** As the platform developer, I want fast checks first and slower, higher-fidelity checks later, so most mistakes surface before a cloud deploy.

| Level | Runs | Catches | Status |
|---|---|---|---|
| 0 `make check` | `lint`, `type-check`, `test` (unit and CDK assertions) on the host | Logic, request shapes, template regressions | Implemented |
| 1 `make up` | The platform in Compose, built from the repo's Dockerfiles, with jobs and schedules run locally | Routes, migrations, MLflow and S3 integration, container startup | Implemented |
| 2 `make docker-test` | Builds every image; each build imports what the container runs | Missing dependencies and packaging errors | Implemented |
| 3 local jobs | Training and inference containers on synthetic data (`make seed`), started by the API | Feature joins, model registration, scheduled inference | Implemented |
| 4 cloud | `cdk diff`, deploy, smoke test | IAM, networking, load balancer, real AWS behavior | Manual |

| | |
|---|---|
| Alternatives considered | AWS Emulator; SAM local; Compose for dependencies only with the API on the host; every container always running |
| Decision | **One Compose file describes the whole system. Services start by default and jobs sit in a `jobs` profile. Docker containers stand in for ECS tasks and asyncio tasks for EventBridge schedules; AWS Emulator deferred** |
| Rationale | Local containers should match what AWS runs, including `entrypoint.sh`, without a second startup path. `make up` syncs source into the API container for reload; `make down` keeps data and `make reset` deletes it. SAM local targets Lambda and API Gateway, and the platform runs on ECS Fargate. The emulator (read at v1.0.1046) does not execute container images on `RunTask`, does not test IAM, and its certificate does not cover compose service names. Revisit when online serving makes DynamoDB behavior matter. |

**MLflow job execution is disabled** (`MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` in its Dockerfile). The workers serve GenAI features (judges, online scoring, prompt optimization) and took local memory use from about 400 MB to 1.6 GB. Re-enable with LLM tracing and evaluation.

### 2.6 Job Execution and Scheduling Interfaces

**User story:** As the platform developer, I want to run the API without AWS, and to add pipelines later without reshaping the API.

| | |
|---|---|
| Alternatives considered | Calling boto3 from commands; one-job interfaces with ECS-specific results; a scheduler that builds its own ECS request |
| Decision | **`JobRunner` runs a sequence of `Step`s and reports a neutral `RunState`; `Scheduler` only takes a name, a cron expression and a target that the runner supplies. `JOB_BACKEND` selects `aws` (default: ECS and EventBridge) or `local` (Docker and asyncio)** |
| Rationale | A single job is a one-step sequence, so an orchestrator is a new `JobRunner`, not a new interface. `EcsJobRunner` accepts one step. The API exposes `run_id` and `/v1/runs/{run_id}`, which name no AWS service. `LocalJobRunner` copies the stopped job containers Compose creates, as ECS runs a task definition. `LocalScheduler` translates EventBridge `rate()` and `cron()` expressions and reloads schedules from the catalog at startup. The local backend says nothing about IAM or networking; level 4 covers those. |

Known limit: run status comes from ECS, which only guarantees stopped tasks for one hour, until runs are recorded (2.9).

### 2.7 Storage Backend (Superseded)

Level 3 runs the S3 code path against SeaweedFS in Compose (2.5), so no storage interface is needed. The number is kept so references to 2.8 onward stay valid.

### 2.8 Pipeline Orchestration (Planned, with the first pipeline)

**User story:** As an ML engineer, I want to compose steps such as materialize, train, evaluate and promote, without a CloudFormation deployment for each new pipeline.

| | |
|---|---|
| Alternatives considered | One state machine per pipeline in CDK; the API creating state machines at runtime; SageMaker Pipelines |
| Decision | **One generic Step Functions state machine, deployed once, that runs the steps passed as input** |
| Rationale | Pipelines become data, not infrastructure, and the API needs no permission to create state machines. An inline Map with `MaxConcurrency` 1 runs items in input order and stops when one fails. Limits: ordered steps only, no branching. `Retry` must sit on the inner task, because on the Map it re-runs every step. If branching is needed, runtime-created state machines can read the same records. |

### 2.9 Versioning, Run History and Audit (Planned, with the first pipeline)

**User story:** As the platform operator, I want to know what ran, with which definition and model, and who changed it.

| Table | Role | Changes how |
|---|---|---|
| `Pipeline` | Stable name | Rarely |
| `PipelineVersion` | Ordered steps and parameters | Never edited; a change is a new version |
| `Schedule` | Cron, model, enabled, pinned to a version (replaces `MLModel.cron_schedule`) | Edited in place |
| `Run` | Version used, parameters, task definition revision, AWS ID, state | State only |
| `AuditEvent` | Who changed what, with before and after | Append only |

| | |
|---|---|
| Alternatives considered | Version columns on mutable rows; versioning schedules instead of pipelines |
| Decision | **Version the pipeline definition, pin schedules to a version, and record changes in an append-only audit log** |
| Rationale | A column is overwritten and loses history. The database holds intent and history; AWS executes. |

Requirements for these stages:
- **Scheduled runs must be recorded.** EventBridge starts them without calling the API, so run records have to come from AWS state-change events.
- **Model lineage.** Training and inference report the model version they produced or used.

Deferred: authentication. Until then `created_by` stays empty and a caller's identity cannot be verified.

### 2.10 Stages and Accounts

**User story:** As the platform owner, I want dev and prod as separate copies of the platform, each in its own AWS account, so a change reaches prod only after it works in dev.

| | |
|---|---|
| Alternatives considered | A `STAGE` environment variable read by every construct; one stage selected per synth through CDK context |
| Decision | **A CDK `Stage` per environment, declared in `app.py` with its account. The stage name is passed down to every construct as a parameter** |
| Rationale | The pairing of stage and account is written in one place, and CDK refuses to deploy a stack to an account other than its own. With an environment variable, nothing stopped `STAGE=prod` from deploying into the dev account. A `Stage` is also the unit CDK Pipelines deploys, so CI/CD adds the same objects without restructuring. Account ids come from `DEV_ACCOUNT_ID` and `PROD_ACCOUNT_ID`, the developer's IP from `DEVELOPER_CIDR` and the alarm email from `ALARM_EMAIL`; none is ever committed. Every resource name includes the stage, so both stages can share one sandbox account until the real accounts exist. The schedules the API creates live in an EventBridge schedule group per stage (`ml-platform-<stage>`): names cannot collide across stages, IAM is scoped to the group, and destroying the stage deletes its schedules. |

Where a value lives:

| The value… | Is a… | Lives in |
|---|---|---|
| Is the same in every copy of the platform | Constant | `constants.py` of the narrowest package that reads it |
| Differs between copies (dev, prod) | Deploy parameter | `app.py`, passed down as construct props |
| Differs between where a container runs (laptop, AWS), or is only known once deployed | Environment variable | The `config.py` of that runtime, set by its construct (AWS) or `.env.local` (Compose) |
| Is needed only to synthesize | Environment variable | Root `config.py` |

### 2.11 API Layout and Versioning

**User story:** As an API developer, I want to add resources, tables and API versions without moving existing files.

| | |
|---|---|
| Alternatives considered | One folder per domain with its own tables and schemas; version folders for commands and queries too |
| Decision | **All tables in `models/tables.py`; request and response bodies in `schemas/`; routes in `routers/`, with one package per API version (`routers/v1/`) and `/health` outside the version. Commands, queries and repositories are not versioned** |
| Rationale | Tables reference each other, and SQLModel recommends one module for them to avoid circular imports; Alembic also needs every table imported. Schemas never reference each other, so they split per resource. A version is a contract with clients: a breaking change adds a router and schemas for the affected resource, which translate into the same commands. Versioning commands would copy business logic that then drifts. Schemas share fields with their table through a `*Base` class, following SQLModel's split model pattern. Schemas are named after the command or query they serve (`RenameMLModelCommand` takes `MLModelRenameInput` and returns `MLModelRenameOutput`): an operation with a body has an Input, and one with a response body has an Output, listed in that order. |

### 2.12 Model Identity, Rename and Soft Delete

**User story:** As an ML engineer, I want to address models by a readable name, and to rename them without losing their history.

| | |
|---|---|
| Alternatives considered | UUIDs in URLs; names as immutable identifiers |
| Decision | **A UUID primary key, a name unique among active models, `PATCH /v1/models/{name}` to rename, and `DELETE /v1/models/{name}` to soft delete** |
| Rationale | The name is already the identity across systems: the MLflow registered model and the schedule use it. Foreign keys point at the UUID, so a rename touches no other table. A rename moves the MLflow registered model (its versions, aliases and tags follow) and the schedule. The three share no transaction, so a failure puts MLflow and the schedule back and the database rolls back. The unique index covers active rows only, so a soft-deleted model frees its name. Delete renames the MLflow registered model to a tombstone (`<name>--deleted-<id>`): the history stays, and a new model with the same name starts without the old versions or `@champion`. |

Known limit: a run that started under the old name registers its model version under the old name. Refusing a rename during a run needs recorded runs (2.9).

### 2.13 Container Images and Unit Boundaries

**User story:** As the platform developer, I want a change to rebuild and redeploy only the images that run it, so a pipeline never updates a service, or the stateful stack, for code that service does not run.

| | |
|---|---|
| Alternatives considered | One `.dockerignore` for all images; a per-asset `exclude` list in each construct; BuildKit extra build contexts (`buildContexts`); a uv workspace with one package per service and per library |
| Decision | **Each image lists its files in a `Dockerfile.dockerignore` next to its Dockerfile: package metadata, the shared `runtime/` and its own unit's `runtime/`. Its `DockerImageAsset` passes the same file to CDK as `exclude`. The root `.dockerignore` is `*`. Units never import each other (import-linter in `make check`): code shared by containers lives in `runtime/`, and a value shared by CDK and a container reaches the container as an environment variable its construct sets** |
| Rationale | All images build from the repo root, and CDK hashes the whole context of each one, so any runtime change gave all four images new tags. That included MLflow in the stateful stack, and the job images that API-created schedules point at. Docker reads the per-Dockerfile file natively, but CDK reads only the root one, so the asset passes it explicitly. The same list then decides both the build and the hash. A root `*` makes a Dockerfile without its own list fail to build, instead of sending the whole repo (`.git`, `.env.local`) as its context. CDK hashes `buildContexts` by path, not content, so a changed shared folder would leave a stale image. A uv workspace declares dependencies precisely, but splits each CDK logical unit across two trees; it is in the backlog. The Feast definitions moved out of any image (`feature_store/feature_repo/`, read only by `feast apply`). The jobs build their Feast client from environment variables (`runtime/feature_store.py`), and a test keeps it in step with `feature_store.yaml`. |

Accepted cost: an edit to shared `runtime/` rebuilds the API and both jobs, even when only the jobs use the changed code (the Feast client). `pyproject.toml` and `uv.lock` are in every image, so a dependency or tool-setting change rebuilds all four.

---

## 3. Final project structure

```
ml-platform/
|-- app.py                       # CDK entry point, one stage per account
|-- config.py                    # Account per stage and region, read at synth
|-- cdk.json
|-- pyproject.toml               # uv-managed, single lockfile
|-- uv.lock
|-- src/ml_platform/
|   |-- api/                     # Model catalog API (FastAPI, Alembic, CQRS)
|   |   |-- infrastructure.py    # Fargate service, SG, IAM to run jobs and manage schedules
|   |   `-- runtime/
|   |       |-- Dockerfile
|   |       |-- alembic/         # DB migrations
|   |       |-- commands/        # CQRS commands
|   |       |-- dependencies.py  # Chooses service implementations
|   |       |-- models/          # tables.py (every table), domain.py (jobs, runs)
|   |       |-- queries/         # CQRS queries
|   |       |-- repositories/    # Data access layer
|   |       |-- routers/         # health.py, v1/ (models and runs routes)
|   |       |-- schemas/         # Request and response bodies
|   |       `-- services/        # Adapters: job runner, scheduler, model registry
|   |-- component.py             # Composes all logical units into a stage
|   |-- constants.py
|   |-- experiment_tracking/     # MLflow on Fargate
|   |   |-- infrastructure.py    # RDS Postgres, S3 artifacts, Fargate behind the ALB
|   |   `-- runtime/
|   |       `-- Dockerfile
|   |-- feature_store/           # Feast
|   |   |-- infrastructure.py    # S3 offline store, DynamoDB online store
|   |   `-- feature_repo/        # feature_store.yaml, entity/feature views (feast apply; in no image)
|   |-- inference/
|   |   |-- batch/
|   |   |   |-- infrastructure.py # Fargate task definition (the API creates schedules)
|   |   |   `-- runtime/
|   |   |       |-- Dockerfile
|   |   |       `-- predict.py
|   |   `-- online/              # v2b (BentoML)
|   |-- monitoring/
|   |   `-- infrastructure.py    # CloudWatch dashboard + alarms + SNS
|   |-- runtime/                 # Shared by the API and the jobs: config, exceptions, JSON logging, Feast client
|   |-- scheduling/
|   |   `-- infrastructure.py    # Schedule group per stage, scheduler role
|   `-- training/
|       |-- infrastructure.py    # Fargate task def, IAM role
|       `-- runtime/
|           |-- Dockerfile
|           `-- train.py
|-- docker-compose.yml           # The whole platform locally (make up)
|-- .env.local                   # Local settings for Compose
`-- tests/
    |-- api/                     # API routes, job runners and schedulers
    `-- unit/                    # CDK assertions tests, runtime schemas
```

---

## 4. Security concerns

This section documents known security exposure and the hardening required before any production or multi-user deployment. Cross-reference with `road-to-prod.md` Epic 4 for the full hardening roadmap.

### 4.1 ECS overly broad grants (Catalog API)

**Exposure:** The Catalog API Fargate task has IAM permissions to `ecs:RunTask` on `*` resources. This means a compromised API could run arbitrary tasks on arbitrary ECS clusters across the entire AWS account.

**Mitigation:** Schedule permissions are already scoped to the stage's schedule group (`schedule/ml-platform-<stage>/*`), so the API cannot touch other schedules in the account.

**Hardening:** Scope `ecs:RunTask` to the specific Training and Inference task definition ARNs and the specific ECS Cluster ARN.

### 4.2 RDS credentials — Secrets Manager (auto-generated)

**Exposure:** RDS password is generated by Secrets Manager and never touches version control. However, any IAM principal with `secretsmanager:GetSecretValue` on the RDS secret can retrieve the plaintext password.

**Mitigation in v2:** The secret's resource policy is not explicitly scoped; only the MLflow and API task roles and the CDK execution role can access it by default IAM policy attachment.

**Hardening:** Enable Secrets Manager rotation, add a resource-based policy on the secret scoping `GetSecretValue` to only the allowed Fargate task role ARNs.

### 4.3 IAM task roles — overly broad S3 grants (Training)

**Exposure:** CDK's `bucket.grant_read_write(role)` grants `s3:*` on `arn:aws:s3:::bucket` and `arn:aws:s3:::bucket/*`. This allows training tasks to list and delete all objects in the feature bucket and artifacts bucket, not just their designated prefixes. (Inference was partially hardened in v2 to only write to `predictions/*`).

**Hardening:** Replace broad `grant_*` calls for training with explicit `aws_iam.PolicyStatement` scoped to the exact required prefixes.

### 4.4 Container images — no CVE scanning

**Exposure:** While `uv.lock` now enforces deterministic dependency pinning, base images and system packages are still unscanned. A vulnerability could exist in the underlying Ubuntu/Debian layers.

**Hardening:** Add Trivy/Grype to CI (`cdk synth` gate) and enable ECR image scanning on push.

### 4.5 Removal Policies per Stage

**Exposure:** A `cdk destroy` or a stack replacement deletes the feature store and the experiment tracking data unless the resources are retained.

**Mitigation:** Retention is a deploy parameter, `retain_data`, set per stage in `app.py`. In `prod` it is on: buckets and the online table use `RemovalPolicy.RETAIN` without auto-delete, RDS uses `SNAPSHOT` with deletion protection and 7-day backups, and the stateful stack has termination protection. In `dev` it is off, so `make destroy-dev` leaves nothing behind. `tests/unit/test_app.py` checks both stages.

**Remaining:** Prod is synthesized and tested, not yet deployed. Restoring from a snapshot is untested.
