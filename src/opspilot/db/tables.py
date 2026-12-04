from datetime import datetime, date
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, String, Numeric, Date, CheckConstraint, ForeignKeyConstraint, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import VECTOR
from opspilot.db.base import Base

class CustomerRow(Base):
    __tablename__ = "customers"

    customer_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    account_status: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    orders: Mapped[list["OrderRow"]] = relationship(back_populates="customer")

class OrderRow(Base):
    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    order_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    customer: Mapped["CustomerRow"] = relationship(back_populates="orders")

class SupportTicketRow(Base):
    __tablename__ = "support_tickets"

    ticket_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"), nullable=False)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.order_id"), nullable=True)
    subject: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

class PolicyDocumentRow(Base):
    __tablename__ = "policy_documents"

    document_id: Mapped[str] = mapped_column(String(50), primary_key=True)

    version: Mapped[str] = mapped_column(String(32), primary_key=True)

    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50))
    effective_from: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    source_path: Mapped[str] = mapped_column(Text)

    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))

    __table_args__ = (
        CheckConstraint("status IN ('active', 'draft', 'archived')", name="ck_policy_documents_status"),
    )

class PolicyChunkRow(Base):
    __tablename__ = "policy_chunks"

    chunk_id: Mapped[str] = mapped_column(String(68), primary_key=True)

    document_id: Mapped[str] = mapped_column(String(50))
    version: Mapped[str] = mapped_column(String(32))
    source_hash: Mapped[str] = mapped_column(String(64))

    section: Mapped[str] = mapped_column(Text)
    chunk_index: Mapped[int] = mapped_column(Integer)

    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)

    content: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)
    model_key: Mapped[str] = mapped_column(Text)
    embedding_text_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(VECTOR(384), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "version"], 
            ["policy_documents.document_id", "policy_documents.version"],
            name="fk_policy_chunks_document",
            ondelete="CASCADE",
        ),
        CheckConstraint("chunk_index >= 0", name="ck_policy_chunks_index"),
        CheckConstraint("start_char >= 0 AND end_char > start_char", name="ck_policy_chunks_offsets"),
        CheckConstraint("word_count > 0", name="ck_policy_chunks_word_count"),
    )


