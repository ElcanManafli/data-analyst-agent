"use client";

import Link from "next/link";
import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Menu, Moon, Sun, X } from "lucide-react";
import { useTheme } from "@/components/theme-provider";
import { RowVaultMark } from "@/components/rowvault-mark";

const navigation = [
  { label: "How it works", href: "/#how-it-works" },
  { label: "Capabilities", href: "/#capabilities" },
  { label: "Pricing", href: "/#pricing" },
  { label: "Live Demo", href: "/demo" },
];

const repositoryUrl = "https://github.com/ElcanManafli/data-analyst-agent";
const downloadUrl = `${repositoryUrl}/archive/refs/heads/main.zip`;

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === "dark";

  return (
    <button
      type="button"
      onClick={() => setTheme(isDark ? "light" : "dark")}
      aria-label={`Switch to ${isDark ? "light" : "dark"} theme`}
      title={`Switch to ${isDark ? "light" : "dark"} theme`}
      className="flex size-11 items-center justify-center rounded-md text-[var(--muted)] transition-colors hover:bg-[var(--surface-2)] hover:text-[var(--text)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
    >
      {isDark ? <Sun aria-hidden="true" size={17} /> : <Moon aria-hidden="true" size={17} />}
    </button>
  );
}

function BrandLink({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <Link href="/" onClick={onNavigate} aria-label="RowVault home" className="inline-flex min-h-11 items-center gap-2.5 rounded-md text-[var(--text)]">
      <RowVaultMark className="size-8 shrink-0" />
      <span className="text-[15px] font-semibold tracking-tight">RowVault</span>
    </Link>
  );
}

function DownloadLink({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <a
      href={downloadUrl}
      onClick={onNavigate}
      aria-label="Download RowVault source archive"
      className="inline-flex min-h-10 items-center justify-center rounded-md bg-[var(--primary)] px-4 text-sm font-medium text-on-primary transition-opacity hover:opacity-85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
    >
      Download
    </a>
  );
}

export function SiteHeader() {
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = () => setMenuOpen(false);

  return (
    <header className="sticky top-0 z-50 h-14 border-b border-[var(--border)] bg-[color-mix(in_srgb,var(--bg)_92%,transparent)] backdrop-blur-xl">
      <div className="mx-auto flex h-full max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
        <BrandLink />

        <nav aria-label="Main navigation" className="hidden items-center gap-7 lg:flex">
          {navigation.map((item) => (
            <Link key={item.label} href={item.href} className="inline-flex min-h-11 items-center text-sm text-[var(--muted)] transition-colors hover:text-[var(--text)]">
              {item.label}
            </Link>
          ))}
        </nav>

        <div className="hidden items-center gap-3 lg:flex">
          <ThemeToggle />
          <Link href="/demo" className="inline-flex min-h-11 items-center rounded-md px-3 text-sm font-medium text-[var(--text)] transition-colors hover:bg-[var(--surface-2)]">
            Live Demo
          </Link>
          <DownloadLink />
        </div>

        <div className="flex items-center gap-1 lg:hidden">
          <ThemeToggle />
          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            aria-controls="mobile-site-navigation"
            className="flex size-11 items-center justify-center rounded-md text-[var(--text)] transition-colors hover:bg-[var(--surface-2)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
          >
            {menuOpen ? <X aria-hidden="true" size={19} /> : <Menu aria-hidden="true" size={19} />}
          </button>
        </div>
      </div>

      <AnimatePresence initial={false}>
        {menuOpen && (
          <motion.nav
            id="mobile-site-navigation"
            aria-label="Mobile navigation"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="absolute inset-x-0 top-14 border-b border-[var(--border)] bg-[var(--bg)] px-4 pb-4 pt-2 shadow-lg lg:hidden sm:px-6"
          >
            <div className="mx-auto flex max-w-7xl flex-col">
              {navigation.map((item) => (
                <Link key={item.label} href={item.href} onClick={closeMenu} className="flex min-h-11 items-center border-b border-[var(--border)] text-sm text-[var(--text)]">
                  {item.label}
                </Link>
              ))}
              <div className="flex items-center gap-3 pt-4">
                <DownloadLink onNavigate={closeMenu} />
                <a href={repositoryUrl} target="_blank" rel="noreferrer" onClick={closeMenu} className="inline-flex min-h-10 items-center rounded-md px-3 text-sm text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--text)]">
                  GitHub
                </a>
              </div>
            </div>
          </motion.nav>
        )}
      </AnimatePresence>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-t border-[var(--border)] bg-[var(--bg)]">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6 md:flex-row md:items-center md:justify-between lg:px-8">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-5">
          <BrandLink />
          <p className="text-sm text-[var(--muted)]">Local-first BI agent · MIT Licensed</p>
        </div>
        <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
          <a href={repositoryUrl} target="_blank" rel="noreferrer" className="min-h-11 inline-flex items-center text-[var(--muted)] hover:text-[var(--text)]">GitHub</a>
          <Link href="/demo" className="min-h-11 inline-flex items-center text-[var(--muted)] hover:text-[var(--text)]">Live Demo</Link>
          <Link href="/#replay-intro" onClick={(event) => { if (window.location.pathname === "/") { event.preventDefault(); window.dispatchEvent(new Event("rowvault:replay-intro")); } }} className="min-h-11 inline-flex items-center text-[var(--muted)] hover:text-[var(--text)]">Replay Intro</Link>
          <span className="text-[var(--muted-2)]">© 2026 RowVault</span>
        </nav>
      </div>
    </footer>
  );
}
