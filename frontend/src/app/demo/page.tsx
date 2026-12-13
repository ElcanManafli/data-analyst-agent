"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { motion, useInView, useSpring, useTransform } from "framer-motion";
import { useTheme } from "next-themes";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertCircle,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Database,
  Download,
  GitCompare,
  Loader2,
  Moon,
  Paperclip,
  RefreshCw,
  Search,
  ShieldAlert,
  Sun,
  Table2,
  Upload,
  Mic,
  Square,
  X,
  BookmarkPlus,
  ArrowRight,
  FileSpreadsheet,
  ShieldCheck,
  Code2,
  Command,
  Plus,
  Settings,
  ChevronLeft,
} from "lucide-react";
import { api } from "@/lib/api";
import type { AnalyzeResponse, ChatMessage, DatasetMeta, SampleDataset } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CommandPalette, MarkdownReportDialog, PythonCodePreview, RowVaultIntro, RowVaultMark, type PaletteAction } from "@/components/rowvault-shell";
import { WorkspaceInspector } from "@/components/workspace-inspector";
import { buildDemoAnalysis, buildDemoInspect, DEMO_DATASET } from "@/lib/demo-data";
import type { DemoDataset } from "@/lib/demo-data";

type View = "overview" | "cleaning" | "anomalies" | "grid";
type Row = Record<string, unknown>;
type ChartPoint = { label: string; value: number };
type Msg = ChatMessage & { source?: "text" | "voice"; obsidianPath?: string | null; transcript?: string; executedScript?: string | null };


const VIEWS: { id: View; label: string; icon: React.ComponentType<{ size?: number; className?: string }> }[] = [
  { id: "overview", label: "Overview", icon: Database },
  { id: "cleaning", label: "Audit log", icon: GitCompare },
  { id: "anomalies", label: "Anomalies", icon: ShieldAlert },
  { id: "grid", label: "Data grid", icon: Table2 },
];

const PROMPTS = [
  "Which columns need attention?",
  "Summarize the revenue trend",
  "Explain the proposed cleaning changes",
];

function fmtNum(v: unknown): string {
  const n = typeof v === "number" ? v : Number(String(v ?? "").replace(/[^0-9.\-]/g, ""));
  if (!Number.isFinite(n)) return String(v ?? "—");
  const abs = Math.abs(n);
  if (abs >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(n / 1_000).toFixed(1)}K`;
  if (abs >= 1000) return n.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (Number.isInteger(n)) return n.toLocaleString();
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function cellText(v: unknown): string {
  if (v === null || v === undefined || v === "") return "NULL";
  if (typeof v === "number") return fmtNum(v);
  const s = String(v);
  return s.length > 72 ? s.slice(0, 69) + "..." : s;
}

function isNullish(v: unknown) {
  return v === null || v === undefined || v === "";
}

function parseNum(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (v === null || v === undefined || v === "") return null;
  const cleaned = String(v).replace(/[$€£₼,\s]/g, "").replace(/%$/, "");
  if (!cleaned || /[a-zA-Z]{2,}/.test(cleaned)) return null;
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function inferKind(values: unknown[]): "num" | "date" | "str" {
  let num = 0, date = 0, non = 0;
  for (const v of values.slice(0, 40)) {
    if (isNullish(v)) continue;
    non++;
    if (parseNum(v) !== null) { num++; continue; }
    const t = Date.parse(String(v));
    if (Number.isFinite(t) && /\d{1,4}[-/]\d{1,2}|[a-zA-Z]{3}/.test(String(v))) date++;
  }
  if (!non) return "str";
  if (num / non >= 0.7) return "num";
  if (date / non >= 0.6) return "date";
  return "str";
}

function buildCharts(rows: Row[]): { key: string; title: string; points: ChartPoint[] }[] {
  if (!rows.length) return [];
  const cols = Object.keys(rows[0]);
  const kinds = new Map(cols.map((c) => [c, inferKind(rows.map((r) => r[c]))]));
  const numCols = cols.filter((c) => kinds.get(c) === "num");
  const dateCol = cols.find((c) => kinds.get(c) === "date");
  const catCol = cols.find((c) => kinds.get(c) === "str" && rows.some((r) => !isNullish(r[c])));
  const charts: { key: string; title: string; points: ChartPoint[] }[] = [];
  if (dateCol && numCols[0]) {
    const agg = new Map<string, number>();
    for (const r of rows) {
      const k = String(r[dateCol] ?? "").slice(0, 10);
      if (!k) continue;
      agg.set(k, (agg.get(k) || 0) + (parseNum(r[numCols[0]]) || 0));
    }
    const points = [...agg.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(-24).map(([label, value]) => ({ label: label.slice(5) || label, value }));
    if (points.length) charts.push({ key: "trend", title: `${numCols[0]} by ${dateCol}`, points });
  }
  if (catCol && numCols[0]) {
    const agg = new Map<string, number>();
    for (const r of rows) {
      const k = String(r[catCol] ?? "Unknown").trim() || "Unknown";
      agg.set(k, (agg.get(k) || 0) + (parseNum(r[numCols[0]]) || 0));
    }
    const points = [...agg.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([label, value]) => ({ label: label.length > 16 ? label.slice(0, 15) + "…" : label, value }));
    if (points.length) charts.push({ key: "cat", title: `${numCols[0]} by ${catCol}`, points });
  }
  if (!charts.length && numCols[0]) {
    charts.push({ key: "seq", title: numCols[0], points: rows.slice(0, 24).map((r, i) => ({ label: String(i + 1), value: parseNum(r[numCols[0]]) || 0 })) });
  }
  return charts;
}

function buildKpis(analysis: AnalyzeResponse | null, rows: Row[]): { label: string; value: string; display: string; note: string; tone: "neutral" | "good" | "warn" }[] {
  if (!analysis) {
    const cols = rows[0] ? Object.keys(rows[0]) : [];
    return [
      { label: "Rows", value: rows.length ? rows.length.toLocaleString() : "—", display: rows.length ? rows.length.toLocaleString() : "—", note: "loaded", tone: "neutral" },
      { label: "Columns", value: cols.length ? String(cols.length) : "—", display: cols.length ? String(cols.length) : "—", note: "detected", tone: "neutral" },
      { label: "Completeness", value: "—", display: "—", note: "approve analysis", tone: "neutral" },
      { label: "Outliers", value: "—", display: "—", note: "approve analysis", tone: "neutral" },
    ];
  }
  const c = analysis.cleaning;
  const outliers = Array.isArray(analysis.anomalies) ? analysis.anomalies.length : 0;
  return [
    { label: "Rows", value: String(c.rows_after), display: c.rows_after.toLocaleString(), note: `of ${c.rows_before.toLocaleString()} source`, tone: "neutral" },
    { label: "Completeness", value: c.completeness_after_pct.toFixed(1), display: `${c.completeness_after_pct.toFixed(1)}%`, note: `from ${c.completeness_before_pct.toFixed(1)}%`, tone: c.completeness_after_pct >= 95 ? "good" : "warn" },
    { label: "Audit actions", value: String(c.audit_entry_count), display: c.audit_entry_count.toLocaleString(), note: `${analysis.cleaned.columns} columns`, tone: "neutral" },
    { label: "Outliers", value: String(outliers), display: outliers.toLocaleString(), note: outliers > 0 ? "flagged for review" : "none flagged", tone: outliers > 0 ? "warn" : "good" },
  ];
}

function ToneDot({ tone }: { tone: "neutral" | "good" | "warn" | "bad" }) {
  const cls = tone === "good" ? "bg-[var(--positive)]" : tone === "warn" ? "bg-[var(--warning)]" : tone === "bad" ? "bg-[var(--negative)]" : "bg-[var(--muted-2)]";
  return <span className={cn("inline-block size-1.5 rounded-full", cls)} />;
}

function TooltipBox({ active, payload, label }: { active?: boolean; payload?: Array<{ value?: number; name?: string; color?: string }>; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-2 text-[12px] shadow-none">
      <p className="text-[11px] text-[var(--muted)] mb-1 font-mono-num">{label}</p>
      {payload.map((p, i) => (
        <p key={i} className="font-mono-num text-[var(--text)]">
          <span className="text-[var(--muted)] mr-2">{p.name || "value"}</span>{fmtNum(p.value ?? 0)}
        </p>
      ))}
    </div>
  );
}

function NumberTicker({ value, suffix = "" }: { value: number; suffix?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, margin: "-20px" });
  const spring = useSpring(0, { mass: 0.8, stiffness: 75, damping: 20 });
  const display = useTransform(spring, (v) => {
    if (!Number.isFinite(value)) return "—";
    const n = Math.abs(value) >= 100 ? Math.round(v) : Math.round(v * 10) / 10;
    return n.toLocaleString(undefined, { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 1 }) + suffix;
  });
  const [out, setOut] = useState("0" + suffix);
  useEffect(() => { if (inView) spring.set(value); }, [inView, spring, value]);
  useEffect(() => display.on("change", (v) => setOut(v)), [display]);
  return <span ref={ref}>{out}</span>;
}

function KpiValue({ value, display }: { value: number; display: string }) {
  if (!Number.isFinite(value) || display === "N/A") return <>{display}</>;
  const suffix = display.includes("%") ? "%" : "";
  return <NumberTicker value={value} suffix={suffix} />;
}


type DatasetItem = SampleDataset & { file_name: string; demo_rows?: Row[] };

function toDatasetItem(s: SampleDataset): DatasetItem {
  return { ...s, file_name: s.name || s.path.split(/[\\/]/).pop() || s.id };
}

export default function Home() {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  const [samples, setSamples] = useState<DatasetItem[]>([]);
  const [selected, setSelected] = useState<DatasetItem | null>(null);
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);
  const [loadingSamples, setLoadingSamples] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [backendOk, setBackendOk] = useState<boolean | null>(null);
  const [inspectPlan, setInspectPlan] = useState<import("@/lib/types").InspectResponse | null>(null);
  const [inspectLoading, setInspectLoading] = useState(false);
  const [selectedIssueIds, setSelectedIssueIds] = useState<string[]>([]);
  const [showPlanScript, setShowPlanScript] = useState(false);
  const [planScriptViewed, setPlanScriptViewed] = useState(false);
  const [showExecScript, setShowExecScript] = useState(false);
  const [copiedScriptKey, setCopiedScriptKey] = useState<string | null>(null);
  const [expandedScriptId, setExpandedScriptId] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [view, setView] = useState<View>("overview");
  const [datasetQuery, setDatasetQuery] = useState("");
  const [gridQuery, setGridQuery] = useState("");
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [showAudit, setShowAudit] = useState(false);
  const [showLanding, setShowLanding] = useState(true);
  const [auditFilter, setAuditFilter] = useState("");
  const [isDemoMode, setIsDemoMode] = useState(false);
  const [rightPanel, setRightPanel] = useState<"inspector" | "analyst">("inspector");
  const [inspectorTab, setInspectorTab] = useState<"schema" | "insights" | "export">("schema");
  const [navCollapsed, setNavCollapsed] = useState(false);
  const [introVisible, setIntroVisible] = useState(true);
  const [commandOpen, setCommandOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [exportPreviewOpen, setExportPreviewOpen] = useState(false);
  const [editingPlan, setEditingPlan] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [providerMode, setProviderMode] = useState("Local Ollama (Offline - Default)");
  const customProvider = "OpenRouter";
  const [providerApiKey, setProviderApiKey] = useState("");
  const [messages, setMessages] = useState<Msg[]>([
    { id: "m0", role: "assistant", content: "Welcome to RowVault. RowVault keeps analysis local with Ollama by default. Inspect the proposed Python/Pandas plan, choose the checks, and approve before any transformation is applied. Ask focused questions, then export a structured report to Obsidian." },
  ]);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState<string | null>(null);
  const [micError, setMicError] = useState<string | null>(null);
  const [obsidianBusyId, setObsidianBusyId] = useState<string | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaChunksRef = useRef<Blob[]>([]);
  const recordTimerRef = useRef<number | null>(null);
  const isRecording = recording;
  const [copied, setCopied] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const dismissIntro = useCallback(() => setIntroVisible(false), []);

  useEffect(() => setMounted(true), []);
  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen(true);
      }
      if (event.key === "Escape") {
        if (introVisible) dismissIntro();
        setCommandOpen(false);
        setExportPreviewOpen(false);
        setSettingsOpen(false);
      }
    };
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [dismissIntro, introVisible]);
  useEffect(() => { chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, chatBusy, voiceBusy, voiceStatus]);
  useEffect(() => {
    return () => {
      if (recordTimerRef.current) window.clearInterval(recordTimerRef.current);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") mediaRecorderRef.current.stop();
    };
  }, []);

  async function loadSamples() {
    setLoadingSamples(true);
    try {
      const [h, s] = await Promise.all([api.health(), api.samples()]);
      const backendConnected = h.python_backend === "connected";
      setBackendOk(backendConnected);
      const apiSamples = backendConnected ? (s.items || []).filter((item) => item.id !== DEMO_DATASET.id).map(toDatasetItem) : [];
      setSamples([DEMO_DATASET, ...apiSamples]);
      setError(null);
      if (!backendConnected) loadDemoDataset();
    } catch {
      setBackendOk(false);
      setSamples([DEMO_DATASET]);
      setError(null);
      loadDemoDataset();
    } finally {
      setLoadingSamples(false);
    }
  }
  // Run the initial backend probe once per workspace mount; retries remain user-triggered.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void loadSamples(); }, []);

  async function runInspect(target?: DatasetItem) {
    const ds = target || selected;
    if (!ds) return;
    setInspectLoading(true);
    setError(null);
    setEditingPlan(false);
    try {
      const plan = ds.id === DEMO_DATASET.id
        ? buildDemoInspect(ds as DemoDataset)
        : await api.inspect(ds.file_path);
      setInspectPlan(plan);
      setSelectedIssueIds(plan.issues.filter((i) => i.default_enabled && i.id !== "no_major_issues").map((i) => i.id));
      setShowPlanScript(false);
      setPlanScriptViewed(false);
      setMessages((prev) => [...prev, {
        id: crypto.randomUUID(),
        role: "assistant",
        content: ds.id === DEMO_DATASET.id
          ? "Demo review is ready. The sample is synthetic; inspect the proposed Pandas plan and approve selected checks to preview the in-browser transformation. Demo Mode does not execute Python."
          : `Pre-flight scan ready for ${ds.file_name}. Review the proposed Python/Pandas plan and selected checks before RowVault applies any transformations. Chat-generated code is never executed.`,
      }]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The pre-flight scan could not be completed.");
    } finally {
      setInspectLoading(false);
    }
  }

  async function runAnalysis(target?: DatasetItem, opts?: { approved?: boolean; selectedIds?: string[] }) {
    const ds = target || selected;
    if (!ds || analyzing || inspectLoading) return;
    const planMatchesDataset = inspectPlan?.source.file_path === ds.file_path;
    if (!planMatchesDataset) {
      await runInspect(ds);
      return;
    }
    if (!opts?.approved || !planScriptViewed || !inspectPlan.proposed_script.trim()) {
      setError("Open and review the proposed Python plan, then explicitly approve the selected transformations.");
      return;
    }

    setAnalyzing(true);
    setError(null);
    try {
      if (ds.id === DEMO_DATASET.id) {
        const result = buildDemoAnalysis(ds as DemoDataset, opts.selectedIds ?? selectedIssueIds);
        setAnalysis(result);
        setInspectPlan(null);
        setShowExecScript(false);
        setSelected((previous) => ({ ...(previous || ds), rows: result.cleaning.rows_after, columns: result.cleaned.columns }));
        setMessages((previous) => [...previous, {
          id: crypto.randomUUID(),
          role: "assistant",
          content: `Demo preview complete for ${ds.file_name}. ${result.cleaning.rows_before} synthetic rows became ${result.cleaning.rows_after} preview rows with ${result.cleaning.audit_entry_count} selected checks. This deterministic browser preview does not execute Python or send sample data to a model.`,
        }]);
        return;
      }

      const res = await api.analyze({
        file_path: ds.file_path,
        selected_issue_ids: opts.selectedIds ?? selectedIssueIds,
        approval_confirmed: true,
      });
      setAnalysis(res);
      setInspectPlan(null);
      setShowExecScript(false);
      setSelected((previous) => ({ ...(previous || ds), rows: res.cleaning.rows_after, columns: res.cleaned.columns }));
      setMessages((previous) => [...previous, {
        id: crypto.randomUUID(),
        role: "assistant",
        content: `Approved analysis finished for ${ds.file_name}. Rows ${res.cleaning.rows_before.toLocaleString()} → ${res.cleaning.rows_after.toLocaleString()}. Completeness ${res.cleaning.completeness_before_pct.toFixed(1)}% → ${res.cleaning.completeness_after_pct.toFixed(1)}%. ${res.cleaning.audit_entry_count} audit actions recorded.`,
        executedScript: res.executed_script || null,
      }]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The approved analysis could not be completed.");
    } finally {
      setAnalyzing(false);
    }
  }

  function startNewAnalysis() {
    setSelected(null);
    setAnalysis(null);
    setInspectPlan(null);
    setSelectedIssueIds([]);
    setShowPlanScript(false);
    setPlanScriptViewed(false);
    setEditingPlan(false);
    setShowExecScript(false);
    setExportPreviewOpen(false);
    setShowAudit(false);
    setError(null);
    setRightPanel("inspector");
    setMessages([{ id: "m0", role: "assistant", content: "Welcome to RowVault. Analysis stays local with Ollama by default. Load a dataset to inspect its profile, review the proposed Python/Pandas plan, and approve selected transformations before they are applied. Ask about trends or anomalies, then export a structured report to Obsidian. Chat uses structured, non-executable queries." }]);
  }

  function loadDemoDataset() {
    setIsDemoMode(true);
    setSelected(DEMO_DATASET);
    setAnalysis(null);
    setInspectPlan(null);
    setSelectedIssueIds([]);
    setView("overview");
    setShowLanding(false);
    setPage(1);
    setGridQuery("");
    setSortKey(null);
    setError(null);
    setRightPanel("inspector");
    setMessages([{ id: "m0", role: "assistant", content: "Demo Mode is running on synthetic retail-order rows in this browser. No Python runtime, cloud model, or live customer data is involved." }]);
    void runInspect(DEMO_DATASET);
  }

  async function handleSelectSample(sample: DatasetItem) {
    setIsDemoMode(sample.id === DEMO_DATASET.id);
    setSelected(sample);
    setAnalysis(null);
    setView("overview");
    setShowLanding(false);
    setPage(1);
    setGridQuery("");
    setSortKey(null);
    setRightPanel("inspector");
    setMessages((previous) => [...previous, {
      id: crypto.randomUUID(),
      role: "assistant",
      content: sample.id === DEMO_DATASET.id
        ? "Synthetic demo data loaded in this browser. No customer data is used; review the proposed Pandas plan before previewing its changes."
        : `Loaded ${sample.file_name} (${sample.rows.toLocaleString()} rows, ${sample.columns} columns). RowVault is scanning the schema before proposing any changes.`,
    }]);
    await runInspect(sample);
  }

  async function handleUpload(file: File) {
    setUploading(true);
    setError(null);
    try {
      const res = await api.upload(file);
      const meta = res.dataset as DatasetMeta & { name?: string; id?: string; format?: string; domain?: string; description?: string };
      const uploaded: DatasetItem = {
        id: meta.id || crypto.randomUUID(),
        name: meta.name || meta.file_name,
        description: meta.description || "Uploaded dataset",
        path: meta.file_path,
        format: meta.format || (meta.file_name.split(".").pop() || "csv"),
        domain: meta.domain || "upload",
        file_path: meta.file_path,
        rows: meta.rows,
        columns: meta.columns,
        size_bytes: meta.size_bytes,
        file_name: meta.file_name,
      };
      setIsDemoMode(false);
      setSelected(uploaded);
      setAnalysis(null);
      setView("overview");
      setShowLanding(false);
      setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "assistant", content: `Uploaded ${uploaded.file_name} (${uploaded.rows.toLocaleString()} rows, ${uploaded.columns} columns). Scanning for data issues...` }]);
      await runInspect(uploaded);
    } catch (e) {
      if (backendOk !== true && e instanceof TypeError) {
        setError(null);
        loadDemoDataset();
        setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: "The local API is unavailable, so this file wasn’t sent anywhere. Demo Mode is ready with synthetic sample rows; connect the local API to analyze an uploaded file." }]);
      } else {
        setError(e instanceof Error ? e.message : "Upload failed.");
      }
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function sendChat(text: string) {
    const msg = text.trim();
    if (!msg || chatBusy || voiceBusy) return;
    if (providerMode === "Custom User API Key (BYOK)" && !providerApiKey.trim()) {
      setError("Add your OpenRouter API key in the analysis engine settings before sending a cloud request.");
      return;
    }
    if (!selected) {
      setError("Load a dataset before asking RowVault to analyze it.");
      setRightPanel("inspector");
      setInspectorTab("schema");
      return;
    }
    const next: Msg[] = [...messages, { id: crypto.randomUUID(), role: "user", content: msg, source: "text" }];
    setMessages(next);
    setChatInput("");
    if (isDemoMode && selected?.id === DEMO_DATASET.id) {
      const demoRows = (analysis?.cleaned?.preview_rows || selected.demo_rows || []) as Row[];
      const question = msg.toLowerCase();
      const missingColumns = Object.keys(demoRows[0] || {}).map((column) => ({
        column,
        missing: demoRows.filter((row) => isNullish(row[column])).length,
      })).filter((item) => item.missing > 0);
      const revenueTotal = demoRows.reduce((total, row) => total + (parseNum(row.revenue) || 0), 0);
      const outlierCount = demoRows.filter((row) => (parseNum(row.revenue) || 0) > 1500).length;
      const answer = /trend|revenue|sales|total/.test(question)
        ? `Demo insight — synthetic values, computed in this browser (not an LLM response). The visible sample contains ${demoRows.length} order rows and totals ${fmtNum(revenueTotal)} in revenue. One order is above the sample review threshold of 1,500.`
        : /column|missing|quality|attention/.test(question)
          ? `Demo insight — synthetic values, computed in this browser (not an LLM response). ${missingColumns.length ? missingColumns.map((item) => `${item.column}: ${item.missing} missing`).join("; ") : "No missing values remain in the current preview."} ${outlierCount} high-revenue row${outlierCount === 1 ? "" : "s"} exceed the sample review threshold.`
          : `Demo insight — synthetic values, computed in this browser (not an LLM response). The sample has ${demoRows.length} rows and ${Object.keys(demoRows[0] || {}).length} columns. Review the proposed checks before applying the in-browser preview.`;
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: answer }]);
      return;
    }
    setChatBusy(true);
    try {
      const history = next.slice(-10).map((m) => ({ role: m.role, content: m.content }));
      const res = await api.chat({ message: msg, file_path: analysis?.cleaned?.file_path || selected?.file_path, history, provider_mode: providerMode, custom_provider: providerMode === "Custom User API Key (BYOK)" ? customProvider : undefined, api_key: providerMode === "Custom User API Key (BYOK)" ? providerApiKey : undefined });
      setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "assistant", content: res.answer || "(no answer)", executedScript: res.executed_script || null }]);
    } catch (e) {
      setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "assistant", content: `Request failed: ${e instanceof Error ? e.message : "unknown error"}` }]);
    } finally {
      setChatBusy(false);
    }
  }

  async function copySummary() {
    const text = messages.filter((m) => m.role === "assistant").slice(-2).map((m) => m.content).join("\n\n").trim();
    if (!text) return;
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1200); } catch { /* ignore */ }
  }

  const rows = useMemo(() => {
    const cleaned = analysis?.cleaned?.preview_rows;
    if (Array.isArray(cleaned) && cleaned.length) return cleaned as Row[];
    const preview = analysis?.dataset?.preview_rows;
    if (Array.isArray(preview) && preview.length) return preview as Row[];
    if (selected?.id === DEMO_DATASET.id && selected.demo_rows) return selected.demo_rows as Row[];
    return [] as Row[];
  }, [analysis, selected]);
  const columns = useMemo(() => {
    if (analysis?.cleaned?.columns && rows[0]) return Object.keys(rows[0]);
    const profiles = analysis?.dataset?.column_profiles?.map((c) => c.name);
    if (profiles?.length) return profiles;
    return rows[0] ? Object.keys(rows[0]) : [];
  }, [analysis, rows]);
  const charts = useMemo(() => buildCharts(rows), [rows]);
  const kpis = useMemo(() => buildKpis(analysis, rows), [analysis, rows]);
  const changedCols = useMemo(() => new Set((analysis?.cleaning.top_changed_columns || []).map((c) => c.column)), [analysis]);
  const anomalies = useMemo(() => (Array.isArray(analysis?.anomalies) ? analysis!.anomalies : []) as Record<string, unknown>[], [analysis]);
  const filteredSamples = useMemo(() => {
    const q = datasetQuery.trim().toLowerCase();
    if (!q) return samples;
    return samples.filter((s) => `${s.name} ${s.file_name} ${s.description || ''}`.toLowerCase().includes(q));
  }, [samples, datasetQuery]);

  const filteredRows = useMemo(() => {
    const q = gridQuery.trim().toLowerCase();
    let out = rows;
    if (q) out = out.filter((r) => columns.some((c) => String(r[c] ?? "").toLowerCase().includes(q)));
    if (sortKey) {
      out = [...out].sort((a, b) => {
        const av = a[sortKey]; const bv = b[sortKey];
        const an = parseNum(av); const bn = parseNum(bv);
        let cmp = 0;
        if (an !== null && bn !== null) cmp = an - bn;
        else cmp = String(av ?? "").localeCompare(String(bv ?? ""), undefined, { numeric: true, sensitivity: "base" });
        return sortDir === "asc" ? cmp : -cmp;
      });
    }
    return out;
  }, [rows, columns, gridQuery, sortKey, sortDir]);

  const pageSize = 14;
  const totalPages = Math.max(1, Math.ceil(filteredRows.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pageRows = filteredRows.slice((safePage - 1) * pageSize, safePage * pageSize);
  useEffect(() => { setPage(1); }, [gridQuery, sortKey, sortDir, selected?.file_path]);

  const cleaning = analysis?.cleaning;
  const artifactBase = (name: "cleaned" | "report" | "audit" | "excel") => api.artifactUrl(name);
  const activeFileLabel = selected?.file_name || "No dataset loaded";
  const auditEntries = useMemo(() => (((analysis?.cleaning as Record<string, unknown> | undefined)?.audit_entries) || ((analysis?.cleaning as Record<string, unknown> | undefined)?.audit_preview) || []) as Record<string, unknown>[], [analysis]);
  const filteredAudit = useMemo(() => {
    const q = auditFilter.trim().toLowerCase();
    if (!q) return auditEntries;
    return auditEntries.filter((r) => [r.column, r.action, r.audit_flag, r.original_value, r.new_value, r.row_index].some((v) => String(v ?? "").toLowerCase().includes(q)));
  }, [auditEntries, auditFilter]);

  const execBrief = useMemo(() => {
    if (!analysis) return null;
    const main = kpis.find((k) => /total|revenue|amount|sales|metric/i.test(k.label)) || kpis[0];
    const topChanged = analysis.cleaning.top_changed_columns?.[0];
    const anCount = anomalies.length;
    const risk = anCount > 0
      ? `${anCount} anomalies flagged. Completeness ${analysis.cleaning.completeness_after_pct.toFixed(1)}% (from ${analysis.cleaning.completeness_before_pct.toFixed(1)}%).`
      : `No anomalies flagged. Completeness ${analysis.cleaning.completeness_after_pct.toFixed(1)}%.`;
    const action = anCount > 0
      ? `Review flagged rows and validate ${topChanged?.column || "top changed columns"} before sharing.`
      : `Export the cleaned dataset and brief; monitor ${topChanged?.column || "key columns"} on refresh.`;
    return {
      signal: `${main?.label || "Primary metric"}: ${main?.display || "—"} (${main?.note || "from cleaned data"}).`,
      risk,
      action,
    };
  }, [analysis, kpis, anomalies.length]);

  const reportMarkdown = useMemo(() => {
    if (analysis?.report?.markdown) return analysis.report.markdown;
    if (!analysis || !execBrief) return "# RowVault report\n\nRun an approved analysis to generate a report from this dataset.";
    return `# RowVault report — ${selected?.file_name || "Dataset"}\n\n## Primary signal\n\n${execBrief.signal}\n\n## Data quality and risk\n\n${execBrief.risk}\n\n## Recommended next action\n\n${execBrief.action}\n\n## Cleaning summary\n\n- Rows preserved: ${analysis.cleaning.rows_after}/${analysis.cleaning.rows_before}\n- Completeness: ${analysis.cleaning.completeness_before_pct.toFixed(1)}% → ${analysis.cleaning.completeness_after_pct.toFixed(1)}%\n- Audit actions: ${analysis.cleaning.audit_entry_count}\n`;
  }, [analysis, execBrief, selected?.file_name]);

  function downloadFile(filename: string, content: BlobPart, type: string) {
    const objectUrl = URL.createObjectURL(new Blob([content], { type }));
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
  }

  function downloadDemoCsv() {
    if (!rows.length || !columns.length) return;
    const escapeCell = (value: unknown) => {
      const raw = value === null || value === undefined ? "" : String(value);
      const safe = /^[\s]*[=+@]/.test(raw) || (/^[\s]*-/.test(raw) && !/^[\s]*-\d+(?:\.\d+)?$/.test(raw)) ? `'${raw}` : raw;
      return `"${safe.replaceAll('"', '""')}"`;
    };
    const csv = [columns.map(escapeCell).join(","), ...rows.map((row) => columns.map((column) => escapeCell(row[column])).join(","))].join("\r\n");
    downloadFile("rowvault-synthetic-demo.csv", csv, "text/csv;charset=utf-8");
  }

  function downloadCsv() {
    if (isDemoMode) {
      downloadDemoCsv();
      return;
    }
    if (backendOk !== true || !analysis) {
      setError("Connect the local API and run an approved analysis before downloading the cleaned CSV.");
      return;
    }
    const anchor = document.createElement("a");
    anchor.href = artifactBase("cleaned");
    anchor.rel = "noopener noreferrer";
    anchor.target = "_blank";
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
  }

  async function downloadChartPng() {
    const svg = document.querySelector<SVGSVGElement>("#analysis-chart svg");
    if (!svg) {
      setError("Run or load an analysis before exporting a chart image.");
      return;
    }
    try {
      const styles = getComputedStyle(document.documentElement);
      const markup = new XMLSerializer().serializeToString(svg).replace(/var\((--[^)]+)\)/g, (_match, token: string) => styles.getPropertyValue(token).trim() || "currentColor");
      const svgUrl = URL.createObjectURL(new Blob([markup], { type: "image/svg+xml;charset=utf-8" }));
      const image = new Image();
      image.crossOrigin = "anonymous";
      image.onload = () => {
        const scale = 2;
        const canvas = document.createElement("canvas");
        canvas.width = image.naturalWidth * scale;
        canvas.height = image.naturalHeight * scale;
        const context = canvas.getContext("2d");
        if (!context) {
          URL.revokeObjectURL(svgUrl);
          setError("This browser could not prepare the chart export.");
          return;
        }
        context.scale(scale, scale);
        context.fillStyle = styles.getPropertyValue("--surface").trim();
        context.fillRect(0, 0, image.naturalWidth, image.naturalHeight);
        context.drawImage(image, 0, 0);
        canvas.toBlob((blob) => {
          URL.revokeObjectURL(svgUrl);
          if (blob) downloadFile("rowvault-analysis-chart.png", blob, "image/png");
          else setError("The chart image could not be exported.");
        }, "image/png");
      };
      image.onerror = () => {
        URL.revokeObjectURL(svgUrl);
        setError("The chart image could not be rendered for export.");
      };
      image.src = svgUrl;
    } catch {
      setError("The chart image could not be exported.");
    }
  }

  async function saveBriefToObsidian() {
    if (!analysis) return;
    if (isDemoMode || backendOk !== true) {
      const filename = isDemoMode ? "rowvault-synthetic-demo-report.md" : "rowvault-report.md";
      downloadFile(filename, reportMarkdown, "text/markdown;charset=utf-8");
      const message = isDemoMode
        ? "Downloaded the synthetic demo report as Markdown. Connect the local API to write reports directly into your Obsidian vault."
        : "The local API is offline, so the report was downloaded as Markdown instead of being written to Obsidian.";
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: message }]);
      return;
    }
    try {
      const res = await api.exportObsidian({ title: `RowVault Brief - ${selected?.file_name || "dataset"}`, content: reportMarkdown, dataset_name: selected?.file_name || null });
      const message = res.obsidian_path ? `Report saved to Obsidian.\n${res.obsidian_path}` : "Report saved to Obsidian.";
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: message, obsidianPath: res.obsidian_path || null }]);
    } catch (e) {
      setMicError(e instanceof Error ? e.message : "The report could not be written to Obsidian.");
    }
  }

  function formatRecordTime(total: number) {
    const m = Math.floor(total / 60).toString().padStart(2, "0");
    const sec = (total % 60).toString().padStart(2, "0");
    return `${m}:${sec}`;
  }

  async function startRecording() {
    setMicError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setMicError("Voice recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      mediaChunksRef.current = [];
      recorder.ondataavailable = (e) => { if (e.data && e.data.size > 0) mediaChunksRef.current.push(e.data); };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        if (recordTimerRef.current) { window.clearInterval(recordTimerRef.current); recordTimerRef.current = null; }
        setRecording(false);
        const blob = new Blob(mediaChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        mediaChunksRef.current = [];
        if (!blob.size) { setVoiceStatus(null); return; }
        await submitVoice(blob);
      };
      mediaRecorderRef.current = recorder;
      setRecordSeconds(0);
      setRecording(true);
      recorder.start();
      recordTimerRef.current = window.setInterval(() => setRecordSeconds((s) => s + 1), 1000);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Microphone permission denied.";
      setMicError(`Microphone unavailable: ${msg}`);
    }
  }

  function cancelRecording() {
    if (recordTimerRef.current) { window.clearInterval(recordTimerRef.current); recordTimerRef.current = null; }
    const rec = mediaRecorderRef.current;
    if (rec && rec.state !== "inactive") {
      mediaChunksRef.current = [];
      rec.onstop = () => { rec.stream.getTracks().forEach((t) => t.stop()); };
      rec.stop();
    }
    setRecording(false);
    setRecordSeconds(0);
    setVoiceStatus(null);
  }

  async function submitVoice(audio: Blob) {
    setVoiceBusy(true);
    setMicError(null);
    try {
      setVoiceStatus("Transcribing voice...");
      const history = messages.slice(-10).map((m) => ({ role: m.role, content: m.content }));
      const res = await api.voiceCommand({
        audio,
        file_path: analysis?.cleaned?.file_path || selected?.file_path,
        dataset_id: selected?.id,
        history,
        save_to_obsidian: false,
        provider_mode: providerMode,
        custom_provider: providerMode === "Custom User API Key (BYOK)" ? customProvider : undefined,
        api_key: providerMode === "Custom User API Key (BYOK)" ? providerApiKey : undefined,
      });
      const transcript = res.transcript || "(empty transcript)";
      setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "user", content: transcript, source: "voice" }]);
      setVoiceStatus(res.obsidian_saved ? "Saving to Obsidian..." : "Analyzing data...");
      const answer = res.answer || "(no answer)";
      setMessages((prev) => [...prev, {
        id: crypto.randomUUID(),
        role: "assistant",
        content: answer,
        source: "voice",
        obsidianPath: res.obsidian_path || null,
      }]);
      if (res.obsidian_saved) {
        setVoiceStatus(`Saved to Obsidian: ${res.obsidian_path || "note created"}`);
        window.setTimeout(() => setVoiceStatus(null), 2500);
      } else {
        setVoiceStatus(null);
      }
    } catch (e) {
      setMicError(e instanceof Error ? e.message : "Voice command failed.");
      setVoiceStatus(null);
    } finally {
      setVoiceBusy(false);
    }
  }

  async function saveMessageToObsidian(msg: Msg) {
    if (!msg.content.trim()) return;
    setObsidianBusyId(msg.id);
    try {
      const title = `RowVault Insight - ${(selected?.file_name || "dataset").replace(/\.[^.]+$/, "")}`;
      const res = await api.exportObsidian({ title, content: msg.content, dataset_name: selected?.file_name || "dataset" });
      setMessages((prev) => prev.map((m) => m.id === msg.id ? { ...m, obsidianPath: res.obsidian_path || m.obsidianPath || "Saved" } : m));
    } catch (e) {
      setMicError(e instanceof Error ? e.message : "Obsidian export failed.");
    } finally {
      setObsidianBusyId(null);
    }
  }


  const paletteActions: PaletteAction[] = [
    { label: "New analysis", detail: "Clear the active dataset and start a fresh session", shortcut: "N", run: startNewAnalysis },
    { label: "Load synthetic demo", detail: "Open the built-in sample without the Python API", shortcut: "D", run: loadDemoDataset },
    { label: "Upload CSV or Excel", detail: "Choose a local file for an API-backed analysis", shortcut: "U", run: () => fileRef.current?.click() },
    { label: "Inspect current dataset", detail: selected ? "Scan the schema and prepare a reviewable cleaning plan" : "Load a dataset before scanning", shortcut: "I", run: () => { void runInspect(); } },
    { label: "Open analyst", detail: "Ask focused questions about the active dataset", run: () => setRightPanel("analyst") },
    { label: "Open data inspector", detail: "Review column types, missing values, and sample rows", run: () => { setRightPanel("inspector"); setInspectorTab("schema"); } },
    { label: "Preview report", detail: "Review the structured Markdown export", run: () => { setRightPanel("inspector"); setInspectorTab("export"); if (analysis) setExportPreviewOpen(true); } },
    { label: mounted && theme === "dark" ? "Switch to light theme" : "Switch to dark theme", detail: "Change the workspace appearance", run: () => setTheme(mounted && theme === "dark" ? "light" : "dark") },
    { label: "Replay intro", detail: "Replay the RowVault opening sequence", run: () => setIntroVisible(true) },
  ];
  const overlayOpen = introVisible || commandOpen || exportPreviewOpen;

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <div className="flex min-h-screen" inert={overlayOpen || undefined} aria-hidden={overlayOpen ? true : undefined}>
        <aside aria-label="Workspace navigation" className={cn("hidden lg:flex shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-subtle)] transition-[width] duration-200", navCollapsed ? "w-[72px]" : "w-[256px]")}>
          <div className="h-14 px-3 flex items-center gap-2 border-b border-[var(--border)]">
            <Link href="/" className="min-w-0 flex-1 flex items-center gap-3 text-left" aria-label="Return to RowVault home">
              <RowVaultMark className="shrink-0" size={30} />
              {!navCollapsed && <span className="min-w-0"><span className="block text-[14px] font-semibold tracking-[-0.02em] leading-none">RowVault</span><span className="block text-[11px] text-[var(--muted)] mt-1">Private data workspace</span></span>}
            </Link>
            <button onClick={() => setNavCollapsed((value) => !value)} aria-label={navCollapsed ? "Expand navigation" : "Collapse navigation"} title={navCollapsed ? "Expand navigation" : "Collapse navigation"} className="size-8 shrink-0 inline-flex items-center justify-center rounded-md text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--surface-2)]">
              <ChevronLeft size={15} className={cn("transition-transform", navCollapsed && "rotate-180")} />
            </button>
          </div>

          <div className="p-3 border-b border-[var(--border)]">
            <button onClick={startNewAnalysis} title="Start a new analysis" className={cn("h-9 w-full inline-flex items-center justify-center gap-2 rounded-md bg-[var(--accent)] px-3 text-[12px] font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)] transition-colors", navCollapsed && "px-0")}>
              <Plus size={14} />{!navCollapsed && "New analysis"}
            </button>
          </div>

          <div className="p-3 border-b border-[var(--border)]">
            {!navCollapsed && <p className="label-xs px-1 mb-2">Workspace</p>}
            <div className="flex flex-col gap-1">
              {VIEWS.map((v) => {
                const Icon = v.icon;
                const active = view === v.id;
                return (
                  <button key={v.id} onClick={() => { setView(v.id); if (v.id === "overview" && !selected && !analysis) setShowLanding(true); else setShowLanding(false); }}
                    aria-current={active ? "page" : undefined} title={navCollapsed ? v.label : undefined}
                    className={cn("relative w-full flex items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[13px] transition-colors", navCollapsed && "justify-center px-0", active ? "text-[var(--text)]" : "text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--surface-2)]")}>
                    {active && <motion.span layoutId="rowvault-nav-active" transition={{ type: "spring", stiffness: 500, damping: 38 }} className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-[var(--accent)]" />}
                    <Icon size={15} className={cn("relative shrink-0", active && "text-[var(--accent)]")} />
                    {!navCollapsed && <span className="relative flex-1">{v.label}</span>}
                    {!navCollapsed && v.id === "anomalies" && analysis && anomalies.length > 0 && <span className="ml-auto text-[10px] font-mono-num px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[var(--warning)]">{anomalies.length}</span>}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="p-3 border-b border-[var(--border)] min-h-0">
            {!navCollapsed && <div className="flex items-center justify-between px-1 mb-2"><p className="label-xs">Datasets</p><span className="text-[10px] font-mono-num text-[var(--muted-2)]">{filteredSamples.length}</span></div>}
            {!navCollapsed && <div className="relative mb-2"><Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" /><input value={datasetQuery} onChange={(event) => setDatasetQuery(event.target.value)} aria-label="Filter datasets" placeholder="Filter datasets" className="w-full h-8 rounded-md border border-[var(--border)] bg-[var(--surface)] pl-8 pr-2 text-[12px] placeholder:text-[var(--muted-2)] outline-none focus:border-[var(--border-strong)]" /></div>}
            <div className="flex flex-col gap-1 max-h-[320px] overflow-auto scroll-thin pr-1">
              {loadingSamples && !samples.length ? <p className="px-2 py-3 text-[11px] text-[var(--muted)]">Loading datasets…</p> : filteredSamples.map((sample) => {
                const active = selected?.file_path === sample.file_path;
                return <button key={sample.id} onClick={() => void handleSelectSample(sample)} title={navCollapsed ? `${sample.name} · ${sample.rows} rows` : undefined} className={cn("w-full rounded-md border text-left transition-colors", navCollapsed ? "size-10 mx-auto flex items-center justify-center" : "px-2.5 py-2", active ? "bg-[var(--surface)] border-[var(--border-strong)]" : "border-transparent hover:bg-[var(--surface-2)] hover:border-[var(--border)]")}>
                  {navCollapsed ? <Database size={15} className={active ? "text-[var(--accent)]" : "text-[var(--muted)]"} /> : <><span className="flex items-center justify-between gap-2"><span className="truncate text-[12px] font-medium">{sample.name}</span>{active && <span className="size-1.5 rounded-full bg-[var(--accent)] shrink-0" />}</span><span className="mt-1 block text-[10px] font-mono-num text-[var(--muted)]">{sample.id === DEMO_DATASET.id ? "SYNTHETIC · BROWSER DEMO" : `${sample.rows.toLocaleString()} rows · ${sample.columns} columns`}</span></>}
                </button>;
              })}
              {!loadingSamples && filteredSamples.length === 0 && !navCollapsed && <p className="px-2 py-3 text-[12px] leading-5 text-[var(--muted)]">No datasets match that filter. Clear it or upload a CSV/XLSX to start a private analysis.</p>}
            </div>
          </div>

          {!navCollapsed && <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="label-xs mb-2">Recent session</p>
            {selected ? <button onClick={() => { setView("overview"); setShowLanding(false); }} className="w-full text-left text-[12px] truncate text-[var(--text)] hover:text-[var(--accent)]">{selected.file_name}</button> : <p className="text-[11px] leading-5 text-[var(--muted)]">Open a dataset and its current session will appear here.</p>}
            {analysis && <p className="mt-1 text-[10px] text-[var(--muted)]">{analysis.cleaning.rows_after.toLocaleString()} cleaned rows · {analysis.cleaning.audit_entry_count} audit actions</p>}
          </div>}

          <div className="mt-auto p-3 flex flex-col gap-2">
            {!navCollapsed && <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-3">
              <label htmlFor="engine-nav" className="label-xs mb-2 block">Analysis engine</label>
              <select id="engine-nav" value={providerMode} onChange={(event) => setProviderMode(event.target.value)} className="h-9 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-subtle)] px-2 text-[12px] outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                <option value="Local Ollama (Offline - Default)">Ollama · local-first</option>
                <option value="Built-in Gemini API (.env)">Gemini · cloud API</option>
                <option value="Custom User API Key (BYOK)">OpenRouter · bring your key</option>
              </select>
              {providerMode === "Custom User API Key (BYOK)" && <div className="mt-2 space-y-2"><label htmlFor="provider-api-key" className="sr-only">OpenRouter API key</label><input id="provider-api-key" type="password" autoComplete="off" value={providerApiKey} onChange={(event) => setProviderApiKey(event.target.value)} placeholder="OpenRouter API key" className="h-8 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-subtle)] px-2 text-[11px]" /><p className="text-[10px] leading-4 text-[var(--muted)]">Used for this session only; sent to your local RowVault API, not stored here.</p></div>}
              <p className="mt-2 text-[10px] leading-4 text-[var(--muted)]">{providerMode.startsWith("Local") ? "Offline · prompts stay on this machine." : providerMode === "Built-in Gemini API (.env)" ? "Cloud API · Gemini may receive dataset context." : "Cloud API · OpenRouter may receive dataset context."}</p>
            </div>}
            <div className="relative">
              {settingsOpen && <div role="menu" aria-label="Workspace settings" className={cn("absolute bottom-full mb-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1 shadow-xl", navCollapsed ? "left-0 w-48" : "left-0 right-0")}>
                <button role="menuitem" onClick={() => { setSettingsOpen(false); setIntroVisible(true); }} className="w-full rounded px-2.5 py-2 text-left text-[12px] hover:bg-[var(--surface-2)]">Replay intro</button>
                <button role="menuitem" onClick={() => { setTheme(mounted && theme === "dark" ? "light" : "dark"); setSettingsOpen(false); }} className="w-full rounded px-2.5 py-2 text-left text-[12px] hover:bg-[var(--surface-2)]">Switch to {mounted && theme === "dark" ? "light" : "dark"} theme</button>
              </div>}
              <button onClick={() => setSettingsOpen((value) => !value)} aria-haspopup="menu" aria-expanded={settingsOpen} title={navCollapsed ? "Settings" : undefined} className={cn("h-9 w-full inline-flex items-center gap-2 rounded-md px-2.5 text-[12px] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]", navCollapsed && "justify-center px-0")}><Settings size={14} />{!navCollapsed && "Settings"}</button>
            </div>
            {!navCollapsed && <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--muted)]">
              <span className="inline-flex items-center gap-2"><ToneDot tone={backendOk ? "good" : backendOk === false ? "warn" : "warn"} />{backendOk ? "Local API connected" : backendOk === false ? "Demo ready · API offline" : "Checking local API"}</span>
              <span className="font-mono-num">{api.base.replace(/^https?:\/\//, "")}</span>
            </div>}
          </div>
        </aside>

        <div className="flex-1 min-w-0 flex flex-col">
          <header className="sticky top-0 z-20 flex h-auto min-h-14 shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-[var(--border)] bg-[var(--bg)]/95 px-2 py-2 sm:h-14 sm:flex-nowrap sm:px-5">
            <div className="flex items-center gap-2 min-w-0 text-[13px]">
              <div className="lg:hidden size-6 rounded border border-[var(--border-strong)] bg-[var(--surface)] flex items-center justify-center mr-1">
                <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M2 3.5h5v9H2zM9 3.5h5v4H9zM9 9.5h5v3H9z" stroke="currentColor" strokeWidth="1.2" /></svg>
              </div>
              <span className="text-[var(--muted)] hidden sm:inline">Workspace</span>
              <ChevronRight size={14} className="text-[var(--muted-2)] hidden sm:inline" />
              <span className="font-medium truncate">{selected ? activeFileLabel : "Overview"}</span>
              {isDemoMode && <span role="status" className="inline-flex max-w-[106px] shrink-0 truncate rounded-full border border-[var(--positive)]/20 bg-[var(--positive-soft)] px-2 py-1 text-[9px] font-medium text-[var(--positive)] sm:max-w-none sm:text-[10px]"><span className="sm:hidden">Demo · Sample</span><span className="hidden sm:inline">Demo Mode · Sample BI Engine</span></span>}
              {analysis && <span className="hidden md:inline-flex items-center gap-1.5 ml-2 text-[11px] font-mono-num text-[var(--muted)]"><ToneDot tone="good" />cleaned</span>}
              {analyzing && <span className="inline-flex items-center gap-1.5 ml-2 text-[11px] text-[var(--muted)]"><Loader2 size={12} className="animate-spin" />Running</span>}
            </div>
            <div className="flex w-full flex-wrap items-center justify-end gap-1.5 sm:w-auto sm:gap-2">
              <Link href="/" className="inline-flex h-8 items-center rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[11px] text-[var(--muted)] hover:text-[var(--text)]">Home</Link>
              <Link href="/#download" className="inline-flex h-8 items-center rounded-md bg-[var(--accent)] px-2.5 text-[11px] font-medium text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)]">Download App</Link>
              <select value={providerMode} onChange={(event) => setProviderMode(event.target.value)} aria-label="Analysis engine" className="h-8 max-w-[138px] rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[11px] lg:hidden">
                <option value="Local Ollama (Offline - Default)">Ollama · local</option>
                <option value="Built-in Gemini API (.env)">Gemini · cloud</option>
                <option value="Custom User API Key (BYOK)">OpenRouter · BYOK</option>
              </select>
              {providerMode === "Custom User API Key (BYOK)" && <input type="password" autoComplete="off" aria-label="OpenRouter API key" value={providerApiKey} onChange={(event) => setProviderApiKey(event.target.value)} placeholder="API key" className="h-8 w-24 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 text-[10px] sm:hidden" />}
              <button onClick={() => setCommandOpen(true)} title="Search workspace · Ctrl/⌘ K" aria-label="Open command palette" className="h-8 px-2.5 hidden sm:inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[12px] text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--surface-2)]">
                <Command size={13} /><span className="hidden xl:inline">Search</span><kbd className="rounded border border-[var(--border)] px-1 py-0.5 font-mono text-[9px]">⌘K</kbd>
              </button>
              <button onClick={() => setTheme(mounted && theme === "dark" ? "light" : "dark")} className="size-8 inline-flex items-center justify-center rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-2)] text-[var(--muted)] hover:text-[var(--text)] transition-colors" aria-label="Toggle theme" title="Toggle theme">
                {mounted && theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
              </button>
              <button onClick={() => fileRef.current?.click()} className="h-8 px-3 inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-2)] text-[13px] transition-colors">
                {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}<span className="hidden sm:inline">Upload</span>
              </button>
              <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; if (file) void handleUpload(file); }} />
              <button onClick={() => inspectPlan ? (setShowPlanScript(true), setPlanScriptViewed(true), document.getElementById("script-review")?.scrollIntoView({ behavior: "smooth", block: "center" })) : void runInspect()} disabled={!selected || analyzing || inspectLoading} className="h-8 shrink-0 whitespace-nowrap px-2 sm:px-3 inline-flex items-center gap-2 rounded-md bg-[var(--accent)] text-[var(--accent-contrast)] text-[12px] font-semibold hover:bg-[var(--accent-strong)] disabled:bg-[var(--surface-3)] disabled:text-[var(--muted-2)] disabled:cursor-not-allowed transition-colors">
                {inspectLoading ? <Loader2 size={14} className="animate-spin" /> : <ArrowUpRight size={14} />}<span className="hidden sm:inline">{inspectLoading ? "Scanning" : inspectPlan ? "Review script" : "Inspect dataset"}</span><span className="sr-only sm:hidden">{inspectLoading ? "Scanning" : inspectPlan ? "Review script" : "Inspect dataset"}</span>
              </button>
            </div>
          </header>

          {backendOk === false && (
            <div className="mx-4 sm:mx-5 mt-4 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2.5 text-[12px] text-[var(--muted)] flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
              <div className="flex min-w-0 items-start gap-2"><AlertCircle size={14} className="mt-0.5 shrink-0 text-[var(--accent)]" /><span className="min-w-0 break-words"><strong className="font-medium text-[var(--text)]">Local API offline.</strong> The synthetic demo still works in this browser; live analysis and direct Obsidian writing need the local API at <span className="break-all font-mono-num">{api.base}</span>.</span></div>
              <button onClick={() => void loadSamples()} className="h-7 px-2.5 shrink-0 inline-flex items-center gap-1.5 rounded border border-[var(--border)] hover:bg-[var(--surface-2)] text-[11px] font-medium"><RefreshCw size={12} />Retry</button>
            </div>
          )}

          <div className="flex-1 min-w-0 flex flex-col xl:flex-row items-stretch xl:items-start">
            <main className="flex-1 min-w-0 p-4 sm:p-5 space-y-4">
              {error && (
                <div className="rounded-md border border-[rgba(220,38,38,0.25)] bg-[var(--negative-soft)] px-3 py-2.5 text-[12px] text-[var(--negative)] flex items-start gap-2">
                  <AlertCircle size={14} className="mt-0.5 shrink-0" /><span>{error}</span>
                </div>
              )}

              <div className="flex items-end justify-between gap-4 flex-wrap">
                <div>
                  {selected && <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-[var(--muted)]">
                    <span className="font-mono-num">{selected.rows.toLocaleString()} rows</span><span aria-hidden="true" className="text-[var(--muted-2)]">/</span><span className="font-mono-num">{selected.columns} columns</span><span aria-hidden="true" className="text-[var(--muted-2)]">/</span><span className="max-w-[260px] truncate font-mono-num">{selected.file_name}</span>
                    {isDemoMode && <span className="rounded border border-[var(--accent-soft)] bg-[var(--accent-soft)] px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wide text-[var(--accent)]">Synthetic demo</span>}
                  </div>}
                  <h1 className="text-[24px] font-semibold tracking-[-0.03em] leading-tight text-balance">{analysis ? "Analysis results" : selected ? "Dataset workspace" : "Your data. Under your control."}</h1>
                  <p className="mt-1 max-w-2xl text-[13px] leading-6 text-[var(--muted)]">
                    {analysis
                      ? `${cleaning?.rows_before.toLocaleString()} source rows · ${cleaning?.rows_after.toLocaleString()} output rows · ${cleaning?.audit_entry_count.toLocaleString()} audit actions recorded.`
                      : selected
                        ? isDemoMode ? "Synthetic sample loaded in-browser. Inspect the schema, review the proposed Pandas plan, then approve a local preview." : "Schema scan first. Review the proposed Python/Pandas plan and selected checks before RowVault applies any changes."
                        : "A local-first analyst for sensitive datasets. Start with a synthetic sample or open a file from your machine."}
                  </p>
                </div>
              </div>

              <ol aria-label="Analysis workflow" className="grid min-w-0 grid-cols-2 gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 sm:grid-cols-5">
                {["Choose data", "Scan schema", "Review plan", "Approve changes", "Export report"].map((step, index) => {
                  const activeStep = analysis ? 4 : analyzing ? 3 : inspectPlan ? 2 : selected ? 1 : 0;
                  const complete = index < activeStep;
                  const active = index === activeStep;
                  return <li key={step} aria-current={active ? "step" : undefined} className={cn("flex min-w-0 items-center gap-2 rounded-md px-2 py-2 text-[11px]", active ? "bg-[var(--accent-soft)] text-[var(--text)]" : "text-[var(--muted)]")}>
                    <span className={cn("flex size-5 shrink-0 items-center justify-center rounded-full border font-mono text-[9px]", complete ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-contrast)]" : active ? "border-[var(--accent)] text-[var(--accent)]" : "border-[var(--border-strong)] text-[var(--muted-2)]")}>{complete ? <Check size={11} /> : String(index + 1).padStart(2, "0")}</span><span className="min-w-0 break-words leading-4">{step}</span>
                  </li>;
                })}
              </ol>

              {inspectPlan && (
                <section className="border border-[var(--border-strong)] rounded-lg bg-[var(--surface)] overflow-hidden">
                  <div className="px-4 py-3 border-b border-[var(--border)] flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <ShieldCheck size={15} className="text-[var(--accent)]" />
                        <p className="text-[13px] font-medium text-[var(--text)]">Pre-flight cleaning plan</p>
                        <span className="text-[10px] px-1.5 py-0.5 rounded border border-[var(--border)] text-[var(--muted)] font-mono">{inspectPlan.issues.length} checks</span>
                      </div>
                      <p className="text-[12px] text-[var(--muted)] mt-1">Review the proposed Python/Pandas plan and selected checks before approving. RowVault applies only the selected, validated transformations; chat never executes generated code.</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button onClick={() => setEditingPlan((value) => !value)} disabled={analyzing} className="h-9 rounded-md border border-[var(--border)] px-3 text-[11px] font-medium text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)] disabled:opacity-50">{editingPlan ? "Done editing" : "Edit checks"}</button>
                      <button onClick={() => { setInspectPlan(null); setSelectedIssueIds([]); setPlanScriptViewed(false); setShowPlanScript(false); setError(null); }} disabled={analyzing} className="h-9 rounded-md border border-[var(--border)] px-3 text-[11px] font-medium text-[var(--muted)] hover:border-[var(--negative)] hover:text-[var(--negative)] disabled:opacity-50">Reject</button>
                      <button onClick={() => void runAnalysis(undefined, { approved: true, selectedIds: selectedIssueIds })} disabled={analyzing || inspectLoading || !planScriptViewed || !inspectPlan.proposed_script.trim()} className="inline-flex h-9 items-center gap-2 rounded-md bg-[var(--accent)] px-3 text-[11px] font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)] disabled:cursor-not-allowed disabled:opacity-45 transition-colors">
                        {analyzing ? <Loader2 size={14} className="animate-spin" /> : <Check size={13} />}
                        {analyzing ? "Applying approved checks…" : isDemoMode ? "Approve & preview" : "Approve & apply"}
                      </button>
                    </div>
                  </div>
                  <div className="divide-y divide-[var(--border)]">
                    {inspectPlan.issues.map((issue) => {
                      const checked = selectedIssueIds.includes(issue.id);
                      const disabled = issue.id === "no_major_issues";
                      return (
                        <label key={issue.id} className={cn("flex items-start gap-3 px-4 py-3", !disabled && editingPlan && "cursor-pointer hover:bg-[var(--surface-2)]/60")}>
                          <input type="checkbox" checked={disabled ? true : checked} disabled={disabled || !editingPlan} aria-label={`${issue.title} cleaning check`}
                            onChange={(event) => {
                              if (disabled) return;
                              setPlanScriptViewed(false);
                              setSelectedIssueIds((previous) => event.target.checked ? [...previous, issue.id] : previous.filter((id) => id !== issue.id));
                            }}
                            className="mt-0.5 size-4 rounded border-[var(--border-strong)] accent-[var(--accent)] disabled:opacity-80" />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 flex-wrap">
                              <p className="text-[12px] font-medium text-[var(--text)]">{issue.title}</p>
                              <span className="text-[10px] font-mono text-[var(--muted)]">{issue.affected_rows} rows</span>
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--surface-2)] border border-[var(--border)] text-[var(--muted)]">{issue.recommended_action}</span>
                            </div>
                            <p className="text-[11px] text-[var(--muted)] mt-0.5 leading-5">{issue.description}</p>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                  <div id="script-review" className="border-t border-[var(--border)] px-4 py-3">
                    <button onClick={() => { const next = !showPlanScript; setShowPlanScript(next); if (next) setPlanScriptViewed(true); }} aria-expanded={showPlanScript} aria-controls="proposed-python-code" className="inline-flex items-center gap-2 text-[12px] font-medium text-[var(--text)] hover:text-[var(--accent)]">
                      <Code2 size={14} />{showPlanScript ? "Hide proposed Python" : "Review proposed Python"}
                      <ChevronDown size={14} className={cn("transition-transform", showPlanScript && "rotate-180")} />
                    </button>
                    <p className="mt-1 text-[10px] leading-4 text-[var(--muted)]">Open the code preview before approval. Editing checks only changes which approved operations run; RowVault never executes chat-generated code.</p>
                    {showPlanScript && (
                      <div id="proposed-python-code" className="mt-3 overflow-hidden rounded-md border border-[var(--border)] bg-[var(--bg-subtle)]">
                        <div className="flex items-center justify-between gap-2 border-b border-[var(--border)] px-3 py-2">
                          <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--muted)]">proposed_cleaning.py · read only</span>
                          <div className="flex items-center gap-2">
                            <button onClick={() => { void navigator.clipboard.writeText(inspectPlan.proposed_script || ""); setCopiedScriptKey("plan"); window.setTimeout(() => setCopiedScriptKey(null), 1200); }} className="inline-flex h-7 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-[11px] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><Copy size={12} />{copiedScriptKey === "plan" ? "Copied" : "Copy"}</button>
                            <button onClick={() => downloadFile("rowvault-cleaning-plan.py", inspectPlan.proposed_script || "", "text/x-python;charset=utf-8")} className="inline-flex h-7 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-[11px] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><Download size={12} />Download</button>
                          </div>
                        </div>
                        <div className="max-h-[420px] overflow-auto"><PythonCodePreview code={inspectPlan.proposed_script || ""} /></div>
                      </div>
                    )}
                    {isDemoMode && <p className="mt-2 text-[10px] leading-4 text-[var(--muted-2)]">The demo shows the same Pandas proposal, then previews the selected changes in-browser. No Python process starts while the API is offline.</p>}
                  </div>
                </section>
              )}

              {(selected || analysis) && <section aria-label="Dataset indicators" className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--border)] xl:grid-cols-4">
                {kpis.map((k) => <div key={k.label} className="bg-[var(--surface)] p-4">
                  <div className="flex items-center justify-between gap-3"><p className="label-xs">{k.label}</p><ToneDot tone={k.tone} /></div>
                  <p className="mt-3 font-mono-num text-[26px] font-semibold leading-none tracking-[-0.02em]"><KpiValue value={Number(k.value)} display={k.display} /></p>
                  <p className="mt-2 text-[12px] leading-5 text-[var(--muted)]">{k.note}</p>
                </div>)}
              </section>}

              {execBrief && analysis && !showLanding && (
                <section className="panel rounded-lg p-4 sm:p-5 border-l-2 border-l-[var(--accent)]">
                  <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 mb-3">
                        <p className="text-[13px] font-semibold tracking-[-0.01em]">Executive brief</p>
                        <span className="text-[10px] font-mono-num px-2 py-0.5 rounded border border-[var(--border)] text-[var(--muted)] bg-[var(--surface-2)]">auto</span>
                      </div>
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                        <div>
                          <p className="label-xs mb-1.5">Primary signal</p>
                          <p className="text-[13px] leading-6 text-[var(--text)]">{execBrief.signal}</p>
                        </div>
                        <div>
                          <p className="label-xs mb-1.5">Data quality & risk</p>
                          <p className="text-[13px] leading-6 text-[var(--text)]">{execBrief.risk}</p>
                        </div>
                        <div>
                          <p className="label-xs mb-1.5">Recommended next action</p>
                          <p className="text-[13px] leading-6 text-[var(--text)]">{execBrief.action}</p>
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button onClick={() => setExportPreviewOpen(true)} className="h-8 px-3 inline-flex items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] text-[12px] text-[var(--text)] hover:bg-[var(--surface-2)] transition-colors">
                        <BookmarkPlus size={14} />Preview report
                      </button>
                    </div>
                  </div>
                </section>
              )}

              {(!selected || showLanding) && (
                <section className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <div className="panel rounded-lg p-6 sm:p-7">
                    <p className="label-xs mb-3 text-[var(--accent)]">Local-first autonomous data analyst</p>
                    <h2 className="text-[30px] sm:text-[36px] font-semibold tracking-[-0.03em] leading-[1.08] max-w-xl">
                      Your data stays yours. <span className="text-[var(--muted)]">Every change stays visible.</span>
                    </h2>
                    <p className="mt-4 text-[14px] leading-7 text-[var(--muted)] max-w-xl">
                      RowVault analyzes sensitive datasets with Ollama on your machine by default. Inspect the proposed Python/Pandas plan and approve selected checks before transformations are applied. Automate cleaning and visualizations, then export structured reports to Obsidian. Choose Gemini only when cloud processing is acceptable.
                    </p>
                    <div className="mt-5 flex flex-wrap gap-2 text-[12px] text-[var(--muted)]">
                      {["Local Ollama by default", "Review before cleaning", "Auditable transformations", "Obsidian-ready reports"].map((t) => (
                        <span key={t} className="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-md border border-[var(--border)] bg-[var(--surface-2)]">
                          <span className="size-1.5 rounded-full bg-[var(--positive)]" />{t}
                        </span>
                      ))}
                    </div>

                    <div
                      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                      onDragLeave={() => setDragOver(false)}
                      onDrop={(e) => { e.preventDefault(); setDragOver(false); const f = e.dataTransfer.files?.[0]; if (f) void handleUpload(f); }}
                      className={cn("mt-6 rounded-lg border border-dashed p-6 transition-all min-h-[170px] flex flex-col items-center justify-center text-center relative overflow-hidden",
                        dragOver ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-[var(--border-strong)] bg-[var(--bg-subtle)] hover:border-[color:var(--accent)]")}>
                      <div className="absolute inset-x-0 top-0 h-px beam-line opacity-70" />
                      <div className="size-10 rounded-md border border-[var(--border)] bg-[var(--surface)] flex items-center justify-center text-[var(--muted)] mb-3"><Upload size={18} /></div>
                      <p className="text-[14px] font-medium">Drop a CSV or Excel file</p>
                      <p className="mt-1 text-[12px] text-[var(--muted)]">.csv, .xlsx, .xls · processed locally via your API</p>
                      <button onClick={() => fileRef.current?.click()} className="mt-4 h-8 px-3 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] text-[13px] hover:bg-[var(--surface-2)] transition-colors inline-flex items-center gap-2">
                        {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}Choose file
                      </button>
                    </div>

                    <div className="mt-6">
                      <div className="flex items-center justify-between mb-3">
                        <p className="label-xs">Sample datasets</p>
                        <span className="text-[11px] text-[var(--muted-2)] font-mono-num">{samples.length} ready</span>
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        {loadingSamples ? Array.from({length:3}).map((_,i)=><div key={i} className="h-28 rounded-md bg-[var(--surface-3)] border border-[var(--border)] animate-pulse" />) : samples.map((s) => (
                          <button key={s.id} onClick={() => void handleSelectSample(s)}
                            className="group text-left rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] hover:bg-[var(--surface-2)] hover:border-[var(--border-strong)] transition-colors p-3">
                            <div className="flex items-start justify-between gap-2">
                              <span className="text-[11px] font-mono-num text-[var(--muted)]">{s.rows}r · {s.columns}c</span>
                              <ArrowRight size={13} className="text-[var(--muted-2)] group-hover:text-[var(--accent)] transition-colors" />
                            </div>
                            <p className="mt-3 text-[13px] font-medium leading-4">{s.name}</p>
                            <p className="mt-1 text-[11px] text-[var(--muted)] line-clamp-2 min-h-[32px]">{s.domain} dataset</p>
                            <div className="mt-2 flex flex-wrap gap-1">
                              {(s.issues || []).slice(0, 2).map((iss: string) => <span key={iss} className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--surface-3)] text-[var(--muted)] border border-[var(--border)]">{iss}</span>)}
                            </div>
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="panel rounded-lg p-6 sm:p-7 flex flex-col">
                    <div className="flex items-start justify-between gap-3 mb-4">
                      <div>
                        <p className="label-xs mb-2">How RowVault works</p>
                        <h3 className="text-[18px] font-semibold tracking-[-0.01em]">From private dataset to trusted report</h3>
                      </div>
                      <span className="text-[11px] font-mono-num text-[var(--muted)] border border-[var(--border)] rounded px-2 py-1">local pipeline</span>
                    </div>

                    <div className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4">
                      <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-3">
                        {[
                          { icon: FileSpreadsheet, title: "Private CSV / Excel", sub: "your source stays yours" },
                          null,
                          { icon: Code2, title: "Script review gate", sub: "inspect every change first" },
                          null,
                          { icon: ShieldCheck, title: "Audited report", sub: "charts + Obsidian export" }
                        ].map((node, i) => node === null ? (
                          <div key={i} className="hidden sm:flex items-center justify-center">
                            <div className="h-px w-full min-w-[28px] bg-[var(--border-strong)] relative overflow-hidden">
                              <motion.div className="absolute inset-y-0 left-0 w-5 bg-[var(--accent)]" animate={{ x: [-20, 48] }} transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut", delay: i * 0.15 }} />
                            </div>
                          </div>
                        ) : (
                          <div key={i} className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-3">
                            <node.icon size={16} className="text-[var(--accent)]" />
                            <p className="mt-3 text-[12px] font-medium leading-4">{node.title}</p>
                            <p className="mt-1 text-[11px] text-[var(--muted)] leading-4">{node.sub}</p>
                          </div>
                        ))}
                      </div>
                      <div className="mt-4 grid grid-cols-3 gap-2">
                        {["Schema scan", "Review Python", "Approve & export"].map((step, i) => (
                          <div key={step} className="rounded border border-[var(--border)] bg-[var(--surface)] px-2.5 py-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono-num text-[10px] text-[var(--muted-2)]">0{i+1}</span>
                              <motion.span className="size-1.5 rounded-full bg-[var(--accent)]" animate={{ opacity: [0.25, 1, 0.25] }} transition={{ duration: 1.8, repeat: Infinity, delay: i * 0.35 }} />
                            </div>
                            <p className="mt-1.5 text-[11px] text-[var(--muted)]">{step}</p>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4">
                        <p className="label-xs mb-2">Privacy boundary</p>
                        <p className="text-[13px] font-medium">Ollama is the local-first default.</p>
                        <p className="mt-1 text-[12px] leading-5 text-[var(--muted)]">Model requests go to the engine you choose. Keep Ollama selected for on-device analysis; Gemini is an explicit cloud option.</p>
                      </div>
                      <div className="rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] p-4">
                        <p className="label-xs mb-2">Try the workflow</p>
                        <p className="text-[13px] font-medium">No API or customer file needed.</p>
                        <p className="mt-1 text-[12px] leading-5 text-[var(--muted)]">The synthetic demo previews schema review, script approval, charts, and report export without running Python.</p>
                        <button onClick={loadDemoDataset} className="mt-3 inline-flex h-8 items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 text-[12px] font-medium hover:border-[var(--accent)] hover:text-[var(--accent)]"><Database size={13} />Load synthetic demo</button>
                      </div>
                    </div>
                  </div>
                </section>
              )}

              {(view === "overview" || view === "grid") && (selected || analysis) && (
                <section className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <div className="panel rounded-lg p-4 min-w-0">
                    <div className="flex items-start justify-between gap-3 mb-4">
                      <div>
                        <p className="text-[13px] font-medium">{charts[0]?.title || "Trend"}</p>
                        <p className="text-[12px] text-[var(--muted)] mt-0.5">Aggregated from cleaned output.</p>
                      </div>
                      <span className="text-[11px] font-mono-num text-[var(--muted)]">{charts[0]?.points.length || 0} pts</span>
                    </div>
<div id="analysis-chart" className="h-[340px]">
                    {charts[0]?.points?.length ? (
                        <ResponsiveContainer width="100%" height="100%">
                          <AreaChart data={charts[0].points} margin={{ left: 4, right: 8, top: 8, bottom: 0 }}>
                            <defs>
                              <linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.28} />
                                <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
                              </linearGradient>
                            </defs>
                            <CartesianGrid stroke="var(--border)" strokeDasharray="4 4" vertical={false} />
                            <XAxis dataKey="label" tick={{ fill: "var(--muted-2)", fontSize: 11 }} axisLine={{ stroke: "var(--border)" }} tickLine={false} minTickGap={24} />
                            <YAxis tick={{ fill: "var(--muted-2)", fontSize: 11 }} axisLine={false} tickLine={false} width={52} tickFormatter={(v) => fmtNum(Number(v))} />
                            <Tooltip content={<TooltipBox />} cursor={{ stroke: "var(--border-strong)", strokeDasharray: "3 3" }} />
                            <Area type="monotone" dataKey="value" name="value" stroke="var(--accent)" strokeWidth={1.75} fill="url(#areaFill)" activeDot={{ r: 3, fill: "var(--accent)", stroke: "var(--surface)", strokeWidth: 2 }} />
                          </AreaChart>
                        </ResponsiveContainer>
                      ) : (
                        <div className="h-full rounded-md border border-dashed border-[var(--border)] flex items-center justify-center text-[12px] text-[var(--muted)]">Charts appear after you approve and run an analysis.</div>
                      )}
                    </div>
                  </div>

                  <div className="panel rounded-lg p-4 min-w-0">
                    <div className="flex items-start justify-between gap-3 mb-4">
                      <div>
                        <p className="text-[13px] font-medium">{charts[1]?.title || "Breakdown"}</p>
                        <p className="text-[12px] text-[var(--muted)] mt-0.5">Top categories by value.</p>
                      </div>
                      <span className="text-[11px] font-mono-num text-[var(--muted)]">{charts[1]?.points.length || 0} cats</span>
                    </div>
                    <div className="h-[340px]">
                      {charts[1]?.points?.length ? (
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={charts[1].points} layout="vertical" margin={{ left: 8, right: 12, top: 0, bottom: 0 }}>
                            <CartesianGrid stroke="var(--border)" strokeDasharray="4 4" horizontal={false} />
                            <XAxis type="number" tick={{ fill: "var(--muted-2)", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={(v) => fmtNum(Number(v))} />
                            <YAxis type="category" dataKey="label" tick={{ fill: "var(--muted-2)", fontSize: 11 }} axisLine={false} tickLine={false} width={96} />
                            <Tooltip content={<TooltipBox />} cursor={{ fill: "var(--grid)" }} />
                            <Bar dataKey="value" name="value" radius={[0, 4, 4, 0]} maxBarSize={28}>
                              {charts[1].points.map((_, i) => <Cell key={i} fill={i === 0 ? "var(--accent)" : `rgba(16,185,129,${0.55 - i * 0.04})`} />)}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      ) : (
                        <div className="h-full rounded-md border border-dashed border-[var(--border)] flex items-center justify-center text-[12px] text-[var(--muted)]">No breakdown available.</div>
                      )}
                    </div>
                  </div>
                </section>
              )}

              {(view === "overview" || view === "cleaning") && (selected || analysis) && !showLanding && (
                <section className="panel rounded-lg overflow-hidden">
                  <div className="px-4 py-3 border-b border-[var(--border)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div>
                      <p className="text-[13px] font-medium">{view === "cleaning" ? "Audit log" : "Cleaning diff"}</p>
                      <p className="text-[12px] text-[var(--muted)] mt-0.5">Before/after metrics and row-level audit trail.</p>
                    </div>
                    <div className="flex items-center gap-2">
                      {cleaning && <span className="text-[11px] font-mono-num text-[var(--muted)]">{cleaning.rows_preserved_pct}% rows preserved</span>}

            {(view === "overview" || view === "cleaning") && analysis?.executed_script && (
              <section className="border border-[var(--border)] rounded-lg bg-[var(--surface)] overflow-hidden">
                <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between gap-3">
                  <div>
                    <p className="label-xs mb-1">Reproducibility</p>
                    <p className="text-[13px] font-medium text-[var(--text)]">Executed Python script</p>
                    <p className="text-[11px] text-[var(--muted)] mt-0.5">Exact pandas code used for the cleaning run.</p>
                  </div>
                  <button onClick={() => setShowExecScript((v)=>!v)} className="h-8 px-3 rounded-md border border-[var(--border)] bg-[var(--surface-2)] text-[11px] text-[var(--text)] hover:border-[var(--border-strong)] inline-flex items-center gap-1.5"><Code2 size={13}/>{showExecScript?"Hide Python Script":"View Python Script"}</button>
                </div>
                {showExecScript && (
                  <div className="bg-[#0B1220]">
                    <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-white/10">
                      <span className="text-[10px] font-mono uppercase tracking-[0.06em] text-slate-400">executed_cleaning.py</span>
                      <div className="flex items-center gap-2">
                        <button onClick={() => { void navigator.clipboard.writeText(analysis.executed_script || ""); setCopiedScriptKey("exec"); setTimeout(()=>setCopiedScriptKey(null),1200); }}
                          className="h-7 px-2 rounded border border-white/10 text-[11px] text-slate-300 hover:text-white hover:bg-white/5 inline-flex items-center gap-1.5"><Copy size={12} />{copiedScriptKey==="exec"?"Copied":"Copy"}</button>
                        <button onClick={() => { const blob = new Blob([analysis.executed_script || ""], {type:"text/x-python"}); const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download="rowvault_executed_cleaning.py"; a.click(); URL.revokeObjectURL(a.href); }}
                          className="h-7 px-2 rounded border border-white/10 text-[11px] text-slate-300 hover:text-white hover:bg-white/5 inline-flex items-center gap-1.5"><Download size={12} />Download .py</button>
                      </div>
                    </div>
                    <pre className="p-3 overflow-x-auto text-[11px] leading-5 font-mono text-slate-200"><code>{analysis.executed_script}</code></pre>
                  </div>
                )}
              </section>
            )}
            {view === "cleaning" && (
                        <div className="relative">
                          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" />
                          <input value={auditFilter} onChange={(e) => setAuditFilter(e.target.value)} placeholder="Filter audit entries" className="h-8 w-[220px] max-w-full rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] pl-8 pr-2 text-[12px] placeholder:text-[var(--muted-2)] outline-none focus:border-[var(--border-strong)]" />
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-1 lg:grid-cols-3 divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
                    <div className="p-4">
                      <p className="label-xs mb-3">Metrics</p>
                      <table className="w-full text-[12px]">
                        <tbody>
                          {[
                            ["Rows before", cleaning ? cleaning.rows_before.toLocaleString() : "—"],
                            ["Rows after", cleaning ? cleaning.rows_after.toLocaleString() : "—"],
                            ["Rows removed", cleaning ? (cleaning.rows_before - cleaning.rows_after).toLocaleString() : "—"],
                            ["Completeness before", cleaning ? `${cleaning.completeness_before_pct.toFixed(2)}%` : "—"],
                            ["Completeness after", cleaning ? `${cleaning.completeness_after_pct.toFixed(2)}%` : "—"],
                            ["Audit actions", cleaning ? cleaning.audit_entry_count.toLocaleString() : "—"],
                          ].map(([k, v]) => (
                            <tr key={String(k)} className="border-b border-[var(--border)] last:border-0">
                              <td className="py-2 pr-3 text-[var(--muted)]">{k}</td>
                              <td className="py-2 text-right font-mono-num">{v}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="p-4">
                      <p className="label-xs mb-3">Top modified columns</p>
                      <div className="space-y-2">
                        {(cleaning?.top_changed_columns?.length ? cleaning.top_changed_columns : []).slice(0, 8).map((c) => {
                          const max = cleaning?.top_changed_columns?.[0]?.changes || 1;
                          return (
                            <div key={c.column} className="flex items-center gap-3">
                              <span className="text-[12px] font-mono-num text-[var(--muted)] w-28 truncate" title={c.column}>{c.column}</span>
                              <div className="flex-1 h-1.5 rounded-full bg-[var(--surface-3)] overflow-hidden">
                                <div className="h-full bg-[var(--accent)] rounded-full" style={{ width: `${Math.max(4, (c.changes / max) * 100)}%` }} />
                              </div>
                              <span className="text-[11px] font-mono-num text-[var(--muted)] w-8 text-right">{c.changes}</span>
                            </div>
                          );
                        })}
                        {!cleaning?.top_changed_columns?.length && <p className="text-[12px] text-[var(--muted)]">No column changes recorded yet.</p>}
                      </div>
                    </div>
                    <div className="p-4">
                      <div className="flex items-center justify-between mb-3">
                        <p className="label-xs">Audit preview</p>
                        <button onClick={() => setShowAudit((v) => !v)} className="text-[11px] text-[var(--muted)] hover:text-[var(--text)] inline-flex items-center gap-1">
                          {showAudit ? "Collapse" : "Expand"} <ChevronDown size={12} className={cn("transition-transform", showAudit && "rotate-180")} />
                        </button>
                      </div>
                      <div className={cn("space-y-0 overflow-auto scroll-thin", showAudit ? "max-h-56" : "max-h-40")}>
                        {(filteredAudit.length ? filteredAudit : auditEntries).slice(0, showAudit ? 30 : 8).map((r, i) => (
                          <div key={i} className="flex items-start justify-between gap-3 py-1.5 border-b border-[var(--border)] last:border-0 text-[11px]">
                            <span className="font-mono-num text-[var(--muted)] truncate max-w-[45%]">{String(r.column || "row")}</span>
                            <span className="text-[var(--text)] text-right leading-4">{String(r.action || r.audit_flag || "updated")}</span>
                          </div>
                        ))}
                        {!auditEntries.length && <p className="text-[12px] text-[var(--muted)]">Approve a cleaning plan to create a row-by-row audit trail.</p>}
                      </div>
                    </div>
                  </div>
                  {view === "cleaning" && (
                    <div className="border-t border-[var(--border)]">
                      <div className="overflow-auto scroll-thin max-h-[420px]">
                        <table className="w-full text-[12px] min-w-[860px]">
                          <thead className="bg-[var(--surface-2)] sticky top-0 z-10">
                            <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                              <th className="py-2 px-4 font-medium">Column</th>
                              <th className="py-2 px-4 font-medium">Action</th>
                              <th className="py-2 px-4 font-medium">Rows affected</th>
                              <th className="py-2 px-4 font-medium">Before</th>
                              <th className="py-2 px-4 font-medium">After</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(filteredAudit.length ? filteredAudit : []).slice(0, 200).map((r, i) => (
                              <tr key={i} className="border-b border-[var(--border)] last:border-0 hover:bg-[rgba(127,127,127,0.03)] align-top">
                                <td className="py-2 px-4 font-mono-num text-[var(--text)]">{String(r.column || "—")}</td>
                                <td className="py-2 px-4 text-[var(--muted)]">{String(r.action || r.audit_flag || "—")}</td>
                                <td className="py-2 px-4 font-mono-num text-[var(--muted)]">{String(r.rows_affected ?? r.count ?? r.row_index ?? "1")}</td>
                                <td className="py-2 px-4 font-mono-num text-[var(--muted)] truncate max-w-[220px]">{String(r.original_value ?? r.before ?? "—")}</td>
                                <td className="py-2 px-4 font-mono-num text-[var(--text)] truncate max-w-[220px]">{String(r.new_value ?? r.after ?? "—")}</td>
                              </tr>
                            ))}
                            {!filteredAudit.length && (
                              <tr><td colSpan={5} className="py-8 px-4 text-center text-[var(--muted)]">No audit entries match the current filter.</td></tr>
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </section>
              )}

              {(view === "overview" || view === "anomalies") && (selected || analysis) && (
                <section className="panel rounded-lg overflow-hidden">
                  <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between gap-3">
                    <div>
                      <p className="text-[13px] font-medium">Anomalies</p>
                      <p className="text-[12px] text-[var(--muted)] mt-0.5">Records flagged by the pipeline for review.</p>
                    </div>
                    <span className={cn("text-[11px] font-mono-num px-2 py-1 rounded border", anomalies.length > 0 ? "text-[var(--warning)] bg-[var(--warning-soft)] border-[rgba(180,83,9,0.2)]" : "text-[var(--muted)] bg-[var(--surface-2)] border-[var(--border)]")}>
                      {anomalies.length} flagged
                    </span>
                  </div>
                  <div className="overflow-auto scroll-thin max-h-[320px]">
                    <table className="w-full text-[12px] min-w-[640px]">
                      <thead className="bg-[var(--surface-2)] sticky top-0 z-10">
                        <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                          <th className="py-2 px-4 font-medium w-[160px]">Type</th>
                          <th className="py-2 px-4 font-medium w-[100px]">Row</th>
                          <th className="py-2 px-4 font-medium">Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(anomalies.length ? anomalies : [{ type: "status", message: analysis ? "No anomalies flagged by the current rules." : "Load a dataset, review the proposed Python script, and approve an analysis to surface anomalies." }]).slice(0, 20).map((a, i) => {
                          const sev = String(a.severity || a.level || "").toLowerCase();
                          const tone = sev === "high" || sev === "critical" ? "bad" : sev === "medium" ? "warn" : "neutral";
                          return (
                            <tr key={i} className="border-b border-[var(--border)] last:border-0 align-top hover:bg-[rgba(127,127,127,0.03)]">
                              <td className="py-2.5 px-4">
                                <span className="inline-flex items-center gap-2 text-[12px]">
                                  <ToneDot tone={tone as "neutral" | "good" | "warn" | "bad"} />
                                  <span className="font-mono-num text-[var(--text)]">{String(a.type || a.kind || "signal")}</span>
                                </span>
                              </td>
                              <td className="py-2.5 px-4 font-mono-num text-[var(--muted)]">{String(a.row_index ?? a.row ?? a.index ?? "—")}</td>
                              <td className="py-2.5 px-4 text-[var(--muted)] leading-5">{String(a.message || a.reason || a.description || JSON.stringify(a)).slice(0, 220)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {(view === "overview" || view === "grid") && (selected || analysis) && (
                <section className="panel rounded-lg overflow-hidden min-w-0">
                  <div className="px-4 py-3 border-b border-[var(--border)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div>
                      <p className="text-[13px] font-medium">Data grid</p>
                      <p className="text-[12px] text-[var(--muted)] mt-0.5">
                        {analysis ? "Cleaned output" : "Source preview"} · <span className="font-mono-num">{filteredRows.length.toLocaleString()}</span> rows
                        {changedCols.size > 0 && <span> · <span className="font-mono-num">{changedCols.size}</span> cleaned columns marked</span>}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <div className="relative">
                        <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-2)]" />
                        <input value={gridQuery} onChange={(e) => setGridQuery(e.target.value)} placeholder="Filter rows"
                          className="h-8 w-[220px] max-w-full rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] pl-8 pr-2 text-[12px] placeholder:text-[var(--muted-2)] outline-none focus:border-[var(--border-strong)]" />
                      </div>
                    </div>
                  </div>
                  <div className="overflow-auto scroll-thin max-h-[460px]">
                    <table className="w-full text-[12px] min-w-[760px] border-collapse">
                      <thead className="bg-[var(--surface-2)] sticky top-0 z-10">
                        <tr className="text-left border-b border-[var(--border)]">
                          <th className="py-2 px-3 font-medium text-[var(--muted-2)] w-[56px] font-mono-num">#</th>
                          {columns.map((col) => {
                            const changed = changedCols.has(col);
                            const activeSort = sortKey === col;
                            return (
                              <th key={col} className="py-2 px-3 font-medium text-[var(--muted)] whitespace-nowrap">
                                <button onClick={() => { if (sortKey === col) setSortDir((d) => d === "asc" ? "desc" : "asc"); else { setSortKey(col); setSortDir("desc"); } }}
                                  className="inline-flex items-center gap-1.5 hover:text-[var(--text)]">
                                  <span className={cn(changed && "text-[var(--text)]")}>{col}</span>
                                  {changed && <span className="size-1.5 rounded-full bg-[var(--positive)]" title="Modified by cleaning" />}
                                  <span className={cn("text-[10px] font-mono-num", activeSort ? "text-[var(--accent)]" : "text-[var(--muted-2)]")}>
                                    {activeSort ? (sortDir === "asc" ? "↑" : "↓") : "↕"}
                                  </span>
                                </button>
                              </th>
                            );
                          })}
                        </tr>
                      </thead>
                      <tbody className="font-mono-num">
                        {pageRows.length ? pageRows.map((row, i) => {
                          const rowIndex = (safePage - 1) * pageSize + i + 1;
                          return (
                            <tr key={i} className="border-b border-[var(--border)] last:border-0 hover:bg-[rgba(127,127,127,0.04)]">
                              <td className="py-[7px] px-3 text-[var(--muted-2)]">{rowIndex}</td>
                              {columns.map((col) => {
                                const v = row[col];
                                const nullish = isNullish(v);
                                const changed = changedCols.has(col) && !!analysis;
                                return (
                                  <td key={col} className={cn("py-[7px] px-3 whitespace-nowrap max-w-[280px] truncate", nullish ? "text-[var(--muted-2)] italic" : "text-[var(--text)]", changed && !nullish && "bg-[rgba(16,185,129,0.05)]")}
                                    title={nullish ? "NULL" : String(v)}>
                                    {cellText(v)}
                                  </td>
                                );
                              })}
                            </tr>
                          );
                        }) : (
                          <tr><td colSpan={Math.max(2, columns.length + 1)} className="py-10 text-center text-[13px] text-[var(--muted)]">{rows.length ? "No rows match this filter. Try a broader search." : "No preview yet. Load a dataset to inspect its rows and columns."}</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  <div className="px-4 py-2.5 border-t border-[var(--border)] flex items-center justify-between gap-3 text-[12px] text-[var(--muted)]">
                    <span>Page <span className="font-mono-num text-[var(--text)]">{safePage}</span> of <span className="font-mono-num">{totalPages}</span></span>
                    <div className="flex items-center gap-1.5">
                      <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="h-7 px-2.5 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-2)] disabled:opacity-40 disabled:cursor-not-allowed">Previous</button>
                      <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="h-7 px-2.5 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-2)] disabled:opacity-40 disabled:cursor-not-allowed">Next</button>
                    </div>
                  </div>
                </section>
              )}
            </main>

            <aside className="w-full xl:w-[400px] shrink-0 border-t xl:border-t-0 xl:border-l border-[var(--border)] bg-[var(--bg-subtle)] xl:sticky xl:top-14 xl:h-[calc(100vh-3.5rem)] flex flex-col min-h-[420px] xl:min-h-0">
              <div className="min-h-12 px-3 py-2 border-b border-[var(--border)] flex items-center justify-between gap-3 shrink-0">
                <div role="tablist" aria-label="Workspace panels" className="flex items-center gap-1">
                  <button role="tab" aria-selected={rightPanel === "inspector"} onClick={() => setRightPanel("inspector")} className={cn("h-8 rounded-md px-2.5 text-[11px] font-medium transition-colors", rightPanel === "inspector" ? "bg-[var(--surface-2)] text-[var(--text)]" : "text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--text)]")}>Inspector</button>
                  <button role="tab" aria-selected={rightPanel === "analyst"} onClick={() => setRightPanel("analyst")} className={cn("h-8 rounded-md px-2.5 text-[11px] font-medium transition-colors", rightPanel === "analyst" ? "bg-[var(--surface-2)] text-[var(--text)]" : "text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--text)]")}>Analyst</button>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <span className="hidden sm:inline text-[10px] text-[var(--muted)]">{isDemoMode ? "Synthetic data" : backendOk ? "Local API" : "API offline"}</span>
                  {rightPanel === "analyst" && <button onClick={() => void copySummary()} aria-label="Copy latest analyst response" className="h-7 px-2 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--muted)] hover:text-[var(--text)] inline-flex items-center gap-1.5">
                    {copied ? <Check size={12} /> : <Copy size={12} />}{copied ? "Copied" : "Copy last"}
                  </button>}
                </div>
              </div>

              {rightPanel === "inspector" ? <WorkspaceInspector tab={inspectorTab} onTabChange={setInspectorTab} dataset={selected} rows={rows} columns={columns} analysis={analysis} kpis={kpis} chartPoints={charts[0]?.points || []} isDemoMode={isDemoMode} backendOk={backendOk} reportMarkdown={reportMarkdown} onLoadDemo={loadDemoDataset} onStartAnalysis={() => { if (inspectPlan) { setShowPlanScript(true); setPlanScriptViewed(true); document.getElementById("script-review")?.scrollIntoView({ behavior: "smooth", block: "center" }); } else { void runInspect(); } }} onPreviewReport={() => setExportPreviewOpen(true)} onExportReport={() => void saveBriefToObsidian()} onDownloadCsv={downloadCsv} onDownloadPng={downloadChartPng} /> : (
              <>
              <div className="flex-1 min-h-0 overflow-y-auto scroll-thin p-4 flex flex-col gap-4">
                <div className="flex flex-wrap gap-1.5">
                  {PROMPTS.map((pmt) => (
                    <button key={pmt} onClick={() => void sendChat(pmt)} disabled={!selected || chatBusy || voiceBusy}
                      className="text-[12px] px-2.5 py-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors text-left leading-4">
                      {pmt}
                    </button>
                  ))}
                </div>

                <div className="space-y-3">
                  {messages.map((m) => (
                    <div key={m.id} className={cn("text-[13px] leading-6", m.role === "user" ? "ml-6" : "")}>
                      <div className="flex items-center gap-2 mb-1.5">
                        <span className={cn("text-[10px] font-medium uppercase tracking-[0.04em]", m.role === "user" ? "text-[var(--muted)]" : "text-[var(--accent)]")}>
                          {m.role === "user" ? (m.source === "voice" ? "You (voice)" : "You") : "Analyst"}
                        </span>
                        <div className="h-px flex-1 bg-[var(--border)]" />
                      </div>
                      <div className={cn(
                        "whitespace-pre-wrap",
                        m.role === "user"
                          ? "rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-[var(--text)]"
                          : "text-[var(--text)]"
                      )}>
                        {m.content}
                      </div>
                                            {m.role === "assistant" && m.id !== "m0" && (
                        <div className="mt-2 space-y-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <button onClick={() => void saveMessageToObsidian(m)} disabled={obsidianBusyId === m.id || (!isDemoMode && backendOk !== true)}
                              className="h-7 px-2 inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)] disabled:opacity-50 transition-colors">
                              {obsidianBusyId === m.id ? <Loader2 size={12} className="animate-spin" /> : <BookmarkPlus size={12} />}
                              {isDemoMode ? "Download .md" : "Send to Obsidian"}
                            </button>
                            {m.executedScript && (
                              <button onClick={() => setExpandedScriptId((v) => v === m.id ? null : m.id)}
                                className="h-7 px-2 inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors">
                                <Code2 size={12} /> {expandedScriptId === m.id ? "Hide Python Script" : "View Python Script"}
                              </button>
                            )}
                            {m.obsidianPath && (
                              <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--positive)] bg-[var(--positive-soft)] border border-[rgba(16,185,129,0.18)] px-2 py-1 rounded-md font-mono-num">
                                <Check size={11} />{isDemoMode ? "Downloaded as Markdown" : "Saved to Obsidian"}
                              </span>
                            )}
                          </div>
                          {expandedScriptId === m.id && m.executedScript && (
                            <div className="overflow-hidden rounded-md border border-[var(--border)] bg-[var(--bg-subtle)]">
                              <div className="flex items-center justify-between gap-2 border-b border-[var(--border)] px-3 py-2">
                                <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--muted)]">approved_analysis.py · executed</span>
                                <div className="flex items-center gap-2">
                                  <button onClick={() => { void navigator.clipboard.writeText(m.executedScript || ""); setCopiedScriptKey(m.id); window.setTimeout(() => setCopiedScriptKey(null), 1200); }} className="inline-flex h-7 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-[11px] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><Copy size={12} />{copiedScriptKey === m.id ? "Copied" : "Copy"}</button>
                                  <button onClick={() => downloadFile("rowvault-approved-script.py", m.executedScript || "", "text/x-python;charset=utf-8")} className="inline-flex h-7 items-center gap-1.5 rounded border border-[var(--border)] px-2 text-[11px] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><Download size={12} />Download</button>
                                </div>
                              </div>
                              <PythonCodePreview code={m.executedScript} />
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                  {(chatBusy || voiceBusy) && (
                    <div className="text-[13px]">
                      <div className="flex items-center gap-2 mb-1.5">
                        <span className="text-[10px] font-medium uppercase tracking-[0.04em] text-[var(--accent)]">Analyst</span>
                        <div className="h-px flex-1 bg-[var(--border)]" />
                      </div>
                      <div className="text-[var(--muted)] inline-flex items-center gap-2"><Loader2 size={13} className="animate-spin" />{voiceStatus || "Running query..."}</div>
                    </div>
                  )}
                  <div ref={chatEndRef} />
                </div>
              </div>

              <div className="p-3 border-t border-[var(--border)] bg-[var(--bg-subtle)] shrink-0">
                {micError && <div className="mb-2 rounded-md border border-[rgba(220,38,38,0.25)] bg-[var(--negative-soft)] px-2.5 py-2 text-[11px] text-[var(--negative)]">{micError}</div>}
                {recording && (
                  <div className="mb-2 flex items-center justify-between gap-2 rounded-md border border-[rgba(220,38,38,0.25)] bg-[rgba(220,38,38,0.06)] px-2.5 py-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="relative flex size-2.5">
                        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-500 opacity-75" />
                        <span className="relative inline-flex rounded-full size-2.5 bg-red-500" />
                      </span>
                      <span className="text-[12px] text-[var(--text)]">Recording</span>
                      <span className="font-mono-num text-[11px] text-[var(--muted)]">{formatRecordTime(recordSeconds)}</span>
                      <span className="hidden sm:inline-flex items-end gap-0.5 ml-1 h-3" aria-hidden="true">
                        {[3,6,4,7,5,8,4].map((h,i)=>(<span key={i} className="w-0.5 bg-red-400/80 rounded-full" style={{height:`${h+4}px`}} />))}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button onClick={cancelRecording} className="h-7 px-2 inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--muted)] hover:text-[var(--text)]"><X size={12} />Cancel</button>
                      <button onClick={() => { const rec = mediaRecorderRef.current; if (rec && rec.state !== "inactive") { setVoiceStatus("Transcribing voice..."); rec.stop(); } }} className="h-7 px-2 inline-flex items-center gap-1 rounded-md bg-[#18181b] text-white dark:bg-[#f4f4f5] dark:text-[#09090b] text-[11px] font-medium"><Check size={12} />Send</button>
                    </div>
                  </div>
                )}
                {voiceStatus && !recording && <div className="mb-2 text-[11px] text-[var(--muted)] inline-flex items-center gap-2"><Loader2 size={12} className="animate-spin" />{voiceStatus}</div>}
                <div className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] focus-within:border-[var(--accent)] focus-within:ring-1 focus-within:ring-[var(--ring)] transition-colors">
                  <textarea
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) { e.preventDefault(); void sendChat(chatInput); } }}
                    rows={3}
                    placeholder={selected ? "Ask RowVault to explain a trend, anomaly, or cleaning decision..." : "Load a dataset to start an analysis..."}
                    className="w-full resize-none bg-transparent px-3 pt-2.5 pb-2 text-[13px] leading-5 outline-none focus:outline-none focus:ring-0 placeholder:text-[var(--muted-2)]"
                  />
                  <div className="flex items-center justify-between px-2 pb-2">
                    <div className="flex items-center gap-1.5">
                      <button onClick={() => fileRef.current?.click()} className="size-7 inline-flex items-center justify-center rounded text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--surface-2)]" aria-label="Attach file" title="Attach file">
                        <Paperclip size={14} />
                      </button>
                      <button onClick={() => { if (recording) { cancelRecording(); } else { void startRecording(); } }} disabled={chatBusy || voiceBusy}
                        className={cn("size-7 inline-flex items-center justify-center rounded transition-colors disabled:opacity-50", recording ? "text-red-500 bg-red-500/10 hover:bg-red-500/15" : "text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--surface-2)]")}
                        aria-label={recording ? "Stop recording" : "Voice command"} title={recording ? "Stop recording" : "Voice command (AZ/EN)"}>
                        {recording ? <Square size={13} /> : <Mic size={14} />}
                      </button>
                      <span className="text-[10px] text-[var(--muted-2)] hidden sm:inline">Enter to send · Mic for voice</span>
                    </div>
                    <button onClick={() => void sendChat(chatInput)} disabled={!chatInput.trim() || !selected || chatBusy || isRecording || voiceBusy}
                      className="h-7 px-2.5 inline-flex items-center gap-1.5 rounded-md bg-[#18181b] text-white dark:bg-[#f4f4f5] dark:text-[#09090b] text-[11px] font-medium hover:opacity-90 disabled:bg-[var(--surface-3)] disabled:text-[var(--muted-2)] disabled:border disabled:border-[var(--border)] disabled:opacity-100 disabled:cursor-not-allowed transition-colors">
                      Send
                    </button>
                  </div>
                </div>
                <p className="mt-2 text-[10px] text-[var(--muted-2)] leading-4">Chat uses structured, non-executable queries. Review and approve a cleaning plan before transformations are applied. Verify numbers before sharing.</p>
              </div>
              </>
              )}
            </aside>
          </div>
        </div>
      </div>
      <RowVaultIntro open={introVisible} onSkip={dismissIntro} />
      <CommandPalette open={commandOpen} actions={paletteActions} onClose={() => setCommandOpen(false)} />
      <MarkdownReportDialog
        open={exportPreviewOpen}
        title={`RowVault report — ${selected?.file_name || "dataset"}`}
        markdown={reportMarkdown}
        exportLabel={isDemoMode || backendOk !== true ? "Download Markdown" : "Save to Obsidian"}
        exportDisabled={!analysis}
        onClose={() => setExportPreviewOpen(false)}
        onExport={() => { void saveBriefToObsidian().finally(() => setExportPreviewOpen(false)); }}
      />
    </div>
  );
}
