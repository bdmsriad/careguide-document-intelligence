"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Download,
  FileSpreadsheet,
  FileText,
  GitCompare,
  KeyRound,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  UploadCloud,
  Zap,
} from "lucide-react";
import {
  compareTwoDocumentsApi,
  configureApiKeys,
  CrossVerificationResponse,
  DashboardStats,
  deleteDocument,
  DocumentSummary,
  fetchCrossVerification,
  fetchDocuments,
  fetchStats,
  getExportUrl,
  loadDemoPack,
  PairwiseCompareResponse,
  reprocessDocument,
  searchDocumentsApi,
  SearchResponse,
  uploadDocuments,
} from "@/lib/api";
import DocumentInspectorModal from "@/components/DocumentInspectorModal";

type ActiveTab = "documents" | "search" | "cross_verify";
type DocFilter = "ALL" | "REVIEW" | "VERIFIED" | "PROCESSING" | "FAILED";

export default function DashboardPage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("documents");
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [docFilter, setDocFilter] = useState<DocFilter>("ALL");
  const [uploading, setUploading] = useState(false);
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [toast, setToast] = useState<{ type: "ok" | "err"; msg: string } | null>(
    null
  );
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);

  // Search tab state
  const [searchQuery, setSearchQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"hybrid" | "semantic" | "keyword">(
    "hybrid"
  );
  const [filterType, setFilterType] = useState("");
  const [filterReview, setFilterReview] = useState("");
  const [filterCurrency, setFilterCurrency] = useState("");
  const [filterSupplier, setFilterSupplier] = useState("");
  const [filterDateFrom, setFilterDateFrom] = useState("");
  const [filterDateTo, setFilterDateTo] = useState("");
  const [filterMinTotal, setFilterMinTotal] = useState("");
  const [filterMaxTotal, setFilterMaxTotal] = useState("");
  const [searchRes, setSearchRes] = useState<SearchResponse | null>(null);
  const [searching, setSearching] = useState(false);

  // Cross-verification & Pairwise Compare state
  const [crossReport, setCrossReport] =
    useState<CrossVerificationResponse | null>(null);
  const [compareSourceId, setCompareSourceId] = useState("");
  const [compareTargetId, setCompareTargetId] = useState("");
  const [compareResult, setCompareResult] =
    useState<PairwiseCompareResponse | null>(null);
  const [comparing, setComparing] = useState(false);

  // API Key modal state
  const [showKeyModal, setShowKeyModal] = useState(false);
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [groqKeyInput, setGroqKeyInput] = useState("");
  const [savingKeys, setSavingKeys] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const showNotice = (type: "ok" | "err", msg: string) => {
    setToast({ type, msg });
    setTimeout(() => setToast(null), 5000);
  };

  const refreshData = useCallback(async () => {
    try {
      const [s, docs] = await Promise.all([fetchStats(), fetchDocuments()]);
      setStats(s);
      setDocuments(docs);
      if (activeTab === "cross_verify") {
        const cv = await fetchCrossVerification();
        setCrossReport(cv);
      }
    } catch {
      // Backend might still be starting up
    }
  }, [activeTab]);

  useEffect(() => {
    refreshData();
  }, [refreshData]);

  // Live auto-polling whenever background queue has active QUEUED/PROCESSING jobs
  useEffect(() => {
    const hasActive = documents.some(
      (d) => d.status === "QUEUED" || d.status === "PROCESSING"
    );
    const intervalMs = hasActive ? 1300 : 8000;
    const timer = setInterval(refreshData, intervalMs);
    return () => clearInterval(timer);
  }, [documents, refreshData]);

  useEffect(() => {
    if (activeTab === "cross_verify") {
      fetchCrossVerification()
        .then(setCrossReport)
        .catch(() => {});
    }
  }, [activeTab]);

  const handleFilesSelected = async (fileList: FileList | File[]) => {
    const arr = Array.from(fileList);
    if (arr.length === 0) return;
    setUploading(true);
    try {
      const created = await uploadDocuments(arr);
      showNotice(
        "ok",
        `Enqueued ${created.length} file(s) into the background processing pipeline.`
      );
      await refreshData();
    } catch (e) {
      showNotice("err", (e as Error).message);
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleLoadDemo = async () => {
    setLoadingDemo(true);
    try {
      const created = await loadDemoPack();
      showNotice(
        "ok",
        `Loaded ${created.length} sample documents (PDF, Scanned PNG, Multi-Sheet Excel, Math Error, Partial Receipt).`
      );
      setActiveTab("documents");
      await refreshData();
    } catch (e) {
      showNotice("err", (e as Error).message);
    } finally {
      setLoadingDemo(false);
    }
  };

  const handleRunSearch = async (overrideQuery?: string) => {
    const q = overrideQuery !== undefined ? overrideQuery : searchQuery;
    if (overrideQuery !== undefined) setSearchQuery(overrideQuery);
    setSearching(true);
    try {
      const res = await searchDocumentsApi({
        q,
        mode: searchMode,
        file_type: filterType || undefined,
        needs_manual_review: filterReview || undefined,
        currency: filterCurrency || undefined,
        supplier: filterSupplier || undefined,
        date_from: filterDateFrom || undefined,
        date_to: filterDateTo || undefined,
        min_total: filterMinTotal || undefined,
        max_total: filterMaxTotal || undefined,
      });
      setSearchRes(res);
    } catch (e) {
      showNotice("err", (e as Error).message);
    } finally {
      setSearching(false);
    }
  };

  useEffect(() => {
    if (activeTab === "search" && !searchRes) {
      handleRunSearch("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab]);

  const handleSaveKeys = async () => {
    setSavingKeys(true);
    try {
      await configureApiKeys({
        gemini_api_key: geminiKeyInput.trim() || undefined,
        groq_api_key: groqKeyInput.trim() || undefined,
      });
      setShowKeyModal(false);
      setGeminiKeyInput("");
      setGroqKeyInput("");
      showNotice("ok", "LLM API key saved to .env and activated immediately.");
      await refreshData();
    } catch (e) {
      showNotice("err", (e as Error).message);
    } finally {
      setSavingKeys(false);
    }
  };

  const filteredDocuments = documents.filter((d) => {
    if (docFilter === "REVIEW") return d.needs_manual_review && d.status === "COMPLETED";
    if (docFilter === "VERIFIED")
      return !d.needs_manual_review && d.status === "COMPLETED";
    if (docFilter === "PROCESSING")
      return d.status === "QUEUED" || d.status === "PROCESSING";
    if (docFilter === "FAILED") return d.status === "FAILED";
    return true;
  });

  const formatBytes = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-3.5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <Layers className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-slate-900">
                  CareGuide Document Intelligence
                </h1>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                  v1.0 Enterprise
                </span>
              </div>
              <p className="text-xs text-slate-500">
                Automated OCR • Zero-Hallucination Extraction • Financial Validation • Vector Search
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <a
              href={getExportUrl("csv")}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" /> Export CSV
            </a>
            <a
              href={getExportUrl("json")}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" /> Export JSON
            </a>
            <button
              onClick={() => setShowKeyModal(true)}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
                stats?.llm_configured
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              <KeyRound className="h-3.5 w-3.5" />
              {stats?.llm_configured
                ? `LLM Active: ${stats.llm_provider}`
                : "Configure Free Gemini API Key"}
            </button>

            <button
              onClick={handleLoadDemo}
              disabled={loadingDemo}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-slate-800 disabled:opacity-50"
            >
              {loadingDemo ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-amber-300" />
              )}
              Load 5-File Demo Pack
            </button>
          </div>
        </div>
      </header>

      {/* Toast Notification */}
      {toast && (
        <div className="mx-auto mt-4 max-w-7xl px-6">
          <div
            className={`flex items-center justify-between rounded-xl border px-4 py-2.5 text-xs font-medium shadow-xs ${
              toast.type === "ok"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-rose-200 bg-rose-50 text-rose-900"
            }`}
          >
            <span>{toast.msg}</span>
            <button
              onClick={() => setToast(null)}
              className="ml-4 text-xs underline opacity-75"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-7xl px-6 py-6 space-y-6">
        {/* KPI Metrics Strip */}
        <section className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 lg:grid-cols-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-slate-500">Total Documents</p>
            <p className="mt-1 text-2xl font-bold text-slate-900">
              {stats?.total_documents ?? 0}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              {stats?.total_pages_processed ?? 0} pages/sheets parsed
            </p>
          </div>

          <div className="rounded-2xl border border-emerald-200/80 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-emerald-700">Auto-Verified</p>
            <p className="mt-1 text-2xl font-bold text-emerald-700">
              {stats?.auto_verified ?? 0}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              100% math & schema valid
            </p>
          </div>

          <div className="rounded-2xl border border-amber-200/90 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-amber-700">
              Needs Manual Review
            </p>
            <p className="mt-1 text-2xl font-bold text-amber-700">
              {stats?.needs_manual_review ?? 0}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Flagged by validation rules
            </p>
          </div>

          <div className="rounded-2xl border border-indigo-200/80 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-indigo-700">Active Queue</p>
            <div className="mt-1 flex items-center gap-2">
              <p className="text-2xl font-bold text-indigo-700">
                {stats?.queued_or_processing ?? 0}
              </p>
              {(stats?.queued_or_processing ?? 0) > 0 && (
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
              )}
            </div>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Background OCR & AI workers
            </p>
          </div>

          <div className="rounded-2xl border border-rose-200/80 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-rose-700">Failed / Corrupted</p>
            <p className="mt-1 text-2xl font-bold text-rose-700">
              {stats?.failed_documents ?? 0}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              One-click reprocess ready
            </p>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
            <p className="text-xs font-medium text-slate-500">Avg Latency</p>
            <p className="mt-1 text-2xl font-bold text-slate-900">
              {stats ? `${Math.round(stats.avg_processing_time_ms)} ms` : "0 ms"}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              End-to-end pipeline speed
            </p>
          </div>
        </section>

        {/* Primary Workspace Navigation Tabs */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setActiveTab("documents")}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                activeTab === "documents"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
              }`}
            >
              <UploadCloud className="h-4 w-4" />
              Documents & Live Queue ({documents.length})
            </button>

            <button
              onClick={() => setActiveTab("search")}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                activeTab === "search"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
              }`}
            >
              <Search className="h-4 w-4" />
              Hybrid & Semantic Vector Search
            </button>

            <button
              onClick={() => setActiveTab("cross_verify")}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                activeTab === "cross_verify"
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
              }`}
            >
              <GitCompare className="h-4 w-4" />
              Cross-Verification (PDF ↔ Excel / PDF)
            </button>
          </div>

          <button
            onClick={refreshData}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>

        {/* ==================== TAB 1: DOCUMENTS & UPLOAD QUEUE ==================== */}
        {activeTab === "documents" && (
          <div className="space-y-6">
            {/* Multi-File Dropzone */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                if (e.dataTransfer.files) {
                  handleFilesSelected(e.dataTransfer.files);
                }
              }}
              onClick={() => fileInputRef.current?.click()}
              className={`cursor-pointer rounded-2xl border-2 border-dashed p-8 text-center transition ${
                dragOver
                  ? "border-indigo-500 bg-indigo-50/70"
                  : "border-slate-300 bg-white hover:border-indigo-400 hover:bg-slate-50/80"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
                className="hidden"
                onChange={(e) => {
                  if (e.target.files) handleFilesSelected(e.target.files);
                }}
              />
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                {uploading ? (
                  <Loader2 className="h-6 w-6 animate-spin" />
                ) : (
                  <UploadCloud className="h-6 w-6" />
                )}
              </div>
              <h2 className="mt-3 text-sm font-semibold text-slate-900">
                {uploading
                  ? "Uploading documents to background worker queue..."
                  : "Drop multiple invoices, receipts, scans, or Excel/CSV ledgers here — or click to browse"}
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Supports <strong>PDF</strong> (digital, scanned & 1000+ page batches),{" "}
                <strong>JPG, PNG, Multi-Frame TIFF</strong>, and multi-sheet{" "}
                <strong>XLSX, XLS, CSV</strong>
              </p>
            </div>

            {/* Filter Pills */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    ["ALL", "All Documents"],
                    ["REVIEW", "Flagged for Review"],
                    ["VERIFIED", "Verified Clean"],
                    ["PROCESSING", "Queued / Processing"],
                    ["FAILED", "Failed Jobs"],
                  ] as [DocFilter, string][]
                ).map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => setDocFilter(key)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                      docFilter === key
                        ? "bg-slate-900 text-white"
                        : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="text-xs text-slate-500">
                Showing {filteredDocuments.length} of {documents.length} document(s)
              </span>
            </div>

            {/* Documents Table */}
            <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xs">
              {filteredDocuments.length === 0 ? (
                <div className="p-12 text-center">
                  <FileText className="mx-auto h-9 w-9 text-slate-300" />
                  <p className="mt-3 text-sm font-medium text-slate-700">
                    No documents in this view yet
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Upload files above or click &ldquo;Load 5-File Demo Pack&rdquo; in the top bar to test instantly.
                  </p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-4 py-3">Document</th>
                        <th className="px-4 py-3">Pipeline Progress</th>
                        <th className="px-4 py-3">Invoice # & Date</th>
                        <th className="px-4 py-3">Supplier / Customer</th>
                        <th className="px-4 py-3">Total</th>
                        <th className="px-4 py-3">Validation Status</th>
                        <th className="px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {filteredDocuments.map((doc) => (
                        <tr
                          key={doc.id}
                          className="hover:bg-slate-50/90 transition"
                        >
                          <td className="px-4 py-3.5">
                            <div className="flex items-center gap-2.5">
                              <span
                                className={`inline-flex w-12 justify-center rounded-md px-1.5 py-1 text-[10px] font-bold uppercase ${
                                  ["xlsx", "xls", "csv"].includes(doc.file_type)
                                    ? "bg-emerald-100 text-emerald-800"
                                    : doc.file_type === "pdf"
                                    ? "bg-rose-100 text-rose-800"
                                    : "bg-sky-100 text-sky-800"
                                }`}
                              >
                                {doc.file_type}
                              </span>
                              <div className="min-w-0">
                                <button
                                  onClick={() => setSelectedDocId(doc.id)}
                                  className="block max-w-[220px] truncate font-semibold text-slate-900 hover:text-indigo-600 text-left"
                                >
                                  {doc.filename}
                                </button>
                                <span className="text-[11px] text-slate-400">
                                  {formatBytes(doc.file_size)} •{" "}
                                  {doc.page_count > 0
                                    ? `${doc.page_count} ${
                                        ["xlsx", "xls", "csv"].includes(
                                          doc.file_type
                                        )
                                          ? "sheet(s)"
                                          : "page(s)"
                                      }`
                                    : "queued"}
                                  {doc.processing_time_ms != null
                                    ? ` • ${Math.round(doc.processing_time_ms)}ms`
                                    : ""}
                                </span>
                              </div>
                            </div>
                          </td>

                          <td className="px-4 py-3.5">
                            <div className="w-40">
                              <div className="flex items-center justify-between text-[11px]">
                                <span className="font-medium text-slate-700">
                                  {doc.stage}
                                </span>
                                <span className="font-mono text-slate-500">
                                  {Math.round(doc.progress_pct)}%
                                </span>
                              </div>
                              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                                <div
                                  className={`h-full transition-all duration-300 ${
                                    doc.status === "FAILED"
                                      ? "bg-rose-500"
                                      : doc.status === "COMPLETED"
                                      ? "bg-emerald-500"
                                      : "bg-indigo-600"
                                  }`}
                                  style={{
                                    width: `${
                                      doc.status === "FAILED"
                                        ? 100
                                        : Math.max(5, doc.progress_pct)
                                    }%`,
                                  }}
                                />
                              </div>
                              {doc.status === "PROCESSING" && doc.page_count > 1 && (
                                <span className="mt-0.5 block text-[10px] text-indigo-600">
                                  Pages: {doc.pages_processed}/{doc.page_count}
                                </span>
                              )}
                            </div>
                          </td>

                          <td className="px-4 py-3.5">
                            {doc.invoice ? (
                              <div>
                                <span className="font-mono font-semibold text-slate-900">
                                  {doc.invoice.invoice_number || (
                                    <span className="italic text-slate-400">
                                      null (missing)
                                    </span>
                                  )}
                                </span>
                                <span className="block text-[11px] text-slate-500">
                                  {doc.invoice.invoice_date || "No date"}
                                </span>
                              </div>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>

                          <td className="px-4 py-3.5">
                            {doc.invoice ? (
                              <div className="max-w-[200px]">
                                <span className="block truncate font-medium text-slate-800">
                                  {doc.invoice.supplier_name || "Unknown Supplier"}
                                </span>
                                <span className="block truncate text-[11px] text-slate-500">
                                  → {doc.invoice.customer_name || "null"}
                                </span>
                              </div>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>

                          <td className="px-4 py-3.5 font-semibold text-slate-900">
                            {doc.invoice?.total != null ? (
                              <span>
                                {doc.invoice.currency || ""}{" "}
                                {doc.invoice.total.toLocaleString(undefined, {
                                  minimumFractionDigits: 2,
                                  maximumFractionDigits: 2,
                                })}
                              </span>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>

                          <td className="px-4 py-3.5">
                            {doc.status === "FAILED" ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-[11px] font-semibold text-rose-800">
                                <AlertCircle className="h-3.5 w-3.5" />
                                {doc.error_code || "FAILED"}
                              </span>
                            ) : doc.status !== "COMPLETED" ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-medium text-indigo-700">
                                <Loader2 className="h-3 w-3 animate-spin" />
                                Processing
                              </span>
                            ) : doc.needs_manual_review ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900">
                                <AlertTriangle className="h-3.5 w-3.5" />
                                Review ({doc.issue_count} flag
                                {doc.issue_count === 1 ? "" : "s"})
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Verified
                                {doc.invoice?.manually_corrected ? " (Edited)" : ""}
                              </span>
                            )}
                          </td>

                          <td className="px-4 py-3.5 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                onClick={() => setSelectedDocId(doc.id)}
                                className="rounded-lg bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                              >
                                Inspect / Edit
                              </button>
                              {doc.status === "FAILED" && (
                                <button
                                  onClick={async () => {
                                    await reprocessDocument(doc.id);
                                    refreshData();
                                  }}
                                  title="Retry failed job"
                                  className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100"
                                >
                                  <RefreshCw className="h-3.5 w-3.5" />
                                </button>
                              )}
                              <button
                                onClick={async () => {
                                  await deleteDocument(doc.id);
                                  refreshData();
                                }}
                                title="Delete document"
                                className="rounded-lg border border-slate-200 p-1.5 text-slate-400 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ==================== TAB 2: HYBRID & SEMANTIC VECTOR SEARCH ==================== */}
        {activeTab === "search" && (
          <div className="space-y-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
              <div className="flex flex-col gap-3 sm:flex-row">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                  <input
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleRunSearch();
                    }}
                    placeholder="Search by invoice #, vendor, or semantic concept (e.g. 'clinical patient nursing monitors', 'cloud SaaS portal')..."
                    className="w-full rounded-xl border border-slate-300 py-2.5 pl-10 pr-4 text-sm focus:border-indigo-500 focus:outline-none"
                  />
                </div>
                <select
                  value={searchMode}
                  onChange={(e) =>
                    setSearchMode(
                      e.target.value as "hybrid" | "semantic" | "keyword"
                    )
                  }
                  className="rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-xs font-semibold text-slate-800"
                >
                  <option value="hybrid">Hybrid (Keyword + Vector Semantic)</option>
                  <option value="semantic">Semantic Vector Search Only</option>
                  <option value="keyword">Exact Keyword Match Only</option>
                </select>
                <button
                  onClick={() => handleRunSearch()}
                  disabled={searching}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {searching ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Zap className="h-4 w-4" />
                  )}
                  Search
                </button>
              </div>

              {/* Sample Semantic Query Chips */}
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="text-slate-400 mr-1">Try semantic queries:</span>
                {[
                  "patient homecare clinical medical supplies",
                  "cloud healthcare scheduling software subscription",
                  "ergonomic classroom furniture",
                  "HVAC building property maintenance",
                  "INV-CG-2026-102",
                ].map((sample) => (
                  <button
                    key={sample}
                    onClick={() => handleRunSearch(sample)}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-700 hover:border-indigo-300 hover:bg-indigo-50"
                  >
                    {sample}
                  </button>
                ))}
              </div>

              {/* Structured Filters */}
              <div className="grid grid-cols-2 gap-2.5 border-t border-slate-100 pt-3 sm:grid-cols-4 lg:grid-cols-8">
                <select
                  value={filterType}
                  onChange={(e) => setFilterType(e.target.value)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                >
                  <option value="">All File Types</option>
                  <option value="pdf">PDF</option>
                  <option value="png">PNG</option>
                  <option value="jpg">JPG</option>
                  <option value="tiff">TIFF</option>
                  <option value="xlsx">XLSX</option>
                  <option value="xls">XLS</option>
                  <option value="csv">CSV</option>
                </select>

                <select
                  value={filterReview}
                  onChange={(e) => setFilterReview(e.target.value)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                >
                  <option value="">Any Review State</option>
                  <option value="true">Needs Manual Review</option>
                  <option value="false">Verified Clean</option>
                </select>

                <input
                  value={filterCurrency}
                  onChange={(e) => setFilterCurrency(e.target.value)}
                  placeholder="Currency (USD)"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs uppercase"
                />

                <input
                  value={filterSupplier}
                  onChange={(e) => setFilterSupplier(e.target.value)}
                  placeholder="Supplier filter"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />

                <input
                  type="date"
                  value={filterDateFrom}
                  onChange={(e) => setFilterDateFrom(e.target.value)}
                  title="Date From"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />

                <input
                  type="date"
                  value={filterDateTo}
                  onChange={(e) => setFilterDateTo(e.target.value)}
                  title="Date To"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />

                <input
                  type="number"
                  value={filterMinTotal}
                  onChange={(e) => setFilterMinTotal(e.target.value)}
                  placeholder="Min Total"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />

                <input
                  type="number"
                  value={filterMaxTotal}
                  onChange={(e) => setFilterMaxTotal(e.target.value)}
                  placeholder="Max Total"
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                />
              </div>
            </div>

            {searchRes && (
              <div className="space-y-3">
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>
                    Found <strong>{searchRes.total}</strong> matching document(s) •
                    Mode: <strong className="uppercase">{searchRes.mode}</strong> •
                    Vector Engine: <strong>{searchRes.embedding_backend}</strong>
                  </span>
                </div>

                {searchRes.results.length === 0 ? (
                  <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500">
                    No matching documents found for this query and filter combination.
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3">
                    {searchRes.results.map((hit) => (
                      <div
                        key={hit.document.id}
                        onClick={() => setSelectedDocId(hit.document.id)}
                        className="cursor-pointer rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs transition hover:border-indigo-300 hover:shadow-sm"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="rounded bg-indigo-100 px-2 py-0.5 text-[10px] font-bold uppercase text-indigo-800">
                              {hit.document.file_type}
                            </span>
                            <span className="text-sm font-semibold text-slate-900">
                              {hit.document.filename}
                            </span>
                            {hit.matched_section && (
                              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] text-slate-600">
                                {hit.matched_section}
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-2 text-[11px]">
                            <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                              Relevance: {Math.round(hit.score * 100)}%
                            </span>
                            <span className="text-slate-400">
                              (Keyword {Math.round(hit.keyword_score * 100)}% •
                              Semantic {Math.round(hit.semantic_score * 100)}%)
                            </span>
                          </div>
                        </div>

                        {hit.document.invoice && (
                          <div className="mt-2 flex flex-wrap gap-4 text-xs text-slate-600">
                            <span>
                              Invoice:{" "}
                              <strong className="font-mono text-slate-800">
                                {hit.document.invoice.invoice_number || "null"}
                              </strong>
                            </span>
                            <span>
                              Supplier:{" "}
                              <strong className="text-slate-800">
                                {hit.document.invoice.supplier_name || "null"}
                              </strong>
                            </span>
                            <span>
                              Total:{" "}
                              <strong className="text-slate-900">
                                {hit.document.invoice.currency || ""}{" "}
                                {hit.document.invoice.total ?? "null"}
                              </strong>
                            </span>
                          </div>
                        )}

                        {hit.matched_snippet && (
                          <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 font-mono text-[11px] text-slate-600 line-clamp-2">
                            {hit.matched_snippet}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* ==================== TAB 3: CROSS-VERIFICATION (PDF <-> EXCEL / PDF) ==================== */}
        {activeTab === "cross_verify" && (
          <div className="space-y-5">
            {/* Direct Side-by-Side PDF-PDF & PDF-Excel Comparator */}
            <div className="rounded-2xl border border-indigo-200/80 bg-white p-5 shadow-2xs space-y-4">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Direct Side-by-Side Document Comparator (PDF ↔ PDF &amp; PDF ↔ Excel/CSV)
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Select any two processed documents below to run an explicit field-by-field reconciliation (automatically locates the matching invoice row inside multi-sheet Excel/CSV ledgers).
                </p>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
                <select
                  value={compareSourceId}
                  onChange={(e) => setCompareSourceId(e.target.value)}
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs sm:col-span-5"
                >
                  <option value="">Select Source Document A (e.g. PDF / Image)...</option>
                  {documents
                    .filter((d) => d.status === "COMPLETED")
                    .map((d) => (
                      <option key={d.id} value={d.id}>
                        [{d.file_type.toUpperCase()}] {d.filename} (
                        {d.invoice?.invoice_number || "no inv#"})
                      </option>
                    ))}
                </select>

                <select
                  value={compareTargetId}
                  onChange={(e) => setCompareTargetId(e.target.value)}
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs sm:col-span-5"
                >
                  <option value="">Select Target Document B (e.g. PDF / Excel / CSV)...</option>
                  {documents
                    .filter((d) => d.status === "COMPLETED")
                    .map((d) => (
                      <option key={d.id} value={d.id}>
                        [{d.file_type.toUpperCase()}] {d.filename} (
                        {d.invoice?.invoice_number || "multi-row"})
                      </option>
                    ))}
                </select>

                <button
                  disabled={!compareSourceId || !compareTargetId || comparing}
                  onClick={async () => {
                    setComparing(true);
                    try {
                      const res = await compareTwoDocumentsApi(
                        compareSourceId,
                        compareTargetId
                      );
                      setCompareResult(res);
                    } catch (e) {
                      showNotice("err", (e as Error).message);
                    } finally {
                      setComparing(false);
                    }
                  }}
                  className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 sm:col-span-2"
                >
                  {comparing ? "Comparing..." : "Compare Now"}
                </button>
              </div>

              {compareResult && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-slate-900">
                      {compareResult.summary}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-bold ${
                        compareResult.overall_status === "MATCHED"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {compareResult.comparison_type} • {compareResult.match_score_pct}% Match
                    </span>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-500">
                        <tr>
                          <th className="px-3 py-2">Field</th>
                          <th className="px-3 py-2">{compareResult.source_filename}</th>
                          <th className="px-3 py-2">
                            {compareResult.target_filename}
                            {compareResult.matched_target_sheet
                              ? ` (${compareResult.matched_target_sheet})`
                              : ""}
                          </th>
                          <th className="px-3 py-2">Verification</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {compareResult.field_comparisons.map((row) => (
                          <tr key={row.field}>
                            <td className="px-3 py-1.5 font-medium text-slate-700">
                              {row.field}
                            </td>
                            <td className="px-3 py-1.5 font-mono text-slate-800">
                              {row.source_value != null ? String(row.source_value) : "null"}
                            </td>
                            <td className="px-3 py-1.5 font-mono text-slate-800">
                              {row.target_value != null ? String(row.target_value) : "null"}
                            </td>
                            <td className="px-3 py-1.5">
                              {row.matched ? (
                                <span className="font-semibold text-emerald-700">
                                  ✓ {row.note}
                                </span>
                              ) : (
                                <span className="font-semibold text-rose-700">
                                  ✕ {row.note}
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">
                    Automated Cross-Verification Engine (PDF ↔ Excel & PDF ↔ PDF)
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Automatically reconciles extracted PDF/Image invoices against uploaded multi-sheet Excel/CSV master ledgers and detects cross-document discrepancies or duplicates.
                  </p>
                </div>
                {crossReport && (
                  <div className="flex items-center gap-3 text-xs">
                    <span className="rounded-xl bg-emerald-50 px-3 py-1.5 font-semibold text-emerald-800">
                      Matched: {crossReport.matched_count}
                    </span>
                    <span className="rounded-xl bg-rose-50 px-3 py-1.5 font-semibold text-rose-800">
                      Discrepancies: {crossReport.discrepancy_count}
                    </span>
                    <span className="rounded-xl bg-slate-100 px-3 py-1.5 font-medium text-slate-700">
                      Single Source: {crossReport.single_source_count}
                    </span>
                  </div>
                )}
              </div>
            </div>

            {!crossReport || crossReport.items.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500">
                Upload PDFs/Images alongside an Excel or CSV ledger (or click &ldquo;Load 5-File Demo Pack&rdquo;) to inspect cross-verification results.
              </div>
            ) : (
              <div className="space-y-3">
                {crossReport.items.map((item) => (
                  <div
                    key={item.invoice_number}
                    className={`rounded-2xl border bg-white p-5 shadow-2xs ${
                      item.status === "DISCREPANCY"
                        ? "border-rose-200"
                        : item.status === "MATCHED"
                        ? "border-emerald-200"
                        : "border-slate-200"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <span className="font-mono text-sm font-bold text-slate-900">
                          {item.invoice_number}
                        </span>
                        {item.status === "MATCHED" && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                            <CheckCircle2 className="h-3.5 w-3.5" /> Cross-Verified Match
                          </span>
                        )}
                        {item.status === "DISCREPANCY" && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-[11px] font-semibold text-rose-800">
                            <AlertTriangle className="h-3.5 w-3.5" /> Cross-Document Discrepancy
                          </span>
                        )}
                        {item.status === "SINGLE_SOURCE" && (
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                            Single Document Source
                          </span>
                        )}
                      </div>
                    </div>

                    {item.discrepancies.length > 0 && (
                      <div className="mt-3 rounded-xl bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900">
                        {item.discrepancies.map((d, i) => (
                          <p key={i} className="font-medium">
                            • {d}
                          </p>
                        ))}
                      </div>
                    )}

                    <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-xs">
                        <p className="flex items-center gap-1.5 font-semibold text-slate-700">
                          <FileText className="h-3.5 w-3.5 text-rose-600" />
                          PDF / Scanned Image Sources ({item.pdf_documents.length})
                        </p>
                        {item.pdf_documents.length === 0 ? (
                          <p className="mt-1 text-slate-400">
                            No individual PDF/Image uploaded for this invoice
                          </p>
                        ) : (
                          item.pdf_documents.map((p, idx) => (
                            <div
                              key={idx}
                              onClick={() =>
                                setSelectedDocId(String(p.document_id))
                              }
                              className="mt-1.5 flex cursor-pointer items-center justify-between rounded-lg bg-white px-2.5 py-1.5 border border-slate-200/70 hover:border-indigo-300"
                            >
                              <span className="truncate font-medium text-slate-800">
                                {String(p.filename)}
                              </span>
                              <span className="font-mono font-semibold text-slate-900">
                                {String(p.currency ?? "")} {String(p.total ?? "null")}
                              </span>
                            </div>
                          ))
                        )}
                      </div>

                      <div className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-xs">
                        <p className="flex items-center gap-1.5 font-semibold text-slate-700">
                          <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
                          Excel / CSV Ledger Sources ({item.spreadsheet_records.length})
                        </p>
                        {item.spreadsheet_records.length === 0 ? (
                          <p className="mt-1 text-slate-400">
                            Not listed in any uploaded Excel/CSV ledger
                          </p>
                        ) : (
                          item.spreadsheet_records.map((s, idx) => (
                            <div
                              key={idx}
                              onClick={() =>
                                setSelectedDocId(String(s.document_id))
                              }
                              className="mt-1.5 flex cursor-pointer items-center justify-between rounded-lg bg-white px-2.5 py-1.5 border border-slate-200/70 hover:border-indigo-300"
                            >
                              <span className="truncate font-medium text-slate-800">
                                {String(s.filename)}
                                {s.sheet_name ? ` (${String(s.sheet_name)})` : ""}
                              </span>
                              <span className="font-mono font-semibold text-slate-900">
                                {String(s.currency ?? "")} {String(s.total ?? "null")}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </main>

      {/* Split-Screen Document Inspector & Manual Correction Modal */}
      {selectedDocId && (
        <DocumentInspectorModal
          documentId={selectedDocId}
          onClose={() => setSelectedDocId(null)}
          onUpdated={refreshData}
        />
      )}

      {/* Free LLM API Key Configuration Modal */}
      {showKeyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cpu className="h-5 w-5 text-indigo-600" />
                <h3 className="text-base font-bold text-slate-900">
                  LLM & Embeddings Configuration
                </h3>
              </div>
              <button
                onClick={() => setShowKeyModal(false)}
                className="text-sm text-slate-400 hover:text-slate-700"
              >
                ✕
              </button>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-500">
              Paste your free <strong>Google Gemini API Key</strong> (from{" "}
              <a
                href="https://aistudio.google.com/apikey"
                target="_blank"
                rel="noreferrer"
                className="text-indigo-600 underline"
              >
                aistudio.google.com/apikey
              </a>
              ) to activate Gemini 2.5 Flash structured JSON extraction & cloud embeddings. The system also works offline automatically using our zero-hallucination deterministic parser.
            </p>

            <div className="mt-4 space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  Google Gemini API Key (Recommended Free Tier)
                </label>
                <input
                  type="password"
                  value={geminiKeyInput}
                  onChange={(e) => setGeminiKeyInput(e.target.value)}
                  placeholder="AIzaSy..."
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  Optional Groq Free API Key (Fallback Llama-3.3-70B)
                </label>
                <input
                  type="password"
                  value={groqKeyInput}
                  onChange={(e) => setGroqKeyInput(e.target.value)}
                  placeholder="gsk_..."
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={() => setShowKeyModal(false)}
                className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveKeys}
                disabled={savingKeys}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {savingKeys ? "Saving..." : "Save & Activate"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
