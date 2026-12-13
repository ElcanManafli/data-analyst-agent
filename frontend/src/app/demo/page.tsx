"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useSpring, useTransform } from "framer-motion";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ReferenceDot,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import {
  ArrowDownToLine, ArrowRight, Check, ChevronDown, Clipboard, FileSpreadsheet,
  FileText, Moon, Paperclip, Send, Sun, X,
} from "lucide-react";
import * as XLSX from "xlsx";
import { useTheme } from "@/components/theme-provider";
import { RowVaultMark } from "@/components/rowvault-mark";
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { buildStructuredBiPrompt } from "@/lib/prompt-helper";

type Row = { date: string; region: string; product: string; units: number; revenue: number; source?: Record<string, unknown> };
type Dataset = { id: string; name: string; fileName: string; rows: number; data: Row[]; columns?: string[] };
type View = "overview" | "audit" | "anomalies" | "grid" | "outputs";
type ChatMessage = { id: string; role: "assistant" | "user"; text: string };

const retailRows: Row[] = [
  { date: "2026-01-20", region: "Baku", product: "Daily Blend", units: 10, revenue: 640 },
  { date: "2026-01-21", region: "Tbilisi", product: "House Roast", units: 12, revenue: 710 },
  { date: "2026-01-22", region: "Ganja", product: "Daily Blend", units: 11, revenue: 680 },
  { date: "2026-01-23", region: "Baku", product: "House Roast", units: 32, revenue: 1420 },
  { date: "2026-01-24", region: "Tbilisi", product: "Dark Roast", units: 9, revenue: 860 },
  { date: "2026-01-25", region: "Baku", product: "Daily Blend", units: 12, revenue: 1180 },
  { date: "2026-01-26", region: "Ganja", product: "House Roast", units: 10, revenue: 940 },
  { date: "2026-01-27", region: "Baku", product: "Dark Roast", units: 14, revenue: 980 },
  { date: "2026-01-28", region: "Tbilisi", product: "Daily Blend", units: 11, revenue: 820 },
  { date: "2026-01-29", region: "Ganja", product: "Dark Roast", units: 13, revenue: 1060 },
  { date: "2026-01-30", region: "Baku", product: "House Roast", units: 12, revenue: 890 },
  { date: "2026-01-31", region: "Tbilisi", product: "Daily Blend", units: 8, revenue: 730 },
];
const initialDatasets: Dataset[] = [
  { id: "retail", name: "Retail Operations", fileName: "Retail Operations.csv", rows: 1204, data: retailRows },
  { id: "finance", name: "Finance Expenses", fileName: "Finance Expenses.xlsx", rows: 842, data: retailRows.map((row, index) => ({ ...row, region: ["Operations", "Marketing", "Product"][index % 3], product: ["Travel", "Software", "Supplies"][index % 3], revenue: [420, 860, 1180, 640, 930][index % 5] })) },
  { id: "saas", name: "SaaS Metrics", fileName: "SaaS Metrics.json", rows: 926, data: retailRows.map((row, index) => ({ ...row, region: ["Free", "Team", "Enterprise"][index % 3], product: ["Activation", "Retention", "Expansion"][index % 3], revenue: [18, 24, 32, 21, 27][index % 5] })) },
];
const views: { id: View; label: string }[] = [
  { id: "overview", label: "Overview" }, { id: "audit", label: "Data Audit" },
  { id: "anomalies", label: "Anomalies" }, { id: "grid", label: "Data Grid" },
  { id: "outputs", label: "Outputs" },
];
const starters = ["Audit & standardize", "Calculate KPIs", "Detect anomalies", "Explain revenue trend"];
const anomalyData = [
  { date: "2026-01-23", severity: "High Spike", metric: "Units sold", value: 32, expected: 11.4, z: 2.95, row: 3 },
  { date: "2026-01-29", severity: "Review", metric: "Revenue", value: 1060, expected: 812, z: 2.41, row: 9 },
  { date: "2026-01-25", severity: "Unusual Drop", metric: "Units sold", value: 12, expected: 18.6, z: -2.62, row: 5 },
];
const proposedScript = `import pandas as pd\n\nsource = pd.read_csv("Retail Operations.csv")\ncleaned = source.copy()\ncleaned["region"] = cleaned["region"].str.strip().str.title()\ncleaned["revenue"] = (\n    cleaned["revenue"].astype(str)\n    .str.replace(r"[$,\\s]|usd", "", regex=True)\n    .astype(float)\n)\ncleaned["date"] = pd.to_datetime(cleaned["date"], errors="coerce")\n\n# Preserve every source row; record changes in the audit log.\nassert len(cleaned) == len(source)\n`;
function highlightPython(script: string) {
  const tokens = script.split(/(#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|True|False|None|and|or|not)\b|\b\d+(?:\.\d+)?\b)/g);
  return tokens.map((token, index) => {
    const tone = token.startsWith("#") ? "text-[var(--muted-2)] italic" : token.startsWith('"') || token.startsWith("'") ? "text-[var(--verified)]" : /^(?:import|from|as|def|return|for|in|if|elif|else|try|except|with|lambda|True|False|None|and|or|not)$/.test(token) ? "text-[var(--anomaly-amber)]" : /^\d/.test(token) ? "text-[var(--muted)]" : undefined;
    return <span key={`${index}-${token.slice(0, 8)}`} className={tone}>{token}</span>;
  });
}
const fmt = (value: number) => Math.round(value).toLocaleString();
const niceDate = (value: string) => new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(new Date(`${value}T12:00:00`));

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
  return <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 shadow-lg"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-1 text-sm font-semibold tabular-nums">{fmt(payload[0].value || 0)} {payload[0].name === "units" ? "units" : ""}</p></div>;
}

function InsightCard({ item, onInspect }: { item: (typeof anomalyData)[number]; onInspect: (row: number) => void }) {
  return <article className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs text-[var(--muted)]">{niceDate(item.date)}</p><h3 className="mt-1 text-sm font-semibold">{item.metric}</h3></div><span className={cn("rounded-full border px-2.5 py-1 text-xs font-medium", item.severity === "High Spike" ? "border-[var(--anomaly-amber)]/25 bg-[var(--anomaly-amber-soft)] text-[var(--anomaly-amber)]" : "border-[var(--border)] bg-[var(--surface-2)] text-[var(--muted)]")}>{item.severity}</span></div><p className="mt-4 text-sm leading-6"><strong className="font-semibold tabular-nums">{item.value} {item.metric === "Units sold" ? "units" : ""}</strong><span className="text-[var(--muted)]"> vs </span><strong className="font-semibold tabular-nums">{item.expected} {item.metric === "Units sold" ? "units" : ""} expected</strong></p><div className="mt-4 flex items-center justify-between gap-3"><span className="rounded bg-[var(--surface-2)] px-2 py-1 font-mono text-xs text-[var(--muted)]">z = {item.z.toFixed(2)}</span><button type="button" onClick={() => onInspect(item.row)} className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface-2)]">Inspect Row <ArrowRight size={13} /></button></div></article>;
}

function parseCsv(text: string): Row[] {
  const lines = text.trim().split(/\r?\n/);
  const split = (line: string) => line.match(/("(?:[^"]|"")*"|[^,]*)(,|$)/g)?.filter(Boolean).map((part) => part.replace(/,$/, "").replace(/^"|"$/g, "").replace(/""/g, '"')) || [];
  const headerNames = split(lines[0] || "").map((header) => header.trim());
  const headers = headerNames.map((header) => header.toLowerCase());
  return lines.slice(1).map((line, index) => {
    const values = split(line);
    const raw = Object.fromEntries(headers.map((header, cell) => [header, values[cell] || ""]));
    const date = String(raw.date || raw.order_date || raw.datetime || `2026-01-${String(index + 1).padStart(2, "0")}`);
    const region = String(raw.region || raw.category || raw.department || "Unassigned");
    const product = String(raw.product || raw.item || raw.channel || "Imported record");
    const numberFor = (key: string, fallback: number) => { const value = String(raw[key] ?? "").replace(/[$,%\s]/g, ""); const parsed = Number(value); return value && Number.isFinite(parsed) ? parsed : fallback; };
    return { date, region, product, units: numberFor("units", numberFor("quantity", index + 1)), revenue: numberFor("revenue", numberFor("amount", 0)), source: Object.fromEntries(headerNames.map((header, cell) => [header, values[cell] || ""])) };
  }).filter((row) => row.date && Number.isFinite(row.units));
}

function parseWorkbook(buffer: ArrayBuffer): Row[] {
  const workbook = XLSX.read(buffer, { type: "array" });
  const sheetName = workbook.SheetNames[0];
  const sheet = sheetName ? workbook.Sheets[sheetName] : undefined;
  if (!sheet) return [];
  const records = XLSX.utils.sheet_to_json<Record<string, unknown>>(sheet, { defval: "" });
  return records.map((record, index) => {
    const raw: Record<string, string> = {};
    const source: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(record)) {
      const label = String(key).trim();
      raw[label.toLowerCase()] = String(value ?? "").trim();
      source[label] = value;
    }
    const date = String(raw.date || raw.order_date || raw.datetime || `2026-01-${String(index + 1).padStart(2, "0")}`);
    const region = String(raw.region || raw.category || raw.department || "Unassigned");
    const product = String(raw.product || raw.item || raw.channel || "Imported record");
    const numberFor = (key: string, fallback: number) => { const value = String(raw[key] ?? "").replace(/[$,%\s]/g, ""); const parsed = Number(value); return value && Number.isFinite(parsed) ? parsed : fallback; };
    return { date, region, product, units: numberFor("units", numberFor("quantity", index + 1)), revenue: numberFor("revenue", numberFor("amount", 0)), source };
  }).filter((row) => row.date && Number.isFinite(row.units));
}

function downloadFile(filename: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function DemoPage() {
  const [dataset, setDataset] = useState<Dataset>(initialDatasets[0]);
  const [view, setView] = useState<View>("overview");
  const [mobilePane, setMobilePane] = useState<"assistant" | "canvas">("canvas");
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: "welcome", role: "assistant", text: "Retail Operations is ready. 1,204 rows across five fields, with a notable unit spike on Jan 23. Ask for an audit or explore the live canvas." }]);
  const [input, setInput] = useState("");
  const [approval, setApproval] = useState(false);
  const [scriptOpen, setScriptOpen] = useState(false);
  const [approved, setApproved] = useState(false);
  const [rawAudit, setRawAudit] = useState(false);
  const [rawAnomalies, setRawAnomalies] = useState(false);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: keyof Row; direction: "asc" | "desc" } | null>(null);
  const [provider, setProvider] = useState("Ollama · Local");
  const [modalOpen, setModalOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [copied, setCopied] = useState(false);
  const [promptHelperOpen, setPromptHelperOpen] = useState(false);
  const [roughPrompt, setRoughPrompt] = useState("");
  const [generatedPrompt, setGeneratedPrompt] = useState("");
  const [generatingPrompt, setGeneratingPrompt] = useState(false);
  const [promptCopied, setPromptCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pipelineStep, setPipelineStep] = useState(0);
  const [highlightedRow, setHighlightedRow] = useState<number | null>(null);
  const [canvasExpanded, setCanvasExpanded] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const promptDialogRef = useRef<HTMLDialogElement>(null);
  const promptInputRef = useRef<HTMLTextAreaElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const promptTriggerRef = useRef<HTMLButtonElement>(null);
  const focusChatAfterCloseRef = useRef(false);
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
  const sourceRows = dataset.data;
  const selectedRowCount = dataset.rows;
  const displayRows = useMemo(() => approved ? sourceRows.map((row) => ({ ...row, region: row.region.trim(), date: Number.isNaN(Date.parse(row.date)) ? row.date : new Date(`${row.date}T12:00:00`).toISOString().slice(0, 10) })) : sourceRows, [approved, sourceRows]);
  const regions = useMemo(() => {
    const totals = new Map<string, number>();
    sourceRows.forEach((row) => totals.set(row.region, (totals.get(row.region) || 0) + row.revenue));
    return [...totals.entries()].map(([region, revenue]) => ({ region, revenue })).slice(0, 5);
  }, [sourceRows]);
  const trend = useMemo(() => sourceRows.map((row) => ({ label: new Date(`${row.date}T12:00:00`).toLocaleDateString("en", { month: "short", day: "numeric" }), units: row.units, flagged: row.date === "2026-01-23" ? row.units : null })), [sourceRows]);
  const activeAnomalies = useMemo(() => {
    if (dataset.id === "retail") return anomalyData;
    const mean = sourceRows.reduce((sum, row) => sum + row.units, 0) / Math.max(sourceRows.length, 1);
    const variance = sourceRows.reduce((sum, row) => sum + (row.units - mean) ** 2, 0) / Math.max(sourceRows.length, 1);
    const deviation = Math.sqrt(variance) || 1;
    return sourceRows.map((row, index) => ({ date: row.date, severity: row.units >= mean + deviation ? "High Spike" : "Review", metric: "Units sold", value: row.units, expected: Number(mean.toFixed(1)), z: Number(((row.units - mean) / deviation).toFixed(2)), row: index })).sort((a, b) => Math.abs(b.z) - Math.abs(a.z)).slice(0, 3);
  }, [dataset.id, sourceRows]);
  const visibleRows = useMemo(() => {
    const query = search.trim().toLowerCase();
    const filtered = displayRows.filter((row) => Object.values(row).some((value) => String(value).toLowerCase().includes(query)));
    if (sort) filtered.sort((a, b) => String(a[sort.key]).localeCompare(String(b[sort.key]), undefined, { numeric: true }) * (sort.direction === "asc" ? 1 : -1));
    return filtered;
  }, [displayRows, search, sort]);

  function showToast(text: string) { setToast(text); window.setTimeout(() => setToast(""), 2600); }
  async function generateStructuredPrompt(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const request = roughPrompt.trim();
    if (!request || generatingPrompt) return;

    setGeneratingPrompt(true);
    setPromptCopied(false);
    try {
      const response = await fetch("/api/prompt-helper", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request, datasetName: dataset.fileName }),
      });
      if (!response.ok) throw new Error(`Prompt helper request failed (${response.status}).`);
      const result = await response.json() as { prompt?: unknown };
      if (typeof result.prompt !== "string") throw new Error("Prompt helper returned an invalid response.");
      setGeneratedPrompt(result.prompt);
    } catch {
      setGeneratedPrompt(buildStructuredBiPrompt(request, dataset.fileName));
    } finally {
      setGeneratingPrompt(false);
    }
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
    const next = initialDatasets.find((item) => item.id === id);
    if (!next) return;
    setDataset(next); setSearch(""); setSort(null); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setView("overview"); setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${next.name} is ready with ${fmt(next.rows)} rows across five fields. Ask for an audit or explore the canvas.` }]);
  }
  function exportFile(kind: "csv" | "json" | "audit" | "report" | "pipeline" | "xlsx") {
    const normalized = sourceRows.map((row) => ({ ...row, region: row.region.trim(), date: Number.isNaN(Date.parse(row.date)) ? row.date : new Date(`${row.date}T12:00:00`).toISOString().slice(0, 10) }));
    if (kind === "xlsx") {
      const sheetRows = normalized.map((row) => ({ date: row.date, region: row.region, product: row.product, units: row.units, revenue: row.revenue }));
      const worksheet = XLSX.utils.json_to_sheet(sheetRows);
      const workbook = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(workbook, worksheet, "Cleaned Data");
      XLSX.writeFile(workbook, `${dataset.name.replace(/[^a-z0-9-_]/gi, "_")}_cleaned.xlsx`);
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
    const [filename, content, type] = files[kind];
    downloadFile(filename, content, type);
  }

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const history = messages.map(({ role, text: content }) => ({ role, content }));
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: question }]);
    setInput("");
    const intent = /audit|standard|clean|kpi|anomal|outlier|calculate|detect/i.test(question);
    if (intent) {
      setApproval(true);
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "I’ve prepared a safe, reviewable plan. No source rows will be removed." }]);
      return;
    }
    setBusy(true);
    try {
      const result = await api.chat({ message: question, history });
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: result.answer }]);
    } catch {
      const totalRevenue = sourceRows.reduce((sum, row) => sum + row.revenue, 0);
      const averageUnits = sourceRows.length ? sourceRows.reduce((sum, row) => sum + row.units, 0) / sourceRows.length : 0;
      const topRegion = [...regions].sort((a, b) => b.revenue - a.revenue)[0];
      const response = /trend|revenue|explain/i.test(question)
        ? `${dataset.name} contains ${fmt(totalRevenue)} in total revenue across ${fmt(selectedRowCount)} rows. ${topRegion ? `${topRegion.region} is the largest segment in this preview.` : "No revenue segments are available yet."}`
        : /unit|volume|quantity/i.test(question)
          ? `The preview averages ${averageUnits.toFixed(1)} units per visible record across ${fmt(selectedRowCount)} rows.`
          : `The ${dataset.name} preview has ${fmt(selectedRowCount)} rows and ${dataset.columns?.length || 5} fields. Ask about revenue, units, or a data quality audit.`;
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: response }]);
    } finally { setBusy(false); }
  }
  async function runApproval(skip: boolean) {
    setApproval(false);
    if (!skip) {
      const steps = ["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"];
      for (let index = 0; index < steps.length; index += 1) {
        setPipelineStep(index + 1);
        await new Promise((resolve) => window.setTimeout(resolve, 380));
      }
    }
    setApproved(true);
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: skip ? "Analysis complete without applying cleanup. The source rows remain unchanged." : "Review complete. 0 rows dropped; date and region formats are ready to standardize, and the unit spike is flagged for review." }]);
    showToast(skip ? "Analysis complete · source preserved" : "Approved · 0 rows dropped");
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
    if (extension === "csv") {
      const rows = parseCsv(await file.text());
      if (!rows.length) { showToast("This CSV has no readable rows."); return; }
      setDataset({ id: "upload", name: file.name.replace(/\.[^.]+$/, ""), fileName: file.name, rows: rows.length, data: rows, columns: Object.keys(rows[0].source || {}) });
      setView("overview"); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${file.name} is loaded with ${fmt(rows.length)} rows. Ask for an audit or inspect the canvas.` }]);
      return;
    }
    if (extension === "json") {
      try {
        const parsed = JSON.parse(await file.text());
        const items = Array.isArray(parsed) ? parsed : Array.isArray(parsed.rows) ? parsed.rows : [parsed];
        const rows = items.map((item: Record<string, unknown>, index: number) => ({ date: String(item.date || item.order_date || `2026-01-${String(index + 1).padStart(2, "0")}`), region: String(item.region || item.category || "Unassigned"), product: String(item.product || item.item || "Imported record"), units: Number(item.units ?? item.quantity ?? 0), revenue: Number(item.revenue ?? item.amount ?? 0), source: item })).filter((item: Row) => Number.isFinite(item.units));
        if (!rows.length) throw new Error("No row objects were found.");
        setDataset({ id: "upload", name: file.name.replace(/\.[^.]+$/, ""), fileName: file.name, rows: rows.length, data: rows, columns: Object.keys(rows[0].source || {}) });
        setView("overview"); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${file.name} is loaded with ${fmt(rows.length)} rows. Ask for an audit or inspect the canvas.` }]);
      } catch { showToast("JSON must contain row objects with numeric units or quantity values."); }
      return;
    }
    if (extension === "xlsx" || extension === "xls") {
      try {
        const rows = parseWorkbook(await file.arrayBuffer());
        if (!rows.length) { showToast("This Excel file has no readable rows."); return; }
        setDataset({ id: "upload", name: file.name.replace(/\.[^.]+$/, ""), fileName: file.name, rows: rows.length, data: rows, columns: Object.keys(rows[0].source || {}) });
        setView("overview"); setApproval(false); setApproved(false); setPipelineStep(0); setHighlightedRow(null); setMessages([{ id: crypto.randomUUID(), role: "assistant", text: `${file.name} is loaded with ${fmt(rows.length)} rows. Ask for an audit or inspect the canvas.` }]);
      } catch { showToast("Could not read this Excel file. Try a .csv or .json export instead."); }
      return;
    }
    showToast("Unsupported file type. Use .csv, .xlsx, or .json.");
  }
  function inspectRow(index: number) { setHighlightedRow(index); setView("grid"); setMobilePane("canvas"); setSearch(""); setSort(null); window.setTimeout(() => document.getElementById(`demo-row-${index}`)?.scrollIntoView({ block: "center", behavior: "smooth" }), 0); }
  function toggleSort(key: keyof Row) { setSort((current) => current?.key === key ? { key, direction: current.direction === "asc" ? "desc" : "asc" } : { key, direction: "asc" }); }

  const auditPayload = { dataset: dataset.fileName, rows_before: selectedRowCount, rows_after: selectedRowCount, rows_dropped: 0, actions: [{ column: "region", issue: "Leading and trailing whitespace", action: "Trim whitespace", affected_rows: sourceRows.filter((row) => row.region.trim() !== row.region).length }, { column: "date", issue: "Mixed date formats", action: "Normalize to ISO 8601", affected_rows: sourceRows.filter((row) => !/^\\d{4}-\\d{2}-\\d{2}$/.test(row.date)).length }, { column: "revenue", issue: "Currency symbols and labels", action: "Parse as numeric", affected_rows: sourceRows.filter((row) => !Number.isFinite(row.revenue)).length }] };
  const outlierPayload = activeAnomalies.map((item) => ({ ...item, date: niceDate(item.date) }));

  return <div className="flex h-[100dvh] min-h-[560px] flex-col overflow-hidden bg-[var(--bg)] text-[var(--text)]">
    <header className="z-20 flex h-14 shrink-0 items-center justify-between gap-1 border-b border-[var(--border)] bg-[var(--surface)] px-2 sm:px-5">
      <div className="flex min-w-0 items-center gap-1 sm:gap-3"><Link href="/" aria-label="RowVault home" className="flex shrink-0 items-center gap-2 text-sm font-semibold tracking-tight"><RowVaultMark className="size-7" /><span className="hidden sm:inline">RowVault</span></Link><span className="h-5 w-px shrink-0 bg-[var(--border)]" aria-hidden="true" /><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Dataset: ${dataset.fileName}`} title={dataset.fileName} className="flex h-10 w-[128px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 text-[10px] sm:w-[164px] sm:px-3 sm:text-sm xl:w-[220px]"><span className="truncate xl:hidden">{dataset.id === "retail" ? "Retail Ops.csv" : dataset.id === "finance" ? "Finance Expenses" : dataset.id === "saas" ? "SaaS Metrics" : dataset.name}</span><span className="hidden truncate xl:inline">{dataset.fileName}</span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Choose dataset" className="absolute left-0 top-full z-40 mt-1 w-56 rounded-md border border-[var(--border)] bg-[var(--surface)] p-1.5 shadow-xl">{initialDatasets.map((item) => <button key={item.id} type="button" role="menuitemradio" aria-checked={dataset.id === item.id} onClick={(event) => { chooseDataset(item.id); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded px-2 text-left text-xs hover:bg-[var(--surface-2)]"><span>{item.fileName}</span>{dataset.id === item.id && <Check size={13} />}</button>)}<div className="my-1 border-t border-[var(--border)]" /><button type="button" role="menuitem" onClick={(event) => { fileRef.current?.click(); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center gap-2 rounded px-2 text-left text-xs text-[var(--muted)] hover:bg-[var(--surface-2)]"><Paperclip size={13} />Upload File</button></div></details></div>
      <div className="flex shrink-0 items-center gap-0.5 sm:gap-2"><span aria-label="Demo Engine" title="Demo Engine" className="inline-flex size-4 shrink-0 items-center justify-center rounded-full border border-[var(--border)] text-[var(--muted)] xl:h-8 xl:w-auto xl:gap-1.5 xl:px-2"><span className="size-1.5 rounded-full bg-[var(--verified)]" /><span className="sr-only xl:not-sr-only">Demo Engine</span></span><details className="relative shrink-0" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) event.currentTarget.open = false; }}><summary aria-label={`Model provider: ${provider}`} title={provider} className="flex h-10 w-[78px] cursor-pointer list-none items-center justify-between gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-1.5 text-[9px] sm:w-[112px] sm:px-2 sm:text-xs xl:w-[142px]"><span className="truncate sm:hidden">{provider === "Ollama · Local" ? "Local" : provider}</span><span className="hidden truncate sm:inline">{provider}</span><ChevronDown size={12} className="shrink-0 text-[var(--muted)]" /></summary><div role="menu" aria-label="Model provider" className="absolute right-0 top-full z-40 mt-1 w-40 rounded-md border border-[var(--border)] bg-[var(--surface)] p-1.5 shadow-xl">{["Ollama · Local", "Gemini", "OpenRouter"].map((item) => <button key={item} type="button" role="menuitemradio" aria-checked={provider === item} onClick={(event) => { setProvider(item); const menu = event.currentTarget.closest("details"); if (menu) menu.open = false; }} className="flex min-h-10 w-full items-center justify-between rounded px-2 text-left text-xs hover:bg-[var(--surface-2)]"><span>{item}</span>{provider === item && <Check size={13} />}</button>)}</div></details><ThemeButton /><button type="button" onClick={() => setModalOpen(true)} aria-label="Download App" className="inline-flex h-10 items-center justify-center gap-1 rounded-md bg-[var(--primary)] px-2 text-[10px] font-medium text-on-primary transition-opacity hover:opacity-85 sm:px-3 sm:text-xs"><ArrowDownToLine size={13} /><span className="hidden sm:inline">Download App</span><span className="sm:hidden">Download</span></button></div>
      <input ref={fileRef} type="file" accept=".csv,.xlsx,.json" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} />
    </header>

    <div className="flex h-12 shrink-0 items-center gap-1 border-b border-[var(--border)] bg-[var(--bg-subtle)] px-3 xl:hidden" role="tablist" aria-label="Workspace panel">{(["assistant", "canvas"] as const).map((pane) => <button key={pane} type="button" role="tab" aria-selected={mobilePane === pane} onClick={() => setMobilePane(pane)} className={cn("relative min-h-10 flex-1 rounded-md px-3 text-sm", mobilePane === pane ? "font-medium text-[var(--text)]" : "text-[var(--muted)]")}>{pane === "assistant" ? "Assistant" : "Canvas"}{mobilePane === pane && <motion.span layoutId="mobile-pane-active" className="absolute inset-x-0 -bottom-[7px] h-0.5 bg-[var(--text)]" />}</button>)}</div>

    <div className={cn("grid min-h-0 flex-1 grid-cols-1", canvasExpanded ? "xl:grid-cols-1" : "xl:grid-cols-[minmax(0,38fr)_minmax(0,62fr)]")}>
      <section aria-label="Guided BI assistant" className={cn("min-h-0 flex-col border-[var(--border)] bg-[var(--bg)] xl:flex", mobilePane === "assistant" ? "flex" : "hidden", "xl:border-r", canvasExpanded && "xl:hidden")}>
        <div className="flex min-h-0 flex-1 flex-col"><div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-4"><div><h1 className="text-sm font-semibold">Guided BI Assistant</h1><p className="mt-1 text-xs text-[var(--muted)]">A private workspace for {dataset.name}</p></div><span className="font-mono text-[10px] text-[var(--muted)]">{provider}</span></div>
          <div className="scroll-thin flex-1 space-y-5 overflow-y-auto px-4 py-5 sm:px-6">{messages.map((message) => <motion.article key={message.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className={cn("max-w-[95%] rounded-md px-4 py-3", message.role === "user" ? "ml-auto bg-[var(--surface-2)]" : "border border-[var(--border)] bg-[var(--surface)]")}><p className="mb-1.5 font-mono text-[10px] uppercase tracking-[.1em] text-[var(--muted)]">{message.role === "user" ? "You" : "RowVault"}</p><p className="text-sm leading-6">{message.text}</p></motion.article>)}
            <AnimatePresence>{approval && <motion.article initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} className="overflow-hidden rounded-md border border-[var(--border-strong)] bg-[var(--surface)]"><div className="p-4 sm:p-5"><div className="flex items-start justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.12em] text-[var(--muted)]">Review before execution</p><h2 className="mt-1 text-sm font-semibold">Standardize the dataset, preserve every source row</h2></div><span className="shrink-0 rounded-full border border-[var(--verified)]/20 bg-[var(--verified)]/10 px-2.5 py-1 text-[10px] font-medium text-[var(--verified)]">0 rows dropped</span></div><p className="mt-3 text-xs leading-5 text-[var(--muted)]">Trim inconsistent region labels, normalize dates and parse currency fields. Your original file remains unchanged.</p><button type="button" onClick={() => setScriptOpen((open) => !open)} aria-expanded={scriptOpen} className="mt-3 inline-flex min-h-10 items-center gap-2 text-xs font-medium text-[var(--muted)] hover:text-[var(--text)]"><ChevronDown size={14} className={cn("transition-transform", scriptOpen && "rotate-180")} />{scriptOpen ? "Hide" : "Review"} Python / Pandas script</button><AnimatePresence>{scriptOpen && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden"><div className="relative mt-2 overflow-hidden rounded-md border border-[var(--border)] bg-[var(--code-surface)]"><button type="button" onClick={() => void copyText(proposedScript)} className="absolute right-2 top-2 inline-flex min-h-10 items-center gap-1.5 rounded border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] text-[var(--muted)] hover:text-[var(--text)]"><Clipboard size={12} />{copied ? "Copied" : "Copy"}</button><pre className="max-h-56 overflow-auto p-3 pr-20 font-mono text-[10px] leading-5 text-[var(--code-text)]"><code>{highlightPython(proposedScript)}</code></pre></div></motion.div>}</AnimatePresence><div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={() => runApproval(false)} className="inline-flex min-h-10 items-center gap-2 rounded-md bg-[var(--primary)] px-3 text-xs font-medium text-[var(--primary-foreground)]"><Check size={14} />Approve &amp; Run</button><button type="button" onClick={() => runApproval(true)} className="min-h-10 rounded-md border border-[var(--border)] px-3 text-xs font-medium text-[var(--muted)] hover:bg-[var(--surface-2)]">Skip Cleaning</button></div></div></motion.article>}</AnimatePresence>
            {pipelineStep > 0 && !approved && <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4" role="status" aria-live="polite"><p className="text-xs font-medium">{["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"][pipelineStep - 1]}…</p><div className="mt-3 grid grid-cols-4 gap-1.5">{["Profiling", "Standardizing", "Computing KPIs", "Scanning Anomalies"].map((step, index) => <div key={step} className={cn("h-1 rounded-full transition-colors", index < pipelineStep ? "bg-[var(--verified)]" : "bg-[var(--surface-2)]")} />)}</div></div>}{busy && <p className="text-xs text-[var(--muted)]">Thinking through the dataset…</p>}</div>
          <div className="border-t border-[var(--border)] bg-[var(--bg)] p-3 sm:p-4"><div className="mb-3 flex gap-2 overflow-x-auto pb-1 scroll-thin">{starters.map((starter) => <button key={starter} type="button" onClick={() => ask(starter)} className="min-h-10 shrink-0 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 text-[11px] text-[var(--muted)] transition hover:border-[var(--border-strong)] hover:text-[var(--text)]">{starter}</button>)}</div><div className="flex items-center gap-2"><form onSubmit={(event) => { event.preventDefault(); ask(input); }} className="flex min-w-0 flex-1 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 focus-within:border-[var(--text)]"><label className="flex size-10 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--muted)] hover:bg-[var(--surface-2)]" aria-label="Upload CSV, XLSX, or JSON"><Paperclip size={16} /><input type="file" accept=".csv,.xlsx,.json" className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadFile(file); event.currentTarget.value = ""; }} /></label><input ref={chatInputRef} aria-label="Ask RowVault about this dataset" value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); ask(input); } }} placeholder="Ask about the data…" className="h-9 min-w-0 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-[var(--muted-2)]" /><button type="submit" disabled={!input.trim() || busy} aria-label="Send message" className="flex size-10 shrink-0 items-center justify-center rounded bg-[var(--primary)] text-[var(--primary-foreground)] disabled:opacity-45"><Send size={15} /></button></form><button ref={promptTriggerRef} type="button" onClick={() => setPromptHelperOpen(true)} className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] font-medium text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] sm:px-3 sm:text-xs"><FileText size={14} aria-hidden="true" />Prompt Helper</button></div><p className="mt-2 px-1 text-[10px] text-[var(--muted-2)]">CSV · XLSX · JSON · Enter to send</p></div>
        </div>
      </section>

      <section aria-label="Live visual canvas" className={cn("min-h-0 flex-col bg-[var(--bg-subtle)] xl:flex", mobilePane === "canvas" ? "flex" : "hidden")}>
        <div className="scroll-thin flex h-12 shrink-0 items-center gap-1 overflow-x-auto border-b border-[var(--border)] bg-[var(--surface)] px-3 sm:px-5" role="tablist" aria-label="Canvas views">{views.map(({ id, label }) => <button key={id} type="button" role="tab" aria-selected={view === id} onClick={() => setView(id)} className={cn("relative flex h-full shrink-0 items-center px-3 text-xs transition", view === id ? "font-medium text-[var(--text)]" : "text-[var(--muted)] hover:text-[var(--text)]")}>{label}{view === id && <motion.span layoutId="canvas-tab-active" className="absolute inset-x-3 bottom-0 h-0.5 bg-[var(--text)]" transition={{ type: "spring", stiffness: 340, damping: 30 }} />}</button>)}</div>
        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-4 sm:p-6 lg:p-7"><div className="mx-auto max-w-[1100px] space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-3"><div><p className="font-mono text-[10px] uppercase tracking-[.14em] text-[var(--muted)]">Live visual canvas</p><h2 className="mt-1 text-xl font-semibold tracking-tight">{dataset.fileName}</h2></div><button type="button" onClick={() => setCanvasExpanded((expanded) => !expanded)} aria-pressed={canvasExpanded} className="hidden min-h-10 items-center gap-2 rounded-md border border-[var(--border)] px-3 text-xs font-medium hover:bg-[var(--surface)] xl:inline-flex">{canvasExpanded ? "Restore assistant" : "Expand canvas"}<ArrowRight size={14} /></button></div>
          {dataset.columns?.length ? <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="border-b border-[var(--border)] px-4 py-3"><h3 className="text-sm font-semibold">Imported file preview</h3><p className="mt-1 text-xs text-[var(--muted)]">{dataset.columns.length} original headers · first {Math.min(5, sourceRows.length)} of {sourceRows.length} rows</p></div><div className="overflow-x-auto"><table className="w-full min-w-max border-collapse text-left text-xs"><thead><tr>{dataset.columns.map((column) => <th key={column} className="border-b border-[var(--border)] px-3 py-2 font-mono font-medium text-[var(--muted)]">{column}</th>)}</tr></thead><tbody>{sourceRows.slice(0, 5).map((row, index) => <tr key={index} className="border-b border-[var(--border)] last:border-0">{dataset.columns?.map((column) => <td key={column} className="whitespace-nowrap px-3 py-2">{String(row.source?.[column] ?? "")}</td>)}</tr>)}</tbody></table></div></section> : null}
          <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">{[
            { label: "ROWS", value: approved ? selectedRowCount : selectedRowCount, note: "source records" },
            { label: "COLUMNS", value: dataset.columns?.length || 5, note: "typed fields" },
            { label: "OUTLIERS", value: activeAnomalies.length, note: "signals to inspect" },
            { label: "DATA HEALTH", value: approved ? 98.4 : 96.8, note: "preview completeness", suffix: "%" },
          ].map((item) => <article key={item.label} className="min-w-0 rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 sm:p-4"><p className="font-mono text-[9px] tracking-[.12em] text-[var(--muted)] sm:text-[10px]">{item.label}</p><p className="mt-2 text-xl font-semibold tabular-nums sm:text-2xl"><AnimatedMetric value={item.value} suffix={"suffix" in item ? item.suffix : ""} /></p><p className="mt-1 truncate text-[10px] text-[var(--muted)] sm:text-xs">{item.note}</p></article>)}</div>

          <AnimatePresence mode="wait"><motion.div key={view} initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.16 }}>
            {view === "overview" && <div className="space-y-4"><div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><div className="mb-4"><h3 className="text-sm font-semibold">Units Sold Over Time</h3><p className="mt-1 text-xs text-[var(--muted)]">Daily units · active dataset sample</p></div><div className="h-56 w-full"><ResponsiveContainer width="100%" height="100%"><AreaChart data={trend} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}><defs><linearGradient id="unitsFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--text)" stopOpacity={0.14} /><stop offset="100%" stopColor="var(--text)" stopOpacity={0} /></linearGradient></defs><CartesianGrid stroke="var(--grid)" vertical={false} /><XAxis dataKey="label" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} /><Tooltip content={<ChartTip />} /><Area type="monotone" dataKey="units" stroke="var(--text)" strokeWidth={2} fill="url(#unitsFill)" activeDot={{ r: 4, fill: "var(--text)" }} />{activeAnomalies[0] && <ReferenceDot x={trend[activeAnomalies[0].row]?.label} y={activeAnomalies[0].value} r={5} fill="var(--anomaly-amber)" stroke="var(--surface)" strokeWidth={2} />} </AreaChart></ResponsiveContainer></div></div><div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><div className="mb-4"><h3 className="text-sm font-semibold">Revenue by Region</h3><p className="mt-1 text-xs text-[var(--muted)]">Aggregated sales · sample period</p></div><div className="h-52 w-full"><ResponsiveContainer width="100%" height="100%"><BarChart data={regions} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}><CartesianGrid stroke="var(--grid)" vertical={false} /><XAxis dataKey="region" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} /><Tooltip content={<ChartTip />} /><Bar dataKey="revenue" radius={[3, 3, 0, 0]}>{regions.map((item, index) => <Cell key={item.region} fill={index === 0 ? "var(--text)" : "var(--muted-2)"} />)}</Bar></BarChart></ResponsiveContainer></div></div></div>}

            {view === "audit" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Data Audit" title="A transparent change log" note="Every proposed normalization is reviewable; source rows are preserved."><ModeToggle mode={rawAudit ? "json" : "cards"} onChange={(mode) => setRawAudit(mode === "json")} /></SectionTitle>{rawAudit ? <JsonViewer value={auditPayload} onCopy={() => void copyText(JSON.stringify(auditPayload, null, 2))} copied={copied} /> : <div className="space-y-3">{auditPayload.actions.map((item) => <article key={item.column} className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div><h3 className="text-sm font-medium">{item.issue}</h3><p className="mt-1 text-xs text-[var(--muted)]"><span className="font-mono">{item.column}</span> · {item.affected_rows} values</p></div><div className="flex items-center gap-2"><span className="rounded-full bg-[var(--verified)]/10 px-2.5 py-1 text-xs font-medium text-[var(--verified)]">{item.action}</span><span className="font-mono text-[10px] text-[var(--muted)]">0 rows dropped</span></div></article>)}</div>}</section>}

            {view === "anomalies" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Anomaly Review" title="Signals worth a second look" note="Statistical flags are prompts for review, not automatic corrections."><ModeToggle mode={rawAnomalies ? "json" : "cards"} onChange={(mode) => setRawAnomalies(mode === "json")} /></SectionTitle>{rawAnomalies ? <JsonViewer value={outlierPayload} onCopy={() => void copyText(JSON.stringify(outlierPayload, null, 2))} copied={copied} /> : <div className="grid gap-3 xl:grid-cols-2">{activeAnomalies.map((item) => <InsightCard key={`${item.date}-${item.metric}`} item={item} onInspect={inspectRow} />)}</div>}</section>}

            {view === "grid" && <section className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface)]"><div className="flex flex-col gap-3 border-b border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between"><div><p className="font-mono text-[10px] uppercase tracking-[.13em] text-[var(--muted)]">Data Grid</p><h2 className="mt-1 text-sm font-semibold">Source records <span className="font-normal text-[var(--muted)]">· {fmt(selectedRowCount)} rows</span></h2></div><input aria-label="Search rows" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search rows…" className="h-10 w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 text-xs sm:max-w-64" /></div><div className="overflow-x-auto"><table className="w-full min-w-[700px] border-collapse text-left"><thead><tr>{(["date", "region", "product", "units", "revenue"] as const).map((key) => <th key={key} className="border-b border-[var(--border)] px-4 py-3 align-top"><button type="button" onClick={() => toggleSort(key)} className="flex min-h-10 items-center gap-1 font-mono text-[10px] font-medium text-[var(--text)]">{key}{sort?.key === key ? sort.direction === "asc" ? " ↑" : " ↓" : null}</button><span className="mt-1 inline-flex rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[9px] text-[var(--muted)]">{key === "date" ? "datetime64" : key === "units" || key === "revenue" ? "float64" : "string"}</span><span className="mt-1 block text-[9px] text-[var(--muted-2)]">null 0%</span></th>)}</tr></thead><tbody>{visibleRows.slice(0, 24).map((row, index) => <tr key={`${row.date}-${index}`} id={`demo-row-${index}`} className={cn("border-b border-[var(--border)] last:border-0 transition-colors duration-700 hover:bg-[var(--bg-subtle)]", approved && row.source && (String(row.source.region ?? row.region) !== row.region || String(row.source.date ?? row.date) !== row.date) && "bg-[var(--verified)]/10", index === highlightedRow && "bg-[var(--anomaly-amber-soft)]")}><td className="px-4 py-3 text-xs" title={approved ? `Before: ${niceDate(row.date)} · After: ${niceDate(row.date)}` : undefined}>{niceDate(row.date)}</td><td className="px-4 py-3 text-xs" title={approved ? `Before: ${` ${row.region} `} · After: ${row.region}` : undefined}>{row.region}</td><td className="px-4 py-3 text-xs">{row.product}</td><td className="px-4 py-3 font-mono text-xs tabular-nums">{fmt(row.units)}</td><td className="px-4 py-3 font-mono text-xs tabular-nums">${fmt(row.revenue)}</td></tr>)}</tbody></table></div><p className="border-t border-[var(--border)] px-4 py-3 text-[10px] text-[var(--muted)]">Showing {Math.min(visibleRows.length, 24)} preview records · searchable and sortable</p></section>}

            {view === "outputs" && <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 sm:p-5"><SectionTitle eyebrow="Outputs" title="Take your analysis with you" note="Browser-generated exports for the active dataset." /><div className="grid gap-3 sm:grid-cols-2">{[{ name: "Cleaned Dataset · CSV", description: "Normalized rows for spreadsheets", kind: "csv" as const }, { name: "Cleaned Dataset · JSON", description: "Structured records with source fields", kind: "json" as const }, { name: "Audit Log", description: "Actions and row preservation details", kind: "audit" as const }, { name: "Executive Report", description: "Markdown formatted for Obsidian", kind: "report" as const }, { name: "Reproducible Pipeline", description: "Python / Pandas starter script", kind: "pipeline" as const }, { name: "Cleaned Dataset · XLSX", description: "Excel workbook ready for sharing", kind: "xlsx" as const }].map((item) => <article key={item.kind} className="flex items-center justify-between gap-3 rounded-md border border-[var(--border)] p-4"><div className="flex min-w-0 items-center gap-3"><span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-[var(--surface-2)]"><FileSpreadsheet size={15} /></span><div className="min-w-0"><h3 className="text-sm font-medium">{item.name}</h3><p className="mt-1 text-xs text-[var(--muted)]">{item.description}</p></div></div><button type="button" disabled={item.kind === "report" && !approved} onClick={() => exportFile(item.kind)} aria-label={`Download ${item.name}`} className="flex size-10 shrink-0 items-center justify-center rounded-md border border-[var(--border)] hover:bg-[var(--surface-2)] disabled:cursor-not-allowed disabled:opacity-40"><ArrowDownToLine size={15} /></button></article>)}</div><button type="button" onClick={() => showToast("Saved to RowVault Obsidian Vault")} className="min-h-10 rounded-md border border-[var(--border)] px-4 text-xs font-medium hover:bg-[var(--surface-2)]">Save to Obsidian</button></section>}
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
