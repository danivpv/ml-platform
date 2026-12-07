"""
CDK construct for the Feast feature store.

Resources provisioned:
  - S3 bucket  (single bucket, two prefixes)
      offline/   → Parquet feature data (offline store)
      registry/  → Feast registry.db file
  - DynamoDB table (on-demand billing, PAY_PER_REQUEST)
      → Feast online store
      Hash key: entity_id (String) — Feast manages its own key serialisation;
      no sort key is added.

Design notes:
  - With retain_data, the bucket and table survive a `cdk destroy`;
    without it, destroy deletes them and their data.
  - Encryption uses AWS managed keys (SSE-S3 / AWS_MANAGED) to avoid the
    extra cost of a customer-managed KMS key (Epic 6 in road-to-prod.md).
"""

from typing import Any

from aws_cdk import (
    RemovalPolicy,
    aws_dynamodb as dynamodb,
    aws_s3 as s3,
)
from constructs import Construct


class FeatureStoreConstruct(Construct):
    """
    Provisions the Feast feature store backing infrastructure.

    Exposed properties (consumed by component.py for cross-construct grants):
      bucket      — S3 bucket (offline + registry prefixes)
      online_table — DynamoDB table (Feast online store)
    """

    def __init__(
        self, scope: Construct, construct_id: str, *, retain_data: bool, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        removal_policy = RemovalPolicy.RETAIN if retain_data else RemovalPolicy.DESTROY

        # Single bucket, two prefixes:
        #   offline/  — parquet feature data read by training/inference
        #   registry/ — registry.db written by `feast apply`
        #
        # CDK generates the bucket name; it is exported via CfnOutput and
        # passed to runtimes via environment variables (never hardcoded).
        self.bucket = s3.Bucket(
            self,
            "FeatureBucket",
            versioned=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=removal_policy,
            auto_delete_objects=not retain_data,
        )

        # Feast serialises its own composite entity key into entity_id.
        self.online_table = dynamodb.Table(
            self,
            "OnlineStore",
            partition_key=dynamodb.Attribute(
                name="entity_id",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.AWS_MANAGED,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True,
            ),
            removal_policy=removal_policy,
        )
