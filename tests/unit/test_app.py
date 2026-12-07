import json
import runpy
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def cdk_environment(monkeypatch):
    """What `make synth` needs exported, with documentation values."""
    monkeypatch.setenv("DEV_ACCOUNT_ID", "111111111111")
    monkeypatch.setenv("PROD_ACCOUNT_ID", "222222222222")
    monkeypatch.setenv("DEVELOPER_CIDR", "192.0.2.1/32")
    monkeypatch.setenv("ALARM_EMAIL", "test@example.com")
    monkeypatch.syspath_prepend(str(ROOT))


@pytest.mark.parametrize("variable", ["DEVELOPER_CIDR", "ALARM_EMAIL"])
def test_synth_needs_the_personal_values(monkeypatch, variable):
    monkeypatch.delenv(variable)
    with pytest.raises(ValidationError, match=variable.lower()):
        runpy.run_path(str(ROOT / "config.py"))


def test_the_load_balancer_never_admits_the_whole_internet(monkeypatch):
    monkeypatch.setenv("DEVELOPER_CIDR", "0.0.0.0/0")
    with pytest.raises(ValidationError, match="whole internet"):
        runpy.run_path(str(ROOT / "config.py"))


def stateful_stack(app: cdk.App, stage: str):
    return app.node.find_child(stage).node.find_child("MLPlatformStateful")


def stateless_stack(app: cdk.App, stage: str):
    return app.node.find_child(stage).node.find_child("MLPlatformStateless")


def test_only_prod_keeps_its_data():

    app = runpy.run_path(str(ROOT / "app.py"))["app"]

    prod = Template.from_stack(stateful_stack(app, "prod"))
    prod.has_resource(
        "AWS::RDS::DBInstance",
        {"DeletionPolicy": "Snapshot", "Properties": {"DeletionProtection": True}},
    )
    prod.has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Retain"})
    assert stateful_stack(app, "prod").termination_protection

    dev = Template.from_stack(stateful_stack(app, "dev"))
    dev.has_resource("AWS::RDS::DBInstance", {"DeletionPolicy": "Delete"})
    dev.has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Delete"})
    assert not stateful_stack(app, "dev").termination_protection


def test_synth_needs_no_account_lookups():
    """A pipeline's synth step has no credentials for lookups."""

    app = runpy.run_path(str(ROOT / "app.py"))["app"]

    assembly = Path(app.synth().directory)
    manifests = [json.loads(m.read_text()) for m in assembly.rglob("manifest.json")]
    assert manifests
    assert not [m["missing"] for m in manifests if m.get("missing")]


def test_api_routing_deploys_with_the_api():
    """A change to the API's target group or rule never touches the stateful stack."""

    app = runpy.run_path(str(ROOT / "app.py"))["app"]

    stateful = Template.from_stack(stateful_stack(app, "dev"))
    stateful.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 1)
    stateful.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup", {"Port": 5000}
    )
    stateful.resource_count_is("AWS::ElasticLoadBalancingV2::ListenerRule", 0)

    stateless = Template.from_stack(stateless_stack(app, "dev"))
    stateless.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup",
        {"Port": 8000, "HealthCheckPath": "/health"},
    )
    stateless.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::ListenerRule", {"Priority": 10}
    )


def _actions_by_role(template: Template) -> dict[str, set[str]]:
    actions: dict[str, set[str]] = {}
    for policy in template.find_resources("AWS::IAM::Policy").values():
        props = policy["Properties"]
        for statement in props["PolicyDocument"]["Statement"]:
            granted = statement["Action"]
            for role in props["Roles"]:
                actions.setdefault(role["Ref"], set()).update(
                    granted if isinstance(granted, list) else [granted]
                )
    return actions


def test_only_execution_roles_read_secrets_and_parameters():
    """ecs.Secret grants the execution role, which resolves them at task start."""

    app = runpy.run_path(str(ROOT / "app.py"))["app"]

    actions = _actions_by_role(Template.from_stack(stateful_stack(app, "dev")))
    actions |= _actions_by_role(Template.from_stack(stateless_stack(app, "dev")))

    def role(prefix: str) -> set[str]:
        (name,) = [r for r in actions if r.startswith(prefix)]
        return actions[name]

    assert "secretsmanager:GetSecretValue" in role(
        "ExperimentTrackingMlflowTaskDefExecutionRole"
    )
    assert "secretsmanager:GetSecretValue" in role("ApiApiTaskDefExecutionRole")
    for job in ["ApiApi", "TrainingTraining", "InferenceInference"]:
        assert "ssm:GetParameters" in role(f"{job}TaskDefExecutionRole")
    task_roles = [a for r, a in actions.items() if "TaskRole" in r]
    assert not [
        a for a in set().union(*task_roles) if a.startswith(("ssm:", "secretsmanager:"))
    ]


def test_roles_that_run_jobs_may_tag_them_on_launch():
    """RunTask propagates tags, and ECS then authorizes ecs:TagResource."""

    app = runpy.run_path(str(ROOT / "app.py"))["app"]

    actions = _actions_by_role(Template.from_stack(stateless_stack(app, "dev")))
    runners = [r for r, a in actions.items() if "ecs:RunTask" in a]
    assert len(runners) == 2
    assert all("ecs:TagResource" in actions[r] for r in runners)
