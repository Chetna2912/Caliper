"""Deterministic py:percent repair. The patcher may only emit a notebook."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from backend.profile import ColumnRoles

PROTECTED_FILENAMES = {"protected_tests.py"}


def assert_notebook_write_target(path: Path) -> None:
    if path.name in PROTECTED_FILENAMES or "protected_tests" in path.name:
        raise PermissionError(
            "PROTECTED deny-hook: refusing to modify the test harness or evaluation assertions."
        )


def build_patched_percent(roles: ColumnRoles) -> str:
    features = [*roles.numeric_cols, *roles.categorical_cols]
    if not features:
        raise ValueError("Refusing to emit an empty feature matrix.")
    load = f'''# caliper-cell: c01
import json
from pathlib import Path

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeClassifier
from sklearn.model_selection import TimeSeriesSplit, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

try:
    from lightgbm import LGBMClassifier
    HAS_LGBM = True
except Exception:
    HAS_LGBM = False

df = pd.read_csv("dataset.csv")
DATETIME_COL = {json.dumps(roles.datetime_col)}
if DATETIME_COL and DATETIME_COL in df.columns:
    df[DATETIME_COL] = pd.to_datetime(df[DATETIME_COL])
    df = df.sort_values(DATETIME_COL).reset_index(drop=True)

TARGET = {json.dumps(roles.target)}
FEATURES = {json.dumps(features)}
LEAKAGE_EXCLUDED = {json.dumps(roles.leakage_cols)}
NUMERIC = {json.dumps(roles.numeric_cols)}
CATEGORICAL = {json.dumps(roles.categorical_cols)}
y = df[TARGET].astype(int)
X = df[FEATURES].copy()
print("rows", len(df), "features", list(FEATURES))
'''
    train = '''# caliper-cell: c02
transformers = []
if NUMERIC:
    transformers.append((
        "num",
        Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]),
        NUMERIC,
    ))
if CATEGORICAL:
    transformers.append((
        "cat",
        Pipeline([
            ("impute", SimpleImputer(strategy="most_frequent")),
            ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]),
        CATEGORICAL,
    ))
prep = ColumnTransformer(transformers)
cv = TimeSeriesSplit(n_splits=5)

def score(estimator):
    pipe = Pipeline([("prep", prep), ("model", estimator)])
    folds = cross_val_score(pipe, X, y, cv=cv, scoring="roc_auc")
    return float(folds.mean())

scores = {
    "ridge": score(RidgeClassifier(alpha=1.0)),
    "random_forest": score(
        RandomForestClassifier(n_estimators=60, max_depth=6, random_state=0, n_jobs=1)
    ),
}
if HAS_LGBM:
    scores["lightgbm"] = score(
        LGBMClassifier(
            n_estimators=80,
            learning_rate=0.08,
            num_leaves=15,
            random_state=0,
            verbose=-1,
            n_jobs=1,
            force_row_wise=True,
        )
    )

best_name = max(scores, key=scores.get)
best_score = float(scores[best_name])
print("verified_cv", best_score)
print("model_scores", json.dumps(scores))
Path("verification_result.json").write_text(
    json.dumps(
        {
            "verified_cv": best_score,
            "metric_name": "roc_auc",
            "model": best_name,
            "scores": scores,
            "features_used": FEATURES,
            "leakage_excluded": LEAKAGE_EXCLUDED,
        }
    ),
    encoding="utf-8",
)
'''
    markdown = (
        "# %% [markdown]\n"
        "# # Verified pipeline\n"
        "#\n"
        "# Scaler and encoder sit inside a Pipeline. Rows are sorted on the timestamp\n"
        "# and scored with TimeSeriesSplit. Post-outcome columns stay in LEAKAGE_EXCLUDED.\n"
    )
    return (
        markdown
        + "\n# %% c01\n"
        + load.strip()
        + "\n\n# %% c02\n"
        + train.strip()
        + "\n"
    )


def validate_patch(source: str, roles: ColumnRoles) -> list[str]:
    """Return validator violations. An empty list means the patch may be executed."""
    violations: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"Patch is not valid Python: {exc}"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"fit", "fit_transform"}:
                violations.append(f"Found .{node.func.attr}() at line {node.lineno}")
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name in {"KFold", "StratifiedKFold"}:
                violations.append(f"Found {name}() at line {node.lineno}")
    required = {"Pipeline": False, "ColumnTransformer": False, "TimeSeriesSplit": False}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in required:
            required[node.id] = True
    for name, seen in required.items():
        if not seen:
            violations.append(f"Missing {name}")
    if "verification_result.json" not in source:
        violations.append("Patch does not write verification_result.json")
    if "dataset.csv" not in source:
        violations.append("Patch does not read dataset.csv")
    if "protected_tests" in source:
        violations.append("Patch references the PROTECTED harness")
    stripped = re.sub(r"LEAKAGE_EXCLUDED\s*=\s*\[[^\]]*\]", "", source, flags=re.S)
    for col in roles.leakage_cols:
        if col in stripped:
            violations.append(f"Leakage column {col} appears outside LEAKAGE_EXCLUDED")
    features = _literal_list(tree, "FEATURES")
    if features is None:
        violations.append("FEATURES must be a literal list")
    else:
        overlap = sorted(set(features) & set(roles.leakage_cols))
        if overlap:
            violations.append(f"FEATURES still contains {overlap}")
    return violations


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _literal_list(tree: ast.AST, name: str) -> list[str] | None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    return None
                if isinstance(value, list) and all(isinstance(item, str) for item in value):
                    return value
                return None
    return None
