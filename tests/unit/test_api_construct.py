import aws_cdk as cdk
import pytest
from aws_cdk import assertions

from ml_platform.api.constants import CONTAINER_NAME as API_CONTAINER
from ml_platform.component import MLPlatformStatefulStack, MLPlatformStatelessStack

_VPC_CONTEXT_KEY = (
    "vpc-provider:account=123456789012:filter.isDefault=true"
    ":region=us-east-1:returnAsymmetricSubnets=true"
)
_MOCK_VPC_CONTEXT = {
    "vpcId": "vpc-12345",
    "vpcCidrBlock": "10.0.0.0/16",
    "ownerAccountId": "123456789012",
    "availabilityZones": ["us-east-1a"],
    "subnetGroups": [
        {
            "name": "Public",
            "type": "Public",
            "subnets": [
                {
                    "subnetId": "subnet-pub1",
                    "cidr": "10.0.0.0/24",
                    "availabilityZone": "us-east-1a",
                    "routeTableId": "rtb-1",
                }
            ],
        },
        {
            "name": "Private",
            "type": "Private",
            "subnets": [
                {
                    "subnetId": "subnet-priv1",
                    "cidr": "10.0.1.0/24",
                    "availabilityZone": "us-east-1a",
                    "routeTableId": "rtb-2",
                }
            ],
        },
    ],
}


@pytest.fixture(scope="module")
def stateless_stack() -> MLPlatformStatelessStack:
    app = cdk.App(context={_VPC_CONTEXT_KEY: _MOCK_VPC_CONTEXT})
    env = cdk.Environment(account="123456789012", region="us-east-1")
    stateful = MLPlatformStatefulStack(
        app,
        "Stateful",
        stage="dev",
        retain_data=False,
        developer_cidr="192.0.2.1/32",
        env=env,
    )
    return MLPlatformStatelessStack(
        app,
        "Stateless",
        stage="dev",
        stateful=stateful,
        alarm_email="test@example.com",
        env=env,
    )


def test_api_fargate_service_created(stateless_stack: MLPlatformStatelessStack) -> None:
    """Ensure the API Fargate service is provisioned and exposes port 8000."""
    template = assertions.Template.from_stack(stateless_stack)

    template.has_resource_properties(
        "AWS::ECS::Service",
        {"LaunchType": "FARGATE"},
    )

    template.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "ContainerDefinitions": assertions.Match.array_with(
                [
                    assertions.Match.object_like(
                        {
                            "PortMappings": [
                                {"ContainerPort": 8000, "Protocol": "tcp"}
                            ],
                            "Environment": assertions.Match.array_with(
                                [
                                    {
                                        "Name": "INFERENCE_TASK_ARN",
                                        "Value": assertions.Match.any_value(),
                                    },
                                ]
                            ),
                        }
                    )
                ]
            )
        },
    )


def test_api_manages_schedules_only_in_the_stage_group(
    stateless_stack: MLPlatformStatelessStack,
) -> None:
    template = assertions.Template.from_stack(stateless_stack)
    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if "scheduler:CreateSchedule" in statement["Action"]
    ]

    assert statements
    assert all(statement["Resource"] != "*" for statement in statements)


def test_api_overrides_the_job_containers_by_name(
    stateless_stack: MLPlatformStatelessStack,
) -> None:
    template = assertions.Template.from_stack(stateless_stack)
    containers = [
        container
        for task_definition in template.find_resources(
            "AWS::ECS::TaskDefinition"
        ).values()
        for container in task_definition["Properties"]["ContainerDefinitions"]
    ]
    api_env = {
        variable["Name"]: variable["Value"]
        for container in containers
        for variable in container.get("Environment", [])
        if container["Name"] == API_CONTAINER
    }
    names = {container["Name"] for container in containers}

    assert api_env["TRAINING_CONTAINER"] in names
    assert api_env["INFERENCE_CONTAINER"] in names
