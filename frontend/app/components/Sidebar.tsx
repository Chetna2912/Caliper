"use client";

import { Check, Play } from "lucide-react";
import { chipCritical, chipPass } from "../../lib/format";
import type { OutlineCell, Stage } from "../../lib/types";

export interface FixtureOption {
  id: string;
  label: string;
  detail: string;
  ready: boolean;
}

export function Sidebar({
  fixtures,
  fixtureId,
  notebookFile,
  datasetFile,
  onFixture,
  onNotebook,
  onDataset,
  onRun,
  onCancel,
  busy,
  stages,
  outline,
  selectedCell,
  onSelectCell,
}: {
  fixtures: FixtureOption[];
  fixtureId: string | null;
  notebookFile: File | null;
  datasetFile: File | null;
  onFixture: (id: string) => void;
  onNotebook: (file: File | null) => void;
  onDataset: (file: File | null) => void;
  onRun: () => void;
  onCancel: () => void;
  busy: boolean;
  stages: Stage[];
  outline: OutlineCell[];
  selectedCell: string | null;
  onSelectCell: (cellId: string) => void;
}) {
  const canRun = !busy && (fixtureId != null || (notebookFile != null && datasetFile != null));

  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900 min-[1100px]:h-full min-[1100px]:w-[280px] min-[1100px]:overflow-auto min-[1100px]:border-b-0 min-[1100px]:border-r">
      <section className="border-b border-zinc-200 p-4 dark:border-zinc-800">
        <h2 className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-500 dark:text-zinc-400">Input Source</h2>
        <label
          className="mt-3 block cursor-pointer rounded-md border border-dashed border-zinc-300 px-3 py-3 text-[12px] text-zinc-600 hover:border-zinc-400 dark:border-zinc-700 dark:text-zinc-400 dark:hover:border-zinc-500"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            const files = Array.from(event.dataTransfer.files);
            const notebook = files.find((file) => file.name.endsWith(".ipynb"));
            const dataset = files.find((file) => file.name.endsWith(".csv") || file.name.endsWith(".parquet"));
            if (notebook) onNotebook(notebook);
            if (dataset) onDataset(dataset);
          }}
        >
          <span className="block text-zinc-950 dark:text-zinc-50">Drop .ipynb and .csv / .parquet</span>
          <span className="mt-1 block font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
            {notebookFile ? notebookFile.name : "notebook not set"}
            {" · "}
            {datasetFile ? datasetFile.name : "table not set"}
          </span>
          <input
            className="sr-only"
            type="file"
            multiple
            accept=".ipynb,.csv,.parquet"
            onChange={(event) => {
              const files = Array.from(event.target.files ?? []);
              const notebook = files.find((file) => file.name.endsWith(".ipynb"));
              const dataset = files.find((file) => file.name.endsWith(".csv") || file.name.endsWith(".parquet"));
              if (notebook) onNotebook(notebook);
              if (dataset) onDataset(dataset);
            }}
          />
        </label>
        <div className="mt-3 grid grid-cols-1 gap-1">
          {fixtures.map((fixture) => {
            const selected = fixtureId === fixture.id;
            return (
              <button
                key={fixture.id}
                type="button"
                disabled={!fixture.ready}
                onClick={() => onFixture(fixture.id)}
                className={`rounded-md border px-2.5 py-2 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:focus-visible:outline-zinc-100 ${
                  selected
                    ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-950"
                    : "border-zinc-200 bg-white text-zinc-950 hover:bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-50 dark:hover:bg-zinc-800"
                } disabled:cursor-not-allowed disabled:opacity-50`}
              >
                <span className="block text-[13px]">{fixture.label}</span>
                <span className={`mt-0.5 block text-[11px] ${selected ? "text-zinc-300 dark:text-zinc-600" : "text-zinc-500 dark:text-zinc-400"}`}>
                  {fixture.detail}
                </span>
              </button>
            );
          })}
        </div>
        {busy ? (
          <button
            type="button"
            onClick={onCancel}
            className="mt-3 inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-md border border-zinc-300 bg-white text-[13px] text-zinc-950 hover:bg-zinc-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-50 dark:hover:bg-zinc-800 dark:focus-visible:outline-zinc-100"
          >
            Cancel
          </button>
        ) : (
          <button
            type="button"
            disabled={!canRun}
            onClick={onRun}
            className="mt-3 inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-md bg-zinc-900 text-[13px] text-white hover:bg-zinc-800 disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500 dark:focus-visible:outline-zinc-100"
          >
            <Play strokeWidth={1.5} size={14} />
            Run Verification
          </button>
        )}
      </section>
      <section className="border-b border-zinc-200 p-4 dark:border-zinc-800">
        <h2 className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-500 dark:text-zinc-400">Pipeline</h2>
        <ol className="mt-3 space-y-2">
          {stages.map((stage, index) => (
            <li key={stage.id} className="flex items-start gap-2">
              <span
                className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border font-mono text-[10px] tabular-nums ${stageChrome(stage.status)}`}
              >
                {stage.status === "passed" ? <Check strokeWidth={1.5} size={12} /> : index + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-[13px] leading-5 text-zinc-950 dark:text-zinc-50">{stage.label}</span>
              </span>
              <span className="font-mono text-[11px] tabular-nums text-zinc-500 dark:text-zinc-400">
                {stage.elapsed_ms == null ? (stage.status === "running" ? "…" : "—") : `${stage.elapsed_ms} ms`}
              </span>
            </li>
          ))}
        </ol>
      </section>
      <section className="min-h-0 flex-1 overflow-auto p-4">
        <h2 className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-500 dark:text-zinc-400">Cell Outline</h2>
        <ul className="mt-3 space-y-1">
          {outline.length === 0 ? <li className="text-[12px] text-zinc-500 dark:text-zinc-400">No cells parsed.</li> : null}
          {outline.map((cell) => {
            const selected = selectedCell === cell.cell_id;
            return (
              <li key={cell.cell_id}>
                <button
                  type="button"
                  onClick={() => onSelectCell(cell.cell_id)}
                  className={`flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900 dark:focus-visible:outline-zinc-100 ${
                    selected ? "bg-zinc-100 dark:bg-zinc-800" : "hover:bg-zinc-50 dark:hover:bg-zinc-800"
                  }`}
                >
                  <span className={`mt-1 h-2 w-2 shrink-0 rounded-[2px] ${faultMark(cell.fault)}`} />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-1.5">
                      <span className="font-mono text-[12px] text-zinc-950 dark:text-zinc-50">{cell.cell_id}</span>
                      <span className="rounded-md border border-zinc-200 px-1 py-px font-mono text-[10px] tracking-wide text-zinc-500 dark:border-zinc-700 dark:text-zinc-400">
                        {cell.tag}
                      </span>
                    </span>
                    <span className="mt-0.5 block truncate font-mono text-[11px] text-zinc-500 dark:text-zinc-400">{cell.preview}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>
    </aside>
  );
}

function stageChrome(status: Stage["status"]): string {
  if (status === "passed") return chipPass;
  if (status === "failed") return chipCritical;
  if (status === "running") return "border-zinc-900 bg-white text-zinc-950 dark:border-zinc-100 dark:bg-zinc-900 dark:text-zinc-50";
  return "border-zinc-200 bg-white text-zinc-400 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-400";
}

function faultMark(fault: OutlineCell["fault"]): string {
  if (fault === "critical") return "bg-red-600 dark:bg-red-500";
  if (fault === "high" || fault === "medium") return "bg-amber-700 dark:bg-amber-500";
  return "bg-zinc-200 dark:bg-zinc-600";
}
