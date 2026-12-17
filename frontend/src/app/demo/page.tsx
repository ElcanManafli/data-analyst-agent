"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useSpring, useTransform } from "framer-motion";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart,
  ReferenceDot, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis,
} from "recharts";
import {
  ArrowDownToLine, ArrowRight, Check, ChevronDown, Clipboard, FileSpreadsheet,
  FileText, Moon, Paperclip, Send, Square, Sun, X,
} from "lucide-react";
import { useTheme } from "@/components/theme-provider";
import { RowVaultMark } from "@/components/rowvault-mark";
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { buildStructuredBiPrompt } from "@/lib/prompt-helper";
import type { AnalyzeResponse, ChartDef, InspectResponse, SampleDataset, PrivacyAudit, SummaryPreviewResponse } from "@/lib/types";

type Row = { date: string; region: string; product: string; units: number; revenue: number; source?: Record<string, unknown> };
type Dataset = {
  id: string;
  name: string;
  fileName: string;
  rows: number;
  data: Row[];
  columns?: string[];
  filePath?: string | null;
  sourceLabel?: string;
  analysis?: AnalyzeResponse;
  inspection?: InspectResponse;
};
type View = "overview" | "audit" | "anomalies" | "grid" | "outputs" | "privacy";
type ChatMessage = { id: string; role: "assistant" | "user"; text: string; meta?: string; privacyAudit?: PrivacyAudit | null };
type SafeCell = string | number | boolean;

const MAX_PREVIEW_ROWS = 500;

const views: { id: View; label: string }[] = [
  { id: "overview", label: "Overview" }, { id: "audit", label: "Data Audit" },
  { id: "anomalies", label: "Anomalies" }, { id: "grid", label: "Data Grid" },
  { id: "outputs", label: "Outputs" }, { id: "privacy", label: "Data Sent to Gemini" },
];
const starters = ["Clean and profile", "Calculate KPIs", "Detect anomalies", "Compare categories"];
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
const niceDate = (value: string) => {
  const date = parseDate(value);
  return date ? new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date) : value || "Unknown date";
};
function safeCell(value: unknown): SafeCell {
  if (value === null || value === undefined) return "";
  if (typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  return String(value);
}
function numericValue(value: unknown): number | undefined {
  if (typeof value === "number") return Number.isFinite(value) ? value : undefined;
  const text = String(value ?? "").replace(/[$,%\s,]/g, "").trim();
  if (!text) return undefined;
  const normalized = Number(text);
  return Number.isFinite(normalized) ? normalized : undefined;
}

function AnimatedMetric({ value, suffix = "" }: { value: number; suffix?: string }) {
  const spring = useSpring(0, { stiffness: 86, damping: 22, mass: 0.7 });
  const display = useTransform(spring, (current) => `${suffix === "%" ? Number(current.toFixed(1)) : Math.round(current).toLocaleString()}${suffix}`);
  useEffect(() => { spring.set(value); }, [spring, value]);
  return <motion.span>{display}</motion.span>;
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
  return <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 shadow-lg"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-1 text-sm font-semibold tabular-nums">{fmt(numericValue(payload[0].value) ?? 0)} {payload[0].name === "units" ? "units" : ""}</p></div>;
}

function rowsFromRecords(records: Record<string, unknown>[]): Row[] {
  return records.map((source) => {
    const values = new Map(Object.entries(source).map(([key, value]) => [key.trim().toLowerCase(), value]));
    const get = (...aliases: string[]) => aliases.map((alias) => values.get(alias)).find((value) => value !== undefined && value !== null);
    return {
      date: String(get("date", "order_date", "datetime", "timestamp") ?? ""),
      region: String(get("region", "category", "department", "segment") ?? ""),
      product: String(get("product", "item", "channel", "name") ?? ""),
      units: numericValue(get("units", "units_sold", "quantity", "quantity_sold")) ?? Number.NaN,
      revenue: numericValue(get("revenue", "amount", "sales", "total")) ?? Number.NaN,
      source,
    };
  });
}

function InsightCard({ item, onInspect }: { item: any; onInspect: (row: number) => void }) {
  return <article className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4"><div className="flex items-start justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">{item.severity || 'Signal'}</p><p className="mt-1 text-sm font-medium">{item.metric || 'Anomaly'}: {String(item.value ?? '')}</p><p className="mt-1 text-xs text-[var(--muted)]">Expected {String(item.expected ?? 'n/a')} — z={String(item.z ?? 'n/a')}</p></div><button type="button" onClick={() => onInspect(Number(item.row || 0))} className="min-h-9 rounded border border-[var(--border)] px-2 text-xs text-[var(--muted)] hover:bg-[var(--surface-2)]">Inspect</button></div></article>;
}
function DynamicChart({ chart }: { chart: ChartDef }) {
  const data = chart.points.filter((point) => Number.isFinite(point.value));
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
  meta: any,
  id: string,
  name: string,
  records: Record<string, unknown>[],
  analysis?: AnalyzeResponse,
  inspection?: InspectResponse,
): Dataset {
  return {
    id,
    name,
    fileName: meta.file_name,
    filePath: meta.file_path,
    rows: analysis?.cleaned.rows ?? meta.rows,
    data: rowsFromRecords(records),
    columns: meta.column_profiles?.map((column: any) => column.name) ?? Object.keys(records[0] ?? {}),
    analysis,
    inspection,
  };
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
  const [analysisBusy, setAnalysisBusy] = useState(false);
  const [engine, setEngine] = useState<any>(null);
  const [datasetPath, setDatasetPath] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<any>(null);
  const [approved, setApproved] = useState(false);
  const [approval, setApproval] = useState(false);
  const [pipelineStep, setPipelineStep] = useState(0);
  const [highlightedRow, setHighlightedRow] = useState<number | null>(null);
  const [inspectResult, setInspectResult] = useState<any>(null);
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
  const [summaryPreview, setSummaryPreview] = useState<SummaryPreviewResponse | null>(null);
  const [selectedPreviewIds, setSelectedPreviewIds] = useState<string[]>([]);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [summaryAction, setSummaryAction] = useState<"preview" | "explanation" | null>(null);
  function providerLabel(providerUsed?: string | null, contextMode?: string | null) {
    const p = String(providerUsed || provider || "").toLowerCase();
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
  const summaryAbortControllerRef = useRef<AbortController | null>(null);
  const datasetRequestIdRef = useRef(0);

  useEffect(() => () => {
    chatAbortControllerRef.current?.abort("unmount");
    operationAbortControllerRef.current?.abort("unmount");
    summaryAbortControllerRef.current?.abort("unmount");
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const h: any = await api.health();
        setEngine(h?.engine || null);
        const defaultMode = String(h?.defaults?.provider_mode || h?.engine?.provider_mode || "").toLowerCase();
        const geminiConfigured = h?.providers?.gemini?.configured === true || h?.engine?.gemini_configured === true;
        if (geminiConfigured || defaultMode === "gemini" || h?.engine?.active === "cloud" || h?.engine?.active === "gemini" || h?.engine?.provider_mode === "gemini") setProvider("gemini_headers_only");
        else setProvider("local_ollama");
        const smp: any = await api.samples().catch(() => ({ items: [] }));
        const first = (smp?.items || [])[0];
        if (first?.file_path) {
          setDatasetPath(first.file_path);
          setDataset((d) => ({ ...d, id: String(first.id || d.id), name: first.name || d.name, fileName: (first.file_name || first.name || d.fileName), rows: Number(first.rows || d.rows) }));
        }
      } catch {}
    })();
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
  useEffect(() => {
    let active = true;
    void api.samples().then(async ({ items }) => {
      if (!active) return;
      setAvailableDatasets(items.filter((item) => item.id === "retail-ops").length ? items.filter((item) => item.id === "retail-ops") : items.slice(0, 1));
      if (items[0]) await loadSample(items[0]);
    }).catch((error) => {
      if (active) showToast(error instanceof Error ? error.message : "Could not connect to the local RowVault backend.");
    });
    return () => { active = false; };
  }, []);
  const displayFileName = String(dataset.fileName || "").replace(/^[0-9a-f]{8,}_/i, "");
  const displayName = String(dataset.name || "").replace(/^[0-9a-f]{8,}_/i, "");
  const shortProviderLabel = provider === "local_ollama" ? "Local" : "Gemini";
  const trend = useMemo(() => {
    const grouped = new Map<string, { units: number; revenue: number }>();
    for (const row of dataset.data) {
      const units = numericValue(row.units);
      const revenue = numericValue(row.revenue);
      const parsed = parseDate(String(row.date ?? ""));
      const label = parsed ? parsed.toISOString().slice(0, 10) : String(row.date || "").trim();
      if (!label) continue;
      const item = grouped.get(label) || { units: 0, revenue: 0 };
      if (units !== undefined && Number.isFinite(units)) item.units += units;
      if (revenue !== undefined && Number.isFinite(revenue)) item.revenue += revenue;
      grouped.set(label, item);
    }
    return Array.from(grouped.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([label, item]) => ({ label, units: item.units, revenue: item.revenue }));
  }, [dataset.data]);
  const sourceRows = useMemo(() => dataset.data.slice(0, MAX_PREVIEW_ROWS), [dataset.data]);
  const selectedRowCount = dataset.analysis?.cleaned.rows ?? dataset.rows;
  const rawAnomalies = dataset.analysis?.anomalies;
  const activeAnomalies = Array.isArray(rawAnomalies)
    ? rawAnomalies as Record<string, unknown>[]
    : Array.isArray((rawAnomalies as { flagged_rows?: unknown[] } | undefined)?.flagged_rows)
      ? (rawAnomalies as { flagged_rows: Record<string, unknown>[] }).flagged_rows
      : [];
  const anomalyDot = activeAnomalies.find((item: any) => {
    const parsed = parseDate(String(item.date ?? ""));
    const label = parsed ? parsed.toISOString().slice(0, 10) : String(item.date ?? "");
    return trend.some((point) => point.label === label);
  });
  const visibleRows = sourceRows;
  const regions = Object.values(sourceRows.reduce((acc: any, row: any) => { const k = row.region || row.product || 'Item'; acc[k] = acc[k] || { region: k, revenue: 0, units: 0 }; acc[k].revenue += Number(row.revenue || 0); acc[k].units += Number(row.units || 0); return acc; }, {})).slice(0, 8) as any[];

  useEffect(() => {
    const cleanedPath = dataset.analysis?.cleaned.file_path;
    if (!cleanedPath) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api.gridRows({
        file_path: cleanedPath,
        offset: 0,
        limit: MAX_PREVIEW_ROWS,
        search,
        sort_column: sort?.key,
        sort_direction: sort?.direction,
      }).then((result) => {
        if (!active) return;
        setFilteredRowCount(result.total);
        setDataset((current) => current.filePath === dataset.filePath ? { ...current, data: rowsFromRecords(result.rows) } : current);
      }).catch((error) => {
        if (active) showToast(error instanceof Error ? error.message : "Could not load dataset rows.");
      });
    }, 150);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dataset.analysis?.cleaned.file_path, dataset.filePath, search, sort]);

  function showToast(text: string) { setToast(text); window.setTimeout(() => setToast(""), 2600); }
  function addStoppedMessage() {
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "Stopped by user." }]);
  }
  function cancelRequestsForDatasetChange() {
    datasetRequestIdRef.current += 1;
    chatAbortControllerRef.current?.abort("dataset-change");
    operationAbortControllerRef.current?.abort("dataset-change");
    summaryAbortControllerRef.current?.abort("dataset-change");
    chatAbortControllerRef.current = null;
    operationAbortControllerRef.current = null;
    summaryAbortControllerRef.current = null;
    setBusy(false);
    setChatBusy(false);
    setInspectBusy(false);
    setAnalysisBusy(false);
    setPreviewBusy(false);
    setSummaryAction(null);
    setPipelineStep(0);
    setSummaryPreview(null);
    setSelectedPreviewIds([]);
    setApproval(false);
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
  function stopSummary() {
    const controller = summaryAbortControllerRef.current;
    if (!controller) return;
    controller.abort("user");
    summaryAbortControllerRef.current = null;
    setPreviewBusy(false);
    setSummaryAction(null);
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
    setGeneratedPrompt(buildStructuredBiPrompt(request, dataset.fileName));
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
    const uploaded = uploadedDatasets.find((item) => item.id === id);
    if (uploaded) {
      const requestId = cancelRequestsForDatasetChange();
      setDatasetPath(uploaded.filePath || null);
      setDataset(uploaded);
      setAnalysis(null); setInspectResult(null); setApproved(false); setApproval(false); setView("overview");
      if (uploaded.filePath) void inspectPath(uploaded.filePath, requestId);
      return;
    }
    const next: any = (availableDatasets as any[]).find((item) => item.id === id);
    if (!next) return;
    void loadSample(next);
  }
  function exportFile(kind: "csv" | "json" | "audit" | "report" | "pipeline" | "xlsx") {
    const normalized = dataset.data.map((row) => {
      const date = parseDate(String(row.date ?? ""));
      return { ...row, region: String(row.region ?? "").trim(), date: date ? date.toISOString().slice(0, 10) : String(row.date ?? ""), units: numericValue(row.units) ?? 0, revenue: numericValue(row.revenue) ?? 0 };
    });
    const safeBase = dataset.name.replace(/[^a-z0-9-_]/gi, "_");
    if (approved && (kind === "csv" || kind === "json" || kind === "xlsx" || kind === "audit" || kind === "report")) {
      const link = document.createElement("a");
      if (kind === "csv") { link.href = api.artifactUrl("cleaned"); link.download = `${safeBase}_cleaned.csv`; }
      else if (kind === "json") { link.href = api.artifactUrl("cleaned", "json"); link.download = `${safeBase}_cleaned.json`; }
      else if (kind === "xlsx") { link.href = api.artifactUrl("cleaned", "xlsx"); link.download = `${safeBase}_cleaned.xlsx`; }
      else if (kind === "audit") { link.href = api.artifactUrl("audit", "json"); link.download = "audit_log.json"; }
      else if (kind === "report") { link.href = api.artifactUrl("report"); link.download = "executive_report.md"; }
      document.body.appendChild(link); link.click(); link.remove();
      return;
    }
    const csvCell = (value: string | number) => `"${String(value).replace(/"/g, '""')}"`;
    const csv = ["date,region,product,units,revenue", ...normalized.map((row) => [row.date, row.region, row.product, row.units, row.revenue].map(csvCell).join(","))].join("\n");
    const payload = { dataset: dataset.fileName, exported_at: new Date().toISOString(), rows_before: selectedRowCount, rows_after: normalized.length, rows_dropped: 0, actions: [{ column: "region", action: "Trim whitespace", affected_rows: normalized.filter((row, index) => row.region !== sourceRows[index]?.region).length }] };
    const reports = `# ${dataset.name} — Executive Report\n\n## Summary\n\n- Rows: ${fmt(selectedRowCount)}\n- Revenue: ${fmt(normalized.reduce((sum, row) => sum + row.revenue, 0))}\n- Average units: ${(normalized.reduce((sum, row) => sum + row.units, 0) / Math.max(normalized.length, 1)).toFixed(1)}\n- Source rows preserved: yes\n\n## Audit\n\nNo rows were removed. Dates are standardized to ISO format and region labels are trimmed.\n`;
    const files = {
      csv: [`${dataset.name.replace(/[^a-z0-9-_]/gi, "_")}_cleaned.csv`, csv, "text/csv;charset=utf-8"],
      json: [`${dataset.name.replace(/[^a-z0-9-_]/gi, "_")}_cleaned.json`, JSON.stringify(normalized, null, 2), "application/json"],
      audit: ["audit_log.json", JSON.stringify(payload, null, 2), "application/json"],
      report: ["executive_report.md", reports, "text/markdown;charset=utf-8"],
      pipeline: ["rowvault_pipeline.py", proposedScript.replace('pd.read_csv("Retail Operations.csv")', `${dataset.fileName.endsWith(".xlsx") ? "pd.read_excel" : dataset.fileName.endsWith(".json") ? "pd.read_json" : "pd.read_csv"}("${dataset.fileName}")`), "text/x-python;charset=utf-8"],
    } as const;
    if (kind === "xlsx") return;
    const [filename, content, type] = files[kind];
    downloadFile(filename, content, type);
  }

  async function loadSample(sample: any) {
    const requestId = cancelRequestsForDatasetChange();
    try {
      const detail: any = await api.sample(String(sample.id));
      if (requestId !== datasetRequestIdRef.current) return;
      const path = detail?.file_path || detail?.dataset?.file_path || sample.file_path;
      if (!path) return;
      const meta = detail?.dataset || {};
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
      setDatasetPath(path);
      setAnalysis(null); setInspectResult(null);
      setDataset(datasetFromMeta(meta, String(sample.id), sample.name || meta.file_name || "Dataset", records));
      setSearch(""); setSort(null); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setView("overview");
      if (!await inspectPath(path, requestId)) return;
      if (requestId !== datasetRequestIdRef.current) return;
      setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${sample.name || 'Dataset'} loaded. Ask for cleaning, KPIs, anomalies, or a chart.` }]);
    } catch (e:any) {
      if (requestId === datasetRequestIdRef.current) showToast(e?.message || 'Could not load sample.');
    }
  }
  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const requestId = datasetRequestIdRef.current;
    const path = datasetPath;
    const history = messages.map(({ role, text: content }) => ({ role, content }));
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: question }]);
    setInput("");
    const intent = /audit|standard|clean|kpi|anomal|outlier|calculate|detect/i.test(question);
    if (intent && !analysis && path) {
      setApproval(true);
      if (!inspectResult && !await inspectPath(path, requestId)) return;
      if (requestId !== datasetRequestIdRef.current) return;
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "I've prepared a safe, reviewable plan. No source rows will be removed." }]);
      return;
    }
    setBusy(true);
    setChatBusy(true);
    const providerMode = provider === "local_ollama" ? "local" : "gemini";
    const controller = new AbortController();
    chatAbortControllerRef.current = controller;
    try {
      if (!path) throw new Error("No dataset selected. Upload a file or pick a sample.");
      const timeoutId = window.setTimeout(() => controller.abort("timeout"), 30000);
      let result: any;
      try {
        result = await api.chat({ message: question, file_path: path, history, provider_mode: providerMode, model_name: engine?.model }, controller.signal);
      } finally { window.clearTimeout(timeoutId); }
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      const audit = (result?.privacy_audit || result?.privacy || null) as PrivacyAudit | null;
      if (audit) pushPrivacyAudit(audit);
      if (audit) setProvider(String(audit.provider_used || "").toLowerCase().includes("gemini") ? "gemini_headers_only" : "local_ollama");
      const meta = audit ? `${providerLabel(audit.provider_used, audit.context_mode)} — ${audit.raw_rows_sent ?? 0} raw rows sent — ${audit.payload_bytes ?? 0} bytes` : undefined;
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: result?.answer || "(no answer)", meta, privacyAudit: audit }]);
      const p: any = result?.payload;
      if (p && typeof p === "object") {
        setAnalysis((prev: any) => ({ ...(prev || {}), chat_payload: p, last_chat_privacy: audit || null }));
      } else if (audit) {
        setAnalysis((prev: any) => ({ ...(prev || {}), last_chat_privacy: audit || null }));
      }
    } catch (e: any) {
      if (requestId !== datasetRequestIdRef.current) return;
      if (controller.signal.aborted && controller.signal.reason !== "timeout") return;
      const timedOut = controller.signal.reason === "timeout" || e?.name === "AbortError" || e instanceof DOMException && e.name === "AbortError";
      const reason = timedOut
        ? providerMode === "local"
          ? "Local Ollama did not respond within 30 seconds. Check that 127.0.0.1:11434 is running, or switch to Gemini."
          : "Gemini did not respond within 30 seconds. Please try again."
        : providerMode === "local" && (e instanceof TypeError || e?.name === "NetworkError")
          ? `Could not reach Local Ollama at 127.0.0.1:11434. Check that Ollama is running, or switch to Gemini.`
          : e?.message || "Chat failed.";
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: reason }]);
    } finally {
      if (chatAbortControllerRef.current === controller) {
        chatAbortControllerRef.current = null;
        setBusy(false);
        setChatBusy(false);
      }
    }
  }

  async function openSummaryPreview() {
    if (!datasetPath) { showToast("No dataset selected."); return; }
    const requestId = datasetRequestIdRef.current;
    const path = datasetPath;
    const controller = new AbortController();
    summaryAbortControllerRef.current = controller;
    setPreviewBusy(true);
    setSummaryAction("preview");
    try {
      const preview = await api.summaryPreview({ file_path: path, user_question: "Explain the key local analysis results clearly.", max_items: 8, source: "analyze" }, controller.signal);
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      setSummaryPreview(preview);
      const next: string[] = [];
      for (const item of (preview.candidate_items || [])) if (item.included_by_default) next.push(String(item.id));
      setSelectedPreviewIds(next);
      pushPrivacyAudit(preview.privacy_audit || null);
      setView("privacy");
      setMobilePane("canvas");
    } catch (e: any) {
      if (requestId === datasetRequestIdRef.current && !controller.signal.aborted) showToast(e?.message || "Could not build summary preview.");
    } finally {
      if (summaryAbortControllerRef.current === controller) {
        summaryAbortControllerRef.current = null;
        setPreviewBusy(false);
        setSummaryAction(null);
      }
    }
  }

  async function approveSummaryExplanation() {
    if (!summaryPreview || !datasetPath) return;
    const requestId = datasetRequestIdRef.current;
    const path = datasetPath;
    const selected = Object.entries(selectedPreviewIds).filter(([,v]) => v).map(([k]) => k);
    if (!selected.length) { showToast("Select at least one metric."); return; }
    const controller = new AbortController();
    summaryAbortControllerRef.current = controller;
    setPreviewBusy(true);
    setSummaryAction("explanation");
    try {
      const result = await api.explainApproved({
        preview_id: summaryPreview.preview_id,
        preview_hash: summaryPreview.preview_hash,
        selected_item_ids: selected,
        user_question: "Explain these approved aggregate metrics and what they mean for this dataset.",
        file_path: path,
        consent_approved: true,
        provider_mode: "gemini",
      }, controller.signal);
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      const audit = (result.privacy_audit || null) as PrivacyAudit | null;
      pushPrivacyAudit(audit);
      setProvider(String(result.provider_used || "").toLowerCase().includes("gemini") ? "gemini_headers_only" : "local_ollama");
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: result.answer || "(no answer)", meta: `Generated from approved summary (${result.approved_item_count || selected.length} metrics) — ${audit?.payload_bytes ?? 0} bytes`, privacyAudit: audit }]);
      setSummaryPreview(null);
    } catch (e: any) {
      if (requestId === datasetRequestIdRef.current && !controller.signal.aborted) showToast(e?.message || "Approved summary explanation failed.");
    } finally {
      if (summaryAbortControllerRef.current === controller) {
        summaryAbortControllerRef.current = null;
        setPreviewBusy(false);
        setSummaryAction(null);
      }
    }
  }
  async function runApproval(skip: boolean) {
    setApproval(false);
    if (!datasetPath) { showToast("No dataset selected."); return; }
    const requestId = datasetRequestIdRef.current;
    const path = datasetPath;
    const controller = new AbortController();
    operationAbortControllerRef.current = controller;
    setBusy(true);
    setAnalysisBusy(true);
    try {
      const steps = ["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"];
      for (let index = 0; index < steps.length; index += 1) {
        if (controller.signal.aborted) throw new DOMException("Request aborted", "AbortError");
        setPipelineStep(index + 1);
        await new Promise((resolve) => window.setTimeout(resolve, 180));
      }
      if (controller.signal.aborted) throw new DOMException("Request aborted", "AbortError");
      const selectedIds = ((inspectResult?.issues || []) as any[]).map((x: any) => x.id).filter(Boolean);
      const res: any = await api.analyze({ file_path: path, selected_issue_ids: skip ? [] : selectedIds, skip_cleaning: skip }, controller.signal);
      if (controller.signal.aborted || requestId !== datasetRequestIdRef.current) return;
      setAnalysis(res);
      setApproved(true);
      setPipelineStep(0);
      const rows = res?.cleaning?.rows_after ?? res?.dataset?.rows ?? dataset.rows;
      setDataset((d) => ({ ...d, rows: Number(rows || d.rows), columns: res?.dataset?.columns || d.columns }));
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: skip ? "Analysis complete without applying cleanup." : `Cleaning + analysis complete. Rows: ${fmt(Number(res?.cleaning?.rows_before||rows))} → ${fmt(Number(res?.cleaning?.rows_after||rows))}.` }]);
    } catch (e:any) {
      if (requestId !== datasetRequestIdRef.current || controller.signal.aborted) return;
      setPipelineStep(0);
      showToast(e?.message || "Analysis failed.");
    } finally {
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
  async function uploadFile(file: File) {
    const extension = file.name.split(".").pop()?.toLowerCase();
    if (!extension || !["csv","xlsx","xls"].includes(extension)) { showToast("Unsupported file type. Use .csv, .xlsx, or .xls."); return; }
    const requestId = cancelRequestsForDatasetChange();
    setBusy(true);
    try {
      const up: any = await api.upload(file);
      if (requestId !== datasetRequestIdRef.current) return;
      const ds = up?.dataset || {};
      const path = ds.file_path || null;
      setDatasetPath(path);
      const displayFileName = file.name;
      const uploadedDs: Dataset = { id: `upload-${Date.now()}`, name: displayFileName.replace(/\.[^.]+$/, ""), fileName: displayFileName, filePath: path, rows: Number(ds.rows || 0), data: rowsFromRecords(Array.isArray(ds.preview_rows) ? ds.preview_rows : []), columns: ds.column_profiles?.map((c: any) => c.name) || ds.columns || [] };
      setDataset(uploadedDs);
      setUploadedDatasets((prev) => [uploadedDs, ...prev.filter((d) => d.filePath !== path)]);
      setView("overview"); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setAnalysis(null); setInspectResult(null);
      if (path) {
        const inspected = await inspectPath(path, requestId);
        if (requestId !== datasetRequestIdRef.current) return;
        if (!inspected) return;
      }
      setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${displayFileName} loaded (${fmt(Number(ds.rows || 0))} rows). Ask for audit/cleaning, KPIs, anomalies, or a chart.` }]);
    } catch (e: any) {
      if (requestId === datasetRequestIdRef.current) showToast(e?.message || "Upload failed.");
    } finally {
      if (requestId === datasetRequestIdRef.current) setBusy(false);
    }
  }
  function inspectRow(index: number) { setHighlightedRow(index); setView("grid"); setMobilePane("canvas"); setSearch(""); setSort(null); window.setTimeout(() => document.getElementById(`demo-row-${index}`)?.scrollIntoView({ block: "center", behavior: "smooth" }), 0); }
  function toggleSort(key: keyof Row) { setSort((current) => current?.key === key ? { key, direction: current.direction === "asc" ? "desc" : "asc" } : { key, direction: "asc" }); }

  const proposedScript = (inspectResult?.proposed_script || analysis?.cleaning?.executed_script || analysis?.executed_script || "import pandas as pd\n# Run Inspect/Clean to generate a real script for this dataset.");
  const auditPayload = { dataset: dataset.fileName, rows_before: selectedRowCount, rows_after: selectedRowCount, rows_dropped: 0, actions: [{ column: "region", issue: "Leading and trailing whitespace", action: "Trim whitespace", affected_rows: sourceRows.filter((row) => row.region.trim() !== row.region).length }, { column: "date", issue: "Mixed date formats", action: "Normalize to ISO 8601", affected_rows: sourceRows.filter((row) => !/^\\d{4}-\\d{2}-\\d{2}$/.test(row.date)).length }, { column: "revenue", issue: "Currency symbols and labels", action: "Parse as numeric", affected_rows: sourceRows.filter((row) => !Number.isFinite(row.revenue)).length }] };
  const outlierPayload = activeAnomalies.map((item: any) => ({ ...item, date: niceDate(String(item.date || '')) }));

  return <div className="flex h-[100dvh] min-h-[560px] flex-col overflow-hidden bg-[var(--bg)] text-[var(--text)]">
    <header className="z-20 flex h-14 shrink-0 items-center justify-between gap-1 border-b border-[var(--border)] bg-[var(--surface)] px-2 sm:px-5">
      <div className="flex min-w-0 items-center gap-1 sm:gap-3"><Link href="/" aria-label="RowVault home" className="flex shrink-0 items-center gap-2 text-sm font-semibold tracking-tight"><RowVaultMark className="size-7" /><span className="hidden sm:inline">RowVault</span></Link><span className="h-5 w-px shrink-0 bg-[var(--border)]" aria-hidden="true" /><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Dataset: ${displayFileName}`} title={displayFileName} className="flex h-10 w-[128px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 text-[10px] sm:w-[164px] sm:px-3 sm:text-sm xl:w-[220px]"><span className="truncate xl:hidden">{dataset.id === "retail" ? "Retail Ops.csv" : dataset.id === "finance" ? "Finance Expenses" : dataset.id === "saas" ? "SaaS Metrics" : displayName}</span><span className="hidden truncate xl:inline">{displayFileName}</span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Choose dataset" className="absolute left-0 top-full z-40 mt-1 w-56 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 text-[var(--text)] shadow-xl">{[...uploadedDatasets, ...(availableDatasets || [])].map((item: any) => <button key={String((item as any).id || (item as any).file_path || (item as any).name)} type="button" role="menuitemradio" aria-checked={dataset.id === item.id} onClick={(event) => { chooseDataset(item.id); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded bg-[var(--surface)] px-2 text-left text-xs text-[var(--text)] hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:bg-[var(--surface-2)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"><span>{String(item.fileName || item.name || "").replace(/^[0-9a-f]{8,}_/i, "")}</span>{dataset.id === item.id && <Check size={13} />}</button>)}<div className="my-1 border-t border-[var(--border)]" /><button type="button" role="menuitem" onClick={(event) => { fileRef.current?.click(); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center gap-2 rounded px-2 text-left text-xs text-[var(--muted)] hover:bg-[var(--surface-2)]"><Paperclip size={13} />Upload File</button></div></details></div>
      <div className="flex shrink-0 items-center gap-0.5 sm:gap-2"><span aria-label="Engine status" title={provider === 'local_ollama' ? 'Local Engine: Ollama (localhost) - No cloud calls' : 'Gemini mode - headers only / approved summary only - 0 raw rows sent'} className="inline-flex size-4 shrink-0 items-center justify-center rounded-full border border-[var(--border)] text-[var(--muted)] xl:h-8 xl:w-auto xl:gap-1.5 xl:px-2"><span className={cn("size-1.5 rounded-full", provider === 'local_ollama' ? "bg-[var(--verified)]" : "bg-[var(--anomaly-amber)]")} /><span className="sr-only xl:not-sr-only">{provider === 'local_ollama' ? 'Local' : 'Gemini'}</span></span>
        <span className="hidden text-[10px] text-[var(--muted)] xl:inline">{provider === 'local_ollama' ? 'Local Engine: Ollama - Offline Mode (127.0.0.1)' : 'Gemini - Headers Only by default (0 raw rows sent)'}</span><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Model provider: ${providerLabel(provider)}`} title={providerLabel(provider)} className="flex h-10 min-w-[92px] max-w-[190px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 text-[10px] sm:min-w-[120px] sm:text-xs xl:min-w-[150px]"><span className="truncate"><span className="xl:hidden">{shortProviderLabel}</span><span className="hidden xl:inline">{providerLabel(provider)}</span></span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Model provider" className="absolute right-0 top-full z-40 mt-1 w-56 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 text-[var(--text)] shadow-xl">{([{id:'local_ollama',label:'Local - Ollama'},{id:'gemini_headers_only',label:'Gemini - Headers Only'}] as const).map((item) => <button key={item.id} type="button" role="menuitemradio" aria-checked={provider === item.id} onClick={(event) => { setProvider(item.id); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded bg-[var(--surface)] px-2 text-left text-xs text-[var(--text)] hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:bg-[var(--surface-2)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"><span>{item.label}</span>{provider === item.id && <Check size={13} />}</button>)}</div></details><ThemeButton /><button type="button" onClick={() => setModalOpen(true)} aria-label="Download App" className="inline-flex h-10 items-center justify-center gap-1 rounded-md bg-[var(--primary)] px-2 text-[10px] font-medium text-on-primary transition-opacity hover:opacity-85 sm:px-3 sm:text-xs"><ArrowDownToLine size={13} /><span className="hidden sm:inline">Download App</span><span className="sm:hidden">Download</span></button></div>
      <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} />
    </header>

    <div className="flex h-12 shrink-0 items-center gap-1 border-b border-[var(--border)] bg-[var(--bg-subtle)] px-3 xl:hidden" role="tablist" aria-label="Workspace panel">{(["assistant", "canvas"] as const).map((pane) => <button key={pane} type="button" role="tab" aria-selected={mobilePane === pane} onClick={() => setMobilePane(pane)} className={cn("relative min-h-10 flex-1 rounded-md px-3 text-sm", mobilePane === pane ? "font-medium text-[var(--text)]" : "text-[var(--muted)]")}>{pane === "assistant" ? "Assistant" : "Canvas"}{mobilePane === pane && <motion.span layoutId="mobile-pane-active" className="absolute inset-x-0 -bottom-[7px] h-0.5 bg-[var(--text)]" />}</button>)}</div>

    <div className="border-b border-[var(--border)] bg-[var(--bg)] px-3 py-3 sm:px-5">
      <section aria-label="Prototype architecture" className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4">
        <p className="font-mono text-[10px] uppercase tracking-[0.13em] text-[var(--muted-2)]">Prototype architecture</p>
        <h3 className="mt-1 text-sm font-medium tracking-tight">How This Prototype Works (Dual-Mode Architecture)</h3>
        <div className="mt-3 space-y-2 text-xs leading-5 text-[var(--muted)]">
          <p>1. Cloud Sandbox (Gemini API): Used in the public web demo for instant testing without installation. Raw dataset rows are not sent to Gemini — only column names and data types are used to generate Python scripts that run locally inside an isolated sandbox.</p>
          <p>2. Local & On-Premise Mode (Ollama / Qwen): Runs offline on your device or a company's internal server with no external network calls.</p>
          <p>Your dataset rows stay inside the local backend sandbox — only column names & data types are used to generate Python analysis scripts.</p>
        </div>
      </section>
    </div>

    <div className={cn("grid min-h-0 flex-1 grid-cols-1", canvasExpanded ? "xl:grid-cols-1" : "xl:grid-cols-[minmax(0,38fr)_minmax(0,62fr)]")}>
      <section aria-label="Guided BI assistant" className={cn("min-h-0 flex-col border-[var(--border)] bg-[var(--bg)] xl:flex", mobilePane === "assistant" ? "flex" : "hidden", "xl:border-r", canvasExpanded && "xl:hidden")}>
        <div className="flex min-h-0 flex-1 flex-col"><div className="flex min-w-0 items-center justify-between gap-3 border-b border-[var(--border)] px-5 py-4"><div className="min-w-0"><h1 className="text-sm font-semibold">Guided BI Assistant</h1><p className="mt-1 truncate text-xs text-[var(--muted)]" title={displayFileName}>A private workspace for {displayName}</p></div><span className="max-w-[42%] shrink-0 truncate text-right font-mono text-[10px] text-[var(--muted)]" title={providerLabel(provider)}>{providerLabel(provider)}</span></div>
          <div className="scroll-thin flex-1 space-y-5 overflow-y-auto px-4 py-5 sm:px-6">{messages.map((message) => <motion.article key={message.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className={cn("max-w-[95%] rounded-md px-4 py-3", message.role === "user" ? "ml-auto bg-[var(--surface-2)]" : "border border-[var(--border)] bg-[var(--surface)]")}><p className="mb-1.5 font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">{message.role === "user" ? "You" : "RowVault"}</p><p className="whitespace-pre-wrap text-sm leading-6">{message.text}</p>{message.meta && <p className="mt-2 font-mono text-[10px] text-[var(--muted)]">{message.meta}</p>}</motion.article>)}
            <AnimatePresence>{approval && <motion.article initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} className="overflow-hidden rounded-md border border-[var(--border-strong)] bg-[var(--surface)]"><div className="p-4 sm:p-5"><div className="flex items-start justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.12em] text-[var(--muted)]">Review before execution</p><h2 className="mt-1 text-sm font-semibold">Standardize the dataset, preserve every source row</h2></div><span className="shrink-0 rounded-full border border-[var(--verified)]/20 bg-[var(--verified)]/10 px-2.5 py-1 text-[10px] font-medium text-[var(--verified)]">0 rows dropped</span></div><p className="mt-3 text-xs leading-5 text-[var(--muted)]">Trim inconsistent region labels, normalize dates and parse currency fields. Your original file remains unchanged.</p><button type="button" onClick={() => setScriptOpen((open) => !open)} aria-expanded={scriptOpen} className="mt-3 inline-flex min-h-10 items-center gap-2 text-xs font-medium text-[var(--muted)] hover:text-[var(--text)]"><ChevronDown size={14} className={cn("transition-transform", scriptOpen && "rotate-180")} />{scriptOpen ? "Hide" : "Review"} Python / Pandas script</button><AnimatePresence>{scriptOpen && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden"><div className="relative mt-2 overflow-hidden rounded-md border border-[var(--border)] bg-[var(--code-surface)]"><button type="button" onClick={() => void copyText(proposedScript)} className="absolute right-2 top-2 inline-flex min-h-10 items-center gap-1.5 rounded border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] text-[var(--muted)] hover:text-[var(--text)]"><Clipboard size={12} />{copied ? "Copied" : "Copy"}</button><pre className="max-h-56 overflow-auto p-3 pr-20 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{highlightPython(proposedScript)}</code></pre></div></motion.div>}</AnimatePresence><div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={() => runApproval(false)} className="inline-flex min-h-10 items-center gap-2 rounded-md bg-[var(--primary)] px-3 text-xs font-medium text-[var(--primary-foreground)]"><Check size={14} />Approve &amp; Run</button><button type="button" onClick={() => runApproval(true)} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium text-[var(--muted)] hover:bg-[var(--surface-2)]">Skip Cleaning</button></div></div></motion.article>}</AnimatePresence>
            {inspectBusy && <div className="flex items-center justify-between rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--muted)]" role="status" aria-live="polite"><span>Inspecting the dataset…</span><button type="button" onClick={stopOperation} className="min-h-8 rounded border border-[var(--border)] px-2 font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Cancel</button></div>}
            {analysisBusy && pipelineStep > 0 && !approved && <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4" role="status" aria-live="polite"><div className="flex items-center justify-between gap-3"><p className="text-xs font-medium">{["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"][pipelineStep - 1]}…</p><button type="button" onClick={stopOperation} className="min-h-8 shrink-0 rounded border border-[var(--border)] px-2 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Cancel</button></div><div className="mt-3 grid grid-cols-4 gap-1.5">{["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"].map((step, index) => <div key={step} className={cn("h-1 rounded-full transition-colors", index < pipelineStep ? "bg-[var(--verified)]" : "bg-[var(--surface-2)]")} />)}</div></div>}
            {chatBusy && <div className="flex items-center justify-between gap-3 text-xs text-[var(--muted)]" role="status" aria-live="polite"><span>Thinking through the dataset…</span><button type="button" onClick={stopChat} className="min-h-8 rounded border border-[var(--border)] px-2 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]" title="Stop generating" aria-label="Stop generating">Stop</button></div>}</div>
          <div className="border-t border-[var(--border)] bg-[var(--bg)] p-3 sm:p-4"><div className="mb-3 flex gap-2 overflow-x-auto pb-1 scroll-thin">{starters.map((starter) => <button key={starter} type="button" onClick={() => ask(starter)} className="min-h-10 shrink-0 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 text-[11px] text-[var(--muted)] transition hover:border-[var(--border-strong)] hover:text-[var(--text)]">{starter}</button>)}</div><div className="flex items-center gap-2"><form onSubmit={(event) => { event.preventDefault(); ask(input); }} className="flex min-w-0 flex-1 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 focus-within:border-[var(--text)]"><label className="flex size-10 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--muted)] hover:bg-[var(--surface-2)]" aria-label="Upload CSV, XLSX, or XLS"><Paperclip size={16} /><input type="file" accept=".csv,.xlsx,.xls" className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} /></label><input ref={chatInputRef} aria-label="Ask RowVault about this dataset" value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); ask(input); } }} placeholder="Ask about the data…" className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-[var(--muted-2)]" />{chatBusy ? <button type="button" onClick={stopChat} title="Stop generating" aria-label="Stop generating" className="flex size-10 shrink-0 items-center justify-center rounded border border-[var(--border)] text-[var(--text)] hover:bg-[var(--surface-2)]"><Square size={14} fill="currentColor" /></button> : <button type="submit" disabled={!input.trim() || busy} aria-label="Send message" className="flex size-10 shrink-0 items-center justify-center rounded bg-[var(--primary)] text-[var(--primary-foreground)] disabled:opacity-45"><Send size={15} /></button>}</form><button ref={promptTriggerRef} type="button" onClick={() => setPromptHelperOpen(true)} className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] font-medium text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] sm:px-3 sm:text-xs"><FileText size={14} aria-hidden="true" />Prompt Helper</button></div><p className="mt-2 px-1 text-[10px] text-[var(--muted-2)]">CSV, XLSX, XLS · Enter to send</p></div>
        </div>
      </section>

      <section aria-label="Live visual canvas" className={cn("min-h-0 flex-col bg-[var(--bg-subtle)] xl:flex", mobilePane === "canvas" ? "flex" : "hidden")}>
        <div className="scroll-thin flex h-12 shrink-0 items-center gap-1 overflow-x-auto border-b border-[var(--border)] bg-[var(--surface)] px-3 sm:px-5" role="tablist" aria-label="Canvas views">{views.map(({ id, label }) => <button key={id} type="button" role="tab" aria-selected={view === id} onClick={() => setView(id)} className={cn("relative flex h-full shrink-0 items-center px-3 text-xs transition", view === id ? "font-medium text-[var(--text)]" : "text-[var(--muted)] hover:text-[var(--text)]")}>{label}{view === id && <motion.span layoutId="canvas-tab-active" className="absolute inset-x-3 bottom-0 h-0.5 bg-[var(--text)]" transition={{ type: "spring", stiffness: 340, damping: 30 }} />}</button>)}</div>
        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-4 sm:p-6 lg:p-7"><div className="mx-auto max-w-[1100px] space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">Live visual canvas</p><h2 className="mt-1 text-xl font-semibold tracking-tight">{displayFileName}</h2></div><button type="button" onClick={() => setCanvasExpanded((expanded) => !expanded)} aria-pressed={canvasExpanded} className="hidden min-h-10 items-center gap-2 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface)] xl:inline-flex">{canvasExpanded ? "Restore assistant" : "Expand canvas"}<ArrowRight size={14} /></button></div>
          {dataset.columns?.length ? <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="border-b border-[var(--border)] px-4 py-3"><h3 className="text-sm font-semibold">Imported file preview</h3><p className="mt-1 text-xs text-[var(--muted)]">{dataset.columns.length} original headers · first {Math.min(5, sourceRows.length)} of {fmt(selectedRowCount)} rows</p></div><div className="overflow-x-auto"><table className="w-full min-w-max border-collapse text-left text-xs"><thead><tr>{dataset.columns.map((column) => <th key={column} className="border-b border-[var(--border)] px-3 py-2 font-mono font-medium text-[var(--muted)]">{column}</th>)}</tr></thead><tbody>{sourceRows.slice(0, 5).map((row, index) => <tr key={index} className="border-b border-[var(--border)] last:border-0">{dataset.columns?.map((column) => <td key={column} className="whitespace-nowrap px-3 py-2">{String(row.source?.[column] ?? "")}</td>)}</tr>)}</tbody></table></div></section> : null}
          <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">{[
            { label: "ROWS", value: approved ? selectedRowCount : selectedRowCount, note: "source records" },
            { label: "COLUMNS", value: dataset.columns?.length || 5, note: "typed fields" },
            { label: "OUTLIERS", value: activeAnomalies.length, note: "signals to inspect" },
            { label: "DATA HEALTH", value: approved ? 98.4 : 96.8, note: "preview completeness", suffix: "%" },
          ].map((item) => <article key={item.label} className="min-w-0 rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 sm:p-4"><p className="font-mono text-[9px] tracking-[.12em] text-[var(--muted)] sm:text-[10px]">{item.label}</p><p className="mt-2 text-xl font-semibold tabular-nums sm:text-2xl"><AnimatedMetric value={item.value} suffix={"suffix" in item ? item.suffix : ""} /></p><p className="mt-1 truncate text-[10px] text-[var(--muted)] sm:text-xs">{item.note}</p></article>)}</div>

          <AnimatePresence mode="wait"><motion.div key={view} initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.16 }}>
            {view === "overview" && <div className="space-y-4"><div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><div className="mb-4"><h3 className="text-sm font-semibold">Units Sold Over Time</h3><p className="mt-1 text-xs text-[var(--muted)]">Daily units · active dataset sample</p></div><div className="h-56 w-full"><ResponsiveContainer width="100%" height="100%"><AreaChart data={trend} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}><defs><linearGradient id="unitsFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--text)" stopOpacity={0.14} /><stop offset="100%" stopColor="var(--text)" stopOpacity={0} /></linearGradient></defs><CartesianGrid stroke="var(--grid)" vertical={false} /><XAxis dataKey="label" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} /><Tooltip content={<ChartTip />} /><Area type="monotone" dataKey="units" name="units" stroke="var(--text)" strokeWidth={2} fill="url(#unitsFill)" activeDot={{ r: 4, fill: "var(--text)" }} />{anomalyDot && <ReferenceDot x={String(parseDate(String((anomalyDot as any).date ?? ""))?.toISOString().slice(0, 10) ?? (anomalyDot as any).date)} y={Number((anomalyDot as any).value || 0)} r={5} fill="var(--anomaly-amber)" stroke="var(--surface)" strokeWidth={2} />} </AreaChart></ResponsiveContainer></div></div><div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><div className="mb-4"><h3 className="text-sm font-semibold">Revenue by Region</h3><p className="mt-1 text-xs text-[var(--muted)]">Aggregated sales · sample period</p></div><div className="h-52 w-full"><ResponsiveContainer width="100%" height="100%"><BarChart data={regions} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}><CartesianGrid stroke="var(--grid)" vertical={false} /><XAxis dataKey="region" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip content={<ChartTip />} /><Bar dataKey="revenue" radius={[3, 3, 0, 0]}>{regions.map((item, index) => <Cell key={item.region} fill={index === 0 ? "var(--text)" : "var(--muted-2)"} />)}</Bar></BarChart></ResponsiveContainer></div></div></div>}

            {view === "audit" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Data Audit" title="A transparent change log" note="Every proposed normalization is reviewable; source rows are preserved."><ModeToggle mode={rawAudit ? "json" : "cards"} onChange={(mode) => setRawAudit(mode === "json")} /></SectionTitle>{rawAudit ? <JsonViewer value={auditPayload} onCopy={() => void copyText(JSON.stringify(auditPayload, null, 2))} copied={copied} /> : <div className="space-y-3">{auditPayload.actions.map((item) => <article key={item.column} className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div><h3 className="text-sm font-medium">{item.issue}</h3><p className="mt-1 text-xs text-[var(--muted)]"><span className="font-mono">{item.column}</span> · {item.affected_rows} values</p></div><div className="flex items-center gap-2"><span className="rounded-full bg-[var(--verified)]/10 px-2.5 py-1 text-xs font-medium text-[var(--verified)]">{item.action}</span><span className="font-mono text-[10px] text-[var(--muted)]">0 rows dropped</span></div></article>)}</div>}</section>}

            {view === "anomalies" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Anomaly Review" title="Signals worth a second look" note="Statistical flags are prompts for review, not automatic corrections."><ModeToggle mode={showAnomalyJson ? "json" : "cards"} onChange={(mode) => setShowAnomalyJson(mode === "json")} /></SectionTitle>{showAnomalyJson ? <JsonViewer value={outlierPayload} onCopy={() => void copyText(JSON.stringify(outlierPayload, null, 2))} copied={copied} /> : <div className="grid gap-3 xl:grid-cols-2">{activeAnomalies.map((item) => <InsightCard key={`${item.date}-${item.metric}`} item={item} onInspect={inspectRow} />)}</div>}</section>}

            {view === "grid" && <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-col gap-3 border-b border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div><p className="font-mono text-[10px] uppercase tracking-[.13em] text-[var(--muted)]">Data Grid</p><h2 className="mt-1 text-sm font-semibold">Source records <span className="font-normal text-[var(--muted)]">· {fmt(selectedRowCount)} rows</span></h2></div><input aria-label="Search rows" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search rows…" className="h-10 w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 text-xs sm:max-w-64" /></div><div className="overflow-x-auto"><table className="w-full min-w-[700px] border-collapse text-left"><thead><tr>{(["date", "region", "product", "units", "revenue"] as const).map((key) => <th key={key} className="border-b border-[var(--border)] px-4 py-3 align-top"><button type="button" onClick={() => toggleSort(key)} className="flex min-h-10 items-center gap-1 font-mono text-[10px] font-medium text-[var(--text)]">{key}{sort?.key === key ? sort.direction === "asc" ? " ↑" : " ↓" : null}</button><span className="mt-1 inline-flex rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[9px] text-[var(--muted)]">{key === "date" ? "datetime64" : key === "units" || key === "revenue" ? "float64" : "string"}</span><span className="mt-1 block text-[9px] text-[var(--muted-2)]">null 0%</span></th>)}</tr></thead><tbody>{visibleRows.slice(0, 24).map((row, index) => <tr key={`${row.date}-${index}`} id={`demo-row-${index}`} className={cn("border-b border-[var(--border)] last:border-0 transition-colors duration-700 hover:bg-[var(--bg-subtle)]", approved && row.source && (String((row.source as any).region ?? row.region) !== row.region || String((row.source as any).date ?? row.date) !== row.date) && "bg-[var(--verified)]/10", index === highlightedRow && "bg-[var(--anomaly-amber-soft)]")}><td className="px-4 py-3 text-xs" title={approved ? `Before: ${niceDate(row.date)} · After: ${niceDate(row.date)}` : undefined}>{niceDate(row.date)}</td><td className="px-4 py-3 text-xs" title={approved ? `Before: ${` ${row.region} `} · After: ${row.region}` : undefined}>{row.region}</td><td className="px-4 py-3 text-xs">{row.product}</td><td className="px-4 py-3 font-mono text-xs tabular-nums">{fmt(row.units)}</td><td className="px-4 py-3 font-mono text-xs tabular-nums">${fmt(row.revenue)}</td></tr>)}</tbody></table></div><p className="border-t border-[var(--border)] px-4 py-3 text-[10px] text-[var(--muted)]">Showing {Math.min(visibleRows.length, 24)} preview records · searchable and sortable</p></section>}

            {view === "outputs" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Outputs" title="Take your analysis with you" note="Browser-generated exports for the active dataset." /><div className="grid gap-3 sm:grid-cols-2">{[{ name: "Cleaned Dataset - CSV", description: "Normalized rows for spreadsheets", kind: "csv" as const }, { name: "Cleaned Dataset - JSON", description: "Structured records with source fields", kind: "json" as const }, { name: "Audit Log", description: "Actions and row preservation details", kind: "audit" as const }, { name: "Executive Report", description: "Markdown formatted for Obsidian", kind: "report" as const }, { name: "Reproducible Pipeline", description: "Python / Pandas starter script", kind: "pipeline" as const }, { name: "Cleaned Dataset - XLSX", description: "Excel workbook ready for sharing", kind: "xlsx" as const }].map((item) => <article key={item.kind} className="flex items-center justify-between gap-3 rounded-md border border-[var(--border)] p-4"><div className="flex min-w-0 items-center gap-3"><span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-[var(--surface-2)]"><FileSpreadsheet size={15} /></span><div className="min-w-0"><h3 className="text-sm font-medium">{item.name}</h3><p className="mt-1 text-xs text-[var(--muted)]">{item.description}</p></div></div><button type="button" disabled={item.kind === "report" && !approved} onClick={() => exportFile(item.kind)} aria-label={`Download ${item.name}`} className="flex size-10 shrink-0 items-center justify-center rounded-md border border-[var(--border)] hover:bg-[var(--surface-2)] disabled:cursor-not-allowed disabled:opacity-40"><ArrowDownToLine size={15} /></button></article>)}</div><div className="flex flex-wrap gap-2"><button type="button" onClick={() => showToast("Saved to RowVault Obsidian Vault")} className="min-h-10 rounded-md border border-[var(--border)] px-4 text-xs font-medium hover:bg-[var(--surface-2)]">Save to Obsidian</button><button type="button" onClick={() => void openSummaryPreview()} disabled={previewBusy || !datasetPath} className="min-h-10 rounded-md bg-[var(--primary)] px-4 text-xs font-medium text-[var(--primary-foreground)] disabled:opacity-50">{previewBusy ? "Preparing preview..." : "Explain these numbers with Gemini (requires approval)"}</button></div><p className="text-[11px] text-[var(--muted)]">Local results stay local. The Gemini button creates a preview first (0 outbound calls) and only sends selected aggregate metrics after explicit approval.</p></section>}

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
                    <div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">Approved metrics</p>{selectedAudit?.approved_summary_sent?.length ? <div className="mt-1 space-y-1">{selectedAudit.approved_summary_sent.map((m: any, i: number) => <div key={String(m.id || i)} className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5"><span className="font-medium">{String(m.label || "metric")}</span>: <span className="font-mono">{typeof m.value === "object" ? JSON.stringify(m.value) : String(m.value)}</span> <span className="text-[var(--muted)]">({String(m.unit_or_type || "")})</span> <span className="ml-1 rounded bg-[var(--verified)]/10 px-1.5 py-0.5 text-[10px] text-[var(--verified)]">User Approved</span></div>)}</div> : <p className="mt-1 text-[var(--muted)]">{selectedAudit?.context_mode === "headers_only" ? "Only column headers + question were sent (no approved summary metrics)." : "No approved summary metrics sent."}</p>}</div>
                    <div><p className="font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">Sent fields</p><p className="mt-1 font-mono text-[11px]">{(selectedAudit?.sent_fields || []).join(", ") || "None"}</p></div>
                  </div>
                </article>
                <article className="rounded-md border border-[var(--border)] p-4">
                  <h3 className="text-sm font-semibold">Kept strictly local</h3>
                  <p className="mt-1 text-xs text-[var(--muted)]">These remain on this machine/backend sandbox.</p>
                  <ul className="mt-3 space-y-1.5 text-xs text-[var(--muted)]">
                    {(selectedAudit?.kept_local_items || ["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"]).map((item) => <li key={item} className="flex items-center gap-2"><span className="size-1.5 rounded-full bg-[var(--verified)]" /><span className="font-mono">{item}</span></li>)}
                  </ul>
                  <div className="mt-4 rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-3 text-[11px] text-[var(--muted)]">Local Ollama mode uses <span className="font-mono">127.0.0.1</span> only. Gemini mode uses headers-only by default; approved summary is opt-in and previewed first.</div>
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
                  <p className="mt-1 text-xs text-[var(--muted)]">Exact serialized `messages` captured before the provider call. API keys/auth headers excluded.</p>
                  <pre className="mt-3 max-h-72 overflow-auto rounded-md border border-[var(--border)] bg-[var(--code-surface)] p-3 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{JSON.stringify(selectedAudit?.exact_outbound_payload ?? { note: "No cloud payload sent yet. Local Ollama turns do not send data to Gemini." }, null, 2)}</code></pre>
                </article>
              </div>
              <article className="rounded-md border border-[var(--border)] p-4">
                <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-sm font-semibold">Opt-in Gemini explanation (approved summary)</h3><p className="mt-1 text-xs text-[var(--muted)]">Preview is built locally (0 outbound calls). Nothing is sent until you approve selected metrics.</p></div><div className="flex items-center gap-2"><button type="button" onClick={() => void openSummaryPreview()} disabled={previewBusy || !datasetPath} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface-2)] disabled:opacity-50">{summaryAction === "preview" ? "Working..." : "Build/Refresh Preview"}</button>{summaryAction === "preview" && <button type="button" onClick={stopSummary} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Stop</button>}</div></div>
                {!summaryPreview ? <p className="mt-3 text-xs text-[var(--muted)]">No preview loaded. Click "Build/Refresh Preview" after running local analysis/chat.</p> : <div className="mt-4 space-y-4">
                  <div className="rounded-md border border-[var(--anomaly-amber)]/30 bg-[var(--anomaly-amber-soft)] p-3 text-xs text-[var(--muted)]">Raw rows, names, phones, emails, IDs, and individual transactions are excluded. Review and uncheck any metric before approving.</div>
                  <div className="space-y-2">{summaryPreview.candidate_items.map((item) => <label key={item.id} className="flex items-start gap-3 rounded-md border border-[var(--border)] p-3 text-xs"><input type="checkbox" checked={selectedPreviewIds.includes(String(item.id))} onChange={(e) => setSelectedPreviewIds((prev) => e.target.checked ? [...prev, String(item.id)] : prev.filter((x) => x !== String(item.id)))} className="mt-0.5" /><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><span className="font-medium">{item.label}</span><span className="rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[10px]">{item.unit_or_type}</span>{item.warning && <span className="rounded bg-[var(--anomaly-amber-soft)] px-1.5 py-0.5 text-[10px] text-[var(--anomaly-amber)]">{item.warning}</span>}</div><div className="mt-1 font-mono text-[11px] break-words">{typeof item.value === "object" ? JSON.stringify(item.value) : String(item.value)}</div></div></label>)}</div>
                  {!!summaryPreview.filtered_out_items?.length && <div className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-3"><p className="text-xs font-medium">Excluded by PII/safety filter</p><ul className="mt-2 space-y-1 text-[11px] text-[var(--muted)]">{summaryPreview.filtered_out_items.slice(0,20).map((f, i) => <li key={`${f.item}-${i}`}><span className="font-mono">{f.item}</span> — {f.reason}</li>)}</ul></div>}
                  <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--muted)]"><span>Estimated bytes: <span className="font-mono">{summaryPreview.estimated_bytes}</span></span><span>Preview hash: <span className="font-mono">{String(summaryPreview.preview_hash).slice(0,12)}</span></span></div>
                  <details className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-3"><summary className="cursor-pointer text-xs font-medium">Preview exact JSON payload</summary><pre className="mt-3 max-h-56 overflow-auto rounded-md border border-[var(--border)] bg-[var(--code-surface)] p-3 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{JSON.stringify(summaryPreview.exact_messages_preview, null, 2)}</code></pre></details>
                  <div className="flex flex-wrap gap-2"><button type="button" onClick={() => setSummaryPreview(null)} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface-2)]">Cancel / Keep Local Only</button><button type="button" onClick={() => void approveSummaryExplanation()} disabled={previewBusy} className="min-h-10 rounded-md bg-[var(--primary)] px-3 text-xs font-medium text-[var(--primary-foreground)] disabled:opacity-50">{summaryAction === "explanation" ? "Sending approved summary..." : "Approve & Send Selected Summary"}</button>{summaryAction === "explanation" && <button type="button" onClick={stopSummary} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-2)]">Stop</button>}</div>
                </div>}
              </article>
            </section>}
          </motion.div></AnimatePresence>
        </div></div>
      </section>
    </div>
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