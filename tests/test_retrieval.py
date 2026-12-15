from datetime import date
import pytest

from fastapi.testclient import TestClient
from opspilot.main import app 

from opspilot.dependencies import get_retrieval_service
from opspilot.knowledge.embeddings import EmbeddingInputError
from opspilot.knowledge.models import PolicyMetadata

from opspilot.knowledge.retrieval import KnowledgeSearchRequest, RetrievedChunk, RetrievalService

class FakeEmbeddingModel:
    dimensions = 2
    model_key = "fake-retrieval-model-v1"

    def __init__(self):
        self.calls = []
        self.output = [[1.0, 0.0]]

    def embed(self, texts):
        self.calls.append(texts)

        if texts == ["oversized query"]:
            raise EmbeddingInputError("Input exceeds token limit")
        
        return self.output
    
class RecordingRetrievalRepository:
    def __init__(self, results=None):
        self.results = [] if results is None else results
        self.calls = []

    def search(self, query_vector, **kwargs):
        self.calls.append({"query_vector": query_vector, **kwargs})
        return self.results
    
def make_hit():
    content = "High-value refunds require approval."
    return RetrievedChunk(
        chunk_id="CHK-test",
        metadata=PolicyMetadata(
            document_id="POL-002",
            title="Refunds Approval Policy",
            version="1.0",
            category="approval",
            effective_from="2026-01-01",
            status="active",
            source_path="approval_policy.md"
        ),
        section="High-value refunds",
        chunk_index=0,
        start_char=0,
        end_char=len(content),
        source_hash="a"*64,
        content=content,
        score=0.9,
    )

def test_retrieval_service():
    hit = make_hit()
    repository = RecordingRetrievalRepository(results=[hit])

    model = FakeEmbeddingModel()
    service = RetrievalService(repository=repository, model=model)

    request = KnowledgeSearchRequest(query="Refund approval", top_k=2, category="approval")
    search_date = date(2026, 12, 6)

    response = service.search(request, as_of=search_date)

    assert model.calls == [["Refund approval"]]
    assert repository.calls == [
        {
            "query_vector": [1.0, 0.0],
            "model_key": model.model_key,
            "as_of": search_date,
            "top_k": 2,
            "category": "approval",
        }
    ]

    assert response.query == "Refund approval"
    assert response.as_of == search_date
    assert response.model_key == model.model_key
    assert response.results == [hit]

def test_retrieval_returns_empty_results():
    repository = RecordingRetrievalRepository()
    service = RetrievalService(repository=repository, model=FakeEmbeddingModel())
    response = service.search(KnowledgeSearchRequest(query="Unknown company policy"))

    assert response.results == []

@pytest.mark.parametrize("output", [[], [[0.0, 0.0]]])
def test_rejects_invalid_query_embedding(output):
    repository = RecordingRetrievalRepository()
    model = FakeEmbeddingModel()
    model.output = output

    service = RetrievalService(repository=repository, model=model)

    with pytest.raises(ValueError):
        service.search(KnowledgeSearchRequest(query="Refund policy"))

    assert repository.calls == []

@pytest.fixture
def api_client():
    repository = RecordingRetrievalRepository(results=[make_hit()])
    model = FakeEmbeddingModel()
    service = RetrievalService(repository=repository, model=model)

    app.dependency_overrides[get_retrieval_service] = lambda: service

    try:
        with TestClient(app) as client:
            yield client, repository, model
    finally:
        app.dependency_overrides.pop(get_retrieval_service, None)

def test_search_api(api_client):
    client, repository, model = api_client

    response = client.post(
        "/knowledge/search",
        json={
            "query": "  Refund approval  ",
            "top_k": 3,
            "category": "approval",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "Refund approval"
    assert len(body["results"]) == 1
    hit = body["results"][0]

    assert hit["metadata"]["document_id"] == "POL-002"
    assert hit["score"] == pytest.approx(0.9)
    assert "embedding" not in hit
    assert "vector" not in hit
    assert model.calls == [["Refund approval"]]

def test_search_api_empty_results(api_client):
    client, repository, model = api_client
    repository.results = []
    response = client.post("/knowledge/search", json={"query": "Unknown policy"})
    assert response.status_code == 200
    assert response.json()["results"] == []

@pytest.mark.parametrize(
    "payload",
    [
        {"query": "   "},
        {"query": "Refund", "top_k": 0},
        {"query": "Refund", "top_k": 21},
        {"query": "a" * 1001},
    ],
)
def test_search_api_invalid_request(api_client, payload):
    client, repository, model = api_client
    response = client.post("/knowledge/search", json=payload)
    assert response.status_code == 422
    assert model.calls == []
    assert repository.calls == []

def test_search_api_token_limit(api_client):
    client, repository, model = api_client
    response = client.post("/knowledge/search", json={"query": "oversized query"})
    assert response.status_code == 422

    assert "token limit" in response.json()["detail"]

    assert repository.calls == []