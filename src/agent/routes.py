import asyncio
import os
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Header, Path
from pydantic import ValidationError

from src.agent import repository, tools
from src.agent.engine import run_agent
from src.agent.schemas import AgentError, Answer, Chat, MemoryFact
from src.core.auth import User
from src.core.config import load_config
from src.core.database import connect_agent
from src.memory import repository as memory

router = APIRouter()
Dialog = Annotated[str, Path(min_length=1, max_length=100)]
Key = Annotated[str, Header(min_length=1, max_length=128, pattern=r"^\S+$")]


@router.get("/memories")
def memories(user: User) -> list[MemoryFact]:
    return memory.get_memories(user)


@router.put("/memories")
def remember(user: User, fact: MemoryFact):
    return memory.save(user, fact.memory_key, fact.value)


@router.delete("/memories/{memory_key}")
def forget(
    user: User, memory_key: Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
):
    return memory.delete(user, memory_key)


@router.get("/health")
def health():
    with connect_agent() as db:
        db.execute("SELECT 1")
    return {"status": "ok", "llm_configured": bool(os.getenv("LLM_API_KEY"))}


@router.post("/dialogs/{dialog}/messages")
async def chat(dialog: Dialog, user: User, body: Chat) -> Answer:
    request_id = uuid4()
    trace = {"sources": [], "filtered": [], "calls": [], "usage": []}
    with repository.dialog_session(user, dialog) as db:
        history = repository.start(db, user, dialog, request_id)
        try:
            async with asyncio.timeout(load_config().agent.request_timeout):
                text, proposal = await run_agent(user, body.message, history, trace)
            answer = Answer(
                request_id=request_id,
                text=text,
                proposal=proposal,
                sources=list(dict.fromkeys(trace["sources"])),
                tools=[call["name"] for call in trace["calls"]],
            )
            repository.save(db, user, dialog, body.message, answer, trace)
            return answer
        except asyncio.CancelledError:
            repository.finish(db, request_id, "cancelled", trace)
            raise
        except AgentError as error:
            repository.finish(db, request_id, error.code, trace)
            raise
        except Exception as error:
            if isinstance(error, (TimeoutError, httpx.TimeoutException)):
                failure = AgentError("timeout", 504)
            elif isinstance(error, ValidationError):
                failure = AgentError("invalid_response")
            else:
                failure = AgentError("dependency_error")
            repository.finish(db, request_id, failure.code, trace)
            raise failure from error


@router.post("/dialogs/{dialog}/proposals/{proposal_id}/confirm")
async def confirm(dialog: Dialog, proposal_id: UUID, user: User, idempotency_key: Key):
    with repository.dialog_session(user, dialog) as db:
        row = repository.confirm(db, user, dialog, proposal_id, idempotency_key)
        if row["ticket_id"]:
            return {"ticket_id": row["ticket_id"]}
        ticket = await tools.submit_ticket(user, str(proposal_id), row["ticket"])
        repository.mark_sent(db, proposal_id, ticket.ticket_id)
        return {"ticket_id": ticket.ticket_id}
