# Recorded Walkthrough Video Guide (Deliverable #8)

Use **OBS Studio**, **Loom**, or **Windows Snipping Tool (`Win + Shift + R`)** to record a crisp **3 to 4 minute** screen walkthrough of the live working application.

---

## Before Recording (30 Seconds Setup)
1. Double-click `start.bat` (or keep Backend running on `http://localhost:8000` and Frontend on `http://localhost:3000`).
2. Open three browser tabs:
   - Tab 1: `http://localhost:3000` (Operations User Frontend — `v3.0 Enterprise AI`)
   - Tab 2: `http://localhost:3000/admin` (Admin Control Center — sign in via **1-Click Reviewer Demo Admin Sign-In**)
   - Tab 3: `http://localhost:8000/docs` (FastAPI Interactive Swagger REST API Docs)
3. *(Optional)* In `http://localhost:3000/admin` -> **`AI & Multimodal OCR Engine`**, paste your free Gemini key from https://aistudio.google.com/apikey and click **Save Provider Keys to Vault**.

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

### Scene 3 — Split-Screen Inspector: AI Box X-Ray, Fraud Risk & Manual Correction (1:30 – 2:35)
- **Action:**
  1. Click **"Inspect / Edit"** on `02_cloudscale_saas_scanned_noisy.png` -> click **`AI Box X-Ray`** in the left pane to show color-coded bounding boxes over the noisy tilted scan + **`MEDIUM RISK • 36/100`** Fraud Risk card on the right!
  2. Close and click **"Inspect / Edit"** on `05_partial_courier_receipt_scan.jpg` -> click **JSON** tab to show `invoice_number: null` and `customer_name: null` (proving zero hallucination!).
  3. Close and click **"Inspect / Edit"** on `04_office_logistics_math_mismatch.pdf` -> highlight `TOTAL_CALCULATION_MISMATCH` (`600 + 48 = 648`, printed `698`), click **"Auto-Sum from Line Items"**, and click **"Save Corrections & Re-Validate"** to watch it turn **Verified Clean** (`LOW RISK • 3/100`)!

### Scene 4 — Cross-Verification, Vector Search, AI RAG Copilot & Admin Console (2:35 – 4:00)
- **Action:**
  1. Open **`Cross-Verification (PDF ↔ Excel)`** -> select `02_cloudscale_saas_scanned_noisy.png` and `03_december_master_ledger_multisheet.xlsx`, click **`Compare Now`** to show the `$50` field-by-field discrepancy table.
  2. Open **`Hybrid & Vector Search`** -> click `"patient homecare clinical medical supplies"` to show semantic vector recall; then open **`AI Copilot (RAG Q&A)`** and click an audit prompt chip to show cited financial Q&A.
  3. Switch to **`http://localhost:3000/admin`** -> show **`Developer API Keys`** (`cg_live_...` key generation & live gateway test), **`n8n / ERP Webhooks`** (HMAC-signed webhook delivery), and **`Executive Analytics & Benchmark`** (**99.38% Macro Accuracy**, **100% Zero-Hallucination**, **2.47s 1,000-Page PDF**).
