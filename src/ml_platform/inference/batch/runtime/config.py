from ml_platform.runtime.config import JobConfig


class InferenceConfig(JobConfig):
    """
    Env var contract, beyond JobConfig and FeatureStoreConfig:
      PREDICTIONS_PREFIX: S3 URI prefix for batch prediction output (set by
                          InferenceConstruct)
      FEATURE_REFS:       the model's Feast feature references (set by the API)
    """

    predictions_prefix: str
    feature_refs: str
