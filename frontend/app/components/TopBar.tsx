"use client";

import { Download, Moon, Sun } from "lucide-react";
import { API_BASE, money } from "../../lib/format";
import type { Telemetry } from "../../lib/types";

export function TopBar({
  notebookName,
  telemetry,
  downloadReady,
  runId,
}: {
  notebookName: string;
  telemetry: Telemetry | null;
  downloadReady: boolean;
  runId: string | null;
}) {
  const sandbox =
    telemetry?.sandbox_mode === "e2b" ? "E2B Firecracker · Air-Gapped" : "Local Isolate · Keys Stripped";
  const keysOk = telemetry ? !telemetry.keys_in_sandbox : true;
  const hit = telemetry ? `${telemetry.cache_hit_pct.toFixed(0)}%` : "—";
  const cost = money(telemetry?.total_usd ?? 0);

  return (
    <header className="flex min-h-[52px] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-zinc-200 bg-white px-4 py-2 dark:border-zinc-800 dark:bg-zinc-900 min-[1440px]:h-[52px] min-[1440px]:flex-nowrap min-[1440px]:py-0">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="text-zinc-950 dark:text-zinc-50">
          <CaliperMark />
        </span>
        <span className="text-[15px] font-semibold tracking-tight text-zinc-950 dark:text-zinc-50">Caliper</span>
        <span className="max-w-[220px] truncate rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 font-mono text-[12px] text-zinc-600 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-400">
          {notebookName || "no notebook"}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Pill>{sandbox}</Pill>
        <Pill>setting_sources=[]</Pill>
        <Pill tone={keysOk ? "neutral" : "bad"}>{keysOk ? "Zero Keys in Sandbox" : "Key leaked into sandbox"}</Pill>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-3">
        <p className="whitespace-nowrap font-mono text-[12px] tabular-nums text-zinc-600 dark:text-zinc-400">
          Haiku 5.5 → Sonnet 5.5
          <span className="px-2 text-zinc-300 dark:text-zinc-500">|</span>
          Cache Hit: {hit}
          <span className="px-2 text-zinc-300 dark:text-zinc-500">|</span>
          Cost: {cost}
        </p>
        <button
          type="button"
          onClick={toggleTheme}
          aria-label="Toggle color theme"
          className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-800 dark:focus-visible:outline-zinc-100"
        >
          <Sun className="hidden dark:block" strokeWidth={1.5} size={14} />
          <Moon className="dark:hidden" strokeWidth={1.5} size={14} />
        </button>
        {downloadReady && runId ? (
          <a
            href={`${API_BASE}/api/runs/${runId}/download`}
            className="inline-flex h-8 items-center gap-1.5 rounded-md bg-zinc-900 px-3 text-[13px] text-white hover:bg-zinc-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:focus-visible:outline-zinc-100"
          >
            <Download strokeWidth={1.5} size={14} />
            Download Verified .ipynb
          </a>
        ) : (
          <button
            type="button"
            disabled
            className="inline-flex h-8 cursor-not-allowed items-center gap-1.5 rounded-md bg-zinc-200 px-3 text-[13px] text-zinc-500 dark:bg-zinc-800 dark:text-zinc-500"
          >
            <Download strokeWidth={1.5} size={14} />
            Download Verified .ipynb
          </button>
        )}
      </div>
    </header>
  );
}

function toggleTheme() {
  const root = document.documentElement;
  const dark = !root.classList.contains("dark");
  root.classList.toggle("dark", dark);
  try {
    localStorage.setItem("caliper-theme", dark ? "dark" : "light");
  } catch {
    /* ignore private-mode storage failures */
  }
}

function Pill({ children, tone = "neutral" }: { children: string; tone?: "neutral" | "bad" }) {
  const toneClass =
    tone === "bad"
      ? "border-red-200 bg-red-50 text-red-600 dark:border-red-900 dark:bg-red-950 dark:text-red-400"
      : "border-zinc-200 bg-white text-zinc-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300";
  return (
    <span className={`rounded-md border px-1.5 py-0.5 font-mono text-[11px] tabular-nums ${toneClass}`}>
      {children}
    </span>
  );
}

function CaliperMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path fill="currentColor" d="M1 2h5v1.5H2.5v9H6V14H1V2zm14 0h-5v1.5h3.5v9H10V14h5V2z" />
      <path fill="currentColor" d="M7.25 7h1.5v2h-1.5z" />
    </svg>
  );
}
