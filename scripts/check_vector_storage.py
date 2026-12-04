import hashlib

from importlib.util import source_hash
from math import isclose
from pathlib import Path

from sqlalchemy import select, text

from opspilot.db.database import SessionLocal

from opspilot.db.tables import PolicyDocumentRow, PolicyChunkRow
from opspilot.knowledge.loader import PolicyDocumentLoader

from opspilot.knowledge.chunker import chunk_document
from opspilot.knowledge.embeddings import LocalEmbeddingModel, embed_chunks


TEST_DATABASE = "opspilot_vector_test"

def main() -> None:
    with SessionLocal() as session:
        database_name = session.scalar(text("SELECT current_database()"))
        if database_name != TEST_DATABASE:
            raise RuntimeError(f"Expected database {TEST_DATABASE}, connected to {database_name}")
    
    project_root = Path(__file__).resolve().parents[1]
    policy_directory = project_root / "knowledge" / "policies"

    loader = PolicyDocumentLoader(directory=policy_directory)
    documents = loader.load()
    document = documents[0]

    metadata = document.metadata

    chunks = chunk_document(document)
    model = LocalEmbeddingModel()

    embedded_chunks = embed_chunks(chunks, model)

    # Store the document and all its chunks within one database transaction.
    with SessionLocal.begin() as session:
        document_key = (
            metadata.document_id,
            metadata.version
        )

        existing = session.get(PolicyDocumentRow, document_key)

        if existing is not None:
            raise RuntimeError("Test document already exists")

        document_row = PolicyDocumentRow(
            document_id=metadata.document_id,
            version=metadata.version,
            title=metadata.title,
            category=metadata.category,
            effective_from=metadata.effective_from,
            status=metadata.status,
            source_path=metadata.source_path,
            content=document.content,
            content_hash=document.content_hash
        )

        session.add(document_row)
        session.flush()

        for item in embedded_chunks:
            chunk = item.chunk
            embedding_text_hash = hashlib.sha256(chunk.embedding_text.encode("utf-8")).hexdigest()

            chunk_row = PolicyChunkRow(
                chunk_id=chunk.chunk_id,
                document_id=metadata.document_id,
                version=metadata.version,
                source_hash=chunk.source_hash,
                section=chunk.section,
                chunk_index=chunk.chunk_index,
                start_char=chunk.start_char,
                end_char=chunk.end_char,
                content=chunk.content,
                word_count=chunk.word_count,
                model_key=item.model_key,
                embedding_text_hash=embedding_text_hash,
                embedding=item.vector,
            )

            session.add(chunk_row)
    
    print("Document and chunks committed.")

    # Open a NEW session to verify persistence.
    with SessionLocal() as session:
        statement = select(PolicyChunkRow).where(
            PolicyChunkRow.document_id == metadata.document_id,
            PolicyChunkRow.version == metadata.version,
        )

        stored_chunks = session.scalars(statement).all()

        assert len(stored_chunks) == len(chunks)

        original_chunks = {c.chunk_id: c for c in chunks}

        for row in stored_chunks:
            original = original_chunks[row.chunk_id]

            assert len(row.embedding) == 384
            assert row.content == original.content
            assert row.source_hash == original.source_hash
            assert row.model_key == model.model_key
        
        print(f"Stored chunks: {len(stored_chunks)}")

        print(f"Stored dimensions: {len(stored_chunks[0].embedding)}")

        print("Source content verified.")

        # Compare the first embedding against its persisted representation.
        first = embedded_chunks[0]
        distance = (PolicyChunkRow.embedding.cosine_distance(first.vector))

        self_distance = session.scalar(select(distance).where(PolicyChunkRow.chunk_id == first.chunk.chunk_id))

        assert self_distance is not None
        similarity = 1 - self_distance
        assert isclose(similarity, 1.0, abs_tol=1e-6)

        print(f"Self-similarity: {similarity:.6f}")

if __name__ == "__main__":
    main()