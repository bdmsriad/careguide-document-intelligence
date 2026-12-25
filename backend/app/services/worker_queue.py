from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Set

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import (
    Document,
    DocumentChunk,
    ExtractedInvoice,
    InvoiceLineItem,
    ProcessingLog,
    SystemPolicy,
)
from app.services.ai_extractor import extract_invoice_information
from app.services.document_processor import DocumentProcessingError, process_document_file
from app.services.search_engine import build_invoice_summary_text, embed_texts
from app.services.validator import compute_fraud_and_anomaly_risk, validate_extracted_document
from app.services.webhook_dispatcher import dispatch_webhooks_for_document

logger = logging.getLogger(__name__)


class BackgroundJobQueue:
    """
    Task 4 Persistent Asynchronous Worker Pool for heavy OCR, 1000-page PDF parsing,
    LLM JSON extraction, data validation, and vector indexing.
    """

    def __init__(self, max_workers: int = 3):
        self._max_workers = max(1, max_workers)
        self._executor: ThreadPoolExecutor | None = None
        self._active_ids: Set[str] = set()
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="doc-intel-worker"
                )
        self.recover_pending_jobs()

    def shutdown(self) -> None:
        with self._lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False)
                self._executor = None

    def enqueue(self, document_id: str) -> bool:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="doc-intel-worker"
                )
            if document_id in self._active_ids:
                return False
            self._active_ids.add(document_id)
            self._executor.submit(self._worker_entry, document_id)
            return True

    def active_count(self) -> int:
        with self._lock:
            return len(self._active_ids)

    def recover_pending_jobs(self) -> None:
        """Resume any QUEUED or interrupted PROCESSING documents on startup."""
        db = SessionLocal()
        try:
            pending = db.query(Document).filter(Document.status.in_(["QUEUED", "PROCESSING"])).all()
            for doc in pending:
                doc.status = "QUEUED"
                doc.stage = "QUEUED"
                db.commit()
                self.enqueue(doc.id)
        except Exception as exc:
            logger.warning("Pending job recovery skipped: %s", exc)
        finally:
            db.close()

    def _worker_entry(self, document_id: str) -> None:
        try:
            process_document_pipeline(document_id)
        except Exception as exc:
            logger.exception("Unhandled worker failure for document %s: %s", document_id, exc)
        finally:
            with self._lock:
                self._active_ids.discard(document_id)


job_queue = BackgroundJobQueue(max_workers=settings.worker_concurrency)


def _add_log(
    db: Session,
    document_id: str,
    stage: str,
    status: str,
    message: str,
    duration_ms: float | None = None,
) -> None:
    db.add(
        ProcessingLog(
            document_id=document_id,
            stage=stage,
            status=status,
            message=message,
            duration_ms=round(duration_ms, 2) if duration_ms is not None else None,
        )
    )
    db.commit()


def process_document_pipeline(document_id: str) -> None:
    """
    Full 5-stage Document Intelligence Pipeline executed per document job:
    1. File Validation -> 2. Text/OCR/Spreadsheet Parsing -> 3. AI JSON Extraction
    -> 4. Financial & Cross-Document Validation -> 5. Semantic Vector Indexing.
    """
    t0 = time.perf_counter()
    db = SessionLocal()
    try:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return

        # Clear old extraction artifacts when reprocessing a job
        if doc.extracted_invoice:
            db.delete(doc.extracted_invoice)
        for old_issue in list(doc.validation_issues):
            db.delete(old_issue)
        for old_chunk in list(doc.chunks):
            db.delete(old_chunk)
        db.commit()

        doc.status = "PROCESSING"
        doc.stage = "VALIDATING_FILE"
        doc.progress_pct = 5.0
        doc.error_code = None
        doc.error_message = None
        doc.pages_processed = 0
        db.commit()
        _add_log(db, doc.id, "VALIDATING_FILE", "INFO", f"Started processing '{doc.filename}' ({doc.file_size} bytes).")

        # === Stage 1: Document Parsing & OCR ===
        doc.stage = "EXTRACTING_TEXT_OCR"
        doc.progress_pct = 12.0
        db.commit()

        stage1_start = time.perf_counter()

        def _on_progress(done: int, total: int, note: str) -> None:
            pct = 12.0 + 45.0 * (done / max(1, total))
            doc.page_count = total
            doc.pages_processed = done
            doc.progress_pct = round(min(57.0, pct), 1)
            db.commit()

        processed = process_document_file(
            Path(doc.stored_path),
            original_filename=doc.filename,
            progress_cb=_on_progress,
        )
        stage1_ms = (time.perf_counter() - stage1_start) * 1000.0

        doc.extraction_mode = processed.extraction_mode
        doc.page_count = processed.page_count
        doc.pages_processed = processed.page_count
        doc.raw_text = processed.raw_text
        doc.ocr_confidence = processed.ocr_confidence
        doc.image_quality_score = processed.image_quality_score
        doc.structured_metadata_json = json.dumps(processed.metadata)
        doc.progress_pct = 60.0
        db.commit()

        _add_log(
            db,
            doc.id,
            "EXTRACTING_TEXT_OCR",
            "SUCCESS",
            f"Completed {processed.extraction_mode} across {processed.page_count} page(s)/sheet(s) "
            f"({len(processed.raw_text)} chars extracted).",
            duration_ms=stage1_ms,
        )

        # === Stage 2: AI Information Extraction ===
        doc.stage = "AI_EXTRACTION"
        doc.progress_pct = 65.0
        db.commit()

        stage2_start = time.perf_counter()
        policy_row = db.query(SystemPolicy).filter(SystemPolicy.id == "default").first()
        vision_on = bool(policy_row.enable_multimodal_vision) if policy_row else True
        if policy_row and policy_row.gemini_model:
            settings.gemini_model = policy_row.gemini_model
        extraction, method_used, extra_records = extract_invoice_information(
            processed,
            source_file_path=Path(doc.stored_path),
            enable_vision=vision_on,
        )
        stage2_ms = (time.perf_counter() - stage2_start) * 1000.0

        inv_model = ExtractedInvoice(
            document_id=doc.id,
            invoice_number=extraction.invoice_number,
            invoice_date=extraction.invoice_date,
            supplier_name=extraction.supplier_name,
            customer_name=extraction.customer_name,
            subtotal=extraction.subtotal,
            tax=extraction.tax,
            total=extraction.total,
            currency=extraction.currency,
            confidence_score=extraction.confidence_score,
            extraction_method=method_used,
            uncertain_fields_json=json.dumps(extraction.uncertain_fields),
            extra_records_json=json.dumps(extra_records) if extra_records else None,
            notes=extraction.notes,
        )
        db.add(inv_model)
        db.flush()

        for idx, item in enumerate(extraction.line_items):
            db.add(
                InvoiceLineItem(
                    invoice_id=inv_model.id,
                    line_index=idx,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    amount=item.amount,
                )
            )
        doc.progress_pct = 78.0
        db.commit()

        _add_log(
            db,
            doc.id,
            "AI_EXTRACTION",
            "SUCCESS",
            f"Extracted structured JSON via '{method_used}' (Invoice: {extraction.invoice_number or 'N/A'}, "
            f"Total: {extraction.currency or ''} {extraction.total if extraction.total is not None else 'N/A'}, "
            f"{len(extraction.line_items)} line item(s), confidence={extraction.confidence_score:.2f}).",
            duration_ms=stage2_ms,
        )

        # === Stage 3: Financial & Cross-Document Validation ===
        doc.stage = "DATA_VALIDATION"
        doc.progress_pct = 84.0
        db.commit()

        stage3_start = time.perf_counter()
        issues, needs_review = validate_extracted_document(db, doc, extraction)
        for iss in issues:
            db.add(iss)
        risk_analysis = compute_fraud_and_anomaly_risk(db, doc, extraction, issues)
        meta_dict = dict(processed.metadata)
        meta_dict["risk_analysis"] = risk_analysis
        doc.structured_metadata_json = json.dumps(meta_dict)
        doc.needs_manual_review = needs_review
        doc.progress_pct = 90.0
        db.commit()
        stage3_ms = (time.perf_counter() - stage3_start) * 1000.0

        err_cnt = sum(1 for i in issues if i.severity == "ERROR")
        warn_cnt = sum(1 for i in issues if i.severity == "WARNING")
        _add_log(
            db,
            doc.id,
            "DATA_VALIDATION",
            "WARNING" if needs_review else "SUCCESS",
            f"Validation finished: {err_cnt} error(s), {warn_cnt} warning(s). "
            f"Manual review required: {'YES' if needs_review else 'NO'}.",
            duration_ms=stage3_ms,
        )

        # === Stage 4: Vector Embedding & Search Indexing ===
        doc.stage = "VECTOR_INDEXING"
        doc.progress_pct = 93.0
        db.commit()
        db.refresh(doc)

        stage4_start = time.perf_counter()
        summary_chunk_text = build_invoice_summary_text(doc, doc.extracted_invoice)
        # Cap indexed chunks per document to keep 1000-page PDF indexing sub-second while covering full span
        raw_chunks = processed.chunks
        if len(raw_chunks) > 80:
            step = max(1, len(raw_chunks) // 80)
            sampled_chunks = raw_chunks[::step][:80]
        else:
            sampled_chunks = raw_chunks

        texts_to_embed = [summary_chunk_text] + [c.text for c in sampled_chunks]
        # Use fast local semantic embedder automatically when > 20 chunks to prevent rate-limiting on 1000-page PDFs
        prefer_cloud = len(texts_to_embed) <= 20
        vectors, emb_model = embed_texts(texts_to_embed, prefer_cloud=prefer_cloud)

        db.add(
            DocumentChunk(
                document_id=doc.id,
                chunk_index=0,
                page_or_sheet="Structured Summary",
                chunk_text=summary_chunk_text,
                embedding_json=json.dumps(vectors[0]),
                embedding_model=emb_model,
            )
        )
        for idx, ch in enumerate(sampled_chunks, start=1):
            db.add(
                DocumentChunk(
                    document_id=doc.id,
                    chunk_index=idx,
                    page_or_sheet=ch.page_or_sheet,
                    chunk_text=ch.text,
                    embedding_json=json.dumps(vectors[idx]),
                    embedding_model=emb_model,
                )
            )
        stage4_ms = (time.perf_counter() - stage4_start) * 1000.0

        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        doc.status = "COMPLETED"
        doc.stage = "COMPLETED"
        doc.progress_pct = 100.0
        doc.processing_time_ms = total_ms
        db.commit()

        _add_log(
            db,
            doc.id,
            "VECTOR_INDEXING",
            "SUCCESS",
            f"Indexed {len(texts_to_embed)} semantic vector chunk(s) using '{emb_model}'. Total pipeline time: {total_ms:.0f} ms.",
            duration_ms=stage4_ms,
        )
        dispatch_webhooks_for_document(doc.id)

    except DocumentProcessingError as dpe:
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        db.rollback()
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            doc.status = "FAILED"
            doc.stage = "FAILED"
            doc.extraction_mode = "failed"
            doc.error_code = dpe.code
            doc.error_message = dpe.message
            doc.needs_manual_review = True
            doc.processing_time_ms = total_ms
            db.commit()
            _add_log(db, doc.id, "FAILED", "ERROR", f"[{dpe.code}] {dpe.message}", duration_ms=total_ms)
    except Exception as exc:
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        logger.exception("Pipeline error for document %s", document_id)
        db.rollback()
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            doc.status = "FAILED"
            doc.stage = "FAILED"
            doc.extraction_mode = "failed"
            doc.error_code = "INTERNAL_PIPELINE_ERROR"
            doc.error_message = str(exc)
            doc.needs_manual_review = True
            doc.processing_time_ms = total_ms
            db.commit()
            _add_log(db, doc.id, "FAILED", "ERROR", f"Unexpected error: {exc}", duration_ms=total_ms)
    finally:
        db.close()
