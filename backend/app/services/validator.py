from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import Document, ExtractedInvoice, SystemPolicy, ValidationIssue
from app.schemas import (
    CrossVerificationItemOut,
    CrossVerificationResponseOut,
    FieldComparisonRow,
    InvoiceExtractionSchema,
    PairwiseCompareResponseOut,
)


@dataclass
class ValidationDraft:
    rule_code: str
    severity: str  # ERROR, WARNING, INFO
    field_name: Optional[str]
    expected_value: Optional[str]
    actual_value: Optional[str]
    message: str


def _norm_str(val: Optional[str]) -> str:
    return (val or "").strip().lower()


def validate_extracted_document(
    db: Session,
    document: Document,
    extraction: InvoiceExtractionSchema,
) -> Tuple[List[ValidationIssue], bool]:
    """
    Task 3 Data Validation Engine:
    Checks missing fields, invalid/negative numeric values, line-item math, subtotal+tax=total consistency,
    duplicate invoices, cross-document PDF/Excel discrepancies, and low OCR/AI confidence.
    Returns (list_of_ValidationIssue_models, needs_manual_review).
    """
    drafts: List[ValidationDraft] = []

    # Load active Admin policy (falls back gracefully if table not yet seeded)
    tol = 0.06
    min_conf = 0.70
    req_customer = False
    try:
        policy = db.query(SystemPolicy).filter(SystemPolicy.id == "default").first()
        if policy:
            tol = float(policy.math_tolerance)
            min_conf = float(policy.min_confidence_threshold)
            req_customer = bool(policy.require_customer_name)
    except Exception:
        pass

    # 1. Missing required & recommended fields
    required_fields = [
        ("invoice_number", "Invoice Number"),
        ("invoice_date", "Invoice Date"),
        ("supplier_name", "Supplier Name"),
        ("total", "Total Amount"),
        ("currency", "Currency"),
    ]
    if req_customer:
        required_fields.append(("customer_name", "Customer Name"))

    for attr, label in required_fields:
        val = getattr(extraction, attr)
        if val is None or (isinstance(val, str) and not val.strip()):
            drafts.append(
                ValidationDraft(
                    rule_code="MISSING_REQUIRED_FIELD",
                    severity="ERROR",
                    field_name=attr,
                    expected_value="Non-empty value",
                    actual_value="null",
                    message=f"Required field '{label}' is missing or could not be extracted with certainty.",
                )
            )

    optional_fields = [("subtotal", "Subtotal")]
    if not req_customer:
        optional_fields.insert(0, ("customer_name", "Customer Name"))

    for attr, label in optional_fields:
        val = getattr(extraction, attr)
        if val is None or (isinstance(val, str) and not val.strip()):
            drafts.append(
                ValidationDraft(
                    rule_code="MISSING_OPTIONAL_FIELD",
                    severity="WARNING",
                    field_name=attr,
                    expected_value="Present on standard invoices",
                    actual_value="null",
                    message=f"Field '{label}' is absent on this document.",
                )
            )

    # 2. Numeric validity checks (NaN, infinity, negative or zero totals)
    for num_field in ("subtotal", "tax", "total"):
        val = getattr(extraction, num_field)
        if val is not None:
            if math.isnan(val) or math.isinf(val):
                drafts.append(
                    ValidationDraft(
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="ERROR",
                        field_name=num_field,
                        expected_value="Finite number",
                        actual_value=str(val),
                        message=f"Field '{num_field}' contains an invalid non-finite numeric value.",
                    )
                )
            elif val < 0:
                drafts.append(
                    ValidationDraft(
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="ERROR",
                        field_name=num_field,
                        expected_value=">= 0.00",
                        actual_value=f"{val:.2f}",
                        message=f"Field '{num_field}' is negative ({val:.2f}); verify whether document is a credit memo or OCR error.",
                    )
                )
    if extraction.total is not None and extraction.total == 0:
        drafts.append(
            ValidationDraft(
                rule_code="INVALID_NUMERIC_VALUE",
                severity="WARNING",
                field_name="total",
                expected_value="> 0.00",
                actual_value="0.00",
                message="Invoice total is 0.00; requires review.",
            )
        )

    # 3. Per-line-item arithmetic & sum(line_items) == subtotal consistency
    line_sum = 0.0
    priced_items_count = 0
    for idx, item in enumerate(extraction.line_items, start=1):
        for lf in ("quantity", "unit_price", "amount"):
            lv = getattr(item, lf)
            if lv is not None and lv < 0:
                drafts.append(
                    ValidationDraft(
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="ERROR",
                        field_name=f"line_items[{idx}].{lf}",
                        expected_value=">= 0",
                        actual_value=f"{lv:.2f}",
                        message=f"Line item #{idx} ('{item.description or 'Unnamed'}') has negative {lf} ({lv:.2f}).",
                    )
                )
        if item.quantity is not None and item.unit_price is not None and item.amount is not None:
            expected_line = round(item.quantity * item.unit_price, 2)
            if abs(expected_line - item.amount) > 0.05:
                drafts.append(
                    ValidationDraft(
                        rule_code="LINE_ITEM_MATH_ERROR",
                        severity="ERROR",
                        field_name=f"line_items[{idx}].amount",
                        expected_value=f"{expected_line:.2f}",
                        actual_value=f"{item.amount:.2f}",
                        message=(
                            f"Line item #{idx} ('{item.description or 'Item'}'): "
                            f"quantity ({item.quantity}) × unit_price ({item.unit_price:.2f}) = {expected_line:.2f}, "
                            f"but printed amount is {item.amount:.2f}."
                        ),
                    )
                )
        if item.amount is not None:
            line_sum += item.amount
            priced_items_count += 1

    if priced_items_count > 0:
        line_sum = round(line_sum, 2)
        if extraction.subtotal is not None and abs(line_sum - extraction.subtotal) > tol:
            drafts.append(
                ValidationDraft(
                    rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                    severity="ERROR",
                    field_name="subtotal",
                    expected_value=f"{line_sum:.2f}",
                    actual_value=f"{extraction.subtotal:.2f}",
                    message=(
                        f"Sum of {priced_items_count} line item(s) is {line_sum:.2f}, "
                        f"which does not match extracted subtotal {extraction.subtotal:.2f} "
                        f"(difference: {abs(line_sum - extraction.subtotal):.2f})."
                    ),
                )
            )
        elif extraction.subtotal is None and (extraction.tax in (None, 0.0)) and extraction.total is not None:
            if abs(line_sum - extraction.total) > tol:
                drafts.append(
                    ValidationDraft(
                        rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                        severity="ERROR",
                        field_name="total",
                        expected_value=f"{line_sum:.2f}",
                        actual_value=f"{extraction.total:.2f}",
                        message=(
                            f"Sum of line items ({line_sum:.2f}) disagrees with invoice total ({extraction.total:.2f})."
                        ),
                    )
                )

    # 4. Subtotal + Tax == Total consistency
    if extraction.subtotal is not None and extraction.total is not None:
        tax_val = extraction.tax if extraction.tax is not None else 0.0
        expected_total = round(extraction.subtotal + tax_val, 2)
        if abs(expected_total - extraction.total) > tol:
            drafts.append(
                ValidationDraft(
                    rule_code="TOTAL_CALCULATION_MISMATCH",
                    severity="ERROR",
                    field_name="total",
                    expected_value=f"{expected_total:.2f}",
                    actual_value=f"{extraction.total:.2f}",
                    message=(
                        f"Financial calculation mismatch: subtotal ({extraction.subtotal:.2f}) + "
                        f"tax ({tax_val:.2f}) = {expected_total:.2f}, but extracted total is {extraction.total:.2f} "
                        f"(discrepancy of {abs(expected_total - extraction.total):.2f})."
                    ),
                )
            )

    # 5. Duplicate Invoice & Cross-Document Verification (PDF-PDF and PDF-Excel)
    _check_duplicates_and_cross_verification(db, document, extraction, drafts)

    # 6. OCR quality & extraction confidence warnings
    if document.image_quality_score is not None and document.image_quality_score < 0.45:
        drafts.append(
            ValidationDraft(
                rule_code="POOR_IMAGE_QUALITY",
                severity="WARNING",
                field_name="document",
                expected_value=">= 0.45",
                actual_value=f"{document.image_quality_score:.2f}",
                message=(
                    f"Low scan/image quality detected (score {document.image_quality_score:.2f}); "
                    "adaptive enhancement was applied, human verification recommended."
                ),
            )
        )
    if document.ocr_confidence is not None and document.ocr_confidence < 0.75:
        drafts.append(
            ValidationDraft(
                rule_code="LOW_OCR_CONFIDENCE",
                severity="WARNING",
                field_name="document",
                expected_value=">= 0.75",
                actual_value=f"{document.ocr_confidence:.2f}",
                message=f"Average OCR character confidence is low ({document.ocr_confidence:.1%}).",
            )
        )

    has_error = any(d.severity == "ERROR" for d in drafts)
    low_conf = extraction.confidence_score < min_conf or (
        document.ocr_confidence is not None and document.ocr_confidence < 0.75
    )
    needs_review = has_error or low_conf

    models_out = [
        ValidationIssue(
            document_id=document.id,
            rule_code=d.rule_code,
            severity=d.severity,
            field_name=d.field_name,
            expected_value=d.expected_value,
            actual_value=d.actual_value,
            message=d.message,
            resolved=False,
        )
        for d in drafts
    ]
    return models_out, needs_review


def _check_duplicates_and_cross_verification(
    db: Session,
    document: Document,
    extraction: InvoiceExtractionSchema,
    drafts: List[ValidationDraft],
) -> None:
    # A. Exact binary SHA-256 file duplicate
    if document.content_hash:
        hash_dup = (
            db.query(Document)
            .filter(
                Document.id != document.id,
                Document.content_hash == document.content_hash,
                Document.status == "COMPLETED",
            )
            .first()
        )
        if hash_dup:
            drafts.append(
                ValidationDraft(
                    rule_code="DUPLICATE_INVOICE",
                    severity="ERROR",
                    field_name="invoice_number",
                    expected_value="Unique document",
                    actual_value=document.filename,
                    message=f"Exact binary duplicate of previously processed file '{hash_dup.filename}' (ID: {hash_dup.id[:8]}).",
                )
            )
            return

    if not extraction.invoice_number:
        return

    target_inv = _norm_str(extraction.invoice_number)
    is_current_sheet = document.file_type in ("xlsx", "xls", "csv")

    other_invoices = (
        db.query(ExtractedInvoice)
        .join(Document, ExtractedInvoice.document_id == Document.id)
        .filter(Document.id != document.id, Document.status == "COMPLETED")
        .all()
    )

    for other in other_invoices:
        other_doc = other.document
        other_is_sheet = other_doc.file_type in ("xlsx", "xls", "csv")

        # Check primary invoice record on other document
        if other.invoice_number and _norm_str(other.invoice_number) == target_inv:
            if is_current_sheet == other_is_sheet:
                # Same modality (e.g. two PDFs/Images with same invoice_number)
                if (
                    extraction.total is not None
                    and other.total is not None
                    and abs(extraction.total - other.total) > 0.05
                ):
                    drafts.append(
                        ValidationDraft(
                            rule_code="CROSS_VERIFICATION_MISMATCH",
                            severity="ERROR",
                            field_name="total",
                            expected_value=f"{other.total:.2f} ({other_doc.filename})",
                            actual_value=f"{extraction.total:.2f}",
                            message=(
                                f"PDF-to-PDF Cross-Verification mismatch for Invoice '{extraction.invoice_number}': "
                                f"'{other_doc.filename}' lists total {other.total:.2f}, whereas this document has {extraction.total:.2f}."
                            ),
                        )
                    )
                else:
                    drafts.append(
                        ValidationDraft(
                            rule_code="DUPLICATE_INVOICE",
                            severity="ERROR",
                            field_name="invoice_number",
                            expected_value="Unique invoice number",
                            actual_value=extraction.invoice_number,
                            message=(
                                f"Duplicate invoice '{extraction.invoice_number}' already exists in "
                                f"'{other_doc.filename}' (ID: {other_doc.id[:8]})."
                            ),
                        )
                    )
            else:
                # Cross-modality (PDF/Image <-> Excel/CSV) reconciliation!
                if (
                    extraction.total is not None
                    and other.total is not None
                    and abs(extraction.total - other.total) > 0.05
                ):
                    drafts.append(
                        ValidationDraft(
                            rule_code="CROSS_VERIFICATION_MISMATCH",
                            severity="ERROR",
                            field_name="total",
                            expected_value=f"{other.total:.2f} ({other_doc.filename})",
                            actual_value=f"{extraction.total:.2f}",
                            message=(
                                f"PDF-to-Excel Cross-Verification discrepancy for Invoice '{extraction.invoice_number}': "
                                f"'{other_doc.filename}' records {other.total:.2f}, while this document shows {extraction.total:.2f}."
                            ),
                        )
                    )

        # Also check multi-row ledger extra_records on spreadsheets
        if other.extra_records_json and not is_current_sheet:
            try:
                extra_list = json.loads(other.extra_records_json)
            except Exception:
                extra_list = []
            for row_rec in extra_list:
                r_inv = _norm_str(row_rec.get("invoice_number"))
                if r_inv and r_inv == target_inv:
                    r_tot = row_rec.get("total")
                    if extraction.total is not None and r_tot is not None and abs(extraction.total - float(r_tot)) > 0.05:
                        drafts.append(
                            ValidationDraft(
                                rule_code="CROSS_VERIFICATION_MISMATCH",
                                severity="ERROR",
                                field_name="total",
                                expected_value=f"{float(r_tot):.2f} ({other_doc.filename})",
                                actual_value=f"{extraction.total:.2f}",
                                message=(
                                    f"PDF-to-Excel Cross-Verification mismatch against ledger '{other_doc.filename}' "
                                    f"(sheet '{row_rec.get('sheet_name', 'Sheet')}'): ledger total is {float(r_tot):.2f}, "
                                    f"PDF total is {extraction.total:.2f}."
                                ),
                            )
                        )


def build_cross_verification_report(db: Session) -> CrossVerificationResponseOut:
    """
    Reconcile all completed PDFs/Images against Excel/CSV ledgers and across multiple PDFs
    (Scenario requirement: 'pdf - pdf cross verification, pdf - excel cross verification').
    """
    docs = db.query(Document).filter(Document.status == "COMPLETED").all()
    by_inv: Dict[str, Dict[str, Any]] = {}

    for doc in docs:
        inv = doc.extracted_invoice
        if not inv:
            continue
        is_sheet = doc.file_type in ("xlsx", "xls", "csv")

        records_to_register: List[Dict[str, Any]] = []
        if is_sheet and inv.extra_records_json:
            try:
                parsed_extra = json.loads(inv.extra_records_json)
                if parsed_extra:
                    records_to_register.extend(parsed_extra)
            except Exception:
                pass
        if not records_to_register and inv.invoice_number:
            records_to_register.append(
                {
                    "invoice_number": inv.invoice_number,
                    "invoice_date": inv.invoice_date,
                    "supplier_name": inv.supplier_name,
                    "customer_name": inv.customer_name,
                    "subtotal": inv.subtotal,
                    "tax": inv.tax,
                    "total": inv.total,
                    "currency": inv.currency,
                }
            )

        for rec in records_to_register:
            raw_num = rec.get("invoice_number")
            if not raw_num:
                continue
            key = str(raw_num).strip().upper()
            bucket = by_inv.setdefault(
                key,
                {"display_num": str(raw_num).strip(), "pdfs": [], "sheets": []},
            )
            entry = {
                "document_id": doc.id,
                "filename": doc.filename,
                "file_type": doc.file_type,
                "sheet_name": rec.get("sheet_name"),
                "supplier_name": rec.get("supplier_name"),
                "customer_name": rec.get("customer_name"),
                "invoice_date": rec.get("invoice_date"),
                "subtotal": rec.get("subtotal"),
                "tax": rec.get("tax"),
                "total": rec.get("total"),
                "currency": rec.get("currency"),
            }
            if is_sheet:
                bucket["sheets"].append(entry)
            else:
                bucket["pdfs"].append(entry)

    items_out: List[CrossVerificationItemOut] = []
    matched = 0
    discrepancy = 0
    single_source = 0

    for key in sorted(by_inv.keys()):
        b = by_inv[key]
        pdfs = b["pdfs"]
        sheets = b["sheets"]
        all_entries = pdfs + sheets
        diffs: List[str] = []

        if len(all_entries) < 2:
            status = "SINGLE_SOURCE"
            single_source += 1
        else:
            totals = [float(e["total"]) for e in all_entries if e.get("total") is not None]
            if totals and (max(totals) - min(totals)) > 0.05:
                details = ", ".join(f"{e['filename']}={e['total']:.2f}" for e in all_entries if e.get("total") is not None)
                diffs.append(f"Total amount mismatch across sources ({details})")

            subtotals = [float(e["subtotal"]) for e in all_entries if e.get("subtotal") is not None]
            if subtotals and (max(subtotals) - min(subtotals)) > 0.05:
                details = ", ".join(
                    f"{e['filename']}={e['subtotal']:.2f}" for e in all_entries if e.get("subtotal") is not None
                )
                diffs.append(f"Subtotal mismatch ({details})")

            taxes = [float(e["tax"]) for e in all_entries if e.get("tax") is not None]
            if taxes and (max(taxes) - min(taxes)) > 0.05:
                details = ", ".join(f"{e['filename']}={e['tax']:.2f}" for e in all_entries if e.get("tax") is not None)
                diffs.append(f"Tax mismatch ({details})")

            if len(pdfs) > 1 and not diffs:
                diffs.append(f"Duplicate PDF/Image invoice uploaded {len(pdfs)} times ({', '.join(p['filename'] for p in pdfs)})")

            if diffs:
                status = "DISCREPANCY"
                discrepancy += 1
            else:
                status = "MATCHED"
                matched += 1

        items_out.append(
            CrossVerificationItemOut(
                invoice_number=b["display_num"],
                status=status,
                pdf_documents=pdfs,
                spreadsheet_records=sheets,
                discrepancies=diffs,
            )
        )

    return CrossVerificationResponseOut(
        total_unique_invoices=len(items_out),
        matched_count=matched,
        discrepancy_count=discrepancy,
        single_source_count=single_source,
        items=items_out,
    )


def compare_two_documents(src_doc: Document, tgt_doc: Document) -> PairwiseCompareResponseOut:
    """
    Explicit pairwise document cross-verification supporting:
    - PDF/Image <-> PDF/Image (PDF - PDF Cross Verification)
    - PDF/Image <-> Excel/CSV (PDF - Excel Cross Verification, searching multi-sheet ledger rows automatically!)
    """
    src_is_sheet = src_doc.file_type in ("xlsx", "xls", "csv")
    tgt_is_sheet = tgt_doc.file_type in ("xlsx", "xls", "csv")

    if not src_is_sheet and not tgt_is_sheet:
        comp_type = "PDF_TO_PDF"
    elif src_is_sheet != tgt_is_sheet:
        comp_type = "PDF_TO_EXCEL"
    else:
        comp_type = "EXCEL_TO_EXCEL"

    src_inv = src_doc.extracted_invoice
    tgt_inv = tgt_doc.extracted_invoice

    def _inv_to_dict(inv: Optional[ExtractedInvoice]) -> Dict[str, Any]:
        if not inv:
            return {}
        return {
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date,
            "supplier_name": inv.supplier_name,
            "customer_name": inv.customer_name,
            "subtotal": inv.subtotal,
            "tax": inv.tax,
            "total": inv.total,
            "currency": inv.currency,
        }

    src_rec = _inv_to_dict(src_inv)
    tgt_rec = _inv_to_dict(tgt_inv)
    matched_sheet: Optional[str] = None

    # If target is a multi-row spreadsheet (or multi-invoice batch PDF), find the row matching source invoice_number
    if tgt_inv and tgt_inv.extra_records_json:
        try:
            candidates = json.loads(tgt_inv.extra_records_json)
        except Exception:
            candidates = []
        if candidates:
            src_num = _norm_str(src_rec.get("invoice_number"))
            best_row = None
            for cand in candidates:
                if src_num and _norm_str(cand.get("invoice_number")) == src_num:
                    best_row = cand
                    break
            if best_row is None and src_rec.get("supplier_name"):
                s_sup = _norm_str(src_rec.get("supplier_name"))
                for cand in candidates:
                    c_sup = _norm_str(cand.get("supplier_name"))
                    if s_sup and c_sup and (s_sup in c_sup or c_sup in s_sup):
                        best_row = cand
                        break
            if best_row is not None:
                tgt_rec = best_row
                matched_sheet = best_row.get("sheet_name")

    # Conversely if source was the multi-row spreadsheet and target is a single PDF
    elif src_inv and src_inv.extra_records_json and not tgt_is_sheet:
        try:
            candidates = json.loads(src_inv.extra_records_json)
        except Exception:
            candidates = []
        tgt_num = _norm_str(tgt_rec.get("invoice_number"))
        for cand in candidates:
            if tgt_num and _norm_str(cand.get("invoice_number")) == tgt_num:
                src_rec = cand
                matched_sheet = cand.get("sheet_name")
                break

    fields_spec = [
        ("invoice_number", "Invoice Number", False),
        ("invoice_date", "Invoice Date", False),
        ("supplier_name", "Supplier Name", False),
        ("customer_name", "Customer Name", False),
        ("currency", "Currency", False),
        ("subtotal", "Subtotal", True),
        ("tax", "Tax", True),
        ("total", "Total Amount", True),
    ]

    rows: List[FieldComparisonRow] = []
    comparable_count = 0
    matched_count = 0
    critical_mismatch = False

    for key, label, is_num in fields_spec:
        sv = src_rec.get(key)
        tv = tgt_rec.get(key)
        if sv is None and tv is None:
            rows.append(FieldComparisonRow(field=label, source_value=None, target_value=None, matched=True, note="Both null"))
            continue

        comparable_count += 1
        if is_num:
            if sv is not None and tv is not None and abs(float(sv) - float(tv)) <= 0.05:
                ok = True
                note = "Exact numeric match"
            else:
                ok = False
                diff = abs(float(sv or 0) - float(tv or 0))
                note = f"Difference of {diff:.2f}" if (sv is not None and tv is not None) else "Missing on one side"
                if key in ("total", "subtotal", "tax"):
                    critical_mismatch = True
        else:
            ns, nt = _norm_str(str(sv)) if sv is not None else "", _norm_str(str(tv)) if tv is not None else ""
            if ns and nt and (ns == nt or ns in nt or nt in ns):
                ok = True
                note = "Matched"
            else:
                ok = False
                note = "Value mismatch" if (ns and nt) else "Missing on one side"
                if key == "invoice_number":
                    critical_mismatch = True

        if ok:
            matched_count += 1
        rows.append(FieldComparisonRow(field=label, source_value=sv, target_value=tv, matched=ok, note=note))

    score = round((matched_count / max(1, comparable_count)) * 100.0, 1)
    if comparable_count == 0 or (
        src_rec.get("invoice_number")
        and tgt_rec.get("invoice_number")
        and _norm_str(src_rec.get("invoice_number")) != _norm_str(tgt_rec.get("invoice_number"))
    ):
        overall = "NO_MATCHING_RECORD" if score < 40.0 else "DISCREPANCY"
    elif critical_mismatch or score < 100.0:
        overall = "DISCREPANCY"
    else:
        overall = "MATCHED"

    summary = (
        f"{comp_type.replace('_', '-')} comparison between '{src_doc.filename}' and '{tgt_doc.filename}'"
        + (f" (sheet '{matched_sheet}')" if matched_sheet else "")
        + f": {overall} ({score}% field agreement)."
    )

    return PairwiseCompareResponseOut(
        comparison_type=comp_type,
        overall_status=overall,
        source_filename=src_doc.filename,
        target_filename=tgt_doc.filename,
        matched_target_sheet=matched_sheet,
        match_score_pct=score,
        field_comparisons=rows,
        summary=summary,
    )


def compute_fraud_and_anomaly_risk(
    db: Session,
    document: Document,
    extraction: InvoiceExtractionSchema,
    issues: List[ValidationIssue],
) -> Dict[str, Any]:
    """
    AI Financial Fraud & Billing Anomaly Risk Scorer (0..100):
    Evaluates duplicate billing, calculation tampering, cross-ledger discrepancies,
    future-dated invoices, vendor historical price spikes (>2.2x average), and tax anomalies.
    """
    score = 0
    factors: List[str] = []
    issue_codes = {i.rule_code for i in issues if not i.resolved}

    if "DUPLICATE_INVOICE" in issue_codes:
        score += 42
        factors.append("Duplicate billing detected against an existing processed invoice (+42 risk).")

    if "CROSS_VERIFICATION_MISMATCH" in issue_codes:
        score += 36
        factors.append("Cross-verification dollar discrepancy between PDF/Image and Master Ledger (+36 risk).")

    if "TOTAL_CALCULATION_MISMATCH" in issue_codes or "LINE_ITEM_MATH_ERROR" in issue_codes or "LINE_ITEMS_SUBTOTAL_MISMATCH" in issue_codes:
        score += 34
        factors.append("Arithmetic tampering or calculation inconsistency in financial totals (+34 risk).")

    if "MISSING_REQUIRED_FIELD" in issue_codes:
        score += 22
        factors.append("Missing critical billing identifiers (such as Invoice Number or Supplier) (+22 risk).")

    # Future-dated invoice anomaly check
    if extraction.invoice_date:
        try:
            dt = datetime.strptime(extraction.invoice_date[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if dt > datetime.now(timezone.utc) + timedelta(days=3):
                score += 25
                factors.append(f"Future-dated invoice anomaly ({extraction.invoice_date}) (+25 risk).")
        except ValueError:
            pass

    # Abnormal effective tax ratio (> 28% of subtotal)
    if extraction.subtotal and extraction.subtotal > 0 and extraction.tax is not None:
        ratio = extraction.tax / extraction.subtotal
        if ratio > 0.28:
            score += 18
            factors.append(f"Unusually high tax-to-subtotal ratio ({ratio:.1%}) (+18 risk).")

    # Historical vendor price spike (> 2.2x historical vendor average)
    if extraction.supplier_name and extraction.total and extraction.total > 0:
        hist = (
            db.query(ExtractedInvoice.total)
            .join(Document, ExtractedInvoice.document_id == Document.id)
            .filter(
                Document.id != document.id,
                Document.status == "COMPLETED",
                ExtractedInvoice.supplier_name == extraction.supplier_name,
                ExtractedInvoice.total.is_not(None),
            )
            .all()
        )
        hist_vals = [float(h[0]) for h in hist if h[0] is not None and float(h[0]) > 0]
        if hist_vals:
            avg_vendor = sum(hist_vals) / len(hist_vals)
            if extraction.total > avg_vendor * 2.2:
                score += 28
                factors.append(
                    f"Vendor spend spike: {extraction.total:.2f} exceeds historical vendor average ({avg_vendor:.2f}) by >2.2x (+28 risk)."
                )

    if document.image_quality_score is not None and document.image_quality_score < 0.45:
        score += 12
        factors.append(f"Degraded scan quality ({document.image_quality_score:.2f}) increases OCR uncertainty (+12 risk).")

    final_score = min(100, max(3 if not factors else score, score))
    if final_score >= 60:
        level = "HIGH"
    elif final_score >= 25:
        level = "MEDIUM"
    else:
        level = "LOW"

    if not factors:
        factors.append("Clean financial arithmetic, verified vendor profile, and zero duplicate signals.")

    return {
        "risk_score": final_score,
        "risk_level": level,
        "risk_factors": factors,
    }
