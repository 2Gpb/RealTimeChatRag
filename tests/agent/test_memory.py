import json

from src.agent import llm, repository
from src.memory import repository as memory
from src.memory import retrieval


def test_recall_after_restart(post, monkeypatch):
    context = []

    async def generate(messages, schemas, emit):
        context.append(json.loads(messages[-1]["content"])["memories"])
        return llm.Completion(choices=[{"message": {"content": "OK"}}])

    monkeypatch.setattr(llm, "generate", generate)
    memory.save("alice", "client_os", "Linux")
    repository.initialize()
    retrieval.initialize()
    assert post("Для какой ОС я просила инструкции?", room="second").status_code == 200
    assert context[-1] == {"client_os": "Linux"}

    # Reproduce lagging cleanup: both the prior and the deleted vectors remain.
    monkeypatch.setattr(retrieval, "discard", lambda memory_id: None)
    memory.save("alice", "client_os", "macOS")
    assert post("Моя ОС?", room="third").status_code == 200
    assert context[-1] == {"client_os": "macOS"}
    assert memory.delete("alice", "client_os")["deleted"]
    assert len(retrieval.search("alice", "ОС")) == 2
    assert post("Моя ОС?", room="fourth").status_code == 200
    assert context[-1] == {}


def test_owner_filter_and_database_check(agent_db, monkeypatch):
    memory.save("boris", "private_note", "PRIVATE-BORIS")
    ids = retrieval.search("boris", "Заметка")
    assert ids and not retrieval.search("anton", "Заметка")
    assert not memory.delete("anton", "private_note")["deleted"]
    monkeypatch.setattr(retrieval, "search", lambda user, question: ids)
    assert memory.recall("anton", "Заметка") == []
    assert memory.recall("boris", "Заметка")[0]["value"] == "PRIVATE-BORIS"
    assert memory.delete("boris", "private_note")["deleted"]


def test_memory_tools(post, monkeypatch):
    fact = {"memory_key": "answer_style", "value": "Кратко"}
    results = []

    async def generate(messages, schemas, emit):
        if messages[-1]["role"] == "tool":
            results.extend(
                json.loads(m["content"]) for m in messages if m["role"] == "tool"
            )
            return llm.Completion(choices=[{"message": {"content": "OK"}}])
        actions = [
            ("save_memory", dict(fact, user_id="alice")),
            ("save_memory", fact),
            ("get_memories", {}),
            ("delete_memory", {"memory_key": "answer_style"}),
        ]
        calls = [
            {
                "id": str(i),
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            for i, (name, args) in enumerate(actions)
        ]
        return llm.Completion(choices=[{"message": {"tool_calls": calls}}])

    monkeypatch.setattr(llm, "generate", generate)
    assert post("Запомни, покажи и забудь стиль", user="olga").status_code == 200
    assert results[0] == {"error": "invalid_arguments"}
    assert results[1]["saved"]
    assert results[2] == {"memories": [fact]}
    assert results[3]["deleted"]
    assert not memory.get_memories("olga")
    assert not retrieval.search("olga", "Стиль")
