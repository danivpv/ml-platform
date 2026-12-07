# ML Platform: Local Guide

**Scope:** Run the whole platform on a laptop, without AWS: start it, seed the feature store, then register, train, score and schedule a model through the API. This covers levels 0 to 3 of the feedback ladder (PRD 2.5). Level 4, a deploy to AWS, is in the [Deployment Guide](deployment-guide.md).

---

## What runs where

| On AWS | Locally (Docker Compose) |
|---|---|
| ECS Fargate services: API, MLflow | Containers built from the same Dockerfiles, started through the same entrypoints |
| RDS Postgres | `db` (Postgres) |
| S3 (feature store, MLflow artifacts) | `seaweedfs` (S3-compatible) |
| DynamoDB (Feast online store) | `dynamodb` (DynamoDB Local) |
| ECS tasks for training and inference | Copies of the stopped `training` and `inference` containers, started by the API (`JOB_BACKEND=local`) |
| EventBridge Scheduler | Background tasks inside the API process |
| Secrets Manager, SSM, the task role | Plain values in `.env.local` |

Every service gets the same environment variables its CDK construct injects on AWS, plus the local endpoints. All values are in `.env.local`.

Not covered locally: IAM, networking, the load balancer, and the real ECS and EventBridge APIs. Those need level 4.

## Prerequisites

- Docker with Compose v2.22 or later (for `watch`)
- `make` and `uv`
- The AWS CLI (Step 6 only)

## Phase 1: Start the Platform

### Step 1: Check the code (level 0)
```bash
make check
```
Lint (check only), type-check and tests, on the host. It never edits files; `make lint-fix` does.

Run `make hooks` once per clone: git then checks lint and the import contracts on every commit (a few seconds) and runs `make check` before every push.

### Step 2: Start everything (level 1)
```bash
make up
```
It builds the images, creates the stopped `training` and `inference` containers that runs are copied from, and starts the services in the foreground with their logs. The API runs its Alembic migrations before it serves.

| Service | URL |
|---|---|
| API (OpenAPI docs at `/docs`) | http://localhost:8000 |
| MLflow UI | http://localhost:5000 |
| SeaweedFS admin UI (browse buckets) | http://localhost:12535 |
| SeaweedFS (S3 API, signed requests only) | http://localhost:8333 |
| Postgres | `localhost:5432` |

```bash
curl http://localhost:8000/health
```

### Step 3: Seed the feature store
In a second terminal:
```bash
make seed
```
It runs, in one container with the jobs' environment:
1. `scripts/04_generate_synthetic_data.py`, which writes the synthetic features, labels and entity lists to SeaweedFS and checks that every feature timestamp is older than its label.
2. `feast teardown` and `feast apply`, which write a fresh Feast registry.
3. `feast materialize-incremental`, which loads the latest features into DynamoDB Local.

Run it again at any time to start from fresh data.

## Phase 2: Run the Model Lifecycle (level 3)

These are the same calls as on AWS, against `localhost:8000`.

### Step 4: Register a model
```bash
curl -X POST http://localhost:8000/v1/models \
  -H "Content-Type: application/json" \
  -d '{
    "model_name": "churn_model",
    "feature_view": "customer_features",
    "feature_refs": "customer_features:age,customer_features:account_balance,customer_features:num_transactions,customer_features:days_since_last_txn",
    "label_column": "churned",
    "mlflow_experiment": "churn_prediction",
    "owner": "data_science_team"
  }'
```
A 409 means the model is still there from an earlier run (`make down` keeps data). Continue with it, or run `make reset` to start empty.

### Step 5: Train
```bash
curl -X POST http://localhost:8000/v1/models/churn_model/train
```
*Expected output: `{"run_id": "<container id>"}` (202 Accepted). Locally the run id is a Docker container id; on AWS it is an ECS task ARN.*

```bash
curl http://localhost:8000/v1/runs/<run_id>
docker logs -f <run_id>
```
The state moves through `PENDING`, `RUNNING` and `SUCCEEDED` or `FAILED`. Then open the MLflow UI to see the run, its metrics and `churn_model@champion`.

### Step 6: Score
```bash
curl -X POST http://localhost:8000/v1/models/churn_model/predict
```
When the run succeeds, list the predictions in SeaweedFS with the local keys from `.env.local`:
```bash
AWS_ACCESS_KEY_ID=admin AWS_SECRET_ACCESS_KEY=password \
  aws --endpoint-url http://localhost:8333 s3 ls s3://ml-platform-features/predictions/
```
Each run writes a new `churn_model_predictions_<timestamp>.jsonl`.

### Step 7: Schedule
```bash
curl -X POST http://localhost:8000/v1/models/churn_model/schedule \
  -H "Content-Type: application/json" \
  -d '{"cron_schedule": "rate(1 minute)"}'
```
The API accepts only expressions that EventBridge also accepts, `rate(...)` and six-field `cron(...)`, in UTC. Each firing starts an inference run like Step 6. Schedules survive an API restart: the API reloads them from the catalog at startup. Remove it with `{"cron_schedule": null}`.

### Step 8: Rename and delete
```bash
curl -X PATCH http://localhost:8000/v1/models/churn_model \
  -H "Content-Type: application/json" -d '{"model_name": "churn_v2"}'
curl -X DELETE http://localhost:8000/v1/models/churn_v2
```
A rename moves the MLflow registered model and the schedule with it. Delete is soft: the catalog row is deactivated and the MLflow model is renamed to `<name>--deleted-<id>`, which frees the name.

## Phase 3: Change Code

| You change | What happens |
|---|---|
| API code | Compose syncs it into the container and the API reloads |
| Training or inference code | Nothing to do: the job containers mount `src/ml_platform`, so the next run uses it |
| `pyproject.toml` or `uv.lock` | The API rebuilds by itself. Stop `make up` and start it again to rebuild the job images |
| A Dockerfile or `entrypoint.sh` | Run `make docker-test` (level 2): every image builds and imports what it runs. One image: `make docker-test MODULE=api` |
| An Alembic migration | The API rebuilds and migrates at startup |
| Feast definitions (`feature_store/feature_repo/`) | Run `make seed`. They are in no image; `seed` regenerates the data and applies them again |

## Phase 4: Inspect and Stop

```bash
# Logs of one service
docker compose --env-file .env.local logs -f api

# The catalog
docker compose --env-file .env.local exec db \
  psql -U postgres -d mlplatform -c "select model_name, cron_schedule, is_active from catalog.ml_models"
```

| Command | Effect |
|---|---|
| `make down` | Stops and removes the platform's containers; data stays in volumes |
| `make reset` | Same, and deletes the volumes: the catalog, MLflow, SeaweedFS and DynamoDB Local start empty |
