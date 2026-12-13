"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { AnimatePresence, motion, useSpring, useTransform } from "framer-motion";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis } from "recharts";
import { ArrowDownToLine, ArrowRight, Check, Copy, FileSpreadsheet, ShieldCheck, X } from "lucide-react";

const spring = { type: "spring" as const, stiffness: 280, damping: 28 };
const ease = [0.22, 1, 0.36, 1] as const;
const rawRows = [
  { date: "2026/01/23", region: "baku ", revenue: "$1,420 usd", units: "14" },
  { date: "2026-01-24", region: "Tbilisi", revenue: "$860", units: "9" },
  { date: "Jan 25, 2026", region: "Baku", revenue: "1,180 USD", units: "12" },
  { date: "2026/01/26", region: "baku", revenue: "$940 usd", units: "10" },
];
const cleanRows = [
  { date: "2026-01-23", region: "Baku", revenue: "$1,420", units: "14" },
  { date: "2026-01-24", region: "Tbilisi", revenue: "$860", units: "9" },
  { date: "2026-01-25", region: "Baku", revenue: "$1,180", units: "12" },
  { date: "2026-01-26", region: "Baku", revenue: "$940", units: "10" },
];
const chartData = [
  { day: "Jan 20", value: 640 }, { day: "Jan 21", value: 710 }, { day: "Jan 22", value: 680 },
  { day: "Jan 23", value: 1420 }, { day: "Jan 24", value: 860 }, { day: "Jan 25", value: 1180 },
  { day: "Jan 26", value: 940 },
];
const quickstarts = {
  windows: "git clone https://github.com/ElcanManafli/data-analyst-agent.git\ncd data-analyst-agent\nstart.bat",
  mac: "git clone https://github.com/ElcanManafli/data-analyst-agent.git\ncd data-analyst-agent\nchmod +x start.sh && ./start.sh",
};

type AuditMode = "auto" | "before" | "after" | "json";

function IntroOverlay({ onSkip }: { onSkip: () => void }) {
  return (
    <motion.div className="fixed inset-0 z-[100] flex items-center justify-center bg-[var(--bg)]" initial={{ opacity: 1 }} animate={{ opacity: 1 }} exit={{ opacity: 0, y: -12 }} transition={{ duration: 0.36, ease }}>
      <div className="intro-grid absolute inset-0" aria-hidden="true" />
      <button type="button" onClick={onSkip} className="absolute right-5 top-5 z-10 min-h-11 rounded-md px-4 text-sm text-[var(--muted)] transition hover:bg-[var(--surface-2)] hover:text-[var(--text)]">Skip intro</button>
      <div className="relative flex flex-col items-center">
        <motion.svg aria-hidden="true" className="size-14 text-[var(--text)]" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
          <motion.rect x="4.75" y="4.75" width="22.5" height="22.5" rx="2.25" stroke="currentColor" strokeWidth="1.75" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.24, ease, delay: 0.23 }} />
          {[12, 16, 20].map((y, index) => <motion.path key={y} d={`M10 ${y}h12`} stroke="currentColor" strokeWidth="1.75" strokeLinecap="square" initial={{ scaleX: 0, opacity: 0 }} animate={{ scaleX: 1, opacity: 1 }} style={{ transformOrigin: "center" }} transition={{ ...spring, delay: 0.34 + index * 0.08 }} />)}
        </motion.svg>
        <motion.p className="mt-6 font-mono text-xs tracking-[0.15em] text-[var(--muted)] sm:text-sm" initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3, ease, delay: 0.68 }}>ROWVAULT LOCAL ENGINE READY</motion.p>
      </div>
    </motion.div>
  );
}

function HealthTicker({ value }: { value: number }) {
  const counter = useSpring(68, { stiffness: 280, damping: 28 });
  const display = useTransform(counter, (current) => `${current.toFixed(1)}%`);
  useEffect(() => { counter.set(value); }, [counter, value]);
  return <motion.span>{display}</motion.span>;
}

function AuditWindow() {
  const [mode, setMode] = useState<AuditMode>("auto");
  const [autoPhase, setAutoPhase] = useState(0);
  const phase = mode === "before" ? 0 : mode === "after" || mode === "json" ? 2 : autoPhase;
  const isAuditing = phase === 1;
  const showJson = mode === "json";
  const rows = phase === 0 || isAuditing ? rawRows : cleanRows;

  useEffect(() => {
    if (mode !== "auto") return;
    const timer = window.setInterval(() => setAutoPhase((current) => (current + 1) % 3), 2600);
    return () => window.clearInterval(timer);
  }, [mode]);

  const controls: { id: AuditMode; label: string }[] = [
    { id: "before", label: "Before" }, { id: "after", label: "After" }, { id: "json", label: "Raw JSON" },
  ];

  return (
    <motion.section aria-label="Interactive non-destructive audit preview" className="audit-window relative mx-auto w-full max-w-5xl overflow-hidden rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] text-left shadow-[0_28px_80px_-50px_rgba(9,9,11,.24)]" initial={{ opacity: 0, y: 22 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: 0.18 }}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-3"><span className="flex size-8 items-center justify-center rounded-md bg-[var(--surface-2)]"><FileSpreadsheet size={15} /></span><div className="min-w-0"><p className="truncate text-xs font-semibold sm:text-sm">retail_orders.csv</p><p className="text-[11px] text-[var(--muted)]">Local audit · source preserved</p></div></div>
        <div className="flex rounded-full border border-[var(--border)] bg-[var(--bg)] p-0.5" role="group" aria-label="Audit preview mode">
          {controls.map(({ id, label }) => <button key={id} type="button" onClick={() => setMode(id)} aria-pressed={mode === id} className={`min-h-8 rounded-full px-2 text-[11px] transition sm:px-3 ${mode === id ? "bg-[var(--primary)] font-medium text-on-primary" : "text-[var(--muted)] hover:text-[var(--text)]"}`}>{label}</button>)}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-subtle)] px-4 py-3 sm:px-5">
        <div className="flex items-center gap-2"><span className={`size-1.5 rounded-full ${phase === 0 ? "bg-[var(--anomaly-amber)]" : "bg-[var(--verified)]"}`} /><p className="text-xs font-medium">{phase === 0 ? "Raw input" : isAuditing ? "Auditing rows…" : "Insights ready"}</p></div>
        <div className="flex items-center gap-4 font-mono text-[11px] text-[var(--muted)]"><span>Health: <strong className="font-medium text-[var(--text)]"><HealthTicker value={phase === 0 ? 68 : isAuditing ? 84 : 99.4} /></strong></span><span className="hidden sm:inline">1,204 rows · 4 columns</span></div>
      </div>

      <div className="relative min-h-[220px] sm:min-h-[252px]">
        {showJson ? (
          <motion.pre key="json" className="h-[252px] overflow-auto p-4 font-mono text-xs leading-6 text-[var(--muted)] sm:p-5" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.3, ease }}><code>{JSON.stringify({ order_date: "2026/01/23", region: "baku ", revenue: "$1,420 usd", units: 14 }, null, 2)}</code></motion.pre>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[620px] border-collapse font-mono text-[11px] sm:text-xs">
              <thead><tr className="text-left text-[var(--muted-2)]">{["order_date", "region", "revenue", "units"].map((heading) => <th key={heading} className="border-b border-[var(--border)] px-4 py-3 font-medium sm:px-5">{heading}</th>)}</tr></thead>
              <tbody>{rows.map((row, index) => <motion.tr key={`${phase}-${index}`} className="border-b border-[var(--border)]/70 last:border-0" initial={{ opacity: 0, x: -4 }} animate={{ opacity: 1, x: 0 }} transition={{ ...spring, delay: index * 0.045 }}><td className="px-4 py-3.5 text-[var(--text)] sm:px-5">{row.date}</td><td className={`px-4 py-3.5 ${phase === 0 && index === 0 ? "text-[var(--anomaly-amber)]" : "text-[var(--text)]"}`}>{row.region}</td><td className={`px-4 py-3.5 ${phase === 0 && index === 0 ? "text-[var(--anomaly-amber)]" : "text-[var(--text)]"}`}>{row.revenue}</td><td className="px-4 py-3.5 text-[var(--muted)]">{row.units}</td></motion.tr>)}</tbody>
            </table>
          </div>
        )}
        <AnimatePresence>{isAuditing && <motion.div aria-hidden="true" className="pointer-events-none absolute inset-x-0 h-px bg-[var(--text)]/70 shadow-[0_0_14px_var(--text)]" initial={{ top: 0, opacity: 0 }} animate={{ top: "100%", opacity: [0, 1, 1, 0] }} exit={{ opacity: 0 }} transition={{ duration: 1.35, ease }} />}</AnimatePresence>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] px-4 py-3 sm:px-5">
        <AnimatePresence mode="wait">
          {phase === 0 ? <motion.p key="source" className="font-mono text-[10px] text-[var(--muted)] sm:text-[11px]" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>Original file remains untouched</motion.p> : <motion.div key="ready" className="flex flex-wrap items-center gap-3" initial={{ opacity: 0, y: 3 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.25, ease }}><span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[var(--verified)] sm:text-[11px]"><Check size={13} />0 rows dropped · 4 formats standardized</span>{!isAuditing && <span className="inline-flex items-center gap-1.5 rounded-sm bg-[var(--anomaly-amber-soft)] px-2 py-1 font-mono text-[10px] text-[var(--anomaly-amber)]">Jan 23 · z = 2.95</span>}</motion.div>}
        </AnimatePresence>
        <div className="h-9 w-28 sm:w-36" aria-label="Revenue anomaly sparkline">
          <ResponsiveContainer width="100%" height="100%"><AreaChart data={chartData} margin={{ top: 3, right: 0, bottom: 0, left: 0 }}><defs><linearGradient id="audit-spark-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="var(--text)" stopOpacity={0.16} /><stop offset="100%" stopColor="var(--text)" stopOpacity={0} /></linearGradient></defs><XAxis dataKey="day" hide /><Tooltip content={() => null} /><Area type="monotone" dataKey="value" stroke="var(--text)" strokeWidth={1.5} fill="url(#audit-spark-fill)" isAnimationActive={phase === 2} animationDuration={900} /></AreaChart></ResponsiveContainer>
        </div>
      </div>
    </motion.section>
  );
}

function EarlyAccessModal({ onClose }: { onClose: () => void }) {
  const [email, setEmail] = useState("");
  const [platform, setPlatform] = useState<"windows" | "mac">("windows");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  async function submitWaitlist(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const response = await fetch("/api/waitlist", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, website: (new FormData(event.currentTarget).get("website") || "").toString() }) });
      const result = await response.json() as { ok?: boolean; error?: string };
      if (!response.ok) throw new Error(result.error || "Please try again.");
      setStatus("You’re on the early-access list. We’ll be in touch.");
      setEmail("");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function copyQuickstart() {
    await navigator.clipboard.writeText(quickstarts[platform]);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  return (
    <motion.div className="fixed inset-0 z-[110] flex items-end justify-center bg-[var(--text)]/35 p-0 backdrop-blur-sm sm:items-center sm:p-5" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.22, ease }} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <motion.section role="dialog" aria-modal="true" aria-labelledby="access-title" className="max-h-[92dvh] w-full max-w-xl overflow-y-auto rounded-t-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-2xl sm:rounded-lg sm:p-7" initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 12, scale: 0.98 }} transition={spring}>
        <div className="flex items-start justify-between gap-4"><div><p className="font-mono text-[10px] uppercase tracking-[0.14em] text-[var(--muted)]">Early access · quick launch</p><h2 id="access-title" className="mt-2 text-2xl font-semibold tracking-tight">Get RowVault on your machine.</h2><p className="mt-2 text-sm leading-6 text-[var(--muted)]">Join the early-access list, or clone the current build and launch it locally.</p></div><button type="button" onClick={onClose} aria-label="Close early access dialog" className="flex size-10 shrink-0 items-center justify-center rounded-md text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><X size={18} /></button></div>

        <form onSubmit={submitWaitlist} className="mt-6">
          <label htmlFor="waitlist-email" className="mb-2 block text-xs font-medium">Email address</label>
          <div className="flex flex-col gap-2 sm:flex-row"><input id="waitlist-email" name="email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" className="min-h-11 min-w-0 flex-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 text-sm outline-none focus:border-[var(--text)]" /><button type="submit" disabled={busy} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-md bg-[var(--primary)] px-4 text-sm font-medium text-on-primary transition-opacity hover:opacity-85 disabled:opacity-60">{busy ? "Saving…" : "Join early access"}<ArrowRight size={15} /></button></div>
          <label className="absolute -left-[9999px]" aria-hidden="true">Leave this field empty<input name="website" tabIndex={-1} autoComplete="off" /></label>
          <p aria-live="polite" className={`mt-2 min-h-5 text-xs ${status.startsWith("You’re") ? "text-[var(--verified)]" : "text-[var(--muted)]"}`}>{status}</p>
        </form>

        <div className="mt-3 border-t border-[var(--border)] pt-5">
          <div className="flex items-center justify-between gap-3"><div><h3 className="text-sm font-semibold">Quick launch</h3><p className="mt-1 text-xs text-[var(--muted)]">Requires Python 3.10+ and Node.js 20.9+.</p></div><div className="flex rounded-md border border-[var(--border)] p-0.5" role="group" aria-label="Choose platform"><button type="button" onClick={() => { setPlatform("windows"); setCopied(false); }} aria-pressed={platform === "windows"} className={`min-h-8 rounded px-2.5 text-xs ${platform === "windows" ? "bg-[var(--surface-2)] font-medium text-[var(--text)]" : "text-[var(--muted)]"}`}>Windows</button><button type="button" onClick={() => { setPlatform("mac"); setCopied(false); }} aria-pressed={platform === "mac"} className={`min-h-8 rounded px-2.5 text-xs ${platform === "mac" ? "bg-[var(--surface-2)] font-medium text-[var(--text)]" : "text-[var(--muted)]"}`}>macOS</button></div></div>
          <div className="relative mt-3"><pre className="overflow-x-auto rounded-md bg-[var(--code-surface)] p-4 pr-14 font-mono text-[11px] leading-5 text-[var(--code-text)]"><code>{quickstarts[platform]}</code></pre><button type="button" onClick={() => void copyQuickstart()} aria-label="Copy quick launch commands" className="absolute right-2 top-2 flex size-9 items-center justify-center rounded border border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--text)]">{copied ? <Check size={15} /> : <Copy size={15} />}</button></div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3"><a href={`https://raw.githubusercontent.com/ElcanManafli/data-analyst-agent/main/start.${platform === "windows" ? "bat" : "sh"}`} target="_blank" rel="noreferrer" className="inline-flex min-h-10 items-center gap-2 text-xs font-medium text-[var(--muted)] hover:text-[var(--text)]"><ArrowDownToLine size={14} />Download launcher script</a><Link href="/demo" onClick={onClose} className="inline-flex min-h-10 items-center gap-2 rounded-md border border-[var(--border-strong)] px-3 text-xs font-medium hover:bg-[var(--surface-2)]">Try the live demo <ArrowRight size={14} /></Link></div>
        </div>
      </motion.section>
    </motion.div>
  );
}

export default function Home() {
  const [introReady, setIntroReady] = useState(false);
  const [showIntro, setShowIntro] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const introTimer = useRef<number | null>(null);

  useEffect(() => {
    const beginIntro = () => {
      if (introTimer.current !== null) window.clearTimeout(introTimer.current);
      setIntroReady(true);
      setShowIntro(true);
      introTimer.current = window.setTimeout(() => setShowIntro(false), 1600);
    };
    const replay = () => beginIntro();
    const firstVisit = !window.sessionStorage.getItem("rowvault-intro-seen");
    if (firstVisit || window.location.hash === "#replay-intro") {
      window.sessionStorage.setItem("rowvault-intro-seen", "1");
      beginIntro();
      if (window.location.hash === "#replay-intro") window.history.replaceState(null, "", "/");
    } else {
      window.setTimeout(() => setIntroReady(true), 0);
    }
    window.addEventListener("rowvault:replay-intro", replay);
    return () => {
      window.removeEventListener("rowvault:replay-intro", replay);
      if (introTimer.current !== null) window.clearTimeout(introTimer.current);
    };
  }, []);

  return (
    <main className="relative z-[60] isolate overflow-hidden bg-[var(--bg)] text-[var(--text)]">
      <div className="hero-grid pointer-events-none absolute inset-0 z-0" aria-hidden="true" />
      <section className="relative z-10 mx-auto flex max-w-7xl flex-col items-center px-4 pb-16 pt-12 text-center sm:px-6 sm:pb-20 sm:pt-20 lg:px-8 lg:pt-24">
        <motion.div className="w-full" initial={{ opacity: 0, y: 10 }} animate={{ opacity: introReady && !showIntro ? 1 : 0, y: introReady && !showIntro ? 0 : 10 }} transition={{ duration: 0.52, ease }}>
          <h1 className="mx-auto max-w-4xl text-balance text-[2.55rem] font-medium leading-[1.06] tracking-[-0.055em] sm:text-6xl lg:text-7xl">Turn messy spreadsheets into <span className="font-serif italic font-normal tracking-[-0.035em]">trusted</span> BI reports — locally.</h1>
          <p className="mx-auto mt-5 max-w-2xl text-pretty text-sm leading-6 text-[var(--muted)] sm:mt-6 sm:text-base sm:leading-7">Audit without dropping rows. Find KPIs and anomalies, with data kept local via Ollama or shared with Gemini and OpenRouter by choice—built for business teams and data analysts.</p>
          <div className="mt-7 flex flex-col items-center justify-center gap-3 sm:mt-8 sm:flex-row">
            <div className="flex flex-col items-center"><button type="button" onClick={() => setModalOpen(true)} className="inline-flex min-h-12 items-center justify-center gap-2 rounded-md bg-[var(--primary)] px-5 text-sm font-medium text-on-primary transition-transform hover:-translate-y-0.5"><ArrowDownToLine size={16} />Download for Windows</button><span className="mt-2 text-[11px] text-[var(--muted-2)]">Windows 10/11 · macOS via launcher</span></div>
            <Link href="/demo" className="inline-flex min-h-12 items-center justify-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-5 text-sm font-medium transition-colors hover:bg-[var(--surface-2)]">Try Live Demo <ArrowRight size={15} /></Link>
          </div>
          <div className="mt-12 w-full text-left sm:mt-16"><AuditWindow /></div>
          <div className="mx-auto mt-5 flex max-w-5xl flex-wrap items-center justify-center gap-x-5 gap-y-2 text-[11px] text-[var(--muted)] sm:justify-between sm:text-xs"><span className="inline-flex items-center gap-1.5"><ShieldCheck size={14} />Non-destructive by design</span><span>1,204 sample rows · 4 formats standardized</span><span>Local-first · provider optional</span></div>
        </motion.div>
      </section>
      <AnimatePresence>{showIntro && <IntroOverlay onSkip={() => { if (introTimer.current !== null) window.clearTimeout(introTimer.current); setIntroReady(true); setShowIntro(false); }} />}</AnimatePresence>
      <AnimatePresence>{modalOpen && <EarlyAccessModal onClose={() => setModalOpen(false)} />}</AnimatePresence>
    </main>
  );
}
