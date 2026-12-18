import asyncio
import json
import os
import socket
import time
from threading import Event, Thread
from uuid import uuid4

import httpx
import pytest
import uvicorn

from src.agent import engine, llm
from src.agent.main import app
from src.core.config import load_config
from src.core.database import connect_agent
from tools.chat import ask, events
from tools.traces import summary


@pytest.fixture(scope="module")
def server(agent_db):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                trust_env=False,
                headers={"Authorization": "Bearer " + os.environ["ALICE_TOKEN"]},
            ) as api:
                yield api
        finally:
            server.should_exit = True
            thread.join(5)


@pytest.fixture
def api(server, monkeypatch):
    async def retrieve(question, trace):
        return []

    monkeypatch.setattr(engine.tools, "retrieve", retrieve)
    monkeypatch.setattr(engine, "recall", lambda user, question: [])
    return server


def stored(request_id):
    with connect_agent() as db:
        return db.execute(
            """SELECT status, trace, (SELECT count(*) FROM messages WHERE request_id=r.request_id) AS n
               FROM agent_requests r WHERE request_id=%s""",
            (request_id,),
        ).fetchone()


def test_fragmented_calls_and_cli(api, monkeypatch, capsys):
    async def generate(messages, schemas, emit):
        async def lines():
            if messages[-1]["role"] == "user":
                deltas = [
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call",
                                "function": {
                                    "name": "get_service_status",
                                    "arguments": '{"service_',
                                },
                            }
                        ]
                    },
                    {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": 'id":"upload"}'}}
                        ]
                    },
                ]
                finish = "tool_calls"
            else:
                assert json.loads(messages[-1]["content"])["status"] == "degraded"
                deltas = [
                    {"reasoning_content": "private"},
                    {"content": "Раз"},
                    {"content": " два"},
                ]
                finish = "stop"
            for delta in deltas:
                yield "data: " + json.dumps({"choices": [{"delta": delta}]})
            yield "data: " + json.dumps(
                {"choices": [{"delta": {}, "finish_reason": finish}]}
            )
            yield 'data: {"choices":[],"usage":{"total_tokens":12}}'
            yield "data: [DONE]"

        return await llm.read_completion(lines(), emit)

    monkeypatch.setattr(llm, "generate", generate)
    assert "/dialogs/{dialog}/stream" in api.get("/openapi.json").json()["paths"]
    r = api.post("/dialogs/s/stream", json={"message": "Статус"})
    assert r.headers["content-type"].startswith("text/event-stream")
    items = list(events(r))
    assert [event for event, _ in items] == [
        "started",
        "tool_call",
        "token",
        "token",
        "completed",
    ]
    assert "private" not in r.text and "arguments" not in r.text
    request_id = items[0][1]["request_id"]
    assert all(data["request_id"] == request_id for _, data in items)
    row = stored(request_id)
    trace = row["trace"]
    assert row["n"] == 2 and row["status"] == "completed"
    assert 0 < trace["ttft_ms"] <= trace["duration_ms"]
    assert trace["config_version"] and len(trace["usage"]) == 2
    assert trace["calls"][0]["duration_ms"] > 0
    ask(api, "cli", "Статус")
    assert "Раз два" in capsys.readouterr().out


def test_timeout_without_text(api, monkeypatch):
    async def generate(messages, schemas, emit):
        await emit("token", text=" ")
        await asyncio.sleep(10)

    monkeypatch.setattr(llm, "generate", generate)
    monkeypatch.setitem(load_config().agent, "request_timeout", 0.4)
    items = list(events(api.post("/dialogs/slow/stream", json={"message": "Тест"})))
    event, data = items[-1]
    assert event == "error" and data["detail"] == "timeout"
    row = stored(data["request_id"])
    assert row["status"] == "timeout" and row["n"] == 0
    assert row["trace"]["ttft_ms"] is None
    assert summary([row])["error_rate"] == 1


def test_disconnect_and_parallel_dialogs(api, monkeypatch):
    cancelled = Event()

    async def generate(messages, schemas, emit):
        await emit("token", text="Фрагмент")
        if json.loads(messages[-1]["content"])["question"] == "Ожидание":
            try:
                await asyncio.sleep(15)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return llm.Completion(choices=[{"message": {"content": "Фрагмент"}}])

    monkeypatch.setattr(llm, "generate", generate)
    room = uuid4().hex
    path = f"/dialogs/{room}"
    body = {"message": "Другой запрос"}
    with api.stream("POST", path + "/stream", json={"message": "Ожидание"}) as response:
        chunks = events(response)
        request_id = next(chunks)[1]["request_id"]
        assert next(chunks)[0] == "token"
        assert api.post(path + "/messages", json=body).status_code == 409
        assert api.post(path + "/stream", json=body).status_code == 409
        assert api.post("/dialogs/other/stream", json=body).status_code == 200
    assert cancelled.wait(2)
    for _ in range(40):
        row = stored(request_id)
        if row["status"] == "cancelled":
            break
        time.sleep(0.025)
    assert row["n"] == 0 and row["status"] == "cancelled"
    assert api.post(path + "/messages", json=body).status_code == 200


def test_broken_provider_stream(api, monkeypatch):
    async def generate(messages, schemas, emit):
        async def lines():
            yield 'data: {"choices":[{"delta":{"content":"partial"}}]}'

        return await llm.read_completion(lines(), emit)

    monkeypatch.setattr(llm, "generate", generate)
    response = api.post("/dialogs/broken/stream", json={"message": "Тест"})
    items = list(events(response))
    assert [event for event, _ in items] == ["started", "token", "error"]
    assert items[-1][1]["detail"] == "incomplete_response"
    row = stored(items[-1][1]["request_id"])
    assert row["n"] == 0 and row["status"] == "incomplete_response"
