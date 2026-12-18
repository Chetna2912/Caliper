"""Isolated notebook execution. This module must not load .env or API clients.

The parent process strips ANTHROPIC_API_KEY and E2B_API_KEY before spawn.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

BANNED_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "E2B_API_KEY", "CLAUDE_API_KEY")


def keys_present() -> list[str]:
    return [key for key in BANNED_KEYS if os.environ.get(key)]


def ensure_kernel() -> str:
    spec = {
        "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": "Caliper",
        "language": "python",
    }
    src = Path(tempfile.mkdtemp(prefix="caliper-kernel-"))
    (src / "kernel.json").write_text(json.dumps(spec), encoding="utf-8")
    try:
        from jupyter_client.kernelspec import KernelSpecManager

        KernelSpecManager().install_kernel_spec(
            str(src),
            kernel_name="caliper",
            user=False,
            prefix=sys.prefix,
        )
        return "caliper"
    except Exception:
        data = Path.cwd() / "jupyter"
        dest = data / "kernels" / "caliper"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "kernel.json").write_text(json.dumps(spec), encoding="utf-8")
        os.environ["JUPYTER_DATA_DIR"] = str(data)
        return "caliper"


def _stdout(nb) -> str:
    chunks: list[str] = []
    for cell in nb.cells:
        if cell.get("cell_type") != "code":
            continue
        for output in cell.get("outputs", []):
            if output.get("output_type") == "stream":
                text = output.get("text", "")
                chunks.append("".join(text) if isinstance(text, list) else str(text))
    return "".join(chunks)


def _error_outputs(nb) -> list[dict]:
    found = []
    code_index = 0
    for cell in nb.cells:
        if cell.get("cell_type") != "code":
            continue
        code_index += 1
        for output in cell.get("outputs", []):
            if output.get("output_type") != "error":
                continue
            trace = output.get("traceback", [])
            if isinstance(trace, list):
                trace_text = "\n".join(str(line) for line in trace)
            else:
                trace_text = str(trace)
            found.append(
                {
                    "cell_id": f"c{code_index:02d}",
                    "ename": str(output.get("ename", "")),
                    "evalue": str(output.get("evalue", "")),
                    "traceback": trace_text,
                }
            )
    return found


def execute_notebook(notebook: Path, timeout: int) -> dict:
    import nest_asyncio
    import nbformat
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    nest_asyncio.apply()
    kernel_name = ensure_kernel()
    nb = nbformat.read(str(notebook.resolve()), as_version=4)
    for cell in nb.cells:
        if cell.get("cell_type") == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    client = NotebookClient(
        nb,
        timeout=timeout,
        kernel_name=kernel_name,
        resources={"metadata": {"path": str(notebook.parent)}},
        allow_errors=False,
    )
    ok = True
    error_message = ""
    try:
        client.execute()
    except CellExecutionError as exc:
        ok = False
        error_message = f"{exc.ename}: {exc.evalue}"
    except Exception as exc:
        ok = False
        error_message = f"{type(exc).__name__}: {exc}"
    finally:
        kernel = getattr(client, "km", None)
        if kernel is not None:
            try:
                kernel.shutdown_kernel(now=True)
            except Exception:
                pass
    nbformat.write(nb, str(notebook.resolve()))
    stdout = _stdout(nb)
    tracebacks = _error_outputs(nb)
    if error_message and not tracebacks:
        tracebacks.append(
            {"cell_id": "c00", "ename": "CellExecutionError", "evalue": error_message, "traceback": error_message}
        )
    metric = None
    match = re.search(r"verified_cv\s+([0-9]*\.?[0-9]+)", stdout)
    if match:
        metric = float(match.group(1))
    return {
        "ok": ok and not tracebacks,
        "executor": "nbclient",
        "stdout": stdout[-8000:],
        "tracebacks": tracebacks,
        "cv_metric": metric,
        "error": error_message,
    }


def run_pytest(tests: Path) -> tuple[bool, str, dict]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-v", "--tb=short", str(tests)],
        cwd=str(tests.parent),
        capture_output=True,
        text=True,
    )
    output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    checks = {}
    for line in output.splitlines():
        if "::" not in line:
            continue
        name = line.split("::", 1)[1].split()[0]
        if " PASSED" in line:
            checks[name] = "passed"
        elif " FAILED" in line or " ERROR" in line:
            checks[name] = "failed"
    return proc.returncode == 0, output[-12000:], checks


def main() -> int:
    if sys.platform == "win32":
        import asyncio

        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--notebook", required=True)
    parser.add_argument("--tests", default="")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    workdir = Path(args.workdir).resolve()
    notebook = Path(args.notebook).resolve()
    tests = Path(args.tests).resolve() if args.tests else None
    os.chdir(workdir)
    scratch = Path(tempfile.mkdtemp(prefix="caliper-ipython-"))
    os.environ["IPYTHONDIR"] = str(scratch)
    os.environ["JUPYTER_CONFIG_DIR"] = str(scratch / "jupyter")
    os.environ["JUPYTER_DATA_DIR"] = str(scratch / "data")
    result = {
        "ok": False,
        "executor": "nbclient",
        "stdout": "",
        "tracebacks": [],
        "cv_metric": None,
        "error": "",
        "protected_tests_passed": False,
        "test_output": "",
        "checks": {},
        "keys_in_sandbox": keys_present(),
        "sandbox_mode": "local",
    }
    try:
        executed = execute_notebook(notebook, args.timeout)
        result.update(executed)
        result["notebook_ok"] = bool(result["ok"])
        result_path = workdir / "verification_result.json"
        payload = {}
        if result_path.exists():
            try:
                payload = json.loads(result_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = {}
        payload["nbclient_completed"] = bool(result["ok"])
        if result.get("cv_metric") is not None and "verified_cv" not in payload:
            payload["verified_cv"] = result["cv_metric"]
        result_path.write_text(json.dumps(payload), encoding="utf-8")
        if tests is not None:
            passed, output, checks = run_pytest(tests)
            result["protected_tests_passed"] = passed
            result["test_output"] = output
            result["checks"] = checks
            result["ok"] = bool(result["notebook_ok"] and passed)
        else:
            result["protected_tests_passed"] = False
    except Exception:
        result["ok"] = False
        result["error"] = traceback.format_exc()[-4000:]
    sys.stdout.write("CALIPER_JSON:" + json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
