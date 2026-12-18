"""Gates that decide whether a patch is allowed to run."""

import pandas as pd

from backend.patcher import build_patched_percent, validate_patch
from backend.profile import ColumnRoles, infer_roles


def _frame() -> pd.DataFrame:
    churn = [0, 1] * 30
    return pd.DataFrame(
        {
            "signup_date": pd.date_range("2022-01-01", periods=60, freq="D"),
            "churn": churn,
            "refund_issued_flag": churn,
            "quiet_metric": [index % 5 for index in range(60)],
            "tenure_months": list(range(60)),
        }
    )


def test_strong_correlation_is_leakage():
    roles = infer_roles(_frame(), "TARGET = 'churn'", [], adversarial_auc=0.5)
    assert "refund_issued_flag" in roles.leakage_cols
    assert "tenure_months" not in roles.leakage_cols
    assert "quiet_metric" not in roles.leakage_cols


def test_gain_share_locks_a_bland_column():
    roles = infer_roles(
        _frame(),
        "TARGET = 'churn'",
        [{"name": "quiet_metric", "share": 0.44, "gain": 12.0}],
        adversarial_auc=0.91,
    )
    assert "quiet_metric" in roles.leakage_cols


def test_honest_patch_passes_and_restored_leakage_fails():
    roles = ColumnRoles(
        target="churn",
        datetime_col="signup_date",
        id_cols=[],
        leakage_cols=["refund_issued_flag"],
        numeric_cols=["tenure_months"],
        categorical_cols=[],
    )
    source = build_patched_percent(roles)
    assert validate_patch(source, roles) == []
    restored = source.replace(
        'FEATURES = ["tenure_months"]',
        'FEATURES = ["tenure_months", "refund_issued_flag"]',
    )
    violations = validate_patch(restored, roles)
    assert any("refund_issued_flag" in item for item in violations)
