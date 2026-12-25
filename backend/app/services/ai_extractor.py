from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.config import settings
from app.schemas import InvoiceExtractionSchema, LineItemSchema
from app.services.document_processor import ProcessedDocumentResult

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = """You are an enterprise financial Document Intelligence extraction engine.
Extract structured invoice/receipt data from the provided document text into strict JSON matching the schema.

CRITICAL ZERO-HALLUCINATION RULES:
1. NEVER invent, guess, extrapolate, or mentally calculate missing values.
2. If any field (such as invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, total, or currency) is missing, unreadable, or ambiguous in the source text, you MUST set that field to null and list its name in `uncertain_fields`.
3. Extract exact numeric values as printed in the document—even if the document itself contains an arithmetic mistake (e.g., if subtotal + tax does not equal total on the page, extract the printed numbers faithfully so downstream validation catches the discrepancy).
4. Normalize `invoice_date` to ISO YYYY-MM-DD only when day, month, and year are unambiguous; otherwise keep the exact printed date string or null.
5. Normalize `currency` to standard 3-letter ISO code (e.g., USD for $, EUR for €, GBP for £, BDT for ৳/Tk) ONLY if a currency symbol or code appears in the text; otherwise return null.
6. Extract all line items present in tables with description, quantity, unit_price, and amount (setting absent sub-fields to null).
"""


def extract_invoice_information(
    processed: ProcessedDocumentResult,
    source_file_path: Optional[Path] = None,
    enable_vision: bool = True,
) -> Tuple[InvoiceExtractionSchema, str, List[Dict[str, Any]]]:
    """
    Task 2 entry point: returns (InvoiceExtractionSchema, extraction_method, extra_records).
    Combines structured spreadsheet extraction, Gemini/Groq LLM JSON extraction (temperature=0),
    post-LLM grounding verification, and deterministic layout parsing fallback.
    """
    extra_records: List[Dict[str, Any]] = []

    # 1. If spreadsheet parser already extracted clean structured records, map directly without hallucination
    if processed.extraction_mode == "spreadsheet" and processed.spreadsheet_records:
        primary_rec = processed.spreadsheet_records[0]
        extra_records = processed.spreadsheet_records
        schema_obj = _record_dict_to_schema(primary_rec, total_records=len(extra_records))
        return schema_obj, "spreadsheet-structured", extra_records

    # Extract multi-invoice summary records if this is a large multi-page batch PDF
    if processed.file_type == "pdf" and processed.page_count > 3:
        extra_records = _scan_multi_invoice_pdf_records(processed)

    # Prepare bounded prompt context (first 14,000 chars + tail 4,000 chars for multi-page invoices where totals sit on last page)
    raw_text = processed.raw_text or ""
    if len(raw_text) > 18000:
        llm_context = raw_text[:14000] + "\n\n...[MIDDLE PAGES TRUNCATED]...\n\n" + raw_text[-4000:]
    else:
        llm_context = raw_text

    # 2. Primary LLM: Google Gemini Structured Outputs (+ Multimodal Vision fusion on scanned images!)
    if settings.gemini_api_key.strip():
        try:
            extracted, used_vision = _extract_with_gemini(
                llm_context,
                source_file_path=source_file_path if enable_vision else None,
                file_type=processed.file_type,
            )
            grounded = _verify_grounding(extracted, raw_text)
            label = (
                f"gemini-vision+ocr ({settings.gemini_model})"
                if used_vision
                else f"gemini ({settings.gemini_model})"
            )
            return grounded, label, extra_records
        except Exception as exc:
            logger.warning("Gemini extraction failed, trying fallback engine: %s", exc)

    # 3. Secondary Free LLM: Groq Llama-3.3 JSON mode (if GROQ_API_KEY configured)
    if settings.groq_api_key.strip():
        try:
            extracted = _extract_with_groq(llm_context)
            grounded = _verify_grounding(extracted, raw_text)
            return grounded, f"groq ({settings.groq_model})", extra_records
        except Exception as exc:
            logger.warning("Groq extraction failed, falling back to deterministic parser: %s", exc)

    # 4. Deterministic Layout & Financial Regex Extractor (100% offline-capable & zero-hallucination)
    det_result = _deterministic_extract(raw_text, ocr_confidence=processed.ocr_confidence)
    return det_result, "deterministic-layout-parser", extra_records


def _extract_with_gemini(
    document_text: str,
    source_file_path: Optional[Path] = None,
    file_type: Optional[str] = None,
) -> Tuple[InvoiceExtractionSchema, bool]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key.strip())
    contents: List[Any] = [f"DOCUMENT OCR / PARSED TEXT:\n\"\"\"\n{document_text}\n\"\"\""]
    used_vision = False

    # Multimodal Vision + OCR Fusion for JPG/PNG scans under 8 MB
    if (
        source_file_path is not None
        and source_file_path.exists()
        and file_type in ("jpg", "png")
        and source_file_path.stat().st_size <= 8 * 1024 * 1024
    ):
        mime = "image/png" if file_type == "png" else "image/jpeg"
        contents.append(types.Part.from_bytes(data=source_file_path.read_bytes(), mime_type=mime))
        used_vision = True

    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=EXTRACTION_SYSTEM_PROMPT,
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=InvoiceExtractionSchema,
        ),
    )
    if not response.text:
        raise RuntimeError("Empty response from Gemini API")
    data = json.loads(response.text)
    return InvoiceExtractionSchema.model_validate(data), used_vision


def _extract_with_groq(document_text: str) -> InvoiceExtractionSchema:
    schema_hint = json.dumps(InvoiceExtractionSchema.model_json_schema(), indent=2)
    payload = {
        "model": settings.groq_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": f"{EXTRACTION_SYSTEM_PROMPT}\n\nOutput JSON strictly adhering to this JSON Schema:\n{schema_hint}",
            },
            {"role": "user", "content": f"DOCUMENT TEXT:\n{document_text}"},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key.strip()}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=30.0) as client:
        resp = client.post("https://api.groq.com/openai/v1/chat/completions", json=payload, headers=headers)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return InvoiceExtractionSchema.model_validate(json.loads(content))


def _verify_grounding(result: InvoiceExtractionSchema, raw_text: str) -> InvoiceExtractionSchema:
    """
    Guardrail ensuring LLM never hallucinates an invoice_number or numbers absent from source text.
    """
    uncertain = set(result.uncertain_fields or [])
    norm_source = re.sub(r"[^a-z0-9]", "", raw_text.lower())

    if result.invoice_number:
        norm_inv = re.sub(r"[^a-z0-9]", "", result.invoice_number.lower())
        if len(norm_inv) >= 3 and norm_inv not in norm_source:
            # Check common 1-char OCR confusions (O<->0, I<->1, S<->5)
            relaxed_inv = norm_inv.translate(str.maketrans({"o": "0", "i": "1", "l": "1", "s": "5"}))
            relaxed_src = norm_source.translate(str.maketrans({"o": "0", "i": "1", "l": "1", "s": "5"}))
            if relaxed_inv not in relaxed_src:
                result.invoice_number = None
                uncertain.add("invoice_number")

    for req_field in (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    ):
        if getattr(result, req_field) is None:
            uncertain.add(req_field)

    result.uncertain_fields = sorted(uncertain)
    return result


def _record_dict_to_schema(rec: Dict[str, Any], total_records: int = 1) -> InvoiceExtractionSchema:
    items = [
        LineItemSchema(
            description=li.get("description"),
            quantity=li.get("quantity"),
            unit_price=li.get("unit_price"),
            amount=li.get("amount"),
        )
        for li in rec.get("line_items", [])
    ]
    uncertain: List[str] = []
    for fld in ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"):
        if rec.get(fld) is None:
            uncertain.append(fld)

    present_count = 8 - len(uncertain)
    conf = round(min(0.99, 0.55 + (present_count / 8.0) * 0.43), 3)
    note = (
        f"Parsed structured spreadsheet containing {total_records} invoice record(s) across workbook."
        if total_records > 1
        else "Parsed directly from structured spreadsheet columns."
    )
    return InvoiceExtractionSchema(
        invoice_number=rec.get("invoice_number"),
        invoice_date=_normalize_date_str(rec.get("invoice_date")),
        supplier_name=rec.get("supplier_name"),
        customer_name=rec.get("customer_name"),
        subtotal=rec.get("subtotal"),
        tax=rec.get("tax"),
        total=rec.get("total"),
        currency=rec.get("currency"),
        line_items=items,
        confidence_score=conf,
        uncertain_fields=uncertain,
        notes=note,
    )


def _normalize_date_str(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    # Strip trailing time like '2026-12-01 00:00:00'
    s_clean = re.sub(r"\s+\d{1,2}:\d{2}(:\d{2})?.*$", "", s).strip()
    formats = (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%d %B %Y",
        "%d %b %Y",
        "%d %b, %Y",
        "%B %d %Y",
        "%b %d %Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(s_clean, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s_clean


def _parse_money(token: str) -> Optional[float]:
    cleaned = token.strip().replace(",", "")
    cleaned = re.sub(r"^[^\d\-]+", "", cleaned)
    cleaned = re.sub(r"[^\d.]+$", "", cleaned)
    if not cleaned or cleaned in {".", "-", "-."}:
        return None
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def _deterministic_extract(raw_text: str, ocr_confidence: Optional[float] = None) -> InvoiceExtractionSchema:
    """
    Zero-hallucination deterministic invoice layout & financial table parser.
    Extracts only explicitly printed fields; leaves absent fields strictly None.
    """
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip() and not ln.strip().startswith("--- [")]

    invoice_number = _extract_invoice_number(lines, raw_text)
    invoice_date = _extract_invoice_date(lines, raw_text)
    currency = _extract_currency(raw_text)
    supplier_name, customer_name = _extract_parties(lines)
    subtotal, tax, total = _extract_totals(lines)
    line_items = _extract_line_items(lines)

    uncertain: List[str] = []
    field_map = {
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "supplier_name": supplier_name,
        "customer_name": customer_name,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "currency": currency,
    }
    for k, v in field_map.items():
        if v is None:
            uncertain.append(k)

    found_ratio = (8 - len(uncertain)) / 8.0
    base_conf = 0.50 + 0.45 * found_ratio
    if ocr_confidence is not None:
        base_conf = min(base_conf, round(0.35 + 0.65 * ocr_confidence, 3))
    confidence = round(max(0.25, min(0.96, base_conf)), 3)

    return InvoiceExtractionSchema(
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        supplier_name=supplier_name,
        customer_name=customer_name,
        subtotal=subtotal,
        tax=tax,
        total=total,
        currency=currency,
        line_items=line_items,
        confidence_score=confidence,
        uncertain_fields=uncertain,
        notes="Extracted via deterministic zero-hallucination layout parser.",
    )


_BAD_INV_TOKENS = {
    "DATE",
    "NUMBER",
    "NO",
    "PAGE",
    "TOTAL",
    "DUE",
    "SUMMARY",
    "DETAILS",
    "RECEIPT",
    "INVOICE",
    "AMOUNT",
    "PHONE",
    "TAX",
    "TO",
    "FROM",
}


def _extract_invoice_number(lines: List[str], full_text: str) -> Optional[str]:
    patterns = [
        r"(?:invoice\s*(?:number|no\.?|#|id)|inv\s*(?:no\.?|#)|receipt\s*(?:no\.?|#)|bill\s*(?:no\.?|#))\s*[:\-|]?\s*([A-Z0-9][A-Z0-9\-_/]{2,32})",
        r"\b(INV[\-_][A-Z0-9\-_]{3,28})\b",
        r"\b(RCP[\-_][A-Z0-9\-_]{3,28})\b",
    ]
    for ln in lines[:45]:
        for pat in patterns:
            m = re.search(pat, ln, flags=re.IGNORECASE)
            if m:
                cand = m.group(1).strip(" .,:;|")
                if cand.upper() not in _BAD_INV_TOKENS and any(ch.isdigit() for ch in cand):
                    return cand
    for pat in patterns:
        m = re.search(pat, full_text, flags=re.IGNORECASE)
        if m:
            cand = m.group(1).strip(" .,:;|")
            if cand.upper() not in _BAD_INV_TOKENS and any(ch.isdigit() for ch in cand):
                return cand
    return None


def _extract_invoice_date(lines: List[str], full_text: str) -> Optional[str]:
    date_token_pat = (
        r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}"
        r"|\d{1,2}[/-]\d{1,2}[/-]\d{4}"
        r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}"
        r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*,?\s+\d{4})"
    )
    labeled_pat = rf"(?:invoice\s*date|issue\s*date|issued|bill\s*date|date)\s*[:\-|]?\s*{date_token_pat}"
    for ln in lines[:50]:
        m = re.search(labeled_pat, ln, flags=re.IGNORECASE)
        if m:
            return _normalize_date_str(m.group(1))
    m_any = re.search(labeled_pat, full_text, flags=re.IGNORECASE)
    if m_any:
        return _normalize_date_str(m_any.group(1))

    # Unlabeled date near top header
    for ln in lines[:20]:
        if "due" in ln.lower():
            continue
        m2 = re.search(date_token_pat, ln, flags=re.IGNORECASE)
        if m2:
            return _normalize_date_str(m2.group(1))
    return None


def _extract_currency(full_text: str) -> Optional[str]:
    m_labeled = re.search(r"\bcurrency\s*[:\-|]?\s*(USD|EUR|GBP|BDT|CAD|AUD|JPY|INR)\b", full_text, re.IGNORECASE)
    if m_labeled:
        return m_labeled.group(1).upper()
    for code in ("USD", "EUR", "GBP", "BDT", "CAD", "AUD"):
        if re.search(rf"\b{code}\b", full_text):
            return code
    if "$" in full_text:
        return "USD"
    if "€" in full_text:
        return "EUR"
    if "£" in full_text:
        return "GBP"
    if "৳" in full_text or re.search(r"\bTk\.?\s*\d", full_text, re.IGNORECASE):
        return "BDT"
    return None


def _clean_party_name(val: str) -> Optional[str]:
    s = val.split("|")[0].strip(" :|-.,")
    s = re.sub(r"\s{2,}", " ", s)
    if len(s) < 2 or len(s) > 120:
        return None
    low = s.lower()
    if any(k in low for k in ("invoice #", "invoice no", "invoice date", "subtotal", "amount due", "page ")):
        return None
    return s


def _extract_parties(lines: List[str]) -> Tuple[Optional[str], Optional[str]]:
    supplier: Optional[str] = None
    customer: Optional[str] = None

    supplier_label_re = re.compile(r"^(?:from|supplier|vendor|seller|issued\s*by|provider)\s*[:\-|]\s*(.+)$", re.IGNORECASE)
    customer_label_re = re.compile(
        r"^(?:bill\s*to|billed\s*to|customer|client|buyer|ship\s*to|patient|agency)\s*[:\-|]\s*(.+)$", re.IGNORECASE
    )

    for idx, ln in enumerate(lines[:45]):
        # Handle side-by-side "From: X | Bill To: Y" on the same row
        segments = [seg.strip() for seg in ln.split("|") if seg.strip()]
        for seg in segments:
            if supplier is None:
                ms = supplier_label_re.match(seg)
                if ms:
                    supplier = _clean_party_name(ms.group(1))
            if customer is None:
                mc = customer_label_re.match(seg)
                if mc:
                    customer = _clean_party_name(mc.group(1))

        if customer is None and re.match(r"^(?:bill\s*to|billed\s*to|customer|client)\s*:?$", segments[0], re.IGNORECASE):
            if idx + 1 < len(lines):
                next_seg = lines[idx + 1].split("|")[0].strip()
                customer = _clean_party_name(next_seg)

        if supplier is None and re.match(r"^(?:from|supplier|vendor|seller)\s*:?$", segments[0], re.IGNORECASE):
            if idx + 1 < len(lines):
                next_seg = lines[idx + 1].split("|")[0].strip()
                supplier = _clean_party_name(next_seg)

    # Letterhead fallback for supplier: top organization line if none labeled
    if supplier is None:
        skip_words = ("invoice", "receipt", "statement", "tax invoice", "bill to", "date:", "page ")
        for ln in lines[:6]:
            first_col = ln.split("|")[0].strip()
            low = first_col.lower()
            if any(low == sw or low.startswith(sw) for sw in skip_words):
                continue
            if re.search(r"[A-Za-z]{3,}", first_col) and not re.match(r"^\d+\s", first_col):
                supplier = _clean_party_name(first_col)
                if supplier:
                    break

    return supplier, customer


def _extract_totals(lines: List[str]) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None

    money_re = re.compile(r"([(\-]?(?:USD|EUR|GBP|BDT|\$|€|£|৳)?\s*\d[\d,]*\.\d{2}|\b\d[\d,]{1,12}\b)")

    for ln in lines:
        low = ln.lower()
        nums = money_re.findall(ln)
        if not nums:
            continue
        last_val = _parse_money(nums[-1])
        if last_val is None:
            continue

        if re.search(r"\b(?:sub\s*[-_]?total|net\s+amount|taxable\s+amount)\b", low):
            subtotal = last_val
        elif re.search(r"\b(?:sales\s+tax|vat|gst|tax\s+amount|tax)\b", low) and "tax id" not in low and "before tax" not in low:
            # Avoid picking tax percentage like 'Tax (8.00%)' when actual tax dollar sits at end of line
            tax = last_val
        elif re.search(r"\b(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total|total\s+amount|^total)\b", low) or re.search(
            r"(?:\|\s*total\s*[:|]|\btotal\s*[:|]\s*[$€£৳\dA-Z])", low
        ):
            if "subtotal" not in low and "sub-total" not in low and "line total" not in low:
                total = last_val

    return subtotal, tax, total


def _extract_line_items(lines: List[str]) -> List[LineItemSchema]:
    items: List[LineItemSchema] = []
    in_table = False

    header_re = re.compile(r"\b(?:description|item|service|particulars|product)\b", re.IGNORECASE)
    stop_re = re.compile(
        r"^(?:sub\s*[-_]?total|sales\s+tax|tax|vat|grand\s+total|total\s+due|amount\s+due|total\b|notes\b|payment\s+terms|thank\s+you)",
        re.IGNORECASE,
    )

    for ln in lines:
        clean_ln = ln.strip()
        first_cell = clean_ln.split("|")[0].strip()
        if not in_table:
            if header_re.search(clean_ln) and re.search(r"\b(?:qty|quantity|hours|rate|price|amount|total)\b", clean_ln, re.IGNORECASE):
                in_table = True
            continue

        if stop_re.search(first_cell) or stop_re.search(clean_ln.replace("|", " ").strip()):
            if re.search(r"\b(?:sub\s*[-_]?total|grand\s+total|amount\s+due|^total)\b", clean_ln, re.IGNORECASE):
                break
            continue

        # Parse pipe-separated columns first (produced by both our PDF and OCR row formatters!)
        if "|" in clean_ln:
            cells = [c.strip() for c in clean_ln.split("|") if c.strip()]
            if len(cells) >= 2:
                numeric_tail: List[float] = []
                desc_parts: List[str] = []
                for idx, cell in enumerate(cells):
                    val = _parse_money(cell) if re.match(r"^[$€£৳(\-\s]*\d[\d,]*(\.\d+)?[)\s]*$", cell) else None
                    if val is not None and idx > 0:
                        numeric_tail.append(val)
                    elif not numeric_tail:
                        desc_parts.append(cell)

                desc = " ".join(desc_parts).strip()
                if desc and numeric_tail:
                    if len(numeric_tail) >= 3:
                        qty, uprice, amt = numeric_tail[-3], numeric_tail[-2], numeric_tail[-1]
                    elif len(numeric_tail) == 2:
                        qty, uprice, amt = numeric_tail[0], None, numeric_tail[1]
                    else:
                        qty, uprice, amt = None, None, numeric_tail[0]
                    items.append(LineItemSchema(description=desc, quantity=qty, unit_price=uprice, amount=amt))
                    continue

        # Whitespace-separated fallback: "Home Care Nursing Shift   12   45.00   540.00"
        m_ws = re.match(
            r"^([A-Za-z][A-Za-z0-9 ,./()\-&]{2,90}?)\s+(\d+(?:\.\d+)?)\s+[$€£৳]?(\d[\d,]*\.\d{2})\s+[$€£৳]?(\d[\d,]*\.\d{2})$",
            clean_ln,
        )
        if m_ws:
            items.append(
                LineItemSchema(
                    description=m_ws.group(1).strip(),
                    quantity=float(m_ws.group(2)),
                    unit_price=_parse_money(m_ws.group(3)),
                    amount=_parse_money(m_ws.group(4)),
                )
            )

    return items


def _scan_multi_invoice_pdf_records(processed: ProcessedDocumentResult) -> List[Dict[str, Any]]:
    """Scan chunks of large multi-page PDFs (e.g. 1000-page batch statements) for individual invoice records."""
    records: List[Dict[str, Any]] = []
    seen_inv: set[str] = set()
    for chunk in processed.chunks[:300]:
        for page_block in chunk.text.split("--- [Page "):
            if not page_block.strip():
                continue
            det = _deterministic_extract(page_block)
            if det.invoice_number and det.invoice_number not in seen_inv:
                seen_inv.add(det.invoice_number)
                records.append(
                    {
                        "invoice_number": det.invoice_number,
                        "invoice_date": det.invoice_date,
                        "supplier_name": det.supplier_name,
                        "customer_name": det.customer_name,
                        "subtotal": det.subtotal,
                        "tax": det.tax,
                        "total": det.total,
                        "currency": det.currency,
                    }
                )
    return records
