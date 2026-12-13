"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useSpring, useTransform } from "framer-motion";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import {
  AlertTriangle, ArrowRight, BarChart3, BookmarkPlus, Check, ChevronDown,
  ChevronLeft, ChevronRight, Clipboard, Code2, Database, Download, FileJson2,
  FileSpreadsheet, FileText, Filter, GitCompareArrows, LoaderCircle, Menu,
  MessageCircle, PanelRightClose, PanelRightOpen, Search, Send, ShieldCheck,
  Table2, Upload, X,
} from "lucide-react";
import { RowVaultMark } from "@/components/rowvault-mark";
import { api } from "@/lib/api";
import type { AnalyzeResponse, DatasetMeta, InspectResponse, SampleDataset } from "@/lib/types";
import { cn } from "@/lib/utils";

 type View = "overview" | "audit" | "anomalies" | "grid";
 type Row = Record<string, unknown>;
 type Dataset = SampleDataset & { file_name: string };
 type Message = { id: string; role: "user" | "assistant"; content: string; kind?: "analysis" | "status"; script?: string | null; saved?: boolean };
 type Anomaly = { source: Row; date: string; value: number; expected: number; change: number; z: number; direction: "spike" | "drop"; rowIndex: number | null; metric: string };

const NAV: { id: View; label: string; icon: typeof Database }[] = [
  { id: "overview", label: "Overview", icon: BarChart3 },
  { id: "audit", label: "Data Audit", icon: GitCompareArrows },
  { id: "anomalies", label: "Anomalies", icon: AlertTriangle },
  { id: "grid", label: "Data Grid", icon: Table2 },
];
const PROMPTS = ["Flag top anomalies", "Show cleaning diff", "Top revenue drivers", "Explain recent trend"];
const FALLBACK_SAMPLES: Dataset[] = [
  { id: "retail-ops", name: "Retail Operations", description: "Retail orders with inconsistent categories, missing values, and a quantity anomaly.", path: "", format: "csv", domain: "Retail", file_path: "", rows: 1204, columns: 9, size_bytes: 0, file_name: "retail_operations_messy.csv" },
  { id: "finance-expenses", name: "Finance Expenses", description: "Department spending with mixed currencies, duplicate invoices, and a cost spike.", path: "", format: "csv", domain: "Finance", file_path: "", rows: 842, columns: 8, size_bytes: 0, file_name: "finance_expenses_messy.csv" },
  { id: "sales-demo", name: "Sales Demo", description: "Sales records with formatting inconsistencies, duplicates, and outlier revenue.", path: "", format: "csv", domain: "Sales", file_path: "", rows: 926, columns: 7, size_bytes: 0, file_name: "dirty_sales.csv" },
];
const enter = { duration: 0.45, ease: [0.22, 1, 0.36, 1] as const };

function formatNumber(value: number, digits = 0) {
  return Number.isFinite(value) ? value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "—";
}
function displayCell(value: unknown) {
  if (value === null || value === undefined || value === "") return "NULL";
  if (typeof value === "number") return formatNumber(value, Number.isInteger(value) ? 0 : 2);
  return String(value);
}
function parseNumeric(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (value === null || value === undefined || value === "") return null;
  const number = Number(String(value).replace(/[$€£₼,%\s]/g, ""));
  return Number.isFinite(number) ? number : null;
}
function humanizeColumn(value: string) {
  return value.replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
function humanizeChartTitle(value: string) {
  const normalized = value.toLowerCase();
  if (/units?\s+by\s+order[_ ]?date/.test(normalized)) return "Units Sold Over Time";
  if (/units?\s+by\s+order[_ ]?id/.test(normalized)) return "Top Orders by Volume";
  if (/by\s+.*date|trend|time series/.test(normalized)) return "Units Sold Over Time";
  if (/by\s+.*order[_ ]?id/.test(normalized)) return "Top Orders by Volume";
  return humanizeColumn(value);
}
function fmtDate(value: unknown) {
  const raw = String(value ?? "");
  if (/^row[_ -]?\d+$/i.test(raw)) return raw.replace(/[_-]/g, " ").replace(/^row/i, "Row");
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? raw || "Undated" : new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date);
}
function anomalyCount(payload: AnalyzeResponse["anomalies"]) {
  if (Array.isArray(payload)) return payload.length;
  if (!payload || typeof payload !== "object") return 0;
  const object = payload as Record<string, unknown>;
  if (Array.isArray(object.flagged_rows)) return object.flagged_rows.length;
  if (Array.isArray(object.anomalies)) return object.anomalies.length;
  if (typeof object.count === "number") return object.count;
  return 0;
}
function normalizeAnomalies(payload: AnalyzeResponse["anomalies"], rows: Row[], metricHint: string): Anomaly[] {
  let list: unknown[] = [];
  if (Array.isArray(payload)) list = payload;
  else if (payload && typeof payload === "object") {
    const obj = payload as Record<string, unknown>;
    if (Array.isArray(obj.flagged_rows)) list = obj.flagged_rows;
    else if (Array.isArray(obj.anomalies)) list = obj.anomalies;
    else if (Array.isArray(obj.items)) list = obj.items;
  }
  return list.flatMap((entry) => {
    let raw: unknown = entry;
    if (typeof raw === "string") {
      try { raw = JSON.parse(raw); } catch { return []; }
    }
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return [];
    const source = raw as Row;
    if (typeof source.message === "string" && source.message.trim().startsWith("{")) {
      try { Object.assign(source, JSON.parse(source.message)); } catch { /* keep parsed object fields */ }
    }
    const value = parseNumeric(source.value ?? source.revenue ?? source.actual);
    const z = parseNumeric(source.z_score ?? source.zScore) ?? 0;
    const deviation = parseNumeric(source.deviation_from_mean ?? source.deviation);
    const expected = parseNumeric(source.expected ?? source.mean) ?? (value !== null && deviation !== null ? value - deviation : 0);
    if (value === null) return [];
    const date = String(source.date ?? source.timestamp ?? source.order_date ?? source.label ?? "");
    const dateKey = date.slice(0, 10);
    const matched = rows.findIndex((row) => Object.values(row).some((cell) => String(cell ?? "").slice(0, 10) === dateKey));
    const suppliedIndex = parseNumeric(source.row_index ?? source.row ?? source.index);
    const change = expected !== 0 ? ((value - expected) / Math.abs(expected)) * 100 : 0;
    return [{ source, date, value, expected, change, z, direction: String(source.direction ?? "").toLowerCase() === "drop" || value < expected ? "drop" as const : "spike" as const, rowIndex: suppliedIndex !== null ? Math.max(0, Math.floor(suppliedIndex)) : matched >= 0 ? matched : null, metric: String(source.metric ?? source.column ?? (metricHint || "Value")) }];
  });
}
function downloadBlob(content: string, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function rowsToCsv(rows: Row[]) {
  const columns = Object.keys(rows[0] || {});
  const escape = (value: unknown) => `"${String(value ?? "").replace(/"/g, '""')}"`;
  return [columns.map(escape).join(","), ...rows.map((row) => columns.map((column) => escape(row[column])).join(","))].join("\n");
}
function buildPreviewBreakdown(rows: Row[]) {
  if (!rows.length) return null;
  const columns = Object.keys(rows[0]);
  const metricColumn = ["units", "quantity", "revenue", "sales", "amount"].find((candidate) => columns.some((column) => column.toLowerCase().includes(candidate))) || columns.find((column) => rows.filter((row) => parseNumeric(row[column]) !== null).length >= Math.ceil(rows.length * 0.6));
  const categoryColumn = ["category", "product", "channel", "region", "department", "city", "order_id"].find((candidate) => columns.some((column) => column.toLowerCase().includes(candidate)));
  if (!metricColumn || !categoryColumn) return null;
  const metric = columns.find((column) => column.toLowerCase().includes(metricColumn)) || metricColumn;
  const category = columns.find((column) => column.toLowerCase().includes(categoryColumn)) || categoryColumn;
  const groups = new Map<string, number>();
  rows.forEach((row) => {
    const label = String(row[category] ?? "Unknown").trim() || "Unknown";
    groups.set(label, (groups.get(label) || 0) + (parseNumeric(row[metric]) || 0));
  });
  const points = [...groups.entries()].sort((first, second) => second[1] - first[1]).slice(0, 8).map(([label, value]) => ({ label: label.length > 18 ? `${label.slice(0, 17)}…` : label, value }));
  if (!points.length) return null;
  const title = categoryColumn === "order_id" ? "Top Orders by Volume" : metricColumn === "units" || metricColumn === "quantity" ? "Units Sold by Category" : `${humanizeColumn(metric)} by ${humanizeColumn(category)}`;
  return { title, points, kind: "bar" };
}
function highlightPython(script: string) {
  const keywords = /^(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|pass|True|False|None|and|or|not)$/;
  const tokens = script.split(/(#.*$|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|pass|True|False|None|and|or|not)\b|\b\d+(?:\.\d+)?\b)/gm);
  return tokens.map((token, index) => {
    const weight = keywords.test(token) ? "font-semibold" : /^\d/.test(token) ? "font-medium" : undefined;
    return <span key={`${index}-${token.slice(0, 8)}`} className={weight}>{token}</span>;
  });
}
function localAnswer(question: string, analysis: AnalyzeResponse | null, rows: Row[]) {
  const q = question.toLowerCase();
  const count = Array.isArray(analysis?.anomalies) ? analysis.anomalies.length : Number((analysis?.anomalies as { count?: number } | undefined)?.count ?? 0);
  if (!analysis) return `I’m looking at ${rows.length.toLocaleString()} preview rows from the active dataset. Run the cleaning pipeline for verified quality metrics, anomaly detection, and full analytical context.`;
  if (/anomal|outlier|spike|drop/.test(q)) return count ? `${count} anomal${count === 1 ? "y is" : "ies are"} flagged in the pipeline output. Review the anomaly cards for the observed value, expected baseline, and Z-score before drawing a conclusion.` : "The pipeline did not flag any anomalies in this run. The dataset still contains a preview of the cleaned records for a closer look.";
  if (/clean|audit|diff|change/.test(q)) return `${analysis.cleaning.audit_entry_count.toLocaleString()} audit actions were recorded across ${analysis.cleaned.columns} columns. ${analysis.cleaning.rows_after.toLocaleString()} of ${analysis.cleaning.rows_before.toLocaleString()} rows were preserved, with completeness at ${analysis.cleaning.completeness_after_pct.toFixed(1)}%.`;
  if (/trend|revenue|driver|category|top/.test(q)) {
    const chartCandidates = Object.values(analysis.charts || {}).filter((item) => item.points?.length); const chart = /driver|category|top/.test(q) ? chartCandidates[1] || chartCandidates[0] : chartCandidates[0];
    const top = chart?.points?.slice().sort((a, b) => b.value - a.value)[0];
    return top ? `${humanizeChartTitle(chart.title)} shows ${top.label} as the largest visible segment at ${formatNumber(top.value, 2)}. This is based on the pipeline’s returned chart series.` : `The pipeline returned ${analysis.kpis.length} KPI values, but no chart series is available for this dataset. The visible data grid can still be searched and sorted.`;
  }
  return `For ${analysis.source.file_name}, ${analysis.cleaning.rows_after.toLocaleString()} rows are available after processing. Data health is ${analysis.cleaning.completeness_after_pct.toFixed(1)}%, with ${count} anomalies flagged and ${analysis.cleaning.audit_entry_count.toLocaleString()} audit actions recorded.`;
}

function AnimatedValue({ value, percent = false }: { value: number; percent?: boolean }) {
  const spring = useSpring(0, { mass: 0.65, stiffness: 80, damping: 20 });
  const text = useTransform(spring, (current) => `${formatNumber(percent ? Number(current.toFixed(1)) : Math.round(current), percent ? 1 : 0)}${percent ? "%" : ""}`);
  useEffect(() => { spring.set(Number.isFinite(value) ? value : 0); }, [spring, value]);
  return <motion.span>{text}</motion.span>;
}

function Brand({ compact = false }: { compact?: boolean }) {
  return <div className="flex min-w-0 items-center gap-3">
    <RowVaultMark className="size-9 shrink-0 text-[var(--text)]" />
    {!compact && <div className="min-w-0"><p className="truncate text-sm font-semibold tracking-tight">RowVault</p><p className="truncate text-xs text-[var(--muted)]">Local-First BI</p></div>}
  </div>;
}

function KpiCard({ label, value, note, percent = false, icon: Icon, tone = "default" }: { label: string; value: number | null; note: string; percent?: boolean; icon: typeof Database; tone?: "default" | "good" | "warn" }) {
  const toneClass = tone === "good" ? "text-[var(--positive)]" : tone === "warn" ? "text-[var(--warning)]" : "text-[var(--accent)]";
  return <motion.article layout whileHover={{ y: -2 }} transition={enter} className="kpi-card min-w-[220px] snap-start rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_18px_50px_-40px_rgba(9,9,11,.14)]">
    <div className="flex items-center justify-between gap-4"><p className="text-xs font-medium uppercase tracking-[.12em] text-[var(--muted)]">{label}</p><span className={cn("flex size-9 items-center justify-center rounded-xl bg-[var(--surface-2)]", toneClass)}><Icon size={16} /></span></div>
    <p className="mt-5 text-3xl font-semibold tracking-tight tabular-nums">{value === null ? "—" : <AnimatedValue value={value} percent={percent} />}</p>
    <p className="mt-2 text-sm text-[var(--muted)]">{note}</p>
  </motion.article>;
}

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: Array<{ value?: number }>; label?: string }) {
  if (!active || !payload?.length) return null;
  return <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 py-2 shadow-xl"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-1 text-sm font-semibold tabular-nums">{formatNumber(payload[0].value ?? 0, 2)}</p></div>;
}

function AnomalyCard({ anomaly, index, onInspect }: { anomaly: Anomaly; index: number; onInspect: (row: number | null) => void }) {
  const high = Math.abs(anomaly.z) >= 2.5;
  const tone = anomaly.direction === "drop" ? "drop" : "spike";
  const metricName = anomaly.metric.replace(/[_-]+/g, " ").trim();
  const showsUnits = /^(?:(?:total|sold)\s+)?(?:units?|quantity|qty)$/i.test(metricName);
  const showsCurrency = /\b(?:usd|dollar|revenue|amount|price|cost|spend)\b/i.test(metricName);
  const metricValue = (value: number) => `${showsCurrency ? "$" : ""}${formatNumber(value, 2)}${showsUnits ? " units" : ""}`;
  return <motion.article layout initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ ...enter, delay: Math.min(index * 0.06, 0.4) }} className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0"><p className="text-xs text-[var(--muted)]">{fmtDate(anomaly.date)}</p><h3 className="mt-1 text-base font-semibold">{humanizeColumn(anomaly.metric)}</h3></div>
      <span className={cn("rounded-full border px-3 py-1 text-xs font-semibold", tone === "drop" ? "border-[color-mix(in_srgb,var(--anomaly-rose)_25%,transparent)] bg-[var(--anomaly-rose-soft)] text-[var(--anomaly-rose)]" : "border-[color-mix(in_srgb,var(--anomaly-amber)_25%,transparent)] bg-[var(--anomaly-amber-soft)] text-[var(--anomaly-amber)]")}>{high ? (tone === "spike" ? "High Spike" : "Unusual Drop") : (tone === "spike" ? "Spike" : "Drop")}</span>
    </div>
    <p className="mt-5 text-sm leading-6"><span className="font-semibold tabular-nums">{metricValue(anomaly.value)}</span><span className="text-[var(--muted)]"> vs </span><span className="font-semibold tabular-nums">{metricValue(anomaly.expected)} expected</span><span className={cn("ml-2 font-medium tabular-nums", anomaly.change < 0 ? "text-[var(--anomaly-rose)]" : "text-[var(--anomaly-amber)]")}>{anomaly.change >= 0 ? "+" : ""}{formatNumber(anomaly.change, 1)}%</span></p>
    <div className="mt-4 flex items-center justify-between gap-3"><span className="rounded-full bg-[var(--surface-2)] px-2.5 py-1 font-mono text-xs text-[var(--muted)]">z = {formatNumber(anomaly.z, 2)}</span><button type="button" onClick={() => onInspect(anomaly.rowIndex)} className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface-2)] px-3 text-sm font-medium transition hover:border-[var(--accent)] hover:text-[var(--accent)]">Inspect Row <ArrowRight size={14} /></button></div>
  </motion.article>;
}

function EmptyWorkspace({ samples, loading, uploadBusy, dragOver, onSelect, onUploadClick, onDrop, onDrag }: { samples: Dataset[]; loading: boolean; uploadBusy: boolean; dragOver: boolean; onSelect: (item: Dataset) => void; onUploadClick: () => void; onDrop: (file: File) => void; onDrag: (active: boolean) => void }) {
  return <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={enter} className="mx-auto w-full max-w-5xl rounded-3xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_28px_90px_-60px_rgba(9,9,11,.08)] sm:p-8 lg:p-10">
    <div className="max-w-2xl"><p className="text-xs font-medium uppercase tracking-[.16em] text-[var(--muted)]">Local-first business intelligence</p><h1 className="mt-4 text-balance text-3xl font-semibold tracking-[-.04em] sm:text-4xl">Make every row easier to trust.</h1><p className="mt-3 max-w-xl text-pretty text-sm leading-6 text-[var(--muted)] sm:text-base">Bring in a spreadsheet, review the proposed cleanup, and get a clear picture of what changed—without losing the audit trail.</p></div>
    <button type="button" onDragOver={(event) => { event.preventDefault(); onDrag(true); }} onDragLeave={() => onDrag(false)} onDrop={(event) => { event.preventDefault(); onDrag(false); const file = event.dataTransfer.files?.[0]; if (file) onDrop(file); }} onClick={onUploadClick} className={cn("mt-7 flex min-h-48 w-full flex-col items-center justify-center rounded-2xl border border-dashed px-5 py-7 text-center transition sm:min-h-56", dragOver ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-[var(--border-strong)] bg-[var(--bg-subtle)] hover:border-[var(--accent)] hover:bg-[var(--surface-2)]")}>
      <span className="flex size-12 items-center justify-center rounded-2xl border border-[var(--border)] bg-[var(--surface)] text-[var(--accent)]">{uploadBusy ? <LoaderCircle size={20} className="animate-spin" /> : <Upload size={20} />}</span><span className="mt-4 text-base font-semibold">Drop a data file to get started</span><span className="mt-1 text-sm text-[var(--muted)]">CSV, XLSX, XLS, and JSON files</span><span className="mt-4 inline-flex min-h-11 items-center gap-2 rounded-xl bg-[var(--accent)] px-4 text-sm font-semibold text-[var(--bg)]"><Upload size={15} />Choose a file</span>
      <span className="mt-3 text-xs text-[var(--muted-2)]">.csv · .xlsx · .xls · .json</span>
    </button>
    <div className="mt-8"><div className="mb-3 flex items-center justify-between gap-3"><h2 className="text-sm font-semibold">Or explore a sample</h2><span className="text-xs text-[var(--muted)]">Three ready-to-run datasets</span></div><div className="grid gap-3 sm:grid-cols-3">{(loading ? FALLBACK_SAMPLES : samples).slice(0, 3).map((sample) => <button key={sample.id} type="button" disabled={!sample.file_path} onClick={() => onSelect(sample)} className="group min-h-28 rounded-2xl border border-[var(--border)] bg-[var(--bg-subtle)] p-4 text-left transition hover:-translate-y-0.5 hover:border-[var(--accent)] hover:bg-[var(--surface-2)] disabled:cursor-wait disabled:opacity-70"><div className="flex items-center justify-between gap-3"><span className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-[11px] font-medium text-[var(--muted)]">{sample.domain}</span><ArrowRight size={15} className="text-[var(--muted)] transition group-hover:translate-x-1 group-hover:text-[var(--accent)]" /></div><p className="mt-3 text-sm font-semibold">{sample.name}</p><p className="mt-1 text-xs leading-5 text-[var(--muted)]">{sample.description}</p></button>)}</div></div>
  </motion.section>;
}

function AnalystPanel({ messages, input, busy, datasetLoaded, onInput, onSend, onPrompt, onCopy, onSave, copied }: { messages: Message[]; input: string; busy: boolean; datasetLoaded: boolean; onInput: (value: string) => void; onSend: () => void; onPrompt: (value: string) => void; onCopy: () => void; onSave: (id: string) => void; copied: boolean }) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, busy]);
  return <div className="flex h-full min-h-0 flex-col">
    <div className="flex items-center justify-between gap-3 border-b border-[var(--border)] px-5 py-4"><div><div className="flex items-center gap-2"><span className="flex size-8 items-center justify-center rounded-md bg-[var(--surface-2)] text-[var(--text)]"><MessageCircle size={15} /></span><h2 className="text-sm font-semibold">Ask Analyst</h2></div><p className="mt-2 text-xs text-[var(--muted)]">Grounded in the active dataset</p></div><button type="button" onClick={onCopy} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs text-[var(--muted)] hover:text-[var(--text)]"><Clipboard size={13} />{copied ? "Copied" : "Copy last"}</button></div>
    <div className="flex-1 space-y-5 overflow-y-auto px-4 py-4 scroll-thin">{messages.map((message) => <article key={message.id} className={cn("rounded-2xl p-3.5", message.role === "user" ? "ml-6 bg-[var(--accent-soft)]" : "border border-[var(--border)] bg-[var(--surface)]")}><p className="mb-1.5 text-[10px] font-semibold uppercase tracking-[.12em] text-[var(--muted)]">{message.role === "user" ? "You" : "RowVault Analyst"}</p><p className="whitespace-pre-wrap text-sm leading-6">{message.content}</p>{message.kind === "analysis" && <div className="mt-3 flex flex-wrap gap-2"><button type="button" onClick={() => onSave(message.id)} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs font-medium hover:border-[var(--positive)] hover:text-[var(--positive)]"><Download size={13} />{message.saved ? "Saved to Obsidian" : "Save to Obsidian"}</button>{message.script && <button type="button" onClick={() => downloadBlob(message.script || "", "rowvault_pipeline.py", "text/x-python")} className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs font-medium hover:border-[var(--accent)] hover:text-[var(--accent)]"><Code2 size={13} />Download Python</button>}</div>}</article>)}{busy && <div className="flex items-center gap-2 px-2 text-sm text-[var(--muted)]"><LoaderCircle size={14} className="animate-spin" />Analyzing the active dataset…</div>}<div ref={endRef} /></div>
    <div className="border-t border-[var(--border)] p-4"><div className="mb-3 flex flex-wrap gap-2">{PROMPTS.map((prompt) => <button key={prompt} type="button" disabled={!datasetLoaded || busy} onClick={() => onPrompt(prompt)} className="min-h-10 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-xs text-[var(--muted)] transition hover:border-[var(--accent)] hover:text-[var(--text)] disabled:opacity-50">{prompt}</button>)}</div><div className="rounded-2xl border border-[var(--border-strong)] bg-[var(--surface)] p-2 focus-within:border-[var(--accent)] focus-within:ring-2 focus-within:ring-[var(--ring)]"><textarea value={input} onChange={(event) => onInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); onSend(); } }} rows={3} placeholder="Ask about trends, outliers, or cleaning…" className="w-full resize-none bg-transparent px-2 py-1.5 text-sm leading-6 outline-none placeholder:text-[var(--muted-2)]" /><div className="flex items-center justify-between gap-2"><span className="px-2 text-[11px] text-[var(--muted-2)]">Enter to send · Shift + Enter for a new line</span><button type="button" onClick={onSend} disabled={!input.trim() || busy || !datasetLoaded} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-[var(--accent)] px-4 text-sm font-semibold text-[var(--bg)] transition hover:brightness-105 disabled:cursor-not-allowed disabled:opacity-50"><Send size={14} />Send</button></div></div></div>
  </div>;
}

export default function Home() {
  const [samples, setSamples] = useState<Dataset[]>([]);
  const [selected, setSelected] = useState<Dataset | null>(null);
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);
  const [plan, setPlan] = useState<InspectResponse | null>(null);
  const [checkedIssues, setCheckedIssues] = useState<string[]>([]);
  const [view, setView] = useState<View>("overview");
  const [loadingSamples, setLoadingSamples] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [pipelineStage, setPipelineStage] = useState("");
  const [busy, setBusy] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [messages, setMessages] = useState<Message[]>([{ id: "welcome", role: "assistant", content: "Choose a sample or upload a dataset, then I can help interpret its quality, trends, and outliers." }]);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [analystOpen, setAnalystOpen] = useState(false);
  const [analystVisible, setAnalystVisible] = useState(true);
  const [dragOver, setDragOver] = useState(false);
  const [scriptOpen, setScriptOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [scriptCopied, setScriptCopied] = useState(false);
  const [toast, setToast] = useState("");
  const [gridQuery, setGridQuery] = useState("");
  const [datasetQuery, setDatasetQuery] = useState("");
  const [auditQuery, setAuditQuery] = useState("");
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(null);
  const [gridPage, setGridPage] = useState(1);
  const [gridRows, setGridRows] = useState<Row[]>([]);
  const [gridIndices, setGridIndices] = useState<number[]>([]);
  const [gridTotal, setGridTotal] = useState(0);
  const [highlightedRow, setHighlightedRow] = useState<number | null>(null);
  const [anomalyFilter, setAnomalyFilter] = useState("all");
  const [rawAnomalies, setRawAnomalies] = useState(false);
  const [rawAudit, setRawAudit] = useState(false);
  const [selectedExport, setSelectedExport] = useState("cleaned");
  const [datasetFilterOpen, setDatasetFilterOpen] = useState(false);
  const [fileName, setFileName] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const gridRef = useRef<HTMLElement>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => { api.samples().then((result) => setSamples((result.items || []).map((item) => ({ ...item, file_name: item.name || item.path.split(/[\\/]/).pop() || item.id })))).catch(() => setSamples(FALLBACK_SAMPLES)).finally(() => setLoadingSamples(false)); }, []);
  useEffect(() => () => { if (toastTimer.current) clearTimeout(toastTimer.current); }, []);
  const notify = (message: string) => { setToast(message); if (toastTimer.current) clearTimeout(toastTimer.current); toastTimer.current = setTimeout(() => setToast(""), 3000); };

  const rows = useMemo(() => (analysis?.cleaned?.preview_rows?.length ? analysis.cleaned.preview_rows : analysis?.dataset?.preview_rows || []) as Row[], [analysis]);
  const columns = useMemo(() => rows[0] ? Object.keys(rows[0]) : analysis?.dataset?.column_profiles?.map((column) => column.name) || plan?.dataset?.column_profiles?.map((column) => column.name) || [], [analysis, plan, rows]);
  const allCharts = useMemo(() => {
    const charts = Object.values(analysis?.charts || {}).filter((chart) => chart.points?.length);
    if (charts.length < 2) {
      const breakdown = buildPreviewBreakdown(rows);
      if (breakdown && !charts.some((chart) => chart.title === breakdown.title)) charts.push(breakdown);
    }
    return charts.slice(0, 2);
  }, [analysis, rows]);
  const metric = analysis?.kpis?.find((item) => /revenue|amount|sales|metric|units?|quantity/i.test(item.label))?.label || "Value";
  const anomalies = useMemo(() => normalizeAnomalies(analysis?.anomalies || [], rows, metric), [analysis, rows, metric]);
  const auditEntries = useMemo(() => ((analysis?.cleaning?.audit_entries || analysis?.cleaning?.audit_preview || []) as unknown as Row[]), [analysis]);
  const pageSize = 12;
  const totalPages = Math.max(1, Math.ceil(gridTotal / pageSize));
  const pageRows = gridRows;
  const visibleSamples = useMemo(() => samples.filter((sample) => `${sample.name} ${sample.file_name} ${sample.domain}`.toLowerCase().includes(datasetQuery.toLowerCase())), [samples, datasetQuery]);
  const selectedPath = selected?.file_path;
  useEffect(() => {
    if (view !== "grid" || !selectedPath) return;
    let active = true;
    void api.gridRows({ file_path: analysis?.cleaned?.file_path || selectedPath, offset: (gridPage - 1) * pageSize, limit: pageSize, search: gridQuery, sort_column: sort?.key, sort_direction: sort?.dir }).then((result) => {
      if (!active) return;
      setGridRows(result.rows);
      setGridIndices(result.indices);
      setGridTotal(result.total);
    }).catch(() => {
      if (!active) return;
      setGridRows([]);
      setGridIndices([]);
      setGridTotal(0);
    });
    return () => { active = false; };
  }, [view, selectedPath, analysis?.cleaned?.file_path, gridPage, gridQuery, sort]);
  const filteredAnomalies = anomalies.filter((anomaly) => anomalyFilter === "all" || (anomalyFilter === "high" ? Math.abs(anomaly.z) >= 2.5 : anomalyFilter === "low" ? Math.abs(anomaly.z) < 2.5 : anomaly.metric.toLowerCase().includes(anomalyFilter)));
  const filteredAudit = auditEntries.filter((entry) => !auditQuery || Object.values(entry).some((value) => String(value ?? "").toLowerCase().includes(auditQuery.toLowerCase())));
  const profiles = analysis?.dataset?.column_profiles || plan?.dataset?.column_profiles || [];

  async function selectDataset(dataset: Dataset) {
    if (!dataset.file_path) { notify("The sample API is unavailable. Try again when the local API is connected."); return; }
    setSelected(dataset); setFileName(dataset.file_name); setAnalysis(null); setView("overview"); setPlan(null); setCheckedIssues([]); setGridQuery(""); setSort(null); setGridPage(1); setGridRows([]); setGridIndices([]); setGridTotal(0); setSidebarOpen(false); setAnomalyFilter("all"); setHighlightedRow(null);
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", kind: "status", content: `${dataset.name} selected. Checking the dataset before any changes are applied.` }]);
    try {
      const nextPlan = await api.inspect(dataset.file_path);
      setPlan(nextPlan);
      setCheckedIssues(nextPlan.issues.filter((issue) => issue.default_enabled && issue.id !== "no_major_issues").map((issue) => issue.id));
    } catch (error) { notify(error instanceof Error ? error.message : "Could not inspect this dataset."); }
  }

  async function runAnalysis(skipCleaning = false) {
    if (!selected || analyzing) return;
    setAnalyzing(true); setPipelineStage("Scanning");
    const stages = ["Scanning", "Cleaning", "Computing KPIs", "Detecting anomalies"];
    let stageIndex = 0;
    const stageTimer = window.setInterval(() => { stageIndex = Math.min(stageIndex + 1, stages.length - 1); setPipelineStage(stages[stageIndex]); }, 700);
    try {
      const result = await api.analyze({ file_path: selected.file_path, selected_issue_ids: skipCleaning ? [] : checkedIssues, skip_cleaning: skipCleaning });
      setAnalysis(result); setPlan(null); setFileName(result.source.file_name); setView("overview"); setScriptOpen(false);
      setSelected((current) => current ? { ...current, rows: result.cleaning.rows_after, columns: result.cleaned.columns } : current);
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", kind: "analysis", content: `Pipeline complete for ${result.source.file_name}. ${result.cleaning.rows_after.toLocaleString()} of ${result.cleaning.rows_before.toLocaleString()} rows preserved, data health is ${result.cleaning.completeness_after_pct.toFixed(1)}%, and ${anomalyCount(result.anomalies)} anomalies were flagged.`, script: result.executed_script || null }]);
      notify(skipCleaning ? "Raw analysis complete" : "Cleaning and analysis complete");
    } catch (error) { notify(error instanceof Error ? error.message : "Analysis could not be completed."); }
    finally { clearInterval(stageTimer); setAnalyzing(false); setPipelineStage(""); }
  }

  async function uploadFile(file: File) {
    if (!/\.(csv|xlsx|xls|json)$/i.test(file.name)) { notify("Choose a CSV, Excel, or JSON file."); return; }
    setUploading(true);
    try {
      let upload = file;
      if (/\.json$/i.test(file.name)) {
        const parsed = JSON.parse(await file.text());
        const data: unknown[] = Array.isArray(parsed) ? parsed : Array.isArray(parsed?.rows) ? parsed.rows : [parsed];
        if (!data.length || data.some((row: unknown) => !row || typeof row !== "object" || Array.isArray(row))) throw new Error("JSON must contain an array of row objects or a single row object.");
        const normalized = data.map((row) => Object.fromEntries(Object.entries(row as Row).map(([key, value]) => [key, value && typeof value === "object" ? JSON.stringify(value) : value])));
        upload = new File([rowsToCsv(normalized)], file.name.replace(/\.json$/i, ".csv"), { type: "text/csv" });
      }
      const result = await api.upload(upload);
      const meta = result.dataset as DatasetMeta & { id?: string; name?: string; format?: string; domain?: string };
      const dataset: Dataset = { id: meta.id || crypto.randomUUID(), name: meta.name || file.name.replace(/\.[^.]+$/, ""), description: "Uploaded dataset", path: meta.file_path, format: meta.format || file.name.split(".").pop() || "csv", domain: meta.domain || "Uploaded", file_path: meta.file_path, rows: meta.rows, columns: meta.columns, size_bytes: meta.size_bytes, file_name: meta.file_name };
      setSamples((current) => [dataset, ...current.filter((item) => item.file_path !== dataset.file_path)]); setSelected(dataset); setFileName(dataset.file_name); setAnalysis(null); setView("overview"); setPlan(null); setSidebarOpen(false);
      const nextPlan = await api.inspect(dataset.file_path); setPlan(nextPlan); setCheckedIssues(nextPlan.issues.filter((issue) => issue.default_enabled && issue.id !== "no_major_issues").map((issue) => issue.id));
      notify(`${dataset.file_name} is ready for review`);
    } catch (error) { notify(error instanceof Error ? error.message : "Upload failed. Check the file and try again."); }
    finally { setUploading(false); if (fileRef.current) fileRef.current.value = ""; }
  }

  async function sendChat(text = chatInput) {
    const question = text.trim(); if (!question || busy || !selected) return;
    const userMessage: Message = { id: crypto.randomUUID(), role: "user", content: question };
    const nextMessages = [...messages, userMessage]; setMessages(nextMessages); setChatInput(""); setBusy(true);
    try {
      const response = await api.chat({ message: question, file_path: analysis?.cleaned?.file_path || selected.file_path, history: nextMessages.slice(-10).map(({ role, content }) => ({ role, content })) });
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", kind: "analysis", content: response.answer || localAnswer(question, analysis, rows) }]);
    } catch {
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", kind: "analysis", content: localAnswer(question, analysis, rows) }]);
    } finally { setBusy(false); }
  }

  async function saveToObsidian(id: string) {
    const message = messages.find((item) => item.id === id); if (!message || !selected) return;
    try {
      await api.exportObsidian({ title: `RowVault Insight — ${selected.file_name.replace(/\.[^.]+$/, "")}`, content: message.content, dataset_name: selected.file_name });
      setMessages((current) => current.map((item) => item.id === id ? { ...item, saved: true } : item)); notify("Saved to RowVault Obsidian Vault");
    } catch { notify("Could not save to Obsidian. Your insight is still available here."); }
  }
  async function copyLast() {
    const last = messages.filter((item) => item.role === "assistant").at(-1)?.content;
    if (!last) return;
    try { await navigator.clipboard.writeText(last); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { notify("Clipboard access is unavailable in this browser."); }
  }
  async function copyScript(script: string) {
    try { await navigator.clipboard.writeText(script); setScriptCopied(true); window.setTimeout(() => setScriptCopied(false), 1400); }
    catch { notify("Clipboard access is unavailable in this browser."); }
  }
  async function saveExecutiveBrief() {
    if (!analysis || !selected) return;
    const content = `# Executive Brief — ${selected.file_name}\n\n- Rows preserved: ${analysis.cleaning.rows_after}/${analysis.cleaning.rows_before}\n- Completeness: ${analysis.cleaning.completeness_after_pct.toFixed(1)}%\n- Audit actions: ${analysis.cleaning.audit_entry_count}\n- Anomalies flagged: ${anomalies.length}\n\n${analysis.cleaning.summary?.join("\n") || "Review the RowVault workspace for the complete analysis."}`;
    try { await api.exportObsidian({ title: `Executive Brief — ${selected.file_name}`, content, dataset_name: selected.file_name }); notify("Saved to RowVault Obsidian Vault"); }
    catch { notify("Could not save to Obsidian. Your brief is still available here."); }
  }
  function exportData(kind: string) {
    if (!analysis || !selected) { notify("Run the pipeline before exporting results."); return; }
    const baseName = selected.file_name.replace(/\.[^.]+$/, "").replace(/[^a-z0-9_-]/gi, "_");
    if (kind === "cleaned-csv") { window.location.assign(api.artifactUrl("cleaned")); return; }
    if (kind === "cleaned-json") { window.location.assign(api.artifactUrl("cleaned", "json")); return; }
    if (kind === "cleaned-xlsx") { window.location.assign(api.artifactUrl("cleaned", "xlsx")); return; }
    if (kind === "audit-json") { window.location.assign(api.artifactUrl("audit", "json")); return; }
    if (kind === "summary-md") {
      const content = `# Executive Summary — ${selected.file_name}\n\n- Rows preserved: ${analysis.cleaning.rows_after.toLocaleString()} / ${analysis.cleaning.rows_before.toLocaleString()}\n- Completeness: ${analysis.cleaning.completeness_after_pct.toFixed(1)}%\n- Audit actions: ${analysis.cleaning.audit_entry_count.toLocaleString()}\n- Anomalies: ${anomalies.length}\n\n${analysis.cleaning.summary?.join("\n") || "Review the RowVault workspace for the full analysis."}`;
      downloadBlob(content, `${baseName}_executive_summary.md`, "text/markdown"); return;
    }
    if (kind === "python") { downloadBlob(analysis.executed_script || "# No executed script is available for this run.\n", `${baseName}_pipeline.py`, "text/x-python"); return; }
  }
  function inspectAnomalyRow(index: number | null) {
    setHighlightedRow(index); setView("grid"); setAnalystOpen(false); setSidebarOpen(false); setGridQuery(""); setSort(null); setGridPage(index === null ? 1 : Math.floor(index / pageSize) + 1);
    window.setTimeout(() => gridRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 0);
    if (index === null) notify("The matching record is outside the current preview. Use the grid search to locate it.");
  }
  function changeView(next: View) { setView(next); setSidebarOpen(false); setAnalystOpen(false); }
  const rawData = analysis?.executed_script || plan?.proposed_script || "# Select a dataset to preview the reproducible pipeline script.\n";

  const renderSidebarContent = (drawer = false, collapsed = false) => <div className="flex h-full min-h-0 flex-col">
    <div className={cn("flex h-[76px] items-center border-b border-[var(--border)]", collapsed ? "flex-col justify-center gap-1 px-0" : "justify-between px-5")}><Brand compact={collapsed} />{!drawer && <button type="button" onClick={() => setSidebarCollapsed((value) => !value)} aria-label={sidebarCollapsed ? "Expand navigation" : "Collapse navigation"} title={sidebarCollapsed ? "Expand navigation" : "Collapse navigation"} className="flex size-8 shrink-0 items-center justify-center rounded-lg text-[var(--muted)] hover:bg-[var(--surface-2)]">{sidebarCollapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}</button>}{drawer && <button onClick={() => setSidebarOpen(false)} aria-label="Close navigation" className="flex size-11 items-center justify-center rounded-xl hover:bg-[var(--surface-2)]"><X size={18} /></button>}</div>
    <div className={cn("pt-5", collapsed ? "px-2" : "px-4")}><p className={cn("mb-2 px-2 text-[10px] font-semibold uppercase tracking-[.16em] text-[var(--muted-2)]", collapsed && "sr-only")}>Workspace</p><nav className="space-y-1" aria-label="Workspace views">{NAV.map(({ id, label, icon: Icon }) => <button key={id} onClick={() => changeView(id)} aria-label={label} title={collapsed ? label : undefined} aria-current={view === id ? "page" : undefined} className={cn("relative flex min-h-11 w-full items-center rounded-xl text-left text-sm transition", collapsed ? "justify-center px-2" : "gap-3 px-3", view === id ? "font-semibold text-[var(--accent)]" : "text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]")}>{view === id && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-xl border border-[var(--border)] bg-[var(--surface)]" transition={enter} />}<Icon size={17} className="relative z-[1]" /><span className={cn("relative z-[1]", collapsed && "sr-only")}>{label}</span>{!collapsed && id === "anomalies" && anomalies.length > 0 && <span className="relative z-[1] ml-auto rounded-full bg-[var(--warning-soft)] px-2 py-0.5 text-[10px] font-semibold text-[var(--warning)]">{anomalies.length}</span>}</button>)}</nav></div>
    <div className={cn("mt-6 flex min-h-0 flex-1 flex-col border-t border-[var(--border)] pt-5", collapsed ? "px-2" : "px-4")}><div className="mb-2 flex items-center justify-between px-2"><p className={cn("text-[10px] font-semibold uppercase tracking-[.16em] text-[var(--muted-2)]", collapsed && "sr-only")}>Datasets</p><button type="button" onClick={() => setDatasetFilterOpen((value) => !value)} aria-label="Filter datasets" className="flex size-9 items-center justify-center rounded-lg text-[var(--muted)] hover:bg-[var(--surface-2)]"><Filter size={14} /></button></div>{datasetFilterOpen && !collapsed && <div className="relative mb-2"><Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" /><input autoFocus value={datasetQuery} onChange={(event) => setDatasetQuery(event.target.value)} placeholder="Filter datasets" className="h-11 w-full rounded-xl border border-[var(--border)] bg-[var(--surface)] pl-9 pr-3 text-sm outline-none focus:border-[var(--accent)]" /></div>}<div className="min-h-0 flex-1 space-y-1 overflow-y-auto scroll-thin">{(loadingSamples ? FALLBACK_SAMPLES : visibleSamples).map((sample) => <button key={sample.id} onClick={() => void selectDataset(sample)} disabled={!sample.file_path} className={cn("w-full rounded-xl py-3 text-left transition hover:bg-[var(--surface-2)] disabled:opacity-55", collapsed ? "px-2 text-center" : "px-3", selected?.file_path === sample.file_path && "bg-[var(--surface-2)]") } title={collapsed ? sample.name : undefined}>{collapsed ? <Database size={16} className="mx-auto" /> : <><span className="block truncate text-sm font-medium">{sample.name}</span><span className="mt-1 block text-xs text-[var(--muted)]">{sample.rows.toLocaleString()} rows · {sample.columns} cols</span></>}</button>)}</div><button type="button" onClick={() => fileRef.current?.click()} className="mt-3 flex min-h-11 items-center justify-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] text-sm font-medium hover:border-[var(--accent)]"><Upload size={15} />{!collapsed && "Upload dataset"}</button>{!collapsed && <div className="mt-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3"><div className="flex items-center gap-2 text-xs font-medium"><span className={cn("size-2 rounded-full", loadingSamples ? "animate-pulse bg-[var(--warning)]" : samples.length ? "bg-[var(--primary)]" : "bg-[var(--warning)]")} />{loadingSamples ? "Connecting" : samples.length ? "Workspace ready" : "Local API unavailable"}</div><p className="mt-1 truncate text-[11px] text-[var(--muted)]">{api.base.replace(/^https?:\/\//, "")}</p></div>}</div>
  </div>;

  return <div className="min-h-screen overflow-x-hidden bg-[var(--bg)] text-[var(--text)]">
    <div className="flex min-h-screen">
      <aside className={cn("hidden shrink-0 border-r border-[var(--border)] bg-[var(--bg-subtle)] transition-[width] duration-300 xl:block", sidebarCollapsed ? "w-16" : "w-64")}>{renderSidebarContent(false, sidebarCollapsed)}</aside>
      <AnimatePresence>{sidebarOpen && <><motion.button aria-label="Close navigation overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setSidebarOpen(false)} className="fixed inset-0 z-40 bg-black/55 xl:hidden" /><motion.aside initial={{ x: -340 }} animate={{ x: 0 }} exit={{ x: -340 }} transition={enter} className="fixed inset-y-0 left-0 z-50 w-[min(84vw,320px)] border-r border-[var(--border)] bg-[var(--bg-subtle)] shadow-2xl xl:hidden">{renderSidebarContent(true)}</motion.aside></>}</AnimatePresence>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-14 z-30 flex min-h-[68px] items-center justify-between gap-3 border-b border-[var(--border)] bg-[color-mix(in_srgb,var(--bg)_90%,transparent)] px-4 backdrop-blur-xl sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3"><button type="button" onClick={() => setSidebarOpen(true)} aria-label="Open navigation" className="flex size-11 shrink-0 items-center justify-center rounded-xl border border-[var(--border)] bg-[var(--surface)] xl:hidden"><Menu size={18} /></button><span className="xl:hidden"><Brand compact /></span><div className="hidden min-w-0 items-center gap-2 text-sm sm:flex"><span className="text-[var(--muted)]">Workspace</span><ChevronRight size={14} className="text-[var(--muted-2)]" /><span className="truncate font-medium">{selected?.name || "Your data, clearly"}</span></div><h1 className="truncate text-sm font-semibold sm:hidden">{selected?.name || "RowVault"}</h1>{analysis && <span className="hidden items-center gap-1.5 rounded-full bg-[var(--positive-soft)] px-2.5 py-1 text-xs font-medium text-[var(--positive)] md:inline-flex"><ShieldCheck size={13} />Analysis ready</span>}</div>
          <div className="flex shrink-0 items-center gap-2"><button type="button" onClick={() => fileRef.current?.click()} aria-label="Upload dataset" className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-medium hover:border-[var(--accent)]"><Upload size={15} /><span className="hidden sm:inline">Upload</span></button>{selected && <button type="button" onClick={() => analysis ? void runAnalysis() : plan ? void runAnalysis() : undefined} disabled={analyzing || !selected} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-[var(--primary)] px-3 text-sm font-semibold text-[var(--bg)] transition hover:brightness-105 disabled:opacity-60 sm:px-4">{analyzing ? <LoaderCircle size={15} className="animate-spin" /> : <ArrowRight size={15} />}<span className="hidden sm:inline">{analyzing ? pipelineStage : analysis ? "Run again" : "Review & run"}</span><span className="sm:hidden">{analyzing ? "Running" : "Run"}</span></button>}{selected && <button type="button" aria-label={analystVisible ? "Collapse analyst panel" : "Open analyst panel"} onClick={() => setAnalystVisible((value) => !value)} className="hidden size-11 items-center justify-center rounded-xl border border-[var(--border)] bg-[var(--surface)] xl:flex">{analystVisible ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}</button>}</div>
        </header>
        <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls,.json" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); }} />
        <div className="flex min-h-0 flex-1">
          <main className="min-w-0 flex-1 px-4 py-5 sm:px-6 sm:py-7 lg:px-8">
            {!selected ? <EmptyWorkspace samples={samples} loading={loadingSamples} uploadBusy={uploading} dragOver={dragOver} onSelect={(item) => void selectDataset(item)} onUploadClick={() => fileRef.current?.click()} onDrop={(file) => void uploadFile(file)} onDrag={setDragOver} /> : <div className="mx-auto max-w-[1600px] space-y-6">
              <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div className="min-w-0"><div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]"><span className="rounded-full border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1">{selected.domain}</span><span>{selected.rows.toLocaleString()} rows</span><span aria-hidden="true">·</span><span>{selected.columns} columns</span><span aria-hidden="true">·</span><span className="max-w-[240px] truncate">{fileName}</span></div><h2 className="mt-4 text-balance text-3xl font-semibold tracking-[-.04em] sm:text-4xl">{analysis ? "Your data, in focus." : "A clearer view starts here."}</h2><p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--muted)]">{analysis ? "A decision-ready snapshot, with every cleanup action traceable." : "Review the proposed cleaning steps before the pipeline changes anything."}</p></div>{analysis && <div className="flex flex-wrap gap-2"><label className="sr-only" htmlFor="export-format">Export format</label><div className="flex min-h-11 items-center rounded-xl border border-[var(--border)] bg-[var(--surface)] pl-3"><Download size={14} className="text-[var(--muted)]" /><select id="export-format" value={selectedExport} onChange={(event) => setSelectedExport(event.target.value)} className="min-h-10 max-w-40 bg-transparent px-2 text-sm outline-none"><option value="cleaned">Cleaned dataset</option><option value="audit">Structured audit log</option><option value="summary">Executive summary</option><option value="python">Pipeline script</option></select><button type="button" onClick={() => exportData(({ cleaned: "cleaned-csv", audit: "audit-json", summary: "summary-md", python: "python" } as Record<string, string>)[selectedExport])} className="mr-1 flex min-h-9 items-center gap-1.5 rounded-lg bg-[var(--surface-2)] px-3 text-xs font-semibold hover:text-[var(--accent)]">Export <ChevronDown size={13} /></button></div><details className="relative"><summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-sm"><FileSpreadsheet size={15} />Formats</summary><div className="absolute right-0 z-20 mt-2 w-56 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-2 shadow-xl">{[["cleaned-csv", "Cleaned dataset · CSV"], ["cleaned-json", "Cleaned dataset · JSON"], ["cleaned-xlsx", "Excel workbook · XLSX"], ["audit-json", "Structured audit · JSON"], ["summary-md", "Executive summary · MD"], ["python", "Pipeline script · PY"]].map(([key, label]) => <button key={key} type="button" onClick={() => exportData(key)} className="flex min-h-10 w-full items-center rounded-xl px-3 text-left text-xs hover:bg-[var(--surface-2)]">{label}</button>)}</div></details></div>}</section>

              {plan && <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={enter} className="overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-col gap-4 border-b border-[var(--border)] p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6"><div><div className="flex flex-wrap items-center gap-2"><ShieldCheck size={17} className="text-[var(--positive)]" /><h3 className="font-semibold">Pre-flight approval</h3><span className="rounded-full bg-[var(--surface-2)] px-2.5 py-1 text-xs text-[var(--muted)]">{plan.issues.length} checks</span></div><p className="mt-2 text-sm leading-6 text-[var(--muted)]">Review the proposed changes. Your original data remains untouched.</p></div><div className="flex flex-wrap gap-2"><button type="button" onClick={() => void runAnalysis(true)} disabled={analyzing} className="min-h-11 rounded-xl border border-[var(--border)] px-4 text-sm font-medium hover:bg-[var(--surface-2)] disabled:opacity-50">Skip cleaning</button><button type="button" onClick={() => void runAnalysis(false)} disabled={analyzing} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-[var(--primary)] px-4 text-sm font-semibold text-[var(--bg)] disabled:opacity-50">{analyzing ? <LoaderCircle size={15} className="animate-spin" /> : <Check size={15} />}{analyzing ? `${pipelineStage}…` : "Approve & Run Script"}</button></div></div><div className="divide-y divide-[var(--border)]">{plan.issues.map((issue) => <label key={issue.id} className="flex cursor-pointer items-start gap-3 px-5 py-4 hover:bg-[var(--surface-2)]/60 sm:px-6"><input type="checkbox" checked={issue.id === "no_major_issues" || checkedIssues.includes(issue.id)} disabled={issue.id === "no_major_issues"} onChange={(event) => setCheckedIssues((current) => event.target.checked ? [...current, issue.id] : current.filter((id) => id !== issue.id))} className="mt-1 size-4 accent-[var(--primary)]" /><span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2 text-sm font-medium">{issue.title}<span className="rounded-full bg-[var(--surface-2)] px-2 py-0.5 text-xs text-[var(--muted)]">{issue.affected_rows.toLocaleString()} rows</span></span><span className="mt-1 block text-sm leading-6 text-[var(--muted)]">{issue.description}</span></span></label>)}</div><div className="border-t border-[var(--border)] p-5 sm:px-6"><button type="button" onClick={() => setScriptOpen((value) => !value)} className="inline-flex min-h-11 items-center gap-2 text-sm font-medium hover:text-[var(--accent)]"><Code2 size={15} />Preview Python Script<ChevronDown size={14} className={cn("transition-transform", scriptOpen && "rotate-180")} /></button><AnimatePresence initial={false}>{scriptOpen && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={enter} className="overflow-hidden"><div className="mt-3 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--code-surface)]"><div className="flex items-center justify-between border-b border-[var(--border)] px-3 py-2"><span className="font-mono text-xs text-[var(--muted)]">rowvault_cleaning.py</span><button type="button" onClick={() => void copyScript(plan.proposed_script || "")}
                              className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-[var(--border)] px-3 text-xs text-[var(--code-text)]">{scriptCopied ? <Check size={13} /> : <Clipboard size={13} />}{scriptCopied ? "Copied" : "Copy Code"}</button></div><pre className="max-h-72 overflow-auto bg-[var(--code-surface)] p-4 font-mono text-xs leading-6 text-[var(--code-text)]"><code>{highlightPython(plan.proposed_script || "")}</code></pre></div></motion.div>}</AnimatePresence></div></motion.section>}

              <div className="-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-2 scroll-thin sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:px-0 lg:grid-cols-4">{[
                { label: "Rows", value: analysis?.cleaning.rows_after ?? selected.rows, note: analysis ? `${analysis.cleaning.rows_before.toLocaleString()} source rows` : "in this dataset", icon: Database, tone: "default" as const },
                { label: "Columns", value: analysis?.cleaned.columns ?? selected.columns, note: analysis ? "schema reviewed" : "detected in source", icon: Table2, tone: "default" as const },
                { label: "Audit Actions", value: analysis?.cleaning.audit_entry_count ?? null, note: analysis ? "changes recorded" : "run pipeline to calculate", icon: FileText, tone: "default" as const },
                { label: "Outliers", value: analysis ? anomalyCount(analysis.anomalies) : null, note: analysis ? anomalies.length ? "flagged for review" : "none flagged" : "run pipeline to detect", icon: AlertTriangle, tone: anomalies.length ? "warn" as const : "default" as const },
              ].map((item) => <KpiCard key={item.label} {...item} />)}</div>

              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border)] bg-[var(--surface)] px-3 py-2"><div className="flex min-w-0 gap-1 overflow-x-auto" role="tablist" aria-label="Workspace view">{NAV.map(({ id, label, icon: Icon }) => <button key={id} role="tab" aria-selected={view === id} onClick={() => changeView(id)} className={cn("relative flex min-h-11 shrink-0 items-center gap-2 rounded-xl px-3 text-sm transition", view === id ? "font-semibold text-[var(--accent)]" : "text-[var(--muted)] hover:text-[var(--text)]")}>{view === id && <motion.span layoutId="view-active" className="absolute inset-0 rounded-xl bg-[var(--accent-soft)]" transition={enter} />}<Icon size={15} className="relative" /><span className="relative">{label}</span></button>)}</div>{analysis && <span className="hidden items-center gap-1.5 pr-2 text-xs text-[var(--muted)] sm:inline-flex"><Check size={13} className="text-[var(--positive)]" />{Math.max(0, analysis.cleaning.rows_before - analysis.cleaning.rows_after)} rows dropped</span>}</div>

              {view === "overview" && <>
                {analysis ? <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6"><div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between"><div><div className="flex flex-wrap items-center gap-2"><FileText size={16} className="text-[var(--muted)]" /><p className="text-xs font-semibold uppercase tracking-[.14em] text-[var(--muted)]">Executive brief</p><span className="rounded-full bg-[var(--positive-soft)] px-2.5 py-1 text-xs font-medium text-[var(--positive)]">Analysis complete</span></div><h3 className="mt-3 text-xl font-semibold tracking-tight">{analysis.cleaning.completeness_after_pct >= 95 ? "A strong foundation for decisions." : "A few quality signals need a closer look."}</h3><p className="mt-2 max-w-3xl text-sm leading-6 text-[var(--muted)]">{analysis.cleaning.summary?.[0] || `${analysis.cleaning.rows_after.toLocaleString()} rows preserved. ${anomalies.length} anomalies flagged for review; ${analysis.cleaning.audit_entry_count.toLocaleString()} changes recorded in the audit trail.`}</p></div><div className="flex flex-wrap gap-2"><button type="button" onClick={() => exportData("summary-md")} className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-sm font-medium hover:border-[var(--accent)]"><FileText size={15} />Download Report</button><button type="button" onClick={() => void saveExecutiveBrief()} className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-sm font-medium hover:border-[var(--positive)] hover:text-[var(--positive)]"><BookmarkPlus size={15} />Save to Obsidian</button></div></div><div className="mt-5 grid gap-4 border-t border-[var(--border)] pt-5 sm:grid-cols-3"><div><p className="text-xs text-[var(--muted)]">Signal</p><p className="mt-1 text-sm font-medium">{analysis.kpis.find((item) => /revenue|amount|sales|metric/i.test(item.label))?.label || "Records analyzed"}: {analysis.kpis.find((item) => /revenue|amount|sales|metric/i.test(item.label))?.display || `${analysis.cleaning.rows_after.toLocaleString()} rows`}</p></div><div><p className="text-xs text-[var(--muted)]">Quality & risk</p><p className="mt-1 text-sm font-medium">{analysis.cleaning.completeness_after_pct.toFixed(1)}% complete · {anomalies.length} flags</p></div><div><p className="text-xs text-[var(--muted)]">Next action</p><p className="mt-1 text-sm font-medium">{anomalies.length ? "Review unusual records before sharing." : "Export the cleaned dataset and brief."}</p></div></div></section> : <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--surface)] p-5 sm:p-6"><p className="font-semibold">Pre-flight plan</p><p className="mt-1 text-sm leading-6 text-[var(--muted)]">No data is changed until you approve the cleaning steps above. You can also run a raw analysis without cleaning.</p></div>}
                <section className="grid gap-4 xl:grid-cols-2">{allCharts.map((chart, index) => <article key={chart.title} className="min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6"><div className="flex items-center justify-between gap-3"><div><h3 className="text-sm font-semibold">{humanizeChartTitle(chart.title)}</h3><p className="mt-1 text-xs text-[var(--muted)]">{index === 0 ? "Trend across the selected period" : "Leading segments by value"}</p></div><span className="rounded-full bg-[var(--surface-2)] px-2.5 py-1 text-xs text-[var(--muted)]">{chart.points.length} points</span></div><div className="mt-5 h-64 min-w-0 sm:h-72"><ResponsiveContainer width="100%" height="100%">{index === 0 ? <AreaChart data={chart.points} margin={{ top: 10, right: 10, left: -18, bottom: 0 }}><defs><linearGradient id={`trend-fill-${index}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--accent)" stopOpacity={0.32} /><stop offset="100%" stopColor="var(--accent)" stopOpacity={0} /></linearGradient></defs><CartesianGrid vertical={false} stroke="var(--grid)" /><XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "var(--muted-2)", fontSize: 11 }} minTickGap={28} /><YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--muted-2)", fontSize: 11 }} tickFormatter={(value) => formatNumber(Number(value))} /><Tooltip content={<ChartTooltip />} /><Area type="monotone" dataKey="value" stroke="var(--accent)" strokeWidth={2.5} fill={`url(#trend-fill-${index})`} activeDot={{ r: 5, fill: "var(--accent)", stroke: "var(--surface)", strokeWidth: 2 }} /></AreaChart> : <BarChart data={chart.points} layout="vertical" margin={{ top: 4, right: 10, left: 8, bottom: 0 }}><CartesianGrid horizontal={false} stroke="var(--grid)" /><XAxis type="number" axisLine={false} tickLine={false} tick={{ fill: "var(--muted-2)", fontSize: 11 }} tickFormatter={(value) => formatNumber(Number(value))} /><YAxis type="category" dataKey="label" width={98} axisLine={false} tickLine={false} tick={{ fill: "var(--muted-2)", fontSize: 11 }} /><Tooltip content={<ChartTooltip />} /><Bar dataKey="value" radius={[0, 8, 8, 0]} maxBarSize={28}>{chart.points.map((point, pointIndex) => <Cell key={`${point.label}-${pointIndex}`} fill={pointIndex === 0 ? "var(--accent)" : "color-mix(in srgb, var(--accent) 58%, transparent)"} />)}</Bar></BarChart>}</ResponsiveContainer></div></article>)}{!allCharts.length && <div className="rounded-2xl border border-dashed border-[var(--border)] bg-[var(--surface)] p-6 text-sm text-[var(--muted)]">Run the pipeline to see trends and category breakdowns for this dataset.</div>}</section>
                <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6"><div className="mb-4 flex items-center justify-between gap-3"><div><h3 className="text-sm font-semibold">Anomaly preview</h3><p className="mt-1 text-xs text-[var(--muted)]">{anomalies.length ? "Unusual values surfaced by the pipeline" : "Run the pipeline to detect unusual values"}</p></div><button type="button" onClick={() => changeView("anomalies")} className="inline-flex min-h-11 items-center gap-2 rounded-xl px-3 text-sm font-medium text-[var(--accent)] hover:bg-[var(--accent-soft)]">View all <ArrowRight size={14} /></button></div>{anomalies.length ? <div className="grid gap-3 lg:grid-cols-2">{anomalies.slice(0, 2).map((item, index) => <AnomalyCard key={`${item.date}-${index}`} anomaly={item} index={index} onInspect={inspectAnomalyRow} />)}</div> : <p className="rounded-xl bg-[var(--surface-2)] p-4 text-sm text-[var(--muted)]">{analysis ? "No anomalies were flagged in this run." : "Anomaly insights appear after analysis."}</p>}</section>
              </>}

              {view === "audit" && <section className="space-y-4"><div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6"><div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between"><div><p className="text-xs font-semibold uppercase tracking-[.14em] text-[var(--muted)]">Data Audit</p><h2 className="mt-2 text-xl font-semibold">Every change, accounted for.</h2><p className="mt-1 text-sm text-[var(--muted)]">Row-preserving cleanup · <span className="text-[var(--verified)]">0 rows dropped</span></p></div><div className="flex flex-wrap gap-2"><button type="button" onClick={() => setRawAudit(false)} className={cn("min-h-11 rounded-xl px-3 text-xs font-semibold", !rawAudit ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--muted)] hover:bg-[var(--surface-2)]")}>Card View</button><button type="button" onClick={() => setRawAudit(true)} className={cn("min-h-11 rounded-xl px-3 text-xs font-semibold", rawAudit ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--muted)] hover:bg-[var(--surface-2)]")}>Raw JSON</button><button type="button" onClick={() => { void navigator.clipboard.writeText(JSON.stringify(filteredAudit, null, 2)); notify("Audit JSON copied"); }} className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs"><Clipboard size={14} />Copy JSON</button><button type="button" onClick={() => exportData("audit-json")} className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs"><FileJson2 size={14} />Export JSON</button></div></div>{analysis && <div className="mt-5 grid gap-3 sm:grid-cols-3">{[["Rows preserved", `${analysis.cleaning.rows_after.toLocaleString()} / ${analysis.cleaning.rows_before.toLocaleString()}`], ["Audit actions", analysis.cleaning.audit_entry_count.toLocaleString()], ["Method", "Z-Score · IQR"]].map(([label, value]) => <div key={label} className="rounded-xl bg-[var(--surface-2)] p-4"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-2 text-lg font-semibold tabular-nums">{value}</p></div>)}</div>}</div>
                <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(280px,.7fr)]"><div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5"><div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold">Column health</h3><span className="rounded-full bg-[var(--surface-2)] px-2.5 py-1 text-xs text-[var(--muted)]">{profiles.length} fields profiled</span></div>{profiles.length ? <div className="space-y-4">{profiles.map((profile) => { const denominator = analysis?.cleaning.rows_before ?? selected.rows; const missingPct = denominator ? Math.min(100, profile.missing / denominator * 100) : 0; return <div key={profile.name}><div className="flex items-center justify-between gap-3"><div className="min-w-0"><p className="truncate text-sm font-medium">{humanizeColumn(profile.name)}</p><p className="mt-1 text-xs text-[var(--muted)]">{profile.dtype} · {formatNumber(missingPct, 1)}% missing</p></div><span className="text-xs tabular-nums text-[var(--muted)]">{profile.missing} nulls</span></div><div className="mt-2 h-2 overflow-hidden rounded-full bg-[var(--surface-2)]"><div className={cn("h-full rounded-full", missingPct > 0 ? "bg-[var(--border-strong)]" : "bg-[var(--primary)]")} style={{ width: `${Math.max(2, 100 - missingPct)}%` }} /></div></div>; })}</div> : <p className="text-sm text-[var(--muted)]">Column profiles will appear when the dataset is analyzed.</p>}</div><div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5"><div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold">Audit trail</h3><div className="relative"><Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" /><input value={auditQuery} onChange={(event) => setAuditQuery(event.target.value)} placeholder="Filter changes" className="h-11 w-44 rounded-xl border border-[var(--border)] bg-[var(--bg-subtle)] pl-9 pr-3 text-xs outline-none focus:border-[var(--accent)]" /></div></div>{rawAudit ? <pre className="max-h-[440px] overflow-auto rounded-xl bg-[var(--code-surface)] p-4 font-mono text-xs leading-5 text-[var(--code-text)]">{JSON.stringify(filteredAudit, null, 2)}</pre> : <div className="max-h-[440px] space-y-2 overflow-y-auto scroll-thin">{filteredAudit.slice(0, 80).map((entry, index) => <article key={`${String(entry.column)}-${index}`} className="rounded-xl border border-[var(--border)] bg-[var(--bg-subtle)] p-3"><div className="flex items-center justify-between gap-2"><p className="truncate text-sm font-medium">{humanizeColumn(String(entry.column || "Row update"))}</p><span className="rounded-full bg-[var(--positive-soft)] px-2 py-1 text-[10px] font-medium text-[var(--positive)]">{String(entry.action || entry.audit_flag || "Standardized")}</span></div><p className="mt-2 break-words text-xs text-[var(--muted)]"><span className="line-through">{String(entry.original_value ?? entry.before ?? "Missing")}</span><ArrowRight size={12} className="mx-1 inline" /><span className="text-[var(--text)]">{String(entry.new_value ?? entry.after ?? "Updated")}</span></p><p className="mt-2 text-[10px] text-[var(--muted-2)]">Row {String(entry.row_index ?? "—")} · {String(entry.issue || "Value standardized")}</p></article>)}{!filteredAudit.length && <p className="rounded-xl bg-[var(--surface-2)] p-4 text-sm text-[var(--muted)]">No audit actions match this filter.</p>}</div>}</div></div>
              </section>}

              {view === "anomalies" && <section className="space-y-4"><div className="flex flex-col gap-3 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6"><div><p className="text-xs font-semibold uppercase tracking-[.14em] text-[var(--muted)]">Anomaly review</p><h2 className="mt-2 text-xl font-semibold">Signals worth a second look.</h2><p className="mt-1 text-sm text-[var(--muted)]">{anomalies.length} parsed insight{anomalies.length === 1 ? "" : "s"} · Z-Score and IQR detection</p></div><div className="flex flex-wrap gap-2"><label className="sr-only" htmlFor="anomaly-filter">Filter anomalies</label><select id="anomaly-filter" value={anomalyFilter} onChange={(event) => setAnomalyFilter(event.target.value)} className="min-h-11 rounded-xl border border-[var(--border)] bg-[var(--bg-subtle)] px-3 text-sm"><option value="all">All signals</option><option value="high">High severity</option><option value="low">Lower severity</option>{[...new Set(anomalies.map((item) => item.metric))].map((item) => <option key={item} value={item.toLowerCase()}>{humanizeColumn(item)}</option>)}</select><button type="button" onClick={() => setRawAnomalies(false)} className={cn("min-h-11 rounded-xl px-3 text-xs font-semibold", !rawAnomalies ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--muted)] hover:bg-[var(--surface-2)]")}>Card View</button><button type="button" onClick={() => setRawAnomalies(true)} className={cn("min-h-11 rounded-xl px-3 text-xs font-semibold", rawAnomalies ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--muted)] hover:bg-[var(--surface-2)]")}>Raw JSON</button></div></div>{rawAnomalies ? <div className="rounded-2xl border border-[var(--border)] bg-[var(--code-surface)] p-5"><div className="mb-3 flex items-center justify-between text-xs text-[var(--muted)]"><span>Exact anomaly payload</span><button type="button" onClick={() => { void navigator.clipboard.writeText(JSON.stringify(analysis?.anomalies || [], null, 2)); notify("Anomaly JSON copied"); }} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-[var(--border)] px-3"><Clipboard size={13} />Copy JSON</button></div><pre className="max-h-[70vh] overflow-auto font-mono text-xs leading-5 text-[var(--code-text)]">{JSON.stringify(analysis?.anomalies || [], null, 2)}</pre></div> : filteredAnomalies.length ? <div className="grid gap-3 xl:grid-cols-2">{filteredAnomalies.map((anomaly, index) => <AnomalyCard key={`${anomaly.date}-${index}`} anomaly={anomaly} index={index} onInspect={inspectAnomalyRow} />)}</div> : <div className="rounded-2xl border border-dashed border-[var(--border)] bg-[var(--surface)] p-8 text-center"><ShieldCheck size={24} className="mx-auto text-[var(--positive)]" /><p className="mt-3 font-semibold">{analysis ? "No matching anomalies" : "No analysis yet"}</p><p className="mt-1 text-sm text-[var(--muted)]">{analysis ? "Try a different filter or inspect the raw payload." : "Run the pipeline to detect unusual records."}</p></div>}</section>}

              {view === "grid" && <section ref={gridRef} id="grid-section" className="overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-col gap-3 border-b border-[var(--border)] p-5 sm:flex-row sm:items-center sm:justify-between"><div><p className="text-xs font-semibold uppercase tracking-[.14em] text-[var(--muted)]">Data Grid</p><h2 className="mt-1 text-lg font-semibold">{analysis ? "Cleaned dataset" : "Source dataset"}</h2><p className="mt-1 text-xs text-[var(--muted)]">{gridTotal.toLocaleString()} visible rows · {columns.length} fields</p></div><div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" /><input value={gridQuery} onChange={(event) => { setGridPage(1); setGridQuery(event.target.value); }} placeholder="Search all columns" className="h-11 w-full rounded-xl border border-[var(--border)] bg-[var(--bg-subtle)] pl-10 pr-3 text-sm outline-none focus:border-[var(--accent)] sm:w-64" /></div></div><div className="overflow-auto scroll-thin"><table className="w-full min-w-[760px] border-collapse text-xs"><thead className="sticky top-0 z-10 bg-[var(--surface-2)]"><tr><th className="sticky left-0 z-20 min-w-14 border-b border-[var(--border)] bg-[var(--surface-2)] px-3 py-3 text-left text-[var(--muted)]">#</th>{columns.map((column) => { const profile = profiles.find((item) => item.name === column); return <th key={column} className="border-b border-[var(--border)] px-3 py-3 text-left"><button type="button" onClick={() => { setGridPage(1); setSort((current) => current?.key === column ? { key: column, dir: current.dir === "asc" ? "desc" : "asc" } : { key: column, dir: "asc" }); }} className="flex items-center gap-2 whitespace-nowrap font-semibold text-[var(--text)] hover:text-[var(--accent)]">{humanizeColumn(column)}<span className="rounded-full bg-[var(--bg)] px-2 py-0.5 font-mono text-[10px] font-normal text-[var(--muted)]">{profile?.dtype || (typeof rows[0]?.[column] === "number" ? "float64" : "string")}</span>{sort?.key === column && <span>{sort.dir === "asc" ? "↑" : "↓"}</span>}</button>{profile && <p className="mt-1 text-left text-[10px] font-normal text-[var(--muted-2)]">{profile.missing} null · {profile.kind}</p>}</th>; })}</tr></thead><tbody>{pageRows.map((row, rowNumber) => { const index = (Math.min(gridPage, totalPages) - 1) * pageSize + rowNumber; const sourceIndex = gridIndices[rowNumber] ?? index; const isHighlighted = highlightedRow === sourceIndex; return <tr key={index} className={cn("border-b border-[var(--border)] last:border-0 hover:bg-[var(--surface-2)]", isHighlighted && "bg-[var(--anomaly-amber-soft)]")}><td className={cn("sticky left-0 border-r border-[var(--border)] px-3 py-3 font-mono text-[var(--muted)]", isHighlighted ? "bg-[var(--anomaly-amber-soft)]" : "bg-[var(--surface)]")}>{sourceIndex + 1}</td>{columns.map((column) => { const value = row[column]; const empty = value === null || value === undefined || value === ""; const changed = analysis?.cleaning.top_changed_columns?.some((entry) => entry.column === column); const flagged = anomalies.some((anomaly) => anomaly.rowIndex === sourceIndex); const duplicate = column === "__duplicate_flag__" && Boolean(value); return <td key={column} title={String(value ?? "NULL")} className={cn("max-w-64 whitespace-nowrap px-3 py-3 font-mono", empty ? "text-[var(--warning)]" : "text-[var(--text)]", changed && !empty && "bg-[var(--positive-soft)]")}><span className="inline-flex items-center gap-2">{displayCell(value)}{empty && <span className="rounded-full bg-[var(--warning-soft)] px-1.5 py-0.5 font-sans text-[9px] text-[var(--warning)]">NULL</span>}{changed && !empty && <span className="rounded-full bg-[var(--positive-soft)] px-1.5 py-0.5 font-sans text-[9px] text-[var(--positive)]">cleaned</span>}{flagged && <span className="rounded-full bg-[var(--anomaly-amber-soft)] px-1.5 py-0.5 font-sans text-[9px] text-[var(--anomaly-amber)]">flagged</span>}{duplicate && <span className="rounded-full bg-[var(--warning-soft)] px-1.5 py-0.5 font-sans text-[9px] text-[var(--warning)]">duplicate</span>}</span></td>; })}</tr>; })}{!pageRows.length && <tr><td colSpan={Math.max(1, columns.length + 1)} className="px-4 py-12 text-center text-sm text-[var(--muted)]">{gridQuery ? "No records match your search." : "No rows are available in this dataset."}</td></tr>}</tbody></table></div><div className="flex items-center justify-between gap-3 border-t border-[var(--border)] px-4 py-3 text-xs text-[var(--muted)]"><span>Page {Math.min(gridPage, totalPages)} of {totalPages} · Schema method: <span className="font-medium text-[var(--text)]">Z-Score / IQR</span></span><div className="flex gap-2"><button type="button" onClick={() => setGridPage((page) => Math.max(1, page - 1))} disabled={gridPage <= 1} className="min-h-11 rounded-xl border border-[var(--border)] px-3 disabled:opacity-40"><ChevronLeft size={15} /></button><button type="button" onClick={() => setGridPage((page) => Math.min(totalPages, page + 1))} disabled={gridPage >= totalPages} className="min-h-11 rounded-xl border border-[var(--border)] px-3 disabled:opacity-40"><ChevronRight size={15} /></button></div></div></section>}

              {analysis && <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-wrap items-center justify-between gap-3 p-5"><div><p className="text-sm font-semibold">Reproducible pipeline</p><p className="mt-1 text-xs text-[var(--muted)]">Inspect and download the exact Python script used in this run.</p></div><button type="button" onClick={() => setScriptOpen((value) => !value)} className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-sm"><Code2 size={14} />{scriptOpen ? "Hide script" : "Preview Python Script"}<ChevronDown size={13} className={cn("transition-transform", scriptOpen && "rotate-180")} /></button></div><AnimatePresence initial={false}>{scriptOpen && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={enter} className="overflow-hidden"><div className="border-t border-[var(--border)] bg-[var(--code-surface)]"><div className="flex items-center justify-between px-4 py-2 text-xs text-[var(--muted)]"><span>rowvault_pipeline.py</span><button type="button" onClick={() => void copyScript(rawData)} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-[var(--border)] px-3 text-[var(--code-text)]">{scriptCopied ? <Check size={13} /> : <Clipboard size={13} />}{scriptCopied ? "Copied" : "Copy Code"}</button></div><pre className="max-h-80 overflow-auto p-4 font-mono text-xs leading-6 text-[var(--code-text)]"><code>{highlightPython(rawData)}</code></pre></div></motion.div>}</AnimatePresence></section>}
            </div>}
          </main>
          {selected && analystVisible && <aside className="hidden w-80 shrink-0 border-l border-[var(--border)] bg-[var(--bg-subtle)] 2xl:w-96 xl:flex xl:flex-col"><AnalystPanel messages={messages} input={chatInput} busy={busy} datasetLoaded={!!selected} onInput={setChatInput} onSend={() => void sendChat()} onPrompt={(prompt) => void sendChat(prompt)} onCopy={() => void copyLast()} onSave={(id) => void saveToObsidian(id)} copied={copied} /></aside>}
        </div>
        {selected && <button type="button" onClick={() => { setAnalystOpen(true); setAnalystVisible(true); }} className="fixed bottom-5 right-5 z-30 inline-flex min-h-12 items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--accent)] px-5 text-sm font-semibold text-[var(--bg)] shadow-xl xl:hidden"><MessageCircle size={16} />Ask Analyst</button>}
        <AnimatePresence>{analystOpen && <><motion.button aria-label="Close analyst drawer" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setAnalystOpen(false)} className="fixed inset-0 z-40 bg-black/55 xl:hidden" /><motion.aside initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={enter} className="fixed inset-x-0 bottom-0 z-50 h-[min(84vh,760px)] rounded-t-3xl border border-[var(--border)] bg-[var(--bg-subtle)] shadow-2xl xl:hidden"><div className="flex h-11 items-center justify-center"><span className="h-1 w-10 rounded-full bg-[var(--muted-2)]" /></div><div className="h-[calc(100%-2.75rem)]"><AnalystPanel messages={messages} input={chatInput} busy={busy} datasetLoaded={!!selected} onInput={setChatInput} onSend={() => void sendChat()} onPrompt={(prompt) => void sendChat(prompt)} onCopy={() => void copyLast()} onSave={(id) => void saveToObsidian(id)} copied={copied} /></div><button type="button" onClick={() => setAnalystOpen(false)} aria-label="Close analyst" className="absolute right-4 top-2 flex size-10 items-center justify-center rounded-xl"><X size={17} /></button></motion.aside></>}</AnimatePresence>
        <AnimatePresence>{toast && <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 8 }} transition={enter} role="status" className="fixed bottom-20 left-1/2 z-[60] flex -translate-x-1/2 items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-sm shadow-xl sm:bottom-6"><Check size={15} className="text-[var(--positive)]" />{toast}</motion.div>}</AnimatePresence>
      </div>
    </div>
  </div>;
}
