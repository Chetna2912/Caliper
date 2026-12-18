export type StageStatus = "pending" | "running" | "passed" | "failed";
export type CheckStatus = "pending" | "passed" | "failed";

export interface Stage {
  id: string;
  label: string;
  status: StageStatus;
  elapsed_ms: number | null;
}

export interface OutlineCell {
  cell_id: string;
  line: number;
  tag: string;
  fault: "critical" | "high" | "medium" | null;
  preview: string;
}

export interface Ticket {
  id: string;
  severity: "critical" | "high" | "medium";
  category: string;
  cell_id: string;
  line_range: { start: number; end: number };
  detection_layer: string;
  evidence: string;
  remediation: string;
}

export interface ColumnProfile {
  name: string;
  dtype: string;
  null_pct: number;
  cardinality: number;
  min_value: string | null;
  max_value: string | null;
  mean_value: number | null;
  histogram: number[];
  flag: string | null;
}

export interface EDASummary {
  n_rows: number;
  n_cols: number;
  duplicate_rows: number;
  datetime_column: string | null;
  datetime_monotonic: boolean | null;
  target_name: string | null;
  target_positive_rate: number | null;
  columns: ColumnProfile[];
  skim_text: string;
}

export interface DriftingFeature {
  name: string;
  gain: number;
  share: number;
}

export interface Metrics {
  contaminated_cv: number | null;
  honest_baseline_cv: number | null;
  optimized_cv: number | null;
  optimized_model: string | null;
  metric_name: string;
  adversarial_auc_before: number | null;
  adversarial_auc_after: number | null;
  top_drifting_features: DriftingFeature[];
  show_drop: boolean;
  leakage_cols: string[];
  contaminated_cv_source: "replay" | "aligned" | null;
  ablations: Ablation[];
}

export interface Ablation {
  name: string;
  auc_without: number;
  drop: number;
}

export interface FixtureSummary {
  fixture_id: string;
  run_id: string;
  notebook_name: string;
  status: string;
  contaminated_cv: number | null;
  honest_baseline_cv: number | null;
  optimized_cv: number | null;
  optimized_model: string | null;
  adversarial_auc_before: number | null;
  adversarial_auc_after: number | null;
  show_drop: boolean;
}

export interface ModelUsage {
  model: string;
  role: string;
  input_tokens: number;
  output_tokens: number;
  cache_write_tokens: number;
  cache_read_tokens: number;
  usd: number;
}

export interface Telemetry {
  routing: ModelUsage[];
  cached_tokens: number;
  cache_read_savings_pct: number;
  cache_hit_pct: number;
  sandbox_seconds: number;
  sandbox_mode: string;
  total_usd: number;
  keys_in_sandbox: boolean;
}

export interface Checks {
  nbclient: CheckStatus;
  protected: CheckStatus;
  presplit: CheckStatus;
  pandera: CheckStatus;
}

export interface Verification {
  status: "passed" | "failed" | "running" | "queued";
  contaminated_cv: number;
  honest_baseline_cv: number;
  optimized_cv: number;
  metric_name: string;
  protected_tests_passed: boolean;
  test_output: string;
  checks?: Checks;
  optimized_model?: string | null;
  show_drop?: boolean;
  sandbox_mode?: string;
  telemetry?: Telemetry;
}

export interface DiffBundle {
  original: string;
  patched: string;
  protected_tests: string;
}

export interface WorkbenchState {
  run_id: string | null;
  status: "idle" | "queued" | "running" | "passed" | "failed" | "cancelled";
  notebook_name: string;
  stages: Stage[];
  logs: string[];
  outline: OutlineCell[];
  eda: EDASummary | null;
  tickets: Ticket[];
  metrics: Metrics | null;
  telemetry: Telemetry | null;
  diff: DiffBundle | null;
  verification: Verification | null;
  error: string | null;
  download_ready: boolean;
  fixture_id: string | null;
}

export const INITIAL_STAGES: Stage[] = [
  { id: "jupytext_ast", label: "Jupytext & AST Slicer", status: "pending", elapsed_ms: null },
  { id: "duckdb_eda", label: "DuckDB + Skimpy EDA", status: "pending", elapsed_ms: null },
  { id: "adversarial", label: "Adversarial Probe & Risk Audit", status: "pending", elapsed_ms: null },
  { id: "patch", label: "Honest Reset & Patcher", status: "pending", elapsed_ms: null },
  { id: "nbclient", label: "nbclient Verification", status: "pending", elapsed_ms: null },
];

export function blankState(notebookName = ""): WorkbenchState {
  return {
    run_id: null,
    status: "idle",
    notebook_name: notebookName,
    stages: INITIAL_STAGES.map((stage) => ({ ...stage })),
    logs: [],
    outline: [],
    eda: null,
    tickets: [],
    metrics: null,
    telemetry: null,
    diff: null,
    verification: null,
    error: null,
    download_ready: false,
    fixture_id: null,
  };
}

export function reduce(state: WorkbenchState, event: string, data: Record<string, unknown>): WorkbenchState {
  if (event === "snapshot") {
    const next = data.state as WorkbenchState;
    return { ...blankState(next.notebook_name), ...next };
  }
  if (event === "stage") {
    const stages = state.stages.map((stage) =>
      stage.id === data.id
        ? {
            ...stage,
            status: data.status as StageStatus,
            label: (data.label as string) || stage.label,
            elapsed_ms: (data.elapsed_ms as number | null) ?? null,
          }
        : stage,
    );
    return { ...state, stages, status: state.status === "idle" ? "running" : state.status };
  }
  if (event === "log") {
    return { ...state, logs: [...state.logs, String(data.line ?? "")] };
  }
  if (event === "outline") {
    return { ...state, outline: (data.cells as OutlineCell[]) ?? [] };
  }
  if (event === "eda") {
    const { seq: _seq, ...rest } = data;
    return { ...state, eda: rest as unknown as EDASummary };
  }
  if (event === "ticket") {
    const { seq: _seq, ...rest } = data;
    const ticket = rest as unknown as Ticket;
    const exists = state.tickets.some((item) => item.id === ticket.id);
    const tickets = exists
      ? state.tickets.map((item) => (item.id === ticket.id ? ticket : item))
      : [...state.tickets, ticket];
    return { ...state, tickets };
  }
  if (event === "metrics") {
    const { seq: _seq, ...rest } = data;
    return { ...state, metrics: { ...(state.metrics ?? emptyMetrics()), ...(rest as Partial<Metrics>) } };
  }
  if (event === "telemetry") {
    const { seq: _seq, ...rest } = data;
    return { ...state, telemetry: rest as unknown as Telemetry };
  }
  if (event === "diff") {
    const { seq: _seq, ...rest } = data;
    return { ...state, diff: rest as unknown as DiffBundle };
  }
  if (event === "verification") {
    const { seq: _seq, ...rest } = data;
    const verification = rest as unknown as Verification;
    return { ...state, verification, status: verification.status };
  }
  if (event === "error") {
    return { ...state, error: String(data.message ?? "Run failed"), status: "failed" };
  }
  if (event === "done") {
    const status = (data.status as WorkbenchState["status"]) || state.status;
    return { ...state, status, download_ready: status === "passed" || state.download_ready };
  }
  return state;
}

function emptyMetrics(): Metrics {
  return {
    contaminated_cv: null,
    honest_baseline_cv: null,
    optimized_cv: null,
    optimized_model: null,
    metric_name: "roc_auc",
    adversarial_auc_before: null,
    adversarial_auc_after: null,
    top_drifting_features: [],
    show_drop: false,
    leakage_cols: [],
    contaminated_cv_source: null,
    ablations: [],
  };
}
