import os
import secrets
from pathlib import Path


def main() -> None:
    path = Path(".env")
    existing = path.read_text() if path.exists() else ""
    keys = {line.partition("=")[0].strip() for line in existing.splitlines()}
    additions = []
    separate = bool(existing)
    for line in Path(".env.example").read_text().splitlines():
        if not line.strip():
            separate = True
            continue
        key, sep, value = line.partition("=")
        if sep and key not in keys:
            if separate and (existing or additions):
                additions.append("\n")
            separate = False
            if key.endswith(("_PASSWORD", "_TOKEN")):
                value = secrets.token_hex(24)
            additions.append(f"{key}={value}\n")

    if additions:
        with os.fdopen(
            os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600), "a"
        ) as file:
            if existing and not existing.endswith("\n"):
                file.write("\n")
            file.writelines(additions)


if __name__ == "__main__":
    main()
