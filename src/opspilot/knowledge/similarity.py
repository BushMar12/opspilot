from dataclasses import dataclass
from math import fsum, hypot

from opspilot.knowledge.embeddings import EmbeddedChunk, EmbeddingModel, validate_vector

def cosine_similarity(a: list[float], b: list[float]) -> float:
    validate_vector(a, len(b))
    validate_vector(b, len(b))

    norm_a = hypot(*a)
    norm_b = hypot(*b)

    score = fsum((x/norm_a) * (y/norm_b) for x, y in zip(a, b, strict=True))

    return max(-1, min(1.0, score))

@dataclass(frozen=True)
class SearchResult:
    embedded_chunk: EmbeddedChunk
    score: float

def rank_chunks(query: str, chunks: list[EmbeddedChunk], model: EmbeddingModel, *, top_k: int=3) -> list[SearchResult]:
    if not query.strip():
        raise ValueError("Query cannot be empty")

    if top_k <= 0:
        raise ValueError("top_k must be positive")

    if not chunks:
        return []

    for item in chunks:
        if item.model_key != model.model_key:
            raise ValueError("Incompatible embedding model")
        
        validate_vector(item.vector, model.dimensions)

    query_vectors = model.embed([query])

    if len(query_vectors) != 1:
        raise ValueError("Expected one query embedding")

    query_vector = query_vectors[0]

    validate_vector(query_vector, model.dimensions)

    results = [SearchResult(embedded_chunk=item, score=cosine_similarity(query_vector, item.vector)) for item in chunks]

    results.sort(key=lambda result: (-result.score, result.embedded_chunk.chunk.chunk_id))

    return results[:top_k]
