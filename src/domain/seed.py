from pathlib import Path

from src.core.database import connect_domain
from src.domain.schemas import ServiceState

DATA = Path(__file__).resolve().parents[2] / "data" / "service_state.json"
SCHEMA = Path(__file__).with_name("schema.sql")


def seed() -> None:
    state = ServiceState.model_validate_json(DATA.read_bytes())
    with connect_domain() as db, db.cursor() as cursor:
        cursor.execute(SCHEMA.read_text())
        cursor.executemany(
            """INSERT INTO accounts
               (tenant_id, name, plan, region, storage_used_gib, storage_limit_gib)
               VALUES (%(tenant_id)s, %(name)s, %(plan)s, %(region)s,
                       %(storage_used_gib)s, %(storage_limit_gib)s)
               ON CONFLICT (tenant_id) DO NOTHING""",
            [row.model_dump() for row in state.accounts],
        )
        cursor.executemany(
            """INSERT INTO identities (user_id, tenant_id, role)
               VALUES (%(user_id)s, %(tenant_id)s, %(role)s)
               ON CONFLICT (user_id) DO NOTHING""",
            [row.model_dump() for row in state.identities],
        )
        cursor.executemany(
            """INSERT INTO service_statuses (service_id, region, status, incident_id, description)
               VALUES (%(service_id)s, %(region)s, %(status)s, %(incident_id)s, %(description)s)
               ON CONFLICT (service_id, region) DO NOTHING""",
            [row.model_dump() for row in state.service_statuses],
        )
        cursor.executemany(
            """INSERT INTO tickets
               (ticket_id, user_id, tenant_id, service_id, subject, description, priority, status)
               VALUES (%(ticket_id)s, %(user_id)s, %(tenant_id)s, %(service_id)s,
                       %(subject)s, %(description)s, %(priority)s, %(status)s)
               ON CONFLICT (ticket_id) DO NOTHING""",
            [row.model_dump() for row in state.tickets],
        )


if __name__ == "__main__":
    seed()
    print("Domain data loaded")
