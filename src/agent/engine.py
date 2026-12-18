import asyncio
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

from src.agent import llm, tools
from src.agent.schemas import AgentError, Proposal
from src.core.config import load_config
from src.memory.repository import recall

PROMPT = (Path(__file__).resolve().parents[2] / "prompts/agent.txt").read_text()


async def run_agent(user: str, question: str, history: list, trace: dict, emit):
    started = perf_counter()
    cfg = load_config().agent
    docs = await tools.retrieve(question, trace)
    memories = await asyncio.to_thread(recall, user, question)
    trace["memory_ids"] = [str(fact["memory_id"]) for fact in memories]
    trace["retrieval_ms"] = round((perf_counter() - started) * 1000, 3)
    preferences = {fact["memory_key"]: fact["value"] for fact in memories}
    messages = [
        {"role": "system", "content": PROMPT},
        *history,
        {
            "role": "user",
            "content": json.dumps(
                {"question": question, "documents": docs, "memories": preferences},
                ensure_ascii=False,
            ),
        },
    ]
    replies = []
    repeats = Counter()
    for _ in range(cfg.max_steps):
        completion = await llm.generate(messages, tools.TOOLS, emit)
        trace["usage"].append(completion.usage)
        choice = completion.choices[0]
        message = choice.message
        if message.content:
            replies.append(message.content)
        if choice.finish_reason in ("length", "content_filter"):
            raise AgentError("incomplete_response")
        if not message.tool_calls:
            if not message.content or not message.content.strip():
                raise AgentError("empty_response")
            return "".join(replies), None

        messages.append(message.model_dump(exclude_none=True))
        for call in message.tool_calls:
            name, raw = call.function.name, call.function.arguments
            if len(trace["calls"]) >= cfg.max_tool_calls:
                raise AgentError("tool_limit", 409)
            try:
                signature = (name, json.dumps(json.loads(raw), sort_keys=True))
            except ValueError:
                signature = (name, raw)
            repeats[signature] += 1
            if repeats[signature] > cfg.max_repeated_calls:
                raise AgentError("repeat_limit", 409)

            await emit("tool_call", name=name)
            started = perf_counter()
            call_trace = {"name": name, "result": {"error": "interrupted"}}
            trace["calls"].append(call_trace)
            try:
                async with asyncio.timeout(cfg.tool_timeout):
                    result = await tools.execute(user, name, raw, trace)
                call_trace["result"] = result
            finally:
                call_trace["duration_ms"] = round((perf_counter() - started) * 1000, 3)
            if name == "create_ticket" and "error" not in result:
                proposal = Proposal.model_validate(result)
                text = (
                    f"Проект обращения ({proposal.ticket.service_id}): {proposal.ticket.subject}\n"
                    f"{proposal.ticket.description}\nДля отправки подтвердите проект отдельно."
                )
                await emit("token", text=text)
                return "".join(replies) + text, proposal
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
    raise AgentError("step_limit", 409)
