"""Deterministic MCP tools. The same functions run in-process and behind the SDK server."""

from __future__ import annotations

import ast
import builtins
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import duckdb
import nbformat
import numpy as np
import pandas as pd

from backend.patcher import assert_notebook_write_target

ROOT = Path(__file__).resolve().parents[1]
BANNED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "E2B_API_KEY", "CLAUDE_API_KEY")
BUILTIN_NAMES = set(dir(builtins))
GUARD_NAMES = {"train_test_split", "TimeSeriesSplit", "Pipeline"}

PARSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"notebook_path": {"type": "string"}},
    "required": ["notebook_path"],
}
EDA_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"dataset_path": {"type": "string"}},
    "required": ["dataset_path"],
}
ADVERSARIAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "dataset_path": {"type": "string"},
        "exclude_columns": {"type": "array", "items": {"type": "string"}},
        "split_mode": {"type": "string", "enum": ["temporal", "random"]},
    },
    "required": ["dataset_path", "exclude_columns", "split_mode"],
}
EXECUTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "notebook_path": {"type": "string"},
        "dataset_path": {"type": "string"},
        "workdir": {"type": "string"},
        "tests_path": {"type": "string"},
        "sandbox_mode": {"type": "string", "enum": ["e2b", "local"]},
    },
    "required": ["notebook_path", "dataset_path", "workdir", "tests_path", "sandbox_mode"],
}


def read_table(path: str | Path) -> pd.DataFrame:
    target = Path(path)
    if target.suffix.lower() == ".parquet":
        return pd.read_parquet(target)
    return pd.read_csv(target)


def notebook_to_percent(nb) -> tuple[str, list[dict]]:
    lines: list[str] = []
    source_map: list[dict] = []
    code_index = 0
    for cell in nb.cells:
        raw = cell.source if isinstance(cell.source, str) else "".join(cell.source)
        raw = _strip_blobs(raw)
        if cell.cell_type == "markdown":
            lines.append("# %% [markdown]")
            for line in raw.splitlines() or [""]:
                lines.append(("# " + line) if line else "#")
            lines.append("")
            continue
        code_index += 1
        match = re.search(r"caliper-cell:\s*(c\d+)", raw)
        cell_id = match.group(1) if match else f"c{code_index:02d}"
        start = len(lines) + 1
        lines.append(f"# %% {cell_id}")
        body = raw.splitlines() or [""]
        lines.extend(body)
        end = len(lines)
        lines.append("")
        source_map.append(
            {
                "cell_id": cell_id,
                "line_start": start,
                "line_end": end,
                "execution_count": cell.get("execution_count"),
                "source": raw if raw.endswith("\n") else raw + "\n",
            }
        )
    text = "\n".join(lines).rstrip() + "\n"
    return text, source_map


def percent_to_nb(text: str):
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {
        "display_name": "Python 3",
        "language": "python",
        "name": "python3",
    }
    nb.metadata["language_info"] = {"name": "python", "pygments_lexer": "ipython3"}
    cells = []
    kind = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, kind
        if kind is None:
            buf = []
            return
        raw = "\n".join(buf).strip("\n")
        if kind == "markdown":
            md_lines = []
            for line in raw.splitlines():
                if line.startswith("# "):
                    md_lines.append(line[2:])
                elif line == "#":
                    md_lines.append("")
                else:
                    md_lines.append(line)
            cells.append(nbformat.v4.new_markdown_cell("\n".join(md_lines) + "\n"))
        else:
            cells.append(nbformat.v4.new_code_cell((raw + "\n") if raw else ""))
        buf = []

    for line in text.splitlines():
        if line.startswith("# %%"):
            flush()
            kind = "markdown" if "[markdown]" in line else "code"
            continue
        if kind is not None:
            buf.append(line)
    flush()
    nb.cells = cells
    return nb


def sync_percent_to_ipynb(percent: str, py_path: Path, ipynb_path: Path) -> str:
    assert_notebook_write_target(py_path)
    assert_notebook_write_target(ipynb_path)
    py_path.parent.mkdir(parents=True, exist_ok=True)
    py_path.write_text(percent, encoding="utf-8")
    invoked = False
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "jupytext", "--to", "ipynb", "-o", str(ipynb_path), str(py_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        invoked = proc.returncode == 0
    except Exception:
        invoked = False
    # The py:percent file is what the PROTECTED harness audits. The ipynb must match it.
    nbformat.write(percent_to_nb(percent), ipynb_path)
    return "jupytext --to ipynb + nbformat normalize" if invoked else "nbformat"


def parse_notebook_jupytext(notebook_path: str) -> dict:
    nb = nbformat.read(notebook_path, as_version=4)
    for cell in nb.cells:
        if cell.cell_type == "code":
            cell.outputs = []
            cell.attachments = {}
    percent, source_map = notebook_to_percent(nb)
    return {
        "notebook_name": Path(notebook_path).name,
        "total_cells": len(nb.cells),
        "code_cells": len(source_map),
        "py_percent": percent,
        "source_map": source_map,
        "findings": ast_findings(source_map),
    }


def ast_findings(source_map: list[dict]) -> list[dict]:
    defined = set(BUILTIN_NAMES)
    findings: list[dict] = []
    seen_guard = False
    seen_presplit_fit = False
    counts: list[int] = []
    for cell in source_map:
        src = cell["source"]
        cell_id = cell["cell_id"]
        span = {"cell_id": cell_id, "line_start": cell["line_start"], "line_end": cell["line_end"]}
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            findings.append({**span, "kind": "syntax", "evidence": str(exc), "snippet": src[:400]})
            continue
        if isinstance(cell.get("execution_count"), int):
            counts.append(cell["execution_count"])
        local = set(defined)
        missing: list[str] = []
        for stmt in tree.body:
            for name, _lineno in _loads(stmt):
                if name not in local:
                    missing.append(name)
            if not seen_guard and _fit_calls(stmt) and not seen_presplit_fit:
                seen_presplit_fit = True
                findings.append(
                    {
                        **span,
                        "kind": "presplit_fit",
                        "evidence": "fit/fit_transform is called before train_test_split, TimeSeriesSplit, or Pipeline.",
                        "snippet": _snippet(src),
                    }
                )
            if _introduces_guard(stmt):
                seen_guard = True
            local |= _stores(stmt)
        defined = local
        if missing:
            names = sorted(set(missing))
            findings.append(
                {
                    **span,
                    "kind": "read_before_write",
                    "names": names,
                    "evidence": "Read before assignment: " + ", ".join(names) + ". Restart & Run All raises NameError.",
                    "snippet": _snippet(src),
                }
            )
        if _has_call(tree, {"KFold", "StratifiedKFold"}):
            findings.append(
                {
                    **span,
                    "kind": "kfold",
                    "evidence": "Random KFold/StratifiedKFold is constructed. Timestamped rows need TimeSeriesSplit.",
                    "snippet": _snippet(src),
                }
            )
        if seen_presplit_fit and _has_call(tree, {"cross_val_score"}):
            findings.append(
                {
                    **span,
                    "kind": "cv_on_prescaled",
                    "evidence": "cross_val_score consumes a matrix that was scaled on the full sample.",
                    "snippet": _snippet(src),
                }
            )
    if len(counts) >= 2 and any(right < left for left, right in zip(counts, counts[1:])):
        anchor = source_map[0]
        findings.append(
            {
                "cell_id": anchor["cell_id"],
                "line_start": anchor["line_start"],
                "line_end": anchor["line_end"],
                "kind": "out_of_order",
                "counts": counts,
                "evidence": f"execution_count is not monotonic: {counts}.",
                "snippet": _snippet(anchor["source"]),
            }
        )
    return findings


def run_duckdb_skimpy_eda(dataset_path: str) -> dict:
    path = Path(dataset_path)
    posix = path.resolve().as_posix().replace("'", "''")
    reader = "read_parquet" if path.suffix.lower() == ".parquet" else "read_csv_auto"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT * FROM {reader}('{posix}')")
    n_rows = int(con.execute("SELECT COUNT(*) FROM t").fetchone()[0])
    described = con.execute("DESCRIBE t").fetchall()
    duplicate_rows = int(
        con.execute(
            "SELECT (SELECT COUNT(*) FROM t) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM t))"
        ).fetchone()[0]
    )
    frame = con.execute("SELECT * FROM t").df()
    columns = []
    for name, dtype, *_rest in described:
        ident = '"' + str(name).replace('"', '""') + '"'
        stats = con.execute(
            f"""
            SELECT
                COUNT(*) - COUNT({ident}) AS nulls,
                COUNT(DISTINCT {ident}) AS card,
                CAST(MIN({ident}) AS VARCHAR) AS min_v,
                CAST(MAX({ident}) AS VARCHAR) AS max_v,
                AVG(TRY_CAST({ident} AS DOUBLE)) AS mean_v
            FROM t
            """
        ).fetchone()
        nulls, card, min_v, max_v, mean_v = stats
        series = frame[name] if name in frame.columns else pd.Series(dtype="float64")
        columns.append(
            {
                "name": str(name),
                "dtype": str(dtype),
                "null_pct": round(100.0 * float(nulls or 0) / n_rows, 4) if n_rows else 0.0,
                "cardinality": int(card or 0),
                "min_value": None if min_v is None else str(min_v),
                "max_value": None if max_v is None else str(max_v),
                "mean_value": None if mean_v is None or (isinstance(mean_v, float) and np.isnan(mean_v)) else round(float(mean_v), 6),
                "histogram": _histogram(series),
                "flag": None,
            }
        )
    from backend.profile import infer_datetime, infer_target

    datetime_col = infer_datetime(frame)
    target = infer_target(frame)
    monotonic = None
    if datetime_col:
        parsed = pd.to_datetime(frame[datetime_col], errors="coerce")
        monotonic = bool(parsed.is_monotonic_increasing)
    positive = None
    if target and target in frame.columns:
        positive = float(pd.to_numeric(frame[target], errors="coerce").mean())
    return {
        "n_rows": n_rows,
        "n_cols": len(columns),
        "duplicate_rows": duplicate_rows,
        "datetime_column": datetime_col,
        "datetime_monotonic": monotonic,
        "target_name": target,
        "target_positive_rate": None if positive is None or np.isnan(positive) else round(positive, 6),
        "columns": columns,
        "skim_text": _skim(frame),
    }


def run_adversarial_validation(dataset_path: str, exclude_columns: list[str], split_mode: str) -> dict:
    frame = read_table(dataset_path)
    from backend.profile import infer_datetime, infer_target

    datetime_col = infer_datetime(frame)
    target = infer_target(frame)
    excluded = set(exclude_columns or [])
    drop = set(excluded)
    if datetime_col:
        drop.add(datetime_col)
    if target:
        drop.add(target)
    for col in frame.columns:
        if col.lower() in {"id", "customer_id"} or col.lower().endswith("_id"):
            drop.add(col)
    features = [col for col in frame.columns if col not in drop]
    work = frame.copy()
    if split_mode == "temporal" and datetime_col:
        work["_order"] = pd.to_datetime(work[datetime_col], errors="coerce")
        work = work.sort_values("_order")
        labels = np.zeros(len(work), dtype=int)
        labels[int(len(work) * 0.8) :] = 1
    else:
        rng = np.random.default_rng(0)
        labels = np.zeros(len(work), dtype=int)
        picked = rng.choice(len(work), size=max(1, int(len(work) * 0.2)), replace=False)
        labels[picked] = 1
    matrix, groups = _encode(work, features)
    classifier = _adversary()
    from sklearn.model_selection import StratifiedKFold, cross_val_score

    folds = cross_val_score(
        classifier,
        matrix,
        labels,
        cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=0),
        scoring="roc_auc",
        n_jobs=1,
    )
    classifier.fit(matrix, labels)
    gain: dict[str, float] = {}
    for name, importance in zip(groups, classifier.feature_importances_):
        gain[name] = gain.get(name, 0.0) + float(importance)
    total = sum(gain.values()) or 1.0
    ranked = sorted(gain.items(), key=lambda item: item[1], reverse=True)[:5]
    return {
        "auc": round(float(np.mean(folds)), 6),
        "fold_aucs": [round(float(value), 6) for value in folds],
        "top_features": [
            {"name": name, "gain": round(value, 6), "share": round(value / total, 6)} for name, value in ranked
        ],
        "n_rows": int(len(frame)),
        "split_mode": split_mode,
        "excluded": sorted(excluded),
        "model": type(classifier).__name__,
    }


def execute_nbclient_in_e2b(
    notebook_path: str,
    dataset_path: str,
    workdir: str,
    tests_path: str,
    sandbox_mode: str,
) -> dict:
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    _stage_dataset(Path(dataset_path), work / "dataset.csv")
    notebook = Path(notebook_path)
    destination = work / notebook.name
    if notebook.resolve() != destination.resolve():
        shutil.copy(notebook, destination)
    tests = ""
    if tests_path:
        harness = work / "protected_tests.py"
        shutil.copy(tests_path, harness)
        patched = work / "patched.py"
        if not patched.exists():
            percent_candidate = work / "patched.py"
            if not percent_candidate.exists():
                # The orchestrator writes patched.py beside the notebook before execute.
                pass
        tests = str(harness)
    mode = sandbox_mode or os.environ.get("SANDBOX_MODE", "e2b")
    if mode == "e2b" and os.environ.get("E2B_API_KEY"):
        try:
            return _run_e2b(destination, work, tests)
        except Exception as exc:
            local = _run_local(destination, work, tests)
            local["fallback_reason"] = f"{type(exc).__name__}: {exc}"
            local["sandbox_mode"] = "local"
            return local
    local = _run_local(destination, work, tests)
    if mode == "e2b":
        local["fallback_reason"] = local.get("fallback_reason") or "E2B_API_KEY is unset; ran in the local isolate."
    return local


def stripped_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in BANNED_ENV}
    env["SANDBOX_MODE"] = "local"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    return env


def build_sdk_mcp_server():
    tools = _sdk_tools()
    if not tools:
        return None
    from claude_agent_sdk import create_sdk_mcp_server

    return create_sdk_mcp_server(name="caliper", version="1.0.0", tools=tools)


def _sdk_tools():
    try:
        from claude_agent_sdk import tool
    except Exception:
        return []

    async def parse_tool(args):
        payload = parse_notebook_jupytext(args["notebook_path"])
        return _text(payload)

    async def eda_tool(args):
        return _text(run_duckdb_skimpy_eda(args["dataset_path"]))

    async def adv_tool(args):
        return _text(
            run_adversarial_validation(args["dataset_path"], args["exclude_columns"], args["split_mode"])
        )

    async def exec_tool(args):
        return _text(
            execute_nbclient_in_e2b(
                args["notebook_path"],
                args["dataset_path"],
                args["workdir"],
                args["tests_path"],
                args["sandbox_mode"],
            )
        )

    specs = [
        ("parse_notebook_jupytext", "Convert ipynb to py:percent, strip outputs, and run the AST audit.", PARSE_SCHEMA, parse_tool),
        ("run_duckdb_skimpy_eda", "DuckDB profile plus a skimpy summary of the attached table.", EDA_SCHEMA, eda_tool),
        ("run_adversarial_validation", "Train/test shift probe. Returns ROC AUC and top splitting features.", ADVERSARIAL_SCHEMA, adv_tool),
        ("execute_nbclient_in_e2b", "Sync py:percent to ipynb, Restart & Run All, then run the PROTECTED tests.", EXECUTE_SCHEMA, exec_tool),
    ]
    exported = []
    for name, description, schema, fn in specs:
        try:
            exported.append(tool(name, description, schema, strict=True)(fn))
        except TypeError:
            exported.append(tool(name, description, schema)(fn))
    return exported


def _text(payload: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, default=str)[:200000]}]}


def _run_local(notebook: Path, workdir: Path, tests: str) -> dict:
    notebook = Path(notebook).resolve()
    workdir = Path(workdir).resolve()
    tests = str(Path(tests).resolve()) if tests else ""
    env = stripped_env()
    leaked = [key for key in BANNED_ENV if env.get(key)]
    if leaked:
        raise RuntimeError("Refusing to spawn the sandbox with provider keys: " + ", ".join(leaked))
    started = time.perf_counter()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.sandbox_exec",
            "--workdir",
            str(workdir),
            "--notebook",
            str(notebook),
            "--tests",
            tests,
            "--timeout",
            "120",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=200,
    )
    payload = _parse_sentinel(proc.stdout) or {
        "ok": False,
        "executor": "nbclient",
        "stdout": "",
        "tracebacks": [],
        "cv_metric": None,
        "error": (proc.stderr or proc.stdout or "sandbox produced no result")[-4000:],
        "protected_tests_passed": False,
        "test_output": "",
        "checks": {},
        "keys_in_sandbox": [],
    }
    payload["sandbox_seconds"] = round(time.perf_counter() - started, 3)
    payload["sandbox_mode"] = "local"
    payload["stderr"] = (proc.stderr or "")[-4000:]
    payload["returncode"] = proc.returncode
    return payload


def _run_e2b(notebook: Path, workdir: Path, tests: str) -> dict:
    started = time.perf_counter()
    try:
        from e2b import Sandbox
    except ImportError as exc:
        raise RuntimeError("e2b is not installed") from exc
    kwargs = {"timeout": 180}
    try:
        import inspect

        params = inspect.signature(Sandbox.create).parameters
        if "envs" in params:
            kwargs["envs"] = {"SANDBOX_MODE": "e2b"}
    except (TypeError, ValueError):
        kwargs = {"timeout": 180}
    sandbox = Sandbox.create(**kwargs)
    try:
        sandbox.files.write("/home/user/sandbox_exec.py", (ROOT / "backend" / "sandbox_exec.py").read_text(encoding="utf-8"))
        for path in workdir.iterdir():
            if path.is_file():
                sandbox.files.write(f"/home/user/work/{path.name}", path.read_bytes())
        probe = sandbox.commands.run(
            "python3 -c 'import nbclient, sklearn, pandas'",
            timeout=60,
        )
        if getattr(probe, "exit_code", 1) != 0:
            raise RuntimeError(getattr(probe, "stderr", "") or "E2B image is missing the scientific stack")
        tests_arg = f"/home/user/work/{Path(tests).name}" if tests else ""
        proc = sandbox.commands.run(
            "python3 /home/user/sandbox_exec.py "
            f"--workdir /home/user/work --notebook /home/user/work/{notebook.name} "
            f"--tests {tests_arg} --timeout 120",
            timeout=180,
        )
        payload = _parse_sentinel(getattr(proc, "stdout", "") or "") or {
            "ok": False,
            "error": getattr(proc, "stderr", "") or "E2B runner returned no sentinel",
            "tracebacks": [],
            "protected_tests_passed": False,
            "test_output": "",
            "checks": {},
            "keys_in_sandbox": [],
            "executor": "nbclient",
        }
        payload["sandbox_mode"] = "e2b"
        payload["sandbox_seconds"] = round(time.perf_counter() - started, 3)
        return payload
    finally:
        killer = getattr(sandbox, "kill", None)
        if callable(killer):
            try:
                killer()
            except Exception:
                pass


def _parse_sentinel(stdout: str) -> dict | None:
    for line in reversed((stdout or "").splitlines()):
        if line.startswith("CALIPER_JSON:"):
            return json.loads(line[len("CALIPER_JSON:") :])
    return None


def _stage_dataset(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == ".parquet":
        pd.read_parquet(source).to_csv(destination, index=False)
        return
    if source.resolve() != destination.resolve():
        shutil.copy(source, destination)


def _encode(frame: pd.DataFrame, features: list[str]) -> tuple[np.ndarray, list[str]]:
    parts = []
    groups: list[str] = []
    for col in features:
        series = frame[col]
        if pd.api.types.is_numeric_dtype(series):
            values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
            median = np.nanmedian(values) if np.isfinite(values).any() else 0.0
            values = np.where(np.isnan(values), median, values)
            parts.append(values.reshape(-1, 1))
            groups.append(col)
        else:
            dummies = pd.get_dummies(series.fillna("__missing__").astype(str), prefix=col)
            if dummies.shape[1] == 0:
                continue
            parts.append(dummies.to_numpy(dtype=float))
            groups.extend([col] * dummies.shape[1])
    if not parts:
        raise ValueError("Adversarial probe has no feature columns.")
    return np.hstack(parts), groups


def _adversary():
    try:
        from xgboost import XGBClassifier

        return XGBClassifier(
            n_estimators=40,
            max_depth=3,
            learning_rate=0.1,
            subsample=0.9,
            colsample_bytree=0.9,
            eval_metric="logloss",
            random_state=0,
            n_jobs=1,
            verbosity=0,
        )
    except Exception:
        from sklearn.ensemble import GradientBoostingClassifier

        return GradientBoostingClassifier(n_estimators=40, max_depth=3, random_state=0)


def _histogram(series: pd.Series) -> list[int]:
    if pd.api.types.is_numeric_dtype(series):
        values = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)
        if values.size == 0:
            return []
        counts, _edges = np.histogram(values, bins=8)
        return [int(count) for count in counts]
    counts = series.fillna("__missing__").astype(str).value_counts().head(8)
    return [int(count) for count in counts.to_list()]


def _skim(frame: pd.DataFrame) -> str:
    try:
        from skimpy import skim
    except Exception as exc:
        return f"skimpy unavailable: {exc}"
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            result = skim(frame)
        text = buffer.getvalue().strip()
        if not text and result is not None:
            text = str(result)
        return (text or "skimpy returned no text")[:8000]
    except Exception as exc:
        return f"skimpy failed: {exc}"


def _strip_blobs(source: str) -> str:
    kept = []
    for line in source.splitlines():
        if len(line) > 2000 and re.fullmatch(r"[A-Za-z0-9+/=\s]+", line):
            kept.append("# [stripped embedded payload]")
        else:
            kept.append(line)
    return "\n".join(kept)


def _snippet(source: str) -> str:
    return "\n".join(source.strip().splitlines()[:8])[:500]


def _loads(stmt: ast.AST) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []

    class Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            return

        def visit_AsyncFunctionDef(self, node):
            return

        def visit_ClassDef(self, node):
            return

        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load):
                found.append((node.id, node.lineno))

    Visitor().visit(stmt)
    return found


def _stores(stmt: ast.AST) -> set[str]:
    if isinstance(stmt, ast.Import):
        return {alias.asname or alias.name.split(".")[0] for alias in stmt.names}
    if isinstance(stmt, ast.ImportFrom):
        return {alias.asname or alias.name for alias in stmt.names if alias.name != "*"}
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {stmt.name}
    names = set()
    for node in ast.walk(stmt):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def _fit_calls(stmt: ast.AST) -> bool:
    for node in ast.walk(stmt):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"fit", "fit_transform"}:
                return True
    return False


def _introduces_guard(stmt: ast.AST) -> bool:
    for node in ast.walk(stmt):
        if isinstance(node, ast.Name) and node.id in GUARD_NAMES:
            return True
        if isinstance(node, ast.Attribute) and node.attr in GUARD_NAMES:
            return True
    return False


def _has_call(tree: ast.AST, names: set[str]) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in names:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr in names:
            return True
    return False
