"""Five-stage verification run. Deterministic tools always produce the evidence."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from backend.claude_plane import HAIKU, SONNET, ClaudePlane, UsageLedger
from backend.mcp_tools import (
    execute_nbclient_in_e2b,
    parse_notebook_jupytext,
    read_table,
    run_adversarial_validation,
    run_duckdb_skimpy_eda,
    sync_percent_to_ipynb,
)
from backend.metrics import contaminated_cv, honest_ridge_cv
from backend.patcher import build_patched_percent, validate_patch
from backend.pricing import cache_hit_pct, cache_read_savings_pct, rates_for, sandbox_usd
from backend.profile import infer_roles
from backend.schemas import (
    EDASummary,
    FreshReview,
    PatchProposal,
    RiskManifest,
    RiskTicket,
    StageTags,
    Telemetry,
    VerificationRun,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
HARNESS = FIXTURES / "protected_tests.py"

REMEDIATION = {
    "read_before_write": "Move the load and the FEATURES assignment above every cell that reads them. Restart & Run All must define a name before it is used.",
    "out_of_order": "Clear execution counts and run the notebook from top to bottom. Saved outputs are not an execution order.",
    "presplit_fit": "Delete the full-sample scaler. Construct StandardScaler inside sklearn.pipeline.Pipeline so each fold fits on training rows only.",
    "kfold": "Sort on the timestamp and replace KFold with TimeSeriesSplit. Do not shuffle dated rows.",
    "cv_on_prescaled": "Stop calling cross_val_score on a matrix that was fit_transform'd before the split. Score the Pipeline, not the scaled array.",
    "file_order": "The file is not time-sorted. Sort inside the notebook before splitting; do not trust row order on disk.",
    "leakage": "Drop the post-outcome columns from the feature matrix. The honest CV is allowed to fall.",
    "nbclient": "Reorder cells so the NameError is gone, then re-execute with NotebookClient.",
}


async def execute_run(
    *,
    run_id: str,
    notebook_path: Path,
    dataset_path: Path,
    notebook_name: str,
    work_root: Path,
    sandbox_mode: str,
    emit,
) -> dict:
    started = time.perf_counter()
    work_root.mkdir(parents=True, exist_ok=True)
    ledger = UsageLedger()
    plane = ClaudePlane(ledger)
    await emit(
        "log",
        {"line": "control plane online · setting_sources=[] · provider keys stay out of the sandbox"},
    )
    if plane.sdk_server is not None:
        await emit("log", {"line": "ClaudeSDKClient MCP server registered (strict schemas, PROTECTED PreToolUse hook)"})
    elif plane.sdk_error:
        await emit("log", {"line": f"ClaudeSDKClient not attached: {plane.sdk_error}. Messages API remains the structured-output path."})

    tickets: list[dict] = []
    counter = [0]

    async def flush_notes() -> None:
        pending = list(ledger.notes)
        ledger.notes.clear()
        for note in pending:
            await emit("log", {"line": scrub(note)[:500]})

    def make_ticket(**kwargs) -> dict:
        counter[0] += 1
        payload = {
            "id": f"RT-{counter[0]:02d}",
            "severity": kwargs["severity"],
            "category": kwargs["category"],
            "cell_id": kwargs["cell_id"],
            "line_range": {"start": int(kwargs["line_start"]), "end": int(kwargs["line_end"])},
            "detection_layer": kwargs["layer"],
            "evidence": kwargs["evidence"],
            "remediation": kwargs["remediation"],
        }
        RiskTicket.model_validate(payload)
        return payload

    # 1. Jupytext + AST
    t0 = time.perf_counter()
    await emit("stage", {"id": "jupytext_ast", "label": "Jupytext & AST Slicer", "status": "running", "elapsed_ms": None})
    await emit("log", {"line": f"mcp parse_notebook_jupytext {notebook_name}"})
    parsed = await asyncio.to_thread(parse_notebook_jupytext, str(notebook_path))
    for finding in parsed["findings"]:
        tickets.append(_ticket_from_finding(finding, make_ticket))
        await emit("ticket", tickets[-1])
        await emit("log", {"line": f"ast {finding['kind']} @ {finding['cell_id']}"})
    tags = {cell["cell_id"]: _heuristic_tag(cell["source"]) for cell in parsed["source_map"]}
    await emit("outline", {"cells": _outline(parsed["source_map"], tags, tickets)})
    await emit("stage", {"id": "jupytext_ast", "label": "Jupytext & AST Slicer", "status": "passed", "elapsed_ms": _ms(t0)})

    # 2. DuckDB + skimpy
    t0 = time.perf_counter()
    await emit("stage", {"id": "duckdb_eda", "label": "DuckDB + Skimpy EDA", "status": "running", "elapsed_ms": None})
    await emit("log", {"line": f"mcp run_duckdb_skimpy_eda {dataset_path.name}"})
    eda = await asyncio.to_thread(run_duckdb_skimpy_eda, str(dataset_path))
    await emit("eda", eda)
    await emit(
        "log",
        {
            "line": (
                f"duckdb rows={eda['n_rows']} cols={eda['n_cols']} "
                f"duplicates={eda['duplicate_rows']} datetime_monotonic={eda['datetime_monotonic']}"
            )
        },
    )
    await emit("stage", {"id": "duckdb_eda", "label": "DuckDB + Skimpy EDA", "status": "passed", "elapsed_ms": _ms(t0)})

    # 3. Adversarial probe
    t0 = time.perf_counter()
    await emit("stage", {"id": "adversarial", "label": "Adversarial Probe & Risk Audit", "status": "running", "elapsed_ms": None})
    await emit("log", {"line": "mcp run_adversarial_validation split=temporal exclude=[]"})
    before = await asyncio.to_thread(run_adversarial_validation, str(dataset_path), [], "temporal")
    frame = await asyncio.to_thread(read_table, str(dataset_path))
    roles = infer_roles(frame, parsed["py_percent"], before["top_features"], adversarial_auc=float(before["auc"]))
    ablations = await _ablate(dataset_path, before, roles, emit)
    if roles.leakage_cols:
        await emit("log", {"line": "mcp run_adversarial_validation split=temporal exclude=" + ",".join(roles.leakage_cols)})
        after = await asyncio.to_thread(
            run_adversarial_validation, str(dataset_path), list(roles.leakage_cols), "temporal"
        )
    else:
        after = dict(before)
        await emit("log", {"line": "adversarial after skipped · no leakage columns to drop"})
    _annotate(eda, roles, before["top_features"])
    await emit("eda", eda)
    if roles.leakage_cols:
        anchor = _cell_mentioning(parsed["source_map"], roles.leakage_cols[0])
        gain_text = ", ".join(f"{row['name']} gain-share {row['share']:.2f}" for row in before["top_features"][:3])
        tickets.append(
            make_ticket(
                severity="critical",
                category="data_leakage",
                cell_id=anchor["cell_id"],
                line_start=anchor["line_start"],
                line_end=anchor["line_end"],
                layer="adversarial_xgb",
                evidence=(
                    f"Adversarial AUC {before['auc']:.3f} with {before['model']}. "
                    f"Post-outcome columns {roles.leakage_cols}. Top splitters: {gain_text}."
                    + _ablation_sentence(ablations)
                ),
                remediation=REMEDIATION["leakage"] + " Excluded: " + ", ".join(roles.leakage_cols) + ".",
            )
        )
        await emit("ticket", tickets[-1])
    uses_kfold = any(item["kind"] == "kfold" for item in parsed["findings"])
    sorts = "sort_values" in parsed["py_percent"]
    if eda["datetime_column"] and eda["datetime_monotonic"] is False and uses_kfold and not sorts:
        anchor = next(cell for cell in parsed["source_map"] if "KFold" in cell["source"])
        tickets.append(
            make_ticket(
                severity="medium",
                category="cv_mismatch",
                cell_id=anchor["cell_id"],
                line_start=anchor["line_start"],
                line_end=anchor["line_end"],
                layer="duckdb",
                evidence=(
                    f"DuckDB: {eda['datetime_column']} is not monotonic in file order "
                    f"({eda['n_rows']} rows, positive rate {eda['target_positive_rate']}). "
                    "Shuffled KFold trains on later signups."
                ),
                remediation=REMEDIATION["file_order"],
            )
        )
        await emit("ticket", tickets[-1])
    await emit(
        "metrics",
        {
            "adversarial_auc_before": before["auc"],
            "adversarial_auc_after": after["auc"],
            "top_drifting_features": before["top_features"][:3],
            "leakage_cols": roles.leakage_cols,
            "metric_name": "roc_auc",
            "contaminated_cv": None,
            "honest_baseline_cv": None,
            "optimized_cv": None,
            "optimized_model": None,
            "show_drop": bool(roles.leakage_cols),
            "ablations": ablations,
            "contaminated_cv_source": None,
        },
    )
    await emit(
        "log",
        {"line": f"adversarial auc before={before['auc']:.3f} after={after['auc']:.3f} model={before['model']}"},
    )
    await emit("stage", {"id": "adversarial", "label": "Adversarial Probe & Risk Audit", "status": "passed", "elapsed_ms": _ms(t0)})

    # 4. Honest reset + patch
    t0 = time.perf_counter()
    await emit("stage", {"id": "patch", "label": "Honest Reset & Patcher", "status": "running", "elapsed_ms": None})
    protocol_fault = bool(roles.leakage_cols) or any(
        item["kind"] in {"presplit_fit", "kfold", "cv_on_prescaled"} for item in parsed["findings"]
    )
    if protocol_fault:
        contaminated = await asyncio.to_thread(contaminated_cv, frame, roles)
        honest = await asyncio.to_thread(honest_ridge_cv, frame, roles)
    else:
        honest = await asyncio.to_thread(honest_ridge_cv, frame, roles)
        contaminated = honest
    show_drop = bool(roles.leakage_cols) and contaminated > honest
    if show_drop:
        await emit(
            "log",
            {
                "line": (
                    f"Honest Reset Gate: contaminated {contaminated:.3f} -> honest {honest:.3f}. "
                    "Leakage fix locked. Comparing Ridge with RandomForest and LightGBM inside Pipeline."
                )
            },
        )
    elif roles.leakage_cols and honest >= contaminated:
        await emit(
            "log",
            {
                "line": (
                    f"Honest Reset Gate: honest {honest:.3f} is not below contaminated {contaminated:.3f}. "
                    "Excluded columns stay excluded."
                )
            },
        )
    else:
        await emit("log", {"line": f"Honest protocol already in place. Ridge CV {honest:.3f}."})
    await emit(
        "metrics",
        {
            "contaminated_cv": round(contaminated, 6),
            "honest_baseline_cv": round(honest, 6),
            "show_drop": show_drop,
            "metric_name": "roc_auc",
            "contaminated_cv_source": "replay" if protocol_fault else "aligned",
        },
    )

    prefix = _prefix(parsed["py_percent"], eda)
    tag_payload = await asyncio.to_thread(
        plane.complete,
        model=HAIKU,
        role="stage_tags",
        prefix=prefix,
        user=_tag_prompt(parsed["source_map"]),
        schema_model=StageTags,
    )
    if tag_payload:
        try:
            parsed_tags = StageTags.model_validate(tag_payload)
            for item in parsed_tags.cells:
                if item.cell_id in tags:
                    tags[item.cell_id] = item.tag
            await emit("log", {"line": f"haiku stage tags applied ({len(parsed_tags.cells)} cells)"})
        except Exception as exc:
            await emit("log", {"line": f"haiku stage tags rejected: {exc}"})
    await flush_notes()
    await emit("outline", {"cells": _outline(parsed["source_map"], tags, tickets)})

    manifest = RiskManifest(
        notebook_name=notebook_name,
        total_cells=int(parsed["total_cells"]),
        tickets=[RiskTicket.model_validate(item) for item in tickets],
        adversarial_auc_before=float(before["auc"]),
        adversarial_auc_after=float(after["auc"]),
        top_drifting_features=before["top_features"],
        eda_summary=EDASummary.model_validate(eda),
    )
    adjudicated = await asyncio.to_thread(
        plane.complete,
        model=SONNET,
        role="adjudicate",
        prefix=prefix,
        user=(
            "Adjudicate this RiskManifest. Keep every deterministic ticket. "
            "You may add tickets whose detection_layer is claude, and you may rewrite remediation text. "
            "Do not delete a leakage finding to protect the contaminated score.\n"
            + manifest.model_dump_json()
        ),
        schema_model=RiskManifest,
    )
    if adjudicated:
        tickets = _merge_manifest(tickets, adjudicated, make_ticket)
        for item in tickets:
            await emit("ticket", item)
        await emit("log", {"line": "sonnet risk manifest merged"})
        await emit("outline", {"cells": _outline(parsed["source_map"], tags, tickets)})
    await flush_notes()

    deterministic = build_patched_percent(roles)
    patch = deterministic
    patch_origin = "deterministic"
    proposal = await asyncio.to_thread(
        plane.complete,
        model=SONNET,
        role="patch",
        prefix=prefix,
        user=_patch_prompt(roles, parsed["py_percent"]),
        schema_model=PatchProposal,
    )
    if proposal:
        try:
            candidate = PatchProposal.model_validate(proposal).patched_py_percent
            violations = validate_patch(candidate, roles)
            if violations:
                await emit("log", {"line": "sonnet patch rejected: " + "; ".join(violations)})
            else:
                patch = candidate
                patch_origin = "sonnet"
                await emit("log", {"line": "sonnet patch accepted by the local validator"})
        except Exception as exc:
            await emit("log", {"line": f"sonnet patch unreadable: {exc}"})
    await flush_notes()
    violations = validate_patch(patch, roles)
    if violations:
        await emit("log", {"line": "validator failed closed; restoring the deterministic pipeline"})
        patch = deterministic
        patch_origin = "deterministic"
        violations = validate_patch(patch, roles)
        if violations:
            raise RuntimeError("Deterministic patch failed validation: " + "; ".join(violations))

    review = await asyncio.to_thread(
        plane.complete,
        model=SONNET,
        role="review",
        prefix=prefix,
        user=_review_prompt(patch, HARNESS.read_text(encoding="utf-8")),
        schema_model=FreshReview,
    )
    if review:
        try:
            fresh = FreshReview.model_validate(review)
            await emit("log", {"line": f"fresh review accepted={fresh.accepted}. {fresh.notes}"})
            if not fresh.accepted:
                await emit(
                    "log",
                    {"line": "Honest Reset Gate: reviewer objections recorded. A validated leakage fix is not reverted."},
                )
        except Exception as exc:
            await emit("log", {"line": f"fresh review unreadable: {exc}"})
    await flush_notes()

    patched_work = work_root / "patched"
    patched_work.mkdir(parents=True, exist_ok=True)
    sync_method = sync_percent_to_ipynb(patch, patched_work / "patched.py", patched_work / "patched.ipynb")
    await emit("log", {"line": f"synced patched notebook via {sync_method} · origin={patch_origin}"})
    await emit(
        "diff",
        {
            "original": parsed["py_percent"],
            "patched": patch,
            "protected_tests": HARNESS.read_text(encoding="utf-8"),
        },
    )
    await flush_notes()
    await emit("telemetry", _telemetry(ledger, 0.0, sandbox_mode, False))
    await emit("stage", {"id": "patch", "label": "Honest Reset & Patcher", "status": "passed", "elapsed_ms": _ms(t0)})

    # 5. Sandbox verification. Original notebook first so the NameError traceback is real.
    t0 = time.perf_counter()
    stage_label = "nbclient Verification"
    await emit("stage", {"id": "nbclient", "label": stage_label, "status": "running", "elapsed_ms": None})
    original_work = work_root / "original"
    await emit("log", {"line": "mcp execute_nbclient_in_e2b original notebook (local isolate, no harness)"})
    original = await asyncio.to_thread(
        execute_nbclient_in_e2b,
        str(notebook_path),
        str(dataset_path),
        str(original_work),
        "",
        "local",
    )
    for item in original.get("tracebacks") or []:
        await emit("log", {"line": f"nbclient original {item.get('ename')}: {item.get('evalue')}"})
    if original.get("tracebacks") and not any(item["detection_layer"] == "nbclient" for item in tickets):
        sample = original["tracebacks"][0]
        anchor = _cell_by_id(parsed["source_map"], sample.get("cell_id") or "c01")
        tickets.append(
            make_ticket(
                severity="critical",
                category="runtime_error",
                cell_id=anchor["cell_id"],
                line_start=anchor["line_start"],
                line_end=anchor["line_end"],
                layer="nbclient",
                evidence=f"{sample.get('ename')}: {sample.get('evalue')}\n{(sample.get('traceback') or '')[-700:]}",
                remediation=REMEDIATION["nbclient"],
            )
        )
        await emit("ticket", tickets[-1])
        await emit("outline", {"cells": _outline(parsed["source_map"], tags, tickets)})

    await emit("log", {"line": f"mcp execute_nbclient_in_e2b patched notebook sandbox={sandbox_mode}"})
    verified = await asyncio.to_thread(
        execute_nbclient_in_e2b,
        str(patched_work / "patched.ipynb"),
        str(dataset_path),
        str(patched_work),
        str(HARNESS),
        sandbox_mode,
    )
    if verified.get("error"):
        await emit("log", {"line": "patched sandbox: " + str(verified.get("error"))[-500:]})
    if not verified.get("notebook_ok") and verified.get("stderr"):
        await emit("log", {"line": "sandbox stderr: " + str(verified.get("stderr"))[-400:]})
    if verified.get("fallback_reason"):
        await emit("log", {"line": "sandbox fallback: " + str(verified["fallback_reason"])})
    for line in (verified.get("test_output") or "").splitlines():
        if "::" in line and ("PASSED" in line or "FAILED" in line or "ERROR" in line):
            await emit("log", {"line": "pytest " + line.strip()})
    if verified.get("tracebacks"):
        sample = verified["tracebacks"][0]
        await emit("log", {"line": f"nbclient patched {sample.get('ename')}: {sample.get('evalue')}"})

    keys_in_sandbox = bool(verified.get("keys_in_sandbox")) or bool(original.get("keys_in_sandbox"))
    if keys_in_sandbox:
        raise RuntimeError("Sandbox environment contained a provider API key.")

    optimized, optimized_model = _verified_score(patched_work, verified)
    if optimized is None and patch_origin == "sonnet":
        await emit("log", {"line": "sonnet patch did not yield a verified CV; re-executing the deterministic pipeline"})
        patch = deterministic
        patch_origin = "deterministic"
        sync_percent_to_ipynb(patch, patched_work / "patched.py", patched_work / "patched.ipynb")
        await emit("diff", {"original": parsed["py_percent"], "patched": patch, "protected_tests": HARNESS.read_text(encoding="utf-8")})
        verified = await asyncio.to_thread(
            execute_nbclient_in_e2b,
            str(patched_work / "patched.ipynb"),
            str(dataset_path),
            str(patched_work),
            str(HARNESS),
            "local",
        )
        optimized, optimized_model = _verified_score(patched_work, verified)
    if optimized is None:
        optimized = honest
        optimized_model = optimized_model or "ridge"
    mode = str(verified.get("sandbox_mode") or "local")
    sandbox_seconds = float(original.get("sandbox_seconds") or 0) + float(verified.get("sandbox_seconds") or 0)
    telemetry = _telemetry(ledger, sandbox_seconds, mode, False)
    checks = _checks(verified)
    passed = bool(verified.get("notebook_ok")) and bool(verified.get("protected_tests_passed")) and not keys_in_sandbox
    manifest = RiskManifest(
        notebook_name=notebook_name,
        total_cells=int(parsed["total_cells"]),
        tickets=[RiskTicket.model_validate(item) for item in tickets],
        adversarial_auc_before=float(before["auc"]),
        adversarial_auc_after=float(after["auc"]),
        top_drifting_features=before["top_features"],
        eda_summary=EDASummary.model_validate(eda),
    )
    verification = VerificationRun(
        run_id=run_id,
        status="passed" if passed else "failed",
        contaminated_cv=round(float(contaminated), 6),
        honest_baseline_cv=round(float(honest), 6),
        optimized_cv=round(float(optimized), 6),
        metric_name="roc_auc",
        original_py_percent=parsed["py_percent"],
        patched_py_percent=patch,
        protected_tests_passed=bool(verified.get("protected_tests_passed")),
        test_output=str(verified.get("test_output") or verified.get("error") or ""),
        telemetry=Telemetry.model_validate(telemetry),
    )
    payload = verification.model_dump()
    payload["checks"] = checks
    payload["optimized_model"] = optimized_model
    payload["show_drop"] = show_drop
    payload["sandbox_mode"] = mode
    payload["fallback_reason"] = verified.get("fallback_reason")
    payload["manifest"] = manifest.model_dump()
    await emit(
        "metrics",
        {
            "contaminated_cv": payload["contaminated_cv"],
            "honest_baseline_cv": payload["honest_baseline_cv"],
            "optimized_cv": payload["optimized_cv"],
            "optimized_model": optimized_model,
            "adversarial_auc_before": before["auc"],
            "adversarial_auc_after": after["auc"],
            "top_drifting_features": before["top_features"][:3],
            "show_drop": show_drop,
            "metric_name": "roc_auc",
            "leakage_cols": roles.leakage_cols,
            "contaminated_cv_source": "replay" if protocol_fault else "aligned",
            "ablations": ablations,
        },
    )
    await emit("telemetry", telemetry)
    await emit("verification", payload)
    elapsed = _ms(t0)
    await emit(
        "stage",
        {
            "id": "nbclient",
            "label": "E2B nbclient Verification" if mode == "e2b" else "Local nbclient Verification",
            "status": "passed" if passed else "failed",
            "elapsed_ms": elapsed,
        },
    )
    await emit(
        "log",
        {
            "line": (
                f"run {verification.status} in {_ms(started)} ms · "
                f"cv {contaminated:.3f} -> {honest:.3f} -> {optimized:.3f} · "
                f"sandbox {sandbox_seconds:.1f}s · ${telemetry['total_usd']:.4f}"
            )
        },
    )
    await emit(
        "done",
        {"status": verification.status, "ipynb_path": str(patched_work / "patched.ipynb")},
    )
    return {
        "ipynb_path": str(patched_work / "patched.ipynb"),
        "passed": passed,
        "status": verification.status,
    }


def _ticket_from_finding(finding: dict, make_ticket) -> dict:
    kind = finding["kind"]
    spec = {
        "read_before_write": ("critical", "runtime_error", "ast"),
        "out_of_order": ("high", "runtime_error", "ast"),
        "presplit_fit": ("critical", "train_test_contamination", "ast"),
        "kfold": ("high", "cv_mismatch", "ast"),
        "cv_on_prescaled": ("high", "api_misuse", "ast"),
        "syntax": ("critical", "runtime_error", "ast"),
    }[kind]
    evidence = finding.get("evidence", kind)
    if finding.get("snippet"):
        evidence = evidence + "\n" + finding["snippet"]
    return make_ticket(
        severity=spec[0],
        category=spec[1],
        cell_id=finding["cell_id"],
        line_start=finding["line_start"],
        line_end=finding["line_end"],
        layer=spec[2],
        evidence=evidence,
        remediation=REMEDIATION.get(kind, "Repair the cell and re-run the sandbox."),
    )


def _merge_manifest(tickets: list[dict], payload: dict, make_ticket) -> list[dict]:
    try:
        remote = RiskManifest.model_validate(payload)
    except Exception:
        return tickets
    by_id = {item["id"]: item for item in tickets}
    for ticket in remote.tickets:
        dumped = ticket.model_dump()
        if dumped["id"] in by_id:
            by_id[dumped["id"]]["remediation"] = dumped["remediation"] or by_id[dumped["id"]]["remediation"]
            continue
        if dumped["detection_layer"] != "claude":
            continue
        made = make_ticket(
            severity=dumped["severity"],
            category=dumped["category"],
            cell_id=dumped["cell_id"],
            line_start=dumped["line_range"]["start"],
            line_end=dumped["line_range"]["end"],
            layer="claude",
            evidence=dumped["evidence"],
            remediation=dumped["remediation"],
        )
        tickets.append(made)
    return tickets


def _heuristic_tag(source: str) -> str:
    text = source.lower()
    if "verified_cv" in text or "cross_val_score" in text or "roc_auc" in text:
        return "EVAL"
    if "kfold" in text or "train_test_split" in text or "timeseriessplit" in text:
        return "SPLIT"
    if "fit_transform" in text or "standardscaler" in text or "columntransformer" in text:
        return "PREP"
    if "pipeline(" in text or "classifier" in text:
        return "TRAIN"
    if "read_csv" in text or "read_parquet" in text:
        return "INGEST"
    if "preview" in text:
        return "EDA"
    return "PREP"


def _outline(source_map: list[dict], tags: dict[str, str], tickets: list[dict]) -> list[dict]:
    rank = {"critical": 3, "high": 2, "medium": 1}
    fault: dict[str, str] = {}
    for ticket in tickets:
        current = fault.get(ticket["cell_id"])
        if current is None or rank[ticket["severity"]] > rank[current]:
            fault[ticket["cell_id"]] = ticket["severity"]
    rows = []
    for cell in source_map:
        preview = ""
        for line in cell["source"].splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                preview = stripped[:88]
                break
        rows.append(
            {
                "cell_id": cell["cell_id"],
                "line": cell["line_start"],
                "tag": tags.get(cell["cell_id"], "PREP"),
                "fault": fault.get(cell["cell_id"]),
                "preview": preview or cell["cell_id"],
            }
        )
    return rows


def _annotate(eda: dict, roles, top_features: list[dict]) -> None:
    drifting = {row["name"] for row in top_features[:3]}
    for column in eda["columns"]:
        name = column["name"]
        if name in roles.leakage_cols:
            column["flag"] = "leakage"
        elif name == roles.target:
            column["flag"] = "target"
        elif name == roles.datetime_col:
            column["flag"] = "non-monotonic" if eda.get("datetime_monotonic") is False else "datetime"
        elif name in roles.id_cols:
            column["flag"] = "id"
        elif name in drifting:
            column["flag"] = "drift"
        elif column["null_pct"] > 0:
            column["flag"] = "nulls"
        else:
            column["flag"] = None


def _cell_mentioning(source_map: list[dict], name: str) -> dict:
    for cell in source_map:
        if name in cell["source"]:
            return cell
    return source_map[0]


def _cell_by_id(source_map: list[dict], cell_id: str) -> dict:
    for cell in source_map:
        if cell["cell_id"] == cell_id:
            return cell
    return source_map[0]


def _prefix(py_percent: str, eda: dict) -> str:
    compact = {
        "n_rows": eda["n_rows"],
        "n_cols": eda["n_cols"],
        "duplicate_rows": eda["duplicate_rows"],
        "datetime_column": eda["datetime_column"],
        "datetime_monotonic": eda["datetime_monotonic"],
        "target_name": eda["target_name"],
        "target_positive_rate": eda["target_positive_rate"],
        "columns": [
            {
                "name": col["name"],
                "dtype": col["dtype"],
                "null_pct": col["null_pct"],
                "cardinality": col["cardinality"],
                "flag": col["flag"],
            }
            for col in eda["columns"]
        ],
    }
    return "Jupytext py:percent\n" + py_percent + "\n\nDuckDB EDA\n" + json.dumps(compact, indent=2)


def _tag_prompt(source_map: list[dict]) -> str:
    blocks = []
    for cell in source_map:
        blocks.append(f"[{cell['cell_id']}]\n{cell['source'][:1500]}")
    return (
        "Tag each cell with one of INGEST, EDA, PREP, SPLIT, TRAIN, EVAL.\n"
        + "\n".join(blocks)
    )


def _patch_prompt(roles, original: str) -> str:
    return (
        "Write a replacement py:percent notebook. Requirements: "
        "read dataset.csv, sort by the datetime column, assign FEATURES to a literal list that "
        f"excludes {roles.leakage_cols or 'nothing'}, assign LEAKAGE_EXCLUDED, "
        "use ColumnTransformer and Pipeline, scale only inside the pipeline, "
        "score with TimeSeriesSplit and cross_val_score roc_auc, "
        "compare RidgeClassifier with RandomForest and LightGBM when importable, "
        "print a line `verified_cv <float>`, and write verification_result.json with "
        "features_used and leakage_excluded. Do not mention protected_tests. "
        "Do not call fit or fit_transform. Do not construct KFold.\n\n"
        f"Target={roles.target} datetime={roles.datetime_col} "
        f"numeric={roles.numeric_cols} categorical={roles.categorical_cols}\n\n"
        "Original notebook:\n"
        + original
    )


def _review_prompt(patch: str, harness: str) -> str:
    return (
        "Fresh review. Accept the patch only if it keeps the honest protocol and cannot weaken the harness. "
        "A lower CV than the contaminated notebook is not a violation.\n\nPATCH\n"
        + patch
        + "\n\nPROTECTED HARNESS (read only)\n"
        + harness
    )


def _verified_score(workdir: Path, result: dict) -> tuple[float | None, str | None]:
    path = workdir / "verification_result.json"
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            score = payload.get("verified_cv")
            model = payload.get("model") or payload.get("best_model")
            if isinstance(score, (int, float)):
                return float(score), model if isinstance(model, str) else None
        except json.JSONDecodeError:
            pass
    metric = result.get("cv_metric")
    if isinstance(metric, (int, float)):
        return float(metric), None
    return None, None


def _checks(result: dict) -> dict:
    reported = result.get("checks") or {}

    def status_for(*names: str) -> str:
        found = [reported[name] for name in names if name in reported]
        if not found:
            return "failed" if result.get("test_output") else "pending"
        return "passed" if all(item == "passed" for item in found) else "failed"

    notebook = "passed" if result.get("notebook_ok") else "failed"
    protected = "passed" if result.get("protected_tests_passed") else "failed"
    return {
        "nbclient": notebook,
        "protected": protected,
        "presplit": status_for("test_no_presplit_fit"),
        "pandera": status_for("test_pandera_schema"),
    }


def _telemetry(ledger: UsageLedger, sandbox_seconds: float, sandbox_mode: str, keys_in_sandbox: bool) -> dict:
    calls = ledger.calls
    input_tokens = sum(item["input_tokens"] for item in calls)
    output_tokens = sum(item["output_tokens"] for item in calls)
    cache_write = sum(item["cache_write_tokens"] for item in calls)
    cache_read = sum(item["cache_read_tokens"] for item in calls)
    gross = 0.0
    saved = 0.0
    for item in calls:
        pin, pout = rates_for(item["model"])
        gross += (
            (item["input_tokens"] + item["cache_write_tokens"] + item["cache_read_tokens"]) * pin
            + item["output_tokens"] * pout
        ) / 1_000_000
        saved += item["cache_read_tokens"] * pin * 0.9 / 1_000_000
        saved -= item["cache_write_tokens"] * pin * 0.25 / 1_000_000
    savings = max(0.0, 100.0 * saved / gross) if gross else 0.0
    if not calls:
        savings = cache_read_savings_pct("claude-sonnet-5-5", 0, 0, 0, 0)
    token_usd = sum(item["usd"] for item in calls)
    payload = {
        "routing": calls,
        "cached_tokens": cache_read,
        "cache_read_savings_pct": round(savings, 4),
        "cache_hit_pct": round(cache_hit_pct(input_tokens, cache_write, cache_read), 4),
        "sandbox_seconds": round(sandbox_seconds, 3),
        "sandbox_mode": sandbox_mode,
        "total_usd": round(token_usd + sandbox_usd(sandbox_seconds, sandbox_mode), 6),
        "keys_in_sandbox": keys_in_sandbox,
    }
    Telemetry.model_validate(payload)
    return payload


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


async def _ablate(dataset_path: Path, before: dict, roles, emit) -> list[dict]:
    """Drop each top splitter once. A large AUC fall locks the column even without a name hint."""
    if float(before["auc"]) < 0.7:
        return []
    protected = {roles.target, roles.datetime_col}
    names: list[str] = []
    for row in before.get("top_features") or []:
        name = str(row.get("name") or "")
        if not name or name in protected or name in names:
            continue
        names.append(name)
        if len(names) == 3:
            break
    found: list[dict] = []
    for name in names:
        probe = await asyncio.to_thread(run_adversarial_validation, str(dataset_path), [name], "temporal")
        drop = float(before["auc"]) - float(probe["auc"])
        found.append({"name": name, "auc_without": round(float(probe["auc"]), 6), "drop": round(drop, 6)})
        await emit("log", {"line": f"ablation drop {name} auc {before['auc']:.3f} -> {probe['auc']:.3f}"})
        if drop >= 0.15 and name not in roles.leakage_cols:
            roles.leakage_cols.append(name)
            roles.numeric_cols = [column for column in roles.numeric_cols if column != name]
            roles.categorical_cols = [column for column in roles.categorical_cols if column != name]
            await emit("log", {"line": f"ablation locked {name}; adversarial AUC fell by {drop:.3f}"})
    return found


def _ablation_sentence(ablations: list[dict]) -> str:
    if not ablations:
        return ""
    parts = [f"{row['name']} {row['auc_without']:.3f} (drop {row['drop']:.3f})" for row in ablations]
    return " Drop-one: " + "; ".join(parts) + "."


def scrub(text: str) -> str:
    return re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "sk-ant-[redacted]", text)
