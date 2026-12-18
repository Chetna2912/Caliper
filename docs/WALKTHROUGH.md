# Caliper walkthrough

Operator notes for a live demo. Spoken lines are in [PRESENTATION.md](PRESENTATION.md).

Open the live workbench at https://caliper-workbench.fly.dev/. Locally, the same screen is http://127.0.0.1:3000 with the API on http://127.0.0.1:8000.

Use **Sabotaged Churn NB** first. A full run takes about one to two minutes. The download button stays disabled until nbclient and the protected tests pass.

## Before you click Run

1. Confirm the top bar shows `sabotaged_churn.ipynb`.
2. Read the sandbox pill. With no `E2B_API_KEY` it says **Local Isolate · Keys Stripped**. It says **E2B Firecracker · Air-Gapped** only after a run actually used Firecracker.
3. The other pills should read `setting_sources=[]` and **Zero Keys in Sandbox**.
4. Cost starts at `$0.00` and cache hit is an em dash. Those update from the ledger. Do not quote a number until the run writes one.
5. **Download Verified .ipynb** is disabled.
6. In the sidebar, **Sabotaged Churn NB** is selected. Its detail line is the four faults: NameError, pre-split scaler, post-outcome columns, shuffled KFold.
7. The fifth pipeline step is labeled **nbclient Verification**. It is renamed to Local or E2B only after the sandbox reports which one ran.

## Run the sabotaged notebook

1. Click **Run Verification**. The button becomes **Cancel** while the run is in progress.
2. Watch the five stages gain a millisecond time:
   - Jupytext & AST Slicer
   - DuckDB + Skimpy EDA
   - Adversarial Probe & Risk Audit
   - Honest Reset & Patcher
   - nbclient Verification
3. The cell outline fills in. Fault marks appear on the cells that own a ticket. Haiku may retag cells (EDA, INGEST, PREP, SPLIT, EVAL, TRAIN). The tags are labels. The tickets are the findings.
4. When the honest-reset stage finishes, the three scores appear:
   - **Contaminated CV** `1.000`, struck through, with the note **Replayed protocol**. The original notebook raises `NameError` before it can print a score. `1.000` is the bad protocol replayed in the parent process.
   - **Honest Reset CV** about `0.628`, amber. The caption is "Expected drop after removing post-outcome leakage."
   - **Verified Pipeline CV** about `0.628`, green after the tests pass, with the winning model name under it. On this fixture that name is `ridge`.
5. The adversarial gauge runs from 0.50 to 1.00. Before is about `1.000` (red). After is about `0.506` (green). The top pill is `account_closed_days`.
6. Under the gauge, drop-one lines show what happens when each top splitter is removed alone. `account_closed_days` drops the adversarial AUC from `1.000` to about `0.564`. Dropping `refund_issued_flag` alone leaves the AUC at `1.000`, because `account_closed_days` still separates the time slices.
7. A sentence above the tabs states the verdict: ticket count, leakage locked, verified model and score, adversarial AUC after the fix.
8. The harness card turns four checks to **passed**: Restart & Run All, PROTECTED pytest, pre-split contamination = 0, Pandera schema.
9. **Download Verified .ipynb** enables. The file name is `sabotaged_churn.verified.ipynb`.

If a clean-control run has already passed in this server process, the trajectory card also prints a one-line **Clean control** comparison. That line is absent until that fixture has a passed run.

## What to open after the run

**Risk Manifest.** One row per ticket. Severity, category, cell, detection layer, evidence, applied fix. Expect AST rows for the NameError, the pre-split `fit_transform`, shuffled KFold, and `cross_val_score` on a pre-scaled matrix. Expect an XGBoost row for the post-outcome columns, a DuckDB row because `signup_date` is not monotonic and the notebook uses KFold, and an nbclient row whose evidence is `NameError: name 'df' is not defined`. Click a row to jump to that cell in the diff.

**Cell Diff.** Side-by-side py:percent. Removed lines are washed `#FEF2F2`. Added lines are washed `#F0FDF4`. Open **PROTECTED Test Harness**. It is locked. The patcher is not allowed to edit it.

**EDA & Schema.** 2,500 rows, 12 columns, duplicate rows 0. `refund_issued_flag` and `account_closed_days` are flagged leakage. `signup_date` is not monotonic in file order.

**Execution Logs.** Read these lines out loud if you need proof the tools ran:

- `ast read_before_write`, `presplit_fit`, `kfold`, `cv_on_prescaled`, `out_of_order`
- `duckdb rows=2500`
- `ablation drop account_closed_days auc 1.000 -> 0.564`
- `Honest Reset Gate: contaminated 1.000 -> honest 0.628. Leakage fix locked.`
- `nbclient original NameError: name 'df' is not defined`
- `sandbox fallback: E2B_API_KEY is unset` when no E2B key is configured
- five `pytest ... PASSED` lines
- `keys_in_sandbox` stays false. The top bar keeps **Zero Keys in Sandbox**.

The control-plane table lists each Haiku and Sonnet call with input tokens, output tokens, cache reads, and dollars. The top-bar cost and cache-hit percent are the same ledger, not a fixed demo value.

## Clean control

1. Click **Clean Control NB**.
2. Click **Run Verification**.
3. Adversarial AUC stays near `0.50` before and after. `show_drop` is false. The trajectory does not strike through a contaminated score.
4. Return to a finished sabotaged run, or run it again. The trajectory card then shows the other fixture as a reference line.

## Upload path

Drop a `.ipynb` plus a `.csv` or `.parquet`, then run. Anything else is rejected: a notebook must end in `.ipynb` (8 MB max) and the table must be `.csv` or `.parquet` (32 MB max). Selecting a fixture again clears the dropped files.

## If you need to stop

Click **Cancel**. The run ends as cancelled and the download stays disabled. A refresh reloads the last run id from this browser. A server restart reloads finished runs from `backend/runs/*/state.json`. A run that was still going when the process died is marked failed with "Server restarted before the run finished."

## What not to claim

- Do not say Firecracker ran unless the pill says E2B.
- Do not say the contaminated `1.000` was printed by the broken notebook. It is a replay.
- Do not say LightGBM beat Ridge. On this fixture Ridge wins, near `0.628`. Random forest and LightGBM score lower. The drop is the result.
- Do not read the API key, `.env`, or Fly secrets.
