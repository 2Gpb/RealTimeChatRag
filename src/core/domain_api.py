from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Service = Literal["upload", "search", "auth"]


class Account(BaseModel):
    tenant_id: str
    name: str
    plan: str
    region: str
    storage_used_gib: int
    storage_limit_gib: int


class ServiceStatus(BaseModel):
    service_id: Service
    region: str
    status: str
    incident_id: str | None
    description: str


class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    service_id: Service
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=5000)


class Ticket(TicketCreate):
    model_config = ConfigDict(extra="ignore")

    ticket_id: str
    user_id: str
    tenant_id: str
    priority: str
    status: str
