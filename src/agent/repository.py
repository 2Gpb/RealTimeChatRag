from contextlib import asynccontextmanager
from pathlib import Path

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from src.agent.schemas import AgentError
from src.core.config import load_config
from src.core.database import connect_agent, connect_agent_async


def initialize():
    with connect_agent() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())


@asynccontextmanager
async def dialog_session(user, dialog):
    async with await connect_agent_async() as db:
        cursor = await db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
            (f"{user}:{dialog}",),
        )
        lock = await cursor.fetchone()
        if not lock["acquired"]:
            raise AgentError("dialog_busy", 409)
        yield db


async def start(db, user, dialog, request_id):
    await db.execute(
        "INSERT INTO dialogs VALUES (%s, %s) ON CONFLICT DO NOTHING", (user, dialog)
    )
    await db.execute(
        """INSERT INTO agent_requests (request_id,user_id,dialog_id,status)
           VALUES (%s,%s,%s,'running')""",
        (request_id, user, dialog),
    )
    cursor = await db.execute(
        """SELECT role,content FROM messages JOIN agent_requests USING (request_id)
           WHERE user_id=%s AND dialog_id=%s AND status='completed'
           ORDER BY id DESC LIMIT %s""",
        (user, dialog, 2 * load_config().agent.history_limit),
    )
    rows = await cursor.fetchall()
    return rows[::-1]


async def finish(db, request_id, status, trace):
    await db.execute(
        "UPDATE agent_requests SET status=%s,trace=%s WHERE request_id=%s",
        (status, Jsonb(trace), request_id),
    )


async def save(db, user, dialog, question, answer, trace):
    async with db.transaction():
        if proposal := answer.proposal:
            await db.execute(
                """UPDATE proposals SET status='superseded'
                   WHERE user_id=%s AND dialog_id=%s AND status='pending'""",
                (user, dialog),
            )
            await db.execute(
                """INSERT INTO proposals (proposal_id,request_id,user_id,dialog_id,ticket,status)
                   VALUES (%s,%s,%s,%s,%s,'pending')""",
                (
                    proposal.proposal_id,
                    answer.request_id,
                    user,
                    dialog,
                    Jsonb(proposal.ticket.model_dump()),
                ),
            )
        await db.execute(
            """INSERT INTO messages (request_id,role,content)
               VALUES (%s,'user',%s),(%s,'assistant',%s)""",
            (answer.request_id, question, answer.request_id, answer.text),
        )
        await finish(db, answer.request_id, "completed", trace.finish("completed"))


async def confirm(db, user, dialog, proposal_id, key):
    cursor = await db.execute(
        """SELECT * FROM proposals WHERE proposal_id=%s AND user_id=%s AND dialog_id=%s""",
        (proposal_id, user, dialog),
    )
    row = await cursor.fetchone()
    if not row:
        raise AgentError("proposal_not_found", 404)
    if row["status"] == "superseded" or row["confirmation_key"] not in (None, key):
        raise AgentError("invalid_confirmation", 409)
    if row["status"] == "pending":
        try:
            await db.execute(
                """UPDATE proposals SET confirmation_key=%s,status='confirmed'
                   WHERE proposal_id=%s""",
                (key, proposal_id),
            )
        except UniqueViolation as error:
            raise AgentError("key_conflict", 409) from error
    return row


async def mark_sent(db, proposal_id, ticket_id):
    await db.execute(
        "UPDATE proposals SET status='sent', ticket_id=%s WHERE proposal_id=%s",
        (ticket_id, proposal_id),
    )


async def record_confirmation(db, request_id, attempt):
    await db.execute(
        """UPDATE agent_requests
           SET trace=jsonb_set(trace, '{confirmations}',
              COALESCE(trace->'confirmations','[]'::jsonb) || %s)
           WHERE request_id=%s""",
        (Jsonb([attempt]), request_id),
    )
