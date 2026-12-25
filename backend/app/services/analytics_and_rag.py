from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.config import ROOT_DIR, settings
from app.models import Document, ProcessingLog, ValidationIssue
from app.services.search_engine import search_documents

logger = logging.getLogger(__name__)

RAG_SYSTEM_PROMPT = """You are CareGuide's Financial Document Intelligence Copilot.
Answer the user's question strictly using ONLY the retrieved document records and financial summaries provided below.
Rules:
1. Cite source filenames in brackets like [01_clinical_supplies_digital.pdf] whenever referencing a document or amount.
2. Never invent numbers, vendors, or dates not present in the context.
3. Keep answers concise, structured with bullet points when listing multiple invoices, and highlight any validation flags or cross-verification discrepancies.
"""


def build_executive_analytics(db: Session) -> Dict[str, Any]:
    docs = db.query(Document).all()
    completed = [d for d in docs if d.status == "COMPLETED"]
    auto_verified = [d for d in completed if not d.needs_manual_review]

    stp_rate = round((len(auto_verified) / len(completed)) * 100.0, 1) if completed else 0.0
    confs = [d.extracted_invoice.confidence_score for d in completed if d.extracted_invoice]
    avg_conf = round((sum(confs) / len(confs)) * 100.0, 1) if confs else 0.0

    spend_by_currency: Dict[str, Dict[str, float]] = {}
    supplier_map: Dict[str, Dict[str, Any]] = {}
    mode_breakdown: Dict[str, int] = defaultdict(int)

    for d in completed:
        if d.extraction_mode:
            mode_breakdown[d.extraction_mode] += 1
        inv = d.extracted_invoice
        if not inv:
            continue
        curr = (inv.currency or "USD").upper()
        tot = float(inv.total or 0.0)
        tax = float(inv.tax or 0.0)

        c_bucket = spend_by_currency.setdefault(curr, {"total_spend": 0.0, "total_tax": 0.0, "invoice_count": 0})
        c_bucket["total_spend"] = round(c_bucket["total_spend"] + tot, 2)
        c_bucket["total_tax"] = round(c_bucket["total_tax"] + tax, 2)
        c_bucket["invoice_count"] += 1

        sup = (inv.supplier_name or "Unspecified Supplier").strip()
        s_bucket = supplier_map.setdefault(
            sup, {"supplier_name": sup, "invoice_count": 0, "total_spend": 0.0, "currency": curr}
        )
        s_bucket["invoice_count"] += 1
        s_bucket["total_spend"] = round(s_bucket["total_spend"] + tot, 2)

    top_suppliers = sorted(supplier_map.values(), key=lambda x: x["total_spend"], reverse=True)[:8]

    issues = db.query(ValidationIssue).filter(ValidationIssue.resolved.is_(False)).all()
    rule_counts: Dict[str, Dict[str, Any]] = {}
    for iss in issues:
        b = rule_counts.setdefault(
            iss.rule_code, {"rule_code": iss.rule_code, "severity": iss.severity, "count": 0}
        )
        b["count"] += 1
    validation_breakdown = sorted(rule_counts.values(), key=lambda x: x["count"], reverse=True)

    logs = db.query(ProcessingLog).filter(ProcessingLog.duration_ms.is_not(None)).all()
    stage_totals: Dict[str, List[float]] = defaultdict(list)
    for lg in logs:
        if lg.stage in ("EXTRACTING_TEXT_OCR", "AI_EXTRACTION", "DATA_VALIDATION", "VECTOR_INDEXING"):
            stage_totals[lg.stage].append(float(lg.duration_ms or 0.0))

    stage_latency = {
        st: round(sum(vals) / len(vals), 1) for st, vals in stage_totals.items() if vals
    }

    return {
        "total_documents": len(docs),
        "completed_documents": len(completed),
        "straight_through_processing_pct": stp_rate,
        "average_confidence_pct": avg_conf,
        "spend_by_currency": spend_by_currency,
        "top_suppliers": top_suppliers,
        "validation_rule_breakdown": validation_breakdown,
        "stage_latency_ms": stage_latency,
        "extraction_mode_breakdown": dict(mode_breakdown),
    }


def load_benchmark_metrics() -> Dict[str, Any]:
    metrics_path = ROOT_DIR / "data" / "eval_dataset" / "evaluation_metrics.json"
    if metrics_path.exists():
        try:
            return json.loads(metrics_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed reading benchmark JSON: %s", exc)
    return {"available": False}


def answer_document_question(db: Session, question: str) -> Dict[str, Any]:
    """
    RAG Document Intelligence Copilot: retrieves top semantic/hybrid document chunks & structured metadata,
    returns a cited answer (powered by Gemini 2.5 Flash when active, or deterministic financial RAG offline).
    """
    clean_q = (question or "").strip()
    if not clean_q:
        return {
            "question": "",
            "answer": "Please enter a question about your uploaded invoices, vendors, totals, or validation issues.",
            "engine": "rag-copilot",
            "citations": [],
        }

    search_res = search_documents(db=db, query=clean_q, mode="hybrid", limit=6)
    hits = search_res.results

    # If broad analytical query didn't match narrow keywords, include all completed docs as context
    all_completed = db.query(Document).filter(Document.status == "COMPLETED").order_by(Document.created_at.desc()).limit(12).all()

    citations = [
        {
            "document_id": h.document.id,
            "filename": h.document.filename,
            "invoice_number": h.document.invoice.invoice_number if h.document.invoice else None,
            "supplier_name": h.document.invoice.supplier_name if h.document.invoice else None,
            "total": h.document.invoice.total if h.document.invoice else None,
            "currency": h.document.invoice.currency if h.document.invoice else None,
            "relevance_pct": round(h.score * 100.0, 1),
            "snippet": h.matched_snippet,
        }
        for h in hits[:5]
    ]

    context_blocks: List[str] = []
    seen_ids = set()
    for h in hits:
        d = h.document
        seen_ids.add(d.id)
        inv = d.invoice
        context_blocks.append(
            f"- File: [{d.filename}] | Type: {d.file_type.upper()} | Invoice#: {inv.invoice_number if inv else 'null'} "
            f"| Date: {inv.invoice_date if inv else 'null'} | Supplier: {inv.supplier_name if inv else 'null'} "
            f"| Customer: {inv.customer_name if inv else 'null'} | Subtotal: {inv.subtotal if inv else 'null'} "
            f"| Tax: {inv.tax if inv else 'null'} | Total: {inv.currency if inv else ''} {inv.total if inv else 'null'} "
            f"| NeedsReview: {d.needs_manual_review} ({d.issue_count} flags) | Snippet: {h.matched_snippet or ''}"
        )

    for doc in all_completed:
        if doc.id in seen_ids:
            continue
        inv = doc.extracted_invoice
        issues_txt = "; ".join(f"{i.rule_code}: {i.message}" for i in doc.validation_issues if not i.resolved)
        context_blocks.append(
            f"- File: [{doc.filename}] | Invoice#: {inv.invoice_number if inv else 'null'} "
            f"| Supplier: {inv.supplier_name if inv else 'null'} | Total: {inv.currency if inv else ''} {inv.total if inv else 'null'} "
            f"| NeedsReview: {doc.needs_manual_review} | Issues: {issues_txt or 'None'}"
        )

    if not context_blocks:
        return {
            "question": clean_q,
            "answer": "No processed documents are currently in the database. Upload invoices or click 'Load 5-File Demo Pack' first.",
            "engine": "rag-copilot",
            "citations": [],
        }

    if settings.gemini_api_key.strip():
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key.strip())
            prompt = f"RETRIEVED DOCUMENT RECORDS:\n" + "\n".join(context_blocks) + f"\n\nUSER QUESTION: {clean_q}"
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=RAG_SYSTEM_PROMPT,
                    temperature=0.1,
                ),
            )
            if resp.text:
                return {
                    "question": clean_q,
                    "answer": resp.text.strip(),
                    "engine": f"Gemini RAG ({settings.gemini_model})",
                    "citations": citations,
                }
        except Exception as exc:
            logger.warning("Gemini RAG copilot fell back to deterministic synthesizer: %s", exc)

    # Deterministic Zero-Hallucination Financial RAG Synthesizer
    answer_text = _synthesize_deterministic_rag_answer(clean_q, all_completed, hits)
    if not citations and all_completed:
        citations = [
            {
                "document_id": d.id,
                "filename": d.filename,
                "invoice_number": d.extracted_invoice.invoice_number if d.extracted_invoice else None,
                "supplier_name": d.extracted_invoice.supplier_name if d.extracted_invoice else None,
                "total": d.extracted_invoice.total if d.extracted_invoice else None,
                "currency": d.extracted_invoice.currency if d.extracted_invoice else None,
                "relevance_pct": 100.0,
                "snippet": (d.raw_text or "")[:180],
            }
            for d in all_completed[:4]
        ]

    return {
        "question": clean_q,
        "answer": answer_text,
        "engine": "Deterministic Grounded Financial RAG",
        "citations": citations,
    }


def _synthesize_deterministic_rag_answer(question: str, all_docs: List[Document], hits: List[Any]) -> str:
    ql = question.lower()
    lines: List[str] = []

    if any(k in ql for k in ("discrepanc", "error", "mismatch", "review", "flag", "invalid", "duplicate", "missing")):
        flagged = [d for d in all_docs if d.needs_manual_review]
        if not flagged:
            return "All processed documents passed financial validation with zero active discrepancies or missing required fields."
        lines.append(f"Found {len(flagged)} document(s) flagged for manual review:")
        for d in flagged:
            inv_num = d.extracted_invoice.invoice_number if d.extracted_invoice else None
            reasons = "; ".join(f"{i.rule_code} ({i.message})" for i in d.validation_issues if not i.resolved)
            lines.append(f"• [{d.filename}] (Invoice: {inv_num or 'null'}) — {reasons or 'Low confidence / manual check'}")
        return "\n".join(lines)

    if any(k in ql for k in ("total", "spend", "sum", "how much", "summary", "overview", "vendor", "supplier")):
        total_usd = 0.0
        lines.append(f"Financial summary across {len(all_docs)} completed document(s):")
        for d in all_docs:
            inv = d.extracted_invoice
            if not inv:
                continue
            amt = float(inv.total or 0.0)
            if (inv.currency or "USD").upper() == "USD":
                total_usd += amt
            status_tag = "Flagged for Review" if d.needs_manual_review else "Verified Clean"
            lines.append(
                f"• [{d.filename}] — {inv.supplier_name or 'Unknown Vendor'} | Invoice #{inv.invoice_number or 'null'} "
                f"| {inv.currency or 'USD'} {amt:,.2f} ({status_tag})"
            )
        lines.append(f"\nCombined USD Volume across listed records: USD {total_usd:,.2f}.")
        return "\n".join(lines)

    if hits:
        lines.append(f"Top {min(4, len(hits))} matching document(s) for '{question}':")
        for h in hits[:4]:
            d = h.document
            inv = d.invoice
            lines.append(
                f"• [{d.filename}] (Relevance {round(h.score * 100)}%) — Supplier: {inv.supplier_name if inv else 'null'}, "
                f"Invoice #: {inv.invoice_number if inv else 'null'}, Total: {inv.currency if inv else ''} "
                f"{inv.total if inv else 'null'}."
            )
        return "\n".join(lines)

    return "No matching records were found for that query. Try asking about total spend, flagged discrepancies, missing fields, or specific vendors."
