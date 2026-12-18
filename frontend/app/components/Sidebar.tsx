"use client";

import { useState } from "react";
import {
  AlertCircle,
  Check,
  Database,
  FileCode2,
  LoaderCircle,
  Play,
  Upload,
  X,
} from "lucide-react";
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
  const [dragging, setDragging] = useState(false);
  const canRun = !busy && (fixtureId != null || (notebookFile != null && datasetFile != null));
  const passedStages = stages.filter((stage) => stage.status === "passed").length;

  function selectFiles(files: FileList | File[]) {
    const selected = Array.from(files);
    const notebook = selected.find((file) => file.name.toLowerCase().endsWith(".ipynb"));
    const dataset = selected.find((file) => /\.(csv|parquet)$/i.test(file.name));
    if (notebook) onNotebook(notebook);
    if (dataset) onDataset(dataset);
  }

  return (
    <aside className="sidebar" aria-label="Notebook workspace">
      <section className="sidebar-section">
        <div className="workspace-identity">
          <div className="workspace-icon" aria-hidden="true">
            <Database size={19} />
          </div>
          <div>
            <div className="workspace-name">Model quality lab</div>
            <div className="workspace-caption">Notebook diagnostics</div>
          </div>
        </div>

        <h2 className="section-label">Input source</h2>
        <label
          className={`upload-zone ${dragging ? "is-dragging" : ""}`}
          onDragEnter={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
          }}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            selectFiles(event.dataTransfer.files);
          }}
        >
          <span className="upload-icon" aria-hidden="true">
            <Upload size={18} />
          </span>
          <span>
            <span className="upload-title">Add notebook & dataset</span>
            <span className="upload-hint">Drop files or browse · .ipynb, .csv, .parquet</span>
          </span>
          <input
            className="sr-only"
            type="file"
            multiple
            accept=".ipynb,.csv,.parquet"
            aria-label="Choose a notebook and dataset"
            onChange={(event) => {
              selectFiles(event.target.files ?? []);
              event.target.value = "";
            }}
          />
        </label>

        {(notebookFile || datasetFile) && (
          <div className="file-pair" aria-live="polite">
            <span className="file-chip">
              <FileCode2 size={14} aria-hidden="true" />
              <span title={notebookFile?.name}>{notebookFile?.name ?? "Notebook not selected"}</span>
            </span>
            <span className="file-chip">
              <Database size={14} aria-hidden="true" />
              <span title={datasetFile?.name}>{datasetFile?.name ?? "Dataset not selected"}</span>
            </span>
          </div>
        )}

        <div className="fixture-list" aria-label="Sample notebooks">
          {fixtures.map((fixture) => {
            const selected = fixtureId === fixture.id;
            return (
              <button
                key={fixture.id}
                type="button"
                disabled={!fixture.ready}
                onClick={() => onFixture(fixture.id)}
                aria-pressed={selected}
                className={`fixture-card ${selected ? "is-selected" : ""}`}
              >
                <span className="fixture-card-icon" aria-hidden="true">
                  <FileCode2 size={16} />
                </span>
                <span>
                  <span className="fixture-card-title">{fixture.label}</span>
                  <span className="fixture-card-detail">{fixture.detail}</span>
                </span>
              </button>
            );
          })}
        </div>

        <div className="run-action">
          {busy ? (
            <button type="button" onClick={onCancel} className="button button-secondary">
              <X size={16} />
              Cancel verification
            </button>
          ) : (
            <button type="button" disabled={!canRun} onClick={onRun} className="button button-primary">
              <Play size={16} fill="currentColor" />
              Run verification
            </button>
          )}
        </div>
      </section>

      <section className="sidebar-section">
        <h2 className="section-label">
          Verification pipeline
          <span>{passedStages}/{stages.length}</span>
        </h2>
        <ol className="pipeline-list">
          {stages.map((stage, index) => (
            <li key={stage.id} className="pipeline-step">
              <span className={`stage-marker is-${stage.status}`} aria-label={stage.status}>
                {stage.status === "passed" ? (
                  <Check size={14} />
                ) : stage.status === "failed" ? (
                  <AlertCircle size={14} />
                ) : stage.status === "running" ? (
                  <LoaderCircle size={14} className="spinner" />
                ) : (
                  index + 1
                )}
              </span>
              <span className="stage-copy">
                <span className={`stage-name ${stage.status === "running" ? "is-active" : ""}`}>
                  {stage.label}
                </span>
                <span className="stage-time">
                  {stage.elapsed_ms == null
                    ? stage.status === "running"
                      ? "Processing…"
                      : stage.status
                    : `${stage.elapsed_ms.toLocaleString()} ms`}
                </span>
              </span>
            </li>
          ))}
        </ol>
      </section>

      <section className="sidebar-section">
        <h2 className="section-label">
          Cell outline
          <span>{outline.length || "—"}</span>
        </h2>
        <ul className="cell-outline">
          {outline.length === 0 && (
            <li className="upload-hint">Cell map appears after notebook analysis.</li>
          )}
          {outline.map((cell) => {
            const selected = selectedCell === cell.cell_id;
            return (
              <li key={cell.cell_id}>
                <button
                  type="button"
                  onClick={() => onSelectCell(cell.cell_id)}
                  aria-pressed={selected}
                  className={`cell-outline-button ${selected ? "is-selected" : ""}`}
                >
                  <span className={`fault-mark ${cell.fault ? `is-${cell.fault}` : ""}`} />
                  <span className="cell-copy">
                    <span className="cell-meta">
                      <span className="cell-id">{cell.cell_id}</span>
                      <span className="cell-tag">{cell.tag}</span>
                    </span>
                    <span className="cell-preview">{cell.preview}</span>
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
