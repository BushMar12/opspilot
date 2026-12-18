from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from opspilot.dependencies import get_retrieval_service, get_rag_service

from opspilot.knowledge.embeddings import EmbeddingInputError

from opspilot.knowledge.retrieval import KnowledgeSearchRequest, KnowledgeSearchResponse, RetrievalService

from opspilot.knowledge.generation import GenerationUnavailableError, GenerationOutputError

from opspilot.knowledge.rag import KnowledgeAnswerRequest, KnowledgeAnswerResponse, RAGService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

RetrievalServiceDep = Annotated[RetrievalService, Depends(get_retrieval_service)]
RAGServiceDep = Annotated[RAGService, Depends(get_rag_service)]

@router.post("/search", response_model=KnowledgeSearchResponse, status_code=status.HTTP_200_OK)
def search_knowledge(request: KnowledgeSearchRequest, service: RetrievalServiceDep) -> KnowledgeSearchResponse:
    try:
        return service.search(request)
    except EmbeddingInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post("/answer", response_model=KnowledgeAnswerResponse, status_code=status.HTTP_200_OK)
def answer_knowledge(request: KnowledgeAnswerRequest, service: RAGServiceDep) -> KnowledgeAnswerResponse:
    try:
        return service.answer(request)
    except EmbeddingInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GenerationUnavailableError as exc:
        raise HTTPException(status_code=503, detail="Answer generation is currently unavailable") from exc
    except GenerationOutputError as exc:
        raise HTTPException(status_code=502, detail="Generation provider returned an invalid response") from exc