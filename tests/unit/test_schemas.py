from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from feast.repo_config import load_repo_config
from pydantic import ValidationError

import ml_platform.feature_store.feature_repo as feature_repo_pkg
from ml_platform.feature_store.feature_repo.config import FeastRepoConfig
from ml_platform.inference.batch.runtime.config import InferenceConfig
from ml_platform.inference.batch.runtime.models import PredictionRecord
from ml_platform.runtime.feature_store import FeatureStoreConfig, repo_config
from ml_platform.training.runtime.config import TrainingConfig
from ml_platform.training.runtime.models import EntityRow


@pytest.fixture()
def now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


@pytest.fixture()
def synthetic_X() -> pd.DataFrame:
    """Tiny DataFrame matching the customer_features schema."""
    return pd.DataFrame(
        {
            "age": [25, 40, 55, 30, 65],
            "account_balance": [1000.0, 5000.0, 250.0, 15000.0, 500.0],
            "num_transactions": [10, 50, 2, 100, 5],
            "days_since_last_txn": [1, 30, 365, 7, 180],
        }
    )


@pytest.fixture()
def synthetic_y() -> pd.Series:
    """Binary churn labels matching synthetic_X."""
    return pd.Series([0, 0, 1, 0, 1], name="churned")


class TestEntityRow:
    def test_valid_construction(self, now_utc: datetime) -> None:
        row = EntityRow(entity_id="cust-001", event_timestamp=now_utc)
        assert row.entity_id == "cust-001"
        assert row.event_timestamp == now_utc

    def test_valid_from_dict(self, now_utc: datetime) -> None:
        row = EntityRow.model_validate(
            {"entity_id": "cust-002", "event_timestamp": now_utc}
        )
        assert row.entity_id == "cust-002"

    def test_valid_iso_string_timestamp(self) -> None:
        """pydantic v2 coerces ISO-8601 strings to datetime."""
        row = EntityRow(
            entity_id="cust-003",
            event_timestamp="2026-01-15T12:00:00Z",  # type: ignore  # testing pydantic coercion
        )
        assert isinstance(row.event_timestamp, datetime)

    def test_missing_entity_id_raises(self, now_utc: datetime) -> None:
        with pytest.raises(ValidationError):
            EntityRow.model_validate({"event_timestamp": now_utc})

    def test_missing_timestamp_raises(self) -> None:
        with pytest.raises(ValidationError):
            EntityRow.model_validate({"entity_id": "cust-004"})

    def test_invalid_timestamp_raises(self) -> None:
        with pytest.raises(ValidationError):
            EntityRow(entity_id="cust-005", event_timestamp="not-a-date")  # type: ignore  # testing pydantic rejection


class TestPredictionRecord:
    def test_valid_construction(self, now_utc: datetime) -> None:
        rec = PredictionRecord(
            entity_id="cust-001",
            score=0.87,
            model_uri="models:/ml-platform-churn@champion",
            predicted_at=now_utc,
        )
        assert rec.entity_id == "cust-001"
        assert rec.score == pytest.approx(0.87)
        assert rec.model_uri == "models:/ml-platform-churn@champion"

    def test_score_coerced_from_int(self, now_utc: datetime) -> None:
        """pydantic coerces int score to float."""
        rec = PredictionRecord(
            entity_id="cust-002",
            score=1,  # type: ignore[arg-type]
            model_uri="models:/ml-platform-churn@champion",
            predicted_at=now_utc,
        )
        assert isinstance(rec.score, float)
        assert rec.score == 1.0

    def test_missing_score_raises(self, now_utc: datetime) -> None:
        with pytest.raises(ValidationError):
            PredictionRecord.model_validate(
                {
                    "entity_id": "cust-003",
                    "model_uri": "models:/ml-platform-churn@champion",
                    "predicted_at": now_utc,
                }
            )

    def test_json_roundtrip(self, now_utc: datetime) -> None:
        """PredictionRecord.model_dump_json() → model_validate_json() roundtrip."""
        rec = PredictionRecord(
            entity_id="cust-004",
            score=0.42,
            model_uri="models:/ml-platform-churn@champion",
            predicted_at=now_utc,
        )
        json_str = rec.model_dump_json()
        restored = PredictionRecord.model_validate_json(json_str)
        assert restored.entity_id == rec.entity_id
        assert restored.score == pytest.approx(rec.score)


class TestTrainingConfig:
    def test_loads_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MLFLOW_TRACKING_URI", "file:///tmp/mlruns")
        monkeypatch.setenv("MODEL_NAME", "churn_model")

        config = TrainingConfig()  # type: ignore
        assert config.model_name == "churn_model"
        assert config.mlflow_tracking_uri == "file:///tmp/mlruns"

    def test_missing_env_var_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing required env var raises a pydantic ValidationError at startup."""
        for var in ("MLFLOW_TRACKING_URI", "MODEL_NAME"):
            monkeypatch.delenv(var, raising=False)

        with pytest.raises(ValidationError):
            TrainingConfig()  # type: ignore


class TestInferenceConfig:
    def test_loads_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MLFLOW_TRACKING_URI", "file:///tmp/mlruns")
        monkeypatch.setenv("PREDICTIONS_PREFIX", "s3://test-bucket/predictions/")
        monkeypatch.setenv("FEATURE_REFS", "customer_features:age")
        monkeypatch.setenv("MODEL_NAME", "churn_model")

        config = InferenceConfig()  # type: ignore
        assert config.model_name == "churn_model"
        assert config.predictions_prefix == "s3://test-bucket/predictions/"

    def test_missing_predictions_prefix_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MLFLOW_TRACKING_URI", "file:///tmp/mlruns")
        monkeypatch.setenv("FEATURE_REFS", "customer_features:age")
        monkeypatch.setenv("MODEL_NAME", "churn_model")
        monkeypatch.delenv("PREDICTIONS_PREFIX", raising=False)

        with pytest.raises(ValidationError):
            InferenceConfig()  # type: ignore


class TestFeatureStoreConfig:
    @pytest.fixture()
    def env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("FEATURE_BUCKET", "test-feature-bucket")
        monkeypatch.setenv("ONLINE_TABLE", "test-online-table")
        monkeypatch.setenv("AWS_REGION", "us-east-1")

    def test_loads_from_env(self, env: None) -> None:
        config = FeatureStoreConfig()  # type: ignore
        assert config.feature_bucket == "test-feature-bucket"
        assert config.online_table == "test-online-table"

    def test_matches_the_feature_repo_yaml(self, env: None) -> None:
        """The jobs' client and `feast apply` must address the same store."""
        repo_path = Path(feature_repo_pkg.__file__).parent
        applied = load_repo_config(repo_path, repo_path / "feature_store.yaml")
        client = repo_config(FeatureStoreConfig())  # type: ignore

        assert client.project == applied.project
        assert client.provider == applied.provider
        assert client.registry == applied.registry
        assert client.online_store == applied.online_store
        assert type(client.offline_store) is type(applied.offline_store)
        assert (
            client.entity_key_serialization_version
            == applied.entity_key_serialization_version
        )


class TestFeastRepoConfig:
    def test_default_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When FEATURE_BUCKET is absent, falls back to placeholder without raising."""
        monkeypatch.delenv("FEATURE_BUCKET", raising=False)
        config = FeastRepoConfig()
        assert config.feature_bucket == "FEATURE_BUCKET_NOT_SET"

    def test_loads_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When FEATURE_BUCKET is present, reads it from environment."""
        monkeypatch.setenv("FEATURE_BUCKET", "my-custom-feature-bucket")
        config = FeastRepoConfig()
        assert config.feature_bucket == "my-custom-feature-bucket"
