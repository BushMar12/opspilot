import os

from datetime import date
from dotenv import load_dotenv

from collections.abc import Generator
from typing import Annotated

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from opspilot.db.database import SessionLocal
from opspilot.repositories.support_tickets import PostgresSupportTicketRepository, SupportTicketRepositoryProtocol

from opspilot.knowledge.embeddings import EmbeddingModel, LocalEmbeddingModel
from opspilot.knowledge.retrieval import RetrievalRepository, RetrievalService, KnowledgeSearchRequest, KnowledgeSearchResponse
from opspilot.knowledge.generation import GenerationModel, OpenAIGenerationModel
from opspilot.knowledge.rag import RAGService

from opspilot.repositories.retrieval import PostgresRetrievalRepository

from opspilot.services.support_tickets import SupportTicketService
from opspilot.repositories.orders import OrderRepositoryProtocol, PostgresOrderRepository
from opspilot.services.orders import OrderService

from opspilot.repositories.customers import CustomerRepositoryProtocol, PostgresCustomerRepository
from opspilot.services.customers import CustomerService

@lru_cache(maxsize=1)
def get_embedding_model() -> EmbeddingModel:
    return LocalEmbeddingModel()

def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session

def get_support_ticket_repository(session: Annotated[Session, Depends(get_db)]) -> SupportTicketRepositoryProtocol:
    return PostgresSupportTicketRepository(session)

def get_order_repository(session: Annotated[Session, Depends(get_db)]) -> OrderRepositoryProtocol:
    return PostgresOrderRepository(session)

def get_order_service(repository: Annotated[OrderRepositoryProtocol, Depends(get_order_repository)]) -> OrderService:
    return OrderService(repository)

def get_customer_repository(session: Annotated[Session, Depends(get_db)]) -> CustomerRepositoryProtocol:
    return PostgresCustomerRepository(session)

def get_customer_service(repository: Annotated[CustomerRepositoryProtocol, Depends(get_customer_repository)]) -> CustomerService:
    return CustomerService(repository)

def get_support_ticket_service(
    ticket_repository: Annotated[
        SupportTicketRepositoryProtocol,
        Depends(get_support_ticket_repository),
    ],
    customer_repository: Annotated[
        CustomerRepositoryProtocol,
        Depends(get_customer_repository)
    ],
    order_repository: Annotated[
        OrderRepositoryProtocol,
        Depends(get_order_repository)
    ],
) -> SupportTicketService:
    return SupportTicketService(
        repository=ticket_repository,
        customer_repository=(
            customer_repository
        ),
        order_repository=order_repository,
    )

def get_retrieval_repository(session: Annotated[Session, Depends(get_db)]) -> RetrievalRepository:
    return PostgresRetrievalRepository(session=session)

def get_retrieval_service(
    repository: Annotated[
        RetrievalRepository,
        Depends(get_retrieval_repository)
        ],
    model: Annotated[
        EmbeddingModel,
        Depends(get_embedding_model)
        ]
    ) -> RetrievalService:
    return RetrievalService(repository=repository, model=model)

class ShortLivedRetriever:
    def __init__(self, model: EmbeddingModel) -> None:
        self._model = model
    
    def search(self, request: KnowledgeSearchRequest, *, as_of: date | None = None) -> KnowledgeSearchResponse:
        with SessionLocal() as session:
            repository = PostgresRetrievalRepository(session=session)
            service = RetrievalService(repository=repository, model=self._model)
            return service.search(request, as_of=as_of)

def get_generation_model() -> GenerationModel:
    load_dotenv()

    return OpenAIGenerationModel(model=os.getenv("OPENAI_MODEL", "gpt-6.1-terra"), api_key=os.getenv("OPENAI_API_KEY"))

def get_rag_service(embedding_model: Annotated[EmbeddingModel, Depends(get_embedding_model)], generation_model: Annotated[GenerationModel, Depends(get_generation_model)]) -> RAGService:
    retriever = ShortLivedRetriever(model=embedding_model)
    return RAGService(retriever=retriever, generator=generation_model)


