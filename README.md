# Enterprise ML Platform

A production-grade Machine Learning platform built from scratch to manage the operational lifecycle of ML models. It bridges the gap between notebook models and reliable cloud services by providing reproducible, auditable, and safely iterable infrastructure — engineered independently, not a wrapper around SageMaker.

Total AWS spend to build and validate v1–v2: **~$2**.

## System Architecture

The platform is entirely codified in AWS CDK (Python). Each stage (`dev`, `prod`) is one copy of it in its own AWS account, split into a stateful data plane and a stateless compute plane. Services run in private subnets, behind an Application Load Balancer, with a NAT Gateway for outbound traffic.

![One stage of the ML platform on AWS: a public ALB, private Fargate services and jobs, and the regional services they use](docs/architecture-aws.drawio.svg)

* **Model Catalog API (FastAPI):** A CQRS REST API and the boundary between data scientists and the infrastructure. It registers models and starts their training and inference runs, now or on a schedule. State lives in Postgres (SQLModel, Alembic migrations).
* **Feature Store (Feast):** S3 for offline point-in-time joins and DynamoDB for low-latency online lookups. This dual-store pattern structurally eliminates training-serving skew and label leakage.
* **Experiment Tracking (MLflow):** On ECS Fargate with an RDS Postgres backend. Tracks lineage and promotes models through aliases (`@champion`), without container redeploys. People reach it through the load balancer; the jobs and the API through a private DNS name (Cloud Map).
* **Decoupled Compute (ECS Fargate):** Separate task definitions for training and batch inference. The API runs them through a `JobRunner` and schedules them through a `Scheduler`: ECS and EventBridge on AWS, Docker and asyncio on a laptop.

## Roadmap

* **v1, shipped:** Single-model infrastructure: Feast, MLflow, and Fargate training and inference.
* **v2, shipped:** Multi-model catalog: FastAPI CQRS API, SQLModel and Alembic on RDS, network hardening (ALB, NAT Gateway).
* **Now, Developer Experience & Delivery:** The whole platform locally in Docker Compose and conventions for coding agents (done); one CDK stage per AWS account (in progress).
* **Next:** Online serving (scheduled feature materialization, reliable schedules, BentoML), then training pipelines and a second use case, then DevSecOps and FinOps guardrails, with the CI/CD pipeline that promotes `dev` to `prod`.
* **Later:** Observability, model lifecycle and a web UI, model monitoring.

The epics and their order are in [Road to Prod](docs/road-to-prod.md).

## Quickstart

### Locally, without AWS

The whole platform runs in Docker Compose: the API, Postgres, MLflow, SeaweedFS in place of S3, and DynamoDB Local. Training and inference run as local containers, and schedules fire inside the API.

```bash
# Once per clone: git checks lint on commit and runs make check on push
make hooks

# Lint, type-check and test
make check

# Start the platform; it stays in the foreground and reloads on code changes
make up

# In another terminal, fill the feature store with synthetic data
make seed

# Stop it (make reset also deletes the data)
make down
```

To register, train, score and schedule a model locally, follow the [Local Guide](docs/local-guide.md).

### On AWS

Each stage (`dev`, `prod`) is one copy of the platform in its own AWS account. Both stages can also share one sandbox account. First set up the [Deployment Guide](docs/deployment-guide.md) prerequisites: the CDK CLI, a running Docker daemon, and an authenticated AWS CLI with a region.

```bash
# The account of each stage, your IP and the alarm email. Never commit them.
export DEV_ACCOUNT_ID=<account-id>
export PROD_ACCOUNT_ID=<account-id>
export DEVELOPER_CIDR=<your-ip>/32
export ALARM_EMAIL=<email>

# Deploy the stateful data plane and stateless compute plane of dev
make deploy-dev

# Tear down dev cleanly when finished
make destroy-dev
```

For full end-to-end execution, synthetic data generation, and API validation, follow the [Deployment Guide](docs/deployment-guide.md).

## Engineering Documentation

This repository is documented for technical leaders and platform engineers. The engineering logs detail the rationale, alternatives considered, and cost tradeoffs for every architectural component.

* **[Architectural Decision Log](docs/ml-platform-prd.md)**: The engineering decisions, with alternatives and rationale: network hardening, the local feedback ladder, job and schedule interfaces, stages and accounts, the API layout, and container images with enforced unit boundaries.
* **[Dependency Architecture](docs/dependency-architecture.md)**: The multi-stage Docker build pattern, each image's own file list, and the `uv` dependency groups that keep CDK libraries out of the runtime containers.
* **[Local Guide](docs/local-guide.md)**: The whole platform in Docker Compose, and the model lifecycle through the API without AWS.
* **[Deployment Guide](docs/deployment-guide.md)**: Step-by-step instructions for live AWS deployment, synthetic data generation, and end-to-end ML execution.
* **[Road to Prod](docs/road-to-prod.md)**: The epics after v2, in the order they are built.

## Technical Blog Series

The design philosophy and development of this platform are documented in a series of deep dives focused on systems engineering for ML.

* **Part 1:** [Beyond the Notebook: The Operational Reality of an Enterprise ML Platform](https://danivpv.com/blog/beyond-the-notebook)
* **Part 2:** [The API Boundary: Enterprise Networking and Stateful ML Orchestration](https://danivpv.com/blog/the-api-boundary-and-stateful-orchestration)

## Tech Stack

* **Cloud & Infrastructure:** AWS CDK, ECS Fargate, S3, DynamoDB, RDS Postgres, Application Load Balancer, NAT Gateway, Cloud Map, EventBridge Scheduler, CloudWatch.
* **Runtime & APIs:** Python 3.12, FastAPI, SQLModel, Alembic, Docker, Docker Compose.
* **ML Operations:** Feast, MLflow, Scikit-Learn.
* **Tooling:** `uv` for deterministic dependency resolution and multi-stage container builds; Ruff, ty and import-linter in `make check`; pre-commit hooks.

---

**Daniel Iván Parra Verde** — ML Engineer specializing in production AI systems and ML platforms. [Portfolio](https://danivpv.com) · [Blog](https://danivpv.com/blog) · [LinkedIn](https://linkedin.com/in/danivpv)
