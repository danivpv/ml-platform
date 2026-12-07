from ml_platform.runtime.config import JobConfig


class TrainingConfig(JobConfig):
    """
    Env var contract (set by TrainingConstruct): JobConfig and
    FeatureStoreConfig, nothing of its own yet.
    """
