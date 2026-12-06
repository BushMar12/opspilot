from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from opspilot.db.tables import PolicyDocumentRow, PolicyChunkRow
from opspilot.knowledge.models import PolicyDocument, PolicyMetadata
from opspilot.knowledge.embeddings import EmbeddedChunk
from opspilot.knowledge.ingestion import DocumentKey, StoredDocumentState, embedding_text_hash

class PostgresKnowledgeRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_state(self, key: DocumentKey) -> StoredDocumentState | None:
        with self._session_factory() as session:
            row = session.get(PolicyDocumentRow, key)

            if row is None: 
                return None
            
            metadata = PolicyMetadata(
                document_id=row.document_id,
                title=row.title,
                version=row.version,
                category=row.category,
                effective_from=row.effective_from,
                status=row.status,
                source_path=row.source_path
            )

            statement = select(
                PolicyChunkRow.chunk_id,
                PolicyChunkRow.source_hash,
                PolicyChunkRow.model_key,
                PolicyChunkRow.embedding_text_hash
            ).where(
                PolicyChunkRow.document_id == key[0],
                PolicyChunkRow.version == key[1],
            )

            rows = session.execute(statement).all()
            signatures = {chunk_id: (source_hash,model_key, input_hash) for (chunk_id, source_hash, model_key, input_hash) in rows}

            return StoredDocumentState(
                metadata=metadata, content_hash=row.content_hash, signatures=signatures
            )
    
    def active_keys(self) -> set[DocumentKey]:
        with self._session_factory() as session:
            statement = select(
                PolicyDocumentRow.document_id,
                PolicyDocumentRow.version
            ).where(PolicyDocumentRow.status == "active")

            rows = session.execute(statement).all()

            return {(document_id, version) for document_id, version in rows}

    def save(self, document: PolicyDocument, embedded: list[EmbeddedChunk]) -> None:
        metadata = document.metadata
        key = (metadata.document_id, metadata.version)
        fields = {
            **metadata.model_dump(),
            "content": document.content,
            "content_hash": document.content_hash
        }

        if embedded is not None:
            if not embedded:
                raise ValueError("Cannot persist an empty chunk collection")
            
            for item in embedded:
                chunk = item.chunk
                if chunk.metadata != metadata or chunk.source_hash != document.content_hash:
                    raise ValueError("Chunk does not match its source document")
        
        with self._session_factory.begin() as session:
            row = session.get(PolicyDocumentRow, key)

            if row is None:
                if embedded is None:
                    raise ValueError("Cannot update missing content")

                row = PolicyDocumentRow(**fields)

                session.add(row)
            else:
                for field, value in fields.items():
                    setattr(row, field, value)
            
            session.flush()

            if embedded is None:
                return
            
            statement = delete(
                PolicyChunkRow
            ).where(
                PolicyChunkRow.document_id == key[0],
                PolicyChunkRow.version == key[1]
            )

            session.execute(statement)

            for item in embedded:

                chunk = item.chunk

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
                    embedding_text_hash=embedding_text_hash(
                        chunk
                    ),
                    embedding=item.vector,
                )

                session.add(chunk_row)

            session.flush()