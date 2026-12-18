import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx

from evaluation.stand import isolated, serve, stand
from src.agent.main import app
from src.agent.tracing import config_version, elapsed
from src.core.config import load_config
from tools.chat import events
from tools.traces import summary

MIX = ["dev-01", "dev-03", "dev-04", "dev-07", "dev-09"] * 2


def measure(client, case, question):
    path = f"/dialogs/{uuid4().hex}/stream"
    row = {
        "case": case,
        "request_id": None,
        "status": "incomplete",
        "trace": {"ttft_ms": None},
    }
    start = perf_counter()
    try:
        with client.stream("POST", path, json={"message": question}) as response:
            response.raise_for_status()
            for event, data in events(response):
                row["request_id"] = data["request_id"]
                if (
                    event == "token"
                    and data["text"].strip()
                    and row["trace"]["ttft_ms"] is None
                ):
                    row["trace"]["ttft_ms"] = elapsed(start)
                elif event == "completed":
                    row["status"] = "completed"
                elif event == "error":
                    row["status"] = data["detail"]
    except httpx.HTTPError as error:
        row["status"] = type(error).__name__
    row["trace"]["duration_ms"] = elapsed(start)
    return row


def run(output):
    if not os.getenv("LLM_API_KEY"):
        raise SystemExit("Missing LLM_API_KEY")
    questions = {
        c["case_id"]: c["steps"][0]["text"]
        for c in map(json.loads, Path("data/cases_dev.jsonl").read_text().splitlines())
        if c["case_id"] in MIX
    }
    output.mkdir(parents=True, exist_ok=False)
    with (
        stand() as env,
        isolated(env, "baseline"),
        serve(app) as port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            timeout=load_config().agent.request_timeout + 5,
            headers={"Authorization": "Bearer " + os.environ["ALICE_TOKEN"]},
        ) as client,
        (output / "requests.jsonl").open("x") as file,
    ):
        result = {
            "variant": "baseline",
            "config_version": config_version(),
            "model": load_config().llm.model,
            "questions": questions,
            "levels": {},
        }
        for level in (1, 4, 8):

            def request(i, level=level):
                case = MIX[max(i - 1, 0)]
                row = measure(client, case, questions[case])
                return {"concurrency": level, "index": i, "warmup": i == 0, **row}

            warmup = request(0)
            print(json.dumps(warmup), file=file, flush=True)
            print(level, "warmup", warmup["status"], flush=True)
            with ThreadPoolExecutor(max_workers=level) as pool:
                rows = []
                for row in pool.map(request, range(1, 11)):
                    rows.append(row)
                    print(json.dumps(row), file=file, flush=True)
                    print(level, row["index"], row["status"], flush=True)
            result["levels"][level] = summary(rows)
            (output / "summary.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
