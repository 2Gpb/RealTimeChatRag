import asyncio
import os
from contextlib import closing
from uuid import uuid4

import httpx
import pytest
from psycopg import sql

from src.agent import repository, tools
from src.agent.main import app
from src.core.config import load_config
from src.core.database import connect_agent
from src.memory import retrieval
from src.rag.schemas import SearchResult


@pytest.fixture(scope="module")
def agent_db(client):
    name = "test_agent_" + uuid4().hex
    with connect_agent() as admin:
        admin.autocommit = True
        identifier = sql.Identifier(name)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("POSTGRES_DB", name)
                patch.setenv("DOMAIN_PORT", str(client.base_url.port))
                patch.delenv("LLM_API_KEY", raising=False)
                load_config.cache_clear()
                repository.initialize()
                load_config().memory.collection = name
                retrieval.initialize()
                try:
                    yield
                finally:
                    with closing(retrieval.client()) as vectors:
                        vectors.delete_collection(name)
        finally:
            load_config.cache_clear()
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


@pytest.fixture
def post(agent_db, monkeypatch):
    def search(query):
        return SearchResult(hits=[], filtered_ids=["filtered"])

    monkeypatch.setattr(tools, "search_knowledge", search)
    dialog = uuid4().hex

    async def send(
        message="Вопрос", *, user="alice", proposal=None, key="key", room=dialog
    ):
        path = f"/dialogs/{room}"
        headers = {
            "Authorization": "Bearer " + os.getenv(f"{user.upper()}_TOKEN", "bad")
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://agent",
            trust_env=False,
        ) as api:
            if proposal:
                headers["Idempotency-Key"] = key
                return await api.post(
                    f"{path}/proposals/{proposal}/confirm", headers=headers
                )
            return await api.post(
                f"{path}/messages", headers=headers, json={"message": message}
            )

    return lambda *args, **kwargs: asyncio.run(send(*args, **kwargs))
