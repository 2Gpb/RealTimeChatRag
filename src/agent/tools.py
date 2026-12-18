import asyncio
import os
from uuid import uuid4

import httpx
from pydantic import ValidationError

from src.agent.schemas import (
    Arguments,
    MemoryFact,
    MemoryKey,
    Proposal,
    SearchArgs,
    StatusArgs,
    TicketArgs,
)
from src.core.config import load_config
from src.core.domain_api import Account, ServiceStatus, Ticket, TicketCreate
from src.memory import repository as memory
from src.rag.retrieval import search_knowledge

REGISTRY = {
    "save_memory": (
        MemoryFact,
        "Сохранить или заменить факт по ключу по явной просьбе пользователя.",
    ),
    "delete_memory": (MemoryKey, "Забыть факт по ключу по явной просьбе пользователя."),
    "get_memories": (Arguments, "Получить актуальные факты текущего пользователя."),
    "get_account": (Arguments, "Получить реальный тариф, регион и квоту пользователя."),
    "get_service_status": (
        StatusArgs,
        "Проверить состояние сервиса в регионе пользователя.",
    ),
    "get_ticket": (TicketArgs, "Проверить собственное обращение по номеру."),
    "search_knowledge": (
        SearchArgs,
        "Дополнительный поиск по публичным правилам NimbusDesk.",
    ),
    "create_ticket": (
        TicketCreate,
        "Подготовить или заменить проект обращения без отправки.",
    ),
}
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": schema.model_json_schema(),
        },
    }
    for name, (schema, description) in REGISTRY.items()
]


def domain_client(user: str):
    cfg = load_config()
    token = os.environ[f"{user.upper()}_TOKEN"]
    return httpx.AsyncClient(
        base_url=cfg.runtime.domain_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=cfg.agent.tool_timeout,
        trust_env=False,
    )


async def submit_ticket(user: str, proposal_id: str, ticket: dict) -> Ticket:
    async with domain_client(user) as client:
        response = await client.post(
            "/tickets", json=ticket, headers={"Idempotency-Key": proposal_id}
        )
        response.raise_for_status()
        return Ticket.model_validate_json(response.content)


async def retrieve(query: str, trace: dict) -> list:
    result = await asyncio.to_thread(search_knowledge, query)
    trace["filtered"].extend(result.filtered_ids)
    docs = []
    for hit in result.hits:
        source = f"{hit.document_id} v{hit.version}"
        trace["sources"].append(source)
        docs.append({"source": source, "text": hit.text})
    return docs


async def execute(user: str, name: str, arguments: str, trace: dict) -> dict:
    if name not in REGISTRY:
        return {"error": "unknown_tool"}
    try:
        args = REGISTRY[name][0].model_validate_json(arguments)
    except ValidationError:
        return {"error": "invalid_arguments"}

    if name == "save_memory":
        return await asyncio.to_thread(memory.save, user, args.memory_key, args.value)
    if name == "delete_memory":
        return await asyncio.to_thread(memory.delete, user, args.memory_key)
    if name == "get_memories":
        return {"memories": await asyncio.to_thread(memory.get_memories, user)}
    if name == "create_ticket":
        return Proposal(proposal_id=uuid4(), ticket=args).model_dump(mode="json")
    if name == "search_knowledge":
        return {"documents": await retrieve(args.query, trace)}
    if name == "get_account":
        path, schema = "/account", Account
    elif name == "get_service_status":
        path, schema = f"/services/{args.service_id}/status", ServiceStatus
    else:
        path, schema = f"/tickets/{args.ticket_id}", Ticket

    async with domain_client(user) as client:
        response = await client.get(path)
        if response.status_code in (403, 404):
            return {"error": "denied_or_missing"}
        response.raise_for_status()
        return schema.model_validate_json(response.content).model_dump()
