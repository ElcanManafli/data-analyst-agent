import type { AnalyzeResponse, DatasetMeta, InspectResponse, SampleDataset } from "./types";

export type DemoDataset = SampleDataset & {
  file_name: string;
  demo_rows: Record<string, unknown>[];
};

export const DEMO_ROWS: Record<string, unknown>[] = [
  { order_id: "RV-1041", ordered_at: "2025-04-03", region: "North", revenue: 248, units: 4, status: "shipped" },
  { order_id: "RV-1042", ordered_at: "2025-04-03", region: "West", revenue: 512, units: 8, status: "shipped" },
  { order_id: "RV-1043", ordered_at: "2025-04-04", region: "Central", revenue: null, units: 3, status: "processing" },
  { order_id: "RV-1044", ordered_at: "2025-04-05", region: "North", revenue: 1_840, units: 16, status: "shipped" },
  { order_id: "RV-1045", ordered_at: "2025-04-05", region: "South", revenue: 379, units: 5, status: " pending " },
  { order_id: "RV-1046", ordered_at: "2025-04-06", region: "West", revenue: 624, units: 9, status: "shipped" },
  { order_id: "RV-1047", ordered_at: "2025-04-07", region: "Central", revenue: 291, units: 4, status: "processing" },
  { order_id: "RV-1048", ordered_at: "2025-04-08", region: "North", revenue: null, units: 2, status: "pending" },
  { order_id: "RV-1049", ordered_at: "2025-04-08", region: "South", revenue: 458, units: 6, status: "shipped" },
  { order_id: "RV-1050", ordered_at: "2025-04-09", region: "West", revenue: 731, units: 11, status: "shipped" },
  { order_id: "RV-1051", ordered_at: "2025-04-10", region: "Central", revenue: 344, units: 5, status: "processing" },
  { order_id: "RV-1051", ordered_at: "2025-04-10", region: "Central", revenue: 344, units: 5, status: "processing" },
];

export const DEMO_DATASET: DemoDataset = {
  id: "rowvault-demo-orders",
  name: "Synthetic retail orders",
  description: "A clearly labeled, synthetic CSV for exploring RowVault without connecting the Python API.",
  path: "demo://synthetic-retail-orders.csv",
  file_path: "demo://synthetic-retail-orders.csv",
  file_name: "synthetic-retail-orders.csv",
  format: "csv",
  domain: "demo",
  rows: DEMO_ROWS.length,
  columns: Object.keys(DEMO_ROWS[0]).length,
  size_bytes: new TextEncoder().encode(JSON.stringify(DEMO_ROWS)).length,
  demo_rows: DEMO_ROWS,
};

export const DEMO_SCRIPT = `import pandas as pd\n\ndf = pd.read_csv("synthetic-retail-orders.csv")\n\n# Remove repeated order records\ndf = df.drop_duplicates(subset=["order_id"], keep="first")\n\n# Fill missing revenue with the observed median\ndf["revenue"] = pd.to_numeric(df["revenue"], errors="coerce")\ndf["revenue"] = df["revenue"].fillna(df["revenue"].median())\n\n# Normalize status labels\ndf["status"] = df["status"].str.strip().str.lower()\n`;

const datasetMeta = (dataset: DemoDataset, rows = dataset.demo_rows): DatasetMeta => ({
  file_name: dataset.file_name,
  file_path: dataset.file_path,
  rows: rows.length,
  columns: Object.keys(rows[0] || {}).length,
  size_bytes: dataset.size_bytes,
  updated_at: new Date().toISOString(),
  preview_rows: rows,
  column_profiles: Object.keys(rows[0] || {}).map((name) => {
    const values = rows.map((row) => row[name]);
    const present = values.filter((value) => value !== null && value !== undefined && value !== "");
    const numeric = present.length > 0 && present.every((value) => typeof value === "number");
    const date = name.endsWith("_at") || name.endsWith("_date");
    return {
      name,
      dtype: numeric ? "float64" : date ? "datetime64[ns]" : "object",
      kind: numeric ? "float" : date ? "datetime" : "str",
      missing: values.length - present.length,
      sample: present.length ? String(present[0]) : null,
    };
  }),
});

export function buildDemoInspect(dataset: DemoDataset): InspectResponse {
  const data = datasetMeta(dataset);
  return {
    status: "ready",
    source: { file_name: dataset.file_name, file_path: dataset.file_path },
    dataset: data,
    issues: [
      { id: "missing_revenue", title: "Missing revenue values", description: "Two rows have no revenue value. The demo plan fills them with the observed median.", affected_rows: 2, recommended_action: "Fill missing values with the column median", default_enabled: true },
      { id: "duplicate_orders", title: "Repeated order record", description: "One order ID appears twice with identical values.", affected_rows: 1, recommended_action: "Keep the first row for each order ID", default_enabled: true },
      { id: "normalize_status", title: "Inconsistent status labels", description: "One status contains surrounding whitespace.", affected_rows: 1, recommended_action: "Trim whitespace and normalize case", default_enabled: true },
    ],
    proposed_script: DEMO_SCRIPT,
  };
}

export function buildDemoAnalysis(dataset: DemoDataset, selectedIssueIds: string[]): AnalyzeResponse {
  const chosen = new Set(selectedIssueIds);
  let rows = dataset.demo_rows.map((row) => ({ ...row }));
  const auditEntries: NonNullable<AnalyzeResponse["cleaning"]["audit_entries"]> = [];

  if (chosen.has("duplicate_orders")) {
    const seen = new Set<string>();
    const before = rows.length;
    rows = rows.filter((row) => {
      const key = String(row.order_id);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    if (rows.length !== before) auditEntries.push({ column: "order_id", issue: "duplicate", action: "Kept first occurrence", rows_affected: before - rows.length, source: "demo rule" });
  }

  if (chosen.has("missing_revenue")) {
    const known = rows.map((row) => row.revenue).filter((value): value is number => typeof value === "number").sort((a, b) => a - b);
    const middle = Math.floor(known.length / 2);
    const median = known.length ? (known.length % 2 ? known[middle] : (known[middle - 1] + known[middle]) / 2) : 0;
    let filled = 0;
    rows = rows.map((row) => {
      if (row.revenue !== null && row.revenue !== undefined && row.revenue !== "") return row;
      filled++;
      return { ...row, revenue: median };
    });
    if (filled) auditEntries.push({ column: "revenue", issue: "missing", action: `Filled with observed median (${median})`, rows_affected: filled, source: "demo rule" });
  }

  if (chosen.has("normalize_status")) {
    let normalized = 0;
    rows = rows.map((row) => {
      const status = String(row.status ?? "");
      const clean = status.trim().toLowerCase();
      if (status !== clean) normalized++;
      return { ...row, status: clean };
    });
    if (normalized) auditEntries.push({ column: "status", issue: "format", action: "Trimmed whitespace and normalized case", rows_affected: normalized, source: "demo rule" });
  }

  const columns = Object.keys(dataset.demo_rows[0] || {});
  const countCells = (source: Record<string, unknown>[]) => source.reduce((count, row) => count + columns.filter((column) => row[column] !== null && row[column] !== undefined && row[column] !== "").length, 0);
  const beforeCells = Math.max(1, dataset.demo_rows.length * columns.length);
  const afterCells = Math.max(1, rows.length * columns.length);
  const completenessBefore = countCells(dataset.demo_rows) / beforeCells * 100;
  const completenessAfter = countCells(rows) / afterCells * 100;
  const totalRevenue = rows.reduce((total, row) => total + (typeof row.revenue === "number" ? row.revenue : 0), 0);
  const highOrders = rows.filter((row) => typeof row.revenue === "number" && row.revenue > 1500).map((row) => ({ order_id: row.order_id, column: "revenue", value: row.revenue, reason: "Above the demo review threshold of 1,500" }));
  const trend = rows.map((row) => ({ label: String(row.ordered_at).slice(5), value: Number(row.revenue) || 0 }));
  const summary = [
    chosen.has("duplicate_orders") ? "Repeated order IDs were removed from this synthetic sample." : "Repeated order IDs were left unchanged.",
    chosen.has("missing_revenue") ? "Missing revenue values were filled with the sample median." : "Missing revenue values were left unchanged.",
    chosen.has("normalize_status") ? "Status labels were trimmed and normalized." : "Status labels were left unchanged.",
  ];
  const reportMarkdown = `# RowVault demo report\n\n> Synthetic retail-order values for product preview only. No live business data or Python runtime is used in Demo Mode.\n\n- Source rows: ${dataset.demo_rows.length}\n- Preview rows: ${rows.length}\n- Revenue total in preview: ${totalRevenue.toLocaleString()}\n- Completeness: ${completenessBefore.toFixed(1)}% → ${completenessAfter.toFixed(1)}%\n\n## Review notes\n\n${summary.map((line) => `- ${line}`).join("\n")}\n`;

  return {
    status: "complete",
    source: { file_name: dataset.file_name, file_path: dataset.file_path },
    dataset: datasetMeta(dataset),
    cleaned: { file_path: dataset.file_path, rows: rows.length, columns: columns.length, preview_rows: rows },
    kpis: [],
    cleaning: {
      rows_before: dataset.demo_rows.length,
      rows_after: rows.length,
      rows_preserved_pct: rows.length / dataset.demo_rows.length * 100,
      completeness_before_pct: completenessBefore,
      completeness_after_pct: completenessAfter,
      flag_counts: { duplicate: chosen.has("duplicate_orders") ? 1 : 0, missing: chosen.has("missing_revenue") ? 2 : 0 },
      top_changed_columns: auditEntries.map((entry) => ({ column: entry.column || "", changes: entry.rows_affected || 0 })),
      audit_entry_count: auditEntries.length,
      audit_entries: auditEntries,
      summary,
    },
    anomalies: highOrders,
    charts: { revenue: { title: "Revenue by order date", kind: "area", points: trend } },
    report: { markdown: reportMarkdown, report_path: null, excel_path: null },
    artifacts: {},
    trace: [
      { step: 1, label: "Schema scan", status: "complete", detail: `${columns.length} fields inspected` },
      { step: 2, label: "Script synthesis", status: "complete", detail: "Reviewable Python preview prepared" },
      { step: 3, label: "Awaiting approval", status: "complete", detail: "Selected demo rules confirmed" },
      { step: 4, label: "Demo transform", status: "complete", detail: "Synthetic rows transformed in the browser; Python was not executed" },
    ],
    executed_script: null,
    script_language: "python",
    selected_issue_ids: selectedIssueIds,
    skipped_cleaning: false,
  };
}
