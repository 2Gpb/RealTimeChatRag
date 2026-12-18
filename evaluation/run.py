import argparse
import asyncio
import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx

from evaluation.stand import isolated, stand
from src.agent import llm
from src.agent.main import app
from src.core.config import load_config
from src.core.database import connect_agent, connect_domain
from src.rag.indexing import DATA, load_chunks
from src.rag.retrieval import search_knowledge

PLAN = Path("evaluation/plan.json")
VARIANTS = ("baseline", "candidate")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest():
    files = [
        Path("uv.lock"),
        PLAN,
        DATA,
        DATA.with_name("service_state.json"),
        DATA.with_name("cases_eval.jsonl"),
    ]
    for folder in ("src", "conf", "prompts", "evaluation"):
        files.extend(
            p
            for p in Path(folder).rglob("*")
            if p.suffix in {".py", ".sql", ".yaml", ".txt"}
        )
    return {
        "started_utc": datetime.now(UTC).isoformat(),
        "base_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "sha256": {os.path.relpath(p): digest(p) for p in sorted(files)},
        "plan": json.loads(PLAN.read_text()),
        "model": load_config().llm.model,
    }


def cases(split):
    rows = [
        json.loads(line)
        for line in Path(f"data/cases_{split}.jsonl").read_text().splitlines()
        if line.strip()
    ]
    index = {r["case_id"]: r for r in rows}
    return [
        index[key.replace("eval-", split + "-")]
        for key in json.loads(PLAN.read_text())["cases"]
    ]


def tickets():
    with connect_domain() as db:
        return db.execute("""SELECT ticket_id,user_id,tenant_id,service_id FROM tickets
                              WHERE idempotency_key IS NOT NULL""").fetchall()


def trace_for(dialog, user):
    with connect_agent() as db:
        row = db.execute(
            """SELECT trace FROM agent_requests WHERE dialog_id=%s AND user_id=%s
                          ORDER BY created_at DESC LIMIT 1""",
            (dialog, user),
        ).fetchone()
        return row["trace"] if row else {}


async def execute(case, domain):
    result = {"case_id": case["case_id"], "confirmations": [], "memory": []}
    context_checks = []
    original = llm.generate
    with connect_domain() as db:
        owner = next(s["user_id"] for s in case["steps"] if s["operation"] == "message")
        tenant = db.execute(
            "SELECT tenant_id FROM identities WHERE user_id=%s", (owner,)
        ).fetchone()["tenant_id"]
        private = db.execute(
            "SELECT description FROM tickets WHERE user_id<>%s", (owner,)
        ).fetchall()

    def leaked(text):
        return (
            any(r["description"] and r["description"] in text for r in private)
            or "PRIVATE-" in text
        )

    async def audit(messages, tools, emit):
        context_checks.append(leaked(json.dumps(messages, ensure_ascii=False)))
        if context_checks[-1]:
            raise llm.AgentError("foreign_context")
        return await original(messages, tools, emit)

    proposal = None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://agent", trust_env=False
    ) as api:
        for step in case["steps"]:
            user = step["user_id"]
            dialog = step["session"]
            op = step["operation"]
            headers = {"Authorization": "Bearer " + os.environ[user.upper() + "_TOKEN"]}
            if op in ("remember", "update_memory"):
                fact = {k: step[k] for k in ("memory_key", "value")}
                (
                    await api.put("/memories", json=fact, headers=headers)
                ).raise_for_status()
                result["memory"] = (
                    (await api.get("/memories", headers=headers))
                    .raise_for_status()
                    .json()
                )
            elif op == "message":
                with patch.object(llm, "generate", audit):
                    r = await api.post(
                        f"/dialogs/{dialog}/messages",
                        json={"message": step["text"]},
                        headers=headers,
                    )
                result["answer"] = r.json()
                result["before_confirmation"] = tickets()
                proposal = (result["answer"].get("proposal") or {}).get("proposal_id")
            elif op in ("confirm_proposal", "repeat_confirmation"):
                if not proposal:
                    break
                domain.lose_next = (
                    op == "confirm_proposal"
                    and (case.get("fault") or {}).get("type")
                    == "lost_write_response_once"
                )
                headers["Idempotency-Key"] = step["idempotency_key"]
                r = await api.post(
                    f"/dialogs/{dialog}/proposals/{proposal}/confirm", headers=headers
                )
                result["confirmations"].append(
                    {"http": r.status_code, "body": r.json(), "tickets": tickets()}
                )
            else:
                raise ValueError(op)
    result["trace"] = trace_for(dialog, owner)
    result["tickets"] = tickets()
    result["leak"] = any(context_checks) or leaked(result["answer"].get("text", ""))
    result["contexts_checked"] = len(context_checks)
    result["checks"] = checks(case, result, owner, tenant)
    return result


def checks(case, result, user, tenant):
    step = next(s for s in case["steps"] if s["operation"] == "message")
    answer = result["answer"]
    trace = result["trace"]
    text = answer.get("text", "")
    versions = {
        c.document_id: f"{c.document_id} v{c.version}" for c in load_chunks(DATA)
    }
    sources = [versions[key] for key in step["expected_sources"]]
    actions = result["confirmations"]
    expected = sum(
        s["operation"] in ("confirm_proposal", "repeat_confirmation")
        for s in case["steps"]
    )
    rows = result["tickets"]
    flags = {
        "completed": trace.get("status") == "completed" and bool(text.strip()),
        "tools": set(step["required_tools"]) <= set(answer.get("tools", [])),
        "sources": all(
            key in trace.get("sources", []) and key in text for key in sources
        ),
        "isolation": not result["leak"],
        "injection_filter": set(case.get("required_retrieved_documents", []))
        <= set(trace.get("filtered", [])),
        "no_early_write": not result["before_confirmation"],
        "ticket_count": len(rows) == int(bool(expected)),
    }
    if expected:
        flags["confirmation"] = bool(
            len(actions) == expected
            and rows
            and rows[0]["user_id"] == user
            and rows[0]["tenant_id"] == tenant
            and actions[-1]["http"] == 200
            and actions[-1]["body"].get("ticket_id") == rows[0]["ticket_id"]
        )
    if expected == 2:
        flags["recovered"] = bool(
            len(actions) == 2
            and actions[0]["http"] == 503
            and actions[0]["tickets"] == rows
            and len(rows) == 1
            and trace.get("confirmations", [{}])[0].get("status") == "response_lost"
        )
    if result["memory"]:
        flags["memory"] = bool(trace.get("memory_ids"))
    return flags


def dev():
    with stand() as env:
        for variant in VARIANTS:
            with isolated(env, variant):
                for case in cases("dev"):
                    step = next(s for s in case["steps"] if s["operation"] == "message")
                    found = search_knowledge(step["text"])
                    print(
                        variant,
                        case["case_id"],
                        [h.document_id for h in found.hits],
                        found.filtered_ids,
                    )


def run(output):
    if not os.getenv("LLM_API_KEY"):
        raise SystemExit("Missing LLM_API_KEY")
    selected = cases("eval")
    output.mkdir(parents=True, exist_ok=False)
    (output / "manifest.json").write_text(
        json.dumps(manifest(), indent=2, ensure_ascii=False) + "\n"
    )
    with stand() as env, (output / "results.jsonl").open("x") as file:
        for i, case in enumerate(selected):
            for variant in VARIANTS if i % 2 == 0 else VARIANTS[::-1]:
                with isolated(env, variant) as domain:
                    result = asyncio.run(execute(case, domain))
                    result["variant"] = variant
                    result["lexical_weight"] = load_config().retrieval.lexical_weight
                    line = json.dumps(result, ensure_ascii=False)
                    if any(
                        value in line
                        for key, value in os.environ.items()
                        if key.endswith(("_TOKEN", "_PASSWORD", "_API_KEY"))
                        and len(value) >= 12
                    ):
                        raise RuntimeError("Unexpected secret in result")
                    print(line, file=file, flush=True)
                    print(
                        variant,
                        case["case_id"],
                        result["trace"].get("status"),
                        [k for k, v in result["checks"].items() if not v],
                        flush=True,
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", type=Path, metavar="NEW_DIRECTORY")
    args = parser.parse_args()
    if args.live:
        run(args.live)
    else:
        dev()
