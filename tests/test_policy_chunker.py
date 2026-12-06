import hashlib

import pytest

from opspilot.knowledge.chunker import chunk_document

from opspilot.knowledge.models import PolicyDocument, PolicyMetadata


def make_document(content: str) -> PolicyDocument:

    return PolicyDocument(
        metadata=PolicyMetadata(
            document_id="POL-001",
            title="Refund Policy",
            version="1.0",
            category="refund",
            effective_from="2026-01-01",
            status="active",
            source_path="refund_policy.md",
        ),
        content=content,
        content_hash=hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest(),
    )

def test_preserves_sections():

    doc = make_document(
        "# Policy\n\n"
        "## Returns\n"
        "Thirty days.\n\n"
        "## Approval\n"
        "Manager required."
    )

    chunks = chunk_document(doc)

    assert [c.section for c in chunks] == ["Returns", "Approval"]
    assert [c.content for c in chunks] == ["Thirty days.", "Manager required."]

def test_preserves_metadata_and_offsets():

    doc = make_document(
        "# Policy\n\n## Returns\nThirty  days.\n"
    )

    chunk = chunk_document(doc)[0]

    assert chunk.metadata == doc.metadata

    assert chunk.source_hash == doc.content_hash

    assert doc.content[chunk.start_char:chunk.end_char] == chunk.content

    assert chunk.embedding_text == "Refund Policy\nReturns\n\nThirty  days."

def test_long_section_overlap():

    doc = make_document(
        "## Returns\none two three four five six seven"
    )

    chunks = chunk_document(doc, max_words=4, overlap_words=1)

    assert [c.content for c in chunks] == ["one two three four", "four five six seven"]

    assert all(c.word_count <= 4 for c in chunks)

def test_fixed_strategy():

    doc = make_document("one two three four five")

    chunks = chunk_document(doc, max_words=2, overlap_words=0, strategy="fixed")

    assert [c.content for c in chunks] == ["one two", "three four", "five"]

def test_ids_are_deterministic_and_config_aware():

    doc = make_document("## Returns\none two three four five")

    first = chunk_document(doc, max_words=3, overlap_words=1)

    second = chunk_document(doc, max_words=3, overlap_words=1)

    changed = chunk_document(doc, max_words=4, overlap_words=1)

    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]

    assert len({c.chunk_id for c in first}) == len(first)

    assert first[0].chunk_id != changed[0].chunk_id

    edited = make_document(doc.content + " six")

    assert first[0].chunk_id != chunk_document(edited, max_words=3, overlap_words=1)[0].chunk_id

def test_preserves_preamble_and_skips_empty_sections():

    doc = make_document("# Policy\nIntro text.\n## Empty\n\n## Returns\nThirty days.")

    chunks = chunk_document(doc)

    assert [c.section for c in chunks] == ["Overview", "Returns"]

    assert chunks[0].content == "Intro text."


def test_rejects_empty_body():

    doc = make_document("# Policy\n## Empty\n\n")

    with pytest.raises(ValueError, match="no chunkable text"):
        chunk_document(doc)


def test_rejects_invalid_overlap():

    doc = make_document("words")

    with pytest.raises(ValueError, match="overlap_words"):
        chunk_document(doc, max_words=4, overlap_words=4)