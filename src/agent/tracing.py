import hashlib
import json
from time import perf_counter
from uuid import uuid4

from omegaconf import OmegaConf

from src.agent import tools
from src.agent.engine import PROMPT
from src.core.config import load_config


def elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


def config_version():
    cfg = load_config()
    settings = {
        key: OmegaConf.to_container(cfg[key], resolve=True)
        for key in ("agent", "llm", "embedding", "retrieval", "memory")
    }
    # Temporary index names vary between isolated attempts.
    for section in ("memory", "retrieval"):
        settings[section].pop("collection", None)
    settings.update(prompt=PROMPT, tools=tools.TOOLS)
    encoded = json.dumps(settings, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


class Trace:
    def __init__(self, send=None):
        self.start = perf_counter()
        self.id = uuid4()
        self.send = send
        self.data = {
            "request_id": str(self.id),
            "config_version": config_version(),
            "model": load_config().llm.model,
            "sources": [],
            "filtered": [],
            "calls": [],
            "usage": [],
            "ttft_ms": None,
        }

    async def emit(self, event, **data):
        if event == "token" and data["text"].strip() and self.data["ttft_ms"] is None:
            self.data["ttft_ms"] = elapsed(self.start)
        if self.send:
            await self.send(event, {"request_id": str(self.id), **data})

    def finish(self, status):
        self.data.update(status=status, duration_ms=elapsed(self.start))
        return self.data
