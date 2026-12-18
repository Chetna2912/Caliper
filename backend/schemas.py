"""Pydantic contracts for the control plane and Claude structured output.

Every object schema used with output_config.format type=json_schema sets
additionalProperties false and lists every field as required. Nullable unions
stand in for optional values so the field stays on the required list.
"""

from __future__ import annotations

import copy
from typing import Literal

from pydantic import BaseModel, ConfigDict

Severity = Literal["critical", "high", "medium"]
Category = Literal[
    "data_leakage",
    "train_test_contamination",
    "cv_mismatch",
    "runtime_error",
    "api_misuse",
]
DetectionLayer = Literal["ast", "duckdb", "adversarial_xgb", "nbclient", "claude"]
RunStatus = Literal["queued", "running", "passed", "failed"]
StageTag = Literal["INGEST", "EDA", "PREP", "SPLIT", "TRAIN", "EVAL"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineRange(StrictModel):
    start: int
    end: int


class RiskTicket(StrictModel):
    id: str
    severity: Severity
    category: Category
    cell_id: str
    line_range: LineRange
    detection_layer: DetectionLayer
    evidence: str
    remediation: str


class DriftingFeature(StrictModel):
    name: str
    gain: float
    share: float


class ColumnProfile(StrictModel):
    name: str
    dtype: str
    null_pct: float
    cardinality: int
    min_value: str | None
    max_value: str | None
    mean_value: float | None
    histogram: list[int]
    flag: str | None


class EDASummary(StrictModel):
    n_rows: int
    n_cols: int
    duplicate_rows: int
    datetime_column: str | None
    datetime_monotonic: bool | None
    target_name: str | None
    target_positive_rate: float | None
    columns: list[ColumnProfile]
    skim_text: str


class RiskManifest(StrictModel):
    notebook_name: str
    total_cells: int
    tickets: list[RiskTicket]
    adversarial_auc_before: float
    adversarial_auc_after: float
    top_drifting_features: list[DriftingFeature]
    eda_summary: EDASummary


class ModelUsage(StrictModel):
    model: str
    role: str
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    usd: float


class Telemetry(StrictModel):
    routing: list[ModelUsage]
    cached_tokens: int
    cache_read_savings_pct: float
    cache_hit_pct: float
    sandbox_seconds: float
    sandbox_mode: str
    total_usd: float
    keys_in_sandbox: bool


class VerificationRun(StrictModel):
    run_id: str
    status: RunStatus
    contaminated_cv: float
    honest_baseline_cv: float
    optimized_cv: float
    metric_name: str
    original_py_percent: str
    patched_py_percent: str
    protected_tests_passed: bool
    test_output: str
    telemetry: Telemetry


class CellTag(StrictModel):
    cell_id: str
    tag: StageTag


class StageTags(StrictModel):
    cells: list[CellTag]


class PatchProposal(StrictModel):
    patched_py_percent: str
    notes: str
    excluded_columns: list[str]


class FreshReview(StrictModel):
    accepted: bool
    violations: list[str]
    notes: str


def output_config_format(model: type[BaseModel]) -> dict:
    """Return the object placed at output_config.format for this contract."""
    return {"type": "json_schema", "schema": claude_output_schema(model)}


def claude_output_schema(model: type[BaseModel]) -> dict:
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node):
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            merged = copy.deepcopy(defs[name])
            return walk(merged)
        cleaned = {
            key: walk(value)
            for key, value in node.items()
            if key not in {"title", "description", "default"}
        }
        if cleaned.get("type") == "object" or "properties" in cleaned:
            cleaned["type"] = "object"
            cleaned["additionalProperties"] = False
            cleaned["required"] = list(cleaned.get("properties", {}).keys())
        return cleaned

    schema = walk(raw)
    schema["type"] = "object"
    schema["additionalProperties"] = False
    schema["required"] = list(schema.get("properties", {}).keys())
    return schema
