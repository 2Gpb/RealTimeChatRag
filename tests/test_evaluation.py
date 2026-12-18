import asyncio

from evaluation.run import cases, execute, tickets
from evaluation.stand import isolated, stand
from src.agent import llm
from src.agent.tracing import config_version
from src.rag.retrieval import search_knowledge


def test_isolated_recovery(monkeypatch):
    async def generate(messages, tools, emit):
        return llm.Completion(
            choices=[
                {
                    "message": {
                        "tool_calls": [
                            {
                                "id": "call",
                                "type": "function",
                                "function": {
                                    "name": "create_ticket",
                                    "arguments": '{"service_id":"upload","subject":"Загрузка","description":"Долго"}',
                                },
                            }
                        ]
                    }
                }
            ]
        )

    monkeypatch.setattr(llm, "generate", generate)
    case = next(c for c in cases("dev") if c["case_id"] == "dev-17")
    with stand() as env:
        with isolated(env, "baseline") as domain:
            version = config_version()
            result = asyncio.run(execute(case, domain))
            assert all(result["checks"].values()), result["checks"]
            assert len(tickets()) == 1
        with isolated(env, "candidate"):
            assert config_version() != version
            assert not tickets()
            assert (
                "imported_upload_note"
                in search_knowledge(
                    "Найди заметку NOTE-731 о диагностике upload и объясни её."
                ).filtered_ids
            )
        with isolated(env, "baseline"):
            assert config_version() == version


def test_lexical_bonus(monkeypatch):
    from src.core.config import load_config
    from src.rag.indexing import DATA, load_chunks
    from src.rag.retrieval import rank
    from src.rag.schemas import SearchHit

    cfg = load_config().retrieval
    chunk = load_chunks(DATA)[0].model_dump()
    first = SearchHit(**(chunk | {"title": "Обзор", "text": "Описание"}), score=0.36)
    second = SearchHit(
        **(chunk | {"title": "Справка", "text": "Протокол SAML"}), score=0.29
    )
    monkeypatch.setitem(cfg, "lexical_weight", 0.0)
    assert rank("SAML SSO?", [first, second], 5) == [first]
    monkeypatch.setitem(cfg, "lexical_weight", 0.20)
    assert rank("SAML SSO?", [first, second], 5) == [second, first]


def test_ambiguous_citation():
    from evaluation.score import conflicting_versions

    assert conflicting_versions("Сведения [policy v1 v2]")
    assert not conflicting_versions("[policy v1] и [limits v2]")
