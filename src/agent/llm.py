import os
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from src.agent.schemas import AgentError
from src.core.config import load_config


class Function(BaseModel):
    name: str
    arguments: str


class Call(BaseModel):
    id: str
    type: Literal["function"]
    function: Function


class Message(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str | None = None
    tool_calls: list[Call] | None = None
    reasoning_content: str | None = None


class Choice(BaseModel):
    message: Message
    finish_reason: str | None = None


class Completion(BaseModel):
    choices: list[Choice] = Field(min_length=1)
    usage: dict | None = None


async def generate(messages: list, tools: list) -> Completion:
    key = os.getenv("LLM_API_KEY")
    if not key:
        raise AgentError("missing_llm_key", 503)
    cfg = load_config()
    payload = {
        "model": cfg.llm.model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": cfg.llm.temperature,
        "max_tokens": cfg.llm.max_tokens,
        "thinking": {"type": "disabled"},
    }
    url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
    async with httpx.AsyncClient(timeout=cfg.agent.request_timeout) as client:
        response = await client.post(
            url, headers={"Authorization": f"Bearer {key}"}, json=payload
        )
    if response.is_error:
        raise AgentError(f"llm_http_{response.status_code}")
    return Completion.model_validate_json(response.content)
