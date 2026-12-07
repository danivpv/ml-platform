"""
CDK construct for the MLflow experiment-tracking subsystem.

Resources provisioned:
  - S3 bucket           — MLflow artifact store (models, plots, datasets)
  - Security groups     — RDS SG (5432 from MLflow SG only),
                          MLflow SG (5000 from the ALB; component.py adds
                          the API and the jobs)
  - RDS Postgres        — db.t4g.micro, single-AZ, auto-generated Secrets
                          Manager secret, private subnet,
                          publicly_accessible=False (SG-gated)
  - ECS Cluster         — shared by MLflow service and batch tasks, with a
                          private DNS namespace (Cloud Map) for the VPC
  - SSM StringParameter — MLflow tracking URI, read by the jobs and the API
  - Fargate Service     — MLflow server in a private subnet, behind the ALB
                          and registered as `mlflow` in the namespace

Security concerns (PRD §6):
  - The ALB admits only DEVELOPER_CIDR (component.py); config.py refuses
    0.0.0.0/0.
  - RDS sits in a private subnet, publicly_accessible=False, and its SG
    admits only the MLflow, API, training and inference SGs.
"""

from pathlib import Path
from typing import Any

from aws_cdk import (
    Duration,
    RemovalPolicy,
    aws_ec2 as ec2,
    aws_ecs as ecs,
    aws_elasticloadbalancingv2 as elbv2,
    aws_logs,
    aws_rds as rds,
    aws_s3 as s3,
    aws_servicediscovery as servicediscovery,
    aws_ssm as ssm,
)
from aws_cdk.aws_ecr_assets import DockerImageAsset, Platform
from constructs import Construct

from ml_platform.constants import APP_NAME, ROOT_DIR
from ml_platform.experiment_tracking.constants import (
    ARTIFACTS_PATH,
    CONTAINER_NAME,
    MLFLOW_FARGATE_CPU,
    MLFLOW_FARGATE_MEMORY_MB,
    MLFLOW_IMAGE_PORT,
    RDS_BACKUP_RETENTION_DAYS,
    RDS_DB_NAME,
    RDS_PORT,
)


class ExperimentTrackingConstruct(Construct):
    """
    Provisions all infrastructure required to run the MLflow tracking server.

    Constructor parameters:
      vpc            — the VPC in which to place the RDS instance and
                       Fargate service (the stage's VPC, from component.py)

    Exposed properties (consumed by component.py):
      artifacts_bucket — S3 bucket for MLflow artifacts
      rds_instance     — RDS Postgres instance
      rds_sg           — security group attached to RDS
      mlflow_sg        — security group attached to the MLflow Fargate service
      cluster          — ECS cluster (shared by training/inference tasks)
      mlflow_service   — the Fargate service running the MLflow server
      mlflow_uri_param — SSM parameter holding the tracking server URI
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        stage: str,
        retain_data: bool,
        vpc: ec2.IVpc,
        alb_listener: elbv2.ApplicationListener,
        alb_sg: ec2.SecurityGroup,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.artifacts_bucket = s3.Bucket(
            self,
            "ArtifactsBucket",
            versioned=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=(
                RemovalPolicy.RETAIN if retain_data else RemovalPolicy.DESTROY
            ),
            auto_delete_objects=not retain_data,
        )

        # RDS SG — inbound 5432 restricted to MLflow Fargate task SG only.
        # allow_all_outbound=False: RDS has no reason to initiate outbound.
        self.rds_sg = ec2.SecurityGroup(
            self,
            "RdsSg",
            vpc=vpc,
            description="Allow Postgres (5432) from the MLflow Fargate task only",
            allow_all_outbound=False,
        )

        # Inbound from the ALB below; component.py adds the API and the jobs.
        # Outbound unrestricted (needs to reach RDS on 5432 and S3 on 443).
        self.mlflow_sg = ec2.SecurityGroup(
            self,
            "MlflowSg",
            vpc=vpc,
            description="Allow MLflow UI from ALB",
            allow_all_outbound=True,
        )
        self.mlflow_sg.add_ingress_rule(
            peer=alb_sg,
            connection=ec2.Port.tcp(MLFLOW_IMAGE_PORT),
            description="Allow MLflow access from ALB",
        )

        self.rds_sg.add_ingress_rule(
            peer=self.mlflow_sg,
            connection=ec2.Port.tcp(RDS_PORT),
            description="Postgres from MLflow Fargate task",
        )

        # db.t4g.micro — cheapest ARM-based instance, sufficient for MLflow's
        # lightweight metadata writes. Single-AZ.
        self.rds_instance = rds.DatabaseInstance(
            self,
            "MlflowDb",
            engine=rds.DatabaseInstanceEngine.postgres(
                version=rds.PostgresEngineVersion.VER_16_13
            ),
            instance_type=ec2.InstanceType.of(
                ec2.InstanceClass.T4G, ec2.InstanceSize.MICRO
            ),
            credentials=rds.Credentials.from_generated_secret(
                "mlflow",
                secret_name=f"{APP_NAME}/{stage}/rds-mlflow",
            ),
            database_name=RDS_DB_NAME,
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
            ),
            publicly_accessible=False,
            security_groups=[self.rds_sg],
            multi_az=False,
            allocated_storage=20,
            max_allocated_storage=100,
            storage_encrypted=True,
            # With retain_data: backups, and a final snapshot on `cdk destroy`
            deletion_protection=retain_data,
            removal_policy=(
                RemovalPolicy.SNAPSHOT if retain_data else RemovalPolicy.DESTROY
            ),
            backup_retention=(
                Duration.days(RDS_BACKUP_RETENTION_DAYS) if retain_data else None
            ),
        )

        # Shared by the MLflow service and by batch training/inference tasks
        # (which are run via ECS RunTask, not as services).
        self.cluster = ecs.Cluster(
            self,
            "Cluster",
            vpc=vpc,
            container_insights_v2=ecs.ContainerInsights.ENABLED,
            # A private zone, resolvable only inside the VPC, so it needs no
            # domain. The jobs and the API reach MLflow by name, not through
            # the ALB, which admits only the developer CIDR.
            default_cloud_map_namespace=ecs.CloudMapNamespaceOptions(
                name=f"{APP_NAME}-{stage}.internal",
                type=servicediscovery.NamespaceType.DNS_PRIVATE,
                vpc=vpc,
            ),
        )

        namespace = self.cluster.default_cloud_map_namespace
        assert namespace is not None

        # Jobs and the API read this at start
        self.mlflow_uri_param = ssm.StringParameter(
            self,
            "MlflowUriParam",
            parameter_name=f"/{APP_NAME}/{stage}/mlflow-tracking-uri",
            string_value=f"http://{CONTAINER_NAME}.{namespace.namespace_name}:{MLFLOW_IMAGE_PORT}",
            description="MLflow tracking server URI (its private DNS name)",
        )

        # Image is built from experiment_tracking/runtime/Dockerfile.
        # The CMD in that Dockerfile constructs the Postgres URI from injected
        # env vars (PGUSER, PGPASSWORD, PGHOST, PGPORT, PGDATABASE) using
        # ecs.Secret.from_secrets_manager — plaintext password never appears in
        # the task definition JSON stored in CloudFormation.
        dockerfile = "src/ml_platform/experiment_tracking/runtime/Dockerfile"
        mlflow_image = DockerImageAsset(
            self,
            "MlflowImage",
            directory=ROOT_DIR,
            file=dockerfile,
            # Fargate runs x86 here; a build on an ARM machine would not start
            platform=Platform.LINUX_AMD64,
            # CDK reads only the root .dockerignore, so the image's own list is passed
            exclude=Path(ROOT_DIR, f"{dockerfile}.dockerignore")
            .read_text()
            .splitlines(),
        )

        task_def = ecs.FargateTaskDefinition(
            self,
            "MlflowTaskDef",
            cpu=MLFLOW_FARGATE_CPU,
            memory_limit_mib=MLFLOW_FARGATE_MEMORY_MB,
        )

        # Grant the MLflow task role access to the artifact bucket.
        # (Training/inference grants are wired in component.py after both
        # constructs are instantiated.)
        self.artifacts_bucket.grant_read_write(task_def.task_role)

        # The RDS secret contains: username, password, host, port, dbname
        rds_secret = self.rds_instance.secret
        assert rds_secret is not None, (
            "RDS instance has no Secrets Manager secret. "
            "Ensure credentials=Credentials.from_generated_secret() was used."
        )

        log_group = aws_logs.LogGroup(
            self,
            "MlflowLogGroup",
            log_group_name=f"/{APP_NAME}/{stage}/mlflow",
            removal_policy=RemovalPolicy.DESTROY,
            retention=aws_logs.RetentionDays.ONE_MONTH,
        )

        task_def.add_container(
            CONTAINER_NAME,
            image=ecs.ContainerImage.from_docker_image_asset(mlflow_image),
            port_mappings=[ecs.PortMapping(container_port=MLFLOW_IMAGE_PORT)],
            # The image sets where MLflow listens (MLFLOW_HOST, default port)
            environment={
                # Generated by AWS at deploy, plus a constant path
                "MLFLOW_ARTIFACTS_DESTINATION": (
                    f"s3://{self.artifacts_bucket.bucket_name}/{ARTIFACTS_PATH}"
                ),
            },
            # Secrets are injected by ECS agent at task start; they never
            # appear in CloudFormation templates or CloudWatch logs.
            secrets={
                "PGUSER": ecs.Secret.from_secrets_manager(rds_secret, "username"),
                "PGPASSWORD": ecs.Secret.from_secrets_manager(rds_secret, "password"),
                "PGHOST": ecs.Secret.from_secrets_manager(rds_secret, "host"),
                "PGPORT": ecs.Secret.from_secrets_manager(rds_secret, "port"),
                "PGDATABASE": ecs.Secret.from_secrets_manager(rds_secret, "dbname"),
            },
            logging=ecs.LogDrivers.aws_logs(
                stream_prefix="mlflow",
                log_group=log_group,
            ),
        )

        self.mlflow_service = ecs.FargateService(
            self,
            "MlflowService",
            cluster=self.cluster,
            task_definition=task_def,
            desired_count=1,
            circuit_breaker=ecs.DeploymentCircuitBreaker(enable=True, rollback=True),
            min_healthy_percent=100,
            max_healthy_percent=200,
            assign_public_ip=False,
            security_groups=[self.mlflow_sg],
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
            ),
            # Registers each task's private IP in the cluster's namespace
            cloud_map_options=ecs.CloudMapOptions(name=CONTAINER_NAME),
        )

        alb_listener.add_targets(
            "MlflowTarget",
            port=MLFLOW_IMAGE_PORT,
            protocol=elbv2.ApplicationProtocol.HTTP,
            targets=[
                self.mlflow_service.load_balancer_target(
                    container_name=CONTAINER_NAME, container_port=MLFLOW_IMAGE_PORT
                )
            ],
            health_check=elbv2.HealthCheck(
                path="/",
                healthy_http_codes="200-399",
            ),
        )
