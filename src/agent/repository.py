from contextlib import contextmanager
from pathlib import Path

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from src.agent.schemas import AgentError
from src.core.config import load_config
from src.core.database import connect_agent


def initialize():
    with connect_agent() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())


@contextmanager
def dialog_session(user, dialog):
    with connect_agent() as db:
        db.autocommit = True
        lock = db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
            (f"{user}:{dialog}",),
        ).fetchone()
        if not lock["acquired"]:
            raise AgentError("dialog_busy", 409)
        yield db


def start(db, user, dialog, request_id):
    db.execute(
        "INSERT INTO dialogs VALUES (%s, %s) ON CONFLICT DO NOTHING", (user, dialog)
    )
    db.execute(
        """INSERT INTO agent_requests (request_id,user_id,dialog_id,status)
           VALUES (%s,%s,%s,'running')""",
        (request_id, user, dialog),
    )
    rows = db.execute(
        """SELECT role,content FROM messages JOIN agent_requests USING (request_id)
           WHERE user_id=%s AND dialog_id=%s AND status='completed'
           ORDER BY id DESC LIMIT %s""",
        (user, dialog, 2 * load_config().agent.history_limit),
    ).fetchall()
    return rows[::-1]


def finish(db, request_id, status, trace):
    db.execute(
        "UPDATE agent_requests SET status=%s,trace=%s WHERE request_id=%s",
        (status, Jsonb(trace), request_id),
    )


def save(db, user, dialog, question, answer, trace):
    with db.transaction():
        if proposal := answer.proposal:
            db.execute(
                """UPDATE proposals SET status='superseded'
                   WHERE user_id=%s AND dialog_id=%s AND status='pending'""",
                (user, dialog),
            )
            db.execute(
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
        db.execute(
            """INSERT INTO messages (request_id,role,content)
               VALUES (%s,'user',%s),(%s,'assistant',%s)""",
            (answer.request_id, question, answer.request_id, answer.text),
        )
        finish(db, answer.request_id, "completed", trace)


def confirm(db, user, dialog, proposal_id, key):
    row = db.execute(
        """SELECT * FROM proposals WHERE proposal_id=%s AND user_id=%s AND dialog_id=%s""",
        (proposal_id, user, dialog),
    ).fetchone()
    if not row:
        raise AgentError("proposal_not_found", 404)
    if row["status"] == "superseded" or row["confirmation_key"] not in (None, key):
        raise AgentError("invalid_confirmation", 409)
    if row["status"] == "pending":
        try:
            db.execute(
                """UPDATE proposals SET confirmation_key=%s,status='confirmed'
                   WHERE proposal_id=%s""",
                (key, proposal_id),
            )
        except UniqueViolation as error:
            raise AgentError("key_conflict", 409) from error
    return row


def mark_sent(db, proposal_id, ticket_id):
    db.execute(
        "UPDATE proposals SET status='sent', ticket_id=%s WHERE proposal_id=%s",
        (ticket_id, proposal_id),
    )
