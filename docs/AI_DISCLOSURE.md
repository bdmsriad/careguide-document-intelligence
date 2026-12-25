# AI Prompts & Disclosure of AI-Assisted Development

*(Deliverable #9 — Prepared in accordance with Care Guide AI Engineer Assessment Guidelines)*

---

## 1. Runtime AI Prompts Used Inside the Application

### A. Structured Invoice Information Extraction Prompt (`backend/app/services/ai_extractor.py`)

Used with **Google Gemini (`gemini-2.5-flash`)** via strict `response_schema=InvoiceExtractionSchema` (`response_mime_type="application/json"`, `temperature=0.0`), and compatible with **Groq (`llama-3.3-70b-versatile`)** JSON mode:

```text
You are an enterprise financial Document Intelligence extraction engine.
Extract structured invoice/receipt data from the provided document text into strict JSON matching the schema.

CRITICAL ZERO-HALLUCINATION RULES:
1. NEVER invent, guess, extrapolate, or mentally calculate missing values.
2. If any field (such as invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, total, or currency) is missing, unreadable, or ambiguous in the source text, you MUST set that field to null and list its name in `uncertain_fields`.
3. Extract exact numeric values as printed in the document—even if the document itself contains an arithmetic mistake (e.g., if subtotal + tax does not equal total on the page, extract the printed numbers faithfully so downstream validation catches the discrepancy).
4. Normalize `invoice_date` to ISO YYYY-MM-DD only when day, month, and year are unambiguous; otherwise keep the exact printed date string or null.
5. Normalize `currency` to standard 3-letter ISO code (e.g., USD for $, EUR for €, GBP for £, BDT for ৳/Tk) ONLY if a currency symbol or code appears in the text; otherwise return null.
6. Extract all line items present in tables with description, quantity, unit_price, and amount (setting absent sub-fields to null).
```

### B. Post-LLM Grounding & Anti-Hallucination Guardrail

Even with `temperature=0.0` and strict JSON schemas, LLMs can occasionally hallucinate identifiers on severely degraded OCR inputs. To enforce **100% zero-hallucination reliability**, every LLM response passes through `_verify_grounding(result, raw_text)` in `backend/app/services/ai_extractor.py`:
- Normalizes `invoice_number` and checks character presence (with 1-character OCR confusion tolerance such as `O ↔ 0`, `I/l ↔ 1`, `S ↔ 5`) against the extracted document text.
- Any ungrounded identifier is immediately nulled (`None`) and recorded in `uncertain_fields`, triggering `MISSING_REQUIRED_FIELD` in Task 3 validation for human review.
- Structured spreadsheets (`.xlsx`, `.xls`, `.csv`) bypass generative text guessing altogether by mapping normalized column headers directly into `InvoiceExtractionSchema` (`spreadsheet-structured` mode), while storing all multi-row ledger entries in `extra_records` for **PDF ↔ Excel Cross-Verification**.
- When running offline without an external LLM API key, the system falls back seamlessly to a deterministic zero-hallucination layout & table parser (`deterministic-layout-parser`).

### C. Grounded Financial RAG Copilot Prompt (`backend/app/services/analytics_and_rag.py`)

```text
You are CareGuide's Financial Document Intelligence Copilot.
Answer the user's question strictly using ONLY the retrieved document records and financial summaries provided below.
Rules:
1. Cite source filenames in brackets like [01_clinical_supplies_digital.pdf] whenever referencing a document or amount.
2. Never invent numbers, vendors, or dates not present in the context.
3. Keep answers concise, structured with bullet points when listing multiple invoices, and highlight any validation flags or cross-verification discrepancies.
```

### D. Multimodal Vision Fusion & Semantic Embeddings Strategy (`ai_extractor.py` & `search_engine.py`)

- **Multimodal Vision + OCR Fusion:** When `GEMINI_API_KEY` and `enable_multimodal_vision` are active in the Admin Console, `JPG`/`PNG` scans transmit both enhanced image bytes (`types.Part.from_bytes`) and horizontal row-aligned RapidOCR transcripts simultaneously to `gemini-2.5-flash`.
- **Cloud Embedding Mode:** Uses Google Gemini `gemini-embedding-001` L2-normalized dense embeddings when `GEMINI_API_KEY` is configured.
- **Zero-Config Offline Mode (`local-semantic-v1`):** Uses a deterministic 384-dimensional signed feature-hashing vectorizer augmented with multi-dimensional domain concept synonym anchors (healthcare/clinical, cloud/SaaS, office supplies, property maintenance, logistics, financial tax/billing) and character 4-grams for OCR typo resilience.

---

## 2. Disclosure of AI-Assisted Development

In full transparency as requested in Deliverable #9:
- **AI Coding Assistance Used:** An agentic AI coding assistant (Google Antigravity) was used to accelerate boilerplate scaffolding, draft architectural Mermaid diagrams, generate synthetic multi-format invoice test fixtures (`PDF`, `PNG`, `JPG`, `TIFF`, `XLSX`, `XLS`, `CSV`), and structure the Next.js TypeScript UI components and `pytest` test suite.
- **Engineering Design & Verification Decisions:**
  - Unified the API, background worker queue, OCR preprocessing, and LLM/Spreadsheet pipelines in Python `FastAPI` to eliminate Node-to-Python IPC serialization bottlenecks on 1,000-page PDFs, paired with a `Next.js` (React + TypeScript) frontend.
  - Selected `RapidOCR` (PaddleOCR ONNX Runtime) + OpenCV adaptive preprocessing (CLAHE, deskewing, denoising) + `PyMuPDF` streaming to achieve high OCR accuracy and fast 1,000-page PDF processing without requiring multi-gigabyte GPU dependencies.
  - Validated all components empirically against a 24-document labeled ground-truth dataset (`backend/scripts/evaluate_system.py`) and end-to-end automated integration tests (`backend/tests/test_pipeline_and_api.py`).
