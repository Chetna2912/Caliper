"use client";

import {
  AlertCircle,
  ArrowDownRight,
  BarChart3,
  Check,
  Circle,
  CircleCheck,
  Clock3,
  Code2,
  Database,
  FileCheck2,
  GitCompare,
  LockKeyhole,
  ShieldCheck,
  Table2,
  Terminal,
  XCircle,
} from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef } from "react";
import { align, cellRowIndex, type AlignedRow } from "../../lib/diff";
import {
  categoryLabel,
  layerLabel,
  metric,
  money,
} from "../../lib/format";
import type {
  Checks,
  EDASummary,
  FixtureSummary,
  Metrics,
  Telemetry,
  Ticket,
  Verification,
  WorkbenchState,
} from "../../lib/types";

type TabId = "manifest" | "diff" | "eda" | "logs";

export function Canvas({
  tab,
  onTab,
  metrics,
  verification,
  tickets,
  selectedTicket,
  onSelectTicket,
  eda,
  diff,
  logs,
  focusCell,
  telemetry,
  control,
  runStatus,
}: {
  tab: TabId;
  onTab: (tab: TabId) => void;
  metrics: Metrics | null;
  verification: Verification | null;
  tickets: Ticket[];
  selectedTicket: string | null;
  onSelectTicket: (id: string) => void;
  eda: EDASummary | null;
  diff: { original: string; patched: string; protected_tests: string } | null;
  logs: string[];
  focusCell: string | null;
  telemetry: Telemetry | null;
  control: FixtureSummary | null;
  runStatus: WorkbenchState["status"];
}) {
  const checks = verification?.checks;
  const tabs: { id: TabId; label: string; count?: number; icon: ReactNode }[] = [
    { id: "manifest", label: "Risk manifest", count: tickets.length, icon: <ShieldCheck size={16} /> },
    { id: "diff", label: "Code diff", icon: <GitCompare size={16} /> },
    { id: "eda", label: "Data profile", icon: <Table2 size={16} /> },
    { id: "logs", label: "Execution logs", count: logs.length, icon: <Terminal size={16} /> },
  ];

  return (
    <main className="workspace-main">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Notebook integrity review</p>
          <h1 className="page-title">Model health overview</h1>
          <p className="page-description">
            Find leakage, repair the evaluation protocol, and verify the notebook end to end.
          </p>
        </div>
        <RunState status={runStatus} />
      </div>

      <div className="overview-grid">
        <Trajectory metrics={metrics} verified={verification?.status === "passed"} control={control} />
        <AucGauge metrics={metrics} />
        <Harness checks={checks} />
      </div>

      <Verdict tickets={tickets} metrics={metrics} verified={verification?.status === "passed"} />
      <Ledger telemetry={telemetry} />

      <section className="tab-panel" aria-label="Analysis details">
        <div className="tab-bar" role="tablist" aria-label="Analysis views">
          {tabs.map(({ id, label, count, icon }) => (
            <button
              key={id}
              id={`tab-${id}`}
              type="button"
              role="tab"
              aria-selected={tab === id}
              aria-controls={`panel-${id}`}
              onClick={() => onTab(id)}
              className={`tab-button ${tab === id ? "is-active" : ""}`}
            >
              {icon}
              {label}
              {count != null && <span className="tab-count">{count}</span>}
            </button>
          ))}
        </div>
        <div
          id={`panel-${tab}`}
          role="tabpanel"
          aria-labelledby={`tab-${tab}`}
          className="tab-content"
          tabIndex={0}
        >
          {tab === "manifest" && (
            <RiskTable tickets={tickets} selected={selectedTicket} onSelect={onSelectTicket} />
          )}
          {tab === "diff" && <DiffView diff={diff} focusCell={focusCell} />}
          {tab === "eda" && <EdaTable eda={eda} />}
          {tab === "logs" && <LogPane logs={logs} testOutput={verification?.test_output} />}
        </div>
      </section>
    </main>
  );
}

function RunState({ status }: { status: WorkbenchState["status"] }) {
  const labels: Record<WorkbenchState["status"], string> = {
    idle: "Ready to analyze",
    queued: "Run queued",
    running: "Analysis in progress",
    passed: "Verification passed",
    failed: "Verification failed",
    cancelled: "Run cancelled",
  };
  const icon =
    status === "passed" ? (
      <Check size={14} />
    ) : status === "failed" ? (
      <AlertCircle size={14} />
    ) : status === "running" || status === "queued" ? (
      <span className="live-dot" />
    ) : (
      <Circle size={12} />
    );
  return (
    <div className={`run-state is-${status}`} role="status" aria-live="polite">
      {icon}
      {labels[status]}
    </div>
  );
}

function Card({
  title,
  subtitle,
  icon,
  children,
}: {
  title: string;
  subtitle: string;
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel-card">
      <div className="card-heading">
        <div>
          <h2 className="card-title">{title}</h2>
          <p className="card-subtitle">{subtitle}</p>
        </div>
        <span className="card-icon" aria-hidden="true">{icon}</span>
      </div>
      {children}
    </section>
  );
}

function Trajectory({
  metrics,
  verified,
  control,
}: {
  metrics: Metrics | null;
  verified: boolean;
  control: FixtureSummary | null;
}) {
  const values = [
    metrics?.contaminated_cv ?? null,
    metrics?.honest_baseline_cv ?? null,
    metrics?.optimized_cv ?? null,
  ];
  const showDrop = Boolean(metrics?.show_drop);
  const replay = metrics?.contaminated_cv_source === "replay";
  const points = values
    .map((value, index) => {
      if (value == null || !Number.isFinite(value)) return null;
      const x = 26 + index * 119;
      const normalized = Math.min(1, Math.max(0, value));
      const y = 72 - normalized * 48;
      return `${x},${y}`;
    })
    .filter((point): point is string => point != null);

  return (
    <Card
      title="Cross-validation trajectory"
      subtitle={`Evaluation score · ${metrics?.metric_name ?? "ROC AUC"}`}
      icon={<BarChart3 size={17} />}
    >
      <div className="metric-grid">
        <NumberBlock
          label="Contaminated"
          value={metric(metrics?.contaminated_cv)}
          className={showDrop ? "is-negative" : ""}
          note={replay ? "Replayed protocol" : "Original score"}
        />
        <NumberBlock
          label="Honest baseline"
          value={metric(metrics?.honest_baseline_cv)}
          className="is-accent"
          note="After leakage removal"
        />
        <NumberBlock
          label={verified ? "Verified model" : "Optimized model"}
          value={metric(metrics?.optimized_cv)}
          className={verified ? "is-positive" : "is-accent"}
          note={metrics?.optimized_model || (verified ? "Verification passed" : "Verification not passed yet")}
        />
      </div>
      <TrajectoryChart values={values} verified={verified} />
      <p className={`metric-footnote ${showDrop ? "is-warning" : ""}`}>
        {showDrop ? (
          <><ArrowDownRight size={14} aria-hidden="true" /> Expected score correction after removing post-outcome leakage.</>
        ) : metrics ? (
          <><CircleCheck size={14} aria-hidden="true" /> {verified ? "Notebook passed the verification gate." : "Scores update as the honest-reset stage completes."}</>
        ) : (
          <><Clock3 size={14} aria-hidden="true" /> Scores appear after the honest-reset stage.</>
        )}
      </p>
      {control && (
        <p className="reference-note">
          {control.fixture_id === "clean_baseline" ? "Clean control" : "Sabotaged reference"} ·{" "}
          {metric(control.contaminated_cv)} → {metric(control.honest_baseline_cv)} →{" "}
          {metric(control.optimized_cv)} · adversarial {metric(control.adversarial_auc_before)} →{" "}
          {metric(control.adversarial_auc_after)}
        </p>
      )}
    </Card>
  );
}

function TrajectoryChart({ values, verified }: { values: Array<number | null>; verified: boolean }) {
  const points = values
    .map((value, index) => {
      if (value == null || !Number.isFinite(value)) return null;
      const x = 26 + index * 119;
      const y = 72 - Math.min(1, Math.max(0, value)) * 48;
      return { x, y, index };
    })
    .filter((point): point is { x: number; y: number; index: number } => point != null);
  const labels = ["Contaminated", "Honest reset", verified ? "Verified" : "Optimized"];
  return (
    <svg
      className="trajectory-chart"
      viewBox="0 0 300 102"
      role="img"
      aria-label={`Cross-validation scores: ${labels.map((label, index) => `${label} ${metric(values[index])}`).join(", ")}`}
    >
      <line className="chart-gridline" x1="20" y1="27" x2="280" y2="27" />
      <line className="chart-gridline" x1="20" y1="51" x2="280" y2="51" />
      <line className="chart-gridline" x1="20" y1="75" x2="280" y2="75" />
      {points.length > 1 && (
        <polyline className="chart-line" points={points.map(({ x, y }) => `${x},${y}`).join(" ")} />
      )}
      {points.map(({ x, y, index }) => (
        <circle
          key={index}
          className={`chart-point ${index === 0 ? "is-contaminated" : index === 1 || !verified ? "is-honest" : "is-verified"}`}
          cx={x}
          cy={y}
          r="4.5"
        >
          <title>{`${labels[index]}: ${metric(values[index])}`}</title>
        </circle>
      ))}
      <text x="26" y="96" textAnchor="middle">Original</text>
      <text x="145" y="96" textAnchor="middle">Honest reset</text>
      <text x="264" y="96" textAnchor="middle">{verified ? "Verified" : "Optimized"}</text>
    </svg>
  );
}

function NumberBlock({
  label,
  value,
  className = "",
  note,
}: {
  label: string;
  value: string;
  className?: string;
  note: string;
}) {
  return (
    <div className="min-w-0">
      <span className="metric-label">{label}</span>
      <span className={`metric-value ${value === "—" ? "is-empty" : className}`}>{value}</span>
      <span className="metric-note" title={note}>{note}</span>
    </div>
  );
}

function AucGauge({ metrics }: { metrics: Metrics | null }) {
  const before = metrics?.adversarial_auc_before ?? null;
  const after = metrics?.adversarial_auc_after ?? null;
  const features = metrics?.top_drifting_features ?? [];
  return (
    <Card
      title="Dataset shift signal"
      subtitle="Adversarial validation · AUC"
      icon={<ArrowDownRight size={17} />}
    >
      <AucChart before={before} after={after} />
      <div className="auc-legend">
        <span className="legend-item"><i className="legend-dot is-before" /> Before {metric(before)}</span>
        <span className="legend-item"><i className="legend-dot is-after" /> After {metric(after)}</span>
      </div>
      <div className="feature-list" aria-label="Top splitting features">
        {features.slice(0, 3).map((feature) => (
          <span key={feature.name} className="feature-chip" title={`Importance share ${feature.share.toFixed(2)}`}>
            {feature.name}<strong>{feature.share.toFixed(2)}</strong>
          </span>
        ))}
        {!features.length && <span className="metric-note">Top splitting features appear after the shift probe.</span>}
      </div>
      {(metrics?.ablations ?? []).length > 0 && (
        <p className="reference-note">
          Drop-one ablation ·{" "}
          {metrics?.ablations.map((row) => `${row.name} ${metric(row.auc_without)} (Δ ${metric(row.drop)})`).join(" · ")}
        </p>
      )}
    </Card>
  );
}

function AucChart({ before, after }: { before: number | null; after: number | null }) {
  const scale = (value: number | null) =>
    value == null ? null : 24 + ((Math.min(1, Math.max(0.5, value)) - 0.5) / 0.5) * 248;
  const beforeX = scale(before);
  const afterX = scale(after);
  return (
    <svg className="auc-chart" viewBox="0 0 300 86" role="img" aria-label={`Adversarial AUC before ${metric(before)} and after ${metric(after)}; 0.5 is random`}>
      <line className="auc-track" x1="24" y1="28" x2="272" y2="28" />
      <line className="auc-track" x1="24" y1="57" x2="272" y2="57" />
      <line className="auc-baseline" x1="24" y1="14" x2="24" y2="70" />
      <text x="24" y="82" textAnchor="middle">0.50</text>
      <text x="272" y="82" textAnchor="middle">1.00</text>
      <text x="0" y="31">Before</text>
      <text x="0" y="60">After</text>
      {beforeX != null && <circle className="auc-before" cx={beforeX} cy="28" r="6"><title>Before: {metric(before)}</title></circle>}
      {afterX != null && <circle className="auc-after" cx={afterX} cy="57" r="6"><title>After: {metric(after)}</title></circle>}
    </svg>
  );
}

function Harness({ checks }: { checks: Checks | undefined }) {
  const rows = [
    ["Restart & run all", checks?.nbclient],
    ["Protected assertions", checks?.protected],
    ["Pre-split contamination", checks?.presplit],
    ["Schema validation", checks?.pandera],
  ] as const;
  return (
    <Card
      title="Verification gate"
      subtitle="Independent checks before export"
      icon={<FileCheck2 size={17} />}
    >
      <ul className="check-list">
        {rows.map(([label, status]) => (
          <li key={label} className="check-row">
            <span className="check-label">
              <StatusIcon status={status ?? "pending"} />
              {label}
            </span>
            <StatusChip status={status ?? "pending"} />
          </li>
        ))}
      </ul>
    </Card>
  );
}

function StatusIcon({ status }: { status: string }) {
  const className = `check-icon ${status === "passed" ? "is-passed" : status === "failed" ? "is-failed" : ""}`;
  if (status === "passed") return <CircleCheck size={16} className={className} />;
  if (status === "failed") return <XCircle size={16} className={className} />;
  return <Circle size={16} className={className} />;
}

function StatusChip({ status }: { status: string }) {
  return <span className={`check-status is-${status}`}>{status}</span>;
}

function Verdict({
  tickets,
  metrics,
  verified,
}: {
  tickets: Ticket[];
  metrics: Metrics | null;
  verified: boolean;
}) {
  if (!metrics || metrics.optimized_cv == null) return null;
  const leakage = metrics.leakage_cols?.length ?? 0;
  const model = metrics.optimized_model || "pipeline";
  const summary = [
    `${tickets.length} risk ticket${tickets.length === 1 ? "" : "s"} identified.`,
    leakage ? `${leakage} post-outcome column${leakage === 1 ? "" : "s"} excluded.` : "No post-outcome columns.",
    `${verified ? "Verified" : "Scored"} ${model} at ${metric(metrics.optimized_cv)}.`,
    `Adversarial AUC ${metric(metrics.adversarial_auc_after)}.`,
  ].join(" ");
  return (
    <div className="verdict-banner" role="status">
      <span className="verdict-icon" aria-hidden="true">{verified ? <ShieldCheck size={17} /> : <AlertCircle size={17} />}</span>
      <span><strong>{verified ? "Verification complete." : "Evaluation summary."}</strong> {summary}</span>
    </div>
  );
}

function Ledger({ telemetry }: { telemetry: Telemetry | null }) {
  const rows = telemetry?.routing ?? [];
  if (!rows.length) return null;
  return (
    <section className="ledger-card" aria-label="Control plane usage">
      <div className="ledger-heading">
        <h2>Model usage</h2>
        <span className="metric-note">Control-plane calls · {rows.length}</span>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Role</th>
              <th>Model</th>
              <th>Input</th>
              <th>Output</th>
              <th>Cache read</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.role}-${row.model}`}>
                <td>{row.role}</td>
                <td>{row.model}</td>
                <td>{row.input_tokens.toLocaleString()}</td>
                <td>{row.output_tokens.toLocaleString()}</td>
                <td>{row.cache_read_tokens.toLocaleString()}</td>
                <td>{money(row.usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function RiskTable({
  tickets,
  selected,
  onSelect,
}: {
  tickets: Ticket[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  if (!tickets.length) {
    return (
      <Empty
        icon={<ShieldCheck size={20} />}
        title="No risk findings yet"
        copy="Run verification to inspect notebook cells for leakage and evaluation risks."
      />
    );
  }
  return (
    <div className="table-scroll">
      <table className="data-table risk-table">
        <thead>
          <tr>
            <th>Severity</th>
            <th>Finding</th>
            <th>Cell</th>
            <th>Detection</th>
            <th>Evidence</th>
            <th>Recommended fix</th>
          </tr>
        </thead>
        <tbody>
          {tickets.map((ticket) => (
            <tr
              key={ticket.id}
              className={`risk-row ${selected === ticket.id ? "is-selected" : ""}`}
              onClick={() => onSelect(ticket.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(ticket.id);
                }
              }}
              tabIndex={0}
              aria-selected={selected === ticket.id}
              aria-label={`${ticket.severity} ${categoryLabel(ticket.category)} in ${ticket.cell_id}`}
            >
              <td><span className={`severity-badge ${severityClassName(ticket.severity)}`}>{ticket.severity}</span></td>
              <td>{categoryLabel(ticket.category)}</td>
              <td><span className="cell-reference">{ticket.cell_id}:{ticket.line_range.start}</span></td>
              <td><span className="layer-badge">{layerLabel(ticket.detection_layer)}</span></td>
              <td><div className="evidence-copy">{ticket.evidence}</div></td>
              <td>{ticket.remediation}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function severityClassName(severity: string): string {
  if (severity === "critical") return "is-critical";
  if (severity === "high" || severity === "medium") return `is-${severity}`;
  return "";
}

function DiffView({
  diff,
  focusCell,
}: {
  diff: { original: string; patched: string; protected_tests: string } | null;
  focusCell: string | null;
}) {
  const rows = useMemo(() => (diff ? align(diff.original, diff.patched) : []), [diff]);
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!focusCell || !scroller.current) return;
    const index = cellRowIndex(rows, focusCell);
    if (index < 0) return;
    scroller.current.querySelector(`[data-row="${index}"]`)?.scrollIntoView({ block: "center" });
  }, [focusCell, rows]);

  if (!diff) {
    return (
      <Empty
        icon={<GitCompare size={20} />}
        title="Code comparison will appear here"
        copy="The original and patched py:percent notebooks are shown side by side after the repair stage."
      />
    );
  }

  const focus = focusSpan(rows, focusCell);
  return (
    <div className="diff-view">
      <div className="diff-toolbar">
        <span>Notebook patch</span>
        <span className="diff-legend">
          <span><i className="is-removed" /> Removed</span>
          <span><i className="is-added" /> Added</span>
        </span>
      </div>
      <div className="diff-columns">
        <div>Original py:percent</div>
        <div>Patched py:percent</div>
      </div>
      <div ref={scroller} className="diff-scroll">
        {rows.map((row, index) => (
          <div
            key={index}
            data-row={index}
            className={`diff-row ${focus.has(index) ? "is-focused" : ""}`}
          >
            <DiffCell line={row.left} side="left" />
            <DiffCell line={row.right} side="right" />
          </div>
        ))}
      </div>
      <details className="protected-details">
        <summary>
          <LockKeyhole size={15} />
          PROTECTED test harness
          <span>Locked · executed inside the sandbox</span>
        </summary>
        <pre>{diff.protected_tests}</pre>
      </details>
    </div>
  );
}

function DiffCell({ line, side }: { line: AlignedRow["left"]; side: "left" | "right" }) {
  const isRemoved = line.mark === "del" && side === "left";
  const isAdded = line.mark === "add" && side === "right";
  return (
    <div className={`diff-cell ${isRemoved ? "is-removed" : ""} ${isAdded ? "is-added" : ""}`}>
      <span className="diff-line-no">{line.no ?? ""}</span>
      <span className="diff-code">{line.text || " "}</span>
    </div>
  );
}

function focusSpan(rows: AlignedRow[], cellId: string | null): Set<number> {
  if (!cellId) return new Set();
  const start = cellRowIndex(rows, cellId);
  if (start < 0) return new Set();
  const indexes = new Set<number>([start]);
  for (let index = start + 1; index < rows.length; index += 1) {
    const text = `${rows[index].left.text}\n${rows[index].right.text}`;
    if (text.includes("# %%") && !text.includes(cellId)) break;
    indexes.add(index);
  }
  return indexes;
}

function EdaTable({ eda }: { eda: EDASummary | null }) {
  if (!eda) {
    return (
      <Empty
        icon={<Database size={20} />}
        title="Dataset profile appears after ingestion"
        copy="Review dimensions, missing values, distributions, and schema flags as soon as the EDA stage completes."
      />
    );
  }
  return (
    <div>
      <div className="eda-summary">
        <Stat label="Rows" value={eda.n_rows.toLocaleString("en-US")} />
        <Stat label="Columns" value={String(eda.n_cols)} />
        <Stat label="Duplicate rows" value={eda.duplicate_rows.toLocaleString("en-US")} />
        <Stat label="Target positive rate" value={eda.target_positive_rate == null ? "—" : eda.target_positive_rate.toFixed(3)} />
      </div>
      <div className="table-scroll">
        <table className="data-table eda-table">
          <thead>
            <tr>
              <th>Column</th>
              <th>Type</th>
              <th>Missing %</th>
              <th>Unique values</th>
              <th>Distribution</th>
              <th>Signal</th>
            </tr>
          </thead>
          <tbody>
            {eda.columns.map((column) => (
              <tr key={column.name}>
                <td><span className="column-name">{column.name}</span></td>
                <td><span className="column-type">{column.dtype}</span></td>
                <td>{column.null_pct.toFixed(2)}%</td>
                <td>{column.cardinality.toLocaleString("en-US")}</td>
                <td><MiniHist bins={column.histogram} /></td>
                <td>
                  {column.flag ? (
                    <span className={`flag-badge ${column.flag === "leakage" ? "is-leakage" : ["non-monotonic", "drift", "nulls"].includes(column.flag) ? "is-warning" : ""}`}>
                      {column.flag}
                    </span>
                  ) : <span className="metric-note">—</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="protected-details">
        <summary><Database size={15} /> Full profiling summary</summary>
        <pre className="skim-output">{eda.skim_text || "Profiling produced no additional text."}</pre>
      </details>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat-card">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

function MiniHist({ bins }: { bins: number[] }) {
  if (!bins.length) return <span className="metric-note">—</span>;
  const max = Math.max(...bins, 1);
  return (
    <div className="histogram" role="img" aria-label={`Distribution histogram with ${bins.length} bins`}>
      {bins.map((bin, index) => (
        <span key={index} style={{ height: `${Math.max(8, (bin / max) * 100)}%` }} />
      ))}
    </div>
  );
}

function LogPane({ logs, testOutput }: { logs: string[]; testOutput?: string }) {
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [logs.length]);

  return (
    <div className="log-console">
      <div className="log-console-heading">
        <span>Execution trace</span>
        <span>{logs.length} {logs.length === 1 ? "event" : "events"}</span>
      </div>
      <div className="log-console-body" aria-live="polite">
        {logs.length === 0 && (
          <Empty
            icon={<Terminal size={20} />}
            title="Waiting for execution"
            copy="Pipeline events, notebook output, and verification errors stream here."
          />
        )}
        {logs.map((line, index) => {
          const isError = /\b(error|exception|traceback|failed)\b/i.test(line);
          const isWarning = /\b(warning|warn)\b/i.test(line);
          return (
            <div key={`${index}-${line.slice(0, 24)}`} className={`log-line ${isError ? "is-error" : isWarning ? "is-warning" : ""}`}>
              <span className="log-number">{String(index + 1).padStart(2, "0")}</span>
              <span>{line}</span>
            </div>
          );
        })}
        {testOutput && <pre className="log-test-output">{testOutput}</pre>}
        <div ref={bottom} />
      </div>
    </div>
  );
}

function Empty({ icon, title, copy }: { icon: ReactNode; title: string; copy: string }) {
  return (
    <div className="empty-state">
      <span className="empty-state-icon" aria-hidden="true">{icon}</span>
      <span className="empty-state-title">{title}</span>
      <span className="empty-state-copy">{copy}</span>
    </div>
  );
}
