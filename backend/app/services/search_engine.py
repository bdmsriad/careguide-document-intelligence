from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Document, DocumentChunk, ExtractedInvoice
from app.schemas import DocumentSummaryOut, ExtractedInvoiceOut, LineItemSchema, SearchHitOut, SearchResponseOut

logger = logging.getLogger(__name__)

LOCAL_EMBED_DIM = 384

# Domain concept anchors enabling true semantic synonym recall offline (healthcare, BPO, SaaS, logistics, finance)
_CONCEPT_ANCHORS = {
    "CONCEPT_HEALTHCARE": {
        "healthcare", "medical", "clinical", "nursing", "nurse", "hha", "aide", "caregiver",
        "patient", "homecare", "hospital", "therapy", "rehab", "wellness", "diagnostic", "diagnostics",
        "surgical", "clinic", "oximeter", "blood", "wound", "vital", "vitals", "dressing",
    },
    "CONCEPT_SOFTWARE_CLOUD": {
        "software", "cloud", "saas", "hosting", "server", "aws", "azure", "api", "license",
        "subscription", "devops", "platform", "database", "compute", "cybersecurity", "it",
    },
    "CONCEPT_OFFICE_SUPPLIES": {
        "office", "stationery", "furniture", "printer", "toner", "paper", "desk", "chair", "equipment", "supplies",
    },
    "CONCEPT_REAL_ESTATE": {
        "construction", "property", "rental", "lease", "maintenance", "repair", "hvac", "plumbing", "building", "realty",
    },
    "CONCEPT_LOGISTICS": {
        "shipping", "freight", "delivery", "courier", "transport", "cargo", "warehouse", "dispatch",
    },
    "CONCEPT_TAX_VAT": {
        "tax", "vat", "gst", "levy", "withholding", "taxable", "duty",
    },
    "CONCEPT_FINANCIAL_DOC": {
        "invoice", "receipt", "billing", "statement", "payable", "remittance", "ledger", "voucher",
    },
    "CONCEPT_BPO_ADMIN": {
        "bpo", "outsourcing", "administrative", "scheduling", "coordination", "backoffice", "data", "entry", " staffing",
    },
}

_TOKEN_TO_CONCEPTS: Dict[str, List[str]] = {}
for _cid, _words in _CONCEPT_ANCHORS.items():
    for _w in _words:
        _TOKEN_TO_CONCEPTS.setdefault(_w.strip(), []).append(_cid)


def _local_semantic_embed_single(text: str, dim: int = LOCAL_EMBED_DIM) -> List[float]:
    """
    Fast, deterministic 384-d L2-normalized semantic vectorizer combining:
    - Word unigrams & bigrams
    - Domain concept synonym expansion anchors
    - Character 4-grams (resilient to OCR typos)
    Hashed via signed feature hashing (Weinberger et al.) into dense float32 unit vectors.
    """
    vec = np.zeros(dim, dtype=np.float32)
    low = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if not low:
        return vec.tolist()

    words = re.findall(r"[a-z0-9]+", low)
    features: List[Tuple[str, float]] = []

    for idx, w in enumerate(words[:600]):
        if len(w) < 2:
            continue
        features.append((f"w:{w}", 1.4))
        if idx + 1 < len(words):
            features.append((f"bg:{w}_{words[idx + 1]}", 0.9))
        # Expand domain concept anchors across 12 basis dimensions for strong semantic recall
        for concept in _TOKEN_TO_CONCEPTS.get(w, ()):
            for k in range(12):
                features.append((f"c:{concept}:{k}", 1.35))
        # Prefix stem (4-char) to align morphological variants (e.g. 'nursing' <-> 'nurse', 'medical' <-> 'medicine')
        if len(w) >= 5:
            features.append((f"st:{w[:4]}", 0.65))

    # Character 4-grams on alpha tokens for OCR noise resilience
    compact = re.sub(r"[^a-z0-9 ]", "", low)[:1200]
    for i in range(0, max(0, len(compact) - 3), 3):
        gram = compact[i : i + 4]
        if gram.strip():
            features.append((f"ch:{gram}", 0.14))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h_val = int.from_bytes(digest, "little")
        bucket = h_val % dim
        sign = 1.0 if ((h_val >> 32) & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    # Sublinear TF damping + L2 normalization
    vec = np.sign(vec) * np.log1p(np.abs(vec))
    norm = float(np.linalg.norm(vec))
    if norm > 1e-8:
        vec /= norm
    return [round(float(x), 5) for x in vec]


def embed_texts(texts: List[str], prefer_cloud: bool = True) -> Tuple[List[List[float]], str]:
    """
    Generate vector embeddings using Google Gemini Embedding API when configured,
    falling back seamlessly to our local 384-d semantic concept embedder.
    """
    if not texts:
        return [], "local-semantic-v1"

    if prefer_cloud and settings.gemini_api_key.strip() and len(texts) <= 64:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key.strip())
            res = client.models.embed_content(
                model=settings.gemini_embedding_model,
                contents=[t[:6000] for t in texts],
            )
            vectors: List[List[float]] = []
            for emb in res.embeddings:
                arr = np.array(emb.values, dtype=np.float32)
                nrm = float(np.linalg.norm(arr))
                if nrm > 1e-8:
                    arr /= nrm
                vectors.append([round(float(v), 5) for v in arr])
            if len(vectors) == len(texts):
                return vectors, settings.gemini_embedding_model
        except Exception as exc:
            logger.warning("Gemini embedding call fell back to local semantic embedder: %s", exc)

    return [_local_semantic_embed_single(t) for t in texts], "local-semantic-v1"


def build_invoice_summary_text(doc: Document, inv: Optional[ExtractedInvoice]) -> str:
    """Create a rich semantic summary chunk combining structured metadata and line items."""
    parts = [f"Document: {doc.filename} ({doc.file_type.upper()})"]
    if inv:
        if inv.invoice_number:
            parts.append(f"Invoice Number: {inv.invoice_number}")
        if inv.invoice_date:
            parts.append(f"Invoice Date: {inv.invoice_date}")
        if inv.supplier_name:
            parts.append(f"Supplier / Vendor: {inv.supplier_name}")
        if inv.customer_name:
            parts.append(f"Customer / Client: {inv.customer_name}")
        if inv.total is not None:
            parts.append(f"Total: {inv.currency or ''} {inv.total:.2f} (Subtotal: {inv.subtotal}, Tax: {inv.tax})")
        if inv.line_items:
            li_desc = "; ".join(
                f"{li.description or 'Item'} ({li.amount})" for li in inv.line_items if li.description or li.amount
            )
            if li_desc:
                parts.append(f"Line Items: {li_desc}")
    if doc.needs_manual_review:
        issue_msgs = "; ".join(iss.rule_code + " " + iss.message for iss in doc.validation_issues)
        if issue_msgs:
            parts.append(f"Validation Flags: {issue_msgs}")
    return "\n".join(parts)


def serialize_document_summary(doc: Document) -> DocumentSummaryOut:
    inv_out: Optional[ExtractedInvoiceOut] = None
    if doc.extracted_invoice:
        inv = doc.extracted_invoice
        try:
            uncertain = json.loads(inv.uncertain_fields_json) if inv.uncertain_fields_json else []
        except Exception:
            uncertain = []
        try:
            extra_recs = json.loads(inv.extra_records_json) if inv.extra_records_json else []
        except Exception:
            extra_recs = []

        inv_out = ExtractedInvoiceOut(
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
            confidence_score=inv.confidence_score,
            extraction_method=inv.extraction_method,
            uncertain_fields=uncertain,
            extra_records=extra_recs,
            notes=inv.notes,
            manually_corrected=inv.manually_corrected,
            corrected_by=inv.corrected_by,
            corrected_at=inv.corrected_at,
        )

    unresolved = [i for i in doc.validation_issues if not i.resolved]
    err_count = sum(1 for i in unresolved if i.severity == "ERROR")

    risk_score = 100 if doc.status == "FAILED" else 0
    risk_level = "HIGH" if doc.status == "FAILED" else "LOW"
    if doc.structured_metadata_json:
        try:
            ra = json.loads(doc.structured_metadata_json).get("risk_analysis")
            if ra:
                risk_score = int(ra.get("risk_score", 0))
                risk_level = str(ra.get("risk_level", "LOW"))
        except Exception:
            pass

    return DocumentSummaryOut(
        id=doc.id,
        filename=doc.filename,
        file_type=doc.file_type,
        file_size=doc.file_size,
        page_count=doc.page_count,
        pages_processed=doc.pages_processed,
        status=doc.status,
        stage=doc.stage,
        progress_pct=doc.progress_pct,
        extraction_mode=doc.extraction_mode,
        ocr_confidence=doc.ocr_confidence,
        image_quality_score=doc.image_quality_score,
        needs_manual_review=doc.needs_manual_review,
        error_code=doc.error_code,
        error_message=doc.error_message,
        retry_count=doc.retry_count,
        processing_time_ms=doc.processing_time_ms,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        invoice=inv_out,
        issue_count=len(unresolved),
        error_issue_count=err_count,
        risk_score=risk_score,
        risk_level=risk_level,
    )


def search_documents(
    db: Session,
    query: str = "",
    mode: str = "hybrid",  # hybrid | semantic | keyword
    status: Optional[str] = None,
    needs_manual_review: Optional[bool] = None,
    file_type: Optional[str] = None,
    currency: Optional[str] = None,
    supplier: Optional[str] = None,
    customer: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_total: Optional[float] = None,
    max_total: Optional[float] = None,
    limit: int = 30,
) -> SearchResponseOut:
    """
    Task 5 Hybrid Search Engine supporting structured metadata filtering,
    exact/BM25-style keyword scoring, and cosine vector semantic search.
    """
    q_sql = db.query(Document)
    if status:
        q_sql = q_sql.filter(Document.status == status.upper())
    if needs_manual_review is not None:
        q_sql = q_sql.filter(Document.needs_manual_review == needs_manual_review)
    if file_type:
        q_sql = q_sql.filter(Document.file_type == file_type.lower())

    candidate_docs: List[Document] = q_sql.order_by(Document.created_at.desc()).all()

    # Structured invoice-level filters
    filtered_docs: List[Document] = []
    for doc in candidate_docs:
        inv = doc.extracted_invoice
        if currency and (not inv or (inv.currency or "").upper() != currency.upper()):
            continue
        if supplier and (not inv or supplier.lower() not in (inv.supplier_name or "").lower()):
            continue
        if customer and (not inv or customer.lower() not in (inv.customer_name or "").lower()):
            continue
        if date_from and (not inv or not inv.invoice_date or inv.invoice_date < date_from):
            continue
        if date_to and (not inv or not inv.invoice_date or inv.invoice_date > date_to):
            continue
        if min_total is not None and (not inv or inv.total is None or inv.total < min_total):
            continue
        if max_total is not None and (not inv or inv.total is None or inv.total > max_total):
            continue
        filtered_docs.append(doc)

    clean_q = (query or "").strip()
    if not clean_q:
        hits = [
            SearchHitOut(
                document=serialize_document_summary(d),
                score=1.0,
                keyword_score=1.0,
                semantic_score=0.0,
                matched_snippet=(d.raw_text or "")[:200] or None,
                matched_section="Metadata Filter",
            )
            for d in filtered_docs[:limit]
        ]
        return SearchResponseOut(
            query="",
            mode=mode,
            total=len(hits),
            embedding_backend=settings.gemini_embedding_model if settings.gemini_api_key else "local-semantic-v1",
            results=hits,
        )

    # Compute query embeddings (both cloud if active AND local so chunks from either backend match seamlessly)
    local_q_vec = np.array(_local_semantic_embed_single(clean_q), dtype=np.float32)
    cloud_q_vec: Optional[np.ndarray] = None
    active_backend = "local-semantic-v1"
    if mode in ("hybrid", "semantic") and settings.gemini_api_key.strip():
        vecs, model_used = embed_texts([clean_q], prefer_cloud=True)
        if vecs and model_used != "local-semantic-v1":
            cloud_q_vec = np.array(vecs[0], dtype=np.float32)
            active_backend = model_used

    q_terms = [t for t in re.findall(r"[a-z0-9\-]+", clean_q.lower()) if len(t) >= 2]
    q_low = clean_q.lower()

    scored_hits: List[SearchHitOut] = []

    for doc in filtered_docs:
        kw_score = 0.0
        best_kw_snippet: Optional[str] = None
        inv = doc.extracted_invoice

        if mode in ("hybrid", "keyword"):
            meta_blob = " ".join(
                filter(
                    None,
                    [
                        doc.filename,
                        inv.invoice_number if inv else None,
                        inv.supplier_name if inv else None,
                        inv.customer_name if inv else None,
                        inv.invoice_date if inv else None,
                        inv.currency if inv else None,
                        " ".join((li.description or "") for li in (inv.line_items if inv else [])),
                    ],
                )
            ).lower()
            raw_low = (doc.raw_text or "").lower()

            if q_low in meta_blob:
                kw_score += 1.0
            elif q_low in raw_low:
                kw_score += 0.8

            if q_terms:
                meta_matches = sum(1 for t in q_terms if t in meta_blob)
                body_matches = sum(1 for t in q_terms if t in raw_low)
                kw_score += 0.55 * (meta_matches / len(q_terms)) + 0.35 * (body_matches / len(q_terms))

            kw_score = round(min(1.0, kw_score), 4)
            if kw_score > 0:
                best_kw_snippet = _extract_matching_snippet(doc.raw_text or meta_blob, clean_q, q_terms)

        sem_score = 0.0
        best_sem_snippet: Optional[str] = None
        best_sem_section: Optional[str] = None

        if mode in ("hybrid", "semantic") and doc.chunks:
            for ch in doc.chunks:
                if not ch.embedding_json:
                    continue
                try:
                    c_vec = np.array(json.loads(ch.embedding_json), dtype=np.float32)
                except Exception:
                    continue

                if ch.embedding_model == "local-semantic-v1" and c_vec.shape[0] == local_q_vec.shape[0]:
                    sim = float(np.dot(local_q_vec, c_vec))
                elif cloud_q_vec is not None and c_vec.shape[0] == cloud_q_vec.shape[0]:
                    sim = float(np.dot(cloud_q_vec, c_vec))
                else:
                    # Re-embed chunk text on the fly locally if dimension mismatch
                    fallback_c = np.array(_local_semantic_embed_single(ch.chunk_text), dtype=np.float32)
                    sim = float(np.dot(local_q_vec, fallback_c))

                if sim > sem_score:
                    sem_score = sim
                    best_sem_snippet = ch.chunk_text[:240].replace("\n", " ")
                    best_sem_section = ch.page_or_sheet

            sem_score = round(max(0.0, min(1.0, sem_score)), 4)

        if mode == "keyword":
            final_score = kw_score
            min_threshold = 0.05
        elif mode == "semantic":
            final_score = sem_score
            min_threshold = 0.14
        else:
            final_score = round(0.55 * kw_score + 0.45 * sem_score + (0.12 if (kw_score > 0.2 and sem_score > 0.2) else 0.0), 4)
            final_score = min(1.0, final_score)
            min_threshold = 0.10

        if final_score >= min_threshold:
            scored_hits.append(
                SearchHitOut(
                    document=serialize_document_summary(doc),
                    score=final_score,
                    keyword_score=kw_score,
                    semantic_score=sem_score,
                    matched_snippet=best_kw_snippet or best_sem_snippet or (doc.raw_text or "")[:200],
                    matched_section=best_sem_section or "Document Body",
                )
            )

    scored_hits.sort(key=lambda h: h.score, reverse=True)
    trimmed = scored_hits[:limit]

    return SearchResponseOut(
        query=clean_q,
        mode=mode,
        total=len(trimmed),
        embedding_backend=active_backend,
        results=trimmed,
    )


def _extract_matching_snippet(text: str, query: str, terms: List[str]) -> str:
    if not text:
        return ""
    low = text.lower()
    pos = low.find(query.lower())
    if pos == -1:
        for t in terms:
            pos = low.find(t)
            if pos != -1:
                break
    if pos == -1:
        return text[:220].replace("\n", " ").strip()
    start = max(0, pos - 70)
    end = min(len(text), pos + 150)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return prefix + text[start:end].replace("\n", " ").strip() + suffix
