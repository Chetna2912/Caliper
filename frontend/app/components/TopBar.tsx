"use client";

import { Activity, Crosshair, Download, Moon, ShieldCheck, Sun } from "lucide-react";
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
    <header className="topbar">
      <div className="brand-cluster">
        <span className="brand-logo" aria-hidden="true">
          <Crosshair size={19} strokeWidth={2} />
        </span>
        <span className="brand-name">Caliper</span>
        <span className="topbar-divider" aria-hidden="true" />
        <span className="notebook-badge" title={notebookName || "No notebook selected"}>
          <Activity size={15} aria-hidden="true" />
          <span>{notebookName || "No notebook selected"}</span>
        </span>
      </div>
      <div className="trust-cluster" aria-label="Execution security">
        <span className="security-pill is-good" title={sandbox}>
          <span className="trust-dot" aria-hidden="true" />
          Isolated execution
        </span>
        <span className={`security-pill ${keysOk ? "is-good" : "is-danger"}`} title="Provider credentials are stripped from sandbox processes">
          <ShieldCheck size={14} aria-hidden="true" />
          {keysOk ? "Keys stripped" : "Key exposure"}
        </span>
      </div>
      <div className="telemetry-strip" aria-label="Model usage">
        <div className="telemetry-item">
          <span className="telemetry-label">Model route</span>
          <span className="telemetry-value">Haiku → Sonnet</span>
        </div>
        <div className="telemetry-item">
          <span className="telemetry-label">Cache hit</span>
          <span className="telemetry-value">{hit}</span>
        </div>
        <div className="telemetry-item">
          <span className="telemetry-label">Run cost</span>
          <span className="telemetry-value">{cost}</span>
        </div>
      </div>
      <div className="topbar-actions">
        <button
          type="button"
          onClick={toggleTheme}
          aria-label="Toggle color theme"
          title="Toggle color theme"
          className="icon-button"
        >
          <Sun className="hidden dark:block" size={17} />
          <Moon className="dark:hidden" size={17} />
        </button>
        {downloadReady && runId ? (
          <a
            href={`${API_BASE}/api/runs/${runId}/download`}
            className="button button-primary button-small"
          >
            <Download size={15} />
            <span>Download notebook</span>
          </a>
        ) : (
          <button type="button" className="button button-secondary button-small" disabled title="Available after verification">
            <Download size={15} />
            <span>Download notebook</span>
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
