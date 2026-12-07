#!/usr/bin/env python3
"""
app.py — CDK app entry point.

One stage per AWS account, each with two stacks, deployed as:
  ml-platform-<stage>-stateful   data (S3, DynamoDB, RDS, VPC, ALB) and MLflow
  ml-platform-<stage>-stateless  compute and observability (Fargate tasks,
                                 EventBridge Scheduler, CloudWatch)

Deploy dev with `make deploy-dev`. retain_data is a deploy parameter: prod
keeps its data on destroy, dev does not. The developer's IP and the alarm
email come from the environment (config.py), like the account ids.
"""

import aws_cdk as cdk

from config import config
from ml_platform.component import MLPlatformStage

app = cdk.App()

MLPlatformStage(
    app,
    "dev",
    retain_data=False,
    developer_cidr=config.developer_cidr,
    alarm_email=config.alarm_email,
    env=cdk.Environment(account=config.dev_account_id, region=config.region),
)
MLPlatformStage(
    app,
    "prod",
    retain_data=True,
    developer_cidr=config.developer_cidr,
    alarm_email=config.alarm_email,
    env=cdk.Environment(account=config.prod_account_id, region=config.region),
)

app.synth()
