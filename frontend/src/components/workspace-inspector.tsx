"use client";

import {
  ArrowUpRight,
  BarChart3,
  Check,
  Database,
  Download,
  FileText,
  ImageIcon,
  Table2,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AnalyzeResponse, SampleDataset } from "@/lib/types";
import { cn } from "@/lib/utils";

type DataRow = Record<string, unknown>;
type Tab = "schema" | "insights" | "export";
type Kpi = { label: string; value: string | number; display: string; note: string; tone: string };
type Point = { label: string; value: number };

export function WorkspaceInspector({
  tab,
  onTabChange,
  dataset,
  rows,
  columns,
  analysis,
  kpis,
  chartPoints,
  isDemoMode,
  backendOk,
  reportMarkdown,
  onLoadDemo,
  onStartAnalysis,
  onPreviewReport,
  onExportReport,
  onDownloadCsv,
  onDownloadPng,
}: {
  tab: Tab;
  onTabChange: (tab: Tab) => void;
  dataset: (SampleDataset & { file_name: string }) | null;
  rows: DataRow[];
  columns: string[];
  analysis: AnalyzeResponse | null;
  kpis: Kpi[];
  chartPoints: Point[];
  isDemoMode: boolean;
  backendOk: boolean | null;
  reportMarkdown: string;
  onLoadDemo: () => void;
  onStartAnalysis: () => void;
  onPreviewReport: () => void;
  onExportReport: () => void;
  onDownloadCsv: () => void;
  onDownloadPng: () => void;
}) {
  const tabs: { id: Tab; label: string; icon: typeof Table2 }[] = [
    { id: "schema", label: "Schema", icon: Table2 },
    { id: "insights", label: "Insights", icon: BarChart3 },
    { id: "export", label: "Export", icon: FileText },
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div role="tablist" aria-label="Inspector sections" className="grid grid-cols-3 gap-1 border-b border-[var(--border)] px-3 py-2">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button key={id} role="tab" aria-selected={tab === id} aria-controls={`inspector-panel-${id}`} onClick={() => onTabChange(id)} className={cn("inline-flex h-9 items-center justify-center gap-1.5 rounded-md text-[11px] transition-colors", tab === id ? "bg-[var(--surface-2)] text-[var(--text)]" : "text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--text)]")}>
            <Icon size={13} />{label}
          </button>
        ))}
      </div>

      <section id={`inspector-panel-${tab}`} role="tabpanel" className="min-h-0 flex-1 overflow-y-auto scroll-thin p-4">
        {tab === "schema" && (
          <div className="flex flex-col gap-4">
            <header className="flex items-start justify-between gap-3">
              <div><p className="label-xs">Data inspector</p><h2 className="mt-1 text-[15px] font-semibold">{dataset?.file_name || "No dataset open"}</h2><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">{dataset ? "Schema and value checks are calculated from the rows currently loaded." : "Open a file or load the synthetic demo to inspect columns, types, and missing values."}</p></div>
              {dataset && isDemoMode && <span className="shrink-0 rounded border border-[var(--accent-soft)] bg-[var(--accent-soft)] px-2 py-1 text-[9px] font-medium uppercase tracking-wide text-[var(--accent)]">Demo</span>}
            </header>

            {!dataset ? (
              <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--surface)] p-5 text-center">
                <Database size={19} className="mx-auto text-[var(--accent)]" /><p className="mt-3 text-[13px] font-medium">Start with a private sample</p><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">Synthetic values stay in this browser and need no API connection.</p><button onClick={onLoadDemo} className="mt-4 h-8 rounded-md bg-[var(--accent)] px-3 text-[11px] font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)]">Load demo dataset</button>
              </div>
            ) : rows.length === 0 ? (
              <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4"><p className="text-[12px] font-medium">Preview rows unavailable</p><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">The local API has not returned a row preview yet. Retry the connection or use the browser-only demo.</p><button onClick={onLoadDemo} className="mt-3 text-[11px] font-medium text-[var(--accent)] hover:underline">Load synthetic demo</button></div>
            ) : (
              <>
                <div className="grid grid-cols-3 gap-2">
                  {[{ label: "Loaded rows", value: rows.length }, { label: "Columns", value: columns.length }, { label: "Missing cells", value: columns.reduce((sum, column) => sum + rows.filter((row) => isMissing(row[column])).length, 0) }].map((item) => <div key={item.label} className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-2.5"><p className="label-xs">{item.label}</p><p className="mt-2 font-mono text-[16px] font-semibold">{item.value.toLocaleString()}</p></div>)}
                </div>
                <div className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
                  <div className="border-b border-[var(--border)] px-3 py-2.5"><p className="text-[12px] font-medium">Column profile</p><p className="mt-0.5 text-[10px] text-[var(--muted)]">Types inferred from the loaded preview</p></div>
                  <div className="max-h-[min(48vh,440px)] overflow-auto">
                    <table className="w-full border-collapse text-left text-[11px]"><thead className="sticky top-0 bg-[var(--surface-2)]"><tr><th scope="col" className="px-3 py-2 font-medium text-[var(--muted)]">Column</th><th scope="col" className="px-2 py-2 font-medium text-[var(--muted)]">Type</th><th scope="col" className="px-2 py-2 text-right font-medium text-[var(--muted)]">Null</th></tr></thead><tbody>
                      {columns.map((column) => {
                        const values = rows.map((row) => row[column]).filter((value) => !isMissing(value));
                        const missing = rows.length - values.length;
                        const numeric = values.length > 0 && values.every((value) => typeof value === "number" || (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))));
                        const type = /date|time/i.test(column) ? "date" : numeric ? "number" : "text";
                        return <tr key={column} className="border-t border-[var(--border)]"><th scope="row" className="max-w-[140px] truncate px-3 py-2.5 font-medium text-[var(--text)]">{column}</th><td className="px-2 py-2.5 font-mono text-[10px] text-[var(--muted)]">{type}</td><td className={cn("px-3 py-2.5 text-right font-mono", missing ? "text-[var(--warning)]" : "text-[var(--muted-2)]")}>{missing}</td></tr>;
                      })}
                    </tbody></table>
                  </div>
                </div>
                <p className="text-[10px] leading-4 text-[var(--muted-2)]">{isDemoMode ? "Synthetic sample · no customer data · no Python execution in demo mode." : "Only the loaded preview is summarized here. Review the proposed Python/Pandas plan before approving transformations."}</p>
              </>
            )}
          </div>
        )}

        {tab === "insights" && (
          <div className="flex flex-col gap-4">
            <header><p className="label-xs">Analysis signals</p><h2 className="mt-1 text-[15px] font-semibold">{analysis ? "Approved output" : "Dataset preview"}</h2><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">{analysis ? "Metrics below reflect the current analysis result." : "Charts use the loaded sample rows. Run an approved analysis to generate audited results."}</p></header>
            {kpis.length > 0 && <div className="grid grid-cols-2 gap-2">{kpis.slice(0, 4).map((kpi) => <div key={kpi.label} className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-3"><p className="label-xs">{kpi.label}</p><p className="mt-2 truncate font-mono text-[16px] font-semibold" title={kpi.display}>{kpi.display}</p><p className="mt-1 line-clamp-2 text-[10px] leading-4 text-[var(--muted)]">{kpi.note}</p></div>)}</div>}
            {chartPoints.length > 1 ? <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3"><div className="mb-2 flex items-center justify-between"><p className="text-[12px] font-medium">{analysis ? "Trend after review" : "Preview trend"}</p><BarChart3 size={14} className="text-[var(--accent)]" /></div><div className="h-40" aria-label="Revenue trend from loaded rows"><ResponsiveContainer width="100%" height="100%"><AreaChart data={chartPoints} margin={{ top: 6, right: 4, left: -18, bottom: 0 }}><defs><linearGradient id="inspectorArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--accent)" stopOpacity={0.22} /><stop offset="100%" stopColor="var(--accent)" stopOpacity={0} /></linearGradient></defs><CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} /><XAxis dataKey="label" tick={{ fill: "var(--muted-2)", fontSize: 9 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted-2)", fontSize: 9 }} axisLine={false} tickLine={false} width={38} /><Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border-strong)", borderRadius: 8, color: "var(--text)", fontSize: 11 }} /><Area type="monotone" dataKey="value" stroke="var(--accent)" strokeWidth={1.5} fill="url(#inspectorArea)" /></AreaChart></ResponsiveContainer></div></div> : <div className="rounded-md border border-dashed border-[var(--border)] p-4 text-[11px] leading-5 text-[var(--muted)]">A trend chart appears when the loaded rows contain a date and numeric measure.</div>}
            {analysis && <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-3"><p className="text-[12px] font-medium">Review notes</p><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">{analysis.cleaning.audit_entry_count.toLocaleString()} audit actions · {Array.isArray(analysis.anomalies) ? analysis.anomalies.length : 0} flagged anomalies · {analysis.cleaning.completeness_after_pct.toFixed(1)}% completeness.</p></div>}
            {!dataset && <button onClick={onLoadDemo} className="h-9 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[11px] font-medium hover:border-[var(--accent)]">Load synthetic demo</button>}
            {dataset && !analysis && (isDemoMode || backendOk === true) && <button onClick={onStartAnalysis} className="inline-flex h-9 items-center justify-center gap-2 rounded-md bg-[var(--accent)] text-[11px] font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)]">Inspect schema &amp; prepare script</button>}
          </div>
        )}

        {tab === "export" && (
          <div className="flex flex-col gap-4">
            <header><p className="label-xs">Structured handoff</p><h2 className="mt-1 text-[15px] font-semibold">Export report</h2><p className="mt-1 text-[11px] leading-5 text-[var(--muted)]">Review the Markdown, then save the report to Obsidian or download the synthetic demo.</p></header>
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3">
              <div className="flex items-center justify-between gap-2"><p className="text-[12px] font-medium">Markdown brief</p><button onClick={onPreviewReport} disabled={!analysis} className="text-[11px] font-medium text-[var(--accent)] hover:underline disabled:text-[var(--muted-2)]">Preview</button></div>
              <pre className="mt-3 max-h-44 overflow-hidden whitespace-pre-wrap rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-3 font-mono text-[10px] leading-5 text-[var(--muted)]">{analysis ? reportMarkdown.split("\n").slice(0, 8).join("\n") : "Approve an analysis to create a structured report with findings, audit notes, and next steps."}</pre>
              <button onClick={onExportReport} disabled={!analysis} className="mt-3 flex h-9 w-full items-center justify-center gap-2 rounded-md bg-[var(--accent)] px-3 text-[11px] font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)] disabled:cursor-not-allowed disabled:opacity-50"><ArrowUpRight size={13} />{isDemoMode || backendOk !== true ? "Download Markdown" : "Save to Obsidian"}</button>
              <p className="mt-2 text-[10px] leading-4 text-[var(--muted-2)]">{isDemoMode ? "Synthetic demo reports download as Markdown and never write to a vault." : backendOk ? "Writes to the Obsidian vault configured on your local API." : "With the local API offline, RowVault downloads the Markdown report instead."}</p>
            </div>
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3"><p className="text-[12px] font-medium">Dataset artifacts</p><p className="mt-1 text-[10px] leading-4 text-[var(--muted)]">{isDemoMode ? "Download the synthetic rows shown here." : "Download the full cleaned dataset from the local API."}</p><div className="mt-3 grid grid-cols-2 gap-2"><button onClick={onDownloadCsv} disabled={!rows.length || (!isDemoMode && (backendOk !== true || !analysis))} className="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] text-[10px] font-medium hover:border-[var(--border-strong)] disabled:opacity-50"><Download size={12} />{isDemoMode ? "Demo CSV" : "Clean CSV"}</button><button onClick={onDownloadPng} disabled={!chartPoints.length} className="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] text-[10px] font-medium hover:border-[var(--border-strong)] disabled:opacity-50"><ImageIcon size={12} />Chart PNG</button></div></div>
            {analysis && <div className="inline-flex items-center gap-2 text-[10px] text-[var(--positive)]"><Check size={12} />Report content is generated from the current analysis.</div>}
          </div>
        )}
      </section>
    </div>
  );
}

function isMissing(value: unknown) {
  return value === null || value === undefined || (typeof value === "number" && Number.isNaN(value)) || (typeof value === "string" && value.trim() === "");
}
