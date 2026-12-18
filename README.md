# Caliper

Diagnostic workbench for tabular notebooks. It converts a notebook to Jupytext `py:percent`, profiles the attached table with DuckDB, probes train/test shift, locks an honest cross-validation protocol, and re-executes the repaired notebook in a sandbox that does not receive provider keys.

The app opens on the workbench. Load **Sabotaged Churn NB** or **Clean Control NB**, or drop your own `.ipynb` plus `.csv` / `.parquet`.

## Setup

From the repo root, in two terminals.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
python backend\fixtures\generate_fixtures.py
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:3000`.

On macOS or Linux, activate with `source .venv/bin/activate` and use forward slashes in the paths above.

## Production

Live app: https://caliper-workbench.fly.dev/

Demo path: [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md). Spoken script: [docs/PRESENTATION.md](docs/PRESENTATION.md).

The Docker image builds the Next.js workbench as a static export and serves it from FastAPI on one Fly.io machine (2 GB, auto-stop when idle). Secrets stay in `fly secrets`; they are never in the image.

```powershell
fly deploy --remote-only --ha=false --yes
```

## Environment

Copy `.env.example` to `.env`. The file is gitignored.

| Variable | Purpose |
| --- | --- |
| `ANTHROPIC_API_KEY` | Control-plane calls for stage tags, risk adjudication, patching, and fresh review. The run still finishes if this is empty or the API rejects the call. |
| `E2B_API_KEY` | Firecracker microVM for `nbclient`. Leave empty to use the local isolate. |
| `SANDBOX_MODE` | `e2b` (default) or `local`. `e2b` falls back to the local isolate when the key or image is missing. |
| `CALIPER_HAIKU_MODEL` | Default `claude-haiku-5-5`. Cell tagging. |
| `CALIPER_SONNET_MODEL` | Default `claude-sonnet-5-5`. Risk manifest, patch, fresh review. |
| `CALIPER_USE_SDK` | Set to `1` to drive structured calls through `ClaudeSDKClient`. Otherwise the plane uses the Messages API with `output_config.format` and still builds `ClaudeAgentOptions(setting_sources=[])`. |

`ANTHROPIC_API_KEY` and `E2B_API_KEY` are stripped from the sandbox process environment. The guest check reports `keys_in_sandbox`.

`e2b` and `claude-agent-sdk` are optional. Without them the run uses the local isolate and the Messages API, and `ClaudeAgentOptions(setting_sources=[])` is built only when the SDK imports. Install them into the same venv when you want Firecracker execution or `CALIPER_USE_SDK=1`.

## What the sabotaged fixture contains

`backend/fixtures/sabotaged_churn.ipynb` and `churn_data.csv` (2,500 rows):

1. A leading cell reads `df` and `FEATURES` before they exist, and `execution_count` is out of order. Restart & Run All raises `NameError`.
2. `StandardScaler().fit_transform` runs on the full matrix before `train_test_split`.
3. `refund_issued_flag` and `account_closed_days` are post-outcome columns. They inflate the contaminated ROC AUC and the adversarial AUC.
4. Shuffled `KFold` is applied to timestamped rows.

`clean_baseline.ipynb` is the same honest pipeline the patcher emits, scored on `clean_churn.csv` (no leakage columns).

The repair keeps the lower honest score. It does not put leakage columns back. A `Pipeline` plus `TimeSeriesSplit` then compares Ridge, RandomForest, and LightGBM.

## API

- `GET /api/fixtures`
- `POST /api/runs` with `{ "fixture_id": "sabotaged_churn" }` or a multipart notebook and table
- `GET /api/runs/{run_id}/stream` Server-Sent Events
- `GET /api/runs/{run_id}/download` the synced `.ipynb` after `nbclient` and the PROTECTED tests pass

## Layout

- `backend/schemas.py` contracts, `additionalProperties: false`, every field required
- `backend/mcp_tools.py` the four in-process tools, also registered on the SDK MCP server when the SDK is installed
- `backend/orchestrator.py` stage order, honest-reset gate, PROTECTED deny-hook
- `backend/sandbox_exec.py` `NotebookClient` plus pytest, with no `.env` loader
- `frontend` Next.js workbench
