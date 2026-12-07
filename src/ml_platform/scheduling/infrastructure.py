"""
CDK construct for running jobs from EventBridge Scheduler.

Resources provisioned:
  - Schedule group: holds the stage's schedules, and deletes them with the stage
  - Scheduler role: assumed by EventBridge Scheduler to run the training and
    inference tasks

The API creates the schedules at runtime, one per model. None are defined here.
"""

from typing import Any

from aws_cdk import (
    RemovalPolicy,
    aws_ecs as ecs,
    aws_iam as iam,
    aws_scheduler as scheduler,
)
from constructs import Construct

from ml_platform.constants import APP_NAME


class SchedulingConstruct(Construct):
    """
    Provisions the role EventBridge Scheduler assumes to run job tasks.

    Constructor parameters (all keyword-only):
      stage                  — the stage the schedules belong to
      cluster                — ECS cluster the tasks run in
      training_task          — training task definition
      inference_task         — inference task definition

    Exposed properties:
      schedule_group — group the API creates its schedules in
      scheduler_role — IAM role passed to each schedule
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        stage: str,
        cluster: ecs.Cluster,
        training_task: ecs.FargateTaskDefinition,
        inference_task: ecs.FargateTaskDefinition,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.schedule_group = scheduler.ScheduleGroup(
            self,
            "ScheduleGroup",
            schedule_group_name=f"{APP_NAME}-{stage}",
            removal_policy=RemovalPolicy.DESTROY,
        )

        self.scheduler_role = iam.Role(
            self,
            "SchedulerRole",
            assumed_by=iam.ServicePrincipal("scheduler.amazonaws.com"),  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
            description="Assumed by EventBridge Scheduler to run job tasks",
        )

        self.scheduler_role.add_to_policy(
            iam.PolicyStatement(
                sid="RunJobTasks",
                actions=["ecs:RunTask"],
                resources=[
                    training_task.task_definition_arn,
                    inference_task.task_definition_arn,
                ],
                conditions={"ArnLike": {"ecs:cluster": cluster.cluster_arn}},
            )
        )

        self.scheduler_role.add_to_policy(
            iam.PolicyStatement(
                sid="TagJobTasksOnLaunch",
                actions=["ecs:TagResource"],
                # Only as part of RunTask, which propagates the task
                # definition's tags; ECS checks this on every account
                resources=["*"],
                conditions={"StringEquals": {"ecs:CreateAction": "RunTask"}},
            )
        )

        self.scheduler_role.add_to_policy(
            iam.PolicyStatement(
                sid="PassJobTaskRoles",
                actions=["iam:PassRole"],
                resources=[
                    training_task.task_role.role_arn,
                    training_task.obtain_execution_role().role_arn,
                    inference_task.task_role.role_arn,
                    inference_task.obtain_execution_role().role_arn,
                ],
            )
        )
