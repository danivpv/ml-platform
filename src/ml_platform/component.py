"""
Composes all ML platform logical units into two CDK stacks, grouped in a
stage. Each stage (dev, prod) is one copy of the platform in its own account.

Stack topology:
  MLPlatformStatefulStack   — stateful resources (data plane)
    ├── FeatureStoreConstruct    (S3 + DynamoDB)
    └── ExperimentTrackingConstruct (S3 + RDS + ECS Cluster + MLflow Service)

  MLPlatformStatelessStack  — compute + observability (control plane)
    ├── TrainingConstruct    (Fargate task def)
    ├── BatchInferenceConstruct   (Fargate task def)
    ├── SchedulingConstruct  (EventBridge Scheduler role)
    └── MonitoringConstruct  (CloudWatch dashboard + alarms + SNS)

Separation rationale:
  Stages that retain data (prod) keep stateful resources on destroy, and their
  stateful stack has termination protection. Separating them means iterating
  on task definitions, dashboards, or schedules never risks the data plane. The stateless stack receives CDK cross-stack references
  from the stateful stack at synthesis time (CloudFormation Exports/Imports).

Cross-construct IAM grants:
  All grants that cross logical-unit boundaries are wired here, not inside
  individual infrastructure.py files. This makes the permission surface
  explicit and auditable in one place.

  Training task role:
    - feature_bucket  → grant_read_write   (read offline features, write
                                            materialize output to registry/)
    - artifacts_bucket → grant_read_write  (log models and plots)
    - online_table    → grant_read_write_data (feast materialize)

  API task role:
    - schedule_group  → grant_read/write/delete_schedules (the stage's
                                            schedules only)

  Inference task role:
    - feature_bucket  → grant_read          (read offline/  prefix)
    - feature_bucket  → custom write policy (write predictions/ prefix only)
    - artifacts_bucket → grant_read         (load model from registry)
    - online_table    → grant_read_data     (feast get_online_features)

  RDS security group:
    - allow 5432 from training task SG   (training reads MLflow URI from DB
                                          indirectly via the tracking server;
                                          this rule is a v2 preparatory grant
                                          for direct DB access if needed)
    - allow 5432 from inference task SG  (same rationale)

CfnOutputs:
  Stateful stack:  feature bucket name, online table name, API endpoint URL,
                   artifacts bucket name, RDS secret ARN, SSM MLflow URI
                   parameter name, cluster ARN
  Stateless stack: task definition ARNs, monitoring dashboard URL
"""

from typing import Any, cast

from aws_cdk import (
    CfnOutput,
    Stack,
    Stage,
    Tags,
    aws_ec2 as ec2,
    aws_elasticloadbalancingv2 as elbv2,
    aws_iam as iam,
)
from constructs import Construct

from ml_platform.api.infrastructure import ApiConstruct
from ml_platform.constants import APP_NAME
from ml_platform.experiment_tracking.constants import MLFLOW_IMAGE_PORT, RDS_PORT
from ml_platform.experiment_tracking.infrastructure import (
    ExperimentTrackingConstruct,
)
from ml_platform.feature_store.infrastructure import FeatureStoreConstruct
from ml_platform.inference.batch.infrastructure import InferenceConstruct
from ml_platform.inference.constants import PREDICTIONS_PATH
from ml_platform.monitoring.infrastructure import MonitoringConstruct
from ml_platform.scheduling.infrastructure import SchedulingConstruct
from ml_platform.training.infrastructure import TrainingConstruct


class MLPlatformStatefulStack(Stack):
    """
    Provisions all stateful resources: feature store, experiment tracking.

    Exposes properties that the stateless stack consumes via CDK
    cross-stack references (CloudFormation Exports).
    """

    @property
    def availability_zones(self) -> list[str]:
        # Named, not looked up in the account, so synth needs no credentials.
        # CDK's documented override; the VPC takes the first two.
        return [f"{self.region}a", f"{self.region}b"]

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        stage: str,
        retain_data: bool,
        developer_cidr: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Provision a custom VPC with 1 NAT Gateway for private subnets.
        # This hardens the network by moving Fargate tasks off public IPs.
        self.vpc = ec2.Vpc(
            self,
            "PlatformVpc",
            max_azs=2,
            nat_gateways=1,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="Public",
                    subnet_type=ec2.SubnetType.PUBLIC,
                    cidr_mask=24,
                ),
                ec2.SubnetConfiguration(
                    name="Private",
                    subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS,
                    cidr_mask=24,
                ),
            ],
        )
        self.alb_sg = ec2.SecurityGroup(
            self,
            "AlbSg",
            vpc=self.vpc,
            description="ALB security group",
            allow_all_outbound=True,
        )
        self.alb_sg.add_ingress_rule(
            peer=ec2.Peer.ipv4(developer_cidr),
            connection=ec2.Port.tcp(80),
            description="Allow HTTP access from developer CIDR",
        )

        self.alb = elbv2.ApplicationLoadBalancer(
            self,
            "ApiAlb",
            vpc=self.vpc,
            internet_facing=True,
            security_group=self.alb_sg,
        )
        self.listener = self.alb.add_listener("ApiListener", port=80)

        self.feature_store = FeatureStoreConstruct(
            self, "FeatureStore", retain_data=retain_data
        )
        self.experiment_tracking = ExperimentTrackingConstruct(
            self,
            "ExperimentTracking",
            stage=stage,
            retain_data=retain_data,
            vpc=self.vpc,
            alb_listener=self.listener,
            alb_sg=self.alb_sg,
        )
        # Set by Credentials.from_generated_secret in ExperimentTrackingConstruct
        rds_secret_ref = self.experiment_tracking.rds_instance.secret
        assert rds_secret_ref is not None, "RDS secret must be set by CDK"

        CfnOutput(
            self,
            "FeatureBucketName",
            value=self.feature_store.bucket.bucket_name,
            description="S3 bucket for Feast offline store and registry",
            export_name=f"{APP_NAME}-{stage}-feature-bucket",
        )
        CfnOutput(
            self,
            "OnlineTableName",
            value=self.feature_store.online_table.table_name,
            description="DynamoDB table for Feast online store",
            export_name=f"{APP_NAME}-{stage}-online-table",
        )
        CfnOutput(
            self,
            "ApiEndpointUrl",
            value=f"http://{self.alb.load_balancer_dns_name}",
            description="API Endpoint URL (Application Load Balancer)",
            export_name=f"{APP_NAME}-{stage}-api-url",
        )
        CfnOutput(
            self,
            "ArtifactsBucketName",
            value=self.experiment_tracking.artifacts_bucket.bucket_name,
            description="S3 bucket for MLflow artifacts",
            export_name=f"{APP_NAME}-{stage}-artifacts-bucket",
        )
        CfnOutput(
            self,
            "RdsSecretArn",
            value=rds_secret_ref.secret_arn,
            description=(
                "Secrets Manager ARN for RDS credentials. "
                "Use: aws secretsmanager get-secret-value --secret-id <ARN>"
            ),
        )
        CfnOutput(
            self,
            "MlflowUriParamName",
            value=self.experiment_tracking.mlflow_uri_param.parameter_name,
            description="SSM parameter holding the MLflow tracking URI (its private DNS name)",
        )
        CfnOutput(
            self,
            "ClusterArn",
            value=self.experiment_tracking.cluster.cluster_arn,
            description="ECS cluster ARN (shared by MLflow, training, and inference)",
            export_name=f"{APP_NAME}-{stage}-cluster-arn",
        )


class MLPlatformStatelessStack(Stack):
    """
    Provisions compute resources (training + inference task defs) and
    observability (monitoring dashboard + alarms).

    Receives cross-stack references from MLPlatformStatefulStack via the
    `stateful` constructor parameter.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        stage: str,
        stateful: MLPlatformStatefulStack,
        alarm_email: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        vpc = stateful.vpc

        feature_bucket = stateful.feature_store.bucket
        online_table = stateful.feature_store.online_table
        artifacts_bucket = stateful.experiment_tracking.artifacts_bucket
        cluster = stateful.experiment_tracking.cluster
        mlflow_uri_param = stateful.experiment_tracking.mlflow_uri_param
        rds_sg = stateful.experiment_tracking.rds_sg
        mlflow_sg = stateful.experiment_tracking.mlflow_sg
        rds_secret = stateful.experiment_tracking.rds_instance.secret
        assert rds_secret is not None, "RDS secret must be set by CDK"

        self.training = TrainingConstruct(
            self,
            "Training",
            stage=stage,
            vpc=vpc,
            feature_bucket_name=feature_bucket.bucket_name,
            online_table_name=online_table.table_name,
            mlflow_uri_param=mlflow_uri_param,
        )

        self.inference = InferenceConstruct(
            self,
            "Inference",
            stage=stage,
            vpc=vpc,
            feature_bucket_name=feature_bucket.bucket_name,
            online_table_name=online_table.table_name,
            mlflow_uri_param=mlflow_uri_param,
        )

        self.scheduling = SchedulingConstruct(
            self,
            "Scheduling",
            stage=stage,
            cluster=cluster,
            training_task=self.training.task_definition,
            inference_task=self.inference.task_definition,
        )

        self.api = ApiConstruct(
            self,
            "Api",
            stage=stage,
            cluster=cluster,
            vpc=vpc,
            rds_secret=rds_secret,
            training_task_arn=self.training.task_definition.task_definition_arn,
            training_task_role_arn=self.training.task_definition.task_role.role_arn,
            training_exec_role_arn=cast(
                iam.Role, self.training.task_definition.execution_role
            ).role_arn,
            training_sg_id=self.training.task_sg.security_group_id,
            training_container=self.training.container.container_name,
            inference_task_arn=self.inference.task_definition.task_definition_arn,
            inference_task_role_arn=self.inference.task_definition.task_role.role_arn,
            inference_exec_role_arn=cast(
                iam.Role, self.inference.task_definition.execution_role
            ).role_arn,
            inference_sg_id=self.inference.task_sg.security_group_id,
            inference_container=self.inference.container.container_name,
            scheduler_role_arn=self.scheduling.scheduler_role.role_arn,
            schedule_group_name=self.scheduling.schedule_group.schedule_group_name,
            mlflow_uri_param=mlflow_uri_param,
            alb_listener=stateful.listener,
            alb_sg=stateful.alb_sg,
        )

        api_role = self.api.task_definition.task_role
        self.scheduling.schedule_group.grant_read_schedules(api_role)
        self.scheduling.schedule_group.grant_write_schedules(api_role)
        self.scheduling.schedule_group.grant_delete_schedules(api_role)

        feature_bucket.grant_read_write(self.training.task_definition.task_role)
        artifacts_bucket.grant_read_write(self.training.task_definition.task_role)
        online_table.grant_read_write_data(self.training.task_definition.task_role)

        feature_bucket.grant_read(self.inference.task_definition.task_role)
        artifacts_bucket.grant_read(self.inference.task_definition.task_role)
        online_table.grant_read_data(self.inference.task_definition.task_role)

        # Inference writes batch predictions to predictions/ prefix only.
        # We layer a narrower AddToResourcePolicy than grant_read_write to
        # avoid granting delete access to the full bucket.
        # cast: task_role is always a concrete Role for Fargate task defs;
        # IRole interface does not expose add_to_policy.
        cast(iam.Role, self.inference.task_definition.task_role).add_to_policy(
            iam.PolicyStatement(
                sid="InferencePredictionsWrite",
                actions=["s3:PutObject"],
                resources=[
                    feature_bucket.arn_for_objects(f"{PREDICTIONS_PATH}/*"),
                ],
            )
        )

        # MLflow SG: allow 5000 from training and inference task SGs.
        # Required so containers running inside the VPC can log runs, metrics,
        # artifacts, and load models over HTTP.
        ec2.CfnSecurityGroupIngress(
            self,
            "MlflowIngressFromTraining",
            group_id=mlflow_sg.security_group_id,
            source_security_group_id=self.training.task_sg.security_group_id,
            ip_protocol="tcp",
            from_port=MLFLOW_IMAGE_PORT,
            to_port=MLFLOW_IMAGE_PORT,
            description="MLflow API from training task",
        )
        ec2.CfnSecurityGroupIngress(
            self,
            "MlflowIngressFromInference",
            group_id=mlflow_sg.security_group_id,
            source_security_group_id=self.inference.task_sg.security_group_id,
            ip_protocol="tcp",
            from_port=MLFLOW_IMAGE_PORT,
            to_port=MLFLOW_IMAGE_PORT,
            description="MLflow API from inference task",
        )
        ec2.CfnSecurityGroupIngress(
            self,
            "MlflowIngressFromApi",
            group_id=mlflow_sg.security_group_id,
            source_security_group_id=self.api.api_sg.security_group_id,
            ip_protocol="tcp",
            from_port=MLFLOW_IMAGE_PORT,
            to_port=MLFLOW_IMAGE_PORT,
            description="MLflow API from catalog API task",
        )

        # RDS SG: allow 5432 from training and inference task SGs.
        # These are preparatory rules for v2 direct-DB access; MLflow server
        # is the only current consumer of the DB (already wired in stateful).
        # We use CfnSecurityGroupIngress within the stateless stack (self)
        # rather than rds_sg.add_ingress_rule to prevent CDK from adding a
        # cyclic cross-stack dependency from stateful -> stateless.
        ec2.CfnSecurityGroupIngress(
            self,
            "RdsIngressFromTraining",
            group_id=rds_sg.security_group_id,
            source_security_group_id=self.training.task_sg.security_group_id,
            ip_protocol="tcp",
            from_port=RDS_PORT,
            to_port=RDS_PORT,
            description="Postgres from training task (v2 preparatory)",
        )
        ec2.CfnSecurityGroupIngress(
            self,
            "RdsIngressFromInference",
            group_id=rds_sg.security_group_id,
            source_security_group_id=self.inference.task_sg.security_group_id,
            ip_protocol="tcp",
            from_port=RDS_PORT,
            to_port=RDS_PORT,
            description="Postgres from inference task (v2 preparatory)",
        )
        ec2.CfnSecurityGroupIngress(
            self,
            "RdsIngressFromApi",
            group_id=rds_sg.security_group_id,
            source_security_group_id=self.api.api_sg.security_group_id,
            ip_protocol="tcp",
            from_port=RDS_PORT,
            to_port=RDS_PORT,
            description="Postgres from catalog API task",
        )

        self.monitoring = MonitoringConstruct(
            self,
            "Monitoring",
            stage=stage,
            mlflow_service=stateful.experiment_tracking.mlflow_service,
            rds_instance=stateful.experiment_tracking.rds_instance,
            online_table=online_table,
            alarm_email=alarm_email,
        )

        CfnOutput(
            self,
            "TrainingTaskDefinitionArn",
            value=self.training.task_definition.task_definition_arn,
            description="Training task definition ARN, run by the API",
        )
        CfnOutput(
            self,
            "InferenceTaskDefinitionArn",
            value=self.inference.task_definition.task_definition_arn,
            description="Inference task definition ARN",
        )
        CfnOutput(
            self,
            "MonitoringDashboardUrl",
            value=(
                f"https://{self.region}.console.aws.amazon.com/cloudwatch/home"
                f"#dashboards:name={APP_NAME}-{stage}-infra-health"
            ),
            description="CloudWatch dashboard URL for ML Platform infra health",
        )


class MLPlatformStage(Stage):
    """
    Both stacks for one stage. The construct id is the stage name, so stacks
    are addressed as "dev/MLPlatformStateful" and deploy as "ml-platform-dev-stateful".
    """

    def __init__(
        self,
        scope: Construct,
        stage: str,
        *,
        retain_data: bool,
        developer_cidr: str,
        alarm_email: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, stage, **kwargs)

        stateful = MLPlatformStatefulStack(
            self,
            "MLPlatformStateful",
            stack_name=f"{APP_NAME}-{stage}-stateful",
            stage=stage,
            retain_data=retain_data,
            developer_cidr=developer_cidr,
            description="ML Platform — stateful data plane (S3, DynamoDB, RDS)",
            termination_protection=retain_data,
        )
        stateless = MLPlatformStatelessStack(
            self,
            "MLPlatformStateless",
            stack_name=f"{APP_NAME}-{stage}-stateless",
            stage=stage,
            stateful=stateful,
            alarm_email=alarm_email,
            description="ML Platform — compute and observability (Fargate, EventBridge, CloudWatch)",
        )
        stateless.add_dependency(stateful)

        Tags.of(self).add("Project", APP_NAME)
        Tags.of(self).add("Environment", stage)
