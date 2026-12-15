from datetime import date, datetime, timezone
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from opspilot.knowledge.models import PolicyMetadata
from opspilot.knowledge.embeddings import EmbeddingModel, validate_vector

class KnowledgeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    top_k: int = Field(default=3, ge=1, le=10)
    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)] | None = None

class RetrievedChunk(BaseModel):
    chunk_id: str
    metadata: PolicyMetadata
    section: str
    chunk_index: int

    start_char: int
    end_char: int

    source_hash: str
    content: str

    score: float = Field(ge=-1.0, le=1.0)

class KnowledgeSearchResponse(BaseModel):
    query: str
    as_of: date
    model_key: str
    results: list[RetrievedChunk]

class RetrievalRepository(Protocol):
    def search(self, query_vector: list[float], *, model_key: str, as_of: date, top_k: int, category: str | None = None) -> list[RetrievedChunk]:
        ...
class RetrievalService:
    def __init__(self, repository: RetrievalRepository, model: EmbeddingModel) -> None:
        self._repository = repository
        self._model = model

    def search(self, request: KnowledgeSearchRequest, *, as_of: date | None = None) -> KnowledgeSearchResponse:
        search_date = (as_of if as_of is not None else datetime.now(timezone.utc).date())

        query_vectors = self._model.embed([request.query])

        if len(query_vectors) != 1:
            raise ValueError("Expected exactly one query embedding")

        query_vector = query_vectors[0]

        validate_vector(query_vector, self._model.dimensions)
        results = self._repository.search(
            query_vector=query_vector,
            model_key=self._model.model_key,
            as_of=search_date,
            top_k=request.top_k,
            category=request.category
        )

        return KnowledgeSearchResponse(
            query=request.query,
            as_of=search_date,
            model_key=self._model.model_key,
            results=results
        )
