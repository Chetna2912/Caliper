"""Column roles inferred from the table and the adversarial probe.

Leakage is a measured property (target correlation, name, gain), not a
hard-coded fixture id.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

NAME_HINTS = ("refund", "closed_days", "account_closed", "post_outcome", "leakage", "future_")
TARGET_CANDIDATES = ("churn", "target", "label", "y")


@dataclass
class ColumnRoles:
    target: str
    datetime_col: str | None
    id_cols: list[str]
    leakage_cols: list[str]
    numeric_cols: list[str]
    categorical_cols: list[str]


def infer_target(df: pd.DataFrame, source: str = "") -> str | None:
    match = re.search(r"""TARGET\s*=\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]""", source)
    if match and match.group(1) in df.columns:
        return match.group(1)
    for name in TARGET_CANDIDATES:
        if name in df.columns:
            return name
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]) and set(df[col].dropna().unique()).issubset({0, 1}):
            return col
    return None


def infer_datetime(df: pd.DataFrame) -> str | None:
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            return col
    for col in df.columns:
        if not re.search(r"date|time", col, re.I):
            continue
        parsed = pd.to_datetime(df[col], errors="coerce")
        if parsed.notna().mean() > 0.9:
            return col
    return None


def infer_roles(
    df: pd.DataFrame,
    source: str,
    top_features: list[dict],
    adversarial_auc: float = 0.0,
) -> ColumnRoles:
    target = infer_target(df, source)
    if target is None:
        raise ValueError("No binary target column found (expected churn, target, or label).")
    datetime_col = infer_datetime(df)
    gain = {row["name"]: float(row.get("share", 0.0)) for row in top_features}
    id_cols: list[str] = []
    for col in df.columns:
        if col in {target, datetime_col}:
            continue
        nunique = df[col].nunique(dropna=True)
        if col.lower() in {"id", "customer_id"} or col.lower().endswith("_id"):
            id_cols.append(col)
        elif nunique >= max(20, int(len(df) * 0.98)) and not pd.api.types.is_numeric_dtype(df[col]):
            id_cols.append(col)

    y = pd.to_numeric(df[target], errors="coerce")
    leakage: list[str] = []
    for col in df.columns:
        if col in {target, datetime_col} or col in id_cols:
            continue
        corr = None
        if pd.api.types.is_numeric_dtype(df[col]):
            corr = df[col].corr(y)
        hint = any(token in col.lower() for token in NAME_HINTS)
        share = gain.get(col, 0.0)
        strong = corr is not None and abs(corr) >= 0.75
        hinted = hint and corr is not None and abs(corr) >= 0.35
        shifted = adversarial_auc >= 0.8 and share >= 0.2
        if strong or hinted or shifted:
            leakage.append(col)

    numeric: list[str] = []
    categorical: list[str] = []
    for col in df.columns:
        if col in leakage or col == target or col == datetime_col or col in id_cols:
            continue
        if pd.api.types.is_numeric_dtype(df[col]):
            numeric.append(col)
        else:
            categorical.append(col)
    return ColumnRoles(
        target=target,
        datetime_col=datetime_col,
        id_cols=id_cols,
        leakage_cols=leakage,
        numeric_cols=numeric,
        categorical_cols=categorical,
    )
