from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from opspilot.knowledge.models import PolicyMetadata

from opspilot.knowledge.retrieval import KnowledgeSearchRequest, KnowledgeSearchResponse

from opspilot.knowledge.generation import AnswerDraft, GenerationModel

from opspilot.knowledge.prompts import PROMPT_VERSION, SYSTEM_PROMPT, build_context

from opspilot.knowledge.retrieval import RetrievedChunk

class KnowledgeAnswerRequest(KnowledgeSearchRequest):
    top_k: int = Field(default=5, ge=1, le=10)

class VerifiedCitation(BaseModel):
    evidence_id: str
    chunk_id: str
    metadata: PolicyMetadata
    section: str
    source_hash: str
    quote: str
    quote_start_char: int
    quote_end_char: int
    score: float

class VerifiedClaim(BaseModel):
    text: str
    citations:  list[VerifiedCitation]

class KnowledgeAnswerResponse(BaseModel):
    query: str
    as_of: date
    status: Literal["answered", "abstained"]

    reason: Literal[
        "no_evidence",
        "insufficient_evidence",
        "invalid_citations",
        "model_refusal",
    ] | None = None

    answer: str
    claims: list[VerifiedClaim]
    retrieval_model_key: str
    generation_model_key: str | None = None
    generation_response_id: str | None = None
    prompt_version: str
    retrieved_chunk_ids: list[str]
    context_chunk_ids: list[str]

class KnowledgeRetriever(Protocol):
    def search(self, request: KnowledgeSearchRequest, *, as_of: date | None = None) -> KnowledgeSearchResponse:
        ...

class CitationValidationError(ValueError):
    pass

def validate_citations(draft: AnswerDraft, source_map: dict[str, RetrievedChunk]) -> list[VerifiedClaim]:
    if draft.status == "abstained":
        if draft.claims:
            raise CitationValidationError("Abstained draft must not contain claims")
        return []

    if not 1 <= len(draft.claims) <= 8:
        raise CitationValidationError("Invalid number of claims")

    verified: list[VerifiedClaim] = []

    for claim in draft.claims:
        if not claim.text.strip():
            raise CitationValidationError("Claim cannot be empty")

        if len(claim.text) > 1000:
            raise CitationValidationError("Claim exceeds length limit")

        if not 1 <= len(claim.evidence) <= 3:
            raise CitationValidationError("Claim requires supporting evidence")

        citations: list[VerifiedCitation] = []

        for reference in claim.evidence:

            source = source_map.get(reference.evidence_id)

            if source is None:
                raise CitationValidationError("Unknown evidence identifier")

            if not reference.quote.strip():
                raise CitationValidationError("Citation quote cannot be empty")

            position = source.content.find(reference.quote)

            if position < 0:
                raise CitationValidationError("Quote does not match source")

            if source.end_char - source.start_char != len(source.content):
                raise CitationValidationError("Invalid source offsets")

            quote_start = source.start_char + position

            quote_end = quote_start + len(reference.quote)

            citations.append(
                VerifiedCitation(
                    evidence_id=reference.evidence_id,
                    chunk_id=source.chunk_id,
                    metadata=source.metadata,
                    section=source.section,
                    source_hash=source.source_hash,
                    quote=reference.quote,
                    quote_start_char=quote_start,
                    quote_end_char=quote_end,
                    score=source.score,
                )
            )

        verified.append(
            VerifiedClaim(
                text=claim.text.strip(),
                citations=citations,
            )
        )

    return verified

ABSTENTION_MESSAGE = "The available policy evidence does not sufficiently support a reliable answer."

class RAGService:
    def __init__(self, retriever: KnowledgeRetriever, generator: GenerationModel) -> None:
        self._retriever = retriever
        self._generator = generator
    
    def answer(self, request: KnowledgeAnswerRequest) -> KnowledgeAnswerResponse:
        retrieval = self._retriever.search(request)

        payload, source_map = build_context(retrieval)
        response = KnowledgeAnswerResponse(
            query=retrieval.query,
            as_of=retrieval.as_of,
            status="abstained",
            reason="no_evidence",
            answer=ABSTENTION_MESSAGE,
            claims=[],
            retrieval_model_key=retrieval.model_key,
            prompt_version=PROMPT_VERSION,
            retrieved_chunk_ids=[item.chunk_id for item in retrieval.results],
            context_chunk_ids=[item.chunk_id for item in source_map.values()]
        )

        if not source_map:
            return response
        
        generated = self._generator.generate(instructions=SYSTEM_PROMPT, payload=payload)
        response.generation_model_key = generated.model_key
        response.generation_response_id = generated.response_id

        if generated.draft is None:
            response.reason = "model_refusal"
            response.answer = "The generation model declined to answer this request."
            return response
        
        try:
            claims = validate_citations(generated.draft, source_map)
        except CitationValidationError:
            response.reason = "invalid_citations"
            response.answer = "A reliable answer could not be produced from the supplied evidence."
            return response
        
        if generated.draft.status == "abstained":
            response.reason = "insufficient_evidence"
            return response
        
        response.status = "answered"
        response.reason = None
        response.claims = claims

        response.answer = "\n".join(claim.text for claim in claims)
        return response