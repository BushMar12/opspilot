import hashlib

from dataclasses import replace

import pytest

from opspilot.knowledge.models import PolicyDocument, PolicyMetadata
from opspilot.knowledge.chunker import chunk_document

from opspilot.knowledge.embeddings import embed_chunks, validate_vector

from opspilot.knowledge.similarity import cosine_similarity, rank_chunks


class FakeEmbeddingModel:

    model_key = "fake-model-v1"
    dimensions = 2

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] if "approval" in text.lower() else [0.0, 1.0] for text in texts]

def make_chunks():

    content = (
        "# Company Policy\n\n"
        "## Approval\n"
        "High-value refunds require approval.\n\n"
        "## Delivery\n"
        "Investigate missing packages."
    )

    document = PolicyDocument(
        metadata=PolicyMetadata(
            document_id="POL-TEST",
            title="Company Policy",
            version="1.0",
            category="general",
            effective_from="2026-01-01",
            status="active",
            source_path="test_policy.md",
        ),
        content=content,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )

    return chunk_document(document)

def test_cosine_similarity():

    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert cosine_similarity([1.0, 0.0], [3.0, 4.0]) == pytest.approx(0.6)

def test_rejects_invalid_vectors():

    invalid_vectors = [[0.0, 0.0], [float("nan"), 1.0], [float("inf"), 1.0], [1.0]]

    for vector in invalid_vectors:
        with pytest.raises(ValueError):
            validate_vector(vector, dimensions=2)

    with pytest.raises(ValueError):
        cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0])

def test_embed_chunks_preserves_identity():

    chunks = make_chunks()

    model = FakeEmbeddingModel()

    embedded = embed_chunks(chunks, model)

    assert len(embedded) == len(chunks)

    for original, result in zip(chunks, embedded, strict=True):

        assert result.chunk == original
        assert result.model_key == model.model_key
        assert len(result.vector) == 2

def test_rank_chunks():

    model = FakeEmbeddingModel()

    embedded = embed_chunks(make_chunks(), model)

    results = rank_chunks(query="Management approval", chunks=embedded, model=model, top_k=2)

    assert len(results) == 2

    assert results[0].embedded_chunk.chunk.section == "Approval"

    assert results[0].score == pytest.approx(1.0)

    assert results[1].embedded_chunk.chunk.section == "Delivery"

    assert results[1].score == pytest.approx(0.0)

def test_rejects_incompatible_model():

    model = FakeEmbeddingModel()

    embedded = embed_chunks(make_chunks(), model)

    incompatible = replace(embedded[0], model_key="different-model")

    with pytest.raises(ValueError, match="Incompatible embedding model"):
        rank_chunks(query="Approval", chunks=[incompatible], model=model)

def test_rejects_embedding_count_mismatch():

    class BrokenEmbeddingModel(FakeEmbeddingModel):
        def embed(self, texts: list[str]) -> list[list[float]]:
            return []

    with pytest.raises(ValueError, match="Embedding count"):
        embed_chunks(make_chunks(), BrokenEmbeddingModel())

def test_empty_chunk_collection():

    model = FakeEmbeddingModel()

    assert embed_chunks([], model) == []

    assert rank_chunks(query="Approval", chunks=[], model=model) == []


def test_rejects_invalid_query():

    model = FakeEmbeddingModel()

    with pytest.raises(ValueError, match="Query cannot be empty"):
        rank_chunks(query="   ", chunks=[], model=model)

    with pytest.raises(ValueError, match="top_k must be positive"):
        rank_chunks(query="Approval", chunks=[], model=model, top_k=0)