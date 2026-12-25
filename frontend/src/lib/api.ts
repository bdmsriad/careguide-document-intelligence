export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface LineItem {
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface ExtractedInvoice {
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  line_items: LineItem[];
  confidence_score: number;
  extraction_method: string;
  uncertain_fields: string[];
  extra_records: Record<string, unknown>[];
  notes: string | null;
  manually_corrected: boolean;
  corrected_by: string | null;
  corrected_at: string | null;
}

export interface ValidationIssue {
  id: string;
  rule_code: string;
  severity: "ERROR" | "WARNING" | "INFO";
  field_name: string | null;
  expected_value: string | null;
  actual_value: string | null;
  message: string;
  resolved: boolean;
}

export interface ProcessingLog {
  id: string;
  stage: string;
  status: string;
  message: string;
  duration_ms: number | null;
  created_at: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type: string;
  file_size: number;
  page_count: number;
  pages_processed: number;
  status: "QUEUED" | "PROCESSING" | "COMPLETED" | "FAILED";
  stage: string;
  progress_pct: number;
  extraction_mode: string | null;
  ocr_confidence: number | null;
  image_quality_score: number | null;
  needs_manual_review: boolean;
  error_code: string | null;
  error_message: string | null;
  retry_count: number;
  processing_time_ms: number | null;
  created_at: string;
  updated_at: string;
  invoice: ExtractedInvoice | null;
  issue_count: number;
  error_issue_count: number;
  risk_score: number;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | string;
}

export interface DocumentDetail extends DocumentSummary {
  mime_type: string;
  content_hash: string | null;
  raw_text: string | null;
  structured_metadata: Record<string, unknown>;
  validation_issues: ValidationIssue[];
  logs: ProcessingLog[];
}

export interface DashboardStats {
  total_documents: number;
  completed_documents: number;
  queued_or_processing: number;
  failed_documents: number;
  needs_manual_review: number;
  auto_verified: number;
  total_pages_processed: number;
  avg_processing_time_ms: number;
  llm_configured: boolean;
  llm_provider: string;
  file_type_breakdown: Record<string, number>;
}

export interface SearchHit {
  document: DocumentSummary;
  score: number;
  keyword_score: number;
  semantic_score: number;
  matched_snippet: string | null;
  matched_section: string | null;
}

export interface SearchResponse {
  query: string;
  mode: string;
  total: number;
  embedding_backend: string;
  results: SearchHit[];
}

export interface CrossVerificationItem {
  invoice_number: string;
  status: "MATCHED" | "DISCREPANCY" | "SINGLE_SOURCE";
  pdf_documents: Record<string, unknown>[];
  spreadsheet_records: Record<string, unknown>[];
  discrepancies: string[];
}

export interface CrossVerificationResponse {
  total_unique_invoices: number;
  matched_count: number;
  discrepancy_count: number;
  single_source_count: number;
  items: CrossVerificationItem[];
}

export interface FieldComparisonRow {
  field: string;
  source_value: unknown;
  target_value: unknown;
  matched: boolean;
  note: string | null;
}

export interface PairwiseCompareResponse {
  comparison_type: string;
  overall_status: "MATCHED" | "DISCREPANCY" | "NO_MATCHING_RECORD";
  source_filename: string;
  target_filename: string;
  matched_target_sheet: string | null;
  match_score_pct: number;
  field_comparisons: FieldComparisonRow[];
  summary: string;
}

export interface ExecutiveAnalytics {
  total_documents: number;
  completed_documents: number;
  straight_through_processing_pct: number;
  average_confidence_pct: number;
  spend_by_currency: Record<
    string,
    { total_spend: number; total_tax: number; invoice_count: number }
  >;
  top_suppliers: {
    supplier_name: string;
    invoice_count: number;
    total_spend: number;
    currency: string;
  }[];
  validation_rule_breakdown: {
    rule_code: string;
    severity: string;
    count: number;
  }[];
  stage_latency_ms: Record<string, number>;
  extraction_mode_breakdown: Record<string, number>;
}

export interface BenchmarkMetrics {
  available?: boolean;
  total_dataset_files?: number;
  valid_documents_count?: number;
  corrupted_documents_count?: number;
  valid_document_success_rate_pct?: number;
  corrupted_file_graceful_detection_rate_pct?: number;
  macro_field_extraction_accuracy_pct?: number;
  zero_hallucination_specificity_pct?: number;
  field_level_accuracy_pct?: Record<string, number>;
  median_processing_time_ms?: number;
  p95_processing_time_ms?: number;
  enterprise_1000_page_pdf_time_ms?: number;
}

export interface RagCitation {
  document_id: string;
  filename: string;
  invoice_number: string | null;
  supplier_name: string | null;
  total: number | null;
  currency: string | null;
  relevance_pct: number;
  snippet: string | null;
}

export interface RagCopilotResponse {
  question: string;
  answer: string;
  engine: string;
  citations: RagCitation[];
}

export interface SystemPolicy {
  gemini_model: string;
  enable_multimodal_vision: boolean;
  min_confidence_threshold: number;
  math_tolerance: number;
  max_upload_size_mb: number;
  require_customer_name: boolean;
}

export interface AdminConfigResponse {
  policy: SystemPolicy;
  gemini_configured: boolean;
  gemini_key_masked: string | null;
  groq_configured: boolean;
  groq_key_masked: string | null;
  worker_concurrency: number;
  database_backend: string;
}

export interface DeveloperKey {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string;
  is_active: boolean;
  usage_count: number;
  last_used_at: string | null;
  created_at: string;
  raw_secret?: string | null;
}

export interface GlobalAuditLog {
  id: string;
  document_id: string;
  filename: string;
  stage: string;
  status: string;
  message: string;
  duration_ms: number | null;
  created_at: string;
}

export interface BoundingBoxRegion {
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
  text: string;
  confidence: number;
  tag: "INVOICE_ID" | "DATE" | "TOTAL_MONEY" | "TEXT" | string;
}

export interface DocumentRegionsResponse {
  document_id: string;
  page: number;
  total_pages: number;
  image_url: string;
  regions: BoundingBoxRegion[];
}

export interface WebhookEndpoint {
  id: string;
  name: string;
  target_url: string;
  secret_token: string;
  events: string;
  is_active: boolean;
  delivery_count: number;
  last_status_code: number | null;
  last_triggered_at: string | null;
  created_at: string;
}

export async function fetchStats(): Promise<DashboardStats> {
  const res = await fetch(`${API_BASE}/api/stats`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch stats");
  return res.json();
}

export async function fetchDocuments(params?: {
  status?: string;
  needs_manual_review?: boolean;
  file_type?: string;
}): Promise<DocumentSummary[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.needs_manual_review !== undefined)
    qs.set("needs_manual_review", String(params.needs_manual_review));
  if (params?.file_type) qs.set("file_type", params.file_type);
  const res = await fetch(`${API_BASE}/api/documents?${qs.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed to load documents");
  return res.json();
}

export async function uploadDocuments(files: File[]): Promise<DocumentSummary[]> {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  const res = await fetch(`${API_BASE}/api/documents/upload`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Upload failed");
  }
  return res.json();
}

export async function loadDemoPack(): Promise<DocumentSummary[]> {
  const res = await fetch(`${API_BASE}/api/documents/demo-pack`, {
    method: "POST",
  });
  if (!res.ok) throw new Error("Failed to load demo pack");
  return res.json();
}

export async function fetchDocumentDetail(id: string): Promise<DocumentDetail> {
  const res = await fetch(`${API_BASE}/api/documents/${id}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed to fetch document details");
  return res.json();
}

export async function submitManualCorrections(
  id: string,
  payload: {
    invoice_number: string | null;
    invoice_date: string | null;
    supplier_name: string | null;
    customer_name: string | null;
    subtotal: number | null;
    tax: number | null;
    total: number | null;
    currency: string | null;
    line_items: LineItem[];
    mark_reviewed: boolean;
    reviewer_name: string;
    notes?: string | null;
  }
): Promise<DocumentDetail> {
  const res = await fetch(`${API_BASE}/api/documents/${id}/corrections`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed to save manual corrections");
  return res.json();
}

export async function reprocessDocument(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/documents/${id}/reprocess`, {
    method: "POST",
  });
  if (!res.ok) throw new Error("Failed to reprocess document");
}

export async function deleteDocument(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/documents/${id}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error("Failed to delete document");
}

export async function searchDocumentsApi(params: {
  q: string;
  mode: "hybrid" | "semantic" | "keyword";
  file_type?: string;
  needs_manual_review?: string;
  currency?: string;
  supplier?: string;
  date_from?: string;
  date_to?: string;
  min_total?: string;
  max_total?: string;
}): Promise<SearchResponse> {
  const qs = new URLSearchParams();
  qs.set("q", params.q);
  qs.set("mode", params.mode);
  if (params.file_type) qs.set("file_type", params.file_type);
  if (params.needs_manual_review === "true" || params.needs_manual_review === "false") {
    qs.set("needs_manual_review", params.needs_manual_review);
  }
  if (params.currency) qs.set("currency", params.currency);
  if (params.supplier) qs.set("supplier", params.supplier);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.min_total) qs.set("min_total", params.min_total);
  if (params.max_total) qs.set("max_total", params.max_total);

  const res = await fetch(`${API_BASE}/api/documents/search?${qs.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Search request failed");
  return res.json();
}

export async function fetchCrossVerification(): Promise<CrossVerificationResponse> {
  const res = await fetch(`${API_BASE}/api/documents/cross-verification`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed to load cross-verification report");
  return res.json();
}

export async function configureApiKeys(payload: {
  gemini_api_key?: string;
  groq_api_key?: string;
}): Promise<{ updated: boolean; gemini_configured: boolean; groq_configured: boolean }> {
  const res = await fetch(`${API_BASE}/api/settings/api-keys`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed to update API keys");
  return res.json();
}

export function getDocumentFileUrl(id: string): string {
  return `${API_BASE}/api/documents/${id}/file`;
}

export function getExportUrl(format: "csv" | "json"): string {
  return `${API_BASE}/api/documents/export?format=${format}`;
}

export async function compareTwoDocumentsApi(
  sourceId: string,
  targetId: string
): Promise<PairwiseCompareResponse> {
  const res = await fetch(`${API_BASE}/api/documents/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source_document_id: sourceId,
      target_document_id: targetId,
    }),
  });
  if (!res.ok) throw new Error("Failed to compare documents");
  return res.json();
}

export async function fetchAnalytics(): Promise<ExecutiveAnalytics> {
  const res = await fetch(`${API_BASE}/api/analytics`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch analytics");
  return res.json();
}

export async function fetchBenchmark(): Promise<BenchmarkMetrics> {
  const res = await fetch(`${API_BASE}/api/benchmark`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch benchmark metrics");
  return res.json();
}

export async function askRagCopilotApi(
  question: string
): Promise<RagCopilotResponse> {
  const res = await fetch(`${API_BASE}/api/documents/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!res.ok) throw new Error("RAG Copilot query failed");
  return res.json();
}

export async function runBulkActionApi(
  documentIds: string[],
  action: "reprocess" | "delete" | "approve_clean"
): Promise<{ action: string; affected_count: number }> {
  const res = await fetch(`${API_BASE}/api/documents/bulk-action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ document_ids: documentIds, action }),
  });
  if (!res.ok) throw new Error("Bulk action failed");
  return res.json();
}

// ==================== ADMIN DASHBOARD & DEVELOPER API MANAGEMENT ====================

export async function adminLoginApi(
  email: string,
  password: string
): Promise<{ token: string; admin_email: string; expires_in_hours: number }> {
  const res = await fetch(`${API_BASE}/api/admin/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Admin login failed");
  }
  return res.json();
}

export async function fetchAdminConfig(
  token: string
): Promise<AdminConfigResponse> {
  const res = await fetch(`${API_BASE}/api/admin/config`, {
    headers: { "X-Admin-Token": token },
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Unauthorized or failed loading admin config");
  return res.json();
}

export async function updateAdminPolicyApi(
  token: string,
  policy: SystemPolicy
): Promise<AdminConfigResponse> {
  const res = await fetch(`${API_BASE}/api/admin/config`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      "X-Admin-Token": token,
    },
    body: JSON.stringify(policy),
  });
  if (!res.ok) throw new Error("Failed saving system policy");
  return res.json();
}

export async function adminSaveLlmKeysApi(
  token: string,
  payload: { gemini_api_key?: string; groq_api_key?: string }
): Promise<{
  updated: boolean;
  gemini_configured: boolean;
  gemini_key_masked: string | null;
  groq_configured: boolean;
  groq_key_masked: string | null;
}> {
  const res = await fetch(`${API_BASE}/api/admin/llm-keys`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Admin-Token": token,
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed updating LLM credentials");
  return res.json();
}

export async function fetchDeveloperKeys(
  token: string
): Promise<DeveloperKey[]> {
  const res = await fetch(`${API_BASE}/api/admin/api-keys`, {
    headers: { "X-Admin-Token": token },
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed loading developer API keys");
  return res.json();
}

export async function createDeveloperKeyApi(
  token: string,
  name: string,
  scopes: string
): Promise<DeveloperKey> {
  const res = await fetch(`${API_BASE}/api/admin/api-keys`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Admin-Token": token,
    },
    body: JSON.stringify({ name, scopes }),
  });
  if (!res.ok) throw new Error("Failed generating API key");
  return res.json();
}

export async function revokeDeveloperKeyApi(
  token: string,
  keyId: string
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/admin/api-keys/${keyId}/revoke`, {
    method: "POST",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed revoking API key");
}

export async function deleteDeveloperKeyApi(
  token: string,
  keyId: string
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/admin/api-keys/${keyId}`, {
    method: "DELETE",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed deleting API key");
}

export async function testDeveloperApiKeyLive(
  rawApiKey: string
): Promise<Record<string, unknown>> {
  const res = await fetch(`${API_BASE}/api/integration/invoices?limit=5`, {
    headers: { "X-API-Key": rawApiKey },
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(String(data.detail || `HTTP ${res.status}`));
  }
  return data;
}

export async function fetchGlobalAuditLogs(
  token: string
): Promise<GlobalAuditLog[]> {
  const res = await fetch(`${API_BASE}/api/admin/audit-logs?limit=80`, {
    headers: { "X-Admin-Token": token },
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed loading audit logs");
  return res.json();
}

export async function adminRetryFailedApi(
  token: string
): Promise<{ requeued_count: number }> {
  const res = await fetch(`${API_BASE}/api/admin/maintenance/retry-failed`, {
    method: "POST",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed requeuing jobs");
  return res.json();
}

export async function adminPurgeAllApi(
  token: string
): Promise<{ purged_documents: number }> {
  const res = await fetch(`${API_BASE}/api/admin/maintenance/purge-all`, {
    method: "POST",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed purging workspace");
  return res.json();
}

export async function fetchDocumentRegions(
  documentId: string,
  page = 1
): Promise<DocumentRegionsResponse> {
  const res = await fetch(
    `${API_BASE}/api/documents/${documentId}/regions?page=${page}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error("Failed loading visual X-Ray regions");
  return res.json();
}

export async function fetchWebhooksApi(
  token: string
): Promise<WebhookEndpoint[]> {
  const res = await fetch(`${API_BASE}/api/admin/webhooks`, {
    headers: { "X-Admin-Token": token },
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed loading webhooks");
  return res.json();
}

export async function createWebhookApi(
  token: string,
  payload: { name: string; target_url: string; events: string }
): Promise<WebhookEndpoint> {
  const res = await fetch(`${API_BASE}/api/admin/webhooks`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Admin-Token": token,
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed creating webhook");
  return res.json();
}

export async function deleteWebhookApi(
  token: string,
  id: string
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/admin/webhooks/${id}`, {
    method: "DELETE",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed deleting webhook");
}

export async function triggerTestWebhookApi(
  token: string,
  id: string
): Promise<{
  delivered: boolean;
  status_code: number;
  signature: string;
  delivery_count: number;
}> {
  const res = await fetch(`${API_BASE}/api/admin/webhooks/${id}/test`, {
    method: "POST",
    headers: { "X-Admin-Token": token },
  });
  if (!res.ok) throw new Error("Failed sending test webhook");
  return res.json();
}

export async function fetchLoopbackWebhookEvents(
  token: string
): Promise<Record<string, unknown>[]> {
  const res = await fetch(`${API_BASE}/api/admin/webhooks/loopback-events`, {
    headers: { "X-Admin-Token": token },
    cache: "no-store",
  });
  if (!res.ok) return [];
  return res.json();
}
