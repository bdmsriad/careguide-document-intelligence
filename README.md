# CareGuide AI-Powered Document Intelligence System

An enterprise-grade, full-stack **Document Intelligence Platform** built to automate high-volume financial and healthcare back-office document workflows—extracting structured invoice data across digital & 1,000-page PDFs, scanned/degraded images (`JPG`, `PNG`, multi-frame `TIFF`), and multi-sheet spreadsheets (`XLSX`, `XLS`, `CSV`), enforcing financial & cross-document validation (`PDF ↔ Excel` and `PDF ↔ PDF`), and indexing documents for hybrid keyword and semantic vector search.

---

## Measured Benchmark Highlights (`24`-Document Labeled Dataset)

Evaluated via [`backend/scripts/evaluate_system.py`](backend/scripts/evaluate_system.py) (full report in [`docs/EVALUATION_REPORT.md`](docs/EVALUATION_REPORT.md)):

| Benchmark Metric | Measured Value |
| :--- | :--- |
| **Macro Field Extraction Accuracy** (`160` ground-truth fields) | **99.38%** |
| **Zero-Hallucination Specificity** (absent fields kept strictly `null`) | **100.00%** |
| **Valid Document Success Rate** (`20 / 20` valid files across all 7 formats) | **100.00%** |
| **Corrupted / Empty File Catch Rate** (`4 / 4` rejected safely without crash) | **100.00%** |
| **Median End-to-End Processing Latency** | **30.6 ms** |
| **1,000-Page Enterprise PDF Processing Speed** | **2.47 seconds (`2,465 ms`)** |

---

## Feature Coverage Across All 7 Assignment Tasks

1. **Task 1 — Multi-Format Document Processing & Adaptive OCR:**
   - Accepts simultaneous multi-file uploads of **`PDF`, `JPG`, `PNG`, `TIFF` (multi-frame), `XLSX` (multi-sheet), `XLS` (legacy OLE2), and `CSV`**.
   - **1,000+ Page PDF Streaming:** `PyMuPDF` page-by-page streaming keeps memory flat (`< 120 MB` RSS) and automatically switches to 200-DPI OCR on scanned pages inside hybrid PDFs.
   - **Poor Image Quality Recovery:** Laplacian sharpness scoring, bicubic upscaling, Non-Local Means denoising, morphological skew-angle detection & deskewing, CLAHE local contrast enhancement, and horizontal bounding-box row reconstruction via **RapidOCR (PaddleOCR ONNX Runtime)**.
   - **Corrupted File Defense:** Magic-byte signature checks (`%PDF-`, ZIP `PK`, OLE2, PNG/JPEG headers, null-byte binary rejection in CSV) classify malformed inputs cleanly (`CORRUPTED_FILE`, `EMPTY_FILE`, `ENCRYPTED_PDF`, `UNSUPPORTED_FORMAT`).
2. **Task 2 — Zero-Hallucination AI Information Extraction:**
   - Extracts `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, and `line_items` (`description`, `quantity`, `unit_price`, `amount`) into strict JSON.
   - Supports **Google Gemini (`gemini-2.5-flash` structured JSON schema, `temperature=0.0`)**, optional **Groq (`llama-3.3-70b-versatile`)**, direct **Structured Spreadsheet Column Mapping**, and an **Offline Zero-Hallucination Layout Parser**—protected by a post-extraction grounding verifier so missing values are never invented.
3. **Task 3 — Financial Validation & Cross-Verification (`PDF ↔ Excel` & `PDF ↔ PDF`):**
   - Flags missing required fields, negative/non-finite numeric values, per-line `qty × unit_price != amount` errors, `sum(line_items) != subtotal` mismatches, `subtotal + tax != total` discrepancies, exact SHA-256 or invoice-number duplicates, and **cross-document discrepancies between PDF/Image invoices and Excel/CSV master ledgers**.
4. **Task 4 — Asynchronous REST API & Background Worker Queue:**
   - Non-blocking `202 Accepted` multi-file uploads processed by a persistent concurrent worker pool with automatic crash-recovery on startup, live page-level progress tracking, human-in-the-loop manual corrections (`PATCH /corrections`), and one-click failed-job reprocessing (`POST /reprocess`).
5. **Task 5 — Relational Database & Hybrid Semantic Vector Search:**
   - Normalized SQLAlchemy 2.0 relational schema (`documents`, `extracted_invoices`, `invoice_line_items`, `validation_issues`, `document_chunks`, `processing_logs`) supporting **SQLite WAL** out-of-the-box locally and **PostgreSQL 16 + `pgvector`** in Docker/Production.
   - Combines metadata filters, exact/BM25-style keyword scoring, and dense cosine vector similarity (**Gemini `gemini-embedding-001`** or **384-d local concept-anchored semantic embeddings**).
6. **Task 6 — Next.js 15 Enterprise Web Dashboard:**
   - Multi-file drag-and-drop uploader, 1-click **5-File Demo Pack** loader, live queue & page progress bars, split-screen PDF/Image/OCR/JSON inspector, inline human-in-the-loop field & line-item correction studio, Hybrid/Semantic search explorer, and **Cross-Verification Center**.
7. **Task 7 — Automated Tests & Real Labeled Evaluation:**
   - Full `pytest` suite covering all 7 file types, 1,000-page PDFs, degraded OCR scans, corrupted file failures, zero-hallucination guarantees, financial validation rules, semantic search, manual corrections, and job reprocessing.

---

## Engineering Design Decisions

*(Per assessment guidelines: "Candidates may choose alternatives and explain their design decisions.")*

- **Python `FastAPI` Unified Backend + `Next.js` Frontend (vs. separate Node/NestJS + Python IPC):**
  Passing 1,000-page PDF text streams and high-resolution rasterized OCR buffers between a Node.js gateway and a Python OCR microservice introduces heavy IPC serialization latency and operational complexity. Unifying the REST API, persistent background worker pool, OpenCV/RapidOCR pipeline, `pandas`/`openpyxl`/`xlrd` parsers, and LLM clients in Python `FastAPI` delivers sub-50ms median latency while pairing cleanly with a `Next.js` (React 19 + TypeScript + Tailwind CSS) frontend.
- **`RapidOCR` ONNX Runtime + `PyMuPDF` (vs. heavy PyTorch OCR / external Poppler):**
  Runs industrial PaddleOCR detection & recognition models via CPU ONNX Runtime (`~50 MB` footprint, zero external binary installers required on Windows/Linux), paired with `PyMuPDF` native C-level PDF rendering.
- **Dual Cloud + Zero-Config Local Execution:**
  Works immediately on clone with zero external database daemons or paid API keys required, while seamlessly upgrading to **Google Gemini 2.5 Flash + `gemini-embedding-001`** when a free `GEMINI_API_KEY` is provided (via `.env` or directly in the UI Settings modal) and scaling to **PostgreSQL 16 (`pgvector`) + Redis 7** via `docker-compose.yml`.

---

## Quick Start Instructions

### Option A — 1-Click Windows Launch (Zero Docker Required)
Double-click **`start.bat`** in the project root (or run in PowerShell):
```powershell
.\start.bat
```
- **Operations User Frontend:** http://localhost:3000
- **Admin Control Panel (API Provisioning, LLM Keys & Policies):** http://localhost:3000/admin  
  *(Default Reviewer Demo Credentials: `admin@careguidebd.com` / `admin123` — or click **1-Click Reviewer Demo Admin Sign-In**)*
- **REST API & Swagger UI:** http://localhost:8000/docs

### Option B — Manual CLI Setup (Windows / macOS / Linux)

**1. Backend API (`port 8000`):**
```bash
cd backend
python -m venv .venv
# Windows:
.\.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**2. Frontend UI (`port 3000`):**
```bash
cd frontend
npm install
npm run dev
```

### Option C — Docker Compose (PostgreSQL 16 `pgvector` + Redis 7 + Backend + Frontend)
```bash
cp .env.example .env
# Optional: add your free GEMINI_API_KEY in .env
docker compose up --build
```

### Configuring a Free Google Gemini API Key (Optional, 1 Minute, No Credit Card)
1. Visit https://aistudio.google.com/apikey and click **Create API key**.
2. Paste it into `.env` (`GEMINI_API_KEY=AIza...`) **or** click **"Configure Free Gemini API Key"** in the top-right bar of the web UI at `http://localhost:3000`.

---

## REST API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/documents/upload` | Upload multiple `PDF/JPG/PNG/TIFF/XLSX/XLS/CSV` files (`202 Accepted`, async queue) |
| `POST` | `/api/documents/demo-pack` | Enqueue curated 5-file multi-format sample dataset |
| `GET` | `/api/documents` | List documents with status, review flags, and format filters |
| `GET` | `/api/documents/{id}/status` | Poll real-time stage, progress %, and `pages_processed / page_count` |
| `GET` | `/api/documents/{id}` | Retrieve extracted structured JSON, raw OCR text, validation errors, and audit logs |
| `GET` | `/api/documents/{id}/file` | Stream original PDF/Image/Spreadsheet binary safely |
| `PATCH` | `/api/documents/{id}/corrections` | Save human-in-the-loop corrections, re-validate math, and refresh vector index |
| `POST` | `/api/documents/{id}/reprocess` | Re-queue failed or updated job into background workers |
| `GET` | `/api/documents/search` | Hybrid, Semantic Vector, or Keyword search with metadata filters |
| `GET` | `/api/documents/cross-verification` | Reconcile `PDF ↔ Excel/CSV` ledgers and `PDF ↔ PDF` duplicates/discrepancies |
| `GET` | `/api/stats` | Real-time KPI summary and average pipeline latency |
| `POST` | `/api/settings/api-keys` | Configure `GEMINI_API_KEY` / `GROQ_API_KEY` at runtime |

---

## Running Automated Tests & Labeled Benchmark Evaluation

```bash
cd backend
# 1. Run full automated unit & API integration test suite
.\.venv\Scripts\python.exe -m pytest -v

# 2. Run 24-document labeled dataset benchmark & regenerate docs/EVALUATION_REPORT.md
.\.venv\Scripts\python.exe scripts/evaluate_system.py
```

---

## Additional Deliverable Documentation
- **Architecture Diagram & Database ER Schema:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Measured Evaluation Metrics Report:** [`docs/EVALUATION_REPORT.md`](docs/EVALUATION_REPORT.md)
- **AI Prompts & AI-Assisted Development Disclosure:** [`docs/AI_DISCLOSURE.md`](docs/AI_DISCLOSURE.md)
- **Walkthrough Video Recording Script:** [`docs/WALKTHROUGH_SCRIPT.md`](docs/WALKTHROUGH_SCRIPT.md)
