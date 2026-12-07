from ml_platform.runtime.config import BaseConfig


class FeastRepoConfig(BaseConfig):
    """
    Values the feature definitions resolve when `feast apply` imports them.
    Defaults let the definitions be imported without the environment (tests,
    type-check).
    """

    feature_bucket: str = "FEATURE_BUCKET_NOT_SET"

    # Unset on AWS. Locally it points at SeaweedFS; pyarrow, which reads the
    # offline files, ignores the AWS SDK variable.
    aws_endpoint_url_s3: str | None = None
