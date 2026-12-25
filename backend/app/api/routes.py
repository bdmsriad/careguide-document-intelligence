from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings, update_runtime_api_keys
from app.database import get_db
from app.models import (
    Document,
    DocumentChunk,
    ExtractedInvoice,
    InvoiceLineItem,
    ProcessingLog,
    ValidationIssue,
)
from app.schemas import (
    ApiKeyConfigRequest,
    BoundingBoxRegionOut,
    BulkActionRequest,
    CrossVerificationResponseOut,
    DashboardStatsOut,
    DocumentDetailOut,
    DocumentRegionsResponseOut,
    DocumentStatusOut,
    DocumentSummaryOut,
    InvoiceExtractionSchema,
    LineItemSchema,
    ManualCorrectionRequest,
    PairwiseCompareRequest,
    PairwiseCompareResponseOut,
    ProcessingLogOut,
    RagQuestionRequest,
    SearchResponseOut,
    ValidationIssueOut,
)
from app.services.analytics_and_rag import (
    answer_document_question,
    build_executive_analytics,
    load_benchmark_metrics,
)
from app.services.demo_generator import generate_demo_pack_files
from app.services.document_processor import (
    SUPPORTED_EXTENSIONS,
    extract_visual_bounding_boxes,
    render_document_page_png,
)
from app.services.search_engine import (
    build_invoice_summary_text,
    embed_texts,
    search_documents,
    serialize_document_summary,
)
from app.services.validator import (
    build_cross_verification_report,
    compare_two_documents,
    compute_fraud_and_anomaly_risk,
    validate_extracted_document,
)
from app.services.worker_queue import job_queue

router = APIRouter(prefix="/api")


def _sanitize_filename(name: str) -> str:
    """Prevent path traversal and strip unsafe characters."""
    base = Path(name or "uploaded_document").name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ()]", "_", base).strip(" .")
    return cleaned[:200] or "document"


def _persist_and_enqueue_bytes(
    db: Session,
    original_filename: str,
    content_type: str,
    raw_bytes: bytes,
) -> Document:
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File '{original_filename}' exceeds {settings.max_upload_size_mb} MB upload limit.",
        )

    safe_name = _sanitize_filename(original_filename)
    ext = Path(safe_name).suffix.lower()
    file_type = SUPPORTED_EXTENSIONS.get(ext, ext.lstrip(".") or "unknown")

    doc_id = str(uuid.uuid4())
    stored_filename = f"{doc_id}_{safe_name}"
    stored_path = settings.uploads_dir / stored_filename
    stored_path.write_bytes(raw_bytes)

    sha256_hash = hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else None
    guessed_mime = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"

    doc = Document(
        id=doc_id,
        filename=safe_name,
        stored_path=str(stored_path),
        file_type=file_type,
        mime_type=guessed_mime,
        file_size=len(raw_bytes),
        content_hash=sha256_hash,
        status="QUEUED",
        stage="QUEUED",
        progress_pct=0.0,
    )
    db.add(doc)
    db.add(
        ProcessingLog(
            document_id=doc_id,
            stage="UPLOAD",
            status="INFO",
            message=f"Uploaded '{safe_name}' ({len(raw_bytes)} bytes, SHA256={sha256_hash[:12] if sha256_hash else 'empty'}).",
        )
    )
    db.commit()
    db.refresh(doc)

    job_queue.enqueue(doc.id)
    return doc


@router.get("/health")
def health_check():
    llm_provider = (
        f"Google Gemini ({settings.gemini_model})"
        if settings.gemini_api_key.strip()
        else (
            f"Groq ({settings.groq_model})"
            if settings.groq_api_key.strip()
            else "Deterministic Zero-Hallucination Parser (No API Key Required)"
        )
    )
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version,
        "active_background_jobs": job_queue.active_count(),
        "llm_configured": bool(settings.gemini_api_key.strip() or settings.groq_api_key.strip()),
        "llm_provider": llm_provider,
        "supported_formats": sorted({v.upper() for v in SUPPORTED_EXTENSIONS.values()}),
    }


@router.get("/stats", response_model=DashboardStatsOut)
def get_dashboard_stats(db: Session = Depends(get_db)):
    docs = db.query(Document).all()
    total = len(docs)
    completed = sum(1 for d in docs if d.status == "COMPLETED")
    in_flight = sum(1 for d in docs if d.status in ("QUEUED", "PROCESSING"))
    failed = sum(1 for d in docs if d.status == "FAILED")
    needs_review = sum(1 for d in docs if d.needs_manual_review)
    auto_verified = sum(1 for d in docs if d.status == "COMPLETED" and not d.needs_manual_review)
    total_pages = sum(d.page_count for d in docs)

    times = [d.processing_time_ms for d in docs if d.processing_time_ms is not None and d.status == "COMPLETED"]
    avg_ms = round(sum(times) / len(times), 1) if times else 0.0

    breakdown: dict[str, int] = {}
    for d in docs:
        ft = d.file_type.upper()
        breakdown[ft] = breakdown.get(ft, 0) + 1

    llm_provider = (
        f"Gemini ({settings.gemini_model})"
        if settings.gemini_api_key.strip()
        else (f"Groq ({settings.groq_model})" if settings.groq_api_key.strip() else "Deterministic Hybrid")
    )

    return DashboardStatsOut(
        total_documents=total,
        completed_documents=completed,
        queued_or_processing=in_flight,
        failed_documents=failed,
        needs_manual_review=needs_review,
        auto_verified=auto_verified,
        total_pages_processed=total_pages,
        avg_processing_time_ms=avg_ms,
        llm_configured=bool(settings.gemini_api_key.strip() or settings.groq_api_key.strip()),
        llm_provider=llm_provider,
        file_type_breakdown=breakdown,
    )


@router.post("/documents/upload", response_model=List[DocumentSummaryOut], status_code=202)
async def upload_documents(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    """Task 4: Multi-file non-blocking upload returning 202 Accepted while OCR & AI run in background workers."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    created: List[DocumentSummaryOut] = []
    for f in files:
        raw_bytes = await f.read()
        doc = _persist_and_enqueue_bytes(
            db=db,
            original_filename=f.filename or "upload.bin",
            content_type=f.content_type or "application/octet-stream",
            raw_bytes=raw_bytes,
        )
        created.append(serialize_document_summary(doc))
    return created


@router.post("/documents/demo-pack", response_model=List[DocumentSummaryOut], status_code=202)
def load_sample_demo_pack(db: Session = Depends(get_db)):
    """Enqueue a curated 5-file multi-format sample pack showcasing OCR, Excel, Cross-Verification & Validation."""
    demo_files = generate_demo_pack_files()
    created: List[DocumentSummaryOut] = []
    for fname, mime, payload in demo_files:
        doc = _persist_and_enqueue_bytes(db=db, original_filename=fname, content_type=mime, raw_bytes=payload)
        created.append(serialize_document_summary(doc))
    return created


@router.get("/documents", response_model=List[DocumentSummaryOut])
def list_documents(
    status: Optional[str] = Query(default=None),
    needs_manual_review: Optional[bool] = Query(default=None),
    file_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    q = db.query(Document)
    if status:
        q = q.filter(Document.status == status.upper())
    if needs_manual_review is not None:
        q = q.filter(Document.needs_manual_review == needs_manual_review)
    if file_type:
        q = q.filter(Document.file_type == file_type.lower())

    docs = q.order_by(Document.created_at.desc()).offset(offset).limit(limit).all()
    return [serialize_document_summary(d) for d in docs]


@router.get("/documents/search", response_model=SearchResponseOut)
def search_documents_endpoint(
    q: str = Query(default="", description="Search query (keywords or natural language semantic concept)"),
    mode: str = Query(default="hybrid", pattern="^(hybrid|semantic|keyword)$"),
    status: Optional[str] = Query(default=None),
    needs_manual_review: Optional[bool] = Query(default=None),
    file_type: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    supplier: Optional[str] = Query(default=None),
    customer: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None, description="ISO YYYY-MM-DD start date"),
    date_to: Optional[str] = Query(default=None, description="ISO YYYY-MM-DD end date"),
    min_total: Optional[float] = Query(default=None),
    max_total: Optional[float] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return search_documents(
        db=db,
        query=q,
        mode=mode,
        status=status,
        needs_manual_review=needs_manual_review,
        file_type=file_type,
        currency=currency,
        supplier=supplier,
        customer=customer,
        date_from=date_from,
        date_to=date_to,
        min_total=min_total,
        max_total=max_total,
        limit=limit,
    )


@router.get("/documents/cross-verification", response_model=CrossVerificationResponseOut)
def get_cross_verification(db: Session = Depends(get_db)):
    return build_cross_verification_report(db)


@router.post("/documents/compare", response_model=PairwiseCompareResponseOut)
def compare_documents_endpoint(payload: PairwiseCompareRequest, db: Session = Depends(get_db)):
    """Explicit side-by-side PDF-to-PDF or PDF-to-Excel cross-verification between any two documents."""
    src = db.query(Document).filter(Document.id == payload.source_document_id).first()
    tgt = db.query(Document).filter(Document.id == payload.target_document_id).first()
    if not src or not tgt:
        raise HTTPException(status_code=404, detail="One or both documents were not found.")
    return compare_two_documents(src, tgt)


@router.get("/documents/export")
def export_extracted_data(
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Export structured extracted invoice records as CSV or JSON for ERP / internal system ingestion."""
    import csv as _csv
    import io as _io

    q = db.query(Document).filter(Document.status == "COMPLETED")
    if verified_only:
        q = q.filter(Document.needs_manual_review.is_(False))
    docs = q.order_by(Document.created_at.desc()).all()

    records = []
    for d in docs:
        inv = d.extracted_invoice
        records.append(
            {
                "document_id": d.id,
                "filename": d.filename,
                "file_type": d.file_type,
                "invoice_number": inv.invoice_number if inv else None,
                "invoice_date": inv.invoice_date if inv else None,
                "supplier_name": inv.supplier_name if inv else None,
                "customer_name": inv.customer_name if inv else None,
                "subtotal": inv.subtotal if inv else None,
                "tax": inv.tax if inv else None,
                "total": inv.total if inv else None,
                "currency": inv.currency if inv else None,
                "needs_manual_review": d.needs_manual_review,
                "confidence_score": inv.confidence_score if inv else 0.0,
                "extraction_method": inv.extraction_method if inv else None,
            }
        )

    if format == "json":
        return Response(
            content=json.dumps(records, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="extracted_invoices.json"'},
        )

    sio = _io.StringIO()
    fieldnames = [
        "document_id",
        "filename",
        "file_type",
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
        "needs_manual_review",
        "confidence_score",
        "extraction_method",
    ]
    writer = _csv.DictWriter(sio, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(records)
    return Response(
        content=sio.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="extracted_invoices.csv"'},
    )


@router.get("/documents/stream")
async def stream_live_queue_events(request: Request):
    """
    Real-Time Server-Sent Events (SSE) endpoint pushing live processing queue & KPI updates
    without polling overhead.
    """
    from app.database import SessionLocal

    async def _event_generator():
        last_fingerprint = ""
        for _ in range(360):
            if await request.is_disconnected():
                break
            db_s = SessionLocal()
            try:
                docs = db_s.query(Document).order_by(Document.created_at.desc()).limit(50).all()
                active = sum(1 for d in docs if d.status in ("QUEUED", "PROCESSING"))
                fingerprint = "|".join(f"{d.id}:{d.status}:{d.stage}:{d.progress_pct}:{d.needs_manual_review}" for d in docs)
                if fingerprint != last_fingerprint:
                    last_fingerprint = fingerprint
                    payload = json.dumps(
                        {
                            "active_jobs": active,
                            "total": len(docs),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    yield f"event: queue_update\ndata: {payload}\n\n"
                else:
                    yield ": heartbeat\n\n"
            finally:
                db_s.close()
            await asyncio.sleep(1.0)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/documents/{document_id}/status", response_model=DocumentStatusOut)
def get_document_status(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentStatusOut(
        id=doc.id,
        filename=doc.filename,
        status=doc.status,
        stage=doc.stage,
        progress_pct=doc.progress_pct,
        page_count=doc.page_count,
        pages_processed=doc.pages_processed,
        needs_manual_review=doc.needs_manual_review,
        error_code=doc.error_code,
        error_message=doc.error_message,
        processing_time_ms=doc.processing_time_ms,
    )


@router.get("/documents/{document_id}", response_model=DocumentDetailOut)
def get_document_detail(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    summary = serialize_document_summary(doc)
    try:
        meta = json.loads(doc.structured_metadata_json) if doc.structured_metadata_json else {}
    except Exception:
        meta = {}

    return DocumentDetailOut(
        **summary.model_dump(),
        mime_type=doc.mime_type,
        content_hash=doc.content_hash,
        raw_text=doc.raw_text,
        structured_metadata=meta,
        validation_issues=[
            ValidationIssueOut(
                id=iss.id,
                rule_code=iss.rule_code,
                severity=iss.severity,
                field_name=iss.field_name,
                expected_value=iss.expected_value,
                actual_value=iss.actual_value,
                message=iss.message,
                resolved=iss.resolved,
            )
            for iss in doc.validation_issues
        ],
        logs=[
            ProcessingLogOut(
                id=lg.id,
                stage=lg.stage,
                status=lg.status,
                message=lg.message,
                duration_ms=lg.duration_ms,
                created_at=lg.created_at,
            )
            for lg in doc.logs
        ],
    )


@router.get("/documents/{document_id}/file")
def download_or_preview_file(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    fpath = Path(doc.stored_path)
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Stored document binary no longer exists on disk.")
    return FileResponse(
        path=str(fpath),
        media_type=doc.mime_type,
        filename=doc.filename,
        content_disposition_type="inline",
    )


@router.get("/documents/{document_id}/page-image")
def get_rendered_page_png(
    document_id: str,
    page: int = Query(default=1, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """Render any PDF page or image/TIFF frame to PNG for the AI Bounding-Box X-Ray viewer."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    fpath = Path(doc.stored_path)
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Stored document binary missing.")
    png_bytes = render_document_page_png(fpath, doc.file_type, page_num=page)
    return Response(content=png_bytes, media_type="image/png")


@router.get("/documents/{document_id}/regions", response_model=DocumentRegionsResponseOut)
def get_document_visual_regions(
    document_id: str,
    page: int = Query(default=1, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """Return normalized (0..100%) OCR & layout bounding boxes for visual X-Ray highlighting."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    fpath = Path(doc.stored_path)
    if not fpath.exists() or doc.file_type in ("xlsx", "xls", "csv"):
        return DocumentRegionsResponseOut(
            document_id=doc.id,
            page=1,
            total_pages=1,
            image_url="",
            regions=[],
        )
    cached_meta = {}
    if doc.structured_metadata_json:
        try:
            cached_meta = json.loads(doc.structured_metadata_json)
        except Exception:
            pass
    raw_regions, total_p = extract_visual_bounding_boxes(fpath, doc.file_type, page_num=page, cached_metadata=cached_meta)
    return DocumentRegionsResponseOut(
        document_id=doc.id,
        page=page,
        total_pages=total_p,
        image_url=f"/api/documents/{doc.id}/page-image?page={page}",
        regions=[BoundingBoxRegionOut(**r) for r in raw_regions],
    )


@router.patch("/documents/{document_id}/corrections", response_model=DocumentDetailOut)
def submit_manual_corrections(
    document_id: str,
    payload: ManualCorrectionRequest,
    db: Session = Depends(get_db),
):
    """
    Task 4 & Task 6: Apply human-in-the-loop corrections, re-run financial validation rules,
    refresh vector search summary embedding, and record an audit trail.
    """
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    inv = doc.extracted_invoice
    if not inv:
        inv = ExtractedInvoice(document_id=doc.id, extraction_method="manual-entry", confidence_score=1.0)
        db.add(inv)
        db.flush()

    changes: List[str] = []
    scalar_fields = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    )
    payload_dict = payload.model_dump(exclude_unset=True)
    for fld in scalar_fields:
        if fld in payload_dict:
            old_val = getattr(inv, fld)
            new_val = payload_dict[fld]
            if isinstance(new_val, str):
                new_val = new_val.strip() or None
            if old_val != new_val:
                changes.append(f"{fld}: '{old_val}' -> '{new_val}'")
                setattr(inv, fld, new_val)

    if payload.line_items is not None:
        for old_li in list(inv.line_items):
            db.delete(old_li)
        db.flush()
        for idx, li in enumerate(payload.line_items):
            db.add(
                InvoiceLineItem(
                    invoice_id=inv.id,
                    line_index=idx,
                    description=li.description,
                    quantity=li.quantity,
                    unit_price=li.unit_price,
                    amount=li.amount,
                )
            )
        changes.append(f"line_items updated ({len(payload.line_items)} rows)")

    if payload.notes is not None:
        inv.notes = payload.notes

    inv.manually_corrected = True
    inv.corrected_by = payload.reviewer_name
    inv.corrected_at = datetime.now(timezone.utc)
    inv.confidence_score = 1.0
    inv.uncertain_fields_json = json.dumps([])

    # Sync extra_records_json if this spreadsheet/batch document stores matching invoice_number row
    if inv.extra_records_json and inv.invoice_number:
        try:
            extra_list = json.loads(inv.extra_records_json)
            updated_extra = False
            for r in extra_list:
                if str(r.get("invoice_number", "")).strip().lower() == inv.invoice_number.strip().lower():
                    for fld in scalar_fields:
                        val = getattr(inv, fld)
                        if val is not None:
                            r[fld] = val
                    updated_extra = True
            if updated_extra:
                inv.extra_records_json = json.dumps(extra_list)
        except Exception:
            pass

    db.flush()
    db.refresh(inv)

    # Re-run validation against corrected structured data
    schema_for_val = InvoiceExtractionSchema(
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        line_items=[
            LineItemSchema(
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                amount=li.amount,
            )
            for li in inv.line_items
        ],
        confidence_score=1.0,
        uncertain_fields=[],
    )

    for old_iss in list(doc.validation_issues):
        db.delete(old_iss)
    db.flush()

    new_issues, still_has_errors = validate_extracted_document(db, doc, schema_for_val)
    for iss in new_issues:
        # If human explicitly approved & signed off (`mark_reviewed=True`), mark warnings resolved when no math errors remain
        if payload.mark_reviewed and not still_has_errors:
            iss.resolved = True
        db.add(iss)

    if doc.status == "FAILED":
        doc.status = "COMPLETED"
        doc.stage = "COMPLETED"
        doc.progress_pct = 100.0
        doc.error_code = None
        doc.error_message = None

    doc.needs_manual_review = False if (payload.mark_reviewed and not still_has_errors) else still_has_errors

    # Recompute AI Fraud & Anomaly Risk Score after manual human correction
    active_issues = [i for i in new_issues if not i.resolved]
    updated_risk = compute_fraud_and_anomaly_risk(db, doc, schema_for_val, active_issues)
    try:
        meta_obj = json.loads(doc.structured_metadata_json) if doc.structured_metadata_json else {}
    except Exception:
        meta_obj = {}
    meta_obj["risk_analysis"] = updated_risk
    doc.structured_metadata_json = json.dumps(meta_obj)

    # Refresh summary chunk vector embedding so corrected supplier/invoice number is immediately searchable
    summary_text = build_invoice_summary_text(doc, inv)
    vecs, emb_model = embed_texts([summary_text])
    summary_chunk = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == doc.id, DocumentChunk.chunk_index == 0)
        .first()
    )
    if summary_chunk:
        summary_chunk.chunk_text = summary_text
        summary_chunk.embedding_json = json.dumps(vecs[0])
        summary_chunk.embedding_model = emb_model
    else:
        db.add(
            DocumentChunk(
                document_id=doc.id,
                chunk_index=0,
                page_or_sheet="Structured Summary",
                chunk_text=summary_text,
                embedding_json=json.dumps(vecs[0]),
                embedding_model=emb_model,
            )
        )

    diff_summary = "; ".join(changes) if changes else "Reviewer verified fields without edits"
    db.add(
        ProcessingLog(
            document_id=doc.id,
            stage="MANUAL_CORRECTION",
            status="MANUAL_EDIT",
            message=f"Corrected by {payload.reviewer_name}: {diff_summary}. Remaining review flag: {doc.needs_manual_review}.",
        )
    )
    db.commit()
    return get_document_detail(document_id, db)


@router.post("/documents/{document_id}/reprocess", response_model=DocumentStatusOut, status_code=202)
def reprocess_document(document_id: str, db: Session = Depends(get_db)):
    """Task 4: Re-queue a failed (or updated) job into the background worker pool."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if not Path(doc.stored_path).exists():
        raise HTTPException(status_code=410, detail="Original uploaded file is missing on disk; please re-upload.")

    doc.retry_count = (doc.retry_count or 0) + 1
    doc.status = "QUEUED"
    doc.stage = "QUEUED"
    doc.progress_pct = 0.0
    doc.error_code = None
    doc.error_message = None
    db.add(
        ProcessingLog(
            document_id=doc.id,
            stage="REPROCESS_QUEUED",
            status="INFO",
            message=f"Reprocessing requested (Attempt #{doc.retry_count + 1}).",
        )
    )
    db.commit()
    db.refresh(doc)

    job_queue.enqueue(doc.id)
    return DocumentStatusOut(
        id=doc.id,
        filename=doc.filename,
        status=doc.status,
        stage=doc.stage,
        progress_pct=doc.progress_pct,
        page_count=doc.page_count,
        pages_processed=doc.pages_processed,
        needs_manual_review=doc.needs_manual_review,
        error_code=doc.error_code,
        error_message=doc.error_message,
        processing_time_ms=doc.processing_time_ms,
    )


@router.delete("/documents/{document_id}")
def delete_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    fpath = Path(doc.stored_path)
    db.delete(doc)
    db.commit()
    if fpath.exists():
        try:
            fpath.unlink()
        except OSError:
            pass
    return {"deleted": True, "id": document_id}


@router.post("/settings/api-keys")
def configure_api_keys(payload: ApiKeyConfigRequest):
    """Save Gemini / Groq free API keys at runtime without requiring a server restart."""
    update_runtime_api_keys(gemini_key=payload.gemini_api_key, groq_key=payload.groq_api_key)
    return {
        "updated": True,
        "gemini_configured": bool(settings.gemini_api_key.strip()),
        "groq_configured": bool(settings.groq_api_key.strip()),
    }


@router.get("/analytics")
def get_executive_analytics(db: Session = Depends(get_db)):
    """Executive BPO & Financial Intelligence Analytics (STP rate, vendor spend, error breakdown, stage latency)."""
    return build_executive_analytics(db)


@router.get("/benchmark")
def get_evaluation_benchmark():
    """Return actual measured 24-document labeled benchmark metrics for in-app visualization."""
    return load_benchmark_metrics()


@router.post("/documents/ask")
def ask_rag_copilot(payload: RagQuestionRequest, db: Session = Depends(get_db)):
    """Grounded RAG Q&A Copilot answering financial and audit questions with source citations."""
    return answer_document_question(db=db, question=payload.question)


@router.post("/documents/bulk-action")
def execute_bulk_action(payload: BulkActionRequest, db: Session = Depends(get_db)):
    """Enterprise batch operations across multiple selected documents (reprocess, delete, approve)."""
    if not payload.document_ids:
        raise HTTPException(status_code=400, detail="No document IDs selected.")

    affected = 0
    docs = db.query(Document).filter(Document.id.in_(payload.document_ids)).all()
    if payload.action == "delete":
        for doc in docs:
            fpath = Path(doc.stored_path)
            db.delete(doc)
            affected += 1
            if fpath.exists():
                try:
                    fpath.unlink()
                except OSError:
                    pass
        db.commit()
    elif payload.action == "reprocess":
        for doc in docs:
            if Path(doc.stored_path).exists():
                doc.retry_count = (doc.retry_count or 0) + 1
                doc.status = "QUEUED"
                doc.stage = "QUEUED"
                doc.progress_pct = 0.0
                doc.error_code = None
                doc.error_message = None
                affected += 1
        db.commit()
        for doc in docs:
            if doc.status == "QUEUED":
                job_queue.enqueue(doc.id)
    elif payload.action == "approve_clean":
        for doc in docs:
            if doc.status == "COMPLETED":
                doc.needs_manual_review = False
                for iss in doc.validation_issues:
                    iss.resolved = True
                db.add(
                    ProcessingLog(
                        document_id=doc.id,
                        stage="BULK_APPROVAL",
                        status="MANUAL_EDIT",
                        message="Bulk-approved by operations reviewer.",
                    )
                )
                affected += 1
        db.commit()
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported bulk action: {payload.action}")

    return {"action": payload.action, "affected_count": affected}
