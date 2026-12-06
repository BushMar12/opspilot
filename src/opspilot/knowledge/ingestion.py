import hashlib

from dataclasses import dataclass
from typing import Literal, Protocol

from opspilot.knowledge.models import PolicyChunk, PolicyDocument, PolicyMetadata
from opspilot.knowledge.chunker import chunk_document
from opspilot.knowledge.embeddings import EmbeddedChunk, EmbeddingModel, embed_chunks

DocumentKey = tuple[str, str]

ChunkSignatures = dict[str, tuple[str, str, str]]

IngestionAction = Literal["inserted", "rebuilt", "metadata_updated", "skipped"]

@dataclass(frozen=True)
class StoredDocumentState:
    metadata: PolicyMetadata
    content_hash: str
    signatures: ChunkSignatures

@dataclass(frozen=True)
class IngestionResult:
    document_id: str
    version: str
    action: IngestionAction
    chunk_count: int
    embeddings_generated: int

###
# StoredDocumentState represents the information required to decide 
# whether a stored document needs updating. It deliberately does not 
# contain all of its embedding vectors.

# IngestionResult represents the outcome of processing one document.

# For example:

# IngestionResult(
#     document_id="POL-001",
#     version="1.0",
#     action="skipped",
#     chunk_count=6,
#     embeddings_generated=0,
# )

def embedding_text_hash(chunk: PolicyChunk) -> str:
    return hashlib.sha256(chunk.embedding_text.encode("utf-8")).hexdigest()

def build_signatures(chunks: list[PolicyChunk], model_key: str) -> ChunkSignatures:
    return {
        chunk.chunk_id: (
            chunk.source_hash,
            model_key,
            embedding_text_hash(chunk)
        )
        for chunk in chunks
    }

class KnowledgeRepository(Protocol):
    def get_state(self, key: DocumentKey) -> StoredDocumentState | None:
        ...

    def active_keys(self) -> set[DocumentKey]:
        ...
    
    def save(self, document: PolicyDocument, embedded: list[EmbeddedChunk] | None) -> None:
        ...
    
def decide_action(document: PolicyDocument, expected: ChunkSignatures, existing: StoredDocumentState | None) -> IngestionAction:
    if existing is None:
        return "inserted"
    if document.content_hash != existing.content_hash:
        return "rebuilt"
    if expected != existing.signatures:
        return "rebuilt"
    if document.metadata != existing.metadata:
        return "metadata_updated"
    
    return "skipped"

class IngestionService:
    def __init__(self, repository = KnowledgeRepository, model = EmbeddingModel, *, max_words: int = 120, overlap_words: int = 20) -> None:
        self._repository = repository
        self._model = model
        self._max_words = max_words
        self._overlap_words = overlap_words

    def ingest(self, documents: list[PolicyDocument]) -> list[IngestionResult]:
        if not documents:
            raise ValueError("Manifest contains no documents")
        keys = [(doc.metadata.document_id, doc.metadata.version) for doc in documents]

        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate document versions")

        missing_active = (self._repository.active_keys() - set(keys))

        if missing_active:
            raise ValueError(f"Active policies missing from manifest: {sorted(missing_active)}")

        active_ids = [
            doc.metadata.document_id for doc in documents if doc.metadata.status == "active"
        ]       

        if len(active_ids) != len(set(active_ids)):
            raise ValueError("Multiple active versions of one policy")

        # Prepare all documents before writing
        prepared = [
            (
                document,
                chunk_document(document, max_words=self._max_words, overlap_words=self._overlap_words)
            )
            for document in documents
        ] 
         
        # Process archived/draft versions first
        prepared.sort(key=lambda item: (item[0].metadata.status == "active"))

        return [self._ingest_document(document, chunks) for document, chunks in prepared]

    def _ingest_document(self, document: PolicyDocument, chunks: list[PolicyChunk]) -> IngestionResult:
        metadata = document.metadata
        key = (metadata.document_id, metadata.version)
        expected = build_signatures(chunks, self._model.model_key)

        existing = self._repository.get_state(key)
        action = decide_action(document, expected, existing)

        generated = 0

        if action in ("inserted", "rebuilt"):
            embedded = embed_chunks(chunks, self._model)
            self._repository.save(document, embedded)
            generated = len(embedded)
        
        elif action == "metadata_updated":
            self._repository.save(document, embedded=None)
        
        return IngestionResult(
            document_id=metadata.document_id,
            version=metadata.version,
            action=action,
            chunk_count=len(chunks),
            embeddings_generated=generated
        )