from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    stored_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False, default="application/octet-stream")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)

    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED", index=True)
    stage: Mapped[str] = mapped_column(String(48), nullable=False, default="QUEUED")
    progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    extraction_mode: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    ocr_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    image_quality_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    structured_metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    needs_manual_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processing_time_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    extracted_invoice: Mapped[Optional["ExtractedInvoice"]] = relationship(
        "ExtractedInvoice",
        back_populates="document",
        uselist=False,
        cascade="all, delete-orphan",
    )
    validation_issues: Mapped[List["ValidationIssue"]] = relationship(
        "ValidationIssue",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="ValidationIssue.id",
    )
    chunks: Mapped[List["DocumentChunk"]] = relationship(
        "DocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentChunk.chunk_index",
    )
    logs: Mapped[List["ProcessingLog"]] = relationship(
        "ProcessingLog",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="ProcessingLog.created_at",
    )


class ExtractedInvoice(Base):
    __tablename__ = "extracted_invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )

    invoice_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    invoice_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    supplier_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)

    subtotal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tax: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total: Mapped[Optional[float]] = mapped_column(Float, nullable=True, index=True)
    currency: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)

    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False, default="hybrid")
    uncertain_fields_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extra_records_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    manually_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    corrected_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    corrected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    document: Mapped["Document"] = relationship("Document", back_populates="extracted_invoice")
    line_items: Mapped[List["InvoiceLineItem"]] = relationship(
        "InvoiceLineItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceLineItem.line_index",
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    invoice: Mapped["ExtractedInvoice"] = relationship("ExtractedInvoice", back_populates="line_items")


class ValidationIssue(Base):
    __tablename__ = "validation_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="ERROR")
    field_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    expected_value: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    document: Mapped["Document"] = relationship("Document", back_populates="validation_issues")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_or_sheet: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[str] = mapped_column(String(64), nullable=False, default="local-semantic-v1")

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")


class ProcessingLog(Base):
    __tablename__ = "processing_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="INFO")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped["Document"] = relationship("Document", back_populates="logs")


class SystemPolicy(Base):
    """Admin-controlled runtime policy governing AI extraction, OCR vision fusion, and validation rules."""

    __tablename__ = "system_policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    gemini_model: Mapped[str] = mapped_column(String(64), nullable=False, default="gemini-2.5-flash")
    enable_multimodal_vision: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_confidence_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.72)
    math_tolerance: Mapped[float] = mapped_column(Float, nullable=False, default=0.06)
    max_upload_size_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    require_customer_name: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DeveloperApiKey(Base):
    """Admin-issued REST API keys (cg_live_...) for external ERP / client integrations."""

    __tablename__ = "developer_api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    scopes: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="documents:read,documents:write,search:read,export:read",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WebhookEndpoint(Base):
    """HMAC-SHA256 signed outbound webhooks for n8n, Make, QuickBooks, or Slack automation."""

    __tablename__ = "webhook_endpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_url: Mapped[str] = mapped_column(String(512), nullable=False)
    secret_token: Mapped[str] = mapped_column(String(96), nullable=False)
    events: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="document.completed,document.flagged,document.failed",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_triggered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_invoice_num_supplier", ExtractedInvoice.invoice_number, ExtractedInvoice.supplier_name)
