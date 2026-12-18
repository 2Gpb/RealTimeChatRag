import asyncio
import os
from time import perf_counter
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, Path, Request
from pydantic import ValidationError

from src.agent import repository, tools
from src.agent.engine import run_agent
from src.agent.schemas import AgentError, Answer, Chat, MemoryFact
from src.agent.streaming import EventStream, until_disconnect
from src.agent.tracing import Trace, elapsed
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
async def chat(request: Request, dialog: Dialog, user: User, body: Chat) -> Answer:
    return await until_disconnect(request.receive, process(dialog, user, body))


@router.post("/dialogs/{dialog}/stream", status_code=200, response_class=EventStream)
async def stream(dialog: Dialog, user: User, body: Chat):
    """SSE: started, tool_call (name), token (text), completed (metadata) or error (detail).
    Each event carries request_id. Concatenate token.text to display the answer.
    """
    return EventStream(lambda emit: process(dialog, user, body, emit))


async def process(dialog, user, body, send=None):
    trace = Trace(send)
    async with repository.dialog_session(user, dialog) as db:
        try:
            async with asyncio.timeout(load_config().agent.request_timeout):
                history = await repository.start(db, user, dialog, trace.id)
                await trace.emit("started")
                text, proposal = await run_agent(
                    user, body.message, history, trace.data, trace.emit
                )
                answer = Answer(
                    request_id=trace.id,
                    text=text,
                    proposal=proposal,
                    sources=list(dict.fromkeys(trace.data["sources"])),
                    tools=[call["name"] for call in trace.data["calls"]],
                )
                await repository.save(db, user, dialog, body.message, answer, trace)
                return answer
        except asyncio.CancelledError:
            await repository.finish(
                db, trace.id, "cancelled", trace.finish("cancelled")
            )
            raise
        except Exception as error:
            if isinstance(error, AgentError):
                failure = error
            elif isinstance(error, (TimeoutError, httpx.TimeoutException)):
                failure = AgentError("timeout", 504)
            elif isinstance(error, ValidationError):
                failure = AgentError("invalid_response")
            else:
                failure = AgentError("dependency_error")
            failure.request_id = trace.id
            await repository.finish(
                db, trace.id, failure.code, trace.finish(failure.code)
            )
            if failure is error:
                raise
            raise failure from error


@router.post("/dialogs/{dialog}/proposals/{proposal_id}/confirm")
async def confirm(dialog: Dialog, proposal_id: UUID, user: User, idempotency_key: Key):
    async with repository.dialog_session(user, dialog) as db:
        row = await repository.confirm(db, user, dialog, proposal_id, idempotency_key)
        start = perf_counter()
        attempt = {
            "proposal_id": str(proposal_id),
            "status": "failed",
            "previous": row["status"],
        }
        try:
            ticket_id = row["ticket_id"]
            if not ticket_id:
                ticket = await tools.submit_ticket(
                    user, str(proposal_id), row["ticket"]
                )
                ticket_id = ticket.ticket_id
                await repository.mark_sent(db, proposal_id, ticket_id)
            attempt.update(status="completed", ticket_id=ticket_id)
            return {"ticket_id": ticket_id}
        except (httpx.ReadError, httpx.RemoteProtocolError, httpx.ReadTimeout):
            attempt["status"] = "response_lost"
            raise
        finally:
            attempt["duration_ms"] = elapsed(start)
            await repository.record_confirmation(db, row["request_id"], attempt)
