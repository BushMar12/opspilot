from datetime import date
from math import isfinite

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from opspilot.db.tables import PolicyChunkRow, PolicyDocumentRow
from opspilot.knowledge.models import PolicyMetadata
from opspilot.knowledge.retrieval import RetrievedChunk

class PostgresRetrievalRepository:
    def __init__(self, session: Session) -> None:
        self._session = session
    
    def search(self, query_vector: list[float], *, model_key: str, as_of: date, top_k: int, category: str | None = None) -> list[RetrievedChunk]:
        C = PolicyChunkRow
        D = PolicyDocumentRow

        distance = C.embedding.cosine_distance(query_vector)

        statement = (
            select(
                C.chunk_id,
                C.section,
                C.chunk_index,
                C.start_char,
                C.end_char,
                C.source_hash,
                C.content,

                D.document_id,
                D.version,
                D.title,
                D.category,
                D.effective_from,
                D.status,
                D.source_path,

                distance.label("distance")
            ).select_from(C).join(D, and_(C.document_id == D.document_id, C.version == D.version))
        ).where(D.status == "active", D.effective_from <= as_of, C.model_key == model_key, C.source_hash == D.content_hash)

        if category is not None:
            statement = statement.where(D.category == category)
        
        statement = statement.order_by(distance, C.chunk_id).limit(top_k)
        rows = self._session.execute(statement).all()
        results: list[RetrievedChunk] = []

        for row in rows:
            if row.distance is None or not isfinite(row.distance):
                raise RuntimeError("Invalid stored vector distance")
            
            similarity = max(-1.0, min(1.0, 1.0 - float(row.distance)))

            metadata = PolicyMetadata(
                document_id = row.document_id,
                version = row.version,
                title = row.title,
                category = row.category,
                effective_from = row.effective_from,
                status = row.status,
                source_path = row.source_path
            )

            results.append(RetrievedChunk(
                chunk_id=row.chunk_id,
                metadata=metadata,
                section=row.section,
                chunk_index=row.chunk_index,
                start_char=row.start_char,
                end_char=row.end_char,
                source_hash=row.source_hash,
                content=row.content,
                score=similarity
            ))
        
        return results