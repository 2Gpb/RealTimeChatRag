from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from fastembed import TextEmbedding

from src.core.config import load_config


def download(url: str, target: Path, checksum: str) -> None:
    with NamedTemporaryFile(dir=target.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            with urlopen(url, timeout=120) as response:
                copyfileobj(response, file)
            file.seek(0)
            if file_digest(file, "sha256").hexdigest() != checksum:
                raise ValueError(f"Checksum mismatch: {target.name}")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


@lru_cache
def get_embedding_model() -> TextEmbedding:
    config = load_config()
    model = config.embedding
    directory = Path(config.runtime.embedding_cache) / model.revision
    directory.mkdir(parents=True, exist_ok=True)
    base = f"https://huggingface.co/{model.repository}/resolve/{model.revision}"
    for name, checksum in model.files.items():
        target = directory / name
        if not target.is_file():
            download(f"{base}/{name}", target, checksum)
    return TextEmbedding(model.name, specific_model_path=str(directory), threads=2)
