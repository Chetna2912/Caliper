"""Caliper HTTP control plane. SSE replays a snapshot, then live events."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.env import load_dotenv
from backend.orchestrator import execute_run, scrub

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
RUNS_DIR = Path(__file__).resolve().parent / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)

FIXTURE_INDEX = [
    {
        "id": "sabotaged_churn",
        "label": "Sabotaged Churn NB",
        "notebook": "sabotaged_churn.ipynb",
        "dataset": "churn_data.csv",
        "detail": "NameError, pre-split scaler, post-outcome columns, shuffled KFold",
    },
    {
        "id": "clean_baseline",
        "label": "Clean Control NB",
        "notebook": "clean_baseline.ipynb",
        "dataset": "clean_churn.csv",
        "detail": "Pipeline, TimeSeriesSplit, stationary features",
    },
]

STAGES = [
    ("jupytext_ast", "Jupytext & AST Slicer"),
    ("duckdb_eda", "DuckDB + Skimpy EDA"),
    ("adversarial", "Adversarial Probe & Risk Audit"),
    ("patch", "Honest Reset & Patcher"),
    ("nbclient", "nbclient Verification"),
]


MAX_NOTEBOOK_BYTES = 8 * 1024 * 1024
MAX_TABLE_BYTES = 32 * 1024 * 1024


def _blank_state(run_id: str, notebook_name: str) -> dict:
    return {
        "run_id": run_id,
        "status": "queued",
        "notebook_name": notebook_name,
        "stages": [
            {"id": stage_id, "label": label, "status": "pending", "elapsed_ms": None}
            for stage_id, label in STAGES
        ],
        "logs": [],
        "outline": [],
        "eda": None,
        "tickets": [],
        "metrics": None,
        "telemetry": None,
        "diff": None,
        "verification": None,
        "error": None,
        "download_ready": False,
        "fixture_id": None,
    }


@dataclass
class RunRecord:
    run_id: str
    notebook_name: str
    public: dict
    fixture_id: str | None = None
    seq: int = 0
    download_path: Path | None = None
    subscribers: list[asyncio.Queue] = field(default_factory=list)

    def apply(self, event: str, data: dict) -> None:
        state = self.public
        if event == "stage":
            for stage in state["stages"]:
                if stage["id"] == data["id"]:
                    stage["status"] = data["status"]
                    stage["label"] = data.get("label", stage["label"])
                    stage["elapsed_ms"] = data.get("elapsed_ms")
            if state["status"] == "queued":
                state["status"] = "running"
        elif event == "log":
            state["logs"].append(data["line"])
        elif event == "outline":
            state["outline"] = data["cells"]
        elif event == "eda":
            state["eda"] = data
        elif event == "ticket":
            replaced = False
            for index, ticket in enumerate(state["tickets"]):
                if ticket["id"] == data["id"]:
                    state["tickets"][index] = data
                    replaced = True
                    break
            if not replaced:
                state["tickets"].append(data)
        elif event == "metrics":
            state["metrics"] = {**(state["metrics"] or {}), **data}
        elif event == "telemetry":
            state["telemetry"] = data
        elif event == "diff":
            state["diff"] = data
        elif event == "verification":
            state["verification"] = data
            state["status"] = data.get("status", state["status"])
        elif event == "error":
            state["error"] = data.get("message")
            state["status"] = "failed"
        elif event == "done":
            state["status"] = data.get("status", state["status"])
            if data.get("ipynb_path"):
                self.download_path = Path(data["ipynb_path"])
            ready = self.download_path is not None and self.download_path.exists()
            state["download_ready"] = state["status"] == "passed" and ready

    def persist(self) -> None:
        folder = RUNS_DIR / self.run_id
        folder.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": self.run_id,
            "notebook_name": self.notebook_name,
            "fixture_id": self.fixture_id,
            "seq": self.seq,
            "download_path": str(self.download_path) if self.download_path else None,
            "public": self.public,
        }
        target = folder / "state.json"
        temporary = folder / "state.json.tmp"
        temporary.write_text(json.dumps(payload, default=str), encoding="utf-8")
        temporary.replace(target)

    async def emit(self, event: str, data: dict) -> None:
        safe = json.loads(scrub(json.dumps(data, default=str)))
        self.seq += 1
        self.apply(event, safe)
        try:
            self.persist()
        except OSError:
            pass
        envelope = {"event": event, "seq": self.seq, "data": safe}
        for queue in list(self.subscribers):
            queue.put_nowait(envelope)


RUNS: dict[str, RunRecord] = {}
TASKS: dict[str, asyncio.Task] = {}


def _restore_runs() -> None:
    if not RUNS_DIR.exists():
        return
    for folder in RUNS_DIR.iterdir():
        path = folder / "state.json"
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        public = payload.get("public") or {}
        if public.get("status") in {"queued", "running"}:
            public["status"] = "failed"
            public["error"] = "Server restarted before the run finished."
            public["download_ready"] = False
        download = payload.get("download_path")
        record = RunRecord(
            run_id=str(payload.get("run_id") or folder.name),
            notebook_name=str(payload.get("notebook_name") or public.get("notebook_name") or ""),
            public=public,
            fixture_id=payload.get("fixture_id"),
            seq=int(payload.get("seq") or 0),
            download_path=Path(download) if download else None,
        )
        if record.download_path is not None and not record.download_path.exists():
            record.public["download_ready"] = False
        RUNS[record.run_id] = record


def _cors_origins() -> list[str]:
    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    extra = os.environ.get("CALIPER_CORS_ORIGINS", "")
    origins.extend(item.strip().rstrip("/") for item in extra.split(",") if item.strip())
    return origins


_restore_runs()

app = FastAPI(title="Caliper", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "service": "caliper"}


@app.get("/api/fixtures")
def list_fixtures() -> dict:
    available = []
    for item in FIXTURE_INDEX:
        notebook = FIXTURES / item["notebook"]
        dataset = FIXTURES / item["dataset"]
        available.append({**item, "ready": notebook.exists() and dataset.exists()})
    return {"fixtures": available}


@app.post("/api/runs")
async def create_run(request: Request) -> dict:
    content_type = request.headers.get("content-type", "")
    run_id = uuid.uuid4().hex[:12]
    work = RUNS_DIR / run_id
    work.mkdir(parents=True, exist_ok=True)
    if "application/json" in content_type:
        body = await request.json()
        fixture_id = body.get("fixture_id")
        fixture = next((item for item in FIXTURE_INDEX if item["id"] == fixture_id), None)
        if fixture is None:
            raise HTTPException(status_code=400, detail="Unknown fixture_id")
        notebook_src = FIXTURES / fixture["notebook"]
        dataset_src = FIXTURES / fixture["dataset"]
        if not notebook_src.exists() or not dataset_src.exists():
            raise HTTPException(status_code=400, detail="Fixture files are missing. Run generate_fixtures.py.")
        notebook_name = fixture["notebook"]
    else:
        form = await request.form()
        notebook_file = form.get("notebook")
        dataset_file = form.get("dataset")
        if notebook_file is None or dataset_file is None or not hasattr(notebook_file, "read"):
            raise HTTPException(status_code=400, detail="Upload a notebook and a csv or parquet file, or pass fixture_id.")
        notebook_name = Path(getattr(notebook_file, "filename", "") or "").name
        dataset_name = Path(getattr(dataset_file, "filename", "") or "").name
        if Path(notebook_name).suffix.lower() != ".ipynb":
            raise HTTPException(status_code=400, detail="Notebook must be a .ipynb file.")
        if Path(dataset_name).suffix.lower() not in {".csv", ".parquet"}:
            raise HTTPException(status_code=400, detail="Table must be a .csv or .parquet file.")
        notebook_bytes = await notebook_file.read()
        dataset_bytes = await dataset_file.read()
        if len(notebook_bytes) > MAX_NOTEBOOK_BYTES:
            raise HTTPException(status_code=413, detail="Notebook exceeds 8 MB.")
        if len(dataset_bytes) > MAX_TABLE_BYTES:
            raise HTTPException(status_code=413, detail="Table exceeds 32 MB.")
        fixture_id = None
        notebook_src = work / notebook_name
        dataset_src = work / dataset_name
        notebook_src.write_bytes(notebook_bytes)
        dataset_src.write_bytes(dataset_bytes)
    staged_notebook = work / notebook_name
    if not staged_notebook.exists():
        shutil.copy(notebook_src, staged_notebook)
    if "application/json" in content_type:
        staged_dataset = work / dataset_src.name
        if not staged_dataset.exists():
            shutil.copy(dataset_src, staged_dataset)
    else:
        staged_dataset = dataset_src
    public = _blank_state(run_id, notebook_name)
    public["fixture_id"] = fixture_id
    record = RunRecord(
        run_id=run_id,
        notebook_name=notebook_name,
        public=public,
        fixture_id=fixture_id,
    )
    record.persist()
    RUNS[run_id] = record
    sandbox_mode = os.environ.get("SANDBOX_MODE", "e2b")
    task = asyncio.create_task(
        _drive(
            record,
            staged_notebook,
            staged_dataset,
            sandbox_mode,
        )
    )
    TASKS[run_id] = task
    task.add_done_callback(lambda _task, key=run_id: TASKS.pop(key, None))
    return {"run_id": run_id, "notebook_name": notebook_name, "status": "queued"}


async def _drive(record: RunRecord, notebook: Path, dataset: Path, sandbox_mode: str) -> None:
    try:
        result = await execute_run(
            run_id=record.run_id,
            notebook_path=notebook,
            dataset_path=dataset,
            notebook_name=record.notebook_name,
            work_root=notebook.parent,
            sandbox_mode=sandbox_mode,
            emit=record.emit,
        )
        record.download_path = Path(result["ipynb_path"])
        record.public["download_ready"] = bool(result["passed"]) and record.download_path.exists()
    except asyncio.CancelledError:
        await record.emit("log", {"line": "run cancelled"})
        await record.emit("done", {"status": "cancelled"})
        raise
    except Exception as exc:
        await record.emit("error", {"message": scrub(str(exc))})
        await record.emit("log", {"line": "run failed: " + scrub(str(exc))})
        await record.emit("done", {"status": "failed"})


@app.get("/api/runs/summaries")
def run_summaries() -> dict:
    latest: dict[str, RunRecord] = {}
    for record in RUNS.values():
        if not record.fixture_id:
            continue
        current = latest.get(record.fixture_id)
        if current is None or record.seq >= current.seq:
            if record.public.get("status") == "passed" or current is None or current.public.get("status") != "passed":
                latest[record.fixture_id] = record
    return {"fixtures": [_summary(record) for record in latest.values()]}


@app.post("/api/runs/{run_id}/cancel")
async def cancel_run(run_id: str) -> dict:
    record = _record(run_id)
    task = TASKS.get(run_id)
    if task is None or task.done():
        return {"run_id": run_id, "status": record.public.get("status")}
    task.cancel()
    return {"run_id": run_id, "status": "cancelling"}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    record = _record(run_id)
    return {"seq": record.seq, "state": record.public}


@app.get("/api/runs/{run_id}/stream")
async def stream_run(run_id: str) -> StreamingResponse:
    record = _record(run_id)
    queue: asyncio.Queue = asyncio.Queue()
    record.subscribers.append(queue)

    async def generate():
        snapshot_seq = record.seq
        yield _sse("snapshot", {"seq": snapshot_seq, "state": record.public})
        if record.public.get("status") in {"passed", "failed", "cancelled"}:
            return
        try:
            while True:
                item = await queue.get()
                if item["seq"] <= snapshot_seq:
                    continue
                yield _sse(item["event"], {"seq": item["seq"], **item["data"]})
                if item["event"] == "done":
                    break
        finally:
            if queue in record.subscribers:
                record.subscribers.remove(queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@app.get("/api/runs/{run_id}/download")
def download_run(run_id: str) -> FileResponse:
    record = _record(run_id)
    if not record.public.get("download_ready") or record.download_path is None or not record.download_path.exists():
        raise HTTPException(status_code=409, detail="Verified notebook is not ready")
    stem = Path(record.notebook_name).stem
    return FileResponse(
        record.download_path,
        media_type="application/x-ipynb+json",
        filename=f"{stem}.verified.ipynb",
    )


def _summary(record: RunRecord) -> dict:
    metrics = record.public.get("metrics") or {}
    return {
        "fixture_id": record.fixture_id,
        "run_id": record.run_id,
        "notebook_name": record.notebook_name,
        "status": record.public.get("status"),
        "contaminated_cv": metrics.get("contaminated_cv"),
        "honest_baseline_cv": metrics.get("honest_baseline_cv"),
        "optimized_cv": metrics.get("optimized_cv"),
        "optimized_model": metrics.get("optimized_model"),
        "adversarial_auc_before": metrics.get("adversarial_auc_before"),
        "adversarial_auc_after": metrics.get("adversarial_auc_after"),
        "show_drop": metrics.get("show_drop"),
    }


def _record(run_id: str) -> RunRecord:
    record = RUNS.get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown run_id")
    return record


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


FRONTEND_DIST = ROOT / "frontend" / "out"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="ui")
