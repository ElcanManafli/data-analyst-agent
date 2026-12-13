"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import { useTheme } from "next-themes";
import { ArrowDown, ArrowRight, ArrowUpRight, Check, ChevronRight, Database, Download, FileSpreadsheet, Moon, ShieldCheck, Sun, X } from "lucide-react";
import { RowVaultIntro, RowVaultMark } from "@/components/rowvault-shell";

const steps = [
  { title: "Drop in a spreadsheet", detail: "Start with a CSV or Excel file from the work you already do.", icon: FileSpreadsheet },
  { title: "Review every finding", detail: "See formatting issues and anomalies before anything changes.", icon: ShieldCheck },
  { title: "Get the business picture", detail: "Profile the data, calculate KPIs, and surface statistical outliers.", icon: Database },
  { title: "Share a clear report", detail: "Export cleaned files, audit logs, charts, and an executive brief.", icon: ArrowUpRight },
];

function SignupDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "submitting" | "success" | "error">("idle");
  const [message, setMessage] = useState("");


  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (status === "submitting") return;
    setStatus("submitting");
    setMessage("");
    try {
      const response = await fetch("/api/beta-signups", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, website: new FormData(event.currentTarget).get("website") }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "We couldn’t save your signup.");
      setStatus("success");
      setMessage("You’re on the list. We’ll send desktop beta details when access opens.");
    } catch (error) {
      setStatus("error");
      setMessage(error instanceof Error ? error.message : "We couldn’t save your signup. Please try again.");
    }
  }

  return (
    <AnimatePresence>
      {open && <motion.div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
        <motion.section role="dialog" aria-modal="true" aria-labelledby="beta-title" className="w-full max-w-lg overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-[var(--surface)] shadow-2xl" initial={{ opacity: 0, y: 14, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8, scale: 0.99 }} transition={{ duration: 0.22 }}>
          <header className="flex items-start justify-between gap-5 border-b border-[var(--border)] p-6">
            <div><p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--accent)]">Desktop beta</p><h2 id="beta-title" className="mt-2 text-2xl font-semibold tracking-tight text-[var(--text)]">Bring your spreadsheets home.</h2><p className="mt-2 text-sm leading-6 text-[var(--muted)]">Get an email when the RowVault desktop beta is ready. Your address is only used for beta updates.</p></div>
            <button type="button" onClick={onClose} aria-label="Close desktop beta dialog" className="grid size-9 shrink-0 place-items-center rounded-lg border border-[var(--border)] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><X size={16} /></button>
          </header>
          <div className="space-y-5 p-6">
            <form onSubmit={submit} className="space-y-3">
              <label htmlFor="beta-email" className="block text-xs font-medium text-[var(--text)]">Work email</label>
              <div className="flex flex-col gap-2 sm:flex-row"><input id="beta-email" name="email" type="email" required maxLength={254} autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" disabled={status === "success"} className="h-11 min-w-0 flex-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text)] placeholder:text-[var(--muted-2)]" /><button type="submit" disabled={status === "submitting" || status === "success"} className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-[var(--accent)] px-4 text-sm font-semibold text-[var(--accent-contrast)] transition hover:bg-[var(--accent-strong)] disabled:cursor-not-allowed disabled:opacity-60">{status === "submitting" ? "Saving…" : status === "success" ? "Joined" : "Join the beta list"}<ArrowRight size={15} /></button></div>
              <label className="absolute -left-[10000px] top-auto h-px w-px overflow-hidden" aria-hidden="true">Leave this field empty<input tabIndex={-1} autoComplete="off" name="website" /></label>
              <p aria-live="polite" className={`min-h-5 text-xs leading-5 ${status === "error" ? "text-[var(--warning)]" : status === "success" ? "text-[var(--positive)]" : "text-[var(--muted)]"}`}>{message}</p>
            </form>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-subtle)] p-4">
              <p className="text-xs font-semibold text-[var(--text)]">Try RowVault locally today</p>
              <p className="mt-1 text-xs leading-5 text-[var(--muted)]">The repository includes a local launcher. From the project folder, double-click <code className="rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[var(--text)]">start.bat</code> on Windows, or run <code className="rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[var(--text)]">bash start.sh</code> on macOS/Linux.</p>
              <Link href="/demo" onClick={onClose} className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] hover:underline">Open the interactive demo <ChevronRight size={14} /></Link>
            </div>
          </div>
        </motion.section>
      </motion.div>}
    </AnimatePresence>
  );
}

function AuditPreview() {
  const rows = [
    ["03/02/25", "North", "$1,240.00", "Review"],
    ["2025-03-03", "NORTH", "1240", "Standardized"],
    ["Mar 04 2025", "South", "$980.50", "Review"],
  ];
  return <motion.div className="relative mx-auto w-full max-w-2xl overflow-hidden rounded-2xl border border-white/10 bg-[#111114] shadow-2xl shadow-black/30" initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.22, duration: 0.55 }}>
    <div className="flex items-center justify-between border-b border-white/[0.07] px-4 py-3"><div className="flex items-center gap-2"><span className="grid size-7 place-items-center rounded-md bg-white/[0.05] text-emerald-400"><RowVaultMark size={16} /></span><div><p className="text-xs font-medium text-zinc-100">Q1 retail orders.csv</p><p className="text-[10px] text-zinc-500">2,480 rows · 8 columns</p></div></div><span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/20 bg-emerald-400/[0.07] px-2 py-1 text-[10px] text-emerald-300"><span className="size-1.5 rounded-full bg-emerald-400" />Review before run</span></div>
    <div className="grid grid-cols-4 gap-2 border-b border-white/[0.07] p-4">{[["Rows preserved", "2,480"], ["Formats flagged", "18"], ["KPIs ready", "6"], ["Anomalies", "3"]].map(([label, value]) => <div key={label} className="rounded-lg bg-white/[0.035] p-3"><p className="font-mono text-lg text-zinc-100">{value}</p><p className="mt-1 text-[10px] text-zinc-500">{label}</p></div>)}</div>
    <div className="overflow-x-auto"><table className="w-full min-w-[440px] border-collapse text-left text-xs"><thead><tr className="text-[10px] uppercase tracking-wide text-zinc-500">{["Order date", "Region", "Revenue", "Audit"].map((head) => <th key={head} className="px-4 py-2.5 font-medium">{head}</th>)}</tr></thead><tbody>{rows.map((row, index) => <motion.tr key={row[0]} className="border-t border-white/[0.05]" initial={{ opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.6 + index * 0.15 }}><td className="px-4 py-3 font-mono text-zinc-300">{row[0]}</td><td className="px-4 py-3 text-zinc-300">{row[1]}</td><td className="px-4 py-3 font-mono text-zinc-300">{row[2]}</td><td className="px-4 py-3"><span className={index === 1 ? "text-emerald-300" : "text-amber-300"}>{row[3]}</span></td></motion.tr>)}</tbody></table></div>
    <div className="flex items-center justify-between border-t border-white/[0.07] px-4 py-3"><span className="inline-flex items-center gap-2 text-[11px] text-emerald-300"><Check size={13} />0 rows dropped</span><span className="text-[10px] text-zinc-500">Python plan · awaiting approval</span><button type="button" className="rounded-md bg-emerald-400 px-3 py-1.5 text-[10px] font-semibold text-[#052e24]">Review plan</button></div>
  </motion.div>;
}

export function RowVaultLanding() {
  const { resolvedTheme, setTheme } = useTheme();
  const [signupOpen, setSignupOpen] = useState(false);
  const [introOpen, setIntroOpen] = useState(false);
  const [themeReady, setThemeReady] = useState(false);
  const [provider, setProvider] = useState("Ollama");

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      const openFromLink = window.location.hash === "#download";
      const hasSeen = window.sessionStorage.getItem("rowvault-intro-seen") === "true";
      setIntroOpen(!hasSeen || openFromLink);
      setThemeReady(true);
      if (openFromLink) setSignupOpen(true);
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  const finishIntro = useCallback(() => {
    window.sessionStorage.setItem("rowvault-intro-seen", "true");
    setIntroOpen(false);
  }, []);

  return <div className={resolvedTheme === "light" ? "min-h-screen bg-background text-foreground" : "dark min-h-screen bg-background text-foreground"}>
    <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[color-mix(in_srgb,var(--bg)_82%,transparent)] backdrop-blur-xl">
      <nav aria-label="Main navigation" className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-5 px-5 sm:px-8">
        <Link href="/" className="flex items-center gap-2.5" aria-label="RowVault home"><span className="grid size-9 place-items-center rounded-lg border border-[var(--border)] bg-[var(--surface)] text-[var(--accent)]"><RowVaultMark size={21} /></span><span className="text-[15px] font-semibold tracking-tight">RowVault</span><span className="hidden rounded-full border border-[var(--border)] px-2 py-0.5 font-mono text-[9px] text-[var(--muted)] sm:inline">LOCAL-FIRST BI</span></Link>
        <div className="hidden items-center gap-7 text-xs text-[var(--muted)] lg:flex"><a href="#workflow" className="transition hover:text-[var(--text)]">How it works</a><a href="#integrations" className="transition hover:text-[var(--text)]">Integrations</a><a href="#privacy" className="transition hover:text-[var(--text)]">Privacy</a><a href="#pricing" className="transition hover:text-[var(--text)]">Pricing</a><Link href="/demo" className="transition hover:text-[var(--text)]">Live demo</Link></div>
        <div className="flex items-center gap-2"><button onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")} aria-label={themeReady ? `Switch to ${resolvedTheme === "dark" ? "light" : "dark"} mode` : "Toggle color theme"} className="grid size-9 place-items-center rounded-lg border border-[var(--border)] text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]">{themeReady && resolvedTheme === "dark" ? <Sun size={15} /> : <Moon size={15} />}</button><button onClick={() => setSignupOpen(true)} aria-label="Download App" className="inline-flex h-9 items-center gap-2 rounded-lg bg-[var(--accent)] px-2.5 text-xs font-semibold text-[var(--accent-contrast)] transition hover:bg-[var(--accent-strong)] sm:px-3.5"><Download size={14} className="sm:hidden" /><span className="hidden sm:inline">Download App</span><ArrowUpRight size={14} className="hidden sm:inline" /></button></div>
      </nav>
    </header>

    <main>
      <section id="download" className="relative overflow-hidden border-b border-[var(--border)]">
        <div className="pointer-events-none absolute inset-0 rowvault-grid opacity-60" />
        <div className="relative mx-auto grid max-w-7xl items-center gap-14 px-5 py-16 sm:px-8 sm:py-24 lg:grid-cols-[1fr_1.06fr] lg:gap-12 lg:py-28">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}>
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[11px] text-[var(--muted)]"><span className="size-1.5 rounded-full bg-[var(--accent)]" />The spreadsheet analyst that keeps every row</div>
            <h1 className="max-w-2xl text-balance text-4xl font-semibold leading-[1.08] tracking-[-0.055em] sm:text-5xl lg:text-[3.65rem]">Turn messy spreadsheets into executive BI reports <span className="text-[var(--accent)]">without leaving your machine.</span></h1>
            <p className="mt-6 max-w-xl text-pretty text-[15px] leading-7 text-[var(--muted)]">RowVault audits CSV and Excel data without dropping source rows. Review each proposed Python/Pandas plan, approve what runs, then get KPIs, anomaly flags, charts, and a structured report for Obsidian.</p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row"><button onClick={() => setSignupOpen(true)} className="inline-flex h-12 items-center justify-center gap-2 rounded-lg bg-[var(--accent)] px-5 text-sm font-semibold text-[var(--accent-contrast)] transition hover:bg-[var(--accent-strong)]">Download for Windows <ArrowUpRight size={15} /></button><Link href="/demo" className="inline-flex h-12 items-center justify-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-5 text-sm font-medium text-[var(--text)] transition hover:bg-[var(--surface-2)]">Try the live demo <ArrowRight size={15} /></Link></div>
            <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[10px] text-[var(--muted)]"><span>Windows 10/11 · Local-first app</span><span className="hidden size-1 rounded-full bg-[var(--muted-2)] sm:block"/><span>No account required to analyze locally</span></div>
            <div className="mt-9 flex items-center gap-3 border-t border-[var(--border)] pt-5"><span className="grid size-8 place-items-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]"><ShieldCheck size={16} /></span><p className="text-xs leading-5 text-[var(--muted)]"><span className="font-medium text-[var(--text)]">Private by default.</span> Ollama runs on your machine; Gemini and OpenRouter are available when you choose cloud models.</p></div>
          </motion.div>
          <AuditPreview />
        </div>
      </section>

      <section id="workflow" className="mx-auto max-w-7xl px-5 py-20 sm:px-8 sm:py-24">
        <motion.div className="max-w-2xl" initial={{ opacity: 0, y: 14 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-80px" }} transition={{ duration: 0.5 }}><p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--accent)]">A clear path from file to finding</p><h2 className="mt-4 text-balance text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">From spreadsheet chaos to a decision-ready report.</h2><p className="mt-4 text-sm leading-6 text-[var(--muted)]">No black-box cleaning. RowVault shows what it found and asks you before it applies changes.</p></motion.div>
        <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{steps.map((step, index) => <motion.article key={step.title} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 transition hover:border-[var(--border-strong)] hover:bg-[var(--surface-2)]" initial={{ opacity: 0, y: 16 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-40px" }} transition={{ delay: index * 0.08, duration: 0.4 }} whileHover={{ y: -3 }}><div className="flex items-center justify-between"><span className="grid size-9 place-items-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]"><step.icon size={17} /></span><span className="font-mono text-[10px] text-[var(--muted-2)]">0{index + 1}</span></div><h3 className="mt-6 text-sm font-semibold">{step.title}</h3><p className="mt-2 text-xs leading-5 text-[var(--muted)]">{step.detail}</p></motion.article>)}</div>
      </section>

      <section id="privacy" className="border-y border-[var(--border)] bg-[var(--bg-subtle)]">
        <div className="mx-auto grid max-w-7xl gap-10 px-5 py-20 sm:px-8 sm:py-24 lg:grid-cols-[0.8fr_1.2fr] lg:items-center">
          <div><p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--accent)]">Your model, your boundary</p><h2 className="mt-4 text-balance text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">Choose where the analysis runs.</h2><p className="mt-4 max-w-lg text-sm leading-6 text-[var(--muted)]">Use local Ollama for offline analysis, or connect a compatible cloud provider when you want it. Cloud models may receive dataset content; the choice stays visible.</p><div className="mt-6 flex flex-wrap gap-2">{["Ollama", "Gemini", "OpenRouter"].map((item) => <button key={item} onClick={() => setProvider(item)} className={`rounded-full border px-3 py-1.5 text-xs transition ${provider === item ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]" : "border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--text)]"}`}>{item}</button>)}</div><p className="mt-3 inline-flex items-center gap-2 text-xs text-[var(--muted)]"><span className={`size-1.5 rounded-full ${provider === "Ollama" ? "bg-[var(--positive)]" : "bg-[var(--warning)]"}`} />{provider === "Ollama" ? "Offline · Data stays on your machine" : "Cloud API · Data is sent to the selected provider"}</p></div>
          <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-7"><div className="flex items-center justify-between border-b border-[var(--border)] pb-4"><div><p className="text-sm font-semibold">A non-destructive audit</p><p className="mt-1 text-xs text-[var(--muted)]">Standardize formats. Preserve source rows.</p></div><span className="rounded-full border border-[var(--positive)]/20 bg-[var(--positive-soft)] px-2.5 py-1 font-mono text-[10px] text-[var(--positive)]">0 rows dropped</span></div><div className="mt-5 space-y-2.5">{[["03/02/25", "03 Feb 2025", "Date format"], ["NORTH ", "North", "Whitespace"], ["$1,240.00", "1240.00", "Currency format"]].map(([before, after, label], index) => <motion.div key={label} className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg-subtle)] p-3 text-xs" initial={{ opacity: 0, x: 10 }} whileInView={{ opacity: 1, x: 0 }} viewport={{ once: true }} transition={{ delay: index * 0.12 }}><span className="truncate font-mono text-[var(--muted)]">{before}</span><ArrowRight size={13} className="text-[var(--muted-2)]" /><span className="truncate font-mono text-[var(--text)]">{after}</span><span className="col-span-3 text-[10px] text-[var(--accent)]">{label} flagged · review before apply</span></motion.div>)}</div><p className="mt-4 text-[11px] leading-5 text-[var(--muted)]">Each proposed change is inspectable. You decide which checks to approve before RowVault applies transformations.</p></div>
        </div>
      </section>

      <section id="integrations" className="mx-auto max-w-7xl px-5 py-20 sm:px-8 sm:py-24">
        <div className="grid gap-10 lg:grid-cols-[0.8fr_1.2fr] lg:items-end"><div><p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--accent)]">Fits your existing workflow</p><h2 className="mt-4 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">Useful outputs, where your team already works.</h2></div><p className="max-w-xl text-sm leading-6 text-[var(--muted)]">Excel and Google Sheets for operational data. Obsidian for structured research notes. Telegram for the optional bot workflow. Core analysis produces files under <code className="font-mono text-[var(--text)]">outputs/</code>.</p></div>
        <div className="mt-9 grid grid-cols-2 gap-3 sm:grid-cols-4">{[["Excel", "Cleaned workbooks", FileSpreadsheet], ["Google Sheets", "Connected spreadsheets", Database], ["Obsidian", "Executive Markdown reports", FileSpreadsheet], ["Telegram", "Optional bot integration", ArrowUpRight]].map(([name, note, Icon]) => { const IntegrationIcon = Icon as typeof FileSpreadsheet; return <div key={name as string} className="flex min-h-28 flex-col justify-between rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4"><span className="grid size-8 place-items-center rounded-lg bg-[var(--surface-2)] text-[var(--accent)]"><IntegrationIcon size={16} /></span><div><p className="text-xs font-semibold">{name as string}</p><p className="mt-1 text-[10px] text-[var(--muted)]">{note as string}</p></div></div>; })}</div>
      </section>

      <section id="pricing" className="border-y border-[var(--border)] bg-[var(--bg-subtle)]">
        <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8 sm:py-24"><div className="max-w-2xl"><p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--accent)]">Plans for every kind of analyst</p><h2 className="mt-4 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">Start local. Grow when you’re ready.</h2><p className="mt-3 text-sm leading-6 text-[var(--muted)]">The core workflow works on your own machine. Team and managed services are options for organizations that need them.</p></div><div className="mt-9 grid gap-3 lg:grid-cols-3">{[{name:"Community",price:"$0",period:"forever",desc:"Run RowVault locally with your own model keys.",features:["Local Ollama and BYOK cloud models","Non-destructive audit and core charts","CSV and Obsidian Markdown export"]},{name:"Pro",price:"$19",period:"per month",desc:"For operators who repeat the same analysis every week.",features:["Managed cloud AI credits","Saved BI workflows","Executive PDF/Excel exports","Google Sheets and Telegram sync"]},{name:"Team",price:"Custom",period:"for your organization",desc:"Private deployment and support for teams with stricter needs.",features:["Multi-seat offline licensing","Private deployment options","Dedicated onboarding"]}].map((plan,index)=><motion.article key={plan.name} className={`rounded-xl border p-5 sm:p-6 ${index===1?"border-[var(--accent)] bg-[var(--surface)]":"border-[var(--border)] bg-[var(--surface)]"}`} initial={{ opacity: 0, y: 14 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true }} transition={{ delay:index*0.09 }}><div className="flex items-start justify-between"><div><h3 className="text-sm font-semibold">{plan.name}</h3><p className="mt-2 text-xs leading-5 text-[var(--muted)]">{plan.desc}</p></div>{index===1&&<span className="rounded-full bg-[var(--accent-soft)] px-2 py-1 text-[9px] font-medium text-[var(--accent)]">POPULAR</span>}</div><p className="mt-6 text-3xl font-semibold tracking-tight">{plan.price}<span className="ml-2 text-xs font-normal text-[var(--muted)]">{plan.period}</span></p><ul className="mt-6 space-y-3">{plan.features.map((feature)=><li key={feature} className="flex gap-2 text-xs leading-5 text-[var(--muted)]"><Check size={14} className="mt-0.5 shrink-0 text-[var(--accent)]"/>{feature}</li>)}</ul><button onClick={()=>setSignupOpen(true)} className={`mt-7 inline-flex h-10 w-full items-center justify-center gap-2 rounded-lg border text-xs font-medium transition ${index===1?"border-transparent bg-[var(--accent)] text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)]":"border-[var(--border-strong)] text-[var(--text)] hover:bg-[var(--surface-2)]"}`}>{index===2?"Talk to the team":"Get early access"}<ArrowRight size={14}/></button></motion.article>)}</div></div>
      </section>

      <section className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-7 px-5 py-16 sm:px-8 md:flex-row md:items-center"><div><p className="text-2xl font-semibold tracking-tight">A better answer starts with better visibility.</p><p className="mt-2 text-sm text-[var(--muted)]">Inspect your data, review the plan, and keep every source row.</p></div><Link href="/demo" className="inline-flex h-11 items-center gap-2 rounded-lg bg-[var(--accent)] px-4 text-sm font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)]">Explore the live demo <ArrowRight size={15}/></Link></section>
    </main>

    <footer className="border-t border-[var(--border)]"><div className="mx-auto flex max-w-7xl flex-col gap-5 px-5 py-7 sm:px-8 md:flex-row md:items-center md:justify-between"><Link href="/" className="inline-flex items-center gap-2 text-sm font-semibold"><span className="grid size-8 place-items-center rounded-md border border-[var(--border)] text-[var(--accent)]"><RowVaultMark size={18}/></span>RowVault</Link><p className="text-xs text-[var(--muted)]">Local-first BI. Review every proposed change before it runs.</p><button onClick={()=>{setIntroOpen(true);}} className="inline-flex items-center gap-2 text-xs text-[var(--muted)] hover:text-[var(--text)]"><ArrowDown size={13}/>Replay intro</button></div></footer>

    {signupOpen && <SignupDialog open={signupOpen} onClose={()=>setSignupOpen(false)} />}
    <RowVaultIntro open={introOpen} onSkip={finishIntro} />
  </div>;
}
