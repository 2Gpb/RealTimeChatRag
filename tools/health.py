import os
from urllib.request import urlopen

import psycopg
from hydra import compose, initialize


def main() -> None:
    with initialize(version_base=None, config_path="../conf"):
        config = compose(config_name="config").runtime

    errors = []
    try:
        with psycopg.connect(
            **config.postgres,
            password=os.environ["POSTGRES_PASSWORD"],
            connect_timeout=config.timeout,
        ) as connection:
            if connection.execute("SELECT 1").fetchone() != (1,):
                raise RuntimeError("Unexpected result from SELECT 1")
        print("PostgreSQL: OK")
    except (psycopg.Error, RuntimeError) as error:
        errors.append(f"PostgreSQL: {error}")

    try:
        with urlopen(f"{config.qdrant.url}/readyz", timeout=config.timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")
        print("Qdrant: OK")
    except (OSError, RuntimeError) as error:
        errors.append(f"Qdrant: {error}")

    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
