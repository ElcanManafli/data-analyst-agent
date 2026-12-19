export type ColumnProfile = {
  name: string;
  dtype: string;
  kind: string;
  missing: number;
  unique?: number;
  sample: string | null;
};

export type DatasetRowsResponse = { rows: Record<string, unknown>[]; indices: number[]; total: number };

export type DatasetMeta = {
  dataset_id?: string;
  file_name: string;
  file_path: string;
  rows: number;
  columns: number;
  column_names?: string[];
  size_bytes: number;
  updated_at: string;
  column_profiles?: ColumnProfile[];
  preview_rows?: Record<string, unknown>[];
};

export type AuditEntry = {
  row_number?: number;
  column?: string;
  action?: string;
  original_value?: unknown;
  new_value?: unknown;
  issue_flag?: string;
  source_row_sha256?: string;
  issue?: string;
  rows_affected?: number;
  before?: string;
  after?: string;
  source?: string;
};

export type SampleDataset = {
  id: string;
  name: string;
  description: string;
  path: string;
  format: string;
  domain: string;
  file_path: string;
  rows: number;
  columns: number;
  size_bytes: number;
  issues?: string[];
};

export type KPI = {
  label: string;
  value: number;
  display: string;
  delta: string;
  tone: "positive" | "negative" | "neutral" | "warning";
};

export type ChartPoint = { label: string; value: number };
export type ChartDef = { title: string; points: ChartPoint[]; kind: string };
export type NumericMetric = {
  count: number;
  sum: number;
  mean: number | null;
  average: number | null;
  min: number | null;
  max: number | null;
  median?: number | null;
  missing_or_unparseable?: number;
};

export type AnalyzeResponse = {
  run?: string;
  status: string;
  source: { file_name: string; file_path: string };
  dataset: DatasetMeta;
  cleaned?: { file_path: string; rows: number; columns: number; column_names: string[]; preview_rows: Record<string, unknown>[] };
  kpis: KPI[];
  summary: {
    numeric_metrics: Record<string, NumericMetric>;
    group_breakdowns: Record<string, { name: string; revenue: number; metric: number }[]>;
    top_n: Record<string, { name: string; revenue: number; metric: number }[]>;
  };
  cleaning?: {
    rows_before: number;
    rows_after: number;
    rows_preserved_pct: number;
    completeness_before_pct: number;
    completeness_after_pct: number;
    flag_counts: Record<string, number>;
    top_changed_columns: { column: string; changes: number }[];
    audit_entry_count: number;
    audit_preview?: Record<string, unknown>[];
    audit_entries?: AuditEntry[];
    summary?: string[];
  };
  anomalies?: Record<string, unknown>[] | { flagged_rows?: Record<string, unknown>[] };
  anomaly_count?: number;
  charts: Record<string, ChartDef>;
  report: { markdown: string | null; report_path: string | null; excel_path: string | null };
  artifacts: Record<string, string>;
  trace: { step: number; label: string; status: string; detail?: string }[];
  executed_script?: string | null;
  script_language?: string;
  selected_issue_ids?: string[];
  skipped_cleaning?: boolean;
};

export type ChatMessage = { id: string; role: "user" | "assistant"; content: string; meta?: string };


export type InspectIssue = { id: string; title: string; description: string; affected_rows: number; recommended_action: string; default_enabled: boolean };
export type InspectResponse = { status: string; source: { file_name: string; file_path: string }; dataset: DatasetMeta; issues: InspectIssue[]; proposed_script: string };
export type PrivacyAudit = {
  request_id: string;
  timestamp: string;
  provider_used: 'gemini' | 'ollama' | 'none_local_only' | string;
  model_used?: string | null;
  context_mode: 'headers_only' | 'approved_summary' | 'local_ollama' | string;
  consent_given: boolean;
  preview_id?: string | null;
  privacy_guard_passed: boolean;
  raw_rows_sent: number;
  sent_fields: string[];
  column_names_sent: string[];
  approved_summary_sent?: Array<Record<string, unknown>> | null;
  filtered_out_items?: Array<Record<string, unknown>>;
  kept_local_items?: string[];
  payload_bytes?: number;
  exact_outbound_payload?: unknown;
};

export type ChatApiResponse = {
  status: string;
  answer: string;
  payload: unknown;
  trace: unknown[];
  executed_script?: string | null;
  chart?: ChartDef | null;
  provider_used?: string | null;
  model_used?: string | null;
  context_mode?: string | null;
  sent_fields?: string[];
  column_names_sent?: string[];
  privacy?: Record<string, unknown> | null;
  privacy_audit?: PrivacyAudit | null;
};

export type SummaryPreviewItem = {
  id: string;
  label: string;
  value: unknown;
  unit_or_type: string;
  source?: string;
  included_by_default?: boolean;
  warning?: string;
};

export type SummaryPreviewResponse = {
  status: string;
  preview_id: string;
  preview_hash: string;
  candidate_items: SummaryPreviewItem[];
  filtered_out_items: Array<{ item: string; reason: string }>;
  estimated_bytes: number;
  exact_messages_preview: unknown;
  created_at: string;
  privacy_audit?: PrivacyAudit | null;
};

export type ExplainApprovedResponse = {
  status: string;
  answer: string;
  provider_used?: string | null;
  model_used?: string | null;
  context_mode?: string | null;
  sent_fields?: string[];
  column_names_sent?: string[];
  approved_item_count?: number;
  privacy_audit?: PrivacyAudit | null;
};
