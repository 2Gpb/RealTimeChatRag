import re
import sys
from contextlib import closing

from qdrant_client import QdrantClient, models

from src.core.config import load_config
from src.core.embeddings import get_embedding_model
from src.rag.schemas import SearchHit, SearchResult


def terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{3,}", text.casefold()))


def rank(query: str, hits: list[SearchHit], limit: int) -> list[SearchHit]:
    cfg = load_config().retrieval
    words = terms(query)
    if words and cfg.lexical_weight:
        for hit in hits:
            overlap = words & terms(f"{hit.title} {hit.text}")
            hit.score += cfg.lexical_weight * len(overlap) / len(words)
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return [hit for hit in hits if hit.score >= cfg.min_score][:limit]


def search_knowledge(query: str, top_k: int | None = None) -> SearchResult:
    config = load_config()
    limit = config.retrieval.top_k if top_k is None else top_k
    if not query.strip() or limit < 1:
        raise ValueError("Expected a query and a positive top_k")
    vector = next(get_embedding_model().query_embed(query))
    with closing(
        QdrantClient(url=config.runtime.qdrant.url, trust_env=False)
    ) as client:
        points = client.query_points(
            collection_name=config.retrieval.collection,
            query=vector.tolist(),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="scope", match=models.MatchValue(value="public")
                    ),
                    models.FieldCondition(
                        key="status", match=models.MatchValue(value="current")
                    ),
                ]
            ),
            limit=2 * limit,
        ).points

    result = SearchResult(hits=[], filtered_ids=[])
    hits = [SearchHit(**point.payload, score=point.score) for point in points]
    for hit in rank(query, hits, limit):
        if hit.source_kind != "manual" or hit.tenant_id is not None:
            result.filtered_ids.append(hit.document_id)
        else:
            result.hits.append(hit)
    return result


if __name__ == "__main__":
    print(search_knowledge(" ".join(sys.argv[1:])).model_dump_json(indent=2))
