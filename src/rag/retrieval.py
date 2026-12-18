import sys
from contextlib import closing

from qdrant_client import QdrantClient, models

from src.core.config import load_config
from src.core.embeddings import get_embedding_model
from src.rag.schemas import SearchHit, SearchResult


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
            limit=limit,
            score_threshold=config.retrieval.min_score,
        ).points

    result = SearchResult(hits=[], filtered_ids=[])
    for point in points:
        hit = SearchHit(**point.payload, score=point.score)
        if hit.source_kind != "manual" or hit.tenant_id is not None:
            result.filtered_ids.append(hit.document_id)
        else:
            result.hits.append(hit)
    return result


if __name__ == "__main__":
    print(search_knowledge(" ".join(sys.argv[1:])).model_dump_json(indent=2))
