from __future__ import annotations

import io
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import Document
from app.schemas import InvoiceExtractionSchema, LineItemSchema
from app.services.ai_extractor import extract_invoice_information
from app.services.demo_generator import (
    SyntheticInvoiceSpec,
    render_csv_bytes,
    render_invoice_pdf_bytes,
    render_legacy_xls_bytes,
    render_multisheet_xlsx_bytes,
    render_scanned_invoice_image_bytes,
)
from app.services.document_processor import DocumentProcessingError, process_document_file
from app.services.validator import validate_extracted_document


@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def _sample_spec(
    inv_num: str | None = "INV-TEST-9001",
    customer: str | None = "Care Guide Operations LLC",
    subtotal: float | None = 500.00,
    tax: float | None = 40.00,
    total: float | None = 540.00,
) -> SyntheticInvoiceSpec:
    return SyntheticInvoiceSpec(
        invoice_number=inv_num,
        invoice_date="2026-12-10",
        supplier_name="Apex Clinical Diagnostics Inc",
        customer_name=customer,
        currency="USD",
        line_items=[
            {"description": "Home Care Pulse Oximeter Kits", "quantity": 5, "unit_price": 60.00, "amount": 300.00},
            {"description": "Patient Blood Pressure Cuffs", "quantity": 4, "unit_price": 50.00, "amount": 200.00},
        ],
        subtotal=subtotal,
        tax=tax,
        total=total,
    )


# ==================== TASK 1: DOCUMENT PROCESSING & OCR TESTS ====================


def test_digital_pdf_and_1000_page_enterprise_pdf(tmp_path: Path):
    """Verify standard digital PDF and 1,000-page enterprise PDF stream smoothly without OOM."""
    pdf_bytes = render_invoice_pdf_bytes(_sample_spec("INV-1000P-01"), extra_pages=999)
    pdf_file = tmp_path / "enterprise_1000_pages.pdf"
    pdf_file.write_bytes(pdf_bytes)

    t0 = time.perf_counter()
    res = process_document_file(pdf_file)
    elapsed = time.perf_counter() - t0

    assert res.file_type == "pdf"
    assert res.extraction_mode == "digital_pdf"
    assert res.page_count == 1000
    assert "INV-1000P-01" in res.raw_text
    assert len(res.chunks) > 50
    assert elapsed < 15.0  # 1000 pages should stream in just a few seconds


def test_scanned_ocr_png_jpg_and_degraded_skewed_image(tmp_path: Path):
    """Verify RapidOCR + adaptive image enhancement extracts text accurately from poor/skewed scans."""
    spec = _sample_spec("INV-OCR-772")
    noisy_jpg = render_scanned_invoice_image_bytes(spec, fmt="JPG", degrade=True, skew_angle=1.8)
    fpath = tmp_path / "degraded_scan.jpg"
    fpath.write_bytes(noisy_jpg)

    res = process_document_file(fpath)
    assert res.file_type == "jpg"
    assert res.extraction_mode == "image_ocr"
    assert res.ocr_confidence is not None and res.ocr_confidence > 0.60
    assert res.image_quality_score is not None

    extracted, _, _ = extract_invoice_information(res)
    assert extracted.invoice_number == "INV-OCR-772"
    assert extracted.total == 540.00
    assert extracted.subtotal == 500.00


def test_multiframe_tiff_ocr(tmp_path: Path):
    """Verify multi-frame TIFF processes all frames and combines extracted text."""
    spec = _sample_spec("INV-TIFF-303")
    tiff_bytes = render_scanned_invoice_image_bytes(spec, fmt="TIFF", multi_frame_tiff=True)
    fpath = tmp_path / "multipage_scan.tiff"
    fpath.write_bytes(tiff_bytes)

    res = process_document_file(fpath)
    assert res.file_type == "tiff"
    assert res.page_count == 2
    assert "INV-TIFF-303" in res.raw_text
    assert "Clinical Supervisor" in res.raw_text


def test_multisheet_xlsx_legacy_xls_and_csv(tmp_path: Path):
    """Verify XLSX (multi-sheet), legacy XLS, and CSV spreadsheet parsers extract exact structured records."""
    xlsx_bytes = render_multisheet_xlsx_bytes(
        {
            "Sheet_A": [
                {
                    "invoice_number": "INV-XL-01",
                    "invoice_date": "2026-12-01",
                    "supplier_name": "MedTech Supply",
                    "customer_name": "Cottage Home Care",
                    "description": "Medical Gloves",
                    "quantity": 10,
                    "unit_price": 25.0,
                    "subtotal": 250.0,
                    "tax": 20.0,
                    "total": 270.0,
                    "currency": "USD",
                }
            ],
            "Sheet_B": [
                {
                    "invoice_number": "INV-XL-02",
                    "invoice_date": "2026-12-02",
                    "supplier_name": "CloudHost Pro",
                    "customer_name": "Care Guide IT",
                    "description": "Server Cluster",
                    "quantity": 1,
                    "unit_price": 400.0,
                    "subtotal": 400.0,
                    "tax": 0.0,
                    "total": 400.0,
                    "currency": "USD",
                }
            ],
        }
    )
    xlsx_path = tmp_path / "multisheet.xlsx"
    xlsx_path.write_bytes(xlsx_bytes)
    res_xlsx = process_document_file(xlsx_path)
    assert res_xlsx.page_count == 2
    assert len(res_xlsx.spreadsheet_records) == 2

    xls_path = tmp_path / "legacy.xls"
    xls_path.write_bytes(
        render_legacy_xls_bytes(
            [
                {
                    "invoice_number": "INV-XLS-99",
                    "invoice_date": "2026-11-28",
                    "supplier_name": "Legacy Billing Co",
                    "customer_name": "Adult Day Care",
                    "description": "Catering Services",
                    "subtotal": 800.0,
                    "tax": 64.0,
                    "total": 864.0,
                    "currency": "USD",
                }
            ]
        )
    )
    res_xls = process_document_file(xls_path)
    assert res_xls.spreadsheet_records[0]["invoice_number"] == "INV-XLS-99"
    assert res_xls.spreadsheet_records[0]["total"] == 864.0

    csv_path = tmp_path / "ledger.csv"
    csv_path.write_bytes(
        render_csv_bytes(
            [
                {
                    "invoice_number": "INV-CSV-55",
                    "invoice_date": "2026-12-05",
                    "supplier_name": "FastFreight Corp",
                    "customer_name": "Care Guide Ops",
                    "description": "Document Courier",
                    "quantity": 2,
                    "unit_price": 50.0,
                    "subtotal": 100.0,
                    "tax": 5.0,
                    "total": 105.0,
                    "currency": "USD",
                }
            ]
        )
    )
    res_csv = process_document_file(csv_path)
    assert res_csv.spreadsheet_records[0]["invoice_number"] == "INV-CSV-55"


def test_corrupted_empty_and_unsupported_failure_scenarios(tmp_path: Path):
    """Verify corrupted PDFs, corrupted images, binary CSVs, empty files, and bad formats fail cleanly."""
    empty_f = tmp_path / "empty.pdf"
    empty_f.write_bytes(b"")
    with pytest.raises(DocumentProcessingError) as e1:
        process_document_file(empty_f)
    assert e1.value.code == "EMPTY_FILE"

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nGARBAGE_TRUNCATED_BYTES_WITHOUT_XREF")
    with pytest.raises(DocumentProcessingError) as e2:
        process_document_file(bad_pdf)
    assert e2.value.code == "CORRUPTED_FILE"

    bad_png = tmp_path / "corrupt.png"
    bad_png.write_bytes(b"\x89PNG\r\n\x1a\nBROKEN_PIXEL_STREAM")
    with pytest.raises(DocumentProcessingError) as e3:
        process_document_file(bad_png)
    assert e3.value.code == "CORRUPTED_FILE"

    bad_xlsx = tmp_path / "corrupt.xlsx"
    bad_xlsx.write_bytes(b"NOT_A_ZIP_ARCHIVE_AT_ALL")
    with pytest.raises(DocumentProcessingError) as e4:
        process_document_file(bad_xlsx)
    assert e4.value.code == "CORRUPTED_FILE"

    bad_ext = tmp_path / "malware.exe"
    bad_ext.write_bytes(b"MZ12345")
    with pytest.raises(DocumentProcessingError) as e5:
        process_document_file(bad_ext)
    assert e5.value.code == "UNSUPPORTED_FORMAT"


# ==================== TASK 2 & 3: ZERO-HALLUCINATION EXTRACTION & VALIDATION ====================


def test_zero_hallucination_on_missing_fields(tmp_path: Path):
    """Ensure missing invoice_number, customer_name, and tax remain strictly None without invention."""
    partial_spec = _sample_spec(inv_num=None, customer=None, subtotal=500.0, tax=None, total=500.0)
    fpath = tmp_path / "partial_receipt.pdf"
    fpath.write_bytes(render_invoice_pdf_bytes(partial_spec))

    processed = process_document_file(fpath)
    extracted, _, _ = extract_invoice_information(processed)

    assert extracted.invoice_number is None
    assert extracted.customer_name is None
    assert extracted.tax is None
    assert "invoice_number" in extracted.uncertain_fields
    assert extracted.total == 500.0


def test_validation_rules_math_negative_and_missing():
    """Verify Task 3 flags missing required fields, negative numbers, line-item mismatch, and total mismatch."""
    db = SessionLocal()
    try:
        dummy_doc = Document(id="doc-val-1", filename="faulty.pdf", stored_path="x", file_type="pdf")
        faulty_extraction = InvoiceExtractionSchema(
            invoice_number=None,  # Missing required
            invoice_date="2026-12-10",
            supplier_name="Faulty Vendor",
            customer_name="Client",
            subtotal=300.00,  # Line items sum to 250.00 -> mismatch!
            tax=20.00,
            total=999.00,  # 300 + 20 = 320 != 999 -> total mismatch!
            currency="USD",
            line_items=[
                LineItemSchema(description="Service A", quantity=2, unit_price=100.0, amount=250.0),  # 2*100 != 250
                LineItemSchema(description="Bad Discount", quantity=-1, unit_price=10.0, amount=-10.0),  # negative
            ],
        )
        issues, needs_review = validate_extracted_document(db, dummy_doc, faulty_extraction)
        codes = {i.rule_code for i in issues}

        assert needs_review is True
        assert "MISSING_REQUIRED_FIELD" in codes
        assert "LINE_ITEM_MATH_ERROR" in codes
        assert "INVALID_NUMERIC_VALUE" in codes
        assert "LINE_ITEMS_SUBTOTAL_MISMATCH" in codes
        assert "TOTAL_CALCULATION_MISMATCH" in codes
    finally:
        db.close()


# ==================== TASK 4 & 5: REST API, QUEUE, SEARCH, CORRECTIONS & REPROCESS ====================


def test_end_to_end_api_upload_search_corrections_cross_verify_and_reprocess():
    with TestClient(app) as client:
        valid_pdf = render_invoice_pdf_bytes(_sample_spec("INV-API-100", total=540.00))
        mismatch_xlsx = render_multisheet_xlsx_bytes(
            {
                "Ledger": [
                    {
                        "invoice_number": "INV-API-100",
                        "invoice_date": "2026-12-10",
                        "supplier_name": "Apex Clinical Diagnostics Inc",
                        "customer_name": "Care Guide Operations LLC",
                        "description": "Oximeter & Cuffs",
                        "quantity": 9,
                        "unit_price": 60.0,
                        "subtotal": 500.0,
                        "tax": 90.0,
                        "total": 590.0,  # $50 discrepancy against PDF ($540.00)!
                        "currency": "USD",
                    }
                ]
            }
        )
        corrupt_pdf = b"%PDF-1.4\nCORRUPTED_BINARY_CONTENT"

        resp = client.post(
            "/api/documents/upload",
            files=[
                ("files", ("clinical_invoice.pdf", io.BytesIO(valid_pdf), "application/pdf")),
                (
                    "files",
                    (
                        "ledger.xlsx",
                        io.BytesIO(mismatch_xlsx),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ),
                ),
                ("files", ("broken.pdf", io.BytesIO(corrupt_pdf), "application/pdf")),
            ],
        )
        assert resp.status_code == 202
        uploaded = resp.json()
        assert len(uploaded) == 3

        # Poll background worker queue until all 3 finish
        doc_ids = [u["id"] for u in uploaded]
        deadline = time.time() + 25.0
        statuses = {}
        while time.time() < deadline:
            statuses = {
                did: client.get(f"/api/documents/{did}/status").json()["status"] for did in doc_ids
            }
            if all(st in ("COMPLETED", "FAILED") for st in statuses.values()):
                break
            time.sleep(0.25)

        assert statuses[doc_ids[0]] == "COMPLETED"
        assert statuses[doc_ids[1]] == "COMPLETED"
        assert statuses[doc_ids[2]] == "FAILED"

        # Verify Semantic Search finds clinical PDF using conceptual healthcare query without exact words!
        sem_res = client.get(
            "/api/documents/search",
            params={"q": "nursing hospital medical caregiver equipment", "mode": "semantic"},
        )
        assert sem_res.status_code == 200
        sem_hits = sem_res.json()["results"]
        assert len(sem_hits) >= 1
        assert any(h["document"]["id"] == doc_ids[0] for h in sem_hits)

        # Verify Cross-Verification endpoint detects PDF <-> Excel discrepancy on INV-API-100
        cv_res = client.get("/api/documents/cross-verification")
        assert cv_res.status_code == 200
        cv_data = cv_res.json()
        assert cv_data["discrepancy_count"] == 1
        assert cv_data["items"][0]["invoice_number"] == "INV-API-100"
        assert cv_data["items"][0]["status"] == "DISCREPANCY"

        # Verify Manual Correction endpoint updates ledger total to 540.00 and resolves review flag
        patch_res = client.patch(
            f"/api/documents/{doc_ids[1]}/corrections",
            json={
                "tax": 40.0,
                "total": 540.0,
                "mark_reviewed": True,
                "reviewer_name": "QA Test Suite",
            },
        )
        assert patch_res.status_code == 200
        patched = patch_res.json()
        assert patched["invoice"]["total"] == 540.0
        assert patched["invoice"]["manually_corrected"] is True

        # Cross-verification should now report MATCHED!
        cv_after = client.get("/api/documents/cross-verification").json()
        assert cv_after["matched_count"] == 1
        assert cv_after["discrepancy_count"] == 0

        # Verify Explicit Pairwise PDF <-> Excel Compare endpoint
        cmp_res = client.post(
            "/api/documents/compare",
            json={"source_document_id": doc_ids[0], "target_document_id": doc_ids[1]},
        )
        assert cmp_res.status_code == 200
        cmp_data = cmp_res.json()
        assert cmp_data["comparison_type"] == "PDF_TO_EXCEL"
        assert cmp_data["overall_status"] == "MATCHED"
        assert cmp_data["match_score_pct"] == 100.0

        # Verify Date-Range Search filter & CSV/JSON ERP export endpoints + Security Headers
        dt_search = client.get(
            "/api/documents/search",
            params={"q": "", "date_from": "2026-12-01", "date_to": "2026-12-31"},
        )
        assert dt_search.status_code == 200
        assert dt_search.headers.get("X-Content-Type-Options") == "nosniff"
        assert dt_search.json()["total"] >= 2

        csv_exp = client.get("/api/documents/export?format=csv")
        assert csv_exp.status_code == 200
        assert "INV-API-100" in csv_exp.text

        json_exp = client.get("/api/documents/export?format=json")
        assert json_exp.status_code == 200
        assert any(r["invoice_number"] == "INV-API-100" for r in json_exp.json())

        # Verify v2.0 Enterprise Pro endpoints: Executive Analytics, Benchmark, RAG Copilot, and Bulk Actions
        an_res = client.get("/api/analytics")
        assert an_res.status_code == 200
        assert an_res.json()["completed_documents"] >= 2

        bm_res = client.get("/api/benchmark")
        assert bm_res.status_code == 200

        rag_res = client.post(
            "/api/documents/ask",
            json={"question": "Summarize total financial spend across all vendors"},
        )
        assert rag_res.status_code == 200
        assert "Apex Clinical Diagnostics" in rag_res.json()["answer"]

        bulk_res = client.post(
            "/api/documents/bulk-action",
            json={"document_ids": [doc_ids[0]], "action": "approve_clean"},
        )
        assert bulk_res.status_code == 200
        assert bulk_res.json()["affected_count"] == 1

        # Verify Admin Console Auth, Policy Control, Developer API Key Provisioning & X-API-Key Gateway!
        unauth = client.get("/api/admin/config")
        assert unauth.status_code == 401

        login_res = client.post(
            "/api/admin/login",
            json={"email": "admin@careguidebd.com", "password": "admin123"},
        )
        assert login_res.status_code == 200
        admin_token = login_res.json()["token"]
        admin_headers = {"X-Admin-Token": admin_token}

        cfg_res = client.put(
            "/api/admin/config",
            headers=admin_headers,
            json={
                "gemini_model": "gemini-2.5-flash",
                "enable_multimodal_vision": True,
                "min_confidence_threshold": 0.75,
                "math_tolerance": 0.05,
                "max_upload_size_mb": 100,
                "require_customer_name": True,
            },
        )
        assert cfg_res.status_code == 200
        assert cfg_res.json()["policy"]["require_customer_name"] is True

        # Admin issues a cg_live_... API key for external ERP integration
        key_res = client.post(
            "/api/admin/api-keys",
            headers=admin_headers,
            json={"name": "QuickBooks Test Client", "scopes": "documents:read"},
        )
        assert key_res.status_code == 201
        raw_api_key = key_res.json()["raw_secret"]
        key_id = key_res.json()["id"]
        assert raw_api_key.startswith("cg_live_")

        # External client queries /api/integration/invoices using X-API-Key
        ext_ok = client.get("/api/integration/invoices", headers={"X-API-Key": raw_api_key})
        assert ext_ok.status_code == 200
        assert ext_ok.json()["authenticated_client"] == "QuickBooks Test Client"
        assert ext_ok.json()["key_usage_count"] == 1

        # Admin revokes the key -> subsequent external call rejected with 403
        rev_res = client.post(f"/api/admin/api-keys/{key_id}/revoke", headers=admin_headers)
        assert rev_res.status_code == 200
        ext_denied = client.get("/api/integration/invoices", headers={"X-API-Key": raw_api_key})
        assert ext_denied.status_code == 403

        # Verify v3.0 Visual X-Ray Bounding Boxes, Page PNG, Fraud Risk Score & HMAC-Signed Webhooks!
        reg_res = client.get(f"/api/documents/{doc_ids[0]}/regions?page=1")
        assert reg_res.status_code == 200
        assert len(reg_res.json()["regions"]) > 0

        png_res = client.get(f"/api/documents/{doc_ids[0]}/page-image?page=1")
        assert png_res.status_code == 200
        assert png_res.headers["content-type"] == "image/png"

        doc_detail_v3 = client.get(f"/api/documents/{doc_ids[0]}").json()
        assert "risk_score" in doc_detail_v3
        assert doc_detail_v3["risk_level"] in ("LOW", "MEDIUM", "HIGH")

        wh_res = client.post(
            "/api/admin/webhooks",
            headers=admin_headers,
            json={
                "name": "n8n Test Hook",
                "target_url": "http://127.0.0.1:8000/api/webhooks/loopback-receiver",
                "events": "document.completed,document.flagged",
            },
        )
        assert wh_res.status_code == 201
        wh_id = wh_res.json()["id"]

        ping_res = client.post(f"/api/admin/webhooks/{wh_id}/test", headers=admin_headers)
        assert ping_res.status_code == 200
        assert ping_res.json()["delivered"] is True
        assert ping_res.json()["signature"].startswith("sha256=")

        # Verify Failed-Job Reprocessing endpoint increments retry_count and re-runs cleanly
        reproc_res = client.post(f"/api/documents/{doc_ids[2]}/reprocess")
        assert reproc_res.status_code == 202
        time.sleep(0.8)
        failed_detail = client.get(f"/api/documents/{doc_ids[2]}").json()
        assert failed_detail["retry_count"] == 1
        assert failed_detail["status"] == "FAILED"
        assert failed_detail["error_code"] == "CORRUPTED_FILE"
