import os
from functools import lru_cache
from threading import Lock

from hydra import compose, initialize
from omegaconf import DictConfig

_lock = Lock()


@lru_cache
def load_config() -> DictConfig:
    runtime = os.getenv("RUNTIME", "local")
    retrieval = os.getenv("RETRIEVAL", "baseline")
    with _lock, initialize(version_base=None, config_path="../../conf"):
        return compose(
            config_name="config",
            overrides=[f"runtime={runtime}", f"retrieval={retrieval}"],
        )
