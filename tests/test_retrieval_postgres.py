import hashlib 
import os

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import text

from opspilot.db.database import SessionLocal
from opspilot.db.tables import PolicyDocumentRow, PolicyChunkRow

from opspilot.repositories.retrieval import PostgresRetrievalRepository

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="PostgreSQL integration tests are opt-in")

def make_vector(x, y):
    return [x, y, *([0.0] * 382)]

def test_postgres_retrieval():
    suffix = uuid4().hex[:12]
    category = f"retrieval-test-{suffix}"
    model_key = f"test-model-{suffix}"
    query_vector = make_vector(1.0, 0.0)

    with SessionLocal() as session:
        database_name = session.scalar(text("SELECT current_database()"))

        if database_name != "opspilot_vector_test":
            raise RuntimeError("Integration tests require opspilot_vector_test")

        def add_policy(name, vector, *, status="active", effective_from=date(2026, 1, 1), embedding_model=None, policy_category=None, version="1.0", stale=False):
            document_id = f"TEST-{suffix}-{name}"
            content = f"Evidence for {name}."
            content_hash = hashlib.sha256(
                content.encode("utf-8")
            ).hexdigest()

            document = PolicyDocumentRow(
                document_id=document_id,
                version=version,
                title=name,
                category=policy_category or category,
                effective_from=effective_from,
                status=status,
                source_path="test.md",
                content=content,
                content_hash=content_hash,
            )

            session.add(document)
            session.flush()

            chunk_id = "CHK-" + hashlib.sha256(f"{document_id}:{version}".encode()).hexdigest()

            chunk = PolicyChunkRow(
                chunk_id=chunk_id,
                document_id=document_id,
                version=version,
                source_hash="0" * 64 if stale else content_hash,
                section="Test section",
                chunk_index=0,
                start_char=0,
                end_char=len(content),
                content=content,
                word_count=len(content.split()),
                model_key=embedding_model or model_key,
                embedding_text_hash=hashlib.sha256(f"{name}\nTest section\n\n{content}".encode("utf-8")).hexdigest(),
                embedding=vector,
            )

            session.add(chunk)

            return chunk_id
        # Eligible candidates.
        best_id = add_policy("best", make_vector(0.8, 0.6), version="2.0")
        second_id = add_policy("second", make_vector(0.6, 0.8))

        # Ineligible candidates have higher
        # similarity than both eligible candidates.

        add_policy("best", query_vector, status="archived", version="1.0")
        add_policy("draft", query_vector, status="draft")
        add_policy("future", query_vector, effective_from=date(2030, 1, 1))
        add_policy("wrong-model", query_vector, embedding_model="incompatible-model")
        add_policy("wrong-category", query_vector, policy_category="other-category")
        add_policy("stale", query_vector, stale=True)

        session.flush()

        repository = PostgresRetrievalRepository(session=session)

        results = repository.search(query_vector=query_vector, model_key=model_key, as_of=date(2026, 12, 6), top_k=20, category=category)

        assert [hit.chunk_id for hit in results] == [best_id, second_id]
        assert results[0].metadata.version == "2.0"
        assert results[0].score == pytest.approx(0.8, abs=1e-6)
        assert results[1].score == pytest.approx(0.6, abs=1e-6)

        limited = repository.search(query_vector=query_vector, model_key=model_key, as_of=date(2026, 12, 6), top_k=1, category=category)

        assert len(limited) == 1
        assert limited[0].chunk_id == best_id

        session.rollback()