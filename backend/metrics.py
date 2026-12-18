"""Honest-reset scores. The contaminated protocol is never used as the patch target."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeClassifier
from sklearn.model_selection import KFold, TimeSeriesSplit, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from backend.profile import ColumnRoles


def _prep(numeric: list[str], categorical: list[str]) -> ColumnTransformer:
    transformers = []
    if numeric:
        transformers.append(
            (
                "num",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                numeric,
            )
        )
    if categorical:
        transformers.append(
            (
                "cat",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="most_frequent")),
                        ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                categorical,
            )
        )
    if not transformers:
        raise ValueError("No honest features left to score.")
    return ColumnTransformer(transformers)


def _sorted(df: pd.DataFrame, roles: ColumnRoles) -> pd.DataFrame:
    frame = df.copy()
    if roles.datetime_col and roles.datetime_col in frame.columns:
        frame[roles.datetime_col] = pd.to_datetime(frame[roles.datetime_col])
        frame = frame.sort_values(roles.datetime_col).reset_index(drop=True)
    return frame


def contaminated_cv(df: pd.DataFrame, roles: ColumnRoles) -> float:
    """Full-sample scaler, shuffled KFold, leakage columns included. This is the bad protocol."""
    columns = [
        col
        for col in [*roles.numeric_cols, *roles.leakage_cols]
        if col in df.columns and pd.api.types.is_numeric_dtype(df[col]) and df[col].notna().all()
    ]
    if not columns:
        raise ValueError("Contaminated protocol found no complete numeric columns.")
    matrix = StandardScaler().fit_transform(df[columns].astype(float))
    target = df[roles.target].astype(int).to_numpy()
    model = GradientBoostingClassifier(n_estimators=80, max_depth=3, random_state=0)
    folds = cross_val_score(
        model,
        matrix,
        target,
        cv=KFold(n_splits=5, shuffle=True, random_state=0),
        scoring="roc_auc",
        n_jobs=1,
    )
    return float(np.mean(folds))


def _timeseries_auc(df: pd.DataFrame, roles: ColumnRoles, estimator) -> float:
    frame = _sorted(df, roles)
    numeric = [col for col in roles.numeric_cols if col in frame.columns]
    categorical = [col for col in roles.categorical_cols if col in frame.columns]
    features = frame[numeric + categorical]
    target = frame[roles.target].astype(int).to_numpy()
    pipe = Pipeline([("prep", _prep(numeric, categorical)), ("model", estimator)])
    folds = cross_val_score(
        pipe,
        features,
        target,
        cv=TimeSeriesSplit(n_splits=5),
        scoring="roc_auc",
        n_jobs=1,
    )
    return float(np.mean(folds))


def honest_ridge_cv(df: pd.DataFrame, roles: ColumnRoles) -> float:
    return _timeseries_auc(df, roles, RidgeClassifier(alpha=1.0))
