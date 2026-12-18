"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "../../lib/format";
import { useRunStream } from "../../lib/useRunStream";
import type { FixtureSummary, Ticket } from "../../lib/types";
import { Canvas } from "./Canvas";
import { Sidebar, type FixtureOption } from "./Sidebar";
import { TopBar } from "./TopBar";

type TabId = "manifest" | "diff" | "eda" | "logs";

export function Workbench() {
  const [fixtures, setFixtures] = useState<FixtureOption[]>([]);
  const [fixtureId, setFixtureId] = useState<string | null>("sabotaged_churn");
  const [notebookFile, setNotebookFile] = useState<File | null>(null);
  const [datasetFile, setDatasetFile] = useState<File | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [notebookName, setNotebookName] = useState("sabotaged_churn.ipynb");
  const [tab, setTab] = useState<TabId>("manifest");
  const [selectedTicket, setSelectedTicket] = useState<string | null>(null);
  const [focusCell, setFocusCell] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [summaries, setSummaries] = useState<FixtureSummary[]>([]);
  const state = useRunStream(runId, notebookName);
  const busy = state.status === "queued" || state.status === "running";

  useEffect(() => {
    const saved = window.sessionStorage.getItem("caliper-run-id");
    if (!saved) return;
    fetch(`${API_BASE}/api/runs/${saved}`)
      .then((response) => {
        if (!response.ok) throw new Error("missing");
        return response.json();
      })
      .then((payload: { state?: { notebook_name?: string } }) => {
        if (payload.state?.notebook_name) setNotebookName(payload.state.notebook_name);
        setRunId(saved);
      })
      .catch(() => window.sessionStorage.removeItem("caliper-run-id"));
  }, []);

  useEffect(() => {
    if (runId) window.sessionStorage.setItem("caliper-run-id", runId);
  }, [runId]);

  useEffect(() => {
    fetch(`${API_BASE}/api/fixtures`)
      .then((response) => response.json())
      .then((payload: { fixtures: FixtureOption[] }) => setFixtures(payload.fixtures ?? []))
      .catch(() => setFixtures([]));
  }, []);

  useEffect(() => {
    if (busy) return;
    fetch(`${API_BASE}/api/runs/summaries`)
      .then((response) => response.json())
      .then((payload: { fixtures: FixtureSummary[] }) => setSummaries(payload.fixtures ?? []))
      .catch(() => setSummaries([]));
  }, [busy, state.status]);

  async function onRun() {
    setFormError(null);
    setSelectedTicket(null);
    setFocusCell(null);
    setTab("manifest");
    let response: Response;
    if (fixtureId && !notebookFile) {
      response = await fetch(`${API_BASE}/api/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fixture_id: fixtureId }),
      });
    } else if (notebookFile && datasetFile) {
      const body = new FormData();
      body.set("notebook", notebookFile);
      body.set("dataset", datasetFile);
      response = await fetch(`${API_BASE}/api/runs`, { method: "POST", body });
    } else {
      setFormError("Choose a fixture or attach both a notebook and a table.");
      return;
    }
    if (!response.ok) {
      setFormError(await response.text());
      return;
    }
    const payload = (await response.json()) as { run_id: string; notebook_name: string };
    setNotebookName(payload.notebook_name);
    setRunId(payload.run_id);
  }

  async function onCancel() {
    if (!runId) return;
    await fetch(`${API_BASE}/api/runs/${runId}/cancel`, { method: "POST" });
  }

  function selectTicket(id: string) {
    setSelectedTicket(id);
    const ticket = state.tickets.find((item) => item.id === id);
    setFocusCell(ticket?.cell_id ?? null);
    setTab("diff");
  }

  function selectCell(cellId: string) {
    setFocusCell(cellId);
    const ticket = state.tickets.find((item) => item.cell_id === cellId);
    setSelectedTicket(ticket?.id ?? null);
    setTab("diff");
  }

  const activeName = state.notebook_name || notebookName;

  return (
    <div className="flex h-screen flex-col bg-zinc-50 text-zinc-950 dark:bg-zinc-950 dark:text-zinc-50">
      <TopBar
        notebookName={activeName}
        telemetry={state.telemetry}
        downloadReady={state.download_ready}
        runId={state.run_id ?? runId}
      />
      {formError || state.error ? (
        <div className="border-b border-red-200 bg-red-50 px-4 py-2 text-[13px] text-red-600 dark:border-red-900 dark:bg-red-950 dark:text-red-400">
          {formError || state.error}
        </div>
      ) : null}
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="flex flex-col min-[1100px]:h-full min-[1100px]:flex-row min-[1100px]:overflow-hidden">
          <Sidebar
          fixtures={fixtures}
          fixtureId={notebookFile ? null : fixtureId}
          notebookFile={notebookFile}
          datasetFile={datasetFile}
          onFixture={(id) => {
            setFixtureId(id);
            setNotebookFile(null);
            setDatasetFile(null);
            const match = fixtures.find((item) => item.id === id);
            if (match) setNotebookName(match.label);
          }}
          onNotebook={(file) => {
            setNotebookFile(file);
            setFixtureId(null);
            if (file) setNotebookName(file.name);
          }}
          onDataset={setDatasetFile}
          onRun={onRun}
          onCancel={onCancel}
          busy={busy}
          stages={state.stages}
          outline={state.outline}
          selectedCell={focusCell}
          onSelectCell={selectCell}
        />
        <Canvas
          tab={tab}
          onTab={setTab}
          metrics={state.metrics}
          verification={state.verification}
          tickets={state.tickets}
          selectedTicket={selectedTicket}
          onSelectTicket={selectTicket}
          eda={state.eda}
          diff={state.diff}
          logs={state.logs}
          focusCell={focusCell}
          telemetry={state.telemetry}
          control={controlSummary(summaries, state.fixture_id ?? fixtureId)}
        />
        </div>
      </div>
    </div>
  );
}

function controlSummary(summaries: FixtureSummary[], current: string | null): FixtureSummary | null {
  const other = current === "sabotaged_churn" ? "clean_baseline" : current === "clean_baseline" ? "sabotaged_churn" : null;
  if (!other) return null;
  return summaries.find((item) => item.fixture_id === other && item.status === "passed") ?? null;
}

export type { Ticket };
