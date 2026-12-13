"use client";

import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUpRight, Command, Search, X } from "lucide-react";

export function RowVaultMark({ size = 24, className }: { size?: number; className?: string }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M4 4.5h16v15H4z" stroke="currentColor" strokeWidth="1.4" />
      <path d="M7.5 8h9M7.5 12h6.5M7.5 16h9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <path d="M18 11.5v5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

export function RowVaultIntro({ open, onSkip }: { open: boolean; onSkip: () => void }) {
  const [phase, setPhase] = useState(0);

  useEffect(() => {
    if (!open) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      onSkip();
      return;
    }
    const resetFrame = window.requestAnimationFrame(() => setPhase(0));
    const phaseTimer = window.setTimeout(() => setPhase(1), 700);
    const finishTimer = window.setTimeout(onSkip, 2200);
    return () => {
      window.cancelAnimationFrame(resetFrame);
      window.clearTimeout(phaseTimer);
      window.clearTimeout(finishTimer);
    }; 
  }, [open, onSkip]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="rowvault-intro fixed inset-0 z-50 flex items-center justify-center overflow-hidden bg-[var(--bg)]"
          initial={{ opacity: 1 }}
          exit={{ opacity: 0, y: -16, scale: 1.015 }}
          transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1] }}
          aria-label="RowVault is opening"
          aria-modal="true"
          role="dialog"
        >
          <button autoFocus onClick={onSkip} className="absolute right-6 top-6 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs text-[var(--muted)] transition hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-[var(--accent)]">
            Skip
          </button>
          <div className="flex flex-col items-center gap-6 px-6 text-center">
            <div className="flex items-center gap-3 text-[var(--accent)]">
              <div className="relative grid size-14 place-items-center rounded-xl border border-[var(--border-strong)] bg-[var(--surface)]">
                <RowVaultMark size={30} />
                <motion.span className="absolute inset-x-2 h-px bg-[var(--accent)]" initial={{ y: -8, opacity: 0 }} animate={{ y: 8, opacity: [0, 1, 0] }} transition={{ delay: 0.85, duration: 0.55 }} />
              </div>
              <motion.span className="font-sans text-3xl font-semibold tracking-[-0.05em] text-[var(--text)]" initial={{ opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.85, duration: 0.45, ease: [0.22, 1, 0.36, 1] }}>
                RowVault
              </motion.span>
            </div>
            <div className="rowvault-grid flex h-12 w-64 items-center justify-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5">
              {[0, 1, 2].map((index) => (
                <motion.span key={index} className="h-1.5 flex-1 rounded-full bg-[var(--accent)]" initial={{ scaleX: 0, x: index === 1 ? 12 : -12, opacity: 0 }} animate={{ scaleX: 1, x: 0, opacity: 1 }} transition={{ delay: 0.16 + index * 0.14, duration: 0.55, ease: [0.22, 1, 0.36, 1] }} />
              ))}
            </div>
            <motion.p key={phase} className="font-mono text-[10px] tracking-[0.18em] text-[var(--muted)]" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
              {phase === 0 ? "LOCAL-FIRST DATA ANALYSIS" : "REVIEW BEFORE TRANSFORMATIONS"}
            </motion.p>
            <p className="max-w-md text-sm leading-6 text-[var(--muted)]">Analyze sensitive datasets with Ollama on your machine. Inspect and approve each Python/Pandas plan before it runs, then send structured findings to Obsidian.</p>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export type PaletteAction = {
  label: string;
  detail: string;
  shortcut?: string;
  run: () => void;
};

export function CommandPalette({ open, actions, onClose }: { open: boolean; actions: PaletteAction[]; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const visibleActions = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    return normalized ? actions.filter((action) => `${action.label} ${action.detail}`.toLowerCase().includes(normalized)) : actions;
  }, [actions, query]);

  const closePalette = () => {
    setQuery("");
    onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-40 flex items-start justify-center bg-black/55 px-4 pt-[12vh] backdrop-blur-[2px]" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget) closePalette(); }}>
          <motion.section role="dialog" aria-modal="true" aria-labelledby="command-title" className="w-full max-w-lg overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--surface)] shadow-2xl" initial={{ y: -8, scale: 0.98 }} animate={{ y: 0, scale: 1 }} exit={{ y: -8, scale: 0.98 }} transition={{ duration: 0.16 }}>
            <h2 id="command-title" className="sr-only">RowVault commands</h2>
            <div className="flex items-center gap-3 border-b border-[var(--border)] px-4">
              <Search size={16} className="shrink-0 text-[var(--muted)]" />
              <input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") closePalette(); }} placeholder="Search actions, datasets, and views…" className="h-12 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-[var(--muted-2)]" aria-label="Search RowVault commands" />
              <button onClick={closePalette} className="grid size-7 place-items-center rounded-md text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]" aria-label="Close command palette"><X size={15} /></button>
            </div>
            <div className="max-h-[min(55vh,420px)] overflow-y-auto p-2">
              {visibleActions.length ? visibleActions.map((action) => (
                <button key={action.label} onClick={() => { action.run(); closePalette(); }} className="group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition hover:bg-[var(--surface-2)] focus-visible:bg-[var(--surface-2)]">
                  <span className="grid size-8 shrink-0 place-items-center rounded-md border border-[var(--border)] bg-[var(--bg-subtle)] text-[var(--accent)]"><Command size={14} /></span>
                  <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-[var(--text)]">{action.label}</span><span className="mt-0.5 block truncate text-xs text-[var(--muted)]">{action.detail}</span></span>
                  {action.shortcut && <kbd className="rounded border border-[var(--border)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--muted)]">{action.shortcut}</kbd>}
                  <ArrowUpRight size={14} className="text-[var(--muted-2)] opacity-0 transition group-hover:opacity-100" />
                </button>
              )) : <p className="px-3 py-8 text-center text-sm text-[var(--muted)]">No matching RowVault actions.</p>}
            </div>
            <div className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2 text-[10px] text-[var(--muted-2)]"><span>Navigate your private analysis workspace</span><span>ESC to close</span></div>
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function MarkdownReportDialog({ open, title, markdown, exportLabel, exportDisabled, onClose, onExport }: {
  open: boolean;
  title: string;
  markdown: string;
  exportLabel: string;
  exportDisabled?: boolean;
  onClose: () => void;
  onExport: () => void;
}) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[2px]" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
          <motion.section role="dialog" aria-modal="true" aria-labelledby="report-preview-title" aria-describedby="report-preview-description" className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--surface)] shadow-2xl" initial={{ y: 12, scale: 0.99 }} animate={{ y: 0, scale: 1 }} exit={{ y: 8, scale: 0.99 }} transition={{ duration: 0.18 }}>
            <header className="flex items-center justify-between gap-4 border-b border-[var(--border)] px-5 py-4">
              <div><h2 id="report-preview-title" className="text-sm font-semibold">{title}</h2><p id="report-preview-description" className="mt-1 text-xs text-[var(--muted)]">Review the structured Markdown report before exporting it.</p></div>
              <button onClick={onClose} aria-label="Close report preview" className="grid size-8 shrink-0 place-items-center rounded-md text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]"><X size={15} /></button>
            </header>
            <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap p-5 font-mono text-xs leading-6 text-[var(--text)]">{markdown}</pre>
            <footer className="flex items-center justify-between gap-3 border-t border-[var(--border)] px-5 py-3">
              <span className="text-[11px] text-[var(--muted)]">Markdown · RowVault report</span>
              <div className="flex items-center gap-2"><button onClick={onClose} className="h-9 rounded-md border border-[var(--border)] px-3 text-xs text-[var(--muted)] hover:bg-[var(--surface-2)]">Close</button><button onClick={onExport} disabled={exportDisabled} className="inline-flex h-9 items-center gap-2 rounded-md bg-[var(--accent)] px-3 text-xs font-semibold text-[var(--accent-contrast)] hover:bg-[var(--accent-strong)] disabled:cursor-not-allowed disabled:opacity-50"><ArrowUpRight size={14} />{exportLabel}</button></div>
            </footer>
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

const pythonKeywords = new Set(["import", "from", "as", "def", "return", "if", "else", "elif", "for", "in", "True", "False", "None", "try", "except", "with", "lambda", "class", "raise"]);

export function PythonCodePreview({ code }: { code: string }) {
  const lines = code.split("\n");
  return <div className="grid max-h-[420px] min-w-0 grid-cols-[2.5rem_minmax(0,1fr)] overflow-auto bg-[var(--bg-subtle)] font-mono text-[11px] leading-5" aria-label="Proposed Python script">
    <pre aria-hidden="true" className="sticky left-0 border-r border-[var(--border)] bg-[var(--surface)] px-2 py-3 text-right text-[var(--muted-2)] select-none">{lines.map((_, index) => `${index + 1}\n`)}</pre>
    <pre className="min-w-0 overflow-visible px-3 py-3 text-[var(--text)]"><code>{lines.map((line, lineIndex) => {
      let quote: string | null = null;
      let comment = false;
      const tokens = line.split(/(\s+|=|\(|\)|,|\.)/g).filter(Boolean);
      return <span key={lineIndex}>{tokens.map((token, tokenIndex) => {
        let tone = "";
        if (comment || token.startsWith("#")) { comment = true; tone = "text-[var(--muted-2)] italic"; }
        else if (quote) { tone = "text-[var(--warning)]"; if (token.includes(quote)) quote = null; }
        else if (token.startsWith("\"") || token.startsWith("'")) { quote = token[0]; tone = "text-[var(--warning)]"; if (token.endsWith(quote)) quote = null; }
        else if (pythonKeywords.has(token)) tone = "text-[var(--accent)]";
        else if (/^\d+(?:\.\d+)?$/.test(token)) tone = "text-[var(--positive)]";
        return <span key={tokenIndex} className={tone}>{token}</span>;
      })}{lineIndex < lines.length - 1 ? "\n" : ""}</span>;
    })}</code></pre>
  </div>;
}
