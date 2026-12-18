import logging
from contextlib import closing
from uuid import UUID

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException

from src.core.config import load_config
from src.core.embeddings import get_embedding_model


def client():
    return QdrantClient(url=load_config().runtime.qdrant.url, trust_env=False)


def initialize():
    cfg = load_config()
    with closing(client()) as db:
        if not db.collection_exists(cfg.memory.collection):
            db.create_collection(
                cfg.memory.collection,
                vectors_config=models.VectorParams(
                    size=cfg.embedding.dimension, distance=models.Distance.COSINE
                ),
            )


def store(user: str, memory_id: UUID, text: str):
    vector = next(get_embedding_model().embed([text]))
    point = models.PointStruct(
        id=str(memory_id), vector=vector.tolist(), payload={"user_id": user}
    )
    with closing(client()) as db:
        db.upsert(load_config().memory.collection, points=[point], wait=True)


def discard(memory_id: UUID):
    try:
        with closing(client()) as db:
            db.delete(
                load_config().memory.collection,
                points_selector=[str(memory_id)],
                wait=True,
            )
    except ApiException:
        logging.getLogger(__name__).warning(
            "Could not remove stale memory vector %s", memory_id
        )


def search(user: str, question: str) -> list[UUID]:
    cfg = load_config().memory
    vector = next(get_embedding_model().query_embed(question))
    with closing(client()) as db:
        points = db.query_points(
            collection_name=cfg.collection,
            query=vector.tolist(),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="user_id", match=models.MatchValue(value=user)
                    )
                ]
            ),
            limit=cfg.top_k,
            with_payload=False,
        ).points
    return [UUID(str(p.id)) for p in points]
