import os
import socket
import time
from threading import Thread
from uuid import uuid4

import httpx
import psycopg
import pytest
import uvicorn
from psycopg import sql

from src.core.config import load_config
from src.domain.main import app
from src.domain.seed import seed


@pytest.fixture(scope="session")
def database():
    name = "test_domain_" + uuid4().hex
    config = load_config().runtime
    with psycopg.connect(
        **config.domain_db,
        password=os.environ["DOMAIN_DB_PASSWORD"],
        autocommit=True,
        connect_timeout=config.timeout,
    ) as admin:
        identifier = sql.Identifier(name)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("DOMAIN_DB_NAME", name)
                load_config.cache_clear()
                seed()
                yield
        finally:
            load_config.cache_clear()
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


@pytest.fixture(scope="session")
def client(database):
    async def simulate_disconnect(scope, receive, send):
        if (b"x-test-disconnect", b"1") in scope.get("headers", []):

            async def interrupt(message):
                if message["type"] == "http.response.start":
                    await send(message)
                # End the ASGI call without the body after the transaction commits.

            await app(scope, receive, interrupt)
        else:
            await app(scope, receive, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(simulate_disconnect, log_level="critical")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", trust_env=False
            ) as http:
                yield http
        finally:
            server.should_exit = True
            thread.join(timeout=5)
