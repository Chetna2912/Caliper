# Caliper presentation script

About four minutes. Demo on https://caliper-workbench.fly.dev/ with **Sabotaged Churn NB** selected before you start. Have [WALKTHROUGH.md](WALKTHROUGH.md) open on a second screen if you need the click path.

Say the numbers the screen shows. The figures below are from a real sabotaged-churn run (Ridge verified near 0.628, adversarial AUC 1.000 to about 0.506). If a later run differs in the third digit, read the screen.

---

## 0:00 — Open

The workbench is already up. No title slide.

**Say:**

Caliper checks a tabular machine-learning notebook before anyone trusts the score. It looks for leakage, a split that sees the future, and a notebook that will not restart cleanly. Then it repairs the protocol and runs the repaired notebook in a sandbox that does not receive provider keys.

This is the workbench. The file is `sabotaged_churn.ipynb`. The pills on the bar are the security boundary: sandbox mode, `setting_sources=[]`, and zero keys in the sandbox. Download is off until the repaired notebook actually passes.

## 0:25 — The broken notebook

Point at **Sabotaged Churn NB**.

**Say:**

This fixture is a churn notebook, 2,500 rows, with a signup date. Four things are wrong, and they are the usual ways a leaderboard gets inflated.

The first cell reads `df` before the load cell. Restart and run all raises `NameError`.

`StandardScaler` is fit on every row, including the rows that should be in the test fold.

Two columns exist only because the customer already churned: `refund_issued_flag` and `account_closed_days`.

And the cross-validation is a shuffled KFold, so later signups train the model that is scored on earlier ones.

**Click Run Verification.**

## 0:55 — While it runs

Point at the pipeline as each stage finishes.

**Say:**

The first stage turns the notebook into Jupytext percent format and walks the AST. It does not need the model to finish. It can already see a name used before it is assigned, a `fit_transform` before any split, and a KFold.

DuckDB profiles the table: 2,500 rows, 12 columns, and a signup date that is not in order in the file.

Then an adversarial check. We label early rows and late rows and ask a boosted tree if it can tell them apart. If one column separates time almost perfectly, that column is not a stable feature. It is a leak, or it is a time bomb.

## 1:40 — The score has to fall

Point at the three numbers when they appear.

**Say:**

This is the honest-reset gate.

The red 1.000 is struck through. The note says "Replayed protocol." The broken notebook never prints that number. It crashes on `df` first. Caliper replays the contaminated protocol on the side: full-sample scaler, leakage columns included, shuffled KFold. That score is perfect, and it is not real.

The amber number is the honest reset. Same rows, leakage columns removed, scaler inside a pipeline, `TimeSeriesSplit`. It lands near 0.628. That drop is the correct result. The gate refuses to put the leakage columns back to recover the 1.000.

The green number is whatever the repaired notebook prints when nbclient runs it. On this fixture Ridge wins, near 0.628. Random forest and LightGBM score lower. We do not shop for a model that climbs back to the contaminated score.

## 2:20 — Why the adversarial AUC moved

Point at the gauge, then the feature pills, then the drop-one line.

**Say:**

Before the fix, a model can tell early customers from late customers with an AUC of 1.000. After the two post-outcome columns are removed, that AUC falls to about 0.50. Chance.

`account_closed_days` is the column doing it. Its correlation with churn is weak, about 0.08, so a correlation screen misses it. Drop that one column and the adversarial AUC falls from 1.000 to about 0.56. Drop the refund flag alone and the AUC stays at 1.000, because the closed-days column is still there. The name of the column is not the evidence. The drop is.

## 2:50 — Evidence, then the download

Click **Risk Manifest**, then one ticket, then **Cell Diff**, then the protected drawer, then **Execution Logs**.

**Say:**

Each ticket names the cell, the layer that caught it, and the fix. AST for the order bug and the pre-split scaler. XGBoost for the leakage. DuckDB for the unsorted dates under KFold. And nbclient, because we really executed the original notebook and it raised `NameError: name 'df' is not defined`.

The diff is the py:percent before and after. Red is removed. Green is added. This drawer is the protected test harness. The patcher cannot edit it. Those tests check that restart completed, that nothing fits before the split, that the pipeline uses `TimeSeriesSplit`, that the post-outcome columns stayed out, and that the frame matches a Pandera schema.

The logs are the tool calls, not a summary written afterwards. When the five pytest lines say passed, download turns on. That file is the notebook that just ran, not a template.

Point at the cost line and the control-plane table.

**Say:**

Haiku tags the cells. Sonnet writes the risk manifest, proposes the patch, and does a fresh review. The review cannot revert a leakage fix. The dollars and the cache-hit percent are that ledger. If the key is missing, those stay at zero and the deterministic patch still runs.

## 3:35 — The boundary, then stop

Point at the pills.

**Say:**

Two processes. The control plane holds the provider key and calls Claude. The sandbox runs the notebook and the tests. The sandbox environment is stripped. If a key showed up inside it, the run fails instead of reporting a pass.

If this pill says Local Isolate, we did not use Firecracker. E2B is the default mode, and it falls back when no E2B key is set. The label follows the run.

**Stop.** Download is enabled. Do not open a second notebook unless someone asks for the clean control.

## If someone asks for the clean notebook

Click **Clean Control NB**, then **Run Verification**.

**Say:**

Same honest pipeline, table without the post-outcome columns. Adversarial AUC stays near 0.50. There is no struck-through 1.000, because there is no contaminated protocol to replay. That is the control for the gauge you just saw.

## If something fails on stage

Keep talking from the logs. A Claude error does not fail the run. The validator rejects a patch that calls `fit` outside a pipeline, uses KFold, or puts a leakage column back into `FEATURES`. The deterministic repair is what gets executed. Say that out loud. It is the point of the gate.

## Do not say

- That the 1.000 came from the notebook's own output.
- That LightGBM recovered the score.
- That the sandbox was Firecracker unless the pill says E2B.
- Any API key, Fly secret, or value from `.env`.
