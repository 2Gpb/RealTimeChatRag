import re
from contextlib import closing
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from qdrant_client import QdrantClient, models

from src.core.config import load_config
from src.core.embeddings import get_embedding_model
from src.rag.schemas import Chunk, Document

DATA = Path(__file__).resolve().parents[2] / "data" / "knowledge.jsonl"


def split_document(doc: Document, size: int, overlap: int) -> list[Chunk]:
    if not 0 <= overlap < size:
        raise ValueError("Expected 0 <= overlap < chunk_size")
    chunks = []
    start = 0
    while start < len(doc.text):
        end = min(start + size, len(doc.text))
        if end < len(doc.text):
            window = doc.text[start:end]
            boundaries = [m.end() for m in re.finditer(r"[.!?](?=\s)|\n", window)]
            if boundaries and boundaries[-1] > max(size // 2, overlap):
                end = start + boundaries[-1]
        chunks.append(
            Chunk(
                **doc.model_dump(exclude={"text"}),
                text=doc.text[start:end],
                start=start,
                end=end,
                chunk_id=len(chunks),
            )
        )
        if end == len(doc.text):
            break
        start = end - overlap
    return chunks


def load_chunks(path: Path) -> list[Chunk]:
    cfg = load_config().retrieval
    chunks = []
    seen = set()
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        doc = Document.model_validate_json(line)
        if (
            doc.scope != "public"
            or doc.status != "current"
            or doc.tenant_id is not None
        ):
            continue
        if doc.document_id in seen:
            raise ValueError(f"Multiple current versions: {doc.document_id}")
        seen.add(doc.document_id)
        chunks.extend(split_document(doc, cfg.chunk_size, cfg.chunk_overlap))
    return chunks


def rebuild_index(client: QdrantClient, alias: str, path: Path = DATA) -> int:
    chunks = load_chunks(path)
    config = load_config().embedding
    texts = [f"{chunk.title}\n{chunk.text}" for chunk in chunks]
    vectors = (
        get_embedding_model().embed(texts, batch_size=config.batch_size)
        if texts
        else []
    )
    points = [
        models.PointStruct(
            id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"{chunk.document_id}:{chunk.version}:{chunk.chunk_id}",
                )
            ),
            vector=vector.tolist(),
            payload=chunk.model_dump(),
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]

    previous = next(
        (
            a.collection_name
            for a in client.get_aliases().aliases
            if a.alias_name == alias
        ),
        None,
    )
    collection = f"{alias}_{uuid4().hex}"
    client.create_collection(
        collection,
        vectors_config=models.VectorParams(
            size=config.dimension,
            distance=models.Distance.COSINE,
        ),
    )
    try:
        if points:
            client.upsert(collection, points=points, wait=True)
        if client.count(collection, exact=True).count != len(points):
            raise RuntimeError("Incomplete knowledge index")
    except Exception:
        client.delete_collection(collection)
        raise

    changes = []
    if previous:
        changes.append(
            models.DeleteAliasOperation(
                delete_alias=models.DeleteAlias(alias_name=alias)
            )
        )
    changes.append(
        models.CreateAliasOperation(
            create_alias=models.CreateAlias(
                collection_name=collection,
                alias_name=alias,
            )
        )
    )
    client.update_collection_aliases(changes)
    if previous and re.fullmatch(re.escape(alias) + r"_[0-9a-f]{32}", previous):
        client.delete_collection(previous)
    return len(points)


if __name__ == "__main__":
    config = load_config()
    with closing(
        QdrantClient(url=config.runtime.qdrant.url, trust_env=False)
    ) as client:
        count = rebuild_index(client, config.retrieval.collection)
        print(f"Indexed {count} chunks")
