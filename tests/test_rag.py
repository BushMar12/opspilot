from datetime import date

import pytest
import json

from fastapi.testclient import TestClient

from opspilot.main import app
from opspilot.dependencies import get_rag_service
from opspilot.knowledge.models import PolicyMetadata
from opspilot.knowledge.retrieval import KnowledgeSearchResponse, RetrievedChunk
from opspilot.knowledge.generation import AnswerDraft, GeneratedClaim, EvidenceReference, GenerationResult, GenerationUnavailableError, GenerationOutputError
from opspilot.knowledge.prompts import build_context
from opspilot.knowledge.rag import KnowledgeAnswerRequest, RAGService

SOURCE_TEXT = "Refund requests exceeding AUD 500 require management approval before execution."

def make_hit() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id="CHK-test",
        metadata=PolicyMetadata(document_id="POL-002", title="Refund Approval Policy", version="1.0", category="approval", effective_from="2026-01-01", status="active", source_path="approval_policy.md"),
        section="High-value refunds",
        chunk_index=0, start_char=100, end_char=100 + len(SOURCE_TEXT), source_hash="a" * 64, content=SOURCE_TEXT, score=0.9)


class FakeRetriever:
    def __init__(self, results=None):
        self.results = [make_hit()] if results is None else results
        self.calls = []

    def search(self, request, *, as_of=None):
        self.calls.append(request)

        return KnowledgeSearchResponse(
            query=request.query,
            as_of=date(2026, 12, 16),
            model_key="fake-embedding-v1",
            results=self.results,
        )


class FakeGenerator:
    def __init__(self, draft, error=None):
        self.draft = draft
        self.error = error
        self.calls = []

    def generate(self, instructions, payload):
        self.calls.append((instructions, payload))

        if self.error is not None:
            raise self.error

        return GenerationResult(
            draft=self.draft,
            model_key="fake-llm-v1",
            response_id="resp-test",
        )


def make_draft(*, evidence_id="S1", quote=SOURCE_TEXT) -> AnswerDraft:
    return AnswerDraft(status="answered", claims=[GeneratedClaim(text="Refunds exceeding AUD 500 require management approval.", evidence=[EvidenceReference(evidence_id=evidence_id, quote=quote)])])

def test_successful_grounded_answer():
    retriever = FakeRetriever()
    generator = FakeGenerator(make_draft())
    service = RAGService(retriever, generator)
    response = service.answer(KnowledgeAnswerRequest(query="Does a refund require approval?"))

    assert response.status == "answered"
    assert response.reason is None

    assert len(response.claims) == 1
    assert len(generator.calls) == 1

    citation = response.claims[0].citations[0]

    assert citation.evidence_id == "S1"
    assert citation.chunk_id == "CHK-test"
    assert citation.metadata.document_id == "POL-002"
    assert citation.quote == SOURCE_TEXT
    assert citation.quote_start_char == 100
    assert citation.quote_end_char == 100 + len(SOURCE_TEXT)
    assert response.generation_model_key == "fake-llm-v1"
    assert response.context_chunk_ids == ["CHK-test"]

def test_no_evidence_skips_generation():
    retriever = FakeRetriever(results=[])
    generator = FakeGenerator(make_draft())
    service = RAGService(retriever, generator)
    response = service.answer(KnowledgeAnswerRequest(query="Employee annual leave policy"))

    assert response.status == "abstained"
    assert response.reason == "no_evidence"
    assert response.claims == []
    assert generator.calls == []
    assert response.generation_model_key is None

@pytest.mark.parametrize(
    "draft, expected_reason",
    [
        (AnswerDraft(status="abstained", claims=[]), "insufficient_evidence"),
        (None, "model_refusal"),
    ],
)
def test_generation_abstention(draft, expected_reason):
    generator = FakeGenerator(draft)
    service = RAGService(FakeRetriever(), generator)
    response = service.answer(KnowledgeAnswerRequest(query="Unrelated question"))

    assert response.status == "abstained"
    assert response.reason == expected_reason
    assert response.claims == []

@pytest.mark.parametrize(
    "evidence_id, quote",
    [
        ("S99", SOURCE_TEXT),
        ("S1", "Refunds exceeding AUD 1000 require approval."),
        ("S1", ""),
        ("S1", "   "),
    ],
)
def test_rejects_invalid_citations(evidence_id, quote):
    draft = make_draft(evidence_id=evidence_id, quote=quote)
    service = RAGService(FakeRetriever(), FakeGenerator(draft))
    response = service.answer(KnowledgeAnswerRequest(query="Refund approval"))

    assert response.status == "abstained"
    assert response.reason == "invalid_citations"
    assert response.claims == []

def test_context_deduplicates_chunks():
    hit = make_hit()

    retrieval = FakeRetriever(results=[hit, hit]).search(KnowledgeAnswerRequest(query="Refund approval"))
    payload, source_map = build_context(retrieval)
    parsed = json.loads(payload)

    assert len(parsed["evidence"]) == 1
    assert list(source_map) == ["S1"]
    assert source_map["S1"] == hit


def test_context_budget():
    retrieval = FakeRetriever().search(KnowledgeAnswerRequest(query="Refund approval"))
    payload, source_map = build_context(retrieval, max_chars=20)
    parsed = json.loads(payload)

    assert parsed["evidence"] == []
    assert source_map == {}

@pytest.fixture
def api_client():
    retriever = FakeRetriever()
    generator = FakeGenerator(make_draft())
    service = RAGService(retriever, generator)

    app.dependency_overrides[get_rag_service] = lambda: service

    try:
        with TestClient(app) as client:
            yield client, retriever, generator
    finally:
        app.dependency_overrides.pop(get_rag_service, None)

def test_answer_api(api_client):
    client, retriever, generator = api_client
    response = client.post("/knowledge/answer", json={"query": "Does a refund require approval?"})

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "answered"
    assert body["reason"] is None
    assert body["claims"][0]["citations"][0]["metadata"]["document_id"] == "POL-002"
    assert len(generator.calls) == 1


def test_answer_api_abstains(api_client):
    client, retriever, generator = api_client
    retriever.results = []
    response = client.post("/knowledge/answer", json={"query": "Employee annual leave"})

    assert response.status_code == 200
    assert response.json()["status"] == "abstained"
    assert response.json()["reason"] == "no_evidence"
    assert generator.calls == []

@pytest.mark.parametrize(
    "payload",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "Refund", "top_k": 0},
        {"query": "Refund", "top_k": 11},
        {"query": "a" * 1001},
    ],
)
def test_answer_api_invalid_request(api_client, payload):
    client, retriever, generator = api_client
    response = client.post("/knowledge/answer", json=payload)

    assert response.status_code == 422
    assert retriever.calls == []
    assert generator.calls == []

@pytest.mark.parametrize(
    "error, expected_status",
    [
        (
            GenerationUnavailableError(
                "Provider unavailable"
            ),
            503,
        ),
        (
            GenerationOutputError(
                "Invalid structured response"
            ),
            502,
        ),
    ],
)
def test_answer_api_provider_failure(api_client, error, expected_status):
    client, retriever, generator = api_client
    generator.error = error
    response = client.post("/knowledge/answer", json={"query": "Refund approval"})

    assert response.status_code == expected_status