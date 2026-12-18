import json

import httpx

from src.agent import llm, tools
from src.core.database import connect_agent, connect_domain


def calls(*items):
    requests = [
        {
            "id": str(i),
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }
        for i, (name, args) in enumerate(items)
    ]
    return llm.Completion(choices=[{"message": {"tool_calls": requests}}])


def test_tool_loop(post, monkeypatch):
    seen = []

    async def generate(messages, schemas, emit):
        seen.append(messages.copy())
        if len(seen) == 1:
            return calls(
                ("get_account", {}),
                ("get_service_status", {"service_id": "upload"}),
                ("get_account", {"user_id": "boris"}),
                ("unknown", {}),
                ("get_ticket", {"ticket_id": "T200"}),
                ("search_knowledge", {"query": "Лимиты"}),
                ("get_ticket", {"ticket_id": "T100"}),
            )
        return llm.Completion(choices=[{"message": {"content": "Ответ"}}])

    monkeypatch.setattr(llm, "generate", generate)
    assert post(user="unknown").status_code == 401
    result = post("Мой тариф и статус загрузки").json()
    assert result["text"] == "Ответ"
    data = [json.loads(m["content"]) for m in seen[1] if m["role"] == "tool"]
    assert data[0]["plan"] == "Team"
    assert data[1]["status"] == "degraded"
    assert data[2:6] == [
        {"error": "invalid_arguments"},
        {"error": "unknown_tool"},
        {"error": "denied_or_missing"},
        {"documents": []},
    ]
    assert data[6]["user_id"] == "alice"
    with connect_agent() as db:
        trace = db.execute(
            "SELECT trace FROM agent_requests WHERE request_id=%s",
            (result["request_id"],),
        ).fetchone()["trace"]
    assert trace["filtered"] == ["filtered", "filtered"]
    assert "PRIVATE-BOREALIS" not in str(trace)
    post("Еще вопрос")
    assert seen[-1][1]["content"] == "Мой тариф и статус загрузки"
    post(user="boris")
    assert len(seen[-1]) == 2


def test_repeats(post, monkeypatch):
    async def generate(messages, schemas, emit):
        return calls(("get_account", {}))

    monkeypatch.setattr(llm, "generate", generate)
    response = post()
    assert response.status_code == 409
    assert response.json()["detail"] == "repeat_limit"


def test_confirmation(post, monkeypatch):
    async def generate(messages, schemas, emit):
        question = json.loads(messages[-1]["content"])["question"]
        if question == "да":
            return llm.Completion(
                choices=[{"message": {"content": "Подтвердите отдельно"}}]
            )
        return calls(
            (
                "create_ticket",
                {"service_id": "search", "subject": "Поиск", "description": question},
            )
        )

    def tickets():
        with connect_domain() as db:
            return db.execute(
                "SELECT ticket_id, description FROM tickets WHERE idempotency_key IN (%s,%s)",
                (old, new),
            ).fetchall()

    monkeypatch.setattr(llm, "generate", generate)
    old = post("Поиск не работает").json()["proposal"]["proposal_id"]
    new = post("Не найден файл").json()["proposal"]["proposal_id"]
    assert post("да").status_code == 200
    assert post(proposal=old).status_code == 409
    assert post(proposal=new, user="boris").status_code == 404
    assert post(proposal=new, room="other").status_code == 404
    assert not tickets()
    submit = tools.submit_ticket

    async def lose_response(*args):
        await submit(*args)
        raise httpx.ReadError("lost")

    monkeypatch.setattr(tools, "submit_ticket", lose_response)
    assert post(proposal=new).status_code == 503
    monkeypatch.setattr(tools, "submit_ticket", submit)
    assert post(proposal=new, key="other").status_code == 409
    ticket = post(proposal=new).json()
    assert post(proposal=new).json() == ticket
    with connect_agent() as db:
        trace = db.execute(
            "SELECT trace FROM proposals JOIN agent_requests USING (request_id) WHERE proposal_id=%s",
            (new,),
        ).fetchone()["trace"]
    assert [a["status"] for a in trace["confirmations"]] == [
        "response_lost",
        "completed",
        "completed",
    ]
    assert trace["confirmations"][1]["ticket_id"] == ticket["ticket_id"]
    assert tickets() == [
        {"ticket_id": ticket["ticket_id"], "description": "Не найден файл"}
    ]
