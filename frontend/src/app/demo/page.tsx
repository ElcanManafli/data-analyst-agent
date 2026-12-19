"use client";
import { Workflows } from "./workflows";
import Link from "next/link";
import { Component, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart,
  ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis,
} from "recharts";
import {
  ArrowDownToLine, ArrowRight, Check, ChevronDown, Clipboard, FileSpreadsheet,
  FileText, Moon, Paperclip, Send, Square, Sun, X,
} from "lucide-react";
import { useTheme } from "@/components/theme-provider";
import { RowVaultMark } from "@/components/rowvault-mark";
import { cn } from "@/lib/utils";
import { api, watchJob, request, storedOffline, restrictNetwork, loopback as isLoopback } from "@/lib/api";
import { buildStructuredBiPrompt } from "@/lib/prompt-helper";
import type { AnalyzeResponse, AuditEntry, ChartDef, InspectResponse, SampleDataset, PrivacyAudit, DatasetMeta, ChatApiResponse } from "@/lib/types";
type Row = { date: string; region: string; product: string; units: number; revenue: number; source?: Record<string, unknown>; [key: string]: unknown };
type Dataset = {
  id: string;
  name: string;
  fileName: string;
  rows: number;
  data: Row[];
  columns: string[];
  rawColumns?: string[];
  rawData?: Row[];
  filePath?: string | null;
  sourceLabel?: string;
  analysis?: AnalyzeResponse;
  inspection?: InspectResponse;
};
type View = "reconcile" | "overview" | "audit" | "anomalies" | "grid" | "outputs" | "privacy";
type ChatMessage = { id: string; role: "assistant" | "user"; text: string; meta?: string; privacyAudit?: PrivacyAudit | null };
const MAX_PREVIEW_ROWS = 250;
const views: { id: View; label: string }[] = [
  { id: "overview", label: "Overview" }, { id: "reconcile", label: "Reconcile" }, { id: "audit", label: "Data Audit" },
  { id: "anomalies", label: "Anomalies" }, { id: "grid", label: "Data Grid" },
  { id: "outputs", label: "Outputs" }, { id: "privacy", label: "Data Sent to Gemini" },
];
const starters = ["Clean All Data", "Calculate KPIs", "Detect anomalies", "Compare categories"];
function highlightPython(script: string) {
  const tokens = script.split(/(#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|True|False|None|and|or|not)\b|\b\d+(?:\.\d+)?\b)/g);
  return tokens.map((token, index) => {
    const tone = token.startsWith("#") ? "text-[var(--muted-2)] italic" : token.startsWith('"') || token.startsWith("'") ? "text-[var(--verified)]" : /^(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|True|False|None|and|or|not)$/.test(token) ? "text-[var(--anomaly-amber)]" : /^\d/.test(token) ? "text-[var(--muted)]" : undefined;
    return <span key={`${index}-${token.slice(0, 8)}`} className={tone}>{token}</span>;
  });
}
const fmt = (value: number) => (Number.isFinite(value) ? Math.round(value) : 0).toLocaleString();
function parseDate(value: string) {
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00` : value);
  return Number.isFinite(date.getTime()) ? date : undefined;
}
const isRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);
const niceDate = (value: unknown) => {
  if (typeof value !== "string" || !value.trim()) return "Unknown date";
  const date = parseDate(value);
  return date ? new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date) : value || "Unknown date";
};
function numericValue(value: unknown): number | undefined {
  if (typeof value === "number") return Number.isFinite(value) ? value : undefined;
  const text = String(value ?? "").replace(/[$,%\s,]/g, "").trim();
  if (!text) return undefined;
  const normalized = Number(text);
  return Number.isFinite(normalized) ? normalized : undefined;
}
function ThemeButton() {
  const { resolvedTheme, setTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  return <button type="button" onClick={() => setTheme(dark ? "light" : "dark")} aria-label={`Switch to ${dark ? "light" : "dark"} mode`} className="flex size-10 shrink-0 items-center justify-center rounded-md text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]">{dark ? <Sun size={16} /> : <Moon size={16} />}</button>;
}
function AccessModal({ onClose }: { onClose: () => void }) {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const response = await fetch("/api/waitlist", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, website: new FormData(event.currentTarget).get("website") }) });
      const result = await response.json() as { error?: string };
      if (!response.ok) throw new Error(result.error || "Please try again.");
      setStatus("You’re on the early-access list. We’ll be in touch.");
      setEmail("");
    } catch (error) { setStatus(error instanceof Error ? error.message : "Please try again."); }
    finally { setBusy(false); }
  }
  return <motion.div className="fixed inset-0 z-50 flex items-end justify-center bg-[var(--text)]/35 p-3 backdrop-blur-sm sm:items-center" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <motion.section role="dialog" aria-modal="true" aria-labelledby="demo-access-title" className="max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 pb-6 shadow-2xl sm:p-7" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }}>
      <div className="flex items-start justify-between gap-4"><div><p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">RowVault · Early Access</p><h2 id="demo-access-title" className="mt-2 text-2xl font-semibold tracking-tight">Get early access to RowVault.</h2><p className="mt-2 text-sm leading-6 text-[var(--muted)]">Join the list for product updates and an invitation when access opens.</p></div><button type="button" onClick={onClose} aria-label="Close early access dialog" className="flex size-10 shrink-0 items-center justify-center rounded-md text-[var(--muted)] hover:bg-[var(--surface-2)]"><X size={17} /></button></div>
      <form onSubmit={submit} className="mt-6"><label htmlFor="demo-waitlist-email" className="mb-2 block text-xs font-medium">Email address</label><div className="flex flex-col gap-2 sm:flex-row"><input id="demo-waitlist-email" name="email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" className="min-h-11 min-w-0 flex-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 text-sm" /><button type="submit" disabled={busy} className="min-h-11 rounded-md bg-[var(--primary)] px-4 text-sm font-medium text-[var(--primary-foreground)] disabled:opacity-60">{busy ? "Saving…" : "Join Early Access"}</button></div><label className="absolute -left-[9999px]" aria-hidden="true">Leave this field empty<input name="website" tabIndex={-1} autoComplete="off" /></label><p aria-live="polite" className="mt-2 min-h-5 text-xs text-[var(--muted)]">{status}</p></form>
      <div className="mt-2 border-t border-[var(--border)] pt-4"><Link href="/demo" onClick={onClose} className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-[var(--muted)] hover:text-[var(--text)]">Try Live Demo →</Link></div>
    </motion.section>
  </motion.div>;
}
function JsonViewer({ value, onCopy, copied }: { value: unknown; onCopy: () => void; copied: boolean }) {
  const json = JSON.stringify(value, null, 2);
  const chunks = json.split(/("(?:\\.|[^"\\])*"(?=\s*:)|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?)/g);
  return <div className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--code-surface)]"><div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-2"><span className="font-mono text-[11px] text-[var(--muted)]">JSON · structured data</span><button type="button" onClick={onCopy} className="inline-flex min-h-10 items-center gap-2 rounded-md px-2 text-xs text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--text)]"><Clipboard size={13} />{copied ? "Copied" : "Copy JSON"}</button></div><pre className="max-h-[480px] overflow-auto p-4 font-mono text-xs leading-6 text-[var(--code-text)]"><code>{chunks.map((chunk, index) => <span key={index} className={chunk.startsWith('"') ? chunk.endsWith(":") ? "text-[var(--muted)]" : "text-[var(--text)]" : "text-[var(--verified)]"}>{chunk}</span>)}</code></pre></div>;
}
function SectionTitle({ eyebrow, title, note, children }: { eyebrow: string; title: string; note: string; children?: React.ReactNode }) {
  return <div className="flex flex-col gap-4 border-b border-[var(--border)] pb-4 sm:flex-row sm:items-end sm:justify-between"><div><p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">{eyebrow}</p><h2 className="mt-1 text-xl font-semibold tracking-tight">{title}</h2><p className="mt-1 text-sm leading-6 text-[var(--muted)]">{note}</p></div>{children}</div>;
}
function ModeToggle({ mode, onChange }: { mode: "cards" | "json"; onChange: (mode: "cards" | "json") => void }) {
  return <div className="inline-flex shrink-0 rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-1" role="group" aria-label="Display format">{(["cards", "json"] as const).map((item) => <button key={item} type="button" onClick={() => onChange(item)} aria-pressed={mode === item} className={cn("min-h-10 rounded px-3 text-xs transition", mode === item ? "bg-[var(--surface)] font-medium text-[var(--text)] shadow-sm" : "text-[var(--muted)] hover:text-[var(--text)]")}>{item === "cards" ? "Card View" : "Raw JSON"}</button>)}</div>;
}
function ChartTip({ active, payload, label }: { active?: boolean; payload?: Array<{ value?: number; name?: string }>; label?: string }) {
  if (!active || !payload?.length) return null;
  return <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 shadow-lg"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-1 text-sm font-semibold tabular-nums">{fmt(numericValue(payload[0]?.value) ?? 0)} {payload[0]?.name === "units" ? "units" : ""}</p></div>;
}
function columnsFromMeta(meta: DatasetMeta, records: Record<string, unknown>[]): string[] {
  if (Array.isArray(meta?.column_profiles) && meta.column_profiles.length) {
    return meta.column_profiles.map((column: { name: string }) => String(column?.name ?? "")).filter(Boolean);
  }
  if (Array.isArray(meta?.column_names) && meta.column_names.length) {
    return meta.column_names.map((column: unknown) => String(column));
  }
  if (Array.isArray(meta?.columns) && meta.columns.length) {
    return meta.columns.map((column: unknown) => String(column));
  }
  return Object.keys(records[0] ?? {});
}
function rowsFromRecords(records: Record<string, unknown>[]): Row[] {
  return (Array.isArray(records) ? records : []).filter(isRecord).map((source) => {
    const values = new Map(Object.entries(source).map(([key, value]) => [key.trim().toLowerCase(), value]));
    const get = (...aliases: string[]) => aliases.map((alias) => values.get(alias)).find((value) => value !== undefined && value !== null);
    return {
      date: String(get("date", "order_date", "orderdate", "datetime", "timestamp", "registrationdate") ?? ""),
      region: String(get("region", "country", "city", "category", "department", "segment") ?? ""),
      product: String(get("product", "item", "channel", "name", "customer_name", "customername") ?? ""),
      units: numericValue(get("units", "units_sold", "quantity", "quantity_sold")) ?? Number.NaN,
      revenue: numericValue(get("revenue", "amount", "sales", "total", "totalrevenue")) ?? Number.NaN,
      source,
    };
  });
}
function cellValue(row: Row, column: string): unknown {
  if (row.source && Object.prototype.hasOwnProperty.call(row.source, column)) return row.source[column];
  return row[column];
}
function formatGridValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
function InsightCard({ item, onInspect }: { item: Record<string, unknown>; onInspect: (row: number) => void }) {
  const metric = String(item.metric || item.column || "Anomaly");
  const expected = item.expected ?? item.mean;
  const zScore = item.z ?? item.z_score;
  const rowIndex = item.row;
  return <article className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4"><div className="flex items-start justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">{String(item.severity || item.direction || 'Signal')}</p><p className="mt-1 text-sm font-medium">{metric}: {String(item.value ?? '')}</p><p className="mt-1 text-xs text-[var(--muted)]">Expected {expected !== undefined && expected !== null ? String(expected) : 'n/a'} — z={zScore !== undefined && zScore !== null ? String(zScore) : 'n/a'}{Array.isArray(item.rules_triggered) && item.rules_triggered.length ? ` · ${item.rules_triggered.join(", ")}` : ""}</p></div><button type="button" disabled={rowIndex === undefined || rowIndex === null} onClick={() => { if (rowIndex !== undefined && rowIndex !== null) onInspect(Number(rowIndex)); }} className="min-h-9 rounded border border-[var(--border)] px-2 text-xs text-[var(--muted)] hover:bg-[var(--surface-2)] disabled:cursor-not-allowed disabled:opacity-40">Inspect</button></div></article>;
}
function DynamicChart({ chart }: { chart: ChartDef }) {
  const data = Array.isArray(chart?.points) ? chart.points.filter((point) =>
    Number.isFinite(point?.value) && typeof point?.label === "string" &&
    (chart.kind !== "scatter" || Number.isFinite(Number(point.label)))) : [];
  if (!data.length) return null;
  const axes = <><CartesianGrid stroke="var(--grid)" vertical={false} /><XAxis dataKey="label" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip content={<ChartTip />} /></>;
  return <article className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5">
    <h3 className="mb-4 text-sm font-semibold">{chart.title}</h3>
    <div className="h-56 w-full">
      <ResponsiveContainer width="100%" height="100%">
        {chart.kind === "pie" || chart.kind === "donut" ? <PieChart><Tooltip content={<ChartTip />} /><Legend /><Pie data={data} dataKey="value" nameKey="label" innerRadius={chart.kind === "donut" ? 48 : 0} outerRadius={82} />{data.map((point, index) => <Cell key={`${point.label}-${index}`} fill={index === 0 ? "var(--text)" : `var(--chart-${Math.min(index, 4)})`} />)}</PieChart>
          : chart.kind === "scatter" ? <ScatterChart>{axes}<Scatter data={data.map((point) => ({ ...point, x: Number(point.label) }))} dataKey="value" fill="var(--text)" /></ScatterChart>
            : chart.kind === "line" ? <LineChart data={data}>{axes}<Line type="monotone" dataKey="value" stroke="var(--text)" strokeWidth={2} dot={{ r: 3 }} /></LineChart>
              : <BarChart data={data}>{axes}<Bar dataKey="value" fill="var(--text)" radius={[3, 3, 0, 0]}>{data.map((point, index) => <Cell key={`${point.label}-${index}`} fill={index === 0 ? "var(--text)" : "var(--muted-2)"} />)}</Bar></BarChart>}
      </ResponsiveContainer>
    </div>
  </article>;
}
function downloadFile(filename: string, content: Blob | string, type = "text/plain;charset=utf-8") {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function datasetFromMeta(
  meta: DatasetMeta,
  id: string,
  name: string,
  records: Record<string, unknown>[],
  analysis?: AnalyzeResponse,
  inspection?: InspectResponse,
): Dataset {
  const columns = columnsFromMeta(meta, records);
  const data = rowsFromRecords(records);
  return {
    id,
    name,
    fileName: meta.file_name,
    filePath: meta.file_path,
    rows: analysis?.cleaned?.rows ?? meta.rows,
    data,
    columns,
    rawColumns: columns,
    rawData: data,
    analysis,
    inspection,
  };
}
class WidgetBoundary extends Component<{ children: React.ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div role="alert">This view could not load. <button onClick={() => this.setState({ failed: false })}>Retry</button></div> : this.props.children;
  }
}

export default function DemoPage() {
  const [dataset, setDataset] = useState<Dataset>({ id: "", name: "No dataset", fileName: "Upload a CSV or XLSX file", rows: 0, data: [], columns: [] });
  const [availableDatasets, setAvailableDatasets] = useState<SampleDataset[]>([]);
  const [uploadedDatasets, setUploadedDatasets] = useState<Dataset[]>([]);
  const [view, setView] = useState<View>("overview");
  const [mobilePane, setMobilePane] = useState<"assistant" | "canvas">("canvas");
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [analysisBusy, setAnalysisBusy] = useState(false);
  const [pending, setPending] = useState<{question: string; body: unknown; approval: string} | null>(null);
  const [exporting, setExporting] = useState(false);
  const [chatResult, setChatResult] = useState<unknown>(null);
  const [chatAnswer, setChatAnswer] = useState("");
  const analysis = dataset.analysis;
  const datasetPath = dataset.filePath ?? null;
  const activePath = analysis?.cleaned?.file_path || datasetPath || dataset?.filePath || null;
  const [offline, setOffline] = useState(false);
  const [groupPaths, setGroupPaths] = useState<string[]>([]);
  const [versions, setVersions] = useState<{version:string;time:number}[]>([]);
  const [identity, setIdentity] = useState("local");
  const [historyFiles, setHistoryFiles] = useState<{file_path:string;name:string}[]>([]);
  const [offset, setOffset] = useState(0);
  const [approved, setApproved] = useState(false);
  const [approval, setApproval] = useState(false);
  const [pipelineStep, setPipelineStep] = useState(0);
  const [highlightedRow, setHighlightedRow] = useState<number | null>(null);
  const [inspectResult, setInspectResult] = useState<InspectResponse | null>(null);
  const [showAnomalyJson, setShowAnomalyJson] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: "welcome", role: "assistant", text: "Choose a backend sample dataset or upload a CSV/XLSX file to run local analysis." }]);
  const [input, setInput] = useState("");
  const [scriptOpen, setScriptOpen] = useState(false);
  const [rawAudit, setRawAudit] = useState(false);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: string; direction: "asc" | "desc" } | null>(null);
  const [provider, setProvider] = useState<string>("local_ollama");
  const [privacyHistory, setPrivacyHistory] = useState<PrivacyAudit[]>([]);
  const [selectedAuditId, setSelectedAuditId] = useState<string>("");
  function providerLabel(providerUsed?: string | null, contextMode?: string | null) {
    const p = String(providerUsed || provider || "").toLowerCase();
    if (p === "enterprise") return "Enterprise AI";
    if (p.includes("gemini")) return contextMode === "approved_summary" ? "Gemini - Approved Summary" : "Gemini - Headers Only";
    if (p.includes("local") || p.includes("ollama")) return "Local - Ollama";
    return providerUsed || "Local - Ollama";
  }
  function pushPrivacyAudit(audit: PrivacyAudit | null | undefined) {
    if (!audit) return;
    setPrivacyHistory((prev) => [audit, ...prev.filter((x) => x.request_id !== audit.request_id)].slice(0, 20));
    setSelectedAuditId(audit.request_id);
  }
  const selectedAudit = privacyHistory.find((a) => a.request_id === selectedAuditId) || privacyHistory[0] || null;
  const [modalOpen, setModalOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [copied, setCopied] = useState(false);
  const [promptHelperOpen, setPromptHelperOpen] = useState(false);
  const [roughPrompt, setRoughPrompt] = useState("");
  const [generatedPrompt, setGeneratedPrompt] = useState("");
  const [generatingPrompt, setGeneratingPrompt] = useState(false);
  const [promptCopied, setPromptCopied] = useState(false);
  const [chatChart, setChatChart] = useState<ChartDef | null>(null);
  const [filteredRowCount, setFilteredRowCount] = useState(0);
  const [canvasExpanded, setCanvasExpanded] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const promptDialogRef = useRef<HTMLDialogElement>(null);
  const promptInputRef = useRef<HTMLTextAreaElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const promptTriggerRef = useRef<HTMLButtonElement>(null);
  const focusChatAfterCloseRef = useRef(false);
  const chatAbortControllerRef = useRef<AbortController | null>(null);
  const operationAbortControllerRef = useRef<AbortController | null>(null);
  const datasetRequestIdRef = useRef(0);
  useEffect(() => () => {
    restrictNetwork(storedOffline());
    chatAbortControllerRef.current?.abort("unmount");
    operationAbortControllerRef.current?.abort("unmount");
  }, []);
  useEffect(() => {
    const dialog = promptDialogRef.current;
    if (!dialog) return;
    if (promptHelperOpen && !dialog.open) {
      dialog.showModal();
      promptInputRef.current?.focus();
    } else if (!promptHelperOpen && dialog.open) {
      dialog.close();
    }
  }, [promptHelperOpen]);
  const initializeSample = useEffectEvent(loadSample);
  const reopen = useEffectEvent(openVersion);
  useEffect(() => {
    let active = true;
    const initialOffline = storedOffline();
    restrictNetwork(initialOffline);
    void Promise.resolve().then(async () => {
      if (!active) return;
      setOffline(initialOffline);
      if (initialOffline && !isLoopback) return;
      const [samples, history] = await Promise.all([api.samples(), api.history()]);
      if (!active) return;
      setIdentity(history.principal);
      setHistoryFiles(history.items);
      setAvailableDatasets(samples.items.filter(isRecord));
      if (datasetRequestIdRef.current) return;
      if (history.items[0]) await reopen(history.items[0].file_path);
      else if (samples.items[0]) await initializeSample(samples.items[0]);
    }).catch((error) => {
      if (active) showToast(error instanceof Error ? error.message : "Could not reach RowVault.");
    });
    return () => { active = false; };
  }, []);
  async function openVersion(path: string, version?: string | null) {
    const token = cancelRequestsForDatasetChange();
    setBusy(true);
    try {
      const state = await api.open(path, version);
      if (token !== datasetRequestIdRef.current) return;
      const meta = state.dataset;
      const name = meta.file_name.replace(/^[a-f0-9]{10}_/i, "");
      const original = datasetFromMeta({...meta, file_name:name}, path, name, meta.preview_rows ?? []);
      const current = state.analysis;
      setUploadedDatasets(prev => [original, ...prev.filter(x => x.filePath !== path)]);
      setDataset(current?.cleaned ? {...original, analysis:current, rows:current.cleaned.rows,
        data:rowsFromRecords(current.cleaned.preview_rows), columns:current.cleaned.column_names ?? original.columns} : original);
      setVersions(state.versions);
      setApproved(!!current); setInspectResult(null); setSearch(""); setSort(null); setView("overview");
      setMessages([{id:crypto.randomUUID(), role:"assistant", text:version === undefined ? name+" loaded." : "Previous dataset version restored."}]);
    } catch (error) {
      if (token === datasetRequestIdRef.current) showToast(error instanceof Error ? error.message : "Could not open the selected version.");
    } finally {
      if (token === datasetRequestIdRef.current) setBusy(false);
    }
  }
  const displayFileName = String(dataset.fileName || "").replace(/^[0-9a-f]{8,}_/i, "");
  const displayName = String(dataset.name || "").replace(/^[0-9a-f]{8,}_/i, "");
  const shortProviderLabel = offline ? "Offline" : provider === "local_ollama" ? "Local" : provider === "enterprise" ? "Enterprise" : "Gemini";
  const sourceRows = useMemo(() => dataset.data.slice(0, MAX_PREVIEW_ROWS), [dataset.data]);
  const selectedRowCount = dataset.analysis?.cleaned?.rows ?? dataset.rows;
  const rawColumns = dataset.rawColumns?.length ? dataset.rawColumns : dataset.columns;
  const rawDataRows = dataset.rawData?.length ? dataset.rawData : dataset.data;
  const rawPreviewRows = rawDataRows.slice(0, 5);
  const rawCompleteness = useMemo(() => {
    const rows = rawDataRows.slice(0, 250);
    const columns = rawColumns;
    if (!rows.length || !columns.length) return 0;
    let total = 0;
    let empty = 0;
    for (const row of rows) {
      for (const column of columns) {
        total += 1;
        const value = cellValue(row, column);
        if (value === null || value === undefined || String(value).trim() === "") empty += 1;
      }
    }
    return Math.round(((total - empty) / total) * 1000) / 10;
  }, [rawDataRows, rawColumns]);
  const signals = analysis?.anomalies;
  const rawAnomalies = Array.isArray(signals) ? signals : signals?.flagged_rows;
  const activeAnomalies = Array.isArray(rawAnomalies) ? rawAnomalies.filter(isRecord) : [];
  const entries = analysis?.cleaning?.audit_entries;
  const auditEntries: AuditEntry[] = Array.isArray(entries) ? entries.filter(isRecord) : [];
  const kpiCards: Array<{ label: string; display: string; note: string }> = analysis && Array.isArray(analysis.kpis) && analysis.kpis.length
    ? analysis.kpis.filter(isRecord).map((item: { label?: unknown; display?: unknown; value?: unknown; delta?: unknown }) => ({ label: String(item.label ?? ""), display: String(item.display ?? formatGridValue(item.value)), note: String(item.delta ?? "") }))
    : [
        { label: "ROWS", display: fmt(dataset.rows), note: "source records" },
        { label: "COLUMNS", display: fmt(dataset.columns.length), note: "source fields" },
        { label: "OUTLIERS", display: "—", note: "run analysis to detect" },
        { label: "DATA HEALTH", display: `${rawCompleteness}%`, note: "raw preview completeness" },
      ];
  const visibleRows = sourceRows;
  const gridTotal = filteredRowCount || dataset.data.length;
  useEffect(() => {
    const activePath = dataset.analysis?.cleaned?.file_path || dataset.filePath;
    if (!activePath) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api.gridRows({
        file_path: activePath,
        offset,
        limit: MAX_PREVIEW_ROWS,
        search,
        sort_column: sort?.key,
        sort_direction: sort?.direction,
      }).then((result) => {
        if (!active) return;
        setFilteredRowCount(result.total);
        setDataset((current) => {
          const currentPath = current.analysis?.cleaned?.file_path || current.filePath;
          return currentPath === activePath ? { ...current, data: rowsFromRecords(result.rows) } : current;
        });
      }).catch((error) => {
        if (active) showToast(error instanceof Error ? error.message : "Could not load dataset rows.");
      });
    }, 150);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dataset.analysis?.cleaned?.file_path, dataset.filePath, search, sort, offset]);
  function showToast(text: string) { setToast(text); window.setTimeout(() => setToast(""), 2600); }
  function addStoppedMessage() {
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "Stopped by user." }]);
  }
  function cancelRequestsForDatasetChange() {
    datasetRequestIdRef.current += 1;
    chatAbortControllerRef.current?.abort("dataset-change");
    operationAbortControllerRef.current?.abort("dataset-change");
    chatAbortControllerRef.current = null;
    operationAbortControllerRef.current = null;
    setBusy(false);
    setChatBusy(false);
    setInspectBusy(false);
    setAnalysisBusy(false);
    setGroupPaths([]); setOffset(0); setVersions([]); setPending(null); setChatResult(null); setPrivacyHistory([]); setSelectedAuditId(""); setChatChart(null); setChatAnswer(""); setInput(""); setGeneratedPrompt("");
    setApproval(false);
    setFilteredRowCount(0);
    return datasetRequestIdRef.current;
  }
  function stopChat() {
    const controller = chatAbortControllerRef.current;
    if (!controller) return;
    controller.abort("user");
    chatAbortControllerRef.current = null;
    setChatBusy(false);
    setBusy(false);
    addStoppedMessage();
  }
  function stopOperation() {
    const controller = operationAbortControllerRef.current;
    if (!controller) return;
    controller.abort("user");
    operationAbortControllerRef.current = null;
    setInspectBusy(false);
    setAnalysisBusy(false);
    setBusy(false);
    setPipelineStep(0);
    addStoppedMessage();
  }
  async function inspectPath(path: string, requestId: number) {
    const controller = new AbortController();
    operationAbortControllerRef.current = controller;
    setBusy(true);
    setInspectBusy(true);
    try {
      const result = await api.inspect(path, controller.signal);
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return false;
      setInspectResult(result);
      return true;
    } catch (error) {
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return false;
      showToast(error instanceof Error ? error.message : "Could not inspect dataset.");
      return true;
    } finally {
      if (operationAbortControllerRef.current === controller) {
        operationAbortControllerRef.current = null;
        setBusy(false);
        setInspectBusy(false);
      }
    }
  }
  async function generateStructuredPrompt(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const request = roughPrompt.trim();
    if (!request || generatingPrompt) return;
    setGeneratingPrompt(true);
    setPromptCopied(false);
    setGeneratedPrompt(buildStructuredBiPrompt(request, ""));
    setGeneratingPrompt(false);
  }
  async function copyGeneratedPrompt() {
    if (!generatedPrompt) return;
    let success = false;
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
      await navigator.clipboard.writeText(generatedPrompt);
      success = true;
    } catch {
      const field = document.createElement("textarea");
      field.value = generatedPrompt;
      field.setAttribute("readonly", "");
      field.style.position = "fixed";
      field.style.opacity = "0";
      document.body.appendChild(field);
      try {
        field.focus();
        field.select();
        success = document.execCommand("copy");
      } catch {
        success = false;
      } finally {
        field.remove();
      }
    }
    if (success) {
      setPromptCopied(true);
      window.setTimeout(() => setPromptCopied(false), 1800);
    } else {
      showToast("Clipboard access is unavailable in this browser.");
    }
  }
  function useGeneratedPrompt() {
    if (!generatedPrompt) return;
    setInput(generatedPrompt);
    focusChatAfterCloseRef.current = true;
    setPromptHelperOpen(false);
  }
  function chooseDataset(id: string) {
    if (id === "upload") { fileRef.current?.click(); return; }
    if (uploadedDatasets.some(item => item.id === id) || historyFiles.some(item => item.file_path === id)) {
      void openVersion(id);
      return;
    }
    const next = availableDatasets.find((item) => item.id === id);
    if (!next) return;
    void loadSample(next);
  }
  async function exportFile(kind: "csv" | "json" | "audit" | "report" | "pipeline" | "xlsx") {
    if (offline && !isLoopback) return showToast("A loopback backend is required.");
    const safeBase = dataset.name.replace(/[^a-z0-9-_]/gi, "_");
    if (analysis?.run && (kind === "audit" || kind === "xlsx" || kind === "csv")) {
      const name = kind === "audit" ? "audit.json" : kind === "xlsx" ? "report.xlsx" : "cleaned_data.csv";
      const response = await fetch(api.base + "/api/runs/" + analysis.run + "/" + name, {redirect:"error"});
      if (!response.ok) throw new Error("File expired. Run cleaning again to export.");
      downloadFile(name, await response.blob());
      return;
    }
    if (kind === "audit") {
      downloadFile("audit_log.json", JSON.stringify(auditPayload, null, 2), "application/json;charset=utf-8");
      return;
    }
    if (kind === "pipeline") {
      const code = analysis?.executed_script || inspectResult?.proposed_script;
      if (!code) return showToast("Run cleaning or inspect the dataset before downloading its pipeline.");
      downloadFile("rowvault_pipeline.py", code, "text/x-python;charset=utf-8");
      return;
    }
    if (kind === "report") {
      const markdown = analysis?.report?.markdown;
      if (!markdown) { showToast("Run analysis before exporting the executive report."); return; }
      downloadFile("executive_report.md", markdown, "text/markdown;charset=utf-8");
      return;
    }
    if (!activePath) return showToast("Upload a file or choose a sample first.");
    const response = await fetch(api.base + "/api/datasets/export/" + kind, {
      method: "POST", headers: {"Content-Type":"application/json"}, redirect: "error",
      body: JSON.stringify({file_path: activePath}),
    });
    if (!response.ok) throw new Error("Could not export the selected version.");
    const version = analysis?.cleaned?.file_path && !analysis.skipped_cleaning ? "cleaned" : "original";
    downloadFile(safeBase + "_" + version + "." + kind, await response.blob());
  }
  async function saveToObsidian() {
    if (!analysis) {
      showToast("Run cleaning and analysis before saving to Obsidian.");
      return;
    }
    const content = analysis.report?.markdown;
    if (!content) {
      showToast("No executive report is available to save.");
      return;
    }
    try {
      const result = await api.exportObsidian({
        title: `${displayName || dataset.name} analysis`,
        content,
        dataset_name: dataset.fileName,
      });
      showToast(result.obsidian_saved ? `Saved to Obsidian${result.obsidian_path ? `: ${result.obsidian_path}` : ""}` : "Obsidian export did not save a note.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Obsidian export failed.");
    }
  }
  async function loadSample(sample: SampleDataset) {
    const requestId = cancelRequestsForDatasetChange();
    try {
      const detail = await api.sample(String(sample.id));
      if (requestId !== datasetRequestIdRef.current) return;
      const path = detail?.file_path || detail?.dataset?.file_path || sample.file_path;
      if (!path) return;
      const meta = detail.dataset;
      const previewRows = Array.isArray(meta.preview_rows) ? meta.preview_rows : [];
      let records = previewRows;
      try {
        const result = await api.gridRows({ file_path: path, offset: 0, limit: 250, search: "" });
        if (requestId !== datasetRequestIdRef.current) return;
        records = result.rows;
      } catch (error) {
        if (requestId !== datasetRequestIdRef.current) return;
        showToast(error instanceof Error ? error.message : "Could not load sample rows.");
      }
      setInspectResult(null);
      setDataset(datasetFromMeta(meta, String(sample.id), sample.name || meta.file_name || "Dataset", records));
      setSearch(""); setSort(null); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setView("overview");
      if (requestId !== datasetRequestIdRef.current) return;
      setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${sample.name || 'Dataset'} loaded. Ask for cleaning, KPIs, anomalies, or a chart.` }]);
    } catch (e) {
      if (requestId === datasetRequestIdRef.current) showToast(e instanceof Error ? e.message : 'Could not load sample.');
    }
  }
  async function ask(text: string, approvalToken?: string) {
    const question = text.trim();
    if (!question || busy) return;
    if (offline && !isLoopback) return showToast("Configure a loopback backend to run offline.");
    const requestId = datasetRequestIdRef.current;
    const path = activePath;

    if (!approvalToken) setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: question }]);
    setInput("");
    const intent = /^(?:please )?(?:clean|cleanse|standardize)(?: all data| and profile| (?:the |my )?(?:dataset|data|file))?[.!]?$/i.test(question);
    if (intent && path) {
      if (/^clean all data[.!]?$/i.test(question)) return runApproval(false);
      setApproval(true);
      if (!inspectResult && !await inspectPath(path, requestId)) return;
      if (requestId !== datasetRequestIdRef.current) return;
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "I've prepared a safe, reviewable plan. The original file stays unchanged." }]);
      return;
    }
    if (offline) return showToast("AI is off. Use Clean All Data or Reconcile for deterministic operations.");
    setBusy(true);
    setChatBusy(true);
    const providerMode = provider === "local_ollama" ? "local" : provider === "enterprise" ? "enterprise" : "gemini";
    const controller = new AbortController();
    chatAbortControllerRef.current = controller;
    try {
      if (!path) throw new Error("No dataset selected. Upload a file or pick a sample.");
      const timeoutId = window.setTimeout(() => controller.abort("timeout"), 30000);
      let result: ChatApiResponse;
      try {
        const query = { message: question, file_path: path, provider_mode: providerMode };
        if (!approvalToken) {
          const review = await api.review(query, controller.signal);
          if (!controller.signal.aborted && requestId === datasetRequestIdRef.current) setPending({ question, ...review });
          return;
        }
        result = await api.chat({ ...query, approval: approvalToken, history: [] }, controller.signal);
      } finally { window.clearTimeout(timeoutId); }
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      const audit = (result?.privacy_audit || result?.privacy || null) as PrivacyAudit | null;
      if (audit) pushPrivacyAudit(audit);
      const meta = audit ? `${providerLabel(audit.provider_used, audit.context_mode)} — ${audit.raw_rows_sent ?? 0} raw rows sent — ${audit.payload_bytes ?? 0} bytes` : undefined;
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: String(result?.answer || "(no answer)"), meta, privacyAudit: audit }]);
      setChatResult(result.payload); setChatChart(result.chart ?? null); setView("overview");
      setChatAnswer(String(result.answer || "No result returned."));
    } catch (e) {
      if (requestId !== datasetRequestIdRef.current) return;
      if (controller.signal.aborted && controller.signal.reason !== "timeout") return;
      const timedOut = controller.signal.reason === "timeout" || e instanceof Error && e.name === "AbortError" || e instanceof DOMException && e.name === "AbortError";
      const reason = timedOut
        ? providerMode === "local"
          ? "Local Ollama did not respond within 30 seconds. Check that 127.0.0.1:11434 is running, or switch to Gemini."
          : "Gemini did not respond within 30 seconds. Please try again."
        : providerMode === "local" && (e instanceof TypeError || e instanceof Error && e.name === "NetworkError")
          ? `Could not reach Local Ollama at 127.0.0.1:11434. Check that Ollama is running, or switch to Gemini.`
          : e instanceof Error ? e.message : "Chat failed.";
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: reason }]);
    } finally {
      if (chatAbortControllerRef.current === controller) {
        chatAbortControllerRef.current = null;
        setBusy(false);
        setChatBusy(false);
      }
    }
  }
  async function runApproval(skip: boolean) {
    if (busy) return;
    if (!skip && !window.confirm("Standardize values, impute missing cells and remove exact duplicates in a new version? The original is preserved.")) return;
    setApproval(false);
    if (!datasetPath) { showToast("No dataset selected."); return; }
    const requestId = datasetRequestIdRef.current;
    const path = datasetPath;
    const controller = new AbortController();
    operationAbortControllerRef.current = controller;
    setBusy(true);
    setAnalysisBusy(true);
    setProgress("");
    const job = watchJob(controller.signal, setProgress);
    try {
      setPipelineStep(1);
      const selectedIds = inspectionIssues.map((x) => x.id).filter(Boolean);
      const res = await api.analyze({ job_id: job.id, file_path: path, selected_issue_ids: skip ? [] : selectedIds, skip_cleaning: skip }, controller.signal);
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      if (res.run) setVersions(prev => [{version:res.run!,time:Date.now()/1000}, ...prev]); setOffset(0);
      setChatResult(null); setChatAnswer(""); setChatChart(null);
      setApproved(true);
      setPipelineStep(0);
      setSearch("");
      setSort(null);
      setFilteredRowCount(0);
      const rows = res?.cleaning?.rows_after ?? res?.dataset?.rows ?? dataset.rows;
      setDataset((d) => ({
        ...d,
        rows: Number(rows ?? d.rows),
        columns: Array.isArray(res?.cleaned?.column_names) && res.cleaned.column_names.length ? res.cleaned.column_names.map(String) : d.columns,
        rawColumns: d.rawColumns?.length ? d.rawColumns : d.columns,
        rawData: d.rawData?.length ? d.rawData : d.data,
        data: res?.cleaned?.preview_rows ? rowsFromRecords(res.cleaned.preview_rows) : d.data,
        analysis: res,
      }));
      setView("overview");
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: skip ? "Analysis complete without applying cleanup." : `Cleaning + analysis complete. Rows: ${fmt(Number(res?.cleaning?.rows_before ?? rows))} → ${fmt(Number(res?.cleaning?.rows_after ?? rows))}.` }]);
    } catch (e) {
      if (requestId !== datasetRequestIdRef.current || controller.signal.aborted) return;
      setPipelineStep(0);
      showToast(e instanceof Error ? e.message : "Analysis failed.");
    } finally {
      job.finish();
      if (operationAbortControllerRef.current === controller) {
        operationAbortControllerRef.current = null;
        setBusy(false);
        setAnalysisBusy(false);
      }
    }
  }
  async function copyText(text: string) {
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.focus();
    field.select();
    const copied = document.execCommand("copy");
    field.remove();
    if (copied) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
      return;
    }
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { showToast("Clipboard access is unavailable in this browser."); }
  }
  async function uploadGroup(files: File[]) {
    const token = cancelRequestsForDatasetChange();
    setBusy(true);
    try {
      const batch: Dataset[] = [];
      for (const file of files) {
        const { dataset: meta } = await api.upload(file);
        if (datasetRequestIdRef.current !== token) return;
        batch.push(datasetFromMeta({...meta, file_name: file.name}, meta.file_path, file.name, meta.preview_rows ?? []));
      }
      if (!batch.length) return;
      setGroupPaths(batch.map(f => f.filePath || ""));
      setUploadedDatasets(prev => [...batch, ...prev]);
      setDataset(batch[0]); setSearch(""); setSort(null); setInspectResult(null); setApproved(false);
      setMessages([{id:crypto.randomUUID(),role:"assistant",text:"Files loaded. Review the suggested mappings before comparing."}]);
    } finally {
      if (token === datasetRequestIdRef.current) setBusy(false);
    }
  }
  async function uploadFile(file: File) {
    const extension = file.name.split(".").pop()?.toLowerCase();
    if (!extension || !["csv","xlsx","xls"].includes(extension)) { showToast("Unsupported file type. Use .csv, .xlsx, or .xls."); return; }
    const requestId = cancelRequestsForDatasetChange();
    setBusy(true);
    try {
      const up = await api.upload(file);
      if (requestId !== datasetRequestIdRef.current) return;
      if (up.warning) showToast(up.warning);
      const ds = up.dataset;
      const path = ds.file_path || null;
      if (!path) throw new Error("Upload did not return a dataset path.");
      const displayFileName = file.name;
      const previewRecords = Array.isArray(ds.preview_rows) ? ds.preview_rows : [];
      const uploadedColumns = columnsFromMeta(ds, previewRecords);
      const uploadedRows = rowsFromRecords(previewRecords);
      const uploadedDs: Dataset = { id: path, name: displayFileName.replace(/\.[^.]+$/, ""), fileName: displayFileName, filePath: path, rows: Number(ds.rows || 0), data: uploadedRows, columns: uploadedColumns, rawColumns: uploadedColumns, rawData: uploadedRows };
      setFilteredRowCount(0);
      setDataset(uploadedDs);
      setUploadedDatasets((prev) => [uploadedDs, ...prev.filter((d) => d.filePath !== path)]);
      setView("overview"); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setInspectResult(null);
      setSearch(""); setSort(null);
      setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${displayFileName} loaded (${fmt(Number(ds.rows || 0))} rows). Ask for audit/cleaning, KPIs, anomalies, or a chart.` }]);
    } catch (e) {
      if (requestId === datasetRequestIdRef.current) showToast(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      if (requestId === datasetRequestIdRef.current) setBusy(false);
    }
  }
  function inspectRow(index: number) { if (!Number.isSafeInteger(index) || index < 0) return; setOffset(Math.floor(index / MAX_PREVIEW_ROWS) * MAX_PREVIEW_ROWS); index %= MAX_PREVIEW_ROWS; setHighlightedRow(index); setView("grid"); setMobilePane("canvas"); setSearch(""); setSort(null); window.setTimeout(() => document.getElementById(`demo-row-${index}`)?.scrollIntoView({ block: "center", behavior: "smooth" }), 0); }
  function toggleSort(key: string) { setOffset(0); setSort((current) => current?.key === key ? { key, direction: current.direction === "asc" ? "desc" : "asc" } : { key, direction: "asc" }); }
  const proposedScript = (analysis?.executed_script || inspectResult?.proposed_script || "import pandas as pd\n# Run Inspect/Clean to generate a real script for this dataset.");
  const inspectionIssues = Array.isArray(inspectResult?.issues) ? inspectResult.issues.filter(isRecord) : [];
  const approvalSummary = inspectionIssues.length
    ? inspectionIssues.map((issue) => issue.description || issue.title || "").filter(Boolean).join(" ")
    : "Review the inspected profile and run the canonical cleaning pipeline. The original file is preserved and every change is written to the audit log.";
  const auditPayload = {
    dataset: dataset.fileName,
    rows_before: analysis?.cleaning?.rows_before ?? selectedRowCount ?? 0,
    rows_after: analysis?.cleaning?.rows_after ?? selectedRowCount ?? 0,
    rows_dropped: Math.max(0, Number(analysis?.cleaning?.rows_before ?? selectedRowCount ?? 0) - Number(analysis?.cleaning?.rows_after ?? selectedRowCount ?? 0)),
    flag_counts: analysis?.cleaning?.flag_counts ?? {},
    audit_entry_count: analysis?.cleaning?.audit_entry_count ?? auditEntries?.length ?? 0,
    actions: auditEntries ?? [],
  };
  const outlierPayload = activeAnomalies.map((item) => ({ ...item, date: niceDate(item.date) }));
  return <div className="flex h-[100dvh] min-h-[560px] flex-col overflow-hidden bg-[var(--bg)] text-[var(--text)]">
    <header className="z-20 flex h-14 shrink-0 items-center justify-between gap-1 border-b border-[var(--border)] bg-[var(--surface)] px-2 sm:px-5">
      <div className="flex min-w-0 items-center gap-1 sm:gap-3"><Link href="/" aria-label="RowVault home" className="flex shrink-0 items-center gap-2 text-sm font-semibold tracking-tight"><RowVaultMark className="size-7" /><span className="hidden sm:inline">RowVault</span></Link><span className="h-5 w-px shrink-0 bg-[var(--border)]" aria-hidden="true" /><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Dataset: ${displayFileName}`} title={displayFileName} className="flex h-10 w-[128px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 text-[10px] sm:w-[164px] sm:px-3 sm:text-sm xl:w-[220px]"><span className="truncate xl:hidden">{dataset.id === "retail" ? "Retail Ops.csv" : dataset.id === "finance" ? "Finance Expenses" : dataset.id === "saas" ? "SaaS Metrics" : displayName}</span><span className="hidden truncate xl:inline">{displayFileName}</span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Choose dataset" className="absolute left-0 top-full z-40 mt-1 w-56 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 text-[var(--text)] shadow-xl">{[...uploadedDatasets, ...historyFiles.filter(f => !uploadedDatasets.some(d => d.filePath === f.file_path)).map(f => ({id:f.file_path,name:f.name})), ...(availableDatasets || [])].map((item) => <button key={item.id} type="button" role="menuitemradio" aria-checked={dataset.id === item.id} onClick={(event) => { chooseDataset(item.id); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded bg-[var(--surface)] px-2 text-left text-xs text-[var(--text)] hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:bg-[var(--surface-2)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"><span>{String(("fileName" in item && item.fileName) || item.name || "").replace(/^[0-9a-f]{8,}_/i, "")}</span>{dataset.id === item.id && <Check size={13} />}</button>)}<div className="my-1 border-t border-[var(--border)]" /><button type="button" role="menuitem" onClick={(event) => { fileRef.current?.click(); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center gap-2 rounded px-2 text-left text-xs text-[var(--muted)] hover:bg-[var(--surface-2)]"><Paperclip size={13} />Upload File</button></div></details></div>
      <div className="flex shrink-0 items-center gap-0.5 sm:gap-2"><span aria-label="Engine status" title={provider === 'local_ollama' ? 'Local Engine: Ollama (localhost) - No cloud calls' : 'Gemini mode - headers only - 0 raw rows sent'} className="inline-flex size-4 shrink-0 items-center justify-center rounded-full border border-[var(--border)] text-[var(--muted)] xl:h-8 xl:w-auto xl:gap-1.5 xl:px-2"><span className={cn("size-1.5 rounded-full", provider === 'local_ollama' ? "bg-[var(--verified)]" : "bg-[var(--anomaly-amber)]")} /><span className="sr-only xl:not-sr-only">{shortProviderLabel}</span></span>
        <span className="hidden text-[10px] text-[var(--muted)] xl:inline">{provider === 'local_ollama' ? 'Ollama (127.0.0.1)' : 'Reviewed metadata only'}</span><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Model provider: ${providerLabel(provider)}`} title={providerLabel(provider)} className="flex h-10 min-w-[92px] max-w-[190px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 text-[10px] sm:min-w-[120px] sm:text-xs xl:min-w-[150px]"><span className="truncate"><span className="xl:hidden">{shortProviderLabel}</span><span className="hidden xl:inline">{providerLabel(provider)}</span></span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Model provider" className="absolute right-0 top-full z-40 mt-1 w-56 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 text-[var(--text)] shadow-xl">{([{id:'local_ollama',label:'Local - Ollama'},{id:'gemini_headers_only',label:'Gemini - Headers Only'},{id:'enterprise',label:'Enterprise AI'}] as const).map((item) => <button key={item.id} type="button" role="menuitemradio" aria-checked={provider === item.id} disabled={offline || busy} onClick={(event) => { setPending(null); setProvider(item.id); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded bg-[var(--surface)] px-2 text-left text-xs text-[var(--text)] hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:bg-[var(--surface-2)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"><span>{item.label}</span>{provider === item.id && <Check size={13} />}</button>)}</div></details><ThemeButton /><button type="button" disabled={offline} onClick={() => setModalOpen(true)} aria-label="Download App" className="inline-flex h-10 items-center justify-center gap-1 rounded-md bg-[var(--primary)] px-2 text-[10px] font-medium text-on-primary transition-opacity hover:opacity-85 sm:px-3 sm:text-xs"><ArrowDownToLine size={13} /><span className="hidden sm:inline">Download App</span><span className="sm:hidden">Download</span></button></div>
      <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} />
    </header>
    <div className="flex h-12 shrink-0 items-center gap-1 border-b border-[var(--border)] bg-[var(--bg-subtle)] px-3 xl:hidden" role="tablist" aria-label="Workspace panel">{(["assistant", "canvas"] as const).map((pane) => <button key={pane} type="button" role="tab" aria-selected={mobilePane === pane} onClick={() => setMobilePane(pane)} className={cn("relative min-h-10 flex-1 rounded-md px-3 text-sm", mobilePane === pane ? "font-medium text-[var(--text)]" : "text-[var(--muted)]")}>{pane === "assistant" ? "Assistant" : "Canvas"}{mobilePane === pane && <motion.span layoutId="mobile-pane-active" className="absolute inset-x-0 -bottom-[7px] h-0.5 bg-[var(--text)]" />}</button>)}</div>
    <div className="border-b border-[var(--border)] bg-[var(--bg)] px-3 py-3 sm:px-5">
      <section aria-label="Processing location" className="mx-auto max-w-[1600px] px-4 py-2 text-xs text-[var(--muted)]">
        <h1 className="font-semibold text-[var(--text)]">Automated Data Quality, Reconciliation &amp; Audit</h1>
        <div className="flex flex-wrap items-center gap-3 py-1">
          <label className="font-semibold"><input type="checkbox" checked={offline} disabled={busy} onChange={e => {
            const on = e.target.checked;
            try { localStorage.setItem("rowvault.offline", on ? "1" : "0"); } catch { showToast("Offline preference is limited to this tab."); }
            restrictNetwork(on); setOffline(on);
            if (!on && !isLoopback) window.location.reload(); setPending(null); setModalOpen(false);
            if (on) setProvider("local_ollama");
          }} /> Offline Mode</label>
          {offline && <span>{isLoopback ? "AI and external integrations disabled" : "Disconnected. Set NEXT_PUBLIC_API_BASE_URL to a loopback server."}</span>}
          {versions.length > 0 && datasetPath && <>
            <select className="max-w-56 bg-[var(--surface)]" aria-label="Dataset version" disabled={busy} value={analysis?.run || ""}
              onChange={e => void openVersion(datasetPath,e.target.value || null)}>
              <option value="">Original file</option>
              {versions.map((item,i) => <option value={item.version} key={item.version}>v{versions.length-i} · {new Date(item.time*1000).toLocaleString()}</option>)}
            </select>
            {analysis?.run && <button disabled={busy} className="underline" onClick={() => {
              const index = versions.findIndex(item => item.version === analysis.run);
              void openVersion(datasetPath, versions[index+1]?.version ?? null);
            }}>Restore previous version</button>}
          </>}
          {uploadedDatasets.some(d => d.filePath === datasetPath) && <button className="underline" disabled={busy} onClick={async () => {
            if (!window.confirm("Delete this upload and all its derived versions and reports from the backend? This cannot be undone.")) return;
            try {
              await request("/api/datasets/upload", {method:"DELETE",headers:{"Content-Type":"application/json"},body:JSON.stringify({file_path:datasetPath})});
              cancelRequestsForDatasetChange(); setHistoryFiles(prev => prev.filter(f => f.file_path !== datasetPath)); setUploadedDatasets(prev => prev.filter(d => d.filePath !== datasetPath));
              setDataset({id:"",name:"No dataset",fileName:"Select a dataset",columns:[],rows:0,data:[]});
              setMessages([]); setInspectResult(null); setApproved(false); setView("overview"); setRoughPrompt("");
              showToast("Upload and derived reports deleted.");
            } catch (error) { showToast(error instanceof Error ? error.message : "Delete failed."); }
          }}>Delete upload</button>}
        </div>
        <p>Pandas processes files at {api.base}. {isLoopback ? "This is a loopback endpoint. Confirm where the server runs if using a proxy." : "Files are uploaded to a separate server."} Optional AI translates reviewed metadata and questions into validated JSON commands.</p>
      </section>
    </div>
    <div className={cn("grid min-h-0 flex-1 grid-cols-1", canvasExpanded ? "xl:grid-cols-1" : "xl:grid-cols-[minmax(0,38fr)_minmax(0,62fr)]")}>
      <section aria-label="Guided BI assistant" className={cn("min-h-0 flex-col border-[var(--border)] bg-[var(--bg)] xl:flex", mobilePane === "assistant" ? "flex" : "hidden", "xl:border-r", canvasExpanded && "xl:hidden")}>
        <div className="flex min-h-0 flex-1 flex-col"><div className="flex min-w-0 items-center justify-between gap-3 border-b border-[var(--border)] px-5 py-4"><div className="min-w-0"><h1 className="text-sm font-semibold">Data quality assistant</h1><p className="mt-1 truncate text-xs text-[var(--muted)]" title={displayFileName}>Working with {displayName}</p></div><span className="max-w-[42%] shrink-0 truncate text-right font-mono text-[10px] text-[var(--muted)]" title={providerLabel(provider)}>{providerLabel(provider)}</span></div>
          <div className="scroll-thin flex-1 space-y-5 overflow-y-auto px-4 py-5 sm:px-6">{messages.map((message) => <motion.article key={message.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className={cn("max-w-[95%] rounded-md px-4 py-3", message.role === "user" ? "ml-auto bg-[var(--surface-2)]" : "border border-[var(--border)] bg-[var(--surface)]")}><p className="mb-1.5 font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">{message.role === "user" ? "You" : "RowVault"}</p><p className="whitespace-pre-wrap text-sm leading-6">{message.text}</p>{message.meta && <p className="mt-2 font-mono text-[10px] text-[var(--muted)]">{message.meta}</p>}</motion.article>)}
            <AnimatePresence>{approval && <motion.article initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} className="overflow-hidden rounded-md border border-[var(--border-strong)] bg-[var(--surface)]"><div className="p-4 sm:p-5"><div className="flex items-start justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.12em] text-[var(--muted)]">Review before execution</p><h2 className="mt-1 text-sm font-semibold">Standardize values and remove exact duplicates</h2></div><span className="shrink-0 rounded-full border border-[var(--verified)]/20 bg-[var(--verified)]/10 px-2.5 py-1 text-[10px] font-medium text-[var(--verified)]">Original retained</span></div><p className="mt-3 text-xs leading-5 text-[var(--muted)]">{approvalSummary} Your original file remains unchanged.</p><button type="button" onClick={() => setScriptOpen((open) => !open)} aria-expanded={scriptOpen} className="mt-3 inline-flex min-h-10 items-center gap-2 text-xs font-medium text-[var(--muted)] hover:text-[var(--text)]"><ChevronDown size={14} className={cn("transition-transform", scriptOpen && "rotate-180")} />{scriptOpen ? "Hide" : "Review"} local pipeline</button><AnimatePresence>{scriptOpen && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden"><div className="relative mt-2 overflow-hidden rounded-md border border-[var(--border)] bg-[var(--code-surface)]"><button type="button" onClick={() => void copyText(proposedScript)} className="absolute right-2 top-2 inline-flex min-h-10 items-center gap-1.5 rounded border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] text-[var(--muted)] hover:text-[var(--text)]"><Clipboard size={12} />{copied ? "Copied" : "Copy"}</button><pre className="max-h-56 overflow-auto p-3 pr-20 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{highlightPython(proposedScript)}</code></pre></div></motion.div>}</AnimatePresence><div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={() => runApproval(false)} className="inline-flex min-h-10 items-center gap-2 rounded-md bg-[var(--primary)] px-3 text-xs font-medium text-[var(--primary-foreground)]"><Check size={14} />Approve &amp; Run</button><button type="button" onClick={() => runApproval(true)} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium text-[var(--muted)] hover:bg-[var(--surface-2)]">Skip Cleaning</button></div></div></motion.article>}</AnimatePresence>
            {inspectBusy && <div className="flex items-center justify-between rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--muted)]" role="status" aria-live="polite"><span>Inspecting the dataset…</span><button type="button" onClick={stopOperation} className="min-h-8 rounded border border-[var(--border)] px-2 font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Cancel</button></div>}
            {analysisBusy && pipelineStep > 0 && <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4" role="status" aria-live="polite"><div className="flex items-center justify-between gap-3"><p className="text-xs font-medium">{progress || "Processing dataset and preparing reports…"}</p><button type="button" onClick={stopOperation} className="min-h-8 shrink-0 rounded border border-[var(--border)] px-2 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Cancel</button></div><div className="mt-3 grid grid-cols-4 gap-1.5"><progress aria-label="Processing files" className="w-full" /></div></div>}
            {chatBusy && <div className="flex items-center justify-between gap-3 text-xs text-[var(--muted)]" role="status" aria-live="polite"><span>Thinking through the dataset…</span><button type="button" onClick={stopChat} className="min-h-8 rounded border border-[var(--border)] px-2 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]" title="Stop generating" aria-label="Stop generating">Stop</button></div>}</div>
          <div className="border-t border-[var(--border)] bg-[var(--bg)] p-3 sm:p-4"><div className="mb-3 flex gap-2 overflow-x-auto pb-1 scroll-thin">{starters.map((starter) => <button key={starter} type="button" onClick={() => ask(starter)} className="min-h-10 shrink-0 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 text-[11px] text-[var(--muted)] transition hover:border-[var(--border-strong)] hover:text-[var(--text)]">{starter}</button>)}</div><div className="flex items-center gap-2"><form onSubmit={(event) => { event.preventDefault(); ask(input); }} className="flex min-w-0 flex-1 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 focus-within:border-[var(--text)]"><label className="flex size-10 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--muted)] hover:bg-[var(--surface-2)]" aria-label="Upload CSV, XLSX, or XLS"><Paperclip size={16} /><input type="file" accept=".csv,.xlsx,.xls" className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} /></label><input ref={chatInputRef} aria-label="Ask RowVault about this dataset" value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); ask(input); } }} placeholder="Ask about the data…" className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-[var(--muted-2)]" />{chatBusy ? <button type="button" onClick={stopChat} title="Stop generating" aria-label="Stop generating" className="flex size-10 shrink-0 items-center justify-center rounded border border-[var(--border)] text-[var(--text)] hover:bg-[var(--surface-2)]"><Square size={14} fill="currentColor" /></button> : <button type="submit" disabled={!input.trim() || busy} aria-label="Send message" className="flex size-10 shrink-0 items-center justify-center rounded bg-[var(--primary)] text-[var(--primary-foreground)] disabled:opacity-45"><Send size={15} /></button>}</form><button ref={promptTriggerRef} type="button" onClick={() => setPromptHelperOpen(true)} className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] font-medium text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] sm:px-3 sm:text-xs"><FileText size={14} aria-hidden="true" />Prompt Helper</button></div><p className="mt-2 px-1 text-[10px] text-[var(--muted-2)]">CSV, XLSX, XLS · Enter to send</p></div>
        </div>
      </section>
      <section aria-label="Live visual canvas" className={cn("min-h-0 flex-col bg-[var(--bg-subtle)] xl:flex", mobilePane === "canvas" ? "flex" : "hidden")}>
        <div className="scroll-thin flex h-12 shrink-0 items-center gap-1 overflow-x-auto border-b border-[var(--border)] bg-[var(--surface)] px-3 sm:px-5" role="tablist" aria-label="Canvas views">{views.map(({ id, label }) => <button key={id} type="button" role="tab" aria-selected={view === id} onClick={() => setView(id)} className={cn("relative flex h-full shrink-0 items-center px-3 text-xs transition", view === id ? "font-medium text-[var(--text)]" : "text-[var(--muted)] hover:text-[var(--text)]")}>{label}{view === id && <motion.span layoutId="canvas-tab-active" className="absolute inset-x-3 bottom-0 h-0.5 bg-[var(--text)]" transition={{ type: "spring", stiffness: 340, damping: 30 }} />}</button>)}</div>
        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-4 sm:p-6 lg:p-7"><div className="mx-auto max-w-[1100px] space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">Data quality dashboard</p><h2 className="mt-1 text-xl font-semibold tracking-tight">{displayFileName}</h2></div><button type="button" onClick={() => setCanvasExpanded((expanded) => !expanded)} aria-pressed={canvasExpanded} className="hidden min-h-10 items-center gap-2 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface)] xl:inline-flex">{canvasExpanded ? "Restore assistant" : "Expand canvas"}<ArrowRight size={14} /></button></div>
          {rawColumns.length ? <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="border-b border-[var(--border)] px-4 py-3"><h3 className="text-sm font-semibold">Imported file preview</h3><p className="mt-1 text-xs text-[var(--muted)]">{rawColumns.length} original headers · first {Math.min(5, rawPreviewRows.length)} of {fmt(analysis?.cleaning?.rows_before ?? dataset.rows)} source rows</p></div><div className="overflow-x-auto"><table className="w-full min-w-max border-collapse text-left text-xs"><thead><tr>{rawColumns.map((column) => <th key={column} className="border-b border-[var(--border)] px-3 py-2 font-mono font-medium text-[var(--muted)]">{column}</th>)}</tr></thead><tbody>{rawPreviewRows.map((row, index) => <tr key={index} className="border-b border-[var(--border)] last:border-0">{rawColumns.map((column) => <td key={column} className="whitespace-nowrap px-3 py-2">{formatGridValue(cellValue(row, column))}</td>)}</tr>)}</tbody></table></div></section> : null}
          <div className={cn("grid grid-cols-2 gap-2", kpiCards.length > 3 ? "xl:grid-cols-4" : "xl:grid-cols-3")}>{kpiCards.map((item) => <article key={item.label} className="min-w-0 rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 sm:p-4"><p className="font-mono text-[9px] tracking-[.12em] text-[var(--muted)] sm:text-[10px]">{item.label}</p><p className="mt-2 text-xl font-semibold tabular-nums sm:text-2xl">{item.display}</p><p className="mt-1 truncate text-[10px] text-[var(--muted)] sm:text-xs" title={item.note}>{item.note}</p></article>)}</div>
          <AnimatePresence mode="wait"><motion.div key={view} initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.16 }}>
            <WidgetBoundary key={activePath || "empty"}>
            {view === "reconcile" && !(offline && !isLoopback) && <Workflows identity={identity} key={dataset.filePath + String(offline)}
              upload={uploadGroup} sources={groupPaths.length ? uploadedDatasets.filter(f => groupPaths.includes(f.filePath || "")) : uploadedDatasets.length ? uploadedDatasets : dataset.filePath ? [dataset] : []} />}
            {view === "overview" && <div className="space-y-4">
              <div className="flex flex-wrap gap-3 text-xs">
                <span>{uploadedDatasets.length || (datasetPath ? 1 : 0)} files available</span>
                <span>{analysis?.cleaning ? "Audit ready" : "Awaiting audit"}</span>
                {analysis?.cleaning && <><span>{auditPayload.flag_counts.DUPLICATE_ROW ?? 0} duplicate flags</span>
                <span>{(auditPayload.flag_counts.MISSING_VALUE ?? 0) + (auditPayload.flag_counts.MISSING_NUMERIC ?? 0)} missing values handled</span>
                <span>{activeAnomalies.length} anomalies</span></>}
                <button className="underline" onClick={() => setView("reconcile")}>Compare files and view discrepancies</button>
              </div>{chatAnswer && <WidgetBoundary><p className="whitespace-pre-wrap break-words p-4 text-sm">{chatAnswer}</p>{chatResult != null && <button className="rounded border p-2 text-xs" onClick={() => {
                if (isRecord(chatResult) && typeof chatResult.run === "string") {
                  if (!offline || isLoopback) window.location.assign(api.base+"/api/runs/"+chatResult.run+"/audit.json");
                } else downloadFile("query-audit.json", JSON.stringify(chatResult, null, 2), "application/json");
              }}>Export plan, results and audit</button>}{chatChart && <DynamicChart chart={chatChart} />}</WidgetBoundary>}{!analysis ? chatAnswer ? null : <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-6"><h3 className="text-sm font-semibold">Ready for questions</h3><p className="mt-1 text-xs leading-5 text-[var(--muted)]">Ask about {displayFileName} now or choose Clean All Data for a local audit.</p></div> : Object.keys(analysis.charts || {}).length ? <div className="grid gap-4 xl:grid-cols-2">{Object.entries(analysis.charts || {}).map(([key, chart]) => <WidgetBoundary key={key}><DynamicChart chart={chart} /></WidgetBoundary>)}</div> : <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-6"><h3 className="text-sm font-semibold">No chartable numeric metrics</h3><p className="mt-1 text-xs leading-5 text-[var(--muted)]">The cleaned dataset has no numeric columns suitable for a trend, breakdown, or distribution chart. KPI, audit, and grid views are still available.</p></div>}</div>}
            {view === "audit" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Data Audit" title="A transparent change log" note={analysis?.cleaning ? `${fmt(auditEntries.length)} shown of ${fmt(auditPayload.audit_entry_count)} recorded actions · ${fmt(auditPayload.rows_before)} rows before → ${fmt(auditPayload.rows_after)} rows after` : "Run cleaning and analysis to read the backend audit log."}><ModeToggle mode={rawAudit ? "json" : "cards"} onChange={(mode) => setRawAudit(mode === "json")} /></SectionTitle>{analysis?.cleaning && <div className="grid gap-2 text-xs sm:grid-cols-3">
                <p>Rows removed · {auditPayload.rows_dropped}</p>
                <p>Duplicate flags · {auditPayload.flag_counts.DUPLICATE_ROW ?? 0}</p>
                <p>Missing values filled · {(auditPayload.flag_counts.MISSING_NUMERIC ?? 0) + (auditPayload.flag_counts.MISSING_VALUE ?? 0)}</p>
                <p>Outlier flags · {auditPayload.flag_counts.OUTLIER_VALUE ?? 0}</p>
                <p>Completeness · {analysis.cleaning.completeness_before_pct}% → {analysis.cleaning.completeness_after_pct}%</p>
              </div>}{rawAudit ? <JsonViewer value={auditPayload} onCopy={() => void copyText(JSON.stringify(auditPayload, null, 2))} copied={copied} /> : !analysis ? <p className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4 text-xs text-[var(--muted)]">No audit entries yet. Approve and run the cleaning pipeline to populate the real row-level audit log.</p> : <div className="space-y-3">{auditEntries.length ? auditEntries.map((item, index) => <article key={`${item.row_number ?? index}-${item.column ?? ""}-${index}`} className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div className="min-w-0"><h3 className="text-sm font-medium">{item.action || item.issue || "transform"}</h3><p className="mt-1 text-xs text-[var(--muted)]"><span className="font-mono">row {item.row_number ?? "?"}</span>{item.column ? <> · <span className="font-mono">{item.column}</span></> : null}{item.issue_flag ? ` · ${item.issue_flag}` : ""}</p><p className="mt-1 break-words text-[11px] text-[var(--muted)]">{String(item.original_value ?? item.before ?? "")} → {String(item.new_value ?? item.after ?? "")}</p></div><div className="flex shrink-0 items-center gap-2"><span className="rounded-full bg-[var(--verified)]/10 px-2.5 py-1 text-xs font-medium text-[var(--verified)]">{item.issue_flag || "CLEAN"}</span><span className="font-mono text-[10px] text-[var(--muted)]">Original retained</span></div></article>) : <p className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4 text-xs text-[var(--muted)]">The audit log contains no cell-level changes for this run.</p>}</div>}</section>}
            {view === "anomalies" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Anomaly Review" title="Signals worth a second look" note={analysis ? `${fmt(activeAnomalies.length)} flagged statistical signals from the cleaned dataset.` : "Run cleaning and analysis to detect anomalies in the active dataset."}><ModeToggle mode={showAnomalyJson ? "json" : "cards"} onChange={(mode) => setShowAnomalyJson(mode === "json")} /></SectionTitle>{showAnomalyJson ? <JsonViewer value={outlierPayload} onCopy={() => void copyText(JSON.stringify(outlierPayload, null, 2))} copied={copied} /> : !analysis ? <p className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4 text-xs text-[var(--muted)]">No anomaly scan has run yet. Approve and run cleaning to calculate z-score and IQR flags on your real data.</p> : activeAnomalies.length ? <div className="grid gap-3 xl:grid-cols-2">{activeAnomalies.map((item, index) => <WidgetBoundary key={`${String(item.date ?? index)}-${String(item.metric ?? index)}-${index}`} ><InsightCard item={item} onInspect={inspectRow} /></WidgetBoundary>)}</div> : <p className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4 text-xs text-[var(--muted)]">No statistical anomalies were detected in this dataset.</p>}</section>}
            {view === "grid" && <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-col gap-3 border-b border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div><p className="font-mono text-[10px] uppercase tracking-[.13em] text-[var(--muted)]">Data Grid</p><h2 className="mt-1 text-sm font-semibold">{analysis ? "Cleaned records" : "Source records"} <span className="font-normal text-[var(--muted)]">· {fmt(gridTotal)} rows · {fmt(dataset.columns.length)} columns</span></h2></div><input aria-label="Search rows" value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} placeholder="Search rows…" className="h-10 w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 text-xs sm:max-w-64" /></div><div className="overflow-x-auto"><table className="w-full min-w-max border-collapse text-left"><thead><tr>{dataset.columns.map((column) => <th key={column} className="border-b border-[var(--border)] px-4 py-3 align-top"><button type="button" onClick={() => toggleSort(column)} className="flex min-h-10 items-center gap-1 font-mono text-[10px] font-medium text-[var(--text)]">{column}{sort?.key === column ? sort.direction === "asc" ? " ↑" : " ↓" : null}</button></th>)}</tr></thead><tbody>{visibleRows.length ? visibleRows.map((row, index) => { const rowChanged = Boolean(approved && row.source && dataset.columns.some((column) => formatGridValue(row.source?.[column]) !== formatGridValue(cellValue(row, column)))); return <tr key={`${String(cellValue(row, dataset.columns[0] ?? "") ?? index)}-${index}`} id={`demo-row-${index}`} className={cn("border-b border-[var(--border)] last:border-0 transition-colors duration-700 hover:bg-[var(--bg-subtle)]", rowChanged && "bg-[var(--verified)]/5", index === highlightedRow && "bg-[var(--anomaly-amber-soft)]")}>{dataset.columns.map((column) => { const value = cellValue(row, column); const original = row.source?.[column]; const changed = Boolean(approved && row.source && formatGridValue(original) !== formatGridValue(value)); return <td key={column} title={changed ? `Before: ${formatGridValue(original)} · After: ${formatGridValue(value)}` : undefined} className={cn("whitespace-nowrap px-4 py-3 text-xs", typeof value === "number" && "font-mono tabular-nums", changed && "bg-[var(--verified)]/10")}>{formatGridValue(value)}</td>; })}</tr>; }) : <tr><td colSpan={Math.max(1, dataset.columns.length)} className="px-4 py-8 text-center text-xs text-[var(--muted)]">No rows match the current search.</td></tr>}</tbody></table></div><p className="border-t border-[var(--border)] px-4 py-3 text-[10px] text-[var(--muted)]">Page {1 + Math.floor(offset / MAX_PREVIEW_ROWS)} · <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - MAX_PREVIEW_ROWS))}>Previous</button> · <button disabled={offset + MAX_PREVIEW_ROWS >= gridTotal} onClick={() => setOffset(offset + MAX_PREVIEW_ROWS)}>Next</button> · Showing {fmt(visibleRows.length)} of {fmt(gridTotal)} rows · searchable and sortable · {analysis ? "cleaned values" : "source values"}</p></section>}
            {view === "outputs" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5">{exporting && <p role="status">Preparing download…</p>}<SectionTitle eyebrow="Outputs" title="Take your analysis with you" note={analysis?.cleaned?.file_path && !analysis.skipped_cleaning ? "Exports use this cleaning run." : "Clean dataset to export cleaned version, or download original."} /><div className="grid gap-3 sm:grid-cols-2">{[{ name: "Dataset - CSV", description: "Normalized rows for spreadsheets", kind: "csv" as const }, { name: "Dataset - JSON", description: "Structured records with source fields", kind: "json" as const }, { name: "Audit Log", description: "Actions and row preservation details", kind: "audit" as const }, { name: "Executive Report", description: "Markdown formatted for Obsidian", kind: "report" as const }, { name: "Reproducible Pipeline", description: "Python / Pandas starter script", kind: "pipeline" as const }, { name: "Dataset - XLSX", description: "Excel workbook ready for sharing", kind: "xlsx" as const }].map((item) => <article key={item.kind} className="flex items-center justify-between gap-3 rounded-md border border-[var(--border)] p-4"><div className="flex min-w-0 items-center gap-3"><span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-[var(--surface-2)]"><FileSpreadsheet size={15} /></span><div className="min-w-0"><h3 className="text-sm font-medium">{item.name}</h3><p className="mt-1 text-xs text-[var(--muted)]">{item.description}</p></div></div><button type="button" disabled={exporting || (item.kind === "report" && !approved)} onClick={() => {
                setExporting(true);
                void exportFile(item.kind).catch((err) => showToast(err instanceof Error ? err.message : "Export failed.")).finally(() => setExporting(false));
              }} aria-label={`Download ${item.name}`} className="flex size-10 shrink-0 items-center justify-center rounded-md border border-[var(--border)] hover:bg-[var(--surface-2)] disabled:cursor-not-allowed disabled:opacity-40"><ArrowDownToLine size={15} /></button></article>)}</div><div className="flex flex-wrap gap-2"><button type="button" disabled={offline} onClick={() => void saveToObsidian()} className="min-h-10 rounded-md border border-[var(--border)] px-4 text-xs font-medium hover:bg-[var(--surface-2)]">Save to Obsidian</button>
              <button className="rounded border px-3 text-xs" onClick={async () => {
                try {
                  if (!datasetPath || (offline && !isLoopback)) throw new Error("Select a local file first.");
                  const res = await fetch(api.base + "/api/datasets/original", {method:"POST",redirect:"error", headers:{"Content-Type":"application/json"}, body:JSON.stringify({file_path:datasetPath})});
                  if (!res.ok) throw new Error("Original file is unavailable.");
                  downloadFile(displayFileName, await res.blob());
                } catch (e) { showToast(e instanceof Error ? e.message : "Download failed."); }
              }}>Download original</button></div></section>}
            {view === "privacy" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5">
              <SectionTitle eyebrow="Data Sent to Gemini" title="Transparency panel" note="Inspect the exact outbound payload for every cloud request. API keys/auth headers are never shown." />
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                {[
                  { label: "ACTIVE MODE", value: providerLabel(selectedAudit?.provider_used, selectedAudit?.context_mode) },
                  { label: "RAW ROWS SENT", value: String(selectedAudit?.raw_rows_sent ?? 0) },
                  { label: "MODEL", value: selectedAudit?.model_used || (provider === "local_ollama" ? "ollama/local" : "not used yet") },
                  { label: "PAYLOAD BYTES", value: String(selectedAudit?.payload_bytes ?? 0) },
                  { label: "PRIVACY GUARD", value: selectedAudit ? (selectedAudit.privacy_guard_passed ? "Passed" : "Blocked") : "No cloud call yet" },
                ].map((item) => <article key={item.label} className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-3"><p className="font-mono text-[9px] tracking-[.12em] text-[var(--muted)]">{item.label}</p><p className="mt-2 text-sm font-semibold break-words">{item.value}</p></article>)}
              </div>
              <div className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] px-3 py-2 text-xs text-[var(--muted)]">
                {selectedAudit ? <>Last request: <span className="font-mono">{selectedAudit.timestamp}</span> · Request ID: <span className="font-mono">{selectedAudit.request_id}</span></> : <>No data has been sent to Gemini yet. Local Ollama turns stay on <span className="font-mono">127.0.0.1</span>.</>}
              </div>
              <div className="grid gap-4 xl:grid-cols-2">
                <article className="rounded-md border border-[var(--border)] p-4">
                  <h3 className="text-sm font-semibold">Sent to Gemini</h3>
                  <p className="mt-1 text-xs text-[var(--muted)]">Only the exact fields below can leave your machine in cloud mode.</p>
                  <div className="mt-3 space-y-3 text-xs">
                    <div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">Column names</p><div className="mt-1 flex flex-wrap gap-1">{(selectedAudit?.column_names_sent || []).length ? (selectedAudit?.column_names_sent || []).map((c) => <span key={c} className="rounded bg-[var(--surface-2)] px-2 py-1 font-mono text-[10px]">{c}</span>) : <span className="text-[var(--muted)]">None (local-only turn or no cloud request yet).</span>}</div></div>
                    <div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">Sent fields</p><p className="mt-1 font-mono text-[11px]">{(selectedAudit?.sent_fields || []).join(", ") || "None"}</p></div>
                  </div>
                </article>
                <article className="rounded-md border border-[var(--border)] p-4">
                  <h3 className="text-sm font-semibold">Kept strictly local</h3>
                  <p className="mt-1 text-xs text-[var(--muted)]">These stay on the configured backend.</p>
                  <ul className="mt-3 space-y-1.5 text-xs text-[var(--muted)]">
                    {(selectedAudit?.kept_local_items || ["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"]).map((item) => <li key={item} className="flex items-center gap-2"><span className="size-1.5 rounded-full bg-[var(--verified)]" /><span className="font-mono">{item}</span></li>)}
                  </ul>
                  <div className="mt-4 rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-3 text-[11px] text-[var(--muted)]">Local Ollama mode uses <span className="font-mono">127.0.0.1</span> only. Gemini mode uses only sends schema metadata and your current question. Keep sensitive details out of prompts and headers.</div>
                </article>
              </div>
              <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
                <article className="rounded-md border border-[var(--border)] p-4">
                  <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">Session history</h3><span className="font-mono text-[10px] text-[var(--muted)]">{privacyHistory.length} turn(s)</span></div>
                  <div className="mt-3 space-y-2 max-h-72 overflow-auto scroll-thin">
                    {privacyHistory.length ? privacyHistory.map((audit) => <button key={audit.request_id} type="button" onClick={() => setSelectedAuditId(audit.request_id)} className={cn("w-full rounded-md border px-3 py-2 text-left", selectedAuditId === audit.request_id ? "border-[var(--border-strong)] bg-[var(--surface-2)]" : "border-[var(--border)] bg-[var(--bg)] hover:bg-[var(--surface-2)]")}><div className="flex items-center justify-between gap-2"><span className="text-xs font-medium">{providerLabel(audit.provider_used, audit.context_mode)}</span><span className="font-mono text-[10px] text-[var(--muted)]">{audit.payload_bytes ?? 0} B</span></div><p className="mt-1 font-mono text-[10px] text-[var(--muted)]">{audit.timestamp}</p><p className="mt-1 text-[10px] text-[var(--muted)]">raw_rows_sent={audit.raw_rows_sent} · guard={audit.privacy_guard_passed ? "passed" : "blocked"}</p></button>) : <p className="text-xs text-[var(--muted)]">No Gemini/local audit entries yet. Run a chat turn to populate this log.</p>}
                  </div>
                </article>
                <article className="rounded-md border border-[var(--border)] p-4">
                  <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">Exact outbound JSON</h3><button type="button" onClick={() => void copyText(JSON.stringify(selectedAudit?.exact_outbound_payload ?? { note: "No cloud payload sent yet." }, null, 2))} className="inline-flex min-h-9 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-[10px] text-[var(--muted)] hover:bg-[var(--surface-2)]"><Clipboard size={12} />Copy JSON</button></div>
                  <p className="text-xs">Request body including model and messages. Authentication headers excluded.</p>
                  <pre className="mt-3 max-h-72 overflow-auto rounded-md border border-[var(--border)] bg-[var(--code-surface)] p-3 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{JSON.stringify(selectedAudit?.exact_outbound_payload ?? { note: "No cloud payload sent yet. Local Ollama turns do not send data to Gemini." }, null, 2)}</code></pre>
                </article>
              </div>
            </section>}
            </WidgetBoundary>
          </motion.div></AnimatePresence>
        </div></div>
      </section>
    </div>
    {pending && <div role="dialog" aria-modal="true" aria-label="Review AI request" className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-auto rounded-lg bg-[var(--surface)] p-5">
        <h2 className="font-semibold">Review before sending to {providerLabel(provider)}</h2>
        <p className="my-3 text-sm">Check the question and headers for sensitive information. Cancel to keep this request private.</p>
        <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify(pending.body, null, 2)}</pre>
        <div className="mt-4 flex gap-4"><button onClick={() => setPending(null)}>Cancel</button>
        <button className="rounded border px-4 py-2" onClick={() => { setPending(null); void ask(pending.question, pending.approval); }}>Approve and send</button></div>
      </div>
    </div>}
    <dialog
      ref={promptDialogRef}
      aria-labelledby="prompt-helper-title"
      onCancel={(event) => { event.preventDefault(); setPromptHelperOpen(false); }}
      onClose={() => {
        setPromptHelperOpen(false);
        if (focusChatAfterCloseRef.current) {
          focusChatAfterCloseRef.current = false;
          window.requestAnimationFrame(() => chatInputRef.current?.focus());
        } else {
          promptTriggerRef.current?.focus();
        }
      }}
      onClick={(event) => { if (event.target === event.currentTarget) setPromptHelperOpen(false); }}
      className="fixed inset-0 m-auto max-h-[90dvh] w-[calc(100%-1.5rem)] max-w-xl overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-[var(--text)] shadow-2xl backdrop:bg-black/40 sm:p-7"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">RowVault · Prompt Helper</p>
          <h2 id="prompt-helper-title" className="mt-2 text-xl font-semibold tracking-tight">Give your analysis a clear brief.</h2>
          <p className="mt-2 text-sm leading-6 text-[var(--muted)]">Turn a rough request into a structured BI prompt for {dataset.fileName}.</p>
        </div>
        <button type="button" onClick={() => setPromptHelperOpen(false)} aria-label="Close Prompt Helper" className="flex size-11 shrink-0 items-center justify-center rounded-md text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)]">
          <X size={17} />
        </button>
      </div>
      <form onSubmit={(event) => void generateStructuredPrompt(event)} className="mt-6">
        <label htmlFor="prompt-helper-request" className="mb-2 block text-xs font-medium">What would you like to analyze?</label>
        <textarea
          ref={promptInputRef}
          id="prompt-helper-request"
          value={roughPrompt}
          onChange={(event) => { setRoughPrompt(event.target.value); setGeneratedPrompt(""); setPromptCopied(false); }}
          maxLength={2000}
          rows={4}
          placeholder="For example: clean my sales excel and show monthly revenue trends"
          className="min-h-28 w-full resize-y rounded-md border border-[var(--border-strong)] bg-[var(--bg)] p-3 text-sm leading-6 placeholder:text-[var(--muted-2)]"
        />
        <p className="mt-1 text-right text-[10px] text-[var(--muted-2)]">{roughPrompt.length}/2,000</p>
        <button type="submit" disabled={!roughPrompt.trim() || generatingPrompt} className="mt-3 inline-flex min-h-11 items-center justify-center gap-2 rounded-md bg-[var(--primary)] px-4 text-xs font-medium text-[var(--primary-foreground)] transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50">
          <FileText size={14} aria-hidden="true" />{generatingPrompt ? "Structuring request…" : "Generate Structured Prompt"}
        </button>
      </form>
      {generatedPrompt && <section aria-label="Generated prompt" className="mt-5">
        <h3 className="mb-2 text-xs font-medium">Structured prompt</h3>
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-[var(--border)] bg-[var(--code-surface)] p-4 font-mono text-xs leading-6 text-[var(--code-text)]">{generatedPrompt}</pre>
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <button type="button" onClick={() => void copyGeneratedPrompt()} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-md border border-[var(--border)] px-4 text-xs font-medium transition hover:bg-[var(--surface-2)]">
            <Clipboard size={14} aria-hidden="true" />{promptCopied ? "Copied" : "Copy"}
          </button>
          <button type="button" onClick={useGeneratedPrompt} className="inline-flex min-h-11 items-center justify-center rounded-md bg-[var(--primary)] px-4 text-xs font-medium text-[var(--primary-foreground)] transition-opacity hover:opacity-85">Use Prompt</button>
        </div>
      </section>}
    </dialog>
    <AnimatePresence>{toast && <motion.div role="status" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 8 }} className="fixed bottom-4 right-4 z-40 max-w-[calc(100vw-2rem)] rounded-md border border-[var(--border)] bg-[var(--surface)] px-4 py-2.5 text-xs shadow-lg">{toast}</motion.div>}{modalOpen && <AccessModal onClose={() => setModalOpen(false)} />}</AnimatePresence>
  </div>;
}
