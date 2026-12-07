# ML Platform: Deployment Guide

**Scope:** Deploy the `dev` stage to AWS, seed the feature store, then register, train and score a model through the API. This is level 4 of the feedback ladder (PRD 2.5); try a change locally first with the [Local Guide](local-guide.md).

---

## Prerequisites

- `uv` and the AWS CLI, with credentials and a region for the dev account (pick a profile with `AWS_PROFILE`)
- The CDK CLI (`npm install -g aws-cdk`, needs Node.js); the `infra` group holds only the CDK libraries
- Docker, running, which CDK uses to build the images

The CDK app synthesizes both stages, so it needs both account ids. It also needs your public IP as `/32` (`curl https://checkip.amazonaws.com`), the only address the load balancer admits, and the email that receives alarms. Never commit any of them. When your IP changes, export the new one and redeploy. CDK, Feast and the scripts read the region from `AWS_REGION`:
```bash
export DEV_ACCOUNT_ID=<account-id>
export PROD_ACCOUNT_ID=<account-id>
export DEVELOPER_CIDR=<your-ip>/32
export ALARM_EMAIL=<email>
export AWS_REGION=$(aws configure get region)
```

## Phase 1: Deploy

### Step 1: Bootstrap the account (once)
```bash
uv run --group infra cdk bootstrap aws://${DEV_ACCOUNT_ID}/${AWS_REGION}
```

### Step 2: Deploy the `dev` stage
```bash
make deploy-dev
```
It deploys `ml-platform-dev-stateful` (data, the load balancer and MLflow), then `ml-platform-dev-stateless` (the API, the job task definitions and monitoring). Confirm the SNS subscription email so alarms reach you.

### Step 3: Export the stack outputs
```bash
stateful_output() {
  aws cloudformation describe-stacks --stack-name ml-platform-dev-stateful \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
export ALB_URL=$(stateful_output ApiEndpointUrl)
export FEATURE_BUCKET=$(stateful_output FeatureBucketName)
export ONLINE_TABLE=$(stateful_output OnlineTableName)
```
`${ALB_URL}` in a browser opens the MLflow UI. The API is under `${ALB_URL}/v1` and its OpenAPI docs under `${ALB_URL}/docs`.

## Phase 2: Seed the Feature Store

The same steps `make seed` runs locally, against S3 and DynamoDB.

### Step 4: Generate the synthetic data
```bash
uv run --group inference-training python scripts/04_generate_synthetic_data.py
```
It uploads features, labels and entity lists to `${FEATURE_BUCKET}` and logs `LEAKAGE CHECK PASSED` when every feature timestamp is older than its label.

### Step 5: Register the feature definitions
```bash
uv run --group inference-training feast -c src/ml_platform/feature_store/feature_repo apply
uv run --group inference-training python scripts/06_test_historical_features.py
```
The script runs a point-in-time join and prints `LEAKAGE & JOIN CHECK PASSED`. If `feast apply` fails with `LimitExceededException` (`Table tags are being updated`), wait a few seconds and run it again.

### Step 6: Load the online store
```bash
uv run --group inference-training feast -c src/ml_platform/feature_store/feature_repo materialize-incremental $(date -u +"%Y-%m-%dT%H:%M:%S")
```

## Phase 3: Run the Model Lifecycle

The same calls as in the Local Guide, against `${ALB_URL}`.

### Step 7: Register a model
```bash
curl -X POST "${ALB_URL}/v1/models" \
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

### Step 8: Train
```bash
curl -X POST "${ALB_URL}/v1/models/churn_model/train"
```
*Expected output: `{"run_id": "<ECS task ARN>"}` (202 Accepted).*

```bash
curl "${ALB_URL}/v1/runs/<run_id>"
uv run --group inference-training python scripts/08_fetch_logs.py training
```
The state moves through `PENDING`, `RUNNING` and `SUCCEEDED` or `FAILED`. Then open the MLflow UI to see the run, its metrics and `churn_model@champion`.

### Step 9: Score
```bash
curl -X POST "${ALB_URL}/v1/models/churn_model/predict"
```
When the run succeeds, list the predictions:
```bash
aws s3 ls "s3://${FEATURE_BUCKET}/predictions/"
```
Each run writes a new `churn_model_predictions_<timestamp>.jsonl`.

> **No schedules in `dev` yet.** Do not call `POST /v1/models/{name}/schedule` on AWS until schedule reliability lands (`road-to-prod.md` Epic 2). A schedule points at one task definition revision, so the next job deploy breaks it without any alarm.

## Phase 4: Tear Down

The stage bills by the hour while it exists (NAT gateway, load balancer, RDS, Fargate), so tear it down after a session.
```bash
make destroy-dev
```
In `dev`, every bucket, the DynamoDB table and the RDS database are deleted with the stage, objects included. `prod` keeps its data (PRD 4.5).
