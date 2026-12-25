from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LineItemSchema(BaseModel):
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class InvoiceExtractionSchema(BaseModel):
    invoice_number: Optional[str] = Field(
        default=None, description="Exact invoice or receipt identifier if explicitly present; null otherwise."
    )
    invoice_date: Optional[str] = Field(
        default=None, description="Invoice date normalized to YYYY-MM-DD if unambiguous, else raw date or null."
    )
    supplier_name: Optional[str] = Field(
        default=None, description="Vendor, issuer, or supplier organization name; null if absent."
    )
    customer_name: Optional[str] = Field(
        default=None, description="Bill-to customer or client organization/person name; null if absent."
    )
    subtotal: Optional[float] = Field(
        default=None, description="Pre-tax subtotal numeric value; null if not stated."
    )
    tax: Optional[float] = Field(
        default=None, description="Total tax/VAT numeric value; null if not stated."
    )
    total: Optional[float] = Field(
        default=None, description="Final total amount due/paid numeric value; null if not stated."
    )
    currency: Optional[str] = Field(
        default=None, description="ISO currency code such as USD, EUR, BDT, GBP; null if uncertain."
    )
    line_items: List[LineItemSchema] = Field(default_factory=list)
    confidence_score: float = Field(default=0.85, ge=0.0, le=1.0)
    uncertain_fields: List[str] = Field(default_factory=list)
    notes: Optional[str] = None


class ValidationIssueOut(BaseModel):
    id: str
    rule_code: str
    severity: str
    field_name: Optional[str] = None
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    message: str
    resolved: bool


class ProcessingLogOut(BaseModel):
    id: str
    stage: str
    status: str
    message: str
    duration_ms: Optional[float] = None
    created_at: datetime


class ExtractedInvoiceOut(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: List[LineItemSchema] = Field(default_factory=list)
    confidence_score: float = 0.0
    extraction_method: str = "hybrid"
    uncertain_fields: List[str] = Field(default_factory=list)
    extra_records: List[Dict[str, Any]] = Field(default_factory=list)
    notes: Optional[str] = None
    manually_corrected: bool = False
    corrected_by: Optional[str] = None
    corrected_at: Optional[datetime] = None


class DocumentSummaryOut(BaseModel):
    id: str
    filename: str
    file_type: str
    file_size: int
    page_count: int
    pages_processed: int
    status: str
    stage: str
    progress_pct: float
    extraction_mode: Optional[str] = None
    ocr_confidence: Optional[float] = None
    image_quality_score: Optional[float] = None
    needs_manual_review: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int
    processing_time_ms: Optional[float] = None
    created_at: datetime
    updated_at: datetime
    invoice: Optional[ExtractedInvoiceOut] = None
    issue_count: int = 0
    error_issue_count: int = 0
    risk_score: int = 0
    risk_level: str = "LOW"


class DocumentDetailOut(DocumentSummaryOut):
    mime_type: str
    content_hash: Optional[str] = None
    raw_text: Optional[str] = None
    structured_metadata: Dict[str, Any] = Field(default_factory=dict)
    validation_issues: List[ValidationIssueOut] = Field(default_factory=list)
    logs: List[ProcessingLogOut] = Field(default_factory=list)


class DocumentStatusOut(BaseModel):
    id: str
    filename: str
    status: str
    stage: str
    progress_pct: float
    page_count: int
    pages_processed: int
    needs_manual_review: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    processing_time_ms: Optional[float] = None


class ManualCorrectionRequest(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: Optional[List[LineItemSchema]] = None
    mark_reviewed: bool = True
    reviewer_name: str = "Human Reviewer"
    notes: Optional[str] = None


class SearchHitOut(BaseModel):
    document: DocumentSummaryOut
    score: float
    keyword_score: float = 0.0
    semantic_score: float = 0.0
    matched_snippet: Optional[str] = None
    matched_section: Optional[str] = None


class SearchResponseOut(BaseModel):
    query: str
    mode: str
    total: int
    embedding_backend: str
    results: List[SearchHitOut]


class CrossVerificationItemOut(BaseModel):
    invoice_number: str
    status: str  # MATCHED, DISCREPANCY, MISSING_COUNTERPART
    pdf_documents: List[Dict[str, Any]] = Field(default_factory=list)
    spreadsheet_records: List[Dict[str, Any]] = Field(default_factory=list)
    discrepancies: List[str] = Field(default_factory=list)


class CrossVerificationResponseOut(BaseModel):
    total_unique_invoices: int
    matched_count: int
    discrepancy_count: int
    single_source_count: int
    items: List[CrossVerificationItemOut]


class PairwiseCompareRequest(BaseModel):
    source_document_id: str
    target_document_id: str


class FieldComparisonRow(BaseModel):
    field: str
    source_value: Any = None
    target_value: Any = None
    matched: bool
    note: Optional[str] = None


class PairwiseCompareResponseOut(BaseModel):
    comparison_type: str  # PDF_TO_PDF, PDF_TO_EXCEL, EXCEL_TO_EXCEL
    overall_status: str  # MATCHED, DISCREPANCY, NO_MATCHING_RECORD
    source_filename: str
    target_filename: str
    matched_target_sheet: Optional[str] = None
    match_score_pct: float
    field_comparisons: List[FieldComparisonRow] = Field(default_factory=list)
    summary: str


class DashboardStatsOut(BaseModel):
    total_documents: int
    completed_documents: int
    queued_or_processing: int
    failed_documents: int
    needs_manual_review: int
    auto_verified: int
    total_pages_processed: int
    avg_processing_time_ms: float
    llm_configured: bool
    llm_provider: str
    file_type_breakdown: Dict[str, int]


class ApiKeyConfigRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None


class RagQuestionRequest(BaseModel):
    question: str


class BulkActionRequest(BaseModel):
    document_ids: List[str]
    action: str  # reprocess | delete | approve_clean


class AdminLoginRequest(BaseModel):
    email: str
    password: str


class AdminLoginResponse(BaseModel):
    token: str
    admin_email: str
    expires_in_hours: int = 24


class SystemPolicySchema(BaseModel):
    gemini_model: str = "gemini-2.5-flash"
    enable_multimodal_vision: bool = True
    min_confidence_threshold: float = Field(default=0.72, ge=0.1, le=0.99)
    math_tolerance: float = Field(default=0.06, ge=0.0, le=10.0)
    max_upload_size_mb: int = Field(default=100, ge=1, le=500)
    require_customer_name: bool = False


class AdminConfigResponse(BaseModel):
    policy: SystemPolicySchema
    gemini_configured: bool
    gemini_key_masked: Optional[str] = None
    groq_configured: bool
    groq_key_masked: Optional[str] = None
    worker_concurrency: int
    database_backend: str


class CreateDeveloperKeyRequest(BaseModel):
    name: str
    scopes: str = "documents:read,documents:write,search:read,export:read"


class DeveloperKeyOut(BaseModel):
    id: str
    name: str
    key_prefix: str
    scopes: str
    is_active: bool
    usage_count: int
    last_used_at: Optional[datetime] = None
    created_at: datetime
    raw_secret: Optional[str] = None


class BoundingBoxRegionOut(BaseModel):
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    text: str
    confidence: float
    tag: str  # INVOICE_ID | DATE | TOTAL_MONEY | TEXT


class DocumentRegionsResponseOut(BaseModel):
    document_id: str
    page: int = 1
    total_pages: int = 1
    image_url: str
    regions: List[BoundingBoxRegionOut] = Field(default_factory=list)


class CreateWebhookRequest(BaseModel):
    name: str
    target_url: str
    events: str = "document.completed,document.flagged,document.failed"


class WebhookEndpointOut(BaseModel):
    id: str
    name: str
    target_url: str
    secret_token: str
    events: str
    is_active: bool
    delivery_count: int
    last_status_code: Optional[int] = None
    last_triggered_at: Optional[datetime] = None
    created_at: datetime
