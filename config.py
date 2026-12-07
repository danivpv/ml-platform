from ipaddress import IPv4Network

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings


class CdkConfig(BaseSettings):
    """
    Values that must never be committed, read from the environment: the AWS
    account of each stage, the developer's IP and the alarm email.
    """

    dev_account_id: str
    prod_account_id: str
    region: str = Field(
        default="us-east-1",
        validation_alias=AliasChoices("CDK_DEFAULT_REGION", "AWS_REGION"),
    )
    developer_cidr: str
    alarm_email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")

    @field_validator("developer_cidr")
    @classmethod
    def one_network_not_the_internet(cls, value: str) -> str:
        if IPv4Network(value).prefixlen == 0:
            raise ValueError("must not admit the whole internet; use your IP as /32")
        return value


config = CdkConfig()  # ty: ignore[missing-argument]  (read from the environment)
