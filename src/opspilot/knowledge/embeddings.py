from dataclasses import dataclass
from math import hypot, isfinite
from typing import Protocol

from opspilot.knowledge.models import PolicyChunk


class EmbeddingModel(Protocol):
    model_key: str
    dimensions: int

    def embed(self, texts: list[str]) -> list[list[float]]: 
        ...
    
@dataclass(frozen=True)
class EmbeddedChunk:
    chunk: PolicyChunk
    model_key: str
    vector: list[float]

def validate_vector(vector: list[float], dimensions: int) -> None:
    if dimensions <= 0 or len(vector) != dimensions:
        raise ValueError(f"Expected {dimensions} dimensions, received {len(vector)}")
    
    if not all(isfinite(x) for x in vector):
        raise ValueError("Embedding vector contains non-finite values")

    norm = hypot(*vector)

    if norm == 0 or not isfinite(norm):
        raise ValueError("Invalid embedding vector norm")

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "e9a7bebe3474e74e8193da1a05abb5b5291dcb6a"

class EmbeddingInputError(ValueError):
    pass

class LocalEmbeddingModel:
    model_key = f"{MODEL_ID}@{MODEL_REVISION}:12-normalized"

    dimensions = 384

    def __init__(self):
        from sentence_transformers import SentenceTransformer 

        self._model = SentenceTransformer(MODEL_ID, revision=MODEL_REVISION, device="cpu", trust_remote_code=False)

        actual_dimensions = self._model.get_sentence_embedding_dimension()

        if actual_dimensions != self.dimensions:
            raise ValueError("Unexpected embedding dimensionality")

        self.max_tokens = self._model.max_seq_length

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        for text in texts:
            if not text.strip():
                raise EmbeddingInputError("Cannot embed empty text")

            token_ids = self._model.tokenizer(text, add_special_tokens=True, truncation=False)["input_ids"]

            if len(token_ids) > self.max_tokens:
                raise EmbeddingInputError(f"Input contains {len(token_ids)} tokens; model limit is {self.max_tokens}")

        vectors = self._model.encode(texts, batch_size=128, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        result = vectors.tolist()

        for vector in result:
            validate_vector(vector, self.dimensions)

        return result

def embed_chunks(chunks: list[PolicyChunk], model: EmbeddingModel) -> list[EmbeddedChunk]:
    if not chunks:
        return []

    texts = [chunk.embedding_text for chunk in chunks]
    vectors = model.embed(texts)

    if len(vectors) != len(chunks):
        raise ValueError("Embedding count does not match chunk count")

    result: list[EmbeddedChunk] = []

    for chunk, vector in zip(chunks, vectors, strict=True):
        validate_vector(vector, model.dimensions)

        result.append(EmbeddedChunk(chunk=chunk, model_key=model.model_key, vector=vector))
    
    return result
