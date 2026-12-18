import os
import socket
import time
from contextlib import closing, contextmanager
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import uvicorn
from psycopg import sql

from src.agent import repository
from src.core.config import load_config
from src.core.database import connect_agent, connect_domain
from src.domain.main import app
from src.domain.seed import seed
from src.memory import retrieval
from src.rag.indexing import rebuild_index


class Domain:
    lose_next = False

    async def __call__(self, scope, receive, send):
        if (
            self.lose_next
            and scope.get("method") == "POST"
            and scope.get("path") == "/tickets"
        ):
            self.lose_next = False

            async def interrupt(message):
                if message["type"] == "http.response.start":
                    await send(message)
                # The commit is durable. Uvicorn closes the incomplete response.

            await app(scope, receive, interrupt)
        else:
            await app(scope, receive, send)


@contextmanager
def serve(application):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(application, log_level="critical"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.025)
            if not server.started:
                raise RuntimeError("Server startup failed")
            yield port
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@contextmanager
def temporary_database(connect, name):
    with connect() as admin:
        admin.autocommit = True
        identifier = sql.Identifier(name)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            yield
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


@contextmanager
def stand():
    if os.getenv("RUNTIME", "local") != "local":
        raise RuntimeError("Run locally with the published Docker ports")
    domain = Domain()
    alias = "eval_kb_" + uuid4().hex
    with closing(retrieval.client()) as client, serve(domain) as port:
        rebuild_index(client, alias)
        try:
            yield domain, alias, port
        finally:
            for item in client.get_aliases().aliases:
                if item.alias_name == alias and item.collection_name.startswith(
                    alias + "_"
                ):
                    client.delete_collection(item.collection_name)


@contextmanager
def isolated(stand, variant):
    domain, alias, port = stand
    domain.lose_next = False
    name = "eval_" + uuid4().hex
    env = {
        "POSTGRES_DB": name,
        "DOMAIN_DB_NAME": name,
        "DOMAIN_PORT": str(port),
        "RETRIEVAL": variant,
    }
    with (
        temporary_database(connect_agent, name),
        temporary_database(connect_domain, name),
        patch.dict(os.environ, env),
    ):
        load_config.cache_clear()
        cfg = load_config()
        cfg.memory.collection = name
        cfg.retrieval.collection = alias
        try:
            seed()
            repository.initialize()
            retrieval.initialize()
            yield domain
        finally:
            with closing(retrieval.client()) as client:
                if client.collection_exists(name):
                    client.delete_collection(name)
            load_config.cache_clear()
