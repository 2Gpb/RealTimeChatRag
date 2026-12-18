from urllib.request import urlopen

import psycopg

from src.core.config import load_config
from src.core.database import connect_agent, connect_domain


def main() -> None:
    config = load_config().runtime
    errors = []
    for name, connect in {
        "Agent PostgreSQL": connect_agent,
        "Domain PostgreSQL": connect_domain,
    }.items():
        try:
            with connect() as connection:
                connection.execute("SELECT 1")
            print(f"{name}: OK")
        except psycopg.Error as error:
            errors.append(f"{name}: {error}")

    for name, url in {
        "Qdrant": f"{config.qdrant.url}/readyz",
        "Domain API": f"{config.domain_url}/health",
        "Agent API": f"{config.agent_url}/health",
    }.items():
        try:
            with urlopen(url, timeout=config.timeout) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
            print(f"{name}: OK")
        except (OSError, RuntimeError) as error:
            errors.append(f"{name}: {error}")

    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
