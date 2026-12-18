from typing import Literal

from pydantic import BaseModel

from src.core.domain_api import Account, ServiceStatus, Ticket


class Identity(BaseModel):
    user_id: str
    tenant_id: str
    role: str


class ServiceState(BaseModel):
    schema_version: Literal[1]
    accounts: list[Account]
    identities: list[Identity]
    service_statuses: list[ServiceStatus]
    tickets: list[Ticket]
