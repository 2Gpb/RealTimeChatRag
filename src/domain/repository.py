from uuid import uuid4

from src.core.database import connect_domain
from src.core.domain_api import TicketCreate


class KeyConflict(Exception):
    pass


def get_account(user: str):
    with connect_domain() as db:
        return db.execute(
            """SELECT a.* FROM accounts a JOIN identities i USING (tenant_id)
               WHERE i.user_id = %s""",
            (user,),
        ).fetchone()


def get_service_status(user: str, service: str):
    with connect_domain() as db:
        return db.execute(
            """SELECT s.* FROM service_statuses s
               JOIN accounts a USING (region)
               JOIN identities i USING (tenant_id)
               WHERE i.user_id = %s AND s.service_id = %s""",
            (user, service),
        ).fetchone()


def get_ticket(user: str, ticket_id: str):
    with connect_domain() as db:
        return db.execute(
            "SELECT * FROM tickets WHERE user_id = %s AND ticket_id = %s",
            (user, ticket_id),
        ).fetchone()


def create_ticket(user: str, key: str, data: TicketCreate):
    with connect_domain() as db:
        ticket = db.execute(
            """INSERT INTO tickets
               (ticket_id, user_id, tenant_id, service_id, subject, description,
                priority, status, idempotency_key)
               SELECT %s, user_id, tenant_id, %s, %s, %s, 'P3', 'open', %s
               FROM identities WHERE user_id = %s
               ON CONFLICT (user_id, idempotency_key) DO NOTHING
               RETURNING *""",
            (
                f"T{uuid4().hex}",
                data.service_id,
                data.subject,
                data.description,
                key,
                user,
            ),
        ).fetchone()
        if ticket is None:
            ticket = db.execute(
                "SELECT * FROM tickets WHERE user_id = %s AND idempotency_key = %s",
                (user, key),
            ).fetchone()
            if ticket and any(ticket[k] != v for k, v in data.model_dump().items()):
                raise KeyConflict
        return ticket
