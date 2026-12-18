import json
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


async def generate(messages: list, tools: list, emit) -> Completion:
    key = os.getenv("LLM_API_KEY")
    if not key:
        raise AgentError("missing_llm_key", 503)
    cfg = load_config()
    payload = {
        "model": cfg.llm.model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": cfg.llm.temperature,
        "max_tokens": cfg.llm.max_tokens,
        "thinking": {"type": "disabled"},
    }
    url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
    async with (
        httpx.AsyncClient(timeout=cfg.agent.request_timeout) as client,
        client.stream(
            "POST", url, headers={"Authorization": f"Bearer {key}"}, json=payload
        ) as response,
    ):
        if response.is_error:
            raise AgentError(f"llm_http_{response.status_code}")
        return await read_completion(response.aiter_lines(), emit)


async def read_completion(lines, emit) -> Completion:
    calls = {}
    chunks = []
    reasoning = []
    usage = finish = None
    async for line in lines:
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        if not data:
            continue
        try:
            part = json.loads(data)
        except ValueError as exc:
            raise AgentError("invalid_response") from exc
        if part.get("error"):
            raise AgentError("llm_stream_error")
        if part.get("usage"):
            usage = part["usage"]
        if not part.get("choices"):
            continue
        choice = part["choices"][0]
        finish = choice.get("finish_reason") or finish
        delta = choice.get("delta") or {}
        if text := delta.get("content"):
            chunks.append(text)
            await emit("token", text=text)
        if thought := delta.get("reasoning_content"):
            reasoning.append(thought)
        for fragment in delta.get("tool_calls") or []:
            call = calls.setdefault(
                fragment["index"],
                {
                    "id": "",
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                },
            )
            if fragment.get("id"):
                call["id"] = fragment["id"]
            function = fragment.get("function") or {}
            for key in ("name", "arguments"):
                call["function"][key] += function.get(key) or ""

    if finish not in ("stop", "tool_calls") or (finish == "tool_calls" and not calls):
        raise AgentError("incomplete_response")
    if any(not c["id"] or not c["function"]["name"] for c in calls.values()):
        raise AgentError("invalid_response")
    message = Message(
        content="".join(chunks) or None,
        reasoning_content="".join(reasoning) or None,
        tool_calls=[calls[i] for i in sorted(calls)] or None,
    )
    return Completion(
        choices=[Choice(message=message, finish_reason=finish)], usage=usage
    )
