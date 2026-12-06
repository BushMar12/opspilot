import hashlib

from dataclasses import replace

import pytest

from opspilot.knowledge.models import PolicyDocument, PolicyMetadata
from opspilot.knowledge.ingestion import IngestionService, StoredDocumentState, build_signatures


class FakeEmbeddingModel:
    dimensions = 2

    def __init__(self, model_key="fake-model-v1"):
        self.model_key = model_key
        self.embedded_text_count = 0

    def embed(self, texts):

        self.embedded_text_count += len(texts)

        return [[1.0, 0.0] for _ in texts]

class InMemoryKnowledgeRepository:
    def __init__(self):
        self.states = {}
        self.save_calls = 0

    def get_state(self, key):
        return self.states.get(key)

    def active_keys(self):
        return {key for key, state in self.states.items() if state.metadata.status == "active"}

    def save(self, document, embedded):
        metadata = document.metadata
        key = (metadata.document_id, metadata.version)

        if embedded is None:
            signatures = self.states[key].signatures
        else:
            signatures = build_signatures([item.chunk for item in embedded], embedded[0].model_key)

        self.states[key] = StoredDocumentState(metadata=metadata, content_hash=document.content_hash, signatures=signatures)

        self.save_calls += 1

def make_document(
    *,
    title="Refund Policy",
    version="1.0",
    status="active",
    category="refund",
    content=(
        "# Policy\n\n"
        "## Returns\n"
        "Customers may return products within thirty days.\n\n"
        "## Approval\n"
        "High-value refunds require management approval."
    ),
):
    return PolicyDocument(
        metadata=PolicyMetadata(
            document_id="POL-001",
            title=title,
            version=version,
            category=category,
            effective_from="2026-01-01",
            status=status,
            source_path="refund_policy.md",
        ),
        content=content,
        content_hash=hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest(),
    )

def test_first_ingestion_and_repeat():
    repository = InMemoryKnowledgeRepository()

    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    document = make_document()

    first = service.ingest([document])[0]

    assert first.action == "inserted"
    assert first.chunk_count == 2
    assert first.embeddings_generated == 2

    assert model.embedded_text_count == 2
    assert repository.save_calls == 1

    second = service.ingest([document])[0]

    assert second.action == "skipped"
    assert second.embeddings_generated == 0

    assert model.embedded_text_count == 2
    assert repository.save_calls == 1  

def test_metadata_only_update():

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository, model)

    service.ingest([make_document()])

    updated = make_document(category="returns")

    result = service.ingest([updated])[0]

    assert result.action == "metadata_updated"
    assert result.embeddings_generated == 0
    assert model.embedded_text_count == 2

    assert repository.save_calls == 2

    stored = repository.states[
        ("POL-001", "1.0")
    ]

    assert stored.metadata.category == "returns"

@pytest.mark.parametrize("change", ["title", "body", "model", "chunking"])
def test_rebuild_when_input_changes(change):

    repository = InMemoryKnowledgeRepository()

    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    document = make_document()

    service.ingest([document])

    if change == "title":
        document = make_document(title="Updated Refund Policy")

    elif change == "body":
        document = make_document(content="## Returns\nThe return window is forty-five days.")

    elif change == "model":
        model = FakeEmbeddingModel(model_key="fake-model-v2")
        service = IngestionService(repository=repository, model=model)

    elif change == "chunking":
        service = IngestionService(repository=repository, model=model, max_words=4, overlap_words=1)

    result = service.ingest([document])[0]

    assert result.action == "rebuilt"

    assert result.embeddings_generated == result.chunk_count

    assert repository.save_calls == 2

    state = repository.states[("POL-001", "1.0")]

    assert len(state.signatures) == result.chunk_count

@pytest.mark.parametrize("corruption", ["missing", "extra"])
def test_rebuilds_inconsistent_chunk_collection(corruption):

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    document = make_document()

    service.ingest([document])

    key = ("POL-001", "1.0")

    state = repository.states[key]

    expected = dict(state.signatures)

    modified = dict(expected)

    if corruption == "missing":
        modified.pop(next(iter(modified)))

    else:
        modified["CHK-STALE"] = ("old-source", "old-model", "old-input")

    repository.states[key] = replace(state, signatures=modified)

    result = service.ingest([document])[0]

    assert result.action == "rebuilt"

    assert repository.states[key].signatures == expected

def test_rejects_missing_active_policy():

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    service.ingest([make_document()])

    with pytest.raises(ValueError, match="Active policies missing"):
        service.ingest([make_document(version="2.0")])

    assert repository.save_calls == 1

def test_archives_old_version_and_preserves_history():

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    service.ingest([make_document()])

    old = make_document(version="1.0", status="archived")

    new = make_document(version="2.0", status="active")

    results = service.ingest([old, new])

    actions = {result.version: result.action for result in results}

    assert actions == {"1.0": "metadata_updated", "2.0": "inserted"}

    assert repository.active_keys() == {("POL-001", "2.0")}

    assert len(repository.states) == 2

    # Archived version can be omitted without deletion.
    result = service.ingest([new])[0]

    assert result.action == "skipped"
    assert len(repository.states) == 2

def test_rejects_multiple_active_versions():

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    with pytest.raises(ValueError, match="Multiple active versions"):
        service.ingest([make_document(version="1.0"), make_document(version="2.0")])

    assert repository.save_calls == 0
    assert model.embedded_text_count == 0

def test_embedding_failure_preserves_existing_state():

    class BrokenEmbeddingModel(FakeEmbeddingModel):
        def embed(self, texts):
            raise RuntimeError("Embedding model unavailable")

    repository = InMemoryKnowledgeRepository()

    service = IngestionService(repository=repository, model=FakeEmbeddingModel())

    service.ingest([make_document()])

    key = ("POL-001", "1.0")

    original = repository.states[key]

    broken_service = IngestionService(repository=repository, model=BrokenEmbeddingModel())

    with pytest.raises(RuntimeError, match="Embedding model unavailable"):
        broken_service.ingest([make_document(title="Updated Policy")])

    assert repository.states[key] == original
    assert repository.save_calls == 1   

def test_rejects_empty_and_duplicate_manifests():

    repository = InMemoryKnowledgeRepository()
    model = FakeEmbeddingModel()

    service = IngestionService(repository=repository, model=model)

    with pytest.raises(ValueError, match="Manifest contains no documents"):
        service.ingest([])

    document = make_document()

    with pytest.raises(ValueError, match="Duplicate document versions"):
        service.ingest([document, document])

    assert repository.save_calls == 0
    assert model.embedded_text_count == 0