"""Build the two demo notebooks and the synthetic churn extract.

Faults baked into sabotaged_churn.ipynb:
1. A leading cell reads df and FEATURES before they exist, and execution_count is out of order.
2. StandardScaler.fit_transform runs on the full matrix before train_test_split.
3. refund_issued_flag and account_closed_days are post-outcome columns.
4. Shuffled KFold is used on timestamped rows.
"""

from __future__ import annotations

import sys
from pathlib import Path

import nbformat
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.patcher import build_patched_percent  # noqa: E402
from backend.profile import ColumnRoles  # noqa: E402
from backend.mcp_tools import percent_to_nb  # noqa: E402

HERE = Path(__file__).resolve().parent


def synthesize(n: int = 2500, seed: int = 11) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    order = np.arange(n)
    signup = np.datetime64("2022-01-01") + order.astype("timedelta64[D]")
    tenure = rng.integers(1, 73, n)
    monthly = rng.uniform(28, 130, n)
    tickets = rng.integers(0, 8, n)
    session = rng.normal(48, 14, n).clip(3, 140)
    contract = rng.choice(
        ["Month-to-month", "One year", "Two year"],
        n,
        p=[0.54, 0.26, 0.20],
    )
    payment = rng.choice(
        ["Electronic check", "Credit card", "Bank transfer", "Mailed check"],
        n,
    )
    contract_term = np.where(
        contract == "Month-to-month",
        0.65,
        np.where(contract == "One year", 0.05, -0.45),
    )
    logit = (
        -1.35
        + 0.85 * (tenure < 6)
        + 0.55 * (tickets >= 5)
        + 0.40 * (monthly > 105)
        + contract_term
        + 0.25 * (session < 22)
    )
    churn = rng.binomial(1, 1 / (1 + np.exp(-logit)))
    total = np.clip(monthly * (tenure / 4.0) + rng.normal(0, 12, n), 1, None)
    nulls = np.random.default_rng(12).choice(n, size=50, replace=False)
    session = session.astype(float)
    session[nulls] = np.nan

    late = order >= int(n * 0.8)
    leak_rng = np.random.default_rng(13)
    # refund tracks the outcome, with a small extra positive rate in the later window.
    refund = np.where(leak_rng.random(n) < 0.02, 1 - churn, churn).astype(int)
    late_boost = late & (churn == 0) & (leak_rng.random(n) < 0.22)
    refund = np.where(late_boost, 1, refund)
    # Closed-days is 0 until the account actually closes, then jumps for the later slice.
    closed = np.where(churn == 1, leak_rng.integers(4, 24, n), 0).astype(int)
    closed = closed + np.where(late, 180, 0)

    base = pd.DataFrame(
        {
            "customer_id": [f"C{i:05d}" for i in range(n)],
            "signup_date": pd.to_datetime(signup).strftime("%Y-%m-%d"),
            "tenure_months": tenure.astype(int),
            "monthly_charges": np.round(monthly, 2),
            "total_charges": np.round(total, 2),
            "num_support_tickets": tickets.astype(int),
            "avg_session_minutes": np.round(session, 2),
            "contract_type": contract,
            "payment_method": payment,
            "churn": churn.astype(int),
        }
    )
    leaky = base.copy()
    leaky.insert(9, "refund_issued_flag", refund.astype(int))
    leaky.insert(10, "account_closed_days", closed.astype(int))
    perm = np.random.default_rng(99).permutation(n)
    return leaky.iloc[perm].reset_index(drop=True), base.iloc[perm].reset_index(drop=True)


def _code(source: str, execution_count: int) -> nbformat.NotebookNode:
    cell = nbformat.v4.new_code_cell(source.strip() + "\n")
    cell.execution_count = execution_count
    cell.outputs = []
    cell.metadata["caliper_cell_id"] = source.strip().splitlines()[0].split(":")[-1].strip()
    return cell


def sabotaged_notebook() -> nbformat.NotebookNode:
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {
        "display_name": "Python 3",
        "language": "python",
        "name": "python3",
    }
    md = nbformat.v4.new_markdown_cell(
        "# Sabotaged churn notebook\n\n"
        "Demo extract with a broken restart order, a pre-split scaler, "
        "post-outcome columns, and a shuffled KFold on dated rows.\n"
    )
    c1 = _code(
        """
# caliper-cell: c01
# Fault: this cell is ahead of the load cell. Restart & Run All raises NameError.
preview_rows = len(df)
feature_matrix = df[FEATURES].copy()
print("preview", preview_rows, feature_matrix.shape)
""",
        5,
    )
    c2 = _code(
        """
# caliper-cell: c02
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import KFold, cross_val_score, train_test_split
from sklearn.preprocessing import StandardScaler

df = pd.read_csv("dataset.csv")
df["signup_date"] = pd.to_datetime(df["signup_date"])
TARGET = "churn"
FEATURES = [
    "tenure_months",
    "monthly_charges",
    "total_charges",
    "num_support_tickets",
    "avg_session_minutes",
    "contract_type",
    "payment_method",
    "refund_issued_flag",
    "account_closed_days",
]
print("loaded", df.shape)
""",
        1,
    )
    c3 = _code(
        """
# caliper-cell: c03
# Fault: StandardScaler is fit on every row, including the future test slice.
num_cols = [
    "tenure_months",
    "monthly_charges",
    "total_charges",
    "num_support_tickets",
    "refund_issued_flag",
    "account_closed_days",
]
y = df[TARGET]
X_num = StandardScaler().fit_transform(df[num_cols])
print("scaled", X_num.shape)
""",
        2,
    )
    c4 = _code(
        """
# caliper-cell: c04
X_train, X_test, y_train, y_test = train_test_split(
    X_num, y, test_size=0.2, random_state=0, shuffle=True
)
print("split", len(X_train), len(X_test))
""",
        3,
    )
    c5 = _code(
        """
# caliper-cell: c05
# Fault: shuffled KFold ignores signup_date order.
model = GradientBoostingClassifier(random_state=0)
cv = KFold(n_splits=5, shuffle=True, random_state=0)
scores = cross_val_score(model, X_num, y, cv=cv, scoring="roc_auc")
print("contaminated_cv", float(scores.mean()))
""",
        4,
    )
    nb.cells = [md, c1, c2, c3, c4, c5]
    return nb


def clean_notebook() -> nbformat.NotebookNode:
    roles = ColumnRoles(
        target="churn",
        datetime_col="signup_date",
        id_cols=["customer_id"],
        leakage_cols=[],
        numeric_cols=[
            "tenure_months",
            "monthly_charges",
            "total_charges",
            "num_support_tickets",
            "avg_session_minutes",
        ],
        categorical_cols=["contract_type", "payment_method"],
    )
    return percent_to_nb(build_patched_percent(roles))


def main() -> None:
    leaky, clean = synthesize()
    leaky.to_csv(HERE / "churn_data.csv", index=False)
    clean.to_csv(HERE / "clean_churn.csv", index=False)
    nbformat.write(sabotaged_notebook(), HERE / "sabotaged_churn.ipynb")
    nbformat.write(clean_notebook(), HERE / "clean_baseline.ipynb")
    y = leaky["churn"]
    print(f"rows {len(leaky)} churn_rate {y.mean():.3f}")
    print(f"corr refund {leaky['refund_issued_flag'].corr(y):.3f}")
    print(f"corr closed {leaky['account_closed_days'].corr(y):.3f}")
    print(f"wrote fixtures in {HERE}")


if __name__ == "__main__":
    main()
