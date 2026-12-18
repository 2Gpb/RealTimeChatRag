import argparse
import json
import os
from uuid import uuid4

import httpx

from src.core.config import load_config


def events(response):
    event = None
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            yield event, json.loads(line[5:])


def ask(client, dialog, question):
    with client.stream(
        "POST", f"/dialogs/{dialog}/stream", json={"message": question}
    ) as response:
        response.raise_for_status()
        for event, data in events(response):
            if event == "started":
                print(f"[{data['request_id']}]")
            elif event == "tool_call":
                print(f"[{data['name']}]")
            elif event == "token":
                print(data["text"], end="", flush=True)
            elif event == "error":
                raise RuntimeError(data["detail"])
            elif event == "completed":
                print()
                if data["proposal"]:
                    print("Отправить обращение командой /confirm")
                    return data["proposal"]["proposal_id"]
                return None
    raise RuntimeError("Поток прерван")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--user", default="alice", choices=["alice", "anton", "olga", "boris"]
    )
    parser.add_argument("--dialog", default=uuid4().hex)
    args = parser.parse_args()
    cfg = load_config()
    token = os.environ[f"{args.user.upper()}_TOKEN"]
    dialog = args.dialog
    proposal = None
    print(f"{args.user} / {dialog}   /new  /confirm  /memories  /exit")
    with httpx.Client(
        base_url=cfg.runtime.agent_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=cfg.agent.request_timeout + 5,
        trust_env=False,
    ) as client:
        while True:
            try:
                line = input("> ").strip()
                if not line:
                    continue
                if line == "/exit":
                    break
                if line == "/new":
                    dialog, proposal = uuid4().hex, None
                    print(dialog)
                elif line == "/memories":
                    print(client.get("/memories").raise_for_status().json())
                elif line == "/confirm":
                    if not proposal:
                        print("Нет подготовленного обращения")
                        continue
                    response = client.post(
                        f"/dialogs/{dialog}/proposals/{proposal}/confirm",
                        headers={"Idempotency-Key": proposal},
                    )
                    print(response.raise_for_status().json())
                    proposal = None
                else:
                    proposal = ask(client, dialog, line) or proposal
            except (EOFError, KeyboardInterrupt):
                print()
                break
            except (httpx.HTTPError, RuntimeError) as error:
                print(f"\nОшибка: {error}")


if __name__ == "__main__":
    main()
