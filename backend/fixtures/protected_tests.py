"""PROTECTED harness. The patcher is not allowed to edit this file."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
SOURCE = (ROOT / "patched.py").read_text(encoding="utf-8")
RESULT_PATH = ROOT / "verification_result.json"
DATASET = ROOT / "dataset.csv"


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def test_nbclient_restart_completed():
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    assert payload.get("nbclient_completed") is True
    assert isinstance(payload.get("verified_cv"), float)
    assert 0.0 <= payload["verified_cv"] <= 1.0


def test_no_presplit_fit():
    tree = ast.parse(SOURCE)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in {"fit", "fit_transform"}, node.lineno


def test_timeseries_pipeline():
    tree = ast.parse(SOURCE)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert "Pipeline" in names
    assert "ColumnTransformer" in names
    assert "TimeSeriesSplit" in names
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            assert _call_name(node) not in {"KFold", "StratifiedKFold"}


def test_post_outcome_columns_excluded():
    df = pd.read_csv(DATASET)
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    used = set(payload["features_used"])
    target = "churn" if "churn" in df.columns else payload.get("target", "churn")
    y = pd.to_numeric(df[target], errors="coerce")
    hints = ("refund", "account_closed", "closed_days", "post_outcome", "leakage")
    for col in df.columns:
        if col in {target, "customer_id", "signup_date"}:
            continue
        if not pd.api.types.is_numeric_dtype(df[col]):
            continue
        corr = df[col].corr(y)
        hinted = any(token in col.lower() for token in hints)
        if corr is None:
            continue
        if abs(corr) >= 0.8 or (hinted and abs(corr) >= 0.05):
            assert col not in used, col


def test_pandera_schema():
    df = pd.read_csv(DATASET)
    try:
        import pandera.pandas as pa
    except ImportError:
        import pandera as pa

    string_type = getattr(pa, "String", str)
    int_type = getattr(pa, "Int", int)
    float_type = getattr(pa, "Float", float)
    schema = pa.DataFrameSchema(
        {
            "customer_id": pa.Column(string_type, unique=True, coerce=True),
            "signup_date": pa.Column(string_type, coerce=True),
            "tenure_months": pa.Column(int_type, checks=pa.Check.ge(0), coerce=True),
            "monthly_charges": pa.Column(float_type, checks=pa.Check.gt(0), coerce=True),
            "churn": pa.Column(int_type, checks=pa.Check.isin([0, 1]), coerce=True),
        },
        strict=False,
    )
    schema.validate(df)
