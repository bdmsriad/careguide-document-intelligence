"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Code2,
  Copy,
  Download,
  Eye,
  FileText,
  Plus,
  RefreshCw,
  Save,
  ScanSearch,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import {
  API_BASE,
  DocumentDetail,
  DocumentRegionsResponse,
  fetchDocumentDetail,
  fetchDocumentRegions,
  getDocumentFileUrl,
  LineItem,
  reprocessDocument,
  submitManualCorrections,
} from "@/lib/api";

interface Props {
  documentId: string;
  onClose: () => void;
  onUpdated: () => void;
}

export default function DocumentInspectorModal({
  documentId,
  onClose,
  onUpdated,
}: Props) {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [leftTab, setLeftTab] = useState<"preview" | "xray" | "text" | "json">(
    "preview"
  );
  const [banner, setBanner] = useState<string | null>(null);
  const [xrayData, setXrayData] = useState<DocumentRegionsResponse | null>(null);
  const [xrayPage, setXrayPage] = useState(1);
  const [xrayLoading, setXrayLoading] = useState(false);
  const [subRecordFilter, setSubRecordFilter] = useState("");

  // Editable invoice form state
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [currency, setCurrency] = useState("");
  const [subtotal, setSubtotal] = useState("");
  const [tax, setTax] = useState("");
  const [total, setTotal] = useState("");
  const [lineItems, setLineItems] = useState<LineItem[]>([]);
  const [markReviewed, setMarkReviewed] = useState(true);
  const [reviewerName, setReviewerName] = useState("Operations Analyst");

  const loadDetail = async () => {
    setLoading(true);
    try {
      const d = await fetchDocumentDetail(documentId);
      setDetail(d);
      const inv = d.invoice;
      setInvoiceNumber(inv?.invoice_number ?? "");
      setInvoiceDate(inv?.invoice_date ?? "");
      setSupplierName(inv?.supplier_name ?? "");
      setCustomerName(inv?.customer_name ?? "");
      setCurrency(inv?.currency ?? "");
      setSubtotal(inv?.subtotal != null ? String(inv.subtotal) : "");
      setTax(inv?.tax != null ? String(inv.tax) : "");
      setTotal(inv?.total != null ? String(inv.total) : "");
      setLineItems(inv?.line_items ? [...inv.line_items] : []);
      if (["xlsx", "xls", "csv", "tiff"].includes(d.file_type)) {
        setLeftTab("text");
      } else {
        setLeftTab("preview");
      }
    } catch (e) {
      setBanner((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDetail();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [documentId]);

  useEffect(() => {
    if (
      leftTab === "xray" &&
      detail &&
      !["xlsx", "xls", "csv"].includes(detail.file_type)
    ) {
      setXrayLoading(true);
      fetchDocumentRegions(detail.id, xrayPage)
        .then(setXrayData)
        .catch(() => {})
        .finally(() => setXrayLoading(false));
    }
  }, [leftTab, detail, xrayPage]);

  const parseOptNum = (v: string): number | null => {
    const trimmed = v.trim();
    if (!trimmed) return null;
    const n = Number(trimmed);
    return Number.isFinite(n) ? n : null;
  };

  const handleRecalculateTotals = () => {
    const sum = lineItems.reduce((acc, li) => acc + (li.amount ?? 0), 0);
    const roundedSub = Math.round(sum * 100) / 100;
    const taxVal = parseOptNum(tax) ?? 0;
    const roundedTot = Math.round((roundedSub + taxVal) * 100) / 100;
    setSubtotal(String(roundedSub));
    setTotal(String(roundedTot));
  };

  const handleSave = async () => {
    if (!detail) return;
    setSaving(true);
    setBanner(null);
    try {
      const updated = await submitManualCorrections(detail.id, {
        invoice_number: invoiceNumber.trim() || null,
        invoice_date: invoiceDate.trim() || null,
        supplier_name: supplierName.trim() || null,
        customer_name: customerName.trim() || null,
        currency: currency.trim().toUpperCase() || null,
        subtotal: parseOptNum(subtotal),
        tax: parseOptNum(tax),
        total: parseOptNum(total),
        line_items: lineItems,
        mark_reviewed: markReviewed,
        reviewer_name: reviewerName || "Operations Reviewer",
      });
      setDetail(updated);
      setBanner("Saved corrections & re-ran financial validation rules.");
      onUpdated();
    } catch (e) {
      setBanner((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const handleReprocess = async () => {
    if (!detail) return;
    setReprocessing(true);
    try {
      await reprocessDocument(detail.id);
      onUpdated();
      onClose();
    } catch (e) {
      setBanner((e as Error).message);
      setReprocessing(false);
    }
  };

  const updateLineItem = (idx: number, field: keyof LineItem, raw: string) => {
    setLineItems((prev) =>
      prev.map((item, i) => {
        if (i !== idx) return item;
        if (field === "description") {
          return { ...item, description: raw };
        }
        const num = raw.trim() === "" ? null : Number(raw);
        const updated = {
          ...item,
          [field]: num != null && Number.isFinite(num) ? num : null,
        };
        if (
          (field === "quantity" || field === "unit_price") &&
          updated.quantity != null &&
          updated.unit_price != null
        ) {
          updated.amount =
            Math.round(updated.quantity * updated.unit_price * 100) / 100;
        }
        return updated;
      })
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-3 backdrop-blur-xs">
      <div className="flex h-[92vh] w-full max-w-7xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        {/* Top Bar */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-6 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <span className="rounded-md bg-indigo-100 px-2 py-0.5 text-xs font-bold uppercase text-indigo-700">
                {detail?.file_type || "DOC"}
              </span>
              <h2 className="truncate text-lg font-semibold text-slate-900">
                {detail?.filename || "Loading document..."}
              </h2>
              {detail?.needs_manual_review ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
                  <AlertTriangle className="h-3.5 w-3.5" /> Manual Review Required
                </span>
              ) : detail?.status === "COMPLETED" ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Verified Clean
                </span>
              ) : null}
            </div>
            {detail && (
              <p className="mt-1 text-xs text-slate-500">
                Mode: <strong className="text-slate-700">{detail.extraction_mode || "N/A"}</strong>{" "}
                • Pages/Sheets: <strong className="text-slate-700">{detail.page_count}</strong>{" "}
                • Engine:{" "}
                <strong className="text-slate-700">
                  {detail.invoice?.extraction_method || "N/A"}
                </strong>{" "}
                • Confidence:{" "}
                <strong className="text-slate-700">
                  {detail.invoice
                    ? `${Math.round(detail.invoice.confidence_score * 100)}%`
                    : "N/A"}
                </strong>{" "}
                • Speed:{" "}
                <strong className="text-slate-700">
                  {detail.processing_time_ms != null
                    ? `${Math.round(detail.processing_time_ms)} ms`
                    : "N/A"}
                </strong>
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            {detail && (
              <>
                <a
                  href={getDocumentFileUrl(detail.id)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Download className="h-3.5 w-3.5" /> Original File
                </a>
                <button
                  onClick={handleReprocess}
                  disabled={reprocessing}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${reprocessing ? "animate-spin" : ""}`}
                  />
                  Reprocess Job
                </button>
              </>
            )}
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-800"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {banner && (
          <div className="border-b border-indigo-100 bg-indigo-50 px-6 py-2 text-xs font-medium text-indigo-800">
            {banner}
          </div>
        )}

        {loading || !detail ? (
          <div className="flex flex-1 items-center justify-center text-sm text-slate-500">
            Loading document intelligence data...
          </div>
        ) : (
          <div className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
            {/* LEFT PANE: Source Document / OCR Text / Structured JSON */}
            <div className="flex flex-col border-r border-slate-200 bg-slate-100/70 lg:col-span-5 overflow-hidden">
              <div className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-white px-4 py-2">
                <button
                  onClick={() => setLeftTab("preview")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${
                    leftTab === "preview"
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  <Eye className="h-3.5 w-3.5" /> Preview
                </button>
                {!["xlsx", "xls", "csv"].includes(detail.file_type) && (
                  <button
                    onClick={() => setLeftTab("xray")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-semibold ${
                      leftTab === "xray"
                        ? "bg-indigo-600 text-white"
                        : "bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                    }`}
                  >
                    <ScanSearch className="h-3.5 w-3.5" /> AI Box X-Ray
                  </button>
                )}
                <button
                  onClick={() => setLeftTab("text")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${
                    leftTab === "text"
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  <FileText className="h-3.5 w-3.5" /> OCR / Text
                </button>
                <button
                  onClick={() => setLeftTab("json")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${
                    leftTab === "json"
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  <Code2 className="h-3.5 w-3.5" /> JSON
                </button>
              </div>

              <div className="flex-1 overflow-auto p-4">
                {leftTab === "xray" && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[11px]">
                      <div className="flex items-center gap-2">
                        <span className="inline-block h-2.5 w-2.5 rounded-xs bg-indigo-500" />
                        <span>Invoice ID / Date</span>
                        <span className="inline-block h-2.5 w-2.5 rounded-xs bg-emerald-500 ml-1" />
                        <span>Amounts</span>
                        <span className="inline-block h-2.5 w-2.5 rounded-xs bg-amber-500 ml-1" />
                        <span>Text Blocks</span>
                      </div>
                      {xrayData && xrayData.total_pages > 1 && (
                        <div className="flex items-center gap-1.5">
                          <button
                            disabled={xrayPage <= 1}
                            onClick={() => setXrayPage((p) => Math.max(1, p - 1))}
                            className="rounded border px-2 py-0.5 disabled:opacity-40"
                          >
                            Prev
                          </button>
                          <span>
                            Page {xrayPage}/{xrayData.total_pages}
                          </span>
                          <button
                            disabled={xrayPage >= xrayData.total_pages}
                            onClick={() => setXrayPage((p) => p + 1)}
                            className="rounded border px-2 py-0.5 disabled:opacity-40"
                          >
                            Next
                          </button>
                        </div>
                      )}
                    </div>

                    {xrayLoading || !xrayData ? (
                      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
                        Rendering AI bounding-box vision overlay...
                      </div>
                    ) : (
                      <div className="relative inline-block w-full overflow-hidden rounded-xl border border-slate-300 bg-white shadow-xs">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={`${API_BASE}${xrayData.image_url}`}
                          alt="AI X-Ray Document Page"
                          className="block w-full h-auto"
                        />
                        {xrayData.regions.map((reg, idx) => {
                          const borderStyle =
                            reg.tag === "INVOICE_ID" || reg.tag === "DATE"
                              ? "border-indigo-600 bg-indigo-500/15"
                              : reg.tag === "TOTAL_MONEY"
                              ? "border-emerald-600 bg-emerald-500/15"
                              : "border-amber-500/80 bg-amber-400/10";
                          return (
                            <div
                              key={idx}
                              title={`[${reg.tag}] ${reg.text} (${Math.round(
                                reg.confidence * 100
                              )}% conf)`}
                              style={{
                                left: `${reg.x_pct}%`,
                                top: `${reg.y_pct}%`,
                                width: `${reg.w_pct}%`,
                                height: `${reg.h_pct}%`,
                              }}
                              className={`absolute border-2 ${borderStyle} transition hover:bg-indigo-600/30 cursor-crosshair`}
                            />
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
                {leftTab === "preview" && (
                  <div className="flex h-full items-center justify-center rounded-xl border border-slate-200 bg-white overflow-hidden">
                    {detail.file_type === "pdf" ? (
                      <iframe
                        src={getDocumentFileUrl(detail.id)}
                        className="h-full w-full min-h-[500px]"
                        title="PDF Preview"
                      />
                    ) : ["jpg", "png"].includes(detail.file_type) ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={getDocumentFileUrl(detail.id)}
                        alt={detail.filename}
                        className="max-h-full max-w-full object-contain p-2"
                      />
                    ) : (
                      <div className="p-6 text-center text-sm text-slate-600">
                        <p className="font-medium text-slate-800">
                          {detail.file_type.toUpperCase()} Multi-Sheet / Multi-Frame File
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          Switch to the &ldquo;Extracted Text / OCR&rdquo; tab to inspect all parsed sheets & rows, or download the original binary above.
                        </p>
                      </div>
                    )}
                  </div>
                )}

                {leftTab === "text" && (
                  <pre className="whitespace-pre-wrap rounded-xl border border-slate-200 bg-white p-4 font-mono text-xs leading-relaxed text-slate-800">
                    {detail.raw_text || "(No text extracted)"}
                  </pre>
                )}

                {leftTab === "json" && (
                  <div className="relative">
                    <button
                      onClick={() => {
                        navigator.clipboard.writeText(
                          JSON.stringify(detail.invoice, null, 2)
                        );
                        setBanner("Copied structured JSON to clipboard.");
                      }}
                      className="absolute right-3 top-3 inline-flex items-center gap-1 rounded-md bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                    >
                      <Copy className="h-3 w-3" /> Copy JSON
                    </button>
                    <pre className="whitespace-pre-wrap rounded-xl border border-slate-800 bg-slate-950 p-4 font-mono text-xs leading-relaxed text-emerald-300">
                      {JSON.stringify(detail.invoice, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>

            {/* RIGHT PANE: Validation Issues + Manual Correction Studio + Audit History */}
            <div className="flex flex-col overflow-y-auto p-6 lg:col-span-7 space-y-6">
              {/* Failed Document Banner */}
              {detail.status === "FAILED" && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-4">
                  <p className="text-sm font-semibold text-rose-900">
                    Processing Failed: {detail.error_code}
                  </p>
                  <p className="mt-1 text-xs text-rose-700">{detail.error_message}</p>
                </div>
              )}

              {/* Section 0: AI Financial Fraud & Anomaly Risk Score */}
              {(() => {
                const riskObj = (detail.structured_metadata?.risk_analysis ??
                  null) as
                  | {
                      risk_score: number;
                      risk_level: string;
                      risk_factors: string[];
                    }
                  | null;
                const rScore = riskObj?.risk_score ?? detail.risk_score ?? 0;
                const rLevel = riskObj?.risk_level ?? detail.risk_level ?? "LOW";
                const rFactors = riskObj?.risk_factors ?? [];
                return (
                  <div
                    className={`rounded-xl border p-4 text-xs ${
                      rLevel === "HIGH"
                        ? "border-rose-300 bg-rose-50/90 text-rose-950"
                        : rLevel === "MEDIUM"
                        ? "border-amber-300 bg-amber-50/90 text-amber-950"
                        : "border-emerald-200 bg-emerald-50/70 text-emerald-950"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1.5 font-bold">
                        <ShieldAlert className="h-4 w-4" />
                        AI Financial Fraud &amp; Anomaly Risk Assessment
                      </span>
                      <span className="rounded-full bg-white/80 px-2.5 py-0.5 font-mono font-bold shadow-2xs">
                        {rLevel} RISK • {rScore}/100
                      </span>
                    </div>
                    {rFactors.length > 0 && (
                      <ul className="mt-2 space-y-1 opacity-90">
                        {rFactors.map((f, idx) => (
                          <li key={idx}>• {f}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })()}

              {/* Section 1: Validation Issues */}
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Validation & Financial Integrity Checks ({detail.validation_issues.length})
                </h3>
                {detail.validation_issues.length === 0 ? (
                  <div className="mt-2 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                    All validation checks passed (required fields present, line items match subtotal, subtotal + tax = total, no duplicates).
                  </div>
                ) : (
                  <div className="mt-2 space-y-2">
                    {detail.validation_issues.map((iss) => (
                      <div
                        key={iss.id}
                        className={`rounded-xl border px-4 py-3 text-xs ${
                          iss.resolved
                            ? "border-slate-200 bg-slate-50 text-slate-500"
                            : iss.severity === "ERROR"
                            ? "border-rose-200 bg-rose-50 text-rose-900"
                            : "border-amber-200 bg-amber-50 text-amber-900"
                        }`}
                      >
                        <div className="flex items-center justify-between font-semibold">
                          <span>
                            [{iss.severity}] {iss.rule_code}
                            {iss.field_name ? ` • ${iss.field_name}` : ""}
                          </span>
                          {iss.resolved && (
                            <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800">
                              RESOLVED
                            </span>
                          )}
                        </div>
                        <p className="mt-1">{iss.message}</p>
                        {(iss.expected_value || iss.actual_value) && (
                          <p className="mt-1 opacity-80">
                            Expected: <strong>{iss.expected_value ?? "N/A"}</strong> | Actual:{" "}
                            <strong>{iss.actual_value ?? "null"}</strong>
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Section 2: Editable Extracted Fields */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">
                      Extracted Invoice Data & Manual Corrections
                    </h3>
                    <p className="text-xs text-slate-500">
                      Missing or uncertain values remain blank (null) rather than invented. Edit any field to re-validate.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleRecalculateTotals}
                    className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Auto-Sum from Line Items
                  </button>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Invoice Number
                    </label>
                    <input
                      value={invoiceNumber}
                      onChange={(e) => setInvoiceNumber(e.target.value)}
                      placeholder="null (missing)"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Invoice Date (YYYY-MM-DD)
                    </label>
                    <input
                      value={invoiceDate}
                      onChange={(e) => setInvoiceDate(e.target.value)}
                      placeholder="null (missing)"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Supplier / Vendor Name
                    </label>
                    <input
                      value={supplierName}
                      onChange={(e) => setSupplierName(e.target.value)}
                      placeholder="null (missing)"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Customer / Bill-To Name
                    </label>
                    <input
                      value={customerName}
                      onChange={(e) => setCustomerName(e.target.value)}
                      placeholder="null (missing)"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Currency
                    </label>
                    <input
                      value={currency}
                      onChange={(e) => setCurrency(e.target.value)}
                      placeholder="USD"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm uppercase focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Subtotal
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={subtotal}
                      onChange={(e) => setSubtotal(e.target.value)}
                      placeholder="null"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Tax
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={tax}
                      onChange={(e) => setTax(e.target.value)}
                      placeholder="null"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      Total Amount
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={total}
                      onChange={(e) => setTotal(e.target.value)}
                      placeholder="null"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-semibold focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                {/* Line Items Editor */}
                <div className="mt-5">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-semibold uppercase tracking-wider text-slate-600">
                      Line Items ({lineItems.length})
                    </label>
                    <button
                      type="button"
                      onClick={() =>
                        setLineItems((prev) => [
                          ...prev,
                          { description: "", quantity: 1, unit_price: 0, amount: 0 },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
                    >
                      <Plus className="h-3.5 w-3.5" /> Add Line
                    </button>
                  </div>

                  {lineItems.length > 0 && (
                    <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 text-slate-600">
                          <tr>
                            <th className="px-3 py-2">Description</th>
                            <th className="w-20 px-2 py-2">Qty</th>
                            <th className="w-24 px-2 py-2">Unit Price</th>
                            <th className="w-24 px-2 py-2">Amount</th>
                            <th className="w-10 px-2 py-2"></th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {lineItems.map((li, idx) => (
                            <tr key={idx}>
                              <td className="px-2 py-1.5">
                                <input
                                  value={li.description ?? ""}
                                  onChange={(e) =>
                                    updateLineItem(idx, "description", e.target.value)
                                  }
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.quantity ?? ""}
                                  onChange={(e) =>
                                    updateLineItem(idx, "quantity", e.target.value)
                                  }
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.unit_price ?? ""}
                                  onChange={(e) =>
                                    updateLineItem(idx, "unit_price", e.target.value)
                                  }
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.amount ?? ""}
                                  onChange={(e) =>
                                    updateLineItem(idx, "amount", e.target.value)
                                  }
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs font-medium"
                                />
                              </td>
                              <td className="px-2 py-1.5 text-center">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setLineItems((prev) =>
                                      prev.filter((_, i) => i !== idx)
                                    )
                                  }
                                  className="text-slate-400 hover:text-rose-600"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Reviewer Sign-off & Save */}
                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                  <div className="flex items-center gap-4">
                    <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700">
                      <input
                        type="checkbox"
                        checked={markReviewed}
                        onChange={(e) => setMarkReviewed(e.target.checked)}
                        className="rounded border-slate-300 text-indigo-600"
                      />
                      Mark Reviewed & Clear Flag if Valid
                    </label>
                    <input
                      value={reviewerName}
                      onChange={(e) => setReviewerName(e.target.value)}
                      placeholder="Reviewer name"
                      className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
                    />
                  </div>
                  <button
                    onClick={handleSave}
                    disabled={saving}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? "Saving & Validating..." : "Save Corrections & Re-Validate"}
                  </button>
                </div>
              </div>

              {/* Multi-record Spreadsheet / 1000-Page Batch Sub-Invoices Explorer */}
              {detail.invoice?.extra_records &&
                detail.invoice.extra_records.length > 1 && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                        Batch Sub-Invoices Explorer (
                        {detail.invoice.extra_records.length} Records)
                      </h4>
                      <input
                        value={subRecordFilter}
                        onChange={(e) => setSubRecordFilter(e.target.value)}
                        placeholder="Filter sub-invoices by # or vendor..."
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
                      />
                    </div>
                    <div className="max-h-56 overflow-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="text-slate-500">
                          <tr>
                            <th className="py-1 pr-3">Sheet / Page</th>
                            <th className="py-1 pr-3">Invoice #</th>
                            <th className="py-1 pr-3">Supplier</th>
                            <th className="py-1 pr-3">Total</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200/70">
                          {detail.invoice.extra_records
                            .filter((r) => {
                              if (!subRecordFilter.trim()) return true;
                              const q = subRecordFilter.toLowerCase();
                              return (
                                String(r.invoice_number ?? "")
                                  .toLowerCase()
                                  .includes(q) ||
                                String(r.supplier_name ?? "")
                                  .toLowerCase()
                                  .includes(q)
                              );
                            })
                            .map((r, idx) => (
                              <tr key={idx}>
                                <td className="py-1 pr-3 font-medium text-slate-700">
                                  {String(r.sheet_name ?? "Batch Page")}
                                </td>
                                <td className="py-1 pr-3 font-mono">
                                  {String(r.invoice_number ?? "-")}
                                </td>
                                <td className="py-1 pr-3">
                                  {String(r.supplier_name ?? "-")}
                                </td>
                                <td className="py-1 pr-3 font-semibold">
                                  {String(r.currency ?? "")}{" "}
                                  {String(r.total ?? "-")}
                                </td>
                              </tr>
                            ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

              {/* Section 3: Processing History & Audit Trail */}
              <div>
                <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                  <Clock className="h-4 w-4 text-slate-500" />
                  Processing Pipeline & Audit History
                </h3>
                <div className="mt-2 space-y-1.5">
                  {detail.logs.map((lg) => (
                    <div
                      key={lg.id}
                      className="flex items-start justify-between gap-3 rounded-lg border border-slate-200/80 bg-slate-50 px-3 py-2 text-xs"
                    >
                      <div>
                        <span className="font-semibold text-slate-800">
                          [{lg.stage}]
                        </span>{" "}
                        <span className="text-slate-600">{lg.message}</span>
                      </div>
                      <div className="shrink-0 text-right text-[11px] text-slate-400">
                        {lg.duration_ms != null && (
                          <span className="mr-2 font-mono text-slate-600">
                            {Math.round(lg.duration_ms)}ms
                          </span>
                        )}
                        {new Date(lg.created_at).toLocaleTimeString()}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
