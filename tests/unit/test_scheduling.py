import aws_cdk as cdk
import pytest
from aws_cdk import (
    assertions,
    aws_ec2 as ec2,
    aws_ecs as ecs,
)

from ml_platform.scheduling.infrastructure import SchedulingConstruct


def _task(stack: cdk.Stack, name: str) -> ecs.FargateTaskDefinition:
    task = ecs.FargateTaskDefinition(stack, name)
    task.add_container(
        "Container",
        image=ecs.ContainerImage.from_registry("public.ecr.aws/docker/library/busybox"),
    )
    return task


@pytest.fixture(scope="module")
def template() -> assertions.Template:
    stack = cdk.Stack(cdk.App(), "TestStack")
    cluster = ecs.Cluster(stack, "Cluster", vpc=ec2.Vpc(stack, "Vpc"))

    SchedulingConstruct(
        stack,
        "Scheduling",
        stage="dev",
        cluster=cluster,
        training_task=_task(stack, "TrainingTask"),
        inference_task=_task(stack, "InferenceTask"),
    )
    return assertions.Template.from_stack(stack)


def _statements(template: assertions.Template) -> dict:
    return {
        s["Sid"]: s
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for s in policy["Properties"]["PolicyDocument"]["Statement"]
        if "Sid" in s
    }


def test_schedules_live_in_the_stage_group(template: assertions.Template) -> None:
    template.has_resource_properties(
        "AWS::Scheduler::ScheduleGroup", {"Name": "ml-platform-dev"}
    )


def test_role_is_assumed_by_scheduler(template: assertions.Template) -> None:
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": assertions.Match.array_with(
                    [
                        assertions.Match.object_like(
                            {"Principal": {"Service": "scheduler.amazonaws.com"}}
                        )
                    ]
                )
            }
        },
    )


def test_role_runs_the_training_and_inference_tasks(
    template: assertions.Template,
) -> None:
    statement = _statements(template)["RunJobTasks"]

    assert statement["Action"] == "ecs:RunTask"
    assert len(statement["Resource"]) == 2


def test_role_passes_the_task_and_execution_roles(
    template: assertions.Template,
) -> None:
    statement = _statements(template)["PassJobTaskRoles"]

    assert statement["Action"] == "iam:PassRole"
    assert len(statement["Resource"]) == 4
