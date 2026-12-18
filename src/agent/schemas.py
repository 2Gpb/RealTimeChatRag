from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.core.domain_api import Service, TicketCreate


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MemoryKey(Arguments):
    memory_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class MemoryFact(MemoryKey):
    value: str = Field(min_length=1, max_length=500)


class SearchArgs(Arguments):
    query: str = Field(min_length=1, max_length=1000)


class StatusArgs(Arguments):
    service_id: Service


class TicketArgs(Arguments):
    ticket_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")


class Chat(Arguments):
    message: str = Field(min_length=1, max_length=4000)


class Proposal(BaseModel):
    proposal_id: UUID
    ticket: TicketCreate
    status: Literal["pending"] = "pending"


class Answer(BaseModel):
    request_id: UUID
    text: str
    sources: list[str]
    tools: list[str]
    proposal: Proposal | None = None


class AgentError(Exception):
    def __init__(self, code: str, status: int = 502):
        self.code = code
        self.status = status
        super().__init__(code)
