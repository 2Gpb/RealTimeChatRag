import os

import psycopg
from psycopg.rows import dict_row

from src.core.config import load_config


def connect_domain():
    config = load_config().runtime
    return psycopg.connect(
        **config.domain_db,
        password=os.environ["DOMAIN_DB_PASSWORD"],
        connect_timeout=config.timeout,
        row_factory=dict_row,
    )


def connect_agent():
    config = load_config().runtime
    return psycopg.connect(
        **config.postgres,
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=config.timeout,
        row_factory=dict_row,
    )


async def connect_agent_async():
    config = load_config().runtime
    return await psycopg.AsyncConnection.connect(
        **config.postgres,
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=config.timeout,
        row_factory=dict_row,
        autocommit=True,
    )
