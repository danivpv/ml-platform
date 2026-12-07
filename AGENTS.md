# AGENTS.md

Rules for anyone, human or agent, changing this repository. Each rule says what to do and why. Examples name a file and a symbol, not a line, so they survive edits.

The decision log is `docs/ml-platform-prd.md` (section 2). The roadmap is `docs/road-to-prod.md`. How to deploy is `docs/deployment-guide.md`. When a rule here and the PRD disagree, the PRD wins and this file gets fixed.

## Working agreements

- **Agree before logging.** Propose a design, discuss it, and write the PRD entry only after the owner agrees. Plain fixes (a stale reference, a typo) need no discussion.
- **Legibility over cleverness.** Prefer the smallest plain change. If a feature can only be built in a way that needs a comment to be understood, drop it or ask first.
- **Reuse before adding.** Read the whole file you are about to change and look for what already does the job (for example, local containers start through the same `entrypoint.sh` as on ECS).
- **Stay in scope.** New ideas go to the backlog in `docs/road-to-prod.md`, not into the current change.

## Commands

| Command | What it does |
|---|---|
| `make check` | Lint (check only), type-check and tests on the host. The gate CI will run; it never edits files |
| `make lint-fix` | Fixes lint and formatting in place. Day to day only, never in CI |
| `make hooks` | Once per clone: git runs Ruff and the import contracts on commit, and `make check` on push (`.pre-commit-config.yaml`). Hooks only check, and `--no-verify` skips them, so `make check` stays the gate |
| `make up` | The whole platform in Docker Compose, in the foreground, reloading API code on save |
| `make seed` | Synthetic data, `feast apply`, and the online store, locally |
| `make down` / `make reset` | Stop the platform; `reset` also deletes its data |
| `make docker-test` | Builds every image (or one: `make docker-test MODULE=api`); each build imports what its container runs |
| `make synth`, `make deploy-dev`, `make destroy-dev` | CDK. Needs `DEV_ACCOUNT_ID`, `PROD_ACCOUNT_ID`, `DEVELOPER_CIDR` and `ALARM_EMAIL` in the environment |

`docs/local-guide.md` walks through a local end-to-end run. Feedback comes in levels, fastest first (PRD 2.5): `make check`, then `make up`, then `make docker-test`, then local jobs on seeded data, then a cloud deploy. Catch a mistake at the lowest level that can see it.

The Makefile writes every command in full, with no variables defined in it. Its section comments stay: it is where a human starts reading the repo.

## Where things live

```
app.py, config.py                     CDK app: one Stage per account; account ids from the environment
src/ml_platform/component.py          Composes the stacks of one stage; cross-construct grants
src/ml_platform/<unit>/infrastructure.py   One CDK construct per logical unit
src/ml_platform/<unit>/constants.py   Values that are the same in every stage
src/ml_platform/<unit>/runtime/       What runs in that unit's container, with its Dockerfile and Dockerfile.dockerignore
src/ml_platform/runtime/              Shared by the API and the jobs: config bases, exceptions base, JSON logging, the Feast client
src/ml_platform/feature_store/feature_repo/   Feast definitions, read only by `feast apply` (make seed, the deployment guide)
src/ml_platform/api/runtime/          The catalog API (FastAPI, SQLModel, Alembic)
docker-compose.yml, .env.local        The platform on a laptop
tests/unit/                           CDK assertions and runtime schemas
tests/api/                            API routes, job runners and schedulers, without a database or AWS
docs/architecture-aws.drawio.svg      The one AWS architecture diagram, embedded in the README
```

The diagram's draw.io XML is embedded in the SVG's `content` attribute, HTML-escaped. That file is the only copy, so a separate `.drawio` file could drift from it. To change the diagram, open it in draw.io desktop and save, or edit the XML and re-export it with the draw.io CLI (`--export --format svg --embed-diagram`). A change to the architecture updates the diagram in the same change.

## Infrastructure (CDK)

- **One Stage per account.** `app.py` declares `dev` and `prod`, each with its account. Never select a stage with an environment variable: CDK then refuses to deploy a stack into the wrong account (PRD 2.10).
- **Per-stage values are deploy parameters.** They are set in `app.py` and passed down as keyword arguments, never read from the environment inside a construct. Examples: `stage`, `retain_data`.
- **Every AWS name is kebab-case: app, then stage, then thing**, as `{APP_NAME}-{stage}-...` or `/{APP_NAME}/{stage}/...`. Every AWS resource accepts lowercase, and two stages can share one account without collisions. Stacks set `stack_name` (`ml-platform-dev-stateful`) instead of CDK's default. Pascal case is for code: class names and construct ids.
- **Stateful and stateless stacks stay apart.** `MLPlatformStatefulStack` holds data (S3, DynamoDB, RDS, VPC, ALB) and exposes it as attributes. `MLPlatformStatelessStack` receives the stateful stack and holds compute. Iterating on compute then never touches data. Example: the API's target group and listener rule are created in `ApiConstruct`, in the stateless stack with the service; the listener stays stateful.
- **No cyclic cross-stack references.** A rule that opens a stateful security group to a stateless service is created in the stateless stack with `CfnSecurityGroupIngress`, not with `add_ingress_rule` on the stateful side. Example: the RDS ingress rules in `component.py`.
- **Grants between units live in `component.py`.** A construct creates its own resources; who may use them is wired in the stack, so the permission surface is in one place. Prefer a scoped `PolicyStatement` over a broad `grant_*` when a prefix or ARN is known (example: `InferencePredictionsWrite`).
- **Data retention is the `retain_data` deploy parameter** (PRD 4.5): prod keeps its data, dev is destroyed with the stage. `tests/unit/test_app.py` proves the wiring for both stages.
- **Services run in private subnets** with no public IP; ingress comes only through the ALB (PRD 2.1). Example: MLflow is the ALB's default target. Services reach each other by private DNS (Cloud Map), never through the ALB: the jobs and the API call `mlflow.<app>-<stage>.internal`. A new public endpoint gets a PRD 4 entry.
- **Values from Secrets Manager or SSM reach containers as `ecs.Secret`**, resolved at container start. A secret is never a plain environment value. Example: `MLFLOW_TRACKING_URI` from the SSM parameter, the `PG*` variables from the RDS secret.
- **Synth makes no lookups in an account**, so a pipeline can synth without credentials. The stateful stack names its availability zones (`MLPlatformStatefulStack.availability_zones`); `tests/unit/test_app.py` fails if a lookup appears.
- **Constructs take keyword-only arguments** and their docstring lists the parameters and exposed properties. Example: `SchedulingConstruct`.

### Where a value lives

A value is a constant, a deploy parameter or an environment variable, by the table in PRD 2.10.

- **Constants are for infrastructure; a container never imports them** (import-linter in `make check`). A value both sides need reaches the container as an environment variable its construct sets, so the two cannot drift. Example: `ApiConstruct` sets `TRAINING_CONTAINER` from `TrainingConstruct`'s container, whose name is `CONTAINER_NAME` in `training/constants.py`.
- **Use standard variable names** so libraries read them without glue: libpq `PG*` for Postgres, `AWS_ENDPOINT_URL_S3` and `AWS_ENDPOINT_URL_DYNAMODB` for local endpoints.
- **Label each environment variable group by where it comes from on AWS**: set by ECS itself, set by the CDK constructs at synth, generated by AWS at deploy, Secrets Manager, SSM parameter, or local only. The same groups are used in constructs, runtime configs and `.env.local`, so local and AWS can be compared at a glance.
- **Never commit account ids, IP addresses or email addresses; they come from the environment** (`DEV_ACCOUNT_ID`, `PROD_ACCOUNT_ID`, `DEVELOPER_CIDR`, `ALARM_EMAIL`, read by the root `config.py`).

## Containers

- **Multi-stage Dockerfiles.** Stage 1 installs third-party dependencies, then the project, with uv and the lockfile. Stage 2 copies only the virtual environment, plus files that must run from disk (Alembic, `entrypoint.sh`).
- **Every image proves its imports at build time** with a final `RUN python -c "import ..."` of what the container runs. Packaging errors then fail at level 2, not in the cloud.
- **Each image lists its own files** in the `Dockerfile.dockerignore` next to its Dockerfile: package metadata, the shared `runtime/` (not MLflow) and its own unit's `runtime/`. Its `DockerImageAsset` passes the same file to CDK as `exclude`, because CDK reads only the root `.dockerignore`. A change outside an image's list rebuilds no image and creates no task definition revision. The root `.dockerignore` is `*`, so a Dockerfile without its own list builds with nothing and fails.
- **Container code lives in `<unit>/runtime/`.** Everything else in a unit (`infrastructure.py`, `constants.py`, the Feast definitions) is infrastructure and reaches no image.
- **Units never import each other.** Code shared by containers goes in `runtime/`; values shared with infrastructure go through environment variables (above). import-linter enforces both in `make check` (contracts in `pyproject.toml`).
- **Imports go at the top of the module** (Ruff `PLC0415`), so the build's import check sees every one.
- **Every package folder has an empty `__init__.py`** (Ruff `INP001`). import-linter skips a folder without one, and every image includes all of them.
- **One lockfile.** Dependencies live in `pyproject.toml` groups (`api`, `inference-training`, `mlflow`, `infra`, `dev`); each image installs only its group.

## Local platform (Compose)

- **Compose mirrors AWS.** Services build from the same Dockerfiles and start through the same entrypoints. Each service gets the same variables its construct injects on AWS, plus local endpoints. Values come from `.env.local`; `docker-compose.yml` only wires them, and adds paths that mirror constants.
- **Jobs are template containers.** `make up` creates stopped `training` and `inference` containers (profile `jobs`). `LocalJobRunner` copies one per run (image, environment, network, mounts) and adds the run's parameters, as ECS runs a task definition with overrides.
- **Local code shadows the installed package.** The job templates and `seed` mount `src/ml_platform` at `/app/src/ml_platform`, read-only; the API gets it there through `watch` sync. `PYTHONPATH=/app/src` puts it before the installed copy, so job code needs no rebuild and the path does not depend on the Python version. A dependency change still needs a rebuild.
- **Each change reaches containers one way.** Code a long-running process imports: `watch` sync plus reload (the API). Code each run starts fresh with: a read-only bind mount (jobs, `seed`). Anything the build bakes in (dependencies, `entrypoint.sh`, Alembic): a `watch` rebuild. Environment: `.env.local`, then `make up` again. Local conveniences go in Compose, never in a Dockerfile, which stays what AWS runs.

## API runtime

- **CQRS.** Each write is a `*Command`, each read a `*Query`. A route builds one and calls `execute`; it holds no logic. Example: `RenameMLModelCommand`.
- **The command owns the transaction.** `BaseDBCommand.execute` commits at the end, rolls back on failure, and maps errors to domain exceptions. Repositories `flush`, never `commit`, so a command that writes twice stays atomic. A command that also writes outside the database commits early, inside its `try` (rule below), so a failed commit still undoes the external change. Examples: `RenameMLModelCommand`, `DeleteMLModelCommand`.
- **Repositories own the SQL** with `session.exec(select(...))`. Reads of models filter `is_active`, so soft-deleted rows never leak.
- **Services are interfaces chosen once at startup.** `create_services` picks the `JobRunner` and `Scheduler` implementations from `JOB_BACKEND` (`aws` or `local`). Routes receive them through the `Annotated` aliases in `dependencies.py` (`SessionDep`, `JobRunnerDep`, `SchedulerDep`, `ModelRegistryDep`).
- **Commands speak a neutral domain.** `Step`, `JobType`, `RunState` and `run_id` in `models/domain.py`; no AWS or Docker terms above `services/`.
- **The runner supplies the schedule target.** A `Scheduler` never builds what it triggers; `JobRunner.schedule_target` does, and `create_services` pairs the two. A target from one backend only works with that backend's scheduler.
- **One step per run until an orchestrator exists.** Runners reject longer sequences; a pipeline will be another `JobRunner`, not a new interface.
- **One schedule validator for both backends.** `parse_schedule` accepts only what both EventBridge and the local scheduler can run. Call it before any side effect.
- **Schedule names come from `schedule_name()`**, never from a format string.
- **Blocking SDKs run off the event loop** with `asyncio.to_thread` (Docker SDK, `MlflowClient`).
- **Writes across systems go: external first, then commit, then clean up the old state.** The database, MLflow and the scheduler share no transaction. On failure, undo the external change before re-raising. Example: `RenameMLModelCommand`.
- **Delete is soft.** `is_active = False`, and the MLflow registered model is renamed to `<name>--deleted-<id>`. The unique index on `model_name` covers active rows only, so the name is free again. (PRD 2.12)
- **All tables in `models/tables.py`**, schema `catalog`, each with a `*Base` of shared fields. Shared columns on `BaseMetadataModel` use `sa_type`, never `sa_column` (a `Column` object can belong to one table only).
- **Every schema change is an Alembic revision**, run by `entrypoint.sh` before the server starts. Never `create_all`. The version table is `api_alembic_version` because MLflow shares the database.
- **Schemas are named after the command or query they serve**: `<Entity><Operation>Input`, then `<Entity><Operation>Output`, grouped per operation in `schemas/<entity>.py`. Lists are plain aliases (`List[...]`), never `RootModel`. (PRD 2.11)
- **Routes are versioned** under `routers/v1/`; `/health` stays outside. Commands, queries and repositories are not versioned: a new API version translates into the same commands.
- **Errors are domain exceptions** with `status_code`, `error_id` and a message template, mapped to JSON (`error_code` is the `error_id`) by one handler in `app.py`. Each service has its own `error_id` range (catalog `1xxx`, training `2xxx`), and a new service takes the next free one.
- **Logs are JSON on stdout.** The API and the jobs call `configure_logging()` once at startup; context goes in `extra={...}` and becomes top-level fields.

## Tests

- **Infrastructure:** CDK assertions on synthesized templates (`Template.from_stack`), no AWS access. Wiring that depends on `app.py` is tested by running `app.py` with fake account ids (`tests/unit/test_app.py`).
- **AWS calls:** `AioStubber` against the real service model (`call_aws` in `tests/api/conftest.py`), so request shapes are checked without AWS.
- **Routes:** in-memory fakes of the interfaces (`tests/api/fakes.py`) and repository methods replaced with `monkeypatch`. Override dependencies with a function that returns an instance (`lambda: fake`), never with a class: FastAPI would turn the constructor's parameters into query parameters.

## Comments

A comment stays only if it does one of two things:

- **Points to a dependency the code does not enforce.** Example: "The path must match the watch target below".
- **Explains a non-obvious decision on that line.** Example: why the DynamoDB Local container runs as root.

Everything else goes: comments that restate the code, file-name banners and section dividers (except in the Makefile and the Dockerfiles, which keep theirs as a guide for readers), history ("replaced X", "was Y"), and explanations of a pattern used across the codebase, which belong in this file. Route docstrings are kept: they are the OpenAPI descriptions.

## Guardrails

- **No schedules in dev** until Schedule Reliability lands (road-to-prod Epic 2; `docs/deployment-guide.md`). API-created schedules point at a task definition revision, so a job image deploy breaks them silently.
- **`make check` must be able to fail.** Never add a fixing or formatting step to it.
- **Prod is synthesized and tested, not deployed**, until the CI/CD pipeline promotes it.

## Known gaps

Listed so nobody builds on them or fixes them outside their scope.

| Gap | Planned in (`docs/road-to-prod.md`) |
|---|---|
| Schedules target a task definition revision, with no DLQ, retry policy or failure alarm | Epic 2, Online Serving (Schedule Reliability) |
| The API task role may `ecs:RunTask` on `*` (PRD 4.1) | Epic 3, Training (IAM Boundaries) |
| Run status comes from ECS, which forgets stopped tasks after about an hour; no run records | Epic 3, Training (Run History, PRD 2.9) |
| Security linting, typing as a blocking gate, dependency and image scanning, budgets | Epic 4 |
| Errors and logs name no service; the error id range is the only hint | Later, Observability |
