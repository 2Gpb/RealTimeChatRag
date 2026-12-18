from uuid import uuid4

from src.core.database import connect_agent
from src.memory import retrieval


def save(user: str, key: str, value: str) -> dict:
    memory_id = uuid4()
    with connect_agent() as db:
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (f"{user}:{key}",)
        )
        previous = db.execute(
            "SELECT memory_id FROM memories WHERE user_id=%s AND memory_key=%s",
            (user, key),
        ).fetchone()
        db.execute(
            """INSERT INTO memories (user_id, memory_key, memory_id, value)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (user_id, memory_key) DO UPDATE
               SET memory_id=excluded.memory_id, value=excluded.value,
                   is_active=TRUE, updated_at=now()""",
            (user, key, memory_id, value),
        )
        retrieval.store(user, memory_id, f"{key}: {value}")
    if previous:
        retrieval.discard(previous["memory_id"])
    return {"memory_key": key, "saved": True}


def delete(user: str, key: str) -> dict:
    with connect_agent() as db:
        row = db.execute(
            """UPDATE memories SET is_active=FALSE, updated_at=now()
               WHERE user_id=%s AND memory_key=%s AND is_active
               RETURNING memory_id""",
            (user, key),
        ).fetchone()
    if row:
        retrieval.discard(row["memory_id"])
    return {"memory_key": key, "deleted": bool(row)}


def get_memories(user: str) -> list[dict]:
    with connect_agent() as db:
        return db.execute(
            """SELECT memory_key, value FROM memories
               WHERE user_id=%s AND is_active ORDER BY memory_key""",
            (user,),
        ).fetchall()


def recall(user: str, question: str) -> list[dict]:
    ids = retrieval.search(user, question)
    if not ids:
        return []
    with connect_agent() as db:
        rows = db.execute(
            """SELECT memory_id, memory_key, value FROM memories
               WHERE user_id=%s AND is_active AND memory_id=ANY(%s)""",
            (user, ids),
        ).fetchall()
    by_id = {row["memory_id"]: row for row in rows}
    return [by_id[i] for i in ids if i in by_id]
