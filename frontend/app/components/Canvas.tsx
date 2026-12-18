"use client";

import { Lock } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef } from "react";
import { align, cellRowIndex, type AlignedRow } from "../../lib/diff";
import {
  categoryLabel,
  chipCritical,
  chipPass,
  flagClass,
  layerLabel,
  metric,
  money,
  severityClass,
  textCritical,
  textPass,
  textWarning,
} from "../../lib/format";
import type { Checks, EDASummary, FixtureSummary, Metrics, Telemetry, Ticket, Verification } from "../../lib/types";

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
}) {
  const checks = verification?.checks;
  return (
    <div className="flex min-w-0 flex-col bg-zinc-50 dark:bg-zinc-950 min-[1100px]:min-h-0 min-[1100px]:flex-1 min-[1100px]:overflow-auto">
      <div className="grid grid-cols-1 gap-4 p-4 min-[1280px]:grid-cols-3">
        <Trajectory metrics={metrics} verified={verification?.status === "passed"} control={control} />
        <AucGauge metrics={metrics} />
        <Harness checks={checks} />
      </div>
      <Verdict tickets={tickets} metrics={metrics} verified={verification?.status === "passed"} />
      <Ledger telemetry={telemetry} />
      <div className="sticky top-0 z-10 flex items-end gap-4 overflow-x-auto border-b border-zinc-200 bg-zinc-50 px-4 dark:border-zinc-800 dark:bg-zinc-950">
        {(
          [
            ["manifest", "Risk Manifest"],
            ["diff", "Cell Diff"],
            ["eda", "EDA & Schema"],
            ["logs", "Execution Logs"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => onTab(id)}
            className={`whitespace-nowrap border-b-2 px-1 pb-2 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-zinc-900 dark:focus-visible:outline-zinc-100 ${
              tab === id
                ? "border-zinc-900 text-zinc-950 dark:border-zinc-100 dark:text-zinc-50"
                : "border-transparent text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-4">
        {tab === "manifest" ? (
          <RiskTable tickets={tickets} selected={selectedTicket} onSelect={onSelectTicket} />
        ) : null}
        {tab === "diff" ? <DiffView diff={diff} focusCell={focusCell} /> : null}
        {tab === "eda" ? <EdaTable eda={eda} /> : null}
        {tab === "logs" ? <LogPane logs={logs} testOutput={verification?.test_output} /> : null}
      </div>
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <h2 className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-500 dark:text-zinc-400">{title}</h2>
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
  const showDrop = Boolean(metrics?.show_drop);
  const replay = metrics?.contaminated_cv_source === "replay";
  return (
    <Card title="Honest Reset CV Trajectory">
      <div className="mt-4 grid grid-cols-3 gap-3">
        <NumberBlock
          label="Contaminated CV"
          value={metric(metrics?.contaminated_cv)}
          className={showDrop ? `${textCritical} line-through decoration-red-600 dark:decoration-red-400` : "text-zinc-950 dark:text-zinc-50"}
          note={replay ? "Replayed protocol" : undefined}
        />
        <NumberBlock
          label="Honest Reset CV"
          value={metric(metrics?.honest_baseline_cv)}
          className={textWarning}
        />
        <NumberBlock
          label="Verified Pipeline CV"
          value={metric(metrics?.optimized_cv)}
          className={verified ? textPass : "text-zinc-950 dark:text-zinc-50"}
          note={metrics?.optimized_model || undefined}
        />
      </div>
      <p className={`mt-3 text-[12px] ${textWarning}`}>
        {showDrop
          ? "Expected drop after removing post-outcome leakage"
          : metrics
            ? "No post-outcome leakage on the scored protocol"
            : "Scores appear after the honest-reset stage"}
      </p>
      {control ? (
        <p className="mt-3 border-t border-zinc-200 pt-3 font-mono text-[11px] tabular-nums text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">
          {control.fixture_id === "clean_baseline" ? "Clean control" : "Sabotaged reference"} {metric(control.contaminated_cv)} →{" "}
          {metric(control.honest_baseline_cv)} → {metric(control.optimized_cv)} · adv {metric(control.adversarial_auc_before)} →{" "}
          {metric(control.adversarial_auc_after)}
        </p>
      ) : null}
    </Card>
  );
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
  const sentence = [
    `${tickets.length} risk ticket${tickets.length === 1 ? "" : "s"}.`,
    leakage ? `Leakage locked (${leakage} column${leakage === 1 ? "" : "s"}).` : "No post-outcome columns.",
    `${verified ? "Verified" : "Scored"} ${model} ${metric(metrics.optimized_cv)}.`,
    `Adversarial AUC ${metric(metrics.adversarial_auc_after)}.`,
  ].join(" ");
  return <p className="px-4 pb-3 text-[13px] text-zinc-950 dark:text-zinc-50">{sentence}</p>;
}

function Ledger({ telemetry }: { telemetry: Telemetry | null }) {
  const rows = telemetry?.routing ?? [];
  if (!rows.length) return null;
  return (
    <div className="mx-4 mb-4 overflow-x-auto rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="border-b border-zinc-200 px-3 py-2 text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
        Control-plane calls
      </div>
      <table className="w-full min-w-[640px] border-collapse text-left">
        <thead>
          <tr className="border-b border-zinc-200 text-[11px] uppercase tracking-[0.08em] text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
            <th className="px-3 py-2 font-medium">Role</th>
            <th className="px-3 py-2 font-medium">Model</th>
            <th className="px-3 py-2 font-medium">In</th>
            <th className="px-3 py-2 font-medium">Out</th>
            <th className="px-3 py-2 font-medium">Cache read</th>
            <th className="px-3 py-2 font-medium">USD</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.role}-${row.model}`} className="border-b border-zinc-200 last:border-b-0 dark:border-zinc-800">
              <td className="px-3 py-2 font-mono text-[12px] text-zinc-950 dark:text-zinc-50">{row.role}</td>
              <td className="px-3 py-2 font-mono text-[12px] text-zinc-600 dark:text-zinc-400">{row.model}</td>
              <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{row.input_tokens}</td>
              <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{row.output_tokens}</td>
              <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{row.cache_read_tokens}</td>
              <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{money(row.usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NumberBlock({
  label,
  value,
  className,
  note,
}: {
  label: string;
  value: string;
  className: string;
  note?: string;
}) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] leading-4 text-zinc-500 dark:text-zinc-400">{label}</div>
      <div className={`mt-1 font-mono text-2xl leading-none tabular-nums tracking-tight min-[1440px]:text-[28px] ${className}`}>
        {value}
      </div>
      {note ? <div className="mt-1 font-mono text-[11px] text-zinc-500 dark:text-zinc-400">{note}</div> : null}
    </div>
  );
}

function AucGauge({ metrics }: { metrics: Metrics | null }) {
  const before = metrics?.adversarial_auc_before ?? null;
  const after = metrics?.adversarial_auc_after ?? null;
  return (
    <Card title="Adversarial Validation AUC">
      <div className="mt-4">
        <div className="relative h-3">
          <div className="absolute inset-x-0 top-1 h-px bg-zinc-200 dark:bg-zinc-700" />
          {before != null ? <Marker value={before} tone="before" /> : null}
          {after != null ? <Marker value={after} tone="after" /> : null}
        </div>
        <div className="mt-1 flex justify-between font-mono text-[10px] tabular-nums text-zinc-400">
          <span>0.50</span>
          <span>1.00</span>
        </div>
        <div className="mt-3 flex gap-4 font-mono text-[11px] tabular-nums text-zinc-600 dark:text-zinc-400">
          <span>
            Before <span className={textCritical}>{metric(before)}</span>
          </span>
          <span>
            After <span className={textPass}>{metric(after)}</span>
          </span>
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {(metrics?.top_drifting_features ?? []).slice(0, 3).map((feature) => (
            <span
              key={feature.name}
              className={`rounded-md border px-1.5 py-0.5 font-mono text-[11px] ${chipCritical}`}
            >
              {feature.name} {feature.share.toFixed(2)}
            </span>
          ))}
          {!metrics?.top_drifting_features?.length ? (
            <span className="text-[12px] text-zinc-500 dark:text-zinc-400">Top splitting features land here.</span>
          ) : null}
        </div>
        {(metrics?.ablations ?? []).length ? (
          <p className="mt-3 font-mono text-[11px] tabular-nums text-zinc-600 dark:text-zinc-400">
            Drop-one{" "}
            {metrics?.ablations.map((row) => `${row.name} ${metric(row.auc_without)} (Δ ${metric(row.drop)})`).join(" · ")}
          </p>
        ) : null}
      </div>
    </Card>
  );
}

function Marker({ value, tone }: { value: number; tone: "before" | "after" }) {
  const clamped = Math.min(1, Math.max(0.5, value));
  const left = `${((clamped - 0.5) / 0.5) * 100}%`;
  const color = tone === "before" ? "bg-red-600 dark:bg-red-500" : "bg-green-700 dark:bg-green-500";
  return (
    <div className="absolute top-0 h-3 w-px" style={{ left }}>
      <div className={`h-3 w-px ${color}`} />
    </div>
  );
}

function Harness({ checks }: { checks: Checks | undefined }) {
  const rows = [
    ["Restart & Run All (nbclient)", checks?.nbclient],
    ["PROTECTED Pytest Assertions", checks?.protected],
    ["Pre-Split Contamination = 0", checks?.presplit],
    ["Pandera/Schema Check", checks?.pandera],
  ] as const;
  return (
    <Card title="Verification & Harness Gate">
      <ul className="mt-3 divide-y divide-zinc-200 border-t border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {rows.map(([label, status]) => (
          <li key={label} className="flex items-center justify-between gap-3 py-2 text-[13px]">
            <span className="min-w-0 text-zinc-950 dark:text-zinc-50">{label}</span>
            <StatusChip status={status ?? "pending"} />
          </li>
        ))}
      </ul>
    </Card>
  );
}

function StatusChip({ status }: { status: string }) {
  const cls =
    status === "passed" ? chipPass : status === "failed" ? chipCritical : "border-zinc-200 bg-zinc-50 text-zinc-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400";
  return <span className={`rounded-md border px-1.5 py-0.5 font-mono text-[11px] ${cls}`}>{status}</span>;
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
    return <Empty>No risk tickets yet.</Empty>;
  }
  return (
    <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <table className="w-full min-w-[720px] border-collapse text-left">
        <thead>
          <tr className="border-b border-zinc-200 text-[11px] uppercase tracking-[0.08em] text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
            <th className="px-3 py-2 font-medium">Severity</th>
            <th className="px-3 py-2 font-medium">Category</th>
            <th className="px-3 py-2 font-medium">Cell</th>
            <th className="px-3 py-2 font-medium">Layer</th>
            <th className="px-3 py-2 font-medium">Evidence</th>
            <th className="px-3 py-2 font-medium">Applied Fix</th>
          </tr>
        </thead>
        <tbody>
          {tickets.map((ticket) => (
            <tr
              key={ticket.id}
              onClick={() => onSelect(ticket.id)}
              className={`cursor-pointer border-b border-zinc-200 align-top last:border-b-0 dark:border-zinc-800 ${
                selected === ticket.id ? "bg-zinc-100 dark:bg-zinc-800" : "hover:bg-zinc-50 dark:hover:bg-zinc-800"
              }`}
            >
              <td className="px-3 py-2">
                <span className={`rounded-md border px-1.5 py-0.5 font-mono text-[11px] ${severityClass(ticket.severity)}`}>
                  {ticket.severity}
                </span>
              </td>
              <td className="px-3 py-2 text-[12px] text-zinc-700 dark:text-zinc-300">{categoryLabel(ticket.category)}</td>
              <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{ticket.cell_id}</td>
              <td className="px-3 py-2">
                <span className="rounded-md border border-zinc-200 px-1.5 py-0.5 font-mono text-[11px] text-zinc-600 dark:border-zinc-700 dark:text-zinc-300">
                  {layerLabel(ticket.detection_layer)}
                </span>
              </td>
              <td className="max-w-[360px] px-3 py-2 font-mono text-[11px] leading-5 text-zinc-600 dark:text-zinc-400">
                <span className="line-clamp-4 whitespace-pre-wrap">{ticket.evidence}</span>
              </td>
              <td className="max-w-[280px] px-3 py-2 text-[12px] leading-5 text-zinc-700 dark:text-zinc-300">{ticket.remediation}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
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
    const node = scroller.current.querySelector(`[data-row="${index}"]`);
    node?.scrollIntoView({ block: "center" });
  }, [focusCell, rows]);
  if (!diff) return <Empty>The py:percent diff appears after the patcher runs.</Empty>;
  const focus = focusSpan(rows, focusCell);
  return (
    <div className="overflow-hidden rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="grid grid-cols-2 border-b border-zinc-200 text-[11px] uppercase tracking-[0.08em] text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
        <div className="border-r border-zinc-200 px-3 py-2 dark:border-zinc-800">Original py:percent</div>
        <div className="px-3 py-2">Patched py:percent</div>
      </div>
      <div ref={scroller} className="max-h-[560px] overflow-auto">
        {rows.map((row, index) => (
          <div
            key={index}
            data-row={index}
            className={`grid grid-cols-2 border-b border-zinc-100 font-mono text-[12px] leading-5 dark:border-zinc-800 ${
              focus.has(index) ? "border-l-2 border-l-zinc-900 dark:border-l-zinc-100" : ""
            }`}
          >
            <DiffCell line={row.left} side="left" />
            <DiffCell line={row.right} side="right" />
          </div>
        ))}
      </div>
      <details className="border-t border-zinc-200 dark:border-zinc-800">
        <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-[13px] text-zinc-950 dark:text-zinc-50">
          <Lock strokeWidth={1.5} size={14} />
          PROTECTED Test Harness
          <span className="font-mono text-[11px] text-zinc-500 dark:text-zinc-400">locked · executed inside the sandbox</span>
        </summary>
        <pre className="max-h-64 overflow-auto border-t border-zinc-200 bg-zinc-50 p-3 font-mono text-[12px] leading-5 text-zinc-800 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200">
          {diff.protected_tests}
        </pre>
      </details>
    </div>
  );
}

function DiffCell({ line, side }: { line: AlignedRow["left"]; side: "left" | "right" }) {
  const wash =
    line.mark === "del" && side === "left"
      ? "bg-[#FEF2F2] dark:bg-[#3A1C1C]"
      : line.mark === "add" && side === "right"
        ? "bg-[#F0FDF4] dark:bg-[#132A1C]"
        : "bg-white dark:bg-zinc-900";
  return (
    <div className={`flex min-w-0 border-r border-zinc-100 dark:border-zinc-800 ${wash}`}>
      <span className="w-10 shrink-0 select-none px-2 text-right font-mono text-[11px] tabular-nums text-zinc-400">
        {line.no ?? ""}
      </span>
      <span className="min-w-0 flex-1 whitespace-pre px-2 text-zinc-950 dark:text-zinc-50">{line.text || " "}</span>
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
  if (!eda) return <Empty>DuckDB and skimpy output appears after the EDA stage.</Empty>;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-4">
        <Stat label="Rows" value={eda.n_rows.toLocaleString("en-US")} />
        <Stat label="Columns" value={String(eda.n_cols)} />
        <Stat label="Duplicate rows" value={String(eda.duplicate_rows)} />
        <Stat
          label="Target rate"
          value={eda.target_positive_rate == null ? "—" : eda.target_positive_rate.toFixed(3)}
        />
      </div>
      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
        <table className="w-full min-w-[640px] border-collapse text-left">
          <thead>
            <tr className="border-b border-zinc-200 text-[11px] uppercase tracking-[0.08em] text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
              <th className="px-3 py-2 font-medium">Column</th>
              <th className="px-3 py-2 font-medium">Dtype</th>
              <th className="px-3 py-2 font-medium">Null %</th>
              <th className="px-3 py-2 font-medium">Cardinality</th>
              <th className="px-3 py-2 font-medium">Distribution</th>
              <th className="px-3 py-2 font-medium">Flag</th>
            </tr>
          </thead>
          <tbody>
            {eda.columns.map((column) => (
              <tr key={column.name} className="border-b border-zinc-200 last:border-b-0 dark:border-zinc-800">
                <td className="px-3 py-2 font-mono text-[12px] text-zinc-950 dark:text-zinc-50">{column.name}</td>
                <td className="px-3 py-2 font-mono text-[12px] text-zinc-600 dark:text-zinc-400">{column.dtype}</td>
                <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{column.null_pct.toFixed(2)}</td>
                <td className="px-3 py-2 font-mono text-[12px] tabular-nums text-zinc-950 dark:text-zinc-50">{column.cardinality}</td>
                <td className="px-3 py-2">
                  <MiniHist bins={column.histogram} />
                </td>
                <td className="px-3 py-2">
                  {column.flag ? (
                    <span className={`rounded-md border px-1.5 py-0.5 font-mono text-[11px] ${flagClass(column.flag)}`}>
                      {column.flag}
                    </span>
                  ) : (
                    <span className="text-zinc-400">—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <pre className="max-h-48 overflow-auto rounded-lg border border-zinc-200 bg-white p-3 font-mono text-[11px] leading-5 text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400">
        {eda.skim_text || "skimpy produced no text"}
      </pre>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="text-[11px] uppercase tracking-[0.08em] text-zinc-500 dark:text-zinc-400">{label}</div>
      <div className="mt-1 font-mono text-[18px] tabular-nums text-zinc-950 dark:text-zinc-50">{value}</div>
    </div>
  );
}

function MiniHist({ bins }: { bins: number[] }) {
  if (!bins.length) return <span className="text-zinc-400">—</span>;
  const max = Math.max(...bins, 1);
  return (
    <div className="flex h-4 items-end gap-px" aria-hidden="true">
      {bins.map((bin, index) => (
        <span key={index} className="w-1.5 bg-zinc-400 dark:bg-zinc-500" style={{ height: `${Math.max(12, (bin / max) * 100)}%` }} />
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
    <div className="overflow-hidden rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="max-h-[520px] overflow-auto p-3 font-mono text-[12px] leading-5 text-zinc-800 dark:text-zinc-200">
        {logs.length === 0 ? <div className="text-zinc-500 dark:text-zinc-400">Tool calls and tracebacks stream here.</div> : null}
        {logs.map((line, index) => (
          <div key={`${index}-${line.slice(0, 24)}`} className="whitespace-pre-wrap">
            {line}
          </div>
        ))}
        {testOutput ? (
          <div className="mt-3 whitespace-pre-wrap border-t border-zinc-200 pt-3 text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">{testOutput}</div>
        ) : null}
        <div ref={bottom} />
      </div>
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white px-4 py-8 text-[13px] text-zinc-500 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400">{children}</div>
  );
}
