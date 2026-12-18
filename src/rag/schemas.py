from pydantic import BaseModel, Field


class Document(BaseModel):
    document_id: str
    version: int
    title: str
    text: str = Field(min_length=1)
    scope: str
    status: str
    source_kind: str
    tenant_id: str | None


class Chunk(Document):
    chunk_id: int
    start: int
    end: int


class SearchHit(Chunk):
    score: float


class SearchResult(BaseModel):
    hits: list[SearchHit]
    filtered_ids: list[str]
