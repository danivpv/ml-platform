"""
Feast client for the jobs. It is configured from the environment, so no
container needs the feature definitions (feature_store/feature_repo/), which
only `feast apply` reads.
"""

from feast import FeatureStore
from feast.repo_config import RepoConfig

from ml_platform.runtime.config import BaseConfig


class FeatureStoreConfig(BaseConfig):
    """
    Env var contract (set by the job constructs):
      FEATURE_BUCKET: S3 bucket for offline data, entity lists, labels and the registry
      ONLINE_TABLE:   DynamoDB table, the online store
      AWS_REGION:     set by ECS itself
    """

    feature_bucket: str
    online_table: str
    aws_region: str


def repo_config(config: FeatureStoreConfig) -> RepoConfig:
    # Must match feature_store/feature_repo/feature_store.yaml (test_schemas.py)
    return RepoConfig(
        project="ml_platform",
        provider="aws",
        registry={
            "path": f"s3://{config.feature_bucket}/registry/registry.db",
            "cache_ttl_seconds": 60,
        },
        online_store={
            "type": "dynamodb",
            "region": config.aws_region,
            "table_name_template": config.online_table,
        },
        offline_store={"type": "file"},
        entity_key_serialization_version=3,
    )


def open_feature_store(config: FeatureStoreConfig) -> FeatureStore:
    return FeatureStore(config=repo_config(config))
