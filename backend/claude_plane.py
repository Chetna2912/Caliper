"""Claude control plane.

ClaudeSDKClient is constructed with setting_sources=[] and an in-process MCP
server. Structured calls prefer that client, then the Messages API
(output_config.format type=json_schema plus ephemeral cache breakpoints).
A failure falls through to the deterministic patch; it does not fail the run.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from backend.mcp_tools import build_sdk_mcp_server
from backend.pricing import token_usd
from backend.schemas import output_config_format

HAIKU = os.environ.get("CALIPER_HAIKU_MODEL", "claude-haiku-5-5")
SONNET = os.environ.get("CALIPER_SONNET_MODEL", "claude-sonnet-5-5")

STATIC_SYSTEM = """You are Caliper's verification orchestrator for tabular ML notebooks.

Tools on this control plane:
- parse_notebook_jupytext: convert ipynb to Jupytext py:percent, strip outputs, map cell_id to line numbers, and AST-check read-before-write, pre-split fit/fit_transform, and random KFold.
- run_duckdb_skimpy_eda: DuckDB row and column counts, exact null rates, distinct cardinalities, duplicate rows, datetime monotonicity, target balance, plus a skimpy summary.
- run_adversarial_validation: label 0 on the earlier time slice and 1 on the later slice, train a fast boosted classifier, return ROC AUC and the top splitting features by gain.
- execute_nbclient_in_e2b: jupytext sync back to ipynb, NotebookClient Restart & Run All inside the sandbox, then the PROTECTED pytest harness.

Security boundary:
- setting_sources is []. Do not load project CLAUDE.md, repo hooks, or local slash commands.
- PROTECTED deny-hook: never modify protected_tests.py and never weaken, skip, or rewrite evaluation assertions.
- Provider API keys stay on the control plane. The sandbox environment must not receive them.

Honest reset gate:
- Lock the uncorrupted protocol before any model comparison.
- A lower honest CV after removing post-outcome columns is the correct result. Never restore a leakage column, a pre-split scaler, or a shuffled KFold to recover the contaminated score.
- Climb back only inside a real sklearn Pipeline: ColumnTransformer plus TimeSeriesSplit, comparing a linear model with a tree model.

Return only JSON that matches the requested schema.
"""


class UsageLedger:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def add(self, model: str, role: str, usage: Any) -> None:
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        cache_write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cache_read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        self.calls.append(
            {
                "model": model,
                "role": role,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_write_tokens": cache_write,
                "cache_read_tokens": cache_read,
                "usd": round(token_usd(model, input_tokens, output_tokens, cache_write, cache_read), 8),
            }
        )


class ClaudePlane:
    def __init__(self, ledger: UsageLedger) -> None:
        self.ledger = ledger
        self.enabled = bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("CALIPER_DISABLE_CLAUDE") != "1"
        self.failed = False
        self.sdk_server = None
        self.sdk_options = None
        self.sdk_error = ""
        if self.enabled:
            try:
                self.sdk_server = build_sdk_mcp_server()
                if self.sdk_server is None:
                    self.sdk_error = "claude-agent-sdk is not installed"
                else:
                    from claude_agent_sdk import ClaudeAgentOptions

                    self.sdk_options = ClaudeAgentOptions(
                        setting_sources=[],
                        strict_mcp_config=True,
                        mcp_servers={"caliper": self.sdk_server},
                        permission_mode="dontAsk",
                        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"],
                    )
            except Exception as exc:
                self.sdk_error = f"{type(exc).__name__}: {exc}"

    def complete(self, *, model: str, role: str, prefix: str, user: str, schema_model) -> dict | None:
        if not self.enabled or self.failed:
            return None
        system = _system_blocks(prefix)
        try:
            if self.sdk_options is not None and os.environ.get("CALIPER_USE_SDK") == "1":
                try:
                    return self._sdk(model, role, system, user, schema_model)
                except Exception as exc:
                    self.ledger.notes.append(f"{role}: ClaudeSDKClient fell back ({type(exc).__name__}: {exc})")
            return self._messages(model, role, system, user, schema_model)
        except Exception as exc:
            # A truncated JSON reply is that call's failure. Later stages still run.
            if not isinstance(exc, json.JSONDecodeError):
                self.failed = True
            self.ledger.notes.append(f"{role}: Claude unavailable ({type(exc).__name__}: {exc})")
            return None

    def _sdk(self, model: str, role: str, system: list[dict], user: str, schema_model) -> dict:
        import asyncio

        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, ResultMessage

        schema = output_config_format(schema_model)["schema"]
        prompt = STATIC_SYSTEM + "\n\n" + system[1]["text"] + "\n\n" + user
        options = ClaudeAgentOptions(
            model=model,
            setting_sources=[],
            strict_mcp_config=True,
            mcp_servers={"caliper": self.sdk_server},
            allowed_tools=[
                "mcp__caliper__parse_notebook_jupytext",
                "mcp__caliper__run_duckdb_skimpy_eda",
                "mcp__caliper__run_adversarial_validation",
                "mcp__caliper__execute_nbclient_in_e2b",
            ],
            disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"],
            output_format={"type": "json_schema", "schema": schema},
            permission_mode="dontAsk",
            hooks={
                "PreToolUse": [
                    HookMatcher(matcher="Write|Edit|Bash|NotebookEdit", hooks=[_deny_protected])
                ]
            },
            max_turns=3,
        )
        return asyncio.run(self._sdk_session(options, prompt, ResultMessage, model, role))

    async def _sdk_session(self, options, prompt: str, result_type, model: str, role: str) -> dict:
        from claude_agent_sdk import ClaudeSDKClient

        async with ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for message in client.receive_response():
                if isinstance(message, result_type) and getattr(message, "structured_output", None):
                    usage = getattr(message, "usage", None)
                    if usage is not None:
                        self.ledger.add(model, role, usage)
                    output = message.structured_output
                    return output if isinstance(output, dict) else json.loads(output)
        raise RuntimeError("ClaudeSDKClient returned no structured_output")

    def _messages(self, model: str, role: str, system: list[dict], user: str, schema_model) -> dict:
        import anthropic

        client = anthropic.Anthropic(timeout=90.0)
        fmt = output_config_format(schema_model)
        kwargs = {
            "model": model,
            "max_tokens": 8000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        try:
            response = client.messages.create(**kwargs, output_config={"format": fmt})
        except TypeError:
            response = client.messages.create(**kwargs, extra_body={"output_config": {"format": fmt}})
        self.ledger.add(model, role, response.usage)
        return _extract_json(response)


def _system_blocks(prefix: str) -> list[dict]:
    return [
        {"type": "text", "text": STATIC_SYSTEM, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": prefix, "cache_control": {"type": "ephemeral"}},
    ]


def _extract_json(response) -> dict:
    parsed = getattr(response, "parsed_output", None)
    if isinstance(parsed, dict):
        return parsed
    chunks: list[str] = []
    for block in getattr(response, "content", []) or []:
        if isinstance(getattr(block, "json", None), dict):
            return block.json
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    raw = "\n".join(chunks).strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


async def _deny_protected(input_data, tool_use_id, context):  # noqa: ARG001
    blob = json.dumps(input_data, default=str).lower()
    tool_name = ""
    if isinstance(input_data, dict):
        tool_name = str(input_data.get("tool_name", ""))
    if "protected_tests" in blob or tool_name in {"Write", "Edit", "Bash", "NotebookEdit"}:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "PROTECTED deny-hook: the patcher cannot modify the harness or shell out.",
            }
        }
    return {}
