# Recorded Walkthrough Video Guide (Deliverable #8)

Use **OBS Studio**, **Loom**, or **Windows Snipping Tool (`Win + Shift + R`)** to record a crisp **3 to 4 minute** screen walkthrough of the live working application.

---

## Before Recording (30 Seconds Setup)
1. Double-click `start.bat` (or run Backend on `http://localhost:8000` and Frontend on `http://localhost:3000`).
2. Open two browser tabs:
   - Tab 1: `http://localhost:3000` (CareGuide Document Intelligence Dashboard)
   - Tab 2: `http://localhost:8000/docs` (FastAPI Interactive Swagger REST API Docs)
3. *(Optional)* Click **"Configure Free Gemini API Key"** in the top bar and paste your free Gemini key from https://aistudio.google.com/apikey so the green badge displays `LLM Active: Gemini (gemini-2.5-flash)`.

---

## 4-Minute Scene-by-Scene Script

### Scene 1 — Introduction & Architecture (0:00 – 0:35)
- **Show:** Dashboard home (`http://localhost:3000`) & briefly flash `http://localhost:8000/docs`.
- **What to say:**
  > "Hello Care Guide team! This is my AI-Powered Document Intelligence System. It consists of a Next.js TypeScript frontend and an asynchronous FastAPI backend with a persistent background worker pool, OpenCV + RapidOCR for scanned documents, PyMuPDF streaming for 1,000-page PDFs, multi-sheet Excel/CSV parsing, zero-hallucination structured JSON extraction, financial validation, and hybrid vector semantic search."

### Scene 2 — Multi-Format Upload & Live Queue Monitoring (0:35 – 1:30)
- **Action:** Click **"Load 5-File Demo Pack"** (or drag-and-drop multiple PDF, PNG, JPG, TIFF, XLSX, and CSV files into the dropzone).
- **Show:** Point out the live progress bars (`EXTRACTING_TEXT_OCR -> AI_EXTRACTION -> DATA_VALIDATION -> VECTOR_INDEXING -> COMPLETED`) and KPI counters updating in real time.
- **What to say:**
  > "Here I am uploading multiple document types simultaneously—a digital healthcare PDF invoice, a noisy tilted scanned PNG image, a multi-sheet Excel master ledger, an invoice with an arithmetic error, and a partial receipt with missing fields. Uploads return `202 Accepted` immediately while background workers process OCR, AI extraction, and validation asynchronously."

### Scene 3 — Split-Screen Inspection, Validation Errors & Manual Correction (1:30 – 2:35)
- **Action:**
  1. Click **"Inspect / Edit"** on `05_partial_courier_receipt_scan.jpg` -> click **Structured JSON** tab on the left to show `invoice_number: null` and `customer_name: null` (proving zero hallucination!).
  2. Close and click **"Inspect / Edit"** on `04_office_logistics_math_mismatch.pdf` -> highlight the red `TOTAL_CALCULATION_MISMATCH` error (`600 + 48 = 648`, printed `698`).
  3. Click **"Auto-Sum from Line Items"** (updating total to `648`), check **"Mark Reviewed & Clear Flag if Valid"**, and click **"Save Corrections & Re-Validate"**. Show the status turning green (**Verified Clean**) and the audit trail entry at the bottom!
- **What to say:**
  > "On partial receipts, missing fields remain strictly `null` rather than invented. On faulty invoices, our validation engine flags exact math inconsistencies. When I correct the total and save, the backend re-runs all validation rules, updates the vector index, and logs an immutable human-in-the-loop audit entry."

### Scene 4 — PDF ↔ Excel Cross-Verification & Hybrid Semantic Search (2:35 – 3:45)
- **Action:**
  1. Click the **"Cross-Verification (PDF ↔ Excel / PDF)"** tab -> show `INV-CG-2026-101` marked **Cross-Verified Match** across the PDF and Excel ledger, and `INV-CG-2026-102` flagged as **Cross-Document Discrepancy** (`$1026.00` on scanned PNG vs `$1076.00` in the Excel sheet!).
  2. Click the **"Hybrid & Semantic Vector Search"** tab -> click the sample chip `"patient homecare clinical medical supplies"` under `Semantic Vector Search Only` mode -> show that it retrieves the Vital Sign Monitors & Wound Dressing invoice with high semantic relevance even though the query words don't appear verbatim!
- **What to say:**
  > "To address Care Guide's real operational scenario, the Cross-Verification tab automatically reconciles individual PDF and scanned invoices against multi-sheet Excel ledgers. Finally, our Hybrid & Semantic Search combines metadata filters, keyword scoring, and dense vector embeddings so teams can find documents by clinical or financial concept."

### Scene 5 — Automated Tests & Measured Evaluation Metrics (3:45 – 4:00)
- **Show:** Briefly show `docs/EVALUATION_REPORT.md` in your repo/GitHub showing ~99%+ field extraction accuracy, 100% zero-hallucination specificity, 4.2-second 1,000-page PDF speed, and all passing `pytest` tests.
