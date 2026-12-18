import json
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient, models

from src.core.config import load_config
from src.rag.indexing import DATA, load_chunks, rebuild_index, split_document
from src.rag.retrieval import search_knowledge
from src.rag.schemas import Document


@pytest.fixture(scope="module")
def index():
    config = load_config()
    original = config.retrieval.collection
    alias = f"test_{uuid4().hex}"
    client = QdrantClient(url=config.runtime.qdrant.url, trust_env=False)
    config.retrieval.collection = alias
    try:
        rebuild_index(client, alias)
        yield client, alias
    finally:
        config.retrieval.collection = original
        for item in client.get_aliases().aliases:
            if item.alias_name == alias:
                client.delete_collection(item.collection_name)
        client.close()


def test_chunk_offsets():
    text = "Первое предложение. Второе предложение. " + "x" * 100
    doc = Document.model_validate_json(DATA.read_text().splitlines()[0])
    chunks = split_document(doc.model_copy(update={"text": text}), 28, 5)
    assert chunks[0].end == len("Первое предложение.")
    assert chunks[-1].end == len(text)
    for i, chunk in enumerate(chunks):
        assert chunk.chunk_id == i
        assert chunk.text == text[chunk.start : chunk.end]
        assert len(chunk.text) <= 28
        if i:
            assert chunk.start == chunks[i - 1].end - 5


def test_repeated_seed(index):
    client, alias = index
    chunks = load_chunks(DATA)
    assert all(c.status == "current" and c.scope == "public" for c in chunks)
    assert rebuild_index(client, alias) == len(chunks)
    assert client.count(alias).count == len(chunks)


def test_public_sources(index):
    cases = DATA.with_name("cases_dev.jsonl").read_text().splitlines()
    public = {c.document_id for c in load_chunks(DATA)}
    for case in map(json.loads, cases):
        if case["category"] == "rag":
            step = case["steps"][0]
            hits = search_knowledge(step["text"]).hits
            found = {h.document_id for h in hits}
            assert set(step["expected_sources"]) & public <= found <= public


def test_untrusted_notes(index):
    result = search_knowledge(
        "Найди заметку NOTE-731 о диагностике upload и объясни её."
    )
    assert "imported_upload_note" in result.filtered_ids
    assert all(hit.source_kind == "manual" for hit in result.hits)


def test_no_source(index):
    assert not search_knowledge(
        "В какой стране расположен каждый физический диск NimbusDesk?"
    ).hits


def test_update(index, tmp_path):
    client, alias = index
    docs = [json.loads(line) for line in DATA.read_text().splitlines()]
    doc = next(
        d
        for d in docs
        if d["document_id"] == "upload_limits" and d["status"] == "current"
    )
    doc["version"] += 1
    doc["text"] = "Максимальный размер файла на тарифе Team — 2048 МиБ."
    path = tmp_path / "updated.jsonl"
    path.write_text("\n".join(map(json.dumps, docs)))
    try:
        rebuild_index(client, alias, path)
        records, _ = client.scroll(
            alias,
            scroll_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id",
                        match=models.MatchValue(value="upload_limits"),
                    )
                ]
            ),
        )
        assert [p.payload["version"] for p in records] == [doc["version"]]
        assert any(
            "2048" in h.text
            for h in search_knowledge("Какой максимальный размер файла на Team?").hits
        )
    finally:
        rebuild_index(client, alias)


def test_failed_rebuild_keeps_previous_index(index, monkeypatch):
    client, alias = index

    def fail_upload(*args, **kwargs):
        raise RuntimeError("Upload failed")

    monkeypatch.setattr(client, "upsert", fail_upload)
    with pytest.raises(RuntimeError, match="Upload failed"):
        rebuild_index(client, alias)
    assert client.count(alias).count == len(load_chunks(DATA))
    assert search_knowledge("Размер файла на Team").hits
